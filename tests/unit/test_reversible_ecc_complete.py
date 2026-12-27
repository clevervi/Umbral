"""Suma de puntos reversible exacta (#223).

Comprueba que ``point_add_complete`` implementa la ley de grupo en todos los puntos válidos,
incluidos el infinito, R = P, R = -P y R = -2P, con c = 0 y c = 1, ancillas limpias y sin
depender de los casos excepcionales. La validación es exhaustiva en todas las curvas no
singulares sobre F_5 y F_7 y en curvas sintéticas de 7 a 17 bits con todos sus puntos; usa
aritmética clásica independiente (``EllipticCurve``) como oráculo.
"""

from __future__ import annotations

import itertools
import random

import pytest

from umbral.research.ecdlp_toy import EllipticCurve, synthetic_curve
from umbral.research.reversible_arithmetic import GateCounter, Machine, QubitPool
from umbral.research.reversible_ecc import (
    DivisionMethod,
    build_point_addition_complete,
    count_point_addition,
    count_point_addition_complete,
    evaluate_point_addition_complete,
    evaluate_point_addition_complete_batch,
    point_add_complete,
    point_addition_complete_depth,
)


def _states(curve: EllipticCurve) -> list[tuple[int, int, int]]:
    return [
        (1, 0, 0) if point is None else (0, point[0], point[1])
        for point in curve.points()
    ]


def _check_curve(
    curve: EllipticCurve, *, divisions: tuple[DivisionMethod, ...] = ("fused",)
) -> None:
    states = _states(curve)
    for added in curve.points():
        if added is None:
            continue
        inputs: list[tuple[int, int, int, int]] = []
        expected: list[tuple[int, int, int, int]] = []
        for control in (0, 1):
            for inf, x, y in states:
                point = None if inf else (x, y)
                result = point if control == 0 else curve.add(point, added)
                inputs.append((control, inf, x, y))
                expected.append(
                    (control, 1, 0, 0)
                    if result is None
                    else (control, 0, result[0], result[1])
                )
        for division in divisions:
            got = evaluate_point_addition_complete_batch(
                curve.prime, curve.a, added, inputs, division=division
            )
            for index, (result, want) in enumerate(zip(got, expected, strict=True)):
                assert result[4], (curve, added, inputs[index], result)
                assert result[:4] == want, (curve, added, inputs[index], result, want)


def test_exhaustive_all_nonsingular_curves_over_f5_and_f7() -> None:
    for prime in (5, 7):
        for a, b in itertools.product(range(prime), repeat=2):
            if (4 * a**3 + 27 * b**2) % prime == 0:
                continue
            _check_curve(EllipticCurve(prime, a, b))


@pytest.mark.parametrize("prime", [7, 11, 13])
def test_exhaustive_synthetic_curves_both_divisions(prime: int) -> None:
    curve, _ = synthetic_curve(prime, 0)
    _check_curve(curve, divisions=("bennett", "fused"))
    other, _ = synthetic_curve(prime, 1)
    _check_curve(other, divisions=("fused",))


@pytest.mark.parametrize("prime", [11, 13])
def test_inverse_restores_every_valid_state(prime: int) -> None:
    curve, _ = synthetic_curve(prime, 0)
    states = _states(curve)
    for added in curve.points():
        if added is None:
            continue
        inputs = [(control, inf, x, y) for control in (0, 1) for inf, x, y in states]
        forward = evaluate_point_addition_complete_batch(
            prime, curve.a, added, inputs, division="fused"
        )
        after = [(c, inf, x, y) for c, inf, x, y, clean in forward if clean]
        assert len(after) == len(inputs)
        back = evaluate_point_addition_complete_batch(
            prime, curve.a, added, after, division="fused", inverse=True
        )
        for result, original in zip(back, inputs, strict=True):
            assert result[4]
            assert result[:4] == original


