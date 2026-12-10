"""Contratos del Core (#23): interfaces tipadas entre Core, motores y experimentos.

Este módulo solo declara tipos: ``typing.Protocol`` para los puntos de extensión
(:class:`EngineAdapter`, :class:`Experiment`) y dataclasses congeladas para los valores que
circulan entre ellos. No importa ningún motor ni dependencia externa; un test de arquitectura lo
comprueba para todo ``umbral.core``.

Invariantes comunes:

- Los valores son inmutables: dataclasses ``frozen`` y mapas envueltos en ``MappingProxyType``.
- Las cadenas de bits de salida son **big-endian**: el carácter 0 corresponde al qubit 0. Cada
  adaptador convierte desde el orden de su motor (Qiskit y CUDA-Q son little-endian).
- Los constructores validan sus invariantes y lanzan ``ValueError`` si no se cumplen.

Tipos que se refinan en otros issues sin cambiar estos contratos: la IR de circuitos (#29), el
esquema JSON de :class:`Result` (#24), el árbol de semillas (#25) y la captura de entorno (#26).
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from dataclasses import dataclass, field
from types import MappingProxyType
from typing import Literal, Protocol, runtime_checkable

__all__ = [
    "PROBABILITY_TOLERANCE",
    "RESULT_SCHEMA_VERSION",
    "Capability",
    "Circuit",
    "ClassicalTask",
    "EngineAdapter",
    "EngineInfo",
    "EngineOptions",
    "EngineOutput",
    "Environment",
    "EvidenceClass",
    "Experiment",
    "JSONValue",
    "Method",
    "Metrics",
    "Params",
    "Precision",
    "ResourceEstimate",
    "Result",
    "ResultKind",
    "SeedTree",
    "Verdict",
    "VerdictStatus",
]

RESULT_SCHEMA_VERSION = "1"
"""Versión del contrato de resultados (UMBRAL-0006); el JSON Schema correspondiente llega en #24."""

PROBABILITY_TOLERANCE = 1e-6
"""Tolerancia de normalización de probabilidades: la de float32, la menor precisión admitida."""

_MAX_SEED = 2**64

type JSONValue = str | int | float | bool | list[JSONValue] | dict[str, JSONValue] | None
"""Valor serializable a JSON sin pérdida."""

type Params = Mapping[str, JSONValue]
"""Parámetros de un experimento, validados contra :meth:`Experiment.parameters_schema`."""

type Environment = Mapping[str, JSONValue]
"""Entorno de ejecución capturado (commit, versiones, hardware). Su forma la fija #26."""

type Metrics = Mapping[str, float]
"""Métricas numéricas de una ejecución (tiempo, memoria pico, métricas de circuito)."""

type Method = Literal["statevector", "density-matrix", "mps", "stabilizer", "tn-contract"]
type Precision = Literal["complex64", "complex128"]
type ResultKind = Literal["simulated", "theoretical", "hardware"]
type EvidenceClass = Literal["published", "reproduced", "simulated", "estimated", "hypothesis"]
type VerdictStatus = Literal["pass", "fail", "inconclusive"]


def _freeze[K, V](mapping: Mapping[K, V]) -> Mapping[K, V]:
    return MappingProxyType(dict(mapping))


def _check_bitstrings(keys: Mapping[str, object], what: str) -> int | None:
    """Comprueba que las claves sean cadenas de bits de igual longitud; devuelve la longitud."""
    lengths = {len(k) for k in keys}
    if len(lengths) > 1:
        raise ValueError(f"{what}: cadenas de bits de longitudes distintas {sorted(lengths)}")
    for key in keys:
        if not key or set(key) - {"0", "1"}:
            raise ValueError(f"{what}: clave {key!r} no es una cadena de bits")
    return lengths.pop() if lengths else None


# --------------------------------------------------------------------------------------------
# Programas que ejecutan los motores
# --------------------------------------------------------------------------------------------


class Circuit(Protocol):
    """Circuito cuántico en la IR de UMBRAL. #29 define la IR concreta; el Core solo necesita
    conocer su número de qubits."""

    @property
    def num_qubits(self) -> int: ...


class ClassicalTask(Protocol):
    """Tarea clásica de referencia (baselines y oráculos de verificación, p. ej. #38, #41)."""

    @property
    def name(self) -> str: ...


