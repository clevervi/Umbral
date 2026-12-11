"""Fidelidad GHZ por oscilaciones de paridad (#104): matemática, validación y experimento."""

from __future__ import annotations

import cmath
import dataclasses
import itertools
import math
import random

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from umbral.core.hardware import PlanNotAllowedError
from umbral.engines.ir import Measure
from umbral.hardware.experiments import (
    CANDIDATES,
    EXPERIMENTS,
    reference_probabilities,
    submission_limits,
)
from umbral.hardware.validation import (
    GHZ_FIDELITY_CRITERION,
    GHZ_THRESHOLD,
    PARITY_CRITERION,
    Z_95,
    ghz_fidelity_metrics,
    validate_ghz,
    validate_ghz_fidelity,
    validate_parity,
)
from umbral.research.entanglement import MAX_QUBITS, MIN_QUBITS, ghz_circuit
from umbral.research.ghz_parity import (
    EXPERIMENT_ID,
    coherence,
    fidelity,
    fidelity_from_counts,
    ideal_parity,
    parity,
    parity_circuit,
    parity_phases,
    phase_count,
)

SIZES = (2, 3, 5, 8)

# --- Fases y circuitos ------------------------------------------------------------------------


def test_phase_count_is_the_smallest_odd_number_above_n() -> None:
    assert [phase_count(n) for n in SIZES] == [3, 5, 7, 9]
    for n in range(MIN_QUBITS, MAX_QUBITS + 1):
        count = phase_count(n)
        assert count % 2 == 1
        assert n < count <= n + 2


@pytest.mark.parametrize("n", [1, MAX_QUBITS + 1, True])
def test_sizes_outside_the_experiment_are_rejected(n: int) -> None:
    with pytest.raises(ValueError, match="admite n entre"):
        phase_count(n)


def test_phases_are_equally_spaced() -> None:
    phases = parity_phases(5)
    assert phases[0] == 0.0
    assert all(math.isclose(b - a, 2 * math.pi / 7) for a, b in itertools.pairwise(phases))


@pytest.mark.parametrize("n", SIZES)
def test_ideal_parity_of_each_phase_circuit_is_cos_n_phi(n: int) -> None:
    for index, phi in enumerate(parity_phases(n)):
        circuit = parity_circuit(n, index)
        assert circuit.num_qubits == circuit.num_clbits == n
        assert circuit.name == f"{'bell' if n == 2 else f'ghz{n}'}_phi{index}"
        reference = reference_probabilities(circuit)
        assert parity(reference) == pytest.approx(ideal_parity(n, phi), abs=1e-12)
        assert parity(reference) == pytest.approx(math.cos(n * phi), abs=1e-12)


def test_phase_circuit_prepares_the_ghz_then_rotates_each_qubit() -> None:
    circuit = parity_circuit(3, 2)
    prefix = ghz_circuit(3).operations
    operations = circuit.operations
    assert operations[: len(prefix)] == prefix
    assert [op.gate for op in operations[len(prefix) :]] == ["rz", "h"] * 3
    rotations = [op for op in operations if op.gate == "rz"]
    assert [op.qubits for op in rotations] == [(0,), (1,), (2,)]
    assert all(op.params == (-parity_phases(3)[2],) for op in rotations)
    measures = [m for m in circuit.instructions if isinstance(m, Measure)]
    assert [(m.qubit, m.clbit) for m in measures] == [(0, 0), (1, 1), (2, 2)]
    assert circuit.instructions[-3:] == tuple(measures)


@pytest.mark.parametrize("index", [-1, 5, True])
def test_phase_index_out_of_range(index: int) -> None:
    with pytest.raises(ValueError, match="fuera de"):
        parity_circuit(3, index)


def test_parity_normalises_counts_and_quasiprobabilities() -> None:
    assert parity({"00": 30, "11": 50, "01": 20}) == pytest.approx(0.6)
    assert parity({"0": 0.75, "1": 0.25}) == pytest.approx(0.5)
    assert parity({"00": 1.04, "01": -0.04}) == pytest.approx(1.08)  # cuasiprobabilidades
    with pytest.raises(ValueError, match="distinto ancho"):
        parity({"00": 1, "1": 1})
    with pytest.raises(ValueError, match="distinto ancho"):
        parity({})
    with pytest.raises(ValueError, match="sin peso"):
        parity({"00": 0})


# --- Coherencia y fidelidad -------------------------------------------------------------------


