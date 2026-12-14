"""Pruebas del experimento de redes tensoriales (#43, M4)."""

from __future__ import annotations

import math
import time
from pathlib import Path

import numpy as np
import pytest

from umbral.core.config import load_experiments_dir
from umbral.core.contracts import EngineOptions
from umbral.core.registry import default_registry
from umbral.engines.reference import ReferenceEngine, statevector
from umbral.research.tensor_networks import (
    EXPERIMENT_ID,
    BondTradeoffPoint,
    TensorNetworksExperiment,
    correlate_cost_vs_time,
    estimate_circuit_contraction_cost,
    layered_random_circuit,
    qft_benchmark_circuit,
    summarize_bond_tradeoff,
)

REPO_ROOT = Path(__file__).resolve().parents[2]


def test_registered_and_catalog_valid() -> None:
    reg = default_registry(include_entry_points=False)
    assert EXPERIMENT_ID in reg.ids()
    exp = reg.get(EXPERIMENT_ID)
    assert isinstance(exp, TensorNetworksExperiment)

    catalog = load_experiments_dir(REPO_ROOT / "experiments")
    assert EXPERIMENT_ID in catalog
    assert len(catalog[EXPERIMENT_ID].cases) >= 4


def test_layered_random_and_qft_circuits_match_statevector_up_to_n_le_20() -> None:
    """Contrasta amplitudes/probabilidades frente a statevector (n <= 20, #43)."""
    exp = TensorNetworksExperiment()
    engine = ReferenceEngine()

    # Determinismo de layered_random_circuit y contraste con vector de estado exacto.
    c1 = layered_random_circuit(8, 4, seed=13, entangler="cz")
    c2 = layered_random_circuit(8, 4, seed=13, entangler="cz")
    assert c1 == c2

    psi = statevector(c1)
    assert math.isclose(float(np.sum(np.abs(psi) ** 2)), 1.0, abs_tol=1e-12)
    out = engine.run(c1, EngineOptions("statevector", "complex128"), seed=0)
    assert out.probabilities is not None
    for idx in (0, 17, 128, 255):
        bits = format(idx, "08b")
        expected_p = float(abs(psi[idx]) ** 2)
        assert math.isclose(out.probabilities.get(bits, 0.0), expected_p, abs_tol=1e-12)
    verdict = exp.validate({"family": "layered_random", "num_qubits": 8, "depth": 4}, out)
    assert verdict.status == "pass"

    # QFT sobre estado base |x>: amplitudes uniformes exactas |a_k| = 1 / 2^(n/2).
    qft_c = qft_benchmark_circuit(10, input_state=371)
    qft_psi = statevector(qft_c)
    expected_amp = 1.0 / math.sqrt(1 << 10)
    assert np.allclose(np.abs(qft_psi), expected_amp, atol=1e-12)
    qft_out = engine.run(qft_c, EngineOptions("statevector", "complex128"), seed=0)
    qft_verdict = exp.validate({"family": "qft", "num_qubits": 10, "input_state": 371}, qft_out)
    assert qft_verdict.status == "pass"

    # Estimador estructural cubre hasta el límite n = 20 sin materializar 2^20.
    c20 = layered_random_circuit(20, 6, seed=0)
    est20 = estimate_circuit_contraction_cost(c20)
    assert est20.num_qubits == 20
    assert est20.estimated_treewidth_bound >= 3
    assert est20.estimated_flops > 0.0
    assert est20.to_dict()["num_qubits"] == 20


def test_estimated_cost_correlates_positively_with_measured_time_with_ci() -> None:
    """Verifica correlación positiva con IC 95 % entre coste estimado y tiempo real (#43)."""
    engine = ReferenceEngine()
    costs: list[float] = []
    times_s: list[float] = []

    configs = [
        (4, 2),
        (5, 3),
        (6, 4),
        (7, 4),
        (8, 5),
        (9, 5),
        (10, 6),
        (11, 6),
        (12, 6),
        (13, 6),
    ]
    for n, depth in configs:
        circuit = layered_random_circuit(n, depth, seed=n)
        est = estimate_circuit_contraction_cost(circuit)
        # Repetimos 3 veces y tomamos mediana para amortiguar jitter del runner.
        samples: list[float] = []
        for _ in range(3):
            t0 = time.perf_counter()
            engine.run(circuit, EngineOptions("statevector", "complex128"), seed=0)
            samples.append(max(1e-6, time.perf_counter() - t0))
        samples.sort()
        costs.append(est.estimated_flops)
        times_s.append(samples[1])

    report = correlate_cost_vs_time(costs, times_s, confidence=0.95, n_bootstrap=500, seed=42)
    assert report.sample_count == len(configs)
    assert report.pearson_r > 0.70
    assert report.spearman_rho > 0.70
    assert report.pearson_ci[0] <= report.pearson_r <= report.pearson_ci[1]
    assert report.spearman_ci[0] <= report.spearman_rho <= report.spearman_ci[1]
    assert report.pearson_ci[0] > 0.0
    assert report.to_dict()["sample_count"] == len(configs)


def test_bond_tradeoff_summary_and_validation_errors() -> None:
    points = [
        BondTradeoffPoint(
            max_bond=16, estimated_fidelity=0.996, truncation_error=0.004, wall_s=0.4
        ),
        BondTradeoffPoint(max_bond=2, estimated_fidelity=0.72, truncation_error=0.28, wall_s=0.05),
        BondTradeoffPoint(max_bond=8, estimated_fidelity=0.96, truncation_error=0.04, wall_s=0.18),
    ]
    summary = summarize_bond_tradeoff(points)
    assert [p.max_bond for p in summary.points] == [2, 8, 16]
    assert summary.monotone_fidelity
    assert summary.min_bond_for_95 == 8
    assert summary.min_bond_for_99 == 16
    assert math.isclose(summary.best_fidelity, 0.996)
    assert summary.to_dict()["min_bond_for_99"] == 16

    with pytest.raises(ValueError, match="misma longitud"):
        correlate_cost_vs_time([1.0, 2.0, 3.0], [1.0, 2.0])
    with pytest.raises(ValueError, match="al menos 3"):
        correlate_cost_vs_time([1.0, 2.0], [1.0, 2.0])
    with pytest.raises(ValueError, match="positivos"):
        correlate_cost_vs_time([1.0, 0.0, 3.0], [1.0, 2.0, 3.0])
    with pytest.raises(ValueError, match="num_qubits"):
        layered_random_circuit(21, 2)
