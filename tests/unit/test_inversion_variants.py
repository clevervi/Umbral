"""Variantes de la inversión modular (#142): corrección plegada (``mod_inv_folded``) y división
fusionada (``mod_div`` y la suma de puntos con ``division="fused"``).

Cada variante debe ser equivalente a la línea base antes de competir por recursos:

- exhaustivo con el simulador por lotes: todos los x de todos los primos menores que 2⁸ (y
  todos los pares (x, z) o (x, y) hasta 2⁶) frente al oráculo clásico, con las ancillas a 0;
- la suma de puntos con la división fusionada da la misma salida y la misma limpieza que la de
  Bennett en todas las entradas (c, x₁, y₁) de los primos menores que 2⁶, casos excepcionales
  incluidos;
- muestras a 256 bits (solo como módulos: ninguna curva ni clave real);
- formas cerradas de Toffoli y qubits frente al contador, profundidad y tablas publicadas.
"""

from __future__ import annotations

import random
from pathlib import Path

import pytest

from umbral.research.arithmetic import is_prime
from umbral.research.ecdlp_estimates import ecdlp_markdown, ecdlp_rows
from umbral.research.reversible_arithmetic import (
    BatchSimulator,
    BitSimulator,
    DepthCounter,
    GateCounter,
    Machine,
    OperationName,
    QubitPool,
    evaluate_operation,
    inversion_markdown,
    inversion_rows,
    largest_prime_below,
    mod_div,
    mod_inv_folded,
    mod_mul,
    toffoli_depth,
)
from umbral.research.reversible_ecc import (
    count_point_addition,
    division_comparison_markdown,
    division_comparison_rows,
    division_depth_markdown,
    evaluate_point_addition,
    evaluate_point_addition_batch,
    is_exceptional,
    point_add_constant,
    point_addition_qubits,
    toffoli_point_addition,
)

ROOT = Path(__file__).resolve().parents[2]
DOC = ROOT / "docs" / "research" / "reversible-arithmetic.md"
SEED = 142
PRIMES_8 = [q for q in range(3, 256) if is_prime(q)]
PRIMES_6 = [q for q in PRIMES_8 if q < 64]
PRIMES_7 = [q for q in PRIMES_8 if q < 128]
SECP256K1_P = 2**256 - 2**32 - 977
"""Solo como módulo: ningún punto, curva ni clave de secp256k1."""


def _inv(x: int, p: int) -> int:
    return pow(x, -1, p) if x % p else 0


def _chord(p: int, first: tuple[int, int], second: tuple[int, int]) -> tuple[int, int]:
    """Regla de la cuerda clásica, sin casos excepcionales."""
    (x1, y1), (x2, y2) = first, second
    lam = (y2 - y1) * pow(x2 - x1, -1, p) % p
    x3 = (lam * lam - x1 - x2) % p
    return x3, (lam * (x1 - x3) - y1) % p


def _run_batch(name: OperationName, p: int, xs: list[int], others: list[int]) -> list[int]:
    """Aplica la variante a todos los carriles y devuelve z; falla si x cambia o alguna ancilla
    queda sucia en algún carril."""
    n = p.bit_length()
    sim = BatchSimulator(len(xs))
    m = Machine(sim, QubitPool())
    x = m.pool.register(n)
    sim.write(x, xs)
    if name == "mod_div":
        y, z = m.pool.register(n), m.pool.register(n + 1)
        sim.write(y, others)
        mod_div(m, x, y, z, p)
        data = set(x) | set(y) | set(z)
        assert sim.read(y) == others
    else:
        z = m.pool.register(n + 1)
        sim.write(z, others)
        mod_inv_folded(m, x, z, p)
        data = set(x) | set(z)
    assert sim.read(x) == xs
    assert sim.dirty == 0, "ancillas sucias al liberarlas"
    assert sim.nonzero([q for q in range(m.pool.num_qubits) if q not in data]) == 0
    return sim.read(z)


