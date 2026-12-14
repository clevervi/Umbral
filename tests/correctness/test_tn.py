"""Adaptador ``quimb + cotengra`` (#35): puertas, amplitudes y truncamiento MPS controlado.

La suite ``tests/correctness/test_conformance.py`` ya cubre ambos métodos (``mps`` y
``tn-contract``) al estar ``tn`` registrado en ``default_registry()``; aquí se comprueban además
cada puerta frente al motor de referencia, la contracción de amplitudes individuales con cada
optimizador de ``cotengra`` (incluido GHZ de 25 qubits sin vector denso) y el informe de
fidelidad / error de truncamiento de MPS. Se salta si falta el extra ``tn``.
"""

from __future__ import annotations

import math
import random

import numpy as np
import pytest

from umbral.core.contracts import EngineOptions, Method, Precision
from umbral.engines.base import UnsupportedCircuitError, default_registry
from umbral.engines.conformance import ghz
from umbral.engines.ir import GATES, Circuit, CircuitBuilder, Operation
from umbral.engines.reference import statevector
from umbral.engines.tn import CONTRACT_OPTIMIZERS, TensorNetworkEngine
from umbral.research.tensor_networks import (
    BondTradeoffPoint,
    layered_random_circuit,
    qft_benchmark_circuit,
    summarize_bond_tradeoff,
)

pytest.importorskip("quimb")
pytest.importorskip("cotengra")

METHODS: tuple[Method, ...] = ("mps", "tn-contract")
TOL: dict[Precision, float] = {"complex64": 1e-5, "complex128": 1e-10}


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
    assert registry.is_available("tn")
    assert isinstance(registry.create("tn"), TensorNetworkEngine)


@pytest.mark.parametrize("precision", ["complex64", "complex128"])
@pytest.mark.parametrize("method", METHODS)
@pytest.mark.parametrize("name", sorted(GATES))
def test_each_gate_matches_reference(name: str, method: Method, precision: Precision) -> None:
    circuit = _phase_sensitive(name)
    out = TensorNetworkEngine().run(circuit, EngineOptions(method, precision), seed=0)
    assert out.probabilities is not None
    ref_probs = np.abs(statevector(circuit)) ** 2
    expected = {
        format(i, f"0{circuit.num_qubits}b"): float(p) for i, p in enumerate(ref_probs) if p > 1e-15
    }
    keys = set(expected) | set(out.probabilities)
    err = max(abs(out.probabilities.get(k, 0.0) - expected.get(k, 0.0)) for k in keys)
    assert err <= TOL[precision], f"{name} ({method}/{precision}): error {err:.2e}"


@pytest.mark.parametrize("optimizer", CONTRACT_OPTIMIZERS)
def test_single_amplitude_matches_reference_across_optimizers(optimizer: str) -> None:
    circuit = (
        CircuitBuilder(4)
        .h(0)
        .cx(0, 1)
        .gate("ry", 2, params=[0.7])
        .gate("cz", 1, 2)
        .cx(2, 3)
        .h(3)
        .build()
    )
    ref = statevector(circuit)
    engine = TensorNetworkEngine(optimizer=optimizer)
    for idx in (0, 5, 10, 15):
        bits = format(idx, "04b")
        amp = engine.amplitude(circuit, bits, precision="complex128")
        assert abs(amp - complex(ref[idx])) < 1e-10


def test_single_amplitude_scales_to_25_qubit_ghz_without_dense_statevector() -> None:
    circuit = ghz(25)
    engine = TensorNetworkEngine(optimizer="greedy")
    a0 = engine.amplitude(circuit, "0" * 25)
    a1 = engine.amplitude(circuit, "1" * 25)
    a_bad = engine.amplitude(circuit, "1" + "0" * 24)
    inv_sqrt2 = 1.0 / math.sqrt(2.0)
    assert abs(abs(a0) - inv_sqrt2) < 1e-10
    assert abs(abs(a1) - inv_sqrt2) < 1e-10
    assert abs(a_bad) < 1e-10


