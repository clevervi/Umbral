"""Experimento GHZ, lista cerrada de QPU, métricas y veredicto (#87)."""

from __future__ import annotations

import math

import pytest
from hypothesis import given
from hypothesis import strategies as st

from umbral.core.contracts import EngineOptions, EngineOutput, Experiment
from umbral.engines.reference import ReferenceEngine
from umbral.hardware.experiments import EXPERIMENTS, get_experiment, reference_probabilities
from umbral.hardware.limits import MAX_QUBITS
from umbral.hardware.validation import (
    hellinger_fidelity,
    total_variation,
    validate_ghz,
    wilson_interval,
)
from umbral.research.entanglement import (
    GHZExperiment,
    ghz_circuit,
    ideal_distribution,
)

# --- Experimento ghz.v1 ------------------------------------------------------------------------


@pytest.mark.parametrize("n", [2, 3, 5, 8])
def test_ghz_circuit_shape(n: int) -> None:
    circuit = ghz_circuit(n)
    assert circuit.num_qubits == n
    assert circuit.num_clbits == n
    assert circuit.name == ("bell" if n == 2 else f"ghz{n}")
    assert circuit.count_ops() == {"h": 1, "cx": n - 1, "measure": n}


@pytest.mark.parametrize("n", [0, 1, 13, True])
def test_ghz_rejects_sizes(n: int) -> None:
    with pytest.raises(ValueError, match=r"ghz\.v1"):
        ghz_circuit(n)


@pytest.mark.parametrize("n", [2, 3, 4, 5, 6])
def test_reference_engine_reproduces_analytic_ghz(n: int) -> None:
    experiment = GHZExperiment()
    assert isinstance(experiment, Experiment)
    params = {"n": n}
    output = ReferenceEngine().run(
        experiment.build(params), EngineOptions("statevector", "complex128"), seed=0
    )
    verdict = experiment.validate(params, output)
    assert verdict.passed, verdict.detail
    assert reference_probabilities(ghz_circuit(n)) == pytest.approx(ideal_distribution(n))


def test_ghz_validate_detects_wrong_distribution() -> None:
    output = EngineOutput(probabilities={"00": 0.25, "01": 0.25, "10": 0.25, "11": 0.25})
    verdict = GHZExperiment().validate({"n": 2}, output)
    assert verdict.status == "fail"
    assert verdict.max_error == pytest.approx(0.25)


def test_ghz_validate_without_probabilities_is_inconclusive() -> None:
    verdict = GHZExperiment().validate({"n": 2}, EngineOutput(counts={"00": 3}))
    assert verdict.status == "inconclusive"


@pytest.mark.parametrize("params", [{}, {"n": "2"}, {"n": 20}])
def test_ghz_params_are_validated(params: dict[str, object]) -> None:
    with pytest.raises(ValueError, match=r"ghz\.v1"):
        GHZExperiment().build(params)  # type: ignore[arg-type]


def test_parameters_schema_matches_limits() -> None:
    schema = GHZExperiment().parameters_schema()
    assert schema["required"] == ["n"]


# --- Lista cerrada ----------------------------------------------------------------------------


def test_closed_list() -> None:
    assert tuple(EXPERIMENTS) == ("bell", "ghz3", "ghz5")
    for key, experiment in EXPERIMENTS.items():
        circuit = experiment.circuit()
        assert experiment.key == key
        assert experiment.experiment_id == "ghz.v1"
        assert circuit.num_qubits <= MAX_QUBITS
        assert circuit.num_clbits == circuit.num_qubits
        assert math.isclose(sum(experiment.reference().values()), 1.0)


@pytest.mark.parametrize("key", ["", "BELL", "ghz12", "grover", "../bell", "bell; rm -rf /"])
def test_unknown_experiment_is_rejected(key: str) -> None:
    with pytest.raises(ValueError, match="no permitido"):
        get_experiment(key)


def test_params_are_frozen() -> None:
    with pytest.raises(TypeError):
        EXPERIMENTS["bell"].params["n"] = 3  # type: ignore[index]


# --- Métricas ---------------------------------------------------------------------------------

BELL = {"00": 0.5, "11": 0.5}


