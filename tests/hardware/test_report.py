"""Informe Markdown de registros de hardware (#87)."""

from __future__ import annotations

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
        result=None,
        validation=None,
        **{"evidence.class": "unverified", "evidence.checks": None},
    )
    text = render_report(record)
    assert "- Job remoto: —" in text
    assert "| `00` | — | — | 0.5 |" in text
    assert "## Validación" not in text


def test_summary_of_pending_job_explains_recovery(make_record: RecordFactory) -> None:
    record = make_record(
        status="queued",
        result=None,
        validation=None,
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
        result=None,
        validation=None,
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
            result=None,
            validation=None,
            calibration=None,
            **{"evidence.class": "unverified", "evidence.checks": None},
        )
    )
    assert "- Cuota de QPU: —" in text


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
