"""tests/unit/infrastructure/test_legacy_fits.py

Teste do FITS canônico (imagem uint8 digits + tabela TIME/FREQUENCY).

Copyright BINGO Collaboration
Last modified: 2026-12-01
"""

from __future__ import annotations

import datetime
from pathlib import Path

import pytest

from callisto.domain import Config
from callisto.infrastructure.legacy import CanonicalFitsWriter


def test_canonical_fits_layout(tmp_path: Path) -> None:
    fits = pytest.importorskip("astropy.io.fits")
    pytest.importorskip("numpy")

    config = Config(
        datadir=str(tmp_path),
        instrument="TEST",
        frqfile="/share/callisto/examples/frq00400.cfg",
        focuscode=63,
        agclevel=50,
        latitude="N,47.3412278",
        longitude="E,8.1122155",
        height=416.5,
        origin="BINGO",
    )
    writer = CanonicalFitsWriter(config, lambda *args: None)
    start = datetime.datetime(
        2026, 12, 1, 12, 0, 0, 123000, tzinfo=datetime.timezone.utc
    )
    start_us = int(start.timestamp() * 1_000_000)
    path = writer.write(
        [bytes([10, 20, 30]), bytes([11, 21, 31])],
        [900.0, 901.0, 902.0],
        start_us,
        0.5,
        focuscode=63,
        agclevel=50,
    )
    assert path is not None
    assert Path(path).name == "TEST_20261201_120000_63.fit"

    with fits.open(path) as hdul:
        primary = hdul[0]
        assert primary.header["BITPIX"] == 8
        assert primary.header["NAXIS1"] == 2
        assert primary.header["NAXIS2"] == 3
        assert primary.header["BUNIT"] == "digits"
        assert primary.header["CDELT1"] == pytest.approx(0.5)
        assert primary.header["CRVAL1"] == pytest.approx(12 * 3600)
        assert primary.header["CRVAL2"] == pytest.approx(3.0)
        assert primary.header["CDELT2"] == pytest.approx(-1.0)
        assert primary.header["PWM_VAL"] == 50
        assert primary.header["INSTRUME"] == "TEST"
        assert primary.header["DATE"] == "2026-12-01"
        assert primary.header["TIME-OBS"] == "12:00:00.123"
        assert primary.data.dtype == "uint8"
        assert primary.data.tolist() == [[30, 31], [20, 21], [10, 11]]

        table = hdul[1]
        assert table.columns.names == ["TIME", "FREQUENCY"]
        assert len(table.data) == 3
        assert table.data["TIME"][:2].tolist() == pytest.approx([0.0, 0.5])
        assert table.data["FREQUENCY"][:3].tolist() == pytest.approx(
            [902.0, 901.0, 900.0]
        )
