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
