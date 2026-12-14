"""Comparación estadística A/B intercalada y detección de regresiones (#46, METHODOLOGY §3).

Implementa el protocolo de comparación de rendimiento en el mismo job:

- Ejecución intercalada baseline/candidato (``ABAB...`` o ``ABBA...``) para cancelar deriva.
- Test no paramétrico de Mann-Whitney U (distribución exacta para muestras pequeñas sin empates;
  aproximación normal con corrección de empates y continuidad en caso contrario), solo stdlib.
- Tamaño de efecto relativo en mediana con intervalo de confianza bootstrap determinista y delta
  de Cliff.
- Veredicto ``improved`` / ``regressed`` / ``inconclusive`` aplicando significación, tamaño de
  efecto mínimo (provisional: 5 % hasta #17), compatibilidad de entorno (METHODOLOGY §3.6) y
  corrección del candidato (METHODOLOGY §3.5).
"""

from __future__ import annotations

import math
import random
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, replace
from typing import Final, Literal

from umbral.benchmarking.runner import (
    DEFAULT_REPETITIONS,
    DEFAULT_WARMUP,
    BenchmarkConfig,
    BenchmarkRequest,
    _aggregate_verdicts,
    _build_summary,
    _measure_once_callable,
    _reference_output,
    _run_in_process,
    _run_worker,
)
from umbral.benchmarking.stats import (
    DEFAULT_BOOTSTRAP_RESAMPLES,
    DEFAULT_CONFIDENCE,
    MetricSummary,
    circuit_metrics,
    distribution_fidelity,
    percentile,
    summarize_samples,
)
from umbral.core.config import validate_parameters
from umbral.core.contracts import (
    EngineInfo,
    EngineOutput,
    Environment,
    JSONValue,
    Metrics,
    Params,
    Result,
    SeedTree,
    Verdict,
)
from umbral.core.environment import capture_environment
from umbral.core.seeding import component_seed, derive_seed, new_run_id, seed_tree
from umbral.core.validation import result_to_dict
from umbral.engines.ir import Circuit

__all__ = [
    "DEFAULT_ALPHA",
    "DEFAULT_MIN_EFFECT",
    "Arm",
    "CompareConfig",
    "ComparisonReport",
    "ComparisonVerdict",
    "Direction",
    "InterleaveOrder",
    "InterleavedCallableComparison",
    "InterleavedExperimentComparison",
    "MannWhitneyResult",
    "compare_callables",
    "compare_experiments",
    "compare_results",
    "compare_samples",
    "mann_whitney_u",
]

DEFAULT_ALPHA: Final = 0.05
"""Nivel de significación por defecto (tasa de falsos positivos < 5 %, #46)."""
DEFAULT_MIN_EFFECT: Final = 0.05
"""Tamaño de efecto mínimo relativo en mediana (METHODOLOGY §3, provisional hasta #17)."""
_EXACT_MWU_MAX_PRODUCT: Final = 400

ComparisonVerdict = Literal["improved", "regressed", "inconclusive"]
Direction = Literal["lower_is_better", "higher_is_better"]
InterleaveOrder = Literal["alternating", "paired_balanced"]
Arm = Literal["baseline", "candidate"]
MWUMethod = Literal["exact", "asymptotic"]


