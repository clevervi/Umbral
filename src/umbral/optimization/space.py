"""Espacio de búsqueda declarativo, allowlist y objetivos con corrección (#48, UMBRAL-0014).

Implementa la especificación de UMBRAL-0014 usando solo biblioteca estándar y ``umbral.core``
(sin importar motores ni dependencias externas, respetando ``ARCHITECTURE.md`` §2):

- *Allowlist* estricta de rutas destino (:func:`validate_target_path`, ``UMBRAL-0007``).
- Dominios tipados (``IntParam``, ``FloatParam``, ``CategoricalParam``, ``BoolParam``) con
  validación estricta y muestreo determinista por semilla.
- Conversión directa desde ``TUNABLE_PARAMETERS`` de los adaptadores (``qsim`` #32, ``tn`` #35).
- Evaluación escalar y multiobjetivo (frente de Pareto) donde todo candidato con
  ``verdict.status != "pass"`` o que incumpla una restricción dura se descarta siempre.
- Carga y serialización declarativa en TOML y JSON.
"""

from __future__ import annotations

import json
import math
import random
import tomllib
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import PurePosixPath
from typing import Final, Literal, cast

from umbral.core.contracts import JSONValue, Verdict

__all__ = [
    "ALLOWED_TARGET_FILES",
    "ALLOWED_TARGET_PREFIXES",
    "SPACE_SCHEMA_VERSION",
    "BoolParam",
    "CandidateEvaluation",
    "CategoricalParam",
    "ConstraintOp",
    "FloatParam",
    "HardConstraint",
    "IntParam",
    "ObjectiveDirection",
    "ObjectiveSpec",
    "ObjectiveTerm",
    "ParamSpec",
    "ParamValue",
    "SearchSpace",
    "builtin_engine_spaces",
    "evaluate_candidate",
    "loads_search_space_json",
    "loads_search_space_toml",
    "rank_evaluations",
    "search_space_from_dict",
    "search_space_from_tunable_parameters",
    "select_pareto_front",
    "validate_target_path",
]

SPACE_SCHEMA_VERSION: Final = 1

ALLOWED_TARGET_FILES: Final[frozenset[str]] = frozenset(
    {
        "src/umbral/engines/selection_rules.toml",
    }
)
"""Archivos concretos editables por el optimizador (UMBRAL-0007, UMBRAL-0014)."""

ALLOWED_TARGET_PREFIXES: Final[tuple[str, ...]] = (
    "benchmarks/tuning/",
    "experiments/",
)
"""Directorios donde el optimizador puede proponer cambios en archivos ``.toml``."""

ObjectiveDirection = Literal["minimize", "maximize"]
ConstraintOp = Literal["<=", "<", ">=", ">"]
ParamValue = int | float | str | bool


def validate_target_path(rel_path: str) -> str:
    """Comprueba que ``rel_path`` pertenece a la allowlist de configuración (UMBRAL-0007)."""
    if not isinstance(rel_path, str) or not rel_path.strip():
        raise ValueError("target_path no puede estar vacío")
    if "\\" in rel_path or rel_path.startswith("/"):
        raise ValueError(f"target_path debe ser relativo POSIX sin barras invertidas: {rel_path!r}")
    posix = PurePosixPath(rel_path)
    if ".." in posix.parts or posix.is_absolute():
        raise ValueError(f"target_path no puede contener '..' ni ser absoluto: {rel_path!r}")
    normalized = posix.as_posix()
    if normalized in ALLOWED_TARGET_FILES:
        return normalized
    if normalized.endswith(".toml") and any(
        normalized.startswith(prefix) for prefix in ALLOWED_TARGET_PREFIXES
    ):
        return normalized
    raise ValueError(f"target_path fuera de la allowlist del optimizador: {rel_path!r}")


