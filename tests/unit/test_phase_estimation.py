"""QFT inversa y estimación de fase (#89): circuitos, ángulos exactos y teoría."""

from __future__ import annotations

import cmath
import math
from fractions import Fraction

import numpy as np
import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from umbral.engines.ir import Circuit, CircuitBuilder, Measure, Operation
from umbral.engines.reference import statevector
from umbral.research.phase_estimation import (
    EXPERIMENT_ID,
    MAX_COUNTING_QUBITS,
    correct_outcomes,
    format_phase,
    ideal_distribution,
    inverse_operations,
    parse_phase,
    phase_angle,
    qft_circuit,
    qft_operations,
    qpe_circuit,
    success_probability,
)

PHASES = st.fractions(min_value=0, max_value=1, max_denominator=40).filter(lambda f: f < 1)


def _measured_distribution(circuit: Circuit) -> dict[str, float]:
    """Distribución de los bits medidos, del vector de estado de la referencia (big-endian)."""
    state = statevector(circuit)
    measures = [i for i in circuit.instructions if isinstance(i, Measure)]
    probabilities: dict[str, float] = {}
    for index, amplitude in enumerate(state):
        p = abs(amplitude) ** 2
        if p < 1e-15:
            continue
        bits = format(index, f"0{circuit.num_qubits}b")
        key = "".join(bits[m.qubit] for m in sorted(measures, key=lambda m: m.clbit))
        probabilities[key] = probabilities.get(key, 0.0) + p
    return probabilities


def _close(a: dict[str, float], b: dict[str, float], tol: float = 1e-10) -> bool:
    return all(abs(a.get(k, 0.0) - b.get(k, 0.0)) <= tol for k in set(a) | set(b))


# --- Ángulos y fases -----------------------------------------------------------------------


def test_phase_angle_is_reduced_to_minus_pi_pi_and_exact() -> None:
    assert phase_angle(Fraction(1, 4), 0) == pytest.approx(math.pi / 2)
    assert phase_angle(Fraction(3, 4), 0) == pytest.approx(-math.pi / 2)
    assert phase_angle(Fraction(1, 2), 0) == pytest.approx(math.pi)  # π, no -π
    assert phase_angle(Fraction(1, 4), 2) == 0.0  # 2π·1/4·4 = 2π: la identidad
    assert phase_angle(Fraction(1, 3), 1) == pytest.approx(-2 * math.pi / 3)
    assert phase_angle(Fraction(0), 5) == 0.0


@settings(max_examples=200, deadline=None)
@given(phase=PHASES, power=st.integers(min_value=0, max_value=12))
def test_phase_angle_matches_the_unreduced_rotation(phase: Fraction, power: int) -> None:
    angle = phase_angle(phase, power)
    assert -math.pi < angle <= math.pi
    exact = 2 * math.pi * float(phase) * 2**power
    assert cmath.exp(1j * angle) == pytest.approx(cmath.exp(1j * exact), abs=1e-9)


@pytest.mark.parametrize(
    ("args", "match"),
    [
        ((Fraction(1), 0), "Fraction en"),
        ((Fraction(-1, 3), 0), "Fraction en"),
        ((0.25, 0), "Fraction en"),
        ((Fraction(1, 3), -1), "potencia"),
    ],
)
def test_phase_angle_rejects_bad_input(args: tuple[object, int], match: str) -> None:
    with pytest.raises(ValueError, match=match):
        phase_angle(*args)  # pyright: ignore[reportArgumentType]


def test_phase_text_round_trip() -> None:
    for phase in (Fraction(0), Fraction(1, 3), Fraction(7, 16)):
        assert parse_phase(format_phase(phase)) == phase
    assert format_phase(Fraction(0)) == "0/1"
    for text in ("1/3/4", "x/3", "1", "-1/3", "3/2", "1/0"):
        with pytest.raises((ValueError, ZeroDivisionError)):
            parse_phase(text)


# --- QFT -----------------------------------------------------------------------------------


@pytest.mark.parametrize("n", [1, 2, 3, 4, 5])
def test_qft_operations_without_swaps_put_the_phases_of_shor(n: int) -> None:
    """La QFT de :mod:`umbral.research.shor`: el qubit k del registro acaba con 2πb/2^(k+1)."""
    for b in range(2**n):
        builder = CircuitBuilder(n)
        register = tuple(reversed(range(n)))  # el qubit k del registro es el n-1-k de la IR
        for k in range(n):
            if b >> k & 1:
                builder.x(register[k])
        for op in qft_operations(register):
            builder.gate(op.gate, *op.qubits, params=op.params)
        state = statevector(builder.build())
        expected = np.array([1.0])
        for qubit in range(n):  # qubit 0 de la IR = el más significativo
            k = n - 1 - qubit
            local = np.array([1, cmath.exp(2j * math.pi * b / 2 ** (k + 1))]) / math.sqrt(2)
            expected = np.kron(expected, local)
        assert np.allclose(state, expected, atol=1e-12)


def test_inverse_operations_undo_the_sequence_and_reject_unknown_gates() -> None:
    ops = qft_operations((0, 1, 2))
    inverse = inverse_operations(ops)
    assert [op.gate for op in inverse] == [op.gate for op in reversed(ops)]
    for a, b in zip(inverse, reversed(ops), strict=True):
        assert a.qubits == b.qubits
        assert a.params == tuple(-p for p in b.params)
    with pytest.raises(ValueError, match="sin inversa definida para rx"):
        inverse_operations([Operation("rx", (0,), (0.3,))])


