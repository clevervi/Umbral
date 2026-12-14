"""Pruebas del dashboard HTML estático, link checker y workflow ``report.yml`` (#61)."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from umbral.core.contracts import EngineInfo, Result, Verdict
from umbral.core.seeding import seed_tree
from umbral.core.validation import dumps_result
from umbral.reporting import (
    MAX_SITE_BYTES,
    build_dashboard,
    build_report,
    check_site_links,
)

ROOT = Path(__file__).resolve().parents[2]
WORKFLOW = ROOT / ".github" / "workflows" / "report.yml"
TEXT = WORKFLOW.read_text(encoding="utf-8")
CODE = "\n".join(line for line in TEXT.splitlines() if not line.lstrip().startswith("#"))


def _write_sim_result(path: Path, suffix: int, num_qubits: int) -> str:
    run_id = f"01950000-0000-7000-8000-{suffix:012d}"
    res = Result(
        run_id=run_id,
        experiment_id="grover.v1",
        result_kind="simulated",
        evidence_class="simulated",
        params={"num_qubits": num_qubits, "marked": [1]},
        seeds=seed_tree(0, "grover.v1", {"num_qubits": num_qubits, "marked": [1]}, 2),
        environment={"git": {"sha": "abc123456789"}},
        engine=EngineInfo("reference", "0.1.0", "statevector", "complex128"),
        selection_reason="regla por defecto",
        metrics=({"wall_s": 0.01 * num_qubits}, {"wall_s": 0.012 * num_qubits}),
        summary={
            "num_qubits": float(num_qubits),
            "repetitions": 2.0,
            "wall_s_median": 0.011 * num_qubits,
            "wall_s_iqr": 0.002 * num_qubits,
            "peak_rss_bytes_median": 36_000_000.0,
            "peak_rss_bytes_iqr": 500_000.0,
        },
        verdict=Verdict("pass", "ok"),
    )
    path.write_text(dumps_result(res), encoding="utf-8")
    return run_id


def test_build_dashboard_with_real_hardware_runs_passes_link_checker(tmp_path: Path) -> None:
    inputs = tmp_path / "inputs"
    inputs.mkdir()
    sim1 = _write_sim_result(inputs / "s1.result.json", 1, 2)
    sim2 = _write_sim_result(inputs / "s2.result.json", 2, 4)
    hw_dir = ROOT / "docs" / "research" / "hardware-runs"

    bundle = build_report([hw_dir, inputs], title="UMBRAL — Dashboard Test")
    site_dir = tmp_path / "_site"
    built = build_dashboard(bundle, site_dir)

    assert built.index_html.is_file()
    assert (site_dir / ".nojekyll").is_file()
    assert (site_dir / "data" / "report.md").is_file()
    assert (site_dir / "data" / "report.csv").is_file()
    assert (site_dir / "data" / "report.json").is_file()
    assert len(built.plots) == 2
    assert built.total_bytes < MAX_SITE_BYTES

    html = built.index_html.read_text(encoding="utf-8")
    assert "<script" not in html.lower()
    assert sim1 in html
    assert sim2 in html
    assert "Resultados de hardware físico" in html
    assert "Resultados simulados" in html
    assert "plots/scaling-wall_s.svg" in html

    # Link checker sobre el sitio generado: cero enlaces rotos.
    assert check_site_links(site_dir) == []

    # Verifica que el link checker detecta un enlace roto si se elimina un destino.
    (site_dir / "data" / "report.csv").unlink()
    broken = check_site_links(site_dir)
    assert any("data/report.csv" in err for err in broken)


def test_build_dashboard_enforces_size_limit(tmp_path: Path) -> None:
    inputs = tmp_path / "inputs"
    inputs.mkdir()
    _write_sim_result(inputs / "s1.result.json", 1, 2)
    bundle = build_report([inputs])
    with pytest.raises(ValueError, match=r"límite de tamaño"):
        build_dashboard(bundle, tmp_path / "tiny", max_site_bytes=100)


def test_report_workflow_security_and_scoped_pages_permissions() -> None:
    assert "schedule:" in CODE
    assert "workflow_dispatch:" in CODE
    assert "pull_request_target" not in CODE
    assert "permissions: {}" in CODE
    assert "contents: read" in CODE
    assert "contents: write" not in CODE
    assert "write-all" not in CODE
    assert "pages: write" in CODE
    assert "id-token: write" in CODE
    assert "persist-credentials: false" in CODE
    assert "concurrency:" in CODE
    assert "environment:" in CODE
    assert "name: github-pages" in CODE

    # pages: write solo puede aparecer en el job deploy, nunca en build.
    build_part, deploy_part = CODE.split("\n  deploy:\n", maxsplit=1)
    assert "pages: write" not in build_part
    assert "id-token: write" not in build_part
    assert "pages: write" in deploy_part
    assert "id-token: write" in deploy_part

    uses_lines = re.findall(r"^\s*-?\s*uses:\s*([^\s#]+)", CODE, flags=re.MULTILINE)
    assert len(uses_lines) == 5
    for ref in uses_lines:
        assert re.fullmatch(r"[^@]+@[0-9a-f]{40}", ref), f"Action sin SHA completo: {ref}"
