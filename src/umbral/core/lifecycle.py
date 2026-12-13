"""Ciclo de vida de ejecución de experimentos del Core (#27).

Gestiona la máquina de estados explícita::

    declared ─▶ validated ─▶ running ─▶ completed
       │            │           │
       ├──▶ failed  ├──▶ failed └──▶ failed
       └──▶ skipped └──▶ skipped

Reglas principales:

- Un experimento o conjunto de parámetros inválido falla en la fase ``validated`` y pasa a
  ``failed`` sin construir ni invocar el motor.
- Un fallo del motor durante la ejecución deja el estado en ``failed`` con la causa serializada
  (:class:`FailureCause`).
- Al completarse, el :class:`~umbral.core.contracts.Result` pasa por
  :func:`~umbral.core.validation.validate_result_dict` antes de cerrar la transición a
  ``completed``.
"""

from __future__ import annotations

import json
import math
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from types import MappingProxyType
from typing import Final, Literal, cast

from umbral.core.config import ConfigError, ExecutionConfig, validate_parameters
from umbral.core.contracts import (
    Circuit,
    EngineAdapter,
    EngineInfo,
    Environment,
    Experiment,
    JSONValue,
    Metrics,
    Params,
    Result,
    Verdict,
)
from umbral.core.seeding import component_seed, new_run_id, seed_tree
from umbral.core.validation import result_to_dict

__all__ = [
    "ALLOWED_TRANSITIONS",
    "TERMINAL_STATES",
    "FailureCause",
    "InvalidTransitionError",
    "LifecycleRun",
    "LifecycleState",
    "RunRequest",
    "Transition",
    "run_experiment",
    "utc_now",
]

type LifecycleState = Literal["declared", "validated", "running", "completed", "failed", "skipped"]

TERMINAL_STATES: Final[frozenset[LifecycleState]] = frozenset({"completed", "failed", "skipped"})

ALLOWED_TRANSITIONS: Final[Mapping[LifecycleState, frozenset[LifecycleState]]] = MappingProxyType(
    {
        "declared": frozenset({"validated", "failed", "skipped"}),
        "validated": frozenset({"running", "failed", "skipped"}),
        "running": frozenset({"completed", "failed"}),
        "completed": frozenset(),
        "failed": frozenset(),
        "skipped": frozenset(),
    }
)


class InvalidTransitionError(ValueError):
    """Se intentó una transición no permitida por la máquina de estados del ciclo de vida."""


def utc_now() -> str:
    """Marca temporal UTC en formato ISO-8601."""
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


@dataclass(frozen=True, slots=True)
class Transition:
    """Registro inmutable de una transición de estado."""

    from_state: LifecycleState
    to_state: LifecycleState
    timestamp: str
    reason: str | None = None

    def to_dict(self) -> dict[str, JSONValue]:
        return {
            "from": self.from_state,
            "to": self.to_state,
            "timestamp": self.timestamp,
            "reason": self.reason,
        }


@dataclass(frozen=True, slots=True)
class FailureCause:
    """Causa serializable de un fallo del ciclo de vida."""

    stage: LifecycleState
    error_type: str
    message: str
    details: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if not self.error_type or not self.message:
            raise ValueError("FailureCause necesita error_type y message")

    @classmethod
    def from_exception(cls, stage: LifecycleState, exc: BaseException) -> FailureCause:
        details = exc.errors if isinstance(exc, ConfigError) else ()
        message = str(exc) or type(exc).__name__
        return cls(stage=stage, error_type=type(exc).__name__, message=message, details=details)

    def to_dict(self) -> dict[str, JSONValue]:
        details: list[JSONValue] = list(self.details)
        return {
            "stage": self.stage,
            "error_type": self.error_type,
            "message": self.message,
            "details": details,
        }


@dataclass(frozen=True, slots=True)
class RunRequest:
    """Entrada inmutable para :func:`run_experiment`."""

    experiment: Experiment
    params: Params
    engine: EngineAdapter
    execution: ExecutionConfig = field(default_factory=ExecutionConfig)
    engine_version: str = "unknown"
    environment: Environment = field(default_factory=lambda: MappingProxyType({}))
    selection_reason: str | None = None
    skip_if_unavailable: bool = False
    skip_if_infeasible: bool = False


