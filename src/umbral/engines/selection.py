"""Selección determinista y explicable de backend y método (#37).

Evalúa en orden una tabla declarativa de reglas en TOML (:data:`DEFAULT_RULES_FILE`, cargable
también desde cualquier fichero personalizado) comprobando en cada candidata:

1. Características del circuito (:class:`CircuitFeatures`: número de qubits, profundidad,
   propiedad Clifford y si se pidieron ``shots``).
2. Restricciones pedidas por el llamador (:class:`SelectionConstraints`: método, precisión,
   ``shots``, límite de memoria explícito).
3. Disponibilidad del adaptador en :class:`~umbral.engines.base.EngineRegistry`.
4. Capacidades declaradas por el motor (:meth:`EngineAdapter.capabilities`).
5. Presupuesto de memoria: **nunca** selecciona un motor cuya memoria estimada supere el
   presupuesto disponible ni cuya :class:`ResourceEstimate` sea no factible.

Cada decisión devuelve :class:`BackendSelection` con ``selection_reason`` lista para
:attr:`umbral.core.contracts.Result.selection_reason` y el registro completo de candidatas
descartadas.
"""

from __future__ import annotations

import tomllib
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from functools import cache
from importlib import resources
from pathlib import Path
from typing import Any, Final, cast

from umbral.core.contracts import (
    Capability,
    EngineAdapter,
    EngineOptions,
    Environment,
    Method,
    Precision,
)
from umbral.engines.base import (
    MEMORY_SAFETY_FRACTION,
    EngineError,
    EngineRegistry,
    available_memory_bytes,
    default_registry,
)
from umbral.engines.ir import Circuit

__all__ = [
    "DEFAULT_RULES_FILE",
    "BackendSelection",
    "CandidateEvaluation",
    "CircuitFeatures",
    "NoFeasibleEngineError",
    "SelectionConstraints",
    "SelectionRule",
    "default_selection_rules",
    "extract_features",
    "load_selection_rules",
    "loads_selection_rules",
    "select_backend",
]

DEFAULT_RULES_FILE: Final = "selection_rules.toml"

_VALID_METHODS: Final[frozenset[str]] = frozenset(
    {"statevector", "density-matrix", "mps", "stabilizer", "tn-contract"}
)
_VALID_PRECISIONS: Final[frozenset[str]] = frozenset({"complex64", "complex128"})
_RULE_KEYS: Final[frozenset[str]] = frozenset(
    {
        "name",
        "engine",
        "method",
        "precision",
        "rationale",
        "clifford",
        "min_qubits",
        "max_qubits",
        "time_max_qubits",
        "min_depth",
        "max_depth",
        "require_shots",
    }
)


class NoFeasibleEngineError(EngineError):
    """Ninguna regla/motor cumple las capacidades y el presupuesto de memoria del circuito."""

    def __init__(self, message: str, evaluated: tuple[CandidateEvaluation, ...] = ()) -> None:
        super().__init__("selection", message)
        self.evaluated = evaluated


@dataclass(frozen=True, slots=True)
class CircuitFeatures:
    """Propiedades observables del circuito que guían la tabla de decisión."""

    num_qubits: int
    depth: int
    is_clifford: bool
    num_operations: int


def extract_features(circuit: Circuit) -> CircuitFeatures:
    """Extrae tamaño, profundidad y propiedad Clifford de un circuito de la IR."""
    return CircuitFeatures(
        num_qubits=circuit.num_qubits,
        depth=circuit.depth(),
        is_clifford=circuit.is_clifford,
        num_operations=len(circuit.operations),
    )


@dataclass(frozen=True, slots=True)
class SelectionConstraints:
    """Restricciones opcionales del llamador sobre método, precisión, shots, memoria y tiempo.

    ``apply_time_ceilings=False`` ignora los ``time_max_qubits`` de las reglas: los techos medidos
    en 90 segundos en un runner estándar (#13). La memoria sigue limitando, igual que los
    ``max_qubits`` de las reglas y los topes de cada motor.
    """

    shots: int | None = None
    method: Method | None = None
    precision: Precision | None = None
    memory_limit_bytes: int | None = None
    apply_time_ceilings: bool = True

    def __post_init__(self) -> None:
        if self.shots is not None and (isinstance(self.shots, bool) or self.shots < 1):
            raise ValueError(f"shots debe ser entero >= 1 o None; recibido {self.shots!r}")
        if self.method is not None and self.method not in _VALID_METHODS:
            raise ValueError(f"method no admitido: {self.method!r}")
        if self.precision is not None and self.precision not in _VALID_PRECISIONS:
            raise ValueError(f"precision no admitida: {self.precision!r}")
        if self.memory_limit_bytes is not None and (
            isinstance(self.memory_limit_bytes, bool) or self.memory_limit_bytes < 0
        ):
            raise ValueError("memory_limit_bytes debe ser entero >= 0 o None")
        if not isinstance(self.apply_time_ceilings, bool):  # pyright: ignore[reportUnnecessaryIsInstance]
            raise ValueError("apply_time_ceilings debe ser bool")


