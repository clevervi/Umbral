"""Pruebas de almacenamiento, compactación y presupuesto del historial (#45, UMBRAL-0013)."""

from __future__ import annotations

import csv
import json
import subprocess
import sys
from datetime import date
from pathlib import Path

import pytest

from umbral.benchmarking import (
    ANNUAL_BUDGET_BYTES,
    SUMMARY_CSV_COLUMNS,
    CompactionOptions,
    StoragePolicy,
    append_history_record,
    compact_history,
    compact_record,
    estimate_annual_growth,
    read_jsonl,
    record_from_result,
)
from umbral.benchmarking.storage import main as storage_main
from umbral.core.contracts import EngineInfo, JSONValue, Result, Verdict
from umbral.core.seeding import seed_tree

ROOT = Path(__file__).resolve().parents[2]


def _make_result(run_suffix: int, *, repetitions: int = 10, wall_med: float = 0.012) -> Result:
    env: dict[str, JSONValue] = {
        "format": "environment.v1",
        "git": {"sha": "abc1234567890", "branch": "main", "dirty": False},
        "cpu": {
            "model": "AMD EPYC 7763",
            "vcpu": 4,
            "flags": ["avx", "avx2", "fma", "sse4_2", "bmi2"],
        },
        "runner": {"image_os": "ubuntu24", "image_version": "20260401.1"},
        "packages": {"numpy": "2.5.0", "jsonschema": "4.26.0", "umbral": "0.1.0.dev0"},
        "memory": {"total_bytes": 16_000_000_000, "available_bytes": 12_000_000_000},
    }
    metrics = tuple(
        {
            "wall_s": wall_med + 0.0001 * i,
            "cpu_s": wall_med + 0.00005 * i,
            "peak_rss_bytes": 42_000_000.0,
        }
        for i in range(repetitions)
    )
    return Result(
        run_id=f"01950000-0000-7000-8000-{run_suffix:012d}",
        experiment_id="grover.v1",
        result_kind="simulated",
        evidence_class="simulated",
        params={"num_qubits": 3, "marked": [5]},
        seeds=seed_tree(0, "grover.v1", {"num_qubits": 3, "marked": [5]}, repetitions),
        environment=env,
        engine=EngineInfo("reference", "0.1.0", "statevector", "complex128"),
        selection_reason="regla por defecto",
        metrics=metrics,
        summary={
            "repetitions": float(repetitions),
            "wall_s_median": wall_med,
            "wall_s_iqr": 0.0004,
            "peak_rss_bytes_median": 42_000_000.0,
        },
        verdict=Verdict("pass", "ok"),
    )


def test_append_deduplicates_and_enforces_record_size_limit(tmp_path: Path) -> None:
    history_file = tmp_path / "2026-12.jsonl"
    r1 = _make_result(1, repetitions=10)
    r2 = _make_result(2, repetitions=10)

    append_history_record(history_file, r1, recorded_at="2026-12-10T10:00:00Z")
    append_history_record(history_file, r2, recorded_at="2026-12-11T10:00:00Z")
    # Reinsertar r1 con el mismo run_id no duplica líneas.
    append_history_record(history_file, r1, recorded_at="2026-12-10T10:00:00Z")

    rows = read_jsonl(history_file)
    assert [row["run_id"] for row in rows] == [r1.run_id, r2.run_id]

    tiny_policy = StoragePolicy(max_record_bytes=512)
    with pytest.raises(ValueError, match=r"excede el límite"):
        record_from_result(r1, recorded_at="2026-12-10T10:00:00Z", policy=tiny_policy)


def test_compact_record_is_idempotent_and_reduces_size() -> None:
    full = record_from_result(_make_result(10, repetitions=25), recorded_at="2026-01-15T08:00:00Z")
    once = compact_record(full)
    twice = compact_record(once)
    assert once == twice

    assert once["metrics"] == []
    assert once["summary"] == full["summary"]
    assert once["verdict"] == full["verdict"]
    hist = once["_history"]
    assert isinstance(hist, dict)
    assert hist["compacted"] is True

    env = once["environment"]
    assert isinstance(env, dict)
    assert "packages" not in env
    assert "memory" not in env
    assert env["cpu"] == {"model": "AMD EPYC 7763"}

    full_bytes = len(json.dumps(full, separators=(",", ":")).encode("utf-8"))
    comp_bytes = len(json.dumps(once, separators=(",", ":")).encode("utf-8"))
    assert comp_bytes < full_bytes * 0.55


