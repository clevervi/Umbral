"""Verificación cruzada opcional (#30): el motor de referencia y ``qiskit.quantum_info.Statevector``
dan las mismas probabilidades. Se salta si Qiskit no está instalado (extra ``aer``).

Usa OpenQASM 2 porque su cargador viene con Qiskit; el de OpenQASM 3 necesita
``qiskit_qasm3_import``, que el extra ``aer`` no instala."""

from __future__ import annotations

import math
import random

import numpy as np
import pytest

from umbral.engines.ir import GATES, Circuit, Operation
from umbral.engines.qasm import to_qasm2
from umbral.engines.reference import statevector

pytest.importorskip("qiskit")
quantum_info = pytest.importorskip("qiskit.quantum_info")
qasm2 = pytest.importorskip("qiskit.qasm2")


def _random_circuit(rng: random.Random) -> Circuit:
    n = rng.randint(1, 5)
    names = sorted(name for name, s in GATES.items() if (s.num_qubits or s.min_qubits) <= n)
    ops: list[Operation] = []
    for _ in range(rng.randint(1, 20)):
        name = rng.choice(names)
        spec = GATES[name]
        # OpenQASM 2 (cargador nativo de Qiskit) solo expresa mcx de hasta 5 qubits (c3x y c4x
        # del qelib1.inc de Qiskit) y mcz de 2.
        cap = {"mcx": 5, "mcz": 2}.get(name, n)
        k = spec.num_qubits or rng.randint(spec.min_qubits, min(n, cap))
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
        qc = qasm2.loads(to_qasm2(circuit), custom_instructions=qasm2.LEGACY_CUSTOM_INSTRUCTIONS)
        theirs = quantum_info.Statevector(qc).probabilities_dict()
        n = circuit.num_qubits
        for index, p in enumerate(ours):
            key = format(index, f"0{n}b")[::-1]
            assert math.isclose(theirs.get(key, 0.0), float(p), abs_tol=1e-10)
