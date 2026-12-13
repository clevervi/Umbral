"""Configuración centralizada en TOML y validación de parámetros (#27).

Usa ``tomllib`` de la biblioteca estándar para cargar ficheros ``experiments/*.toml`` (tanto
catálogos con varias tablas ``[[case]]`` como configuraciones de una sola ejecución con
``[params]``) y ``jsonschema`` (Draft 2020-12) para validar parámetros frente a
:meth:`~umbral.core.contracts.Experiment.parameters_schema`.
"""

from __future__ import annotations

import math
import tomllib
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from types import MappingProxyType
from typing import Any, Final, cast

from jsonschema import Draft202012Validator
from jsonschema.exceptions import SchemaError, ValidationError

from umbral.core.contracts import (
    EngineOptions,
    EvidenceClass,
    Experiment,
    JSONValue,
    Method,
    Params,
    Precision,
    ResultKind,
)

__all__ = [
    "ConfigError",
    "ExecutionConfig",
    "ExperimentCaseConfig",
    "ExperimentConfig",
    "ParameterValidationError",
    "load_experiment_config",
    "load_experiments_dir",
    "loads_experiment_config",
    "validate_parameters",
]

_MAX_SEED: Final = 1 << 64
_VALID_METHODS: Final[frozenset[str]] = frozenset(
    {"statevector", "density-matrix", "mps", "stabilizer", "tn-contract"}
)
_VALID_PRECISIONS: Final[frozenset[str]] = frozenset({"complex64", "complex128"})
_VALID_RESULT_KINDS: Final[frozenset[str]] = frozenset({"simulated", "theoretical"})
_VALID_EVIDENCE_CLASSES: Final[frozenset[str]] = frozenset(
    {"published", "reproduced", "simulated", "estimated", "hypothesis"}
)
_EXECUTION_KEYS: Final[frozenset[str]] = frozenset(
    {
        "method",
        "precision",
        "shots",
        "repetitions",
        "root_seed",
        "engines",
        "result_kind",
        "evidence_class",
    }
)
_TOP_LEVEL_KEYS: Final[frozenset[str]] = frozenset({"experiment", "execution", "params", "case"})


class ConfigError(ValueError):
    """Error al cargar o validar una configuración de experimento."""

    def __init__(self, errors: list[str] | tuple[str, ...]) -> None:
        self.errors: tuple[str, ...] = tuple(errors)
        super().__init__("configuración inválida:\n" + "\n".join(f"- {e}" for e in self.errors))


class ParameterValidationError(ConfigError):
    """Los parámetros del experimento no cumplen ``Experiment.parameters_schema()``."""


def _freeze_json(value: Any) -> JSONValue:
    if isinstance(value, bool) or value is None or isinstance(value, str | int):
        return value
    if isinstance(value, float):
        if not math.isfinite(value):
            raise ConfigError([f"valor numérico no finito no admitido: {value!r}"])
        return value
    if isinstance(value, list | tuple):
        return [_freeze_json(item) for item in cast("list[Any] | tuple[Any, ...]", value)]
    if isinstance(value, Mapping):
        return {str(k): _freeze_json(v) for k, v in cast("Mapping[str, Any]", value).items()}
    raise ConfigError([f"tipo no serializable a JSON en configuración: {type(value).__name__}"])


def _freeze_mapping(mapping: Mapping[str, Any]) -> Mapping[str, JSONValue]:
    return MappingProxyType({str(k): _freeze_json(v) for k, v in mapping.items()})


def _plain_json(value: Any) -> Any:
    if isinstance(value, Mapping):
        return {str(k): _plain_json(v) for k, v in cast("Mapping[str, Any]", value).items()}
    if isinstance(value, list | tuple):
        return [_plain_json(v) for v in cast("list[Any] | tuple[Any, ...]", value)]
    return value


def _check_int(name: str, value: Any, *, minimum: int = 0, maximum: int | None = None) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise ConfigError([f"{name} debe ser un entero"])
    if value < minimum or (maximum is not None and value > maximum):
        bound = f"[{minimum}, {maximum}]" if maximum is not None else f">= {minimum}"
        raise ConfigError([f"{name} fuera de rango ({bound}): {value}"])
    return value


