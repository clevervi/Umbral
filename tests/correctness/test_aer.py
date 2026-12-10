"""Adaptador Qiskit Aer (#33): métodos, rechazo tipado de no Clifford y traducción de puertas.

La suite de conformidad ya lo cubre por método al estar registrado; aquí se comprueba además
cada puerta frente al motor de referencia, con capas de H antes y después para que una fase
relativa mal traducida cambie las probabilidades. Se salta si el extra ``aer`` no está instalado.
"""

from __future__ import annotations

import math
import random

import numpy as np
import pytest
from numpy.typing import NDArray

from umbral.core.contracts import EngineOptions, Method, Precision
from umbral.engines.base import UnsupportedCircuitError, default_registry
from umbral.engines.ir import GATES, Circuit, CircuitBuilder, Operation
from umbral.engines.reference import statevector

pytest.importorskip("qiskit")
pytest.importorskip("qiskit_aer")

from umbral.engines.aer import AER_METHODS, AerEngine

DENSE: tuple[Method, ...] = ("statevector", "mps")
TOL: dict[Precision, float] = {"complex64": 1e-5, "complex128": 1e-10}


def _ref_probs(circuit: Circuit) -> NDArray[np.float64]:
    return np.abs(statevector(circuit)) ** 2


def _phase_sensitive(name: str) -> Circuit:
    spec = GATES[name]
    k = spec.num_qubits or 4
    b = CircuitBuilder(k)
    for q in range(k):
        b.h(q).gate("rz", q, params=[0.3 * (q + 1)]).gate("ry", q, params=[0.2 * (q + 1)])
    b.gate(name, *range(k), params=[0.7 * (i + 1) for i in range(spec.num_params)])
    for q in range(k):
        b.h(q)
    return b.build()


def test_registered_and_available() -> None:
    registry = default_registry()
    assert registry.is_available("aer")
    assert isinstance(registry.create("aer"), AerEngine)


def test_capabilities() -> None:
    cap = AerEngine().capabilities({})
    assert cap.methods == frozenset(AER_METHODS)
    assert cap.precisions == frozenset({"complex64", "complex128"})
    assert not cap.clifford_only


@pytest.mark.parametrize("precision", ["complex64", "complex128"])
@pytest.mark.parametrize("method", DENSE)
@pytest.mark.parametrize("name", sorted(GATES))
def test_each_gate_matches_reference(name: str, method: Method, precision: Precision) -> None:
    circuit = _phase_sensitive(name)
    got = AerEngine().probabilities(circuit, EngineOptions(method, precision))
    assert np.allclose(got, _ref_probs(circuit), atol=TOL[precision])


@pytest.mark.parametrize("name", sorted(n for n, s in GATES.items() if s.clifford))
def test_each_clifford_gate_on_stabilizer(name: str) -> None:
    spec = GATES[name]
    k = spec.num_qubits or 2
    b = CircuitBuilder(k)
    for q in range(k):
        b.h(q).gate("s", q)
    b.gate(name, *range(k))
    for q in range(k):
        b.h(q)
    circuit = b.build()
    got = AerEngine().probabilities(circuit, EngineOptions("stabilizer"))
    assert np.allclose(got, _ref_probs(circuit), atol=1e-10)


@pytest.mark.parametrize("seed", range(10))
@pytest.mark.parametrize("method", DENSE)
def test_random_circuits_match_reference(method: Method, seed: int) -> None:
    rng = random.Random(seed)  # noqa: S311 - generador de casos de prueba
    n = 2 + seed % 5
    names = sorted(name for name, s in GATES.items() if (s.num_qubits or s.min_qubits) <= n)
    ops: list[Operation] = []
    for _ in range(30):
        name = rng.choice(names)
        spec = GATES[name]
        k = spec.num_qubits or rng.randint(spec.min_qubits, n)
        params = tuple(rng.uniform(-math.pi, math.pi) for _ in range(spec.num_params))
        ops.append(Operation(name, tuple(rng.sample(range(n), k)), params))
    circuit = Circuit(n, tuple(ops))
    got = AerEngine().probabilities(circuit, EngineOptions(method))
    assert np.allclose(got, _ref_probs(circuit), atol=1e-10)


def test_stabilizer_rejects_non_clifford_with_typed_error() -> None:
    circuit = CircuitBuilder(2).h(0).gate("t", 0).cx(0, 1).build()
    with pytest.raises(UnsupportedCircuitError, match=r"stabilizer.*\['t'\]"):
        AerEngine().run(circuit, EngineOptions("stabilizer"), seed=0)


def test_mid_circuit_measure_is_unsupported() -> None:
    circuit = CircuitBuilder(1, 1).h(0).measure(0, 0).h(0).build()
    with pytest.raises(UnsupportedCircuitError, match="no terminal"):
        AerEngine().run(circuit, EngineOptions("statevector"), seed=0)
