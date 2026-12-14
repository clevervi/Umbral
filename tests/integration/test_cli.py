"""Pruebas de integración de la CLI ``umbral list / validate / run`` con ``subprocess`` (#28)."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

from umbral.cli import EXIT_OK, EXIT_USAGE, EXIT_VALIDATION_FAILED
from umbral.core.validation import loads_result

REPO_ROOT = Path(__file__).resolve().parents[2]


def _cli(*args: str, cwd: Path = REPO_ROOT) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-m", "umbral", *args],
        cwd=cwd,
        capture_output=True,
        text=True,
        check=False,
    )


def test_cli_list_json_and_text() -> None:
    proc = _cli("list", "--json")
    assert proc.returncode == EXIT_OK, proc.stderr
    data = json.loads(proc.stdout)
    assert "shor_order.v1" in data["experiments"]
    assert "discrete_log.v1" in data["experiments"]
    assert "ecdlp_toy.v1" in data["experiments"]
    assert data["engines"]["reference"] is True
    assert len(data["configs"]) >= 3

    text_proc = _cli("list")
    assert text_proc.returncode == EXIT_OK
    assert "shor_order.v1" in text_proc.stdout
    assert "reference: disponible" in text_proc.stdout


def test_cli_run_generates_schema_valid_result_and_validate_accepts_it(tmp_path: Path) -> None:
    """Criterio #28: ``umbral run <exp> --seed N --out dir`` genera un ``result.v1`` válido."""
    proc = _cli("run", "shor_order.v1", "--seed", "28", "--exact", "--out", str(tmp_path))
    assert proc.returncode == EXIT_OK, proc.stderr
    summary = json.loads(proc.stdout)
    assert summary["state"] == "completed"
    assert summary["experiment_id"] == "shor_order.v1"
    assert summary["engine"] == "reference"
    assert summary["verdict"] == "pass"
    assert summary["failure"] is None

    result_path = Path(summary["result_path"])
    assert result_path.is_file()
    result = loads_result(result_path.read_text(encoding="utf-8"))
    assert result.run_id == summary["run_id"]
    assert result.seeds.root == 28
    assert result.environment["format"] == "environment.v1"
    assert result.verdict.passed

    val = _cli("validate", str(result_path), "--json")
    assert val.returncode == EXIT_OK, val.stderr
    val_data = json.loads(val.stdout)
    assert val_data["valid"] is True
    assert val_data["kind"] == "result.v1"
    assert val_data["run_id"] == result.run_id


def test_cli_run_with_inline_params_and_reproducible_seeds(tmp_path: Path) -> None:
    params = json.dumps({"N": 15, "a": 7, "counting_qubits": 3})
    out_a = tmp_path / "a"
    out_b = tmp_path / "b"
    proc_a = _cli("run", "shor_order.v1", "--params", params, "--seed", "101", "--out", str(out_a))
    proc_b = _cli("run", "shor_order.v1", "--params", params, "--seed", "101", "--out", str(out_b))
    assert proc_a.returncode == EXIT_OK, proc_a.stderr
    assert proc_b.returncode == EXIT_OK, proc_b.stderr

    res_a = loads_result(Path(json.loads(proc_a.stdout)["result_path"]).read_text("utf-8"))
    res_b = loads_result(Path(json.loads(proc_b.stdout)["result_path"]).read_text("utf-8"))
    assert res_a.seeds == res_b.seeds
    assert res_a.run_id != res_b.run_id


def test_cli_run_invalid_params_fails_at_validated_with_exit_3(tmp_path: Path) -> None:
    bad_params = json.dumps({"N": 1, "a": 7, "counting_qubits": 3})
    proc = _cli(
        "run", "shor_order.v1", "--params", bad_params, "--seed", "1", "--out", str(tmp_path)
    )
    assert proc.returncode == EXIT_VALIDATION_FAILED
    summary = json.loads(proc.stdout)
    assert summary["state"] == "failed"
    assert summary["failure"]["stage"] == "validated"
    lifecycle_path = Path(summary["result_path"])
    assert lifecycle_path.name.endswith(".lifecycle.json")
    assert lifecycle_path.is_file()


