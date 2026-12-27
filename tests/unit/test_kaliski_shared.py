"""Comparador de Kaliski compartido (#239): variante optativa con línea base conservada."""

from __future__ import annotations

import random
from pathlib import Path

import pytest

from umbral.research.arithmetic import is_prime
from umbral.research.ecdlp_estimates import ecdlp_exact_estimate, ecdlp_kaliski_markdown
from umbral.research.ecdlp_toy import synthetic_curve
from umbral.research.reversible_arithmetic import (
    BatchSimulator,
    BitSimulator,
    DepthCounter,
    GateCounter,
    Machine,
    OperationName,
    QubitPool,
    controlled_mod_add,
    count_operation,
    evaluate_operation,
    kaliski_comparison_markdown,
    kaliski_comparison_rows,
    largest_prime_below,
    mod_add,
    mod_add_constant,
    mod_div,
    mod_double,
    mod_inv_folded,
    toffoli_depth,
    toffoli_formula,
)
from umbral.research.reversible_ecc import (
    DivisionMethod,
    MultiplicationMethod,
    count_point_addition,
    count_point_addition_complete,
    evaluate_point_addition_complete_batch,
    point_addition_qubits,
    toffoli_point_addition,
)

ROOT = Path(__file__).resolve().parents[2]
DOC = ROOT / "docs" / "research" / "reversible-arithmetic.md"
SEED = 239
PRIMES_8 = [q for q in range(3, 256) if is_prime(q)]
PRIMES_6 = [q for q in PRIMES_8 if q < 64]
SECP256K1_P = 2**256 - 2**32 - 977


def _inv(x: int, p: int) -> int:
    return pow(x, -1, p) if x % p else 0


def _run_batch(name: OperationName, p: int, xs: list[int], others: list[int]) -> list[int]:
    n = p.bit_length()
    sim = BatchSimulator(len(xs))
    m = Machine(sim, QubitPool())
    x = m.pool.register(n)
    sim.write(x, xs)
    if name == "mod_div":
        y, z = m.pool.register(n), m.pool.register(n + 1)
        sim.write(y, others)
        mod_div(m, x, y, z, p, kaliski="shared")
        data = set(x) | set(y) | set(z)
        assert sim.read(y) == others
    else:
        z = m.pool.register(n + 1)
        sim.write(z, others)
        mod_inv_folded(m, x, z, p, kaliski="shared")
        data = set(x) | set(z)
    assert sim.read(x) == xs
    assert sim.dirty == 0, "ancillas sucias al liberarlas"
    assert sim.nonzero([q for q in range(m.pool.num_qubits) if q not in data]) == 0
    return sim.read(z)


@pytest.mark.parametrize("p", PRIMES_8)
def test_folded_inverse_every_x_shared(p: int) -> None:
    rng = random.Random(f"{SEED}-folded-{p}")  # noqa: S311 - casos de prueba
    xs = list(range(p))
    zs = [rng.randrange(p) for _ in xs]
    got = _run_batch("mod_inv_folded", p, xs, zs)
    assert got == [(z + _inv(x, p)) % p for x, z in zip(xs, zs, strict=True)]


@pytest.mark.parametrize("p", PRIMES_8)
def test_fused_division_every_x_shared(p: int) -> None:
    rng = random.Random(f"{SEED}-div-{p}")  # noqa: S311 - casos de prueba
    xs = list(range(p))
    ys = [rng.randrange(p) for _ in xs]
    got = _run_batch("mod_div", p, xs, ys)
    assert got == [y * _inv(x, p) % p for x, y in zip(xs, ys, strict=True)]


@pytest.mark.parametrize("p", PRIMES_6)
@pytest.mark.parametrize("name", ["mod_inv_folded", "mod_div"])
def test_every_pair_shared(name: OperationName, p: int) -> None:
    xs = [x for x in range(p) for _ in range(p)]
    others = [w for _ in range(p) for w in range(p)]
    got = _run_batch(name, p, xs, others)
    if name == "mod_div":
        expected = [y * _inv(x, p) % p for x, y in zip(xs, others, strict=True)]
    else:
        expected = [(z + _inv(x, p)) % p for x, z in zip(xs, others, strict=True)]
    assert got == expected


