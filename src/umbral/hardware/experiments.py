"""Lista cerrada de experimentos que pueden ejecutarse en una QPU física (#87, UMBRAL-0012).

Es la única fuente de los valores que acepta ``qpu.yml``: el workflow ofrece estas claves como
opciones y la CLI rechaza cualquier otra. Ningún input puede aportar un circuito arbitrario.
Añadir una entrada exige un PR revisado con su criterio de validación.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from types import MappingProxyType
from typing import Final

from umbral.core.contracts import EngineOptions, JSONValue
from umbral.engines.ir import Circuit
from umbral.engines.reference import REFERENCE_VERSION, ReferenceEngine
from umbral.hardware.limits import MAX_QUBITS
from umbral.hardware.validation import HardwareValidation, validate_ghz
from umbral.research.entanglement import EXPERIMENT_ID as GHZ_ID
from umbral.research.entanglement import ghz_circuit

__all__ = [
    "EXPERIMENTS",
    "REFERENCE_ENGINE",
    "REFERENCE_ENGINE_VERSION",
    "HardwareExperiment",
    "get_experiment",
    "reference_probabilities",
]

REFERENCE_ENGINE: Final = "reference"
_NEGLIGIBLE = 1e-12


@dataclass(frozen=True, slots=True)
class HardwareExperiment:
    """Experimento permitido en QPU: circuito fijo, referencia ideal y criterio de validación."""

    key: str
    experiment_id: str
    params: Mapping[str, JSONValue]
    description: str
    build: Callable[[], Circuit]
    validator: Callable[[Mapping[str, int], Mapping[str, float]], HardwareValidation]

    def __post_init__(self) -> None:
        object.__setattr__(self, "params", MappingProxyType(dict(self.params)))

    def circuit(self) -> Circuit:
        circuit = self.build()
        if circuit.num_qubits > MAX_QUBITS:
            raise ValueError(f"{self.key}: {circuit.num_qubits} qubits superan {MAX_QUBITS}")
        return circuit

    def reference(self) -> dict[str, float]:
        return reference_probabilities(self.circuit())

    def validate(self, counts: Mapping[str, int]) -> HardwareValidation:
        return self.validator(counts, self.reference())


def reference_probabilities(circuit: Circuit) -> dict[str, float]:
    """Distribución ideal (clase ``simulated``) con el motor de referencia, exacta y sin
    shots. Se omiten resultados de probabilidad despreciable."""
    output = ReferenceEngine().run(circuit, EngineOptions("statevector", "complex128"), seed=0)
    if output.probabilities is None:  # pragma: no cover - sin shots siempre hay probabilidades
        raise RuntimeError("el motor de referencia no devolvió probabilidades")
    return {k: float(p) for k, p in sorted(output.probabilities.items()) if p > _NEGLIGIBLE}


def _ghz(key: str, n: int, description: str) -> HardwareExperiment:
    return HardwareExperiment(
        key=key,
        experiment_id=GHZ_ID,
        params={"n": n},
        description=description,
        build=lambda: ghz_circuit(n),
        validator=validate_ghz,
    )


EXPERIMENTS: Final[Mapping[str, HardwareExperiment]] = MappingProxyType(
    {
        "bell": _ghz("bell", 2, "Estado de Bell (GHZ de 2 qubits)"),
        "ghz3": _ghz("ghz3", 3, "GHZ de 3 qubits"),
        "ghz5": _ghz("ghz5", 5, "GHZ de 5 qubits"),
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
