"""Evaluación parcial de la aritmética reversible (#135).

La comprobación central es independiente del plegado: para cada operación de
:data:`~umbral.research.reversible_arithmetic.OPERATIONS` y p = 3, 5 y 7 se simula el circuito
**literal** y el **plegado** con :class:`BitSimulator` sobre todas las entradas de los qubits de
datos (con los bits de contrato a 0) y se exige el mismo estado final, bit a bit, incluidos los
qubits que el plegado elimina, con el valor que declara.
"""

from __future__ import annotations

import itertools
from collections.abc import Sequence

import pytest

from umbral.research.reversible_arithmetic import (
    OPERATIONS,
    BitSimulator,
    BuilderSink,
    OperationName,
    _apply,  # pyright: ignore[reportPrivateUsage]
    evaluate_operation,
    operation_registers,
)
from umbral.research.reversible_pieces import (
    fold_operation,
    partial_evaluate,
    piece_circuit,
    piece_outcomes,
)

PRIMES = (3, 5, 7)
RESULT = {"mod_double": "x", "add": "b"}


def _simulate(gates: Sequence[tuple[str, tuple[int, ...]]], state: int) -> int:
    sim = BitSimulator(state)
    for name, qubits in gates:
        getattr(sim, name)(*qubits)
    return sim.state


def _data_inputs(name: OperationName, p: int) -> tuple[list[int], list[int]]:
    """Qubits de datos de valor libre y bits de contrato (alto de los registros de n + 1)."""
    n = p.bit_length()
    free: list[int] = []
    fixed: list[int] = []
    start = 0
    for size in operation_registers(name, n).values():
        register = list(range(start, start + size))
        start += size
        if size == n + 1:
            free += register[:n]
            fixed.append(register[n])
        else:
            free += register
    return free, fixed


# --- Reglas del plegado ---------------------------------------------------------------------


def test_a_control_known_to_be_zero_removes_the_gate() -> None:
    gates, known = partial_evaluate([("ccx", (0, 1, 2)), ("cx", (1, 2))], 3, {0})
    assert gates == ()
    assert known == {1: 0, 2: 0}


def test_a_control_known_to_be_one_is_dropped() -> None:
    gates, known = partial_evaluate([("x", (1,)), ("ccx", (0, 1, 2))], 3, {0})
    assert gates == (("cx", (0, 2)),)
    assert known == {1: 1}


def test_a_gate_with_only_known_controls_is_classical() -> None:
    gates, known = partial_evaluate([("x", (0,)), ("cx", (0, 1)), ("cx", (0, 2))], 3, {2})
    assert gates == (("x", (2,)),)
    assert known == {0: 1, 1: 1}


def test_a_known_target_at_one_gets_an_x_before_leaving_the_known_set() -> None:
    gates, known = partial_evaluate([("x", (1,)), ("cx", (0, 1))], 2, {0})
    assert gates == (("x", (1,)), ("cx", (0, 1)))
    assert known == {}


def test_partial_evaluate_rejects_bad_gates() -> None:
    with pytest.raises(ValueError, match="no admitida"):
        partial_evaluate([("h", (0,))], 1, {0})
    with pytest.raises(ValueError, match="no admitida"):
        partial_evaluate([("cx", (0, 0))], 1, {0})
    with pytest.raises(ValueError, match="fuera de"):
        partial_evaluate([("cx", (0, 3))], 2, {0})
    with pytest.raises(ValueError, match="fuera de"):
        partial_evaluate([], 2, {5})


# --- Equivalencia exhaustiva con el circuito literal ----------------------------------------


@pytest.mark.parametrize("p", PRIMES)
@pytest.mark.parametrize("name", OPERATIONS)
def test_folding_is_the_same_permutation_on_every_input(name: OperationName, p: int) -> None:
    constant = p - 2  # ni 0 ni 1: la constante carga bits a 1 y a 0
    sink = BuilderSink()
    total = _apply(name, p, constant, sink).num_qubits
    folded = fold_operation(name, p, constant)
    free, fixed = _data_inputs(name, p)
    known = dict(folded.known)
    assert not set(known) & set(folded.qubits)
    assert set(free) <= set(folded.qubits)
    for bits in itertools.product((0, 1), repeat=len(free)):
        state = sum(bit << q for q, bit in zip(free, bits, strict=True))
        literal = _simulate(sink.gates, state)
        compact = sum(((state >> q) & 1) << i for i, q in enumerate(folded.qubits))
        out = _simulate([(g.gate, g.qubits) for g in folded.circuit.operations], compact)
        rebuilt = sum(((out >> i) & 1) << q for i, q in enumerate(folded.qubits))
        rebuilt |= sum(v << q for q, v in known.items())
        assert rebuilt == literal, (name, p, bits)
    assert all(q < total for q in (*folded.qubits, *known, *fixed))


