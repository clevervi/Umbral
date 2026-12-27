"""Shor ECDLP extremo a extremo con suma reversible exacta (#226).

Valida el circuito completo, no solo sus piezas:

- el simulador disperso coincide con el motor de referencia en un circuito pequeño;
- el circuito real (sumas exactas + QFT inversa + medidas) reproduce la distribución teórica
  y recupera el escalar sintético en curvas de 5 y 7 con ambas divisiones;
- las ancillas quedan limpias en el soporte completo;
- el contador coincide con el circuito construido y la validación de instancias rechaza
  targets fuera del subgrupo y parámetros inválidos.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from umbral.core.contracts import EngineOptions
from umbral.engines.base import default_registry
from umbral.engines.ir import CircuitBuilder
from umbral.research.ecdlp_reversible import (
    MAX_FIELD_PRIME,
    ReversibleEcdlpInstance,
    count_ecdlp_reversible,
    ecdlp_reversible_circuit,
    ideal_distribution,
    recover_logarithm,
    sample_counts,
    sparse_measurement_probabilities,
    split_outcome,
    success_probability,
    success_test,
    synthetic_instance,
)
from umbral.research.ecdlp_toy import EllipticCurve, ecdlp_circuit, load_cases, synthetic_curve
from umbral.research.reversible_ecc import DivisionMethod

ROOT = Path(__file__).resolve().parents[2]
TOL = 1e-10


def _toy_reference_circuit():
    cases = load_cases((ROOT / "experiments" / "ecdlp_toy.toml").read_text(encoding="utf-8"))
    return cases[0].instance, ecdlp_circuit(cases[0].instance)


def test_sparse_simulator_matches_reference_engine() -> None:
    instance, circuit = _toy_reference_circuit()
    probabilities = sparse_measurement_probabilities(circuit, max_terms=50_000)
    engine = default_registry().create("reference")
    output = engine.run(circuit, EngineOptions("statevector", "complex128"), 41)
    assert output.probabilities is not None
    ideal = ideal_distribution(instance)  # type: ignore[arg-type]
    keys = set(probabilities) | set(output.probabilities) | set(ideal)
    assert max(
        abs(probabilities.get(key, 0.0) - output.probabilities.get(key, 0.0)) for key in keys
    ) <= 1e-12
    assert max(
        abs(probabilities.get(key, 0.0) - ideal.get(key, 0.0)) for key in keys
    ) <= 1e-12


@pytest.mark.parametrize(
    ("prime", "curve_seed", "instance_seed"),
    [
        (5, 0, 2),
        (5, 1, 1),
        (7, 0, 0),
        (7, 1, 1),
    ],
)
@pytest.mark.parametrize("division", ["bennett", "fused"])
def test_circuit_recovers_synthetic_scalar(
    prime: int, curve_seed: int, instance_seed: int, division: DivisionMethod
) -> None:
    curve, generator = synthetic_curve(prime, curve_seed)
    instance = synthetic_instance(curve, generator, instance_seed)
    k = instance.logarithm
    circuit = ecdlp_reversible_circuit(instance, division=division)
    resources = count_ecdlp_reversible(instance, division=division)
    assert resources.data_qubits < circuit.num_qubits
    probabilities = sparse_measurement_probabilities(
        circuit,
        max_terms=10_000,
        require_zero=range(resources.data_qubits, circuit.num_qubits),
    )
    assert abs(sum(probabilities.values()) - 1.0) <= TOL
    ideal = ideal_distribution(instance)
    keys = set(probabilities) | set(ideal)
    assert max(
        abs(probabilities.get(key, 0.0) - ideal.get(key, 0.0)) for key in keys
    ) <= TOL
    recovered = sum(
        probability
        for outcome, probability in probabilities.items()
        if recover_logarithm(instance, *split_outcome(outcome, instance.exponent_qubits)) == k
    )
    assert recovered > 0.15
    assert abs(recovered - success_probability(instance)) <= TOL
    assert any(
        recover_logarithm(instance, *split_outcome(outcome, instance.exponent_qubits)) == k
        for outcome in probabilities
        if probabilities[outcome] > 1e-6
    )
    counts = sample_counts(probabilities, 4096, seed=226)
    test = success_test(instance, counts)
    assert test.successes > 0
    assert test.consistent, test


@pytest.mark.parametrize("division", ["bennett", "fused"])
def test_counter_matches_built_circuit(division: DivisionMethod) -> None:
    curve, generator = synthetic_curve(5, 0)
    instance = synthetic_instance(curve, generator, 2)
    resources = count_ecdlp_reversible(instance, division=division)
    circuit = ecdlp_reversible_circuit(instance, division=division)
    ops = circuit.count_ops()
    assert circuit.num_qubits == resources.num_qubits
    assert ops.get("ccx", 0) == resources.toffoli
    assert ops.get("cx", 0) == resources.cx
    assert ops.get("x", 0) == resources.x
    assert ops.get("h", 0) == resources.h
    assert ops.get("cp", 0) == resources.cp
    assert ops.get("measure", 0) == resources.measurements
    assert resources.point_additions <= 2 * instance.exponent_qubits
    assert resources.t_gates == 7 * resources.toffoli
    assert resources.data_qubits == 2 * instance.exponent_qubits + 1 + 2 * (
        instance.field_bits + 1
    )


def test_instance_validation() -> None:
    curve, generator = synthetic_curve(5, 0)
    instance = synthetic_instance(curve, generator, 2)
    assert 1 << instance.exponent_qubits >= instance.order
    with pytest.raises(ValueError, match="2\\^t"):
        ReversibleEcdlpInstance(curve, generator, instance.target, 1)
    assert MAX_FIELD_PRIME == 61
    with pytest.raises(ValueError, match="p ≤"):
        ReversibleEcdlpInstance(
            EllipticCurve(67, 1, 1), generator, instance.target, 2
        )
    # target fuera del subgrupo: usa una curva con cofactor (p = 11, orden de G = 7).
    curve2 = EllipticCurve(11, 1, 1)
    generator2 = (0, 1)
    order2 = curve2.point_order(generator2)
    subgroup = {curve2.multiply(m, generator2) for m in range(order2)}
    outside = next(point for point in curve2.points() if point not in subgroup)
    assert outside is not None
    with pytest.raises(ValueError, match="no pertenece"):
        ReversibleEcdlpInstance(curve2, generator2, outside, 4)
    with pytest.raises(ValueError, match="generator"):
        ReversibleEcdlpInstance(curve, (99, 99), instance.target, 2)
    with pytest.raises(TypeError, match="punto afín"):
        ReversibleEcdlpInstance(curve, generator, (1, 2, 3), 2)  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="semilla"):
        synthetic_instance(curve, generator, -1)


def test_postprocessing_only_returns_verified_k() -> None:
    curve, generator = synthetic_curve(7, 0)
    instance = synthetic_instance(curve, generator, 0)
    k = instance.logarithm
    t = instance.exponent_qubits
    for value in range(1 << (2 * t)):
        c, d = value >> t, value & ((1 << t) - 1)
        assert recover_logarithm(instance, c, d) in (None, k)


def test_sparse_simulator_rejects_dirty_required_qubits() -> None:
    circuit = CircuitBuilder(1, 1, name="dirty").x(0).measure(0, 0).build()
    with pytest.raises(AssertionError, match="ancillas sucias"):
        sparse_measurement_probabilities(circuit, require_zero=[0])
