"""Estimación del tiempo de QPU antes de enviar (#98): fórmula de IBM, bordes y monotonía.

Sin red ni SDK. Los bordes son exactos porque la estimación trabaja en microsegundos enteros.
"""

from __future__ import annotations

import dataclasses

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from umbral.core.hardware import AccountCheck, PlanNotAllowedError, QuotaError
from umbral.hardware.cost import (
    DEFAULT_REP_DELAY_US,
    ESTIMATE_METHOD,
    JOB_OVERHEAD_US,
    TYPICAL_CIRCUIT_LENGTH_US,
    check_estimate,
    estimate_job,
)
from umbral.hardware.limits import (
    MAX_EXECUTION_TIME_S,
    MAX_EXECUTIONS_PER_JOB,
    MIN_REMAINING_SECONDS,
    execution_limits,
)

LIMITS = dataclasses.replace(execution_limits(), max_executions=None)  # solo tiempo y cuota


def _account(remaining: float) -> AccountCheck:
    return AccountCheck(
        provider="ibm_quantum",
        plan="open",
        pricing_type="free",
        region="us-east",
        instance_fingerprint="0123456789abcdef",
        usage_remaining_seconds=remaining,
        usage_limit_seconds=600.0,
    )


@pytest.mark.parametrize("executions", [1, 1024, 3072, 24 * 1024, 80_000])
def test_defaults_are_ibm_quick_formula(executions: int) -> None:
    estimate = estimate_job(1, executions)
    assert estimate.seconds == pytest.approx(2 + 0.00035 * executions)
    assert estimate.overhead_us == JOB_OVERHEAD_US
    assert estimate.per_execution_us == DEFAULT_REP_DELAY_US + TYPICAL_CIRCUIT_LENGTH_US


def test_executions_are_circuits_times_shots() -> None:
    estimate = estimate_job(3, 1024)
    assert estimate.executions == 3072
    assert estimate.total_us == 2_000_000 + 350 * 3072
    assert estimate.to_dict() == {
        "method": ESTIMATE_METHOD,
        "circuits": 3,
        "shots": 1024,
        "executions": 3072,
        "overhead_us": 2_000_000,
        "per_execution_us": 350,
        "seconds": 3.0752,
    }


def test_known_circuit_length_and_rep_delay() -> None:
    estimate = estimate_job(2, 1000, rep_delay_us=100, circuit_length_us=50)
    assert estimate.total_us == 2_000_000 + 150 * 2000


@pytest.mark.parametrize(
    ("circuits", "shots", "kwargs"),
    [
        (0, 1024, {}),
        (1, 0, {}),
        (1, 1024, {"rep_delay_us": -1}),
        (1, 1024, {"circuit_length_us": -1}),
    ],
)
def test_rejects_invalid_arguments(circuits: int, shots: int, kwargs: dict[str, int]) -> None:
    with pytest.raises(ValueError, match=r"CostEstimate|negativos"):
        estimate_job(circuits, shots, **kwargs)


def test_rejects_negative_times() -> None:
    estimate = estimate_job(1, 1)
    with pytest.raises(ValueError, match="negativos"):
        dataclasses.replace(estimate, overhead_us=-1)


# --- Borde del tope por job (30 s) ------------------------------------------------------------


def test_exactly_30_seconds_is_allowed() -> None:
    # 2 s + 350 µs · 80 000 = 30 s exactos.
    estimate = estimate_job(80, 1000)
    assert estimate.total_us == MAX_EXECUTION_TIME_S * 1_000_000
    assert estimate.fits(MAX_EXECUTION_TIME_S)
    check_estimate(None, LIMITS, estimate)
    check_estimate(_account(600), LIMITS, estimate)


