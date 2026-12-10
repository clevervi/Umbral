"""Esquema ``hardware_run.v1`` y sus invariantes (#83)."""

from __future__ import annotations

import json
from collections.abc import Callable
from typing import Any

import pytest

from umbral.core.hardware import EVIDENCE_CHECKS
from umbral.core.hardware_record import (
    HardwareRunValidationError,
    dumps_hardware_run,
    load_hardware_run_schema,
    loads_hardware_run,
    validate_hardware_run_dict,
)

type RecordFactory = Callable[..., dict[str, Any]]

_PENDING: dict[str, Any] = {
    "status": "prepared",
    "provider": None,
    "backend": None,
    "job": None,
    "calibration": None,
    "result": None,
    "validation": None,
    "circuit.transpiled_qasm3": None,
    "circuit.layout": None,
    "circuit.depth": None,
    "circuit.ops": None,
    "evidence.class": "unverified",
    "evidence.checks": None,
}


def test_schema_is_draft_2020_12_and_versioned() -> None:
    schema = load_hardware_run_schema()
    assert schema["$schema"] == "https://json-schema.org/draft/2020-12/schema"
    assert schema["properties"]["schema_version"] == {"const": "1"}
    assert schema["properties"]["backend"]["oneOf"][1]["properties"]["simulator"] == {
        "const": False
    }


def test_schema_lists_exactly_the_evidence_checks() -> None:
    schema = load_hardware_run_schema()
    checks = schema["properties"]["evidence"]["properties"]["checks"]["oneOf"][1]
    assert tuple(checks["required"]) == EVIDENCE_CHECKS


def test_valid_measured_record(make_record: RecordFactory) -> None:
    validate_hardware_run_dict(make_record())


def test_valid_prepared_record(make_record: RecordFactory) -> None:
    validate_hardware_run_dict(make_record(**_PENDING))


def test_valid_unverified_done_record(make_record: RecordFactory) -> None:
    record = make_record(
        **{"evidence.class": "unverified", "evidence.checks.qpu_usage_positive": False}
    )
    validate_hardware_run_dict(record)


def test_valid_queued_record_after_timeout(make_record: RecordFactory) -> None:
    record = make_record(
        status="queued",
        result=None,
        validation=None,
        calibration=None,
        **{
            "job.provider_status": "QUEUED",
            "evidence.class": "unverified",
            "evidence.checks": None,
        },
    )
    validate_hardware_run_dict(record)


@pytest.mark.parametrize(
    ("changes", "message"),
    [
        ({"backend.simulator": True}, "backend"),
        ({"schema_version": "2"}, "schema_version"),
        ({"record_type": "result"}, "record_type"),
        ({"status": "lost"}, "status"),
        ({"provider.instance_fingerprint": "crn:v1:bluemix"}, "instance_fingerprint"),
        ({"provider.api_key": "x"}, "provider"),
        ({"timestamps.prepared": "10/12/2026"}, "timestamps/prepared"),
        ({"reference.evidence_class": "hardware_measured"}, "reference/evidence_class"),
        ({"result.counts.00": -1}, "result"),
        ({"evidence.class": "simulated"}, "evidence/class"),
        ({"execution.shots": 0}, "execution/shots"),
        ({"job": None}, "job"),
        ({"result": None}, "result"),
        ({"provider": None}, "provider"),
        ({"status": "running"}, "status"),
        ({"evidence.checks.backend_physical": False}, "backend_physical"),
        ({"evidence.checks": None}, "evidence/checks"),
    ],
)
def test_schema_rejects(make_record: RecordFactory, changes: dict[str, Any], message: str) -> None:
    with pytest.raises(HardwareRunValidationError) as info:
        validate_hardware_run_dict(make_record(**changes))
    assert any(message in error for error in info.value.errors), info.value.errors


@pytest.mark.parametrize(
    ("changes", "message"),
    [
        ({"reference.probabilities": {"000": 1.0}}, "reference/probabilities: claves"),
        ({"reference.probabilities": {"00": 0.5, "11": 0.4}}, "no suma 1"),
        ({"result.counts": {"000": 1024}}, "result/counts: claves"),
        ({"result.counts": {"00": 1000}}, "no suma execution/shots"),
        ({"execution.max_qubits": 1}, "max_qubits"),
        ({"circuit.layout": [5]}, "layout"),
        ({"backend.num_qubits": 1}, "backend/num_qubits"),
        (
            {"status": "submitted", "job": None, "evidence.class": "unverified", "result": None},
            "exige un job",
        ),
        (
            {"evidence.class": "unverified"},
            "evidence/class no corresponde",
        ),
    ],
)
def test_invariants_reject(
    make_record: RecordFactory, changes: dict[str, Any], message: str
) -> None:
    with pytest.raises(HardwareRunValidationError) as info:
        validate_hardware_run_dict(make_record(**changes))
    assert any(message in error for error in info.value.errors), info.value.errors


def test_round_trip_is_canonical(make_record: RecordFactory) -> None:
    record = make_record()
    text = dumps_hardware_run(record)
    assert text.endswith("\n")
    assert loads_hardware_run(text) == record
    assert dumps_hardware_run(loads_hardware_run(text)) == text
    keys = list(json.loads(text))
    assert keys == sorted(keys)


def test_dumps_validates_before_writing(make_record: RecordFactory) -> None:
    with pytest.raises(HardwareRunValidationError):
        dumps_hardware_run(make_record(**{"backend.simulator": True}))


def test_dumps_rejects_nan(make_record: RecordFactory) -> None:
    with pytest.raises(ValueError, match="JSON"):
        dumps_hardware_run(make_record(**{"validation.metrics.tvd": float("nan")}))


@pytest.mark.parametrize("token", ["NaN", "Infinity", "-Infinity"])
def test_loads_rejects_non_finite(make_record: RecordFactory, token: str) -> None:
    text = dumps_hardware_run(make_record()).replace('"tvd": 0.043', f'"tvd": {token}')
    with pytest.raises(HardwareRunValidationError, match="no válido"):
        loads_hardware_run(text)


def test_loads_rejects_non_object() -> None:
    with pytest.raises(HardwareRunValidationError, match="objeto"):
        loads_hardware_run("[]")
