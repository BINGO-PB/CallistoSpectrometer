"""tests/unit/test_runtime_legacy.py

Testes do modo contínuo canônico (S1+GE, 10 bits) com backend falso.

Copyright BINGO Collaboration
Last modified: 2026-12-01
"""

from __future__ import annotations

import time
from pathlib import Path

import pytest

import callisto.runtime as runtime
from callisto.domain import Config


class _FakeLegacySerial:
    """Entrega ``$CRX:Started`` e palavras de 10 bits em 4 hex."""

    def __init__(self, sweeps: list[list[int]], nchan: int) -> None:
        self._buffer = ""
        self._nchan = nchan
        self._sweeps = sweeps
        self.writes: list[str] = []

    def start(self, port: str, baudrate: int = 115200) -> bool:
        return True

    def stop(self) -> None:
        pass

    def _payload(self) -> str:
        words: list[str] = []
        for sweep in self._sweeps:
            for value in sweep:
                words.append(f"{value & 0x3FF:04X}")
        return "$CRX:Started\r2" + "".join(words)

    def write(self, payload: str) -> None:
        self.writes.append(payload)
        if payload == "GE\r":
            self._buffer += self._payload()
        elif "S0\r" in payload or payload == "GD\r":
            self._buffer += "$CRX:Stopped\r"

    def read_char(self, timeout: float = 1.0) -> str | None:
        if not self._buffer:
            return None
        char, self._buffer = self._buffer[0], self._buffer[1:]
        return char


class _FakeLegacyWriter:
    """Captura as varreduras enviadas pelo laço canônico."""

    def __init__(self, **kwargs) -> None:
        self.config = kwargs.get("config")
        self.sweeps: list[tuple[bytes, int]] = []
        self.started: tuple[int, int, int] | None = None
        self.closed = False

    def set_rf_state(self, **kwargs) -> None:
        pass

    def hdf5_init(self) -> bool:
        return True

    def save_overview_hdf5(self, *args, **kwargs) -> None:
        pass

    def start_run(
        self,
        ts_us: int,
        focuscode: int | None = None,
        agclevel: int | None = None,
        pixel_rate: int | None = None,
    ) -> None:
        self.started = (int(focuscode or 0), int(agclevel or 0), int(pixel_rate or 0))

    def submit(self, sweep: bytes, ts_us: int) -> None:
        self.sweeps.append((bytes(sweep), int(ts_us)))

    def write_data_buffer(self, sweep: bytes, ts_us: int) -> None:
        self.submit(sweep, ts_us)

    def close_run(self) -> None:
        self.closed = True


def _frq(tmp_path: Path, nchan: int = 4) -> Path:
    lines = [
        "[target]=CALLISTO",
        f"[number_of_measurements_per_sweep]={nchan}",
        "[number_of_sweeps_per_second]=2",
        "[external_lo]=1760.0",
    ]
    for index in range(nchan):
        lines.append(f"[{index + 1:04d}]={900.0 + index:09.3f},0")
    path = tmp_path / "frq_test.cfg"
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def test_legacy_program_and_10bit_samples(tmp_path, monkeypatch) -> None:
    """S1+GE envia GS/T/O/C/FS/L e recebe 10 bits sem pedir P2."""

    sweeps = [
        [400, 404, 408, 412],
        [416, 420, 424, 428],
    ]
    serial = _FakeLegacySerial(sweeps, nchan=4)
    monkeypatch.setattr(runtime, "LegacyWriterEngine", _FakeLegacyWriter)
    daemon = runtime._PythonDaemon(
        Config(
            datadir=str(tmp_path / "data"),
            ovsdir=str(tmp_path / "ovs"),
            logdir=str(tmp_path / "log"),
            frqfile=str(_frq(tmp_path, 4)),
            acquisition_mode="legacy",
            eeprom_verify=-1,
            filetime=60,
            focuscode=63,
            agclevel=50,
            clocksource=1,
            chargepump=1,
            nchannels=4,
        ),
        schedule=[],
        base_dir=str(tmp_path),
        serial_backend=serial,
    )
    writer = daemon._writer

    daemon.start_recording()
    deadline = time.time() + 3.0
    while len(writer.sweeps) < 2 and time.time() < deadline:
        time.sleep(0.02)
    daemon.stop_recording()

    assert len(writer.sweeps) == 2
    expected = [[100, 101, 102, 103], [104, 105, 106, 107]]
    assert [list(writer.sweeps[0][0]), list(writer.sweeps[1][0])] == expected
    assert writer.started == (63, 50, 8)
    assert "GS10799\r" in serial.writes
    assert "T1O050C1\r" in serial.writes
    assert "FS6362\r" in serial.writes
    assert "L4\r" in serial.writes
    assert "S1\r" in serial.writes
    assert "GE\r" in serial.writes
    assert "P2\r" not in serial.writes
    assert writer.closed


