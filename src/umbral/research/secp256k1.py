"""Parámetros públicos de secp256k1 y ley de grupo clásica independiente (#228).

La curva de Bitcoin es ``y² = x³ + 7`` sobre ``F_p`` con

- ``p = 2²⁵⁶ - 2³² - 977``;
- ``a = 0``, ``b = 7``;
- generador ``G`` de orden primo ``n`` y cofactor ``1`` (SEC 2 v2.0, Bitcoin Core).

Este módulo **no es criptografía de producción**: usa Python puro, no es de tiempo constante y
no debe usarse para custodiar claves, firmar transacciones ni operar con fondos reales
(UMBRAL-0008). Su función es ser el oráculo clásico de referencia para la investigación
cuántica sobre la curva real, con las constantes públicas validadas de forma independiente y
las comprobaciones de pertenencia y de ley de grupo.

La primalidad de ``p`` y ``n`` se comprueba con Miller-Rabin fuerte con 25 bases fijas: es una
prueba probable, no una demostración determinista a 256 bits, y así se declara. El orden ``n``
se verifica además verificando ``n·G = O`` y ``n`` primo; el cofactor ``1`` es el valor publicado
en SEC 2 y se contrasta con el intervalo de Hasse, sin contar los puntos de toda la curva aquí.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from typing import Final, cast

__all__ = [
    "COFACTOR",
    "GX",
    "GY",
    "A",
    "B",
    "G",
    "N",
    "P",
    "Point",
    "add",
    "curve_rhs",
    "double",
    "hasse_interval",
    "is_on_curve",
    "is_probable_prime",
    "multiply",
    "negate",
    "validate_point",
]

P: Final = 0xFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFEFFFFFC2F
"""Primo del campo: 2²⁵⁶ - 2³² - 977."""

A: Final = 0
"""Coeficiente ``a`` de y² = x³ + a·x + b."""

B: Final = 7
"""Coeficiente ``b`` de y² = x³ + 7."""

GX: Final = 0x79BE667EF9DCBBAC55A06295CE870B07029BFCDB2DCE28D959F2815B16F81798
"""Coordenada x del generador G (SEC 2)."""

GY: Final = 0x483ADA7726A3C4655DA4FBFC0E1108A8FD17B448A68554199C47D08FFB10D4B8
"""Coordenada y del generador G (SEC 2)."""

N: Final = 0xFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFEBAAEDCE6AF48A03BBFD25E8CD0364141
"""Orden del subgrupo generado por G (primo, SEC 2)."""

COFACTOR: Final = 1
"""Cofactor de secp256k1 (valor publicado en SEC 2; ver la documentación del módulo)."""

G: Final[tuple[int, int]] = (GX, GY)
"""Generador público G."""

type Point = tuple[int, int] | None
"""Punto afín ``(x, y)`` o ``None`` para el punto del infinito."""

_MR_BASES: Final = (
    2,
    3,
    5,
    7,
    11,
    13,
    17,
    19,
    23,
    29,
    31,
    37,
    41,
    43,
    47,
    53,
    59,
    61,
    67,
    71,
    73,
    79,
    83,
    89,
    97,
)
"""25 primeras bases primas para Miller-Rabin fuerte (probable primo, no determinista)."""


def _int(name: str, value: object) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise TypeError(f"{name} debe ser int; recibido {type(value).__name__}")
    return value


def is_probable_prime(n: int, bases: Sequence[int] = _MR_BASES) -> bool:
    """Miller-Rabin fuerte con las bases indicadas.

    Para ``n < 3.3·10²⁴`` las 13 primeras bases de :data:`MILLER_RABIN_BASES` de
    :mod:`umbral.research.arithmetic` ya son deterministas; a 256 bits esta función es una
    prueba **probable** con 25 bases fijas, no una demostración.
    """
    value = _int("n", n)
    if value < 2:
        return False
    small = (2, 3, 5, 7, 11, 13, 17, 19, 23, 29, 31, 37)
    for p in small:
        if value % p == 0:
            return value == p
    d, s = value - 1, 0
    while d % 2 == 0:
        d //= 2
        s += 1
    for a in bases:
        base = _int("base", a)
        if base < 2:
            raise ValueError(f"las bases de Miller-Rabin deben ser ≥ 2; recibido {base}")
        if base % value == 0:
            continue
        x = pow(base, d, value)
        if x in (1, value - 1):
            continue
        for _ in range(s - 1):
            x = x * x % value
            if x == value - 1:
                break
        else:
            return False
    return True


def curve_rhs(x: int) -> int:
    """Lado derecho ``x³ + 7 mod p``."""
    value = _int("x", x) % P
    return (value * value * value + B) % P


def is_on_curve(point: object) -> bool:
    """``True`` si ``point`` es el infinito o un punto afín válido de secp256k1."""
    if point is None:
        return True
    if not isinstance(point, tuple):
        return False
    items = cast("tuple[object, ...]", point)
    if len(items) != 2:
        return False
    x, y = items
    if (
        isinstance(x, bool)
        or isinstance(y, bool)
        or not isinstance(x, int)
        or not isinstance(y, int)
    ):
        return False
    if not (0 <= x < P and 0 <= y < P):
        return False
    return (y * y - curve_rhs(x)) % P == 0


def validate_point(point: object) -> Point:
    """Valida ``point`` y lo devuelve; ``ValueError``/``TypeError`` si no es válido."""
    if point is None:
        return None
    if not isinstance(point, tuple):
        raise TypeError(f"punto afín (x, y) o None; recibido {point!r}")
    items = cast("tuple[object, ...]", point)
    if len(items) != 2:
        raise TypeError(f"punto afín (x, y) o None; recibido {point!r}")
    x = _int("point.x", items[0])
    y = _int("point.y", items[1])
    if not (0 <= x < P and 0 <= y < P):
        raise ValueError(f"coordenadas fuera de [0, p): {point}")
    if (y * y - curve_rhs(x)) % P != 0:
        raise ValueError(f"{point} no pertenece a secp256k1")
    return (x, y)


def negate(point: Point) -> Point:
    """Inverso aditivo: ``(x, y) -> (x, -y)``; el infinito es su propio inverso."""
    valid = validate_point(point)
    if valid is None:
        return None
    return valid[0], (-valid[1]) % P


def add(first: Point, second: Point) -> Point:
    """Suma de dos puntos con la regla de la cuerda y la tangente (``a = 0``)."""
    p1 = validate_point(first)
    p2 = validate_point(second)
    if p1 is None:
        return p2
    if p2 is None:
        return p1
    x1, y1 = p1
    x2, y2 = p2
    if x1 == x2:
        if (y1 + y2) % P == 0:
            return None
        # En F_p con p impar, x1 = x2 y y1 + y2 ≠ 0 implica y1 = y2: tangente.
        slope = (3 * x1 * x1) * pow(2 * y1, -1, P) % P
    else:
        slope = (y2 - y1) * pow((x2 - x1) % P, -1, P) % P
    x3 = (slope * slope - x1 - x2) % P
    return x3, (slope * (x1 - x3) - y1) % P


def double(point: Point) -> Point:
    """Duplicación de un punto."""
    return add(point, point)


def multiply(scalar: int, point: Point) -> Point:
    """``scalar · point`` por duplicación y suma; admite escalares negativos y el infinito."""
    k = _int("scalar", scalar)
    valid = validate_point(point)
    if k < 0:
        k, valid = -k, negate(valid)
    result: Point = None
    addend = valid
    while k:
        if k & 1:
            result = add(result, addend)
        addend = add(addend, addend)
        k >>= 1
    return result


def hasse_interval() -> tuple[int, int]:
    """Cotas enteras de Hasse para #E(F_p) de secp256k1."""
    root = math.isqrt(P)
    return (root - 1) ** 2, (root + 1) ** 2
