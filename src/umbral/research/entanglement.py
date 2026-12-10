"""Experimento ``ghz.v1``: estado GHZ de n qubits medido en la base computacional (#87).

Pregunta: ¿qué fracción de los disparos cae en los dos resultados ideales de un estado GHZ
(``0…0`` y ``1…1``) cuando el circuito se ejecuta en un procesador concreto?

Bell es el caso ``n = 2``. La distribución ideal es ½ en ``0…0`` y ½ en ``1…1``; cualquier otro
resultado procede de errores de puerta, de lectura o de decoherencia. Medir solo en la base
computacional **no** certifica entrelazamiento (para eso harían falta medidas de coherencia,
fuera de alcance): el experimento cuantifica cuánto se aleja el hardware de la distribución
ideal.
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from typing import Final

from umbral.core.contracts import EngineOutput, JSONValue, Params, Verdict
from umbral.engines.ir import Circuit, CircuitBuilder

__all__ = [
    "EXPERIMENT_ID",
    "MAX_QUBITS",
    "MIN_QUBITS",
    "GHZExperiment",
    "ghz_circuit",
    "ideal_distribution",
    "ideal_outcomes",
]

EXPERIMENT_ID: Final = "ghz.v1"
MIN_QUBITS: Final = 2
MAX_QUBITS: Final = 12
"""Tope del experimento en simulación; la lista de QPU tiene su propio límite, menor."""


def _check(n: int) -> None:
    if isinstance(n, bool) or not MIN_QUBITS <= n <= MAX_QUBITS:
        raise ValueError(f"ghz.v1 admite n entre {MIN_QUBITS} y {MAX_QUBITS}; recibido {n!r}")


def ghz_circuit(n: int) -> Circuit:
    """H en el qubit 0, cadena de CNOT y medida del qubit i en el bit clásico i."""
    _check(n)
    builder = CircuitBuilder(n, n, name="bell" if n == 2 else f"ghz{n}").h(0)
    for q in range(n - 1):
        builder.cx(q, q + 1)
    for q in range(n):
        builder.measure(q, q)
    return builder.build()


def ideal_outcomes(n: int) -> tuple[str, str]:
    _check(n)
    return ("0" * n, "1" * n)


def ideal_distribution(n: int) -> dict[str, float]:
    """Distribución analítica (clase ``published``: Greenberger, Horne y Zeilinger, 1989)."""
    zeros, ones = ideal_outcomes(n)
    return {zeros: 0.5, ones: 0.5}


def _n(params: Params) -> int:
    value = params.get("n")
    if not isinstance(value, int):
        raise ValueError("ghz.v1 necesita el parámetro entero n")
    _check(value)
    return value


class GHZExperiment:
    """Implementa :class:`umbral.core.contracts.Experiment` para simulación exacta."""

    @property
    def id(self) -> str:
        return EXPERIMENT_ID

    @property
    def question(self) -> str:
        return (
            "¿Qué fracción de los disparos de un GHZ de n qubits cae en 0…0 o 1…1, "
            "y cuánto se aleja la distribución medida de la ideal?"
        )

    def parameters_schema(self) -> Mapping[str, JSONValue]:
        return {
            "type": "object",
            "additionalProperties": False,
            "required": ["n"],
            "properties": {"n": {"type": "integer", "minimum": MIN_QUBITS, "maximum": MAX_QUBITS}},
        }

    def build(self, params: Params) -> Circuit:
        return ghz_circuit(_n(params))

    def validate(self, params: Params, output: EngineOutput) -> Verdict:
        """Corrección de una simulación **exacta**: probabilidades iguales a la distribución
        ideal con tolerancia 1e-6. El criterio estadístico para hardware está en
        ``umbral.hardware.validation``."""
        n = _n(params)
        if output.probabilities is None:
            return Verdict("inconclusive", "sin probabilidades: usar la validación con cuentas")
        ideal = ideal_distribution(n)
        keys = set(ideal) | set(output.probabilities)
        error = max(abs(output.probabilities.get(k, 0.0) - ideal.get(k, 0.0)) for k in keys)
        if math.isclose(error, 0.0, abs_tol=1e-6):
            return Verdict("pass", f"GHZ({n}) ideal reproducido", error)
        return Verdict("fail", f"GHZ({n}) difiere de la distribución ideal", error)
