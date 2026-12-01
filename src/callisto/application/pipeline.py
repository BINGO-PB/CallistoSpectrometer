"""callisto/application/pipeline.py

Arquivo: src/callisto/application/pipeline.py
Descrição: Executor do modo *batch* (pipeline declarativo). Percorre as etapas
    do :class:`~callisto.domain.pipeline.Pipeline` em ordem, aplicando o
    ``focuscode``, iniciando a medição (modo 3 = gravação contínua, modo 8 =
    spectral overview) e parando ao cumprir a duração ou o número de varreduras.

    O executor recebe um *backend* (protocolo :class:`PipelineBackend`) e as
    funções de relógio/espera/pergunta por injeção, o que permite testar a
    lógica sem hardware e sem esperar de verdade.

Copyright BINGO Collaboration
Last modified: 2026-11-29
"""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from typing import Any, Protocol

from ..domain.pipeline import MEASUREMENT_MODE_NAMES, Pipeline, PipelineStep


class PipelineBackend(Protocol):
    """Operações que o executor precisa do daemon/receptor."""

    def apply_step(self, step: PipelineStep) -> None:
        """Aplica formato de saída, prefixo e ``focuscode`` da etapa."""

    def start_recording(self) -> bool:
        """Inicia a gravação contínua (modo 3)."""

    def stop_recording(self) -> None:
        """Encerra a gravação contínua e fecha o arquivo."""

    def overview_once(self) -> bool:
        """Executa um spectral overview (modo 8); ``True`` se gravou dados."""


@dataclass
class StepResult:
    """Resultado de uma etapa executada."""

    name: str
    measurement_mode: int
    antenna_mode: int | None
    started_utc: str
    finished_utc: str
    elapsed_s: float
    sweeps: int
    status: str

    def as_dict(self) -> dict[str, Any]:
        """Converte para dicionário (para o JSON de resumo)."""

        return asdict(self)


