"""Mitigación del error de lectura con M3, calibrada dentro del mismo job (#101, UMBRAL-0012).

M3 (*matrix-free measurement mitigation*; Nation, Kang, Sundaresan y Gambetta, PRX Quantum 2,
040326, 2021, doi:10.1103/PRXQuantum.2.040326) corrige las cuentas con un modelo de error de
lectura independiente por qubit y resuelve el sistema solo en el subespacio de las cadenas
observadas:

- **Calibración balanceada** (Bravyi et al., Phys. Rev. A 103, 042605, 2021): para ``n`` qubits,
  ``2^(⌊log2 n⌋ + 1)`` circuitos que preparan cadenas de Walsh-Hadamard. Cada qubit se prepara
  en 0 y en 1 en la mitad de los circuitos, y cada pareja de qubits en las cuatro combinaciones
  por igual. El número de circuitos crece con ``log n``, no con ``n``.
- **Matrices de asignación** ``P(medir r | preparar c)`` por qubit físico, a partir de las
  cuentas de esos circuitos.
- **Sistema reducido**: ``W[i, j] = Π_k P_k(i_k | j_k)`` para las cadenas observadas ``i, j``
  a distancia de Hamming ≤ ``d`` (0 fuera), columnas normalizadas a 1, y ``W·x = p̂``. ``x`` son
  cuasiprobabilidades: suman 1 y pueden ser negativas o mayores que 1.

Es una reimplementación en NumPy (método directo) con las mismas convenciones que
``qiskit-addon-mthree`` 3.0.0: mismas cadenas de calibración, mismas matrices y ``d = min(n, 3)``
por defecto. No se usa la biblioteca porque su calibración lanza jobs propios (aquí los
circuitos viajan en el job del experimento) y su última versión no publica ruedas para
Python 3.13 y 3.14. ``tests/hardware/test_readout.py`` la contrasta con ``mthree`` si está
instalado.

Convención de bits: big-endian, como el resto de UMBRAL. El carácter ``k`` de una cadena es el
bit clásico ``k`` y corresponde a ``matrices[k]``.
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from types import MappingProxyType
from typing import Final

import numpy as np

from umbral.engines.ir import Circuit, CircuitBuilder

__all__ = [
    "CALIBRATION_METHOD",
    "CALIBRATION_PREFIX",
    "DEFAULT_MAX_DISTANCE",
    "IMPLEMENTATION",
    "MITIGATED_CLASS",
    "MITIGATION_CHOICES",
    "MITIGATION_METHOD",
    "AssignmentMatrix",
    "Mitigated",
    "assignment_matrices",
    "balanced_preparations",
    "calibration_circuits",
    "calibration_size",
    "mitigate",
    "mitigated_metrics",
]

MITIGATION_METHOD: Final = "m3"
MITIGATION_CHOICES: Final = ("none", MITIGATION_METHOD)
"""Valores de ``--mitigation`` y del input ``mitigation`` de ``qpu.yml``."""
CALIBRATION_METHOD: Final = "balanced"
IMPLEMENTATION: Final = "umbral.hardware.readout/1"
"""Versión de esta implementación; cambia si cambia el resultado numérico."""

MITIGATED_CLASS: Final = "hardware_mitigated"
"""Clase de las cifras mitigadas (METHODOLOGY §2): derivadas de cuentas de hardware con un
modelo de error de lectura calibrado en el mismo job. Nunca sustituyen a la cifra bruta."""

CALIBRATION_PREFIX: Final = "m3_cal_"
DEFAULT_MAX_DISTANCE: Final = 3
"""Distancia de Hamming máxima por defecto de M3: ``d = min(n, 3)``."""


def calibration_size(num_qubits: int) -> int:
    """Circuitos de la calibración balanceada de ``num_qubits`` qubits: ``2^(⌊log2 n⌋ + 1)``."""
    if num_qubits < 1:
        raise ValueError("la calibración necesita al menos un qubit")
    return 2 ** num_qubits.bit_length()


def balanced_preparations(num_qubits: int) -> tuple[str, ...]:
    """Cadenas preparadas por la calibración balanceada, en orden de envío.

    El qubit ``k`` del circuito ``i`` se prepara en la paridad de ``i AND (n - k)``: cada qubit
    tiene un código de Walsh distinto y no nulo, así que está balanceado y cada pareja recorre las
    cuatro combinaciones por igual. Es la asignación de ``mthree.generators.HadamardGenerator``.
    """
    size = calibration_size(num_qubits)
    return tuple(
        "".join(str((index & (num_qubits - k)).bit_count() % 2) for k in range(num_qubits))
        for index in range(size)
    )


def calibration_circuits(num_qubits: int) -> tuple[Circuit, ...]:
    """Circuitos de calibración: ``X`` en los qubits que se preparan en 1 y medida de todos."""
    circuits: list[Circuit] = []
    for index, prepared in enumerate(balanced_preparations(num_qubits)):
        builder = CircuitBuilder(num_qubits, num_qubits, name=f"{CALIBRATION_PREFIX}{index}")
        for k, bit in enumerate(prepared):
            if bit == "1":
                builder.x(k)
        for k in range(num_qubits):
            builder.measure(k, k)
        circuits.append(builder.build())
    return tuple(circuits)


@dataclass(frozen=True, slots=True)
class AssignmentMatrix:
    """Error de lectura de un qubit: ``P(medir 0 | preparado 0)`` y ``P(medir 1 | preparado 1)``."""

    p0_given_0: float
    p1_given_1: float

    def __post_init__(self) -> None:
        for value in (self.p0_given_0, self.p1_given_1):
            if not 0.0 <= value <= 1.0:
                raise ValueError("las probabilidades de asignación deben estar en [0, 1]")

    @property
    def faulty(self) -> bool:
        """``True`` si medir 0 es igual o más probable tras preparar 1 que tras preparar 0
        (criterio de M3): la lectura del qubit no informa y no se puede corregir."""
        return 1.0 - self.p1_given_1 >= self.p0_given_0

    def matrix(self) -> np.ndarray:
        """``M[r, c] = P(medir r | preparado c)``; cada columna suma 1."""
        return np.array(
            [[self.p0_given_0, 1.0 - self.p1_given_1], [1.0 - self.p0_given_0, self.p1_given_1]]
        )


def assignment_matrices(
    preparations: Sequence[str], counts: Sequence[Mapping[str, int]]
) -> tuple[AssignmentMatrix, ...]:
    """Matriz de asignación de cada qubit calibrado a partir de las cuentas de calibración.

    ``P(medir b | preparado b)`` del qubit ``k`` es la fracción de disparos con el bit ``k``
    correcto entre todos los circuitos que lo preparan en ``b``.

    Raises:
        ValueError: listas de distinta longitud, anchos que no cuadran, circuitos sin disparos o
            un qubit que no se preparó en 0 y en 1.
    """
    if not preparations or len(preparations) != len(counts):
        raise ValueError("hace falta un juego de cuentas por circuito de calibración")
    width = len(preparations[0])
    good = np.zeros((width, 2))
    total = np.zeros((width, 2))
    for prepared, pub in zip(preparations, counts, strict=True):
        if len(prepared) != width or set(prepared) - {"0", "1"}:
            raise ValueError(f"preparación no válida: {prepared!r}")
        shots = sum(pub.values())
        if shots <= 0:
            raise ValueError(f"la calibración {prepared} no tiene disparos")
        prep = [int(bit) for bit in prepared]
        for key, value in pub.items():
            if len(key) != width:
                raise ValueError(f"cadena {key!r} de ancho distinto a la calibración ({width})")
            for k in range(width):
                if key[k] == prepared[k]:
                    good[k, prep[k]] += value
        for k in range(width):
            total[k, prep[k]] += shots
    if (total == 0).any():
        raise ValueError("la calibración no prepara cada qubit en 0 y en 1")
    ratio = good / total
    return tuple(AssignmentMatrix(float(ratio[k, 0]), float(ratio[k, 1])) for k in range(width))


@dataclass(frozen=True, slots=True)
class Mitigated:
    """Cuasiprobabilidades M3 de las cadenas observadas.

    ``mitigation_overhead`` es ``‖W⁻¹‖₁²``: cuánto crece la varianza de una estimación respecto
    a las cuentas en bruto (1 sin error de lectura).
    """

    quasi_probabilities: Mapping[str, float]
    distance: int
    mitigation_overhead: float

    def __post_init__(self) -> None:
        object.__setattr__(
            self, "quasi_probabilities", MappingProxyType(dict(self.quasi_probabilities))
        )


def mitigate(
    counts: Mapping[str, int],
    matrices: Sequence[AssignmentMatrix],
    *,
    distance: int | None = None,
) -> Mitigated:
    """Corrige el error de lectura de unas cuentas con M3 (método directo).

    Args:
        counts: cuentas en bruto, cadenas big-endian de ``len(matrices)`` bits.
        matrices: matriz de asignación del qubit físico que mide cada bit clásico.
        distance: distancia de Hamming máxima; por defecto ``min(n, 3)`` como M3.

    Raises:
        ValueError: cuentas vacías o de otro ancho, distancia fuera de ``[0, n]``, qubits sin
            lectura útil (:attr:`AssignmentMatrix.faulty`) o sistema singular.
    """
    width = len(matrices)
    if width < 1:
        raise ValueError("hace falta una matriz de asignación por bit")
    if any(m.faulty for m in matrices):
        raise ValueError("hay qubits con lectura defectuosa: no se puede mitigar")
    d = min(width, DEFAULT_MAX_DISTANCE) if distance is None else distance
    if not 0 <= d <= width:
        raise ValueError(f"distancia {d} fuera de [0, {width}]")
    keys = sorted(k for k, v in counts.items() if v > 0)
    if not keys:
        raise ValueError("cuentas vacías: nada que mitigar")
    if any(len(k) != width for k in keys):
        raise ValueError(f"las cadenas deben tener {width} bits, uno por matriz")
    shots = sum(counts[k] for k in keys)
    bits = np.array([[int(c) for c in key] for key in keys], dtype=np.intp)
    probabilities = np.array([counts[k] / shots for k in keys])
    w = np.ones((len(keys), len(keys)))
    for k, matrix in enumerate(matrices):
        w *= matrix.matrix()[np.ix_(bits[:, k], bits[:, k])]
    hamming = (bits[:, None, :] != bits[None, :, :]).sum(axis=2)
    w[hamming > d] = 0.0
    w /= w.sum(axis=0, keepdims=True)
    try:
        quasi = np.linalg.solve(w, probabilities)
        gamma = float(np.abs(np.linalg.inv(w)).sum(axis=0).max())
    except np.linalg.LinAlgError as exc:
        raise ValueError(f"sistema M3 singular: {exc}") from exc
    return Mitigated(
        quasi_probabilities={k: float(x) for k, x in zip(keys, quasi, strict=True)},
        distance=d,
        mitigation_overhead=gamma * gamma,
    )


def mitigated_metrics(
    quasi: Mapping[str, float], reference: Mapping[str, float]
) -> dict[str, float]:
    """Métricas comparables con las brutas: ``p_ideal`` (suma de las cuasiprobabilidades en el
    soporte ideal) y ``tvd`` (½ Σ |x - q|). Sin intervalo: no hay modelo binomial válido."""
    support = {k for k, p in reference.items() if p > 0}
    keys = set(quasi) | set(reference)
    return {
        "p_ideal": math.fsum(quasi.get(k, 0.0) for k in support),
        "tvd": 0.5 * math.fsum(abs(quasi.get(k, 0.0) - reference.get(k, 0.0)) for k in keys),
    }