@dataclass(frozen=True, slots=True)
class CompareConfig:
    """Parámetros del protocolo de comparación A/B intercalada (METHODOLOGY §3)."""

    warmup: int = DEFAULT_WARMUP
    repetitions: int = DEFAULT_REPETITIONS
    alpha: float = DEFAULT_ALPHA
    min_effect: float = DEFAULT_MIN_EFFECT
    confidence: float = DEFAULT_CONFIDENCE
    bootstrap_resamples: int = DEFAULT_BOOTSTRAP_RESAMPLES
    order: InterleaveOrder = "alternating"
    direction: Direction = "lower_is_better"
    root_seed: int = 0
    isolate_subprocesses: bool = True
    compute_fidelity: bool = False

    def __post_init__(self) -> None:
        if isinstance(self.warmup, bool) or self.warmup < 0:
            raise ValueError(f"warmup debe ser entero >= 0; recibido {self.warmup!r}")
        if isinstance(self.repetitions, bool) or self.repetitions < 1:
            raise ValueError(f"repetitions debe ser entero >= 1; recibido {self.repetitions!r}")
        if not 0.0 < self.alpha < 1.0:
            raise ValueError(f"alpha debe estar en (0, 1); recibido {self.alpha}")
        if not math.isfinite(self.min_effect) or self.min_effect < 0.0:
            raise ValueError(f"min_effect debe ser finito y >= 0; recibido {self.min_effect}")
        if not 0.0 < self.confidence < 1.0:
            raise ValueError(f"confidence debe estar en (0, 1); recibido {self.confidence}")
        if isinstance(self.bootstrap_resamples, bool) or self.bootstrap_resamples < 1:
            raise ValueError("bootstrap_resamples debe ser entero >= 1")
        if self.order not in ("alternating", "paired_balanced"):
            raise ValueError(f"order no soportado: {self.order!r}")
        if self.direction not in ("lower_is_better", "higher_is_better"):
            raise ValueError(f"direction no soportada: {self.direction!r}")
        if isinstance(self.root_seed, bool) or not 0 <= self.root_seed < (1 << 64):
            raise ValueError(f"root_seed fuera de [0, 2**64): {self.root_seed!r}")

    def to_benchmark_config(self) -> BenchmarkConfig:
        """Convierte los parámetros comunes a :class:`BenchmarkConfig`."""
        return BenchmarkConfig(
            warmup=self.warmup,
            repetitions=self.repetitions,
            root_seed=self.root_seed,
            confidence=self.confidence,
            bootstrap_resamples=self.bootstrap_resamples,
            isolate_subprocesses=self.isolate_subprocesses,
            compute_fidelity=self.compute_fidelity,
        )


@dataclass(frozen=True, slots=True)
class MannWhitneyResult:
    """Resultado del test bilateral de Mann-Whitney U."""

    u_baseline: float
    u_candidate: float
    u_statistic: float
    p_value: float
    cliffs_delta: float
    method: MWUMethod


@dataclass(frozen=True, slots=True)
class ComparisonReport:
    """Veredicto estadístico y tamaño de efecto de una comparación baseline vs candidato."""

    metric: str
    verdict: ComparisonVerdict
    reason: str
    p_value: float
    u_statistic: float
    test_method: MWUMethod
    cliffs_delta: float
    baseline_summary: MetricSummary
    candidate_summary: MetricSummary
    median_diff: float
    diff_ci_low: float
    diff_ci_high: float
    relative_change: float | None
    relative_ci_low: float | None
    relative_ci_high: float | None
    confidence: float
    alpha: float
    min_effect: float
    direction: Direction
    interleaved: bool
    environment_compatible: bool

    def to_dict(self) -> dict[str, JSONValue]:
        """Serializa el informe de comparación a tipos JSON puros (sin NaN/Inf)."""
        diff_ci: list[JSONValue] = [self.diff_ci_low, self.diff_ci_high]
        rel_ci: list[JSONValue] | None = (
            None
            if self.relative_ci_low is None or self.relative_ci_high is None
            else [self.relative_ci_low, self.relative_ci_high]
        )
        return {
            "metric": self.metric,
            "verdict": self.verdict,
            "reason": self.reason,
            "p_value": self.p_value,
            "u_statistic": self.u_statistic,
            "test_method": self.test_method,
            "cliffs_delta": self.cliffs_delta,
            "median_diff": self.median_diff,
            "diff_ci": diff_ci,
            "relative_change": self.relative_change,
            "relative_ci": rel_ci,
            "confidence": self.confidence,
            "alpha": self.alpha,
            "min_effect": self.min_effect,
            "direction": self.direction,
            "interleaved": self.interleaved,
            "environment_compatible": self.environment_compatible,
            "baseline_median": self.baseline_summary.median,
            "candidate_median": self.candidate_summary.median,
            "baseline_iqr": self.baseline_summary.iqr,
            "candidate_iqr": self.candidate_summary.iqr,
            "baseline_count": self.baseline_summary.count,
            "candidate_count": self.candidate_summary.count,
        }


@dataclass(frozen=True, slots=True)
class InterleavedCallableComparison:
    """Resultado de una comparación A/B intercalada de dos funciones."""

    metric: str
    order_executed: tuple[Arm, ...]
    baseline_samples: tuple[Mapping[str, float], ...]
    candidate_samples: tuple[Mapping[str, float], ...]
    report: ComparisonReport


@dataclass(frozen=True, slots=True)
class InterleavedExperimentComparison:
    """Resultado de una comparación A/B intercalada de dos experimentos en el mismo job."""

    metric: str
    order_executed: tuple[Arm, ...]
    baseline_result: Result
    candidate_result: Result
    report: ComparisonReport


