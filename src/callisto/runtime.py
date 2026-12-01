"""Runtime facade for the Callisto daemon.

At runtime, the package will try to use the legacy C implementation
provided by the Debian ``ecallisto`` module when it is available. If
that module cannot be imported, a pure-Python daemon is started
instead, using the hexagonal components from :mod:`callisto`.

This keeps development and testing self-contained while still allowing
production deployments to rely on the battle-tested C implementation
until the Python runtime reaches feature parity.
"""

from __future__ import annotations

import os
import re
import socket
import threading
import time
from collections import deque
from collections.abc import Callable
from typing import Any

from .application import control as app_control
from .application.config_loader import load_config, load_schedule_file
from .application.frequencies import (
    FrequencyProgram,
    load_frequency_program,
    sky_frequencies,
)
from .application.verify import SerialBackend
from .constants import (
    DATA_END,
    DATA_FORMAT_HEX8,
    DATA_HEX_DIGITS,
    DATA_START,
    EEPROM_READY,
    ID_QUERY,
    ID_RESPONSE,
    LEGACY_END_MARKER,
    LEGACY_HEX_DIGITS,
    LEGACY_MAX_VALUE,
    LEGACY_SYNTH_STEP,
    MAX_MESSAGE,
    MESSAGE_END,
    MESSAGE_START,
    OVERVIEW,
    RESET_STRING,
    RUNNING,
    SCHEDULE_CHECK_INTERVAL,
    STOPPED,
    TUNER_MAX_MHZ,
    TUNER_MIN_MHZ,
)
from .domain import Config, OVSItem, ScheduleEntry
from .infrastructure.legacy import LegacyWriterEngine
from .infrastructure.serial_backend import AsyncSerialBackend
from .infrastructure.writers import DataWriterEngine
from .logging_utils import logprintf, setup_file_logging
from .time_utils import get_usecs, utc_iso_from_us

# Characters accepted as hex nibbles in the data stream.
_HEX_DIGITS = frozenset("0123456789abcdefABCDEF")


