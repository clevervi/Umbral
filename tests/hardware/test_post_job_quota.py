"""Lectura de cuota tras cada job y registro del coste real (#103).

Prueba sin red ni consumo de cuota: ``QuotaSnapshot``, ``IBMQuantumProvider.read_quota``,
``finalize`` con ``usage()`` cambiante, con retraso contable y con error (con secretos
enmascarados y sin invalidar ``hardware_measured``), invariantes de ``hardware_run.v2`` e informes.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from umbral.core.hardware import PlanNotAllowedError, ProviderError, QuotaError, QuotaSnapshot
from umbral.core.hardware_record import HardwareRunValidationError, validate_hardware_run_dict
from umbral.hardware.experiments import get_experiment
from umbral.hardware.ibm import ADAPTER_VERSION, IBMQuantumProvider
from umbral.hardware.lifecycle import Session, collect, load_record, recover, submit
from umbral.hardware.report import render_report, render_summary

type RecordFactory = Callable[..., dict[str, Any]]

API_KEY = "fake-api-key-0123456789abcdef"
CRN = "crn:v1:bluemix:public:quantum-computing:us-east:a/acc0123:inst-4567-89ab::"


def _session(env: dict[str, str], sdk: Any) -> Session:
    provider = IBMQuantumProvider(environ=env, sdk=sdk, clock=lambda: "2026-12-10T12:00:02Z")
    return Session(
        provider=provider,
        adapter_version=ADAPTER_VERSION,
        execution_options=provider.execution_options(),
        commit="abc1234",
        clock=lambda: "2026-12-10T12:05:01Z",
        sleep=lambda _s: None,
        monotonic=lambda: 0.0,
    )


# --- QuotaSnapshot y read_quota -----------------------------------------------------------------


@pytest.mark.parametrize(
    ("kwargs", "match"),
    [
        ({"usage_remaining_seconds": -1.0}, "usage_remaining_seconds"),
        ({"usage_remaining_seconds": float("nan")}, "usage_remaining_seconds"),
        ({"usage_remaining_seconds": 10.0, "usage_limit_seconds": -5.0}, "usage_limit_seconds"),
        ({"usage_remaining_seconds": 10.0, "usage_consumed_seconds": float("inf")}, "consumed"),
    ],
)
def test_quota_snapshot_rejects_invalid_values(kwargs: dict[str, float], match: str) -> None:
    with pytest.raises(ValueError, match=match):
        QuotaSnapshot(**kwargs)


def test_read_quota_requires_verified_account_and_returns_snapshot(
    ibm_env: dict[str, str], fake_sdk: Any
) -> None:
    provider = IBMQuantumProvider(environ=ibm_env, sdk=fake_sdk)
    with pytest.raises(PlanNotAllowedError, match="verify_account"):
        provider.read_quota()
    provider.verify_account()
    fake_sdk.service_obj.usage_data.update(
        usage_remaining_seconds=538.0,
        usage_consumed_seconds=62.0,
        usage_limit_seconds=600.0,
        usage_limit_reached=False,
    )
    snap = provider.read_quota()
    assert snap == QuotaSnapshot(
        usage_remaining_seconds=538.0,
        usage_limit_seconds=600.0,
        usage_consumed_seconds=62.0,
        usage_limit_reached=False,
    )


def test_read_quota_errors_are_typed_and_redacted(ibm_env: dict[str, str], fake_sdk: Any) -> None:
    provider = IBMQuantumProvider(environ=ibm_env, sdk=fake_sdk)
    provider.verify_account()
    fake_sdk.service_obj.usage_error = ConnectionError(f"timeout {API_KEY} {CRN}")
    with pytest.raises(ProviderError) as info:
        provider.read_quota()
    assert API_KEY not in str(info.value)
    assert CRN not in str(info.value)
    assert "***" in str(info.value)

    fake_sdk.service_obj.usage_error = None
    del fake_sdk.service_obj.usage_data["usage_remaining_seconds"]
    with pytest.raises(QuotaError, match="cuota restante"):
        provider.read_quota()


# --- Ciclo de vida: usage() cambiante, retraso contable y fallo ---------------------------------


def test_finalize_records_quota_before_and_after_when_usage_changes(
    ibm_env: dict[str, str], fake_sdk: Any, tmp_path: Path
) -> None:
    readings = iter(
        [
            {
                "usage_remaining_seconds": 540.0,
                "usage_consumed_seconds": 60.0,
                "usage_limit_seconds": 600.0,
                "usage_limit_reached": False,
            },
            {
                "usage_remaining_seconds": 540.0,
                "usage_consumed_seconds": 60.0,
                "usage_limit_seconds": 600.0,
                "usage_limit_reached": False,
            },
            {
                "usage_remaining_seconds": 538.0,
                "usage_consumed_seconds": 62.0,
                "usage_limit_seconds": 600.0,
                "usage_limit_reached": False,
            },
        ]
    )
    fake_sdk.service_obj.usage_fn = lambda: next(readings)
    session = _session(ibm_env, fake_sdk)
    submitted, path = submit(session, get_experiment("bell"), shots=1024, out_dir=tmp_path)
    assert "quota_after" not in submitted

    record = collect(session, path, timeout_s=600, poll_interval_s=1)
    assert record["status"] == "done"
    assert record["evidence"]["class"] == "hardware_measured"
    assert record["provider"]["usage_remaining_seconds"] == 540.0
    assert record["cost_estimate"]["seconds"] == 2.3584
    assert record["job"]["qpu_seconds"] == 2.0
    assert record["quota_after"] == {
        "usage_remaining_seconds": 538.0,
        "usage_consumed_seconds": 62.0,
        "usage_limit_seconds": 600.0,
        "usage_limit_reached": False,
        "checked_at": "2026-12-10T12:05:01Z",
        "delta_seconds": 2.0,
        "error": None,
    }
    assert load_record(path) == record


def test_finalize_tolerates_usage_error_without_invalidating_evidence(
    ibm_env: dict[str, str], fake_sdk: Any, tmp_path: Path
) -> None:
    calls = {"n": 0}

    def flaky_usage() -> dict[str, Any]:
        calls["n"] += 1
        if calls["n"] >= 3:
            raise ConnectionError(f"503 backend usage {API_KEY} {CRN}")
        return dict(fake_sdk.service_obj.usage_data)

    fake_sdk.service_obj.usage_fn = flaky_usage
    session = _session(ibm_env, fake_sdk)
    _, path = submit(session, get_experiment("bell"), shots=1024, out_dir=tmp_path)

    record = collect(session, path, timeout_s=600, poll_interval_s=1)
    assert record["status"] == "done"
    assert record["evidence"]["class"] == "hardware_measured"
    assert record["circuits"][0]["validation"]["verdict"]["status"] == "pass"
    quota_after = record["quota_after"]
    assert quota_after["usage_remaining_seconds"] is None
    assert quota_after["delta_seconds"] is None
    assert quota_after["checked_at"] == "2026-12-10T12:05:01Z"
    assert quota_after["error"] is not None
    assert "no se pudo leer la cuota" in quota_after["error"]
    assert API_KEY not in quota_after["error"]
    assert CRN not in quota_after["error"]
    assert load_record(path) == record


def test_finalize_records_quota_after_on_cancelled_job_and_recover(
    ibm_env: dict[str, str], fake_sdk: Any, tmp_path: Path
) -> None:
    fake_sdk.job_kwargs = {"statuses": ["CANCELLED"], "usage": {}}
    session = _session(ibm_env, fake_sdk)
    _, path = submit(session, get_experiment("bell"), shots=256, out_dir=tmp_path)
    fake_sdk.service_obj.usage_data["usage_remaining_seconds"] = 539.0
    record = collect(session, path, timeout_s=60, poll_interval_s=1)
    assert record["status"] == "cancelled"
    assert record["quota_after"]["usage_remaining_seconds"] == 539.0
    assert record["quota_after"]["delta_seconds"] == 1.0

    fake_sdk.job_kwargs = {"statuses": ["DONE"]}
    fake_sdk.service_obj.usage_data["usage_remaining_seconds"] = 530.0
    _, path2 = submit(session, get_experiment("bell"), shots=1024, out_dir=tmp_path / "r2")
    path2.unlink()
    recovered, _ = recover(
        _session(ibm_env, fake_sdk), "job-002", out_dir=tmp_path / "rec", timeout_s=60
    )
    assert recovered["evidence"]["class"] == "hardware_measured"
    assert recovered["quota_after"]["usage_remaining_seconds"] == 530.0
    assert recovered["quota_after"]["delta_seconds"] == 0.0


# --- Esquema, invariantes e informes ------------------------------------------------------------


def _quota_ok(remaining: float = 538.0, delta: float = 2.0) -> dict[str, Any]:
    return {
        "usage_remaining_seconds": remaining,
        "usage_consumed_seconds": 600.0 - remaining,
        "usage_limit_seconds": 600.0,
        "usage_limit_reached": False,
        "checked_at": "2026-12-10T12:05:01Z",
        "delta_seconds": delta,
        "error": None,
    }


def _quota_err(message: str = "[ibm_quantum] sin respuesta") -> dict[str, Any]:
    return {
        "usage_remaining_seconds": None,
        "usage_consumed_seconds": None,
        "usage_limit_seconds": None,
        "usage_limit_reached": None,
        "checked_at": "2026-12-10T12:05:01Z",
        "delta_seconds": None,
        "error": message,
    }


def test_quota_after_is_optional_and_validated(make_record: RecordFactory) -> None:
    validate_hardware_run_dict(make_record())
    validate_hardware_run_dict(make_record(quota_after=None))
    validate_hardware_run_dict(make_record(quota_after=_quota_ok()))
    validate_hardware_run_dict(make_record(quota_after=_quota_ok(remaining=540.0, delta=0.0)))
    validate_hardware_run_dict(make_record(quota_after=_quota_ok(remaining=600.0, delta=-60.0)))
    validate_hardware_run_dict(make_record(quota_after=_quota_err()))


@pytest.mark.parametrize(
    ("quota", "match"),
    [
        (_quota_ok(delta=5.0), "delta_seconds no corresponde"),
        ({**_quota_ok(), "delta_seconds": None}, "delta_seconds no corresponde"),
        ({**_quota_err(), "usage_remaining_seconds": 538.0}, "con error"),
        ({**_quota_err(), "error": None}, "exige usage_remaining_seconds"),
        ({**_quota_ok(), "usage_remaining_seconds": -1.0}, "quota_after"),
    ],
)
def test_quota_after_rejects_inconsistent_records(
    make_record: RecordFactory, quota: dict[str, Any], match: str
) -> None:
    with pytest.raises(HardwareRunValidationError, match=match):
        validate_hardware_run_dict(make_record(quota_after=quota))


def test_reports_show_cost_and_quota_before_and_after(make_record: RecordFactory) -> None:
    cost = {
        "method": "ibm-estimate-job-run-time",
        "circuits": 1,
        "shots": 1024,
        "executions": 1024,
        "overhead_us": 2_000_000,
        "per_execution_us": 350,
        "seconds": 2.3584,
    }
    record = make_record(cost_estimate=cost, quota_after=_quota_ok())
    report = render_report(record)
    summary = render_summary(record)
    assert "estimado 2.358 s antes del envío" in report
    assert "facturado 2 s" in report
    assert "antes del envío: 540 s restantes de 600 s" in report
    assert (
        "- Cuota de QPU tras el job (leída a las 2026-12-10T12:05:01Z): "
        "538 s restantes de 600 s · variación frente a antes del envío: 2 s"
    ) in report
    assert "- Cuota de QPU: antes 540 s · después 538 s (variación 2 s;" in summary

    failed = make_record(quota_after=_quota_err())
    failed_summary = render_summary(failed)
    assert "no disponible ([ibm_quantum] sin respuesta)" in render_report(failed)
    assert "antes 540 s · después no disponible ([ibm_quantum] sin respuesta)" in failed_summary
    assert "Cuota de QPU tras el job" not in render_report(make_record())
