"""Pruebas de propuestas allowlisted, verificación de diff y seguridad de autotune.yml (#57)."""

from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path

import pytest

from umbral.automation import (
    DisallowedDiffError,
    ProposalEvidence,
    render_proposal_pr_body,
    render_tuning_toml,
    render_unified_diff,
    validate_diff_text,
)
from umbral.optimization import builtin_engine_spaces

ROOT = Path(__file__).resolve().parents[2]
WORKFLOW = ROOT / ".github" / "workflows" / "autotune.yml"
TEXT = WORKFLOW.read_text(encoding="utf-8")
CODE = "\n".join(line for line in TEXT.splitlines() if not line.lstrip().startswith("#"))


def test_validate_diff_accepts_allowlisted_and_rejects_forbidden_paths() -> None:
    space = builtin_engine_spaces()["qsim"]
    toml = render_tuning_toml(
        space, {"cpu_threads": 4, "max_fused_gate_size": 3}, root_seed=57, base_commit="abc123"
    )
    ok_diff = render_unified_diff("benchmarks/tuning/qsim.toml", None, toml)
    assert validate_diff_text(ok_diff) == ("benchmarks/tuning/qsim.toml",)

    bad_paths = [
        ".github/workflows/ci.yml",
        "pyproject.toml",
        "uv.lock",
        "src/umbral/engines/qsim.py",
        "src/umbral/hardware/ibm.py",
        "../benchmarks/tuning/qsim.toml",
    ]
    for bad in bad_paths:
        bad_diff = (
            f"diff --git a/{bad} b/{bad}\n--- a/{bad}\n+++ b/{bad}\n@@ -1 +1 @@\n-old\n+new\n"
        )
        with pytest.raises(DisallowedDiffError, match=r"fuera de allowlist"):
            validate_diff_text(bad_diff)

    # Rechaza también parches binarios y modos ejecutables/symlink.
    with pytest.raises(DisallowedDiffError, match=r"binarios"):
        validate_diff_text(
            "diff --git a/benchmarks/tuning/qsim.toml b/benchmarks/tuning/qsim.toml\n"
            "GIT binary patch\n"
        )
    with pytest.raises(DisallowedDiffError, match=r"modo de archivo prohibido"):
        validate_diff_text(
            "diff --git a/benchmarks/tuning/qsim.toml b/benchmarks/tuning/qsim.toml\n"
            "new file mode 100755\n"
        )
    with pytest.raises(DisallowedDiffError, match=r"vacío"):
        validate_diff_text("   \n")


def test_render_proposal_pr_body_contains_required_evidence_and_no_mentions() -> None:
    ev = ProposalEvidence(
        space_name="qsim",
        target_path="benchmarks/tuning/qsim.toml",
        candidate={"cpu_threads": 4, "max_fused_gate_size": 4},
        verdict="improved",
        p_value=0.0021,
        relative_change=-0.145,
        relative_ci=(-0.19, -0.09),
        cliffs_delta=-0.88,
        root_seed=42,
        base_commit="deadbeef1234",
        run_url="https://github.com/clevervi/Umbral/actions/runs/99999",
        trials_completed=20,
        feasible_trials=18,
        evidence_run_ids=("run-1", "run-2"),
    )
    body = render_proposal_pr_body(ev)
    assert "benchmarks/tuning/qsim.toml" in body
    assert "`improved`" in body
    assert "0.0021" in body
    assert "-14.50%" in body
    assert "`42`" in body
    assert "deadbeef1234" in body
    assert "https://github.com/clevervi/Umbral/actions/runs/99999" in body
    assert "`run-1`, `run-2`" in body
    assert "Sin auto-merge" in body
    assert "workflow_dispatch" in body


def test_autotune_cli_accepts_valid_and_aborts_on_disallowed_diff(tmp_path: Path) -> None:
    script = str(ROOT / "scripts" / "autotune_proposal.py")

    # 1. Generación real en simulador (motor reference): calcula Mann-Whitney U real sin
    # valores hardcodeados y no propone PR si la comparación A/B es inconclusa.
    ok_dir = tmp_path / "ok"
    p_gen = subprocess.run(
        [
            sys.executable,
            script,
            "generate",
            "--space",
            "qsim",
            "--engine",
            "reference",
            "--trials",
            "4",
            "--ab-repetitions",
            "5",
            "--seed",
            "57",
            "--repo-dir",
            str(ROOT),
            "--base-commit",
            "abc123",
            "--out-dir",
            str(ok_dir),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert p_gen.returncode == 0, p_gen.stderr
    meta = json.loads(p_gen.stdout)
    assert meta["engine_name"] == "reference"
    assert meta["verdict"] in ("improved", "inconclusive", "regressed")
    assert 0.0 <= float(meta["p_value"]) <= 1.0
    assert (ok_dir / "trials.jsonl").is_file()
    assert (ok_dir / "pr-body.md").is_file()
    assert (ok_dir / "proposal-meta.json").is_file()

    # Verificar explícitamente verify-diff sobre un diff allowlisted válido.
    valid_diff = render_unified_diff(
        "benchmarks/tuning/qsim.toml",
        None,
        '[tuning]\nspace = "qsim"\n',
    )
    valid_diff_path = ok_dir / "valid-allowlisted.diff"
    valid_diff_path.write_text(valid_diff, encoding="utf-8")
    p_ver = subprocess.run(
        [sys.executable, script, "verify-diff", "--diff", str(valid_diff_path)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert p_ver.returncode == 0, p_ver.stderr
    assert json.loads(p_ver.stdout)["paths"] == ["benchmarks/tuning/qsim.toml"]

    # 2. Diff fuera de allowlist simulado -> verify-diff aborta con código != 0.
    bad_dir = tmp_path / "bad"
    p_bad_gen = subprocess.run(
        [
            sys.executable,
            script,
            "generate",
            "--out-dir",
            str(bad_dir),
            "--simulate-disallowed-diff",
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert p_bad_gen.returncode == 0, p_bad_gen.stderr
    p_bad_ver = subprocess.run(
        [sys.executable, script, "verify-diff", "--diff", str(bad_dir / "proposal.diff")],
        capture_output=True,
        text=True,
        check=False,
    )
    assert p_bad_ver.returncode != 0
    assert "fuera de allowlist" in p_bad_ver.stderr


def test_autotune_workflow_privilege_separation_and_security() -> None:
    assert "schedule:" in CODE
    assert "workflow_dispatch:" in CODE
    assert "pull_request_target" not in CODE
    assert "permissions: {}" in CODE
    assert "write-all" not in CODE
    assert "gh pr merge" not in CODE
    assert "gh pr review" not in CODE
    assert "qpu" not in CODE.lower()
    assert CODE.count("persist-credentials: false") == 2

    search_part, publish_part = CODE.split("\n  publish:\n", maxsplit=1)
    assert "contents: read" in search_part
    assert "contents: write" not in search_part
    assert "pull-requests: write" not in search_part
    assert "contents: write" in publish_part
    assert "pull-requests: write" in publish_part
    assert "verify-diff" in publish_part
    assert publish_part.index("verify-diff") < publish_part.index("git apply")

    uses_lines = re.findall(r"^\s*-?\s*uses:\s*([^\s#]+)", CODE, flags=re.MULTILINE)
    assert len(uses_lines) == 6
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
