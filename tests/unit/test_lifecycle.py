"""Pruebas unitarias de la máquina de estados ``umbral.core.lifecycle`` (#27)."""

from __future__ import annotations

import json
from collections.abc import Mapping
from dataclasses import dataclass

import pytest

from umbral.core.config import ExecutionConfig
from umbral.core.contracts import (
    Capability,
    Circuit,
    EngineOptions,
    EngineOutput,
    Environment,
    JSONValue,
    Params,
    ResourceEstimate,
    Verdict,
)
from umbral.core.lifecycle import (
    FailureCause,
    InvalidTransitionError,
    LifecycleRun,
    LifecycleState,
    RunRequest,
    run_experiment,
)


@dataclass(frozen=True)
class _StubCircuit:
    num_qubits: int


class _StubExperiment:
    def __init__(self, *, fail_build: bool = False, verdict_statuses: tuple[str, ...] = ()) -> None:
        self._fail_build = fail_build
        self._verdict_statuses = list(verdict_statuses)
        self.build_calls = 0
        self.validate_calls = 0

    @property
    def id(self) -> str:
        return "stub.v1"

    @property
    def question(self) -> str:
        return "¿Transiciona el ciclo de vida como se especifica?"

    def parameters_schema(self) -> Mapping[str, JSONValue]:
        return {
            "type": "object",
            "additionalProperties": False,
            "required": ["n"],
            "properties": {"n": {"type": "integer", "minimum": 1, "maximum": 4}},
        }

    def build(self, params: Params) -> _StubCircuit:
        self.build_calls += 1
        if self._fail_build:
            raise ValueError("combinación de parámetros inconsistente en build")
        n = params["n"]
        assert isinstance(n, int)
        return _StubCircuit(num_qubits=n)

    def validate(self, params: Params, output: EngineOutput) -> Verdict:
        self.validate_calls += 1
        if self._verdict_statuses:
            status = self._verdict_statuses.pop(0)
            if status == "fail":
                return Verdict("fail", "falló la validación", 0.5)
            if status == "inconclusive":
                return Verdict("inconclusive", "muestra insuficiente", None)
        return Verdict("pass", "verificado", 0.0)


class _StubEngine:
    def __init__(
        self,
        *,
        is_available: bool = True,
        feasible: bool = True,
        fail_on_run: BaseException | None = None,
    ) -> None:
        self._available = is_available
        self._feasible = feasible
        self._fail_on_run = fail_on_run
        self.run_calls: list[int] = []

    @property
    def name(self) -> str:
        return "stub_engine"

    def available(self) -> bool:
        return self._available

    def capabilities(self, env: Environment) -> Capability:
        return Capability(
            methods=frozenset({"statevector"}), precisions=frozenset({"complex128"})
        )

    def estimate(self, circuit: Circuit, opts: EngineOptions) -> ResourceEstimate:
        if not self._feasible:
            return ResourceEstimate(1024, feasible=False, reason="supera el presupuesto")
        return ResourceEstimate(64, feasible=True)

    def run(self, circuit: Circuit, opts: EngineOptions, seed: int) -> EngineOutput:
        self.run_calls.append(seed)
        if self._fail_on_run is not None:
            raise self._fail_on_run
        return EngineOutput(probabilities={"0" * circuit.num_qubits: 1.0})


def _clock() -> str:
    return "2026-12-13T12:00:00.000000Z"


# --- Transiciones de la máquina de estados ------------------------------------------------------


def test_lifecycle_enforces_allowed_transitions_and_terminal_invariants() -> None:
    run = LifecycleRun(run_id="run-1", experiment_id="stub.v1", params={"n": 1}, clock=_clock)
    assert run.state == "declared"
    assert not run.is_terminal

    with pytest.raises(InvalidTransitionError, match="declared -> running"):
        run.transition("running")
    with pytest.raises(InvalidTransitionError, match="declared -> completed"):
        run.transition("completed")

    run.transition("validated")
    assert run.state == "validated"
    with pytest.raises(InvalidTransitionError, match="validated -> completed"):
        run.transition("completed")

    with pytest.raises(ValueError, match="motivo"):
        run.transition("skipped")
    run.transition("skipped", reason="motor ausente")
    assert run.state == "skipped"
    assert run.is_terminal
    assert run.skip_reason == "motor ausente"

    for target in ("declared", "validated", "running", "completed", "failed", "skipped"):
        state: LifecycleState = target
        with pytest.raises(InvalidTransitionError):
            run.transition(state)