def _validate_sample_series(samples: Sequence[float], label: str) -> list[float]:
    if not samples:
        raise ValueError(f"{label} no puede estar vacío")
    values = [float(x) for x in samples]
    if any(not math.isfinite(x) for x in values):
        raise ValueError(f"{label} contiene valores no finitos")
    return values


def _ranks_and_tie_sum(values: Sequence[float]) -> tuple[list[float], float]:
    n = len(values)
    indexed = sorted(enumerate(values), key=lambda item: item[1])
    ranks = [0.0] * n
    tie_sum = 0.0
    i = 0
    while i < n:
        j = i + 1
        val = indexed[i][1]
        while j < n and indexed[j][1] == val:
            j += 1
        count = j - i
        avg_rank = (i + 1 + j) / 2.0
        for pos in range(i, j):
            ranks[indexed[pos][0]] = avg_rank
        if count > 1:
            tie_sum += float(count * count * count - count)
        i = j
    return ranks, tie_sum


def _exact_mann_whitney_p(n1: int, n2: int, u_stat: int) -> float:
    """P-valor bilateral exacto por programación dinámica sobre el recuento de inversiones."""
    max_u = n1 * n2
    prev_row: list[list[int]] = [[1] + [0] * max_u for _ in range(n2 + 1)]
    for m in range(1, n1 + 1):
        curr_row: list[list[int]] = [[1] + [0] * max_u]
        for n in range(1, n2 + 1):
            above = prev_row[n]
            left = curr_row[n - 1]
            limit = m * n + 1
            cell = [left[u] + (above[u - n] if u >= n else 0) for u in range(limit)]
            if limit <= max_u:
                cell.extend([0] * (max_u + 1 - limit))
            curr_row.append(cell)
        prev_row = curr_row
    dist = prev_row[n2]
    total = math.comb(n1 + n2, n1)
    tail = sum(dist[: u_stat + 1])
    return min(1.0, 2.0 * tail / total)


def mann_whitney_u(
    baseline: Sequence[float],
    candidate: Sequence[float],
) -> MannWhitneyResult:
    """Test bilateral no paramétrico de Mann-Whitney U (exacto o asintótico con empates).

    ``cliffs_delta`` está en ``[-1, 1]``: negativo cuando el candidato tiende a ser menor que el
    baseline (mejora si menor es mejor) y positivo cuando tiende a ser mayor.
    """
    b_vals = _validate_sample_series(baseline, "baseline")
    c_vals = _validate_sample_series(candidate, "candidate")
    n1 = len(b_vals)
    n2 = len(c_vals)
    total_n = n1 + n2
    ranks, tie_sum = _ranks_and_tie_sum(b_vals + c_vals)
    rank_sum_base = math.fsum(ranks[:n1])
    u_base = rank_sum_base - (n1 * (n1 + 1)) / 2.0
    u_cand = float(n1 * n2) - u_base
    u_stat = min(u_base, u_cand)
    cliffs_delta = (u_cand - u_base) / float(n1 * n2)

    if tie_sum == 0.0 and n1 * n2 <= _EXACT_MWU_MAX_PRODUCT:
        p_val = _exact_mann_whitney_p(n1, n2, round(u_stat))
        return MannWhitneyResult(u_base, u_cand, u_stat, p_val, cliffs_delta, "exact")

    mean_u = (n1 * n2) / 2.0
    denom = float(total_n * (total_n - 1))
    tie_adj = tie_sum / denom if denom > 0.0 else 0.0
    variance = (n1 * n2 / 12.0) * ((total_n + 1.0) - tie_adj)
    if variance <= 0.0:
        return MannWhitneyResult(u_base, u_cand, u_stat, 1.0, cliffs_delta, "asymptotic")

    z_val = max(0.0, abs(u_base - mean_u) - 0.5) / math.sqrt(variance)
    p_val = min(1.0, math.erfc(z_val / math.sqrt(2.0)))
    return MannWhitneyResult(u_base, u_cand, u_stat, p_val, cliffs_delta, "asymptotic")


def _relative_change(base_med: float, cand_med: float) -> float | None:
    if base_med == 0.0:
        return 0.0 if cand_med == 0.0 else None
    return (cand_med - base_med) / abs(base_med)


