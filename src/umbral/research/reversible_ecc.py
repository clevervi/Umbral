"""Suma de puntos controlada con aritmética reversible, sin tablas (#134).

Suma un punto clásico P = (x₂, y₂) a un punto cuántico R = (x₁, y₁) de una curva
y² = x³ + a·x + b sobre F_p, en el sitio y controlada por un qubit c:
(x, y) ← R + c·P. Es la operación que el algoritmo de Shor para el ECDLP repite 2n veces, con
P = 2ʲ·G y 2ʲ·Q (Proos y Zalka, arXiv:quant-ph/0301141). La construcción sigue a Roetteler,
Naehrig, Svore y Lauter (ASIACRYPT 2017, arXiv:1706.06752, algoritmo 1) sobre la aritmética de
:mod:`umbral.research.reversible_arithmetic`:

1. x ← x - c·x₂, y ← y - c·y₂;
2. λ ← y/x (inversión, multiplicación y descomputación de la inversa);
3. y ← y - c·λ·x, que deja y = 0 si c = 1;
4. x ← x + c·(3x₂ - λ²), que deja x = x₂ - x₃;
5. y ← y + c·λ·x, que deja y = y₃ + y₂;
6. λ ← λ - y/x, que borra λ porque P, R y -(R + P) están en la misma recta;
7. y ← y - c·y₂ y x ← c·(x₂ - x) + (1 - c)·x, que deja (x₃, y₃).

Solo se controlan los pasos que cambian x e y: con c = 0, el paso 2 calcula y₁/x₁ y el 6 lo
borra, así que el resultado es la identidad para cualquier punto afín.

**Casos excepcionales.** La fórmula de la cuerda no vale si x₁ = x₂ (R = ±P) ni si x₃ = x₂
(R = -2P), ni con el punto del infinito, que no tiene coordenadas afines. Con c = 1 en esos
casos el resultado es incorrecto y, en general, λ queda sucio. Roetteler et al. los descartan
porque en una curva de 256 bits su probabilidad es despreciable; en las curvas diminutas de
este repositorio no lo es, y :func:`exceptional_rows` la mide. Nada aquí usa curvas ni claves
reales (UMBRAL-0008): las curvas de 256 bits de los tests son sintéticas.
"""

from __future__ import annotations

import math
import random
from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from fractions import Fraction
from typing import Final, Literal

from umbral.engines.ir import Circuit
from umbral.research.ecdlp_toy import EllipticCurve, Point, synthetic_curve
from umbral.research.reversible_arithmetic import (
    KALISKI_METHODS,
    BatchSimulator,
    BitSimulator,
    BuilderSink,
    DepthCounter,
    GateCounter,
    GateSink,
    KaliskiMethod,
    Machine,
    QubitPool,
    Step,
    controlled_mod_add,
    largest_prime_below,
    mod_add_constant,
    mod_div,
    mod_double,
    mod_inv,
    mod_mul,
    mod_square,
)

__all__ = [
    "DIVISIONS",
    "DIVISION_DEPTH_BITS",
    "EXCEPTIONAL_SAMPLES",
    "KALISKI_METHODS",
    "MULTIPLICATIONS",
    "POINT_ADDITION_BITS",
    "POINT_ADDITION_REGISTERS",
    "DivisionMethod",
    "ExactExceptionalRow",
    "ExceptionalRow",
    "KaliskiMethod",
    "MultiplicationMethod",
    "PointAdditionResources",
    "addition_weights",
    "average_exceptional_bound",
    "average_exceptional_bound_bits",
    "build_point_addition",
    "build_point_addition_complete",
    "count_point_addition",
    "count_point_addition_complete",
    "division_comparison_markdown",
    "division_comparison_rows",
    "division_depth_markdown",
    "evaluate_point_addition",
    "evaluate_point_addition_batch",
    "evaluate_point_addition_complete",
    "evaluate_point_addition_complete_batch",
    "exact_exceptional_markdown",
    "exact_exceptional_rows",
    "exceptional_bound",
    "exceptional_fraction_exact",
    "exceptional_markdown",
    "exceptional_paths",
    "exceptional_residues",
    "exceptional_rows",
    "hasse_order_lower_bound",
    "is_exceptional",
    "point_add_complete",
    "point_add_constant",
    "point_addition_complete_depth",
    "point_addition_depth",
    "point_addition_markdown",
    "point_addition_qubits",
    "point_addition_rows",
    "toffoli_point_addition",
]

DivisionMethod = Literal["bennett", "fused"]
"""Cómo se calcula λ ← y/x: ``"bennett"`` (línea base de #134: inversión con Bennett,
multiplicación y descomputación de la inversa, cuatro pasadas de Kaliski) o ``"fused"``
(:func:`~umbral.research.reversible_arithmetic.mod_div`, dos pasadas, #142)."""

DIVISIONS: Final[tuple[DivisionMethod, ...]] = ("bennett", "fused")

MultiplicationMethod = Literal["standard", "direct"]
"""``"standard"`` calcula y descomputa el producto en un temporal; ``"direct"`` acumula
``b_i·2^i·(control·a)`` en el destino con :func:`mod_double` y :func:`controlled_mod_add`."""

MULTIPLICATIONS: Final[tuple[MultiplicationMethod, ...]] = ("standard", "direct")

POINT_ADDITION_REGISTERS: Final = ("control", "x", "y")
"""Registros de datos, en el orden en que se reservan: control (1 qubit), x e y (n + 1)."""


def _run(steps: Sequence[Step], inverse: bool) -> None:
    for step in reversed(steps) if inverse else steps:
        step(inverse)


def _check_kaliski(kaliski: object) -> KaliskiMethod:
    if kaliski not in KALISKI_METHODS:
        raise ValueError(f"Kaliski desconocido: {kaliski!r}; opciones: {KALISKI_METHODS}")
    return kaliski


def _divide(  # noqa: PLR0913, PLR0917 - registros, módulo y opciones
    m: Machine,
    y: Sequence[int],
    x: Sequence[int],
    lam: list[int],
    p: int,
    division: DivisionMethod = "bennett",
    kaliski: KaliskiMethod = "restoring",
) -> Step:
    """Paso que hace λ ← y/x con λ a 0 (0 si x = 0). Su inverso borra λ si vale y/x."""
    n = len(x) - 1
    request = _check_kaliski(kaliski)
    compact = request == "shared"

    def step(inv: bool) -> None:
        if division == "fused":
            mod_div(m, x[:n], y[:n], lam, p, inverse=inv, kaliski=request)
            return
        t = m.borrow(n + 1)
        _run(
            [
                lambda i: mod_inv(m, x[:n], t, p, inverse=i, kaliski=request),
                lambda i: mod_mul(m, y[:n], t[:n], lam, p, inverse=i, compact=compact),
                lambda i: mod_inv(m, x[:n], t, p, inverse=not i, kaliski=request),
            ],
            inv,
        )
        m.give_back(t)

    return step


