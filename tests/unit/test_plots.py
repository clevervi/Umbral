"""Pruebas de gráficos comparativos estáticos SVG con incertidumbre y metadatos (#60)."""

from __future__ import annotations

import json
from pathlib import Path
from xml.etree import ElementTree

import pytest

from umbral.core.contracts import EngineInfo, Result, Verdict
from umbral.core.seeding import seed_tree
from umbral.core.validation import dumps_result
from umbral.reporting import (
    PLOT_SCHEMA,
    ChartMeta,
    ChartSeries,
    DataPoint,
    ParetoPoint,
    build_report,
    pareto_frontier,
    plot_bundle_scaling_svg,
    plot_pareto_svg,
    plot_qec_curve_svg,
    plot_scaling_svg,
)

SVG_NS = "{http://www.w3.org/2000/svg}"


def _parse_svg_metadata(svg_text: str) -> tuple[ElementTree.Element, dict[str, object]]:
    root = ElementTree.fromstring(svg_text)  # noqa: S314 - SVG generado en memoria por el test
    assert root.tag == f"{SVG_NS}svg"
    assert root.attrib.get("role") == "img"
    title = root.find(f"{SVG_NS}title")
    desc = root.find(f"{SVG_NS}desc")
    meta = root.find(f"{SVG_NS}metadata")
    assert title is not None
    assert title.text
    assert desc is not None
    assert desc.text
    assert meta is not None
    assert meta.text
    parsed = json.loads(meta.text)
    assert isinstance(parsed, dict)
    assert parsed["schema"] == PLOT_SCHEMA
    return root, parsed


def test_scaling_svg_has_valid_xml_error_bars_metadata_and_is_deterministic() -> None:
    s_ref = ChartSeries(
        name="reference (statevector)",
        points=(
            DataPoint(x=4, y=0.002, y_low=0.0018, y_high=0.0023, run_id="run-001"),
            DataPoint(x=8, y=0.015, y_low=0.014, y_high=0.017, run_id="run-002"),
            DataPoint(x=12, y=0.180, y_low=0.165, y_high=0.195, run_id="run-003"),
        ),
    )
    s_tn = ChartSeries(
        name="tn (mps)",
        points=(
            DataPoint(x=4, y=0.004, y_low=0.0036, y_high=0.0045, run_id="run-004"),
            DataPoint(x=8, y=0.012, y_low=0.011, y_high=0.013, run_id="run-005"),
            DataPoint(x=12, y=0.040, y_low=0.036, y_high=0.044, run_id="run-006"),
        ),
    )
    meta = ChartMeta(
        title="Tiempo de simulación vs qubits",
        x_label="Qubits",
        y_label="Tiempo (s)",
        result_kind="simulated",
        evidence_class="simulated",
        uncertainty_label="IC 95 % bootstrap",
    )
    svg_a = plot_scaling_svg([s_ref, s_tn], meta, log_y=True)
    svg_b = plot_scaling_svg([s_ref, s_tn], meta, log_y=True)
    assert svg_a == svg_b

    root, payload = _parse_svg_metadata(svg_a)
    assert payload["chart_type"] == "scaling"
    assert payload["result_kind"] == "simulated"
    assert payload["uncertainty"] == "IC 95 % bootstrap"
    assert payload["run_ids"] == ["run-001", "run-002", "run-003", "run-004", "run-005", "run-006"]

    error_bars = [
        el for el in root.iter(f"{SVG_NS}line") if el.attrib.get("class") == "error-bar"
    ]
    assert len(error_bars) == 6
    assert "<script" not in svg_a.lower()


def test_pareto_frontier_and_svg_include_2d_error_bars() -> None:
    pts = (
        ParetoPoint(0.10, 0.09, 0.11, 50.0, 48.0, 52.0, "reference", "run-p1"),
        ParetoPoint(0.25, 0.22, 0.28, 20.0, 18.0, 22.0, "tn-mps", "run-p2"),
        ParetoPoint(0.30, 0.27, 0.33, 60.0, 56.0, 64.0, "dominated", "run-p3"),
    )
    front = pareto_frontier(pts, x_direction="min", y_direction="min")
    assert [p.label for p in front] == ["reference", "tn-mps"]

    meta = ChartMeta(
        title="Frente de Pareto tiempo vs memoria",
        x_label="Tiempo mediana (s)",
        y_label="RSS pico (MiB)",
        result_kind="simulated",
        evidence_class="simulated",
        uncertainty_label="mediana +/- IQR/2",
    )
    svg = plot_pareto_svg(pts, meta)
    root, payload = _parse_svg_metadata(svg)
    assert payload["chart_type"] == "pareto"
    assert payload["run_ids"] == ["run-p1", "run-p2", "run-p3"]

    error_bars = [
        el for el in root.iter(f"{SVG_NS}line") if el.attrib.get("class") == "error-bar"
    ]
    # 2 barras (X e Y) por cada uno de los 3 puntos = 6.
    assert len(error_bars) == 6
    polylines = [
        el for el in root.iter(f"{SVG_NS}polyline") if el.attrib.get("class") == "pareto-frontier"
    ]
    assert len(polylines) == 1


