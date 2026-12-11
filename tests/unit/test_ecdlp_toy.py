"""ECDLP de juguete (#41): curvas, ley de grupo, baselines clásicos, suma de puntos reversible,
circuito de Shor, teoría, criterio, recursos e informe de escalado."""

from __future__ import annotations

import dataclasses
import math
from pathlib import Path

import jsonschema
import numpy as np
import pytest

from umbral.core.contracts import EngineOutput, Experiment
from umbral.engines.ir import Operation
from umbral.engines.reference import statevector
from umbral.research.ecdlp_toy import (
    CONSTRUCTION,
    EXPERIMENT_ID,
    MAX_CIRCUIT_PRIME,
    MAX_EXPONENT_QUBITS,
    MAX_FIELD_PRIME,
    EcdlpInstance,
    EcdlpToyExperiment,
    EllipticCurve,
    Point,
    PointEncoding,
    arithmetic_estimate,
    decode_point,
    ecdlp_brute_force,
    ecdlp_bsgs,
    ecdlp_circuit,
    ecdlp_pollard_rho,
    encode_point,
    ideal_distribution,
    label_qubits,
    load_cases,
    point_addition_circuit,
    point_addition_operations,
    recover_logarithm,
    resource_scaling,
    resources,
    scaling_markdown,
    simulate_reversible,
    success_probability,
    success_test,
    successful_outcomes,
    synthetic_curve,
    synthetic_instance,
)

ROOT = Path(__file__).resolve().parents[2]

# y² = x³ + 2x + 2 sobre F_17, #E = 19, P = (5, 1): ejemplo 9.5 de Paar y Pelzl,
# *Understanding Cryptography* (Springer, 2010).
TEXTBOOK = EllipticCurve(17, 2, 2)
TEXTBOOK_MULTIPLES: list[Point] = [
    (5, 1), (6, 3), (10, 6), (3, 1), (9, 16), (16, 13), (0, 6), (13, 7), (7, 6), (7, 11),
    (13, 10), (0, 11), (16, 4), (9, 1), (3, 16), (10, 11), (6, 14), (5, 16), None,
]  # fmt: skip
# #E = 14 = 2·7: (0, 1) genera el subgrupo de orden 7 y (2, 0) es el punto de orden 2.
COFACTOR = EllipticCurve(11, 1, 1)
TWO_TORSION = (2, 0)

# --- Curvas y ley de grupo -----------------------------------------------------------------


def test_textbook_multiples_and_order() -> None:
    p = (5, 1)
    assert [TEXTBOOK.multiply(k, p) for k in range(1, 20)] == TEXTBOOK_MULTIPLES
    assert TEXTBOOK.cardinality() == 19 == len(TEXTBOOK.points())
    assert TEXTBOOK.point_order(p) == 19
    assert TEXTBOOK.multiply(-1, p) == TEXTBOOK.negate(p) == (5, 16)
    assert TEXTBOOK.multiply(0, p) is None
    assert TEXTBOOK.double(p) == (6, 3)
    assert TEXTBOOK.add(p, None) == p == TEXTBOOK.add(None, p)
    assert TEXTBOOK.add(p, (5, 16)) is None
    assert TEXTBOOK.negate(None) is None
    assert TEXTBOOK.field_bits == 5
    assert TEXTBOOK.name == "E17_a2_b2"


def test_points_of_a_curve_with_cofactor() -> None:
    points = COFACTOR.points()
    assert points[0] is None
    assert len(points) == COFACTOR.cardinality() == 14
    assert list(points[1:]) == sorted(p for p in points if p is not None)
    assert all(COFACTOR.contains(p) for p in points)
    assert COFACTOR.point_order((0, 1)) == 7
    assert [p for p in points if p is not None and p[1] == 0] == [TWO_TORSION]
    assert COFACTOR.point_order(TWO_TORSION) == 2
    assert COFACTOR.point_order(None) == 1


@pytest.mark.parametrize(
    ("args", "error"),
    [
        ((3, 1, 1), ValueError),  # p < 5
        ((15, 1, 1), ValueError),  # no primo
        ((MAX_FIELD_PRIME + 2, 1, 1), ValueError),
        ((7, 7, 1), ValueError),  # a fuera de [0, p)
        ((7, 1, -1), ValueError),
        ((7, 0, 0), ValueError),  # singular
        ((7, 1, 2), ValueError),  # 4 + 27·4 = 112 = 16·7: singular
        ((7, True, 1), TypeError),
        ((7.0, 1, 1), TypeError),
    ],
)
def test_curve_rejects_invalid_input(args: tuple[object, ...], error: type) -> None:
    with pytest.raises(error):
        EllipticCurve(*args)  # type: ignore[arg-type]


