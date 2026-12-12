"""Casos excepcionales de la suma de puntos controlada (#141).

Comprueba, con código independiente del que se prueba, lo que docs/research/reversible-arithmetic.md
demuestra: la salida y las ancillas exactas de cada caso excepcional, que la fracción exacta por
programación dinámica coincide con recorrer todos los caminos y que las cotas demostradas se
cumplen para todos los registros iniciales s en curvas sintéticas pequeñas. Nada usa curvas ni
claves reales (UMBRAL-0008).
"""

from __future__ import annotations

import math
import random
from collections.abc import Sequence
from fractions import Fraction
from pathlib import Path

import pytest

from umbral.research.ecdlp_toy import EllipticCurve, synthetic_curve
from umbral.research.reversible_arithmetic import (
    BitSimulator,
    Machine,
    QubitPool,
    largest_prime_below,
)
from umbral.research.reversible_ecc import (
    average_exceptional_bound,
    average_exceptional_bound_bits,
    exact_exceptional_markdown,
    exact_exceptional_rows,
    exceptional_bound,
    exceptional_fraction_exact,
    exceptional_paths,
    exceptional_rows,
    hasse_order_lower_bound,
    point_add_constant,
)

SMALL_PRIMES = (5, 7, 11, 13, 17, 19, 23, 29, 31)
CURVE_SEEDS = (0,)


class _RecordingSimulator(BitSimulator):
    """Simulador de bits que, en vez de fallar con ancillas sucias, guarda su valor y las
    limpia, para poder observar qué deja cada caso excepcional."""

    def __init__(self) -> None:
        super().__init__()
        self.dirty: list[int] = []

    def release(self, qubits: Sequence[int]) -> None:
        value = self.read(qubits)
        if value:
            self.dirty.append(value)
            for q in qubits:
                if (self.state >> q) & 1:
                    self.x(q)


def _run(p: int, point: tuple[int, int], start: tuple[int, int]) -> tuple[int, int, list[int]]:
    n = p.bit_length()
    sim = _RecordingSimulator()
    m = Machine(sim, QubitPool())
    control, x, y = m.pool.register(1), m.pool.register(n + 1), m.pool.register(n + 1)
    sim.write(control, 1)
    sim.write(x, start[0])
    sim.write(y, start[1])
    point_add_constant(m, control[0], x, y, point, p)
    assert sim.read(control) == 1
    return sim.read(x), sim.read(y), sim.dirty


def _inverse_or_zero(value: int, p: int) -> int:
    return pow(value, -1, p) if value % p else 0


@pytest.mark.parametrize("p", SMALL_PRIMES)
def test_exceptional_outcomes_match_derivation(p: int) -> None:
    """Tabla de la sección «Qué hace la suma en cada caso excepcional», en todos los puntos P
    de una curva sintética por primo."""
    for seed in CURVE_SEEDS:
        curve, generator = synthetic_curve(p, seed)
        order = curve.cardinality()
        for multiple in range(1, order):
            point = curve.multiply(multiple, generator)
            assert point is not None
            x2, y2 = point
            # R = P: (-2x₂, -y₂) y ancillas limpias.
            assert _run(p, point, point) == ((-2 * x2) % p, (-y2) % p, [])
            # R = -P: (-2x₂, -3y₂); λ queda sucio salvo x₂ = 0.
            x, y, dirty = _run(p, point, (x2, (-y2) % p))
            assert (x, y) == ((-2 * x2) % p, (-3 * y2) % p)
            assert len(dirty) == (1 if x2 else 0)
            # R = -2P: sale -P, el resultado correcto, pero λ queda sucio salvo λ = 0.
            start = curve.multiply(-2 % order, point)
            assert start is not None
            if start[0] == x2:  # orden 3: coincide con R = ±P
                continue
            lam = (start[1] - y2) * _inverse_or_zero(start[0] - x2, p) % p
            x, y, dirty = _run(p, point, start)
            assert (x, y) == (x2, (-y2) % p) == curve.negate(point)
            assert len(dirty) == (1 if lam else 0)


