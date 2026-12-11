"""Búsqueda de orden de Shor (#39): circuito genérico, teoría, posprocesado y criterio."""

from __future__ import annotations

import cmath
import math
from fractions import Fraction

import jsonschema
import numpy as np
import pytest

from umbral.core.contracts import EngineOutput, Experiment
from umbral.engines.reference import statevector
from umbral.research.arithmetic import mod_pow, multiplicative_order
from umbral.research.shor import (
    CONSTRUCTION,
    EXPERIMENT_ID,
    MAX_COUNTING_QUBITS,
    MAX_MODULUS,
    OrderFindingInstance,
    ShorOrderExperiment,
    acceptance_region,
    factors_from_order,
    ideal_distribution,
    load_cases,
    modular_multiplication_circuit,
    order_finding_circuit,
    recover_order,
    resources,
    success_probability,
    success_test,
)

# --- Instancia -----------------------------------------------------------------------------


def test_instance_sizes_and_layout() -> None:
    inst = OrderFindingInstance(15, 7, 3)
    assert inst.work_bits == 4
    assert inst.num_qubits == 3 + 2 * 4 + 2
    assert inst.order == 4
    layout = inst.layout
    assert layout.counting == (0, 1, 2)
    assert layout.work == (3, 4, 5, 6)
    assert layout.accumulator == (7, 8, 9, 10, 11)
    assert layout.ancilla == 12
    assert layout.num_qubits == inst.num_qubits
    every = [*layout.counting, *layout.work, *layout.accumulator, layout.ancilla]
    assert sorted(every) == list(range(inst.num_qubits))
    assert inst.name == "shor_order_N15_a7_t3"


@pytest.mark.parametrize(
    ("args", "error"),
    [
        ((2, 1, 3), ValueError),
        ((MAX_MODULUS + 1, 2, 3), ValueError),
        ((15, 1, 3), ValueError),
        ((15, 15, 3), ValueError),
        ((15, 6, 3), ValueError),
        ((15, 7, 0), ValueError),
        ((15, 7, MAX_COUNTING_QUBITS + 1), ValueError),
        ((15.0, 7, 3), TypeError),
        ((15, True, 3), TypeError),
    ],
)
def test_instance_rejects_invalid_input(args: tuple[object, object, object], error: type) -> None:
    with pytest.raises(error):
        OrderFindingInstance(*args)  # type: ignore[arg-type]


def test_params_round_trip_and_errors() -> None:
    inst = OrderFindingInstance(21, 4, 3)
    assert OrderFindingInstance.from_params(inst.to_params()) == inst
    with pytest.raises(ValueError, match="enteros"):
        OrderFindingInstance.from_params({"N": 21, "a": 4})
    with pytest.raises(ValueError, match="enteros"):
        OrderFindingInstance.from_params({"N": 21, "a": True, "counting_qubits": 3})


# --- Circuito genérico ---------------------------------------------------------------------


def _basis_index(circuit_state: np.ndarray) -> int:
    probabilities = np.abs(circuit_state) ** 2
    index = int(np.argmax(probabilities))
    assert math.isclose(float(probabilities[index]), 1.0, abs_tol=1e-9)
    return index


def _bits(index: int, num_qubits: int, qubits: range) -> int:
    """Entero con el bit i en el qubit ``qubits[i]`` (índice big-endian: qubit 0 = bit alto)."""
    return sum(((index >> (num_qubits - 1 - q)) & 1) << i for i, q in enumerate(qubits))


@pytest.mark.parametrize(("modulus", "multiplier"), [(15, 7), (15, 4), (15, 1), (21, 2), (9, 5)])
@pytest.mark.parametrize("control", [True, False])
def test_controlled_multiplication_is_generic(modulus: int, multiplier: int, control: bool) -> None:
    """Para todo x < N, no solo para la órbita de 1: |c⟩|x⟩|0⟩ → |c⟩|m^c·x mod N⟩|0⟩."""
    n = modulus.bit_length()
    for x in range(modulus):
        circuit = modular_multiplication_circuit(modulus, multiplier, x, control=control)
        index = _basis_index(statevector(circuit))
        q = circuit.num_qubits
        assert _bits(index, q, range(1)) == int(control)
        expected = (multiplier * x) % modulus if control else x
        assert _bits(index, q, range(1, n + 1)) == expected, f"x = {x}"
        assert _bits(index, q, range(n + 1, 2 * n + 3)) == 0, "acumulador o ancilla sucios"