def test_batch_simulator_matches_bit_simulator() -> None:
    p = 251
    n = p.bit_length()
    rng = random.Random(SEED)  # noqa: S311 - casos de prueba
    pairs = [(rng.randrange(p), rng.randrange(p)) for _ in range(64)]
    sim = BatchSimulator(len(pairs))
    m = Machine(sim, QubitPool())
    x, y, z = m.pool.register(n), m.pool.register(n), m.pool.register(n + 1)
    sim.write(x, [a for a, _ in pairs])
    sim.write(y, [b for _, b in pairs])
    mod_mul(m, x, y, z, p)
    for (a, b), got in zip(pairs, sim.read(z), strict=True):
        single = BitSimulator()
        m1 = Machine(single, QubitPool())
        x1, y1, z1 = m1.pool.register(n), m1.pool.register(n), m1.pool.register(n + 1)
        single.write(x1, a)
        single.write(y1, b)
        mod_mul(m1, x1, y1, z1, p)
        assert got == single.read(z1) == a * b % p


def test_batch_simulator_flags_dirty_lanes() -> None:
    sim = BatchSimulator(3)
    sim.write([0, 1], [0, 1, 2])
    sim.release([0])
    assert sim.dirty == 0b010
    with pytest.raises(ValueError, match="no está a 0"):
        sim.write([0], [1, 1, 1])
    with pytest.raises(ValueError, match="valores"):
        sim.write([5], [1])
    with pytest.raises(ValueError, match="no cabe"):
        sim.write([5], [0, 0, 2])
    with pytest.raises(ValueError, match="carril"):
        BatchSimulator(0)


@pytest.mark.parametrize("p", PRIMES_8)
def test_folded_inverse_every_x(p: int) -> None:
    rng = random.Random(f"{SEED}-folded-{p}")  # noqa: S311 - casos de prueba
    xs = list(range(p))
    zs = [rng.randrange(p) for _ in xs]
    got = _run_batch("mod_inv_folded", p, xs, zs)
    assert got == [(z + _inv(x, p)) % p for x, z in zip(xs, zs, strict=True)]


@pytest.mark.parametrize("p", PRIMES_8)
def test_fused_division_every_x(p: int) -> None:
    rng = random.Random(f"{SEED}-div-{p}")  # noqa: S311 - casos de prueba
    xs = list(range(p))
    ys = [rng.randrange(p) for _ in xs]
    got = _run_batch("mod_div", p, xs, ys)
    assert got == [y * _inv(x, p) % p for x, y in zip(xs, ys, strict=True)]


@pytest.mark.parametrize("p", PRIMES_6)
@pytest.mark.parametrize("name", ["mod_inv_folded", "mod_div"])
def test_every_pair(name: OperationName, p: int) -> None:
    xs = [x for x in range(p) for _ in range(p)]
    others = [w for _ in range(p) for w in range(p)]
    got = _run_batch(name, p, xs, others)
    if name == "mod_div":
        expected = [y * _inv(x, p) % p for x, y in zip(xs, others, strict=True)]
    else:
        expected = [(z + _inv(x, p)) % p for x, z in zip(xs, others, strict=True)]
    assert got == expected


def test_fused_division_inverse_clears_the_quotient() -> None:
    p = largest_prime_below(64)
    n = p.bit_length()
    rng = random.Random(f"{SEED}-undo")  # noqa: S311 - casos de prueba
    xv, yv = rng.randrange(1, p), rng.randrange(p)
    sim = BitSimulator()
    m = Machine(sim, QubitPool())
    x, y, z = m.pool.register(n), m.pool.register(n), m.pool.register(n + 1)
    sim.write(x, xv)
    sim.write(y, yv)
    mod_div(m, x, y, z, p)
    assert sim.read(z) * xv % p == yv
    mod_div(m, x, y, z, p, inverse=True)
    w = m.pool.register(n + 1)
    mod_inv_folded(m, x, w, p)
    mod_inv_folded(m, x, w, p, inverse=True)
    assert (sim.read(x), sim.read(y), sim.read(z), sim.read(w)) == (xv, yv, 0, 0)
    assert sim.state == xv | (yv << n)


