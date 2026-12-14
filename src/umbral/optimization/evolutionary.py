"""Búsqueda evolutiva multiobjetivo NSGA-II nativa (Deb et al., 2002; #51, UMBRAL-0015).

Explora frentes de Pareto (p. ej. tiempo / memoria / fidelidad) sin dependencias externas
(reutilizando ``UMBRAL-0015``) sobre :class:`~umbral.optimization.harness.EvaluationHarness`:

- Ordenación rápida no dominada (``fast_non_dominated_sort``) con prioridad estricta de
  factibilidad (puerta dura de corrección: todo candidato factible domina a cualquier
  candidato con ``verdict != "pass"`` o restricción violada).
- Distancia de apiñamiento (``crowding_distance``) y selección por torneo binario con
  operador de comparación por rango y apiñamiento.
- Cruce SBX y mutación polinómica para dominios continuos/enteros (con soporte de
  ``log_scale`` y ``step``) y operadores uniformes para categóricos/booleanos.
- Persistencia reproducible del frente de Pareto en JSON canónico y de todos los ensayos en
  ``trials.jsonl``.
"""

from __future__ import annotations

import json
import math
import os
import random
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Final, cast

from umbral.core.contracts import JSONValue
from umbral.core.seeding import derive_seed
from umbral.optimization.harness import (
    CandidateEvaluator,
    EvaluationHarness,
    OptimizationRun,
    SearchOptions,
    StopReason,
    TrialRecord,
    save_trials_jsonl,
    select_best_and_pareto,
)
from umbral.optimization.space import (
    BoolParam,
    FloatParam,
    IntParam,
    ParamValue,
    SearchSpace,
)

__all__ = [
    "DEFAULT_CROSSOVER_PROB",
    "DEFAULT_ETA_CROSSOVER",
    "DEFAULT_ETA_MUTATION",
    "DEFAULT_POPULATION_SIZE",
    "PARETO_SCHEMA_VERSION",
    "NSGA2Options",
    "crowding_distance",
    "fast_non_dominated_sort",
    "load_pareto_front_json",
    "nsga2_search",
    "save_pareto_front_json",
]

PARETO_SCHEMA_VERSION: Final = 1
DEFAULT_POPULATION_SIZE: Final = 20
DEFAULT_CROSSOVER_PROB: Final = 0.9
DEFAULT_ETA_CROSSOVER: Final = 15.0
DEFAULT_ETA_MUTATION: Final = 20.0


@dataclass(frozen=True, slots=True)
class NSGA2Options:
    """Hiperparámetros reproducibles de NSGA-II (#51, Deb et al. 2002)."""

    search: SearchOptions = field(default_factory=SearchOptions)
    population_size: int = DEFAULT_POPULATION_SIZE
    crossover_prob: float = DEFAULT_CROSSOVER_PROB
    mutation_prob: float | None = None
    eta_crossover: float = DEFAULT_ETA_CROSSOVER
    eta_mutation: float = DEFAULT_ETA_MUTATION
    pareto_out_json: Path | None = None

    def __post_init__(self) -> None:
        if isinstance(self.population_size, bool) or self.population_size < 4:
            raise ValueError(
                f"population_size debe ser entero >= 4; recibido {self.population_size}"
            )
        if not math.isfinite(self.crossover_prob) or not 0.0 <= self.crossover_prob <= 1.0:
            raise ValueError("crossover_prob debe estar en [0, 1]")
        if self.mutation_prob is not None and (
            not math.isfinite(self.mutation_prob) or not 0.0 <= self.mutation_prob <= 1.0
        ):
            raise ValueError("mutation_prob debe estar en [0, 1] o None")
        if not math.isfinite(self.eta_crossover) or self.eta_crossover <= 0.0:
            raise ValueError("eta_crossover debe ser finito > 0")
        if not math.isfinite(self.eta_mutation) or self.eta_mutation <= 0.0:
            raise ValueError("eta_mutation debe ser finito > 0")


def _dominates(a: Sequence[float], b: Sequence[float]) -> bool:
    """``True`` si ``a`` domina a ``b`` (menor es mejor en todos los objetivos)."""
    strictly_better = False
    for va, vb in zip(a, b, strict=True):
        if va > vb:
            return False
        if va < vb:
            strictly_better = True
    return strictly_better