@dataclass(frozen=True, slots=True)
class IntParam:
    """Parámetro entero en dominio cerrado ``[low, high]`` con paso ``step``."""

    name: str
    low: int
    high: int
    step: int = 1
    default: int | None = None
    log_scale: bool = False

    def __post_init__(self) -> None:
        if not self.name.strip():
            raise ValueError("name no puede estar vacío")
        if any(isinstance(v, bool) for v in (self.low, self.high, self.step)):
            raise ValueError("low, high y step deben ser int (no bool)")
        if self.step < 1:
            raise ValueError(f"step debe ser >= 1; recibido {self.step}")
        if self.low > self.high:
            raise ValueError(f"dominio vacío para {self.name!r}: [{self.low}, {self.high}]")
        if self.log_scale and self.low <= 0:
            raise ValueError(f"log_scale en {self.name!r} requiere low > 0")
        if self.default is not None:
            self.validate(self.default)

    def default_value(self) -> int:
        return self.low if self.default is None else self.default

    def validate(self, value: object) -> int:
        if isinstance(value, bool) or not isinstance(value, int):
            raise ValueError(f"{self.name}: se esperaba int, recibido {value!r}")
        if not self.low <= value <= self.high:
            raise ValueError(f"{self.name}={value} fuera de [{self.low}, {self.high}]")
        if (value - self.low) % self.step != 0:
            raise ValueError(f"{self.name}={value} no respeta step={self.step} desde {self.low}")
        return value

    def sample(self, rng: random.Random) -> int:
        if self.log_scale and self.step == 1:
            raw = math.exp(rng.uniform(math.log(self.low), math.log(self.high)))
            return min(self.high, max(self.low, round(raw)))
        steps = (self.high - self.low) // self.step
        return self.low + rng.randint(0, steps) * self.step

    def to_dict(self) -> dict[str, JSONValue]:
        return {
            "name": self.name,
            "type": "int",
            "low": self.low,
            "high": self.high,
            "step": self.step,
            "default": self.default,
            "log_scale": self.log_scale,
        }


@dataclass(frozen=True, slots=True)
class FloatParam:
    """Parámetro real finito en dominio cerrado ``[low, high]``."""

    name: str
    low: float
    high: float
    default: float | None = None
    log_scale: bool = False

    def __post_init__(self) -> None:
        if not self.name.strip():
            raise ValueError("name no puede estar vacío")
        if not (math.isfinite(self.low) and math.isfinite(self.high)):
            raise ValueError(f"low y high deben ser finitos en {self.name!r}")
        if self.low > self.high:
            raise ValueError(f"dominio vacío para {self.name!r}: [{self.low}, {self.high}]")
        if self.log_scale and self.low <= 0.0:
            raise ValueError(f"log_scale en {self.name!r} requiere low > 0")
        if self.default is not None:
            self.validate(self.default)

    def default_value(self) -> float:
        return self.low if self.default is None else self.default

    def validate(self, value: object) -> float:
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise ValueError(f"{self.name}: se esperaba float, recibido {value!r}")
        val = float(value)
        if not math.isfinite(val) or not self.low <= val <= self.high:
            raise ValueError(f"{self.name}={val} fuera de [{self.low}, {self.high}]")
        return val

    def sample(self, rng: random.Random) -> float:
        if self.log_scale:
            val = math.exp(rng.uniform(math.log(self.low), math.log(self.high)))
            return min(self.high, max(self.low, val))
        return rng.uniform(self.low, self.high)

    def to_dict(self) -> dict[str, JSONValue]:
        return {
            "name": self.name,
            "type": "float",
            "low": self.low,
            "high": self.high,
            "default": self.default,
            "log_scale": self.log_scale,
        }


@dataclass(frozen=True, slots=True)
class CategoricalParam:
    """Parámetro discreto sobre un conjunto finito de opciones de texto."""

    name: str
    choices: tuple[str, ...]
    default: str | None = None

    def __post_init__(self) -> None:
        if not self.name.strip():
            raise ValueError("name no puede estar vacío")
        if not self.choices:
            raise ValueError(f"choices no puede estar vacío en {self.name!r}")
        if len(set(self.choices)) != len(self.choices):
            raise ValueError(f"choices duplicadas en {self.name!r}")
        if self.default is not None:
            self.validate(self.default)

    def default_value(self) -> str:
        return self.choices[0] if self.default is None else self.default

    def validate(self, value: object) -> str:
        if not isinstance(value, str) or value not in self.choices:
            raise ValueError(f"{self.name}={value!r} fuera de {self.choices!r}")
        return value

    def sample(self, rng: random.Random) -> str:
        return rng.choice(self.choices)

    def to_dict(self) -> dict[str, JSONValue]:
        choices_list: list[JSONValue] = list(self.choices)
        return {
            "name": self.name,
            "type": "categorical",
            "choices": choices_list,
            "default": self.default,
        }


