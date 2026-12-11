"""QFT inversa y estimación de fase en QPU (#89): validación y experimento de la lista cerrada."""

from __future__ import annotations

import dataclasses
import math
from fractions import Fraction
from typing import cast

import pytest

from umbral.core.hardware import PlanNotAllowedError
from umbral.engines.ir import Circuit
from umbral.hardware.cost import estimate_job
from umbral.hardware.experiments import (
    CANDIDATES,
    EXPERIMENTS,
    PREDICTABLE,
    get_predictable,
    submission_limits,
)
from umbral.hardware.limits import MAX_EXECUTIONS_PER_JOB, QUBIT_STAGES
from umbral.hardware.validation import (
    PHASE_CRITERION,
    PHASE_FAMILIES_CRITERION,
    validate_phase_estimate,
    validate_phase_families,
)
from umbral.research.phase_estimation import (
    correct_outcomes,
    ideal_distribution,
    parse_phase,
    qft_circuit,
    qpe_circuit,
    success_probability,
)

EXPERIMENT = EXPERIMENTS["qft_qpe"]
FAMILIES = ("qft_n2", "qft_n3", "qft_n4", "qpe_t2", "qpe_t3", "qpe_t4")


def _cases() -> list[tuple[Circuit, int, Fraction]]:
    """Circuito, bits medidos y fase de cada PUB, reconstruidos desde los parámetros."""
    params = EXPERIMENT.params
    qft = zip(
        cast("list[int]", params["qft_qubits"]),
        cast("list[list[int]]", params["qft_inputs"]),
        strict=True,
    )
    qpe = zip(
        cast("list[int]", params["qpe_counting_qubits"]),
        cast("list[list[str]]", params["qpe_phases"]),
        strict=True,
    )
    cases = [(qft_circuit(n, x), n, Fraction(x, 2**n)) for n, inputs in qft for x in inputs]
    for t, texts in qpe:
        cases += [(qpe_circuit(t, parse_phase(p)), t, parse_phase(p)) for p in texts]
    return cases


def _counts(t: int, phase: Fraction, shots: int, keep: float) -> dict[str, int]:
    """Cuentas sintéticas: la fracción ``keep`` sigue la ideal y el resto es uniforme."""
    ideal = ideal_distribution(t, phase)
    q = 2**t
    mixed = {format(y, f"0{t}b"): 0.0 for y in range(q)}
    for key in mixed:
        mixed[key] = keep * ideal.get(key, 0.0) + (1 - keep) / q
    counts = {k: math.floor(p * shots) for k, p in mixed.items()}
    counts[max(mixed, key=lambda k: mixed[k])] += shots - sum(counts.values())
    return {k: v for k, v in counts.items() if v}


# --- Validación de un circuito ----------------------------------------------------------------


def test_exact_phase_with_most_shots_correct_passes() -> None:
    phase = Fraction(5, 8)
    reference = ideal_distribution(3, phase)
    counts = {"101": 900, "100": 60, "111": 40}
    result = validate_phase_estimate(counts, reference, phase=phase)
    assert result.criterion == PHASE_CRITERION
    assert result.verdict.status == "pass"
    metrics = result.metrics
    assert metrics["p_correct"] == pytest.approx(0.9)
    assert metrics["p_correct_ideal"] == 1.0
    assert metrics["retention"] == pytest.approx(0.9)
    assert metrics["uniform_baseline"] == pytest.approx(1 / 8)
    assert metrics["mode"] == 5.0
    assert metrics["tvd"] == pytest.approx(0.1)
    assert metrics["p_correct_ci95_low"] < 0.9 < metrics["p_correct_ci95_high"]
    assert result.verdict.max_error == pytest.approx(0.1)
    assert result.verdict.detail.startswith("P(estimación correcta) = 0.900, IC95 [")
    assert result.verdict.detail.endswith("ideal 1.000 > 0.5")


def test_inexact_phase_counts_the_two_nearest_estimates() -> None:
    phase = Fraction(1, 3)
    reference = ideal_distribution(2, phase)
    counts = {"01": 600, "10": 200, "00": 100, "11": 100}
    result = validate_phase_estimate(counts, reference, phase=phase)
    assert result.metrics["p_correct"] == pytest.approx(0.8)
    assert result.metrics["p_correct_ideal"] == pytest.approx(success_probability(2, phase))
    assert result.metrics["uniform_baseline"] == 0.5
    assert result.verdict.status == "pass"


def test_verdicts_fail_and_inconclusive() -> None:
    phase = Fraction(3, 4)
    reference = ideal_distribution(2, phase)
    fail = validate_phase_estimate({"11": 300, "00": 700}, reference, phase=phase)
    assert fail.verdict.status == "fail"
    assert "≤ 0.5" in fail.verdict.detail
    unsure = validate_phase_estimate({"11": 26, "00": 24}, reference, phase=phase)
    assert unsure.verdict.status == "inconclusive"
    assert "contiene 0.5" in unsure.verdict.detail