def fast_non_dominated_sort(vectors: Sequence[Sequence[float]]) -> list[list[int]]:
    """Ordenación rápida no dominada de Deb et al. (2002); devuelve frentes de índices."""
    n = len(vectors)
    if n == 0:
        return []
    dom_sets: list[list[int]] = [[] for _ in range(n)]
    dom_counts: list[int] = [0] * n
    first_front: list[int] = []

    for i in range(n):
        for j in range(n):
            if i == j:
                continue
            if _dominates(vectors[i], vectors[j]):
                dom_sets[i].append(j)
            elif _dominates(vectors[j], vectors[i]):
                dom_counts[i] += 1
        if dom_counts[i] == 0:
            first_front.append(i)

    fronts: list[list[int]] = []
    current = first_front
    while current:
        fronts.append(current)
        next_front: list[int] = []
        for idx in current:
            for other in dom_sets[idx]:
                dom_counts[other] -= 1
                if dom_counts[other] == 0:
                    next_front.append(other)
        current = next_front
    return fronts


def crowding_distance(
    vectors: Sequence[Sequence[float]],
    front: Sequence[int],
) -> dict[int, float]:
    """Calcula la distancia de apiñamiento de cada individuo en ``front``."""
    m_size = len(front)
    if m_size == 0:
        return {}
    if m_size <= 2:
        return dict.fromkeys(front, math.inf)

    distances: dict[int, float] = dict.fromkeys(front, 0.0)
    n_obj = len(vectors[front[0]])
    for obj_i in range(n_obj):
        ordered = sorted(front, key=lambda idx: (vectors[idx][obj_i], idx))
        lo_val = vectors[ordered[0]][obj_i]
        hi_val = vectors[ordered[-1]][obj_i]
        distances[ordered[0]] = math.inf
        distances[ordered[-1]] = math.inf
        span = hi_val - lo_val
        if span <= 0.0 or not math.isfinite(span):
            continue
        for pos in range(1, m_size - 1):
            curr = ordered[pos]
            if math.isinf(distances[curr]):
                continue
            delta = (vectors[ordered[pos + 1]][obj_i] - vectors[ordered[pos - 1]][obj_i]) / span
            distances[curr] += delta
    return distances


def _to_unit(spec: FloatParam | IntParam, raw: ParamValue) -> float:
    val = float(raw)
    if spec.log_scale:
        lo = math.log(float(spec.low))
        hi = math.log(float(spec.high))
        pos = (math.log(val) - lo) / (hi - lo) if hi > lo else 0.5
    else:
        span = float(spec.high) - float(spec.low)
        pos = (val - float(spec.low)) / span if span > 0.0 else 0.5
    return min(1.0, max(0.0, pos))


