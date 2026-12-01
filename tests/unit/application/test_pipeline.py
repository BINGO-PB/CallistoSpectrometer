"""tests/unit/application/test_pipeline.py

Executor do modo batch (PipelineRunner) com backend e relogio falsos.

Arquivo: tests/unit/application/test_pipeline.py
Descrição: exercita a lógica de duração (interval) e de limite por número de
    varreduras (n_sweeps), os gatilhos de operador e o resumo final, sem
    hardware e sem esperar de verdade.
Copyright BINGO Collaboration.
Last modified: 2026-11-29
"""

from __future__ import annotations

import json

import pytest

from callisto.application.pipeline import PipelineRunner, StepResult
from callisto.domain.pipeline import Pipeline, PipelineStep


class FakeClock:
    """Relógio monotonico controlado: ``sleep`` avança o tempo."""

    def __init__(self) -> None:
        self.t = 0.0

    def now(self) -> float:
        return self.t

    def sleep(self, seconds: float) -> None:
        self.t += seconds


class FakeBackend:
    """Registra as chamadas e avança o relógio a cada overview."""

    def __init__(
        self, clock: FakeClock, overview_seconds: float = 40.0, ok: bool = True
    ):
        self.clock = clock
        self.overview_seconds = overview_seconds
        self.ok = ok
        self.applied: list[PipelineStep] = []
        self.start_seconds = 0.0
        self.started = 0
        self.stopped = 0
        self.overviews = 0

    def apply_step(self, step: PipelineStep) -> None:
        self.applied.append(step)

    def start_recording(self) -> bool:
        self.started += 1
        self.clock.t += self.start_seconds
        return self.ok

    def stop_recording(self) -> None:
        self.stopped += 1

    def overview_once(self) -> bool:
        self.overviews += 1
        self.clock.t += self.overview_seconds
        return self.ok


def _runner(clock: FakeClock, backend: FakeBackend, logs: list[str]) -> PipelineRunner:
    return PipelineRunner(
        backend,
        clock=clock.now,
        sleep=clock.sleep,
        ask=lambda _msg: (_ for _ in ()).throw(AssertionError("nao deveria perguntar")),
        logger=lambda level, fmt, *args: logs.append(fmt % args if args else fmt),
        poll_s=1.0,
    )


def test_modo_3_grava_pela_duracao() -> None:
    clock = FakeClock()
    backend = FakeBackend(clock)
    logs: list[str] = []
    pipeline = Pipeline(
        steps=[PipelineStep(name="cold01", measurement_mode=3, interval=5)]
    )

    resultado = _runner(clock, backend, logs).run(pipeline, assume_yes=True)[0]

    assert backend.started == 1
    assert backend.stopped == 1
    assert resultado.status == "ok"
    assert resultado.elapsed_s == pytest.approx(5.0, abs=0.1)
    assert backend.overviews == 0


def test_modo_8_para_no_n_sweeps() -> None:
    clock = FakeClock()
    backend = FakeBackend(clock)
    logs: list[str] = []
    pipeline = Pipeline(
        steps=[
            PipelineStep(name="cold02", measurement_mode=8, interval=3600, n_sweeps=3)
        ]
    )

    resultado = _runner(clock, backend, logs).run(pipeline, assume_yes=True)[0]

    assert backend.overviews == 3
    assert resultado.sweeps == 3


def test_modo_8_para_na_duracao() -> None:
    clock = FakeClock()
    backend = FakeBackend(clock, overview_seconds=40.0)
    logs: list[str] = []
    pipeline = Pipeline(
        steps=[PipelineStep(name="x", measurement_mode=8, interval=100)]
    )

    resultado = _runner(clock, backend, logs).run(pipeline, assume_yes=True)[0]

    # 0 s -> 40 -> 80 -> 120 (>=100): tres overviews
    assert backend.overviews == 3
    assert resultado.sweeps == 3


def test_overview_sem_dados_encerra_a_etapa() -> None:
    clock = FakeClock()
    backend = FakeBackend(clock, ok=False)
    logs: list[str] = []
    pipeline = Pipeline(
        steps=[PipelineStep(name="x", measurement_mode=8, interval=3600, n_sweeps=5)]
    )

    resultado = _runner(clock, backend, logs).run(pipeline, assume_yes=True)[0]

    assert backend.overviews == 1
    assert resultado.sweeps == 0
    assert any("sem dados" in linha for linha in logs)


def test_n_sweeps_no_modo_3_e_ignorado_com_aviso() -> None:
    clock = FakeClock()
    backend = FakeBackend(clock)
    logs: list[str] = []
    pipeline = Pipeline(
        steps=[PipelineStep(name="x", measurement_mode=3, interval=2, n_sweeps=7)]
    )

    _runner(clock, backend, logs).run(pipeline, assume_yes=True)

    assert any("ignorado no modo 3" in linha for linha in logs)