def _controlled_product_direct(  # noqa: PLR0913, PLR0917 - control, factores, destino y p
    m: Machine,
    control: int,
    a: Sequence[int],
    b: Sequence[int] | None,
    target: Sequence[int],
    p: int,
    subtract: bool,
    compact: bool = False,
) -> Step:
    """Producto controlado directo: acumula ``target ± c·a·b`` sin calcular y descomputar
    el producto entero en un registro aparte. ``a`` y ``b`` son de n + 1 qubits (``b=None``
    para ``a²``)."""
    n = len(a) - 1
    if len(target) != n + 1 or (b is not None and len(b) != n + 1):
        raise ValueError("_controlled_product_direct necesita registros de n + 1 qubits")
    factor_bits: list[int] = [*a[:n], *([] if b is None else list(b[:n]))]
    if control in factor_bits:
        raise ValueError("el control no puede compartir qubit con los factores")

    def step(inv: bool) -> None:
        temp = m.borrow(n + 1)
        load = [
            (control, q, t) if q != control else (control, t)
            for q, t in zip(a[:n], temp[:n], strict=True)
        ]
        m.gates(load, False)
        bits = a[:n] if b is None else b[:n]
        effective_subtract = subtract != inv
        for i, bit in enumerate(bits):
            controlled_mod_add(
                m, bit, temp[:n], target, p, inverse=effective_subtract, compact=compact
            )
            if i != n - 1:
                mod_double(m, temp, p, compact=compact)
        for _ in range(n - 1):
            mod_double(m, temp, p, inverse=True, compact=compact)
        m.gates(load, True)
        m.give_back(temp)

    return step


def _controlled_product(  # noqa: PLR0913, PLR0917 - control, factores, destino, signo y p
    m: Machine,
    control: int,
    a: Sequence[int],
    b: Sequence[int] | None,
    target: Sequence[int],
    p: int,
    subtract: bool,
    multiplication: MultiplicationMethod = "standard",
    compact: bool = False,
) -> Step:
    """Paso que hace target ← target ± c·a·b mod p (a² si ``b`` es ``None``), con a y b de
    n + 1 qubits. Los registros se cortan al ejecutar el paso, no al crearlo, porque
    ``mod_double`` reetiqueta en el sitio las listas que recibe (λ entre ellas)."""
    if multiplication not in MULTIPLICATIONS:
        raise ValueError(
            f"multiplicación desconocida: {multiplication!r}; opciones: {MULTIPLICATIONS}"
        )
    if multiplication == "direct":
        return _controlled_product_direct(m, control, a, b, target, p, subtract, compact)
    n = len(a) - 1

    def step(inv: bool) -> None:
        t = m.borrow(n + 1)

        def product(i: bool) -> None:
            if b is None:
                mod_square(m, a[:n], t, p, inverse=i, compact=compact)
            else:
                mod_mul(m, a[:n], b[:n], t, p, inverse=i, compact=compact)

        _run(
            [
                product,
                lambda i: controlled_mod_add(
                    m, control, t[:n], target, p, inverse=i != subtract, compact=compact
                ),
                lambda i: product(not i),
            ],
            inv,
        )
        m.give_back(t)

    return step


def _controlled_negate(
    m: Machine, control: int, x: Sequence[int], p: int, compact: bool = False
) -> Step:
    """Paso que hace x ← -c·x + (1 - c)·x mod p con un registro auxiliar y un intercambio
    controlado."""
    n = len(x) - 1

    def step(inv: bool) -> None:
        t = m.borrow(n + 1)
        swap: list[tuple[int, ...]] = []
        for qa, qb in zip(x[:n], t[:n], strict=True):
            swap += [(qb, qa), (control, qa, qb), (qb, qa)]
        _run(
            [
                lambda i: controlled_mod_add(
                    m, control, x[:n], t, p, inverse=not i, compact=compact
                ),  # t = -cx
                lambda i: controlled_mod_add(
                    m, control, t[:n], x, p, inverse=i, compact=compact
                ),  # x = (1-c)x
                lambda i: m.gates(swap, i),
            ],
            inv,
        )
        m.give_back(t)

    return step


def _point_add_steps(  # noqa: PLR0913, PLR0917 - registros, punto y opciones
    m: Machine,
    control: int,
    x: Sequence[int],
    y: Sequence[int],
    point: tuple[int, int],
    p: int,
    lam: list[int],
    division: DivisionMethod,
    multiplication: MultiplicationMethod = "standard",
    kaliski: KaliskiMethod = "restoring",
) -> list[Step]:
    """Pasos de la suma afín de Roetteler et al., con λ en el registro ``lam``."""
    x2, y2 = point[0] % p, point[1] % p
    compact = kaliski == "shared"
    return [
        lambda i: mod_add_constant(m, -x2, x, p, control=control, inverse=i, compact=compact),
        lambda i: mod_add_constant(m, -y2, y, p, control=control, inverse=i, compact=compact),
        _divide(m, y, x, lam, p, division, kaliski),
        _controlled_product(
            m,
            control,
            lam,
            x,
            y,
            p,
            subtract=True,
            multiplication=multiplication,
            compact=compact,
        ),
        lambda i: mod_add_constant(m, 3 * x2, x, p, control=control, inverse=i, compact=compact),
        _controlled_product(
            m,
            control,
            lam,
            None,
            x,
            p,
            subtract=True,
            multiplication=multiplication,
            compact=compact,
        ),
        _controlled_product(
            m,
            control,
            lam,
            x,
            y,
            p,
            subtract=False,
            multiplication=multiplication,
            compact=compact,
        ),
        lambda i: _divide(m, y, x, lam, p, division, kaliski)(not i),
        lambda i: mod_add_constant(m, -y2, y, p, control=control, inverse=i, compact=compact),
        _controlled_negate(m, control, x, p, compact),
        lambda i: mod_add_constant(m, x2, x, p, control=control, inverse=i, compact=compact),
    ]