def test_mps_controlled_truncation_reports_fidelity_and_error() -> None:
    """Requisito #35: informa fidelidad estimada y error de truncamiento en MPS."""
    # 1) Estado de Bell con max_bond=1: descarta exactamente el segundo valor singular (0.5).
    bell = CircuitBuilder(2).h(0).cx(0, 1).build()
    _, bell_report = TensorNetworkEngine(max_bond=1, cutoff=0.0).mps_simulate(bell)
    assert bell_report.max_bond_reached == 1
    assert bell_report.max_bond_limit == 1
    assert math.isclose(bell_report.estimated_fidelity, 0.5, abs_tol=1e-10)
    assert math.isclose(bell_report.truncation_error, 0.5, abs_tol=1e-10)

    # 2) GHZ(6) tiene rango de Schmidt 2: max_bond=2 debe ser exacto (truncamiento 0).
    ghz6 = ghz(6)
    exact_engine = TensorNetworkEngine(max_bond=2)
    out = exact_engine.run(ghz6, EngineOptions("mps", "complex128"), seed=0)
    assert exact_engine.last_mps_report is not None
    assert exact_engine.last_mps_report.max_bond_reached == 2
    assert exact_engine.last_mps_report.truncation_error < 1e-12
    assert math.isclose(exact_engine.last_mps_report.estimated_fidelity, 1.0, abs_tol=1e-12)
    assert out.probabilities is not None
    assert math.isclose(out.probabilities["000000"], 0.5, abs_tol=1e-10)
    assert math.isclose(out.probabilities["111111"], 0.5, abs_tol=1e-10)

    # 3) Circuito entrelazado de 6 qubits: sin límite es exacto; con max_bond=2 trunca > 0.
    rng = random.Random(35)  # noqa: S311 - semilla fija de prueba reproducible
    ops: list[Operation] = []
    for _ in range(4):
        for q in range(6):
            ops.append(Operation("ry", (q,), (rng.uniform(0.3, 1.2),)))
            ops.append(Operation("rz", (q,), (rng.uniform(0.3, 1.2),)))
        for q in range(0, 5, 2):
            ops.append(Operation("cx", (q, q + 1)))
        for q in range(1, 5, 2):
            ops.append(Operation("cx", (q, q + 1)))
    entangled = Circuit(6, tuple(ops))

    unbounded = TensorNetworkEngine(max_bond=None)
    unbounded.run(entangled, EngineOptions("mps", "complex128"), seed=0)
    assert unbounded.last_mps_report is not None
    assert unbounded.last_mps_report.truncation_error < 1e-10

    truncated = TensorNetworkEngine(max_bond=2, cutoff=0.0)
    truncated.run(entangled, EngineOptions("mps", "complex128"), seed=0)
    assert truncated.last_mps_report is not None
    assert truncated.last_mps_report.max_bond_reached <= 2
    assert truncated.last_mps_report.truncation_error > 0.01
    assert truncated.last_mps_report.estimated_fidelity < 0.99
    assert math.isclose(
        truncated.last_mps_report.estimated_fidelity + truncated.last_mps_report.truncation_error,
        1.0,
        abs_tol=1e-12,
    )


def test_mid_circuit_measure_is_rejected() -> None:
    circuit = CircuitBuilder(1, 1).h(0).measure(0, 0).h(0).build()
    with pytest.raises(UnsupportedCircuitError, match="no terminal"):
        TensorNetworkEngine().run(circuit, EngineOptions("mps"), seed=0)


def test_research_layered_and_qft_amplitudes_and_contraction_cost() -> None:
    """Contrasta amplitudes y coste de contracción en familias de #43 con quimb/cotengra."""
    layered = layered_random_circuit(8, 4, seed=5)
    ref_layered = statevector(layered)
    tn_eng = TensorNetworkEngine(optimizer="greedy")
    cost = tn_eng.contraction_cost(layered, bitstring="00000000")
    assert cost.estimated_flops > 0.0
    assert cost.max_tensor_elements >= 1.0
    for idx in (0, 42, 255):
        bits = format(idx, "08b")
        assert abs(tn_eng.amplitude(layered, bits) - complex(ref_layered[idx])) <= 1e-10

    qft_c = qft_benchmark_circuit(8, input_state=19)
    ref_qft = statevector(qft_c)
    for idx in (0, 19, 200):
        bits = format(idx, "08b")
        assert abs(tn_eng.amplitude(qft_c, bits) - complex(ref_qft[idx])) <= 1e-10

    # Barrido fidelidad / max_bond en el circuito aleatorio de 8 qubits.
    points: list[BondTradeoffPoint] = []
    for bond in (2, 4, 8, 16):
        eng = TensorNetworkEngine(max_bond=bond, cutoff=0.0)
        amps, rep = eng.mps_simulate(layered, "complex128")
        l2_err = float(np.linalg.norm(amps - ref_layered))
        points.append(
            BondTradeoffPoint(
                max_bond=bond,
                estimated_fidelity=rep.estimated_fidelity,
                truncation_error=rep.truncation_error,
                wall_s=0.01,
                statevector_l2_error=l2_err,
            )
        )
    summary = summarize_bond_tradeoff(points)
    assert summary.monotone_fidelity
    assert summary.best_fidelity > 0.99
