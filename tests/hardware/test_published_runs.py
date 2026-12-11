"""Registros de QPU publicados en ``docs/research/hardware-runs/`` (#88).

Cada registro versionado debe ser un ``hardware_run`` válido (v1 o v2) y canónico, su evidencia
y la validación de cada circuito deben poder recalcularse desde las cuentas (y la mitigación M3,
si la hay, desde las cuentas de calibración del mismo job), y el informe
``docs/research/hardware-runs.md`` debe citarlo. Así ninguna cifra publicada se separa de su
registro. Los v1 se comprueban a través de su conversión a v2, que no inventa datos.
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from pathlib import Path
from typing import Any

import pytest

from umbral.core.hardware import EVIDENCE_CHECKS
from umbral.core.hardware_record import (
    dumps_hardware_run,
    loads_hardware_run,
    upgrade_hardware_run,
)
from umbral.hardware import lifecycle
from umbral.hardware.experiments import reference_probabilities
from umbral.hardware.lifecycle import experiment_for
from umbral.hardware.readout import (
    assignment_matrices,
    balanced_preparations,
    mitigate,
    mitigated_metrics,
)

ROOT = Path(__file__).resolve().parents[2]
RUNS_DIR = ROOT / "docs" / "research" / "hardware-runs"
REPORT = ROOT / "docs" / "research" / "hardware-runs.md"
RECORDS = sorted(RUNS_DIR.glob("hardware-run-*.json"))


def _load(path: Path) -> dict[str, Any]:
    """Registro publicado, en la versión actual (los v1 se convierten)."""
    return upgrade_hardware_run(loads_hardware_run(path.read_text(encoding="utf-8")))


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


def _assert_same_validation(recomputed: Mapping[str, Any], stored: Mapping[str, Any]) -> None:
    """Mismo criterio, estado y detalle; cifras iguales a 1e-12. La referencia ideal sale de
    NumPy y sus últimos bits cambian con la CPU (``max_error`` difirió en 1e-16 entre el runner
    que predijo y el de CI), así que las cifras no se comparan bit a bit."""
    assert recomputed["criterion"] == stored["criterion"]
    assert recomputed["verdict"]["status"] == stored["verdict"]["status"]
    assert recomputed["verdict"]["detail"] == stored["verdict"]["detail"]
    expected_error = stored["verdict"]["max_error"]
    if expected_error is None:
        assert recomputed["verdict"]["max_error"] is None
    else:
        assert math.isclose(recomputed["verdict"]["max_error"], expected_error, rel_tol=1e-12)
    assert set(recomputed["metrics"]) == set(stored["metrics"])
    for name, value in recomputed["metrics"].items():
        assert math.isclose(value, stored["metrics"][name], rel_tol=1e-12, abs_tol=1e-15)


@pytest.mark.parametrize("path", RECORDS, ids=lambda p: p.stem)
def test_reference_and_validation_recompute_from_counts(path: Path) -> None:
    record = _load(path)
    experiment = experiment_for(record)
    circuits = experiment.circuits()
    assert len(record["circuits"]) == len(circuits)
    for entry, item, circuit in zip(record["circuits"], experiment.batch, circuits, strict=True):
        reference = reference_probabilities(circuit)
        stored = entry["reference"]["probabilities"]
        assert set(stored) == set(reference)
        assert all(math.isclose(stored[k], reference[k], abs_tol=1e-12) for k in reference)

        recomputed = item.validator(entry["result"]["counts"], reference)
        _assert_same_validation(recomputed.to_dict(), entry["validation"])
    analysis = experiment.analyze([entry["result"]["counts"] for entry in record["circuits"]])
    assert (analysis is None) == (record["analysis"] is None)
    if analysis is not None:
        _assert_same_validation(analysis.to_dict(), record["analysis"])


@pytest.mark.parametrize("path", RECORDS, ids=lambda p: p.stem)
def test_mitigation_recomputes_from_calibration_counts(path: Path) -> None:
    record = _load(path)
    readout = record.get("readout_mitigation")
    if readout is None:
        pytest.skip("registro sin mitigación de lectura")
    preparations = [c["prepared"] for c in readout["circuits"]]
    assert preparations == list(balanced_preparations(len(readout["qubits"])))
    matrices = assignment_matrices(preparations, [c["counts"] for c in readout["circuits"]])
    assignment = zip(readout["assignment"], readout["qubits"], matrices, strict=True)
    for stored, qubit, matrix in assignment:
        assert stored["qubit"] == qubit
        assert math.isclose(stored["p0_given_0"], matrix.p0_given_0, abs_tol=1e-12)
        assert math.isclose(stored["p1_given_1"], matrix.p1_given_1, abs_tol=1e-12)
    by_qubit = dict(zip(readout["qubits"], matrices, strict=True))
    for entry, circuit in zip(record["circuits"], experiment_for(record).circuits(), strict=True):
        stored = entry["mitigated"]
        assert stored is not None, f"{entry['name']}: sin mitigar ({readout['notes']})"
        clbits = lifecycle._clbit_qubits(circuit)  # pyright: ignore[reportPrivateUsage]
        physical = [entry["layout"][q] for q in clbits]
        result = mitigate(
            entry["result"]["counts"], [by_qubit[q] for q in physical], distance=stored["distance"]
        )
        quasi = stored["quasi_probabilities"]
        assert set(quasi) == set(result.quasi_probabilities)
        for key, value in result.quasi_probabilities.items():
            assert math.isclose(quasi[key], value, abs_tol=1e-9)
        assert math.isclose(stored["mitigation_overhead"], result.mitigation_overhead, rel_tol=1e-9)
        metrics = mitigated_metrics(result.quasi_probabilities, entry["reference"]["probabilities"])
        for name, value in metrics.items():
            assert math.isclose(stored["metrics"][name], value, abs_tol=1e-9)
    quasi = [entry["mitigated"]["quasi_probabilities"] for entry in record["circuits"]]
    analysis = experiment_for(record).analyze_mitigated(quasi)
    stored_analysis = record.get("analysis_mitigated")
    assert (analysis is None) == (stored_analysis is None)
    if analysis is not None and stored_analysis is not None:
        assert stored_analysis["evidence_class"] == "hardware_mitigated"
        assert set(analysis) == set(stored_analysis["metrics"])
        for name, value in analysis.items():
            assert math.isclose(stored_analysis["metrics"][name], value, abs_tol=1e-9)


@pytest.mark.parametrize("path", RECORDS, ids=lambda p: p.stem)
def test_report_cites_record(path: Path) -> None:
    record = _load(path)
    report = REPORT.read_text(encoding="utf-8")
    assert f"hardware-runs/{path.name}" in report
    assert record["job"]["id"] in report
    assert record["backend"]["name"] in report
