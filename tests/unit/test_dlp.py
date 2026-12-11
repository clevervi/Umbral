"""Logaritmo discreto sintético (#90): instancias, verificación clásica, circuito, teoría y
criterio."""

from __future__ import annotations

import cmath
import math

import jsonschema
import numpy as np
import pytest

from umbral.core.contracts import EngineOutput, Experiment
from umbral.engines.ir import CircuitBuilder
from umbral.engines.reference import statevector
from umbral.research.arithmetic import mod_pow
from umbral.research.dlp import (
    CONSTRUCTION,
    EXPERIMENT_ID,
    MAX_EXPONENT_QUBITS,
    MAX_PRIME,
    DiscreteLogExperiment,
    DiscreteLogInstance,
    candidate_logarithm,
    discrete_log_brute_force,
    discrete_log_bsgs,
    discrete_log_circuit,
    ideal_distribution,
    load_cases,
    logarithm_distribution,
    recover_logarithm,
    resources,
    split_outcome,
    success_probability,
    success_test,
    synthetic_instance,
)

# --- Verificación clásica ------------------------------------------------------------------


@pytest.mark.parametrize("solver", [discrete_log_brute_force, discrete_log_bsgs])
def test_classical_solvers_on_known_values(solver: object) -> None:
    solve = solver  # type: ignore[assignment]
    assert solve(2, 1, 11) == 0  # type: ignore[operator]
    assert solve(2, 8, 11) == 3  # type: ignore[operator]
    assert solve(3, 13, 17) == 4  # type: ignore[operator]
    assert solve(3, 4, 11) == 4  # type: ignore[operator]  # subgrupo de orden 5
    assert solve(3, 2, 11) is None  # type: ignore[operator]  # 2 ∉ ⟨3⟩
    assert solve(2, 2, 3) == 1  # type: ignore[operator]


@pytest.mark.parametrize("solver", [discrete_log_brute_force, discrete_log_bsgs])
@pytest.mark.parametrize(
    ("args", "error"),
    [((2, 3, 15), ValueError), ((0, 1, 11), ValueError), ((2, 11, 11), ValueError)],
)
def test_classical_solvers_reject_invalid_input(
    solver: object, args: tuple[int, int, int], error: type
) -> None:
    with pytest.raises(error):
        solver(*args)  # type: ignore[operator]


def test_classical_solvers_reject_non_integers() -> None:
    with pytest.raises(TypeError):
        discrete_log_brute_force(2, True, 11)
    with pytest.raises(TypeError):
        discrete_log_bsgs(2.0, 1, 11)  # type: ignore[arg-type]


# --- Instancia -----------------------------------------------------------------------------


def test_instance_sizes_and_layout() -> None:
    inst = DiscreteLogInstance(7, 3, 4, 3)
    assert inst.work_bits == 3
    assert inst.num_qubits == 2 * 3 + 2 * 3 + 2
    assert inst.order == 6
    assert inst.logarithm == 4
    assert inst.is_generator_of_group
    layout = inst.layout
    assert layout.counting == (0, 1, 2, 3, 4, 5)
    assert layout.work == (6, 7, 8)
    assert layout.accumulator == (9, 10, 11, 12)
    assert layout.ancilla == 13
    assert layout.num_qubits == inst.num_qubits
    assert inst.name == "dlp_p7_g3_h4_t3"
    assert not DiscreteLogInstance(11, 3, 4, 3).is_generator_of_group


@pytest.mark.parametrize(
    ("args", "error"),
    [
        ((9, 2, 4, 2), ValueError),  # no primo
        ((2, 1, 1, 1), ValueError),
        ((67, 2, 4, 2), ValueError),  # p > MAX_PRIME
        ((7, 1, 1, 2), ValueError),  # g = 1
        ((7, 7, 1, 2), ValueError),
        ((7, 3, 0, 2), ValueError),
        ((11, 3, 2, 2), ValueError),  # h fuera de ⟨g⟩
        ((7, 3, 4, 0), ValueError),
        ((7, 3, 4, MAX_EXPONENT_QUBITS + 1), ValueError),
        ((7.0, 3, 4, 2), TypeError),
        ((7, 3, True, 2), TypeError),
    ],
)
def test_instance_rejects_invalid_input(
    args: tuple[object, object, object, object], error: type
) -> None:
    with pytest.raises(error):
        DiscreteLogInstance(*args)  # type: ignore[arg-type]


def test_params_round_trip_and_errors() -> None:
    inst = DiscreteLogInstance(13, 2, 3, 4)
    assert DiscreteLogInstance.from_params(inst.to_params()) == inst
    with pytest.raises(ValueError, match="enteros"):
        DiscreteLogInstance.from_params({"p": 13, "g": 2, "h": 3})
    with pytest.raises(ValueError, match="enteros"):
        DiscreteLogInstance.from_params({"p": 13, "g": 2, "h": 3, "exponent_qubits": False})