def test_qec_curve_svg_log_log_with_confidence_intervals() -> None:
    d3 = ChartSeries(
        name="d=3",
        points=(
            DataPoint(x=1e-3, y=1.2e-4, y_low=8e-5, y_high=1.7e-4, run_id="qec-1"),
            DataPoint(x=3e-3, y=1.1e-3, y_low=9e-4, y_high=1.3e-3, run_id="qec-2"),
        ),
    )
    d5 = ChartSeries(
        name="d=5",
        points=(
            DataPoint(x=1e-3, y=1.5e-5, y_low=8e-6, y_high=2.5e-5, run_id="qec-3"),
            DataPoint(x=3e-3, y=3.0e-4, y_low=2.4e-4, y_high=3.8e-4, run_id="qec-4"),
        ),
    )
    meta = ChartMeta(
        title="Curva QEC código de superficie",
        x_label="Tasa de error físico p",
        y_label="Tasa de error lógico p_L",
        result_kind="theoretical",
        evidence_class="estimated",
        uncertainty_label="IC Wilson 95 %",
    )
    svg = plot_qec_curve_svg([d3, d5], meta, log_x=True, log_y=True)
    root, payload = _parse_svg_metadata(svg)
    assert payload["chart_type"] == "qec_curve"
    assert payload["result_kind"] == "theoretical"
    assert payload["evidence_class"] == "estimated"
    error_bars = [
        el for el in root.iter(f"{SVG_NS}line") if el.attrib.get("class") == "error-bar"
    ]
    assert len(error_bars) == 4


def test_plot_bundle_scaling_svg_filters_by_kind_and_traces_runs(tmp_path: Path) -> None:
    for idx, nq in enumerate((2, 4), start=1):
        res = Result(
            run_id=f"01950000-0000-7000-8000-{idx:012d}",
            experiment_id="grover.v1",
            result_kind="simulated",
            evidence_class="simulated",
            params={"num_qubits": nq, "marked": [1]},
            seeds=seed_tree(0, "grover.v1", {"num_qubits": nq, "marked": [1]}, 2),
            environment={"git": {"sha": "abc12345"}},
            engine=EngineInfo("reference", "0.1.0", "statevector", "complex128"),
            selection_reason=None,
            metrics=({"wall_s": 0.01 * nq}, {"wall_s": 0.011 * nq}),
            summary={
                "num_qubits": float(nq),
                "wall_s_median": 0.0105 * nq,
                "wall_s_iqr": 0.001 * nq,
                "peak_rss_bytes_median": 32_000_000.0,
                "peak_rss_bytes_iqr": 500_000.0,
            },
            verdict=Verdict("pass", "ok"),
        )
        (tmp_path / f"r{idx}.result.json").write_text(dumps_result(res), encoding="utf-8")

    bundle = build_report([tmp_path], title="Escalado Grover")
    svg = plot_bundle_scaling_svg(bundle, metric="wall_s", result_kind="simulated")
    _, payload = _parse_svg_metadata(svg)
    assert len(payload["run_ids"]) == 2  # type: ignore[arg-type]
    assert payload["result_kind"] == "simulated"

    with pytest.raises(ValueError, match=r"sin filas"):
        plot_bundle_scaling_svg(bundle, metric="wall_s", result_kind="hardware")


def test_plot_validation_rejects_invalid_uncertainty_or_log_zero() -> None:
    with pytest.raises(ValueError, match=r"incertidumbre inválida"):
        DataPoint(x=1.0, y=2.0, y_low=3.0, y_high=4.0, run_id="r1")
    with pytest.raises(ValueError, match=r"run_id"):
        DataPoint(x=1.0, y=2.0, y_low=1.0, y_high=3.0, run_id=" ")
    with pytest.raises(ValueError, match=r"uncertainty_label"):
        ChartMeta("T", "X", "Y", "simulated", "simulated", "")
    with pytest.raises(ValueError, match=r"escala logarítmica"):
        plot_scaling_svg(
            [ChartSeries("s", (DataPoint(1.0, 0.0, 0.0, 1.0, "r1"),))],
            ChartMeta("T", "X", "Y", "simulated", "simulated", "IQR"),
            log_y=True,
        )