def test_fused_division_at_256_bits() -> None:
    """Un caso a 256 bits con el primo de secp256k1 como módulo (unos 5 s)."""
    rng = random.Random(f"{SEED}-256")  # noqa: S311 - casos de prueba
    xv, yv = rng.randrange(1, SECP256K1_P), rng.randrange(SECP256K1_P)
    got = evaluate_operation("mod_div", SECP256K1_P, {"x": xv, "y": yv})
    assert got["z"] == yv * pow(xv, -1, SECP256K1_P) % SECP256K1_P


@pytest.mark.parametrize("p", PRIMES_7)
def test_fused_point_addition_matches_bennett_on_every_input(p: int) -> None:
    """Misma salida y misma limpieza en todas las entradas, c ∈ {0, 1} y (x₁, y₁) ∈ [0, p)²,
    con un punto P al azar y con uno de x₂ = 0, casos excepcionales incluidos."""
    rng = random.Random(f"{SEED}-point-{p}")  # noqa: S311 - casos de prueba
    inputs = [(c, a, b) for c in (0, 1) for a in range(p) for b in range(p)]
    for point in ((rng.randrange(p), rng.randrange(p)), (0, rng.randrange(p))):
        base = evaluate_point_addition_batch(p, point, inputs)
        fused = evaluate_point_addition_batch(p, point, inputs, division="fused")
        assert [r[3] for r in fused] == [r[3] for r in base]
        assert [r for r in fused if r[3]] == [r for r in base if r[3]]
        clean = [r for r in base if r[3]]
        assert len(clean) < len(inputs), "deben aparecer casos excepcionales"
        for (c, a, b), (c2, x, y, ok) in zip(inputs, base, strict=True):
            if c == 0:
                assert ok
                assert (c2, x, y) == (0, a, b)
            elif not is_exceptional(p, (a, b), point):
                assert ok
                assert (x, y) == _chord(p, (a, b), point)


def test_fused_point_addition_at_256_bits() -> None:
    """Puntos al azar módulo el mayor primo de 256 bits: no es secp256k1 ni ninguna curva
    real. Compara con la regla de la cuerda clásica."""
    p = 2**256 - 189
    rng = random.Random(f"{SEED}-large")  # noqa: S311 - casos de prueba
    start = (rng.randrange(p), rng.randrange(p))
    added = (rng.randrange(p), rng.randrange(p))
    assert not is_exceptional(p, start, added)
    got = evaluate_point_addition(p, added, 1, start, division="fused")
    assert got == _chord(p, start, added)


@pytest.mark.parametrize("bits", [3, 4, 5, 6, 8, 10, 16, 32, 64])
def test_fused_closed_forms(bits: int) -> None:
    counts = count_point_addition(largest_prime_below(bits), (3, 5), division="fused")
    assert counts.toffoli == toffoli_point_addition(bits, "fused")
    assert counts.qubits == point_addition_qubits(bits, "fused")


def test_depth_counter() -> None:
    depth = DepthCounter()
    depth.ccx(0, 1, 2)
    depth.ccx(3, 4, 5)  # en paralelo
    depth.cx(2, 6)  # 6 hereda la capa de 2
    depth.x(7)
    depth.ccx(6, 7, 8)
    depth.release([0])
    assert (depth.depth, depth.toffoli) == (2, 3)
    p = largest_prime_below(8)
    counter = GateCounter()
    m = Machine(counter, QubitPool())
    mod_inv_folded(m, m.pool.register(8), m.pool.register(9), p)
    assert 0 < toffoli_depth("mod_inv_folded", p) <= counter.ccx_count


def test_unknown_division() -> None:
    m = Machine(GateCounter(), QubitPool())
    with pytest.raises(ValueError, match="división desconocida"):
        point_add_constant(m, 0, [1, 2, 3], [4, 5, 6], (1, 1), 3, division="magic")  # pyright: ignore[reportArgumentType]
    with pytest.raises(ValueError, match="x e y de n qubits"):
        mod_div(m, [1, 2], [3], [4, 5, 6], 3)


def test_published_tables_are_current() -> None:
    text = DOC.read_text(encoding="utf-8")
    assert inversion_markdown(inversion_rows()) in text
    assert division_comparison_markdown(division_comparison_rows()) in text
    assert division_depth_markdown() in text
    assert ecdlp_markdown(ecdlp_rows(division="fused")) in text