def _bootstrap_effect_cis(
    baseline: Sequence[float],
    candidate: Sequence[float],
    config: CompareConfig,
) -> tuple[float, float, float | None, float | None]:
    n1 = len(baseline)
    n2 = len(candidate)
    if n1 == 1 and n2 == 1:
        diff = candidate[0] - baseline[0]
        rel = _relative_change(baseline[0], candidate[0])
        return diff, diff, rel, rel

    seed = derive_seed(config.root_seed, "compare", "effect_bootstrap")
    rng = random.Random(seed)  # noqa: S311 - remuestreo bootstrap reproducible
    diffs: list[float] = []
    rels: list[float] = []
    for _ in range(config.bootstrap_resamples):
        b_med = percentile(sorted(rng.choices(baseline, k=n1)), 0.5)
        c_med = percentile(sorted(rng.choices(candidate, k=n2)), 0.5)
        diffs.append(c_med - b_med)
        rel = _relative_change(b_med, c_med)
        if rel is not None:
            rels.append(rel)

    diffs.sort()
    tail = (1.0 - config.confidence) / 2.0
    diff_lo = percentile(diffs, tail)
    diff_hi = percentile(diffs, 1.0 - tail)
    if not rels:
        return diff_lo, diff_hi, None, None
    rels.sort()
    return diff_lo, diff_hi, percentile(rels, tail), percentile(rels, 1.0 - tail)


def _classify_verdict(
    p_value: float,
    relative_change: float | None,
    config: CompareConfig,
) -> tuple[ComparisonVerdict, str]:
    if relative_change is None:
        return "inconclusive", "mediana baseline igual a cero; efecto relativo indefinido"
    if p_value >= config.alpha:
        return (
            "inconclusive",
            f"sin significación estadística (p={p_value:.4g} >= alpha={config.alpha})",
        )
    if abs(relative_change) < config.min_effect:
        return (
            "inconclusive",
            f"efecto relativo insuficiente (|{relative_change:.2%}| < {config.min_effect:.2%})",
        )
    is_improvement = (
        relative_change < 0.0 if config.direction == "lower_is_better" else relative_change > 0.0
    )
    if is_improvement:
        return "improved", f"mejora significativa ({relative_change:+.2%}, p={p_value:.4g})"
    return "regressed", f"regresión significativa ({relative_change:+.2%}, p={p_value:.4g})"


def compare_samples(
    baseline: Sequence[float],
    candidate: Sequence[float],
    *,
    metric: str = "wall_s",
    config: CompareConfig | None = None,
    interleaved: bool = False,
) -> ComparisonReport:
    """Compara dos muestras numéricas con Mann-Whitney U, tamaño de efecto e IC bootstrap."""
    cfg = CompareConfig() if config is None else config
    b_vals = _validate_sample_series(baseline, "baseline")
    c_vals = _validate_sample_series(candidate, "candidate")

    mwu = mann_whitney_u(b_vals, c_vals)
    sum_seed = derive_seed(cfg.root_seed, "compare", "summaries")
    b_sum = summarize_samples(
        b_vals, confidence=cfg.confidence, resamples=cfg.bootstrap_resamples, seed=sum_seed
    )
    c_sum = summarize_samples(
        c_vals, confidence=cfg.confidence, resamples=cfg.bootstrap_resamples, seed=sum_seed + 1
    )
    median_diff = c_sum.median - b_sum.median
    rel_change = _relative_change(b_sum.median, c_sum.median)
    diff_lo, diff_hi, rel_lo, rel_hi = _bootstrap_effect_cis(b_vals, c_vals, cfg)
    verdict, reason = _classify_verdict(mwu.p_value, rel_change, cfg)

    return ComparisonReport(
        metric=metric,
        verdict=verdict,
        reason=reason,
        p_value=mwu.p_value,
        u_statistic=mwu.u_statistic,
        test_method=mwu.method,
        cliffs_delta=mwu.cliffs_delta,
        baseline_summary=b_sum,
        candidate_summary=c_sum,
        median_diff=median_diff,
        diff_ci_low=diff_lo,
        diff_ci_high=diff_hi,
        relative_change=rel_change,
        relative_ci_low=rel_lo,
        relative_ci_high=rel_hi,
        confidence=cfg.confidence,
        alpha=cfg.alpha,
        min_effect=cfg.min_effect,
        direction=cfg.direction,
        interleaved=interleaved,
        environment_compatible=True,
    )


def _pair_order(pair_index: int, order: InterleaveOrder) -> tuple[Arm, Arm]:
    if order == "paired_balanced" and pair_index % 2 == 1:
        return ("candidate", "baseline")
    return ("baseline", "candidate")