# --------------------------------------------------------------------------------------------
# Motores
# --------------------------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Capability:
    """Lo que un adaptador puede hacer en el entorno detectado.

    Invariantes: al menos un método y una precisión; ``max_qubits_hint`` positivo si se da;
    un motor ``clifford_only`` solo ofrece el método ``stabilizer``.
    """

    methods: frozenset[Method]
    precisions: frozenset[Precision]
    clifford_only: bool = False
    supports_noise: bool = False
    max_qubits_hint: int | None = None

    def __post_init__(self) -> None:
        if not self.methods:
            raise ValueError("Capability.methods no puede estar vacío")
        if not self.precisions:
            raise ValueError("Capability.precisions no puede estar vacío")
        if self.max_qubits_hint is not None and self.max_qubits_hint < 1:
            raise ValueError("Capability.max_qubits_hint debe ser >= 1")
        if self.clifford_only and self.methods != frozenset({"stabilizer"}):
            raise ValueError("un motor clifford_only solo puede ofrecer el método stabilizer")


@dataclass(frozen=True, slots=True)
class EngineOptions:
    """Cómo ejecutar un circuito. ``shots=None`` pide el resultado exacto (probabilidades)."""

    method: Method
    precision: Precision = "complex128"
    shots: int | None = None

    def __post_init__(self) -> None:
        if self.shots is not None and self.shots < 1:
            raise ValueError("EngineOptions.shots debe ser >= 1 o None")


@dataclass(frozen=True, slots=True)
class ResourceEstimate:
    """Estimación previa a ejecutar: el Core no lanza un circuito que no cabe en memoria."""

    memory_bytes: int
    feasible: bool
    reason: str | None = None

    def __post_init__(self) -> None:
        if self.memory_bytes < 0:
            raise ValueError("ResourceEstimate.memory_bytes no puede ser negativo")
        if not self.feasible and not self.reason:
            raise ValueError("una estimación no factible debe explicar el motivo")


@dataclass(frozen=True, slots=True)
class EngineOutput:
    """Salida normalizada de un motor.

    Invariantes: al menos ``probabilities`` o ``counts``; claves big-endian de igual longitud
    (y la misma en ambos si están los dos); probabilidades en [0, 1] que suman 1 con tolerancia
    :data:`PROBABILITY_TOLERANCE`; cuentas no negativas.
    """

    probabilities: Mapping[str, float] | None = None
    counts: Mapping[str, int] | None = None

    def __post_init__(self) -> None:
        if self.probabilities is None and self.counts is None:
            raise ValueError("EngineOutput necesita probabilities o counts")
        widths: set[int] = set()
        if self.probabilities is not None:
            object.__setattr__(self, "probabilities", _freeze(self.probabilities))
            width = _check_bitstrings(self.probabilities, "probabilities")
            if width is not None:
                widths.add(width)
            values = list(self.probabilities.values())
            if any(not 0.0 <= p <= 1.0 + PROBABILITY_TOLERANCE for p in values):
                raise ValueError("probabilities: valores fuera de [0, 1]")
            if not math.isclose(math.fsum(values), 1.0, abs_tol=PROBABILITY_TOLERANCE):
                raise ValueError(f"probabilities: suman {math.fsum(values)}, no 1")
        if self.counts is not None:
            object.__setattr__(self, "counts", _freeze(self.counts))
            width = _check_bitstrings(self.counts, "counts")
            if width is not None:
                widths.add(width)
            if any(c < 0 for c in self.counts.values()):
                raise ValueError("counts: valores negativos")
        if len(widths) > 1:
            raise ValueError("probabilities y counts tienen anchos de registro distintos")


@dataclass(frozen=True, slots=True)
class EngineInfo:
    """Motor que produjo un resultado, tal como se registra en :class:`Result`."""

    name: str
    version: str
    method: Method
    precision: Precision

    def __post_init__(self) -> None:
        if not self.name or not self.version:
            raise ValueError("EngineInfo necesita name y version")