def point_add_constant(  # noqa: PLR0913, PLR0917 - registros, punto y opciones
    m: Machine,
    control: int,
    x: Sequence[int],
    y: Sequence[int],
    point: tuple[int, int],
    p: int,
    *,
    inverse: bool = False,
    division: DivisionMethod = "bennett",
    multiplication: MultiplicationMethod = "standard",
    kaliski: KaliskiMethod = "restoring",
) -> None:
    """(x, y) ← (x, y) + c·P en el sitio, con x e y de n + 1 qubits en [0, p).

    Correcto para todo punto afín R si c = 0, y para R afín no excepcional si c = 1
    (:func:`is_exceptional`). Con ``inverse`` resta c·P. ``division`` elige cómo se calcula y
    se borra λ (:data:`DivisionMethod`); las dos dan el mismo resultado para toda entrada con
    x, y en [0, p), casos excepcionales incluidos (#142).
    """
    if division not in DIVISIONS:
        raise ValueError(f"división desconocida: {division!r}; opciones: {DIVISIONS}")
    if multiplication not in MULTIPLICATIONS:
        raise ValueError(
            f"multiplicación desconocida: {multiplication!r}; opciones: {MULTIPLICATIONS}"
        )
    request = _check_kaliski(kaliski)
    n = len(x) - 1
    if len(y) != n + 1 or p >> n:
        raise ValueError(f"point_add_constant necesita x, y de n + 1 qubits y p < 2ⁿ (n = {n})")
    lam = m.borrow(n + 1)
    _run(
        _point_add_steps(m, control, x, y, point, p, lam, division, multiplication, request),
        inverse,
    )
    m.give_back(lam)


def _inv_or_zero(value: int, p: int) -> int:
    value %= p
    return pow(value, -1, p) if value else 0


def _generic_affine_add_output(
    p: int, point: tuple[int, int], start: tuple[int, int]
) -> tuple[int, int, int]:
    """Salida (x, y) y valor final de λ de :func:`point_add_constant` con c = 1, en aritmética
    clásica módulo p. Sirve para conocer exactamente la corrección de cada caso especial."""
    x2, y2 = point[0] % p, point[1] % p
    x1, y1 = start[0] % p, start[1] % p
    dx, dy = (x1 - x2) % p, (y1 - y2) % p
    lam = dy * _inv_or_zero(dx, p) % p
    y3 = (dy - lam * dx) % p
    x4 = (dx + 3 * x2 - lam * lam) % p
    y5 = (y3 + lam * x4) % p
    # La inversa de mod_mul (y de mod_div) corre las coordenadas: mod_mul hace
    # z ← 2^(n-1)·z + x·y, así que su inversa es z ← 2^-(n-1)·(z - x·y).
    n = p.bit_length()
    lam_final = (pow(2, -(n - 1), p) * (lam - y5 * _inv_or_zero(x4, p))) % p
    return (x2 - x4) % p, (y5 - y2) % p, lam_final


def _double_point(p: int, a: int, point: tuple[int, int]) -> tuple[int, int] | None:
    x, y = point[0] % p, point[1] % p
    denom = 2 * y % p
    if denom == 0:
        return None
    lam = (3 * x * x + a) * pow(denom, -1, p) % p
    x3 = (lam * lam - 2 * x) % p
    return x3, (lam * (x - x3) - y) % p


def _curve_add(
    p: int, a: int, first: tuple[int, int] | None, second: tuple[int, int] | None
) -> tuple[int, int] | None:
    if first is None:
        return second
    if second is None:
        return first
    x1, y1 = first[0] % p, first[1] % p
    x2, y2 = second[0] % p, second[1] % p
    if x1 == x2:
        if (y1 + y2) % p == 0:
            return None
        return _double_point(p, a, (x1, y1))
    lam = (y2 - y1) * pow((x2 - x1) % p, -1, p) % p
    x3 = (lam * lam - x1 - x2) % p
    return x3, (lam * (x1 - x3) - y1) % p


@dataclass(frozen=True, slots=True)
class _CompleteCorrection:
    """Entrada especial de la suma exacta: estado de entrada, salida deseada y salida genérica
    de Roetteler et al. (con el λ que deja). ``desired`` es ``None`` para el infinito."""

    input_inf: int
    input_x: int
    input_y: int
    desired: tuple[int, int] | None
    generic_x: int
    generic_y: int
    generic_lam: int


def _complete_corrections(p: int, a: int, point: tuple[int, int]) -> list[_CompleteCorrection]:
    x2, y2 = point[0] % p, point[1] % p
    generator = (x2, y2)
    double = _double_point(p, a, generator)
    candidates: list[tuple[int, int]] = []
    for candidate in (
        generator,
        (x2, (-y2) % p),
        None if double is None else (double[0], (-double[1]) % p),
    ):
        if candidate is not None and candidate not in candidates:
            candidates.append(candidate)
    corrections: list[_CompleteCorrection] = []
    for candidate in candidates:
        desired = _curve_add(p, a, candidate, generator)
        gx, gy, glam = _generic_affine_add_output(p, generator, candidate)
        if desired is None or (gx, gy) != desired or glam:
            corrections.append(
                _CompleteCorrection(0, candidate[0], candidate[1], desired, gx, gy, glam)
            )
    # La representación canónica del infinito usa coordenadas (0, 0) con el bit infinity = 1.
    infinity_start = (0, 0)
    desired_from_infinity = generator
    gx, gy, glam = _generic_affine_add_output(p, generator, infinity_start)
    corrections.append(_CompleteCorrection(1, 0, 0, desired_from_infinity, gx, gy, glam))
    return corrections


def _xor_equal_flag(  # noqa: PLR0913, PLR0917 - registros y constante objetivo
    m: Machine,
    flag: int,
    control: int,
    infinity: int,
    x: Sequence[int],
    y: Sequence[int],
    n: int,
    target_inf: int,
    target_x: int,
    target_y: int,
) -> None:
    """Hace ``flag ^= c · [infinity = target_inf] · [x = target_x] · [y = target_y]`` con
    comparación bit a bit reversible y ancillas de trabajo limpias. Compara los n bits bajos de
    x e y: los estados válidos tienen el bit alto a 0."""
    literals: list[tuple[int, bool]] = [(control, True), (infinity, bool(target_inf))]
    literals += [(x[i], bool((target_x >> i) & 1)) for i in range(n)]
    literals += [(y[i], bool((target_y >> i) & 1)) for i in range(n)]
    flip = [qubit for qubit, expected in literals if not expected]
    bits = [qubit for qubit, _ in literals]
    workspace = m.borrow(len(bits) - 1)
    m.gates([(qubit,) for qubit in flip], False)
    chain = [(bits[0], bits[1], workspace[0])]
    chain += [(workspace[i - 2], bits[i], workspace[i - 1]) for i in range(2, len(bits))]
    m.gates(chain, False)
    m.gates([(workspace[-1], flag)], False)
    m.gates(chain, True)
    m.gates([(qubit,) for qubit in flip], True)
    m.give_back(workspace)