class _PythonDaemon:
    """Minimal pure-Python Callisto daemon.

    This implementation focuses on wiring configuration, scheduler and
    the TCP control protocol together. Interaction with real hardware
    (serial commands and data acquisition) is intentionally kept very
    small for now and can be extended incrementally.
    """

    def __init__(
        self,
        cfg: Config,
        schedule: list[ScheduleEntry],
        base_dir: str = "",
        serial_backend: SerialBackend | None = None,
    ):
        self._cfg = cfg
        self._schedule = list(schedule)
        self._state = STOPPED
        self._stop_event = threading.Event()
        self._channel_frequencies_cache: list[float] | None = None
        self._frequency_program: FrequencyProgram | None = None
        self._external_lo_mhz = 0.0
        self._eeprom_verified = False
        self._if_init_correction: float | None = None
        self._serial_open = False
        self._legacy_mode = str(
            getattr(cfg, "acquisition_mode", "single_sweep") or "single_sweep"
        ).strip().lower() in {"legacy", "continuous", "state_machine"}
        # Directory used to resolve relative paths from the configuration
        # (frqfile lives next to callisto.cfg, not in the process cwd).
        self._base_dir = base_dir or os.getcwd()

        # Preload channel frequencies so that ``nchannels`` in the
        # configuration matches the actual table where possible. This
        # keeps FITS/HDF5 metadata consistent with the spectra.
        freqs = self._get_channel_frequencies()
        if freqs and self._cfg.nchannels != len(freqs):
            self._cfg = self._cfg.model_copy(update={"nchannels": len(freqs)})

        self._serial = (
            serial_backend
            if serial_backend is not None
            else AsyncSerialBackend(logprintf)
        )
        writer_cls = LegacyWriterEngine if self._legacy_mode else DataWriterEngine
        self._writer: Any = writer_cls(
            config=self._cfg,
            get_channel_frequencies=self._get_channel_frequencies,
            utc_iso_from_us=utc_iso_from_us,
            logger=logprintf,
        )

        # acquisition state
        self._acq_thread: threading.Thread | None = None
        self._acq_stop = threading.Event()
        # continuous overview state
        self._ovs_thread: threading.Thread | None = None
        self._ovs_stop = threading.Event()
        # foco (cadeia de RF) forçado pela sessão/pipeline; None = do config
        self._focus_override: int | None = None
        # instante (epoch s) em que o último sweep de overview começou
        self._overview_started_epoch: int | None = None
        # Characters consumed while waiting for the start acknowledgement,
        # pushed back so the acquisition loop sees them again.
        self._pending_chars: deque[str] = deque()

        # timers derived from legacy configuration (milliseconds)
        try:
            self._timer_preread_s = max(
                0.0, float(getattr(self._cfg, "timerpreread", 0)) / 1000.0
            )
        except Exception:  # pragma: no cover - defensive
            self._timer_preread_s = 0.0
        try:
            self._timeout_hexdata_s = max(
                0.0, float(getattr(self._cfg, "timeouthexdata", 0)) / 1000.0
            )
        except Exception:  # pragma: no cover - defensive
            self._timeout_hexdata_s = 0.0

    # --- frequency helpers -------------------------------------------------

    def _get_channel_frequencies(self) -> list[float]:
        if self._channel_frequencies_cache is not None:
            return self._channel_frequencies_cache

        frqfile = (self._cfg.frqfile or "").strip()
        if not frqfile:
            self._channel_frequencies_cache = []
            return self._channel_frequencies_cache

        base_dir = self._base_dir
        path = frqfile
        if not os.path.isabs(path):
            path = os.path.join(base_dir, path)

        program = load_frequency_program(path)
        self._frequency_program = program
        self._external_lo_mhz = program.external_lo_mhz
        # The file lists the received (sky) frequencies; this is what the
        # FITS/HDF5 axis must use.
        freqs = list(program.channels)
        self._channel_frequencies_cache = freqs
        if not freqs:
            logprintf(1, "No channel frequencies loaded from %s", path)
            return freqs

        tuning = program.tuning_frequencies()
        if program.external_lo_mhz > 0.0:
            logprintf(
                2,
                "Loaded %d channels from %s (RF %.3f-%.3f MHz, LO %.3f MHz -> "
                "tuner %.3f-%.3f MHz)",
                len(freqs),
                path,
                freqs[0],
                freqs[-1],
                program.external_lo_mhz,
                tuning[0],
                tuning[-1],
            )
        else:
            logprintf(2, "Loaded %d channel frequencies from %s", len(freqs), path)

        # The tuner (not the sky frequencies) is what must fall inside the
        # hardware range.
        outside = [f for f in tuning if f < TUNER_MIN_MHZ or f > TUNER_MAX_MHZ]
        if outside:
            logprintf(
                1,
                "%d of %d channels need a tuner frequency outside %.0f-%.0f MHz "
                "(%.3f-%.3f MHz in %s); the receiver cannot cover this programme",
                len(outside),
                len(freqs),
                TUNER_MIN_MHZ,
                TUNER_MAX_MHZ,
                tuning[0],
                tuning[-1],
                path,
            )
        return freqs

    # --- serial helpers ---------------------------------------------------

    def _open_serial(self) -> bool:
        port = self._cfg.rxcomport or self._cfg.serialport
        baud = int(getattr(self._cfg, "rxbaudrate", 115200))
        if not port:
            logprintf(0, "No serial port configured (rxcomport/serialport)")
            return False
        if self._serial_open:
            return True
        ok = self._serial.start(port, baudrate=baud)
        self._serial_open = bool(ok)
        if not ok:
            logprintf(0, "Failed to open serial port %s at %d baud", port, baud)
        else:
            logprintf(2, "Serial port opened on %s at %d baud", port, baud)
        return ok

    def _close_serial(self) -> None:
        """Close the serial backend, tolerating spurious errors."""

        self._serial.stop()
        self._serial_open = False

    def _serial_handshake(self, timeout: float = 3.0) -> bool:
        """Reset/identify do receptor, com ate tres tentativas.

        Depois de varios sweeps seguidos o firmware as vezes fica alguns
        segundos sem responder ao ``?``; repetir evita abortar uma etapa boa
        (e a segunda tentativa reabre a porta, caso o CDC tenha caido).

        Returns
        -------
        bool
            ``True`` quando o trailer de identificação apareceu.
        """

        for tentativa in range(1, 4):
            if self._handshake_once(timeout):
                return True
            if tentativa == 3:
                break
            logprintf(
                1,
                "Sem resposta ao handshake (tentativa %d/3); repetindo",
                tentativa,
            )
            self._drain_serial()
            time.sleep(0.5)
            if tentativa == 2:
                self._close_serial()
                if not self._open_serial():
                    return False
        logprintf(1, "No serial ID response detected during handshake", None)
        return False

    def _handshake_once(self, timeout: float) -> bool:
        """Uma tentativa de reset/identify (usada por :meth:`_serial_handshake`)."""

        try:
            self._serial.write(RESET_STRING)

            deadline = time.time() + max(0.5, float(timeout))
            seen: list[str] = []
            got_response = False
            while time.time() < deadline:
                ch = self._serial.read_char(timeout=0.2)
                if ch is None:
                    continue
                seen.append(ch)
                joined = "".join(seen)
                if ID_RESPONSE and joined.endswith(ID_RESPONSE):
                    logprintf(2, "Serial ID response detected during handshake", None)
                    got_response = True
                    break

            # Final ID query as done in the legacy daemon.
            if ID_QUERY:
                self._serial.write(ID_QUERY)
            return got_response
        except Exception as exc:  # pragma: no cover - defensive
            logprintf(1, "Serial handshake failed: %s", exc)
            return False

    @staticmethod
    def _extract_frames(text: str) -> list[str]:
        """Extract payloads delimited by MESSAGE_START/END from *text*.

        This helper is intentionally pure to allow unit testing of the
        framing rules independently from the serial backend.
        """

        frames: list[str] = []
        buf: list[str] = []
        inside = False
        for ch in text:
            if ch == MESSAGE_START:
                buf.clear()
                inside = True
                continue
            if ch == MESSAGE_END and inside:
                frames.append("".join(buf))
                buf.clear()
                inside = False
                continue
            if inside:
                buf.append(ch)
        return frames

    def _acquisition_loop(self) -> None:
        """Acquisition loop for the firmware ``%4`` hex stream.

        The receiver multiplexes two streams over the serial link:

        * *messages* delimited by :data:`MESSAGE_START` / ``MESSAGE_END``
          (e.g. ``CRX:Started``), and
        * *hex-encoded data*: with the default data format (``%4``) each
          8-bit sample arrives as two ASCII hex digits, without any
          separator between samples.

        Because the sample stream has no terminator, the loop flushes a
        buffer every ``samples_per_sweep`` samples (the program length),
        which is the granularity the FITS/HDF5 writers expect. A stray
        ``&`` (older firmware variants) still forces a partial flush.
        """

        freqs = self._get_channel_frequencies()
        samples_per_sweep = max(
            1, len(freqs) if freqs else int(self._cfg.nchannels or 1)
        )

        in_message = False
        after_message = False
        message: list[str] = []
        nibbles: list[str] = []
        samples = bytearray()
        first_sample_us: int | None = None

        def _flush(complete: bool = True) -> None:
            """Persist the samples collected so far, if any.

            When ``complete`` is true a whole sweep was collected, so the
            next sweep is requested from the firmware; this is how the
            continuous recording is driven (``P1`` is not honoured by
            this firmware).
            """

            nonlocal samples, first_sample_us
            if not samples:
                first_sample_us = None
                return
            ts_us = first_sample_us or get_usecs()
            try:
                self._writer.write_data_buffer(bytes(samples), ts_us)
            except Exception as exc:  # pragma: no cover - defensive
                logprintf(1, "Failed to persist data buffer: %s", exc)
            logprintf(3, "Received data buffer len=%d at %d", len(samples), ts_us)
            samples = bytearray()
            first_sample_us = None
            if complete:
                self._request_sweep()

        # A stalled receiver would otherwise stop recording silently: if
        # no sample arrives within the watchdog window, ask for another
        # sweep.
        watchdog_s = max(
            60.0,
            samples_per_sweep
            * max(1, int(getattr(self._cfg, "timerinterval", 1) or 1))
            / 1000.0
            * 3.0,
        )
        last_activity = time.time()

        while not self._acq_stop.is_set() and not self._stop_event.is_set():
            ch = (
                self._pending_chars.popleft()
                if self._pending_chars
                else (self._serial.read_char(timeout=0.5))
            )
            if ch is None:
                if time.time() - last_activity > watchdog_s:
                    logprintf(
                        1,
                        "No data for %.0fs; requesting another sweep",
                        watchdog_s,
                    )
                    self._request_sweep()
                    last_activity = time.time()
                continue

            # Message framing (status lines from the firmware)
            if in_message:
                if ch == MESSAGE_END:
                    logprintf(3, "Firmware message: %s", "".join(message))
                    in_message = False
                    message.clear()
                    after_message = True
                elif len(message) < MAX_MESSAGE:
                    message.append(ch)
                continue

            if ch == MESSAGE_START:
                in_message = True
                message.clear()
                continue

            # The firmware prefixes a data block with a single '2' marker
            # right after a message; it must not be mistaken for a nibble.
            if after_message and ch == DATA_START:
                after_message = False
                continue
            after_message = False

            # Ignore EEPROM-ready notifications
            if ch == EEPROM_READY:
                continue

            if ch == DATA_END:
                _flush(complete=False)
                nibbles.clear()
                continue

            if ch not in _HEX_DIGITS:
                logprintf(3, "Unexpected character %r outside message/data", ch)
                continue

            if first_sample_us is None:
                first_sample_us = get_usecs()
            last_activity = time.time()
            nibbles.append(ch)
            if len(nibbles) < DATA_HEX_DIGITS:
                continue
            value = int("".join(nibbles), 16)
            nibbles.clear()
            samples.append(value & 0xFF)
            if len(samples) >= samples_per_sweep:
                _flush()

        # A sweep interrupted by the stop command is incomplete; writing it
        # would add a short row with the wrong frequency axis.
        if samples:
            logprintf(
                2,
                "Discarding partial sweep of %d/%d samples",
                len(samples),
                samples_per_sweep,
            )

    def _drain_serial(self, max_chars: int = 4096) -> None:
        """Discard bytes already queued by the transport.

        Used before sending a new command so stale traffic (left over
        from a previous sweep) cannot be mistaken for a response.
        """

        self._pending_chars.clear()
        for _ in range(max_chars):
            if self._serial.read_char(timeout=0.01) is None:
                return

    def _build_acquisition_program(self) -> list[str]:
        """Build the serial program that configures a recording session.

        The sequence follows the command set documented in the
        e-Callisto operating manual:

        * ``O<agc>``  tuner gain PWM (optional);
        * ``T0``      software trigger (``T1``/timer mode leaves this
          firmware unresponsive, so it is never used);
        * ``M<ms>``   measuring delay in milliseconds;
        * ``F0<MHz>`` start frequency on receiver #0;
        * ``L<n>``    sweep length (number of channels);
        * ``%4``      data format: 8-bit samples as hex, no separators.

        Sweeps themselves are requested one at a time with ``P2`` (see
        :meth:`_request_sweep`), which is the only continuous mode that
        this firmware honours.
        """

        commands: list[str] = []
        commands.extend(self._link_commands())
        commands.append("T0")
        commands.append(f"M{max(1, int(getattr(self._cfg, 'timerinterval', 1) or 1))}")

        freqs = self._get_channel_frequencies()
        nchannels = len(freqs) if freqs else int(self._cfg.nchannels or 1)
        if freqs:
            # The tuner is set with the IF when an external LO is declared.
            start = (
                abs(self._external_lo_mhz - freqs[0])
                if self._external_lo_mhz > 0.0
                else freqs[0]
            )
            if TUNER_MIN_MHZ <= start <= TUNER_MAX_MHZ:
                # The firmware expects the MHz value zero-padded to three
                # integer digits ("F0045.000" for 45 MHz).
                commands.append(f"F0{start:07.3f}")
            else:
                logprintf(
                    1,
                    "First channel needs tuner %.3f MHz, outside %.0f-%.0f MHz; "
                    "not sending F0",
                    start,
                    TUNER_MIN_MHZ,
                    TUNER_MAX_MHZ,
                )
        commands.append(f"L{max(1, nchannels)}")
        commands.append(DATA_FORMAT_HEX8)
        return commands

    def _request_sweep(self) -> None:
        """Ask the firmware for one more sweep (continuous recording)."""

        try:
            self._serial.write("P2\r")
        except Exception as exc:  # pragma: no cover - defensive
            logprintf(1, "Failed to request next sweep: %s", exc)

    def _start_acquisition_stream(self, timeout: float = 10.0) -> bool:
        """Send the acquisition program and confirm that data is flowing.

        The firmware only emits ``$CRX:Started`` when it was completely
        idle; when a sweep is already pending it starts streaming samples
        directly. Both cases are accepted as a successful start, otherwise
        the daemon would abort on a healthy link.
        """

        try:
            self._drain_serial()
            program = self._build_acquisition_program()
            logprintf(2, "Sending acquisition program: %s", " ".join(program))
            for command in program:
                self._serial.write(f"{command}\r")
                # The firmware parses one command per line; a short gap
                # avoids dropping commands while it retunes.
                time.sleep(0.05)

            # First sweep: P2 asks for one sweep, S1 starts the state
            # machine. Further sweeps are requested from the acquisition
            # loop as each buffer is completed.
            self._serial.write("P2\r")
            time.sleep(0.05)
            self._serial.write("S1\r")

            return self._await_stream_start(timeout)
        except Exception as exc:  # pragma: no cover - defensive
            logprintf(1, "Failed to start acquisition stream: %s", exc)
            return False

    def _await_stream_start(self, timeout: float = 10.0) -> bool:
        """Aguarda ``$CRX:Started`` ou os primeiros dados do receptor."""

        deadline = time.time() + max(1.0, float(timeout))
        in_message = False
        seen: list[str] = []
        while time.time() < deadline:
            ch = self._serial.read_char(timeout=0.2)
            if ch is None:
                continue

            if ch == MESSAGE_START:
                in_message = True
                seen.clear()
                continue
            if in_message:
                if ch == MESSAGE_END:
                    in_message = False
                    if "".join(seen).startswith("CRX:Started"):
                        logprintf(2, "Receiver acknowledged start ($CRX:Started)", None)
                        return True
                    seen.clear()
                elif len(seen) < MAX_MESSAGE:
                    seen.append(ch)
                continue

            if ch in _HEX_DIGITS:
                # Dados já chegando: devolve o nibble para o laço.
                self._pending_chars.append(ch)
                logprintf(2, "Receiver is streaming data; acquisition started", None)
                return True
            if ch == DATA_START:
                if self._legacy_mode:
                    # No modo canônico o '2' marca o início do bloco e
                    # precisa ser visto pelo laço.
                    self._pending_chars.append(ch)
                logprintf(2, "Receiver is streaming data; acquisition started", None)
                return True

        logprintf(
            1, "No start confirmation from the receiver (no message, no data)", None
        )
        return False

    # --- modo contínuo canônico (legacy/callisto.c) -----------------------

    def _effective_focuscode(self) -> int:
        """Focuscode efetivo: override da sessão/pipeline ou o do cfg."""

        if self._focus_override is not None:
            return int(self._focus_override)
        return int(getattr(self._cfg, "focuscode", 0) or 0)

    def _pixel_rate(self) -> int:
        """Amostras/s do programa: ``measurements_per_sweep × sweeps/s``."""

        program = self._frequency_program
        if program is not None:
            rate = int(program.measurements_per_sweep or 0) * int(
                program.sweeps_per_second or 0
            )
            if rate > 0:
                return rate
        return max(
            1,
            len(self._get_channel_frequencies()) or int(self._cfg.nchannels or 1),
        )

    def _legacy_clock_command(self, rate: int) -> str | None:
        """``GS<counter>`` (interno) ou ``GA<counter>`` (externo)."""

        clocksource = int(getattr(self._cfg, "clocksource", 1) or 1)
        if clocksource == 2:
            base, prefix = 500000, "GA"
        else:
            base, prefix = 86400, "GS"
        counter = max(0, base // max(1, int(rate)) - 1)
        if counter > 65535:
            return None
        return f"{prefix}{counter}"

    def _build_legacy_program(self) -> list[str] | None:
        """Programa do modo contínuo: ``GS/GA``, ``T/O/C``, ``FS``, ``L``, ``S1``, ``GE``."""

        rate = self._pixel_rate()
        clock = self._legacy_clock_command(rate)
        if clock is None:
            logprintf(
                0,
                "Pixel rate %d fora da faixa do relógio do receptor",
                rate,
            )
            return None
        focus = self._effective_focuscode()
        nchan = max(
            1,
            len(self._get_channel_frequencies()) or int(self._cfg.nchannels or 1),
        )
        return [
            clock,
            f"T{int(getattr(self._cfg, 'clocksource', 1) or 1)}"
            f"O{int(getattr(self._cfg, 'agclevel', 0) or 0):03d}"
            f"C{int(getattr(self._cfg, 'chargepump', 1) or 0)}",
            f"FS{focus:02d}{max(0, focus - 1):02d}",
            f"L{nchan}",
            "S1",
            "GE",
        ]

    def _start_legacy_stream(self, timeout: float = 10.0) -> bool:
        """Envia o programa canônico e confirma o início do fluxo."""

        try:
            self._drain_serial()
            self._serial.write(RESET_STRING)
            time.sleep(1.0)
            self._drain_serial()
            program = self._build_legacy_program()
            if program is None:
                return False
            logprintf(2, "Sending legacy acquisition program: %s", " ".join(program))
            for command in program:
                self._serial.write(f"{command}\r")
                time.sleep(0.05)
            return self._await_stream_start(timeout)
        except Exception as exc:  # pragma: no cover - defensive
            logprintf(1, "Failed to start legacy acquisition: %s", exc)
            return False

    def _read_fr(self, channel: int, timeout: float = 1.0) -> float | None:
        """Lê ``FR<canal>`` e devolve a frequência do tuner em MHz.

        O firmware imprime a parte decimal **sem zeros à esquerda**
        (``825.58`` é 825,058 MHz), como o ``download_channels()`` do
        ``callisto.c`` trata com ``(d1*1000+d2)/1000``.
        """

        try:
            self._serial.write(f"FR{int(channel)}\r")
            deadline = time.time() + max(0.2, float(timeout))
            text: list[str] = []
            while time.time() < deadline:
                ch = self._serial.read_char(timeout=0.05)
                if ch is None:
                    continue
                text.append(ch)
                if "Frequency" in "".join(text) and ch == MESSAGE_END:
                    break
            match = re.search(r"Frequency[=~](-?\d+)\.(\d+)MHz", "".join(text))
            if match is None:
                return None
            if self._if_init_correction is None:
                self._if_init_correction = self._legacy_if_init_correction()
            # "825.58" -> 825 + 58/1000, não 825.580.
            return (
                int(match.group(1))
                + int(match.group(2)) / 1000.0
                + self._if_init_correction
            )
        except Exception as exc:  # pragma: no cover - defensive
            logprintf(1, "FR%d failed: %s", channel, exc)
            return None

    def _legacy_if_init_correction(self) -> float:
        """Correção de +0,05 MHz exigida pelo firmware 1.5 (IF_INIT 37,75).

        A resposta a ``?`` identifica a versão: 1.5 começa com
        ``$CRX:ChargePump=``, 1.7 com ``$CRX:Debug=`` e 1.8 com
        ``$CRX:V1.8 / ``. Só a 1.5 usa o IF_INIT errado.
        """

        try:
            self._serial.write("?\r")
            deadline = time.time() + 1.0
            line: list[str] = []
            while time.time() < deadline:
                ch = self._serial.read_char(timeout=0.05)
                if ch is None:
                    continue
                if ch == MESSAGE_END:
                    break
                line.append(ch)
            return 0.05 if "".join(line).startswith("$CRX:ChargePump=") else 0.0
        except Exception:  # pragma: no cover - defensive
            return 0.0

    def _verify_eeprom_legacy(self) -> bool:
        """Confere a EEPROM contra o ``frq*.cfg`` (como ``download_channels``)."""

        limit = int(getattr(self._cfg, "eeprom_verify", -1) or 0)
        if limit < 0 or self._eeprom_verified:
            return True
        freqs = self._get_channel_frequencies()
        if not freqs:
            return True
        external = float(
            getattr(self._frequency_program, "external_lo_mhz", 0.0) or 0.0
        )
        indices = list(range(len(freqs)))
        if 0 < limit < len(indices):
            step = max(1, len(indices) // limit)
            indices = indices[::step][:limit]

        mismatches = 0
        verified: dict[int, float] = {}
        if self._if_init_correction is None:
            self._if_init_correction = self._legacy_if_init_correction()
        self._drain_serial()
        self._serial.write("D1\r")
        time.sleep(0.05)
        self._drain_serial()
        try:
            for index in indices:
                sky = float(freqs[index])
                expected = abs(external - sky) if external > 0.0 else sky
                tuner = self._read_fr(index + 1)
                if tuner is None:
                    logprintf(1, "EEPROM: sem resposta no canal %d", index + 1)
                    mismatches += 1
                    continue
                if abs(tuner - expected) > 1.01 * LEGACY_SYNTH_STEP:
                    logprintf(
                        0,
                        "EEPROM: canal %d esperado tuner %.3f MHz, lido %.3f MHz",
                        index + 1,
                        expected,
                        tuner,
                    )
                    mismatches += 1
                    continue
                verified[index] = abs(external - tuner) if external > 0.0 else tuner
        finally:
            try:
                self._serial.write("D0\r")
                self._drain_serial()
            except Exception:  # pragma: no cover - defensive
                pass

        if mismatches:
            logprintf(
                0,
                "EEPROM divergente em %d canal(is); rode callisto-frequencies",
                mismatches,
            )
            return False
        updated = list(freqs)
        for index, value in verified.items():
            updated[index] = value
        self._channel_frequencies_cache = updated
        self._eeprom_verified = True
        logprintf(2, "EEPROM verificada (%d canais lidos)", len(indices))
        return True

    def _legacy_acquisition_loop(self) -> None:
        """Laço contínuo: 10 bits em 4 hex, sem ``P2`` por varredura."""

        freqs = self._get_channel_frequencies()
        samples_per_sweep = max(
            1, len(freqs) if freqs else int(self._cfg.nchannels or 1)
        )
        in_message = False
        message: list[str] = []
        nibbles: list[str] = []
        samples = bytearray()
        in_data = False
        first_sample_us: int | None = None
        last_activity = time.time()
        watchdog_s = max(60.0, samples_per_sweep / 100.0 * 3.0)

        while not self._acq_stop.is_set() and not self._stop_event.is_set():
            ch = (
                self._pending_chars.popleft()
                if self._pending_chars
                else self._serial.read_char(timeout=0.5)
            )
            if ch is None:
                if time.time() - last_activity > watchdog_s:
                    logprintf(
                        1,
                        "No legacy data for %.0fs; check receiver state",
                        watchdog_s,
                    )
                    last_activity = time.time()
                continue

            if in_message:
                if ch == MESSAGE_END:
                    text = "".join(message)
                    in_message = False
                    message.clear()
                    if text:
                        logprintf(3, "Firmware message: %s", text)
                    continue
                if len(message) < MAX_MESSAGE:
                    message.append(ch)
                continue

            if ch == MESSAGE_START:
                in_message = True
                message.clear()
                continue
            # O '2' é marcador de início de bloco só fora dos dados; dentro
            # do fluxo ele é um nibble hex válido (palavras 2xxx).
            if not in_data and ch == DATA_START:
                in_data = True
                continue
            if in_data and ch == DATA_END:
                in_data = False
                nibbles.clear()
                continue
            if ch == EEPROM_READY:
                continue
            if ch not in _HEX_DIGITS:
                logprintf(3, "Unexpected character %r outside legacy data", ch)
                continue
            if not in_data:
                # Marcador perdido: tolera o primeiro nibble hex.
                in_data = True

            last_activity = time.time()
            if first_sample_us is None:
                first_sample_us = get_usecs()
            nibbles.append(ch)
            if len(nibbles) < LEGACY_HEX_DIGITS:
                continue
            value = int("".join(nibbles), 16)
            nibbles.clear()
            if value == LEGACY_END_MARKER:
                continue
            if value & ~LEGACY_MAX_VALUE:
                logprintf(3, "Invalid 10-bit value 0x%04X ignored", value)
                continue
            samples.append((value >> 2) & 0xFF)
            if len(samples) >= samples_per_sweep:
                ts_us = first_sample_us or get_usecs()
                try:
                    self._writer.submit(bytes(samples), ts_us)
                except Exception as exc:  # pragma: no cover - defensive
                    logprintf(1, "Failed to submit legacy sweep: %s", exc)
                samples = bytearray()
                first_sample_us = None

        if samples:
            logprintf(
                2,
                "Discarding partial legacy sweep of %d/%d samples",
                len(samples),
                samples_per_sweep,
            )

    # --- high-level actions used by the control protocol -----------------

    def _start_legacy_recording(self) -> None:
        """Inicia o modo contínuo canônico (``S1``+``GE``, 10 bits)."""

        logprintf(2, "Starting legacy continuous recording (S1+GE)")
        if not self._open_serial():
            return
        if not self._serial_handshake():
            logprintf(0, "Aborting start: receiver did not respond to handshake", None)
            self._close_serial()
            return
        if not self._verify_eeprom_legacy():
            logprintf(0, "Aborting start: EEPROM does not match frq file", None)
            self._close_serial()
            return
        if not self._start_legacy_stream():
            logprintf(
                0,
                "Aborting start: receiver did not acknowledge legacy program",
                None,
            )
            self._close_serial()
            return
        try:
            self._writer.start_run(
                get_usecs(),
                focuscode=self._effective_focuscode(),
                agclevel=int(getattr(self._cfg, "agclevel", 0) or 0),
                pixel_rate=self._pixel_rate(),
            )
        except Exception as exc:  # pragma: no cover - defensive
            logprintf(1, "Could not start legacy writer: %s", exc)
            self._close_serial()
            return
        self._acq_stop.clear()
        self._acq_thread = threading.Thread(
            target=self._legacy_acquisition_loop,
            name="callisto-legacy-acquisition",
            daemon=True,
        )
        self._acq_thread.start()
        self._state = RUNNING

    def _stop_legacy_recording(self) -> None:
        """Para a máquina de estados, drena o laço e grava o buffer parcial."""

        if self._state == STOPPED:
            return
        logprintf(2, "Stopping legacy recording")
        if self._timer_preread_s > 0.0:
            try:
                time.sleep(self._timer_preread_s)
            except Exception:  # pragma: no cover - defensive
                pass
        if self._serial is not None:
            try:
                self._serial.write("GD\r")
            except Exception:  # pragma: no cover - defensive
                pass
        self._acq_stop.set()
        if self._acq_thread is not None:
            self._acq_thread.join(timeout=5.0)
            self._acq_thread = None
        try:
            self._writer.close_run()
        except Exception as exc:  # pragma: no cover - defensive
            logprintf(1, "Failed to finalise legacy writer: %s", exc)
        if self._serial is not None:
            try:
                self._serial.write("S0\r")
                deadline = time.time() + max(5.0, self._timeout_hexdata_s + 30.0)
                seen: list[str] = []
                while time.time() < deadline:
                    ch = self._serial.read_char(timeout=0.2)
                    if ch is None:
                        continue
                    seen.append(ch)
                    if len(seen) > 512:
                        del seen[:-256]
                    if "$CRX:Stopped" in "".join(seen):
                        logprintf(2, "Receiver acknowledged stop ($CRX:Stopped)", None)
                        break
            except Exception as exc:  # pragma: no cover - defensive
                logprintf(1, "Failed to send stop command: %s", exc)
            self._close_serial()
        self._state = STOPPED

    def start_recording(self) -> None:
        if self._state == RUNNING:
            return
        if self._legacy_mode:
            self._start_legacy_recording()
            return
        logprintf(2, "Starting recording (Python daemon)")
        if not self._open_serial():
            return
        if not self._serial_handshake():
            # Do not keep running in a "zombie" acquisition state when
            # the receiver does not respond at all. We log a clear
            # error, close the port and keep the daemon in STOPPED
            # state so that schedulers or operators can retry later.
            logprintf(0, "Aborting start: receiver did not respond to handshake", None)
            self._close_serial()
            return
        if not self._start_acquisition_stream():
            logprintf(
                0,
                "Aborting start: receiver did not acknowledge the acquisition program",
                None,
            )
            self._close_serial()
            return
        # Cria o arquivo HDF5 com a estrutura antes de receber dados.
        try:
            self._writer.start_run(get_usecs())
        except Exception as exc:  # pragma: no cover - defensive
            logprintf(1, "Could not create HDF5 file at start: %s", exc)
        self._acq_stop.clear()
        self._acq_thread = threading.Thread(
            target=self._acquisition_loop,
            name="callisto-acquisition",
            daemon=True,
        )
        self._acq_thread.start()
        self._state = RUNNING

    def stop_recording(self) -> None:
        if self._state == STOPPED:
            return
        if self._legacy_mode:
            self._stop_legacy_recording()
            return
        logprintf(2, "Stopping recording (Python daemon)")
        try:
            self._writer.close_run()
        except Exception as exc:  # pragma: no cover - defensive
            logprintf(1, "Failed to finalise HDF5 run: %s", exc)
        # Honour legacy timerpreread by waiting a short, configurable
        # period before actually signalling the acquisition thread to
        # stop. This mirrors the idea of letting pending reads
        # complete before shutdown or mode changes.
        if getattr(self, "_timer_preread_s", 0.0) > 0.0:
            try:
                time.sleep(self._timer_preread_s)
            except Exception:  # pragma: no cover - defensive
                pass
        self._acq_stop.set()
        if self._acq_thread is not None:
            self._acq_thread.join(timeout=2.0)
            self._acq_thread = None
        # After signalling stop and waiting for the acquisition loop to
        # finish, ask the firmware to stop measuring and give the serial
        # path a chance to drain remaining data according to
        # timeouthexdata before closing the transport.
        if self._serial is not None:
            try:
                self._serial.write("S0\r")
                confirmed = False
                deadline = time.time() + max(5.0, self._timeout_hexdata_s + 30.0)
                seen: list[str] = []
                while time.time() < deadline:
                    ch = self._serial.read_char(timeout=0.2)
                    if ch is None:
                        continue
                    seen.append(ch)
                    if len(seen) > 512:
                        del seen[:-256]
                    if "$CRX:Stopped" in "".join(seen):
                        confirmed = True
                        break
                if confirmed:
                    logprintf(2, "Receiver acknowledged stop ($CRX:Stopped)", None)
                else:
                    logprintf(
                        1,
                        "No '$CRX:Stopped' response after S0 (receiver may be "
                        "busy with the current sweep)",
                        None,
                    )
            except Exception as exc:  # pragma: no cover - defensive
                logprintf(1, "Failed to send stop command: %s", exc)
        self._close_serial()
        self._state = STOPPED

    def _collect_samples(self, nchan: int, timeout: float) -> bytes:
        """Lê um único sweep do fluxo ``%4`` até completar *nchan* amostras."""

        samples = bytearray()
        nibbles: list[str] = []
        in_message = False
        after_message = False
        message: list[str] = []
        deadline = time.time() + max(1.0, float(timeout))

        while len(samples) < nchan and time.time() < deadline:
            ch = self._serial.read_char(timeout=0.2)
            if ch is None:
                continue

            if in_message:
                if ch == MESSAGE_END:
                    logprintf(3, "Firmware message: %s", "".join(message))
                    in_message = False
                    message.clear()
                    after_message = True
                elif len(message) < MAX_MESSAGE:
                    message.append(ch)
                continue

            if ch == MESSAGE_START:
                in_message = True
                message.clear()
                continue

            if after_message and ch == DATA_START:
                after_message = False
                continue
            after_message = False

            if ch == EEPROM_READY:
                continue
            if ch == DATA_END:
                nibbles.clear()
                continue
            if ch not in _HEX_DIGITS:
                continue

            nibbles.append(ch)
            if len(nibbles) < DATA_HEX_DIGITS:
                continue
            samples.append(int("".join(nibbles), 16) & 0xFF)
            nibbles.clear()

        return bytes(samples)

    def set_focus_code(self, code: int | None) -> None:
        """Define o ``focuscode`` (cadeia de RF) usado nas próximas medições.

        ``None`` restaura o valor do ``callisto.cfg``. O código vai como
        ``fsxy`` no início de cada programa (aquisição e overview).
        """

        self._focus_override = None if code is None else int(code)
        efetivo = (
            self._focus_override
            if self._focus_override is not None
            else int(getattr(self._cfg, "focuscode", 0) or 0)
        )
        self._writer.set_rf_state(focuscode=int(efetivo))
        logprintf(2, "Focuscode da sessao: fs%02d", efetivo)

    def _link_commands(self) -> list[str]:
        """Comandos que precedem qualquer programa: ``fs`` (focus) e ``O`` (AGC)."""

        comandos: list[str] = []
        foco = self._focus_override
        efetivo = (
            int(foco)
            if foco is not None
            else int(getattr(self._cfg, "focuscode", 0) or 0)
        )
        # O writer grava o estado efetivo (o pipeline troca o fs sem tocar no
        # callisto.cfg); ``fs`` só vai no fio quando há override.
        self._writer.set_rf_state(
            focuscode=efetivo,
            agclevel=int(getattr(self._cfg, "agclevel", 0) or 0),
        )
        if foco is not None:
            comandos.append(f"fs{int(foco):02d}")
        if int(getattr(self._cfg, "agclevel", 0) or 0) > 0:
            comandos.append(f"O{int(self._cfg.agclevel)}")
        return comandos

    def _acquire_overview_sweep(
        self, timeout: float = 180.0, *, keep_open: bool = False
    ) -> list[OVSItem]:
        """Adquire um sweep de banda completa para o spectral overview.

        ``keep_open=True`` deixa a serial aberta para o proximo OVS: reabrir o
        CDC a cada sweep faz o firmware parar de responder depois de alguns.
        """

        start = float(getattr(self._cfg, "overview_start_mhz", 45.0) or 45.0)
        nchan = max(1, int(getattr(self._cfg, "overview_channels", 13120) or 1))
        delay = max(1, int(getattr(self._cfg, "overview_delay_ms", 2) or 1))

        # O sweep do overview é feito no tuner (IF). Garantir que o LO externo
        # do programa de frequências esteja carregado antes de montar o eixo.
        self._get_channel_frequencies()

        if not self._open_serial():
            return []
        try:
            if not self._serial_handshake():
                logprintf(0, "Overview aborted: no handshake", None)
                return []
            self._drain_serial()
            program = [
                *self._link_commands(),
                "T0",
                f"M{delay}",
                f"F0{start:07.3f}",
                f"L{nchan}",
                DATA_FORMAT_HEX8,
            ]
            logprintf(2, "Overview program: %s", " ".join(program))
            for command in program:
                self._serial.write(f"{command}\r")
                time.sleep(0.05)
            self._serial.write("P2\r")
            time.sleep(0.05)
            self._serial.write("S1\r")
            self._overview_started_epoch = int(time.time())

            samples = self._collect_samples(nchan, timeout)
            if len(samples) < nchan:
                logprintf(
                    1,
                    "Overview incomplete: %d/%d samples",
                    len(samples),
                    nchan,
                )
                return []
            step = 0.0625  # resolução do sintetizador (62.5 kHz)
            tuner = [start + index * step for index in range(len(samples))]
            freqs = sky_frequencies(tuner, self._external_lo_mhz)
            if self._external_lo_mhz > 0.0:
                logprintf(
                    2,
                    "Overview axis: tuner %.3f-%.3f MHz -> RF %.3f-%.3f MHz "
                    "(LO %.3f MHz)",
                    tuner[0],
                    tuner[-1],
                    freqs[0],
                    freqs[-1],
                    self._external_lo_mhz,
                )
            return [
                OVSItem(freq=freqs[index], value=int(value))
                for index, value in enumerate(samples)
            ]
        except Exception as exc:  # pragma: no cover - defensive
            logprintf(0, "Spectral overview failed: %s", exc)
            return []
        finally:
            if not keep_open:
                self._close_serial()

    def overview_once(self) -> bool:
        """Executa um spectral overview e persiste o resultado em HDF5.

        A aquisição contínua, se estiver ativa, é pausada e retomada em
        volta do sweep: o controlador serial é único.

        Returns
        -------
        bool
            ``True`` quando o sweep foi adquirido e gravado.
        """

        logprintf(2, "Starting one-shot spectral overview (Python daemon)")
        was_running = self._state == RUNNING
        if was_running:
            self.stop_recording()
        salvo = False
        try:
            points = self._acquire_overview_sweep(keep_open=True)
            if points:
                started = self._overview_started_epoch or int(time.time())
                self._writer.save_overview_hdf5(
                    points, int(time.time()), t_start_epoch=started
                )
                logprintf(2, "Spectral overview saved (%d channels)", len(points))
                salvo = True
            else:
                logprintf(1, "Spectral overview produced no data", None)
        finally:
            self._state = OVERVIEW
            if was_running:
                self.start_recording()
        return salvo

    def overview_continuous(
        self, count: int | None = None, interval_s: float = 0.0
    ) -> bool:
        """Executa overviews em sequência até ``overview_off`` (ou *count*).

        Devolve ``False`` quando o backend HDF5 não está disponível.
        """

        if self._ovs_thread is not None and self._ovs_thread.is_alive():
            return True
        if not self._writer.hdf5_init():
            return False
        self._ovs_stop.clear()
        self._ovs_thread = threading.Thread(
            target=self._overview_loop,
            args=(count, interval_s),
            name="callisto-overview",
            daemon=True,
        )
        self._ovs_thread.start()
        logprintf(
            2,
            "Continuous overview started (count=%s, interval=%.1fs)",
            "unlimited" if count is None else count,
            interval_s,
        )
        return True

    def _overview_loop(self, count: int | None, interval_s: float) -> None:
        executed = 0
        while not self._ovs_stop.is_set() and not self._stop_event.is_set():
            if count is not None and executed >= count:
                break
            self.overview_once()
            executed += 1
            if self._ovs_stop.wait(timeout=max(0.0, interval_s)):
                break
        logprintf(2, "Continuous overview finished after %d cycle(s)", executed)

    def overview_off(self) -> None:
        logprintf(2, "Stopping continuous overview (Python daemon)")
        self._ovs_stop.set()
        thread = self._ovs_thread
        if thread is not None:
            thread.join(timeout=10.0)
            self._ovs_thread = None
        if self._state == OVERVIEW and self._acq_thread is None:
            self._state = STOPPED

    # --- scheduler --------------------------------------------------------

    def _apply_schedule_action(self, entry: ScheduleEntry) -> None:
        if entry.action == 3:
            self.start_recording()
        elif entry.action == 0:
            self.stop_recording()
        elif entry.action == 8:
            self.overview_once()

    @staticmethod
    def _select_due_entries(
        schedule: list[ScheduleEntry],
        t_sec: int,
        applied: set[int],
        first_pass: bool,
    ) -> tuple[list[int], set[int]]:
        """Seleciona as entradas devidas para ``t_sec``.

        Na primeira passada, entradas antigas do dia são descartadas em vez de
        executadas em bloco: apenas o grupo com o maior ``t`` já vencido é
        aplicado (é o estado vigente). Retorna ``(devidas, descartadas)``.
        """

        due = [
            idx
            for idx, entry in enumerate(schedule)
            if idx not in applied and t_sec >= entry.t
        ]
        skipped: set[int] = set()
        if first_pass and due:
            latest = max(schedule[idx].t for idx in due)
            skipped = {idx for idx in due if schedule[idx].t < latest}
            due = [idx for idx in due if schedule[idx].t >= latest]
        return due, skipped

    def _scheduler_loop(self) -> None:
        applied: set[int] = set()
        first_pass = True
        last_t_sec = -1
        while not self._stop_event.is_set():
            now = time.gmtime()
            t_sec = now.tm_hour * 3600 + now.tm_min * 60 + now.tm_sec
            if t_sec < last_t_sec:  # virada do dia (UTC)
                applied.clear()
            last_t_sec = t_sec

            due, skipped = self._select_due_entries(
                self._schedule, t_sec, applied, first_pass
            )
            applied |= skipped
            for idx in due:
                entry = self._schedule[idx]
                logprintf(
                    2,
                    "Applying schedule entry t=%d action=%d",
                    entry.t,
                    entry.action,
                )
                self._apply_schedule_action(entry)
                applied.add(idx)
            first_pass = False
            self._stop_event.wait(timeout=SCHEDULE_CHECK_INTERVAL)

    # --- TCP control server ----------------------------------------------

    def _handle_client(self, conn: socket.socket, addr: tuple[str, int]) -> None:
        logprintf(2, "Client connected from %s:%d", addr[0], addr[1])
        with conn:
            # Banner similar to legacy daemon
            conn.sendall(b"e-Callisto for Python\n")
            f = conn.makefile("rwb", buffering=0)
            try:
                while not self._stop_event.is_set():
                    line = f.readline()
                    if not line:
                        break
                    try:
                        text = line.decode("ascii", errors="ignore")
                    except Exception:
                        continue
                    resp = app_control.process_client_command(
                        text,
                        self.start_recording,
                        self.stop_recording,
                        self.overview_once,
                        self.overview_continuous,
                        self.overview_off,
                    )
                    if resp is None:
                        break
                    f.write(resp.encode("ascii", errors="ignore"))
            finally:
                try:
                    f.flush()
                except Exception:  # pragma: no cover - best effort
                    pass
        logprintf(2, "Client disconnected from %s:%d", addr[0], addr[1])

    def _server_loop(self) -> bool:
        if self._cfg.net_port <= 0:
            logprintf(2, "net_port not configured; TCP control server disabled")
            return True
        srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            srv.bind(("0.0.0.0", int(self._cfg.net_port)))
            srv.listen(5)
        except OSError as exc:
            # A raw traceback here is useless for the operator: the usual
            # cause is another daemon (or a stale test) holding the port.
            logprintf(
                0,
                "Cannot bind TCP control port %d: %s (another daemon running?)",
                int(self._cfg.net_port),
                exc,
            )
            srv.close()
            return False
        logprintf(
            2, "Python Callisto TCP control server listening on %d", self._cfg.net_port
        )
        with srv:
            while not self._stop_event.is_set():
                try:
                    srv.settimeout(1.0)
                    conn, addr = srv.accept()
                except OSError:
                    continue
                threading.Thread(
                    target=self._handle_client, args=(conn, addr), daemon=True
                ).start()
        return True

    # --- public API -------------------------------------------------------

    def serve_forever(self) -> int:
        """Run scheduler and TCP server loops until stopped.

        This call blocks and is intended to be the main entry point for
        the pure-Python daemon mode.
        """

        logprintf(2, "Starting Python Callisto daemon: net_port=%d", self._cfg.net_port)
        sched_thread = threading.Thread(target=self._scheduler_loop, daemon=True)
        sched_thread.start()

        server_ok = True
        try:
            server_ok = self._server_loop()
        finally:
            self._stop_event.set()
            sched_thread.join(timeout=2.0)
        return 0 if server_ok else 1


def _python_daemon_main() -> int:
    """Entry point for the pure-Python daemon.

    The current working directory is expected to be the configuration
    directory, as ensured by :mod:`callisto.cli`.
    """

    cfg_path = os.environ.get("CALLISTO_CONFIG") or os.path.abspath("callisto.cfg")
    cfg_path = os.path.abspath(cfg_path)
    cfg = load_config(cfg_path)

    sched_path = os.path.join(os.path.dirname(cfg_path), cfg.schedulefile)
    schedule = load_schedule_file(sched_path)

    # Ensure FITS/HDF5 backends can be initialised on demand.
    cfg = cfg.model_copy(
        update={
            "datadir": cfg.datadir or os.getcwd(),
            "ovsdir": cfg.ovsdir or cfg.datadir or os.getcwd(),
        }
    )

    # Set up file logging in addition to stderr so that daemon activity
    # is persisted even when run under a service manager.
    try:
        logfile = setup_file_logging(cfg.logdir)
        logprintf(2, "File logging initialised at %s", logfile)
    except Exception as exc:  # pragma: no cover - depends on FS/permissions
        logprintf(1, "File logging disabled: %s", exc)

    daemon = _PythonDaemon(cfg, schedule, base_dir=os.path.dirname(cfg_path))
    return daemon.serve_forever()


def _import_legacy_main() -> Callable[[], int | None]:
    """Best-effort import of the legacy ``ecallisto.main`` function.

    If the external module is unavailable, the pure-Python daemon is
    used instead. This allows development and tests to run without the
    Debian package installed.
    """

    try:  # pragma: no cover - depends on system packages
        from ecallisto import main as _legacy_main  # type: ignore[import]

        return _legacy_main
    except Exception:  # pragma: no cover - fallback to Python daemon
        return _python_daemon_main


def main() -> int:
    """Execute the daemon and return a POSIX exit code.

    The implementation is resolved at call time instead of import time so
    that a legacy ``ecallisto`` package installed later (or a monkeypatched
    ``_python_daemon_main`` in tests) is actually honoured.
    """

    daemon_main = _import_legacy_main()
    result = daemon_main()
    return int(result) if result is not None else 0
