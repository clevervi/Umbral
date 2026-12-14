"""Optimización bayesiana mediante TPE nativo (Bergstra et al., 2011; #50, UMBRAL-0015).

Implementación independiente del *Tree-structured Parzen Estimator* (TPE) usando únicamente
la biblioteca estándar y :mod:`umbral.core` / :mod:`umbral.benchmarking` (sin dependencias
externas como Optuna/SQLAlchemy; justificación completa en ``UMBRAL-0015``):

- Modela densidades condicionales ``l(x)`` (mejores ``gamma`` ensayos factibles) y ``g(x)``
  (resto de ensayos factibles **más** ensayos no factibles o con ``verdict != "pass"``,
  alejando la búsqueda de regiones inválidas).
- Soporta dominios ``FloatParam`` (lineal y log), ``IntParam`` (con ``step`` y ``log``),
  ``CategoricalParam`` y ``BoolParam``.
- Reproducible por semilla vía :func:`~umbral.core.seeding.derive_seed` y compatible con
  :class:`~umbral.optimization.harness.EvaluationHarness` y ``trials.jsonl``.
"""

from __future__ import annotations

import math
import random
import statistics
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Final

from umbral.benchmarking.compare import mann_whitney_u
from umbral.core.contracts import JSONValue
from umbral.core.seeding import derive_seed
from umbral.optimization.harness import (
    Budget,
    CandidateEvaluator,
    EvaluationHarness,
    OptimizationRun,
    SearchOptions,
    StopReason,
    TrialRecord,
    random_search,
    save_trials_jsonl,
    select_best_and_pareto,
)
from umbral.optimization.space import (
    BoolParam,
    CategoricalParam,
    FloatParam,
    IntParam,
    ParamSpec,
    ParamValue,
    SearchSpace,
)

__all__ = [
    "DEFAULT_GAMMA",
    "DEFAULT_N_EI_CANDIDATES",
    "DEFAULT_STARTUP_TRIALS",
    "OptimizerComparison",
    "TPEOptions",
    "compare_tpe_vs_random",
    "tpe_search",
]

DEFAULT_STARTUP_TRIALS: Final = 8
DEFAULT_GAMMA: Final = 0.25
DEFAULT_N_EI_CANDIDATES: Final = 24

_MIN_BANDWIDTH: Final = 0.05
_MAX_BANDWIDTH: Final = 0.45
_SQRT_2PI: Final = math.sqrt(2.0 * math.pi)
_SQRT_2: Final = math.sqrt(2.0)


@dataclass(frozen=True, slots=True)
class TPEOptions:
    """Hiperparámetros reproducibles del estimador TPE (#50, UMBRAL-0015)."""

    search: SearchOptions = field(default_factory=SearchOptions)
    startup_trials: int = DEFAULT_STARTUP_TRIALS
    gamma: float = DEFAULT_GAMMA
    n_ei_candidates: int = DEFAULT_N_EI_CANDIDATES
    prior_weight: float = 1.0

    def __post_init__(self) -> None:
        if isinstance(self.startup_trials, bool) or self.startup_trials < 2:
            raise ValueError(f"startup_trials debe ser entero >= 2; recibido {self.startup_trials}")
        if not math.isfinite(self.gamma) or not 0.05 <= self.gamma <= 0.5:
            raise ValueError(f"gamma debe estar en [0.05, 0.5]; recibido {self.gamma}")
        if isinstance(self.n_ei_candidates, bool) or self.n_ei_candidates < 2:
            raise ValueError("n_ei_candidates debe ser entero >= 2")
        if not math.isfinite(self.prior_weight) or self.prior_weight <= 0.0:
            raise ValueError("prior_weight debe ser finito > 0")


@dataclass(frozen=True, slots=True)
class OptimizerComparison:
    """Comparativa estadística multi-semilla entre Random Search (#49) y TPE (#50)."""

    space_name: str
    seeds: tuple[int, ...]
    random_scores: tuple[float, ...]
    tpe_scores: tuple[float, ...]
    random_median: float
    tpe_median: float
    p_value: float
    cliffs_delta: float
    tpe_wins: int
    random_wins: int
    ties: int
    alpha: float

    @property
    def tpe_significantly_better(self) -> bool:
        """``True`` si TPE logra menor puntuación mediana con ``p_value < alpha``."""
        return self.tpe_median < self.random_median and self.p_value < self.alpha

    def to_dict(self) -> dict[str, JSONValue]:
        seeds_list: list[JSONValue] = list(self.seeds)
        rand_list: list[JSONValue] = list(self.random_scores)
        tpe_list: list[JSONValue] = list(self.tpe_scores)
        return {
            "space_name": self.space_name,
            "seeds": seeds_list,
            "random_scores": rand_list,
            "tpe_scores": tpe_list,
            "random_median": self.random_median,
            "tpe_median": self.tpe_median,
            "p_value": self.p_value,
            "cliffs_delta": self.cliffs_delta,
            "tpe_wins": self.tpe_wins,
            "random_wins": self.random_wins,
            "ties": self.ties,
            "alpha": self.alpha,
            "tpe_significantly_better": self.tpe_significantly_better,
        }


