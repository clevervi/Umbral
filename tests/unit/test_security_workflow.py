"""Comprobaciones estructurales de ``.github/workflows/security.yml`` (#22).

Analiza el YAML como texto (sin dependencia de PyYAML) para verificar las garantías de
UMBRAL-0005 y #22; ``actionlint`` y ``zizmor`` lo auditan además en CI.
"""

from __future__ import annotations

import re
from pathlib import Path

WORKFLOW = Path(__file__).resolve().parents[2] / ".github" / "workflows" / "security.yml"
TEXT = WORKFLOW.read_text(encoding="utf-8")
LINES = TEXT.splitlines()
CODE = "\n".join(line for line in LINES if not line.lstrip().startswith("#"))

EXPECTED_JOBS = ("dependency-review", "codeql", "pip-audit", "workflow-audit")


def _job_block(name: str) -> str:
    jobs_section = TEXT.split("\njobs:\n", 1)[1]
    marker = f"\n  {name}:\n"
    start = (
        jobs_section.split(marker, 1)[1]
        if marker in jobs_section
        else jobs_section.split(f"  {name}:\n", 1)[1]
    )
    match = re.search(r"\n  [a-z0-9-]+:\n", start)
    return start if match is None else start[: match.start()]


def test_triggers_never_use_pull_request_target() -> None:
    on_block = TEXT.split("\non:\n", 1)[1].split("\npermissions:", 1)[0]
    triggers = re.findall(r"^  (\w+):", on_block, flags=re.MULTILINE)
    assert triggers == ["pull_request", "push", "schedule", "workflow_dispatch"]
    assert "pull_request_target" not in CODE
    assert "workflow_run" not in CODE


def test_workflow_permissions_empty_and_each_job_minimal() -> None:
    assert "\npermissions: {}\n" in TEXT
    assert "write-all" not in CODE
    for job in EXPECTED_JOBS:
        block = _job_block(job)
        assert "    permissions:\n" in block, job
        assert "    timeout-minutes:" in block, job
        assert "      contents: read" in block, job
        if job == "codeql":
            assert "      security-events: write" in block
            assert "      actions: read" in block
        else:
            code_only = "\n".join(
                line for line in block.splitlines() if not line.lstrip().startswith("#")
            )
            assert ": write" not in code_only, job


def test_all_actions_pinned_by_full_sha_and_checkout_no_persist_credentials() -> None:
    uses_lines = [line.strip() for line in LINES if re.match(r"^\s*-?\s*uses:\s+", line)]
    assert uses_lines
    sha_pattern = re.compile(r"uses:\s+[A-Za-z0-9_.-]+/[A-Za-z0-9_./-]+@[0-9a-f]{40}(\s+#.*)?$")
    for line in uses_lines:
        assert sha_pattern.search(line), f"Action no fijada por SHA de 40 hex: {line}"

    checkout_count = sum("actions/checkout@" in line for line in uses_lines)
    persist_false_count = TEXT.count("persist-credentials: false")
    assert checkout_count >= 3
    assert persist_false_count == checkout_count


def test_required_security_checks_present() -> None:
    assert "actions/dependency-review-action@" in TEXT
    assert "fail-on-severity: moderate" in TEXT
    assert 'language: ["python", "actions"]' in TEXT
    assert "github/codeql-action/init@" in TEXT
    assert "github/codeql-action/analyze@" in TEXT
    assert "uv export --frozen" in TEXT
    assert "pip-audit==" in TEXT
    assert "zizmor==" in TEXT
    assert "actionlint" in TEXT
    assert "secrets." not in CODE
