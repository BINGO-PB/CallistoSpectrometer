"""callisto/domain/pipeline.py

Arquivo: src/callisto/domain/pipeline.py
Descrição: Modelos do modo *batch* (pipeline declarativo). Um arquivo TOML
    descreve uma sequência de etapas de medição, cada uma com o modo de
    medição do receptor (3 = aquisição contínua, 8 = spectral overview), o
    ``focuscode`` da cadeia de RF (``antenna_mode``, enviado como ``fsxy``),
    a duração, o formato de saída e os gatilhos de início/fim.

    Exemplo mínimo::

        config = "callisto.cfg"

        [pipeline.sky]
        measurement_mode = 8
        antenna_mode = 63
        interval = 24
        unit = "hours"
        output = "hdf5"
        trigger_start = "operator"
        trigger_stop = "automatic"

Copyright BINGO Collaboration
Last modified: 2026-11-29
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator, model_validator

#: Modos de medição aceitos pelo firmware (ver CALLISTOmodrd.json).
VALID_MEASUREMENT_MODES: tuple[int, ...] = (3, 8)

#: Modo 3: gravação contínua; modo 8: spectral overview.
MEASUREMENT_MODE_NAMES: dict[int, str] = {
    3: "gravacao continua",
    8: "spectral overview",
}

#: Gatilhos de início/fim de cada etapa.
VALID_TRIGGERS: tuple[str, ...] = ("automatic", "operator")

#: Unidades de ``interval`` e o fator para segundos.
UNIT_FACTORS_S: dict[str, float] = {
    "seconds": 1.0,
    "minutes": 60.0,
    "hours": 3600.0,
}

#: Formato de saída aceito por etapa.
VALID_OUTPUTS: tuple[str, ...] = ("fits", "hdf5", "both")


class PipelineStep(BaseModel):
    """Uma etapa do pipeline.

    Attributes
    ----------
    name:
        Nome da etapa (a chave ``[pipeline.<name>]`` do TOML).
    measurement_mode:
        3 (gravação contínua) ou 8 (spectral overview).
    antenna_mode:
        ``focuscode`` da cadeia de RF, de 0 a 63; ``None`` mantém o valor do
        ``callisto.cfg``. Exemplos da CalU do BINGO: 37 (cold), 39 (hot),
        63 (céu).
    interval:
        Duração da etapa, na unidade de :attr:`unit`.
    unit:
        ``seconds``, ``minutes`` ou ``hours``.
    n_sweeps:
        Limite de varreduras (só faz sentido no modo 8: para assim que
        completar N overviews *ou* :attr:`interval`).
    output:
        Formato de saída da etapa.
    prefix:
        Prefixo dos arquivos gerados.
    trigger_start, trigger_stop:
        ``automatic`` segue direto; ``operator`` espera confirmação.
    instructions:
        Texto livre mostrado ao operador antes da etapa (ex.: qual carga
        conectar na entrada do receptor). Pode ter várias linhas.
    """

    name: str
    measurement_mode: int = 3
    antenna_mode: int | None = None
    interval: float = 60.0
    unit: Literal["seconds", "minutes", "hours"] = "seconds"
    n_sweeps: int | None = None
    output: Literal["fits", "hdf5", "both"] = "hdf5"
    prefix: str = "CALLISTO_"
    trigger_start: Literal["automatic", "operator"] = "automatic"
    trigger_stop: Literal["automatic", "operator"] = "automatic"
    instructions: str = ""

    @field_validator("measurement_mode")
    @classmethod
    def _check_mode(cls, value: int) -> int:
        if value not in VALID_MEASUREMENT_MODES:
            raise ValueError(
                f"measurement_mode deve ser um de {VALID_MEASUREMENT_MODES} "
                f"(recebido {value})"
            )
        return value

    @field_validator("antenna_mode")
    @classmethod
    def _check_antenna_mode(cls, value: int | None) -> int | None:
        if value is None:
            return None
        if not 0 <= int(value) <= 63:
            raise ValueError(
                f"antenna_mode (focuscode) deve estar em 0..63 (recebido {value})"
            )
        return int(value)

    @field_validator("interval")
    @classmethod
    def _check_interval(cls, value: float) -> float:
        if float(value) <= 0.0:
            raise ValueError(f"interval deve ser > 0 (recebido {value})")
        return float(value)

    @field_validator("n_sweeps")
    @classmethod
    def _check_n_sweeps(cls, value: int | None) -> int | None:
        if value is None:
            return None
        if int(value) <= 0:
            raise ValueError(f"n_sweeps deve ser > 0 (recebido {value})")
        return int(value)

    @property
    def duration_s(self) -> float:
        """Duração da etapa em segundos."""

        return self.interval * UNIT_FACTORS_S[self.unit]

    @property
    def focus_command(self) -> str | None:
        """Comando ``fsxy`` correspondente ao ``antenna_mode``."""

        if self.antenna_mode is None:
            return None
        return f"fs{self.antenna_mode:02d}"

    def describe(self) -> str:
        """Resumo de uma linha para log/dry-run."""

        partes = [
            f"modo {self.measurement_mode} ({MEASUREMENT_MODE_NAMES[self.measurement_mode]})",
            f"focuscode {self.antenna_mode if self.antenna_mode is not None else '(cfg)'}",
            f"{self.interval:g} {self.unit}",
        ]
        if self.n_sweeps is not None:
            partes.append(f"max {self.n_sweeps} sweeps")
        partes.append(f"saida {self.output}")
        partes.append(f"inicio {self.trigger_start}/fim {self.trigger_stop}")
        return " | ".join(partes)


class Pipeline(BaseModel):
    """Sequência ordenada de etapas carregada de um ``settings.toml``."""

    config: str = "callisto.cfg"
    steps: list[PipelineStep] = Field(default_factory=list)

    @model_validator(mode="after")
    def _check_not_empty(self) -> Pipeline:
        if not self.steps:
            raise ValueError("pipeline sem etapas ([pipeline.<nome>] ausente)")
        return self

    def names(self) -> list[str]:
        """Nomes das etapas, na ordem de execução."""

        return [step.name for step in self.steps]

    def select(self, only: list[str] | None) -> Pipeline:
        """Devolve um pipeline restrito às etapas de *only* (ordem preservada)."""

        if not only:
            return self
        wanted = set(only)
        desconhecidas = wanted - set(self.names())
        if desconhecidas:
            raise ValueError(
                f"etapas inexistentes: {sorted(desconhecidas)}; "
                f"disponiveis: {self.names()}"
            )
        return Pipeline(
            config=self.config, steps=[s for s in self.steps if s.name in wanted]
        )


def _read_toml(path: Path) -> dict[str, Any]:
    """Lê um TOML usando ``tomllib`` (3.11+) ou ``tomli`` (3.10)."""

    try:
        import tomllib  # type: ignore[import-not-found]
    except ModuleNotFoundError:  # pragma: no cover - Python 3.10
        import tomli as tomllib  # type: ignore[no-redef]

    with path.open("rb") as handle:
        return tomllib.load(handle)


def load_pipeline(path: str | Path) -> Pipeline:
    """Carrega um ``settings.toml`` de pipeline.

    Parameters
    ----------
    path:
        Arquivo TOML com ``[pipeline.<nome>]`` por etapa.

    Raises
    ------
    FileNotFoundError
        Se o arquivo não existir.
    ValueError
        Se o TOML não tiver a tabela ``[pipeline]`` ou as etapas forem
        inválidas.
    """

    caminho = Path(path)
    dados = _read_toml(caminho)
    tabela = dados.get("pipeline")
    if not isinstance(tabela, dict) or not tabela:
        raise ValueError(f"{caminho}: nenhuma secao [pipeline.<nome>] encontrada")

    etapas: list[PipelineStep] = []
    for nome, opcoes in tabela.items():
        if not isinstance(opcoes, dict):
            raise ValueError(f"{caminho}: [pipeline.{nome}] deve ser uma tabela")
        etapas.append(PipelineStep(name=nome, **opcoes))

    return Pipeline(config=str(dados.get("config", "callisto.cfg")), steps=etapas)


__all__ = [
    "MEASUREMENT_MODE_NAMES",
    "UNIT_FACTORS_S",
    "VALID_MEASUREMENT_MODES",
    "VALID_OUTPUTS",
    "VALID_TRIGGERS",
    "Pipeline",
    "PipelineStep",
    "load_pipeline",
]