def test_group_law_rejects_points_off_the_curve() -> None:
    with pytest.raises(ValueError, match="no es un punto"):
        TEXTBOOK.add((5, 2), (5, 1))
    with pytest.raises(ValueError, match="no es un punto"):
        TEXTBOOK.multiply(2, (17, 1))
    with pytest.raises(ValueError, match="no anula"):
        TEXTBOOK.point_order((5, 1), 18)
    with pytest.raises(TypeError):
        TEXTBOOK.multiply(2.0, (5, 1))  # type: ignore[arg-type]


def test_synthetic_curve_is_deterministic_and_of_prime_order() -> None:
    curve, generator = synthetic_curve(61, 41)
    assert (curve, generator) == synthetic_curve(61, 41)
    assert curve.b != 0
    order = curve.cardinality()
    assert order >= 3
    assert all(order % d for d in range(2, math.isqrt(order) + 1))
    assert curve.point_order(generator) == order
    assert synthetic_curve(61, 42) != (curve, generator)


@pytest.mark.parametrize(
    ("args", "error"),
    [
        ((4, 1), ValueError),
        ((65537, 1), ValueError),
        ((7, -1), ValueError),
        ((7, 2**64), ValueError),
    ],
)
def test_synthetic_curve_rejects_invalid_input(args: tuple[int, int], error: type) -> None:
    with pytest.raises(error):
        synthetic_curve(*args)


# --- Baselines clásicos --------------------------------------------------------------------


def test_classical_solvers_on_known_values() -> None:
    p = (5, 1)
    for k, q in enumerate(TEXTBOOK_MULTIPLES[:-1], start=1):
        assert ecdlp_brute_force(TEXTBOOK, p, q).logarithm == k
        assert ecdlp_bsgs(TEXTBOOK, p, q).logarithm == k
        assert ecdlp_pollard_rho(TEXTBOOK, p, q, seed=k).logarithm == k
    assert ecdlp_brute_force(TEXTBOOK, p, None) == ecdlp_pollard_rho(TEXTBOOK, p, None, 1)
    assert ecdlp_brute_force(TEXTBOOK, p, None).logarithm == 0
    assert ecdlp_bsgs(TEXTBOOK, p, None).logarithm == 0


def test_classical_solvers_count_group_operations() -> None:
    p, q = (5, 1), (16, 4)  # 13·P
    assert ecdlp_brute_force(TEXTBOOK, p, q).group_operations == 13
    # m = ⌈√19⌉ = 5 pasos de bebé y 13 = 2·5 + 3: dos pasos de gigante.
    assert ecdlp_bsgs(TEXTBOOK, p, q).group_operations == 5 + 2
    rho = ecdlp_pollard_rho(TEXTBOOK, p, q, seed=3)
    assert rho.group_operations > 0
    assert rho.group_operations % 3 == 0


def test_classical_solvers_outside_the_subgroup() -> None:
    p = (0, 1)
    assert ecdlp_brute_force(COFACTOR, p, TWO_TORSION).logarithm is None
    assert ecdlp_bsgs(COFACTOR, p, TWO_TORSION).logarithm is None
    assert ecdlp_pollard_rho(COFACTOR, p, TWO_TORSION, 1).logarithm is None
    inside = COFACTOR.multiply(5, p)
    assert ecdlp_pollard_rho(COFACTOR, p, inside, 1, order=7).logarithm == 5
    assert ecdlp_bsgs(COFACTOR, p, inside, order=7).logarithm == 5


def test_pollard_rho_with_composite_order() -> None:
    curve, p = EllipticCurve(13, 4, 3), (0, 4)  # orden 16
    assert curve.point_order(p) == 16
    for k in range(16):
        assert ecdlp_pollard_rho(curve, p, curve.multiply(k, p), seed=k).logarithm == k


@pytest.mark.parametrize("solver", [ecdlp_brute_force, ecdlp_bsgs])
def test_classical_solvers_reject_invalid_input(solver: object) -> None:
    solve = solver  # type: ignore[assignment]
    with pytest.raises(ValueError, match="infinito"):
        solve(TEXTBOOK, None, (5, 1))  # type: ignore[operator]
    with pytest.raises(ValueError, match="no es un punto"):
        solve(TEXTBOOK, (5, 1), (5, 2))  # type: ignore[operator]
    with pytest.raises(TypeError, match="EllipticCurve"):
        solve("E17", (5, 1), (5, 1))  # type: ignore[operator]


def test_pollard_rho_rejects_invalid_seed() -> None:
    with pytest.raises(ValueError, match="semilla"):
        ecdlp_pollard_rho(TEXTBOOK, (5, 1), (6, 3), seed=-1)


