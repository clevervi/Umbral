"""Validación y serialización de registros ``hardware_run`` (UMBRAL-0012).

Versiones:

- ``v2`` (actual, #96): un job con uno o varios circuitos (``circuits``), cada uno con su QASM,
  referencia, cuentas y validación; job, proveedor, backend, calibración y evidencia comunes, y
  un veredicto opcional del experimento completo (``analysis``).
- ``v1``: un solo circuito (``circuit``, ``result``, ``reference``, ``validation``). Sigue siendo
  válido para leer los registros ya publicados; :func:`upgrade_hardware_run` lo convierte a v2.

Un registro es válido si cumple el esquema de su versión **y** las invariantes que el esquema no
expresa, para cada circuito:

- las cuentas y la referencia ideal tienen tantos bits como el registro clásico del circuito, y
  la referencia suma 1 (tolerancia de :data:`umbral.core.contracts.PROBABILITY_TOLERANCE`);
- un resultado terminado suma exactamente los shots pedidos;
- el circuito cabe en el límite de qubits del job y en el backend, y el layout tiene un qubit
  físico por qubit lógico;
- (v2) los nombres de circuito son únicos, no hay más circuitos que ``max_circuits``, el layout
  inicial compartido tiene tantos qubits como el circuito más ancho, y hay cuentas de todos los
  circuitos o de ninguno (una validación exige sus cuentas);
- (v2) la estimación de coste, si existe, corresponde al lote (circuitos del experimento más
  los de calibración de lectura): mismos PUB y shots, ejecuciones = PUB · shots y segundos =
  sobrecoste + coste por ejecución · ejecuciones;
- (v2) la calibración de lectura, si existe, tiene preparaciones del mismo ancho que sus qubits,
  nombres únicos, cuentas de todos sus circuitos o de ninguno (y solo si los circuitos del
  experimento tienen las suyas), y una matriz por qubit calibrado; una versión mitigada exige
  cuentas, matrices y cuasiprobabilidades que sumen 1 con el ancho del circuito, y el análisis
  mitigado del experimento (``analysis_mitigated``, #104) exige la versión mitigada de todos;
- a partir de ``submitted`` hay un job con identificador remoto;
- ``hardware_measured`` equivale a que todas las comprobaciones de procedencia sean verdaderas.

Formato JSON igual que ``result.v1``: UTF-8, claves ordenadas, sin ``NaN`` ni infinitos.
"""

from __future__ import annotations

import copy
import json
import math
from collections.abc import Mapping, Sequence
from functools import cache
from importlib import resources
from typing import Any, cast

from jsonschema import Draft202012Validator
from jsonschema.exceptions import ValidationError

from umbral.core.contracts import PROBABILITY_TOLERANCE
from umbral.core.hardware import ALLOWED_DD_SEQUENCES, EVIDENCE_CHECKS

__all__ = [
    "HARDWARE_RUN_SCHEMA_VERSION",
    "SUPPORTED_SCHEMA_VERSIONS",
    "HardwareRunValidationError",
    "dumps_hardware_run",
    "load_hardware_run_schema",
    "loads_hardware_run",
    "upgrade_hardware_run",
    "validate_hardware_run_dict",
]

HARDWARE_RUN_SCHEMA_VERSION = "2"
"""Versión con la que se escriben los registros nuevos."""

SUPPORTED_SCHEMA_VERSIONS: tuple[str, ...] = ("1", "2")
"""Versiones que se pueden leer y validar."""


class HardwareRunValidationError(ValueError):
    """El registro no cumple el contrato ``hardware_run``. ``errors`` lista cada problema."""

    def __init__(self, errors: list[str]) -> None:
        self.errors = errors
        super().__init__("registro hardware_run inválido:\n" + "\n".join(f"- {e}" for e in errors))


