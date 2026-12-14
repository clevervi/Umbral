"""Pruebas de snapshot, trazabilidad y separación de evidencia en ``umbral.reporting`` (#59)."""

from __future__ import annotations

import ast
import csv
import io
import json
from pathlib import Path

import pytest

from umbral.benchmarking import append_history_record, compact_record
from umbral.core.contracts import EngineInfo, JSONValue, Result, Verdict
from umbral.core.seeding import seed_tree
from umbral.core.validation import dumps_result
from umbral.reporting import (
    REPORT_CSV_COLUMNS,
    REPORT_SCHEMA,
    ReportInputError,
    build_report,
    render_csv,
    render_json,
    render_markdown,
    write_report,
)

ROOT = Path(__file__).resolve().parents[2]
SIM_RUN_ID = "01950000-0000-7000-8000-000000000001"
THEO_RUN_ID = "01950000-0000-7000-8000-000000000002"

EXPECTED_MARKDOWN_SNAPSHOT = (
    "# Informe Snapshot UMBRAL\n"
    "\n"
    "## Resumen por clase de evidencia\n"
    "\n"
    "| Clase de evidencia | Registros | `run_id` trazados |\n"
    "|---|---:|---|\n"
    f"| `estimated` | 1 | `{THEO_RUN_ID}` |\n"
    f"| `simulated` | 1 | `{SIM_RUN_ID}` |\n"
    "\n"
    "## Resultados simulados (`simulated`)\n"
    "\n"
    "| `run_id` | Evidencia | Experimento | Motor | Método | Veredicto | Rep. | "
    "Wall med. (s) | Wall IQR (s) | RSS pico med. | Commit |\n"
    "|---|---|---|---|---|---|---:|---:|---:|---:|---|\n"
    f"| `{SIM_RUN_ID}` | `simulated` | `grover.v1` | `reference` | `statevector` | `pass` | "
    "10 | 0.0125 | 0.0005 | 40.00 MiB | `deadbeef` |\n"
    "\n"
    "## Resultados teóricos (`theoretical`)\n"
    "\n"
    "| `run_id` | Evidencia | Experimento | Veredicto | Métricas de resumen | Commit |\n"
    "|---|---|---|---|---|---|\n"
    f"| `{THEO_RUN_ID}` | `estimated` | `secp256k1_gap.v1` | `pass` | "
    "logical_qubits=2330, toffoli_count=1.26e+11 | `deadbeef` |\n"
)

EXPECTED_CSV_SNAPSHOT = (
    "run_id,result_kind,evidence_class,experiment_id,engine_or_backend,method,precision,"
    "verdict_status,repetitions,wall_s_median,wall_s_iqr,cpu_s_median,peak_rss_bytes_median,"
    "fidelity_median,qpu_seconds,git_sha,cpu_model,runner_image\n"
    f"{SIM_RUN_ID},simulated,simulated,grover.v1,reference,statevector,complex128,pass,"
    "10,0.0125,0.0005,0.012,41943040.0,,,deadbeef1234,Xeon,ubuntu24:20260401.1\n"
    f"{THEO_RUN_ID},theoretical,estimated,secp256k1_gap.v1,,,,pass,1,,,,,,,deadbeef1234,,\n"
)


def _simulated_result(run_id: str = SIM_RUN_ID) -> Result:
    env: dict[str, JSONValue] = {
        "git": {"sha": "deadbeef1234", "branch": "main", "dirty": False},
        "cpu": {"model": "Xeon"},
        "runner": {"image_os": "ubuntu24", "image_version": "20260401.1"},
    }
    return Result(
        run_id=run_id,
        experiment_id="grover.v1",
        result_kind="simulated",
        evidence_class="simulated",
        params={"num_qubits": 3, "marked": [5]},
        seeds=seed_tree(0, "grover.v1", {"num_qubits": 3, "marked": [5]}, 10),
        environment=env,
        engine=EngineInfo("reference", "0.1.0", "statevector", "complex128"),
        selection_reason="regla por defecto",
        metrics=tuple({"wall_s": 0.0125} for _ in range(10)),
        summary={
            "repetitions": 10.0,
            "wall_s_median": 0.0125,
            "wall_s_iqr": 0.0005,
            "cpu_s_median": 0.012,
            "peak_rss_bytes_median": 41_943_040.0,
        },
        verdict=Verdict("pass", "ok"),
    )


def _theoretical_result(run_id: str = THEO_RUN_ID) -> Result:
    return Result(
        run_id=run_id,
        experiment_id="secp256k1_gap.v1",
        result_kind="theoretical",
        evidence_class="estimated",
        params={"bits": 256},
        seeds=seed_tree(0, "secp256k1_gap.v1", {"bits": 256}, 1),
        environment={"git": {"sha": "deadbeef1234"}},
        engine=None,
        selection_reason=None,
        metrics=({"logical_qubits": 2330.0},),
        summary={"logical_qubits": 2330.0, "toffoli_count": 1.26e11},
        verdict=Verdict("pass", "analytical"),
    )


