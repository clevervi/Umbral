"""Adaptador IBM Quantum con un doble del SDK (#84): barrera económica, backends, jobs.

Ninguna prueba contacta con IBM. Cada caso de la barrera comprueba además que no se creó ningún
Sampler ni se listaron backends: abortar significa no gastar nada.
"""

from __future__ import annotations

import dataclasses
import re
from typing import Any

import pytest

from umbral.core.hardware import (
    AuthenticationError,
    BackendSelectionError,
    NotConfiguredError,
    PlanNotAllowedError,
    ProviderError,
    QPUProvider,
    QuotaError,
    assess_evidence,
)
from umbral.engines.conformance import bell
from umbral.engines.ir import Circuit, CircuitBuilder
from umbral.hardware.credentials import fingerprint
from umbral.hardware.ibm import (
    CALIBRATION_FORMAT,
    NOT_CAPTURED,
    NOT_CONFIGURED_MESSAGE,
    IBMQuantumProvider,
)
from umbral.hardware.limits import MAX_JOB_TAGS, execution_limits

API_KEY = "fake-api-key-0123456789abcdef"
CRN = "crn:v1:bluemix:public:quantum-computing:us-east:a/acc0123:inst-4567-89ab::"


def _bell_measured() -> Circuit:
    return CircuitBuilder(2, 2, name="bell").h(0).cx(0, 1).measure(0, 0).measure(1, 1).build()


def _ghz3_measured() -> Circuit:
    builder = CircuitBuilder(3, 3, name="ghz3").h(0).cx(0, 1).cx(1, 2)
    for q in range(3):
        builder.measure(q, q)
    return builder.build()


def _provider(env: dict[str, str], sdk: Any) -> IBMQuantumProvider:
    return IBMQuantumProvider(environ=env, sdk=sdk, clock=lambda: "2026-12-10T12:00:02Z")


def _assert_nothing_spent(sdk: Any) -> None:
    assert sdk.samplers == []
    assert sdk.service_obj.backends_calls == []


def _verified(env: dict[str, str], sdk: Any) -> IBMQuantumProvider:
    provider = _provider(env, sdk)
    provider.verify_account()
    return provider


# --- Estado y credenciales --------------------------------------------------------------------


def test_satisfies_protocol(ibm_env: dict[str, str], fake_sdk: Any) -> None:
    assert isinstance(_provider(ibm_env, fake_sdk), QPUProvider)


@pytest.mark.parametrize("missing", ["IBM_QUANTUM_API_KEY", "IBM_QUANTUM_INSTANCE"])
def test_without_credentials_is_not_configured(
    ibm_env: dict[str, str], fake_sdk: Any, missing: str
) -> None:
    del ibm_env[missing]
    provider = _provider(ibm_env, fake_sdk)
    assert provider.status() == "not_configured"
    with pytest.raises(NotConfiguredError) as info:
        provider.verify_account()
    assert info.value.exit_code == 3
    assert "not_configured" in str(info.value)
    assert str(info.value).endswith(NOT_CONFIGURED_MESSAGE)
    assert fake_sdk.service_calls == []
    _assert_nothing_spent(fake_sdk)


def test_blank_credentials_count_as_missing(ibm_env: dict[str, str], fake_sdk: Any) -> None:
    ibm_env["IBM_QUANTUM_API_KEY"] = "   "
    assert _provider(ibm_env, fake_sdk).status() == "not_configured"


def test_without_sdk_is_unavailable(ibm_env: dict[str, str], fake_sdk: Any) -> None:
    fake_sdk.is_available = False
    provider = _provider(ibm_env, fake_sdk)
    assert provider.status() == "unavailable"
    with pytest.raises(ProviderError, match="extra 'ibm'"):
        provider.verify_account()
    assert fake_sdk.service_calls == []


def test_configured(ibm_env: dict[str, str], fake_sdk: Any) -> None:
    assert _provider(ibm_env, fake_sdk).status() == "configured"


def test_ignores_qiskit_ibm_variables(ibm_env: dict[str, str], fake_sdk: Any) -> None:
    """Las credenciales solo salen de IBM_QUANTUM_*; QISKIT_IBM_* del SDK no cuentan."""
    env = {"QISKIT_IBM_TOKEN": API_KEY, "QISKIT_IBM_INSTANCE": CRN}
    assert _provider(env, fake_sdk).status() == "not_configured"