@pytest.mark.parametrize("n", SIZES)
def test_ideal_ghz_has_unit_fidelity(n: int) -> None:
    population = reference_probabilities(ghz_circuit(n))
    phases = [reference_probabilities(parity_circuit(n, j)) for j in range(phase_count(n))]
    estimate = fidelity(population, phases)
    assert estimate.n == n
    assert estimate.populations == pytest.approx(1.0)
    assert estimate.coherence.value == pytest.approx(1.0, abs=1e-12)
    assert estimate.coherence.phase == pytest.approx(0.0, abs=1e-12)
    assert estimate.value == pytest.approx(1.0, abs=1e-12)
    assert estimate.sigma == 0.0


@settings(max_examples=200, deadline=None)
@given(
    n=st.integers(MIN_QUBITS, MAX_QUBITS),
    amplitude=st.floats(0.05, 1.0),
    theta=st.floats(-3.1, 3.1),
    others=st.lists(st.tuples(st.floats(-0.3, 0.3), st.floats(-3.1, 3.1)), max_size=12),
)
def test_coherence_isolates_frequency_n(
    n: int, amplitude: float, theta: float, others: list[tuple[float, float]]
) -> None:
    """``Π(φ) = C cos(nφ + θ)`` más cualquier mezcla de frecuencias ``n - 2, …, -(n - 2)``: las
    ``N`` fases recuperan ``C`` y ``θ`` exactamente."""
    frequencies = list(range(n - 2, -n + 1, -2))
    phases = parity_phases(n)
    parities = [
        amplitude * math.cos(n * phi + theta)
        + sum(a * math.cos(q * phi + b) for q, (a, b) in zip(frequencies, others, strict=False))
        for phi in phases
    ]
    result = coherence(n, parities)
    assert result.value == pytest.approx(amplitude, abs=1e-9)
    assert abs(cmath.phase(cmath.exp(1j * (result.phase - theta)))) < 1e-7
    assert -math.pi < result.phase <= math.pi


@pytest.mark.parametrize("n", SIZES)
def test_coherence_sigma_with_equal_variances(n: int) -> None:
    count = phase_count(n)
    parities = [0.8 * math.cos(n * phi + 0.3) for phi in parity_phases(n)]
    result = coherence(n, parities, [0.01] * count)
    assert result.sigma == pytest.approx(math.sqrt(2 * 0.01 / count), rel=1e-9)


def test_coherence_rejects_bad_inputs() -> None:
    with pytest.raises(ValueError, match="se esperaban 3 paridades"):
        coherence(2, [1.0, 0.5])
    with pytest.raises(ValueError, match="una varianza por paridad"):
        coherence(2, [1.0, -0.5, -0.5], [0.1, 0.1])
    with pytest.raises(ValueError, match="una varianza por paridad"):
        coherence(2, [1.0, -0.5, -0.5], [0.1, -0.1, 0.1])
    zero = coherence(2, [0.0, 0.0, 0.0], [0.03, 0.03, 0.03])
    assert zero.value == 0.0
    assert zero.sigma > 0


def _phase_counts(n: int, visibility: float, theta: float, shots: int) -> list[dict[str, int]]:
    """Cuentas de dos resultados (par e impar) con paridad ``V cos(nφ + θ)``."""
    counts = []
    for phi in parity_phases(n):
        even = round(shots * (1 + visibility * math.cos(n * phi + theta)) / 2)
        counts.append({"0" * n: even, "1" + "0" * (n - 1): shots - even})
    return counts


def test_fidelity_from_counts_with_known_components() -> None:
    population = {"000": 450, "111": 450, "010": 60, "101": 40}
    phases = _phase_counts(3, 0.7, 0.4, 4000)
    estimate = fidelity_from_counts(population, phases)
    assert estimate.populations == pytest.approx(0.9)
    assert estimate.populations_sigma == pytest.approx(math.sqrt(0.9 * 0.1 / 1000))
    assert estimate.coherence.value == pytest.approx(0.7, abs=1e-3)
    assert estimate.coherence.phase == pytest.approx(0.4, abs=2e-3)
    assert estimate.value == pytest.approx(0.8, abs=1e-3)
    low, high = estimate.interval(Z_95)
    assert low < estimate.value < high
    assert high - low == pytest.approx(2 * Z_95 * estimate.sigma)


def test_fidelity_interval_is_clipped_to_the_unit_interval() -> None:
    population = {"00": 1000}
    phases = _phase_counts(2, 1.0, 0.0, 100)
    low, high = fidelity_from_counts(population, phases).interval(Z_95)
    assert 0.0 <= low <= high <= 1.0