def test_phase_validation_rejects_bad_counts() -> None:
    reference = ideal_distribution(2, Fraction(1, 4))
    with pytest.raises(ValueError, match="distinto ancho"):
        validate_phase_estimate({"011": 10}, reference, phase=Fraction(1, 4))
    with pytest.raises(ValueError, match="cuentas vacías"):
        validate_phase_estimate({"01": 0}, reference, phase=Fraction(1, 4))


# --- Veredicto del experimento ------------------------------------------------------------


def test_families_pool_their_shots() -> None:
    a, b = Fraction(1, 4), Fraction(1, 3)
    qft = [
        ({"01": 90, "00": 10}, ideal_distribution(2, a), a),
        ({"01": 70, "11": 30}, ideal_distribution(2, a), a),
    ]
    qpe = [(_counts(2, b, 1000, 0.9), ideal_distribution(2, b), b)]
    result = validate_phase_families([("qft_n2", qft), ("qpe_t2", qpe)])
    assert result.criterion == PHASE_FAMILIES_CRITERION
    metrics = result.metrics
    assert metrics["qft_n2_p_correct"] == pytest.approx(0.8)
    assert metrics["qft_n2_p_correct_ideal"] == 1.0
    assert metrics["qft_n2_retention"] == pytest.approx(0.8)
    assert metrics["qft_n2_circuits"] == 2.0
    ideal = success_probability(2, b)
    assert metrics["qpe_t2_p_correct_ideal"] == pytest.approx(ideal)
    assert metrics["qpe_t2_retention"] == pytest.approx(metrics["qpe_t2_p_correct"] / ideal)
    assert result.verdict.status == "pass"
    assert result.verdict.detail.startswith("qft_n2: P = 0.800 (ideal 1.000); qpe_t2: P = ")
    assert result.verdict.max_error == pytest.approx(0.3)  # TVD del segundo circuito QFT


def test_one_failing_circuit_fails_the_experiment() -> None:
    a = Fraction(1, 4)
    reference = ideal_distribution(2, a)
    good = ({"01": 95, "00": 5}, reference, a)
    unsure = ({"01": 26, "00": 24}, reference, a)
    bad = ({"01": 10, "00": 90}, reference, a)
    assert validate_phase_families([("f", [good, unsure])]).verdict.status == "inconclusive"
    assert validate_phase_families([("f", [good, unsure, bad])]).verdict.status == "fail"


def test_families_reject_bad_input() -> None:
    a = Fraction(1, 4)
    case = ({"01": 10}, ideal_distribution(2, a), a)
    with pytest.raises(ValueError, match="al menos una familia"):
        validate_phase_families([])
    with pytest.raises(ValueError, match="sin circuitos"):
        validate_phase_families([("f", [])])
    with pytest.raises(ValueError, match="repetida"):
        validate_phase_families([("f", [case]), ("f", [case])])


# --- Experimento de la lista cerrada ----------------------------------------------------


def test_qft_qpe_is_an_approved_batch_of_24_circuits_without_mitigation() -> None:
    """Experimento nuevo en la etapa aprobada de 5 qubits: entró como candidato (solo predict) y
    se aprobó con la predicción del run 48723892632, como ``ghz_parity`` (#104)."""
    assert "qft_qpe" not in CANDIDATES
    assert get_predictable("qft_qpe") is EXPERIMENT is PREDICTABLE["qft_qpe"]
    assert EXPERIMENT.experiment_id == "qft_qpe.v1"
    assert not EXPERIMENT.candidate
    assert EXPERIMENT.approved
    assert EXPERIMENT.max_qubits == 5 in QUBIT_STAGES
    assert not EXPERIMENT.readout_mitigation
    assert EXPERIMENT.analyzer is not None
    assert EXPERIMENT.mitigated_analyzer is None
    circuits = EXPERIMENT.circuits()
    assert len(circuits) == 24
    assert [c.name for c in circuits] == [
        *(f"qft_n2_x{x}" for x in (0, 1, 2, 3)),
        *(f"qft_n3_x{x}" for x in (0, 2, 5, 7)),
        *(f"qft_n4_x{x}" for x in (0, 5, 10, 15)),
        "qpe_t2_phi1_4", "qpe_t2_phi3_4", "qpe_t2_phi1_3", "qpe_t2_phi2_3",
        "qpe_t3_phi3_8", "qpe_t3_phi5_8", "qpe_t3_phi1_3", "qpe_t3_phi2_3",
        "qpe_t4_phi7_16", "qpe_t4_phi9_16", "qpe_t4_phi1_3", "qpe_t4_phi2_3",
    ]  # fmt: skip
    assert max(c.num_qubits for c in circuits) == 5


