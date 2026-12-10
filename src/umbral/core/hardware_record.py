"""Validación y serialización de registros ``hardware_run.v1`` (UMBRAL-0012).

Un registro es válido si cumple ``hardware_run.v1.schema.json`` **y** las invariantes que el
esquema no expresa:

- las cuentas y la referencia ideal tienen tantos bits como el registro clásico del circuito, y
  la referencia suma 1 (tolerancia de :data:`umbral.core.contracts.PROBABILITY_TOLERANCE`);
- un resultado terminado suma exactamente los shots pedidos;
- el circuito cabe en el límite de qubits del job y en el backend, y el layout tiene un qubit
  físico por qubit lógico;
- a partir de ``submitted`` hay un job con identificador remoto;
- ``hardware_measured`` equivale a que todas las comprobaciones de procedencia sean verdaderas.

Formato JSON igual que ``result.v1``: UTF-8, claves ordenadas, sin ``NaN`` ni infinitos.
"""

from __future__ import annotations

import json
import math
from collections.abc import Mapping
from functools import cache
from importlib import resources
from typing import Any, cast

from jsonschema import Draft202012Validator
from jsonschema.exceptions import ValidationError

from umbral.core.contracts import PROBABILITY_TOLERANCE
from umbral.core.hardware import EVIDENCE_CHECKS

__all__ = [
    "HARDWARE_RUN_SCHEMA_VERSION",
    "HardwareRunValidationError",
    "dumps_hardware_run",
    "load_hardware_run_schema",
    "loads_hardware_run",
    "validate_hardware_run_dict",
]

HARDWARE_RUN_SCHEMA_VERSION = "1"
SCHEMA_FILE = f"hardware_run.v{HARDWARE_RUN_SCHEMA_VERSION}.schema.json"


class HardwareRunValidationError(ValueError):
    """El registro no cumple el contrato ``hardware_run``. ``errors`` lista cada problema."""

    def __init__(self, errors: list[str]) -> None:
        self.errors = errors
        super().__init__("registro hardware_run inválido:\n" + "\n".join(f"- {e}" for e in errors))


@cache
def load_hardware_run_schema() -> Mapping[str, Any]:
    """Esquema ``hardware_run`` de la versión actual, empaquetado con ``umbral``."""
    text = resources.files("umbral.core.schemas").joinpath(SCHEMA_FILE).read_text("utf-8")
    schema = cast("dict[str, Any]", json.loads(text))
    Draft202012Validator.check_schema(schema)
    return schema


@cache
def _validator() -> Draft202012Validator:
    return Draft202012Validator(load_hardware_run_schema())


def _describe(error: ValidationError) -> str:
    path = "/".join(str(p) for p in error.absolute_path) or "(raíz)"
    return f"{path}: {error.message}"


def _invariants(data: Mapping[str, Any]) -> list[str]:
    errors: list[str] = []
    circuit = cast("Mapping[str, Any]", data["circuit"])
    execution = cast("Mapping[str, Any]", data["execution"])
    width = int(circuit["num_clbits"])
    num_qubits = int(circuit["num_qubits"])

    reference = cast("Mapping[str, float]", data["reference"]["probabilities"])
    if any(len(k) != width for k in reference):
        errors.append(f"reference/probabilities: claves de ancho distinto de num_clbits={width}")
    if abs(math.fsum(reference.values()) - 1.0) > PROBABILITY_TOLERANCE:
        errors.append("reference/probabilities no suma 1")

    if num_qubits > int(execution["max_qubits"]):
        errors.append("circuit/num_qubits supera execution/max_qubits")
    layout = circuit["layout"]
    if layout is not None and len(cast("list[int]", layout)) != num_qubits:
        errors.append("circuit/layout debe tener un qubit físico por qubit lógico")
    backend = data["backend"]
    if backend is not None and int(backend["num_qubits"]) < num_qubits:
        errors.append("backend/num_qubits menor que circuit/num_qubits")

    if data["status"] != "prepared" and data["job"] is None:
        errors.append(f"status {data['status']} exige un job con identificador remoto")

    result = data["result"]
    if result is not None:
        counts = cast("Mapping[str, int]", result["counts"])
        if any(len(k) != width for k in counts):
            errors.append(f"result/counts: claves de ancho distinto de num_clbits={width}")
        if data["status"] == "done" and sum(counts.values()) != int(execution["shots"]):
            errors.append("result/counts no suma execution/shots")

    evidence = cast("Mapping[str, Any]", data["evidence"])
    checks = cast("Mapping[str, bool] | None", evidence["checks"])
    verified = checks is not None and all(checks[name] for name in EVIDENCE_CHECKS)
    if (evidence["class"] == "hardware_measured") != verified:
        errors.append("evidence/class no corresponde a evidence/checks")
    return errors


def validate_hardware_run_dict(data: Mapping[str, Any]) -> None:
    """Valida un registro. Lanza :class:`HardwareRunValidationError` con todos los errores del
    esquema o, si el esquema pasa, con los de las invariantes."""
    found: list[ValidationError] = list(
        _validator().iter_errors(data)  # pyright: ignore[reportUnknownMemberType]
    )
    if found:
        ordered = sorted(found, key=lambda e: [str(p) for p in e.absolute_path])
        raise HardwareRunValidationError([_describe(e) for e in ordered])
    errors = _invariants(data)
    if errors:
        raise HardwareRunValidationError(errors)


def dumps_hardware_run(data: Mapping[str, Any]) -> str:
    """Valida y serializa a JSON canónico (claves ordenadas, sin NaN/infinitos)."""
    validate_hardware_run_dict(data)
    return json.dumps(data, ensure_ascii=False, sort_keys=True, allow_nan=False, indent=2) + "\n"


def loads_hardware_run(text: str) -> dict[str, Any]:
    """Lee JSON, lo valida y devuelve el registro. Rechaza ``NaN`` e infinitos."""

    def _reject(token: str) -> float:
        raise HardwareRunValidationError([f"(raíz): valor numérico no válido en JSON: {token}"])

    data = json.loads(text, parse_constant=_reject)
    if not isinstance(data, dict):
        raise HardwareRunValidationError(["(raíz): se esperaba un objeto JSON"])
    record = cast("dict[str, Any]", data)
    validate_hardware_run_dict(record)
    return record