def test_service_receives_explicit_credentials(ibm_env: dict[str, str], fake_sdk: Any) -> None:
    _verified(ibm_env, fake_sdk)
    (credentials,) = fake_sdk.service_calls
    assert credentials.api_key == API_KEY
    assert credentials.instance_crn == CRN


# --- Barrera económica -----------------------------------------------------------------------


def test_verified_open_plan(ibm_env: dict[str, str], fake_sdk: Any) -> None:
    account = _provider(ibm_env, fake_sdk).verify_account()
    assert account.plan == "open"
    assert account.pricing_type == "free"
    assert account.region == "us-east"
    assert account.instance_fingerprint == fingerprint(CRN)
    assert account.usage_remaining_seconds == 540
    assert account.usage_limit_seconds == 600
    assert CRN not in repr(account)


def test_functions_experimental_aborts(ibm_env: dict[str, str], fake_sdk: Any) -> None:
    ibm_env["QISKIT_FUNCTIONS_EXPERIMENTAL"] = "1"
    with pytest.raises(PlanNotAllowedError, match="QISKIT_FUNCTIONS_EXPERIMENTAL"):
        _provider(ibm_env, fake_sdk).verify_account()
    assert fake_sdk.service_calls == []
    _assert_nothing_spent(fake_sdk)


@pytest.mark.parametrize("bad", ["not-a-crn", "crn:v1:bluemix", "crn:v2:a:b:c:d:e:f::", "auto"])
def test_malformed_instance_aborts_without_leaking(
    ibm_env: dict[str, str], fake_sdk: Any, bad: str
) -> None:
    ibm_env["IBM_QUANTUM_INSTANCE"] = bad
    with pytest.raises(PlanNotAllowedError) as info:
        _provider(ibm_env, fake_sdk).verify_account()
    assert info.value.exit_code == 4
    assert bad not in str(info.value)
    assert fake_sdk.service_calls == []


def test_region_other_than_us_east_aborts(ibm_env: dict[str, str], fake_sdk: Any) -> None:
    ibm_env["IBM_QUANTUM_INSTANCE"] = CRN.replace(":us-east:", ":eu-de:")
    with pytest.raises(PlanNotAllowedError, match="eu-de"):
        _provider(ibm_env, fake_sdk).verify_account()
    assert fake_sdk.service_calls == []


def test_rejected_credential_is_redacted(ibm_env: dict[str, str], fake_sdk: Any) -> None:
    fake_sdk.service_error = RuntimeError(f"401 Unauthorized for token {API_KEY} on {CRN}")
    with pytest.raises(AuthenticationError) as info:
        _provider(ibm_env, fake_sdk).verify_account()
    message = str(info.value)
    assert API_KEY not in message
    assert CRN not in message
    assert "***" in message
    assert info.value.__cause__ is None
    _assert_nothing_spent(fake_sdk)


def test_account_read_failure_is_provider_error(ibm_env: dict[str, str], fake_sdk: Any) -> None:
    fake_sdk.service_obj.account_error = ConnectionError(f"timeout {API_KEY}")
    with pytest.raises(ProviderError) as info:
        _provider(ibm_env, fake_sdk).verify_account()
    assert API_KEY not in str(info.value)
    _assert_nothing_spent(fake_sdk)


def test_active_instance_must_be_the_configured_one(ibm_env: dict[str, str], fake_sdk: Any) -> None:
    fake_sdk.service_obj.active = fake_sdk.service_obj.instance_list[1]["crn"]
    with pytest.raises(PlanNotAllowedError, match="instancia activa"):
        _provider(ibm_env, fake_sdk).verify_account()
    _assert_nothing_spent(fake_sdk)


def test_unknown_instance_aborts(ibm_env: dict[str, str], fake_sdk: Any) -> None:
    fake_sdk.service_obj.instance_list = fake_sdk.service_obj.instance_list[1:]
    with pytest.raises(PlanNotAllowedError, match="no aparece"):
        _provider(ibm_env, fake_sdk).verify_account()
    _assert_nothing_spent(fake_sdk)


@pytest.mark.parametrize(
    ("plan", "pricing"),
    [
        ("pay-as-you-go", "paygo"),
        ("flex", "paid"),
        ("premium", "subscription"),
        ("trial", "trial"),
        ("open", "paygo"),
        ("open", "unknown"),
        ("open", ""),
        ("pay-as-you-go", "free"),
        ("plan", "unknown"),
        ("", ""),
    ],
)
def test_only_free_open_plan_passes(
    ibm_env: dict[str, str], fake_sdk: Any, plan: str, pricing: str
) -> None:
    fake_sdk.service_obj.instance_list[0].update(plan=plan, pricing_type=pricing)
    with pytest.raises(PlanNotAllowedError, match="solo Open Plan gratuito") as info:
        _provider(ibm_env, fake_sdk).verify_account()
    assert info.value.exit_code == 4
    _assert_nothing_spent(fake_sdk)


