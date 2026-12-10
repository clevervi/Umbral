"""Verificación cruzada opcional (#30): el motor de referencia y ``qiskit.quantum_info.Statevector``
dan las mismas probabilidades. Se salta si Qiskit no está instalado (extra ``aer``)."""

from __future__ import annotations

import math
import random

import numpy as np
import pytest

from umbral.engines.ir import GATES, Circuit, Operation
from umbral.engines.qasm import to_qasm3
from umbral.engines.reference import statevector

pytest.importorskip("qiskit")
quantum_info = pytest.importorskip("qiskit.quantum_info")
qasm3 = pytest.importorskip("qiskit.qasm3")


def _random_circuit(rng: random.Random) -> Circuit:
    n = rng.randint(1, 5)
    names = sorted(name for name, s in GATES.items() if (s.num_qubits or s.min_qubits) <= n)
    ops: list[Operation] = []
    for _ in range(rng.randint(1, 20)):
        name = rng.choice(names)
        spec = GATES[name]
        k = spec.num_qubits or rng.randint(spec.min_qubits, n)
        qubits = tuple(rng.sample(range(n), k))
        params = tuple(rng.uniform(-math.pi, math.pi) for _ in range(spec.num_params))
        ops.append(Operation(name, qubits, params))
    return Circuit(n, tuple(ops))


def test_probabilities_match_qiskit() -> None:
    rng = random.Random(30)  # noqa: S311 - generador de casos de prueba, no criptografía
    for _ in range(100):
        circuit = _random_circuit(rng)
        ours = np.abs(statevector(circuit)) ** 2
        # Qiskit es little-endian: probabilities_dict da la cadena con el qubit 0 a la derecha.
        theirs = quantum_info.Statevector(qasm3.loads(to_qasm3(circuit))).probabilities_dict()
        n = circuit.num_qubits
        for index, p in enumerate(ours):
            key = format(index, f"0{n}b")[::-1]
            assert math.isclose(theirs.get(key, 0.0), float(p), abs_tol=1e-10)
