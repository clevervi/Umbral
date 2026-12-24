"""Tests unitarios de ``umbral.research.qec`` sin dependencias externas (#42)."""

from __future__ import annotations

import math
import xml.etree.ElementTree as ET

import pytest

from umbral.research.qec import (
    NOISE_MODEL_DESCRIPTION,
    QEC_SWEEP_SCHEMA,
    CircuitNoiseModel,
    QecPointResult,
    QecSweepReport,
    find_crossing_brackets,
    per_round_error_rate,
    render_qec_markdown,
    render_qec_svg,
    wilson_ci,
)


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