def test_plan_names_are_case_insensitive(ibm_env: dict[str, str], fake_sdk: Any) -> None:
    fake_sdk.service_obj.instance_list[0].update(plan=" Open ", pricing_type="FREE")
    assert _provider(ibm_env, fake_sdk).verify_account().plan == "open"


def test_usage_limit_reached_aborts(ibm_env: dict[str, str], fake_sdk: Any) -> None:
    fake_sdk.service_obj.usage_data["usage_limit_reached"] = True
    with pytest.raises(QuotaError, match="límite"):
        _provider(ibm_env, fake_sdk).verify_account()
    _assert_nothing_spent(fake_sdk)


def test_unknown_remaining_quota_aborts(ibm_env: dict[str, str], fake_sdk: Any) -> None:
    del fake_sdk.service_obj.usage_data["usage_remaining_seconds"]
    with pytest.raises(QuotaError, match="cuota restante"):
        _provider(ibm_env, fake_sdk).verify_account()
    _assert_nothing_spent(fake_sdk)


# --- Backends ---------------------------------------------------------------------------------


def test_backends_require_verified_account(ibm_env: dict[str, str], fake_sdk: Any) -> None:
    with pytest.raises(PlanNotAllowedError, match="verify_account"):
        _provider(ibm_env, fake_sdk).list_backends()
    _assert_nothing_spent(fake_sdk)


def test_backends_are_physical_operational_and_sorted_by_queue(
    ibm_env: dict[str, str], fake_sdk: Any, fakes: Any
) -> None:
    FakeBackend, FakeSdkBackend = fakes.FakeBackend, fakes.FakeSdkBackend  # noqa: N806
    fake_sdk.service_obj.backend_list += [
        FakeBackend("ibmq_qasm_simulator", simulator=True),
        FakeBackend("ibm_mock", is_mock=True),
        FakeBackend("ibm_no_config", broken_config=True),
        FakeSdkBackend("fake_manila", num_qubits=5),
    ]
    backends = _verified(ibm_env, fake_sdk).list_backends(min_qubits=2)
    assert [b.name for b in backends] == ["ibm_small", "ibm_free", "ibm_busy"]
    assert all(not b.simulator for b in backends)
    assert fake_sdk.service_obj.backends_calls == [
        {"simulator": False, "operational": True, "min_num_qubits": 2}
    ]
    small = backends[0]
    assert small.provider == "ibm_quantum"
    assert small.version == "1.2.3"
    assert small.processor_type == "Eagle r3"


def test_backend_without_queue_info_goes_last(
    ibm_env: dict[str, str], fake_sdk: Any, fakes: Any
) -> None:
    FakeBackend = fakes.FakeBackend  # noqa: N806
    fake_sdk.service_obj.backend_list = [
        FakeBackend("ibm_unknown", pending=None, processor="Heron"),
        FakeBackend("ibm_known", pending=7),
    ]
    backends = _verified(ibm_env, fake_sdk).list_backends()
    assert [b.name for b in backends] == ["ibm_known", "ibm_unknown"]
    assert backends[1].pending_jobs is None
    assert backends[1].processor_type == "Heron"


def test_no_physical_backend_returns_empty(ibm_env: dict[str, str], fake_sdk: Any) -> None:
    fake_sdk.service_obj.backend_list = []
    assert _verified(ibm_env, fake_sdk).list_backends() == ()


# --- Compilación y envío ----------------------------------------------------------------------


def test_compile_requires_ir_circuit_and_listed_backend(
    ibm_env: dict[str, str], fake_sdk: Any
) -> None:
    provider = _verified(ibm_env, fake_sdk)
    (backend, *_) = provider.list_backends()
    with pytest.raises(ProviderError, match=r"umbral\.engines\.ir"):
        provider.compile(object(), backend)  # type: ignore[arg-type]
    other = dataclasses.replace(backend, name="ibm_never_listed")
    with pytest.raises(BackendSelectionError, match="list_backends"):
        provider.compile(_bell_measured(), other)