@cache
def load_hardware_run_schema(version: str = HARDWARE_RUN_SCHEMA_VERSION) -> Mapping[str, Any]:
    """Esquema ``hardware_run`` de ``version`` (por defecto la actual), empaquetado con
    ``umbral``.

    Raises:
        ValueError: versión no admitida.
    """
    if version not in SUPPORTED_SCHEMA_VERSIONS:
        raise ValueError(f"versión de hardware_run no admitida: {version!r}")
    name = f"hardware_run.v{version}.schema.json"
    text = resources.files("umbral.core.schemas").joinpath(name).read_text("utf-8")
    schema = cast("dict[str, Any]", json.loads(text))
    Draft202012Validator.check_schema(schema)
    return schema


@cache
def _validator(version: str) -> Draft202012Validator:
    return Draft202012Validator(load_hardware_run_schema(version))


def _describe(error: ValidationError) -> str:
    path = "/".join(str(p) for p in error.absolute_path) or "(raíz)"
    return f"{path}: {error.message}"


def _circuit_invariants(
    circuit: Mapping[str, Any], data: Mapping[str, Any], prefix: str, data_prefix: str
) -> list[str]:
    """Invariantes de un circuito con sus claves ``reference`` y ``result``. ``prefix`` es la
    ruta del circuito (``circuit/`` en v1, ``circuits/i/`` en v2) y ``data_prefix`` la de su
    referencia y resultado (la raíz en v1), para los mensajes."""
    errors: list[str] = []
    execution = cast("Mapping[str, Any]", data["execution"])
    reference = cast("Mapping[str, float]", circuit["reference"]["probabilities"])
    result = cast("Mapping[str, Any] | None", circuit["result"])
    reference_path = f"{data_prefix}reference/probabilities"
    result_path = f"{data_prefix}result/counts"
    width = int(circuit["num_clbits"])
    num_qubits = int(circuit["num_qubits"])

    if any(len(k) != width for k in reference):
        errors.append(f"{reference_path}: claves de ancho distinto de num_clbits={width}")
    if abs(math.fsum(reference.values()) - 1.0) > PROBABILITY_TOLERANCE:
        errors.append(f"{reference_path} no suma 1")

    if num_qubits > int(execution["max_qubits"]):
        errors.append(f"{prefix}num_qubits supera execution/max_qubits")
    layout = circuit["layout"]
    if layout is not None and len(cast("list[int]", layout)) != num_qubits:
        errors.append(f"{prefix}layout debe tener un qubit físico por qubit lógico")
    backend = data["backend"]
    if backend is not None and int(backend["num_qubits"]) < num_qubits:
        errors.append(f"backend/num_qubits menor que {prefix}num_qubits")

    if result is not None:
        counts = cast("Mapping[str, int]", result["counts"])
        if any(len(k) != width for k in counts):
            errors.append(f"{result_path}: claves de ancho distinto de num_clbits={width}")
        if data["status"] == "done" and sum(counts.values()) != int(execution["shots"]):
            errors.append(f"{result_path} no suma execution/shots")
    return errors


def _common_invariants(data: Mapping[str, Any]) -> list[str]:
    errors: list[str] = []
    if data["status"] != "prepared" and data["job"] is None:
        errors.append(f"status {data['status']} exige un job con identificador remoto")
    evidence = cast("Mapping[str, Any]", data["evidence"])
    checks = cast("Mapping[str, bool] | None", evidence["checks"])
    verified = checks is not None and all(checks[name] for name in EVIDENCE_CHECKS)
    if (evidence["class"] == "hardware_measured") != verified:
        errors.append("evidence/class no corresponde a evidence/checks")
    return errors


def _invariants_v1(data: Mapping[str, Any]) -> list[str]:
    circuit = {**data["circuit"], "reference": data["reference"], "result": data["result"]}
    return _circuit_invariants(circuit, data, "circuit/", "") + _common_invariants(data)


