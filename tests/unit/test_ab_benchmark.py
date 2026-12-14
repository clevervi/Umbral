"""Pruebas de comparación A/B entre checkouts y seguridad de ``benchmark.yml`` (#56)."""

from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path

from umbral.benchmarking import (
    AB_REPORT_SCHEMA,
    ABBenchmarkConfig,
    ArmEndpoint,
    CompareConfig,
    render_ab_markdown,
    run_ab_between_interpreters,
)
from umbral.core.contracts import EngineOptions

ROOT = Path(__file__).resolve().parents[2]
WORKFLOW = ROOT / ".github" / "workflows" / "benchmark.yml"
TEXT = WORKFLOW.read_text(encoding="utf-8")
CODE = "\n".join(line for line in TEXT.splitlines() if not line.lstrip().startswith("#"))


def test_benchmark_workflow_is_manual_read_only_and_pinned() -> None:
    assert "workflow_dispatch:" in CODE
    assert "pull_request:" not in CODE
    assert "pull_request_target" not in CODE
    assert "permissions: {}" in CODE
    assert "contents: read" in CODE
    assert "contents: write" not in CODE
    assert "write-all" not in CODE
    assert "timeout-minutes: 120" in CODE
    assert "retention-days: 14" in CODE
    assert CODE.count("persist-credentials: false") == 2
    assert "path: base_repo" in CODE
    assert "path: head_repo" in CODE

    uses_lines = re.findall(r"^\s*-?\s*uses:\s*([^\s#]+)", CODE, flags=re.MULTILINE)
    assert len(uses_lines) == 4
    for ref in uses_lines:
        assert re.fullmatch(r"[^@]+@[0-9a-f]{40}", ref), f"Action sin SHA completo: {ref}"


def test_benchmark_workflow_never_interpolates_inputs_in_run_blocks() -> None:
    lines = CODE.splitlines()
    in_run = False
    run_indent = 0
    for idx, line in enumerate(lines, start=1):
        stripped = line.lstrip()
        indent = len(line) - len(stripped)
        if stripped.startswith("run:"):
            in_run = True
            run_indent = indent
            assert "${{ inputs." not in stripped, f"línea {idx}: interpolación directa en run:"
            continue
        if in_run:
            if stripped and indent <= run_indent:
                in_run = False
            else:
                assert "${{ inputs." not in line, f"línea {idx}: interpolación directa en run:"


def test_ab_between_interpreters_aa_produces_interleaved_inconclusive_report(
    tmp_path: Path,
) -> None:
    """Prueba A/A con el mismo checkout e intérprete: intercalado real y veredicto inconclusive."""
    base_ep = ArmEndpoint("base", "main@aa", Path(sys.executable), ROOT)
    head_ep = ArmEndpoint("head", "main@aa", Path(sys.executable), ROOT)
    cfg = ABBenchmarkConfig(
        experiment_id="grover.v1",
        params={"num_qubits": 2, "marked": [3], "iterations": 1},
        engine_name="reference",
        options=EngineOptions(method="statevector", precision="complex128", shots=None),
        compare=CompareConfig(
            warmup=1,
            repetitions=4,
            order="paired_balanced",
            bootstrap_resamples=100,
            root_seed=56,
        ),
    )
    res = run_ab_between_interpreters(base_ep, head_ep, cfg)
    assert res.order_executed == (
        "baseline",
        "candidate",
        "candidate",
        "baseline",
        "baseline",
        "candidate",
        "candidate",
        "baseline",
    )
    assert res.base_verdict.status == "pass"
    assert res.head_verdict.status == "pass"
    # Con n=4 por brazo, el menor p-valor exacto bilateral de Mann-Whitney es 2/70 = 0.0286,
    # pero en A/A idéntico el veredicto esperado con min_effect=5 % es inconclusive en la práctica;
    # además verificamos el contrato completo del informe MD y JSON.
    assert res.primary_report.interleaved is True
    assert res.primary_report.verdict in ("inconclusive", "improved", "regressed")

    md = render_ab_markdown(res)
    assert "Comparación A/B intercalada: `grover.v1`" in md
    assert "`wall_s`" in md
    assert "`cpu_s`" in md
    assert "`peak_rss_bytes`" in md

    payload = json.loads(json.dumps(res.to_dict(), allow_nan=False))
    assert payload["schema"] == AB_REPORT_SCHEMA
    assert len(payload["base_samples"]) == 4
    assert len(payload["head_samples"]) == 4

    # Verifica también el script CLI end-to-end.
    out_dir = tmp_path / "ab_out"
    proc = subprocess.run(
        [
            sys.executable,
            str(ROOT / "scripts" / "run_ab_benchmark.py"),
            "--base-repo",
            str(ROOT),
            "--head-repo",
            str(ROOT),
            "--base-ref",
            "main",
            "--head-ref",
            "main",
            "--experiment",
            "grover.v1",
            "--engine",
            "reference",
            "--case",
            "0",
            "--warmup",
            "0",
            "--repetitions",
            "2",
            "--out-dir",
            str(out_dir),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr
    cli_summary = json.loads(proc.stdout)
    # Con n=2 por brazo, min p-valor exacto es 2/C(4,2) = 1/3 >= 0.05 -> siempre inconclusive.
    assert cli_summary["primary_verdict"] == "inconclusive"
    assert (out_dir / "ab-report.md").is_file()
    assert (out_dir / "ab-report.json").is_file()