def _normal_cdf(x: float) -> float:
    return 0.5 * (1.0 + math.erf(x / _SQRT_2))


def _logsumexp(values: Sequence[float]) -> float:
    peak = max(values)
    total = math.fsum(math.exp(v - peak) for v in values)
    return peak + math.log(total)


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

    # IntParam: ajustar al paso más cercano dentro de [low, high].
    steps = round((val - spec.low) / spec.step)
    snapped = spec.low + steps * spec.step
    snapped = min(spec.high, max(spec.low, snapped))
    if (snapped - spec.low) % spec.step != 0:
        snapped = spec.low + ((snapped - spec.low) // spec.step) * spec.step
    return int(snapped)


def _trunc_normal_logpdf(x: float, mean: float, sigma: float) -> float:
    z_lo = (0.0 - mean) / sigma
    z_hi = (1.0 - mean) / sigma
    norm = max(1e-12, _normal_cdf(z_hi) - _normal_cdf(z_lo))
    diff = (x - mean) / sigma
    return -0.5 * diff * diff - math.log(sigma * _SQRT_2PI * norm)


def _sample_trunc_normal(rng: random.Random, mean: float, sigma: float) -> float:
    for _ in range(32):
        draw = rng.gauss(mean, sigma)
        if 0.0 <= draw <= 1.0:
            return draw
    return min(1.0, max(0.0, rng.gauss(mean, sigma)))


def _component_sigmas(obs_units: Sequence[float]) -> tuple[float, ...]:
    """Anchos de banda adaptativos por componente (Bergstra et al., 2011 / Optuna TPE).

    Cada observación toma el máximo entre las distancias a sus vecinos ordenados (incluyendo el
    centro del prior 0,5) y un suelo que decrece como ``1 / (n + 1)``, evitando colapso prematuro
    cuando ``n`` es pequeño y afinando la explotación conforme crecen los ensayos buenos.
    """
    n = len(obs_units)
    if n == 0:
        return ()
    floor = max(_MIN_BANDWIDTH, 1.0 / float(n + 2))
    # Ordenamos junto con el centro del prior (0.5) para calcular distancias a vecinos.
    pts = sorted([*obs_units, 0.5])
    # Mapa de cada valor único a su ancho de banda por vecino.
    bw_by_val: dict[float, float] = {}
    for idx, val in enumerate(pts):
        left = val - pts[idx - 1] if idx > 0 else val
        right = pts[idx + 1] - val if idx + 1 < len(pts) else 1.0 - val
        bw = max(left, right, floor)
        bw_by_val[val] = min(_MAX_BANDWIDTH, max(bw_by_val.get(val, 0.0), bw))
    return tuple(bw_by_val[u] for u in obs_units)


def _numeric_log_density(
    unit_x: float,
    obs_units: Sequence[float],
    prior_weight: float,
) -> float:
    n = len(obs_units)
    if n == 0:
        return 0.0
    # Prior uniforme con fracción simétrica suave + mezcla KDE con anchos de banda adaptativos.
    eps = prior_weight / (prior_weight + 10.0)
    sigmas = _component_sigmas(obs_units)
    terms: list[float] = [math.log(eps)]
    comp_log_w = math.log((1.0 - eps) / float(n))
    for mu, sigma in zip(obs_units, sigmas, strict=True):
        terms.append(comp_log_w + _trunc_normal_logpdf(unit_x, mu, sigma))
    return _logsumexp(terms)


def _sample_numeric(
    spec: FloatParam | IntParam,
    good_units: Sequence[float],
    prior_weight: float,
    rng: random.Random,
) -> ParamValue:
    n = len(good_units)
    eps = prior_weight / (prior_weight + 10.0)
    if n == 0 or rng.random() < eps:
        return spec.sample(rng)
    sigmas = _component_sigmas(good_units)
    pick = rng.randrange(n)
    return _from_unit(spec, _sample_trunc_normal(rng, good_units[pick], sigmas[pick]))


def _categorical_log_prob(
    value: ParamValue,
    choices: Sequence[ParamValue],
    obs: Sequence[ParamValue],
    prior_weight: float,
) -> float:
    n = len(obs)
    k = float(len(choices))
    if n == 0:
        return -math.log(k)
    # Suavizado simétrico decreciente con n (alto al inicio para explorar, bajo con más datos).
    eps = prior_weight / (prior_weight + float(n))
    # Capamos eps en [0.08, 0.35] de forma uniforme para l y g mediante mezcla empírica.
    mix = min(0.35, max(0.08, eps))
    emp = float(sum(1 for item in obs if item == value)) / float(n)
    return math.log((1.0 - mix) * emp + mix / k)


def _sample_categorical(
    choices: Sequence[ParamValue],
    good_obs: Sequence[ParamValue],
    prior_weight: float,
    rng: random.Random,
) -> ParamValue:
    n = len(good_obs)
    if n == 0:
        return rng.choice(choices)
    k = float(len(choices))
    mix = min(0.35, max(0.08, prior_weight / (prior_weight + float(n))))
    weights = [
        (1.0 - mix) * (float(sum(1 for item in good_obs if item == ch)) / float(n)) + mix / k
        for ch in choices
    ]
    return rng.choices(choices, weights=weights, k=1)[0]


def _param_choices(spec: CategoricalParam | BoolParam) -> tuple[ParamValue, ...]:
    if isinstance(spec, BoolParam):
        return (False, True)
    return spec.choices


def _sample_from_good(
    space: SearchSpace,
    good_cands: Sequence[Mapping[str, ParamValue]],
    prior_weight: float,
    rng: random.Random,
) -> dict[str, ParamValue]:
    proposal: dict[str, ParamValue] = {}
    for spec in space.parameters:
        if isinstance(spec, (FloatParam, IntParam)):
            units = [_to_unit(spec, c[spec.name]) for c in good_cands]
            proposal[spec.name] = _sample_numeric(spec, units, prior_weight, rng)
        else:
            choices = _param_choices(spec)
            obs = [c[spec.name] for c in good_cands]
            proposal[spec.name] = _sample_categorical(choices, obs, prior_weight, rng)
    return proposal


def _score_log_ratio(
    spec: ParamSpec,
    value: ParamValue,
    good_vals: Sequence[ParamValue],
    bad_vals: Sequence[ParamValue],
    prior_weight: float,
) -> float:
    if isinstance(spec, (FloatParam, IntParam)):
        ux = _to_unit(spec, value)
        g_units = [_to_unit(spec, v) for v in good_vals]
        b_units = [_to_unit(spec, v) for v in bad_vals]
        return _numeric_log_density(ux, g_units, prior_weight) - _numeric_log_density(
            ux, b_units, prior_weight
        )
    choices = _param_choices(spec)
    return _categorical_log_prob(value, choices, good_vals, prior_weight) - _categorical_log_prob(
        value, choices, bad_vals, prior_weight
    )


def _split_good_and_bad(
    trials: Sequence[TrialRecord],
    gamma: float,
) -> tuple[list[Mapping[str, ParamValue]], list[Mapping[str, ParamValue]]]:
    feasible = [
        t for t in trials if t.evaluation.feasible and t.evaluation.scalar_score is not None
    ]
    infeasible = [t for t in trials if not t.evaluation.feasible]
    feasible.sort(key=lambda t: (float(t.evaluation.scalar_score or 0.0), t.trial_index))

    if not feasible:
        return [], [t.evaluation.candidate for t in infeasible]

    n_good = max(1, math.ceil(gamma * len(feasible)))
    if n_good >= len(feasible) and not infeasible and len(feasible) >= 2:
        n_good = len(feasible) - 1

    good = [t.evaluation.candidate for t in feasible[:n_good]]
    bad = [t.evaluation.candidate for t in feasible[n_good:]] + [
        t.evaluation.candidate for t in infeasible
    ]
    return good, bad


def _propose_tpe_candidate(
    space: SearchSpace,
    trials: Sequence[TrialRecord],
    opts: TPEOptions,
    rng: random.Random,
) -> dict[str, ParamValue]:
    if len(trials) < opts.startup_trials:
        return space.sample(rng)

    good, bad = _split_good_and_bad(trials, opts.gamma)
    if not good or not bad:
        return space.sample(rng)

    good_by_param = {spec.name: [c[spec.name] for c in good] for spec in space.parameters}
    bad_by_param = {spec.name: [c[spec.name] for c in bad] for spec in space.parameters}

    best_cand: dict[str, ParamValue] | None = None
    best_ei = -math.inf
    for _ in range(opts.n_ei_candidates):
        cand = _sample_from_good(space, good, opts.prior_weight, rng)
        ei = math.fsum(
            _score_log_ratio(
                spec,
                cand[spec.name],
                good_by_param[spec.name],
                bad_by_param[spec.name],
                opts.prior_weight,
            )
            for spec in space.parameters
        )
        if ei > best_ei:
            best_ei = ei
            best_cand = cand
    return space.sample(rng) if best_cand is None else best_cand


def tpe_search(
    space: SearchSpace,
    evaluator: CandidateEvaluator,
    *,
    options: TPEOptions | None = None,
) -> OptimizationRun:
    """Búsqueda bayesiana reproducible con TPE independiente (#50, UMBRAL-0015)."""
    opts = TPEOptions() if options is None else options
    search = opts.search
    harness = EvaluationHarness(space, evaluator, clock=search.clock)
    sample_seed = derive_seed(search.seed, "optimization", "tpe", space.name)
    rng = random.Random(sample_seed)  # noqa: S311 - muestreo reproducible de hiperparámetros

    start = search.clock()
    trials: list[TrialRecord] = []
    stop_reason: StopReason = "max_trials"

    while True:
        idx = len(trials)
        if search.budget.max_trials is not None and idx >= search.budget.max_trials:
            stop_reason = "max_trials"
            break
        if (
            search.budget.max_wall_s is not None
            and (search.clock() - start) >= search.budget.max_wall_s
        ):
            stop_reason = "max_wall_s"
            break

        if idx == 0 and search.include_default:
            candidate = space.default_candidate()
        else:
            candidate = _propose_tpe_candidate(space, trials, opts, rng)

        trial_seed = derive_seed(search.seed, "optimization", "trial", idx)
        trials.append(harness.evaluate(candidate, trial_index=idx, seed=trial_seed))

    elapsed = max(0.0, search.clock() - start)
    if search.out_jsonl is not None:
        save_trials_jsonl(trials, search.out_jsonl)

    best, pareto = select_best_and_pareto(trials)
    return OptimizationRun(
        space_name=space.name,
        target_path=space.target_path,
        strategy="tpe",
        root_seed=search.seed,
        budget=search.budget,
        trials=tuple(trials),
        elapsed_s=elapsed,
        stop_reason=stop_reason,
        best_trial=best,
        pareto_trials=pareto,
    )


def compare_tpe_vs_random(
    space: SearchSpace,
    evaluator: CandidateEvaluator,
    *,
    seeds: Sequence[int],
    budget: Budget,
    startup_trials: int = DEFAULT_STARTUP_TRIALS,
) -> OptimizerComparison:
    """Evalúa TPE frente a Random Search con las mismas semillas y Mann-Whitney U (#50)."""
    seed_tuple = tuple(seeds)
    if len(seed_tuple) < 2:
        raise ValueError("compare_tpe_vs_random requiere al menos 2 semillas")
    alpha = 0.05

    rand_scores: list[float] = []
    tpe_scores: list[float] = []
    tpe_wins = 0
    random_wins = 0
    ties = 0

    for seed in seed_tuple:
        r_run = random_search(
            space,
            evaluator,
            options=SearchOptions(budget=budget, seed=seed, include_default=False),
        )
        t_run = tpe_search(
            space,
            evaluator,
            options=TPEOptions(
                search=SearchOptions(budget=budget, seed=seed, include_default=False),
                startup_trials=startup_trials,
            ),
        )
        if r_run.best_trial is None or r_run.best_trial.evaluation.scalar_score is None:
            raise ValueError(f"random_search no encontró candidato factible con seed={seed}")
        if t_run.best_trial is None or t_run.best_trial.evaluation.scalar_score is None:
            raise ValueError(f"tpe_search no encontró candidato factible con seed={seed}")

        rs = float(r_run.best_trial.evaluation.scalar_score)
        ts = float(t_run.best_trial.evaluation.scalar_score)
        rand_scores.append(rs)
        tpe_scores.append(ts)
        if ts < rs - 1e-12:
            tpe_wins += 1
        elif rs < ts - 1e-12:
            random_wins += 1
        else:
            ties += 1

    mwu = mann_whitney_u(rand_scores, tpe_scores)
    return OptimizerComparison(
        space_name=space.name,
        seeds=seed_tuple,
        random_scores=tuple(rand_scores),
        tpe_scores=tuple(tpe_scores),
        random_median=statistics.median(rand_scores),
        tpe_median=statistics.median(tpe_scores),
        p_value=mwu.p_value,
        cliffs_delta=mwu.cliffs_delta,
        tpe_wins=tpe_wins,
        random_wins=random_wins,
        ties=ties,
        alpha=alpha,
    )
