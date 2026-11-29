"""tests/unit/test_pipeline_cli.py

Entrypoint ``callisto-pipeline``: dry-run e adapter do daemon.

Arquivo: tests/unit/test_pipeline_cli.py
Descrição: cobre a leitura do ``settings.toml`` pela CLI (``--dry-run``, erros
    de arquivo/pipeline) e o :class:`DaemonBackend`, que traduz as etapas em
    chamadas ao daemon (formato de saída, prefixo, focuscode e estado).
Copyright BINGO Collaboration.
Last modified: 2026-11-29
"""

from __future__ import annotations

from pathlib import Path

import pytest

from callisto.constants import RUNNING, STOPPED
from callisto.domain import Config
from callisto.domain.pipeline import PipelineStep
from callisto.pipeline_cli import DaemonBackend, main

SETTINGS = """
config = "callisto.cfg"

[pipeline.cold]
measurement_mode = 3
antenna_mode = 37
interval = 60
output = "hdf5"
prefix = "COLD_"
"""


class FakeDaemon:
    """Daemon mínimo com o estado numérico usado pelo backend real."""

    def __init__(self) -> None:
        self._cfg = Config()
        self._state = STOPPED
        self.focus: list[int | None] = []
        self.started = 0
        self.stopped = 0

    def set_focus_code(self, code: int | None) -> None:
        self.focus.append(code)

    def start_recording(self) -> None:
        self.started += 1
        self._state = RUNNING

    def stop_recording(self) -> None:
        self.stopped += 1
        self._state = STOPPED

    def overview_once(self) -> bool:
        return True


def _settings(tmp_path: Path, texto: str = SETTINGS) -> Path:
    path = tmp_path / "settings.toml"
    path.write_text(texto, encoding="utf-8")
    return path


def test_dry_run_lista_etapas(tmp_path: Path, capsys) -> None:
    codigo = main([str(_settings(tmp_path)), "--dry-run"])
    saida = capsys.readouterr().out

    assert codigo == 0
    assert "cold" in saida
    assert "focuscode 37" in saida
    assert "tempo maximo das etapas: 60 s" in saida


def test_dry_run_com_only_filtra(tmp_path: Path, capsys) -> None:
    extras = (
        SETTINGS
        + """
[pipeline.sky]
measurement_mode = 8
interval = 1
unit = "hours"
"""
    )
    codigo = main([str(_settings(tmp_path, extras)), "--dry-run", "--only", "sky"])
    saida = capsys.readouterr().out

    assert codigo == 0
    assert "sky" in saida
    assert "cold" not in saida


def test_settings_inexistente(tmp_path: Path, capsys) -> None:
    codigo = main([str(tmp_path / "nao_existe.toml"), "--dry-run"])

    assert codigo == 2
    assert "nao encontrado" in capsys.readouterr().err


def test_settings_invalido(tmp_path: Path, capsys) -> None:
    codigo = main(
        [str(_settings(tmp_path, "[pipeline.x]\nmeasurement_mode = 5\n")), "--dry-run"]
    )

    assert codigo == 2
    assert "erro no pipeline" in capsys.readouterr().err


def test_backend_aplica_etapa_e_estado() -> None:
    daemon = FakeDaemon()
    backend = DaemonBackend(daemon)
    step = PipelineStep(
        name="cold", measurement_mode=3, antenna_mode=37, output="both", prefix="COLD_"
    )

    backend.apply_step(step)

    assert daemon._cfg.output_format == "both"
    assert daemon._cfg.file_prefix == "COLD_"
    assert daemon.focus == [37]

    assert backend.start_recording() is True
    assert daemon.started == 1
    backend.stop_recording()
    assert daemon.stopped == 1
    assert daemon._state == STOPPED


def test_backend_informa_falha_ao_iniciar() -> None:
    class DaemonQueFalha(FakeDaemon):
        def start_recording(self) -> None:  # mantem STOPPED
            self.started += 1

    backend = DaemonBackend(DaemonQueFalha())
    assert backend.start_recording() is False


def test_backend_limpa_focuscode_quando_etapa_nao_tem() -> None:
    daemon = FakeDaemon()
    backend = DaemonBackend(daemon)
    backend.apply_step(PipelineStep(name="sky", measurement_mode=8))
    assert daemon.focus == [None]


@pytest.mark.parametrize("modo", [3, 8])
def test_overview_once_devolve_bool(modo: int) -> None:
    daemon = FakeDaemon()
    backend = DaemonBackend(daemon)
    backend.apply_step(PipelineStep(name="x", measurement_mode=modo))
    assert backend.overview_once() is True
