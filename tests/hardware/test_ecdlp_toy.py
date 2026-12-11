"""ECDLP de juguete en QPU (#91): validación frente al azar y experimento de la lista cerrada."""

from __future__ import annotations

import dataclasses
import itertools
import math
from collections.abc import Mapping
from typing import cast

import pytest

from umbral.core.hardware import PlanNotAllowedError
from umbral.hardware.cost import estimate_job
from umbral.hardware.experiments import (
    CANDIDATES,
    EXPERIMENTS,
    PREDICTABLE,
    _EcdlpFamily,  # pyright: ignore[reportPrivateUsage]
    get_experiment,
    get_predictable,
    submission_limits,
)
from umbral.hardware.limits import MAX_EXECUTIONS_PER_JOB, QUBIT_STAGES
from umbral.hardware.validation import (
    SIGNAL_CRITERION,
    SIGNAL_FAMILIES_CRITERION,
    validate_signal,
    validate_signal_families,
)
from umbral.research.dlp import logarithm_distribution
from umbral.research.ecdlp_toy import (
    EcdlpInstance,
    ecdlp_brute_force,
    ecdlp_bsgs,
    ecdlp_circuit,
    ecdlp_pollard_rho,
    recover_logarithm,
    success_probability,
    successful_outcomes,
)

EXPERIMENT = EXPERIMENTS["ecdlp_toy"]
FAMILIES = ("r2_t1", "r3_t2", "r4_t2", "r5_t2")
VERDICT = ("r3_t2", "r4_t2")


def _instances() -> list[tuple[str, EcdlpInstance, int]]:
    """Familia, instancia y k publicado de cada PUB, reconstruidos desde los parámetros."""
    entries = cast("list[dict[str, object]]", EXPERIMENT.params["instances"])
    return [
        (
            cast("str", entry["family"]),
            EcdlpInstance.from_params(
                cast("Mapping[str, int | str]", {k: v for k, v in entry.items() if k != "family"})
            ),
            cast("int", entry["logarithm"]),
        )
        for entry in entries
    ]


def _mixed(reference: Mapping[str, float], keep: float, shots: int) -> dict[str, int]:
    """Cuentas sintéticas: la fracción ``keep`` sigue la ideal y el resto es uniforme."""
    width = len(next(iter(reference)))
    keys = ["".join(bits) for bits in itertools.product("01", repeat=width)]
    mixed = {k: keep * reference.get(k, 0.0) + (1 - keep) / 2**width for k in keys}
    counts = {k: math.floor(p * shots) for k, p in mixed.items()}
    counts[max(mixed, key=lambda k: mixed[k])] += shots - sum(counts.values())
    return {k: v for k, v in counts.items() if v}


# --- Validación de un circuito frente al azar ---------------------------------------------


def _r4() -> tuple[dict[str, float], frozenset[str]]:
    """Referencia y resultados aceptados de r = 4, k = 1 (P_ideal = 1/2, azar 1/8)."""
    (instance,) = [i for family, i, k in _instances() if family == "r4_t2" and k == 1]
    return logarithm_distribution(4, 1, 2), successful_outcomes(instance)


def test_signal_above_chance_passes() -> None:
    reference, accepted = _r4()
    counts = _mixed(reference, 0.6, 4000)
    result = validate_signal(counts, reference, successes=accepted)
    assert result.criterion == SIGNAL_CRITERION
    assert result.verdict.status == "pass"
    metrics = result.metrics
    assert metrics["shots"] == 4000.0
    assert metrics["p_success_ideal"] == pytest.approx(0.5)
    assert metrics["uniform_baseline"] == pytest.approx(0.125)
    assert metrics["p_success"] == pytest.approx(0.125 + 0.6 * 0.375, abs=1e-3)
    assert metrics["visibility"] == pytest.approx(0.6, abs=0.01)
    assert metrics["visibility_ci95_low"] < 0.6 < metrics["visibility_ci95_high"]
    assert metrics["p_success_ci95_low"] < metrics["p_success"] < metrics["p_success_ci95_high"]
    assert 0 < metrics["tvd"] < 0.5
    assert 0 < metrics["hellinger_fidelity"] < 1
    assert result.verdict.detail.endswith(": señal sobre el azar")


def test_uniform_noise_is_indistinguishable_from_chance() -> None:
    reference, accepted = _r4()
    result = validate_signal(_mixed(reference, 0.0, 4096), reference, successes=accepted)
    assert result.verdict.status == "inconclusive"
    assert result.metrics["visibility"] == pytest.approx(0.0)
    assert result.verdict.detail.endswith("indistinguible del azar")


def test_below_chance_fails() -> None:
    """Con relajación a |0…0⟩ el resultado puede quedar bajo el azar: c = 0 nunca acierta."""
    reference, accepted = _r4()
    result = validate_signal({"0000": 900, "0101": 100}, reference, successes=accepted)
    assert result.verdict.status == "fail"
    assert result.metrics["visibility"] < 0
    assert result.verdict.detail.endswith("bajo el azar")


