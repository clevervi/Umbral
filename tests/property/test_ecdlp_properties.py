"""Propiedades del ECDLP de juguete (#41) con Hypothesis: la ley de grupo (cierre, identidad,
inverso, conmutatividad y asociatividad), el teorema de Lagrange y la cota de Hasse, los tres
algoritmos clásicos frente a la fuerza bruta, la suma de puntos reversible sobre todas las
codificaciones y un posprocesado que nunca acepta un k falso."""

from __future__ import annotations

import math

from hypothesis import assume, given, settings
from hypothesis import strategies as st

from umbral.research.ecdlp_toy import (
    MAX_CIRCUIT_PRIME,
    EllipticCurve,
    Point,
    ecdlp_brute_force,
    ecdlp_bsgs,
    ecdlp_pollard_rho,
    encode_point,
    ideal_distribution,
    label_qubits,
    point_addition_operations,
    recover_logarithm,
    simulate_reversible,
    synthetic_curve,
    synthetic_instance,
)

PRIMES = [p for p in range(5, 400) if all(p % d for d in range(2, math.isqrt(p) + 1))]
SMALL_PRIMES = [p for p in PRIMES if p <= 13]
CIRCUIT_PRIMES = [p for p in PRIMES if p <= MAX_CIRCUIT_PRIME]
_seeds = st.integers(min_value=0, max_value=2**64 - 1)


@st.composite
def _curves(draw: st.DrawFn, primes: list[int], *, nonzero_b: bool = False) -> EllipticCurve:
    p = draw(st.sampled_from(primes))
    a = draw(st.integers(min_value=0, max_value=p - 1))
    b = draw(st.integers(min_value=1 if nonzero_b else 0, max_value=p - 1))
    assume((4 * a**3 + 27 * b**2) % p != 0)
    return EllipticCurve(p, a, b)


def _point(data: st.DataObject, points: tuple[Point, ...]) -> Point:
    return points[data.draw(st.integers(min_value=0, max_value=len(points) - 1))]


@settings(deadline=None)
@given(_curves(PRIMES), st.data())
def test_group_law(curve: EllipticCurve, data: st.DataObject) -> None:
    points = curve.points()
    p, q, r = (_point(data, points) for _ in range(3))
    for point in (p, q, r, curve.add(p, q), curve.negate(p)):
        assert curve.contains(point)
    assert curve.add(p, None) == p
    assert curve.add(p, curve.negate(p)) is None
    assert curve.add(p, q) == curve.add(q, p)
    assert curve.add(curve.add(p, q), r) == curve.add(p, curve.add(q, r))


@settings(deadline=None)
@given(_curves(PRIMES), st.data(), st.integers(-50, 50), st.integers(-50, 50))
def test_scalar_multiplication_and_lagrange(
    curve: EllipticCurve, data: st.DataObject, j: int, k: int
) -> None:
    points = curve.points()
    order = curve.cardinality()
    assert order == len(points)
    assert abs(order - (curve.prime + 1)) <= 2 * math.sqrt(curve.prime)  # Hasse
    p = _point(data, points)
    assert curve.multiply(j + k, p) == curve.add(curve.multiply(j, p), curve.multiply(k, p))
    assert curve.multiply(j * k, p) == curve.multiply(j, curve.multiply(k, p))
    assert curve.multiply(order, p) is None
    r = curve.point_order(p, order)
    assert order % r == 0
    assert curve.multiply(r, p) is None
    assert all(curve.multiply(r // f, p) is not None for f in range(2, r + 1) if r % f == 0)


@settings(deadline=None)
@given(_curves([p for p in PRIMES if p <= 200]), st.data(), _seeds)
def test_classical_solvers_agree_with_brute_force(
    curve: EllipticCurve, data: st.DataObject, seed: int
) -> None:
    points = curve.points()
    generator = _point(data, points[1:])
    target = _point(data, points)
    brute = ecdlp_brute_force(curve, generator, target).logarithm
    assert ecdlp_bsgs(curve, generator, target).logarithm == brute
    assert ecdlp_pollard_rho(curve, generator, target, seed).logarithm == brute
    if brute is not None:
        assert curve.multiply(brute, generator) == target
        assert 0 <= brute < curve.point_order(generator)


@settings(max_examples=40, deadline=None)
@given(st.sampled_from([p for p in PRIMES if p <= 1000]), _seeds)
def test_synthetic_curves_have_prime_order(p: int, seed: int) -> None:
    curve, generator = synthetic_curve(p, seed)
    order = curve.cardinality()
    assert curve.b != 0
    assert all(order % d for d in range(2, math.isqrt(order) + 1))
    assert curve.point_order(generator, order) == order


@settings(max_examples=30, deadline=None)
@given(_curves(SMALL_PRIMES, nonzero_b=True), st.data())
def test_point_addition_is_a_generic_permutation(curve: EllipticCurve, data: st.DataObject) -> None:
    """Con control 1, R ↦ R + A para todo punto R y las demás codificaciones fijas; con
    control 0, la identidad."""
    points = curve.points()
    addend = _point(data, points)
    n = curve.field_bits
    ops = point_addition_operations(curve, addend, 0, tuple(range(1, 2 * n + 1)))
    valid = {encode_point(curve, point): point for point in points}
    for value in range(1 << 2 * n):
        assert simulate_reversible(ops, value << 1) == value << 1
        image = simulate_reversible(ops, 1 | value << 1) >> 1
        expected = encode_point(curve, curve.add(valid[value], addend)) if value in valid else value
        assert image == expected


@settings(max_examples=30, deadline=None)
@given(_curves(CIRCUIT_PRIMES), st.data())
def test_label_addition_is_a_generic_permutation(curve: EllipticCurve, data: st.DataObject) -> None:
    """Lo mismo con etiquetas compactas (#91), también con b = 0: la etiqueta i es el punto i de
    points() y las etiquetas ≥ #E quedan fijas."""
    points = curve.points()
    addend = _point(data, points)
    size = label_qubits(curve)
    assert 2 ** (size - 1) < len(points) <= 2**size
    ops = point_addition_operations(curve, addend, 0, tuple(range(1, size + 1)), encoding="labels")
    for value in range(1 << size):
        assert simulate_reversible(ops, value << 1) == value << 1
        image = simulate_reversible(ops, 1 | value << 1) >> 1
        if value < len(points):
            assert points[image] == curve.add(points[value], addend)
        else:
            assert image == value


@settings(max_examples=25, deadline=None)
@given(
    _curves(CIRCUIT_PRIMES, nonzero_b=True),
    st.data(),
    _seeds,
    st.integers(min_value=1, max_value=3),
)
def test_ideal_distribution_is_normalized_and_recovery_is_sound(
    curve: EllipticCurve, data: st.DataObject, seed: int, t: int
) -> None:
    generator = _point(data, curve.points()[1:])
    assert generator is not None
    order = curve.point_order(generator)
    assume(order > 1)
    inst = synthetic_instance(curve, generator, t, seed)
    k = inst.logarithm
    assert 1 <= k < order or order == 2
    ideal = ideal_distribution(inst)
    assert math.isclose(math.fsum(ideal.values()), 1.0, abs_tol=1e-12)
    for outcome in ideal:
        c, d = int(outcome[:t], 2), int(outcome[t:], 2)
        found = recover_logarithm(inst, c, d)
        assert found is None or found == k
