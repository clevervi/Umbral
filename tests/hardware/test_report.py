"""Informe Markdown de registros de hardware (#87, #96)."""

from __future__ import annotations

import copy
from collections.abc import Callable
from typing import Any

import pytest

from umbral.core.hardware_record import HardwareRunValidationError
from umbral.hardware.report import render_report, render_summary

type RecordFactory = Callable[..., dict[str, Any]]

CRN = "crn:v1:bluemix:public:quantum-computing:us-east:a/acc0123:inst-4567-89ab::"


def test_measured_report_separates_hardware_and_simulation(make_record: RecordFactory) -> None:
    text = render_report(make_record())
    assert "**Evidencia: `hardware_measured`**" in text
    assert "Cuentas — `hardware_measured`" in text
    assert "Probabilidad ideal — `simulated`" in text
    assert "| `00` | 500 | 0.4883 | 0.5 |" in text
    assert "| `01` | 20 | 0.01953 | 0 |" in text
    assert "`ibm_fake_heron` (133 qubits, Heron r2" in text
    assert "## Limitaciones" in text
    assert "no certifica entrelazamiento" in text
    for check in ("plan_verified", "qpu_usage_positive"):
        assert f"| `{check}` | sí |" in text


def test_unverified_report_never_claims_hardware(make_record: RecordFactory) -> None:
    record = make_record(
        **{"evidence.class": "unverified", "evidence.checks.backend_matches": False}
    )
    text = render_report(record)
    assert "`hardware_measured`" not in text
    assert "`unverified` (no citar como hardware)" in text
    assert "| `backend_matches` | **no** |" in text


def test_prepared_report_has_reference_only(make_record: RecordFactory) -> None:
    record = make_record(
        status="prepared",
        provider=None,
        backend=None,
        job=None,
        calibration=None,
        **{"circuits.0.result": None, "circuits.0.validation": None},
        **{"evidence.class": "unverified", "evidence.checks": None},
    )
    text = render_report(record)
    assert "- Job remoto: —" in text
    assert "| `00` | — | — | 0.5 |" in text
    assert "Validación" not in text


def test_summary_of_pending_job_explains_recovery(make_record: RecordFactory) -> None:
    record = make_record(
        status="queued",
        **{"circuits.0.result": None, "circuits.0.validation": None},
        calibration=None,
        **{"evidence.class": "unverified", "evidence.checks": None},
    )
    summary = render_summary(record)
    assert "Estado: `queued`" in summary
    assert "action=recover" in summary
    assert "job_id=d1abcdef0123456789" in summary


def test_summary_of_submitted_job_points_to_collect(make_record: RecordFactory) -> None:
    record = make_record(
        status="submitted",
        **{"circuits.0.result": None, "circuits.0.validation": None},
        calibration=None,
        **{"evidence.class": "unverified", "evidence.checks": None},
    )
    summary = render_summary(record)
    assert "Siguiente: `collect` espera el resultado" in summary
    assert "job_id=d1abcdef0123456789" in summary
    assert "Pendiente" not in summary


def test_report_says_quota_was_read_before_submission(make_record: RecordFactory) -> None:
    text = render_report(make_record())
    assert "antes del envío: 540 s restantes de 600 s (no descuenta este job)" in text


def test_report_without_provider_has_no_quota(make_record: RecordFactory) -> None:
    text = render_report(
        make_record(
            status="prepared",
            provider=None,
            backend=None,
            job=None,
            **{"circuits.0.result": None, "circuits.0.validation": None},
            calibration=None,
            **{"evidence.class": "unverified", "evidence.checks": None},
        )
    )
    assert "- Cuota de QPU: —" in text


_COST = {
    "method": "ibm-estimate-job-run-time",
    "circuits": 1,
    "shots": 1024,
    "executions": 1024,
    "overhead_us": 2_000_000,
    "per_execution_us": 350,
    "seconds": 2.3584,
}


def test_report_compares_estimated_and_billed_qpu_time(make_record: RecordFactory) -> None:
    record = make_record(cost_estimate=_COST)
    line = (
        "- Tiempo de QPU: estimado 2.358 s antes del envío (1024 ejecuciones; `estimated`) · "
        "facturado 2 s"
    )
    assert line in render_report(record)
    assert line in render_summary(record)


def test_records_before_the_estimate_show_only_the_billed_time(
    make_record: RecordFactory,
) -> None:
    text = render_summary(make_record())  # sin cost_estimate, como los anteriores a #98
    assert "- Tiempo de QPU: estimado — · facturado 2 s" in text


def test_unsubmitted_record_has_nothing_billed(make_record: RecordFactory) -> None:
    record = make_record(
        status="prepared",
        provider=None,
        backend=None,
        job=None,
        **{"circuits.0.result": None, "circuits.0.validation": None},
        calibration=None,
        cost_estimate=_COST,
        **{"evidence.class": "unverified", "evidence.checks": None},
    )
    assert "· facturado — (sin facturar todavía)" in render_summary(record)


