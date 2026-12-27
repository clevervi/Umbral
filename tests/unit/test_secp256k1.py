"""Constantes públicas de secp256k1 y ley de grupo clásica (#228).

Los múltiplos públicos 2G y 3G son anclas externas conocidas; no se usa ninguna clave privada,
wallet, dirección ni fondo real. La primalidad de p y n es fuerte probable con 25 bases, no
una demostración determinista; así se documenta.
"""

from __future__ import annotations

import pytest

from umbral.research.secp256k1 import (
    COFACTOR,
    GX,
    GY,
    A,
    B,
    G,
    N,
    P,
    add,
    curve_rhs,
    double,
    hasse_interval,
    is_on_curve,
    is_probable_prime,
    multiply,
    negate,
    validate_point,
)

KNOWN_2G = (
    0xC6047F9441ED7D6D3045406E95C07CD85C778E4B8CEF3CA7ABAC09B95C709EE5,
    0x1AE168FEA63DC339A3C58419466CEAEEF7F632653266D0E1236431A950CFE52A,
)
KNOWN_3G = (
    0xF9308A019258C31049344F85F89D5229B531C845836F99B08601F113BCE036F9,
    0x388F7B0F632DE8140FE337E62A37F3566500A99934C2231B6CB9FD7584B8E672,
)


def test_official_constants() -> None:
    assert P == (1 << 256) - (1 << 32) - 977
    assert A == 0
    assert B == 7
    assert COFACTOR == 1
    assert G == (GX, GY)
    assert GX == 0x79BE667EF9DCBBAC55A06295CE870B07029BFCDB2DCE28D959F2815B16F81798
    assert GY == 0x483ADA7726A3C4655DA4FBFC0E1108A8FD17B448A68554199C47D08FFB10D4B8
    assert N == 0xFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFEBAAEDCE6AF48A03BBFD25E8CD0364141
    assert GX < P
    assert GY < P
    assert N < P
    assert is_probable_prime(P)
    assert is_probable_prime(N)
    assert not is_probable_prime(P * 3)
    assert not is_probable_prime(N * 3)
    assert not is_probable_prime(561)
    assert not is_probable_prime(1)
    with pytest.raises(TypeError):
        is_probable_prime(True)


def test_generator_hasse_and_order() -> None:
    assert is_on_curve(G)
    low, high = hasse_interval()
    assert low <= N <= high
    assert multiply(N, G) is None
    assert multiply(N - 1, G) == negate(G)
    assert multiply(N + 1, G) == G
    assert multiply(0, G) is None
    assert multiply(1, G) == G
    assert multiply(-1, G) == negate(G)


def test_known_public_multiples() -> None:
    assert double(G) == KNOWN_2G
    assert multiply(2, G) == KNOWN_2G
    assert multiply(3, G) == KNOWN_3G
    assert add(double(G), G) == KNOWN_3G
    assert is_on_curve(KNOWN_2G)
    assert is_on_curve(KNOWN_3G)


def test_point_validation() -> None:
    assert is_on_curve(None)
    assert validate_point(None) is None
    assert not is_on_curve((0, 0))
    assert not is_on_curve((GX, (GY + 1) % P))
    assert not is_on_curve((P, GY))
    assert not is_on_curve((-1, GY))
    assert not is_on_curve((1, 2, 3))
    assert not is_on_curve((True, GY))
    with pytest.raises(ValueError, match="fuera de"):
        validate_point((P, GY))
    with pytest.raises(ValueError, match="no pertenece"):
        validate_point((GX, (GY + 1) % P))
    with pytest.raises(TypeError, match="punto afín"):
        validate_point((GX,))
    with pytest.raises(TypeError):
        validate_point((GX, True))
    assert curve_rhs(GX) == GY * GY % P


def test_group_law_properties() -> None:
    points = [G, KNOWN_2G, KNOWN_3G, negate(KNOWN_2G)]
    for first in points:
        assert add(first, None) == first
        assert add(None, first) == first
        assert add(first, negate(first)) is None
        assert double(first) == add(first, first)
        for second in points:
            assert add(first, second) == add(second, first)
            assert add(add(first, second), negate(second)) == first
    for a in (1, 2, 7, 12345):
        for b in (3, 11, 97):
            left = multiply(a + b, G)
            right = add(multiply(a, G), multiply(b, G))
            assert left == right
            assert multiply(a, multiply(b, G)) == multiply(a * b, G)
    with pytest.raises(ValueError, match="no pertenece"):
        add((0, 0), G)
    with pytest.raises(ValueError, match="no pertenece"):
        multiply(2, (0, 0))
    with pytest.raises(TypeError):
        multiply(True, G)
