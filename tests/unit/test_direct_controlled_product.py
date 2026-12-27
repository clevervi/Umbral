"""Producto controlado directo en la suma reversible exacta (#233).

Valida que la variante ``multiplication="direct"`` coincide con la línea base ``"standard"``
(exhaustivo en curvas pequeñas, muestreado a 256 bits), con ancillas limpias, y que sus
recuentos y profundidad mejoran sin cambiar qubits.
"""

from __future__ import annotations

import itertools
import random

import pytest

from umbral.research.ecdlp_toy import EllipticCurve, synthetic_curve
from umbral.research.reversible_arithmetic import (
    GateCounter,
    Machine,
    QubitPool,
    largest_prime_below,
)
from umbral.research.reversible_ecc import (
    DivisionMethod,
    build_point_addition_complete,
    count_point_addition_complete,
    evaluate_point_addition_complete_batch,
    point_add_complete,
    point_addition_complete_depth,
    point_addition_qubits,
    toffoli_point_addition,
)


def _check_curve(curve: EllipticCurve, divisions: tuple[DivisionMethod, ...] = ("fused",)) -> None:
    states = [(1, 0, 0) if point is None else (0, point[0], point[1]) for point in curve.points()]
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
                    (control, 1, 0, 0) if result is None else (control, 0, result[0], result[1])
                )
        for division in divisions:
            got = evaluate_point_addition_complete_batch(
                curve.prime,
                curve.a,
                added,
                inputs,
                division=division,
                multiplication="direct",
            )
            for result, want in zip(got, expected, strict=True):
                assert result[4]
                assert result[:4] == want
            after = [(c, inf, x, y) for c, inf, x, y, clean in got if clean]
            back = evaluate_point_addition_complete_batch(
                curve.prime,
                curve.a,
                added,
                after,
                division=division,
                inverse=True,
                multiplication="direct",
            )
            for result, original in zip(back, inputs, strict=True):
                assert result[4]
                assert result[:4] == original


def test_exhaustive_all_curves_f5_and_f7_direct() -> None:
    for prime in (5, 7):
        for a, b in itertools.product(range(prime), repeat=2):
            if (4 * a**3 + 27 * b**2) % prime == 0:
                continue
            _check_curve(EllipticCurve(prime, a, b))


def test_exhaustive_synthetic_curves_direct_both_divisions() -> None:
    for prime in (7, 11, 13):
        curve, _ = synthetic_curve(prime, 0)
        _check_curve(curve, divisions=("bennett", "fused"))


def test_direct_counts_and_depth_match_formulas() -> None:
    for bits in (5, 8, 16, 32):
        p = largest_prime_below(bits)
        for division in ("bennett", "fused"):
            for multiplication in ("standard", "direct"):
                count = count_point_addition_complete(
                    p, 0, (3, 5), division=division, multiplication=multiplication
                )
                flags = count.qubits - point_addition_qubits(bits, division) - 1
                assert 1 <= flags <= 4
                assert count.toffoli == (
                    toffoli_point_addition(bits, division, multiplication) + flags * (8 * bits + 4)
                )
    curve, generator = synthetic_curve(13, 0)
    for division in ("bennett", "fused"):
        standard = count_point_addition_complete(
            13, curve.a, generator, division=division, multiplication="standard"
        )
        direct = count_point_addition_complete(
            13, curve.a, generator, division=division, multiplication="direct"
        )
        assert direct.qubits == standard.qubits
        assert direct.toffoli < standard.toffoli
        assert direct.cx < standard.cx
        assert direct.x < standard.x
        depth_standard = point_addition_complete_depth(
            13, curve.a, generator, division=division, multiplication="standard"
        )
        depth_direct = point_addition_complete_depth(
            13, curve.a, generator, division=division, multiplication="direct"
        )
        assert depth_direct < depth_standard
        circuit = build_point_addition_complete(
            13, curve.a, generator, division=division, multiplication="direct"
        )
        ops = circuit.count_ops()
        assert ops.get("ccx", 0) == direct.toffoli
        assert ops.get("cx", 0) == direct.cx
        assert ops.get("x", 0) == direct.x
        assert circuit.num_qubits == direct.qubits


def test_direct_256_sampled_and_counts() -> None:
    p = largest_prime_below(256)
    rng = random.Random(233)  # noqa: S311 - caso de prueba
    start = (rng.randrange(p), rng.randrange(p))
    added = (rng.randrange(p), rng.randrange(p))
    (x1, y1), (x2, y2) = start, added
    a = (y1 * y1 - y2 * y2 - (x1**3 - x2**3)) * pow(x1 - x2, -1, p) % p
    b = (y1 * y1 - x1**3 - a * x1) % p
    assert (y1 * y1 - (x1**3 + a * x1 + b)) % p == 0
    lam = (y2 - y1) * pow(x2 - x1, -1, p) % p
    x3 = (lam * lam - x1 - x2) % p
    y3 = (lam * (x1 - x3) - y1) % p
    got = evaluate_point_addition_complete_batch(
        p,
        a,
        added,
        [(1, 0, start[0], start[1])],
        division="fused",
        multiplication="direct",
    )
    assert got == [(1, 0, x3, y3, True)]
    resources = count_point_addition_complete(
        p, a, added, division="fused", multiplication="direct"
    )
    flags = resources.qubits - point_addition_qubits(256, "fused") - 1
    assert flags == 4
    assert resources.qubits == 3342
    assert resources.toffoli == 20_765_964
    assert resources.toffoli == (
        toffoli_point_addition(256, "fused", "direct") + flags * (8 * 256 + 4)
    )
    assert (
        toffoli_point_addition(256, "fused", "standard")
        - toffoli_point_addition(256, "fused", "direct")
        == 2_369_036
    )
    assert toffoli_point_addition(256, "bennett", "direct") + 8208 == 38_094_092


def test_invalid_multiplication() -> None:
    p = 5
    n = p.bit_length()
    m = Machine(GateCounter(), QubitPool())
    control = m.pool.register(1)[0]
    infinity = m.pool.register(1)[0]
    x = m.pool.register(n + 1)
    y = m.pool.register(n + 1)
    with pytest.raises(ValueError, match="multiplicación desconocida"):
        point_add_complete(
            m,
            control,
            infinity,
            x,
            y,
            (2, 2),
            p,
            4,
            multiplication="magic",  # type: ignore[arg-type]
        )