# --- Instancia -----------------------------------------------------------------------------


def _instance() -> EcdlpInstance:
    return EcdlpInstance(EllipticCurve(5, 3, 2), (1, 1), (2, 1), 3)


def test_instance_sizes_and_registers() -> None:
    inst = _instance()
    assert inst.field_bits == 3
    assert inst.num_qubits == 2 * 3 + 2 * 3
    assert inst.order == 5
    assert inst.logarithm == 2
    assert inst.exponent_registers == ((0, 1, 2), (3, 4, 5))
    assert inst.point_register == (6, 7, 8, 9, 10, 11)
    assert inst.name == "ecdlp_p5_a3_b2_P1_1_Q2_1_t3"


@pytest.mark.parametrize(
    ("args", "error", "match"),
    [
        ((EllipticCurve(67, 2, 2), (5, 1), (5, 1), 2), ValueError, "p ≤"),
        ((EllipticCurve(7, 1, 0), (0, 0), (0, 0), 2), ValueError, "b ≠ 0"),
        ((EllipticCurve(5, 3, 2), (1, 2), (2, 1), 2), ValueError, "no está"),
        ((EllipticCurve(5, 3, 2), (1, 1), None, 2), TypeError, "afín"),
        ((EllipticCurve(5, 3, 2), (1, 1), (2, 1, 0), 2), TypeError, "afín"),
        ((EllipticCurve(5, 3, 2), (1, 1), (2, 1), 0), ValueError, "exponent_qubits"),
        ((EllipticCurve(5, 3, 2), (1, 1), (2, 1), MAX_EXPONENT_QUBITS + 1), ValueError, "expo"),
        ((COFACTOR, (0, 1), TWO_TORSION, 2), ValueError, "no pertenece"),
        (("E5", (1, 1), (2, 1), 2), TypeError, "EllipticCurve"),
    ],
)
def test_instance_rejects_invalid_input(args: tuple[object, ...], error: type, match: str) -> None:
    with pytest.raises(error, match=match):
        EcdlpInstance(*args)  # type: ignore[arg-type]


def test_params_round_trip_and_errors() -> None:
    inst = _instance()
    params = inst.to_params()
    assert params == {"p": 5, "a": 3, "b": 2, "gx": 1, "gy": 1, "qx": 2, "qy": 1,
                      "exponent_qubits": 3, "encoding": "coordinates"}  # fmt: skip
    assert EcdlpInstance.from_params(params) == inst
    # Sin «encoding», coordenadas (los parámetros de antes de #91 siguen valiendo).
    assert EcdlpInstance.from_params({k: v for k, v in params.items() if k != "encoding"}) == inst
    labels = dataclasses.replace(inst, encoding="labels")
    assert EcdlpInstance.from_params(labels.to_params()) == labels
    with pytest.raises(ValueError, match="parámetros enteros"):
        EcdlpInstance.from_params({**params, "qx": "2"})
    with pytest.raises(ValueError, match="codificación 'bits' no admitida"):
        EcdlpInstance.from_params({**params, "encoding": "bits"})


def test_synthetic_instance_is_deterministic_and_hides_nothing() -> None:
    curve = EllipticCurve(7, 0, 3)
    inst = synthetic_instance(curve, (1, 2), 4, 41)
    assert inst == synthetic_instance(curve, (1, 2), 4, 41)
    assert inst.logarithm == 11
    assert curve.multiply(inst.logarithm, inst.generator) == inst.target
    assert "k" not in inst.to_params()
    assert {synthetic_instance(curve, (1, 2), 4, s).logarithm for s in range(40)} == set(
        range(1, 13)
    )
    # Con r = 2 el único k posible es 1.
    assert synthetic_instance(COFACTOR, TWO_TORSION, 1, 7).logarithm == 1


def test_synthetic_instance_rejects_invalid_input() -> None:
    with pytest.raises(ValueError, match="semilla"):
        synthetic_instance(EllipticCurve(7, 0, 3), (1, 2), 4, 2**64)
    with pytest.raises(TypeError, match="EllipticCurve"):
        synthetic_instance("E7", (1, 2), 4, 1)  # type: ignore[arg-type]


# --- Codificación y suma de puntos reversible ----------------------------------------------


def test_encoding_round_trip() -> None:
    curve = EllipticCurve(5, 3, 2)
    assert encode_point(curve, None) == 0
    assert encode_point(curve, (1, 1)) == 1 | 1 << 3
    for point in curve.points():
        assert decode_point(curve, encode_point(curve, point)) == point
    with pytest.raises(ValueError, match="no codifica"):
        decode_point(curve, 1)
    with pytest.raises(ValueError, match="no cabe"):
        decode_point(curve, 1 << 6)
    with pytest.raises(ValueError, match="b ≠ 0"):
        encode_point(EllipticCurve(7, 1, 0), (0, 0))