def test_synthetic_instance_is_deterministic_and_hides_nothing() -> None:
    a = synthetic_instance(13, 2, 4, 7)
    assert a == synthetic_instance(13, 2, 4, 7)
    assert 1 <= a.logarithm < a.order
    assert mod_pow(2, a.logarithm, 13) == a.target
    logs = {synthetic_instance(13, 2, 4, s).logarithm for s in range(40)}
    assert len(logs) > 5  # la semilla cambia x
    assert synthetic_instance(3, 2, 1, 123).logarithm == 1  # r = 2: x solo puede ser 1


@pytest.mark.parametrize(
    "args", [(9, 2, 2, 1), (7, 1, 2, 1), (7, 3, 2, -1), (7, 3, 2, 2**64), (MAX_PRIME + 2, 2, 2, 1)]
)
def test_synthetic_instance_rejects_invalid_input(args: tuple[int, int, int, int]) -> None:
    with pytest.raises(ValueError, match=r"semilla|primo"):
        synthetic_instance(*args)


# --- Circuito ------------------------------------------------------------------------------


def test_circuit_structure_and_genericity() -> None:
    inst = DiscreteLogInstance(7, 3, 4, 3)
    circuit = discrete_log_circuit(inst)
    ops = circuit.count_ops()
    assert circuit.num_qubits == inst.num_qubits
    assert circuit.num_clbits == 6
    assert circuit.name == inst.name
    assert set(ops) <= {"h", "x", "p", "cp", "cx", "cswap", "measure"}
    assert ops["measure"] == 6
    assert ops["cswap"] == 6 * inst.work_bits  # n por cada uno de los 2t U controlados
    assert all(op.params[0] != 0.0 for op in circuit.operations if op.gate in {"p", "cp"})
    assert CONSTRUCTION == "generic"
    # El circuito depende de (p, g, h, t), no de cómo se eligió x.
    assert discrete_log_circuit(DiscreteLogInstance.from_params(inst.to_params())) == circuit


def _marginal(inst: DiscreteLogInstance) -> dict[str, float]:
    state = statevector(discrete_log_circuit(inst))
    probabilities = np.abs(state) ** 2
    q, width = inst.num_qubits, 2 * inst.exponent_qubits
    out: dict[str, float] = {}
    for index in np.flatnonzero(probabilities > 1e-15):
        label = "".join(str((int(index) >> (q - 1 - j)) & 1) for j in range(width))
        out[label] = out.get(label, 0.0) + float(probabilities[index])
    return out


@pytest.mark.parametrize(("p", "g", "h", "t"), [(3, 2, 2, 1), (5, 2, 3, 2), (7, 3, 4, 3)])
def test_engine_reproduces_the_theory(p: int, g: int, h: int, t: int) -> None:
    inst = DiscreteLogInstance(p, g, h, t)
    marginal = _marginal(inst)
    ideal = ideal_distribution(inst)
    for label in set(marginal) | set(ideal):
        assert math.isclose(marginal.get(label, 0.0), ideal.get(label, 0.0), abs_tol=1e-10)


def test_work_register_holds_g_to_the_a_times_h_to_the_b() -> None:
    """Sin QFT inversa, cada |a⟩|b⟩ va con |g^a·h^b mod p⟩ y acumulador y ancilla a cero."""
    inst = DiscreteLogInstance(5, 2, 3, 2)
    full = discrete_log_circuit(inst)
    cut = next(
        i
        for i, op in enumerate(full.operations)
        if op.gate == "h" and i > 2 * 2 and op.qubits[0] < 4
    )
    builder = CircuitBuilder(full.num_qubits)
    for op in full.operations[:cut]:
        builder.gate(op.gate, *op.qubits, params=op.params)
    probabilities = np.abs(statevector(builder.build())) ** 2
    q = full.num_qubits
    seen = 0
    for index in np.flatnonzero(probabilities > 1e-12):
        bits = [(int(index) >> (q - 1 - j)) & 1 for j in range(q)]
        a = sum(bits[j] << j for j in range(2))
        b = sum(bits[2 + j] << j for j in range(2))
        work = sum(bits[4 + i] << i for i in range(3))
        assert work == mod_pow(2, a, 5) * mod_pow(3, b, 5) % 5
        assert not any(bits[7:])
        seen += 1
    assert seen == 16


# --- Teoría --------------------------------------------------------------------------------


