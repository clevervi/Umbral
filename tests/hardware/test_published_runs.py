"""Registros de QPU publicados en ``docs/research/hardware-runs/`` (#88).

Cada registro versionado debe ser un ``hardware_run.v1`` válido y canónico, su evidencia y su
validación deben poder recalcularse desde las cuentas, y el informe
``docs/research/hardware-runs.md`` debe citarlo. Así ninguna cifra publicada se separa de su
registro.
"""

from __future__ import annotations

import math
from pathlib import Path
from typing import Any

import pytest

from umbral.core.hardware import EVIDENCE_CHECKS
from umbral.core.hardware_record import dumps_hardware_run, loads_hardware_run
from umbral.hardware.experiments import get_experiment, reference_probabilities

ROOT = Path(__file__).resolve().parents[2]
RUNS_DIR = ROOT / "docs" / "research" / "hardware-runs"
REPORT = ROOT / "docs" / "research" / "hardware-runs.md"
RECORDS = sorted(RUNS_DIR.glob("hardware-run-*.json"))


def _load(path: Path) -> dict[str, Any]:
    return loads_hardware_run(path.read_text(encoding="utf-8"))


def test_there_is_at_least_one_published_record() -> None:
    assert RECORDS, "falta al menos un registro de QPU publicado"


@pytest.mark.parametrize("path", RECORDS, ids=lambda p: p.stem)
def test_record_is_valid_canonical_and_named_by_run_id(path: Path) -> None:
    text = path.read_text(encoding="utf-8")
    record = loads_hardware_run(text)
    assert dumps_hardware_run(record) == text
    assert path.name == f"hardware-run-{record['run_id']}.json"


@pytest.mark.parametrize("path", RECORDS, ids=lambda p: p.stem)
def test_record_has_no_instance_identifier(path: Path) -> None:
    text = path.read_text(encoding="utf-8").lower()
    assert "crn:" not in text
    assert "bluemix" not in text


@pytest.mark.parametrize("path", RECORDS, ids=lambda p: p.stem)
def test_measured_evidence_is_fully_backed(path: Path) -> None:
    record = _load(path)
    if record["evidence"]["class"] != "hardware_measured":
        pytest.skip("registro no medido: no se cita como hardware")
    checks = record["evidence"]["checks"]
    assert all(checks[name] for name in EVIDENCE_CHECKS)
    assert record["status"] == "done"
    assert record["backend"]["simulator"] is False
    assert record["job"]["qpu_seconds"] > 0
    assert record["provider"]["plan"] == "open"
    assert record["provider"]["pricing_type"] == "free"


@pytest.mark.parametrize("path", RECORDS, ids=lambda p: p.stem)
def test_reference_and_validation_recompute_from_counts(path: Path) -> None:
    record = _load(path)
    experiment = get_experiment(record["circuit"]["name"])
    assert record["experiment_id"] == experiment.experiment_id
    assert record["params"] == dict(experiment.params)
    reference = reference_probabilities(experiment.circuit())
    stored = record["reference"]["probabilities"]
    assert set(stored) == set(reference)
    assert all(math.isclose(stored[k], reference[k], abs_tol=1e-12) for k in reference)

    recomputed = experiment.validator(record["result"]["counts"], reference)
    stored_validation = record["validation"]
    assert recomputed.to_dict()["verdict"] == stored_validation["verdict"]
    assert recomputed.criterion == stored_validation["criterion"]
    assert set(recomputed.metrics) == set(stored_validation["metrics"])
    for name, value in recomputed.metrics.items():
        assert math.isclose(value, stored_validation["metrics"][name], rel_tol=1e-12)


@pytest.mark.parametrize("path", RECORDS, ids=lambda p: p.stem)
def test_report_cites_record(path: Path) -> None:
    record = _load(path)
    report = REPORT.read_text(encoding="utf-8")
    assert f"hardware-runs/{path.name}" in report
    assert record["job"]["id"] in report
    assert record["backend"]["name"] in report
