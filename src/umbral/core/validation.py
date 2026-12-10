"""Validación y serialización de resultados contra ``result.v1.schema.json`` (#24, UMBRAL-0006).

Un resultado es válido si cumple el JSON Schema **y** las invariantes de
:class:`umbral.core.contracts.Result` que el esquema no puede expresar (una semilla por
repetición). Todo resultado persistido o publicado pasa por :func:`validate_result_dict`.

Formato JSON: UTF-8, claves ordenadas, sin ``NaN`` ni infinitos (no son JSON válido).
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from functools import cache
from importlib import resources
from typing import Any, cast

from jsonschema import Draft202012Validator
from jsonschema.exceptions import ValidationError

from umbral.core.contracts import (
    RESULT_SCHEMA_VERSION,
    EngineInfo,
    JSONValue,
    Result,
    SeedTree,
    Verdict,
)

__all__ = [
    "ResultValidationError",
    "dumps_result",
    "load_schema",
    "loads_result",
    "result_from_dict",
    "result_to_dict",
    "validate_result_dict",
]

SCHEMA_FILE = f"result.v{RESULT_SCHEMA_VERSION}.schema.json"


class ResultValidationError(ValueError):
    """El registro no cumple el contrato de resultados. ``errors`` lista cada problema."""

    def __init__(self, errors: list[str]) -> None:
        self.errors = errors
        super().__init__("resultado inválido:\n" + "\n".join(f"- {e}" for e in errors))


@cache
def load_schema() -> Mapping[str, Any]:
    """Esquema de resultados de la versión actual, empaquetado con ``umbral``."""
    text = resources.files("umbral.core.schemas").joinpath(SCHEMA_FILE).read_text("utf-8")
    schema = cast("dict[str, Any]", json.loads(text))
    Draft202012Validator.check_schema(schema)
    return schema


@cache
def _validator() -> Draft202012Validator:
    return Draft202012Validator(load_schema())


def _describe(error: ValidationError) -> str:
    path = "/".join(str(p) for p in error.absolute_path) or "(raíz)"
    return f"{path}: {error.message}"


def validate_result_dict(data: Mapping[str, Any]) -> None:
    """Valida un registro (p. ej. recién leído de JSON). Lanza :class:`ResultValidationError`
    con todos los errores del esquema, o con el error de invariantes si el esquema pasa."""
    # Los stubs de jsonschema dejan una sobrecarga obsoleta de iter_errors sin tipar.
    found: list[ValidationError] = list(
        _validator().iter_errors(data)  # pyright: ignore[reportUnknownMemberType]
    )
    errors = sorted(found, key=lambda e: [str(p) for p in e.absolute_path])
    if errors:
        raise ResultValidationError([_describe(e) for e in errors])
    try:
        _build(data)
    except ValueError as exc:
        raise ResultValidationError([str(exc)]) from exc


def _build(data: Mapping[str, Any]) -> Result:
    engine = data["engine"]
    verdict = data["verdict"]
    seeds = data["seeds"]
    return Result(
        schema_version=data["schema_version"],
        run_id=data["run_id"],
        experiment_id=data["experiment_id"],
        result_kind=data["result_kind"],
        evidence_class=data["evidence_class"],
        params=data["params"],
        seeds=SeedTree(root=seeds["root"], repetitions=tuple(seeds["repetitions"])),
        environment=data["environment"],
        engine=None if engine is None else EngineInfo(**engine),
        selection_reason=data["selection_reason"],
        metrics=tuple(data["metrics"]),
        summary=data["summary"],
        verdict=Verdict(**verdict),
    )


def result_from_dict(data: Mapping[str, Any]) -> Result:
    """Valida y convierte un registro en :class:`Result`."""
    validate_result_dict(data)
    return _build(data)


def _plain(value: Any) -> JSONValue:
    """Copia profunda a tipos JSON nativos (los mapas de Result son ``MappingProxyType``)."""
    if isinstance(value, Mapping):
        items = cast("Mapping[str, Any]", value).items()
        return {str(k): _plain(v) for k, v in items}
    if isinstance(value, list | tuple):
        return [_plain(v) for v in cast("list[Any] | tuple[Any, ...]", value)]
    return cast("JSONValue", value)


def result_to_dict(result: Result) -> dict[str, JSONValue]:
    """Convierte un :class:`Result` en un registro JSON que valida contra el esquema."""
    engine = result.engine
    data: dict[str, JSONValue] = {
        "schema_version": result.schema_version,
        "run_id": result.run_id,
        "experiment_id": result.experiment_id,
        "result_kind": result.result_kind,
        "evidence_class": result.evidence_class,
        "params": _plain(result.params),
        "seeds": {"root": result.seeds.root, "repetitions": list(result.seeds.repetitions)},
        "environment": _plain(result.environment),
        "engine": None
        if engine is None
        else {
            "name": engine.name,
            "version": engine.version,
            "method": engine.method,
            "precision": engine.precision,
        },
        "selection_reason": result.selection_reason,
        "metrics": _plain(result.metrics),
        "summary": _plain(result.summary),
        "verdict": {
            "status": result.verdict.status,
            "detail": result.verdict.detail,
            "max_error": result.verdict.max_error,
        },
    }
    validate_result_dict(data)
    return data


def dumps_result(result: Result) -> str:
    """Serializa a JSON canónico (claves ordenadas, sin NaN/infinitos)."""
    return json.dumps(
        result_to_dict(result), ensure_ascii=False, sort_keys=True, allow_nan=False, indent=2
    )


def loads_result(text: str) -> Result:
    """Lee JSON, lo valida y devuelve :class:`Result`. Rechaza ``NaN`` e infinitos."""

    def _reject(token: str) -> float:
        raise ResultValidationError([f"(raíz): valor numérico no válido en JSON: {token}"])

    data = json.loads(text, parse_constant=_reject)
    if not isinstance(data, dict):
        raise ResultValidationError(["(raíz): se esperaba un objeto JSON"])
    return result_from_dict(cast("dict[str, Any]", data))