class LifecycleRun:
    """Instancia de la máquina de estados de una ejecución de experimento."""

    def __init__(
        self,
        *,
        run_id: str,
        experiment_id: str,
        params: Params,
        clock: Callable[[], str] = utc_now,
    ) -> None:
        if not run_id or not experiment_id:
            raise ValueError("LifecycleRun necesita run_id y experiment_id")
        self._run_id = run_id
        self._experiment_id = experiment_id
        self._params: Params = MappingProxyType(dict(params))
        self._clock = clock
        self._state: LifecycleState = "declared"
        self._transitions: list[Transition] = []
        self._result: Result | None = None
        self._failure: FailureCause | None = None
        self._skip_reason: str | None = None

    @property
    def run_id(self) -> str:
        return self._run_id

    @property
    def experiment_id(self) -> str:
        return self._experiment_id

    @property
    def params(self) -> Params:
        return self._params

    @property
    def state(self) -> LifecycleState:
        return self._state

    @property
    def transitions(self) -> tuple[Transition, ...]:
        return tuple(self._transitions)

    @property
    def result(self) -> Result | None:
        return self._result

    @property
    def failure(self) -> FailureCause | None:
        return self._failure

    @property
    def skip_reason(self) -> str | None:
        return self._skip_reason

    @property
    def is_terminal(self) -> bool:
        return self._state in TERMINAL_STATES

    def transition(
        self,
        to_state: LifecycleState,
        *,
        reason: str | None = None,
        failure: FailureCause | None = None,
        result: Result | None = None,
    ) -> Transition:
        """Ejecuta una transición comprobando :data:`ALLOWED_TRANSITIONS` y sus invariantes."""
        allowed = ALLOWED_TRANSITIONS[self._state]
        if to_state not in allowed:
            raise InvalidTransitionError(f"transición no permitida: {self._state} -> {to_state}")
        if to_state == "completed":
            if result is None or failure is not None:
                raise ValueError("completed exige result y no admite failure")
            result_to_dict(result)
            self._result = result
        elif to_state == "failed":
            if failure is None:
                raise ValueError("failed exige una FailureCause")
            self._failure = failure
            reason = reason or failure.message
        elif to_state == "skipped":
            if not reason or not reason.strip():
                raise ValueError("skipped exige un motivo")
            self._skip_reason = reason
        record = Transition(
            from_state=self._state,
            to_state=to_state,
            timestamp=self._clock(),
            reason=reason,
        )
        self._state = to_state
        self._transitions.append(record)
        return record

    def to_dict(self) -> dict[str, JSONValue]:
        """Representación serializable del estado, transiciones, resultado o causa de fallo."""
        transitions: list[JSONValue] = [item.to_dict() for item in self._transitions]
        return {
            "run_id": self._run_id,
            "experiment_id": self._experiment_id,
            "state": self._state,
            "transitions": transitions,
            "result": None if self._result is None else result_to_dict(self._result),
            "failure": None if self._failure is None else self._failure.to_dict(),
            "skip_reason": self._skip_reason,
        }

    def dumps(self) -> str:
        """Serializa el ciclo de vida a JSON canónico (sin ``NaN`` ni infinitos)."""
        return json.dumps(
            self.to_dict(), ensure_ascii=False, sort_keys=True, allow_nan=False, indent=2
        )


def _is_circuit(program: object) -> bool:
    num_qubits = getattr(program, "num_qubits", None)
    return isinstance(num_qubits, int) and not isinstance(num_qubits, bool) and num_qubits >= 1


def _require_experiment(candidate: object) -> Experiment:
    if not isinstance(candidate, Experiment):
        raise TypeError(f"el objeto no cumple el protocolo Experiment: {type(candidate).__name__}")
    return candidate


def _validate_and_build(request: RunRequest) -> tuple[Params, Circuit]:
    exp = _require_experiment(request.experiment)
    validated_params = validate_parameters(exp, request.params)
    program = exp.build(validated_params)
    if not _is_circuit(program):
        raise TypeError(
            f"el experimento {exp.id!r} devolvió {type(program).__name__}; "
            "se requiere un Circuit para ejecutar en un EngineAdapter"
        )
    return validated_params, cast("Circuit", program)


def _aggregate_verdicts(verdicts: Sequence[Verdict]) -> Verdict:
    if len(verdicts) == 1:
        return verdicts[0]
    for status in ("fail", "inconclusive"):
        for verdict in verdicts:
            if verdict.status == status:
                return verdict
    errors = [v.max_error for v in verdicts if v.max_error is not None]
    max_error = max(errors) if errors else None
    return Verdict("pass", f"{len(verdicts)}/{len(verdicts)} repeticiones superadas", max_error)