@dataclass(frozen=True, slots=True)
class ExecutionConfig:
    """Opciones de ejecución declaradas en TOML o en Python."""

    method: Method = "statevector"
    precision: Precision = "complex128"
    shots: int | None = None
    repetitions: int = 1
    root_seed: int = 0
    engines: tuple[str, ...] = ("reference",)
    result_kind: ResultKind = "simulated"
    evidence_class: EvidenceClass = "simulated"

    def __post_init__(self) -> None:
        if self.method not in _VALID_METHODS:
            raise ConfigError([f"execution.method no admitido: {self.method!r}"])
        if self.precision not in _VALID_PRECISIONS:
            raise ConfigError([f"execution.precision no admitida: {self.precision!r}"])
        if self.shots is not None:
            _check_int("execution.shots", self.shots, minimum=1)
        _check_int("execution.repetitions", self.repetitions, minimum=1)
        _check_int("execution.root_seed", self.root_seed, minimum=0, maximum=_MAX_SEED - 1)
        if not self.engines or any(
            not isinstance(e, str) or not e.strip()  # pyright: ignore[reportUnnecessaryIsInstance]
            for e in self.engines
        ):
            raise ConfigError(["execution.engines debe contener al menos un nombre de motor"])
        if self.result_kind not in _VALID_RESULT_KINDS:
            raise ConfigError(
                [
                    f"execution.result_kind no admitido en Core: {self.result_kind!r} "
                    "(solo 'simulated' o 'theoretical')"
                ]
            )
        if self.evidence_class not in _VALID_EVIDENCE_CLASSES:
            raise ConfigError([f"execution.evidence_class no admitida: {self.evidence_class!r}"])

    def engine_options(self) -> EngineOptions:
        """Convierte las opciones de simulación en :class:`EngineOptions`."""
        return EngineOptions(method=self.method, precision=self.precision, shots=self.shots)


@dataclass(frozen=True, slots=True)
class ExperimentCaseConfig:
    """Un caso ``[[case]]`` con sus parámetros y sus opciones de ejecución."""

    params: Params
    execution: ExecutionConfig = field(default_factory=ExecutionConfig)
    name: str | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "params", _freeze_mapping(self.params))
        if self.name is not None and not self.name.strip():
            raise ConfigError(["case.name no puede estar vacío"])


@dataclass(frozen=True, slots=True)
class ExperimentConfig:
    """Configuración declarativa cargada desde un archivo TOML de experimento."""

    experiment_id: str
    metadata: Mapping[str, JSONValue] = field(default_factory=lambda: MappingProxyType({}))
    execution: ExecutionConfig = field(default_factory=ExecutionConfig)
    params: Params | None = None
    cases: tuple[ExperimentCaseConfig, ...] = ()
    source: Path | None = None

    def __post_init__(self) -> None:
        if not self.experiment_id or not self.experiment_id.strip():
            raise ConfigError(["experiment.id no puede estar vacío"])
        object.__setattr__(self, "metadata", _freeze_mapping(self.metadata))
        if self.params is not None:
            object.__setattr__(self, "params", _freeze_mapping(self.params))


def _parse_execution(
    raw: Mapping[str, Any], base: ExecutionConfig | None = None, *, prefix: str = "execution"
) -> ExecutionConfig:
    unknown = sorted(set(raw) - _EXECUTION_KEYS)
    if unknown:
        raise ConfigError([f"{prefix}: claves desconocidas {unknown}"])
    defaults = ExecutionConfig() if base is None else base
    engines_raw = raw.get("engines")
    if engines_raw is None:
        engines = defaults.engines
    elif isinstance(engines_raw, list) and all(
        isinstance(e, str) and e.strip() for e in cast("list[Any]", engines_raw)
    ):
        engines = tuple(cast("list[str]", engines_raw))
    else:
        raise ConfigError([f"{prefix}.engines debe ser una lista no vacía de cadenas"])
    return ExecutionConfig(
        method=cast("Method", raw.get("method", defaults.method)),
        precision=cast("Precision", raw.get("precision", defaults.precision)),
        shots=cast("int | None", raw.get("shots", defaults.shots)),
        repetitions=cast("int", raw.get("repetitions", defaults.repetitions)),
        root_seed=cast("int", raw.get("root_seed", defaults.root_seed)),
        engines=engines,
        result_kind=cast("ResultKind", raw.get("result_kind", defaults.result_kind)),
        evidence_class=cast("EvidenceClass", raw.get("evidence_class", defaults.evidence_class)),
    )


def _parse_cases(
    raw_cases: Any, defaults: ExecutionConfig
) -> tuple[ExperimentCaseConfig, ...]:
    if not isinstance(raw_cases, list) or not raw_cases:
        raise ConfigError(["[[case]] debe ser una lista no vacía de tablas"])
    parsed: list[ExperimentCaseConfig] = []
    for idx, item in enumerate(cast("list[Any]", raw_cases)):
        if not isinstance(item, dict):
            raise ConfigError([f"case[{idx}] debe ser una tabla TOML"])
        table = cast("dict[str, Any]", item)
        exec_overrides = {k: v for k, v in table.items() if k in _EXECUTION_KEYS}
        case_name = table.get("name")
        if case_name is not None and not isinstance(case_name, str):
            raise ConfigError([f"case[{idx}].name debe ser una cadena"])
        case_params = {
            k: v for k, v in table.items() if k not in _EXECUTION_KEYS and k != "name"
        }
        parsed.append(
            ExperimentCaseConfig(
                params=case_params,
                execution=_parse_execution(exec_overrides, defaults, prefix=f"case[{idx}]"),
                name=case_name,
            )
        )
    return tuple(parsed)


