"""Motor de benchmarks de UMBRAL (#44, #46, METHODOLOGY §3).

Reexporta las utilidades de estadística (:mod:`umbral.benchmarking.stats`), ejecución con
aislamiento por subproceso (:mod:`umbral.benchmarking.runner`) y comparación A/B intercalada
(:mod:`umbral.benchmarking.compare`).
"""

from umbral.benchmarking.compare import (
    DEFAULT_ALPHA,
    DEFAULT_MIN_EFFECT,
    Arm,
    CompareConfig,
    ComparisonReport,
    ComparisonVerdict,
    Direction,
    InterleavedCallableComparison,
    InterleavedExperimentComparison,
    InterleaveOrder,
    MannWhitneyResult,
    compare_callables,
    compare_experiments,
    compare_results,
    compare_samples,
    mann_whitney_u,
)
from umbral.benchmarking.runner import (
    DEFAULT_REPETITIONS,
    DEFAULT_WARMUP,
    BenchmarkConfig,
    BenchmarkRequest,
    CallableBenchmark,
    benchmark_callable,
    benchmark_experiment,
    current_peak_rss_bytes,
)
from umbral.benchmarking.stats import (
    DEFAULT_BOOTSTRAP_RESAMPLES,
    DEFAULT_CONFIDENCE,
    CircuitMetrics,
    MetricSummary,
    circuit_metrics,
    distribution_fidelity,
    percentile,
    summarize_samples,
)

__all__ = [
    "DEFAULT_ALPHA",
    "DEFAULT_BOOTSTRAP_RESAMPLES",
    "DEFAULT_CONFIDENCE",
    "DEFAULT_MIN_EFFECT",
    "DEFAULT_REPETITIONS",
    "DEFAULT_WARMUP",
    "Arm",
    "BenchmarkConfig",
    "BenchmarkRequest",
    "CallableBenchmark",
    "CircuitMetrics",
    "CompareConfig",
    "ComparisonReport",
    "ComparisonVerdict",
    "Direction",
    "InterleaveOrder",
    "InterleavedCallableComparison",
    "InterleavedExperimentComparison",
    "MannWhitneyResult",
    "MetricSummary",
    "benchmark_callable",
    "benchmark_experiment",
    "circuit_metrics",
    "compare_callables",
    "compare_experiments",
    "compare_results",
    "compare_samples",
    "current_peak_rss_bytes",
    "distribution_fidelity",
    "mann_whitney_u",
    "percentile",
    "summarize_samples",
]