def _apply_complete_correction(  # noqa: PLR0913, PLR0917 - registros y corrección
    m: Machine,
    flag: int,
    infinity: int,
    x: Sequence[int],
    y: Sequence[int],
    lam: Sequence[int],
    n: int,
    item: _CompleteCorrection,
) -> None:
    """Aplica a los registros la corrección de un caso especial, controlada por ``flag``."""
    desired_x, desired_y = (0, 0) if item.desired is None else item.desired
    for bit in range(n + 1):
        if (item.generic_lam >> bit) & 1:
            m.gates([(flag, lam[bit])], False)
        if ((item.generic_x ^ desired_x) >> bit) & 1:
            m.gates([(flag, x[bit])], False)
        if ((item.generic_y ^ desired_y) >> bit) & 1:
            m.gates([(flag, y[bit])], False)
    if int(item.desired is None) != item.input_inf:
        m.gates([(flag, infinity)], False)


def point_add_complete(  # noqa: PLR0913, PLR0917 - registros, curva y opciones
    m: Machine,
    control: int,
    infinity: int,
    x: Sequence[int],
    y: Sequence[int],
    point: tuple[int, int],
    p: int,
    a: int,
    *,
    inverse: bool = False,
    division: DivisionMethod = "bennett",
    multiplication: MultiplicationMethod = "standard",
    kaliski: KaliskiMethod = "restoring",
) -> None:
    """Suma controlada exacta |c⟩|O o R⟩ → |c⟩|R + c·P⟩ con todas las ancillas limpias.

    La representación de un punto es (``infinity``, ``x``, ``y``): el infinito es
    ``infinity = 1, x = y = 0`` y un punto afín es ``infinity = 0`` con ``(x, y)`` en
    y² = x³ + a·x + b sobre F_p. Implementa la suma afín de :func:`point_add_constant` y corrige
    de forma reversible sus casos especiales (infinito, R = P, R = -P, R = -2P), limpiando el
    λ que la suma genérica deja sucio. Es exacta para todos los puntos válidos de la curva y
    ambos valores del control; con ``inverse`` resta c·P. No modifica los registros de datos
    fuera de los tres indicados.
    """
    if division not in DIVISIONS:
        raise ValueError(f"división desconocida: {division!r}; opciones: {DIVISIONS}")
    if multiplication not in MULTIPLICATIONS:
        raise ValueError(
            f"multiplicación desconocida: {multiplication!r}; opciones: {MULTIPLICATIONS}"
        )
    request = _check_kaliski(kaliski)
    n = len(x) - 1
    if len(y) != n + 1 or p >> n:
        raise ValueError(f"point_add_complete necesita x, y de n + 1 qubits y p < 2ⁿ (n = {n})")
    qubits = [control, infinity, *x, *y]
    if len(set(qubits)) != len(qubits):
        raise ValueError("los registros de point_add_complete comparten qubits")
    x2, y2 = point[0] % p, point[1] % p
    if inverse:
        y2 = (-y2) % p
    point = (x2, y2)
    corrections = _complete_corrections(p, a % p, point)
    flags = m.borrow(len(corrections))
    for flag, item in zip(flags, corrections, strict=True):
        _xor_equal_flag(
            m,
            flag,
            control,
            infinity,
            x,
            y,
            n,
            item.input_inf,
            item.input_x,
            item.input_y,
        )
    lam = m.borrow(n + 1)
    _run(
        _point_add_steps(m, control, x, y, point, p, lam, division, multiplication, request),
        False,
    )
    for flag, item in zip(flags, corrections, strict=True):
        _apply_complete_correction(m, flag, infinity, x, y, lam, n, item)
    for flag, item in zip(flags, corrections, strict=True):
        desired_inf = int(item.desired is None)
        desired_x, desired_y = (0, 0) if item.desired is None else item.desired
        _xor_equal_flag(m, flag, control, infinity, x, y, n, desired_inf, desired_x, desired_y)
    m.give_back(flags)
    m.give_back(lam)


def is_exceptional(p: int, first: tuple[int, int], second: tuple[int, int]) -> bool:
    """Si R + P cae en un caso que la fórmula de la cuerda no cubre: x_R = x_P (R = ±P) o
    x_{R+P} = x_P (R = -2P). Solo usa aritmética clásica módulo p."""
    (x1, y1), (x2, y2) = first, second
    if (x1 - x2) % p == 0:
        return True
    lam = (y1 - y2) * pow(x1 - x2, -1, p) % p
    x3 = (lam * lam - x1 - x2) % p
    return x3 == x2 % p


@dataclass(frozen=True, slots=True)
class PointAdditionResources:
    """Recuento exacto de una suma de puntos controlada módulo p."""

    field_bits: int
    qubits: int
    toffoli: int
    cx: int
    x: int


def _apply(
    p: int,
    point: tuple[int, int],
    sink: GateSink,
    division: DivisionMethod = "bennett",
    kaliski: KaliskiMethod = "restoring",
) -> tuple[dict[str, list[int]], int]:
    n = p.bit_length()
    m = Machine(sink, QubitPool())
    regs = {"control": m.pool.register(1), "x": m.pool.register(n + 1), "y": m.pool.register(n + 1)}
    point_add_constant(
        m, regs["control"][0], regs["x"], regs["y"], point, p, division=division, kaliski=kaliski
    )
    return regs, m.pool.num_qubits


def build_point_addition(
    p: int,
    point: tuple[int, int],
    *,
    division: DivisionMethod = "bennett",
    kaliski: KaliskiMethod = "restoring",
) -> Circuit:
    """Circuito de la IR de la suma controlada de ``point`` módulo p."""
    sink = BuilderSink()
    _, total = _apply(p, point, sink, division, kaliski)
    return sink.circuit(total, name=f"point_add_p{p}")


def count_point_addition(
    p: int,
    point: tuple[int, int],
    *,
    division: DivisionMethod = "bennett",
    kaliski: KaliskiMethod = "restoring",
) -> PointAdditionResources:
    """Recuento exacto del mismo generador que construye el circuito, sin guardar puertas."""
    counter = GateCounter()
    _, total = _apply(p, point, counter, division, kaliski)
    return PointAdditionResources(
        p.bit_length(), total, counter.ccx_count, counter.cx_count, counter.x_count
    )


def point_addition_depth(
    p: int,
    point: tuple[int, int],
    *,
    division: DivisionMethod = "bennett",
    kaliski: KaliskiMethod = "restoring",
) -> int:
    """Profundidad Toffoli de la suma controlada con
    :class:`~umbral.research.reversible_arithmetic.DepthCounter` (#142)."""
    counter = DepthCounter()
    _apply(p, point, counter, division, kaliski)
    return counter.depth