def test_markdown_csv_and_json_snapshots(tmp_path: Path) -> None:
    sim_path = tmp_path / "sim.result.json"
    theo_path = tmp_path / "theo.result.json"
    sim_path.write_text(dumps_result(_simulated_result()), encoding="utf-8")
    theo_path.write_text(dumps_result(_theoretical_result()), encoding="utf-8")

    bundle = build_report([theo_path, sim_path], title="Informe Snapshot UMBRAL")

    assert render_markdown(bundle) == EXPECTED_MARKDOWN_SNAPSHOT
    assert render_csv(bundle) == EXPECTED_CSV_SNAPSHOT

    parsed = json.loads(render_json(bundle))
    assert parsed["schema"] == REPORT_SCHEMA
    assert parsed["total_records"] == 2
    assert parsed["counts_by_kind"] == {"simulated": 1, "theoretical": 1}
    assert parsed["counts_by_evidence_class"] == {"estimated": 1, "simulated": 1}
    assert parsed["sections"]["hardware"] == []
    assert [r["run_id"] for r in parsed["sections"]["simulated"]] == [SIM_RUN_ID]
    assert [r["run_id"] for r in parsed["sections"]["theoretical"]] == [THEO_RUN_ID]


def test_hardware_simulated_and_theoretical_stay_separated_and_traceable(tmp_path: Path) -> None:
    """Incluye un registro publicado real de QPU (solo lectura) junto a simulado y teórico."""
    hw_dir = ROOT / "docs" / "research" / "hardware-runs"
    hw_file = sorted(hw_dir.glob("hardware-run-*.json"))[0]
    hw_run_id = json.loads(hw_file.read_text(encoding="utf-8"))["run_id"]

    sim_file = tmp_path / "sim.result.json"
    theo_file = tmp_path / "theo.result.json"
    sim_file.write_text(dumps_result(_simulated_result()), encoding="utf-8")
    theo_file.write_text(dumps_result(_theoretical_result()), encoding="utf-8")

    bundle = build_report([hw_file, sim_file, theo_file])
    md = render_markdown(bundle)

    # Tres secciones separadas: nunca comparten tabla.
    assert "## Resultados de hardware físico (`hardware`)" in md
    assert "## Resultados simulados (`simulated`)" in md
    assert "## Resultados teóricos (`theoretical`)" in md

    # Cada fila de tabla de datos contiene un run_id válido del conjunto de entrada.
    expected_ids = {hw_run_id, SIM_RUN_ID, THEO_RUN_ID}
    reader = csv.DictReader(io.StringIO(render_csv(bundle)))
    assert reader.fieldnames == list(REPORT_CSV_COLUMNS)
    rows = list(reader)
    assert {r["run_id"] for r in rows} == expected_ids
    assert {r["result_kind"] for r in rows} == {"hardware", "simulated", "theoretical"}


def test_ingests_compacted_jsonl_and_writes_all_formats(tmp_path: Path) -> None:
    jsonl = tmp_path / "history.jsonl"
    append_history_record(jsonl, _simulated_result(), recorded_at="2026-01-01T00:00:00Z")
    # Reescribe la línea en formato compactado (UMBRAL-0013) para probar interoperabilidad.
    raw = json.loads(jsonl.read_text(encoding="utf-8").strip())
    jsonl.write_text(json.dumps(compact_record(raw)) + "\n", encoding="utf-8")

    bundle = build_report([jsonl])
    assert len(bundle.rows) == 1
    assert bundle.rows[0].run_id == SIM_RUN_ID
    assert bundle.rows[0].wall_s_median == 0.0125

    out_dir = tmp_path / "reports"
    written = write_report(bundle, out_dir, fmt="all")
    assert [p.name for p in written] == ["report.md", "report.csv", "report.json"]
    for p in written:
        assert p.is_file()
        assert SIM_RUN_ID in p.read_text(encoding="utf-8")


def test_rejects_invalid_and_missing_inputs(tmp_path: Path) -> None:
    bad = tmp_path / "invalid.result.json"
    bad.write_text('{"schema_version": 1, "run_id": "bad"}', encoding="utf-8")
    with pytest.raises(ReportInputError, match=r"invalid\.result\.json"):
        build_report([bad])

    with pytest.raises(ReportInputError, match=r"ruta no encontrada"):
        build_report([tmp_path / "nope.json"])


def test_reporting_depends_only_on_core_and_stdlib() -> None:
    """Regla de arquitectura (ARCHITECTURE §2): umbral.reporting solo importa stdlib y core."""
    forbidden = ("umbral.engines", "umbral.research", "umbral.hardware", "umbral.benchmarking")
    for py_file in (ROOT / "src" / "umbral" / "reporting").glob("*.py"):
        tree = ast.parse(py_file.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom) and node.module:
                assert not node.module.startswith(forbidden), f"{py_file}: {node.module}"
            if isinstance(node, ast.Import):
                for alias in node.names:
                    assert not alias.name.startswith(forbidden), f"{py_file}: {alias.name}"