def test_compile_records_original_and_transpiled(ibm_env: dict[str, str], fake_sdk: Any) -> None:
    provider = _verified(ibm_env, fake_sdk)
    (backend, *_) = provider.list_backends()
    compiled = provider.compile(_bell_measured(), backend)
    assert compiled.backend == backend.name
    assert compiled.layout == (10, 11)
    assert compiled.initial_layout == (10, 11)
    assert compiled.num_clbits == 2
    assert compiled.original_qasm3.startswith("OPENQASM 3.0;")


def test_compile_passes_the_initial_layout(ibm_env: dict[str, str], fake_sdk: Any) -> None:
    provider = _verified(ibm_env, fake_sdk)
    (backend, *_) = provider.list_backends()
    compiled = provider.compile(_bell_measured(), backend, (4, 3))
    assert fake_sdk.transpile_calls[-1] == {"circuit": "bell", "initial_layout": (4, 3)}
    assert compiled.initial_layout == (4, 3)
    assert compiled.layout == (4, 3)


@pytest.mark.parametrize("layout", [(1,), (1, 1), (1, -1), (1, 5)])
def test_compile_rejects_invalid_initial_layout(
    ibm_env: dict[str, str], fake_sdk: Any, layout: tuple[int, ...]
) -> None:
    provider = _verified(ibm_env, fake_sdk)
    (backend, *_) = provider.list_backends()
    with pytest.raises(BackendSelectionError, match="layout inicial"):
        provider.compile(_bell_measured(), backend, layout)
    assert fake_sdk.transpile_calls == []


def test_submit_sets_limits_and_disables_extras(ibm_env: dict[str, str], fake_sdk: Any) -> None:
    provider = _verified(ibm_env, fake_sdk)
    (backend, *_) = provider.list_backends()
    compiled = provider.compile(_bell_measured(), backend)
    handle = provider.submit([compiled], execution_limits(512), ["umbral-exp-bell"])
    assert handle.job_id == "job-001"
    assert handle.backend == backend.name
    assert handle.submitted_at == "2026-12-10T12:00:02Z"
    (sampler,) = fake_sdk.samplers
    options = sampler.options
    assert options.default_shots == 512
    assert options.max_execution_time == 30
    assert options.environment.job_tags == ["umbral-exp-bell"]
    assert options.twirling.enable_gates is False
    assert options.twirling.enable_measure is False
    assert options.dynamical_decoupling.enable is False
    assert sampler.runs == [{"pubs": [compiled.payload], "shots": 512}]


def test_submit_sends_one_job_with_one_pub_per_circuit(
    ibm_env: dict[str, str], fake_sdk: Any
) -> None:
    provider = _verified(ibm_env, fake_sdk)
    (backend, *_) = provider.list_backends()
    batch = [
        provider.compile(_ghz3_measured(), backend),
        provider.compile(_bell_measured(), backend),
    ]
    handle = provider.submit(batch, execution_limits(256), ["umbral"])
    (sampler,) = fake_sdk.samplers
    assert sampler.runs == [{"pubs": [c.payload for c in batch], "shots": 256}]
    assert sampler.options.max_execution_time == 30  # tope del job completo
    assert handle.backend == backend.name
    assert list(fake_sdk.service_obj.jobs) == [handle.job_id]


def test_submit_rejects_empty_and_oversized_batches(ibm_env: dict[str, str], fake_sdk: Any) -> None:
    provider = _verified(ibm_env, fake_sdk)
    (backend, *_) = provider.list_backends()
    compiled = provider.compile(_bell_measured(), backend)
    with pytest.raises(ProviderError, match="no tiene circuitos"):
        provider.submit([], execution_limits(), [])
    limits = dataclasses.replace(execution_limits(), max_circuits=2)
    with pytest.raises(PlanNotAllowedError, match="3 circuitos superan el límite de 2"):
        provider.submit([compiled] * 3, limits, [])
    assert fake_sdk.samplers == []


def test_submit_refuses_more_tags_than_ibm_accepts(ibm_env: dict[str, str], fake_sdk: Any) -> None:
    provider = _verified(ibm_env, fake_sdk)
    (backend, *_) = provider.list_backends()
    compiled = provider.compile(_bell_measured(), backend)
    tags = [f"umbral-t{i}-x" for i in range(MAX_JOB_TAGS)]
    provider.submit([compiled], execution_limits(), tags)  # 8: el máximo de IBM, se admite
    with pytest.raises(ProviderError, match="9 etiquetas superan el máximo de 8 por job"):
        provider.submit([compiled], execution_limits(), [*tags, "umbral-t8-x"])
    assert len(fake_sdk.samplers) == 1  # el segundo job no llegó a crearse


