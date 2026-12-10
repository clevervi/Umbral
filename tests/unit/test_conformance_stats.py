"""Tests de la estadística y los circuitos de la suite de conformidad (#31)."""

from __future__ import annotations

import math

import numpy as np
import pytest

from umbral.engines import conformance
from umbral.engines.conformance import (
    ALPHA,
    chi_square_pvalue,
    chi_square_statistic,
    grover_success_probability,
)
from umbral.engines.ir import CircuitBuilder
from umbral.engines.unitary import unitary

# Valores de referencia de scipy.stats.chi2.sf(x, dof).
_SF = [
    (1, 0.5, 0.47950012218695337),
    (1, 15.1, 0.00010196328868634188),
    (7, 3.2, 0.8659047417360984),
    (7, 30.0, 9.495972508134177e-05),
    (255, 300.0, 0.02772752205390483),
    (255, 200.0, 0.9954254445419519),
]


@pytest.mark.parametrize(("dof", "x", "expected"), _SF)
def test_upper_gamma_matches_scipy(dof: int, x: float, expected: float) -> None:
    got = conformance._upper_regularized_gamma(dof / 2, x / 2)  # pyright: ignore[reportPrivateUsage]
    assert math.isclose(got, expected, rel_tol=1e-9)


def test_chi_square_statistic() -> None:
    assert chi_square_statistic({"0": 50, "1": 50}, {"0": 0.5, "1": 0.5}) == 0.0
    assert chi_square_statistic({"0": 60, "1": 40}, {"0": 0.5, "1": 0.5}) == pytest.approx(4.0)
    assert math.isinf(chi_square_statistic({"0": 99, "1": 1}, {"0": 1.0}))
    with pytest.raises(ValueError, match="cuentas"):
        chi_square_statistic({}, {"0": 1.0})


def test_pvalue_detects_bias_and_accepts_fair_samples() -> None:
    fair = {"0": 0.5, "1": 0.5}
    assert chi_square_pvalue({"0": 5000, "1": 5000}, fair) == pytest.approx(1.0)
    assert chi_square_pvalue({"0": 5300, "1": 4700}, fair) < ALPHA
    assert chi_square_pvalue({"0": 10}, {"0": 1.0}) == 1.0
    assert chi_square_pvalue({"1": 1}, {"0": 1.0}) == 0.0


def test_false_positive_rate_is_bounded() -> None:
    """Con muestras de la distribución correcta, la tasa de rechazo a alpha=0.01 ronda 0.01."""
    rng = np.random.default_rng(2026)
    probs = np.array([0.1, 0.2, 0.3, 0.4])
    expected = {str(i): float(p) for i, p in enumerate(probs)}
    rejected = 0
    trials = 2000
    for _ in range(trials):
        sample = rng.multinomial(1000, probs)
        counts = {str(i): int(c) for i, c in enumerate(sample)}
        rejected += chi_square_pvalue(counts, expected) < 0.01
    assert rejected / trials < 0.02


def test_qft_matches_dft_matrix() -> None:
    n = 4
    b = CircuitBuilder(n)
    conformance._append_qft(b, n)  # pyright: ignore[reportPrivateUsage]
    dim = 2**n
    idx = np.arange(dim)
    dft = np.exp(2j * np.pi * np.outer(idx, idx) / dim) / math.sqrt(dim)
    assert np.allclose(unitary(b.build()), dft, atol=1e-12)


def test_grover_optimal_iterations() -> None:
    assert conformance._optimal_iterations(3) == 2  # pyright: ignore[reportPrivateUsage]
    assert grover_success_probability(3, 2) == pytest.approx(0.9453125)
    assert grover_success_probability(2, 1) == pytest.approx(1.0)


def test_cases_are_normalized_and_named_uniquely() -> None:
    cases = conformance.canonical_cases()
    assert len({c.name for c in cases}) == len(cases)
    for case in cases:
        assert math.fsum(case.expected.values()) == pytest.approx(1.0)
        assert all(len(k) == case.circuit.num_qubits for k in case.expected)
