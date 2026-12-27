"""Suma de puntos controlada con aritmética reversible (#134): frente a la ley de grupo clásica
en curvas sintéticas de 3 a 8 bits y de 256 bits, identidad con el control a 0, casos
excepcionales, recuento frente al circuito y forma cerrada, y tablas publicadas en
docs/research/reversible-arithmetic.md."""

from __future__ import annotations

import random
from pathlib import Path

import pytest

from umbral.research.ecdlp_toy import synthetic_curve
from umbral.research.reversible_arithmetic import (
    GateCounter,
    Machine,
    QubitPool,
    largest_prime_below,
)
from umbral.research.reversible_ecc import (
    build_point_addition,
    count_point_addition,
    evaluate_point_addition,
    exceptional_markdown,
    exceptional_paths,
    exceptional_rows,
    is_exceptional,
    point_add_constant,
    point_addition_markdown,
    point_addition_rows,
    toffoli_point_addition,
)

ROOT = Path(__file__).resolve().parents[2]
DOC = ROOT / "docs" / "research" / "reversible-arithmetic.md"
SEED = 134


def _affine_add(p: int, first: tuple[int, int], second: tuple[int, int]) -> tuple[int, int]:
    """Regla de la cuerda, independiente del módulo bajo prueba (sin casos excepcionales)."""
    (x1, y1), (x2, y2) = first, second
    lam = (y2 - y1) * pow(x2 - x1, -1, p) % p
    x3 = (lam * lam - x1 - x2) % p
    return x3, (lam * (x1 - x3) - y1) % p


@pytest.mark.parametrize("p", [5, 11, 13, 17])
def test_exhaustive_on_synthetic_curves(p: int) -> None:
    curve, _ = synthetic_curve(p, SEED)
    points = [q for q in curve.points() if q is not None]
    checked = 0
    for added in points:
        for start in points:
            assert evaluate_point_addition(p, added, 0, start) == start
            if is_exceptional(p, start, added):
                continue
            expected = curve.add(start, added)
            assert expected is not None
            assert evaluate_point_addition(p, added, 1, start) == expected
            checked += 1
    assert checked > 0


@pytest.mark.parametrize("p", [17, 31, 61, 127, 251])
def test_sampled_on_synthetic_curves(p: int) -> None:
    curve, generator = synthetic_curve(p, SEED)
    rng = random.Random(f"{SEED}-{p}")  # noqa: S311 - casos de prueba
    order = curve.cardinality()
    checked = 0
    while checked < 12:
        start = curve.multiply(1 + rng.randrange(order - 1), generator)
        added = curve.multiply(1 + rng.randrange(order - 1), generator)
        assert start is not None
        assert added is not None
        assert evaluate_point_addition(p, added, 0, start) == start
        if is_exceptional(p, start, added):
            continue
        assert evaluate_point_addition(p, added, 1, start) == curve.add(start, added)
        checked += 1


@pytest.mark.parametrize("p", [2**256 - 189])
def test_large_synthetic_curve(p: int) -> None:
    """Curva sintética que pasa por dos puntos al azar: a y b se despejan de ellos. No es
    secp256k1 ni ninguna curva real."""
    rng = random.Random(f"{SEED}-large-{p}")  # noqa: S311 - casos de prueba
    start = (rng.randrange(p), rng.randrange(p))
    added = (rng.randrange(p), rng.randrange(p))
    (x1, y1), (x2, y2) = start, added
    a = (y1 * y1 - y2 * y2 - (x1**3 - x2**3)) * pow(x1 - x2, -1, p) % p
    b = (y1 * y1 - x1**3 - a * x1) % p
    for x, y in (start, added):
        assert (y * y - x**3 - a * x - b) % p == 0
    assert not is_exceptional(p, start, added)
    result = evaluate_point_addition(p, added, 1, start)
    assert result == _affine_add(p, start, added)
    x3, y3 = result
    assert (y3 * y3 - x3**3 - a * x3 - b) % p == 0


def test_exceptional_cases_are_detected() -> None:
    p = 13
    curve, generator = synthetic_curve(p, SEED)
    double = curve.add(generator, generator)
    minus_double = curve.negate(double)
    minus = curve.negate(generator)
    assert double is not None
    assert minus_double is not None
    assert minus is not None
    assert is_exceptional(p, generator, generator)
    assert is_exceptional(p, minus, generator)
    assert is_exceptional(p, minus_double, generator)
    # R = P: la fórmula da un punto equivocado (aquí sin dejar λ sucio, porque x = y = 0).
    assert evaluate_point_addition(p, generator, 1, generator) != double


def test_exceptional_paths_exhaustive_count() -> None:
    p = 13
    curve, generator = synthetic_curve(p, SEED)
    target = curve.multiply(5, generator)
    start = curve.multiply(3, generator)
    assert target is not None
    assert start is not None
    paths, bad = exceptional_paths(curve, generator, target, 2, start)
    assert paths == 16
    assert 0 <= bad <= paths
    sampled, _ = exceptional_paths(curve, generator, target, 4, start, samples=10, seed=1)
    assert sampled == 10


@pytest.mark.parametrize("p", [5, 13, 31])
def test_counter_matches_built_circuit(p: int) -> None:
    circuit = build_point_addition(p, (1, 2))
    counts = count_point_addition(p, (1, 2))
    ops = circuit.count_ops()
    assert set(ops) <= {"x", "cx", "ccx"}
    assert (ops["ccx"], ops["cx"], ops["x"]) == (counts.toffoli, counts.cx, counts.x)
    assert circuit.num_qubits == counts.qubits


@pytest.mark.parametrize("bits", [3, 4, 5, 6, 8, 10, 16, 32, 64])
def test_closed_forms(bits: int) -> None:
    counts = count_point_addition(largest_prime_below(bits), (3, 5))
    assert counts.toffoli == toffoli_point_addition(bits)
    assert counts.qubits == 14 * bits + 10


def test_published_tables_are_current() -> None:
    text = DOC.read_text(encoding="utf-8")
    assert point_addition_markdown(point_addition_rows()) in text
    assert exceptional_markdown(exceptional_rows(range(4, 17))) in text


def test_invalid_registers() -> None:
    with pytest.raises(ValueError, match="n \\+ 1"):
        point_add_constant(Machine(GateCounter(), QubitPool()), 0, [1, 2, 3], [4, 5], (1, 1), 3)


@pytest.mark.parametrize("p", [9, 15, 21])
def test_composite_modulus_is_rejected(p: int) -> None:
    with pytest.raises(ValueError, match="primo impar"):
        count_point_addition(p, (1, 1))
    with pytest.raises(ValueError, match="primo impar"):
        build_point_addition(p, (1, 1), division="fused")
