"""Contratos de hardware del Core (#83): invariantes de valores y regla de evidencia."""

from __future__ import annotations

import dataclasses
from typing import Any

import pytest

from umbral.core.hardware import (
    EVIDENCE_CHECKS,
    AccountCheck,
    AuthenticationError,
    BackendDescriptor,
    BackendSelectionError,
    CompiledCircuit,
    EvidenceAssessment,
    ExecutionLimits,
    HardwareError,
    JobHandle,
    NotConfiguredError,
    PlanNotAllowedError,
    ProviderError,
    ProviderResult,
    QPUProvider,
    QuotaError,
    assess_evidence,
)

ACCOUNT = AccountCheck(
    provider="fake",
    plan="open",
    pricing_type="free",
    region="us-east",
    instance_fingerprint="0123456789abcdef",
    usage_remaining_seconds=500.0,
    usage_limit_seconds=600.0,
)


def _result(**changes: Any) -> ProviderResult:
    base: dict[str, Any] = {
        "job_id": "job-1",
        "state": "done",
        "provider_status": "DONE",
        "backend": "ibm_fake",
        "backend_is_simulator": False,
        "backend_is_local": False,
        "instance_fingerprint": "0123456789abcdef",
        "counts": ({"00": 6, "11": 4},),
        "timestamps": {"created": "t0", "running": "t1", "finished": "t2"},
        "qpu_seconds": 1.5,
    }
    base.update(changes)
    return ProviderResult(**base)


# --- Valores ---------------------------------------------------------------------------------


def test_backend_descriptor_rejects_simulators() -> None:
    with pytest.raises(ValueError, match="simulador"):
        BackendDescriptor(provider="ibm", name="aer_simulator", num_qubits=30, simulator=True)


@pytest.mark.parametrize(
    ("kwargs", "match"),
    [({"name": ""}, "name"), ({"num_qubits": 0}, "num_qubits")],
)
def test_backend_descriptor_rejects_invalid(kwargs: dict[str, Any], match: str) -> None:
    base: dict[str, Any] = {"provider": "ibm", "name": "ibm_x", "num_qubits": 5}
    with pytest.raises(ValueError, match=match):
        BackendDescriptor(**(base | kwargs))


def test_values_are_frozen() -> None:
    backend = BackendDescriptor(provider="ibm", name="ibm_x", num_qubits=5)
    with pytest.raises(dataclasses.FrozenInstanceError):
        backend.name = "otro"  # type: ignore[misc]


@pytest.mark.parametrize(
    "kwargs",
    [
        {"shots": 0, "max_execution_time_s": 1, "max_qubits": 1},
        {"shots": 1, "max_execution_time_s": 0, "max_qubits": 1},
        {"shots": 1, "max_execution_time_s": 1, "max_qubits": 0},
        {"shots": 1, "max_execution_time_s": 1, "max_qubits": 1, "max_circuits": 0},
        {"shots": 1, "max_execution_time_s": 1, "max_qubits": 1, "max_executions": 0},
    ],
)
def test_execution_limits_reject_non_positive(kwargs: dict[str, int]) -> None:
    with pytest.raises(ValueError, match="ExecutionLimits"):
        ExecutionLimits(**kwargs)


def test_account_check_requires_fingerprint_and_non_negative_quota() -> None:
    with pytest.raises(ValueError, match="instance_fingerprint"):
        dataclasses.replace(ACCOUNT, instance_fingerprint="")
    with pytest.raises(ValueError, match="negativo"):
        dataclasses.replace(ACCOUNT, usage_remaining_seconds=-1.0)


def test_execution_limits_default_to_one_circuit() -> None:
    limits = ExecutionLimits(shots=1, max_execution_time_s=1, max_qubits=1)
    assert limits.max_circuits == 1
    assert limits.max_executions is None  # sin tope propio de ejecuciones


def test_compiled_circuit_layout_and_measurements() -> None:
    base: dict[str, Any] = {
        "backend": "ibm_x",
        "num_qubits": 2,
        "num_clbits": 2,
        "original_qasm3": "x",
        "transpiled_qasm3": "y",
        "layout": (3, 4),
        "depth": 3,
        "ops": {"cz": 1},
    }
    compiled = CompiledCircuit(**base)
    with pytest.raises(TypeError):
        compiled.ops["cz"] = 2  # type: ignore[index]
    with pytest.raises(ValueError, match="layout"):
        dataclasses.replace(compiled, layout=(3,))
    with pytest.raises(ValueError, match="medida"):
        dataclasses.replace(compiled, num_clbits=0)
    assert compiled.initial_layout == ()  # el proveedor puede no informarlo
    assert dataclasses.replace(compiled, initial_layout=[4, 3]).initial_layout == (4, 3)
    with pytest.raises(ValueError, match="initial_layout"):
        dataclasses.replace(compiled, initial_layout=(3,))


def test_payload_is_excluded_from_equality_and_repr() -> None:
    a = CompiledCircuit("b", 1, 1, "x", "y", (0,), 1, {}, payload=object())
    b = CompiledCircuit("b", 1, 1, "x", "y", (0,), 1, {}, payload=object())
    assert a == b
    assert "payload" not in repr(a)


