"""Esquemas ``hardware_run`` v1 y v2 y sus invariantes (#83, #96)."""

from __future__ import annotations

import copy
import json
from collections.abc import Callable
from typing import Any

import pytest

from umbral.core.hardware import EVIDENCE_CHECKS
from umbral.core.hardware_record import (
    HARDWARE_RUN_SCHEMA_VERSION,
    SUPPORTED_SCHEMA_VERSIONS,
    HardwareRunValidationError,
    dumps_hardware_run,
    load_hardware_run_schema,
    loads_hardware_run,
    upgrade_hardware_run,
    validate_hardware_run_dict,
)

type RecordFactory = Callable[..., dict[str, Any]]

_PENDING: dict[str, Any] = {
    "status": "prepared",
    "provider": None,
    "backend": None,
    "job": None,
    "calibration": None,
    "analysis": None,
    "execution.initial_layout": None,
    "circuits.0.result": None,
    "circuits.0.validation": None,
    "circuits.0.transpiled_qasm3": None,
    "circuits.0.layout": None,
    "circuits.0.depth": None,
    "circuits.0.ops": None,
    "evidence.class": "unverified",
    "evidence.checks": None,
}

_UNVERIFIED: dict[str, Any] = {"evidence.class": "unverified", "evidence.checks": None}


def _two_circuits(record: dict[str, Any], name: str = "bell_b") -> dict[str, Any]:
    """Añade un segundo circuito (copia del primero con otro nombre)."""
    second = copy.deepcopy(record["circuits"][0])
    second["name"] = name
    record["circuits"].append(second)
    return record


@pytest.mark.parametrize("version", SUPPORTED_SCHEMA_VERSIONS)
def test_schema_is_draft_2020_12_and_versioned(version: str) -> None:
    schema = load_hardware_run_schema(version)
    assert schema["$schema"] == "https://json-schema.org/draft/2020-12/schema"
    assert schema["properties"]["schema_version"] == {"const": version}
    assert schema["properties"]["backend"]["oneOf"][1]["properties"]["simulator"] == {
        "const": False
    }


def test_current_version_is_v2() -> None:
    assert HARDWARE_RUN_SCHEMA_VERSION == "2"
    assert load_hardware_run_schema() == load_hardware_run_schema("2")
    with pytest.raises(ValueError, match="no admitida"):
        load_hardware_run_schema("3")


@pytest.mark.parametrize("version", SUPPORTED_SCHEMA_VERSIONS)
def test_schema_lists_exactly_the_evidence_checks(version: str) -> None:
    schema = load_hardware_run_schema(version)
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
        calibration=None,
        **{
            "circuits.0.result": None,
            "circuits.0.validation": None,
            "job.provider_status": "QUEUED",
            **_UNVERIFIED,
        },
    )
    validate_hardware_run_dict(record)


def test_valid_measured_batch_with_analysis(make_record: RecordFactory) -> None:
    analysis = {
        "criterion": "todos los circuitos pasan",
        "metrics": {"circuits": 2.0},
        "verdict": {"status": "pass", "detail": "2/2", "max_error": None},
    }
    record = _two_circuits(make_record(analysis=analysis))
    validate_hardware_run_dict(record)


def test_valid_done_record_without_counts(make_record: RecordFactory) -> None:
    """Un job terminado cuyo proveedor no dio cuentas queda sin resultados y ``unverified``."""
    record = make_record(
        **{
            "circuits.0.result": None,
            "circuits.0.validation": None,
            "evidence.class": "unverified",
            "evidence.checks.job_done": False,
        }
    )
    validate_hardware_run_dict(record)