def test_lifecycle_rejects_missing_payload_on_failed_and_completed() -> None:
    run = LifecycleRun(run_id="run-2", experiment_id="stub.v1", params={"n": 1}, clock=_clock)
    with pytest.raises(ValueError, match="FailureCause"):
        run.transition("failed")
    run.transition("validated")
    run.transition("running")
    with pytest.raises(ValueError, match="result"):
        run.transition("completed")


# --- Criterios de aceptación #27 ----------------------------------------------------------------


def test_invalid_experiment_parameters_fail_at_validated_without_executing() -> None:
    exp = _StubExperiment()
    engine = _StubEngine()
    run = run_experiment(
        RunRequest(experiment=exp, params={"n": 99}, engine=engine),
        clock=_clock,
        run_id="run-invalid-params",
    )

    assert run.state == "failed"
    assert run.result is None
    assert run.failure is not None
    assert run.failure.stage == "validated"
    assert run.failure.error_type == "ParameterValidationError"
    assert len(run.failure.details) == 1
    assert [(t.from_state, t.to_state) for t in run.transitions] == [("declared", "failed")]
    assert exp.build_calls == 0
    assert engine.run_calls == []


def test_invalid_build_fails_at_validated_without_executing_engine() -> None:
    exp = _StubExperiment(fail_build=True)
    engine = _StubEngine()
    run = run_experiment(
        RunRequest(experiment=exp, params={"n": 2}, engine=engine),
        clock=_clock,
        run_id="run-invalid-build",
    )

    assert run.state == "failed"
    assert run.failure is not None
    assert run.failure.stage == "validated"
    assert run.failure.error_type == "ValueError"
    assert exp.build_calls == 1
    assert engine.run_calls == []


def test_engine_failure_leaves_failed_state_with_serialized_cause() -> None:
    exp = _StubExperiment()
    engine = _StubEngine(fail_on_run=RuntimeError("fallo de simulación simulado"))
    run = run_experiment(
        RunRequest(experiment=exp, params={"n": 2}, engine=engine),
        clock=_clock,
        run_id="run-engine-boom",
    )

    assert run.state == "failed"
    assert run.result is None
    assert run.failure is not None
    assert run.failure.stage == "running"
    assert run.failure.error_type == "RuntimeError"
    assert "fallo de simulación simulado" in run.failure.message
    assert [(t.from_state, t.to_state) for t in run.transitions] == [
        ("declared", "validated"),
        ("validated", "running"),
        ("running", "failed"),
    ]

    payload = json.loads(run.dumps())
    assert payload["state"] == "failed"
    assert payload["result"] is None
    assert payload["failure"] == {
        "stage": "running",
        "error_type": "RuntimeError",
        "message": "fallo de simulación simulado",
        "details": [],
    }


def test_unavailable_and_infeasible_engine_skip_or_fail() -> None:
    exp = _StubExperiment()
    unavailable = _StubEngine(is_available=False)
    skipped = run_experiment(
        RunRequest(
            experiment=exp, params={"n": 1}, engine=unavailable, skip_if_unavailable=True
        ),
        clock=_clock,
    )
    assert skipped.state == "skipped"
    assert skipped.skip_reason is not None
    assert "no disponible" in skipped.skip_reason
    assert unavailable.run_calls == []

    failed = run_experiment(
        RunRequest(
            experiment=exp, params={"n": 1}, engine=unavailable, skip_if_unavailable=False
        ),
        clock=_clock,
    )
    assert failed.state == "failed"
    assert failed.failure == FailureCause(
        stage="validated",
        error_type="EngineUnavailable",
        message="motor no disponible: stub_engine",
    )

    infeasible = _StubEngine(feasible=False)
    skipped_cap = run_experiment(
        RunRequest(
            experiment=exp, params={"n": 1}, engine=infeasible, skip_if_infeasible=True
        ),
        clock=_clock,
    )
    assert skipped_cap.state == "skipped"
    assert skipped_cap.skip_reason == "supera el presupuesto"
    assert infeasible.run_calls == []


def test_multi_repetition_run_aggregates_verdicts_and_seeds() -> None:
    exp = _StubExperiment(verdict_statuses=("pass", "fail", "pass"))
    engine = _StubEngine()
    run = run_experiment(
        RunRequest(
            experiment=exp,
            params={"n": 2},
            engine=engine,
            execution=ExecutionConfig(repetitions=3, root_seed=77),
            engine_version="0.1",
        ),
        clock=_clock,
        run_id="run-multi",
    )

    assert run.state == "completed"
    assert run.result is not None
    assert run.result.repetitions == 3
    assert len(set(engine.run_calls)) == 3
    assert run.result.verdict.status == "fail"
    assert run.result.verdict.max_error == 0.5
    assert run.result.summary["repetitions"] == 3.0
