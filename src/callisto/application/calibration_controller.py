"""callisto/application/calibration_controller.py

High-level calibration unit (CalU) controller for the D25 serial interface.

This module implements the control protocol for the calibration unit
connected via D25 serial cable, using the CtrlRelais_V1.ino firmware.
Supports antenna selection, calibration injection, noise source control,
and thermal load switching.

The calibration unit commands are:
- ant: Switch to antenna input
- cal: Inject calibration signal
- hot: Inject hot load (Texcess)
- warm: Inject warm load (Texcess-6dB)
- ns-on: Enable noise source
- ns-off: Disable noise source
- -v: Get firmware version
- -h: Get help text

Firmware behaviour that this module has to live with (see
``rescue/CtrlRelais_V1.ino``):

- only ``-v`` and ``-h`` answer; the relay commands are silent, so a command
  is considered accepted when the write succeeds and the state is confirmed
  by observation of the unit (LED/spectrum), not by an acknowledgement;
- the sketch matches commands with ``String::startsWith`` and keeps a pulse
  based relay drive, therefore this class tracks the logical state itself and
  never assumes it can read it back;
- the noise source (``ns-on``/``ns-off``) is the only level-driven output, so it
  must be explicitly switched off before the unit is left alone.

Copyright BINGO Collaboration
Last modified: 2026-11-13
"""

from __future__ import annotations

import time
from collections.abc import Callable
from enum import Enum


class CalibrationCommand(Enum):
    """Calibration unit commands."""

    ANTENNA = "ant"
    CALIBRATION = "cal"
    HOT_LOAD = "hot"
    WARM_LOAD = "warm"
    NOISE_ON = "ns-on"
    NOISE_OFF = "ns-off"
    VERSION = "-v"
    HELP = "-h"


