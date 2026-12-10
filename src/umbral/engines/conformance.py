"""Suite de conformidad de motores (#31): circuitos canónicos con resultado analítico.

Ningún adaptador se acepta sin pasarla (UMBRAL-0004). Cada :class:`ConformanceCase` trae su
distribución exacta, calculada a mano y no con otro simulador; los circuitos Clifford aleatorios,
que no tienen fórmula cerrada, se comparan con el motor de referencia y con la propiedad de los
estados estabilizadores (Aaronson y Gottesman, 2004): sus probabilidades son 0 o 1/2ᵏ.

Tolerancias absolutas por probabilidad (:data:`TOLERANCES`) y test χ² de bondad de ajuste con
tasa de falso positivo :data:`ALPHA` para las ejecuciones con shots. El χ² se calcula con la
función gamma incompleta regularizada (solo ``math``), sin SciPy.
"""

from __future__ import annotations

import math
import random
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Final

from umbral.core.contracts import Precision
from umbral.engines.ir import Circuit, CircuitBuilder, Operation

__all__ = [
    "ALPHA",
    "TOLERANCES",
    "ConformanceCase",
    "bell",
    "canonical_cases",
    "chi_square_pvalue",
    "chi_square_statistic",
    "ghz",
    "grover",
    "grover_success_probability",
    "qft",
    "qft_squared_case",
    "random_clifford",
]

TOLERANCES: Final[Mapping[Precision, float]] = {"complex64": 1e-5, "complex128": 1e-10}
"""Error absoluto admitido en cada probabilidad. complex64 tiene ~7 cifras significativas y
acumula error con la profundidad; complex128 deja margen sobre el error de redondeo (~1e-15). Son los valores de METHODOLOGY §5."""

ALPHA: Final = 1e-4
"""Tasa de falso positivo de cada test χ²: con semillas fijas el resultado es determinista, y
con semillas nuevas un motor correcto falla una de cada 10 000 veces."""


@dataclass(frozen=True, slots=True)
class ConformanceCase:
    """Circuito canónico y su distribución exacta (cadenas big-endian; las ausentes valen 0)."""

    name: str
    circuit: Circuit
    expected: Mapping[str, float]


# --------------------------------------------------------------------------------------------
# Circuitos
# --------------------------------------------------------------------------------------------


def bell() -> Circuit:
    return CircuitBuilder(2, name="bell").h(0).cx(0, 1).build()


def ghz(n: int) -> Circuit:
    b = CircuitBuilder(n, name=f"ghz{n}").h(0)
    for q in range(n - 1):
        b.cx(q, q + 1)
    return b.build()


def _prepare(b: CircuitBuilder, n: int, x: int) -> None:
    for q in range(n):
        if (x >> (n - 1 - q)) & 1:
            b.x(q)


