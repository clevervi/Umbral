"""Tests unitarios de ``umbral.research.qec`` sin dependencias externas (#42, #140)."""

from __future__ import annotations

import copy
import json
import math
import xml.etree.ElementTree as ET
from dataclasses import replace
from pathlib import Path
from typing import Any, cast

import pytest

from umbral.research.qec import (
    NOISE_MODEL_DESCRIPTION,
    P2C_BASE_SEED,
    P2C_DISTANCES,
    P2C_EVIDENCE,
    P2C_SHOTS,
    QEC_SWEEP_SCHEMA,
    CircuitNoiseModel,
    ErrorClassCorner,
    ErrorClassDuration,
    ErrorClassKind,
    ErrorClassPoint,
    ErrorClassScenario,
    QecPointResult,
    QecSweepReport,
    build_error_class_circuit,
    error_class_results_markdown,
    error_class_scenarios,
    error_class_scenarios_markdown,
    evaluate_error_class_point,
    find_crossing_brackets,
    per_round_error_rate,
    render_qec_markdown,
    render_qec_svg,
    wilson_ci,
)

ROOT = Path(__file__).resolve().parents[2]
RESEARCH = ROOT / "docs" / "research"
QEC_DOC = RESEARCH / "qec-stim-pymatching.md"
RUN_FILE = "hardware-runs/hardware-run-01a263c6-5dd3-7470-b48e-7f4a01393b9a.json"
PREDICTION_FILE = "noise-predictions/noise-prediction-01a263a9-6970-722b-a322-74f4b44626d9.json"


@pytest.fixture(scope="module")
def p2c_prediction() -> dict[str, Any]:
    text = (RESEARCH / PREDICTION_FILE).read_text(encoding="utf-8")
    return cast(dict[str, Any], json.loads(text))


@pytest.fixture(scope="module")
def p2c_run() -> dict[str, Any]:
    text = (RESEARCH / RUN_FILE).read_text(encoding="utf-8")
    return cast(dict[str, Any], json.loads(text))


def _p2c_scenario(**overrides: Any) -> ErrorClassScenario:
    values: dict[str, Any] = {
        "name": "test_b",
        "corner": "low",
        "duration": "b",
        "duration_s": 2.72e-6,
        "idle_qubit": 53,
        "idle_xy": 0.001,
        "idle_z": 0.002,
        "spam": 0.004,
        "one_qubit": 0.0002,
        "two_qubit": 0.001,
    }
    values.update(overrides)
    return ErrorClassScenario(**values)


def _pt(
    distance: int,
    p: float,
    errors: int,
    shots: int = 10_000,
    code: str = "surface_rotated_memory_z",
) -> QecPointResult:
    p_l = errors / shots
    lo, hi = wilson_ci(errors, shots)
    eps = per_round_error_rate(p_l, distance)
    eps_lo = per_round_error_rate(lo, distance)
    eps_hi = per_round_error_rate(hi, distance)
    return QecPointResult(
        code=code,  # type: ignore[arg-type]
        distance=distance,
        rounds=distance,
        physical_error_rate=p,
        shots=shots,
        seed=0,
        num_detectors=distance * distance,
        num_observables=1,
        logical_errors=errors,
        logical_error_rate=p_l,
        ci95_low=lo,
        ci95_high=hi,
        per_round_error_rate=eps,
        per_round_ci95_low=eps_lo,
        per_round_ci95_high=eps_hi,
    )


def test_wilson_ci_handles_edges_and_guards() -> None:
    lo0, hi0 = wilson_ci(0, 10_000)
    assert lo0 == 0.0
    assert 0.0 < hi0 < 0.001

    lo1, hi1 = wilson_ci(100, 100)
    assert 0.9 < lo1 < 1.0
    assert hi1 == 1.0

    lo_mid, hi_mid = wilson_ci(50, 1000)
    assert lo_mid < 0.05 < hi_mid

    with pytest.raises(ValueError, match="trials"):
        wilson_ci(0, 0)
    with pytest.raises(ValueError, match="successes"):
        wilson_ci(11, 10)
    with pytest.raises(ValueError, match="z"):
        wilson_ci(1, 10, z=0.0)