class _FakeFirmwareSerial:
    """Responde ``?``/``FRx`` com frequências de tuner determinísticas."""

    def __init__(
        self, tuners: dict[int, float | str], *, version: str = "$CRX:V1.8 / test"
    ) -> None:
        self._tuners = tuners
        self._version = version
        self._buffer = ""
        self.writes: list[str] = []

    def start(self, port: str, baudrate: int = 115200) -> bool:
        return True

    def stop(self) -> None:
        pass

    def write(self, payload: str) -> None:
        self.writes.append(payload)
        if payload.startswith("?"):
            self._buffer += f"{self._version}\r"
            return
        if payload.startswith("FR"):
            channel = int(payload[2:].strip())
            tuner = self._tuners.get(channel)
            if tuner is None:
                return
            text = tuner if isinstance(tuner, str) else f"{tuner:.3f}"
            sep = "~" if self._version.startswith("$CRX:ChargePump=") else "="
            self._buffer += f"$CRX:Frequency{sep}{text}MHz\r"

    def read_char(self, timeout: float = 1.0) -> str | None:
        if not self._buffer:
            return None
        char, self._buffer = self._buffer[0], self._buffer[1:]
        return char


def test_eeprom_verification_matches_and_updates_axis(tmp_path) -> None:
    serial = _FakeFirmwareSerial({1: 860.0, 2: 859.0, 3: 858.0, 4: 857.0})
    daemon = runtime._PythonDaemon(
        Config(
            datadir=str(tmp_path / "data"),
            ovsdir=str(tmp_path / "ovs"),
            frqfile=str(_frq(tmp_path, 4)),
            acquisition_mode="legacy",
            eeprom_verify=0,
            nchannels=4,
            low_band=171.0,
            mid_band=450.0,
        ),
        schedule=[],
        base_dir=str(tmp_path),
        serial_backend=serial,
    )
    assert daemon._verify_eeprom_legacy() is True
    assert daemon._channel_frequencies_cache == pytest.approx(
        [900.0, 901.0, 902.0, 903.0]
    )
    assert "D1\r" in serial.writes
    assert "D0\r" in serial.writes


def test_eeprom_verification_aborts_on_mismatch(tmp_path) -> None:
    serial = _FakeFirmwareSerial({1: 861.0, 2: 859.0, 3: 858.0, 4: 857.0})
    daemon = runtime._PythonDaemon(
        Config(
            datadir=str(tmp_path / "data"),
            ovsdir=str(tmp_path / "ovs"),
            frqfile=str(_frq(tmp_path, 4)),
            acquisition_mode="legacy",
            eeprom_verify=0,
            nchannels=4,
        ),
        schedule=[],
        base_dir=str(tmp_path),
        serial_backend=serial,
    )
    assert daemon._verify_eeprom_legacy() is False


def test_read_fr_interprete_decimal_sem_zeros_a_esquerda(tmp_path) -> None:
    # O firmware manda "825.58" para 825,058 MHz (eeprom.c).
    serial = _FakeFirmwareSerial({1: "825.58"})
    daemon = runtime._PythonDaemon(
        Config(
            datadir=str(tmp_path / "data"),
            ovsdir=str(tmp_path / "ovs"),
            frqfile=str(_frq(tmp_path, 4)),
            acquisition_mode="legacy",
            eeprom_verify=-1,
        ),
        schedule=[],
        base_dir=str(tmp_path),
        serial_backend=serial,
    )
    assert daemon._read_fr(1) == pytest.approx(825.058)


def test_read_fr_corrige_if_init_do_firmware_15(tmp_path) -> None:
    # Firmware 1.5 responde com IF_INIT 37,75 (0,05 MHz abaixo do real).
    serial = _FakeFirmwareSerial({1: "899.950"}, version="$CRX:ChargePump=On")
    daemon = runtime._PythonDaemon(
        Config(
            datadir=str(tmp_path / "data"),
            ovsdir=str(tmp_path / "ovs"),
            frqfile=str(_frq(tmp_path, 4)),
            acquisition_mode="legacy",
            eeprom_verify=-1,
        ),
        schedule=[],
        base_dir=str(tmp_path),
        serial_backend=serial,
    )
    assert daemon._read_fr(1) == pytest.approx(900.0)