@runtime_checkable
class EngineAdapter(Protocol):
    """Adaptador de un motor de simulación (UMBRAL-0004).

    El adaptador importa su motor de forma perezosa: ``available()`` no debe fallar si el extra
    no está instalado. ``run`` devuelve probabilidades o cuentas en orden big-endian y debe ser
    determinista para una misma ``seed``.
    """

    @property
    def name(self) -> str: ...

    def available(self) -> bool: ...

    def capabilities(self, env: Environment) -> Capability: ...

    def estimate(self, circuit: Circuit, opts: EngineOptions) -> ResourceEstimate: ...

    def run(self, circuit: Circuit, opts: EngineOptions, seed: int) -> EngineOutput: ...


# --------------------------------------------------------------------------------------------
# Experimentos
# --------------------------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Verdict:
    """Veredicto de corrección matemática de una ejecución (no de rendimiento)."""

    status: VerdictStatus
    detail: str
    max_error: float | None = None

    def __post_init__(self) -> None:
        if not self.detail:
            raise ValueError("Verdict.detail no puede estar vacío")
        if self.max_error is not None and not self.max_error >= 0:
            raise ValueError("Verdict.max_error debe ser >= 0")

    @property
    def passed(self) -> bool:
        return self.status == "pass"


@runtime_checkable
class Experiment(Protocol):
    """Experimento científico reproducible.

    ``id`` es estable y versionado (p. ej. ``"grover.v1"``). ``validate`` comprueba la
    corrección matemática de la salida frente a la teoría, no el rendimiento.
    """

    @property
    def id(self) -> str: ...

    @property
    def question(self) -> str: ...

    def parameters_schema(self) -> Mapping[str, JSONValue]: ...

    def build(self, params: Params) -> Circuit | ClassicalTask: ...

    def validate(self, params: Params, output: EngineOutput) -> Verdict: ...


# --------------------------------------------------------------------------------------------
# Resultados
# --------------------------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class SeedTree:
    """Semilla raíz y semillas derivadas por repetición. #25 define la derivación jerárquica.

    Invariantes: semillas en [0, 2**64); una semilla por repetición.
    """

    root: int
    repetitions: tuple[int, ...]

    def __post_init__(self) -> None:
        for seed in (self.root, *self.repetitions):
            if not 0 <= seed < _MAX_SEED:
                raise ValueError(f"semilla fuera de [0, 2**64): {seed}")


@dataclass(frozen=True, slots=True)
class Result:
    """Resultado de una ejecución; se serializa al esquema ``result.v1`` (#24, UMBRAL-0006).

    Invariantes: ``repetitions`` >= 1 y coincide con las semillas y las métricas por repetición;
    ``engine`` es obligatorio salvo en resultados teóricos. ``result_kind="hardware"`` se rechaza:
    las ejecuciones en QPU física usan ``hardware_run.v1`` (UMBRAL-0012,
    :mod:`umbral.core.hardware_record`), porque un QPU no tiene método ni precisión de simulación.
    """

    run_id: str
    experiment_id: str
    result_kind: ResultKind
    evidence_class: EvidenceClass
    params: Params
    seeds: SeedTree
    environment: Environment
    engine: EngineInfo | None
    selection_reason: str | None
    metrics: tuple[Metrics, ...]
    summary: Metrics
    verdict: Verdict
    schema_version: str = field(default=RESULT_SCHEMA_VERSION)

    @property
    def repetitions(self) -> int:
        return len(self.metrics)

    def __post_init__(self) -> None:
        if not self.run_id or not self.experiment_id:
            raise ValueError("Result necesita run_id y experiment_id")
        if not self.metrics:
            raise ValueError("Result necesita al menos una repetición")
        if len(self.seeds.repetitions) != len(self.metrics):
            raise ValueError("una semilla por repetición: seeds y metrics no coinciden")
        if self.result_kind == "hardware":
            raise ValueError(
                "los resultados de hardware físico usan hardware_run.v1, no Result (UMBRAL-0012)"
            )
        if self.engine is None and self.result_kind != "theoretical":
            raise ValueError("solo un resultado theoretical puede omitir el motor")
        object.__setattr__(self, "params", _freeze(self.params))
        object.__setattr__(self, "environment", _freeze(self.environment))
        object.__setattr__(self, "summary", _freeze(self.summary))
        object.__setattr__(self, "metrics", tuple(_freeze(m) for m in self.metrics))
