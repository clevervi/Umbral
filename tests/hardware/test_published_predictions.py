"""Predicciones con ruido publicadas en ``docs/research/noise-predictions/`` (#102).

Cada etapa de qubits por encima de la primera se aprueba con la predicción del experimento que
la usa. Se comprueba que cada registro publicado es un ``noise_prediction`` válido y canónico,
sin el CRN de la instancia, de clase ``simulated``, con la referencia y el veredicto de cada
circuito recalculables desde sus cuentas esperadas, y que el informe
``docs/research/noise-predictions.md`` lo cita. También que cada etapa aprobada por encima de
:data:`~umbral.hardware.limits.MAX_QUBITS`, y cada experimento que la usa, tiene una predicción
publicada que pasa: la del experimento completo si tiene analizador (#104) y, si no, la de todos
sus circuitos. Lo mismo para cada experimento nuevo que entró como candidato en una etapa ya
aprobada (#104, #89, #91, #135). Con Qiskit Aer instalado (job de hardware del CI), la distribución
predicha se reproduce desde la calibración y el QASM transpilado guardados.
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from pathlib import Path
from typing import Any

import pytest

from umbral.core.prediction_record import dumps_noise_prediction, loads_noise_prediction
from umbral.hardware.experiments import EXPERIMENTS, PREDICTABLE, reference_probabilities
from umbral.hardware.limits import MAX_QUBITS, PREDICT_MAX_QUBITS, QUBIT_STAGES
from umbral.hardware.noise import expected_counts, noisy_distribution

ROOT = Path(__file__).resolve().parents[2]
PREDICTIONS_DIR = ROOT / "docs" / "research" / "noise-predictions"
REPORT = ROOT / "docs" / "research" / "noise-predictions.md"
RECORDS = sorted(PREDICTIONS_DIR.glob("noise-prediction-*.json"))
APPROVED_CANDIDATES = (
    "ghz_parity",
    "qft_qpe",
    "ecdlp_toy",
    "reversible_pieces",
    "error_sources_idle",
    "error_sources_gates",
    "error_sources_followup",
    "error_sources_rb",
    "error_sources_ramsey",
)
"""Experimentos que entraron como candidatos en una etapa ya aprobada y se aprobaron con su
predicción (METHODOLOGY §2): ``qft_qpe`` (#89) está en la etapa de 5 qubits; ``ghz_parity`` (#104),
``ecdlp_toy`` (#91) y ``reversible_pieces`` (#135), en la de 8; ``error_sources_idle``,
``error_sources_gates``, ``error_sources_followup``, ``error_sources_rb`` y
``error_sources_ramsey`` (#140/#214), en la de 5."""


def _load(path: Path) -> dict[str, Any]:
    return loads_noise_prediction(path.read_text(encoding="utf-8"))


def _assert_same_validation(recomputed: Mapping[str, Any], stored: Mapping[str, Any]) -> None:
    """Mismo criterio, estado y detalle; cifras iguales a 1e-12. La referencia ideal sale de
    NumPy y sus últimos bits cambian con la CPU (``max_error`` difirió en 1e-16 entre el runner
    que predijo y el de CI), así que las cifras no se comparan bit a bit."""
    assert recomputed["criterion"] == stored["criterion"]
    assert recomputed["verdict"]["status"] == stored["verdict"]["status"]
    assert recomputed["verdict"]["detail"] == stored["verdict"]["detail"]
    expected_error = stored["verdict"]["max_error"]
    if expected_error is None:
        assert recomputed["verdict"]["max_error"] is None
    else:
        assert math.isclose(recomputed["verdict"]["max_error"], expected_error, rel_tol=1e-12)
    assert set(recomputed["metrics"]) == set(stored["metrics"])
    for name, value in recomputed["metrics"].items():
        assert math.isclose(value, stored["metrics"][name], rel_tol=1e-12, abs_tol=1e-15)


def _passes(record: dict[str, Any]) -> bool:
    """Si la predicción aprueba el experimento: su veredicto completo (``analysis``) si lo tiene;
    si no, el de cada circuito."""
    if record.get("analysis"):
        return record["analysis"]["verdict"]["status"] == "pass"
    verdicts = [c["predicted"]["validation"]["verdict"]["status"] for c in record["circuits"]]
    return all(status == "pass" for status in verdicts)


def test_there_is_at_least_one_published_prediction() -> None:
    assert RECORDS, "falta al menos una predicción con ruido publicada"


@pytest.mark.parametrize("path", RECORDS, ids=lambda p: p.stem)
def test_prediction_is_valid_canonical_and_named_by_run_id(path: Path) -> None:
    text = path.read_text(encoding="utf-8")
    record = loads_noise_prediction(text)
    assert dumps_noise_prediction(record) == text
    assert path.name == f"noise-prediction-{record['run_id']}.json"


@pytest.mark.parametrize("path", RECORDS, ids=lambda p: p.stem)
def test_prediction_is_simulated_on_a_physical_backend_of_the_open_plan(path: Path) -> None:
    text = path.read_text(encoding="utf-8").lower()
    assert "crn:" not in text
    assert "bluemix" not in text
    record = _load(path)
    assert record["evidence"] == {"class": "simulated"}
    assert record["backend"]["simulator"] is False
    assert record["provider"]["plan"] == "open"
    assert record["provider"]["pricing_type"] == "free"
    assert all(c["predicted"]["evidence_class"] == "simulated" for c in record["circuits"])


@pytest.mark.parametrize("path", RECORDS, ids=lambda p: p.stem)
def test_reference_and_verdict_recompute_from_expected_counts(path: Path) -> None:
    record = _load(path)
    experiment = PREDICTABLE[record["experiment"]]
    assert record["experiment_id"] == experiment.experiment_id
    assert record["params"] == experiment.params
    circuits = experiment.circuits()
    assert [c["name"] for c in record["circuits"]] == [c.name for c in circuits]
    shots = record["execution"]["shots"]
    for entry, item, circuit in zip(record["circuits"], experiment.batch, circuits, strict=True):
        reference = reference_probabilities(circuit)
        stored = entry["reference"]["probabilities"]
        assert set(stored) == set(reference)
        assert all(math.isclose(stored[k], reference[k], abs_tol=1e-12) for k in reference)

        predicted = entry["predicted"]
        assert expected_counts(predicted["probabilities"], shots) == predicted["expected_counts"]
        recomputed = item.validator(predicted["expected_counts"], reference)
        _assert_same_validation(recomputed.to_dict(), predicted["validation"])
    analysis = experiment.analyze([c["predicted"]["expected_counts"] for c in record["circuits"]])
    stored_analysis = record.get("analysis")
    assert (analysis is None) == (stored_analysis is None)
    if analysis is not None and stored_analysis is not None:
        _assert_same_validation(analysis.to_dict(), stored_analysis)


@pytest.mark.parametrize("path", RECORDS, ids=lambda p: p.stem)
def test_report_cites_every_prediction(path: Path) -> None:
    report = REPORT.read_text(encoding="utf-8")
    assert f"noise-predictions/{path.name}" in report
    assert _load(path)["run_id"] in report


def test_every_stage_above_the_first_and_approved_candidate_is_backed_by_a_prediction() -> None:
    records = [_load(path) for path in RECORDS]
    for stage in QUBIT_STAGES:
        if stage == MAX_QUBITS:
            continue
        backing = [r for r in records if r["execution"]["max_qubits"] == stage and _passes(r)]
        assert backing, f"la etapa de {stage} qubits no tiene una predicción publicada que pase"
    assert set(APPROVED_CANDIDATES) <= set(EXPERIMENTS)
    for key, experiment in EXPERIMENTS.items():
        if experiment.max_qubits == MAX_QUBITS and key not in APPROVED_CANDIDATES:
            continue
        backing = [
            r
            for r in records
            if r["experiment"] == key
            and r["execution"]["max_qubits"] == experiment.max_qubits
            and _passes(r)
        ]
        assert backing, f"{key}: sin predicción publicada que pase en su etapa"


@pytest.mark.parametrize("path", RECORDS, ids=lambda p: p.stem)
def test_prediction_reproduces_from_stored_calibration(path: Path) -> None:
    pytest.importorskip("qiskit_aer")
    pytest.importorskip("qiskit_qasm3_import")
    record = _load(path)
    for entry in record["circuits"]:
        distribution = noisy_distribution(
            entry["transpiled_qasm3"], record["calibration"], max_qubits=PREDICT_MAX_QUBITS
        )
        assert list(distribution.active_qubits) == entry["active_qubits"]
        stored = entry["predicted"]["probabilities"]
        assert set(distribution.probabilities) <= set(stored)
        for outcome, value in stored.items():
            assert math.isclose(
                distribution.probabilities.get(outcome, 0.0), value, rel_tol=1e-9, abs_tol=1e-12
            )
        assert set(distribution.notes) <= set(record["model"]["notes"])
