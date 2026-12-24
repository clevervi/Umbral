"""Comparación estadística A/B intercalada y detección de regresiones (#46, #17, METHODOLOGY §3).

Implementa protocolos separados para diseños **independientes** y **emparejados**:

- **Independiente** (``mann_whitney_u``, ``compare_samples``): Mann-Whitney U bilateral (exacto
  para muestras pequeñas sin empates; aproximación normal con corrección de empates y continuidad
  en caso contrario) y bootstrap independiente por brazo. Solo válido cuando las unidades
  comparadas son independientes (p. ej. medianas de jobs distintos).
- **Emparejado / intercalado** (``paired_sign_flip_test``, ``wilcoxon_signed_rank``,
  ``compare_paired_samples``): permutación pareada por cambio de signo como inferencia principal
  basada en la asignación aleatorizada ``AB``/``BA`` por bloque, Wilcoxon signed-rank como
  análisis complementario de sensibilidad, estimación Hodges-Lehmann y bootstrap emparejado
  remuestreando índices de par conjuntamente.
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
    aggregate_verdicts,
    build_summary,
    measure_once_callable,
    reference_output,
    run_in_process,
    run_worker,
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
    "PairOrderLabel",
    "PairedComparisonReport",
    "PairedSignFlipResult",
    "SignFlipStatistic",
    "TestMethod",
    "WilcoxonSignedRankResult",
    "compare_callables",
    "compare_experiments",
    "compare_paired_samples",
    "compare_results",
    "compare_samples",
    "hodges_lehmann",
    "mann_whitney_u",
    "min_attainable_paired_p",
    "pair_orders",
    "paired_sign_flip_test",
    "wilcoxon_signed_rank",
]

DEFAULT_ALPHA: Final = 0.05
"""Nivel de significación por defecto (tasa de falsos positivos < 5 %, #46)."""
DEFAULT_MIN_EFFECT: Final = 0.05
"""Tamaño de efecto mínimo relativo en mediana (METHODOLOGY §3, provisional hasta #17)."""
DEFAULT_SIGN_FLIP_MAX_EXACT: Final = 14
DEFAULT_SIGN_FLIP_PERMUTATIONS: Final = 10_000
_EXACT_MWU_MAX_PRODUCT: Final = 400
_EXACT_WILCOXON_MAX_N: Final = 50
_STAT_TIE_TOL: Final = 1e-12
_WINSOR_MEDIAN_FACTOR: Final = 1.5
"""Recorte de contrastes en múltiplos de la mediana de ``|d_i|`` (``winsorized_mean``, #17)."""

ComparisonVerdict = Literal["improved", "regressed", "inconclusive"]
Direction = Literal["lower_is_better", "higher_is_better"]
InterleaveOrder = Literal["alternating", "paired_balanced", "randomized_balanced"]
PairOrderLabel = Literal["AB", "BA"]
Arm = Literal["baseline", "candidate"]
MWUMethod = Literal["exact", "asymptotic"]
SignFlipStatistic = Literal["winsorized_mean", "hodges_lehmann", "median", "mean"]
TestMethod = Literal[
    "exact",
    "asymptotic",
    "paired_sign_flip_exact",
    "paired_sign_flip_mc",
    "wilcoxon_exact",
    "wilcoxon_asymptotic",
]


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
        if self.order not in ("alternating", "paired_balanced", "randomized_balanced"):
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
class PairedSignFlipResult:
    """Resultado de la prueba bilateral de permutación pareada por cambio de signo (#17)."""

    n_pairs: int
    n_nonzero: int
    zero_diffs: int
    tie_count: int
    observed_stat: float
    p_value: float
    method: Literal["paired_sign_flip_exact", "paired_sign_flip_mc"]
    permutations_used: int
    log_scale: bool
    statistic_name: SignFlipStatistic

    def to_dict(self) -> dict[str, JSONValue]:
        """Serializa el resultado a tipos JSON puros."""
        return {
            "n_pairs": self.n_pairs,
            "n_nonzero": self.n_nonzero,
            "zero_diffs": self.zero_diffs,
            "tie_count": self.tie_count,
            "observed_stat": self.observed_stat,
            "p_value": self.p_value,
            "method": self.method,
            "permutations_used": self.permutations_used,
            "log_scale": self.log_scale,
            "statistic_name": self.statistic_name,
        }


@dataclass(frozen=True, slots=True)
class WilcoxonSignedRankResult:
    """Resultado de la prueba bilateral Wilcoxon signed-rank complementaria (#17)."""

    n_pairs: int
    n_nonzero: int
    zero_diffs: int
    w_plus: float
    w_minus: float
    w_stat: float
    p_value: float
    rank_biserial: float
    method: Literal["wilcoxon_exact", "wilcoxon_asymptotic"]
    log_scale: bool

    def to_dict(self) -> dict[str, JSONValue]:
        """Serializa el resultado a tipos JSON puros."""
        return {
            "n_pairs": self.n_pairs,
            "n_nonzero": self.n_nonzero,
            "zero_diffs": self.zero_diffs,
            "w_plus": self.w_plus,
            "w_minus": self.w_minus,
            "w_stat": self.w_stat,
            "p_value": self.p_value,
            "rank_biserial": self.rank_biserial,
            "method": self.method,
            "log_scale": self.log_scale,
        }


@dataclass(frozen=True, slots=True)
class ComparisonReport:
    """Veredicto estadístico y tamaño de efecto de una comparación baseline vs candidato."""

    metric: str
    verdict: ComparisonVerdict
    reason: str
    p_value: float
    u_statistic: float
    test_method: TestMethod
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
class PairedComparisonReport:
    """Veredicto estadístico emparejado para bloques intercalados A/B (#17)."""

    metric: str
    verdict: ComparisonVerdict
    reason: str
    n_pairs: int
    pair_indices: tuple[int, ...]
    pair_orders: tuple[PairOrderLabel, ...] | None
    log_scale: bool
    sign_flip: PairedSignFlipResult
    wilcoxon: WilcoxonSignedRankResult
    baseline_summary: MetricSummary
    candidate_summary: MetricSummary
    abs_diffs: tuple[float, ...]
    log_ratios: tuple[float, ...] | None
    median_abs_diff: float
    hl_abs_diff: float
    hl_log_ratio: float | None
    hl_relative_change: float | None
    relative_change: float | None
    diff_ci_low: float
    diff_ci_high: float
    relative_ci_low: float | None
    relative_ci_high: float | None
    confidence: float
    alpha: float
    min_effect: float
    direction: Direction
    environment_compatible: bool

    def to_comparison_report(self) -> ComparisonReport:
        """Proyecta el informe emparejado al formato ``ComparisonReport`` común."""
        return ComparisonReport(
            metric=self.metric,
            verdict=self.verdict,
            reason=self.reason,
            p_value=self.sign_flip.p_value,
            u_statistic=self.wilcoxon.w_stat,
            test_method=self.sign_flip.method,
            cliffs_delta=self.wilcoxon.rank_biserial,
            baseline_summary=self.baseline_summary,
            candidate_summary=self.candidate_summary,
            median_diff=self.hl_abs_diff,
            diff_ci_low=self.diff_ci_low,
            diff_ci_high=self.diff_ci_high,
            relative_change=self.relative_change,
            relative_ci_low=self.relative_ci_low,
            relative_ci_high=self.relative_ci_high,
            confidence=self.confidence,
            alpha=self.alpha,
            min_effect=self.min_effect,
            direction=self.direction,
            interleaved=True,
            environment_compatible=self.environment_compatible,
        )

    def to_dict(self) -> dict[str, JSONValue]:
        """Serializa el informe emparejado a tipos JSON puros (sin NaN/Inf)."""
        orders_json: list[JSONValue] | None = (
            None if self.pair_orders is None else list(self.pair_orders)
        )
        log_ratios_json: list[JSONValue] | None = (
            None if self.log_ratios is None else list(self.log_ratios)
        )
        indices_json: list[JSONValue] = list(self.pair_indices)
        abs_diffs_json: list[JSONValue] = list(self.abs_diffs)
        rel_ci: list[JSONValue] | None = (
            None
            if self.relative_ci_low is None or self.relative_ci_high is None
            else [self.relative_ci_low, self.relative_ci_high]
        )
        return {
            "metric": self.metric,
            "verdict": self.verdict,
            "reason": self.reason,
            "n_pairs": self.n_pairs,
            "pair_indices": indices_json,
            "pair_orders": orders_json,
            "log_scale": self.log_scale,
            "sign_flip": self.sign_flip.to_dict(),
            "wilcoxon": self.wilcoxon.to_dict(),
            "abs_diffs": abs_diffs_json,
            "log_ratios": log_ratios_json,
            "median_abs_diff": self.median_abs_diff,
            "hl_abs_diff": self.hl_abs_diff,
            "hl_log_ratio": self.hl_log_ratio,
            "hl_relative_change": self.hl_relative_change,
            "relative_change": self.relative_change,
            "diff_ci": [self.diff_ci_low, self.diff_ci_high],
            "relative_ci": rel_ci,
            "confidence": self.confidence,
            "alpha": self.alpha,
            "min_effect": self.min_effect,
            "direction": self.direction,
            "interleaved": True,
            "environment_compatible": self.environment_compatible,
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


def _validate_paired_series(
    baseline: Sequence[float],
    candidate: Sequence[float],
    *,
    log_scale: bool,
) -> tuple[list[float], list[float]]:
    b_vals = _validate_sample_series(baseline, "baseline")
    c_vals = _validate_sample_series(candidate, "candidate")
    if len(b_vals) != len(c_vals):
        raise ValueError(
            f"pares incompletos: len(baseline)={len(b_vals)} != len(candidate)={len(c_vals)}"
        )
    if log_scale and (any(x <= 0.0 for x in b_vals) or any(x <= 0.0 for x in c_vals)):
        raise ValueError("log_scale=True requiere todos los valores estrictamente > 0")
    return b_vals, c_vals


def _paired_contrasts(
    b_vals: Sequence[float], c_vals: Sequence[float], *, log_scale: bool
) -> list[float]:
    if log_scale:
        return [math.log(c / b) for b, c in zip(b_vals, c_vals, strict=True)]
    return [c - b for b, c in zip(b_vals, c_vals, strict=True)]


def hodges_lehmann(values: Sequence[float]) -> float:
    """Estimador de Hodges-Lehmann: mediana de las medias de Walsh ``(x_i + x_j) / 2``."""
    n = len(values)
    averages = [(values[i] + values[j]) / 2.0 for i in range(n) for j in range(i, n)]
    averages.sort()
    return percentile(averages, 0.5)


def _pair_statistic(values: Sequence[float], statistic: SignFlipStatistic) -> float:
    if statistic == "hodges_lehmann":
        return hodges_lehmann(values)
    if statistic == "median":
        return percentile(sorted(values), 0.5)
    return math.fsum(values) / len(values)


def _winsorize_contrasts(diffs: Sequence[float]) -> list[float]:
    """Recorta cada contraste a ``±1.5 * mediana(|d_i|)`` sobre los contrastes no nulos.

    El umbral depende solo de ``|d_i|`` y el recorte es simétrico, así que conmuta con el cambio de
    signo: la prueba de permutación sobre los valores recortados sigue siendo exacta bajo ``H0``.
    """
    magnitudes = sorted(abs(d) for d in diffs if d != 0.0)
    if not magnitudes:
        return list(diffs)
    limit = _WINSOR_MEDIAN_FACTOR * percentile(magnitudes, 0.5)
    return [max(-limit, min(limit, d)) for d in diffs]


def _count_abs_ties(values: Sequence[float]) -> int:
    seen: dict[float, int] = {}
    for v in values:
        key = abs(v)
        seen[key] = seen.get(key, 0) + 1
    return sum(cnt - 1 for cnt in seen.values() if cnt > 1)


def _sign_flip_exact_extreme(  # noqa: PLR0913 - helper interno
    diffs: Sequence[float],
    nonzero_indices: Sequence[int],
    nonzero_vals: Sequence[float],
    *,
    statistic: SignFlipStatistic,
    threshold: float,
    sum_threshold: float,
) -> int:
    total = 1 << len(nonzero_vals)
    extreme = 0
    if statistic in ("mean", "winsorized_mean"):
        for mask in range(total):
            signed_sum = 0.0
            for bit, val in enumerate(nonzero_vals):
                signed_sum += -val if (mask >> bit) & 1 else val
            if abs(signed_sum) >= sum_threshold:
                extreme += 1
        return extreme
    work = list(diffs)
    for mask in range(total):
        for bit, pos in enumerate(nonzero_indices):
            work[pos] = -diffs[pos] if (mask >> bit) & 1 else diffs[pos]
        if abs(_pair_statistic(work, statistic)) >= threshold:
            extreme += 1
    return extreme


def _sign_flip_mc_extreme(  # noqa: PLR0913 - helper interno
    diffs: Sequence[float],
    nonzero_indices: Sequence[int],
    nonzero_vals: Sequence[float],
    *,
    statistic: SignFlipStatistic,
    threshold: float,
    sum_threshold: float,
    permutations: int,
    seed: int,
) -> int:
    rng = random.Random(derive_seed(seed, "paired_sign_flip"))  # noqa: S311 - reproducible
    extreme = 0
    if statistic in ("mean", "winsorized_mean"):
        for _ in range(permutations):
            signed_sum = 0.0
            for val in nonzero_vals:
                signed_sum += -val if rng.getrandbits(1) else val
            if abs(signed_sum) >= sum_threshold:
                extreme += 1
        return extreme
    work = list(diffs)
    for _ in range(permutations):
        for pos in nonzero_indices:
            work[pos] = -diffs[pos] if rng.getrandbits(1) else diffs[pos]
        if abs(_pair_statistic(work, statistic)) >= threshold:
            extreme += 1
    return extreme


def min_attainable_paired_p(n_nonzero: int) -> float:
    """P-valor bilateral mínimo de una prueba pareada con ``n_nonzero`` diferencias no nulas."""
    return 1.0 if n_nonzero <= 0 else min(1.0, 2.0 / (1 << n_nonzero))


def paired_sign_flip_test(  # noqa: PLR0913 - API pública con argumentos keyword-only
    baseline: Sequence[float],
    candidate: Sequence[float],
    *,
    log_scale: bool = True,
    statistic: SignFlipStatistic = "winsorized_mean",
    max_exact_n: int = DEFAULT_SIGN_FLIP_MAX_EXACT,
    permutations: int = DEFAULT_SIGN_FLIP_PERMUTATIONS,
    seed: int = 0,
) -> PairedSignFlipResult:
    """Prueba bilateral de permutación pareada por cambio de signo (#17).

    Inferencia principal basada en el diseño aleatorizado de pares ``AB``/``BA``.
    Bajo ``H0`` intercambiable dentro de cada par, invertir el signo de cada diferencia
    (o log-razón cuando ``log_scale=True``) deja invariante la distribución del estadístico.

    - Por defecto usa ``statistic="winsorized_mean"``: la media de los contrastes recortados a
      ``±1.5 * mediana(|d_i|)``, para que un pico aislado del runner no oculte un efecto claro.
      ``"mean"`` (test clásico de Fisher), ``"median"`` y ``"hodges_lehmann"`` siguen disponibles.
    - Enumera exactamente las ``2**m`` asignaciones de signo sobre las ``m`` diferencias no
      nulas cuando ``m <= max_exact_n``.
    - Usa Monte Carlo determinista con corrección de Phipson-Smyth
      ``(1 + extremos) / (1 + permutaciones)`` cuando ``m > max_exact_n``.
    """
    if statistic not in ("winsorized_mean", "hodges_lehmann", "median", "mean"):
        raise ValueError(f"statistic no soportada: {statistic!r}")
    if isinstance(max_exact_n, bool) or max_exact_n < 1:
        raise ValueError(f"max_exact_n debe ser entero >= 1; recibido {max_exact_n!r}")
    if isinstance(permutations, bool) or permutations < 1:
        raise ValueError(f"permutations debe ser entero >= 1; recibido {permutations!r}")

    b_vals, c_vals = _validate_paired_series(baseline, candidate, log_scale=log_scale)
    diffs = _paired_contrasts(b_vals, c_vals, log_scale=log_scale)
    if statistic == "winsorized_mean":
        diffs = _winsorize_contrasts(diffs)
    nonzero_indices = [i for i, d in enumerate(diffs) if d != 0.0]
    nonzero_vals = [diffs[i] for i in nonzero_indices]
    n_pairs = len(diffs)
    n_nonzero = len(nonzero_indices)
    zero_diffs = n_pairs - n_nonzero
    tie_count = _count_abs_ties(nonzero_vals)

    if n_nonzero == 0:
        return PairedSignFlipResult(
            n_pairs=n_pairs,
            n_nonzero=0,
            zero_diffs=zero_diffs,
            tie_count=0,
            observed_stat=0.0,
            p_value=1.0,
            method="paired_sign_flip_exact",
            permutations_used=1,
            log_scale=log_scale,
            statistic_name=statistic,
        )

    observed = _pair_statistic(diffs, statistic)
    threshold = abs(observed) - _STAT_TIE_TOL
    sum_threshold = abs(math.fsum(nonzero_vals)) - _STAT_TIE_TOL * n_pairs

    if n_nonzero <= max_exact_n:
        total = 1 << n_nonzero
        extreme = _sign_flip_exact_extreme(
            diffs,
            nonzero_indices,
            nonzero_vals,
            statistic=statistic,
            threshold=threshold,
            sum_threshold=sum_threshold,
        )
        return PairedSignFlipResult(
            n_pairs=n_pairs,
            n_nonzero=n_nonzero,
            zero_diffs=zero_diffs,
            tie_count=tie_count,
            observed_stat=observed,
            p_value=min(1.0, extreme / total),
            method="paired_sign_flip_exact",
            permutations_used=total,
            log_scale=log_scale,
            statistic_name=statistic,
        )

    extreme = _sign_flip_mc_extreme(
        diffs,
        nonzero_indices,
        nonzero_vals,
        statistic=statistic,
        threshold=threshold,
        sum_threshold=sum_threshold,
        permutations=permutations,
        seed=seed,
    )
    return PairedSignFlipResult(
        n_pairs=n_pairs,
        n_nonzero=n_nonzero,
        zero_diffs=zero_diffs,
        tie_count=tie_count,
        observed_stat=observed,
        p_value=min(1.0, (1.0 + extreme) / (1.0 + permutations)),
        method="paired_sign_flip_mc",
        permutations_used=permutations,
        log_scale=log_scale,
        statistic_name=statistic,
    )


def _exact_wilcoxon_p(n_nonzero: int, w_stat: int) -> float:
    """P-valor bilateral exacto por DP sobre la distribución nula de la suma de rangos."""
    max_w = n_nonzero * (n_nonzero + 1) // 2
    dp = [0] * (max_w + 1)
    dp[0] = 1
    for rank in range(1, n_nonzero + 1):
        for total in range(max_w, rank - 1, -1):
            dp[total] += dp[total - rank]
    tail = sum(dp[: w_stat + 1])
    return min(1.0, 2.0 * tail / (1 << n_nonzero))


def wilcoxon_signed_rank(
    baseline: Sequence[float],
    candidate: Sequence[float],
    *,
    log_scale: bool = True,
) -> WilcoxonSignedRankResult:
    """Prueba bilateral Wilcoxon signed-rank complementaria de sensibilidad (#17).

    Supuestos: requiere que las diferencias emparejadas (o log-razones con ``log_scale=True``)
    sean **simétricas alrededor de 0** bajo ``H0``; bajo asignación aleatorizada ``AB``/``BA`` y
    ``H0`` estricta se cumple, pero **no** es universalmente válida para distribuciones
    arbitrariamente asimétricas bajo alternativas de desplazamiento. Úsese junto a
    :func:`paired_sign_flip_test`, no como único criterio universal.
    """
    b_vals, c_vals = _validate_paired_series(baseline, candidate, log_scale=log_scale)
    diffs = _paired_contrasts(b_vals, c_vals, log_scale=log_scale)
    nonzero = [d for d in diffs if d != 0.0]
    n_pairs = len(diffs)
    n_nonzero = len(nonzero)
    zero_diffs = n_pairs - n_nonzero

    if n_nonzero == 0:
        return WilcoxonSignedRankResult(
            n_pairs=n_pairs,
            n_nonzero=0,
            zero_diffs=zero_diffs,
            w_plus=0.0,
            w_minus=0.0,
            w_stat=0.0,
            p_value=1.0,
            rank_biserial=0.0,
            method="wilcoxon_exact",
            log_scale=log_scale,
        )

    abs_vals = [abs(d) for d in nonzero]
    ranks, tie_sum = _ranks_and_tie_sum(abs_vals)
    w_plus = math.fsum(r for d, r in zip(nonzero, ranks, strict=True) if d > 0.0)
    total_rank = n_nonzero * (n_nonzero + 1) / 2.0
    w_minus = total_rank - w_plus
    w_stat = min(w_plus, w_minus)
    rank_biserial = (w_plus - w_minus) / total_rank

    if tie_sum == 0.0 and n_nonzero <= _EXACT_WILCOXON_MAX_N:
        p_val = _exact_wilcoxon_p(n_nonzero, round(w_stat))
        return WilcoxonSignedRankResult(
            n_pairs=n_pairs,
            n_nonzero=n_nonzero,
            zero_diffs=zero_diffs,
            w_plus=w_plus,
            w_minus=w_minus,
            w_stat=w_stat,
            p_value=p_val,
            rank_biserial=rank_biserial,
            method="wilcoxon_exact",
            log_scale=log_scale,
        )

    mean_w = total_rank / 2.0
    variance = (n_nonzero * (n_nonzero + 1) * (2 * n_nonzero + 1)) / 24.0 - tie_sum / 48.0
    if variance <= 0.0:
        return WilcoxonSignedRankResult(
            n_pairs=n_pairs,
            n_nonzero=n_nonzero,
            zero_diffs=zero_diffs,
            w_plus=w_plus,
            w_minus=w_minus,
            w_stat=w_stat,
            p_value=1.0,
            rank_biserial=rank_biserial,
            method="wilcoxon_asymptotic",
            log_scale=log_scale,
        )

    z_val = max(0.0, abs(w_plus - mean_w) - 0.5) / math.sqrt(variance)
    p_val = min(1.0, math.erfc(z_val / math.sqrt(2.0)))
    return WilcoxonSignedRankResult(
        n_pairs=n_pairs,
        n_nonzero=n_nonzero,
        zero_diffs=zero_diffs,
        w_plus=w_plus,
        w_minus=w_minus,
        w_stat=w_stat,
        p_value=p_val,
        rank_biserial=rank_biserial,
        method="wilcoxon_asymptotic",
        log_scale=log_scale,
    )


def _canonicalize_pairs(
    b_vals: list[float],
    c_vals: list[float],
    pair_indices: Sequence[int] | None,
    pair_orders_in: Sequence[PairOrderLabel] | None,
) -> tuple[list[float], list[float], tuple[int, ...], tuple[PairOrderLabel, ...] | None]:
    n = len(b_vals)
    if pair_orders_in is not None:
        if len(pair_orders_in) != n:
            raise ValueError(f"pair_orders tiene longitud {len(pair_orders_in)}, esperada {n}")
        if any(lbl not in ("AB", "BA") for lbl in pair_orders_in):
            raise ValueError("pair_orders solo admite 'AB' o 'BA'")

    if pair_indices is None:
        orders_out: tuple[PairOrderLabel, ...] | None = (
            None if pair_orders_in is None else tuple(pair_orders_in)
        )
        return b_vals, c_vals, tuple(range(n)), orders_out

    if len(pair_indices) != n:
        raise ValueError(f"pair_indices tiene longitud {len(pair_indices)}, esperada {n}")
    for idx in pair_indices:
        if isinstance(idx, bool) or idx < 0:
            raise ValueError(f"pair_index inválido: {idx!r}")
    if len(set(pair_indices)) != n:
        raise ValueError("pair_indices contiene índices duplicados")
    expected = list(range(n))
    if sorted(pair_indices) != expected:
        raise ValueError("pair_indices debe cubrir de forma contigua 0..n-1 sin huecos")

    order_map = sorted(range(n), key=lambda pos: pair_indices[pos])
    b_sorted = [b_vals[pos] for pos in order_map]
    c_sorted = [c_vals[pos] for pos in order_map]
    idx_sorted = tuple(pair_indices[pos] for pos in order_map)
    orders_sorted: tuple[PairOrderLabel, ...] | None = (
        None if pair_orders_in is None else tuple(pair_orders_in[pos] for pos in order_map)
    )
    return b_sorted, c_sorted, idx_sorted, orders_sorted


def _paired_bootstrap_cis(
    b_vals: Sequence[float],
    c_vals: Sequence[float],
    abs_diffs: Sequence[float],
    log_ratios: Sequence[float] | None,
    config: CompareConfig,
) -> tuple[float, float, float | None, float | None]:
    n = len(abs_diffs)
    if n == 1:
        rel = (
            math.expm1(log_ratios[0])
            if log_ratios is not None
            else _relative_change(b_vals[0], c_vals[0])
        )
        return abs_diffs[0], abs_diffs[0], rel, rel

    seed = derive_seed(config.root_seed, "paired_compare", "bootstrap")
    rng = random.Random(seed)  # noqa: S311 - bootstrap emparejado reproducible
    boot_diffs: list[float] = []
    boot_rels: list[float] = []
    for _ in range(config.bootstrap_resamples):
        picked = rng.choices(range(n), k=n)
        d_med = percentile(sorted(abs_diffs[i] for i in picked), 0.5)
        boot_diffs.append(d_med)
        if log_ratios is not None:
            r_med = percentile(sorted(log_ratios[i] for i in picked), 0.5)
            boot_rels.append(math.expm1(r_med))
        else:
            b_med = percentile(sorted(b_vals[i] for i in picked), 0.5)
            c_med = percentile(sorted(c_vals[i] for i in picked), 0.5)
            rel = _relative_change(b_med, c_med)
            if rel is not None:
                boot_rels.append(rel)

    boot_diffs.sort()
    tail = (1.0 - config.confidence) / 2.0
    diff_lo = percentile(boot_diffs, tail)
    diff_hi = percentile(boot_diffs, 1.0 - tail)
    if not boot_rels:
        return diff_lo, diff_hi, None, None
    boot_rels.sort()
    return diff_lo, diff_hi, percentile(boot_rels, tail), percentile(boot_rels, 1.0 - tail)


def compare_paired_samples(  # noqa: PLR0913 - API pública con argumentos keyword-only
    baseline: Sequence[float],
    candidate: Sequence[float],
    *,
    pair_indices: Sequence[int] | None = None,
    pair_orders: Sequence[PairOrderLabel] | None = None,
    metric: str = "wall_s",
    config: CompareConfig | None = None,
    log_scale: bool = True,
    sign_flip_permutations: int = DEFAULT_SIGN_FLIP_PERMUTATIONS,
) -> PairedComparisonReport:
    """Compara muestras emparejadas conservando la identidad y el orden de cada par (#17).

    Usa :func:`paired_sign_flip_test` como prueba principal, :func:`wilcoxon_signed_rank` como
    sensibilidad complementaria, estimación Hodges-Lehmann y bootstrap emparejado (remuestreando
    índices de par conjuntamente).
    """
    cfg = CompareConfig() if config is None else config
    raw_b, raw_c = _validate_paired_series(baseline, candidate, log_scale=log_scale)
    b_vals, c_vals, idx_sorted, orders_sorted = _canonicalize_pairs(
        raw_b, raw_c, pair_indices, pair_orders
    )
    abs_diffs = [c - b for b, c in zip(b_vals, c_vals, strict=True)]
    log_ratios: list[float] | None = (
        [math.log(c / b) for b, c in zip(b_vals, c_vals, strict=True)] if log_scale else None
    )

    sf = paired_sign_flip_test(
        b_vals,
        c_vals,
        log_scale=log_scale,
        permutations=sign_flip_permutations,
        seed=cfg.root_seed,
    )
    wx = wilcoxon_signed_rank(b_vals, c_vals, log_scale=log_scale)
    sum_seed = derive_seed(cfg.root_seed, "paired_compare", "summaries")
    b_sum = summarize_samples(
        b_vals, confidence=cfg.confidence, resamples=cfg.bootstrap_resamples, seed=sum_seed
    )
    c_sum = summarize_samples(
        c_vals, confidence=cfg.confidence, resamples=cfg.bootstrap_resamples, seed=sum_seed + 1
    )

    med_abs_diff = percentile(sorted(abs_diffs), 0.5)
    hl_abs_diff = hodges_lehmann(abs_diffs)
    hl_log_ratio = hodges_lehmann(log_ratios) if log_ratios is not None else None
    hl_rel = math.expm1(hl_log_ratio) if hl_log_ratio is not None else None
    rel_change = hl_rel if hl_rel is not None else _relative_change(b_sum.median, c_sum.median)
    diff_lo, diff_hi, rel_lo, rel_hi = _paired_bootstrap_cis(
        b_vals, c_vals, abs_diffs, log_ratios, cfg
    )
    verdict, reason = _classify_verdict(sf.p_value, rel_change, cfg)
    min_p = min_attainable_paired_p(len(b_vals))
    if verdict == "inconclusive" and min_p >= cfg.alpha:
        reason = (
            f"pares insuficientes: con {len(b_vals)} pares el p-valor mínimo alcanzable es "
            f"{min_p:.4g} >= alpha={cfg.alpha}; aumenta repetitions"
        )

    return PairedComparisonReport(
        metric=metric,
        verdict=verdict,
        reason=reason,
        n_pairs=len(b_vals),
        pair_indices=idx_sorted,
        pair_orders=orders_sorted,
        log_scale=log_scale,
        sign_flip=sf,
        wilcoxon=wx,
        baseline_summary=b_sum,
        candidate_summary=c_sum,
        abs_diffs=tuple(abs_diffs),
        log_ratios=None if log_ratios is None else tuple(log_ratios),
        median_abs_diff=med_abs_diff,
        hl_abs_diff=hl_abs_diff,
        hl_log_ratio=hl_log_ratio,
        hl_relative_change=hl_rel,
        relative_change=rel_change,
        diff_ci_low=diff_lo,
        diff_ci_high=diff_hi,
        relative_ci_low=rel_lo,
        relative_ci_high=rel_hi,
        confidence=cfg.confidence,
        alpha=cfg.alpha,
        min_effect=cfg.min_effect,
        direction=cfg.direction,
        environment_compatible=True,
    )


def pair_orders(count: int, order: InterleaveOrder, seed: int = 0) -> tuple[tuple[Arm, Arm], ...]:
    """Genera la secuencia de pares ``(primero, segundo)`` según ``order``.

    - ``alternating``: siempre ``AB``.
    - ``paired_balanced``: alterna determinísticamente ``AB, BA, AB, BA, ...``.
    - ``randomized_balanced``: equilibra ``AB`` y ``BA`` y los permuta de forma reproducible
      con ``derive_seed(seed, "ab_order")``.
    """
    if isinstance(count, bool) or count < 0:
        raise ValueError(f"count debe ser entero >= 0; recibido {count!r}")
    pair_ab: tuple[Arm, Arm] = ("baseline", "candidate")
    pair_ba: tuple[Arm, Arm] = ("candidate", "baseline")
    if order == "alternating":
        return (pair_ab,) * count
    if order == "paired_balanced":
        return tuple(pair_ab if i % 2 == 0 else pair_ba for i in range(count))
    if order == "randomized_balanced":
        order_seed = derive_seed(seed, "ab_order")
        rng = random.Random(order_seed)  # noqa: S311 - aleatorización reproducible
        half = count // 2
        items: list[tuple[Arm, Arm]] = []
        items.extend(pair_ab for _ in range(half))
        items.extend(pair_ba for _ in range(half))
        if count % 2 == 1:
            items.append(pair_ab if rng.getrandbits(1) else pair_ba)
        rng.shuffle(items)
        return tuple(items)
    raise ValueError(f"order no soportado: {order!r}")


def compare_callables(
    baseline_fn: Callable[[], object],
    candidate_fn: Callable[[], object],
    *,
    metric: str = "wall_s",
    config: CompareConfig | None = None,
) -> InterleavedCallableComparison:
    """Ejecuta baseline y candidato intercalados en el mismo proceso y emite veredicto A/B."""
    cfg = CompareConfig() if config is None else config
    warm_schedule = pair_orders(cfg.warmup, cfg.order, derive_seed(cfg.root_seed, "warmup_order"))
    for pair in warm_schedule:
        for arm in pair:
            (baseline_fn if arm == "baseline" else candidate_fn)()

    base_rows: list[Mapping[str, float]] = []
    cand_rows: list[Mapping[str, float]] = []
    executed: list[Arm] = []
    order_labels: list[PairOrderLabel] = []
    measured_schedule = pair_orders(cfg.repetitions, cfg.order, cfg.root_seed)
    for pair in measured_schedule:
        order_labels.append("AB" if pair == ("baseline", "candidate") else "BA")
        for arm in pair:
            executed.append(arm)
            if arm == "baseline":
                base_rows.append(measure_once_callable(baseline_fn))
            else:
                cand_rows.append(measure_once_callable(candidate_fn))

    if metric not in base_rows[0] or metric not in cand_rows[0]:
        raise KeyError(f"métrica {metric!r} no disponible en las mediciones de callable")

    b_series = [row[metric] for row in base_rows]
    c_series = [row[metric] for row in cand_rows]
    all_positive = all(x > 0.0 for x in b_series) and all(x > 0.0 for x in c_series)
    report = compare_paired_samples(
        b_series,
        c_series,
        pair_indices=list(range(len(b_series))),
        pair_orders=order_labels,
        metric=metric,
        config=cfg,
        log_scale=all_positive,
    ).to_comparison_report()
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
        reference_out=reference_output(program, bench_cfg),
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
        rep_metrics, output, verdict = run_worker(
            arm.request.experiment.id,
            arm.params,
            arm.request.engine.name,
            arm.request.options,
            seed,
        )
    else:
        rep_metrics, output, verdict = run_in_process(arm.request, arm.params, arm.circuit, seed)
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
        summary=build_summary(per_rep, arm.circuit_metrics, bench_cfg),
        verdict=aggregate_verdicts(verdicts),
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

    warm_schedule = pair_orders(cfg.warmup, cfg.order, derive_seed(cfg.root_seed, "warmup_order"))
    for idx, pair in enumerate(warm_schedule):
        for side in pair:
            warm_seed = derive_seed(cfg.root_seed, "compare_warmup", side, idx)
            _execute_arm_once(base_arm if side == "baseline" else cand_arm, bench_cfg, warm_seed)

    base_rows: list[Metrics] = []
    cand_rows: list[Metrics] = []
    base_verdicts: list[Verdict] = []
    cand_verdicts: list[Verdict] = []
    executed: list[Arm] = []
    order_labels: list[PairOrderLabel] = []
    measured_schedule = pair_orders(cfg.repetitions, cfg.order, cfg.root_seed)

    for idx, pair in enumerate(measured_schedule):
        order_labels.append("AB" if pair == ("baseline", "candidate") else "BA")
        for side in pair:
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
    report = compare_results(
        base_result,
        cand_result,
        metric=metric,
        config=cfg,
        same_job=True,
        pair_orders=order_labels,
    )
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
    diffs: list[str] = []
    left_cpu = _env_field(baseline_env, "cpu", "model")
    right_cpu = _env_field(candidate_env, "cpu", "model")
    if left_cpu != right_cpu:
        diffs.append(f"cpu.model: {left_cpu!r} != {right_cpu!r}")

    # environment.v1 almacena ImageOS/ImageVersion bajo ci.*; mantenemos fallback a runner.*
    # para registros sintéticos o históricos anteriores (#17).
    field_specs = (
        ("ci", "ImageOS", "runner", "image_os"),
        ("ci", "ImageVersion", "runner", "image_version"),
    )
    for sec, key, leg_sec, leg_key in field_specs:
        left = _env_field(baseline_env, sec, key)
        right = _env_field(candidate_env, sec, key)
        label = f"{sec}.{key}"
        if left is None and right is None:
            left = _env_field(baseline_env, leg_sec, leg_key)
            right = _env_field(candidate_env, leg_sec, leg_key)
            label = f"{leg_sec}.{leg_key}"
        if left != right:
            diffs.append(f"{label}: {left!r} != {right!r}")
    return diffs


def compare_results(  # noqa: PLR0913 - API pública compatible hacia atrás
    baseline: Result,
    candidate: Result,
    *,
    metric: str = "wall_s",
    config: CompareConfig | None = None,
    same_job: bool = False,
    pair_orders: Sequence[PairOrderLabel] | None = None,
) -> ComparisonReport:
    """Compara dos ``Result`` validados aplicando entorno (METHODOLOGY §3.6) y corrección (§3.5).

    Cuando ``same_job=True``, exige entornos compatibles y el mismo número de pares (> 0) y utiliza
    inferencia **emparejada** (:func:`compare_paired_samples`); si faltan pares, los tamaños
    difieren o el entorno no coincide, lanza ``ValueError`` sin caer silenciosamente a
    :func:`compare_samples`. Cuando ``same_job=False``, conserva Mann-Whitney U para muestras
    independientes y devuelve ``inconclusive`` ante incompatibilidades de entorno.
    """
    cfg = CompareConfig() if config is None else config
    if any(metric not in row for row in baseline.metrics):
        raise KeyError(f"métrica {metric!r} ausente en baseline.metrics")
    if any(metric not in row for row in candidate.metrics):
        raise KeyError(f"métrica {metric!r} ausente en candidate.metrics")

    b_vals = [row[metric] for row in baseline.metrics]
    c_vals = [row[metric] for row in candidate.metrics]
    if same_job:
        diffs = _environment_mismatches(baseline.environment, candidate.environment)
        if diffs:
            raise ValueError(f"same_job=True requiere entornos compatibles ({'; '.join(diffs)})")
        if not b_vals or len(b_vals) != len(c_vals):
            raise ValueError(
                "same_job=True requiere igual número de pares no vacío "
                f"(baseline={len(b_vals)}, candidate={len(c_vals)})"
            )
        all_positive = all(x > 0.0 for x in b_vals) and all(x > 0.0 for x in c_vals)
        report = compare_paired_samples(
            b_vals,
            c_vals,
            pair_indices=list(range(len(b_vals))),
            pair_orders=pair_orders,
            metric=metric,
            config=cfg,
            log_scale=all_positive,
        ).to_comparison_report()
        return _apply_correctness_gate(report, candidate.verdict)

    report = compare_samples(
        b_vals,
        c_vals,
        metric=metric,
        config=cfg,
        interleaved=False,
    )
    diffs = _environment_mismatches(baseline.environment, candidate.environment)
    if diffs:
        return replace(
            report,
            verdict="inconclusive",
            environment_compatible=False,
            reason=f"entorno incompatible fuera de A/B en mismo job ({'; '.join(diffs)})",
        )
    return _apply_correctness_gate(report, candidate.verdict)
