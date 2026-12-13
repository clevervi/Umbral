"""Prueba de integración del catálogo, configuración TOML y ciclo de vida (#27)."""

from __future__ import annotations

import json
import math
from collections.abc import Mapping
from pathlib import Path

from umbral import __version__
from umbral.core.config import (
    load_experiment_config,
    loads_experiment_config,
    validate_parameters,
)
from umbral.core.contracts import EngineOutput, JSONValue, Params, Verdict
from umbral.core.lifecycle import RunRequest, run_experiment
from umbral.core.registry import ExperimentRegistry, default_registry
from umbral.core.validation import dumps_result, loads_result
from umbral.engines.ir import Circuit, CircuitBuilder
from umbral.engines.reference import ReferenceEngine

REPO_ROOT = Path(__file__).resolve().parents[2]


class _TrivialBellExperiment:
    """Experimento trivial de estado de Bell para validar el ciclo de vida extremo a extremo."""

    @property
    def id(self) -> str:
        return "bell_trivial.v1"

    @property
    def question(self) -> str:
        return "¿Produce el circuito de Bell probabilidades exactas 0,5 en 00 y 11?"

    def parameters_schema(self) -> Mapping[str, JSONValue]:
        return {
            "type": "object",
            "additionalProperties": False,
            "required": ["qubits"],
            "properties": {"qubits": {"type": "integer", "const": 2}},
        }

    def build(self, params: Params) -> Circuit:
        n = params["qubits"]
        assert isinstance(n, int)
        return CircuitBuilder(n, name="bell_trivial").h(0).cx(0, 1).build()

    def validate(self, params: Params, output: EngineOutput) -> Verdict:
        assert output.probabilities is not None
        expected = {"00": 0.5, "11": 0.5}
        keys = set(expected) | set(output.probabilities)
        error = max(abs(output.probabilities.get(k, 0.0) - expected.get(k, 0.0)) for k in keys)
        if math.isclose(error, 0.0, abs_tol=1e-9):
            return Verdict("pass", "estado de Bell reproducido", error)
        return Verdict("fail", "distribución inesperada", error)


def test_end_to_end_trivial_experiment_via_registry_toml_and_lifecycle() -> None:
    registry = ExperimentRegistry()
    registry.register(_TrivialBellExperiment())

    config = loads_experiment_config(
        """
[experiment]
id = "bell_trivial.v1"

[execution]
method = "statevector"
precision = "complex128"
repetitions = 2
root_seed = 27
engines = ["reference"]

[params]
qubits = 2
"""
    )
    assert config.params is not None
    experiment = registry.get(config.experiment_id)
    engine = ReferenceEngine()

    run_a = run_experiment(
        RunRequest(
            experiment=experiment,
            params=config.params,
            engine=engine,
            execution=config.execution,
            engine_version=__version__,
            environment={"source": "integration_test"},
            selection_reason="motor de referencia explícito",
        )
    )
    run_b = run_experiment(
        RunRequest(
            experiment=experiment,
            params=config.params,
            engine=engine,
            execution=config.execution,
            engine_version=__version__,
            environment={"source": "integration_test"},
        )
    )

    assert run_a.state == "completed"
    assert run_a.result is not None
    assert run_b.result is not None
    assert run_a.result.verdict.passed
    assert run_a.result.seeds == run_b.result.seeds
    assert run_a.run_id != run_b.run_id
    assert [(t.from_state, t.to_state) for t in run_a.transitions] == [
        ("declared", "validated"),
        ("validated", "running"),
        ("running", "completed"),
    ]

    roundtripped = loads_result(dumps_result(run_a.result))
    assert roundtripped == run_a.result
    serialized_run = json.loads(run_a.dumps())
    assert serialized_run["state"] == "completed"
    assert serialized_run["failure"] is None


def test_default_registry_resolves_shor_and_runs_toml_case() -> None:
    registry = default_registry(include_entry_points=False)
    config = load_experiment_config(REPO_ROOT / "experiments" / "shor_order.toml")
    experiment = registry.get(config.experiment_id)
    case = config.cases[0]
    validated = validate_parameters(experiment, case.params)

    run = run_experiment(
        RunRequest(
            experiment=experiment,
            params=validated,
            engine=ReferenceEngine(),
            execution=case.execution,
            engine_version=__version__,
            selection_reason="caso 0 de experiments/shor_order.toml",
        )
    )

    assert run.state == "completed"
    assert run.result is not None
    assert run.result.verdict.passed
    assert run.result.experiment_id == "shor_order.v1"