def toffoli_point_addition(  # noqa: PLR0911 - opciones de división, producto y Kaliski
    n: int,
    division: DivisionMethod = "bennett",
    multiplication: MultiplicationMethod = "standard",
    kaliski: KaliskiMethod = "restoring",
) -> int:
    """Toffoli de la suma de puntos en función de n = bits de p, en forma cerrada.

    ``"bennett"``: cuatro inversiones (dos por división), ocho multiplicaciones o cuadrados,
    cinco sumas de constante controladas y la negación controlada, 616n² + 331n + 8.
    ``"fused"``: cada división pasa de 2·(122n² + 48n) + 16n² + 4n - 4 a 128n² + 48n - 4
    (:func:`~umbral.research.reversible_arithmetic.mod_div`), 352n² + 227n + 8. Con
    ``multiplication="direct"`` se sustituyen los tres productos controlados (dos productos y
    un cuadrado) por la versión directa: 580n² + 293n - 4 con Bennett y 316n² + 189n - 4 con
    la división fusionada. Con ``kaliski="shared"`` (#239/#248/#250/#254) la variante compacta
    propaga la suma y la duplicación modulares compactas a todas las operaciones de la suma:
    504n² + 271n + 24 con Bennett, 288n² + 183n + 24 con fusión, 474n² + 239n + 12 con producto
    directo y Bennett, y 258n² + 151n + 12 con producto directo y fusión. Los tests las comparan
    con :func:`count_point_addition` y :func:`count_point_addition_complete`."""
    if multiplication not in MULTIPLICATIONS:
        raise ValueError(
            f"multiplicación desconocida: {multiplication!r}; opciones: {MULTIPLICATIONS}"
        )
    request = _check_kaliski(kaliski)
    if request == "shared":
        if multiplication == "direct":
            if division == "fused":
                return 258 * n * n + 151 * n + 12
            return 474 * n * n + 239 * n + 12
        if division == "fused":
            return 288 * n * n + 183 * n + 24
        return 504 * n * n + 271 * n + 24
    if multiplication == "direct":
        if division == "fused":
            return 316 * n * n + 189 * n - 4
        return 580 * n * n + 293 * n - 4
    if division == "fused":
        return 352 * n * n + 227 * n + 8
    return 616 * n * n + 331 * n + 8


def point_addition_qubits(n: int, division: DivisionMethod = "bennett") -> int:
    """Qubits de la suma de puntos: 14n + 10 con Bennett, 13n + 9 con la división fusionada,
    que no necesita el registro de la inversa."""
    return 13 * n + 9 if division == "fused" else 14 * n + 10


def evaluate_point_addition_batch(
    p: int,
    point: tuple[int, int],
    inputs: Sequence[tuple[int, int, int]],
    *,
    division: DivisionMethod = "bennett",
    kaliski: KaliskiMethod = "restoring",
) -> list[tuple[int, int, int, bool]]:
    """Aplica la suma controlada a muchos estados de la base a la vez con
    :class:`~umbral.research.reversible_arithmetic.BatchSimulator` (#142).

    ``inputs`` son tripletas (c, x₁, y₁). Devuelve, para cada una, (c, x, y, limpio): el estado
    final de los registros de datos y si todas las ancillas volvieron a 0. Si no están limpias,
    x e y no tienen significado. No falla en los casos excepcionales: los marca."""
    n = p.bit_length()
    pool = QubitPool()
    initial = {"control": pool.register(1), "x": pool.register(n + 1), "y": pool.register(n + 1)}
    sim = BatchSimulator(len(inputs))
    for key, column in zip(("control", "x", "y"), zip(*inputs, strict=True), strict=True):
        sim.write(initial[key], [v % p if key != "control" else v for v in column])
    regs, total = _apply(p, point, sim, division, kaliski)
    data = {q for reg in regs.values() for q in reg}
    dirty = sim.dirty | sim.nonzero([q for q in range(total) if q not in data])
    controls, xs, ys = (sim.read(regs[key]) for key in ("control", "x", "y"))
    return [
        (c, x, y, not (dirty >> k) & 1)
        for k, (c, x, y) in enumerate(zip(controls, xs, ys, strict=True))
    ]


def evaluate_point_addition(  # noqa: PLR0913 - registros y opciones explícitas
    p: int,
    point: tuple[int, int],
    control: int,
    start: tuple[int, int],
    *,
    division: DivisionMethod = "bennett",
    kaliski: KaliskiMethod = "restoring",
) -> tuple[int, int]:
    """Aplica la suma controlada a un estado de la base con :class:`BitSimulator` y devuelve
    (x, y). Falla con ``AssertionError`` si alguna ancilla queda sucia (casos excepcionales)."""
    n = p.bit_length()
    pool = QubitPool()
    initial = {"control": pool.register(1), "x": pool.register(n + 1), "y": pool.register(n + 1)}
    sim = BitSimulator()
    sim.write(initial["control"], control)
    sim.write(initial["x"], start[0] % p)
    sim.write(initial["y"], start[1] % p)
    regs, total = _apply(p, point, sim, division, kaliski)
    data = {q for reg in regs.values() for q in reg}
    leftover = [q for q in range(total) if q not in data and (sim.state >> q) & 1]
    if leftover:
        raise AssertionError(f"ancillas sucias al final: {leftover}")
    if sim.read(regs["control"]) != control:
        raise AssertionError("el control cambió")
    return sim.read(regs["x"]), sim.read(regs["y"])


def _apply_complete(  # noqa: PLR0913, PLR0917 - módulo, curva, punto y opciones
    p: int,
    a: int,
    point: tuple[int, int],
    sink: GateSink,
    division: DivisionMethod = "bennett",
    inverse: bool = False,
    multiplication: MultiplicationMethod = "standard",
    kaliski: KaliskiMethod = "restoring",
) -> tuple[dict[str, list[int]], int]:
    n = p.bit_length()
    m = Machine(sink, QubitPool())
    regs = {
        "control": m.pool.register(1),
        "infinity": m.pool.register(1),
        "x": m.pool.register(n + 1),
        "y": m.pool.register(n + 1),
    }
    point_add_complete(
        m,
        regs["control"][0],
        regs["infinity"][0],
        regs["x"],
        regs["y"],
        point,
        p,
        a,
        inverse=inverse,
        division=division,
        multiplication=multiplication,
        kaliski=kaliski,
    )
    return regs, m.pool.num_qubits