def test_per_round_error_rate_and_noise_model_validation() -> None:
    assert per_round_error_rate(0.0, 5) == 0.0
    assert per_round_error_rate(0.5, 5) is None
    assert per_round_error_rate(0.8, 5) is None
    eps = per_round_error_rate(0.1, 3)
    assert eps is not None
    reconstructed = 0.5 * (1.0 - (1.0 - 2.0 * eps) ** 3)
    assert math.isclose(reconstructed, 0.1, rel_tol=1e-12)

    m = CircuitNoiseModel(p=0.005)
    kw = m.stim_kwargs()
    assert len(kw) == 4
    assert all(v == 0.005 for v in kw.values())

    with pytest.raises(ValueError, match="p debe estar"):
        CircuitNoiseModel(p=-0.01)
    with pytest.raises(ValueError, match="p debe estar"):
        CircuitNoiseModel(p=0.6)


def test_find_crossing_brackets_detects_disjoint_crossing() -> None:
    pts = (
        _pt(3, 0.004, 1500),
        _pt(5, 0.004, 800),
        _pt(3, 0.012, 2600),
        _pt(5, 0.012, 3400),
    )
    crosses = find_crossing_brackets(pts, code="surface_rotated_memory_z")
    assert len(crosses) == 1
    c = crosses[0]
    assert c.low_distance == 3
    assert c.high_distance == 5
    assert c.p_low == 0.004
    assert c.p_high == 0.012
    assert c.ci_separated is True


def test_render_svg_and_markdown_preserve_provenance() -> None:
    pts = (
        _pt(3, 0.004, 1000),
        _pt(5, 0.004, 500),
        _pt(3, 0.012, 2500),
        _pt(5, 0.012, 3200),
    )
    svg = render_qec_svg(
        pts,
        code="surface_rotated_memory_z",
        title="Surface code test",
        run_id="qec-unit-test",
    )
    root = ET.fromstring(svg)  # noqa: S314 - SVG generado localmente por la propia función
    assert root.tag.endswith("svg")
    assert "qec-unit-test" in svg
    assert "simulated" in svg
    assert "IC Wilson 95 %" in svg

    crosses = find_crossing_brackets(pts, code="surface_rotated_memory_z")
    report = QecSweepReport(
        schema=QEC_SWEEP_SCHEMA,
        collected_at_utc="2026-12-20T00:00:00+00:00",
        python_version="3.12.0",
        platform_info={"cpu": "TestCPU", "vcpu": "4", "arch": "x86_64"},
        library_versions={"stim": "1.16.0", "pymatching": "2.4.0"},
        noise_model_description=NOISE_MODEL_DESCRIPTION,
        points=pts,
        crossings=crosses,
    )
    md = render_qec_markdown(report)
    assert "stim==1.16.0" in md
    assert "pymatching==2.4.0" in md
    assert "p in [0.0040, 0.0120]" in md
    assert "simulated" in md


def test_find_crossing_brackets_handles_exact_tie_and_onesided_ci() -> None:
    pts_tie = (
        _pt(3, 0.004, 1500),
        _pt(5, 0.004, 900),
        _pt(3, 0.008, 2000),
        _pt(5, 0.008, 2000),
        _pt(3, 0.012, 2600),
        _pt(5, 0.012, 3300),
    )
    crosses_tie = find_crossing_brackets(pts_tie, code="surface_rotated_memory_z")
    assert len(crosses_tie) == 1
    assert crosses_tie[0].p_low == 0.004
    assert crosses_tie[0].p_high == 0.012
    assert crosses_tie[0].ci_separated is True

    # Separación solo en p_low (disjuntos) y solapamiento en p_high.
    pts_one = (
        _pt(3, 0.006, 1154, shots=50_000),
        _pt(5, 0.006, 992, shots=50_000),
        _pt(3, 0.008, 2517, shots=50_000),
        _pt(5, 0.008, 2659, shots=50_000),
    )
    crosses_one = find_crossing_brackets(pts_one, code="surface_rotated_memory_z")
    assert len(crosses_one) == 1
    assert crosses_one[0].ci_separated_low is True
    assert crosses_one[0].ci_separated_high is False
    assert crosses_one[0].ci_separated is False


