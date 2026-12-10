"""Tests de los contratos del Core (#23): invariantes, inmutabilidad y Protocols."""

from __future__ import annotations

import dataclasses
from collections.abc import Mapping
from typing import Any

import pytest

from umbral.core.contracts import (
    RESULT_SCHEMA_VERSION,
    Capability,
    Circuit,
    EngineAdapter,
    EngineInfo,
    EngineOptions,
    EngineOutput,
    Environment,
    Experiment,
    JSONValue,
    Params,
    ResourceEstimate,
    Result,
    SeedTree,
    Verdict,
)

GHZ = {"000": 0.5, "111": 0.5}


# --- Implementaciones mínimas que deben satisfacer los Protocols -------------------------------


@dataclasses.dataclass(frozen=True)
class _Circuit:
    num_qubits: int


class _FakeEngine:
    name = "fake"

    def available(self) -> bool:
        return True

    def capabilities(self, env: Environment) -> Capability:
        return Capability(methods=frozenset({"statevector"}), precisions=frozenset({"complex128"}))

    def estimate(self, circuit: Circuit, opts: EngineOptions) -> ResourceEstimate:
        return ResourceEstimate(memory_bytes=16 * 2**circuit.num_qubits, feasible=True)

    def run(self, circuit: Circuit, opts: EngineOptions, seed: int) -> EngineOutput:
        return EngineOutput(probabilities=GHZ)


class _GHZExperiment:
    id = "ghz.v1"
    question = "¿Prepara el motor un estado GHZ de 3 qubits?"

    def parameters_schema(self) -> Mapping[str, JSONValue]:
        return {"type": "object", "properties": {"n": {"type": "integer"}}}

    def build(self, params: Params) -> Circuit:
        n = params["n"]
        assert isinstance(n, int)
        return _Circuit(num_qubits=n)

    def validate(self, params: Params, output: EngineOutput) -> Verdict:
        assert output.probabilities is not None
        err = max(abs(output.probabilities.get(k, 0.0) - v) for k, v in GHZ.items())
        return Verdict(status="pass" if err < 1e-9 else "fail", detail="GHZ", max_error=err)


def test_reference_implementations_satisfy_protocols() -> None:
    engine: EngineAdapter = _FakeEngine()
    experiment: Experiment = _GHZExperiment()
    assert isinstance(engine, EngineAdapter)
    assert isinstance(experiment, Experiment)
    circuit = experiment.build({"n": 3})
    assert isinstance(circuit, _Circuit)
    out = engine.run(circuit, EngineOptions(method="statevector"), seed=1)
    assert experiment.validate({"n": 3}, out).passed


def test_object_missing_methods_is_not_an_engine() -> None:
    class _Incomplete:
        name = "x"

        def available(self) -> bool:
            return False

    assert not isinstance(_Incomplete(), EngineAdapter)


# --- Capability ------------------------------------------------------------------------------


def test_capability_valid() -> None:
    cap = Capability(
        methods=frozenset({"stabilizer"}), precisions=frozenset({"complex64"}), clifford_only=True
    )
    assert cap.clifford_only


@pytest.mark.parametrize(
    "kwargs",
    [
        {"methods": frozenset(), "precisions": frozenset({"complex128"})},
        {"methods": frozenset({"statevector"}), "precisions": frozenset()},
        {
            "methods": frozenset({"statevector"}),
            "precisions": frozenset({"complex128"}),
            "max_qubits_hint": 0,
        },
        {
            "methods": frozenset({"statevector", "stabilizer"}),
            "precisions": frozenset({"complex128"}),
            "clifford_only": True,
        },
    ],
)
def test_capability_rejects_invalid(kwargs: dict[str, Any]) -> None:
    with pytest.raises(ValueError, match=r"Capability|clifford_only"):
        Capability(**kwargs)


# --- Opciones y estimación ---------------------------------------------------------------------


def test_engine_options_shots() -> None:
    assert EngineOptions(method="mps").shots is None
    with pytest.raises(ValueError, match="shots"):
        EngineOptions(method="mps", shots=0)


def test_resource_estimate_requires_reason_when_infeasible() -> None:
    with pytest.raises(ValueError, match="motivo"):
        ResourceEstimate(memory_bytes=2**40, feasible=False)
    with pytest.raises(ValueError, match="negativo"):
        ResourceEstimate(memory_bytes=-1, feasible=True)
    assert not ResourceEstimate(memory_bytes=2**40, feasible=False, reason="sin RAM").feasible


# --- EngineOutput ------------------------------------------------------------------------------