@pytest.mark.parametrize(
    ("changes", "message"),
    [
        ({"backend.simulator": True}, "backend"),
        ({"schema_version": "3"}, "schema_version"),
        ({"schema_version": None}, "schema_version"),
        ({"record_type": "result"}, "record_type"),
        ({"status": "lost"}, "status"),
        ({"provider.instance_fingerprint": "crn:v1:bluemix"}, "instance_fingerprint"),
        ({"provider.api_key": "x"}, "provider"),
        ({"timestamps.prepared": "10/12/2026"}, "timestamps/prepared"),
        (
            {"circuits.0.reference.evidence_class": "hardware_measured"},
            "circuits/0/reference/evidence_class",
        ),
        ({"circuits.0.result.counts.00": -1}, "circuits/0/result"),
        ({"evidence.class": "simulated"}, "evidence/class"),
        ({"execution.shots": 0}, "execution/shots"),
        ({"execution.max_circuits": 0}, "execution/max_circuits"),
        ({"execution.initial_layout": [-1, 0]}, "execution/initial_layout"),
        ({"circuits": []}, "circuits"),
        ({"circuit": {}}, "circuit"),
        ({"analysis": {"criterion": "x"}}, "analysis"),
        ({"job": None}, "job"),
        ({"circuits.0.result": None}, "circuits/0/result"),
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
        (
            {"circuits.0.reference.probabilities": {"000": 1.0}},
            "circuits/0/reference/probabilities: claves",
        ),
        ({"circuits.0.reference.probabilities": {"00": 0.5, "11": 0.4}}, "no suma 1"),
        ({"circuits.0.result.counts": {"000": 1024}}, "circuits/0/result/counts: claves"),
        ({"circuits.0.result.counts": {"00": 1000}}, "no suma execution/shots"),
        ({"execution.max_qubits": 1}, "circuits/0/num_qubits supera execution/max_qubits"),
        ({"circuits.0.layout": [5]}, "circuits/0/layout"),
        ({"execution.initial_layout": [5]}, "execution/initial_layout"),
        ({"backend.num_qubits": 1}, "backend/num_qubits"),
        (
            {
                "status": "submitted",
                "job": None,
                "circuits.0.result": None,
                "circuits.0.validation": None,
                **_UNVERIFIED,
            },
            "exige un job",
        ),
        ({"evidence.class": "unverified"}, "evidence/class no corresponde"),
        (
            {"circuits.0.result": None, "evidence.class": "unverified"} | _UNVERIFIED,
            "circuits/0/validation exige circuits/0/result",
        ),
        (
            {
                "circuits.0.result": None,
                "circuits.0.validation": None,
                "analysis": {
                    "criterion": "c",
                    "metrics": {},
                    "verdict": {"status": "pass", "detail": "d", "max_error": None},
                },
                **_UNVERIFIED,
            },
            "analysis exige",
        ),
    ],
)
def test_invariants_reject(
    make_record: RecordFactory, changes: dict[str, Any], message: str
) -> None:
    with pytest.raises(HardwareRunValidationError) as info:
        validate_hardware_run_dict(make_record(**changes))
    assert any(message in error for error in info.value.errors), info.value.errors


def test_batch_invariants(make_record: RecordFactory) -> None:
    too_many = _two_circuits(make_record(**{"execution.max_circuits": 1}))
    repeated = _two_circuits(make_record(), name="ghz2")
    partial = _two_circuits(make_record(**_UNVERIFIED))
    partial["circuits"][1].update(result=None, validation=None)
    for record, message in (
        (too_many, "max_circuits"),
        (repeated, "repetidos"),
        (partial, "de unos circuitos y de otros no"),
    ):
        with pytest.raises(HardwareRunValidationError) as info:
            validate_hardware_run_dict(record)
        assert any(message in error for error in info.value.errors), info.value.errors


# --- Estimación de coste (#98) ----------------------------------------------------------------

_COST: dict[str, Any] = {
    "method": "ibm-estimate-job-run-time",
    "circuits": 1,
    "shots": 1024,
    "executions": 1024,
    "overhead_us": 2_000_000,
    "per_execution_us": 350,
    "seconds": 2.3584,
}


def test_cost_estimate_is_optional(make_record: RecordFactory) -> None:
    assert "cost_estimate" not in make_record()  # forma de los registros anteriores a #98
    validate_hardware_run_dict(make_record())
    validate_hardware_run_dict(make_record(cost_estimate=None))
    validate_hardware_run_dict(make_record(cost_estimate=_COST))