def test_render_qec_svg_per_round_low_count_does_not_fail() -> None:
    pts = (
        _pt(7, 0.005, 3, shots=50_000, code="repetition_memory"),
        _pt(7, 0.010, 10, shots=50_000, code="repetition_memory"),
    )
    svg = render_qec_svg(
        pts,
        code="repetition_memory",
        title="Repetition per-round low-count",
        run_id="qec-low-count",
        metric="per_round_error_rate",
    )
    root = ET.fromstring(svg)  # noqa: S314 - SVG generado localmente en memoria
    assert root.tag.endswith("svg")
    assert "qec-low-count" in svg


def test_render_qec_svg_keeps_zero_error_distance_as_upper_bound() -> None:
    # Bajo umbral, la distancia mayor puede no registrar ningún error lógico: no debe desaparecer.
    pts = (
        _pt(3, 0.002, 2, shots=5_000, code="repetition_memory"),
        _pt(3, 0.005, 8, shots=5_000, code="repetition_memory"),
        _pt(7, 0.002, 0, shots=5_000, code="repetition_memory"),
        _pt(7, 0.005, 0, shots=5_000, code="repetition_memory"),
    )
    svg = render_qec_svg(
        pts,
        code="repetition_memory",
        title="Repetition zero errors",
        run_id="qec-zero-errors",
    )
    root = ET.fromstring(svg)  # noqa: S314 - SVG generado localmente en memoria
    assert root.tag.endswith("svg")
    assert "d = 7" in svg
    assert "0 errores" in svg
    assert "cota superior" in svg
    # d = 3 no tiene puntos con 0 errores: su leyenda no lleva la nota.
    assert ">d = 3<" in svg


def test_render_qec_svg_all_zero_errors_still_raises() -> None:
    pts = (_pt(3, 0.0, 0, code="repetition_memory"),)
    with pytest.raises(ValueError, match="sin puntos"):
        render_qec_svg(pts, code="repetition_memory", title="t", run_id="r")


def test_p2c_scenarios_reference_values_and_docs_table(
    p2c_prediction: dict[str, Any], p2c_run: dict[str, Any]
) -> None:
    scenarios = error_class_scenarios(p2c_prediction, p2c_run)
    assert tuple(s.name for s in scenarios) == (
        "low_a",
        "high_a",
        "low_b",
        "high_b",
        "low_c",
        "high_c",
    )
    by_name = {s.name: s for s in scenarios}
    expected_idle = {
        "low_a": (53, 1.884e-6, 0.0013775394298038675, 0.00153334645487028),
        "high_a": (54, 1.884e-6, 0.012439897446929566, 0.03739570264129233),
        "low_b": (53, 2.72e-6, 0.0019863704105953597, 0.002210748287155608),
        "high_b": (54, 2.72e-6, 0.01775979198377348, 0.05256800449508825),
        "low_c": (53, 4.604e-6, 0.0033529646261480635, 0.0037306052891298825),
        "high_c": (54, 4.604e-6, 0.029315969466875272, 0.08383777121939552),
    }
    for name, (qubit, duration, xy, z) in expected_idle.items():
        scenario = by_name[name]
        assert scenario.idle_qubit == qubit
        assert scenario.duration_s == pytest.approx(duration, rel=1e-12)
        assert scenario.idle_xy == pytest.approx(xy, rel=1e-12)
        assert scenario.idle_z == pytest.approx(z, rel=1e-12)
    for duration in ("a", "b", "c"):
        low = by_name[f"low_{duration}"]
        high = by_name[f"high_{duration}"]
        assert low.spam == pytest.approx(0.0042724609375, rel=1e-12)
        assert low.one_qubit == pytest.approx(0.00022998214713367793, rel=1e-12)
        assert low.two_qubit == pytest.approx(0.0016112326735971683, rel=1e-12)
        assert high.spam == pytest.approx(0.0281982421875, rel=1e-12)
        assert high.one_qubit == pytest.approx(0.0013159849693839699, rel=1e-12)
        assert high.two_qubit == pytest.approx(0.005315521905834356, rel=1e-12)
        assert low.idle_xy <= high.idle_xy
        assert low.idle_z <= high.idle_z
        assert low.spam <= high.spam
        assert low.one_qubit <= high.one_qubit
        assert low.two_qubit <= high.two_qubit

    assert P2C_EVIDENCE == "simulated"
    assert P2C_DISTANCES == (3, 5, 7)
    assert P2C_SHOTS == 50_000
    assert P2C_BASE_SEED == 1000
    assert error_class_scenarios_markdown(scenarios) in QEC_DOC.read_text(encoding="utf-8")