def _append_qft(b: CircuitBuilder, n: int) -> None:
    """QFT de libro con el qubit 0 como bit más significativo, inversiones finales incluidas."""
    for j in range(n):
        b.h(j)
        for k in range(j + 1, n):
            b.cp(math.pi / 2 ** (k - j), k, j)
    for j in range(n // 2):
        b.swap(j, n - 1 - j)


def qft(n: int, x: int = 0) -> Circuit:
    """QFT sobre el estado base ``|x⟩``: distribución uniforme 1/2ⁿ."""
    b = CircuitBuilder(n, name=f"qft{n}_{x}")
    _prepare(b, n, x)
    _append_qft(b, n)
    return b.build()


def qft_squared_case(n: int, x: int) -> ConformanceCase:
    """QFT² |x⟩ = |-x mod 2ⁿ⟩: comprueba las fases, que una sola QFT no deja ver."""
    b = CircuitBuilder(n, name=f"qft2_{n}_{x}")
    _prepare(b, n, x)
    _append_qft(b, n)
    _append_qft(b, n)
    target = format((-x) % 2**n, f"0{n}b")
    return ConformanceCase(f"qft2-{n}-{x}", b.build(), {target: 1.0})


def _flip_zeros(b: CircuitBuilder, n: int, marked: int) -> None:
    for q in range(n):
        if not (marked >> (n - 1 - q)) & 1:
            b.x(q)


def grover(n: int, marked: int, iterations: int | None = None) -> Circuit:
    """Grover con oráculo de fase sobre ``marked`` y difusor estándar.

    Por defecto usa la iteración óptima ``round(π / (4θ) - 1/2)`` con ``sin θ = 2^(-n/2)``.
    """
    if iterations is None:
        iterations = _optimal_iterations(n)
    qubits = list(range(n))
    b = CircuitBuilder(n, name=f"grover{n}_{marked}")
    for q in qubits:
        b.h(q)
    for _ in range(iterations):
        _flip_zeros(b, n, marked)
        b.mcz(qubits)
        _flip_zeros(b, n, marked)
        for q in qubits:
            b.h(q).x(q)
        b.mcz(qubits)
        for q in qubits:
            b.x(q).h(q)
    return b.build()


def _optimal_iterations(n: int) -> int:
    theta = math.asin(2 ** (-n / 2))
    return round(math.pi / (4 * theta) - 0.5)


def grover_success_probability(n: int, iterations: int) -> float:
    """Probabilidad exacta del estado marcado tras ``iterations``: sin²((2k+1)θ)."""
    theta = math.asin(2 ** (-n / 2))
    return math.sin((2 * iterations + 1) * theta) ** 2


def _grover_case(n: int, marked: int) -> ConformanceCase:
    k = _optimal_iterations(n)
    p = grover_success_probability(n, k)
    rest = (1 - p) / (2**n - 1)
    expected = {format(i, f"0{n}b"): (p if i == marked else rest) for i in range(2**n)}
    return ConformanceCase(f"grover-{n}-{marked}", grover(n, marked), expected)


_CLIFFORD_1Q = ("h", "s", "sdg", "x", "y", "z")
_CLIFFORD_2Q = ("cx", "cz", "swap")


def random_clifford(n: int, depth: int, seed: int) -> Circuit:
    """Circuito Clifford aleatorio y reproducible (puertas de 1 y 2 qubits)."""
    rng = random.Random(seed)  # noqa: S311 - generador de casos de prueba, no criptografía
    ops: list[Operation] = []
    for _ in range(depth):
        if n > 1 and rng.random() < 0.5:
            ops.append(Operation(rng.choice(_CLIFFORD_2Q), tuple(rng.sample(range(n), 2))))
        else:
            ops.append(Operation(rng.choice(_CLIFFORD_1Q), (rng.randrange(n),)))
    return Circuit(n, tuple(ops), name=f"clifford{n}_{depth}_{seed}")


def canonical_cases() -> tuple[ConformanceCase, ...]:
    """Casos con distribución analítica: Bell, GHZ(n), QFT sobre estados base, QFT² y Grover."""
    cases = [ConformanceCase("bell", bell(), {"00": 0.5, "11": 0.5})]
    for n in (2, 3, 5, 8):
        cases.append(ConformanceCase(f"ghz-{n}", ghz(n), {"0" * n: 0.5, "1" * n: 0.5}))
    for n, x in ((1, 1), (3, 0), (3, 5), (4, 11)):
        uniform = {format(i, f"0{n}b"): 1 / 2**n for i in range(2**n)}
        cases.append(ConformanceCase(f"qft-{n}-{x}", qft(n, x), uniform))
    cases.extend(qft_squared_case(n, x) for n, x in ((2, 1), (3, 3), (4, 6), (5, 19)))
    cases.extend(_grover_case(3, marked) for marked in (0, 5, 7))
    return tuple(cases)


# --------------------------------------------------------------------------------------------
# Estadística
# --------------------------------------------------------------------------------------------


def chi_square_statistic(counts: Mapping[str, int], expected: Mapping[str, float]) -> float:
    """Estadístico de Pearson. Una cuenta en un resultado de probabilidad 0 da ``inf``."""
    shots = sum(counts.values())
    if shots <= 0:
        raise ValueError("no hay cuentas")
    stat = 0.0
    for key in set(counts) | set(expected):
        p = expected.get(key, 0.0)
        observed = counts.get(key, 0)
        if p <= 0:
            if observed:
                return math.inf
            continue
        e = shots * p
        stat += (observed - e) ** 2 / e
    return stat


def _upper_regularized_gamma(a: float, x: float) -> float:
    """Q(a, x) = Γ(a, x) / Γ(a): serie para x < a + 1 y fracción continua (Lentz) si no."""
    if x <= 0:
        return 1.0
    log_prefactor = a * math.log(x) - x - math.lgamma(a)
    if x < a + 1:
        term = total = 1 / a
        ap = a
        for _ in range(10_000):
            ap += 1
            term *= x / ap
            total += term
            if abs(term) < abs(total) * 1e-15:
                break
        return max(0.0, 1 - total * math.exp(log_prefactor))
    tiny = 1e-300
    b = x + 1 - a
    c = 1 / tiny
    d = 1 / b
    h = d
    for i in range(1, 10_000):
        an = -i * (i - a)
        b += 2
        d = an * d + b
        d = tiny if abs(d) < tiny else d
        c = b + an / c
        c = tiny if abs(c) < tiny else c
        d = 1 / d
        delta = d * c
        h *= delta
        if abs(delta - 1) < 1e-15:
            break
    return math.exp(log_prefactor) * h


def chi_square_pvalue(counts: Mapping[str, int], expected: Mapping[str, float]) -> float:
    """p-valor del test χ² de bondad de ajuste (grados de libertad = resultados posibles - 1)."""
    stat = chi_square_statistic(counts, expected)
    if math.isinf(stat):
        return 0.0
    dof = sum(1 for p in expected.values() if p > 0) - 1
    if dof < 1:
        return 1.0
    return _upper_regularized_gamma(dof / 2, stat / 2)
