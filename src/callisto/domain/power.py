"""callisto/domain/power.py

Arquivo: src/callisto/domain/power.py
Descrição: Conversão entre os dígitos brutos do ADC do espectrômetro e a
    potência em dB. O detector é um detector logarítmico (AD8307) cuja
    sensibilidade nominal é ``detector_sens`` mV/dB; o ADC entrega 8 bits com
    ``adc_mv_per_count`` mV por dígito. Assim::

        P[dB] = digits * (adc_mv_per_count / detector_sens) + power_offset_db

    Os dois parâmetros têm respaldo nas referências de bancada
    (``docs/refs/Reeve-Monstein_CallistoGainSetting_SARA.pdf``):

    * ``Digits = (mV / 2500) * 256`` -> **9,765625 mV por dígito**
      (fundo de escala de 2500 mV; meia escala = 128 dígitos = 1250 mV);
    * o log detector varia **25,4 mV/dB** na região linear (tabela NA-TEST:
      PWM250 sai de 1884 mV a -95 dBm para 2138 mV a -85 dBm).

    Com esses padrões o passo é **0,38447 dB por dígito** e o fundo de escala
    (256 dígitos) fica em ≈ 98,4 dB.

Copyright BINGO Collaboration
Last modified: 2026-11-29
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Protocol

#: Sensibilidade nominal do detector de vídeo do e-Callisto (mV/dB).
#: Confirmada em docs/refs/Reeve-Monstein_CallistoGainSetting_SARA.pdf.
DEFAULT_DETECTOR_SENS_MV_PER_DB: float = 25.4

#: Passo do ADC: ``Digits = (mV / 2500) * 256`` -> 2500 mV / 256 = 9,765625 mV.
DEFAULT_ADC_MV_PER_COUNT: float = 2500.0 / 256.0

#: Fundo de escala do ADC em mV (meia escala = 1250 mV = 128 dígitos).
ADC_FULL_SCALE_MV: float = 2500.0

#: Número de dígitos de 8 bits que cobrem o fundo de escala.
ADC_FULL_SCALE_COUNTS: int = 256

#: Unidade dos dados gravados em FITS/HDF5 após a conversão.
POWER_UNIT: str = "dB"


class _ConfigLike(Protocol):
    """Atributos de ``Config`` usados na calibração de potência."""

    detector_sens: float
    adc_mv_per_count: float
    power_offset_db: float


def _apply_linear(values: Any, factor: float, offset: float) -> Any:
    """Aplica ``values * factor + offset`` a array numpy, número ou sequência."""

    try:
        return values * factor + offset
    except TypeError:
        # listas/tuplas: o produto por float não existe, então vai um a um
        return [item * factor + offset for item in values]


@dataclass(frozen=True)
class PowerScale:
    """Fator linear que converte dígitos do ADC em dB.

    Attributes
    ----------
    db_per_count:
        Quantos dB correspondem a um dígito do ADC.
    offset_db:
        Deslocamento aditivo em dB (calibração absoluta opcional).
    """

    db_per_count: float
    offset_db: float = 0.0

    @classmethod
    def from_config(cls, config: _ConfigLike) -> PowerScale:
        """Monta a escala a partir de ``detector_sens``/``adc_mv_per_count``."""

        sens = float(getattr(config, "detector_sens", DEFAULT_DETECTOR_SENS_MV_PER_DB))
        mv_per_count = float(
            getattr(config, "adc_mv_per_count", DEFAULT_ADC_MV_PER_COUNT)
        )
        offset = float(getattr(config, "power_offset_db", 0.0) or 0.0)
        return cls(db_per_count=db_per_count(sens, mv_per_count), offset_db=offset)

    def apply(self, values: Any) -> Any:
        """Converte dígitos (array numpy, lista ou escalar) em dB."""

        return _apply_linear(values, self.db_per_count, self.offset_db)

    def describe(self) -> dict[str, float | str]:
        """Metadados para cabeçalhos e atributos dos arquivos de saída."""

        return {
            "BUNIT": POWER_UNIT,
            "DB_PER_COUNT": round(self.db_per_count, 6),
            "POWER_OFFSET_DB": round(self.offset_db, 6),
        }


def db_per_count(
    detector_sens_mv_per_db: float = DEFAULT_DETECTOR_SENS_MV_PER_DB,
    adc_mv_per_count: float = DEFAULT_ADC_MV_PER_COUNT,
) -> float:
    """dB correspondentes a um dígito do ADC.

    Parameters
    ----------
    detector_sens_mv_per_db:
        Sensibilidade do detector em mV/dB (> 0).
    adc_mv_per_count:
        Tensão por dígito do ADC em mV (> 0).

    Raises
    ------
    ValueError
        Se alguma das grandezas não for positiva.
    """

    sens = float(detector_sens_mv_per_db)
    mv_per_count = float(adc_mv_per_count)
    if sens <= 0.0:
        raise ValueError(f"detector_sens deve ser > 0 mV/dB (recebido {sens})")
    if mv_per_count <= 0.0:
        raise ValueError(f"adc_mv_per_count deve ser > 0 mV (recebido {mv_per_count})")
    return mv_per_count / sens


def counts_to_db(
    values: Any,
    *,
    detector_sens_mv_per_db: float = DEFAULT_DETECTOR_SENS_MV_PER_DB,
    adc_mv_per_count: float = DEFAULT_ADC_MV_PER_COUNT,
    offset_db: float = 0.0,
) -> Any:
    """Converte dígitos do ADC em dB usando a sensibilidade do detector."""

    scale = db_per_count(detector_sens_mv_per_db, adc_mv_per_count)
    return _apply_linear(values, scale, float(offset_db))


def db_to_counts(
    db: Any,
    *,
    detector_sens_mv_per_db: float = DEFAULT_DETECTOR_SENS_MV_PER_DB,
    adc_mv_per_count: float = DEFAULT_ADC_MV_PER_COUNT,
    offset_db: float = 0.0,
) -> Any:
    """Inverso de :func:`counts_to_db` (útil em testes e diagnósticos)."""

    scale = db_per_count(detector_sens_mv_per_db, adc_mv_per_count)
    return _apply_linear(db, 1.0 / scale, -float(offset_db) / scale)


__all__ = [
    "ADC_FULL_SCALE_COUNTS",
    "ADC_FULL_SCALE_MV",
    "DEFAULT_ADC_MV_PER_COUNT",
    "DEFAULT_DETECTOR_SENS_MV_PER_DB",
    "POWER_UNIT",
    "PowerScale",
    "counts_to_db",
    "db_per_count",
    "db_to_counts",
]