def test_compact_history_dedup_retention_archive_and_csv(tmp_path: Path) -> None:
    in_a = tmp_path / "in_a.jsonl"
    in_b = tmp_path / "in_b.jsonl"
    out_jsonl = tmp_path / "active.jsonl"
    out_csv = tmp_path / "summary.csv"
    archive_dir = tmp_path / "archive"

    # Año anterior (archivado), > 90 días mismo año (compactado), reciente (completo).
    r_prev_year = _make_result(1, repetitions=15, wall_med=0.020)
    r_old_2026 = _make_result(2, repetitions=15, wall_med=0.015)
    r_recent = _make_result(3, repetitions=15, wall_med=0.010)

    append_history_record(in_a, r_prev_year, recorded_at="2025-11-20T00:00:00Z")
    append_history_record(in_a, r_old_2026, recorded_at="2026-05-01T00:00:00Z")
    append_history_record(in_b, r_old_2026, recorded_at="2026-05-01T00:00:00Z")  # duplicado
    append_history_record(in_b, r_recent, recorded_at="2026-12-01T00:00:00Z")

    opts = CompactionOptions(
        reference_date=date(2026, 12, 14),
        summary_csv=out_csv,
        archive_dir=archive_dir,
        policy=StoragePolicy(full_retention_days=90),
    )
    stats = compact_history([in_a, in_b], out_jsonl, options=opts)
    assert stats.input_records == 4
    assert stats.duplicates_removed == 1
    assert stats.archived_records == 1
    assert stats.output_records == 2
    assert stats.compacted_records == 2
    assert stats.output_bytes < stats.input_bytes

    active_rows = read_jsonl(out_jsonl)
    assert [row["run_id"] for row in active_rows] == [r_old_2026.run_id, r_recent.run_id]
    assert active_rows[0]["metrics"] == []
    assert isinstance(active_rows[1]["metrics"], list)
    assert len(active_rows[1]["metrics"]) == 15

    archive_2025 = archive_dir / "2025.jsonl.gz"
    assert archive_2025.exists()
    archived_rows = read_jsonl(archive_2025)
    assert [row["run_id"] for row in archived_rows] == [r_prev_year.run_id]
    assert archived_rows[0]["metrics"] == []

    with out_csv.open("r", encoding="utf-8", newline="") as fh:
        reader = csv.DictReader(fh)
        assert reader.fieldnames == list(SUMMARY_CSV_COLUMNS)
        csv_rows = list(reader)
    assert [row["run_id"] for row in csv_rows] == [
        r_prev_year.run_id,
        r_old_2026.run_id,
        r_recent.run_id,
    ]
    assert csv_rows[0]["compacted"] == "true"
    assert csv_rows[1]["compacted"] == "true"
    assert csv_rows[2]["compacted"] == "false"
    assert csv_rows[2]["cpu_model"] == "AMD EPYC 7763"
    assert csv_rows[2]["runner_image"] == "ubuntu24:20260401.1"


def test_estimate_annual_growth_under_100_mib_budget() -> None:
    nominal = estimate_annual_growth(6_000)
    peak_5x = estimate_annual_growth(30_000)
    excessive = estimate_annual_growth(200_000)

    assert nominal.within_budget is True
    assert nominal.estimated_annual_bytes < 20 * 1024 * 1024
    assert peak_5x.within_budget is True
    assert peak_5x.estimated_annual_bytes < ANNUAL_BUDGET_BYTES
    assert peak_5x.archived_annual_bytes < 10 * 1024 * 1024
    assert excessive.within_budget is False


def test_compact_script_cli_end_to_end(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    src = tmp_path / "raw.jsonl"
    dst = tmp_path / "compacted.jsonl"
    csv_out = tmp_path / "summary.csv"
    append_history_record(src, _make_result(99, repetitions=12), recorded_at="2026-01-10T00:00:00Z")

    args = [
        "--input",
        str(src),
        "--output",
        str(dst),
        "--summary-csv",
        str(csv_out),
        "--reference-date",
        "2026-12-14",
    ]
    assert storage_main(args) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["compacted_records"] == 1
    assert payload["output_records"] == 1
    assert csv_out.exists()

    proc = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "compact_history.py"), *args],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr
    cli_payload = json.loads(proc.stdout)
    assert cli_payload["output_records"] == 1


def test_storage_policy_validation() -> None:
    with pytest.raises(ValueError, match=r"full_retention_days"):
        StoragePolicy(full_retention_days=-1)
    with pytest.raises(ValueError, match=r"max_record_bytes"):
        StoragePolicy(max_record_bytes=100)
    with pytest.raises(ValueError, match=r"annual_budget_bytes"):
        StoragePolicy(annual_budget_bytes=10)
    with pytest.raises(ValueError, match=r"max_baselines"):
        StoragePolicy(max_baselines=0)
