"""Suma de puntos reversible exacta sobre secp256k1 real (#231).

Envuelve :func:`umbral.research.reversible_ecc.point_add_complete` con las constantes
públicas de :mod:`umbral.research.secp256k1` (``p`` y ``a = 0``). Sirve para validar la
construcción reversible exacta sobre la curva real de Bitcoin con puntos sintéticos públicos,
sin claves privadas, wallets, direcciones ni fondos reales (UMBRAL-0008).

Los puntos clásicos que se suman (``P``) se validan contra el oráculo clásico
:mod:`umbral.research.secp256k1`; el infinito se trata como la identidad y no emite puertas.
El circuito sigue siendo de juguete/validación lógica: no es el circuito Shor de 256 bits ni
incluye QEC, y la simulación de un estado base a 256 bits tarda varios segundos.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Final

from umbral.engines.ir import Circuit
from umbral.research.reversible_arithmetic import Machine
from umbral.research.reversible_ecc import (
    DIVISIONS,
    DivisionMethod,
    PointAdditionResources,
    build_point_addition_complete,
    count_point_addition_complete,
    evaluate_point_addition_complete,
    evaluate_point_addition_complete_batch,
    point_add_complete,
    point_addition_complete_depth,
)
from umbral.research.secp256k1 import A, P, Point, validate_point

__all__ = [
    "build_point_addition_secp256k1",
    "count_point_addition_secp256k1",
    "evaluate_point_addition_secp256k1",
    "evaluate_point_addition_secp256k1_batch",
    "point_add_secp256k1",
    "point_addition_secp256k1_depth",
]

_SECP_FIELD: Final = P
_SECP_A: Final = A


def _affine(point: Point) -> tuple[int, int]:
    valid = validate_point(point)
    if valid is None:
        raise ValueError("se necesita un punto afín de secp256k1, no el infinito")
    return valid


def _division(division: DivisionMethod) -> DivisionMethod:
    if division not in DIVISIONS:
        raise ValueError(f"división desconocida: {division!r}; opciones: {DIVISIONS}")
    return division


def point_add_secp256k1(  # noqa: PLR0913, PLR0917 - registros y opciones
    m: Machine,
    control: int,
    infinity: int,
    x: Sequence[int],
    y: Sequence[int],
    point: Point,
    *,
    inverse: bool = False,
    division: DivisionMethod = "fused",
) -> None:
    """Suma exacta |c⟩|R⟩ → |c⟩|R + c·P⟩ sobre secp256k1.

    ``point = None`` (el infinito) es la identidad y no emite puertas. Cualquier otro valor
    se valida contra la curva real; después se delega en ``point_add_complete`` con ``p`` y
    ``a = 0``.
    """
    _division(division)
    valid = validate_point(point)
    if valid is None:
        return
    point_add_complete(
        m,
        control,
        infinity,
        x,
        y,
        valid,
        _SECP_FIELD,
        _SECP_A,
        inverse=inverse,
        division=division,
    )


def build_point_addition_secp256k1(
    point: Point,
    *,
    division: DivisionMethod = "fused",
    inverse: bool = False,
) -> Circuit:
    """Circuito de la suma exacta de un punto afín de secp256k1."""
    return build_point_addition_complete(
        _SECP_FIELD, _SECP_A, _affine(point), division=division, inverse=inverse
    )


def count_point_addition_secp256k1(
    point: Point,
    *,
    division: DivisionMethod = "fused",
    inverse: bool = False,
) -> PointAdditionResources:
    """Recuento exacto del generador para una suma sobre secp256k1."""
    return count_point_addition_complete(
        _SECP_FIELD, _SECP_A, _affine(point), division=division, inverse=inverse
    )


def evaluate_point_addition_secp256k1(  # noqa: PLR0913 - registros
    point: Point,
    control: int,
    infinity: int,
    start: tuple[int, int],
    *,
    division: DivisionMethod = "fused",
    inverse: bool = False,
) -> tuple[int, int, int]:
    """Aplica la suma exacta a un estado base y devuelve ``(infinity, x, y)``."""
    return evaluate_point_addition_complete(
        _SECP_FIELD,
        _SECP_A,
        _affine(point),
        control,
        infinity,
        start,
        division=division,
        inverse=inverse,
    )


def evaluate_point_addition_secp256k1_batch(
    point: Point,
    inputs: Sequence[tuple[int, int, int, int]],
    *,
    division: DivisionMethod = "fused",
    inverse: bool = False,
) -> list[tuple[int, int, int, int, bool]]:
    """Versión por lotes; ``inputs`` son ``(control, infinity, x, y)`` y devuelve
    ``(control, infinity, x, y, limpio)``."""
    return evaluate_point_addition_complete_batch(
        _SECP_FIELD,
        _SECP_A,
        _affine(point),
        inputs,
        division=division,
        inverse=inverse,
    )


def point_addition_secp256k1_depth(
    point: Point,
    *,
    division: DivisionMethod = "fused",
    inverse: bool = False,
) -> int:
    """Profundidad Toffoli ASAP de la suma exacta sobre secp256k1."""
    return point_addition_complete_depth(
        _SECP_FIELD, _SECP_A, _affine(point), division=division, inverse=inverse
    )