class CalibrationController:
    """Control a calibration unit via D25 serial interface.

    This class manages communication with the Arduino Micro running
    CtrlRelais_V1.ino firmware, which controls RF switches and thermal
    loads for calibration of radio astronomy receivers.

    Parameters
    ----------
    write_callback : Callable[[str], None]
        Function to write data to the serial port. Typically the
        AsyncSerialBackend.write method.
    read_callback : Callable[[float], str | None]
        Function to read data from the serial port. Typically the
        AsyncSerialBackend.read_char method.
    logger : Callable[[int, str, object | None], None]
        Logging callback with signature (level, msg, extra).
    """

    def __init__(
        self,
        write_callback: Callable[[str], None],
        read_callback: Callable[[float], str | None],
        logger: Callable[[int, str, object | None], None],
    ) -> None:
        self._write = write_callback
        self._read = read_callback
        self._logger = logger
        self._active_source: CalibrationCommand | None = None
        self._noise_enabled = False

    @property
    def active_source(self) -> CalibrationCommand | None:
        """Last source selection sent to the unit, as tracked in software.

        Returns
        -------
        CalibrationCommand | None
            The last successful relay command, or ``None`` before any.
        """
        return self._active_source

    @property
    def active_source_name(self) -> str:
        """Human readable name of the tracked source (``unknown`` initially)."""
        if self._active_source is None:
            return "unknown"
        return self._active_source.value

    def select_antenna(self) -> bool:
        """Switch calibration unit to antenna input.

        Returns
        -------
        bool
            True if command was sent successfully.
        """
        return self._send_command(CalibrationCommand.ANTENNA)

    def inject_calibration(self) -> bool:
        """Inject calibration signal (noise source at reference level).

        Returns
        -------
        bool
            True if command was sent successfully.
        """
        return self._send_command(CalibrationCommand.CALIBRATION)

    def inject_hot_load(self) -> bool:
        """Inject hot load (Texcess, full temperature excess).

        Returns
        -------
        bool
            True if command was sent successfully.
        """
        return self._send_command(CalibrationCommand.HOT_LOAD)

    def inject_warm_load(self) -> bool:
        """Inject warm load (Texcess-6dB, reduced temperature excess).

        Returns
        -------
        bool
            True if command was sent successfully.
        """
        return self._send_command(CalibrationCommand.WARM_LOAD)

    def enable_noise_source(self) -> bool:
        """Enable internal noise source (keep relay closed).

        Returns
        -------
        bool
            True if command was sent successfully.
        """
        success = self._send_command(CalibrationCommand.NOISE_ON)
        if success:
            self._noise_enabled = True
        return success

    def disable_noise_source(self) -> bool:
        """Disable internal noise source (open relay).

        Returns
        -------
        bool
            True if command was sent successfully.
        """
        success = self._send_command(CalibrationCommand.NOISE_OFF)
        if success:
            self._noise_enabled = False
        return success

    def get_version(self) -> str | None:
        """Query firmware version from the calibration controller.

        Returns
        -------
        str | None
            Firmware version string, or None if unable to query.
        """
        self._send_command(CalibrationCommand.VERSION)
        return self._read_response(timeout=0.5)

    def get_help(self, max_lines: int = 32, overall_timeout: float = 3.0) -> str | None:
        """Query the command list from the calibration controller.

        The firmware prints one line per command and gives no terminator, so
        the read stops on the first idle interval, on ``max_lines`` or on
        ``overall_timeout``, whichever comes first.

        Parameters
        ----------
        max_lines : int
            Upper bound of lines to collect.
        overall_timeout : float
            Wall clock budget for the whole answer, in seconds.

        Returns
        -------
        str | None
            Help text with available commands, or None if unable to query.
        """
        if not self._send_command(CalibrationCommand.HELP):
            return None
        deadline = time.monotonic() + overall_timeout
        response_lines: list[str] = []
        while len(response_lines) < max_lines and time.monotonic() < deadline:
            line = self._read_response(timeout=0.2)
            if line is None:
                break
            response_lines.append(line)
        return "\n".join(response_lines) if response_lines else None

    def send_raw(self, text: str, terminator: str = "\n") -> bool:
        """Send a command verbatim, bypassing the enum.

        Intended for bench work (probing undocumented commands, reproducing a
        sequence seen on a logic analyser). No state is updated, because the
        effect is unknown.

        Parameters
        ----------
        text : str
            Payload to send.
        terminator : str
            Appended when ``text`` does not already end with CR or LF.

        Returns
        -------
        bool
            True if the payload was written.
        """
        payload = text if text.endswith(("\n", "\r")) else text + terminator
        try:
            self._write(payload)
            self._logger(2, "Sent raw command: %s", payload.strip())
            return True
        except Exception as e:
            self._logger(0, "Failed to send raw command %s: %s", payload, e)
            return False

    def is_noise_enabled(self) -> bool:
        """Query current noise source state.

        Returns
        -------
        bool
            True if noise source is currently enabled.
        """
        return self._noise_enabled

    def _send_command(self, command: CalibrationCommand) -> bool:
        """Send a command to the calibration unit.

        Parameters
        ----------
        command : CalibrationCommand
            The command to send.

        Returns
        -------
        bool
            True if command was sent successfully.
        """
        try:
            self._write(command.value + "\n")
            self._logger(2, "Sent calibration command: %s", command.value)
            self._active_source = command
            return True
        except Exception as e:
            self._logger(
                0, "Failed to send calibration command %s: %s", command.value, e
            )
            return False

    def _read_response(self, timeout: float = 1.0, max_chars: int = 512) -> str | None:
        """Read one line of response from the calibration unit.

        Parameters
        ----------
        timeout : float
            Timeout in seconds for reading each character.
        max_chars : int
            Hard cap so that a noisy or mis-bauded link cannot loop forever.

        Returns
        -------
        str | None
            A complete line (without trailing newline), or None on timeout.
        """
        line: list[str] = []
        try:
            while len(line) < max_chars:
                ch = self._read(timeout)
                if ch is None:
                    if line:
                        return "".join(line).rstrip("\r\n")
                    return None
                if ch in ("\n", "\r"):
                    if line:
                        return "".join(line).rstrip("\r")
                    continue
                line.append(ch)
            self._logger(1, "Response truncated at %d characters", max_chars)
            return "".join(line)
        except Exception as e:
            self._logger(0, "Error reading calibration response: %s", e)
            return None