def test_cost_estimate_of_a_batch(make_record: RecordFactory) -> None:
    cost = _COST | {"circuits": 2, "executions": 2048, "seconds": 2.7168}
    validate_hardware_run_dict(_two_circuits(make_record(cost_estimate=cost)))


@pytest.mark.parametrize(
    ("cost", "message"),
    [
        (_COST | {"extra": 1}, "cost_estimate"),
        ({k: v for k, v in _COST.items() if k != "seconds"}, "cost_estimate"),
        (_COST | {"overhead_us": -1}, "cost_estimate"),
        (_COST | {"method": ""}, "cost_estimate"),
        (_COST | {"circuits": 2, "executions": 2048, "seconds": 2.7168}, "no corresponde a los"),
        (_COST | {"shots": 512, "executions": 512, "seconds": 2.1792}, "no corresponde a los"),
        (_COST | {"executions": 1000}, "circuits · shots"),
        (_COST | {"seconds": 2.0}, "seconds no corresponde a la fórmula"),
    ],
)
def test_cost_estimate_rejects(
    make_record: RecordFactory, cost: dict[str, Any], message: str
) -> None:
    with pytest.raises(HardwareRunValidationError) as info:
        validate_hardware_run_dict(make_record(cost_estimate=cost))
    assert any(message in error for error in info.value.errors), info.value.errors


def test_max_executions_is_optional_and_bounds_the_estimate(make_record: RecordFactory) -> None:
    record = make_record(cost_estimate=_COST)
    record["execution"]["max_executions"] = 1024
    validate_hardware_run_dict(record)
    record["execution"]["max_executions"] = None
    validate_hardware_run_dict(record)
    record["execution"]["max_executions"] = 1023
    with pytest.raises(HardwareRunValidationError) as info:
        validate_hardware_run_dict(record)
    assert "cost_estimate/executions supera execution/max_executions" in info.value.errors


# --- Mitigación de lectura (#101) -------------------------------------------------------------

_PREPARED = ("00", "10", "01", "11")


def _readout(
    record: dict[str, Any], *, counts: bool = True, mitigated: bool = True
) -> dict[str, Any]:
    """Añade una calibración M3 de los qubits [5, 6] y, si procede, la versión mitigada."""
    record["readout_mitigation"] = {
        "method": "m3",
        "implementation": "umbral.hardware.readout/1",
        "calibration": "balanced",
        "qubits": [5, 6],
        "circuits": [
            {"name": f"m3_cal_{i}", "prepared": p, "counts": {p: 1024} if counts else None}
            for i, p in enumerate(_PREPARED)
        ],
        "assignment": [
            {"qubit": 5, "p0_given_0": 1.0, "p1_given_1": 1.0},
            {"qubit": 6, "p0_given_0": 1.0, "p1_given_1": 1.0},
        ]
        if counts
        else None,
        "notes": [],
    }
    if mitigated:
        record["circuits"][0]["mitigated"] = {
            "evidence_class": "hardware_mitigated",
            "method": "m3",
            "distance": 2,
            "quasi_probabilities": {"00": 0.52, "11": 0.5, "01": -0.02},
            "mitigation_overhead": 1.1,
            "metrics": {"p_ideal": 1.02, "tvd": 0.02},
        }
    return record


def test_valid_records_with_readout_mitigation(make_record: RecordFactory) -> None:
    validate_hardware_run_dict(_readout(make_record()))
    validate_hardware_run_dict(_readout(make_record(), mitigated=False))
    prepared = _readout(make_record(**_PENDING), counts=False, mitigated=False)
    prepared["readout_mitigation"]["qubits"] = None
    validate_hardware_run_dict(prepared)
    cost = {**_COST, "circuits": 5, "executions": 5120, "seconds": 3.792}
    validate_hardware_run_dict(_readout(make_record(cost_estimate=cost)))


def _clear_counts(readout: dict[str, Any]) -> None:
    for entry in readout["circuits"]:
        entry["counts"] = None


def _set(target: dict[str, Any], key: str, value: object) -> None:
    target[key] = value