def _instance(n: int, seed: int = 41) -> tuple[EllipticCurve, tuple[int, int], int, int]:
    p = largest_prime_below(n)
    curve, generator = synthetic_curve(p, seed)
    order = curve.cardinality()
    k = 1 + random.Random(f"{seed}-{p}").randrange(order - 1)  # noqa: S311 - prueba
    return curve, generator, order, k


@pytest.mark.parametrize("n", [4, 5])
def test_exact_fraction_matches_full_enumeration(n: int) -> None:
    """La programación dinámica coincide con recorrer los 4^t caminos con la ley de grupo de
    puntos, para todos los registros iniciales s."""
    curve, generator, order, k = _instance(n)
    t = n + 1
    target = curve.multiply(k, generator)
    assert target is not None
    for s in range(1, order):
        start = curve.multiply(s, generator)
        assert start is not None
        paths, bad = exceptional_paths(curve, generator, target, t, start)
        assert exceptional_fraction_exact(order, k, t, s) == Fraction(bad, paths)


@pytest.mark.parametrize("n", range(4, 10))
def test_bounds_hold_for_every_start(n: int) -> None:
    """ε(s) ≤ B(s) para todo s, la media sobre s ≤ 4t/(r - 1) y no hay cota uniforme en s:
    el peor s deja más de la mitad de los caminos excepcionales."""
    _, _, order, k = _instance(n)
    t = n + 1
    fractions = [exceptional_fraction_exact(order, k, t, s) for s in range(1, order)]
    for s, fraction in enumerate(fractions, start=1):
        assert fraction <= exceptional_bound(order, t, s)
    assert sum(fractions) / len(fractions) <= average_exceptional_bound(order, t)
    assert max(fractions) > Fraction(1, 2)


def test_small_starts_break_the_first_additions() -> None:
    """s = 1 hace excepcional la primera suma activa en la mitad de los caminos y s = 2 la
    segunda en un cuarto; s = 0 (el infinito) la primera en la mitad."""
    _, _, order, k = _instance(8)
    t = 9
    assert exceptional_fraction_exact(order, k, t, 1) >= Fraction(1, 2)
    assert exceptional_fraction_exact(order, k, t, 2) >= Fraction(1, 4)
    assert exceptional_fraction_exact(order, k, t, 0) >= Fraction(1, 2)
    assert exceptional_bound(order, t, 1) >= Fraction(1, 2)


def test_exact_rows_use_the_sampled_instances() -> None:
    """Las filas exactas son las mismas instancias que la tabla muestreada: donde esta es
    exhaustiva, las fracciones coinciden."""
    pairs = zip(exceptional_rows([4, 5]), exact_exceptional_rows([4, 5]), strict=True)
    for sampled, exact in pairs:
        assert sampled.exhaustive
        assert Fraction(sampled.exceptional, sampled.paths) == exact.exact
        assert exact.exact <= exact.bound


@pytest.mark.parametrize("p", [5, 13, 31, 61, 127, 251, 509])
def test_hasse_lower_bound_holds_on_synthetic_curves(p: int) -> None:
    curve, _ = synthetic_curve(p, 41)
    assert curve.cardinality() >= hasse_order_lower_bound(p)
    assert curve.cardinality() >= p + 1 - 2 * math.sqrt(p)


def test_average_bound_at_256_bits() -> None:
    """Con r ≥ (⌊√p⌋ - 1)² y t = 257, 4t/(r - 1) < 2⁻²⁴⁵ (cota, no extrapolación)."""
    bound = average_exceptional_bound_bits(256)
    assert bound < Fraction(1, 2**245)
    assert bound > Fraction(1, 2**247)


def test_bound_inputs_are_validated() -> None:
    with pytest.raises(ValueError, match="orden"):
        average_exceptional_bound(2, 3)
    with pytest.raises(ValueError, match="orden"):
        exceptional_fraction_exact(2, 1, 3, 1)


def test_published_exact_table_is_current() -> None:
    doc = Path(__file__).resolve().parents[2] / "docs" / "research" / "reversible-arithmetic.md"
    table = exact_exceptional_markdown(exact_exceptional_rows(range(4, 17)))
    assert table in doc.read_text(encoding="utf-8")