def test_submit_refuses_more_executions_than_the_cap(
    ibm_env: dict[str, str], fake_sdk: Any
) -> None:
    provider = _verified(ibm_env, fake_sdk)
    (backend, *_) = provider.list_backends()
    compiled = provider.compile(_bell_measured(), backend)
    limits = dataclasses.replace(execution_limits(1024), max_executions=2047)
    with pytest.raises(PlanNotAllowedError, match=r"2048 ejecuciones .* supera el tope de 2047"):
        provider.submit([compiled, compiled], limits, [])
    assert fake_sdk.samplers == []


def test_submit_rejects_batches_across_backends(ibm_env: dict[str, str], fake_sdk: Any) -> None:
    provider = _verified(ibm_env, fake_sdk)
    first, second, *_ = provider.list_backends()
    batch = [provider.compile(_bell_measured(), first), provider.compile(_bell_measured(), second)]
    with pytest.raises(BackendSelectionError, match="mismo backend"):
        provider.submit(batch, execution_limits(), [])
    assert fake_sdk.samplers == []


def test_submit_requires_verified_account(ibm_env: dict[str, str], fake_sdk: Any) -> None:
    verified = _verified(ibm_env, fake_sdk)
    (backend, *_) = verified.list_backends()
    compiled = verified.compile(_bell_measured(), backend)
    fresh = _provider(ibm_env, fake_sdk)
    with pytest.raises(PlanNotAllowedError):
        fresh.submit([compiled], execution_limits(), [])
    assert fake_sdk.samplers == []


def test_submit_aborts_without_enough_quota(ibm_env: dict[str, str], fake_sdk: Any) -> None:
    fake_sdk.service_obj.usage_data["usage_remaining_seconds"] = 59
    provider = _verified(ibm_env, fake_sdk)
    (backend, *_) = provider.list_backends()
    compiled = provider.compile(_bell_measured(), backend)
    with pytest.raises(QuotaError, match="59"):
        provider.submit([compiled], execution_limits(), [])
    assert fake_sdk.samplers == []


def test_submit_aborts_before_the_sampler_when_the_estimate_exceeds_the_job_cap(
    ibm_env: dict[str, str], fake_sdk: Any
) -> None:
    provider = _verified(ibm_env, fake_sdk)
    (backend, *_) = provider.list_backends()
    compiled = provider.compile(_bell_measured(), backend)
    limits = dataclasses.replace(execution_limits(), max_execution_time_s=2)  # bell: 2,3584 s
    with pytest.raises(PlanNotAllowedError, match="supera el tope de 2 s") as info:
        provider.submit([compiled], limits, [])
    assert info.value.exit_code == 4
    assert fake_sdk.samplers == []


def test_submit_aborts_before_the_sampler_when_the_estimate_exceeds_the_quota(
    ibm_env: dict[str, str], fake_sdk: Any
) -> None:
    # 62 s pasan el mínimo de 60 s, pero un Bell de 1024 shots (2,3584 s) no cabe en 62 - 60.
    fake_sdk.service_obj.usage_data["usage_remaining_seconds"] = 62
    provider = _verified(ibm_env, fake_sdk)
    (backend, *_) = provider.list_backends()
    compiled = provider.compile(_bell_measured(), backend)
    with pytest.raises(QuotaError, match="no cabe en la cuota restante") as info:
        provider.submit([compiled], execution_limits(), [])
    assert info.value.exit_code == 4
    assert fake_sdk.samplers == []


def test_submit_at_the_quota_border_sends_the_batch(ibm_env: dict[str, str], fake_sdk: Any) -> None:
    # Dos circuitos · 256 shots = 512 ejecuciones: 2,1792 s, justo lo que queda sobre la reserva.
    fake_sdk.service_obj.usage_data["usage_remaining_seconds"] = 62.1792
    provider = _verified(ibm_env, fake_sdk)
    (backend, *_) = provider.list_backends()
    batch = [provider.compile(_bell_measured(), backend)] * 2
    provider.submit(batch, execution_limits(256), [])
    assert len(fake_sdk.samplers) == 1