def _invariants_v2(data: Mapping[str, Any]) -> list[str]:
    errors: list[str] = []
    circuits = cast("Sequence[Mapping[str, Any]]", data["circuits"])
    execution = cast("Mapping[str, Any]", data["execution"])
    if len(circuits) > int(execution["max_circuits"]):
        errors.append("circuits: más circuitos que execution/max_circuits")
    names = [str(c["name"]) for c in circuits]
    if len(set(names)) != len(names):
        errors.append("circuits: nombres de circuito repetidos")
    initial = cast("list[int] | None", execution["initial_layout"])
    if initial is not None and len(initial) != max(int(c["num_qubits"]) for c in circuits):
        errors.append("execution/initial_layout debe cubrir el circuito más ancho")
    with_result = [c["result"] is not None for c in circuits]
    if any(with_result) and not all(with_result):
        errors.append("circuits: hay resultado de unos circuitos y de otros no")
    for index, circuit in enumerate(circuits):
        prefix = f"circuits/{index}/"
        errors += _circuit_invariants(circuit, data, prefix, prefix)
        if circuit["validation"] is not None and circuit["result"] is None:
            errors.append(f"{prefix}validation exige {prefix}result")
    if data["analysis"] is not None and not all(with_result):
        errors.append("analysis exige el resultado de todos los circuitos")
    errors += _cost_invariants(data)
    errors += _options_invariants(data)
    errors += _quota_after_invariants(data)
    errors += _readout_invariants(data, any(with_result))
    errors += _selection_invariants(data)
    return errors + _common_invariants(data)


def _readout(data: Mapping[str, Any]) -> Mapping[str, Any] | None:
    return cast("Mapping[str, Any] | None", data.get("readout_mitigation"))


def _readout_invariants(data: Mapping[str, Any], measured: bool) -> list[str]:
    readout = _readout(data)
    circuits = cast("Sequence[Mapping[str, Any]]", data["circuits"])
    mitigated = [i for i, c in enumerate(circuits) if c.get("mitigated") is not None]
    if readout is None:
        errors = [f"circuits/{i}/mitigated exige readout_mitigation" for i in mitigated]
        if data.get("analysis_mitigated") is not None:
            errors.append("analysis_mitigated exige readout_mitigation")
        return errors
    errors = _calibration_invariants(data, readout, measured)
    assignment = readout["assignment"]
    for index in mitigated:
        circuit = circuits[index]
        quasi = cast("Mapping[str, float]", circuit["mitigated"]["quasi_probabilities"])
        prefix = f"circuits/{index}/mitigated"
        if circuit["result"] is None or assignment is None:
            errors.append(f"{prefix} exige el resultado del circuito y las matrices")
        if any(len(k) != int(circuit["num_clbits"]) for k in quasi):
            errors.append(f"{prefix}: claves de ancho distinto de num_clbits")
        if abs(math.fsum(quasi.values()) - 1.0) > PROBABILITY_TOLERANCE:
            errors.append(f"{prefix}: las cuasiprobabilidades no suman 1")
    if data.get("analysis_mitigated") is not None and len(mitigated) != len(circuits):
        errors.append("analysis_mitigated exige la versión mitigada de todos los circuitos")
    return errors


def _calibration_invariants(
    data: Mapping[str, Any], readout: Mapping[str, Any], measured: bool
) -> list[str]:
    errors: list[str] = []
    circuits = cast("Sequence[Mapping[str, Any]]", data["circuits"])
    calibration = cast("Sequence[Mapping[str, Any]]", readout["circuits"])
    widths = {len(str(c["prepared"])) for c in calibration}
    qubits = cast("list[int] | None", readout["qubits"])
    if len(widths) != 1 or (qubits is not None and widths != {len(qubits)}):
        errors.append("readout_mitigation: preparaciones de ancho distinto al de qubits")
    names = [str(c["name"]) for c in calibration]
    if len(set(names)) != len(names) or set(names) & {str(c["name"]) for c in circuits}:
        errors.append("readout_mitigation/circuits: nombres repetidos")
    with_counts = [c["counts"] is not None for c in calibration]
    if any(with_counts) != all(with_counts) or any(with_counts) != measured:
        errors.append("readout_mitigation: cuentas de todos los PUB del job o de ninguno")
    shots = int(data["execution"]["shots"])
    for index, entry in enumerate(calibration):
        counts = cast("Mapping[str, int] | None", entry["counts"])
        if counts is None:
            continue
        if any(len(k) != len(str(entry["prepared"])) for k in counts):
            errors.append(f"readout_mitigation/circuits/{index}/counts: ancho distinto")
        if data["status"] == "done" and sum(counts.values()) != shots:
            errors.append(f"readout_mitigation/circuits/{index}/counts no suma execution/shots")
    assignment = cast("Sequence[Mapping[str, Any]] | None", readout["assignment"])
    if assignment is not None:
        if not all(with_counts) or qubits is None:
            errors.append("readout_mitigation/assignment exige las cuentas de calibración")
        elif [int(a["qubit"]) for a in assignment] != qubits:
            errors.append("readout_mitigation/assignment: una matriz por qubit, en su orden")
    return errors