def _summary_metrics(per_rep: Sequence[Metrics]) -> dict[str, float]:
    times = [float(m["wall_time_s"]) for m in per_rep]
    return {
        "repetitions": float(len(per_rep)),
        "wall_time_s_mean": math.fsum(times) / len(times),
        "wall_time_s_min": min(times),
        "wall_time_s_max": max(times),
    }


def _execute_repetitions(
    request: RunRequest,
    validated_params: Params,
    circuit: Circuit,
    run_id: str,
) -> Result:
    exec_cfg = request.execution
    opts = exec_cfg.engine_options()
    seeds = seed_tree(
        exec_cfg.root_seed, request.experiment.id, dict(validated_params), exec_cfg.repetitions
    )
    per_rep: list[Metrics] = []
    verdicts: list[Verdict] = []
    for rep_seed in seeds.repetitions:
        eng_seed = component_seed(rep_seed, "engine")
        start = time.perf_counter()
        output = request.engine.run(circuit, opts, eng_seed)
        elapsed = time.perf_counter() - start
        verdict = request.experiment.validate(validated_params, output)
        per_rep.append({"wall_time_s": elapsed, "num_qubits": float(circuit.num_qubits)})
        verdicts.append(verdict)
    engine_info = EngineInfo(
        name=request.engine.name,
        version=request.engine_version,
        method=opts.method,
        precision=opts.precision,
    )
    return Result(
        run_id=run_id,
        experiment_id=request.experiment.id,
        result_kind=exec_cfg.result_kind,
        evidence_class=exec_cfg.evidence_class,
        params=validated_params,
        seeds=seeds,
        environment=request.environment,
        engine=engine_info,
        selection_reason=request.selection_reason,
        metrics=tuple(per_rep),
        summary=_summary_metrics(per_rep),
        verdict=_aggregate_verdicts(verdicts),
    )


def _precheck_engine(run: LifecycleRun, request: RunRequest, circuit: Circuit) -> bool:
    """Comprueba disponibilidad y factibilidad antes de pasar a ``running``.

    Devuelve ``True`` si la ejecución puede empezar o ``False`` si la ejecución ya quedó en
    ``skipped`` o ``failed``.
    """
    if not request.engine.available():
        msg = f"motor no disponible: {request.engine.name}"
        if request.skip_if_unavailable:
            run.transition("skipped", reason=msg)
        else:
            run.transition("failed", failure=FailureCause("validated", "EngineUnavailable", msg))
        return False
    try:
        estimate = request.engine.estimate(circuit, request.execution.engine_options())
    except Exception as exc:
        run.transition("failed", failure=FailureCause.from_exception("validated", exc))
        return False
    if not estimate.feasible:
        msg = estimate.reason or "estimación de recursos no factible"
        if request.skip_if_infeasible:
            run.transition("skipped", reason=msg)
        else:
            run.transition("failed", failure=FailureCause("validated", "CapacityExceeded", msg))
        return False
    return True


def run_experiment(
    request: RunRequest,
    *,
    clock: Callable[[], str] = utc_now,
    run_id: str | None = None,
) -> LifecycleRun:
    """Ejecuta un experimento recorriendo su ciclo de vida completo.

    Nunca propaga fallos de validación ni de ejecución del motor: los captura en el estado
    ``failed`` con :class:`FailureCause` serializable.
    """
    exp_id = getattr(request.experiment, "id", "<invalid>")
    raw_params: Params = (
        request.params
        if isinstance(request.params, Mapping)  # pyright: ignore[reportUnnecessaryIsInstance]
        else {}
    )
    run = LifecycleRun(
        run_id=new_run_id() if run_id is None else run_id,
        experiment_id=str(exp_id) if exp_id else "<invalid>",
        params=raw_params,
        clock=clock,
    )
    try:
        validated_params, circuit = _validate_and_build(request)
    except Exception as exc:
        run.transition("failed", failure=FailureCause.from_exception("validated", exc))
        return run

    run.transition("validated", reason="parámetros y circuito validados")
    if not _precheck_engine(run, request, circuit):
        return run

    run.transition("running", reason=f"ejecución iniciada en {request.engine.name}")
    try:
        result = _execute_repetitions(request, validated_params, circuit, run.run_id)
    except Exception as exc:
        run.transition("failed", failure=FailureCause.from_exception("running", exc))
        return run

    run.transition("completed", result=result, reason=f"veredicto: {result.verdict.status}")
    return run