def build_point_addition_complete(  # noqa: PLR0913
    p: int,
    a: int,
    point: tuple[int, int],
    *,
    division: DivisionMethod = "bennett",
    inverse: bool = False,
    multiplication: MultiplicationMethod = "standard",
    kaliski: KaliskiMethod = "restoring",
) -> Circuit:
    """Circuito de la IR de la suma exacta de ``point`` sobre y² = x³ + a·x + b sobre F_p.

    El registro es ``control`` (qubit 0), ``infinity`` (qubit 1), ``x`` (qubits 2..n+2) e
    ``y`` (qubits n+3..2n+3), con n = bits de p. Todas las ancillas quedan a |0⟩ en los estados
    válidos (el infinito es ``infinity = 1, x = y = 0``). ``multiplication`` elige el producto
    controlado estándar o el directo."""
    sink = BuilderSink()
    _, total = _apply_complete(p, a, point, sink, division, inverse, multiplication, kaliski)
    return sink.circuit(total, name=f"point_add_complete_p{p}")


def count_point_addition_complete(  # noqa: PLR0913
    p: int,
    a: int,
    point: tuple[int, int],
    *,
    division: DivisionMethod = "bennett",
    inverse: bool = False,
    multiplication: MultiplicationMethod = "standard",
    kaliski: KaliskiMethod = "restoring",
) -> PointAdditionResources:
    """Recuento exacto del generador de :func:`build_point_addition_complete`."""
    counter = GateCounter()
    _, total = _apply_complete(p, a, point, counter, division, inverse, multiplication, kaliski)
    return PointAdditionResources(
        p.bit_length(), total, counter.ccx_count, counter.cx_count, counter.x_count
    )


def evaluate_point_addition_complete(  # noqa: PLR0913, PLR0917 - registros
    p: int,
    a: int,
    point: tuple[int, int],
    control: int,
    infinity: int,
    start: tuple[int, int],
    *,
    division: DivisionMethod = "bennett",
    inverse: bool = False,
    multiplication: MultiplicationMethod = "standard",
    kaliski: KaliskiMethod = "restoring",
) -> tuple[int, int, int]:
    """Aplica la suma exacta a un estado base y devuelve ``(infinity, x, y)``. Comprueba que
    todas las ancillas quedan limpias y que el control y el bit de infinito son válidos."""
    n = p.bit_length()
    pool = QubitPool()
    initial = {
        "control": pool.register(1),
        "infinity": pool.register(1),
        "x": pool.register(n + 1),
        "y": pool.register(n + 1),
    }
    sim = BitSimulator()
    sim.write(initial["control"], control)
    sim.write(initial["infinity"], infinity)
    sim.write(initial["x"], start[0] % p)
    sim.write(initial["y"], start[1] % p)
    regs, total = _apply_complete(p, a, point, sim, division, inverse, multiplication, kaliski)
    data = {q for reg in regs.values() for q in reg}
    leftover = [q for q in range(total) if q not in data and (sim.state >> q) & 1]
    if leftover:
        raise AssertionError(f"ancillas sucias al final: {leftover}")
    if sim.read(regs["control"]) != control:
        raise AssertionError("el control cambió")
    return sim.read(regs["infinity"]), sim.read(regs["x"]), sim.read(regs["y"])


def point_addition_complete_depth(  # noqa: PLR0913
    p: int,
    a: int,
    point: tuple[int, int],
    *,
    division: DivisionMethod = "bennett",
    inverse: bool = False,
    multiplication: MultiplicationMethod = "standard",
    kaliski: KaliskiMethod = "restoring",
) -> int:
    """Profundidad Toffoli por orden ASAP de la suma exacta (:class:`DepthCounter`)."""
    counter = DepthCounter()
    _apply_complete(p, a, point, counter, division, inverse, multiplication, kaliski)
    return counter.depth


def evaluate_point_addition_complete_batch(  # noqa: PLR0913
    p: int,
    a: int,
    point: tuple[int, int],
    inputs: Sequence[tuple[int, int, int, int]],
    *,
    division: DivisionMethod = "bennett",
    inverse: bool = False,
    multiplication: MultiplicationMethod = "standard",
    kaliski: KaliskiMethod = "restoring",
) -> list[tuple[int, int, int, int, bool]]:
    """Versión por lotes de :func:`evaluate_point_addition_complete` con
    :class:`BatchSimulator`. ``inputs`` son ``(control, infinity, x, y)``; devuelve
    ``(control, infinity, x, y, limpio)``."""
    n = p.bit_length()
    pool = QubitPool()
    initial = {
        "control": pool.register(1),
        "infinity": pool.register(1),
        "x": pool.register(n + 1),
        "y": pool.register(n + 1),
    }
    sim = BatchSimulator(len(inputs))
    for key, column in zip(
        ("control", "infinity", "x", "y"), zip(*inputs, strict=True), strict=True
    ):
        values = [v % p if key in ("x", "y") else v for v in column]
        sim.write(initial[key], values)
    regs, total = _apply_complete(p, a, point, sim, division, inverse, multiplication, kaliski)
    data = {q for reg in regs.values() for q in reg}
    dirty = sim.dirty | sim.nonzero([q for q in range(total) if q not in data])
    controls, infinities, xs, ys = (
        sim.read(regs[key]) for key in ("control", "infinity", "x", "y")
    )
    return [
        (c, inf, x, y, not (dirty >> k) & 1)
        for k, (c, inf, x, y) in enumerate(zip(controls, infinities, xs, ys, strict=True))
    ]


# --- Casos excepcionales en el algoritmo de Shor --------------------------------------------

EXCEPTIONAL_SAMPLES: Final = 4096
"""Caminos muestreados por curva cuando 4^t pasa de este número (si no, se recorren todos)."""


@dataclass(frozen=True, slots=True)
class ExceptionalRow:
    """Fracción de caminos (a, b) del algoritmo de Shor en que alguna suma controlada activa cae
    en un caso excepcional, para una curva sintética de orden primo r con t = n + 1 qubits por
    exponente. Con ``exhaustive`` se recorren los 4^t caminos; si no, una muestra."""

    field_bits: int
    prime: int
    order: int
    counting_qubits: int
    paths: int
    exceptional: int
    exhaustive: bool

    @property
    def fraction(self) -> float:
        return self.exceptional / self.paths


def exceptional_paths(  # noqa: PLR0913 - curva, puntos, t, inicio y muestreo keyword-only
    curve: EllipticCurve,
    generator: tuple[int, int],
    target: tuple[int, int],
    counting_qubits: int,
    start: tuple[int, int],
    *,
    samples: int | None = None,
    seed: int = 0,
) -> tuple[int, int]:
    """(caminos, caminos excepcionales) del registro de punto que empieza en ``start`` y recibe,
    por cada bit j a 1 de a y luego de b, la suma de 2ʲ·G y de 2ʲ·Q. Un camino es excepcional
    si alguna de esas sumas tiene el registro en el infinito o cae en :func:`is_exceptional`.
    Solo usa la ley de grupo clásica."""
    t = counting_qubits
    addends: list[Point] = []
    for base in (generator, target):
        point: Point = base
        for _ in range(t):
            addends.append(point)
            point = curve.add(point, point)
    p = curve.prime
    total = 1 << (2 * t)
    if samples is None or samples >= total:
        paths: Iterator[int] = iter(range(total))
        count = total
    else:
        rng = random.Random(seed)  # noqa: S311 - muestreo de caminos, no criptografía
        paths = (rng.randrange(total) for _ in range(samples))
        count = samples
    exceptional = 0
    for path in paths:
        register: Point = start
        for j, addend in enumerate(addends):
            if not (path >> j) & 1 or addend is None:
                continue
            if register is None or is_exceptional(p, register, addend):
                exceptional += 1
                break
            register = curve.add(register, addend)
    return count, exceptional