def _options_invariants(data: Mapping[str, Any]) -> list[str]:
    options = cast("Mapping[str, Any]", data["execution"]["options"])
    errors: list[str] = []
    rep_delay = options.get("rep_delay")
    if rep_delay is not None and (
        isinstance(rep_delay, bool)
        or not isinstance(rep_delay, int | float)
        or not math.isfinite(float(rep_delay))
        or float(rep_delay) < 0.0
    ):
        errors.append("execution/options/rep_delay debe ser finito y >= 0")
    dd_sequence = options.get("dd_sequence")
    if dd_sequence is not None:
        if options.get("dynamical_decoupling") is not True:
            errors.append("execution/options/dd_sequence exige dynamical_decoupling=True")
        if dd_sequence not in ALLOWED_DD_SEQUENCES:
            errors.append(f"execution/options/dd_sequence no admitida: {dd_sequence!r}")
    return errors


def _quota_after_invariants(data: Mapping[str, Any]) -> list[str]:
    quota = cast("Mapping[str, Any] | None", data.get("quota_after"))
    if quota is None:
        return []
    errors: list[str] = []
    remaining = quota["usage_remaining_seconds"]
    delta = quota["delta_seconds"]
    error = quota["error"]
    if error is not None:
        if remaining is not None or delta is not None:
            errors.append("quota_after: con error, usage_remaining_seconds y delta deben ser null")
        return errors
    if remaining is None:
        errors.append("quota_after: sin error exige usage_remaining_seconds")
        return errors
    provider = cast("Mapping[str, Any] | None", data.get("provider"))
    if provider is not None:
        expected = float(provider["usage_remaining_seconds"]) - float(remaining)
        if delta is None or not math.isclose(float(delta), expected, abs_tol=1e-6):
            errors.append("quota_after/delta_seconds no corresponde a la diferencia de cuota")
    elif delta is not None:
        errors.append("quota_after/delta_seconds exige provider")
    return errors


def _selection_invariants(data: Mapping[str, Any]) -> list[str]:
    """Invariantes del bloque opcional ``layout_selection`` (#99)."""
    selection = cast("Mapping[str, Any] | None", data.get("layout_selection"))
    if selection is None:
        return []
    errors: list[str] = []
    chosen = cast("Mapping[str, Any]", selection["chosen"])
    backend = cast("Mapping[str, Any] | None", data.get("backend"))
    if backend is None or str(chosen["backend"]) != str(backend["name"]):
        errors.append("layout_selection/chosen/backend no coincide con backend/name")
    circuits = cast("Sequence[Mapping[str, Any]]", data["circuits"])
    if str(selection["reference_circuit"]) not in {str(c["name"]) for c in circuits}:
        errors.append("layout_selection/reference_circuit no está en circuits")
    widest = max(int(c["num_qubits"]) for c in circuits)
    chosen_layout = cast("list[int]", chosen["layout"])
    if len(chosen_layout) != widest or len(cast("list[int]", chosen["final_layout"])) != widest:
        errors.append("layout_selection/chosen/layout debe cubrir el circuito más ancho")
    initial = cast("list[int] | None", data["execution"].get("initial_layout"))
    if initial is not None and chosen_layout != initial:
        errors.append("layout_selection/chosen/layout no coincide con execution/initial_layout")
    chosen_score = float(chosen["score"])
    chosen_factors = cast("Mapping[str, float]", chosen["factors"])
    expected_score = math.prod(float(v) for v in chosen_factors.values())
    if not math.isclose(chosen_score, expected_score, abs_tol=1e-9):
        errors.append("layout_selection/chosen/score no coincide con el producto de factors")
    for index, item in enumerate(cast("Sequence[Mapping[str, Any]]", selection["discarded"])):
        score = item["score"]
        factors = cast("Mapping[str, float] | None", item["factors"])
        if (score is None) != (factors is None):
            errors.append(f"layout_selection/discarded/{index}: score y factors deben ir juntos")
            continue
        if score is not None and factors is not None:
            if round(float(score), 12) > round(chosen_score, 12):
                errors.append(f"layout_selection/discarded/{index}/score supera a chosen/score")
            expected = math.prod(float(v) for v in factors.values())
            if not math.isclose(float(score), expected, abs_tol=1e-9):
                errors.append(f"layout_selection/discarded/{index}/score no coincide con factors")
    return errors