def test_summary_of_done_job(make_record: RecordFactory) -> None:
    summary = render_summary(make_record())
    assert "Veredicto: `pass`" in summary
    assert "recover" not in summary


def test_report_validates_record_first(make_record: RecordFactory) -> None:
    with pytest.raises(HardwareRunValidationError):
        render_report(make_record(**{"backend.simulator": True}))


def test_report_has_no_instance_identifier(make_record: RecordFactory) -> None:
    text = render_report(make_record())
    assert "crn:" not in text
    assert CRN not in text
    assert "0123456789abcdef" in text  # solo la huella


def test_report_has_summary_table_and_circuit_section(make_record: RecordFactory) -> None:
    text = render_report(make_record())
    assert "## Resumen por circuito" in text
    assert "| 0 | `ghz2` | 2 | 4 | [5, 6] | `pass` — ok |" in text
    assert "### 0 · `ghz2` (2 qubits)" in text
    assert "#### Validación de `ghz2`" in text
    assert "- Circuitos en el job: 1 (un PUB cada uno) · shots por circuito: 1024" in text
    assert "- Layout inicial compartido: [5, 6]" in text
    assert "no son independientes" not in text


def _batch(make_record: RecordFactory, **changes: Any) -> dict[str, Any]:
    record = make_record(**changes)
    second = copy.deepcopy(record["circuits"][0])
    second["name"] = "ghz2_b"
    second["validation"]["verdict"] = {"status": "fail", "detail": "malo", "max_error": 0.4}
    record["circuits"].append(second)
    return record


def test_batch_report_lists_every_circuit(make_record: RecordFactory) -> None:
    analysis = {
        "criterion": "criterio del lote",
        "metrics": {"fidelity": 0.61},
        "verdict": {"status": "pass", "detail": "F > 0.5", "max_error": None},
    }
    record = _batch(make_record, analysis=analysis)
    text = render_report(record)
    assert "# Ejecución en QPU: lote de 2 circuitos (ghz.v1)" in text
    assert "| 1 | `ghz2_b` | 2 | 4 | [5, 6] | `fail` — malo |" in text
    assert "### 1 · `ghz2_b` (2 qubits)" in text
    assert "## Veredicto del experimento" in text
    assert "Criterio: criterio del lote" in text
    assert "| `fidelity` | 0.61 |" in text
    assert "no son independientes" in text
    summary = render_summary(record)
    assert "### UMBRAL · QPU · lote de 2 circuitos (ghz.v1)" in summary
    assert "- Circuitos en el job: 2" in summary
    assert "  - `ghz2`: `pass` — ok" in summary
    assert "  - `ghz2_b`: `fail` — malo" in summary
    assert "- Veredicto del experimento: `pass` — F > 0.5" in summary


def test_v1_record_renders_like_its_v2_upgrade(
    make_record_v1: RecordFactory, make_record: RecordFactory
) -> None:
    v1 = make_record_v1()
    v2 = make_record(**{"execution.max_circuits": 1, "execution.initial_layout": None})
    assert render_report(v1) == render_report(v2)
    assert render_summary(v1) == render_summary(v2)
    assert "| `00` | 500 | 0.4883 | 0.5 |" in render_report(v1)


# --- Mitigación de lectura (#101) -------------------------------------------------------------


def _with_m3(record: dict[str, Any], *, notes: tuple[str, ...] = ()) -> dict[str, Any]:
    prepared = ("00", "10", "01", "11")
    record["readout_mitigation"] = {
        "method": "m3",
        "implementation": "umbral.hardware.readout/1",
        "calibration": "balanced",
        "qubits": [5, 6],
        "circuits": [
            {"name": f"m3_cal_{i}", "prepared": p, "counts": {p: 1024}}
            for i, p in enumerate(prepared)
        ],
        "assignment": [
            {"qubit": 5, "p0_given_0": 0.98, "p1_given_1": 0.96},
            {"qubit": 6, "p0_given_0": 0.99, "p1_given_1": 0.95},
        ],
        "notes": list(notes),
    }
    record["circuits"][0]["mitigated"] = {
        "evidence_class": "hardware_mitigated",
        "method": "m3",
        "distance": 2,
        "quasi_probabilities": {"00": 0.51, "11": 0.5, "10": -0.01},
        "mitigation_overhead": 1.21,
        "metrics": {"p_ideal": 1.01, "tvd": 0.01},
    }
    return record


