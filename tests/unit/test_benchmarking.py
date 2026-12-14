"""Pruebas unitarias y calibración sintética de ``umbral.benchmarking`` (#44)."""

from __future__ import annotations

import math
import time

import pytest

from umbral.benchmarking import (
    BenchmarkConfig,
    BenchmarkRequest,
    benchmark_callable,
    benchmark_experiment,
    circuit_metrics,
    current_peak_rss_bytes,
    distribution_fidelity,
    summarize_samples,
)
from umbral.core.contracts import EngineOptions, EngineOutput
from umbral.core.validation import dumps_result, loads_result
from umbral.engines.ir import CircuitBuilder
from umbral.engines.reference import ReferenceEngine
from umbral.research.grover import GroverExperiment


def test_calibrated_synthetic_workload_recovers_known_duration() -> None:
    """Requisito #44: benchmark sintético con tiempo conocido recuperado dentro de tolerancia."""
    target_s = 0.025
    calls = 0

    def _calibrated_sleep() -> None:
        nonlocal calls
        calls += 1
        end = time.perf_counter_ns() + int(target_s * 1e9)
        while time.perf_counter_ns() < end:
            pass

    bench = benchmark_callable(_calibrated_sleep, warmup=2, repetitions=5, seed=44)
    assert calls == 7  # 2 warmups descartados + 5 repeticiones medidas
    assert bench.warmup == 2
    assert bench.repetitions == 5
    assert len(bench.samples) == 5
    # El bucle calibrado con perf_counter_ns debe recuperarse cerca de 25 ms (tolerancia para CI).
    assert target_s * 0.9 <= bench.wall_summary.median <= target_s * 2.5
    assert bench.wall_summary.ci_low <= bench.wall_summary.median <= bench.wall_summary.ci_high
    assert bench.cpu_summary.median > 0.0
    assert bench.peak_rss_summary.median > 0.0


def test_summarize_samples_median_iqr_and_deterministic_bootstrap() -> None:
    samples = [1.0, 2.0, 3.0, 4.0, 5.0, 6.0, 7.0, 8.0, 9.0]
    a = summarize_samples(samples, confidence=0.95, resamples=500, seed=44)
    b = summarize_samples(samples, confidence=0.95, resamples=500, seed=44)
    assert a == b
    assert a.median == 5.0
    assert a.q1 == 3.0
    assert a.q3 == 7.0
    assert a.iqr == 4.0
    assert a.minimum == 1.0
    assert a.maximum == 9.0
    assert a.ci_low <= a.median <= a.ci_high

    flat = a.to_flat_dict("wall_s")
    assert flat["wall_s_median"] == 5.0
    assert flat["wall_s_iqr"] == 4.0
    assert "wall_s_ci95_low" in flat
    assert "wall_s_ci95_high" in flat

    single = summarize_samples([4.2], seed=1)
    assert single.ci_low == single.median == single.ci_high == 4.2

    with pytest.raises(ValueError, match="vacío"):
        summarize_samples([])
    with pytest.raises(ValueError, match="no finitos"):
        summarize_samples([1.0, float("nan")])


def test_circuit_metrics_and_distribution_fidelity() -> None:
    circuit = CircuitBuilder(3).h(0).cx(0, 1).gate("ccx", 0, 1, 2).build()
    metrics = circuit_metrics(circuit)
    assert metrics.num_qubits == 3
    assert metrics.total_gates == 3
    assert metrics.one_qubit_gates == 1
    assert metrics.two_qubit_gates == 1
    assert metrics.multi_qubit_gates == 1
    assert metrics.depth == 3
    assert metrics.is_clifford is False

    p = EngineOutput(probabilities={"00": 0.5, "11": 0.5})
    q = EngineOutput(probabilities={"00": 0.5, "11": 0.5})
    orth = EngineOutput(probabilities={"01": 1.0})
    assert math.isclose(distribution_fidelity(p, q), 1.0, abs_tol=1e-12)
    assert math.isclose(distribution_fidelity(p, orth), 0.0, abs_tol=1e-12)
    assert current_peak_rss_bytes() > 0


def test_benchmark_experiment_isolated_and_in_process_validate_against_result_v1() -> None:
    exp = GroverExperiment()
    params = {"num_qubits": 3, "marked": [5], "iterations": 2}
    opts = EngineOptions("statevector", "complex128")

    # 1) Aislamiento por subproceso para RSS pico + captura de environment.v1 + fidelidad.
    isolated = benchmark_experiment(
        BenchmarkRequest(
            experiment=exp,
            params=params,
            engine=ReferenceEngine(),
            options=opts,
            config=BenchmarkConfig(
                warmup=1,
                repetitions=2,
                root_seed=44,
                bootstrap_resamples=200,
                isolate_subprocesses=True,
                compute_fidelity=True,
            ),
            selection_reason="test aislado",
        )
    )
    restored = loads_result(dumps_result(isolated))
    assert restored == isolated
    assert isolated.repetitions == 2
    assert isolated.verdict.passed
    assert isolated.environment["format"] == "environment.v1"
    assert isolated.summary["warmup"] == 1.0
    assert isolated.summary["repetitions"] == 2.0
    assert isolated.summary["wall_s_median"] > 0.0
    assert isolated.summary["peak_rss_bytes_median"] > 0.0
    assert math.isclose(isolated.summary["fidelity_median"], 1.0, abs_tol=1e-9)

    # 2) En proceso (mismo contrato y esquema).
    in_proc = benchmark_experiment(
        BenchmarkRequest(
            experiment=exp,
            params=params,
            engine=ReferenceEngine(),
            options=opts,
            config=BenchmarkConfig(
                warmup=1,
                repetitions=2,
                root_seed=44,
                bootstrap_resamples=200,
                isolate_subprocesses=False,
            ),
        )
    )
    assert loads_result(dumps_result(in_proc)) == in_proc
    assert in_proc.seeds == isolated.seeds


def test_benchmark_config_validation() -> None:
    with pytest.raises(ValueError, match="warmup"):
        BenchmarkConfig(warmup=-1)
    with pytest.raises(ValueError, match="repetitions"):
        BenchmarkConfig(repetitions=0)
    with pytest.raises(ValueError, match="confidence"):
        BenchmarkConfig(confidence=1.0)
