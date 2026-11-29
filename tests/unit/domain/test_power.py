"""tests/unit/domain/test_power.py

Conversão dígitos do ADC -> dB (sensibilidade 25,4 mV/dB).

Arquivo: tests/unit/domain/test_power.py
Descrição: verifica a escala de potência usada pelos writers: passo em
    dB por dígito, offset, ida-e-volta e leitura a partir da ``Config``.
Copyright BINGO Collaboration.
Last modified: 2026-11-29
"""

from __future__ import annotations

import pytest

from callisto.domain import Config, PowerScale, counts_to_db, db_per_count, db_to_counts
from callisto.domain.power import (
    ADC_FULL_SCALE_COUNTS,
    ADC_FULL_SCALE_MV,
    DEFAULT_ADC_MV_PER_COUNT,
    DEFAULT_DETECTOR_SENS_MV_PER_DB,
)

#: Passo documentado: Digits = (mV/2500) * 256 -> 9,765625 mV por dígito.
DB_PER_COUNT = (2500.0 / 256.0) / 25.4


def test_adc_step_matches_the_reference_document() -> None:
    """``Digits = (mV/2500)*256``: 128 dígitos = 1250 mV (meia escala)."""

    assert ADC_FULL_SCALE_MV == pytest.approx(2500.0)
    assert ADC_FULL_SCALE_COUNTS == 256
    assert DEFAULT_ADC_MV_PER_COUNT == pytest.approx(9.765625)
    assert 128 * DEFAULT_ADC_MV_PER_COUNT == pytest.approx(1250.0)


def test_default_scale_is_about_0384_db_per_count() -> None:
    """9,765625 mV/dígito sobre 25,4 mV/dB = 0,38447 dB por dígito."""

    scale = db_per_count(DEFAULT_DETECTOR_SENS_MV_PER_DB, DEFAULT_ADC_MV_PER_COUNT)
    assert scale == pytest.approx(DB_PER_COUNT)
    assert scale == pytest.approx(0.3844734, abs=1e-6)


def test_full_scale_is_about_98_db() -> None:
    """256 dígitos (fundo de escala) ficam em ≈ 98,4 dB."""

    scale = db_per_count(25.4, 2500.0 / 256.0)
    assert 256 * scale == pytest.approx(98.42, abs=0.01)


def test_counts_to_db_and_back() -> None:
    values = [0, 10, 154, 217, 255]
    db = counts_to_db(
        values,
        detector_sens_mv_per_db=25.4,
        adc_mv_per_count=DEFAULT_ADC_MV_PER_COUNT,
    )
    assert db[0] == pytest.approx(0.0)
    assert db[2] == pytest.approx(154 * DB_PER_COUNT)
    back = db_to_counts(
        db,
        detector_sens_mv_per_db=25.4,
        adc_mv_per_count=DEFAULT_ADC_MV_PER_COUNT,
    )
    assert back == pytest.approx([float(v) for v in values])


def test_offset_is_applied() -> None:
    db = counts_to_db(
        10,
        detector_sens_mv_per_db=25.4,
        adc_mv_per_count=DEFAULT_ADC_MV_PER_COUNT,
        offset_db=-12.5,
    )
    assert db == pytest.approx(10 * DB_PER_COUNT - 12.5)


@pytest.mark.parametrize(
    ("sens", "mv"),
    [(0.0, 10.0), (-25.4, 10.0), (25.4, 0.0), (25.4, -1.0)],
)
def test_invalid_scale_is_rejected(sens: float, mv: float) -> None:
    with pytest.raises(ValueError):
        db_per_count(sens, mv)


def test_scale_from_config_uses_config_keys() -> None:
    """``detector_sens``/``adc_mv_per_count``/``power_offset_db`` vêm da config."""

    cfg = Config(detector_sens=25.4, adc_mv_per_count=5.0, power_offset_db=1.5)
    scale = PowerScale.from_config(cfg)
    assert scale.db_per_count == pytest.approx(5.0 / 25.4)
    assert scale.offset_db == pytest.approx(1.5)
    assert scale.apply(2.0) == pytest.approx(2 * 5.0 / 25.4 + 1.5)


def test_config_defaults_match_the_nominal_sensitivity() -> None:
    cfg = Config()
    assert cfg.detector_sens == pytest.approx(25.4)
    assert cfg.adc_mv_per_count == pytest.approx(9.765625)
    assert cfg.power_offset_db == pytest.approx(0.0)
    assert PowerScale.from_config(cfg).describe()["BUNIT"] == "dB"


def test_apply_works_on_numpy_arrays() -> None:
    np = pytest.importorskip("numpy")
    scale = PowerScale(db_per_count=0.5, offset_db=1.0)
    out = scale.apply(np.array([0, 2, 4], dtype="u1"))
    assert out.tolist() == pytest.approx([1.0, 2.0, 3.0])