def test_label_encoding_round_trip() -> None:
    """Etiqueta = posición en points(): el infinito es 0 y los afines siguen ordenados."""
    curve = EllipticCurve(5, 1, 2)  # #E = 4: O, (1, 2), (1, 3), (4, 0)
    assert label_qubits(curve) == 2
    assert [encode_point(curve, pt, encoding="labels") for pt in curve.points()] == [0, 1, 2, 3]
    # La etiqueta no es k: P = (1, 2), 2P = (4, 0) y 3P = (1, 3) llevan 1, 3 y 2.
    multiples = [curve.multiply(k, (1, 2)) for k in (1, 2, 3)]
    assert [encode_point(curve, point, encoding="labels") for point in multiples] == [1, 3, 2]
    for point in curve.points():
        assert (
            decode_point(curve, encode_point(curve, point, encoding="labels"), encoding="labels")
            == point
        )
    with pytest.raises(ValueError, match="no es la etiqueta"):
        decode_point(curve, 4, encoding="labels")
    with pytest.raises(ValueError, match="codificación 'bits'"):
        encode_point(curve, None, encoding="bits")  # type: ignore[arg-type]
    # Con etiquetas b = 0 vale: el infinito no se confunde con (0, 0).
    flat = EllipticCurve(7, 1, 0)
    assert encode_point(flat, (0, 0), encoding="labels") == 1
    assert [label_qubits(EllipticCurve(5, a, b)) for a, b in ((4, 2), (1, 2), (3, 2))] == [2, 2, 3]
    assert label_qubits(EllipticCurve(7, 0, 3)) == 4  # #E = 13


def _check_addition(
    curve: EllipticCurve, addend: Point, encoding: PointEncoding = "coordinates"
) -> None:
    size = 2 * curve.field_bits if encoding == "coordinates" else label_qubits(curve)
    register = tuple(range(1, size + 1))
    ops = point_addition_operations(curve, addend, 0, register, encoding=encoding)
    valid = {encode_point(curve, point, encoding=encoding): point for point in curve.points()}
    for value in range(1 << size):
        for control in (0, 1):
            out = simulate_reversible(ops, control | value << 1)
            assert out & 1 == control
            image = out >> 1
            if control and value in valid:
                expected = curve.add(valid[value], addend)
                assert image == encode_point(curve, expected, encoding=encoding)
            else:
                assert image == value


@pytest.mark.parametrize(
    ("curve", "addends"),
    [
        (EllipticCurve(5, 1, 2), [(1, 2), (4, 0), None]),
        (EllipticCurve(5, 3, 2), [(1, 1), (2, 1)]),
        (COFACTOR, [(0, 1), TWO_TORSION]),
        (EllipticCurve(13, 4, 3), [(0, 4), (3, 4)]),
    ],
)
def test_point_addition_is_generic(curve: EllipticCurve, addends: list[Point]) -> None:
    """Para toda codificación del registro: con control 1, R ↦ R + A si R es un punto y fija
    las que no lo son; con control 0, la identidad. Igual con etiquetas."""
    for addend in addends:
        _check_addition(curve, addend)
        _check_addition(curve, addend, "labels")


def test_label_addition_is_much_shorter() -> None:
    """Misma tabla sobre ⌈log₂ #E⌉ qubits: con #E = 5, mcx de 3 controles en vez de 6."""
    curve = EllipticCurve(5, 3, 2)
    ops = point_addition_operations(curve, (1, 1), 0, (1, 2, 3), encoding="labels")
    mcx = [op for op in ops if op.gate == "mcx"]
    assert len(mcx) == 4  # un ciclo de longitud 5
    assert all(len(op.qubits) == 4 for op in mcx)
    flat = EllipticCurve(7, 1, 0)
    register = tuple(range(1, label_qubits(flat) + 1))
    _check_addition(flat, (0, 0), "labels")
    with pytest.raises(ValueError, match="b ≠ 0"):
        point_addition_operations(flat, (0, 0), 0, tuple(range(1, 7)))
    with pytest.raises(ValueError, match="registro"):
        point_addition_operations(flat, (0, 0), 0, register[:-1], encoding="labels")


def test_point_addition_uses_only_classical_gates() -> None:
    curve = EllipticCurve(7, 0, 3)
    ops = point_addition_operations(curve, (1, 2), 0, tuple(range(1, 7)))
    assert {op.gate for op in ops} <= {"x", "cx", "mcx"}
    # Una transposición por punto salvo uno (ciclo de longitud 13): un mcx de 6 controles cada una.
    mcx = [op for op in ops if op.gate == "mcx"]
    assert len(mcx) == 12
    assert all(len(op.qubits) == 7 and op.qubits[0] == 0 for op in mcx)
    assert point_addition_operations(curve, None, 0, tuple(range(1, 7))) == []