def _shor_instance(n: int, seed: int) -> tuple[EllipticCurve, tuple[int, int], int, int, int]:
    """Curva sintética de orden primo r sobre el mayor primo de n bits, generador G y los
    escalares k (Q = k·G) y s (registro inicial s·G) derivados de la semilla, en [1, r)."""
    p = largest_prime_below(n)
    curve, generator = synthetic_curve(p, seed)
    order = curve.cardinality()
    rng = random.Random(f"{seed}-{p}")  # noqa: S311 - escalares de prueba, no claves
    k = 1 + rng.randrange(order - 1)
    s = 1 + rng.randrange(order - 1)
    return curve, generator, order, k, s


def exceptional_rows(bits: Sequence[int], seed: int = 41) -> list[ExceptionalRow]:
    """Una fila por tamaño: la curva sintética de orden primo sobre el mayor primo de n bits
    (``synthetic_curve(p, seed)``), Q = k·G y registro inicial s·G con k y s derivados de la
    semilla, y t = n + 1. Exhaustivo si 4^t ≤ :data:`EXCEPTIONAL_SAMPLES`; si no, una muestra.
    La fracción exacta de las mismas instancias la da :func:`exact_exceptional_rows`."""
    rows: list[ExceptionalRow] = []
    for n in bits:
        curve, generator, order, k, s = _shor_instance(n, seed)
        target = curve.multiply(k, generator)
        start = curve.multiply(s, generator)
        if target is None or start is None:
            raise ValueError(f"curva degenerada para p = {curve.prime}")
        t = n + 1
        exhaustive = 4**t <= EXCEPTIONAL_SAMPLES
        count, bad = exceptional_paths(
            curve,
            generator,
            target,
            t,
            start,
            samples=None if exhaustive else EXCEPTIONAL_SAMPLES,
            seed=seed,
        )
        rows.append(ExceptionalRow(n, curve.prime, order, t, count, bad, exhaustive))
    return rows


# --- Fracción exacta y cotas demostradas (#141) ----------------------------------------------
#
# Todo se expresa con escalares módulo r = ord(G): antes de la suma i el registro vale e·G y la
# suma i añade wᵢ·G, con wᵢ = 2ⁱ (bits de a) y k·2ⁱ (bits de b). La suma activa es excepcional
# si y solo si e ∈ {0, wᵢ, -wᵢ, -2wᵢ} (infinito, R = P, R = -P, R = -2P). Las demostraciones
# están en docs/research/reversible-arithmetic.md#demostración-de-las-cotas.


def addition_weights(order: int, k: int, counting_qubits: int) -> list[int]:
    """Pesos wᵢ mod r de las 2t sumas: 2ⁱ·G para los bits de a y 2ⁱ·Q = k·2ⁱ·G para los de b."""
    t = counting_qubits
    return [pow(2, i, order) for i in range(t)] + [k * pow(2, i, order) % order for i in range(t)]


def exceptional_residues(order: int, weight: int) -> frozenset[int]:
    """Los e mod r para los que sumar weight·G a e·G es excepcional: {0, w, -w, -2w}."""
    w = weight % order
    return frozenset({0, w, -w % order, -2 * w % order})


def exceptional_fraction_exact(order: int, k: int, counting_qubits: int, start: int) -> Fraction:
    """Fracción exacta de los 4^t caminos (a, b) en que alguna suma activa es excepcional, con
    el registro en start·G y Q = k·G.

    Programación dinámica sobre e mod r: en cada suma, la mitad de la masa (c = 0) se queda y la
    otra mitad (c = 1) avanza wᵢ, salvo la que está en un residuo excepcional, que se cuenta
    como mala y sale del cálculo. Equivale a recorrer los 4^t caminos, pero cuesta O(t·r)
    operaciones con enteros, sin muestreo ni coma flotante.
    """
    if order < 3:
        raise ValueError(f"el orden debe ser ≥ 3; recibido {order}")
    t = counting_qubits
    mass = [0] * order  # caminos con el prefijo hasta la suma i, en unidades de 2^(2t - i)
    mass[start % order] = 1
    bad = 0
    for i, w in enumerate(addition_weights(order, k, t)):
        blocked = exceptional_residues(order, w)
        moved = mass.copy()  # c = 0: la mitad de cada prefijo se queda
        for x in blocked:
            bad += mass[x] << (2 * t - i - 1)
        for x, value in enumerate(mass):
            if value and x not in blocked:  # c = 1: avanza w si no es excepcional
                moved[(x + w) % order] += value
        mass = moved
    return Fraction(bad, 1 << (2 * t))


