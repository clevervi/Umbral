"""Pruebas de corrección QEC con Stim + PyMatching reales (#42, S45, #140).

Se salta automáticamente si falta el extra opcional ``qec`` (``stim`` + ``pymatching``).
"""

from __future__ import annotations

import json
import math
import sys
from pathlib import Path
from typing import Any, cast

import numpy as np
import pytest

from umbral.engines.stim import sample_detectors
from umbral.research.qec import (
    P2C_BASE_SEED,
    P2C_EVIDENCE,
    CircuitNoiseModel,
    CodeKind,
    ErrorClassKind,
    ErrorClassPoint,
    ErrorClassScenario,
    build_error_class_circuit,
    build_memory_circuit,
    error_class_results_markdown,
    error_class_scenarios,
    evaluate_error_class_point,
    evaluate_qec_point,
    find_crossing_brackets,
    run_error_class_simulation,
    run_qec_sweep,
)

pytest.importorskip("stim")
pytest.importorskip("pymatching")

ROOT = Path(__file__).resolve().parents[2]
RESEARCH = ROOT / "docs" / "research"
QEC_DOC = RESEARCH / "qec-stim-pymatching.md"
RUN_FILE = "hardware-runs/hardware-run-01a263c6-5dd3-7470-b48e-7f4a01393b9a.json"
PREDICTION_FILE = "noise-predictions/noise-prediction-01a263a9-6970-722b-a322-74f4b44626d9.json"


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


def _load_evidence(name: str) -> dict[str, Any]:
    return cast(dict[str, Any], json.loads((RESEARCH / name).read_text(encoding="utf-8")))


@pytest.fixture(scope="module")
def p2c_reference() -> dict[str, Any]:
    prediction = _load_evidence(PREDICTION_FILE)
    run = _load_evidence(RUN_FILE)
    scenarios = error_class_scenarios(prediction, run)
    by_name = {scenario.name: scenario for scenario in scenarios}
    isolated = run_error_class_simulation(
        prediction,
        run,
        scenarios=(by_name["low_b"], by_name["high_b"]),
        classes=("reposo", "spam_un_qubit", "dos_qubits"),
    )
    combined = run_error_class_simulation(
        prediction,
        run,
        scenarios=scenarios,
        classes=("combinado",),
    )
    return {"scenarios": scenarios, "isolated": isolated, "combined": combined}


def _index_points(
    points: tuple[ErrorClassPoint, ...],
) -> dict[tuple[str, ErrorClassKind, int], ErrorClassPoint]:
    return {(point.scenario, point.active_class, point.distance): point for point in points}


def test_p2c_zero_noise_produces_no_errors_or_syndromes() -> None:
    zero = ErrorClassScenario(
        name="zero_b",
        corner="low",
        duration="b",
        duration_s=2.72e-6,
        idle_qubit=53,
        idle_xy=0.0,
        idle_z=0.0,
        spam=0.0,
        one_qubit=0.0,
        two_qubit=0.0,
    )
    classes: tuple[ErrorClassKind, ...] = (
        "reposo",
        "spam_un_qubit",
        "dos_qubits",
        "combinado",
    )
    for active_class in classes:
        circuit = build_error_class_circuit(zero, active_class, distance=3, rounds=3)
        sample = sample_detectors(circuit, shots=300, seed=11)
        assert not np.any(sample.detection_events)
        assert not np.any(sample.observable_flips)
    point = evaluate_error_class_point(zero, "combinado", distance=3, rounds=3, shots=300, seed=11)
    assert point.logical_errors == 0
    assert point.logical_error_rate == 0.0
    assert point.per_cycle_error_rate == 0.0
    assert point.evidence == P2C_EVIDENCE