def test_point_addition_rejects_invalid_registers() -> None:
    curve = EllipticCurve(5, 3, 2)
    with pytest.raises(ValueError, match="registro"):
        point_addition_operations(curve, (1, 1), 0, (1, 2, 3))
    with pytest.raises(ValueError, match="registro"):
        point_addition_operations(curve, (1, 1), 1, (1, 2, 3, 4, 5, 6))
    with pytest.raises(ValueError, match="no es un punto"):
        point_addition_operations(curve, (1, 2), 0, (1, 2, 3, 4, 5, 6))


def _basis_output(circuit_qubits: int, state: np.ndarray) -> list[int]:
    index = int(np.argmax(np.abs(state)))
    assert math.isclose(abs(state[index]), 1.0, abs_tol=1e-9)
    return [(index >> (circuit_qubits - 1 - j)) & 1 for j in range(circuit_qubits)]


@pytest.mark.parametrize("control", [True, False])
def test_point_addition_circuit_in_the_engine(control: bool) -> None:
    curve = EllipticCurve(5, 3, 2)
    for point in curve.points():
        circuit = point_addition_circuit(curve, (1, 1), point, control=control)
        bits = _basis_output(circuit.num_qubits, statevector(circuit))
        assert bits[0] == int(control)
        value = sum(bits[1 + i] << i for i in range(6))
        expected = curve.add(point, (1, 1)) if control else point
        assert decode_point(curve, value) == expected


def test_point_addition_circuit_with_labels() -> None:
    curve = EllipticCurve(5, 3, 2)
    for point in curve.points():
        circuit = point_addition_circuit(curve, (1, 1), point, encoding="labels")
        assert circuit.num_qubits == 4
        assert circuit.name == "ecadd_E5_a3_b2_labels"
        bits = _basis_output(circuit.num_qubits, statevector(circuit))
        value = sum(bits[1 + i] << i for i in range(3))
        assert decode_point(curve, value, encoding="labels") == curve.add(point, (1, 1))


def test_point_addition_circuit_rejects_large_primes() -> None:
    with pytest.raises(ValueError, match="p ≤"):
        point_addition_circuit(EllipticCurve(67, 2, 2), None, None)


def test_simulate_reversible() -> None:
    ops = [Operation("x", (0,)), Operation("swap", (0, 2)), Operation("ccx", (2, 1, 0))]
    assert simulate_reversible(ops, 0b000) == 0b100
    assert simulate_reversible(ops, 0b010) == 0b111
    assert simulate_reversible([Operation("swap", (0, 1))], 0b11) == 0b11
    with pytest.raises(ValueError, match="no clásica"):
        simulate_reversible([Operation("h", (0,))], 0)


# --- Circuito de Shor ----------------------------------------------------------------------


def test_circuit_structure() -> None:
    inst = _instance()
    circuit = ecdlp_circuit(inst)
    ops = circuit.count_ops()
    assert circuit.num_qubits == inst.num_qubits
    assert circuit.num_clbits == 6
    assert circuit.name == inst.name
    assert set(ops) <= {"h", "x", "cx", "mcx", "cp", "measure"}
    assert ops["measure"] == 6
    assert CONSTRUCTION == "table"
    # Depende solo de la curva, P, Q y t.
    assert ecdlp_circuit(EcdlpInstance.from_params(inst.to_params())) == circuit


def test_point_register_holds_a_p_plus_b_q() -> None:
    """Las sumas controladas llevan |a⟩|b⟩|O⟩ a |a⟩|b⟩|aP + bQ⟩ para todo a y b."""
    inst = EcdlpInstance(EllipticCurve(7, 0, 3), (1, 2), (6, 4), 3)
    arithmetic = [op for op in ecdlp_circuit(inst).operations if op.gate in {"x", "cx", "mcx"}]
    t = inst.exponent_qubits
    for a in range(2**t):
        for b in range(2**t):
            out = simulate_reversible(arithmetic, a | b << t)
            assert out & (2 ** (2 * t) - 1) == a | b << t
            expected = inst.curve.add(
                inst.curve.multiply(a, inst.generator), inst.curve.multiply(b, inst.target)
            )
            assert decode_point(inst.curve, out >> 2 * t) == expected


