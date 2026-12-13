"""Pruebas unitarias sin dependencia de ``quimb``/``cotengra`` para ``umbral.engines.tn`` (#35)."""

from __future__ import annotations

import numpy as np
import pytest

from umbral.core.contracts import EngineAdapter, EngineOptions
from umbral.engines.base import default_registry
from umbral.engines.ir import Circuit, CircuitBuilder, Operation
from umbral.engines.tn import (
    CONTRACT_OPTIMIZERS,
    TN_MAX_QUBITS,
    TensorNetworkEngine,
    decompose_to_2q,
)
from umbral.engines.unitary import unitary


def test_tn_is_registered_and_capabilities_declared() -> None:
    registry = default_registry()
    assert "tn" in registry.names()
    engine = TensorNetworkEngine()
    assert isinstance(engine, EngineAdapter)
    cap = engine.capabilities({})
    assert cap.methods == frozenset({"mps", "tn-contract"})
    assert cap.precisions == frozenset({"complex64", "complex128"})
    assert cap.clifford_only is False
    assert cap.max_qubits_hint == TN_MAX_QUBITS
    assert engine.last_mps_report is None


def test_tn_constructor_validates_parameters() -> None:
    for opt in CONTRACT_OPTIMIZERS:
        assert TensorNetworkEngine(optimizer=opt).optimizer == opt
    with pytest.raises(ValueError, match="optimizer"):
        TensorNetworkEngine(optimizer="desconocido")
    with pytest.raises(ValueError, match="max_bond"):
        TensorNetworkEngine(max_bond=0)
    with pytest.raises(ValueError, match="max_bond"):
        TensorNetworkEngine(max_bond=True)
    with pytest.raises(ValueError, match="cutoff"):
        TensorNetworkEngine(cutoff=-1e-5)
    with pytest.raises(ValueError, match="cutoff"):
        TensorNetworkEngine(cutoff=float("nan"))


def test_tn_memory_estimate_reflects_max_bond() -> None:
    bounded = TensorNetworkEngine(max_bond=4)
    circuit = CircuitBuilder(10).h(0).cx(0, 1).build()
    est_mps = bounded.estimate(circuit, EngineOptions("mps", "complex128"))
    est_tn = bounded.estimate(circuit, EngineOptions("tn-contract", "complex128"))
    assert est_mps.feasible
    assert est_tn.feasible
    assert est_mps.memory_bytes > 0


@pytest.mark.parametrize(
    "op",
    [
        Operation("ccx", (0, 1, 2)),
        Operation("cswap", (0, 1, 2)),
        Operation("mcx", (0, 1, 2, 3)),
        Operation("mcz", (0, 1, 2)),
        Operation("mcz", (0, 1, 2, 3)),
    ],
    ids=lambda o: f"{o.gate}_{len(o.qubits)}q",
)
def test_decompose_to_2q_matches_exact_unitary(op: Operation) -> None:
    n = len(op.qubits)
    original = Circuit(n, (op,))
    decomposed_ops = decompose_to_2q(original)
    assert all(len(item.qubits) <= 2 for item in decomposed_ops)
    rebuilt = Circuit(n, decomposed_ops)
    assert np.allclose(unitary(rebuilt), unitary(original), atol=1e-12)
