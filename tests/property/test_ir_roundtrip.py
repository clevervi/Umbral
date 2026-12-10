"""Property test de #29: circuito aleatorio ≤ 6 qubits → unitario idéntico tras convertir a
OpenQASM y volver (tolerancia 1e-10)."""

from __future__ import annotations

import math

import numpy as np
from hypothesis import given, settings
from hypothesis import strategies as st

from umbral.engines.ir import GATES, Circuit, Operation
from umbral.engines.qasm import from_qasm, to_qasm2, to_qasm3
from umbral.engines.unitary import unitary

TOL = 1e-10
_angles = st.floats(min_value=-4 * math.pi, max_value=4 * math.pi, allow_nan=False)


@st.composite
def operations(draw: st.DrawFn, num_qubits: int) -> Operation:
    names = [n for n, s in GATES.items() if (s.num_qubits or s.min_qubits) <= num_qubits]
    name = draw(st.sampled_from(sorted(names)))
    spec = GATES[name]
    k = spec.num_qubits or draw(st.integers(min_value=spec.min_qubits, max_value=num_qubits))
    qubits = draw(st.permutations(range(num_qubits)))[:k]
    params = tuple(draw(_angles) for _ in range(spec.num_params))
    return Operation(name, tuple(qubits), params)


@st.composite
def circuits(draw: st.DrawFn) -> Circuit:
    n = draw(st.integers(min_value=1, max_value=6))
    ops = draw(st.lists(operations(n), max_size=25))
    return Circuit(n, tuple(ops))


def _qasm2_expressible(c: Circuit) -> bool:
    return all(
        not (op.gate == "mcx" and len(op.qubits) > 3)
        and not (op.gate == "mcz" and len(op.qubits) > 2)
        for op in c.operations
    )


@settings(max_examples=200, deadline=None)
@given(circuits())
def test_round_trip_preserves_unitary(circuit: Circuit) -> None:
    original = unitary(circuit)
    dim = 2**circuit.num_qubits
    assert np.allclose(original.conj().T @ original, np.eye(dim), atol=TOL)

    via3 = from_qasm(to_qasm3(circuit), name=circuit.name)
    assert via3 == circuit
    assert np.allclose(unitary(via3), original, atol=TOL, rtol=0)

    if _qasm2_expressible(circuit):
        via2 = from_qasm(to_qasm2(circuit), name=circuit.name)
        assert np.allclose(unitary(via2), original, atol=TOL, rtol=0)
