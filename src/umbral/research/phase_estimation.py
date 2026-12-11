"""Experimento ``qft_qpe.v1``: QFT inversa y estimación de fase de pocos qubits (#89).

Pregunta: ¿cuánto se degradan en un procesador concreto la QFT inversa y la estimación de fase
(QPE) al crecer el número de qubits y de puertas de dos qubits, y hasta qué profundidad siguen
dando la fase correcta?

Dos familias de circuitos, con la convención de :mod:`umbral.research.shor`:

- **QFT inversa** de n qubits sobre el estado de Fourier de un entero x: H y una fase
  ``2π·x·2^j/2^n`` en cada qubit j (un estado producto, sin puertas de dos qubits) y después la
  QFT inversa, que lo devuelve a |x⟩. Es una QPE con un retroceso de fase perfecto: mide la QFT
  inversa y la lectura.
- **QPE** de U = p(2πφ) sobre su autoestado |1⟩, con t qubits de conteo y un objetivo (el qubit
  t): H en el conteo, X en el objetivo, U^(2^j) controlado por el qubit j y la QFT inversa del
  conteo. U^(2^j) es ``cp(2πφ·2^j)``: elevar una fase a una potencia no necesita
  exponenciación modular, que es lo que mide ``shor_order.v1``. Añade a la anterior t puertas
  controladas y el retroceso de fase real a través del objetivo.

En ambas el qubit j del conteo acaba con la fase ``2πφ·2^j`` (φ = x/2^n en la primera) y tras la
QFT inversa guarda el bit ``t-1-j`` de la estimación y, así que la cadena medida (bit clásico
j = qubit j) se lee directamente como y en binario. El objetivo no se mide.

Teoría (Cleve, Ekert, Macchiavello y Mosca, *Proc. R. Soc. Lond. A* 454, 339, 1998; Nielsen y
Chuang, §5.2): con Q = 2^t y δ = φ - y/Q, P(y) = sin²(πQδ)/(Q²·sin²(πδ)), y P(y) = 1 si δ = 0
cuando φ es exacta (k/Q). Una estimación es **correcta** si está a distancia circular menor que
1/Q de φ: con φ exacta solo y = k; si no, las dos más cercanas, que suman al menos 8/π² ≈ 0,81.

Las rotaciones se reducen a (-π, π] y se omiten las de ángulo nulo, que son la identidad para
cualquier entrada; las fases del experimento de QPU (#89) se eligen para que ninguna puerta
controlada lo sea. Solo usa stdlib.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from fractions import Fraction
from typing import Final, cast

from umbral.engines.ir import Circuit, CircuitBuilder, Operation

__all__ = [
    "EXPERIMENT_ID",
    "MAX_COUNTING_QUBITS",
    "correct_outcomes",
    "format_phase",
    "ideal_distribution",
    "inverse_operations",
    "parse_phase",
    "phase_angle",
    "qft_circuit",
    "qft_operations",
    "qpe_circuit",
    "success_probability",
]

EXPERIMENT_ID: Final = "qft_qpe.v1"
MAX_COUNTING_QUBITS: Final = 10
"""Tope de qubits de conteo en simulación; la lista de QPU tiene su propio límite, menor."""

_SELF_INVERSE: Final = frozenset({"h", "x", "cx", "ccx", "cswap", "swap"})
_PHASE_GATES: Final = frozenset({"p", "cp", "rz"})


def _check_counting(t: int) -> None:
    if isinstance(t, bool) or not 1 <= t <= MAX_COUNTING_QUBITS:
        raise ValueError(
            f"{EXPERIMENT_ID} admite entre 1 y {MAX_COUNTING_QUBITS} qubits de conteo; "
            f"recibido {t!r}"
        )


def _check_phase(phase: Fraction) -> None:
    # Un float pasaría la comparación y daría ángulos inexactos: solo se admite Fraction.
    if not isinstance(cast("object", phase), Fraction) or not 0 <= phase < 1:
        raise ValueError(f"la fase debe ser una Fraction en [0, 1); recibida {phase!r}")


# --- Bloques del circuito ------------------------------------------------------------------


def inverse_operations(ops: Sequence[Operation]) -> list[Operation]:
    """Inversa de una secuencia: orden inverso y cada puerta invertida."""
    inverse: list[Operation] = []
    for op in reversed(ops):
        if op.gate in _PHASE_GATES:
            inverse.append(Operation(op.gate, op.qubits, tuple(-p for p in op.params)))
        elif op.gate in _SELF_INVERSE:
            inverse.append(op)
        else:
            raise ValueError(f"sin inversa definida para {op.gate}")
    return inverse


def qft_operations(register: Sequence[int]) -> list[Operation]:
    """QFT sin intercambios finales. Si el qubit k del registro guarda el bit k (peso 2^k) de
    un entero b, al terminar está en |0⟩ + e^(2πi·b/2^(k+1))|1⟩."""
    ops: list[Operation] = []
    for k in range(len(register) - 1, -1, -1):
        ops.append(Operation("h", (register[k],)))
        for j in range(k - 1, -1, -1):
            ops.append(
                Operation("cp", (register[j], register[k]), (2 * math.pi / 2 ** (k - j + 1),))
            )
    return ops


def phase_angle(phase: Fraction, power: int) -> float:
    """Ángulo ``2π·φ·2^power`` reducido a (-π, π], calculado de forma exacta; 0 si la rotación
    es la identidad."""
    _check_phase(phase)
    if power < 0:
        raise ValueError(f"la potencia debe ser >= 0; recibida {power}")
    turns = (phase * 2**power) % 1
    if turns > Fraction(1, 2):
        turns -= 1
    return 2 * math.pi * float(turns)


def _readout(builder: CircuitBuilder, counting: Sequence[int]) -> Circuit:
    """QFT inversa del conteo y medida del qubit j en el bit j (la cadena se lee como y)."""
    for op in inverse_operations(qft_operations(tuple(reversed(counting)))):
        builder.gate(op.gate, *op.qubits, params=op.params)
    for j, qubit in enumerate(counting):
        builder.measure(qubit, j)
    return builder.build()


def qft_circuit(n: int, x: int) -> Circuit:
    """Estado de Fourier de x en n qubits (H y una fase por qubit) y QFT inversa: mide x."""
    _check_counting(n)
    if isinstance(x, bool) or not 0 <= x < 2**n:
        raise ValueError(f"x debe ser un entero en [0, 2^{n}); recibido {x!r}")
    phase = Fraction(x, 2**n)
    builder = CircuitBuilder(n, n, name=f"qft_n{n}_x{x}")
    for j in range(n):
        builder.h(j)
        angle = phase_angle(phase, j)
        if angle:
            builder.gate("p", j, params=(angle,))
    return _readout(builder, range(n))


def format_phase(phase: Fraction) -> str:
    """Fase como texto ``p/q`` (``0/1`` para 0), la forma de los parámetros del registro."""
    _check_phase(phase)
    return f"{phase.numerator}/{phase.denominator}"


def parse_phase(text: str) -> Fraction:
    """Inversa de :func:`format_phase`.

    Raises:
        ValueError: el texto no es ``p/q`` con una fracción en [0, 1).
    """
    numerator, slash, denominator = text.partition("/")
    if not slash or not numerator.isdigit() or not denominator.isdigit():
        raise ValueError(f"fase {text!r} no tiene la forma p/q")
    phase = Fraction(int(numerator), int(denominator))
    _check_phase(phase)
    return phase


def qpe_circuit(t: int, phase: Fraction) -> Circuit:
    """QPE de U = p(2πφ) sobre |1⟩: t qubits de conteo (0 … t-1) y el objetivo en el qubit t."""
    _check_counting(t)
    _check_phase(phase)
    target = t
    name = f"qpe_t{t}_phi{phase.numerator}_{phase.denominator}"
    builder = CircuitBuilder(t + 1, t, name=name).x(target)
    for j in range(t):
        builder.h(j)
    for j in range(t):
        angle = phase_angle(phase, j)
        if angle:
            builder.cp(angle, j, target)
    return _readout(builder, range(t))


# --- Teoría --------------------------------------------------------------------------------


def _circular_distance(a: Fraction, b: Fraction) -> Fraction:
    turns = (a - b) % 1
    return min(turns, 1 - turns)


def ideal_distribution(t: int, phase: Fraction) -> dict[str, float]:
    """Distribución exacta de la estimación y (cadenas de t bits), sin los resultados de
    probabilidad nula."""
    _check_counting(t)
    _check_phase(phase)
    q = 2**t
    probabilities: dict[str, float] = {}
    for y in range(q):
        delta = phase - Fraction(y, q)
        if (delta * q).denominator == 1:  # φ exacta: toda la probabilidad en y = Qφ
            p = 1.0 if delta == 0 else 0.0
        else:
            x = math.pi * float(delta)
            p = (math.sin(q * x) / (q * math.sin(x))) ** 2
        if p > 0:
            probabilities[format(y, f"0{t}b")] = p
    return probabilities


def correct_outcomes(t: int, phase: Fraction) -> frozenset[str]:
    """Estimaciones correctas: las y a distancia circular menor que 1/2^t de φ."""
    _check_counting(t)
    _check_phase(phase)
    q = 2**t
    return frozenset(
        format(y, f"0{t}b")
        for y in range(q)
        if _circular_distance(Fraction(y, q), phase) < Fraction(1, q)
    )


def success_probability(t: int, phase: Fraction) -> float:
    """Probabilidad teórica de obtener una estimación correcta."""
    ideal = ideal_distribution(t, phase)
    return math.fsum(ideal.get(y, 0.0) for y in correct_outcomes(t, phase))
