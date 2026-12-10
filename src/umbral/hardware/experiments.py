"""Lista cerrada de experimentos que pueden ejecutarse en una QPU física (#87, UMBRAL-0012).

Es la única fuente de los valores que acepta ``qpu.yml``: el workflow ofrece estas claves como
opciones y la CLI rechaza cualquier otra. Ningún input puede aportar un circuito arbitrario.
Añadir una entrada exige un PR revisado con su criterio de validación.

Cada experimento es un **lote** de uno o más circuitos que viajan en un solo job, un PUB por
circuito (#96): comparten backend, layout inicial, opciones y coste fijo por job. Cada circuito
tiene su referencia ideal y su criterio de validación; un ``analyzer`` opcional combina las
cuentas de todo el lote en un veredicto de experimento.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from types import MappingProxyType
from typing import Final

from umbral.core.contracts import EngineOptions, JSONValue
from umbral.engines.ir import Circuit
from umbral.engines.reference import REFERENCE_VERSION, ReferenceEngine
from umbral.hardware.limits import ALLOWED_SHOTS, EXTENDED_SHOTS, MAX_CIRCUITS, MAX_QUBITS
from umbral.hardware.validation import HardwareValidation, validate_ghz
from umbral.research.entanglement import EXPERIMENT_ID as GHZ_ID
from umbral.research.entanglement import ghz_circuit

__all__ = [
    "EXPERIMENTS",
    "REFERENCE_ENGINE",
    "REFERENCE_ENGINE_VERSION",
    "Analyzer",
    "BatchCircuit",
    "HardwareExperiment",
    "Validator",
    "get_experiment",
    "reference_probabilities",
]

REFERENCE_ENGINE: Final = "reference"
_NEGLIGIBLE = 1e-12


type Validator = Callable[[Mapping[str, int], Mapping[str, float]], HardwareValidation]
"""Valida las cuentas de un circuito frente a su referencia ideal."""

type Analyzer = Callable[
    [Sequence[Mapping[str, int]], Sequence[Mapping[str, float]]], HardwareValidation
]
"""Combina las cuentas y referencias de todos los circuitos de un lote (en orden de envío)."""


@dataclass(frozen=True, slots=True)
class BatchCircuit:
    """Un circuito del lote (un PUB del job) con su criterio de validación.

    ``max_shots`` es el máximo de shots que admite el circuito: 4096 por defecto, y 8192 o
    16 384 solo si se marca aquí, en un PR revisado (#97).
    """

    build: Callable[[], Circuit]
    validator: Validator
    max_shots: int = ALLOWED_SHOTS[-1]

    def __post_init__(self) -> None:
        if self.max_shots not in (ALLOWED_SHOTS[-1], *EXTENDED_SHOTS):
            raise ValueError(f"max_shots={self.max_shots} no admitido")


@dataclass(frozen=True, slots=True)
class HardwareExperiment:
    """Experimento permitido en QPU: lote fijo de circuitos, referencias ideales y criterios
    de validación. El orden de ``batch`` es el orden de los PUB en el job y en el registro."""

    key: str
    experiment_id: str
    params: Mapping[str, JSONValue]
    description: str
    batch: tuple[BatchCircuit, ...]
    analyzer: Analyzer | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "params", MappingProxyType(dict(self.params)))
        object.__setattr__(self, "batch", tuple(self.batch))
        if not 1 <= len(self.batch) <= MAX_CIRCUITS:
            raise ValueError(f"{self.key}: el lote necesita entre 1 y {MAX_CIRCUITS} circuitos")

    @property
    def max_shots(self) -> int:
        """Shots por circuito que admite el lote: el mínimo de sus circuitos (un job usa los
        mismos shots en todos sus PUB)."""
        return min(item.max_shots for item in self.batch)

    def circuits(self) -> tuple[Circuit, ...]:
        """Circuitos del lote, en orden. Nombres únicos y como mucho ``MAX_QUBITS`` qubits."""
        circuits = tuple(item.build() for item in self.batch)
        for circuit in circuits:
            if circuit.num_qubits > MAX_QUBITS:
                raise ValueError(f"{self.key}: {circuit.num_qubits} qubits superan {MAX_QUBITS}")
        names = [circuit.name for circuit in circuits]
        if len(set(names)) != len(names):
            raise ValueError(f"{self.key}: nombres de circuito repetidos en el lote: {names}")
        return circuits

    def references(self) -> tuple[dict[str, float], ...]:
        return tuple(reference_probabilities(circuit) for circuit in self.circuits())

    def validate(self, counts: Sequence[Mapping[str, int]]) -> tuple[HardwareValidation, ...]:
        """Valida las cuentas de cada circuito (en orden de envío) frente a su referencia.

        Raises:
            ValueError: no hay exactamente un juego de cuentas por circuito.
        """
        if len(counts) != len(self.batch):
            raise ValueError(
                f"{self.key}: {len(counts)} juegos de cuentas para {len(self.batch)} circuitos"
            )
        references = self.references()
        return tuple(
            item.validator(pub, reference)
            for item, pub, reference in zip(self.batch, counts, references, strict=True)
        )

    def analyze(self, counts: Sequence[Mapping[str, int]]) -> HardwareValidation | None:
        """Veredicto del experimento completo, o ``None`` si el lote no define ``analyzer``."""
        if self.analyzer is None:
            return None
        if len(counts) != len(self.batch):
            raise ValueError(
                f"{self.key}: {len(counts)} juegos de cuentas para {len(self.batch)} circuitos"
            )
        return self.analyzer(counts, self.references())


def reference_probabilities(circuit: Circuit) -> dict[str, float]:
    """Distribución ideal (clase ``simulated``) con el motor de referencia, exacta y sin
    shots. Se omiten resultados de probabilidad despreciable."""
    output = ReferenceEngine().run(circuit, EngineOptions("statevector", "complex128"), seed=0)
    if output.probabilities is None:  # pragma: no cover - sin shots siempre hay probabilidades
        raise RuntimeError("el motor de referencia no devolvió probabilidades")
    return {k: float(p) for k, p in sorted(output.probabilities.items()) if p > _NEGLIGIBLE}


def _ghz_item(n: int) -> BatchCircuit:
    return BatchCircuit(build=lambda: ghz_circuit(n), validator=validate_ghz)


def _ghz(key: str, n: int, description: str) -> HardwareExperiment:
    return HardwareExperiment(
        key=key,
        experiment_id=GHZ_ID,
        params={"n": n},
        description=description,
        batch=(_ghz_item(n),),
    )


_GHZ_SIZES: Final = (2, 3, 5)

EXPERIMENTS: Final[Mapping[str, HardwareExperiment]] = MappingProxyType(
    {
        "bell": _ghz("bell", 2, "Estado de Bell (GHZ de 2 qubits)"),
        "ghz3": _ghz("ghz3", 3, "GHZ de 3 qubits"),
        "ghz5": _ghz("ghz5", 5, "GHZ de 5 qubits"),
        "ghz_sizes": HardwareExperiment(
            key="ghz_sizes",
            experiment_id=GHZ_ID,
            params={"n": list(_GHZ_SIZES)},
            description="GHZ de 2, 3 y 5 qubits en un solo job (3 circuitos, layout compartido)",
            batch=tuple(_ghz_item(n) for n in _GHZ_SIZES),
        ),
    }
)
"""Claves permitidas en ``qpu.yml`` (input ``experiment``)."""

REFERENCE_ENGINE_VERSION: Final = REFERENCE_VERSION


def get_experiment(key: str) -> HardwareExperiment:
    """Experimento de la lista cerrada.

    Raises:
        ValueError: la clave no está en :data:`EXPERIMENTS`.
    """
    try:
        return EXPERIMENTS[key]
    except KeyError:
        allowed = ", ".join(EXPERIMENTS)
        raise ValueError(f"experimento {key!r} no permitido; opciones: {allowed}") from None