def test_params_describe_the_batch() -> None:
    assert dict(EXPERIMENT.params) == {
        "qft_qubits": [2, 3, 4],
        "qft_inputs": [[0, 1, 2, 3], [0, 2, 5, 7], [0, 5, 10, 15]],
        "qpe_counting_qubits": [2, 3, 4],
        "qpe_phases": [
            ["1/4", "3/4", "1/3", "2/3"],
            ["3/8", "5/8", "1/3", "2/3"],
            ["7/16", "9/16", "1/3", "2/3"],
        ],
    }
    assert tuple(circuit for circuit, _, _ in _cases()) == EXPERIMENT.circuits()


def test_references_are_the_closed_form() -> None:
    for (_, t, phase), reference in zip(_cases(), EXPERIMENT.references(), strict=True):
        ideal = ideal_distribution(t, phase)
        assert set(reference) <= set(ideal)
        assert all(abs(reference.get(k, 0.0) - p) < 1e-9 for k, p in ideal.items())


def test_no_controlled_rotation_is_the_identity() -> None:
    """Las fases exactas tienen numerador impar: las t puertas controladas de cada QPE están."""
    for circuit in EXPERIMENT.circuits():
        if circuit.name.startswith("qpe_t"):
            t = circuit.num_clbits
            controlled = [op for op in circuit.operations if op.gate == "cp" and t in op.qubits]
            assert len(controlled) == t, circuit.name


def test_ideal_success_of_each_circuit() -> None:
    """Las QFT y las QPE con fase exacta aciertan siempre; 1/3 y 2/3, con P ≥ 8/π²."""
    for (_, t, phase), reference in zip(_cases(), EXPERIMENT.references(), strict=True):
        ideal = math.fsum(reference.get(k, 0.0) for k in correct_outcomes(t, phase))
        assert ideal == pytest.approx(success_probability(t, phase), abs=1e-9)
        if (phase * 2**t).denominator == 1:
            assert ideal == pytest.approx(1.0)
        else:
            assert 8 / math.pi**2 < ideal < 0.9


def test_the_analyzer_groups_the_batch_by_family() -> None:
    counts = [_counts(t, phase, 1024, 0.9) for _, t, phase in _cases()]
    verdicts = EXPERIMENT.validate(counts)
    assert {v.verdict.status for v in verdicts} == {"pass"}
    analysis = EXPERIMENT.analyze(counts)
    assert analysis is not None
    assert analysis.verdict.status == "pass"
    assert [part.split(":")[0] for part in analysis.verdict.detail.split("; ")] == list(FAMILIES)
    for family in FAMILIES:
        assert analysis.metrics[f"{family}_circuits"] == 4.0
        assert 0.85 < analysis.metrics[f"{family}_retention"] < 1.0
    with pytest.raises(ValueError, match="juegos de cuentas"):
        EXPERIMENT.analyze(counts[:-1])


def test_the_analyzer_checks_the_number_of_results() -> None:
    assert EXPERIMENT.analyzer is not None
    with pytest.raises(ValueError, match="23 resultados para un lote de 24"):
        EXPERIMENT.analyzer([{"00": 1}] * 23, [{"00": 1.0}] * 23)


def test_submission_rejects_readout_mitigation_and_a_candidate() -> None:
    assert submission_limits(EXPERIMENT, 2048).max_qubits == 5
    with pytest.raises(PlanNotAllowedError, match="no admite mitigación de lectura") as info:
        submission_limits(EXPERIMENT, 1024, mitigation="m3")
    assert info.value.exit_code == 4
    assert submission_limits(EXPERIMENTS["ghz_parity"], 1024, mitigation="m3").max_qubits == 8
    # Como candidato, la marca se comprueba antes que la mitigación.
    candidate = dataclasses.replace(EXPERIMENT, candidate=True)
    assert not candidate.approved
    for mitigation in ("none", "m3"):
        with pytest.raises(PlanNotAllowedError, match="qft_qpe es candidato") as info:
            submission_limits(candidate, 1024, mitigation=mitigation)
        assert info.value.exit_code == 4


@pytest.mark.parametrize(("shots", "fits"), [(1024, True), (2048, True), (4096, False)])
def test_cost_of_the_batch(shots: int, fits: bool) -> None:
    estimate = estimate_job(24, shots)
    assert (estimate.executions <= MAX_EXECUTIONS_PER_JOB) is fits
    if shots == 2048:
        assert estimate.seconds == pytest.approx(19.2032)