@dataclass(frozen=True, slots=True)
class SelectionRule:
    """Una fila de la tabla declarativa de decisión en TOML.

    ``max_qubits`` acota el dominio de la regla (a qué circuitos se aplica) y siempre cuenta.
    ``time_max_qubits`` es el techo medido para ese motor y modo: el mayor número de qubits
    resuelto en 90 segundos en un runner estándar (#13, #204). Se puede desactivar con
    :attr:`SelectionConstraints.apply_time_ceilings`, por ejemplo en una máquina más rápida o
    sin límite de tiempo; la memoria sigue comprobándose aparte.
    """

    name: str
    engine: str
    method: Method
    precision: Precision
    rationale: str
    clifford: bool | None = None
    min_qubits: int | None = None
    max_qubits: int | None = None
    min_depth: int | None = None
    max_depth: int | None = None
    require_shots: bool | None = None
    time_max_qubits: int | None = None

    def __post_init__(self) -> None:
        if not self.name.strip() or not self.engine.strip() or not self.rationale.strip():
            raise ValueError("SelectionRule requiere name, engine y rationale no vacíos")
        if self.method not in _VALID_METHODS:
            raise ValueError(f"regla {self.name!r}: method no admitido {self.method!r}")
        if self.precision not in _VALID_PRECISIONS:
            raise ValueError(f"regla {self.name!r}: precision no admitida {self.precision!r}")
        if (
            self.min_qubits is not None
            and self.max_qubits is not None
            and self.min_qubits > self.max_qubits
        ):
            raise ValueError(f"regla {self.name!r}: min_qubits > max_qubits")
        if (
            self.min_qubits is not None
            and self.time_max_qubits is not None
            and self.min_qubits > self.time_max_qubits
        ):
            raise ValueError(f"regla {self.name!r}: min_qubits > time_max_qubits")
        if (
            self.min_depth is not None
            and self.max_depth is not None
            and self.min_depth > self.max_depth
        ):
            raise ValueError(f"regla {self.name!r}: min_depth > max_depth")

    def matches(self, features: CircuitFeatures, *, shots: int | None) -> bool:
        """``True`` si el circuito y ``shots`` satisfacen todas las condiciones de la regla."""
        checks = (
            self.clifford is None or features.is_clifford is self.clifford,
            self.min_qubits is None or features.num_qubits >= self.min_qubits,
            self.max_qubits is None or features.num_qubits <= self.max_qubits,
            self.min_depth is None or features.depth >= self.min_depth,
            self.max_depth is None or features.depth <= self.max_depth,
            self.require_shots is None or ((shots is not None) is self.require_shots),
        )
        return all(checks)

    def within_time_ceiling(self, features: CircuitFeatures) -> bool:
        """``True`` si el circuito no supera el techo medido ``time_max_qubits`` (si lo hay)."""
        return self.time_max_qubits is None or features.num_qubits <= self.time_max_qubits


@dataclass(frozen=True, slots=True)
class CandidateEvaluation:
    """Resultado de evaluar una regla candidata (elegida o descartada con motivo)."""

    rule: str
    engine: str
    method: Method
    precision: Precision
    selected: bool
    memory_bytes: int | None
    reason: str


@dataclass(frozen=True, slots=True)
class BackendSelection:
    """Decisión de selección explicable y verificada contra el presupuesto de memoria."""

    engine_name: str
    engine: EngineAdapter
    options: EngineOptions
    rule_name: str
    selection_reason: str
    estimated_memory_bytes: int
    memory_budget_bytes: int | None
    evaluated: tuple[CandidateEvaluation, ...]


