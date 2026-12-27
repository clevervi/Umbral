"""Calibración completa del job en ``hardware_run.v2`` (#140, entrega C).

El contrato de ``calibration`` tiene tres formas excluyentes: ``null``, el objeto libre de los
registros publicados (sin ``format``) y ``noise_calibration.v1``, con la misma definición de
qubits y puertas que la calibración de las predicciones.
"""

from __future__ import annotations

import copy
import json
from collections.abc import Callable
from pathlib import Path
from typing import Any, cast

import pytest

from umbral.core.hardware_record import (
    HardwareRunValidationError,
    load_hardware_run_schema,
    validate_hardware_run_dict,
)
from umbral.core.prediction_record import load_noise_prediction_schema
from umbral.hardware import ibm
from umbral.hardware.calibration import noise_calibration

type RecordFactory = Callable[..., dict[str, Any]]

RUNS_DIR = Path(__file__).resolve().parents[2] / "docs" / "research" / "hardware-runs"


def _strict(fake_props: Callable[[int], dict[str, Any]]) -> dict[str, Any]:
    data = noise_calibration(fake_props(3), [0, 1], source="job.properties()")
    data.update(
        format=ibm.CALIBRATION_FORMAT,
        captured_at="2026-12-12T10:00:00.000000Z",
        backend="ibm_fake_heron",
        two_qubit_gate_errors=ibm.two_qubit_gate_errors(
            cast("list[dict[str, Any]]", data["gates"])
        ),
        not_captured=list(ibm.NOT_CAPTURED),
    )
    return data


def test_published_records_keep_the_previous_form() -> None:
    paths = sorted(RUNS_DIR.glob("hardware-run-*.json"))
    assert len(paths) >= 10
    for path in paths:
        record = json.loads(path.read_text(encoding="utf-8"))
        validate_hardware_run_dict(record)
        calibration = record["calibration"] or {}
        if record["timestamps"]["prepared"] < "2026-12-13":
            assert "format" not in calibration, path.name
        else:
            assert calibration.get("format") == ibm.CALIBRATION_FORMAT, path.name


def test_qubit_and_gate_contract_is_the_prediction_one() -> None:
    run = load_hardware_run_schema()["$defs"]["noiseCalibration"]["properties"]
    prediction = load_noise_prediction_schema()["properties"]["calibration"]["properties"]
    assert run["qubits"] == prediction["qubits"]
    assert run["gates"] == prediction["gates"]
    probability = load_noise_prediction_schema()["$defs"]["probability"]
    assert load_hardware_run_schema()["$defs"]["probability"] == probability


def test_strict_calibration_validates(
    make_record: RecordFactory, fake_props: Callable[[int], dict[str, Any]]
) -> None:
    validate_hardware_run_dict(make_record(calibration=_strict(fake_props)))
    without_backend = _strict(fake_props)
    del without_backend["backend"]
    validate_hardware_run_dict(make_record(calibration=without_backend))


@pytest.mark.parametrize("calibration", [None, {}, {"source": "job.properties()", "x": 1}])
def test_null_and_previous_form_still_validate(
    make_record: RecordFactory, calibration: object
) -> None:
    validate_hardware_run_dict(make_record(calibration=calibration))


def _broken(fake_props: Callable[[int], dict[str, Any]], how: str) -> dict[str, Any]:
    data = _strict(fake_props)
    if how == "unknown_key":
        data["extra"] = 1
    elif how == "probability_above_1":
        data["qubits"]["0"]["readout_error"] = 1.5
    elif how == "negative_length":
        data["gates"][0]["length_s"] = -1e-9
    elif how == "unknown_qubit_key":
        data["qubits"]["0"]["t2_star_s"] = 1e-5
    elif how == "without_gates":
        del data["gates"]
    elif how == "other_format":
        data["format"] = "noise_calibration.v2"
    elif how == "bad_captured_at":
        data["captured_at"] = "ayer"
    elif how == "bad_gate_key":
        data["two_qubit_gate_errors"] = {"cz-0-1": 0.004}
    return data


@pytest.mark.parametrize(
    "how",
    [
        "unknown_key",
        "probability_above_1",
        "negative_length",
        "unknown_qubit_key",
        "without_gates",
        "other_format",
        "bad_captured_at",
        "bad_gate_key",
    ],
)
def test_strict_calibration_rejects(
    make_record: RecordFactory, fake_props: Callable[[int], dict[str, Any]], how: str
) -> None:
    # Con 'format', el objeto no puede refugiarse en la rama libre.
    with pytest.raises(HardwareRunValidationError):
        validate_hardware_run_dict(make_record(calibration=_broken(fake_props, how)))


def test_derived_gate_errors_match_gates(fake_props: Callable[[int], dict[str, Any]]) -> None:
    data = _strict(fake_props)
    two_qubit = [g for g in data["gates"] if len(g["qubits"]) == 2]
    assert len(data["two_qubit_gate_errors"]) == len(two_qubit) == 4
    for gate in two_qubit:
        key = f"{gate['gate']}_{gate['qubits'][0]}_{gate['qubits'][1]}"
        assert data["two_qubit_gate_errors"][key] == gate["error"]


def _fake_marrakesh_job() -> tuple[Any, Any]:
    fake_provider = pytest.importorskip("qiskit_ibm_runtime.fake_provider")
    backend = fake_provider.FakeMarrakesh()
    props = backend.properties()

    class Job:
        def properties(self) -> Any:
            return props

    return Job(), props


def test_fake_marrakesh_capture_is_complete_and_valid(make_record: RecordFactory) -> None:
    """Con el ``BackendProperties`` real del SDK (job «Hardware / SDK de IBM sin red»)."""
    job, props = _fake_marrakesh_job()
    qubits = (52, 53, 54)
    data: Any = ibm._calibration(job, qubits, "fake_marrakesh")  # pyright: ignore[reportPrivateUsage]
    assert data["format"] == ibm.CALIBRATION_FORMAT
    for q in map(str, qubits):
        assert set(data["qubits"][q]) == {
            "t1_s",
            "t2_s",
            "readout_error",
            "prob_meas1_prep0",
            "prob_meas0_prep1",
            "readout_length_s",
        }
    gates = {g["gate"] for g in data["gates"]}
    assert {"cz", "sx", "x"} <= gates
    assert all(g["length_s"] is not None for g in data["gates"] if g["gate"] in {"cz", "sx", "x"})
    validate_hardware_run_dict(make_record(calibration=copy.deepcopy(data)))
    # Mismos errores de dos qubits que la captura anterior sobre las mismas propiedades.
    legacy: Any = ibm._legacy_calibration(props, set(qubits))  # pyright: ignore[reportPrivateUsage]
    assert data["two_qubit_gate_errors"] == legacy["two_qubit_gate_errors"]
    assert data["last_update"] == legacy["last_update"]
    for q in map(str, qubits):  # T1 y T2 pasan de µs a s por otro camino: igual a 1e-12
        assert set(legacy["qubits"][q]) <= set(data["qubits"][q])
        for key, value in legacy["qubits"][q].items():
            assert data["qubits"][q][key] == pytest.approx(value, rel=1e-12)