def test_fidelity_rejects_mismatched_data() -> None:
    with pytest.raises(ValueError, match="ancho del GHZ"):
        fidelity_from_counts({"00": 10}, [{"000": 10}] * 3)
    with pytest.raises(ValueError, match="cuentas vacías"):
        fidelity_from_counts({"00": 10}, [{"00": 0}] * 3)
    with pytest.raises(ValueError, match="se esperaban 3 paridades"):
        fidelity_from_counts({"00": 10}, [{"00": 10}] * 2)
    with pytest.raises(ValueError, match="ancho del GHZ"):
        fidelity({"00": 1.0}, [{"0": 1.0}] * 3)


def test_coherence_sigma_matches_sampling_spread() -> None:
    """La desviación típica propagada de ``C`` coincide con la dispersión de 400 repeticiones
    simuladas con muestreo binomial (semilla fija)."""
    rng = random.Random(104)  # noqa: S311 - muestreo de prueba, no criptografía
    n, shots, visibility, theta = 5, 1024, 0.6, 0.2
    phases = parity_phases(n)
    values: list[float] = []
    sigmas: list[float] = []
    for _ in range(400):
        parities: list[float] = []
        for phi in phases:
            p_even = (1 + visibility * math.cos(n * phi + theta)) / 2
            parities.append(2 * rng.binomialvariate(shots, p_even) / shots - 1)
        variances = [(1 - p * p) / shots for p in parities]
        result = coherence(n, parities, variances)
        values.append(result.value)
        sigmas.append(result.sigma)
    mean = sum(values) / len(values)
    spread = math.sqrt(sum((v - mean) ** 2 for v in values) / (len(values) - 1))
    assert mean == pytest.approx(visibility, abs=0.01)
    assert spread == pytest.approx(sum(sigmas) / len(sigmas), rel=0.15)


# --- Validación ------------------------------------------------------------------------------


def test_validate_parity_sign() -> None:
    reference = reference_probabilities(parity_circuit(2, 1))  # paridad ideal cos(4π/3) = -0.5
    good = validate_parity({"01": 700, "00": 300}, reference)
    assert good.verdict.status == "pass"
    assert good.criterion == PARITY_CRITERION
    assert good.metrics["parity"] == pytest.approx(-0.4)
    assert good.metrics["parity_ideal"] == pytest.approx(-0.5)
    assert good.metrics["parity_ci95_low"] < -0.4 < good.metrics["parity_ci95_high"] < 0
    assert good.verdict.max_error == pytest.approx(0.1)
    assert set(good.metrics) == {
        "shots",
        "parity",
        "parity_ci95_low",
        "parity_ci95_high",
        "parity_ideal",
        "tvd",
        "hellinger_fidelity",
    }
    assert validate_parity({"01": 300, "00": 700}, reference).verdict.status == "fail"
    assert validate_parity({"01": 51, "00": 49}, reference).verdict.status == "inconclusive"
    positive = reference_probabilities(parity_circuit(2, 0))  # paridad ideal 1
    assert validate_parity({"00": 600, "01": 400}, positive).verdict.status == "pass"
    assert validate_parity({"00": 400, "01": 600}, positive).verdict.status == "fail"


def test_validate_parity_rejects() -> None:
    reference = reference_probabilities(parity_circuit(2, 0))
    with pytest.raises(ValueError, match="distinto ancho"):
        validate_parity({"000": 10}, reference)
    with pytest.raises(ValueError, match="cuentas vacías"):
        validate_parity({"00": 0}, reference)