@pytest.mark.parametrize(
    ("args", "match"),
    [
        ((2, 1, 0), "N debe"),
        ((15, 5, 0), "coprimo"),
        ((15, 0, 0), "coprimo"),
        ((15, 7, 15), "x debe"),
    ],
)
def test_modular_multiplication_circuit_rejects_invalid_input(
    args: tuple[int, int, int], match: str
) -> None:
    with pytest.raises(ValueError, match=match):
        modular_multiplication_circuit(*args)


def test_order_finding_circuit_structure() -> None:
    inst = OrderFindingInstance(15, 7, 3)
    circuit = order_finding_circuit(inst)
    assert circuit.num_qubits == inst.num_qubits
    assert circuit.num_clbits == 3
    assert circuit.name == inst.name
    assert set(circuit.count_ops()) <= {"h", "x", "p", "cp", "cx", "cswap", "measure"}
    assert circuit.count_ops()["measure"] == 3
    assert circuit.count_ops()["cswap"] == 3 * inst.work_bits  # n por cada U^(2^j)
    # Ninguna rotación es la identidad.
    assert all(op.params[0] != 0.0 for op in circuit.operations if op.gate in {"p", "cp"})


def test_ideal_distribution_from_the_engine_for_a_small_case() -> None:
    inst = OrderFindingInstance(15, 7, 3)
    state = statevector(order_finding_circuit(inst))
    probabilities = np.abs(state) ** 2
    q = inst.num_qubits
    marginal: dict[str, float] = {}
    for index in np.flatnonzero(probabilities > 1e-15):
        label = "".join(str((int(index) >> (q - 1 - j)) & 1) for j in range(3))
        marginal[label] = marginal.get(label, 0.0) + float(probabilities[index])
    ideal = ideal_distribution(inst)
    assert set(marginal) == set(ideal) == {"000", "010", "100", "110"}
    for label, p in ideal.items():
        assert math.isclose(marginal[label], p, abs_tol=1e-10)


# --- Teoría --------------------------------------------------------------------------------


def _brute_force(inst: OrderFindingInstance) -> dict[int, float]:
    """P(y) sumando los Q términos de cada clase, sin forma cerrada."""
    q = 2**inst.counting_qubits
    r = inst.order
    out: dict[int, float] = {}
    for y in range(q):
        total = 0.0
        for k0 in range(min(r, q)):
            amplitude = sum(cmath.exp(2j * math.pi * k * y / q) for k in range(k0, q, r))
            total += abs(amplitude) ** 2
        out[y] = total / q**2
    return out


@pytest.mark.parametrize(
    ("modulus", "base", "t"),
    [(15, 7, 3), (15, 2, 5), (21, 2, 6), (21, 4, 4), (35, 2, 7), (5, 2, 1)],
)
def test_closed_form_matches_brute_force(modulus: int, base: int, t: int) -> None:
    inst = OrderFindingInstance(modulus, base, t)
    exact = _brute_force(inst)
    closed = ideal_distribution(inst)
    assert math.isclose(sum(closed.values()), 1.0, abs_tol=1e-12)
    for y, p in exact.items():
        assert math.isclose(closed.get(format(y, f"0{t}b"), 0.0), p, abs_tol=1e-12)


def test_order_dividing_the_register_gives_exact_peaks() -> None:
    inst = OrderFindingInstance(15, 7, 4)
    ideal = ideal_distribution(inst)
    assert ideal == pytest.approx({"0000": 0.25, "0100": 0.25, "1000": 0.25, "1100": 0.25})


@pytest.mark.parametrize(("modulus", "base"), [(15, 7), (15, 11), (21, 8), (35, 8)])
def test_success_probability_with_exact_peaks_is_phi_r_over_r(modulus: int, base: int) -> None:
    """Con r | 2^t solo fallan los s/r con mcd(s, r) > 1: P(éxito) = φ(r)/r."""
    r = multiplicative_order(base, modulus)
    phi = sum(1 for s in range(r) if math.gcd(s, r) == 1)
    assert math.isclose(success_probability(OrderFindingInstance(modulus, base, 4)), phi / r)


