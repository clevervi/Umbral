"""Pruebas de corrección QEC con Stim + PyMatching reales (#42, S45).

Se salta automáticamente si falta el extra opcional ``qec`` (``stim`` + ``pymatching``).
"""

from __future__ import annotations

import numpy as np
import pytest

from umbral.engines.stim import sample_detectors
from umbral.research.qec import (
    CircuitNoiseModel,
    CodeKind,
    build_memory_circuit,
    evaluate_qec_point,
    find_crossing_brackets,
    run_qec_sweep,
)

pytest.importorskip("stim")
pytest.importorskip("pymatching")


@pytest.mark.parametrize("code", ["repetition_memory", "surface_rotated_memory_z"])
@pytest.mark.parametrize("distance", [1, 3])
def test_zero_noise_produces_zero_logical_errors(code: CodeKind, distance: int) -> None:
    res = evaluate_qec_point(
        code,
        distance=distance,
        rounds=distance,
        physical_error_rate=0.0,
        shots=2_000,
        seed=42 + distance,
    )
    assert res.logical_errors == 0
    assert res.logical_error_rate == 0.0
    assert res.per_round_error_rate == 0.0


def test_seed_reproducibility_and_distinct_seeds() -> None:
    a = evaluate_qec_point(
        "surface_rotated_memory_z",
        distance=3,
        rounds=3,
        physical_error_rate=0.006,
        shots=5_000,
        seed=12345,
    )
    b = evaluate_qec_point(
        "surface_rotated_memory_z",
        distance=3,
        rounds=3,
        physical_error_rate=0.006,
        shots=5_000,
        seed=12345,
    )
    assert a.logical_errors == b.logical_errors
    assert a.logical_error_rate == b.logical_error_rate

    # Comparación directa a nivel de muestras para evitar colisiones accidentales en el conteo.
    circuit = build_memory_circuit(
        "surface_rotated_memory_z",
        distance=3,
        rounds=3,
        noise=CircuitNoiseModel(p=0.006),
    )
    s1 = sample_detectors(circuit, shots=512, seed=12345)
    s2 = sample_detectors(circuit, shots=512, seed=12345)
    s3 = sample_detectors(circuit, shots=512, seed=99999)
    assert np.array_equal(s1.detection_events, s2.detection_events)
    assert np.array_equal(s1.observable_flips, s2.observable_flips)
    assert not np.array_equal(s1.detection_events, s3.detection_events)


def test_repetition_code_suppresses_errors_below_threshold_and_crosses() -> None:
    pts = run_qec_sweep(
        "repetition_memory",
        distances=(3, 5),
        physical_rates=(0.01, 0.05, 0.10, 0.15),
        shots=15_000,
        base_seed=4200,
    )
    by_key = {(p.distance, p.physical_error_rate): p for p in pts}
    assert by_key[(5, 0.01)].logical_error_rate < by_key[(3, 0.01)].logical_error_rate

    crosses = find_crossing_brackets(pts, code="repetition_memory")
    summary = [(p.distance, p.physical_error_rate, p.logical_error_rate) for p in pts]
    assert len(crosses) >= 1, f"sin cruce en repeticion: {summary}"
    assert any(c.p_low >= 0.01 and c.p_high <= 0.15 for c in crosses)


def test_rotated_surface_code_suppresses_errors_below_threshold_and_crosses() -> None:
    pts = run_qec_sweep(
        "surface_rotated_memory_z",
        distances=(3, 5),
        physical_rates=(0.002, 0.006, 0.010, 0.015),
        shots=15_000,
        base_seed=8400,
    )
    by_key = {(p.distance, p.physical_error_rate): p for p in pts}
    assert by_key[(5, 0.002)].logical_error_rate < by_key[(3, 0.002)].logical_error_rate

    crosses = find_crossing_brackets(pts, code="surface_rotated_memory_z")
    assert len(crosses) >= 1
    assert any(c.p_low >= 0.002 and c.p_high <= 0.015 for c in crosses)
