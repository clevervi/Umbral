"""Aritmética modular reversible (#132) en el motor de referencia, por vector de estado.

El circuito de la IR se simula con los registros de entrada en superposición uniforme (H en
cada qubit de entrada). Al ser una permutación de la base, el estado final debe tener amplitud
2^(-k/2), sin fase, exactamente en la imagen de cada entrada según el simulador de bits, y la
imagen de cada entrada válida debe ser la del oráculo clásico con las ancillas a 0. Así el
motor de vectores de estado, el simulador de bits y la aritmética clásica se comprueban entre
sí. Solo los primos más pequeños caben en el límite de qubits del motor de referencia.
"""

from __future__ import annotations

import itertools

import numpy as np
import pytest

from umbral.engines.ir import CircuitBuilder
from umbral.engines.reference import REFERENCE_MAX_QUBITS, statevector
from umbral.research.reversible_arithmetic import (
    OPERATIONS,
    BitSimulator,
    OperationName,
    build_operation,
    evaluate_operation,
    expected_output,
    operation_registers,
)

CONSTANT = 2


def _cases() -> list[tuple[OperationName, int]]:
    cases: list[tuple[OperationName, int]] = []
    for name in OPERATIONS:
        for p in (3, 5):
            _, result = build_operation(name, p, CONSTANT)
            if result.num_qubits <= 20:
                cases.append((name, p))
    return cases


@pytest.mark.parametrize(("name", "p"), _cases(), ids=str)
def test_superposition_matches_bit_simulation(name: OperationName, p: int) -> None:
    circuit, result = build_operation(name, p, CONSTANT)
    n_q = result.num_qubits
    assert n_q <= REFERENCE_MAX_QUBITS
    initial: dict[str, list[int]] = {}
    start = 0
    for key, size in operation_registers(name, p.bit_length()).items():
        initial[key] = list(range(start, start + size))
        start += size
    inputs_q = [q for reg in initial.values() for q in reg]

    prep = CircuitBuilder(n_q, name="prep")
    for q in inputs_q:
        prep.h(q)
    full = CircuitBuilder(n_q, name=circuit.name).extend(prep.build()).extend(circuit).build()
    state = statevector(full)

    # Índice big-endian: el qubit q es el bit n_q - 1 - q del índice.
    def index(bits: int) -> int:
        return sum(((bits >> q) & 1) << (n_q - 1 - q) for q in range(n_q))

    expected = np.zeros(2**n_q, dtype=complex)
    amplitude = 2 ** (-len(inputs_q) / 2)
    for assignment in range(2 ** len(inputs_q)):
        bits = sum(((assignment >> i) & 1) << q for i, q in enumerate(inputs_q))
        sim = BitSimulator(bits)
        for gate in circuit.operations:
            getattr(sim, gate.gate)(*gate.qubits)
        expected[index(sim.state)] += amplitude
    np.testing.assert_allclose(state, expected, atol=1e-10)

    # Entradas válidas: oráculo clásico y ancillas limpias.
    top = (1 << p.bit_length()) if name == "add" else p
    keys = [k for k in initial if not (k == "z" and name in ("mod_mul", "mod_square"))]
    ranges = [range(2) if k == "control" else range(top) for k in keys]
    for values in itertools.product(*ranges):
        inputs = dict(zip(keys, values, strict=True))
        got = evaluate_operation(name, p, inputs, CONSTANT)
        assert got == expected_output(name, p, inputs, CONSTANT)
