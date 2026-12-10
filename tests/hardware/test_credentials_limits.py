"""Credenciales enmascaradas y límites de ejecución (#84)."""

from __future__ import annotations

import pytest

from umbral.core.hardware import AccountCheck, PlanNotAllowedError, QuotaError
from umbral.hardware.credentials import (
    IBMCredentials,
    fingerprint,
    parse_crn,
    redact,
)
from umbral.hardware.limits import (
    ALLOWED_PLANS,
    ALLOWED_PRICING_TYPES,
    ALLOWED_SHOTS,
    EXTENDED_SHOTS,
    MAX_EXECUTION_TIME_S,
    MAX_EXECUTIONS_PER_JOB,
    MIN_REMAINING_SECONDS,
    REQUIRED_REGION,
    SHOT_CHOICES,
    check_quota,
    execution_limits,
)

API_KEY = "fake-api-key-0123456789abcdef"
CRN = "crn:v1:bluemix:public:quantum-computing:us-east:a/acc0123:inst-4567-89ab::"


def test_from_env_reads_only_umbral_variables() -> None:
    env = {"IBM_QUANTUM_API_KEY": f" {API_KEY} ", "IBM_QUANTUM_INSTANCE": CRN}
    credentials = IBMCredentials.from_env(env)
    assert credentials is not None
    assert credentials.api_key == API_KEY
    assert credentials.instance_crn == CRN


@pytest.mark.parametrize(
    "env",
    [
        {},
        {"IBM_QUANTUM_API_KEY": API_KEY},
        {"IBM_QUANTUM_INSTANCE": CRN},
        {"IBM_QUANTUM_API_KEY": "", "IBM_QUANTUM_INSTANCE": CRN},
        {"QISKIT_IBM_TOKEN": API_KEY, "QISKIT_IBM_INSTANCE": CRN},
    ],
)
def test_from_env_missing_is_none(env: dict[str, str]) -> None:
    assert IBMCredentials.from_env(env) is None


def test_credentials_never_render_secrets() -> None:
    credentials = IBMCredentials(api_key=API_KEY, instance_crn=CRN)
    for text in (repr(credentials), str(credentials), f"{credentials}", f"{credentials!r}"):
        assert API_KEY not in text
        assert CRN not in text
        assert fingerprint(CRN) in text


def test_fingerprint_is_short_stable_and_one_way() -> None:
    value = fingerprint(CRN)
    assert len(value) == 16
    assert value == fingerprint(CRN)
    assert value != fingerprint(CRN + "x")
    assert "us-east" not in value


def test_redact_replaces_every_secret_longest_first() -> None:
    text = f"token={API_KEY} crn={CRN} prefix={API_KEY[:5]}"
    cleaned = redact(text, [API_KEY[:5], API_KEY, CRN, ""])
    assert API_KEY not in cleaned
    assert CRN not in cleaned
    assert cleaned.count("***") == 3


def test_parse_crn() -> None:
    info = parse_crn(CRN)
    assert info.service == "quantum-computing"
    assert info.region == "us-east"


@pytest.mark.parametrize(
    "bad", ["", "auto", "crn:v1:x", "abc:v1:a:b:c:d:e:f::", "crn:v1:a:b::r:c:d"]
)
def test_parse_crn_rejects_without_echoing(bad: str) -> None:
    with pytest.raises(ValueError, match="CRN") as info:
        parse_crn(bad)
    if bad:
        assert bad not in str(info.value)


def test_policy_constants() -> None:
    assert frozenset({"open"}) == ALLOWED_PLANS
    assert frozenset({"free"}) == ALLOWED_PRICING_TYPES
    assert REQUIRED_REGION == "us-east"
    assert ALLOWED_SHOTS == (256, 512, 1024, 2048, 4096)
    assert EXTENDED_SHOTS == (8192, 16384)
    assert SHOT_CHOICES == ALLOWED_SHOTS + EXTENDED_SHOTS
    assert MAX_EXECUTIONS_PER_JOB == 65_536
    # Diez minutos por 28 días: un job no puede consumir más de la mitad de un minuto.
    assert MAX_EXECUTION_TIME_S <= 30


@pytest.mark.parametrize("shots", ALLOWED_SHOTS)
def test_execution_limits_allowed(shots: int) -> None:
    limits = execution_limits(shots)
    assert limits.shots == shots
    assert limits.max_execution_time_s == MAX_EXECUTION_TIME_S
    assert limits.max_executions == MAX_EXECUTIONS_PER_JOB


@pytest.mark.parametrize("shots", [0, 1, 100, 3000, 32_768, 100_000])
def test_execution_limits_reject_other_shots(shots: int) -> None:
    with pytest.raises(ValueError, match="no permitido"):
        execution_limits(shots)


@pytest.mark.parametrize("shots", EXTENDED_SHOTS)
def test_extended_shots_need_a_marked_experiment(shots: int) -> None:
    with pytest.raises(PlanNotAllowedError, match="solo para circuitos marcados") as info:
        execution_limits(shots)
    assert info.value.exit_code == 4
    assert execution_limits(shots, max_shots=16384).shots == shots
    with pytest.raises(PlanNotAllowedError, match="superan el máximo de este experimento"):
        execution_limits(16384, max_shots=8192)


@pytest.mark.parametrize("max_shots", [1024, 2048, 5000])
def test_execution_limits_reject_invalid_maximum(max_shots: int) -> None:
    with pytest.raises(ValueError, match="no es un máximo válido"):
        execution_limits(1024, max_shots=max_shots)


def _account(remaining: float) -> AccountCheck:
    return AccountCheck("ibm_quantum", "open", "free", "us-east", "0" * 16, remaining, 600.0)


def test_check_quota_boundary() -> None:
    limits = execution_limits()
    check_quota(_account(MIN_REMAINING_SECONDS), limits)
    with pytest.raises(QuotaError, match="necesarios"):
        check_quota(_account(MIN_REMAINING_SECONDS - 0.5), limits)
    with pytest.raises(QuotaError):
        check_quota(_account(0), limits)
