"""tests/unit/infrastructure/test_legacy_writer.py

Integração do LegacyWriterEngine: HDF5 em dB + FITS canônico em digits.

Copyright BINGO Collaboration
Last modified: 2026-12-01
"""

from __future__ import annotations

from pathlib import Path

import pytest

from callisto.domain import Config, OVSItem
from callisto.infrastructure.legacy import LegacyWriterEngine


def test_legacy_writer_rotates_fits_and_hdf5(tmp_path: Path) -> None:
    h5py = pytest.importorskip("h5py")
    fits = pytest.importorskip("astropy.io.fits")
    pytest.importorskip("numpy")

    channels = [900.0, 901.0, 902.0, 903.0]
    config = Config(
        datadir=str(tmp_path / "data"),
        ovsdir=str(tmp_path / "ovs"),
        logdir=str(tmp_path / "log"),
        frqfile="frq00400.cfg",
        instrument="TEST",
        nchannels=4,
        filetime=10,
        focuscode=63,
        agclevel=50,
        output_format="hdf5",
    )
    engine = LegacyWriterEngine(
        config=config,
        get_channel_frequencies=lambda: list(channels),
        utc_iso_from_us=lambda us: f"TS-{us}",
        logger=lambda *args: None,
    )
    start = 1_800_000_000_000_000
    engine.start_run(start, focuscode=63, agclevel=50, pixel_rate=8)
    for index in range(25):
        engine.submit(bytes([10 + index, 20, 30, 40]), start + index * 500_000)
    engine.close_run()

    fits_files = sorted((tmp_path / "data").glob("*.fit"))
    h5_files = sorted((tmp_path / "data").glob("*.h5"))
    assert len(fits_files) == 2, [p.name for p in fits_files]
    assert len(h5_files) == 2, [p.name for p in h5_files]

    with fits.open(fits_files[0]) as hdul:
        assert hdul[0].data.shape == (4, 20)
        assert hdul[0].header["BUNIT"] == "digits"
    with fits.open(fits_files[1]) as hdul:
        assert hdul[0].data.shape == (4, 5)

    first = h5py.File(h5_files[0], "r")
    try:
        data = first["beam_0/band_0/astronomy_data/data"]
        assert data.shape == (20, 4)
        assert data.dtype == "float32"
    finally:
        first.close()
    second = h5py.File(h5_files[1], "r") if len(h5_files) > 1 else None
    if second is not None:
        try:
            assert second["beam_0/band_0/astronomy_data/data"].shape == (5, 4)
        finally:
            second.close()


def test_legacy_writer_filetime_zero_nao_rotaciona(tmp_path: Path) -> None:
    """No modo batch (filetime=0) a etapa inteira fica em um único par."""

    h5py = pytest.importorskip("h5py")
    fits = pytest.importorskip("astropy.io.fits")
    pytest.importorskip("numpy")

    channels = [900.0, 901.0, 902.0, 903.0]
    config = Config(
        datadir=str(tmp_path / "data"),
        ovsdir=str(tmp_path / "ovs"),
        logdir=str(tmp_path / "log"),
        frqfile="frq00400.cfg",
        instrument="TEST",
        nchannels=4,
        filetime=0,
        focuscode=1,
        agclevel=50,
        output_format="hdf5",
    )
    engine = LegacyWriterEngine(
        config=config,
        get_channel_frequencies=lambda: list(channels),
        utc_iso_from_us=lambda us: f"TS-{us}",
        logger=lambda *args: None,
    )
    start = 1_800_000_000_000_000
    engine.start_run(start, focuscode=1, agclevel=50, pixel_rate=8)
    for index in range(25):
        engine.submit(bytes([10 + index, 20, 30, 40]), start + index * 500_000)
    engine.close_run()

    fits_files = sorted((tmp_path / "data").glob("*.fit"))
    h5_files = sorted((tmp_path / "data").glob("*.h5"))
    assert len(fits_files) == 1
    assert len(h5_files) == 1
    with fits.open(fits_files[0]) as hdul:
        assert hdul[0].data.shape == (4, 25)
        assert int(hdul[0].header["PWM_VAL"]) == 50
    with h5py.File(h5_files[0], "r") as handle:
        assert handle["beam_0/band_0/astronomy_data/data"].shape == (25, 4)


def test_rf_state_aplicado_ao_criar_o_hdf5(tmp_path: Path) -> None:
    """O primeiro OVS depois de set_rf_state ja grava o focuscode da etapa."""

    h5py = pytest.importorskip("h5py")
    pytest.importorskip("numpy")

    channels = [900.0, 901.0, 902.0, 903.0]
    config = Config(
        datadir=str(tmp_path / "data"),
        ovsdir=str(tmp_path / "ovs"),
        logdir=str(tmp_path / "log"),
        frqfile="frq00400.cfg",
        instrument="TEST",
        nchannels=4,
        filetime=0,
        focuscode=1,
        agclevel=50,
        output_format="hdf5",
    )
    engine = LegacyWriterEngine(
        config=config,
        get_channel_frequencies=lambda: list(channels),
        utc_iso_from_us=lambda us: f"TS-{us}",
        logger=lambda *args: None,
    )
    # O pipeline define o focuscode da etapa antes do primeiro OVS.
    engine.set_rf_state(focuscode=3, agclevel=50)
    points = [OVSItem(freq=900.0 + i, value=50) for i in range(4)]
    engine.save_overview_hdf5(points, 1_800_000_000, t_start_epoch=1_799_999_990)
    engine.close_run()

    files = sorted((tmp_path / "ovs").glob("OVS_*.h5"))
    assert files
    with h5py.File(files[0], "r") as handle:
        group = handle["beam_0/band_1/astronomy_data"]
        assert group["focuscode"][:].tolist() == [3]
        assert int(handle.attrs["FOCUSCOD"]) == 3