def test_signal_rejects_bad_input() -> None:
    reference, accepted = _r4()
    with pytest.raises(ValueError, match="distinto ancho"):
        validate_signal({"010": 10}, reference, successes=accepted)
    with pytest.raises(ValueError, match="ancho distinto"):
        validate_signal({"0101": 10}, reference, successes={"010"})
    with pytest.raises(ValueError, match="cuentas vacías"):
        validate_signal({"0101": 0}, reference, successes=accepted)
    with pytest.raises(ValueError, match="no supera el azar"):
        validate_signal({"0101": 10}, reference, successes={"0001"})


# --- Veredicto del experimento ------------------------------------------------------------


def test_only_the_verdict_families_decide() -> None:
    reference, accepted = _r4()
    good = (_mixed(reference, 0.5, 2000), reference, accepted)
    chance = (_mixed(reference, 0.0, 2000), reference, accepted)
    result = validate_signal_families([("a", [good, good]), ("b", [chance])], verdict=["a"])
    assert result.criterion == SIGNAL_FAMILIES_CRITERION
    assert result.verdict.status == "pass"
    metrics = result.metrics
    assert metrics["a_circuits"] == 2.0
    assert metrics["a_in_verdict"] == 1.0
    assert metrics["b_in_verdict"] == 0.0
    assert metrics["a_visibility"] == pytest.approx(0.5, abs=0.01)
    assert metrics["b_visibility"] == pytest.approx(0.0, abs=0.01)
    assert metrics["a_uniform_baseline"] == pytest.approx(0.125)
    assert metrics["a_p_success_ideal"] == pytest.approx(0.5)
    assert result.verdict.detail.startswith("a: P = ")
    assert result.verdict.detail.endswith("V = 0.00, sin veredicto)")
    assert (
        validate_signal_families(
            [("a", [good, chance]), ("b", [chance])], verdict=["a"]
        ).verdict.status
        == "inconclusive"
    )
    bad = ({"0000": 1000}, reference, accepted)
    assert (
        validate_signal_families(
            [("a", [good, bad]), ("b", [chance])], verdict=["a"]
        ).verdict.status
        == "fail"
    )


def test_families_reject_bad_input() -> None:
    reference, accepted = _r4()
    case = ({"0101": 10}, reference, accepted)
    with pytest.raises(ValueError, match="al menos una familia"):
        validate_signal_families([], verdict=["a"])
    with pytest.raises(ValueError, match="sin circuitos"):
        validate_signal_families([("a", [])], verdict=["a"])
    with pytest.raises(ValueError, match="repetidas"):
        validate_signal_families([("a", [case]), ("a", [case])], verdict=["a"])
    with pytest.raises(ValueError, match="familias de veredicto"):
        validate_signal_families([("a", [case])], verdict=["b"])
    with pytest.raises(ValueError, match="familias de veredicto"):
        validate_signal_families([("a", [case])], verdict=[])


# --- Experimento de la lista cerrada -----------------------------------------------------


def test_ecdlp_toy_is_approved_in_the_eight_qubit_stage() -> None:
    """Experimento nuevo en la etapa aprobada de 8 qubits: entró como candidato (solo predict) y
    se aprobó con la predicción del run 48778395580, como ``ghz_parity`` y ``qft_qpe``."""
    assert "ecdlp_toy" not in CANDIDATES
    assert get_experiment("ecdlp_toy") is EXPERIMENT is PREDICTABLE["ecdlp_toy"]
    assert get_predictable("ecdlp_toy") is EXPERIMENT
    assert EXPERIMENT.experiment_id == "ecdlp_toy.v1"
    assert not EXPERIMENT.candidate
    assert EXPERIMENT.approved
    assert EXPERIMENT.max_qubits == 8 == QUBIT_STAGES[1]
    assert not EXPERIMENT.readout_mitigation
    assert EXPERIMENT.analyzer is not None
    assert EXPERIMENT.mitigated_analyzer is None
    circuits = EXPERIMENT.circuits()
    assert [c.num_qubits for c in circuits] == [4, 6, 6, 6, 6, 6, 7, 7, 7, 7]
    assert [c.num_clbits for c in circuits] == [2, 4, 4, 4, 4, 4, 4, 4, 4, 4]
    assert all(c.name.endswith("_labels") for c in circuits)
    # Ningún mcx supera 3 controles: el adaptador de IBM los escribe como c3x en OpenQASM 2.
    assert max(len(op.qubits) for c in circuits for op in c.operations if op.gate == "mcx") == 4


