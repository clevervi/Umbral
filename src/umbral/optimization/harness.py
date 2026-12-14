"""Harness de evaluación de candidatos y Random Search reproducible (#49, UMBRAL-0014).

Implementa la línea base obligatoria de optimización (Bergstra y Bengio, 2012, JMLR 13):

- Presupuesto estricto por número de ensayos (``max_trials``) y/o tiempo de pared
  (``max_wall_s``).
- Reproducibilidad completa mediante árbol de semillas (:mod:`umbral.core.seeding`).
- Puerta dura de corrección (:func:`umbral.optimization.space.evaluate_candidate`): cualquier
  fallo de validación o excepción del evaluador se registra y descarta sin detener la búsqueda.
- Persistencia determinista de ensayos en JSON Lines (``trials.jsonl``).
"""

from __future__ import annotations

import json
import math
import os
import random
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Final, Literal, cast

from umbral.core.contracts import JSONValue, Verdict
from umbral.core.seeding import derive_seed
from umbral.optimization.space import (
    CandidateEvaluation,
    ParamValue,
    SearchSpace,
    evaluate_candidate,
    rank_evaluations,
    select_pareto_front,
)

__all__ = [
    "TRIAL_SCHEMA_VERSION",
    "Budget",
    "CandidateEvaluator",
    "EvaluationHarness",
    "OptimizationRun",
    "SearchOptions",
    "StopReason",
    "TrialRecord",
    "load_trials_jsonl",
    "random_search",
    "save_trials_jsonl",
    "select_best_and_pareto",
]

TRIAL_SCHEMA_VERSION: Final = 1
StopReason = Literal["max_trials", "max_wall_s", "exhausted"]
CandidateEvaluator = Callable[
    [Mapping[str, ParamValue], int],
    tuple[Mapping[str, float], Verdict],
]


@dataclass(frozen=True, slots=True)
class Budget:
    """Presupuesto de búsqueda por número de ensayos y/o tiempo máximo en segundos."""

    max_trials: int | None = 20
    max_wall_s: float | None = None

    def __post_init__(self) -> None:
        if self.max_trials is None and self.max_wall_s is None:
            raise ValueError("Budget requiere al menos max_trials o max_wall_s")
        if self.max_trials is not None and (
            isinstance(self.max_trials, bool) or self.max_trials < 1
        ):
            raise ValueError(f"max_trials debe ser entero >= 1; recibido {self.max_trials!r}")
        if self.max_wall_s is not None and (
            isinstance(self.max_wall_s, bool)
            or not math.isfinite(self.max_wall_s)
            or self.max_wall_s <= 0.0
        ):
            raise ValueError(f"max_wall_s debe ser finito y > 0; recibido {self.max_wall_s!r}")

    def to_dict(self) -> dict[str, JSONValue]:
        return {"max_trials": self.max_trials, "max_wall_s": self.max_wall_s}


@dataclass(frozen=True, slots=True)
class SearchOptions:
    """Opciones reproducibles para :func:`random_search` y buscadores derivados."""

    budget: Budget = field(default_factory=Budget)
    seed: int = 0
    include_default: bool = True
    out_jsonl: Path | None = None
    clock: Callable[[], float] = time.perf_counter

    def __post_init__(self) -> None:
        if isinstance(self.seed, bool) or not 0 <= self.seed < (1 << 64):
            raise ValueError(f"seed fuera de [0, 2**64): {self.seed!r}")


@dataclass(frozen=True, slots=True)
class TrialRecord:
    """Registro inmutable y serializable de un ensayo individual."""

    trial_index: int
    seed: int
    evaluation: CandidateEvaluation
    wall_s: float
    error: str | None = None

    def to_dict(self) -> dict[str, JSONValue]:
        cand_map = cast("dict[str, JSONValue]", dict(sorted(self.evaluation.candidate.items())))
        metrics_map = cast("dict[str, JSONValue]", dict(sorted(self.evaluation.metrics.items())))
        reasons_list: list[JSONValue] = list(self.evaluation.discard_reasons)
        vec_list: list[JSONValue] | None = (
            None
            if self.evaluation.objective_vector is None
            else list(self.evaluation.objective_vector)
        )
        return {
            "schema_version": TRIAL_SCHEMA_VERSION,
            "trial_index": self.trial_index,
            "seed": self.seed,
            "candidate": cand_map,
            "metrics": metrics_map,
            "verdict": {
                "status": self.evaluation.verdict.status,
                "detail": self.evaluation.verdict.detail,
                "max_error": self.evaluation.verdict.max_error,
            },
            "feasible": self.evaluation.feasible,
            "discard_reasons": reasons_list,
            "scalar_score": self.evaluation.scalar_score,
            "objective_vector": vec_list,
            "wall_s": self.wall_s,
            "error": self.error,
        }


@dataclass(frozen=True, slots=True)
class OptimizationRun:
    """Resumen completo y reproducible de una corrida de optimización."""

    space_name: str
    target_path: str
    strategy: str
    root_seed: int
    budget: Budget
    trials: tuple[TrialRecord, ...]
    elapsed_s: float
    stop_reason: StopReason
    best_trial: TrialRecord | None
    pareto_trials: tuple[TrialRecord, ...]

    @property
    def feasible_count(self) -> int:
        return sum(1 for t in self.trials if t.evaluation.feasible)

    def to_dict(self) -> dict[str, JSONValue]:
        pareto_list: list[JSONValue] = [t.to_dict() for t in self.pareto_trials]
        return {
            "schema_version": TRIAL_SCHEMA_VERSION,
            "space_name": self.space_name,
            "target_path": self.target_path,
            "strategy": self.strategy,
            "root_seed": self.root_seed,
            "budget": self.budget.to_dict(),
            "trials_completed": len(self.trials),
            "feasible_trials": self.feasible_count,
            "elapsed_s": self.elapsed_s,
            "stop_reason": self.stop_reason,
            "best_trial": None if self.best_trial is None else self.best_trial.to_dict(),
            "pareto_trials": pareto_list,
        }