def _opt_int(rule_name: str, key: str, value: Any, *, minimum: int = 0) -> int | None:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int) or value < minimum:
        raise ValueError(f"regla {rule_name!r}: {key} debe ser un entero >= {minimum}")
    return value


def _opt_bool(rule_name: str, key: str, value: Any) -> bool | None:
    if value is None:
        return None
    if not isinstance(value, bool):
        raise ValueError(f"regla {rule_name!r}: {key} debe ser booleano")
    return value


def _parse_rule(idx: int, item: Any) -> SelectionRule:
    if not isinstance(item, dict):
        raise ValueError(f"rule[{idx}] debe ser una tabla TOML")
    raw = cast("Mapping[str, Any]", item)
    unknown = sorted(set(raw) - _RULE_KEYS)
    if unknown:
        raise ValueError(f"rule[{idx}]: claves desconocidas {unknown}")
    for required in ("name", "engine", "method", "precision", "rationale"):
        val = raw.get(required)
        if not isinstance(val, str) or not val.strip():
            raise ValueError(f"rule[{idx}]: falta cadena no vacía {required!r}")
    name = str(raw["name"])
    return SelectionRule(
        name=name,
        engine=str(raw["engine"]),
        method=cast("Method", raw["method"]),
        precision=cast("Precision", raw["precision"]),
        rationale=str(raw["rationale"]),
        clifford=_opt_bool(name, "clifford", raw.get("clifford")),
        min_qubits=_opt_int(name, "min_qubits", raw.get("min_qubits"), minimum=1),
        max_qubits=_opt_int(name, "max_qubits", raw.get("max_qubits"), minimum=1),
        time_max_qubits=_opt_int(name, "time_max_qubits", raw.get("time_max_qubits"), minimum=1),
        min_depth=_opt_int(name, "min_depth", raw.get("min_depth"), minimum=0),
        max_depth=_opt_int(name, "max_depth", raw.get("max_depth"), minimum=0),
        require_shots=_opt_bool(name, "require_shots", raw.get("require_shots")),
    )


def loads_selection_rules(text: str) -> tuple[SelectionRule, ...]:
    """Carga y valida una tabla de reglas de selección en formato TOML."""
    data = tomllib.loads(text)
    raw_rules = data.get("rule")
    if not isinstance(raw_rules, list) or not raw_rules:
        raise ValueError("la tabla de selección debe definir al menos una entrada [[rule]]")
    rules: list[SelectionRule] = []
    seen: set[str] = set()
    for idx, item in enumerate(cast("list[Any]", raw_rules)):
        rule = _parse_rule(idx, item)
        if rule.name in seen:
            raise ValueError(f"nombre de regla duplicado: {rule.name!r}")
        seen.add(rule.name)
        rules.append(rule)
    return tuple(rules)


def load_selection_rules(path: Path) -> tuple[SelectionRule, ...]:
    """Lee una tabla de reglas TOML desde disco."""
    return loads_selection_rules(path.read_text(encoding="utf-8"))


@cache
def default_selection_rules() -> tuple[SelectionRule, ...]:
    """Tabla de reglas por defecto empaquetada en ``umbral.engines``."""
    text = resources.files("umbral.engines").joinpath(DEFAULT_RULES_FILE).read_text("utf-8")
    return loads_selection_rules(text)


def _memory_budget(env: Environment, constraints: SelectionConstraints) -> int | None:
    if constraints.memory_limit_bytes is not None:
        return constraints.memory_limit_bytes
    available = available_memory_bytes(env)
    return None if available is None else int(available * MEMORY_SAFETY_FRACTION)


def _reject(rule: SelectionRule, reason: str, memory: int | None = None) -> CandidateEvaluation:
    return CandidateEvaluation(
        rule.name, rule.engine, rule.method, rule.precision, False, memory, reason
    )


def _prefilter_rule(
    rule: SelectionRule,
    features: CircuitFeatures,
    registry: EngineRegistry,
    constraints: SelectionConstraints,
) -> CandidateEvaluation | None:
    if not rule.matches(features, shots=constraints.shots):
        return _reject(rule, "condiciones no cumplidas")
    if constraints.apply_time_ceilings and not rule.within_time_ceiling(features):
        return _reject(
            rule,
            f"{features.num_qubits} qubits superan el techo medido de {rule.time_max_qubits} "
            "en 90 s en un runner estándar (#13); se puede desactivar",
        )
    if constraints.method is not None and rule.method != constraints.method:
        return _reject(rule, f"método {rule.method} distinto del pedido {constraints.method}")
    if constraints.precision is not None and rule.precision != constraints.precision:
        return _reject(
            rule, f"precisión {rule.precision} distinta de la pedida {constraints.precision}"
        )
    if rule.engine not in registry.names() or not registry.is_available(rule.engine):
        return _reject(rule, "motor no disponible")
    return None


