"""Piezas de aritmética reversible en QPU (#135): validación determinista frente al azar y a las
nulas, y experimento ``reversible_pieces`` de la lista cerrada."""

from __future__ import annotations

import dataclasses
import importlib
from collections.abc import Mapping
from typing import Any, cast

import pytest

from umbral.core.hardware import PlanNotAllowedError
from umbral.hardware.cost import estimate_job
from umbral.hardware.experiments import (
    CANDIDATES,
    EXPERIMENTS,
    PREDICTABLE,
    get_experiment,
    get_predictable,
    submission_limits,
)
from umbral.hardware.limits import MAX_EXECUTIONS_PER_JOB, QUBIT_STAGES
from umbral.hardware.validation import (
    REVERSIBLE_CRITERION,
    REVERSIBLE_FAMILIES_CRITERION,
    ReversibleTarget,
    validate_reversible,
    validate_reversible_families,
)
from umbral.research.reversible_pieces import EXPERIMENT_ID, fold_operation, piece_outcomes

EXPERIMENT = EXPERIMENTS["reversible_pieces"]
NAMES = (
    "mod_double_p3_x1",
    "mod_double_p3_x2",
    "add_n2_a1_b2",
    "add_n2_a3_b1",
    "add_n2_a2_b3",
    "mod_double_p3_zero_x0",
)
MAX_CZ = 120
"""Límite práctico de ``cz`` tras transpilar que fija el Issue (#89 midió m½ ≈ 81)."""

# Objetivo de x = 2 en la duplicación con p = 3: 8 bits, resultado en (2, 0, 1).
TARGET = ReversibleTarget(
    expected="00100000",
    nulls={"identity": "01000000", "relaxation": "00000000"},
    result=(2, 0, 1),
    ancillas=(3, 4, 5, 6, 7),
)
REFERENCE = {"00100000": 1.0}


# --- Un circuito ----------------------------------------------------------------------------


def test_a_mostly_correct_circuit_passes() -> None:
    counts = {"00100000": 600, "01000000": 100, "00000000": 100, "00100001": 200}
    validation = validate_reversible(counts, REFERENCE, target=TARGET)
    assert validation.criterion == REVERSIBLE_CRITERION
    assert validation.verdict.status == "pass"
    m = validation.metrics
    assert m["p_exact"] == pytest.approx(0.6)
    assert m["p_exact_ci99_low"] < 0.6 < m["p_exact_ci99_high"]
    assert m["uniform_baseline"] == 1 / 256
    assert m["visibility"] == pytest.approx((0.6 - 1 / 256) / (1 - 1 / 256))
    assert m["p_null_identity"] == pytest.approx(0.1)
    assert m["p_null_relaxation"] == pytest.approx(0.1)
    assert m["nulls"] == 2
    # La última cadena tiene el resultado bien y una ancilla sucia.
    assert m["p_result"] == pytest.approx(0.8)
    assert m["p_ancillas_clean"] == pytest.approx(0.8)
    assert m["p_operands"] == 1.0  # sin operandos aparte del resultado


def test_a_null_that_beats_the_correct_outcome_fails() -> None:
    counts = {"00100000": 100, "01000000": 700, "11111111": 200}
    validation = validate_reversible(counts, REFERENCE, target=TARGET)
    assert validation.verdict.status == "fail"
    assert "nula" in validation.verdict.detail


def test_a_null_as_likely_as_the_correct_outcome_is_inconclusive() -> None:
    counts = {"00100000": 400, "00000000": 400, "11111111": 200}
    assert validate_reversible(counts, REFERENCE, target=TARGET).verdict.status == "inconclusive"


def test_chance_level_fails() -> None:
    counts = {format(i, "08b"): 4 for i in range(256)}
    validation = validate_reversible(counts, REFERENCE, target=TARGET)
    assert validation.verdict.status in {"fail", "inconclusive"}
    assert validation.metrics["visibility"] == pytest.approx(0.0, abs=1e-12)


def test_target_rejects_bad_definitions() -> None:
    with pytest.raises(ValueError, match="coincide"):
        ReversibleTarget("01", {"identity": "01"}, (0,), ())
    with pytest.raises(ValueError, match="ancho"):
        ReversibleTarget("01", {"identity": "011"}, (0,), ())
    with pytest.raises(ValueError, match="no válida"):
        ReversibleTarget("0a", {}, (0,), ())
    with pytest.raises(ValueError, match="repetidas"):
        ReversibleTarget("01", {}, (0,), (0,))
    with pytest.raises(ValueError, match="fuera"):
        ReversibleTarget("01", {}, (2,), ())


def test_validate_rejects_bad_counts() -> None:
    with pytest.raises(ValueError, match="bits"):
        validate_reversible({"001": 1}, {"001": 1.0}, target=TARGET)
    with pytest.raises(ValueError, match="azar"):
        validate_reversible({"00100000": 1}, {"11111111": 1.0}, target=TARGET)


# --- Familias -------------------------------------------------------------------------------


def test_only_the_verdict_families_decide() -> None:
    good = ({"00100000": 900, "00000000": 100}, REFERENCE, TARGET)
    bad = ({"00100000": 100, "00000000": 900}, REFERENCE, TARGET)
    passing = validate_reversible_families([("v", [good]), ("s", [bad])], verdict=["v"])
    assert passing.criterion == REVERSIBLE_FAMILIES_CRITERION
    assert passing.verdict.status == "pass"
    assert passing.metrics["s_in_verdict"] == 0
    assert passing.metrics["s_p_exact"] == pytest.approx(0.1)
    failing = validate_reversible_families([("v", [good, bad])], verdict=["v"])
    assert failing.verdict.status == "fail"
    assert failing.metrics["v_p_exact"] == pytest.approx(0.5)


