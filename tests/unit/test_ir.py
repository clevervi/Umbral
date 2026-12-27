"""Tests de la IR de circuitos, sus unitarios y OpenQASM (#29)."""

from __future__ import annotations

import math

import numpy as np
import pytest

from umbral.core.contracts import Circuit as CircuitProtocol
from umbral.engines.ir import (
    GATES,
    Barrier,
    Circuit,
    CircuitBuilder,
    Delay,
    Measure,
    Operation,
    Reset,
)
from umbral.engines.qasm import QasmError, from_qasm, to_qasm2, to_qasm3
from umbral.engines.unitary import gate_matrix, unitary

ATOL = 1e-12


def _op(name: str) -> Operation:
    spec = GATES[name]
    n = spec.num_qubits or 3
    return Operation(name, tuple(range(n)), tuple(0.1 * (i + 1) for i in range(spec.num_params)))


# --- Puertas -----------------------------------------------------------------------------------


@pytest.mark.parametrize("name", sorted(GATES))
def test_every_gate_has_a_unitary_matrix(name: str) -> None:
    m = gate_matrix(_op(name))
    k = len(_op(name).qubits)
    assert m.shape == (2**k, 2**k)
    assert np.allclose(m.conj().T @ m, np.eye(2**k), atol=ATOL)


def test_known_matrices_big_endian() -> None:
    cx01 = unitary(CircuitBuilder(2).cx(0, 1).build())
    expected = np.array([[1, 0, 0, 0], [0, 1, 0, 0], [0, 0, 0, 1], [0, 0, 1, 0]])
    assert np.allclose(cx01, expected)
    # cx(1, 0): el control es el bit menos significativo.
    cx10 = unitary(CircuitBuilder(2).cx(1, 0).build())
    assert np.allclose(cx10, [[1, 0, 0, 0], [0, 0, 0, 1], [0, 0, 1, 0], [0, 1, 0, 0]])
    # X en el qubit 0 de 2 qubits = X ⊗ I.
    x0 = unitary(CircuitBuilder(2).x(0).build())
    assert np.allclose(x0, np.kron([[0, 1], [1, 0]], np.eye(2)))


def test_clifford_identities() -> None:
    def u(*ops: tuple[str, tuple[int, ...]]) -> np.ndarray:
        return unitary(Circuit(1, tuple(Operation(g, q) for g, q in ops)))

    assert np.allclose(u(("s", (0,)), ("s", (0,))), u(("z", (0,))))
    assert np.allclose(u(("t", (0,)), ("t", (0,))), u(("s", (0,))))
    assert np.allclose(u(("sx", (0,)), ("sx", (0,))), u(("x", (0,))))
    assert np.allclose(u(("h", (0,)), ("z", (0,)), ("h", (0,))), u(("x", (0,))))


def test_u_gate_matches_rotations() -> None:
    theta = 0.7
    u_ry = gate_matrix(Operation("u", (0,), (theta, 0.0, 0.0)))
    assert np.allclose(u_ry, gate_matrix(Operation("ry", (0,), (theta,))))


def test_mcx_is_a_permutation_flipping_target_when_controls_are_one() -> None:
    u = unitary(CircuitBuilder(4).mcx([0, 1, 2], 3).build())
    perm = np.eye(16)
    perm[[14, 15]] = perm[[15, 14]]
    assert np.allclose(u, perm)


# --- Validación de la IR -----------------------------------------------------------------------


@pytest.mark.parametrize(
    ("args", "match"),
    [
        (("foo", (0,)), "desconocida"),
        (("cx", (0,)), "2 qubits"),
        (("cx", (1, 1)), "repetidos"),
        (("rx", (0,)), "parámetros"),
        (("mcx", (0,)), "al menos 2"),
        (("x", (-1,)), "negativos"),
        (("rz", (0,), (math.inf,)), "no finitos"),
    ],
)
def test_invalid_operations(args: tuple[object, ...], match: str) -> None:
    with pytest.raises(ValueError, match=match):
        Operation(*args)  # type: ignore[arg-type]


def test_invalid_circuits() -> None:
    with pytest.raises(ValueError, match="fuera de rango"):
        Circuit(2, (Operation("x", (2,)),))
    with pytest.raises(ValueError, match="bit clásico"):
        Circuit(1, (Measure(0, 0),))
    with pytest.raises(ValueError, match=">= 1"):
        Circuit(0)
    with pytest.raises(ValueError, match="no es unitario"):
        unitary(Circuit(1, (Reset(0),)))


