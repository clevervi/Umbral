"""Validación de los baselines curados versionados en ``benchmarks/baselines/`` (INT-03)."""

from __future__ import annotations

from pathlib import Path

from umbral.benchmarking.storage import MAX_BASELINES, MAX_RECORD_BYTES
from umbral.core.validation import loads_result
from umbral.reporting import build_report

ROOT = Path(__file__).resolve().parents[2]
BASELINES_DIR = ROOT / "benchmarks" / "baselines"
EXPECTED_EXPERIMENTS = frozenset(
    {
        "discrete_log.v1",
        "ecdlp_toy.v1",
        "grover.v1",
        "shor_order.v1",
        "tensor_networks.v1",
    }
)


def test_curated_baselines_are_valid_within_budget_and_reportable() -> None:
    files = sorted(BASELINES_DIR.glob("*.result.json"))
    assert len(files) >= len(EXPECTED_EXPERIMENTS)
    assert len(files) <= MAX_BASELINES

    seen_experiments: set[str] = set()
    for path in files:
        raw = path.read_text(encoding="utf-8")
        assert len(raw.encode("utf-8")) <= MAX_RECORD_BYTES, path.name
        result = loads_result(raw)
        assert result.verdict.status == "pass", path.name
        assert result.result_kind == "simulated", path.name
        seen_experiments.add(result.experiment_id)

    assert seen_experiments >= EXPECTED_EXPERIMENTS

    bundle = build_report([BASELINES_DIR])
    assert len(bundle.rows_for_kind("simulated")) == len(files)
    assert bundle.rows_for_kind("hardware") == ()
