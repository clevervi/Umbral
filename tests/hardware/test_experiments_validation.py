"""Experimento GHZ, lista cerrada de QPU (lotes de circuitos), métricas y veredicto (#87, #96)."""

from __future__ import annotations

import math

import pytest
from hypothesis import given
from hypothesis import strategies as st

from umbral.core.contracts import EngineOptions, EngineOutput, Experiment, Verdict
from umbral.engines.ir import CircuitBuilder
from umbral.engines.reference import ReferenceEngine
from umbral.hardware.experiments import (
    EXPERIMENTS,
    BatchCircuit,
    HardwareExperiment,
    get_experiment,
    reference_probabilities,
)
from umbral.hardware.limits import MAX_CIRCUITS, MAX_QUBITS
from umbral.hardware.validation import (
    HardwareValidation,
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
    assert tuple(EXPERIMENTS) == (
        "bell", "ghz3", "ghz5", "ghz_sizes", "ghz8", "ghz_parity", "qft_qpe", "ecdlp_toy",
        "reversible_pieces", "error_sources_idle", "error_sources_gates",
        "error_sources_followup", "error_sources_rb", "error_sources_ramsey",
    )  # fmt: skip
    ids = {
        "ghz_parity": "ghz_parity.v1",
        "qft_qpe": "qft_qpe.v1",
        "ecdlp_toy": "ecdlp_toy.v1",
        "reversible_pieces": "reversible_pieces.v1",
        "error_sources_idle": "error_sources_idle.v1",
        "error_sources_gates": "error_sources_gates.v1",
        "error_sources_followup": "error_sources_followup.v1",
        "error_sources_rb": "error_sources_rb.v1",
        "error_sources_ramsey": "error_sources_ramsey.v1",
    }
    for key, experiment in EXPERIMENTS.items():
        assert experiment.key == key
        assert experiment.experiment_id == ids.get(key, "ghz.v1")
        assert 1 <= len(experiment.batch) <= MAX_CIRCUITS
        circuits = experiment.circuits()
        assert len(circuits) == len(experiment.batch)
        for circuit, reference in zip(circuits, experiment.references(), strict=True):
            assert circuit.num_qubits <= experiment.max_qubits
            if key in {"qft_qpe", "ecdlp_toy"}:  # no miden el objetivo ni el registro de punto
                assert 1 <= circuit.num_clbits <= circuit.num_qubits
            else:
                assert circuit.num_clbits == circuit.num_qubits
            assert math.isclose(sum(reference.values()), 1.0)


def test_single_circuit_experiments_keep_their_circuit() -> None:
    for key, n in (("bell", 2), ("ghz3", 3), ("ghz5", 5), ("ghz8", 8)):
        (circuit,) = EXPERIMENTS[key].circuits()
        assert circuit == ghz_circuit(n)
        assert dict(EXPERIMENTS[key].params) == {"n": n}


def test_ghz_sizes_is_one_batch_of_three_ghz() -> None:
    experiment = EXPERIMENTS["ghz_sizes"]
    assert dict(experiment.params) == {"n": [2, 3, 5]}
    assert [c.name for c in experiment.circuits()] == ["bell", "ghz3", "ghz5"]
    assert [ideal_distribution(n) for n in (2, 3, 5)] == [
        pytest.approx(r) for r in experiment.references()
    ]
    counts = [{"00": 60, "11": 40}, {"000": 45, "111": 45, "010": 10}, {"00000": 10, "10101": 90}]
    verdicts = [v.verdict.status for v in experiment.validate(counts)]
    assert verdicts == ["pass", "pass", "fail"]
    assert experiment.analyze(counts) is None  # sin veredicto de experimento


def _toy(build_count: int = 2, analyzer: object = None) -> HardwareExperiment:
    def item(name: str) -> BatchCircuit:
        return BatchCircuit(
            build=lambda: CircuitBuilder(1, 1, name=name).x(0).measure(0, 0).build(),
            validator=lambda counts, ref: HardwareValidation(
                "c", {"n": float(sum(counts.values()))}, Verdict("pass", "ok")
            ),
        )

    return HardwareExperiment(
        key="toy",
        experiment_id="toy.v1",
        params={},
        description="juguete",
        batch=tuple(item(f"x{i}") for i in range(build_count)),
        analyzer=analyzer,  # type: ignore[arg-type]
    )


def test_batch_validation_needs_one_counts_per_circuit() -> None:
    experiment = _toy()
    assert len(experiment.validate([{"1": 3}, {"1": 4}])) == 2
    with pytest.raises(ValueError, match="1 juegos de cuentas para 2 circuitos"):
        experiment.validate([{"1": 3}])


def test_batch_analyzer_sees_all_counts_and_references() -> None:
    seen: list[object] = []

    def analyzer(counts: object, references: object) -> HardwareValidation:
        seen.append((counts, references))
        return HardwareValidation("todo", {"k": 1.0}, Verdict("pass", "ok"))

    experiment = _toy(analyzer=analyzer)
    analysis = experiment.analyze([{"1": 3}, {"1": 4}])
    assert analysis is not None
    assert analysis.criterion == "todo"
    assert seen == [([{"1": 3}, {"1": 4}], ({"1": 1.0}, {"1": 1.0}))]
    with pytest.raises(ValueError, match="juegos de cuentas"):
        experiment.analyze([{"1": 3}])


def test_batch_size_and_names_are_checked() -> None:
    with pytest.raises(ValueError, match="entre 1 y"):
        _toy(build_count=0)
    with pytest.raises(ValueError, match="entre 1 y"):
        _toy(build_count=MAX_CIRCUITS + 1)
    repeated = HardwareExperiment(
        key="rep",
        experiment_id="toy.v1",
        params={},
        description="repetido",
        batch=(_toy().batch[0], _toy().batch[0]),
    )
    with pytest.raises(ValueError, match="repetidos"):
        repeated.circuits()


def test_batch_rejects_circuits_over_the_qubit_limit() -> None:
    big = HardwareExperiment(
        key="big",
        experiment_id="ghz.v1",
        params={"n": MAX_QUBITS + 1},
        description="demasiado grande",
        batch=(BatchCircuit(lambda: ghz_circuit(MAX_QUBITS + 1), validate_ghz),),
    )
    with pytest.raises(ValueError, match="superan"):
        big.circuits()


def test_shots_marks_default_to_4096_and_the_batch_takes_the_minimum() -> None:
    assert {e.max_shots for e in EXPERIMENTS.values()} == {4096}  # ninguno marcado todavía
    marked = BatchCircuit(lambda: ghz_circuit(3), validate_ghz, max_shots=16384)
    mixed = HardwareExperiment(
        key="mixed",
        experiment_id="ghz.v1",
        params={},
        description="un circuito marcado y otro no",
        batch=(marked, BatchCircuit(lambda: ghz_circuit(2), validate_ghz, max_shots=8192)),
    )
    assert mixed.max_shots == 8192
    for bad in (1024, 5000, 32768):
        with pytest.raises(ValueError, match="max_shots"):
            BatchCircuit(lambda: ghz_circuit(2), validate_ghz, max_shots=bad)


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
