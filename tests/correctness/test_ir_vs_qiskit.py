"""Verificación cruzada opcional (#29): Qiskit interpreta nuestro OpenQASM con el mismo unitario.

Se salta si Qiskit no está instalado (extra ``aer``). Comprueba la definición de cada puerta,
el orden de qubits y la fase global frente a una implementación independiente.
"""

from __future__ import annotations

import math

import numpy as np
import pytest

from umbral.engines.ir import GATES, Circuit, Operation
from umbral.engines.qasm import to_qasm2, to_qasm3
from umbral.engines.unitary import unitary

qiskit = pytest.importorskip("qiskit")
quantum_info = pytest.importorskip("qiskit.quantum_info")
qasm2 = pytest.importorskip("qiskit.qasm2")
qasm3 = pytest.importorskip("qiskit.qasm3")


def _all_gates_circuit() -> Circuit:
    ops: list[Operation] = []
    for i, (name, spec) in enumerate(sorted(GATES.items())):
        k = spec.num_qubits or (3 if name == "mcx" else 2)
        qubits = tuple((i + j) % 3 for j in range(k))
        params = tuple(0.3 * (i + j + 1) - math.pi for j in range(spec.num_params))
        ops.append(Operation(name, qubits, params))
    return Circuit(3, tuple(ops))


def _qiskit_unitary(qc: object) -> np.ndarray:
    # Qiskit es little-endian: reverse_bits lo lleva al orden big-endian de UMBRAL.
    return quantum_info.Operator(qc.reverse_bits()).data  # type: ignore[attr-defined]


def test_qasm2_matches_qiskit() -> None:
    c = _all_gates_circuit()
    qc = qasm2.loads(to_qasm2(c), custom_instructions=qasm2.LEGACY_CUSTOM_INSTRUCTIONS)
    assert np.allclose(_qiskit_unitary(qc), unitary(c), atol=1e-10)


def test_qasm3_matches_qiskit() -> None:
    pytest.importorskip("qiskit_qasm3_import")
    c = _all_gates_circuit()
    assert np.allclose(_qiskit_unitary(qasm3.loads(to_qasm3(c))), unitary(c), atol=1e-10)
