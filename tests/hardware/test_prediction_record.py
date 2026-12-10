"""Contrato del registro ``noise_prediction`` (#102): esquema e invariantes, sin Aer."""

from __future__ import annotations

import copy
from typing import Any

import pytest

from umbral.core.prediction_record import (
    NoisePredictionValidationError,
    dumps_noise_prediction,
    load_noise_prediction_schema,
    loads_noise_prediction,
    validate_noise_prediction_dict,
)

QASM = 'OPENQASM 3.0;\ninclude "stdgates.inc";\nbit[2] c;\nh $3;\ncx $3, $4;\n'


def _record() -> dict[str, Any]:
    probabilities = {"00": 0.48, "01": 0.02, "10": 0.03, "11": 0.47}
    return {
        "schema_version": "1",
        "record_type": "noise_prediction",
        "run_id": "01a26200-0000-7000-8000-000000000000",
        "experiment": "bell",
        "experiment_id": "ghz.v1",
        "params": {"n": 2},
        "timestamps": {
            "prepared": "2026-12-10T12:00:00Z",
            "account_checked": "2026-12-10T12:00:01Z",
            "calibrated": "2026-12-10T12:00:02Z",
            "predicted": "2026-12-10T12:00:03Z",
        },
        "software": {
            "umbral": "0.1.0",
            "adapter": "ibm.v2",
            "python": "3.12",
            "commit": None,
            "sdk": {"qiskit-aer": "0.18.4"},
        },
        "provider": {
            "name": "ibm_quantum",
            "plan": "open",
            "pricing_type": "free",
            "region": "us-east",
            "instance_fingerprint": "0123456789abcdef",
            "usage_remaining_seconds": 576.0,
            "usage_limit_seconds": 600.0,
        },
        "backend": {
            "name": "ibm_x",
            "num_qubits": 156,
            "version": None,
            "processor_type": None,
            "simulator": False,
        },
        "execution": {
            "shots": 100,
            "max_qubits": 5,
            "stage_approved": True,
            "initial_layout": [3, 4],
            "options": {},
        },
        "model": {
            "simulator": "qiskit-aer",
            "method": "density_matrix",
            "components": ["thermal_relaxation", "depolarizing", "readout"],
            "notes": [],
        },
        "calibration": {
            "source": "backend.properties()",
            "last_update": None,
            "qubits": {"3": {"t1_s": 1e-4, "t2_s": 1e-4}, "4": {"readout_error": 0.02}},
            "gates": [{"gate": "cx", "qubits": [3, 4], "error": 0.005, "length_s": 6.8e-8}],
        },
        "circuits": [
            {
                "name": "bell",
                "num_qubits": 2,
                "num_clbits": 2,
                "original_qasm3": QASM,
                "transpiled_qasm3": QASM,
                "layout": [3, 4],
                "active_qubits": [3, 4],
                "depth": 2,
                "ops": {"cx": 1, "h": 1},
                "reference": {
                    "evidence_class": "simulated",
                    "engine": "reference",
                    "engine_version": "1",
                    "probabilities": {"00": 0.5, "11": 0.5},
                },
                "predicted": {
                    "evidence_class": "simulated",
                    "probabilities": probabilities,
                    "expected_counts": {"00": 48, "01": 2, "10": 3, "11": 47},
                    "validation": {
                        "criterion": "prueba",
                        "metrics": {"p_ideal": 0.95},
                        "verdict": {"status": "pass", "detail": "ok", "max_error": None},
                    },
                },
            }
        ],
        "evidence": {"class": "simulated"},
    }


def test_schema_is_valid_and_simulated_only() -> None:
    schema = load_noise_prediction_schema()
    assert schema["properties"]["evidence"]["properties"]["class"] == {"const": "simulated"}
    assert schema["properties"]["backend"]["properties"]["simulator"] == {"const": False}
    validate_noise_prediction_dict(_record())


def test_round_trip_is_canonical() -> None:
    text = dumps_noise_prediction(_record())
    assert loads_noise_prediction(text) == _record()
    assert dumps_noise_prediction(loads_noise_prediction(text)) == text


def _broken(change: str) -> dict[str, Any]:
    record = copy.deepcopy(_record())
    circuit = record["circuits"][0]
    predicted = circuit["predicted"]
    if change == "width":
        predicted["probabilities"] = {"000": 1.0}
    elif change == "sum":
        predicted["probabilities"]["00"] = 0.6
    elif change == "reference":
        circuit["reference"]["probabilities"] = {"00": 0.4, "11": 0.4}
    elif change == "counts":
        predicted["expected_counts"]["00"] = 49
    elif change == "cap":
        record["execution"]["max_qubits"] = 1
    elif change == "layout":
        circuit["layout"] = [3]
    elif change == "inactive":
        circuit["layout"] = [3, 9]
    elif change == "calibration":
        del record["calibration"]["qubits"]["4"]
    elif change == "names":
        record["circuits"].append(copy.deepcopy(circuit))
    return record


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ("width", "predicted/probabilities: resultados con un ancho distinto"),
        ("sum", "predicted/probabilities: no suma 1"),
        ("reference", "reference/probabilities: no suma 1"),
        ("counts", "expected_counts: no suma execution/shots=100"),
        ("cap", "num_qubits supera execution/max_qubits"),
        ("layout", "layout: no tiene un qubit físico por qubit lógico"),
        ("inactive", "layout: qubits fuera de active_qubits"),
        ("calibration", r"faltan los qubits activos \[4\]"),
        ("names", "nombres repetidos"),
    ],
)
def test_invariants(change: str, message: str) -> None:
    with pytest.raises(NoisePredictionValidationError, match=message):
        validate_noise_prediction_dict(_broken(change))


@pytest.mark.parametrize(
    ("path", "value"),
    [
        (("evidence", "class"), "hardware_measured"),
        (("backend", "simulator"), True),
        (("model", "components"), ["zne"]),
        (("record_type",), "hardware_run"),
    ],
)
def test_schema_rejects(path: tuple[str, ...], value: Any) -> None:
    record = _record()
    target = record
    for key in path[:-1]:
        target = target[key]
    target[path[-1]] = value
    with pytest.raises(NoisePredictionValidationError):
        validate_noise_prediction_dict(record)


def test_loads_rejects_nan_and_non_objects() -> None:
    with pytest.raises(NoisePredictionValidationError, match="NaN"):
        loads_noise_prediction('{"a": NaN}')
    with pytest.raises(NoisePredictionValidationError, match="objeto JSON"):
        loads_noise_prediction("[]")