@dataclass(frozen=True, slots=True)
class BoolParam:
    """Parámetro booleano."""

    name: str
    default: bool = False

    def __post_init__(self) -> None:
        if not self.name.strip():
            raise ValueError("name no puede estar vacío")
        if not isinstance(self.default, bool):
            raise ValueError(f"default debe ser bool en {self.name!r}")

    def default_value(self) -> bool:
        return self.default

    def validate(self, value: object) -> bool:
        if not isinstance(value, bool):
            raise ValueError(f"{self.name}: se esperaba bool, recibido {value!r}")
        return value

    def sample(self, rng: random.Random) -> bool:
        return bool(rng.getrandbits(1))

    def to_dict(self) -> dict[str, JSONValue]:
        return {"name": self.name, "type": "bool", "default": self.default}


ParamSpec = IntParam | FloatParam | CategoricalParam | BoolParam


@dataclass(frozen=True, slots=True)
class ObjectiveTerm:
    """Término de optimización sobre una métrica numérica (minimizar o maximizar)."""

    metric: str
    direction: ObjectiveDirection = "minimize"
    weight: float = 1.0

    def __post_init__(self) -> None:
        if not self.metric.strip():
            raise ValueError("metric no puede estar vacío")
        if self.direction not in ("minimize", "maximize"):
            raise ValueError(f"direction no soportada: {self.direction!r}")
        if not math.isfinite(self.weight) or self.weight <= 0.0:
            raise ValueError(f"weight debe ser finito y > 0; recibido {self.weight}")

    def oriented_value(self, raw: float) -> float:
        """Devuelve un valor orientado siempre a minimización."""
        return raw if self.direction == "minimize" else -raw

    def to_dict(self) -> dict[str, JSONValue]:
        return {"metric": self.metric, "direction": self.direction, "weight": self.weight}


@dataclass(frozen=True, slots=True)
class HardConstraint:
    """Restricción numérica dura sobre una métrica (p. ej. fidelidad >= 0.99 o RSS <= límite)."""

    metric: str
    op: ConstraintOp
    threshold: float

    def __post_init__(self) -> None:
        if not self.metric.strip():
            raise ValueError("metric no puede estar vacío")
        if self.op not in ("<=", "<", ">=", ">"):
            raise ValueError(f"operador no soportado: {self.op!r}")
        if not math.isfinite(self.threshold):
            raise ValueError(f"threshold debe ser finito; recibido {self.threshold}")

    def satisfied(self, value: float) -> bool:
        if not math.isfinite(value):
            return False
        if self.op == "<=":
            return value <= self.threshold
        if self.op == "<":
            return value < self.threshold
        if self.op == ">=":
            return value >= self.threshold
        return value > self.threshold

    def to_dict(self) -> dict[str, JSONValue]:
        return {"metric": self.metric, "op": self.op, "threshold": self.threshold}


@dataclass(frozen=True, slots=True)
class ObjectiveSpec:
    """Especificación escalar y/o multiobjetivo con restricciones duras."""

    terms: tuple[ObjectiveTerm, ...]
    constraints: tuple[HardConstraint, ...] = ()

    def __post_init__(self) -> None:
        if not self.terms:
            raise ValueError("ObjectiveSpec requiere al menos un ObjectiveTerm")

    def to_dict(self) -> dict[str, JSONValue]:
        terms_list: list[JSONValue] = [t.to_dict() for t in self.terms]
        cons_list: list[JSONValue] = [c.to_dict() for c in self.constraints]
        return {"terms": terms_list, "constraints": cons_list}