def _brute_force(inst: DiscreteLogInstance) -> dict[tuple[int, int], float]:
    """P(c, d) sumando los Q² términos, sin sumas por clase."""
    q = 2**inst.exponent_qubits
    r, x = inst.order, inst.logarithm
    out: dict[tuple[int, int], float] = {}
    for c in range(q):
        for d in range(q):
            amplitudes = [0j] * r
            for a in range(q):
                for b in range(q):
                    amplitudes[(a + x * b) % r] += cmath.exp(2j * math.pi * (a * c + b * d) / q)
            out[(c, d)] = sum(abs(z) ** 2 for z in amplitudes) / q**4
    return out


@pytest.mark.parametrize(
    ("p", "g", "h", "t"),
    [(7, 3, 4, 3), (11, 3, 4, 3), (13, 2, 3, 3), (11, 2, 9, 2), (5, 2, 3, 2), (3, 2, 2, 2)],
)
def test_class_sums_match_brute_force(p: int, g: int, h: int, t: int) -> None:
    inst = DiscreteLogInstance(p, g, h, t)
    exact = _brute_force(inst)
    closed = ideal_distribution(inst)
    assert math.isclose(sum(closed.values()), 1.0, abs_tol=1e-12)
    for (c, d), prob in exact.items():
        label = format(c, f"0{t}b") + format(d, f"0{t}b")
        assert math.isclose(closed.get(label, 0.0), prob, abs_tol=1e-12)


@pytest.mark.parametrize(("p", "g", "t"), [(5, 2, 2), (17, 3, 4), (3, 2, 1)])
def test_order_equal_to_register_gives_exact_peaks(p: int, g: int, t: int) -> None:
    """Con r = Q, solo salen los (c, x·c mod r), cada uno con probabilidad 1/r, y P(éxito) es
    φ(r)/r."""
    for x in range(1, p - 1):
        inst = DiscreteLogInstance(p, g, mod_pow(g, x, p), t)
        r = inst.order
        expected = {format(c, f"0{t}b") + format(x * c % r, f"0{t}b"): 1 / r for c in range(r)}
        assert ideal_distribution(inst) == pytest.approx(expected)
        phi = sum(1 for s in range(r) if math.gcd(s, r) == 1)
        assert math.isclose(success_probability(inst), phi / r)


def test_split_outcome() -> None:
    assert split_outcome("011110", 3) == (3, 6)
    with pytest.raises(ValueError, match="6 bits"):
        split_outcome("0111", 3)
    with pytest.raises(ValueError, match="6 bits"):
        split_outcome("01112a", 3)


def test_recover_logarithm() -> None:
    # p = 5, g = 2, h = 3 (x = 3), Q = r = 4: (c, d) = (1, 3) y (3, 1) dan x; c = 2 no.
    exact = DiscreteLogInstance(5, 2, 3, 2)
    assert recover_logarithm(exact, 1, 3) == 3
    assert recover_logarithm(exact, 3, 1) == 3
    assert recover_logarithm(exact, 2, 2) is None  # mcd(s, r) = 2
    assert recover_logarithm(exact, 1, 1) is None  # el candidato 1 no verifica
    assert recover_logarithm(exact, 0, 0) is None
    # Q ≠ r: p = 7, g = 3, h = 4 (x = 4), r = 6, Q = 8. c = 1 → s = 1, d = 5 → m = 4.
    approximate = DiscreteLogInstance(7, 3, 4, 3)
    assert recover_logarithm(approximate, 1, 5) == 4
    with pytest.raises(ValueError, match="c y d"):
        recover_logarithm(approximate, 8, 0)


def test_generic_helpers_for_any_cyclic_group() -> None:
    """``logarithm_distribution`` y ``candidate_logarithm`` solo dependen de r, x y t: los
    reutiliza el ECDLP de juguete (#41)."""
    inst = DiscreteLogInstance(7, 3, 4, 3)
    assert logarithm_distribution(6, 4, 3) == ideal_distribution(inst)
    assert candidate_logarithm(1, 5, 6, 3) == 4  # sin verificar contra g y h
    assert candidate_logarithm(2, 3, 4, 2) is None  # mcd(s, r) = 2
    assert candidate_logarithm(1, 0, 1, 1) == 0
    for args in ((0, 0, 3), (6, 6, 3), (6, -1, 3), (6, 4, 0)):
        with pytest.raises(ValueError, match=r"se necesita|exponent_qubits"):
            logarithm_distribution(*args)
    with pytest.raises(ValueError, match="se necesita"):
        candidate_logarithm(0, 0, 0, 3)
    with pytest.raises(ValueError, match="c y d"):
        candidate_logarithm(0, 8, 6, 3)
    with pytest.raises(TypeError):
        candidate_logarithm(0.0, 0, 6, 3)  # type: ignore[arg-type]