def _marginal(inst: EcdlpInstance) -> dict[str, float]:
    state = statevector(ecdlp_circuit(inst))
    probabilities = np.abs(state) ** 2
    q, width = inst.num_qubits, 2 * inst.exponent_qubits
    out: dict[str, float] = {}
    for index in np.flatnonzero(probabilities > 1e-15):
        label = "".join(str((int(index) >> (q - 1 - j)) & 1) for j in range(width))
        out[label] = out.get(label, 0.0) + float(probabilities[index])
    return out


def test_label_instance_layout() -> None:
    inst = EcdlpInstance(EllipticCurve(5, 3, 2), (1, 1), (2, 1), 2, "labels")
    assert inst.register_qubits == 3
    assert inst.num_qubits == 7
    assert inst.point_register == (4, 5, 6)
    assert inst.name == "ecdlp_p5_a3_b2_P1_1_Q2_1_t2_labels"
    assert inst.logarithm == 2
    assert EcdlpInstance(EllipticCurve(5, 3, 2), (1, 1), (2, 1), 2).num_qubits == 10
    report = resources(inst)
    assert (report.encoding, report.point_qubits, report.max_controls) == ("labels", 3, 3)
    assert report.to_dict()["encoding"] == "labels"
    with pytest.raises(ValueError, match="codificación 'bits'"):
        EcdlpInstance(EllipticCurve(5, 3, 2), (1, 1), (2, 1), 2, "bits")  # type: ignore[arg-type]
    # Con etiquetas se admite b = 0.
    assert EcdlpInstance(EllipticCurve(7, 1, 0), (1, 3), (0, 0), 2, "labels").order == 4


def test_label_register_holds_a_p_plus_b_q() -> None:
    inst = EcdlpInstance(EllipticCurve(7, 0, 3), (1, 2), (6, 4), 3, "labels")
    arithmetic = [op for op in ecdlp_circuit(inst).operations if op.gate in {"x", "cx", "mcx"}]
    t = inst.exponent_qubits
    for a in range(2**t):
        for b in range(2**t):
            out = simulate_reversible(arithmetic, a | b << t)
            expected = inst.curve.add(
                inst.curve.multiply(a, inst.generator), inst.curve.multiply(b, inst.target)
            )
            assert decode_point(inst.curve, out >> 2 * t, encoding="labels") == expected


@pytest.mark.parametrize(
    "inst",
    [
        EcdlpInstance(EllipticCurve(5, 1, 2), (1, 2), (4, 0), 2, "labels"),
        EcdlpInstance(EllipticCurve(5, 3, 2), (1, 1), (2, 1), 3, "labels"),
        EcdlpInstance(EllipticCurve(5, 4, 2), (3, 1), (3, 4), 2, "labels"),
        EcdlpInstance(COFACTOR, (0, 1), (3, 3), 2, "labels"),
        EcdlpInstance(EllipticCurve(7, 1, 0), (1, 3), (0, 0), 2, "labels"),
    ],
    ids=lambda inst: inst.name,
)
def test_engine_reproduces_the_theory_with_labels(inst: EcdlpInstance) -> None:
    """La codificación cambia el registro de punto, no la distribución de los exponentes."""
    marginal = _marginal(inst)
    ideal = ideal_distribution(inst)
    for label in set(marginal) | set(ideal):
        assert math.isclose(marginal.get(label, 0.0), ideal.get(label, 0.0), abs_tol=1e-10)


@pytest.mark.parametrize(
    "inst",
    [
        EcdlpInstance(EllipticCurve(5, 1, 2), (1, 2), (4, 0), 2),
        EcdlpInstance(EllipticCurve(5, 3, 2), (1, 1), (2, 1), 3),
        EcdlpInstance(COFACTOR, (0, 1), (3, 3), 2),
    ],
    ids=lambda inst: inst.name,
)
def test_engine_reproduces_the_theory(inst: EcdlpInstance) -> None:
    marginal = _marginal(inst)
    ideal = ideal_distribution(inst)
    assert math.isclose(sum(ideal.values()), 1.0, abs_tol=1e-12)
    for label in set(marginal) | set(ideal):
        assert math.isclose(marginal.get(label, 0.0), ideal.get(label, 0.0), abs_tol=1e-10)


# --- Teoría y posprocesado -----------------------------------------------------------------


def test_order_equal_to_register_gives_exact_peaks() -> None:
    """#E = r = Q = 4: solo salen los (c, k·c mod 4), y P(éxito) = φ(4)/4 = 1/2."""
    inst = EcdlpInstance(EllipticCurve(5, 1, 2), (1, 2), (4, 0), 2)
    ideal = ideal_distribution(inst)
    assert len(ideal) == 4
    for label, prob in ideal.items():
        c, d = int(label[:2], 2), int(label[2:], 2)
        assert d == inst.logarithm * c % 4
        assert math.isclose(prob, 0.25)
    assert math.isclose(success_probability(inst), 0.5)