@dataclass(frozen=True, slots=True)
class SearchSpace:
    """Espacio de búsqueda declarativo acotado a la allowlist (UMBRAL-0014)."""

    name: str
    target_path: str
    parameters: tuple[ParamSpec, ...]
    objective: ObjectiveSpec = field(
        default_factory=lambda: ObjectiveSpec((ObjectiveTerm("wall_s_median", "minimize"),))
    )
    description: str = ""

    def __post_init__(self) -> None:
        if not self.name.strip():
            raise ValueError("name no puede estar vacío")
        normalized = validate_target_path(self.target_path)
        object.__setattr__(self, "target_path", normalized)
        if not self.parameters:
            raise ValueError("SearchSpace requiere al menos un parámetro")
        names = [p.name for p in self.parameters]
        if len(set(names)) != len(names):
            raise ValueError(f"nombres de parámetro duplicados en {self.name!r}")

    def param_map(self) -> dict[str, ParamSpec]:
        return {p.name: p for p in self.parameters}

    def default_candidate(self) -> dict[str, ParamValue]:
        return {p.name: p.default_value() for p in self.parameters}

    def validate_candidate(self, candidate: Mapping[str, object]) -> dict[str, ParamValue]:
        expected = self.param_map()
        unknown = sorted(set(candidate) - set(expected))
        if unknown:
            raise ValueError(f"parámetros fuera del espacio {self.name!r}: {unknown}")
        missing = sorted(set(expected) - set(candidate))
        if missing:
            raise ValueError(f"parámetros faltantes en {self.name!r}: {missing}")
        return {name: spec.validate(candidate[name]) for name, spec in expected.items()}

    def sample(self, rng: random.Random) -> dict[str, ParamValue]:
        return {p.name: p.sample(rng) for p in self.parameters}

    def sample_many(self, count: int, *, seed: int = 0) -> list[dict[str, ParamValue]]:
        if isinstance(count, bool) or count < 0:
            raise ValueError("count debe ser entero >= 0")
        rng = random.Random(seed)  # noqa: S311 - muestreo reproducible del espacio de búsqueda
        return [self.sample(rng) for _ in range(count)]

    def to_dict(self) -> dict[str, JSONValue]:
        params_list: list[JSONValue] = [p.to_dict() for p in self.parameters]
        return {
            "schema_version": SPACE_SCHEMA_VERSION,
            "name": self.name,
            "target_path": self.target_path,
            "description": self.description,
            "parameters": params_list,
            "objective": self.objective.to_dict(),
        }


@dataclass(frozen=True, slots=True)
class CandidateEvaluation:
    """Resultado de evaluar un candidato bajo corrección obligatoria y restricciones duras."""

    candidate: Mapping[str, ParamValue]
    metrics: Mapping[str, float]
    verdict: Verdict
    feasible: bool
    discard_reasons: tuple[str, ...]
    scalar_score: float | None
    objective_vector: tuple[float, ...] | None


def evaluate_candidate(
    space: SearchSpace,
    candidate: Mapping[str, object],
    metrics: Mapping[str, float],
    verdict: Verdict,
) -> CandidateEvaluation:
    """Evalúa ``candidate``; descarta siempre si ``verdict.status != 'pass'`` o falla restricción."""
    validated = space.validate_candidate(candidate)
    reasons: list[str] = []

    # Puerta dura de corrección (UMBRAL-0007, #48): nunca se omite ni se compensa con velocidad.
    if verdict.status != "pass":
        reasons.append(f"corrección fallida ({verdict.status}: {verdict.detail})")

    for constraint in space.objective.constraints:
        if constraint.metric not in metrics:
            reasons.append(f"métrica ausente para restricción: {constraint.metric}")
        elif not constraint.satisfied(metrics[constraint.metric]):
            reasons.append(
                f"restricción incumplida: {constraint.metric}={metrics[constraint.metric]} "
                f"no cumple {constraint.op} {constraint.threshold}"
            )

    oriented: list[float] = []
    scalar = 0.0
    for term in space.objective.terms:
        raw = metrics.get(term.metric)
        if raw is None or not math.isfinite(raw):
            reasons.append(f"métrica objetivo ausente o no finita: {term.metric}")
            continue
        val = term.oriented_value(float(raw))
        oriented.append(val)
        scalar += term.weight * val

    if reasons:
        return CandidateEvaluation(
            candidate=validated,
            metrics=dict(metrics),
            verdict=verdict,
            feasible=False,
            discard_reasons=tuple(reasons),
            scalar_score=None,
            objective_vector=None,
        )

    return CandidateEvaluation(
        candidate=validated,
        metrics=dict(metrics),
        verdict=verdict,
        feasible=True,
        discard_reasons=(),
        scalar_score=scalar,
        objective_vector=tuple(oriented),
    )


