"""Pruebas unitarias de ``umbral.research.grover`` (#40)."""

from __future__ import annotations

import math
from pathlib import Path

import pytest

from umbral.core.config import validate_parameters
from umbral.core.contracts import EngineOptions, EngineOutput, Experiment
from umbral.engines.reference import ReferenceEngine
from umbral.research.grover import (
    EXPERIMENT_ID,
    PROBABILITY_TOLERANCE,
    GroverExperiment,
    GroverInstance,
    grover_angle,
    grover_circuit,
    ideal_distribution,
    iteration_sweep,
    load_cases,
    measured_success_probability,
    optimal_iterations,
    success_probability,
    success_test,
)

REPO_ROOT = Path(__file__).resolve().parents[2]


def test_grover_exact_formulas_and_optimal_iterations() -> None:
    # n = 2, M = 1: theta = pi/6, k_opt = 1, P(éxito) = sin²(pi/2) = 1 exacto.
    assert math.isclose(grover_angle(2, 1), math.pi / 6, abs_tol=1e-15)
    assert optimal_iterations(2, 1) == 1
    assert math.isclose(success_probability(2, 1, 1), 1.0, abs_tol=1e-15)
    assert math.isclose(success_probability(2, 1, 0), 0.25, abs_tol=1e-15)

    # n = 3, M = 2: equivale en proporción a M/N = 1/4 => k_opt = 1, P = 1.
    assert optimal_iterations(3, 2) == 1
    assert math.isclose(success_probability(3, 2, 1), 1.0, abs_tol=1e-15)

    # Si M > N/2, 0 iteraciones ya supera el 50 %.
    assert optimal_iterations(2, 3) == 0
    assert math.isclose(success_probability(2, 3, 0), 0.75, abs_tol=1e-15)


def test_instance_validation_and_roundtrip_params() -> None:
    inst = GroverInstance.optimal(4, [11, 2])
    assert inst.marked == (2, 11)
    assert inst.iterations == optimal_iterations(4, 2)
    assert inst.marked_bitstrings == frozenset({"0010", "1011"})
    params = inst.to_params()
    assert GroverInstance.from_params(params) == inst
    assert GroverInstance.from_params({"num_qubits": 4, "marked": [2, 11]}) == inst

    with pytest.raises(ValueError, match="duplicados"):
        GroverInstance(3, (1, 1), 1)
    with pytest.raises(ValueError, match="elementos"):
        GroverInstance(2, (0, 1, 2, 3), 0)
    with pytest.raises(ValueError, match=r"\[0, 4\)"):
        GroverInstance(2, (4,), 1)
    with pytest.raises(ValueError, match="iterations"):
        GroverInstance(2, (1,), -1)


def test_iteration_sweep_matches_circuit_oscillation() -> None:
    sweep = iteration_sweep(3, [5], max_iterations=4)
    assert [inst.iterations for inst in sweep] == [0, 1, 2, 3, 4]
    ref = ReferenceEngine()
    probs = [
        measured_success_probability(
            inst, ref.run(grover_circuit(inst), EngineOptions("statevector"), seed=0)
        )
        for inst in sweep
    ]
    for inst, p_sim in zip(sweep, probs, strict=True):
        assert abs(p_sim - inst.theoretical_success_probability) < PROBABILITY_TOLERANCE
    # En n=3, M=1 el máximo está en k=2 y k=3 sobrepasa el pico.
    assert probs[2] > probs[1] > probs[0]
    assert probs[3] < probs[2]


def test_ideal_distribution_and_experiment_protocol() -> None:
    exp = GroverExperiment()
    assert isinstance(exp, Experiment)
    assert exp.id == EXPERIMENT_ID

    inst = GroverInstance(3, (2, 5), 1)
    dist = ideal_distribution(inst)
    assert math.isclose(math.fsum(dist.values()), 1.0, abs_tol=1e-12)
    assert math.isclose(dist["010"] + dist["101"], inst.theoretical_success_probability)

    validated = validate_parameters(exp, inst.to_params())
    circuit = exp.build(validated)
    out = ReferenceEngine().run(circuit, EngineOptions("statevector"), seed=0)
    verdict = exp.validate(validated, out)
    assert verdict.passed
    assert verdict.max_error is not None
    assert verdict.max_error < PROBABILITY_TOLERANCE

    bad = EngineOutput(probabilities={"000": 1.0})
    assert exp.validate(validated, bad).status == "fail"

    counts_out = ReferenceEngine().run(circuit, EngineOptions("statevector", shots=4096), seed=40)
    assert counts_out.counts is not None
    assert success_test(inst, counts_out.counts).consistent
    assert exp.validate(validated, counts_out).passed


def test_load_cases_reads_repository_toml_and_rejects_bad_toml() -> None:
    cases = load_cases((REPO_ROOT / "experiments" / "grover.toml").read_text(encoding="utf-8"))
    assert len(cases) >= 7
    assert cases[0].instance.num_qubits == 2
    assert cases[0].instance.marked == (3,)
    with pytest.raises(ValueError, match=r"id = 'grover\.v1'"):
        load_cases('[experiment]\nid = "otra.v1"\n')
    with pytest.raises(ValueError, match="claves desconocidas"):
        load_cases(
            '[experiment]\nid = "grover.v1"\n[[case]]\nnum_qubits = 2\nmarked = [1]\nfoo = 1\n'
        )
