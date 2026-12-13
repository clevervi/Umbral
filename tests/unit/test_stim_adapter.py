"""Pruebas unitarias sin dependencia de ``stim`` para ``umbral.engines.stim`` (#34)."""

from __future__ import annotations

import pytest

from umbral.core.contracts import EngineAdapter, EngineOptions
from umbral.engines.base import default_registry
from umbral.engines.ir import GATES, CircuitBuilder
from umbral.engines.stim import STIM_EXACT_MAX_QUBITS, STIM_GATES, StimEngine, sample_detectors


def test_stim_is_registered_in_default_registry() -> None:
    registry = default_registry()
    assert "stim" in registry.names()
    assert isinstance(StimEngine(), EngineAdapter)


def test_stim_capabilities_are_clifford_only() -> None:
    cap = StimEngine().capabilities({})
    assert cap.clifford_only is True
    assert cap.methods == frozenset({"stabilizer"})
    assert cap.precisions == frozenset({"complex128"})
    assert cap.supports_noise is True
    assert cap.max_qubits_hint is None


def test_stim_gates_cover_all_ir_clifford_gates() -> None:
    clifford_gates = {name for name, spec in GATES.items() if spec.clifford}
    assert set(STIM_GATES) == clifford_gates


def test_stim_memory_estimate_polynomial_for_shots_and_bounded_for_exact() -> None:
    engine = StimEngine(memory_limit_bytes=10 * 1024 * 1024)
    large = CircuitBuilder(100).h(0).cx(0, 99).build()

    sampled_est = engine.estimate(large, EngineOptions("stabilizer", shots=1000))
    assert sampled_est.feasible is True
    assert sampled_est.memory_bytes < 1_000_000

    exact_est = engine.estimate(large, EngineOptions("stabilizer", shots=None))
    assert exact_est.feasible is False
    assert exact_est.reason is not None
    assert str(STIM_EXACT_MAX_QUBITS) in exact_est.reason


@pytest.mark.parametrize("bad_shots", [0, -5, True])
def test_sample_detectors_rejects_invalid_shots(bad_shots: int) -> None:
    with pytest.raises(ValueError, match="shots"):
        sample_detectors("M 0", shots=bad_shots, seed=1)


@pytest.mark.parametrize("bad_seed", [-1, 1 << 64, True])
def test_sample_detectors_rejects_invalid_seed(bad_seed: int) -> None:
    with pytest.raises(ValueError, match="semilla"):
        sample_detectors("M 0", shots=10, seed=bad_seed)
