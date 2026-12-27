"""Aritmética modular reversible (#132): cada operación frente al oráculo clásico, sobre todas
las entradas de los primos de 2 a 5 bits y sobre muestras de 6, 7, 8 y 256 bits; ancillas
limpias; inversas; recuento del contador frente al circuito construido y forma cerrada; tabla
de escalado publicada en docs/research/reversible-arithmetic.md."""

from __future__ import annotations

import itertools
import random
from pathlib import Path

import pytest

from umbral.research.arithmetic import MILLER_RABIN_BASES
from umbral.research.reversible_arithmetic import (
    OPERATIONS,
    SCALING_BITS,
    BitSimulator,
    GateCounter,
    Machine,
    OperationName,
    QubitPool,
    add,
    build_operation,
    count_operation,
    evaluate_operation,
    expected_output,
    largest_prime_below,
    mod_add,
    mod_double,
    mod_inv,
    mod_mul,
    operation_registers,
    scaling_markdown,
    scaling_rows,
    toffoli_formula,
)

ROOT = Path(__file__).resolve().parents[2]
DOC = ROOT / "docs" / "research" / "reversible-arithmetic.md"

SMALL_PRIMES = [3, 5, 7, 11, 13, 17, 19, 23, 29, 31]
SAMPLED_PRIMES = [61, 127, 251]
# Primos de 256 bits usados solo como módulos: el de secp256k1 y el de P-256 (sin curvas ni
# claves), 2^255 - 19 y el mayor primo menor que 2^256.
LARGE_PRIMES = [
    2**256 - 2**32 - 977,
    2**256 - 2**224 + 2**192 + 2**96 - 1,
    2**255 - 19,
    2**256 - 189,
]
INVERSIONS = ("mod_inv", "mod_inv_folded", "mod_div")
BATCH_EXHAUSTIVE = ("mod_inv_folded", "mod_div")
"""Variantes de #142: su prueba exhaustiva usa el simulador por lotes, que llega a todos los
primos de 8 bits en el tiempo que el simulador de bits tarda en los de 5."""
CONSTANT = 0x5A5A5A5A5A5A5A5A5A5A5A5A5A5A5A5A5A5A5A5A5A5A5A5A5A5A5A5A5A5A5A5A
"""Constante de las operaciones con constante; se reduce módulo p."""


def _keys(name: OperationName) -> list[str]:
    """Registros de entrada con valor libre: sin el control y sin el producto, que empieza a 0
    en ``mod_mul`` y ``mod_square``."""
    out = "z" if name in ("mod_mul", "mod_square", "mod_div") else None
    return [k for k in operation_registers(name, 2) if k not in ("control", out)]


def _inputs(name: OperationName, values: tuple[int, ...]) -> dict[str, int]:
    return dict(zip(_keys(name), values, strict=True))


def _arity(name: OperationName) -> int:
    return len(_keys(name))


def _check(name: OperationName, p: int, inputs: dict[str, int]) -> None:
    got = evaluate_operation(name, p, inputs, CONSTANT)
    assert got == expected_output(name, p, inputs, CONSTANT), (name, p, inputs)


@pytest.mark.parametrize("p", SMALL_PRIMES)
@pytest.mark.parametrize("name", OPERATIONS)
def test_exhaustive_against_classical_oracle(name: OperationName, p: int) -> None:
    if name in BATCH_EXHAUSTIVE:
        pytest.skip("exhaustivo con el simulador por lotes en test_inversion_variants.py")
    top = (1 << p.bit_length()) if name == "add" else p
    for values in itertools.product(range(top), repeat=_arity(name)):
        inputs = _inputs(name, values)
        if name == "controlled_mod_add":
            for control in (0, 1):
                _check(name, p, {"control": control, **inputs})
        else:
            _check(name, p, inputs)


@pytest.mark.parametrize("p", SAMPLED_PRIMES + LARGE_PRIMES)
@pytest.mark.parametrize("name", OPERATIONS)
def test_sampled_against_classical_oracle(name: OperationName, p: int) -> None:
    if name in INVERSIONS and p in LARGE_PRIMES[1:]:
        pytest.skip("la inversión de 256 bits se prueba con un solo módulo (unos 5 s)")
    rng = random.Random(f"132-{name}-{p}")  # noqa: S311 - casos de prueba
    top = (1 << p.bit_length()) if name == "add" else p
    big = p.bit_length() > 64
    samples = (1 if name in INVERSIONS else 4) if big else 40
    edge = [] if big and name in INVERSIONS else [0, top - 1]
    for i in range(samples):
        values = tuple(
            edge[i] if i < len(edge) else rng.randrange(top) for _ in range(_arity(name))
        )
        inputs = _inputs(name, values)
        if name == "controlled_mod_add":
            inputs["control"] = i % 2
        _check(name, p, inputs)