def test_submit_rejects_circuits_over_the_qubit_limit(
    ibm_env: dict[str, str], fake_sdk: Any
) -> None:
    provider = _verified(ibm_env, fake_sdk)
    (backend, *_) = provider.list_backends()
    builder = CircuitBuilder(6, 6, name="big").h(0)
    for q in range(6):
        builder.measure(q, q)
    compiled = provider.compile(builder.build(), backend)
    small = provider.compile(_bell_measured(), backend)
    with pytest.raises(PlanNotAllowedError, match="6 qubits"):
        provider.submit([small, compiled], execution_limits(), [])
    assert fake_sdk.samplers == []


def test_submit_failure_is_redacted(ibm_env: dict[str, str], fake_sdk: Any) -> None:
    fake_sdk.run_error = RuntimeError(f"rejected {API_KEY}")
    provider = _verified(ibm_env, fake_sdk)
    (backend, *_) = provider.list_backends()
    with pytest.raises(ProviderError) as info:
        provider.submit([provider.compile(_bell_measured(), backend)], execution_limits(), [])
    assert API_KEY not in str(info.value)


# --- Estados y resultados ---------------------------------------------------------------------


def _submitted(env: dict[str, str], sdk: Any) -> tuple[IBMQuantumProvider, str, str]:
    provider = _verified(env, sdk)
    (backend, *_) = provider.list_backends()
    handle = provider.submit([provider.compile(_bell_measured(), backend)], execution_limits(), [])
    return provider, handle.job_id, backend.name


def test_poll_normalizes_states(ibm_env: dict[str, str], fake_sdk: Any) -> None:
    fake_sdk.job_kwargs = {"statuses": ["INITIALIZING", "QUEUED", "RUNNING", "DONE"]}
    provider, job_id, _ = _submitted(ibm_env, fake_sdk)
    states = [provider.poll(job_id) for _ in range(4)]
    assert [s.state for s in states] == ["queued", "queued", "running", "done"]
    assert [s.provider_status for s in states] == ["INITIALIZING", "QUEUED", "RUNNING", "DONE"]


def test_poll_accepts_enum_statuses(ibm_env: dict[str, str], fake_sdk: Any) -> None:
    class _Status:
        name = "running"

    provider, job_id, _ = _submitted(ibm_env, fake_sdk)
    fake_sdk.service_obj.jobs[job_id].status = _Status
    assert provider.poll(job_id).state == "running"


def test_poll_unknown_state_is_explicit_error(ibm_env: dict[str, str], fake_sdk: Any) -> None:
    fake_sdk.job_kwargs = {"statuses": ["TELEPORTED"]}
    provider, job_id, _ = _submitted(ibm_env, fake_sdk)
    with pytest.raises(ProviderError, match="TELEPORTED"):
        provider.poll(job_id)


def test_poll_error_message_is_redacted(ibm_env: dict[str, str], fake_sdk: Any) -> None:
    fake_sdk.job_kwargs = {"statuses": ["ERROR"], "error": f"bad instance {CRN}"}
    provider, job_id, _ = _submitted(ibm_env, fake_sdk)
    snapshot = provider.poll(job_id)
    assert snapshot.state == "error"
    assert snapshot.error is not None
    assert CRN not in snapshot.error


def test_fetch_done_result_is_big_endian_with_provenance(
    ibm_env: dict[str, str], fake_sdk: Any
) -> None:
    fake_sdk.job_kwargs = {"statuses": ["DONE"]}
    fake_sdk.counts_le = {"01": 600, "10": 424}  # Qiskit: bit clásico 0 a la derecha
    provider, job_id, backend = _submitted(ibm_env, fake_sdk)
    result = provider.fetch(job_id, qubits=(10, 11))
    assert result.counts is not None
    assert [dict(pub) for pub in result.counts] == [{"10": 600, "01": 424}]
    assert result.backend == backend
    assert not result.backend_is_simulator
    assert not result.backend_is_local
    assert result.instance_fingerprint == fingerprint(CRN)
    assert result.qpu_seconds == 2.0
    assert result.timestamps["running"] == "2026-12-10T12:04:50Z"
    calibration: Any = result.calibration
    assert calibration["qubits"]["10"]["readout_error"] == 0.01
    assert "t2_s" not in calibration["qubits"]["11"]
    assert calibration["two_qubit_gate_errors"] == {"cz_10_11": 0.004}
    assessment = assess_evidence(result, account=provider.account, expected_backend=backend)
    assert assessment.evidence_class == "hardware_measured"


