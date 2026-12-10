"""Adaptador qsim (#32): capacidades, opciones y amplitudes frente al motor de referencia.

La suite de conformidad (``test_conformance.py``) ya lo cubre al estar registrado; aquí se
comprueba además la traducción de cada puerta a nivel de amplitudes (fase relativa incluida).
Se salta si el extra ``qsim`` no está instalado.
"""

from __future__ import annotations

import math
import random

import numpy as np
import pytest

from umbral.core.contracts import EngineOptions
from umbral.engines.base import CapacityExceededError, UnsupportedCircuitError, default_registry
from umbral.engines.ir import GATES, Circuit, CircuitBuilder, Operation
from umbral.engines.reference import statevector

pytest.importorskip("cirq")
pytest.importorskip("qsimcirq")

from umbral.engines.qsim import TUNABLE_PARAMETERS, QsimEngine

ATOL = 1e-5
F32 = EngineOptions("statevector", "complex64")


def _random_circuit(rng: random.Random, n: int) -> Circuit:
    names = sorted(name for name, s in GATES.items() if (s.num_qubits or s.min_qubits) <= n)
    ops: list[Operation] = []
    for _ in range(30):
        name = rng.choice(names)
        spec = GATES[name]
        k = spec.num_qubits or rng.randint(spec.min_qubits, n)
        params = tuple(rng.uniform(-math.pi, math.pi) for _ in range(spec.num_params))
        ops.append(Operation(name, tuple(rng.sample(range(n), k)), params))
    return Circuit(n, tuple(ops))


def test_registered_and_available() -> None:
    registry = default_registry()
    assert registry.is_available("qsim")
    assert isinstance(registry.create("qsim"), QsimEngine)


def test_capabilities() -> None:
    cap = QsimEngine().capabilities({})
    assert cap.methods == frozenset({"statevector"})
    assert cap.precisions == frozenset({"complex64"})
    assert not cap.clifford_only


@pytest.mark.parametrize("name", sorted(GATES))
def test_each_gate_matches_reference(name: str) -> None:
    spec = GATES[name]
    k = spec.num_qubits or 4
    # Superposición previa con fases distintas para que se vea cualquier error de fase relativa.
    b = CircuitBuilder(k)
    for q in range(k):
        b.h(q).gate("rz", q, params=[0.3 * (q + 1)])
    b.gate(name, *range(k), params=[0.7 * (i + 1) for i in range(spec.num_params)])
    circuit = b.build()
    assert np.allclose(QsimEngine().statevector(circuit), statevector(circuit), atol=ATOL)


@pytest.mark.parametrize("seed", range(20))
def test_random_circuits_match_reference(seed: int) -> None:
    rng = random.Random(seed)  # noqa: S311 - generador de casos de prueba
    circuit = _random_circuit(rng, 2 + seed % 5)
    engine = QsimEngine(cpu_threads=1 + seed % 4, max_fused_gate_size=1 + seed % 4)
    assert np.allclose(engine.statevector(circuit), statevector(circuit), atol=ATOL)


def test_tunables_do_not_change_results() -> None:
    circuit = _random_circuit(random.Random(99), 6)  # noqa: S311
    base = QsimEngine(cpu_threads=1, max_fused_gate_size=1).statevector(circuit)
    for threads in (1, 2, 4):
        for fused in range(1, 7):
            other = QsimEngine(cpu_threads=threads, max_fused_gate_size=fused)
            assert np.allclose(other.statevector(circuit), base, atol=ATOL)


@pytest.mark.parametrize(("name", "value"), [("cpu_threads", 0), ("max_fused_gate_size", 7)])
def test_tunable_domain_is_enforced(name: str, value: int) -> None:
    low, high = TUNABLE_PARAMETERS[name]
    assert not low <= value <= high
    with pytest.raises(ValueError, match=name):
        QsimEngine(**{name: value})


def test_rejects_complex128_and_oversized() -> None:
    with pytest.raises(UnsupportedCircuitError, match="precisión"):
        QsimEngine().run(CircuitBuilder(1).build(), EngineOptions("statevector"), seed=0)
    with pytest.raises(CapacityExceededError):
        QsimEngine(memory_limit_bytes=1024).run(CircuitBuilder(12).build(), F32, seed=0)


def test_mid_circuit_measure_is_unsupported() -> None:
    circuit = CircuitBuilder(1, 1).h(0).measure(0, 0).h(0).build()
    with pytest.raises(UnsupportedCircuitError, match="no terminal"):
        QsimEngine().run(circuit, F32, seed=0)
