"""Property test de #30: el motor de referencia coincide con el unitario de #29 y conserva la
norma en circuitos aleatorios de hasta 6 qubits."""

from __future__ import annotations

import math

import numpy as np
from hypothesis import given, settings
from hypothesis import strategies as st

from umbral.core.contracts import PROBABILITY_TOLERANCE, EngineOptions
from umbral.engines.ir import GATES, Circuit, Operation
from umbral.engines.reference import ReferenceEngine, statevector
from umbral.engines.unitary import unitary

TOL = 1e-10
_angles = st.floats(min_value=-4 * math.pi, max_value=4 * math.pi, allow_nan=False)


@st.composite
def _operations(draw: st.DrawFn, num_qubits: int) -> Operation:
    names = [n for n, s in GATES.items() if (s.num_qubits or s.min_qubits) <= num_qubits]
    name = draw(st.sampled_from(sorted(names)))
    spec = GATES[name]
    k = spec.num_qubits or draw(st.integers(min_value=spec.min_qubits, max_value=num_qubits))
    qubits = draw(st.permutations(range(num_qubits)))[:k]
    return Operation(name, tuple(qubits), tuple(draw(_angles) for _ in range(spec.num_params)))


@st.composite
def _circuits(draw: st.DrawFn) -> Circuit:
    n = draw(st.integers(min_value=1, max_value=6))
    return Circuit(n, tuple(draw(st.lists(_operations(n), max_size=25))))


@settings(max_examples=150, deadline=None)
@given(_circuits())
def test_statevector_matches_unitary(circuit: Circuit) -> None:
    state = statevector(circuit)
    assert math.isclose(float(np.vdot(state, state).real), 1.0, abs_tol=TOL)
    assert np.allclose(state, unitary(circuit)[:, 0], atol=TOL, rtol=0)


@settings(max_examples=50, deadline=None)
@given(_circuits())
def test_output_is_normalized_in_both_precisions(circuit: Circuit) -> None:
    engine = ReferenceEngine(memory_limit_bytes=2**30)
    for precision in ("complex64", "complex128"):
        out = engine.run(circuit, EngineOptions("statevector", precision), seed=0)
        assert out.probabilities is not None
        total = math.fsum(out.probabilities.values())
        assert math.isclose(total, 1.0, abs_tol=PROBABILITY_TOLERANCE)