def test_falha_ao_iniciar_registra_status() -> None:
    clock = FakeClock()
    backend = FakeBackend(clock, ok=False)
    logs: list[str] = []
    pipeline = Pipeline(steps=[PipelineStep(name="x", measurement_mode=3, interval=3)])

    resultado = _runner(clock, backend, logs).run(pipeline, assume_yes=True)[0]

    assert resultado.status == "falha ao iniciar"
    assert backend.stopped == 0


def test_gatilho_de_operador_e_acionado() -> None:
    clock = FakeClock()
    backend = FakeBackend(clock)
    perguntas: list[str] = []

    runner = PipelineRunner(
        backend,
        clock=clock.now,
        sleep=clock.sleep,
        ask=lambda msg: perguntas.append(msg) or "",
        logger=lambda *args: None,
    )
    pipeline = Pipeline(
        steps=[
            PipelineStep(
                name="sky",
                measurement_mode=8,
                interval=60,
                n_sweeps=1,
                trigger_start="operator",
                trigger_stop="operator",
            )
        ]
    )

    runner.run(pipeline, assume_yes=False)

    assert len(perguntas) == 2
    assert "inicio" in perguntas[0]
    assert "fim" in perguntas[1]


def test_resumo_agrega_resultados() -> None:
    clock = FakeClock()
    backend = FakeBackend(clock)
    logs: list[str] = []
    pipeline = Pipeline(
        steps=[
            PipelineStep(name="a", measurement_mode=3, interval=2),
            PipelineStep(name="b", measurement_mode=8, interval=3600, n_sweeps=1),
        ]
    )
    runner = _runner(clock, backend, logs)

    resultados = runner.run(pipeline, assume_yes=True)
    resumo = runner.summary(resultados)

    assert [r.name for r in resultados] == ["a", "b"]
    assert resumo["total_elapsed_s"] > 0
    assert len(resumo["steps"]) == 2
    assert resumo["steps"][0]["name"] == "a"


def test_step_result_serializavel() -> None:
    resultado = StepResult(
        name="x",
        measurement_mode=3,
        antenna_mode=37,
        started_utc="2026-11-29T00:00:00+00:00",
        finished_utc="2026-11-29T00:05:00+00:00",
        elapsed_s=300.0,
        sweeps=10,
        status="ok",
    )
    assert resultado.as_dict()["antenna_mode"] == 37


def test_instructions_da_etapa_aparecem_no_log() -> None:
    clock = FakeClock()
    backend = FakeBackend(clock)
    logs: list[str] = []
    pipeline = Pipeline(
        steps=[
            PipelineStep(
                name="cold_ovs",
                measurement_mode=8,
                antenna_mode=1,
                interval=60,
                n_sweeps=1,
                instructions="Conecte a carga de 50 ohms.\nConfira o cabo.",
            )
        ]
    )
    _runner(clock, backend, logs).run(pipeline, assume_yes=True)
    texto = "\n".join(logs)
    assert "Conecte a carga de 50 ohms." in texto
    assert "Confira o cabo." in texto


def test_summary_e_serializavel_em_json() -> None:
    """O resumo vira ``pipeline_summary.json``; 'modes' precisa ser lista."""

    clock = FakeClock()
    backend = FakeBackend(clock)
    logs: list[str] = []
    pipeline = Pipeline(
        steps=[
            PipelineStep(name="cold01", measurement_mode=3, interval=3),
            PipelineStep(name="cold02", measurement_mode=8, interval=60, n_sweeps=1),
        ]
    )
    runner = _runner(clock, backend, logs)
    resumo = runner.summary(runner.run(pipeline, assume_yes=True))
    texto = json.dumps(resumo, ensure_ascii=False)
    assert '"modes"' in texto
    assert resumo["modes"] == ["gravacao continua", "spectral overview"]


def test_modo_3_conta_duracao_a_partir_do_fluxo_iniciado() -> None:
    """Handshake/EEPROM do start_recording() nao encurta a aquisicao."""

    clock = FakeClock()
    backend = FakeBackend(clock)
    backend.start_seconds = 10.0
    logs: list[str] = []
    pipeline = Pipeline(
        steps=[PipelineStep(name="cold01", measurement_mode=3, interval=5)]
    )
    result = _runner(clock, backend, logs).run(pipeline, assume_yes=True)[0]
    # 10 s de setup + 5 s de aquisicao.
    assert clock.t == pytest.approx(15.0)
    assert result.elapsed_s == pytest.approx(15.0)