class CalibrationSequence:
    """Orchestrate a complete calibration sequence.

    A calibration sequence typically involves:
    1. Select antenna to get cold reference (Tcold)
    2. Select hot load or warm load to get hot reference (Thot)
    3. Return to antenna
    4. Optionally enable/disable noise source

    Parameters
    ----------
    controller : CalibrationController
        The calibration unit controller.
    logger : Callable[[int, str, object | None], None]
        Logging callback.
    """

    def __init__(
        self,
        controller: CalibrationController,
        logger: Callable[[int, str, object | None], None],
    ) -> None:
        self._controller = controller
        self._logger = logger

    def calibrate_with_hot_load(self, duration_sec: float = 10.0) -> bool:
        """Execute a calibration sequence with hot load (Texcess).

        Parameters
        ----------
        duration_sec : float
            Duration to hold each load, in seconds.

        Returns
        -------
        bool
            True if sequence completed successfully.
        """
        self._logger(1, "Starting calibration sequence with hot load", None)

        # Get cold reference (antenna)
        if not self._controller.select_antenna():
            self._logger(0, "Failed to select antenna for Tcold", None)
            return False
        self._logger(1, "Acquiring Tcold from antenna", None)
        self._sleep(duration_sec)

        # Get hot reference (hot load)
        if not self._controller.inject_hot_load():
            self._logger(0, "Failed to inject hot load", None)
            return False
        self._logger(1, "Acquiring Thot from hot load", None)
        self._sleep(duration_sec)

        # Return to antenna
        if not self._controller.select_antenna():
            self._logger(0, "Failed to return to antenna", None)
            return False
        self._logger(1, "Calibration sequence complete", None)
        return True

    def run_standard_cycle(self, cold_sec: float = 10.0, hot_sec: float = 10.0) -> bool:
        """Run the calibration cycle defined for the CalU.

        The specification (``CalUandControl-V04.pdf``, MOS-ctrl.pyw) defines a
        Tcold step of 10 s on the antenna, followed by 10 s of Thot with the
        internal noise source powered, and then returns to observation.

        Parameters
        ----------
        cold_sec : float
            Duration of the Tcold step, in seconds.
        hot_sec : float
            Duration of the Thot step, in seconds.

        Returns
        -------
        bool
            True if the unit was left in observation after the cycle.
        """
        self._logger(
            1,
            f"Iniciando ciclo Tcold/Thot ({cold_sec:.1f}s/{hot_sec:.1f}s)",
            None,
        )

        if not self._controller.select_antenna():
            self._logger(0, "Falha ao selecionar antena para Tcold", None)
            return False
        self._logger(1, "Tcold: antena por %.1f s", cold_sec)
        self._sleep(cold_sec)

        if not self._controller.enable_noise_source():
            self._logger(0, "Falha ao ligar a fonte de ruido para Thot", None)
            self._controller.select_antenna()
            return False
        self._logger(1, "Thot: fonte de ruido por %.1f s", hot_sec)
        self._sleep(hot_sec)

        # Ordem da especificacao: primeiro desliga a fonte, depois volta a antena.
        noise_off = self._controller.disable_noise_source()
        antenna = self._controller.select_antenna()
        if not (noise_off and antenna):
            self._logger(0, "Falha ao devolver a unidade ao modo observacao", None)
            return False
        self._logger(1, "Ciclo concluido; unidade em observacao", None)
        return True

    def calibrate_with_warm_load(self, duration_sec: float = 10.0) -> bool:
        """Execute a calibration sequence with warm load (Texcess-6dB).

        Parameters
        ----------
        duration_sec : float
            Duration to hold each load, in seconds.

        Returns
        -------
        bool
            True if sequence completed successfully.
        """
        self._logger(1, "Starting calibration sequence with warm load", None)

        # Get cold reference (antenna)
        if not self._controller.select_antenna():
            self._logger(0, "Failed to select antenna for Tcold", None)
            return False
        self._logger(1, "Acquiring Tcold from antenna", None)
        self._sleep(duration_sec)

        # Get warm reference (warm load)
        if not self._controller.inject_warm_load():
            self._logger(0, "Failed to inject warm load", None)
            return False
        self._logger(1, "Acquiring Twarm from warm load", None)
        self._sleep(duration_sec)

        # Return to antenna
        if not self._controller.select_antenna():
            self._logger(0, "Failed to return to antenna", None)
            return False
        self._logger(1, "Calibration sequence complete", None)
        return True

    # Sintoma do defeito anterior: ``asyncio.run(asyncio.sleep())`` criava e
    # destruia um event loop por espera, o que proibe chamar a sequencia de
    # dentro de um loop assincrono e nao e cancelavel por Ctrl+C com clareza.
    _sleep = staticmethod(time.sleep)


__all__ = [
    "CalibrationCommand",
    "CalibrationController",
    "CalibrationSequence",
]