def test_success_probability_approaches_phi_r_over_r() -> None:
    p = [success_probability(OrderFindingInstance(21, 2, t)) for t in (4, 5, 6, 8, 10)]
    assert p[0] == 0.0  # 16 resultados no separan los múltiplos de 1/6
    assert p == sorted(p)
    assert math.isclose(p[-1], 2 / 6, abs_tol=0.01)


def test_recover_order() -> None:
    assert recover_order(2, 3, 15, 7) == 4  # 2/8 = 1/4
    assert recover_order(6, 3, 15, 7) == 4  # 6/8 = 3/4
    assert recover_order(4, 3, 15, 7) is None  # 1/2: 7² ≢ 1 (mod 15)
    assert recover_order(0, 3, 15, 7) is None
    assert recover_order(4, 3, 15, 11) == 2
    # 171/1024 ≈ 1/6: el convergente 1/6 da el orden de 2 módulo 21.
    assert recover_order(171, 10, 21, 2) == 6
    assert Fraction(171, 1024).limit_denominator(20) == Fraction(1, 6)


def test_factors_from_order() -> None:
    assert factors_from_order(15, 7, 4) == (3, 5)
    assert factors_from_order(21, 2, 6) == (3, 7)
    assert factors_from_order(35, 2, 12) == (5, 7)
    assert factors_from_order(21, 4, 3) is None  # orden impar
    assert factors_from_order(15, 14, 2) is None  # 14 ≡ -1
    assert mod_pow(14, 1, 15) == 14


# --- Criterio con shots --------------------------------------------------------------------


def _binomial_tail_mass(shots: int, p: float, lo: int, hi: int) -> tuple[float, float]:
    pmf = [math.comb(shots, k) * p**k * (1 - p) ** (shots - k) for k in range(shots + 1)]
    return sum(pmf[:lo]), sum(pmf[hi + 1 :])


@pytest.mark.parametrize(("shots", "p"), [(100, 0.5), (200, 0.471), (50, 0.05), (30, 0.95)])
def test_acceptance_region_is_central_and_maximal(shots: int, p: float) -> None:
    lo, hi = acceptance_region(shots, p, 0.99)
    below, above = _binomial_tail_mass(shots, p, lo, hi)
    assert below <= 0.005 + 1e-12
    assert above <= 0.005 + 1e-12
    # Maximal: con un punto más fuera, la cola ya supera (1 - confianza)/2.
    pmf = [math.comb(shots, k) * p**k * (1 - p) ** (shots - k) for k in range(shots + 1)]
    assert below + pmf[lo] > 0.005
    assert above + pmf[hi] > 0.005


def test_acceptance_region_edges_and_errors() -> None:
    assert acceptance_region(10, 0.0) == (0, 0)
    assert acceptance_region(10, 1.0) == (10, 10)
    lo, hi = acceptance_region(1000, 0.5)
    assert lo + hi == 1000
    with pytest.raises(ValueError, match="shots"):
        acceptance_region(0, 0.5)
    with pytest.raises(ValueError, match="probabilidad"):
        acceptance_region(10, 1.5)
    with pytest.raises(ValueError, match="confidence"):
        acceptance_region(10, 0.5, confidence=1.0)


def test_success_test_counts_only_exact_orders() -> None:
    inst = OrderFindingInstance(15, 7, 3)
    consistent = success_test(inst, {"000": 250, "010": 250, "100": 250, "110": 250})
    assert consistent.successes == 500
    assert consistent.shots == 1000
    assert math.isclose(consistent.rate, 0.5)
    assert math.isclose(consistent.theoretical, 0.5)
    assert consistent.consistent
    assert consistent.confidence == 0.99
    too_good = success_test(inst, {"010": 600, "110": 400})
    assert not too_good.consistent
    with pytest.raises(ValueError, match="bits"):
        success_test(inst, {"01": 10})
    with pytest.raises(ValueError, match="disparos"):
        success_test(inst, {})


# --- Recursos ------------------------------------------------------------------------------