def compare_callables(
    baseline_fn: Callable[[], object],
    candidate_fn: Callable[[], object],
    *,
    metric: str = "wall_s",
    config: CompareConfig | None = None,
) -> InterleavedCallableComparison:
    """Ejecuta baseline y candidato intercalados en el mismo proceso y emite veredicto A/B."""
    cfg = CompareConfig() if config is None else config
    for idx in range(cfg.warmup):
        for arm in _pair_order(idx, cfg.order):
            (baseline_fn if arm == "baseline" else candidate_fn)()

    base_rows: list[Mapping[str, float]] = []
    cand_rows: list[Mapping[str, float]] = []
    executed: list[Arm] = []
    for idx in range(cfg.repetitions):
        for arm in _pair_order(idx, cfg.order):
            executed.append(arm)
            if arm == "baseline":
                base_rows.append(_measure_once_callable(baseline_fn))
            else:
                cand_rows.append(_measure_once_callable(candidate_fn))

    if metric not in base_rows[0] or metric not in cand_rows[0]:
        raise KeyError(f"métrica {metric!r} no disponible en las mediciones de callable")

    report = compare_samples(
        [row[metric] for row in base_rows],
        [row[metric] for row in cand_rows],
        metric=metric,
        config=cfg,
        interleaved=True,
    )
    return InterleavedCallableComparison(
        metric=metric,
        order_executed=tuple(executed),
        baseline_samples=tuple(base_rows),
        candidate_samples=tuple(cand_rows),
        report=report,
    )


@dataclass(frozen=True, slots=True)
class _PreparedArm:
    request: BenchmarkRequest
    params: Params
    circuit: Circuit
    circuit_metrics: dict[str, float]
    reference_out: EngineOutput | None
    seeds: SeedTree


def _prepare_arm(request: BenchmarkRequest, bench_cfg: BenchmarkConfig) -> _PreparedArm:
    validated = validate_parameters(request.experiment, request.params)
    program = request.experiment.build(validated)
    if not isinstance(program, Circuit):
        raise TypeError(
            f"el experimento {request.experiment.id!r} devolvió {type(program).__name__}; "
            "la comparación requiere un Circuit de la IR"
        )
    return _PreparedArm(
        request=request,
        params=validated,
        circuit=program,
        circuit_metrics=circuit_metrics(program).to_numeric_dict(),
        reference_out=_reference_output(program, bench_cfg),
        seeds=seed_tree(
            bench_cfg.root_seed,
            request.experiment.id,
            dict(validated),
            bench_cfg.repetitions,
        ),
    )


def _execute_arm_once(
    arm: _PreparedArm,
    bench_cfg: BenchmarkConfig,
    seed: int,
) -> tuple[dict[str, float], Verdict]:
    if bench_cfg.isolate_subprocesses:
        rep_metrics, output, verdict = _run_worker(
            arm.request.experiment.id,
            arm.params,
            arm.request.engine.name,
            arm.request.options,
            seed,
        )
    else:
        rep_metrics, output, verdict = _run_in_process(arm.request, arm.params, arm.circuit, seed)
    row: dict[str, float] = {**rep_metrics, **arm.circuit_metrics}
    if arm.reference_out is not None:
        row["fidelity"] = distribution_fidelity(output, arm.reference_out)
    return row, verdict


def _finalize_arm_result(
    arm: _PreparedArm,
    per_rep: Sequence[Metrics],
    verdicts: Sequence[Verdict],
    env: Environment,
    bench_cfg: BenchmarkConfig,
) -> Result:
    res = Result(
        run_id=new_run_id(),
        experiment_id=arm.request.experiment.id,
        result_kind="simulated",
        evidence_class="simulated",
        params=arm.params,
        seeds=arm.seeds,
        environment=env,
        engine=EngineInfo(
            name=arm.request.engine.name,
            version=arm.request.engine_version,
            method=arm.request.options.method,
            precision=arm.request.options.precision,
        ),
        selection_reason=arm.request.selection_reason,
        metrics=tuple(per_rep),
        summary=_build_summary(per_rep, arm.circuit_metrics, bench_cfg),
        verdict=_aggregate_verdicts(verdicts),
    )
    result_to_dict(res)
    return res