def test_recover_logarithm() -> None:
    inst = EcdlpInstance(EllipticCurve(13, 4, 3), (0, 4), (3, 4), 4)  # r = 16 = Q, k = 13
    assert inst.logarithm == 13
    assert recover_logarithm(inst, 1, 13) == 13
    assert recover_logarithm(inst, 3, 39 % 16) == 13
    assert recover_logarithm(inst, 2, 10) is None  # mcd(2, 16) > 1
    assert recover_logarithm(inst, 1, 12) is None  # 12·P ≠ Q
    with pytest.raises(ValueError, match=r"\[0, 16\)"):
        recover_logarithm(inst, 16, 0)


def test_successful_outcomes_are_the_verified_ones() -> None:
    """Las cadenas aceptadas no dependen de k (se verifica k̂·P = Q) y suman P(éxito)."""
    for inst in (
        _instance(),
        EcdlpInstance(EllipticCurve(5, 1, 2), (1, 2), (1, 3), 2, "labels"),
        EcdlpInstance(COFACTOR, (0, 1), (3, 3), 2),
    ):
        t = inst.exponent_qubits
        accepted = successful_outcomes(inst)
        everything = (format(v, f"0{2 * t}b") for v in range(4**t))
        expected = {o for o in everything if recover_logarithm(inst, int(o[:t], 2), int(o[t:], 2))}
        assert accepted == expected
        ideal = ideal_distribution(inst)
        assert math.isclose(sum(ideal.get(o, 0.0) for o in accepted), success_probability(inst))
    r4 = successful_outcomes(EcdlpInstance(EllipticCurve(5, 1, 2), (1, 2), (1, 2), 2, "labels"))
    assert r4 == {"0101", "1111"}  # c impar y d = c·k mod 4: 2 de 16, el azar es 1/8


def test_success_test_and_errors() -> None:
    inst = _instance()
    p = success_probability(inst)
    good = {o: round(prob * 4096) for o, prob in ideal_distribution(inst).items()}
    test = success_test(inst, good)
    assert test.consistent
    assert math.isclose(test.theoretical, p)
    assert not success_test(inst, {"000000": 4096}).consistent
    with pytest.raises(ValueError, match="sin disparos"):
        success_test(inst, {})
    with pytest.raises(ValueError, match="6 bits"):
        success_test(inst, {"0000": 1})
    with pytest.raises(ValueError, match="6 bits"):
        success_test(inst, {"00000x": 1})


# --- Recursos e informe de escalado --------------------------------------------------------


def test_resources_report() -> None:
    inst = _instance()
    report = resources(inst)
    assert report.construction == "table"
    assert report.num_qubits == 12
    assert report.exponent_qubits == 6
    assert report.point_qubits == 6
    assert report.max_controls == 6
    assert report.vchain_ancillas == 4
    mcx = report.gate_counts["mcx"]
    assert mcx == 24  # (r - 1) transposiciones por cada una de las 6 sumas con A ≠ O
    assert report.toffoli_equivalent == mcx * (2 * 6 - 3)
    assert report.total_gates == sum(report.gate_counts.values()) - 6
    data = report.to_dict()
    assert data["construction"] == "table"
    assert data["vchain_ancillas"] == 4
    assert resources(inst, ecdlp_circuit(inst)) == report


def test_arithmetic_estimate() -> None:
    estimate = arithmetic_estimate(256)
    assert estimate.qubits == 2330
    assert math.isclose(estimate.toffoli, 448 * 256**3 * 8 + 4090 * 256**3)
    assert arithmetic_estimate(3).qubits == 9 * 3 + 2 * 2 + 10
    with pytest.raises(ValueError, match="field_bits"):
        arithmetic_estimate(1)


def test_resource_scaling_rows_are_consistent() -> None:
    rows = resource_scaling(range(3, 7), seed=41, rho_runs=4)
    assert [row.field_bits for row in rows] == [3, 4, 5, 6]
    for row in rows:
        assert row.prime < 2**row.field_bits <= 2 * row.prime
        assert row.order == row.curve.cardinality()
        assert row.table_qubits == 2 * (row.field_bits + 1) + 2 * row.field_bits
        # Curva de orden primo: r - 1 transposiciones en cada una de las 2(n + 1) sumas.
        assert row.table_mcx == 2 * (row.field_bits + 1) * (row.order - 1)
        assert row.table_toffoli_equivalent == row.table_mcx * (4 * row.field_bits - 3)
        assert row.rho_expected == math.sqrt(math.pi * row.order / 2)
    with pytest.raises(ValueError, match="entre 3 y 16"):
        resource_scaling([2], seed=41)
    with pytest.raises(ValueError, match="rho_runs"):
        resource_scaling([3], seed=41, rho_runs=0)


