"""Experimento ``ghz_parity.v1``: fidelidad de un GHZ por oscilaciones de paridad (#104).

Pregunta: ¿el estado que prepara el circuito GHZ de n qubits en un procesador concreto tiene
entrelazamiento genuino de n partículas, y cuánto se aleja del ideal?

Medir solo en la base computacional (``ghz.v1``) da las poblaciones, no las coherencias. La
fidelidad con un GHZ de fase óptima, ``(|0…0⟩ + e^{iθ}|1…1⟩)/√2``, es ``F = (P + C)/2``:

- ``P = P(0…0) + P(1…1)``, las poblaciones, del circuito GHZ medido tal cual;
- ``C = 2|rho(0…0, 1…1)|``, la coherencia, de las oscilaciones de paridad: tras preparar el GHZ
  se mide cada qubit en la base de ``cos φ X + sin φ Y`` (``rz(-φ)`` y ``h`` antes de medir) y
  la paridad ``Π(φ) = Σ (-1)^{peso(x)} p(x)`` vale ``C cos(nφ + θ)`` más términos de frecuencias
  ``|q| < n`` (Leibfried et al., Nature 438, 639, 2005; Monz et al., PRL 106, 130506, 2011).

``F > 1/2`` certifica entrelazamiento genuino de n partículas: es el umbral del testigo de
fidelidad GHZ, y el GHZ de fase θ es equivalente al de fase 0 por operaciones locales.

Fases: ``φ_j = 2πj/N`` con ``N`` el menor impar mayor que ``n``. Las frecuencias de ``Π(φ)``
son ``n, n - 2, …, -n``; con ``N`` impar y ``N > n``, ``N`` no divide ninguna diferencia
``n - q`` (todas pares y ≤ 2n), así que la componente de Fourier de frecuencia ``n`` en esas
``N`` fases es exactamente ``rho(1…1, 0…0)``, sin mezcla de las demás. Con ``2n + 2`` fases
también funciona; ``N`` impar mínimo usa menos circuitos (3, 5, 7 y 9 para n = 2, 3, 5 y 8).

Incertidumbre: cada paridad medida con ``s`` disparos tiene varianza ``(1 - Π²)/s`` y las
poblaciones, ``P(1 - P)/s``; se propagan a ``C`` y ``F`` linealmente (método delta) y el
intervalo al 95 % es normal. ``C = 2|·|`` está sesgado hacia arriba en ``~sigma²/C``, despreciable
cuando ``C ≫ sigma``. Solo usa stdlib.
"""

from __future__ import annotations

import cmath
import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Final

from umbral.engines.ir import Circuit, CircuitBuilder
from umbral.research.entanglement import MAX_QUBITS, MIN_QUBITS, ideal_outcomes

__all__ = [
    "EXPERIMENT_ID",
    "Coherence",
    "Fidelity",
    "coherence",
    "fidelity",
    "fidelity_from_counts",
    "ideal_parity",
    "parity",
    "parity_circuit",
    "parity_phases",
    "phase_count",
]

EXPERIMENT_ID: Final = "ghz_parity.v1"


def _check(n: int) -> None:
    if isinstance(n, bool) or not MIN_QUBITS <= n <= MAX_QUBITS:
        raise ValueError(
            f"ghz_parity.v1 admite n entre {MIN_QUBITS} y {MAX_QUBITS}; recibido {n!r}"
        )


def phase_count(n: int) -> int:
    """Número de fases ``N``: el menor impar mayor que ``n``."""
    _check(n)
    return n + 1 if n % 2 == 0 else n + 2


def parity_phases(n: int) -> tuple[float, ...]:
    """Fases ``φ_j = 2πj/N``, ``j = 0 … N - 1``."""
    count = phase_count(n)
    return tuple(2 * math.pi * j / count for j in range(count))


def parity_circuit(n: int, index: int) -> Circuit:
    """GHZ de n qubits, ``rz(-φ)`` y ``h`` en cada qubit y medida del qubit i en el bit i.

    Medir Z tras ``h · rz(-φ)`` equivale a medir ``cos φ X + sin φ Y``. El nombre es el del GHZ
    con el sufijo ``_phi<j>`` (``bell_phi0``, ``ghz8_phi4``).
    """
    phases = parity_phases(n)
    if isinstance(index, bool) or not 0 <= index < len(phases):
        raise ValueError(f"fase {index!r} fuera de [0, {len(phases)}) para n = {n}")
    angle = -phases[index] if index else 0.0
    name = f"{'bell' if n == 2 else f'ghz{n}'}_phi{index}"
    builder = CircuitBuilder(n, n, name=name).h(0)
    for q in range(n - 1):
        builder.cx(q, q + 1)
    for q in range(n):
        builder.gate("rz", q, params=(angle,)).h(q)
    for q in range(n):
        builder.measure(q, q)
    return builder.build()


def _width(distribution: Mapping[str, float]) -> int:
    widths = {len(k) for k in distribution}
    if len(widths) != 1:
        raise ValueError("distribución vacía o con cadenas de bits de distinto ancho")
    return widths.pop()


def parity(distribution: Mapping[str, float]) -> float:
    """``Σ (-1)^{peso(x)} p(x)``. Admite cuentas, probabilidades o cuasiprobabilidades: la
    normaliza por su suma."""
    _width(distribution)
    total = math.fsum(distribution.values())
    if total <= 0:
        raise ValueError("distribución sin peso: no hay paridad que calcular")
    signed = math.fsum(-v if k.count("1") % 2 else v for k, v in distribution.items())
    return signed / total