def test_report_puts_mitigated_figures_next_to_raw_ones(make_record: RecordFactory) -> None:
    record = _with_m3(make_record())
    text = render_report(record)
    assert "| Veredicto | P(ideal) mitigada (M3) |" in text
    assert "Cuasiprobabilidad M3 — `hardware_mitigated` |" in text
    assert "| `10` | 24 | 0.02344 | -0.01 | 0 |" in text
    assert "| `01` | 20 | 0.01953 | — | 0 |" in text  # sin cuasiprobabilidad: no observada
    assert "#### Mitigación de lectura de `" in text
    assert "| Métrica | Bruta — `hardware_measured` | Mitigada — `hardware_mitigated` |" in text
    assert "| `tvd` | 0.043 | 0.01 |" in text
    assert "| `p_ideal` | — | 1.01 |" in text  # la validación de este registro no da p_ideal
    assert "‖W⁻¹‖₁² = 1.21" in text
    assert "## Calibración de lectura (M3, en el mismo job)" in text
    assert "| 5 | 0.98 | 0.96 | 0.03 |" in text
    assert "Las cifras mitigadas con M3 van aparte" in text
    assert "son cuentas en bruto." not in text


def test_summary_lists_raw_and_mitigated_with_their_classes(make_record: RecordFactory) -> None:
    summary = render_summary(_with_m3(make_record(), notes=("ghz5: no se mitiga: x",)))
    assert "- Mitigación de lectura: M3, 4 circuitos de calibración en el mismo job" in summary
    assert "· mitigada 1.01 (`hardware_mitigated`)" in summary
    assert "  - ghz5: no se mitiga: x" in summary


def test_unverified_mitigation_is_never_labelled_as_hardware(make_record: RecordFactory) -> None:
    record = _with_m3(
        make_record(**{"evidence.class": "unverified", "evidence.checks.job_done": False})
    )
    text = render_report(record)
    assert "`hardware_mitigated`" not in text
    assert "Mitigada — `unverified` (mitigada; no citar como hardware)" in text


def test_report_without_mitigation_keeps_its_layout(make_record: RecordFactory) -> None:
    text = render_report(make_record())
    assert "P(ideal) mitigada" not in text
    assert "Calibración de lectura" not in text
    assert "son cuentas en bruto." in text


def test_readout_notes_appear_in_the_report(make_record: RecordFactory) -> None:
    record = _with_m3(make_record(), notes=("calibración no utilizable: x",))
    record["readout_mitigation"]["assignment"] = None
    record["circuits"][0]["mitigated"] = None
    text = render_report(record)
    assert "- calibración no utilizable: x" in text
    assert "| `p_ideal` |" not in text


_PREVIOUS_HEADER = "| Qubit físico | T1 (s) | T2 (s) | Error de lectura |"


def test_previous_calibration_form_keeps_its_table(make_record: RecordFactory) -> None:
    calibration = {
        "source": "job.properties()",
        "last_update": "2026-12-10 11:00:00+00:00",
        "qubits": {"10": {"t1_s": 1e-4, "t2_s": 5e-5, "readout_error": 0.01}},
        "two_qubit_gate_errors": {"cz_10_11": 0.004},
    }
    text = render_report(make_record(calibration=calibration))
    assert f"{_PREVIOUS_HEADER}\n|---:|---:|---:|---:|\n| 10 | 0.0001 | 5e-05 | 0.01 |\n" in text
    assert "P(1" not in text
    assert "leída por UMBRAL" not in text
    assert "Errores de puertas de dos qubits: `cz_10_11` 0.004" in text


def test_complete_calibration_shows_spam_and_capture_time(make_record: RecordFactory) -> None:
    calibration = {
        "format": "noise_calibration.v1",
        "source": "job.properties()",
        "last_update": "2026-12-10 11:00:00+00:00",
        "captured_at": "2026-12-12T10:00:00.000000Z",
        "backend": "ibm_fake_heron",
        "qubits": {
            "10": {
                "t1_s": 1e-4,
                "t2_s": 5e-5,
                "readout_error": 0.02,
                "prob_meas1_prep0": 0.01,
                "prob_meas0_prep1": 0.03,
                "readout_length_s": 1.2e-6,
            },
            "11": {"t1_s": 1e-4, "readout_error": 0.02},
        },
        "gates": [{"gate": "cz", "qubits": [10, 11], "error": 0.004, "length_s": 6.8e-8}],
        "two_qubit_gate_errors": {"cz_10_11": 0.004},
        "not_captured": ["t2_star"],
    }
    text = render_report(make_record(calibration=calibration))
    assert (
        "Calibración `job.properties()` con `last_update` 2026-12-10 11:00:00+00:00, leída por "
        "UMBRAL a las 2026-12-12T10:00:00.000000Z. Formato `noise_calibration.v1`."
    ) in text
    assert "| Error de lectura | P(1\\|0) | P(0\\|1) | Duración de lectura (s) |" in text
    assert "| 10 | 0.0001 | 5e-05 | 0.02 | 0.01 | 0.03 | 1.2e-06 |" in text
    assert "| 11 | 0.0001 | — | 0.02 | — | — | — |" in text  # sin dato: —, nunca 0
    assert _PREVIOUS_HEADER + "\n" not in text