@pytest.mark.parametrize("p", PRIMES)
@pytest.mark.parametrize("name", OPERATIONS)
def test_folding_never_adds_two_qubit_gates(name: OperationName, p: int) -> None:
    folded = fold_operation(name, p, p - 2)
    counts = folded.circuit.count_ops()
    assert counts.get("ccx", 0) <= folded.literal_counts.get("ccx", 0)
    assert counts.get("cx", 0) + counts.get("ccx", 0) <= folded.literal_counts.get(
        "cx", 0
    ) + folded.literal_counts.get("ccx", 0)
    assert len(folded.qubits) <= folded.literal_qubits


def test_the_doubling_mod_3_halves_its_toffoli() -> None:
    folded = fold_operation("mod_double", 3)
    assert folded.literal_counts == {"x": 6, "cx": 30, "ccx": 12}
    assert folded.circuit.count_ops() == {"x": 10, "cx": 26, "ccx": 6}
    assert len(folded.qubits) == folded.literal_qubits == 8


def test_the_integer_adder_does_not_change() -> None:
    folded = fold_operation("add", 3)
    assert folded.circuit.count_ops() == folded.literal_counts == {"cx": 8, "ccx": 4}
    assert len(folded.qubits) == 5


# --- Cadenas de referencia y circuito de QPU --------------------------------------------------


def test_outcomes_of_the_doubling_mod_3() -> None:
    folded = fold_operation("mod_double", 3)
    # x se reetiqueta: el registro final es (2, 0, 1) y 2·1 = 2 no cambia ningún bit.
    assert folded.final == {"x": (2, 0, 1)}
    one = piece_outcomes(folded, {"x": 1})
    assert one.expected == one.identity == "10000000"
    assert one.nulls == {"relaxation": "00000000"}
    two = piece_outcomes(folded, {"x": 2})
    assert (two.expected, two.identity) == ("00100000", "01000000")
    assert set(two.nulls) == {"identity", "relaxation"}
    assert two.result == (2, 0, 1)
    assert two.ancillas == (3, 4, 5, 6, 7)
    assert piece_outcomes(folded, {"x": 0}).nulls == {}


@pytest.mark.parametrize(("name", "p"), [("mod_double", 3), ("mod_double", 7), ("add", 3)])
def test_the_circuit_computes_the_expected_outcome(name: OperationName, p: int) -> None:
    folded = fold_operation(name, p)
    n = p.bit_length()
    keys = list(folded.initial)
    for values in itertools.product(range(p if name != "add" else 1 << n), repeat=len(keys)):
        inputs = dict(zip(keys, values, strict=True))
        circuit = piece_circuit(folded, inputs, name="piece")
        state = _simulate([(op.gate, op.qubits) for op in circuit.operations], 0)
        bits = "".join(str((state >> i) & 1) for i in range(circuit.num_qubits))
        outcomes = piece_outcomes(folded, inputs)
        assert bits == outcomes.expected, inputs
        assert circuit.num_clbits == circuit.num_qubits
        # La salida correcta coincide con la del simulador de la biblioteca.
        output = evaluate_operation(name, p, inputs)
        result_bits = "".join(bits[i] for i in outcomes.result)
        assert int(result_bits[::-1], 2) == output[RESULT[name]]


def test_outcomes_reject_bad_inputs() -> None:
    folded = fold_operation("mod_double", 3)
    with pytest.raises(ValueError, match="desconocidos"):
        piece_outcomes(folded, {"y": 1})
    with pytest.raises(ValueError, match="no cabe"):
        piece_outcomes(folded, {"x": 4})
    with pytest.raises(ValueError, match="no conserva"):
        folded.position(99)