def _cost_invariants(data: Mapping[str, Any]) -> list[str]:
    cost = cast("Mapping[str, Any] | None", data.get("cost_estimate"))
    if cost is None:
        return []
    errors: list[str] = []
    circuits, shots = int(cost["circuits"]), int(cost["shots"])
    readout = _readout(data)
    pubs = len(data["circuits"]) + (len(readout["circuits"]) if readout else 0)
    if circuits != pubs or shots != int(data["execution"]["shots"]):
        errors.append("cost_estimate no corresponde a los circuitos y shots del registro")
    if int(cost["executions"]) != circuits * shots:
        errors.append("cost_estimate/executions debe ser circuits · shots")
    limit = data["execution"].get("max_executions")
    if limit is not None and int(cost["executions"]) > int(limit):
        errors.append("cost_estimate/executions supera execution/max_executions")
    total_us = int(cost["overhead_us"]) + int(cost["per_execution_us"]) * circuits * shots
    if not math.isclose(float(cost["seconds"]), total_us / 1_000_000, abs_tol=1e-9):
        errors.append("cost_estimate/seconds no corresponde a la fórmula")
    return errors


def _version(data: Mapping[str, Any]) -> str:
    version = data.get("schema_version")
    if version not in SUPPORTED_SCHEMA_VERSIONS:
        admitted = ", ".join(SUPPORTED_SCHEMA_VERSIONS)
        raise HardwareRunValidationError(
            [f"schema_version: {version!r} no admitida (admitidas: {admitted})"]
        )
    return str(version)


def validate_hardware_run_dict(data: Mapping[str, Any]) -> None:
    """Valida un registro de cualquier versión admitida. Lanza
    :class:`HardwareRunValidationError` con todos los errores del esquema o, si el esquema
    pasa, con los de las invariantes."""
    version = _version(data)
    found: list[ValidationError] = list(
        _validator(version).iter_errors(data)  # pyright: ignore[reportUnknownMemberType]
    )
    if found:
        ordered = sorted(found, key=lambda e: [str(p) for p in e.absolute_path])
        raise HardwareRunValidationError([_describe(e) for e in ordered])
    errors = _invariants_v1(data) if version == "1" else _invariants_v2(data)
    if errors:
        raise HardwareRunValidationError(errors)


def upgrade_hardware_run(data: Mapping[str, Any]) -> dict[str, Any]:
    """Copia validada del registro en la versión actual (v2). Un v1 pasa a ser un lote de un
    circuito: ``circuit``, ``reference``, ``result`` y ``validation`` forman ``circuits[0]``,
    ``max_circuits`` vale 1, el layout inicial (que v1 no guardaba) queda ``null`` y no hay
    ``analysis``. No inventa datos: todo lo demás se copia tal cual."""
    validate_hardware_run_dict(data)
    record = copy.deepcopy(dict(data))
    if record["schema_version"] == HARDWARE_RUN_SCHEMA_VERSION:
        return record
    circuit = record.pop("circuit")
    circuit.update(
        reference=record.pop("reference"),
        result=record.pop("result"),
        validation=record.pop("validation"),
    )
    record["schema_version"] = HARDWARE_RUN_SCHEMA_VERSION
    record["circuits"] = [circuit]
    record["execution"].update(max_circuits=1, initial_layout=None)
    record["analysis"] = None
    validate_hardware_run_dict(record)
    return record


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