def ideal_parity(n: int, phi: float) -> float:
    """Paridad del GHZ ideal en la fase ``phi``: ``cos(nφ)`` (clase ``published``)."""
    _check(n)
    return math.cos(n * phi)


@dataclass(frozen=True, slots=True)
class Coherence:
    """Coherencia ``C`` estimada de las paridades, su desviación típica y la fase ``θ`` de la
    oscilación, en (-π, π]."""

    value: float
    sigma: float
    phase: float


def coherence(
    n: int, parities: Sequence[float], variances: Sequence[float] | None = None
) -> Coherence:
    """``C = 2|I_n|`` con ``I_n = (1/N) Σ_j Π_j e^{-inφ_j}``.

    ``variances`` son las de cada paridad (por defecto 0: sin incertidumbre, p. ej. para
    probabilidades exactas o cuasiprobabilidades mitigadas).

    Raises:
        ValueError: no hay exactamente :func:`phase_count` paridades, o una varianza es negativa.
    """
    phases = parity_phases(n)
    if len(parities) != len(phases):
        raise ValueError(f"se esperaban {len(phases)} paridades para n = {n}, no {len(parities)}")
    var = [0.0] * len(phases) if variances is None else list(variances)
    if len(var) != len(phases) or any(v < 0 for v in var):
        raise ValueError("una varianza por paridad, todas >= 0")
    count = len(phases)
    cosines = [math.cos(n * phi) for phi in phases]
    sines = [math.sin(n * phi) for phi in phases]
    real = math.fsum(p * c for p, c in zip(parities, cosines, strict=True)) / count
    imag = math.fsum(p * s for p, s in zip(parities, sines, strict=True)) / count
    var_re = math.fsum(v * c * c for v, c in zip(var, cosines, strict=True)) / count**2
    var_im = math.fsum(v * s * s for v, s in zip(var, sines, strict=True)) / count**2
    cov = math.fsum(v * c * s for v, c, s in zip(var, cosines, sines, strict=True)) / count**2
    modulus = math.hypot(real, imag)
    if modulus > 0:
        var_mod = (real * real * var_re + imag * imag * var_im + 2 * real * imag * cov) / (
            modulus * modulus
        )
    else:
        var_mod = max(var_re, var_im)
    # Π(φ) = C cos(nφ + θ): real = (C/2) cos θ e imag = -(C/2) sin θ, θ ∈ (-π, π].
    phase = cmath.phase(complex(real, -imag))
    return Coherence(2 * modulus, 2 * math.sqrt(max(var_mod, 0.0)), phase)


@dataclass(frozen=True, slots=True)
class Fidelity:
    """``F = (P + C)/2`` con sus componentes y desviaciones típicas."""

    n: int
    populations: float
    populations_sigma: float
    coherence: Coherence

    @property
    def value(self) -> float:
        return (self.populations + self.coherence.value) / 2

    @property
    def sigma(self) -> float:
        return math.hypot(self.populations_sigma, self.coherence.sigma) / 2

    def interval(self, z: float) -> tuple[float, float]:
        """Intervalo normal ``F ± z·sigma`` recortado a [0, 1]. ``F`` estimada puede salir algo
        mayor que 1 por el ruido estadístico; el intervalo no."""
        half = z * self.sigma
        low = min(1.0, max(0.0, self.value - half))
        high = max(0.0, min(1.0, self.value + half))
        return low, high


def fidelity(
    population: Mapping[str, float], phase_distributions: Sequence[Mapping[str, float]]
) -> Fidelity:
    """Fidelidad sin incertidumbre, desde probabilidades exactas o cuasiprobabilidades: la
    distribución del GHZ medido tal cual y las de sus :func:`parity_circuit` en orden de fase."""
    n = _width(population)
    total = math.fsum(population.values())
    zeros, ones = ideal_outcomes(n)
    populations = (population.get(zeros, 0.0) + population.get(ones, 0.0)) / total
    parities = [parity(d) for d in phase_distributions]
    if any(_width(d) != n for d in phase_distributions):
        raise ValueError("las distribuciones de fase no tienen el ancho del GHZ")
    return Fidelity(n, populations, 0.0, coherence(n, parities))


def fidelity_from_counts(
    population: Mapping[str, int], phase_counts: Sequence[Mapping[str, int]]
) -> Fidelity:
    """Fidelidad con incertidumbre estadística desde cuentas medidas.

    Raises:
        ValueError: cuentas vacías, anchos distintos o número de fases incorrecto.
    """
    n = _width(population)
    shots = sum(population.values())
    if shots <= 0 or any(sum(c.values()) <= 0 for c in phase_counts):
        raise ValueError("cuentas vacías: no hay disparos que analizar")
    if any(_width(c) != n for c in phase_counts):
        raise ValueError("las cuentas de fase no tienen el ancho del GHZ")
    zeros, ones = ideal_outcomes(n)
    populations = (population.get(zeros, 0) + population.get(ones, 0)) / shots
    parities = [parity(c) for c in phase_counts]
    variances = [
        max(1.0 - p * p, 0.0) / sum(c.values()) for p, c in zip(parities, phase_counts, strict=True)
    ]
    return Fidelity(
        n,
        populations,
        math.sqrt(populations * (1 - populations) / shots),
        coherence(n, parities, variances),
    )
