"""Fixtures compartidas por las pruebas de hardware (sin red ni credenciales reales)."""

from __future__ import annotations

import copy
from collections.abc import Callable
from typing import Any

import pytest

type RecordFactory = Callable[..., dict[str, Any]]

BELL_QASM3 = (
    'OPENQASM 3.0;\ninclude "stdgates.inc";\nqubit[2] q;\nbit[2] c;\n'
    "h q[0];\ncx q[0], q[1];\nc[0] = measure q[0];\nc[1] = measure q[1];\n"
)
FINGERPRINT = "0123456789abcdef"


def _measured_record() -> dict[str, Any]:
    return {
        "schema_version": "1",
        "record_type": "hardware_run",
        "run_id": "01938a2b-0000-7000-8000-000000000001",
        "experiment_id": "ghz.v1",
        "params": {"n": 2},
        "status": "done",
        "timestamps": {
            "prepared": "2026-12-10T12:00:00Z",
            "account_checked": "2026-12-10T12:00:01Z",
            "submitted": "2026-12-10T12:00:02Z",
            "finished": "2026-12-10T12:05:00.250Z",
            "validated": "2026-12-10T12:05:01Z",
        },
        "software": {
            "umbral": "0.0.0",
            "adapter": "ibm.v1",
            "python": "3.12.0",
            "commit": "abc1234",
            "sdk": {"qiskit": "2.3.0", "qiskit-ibm-runtime": "0.52.1"},
        },
        "provider": {
            "name": "ibm_quantum",
            "plan": "open",
            "pricing_type": "free",
            "region": "us-east",
            "instance_fingerprint": FINGERPRINT,
            "usage_remaining_seconds": 540.0,
            "usage_limit_seconds": 600.0,
        },
        "backend": {
            "name": "ibm_fake_heron",
            "num_qubits": 133,
            "version": "1.2.3",
            "processor_type": "Heron r2",
            "simulator": False,
        },
        "execution": {
            "shots": 1024,
            "max_execution_time_s": 30,
            "max_qubits": 5,
            "options": {"optimization_level": 1},
        },
        "circuit": {
            "name": "ghz2",
            "num_qubits": 2,
            "num_clbits": 2,
            "original_qasm3": BELL_QASM3,
            "transpiled_qasm3": BELL_QASM3,
            "layout": [5, 6],
            "depth": 4,
            "ops": {"cz": 1, "measure": 2, "rz": 2, "sx": 1},
        },
        "job": {
            "id": "d1abcdef0123456789",
            "provider_status": "DONE",
            "error": None,
            "timestamps": {
                "created": "2026-12-10T12:00:02Z",
                "running": "2026-12-10T12:04:50Z",
                "finished": "2026-12-10T12:05:00Z",
            },
            "qpu_seconds": 2.0,
            "tags": ["umbral-exp-bell"],
        },
        "calibration": {"qubits": {"5": {"t1_s": 1e-4}}},
        "result": {"counts": {"00": 500, "11": 480, "01": 20, "10": 24}},
        "reference": {
            "evidence_class": "simulated",
            "engine": "reference",
            "engine_version": "1",
            "probabilities": {"00": 0.5, "11": 0.5},
        },
        "validation": {
            "criterion": "P(0...0 o 1...1) con IC de Wilson 95 % por encima de 0.5",
            "metrics": {"tvd": 0.043, "hellinger_fidelity": 0.957},
            "verdict": {"status": "pass", "detail": "ok", "max_error": 0.043},
        },
        "evidence": {
            "class": "hardware_measured",
            "checks": {
                "plan_verified": True,
                "instance_matches": True,
                "job_done": True,
                "backend_matches": True,
                "backend_physical": True,
                "executed_timestamp": True,
                "qpu_usage_positive": True,
            },
        },
    }


def _set(record: dict[str, Any], path: str, value: Any) -> None:
    node = record
    keys = path.split(".")
    for key in keys[:-1]:
        node = node[key]
    if value is _DELETE:
        del node[keys[-1]]
    else:
        node[keys[-1]] = value


_DELETE = object()


@pytest.fixture
def make_record() -> RecordFactory:
    """Devuelve un registro ``hardware_measured`` válido con cambios por ruta punteada.

    ``make_record(**{"backend.simulator": True})`` cambia un campo; el valor ``DELETE`` lo borra.
    """

    def factory(**changes: Any) -> dict[str, Any]:
        record = copy.deepcopy(_measured_record())
        for path, value in changes.items():
            _set(record, path, value)
        return record

    return factory


@pytest.fixture
def delete() -> object:
    return _DELETE