def test_cli_validate_toml_inline_params_and_invalid_result(tmp_path: Path) -> None:
    toml_proc = _cli("validate", str(REPO_ROOT / "experiments" / "shor_order.toml"), "--case", "0")
    assert toml_proc.returncode == EXIT_OK, toml_proc.stderr

    ok_params = _cli(
        "validate",
        "--experiment",
        "shor_order.v1",
        "--params",
        '{"N": 15, "a": 7, "counting_qubits": 3}',
        "--json",
    )
    assert ok_params.returncode == EXIT_OK, ok_params.stderr
    assert json.loads(ok_params.stdout)["valid"] is True

    bad_params = _cli(
        "validate",
        "--experiment",
        "shor_order.v1",
        "--params",
        '{"N": 1, "a": 7}',
        "--json",
    )
    assert bad_params.returncode == EXIT_VALIDATION_FAILED
    assert json.loads(bad_params.stdout)["valid"] is False

    bad_json = tmp_path / "broken.json"
    bad_json.write_text('{"schema_version": "1"}', encoding="utf-8")
    bad_val = _cli("validate", str(bad_json), "--json")
    assert bad_val.returncode == EXIT_VALIDATION_FAILED
    assert json.loads(bad_val.stdout)["valid"] is False

    missing = _cli("validate", str(tmp_path / "missing.json"))
    assert missing.returncode == EXIT_USAGE
    unknown_exp = _cli("run", "no_existe.v1", "--seed", "1")
    assert unknown_exp.returncode == EXIT_USAGE


def test_cli_run_with_auto_backend_selection_records_selection_reason(tmp_path: Path) -> None:
    proc = _cli(
        "run",
        "grover.v1",
        "--engine",
        "auto",
        "--exact",
        "--seed",
        "37",
        "--out",
        str(tmp_path),
    )
    assert proc.returncode == EXIT_OK, proc.stderr
    summary = json.loads(proc.stdout)
    assert summary["state"] == "completed"
    result = loads_result(Path(summary["result_path"]).read_text(encoding="utf-8"))
    assert result.selection_reason is not None
    assert "regla '" in result.selection_reason
    assert result.verdict.passed


def test_cli_bench_isolated_generates_valid_result_with_environment(tmp_path: Path) -> None:
    proc = _cli(
        "bench",
        "grover.v1",
        "--engine",
        "auto",
        "--exact",
        "--warmup",
        "1",
        "--repetitions",
        "2",
        "--seed",
        "44",
        "--out",
        str(tmp_path),
    )
    assert proc.returncode == EXIT_OK, proc.stderr
    summary = json.loads(proc.stdout)
    assert summary["experiment_id"] == "grover.v1"
    assert summary["repetitions"] == 2
    assert summary["warmup"] == 1
    assert summary["wall_s_median"] > 0.0
    assert summary["peak_rss_bytes_median"] > 0.0
    assert summary["verdict"] == "pass"

    result_path = Path(summary["result_path"])
    result = loads_result(result_path.read_text(encoding="utf-8"))
    assert result.environment["format"] == "environment.v1"
    assert result.repetitions == 2
    assert "wall_s_ci95_low" in result.summary
    assert "wall_s_iqr" in result.summary
    assert "peak_rss_bytes_median" in result.summary


def test_cli_report_generates_md_csv_and_json_from_run_output(tmp_path: Path) -> None:
    run_dir = tmp_path / "runs"
    rep_dir = tmp_path / "reports"
    proc_run = _cli(
        "run",
        "grover.v1",
        "--params",
        '{"num_qubits": 2, "marked": [3], "iterations": 1}',
        "--engine",
        "reference",
        "--out",
        str(run_dir),
    )
    assert proc_run.returncode == EXIT_OK, proc_run.stderr
    run_id = json.loads(proc_run.stdout)["run_id"]

    proc_rep = _cli(
        "report",
        str(run_dir),
        "--format",
        "all",
        "--out",
        str(rep_dir),
        "--title",
        "Informe CLI",
    )
    assert proc_rep.returncode == EXIT_OK, proc_rep.stderr
    for name in ("report.md", "report.csv", "report.json"):
        text = (rep_dir / name).read_text(encoding="utf-8")
        assert run_id in text


def test_cli_tune_random_search_persists_trials_and_summary(tmp_path: Path) -> None:
    tune_dir = tmp_path / "tune_out"
    proc = _cli(
        "tune",
        "qsim",
        "--engine",
        "reference",
        "--trials",
        "5",
        "--seed",
        "49",
        "--out",
        str(tune_dir),
    )
    assert proc.returncode == EXIT_OK, proc.stderr
    summary = json.loads(proc.stdout)
    assert summary["strategy"] == "random_search"
    assert summary["evaluation_mode"] == "real_simulator"
    assert summary["trials_completed"] == 5
    assert summary["feasible_trials"] == 5
    assert summary["best_trial"] is not None
    assert (tune_dir / "trials.jsonl").is_file()
    assert (tune_dir / "tuning-summary.json").is_file()