def test_scaling_table_in_the_docs_is_reproducible() -> None:
    """La tabla de escalado de la documentación es la salida de :func:`resource_scaling`."""
    table = scaling_markdown(resource_scaling(range(3, 17), seed=41))
    doc = (ROOT / "docs" / "research" / "ecdlp-toy.md").read_text(encoding="utf-8")
    assert table in doc


# --- Casos en TOML -------------------------------------------------------------------------


def test_load_cases() -> None:
    cases = load_cases((ROOT / "experiments" / "ecdlp_toy.toml").read_text(encoding="utf-8"))
    assert len(cases) == 9
    for case in cases:
        assert case.instance.curve.prime <= MAX_CIRCUIT_PRIME
        assert case.instance.num_qubits <= 20
        assert case.shots == 4096
        assert case.instance.curve.multiply(case.instance.logarithm, case.instance.generator) == (
            case.instance.target
        )
    assert cases[0].engines == ("reference", "aer", "qsim")
    assert [case.instance.encoding for case in cases].count("labels") == 2
    minimal = load_cases(
        '[experiment]\nid = "ecdlp_toy.v1"\n[[case]]\np = 5\na = 3\nb = 2\ngx = 1\ngy = 1\n'
        "seed = 1\nexponent_qubits = 2\nshots = 10\n"
    )
    assert minimal[0].engines == ("reference",)


_CASE = "p = 5\na = 3\nb = 2\ngx = 1\ngy = 1\nseed = 1\nexponent_qubits = 2\n"


@pytest.mark.parametrize(
    ("text", "match"),
    [
        ('[experiment]\nid = "otro"\n', "ecdlp_toy.v1"),
        ('[experiment]\nid = "ecdlp_toy.v1"\n', "ningún"),
        ('case = [1]\n[experiment]\nid = "ecdlp_toy.v1"\n', "no es una tabla"),
        (f'[experiment]\nid = "ecdlp_toy.v1"\n[[case]]\n{_CASE}shots = 1\nk = 3\n', "desconocidas"),
        (f'[experiment]\nid = "ecdlp_toy.v1"\n[[case]]\n{_CASE}shots = "1"\n', "shots"),
        (f'[experiment]\nid = "ecdlp_toy.v1"\n[[case]]\n{_CASE}shots = 0\n', "≥ 1"),
        (
            f'[experiment]\nid = "ecdlp_toy.v1"\n[[case]]\n{_CASE}shots = 1\nengines = []\n',
            "engines",
        ),
        (
            f'[experiment]\nid = "ecdlp_toy.v1"\n[[case]]\n{_CASE}shots = 1\nencoding = "x"\n',
            r"case\[0\]: codificación 'x'",
        ),
    ],
)
def test_load_cases_rejects_invalid_toml(text: str, match: str) -> None:
    with pytest.raises(ValueError, match=match):
        load_cases(text)


# --- Experimento ---------------------------------------------------------------------------


def test_experiment_contract() -> None:
    experiment = EcdlpToyExperiment()
    assert isinstance(experiment, Experiment)
    assert experiment.id == EXPERIMENT_ID == "ecdlp_toy.v1"
    assert "curva elíptica" in experiment.question
    params = _instance().to_params()
    jsonschema.validate(params, experiment.parameters_schema())
    assert experiment.build(params) == ecdlp_circuit(_instance())
    labels = dataclasses.replace(_instance(), encoding="labels")
    jsonschema.validate(labels.to_params(), experiment.parameters_schema())
    assert experiment.build(labels.to_params()) == ecdlp_circuit(labels)
    with pytest.raises(jsonschema.ValidationError):
        jsonschema.validate({**params, "encoding": "bits"}, experiment.parameters_schema())


def test_validate_exact_and_counts() -> None:
    experiment = EcdlpToyExperiment()
    inst = _instance()
    params = inst.to_params()
    ideal = ideal_distribution(inst)
    assert experiment.validate(params, EngineOutput(probabilities=ideal)).passed
    shifted = dict(ideal)
    first, second = sorted(shifted, key=shifted.__getitem__, reverse=True)[:2]
    shifted[first] -= 0.01
    shifted[second] += 0.01
    assert experiment.validate(params, EngineOutput(probabilities=shifted)).status == "fail"
    counts = {o: round(p * 4096) for o, p in ideal.items()}
    assert experiment.validate(params, EngineOutput(counts=counts)).passed
    assert experiment.validate(params, EngineOutput(counts={"000000": 4096})).status == "fail"