def test_inverse_clears_shared_work_registers() -> None:
    p = largest_prime_below(32)
    n = p.bit_length()
    rng = random.Random(f"{SEED}-undo")  # noqa: S311 - casos de prueba
    xv, yv = rng.randrange(1, p), rng.randrange(p)
    sim = BitSimulator()
    m = Machine(sim, QubitPool())
    x, y, z = m.pool.register(n), m.pool.register(n), m.pool.register(n + 1)
    sim.write(x, xv)
    sim.write(y, yv)
    mod_div(m, x, y, z, p, kaliski="shared")
    assert sim.read(z) * xv % p == yv
    mod_div(m, x, y, z, p, inverse=True, kaliski="shared")
    w = m.pool.register(n + 1)
    mod_inv_folded(m, x, w, p, kaliski="shared")
    mod_inv_folded(m, x, w, p, inverse=True, kaliski="shared")
    assert (sim.read(x), sim.read(y), sim.read(z), sim.read(w)) == (xv, yv, 0, 0)
    assert sim.state == xv | (yv << n)


def test_shared_matches_oracle_at_256_bits() -> None:
    rng = random.Random(f"{SEED}-256")  # noqa: S311 - casos de prueba
    x = rng.randrange(1, SECP256K1_P)
    y = rng.randrange(SECP256K1_P)
    got = evaluate_operation("mod_div", SECP256K1_P, {"x": x, "y": y}, kaliski="shared")
    assert got["z"] == y * pow(x, -1, SECP256K1_P) % SECP256K1_P
    assert got["x"] == x
    assert got["y"] == y
    doubled = evaluate_operation("mod_double", SECP256K1_P, {"x": x}, compact=True)
    assert doubled["x"] == 2 * x % SECP256K1_P


@pytest.mark.parametrize("p", [5, 7, 13])
def test_complete_point_addition_shared_matches_restoring(p: int) -> None:
    curve, _ = synthetic_curve(p, 0)
    states = [(1, 0, 0) if point is None else (0, point[0], point[1]) for point in curve.points()]
    inputs = [(control, inf, x, y) for control in (0, 1) for inf, x, y in states]
    options: list[tuple[DivisionMethod, MultiplicationMethod]] = (
        [(d, m) for d in ("bennett", "fused") for m in ("standard", "direct")]
        if p == 5
        else [("fused", "direct")]
    )
    for added in curve.points():
        if added is None:
            continue
        for division, multiplication in options:
            base = evaluate_point_addition_complete_batch(
                p, curve.a, added, inputs, division=division, multiplication=multiplication
            )
            shared = evaluate_point_addition_complete_batch(
                p,
                curve.a,
                added,
                inputs,
                division=division,
                multiplication=multiplication,
                kaliski="shared",
            )
            assert shared == base


@pytest.mark.parametrize("p", [3, 5, 7])
def test_compact_multiplication_operations_match_oracle(p: int) -> None:
    constant = p - 2
    for x in range(p):
        for y in range(p):
            product = evaluate_operation("mod_mul", p, {"x": x, "y": y}, compact=True)
            assert product["z"] == x * y % p
            square = evaluate_operation("mod_square", p, {"x": x}, compact=True)
            assert square["z"] == x * x % p
        scaled = evaluate_operation(
            "mod_mul_constant", p, {"x": x}, constant=constant, compact=True
        )
        assert scaled["z"] == constant * x % p


@pytest.mark.parametrize("p", PRIMES_8)
def test_compact_mod_double_every_x_and_inverse(p: int) -> None:
    n = p.bit_length()
    values = list(range(p))
    sim = BatchSimulator(len(values))
    m = Machine(sim, QubitPool())
    x = m.pool.register(n + 1)
    sim.write(x, values)
    mod_double(m, x, p, compact=True)
    assert sim.read(x) == [2 * v % p for v in values]
    assert sim.dirty == 0
    mod_double(m, x, p, inverse=True, compact=True)
    assert sim.read(x) == values
    assert sim.dirty == 0