def test_success_probability_of_an_approximate_case() -> None:
    inst = DiscreteLogInstance(7, 3, 4, 3)
    assert math.isclose(success_probability(inst), 0.2092, abs_tol=5e-4)


# --- Criterio con shots --------------------------------------------------------------------


def test_success_test_and_errors() -> None:
    inst = DiscreteLogInstance(5, 2, 3, 2)
    test = success_test(inst, {"0111": 250, "1101": 250, "1010": 500})
    assert test.successes == 500
    assert test.theoretical == pytest.approx(0.5)
    assert test.consistent
    bad = success_test(inst, {"1010": 1000})
    assert bad.successes == 0
    assert not bad.consistent
    with pytest.raises(ValueError, match="sin disparos"):
        success_test(inst, {})
    with pytest.raises(ValueError, match="4 bits"):
        success_test(inst, {"011": 3})


# --- Recursos ------------------------------------------------------------------------------


def test_resources_report() -> None:
    inst = DiscreteLogInstance(5, 2, 3, 2)
    report = resources(inst)
    circuit = discrete_log_circuit(inst)
    assert report.construction == "generic"
    assert report.num_qubits == inst.num_qubits == 12
    assert report.counting_qubits == 4
    assert (report.work_qubits, report.accumulator_qubits, report.ancilla_qubits) == (3, 4, 1)
    assert report.depth == circuit.depth()
    assert report.three_qubit_gates == 4 * 3
    data = report.to_dict()
    assert data["construction"] == "generic"
    assert data["total_gates"] == report.total_gates
    assert resources(inst, circuit) == report


# --- Casos en TOML -------------------------------------------------------------------------

_HEADER = '[experiment]\nid = "discrete_log.v1"\n'


def test_load_cases() -> None:
    text = _HEADER + (
        "[[case]]\np = 7\ng = 3\nseed = 1\nexponent_qubits = 3\nshots = 100\n"
        '[[case]]\np = 5\ng = 2\nseed = 4\nexponent_qubits = 2\nshots = 10\nengines = ["aer"]\n'
    )
    cases = load_cases(text)
    assert [c.instance for c in cases] == [
        synthetic_instance(7, 3, 3, 1),
        synthetic_instance(5, 2, 2, 4),
    ]
    assert cases[0].engines == ("reference",)
    assert cases[1].engines == ("aer",)
    assert (cases[0].seed, cases[0].shots) == (1, 100)


_CASE = "[[case]]\np = 7\ng = 3\nseed = 1\nexponent_qubits = 3\n"


@pytest.mark.parametrize(
    ("text", "match"),
    [
        ("", "experiment"),
        ('[experiment]\nid = "otro"\n', "experiment"),
        (_HEADER, "ningún"),
        ("case = [1]\n" + _HEADER, "tabla"),
        (_HEADER + _CASE + "shots = 1\nh = 4\n", "desconocidas"),
        (_HEADER + _CASE, "shots"),
        (_HEADER + _CASE + "shots = 0\n", "shots"),
        (_HEADER + _CASE + "shots = true\n", "shots"),
        (_HEADER + _CASE + "shots = 1\nengines = []\n", "engines"),
        (_HEADER + _CASE + "shots = 1\nengines = [1]\n", "engines"),
    ],
)
def test_load_cases_rejects_invalid_toml(text: str, match: str) -> None:
    with pytest.raises(ValueError, match=match):
        load_cases(text)


# --- Experimento ---------------------------------------------------------------------------


def test_experiment_contract() -> None:
    experiment = DiscreteLogExperiment()
    assert isinstance(experiment, Experiment)
    assert experiment.id == EXPERIMENT_ID == "discrete_log.v1"
    assert "logaritmo" in experiment.question
    schema = experiment.parameters_schema()
    params = DiscreteLogInstance(7, 3, 4, 3).to_params()
    jsonschema.validate(params, schema)
    with pytest.raises(jsonschema.ValidationError):
        jsonschema.validate({**params, "x": 4}, schema)
    assert experiment.build(params) == discrete_log_circuit(DiscreteLogInstance(7, 3, 4, 3))


def test_validate_exact_and_counts() -> None:
    experiment = DiscreteLogExperiment()
    inst = DiscreteLogInstance(5, 2, 3, 2)
    params = inst.to_params()
    ideal = ideal_distribution(inst)
    assert experiment.validate(params, EngineOutput(probabilities=ideal)).passed
    skewed = {"0000": 1.0}
    assert experiment.validate(params, EngineOutput(probabilities=skewed)).status == "fail"
    good = EngineOutput(counts={"0111": 250, "1101": 250, "1010": 500})
    verdict = experiment.validate(params, good)
    assert verdict.passed
    assert "x = 3" in verdict.detail
    assert experiment.validate(params, EngineOutput(counts={"1010": 1000})).status == "fail"