def test_explicit_exceptional_cases_and_identity() -> None:
    prime = 13
    curve, generator = synthetic_curve(prime, 0)
    double = curve.add(generator, generator)
    negative = curve.negate(generator)
    negative_double = curve.negate(double)
    assert double is not None
    assert negative is not None
    assert negative_double is not None
    cases = [
        (1, 1, 0, 0, (0, generator[0], generator[1])),  # O + P = P
        (
            1,
            0,
            generator[0],
            generator[1],
            (0, double[0], double[1]),
        ),  # P + P = 2P
        (1, 0, negative[0], negative[1], (1, 0, 0)),  # -P + P = O
        (
            1,
            0,
            negative_double[0],
            negative_double[1],
            (0, negative[0], negative[1]),
        ),  # -2P + P = -P
    ]
    for control, inf, x, y, want in cases:
        got = evaluate_point_addition_complete(
            prime, curve.a, generator, control, inf, (x, y), division="fused"
        )
        assert got == want
    # c = 0 es la identidad también en los casos especiales y en el infinito.
    for inf, x, y in _states(curve):
        got = evaluate_point_addition_complete(
            prime, curve.a, generator, 0, inf, (x, y), division="fused"
        )
        assert got == (inf, x, y)


def test_sampled_prime_and_circuit_match_counter() -> None:
    prime = 251
    curve, _ = synthetic_curve(prime, 141)
    rng = random.Random(223)  # noqa: S311 - casos de prueba
    points = [point for point in curve.points() if point is not None]
    for _ in range(4):
        added = rng.choice(points)
        start = rng.choice(points)
        for control in (0, 1):
            expected = start if control == 0 else curve.add(start, added)
            got = evaluate_point_addition_complete(
                prime,
                curve.a,
                added,
                control,
                0,
                start,
                division="fused",
            )
            assert expected is not None
            assert got == (0, expected[0], expected[1])
        # Los tres casos especiales y el infinito siguen siendo exactos a 8 bits.
        double = curve.add(added, added)
        assert double is not None
        negative = curve.negate(added)
        negative_double = curve.negate(double)
        assert negative is not None
        assert negative_double is not None
        assert evaluate_point_addition_complete(
            prime, curve.a, added, 1, 1, (0, 0), division="fused"
        ) == (0, added[0], added[1])
        assert evaluate_point_addition_complete(
            prime, curve.a, added, 1, 0, added, division="fused"
        ) == (0, double[0], double[1])
        assert evaluate_point_addition_complete(
            prime, curve.a, added, 1, 0, negative, division="fused"
        ) == (1, 0, 0)
        assert evaluate_point_addition_complete(
            prime, curve.a, added, 1, 0, negative_double, division="fused"
        ) == (0, negative[0], negative[1])


@pytest.mark.parametrize("division", ["bennett", "fused"])
def test_circuit_counter_layout_and_depth(division: DivisionMethod) -> None:
    for prime in (5, 13, 31):
        curve, generator = synthetic_curve(prime, 0)
        base = count_point_addition(prime, generator, division=division)
        complete = count_point_addition_complete(
            prime, curve.a, generator, division=division
        )
        n = prime.bit_length()
        flags = complete.qubits - base.qubits - 1
        assert 1 <= flags <= 4
        assert complete.toffoli == base.toffoli + flags * (8 * n + 4)
        circuit = build_point_addition_complete(
            prime, curve.a, generator, division=division
        )
        ops = circuit.count_ops()
        assert set(ops) <= {"x", "cx", "ccx"}
        assert (ops.get("ccx", 0), ops.get("cx", 0), ops.get("x", 0)) == (
            complete.toffoli,
            complete.cx,
            complete.x,
        )
        assert circuit.num_qubits == complete.qubits
        depth = point_addition_complete_depth(
            prime, curve.a, generator, division=division
        )
        assert 0 < depth <= complete.toffoli


def test_invalid_registers_and_unknown_division() -> None:
    p = 5
    n = p.bit_length()
    m = Machine(GateCounter(), QubitPool())
    x = list(range(2, n + 3))
    y = list(range(n + 3, 2 * n + 4))
    with pytest.raises(ValueError, match="comparten qubits"):
        point_add_complete(m, 0, 1, [1, 2, 3, 4], y, (2, 2), p, 4, division="fused")
    with pytest.raises(ValueError, match="división desconocida"):
        point_add_complete(m, 0, 1, x, y, (2, 2), p, 4, division="magic")  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="n \\+ 1"):
        point_add_complete(m, 0, 1, x[:-1], y, (2, 2), p, 4, division="fused")