def test_shared_closed_forms_match_counter() -> None:
    for p in (3, 5, 7, 11, 251):
        n = p.bit_length()
        for op in ("mod_add", "mod_sub", "mod_add_constant", "controlled_mod_add"):
            count = count_operation(op, p, constant=p - 2, compact=True)
            assert count.toffoli == toffoli_formula(op, n, compact=True)
            assert count.qubits == count_operation(op, p, constant=p - 2).qubits
        count = count_operation("mod_double", p, compact=True)
        assert count.toffoli == toffoli_formula("mod_double", n, compact=True)
        assert count.qubits <= count_operation("mod_double", p).qubits
        for op in ("mod_mul", "mod_square", "mod_mul_constant"):
            count = count_operation(op, p, constant=p - 2, compact=True)
            assert count.toffoli == toffoli_formula(op, n, compact=True)
            assert count.qubits == count_operation(op, p, constant=p - 2).qubits
        for op in ("mod_inv", "mod_inv_folded", "mod_div"):
            count = count_operation(op, p, kaliski="shared")
            assert count.toffoli == toffoli_formula(op, n, "shared")
            assert count.qubits == count_operation(op, p).qubits
            assert toffoli_depth(op, p, kaliski="shared") > 0
        for division in ("bennett", "fused"):
            base = count_point_addition(p, (3, 5), division=division)
            shared = count_point_addition(p, (3, 5), division=division, kaliski="shared")
            assert shared.toffoli == toffoli_point_addition(n, division, "standard", "shared")
            assert shared.qubits == base.qubits == point_addition_qubits(n, division)
            assert shared.toffoli < base.toffoli


def test_compact_closed_forms_at_256_bits() -> None:
    n = 256
    for op in ("mod_add", "mod_sub", "mod_add_constant"):
        count = count_operation(op, SECP256K1_P, compact=True)
        assert count.toffoli == 7 * n + 2
        assert count.qubits == count_operation(op, SECP256K1_P).qubits
    assert count_operation("controlled_mod_add", SECP256K1_P, compact=True).toffoli == 9 * n + 2
    assert count_operation("mod_mul", SECP256K1_P, compact=True).toffoli == 12 * n * n + n - 2
    assert count_operation("mod_square", SECP256K1_P, compact=True).toffoli == 12 * n * n - n - 2
    assert (
        count_operation("mod_mul_constant", SECP256K1_P, constant=7, compact=True).toffoli
        == 7 * n * n + 2 * n
    )
    doubled = count_operation("mod_double", SECP256K1_P, compact=True)
    assert doubled.toffoli == 3 * n + 2
    assert doubled.qubits < count_operation("mod_double", SECP256K1_P).qubits
    with pytest.raises(ValueError, match="compact no se combina"):
        count_operation("mod_div", SECP256K1_P, compact=True)
    with pytest.raises(ValueError, match="compact no se combina"):
        toffoli_formula("mod_inv", n, compact=True)


def test_shared_complete_point_addition_saving_at_256_bits() -> None:
    n = 256
    p = largest_prime_below(n)
    base = count_point_addition_complete(p, 0, (3, 5), division="fused", multiplication="direct")
    shared = count_point_addition_complete(
        p, 0, (3, 5), division="fused", multiplication="direct", kaliski="shared"
    )
    assert shared.qubits == base.qubits == 3342
    assert base.toffoli - shared.toffoli == 71 * n * n + 71 * n - 2
    assert shared.toffoli == base.toffoli - 4_671_230
    assert shared.cx < base.cx
    assert shared.x > base.x


def test_shared_estimation_and_unknown_method() -> None:
    base = ecdlp_exact_estimate(256)
    shared = ecdlp_exact_estimate(256, kaliski="shared")
    assert shared.logical_qubits == base.logical_qubits == 3342
    assert base.toffoli == 10_673_705_496
    assert shared.toffoli == 8_272_693_276
    assert base.toffoli - shared.toffoli == 2_401_012_220
    assert shared.toffoli < base.toffoli
    counter = GateCounter()
    m = Machine(counter, QubitPool())
    x = m.pool.register(2)
    y = m.pool.register(2)
    z = m.pool.register(3)
    with pytest.raises(ValueError, match="Kaliski desconocido"):
        mod_div(m, x, y, z, 3, kaliski="magic")  # pyright: ignore[reportArgumentType]
    with pytest.raises(ValueError, match="Kaliski desconocido"):
        toffoli_formula("mod_div", 3, "magic")  # pyright: ignore[reportArgumentType]


