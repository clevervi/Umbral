"""Tests del motor de referencia statevector NumPy (#30)."""

from __future__ import annotations

import math

import numpy as np
import pytest

from umbral.core.contracts import EngineAdapter, EngineOptions
from umbral.engines.base import CapacityExceededError, UnsupportedCircuitError
from umbral.engines.ir import Circuit, CircuitBuilder
from umbral.engines.reference import REFERENCE_MAX_QUBITS, ReferenceEngine, statevector

SV = EngineOptions("statevector")
TOL = 1e-12


def _engine() -> ReferenceEngine:
    return ReferenceEngine(memory_limit_bytes=2**31)


def test_protocol_and_capabilities() -> None:
    engine = _engine()
    assert isinstance(engine, EngineAdapter)
    assert engine.available()
    cap = engine.capabilities({})
    assert cap.methods == frozenset({"statevector"})
    assert cap.precisions == frozenset({"complex64", "complex128"})
    assert cap.max_qubits_hint == 20
    assert not cap.supports_noise


def test_empty_circuit_is_all_zeros() -> None:
    out = _engine().run(CircuitBuilder(3).build(), SV, seed=0)
    assert out.probabilities == {"000": 1.0}


def test_big_endian_order() -> None:
    out = _engine().run(CircuitBuilder(3).x(0).build(), SV, seed=0)
    assert out.probabilities == {"100": 1.0}


@pytest.mark.parametrize("n", [2, 3, 5])
def test_ghz(n: int) -> None:
    b = CircuitBuilder(n).h(0)
    for q in range(n - 1):
        b.cx(q, q + 1)
    out = _engine().run(b.build(), SV, seed=0)
    assert out.probabilities is not None
    assert out.probabilities.keys() == {"0" * n, "1" * n}
    assert all(math.isclose(p, 0.5, abs_tol=TOL) for p in out.probabilities.values())


def test_uniform_superposition() -> None:
    b = CircuitBuilder(4)
    for q in range(4):
        b.h(q)
    out = _engine().run(b.build(), SV, seed=0)
    assert out.probabilities is not None
    assert len(out.probabilities) == 16
    assert all(math.isclose(p, 1 / 16, abs_tol=TOL) for p in out.probabilities.values())


def test_grover_two_qubits_finds_marked_state() -> None:
    # Una iteración de Grover con 2 qubits encuentra |11⟩ con probabilidad 1.
    c = (
        CircuitBuilder(2)
        .h(0).h(1)
        .mcz([0, 1])
        .h(0).h(1).x(0).x(1).mcz([0, 1]).x(0).x(1).h(0).h(1)
        .build()
    )  # fmt: skip
    out = _engine().run(c, SV, seed=0)
    assert out.probabilities is not None
    assert math.isclose(out.probabilities["11"], 1.0, abs_tol=TOL)


def test_statevector_matches_unitary_first_column() -> None:
    from umbral.engines.unitary import unitary  # noqa: PLC0415

    c = CircuitBuilder(3).h(0).cp(0.7, 0, 2).swap(1, 2).gate("ry", 1, params=[1.1]).build()
    assert np.allclose(statevector(c), unitary(c)[:, 0], atol=TOL)


def test_complex64_close_to_complex128() -> None:
    c = CircuitBuilder(4).h(0).cx(0, 1).gate("rx", 2, params=[0.3]).cp(1.2, 2, 3).build()
    low = _engine().run(c, EngineOptions("statevector", "complex64"), seed=0)
    high = _engine().run(c, SV, seed=0)
    assert low.probabilities is not None
    assert high.probabilities is not None
    for key, p in high.probabilities.items():
        assert math.isclose(low.probabilities.get(key, 0.0), p, abs_tol=1e-6)


def test_measurements_map_to_clbits() -> None:
    # q2=1 siempre, q0 en superposición; c0 <- q2, c1 <- q0.
    c = CircuitBuilder(3, 2).x(2).h(0).measure(2, 0).measure(0, 1).build()
    out = _engine().run(c, SV, seed=0)
    assert out.probabilities is not None
    assert out.probabilities.keys() == {"10", "11"}
    assert all(math.isclose(p, 0.5, abs_tol=TOL) for p in out.probabilities.values())


def test_initial_reset_is_allowed() -> None:
    out = _engine().run(CircuitBuilder(1).reset(0).x(0).build(), SV, seed=0)
    assert out.probabilities == {"1": 1.0}


def test_mid_circuit_measure_is_unsupported() -> None:
    c = CircuitBuilder(1, 1).h(0).measure(0, 0).h(0).build()
    with pytest.raises(UnsupportedCircuitError, match="no terminal"):
        _engine().run(c, SV, seed=0)


def test_late_reset_is_unsupported() -> None:
    with pytest.raises(UnsupportedCircuitError, match="reset no inicial"):
        _engine().run(CircuitBuilder(1).x(0).reset(0).build(), SV, seed=0)


def test_foreign_circuit_is_unsupported() -> None:
    class Foreign:
        num_qubits = 1

    with pytest.raises(UnsupportedCircuitError, match=r"umbral\.engines\.ir"):
        _engine().run(Foreign(), SV, seed=0)


def test_shots_are_deterministic_per_seed() -> None:
    c = CircuitBuilder(2).h(0).cx(0, 1).build()
    opts = EngineOptions("statevector", shots=4000)
    a = _engine().run(c, opts, seed=7)
    b = _engine().run(c, opts, seed=7)
    other = _engine().run(c, opts, seed=8)
    assert a.counts == b.counts
    assert a.counts != other.counts
    assert a.counts is not None
    assert a.counts.keys() == {"00", "11"}
    assert sum(a.counts.values()) == 4000
    # 4000 tiradas de una moneda justa: |cuenta - 2000| < 5 sigma (sigma ~ 31.6).
    assert abs(a.counts["00"] - 2000) < 160


def test_accepts_full_64_bit_seed() -> None:
    c = CircuitBuilder(1).h(0).build()
    out = _engine().run(c, EngineOptions("statevector", shots=10), seed=2**64 - 1)
    assert out.counts is not None


def test_memory_limit_is_enforced_before_running() -> None:
    engine = ReferenceEngine(memory_limit_bytes=1024)
    with pytest.raises(CapacityExceededError):
        engine.run(CircuitBuilder(10).build(), SV, seed=0)


def test_hard_limit() -> None:
    estimate = _engine().estimate(Circuit(REFERENCE_MAX_QUBITS + 1), SV)
    assert not estimate.feasible
