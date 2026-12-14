"""Motor de benchmarks de UMBRAL (#44, METHODOLOGY §3).

Reexporta las utilidades de estadística (:mod:`umbral.benchmarking.stats`) y ejecución de
benchmarks con aislamiento por subproceso (:mod:`umbral.benchmarking.runner`).
"""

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
    "DEFAULT_BOOTSTRAP_RESAMPLES",
    "DEFAULT_CONFIDENCE",
    "DEFAULT_REPETITIONS",
    "DEFAULT_WARMUP",
    "BenchmarkConfig",
    "BenchmarkRequest",
    "CallableBenchmark",
    "CircuitMetrics",
    "MetricSummary",
    "benchmark_callable",
    "benchmark_experiment",
    "circuit_metrics",
    "current_peak_rss_bytes",
    "distribution_fidelity",
    "percentile",
    "summarize_samples",
]
