"""callisto/pipeline_cli.py

Arquivo: src/callisto/pipeline_cli.py
Descrição: Entrypoint ``callisto-pipeline`` — executa um pipeline declarativo
    (``settings.toml``) em modo *batch*: sequência de etapas com modo de
    medição, ``focuscode``, duração e gatilhos de início/fim.

    Exemplo::

        callisto-pipeline observations/uirapuru_first_run_aux_v1/settings.toml
        callisto-pipeline settings.toml --dry-run
        callisto-pipeline settings.toml --only sky --yes

Copyright BINGO Collaboration
Last modified: 2026-11-29
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .application.config_loader import load_config
from .application.pipeline import PipelineRunner
from .constants import RUNNING
from .domain.pipeline import PipelineStep, load_pipeline
from .logging_utils import logprintf, setup_file_logging


class DaemonBackend:
    """Adapta :class:`~callisto.runtime._PythonDaemon` ao protocolo do pipeline."""

    def __init__(self, daemon) -> None:  # noqa: ANN001 - evita import circular
        self._daemon = daemon

    def apply_step(self, step: PipelineStep) -> None:
        """Aplica formato de saída, prefixo e ``focuscode`` da etapa."""

        cfg = self._daemon._cfg
        cfg.output_format = step.output
        cfg.file_prefix = step.prefix
        self._daemon.set_focus_code(step.antenna_mode)

    def start_recording(self) -> bool:
        """Inicia a gravação contínua e confirma pelo estado do daemon."""

        self._daemon.start_recording()
        return int(self._daemon._state) == RUNNING

    def stop_recording(self) -> None:
        """Encerra a gravação contínua (fecha o arquivo)."""

        self._daemon.stop_recording()

    def overview_once(self) -> bool:
        """Executa um spectral overview."""

        return bool(self._daemon.overview_once())


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="callisto-pipeline",
        description="Executa um pipeline declarativo (settings.toml) em modo batch",
    )
    parser.add_argument("settings", help="arquivo settings.toml do pipeline")
    parser.add_argument(
        "--config",
        default=None,
        help="sobrescreve o 'config' do settings.toml (caminho do callisto.cfg)",
    )
    parser.add_argument(
        "--only",
        default=None,
        help="executa apenas estas etapas (lista separada por virgula)",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="apenas mostra o plano resolvido (sem tocar no hardware)",
    )
    parser.add_argument(
        "--yes",
        action="store_true",
        help="nao espera os gatilhos 'operator' (uso em script)",
    )
    parser.add_argument(
        "--output-dir",
        default=None,
        help="diretorio do resumo pipeline_summary.json (default: o do settings)",
    )
    parser.add_argument(
        "--filetime",
        type=int,
        default=None,
        help="rotacao por tempo em segundos; 0 (default do batch) = um arquivo "
        "por prefixo, sem rotacao",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    """Ponto de entrada do ``callisto-pipeline``."""

    args = _build_parser().parse_args(argv)
    settings_path = Path(args.settings).expanduser().resolve()

    try:
        pipeline = load_pipeline(settings_path)
    except FileNotFoundError:
        print(f"erro: {settings_path} nao encontrado", file=sys.stderr)
        return 2
    except ValueError as exc:
        print(f"erro no pipeline: {exc}", file=sys.stderr)
        return 2

    if args.config:
        pipeline.config = args.config

    only = [name.strip() for name in args.only.split(",")] if args.only else None

    if args.dry_run:
        runner = PipelineRunner(backend=_DryRunBackend(), logger=logprintf)
        for linha in runner.describe(pipeline.select(only)):
            print(linha)
        total = sum(step.duration_s for step in pipeline.select(only).steps)
        print(f"\ntempo maximo das etapas: {total:.0f} s ({total / 3600:.2f} h)")
        return 0

    config_path = Path(pipeline.config).expanduser()
    if not config_path.is_absolute():
        candidatos = [settings_path.parent / config_path, Path.cwd() / config_path]
        config_path = next((p for p in candidatos if p.is_file()), candidatos[0])
    if not config_path.is_file():
        print(f"erro: configuracao {config_path} nao encontrada", file=sys.stderr)
        return 2

    cfg = load_config(str(config_path))
    # No modo batch o arquivo e identificado pelo prefixo: manter o prefixo
    # reaproveita o arquivo (append), trocar abre um arquivo novo cujo nome
    # leva o prefixo e o timestamp de criacao. Por isso a rotacao por tempo
    # fica desligada, salvo pedido explicito com --filetime.
    filetime = 0 if args.filetime is None else int(args.filetime)
    cfg.filetime = filetime
    logprintf(
        1,
        "Modo batch: um arquivo por prefixo%s",
        "" if filetime <= 0 else f" (rotacao a cada {filetime} s)",
    )
    if getattr(cfg, "logdir", ""):
        try:
            setup_file_logging(cfg.logdir)
        except Exception as exc:  # noqa: BLE001 - log em arquivo e opcional
            print(f"aviso: log em arquivo desativado ({exc})", file=sys.stderr)

    from .runtime import _PythonDaemon  # import tardio: evita ciclo

    daemon = _PythonDaemon(cfg, schedule=[], base_dir=str(config_path.parent))
    backend = DaemonBackend(daemon)
    runner = PipelineRunner(backend=backend, logger=logprintf)

    try:
        resultados = runner.run(pipeline, only=only, assume_yes=args.yes)
    finally:
        try:
            daemon.stop_recording()
        except Exception:  # noqa: BLE001 - melhor esforco no encerramento
            pass

    resumo = runner.summary(resultados)
    destino = (
        Path(args.output_dir).expanduser().resolve()
        if args.output_dir
        else settings_path.parent
    )
    destino.mkdir(parents=True, exist_ok=True)
    arquivo = destino / "pipeline_summary.json"
    arquivo.write_text(
        json.dumps(resumo, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    print(f"\nresumo: {arquivo}")
    for resultado in resultados:
        print(
            f"  {resultado.name:<12} {resultado.status:<12} "
            f"{resultado.elapsed_s:8.1f} s  {resultado.sweeps} sweeps"
        )
    return 0


class _DryRunBackend:
    """Backend inerte usado só para o ``--dry-run``."""

    def apply_step(self, step: PipelineStep) -> None:  # noqa: D102
        pass

    def start_recording(self) -> bool:  # noqa: D102
        return True

    def stop_recording(self) -> None:  # noqa: D102
        pass

    def overview_once(self) -> bool:  # noqa: D102
        return True


__all__ = ["DaemonBackend", "main"]


if __name__ == "__main__":  # pragma: no cover - execucao direta
    sys.exit(main())