_READOUT_BREAKS: dict[str, Callable[[dict[str, Any]], None]] = {
    "width": lambda r: _set(r["circuits"][0], "prepared", "0"),
    "qubits": lambda r: _set(r, "qubits", [5, 6, 7]),
    "repeated": lambda r: _set(r["circuits"][1], "name", "m3_cal_0"),
    "partial": lambda r: _set(r["circuits"][1], "counts", None),
    "counts_width": lambda r: _set(r["circuits"][0], "counts", {"000": 1024}),
    "counts_shots": lambda r: _set(r["circuits"][0], "counts", {"00": 10}),
    "order": lambda r: r["assignment"].reverse(),
    "no_counts": _clear_counts,
}


def _broken(record: dict[str, Any], change: str) -> dict[str, Any]:
    readout = record["readout_mitigation"]
    mitigated = record["circuits"][0]["mitigated"]
    match change:
        case "names":
            readout["circuits"][1]["name"] = record["circuits"][0]["name"]
        case "quasi_sum":
            mitigated["quasi_probabilities"]["00"] = 0.9
        case "quasi_width":
            mitigated["quasi_probabilities"] = {"000": 1.0}
        case "no_readout":
            record["readout_mitigation"] = None
        case "cost":
            record["cost_estimate"] = _COST
        case _:
            _READOUT_BREAKS[change](readout)
    return record


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ("width", "ancho distinto al de qubits"),
        ("qubits", "ancho distinto al de qubits"),
        ("names", "nombres repetidos"),
        ("repeated", "nombres repetidos"),
        ("partial", "de todos los PUB del job o de ninguno"),
        ("counts_width", "circuits/0/counts: ancho distinto"),
        ("counts_shots", "no suma execution/shots"),
        ("order", "una matriz por qubit"),
        ("no_counts", "assignment exige las cuentas"),
        ("quasi_sum", "no suman 1"),
        ("quasi_width", "ancho distinto de num_clbits"),
        ("no_readout", "mitigated exige readout_mitigation"),
        ("cost", "cost_estimate no corresponde"),
    ],
)
def test_readout_invariants_reject(make_record: RecordFactory, change: str, message: str) -> None:
    with pytest.raises(HardwareRunValidationError) as info:
        validate_hardware_run_dict(_broken(_readout(make_record()), change))
    assert any(message in error for error in info.value.errors), info.value.errors


def test_readout_counts_follow_the_experiment_counts(make_record: RecordFactory) -> None:
    pending = _readout(make_record(**_PENDING), mitigated=False)  # calibración sin experimento
    with pytest.raises(HardwareRunValidationError, match="de todos los PUB"):
        validate_hardware_run_dict(pending)
    unmeasured = make_record(
        **_UNVERIFIED, **{"circuits.0.result": None, "circuits.0.validation": None}
    )
    record = _readout(unmeasured, counts=False)
    with pytest.raises(HardwareRunValidationError, match="exige el resultado del circuito"):
        validate_hardware_run_dict(record)


_ANALYSIS_MITIGATED: dict[str, Any] = {
    "evidence_class": "hardware_mitigated",
    "method": "m3",
    "metrics": {"n2_fidelity": 0.99, "n2_coherence": 0.98},
}


def test_mitigated_analysis_is_optional_and_needs_every_circuit_mitigated(
    make_record: RecordFactory,
) -> None:
    record = _readout(make_record())
    validate_hardware_run_dict(record)  # ausente: registros anteriores a #104
    record["analysis_mitigated"] = None
    validate_hardware_run_dict(record)
    record["analysis_mitigated"] = copy.deepcopy(_ANALYSIS_MITIGATED)
    validate_hardware_run_dict(record)
    unmitigated = _readout(make_record(), mitigated=False)
    unmitigated["analysis_mitigated"] = copy.deepcopy(_ANALYSIS_MITIGATED)
    with pytest.raises(HardwareRunValidationError, match="mitigada de todos los circuitos"):
        validate_hardware_run_dict(unmitigated)
    raw = make_record()
    raw["analysis_mitigated"] = copy.deepcopy(_ANALYSIS_MITIGATED)
    with pytest.raises(HardwareRunValidationError, match="analysis_mitigated exige readout"):
        validate_hardware_run_dict(raw)


