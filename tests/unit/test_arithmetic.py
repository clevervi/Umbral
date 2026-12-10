"""Aritmética modular y cuerpos primos de verificación (#38): casos conocidos y errores."""

from __future__ import annotations

from fractions import Fraction

import pytest

from umbral.research.arithmetic import (
    MILLER_RABIN_BASES,
    MILLER_RABIN_LIMIT,
    FieldElement,
    PrimeField,
    continued_fraction,
    convergent_denominators,
    convergents,
    egcd,
    euler_phi,
    factorize,
    is_prime,
    legendre_symbol,
    mod_inverse,
    mod_pow,
    multiplicative_order,
    primitive_root,
    sqrt_mod,
)

PSI_12 = 318_665_857_834_031_151_167_461
"""Pseudoprimo fuerte para las 12 primeras bases primas (Sorenson y Webster, 2017): solo la
base 41 lo delata."""


def _sieve(limit: int) -> list[bool]:
    flags = [True] * limit
    flags[0:2] = [False, False]
    for i in range(2, int(limit**0.5) + 1):
        if flags[i]:
            flags[i * i :: i] = [False] * len(flags[i * i :: i])
    return flags


# --- egcd, inverso y potencia ---------------------------------------------------------------


@pytest.mark.parametrize(
    ("a", "b", "g"),
    [(240, 46, 2), (46, 240, 2), (-240, 46, 2), (240, -46, 2), (0, 5, 5), (5, 0, 5), (0, 0, 0)],
)
def test_egcd(a: int, b: int, g: int) -> None:
    gcd, x, y = egcd(a, b)
    assert gcd == g
    assert a * x + b * y == g


def test_mod_inverse_examples() -> None:
    assert mod_inverse(3, 11) == 4
    assert mod_inverse(-3, 11) == 7
    assert mod_inverse(7, 1) == 0
    assert mod_inverse(10, 17) * 10 % 17 == 1


def test_mod_inverse_rejects_non_invertible_and_bad_modulus() -> None:
    with pytest.raises(ValueError, match="no es invertible"):
        mod_inverse(6, 9)
    with pytest.raises(ValueError, match="módulo debe ser ≥ 1"):
        mod_inverse(3, 0)


def test_mod_pow_examples() -> None:
    assert mod_pow(7, 4, 15) == 1
    assert mod_pow(2, 10, 1000) == 24
    assert mod_pow(-2, 3, 7) == 6
    assert mod_pow(5, 0, 1) == 0
    assert mod_pow(5, 0, 7) == 1


def test_mod_pow_rejects_negative_exponent() -> None:
    with pytest.raises(ValueError, match="mod_inverse"):
        mod_pow(3, -1, 7)


@pytest.mark.parametrize("bad", [True, 1.0, "3", None])
def test_inputs_must_be_int(bad: object) -> None:
    with pytest.raises(TypeError, match="debe ser int"):
        mod_pow(bad, 2, 7)  # type: ignore[arg-type]
    with pytest.raises(TypeError, match="debe ser int"):
        egcd(3, bad)  # type: ignore[arg-type]


# --- factorización, φ y orden ---------------------------------------------------------------


def test_factorize() -> None:
    assert factorize(1) == {}
    assert factorize(2) == {2: 1}
    assert factorize(360) == {2: 3, 3: 2, 5: 1}
    assert factorize(97) == {97: 1}
    assert factorize(3 * 3 * 1_000_003) == {3: 2, 1_000_003: 1}
    with pytest.raises(ValueError, match="n ≥ 1"):
        factorize(0)


def test_euler_phi_first_values() -> None:
    # OEIS A000010
    expected = [1, 1, 2, 2, 4, 2, 6, 4, 6, 4, 10, 4, 12, 6, 8, 8, 16, 6, 18, 8]
    assert [euler_phi(n) for n in range(1, 21)] == expected


@pytest.mark.parametrize(
    ("a", "n", "order"),
    [(7, 15, 4), (2, 15, 4), (2, 21, 6), (2, 35, 12), (4, 15, 2), (1, 15, 1), (3, 7, 6), (5, 1, 1)],
)
def test_multiplicative_order_of_shor_cases(a: int, n: int, order: int) -> None:
    assert multiplicative_order(a, n) == order


def test_multiplicative_order_requires_coprime() -> None:
    with pytest.raises(ValueError, match="no tiene orden"):
        multiplicative_order(6, 15)


# --- primalidad y raíces primitivas ---------------------------------------------------------


def test_is_prime_matches_sieve_below_20000() -> None:
    flags = _sieve(20_000)
    assert [is_prime(n) for n in range(20_000)] == flags


@pytest.mark.parametrize(
    "n",
    [561, 1105, 1729, 2047, 3_215_031_751, 2_152_302_898_747, PSI_12],
)
def test_is_prime_rejects_pseudoprimes(n: int) -> None:
    # Carmichael, ψ1, ψ4 y ψ5 (pseudoprimos fuertes para las 1, 4 y 5 primeras bases) y ψ12.
    assert not is_prime(n)


@pytest.mark.parametrize("n", [2**31 - 1, 2**61 - 1, 1_000_000_007, 2**64 - 59])
def test_is_prime_accepts_large_primes(n: int) -> None:
    assert is_prime(n)


def test_is_prime_negative_and_limit() -> None:
    assert not is_prime(-7)
    assert not is_prime(1)
    with pytest.raises(ValueError, match="MILLER_RABIN_LIMIT"):
        is_prime(MILLER_RABIN_LIMIT)
    assert MILLER_RABIN_BASES[-1] == 41