@pytest.mark.parametrize("n", [1, 2, 3, 4])
def test_qft_circuit_measures_its_input(n: int) -> None:
    for x in range(2**n):
        circuit = qft_circuit(n, x)
        assert circuit.name == f"qft_n{n}_x{x}"
        assert circuit.num_qubits == circuit.num_clbits == n
        assert _close(_measured_distribution(circuit), {format(x, f"0{n}b"): 1.0})


def test_qft_circuit_gates() -> None:
    circuit = qft_circuit(4, 5)
    gates = [op.gate for op in circuit.operations]
    assert gates.count("cp") == 6  # n(n-1)/2, todas en la QFT inversa
    assert gates.count("h") == 8
    assert set(gates) == {"h", "p", "cp"}
    assert "p" not in [op.gate for op in qft_circuit(3, 0).operations]  # x = 0: sin fases


@pytest.mark.parametrize(("n", "x"), [(0, 0), (MAX_COUNTING_QUBITS + 1, 0), (2, 4), (2, -1)])
def test_qft_circuit_rejects_bad_sizes(n: int, x: int) -> None:
    with pytest.raises(ValueError, match=r"admite entre|x debe"):
        qft_circuit(n, x)


# --- QPE -----------------------------------------------------------------------------------


@pytest.mark.parametrize("t", [1, 2, 3, 4])
@pytest.mark.parametrize(
    "phase", [Fraction(0), Fraction(1, 4), Fraction(1, 3), Fraction(5, 7), Fraction(9, 16)]
)
def test_qpe_circuit_matches_the_closed_form(t: int, phase: Fraction) -> None:
    circuit = qpe_circuit(t, phase)
    assert circuit.num_qubits == t + 1
    assert circuit.num_clbits == t
    assert _close(_measured_distribution(circuit), ideal_distribution(t, phase))


def test_qpe_circuit_structure() -> None:
    circuit = qpe_circuit(4, Fraction(7, 16))
    assert circuit.name == "qpe_t4_phi7_16"
    controlled = [op for op in circuit.operations if op.gate == "cp" and op.qubits[1] == 4]
    assert [op.qubits[0] for op in controlled] == [0, 1, 2, 3]  # el qubit j controla U^(2^j)
    assert all(op.params[0] for op in controlled)  # numerador impar: ninguna es la identidad
    assert {m.qubit for m in circuit.instructions if isinstance(m, Measure)} == {0, 1, 2, 3}
    # Con φ = 1/4 y t = 3, U^4 es la identidad y se omite.
    trivial = qpe_circuit(3, Fraction(1, 4))
    targets = [op for op in trivial.operations if op.gate == "cp" and op.qubits[1] == 3]
    assert len(targets) == 2


@pytest.mark.parametrize(
    ("t", "phase"), [(0, Fraction(1, 3)), (2, Fraction(1)), (2, Fraction(-1, 2)), (True, 0)]
)
def test_qpe_circuit_rejects_bad_input(t: int, phase: Fraction) -> None:
    with pytest.raises(ValueError, match=r"admite entre|Fraction en"):
        qpe_circuit(t, phase)


# --- Teoría --------------------------------------------------------------------------------


def _brute_force(t: int, phase: Fraction) -> dict[str, float]:
    q = 2**t
    out: dict[str, float] = {}
    for y in range(q):
        amplitude = sum(cmath.exp(2j * math.pi * k * (float(phase) - y / q)) for k in range(q))
        p = abs(amplitude / q) ** 2
        if p > 1e-15:
            out[format(y, f"0{t}b")] = p
    return out


@settings(max_examples=100, deadline=None)
@given(t=st.integers(min_value=1, max_value=6), phase=PHASES)
def test_closed_form_matches_the_sum_and_normalises(t: int, phase: Fraction) -> None:
    ideal = ideal_distribution(t, phase)
    assert math.fsum(ideal.values()) == pytest.approx(1.0, abs=1e-12)
    assert _close(ideal, _brute_force(t, phase))


def test_exact_phases_give_one_outcome() -> None:
    assert ideal_distribution(3, Fraction(5, 8)) == {"101": 1.0}
    assert ideal_distribution(2, Fraction(0)) == {"00": 1.0}
    assert correct_outcomes(3, Fraction(5, 8)) == {"101"}
    assert success_probability(3, Fraction(5, 8)) == 1.0


def test_inexact_phases_have_the_two_nearest_estimates_correct() -> None:
    assert correct_outcomes(2, Fraction(1, 3)) == {"01", "10"}
    assert correct_outcomes(4, Fraction(2, 3)) == {"1010", "1011"}
    assert correct_outcomes(3, Fraction(31, 32)) == {"111", "000"}  # distancia circular
    ideal = ideal_distribution(2, Fraction(1, 3))
    assert ideal["01"] == pytest.approx(0.75 / (16 * math.sin(math.pi / 12) ** 2))
    assert ideal["00"] == pytest.approx(1 / 16)


@settings(max_examples=200, deadline=None)
@given(t=st.integers(min_value=1, max_value=8), phase=PHASES)
def test_two_nearest_estimates_reach_eight_over_pi_squared(t: int, phase: Fraction) -> None:
    """Cleve et al. (1998): las dos estimaciones más cercanas suman al menos 8/π²."""
    correct = correct_outcomes(t, phase)
    assert 1 <= len(correct) <= 2
    assert success_probability(t, phase) >= 8 / math.pi**2 - 1e-12


def test_experiment_id() -> None:
    assert EXPERIMENT_ID == "qft_qpe.v1"
