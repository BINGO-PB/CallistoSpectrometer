"""tests/unit/test_runtime_overview.py

Teste do spectral overview com backend serial falso (sem hardware).

Copyright BINGO Collaboration
Last modified: 2026-11-28
"""

from __future__ import annotations

from pathlib import Path

import pytest

from callisto.constants import ID_QUERY, RESET_STRING
from callisto.domain import Config
from callisto.runtime import _PythonDaemon


class _FakeSerial:
    """Responde ao handshake e entrega um sweep de ``nchan`` amostras."""

    def __init__(self, nchan: int, value: int = 0x0A) -> None:
        self._buffer = ""
        self._nchan = nchan
        self._value = value
        self.writes: list[str] = []
        self.started = 0
        self.stopped = 0

    def start(self, port: str, baudrate: int = 115200) -> bool:
        self.started += 1
        return True

    def stop(self) -> None:
        self.stopped += 1

    def write(self, payload: str) -> None:
        self.writes.append(payload)
        if payload == RESET_STRING:
            self._buffer += "$CRX:Stopped\r"
        elif payload == "P2\r":
            self._buffer += "$CRX:Started\r2" + f"{self._value:02x}" * self._nchan

    def read_char(self, timeout: float = 1.0) -> str | None:
        if not self._buffer:
            return None
        char, self._buffer = self._buffer[0], self._buffer[1:]
        return char


def test_overview_once_acquires_and_saves_hdf5(tmp_path: Path) -> None:
    h5py = pytest.importorskip("h5py")
    pytest.importorskip("numpy")

    backend = _FakeSerial(nchan=4, value=0x0A)
    cfg = Config(
        datadir=str(tmp_path / "data"),
        ovsdir=str(tmp_path / "ovs"),
        filetime=60,
        frqfile="",
        overview_start_mhz=100.0,
        overview_channels=4,
        overview_delay_ms=2,
    )
    daemon = _PythonDaemon(
        cfg, schedule=[], base_dir=str(tmp_path), serial_backend=backend
    )

    daemon.overview_once()

    files = sorted((tmp_path / "ovs").glob("OVS_*.h5"))
    assert files, "nenhum arquivo OVS gerado"
    with h5py.File(files[0], "r") as handle:
        group_name = "beam_0/band_1/astronomy_data"
        assert group_name in handle
        group = handle[group_name]
        assert group["data"].shape == (1, 4)
        assert group["frequency"][:].tolist() == [
            100.0,
            100.0625,
            100.125,
            100.1875,
        ]
        # 10 dígitos -> 10 * (2500/256 mV) / 25,4 mV/dB = 3,845 dB
        assert group["data"][0].tolist() == pytest.approx([3.844737] * 4, rel=1e-6)
        assert group["time"].shape == (1,)
        assert group.attrs["COLUMNS"] == "frequency_mhz,power_db"
        assert group.attrs["BUNIT"] == "dB"

    assert backend.started == 1
    # A serial fica aberta entre OVS consecutivos (reabrir o CDC a cada
    # sweep fazia o firmware parar de responder).
    assert backend.stopped == 0
    assert "L4\r" in backend.writes
    assert "F0100.000\r" in backend.writes
    assert ID_QUERY in backend.writes


def test_overview_continuous_runs_requested_cycles(tmp_path: Path) -> None:
    h5py = pytest.importorskip("h5py")
    pytest.importorskip("numpy")

    backend = _FakeSerial(nchan=3, value=0x05)
    cfg = Config(
        datadir=str(tmp_path / "data"),
        ovsdir=str(tmp_path / "ovs"),
        filetime=60,
        frqfile="",
        overview_start_mhz=200.0,
        overview_channels=3,
    )
    daemon = _PythonDaemon(cfg, schedule=[], serial_backend=backend)

    assert daemon.overview_continuous(count=2) is True
    assert daemon._ovs_thread is not None
    daemon._ovs_thread.join(timeout=10.0)
    daemon.overview_off()

    files = sorted((tmp_path / "ovs").glob("OVS_*.h5"))
    assert files
    with h5py.File(files[0], "r") as handle:
        data = handle["beam_0/band_1/astronomy_data/data"]
        assert data.shape == (2, 3)


def test_overview_axis_uses_external_lo_1760(tmp_path: Path) -> None:
    """Com LO externo de 1760 MHz o eixo do OVS passa para a RF do céu."""

    h5py = pytest.importorskip("h5py")
    pytest.importorskip("numpy")

    frq = tmp_path / "frq_test.cfg"
    frq.write_text(
        "[external_lo]=1760.000000\n"
        "[number_of_measurements_per_sweep]=4\n"
        "[0001]=0900.000,0\n"
        "[0002]=0901.000,0\n"
        "[0003]=0902.000,0\n"
        "[0004]=0903.000,0\n",
        encoding="utf-8",
    )

    backend = _FakeSerial(nchan=4, value=0x0A)
    cfg = Config(
        datadir=str(tmp_path / "data"),
        ovsdir=str(tmp_path / "ovs"),
        filetime=60,
        frqfile=str(frq),
        overview_start_mhz=45.0,
        overview_channels=4,
    )
    daemon = _PythonDaemon(
        cfg, schedule=[], base_dir=str(tmp_path), serial_backend=backend
    )

    daemon.overview_once()

    files = sorted((tmp_path / "ovs").glob("OVS_*.h5"))
    assert files
    with h5py.File(files[0], "r") as handle:
        freqs = handle["beam_0/band_1/astronomy_data/frequency"][:].tolist()
    # tuner 45 / 45,0625 / 45,125 / 45,1875 MHz -> RF 1715 / 1714,9375 / ...
    # e o writer grava em ordem crescente de frequência
    assert freqs == pytest.approx([1714.8125, 1714.875, 1714.9375, 1715.0])


def test_overview_returns_empty_without_handshake(tmp_path: Path) -> None:
    class _Silent(_FakeSerial):
        def write(self, payload: str) -> None:
            self.writes.append(payload)

    daemon = _PythonDaemon(
        Config(ovsdir=str(tmp_path / "ovs"), frqfile="", overview_channels=4),
        schedule=[],
        serial_backend=_Silent(4),
    )

    daemon.overview_once()

    assert not list((tmp_path / "ovs").glob("*.h5"))
