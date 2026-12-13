"""Opciones de ejecución por experimento (#100): DD, twirling y ``rep_delay``.

Prueba sin red ni gasto de cuota:
- un experimento sin ``job_options`` declaradas se ejecuta exactamente como antes;
- las opciones declaradas se trasladan al ``Sampler`` del doble del SDK y se guardan en
  ``execution.options`` del registro;
- ``rep_delay`` fuera de ``rep_delay_range`` (o sin soporte del backend) se rechaza antes de crear
  el ``Sampler``;
- propuesta A/B de dos jobs Bell con distinto ``rep_delay``;
- invariantes de registro e informe Markdown.
"""

from __future__ import annotations

import dataclasses
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from umbral.core.hardware import BackendDescriptor, BackendSelectionError, JobOptions
from umbral.core.hardware_record import HardwareRunValidationError, validate_hardware_run_dict
from umbral.hardware.experiments import EXPERIMENTS, get_experiment
from umbral.hardware.ibm import ADAPTER_VERSION, IBMQuantumProvider
from umbral.hardware.lifecycle import Session, load_record, new_record, submit
from umbral.hardware.limits import execution_limits
from umbral.hardware.report import render_report

type RecordFactory = Callable[..., dict[str, Any]]


def _session(env: dict[str, str], sdk: Any) -> Session:
    provider = IBMQuantumProvider(environ=env, sdk=sdk, clock=lambda: "2026-12-10T12:00:02Z")
    return Session(
        provider=provider,
        adapter_version=ADAPTER_VERSION,
        execution_options=provider.execution_options(),
        commit="abc1234",
        clock=lambda: "2026-12-10T12:00:03Z",
    )


# --- Contrato JobOptions y BackendDescriptor.rep_delay_range ------------------------------------


@pytest.mark.parametrize(
    ("kwargs", "match"),
    [
        ({"dd_sequence": "XpXm"}, "exige dynamical_decoupling=True"),
        ({"dynamical_decoupling": True, "dd_sequence": "CDD"}, "no admitida"),
        ({"rep_delay": -1e-6}, "rep_delay"),
        ({"rep_delay": float("nan")}, "rep_delay"),
        ({"rep_delay": float("inf")}, "rep_delay"),
        ({"rep_delay": True}, "rep_delay"),
    ],
)
def test_job_options_rejects_invalid_values(kwargs: dict[str, Any], match: str) -> None:
    with pytest.raises(ValueError, match=match):
        JobOptions(**kwargs)


@pytest.mark.parametrize(
    "bad_range",
    [(-1e-6, 1e-4), (5e-4, 1e-4), (0.0, float("inf")), (float("nan"), 1e-4)],
)
def test_backend_descriptor_rejects_invalid_rep_delay_range(
    bad_range: tuple[float, float],
) -> None:
    with pytest.raises(ValueError, match="rep_delay_range"):
        BackendDescriptor(
            provider="ibm_quantum", name="ibm_x", num_qubits=5, rep_delay_range=bad_range
        )


def test_existing_experiments_keep_default_options_disabled() -> None:
    for experiment in EXPERIMENTS.values():
        assert experiment.job_options == JobOptions()


# --- Traslado al Sampler y persistencia en el registro ------------------------------------------


def test_experiment_without_declared_options_runs_like_before(
    ibm_env: dict[str, str], fake_sdk: Any, tmp_path: Path
) -> None:
    session = _session(ibm_env, fake_sdk)
    record, path = submit(session, get_experiment("bell"), shots=1024, out_dir=tmp_path)
    (sampler,) = fake_sdk.samplers
    opts = sampler.options
    assert opts.dynamical_decoupling.enable is False
    assert opts.dynamical_decoupling.sequence_type is None
    assert opts.twirling.enable_gates is False
    assert opts.twirling.enable_measure is False
    assert opts.execution.rep_delay is None
    stored = load_record(path)["execution"]["options"]
    assert stored["dynamical_decoupling"] is False
    assert stored["twirling"] is False
    assert stored["twirling_enable_gates"] is False
    assert stored["twirling_enable_measure"] is False
    assert stored["rep_delay"] is None
    assert "dd_sequence" not in stored
    assert record["execution"]["options"] == stored


def test_declared_options_are_forwarded_to_sampler_and_saved_in_record(
    ibm_env: dict[str, str], fake_sdk: Any, tmp_path: Path
) -> None:
    custom = JobOptions(
        dynamical_decoupling=True,
        dd_sequence="XY4",
        twirling_gates=False,
        twirling_measure=True,
        rep_delay=0.0001,
    )
    experiment = dataclasses.replace(get_experiment("bell"), job_options=custom)
    session = _session(ibm_env, fake_sdk)
    record, path = submit(session, experiment, shots=1024, out_dir=tmp_path)

    (sampler,) = fake_sdk.samplers
    opts = sampler.options
    assert opts.dynamical_decoupling.enable is True
    assert opts.dynamical_decoupling.sequence_type == "XY4"
    assert opts.twirling.enable_gates is False
    assert opts.twirling.enable_measure is True
    assert opts.execution.rep_delay == pytest.approx(0.0001)

    stored = load_record(path)["execution"]["options"]
    assert stored["dynamical_decoupling"] is True
    assert stored["dd_sequence"] == "XY4"
    assert stored["twirling"] is True
    assert stored["twirling_enable_gates"] is False
    assert stored["twirling_enable_measure"] is True
    assert stored["rep_delay"] == pytest.approx(0.0001)
    assert record["execution"]["options"] == stored


# --- Rechazo de rep_delay fuera de rango antes de enviar ----------------------------------------


