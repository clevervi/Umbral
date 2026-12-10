"""Propiedades de la aritmética de verificación (#38), contrastadas con la stdlib y con
definiciones por fuerza bruta."""

from __future__ import annotations

import math
from fractions import Fraction

from hypothesis import assume, given
from hypothesis import strategies as st

from umbral.research.arithmetic import (
    PrimeField,
    continued_fraction,
    convergent_denominators,
    convergents,
    egcd,
    euler_phi,
    factorize,
    is_prime,
    mod_inverse,
    mod_pow,
    multiplicative_order,
    primitive_root,
    sqrt_mod,
)

SMALL_PRIMES = [p for p in range(2, 400) if all(p % d for d in range(2, math.isqrt(p) + 1))]
_ints = st.integers(min_value=-(10**30), max_value=10**30)
_moduli = st.integers(min_value=1, max_value=10**30)
_small_moduli = st.integers(min_value=1, max_value=3_000)
_primes = st.sampled_from(SMALL_PRIMES)


@given(_ints, _ints)
def test_egcd_bezout(a: int, b: int) -> None:
    g, x, y = egcd(a, b)
    assert g == math.gcd(a, b)
    assert a * x + b * y == g


@given(_ints, _moduli)
def test_mod_inverse_matches_pow(a: int, m: int) -> None:
    assume(math.gcd(a, m) == 1)
    inverse = mod_inverse(a, m)
    assert inverse == pow(a, -1, m)
    assert a * inverse % m == 1 % m


@given(_ints, st.integers(min_value=0, max_value=10**6), _moduli)
def test_mod_pow_matches_builtin_pow(base: int, exponent: int, m: int) -> None:
    assert mod_pow(base, exponent, m) == pow(base, exponent, m)


@given(st.integers(min_value=1, max_value=10**9))
def test_factorize_reconstructs_n_with_primes(n: int) -> None:
    factors = factorize(n)
    assert math.prod(p**e for p, e in factors.items()) == n
    assert all(is_prime(p) and e >= 1 for p, e in factors.items())
    assert list(factors) == sorted(factors)


@given(_small_moduli, st.data())
def test_multiplicative_order_is_minimal_and_divides_phi(n: int, data: st.DataObject) -> None:
    a = data.draw(st.integers(min_value=0, max_value=n))
    assume(math.gcd(a, n) == 1)
    order = multiplicative_order(a, n)
    assert euler_phi(n) % order == 0
    assert pow(a, order, n) == 1 % n
    assert all(pow(a, r, n) != 1 % n for r in range(1, order))


@given(st.integers(min_value=1, max_value=3_000))
def test_euler_phi_counts_coprimes(n: int) -> None:
    assert euler_phi(n) == sum(1 for k in range(1, n + 1) if math.gcd(k, n) == 1)


@given(_primes, _primes)
def test_products_of_primes_are_composite(p: int, q: int) -> None:
    assert is_prime(p)
    assert not is_prime(p * q)


@given(_primes)
def test_primitive_root_generates_the_group(p: int) -> None:
    g = primitive_root(p)
    assert len({pow(g, k, p) for k in range(p - 1)}) == p - 1
    assert all(multiplicative_order(c, p) < p - 1 for c in range(2, g))


_nonzero = st.integers(min_value=-(10**30), max_value=10**30).filter(bool)


@given(_ints, _nonzero)
def test_last_convergent_is_the_fraction(numerator: int, denominator: int) -> None:
    terms = continued_fraction(numerator, denominator)
    assert all(t >= 1 for t in terms[1:])
    assert convergents(terms)[-1] == Fraction(numerator, denominator)


@given(st.integers(min_value=2, max_value=200), st.integers(min_value=1, max_value=12), st.data())
def test_shor_post_processing_finds_the_period_denominator(
    r: int, extra_bits: int, data: st.DataObject
) -> None:
    # Medida ideal y = s · 2^t / r con s coprimo con r: el período aparece entre los candidatos.
    t = r.bit_length() * 2 + extra_bits
    s = data.draw(st.integers(min_value=1, max_value=r - 1).filter(lambda v: math.gcd(v, r) == 1))
    y = round(s * 2**t / r)
    assert r in convergent_denominators(y, 2**t, r)


@given(_primes, st.integers(min_value=0, max_value=10**6))
def test_sqrt_mod_of_a_square(p: int, x: int) -> None:
    a = x * x % p
    root = sqrt_mod(a, p)
    assert root * root % p == a
    assert root in {x % p, (-x) % p}


@given(_primes, st.data())
def test_prime_field_axioms(p: int, data: st.DataObject) -> None:
    f = PrimeField(p)
    a, b, c = (f(data.draw(st.integers(min_value=0, max_value=p - 1))) for _ in range(3))
    assert (a + b) + c == a + (b + c)
    assert (a * b) * c == a * (b * c)
    assert a * (b + c) == a * b + a * c
    assert a + (-a) == f(0)
    assert a - b == a + (-b)
    if a != f(0):
        assert a * a.inverse() == f(1)
        assert (b / a) * a == b
        assert a ** (p - 1) == f(1)