def test_engine_output_accepts_probabilities_and_counts() -> None:
    out = EngineOutput(probabilities=GHZ, counts={"000": 498, "111": 502})
    assert out.counts is not None
    assert sum(out.counts.values()) == 1000


def test_engine_output_tolerates_float32_rounding() -> None:
    EngineOutput(probabilities={"000": 0.5 + 3e-8, "111": 0.5})


@pytest.mark.parametrize(
    ("kwargs", "match"),
    [
        ({}, "probabilities o counts"),
        ({"probabilities": {"00": 0.5, "111": 0.5}}, "longitudes"),
        ({"probabilities": {"0a": 1.0}}, "cadena de bits"),
        ({"probabilities": {"": 1.0}}, "cadena de bits"),
        ({"probabilities": {"0": 0.7, "1": 0.7}}, "suman"),
        ({"probabilities": {"0": -0.5, "1": 1.5}}, r"\[0, 1\]"),
        ({"counts": {"01": -1}}, "negativos"),
        ({"probabilities": {"0": 1.0}, "counts": {"00": 3}}, "anchos"),
    ],
)
def test_engine_output_rejects_invalid(kwargs: dict[str, Any], match: str) -> None:
    with pytest.raises(ValueError, match=match):
        EngineOutput(**kwargs)


def test_engine_output_is_immutable_even_if_source_changes() -> None:
    source = dict(GHZ)
    out = EngineOutput(probabilities=source)
    source["000"] = 1.0
    assert out.probabilities == GHZ
    with pytest.raises(TypeError):
        out.probabilities["000"] = 0.0  # type: ignore[index]
    with pytest.raises(dataclasses.FrozenInstanceError):
        out.counts = {}  # type: ignore[misc]


# --- Verdict, semillas, motor -------------------------------------------------------------------


def test_verdict() -> None:
    assert Verdict(status="pass", detail="ok").passed
    assert not Verdict(status="inconclusive", detail="pocas muestras").passed
    with pytest.raises(ValueError, match="detail"):
        Verdict(status="fail", detail="")
    with pytest.raises(ValueError, match="max_error"):
        Verdict(status="fail", detail="x", max_error=float("nan"))


@pytest.mark.parametrize("seed", [-1, 2**64])
def test_seed_tree_bounds(seed: int) -> None:
    with pytest.raises(ValueError, match="semilla"):
        SeedTree(root=seed, repetitions=())
    with pytest.raises(ValueError, match="semilla"):
        SeedTree(root=0, repetitions=(seed,))


def test_engine_info_requires_name_and_version() -> None:
    with pytest.raises(ValueError, match="EngineInfo"):
        EngineInfo(name="", version="1", method="statevector", precision="complex128")


# --- Result ------------------------------------------------------------------------------------

ENGINE = EngineInfo(name="fake", version="0.1", method="statevector", precision="complex128")


def _result(**overrides: Any) -> Result:
    base: dict[str, Any] = {
        "run_id": "run-1",
        "experiment_id": "ghz.v1",
        "result_kind": "simulated",
        "evidence_class": "simulated",
        "params": {"n": 3},
        "seeds": SeedTree(root=42, repetitions=(1, 2)),
        "environment": {"python": "3.12"},
        "engine": ENGINE,
        "selection_reason": "única opción",
        "metrics": ({"wall_s": 0.1}, {"wall_s": 0.2}),
        "summary": {"wall_s_median": 0.15},
        "verdict": Verdict(status="pass", detail="ok"),
    }
    base.update(overrides)
    return Result(**base)


def test_result_valid_and_immutable() -> None:
    params = {"n": 3}
    result = _result(params=params)
    params["n"] = 99
    assert result.params == {"n": 3}
    assert result.repetitions == 2
    assert result.schema_version == RESULT_SCHEMA_VERSION
    with pytest.raises(TypeError):
        result.metrics[0]["wall_s"] = 0.0  # type: ignore[index]


def test_theoretical_result_may_omit_engine() -> None:
    assert _result(result_kind="theoretical", engine=None).engine is None


@pytest.mark.parametrize(
    ("overrides", "match"),
    [
        ({"run_id": ""}, "run_id"),
        ({"metrics": ()}, "al menos una repetición"),
        ({"seeds": SeedTree(root=1, repetitions=(1,))}, "una semilla por repetición"),
        ({"engine": None}, "theoretical"),
        ({"result_kind": "hardware"}, "hardware_run.v1"),
    ],
)
def test_result_rejects_invalid(overrides: dict[str, Any], match: str) -> None:
    with pytest.raises(ValueError, match=match):
        _result(**overrides)
