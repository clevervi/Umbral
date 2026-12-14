"""Comprobaciones de seguridad y estructura del workflow ``nightly.yml`` (#55, UMBRAL-0005)."""

from __future__ import annotations

import json
import re
from pathlib import Path

from umbral.core.config import validate_parameters
from umbral.core.registry import default_registry

ROOT = Path(__file__).resolve().parents[2]
WORKFLOW = ROOT / ".github" / "workflows" / "nightly.yml"
TEXT = WORKFLOW.read_text(encoding="utf-8")
CODE = "\n".join(line for line in TEXT.splitlines() if not line.lstrip().startswith("#"))


def test_nightly_workflow_schedule_recovery_permissions_and_bounds() -> None:
    assert "schedule:" in CODE
    assert 'cron: "23 4 * * *"' in CODE
    assert "workflow_dispatch:" in CODE
    assert "pull_request_target" not in CODE
    assert "permissions: {}" in CODE
    assert "contents: read" in CODE
    assert "contents: write" not in CODE
    assert "write-all" not in CODE
    assert "timeout-minutes: 30" in CODE
    assert "retention-days: 14" in CODE
    assert "persist-credentials: false" in CODE
    assert "concurrency:" in CODE


def test_nightly_workflow_pins_all_actions_by_full_sha() -> None:
    uses_lines = re.findall(r"^\s*-?\s*uses:\s*([^\s#]+)", CODE, flags=re.MULTILINE)
    external = [ref for ref in uses_lines if not ref.startswith("$/.github/workflows/")]
    local = [ref for ref in uses_lines if ref.startswith("$/.github/workflows/")]
    assert len(external) == 3
    assert local == ["$/.github/workflows/report-regression.yml"]
    for ref in external:
        assert re.fullmatch(r"[^@]+@[0-9a-f]{40}", ref), f"Action sin SHA completo: {ref}"

    nightly_part, report_part = CODE.split("\n  report-regression:\n", maxsplit=1)
    assert "issues: write" not in nightly_part
    assert "issues: write" in report_part


def test_nightly_workflow_never_interpolates_inputs_in_run_blocks() -> None:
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


def test_nightly_workflow_inline_params_validate_against_schemas() -> None:
    """Los --params explícitos de nightly.yml deben pasar validate_parameters."""
    reg = default_registry()
    matches = re.findall(r"umbral bench (\S+) \\\n\s+--params '([^']+)'", CODE)
    assert len(matches) == 2
    for exp_id, raw_json in matches:
        exp = reg.get(exp_id)
        validated = validate_parameters(exp, json.loads(raw_json))
        assert validated