def _group(
    n: int, population: float, visibility: float, shots: int
) -> tuple[dict[str, int], list[dict[str, int]]]:
    hits = round(population * shots)
    counts = {"0" * n: hits // 2, "1" * n: hits - hits // 2, "1" + "0" * (n - 1): shots - hits}
    return counts, _phase_counts(n, visibility, 0.0, shots)


def test_validate_ghz_fidelity_verdicts() -> None:
    passing = validate_ghz_fidelity([_group(2, 0.95, 0.9, 2048), _group(3, 0.9, 0.8, 2048)])
    assert passing.criterion == GHZ_FIDELITY_CRITERION
    assert passing.verdict.status == "pass"
    assert passing.metrics["n2_fidelity"] == pytest.approx(0.925, abs=1e-3)
    assert passing.metrics["n3_fidelity_ci95_low"] > GHZ_THRESHOLD
    assert passing.verdict.max_error == pytest.approx(1 - passing.metrics["n3_fidelity"])
    assert "n = 2: F = 0.925" in passing.verdict.detail
    names = {"fidelity", "fidelity_ci95_low", "fidelity_ci95_high", "populations"}
    names |= {"coherence", "coherence_sigma", "phase"}
    assert set(passing.metrics) == {f"n{n}_{name}" for n in (2, 3) for name in names}
    # Un tamaño que falla hace fallar el experimento, aunque otro pase.
    failing = validate_ghz_fidelity([_group(2, 0.95, 0.9, 2048), _group(5, 0.5, 0.2, 2048)])
    assert failing.verdict.status == "fail"
    assert failing.metrics["n5_fidelity_ci95_high"] <= GHZ_THRESHOLD
    # Pocos disparos alrededor de 0.5: inconclusive.
    unsure = validate_ghz_fidelity([_group(2, 0.95, 0.9, 2048), _group(3, 0.6, 0.42, 64)])
    assert unsure.verdict.status == "inconclusive"


def test_fidelity_above_one_keeps_a_valid_verdict() -> None:
    """Con pocos disparos, ``F`` estimada puede pasar de 1; el error del veredicto queda en 0."""
    population = {"00": 100}
    phases = [{"00": 100}, {"01": 80, "00": 20}, {"01": 80, "00": 20}]  # paridad ideal -0.5
    result = validate_ghz_fidelity([(population, phases)])
    assert result.metrics["n2_fidelity"] > 1.0
    assert result.metrics["n2_fidelity_ci95_high"] == 1.0
    assert result.verdict.max_error == 0.0
    assert result.verdict.status == "pass"


def test_validate_ghz_fidelity_rejects() -> None:
    with pytest.raises(ValueError, match="al menos un tamaño"):
        validate_ghz_fidelity([])
    with pytest.raises(ValueError, match="repetido"):
        validate_ghz_fidelity([_group(2, 0.9, 0.9, 100), _group(2, 0.9, 0.9, 100)])


def test_mitigated_metrics_have_no_interval() -> None:
    population = reference_probabilities(ghz_circuit(3))
    phases = [reference_probabilities(parity_circuit(3, j)) for j in range(5)]
    metrics = ghz_fidelity_metrics([(population, phases)])
    assert set(metrics) == {"n3_fidelity", "n3_populations", "n3_coherence", "n3_phase"}
    assert metrics["n3_fidelity"] == pytest.approx(1.0)


# --- Experimento ghz_parity -------------------------------------------------------------------


def test_ghz_parity_is_an_approved_batch_of_28_circuits() -> None:
    experiment = EXPERIMENTS["ghz_parity"]
    assert "ghz_parity" not in CANDIDATES  # aprobado con la predicción del run 48702537154
    assert experiment.experiment_id == EXPERIMENT_ID == "ghz_parity.v1"
    assert dict(experiment.params) == {"n": [2, 3, 5, 8], "phases": [3, 5, 7, 9]}
    assert not experiment.candidate
    assert experiment.approved
    assert experiment.max_qubits == 8
    circuits = experiment.circuits()
    assert len(circuits) == 28
    expected: list[str] = []
    for n in SIZES:
        base = "bell" if n == 2 else f"ghz{n}"
        expected += [base, *(f"{base}_phi{j}" for j in range(phase_count(n)))]
    assert [c.name for c in circuits] == expected
    validators = [item.validator for item in experiment.batch]
    assert validators.count(validate_ghz) == 4
    assert validators.count(validate_parity) == 24
    assert submission_limits(experiment, 1024).max_qubits == 8
    candidate = dataclasses.replace(experiment, candidate=True)
    assert not candidate.approved
    with pytest.raises(PlanNotAllowedError, match="es candidato") as info:
        submission_limits(candidate, 1024)
    assert info.value.exit_code == 4


def test_ghz_parity_analysis_on_ideal_counts() -> None:
    experiment = EXPERIMENTS["ghz_parity"]
    references = experiment.references()
    counts = [{k: round(p * 4096) for k, p in r.items()} for r in references]
    analysis = experiment.analyze(counts)
    assert analysis is not None
    assert analysis.verdict.status == "pass"
    assert all(v.verdict.status == "pass" for v in experiment.validate(counts))
    metrics = experiment.analyze_mitigated(references)
    assert metrics is not None
    assert all(metrics[f"n{n}_fidelity"] == pytest.approx(1.0) for n in SIZES)
    with pytest.raises(ValueError, match="27 distribuciones para 28 circuitos"):
        experiment.analyze_mitigated(references[:-1])


def test_experiments_without_mitigated_analyzer() -> None:
    assert EXPERIMENTS["ghz_sizes"].analyze_mitigated([{"00": 1.0}] * 3) is None
    assert submission_limits(EXPERIMENTS["ghz8"], 2048).max_qubits == 8