@pytest.mark.parametrize(
    "case",
    [
        ((1e-5, 5e-4), True, 5e-6, "fuera de rep_delay_range"),
        ((0.0, 5e-4), True, 6e-4, "fuera de rep_delay_range"),
        (None, True, 1e-4, "no informa rep_delay_range"),
        ((0.0, 5e-4), False, 1e-4, "no informa rep_delay_range"),
    ],
)
def test_rep_delay_out_of_range_is_rejected_before_creating_sampler(
    ibm_env: dict[str, str],
    fake_sdk: Any,
    fakes: Any,
    tmp_path: Path,
    case: tuple[tuple[float, float] | None, bool, float, str],
) -> None:
    rep_delay_range, dynamic_enabled, requested, match = case
    fake_sdk.service_obj.backend_list = [
        fakes.FakeBackend(
            "ibm_heron",
            num_qubits=5,
            pending=0,
            rep_delay_range=rep_delay_range,
            dynamic_reprate_enabled=dynamic_enabled,
        )
    ]
    experiment = dataclasses.replace(
        get_experiment("bell"), job_options=JobOptions(rep_delay=requested)
    )
    session = _session(ibm_env, fake_sdk)
    with pytest.raises(BackendSelectionError, match=match):
        submit(session, experiment, shots=1024, out_dir=tmp_path)
    assert fake_sdk.samplers == []
    assert fake_sdk.transpile_calls == []


def test_provider_submit_also_rejects_out_of_range_rep_delay(
    ibm_env: dict[str, str], fake_sdk: Any, fakes: Any
) -> None:
    fake_sdk.service_obj.backend_list = [
        fakes.FakeBackend("ibm_heron", num_qubits=5, rep_delay_range=(1e-5, 2e-4))
    ]
    provider = IBMQuantumProvider(environ=ibm_env, sdk=fake_sdk)
    provider.verify_account()
    (backend,) = provider.list_backends(min_qubits=2)
    assert backend.rep_delay_range == (1e-5, 2e-4)
    compiled = provider.compile(get_experiment("bell").circuits()[0], backend)
    with pytest.raises(BackendSelectionError, match="fuera de rep_delay_range"):
        provider.submit(
            [compiled], execution_limits(1024), ["umbral"], options=JobOptions(rep_delay=3e-4)
        )
    assert fake_sdk.samplers == []


# --- Propuesta A/B de dos jobs Bell con rep_delay -----------------------------------------------


def test_bell_rep_delay_ab_runs_as_two_distinct_jobs(
    ibm_env: dict[str, str], fake_sdk: Any, tmp_path: Path
) -> None:
    """Propuesta A/B (#100): dos jobs Bell en el mismo backend con distinto ``rep_delay``."""
    control = get_experiment("bell")
    short_delay = dataclasses.replace(control, job_options=JobOptions(rep_delay=5e-5))
    session = _session(ibm_env, fake_sdk)
    rec_a, _ = submit(session, control, shots=4096, out_dir=tmp_path / "a", backend_name="ibm_free")
    rec_b, _ = submit(
        session, short_delay, shots=4096, out_dir=tmp_path / "b", backend_name="ibm_free"
    )
    assert rec_a["job"]["id"] != rec_b["job"]["id"]
    assert rec_a["backend"]["name"] == rec_b["backend"]["name"] == "ibm_free"
    assert rec_a["execution"]["options"]["rep_delay"] is None
    assert rec_b["execution"]["options"]["rep_delay"] == pytest.approx(5e-5)
    assert fake_sdk.samplers[0].options.execution.rep_delay is None
    assert fake_sdk.samplers[1].options.execution.rep_delay == pytest.approx(5e-5)


# --- Invariantes e informes ---------------------------------------------------------------------


@pytest.mark.parametrize(
    ("options", "match"),
    [
        ({"rep_delay": -1e-5}, "rep_delay"),
        ({"rep_delay": True}, "rep_delay"),
        ({"dynamical_decoupling": False, "dd_sequence": "XY4"}, "exige dynamical_decoupling"),
        ({"dynamical_decoupling": True, "dd_sequence": "BAD"}, "dd_sequence no admitida"),
    ],
)
def test_hardware_record_rejects_inconsistent_options(
    make_record: RecordFactory, options: dict[str, Any], match: str
) -> None:
    with pytest.raises(HardwareRunValidationError, match=match):
        validate_hardware_run_dict(make_record(**{"execution.options": options}))


def test_report_documents_active_sampler_options_and_accurate_limitations(
    make_record: RecordFactory, ibm_env: dict[str, str], fake_sdk: Any
) -> None:
    custom = JobOptions(
        dynamical_decoupling=True,
        dd_sequence="XpXm",
        twirling_measure=True,
        rep_delay=5e-5,
    )
    record = make_record(**{"execution.options": {"optimization_level": 1, **custom.to_dict()}})
    report = render_report(record)
    assert (
        "- Opciones activas del Sampler: desacoplamiento dinámico (XpXm) · "
        "twirling (puertas no, medida sí) · `rep_delay` 5e-05 s"
    ) in report
    assert "Sin mitigación de errores, twirling ni desacoplamiento dinámico" not in report
    assert "Opciones activas del Sampler" not in render_report(make_record())

    prepared = new_record(
        dataclasses.replace(get_experiment("bell"), job_options=custom),
        shots=1024,
        session=_session(ibm_env, fake_sdk),
    )
    assert prepared["execution"]["options"]["dd_sequence"] == "XpXm"
    assert prepared["execution"]["options"]["rep_delay"] == pytest.approx(5e-5)