@pytest.mark.parametrize("p", PRIMES_6)
def test_compact_mod_add_every_pair_and_inverse(p: int) -> None:
    n = p.bit_length()
    xs = [a for a in range(p) for _ in range(p)]
    ys = [b for _ in range(p) for b in range(p)]
    sim = BatchSimulator(len(xs))
    m = Machine(sim, QubitPool())
    a, b = m.pool.register(n), m.pool.register(n + 1)
    sim.write(a, xs)
    sim.write(b, ys)
    mod_add(m, a, b, p, compact=True)
    assert sim.read(b) == [(x + y) % p for x, y in zip(xs, ys, strict=True)]
    assert sim.read(a) == xs
    assert sim.dirty == 0
    mod_add(m, a, b, p, inverse=True, compact=True)
    assert sim.read(b) == ys
    assert sim.read(a) == xs
    assert sim.dirty == 0


@pytest.mark.parametrize("p", PRIMES_6)
def test_compact_controlled_mod_add_every_input(p: int) -> None:
    n = p.bit_length()
    controls = [c for c in (0, 1) for _ in range(p * p)]
    xs = [a for _ in (0, 1) for a in range(p) for _ in range(p)]
    ys = [b for _ in (0, 1) for _ in range(p) for b in range(p)]
    sim = BatchSimulator(len(controls))
    m = Machine(sim, QubitPool())
    c, a, b = m.pool.register(1), m.pool.register(n), m.pool.register(n + 1)
    sim.write(c, controls)
    sim.write(a, xs)
    sim.write(b, ys)
    controlled_mod_add(m, c[0], a, b, p, compact=True)
    assert sim.read(b) == [
        (b + control * a) % p for control, a, b in zip(controls, xs, ys, strict=True)
    ]
    assert sim.read(c) == controls
    assert sim.read(a) == xs
    assert sim.dirty == 0


def test_compact_mod_add_constant() -> None:
    for p in (5, 13, 251):
        n = p.bit_length()
        values = list(range(p))
        for control in (None, 0, 1):
            sim = BatchSimulator(len(values))
            m = Machine(sim, QubitPool())
            b = m.pool.register(n + 1)
            sim.write(b, values)
            if control is None:
                mod_add_constant(m, p - 2, b, p, compact=True)
                expected = [(v + p - 2) % p for v in values]
            else:
                c = m.pool.register(1)
                sim.write(c, [control] * len(values))
                mod_add_constant(m, p - 2, b, p, control=c[0], compact=True)
                expected = [(v + control * (p - 2)) % p for v in values]
            assert sim.read(b) == expected
            assert sim.dirty == 0


def test_compact_mod_add_counts_and_depth() -> None:
    p = largest_prime_below(8)
    n = p.bit_length()
    counts: dict[bool, tuple[int, int, int, int, int]] = {}
    for compact in (False, True):
        counter = GateCounter()
        m = Machine(counter, QubitPool())
        a, b = m.pool.register(n), m.pool.register(n + 1)
        mod_add(m, a, b, p, compact=compact)
        depth = DepthCounter()
        md = Machine(depth, QubitPool())
        ad, bd = md.pool.register(n), md.pool.register(n + 1)
        mod_add(md, ad, bd, p, compact=compact)
        counts[compact] = (
            m.pool.num_qubits,
            counter.ccx_count,
            counter.cx_count,
            counter.x_count,
            depth.depth,
        )
    base = counts[False]
    compact = counts[True]
    assert compact[0] == base[0]
    assert base[1] == 10 * n + 4
    assert compact[1] == 7 * n + 2
    assert compact[2] < base[2]
    assert compact[3] > base[3]
    assert 0 < compact[4] < base[4]


def test_kaliski_tables_are_current() -> None:
    text = DOC.read_text(encoding="utf-8")
    assert kaliski_comparison_markdown(kaliski_comparison_rows()) in text
    assert ecdlp_kaliski_markdown() in text