def test_p2c_injects_only_active_classes_at_expected_locations() -> None:
    scenario = ErrorClassScenario(
        name="synthetic_b",
        corner="low",
        duration="b",
        duration_s=2.72e-6,
        idle_qubit=53,
        idle_xy=0.001,
        idle_z=0.002,
        spam=0.01,
        one_qubit=0.02,
        two_qubit=0.03,
    )
    noise_names = {"X_ERROR", "PAULI_CHANNEL_1", "DEPOLARIZE1", "DEPOLARIZE2"}
    expected_names: dict[ErrorClassKind, set[str]] = {
        "reposo": {"PAULI_CHANNEL_1"},
        "spam_un_qubit": {"X_ERROR", "DEPOLARIZE1"},
        "dos_qubits": {"DEPOLARIZE2"},
        "combinado": noise_names,
    }
    for active_class, expected in expected_names.items():
        circuit = build_error_class_circuit(scenario, active_class, distance=3, rounds=3)
        instructions = list(circuit.flattened())
        counts = {
            name: sum(1 for inst in instructions if inst.name == name) for name in noise_names
        }
        assert {name for name, count in counts.items() if count > 0} == expected
        assert all(counts[name] > 0 for name in expected)
        for idx, inst in enumerate(instructions):
            if inst.name == "X_ERROR":
                assert np.allclose(inst.gate_args_copy(), [0.01])
                assert instructions[idx + 1].name in {"M", "MR"}
            elif inst.name == "PAULI_CHANNEL_1":
                assert np.allclose(inst.gate_args_copy(), [0.001, 0.001, 0.002])
                assert instructions[idx - 1].name == "MR"
            elif inst.name == "DEPOLARIZE1":
                assert np.allclose(inst.gate_args_copy(), [0.02])
                assert instructions[idx - 1].name == "H"
            elif inst.name == "DEPOLARIZE2":
                assert np.allclose(inst.gate_args_copy(), [0.03])
                assert instructions[idx - 1].name == "CX"


P2C_DOC_CLASSES: dict[str, ErrorClassKind] = {
    "Reposo (clase 0)": "reposo",
    "SPAM + H (clase 1)": "spam_un_qubit",
    "CZ (clase 2)": "dos_qubits",
    "Combinado (0+1+2)": "combinado",
}


def _doc_result_rows(
    doc: str,
) -> dict[tuple[str, ErrorClassKind, int], tuple[int, int, int, int]]:
    rows: dict[tuple[str, ErrorClassKind, int], tuple[int, int, int, int]] = {}
    for line in doc.splitlines():
        if not (line.startswith("| `low_") or line.startswith("| `high_")):
            continue
        cells = [cell.strip() for cell in line.strip("|").split("|")]
        if len(cells) != 8 or cells[1] not in P2C_DOC_CLASSES:
            continue
        scenario = cells[0].strip("`")
        kind = P2C_DOC_CLASSES[cells[1]]
        distance = int(cells[2])
        rounds = int(cells[3])
        errors_text, shots_text = cells[4].split("/")
        errors = int(errors_text.strip())
        shots = int(shots_text.strip().replace(" ", ""))
        seed = int(cells[7])
        key = (scenario, kind, distance)
        assert key not in rows
        rows[key] = (rounds, errors, shots, seed)
    return rows


def test_p2c_rerun_is_statistically_consistent_with_docs(
    p2c_reference: dict[str, Any],
) -> None:
    isolated = p2c_reference["isolated"]
    combined = p2c_reference["combined"]
    index = _index_points((*isolated, *combined))
    assert len(index) == 36
    assert all(point.evidence == P2C_EVIDENCE for point in index.values())
    assert all(point.rounds == point.distance for point in index.values())
    assert all(point.seed == P2C_BASE_SEED + point.distance for point in index.values())

    rows = _doc_result_rows(QEC_DOC.read_text(encoding="utf-8"))
    assert set(rows) == set(index)
    for key, point in index.items():
        doc_rounds, doc_errors, doc_shots, doc_seed = rows[key]
        assert doc_rounds == point.rounds
        assert doc_shots == point.shots
        assert doc_seed == point.seed
        # Stim no garantiza las mismas muestras entre plataformas o compiladores; se
        # admite dispersión estadística de 4 sigma y la coincidencia literal se exige
        # en Linux, donde corre qec-eval y se generaron las tablas de referencia.
        sigma = math.sqrt(max(1.0, float(doc_errors + point.logical_errors)))
        assert abs(doc_errors - point.logical_errors) <= 4.0 * sigma
        assert math.isclose(point.logical_error_rate, point.logical_errors / point.shots)


@pytest.mark.skipif(
    sys.platform != "linux",
    reason=(
        "Stim no garantiza muestras idénticas entre plataformas; "
        "la referencia literal se generó en Linux (qec-eval)"
    ),
)
def test_p2c_linux_reference_tables_match_docs_literally(
    p2c_reference: dict[str, Any],
) -> None:
    doc = QEC_DOC.read_text(encoding="utf-8")
    assert error_class_results_markdown(p2c_reference["isolated"]) in doc
    assert error_class_results_markdown(p2c_reference["combined"]) in doc