def _from_unit(spec: FloatParam | IntParam, unit: float) -> ParamValue:
    clipped = min(1.0, max(0.0, unit))
    if spec.log_scale:
        lo = math.log(float(spec.low))
        hi = math.log(float(spec.high))
        val = math.exp(lo + clipped * (hi - lo))
    else:
        val = float(spec.low) + clipped * (float(spec.high) - float(spec.low))

    if isinstance(spec, FloatParam):
        return min(spec.high, max(spec.low, val))

    steps = round((val - spec.low) / spec.step)
    snapped = min(spec.high, max(spec.low, spec.low + steps * spec.step))
    if (snapped - spec.low) % spec.step != 0:
        snapped = spec.low + ((snapped - spec.low) // spec.step) * spec.step
    return int(snapped)


def _sbx_pair(u1: float, u2: float, eta: float, rng: random.Random) -> tuple[float, float]:
    if abs(u1 - u2) <= 1e-12:
        return u1, u2
    rand = rng.random()
    beta = (
        (2.0 * rand) ** (1.0 / (eta + 1.0))
        if rand <= 0.5
        else (1.0 / max(1e-12, 2.0 * (1.0 - rand))) ** (1.0 / (eta + 1.0))
    )
    c1 = min(1.0, max(0.0, 0.5 * ((1.0 + beta) * u1 + (1.0 - beta) * u2)))
    c2 = min(1.0, max(0.0, 0.5 * ((1.0 - beta) * u1 + (1.0 + beta) * u2)))
    return c1, c2


def _poly_mutate(unit: float, eta: float, rng: random.Random) -> float:
    """Mutación polinómica acotada en [0, 1] (Deb et al., 2002)."""
    rand = rng.random()
    inv_eta = 1.0 / (eta + 1.0)
    if rand < 0.5:
        xy = 1.0 - unit
        val = 2.0 * rand + (1.0 - 2.0 * rand) * (xy ** (eta + 1.0))
        delta = (val**inv_eta) - 1.0
    else:
        xy = unit
        val = 2.0 * (1.0 - rand) + 2.0 * (rand - 0.5) * (xy ** (eta + 1.0))
        delta = 1.0 - (val**inv_eta)
    return min(1.0, max(0.0, unit + delta))


def _crossover_and_mutate(
    space: SearchSpace,
    parent_a: Mapping[str, ParamValue],
    parent_b: Mapping[str, ParamValue],
    opts: NSGA2Options,
    rng: random.Random,
) -> dict[str, ParamValue]:
    mut_p = (
        min(0.5, max(0.05, 1.0 / float(len(space.parameters))))
        if opts.mutation_prob is None
        else opts.mutation_prob
    )
    do_cross = rng.random() < opts.crossover_prob
    child: dict[str, ParamValue] = {}
    for spec in space.parameters:
        va = parent_a[spec.name]
        vb = parent_b[spec.name]
        if isinstance(spec, (FloatParam, IntParam)):
            ua = _to_unit(spec, va)
            ub = _to_unit(spec, vb)
            if do_cross:
                c1, c2 = _sbx_pair(ua, ub, opts.eta_crossover, rng)
                u_val = c1 if rng.random() < 0.5 else c2
            else:
                u_val = ua if rng.random() < 0.5 else ub
            if rng.random() < mut_p:
                u_val = _poly_mutate(u_val, opts.eta_mutation, rng)
            child[spec.name] = _from_unit(spec, u_val)
        else:
            picked = (va if rng.random() < 0.5 else vb) if do_cross else va
            if rng.random() < mut_p:
                if isinstance(spec, BoolParam):
                    picked = not bool(picked)
                else:
                    picked = rng.choice(spec.choices)
            child[spec.name] = picked
    return child


def _rank_population(
    population: Sequence[TrialRecord],
) -> tuple[list[int], dict[int, int], dict[int, float]]:
    """Ordena ``population`` por factibilidad, frente no dominado y crowding distance."""
    feasible_indices = [
        i
        for i, rec in enumerate(population)
        if rec.evaluation.feasible and rec.evaluation.objective_vector is not None
    ]
    infeasible_indices = [i for i in range(len(population)) if i not in set(feasible_indices)]

    ranks: dict[int, int] = {}
    crowding: dict[int, float] = {}
    ordered: list[int] = []

    if feasible_indices:
        feas_vecs = [
            cast("tuple[float, ...]", population[i].evaluation.objective_vector)
            for i in feasible_indices
        ]
        fronts = fast_non_dominated_sort(feas_vecs)
        for rank_idx, local_front in enumerate(fronts):
            dists = crowding_distance(feas_vecs, local_front)
            local_front_sorted = sorted(
                local_front,
                key=lambda li: (-dists[li], population[feasible_indices[li]].trial_index),
            )
            for li in local_front_sorted:
                global_i = feasible_indices[li]
                ranks[global_i] = rank_idx
                crowding[global_i] = dists[li]
                ordered.append(global_i)

    bad_rank = len(ordered) + 1
    for gi in infeasible_indices:
        ranks[gi] = bad_rank
        crowding[gi] = 0.0
        ordered.append(gi)
    return ordered, ranks, crowding


def _tournament_pick(
    population: Sequence[TrialRecord],
    ranks: Mapping[int, int],
    crowding: Mapping[int, float],
    rng: random.Random,
) -> TrialRecord:
    i = rng.randrange(len(population))
    j = rng.randrange(len(population))
    if ranks[i] < ranks[j]:
        return population[i]
    if ranks[j] < ranks[i]:
        return population[j]
    return population[i] if crowding[i] >= crowding[j] else population[j]


def _atomic_write_bytes(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.tmp.{os.getpid()}")
    tmp.write_bytes(data)
    os.replace(tmp, path)


def save_pareto_front_json(run: OptimizationRun, path: Path) -> int:
    """Persiste el frente de Pareto reproducible en JSON canónico de forma atómica (#51)."""
    pareto_list: list[JSONValue] = [t.to_dict() for t in run.pareto_trials]
    payload: dict[str, JSONValue] = {
        "schema_version": PARETO_SCHEMA_VERSION,
        "space_name": run.space_name,
        "target_path": run.target_path,
        "strategy": run.strategy,
        "root_seed": run.root_seed,
        "trials_completed": len(run.trials),
        "feasible_trials": run.feasible_count,
        "pareto_count": len(run.pareto_trials),
        "pareto_trials": pareto_list,
    }
    raw = json.dumps(payload, indent=2, sort_keys=True, ensure_ascii=False, allow_nan=False) + "\n"
    _atomic_write_bytes(path, raw.encode("utf-8"))
    return len(run.pareto_trials)


def load_pareto_front_json(path: Path) -> dict[str, JSONValue]:
    """Carga un frente de Pareto persistido por :func:`save_pareto_front_json`."""
    parsed = cast("object", json.loads(path.read_text(encoding="utf-8")))
    if not isinstance(parsed, dict):
        raise ValueError(f"formato de frente de Pareto inválido en {path}")
    data = cast("dict[str, JSONValue]", parsed)
    if data.get("schema_version") != PARETO_SCHEMA_VERSION:
        raise ValueError(f"formato de frente de Pareto inválido en {path}")
    return data


def _budget_exhausted(
    trials_done: int,
    start_time: float,
    opts: SearchOptions,
) -> StopReason | None:
    if opts.budget.max_trials is not None and trials_done >= opts.budget.max_trials:
        return "max_trials"
    if opts.budget.max_wall_s is not None and (opts.clock() - start_time) >= opts.budget.max_wall_s:
        return "max_wall_s"
    return None


def nsga2_search(
    space: SearchSpace,
    evaluator: CandidateEvaluator,
    *,
    options: NSGA2Options | None = None,
) -> OptimizationRun:
    """Ejecuta NSGA-II elitista reproducible dentro del presupuesto y allowlist (#51)."""
    opts = NSGA2Options() if options is None else options
    search = opts.search
    harness = EvaluationHarness(space, evaluator, clock=search.clock)
    evo_seed = derive_seed(search.seed, "optimization", "nsga2", space.name)
    rng = random.Random(evo_seed)  # noqa: S311 - muestreo evolutivo reproducible por semilla

    start = search.clock()
    trials: list[TrialRecord] = []
    population: list[TrialRecord] = []
    stop_reason: StopReason = "max_trials"

    # Población inicial (generación 0).
    while len(population) < opts.population_size:
        reason = _budget_exhausted(len(trials), start, search)
        if reason is not None:
            stop_reason = reason
            break
        idx = len(trials)
        use_default = idx == 0 and search.include_default
        cand = space.default_candidate() if use_default else space.sample(rng)
        t_seed = derive_seed(search.seed, "optimization", "trial", idx)
        rec = harness.evaluate(cand, trial_index=idx, seed=t_seed)
        trials.append(rec)
        population.append(rec)

    # Generaciones elitistas (mu + lambda) hasta agotar presupuesto.
    while _budget_exhausted(len(trials), start, search) is None:
        _, ranks, crowding = _rank_population(population)
        offspring: list[TrialRecord] = []
        for _ in range(opts.population_size):
            reason = _budget_exhausted(len(trials), start, search)
            if reason is not None:
                stop_reason = reason
                break
            p1 = _tournament_pick(population, ranks, crowding, rng)
            p2 = _tournament_pick(population, ranks, crowding, rng)
            child = _crossover_and_mutate(
                space,
                p1.evaluation.candidate,
                p2.evaluation.candidate,
                opts,
                rng,
            )
            idx = len(trials)
            rec = harness.evaluate(
                child,
                trial_index=idx,
                seed=derive_seed(search.seed, "optimization", "trial", idx),
            )
            trials.append(rec)
            offspring.append(rec)

        combined = population + offspring
        order, _, _ = _rank_population(combined)
        population = [combined[i] for i in order[: opts.population_size]]

    final_reason = _budget_exhausted(len(trials), start, search)
    if final_reason is not None:
        stop_reason = final_reason

    elapsed = max(0.0, search.clock() - start)
    if search.out_jsonl is not None:
        save_trials_jsonl(trials, search.out_jsonl)

    best, pareto = select_best_and_pareto(trials)
    run = OptimizationRun(
        space_name=space.name,
        target_path=space.target_path,
        strategy="nsga2",
        root_seed=search.seed,
        budget=search.budget,
        trials=tuple(trials),
        elapsed_s=elapsed,
        stop_reason=stop_reason,
        best_trial=best,
        pareto_trials=pareto,
    )
    if opts.pareto_out_json is not None:
        save_pareto_front_json(run, opts.pareto_out_json)
    return run