def _utc_iso() -> str:
    """Instante atual em ISO-8601 UTC, com segundos."""

    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class PipelineRunner:
    """Executa um :class:`Pipeline` etapa por etapa.

    Parameters
    ----------
    backend:
        Implementação de :class:`PipelineBackend` (o daemon, em produção).
    clock, sleep, ask, logger, poll_s:
        Injetáveis para teste (por padrão ``time.monotonic``/``time.sleep``/
        ``input``/``logprintf``).
    """

    def __init__(
        self,
        backend: PipelineBackend,
        *,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
        ask: Callable[[str], str] = input,
        logger: Callable[..., None] | None = None,
        poll_s: float = 1.0,
    ) -> None:
        self._backend = backend
        self._clock = clock
        self._sleep = sleep
        self._ask = ask
        self._poll_s = max(0.05, float(poll_s))
        self._logger = logger or (
            lambda level, fmt, *args: print(fmt % args if args else fmt)
        )

    # --- utilidades -------------------------------------------------------

    def describe(self, pipeline: Pipeline) -> list[str]:
        """Linhas de descrição do plano (usado no ``--dry-run``)."""

        linhas = [f"config: {pipeline.config}"]
        for indice, step in enumerate(pipeline.steps, start=1):
            linhas.append(f"  {indice}. {step.name:<12} {step.describe()}")
        return linhas

    def _aguarda_gatilho(
        self, step: PipelineStep, momento: str, assume_yes: bool
    ) -> None:
        """Espera a confirmação do operador, se a etapa pedir."""

        gatilho = step.trigger_start if momento == "inicio" else step.trigger_stop
        if gatilho != "operator" or assume_yes:
            return
        try:
            self._ask(f"[{step.name}] Enter para {momento} (Ctrl+C aborta) ")
        except EOFError:  # sem terminal: segue em frente
            self._logger(1, "Sem terminal para o gatilho de %s; seguindo", momento)

    def _espera(self, segundos: float) -> None:
        """Dorme *segundos* (no-op em teste com sleep injetado)."""

        if segundos > 0:
            self._sleep(segundos)

    # --- execução ---------------------------------------------------------

    def run(
        self,
        pipeline: Pipeline,
        *,
        only: list[str] | None = None,
        assume_yes: bool = False,
    ) -> list[StepResult]:
        """Executa as etapas (opcionalmente restrito a *only*).

        Returns
        -------
        list[StepResult]
            Um resultado por etapa, na ordem de execução.
        """

        selecionado = pipeline.select(only)
        resultados: list[StepResult] = []
        total = len(selecionado.steps)
        for indice, step in enumerate(selecionado.steps, start=1):
            self._logger(
                1,
                "=== etapa %d/%d: %s | %s",
                indice,
                total,
                step.name,
                step.describe(),
            )
            for linha in step.instructions.splitlines():
                if linha.strip():
                    self._logger(1, "    %s", linha.strip())
            resultados.append(self._run_step(step, assume_yes))
        return resultados

    def _run_step(self, step: PipelineStep, assume_yes: bool) -> StepResult:
        """Executa uma etapa e devolve o resultado medido."""

        self._aguarda_gatilho(step, "inicio", assume_yes)
        iniciado = _utc_iso()
        t0 = self._clock()
        self._backend.apply_step(step)

        sweeps = 0
        status = "ok"
        try:
            if step.measurement_mode == 3:
                status, sweeps = self._run_continuous(step, t0)
            else:
                status, sweeps = self._run_overview(step, t0)
        except KeyboardInterrupt:
            self._logger(1, "Etapa %s interrompida pelo operador", step.name)
            status = "interrompido"
            if step.measurement_mode == 3:
                self._backend.stop_recording()
        finally:
            elapsed = self._clock() - t0
            self._aguarda_gatilho(step, "fim", assume_yes)

        self._logger(
            1,
            "--- etapa %s: %s em %.1f s (%d sweeps)",
            step.name,
            status,
            elapsed,
            sweeps,
        )
        return StepResult(
            name=step.name,
            measurement_mode=step.measurement_mode,
            antenna_mode=step.antenna_mode,
            started_utc=iniciado,
            finished_utc=_utc_iso(),
            elapsed_s=round(elapsed, 1),
            sweeps=sweeps,
            status=status,
        )

    def _run_continuous(self, step: PipelineStep, t0: float) -> tuple[str, int]:
        """Modo 3: gravação contínua até a duração (``n_sweeps`` não se aplica)."""

        if step.n_sweeps is not None:
            self._logger(
                1,
                "n_sweeps=%d ignorado no modo 3 (a duracao vem de interval)",
                step.n_sweeps,
            )
        if not self._backend.start_recording():
            self._logger(0, "Etapa %s: falha ao iniciar a gravacao", step.name)
            return "falha ao iniciar", 0
        # A duracao conta a partir do fluxo iniciado: o start_recording()
        # inclui handshake/verificacao da EEPROM e nao pode consumir a janela.
        t_inicio = self._clock()
        duracao = step.duration_s
        while True:
            restante = duracao - (self._clock() - t_inicio)
            if restante <= 0:
                break
            self._espera(min(self._poll_s, restante))
        self._backend.stop_recording()
        return "ok", int(round(duracao))

    def _run_overview(self, step: PipelineStep, t0: float) -> tuple[str, int]:
        """Modo 8: overviews até ``n_sweeps`` ou até cumprir a duração."""

        duracao = step.duration_s
        limite = step.n_sweeps
        sweeps = 0
        while True:
            if limite is not None and sweeps >= limite:
                break
            if self._clock() - t0 >= duracao:
                break
            ok = self._backend.overview_once()
            if ok:
                sweeps += 1
            else:
                self._logger(1, "Etapa %s: overview sem dados", step.name)
                break
        return "ok", sweeps

    def summary(self, resultados: list[StepResult]) -> dict[str, Any]:
        """Resumo em dicionário (para ``pipeline_summary.json``)."""

        total = sum(r.elapsed_s for r in resultados)
        return {
            "generated_utc": _utc_iso(),
            "steps": [r.as_dict() for r in resultados],
            "total_elapsed_s": round(total, 1),
            "modes": sorted(
                {
                    MEASUREMENT_MODE_NAMES.get(r.measurement_mode, "?")
                    for r in resultados
                }
            ),
        }


__all__ = ["PipelineBackend", "PipelineRunner", "StepResult"]
