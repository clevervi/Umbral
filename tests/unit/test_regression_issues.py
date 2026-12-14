"""Pruebas de deduplicación de Issues de regresión y seguridad de report-regression.yml (#58)."""

from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path

import pytest

from umbral.automation import (
    InMemoryIssueClient,
    RegressionEvent,
    compute_fingerprint,
    render_issue_body,
    render_issue_title,
    render_recurrence_comment,
    report_regression,
    sanitize_mentions,
)

ROOT = Path(__file__).resolve().parents[2]
WORKFLOW = ROOT / ".github" / "workflows" / "report-regression.yml"
TEXT = WORKFLOW.read_text(encoding="utf-8")
CODE = "\n".join(line for line in TEXT.splitlines() if not line.lstrip().startswith("#"))


def _event(
    *,
    experiment_id: str = "grover.v1",
    metric: str = "wall_s",
    commit_sha: str = "111111111111",
    summary: str = "Regresión +15 % en mediana (p=0.001)",
    details: str = "",
) -> RegressionEvent:
    return RegressionEvent(
        workflow="nightly",
        kind="regression",
        experiment_id=experiment_id,
        engine_name="reference",
        metric=metric,
        summary=summary,
        run_url="https://github.com/clevervi/Umbral/actions/runs/12345",
        commit_sha=commit_sha,
        details=details,
    )


def test_two_identical_failures_produce_single_issue_with_recurrence_comment() -> None:
    client = InMemoryIssueClient()
    first_event = _event(commit_sha="aaaaaaaaaaaa")
    second_event = _event(commit_sha="bbbbbbbbbbbb")

    assert compute_fingerprint(first_event) == compute_fingerprint(second_event)

    first = report_regression(first_event, client)
    second = report_regression(second_event, client)

    assert first.action == "created"
    assert first.issue_number == 1
    assert second.action == "commented"
    assert second.issue_number == 1
    assert len(client.issues) == 1
    assert len(client.comments[1]) == 1
    assert f"umbral-fingerprint: {first.fingerprint}" in client.issues[0].body
    assert "bbbbbbbbbbbb" in client.comments[1][0]

    # Una métrica distinta produce una huella diferente y abre un segundo Issue.
    other = report_regression(_event(metric="peak_rss_bytes"), client)
    assert other.action == "created"
    assert other.issue_number == 2
    assert len(client.issues) == 2


def test_mentions_are_always_neutralized() -> None:
    ev = _event(
        summary="Fallo detectado por @octocat y @team-lead",
        details="Ver commit de @clevervi sin mencionar.",
    )
    fp = compute_fingerprint(ev)
    title = render_issue_title(ev)
    body = render_issue_body(ev, fp)
    comment = render_recurrence_comment(ev, fp)

    for text in (title, body, comment, sanitize_mentions("hola @alice")):
        assert "@octocat" not in text
        assert "@team-lead" not in text
        assert "@clevervi" not in text
        assert "@alice" not in text


def test_report_regression_cli_dry_run_end_to_end() -> None:
    proc = subprocess.run(
        [
            sys.executable,
            str(ROOT / "scripts" / "report_regression.py"),
            "--workflow",
            "nightly",
            "--kind",
            "failure",
            "--experiment",
            "suite",
            "--engine",
            "reference",
            "--metric",
            "exit_status",
            "--summary",
            "Fallo simulado @nobody",
            "--commit",
            "deadbeefcafe",
            "--dry-run",
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr
    payload = json.loads(proc.stdout)
    assert payload["action"] == "dry_run"
    assert len(payload["fingerprint"]) == 16
    assert "@nobody" not in payload["title"]


def test_regression_event_validation() -> None:
    with pytest.raises(ValueError, match=r"workflow"):
        RegressionEvent("", "failure", "suite", "ref", "m", "sum", "", "")
    with pytest.raises(ValueError, match=r"summary"):
        RegressionEvent("nightly", "failure", "suite", "ref", "m", " ", "", "")


def test_report_regression_workflow_security_and_pins() -> None:
    assert "workflow_call:" in CODE
    assert "pull_request_target" not in CODE
    assert "permissions: {}" in CODE
    assert "issues: write" in CODE
    assert "contents: write" not in CODE
    assert "write-all" not in CODE
    assert "timeout-minutes: 10" in CODE
    assert "persist-credentials: false" in CODE

    uses_lines = re.findall(r"^\s*-?\s*uses:\s*([^\s#]+)", CODE, flags=re.MULTILINE)
    assert len(uses_lines) == 2
    for ref in uses_lines:
        assert re.fullmatch(r"[^@]+@[0-9a-f]{40}", ref), f"Action sin SHA completo: {ref}"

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