def test_p2c_scenario_and_input_validation(
    p2c_prediction: dict[str, Any], p2c_run: dict[str, Any]
) -> None:
    base = _p2c_scenario()
    with pytest.raises(ValueError, match="corner"):
        replace(base, corner=cast(ErrorClassCorner, "medio"))
    with pytest.raises(ValueError, match="duration"):
        replace(base, duration=cast(ErrorClassDuration, "d"))
    with pytest.raises(ValueError, match="finitas"):
        replace(base, duration_s=float("nan"))
    with pytest.raises(ValueError, match="duration_s"):
        replace(base, duration_s=0.0)
    with pytest.raises(ValueError, match=">= 0"):
        replace(base, idle_xy=-0.1)
    with pytest.raises(ValueError, match="p_X"):
        replace(base, idle_xy=0.3, idle_z=0.5)
    with pytest.raises(ValueError, match="<= 1"):
        replace(base, spam=1.1)

    with pytest.raises(ValueError, match="distance"):
        build_error_class_circuit(base, "combinado", distance=2, rounds=1)
    with pytest.raises(ValueError, match="rounds"):
        build_error_class_circuit(base, "combinado", distance=3, rounds=0)
    with pytest.raises(ValueError, match="clase de error"):
        build_error_class_circuit(base, cast(ErrorClassKind, "otra"), distance=3, rounds=3)
    with pytest.raises(ValueError, match="shots"):
        evaluate_error_class_point(base, "combinado", distance=3, rounds=3, shots=0, seed=1)

    bad = copy.deepcopy(p2c_run)
    bad["circuits"] = []
    with pytest.raises(ValueError, match="layout"):
        error_class_scenarios(p2c_prediction, bad)
    bad = copy.deepcopy(p2c_run)
    del bad["calibration"]["qubits"]["53"]["readout_error"]
    with pytest.raises(ValueError, match="readout_error q53"):
        error_class_scenarios(p2c_prediction, bad)
    bad = copy.deepcopy(p2c_run)
    bad["calibration"]["qubits"]["53"]["t2_s"] = 3.0 * bad["calibration"]["qubits"]["53"]["t1_s"]
    with pytest.raises(ValueError, match="T2"):
        error_class_scenarios(p2c_prediction, bad)
    bad = copy.deepcopy(p2c_run)
    bad["calibration"]["two_qubit_gate_errors"] = {}
    with pytest.raises(ValueError, match="faltan errores cz"):
        error_class_scenarios(p2c_prediction, bad)


def test_p2c_results_markdown_formats_and_evidence() -> None:
    base = ErrorClassPoint(
        scenario="high_b",
        active_class="combinado",
        distance=3,
        rounds=3,
        shots=50_000,
        seed=1003,
        logical_errors=1234,
        logical_error_rate=1234 / 50_000,
        ci95_low=0.01,
        ci95_high=0.03,
        per_cycle_error_rate=None,
        per_cycle_ci95_low=None,
        per_cycle_ci95_high=None,
    )
    assert base.evidence == "simulated"
    labels = {
        "reposo": "Reposo (clase 0)",
        "spam_un_qubit": "SPAM + H (clase 1)",
        "dos_qubits": "CZ (clase 2)",
        "combinado": "Combinado (0+1+2)",
    }
    points = tuple(replace(base, active_class=cast(ErrorClassKind, kind)) for kind in labels)
    md = error_class_results_markdown(points)
    for label in labels.values():
        assert label in md
    assert "1234 / 50 000" in md
    assert "0,02468 [0,01000, 0,03000]" in md
    assert md.count("n/a (>= 0,5)") == len(points)
    assert "1003" in md
    assert "0,89" not in md
    assert "0,21" not in md
