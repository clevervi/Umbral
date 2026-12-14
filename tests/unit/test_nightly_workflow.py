"""Comprobaciones de seguridad y estructura del workflow ``nightly.yml`` (#55, UMBRAL-0005)."""

from __future__ import annotations

import re
from pathlib import Path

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
    assert len(uses_lines) == 3
    for ref in uses_lines:
        assert re.fullmatch(r"[^@]+@[0-9a-f]{40}", ref), f"Action sin SHA completo: {ref}"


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