def test_one_execution_over_30_seconds_aborts_with_code_4() -> None:
    estimate = estimate_job(1, 80_001)
    assert not estimate.fits(MAX_EXECUTION_TIME_S)
    for account in (None, _account(600)):
        with pytest.raises(PlanNotAllowedError, match="supera el tope de 30 s") as info:
            check_estimate(account, LIMITS, estimate)
        assert info.value.exit_code == 4


# --- Borde del tope de ejecuciones por job (#97) ----------------------------------------------


def test_exactly_the_execution_cap_is_allowed() -> None:
    estimate = estimate_job(16, 4096)
    assert estimate.executions == MAX_EXECUTIONS_PER_JOB
    check_estimate(None, execution_limits(4096), estimate)
    check_estimate(_account(600), execution_limits(4096), estimate)


def test_one_execution_over_the_cap_aborts_with_code_4() -> None:
    estimate = estimate_job(1, MAX_EXECUTIONS_PER_JOB + 1)
    assert estimate.fits(MAX_EXECUTION_TIME_S)  # cabe en 30 s: lo frena el tope de ejecuciones
    for account in (None, _account(600)):
        with pytest.raises(PlanNotAllowedError, match="supera el tope de 65536 por job") as info:
            check_estimate(account, execution_limits(), estimate)
        assert info.value.exit_code == 4


def test_the_execution_cap_leaves_a_margin_under_the_time_cap() -> None:
    seconds = estimate_job(1, MAX_EXECUTIONS_PER_JOB).seconds
    assert seconds == pytest.approx(24.9376)
    assert seconds <= MAX_EXECUTION_TIME_S - 5


# --- Borde de la cuota (restante menos la reserva) --------------------------------------------


def test_estimate_equal_to_quota_minus_reserve_is_allowed() -> None:
    estimate = estimate_job(1, 1024)  # 2,3584 s
    check_estimate(_account(MIN_REMAINING_SECONDS + 2.3584), LIMITS, estimate)


@pytest.mark.parametrize("remaining", [MIN_REMAINING_SECONDS + 2.358399, 62.0, 60.0])
def test_estimate_over_quota_minus_reserve_aborts_with_code_4(remaining: float) -> None:
    with pytest.raises(QuotaError, match="no cabe en la cuota restante") as info:
        check_estimate(_account(remaining), LIMITS, estimate_job(1, 1024))
    assert info.value.exit_code == 4


def test_without_account_only_the_job_cap_applies() -> None:
    check_estimate(None, LIMITS, estimate_job(24, 1024))


# --- Propiedades ------------------------------------------------------------------------------

_POSITIVE = st.integers(min_value=1, max_value=100_000)
_DELAY = st.integers(min_value=0, max_value=10_000)


@settings(max_examples=200, deadline=None)
@given(
    circuits=_POSITIVE,
    shots=_POSITIVE,
    rep_delay=_DELAY,
    length=_DELAY,
    extra=st.tuples(_DELAY, _DELAY, _DELAY, _DELAY),
)
def test_estimate_is_monotonic(
    circuits: int, shots: int, rep_delay: int, length: int, extra: tuple[int, int, int, int]
) -> None:
    base = estimate_job(circuits, shots, rep_delay_us=rep_delay, circuit_length_us=length)
    more = estimate_job(
        circuits + extra[0],
        shots + extra[1],
        rep_delay_us=rep_delay + extra[2],
        circuit_length_us=length + extra[3],
    )
    assert base.total_us >= JOB_OVERHEAD_US
    assert more.total_us >= base.total_us
    assert more.seconds >= base.seconds


@settings(max_examples=200, deadline=None)
@given(circuits=_POSITIVE, shots=_POSITIVE, budget=st.floats(0, 1_000), slack=st.floats(0, 1_000))
def test_fits_is_monotonic_in_the_budget(
    circuits: int, shots: int, budget: float, slack: float
) -> None:
    estimate = estimate_job(circuits, shots)
    if estimate.fits(budget):
        assert estimate.fits(budget + slack)
    assert estimate.fits(estimate.seconds)
