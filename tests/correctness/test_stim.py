"""Adaptador Stim (#34): puertas Clifford, comparación estadística n ≤ 10 y detectores QEC.

La suite ``tests/correctness/test_conformance.py`` ya cubre la parte Clifford de N32 al estar
``stim`` registrado en ``default_registry()``; aquí se prueban además cada puerta Clifford frente
al motor de referencia, la comparación estadística χ² hasta n = 10, circuitos de 100 qubits con
``shots``, medidas intermedias con ``Reset`` y el muestreo de detectores para M4 (#42). Se salta
si el extra ``stim`` no está instalado.
"""

from __future__ import annotations

import numpy as np
import pytest

from umbral.core.contracts import EngineOptions
from umbral.engines.base import CapacityExceededError, UnsupportedCircuitError, default_registry
from umbral.engines.conformance import ALPHA, chi_square_pvalue, ghz, random_clifford
from umbral.engines.ir import GATES, CircuitBuilder
from umbral.engines.reference import ReferenceEngine
from umbral.engines.stim import STIM_EXACT_MAX_QUBITS, StimEngine, sample_detectors

pytest.importorskip("stim")

REF = ReferenceEngine()
STIM = StimEngine()
STAB = EngineOptions("stabilizer")


def test_registered_and_available() -> None:
    registry = default_registry()
    assert registry.is_available("stim")
    assert isinstance(registry.create("stim"), StimEngine)


@pytest.mark.parametrize("name", sorted(n for n, s in GATES.items() if s.clifford))
def test_each_clifford_gate_matches_reference(name: str) -> None:
    spec = GATES[name]
    k = spec.num_qubits or 2
    b = CircuitBuilder(k)
    for q in range(k):
        b.h(q).gate("s", q)
    b.gate(name, *range(k))
    for q in range(k):
        b.h(q)
    circuit = b.build()
    got = STIM.run(circuit, STAB, seed=0).probabilities
    ref = REF.run(circuit, EngineOptions("statevector"), seed=0).probabilities
    assert got is not None
    assert ref is not None
    keys = set(got) | set(ref)
    err = max(abs(got.get(key, 0.0) - ref.get(key, 0.0)) for key in keys)
    assert err <= 1e-10, f"puerta {name}: error {err:.2e}"


@pytest.mark.parametrize("num_qubits", [2, 4, 6, 8, 10])
def test_statistical_comparison_against_reference_up_to_10_qubits(num_qubits: int) -> None:
    """Requisito #34: comparación estadística frente al motor de referencia en n ≤ 10."""
    circuit = random_clifford(num_qubits, depth=6 * num_qubits, seed=34 + num_qubits)
    ref_probs = REF.run(circuit, EngineOptions("statevector"), seed=0).probabilities
    assert ref_probs is not None

    exact_stim = STIM.run(circuit, STAB, seed=0).probabilities
    assert exact_stim is not None
    keys = set(exact_stim) | set(ref_probs)
    assert max(abs(exact_stim.get(k, 0.0) - ref_probs.get(k, 0.0)) for k in keys) <= 1e-10

    shots = 20_000
    sampled = STIM.run(circuit, EngineOptions("stabilizer", shots=shots), seed=340 + num_qubits)
    assert sampled.counts is not None
    assert sum(sampled.counts.values()) == shots
    assert set(sampled.counts) <= set(ref_probs)
    if len(ref_probs) > 1:
        pvalue = chi_square_pvalue(sampled.counts, ref_probs)
        assert pvalue > ALPHA, f"n={num_qubits}: p={pvalue:.2e}"


def test_reproducible_sampling_and_distinct_seeds() -> None:
    circuit = ghz(8)
    opts = EngineOptions("stabilizer", shots=2048)
    a = STIM.run(circuit, opts, seed=123456)
    b = STIM.run(circuit, opts, seed=123456)
    c = STIM.run(circuit, opts, seed=654321)
    assert a.counts == b.counts
    assert a.counts != c.counts


def test_rejects_non_clifford_and_large_exact_mode() -> None:
    non_clifford = CircuitBuilder(2).h(0).gate("t", 0).cx(0, 1).build()
    with pytest.raises(UnsupportedCircuitError, match=r"Clifford.*\['t'\]"):
        STIM.run(non_clifford, STAB, seed=0)

    too_wide = CircuitBuilder(STIM_EXACT_MAX_QUBITS + 1).h(0).build()
    with pytest.raises(CapacityExceededError, match=str(STIM_EXACT_MAX_QUBITS)):
        STIM.run(too_wide, STAB, seed=0)


def test_polynomial_sampling_at_100_qubits_and_mid_circuit_reset() -> None:
    ghz_100 = ghz(100)
    out = STIM.run(ghz_100, EngineOptions("stabilizer", shots=512), seed=99)
    assert out.counts is not None
    assert sum(out.counts.values()) == 512
    assert set(out.counts) <= {"0" * 100, "1" * 100}

    # Medida intermedia + Reset + nueva puerta y medida (patrón básico de síndrome QEC).
    mid = CircuitBuilder(2, 2).x(0).measure(0, 0).reset(0).x(1).cx(1, 0).measure(0, 1).build()
    mid_out = STIM.run(mid, EngineOptions("stabilizer", shots=64), seed=7)
    assert mid_out.counts == {"11": 64}


def test_sample_detectors_for_repetition_code_is_reproducible() -> None:
    """Muestreo de detectores para M4 (#42): código de repetición d=3 con ruido de bit-flip."""
    rep_code = """
    R 0 1 2 3 4
    X_ERROR(0.05) 0 2 4
    CX 0 1 2 1 2 3 4 3
    M 1 3
    DETECTOR rec[-2]
    DETECTOR rec[-1]
    M 0 2 4
    DETECTOR rec[-3] rec[-2] rec[-5]
    DETECTOR rec[-2] rec[-1] rec[-4]
    OBSERVABLE_INCLUDE(0) rec[-1]
    """
    a = STIM.sample_detectors(rep_code, shots=2000, seed=42)
    b = sample_detectors(rep_code, shots=2000, seed=42)
    assert a.num_detectors == 4
    assert a.num_observables == 1
    assert a.detection_events.shape == (2000, 4)
    assert a.observable_flips.shape == (2000, 1)
    assert np.array_equal(a.detection_events, b.detection_events)
    assert np.array_equal(a.observable_flips, b.observable_flips)
    assert int(a.detection_events.sum()) > 0
