"""tests/hardware/test_hw_files.py

Geração de arquivos FITS/HDF5 e overview espectral durante uma aquisição real.

Rode com::

    CALLISTO_HW_PORT=/dev/serial/by-id/usb-... \
    CALLISTO_HW_DURATION=300 pytest -m hardware -v
"""

from __future__ import annotations

import time
from pathlib import Path

import pytest

from callisto.domain import OVSItem
from callisto.runtime import _PythonDaemon
from tests.hardware._bench import REPO_ROOT, make_config

pytestmark = pytest.mark.hardware


@pytest.mark.parametrize(("fmt", "suffix"), [("fits", ".fits"), ("hdf5", ".h5")])
def test_acquisition_creates_data_files(
    tmp_path: Path,
    hw_port: str,
    hw_baudrate: int,
    hw_frqfile: Path,
    hw_duration: int,
    fmt: str,
    suffix: str,
) -> None:
    """Uma aquisição de *hw_duration* segundos deve gerar arquivos de dados."""

    config = make_config(tmp_path, hw_port, hw_baudrate, hw_frqfile, fmt)
    daemon = _PythonDaemon(config, schedule=[], base_dir=str(REPO_ROOT))

    daemon.start_recording()
    assert daemon._state == 3, "a aquisição não entrou em RUNNING"
    try:
        time.sleep(max(5, hw_duration))
    finally:
        daemon.stop_recording()

    files = sorted(Path(config.datadir).glob(f"*{suffix}"))
    assert files, f"nenhum arquivo {suffix} gerado em {config.datadir}"


def test_overview_hdf5_covers_all_channels(hw_writer, hw_daemon) -> None:
    """Grava um overview com todos os canais da tabela de frequências."""

    freqs = hw_daemon._get_channel_frequencies()
    assert freqs, "tabela de frequências vazia"
    points = [
        OVSItem(freq=float(freq), value=index) for index, freq in enumerate(freqs)
    ]

    hw_writer.save_overview_hdf5(points, ts_epoch=int(time.time()))

    files = sorted(Path(hw_writer._config.ovsdir).glob("*.h5"))
    assert files, "nenhum arquivo de overview gerado"