def test_params_describe_every_instance_and_its_classical_solution() -> None:
    params = EXPERIMENT.params
    assert params["encoding"] == "labels"
    assert params["families"] == list(FAMILIES)
    assert params["verdict_families"] == list(VERDICT)
    instances = _instances()
    assert [(f, i.curve.name, i.generator, i.order, k) for f, i, k in instances] == [
        ("r2_t1", "E5_a1_b2", (4, 0), 2, 1),
        ("r3_t2", "E5_a4_b2", (3, 1), 3, 1),
        ("r3_t2", "E5_a4_b2", (3, 1), 3, 2),
        ("r4_t2", "E5_a1_b2", (1, 2), 4, 1),
        ("r4_t2", "E5_a1_b2", (1, 2), 4, 2),
        ("r4_t2", "E5_a1_b2", (1, 2), 4, 3),
        ("r5_t2", "E5_a3_b2", (1, 1), 5, 1),
        ("r5_t2", "E5_a3_b2", (1, 1), 5, 2),
        ("r5_t2", "E5_a3_b2", (1, 1), 5, 3),
        ("r5_t2", "E5_a3_b2", (1, 1), 5, 4),
    ]
    for _, instance, k in instances:
        curve, generator, target = instance.curve, instance.generator, instance.target
        assert instance.encoding == "labels"
        # Verificación clásica de cada instancia con los tres algoritmos.
        assert ecdlp_brute_force(curve, generator, target).logarithm == k
        assert ecdlp_bsgs(curve, generator, target).logarithm == k
        assert ecdlp_pollard_rho(curve, generator, target, seed=91).logarithm == k
        assert instance.logarithm == k
        assert curve.multiply(k, generator) == target
    assert tuple(ecdlp_circuit(i) for _, i, _ in instances) == EXPERIMENT.circuits()


def test_a_family_rejects_a_multiple_of_the_order() -> None:
    """Q = r·P es el infinito, que no es un objetivo válido."""
    family = _EcdlpFamily("r4_t2", (5, 1, 2), (1, 2), 2, (4,), verdict=True)
    with pytest.raises(ValueError, match="k = 4 da el punto del infinito"):
        family.instances()


def test_references_are_the_closed_form_and_successes_are_verified() -> None:
    for (_, instance, k), reference in zip(_instances(), EXPERIMENT.references(), strict=True):
        t, r = instance.exponent_qubits, instance.order
        ideal = logarithm_distribution(r, k, t)
        assert set(reference) <= set(ideal)
        assert all(abs(reference.get(o, 0.0) - p) < 1e-9 for o, p in ideal.items())
        accepted = successful_outcomes(instance)
        assert all(recover_logarithm(instance, int(o[:t], 2), int(o[t:], 2)) == k for o in accepted)
        p_ideal = math.fsum(reference.get(o, 0.0) for o in accepted)
        assert p_ideal == pytest.approx(success_probability(instance), abs=1e-9)
        assert p_ideal > len(accepted) / 4**t  # hay señal que medir


def test_the_analyzer_uses_the_minimal_instances_for_its_verdict() -> None:
    references = EXPERIMENT.references()
    counts = [_mixed(reference, 0.5, 4096) for reference in references]
    assert {v.verdict.status for v in EXPERIMENT.validate(counts)} == {"pass"}
    analysis = EXPERIMENT.analyze(counts)
    assert analysis is not None
    assert analysis.verdict.status == "pass"
    assert [part.split(":")[0] for part in analysis.verdict.detail.split("; ")] == list(FAMILIES)
    for family in FAMILIES:
        assert analysis.metrics[f"{family}_visibility"] == pytest.approx(0.5, abs=0.02)
        assert analysis.metrics[f"{family}_in_verdict"] == float(family in VERDICT)
    assert analysis.metrics["r5_t2_circuits"] == 4.0
    # r = 5 en el azar (lo esperado con unas 500 cz) no cambia el veredicto; r = 3 sí.
    deep = [*counts[:6], *(_mixed(r, 0.0, 4096) for r in references[6:])]
    result = EXPERIMENT.analyze(deep)
    assert result is not None
    assert result.verdict.status == "pass"
    shallow = [counts[0], *(_mixed(r, 0.0, 4096) for r in references[1:3]), *counts[3:]]
    result = EXPERIMENT.analyze(shallow)
    assert result is not None
    assert result.verdict.status == "inconclusive"
    with pytest.raises(ValueError, match="juegos de cuentas"):
        EXPERIMENT.analyze(counts[:-1])
    assert EXPERIMENT.analyzer is not None
    with pytest.raises(ValueError, match="9 resultados para un lote de 10"):
        EXPERIMENT.analyzer(counts[:-1], references[:-1])


def test_submission_rejects_readout_mitigation_and_a_candidate() -> None:
    assert submission_limits(EXPERIMENT, 4096).max_qubits == 8
    with pytest.raises(PlanNotAllowedError, match="no admite mitigación de lectura") as info:
        submission_limits(EXPERIMENT, 4096, mitigation="m3")
    assert info.value.exit_code == 4
    # Como candidato, la marca se comprueba antes que la mitigación.
    candidate = dataclasses.replace(EXPERIMENT, candidate=True)
    assert not candidate.approved
    for mitigation in ("none", "m3"):
        with pytest.raises(PlanNotAllowedError, match="ecdlp_toy es candidato") as info:
            submission_limits(candidate, 4096, mitigation=mitigation)
        assert info.value.exit_code == 4


@pytest.mark.parametrize(("shots", "seconds"), [(2048, 9.17), (4096, 16.34)])
def test_cost_of_the_batch(shots: int, seconds: float) -> None:
    estimate = estimate_job(len(EXPERIMENT.batch), shots)
    assert estimate.executions == 10 * shots <= MAX_EXECUTIONS_PER_JOB
    assert round(estimate.seconds, 2) == seconds
