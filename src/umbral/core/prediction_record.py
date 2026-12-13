"""Validación y serialización de registros ``noise_prediction`` (#102).

Un registro es válido si cumple ``noise_prediction.v1.schema.json`` **y** estas invariantes:

- los nombres de circuito son únicos y ningún circuito supera ``execution/max_qubits``;
- el layout tiene un qubit físico por qubit lógico y sus qubits están entre los activos;
- la distribución predicha, la referencia y las cuentas esperadas tienen tantos bits como el
  registro clásico; la distribución y la referencia suman 1 (tolerancia de
  :data:`umbral.core.contracts.PROBABILITY_TOLERANCE`) y las cuentas esperadas suman los shots;
- la calibración incluye todos los qubits activos de todos los circuitos.

Formato JSON igual que ``hardware_run``: UTF-8, claves ordenadas, sin ``NaN`` ni infinitos.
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
from umbral.core.hardware_record import _selection_invariants  # pyright: ignore[reportPrivateUsage]

__all__ = [
    "NOISE_PREDICTION_SCHEMA_VERSION",
    "NoisePredictionValidationError",
    "dumps_noise_prediction",
    "load_noise_prediction_schema",
    "loads_noise_prediction",
    "validate_noise_prediction_dict",
]

NOISE_PREDICTION_SCHEMA_VERSION = "1"


class NoisePredictionValidationError(ValueError):
    """El registro no cumple el contrato ``noise_prediction``. ``errors`` lista cada problema."""

    def __init__(self, errors: list[str]) -> None:
        self.errors = errors
        super().__init__(
            "registro noise_prediction inválido:\n" + "\n".join(f"- {e}" for e in errors)
        )


@cache
def load_noise_prediction_schema() -> Mapping[str, Any]:
    """Esquema ``noise_prediction`` empaquetado con ``umbral``."""
    name = f"noise_prediction.v{NOISE_PREDICTION_SCHEMA_VERSION}.schema.json"
    text = resources.files("umbral.core.schemas").joinpath(name).read_text("utf-8")
    schema = cast("dict[str, Any]", json.loads(text))
    Draft202012Validator.check_schema(schema)
    return schema


@cache
def _validator() -> Draft202012Validator:
    return Draft202012Validator(load_noise_prediction_schema())


def _describe(error: ValidationError) -> str:
    path = "/".join(str(p) for p in error.absolute_path) or "(raíz)"
    return f"{path}: {error.message}"


def _width_errors(prefix: str, name: str, keys: Mapping[str, Any], width: int) -> list[str]:
    if any(len(k) != width for k in keys):
        return [f"{prefix}{name}: resultados con un ancho distinto de num_clbits={width}"]
    return []


def _sums_to_one(values: Mapping[str, Any]) -> bool:
    return math.isclose(sum(float(v) for v in values.values()), 1.0, abs_tol=PROBABILITY_TOLERANCE)


def _circuit_errors(
    index: int, circuit: Mapping[str, Any], shots: int, max_qubits: int
) -> list[str]:
    prefix = f"circuits/{index}/"
    errors: list[str] = []
    width = int(circuit["num_clbits"])
    if int(circuit["num_qubits"]) > max_qubits:
        errors.append(f"{prefix}num_qubits supera execution/max_qubits")
    layout = cast("list[int]", circuit["layout"])
    if len(layout) != int(circuit["num_qubits"]):
        errors.append(f"{prefix}layout: no tiene un qubit físico por qubit lógico")
    if not set(layout) <= set(cast("list[int]", circuit["active_qubits"])):
        errors.append(f"{prefix}layout: qubits fuera de active_qubits")
    predicted = cast("Mapping[str, Any]", circuit["predicted"])
    probabilities = cast("Mapping[str, Any]", predicted["probabilities"])
    reference = cast("Mapping[str, Any]", circuit["reference"]["probabilities"])
    counts = cast("Mapping[str, Any]", predicted["expected_counts"])
    errors += _width_errors(prefix, "predicted/probabilities", probabilities, width)
    errors += _width_errors(prefix, "reference/probabilities", reference, width)
    errors += _width_errors(prefix, "predicted/expected_counts", counts, width)
    if not _sums_to_one(probabilities):
        errors.append(f"{prefix}predicted/probabilities: no suma 1")
    if not _sums_to_one(reference):
        errors.append(f"{prefix}reference/probabilities: no suma 1")
    if sum(int(v) for v in counts.values()) != shots:
        errors.append(f"{prefix}predicted/expected_counts: no suma execution/shots={shots}")
    return errors


def _invariants(data: Mapping[str, Any]) -> list[str]:
    errors: list[str] = []
    circuits = cast("list[Mapping[str, Any]]", data["circuits"])
    names = [str(c["name"]) for c in circuits]
    if len(set(names)) != len(names):
        errors.append(f"circuits: nombres repetidos {names}")
    execution = cast("Mapping[str, Any]", data["execution"])
    shots, max_qubits = int(execution["shots"]), int(execution["max_qubits"])
    for index, circuit in enumerate(circuits):
        errors += _circuit_errors(index, circuit, shots, max_qubits)
    calibrated = {int(q) for q in cast("Mapping[str, Any]", data["calibration"]["qubits"])}
    active = {int(q) for c in circuits for q in cast("list[int]", c["active_qubits"])}
    if not active <= calibrated:
        errors.append(
            f"calibration/qubits: faltan los qubits activos {sorted(active - calibrated)}"
        )
    errors += _selection_invariants(data)
    return errors


def validate_noise_prediction_dict(data: Mapping[str, Any]) -> None:
    """Lanza :class:`NoisePredictionValidationError` con todos los errores del esquema o, si el
    esquema pasa, con los de las invariantes."""
    found: list[ValidationError] = list(
        _validator().iter_errors(data)  # pyright: ignore[reportUnknownMemberType]
    )
    if found:
        ordered = sorted(found, key=lambda e: [str(p) for p in e.absolute_path])
        raise NoisePredictionValidationError([_describe(e) for e in ordered])
    errors = _invariants(data)
    if errors:
        raise NoisePredictionValidationError(errors)


def dumps_noise_prediction(data: Mapping[str, Any]) -> str:
    """Valida y serializa a JSON canónico (claves ordenadas, sin NaN/infinitos)."""
    validate_noise_prediction_dict(data)
    return json.dumps(data, ensure_ascii=False, sort_keys=True, allow_nan=False, indent=2) + "\n"


def loads_noise_prediction(text: str) -> dict[str, Any]:
    """Lee JSON, lo valida y devuelve el registro. Rechaza ``NaN`` e infinitos."""

    def _reject(token: str) -> float:
        raise NoisePredictionValidationError([f"(raíz): valor numérico no válido en JSON: {token}"])

    data = json.loads(text, parse_constant=_reject)
    if not isinstance(data, dict):
        raise NoisePredictionValidationError(["(raíz): se esperaba un objeto JSON"])
    record = cast("dict[str, Any]", data)
    validate_noise_prediction_dict(record)
    return record