def rank_evaluations(evaluations: Sequence[CandidateEvaluation]) -> list[CandidateEvaluation]:
    """Ordena solo los candidatos factibles por ``scalar_score`` ascendente (descarta fallidos)."""
    feasible = [ev for ev in evaluations if ev.feasible and ev.scalar_score is not None]
    feasible.sort(
        key=lambda ev: float(ev.scalar_score if ev.scalar_score is not None else math.inf)
    )
    return feasible


def _vector_dominates(a: Sequence[float], b: Sequence[float]) -> bool:
    return all(x <= y for x, y in zip(a, b, strict=True)) and any(
        x < y for x, y in zip(a, b, strict=True)
    )


def select_pareto_front(evaluations: Sequence[CandidateEvaluation]) -> list[CandidateEvaluation]:
    """Devuelve el frente de Pareto no dominado únicamente entre candidatos factibles."""
    feasible = [ev for ev in evaluations if ev.feasible and ev.objective_vector is not None]
    front: list[CandidateEvaluation] = []
    for idx, ev in enumerate(feasible):
        vec = ev.objective_vector
        if vec is None:
            continue
        dominated = any(
            other.objective_vector is not None and _vector_dominates(other.objective_vector, vec)
            for j, other in enumerate(feasible)
            if j != idx
        )
        if not dominated:
            front.append(ev)
    front.sort(key=lambda ev: ev.objective_vector or ())
    return front


def _parse_param(raw: Mapping[str, object]) -> ParamSpec:
    kind = str(raw.get("type", ""))
    name = str(raw.get("name", ""))
    if kind == "int":
        default_raw = raw.get("default")
        return IntParam(
            name=name,
            low=int(cast("int", raw["low"])),
            high=int(cast("int", raw["high"])),
            step=int(cast("int", raw.get("step", 1))),
            default=None if default_raw is None else int(cast("int", default_raw)),
            log_scale=bool(raw.get("log_scale", False)),
        )
    if kind == "float":
        default_raw = raw.get("default")
        return FloatParam(
            name=name,
            low=float(cast("float", raw["low"])),
            high=float(cast("float", raw["high"])),
            default=None if default_raw is None else float(cast("float", default_raw)),
            log_scale=bool(raw.get("log_scale", False)),
        )
    if kind == "categorical":
        raw_choices = raw.get("choices")
        if not isinstance(raw_choices, Sequence) or isinstance(raw_choices, str):
            raise ValueError(f"choices inválido en {name!r}")
        default_raw = raw.get("default")
        return CategoricalParam(
            name=name,
            choices=tuple(str(c) for c in raw_choices),
            default=None if default_raw is None else str(default_raw),
        )
    if kind == "bool":
        return BoolParam(name=name, default=bool(raw.get("default", False)))
    raise ValueError(f"tipo de parámetro no soportado: {kind!r}")


def _parse_objective(raw: Mapping[str, object]) -> ObjectiveSpec:
    raw_terms = raw.get("terms")
    if not isinstance(raw_terms, Sequence) or isinstance(raw_terms, str):
        raise ValueError("objective.terms debe ser una lista de términos")
    terms = tuple(
        ObjectiveTerm(
            metric=str(t["metric"]),
            direction=cast("ObjectiveDirection", str(t.get("direction", "minimize"))),
            weight=float(cast("float", t.get("weight", 1.0))),
        )
        for t in cast("Sequence[Mapping[str, object]]", raw_terms)
    )
    raw_cons = raw.get("constraints", ())
    if not isinstance(raw_cons, Sequence) or isinstance(raw_cons, str):
        raise ValueError("objective.constraints debe ser una lista")
    constraints = tuple(
        HardConstraint(
            metric=str(c["metric"]),
            op=cast("ConstraintOp", str(c["op"])),
            threshold=float(cast("float", c["threshold"])),
        )
        for c in cast("Sequence[Mapping[str, object]]", raw_cons)
    )
    return ObjectiveSpec(terms=terms, constraints=constraints)