def _apply_correctness_gate(
    report: ComparisonReport, candidate_verdict: Verdict
) -> ComparisonReport:
    if candidate_verdict.status != "pass" and report.verdict == "improved":
        return replace(
            report,
            verdict="inconclusive",
            reason=(
                "candidato no superó la validación de corrección "
                f"({candidate_verdict.status}: {candidate_verdict.detail}); "
                "no se acepta mejora (METHODOLOGY §3.5)"
            ),
        )
    return report


def compare_experiments(
    baseline_request: BenchmarkRequest,
    candidate_request: BenchmarkRequest,
    *,
    metric: str = "wall_s",
    config: CompareConfig | None = None,
) -> InterleavedExperimentComparison:
    """Ejecuta baseline y candidato intercalados en el mismo job y valida ambos ``Result``."""
    cfg = CompareConfig() if config is None else config
    bench_cfg = cfg.to_benchmark_config()
    base_arm = _prepare_arm(baseline_request, bench_cfg)
    cand_arm = _prepare_arm(candidate_request, bench_cfg)
    shared_env = (
        baseline_request.environment
        if baseline_request.environment is not None
        else capture_environment()
    )

    for idx in range(cfg.warmup):
        for side in _pair_order(idx, cfg.order):
            warm_seed = derive_seed(cfg.root_seed, "compare_warmup", side, idx)
            _execute_arm_once(base_arm if side == "baseline" else cand_arm, bench_cfg, warm_seed)

    base_rows: list[Metrics] = []
    cand_rows: list[Metrics] = []
    base_verdicts: list[Verdict] = []
    cand_verdicts: list[Verdict] = []
    executed: list[Arm] = []

    for idx in range(cfg.repetitions):
        for side in _pair_order(idx, cfg.order):
            executed.append(side)
            if side == "baseline":
                seed = component_seed(base_arm.seeds.repetitions[idx], "engine")
                row, verd = _execute_arm_once(base_arm, bench_cfg, seed)
                base_rows.append(row)
                base_verdicts.append(verd)
            else:
                seed = component_seed(cand_arm.seeds.repetitions[idx], "engine")
                row, verd = _execute_arm_once(cand_arm, bench_cfg, seed)
                cand_rows.append(row)
                cand_verdicts.append(verd)

    base_result = _finalize_arm_result(base_arm, base_rows, base_verdicts, shared_env, bench_cfg)
    cand_result = _finalize_arm_result(cand_arm, cand_rows, cand_verdicts, shared_env, bench_cfg)
    report = compare_results(base_result, cand_result, metric=metric, config=cfg, same_job=True)
    return InterleavedExperimentComparison(
        metric=metric,
        order_executed=tuple(executed),
        baseline_result=base_result,
        candidate_result=cand_result,
        report=report,
    )


def _env_field(env: Environment, section: str, key: str) -> object:
    block = env.get(section)
    if isinstance(block, Mapping):
        return block.get(key)
    return None


def _environment_mismatches(baseline_env: Environment, candidate_env: Environment) -> list[str]:
    checks = (
        ("cpu", "model"),
        ("runner", "image_os"),
        ("runner", "image_version"),
    )
    diffs: list[str] = []
    for section, key in checks:
        left = _env_field(baseline_env, section, key)
        right = _env_field(candidate_env, section, key)
        if left != right:
            diffs.append(f"{section}.{key}: {left!r} != {right!r}")
    return diffs


def compare_results(
    baseline: Result,
    candidate: Result,
    *,
    metric: str = "wall_s",
    config: CompareConfig | None = None,
    same_job: bool = False,
) -> ComparisonReport:
    """Compara dos ``Result`` validados aplicando entorno (METHODOLOGY §3.6) y corrección (§3.5)."""
    cfg = CompareConfig() if config is None else config
    if any(metric not in row for row in baseline.metrics):
        raise KeyError(f"métrica {metric!r} ausente en baseline.metrics")
    if any(metric not in row for row in candidate.metrics):
        raise KeyError(f"métrica {metric!r} ausente en candidate.metrics")

    report = compare_samples(
        [row[metric] for row in baseline.metrics],
        [row[metric] for row in candidate.metrics],
        metric=metric,
        config=cfg,
        interleaved=same_job,
    )
    if not same_job:
        diffs = _environment_mismatches(baseline.environment, candidate.environment)
        if diffs:
            return replace(
                report,
                verdict="inconclusive",
                environment_compatible=False,
                reason=f"entorno incompatible fuera de A/B en mismo job ({'; '.join(diffs)})",
            )
    return _apply_correctness_gate(report, candidate.verdict)