def test_fetch_returns_counts_of_each_pub_in_order(ibm_env: dict[str, str], fake_sdk: Any) -> None:
    fake_sdk.job_kwargs = {"statuses": ["DONE"]}
    fake_sdk.counts_le = [{"001": 7, "110": 3}, {"01": 10}]
    provider = _verified(ibm_env, fake_sdk)
    (backend, *_) = provider.list_backends()
    batch = [
        provider.compile(_ghz3_measured(), backend),
        provider.compile(_bell_measured(), backend),
    ]
    job_id = provider.submit(batch, execution_limits(), []).job_id
    result = provider.fetch(job_id)
    assert result.counts is not None
    assert [dict(pub) for pub in result.counts] == [{"100": 7, "011": 3}, {"10": 10}]


def test_fetch_prefers_qpu_charge_time(ibm_env: dict[str, str], fake_sdk: Any) -> None:
    fake_sdk.job_kwargs = {
        "statuses": ["DONE"],
        "usage": {"qpu_charge_time_seconds": 3.5, "quantum_seconds": 2},
    }
    provider, job_id, _ = _submitted(ibm_env, fake_sdk)
    assert provider.fetch(job_id).qpu_seconds == 3.5


def test_fetch_pending_job_has_no_counts(ibm_env: dict[str, str], fake_sdk: Any) -> None:
    fake_sdk.job_kwargs = {"statuses": ["QUEUED"], "usage": {}, "timestamps": {"created": "t"}}
    provider, job_id, backend = _submitted(ibm_env, fake_sdk)
    result = provider.fetch(job_id)
    assert result.state == "queued"
    assert result.counts is None
    assert dict(result.calibration) == {}
    assessment = assess_evidence(result, account=provider.account, expected_backend=backend)
    assert set(assessment.failed) == {"job_done", "executed_timestamp", "qpu_usage_positive"}


def test_fetch_from_other_instance_is_unverified(ibm_env: dict[str, str], fake_sdk: Any) -> None:
    fake_sdk.job_kwargs = {"statuses": ["DONE"], "instance": CRN.replace("inst", "other")}
    provider, job_id, backend = _submitted(ibm_env, fake_sdk)
    result = provider.fetch(job_id)
    assessment = assess_evidence(result, account=provider.account, expected_backend=backend)
    assert assessment.failed == ("instance_matches",)


def test_recover_job_by_id_requires_verification(ibm_env: dict[str, str], fake_sdk: Any) -> None:
    fake_sdk.job_kwargs = {"statuses": ["DONE"]}
    _, job_id, _ = _submitted(ibm_env, fake_sdk)
    fresh = _provider(ibm_env, fake_sdk)
    with pytest.raises(PlanNotAllowedError):
        fresh.fetch(job_id)
    fresh.verify_account()
    assert fresh.fetch(job_id).counts is not None


def test_recover_unknown_job_is_provider_error(ibm_env: dict[str, str], fake_sdk: Any) -> None:
    provider = _verified(ibm_env, fake_sdk)
    with pytest.raises(ProviderError, match="no se encontró"):
        provider.poll("job-999")


def test_cancel(ibm_env: dict[str, str], fake_sdk: Any) -> None:
    provider, job_id, _ = _submitted(ibm_env, fake_sdk)
    provider.cancel(job_id)
    assert fake_sdk.service_obj.jobs[job_id].cancelled
    assert provider.poll(job_id).state == "cancelled"


def test_software_versions(ibm_env: dict[str, str], fake_sdk: Any) -> None:
    assert _provider(ibm_env, fake_sdk).software_versions()["qiskit-ibm-runtime"] == "0.52.1"


def test_execution_options_document_what_submit_sets(
    ibm_env: dict[str, str], fake_sdk: Any
) -> None:
    options = _provider(ibm_env, fake_sdk).execution_options()
    assert options["mode"] == "job"
    assert options["optimization_level"] == 3
    assert options["twirling"] is False
    assert options["dynamical_decoupling"] is False


def test_unmeasured_circuit_cannot_be_compiled(ibm_env: dict[str, str], fake_sdk: Any) -> None:
    provider = _verified(ibm_env, fake_sdk)
    (backend, *_) = provider.list_backends()
    with pytest.raises(ValueError, match="medida"):
        provider.compile(bell(), backend)


# Calibración completa del job (#140, entrega C).