def _capability_mismatch(
    rule: SelectionRule, cap: Capability, features: CircuitFeatures
) -> str | None:
    if rule.method not in cap.methods:
        return "método no soportado"
    if rule.precision not in cap.precisions:
        return "precisión no soportada"
    if cap.clifford_only and not features.is_clifford:
        return "solo circuitos Clifford"
    return None


def _evaluate_rule(
    rule: SelectionRule,
    circuit: Circuit,
    registry: EngineRegistry,
    env: Environment,
    constraints: SelectionConstraints,
) -> tuple[EngineAdapter, EngineOptions, int, str] | CandidateEvaluation:
    """Evalúa una regla individual; devuelve selección válida o :class:`CandidateEvaluation`."""
    features = extract_features(circuit)
    rejected = _prefilter_rule(rule, features, registry, constraints)
    if rejected is not None:
        return rejected

    budget = _memory_budget(env, constraints)
    adapter = registry.create(rule.engine, memory_limit_bytes=budget)
    cap_err = _capability_mismatch(rule, adapter.capabilities(env), features)
    if cap_err is not None:
        return _reject(rule, cap_err)

    opts = EngineOptions(method=rule.method, precision=rule.precision, shots=constraints.shots)
    estimate = adapter.estimate(circuit, opts)
    if not estimate.feasible:
        return _reject(rule, estimate.reason or "estimación no factible", estimate.memory_bytes)
    if budget is not None and estimate.memory_bytes > budget:
        return _reject(
            rule,
            f"memoria estimada {estimate.memory_bytes} B supera el presupuesto {budget} B",
            estimate.memory_bytes,
        )

    kind = "Clifford" if features.is_clifford else "general"
    budget_note = (
        f"memoria estimada {estimate.memory_bytes} B <= presupuesto {budget} B"
        if budget is not None
        else f"memoria estimada {estimate.memory_bytes} B"
    )
    reason = (
        f"regla '{rule.name}': {rule.engine} ({rule.method}, {rule.precision}) para circuito "
        f"{kind} de {features.num_qubits} qubits y profundidad {features.depth} "
        f"({rule.rationale}; {budget_note})"
    )
    return adapter, opts, estimate.memory_bytes, reason


def select_backend(
    circuit: Circuit,
    *,
    registry: EngineRegistry | None = None,
    env: Environment | None = None,
    rules: Sequence[SelectionRule] | None = None,
    constraints: SelectionConstraints | None = None,
) -> BackendSelection:
    """Elige el primer backend y método factibles según ``rules``, capacidades y memoria."""
    eng_registry = default_registry() if registry is None else registry
    active_env: Environment = {} if env is None else env
    active_rules = default_selection_rules() if rules is None else tuple(rules)
    active_constraints = SelectionConstraints() if constraints is None else constraints
    budget = _memory_budget(active_env, active_constraints)

    evaluated: list[CandidateEvaluation] = []
    for rule in active_rules:
        outcome = _evaluate_rule(rule, circuit, eng_registry, active_env, active_constraints)
        if isinstance(outcome, CandidateEvaluation):
            evaluated.append(outcome)
            continue
        adapter, opts, memory_bytes, reason = outcome
        evaluated.append(
            CandidateEvaluation(
                rule.name, rule.engine, rule.method, rule.precision, True, memory_bytes, reason
            )
        )
        return BackendSelection(
            engine_name=rule.engine,
            engine=adapter,
            options=opts,
            rule_name=rule.name,
            selection_reason=reason,
            estimated_memory_bytes=memory_bytes,
            memory_budget_bytes=budget,
            evaluated=tuple(evaluated),
        )

    summary = "; ".join(f"{e.rule}({e.engine}): {e.reason}" for e in evaluated) or "sin reglas"
    raise NoFeasibleEngineError(
        f"ningún motor factible para circuito de {circuit.num_qubits} qubits: {summary}",
        evaluated=tuple(evaluated),
    )