def test_inverses_restore_the_inputs() -> None:
    p = 2**256 - 2**32 - 977
    n = p.bit_length()
    rng = random.Random(132)  # noqa: S311 - casos de prueba
    pool = QubitPool()
    x, y, z = pool.register(n), pool.register(n), pool.register(n + 1)
    sim = BitSimulator()
    m = Machine(sim, pool)
    xv, yv = rng.randrange(p), rng.randrange(p)
    sim.write(x, xv)
    sim.write(y, yv)
    mod_mul(m, x, y, z, p)
    assert sim.read(z) == xv * yv % p
    mod_mul(m, x, y, z, p, inverse=True)
    assert (sim.read(x), sim.read(y), sim.read(z)) == (xv, yv, 0)
    sim2 = BitSimulator()
    m2 = Machine(sim2, QubitPool())
    reg = m2.pool.register(n + 1)
    sim2.write(reg, xv)
    mod_double(m2, reg, p)
    assert sim2.read(reg) == 2 * xv % p
    mod_double(m2, reg, p, inverse=True)
    assert sim2.read(reg) == xv
    w = m2.pool.register(n + 1)
    mod_inv(m2, reg[:n], w, p)
    assert sim2.read(w) * xv % p == 1
    mod_inv(m2, reg[:n], w, p, inverse=True)
    assert sim2.read(w) == 0
    a, b = m2.pool.register(n), m2.pool.register(n + 1)
    sim2.write(a, xv)
    sim2.write(b, yv)
    mod_add(m2, a, b, p)
    mod_add(m2, a, b, p, inverse=True)
    assert (sim2.read(a), sim2.read(b)) == (xv, yv)


def test_carry_out_and_borrow() -> None:
    pool = QubitPool()
    a, b, (carry,) = pool.register(4), pool.register(4), pool.register(1)
    for av, bv in itertools.product(range(16), repeat=2):
        sim = BitSimulator()
        sim.write(a, av)
        sim.write(b, bv)
        add(Machine(sim, _pool_after(pool)), a, b, carry)
        assert (sim.read(b), (sim.state >> carry) & 1) == ((av + bv) % 16, (av + bv) >> 4)
        add(Machine(sim, _pool_after(pool)), a, b, carry, inverse=True)
        assert (sim.read(a), sim.read(b), (sim.state >> carry) & 1) == (av, bv, 0)


def _pool_after(pool: QubitPool) -> QubitPool:
    fresh = QubitPool()
    fresh.register(pool.num_qubits)
    return fresh


def test_dirty_ancilla_is_detected() -> None:
    sim = BitSimulator()
    pool = QubitPool()
    m = Machine(sim, pool)
    (q,) = m.borrow(1)
    sim.x(q)
    with pytest.raises(AssertionError, match="sucias"):
        m.give_back([q])


@pytest.mark.parametrize("p", [9, 15, 21, 25, 49, 341, 561])
def test_composite_moduli_are_rejected(p: int) -> None:
    for name in OPERATIONS:
        with pytest.raises(ValueError, match="primo impar"):
            count_operation(name, p)


def test_large_composite_modulus_is_rejected() -> None:
    # Producto de un primo de 256 bits por 3: por encima de MILLER_RABIN_LIMIT.
    with pytest.raises(ValueError, match="primo impar"):
        count_operation("mod_add", 3 * (2**256 - 2**32 - 977))


def test_mod_mul_rejects_invalid_registers_and_modulus() -> None:
    m = Machine(GateCounter(), QubitPool())
    with pytest.raises(ValueError, match="primo impar"):
        mod_mul(m, [0, 1], [2, 3], [4, 5, 6], 9)
    with pytest.raises(ValueError, match="mod_mul necesita"):
        mod_mul(m, [0, 1], [2, 3], [4, 5], 3)
    with pytest.raises(ValueError, match="mod_mul necesita"):
        mod_mul(m, [0, 1], [2, 3], [4, 5, 6], 7)
    with pytest.raises(ValueError, match="mod_mul necesita"):
        mod_mul(m, [], [], [0], 3)