def test_p2c_interpretation_suppression_and_combination(
    p2c_reference: dict[str, Any],
) -> None:
    index = _index_points((*p2c_reference["isolated"], *p2c_reference["combined"]))

    for scenario in ("low_b", "high_b"):
        for active_class in ("reposo", "spam_un_qubit", "dos_qubits"):
            kind = cast(ErrorClassKind, active_class)
            low_d = index[(scenario, kind, 3)]
            high_d = index[(scenario, kind, 7)]
            assert high_d.logical_error_rate < low_d.logical_error_rate
            assert high_d.ci95_high < low_d.ci95_low
            assert low_d.per_cycle_error_rate is not None
            assert high_d.per_cycle_error_rate is not None
            assert high_d.per_cycle_error_rate < low_d.per_cycle_error_rate

    for scenario in ("low_a", "low_b", "low_c"):
        low_d = index[(scenario, "combinado", 3)]
        high_d = index[(scenario, "combinado", 7)]
        assert high_d.logical_error_rate < low_d.logical_error_rate
        assert high_d.ci95_high < low_d.ci95_low
        assert low_d.per_cycle_error_rate is not None
        assert high_d.per_cycle_error_rate is not None
        assert high_d.per_cycle_error_rate < low_d.per_cycle_error_rate

    high_b = [index[("high_b", "combinado", distance)] for distance in (3, 5, 7)]
    assert (
        high_b[0].logical_error_rate < high_b[1].logical_error_rate < high_b[2].logical_error_rate
    )
    assert high_b[0].ci95_high < high_b[1].ci95_low
    assert high_b[1].ci95_high < high_b[2].ci95_low
    eps_b3 = high_b[0].per_cycle_error_rate
    eps_b7 = high_b[2].per_cycle_error_rate
    assert eps_b3 is not None
    assert eps_b7 is not None
    assert abs(eps_b7 - eps_b3) < 0.005
    assert high_b[0].per_cycle_ci95_high is not None
    assert high_b[2].per_cycle_ci95_low is not None
    assert high_b[0].per_cycle_ci95_high >= high_b[2].per_cycle_ci95_low

    high_c3 = index[("high_c", "combinado", 3)]
    high_c7 = index[("high_c", "combinado", 7)]
    assert high_c7.logical_error_rate > high_c3.logical_error_rate
    assert high_c7.ci95_low > high_c3.ci95_high
    assert high_c3.per_cycle_error_rate is not None
    assert high_c7.per_cycle_error_rate is not None
    assert high_c7.per_cycle_error_rate > high_c3.per_cycle_error_rate
    assert high_c3.per_cycle_ci95_high is not None
    assert high_c7.per_cycle_ci95_low is not None
    assert high_c7.per_cycle_ci95_low > high_c3.per_cycle_ci95_high

    high_a3 = index[("high_a", "combinado", 3)]
    high_a7 = index[("high_a", "combinado", 7)]
    assert high_a7.logical_error_rate > high_a3.logical_error_rate
    assert high_a7.ci95_low > high_a3.ci95_high
    assert high_a3.per_cycle_error_rate is not None
    assert high_a7.per_cycle_error_rate is not None
    assert high_a7.per_cycle_error_rate < high_a3.per_cycle_error_rate
    assert high_a3.per_cycle_ci95_low is not None
    assert high_a7.per_cycle_ci95_high is not None
    assert high_a7.per_cycle_ci95_high < high_a3.per_cycle_ci95_low


def test_p2c_seed_reproducibility_and_distinct_samples() -> None:
    scenario = ErrorClassScenario(
        name="seed_b",
        corner="high",
        duration="b",
        duration_s=2.72e-6,
        idle_qubit=54,
        idle_xy=0.02,
        idle_z=0.05,
        spam=0.03,
        one_qubit=0.001,
        two_qubit=0.005,
    )
    circuit = build_error_class_circuit(scenario, "combinado", distance=3, rounds=3)
    s1 = sample_detectors(circuit, shots=512, seed=1003)
    s2 = sample_detectors(circuit, shots=512, seed=1003)
    s3 = sample_detectors(circuit, shots=512, seed=1004)
    assert np.array_equal(s1.detection_events, s2.detection_events)
    assert np.array_equal(s1.observable_flips, s2.observable_flips)
    assert not np.array_equal(s1.detection_events, s3.detection_events)

    a = evaluate_error_class_point(
        scenario, "combinado", distance=3, rounds=3, shots=2_000, seed=1003
    )
    b = evaluate_error_class_point(
        scenario, "combinado", distance=3, rounds=3, shots=2_000, seed=1003
    )
    assert a == b