@pytest.mark.parametrize(
    ("p", "g"),
    # OEIS A001918
    [(2, 1), (3, 2), (5, 2), (7, 3), (11, 2), (13, 2), (17, 3), (23, 5), (41, 6), (47, 5)],
)
def test_primitive_root(p: int, g: int) -> None:
    assert primitive_root(p) == g
    assert multiplicative_order(g, p) == p - 1


def test_primitive_root_requires_prime() -> None:
    with pytest.raises(ValueError, match="primo"):
        primitive_root(15)


# --- fracciones continuas -------------------------------------------------------------------


def test_continued_fraction_and_convergents() -> None:
    terms = continued_fraction(415, 93)
    assert terms == [4, 2, 6, 7]
    assert convergents(terms) == [Fraction(4), Fraction(9, 2), Fraction(58, 13), Fraction(415, 93)]


def test_continued_fraction_signs_and_integers() -> None:
    assert continued_fraction(-7, 3) == [-3, 1, 2]
    assert continued_fraction(7, -3) == [-3, 1, 2]
    assert continued_fraction(6, 3) == [2]
    assert continued_fraction(0, 5) == [0]
    assert convergents([]) == []
    with pytest.raises(ZeroDivisionError):
        continued_fraction(1, 0)


def test_convergents_reject_non_positive_terms() -> None:
    with pytest.raises(ValueError, match="≥ 1"):
        convergents([1, 0, 2])


def test_convergent_denominators_recover_shor_period() -> None:
    # N = 15, a = 7, r = 4, registro de 8 qubits: las medidas útiles son múltiplos de 256/4.
    assert convergent_denominators(192, 256, 14) == (1, 4)
    assert convergent_denominators(64, 256, 14) == (1, 4)
    assert convergent_denominators(128, 256, 14) == (1, 2)  # s = 2 y r = 4 comparten factor
    assert convergent_denominators(0, 256, 14) == (1,)
    assert convergent_denominators(415, 93, 10) == (1, 2)


# --- Legendre y raíces cuadradas ------------------------------------------------------------


def test_legendre_symbol() -> None:
    assert legendre_symbol(2, 7) == 1
    assert legendre_symbol(3, 7) == -1
    assert legendre_symbol(14, 7) == 0
    with pytest.raises(ValueError, match="primo impar"):
        legendre_symbol(1, 2)
    with pytest.raises(ValueError, match="primo impar"):
        legendre_symbol(1, 9)


@pytest.mark.parametrize("p", [2, 3, 7, 13, 17, 41, 97, 193, 257])
def test_sqrt_mod_all_squares(p: int) -> None:
    # 13 ≡ 5 (mod 8), y 17, 41, 97, 193 y 257 ≡ 1 (mod 8): ejercitan Tonelli-Shanks completo.
    squares = {x * x % p for x in range(p)}
    for a in squares:
        root = sqrt_mod(a, p)
        assert root * root % p == a
        assert root <= p - root or root == 0
    for a in set(range(p)) - squares:
        with pytest.raises(ValueError, match="no es un cuadrado"):
            sqrt_mod(a, p)


def test_sqrt_mod_requires_prime() -> None:
    with pytest.raises(ValueError, match="primo"):
        sqrt_mod(4, 15)


# --- F_p -------------------------------------------------------------------------------------


def test_prime_field_arithmetic() -> None:
    f = PrimeField(7)
    a, b = f(3), f(10)
    assert b == f(3)
    assert int(a + b) == 6
    assert a - f(5) == f(5)
    assert a * b == f(2)
    assert a / f(5) == a * f(5).inverse()
    assert -a == f(4)
    assert a**6 == f(1)
    assert a**-1 == f(5)
    assert a**0 == f(1)
    assert repr(a) == "FieldElement(3 mod 7)"
    assert f.order == 7
    assert [int(x) for x in f.elements()] == list(range(7))


def test_prime_field_mixes_with_int_on_both_sides() -> None:
    f = PrimeField(11)
    a = f(4)
    assert a + 9 == 9 + a == f(2)
    assert a - 5 == f(10)
    assert 5 - a == f(1)
    assert a * 3 == 3 * a == f(1)
    assert a / 2 == f(2)
    assert 1 / a == f(3)
    assert a != 4


def test_prime_field_errors() -> None:
    f, g = PrimeField(7), PrimeField(11)
    with pytest.raises(ValueError, match="mezclar"):
        _ = f(1) + g(1)
    with pytest.raises(ZeroDivisionError):
        _ = f(1) / f(0)
    with pytest.raises(ZeroDivisionError):
        _ = f(0) ** -1
    with pytest.raises(TypeError):
        _ = f(1) + 1.5  # type: ignore[operator]
    with pytest.raises(TypeError):
        _ = f(1) * True  # type: ignore[operator]
    with pytest.raises(ValueError, match="primo"):
        PrimeField(12)
    with pytest.raises(ValueError, match=r"\[0, 7\)"):
        FieldElement(7, f)
    with pytest.raises(TypeError, match="debe ser int"):
        f(2.0)  # type: ignore[arg-type]


def test_prime_field_unsupported_operands_return_not_implemented() -> None:
    a = PrimeField(5)(2)
    for op in ("__add__", "__sub__", "__rsub__", "__mul__", "__truediv__", "__rtruediv__"):
        assert getattr(a, op)("x") is NotImplemented


def test_prime_field_squares_and_generator() -> None:
    f = PrimeField(13)
    assert f.is_square(f(10))
    assert not f.is_square(5)
    assert f.is_square(0)
    root = f.sqrt(10)
    assert root * root == f(10)
    assert f.primitive_root() == f(2)
    assert PrimeField(2).is_square(1)
    with pytest.raises(ValueError, match="F_7, no de F_13"):
        f.sqrt(PrimeField(7)(2))