def test_invalid_arguments() -> None:
    m = Machine(GateCounter(), QubitPool())
    with pytest.raises(ValueError, match="primo impar"):
        count_operation("mod_add", 8)
    with pytest.raises(TypeError):
        count_operation("mod_add", True)
    with pytest.raises(ValueError, match="operación desconocida"):
        count_operation("mod_pow", 7)  # pyright: ignore[reportArgumentType]
    with pytest.raises(ValueError, match="mismo tamaño"):
        add(m, [0, 1], [2])
    with pytest.raises(ValueError, match="comparten"):
        add(m, [0, 1], [1, 2])
    with pytest.raises(ValueError, match="n \\+ 1"):
        mod_add(m, [0, 1, 2], [3, 4, 5], 7)
    with pytest.raises(ValueError, match="registros desconocidos"):
        evaluate_operation("mod_add", 7, {"z": 1})
    with pytest.raises(ValueError, match="no cabe"):
        BitSimulator().write([0, 1], 4)


@pytest.mark.parametrize("p", [3, 5, 7, 13, 31, 61, 251])
@pytest.mark.parametrize("name", OPERATIONS)
def test_counter_matches_built_circuit(name: OperationName, p: int) -> None:
    circuit, result = build_operation(name, p, CONSTANT)
    counts = count_operation(name, p, CONSTANT)
    ops = circuit.count_ops()
    assert set(ops) <= {"x", "cx", "ccx"}
    assert ops.get("ccx", 0) == counts.toffoli
    assert ops.get("cx", 0) == counts.cx
    assert ops.get("x", 0) == counts.x
    assert circuit.num_qubits == counts.qubits == result.num_qubits


@pytest.mark.parametrize("p", SMALL_PRIMES + SAMPLED_PRIMES + LARGE_PRIMES)
@pytest.mark.parametrize("name", OPERATIONS)
def test_toffoli_closed_form(name: OperationName, p: int) -> None:
    if name in BATCH_EXHAUSTIVE and p in LARGE_PRIMES[1:]:
        pytest.skip("las variantes de #142 se cuentan a 256 bits con un solo módulo")
    counts = count_operation(name, p, CONSTANT)
    assert counts.toffoli == toffoli_formula(name, p.bit_length())
    if name in BATCH_EXHAUSTIVE:  # el mismo recuento comprueba los qubits a 256 bits
        assert counts.qubits == QUBIT_FORMULAS[name](p.bit_length())


def _strong_probable_prime(n: int) -> bool:
    d, s = n - 1, 0
    while d % 2 == 0:
        d //= 2
        s += 1
    for a in (*MILLER_RABIN_BASES, 43, 47, 53, 59, 61, 67, 71):
        if a % n == 0:
            continue
        x = pow(a, d, n)
        if x in (1, n - 1):
            continue
        for _ in range(s - 1):
            x = x * x % n
            if x == n - 1:
                break
        else:
            return False
    return True


@pytest.mark.parametrize("bits", SCALING_BITS)
def test_scaling_moduli_are_the_largest_primes(bits: int) -> None:
    p = largest_prime_below(bits)
    assert p.bit_length() == bits
    assert _strong_probable_prime(p)
    assert not any(_strong_probable_prime(q) for q in range(p + 2, 1 << bits, 2))


def test_published_scaling_table_is_current() -> None:
    table = scaling_markdown(scaling_rows())
    text = DOC.read_text(encoding="utf-8")
    assert table in text, "regenera la tabla de docs/research/reversible-arithmetic.md"
    assert "16n² + 4n \u2212 4" in text


QUBIT_FORMULAS = {
    "add": lambda n: 2 * n + 1,
    "mod_add": lambda n: 3 * n + 4,
    "mod_sub": lambda n: 3 * n + 4,
    "mod_add_constant": lambda n: 3 * n + 4,
    "controlled_mod_add": lambda n: 4 * n + 5,
    "mod_double": lambda n: 2 * n + 4,
    "mod_mul": lambda n: 5 * n + 4,
    "mod_square": lambda n: 4 * n + 4,
    "mod_mul_constant": lambda n: 4 * n + 4,
    "mod_inv": lambda n: 12 * n + 6,
    "mod_inv_folded": lambda n: 12 * n + 6,
    "mod_div": lambda n: 13 * n + 6,
}


@pytest.mark.parametrize("p", [5, 251, 2**255 - 19])
@pytest.mark.parametrize("name", OPERATIONS)
def test_qubit_formulas_in_the_doc(name: OperationName, p: int) -> None:
    if name in BATCH_EXHAUSTIVE and p.bit_length() > 64:
        pytest.skip("comprobado a 256 bits en test_toffoli_closed_form")
    assert count_operation(name, p).qubits == QUBIT_FORMULAS[name](p.bit_length())