class EvaluationHarness:
    """Ejecuta y valida candidatos dentro de ``space`` aislando fallos del evaluador."""

    def __init__(
        self,
        space: SearchSpace,
        evaluator: CandidateEvaluator,
        *,
        clock: Callable[[], float] = time.perf_counter,
    ) -> None:
        self._space = space
        self._evaluator = evaluator
        self._clock = clock

    @property
    def space(self) -> SearchSpace:
        return self._space

    def evaluate(
        self,
        candidate: Mapping[str, object],
        *,
        trial_index: int,
        seed: int,
    ) -> TrialRecord:
        validated = self._space.validate_candidate(candidate)
        t0 = self._clock()
        err_msg: str | None = None
        metrics: Mapping[str, float]
        try:
            metrics, verdict = self._evaluator(validated, seed)
        except Exception as exc:
            err_msg = f"{type(exc).__name__}: {exc}"
            metrics = {}
            verdict = Verdict("fail", f"excepción del evaluador: {err_msg}")
        elapsed = max(0.0, self._clock() - t0)
        evaluation = evaluate_candidate(self._space, validated, metrics, verdict)
        return TrialRecord(
            trial_index=trial_index,
            seed=seed,
            evaluation=evaluation,
            wall_s=elapsed,
            error=err_msg,
        )


def _atomic_write_bytes(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.tmp.{os.getpid()}")
    tmp.write_bytes(data)
    os.replace(tmp, path)


def save_trials_jsonl(trials: Sequence[TrialRecord], path: Path) -> int:
    """Persiste ``trials`` en JSON Lines canónico (sin ``NaN`` ni infinitos) de forma atómica."""
    lines = [
        json.dumps(
            trial.to_dict(),
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=False,
            allow_nan=False,
        )
        + "\n"
        for trial in trials
    ]
    _atomic_write_bytes(path, "".join(lines).encode("utf-8"))
    return len(trials)


def load_trials_jsonl(path: Path) -> list[dict[str, JSONValue]]:
    """Lee ensayos persistidos por :func:`save_trials_jsonl`."""
    if not path.exists():
        return []
    rows: list[dict[str, JSONValue]] = []
    for lineno, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        stripped = line.strip()
        if not stripped:
            continue
        parsed = json.loads(stripped)
        if not isinstance(parsed, dict):
            raise ValueError(f"{path}:{lineno}: cada línea JSONL debe ser un objeto JSON")
        rows.append(cast("dict[str, JSONValue]", parsed))
    return rows


def select_best_and_pareto(
    trials: Sequence[TrialRecord],
) -> tuple[TrialRecord | None, tuple[TrialRecord, ...]]:
    """Extrae el mejor ensayo factible y el frente de Pareto no dominado."""
    evals = [t.evaluation for t in trials]
    by_eval_id = {id(t.evaluation): t for t in trials}
    ranked = rank_evaluations(evals)
    best = by_eval_id[id(ranked[0])] if ranked else None
    front_evals = select_pareto_front(evals)
    pareto = tuple(by_eval_id[id(ev)] for ev in front_evals)
    return best, pareto


def random_search(
    space: SearchSpace,
    evaluator: CandidateEvaluator,
    *,
    options: SearchOptions | None = None,
) -> OptimizationRun:
    """Línea base Random Search reproducible con presupuesto de ensayos y/o tiempo (#49)."""
    opts = SearchOptions() if options is None else options
    harness = EvaluationHarness(space, evaluator, clock=opts.clock)
    sample_seed = derive_seed(opts.seed, "optimization", "random_search", space.name)
    rng = random.Random(sample_seed)  # noqa: S311 - muestreo reproducible de hiperparámetros

    start = opts.clock()
    trials: list[TrialRecord] = []
    stop_reason: StopReason = "max_trials"

    while True:
        idx = len(trials)
        if opts.budget.max_trials is not None and idx >= opts.budget.max_trials:
            stop_reason = "max_trials"
            break
        if opts.budget.max_wall_s is not None and (opts.clock() - start) >= opts.budget.max_wall_s:
            stop_reason = "max_wall_s"
            break

        if idx == 0 and opts.include_default:
            candidate = space.default_candidate()
        else:
            candidate = space.sample(rng)
        trial_seed = derive_seed(opts.seed, "optimization", "trial", idx)
        record = harness.evaluate(candidate, trial_index=idx, seed=trial_seed)
        trials.append(record)

    elapsed = max(0.0, opts.clock() - start)
    if opts.out_jsonl is not None:
        save_trials_jsonl(trials, opts.out_jsonl)

    best, pareto = select_best_and_pareto(trials)
    return OptimizationRun(
        space_name=space.name,
        target_path=space.target_path,
        strategy="random_search",
        root_seed=opts.seed,
        budget=opts.budget,
        trials=tuple(trials),
        elapsed_s=elapsed,
        stop_reason=stop_reason,
        best_trial=best,
        pareto_trials=pareto,
    )