def search_space_from_dict(data: Mapping[str, object]) -> SearchSpace:
    """Construye y valida un :class:`SearchSpace` desde un diccionario TOML/JSON."""
    version = data.get("schema_version", SPACE_SCHEMA_VERSION)
    if version != SPACE_SCHEMA_VERSION:
        raise ValueError(f"schema_version no soportada: {version!r}")
    raw_params = data.get("parameters")
    if not isinstance(raw_params, Sequence) or isinstance(raw_params, str):
        raise ValueError("parameters debe ser una lista")
    params = tuple(_parse_param(p) for p in cast("Sequence[Mapping[str, object]]", raw_params))
    raw_obj = data.get("objective")
    objective = (
        _parse_objective(cast("Mapping[str, object]", raw_obj))
        if isinstance(raw_obj, Mapping)
        else ObjectiveSpec((ObjectiveTerm("wall_s_median", "minimize"),))
    )
    return SearchSpace(
        name=str(data.get("name", "")),
        target_path=str(data.get("target_path", "")),
        parameters=params,
        objective=objective,
        description=str(data.get("description", "")),
    )


def loads_search_space_toml(text: str) -> SearchSpace:
    """Carga y valida un espacio de búsqueda declarado en TOML."""
    return search_space_from_dict(tomllib.loads(text))


def loads_search_space_json(text: str) -> SearchSpace:
    """Carga y valida un espacio de búsqueda declarado en JSON."""
    parsed = json.loads(text)
    if not isinstance(parsed, dict):
        raise ValueError("el espacio JSON debe ser un objeto")
    return search_space_from_dict(cast("Mapping[str, object]", parsed))


def search_space_from_tunable_parameters(
    name: str,
    target_path: str,
    tunable: Mapping[str, tuple[int, int] | tuple[str, ...]],
    *,
    objective: ObjectiveSpec | None = None,
    description: str = "",
) -> SearchSpace:
    """Convierte el mapa ``TUNABLE_PARAMETERS`` de un adaptador en un :class:`SearchSpace`."""
    specs: list[ParamSpec] = []
    for param_name, domain in tunable.items():
        if (
            len(domain) == 2
            and isinstance(domain[0], int)
            and isinstance(domain[1], int)
            and not isinstance(domain[0], bool)
            and not isinstance(domain[1], bool)
        ):
            specs.append(IntParam(name=param_name, low=domain[0], high=domain[1]))
        elif domain and all(isinstance(item, str) for item in domain):
            specs.append(CategoricalParam(name=param_name, choices=cast("tuple[str, ...]", domain)))
        else:
            raise ValueError(f"dominio TUNABLE_PARAMETERS no soportado para {param_name!r}")
    obj = (
        ObjectiveSpec(
            terms=(
                ObjectiveTerm("wall_s_median", "minimize"),
                ObjectiveTerm("peak_rss_bytes_median", "minimize"),
            )
        )
        if objective is None
        else objective
    )
    return SearchSpace(
        name=name,
        target_path=target_path,
        parameters=tuple(specs),
        objective=obj,
        description=description,
    )


def builtin_engine_spaces() -> dict[str, SearchSpace]:
    """Espacios declarativos incorporados para los ``TUNABLE_PARAMETERS`` de ``qsim`` y ``tn``."""
    qsim_space = search_space_from_tunable_parameters(
        "qsim",
        "benchmarks/tuning/qsim.toml",
        {"cpu_threads": (1, 256), "max_fused_gate_size": (1, 6)},
        description="Parámetros optimizables del adaptador qsim (#32, #48).",
    )
    tn_space = search_space_from_tunable_parameters(
        "tn",
        "benchmarks/tuning/tn.toml",
        {
            "optimizer": ("auto", "greedy", "random-greedy", "hyper-greedy"),
            "max_bond": (1, 1024),
        },
        objective=ObjectiveSpec(
            terms=(
                ObjectiveTerm("wall_s_median", "minimize"),
                ObjectiveTerm("peak_rss_bytes_median", "minimize"),
                ObjectiveTerm("fidelity_median", "maximize"),
            ),
            constraints=(HardConstraint("fidelity_median", ">=", 0.99),),
        ),
        description="Parámetros optimizables del adaptador tn quimb+cotengra (#35, #48).",
    )
    return {"qsim": qsim_space, "tn": tn_space}