def loads_experiment_config(text: str, *, source: Path | None = None) -> ExperimentConfig:
    """Analiza una configuración de experimento en formato TOML (``tomllib`` de la stdlib)."""
    try:
        data = tomllib.loads(text)
    except tomllib.TOMLDecodeError as exc:
        raise ConfigError([f"TOML inválido: {exc}"]) from exc
    unknown_top = sorted(set(data) - _TOP_LEVEL_KEYS)
    if unknown_top:
        raise ConfigError([f"secciones de nivel superior desconocidas: {unknown_top}"])
    exp_section = data.get("experiment")
    if not isinstance(exp_section, dict):
        raise ConfigError(["falta la tabla [experiment]"])
    exp_table = cast("dict[str, Any]", exp_section)
    exp_id = exp_table.get("id")
    if not isinstance(exp_id, str) or not exp_id.strip():
        raise ConfigError(["[experiment].id debe ser una cadena no vacía"])
    metadata = {k: v for k, v in exp_table.items() if k != "id"}

    exec_section = data.get("execution")
    if exec_section is not None and not isinstance(exec_section, dict):
        raise ConfigError(["[execution] debe ser una tabla TOML"])
    execution = _parse_execution(cast("dict[str, Any]", exec_section or {}))

    params_section = data.get("params")
    if params_section is not None and not isinstance(params_section, dict):
        raise ConfigError(["[params] debe ser una tabla TOML"])
    raw_cases = data.get("case")
    if params_section is not None and raw_cases is not None:
        raise ConfigError(["no combines [params] y [[case]] en el mismo archivo"])
    cases = _parse_cases(raw_cases, execution) if raw_cases is not None else ()
    params: Params | None = (
        _freeze_mapping(cast("dict[str, Any]", params_section))
        if params_section is not None
        else None
    )
    return ExperimentConfig(
        experiment_id=exp_id,
        metadata=metadata,
        execution=execution,
        params=params,
        cases=cases,
        source=source,
    )


def load_experiment_config(path: Path) -> ExperimentConfig:
    """Lee un archivo ``.toml`` de experimento desde disco."""
    return loads_experiment_config(path.read_text(encoding="utf-8"), source=path)


def load_experiments_dir(directory: Path) -> dict[str, ExperimentConfig]:
    """Carga todos los ``*.toml`` de ``directory`` indexados por ``experiment_id``."""
    if not directory.is_dir():
        raise ConfigError([f"directorio de experimentos no encontrado: {directory}"])
    configs: dict[str, ExperimentConfig] = {}
    for path in sorted(directory.glob("*.toml")):
        cfg = load_experiment_config(path)
        if cfg.experiment_id in configs:
            first = configs[cfg.experiment_id].source
            raise ConfigError(
                [f"experiment.id duplicado {cfg.experiment_id!r} en {first} y {path}"]
            )
        configs[cfg.experiment_id] = cfg
    return configs


def _describe_error(error: ValidationError) -> str:
    path = "/".join(str(p) for p in error.absolute_path) or "(raíz)"
    return f"{path}: {error.message}"


def validate_parameters(experiment: Experiment, params: Params) -> Params:
    """Valida ``params`` contra ``experiment.parameters_schema()`` (JSON Schema 2020-12).

    Devuelve una vista inmutable de los parámetros validados o lanza
    :class:`ParameterValidationError` con todos los errores ordenados.
    """
    if not isinstance(params, Mapping):  # pyright: ignore[reportUnnecessaryIsInstance]
        raise ParameterValidationError(["(raíz): los parámetros deben ser un mapeo"])
    plain_schema = _plain_json(experiment.parameters_schema())
    try:
        Draft202012Validator.check_schema(plain_schema)
    except SchemaError as exc:
        raise ParameterValidationError([f"esquema de parámetros inválido: {exc.message}"]) from exc
    plain_params = _plain_json(params)
    validator = Draft202012Validator(plain_schema)
    found: list[ValidationError] = list(
        validator.iter_errors(plain_params)  # pyright: ignore[reportUnknownMemberType]
    )
    if found:
        ordered = sorted(found, key=lambda e: [str(p) for p in e.absolute_path])
        raise ParameterValidationError([_describe_error(e) for e in ordered])
    return _freeze_mapping(plain_params)
