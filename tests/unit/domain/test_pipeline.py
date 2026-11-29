"""tests/unit/domain/test_pipeline.py

Carregamento e validação do pipeline declarativo (settings.toml).

Arquivo: tests/unit/domain/test_pipeline.py
Descrição: cobre o layout ``[pipeline.<nome>]``, a ordem das etapas, o
    ``focuscode``, a conversão de unidades e as validações de faixa.
Copyright BINGO Collaboration.
Last modified: 2026-11-29
"""

from __future__ import annotations

from pathlib import Path

import pytest

from callisto.domain import PipelineStep, load_pipeline

SETTINGS = """
config = "callisto.cfg"

[pipeline.cold01]
measurement_mode = 3
antenna_mode = 37
interval = 300
output = "hdf5"
prefix = "CALLISTO_"
trigger_start = "operator"
trigger_stop = "operator"

[pipeline.cold02]
measurement_mode = 8
antenna_mode = 37
interval = 300
n_sweeps = 10
output = "hdf5"

[pipeline.sky]
measurement_mode = 8
antenna_mode = 63
interval = 24
unit = "hours"
output = "hdf5"
trigger_start = "operator"
trigger_stop = "automatic"
"""


def _escreve(tmp_path: Path, texto: str = SETTINGS, nome: str = "settings.toml") -> Path:
    path = tmp_path / nome
    path.write_text(texto, encoding="utf-8")
    return path


def test_load_preserva_ordem_e_valores(tmp_path: Path) -> None:
    pipeline = load_pipeline(_escreve(tmp_path))

    assert pipeline.config == "callisto.cfg"
    assert pipeline.names() == ["cold01", "cold02", "sky"]

    inicio = pipeline.steps[0]
    assert inicio.measurement_mode == 3
    assert inicio.antenna_mode == 37
    assert inicio.duration_s == pytest.approx(300.0)
    assert inicio.trigger_start == "operator"
    assert inicio.focus_command == "fs37"

    ceu = pipeline.steps[2]
    assert ceu.unit == "hours"
    assert ceu.duration_s == pytest.approx(24 * 3600.0)
    assert ceu.trigger_stop == "automatic"
    assert ceu.focus_command == "fs63"


def test_focus_code_com_dois_digitos() -> None:
    assert PipelineStep(name="a", antenna_mode=5).focus_command == "fs05"
    assert PipelineStep(name="a", antenna_mode=63).focus_command == "fs63"
    assert PipelineStep(name="a", antenna_mode=None).focus_command is None


def test_unidades(tmp_path: Path) -> None:
    texto = """
    [pipeline.x]
    interval = 2
    unit = "minutes"
    """
    pipeline = load_pipeline(_escreve(tmp_path, texto))
    assert pipeline.steps[0].duration_s == pytest.approx(120.0)


@pytest.mark.parametrize(
    "corpo",
    [
        "measurement_mode = 5",      # modo inexistente
        "antenna_mode = 64",         # focuscode fora de 0..63
        "interval = 0",              # duracao invalida
        "n_sweeps = 0",              # limite invalido
        'unit = "weeks"',            # unidade invalida
        'trigger_start = "manual"',  # gatilho invalido
        'output = "csv"',            # formato invalido
    ],
)
def test_validacoes_rejeitam_valores_invalidos(tmp_path: Path, corpo: str) -> None:
    texto = f"[pipeline.ruim]\n{corpo}\n"
    with pytest.raises(ValueError):
        load_pipeline(_escreve(tmp_path, texto))


def test_sem_tabela_pipeline_falha(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="nenhuma secao"):
        load_pipeline(_escreve(tmp_path, 'config = "x.cfg"\n'))


def test_arquivo_inexistente(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError):
        load_pipeline(tmp_path / "nao_existe.toml")


def test_select_filtra_e_valida_nomes(tmp_path: Path) -> None:
    pipeline = load_pipeline(_escreve(tmp_path))

    so_ceu = pipeline.select(["sky"])
    assert so_ceu.names() == ["sky"]
    assert so_ceu.config == pipeline.config

    # ordem de execucao e a do arquivo, nao a da lista
    dois = pipeline.select(["sky", "cold01"])
    assert dois.names() == ["cold01", "sky"]

    with pytest.raises(ValueError, match="inexistentes"):
        pipeline.select(["nao_existe"])


def test_describe_tem_modo_foco_e_saida(tmp_path: Path) -> None:
    step = load_pipeline(_escreve(tmp_path)).steps[1]
    linha = step.describe()
    assert "modo 8" in linha
    assert "focuscode 37" in linha
    assert "max 10 sweeps" in linha
    assert "saida hdf5" in linha