def test_circuit_is_immutable_and_satisfies_core_protocol() -> None:
    c = CircuitBuilder(2).h(0).cx(0, 1).build()
    proto: CircuitProtocol = c
    assert proto.num_qubits == 2
    assert c.depth() == 2
    assert c.count_ops() == {"h": 1, "cx": 1}
    assert c.is_clifford
    assert not CircuitBuilder(1).gate("t", 0).build().is_clifford


# --- Circuitos de M4 ---------------------------------------------------------------------------


def _ghz(n: int) -> Circuit:
    b = CircuitBuilder(n, name=f"ghz{n}").h(0)
    for q in range(n - 1):
        b.cx(q, q + 1)
    return b.build()


def _qft(n: int) -> Circuit:
    b = CircuitBuilder(n, name=f"qft{n}")
    for j in range(n):
        b.h(j)
        for k in range(j + 1, n):
            b.cp(math.pi / 2 ** (k - j), k, j)
    for q in range(n // 2):
        b.swap(q, n - 1 - q)
    return b.build()


def _grover3(marked: int) -> Circuit:
    b = CircuitBuilder(3, name="grover3")
    for q in range(3):
        b.h(q)
    flips = [q for q in range(3) if not marked >> (2 - q) & 1]
    for q in flips:
        b.x(q)
    b.mcz([0, 1, 2])
    for q in flips:
        b.x(q)
    for q in range(3):
        b.h(q).x(q)
    b.mcz([0, 1, 2])
    for q in range(3):
        b.x(q).h(q)
    return b.build()


def test_ghz_state() -> None:
    state = unitary(_ghz(3))[:, 0]
    expected = np.zeros(8)
    expected[[0, 7]] = 1 / math.sqrt(2)
    assert np.allclose(state, expected)


@pytest.mark.parametrize("n", [1, 2, 3, 4])
def test_qft_equals_dft_matrix(n: int) -> None:
    dim = 2**n
    omega = np.exp(2j * np.pi / dim)
    dft = np.array([[omega ** (r * c) for c in range(dim)] for r in range(dim)]) / math.sqrt(dim)
    assert np.allclose(unitary(_qft(n)), dft, atol=1e-12)


def test_grover_one_iteration_success_probability() -> None:
    marked = 0b101
    state = unitary(_grover3(marked))[:, 0]
    theta = math.asin(1 / math.sqrt(8))
    assert abs(state[marked]) ** 2 == pytest.approx(math.sin(3 * theta) ** 2, abs=1e-12)


def test_repetition_code_round_is_expressible() -> None:
    b = CircuitBuilder(5, 2, name="rep3")
    b.cx(0, 3).cx(1, 3).cx(1, 4).cx(2, 4).measure(3, 0).measure(4, 1).reset(3).reset(4)
    c = b.build()
    assert c.is_clifford
    assert not c.is_unitary
    assert from_qasm(to_qasm3(c), name="rep3") == c
    assert from_qasm(to_qasm2(c), name="rep3") == c


# --- OpenQASM ----------------------------------------------------------------------------------


@pytest.mark.parametrize("build", [lambda: _ghz(4), lambda: _qft(3), lambda: _grover3(3)])
def test_qasm3_round_trip_is_exact(build: object) -> None:
    c: Circuit = build()  # type: ignore[operator]
    assert from_qasm(to_qasm3(c), name=c.name) == c


def test_qasm2_cannot_express_large_mcx() -> None:
    c = CircuitBuilder(6).mcx([0, 1, 2, 3, 4], 5).build()
    with pytest.raises(QasmError, match="OpenQASM 3"):
        to_qasm2(c)
    small = CircuitBuilder(3).mcx([0, 1], 2).build()
    assert "ccx q[0], q[1], q[2];" in to_qasm2(small)


def test_qasm2_writes_three_and_four_controls_as_qiskit_c3x_and_c4x() -> None:
    """El adaptador de IBM transpila desde OpenQASM 2 (#91): c3x y c4x del qelib1.inc de Qiskit."""
    c = CircuitBuilder(5).mcx([0, 1, 2], 3).mcx([4, 3, 2, 1], 0).build()
    text = to_qasm2(c)
    assert "c3x q[0], q[1], q[2], q[3];" in text
    assert "c4x q[4], q[3], q[2], q[1], q[0];" in text
    assert from_qasm(text, name=c.name) == c


def test_qasm_reads_pi_expressions_comments_and_barriers() -> None:
    text = """
    OPENQASM 2.0;
    include "qelib1.inc";
    // comentario
    qreg r[2];
    creg m[1];
    u1(pi/2) r[0];
    rx(-pi / 4 * 2) r[1];
    barrier r[0], r[1];
    cu1(2*pi - pi) r[0], r[1];
    measure r[1] -> m[0];
    """
    c = from_qasm(text)
    assert c.operations[0] == Operation("p", (0,), (math.pi / 2,))
    assert c.operations[1].params == pytest.approx((-math.pi / 2,))
    assert c.operations[2] == Operation("cp", (0, 1), (math.pi,))
    assert Barrier((0, 1)) in c.instructions
    assert c.instructions[-1] == Measure(1, 0)


def test_barrier_and_delay_validation_ir_and_qasm() -> None:
    with pytest.raises(ValueError, match="al menos un qubit"):
        Barrier(())
    with pytest.raises(ValueError, match="repetidos"):
        Barrier((0, 0))
    with pytest.raises(ValueError, match="negativos"):
        Barrier((-1,))
    with pytest.raises(ValueError, match="negativo"):
        Delay(-1, 1e-6)
    with pytest.raises(ValueError, match="no finita"):
        Delay(0, math.nan)
    with pytest.raises(ValueError, match="> 0"):
        Delay(0, 0.0)
    with pytest.raises(ValueError, match="fuera de rango"):
        Circuit(1, (Delay(1, 1e-6),))
    with pytest.raises(ValueError, match="fuera de rango"):
        Circuit(1, (Barrier((0, 1)),))
    c = CircuitBuilder(2, 2, name="espera").h(0).barrier(0, 1).delay(0, 2.72e-6)
    c.delay(1, 1.884e-6).measure(0, 0).measure(1, 1)
    circuit = c.build()
    assert circuit.count_ops() == {"h": 1, "barrier": 1, "delay": 2, "measure": 2}
    assert circuit.is_unitary is False
    assert from_qasm(to_qasm3(circuit), name="espera") == circuit
    barrier_only = CircuitBuilder(2).barrier(0, 1).build()
    assert "barrier q[0], q[1];" in to_qasm2(barrier_only)
    with pytest.raises(QasmError, match="delay"):
        to_qasm2(CircuitBuilder(1).delay(0, 1e-6).build())
    parsed = from_qasm("OPENQASM 3.0; qubit[1] q; delay[2720ns] q[0]; delay[1.5us] q[0];")
    assert len(parsed.instructions) == 2
    first, second = parsed.instructions
    assert isinstance(first, Delay)
    assert isinstance(second, Delay)
    assert first.qubit == second.qubit == 0
    assert first.duration_s == pytest.approx(2.72e-6)
    assert second.duration_s == pytest.approx(1.5e-6)


def test_qasm3_rzz_definition_is_accepted() -> None:
    c = CircuitBuilder(2).gate("rzz", 0, 1, params=(0.3,)).build()
    text = to_qasm3(c)
    assert "gate rzz" in text
    assert from_qasm(text) == c


@pytest.mark.parametrize(
    ("text", "match"),
    [
        ("OPENQASM 3.0; qubit[1] q; foo q[0];", "desconocida"),
        ("OPENQASM 3.0; qubit[1] q; x q[0]", "falta ';'"),
        ("OPENQASM 3.0; x q[0];", "registro cuántico desconocido"),
        ("OPENQASM 3.0; qubit[1] q; rx(sin(1)) q[0];", "expresión no soportada"),
        ("OPENQASM 3.0; qubit[2] q; ctrl(1) @ h q[0], q[1];", "ctrl"),
        ("OPENQASM 3.0; gate g a { x a; } qubit[1] q;", "no soportada"),
        ("OPENQASM 3.0; qubit[1] q; qubit[1] r;", "un registro cuántico"),
        ("OPENQASM 3.0;", "no declara qubits"),
        ("OPENQASM 3.0; qubit[1] q; x q[3];", "fuera de rango"),
        ("OPENQASM 3.0; qubit[1] q; if (c) x q[0];", "no soportad"),
    ],
)
def test_qasm_errors(text: str, match: str) -> None:
    with pytest.raises(QasmError, match=match):
        from_qasm(text)