@pytest.mark.parametrize(
    "change",
    [
        {"evidence_class": "hardware_measured"},
        {"metrics": {}},
        {"metrics": {"n2_fidelity": "0.9"}},
        {"verdict": "pass"},
    ],
)
def test_mitigated_analysis_schema(make_record: RecordFactory, change: dict[str, Any]) -> None:
    record = _readout(make_record())
    record["analysis_mitigated"] = {**_ANALYSIS_MITIGATED, **change}
    with pytest.raises(HardwareRunValidationError, match="analysis_mitigated"):
        validate_hardware_run_dict(record)


def test_mitigated_class_is_fixed(make_record: RecordFactory) -> None:
    record = _readout(make_record())
    record["circuits"][0]["mitigated"]["evidence_class"] = "hardware_measured"
    with pytest.raises(HardwareRunValidationError, match="mitigated"):
        validate_hardware_run_dict(record)


# --- Registros v1 (los ya publicados) ---------------------------------------------------------


def test_valid_v1_records(make_record_v1: RecordFactory) -> None:
    validate_hardware_run_dict(make_record_v1())
    validate_hardware_run_dict(
        make_record_v1(
            status="prepared",
            provider=None,
            backend=None,
            job=None,
            calibration=None,
            result=None,
            validation=None,
            **{"circuit.layout": None, **_UNVERIFIED},
        )
    )


@pytest.mark.parametrize(
    ("changes", "message"),
    [
        ({"reference.probabilities": {"000": 1.0}}, "reference/probabilities: claves"),
        ({"result.counts": {"00": 1000}}, "result/counts no suma execution/shots"),
        ({"circuit.layout": [5]}, "circuit/layout"),
        ({"backend.num_qubits": 1}, "backend/num_qubits menor que circuit/num_qubits"),
        ({"circuits": []}, "circuits"),
        ({"evidence.class": "unverified"}, "evidence/class no corresponde"),
    ],
)
def test_v1_is_still_checked(
    make_record_v1: RecordFactory, changes: dict[str, Any], message: str
) -> None:
    with pytest.raises(HardwareRunValidationError) as info:
        validate_hardware_run_dict(make_record_v1(**changes))
    assert any(message in error for error in info.value.errors), info.value.errors


def test_upgrade_v1_is_a_batch_of_one(
    make_record_v1: RecordFactory, make_record: RecordFactory
) -> None:
    original = make_record_v1()
    upgraded = upgrade_hardware_run(original)
    assert upgraded == make_record(
        **{"execution.max_circuits": 1, "execution.initial_layout": None}
    )
    assert original == make_record_v1()  # no modifica la entrada


def test_upgrade_v2_returns_a_validated_copy(make_record: RecordFactory) -> None:
    record = make_record()
    upgraded = upgrade_hardware_run(record)
    assert upgraded == record
    assert upgraded is not record
    upgraded["circuits"][0]["name"] = "otro"
    assert record["circuits"][0]["name"] == "ghz2"
    with pytest.raises(HardwareRunValidationError):
        upgrade_hardware_run(make_record(**{"backend.simulator": True}))


@pytest.mark.parametrize("factory", ["make_record", "make_record_v1"])
def test_round_trip_is_canonical(factory: str, request: pytest.FixtureRequest) -> None:
    record = request.getfixturevalue(factory)()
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
        dumps_hardware_run(make_record(**{"circuits.0.validation.metrics.tvd": float("nan")}))


@pytest.mark.parametrize("token", ["NaN", "Infinity", "-Infinity"])
def test_loads_rejects_non_finite(make_record: RecordFactory, token: str) -> None:
    text = dumps_hardware_run(make_record()).replace('"tvd": 0.043', f'"tvd": {token}')
    with pytest.raises(HardwareRunValidationError, match="no válido"):
        loads_hardware_run(text)


def test_loads_rejects_non_object() -> None:
    with pytest.raises(HardwareRunValidationError, match="objeto"):
        loads_hardware_run("[]")