def test_job_handle_requires_id() -> None:
    with pytest.raises(ValueError, match="job_id"):
        JobHandle(provider="ibm", job_id="", backend="b", submitted_at="t")


@pytest.mark.parametrize(
    ("counts", "match"),
    [
        ({"00": 1, "1": 1}, r"counts\[1\].*igual longitud"),
        ({"0a": 1}, r"counts\[1\].*cadenas de bits"),
        ({"00": -1}, r"counts\[1\].*negativos"),
    ],
)
def test_provider_result_validates_counts_of_each_pub(counts: dict[str, int], match: str) -> None:
    with pytest.raises(ValueError, match=match):
        _result(counts=({"0": 1}, counts))


def test_provider_result_allows_pubs_of_different_widths() -> None:
    result = _result(counts=[{"00": 6, "11": 4}, {"000": 5, "111": 5}])
    assert isinstance(result.counts, tuple)
    assert [dict(pub) for pub in result.counts] == [{"00": 6, "11": 4}, {"000": 5, "111": 5}]


def test_provider_result_freezes_mappings() -> None:
    result = _result(tags=["a"])
    assert result.tags == ("a",)
    with pytest.raises(TypeError):
        result.timestamps["running"] = "x"  # type: ignore[index]
    assert result.counts is not None
    with pytest.raises(TypeError):
        result.counts[0]["00"] = 1  # type: ignore[index]


# --- Errores ---------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("cls", "code"),
    [
        (NotConfiguredError, 3),
        (PlanNotAllowedError, 4),
        (QuotaError, 4),
        (AuthenticationError, 5),
        (BackendSelectionError, 5),
        (ProviderError, 5),
    ],
)
def test_error_exit_codes(cls: type[HardwareError], code: int) -> None:
    error = cls("ibm_quantum", "mensaje")
    assert error.exit_code == code
    assert str(error) == "[ibm_quantum] mensaje"
    assert isinstance(error, HardwareError)


def test_quota_error_is_an_economic_barrier() -> None:
    assert issubclass(QuotaError, PlanNotAllowedError)


# --- Evidencia -------------------------------------------------------------------------------


def test_all_checks_true_is_hardware_measured() -> None:
    assessment = assess_evidence(_result(), account=ACCOUNT, expected_backend="ibm_fake")
    assert assessment.evidence_class == "hardware_measured"
    assert assessment.failed == ()
    assert tuple(assessment.checks) == EVIDENCE_CHECKS


@pytest.mark.parametrize(
    ("changes", "account", "expected", "failed"),
    [
        ({}, None, "ibm_fake", {"plan_verified", "instance_matches"}),
        ({"instance_fingerprint": "ffffffffffffffff"}, ACCOUNT, "ibm_fake", {"instance_matches"}),
        ({"instance_fingerprint": None}, ACCOUNT, "ibm_fake", {"instance_matches"}),
        ({"state": "error", "counts": None}, ACCOUNT, "ibm_fake", {"job_done"}),
        ({"counts": None}, ACCOUNT, "ibm_fake", {"job_done"}),
        ({"counts": ()}, ACCOUNT, "ibm_fake", {"job_done"}),
        ({}, ACCOUNT, "ibm_otro", {"backend_matches"}),
        ({}, ACCOUNT, None, {"backend_matches"}),
        ({"backend_is_simulator": True}, ACCOUNT, "ibm_fake", {"backend_physical"}),
        ({"backend_is_local": True}, ACCOUNT, "ibm_fake", {"backend_physical"}),
        ({"backend": None}, ACCOUNT, None, {"backend_matches", "backend_physical"}),
        ({"timestamps": {"created": "t0"}}, ACCOUNT, "ibm_fake", {"executed_timestamp"}),
        ({"timestamps": {"running": ""}}, ACCOUNT, "ibm_fake", {"executed_timestamp"}),
        ({"qpu_seconds": 0.0}, ACCOUNT, "ibm_fake", {"qpu_usage_positive"}),
        ({"qpu_seconds": None}, ACCOUNT, "ibm_fake", {"qpu_usage_positive"}),
    ],
)
def test_any_failed_check_is_unverified(
    changes: dict[str, Any],
    account: AccountCheck | None,
    expected: str | None,
    failed: set[str],
) -> None:
    assessment = assess_evidence(_result(**changes), account=account, expected_backend=expected)
    assert assessment.evidence_class == "unverified"
    assert set(assessment.failed) == failed


def test_evidence_assessment_rejects_inconsistent_class() -> None:
    checks = dict.fromkeys(EVIDENCE_CHECKS, True)
    with pytest.raises(ValueError, match="hardware_measured"):
        EvidenceAssessment("unverified", checks)
    with pytest.raises(ValueError, match="hardware_measured"):
        EvidenceAssessment("hardware_measured", checks | {"job_done": False})
    with pytest.raises(ValueError, match="EVIDENCE_CHECKS"):
        EvidenceAssessment("unverified", {"job_done": False})


# --- Protocolo -------------------------------------------------------------------------------


def test_protocol_is_runtime_checkable() -> None:
    assert not isinstance(object(), QPUProvider)
