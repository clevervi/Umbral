"""Comprobaciones de seguridad y estructura del workflow ``research.yml`` (#54, UMBRAL-0005)."""

from __future__ import annotations

import re
from pathlib import Path

from umbral.core.registry import default_registry

ROOT = Path(__file__).resolve().parents[2]
WORKFLOW = ROOT / ".github" / "workflows" / "research.yml"
TEXT = WORKFLOW.read_text(encoding="utf-8")
CODE = "\n".join(line for line in TEXT.splitlines() if not line.lstrip().startswith("#"))


def test_research_workflow_is_manual_read_only_and_bounded() -> None:
    assert "workflow_dispatch:" in CODE
    assert "pull_request_target" not in CODE
    assert "schedule:" not in CODE
    assert "permissions: {}" in CODE
    assert "contents: read" in CODE
    assert "contents: write" not in CODE
    assert "write-all" not in CODE
    assert "timeout-minutes: 60" in CODE
    assert "retention-days: 14" in CODE
    assert "persist-credentials: false" in CODE
    assert "concurrency:" in CODE


def test_research_workflow_pins_all_actions_by_full_sha() -> None:
    uses_lines = re.findall(r"^\s*-?\s*uses:\s*([^\s#]+)", CODE, flags=re.MULTILINE)
    assert len(uses_lines) == 3
    for ref in uses_lines:
        assert re.fullmatch(r"[^@]+@[0-9a-f]{40}", ref), f"Action sin SHA completo: {ref}"


def test_research_workflow_never_interpolates_inputs_in_run_blocks() -> None:
    """Ninguna expresión ``${{ inputs.* }}`` puede aparecer dentro de un bloque ``run:``."""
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


def test_research_workflow_experiments_match_registry() -> None:
    reg = default_registry()
    for exp_id in ("grover.v1", "shor_order.v1", "discrete_log.v1", "ecdlp_toy.v1"):
        assert f'"{exp_id}"' in CODE
        assert exp_id in reg