def test_resource_report() -> None:
    inst = OrderFindingInstance(15, 7, 3)
    circuit = order_finding_circuit(inst)
    report = resources(inst)
    assert report == resources(inst, circuit)
    assert report.construction == CONSTRUCTION == "generic"
    assert report.num_qubits == 13
    assert (report.counting_qubits, report.work_qubits, report.accumulator_qubits) == (3, 4, 5)
    assert report.ancilla_qubits == 1
    assert report.depth == circuit.depth()
    counts = circuit.count_ops()
    assert report.total_gates == sum(counts.values()) - counts["measure"]
    assert report.two_qubit_gates == counts["cx"] + counts["cp"]
    assert report.three_qubit_gates == counts["cswap"]
    data = report.to_dict()
    assert data["construction"] == "generic"
    assert data["total_gates"] == report.total_gates
    assert data["gate_counts"] == dict(sorted(counts.items()))


def test_gate_count_grows_linearly_with_the_counting_register() -> None:
    gates = [resources(OrderFindingInstance(15, 7, t)).total_gates for t in (2, 3, 4)]
    assert gates[1] - gates[0] == pytest.approx(gates[2] - gates[1], rel=0.01)


# --- Casos en TOML -------------------------------------------------------------------------

_HEADER = '[experiment]\nid = "shor_order.v1"\n'


def test_load_cases() -> None:
    cases = load_cases(
        _HEADER
        + "[[case]]\nN = 15\na = 7\ncounting_qubits = 3\nshots = 100\n"
        + '[[case]]\nN = 21\na = 4\ncounting_qubits = 3\nshots = 10\nengines = ["aer"]\n'
    )
    assert [c.instance for c in cases] == [
        OrderFindingInstance(15, 7, 3),
        OrderFindingInstance(21, 4, 3),
    ]
    assert cases[0].engines == ("reference",)
    assert cases[1].engines == ("aer",)
    assert cases[1].shots == 10


@pytest.mark.parametrize(
    ("text", "match"),
    [
        ('[experiment]\nid = "otro"\n[[case]]\nN = 15\n', "id"),
        (_HEADER, "ningún"),
        ("case = [1]\n" + _HEADER, "tabla"),
        (_HEADER + "[[case]]\nN = 15\na = 7\ncounting_qubits = 3\nshots = 1\nx = 1\n", "claves"),
        (_HEADER + "[[case]]\nN = 15\na = 7\ncounting_qubits = 3\nshots = 0\n", "shots"),
        (
            _HEADER + "[[case]]\nN = 15\na = 7\ncounting_qubits = 3\nshots = 1\nengines = []\n",
            "engines",
        ),
    ],
)
def test_load_cases_rejects_invalid_files(text: str, match: str) -> None:
    with pytest.raises(ValueError, match=match):
        load_cases(text)


# --- Experimento ---------------------------------------------------------------------------


def test_experiment_protocol_and_schema() -> None:
    experiment = ShorOrderExperiment()
    assert isinstance(experiment, Experiment)
    assert experiment.id == EXPERIMENT_ID == "shor_order.v1"
    assert "orden" in experiment.question
    schema = experiment.parameters_schema()
    jsonschema.Draft202012Validator.check_schema(schema)
    jsonschema.validate({"N": 15, "a": 7, "counting_qubits": 3}, schema)
    with pytest.raises(jsonschema.ValidationError):
        jsonschema.validate({"N": 15, "a": 7}, schema)
    circuit = experiment.build({"N": 15, "a": 7, "counting_qubits": 3})
    assert circuit == order_finding_circuit(OrderFindingInstance(15, 7, 3))


def test_experiment_validates_exact_and_sampled_outputs() -> None:
    experiment = ShorOrderExperiment()
    params = {"N": 15, "a": 7, "counting_qubits": 3}
    ideal = ideal_distribution(OrderFindingInstance(15, 7, 3))
    exact = experiment.validate(params, EngineOutput(probabilities=ideal))
    assert exact.passed
    assert "r = 4" in exact.detail
    wrong = ideal_distribution(OrderFindingInstance(15, 11, 3))
    assert experiment.validate(params, EngineOutput(probabilities=wrong)).status == "fail"
    good = experiment.validate(
        params, EngineOutput(counts={"000": 260, "010": 240, "100": 255, "110": 269})
    )
    assert good.passed
    assert "región de aceptación al 99 %" in good.detail
    bad = experiment.validate(params, EngineOutput(counts={"000": 900, "010": 100}))
    assert bad.status == "fail"