def test_metrics_of_ideal_counts() -> None:
    counts = {"00": 512, "11": 512}
    assert total_variation(counts, BELL) == 0.0
    assert hellinger_fidelity(counts, BELL) == pytest.approx(1.0)


def test_metrics_of_uniform_counts() -> None:
    counts = {"00": 256, "01": 256, "10": 256, "11": 256}
    assert total_variation(counts, BELL) == pytest.approx(0.5)
    assert hellinger_fidelity(counts, BELL) == pytest.approx(0.5)


def test_metrics_of_disjoint_counts() -> None:
    counts = {"01": 10, "10": 10}
    assert total_variation(counts, BELL) == pytest.approx(1.0)
    assert hellinger_fidelity(counts, BELL) == 0.0


def test_metrics_reject_width_mismatch_and_empty() -> None:
    with pytest.raises(ValueError, match="ancho"):
        total_variation({"000": 1}, BELL)
    with pytest.raises(ValueError, match="vacías"):
        total_variation({"00": 0}, BELL)


@given(st.dictionaries(st.sampled_from(["00", "01", "10", "11"]), st.integers(0, 50), min_size=1))
def test_metric_bounds(counts: dict[str, int]) -> None:
    if sum(counts.values()) == 0:
        return
    assert 0.0 <= total_variation(counts, BELL) <= 1.0
    assert 0.0 <= hellinger_fidelity(counts, BELL) <= 1.0


@pytest.mark.parametrize(
    ("successes", "trials", "low", "high"),
    [(50, 100, 0.4038, 0.5962), (0, 10, 0.0, 0.2775), (10, 10, 0.7225, 1.0)],
)
def test_wilson_interval_known_values(successes: int, trials: int, low: float, high: float) -> None:
    lo, hi = wilson_interval(successes, trials)
    assert lo == pytest.approx(low, abs=1e-4)
    assert hi == pytest.approx(high, abs=1e-4)


@given(st.integers(1, 5000).flatmap(lambda n: st.tuples(st.integers(0, n), st.just(n))))
def test_wilson_contains_estimate(pair: tuple[int, int]) -> None:
    successes, trials = pair
    low, high = wilson_interval(successes, trials)
    assert 0.0 <= low <= successes / trials <= high <= 1.0


@pytest.mark.parametrize(("successes", "trials"), [(1, 0), (-1, 5), (6, 5)])
def test_wilson_rejects_invalid(successes: int, trials: int) -> None:
    with pytest.raises(ValueError, match="wilson"):
        wilson_interval(successes, trials)


# --- Veredicto GHZ ----------------------------------------------------------------------------


def test_verdict_pass_with_realistic_noise() -> None:
    validation = validate_ghz({"00": 470, "11": 450, "01": 52, "10": 52}, BELL)
    assert validation.verdict.status == "pass"
    assert validation.metrics["p_ideal"] == pytest.approx(920 / 1024)
    assert validation.metrics["uniform_baseline"] == 0.5
    assert validation.verdict.max_error == pytest.approx(validation.metrics["tvd"])


def test_verdict_fail_for_uniform_noise() -> None:
    counts = {format(i, "03b"): 128 for i in range(8)}
    validation = validate_ghz(counts, {"000": 0.5, "111": 0.5})
    assert validation.verdict.status == "fail"
    assert validation.metrics["uniform_baseline"] == 0.25


def test_verdict_inconclusive_with_few_shots() -> None:
    validation = validate_ghz({"00": 3, "11": 3, "01": 2, "10": 2}, BELL)
    assert validation.verdict.status == "inconclusive"


def test_validate_ghz_requires_ghz_reference() -> None:
    with pytest.raises(ValueError, match="GHZ"):
        validate_ghz({"00": 1}, {"00": 1.0})


def test_validation_serializes_for_the_record() -> None:
    data = validate_ghz({"00": 600, "11": 424}, BELL).to_dict()
    assert data["verdict"] == {
        "status": "pass",
        "detail": data["verdict"]["detail"],  # type: ignore[index]
        "max_error": pytest.approx(0.0859375),
    }
    assert "Wilson" in str(data["criterion"])
