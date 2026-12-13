"""Pruebas unitarias de ``umbral.core.environment`` (#26)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, cast

import pytest

from umbral.core.contracts import EngineInfo, Result, SeedTree, Verdict
from umbral.core.environment import (
    ALLOWED_ENV_VARS,
    ENVIRONMENT_FORMAT,
    TRACKED_PACKAGES,
    capture_ci,
    capture_environment,
    capture_git,
    capture_packages,
    parse_cpuinfo,
    parse_meminfo,
    parse_os_release,
)
from umbral.core.validation import ResultValidationError, dumps_result, loads_result
from umbral.engines.base import available_memory_bytes

REPO_ROOT = Path(__file__).resolve().parents[2]


def test_capture_ci_only_includes_explicit_allowlist_and_never_leaks_secrets() -> None:
    fake_env = {
        "GITHUB_ACTIONS": "true",
        "GITHUB_RUN_ID": "123456",
        "ImageOS": "ubuntu24",
        # Secretos y variables arbitrarias que JAMÁS deben aparecer en la salida.
        "GITHUB_TOKEN": "ghs_super_secret_token",
        "IBM_QUANTUM_API_KEY": "ibm-secret-key",
        "IBM_QUANTUM_INSTANCE": "crn:v1:bluemix:public:quantum-computing:us-east:a/secret::",
        "AWS_SECRET_ACCESS_KEY": "aws-secret",
        "PATH": "/usr/bin:/bin",
        "HOME": "/home/private-user",
        "USER": "private-user",
        "CUSTOM_PRIVATE_VAR": "never-leak-this",
    }
    captured = capture_ci(fake_env)
    assert tuple(captured) == ALLOWED_ENV_VARS
    assert captured["GITHUB_ACTIONS"] == "true"
    assert captured["GITHUB_RUN_ID"] == "123456"
    assert captured["ImageOS"] == "ubuntu24"
    assert captured["GITHUB_WORKFLOW"] is None

    serialized = json.dumps(captured)
    for forbidden in (
        "GITHUB_TOKEN",
        "ghs_super_secret_token",
        "IBM_QUANTUM_API_KEY",
        "ibm-secret-key",
        "IBM_QUANTUM_INSTANCE",
        "AWS_SECRET_ACCESS_KEY",
        "aws-secret",
        "private-user",
        "CUSTOM_PRIVATE_VAR",
        "never-leak-this",
    ):
        assert forbidden not in serialized


def test_capture_environment_outside_actions_sets_ci_fields_to_none(tmp_path: Path) -> None:
    env = capture_environment(
        environ={"SECRET_TOKEN": "should-not-leak", "CUSTOM": "hidden"},
        repo_dir=tmp_path,
        clock=lambda: "2026-12-13T12:00:00.000000Z",
    )
    assert env["format"] == ENVIRONMENT_FORMAT
    assert env["captured_at"] == "2026-12-13T12:00:00.000000Z"
    ci = cast("dict[str, str | None]", env["ci"])
    assert set(ci) == set(ALLOWED_ENV_VARS)
    assert all(value is None for value in ci.values())
    git_info = cast("dict[str, Any]", env["git"])
    assert git_info == {"sha": None, "branch": None, "dirty": None}

    dumped = json.dumps(env, allow_nan=False)
    assert "SECRET_TOKEN" not in dumped
    assert "should-not-leak" not in dumped
    assert "CUSTOM" not in dumped


def test_capture_environment_validates_against_result_v1_and_feeds_memory_helper() -> None:
    env = capture_environment(
        environ={"GITHUB_RUN_ID": "999", "RUNNER_OS": "Linux"},
        repo_dir=REPO_ROOT,
        clock=lambda: "2026-12-13T12:00:00.000000Z",
    )
    result = Result(
        run_id="env-test-0001",
        experiment_id="dummy.v1",
        result_kind="simulated",
        evidence_class="simulated",
        params={"n": 2},
        seeds=SeedTree(root=1, repetitions=(2,)),
        environment=env,
        engine=EngineInfo("reference", "0.1.0", "statevector", "complex128"),
        selection_reason="test",
        metrics=({"wall_time_s": 0.01},),
        summary={"wall_time_s_mean": 0.01},
        verdict=Verdict("pass", "ok", 0.0),
    )
    restored = loads_result(dumps_result(result))
    assert restored.environment["format"] == ENVIRONMENT_FORMAT
    assert available_memory_bytes({"memory_available_bytes": 4096}) == 4096

    bad_env = dict(env)
    bad_ci = dict(cast("dict[str, Any]", env["ci"]))
    bad_ci["UNLISTED_VAR"] = "leak"
    bad_env["ci"] = bad_ci
    bad_result = Result(
        run_id="env-test-0002",
        experiment_id="dummy.v1",
        result_kind="simulated",
        evidence_class="simulated",
        params={"n": 2},
        seeds=SeedTree(root=1, repetitions=(2,)),
        environment=bad_env,
        engine=EngineInfo("reference", "0.1.0", "statevector", "complex128"),
        selection_reason="test",
        metrics=({"wall_time_s": 0.01},),
        summary={"wall_time_s_mean": 0.01},
        verdict=Verdict("pass", "ok", 0.0),
    )
    with pytest.raises(ResultValidationError, match="UNLISTED_VAR"):
        dumps_result(bad_result)


def test_capture_git_inside_repo_and_packages() -> None:
    git_info = capture_git(REPO_ROOT)
    assert isinstance(git_info["sha"], str)
    assert len(git_info["sha"]) == 40
    assert isinstance(git_info["dirty"], bool)

    pkgs = capture_packages()
    assert tuple(pkgs) == TRACKED_PACKAGES
    assert pkgs["umbral"] is not None
    assert pkgs["jsonschema"] is not None
    assert capture_packages(("umbral-nonexistent-pkg-xyz",)) == {
        "umbral-nonexistent-pkg-xyz": None
    }


def test_proc_parsers_handle_x86_arm_meminfo_and_os_release() -> None:
    x86 = (
        "processor\t: 0\n"
        "model name\t: AMD EPYC 7763\n"
        "flags\t\t: fpu avx avx2 fma avx512f avx512dq\n"
        "processor\t: 1\n"
    )
    parsed_x86 = parse_cpuinfo(x86)
    assert parsed_x86["logical_cpus"] == 2
    assert parsed_x86["model"] == "AMD EPYC 7763"
    assert parsed_x86["avx2"] is True
    assert parsed_x86["avx512"] is True
    assert parsed_x86["avx512_flags"] == ["avx512dq", "avx512f"]

    arm = "processor : 0\nFeatures : fp asimd sve\nCPU implementer : 0x41\nCPU part : 0xd49\n"
    parsed_arm = parse_cpuinfo(arm)
    assert parsed_arm["model"] == "Neoverse-N2"
    assert parsed_arm["neon"] is True
    assert parsed_arm["sve"] is True

    mem = parse_meminfo("MemTotal: 16384 kB\nMemAvailable: 8192 kB\nSwapTotal: 0 kB\n")
    assert mem == {
        "total_bytes": 16384 * 1024,
        "available_bytes": 8192 * 1024,
        "swap_total_bytes": 0,
    }

    osr = parse_os_release('PRETTY_NAME="Ubuntu 24.04 LTS"\nVERSION_ID="24.04"\n')
    assert osr == {"PRETTY_NAME": "Ubuntu 24.04 LTS", "VERSION_ID": "24.04"}