def test_families_reject_bad_input() -> None:
    good = ({"00100000": 10}, REFERENCE, TARGET)
    with pytest.raises(ValueError, match="al menos"):
        validate_reversible_families([], verdict=["v"])
    with pytest.raises(ValueError, match="repetidas"):
        validate_reversible_families([("v", [good]), ("v", [good])], verdict=["v"])
    with pytest.raises(ValueError, match="veredicto"):
        validate_reversible_families([("v", [good])], verdict=["w"])
    with pytest.raises(ValueError, match="sin circuitos"):
        validate_reversible_families([("v", [])], verdict=["v"])


# --- El candidato ---------------------------------------------------------------------------


def test_reversible_pieces_is_approved_in_the_eight_qubit_stage() -> None:
    """Entró como candidato (solo predict) y se aprobó con la predicción del run 48915674143."""
    assert "reversible_pieces" not in CANDIDATES
    assert get_experiment("reversible_pieces") is EXPERIMENT is PREDICTABLE["reversible_pieces"]
    assert get_predictable("reversible_pieces") is EXPERIMENT
    assert EXPERIMENT.experiment_id == EXPERIMENT_ID
    assert not EXPERIMENT.candidate
    assert EXPERIMENT.approved
    assert EXPERIMENT.max_qubits == QUBIT_STAGES[1] == 8
    assert not EXPERIMENT.readout_mitigation
    assert tuple(c.name for c in EXPERIMENT.circuits()) == NAMES
    assert [c.num_qubits for c in EXPERIMENT.circuits()] == [8, 8, 5, 5, 5, 8]


def test_submission_rejects_readout_mitigation_and_a_candidate() -> None:
    assert submission_limits(EXPERIMENT, 4096).max_qubits == 8
    with pytest.raises(PlanNotAllowedError, match="no admite mitigación") as info:
        submission_limits(EXPERIMENT, 4096, mitigation="m3")
    assert info.value.exit_code == 4
    candidate = dataclasses.replace(EXPERIMENT, candidate=True)
    for mitigation in ("none", "m3"):
        with pytest.raises(PlanNotAllowedError, match="reversible_pieces es candidato") as info:
            submission_limits(candidate, 4096, mitigation=mitigation)
        assert info.value.exit_code == 4


def test_references_are_deterministic_and_match_the_oracle() -> None:
    params = cast("list[dict[str, Any]]", EXPERIMENT.params["circuits"])
    assert [entry["name"] for entry in params] == list(NAMES)
    assert EXPERIMENT.params["verdict_families"] == ["mod_double_p3"]
    assert EXPERIMENT.params["construction"] == "partial_evaluation"
    for entry, reference in zip(params, EXPERIMENT.references(), strict=True):
        assert reference == {entry["expected"]: pytest.approx(1.0)}
        folded = fold_operation(entry["operation"], entry["p"])
        outcomes = piece_outcomes(folded, cast("Mapping[str, int]", entry["inputs"]))
        assert outcomes.expected == entry["expected"]
        assert outcomes.nulls == entry["nulls"]


def test_the_ideal_counts_pass_and_the_analyzer_reports_every_family() -> None:
    counts = [{next(iter(reference)): 4096} for reference in EXPERIMENT.references()]
    assert all(v.verdict.status == "pass" for v in EXPERIMENT.validate(counts))
    analysis = EXPERIMENT.analyze(counts)
    assert analysis is not None
    assert analysis.verdict.status == "pass"
    for family in ("mod_double_p3", "add_n2", "mod_double_p3_zero"):
        assert analysis.metrics[family + "_p_exact"] == 1.0
    assert analysis.metrics["mod_double_p3_in_verdict"] == 1
    assert analysis.metrics["add_n2_in_verdict"] == 0


def test_relaxation_to_zero_does_not_pass_the_verdict() -> None:
    """Si todo cae a 0…0, x = 0 lo parecería correcto, pero no da veredicto."""
    counts = [{"0" * len(next(iter(r))): 4096} for r in EXPERIMENT.references()]
    analysis = EXPERIMENT.analyze(counts)
    assert analysis is not None
    assert analysis.verdict.status == "fail"


@pytest.mark.parametrize(("shots", "seconds"), [(2048, 6.30), (4096, 10.60)])
def test_cost_of_the_batch(shots: int, seconds: float) -> None:
    estimate = estimate_job(len(EXPERIMENT.batch), shots)
    assert estimate.executions == 6 * shots <= MAX_EXECUTIONS_PER_JOB
    assert round(estimate.seconds, 2) == seconds


def test_every_circuit_stays_under_the_cz_limit_on_a_heron_backend() -> None:
    """Con el adaptador real (OpenQASM 2, optimización 1, semilla 0) y el layout compartido del
    circuito más ancho, como compila el ciclo de vida, en el ``FakeMarrakesh`` del SDK."""
    fake_provider = pytest.importorskip("qiskit_ibm_runtime.fake_provider")
    sdk = importlib.import_module("umbral.hardware.ibm").QiskitIBMSdk()
    backend = fake_provider.FakeMarrakesh()
    circuits = EXPERIMENT.circuits()
    widest = max(circuits, key=lambda c: c.num_qubits)
    layout = sdk.transpile(widest, backend).initial_layout
    cz = [sdk.transpile(c, backend, layout[: c.num_qubits]).ops.get("cz", 0) for c in circuits]
    assert max(cz) <= MAX_CZ, cz