def exceptional_bound(order: int, counting_qubits: int, start: int) -> Fraction:
    """Cota demostrada B(s) ≥ fracción excepcional para un registro inicial s·G fijo y cualquier
    k ≢ 0.

    Fase de a: eᵢ = s + A con A uniforme en [0, 2ⁱ); la suma i aporta Nᵢ(s)/2^(i+1), con Nᵢ(s)
    los A del intervalo que caen en un residuo excepcional (se cuentan exactamente). Fase de b:
    a ya es uniforme en [0, 2ᵗ), así que cada residuo tiene probabilidad ≤ ⌈2ᵗ/r⌉/2ᵗ y cada suma
    aporta ≤ 2·⌈2ᵗ/r⌉/2ᵗ. La cota es la suma de todas (unión). Cuesta O(t).
    """
    r, t = order, counting_qubits
    total = Fraction(0)
    for i in range(t):
        span = 1 << i
        hits = 0
        for v in exceptional_residues(r, span):
            first = (v - start) % r  # menor A ≥ 0 con s + A ≡ v
            if first < span:
                hits += (span - 1 - first) // r + 1
        total += Fraction(hits, 2 * span)
    return total + t * Fraction(2 * -(-(1 << t) // r), 1 << t)


def average_exceptional_bound(order: int, counting_qubits: int) -> Fraction:
    """Cota demostrada de la media de la fracción excepcional con s uniforme en [1, r): cada una
    de las 2t sumas es excepcional con probabilidad ≤ ½·4/(r - 1), luego la media ≤ 4t/(r - 1).
    Vale para cualquier k ≢ 0 y no necesita conocer la curva, solo r = ord(G)."""
    if order < 3:
        raise ValueError(f"el orden debe ser ≥ 3; recibido {order}")
    return Fraction(4 * counting_qubits, order - 1)


def hasse_order_lower_bound(p: int) -> int:
    """Cota inferior entera del orden de una curva de orden primo sobre F_p: por Hasse,
    r ≥ p + 1 - 2√p = (√p - 1)² ≥ (⌊√p⌋ - 1)²."""
    return (math.isqrt(p) - 1) ** 2


def average_exceptional_bound_bits(n: int) -> Fraction:
    """4t/(r - 1) con t = n + 1 y r acotado por :func:`hasse_order_lower_bound` del mayor primo
    de n bits. Supone que G genera una curva de orden primo; no construye ninguna curva."""
    return average_exceptional_bound(hasse_order_lower_bound(largest_prime_below(n)), n + 1)


@dataclass(frozen=True, slots=True)
class ExactExceptionalRow:
    """Fracción exacta de caminos excepcionales y sus cotas para la instancia de
    :func:`exceptional_rows` del mismo tamaño (misma curva, k y s)."""

    field_bits: int
    prime: int
    order: int
    counting_qubits: int
    start: int
    exact: Fraction
    bound: Fraction
    average_bound: Fraction


def exact_exceptional_rows(bits: Sequence[int], seed: int = 41) -> list[ExactExceptionalRow]:
    rows: list[ExactExceptionalRow] = []
    for n in bits:
        curve, _, order, k, s = _shor_instance(n, seed)
        t = n + 1
        rows.append(
            ExactExceptionalRow(
                n,
                curve.prime,
                order,
                t,
                s,
                exceptional_fraction_exact(order, k, t, s),
                exceptional_bound(order, t, s),
                average_exceptional_bound(order, t),
            )
        )
    return rows


# --- Tablas de docs/research/reversible-arithmetic.md -----------------------------------------

POINT_ADDITION_BITS: Final = (4, 8, 16, 32, 64, 128, 256)


def point_addition_rows(bits: Sequence[int] = POINT_ADDITION_BITS) -> list[tuple[int, int, int]]:
    """(n, qubits, Toffoli) de la suma controlada, de las formas cerradas 14n + 10 y
    :func:`toffoli_point_addition`. Los tests las comparan con :func:`count_point_addition`
    hasta 64 bits; a 256 bits el recuento directo tarda unos 16 s y da lo mismo."""
    return [(n, 14 * n + 10, toffoli_point_addition(n)) for n in bits]


def point_addition_markdown(rows: Sequence[tuple[int, int, int]]) -> str:
    lines = ["| n | Qubits | Toffoli |", "|---:|---:|---:|"]
    lines += [f"| {n} | {q} | {t:,} |".replace(",", " ") for n, q, t in rows]
    return "\n".join(lines)


def exceptional_markdown(rows: Sequence[ExceptionalRow]) -> str:
    lines = [
        "| n | p | r | t | Caminos | Excepcionales | Fracción |",
        "|---:|---:|---:|---:|---|---:|---:|",
    ]
    for row in rows:
        paths = f"{row.paths} (todos)" if row.exhaustive else f"{row.paths} (muestra)"
        lines.append(
            f"| {row.field_bits} | {row.prime} | {row.order} | {row.counting_qubits} | {paths}"
            f" | {row.exceptional} | {row.fraction:.4f} |".replace(".", ",")
        )
    return "\n".join(lines)


def exact_exceptional_markdown(rows: Sequence[ExactExceptionalRow]) -> str:
    lines = [
        "| n | r | t | s | Fracción exacta | Cota B(s) | Cota media 4t/(r - 1) |",
        "|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for row in rows:
        values = (float(row.exact), min(1.0, float(row.bound)), min(1.0, float(row.average_bound)))
        cells = " | ".join(f"{v:.6f}".replace(".", ",") for v in values)
        lines.append(
            f"| {row.field_bits} | {row.order} | {row.counting_qubits} | {row.start} | {cells} |"
        )
    return "\n".join(lines)


def division_comparison_rows(
    bits: Sequence[int] = POINT_ADDITION_BITS,
) -> list[tuple[int, int, int, int, int]]:
    """(n, qubits y Toffoli con Bennett, qubits y Toffoli con la división fusionada) de la suma
    controlada, de las formas cerradas que los tests comparan con :func:`count_point_addition`
    (#142)."""
    return [
        (
            n,
            point_addition_qubits(n),
            toffoli_point_addition(n),
            point_addition_qubits(n, "fused"),
            toffoli_point_addition(n, "fused"),
        )
        for n in bits
    ]


def division_comparison_markdown(rows: Sequence[tuple[int, int, int, int, int]]) -> str:
    lines = [
        "| n | Qubits (Bennett) | Toffoli (Bennett) | Qubits (fusionada) | Toffoli (fusionada) "
        "| Cociente de Toffoli |",
        "|---:|---:|---:|---:|---:|---:|",
    ]
    for n, qb, tb, qf, tf in rows:
        ratio = f"{tf / tb:.3f}".replace(".", ",")
        tb_s, tf_s = (f"{v:,}".replace(",", " ") for v in (tb, tf))
        lines.append(f"| {n} | {qb} | {tb_s} | {qf} | {tf_s} | {ratio} |")
    return "\n".join(lines)


DIVISION_DEPTH_BITS: Final = (8, 16, 32)
"""Tamaños de la tabla de profundidad de la suma de puntos (#142)."""

_DEPTH_POINT: Final = (3, 5)
"""Punto clásico de la tabla de profundidad: la profundidad no depende de él, solo las ``x`` y
``cx``, que no cuentan."""


def division_depth_markdown(bits: Sequence[int] = DIVISION_DEPTH_BITS) -> str:
    """Profundidad Toffoli de la suma controlada con cada división, medida con
    :func:`point_addition_depth` módulo el mayor primo de n bits."""
    lines = [
        "| n | Profundidad (Bennett) | Profundidad (fusionada) | Cociente |",
        "|---:|---:|---:|---:|",
    ]
    for n in bits:
        p = largest_prime_below(n)
        base, fused = (point_addition_depth(p, _DEPTH_POINT, division=d) for d in DIVISIONS)
        ratio = f"{fused / base:.3f}".replace(".", ",")
        base_s, fused_s = (f"{v:,}".replace(",", " ") for v in (base, fused))
        lines.append(f"| {n} | {base_s} | {fused_s} | {ratio} |")
    return "\n".join(lines)