def test_fetch_full_calibration_uses_the_prediction_contract(
    ibm_env: dict[str, str], fake_sdk: Any, fakes: Any
) -> None:
    fake_sdk.job_kwargs = {"statuses": ["DONE"], "properties": fakes.full_properties(20)}
    provider, job_id, backend = _submitted(ibm_env, fake_sdk)
    calibration: Any = provider.fetch(job_id, qubits=(10, 11)).calibration
    assert calibration["format"] == CALIBRATION_FORMAT == "noise_calibration.v1"
    assert calibration["source"] == "job.properties()"
    assert calibration["last_update"] == "2026-12-10T11:00:00Z"
    assert re.fullmatch(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d+Z", calibration["captured_at"])
    assert calibration["backend"] == backend
    assert calibration["qubits"]["10"] == {
        "t1_s": pytest.approx(110e-6),
        "t2_s": pytest.approx(80e-6),
        "readout_error": 0.02,
        "prob_meas1_prep0": 0.01,
        "prob_meas0_prep1": 0.03,
        "readout_length_s": pytest.approx(1.2e-6),
    }
    cz = [g for g in calibration["gates"] if g["gate"] == "cz"]
    assert [g["qubits"] for g in cz] == [[10, 11], [11, 10]]
    assert all(g["error"] == 4e-3 and g["length_s"] == pytest.approx(68e-9) for g in cz)
    assert calibration["two_qubit_gate_errors"] == {
        "cx_10_11": 5e-3,
        "cx_11_10": 5e-3,
        "cz_10_11": 4e-3,
        "cz_11_10": 4e-3,
    }
    assert calibration["not_captured"] == list(NOT_CAPTURED)
    assert "t2_star" in NOT_CAPTURED
    assert "rep_delay" in NOT_CAPTURED


def test_full_calibration_never_invents_missing_values(
    ibm_env: dict[str, str], fake_sdk: Any, fakes: Any
) -> None:
    props = fakes.full_properties(20)
    data = props.to_dict()
    for entry in data["qubits"]:  # sin P(1|0), P(0|1) ni duración de lectura
        entry[:] = [p for p in entry if not p["name"].startswith(("prob_meas", "readout_length"))]
    for gate in data["gates"]:  # sin duraciones de puerta ni error de la cz 10-11
        gate["parameters"] = [p for p in gate["parameters"] if p["name"] != "gate_length"]
        if gate["gate"] == "cz" and gate["qubits"] == [10, 11]:
            gate["parameters"] = []
    fake_sdk.job_kwargs = {"statuses": ["DONE"], "properties": props}
    provider, job_id, _ = _submitted(ibm_env, fake_sdk)
    calibration: Any = provider.fetch(job_id, qubits=(10, 11)).calibration
    assert calibration["format"] == CALIBRATION_FORMAT
    for q in ("10", "11"):
        assert set(calibration["qubits"][q]) == {"t1_s", "t2_s", "readout_error"}
    assert all(g["length_s"] is None for g in calibration["gates"])
    (cz_10_11,) = [g for g in calibration["gates"] if g["gate"] == "cz" and g["qubits"] == [10, 11]]
    assert cz_10_11["error"] is None  # no publicado: null, nunca 0
    assert "cz_10_11" not in calibration["two_qubit_gate_errors"]
    assert calibration["two_qubit_gate_errors"]["cz_11_10"] == 4e-3


@pytest.mark.parametrize("properties", [RuntimeError("sin propiedades"), "none"])
def test_done_job_without_properties_has_empty_calibration(
    ibm_env: dict[str, str], fake_sdk: Any, properties: object
) -> None:
    fake_sdk.job_kwargs = {"statuses": ["DONE"], "properties": properties}
    provider, job_id, _ = _submitted(ibm_env, fake_sdk)
    assert dict(provider.fetch(job_id, qubits=(10, 11)).calibration) == {}


def test_unnormalizable_properties_fall_back_to_the_previous_capture(
    ibm_env: dict[str, str], fake_sdk: Any, fakes: Any
) -> None:
    # Las propiedades solo describen 5 qubits: noise_calibration rechaza el 10 y el 11.
    fake_sdk.job_kwargs = {"statuses": ["DONE"], "properties": fakes.full_properties(5)}
    provider, job_id, _ = _submitted(ibm_env, fake_sdk)
    calibration: Any = provider.fetch(job_id, qubits=(10, 11)).calibration
    assert "format" not in calibration
    assert calibration["source"] == "job.properties()"
    assert calibration["last_update"] == "2026-12-10T11:00:00Z"
    assert set(calibration["qubits"]) == {"10", "11"}
