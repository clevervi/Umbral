"""Pruebas unitarias de ``umbral.core.registry`` y ``umbral.core.config`` (#27)."""

from __future__ import annotations

import importlib.metadata
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest

from umbral.core.config import (
    ConfigError,
    ExecutionConfig,
    ExperimentCaseConfig,
    ParameterValidationError,
    load_experiments_dir,
    loads_experiment_config,
    validate_parameters,
)
from umbral.core.contracts import EngineOutput, JSONValue, Params, Verdict
from umbral.core.registry import (
    ENTRY_POINT_GROUP,
    ExperimentEntry,
    ExperimentRegistry,
    default_registry,
)

REPO_ROOT = Path(__file__).resolve().parents[2]


@dataclass(frozen=True)
class _DummyCircuit:
    num_qubits: int


class _DummyExperiment:
    def __init__(self, exp_id: str = "dummy.v1") -> None:
        self._id = exp_id

    @property
    def id(self) -> str:
        return self._id

    @property
    def question(self) -> str:
        return "¿Responde correctamente un experimento trivial?"

    def parameters_schema(self) -> Mapping[str, JSONValue]:
        return {
            "type": "object",
            "additionalProperties": False,
            "required": ["n"],
            "properties": {"n": {"type": "integer", "minimum": 1, "maximum": 4}},
        }

    def build(self, params: Params) -> _DummyCircuit:
        n = params["n"]
        assert isinstance(n, int)
        return _DummyCircuit(num_qubits=n)

    def validate(self, params: Params, output: EngineOutput) -> Verdict:
        return Verdict("pass", "ok", 0.0)


class _BrokenSchemaExperiment(_DummyExperiment):
    def parameters_schema(self) -> Mapping[str, JSONValue]:
        return {"type": "not-a-valid-json-schema-type"}


class _FakeEntryPoint:
    def __init__(self, name: str, value: str) -> None:
        self.name = name
        self.value = value


# --- ExperimentRegistry -------------------------------------------------------------------------


def test_registry_explicit_factory_and_target_registration() -> None:
    registry = ExperimentRegistry()
    exp = _DummyExperiment("explicit.v1")
    registry.register(exp)
    calls = 0

    def _make() -> _DummyExperiment:
        nonlocal calls
        calls += 1
        return _DummyExperiment("factory.v1")

    registry.register_factory("factory.v1", _make)
    registry.register_target("target.v1", "umbral.research.shor:ShorOrderExperiment")

    assert len(registry) == 3
    assert "explicit.v1" in registry
    assert registry.ids() == ("explicit.v1", "factory.v1", "target.v1")
    assert calls == 0
    assert registry.get("explicit.v1") is exp
    built = registry.get("factory.v1")
    assert built.id == "factory.v1"
    assert registry.get("factory.v1") is built
    assert calls == 1
    assert registry.entry("target.v1").target == "umbral.research.shor:ShorOrderExperiment"


def test_registry_rejects_duplicates_missing_and_invalid_entries() -> None:
    registry = ExperimentRegistry()
    registry.register(_DummyExperiment("dup.v1"))
    with pytest.raises(ValueError, match="ya registrado"):
        registry.register(_DummyExperiment("dup.v1"))
    with pytest.raises(KeyError, match="no registrado"):
        registry.get("missing.v1")
    with pytest.raises(ValueError, match="exactamente uno"):
        ExperimentEntry(id="empty.v1")
    with pytest.raises(ValueError, match="destino de experimento inválido"):
        ExperimentEntry(id="bad.v1", target="sin_dos_puntos")
    with pytest.raises(ValueError, match="declara id="):
        ExperimentEntry(id="wrong.v1", experiment=_DummyExperiment("other.v1"))
    with pytest.raises(TypeError, match="protocolo Experiment"):
        registry.register(object())  # type: ignore[arg-type]


def test_registry_factory_validates_protocol_and_id() -> None:
    registry = ExperimentRegistry()
    bad_factory: Any = object
    registry.register_factory("bad_proto.v1", bad_factory)
    registry.register_factory("bad_id.v1", lambda: _DummyExperiment("other.v1"))
    with pytest.raises(TypeError, match="protocolo Experiment"):
        registry.get("bad_proto.v1")
    with pytest.raises(ValueError, match="declara id="):
        registry.get("bad_id.v1")


def test_registry_load_entry_points_idempotent_and_conflict(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    eps = [
        _FakeEntryPoint("shor_order.v1", "umbral.research.shor:ShorOrderExperiment"),
        _FakeEntryPoint("plugin.v1", f"{__name__}:_DummyExperiment"),
    ]
    monkeypatch.setattr(
        importlib.metadata,
        "entry_points",
        lambda *, group: eps if group == ENTRY_POINT_GROUP else [],
    )
    registry = default_registry(include_entry_points=False)
    loaded = registry.load_entry_points()
    assert loaded == ("plugin.v1",)
    assert "plugin.v1" in registry

    conflict_eps = [_FakeEntryPoint("shor_order.v1", "otra.ruta:OtraClase")]
    monkeypatch.setattr(
        importlib.metadata,
        "entry_points",
        lambda *, group: conflict_eps if group == ENTRY_POINT_GROUP else [],
    )
    with pytest.raises(ValueError, match="conflicto en entry point"):
        registry.load_entry_points()


def test_default_registry_lists_builtins_lazily() -> None:
    registry = default_registry(include_entry_points=False)
    assert registry.ids() == (
        "discrete_log.v1",
        "ecdlp_toy.v1",
        "grover.v1",
        "shor_order.v1",
        "tensor_networks.v1",
    )


# --- Config TOML y validación de parámetros -----------------------------------------------------


def test_loads_single_run_toml_with_execution_and_params() -> None:
    text = """
[experiment]
id = "dummy.v1"
owner = "core"

[execution]
method = "statevector"
precision = "complex64"
shots = 512
repetitions = 3
root_seed = 42
engines = ["reference"]

[params]
n = 2
"""
    cfg = loads_experiment_config(text)
    assert cfg.experiment_id == "dummy.v1"
    assert cfg.metadata["owner"] == "core"
    assert cfg.params == {"n": 2}
    assert cfg.cases == ()
    assert cfg.execution.precision == "complex64"
    assert cfg.execution.shots == 512
    assert cfg.execution.repetitions == 3
    assert cfg.execution.root_seed == 42
    opts = cfg.execution.engine_options()
    assert opts.method == "statevector"
    assert opts.precision == "complex64"
    assert opts.shots == 512


def test_loads_multi_case_toml_merges_execution_defaults() -> None:
    text = """
[experiment]
id = "dummy.v1"

[execution]
repetitions = 2
engines = ["reference"]

[[case]]
name = "small"
n = 1
shots = 128

[[case]]
n = 3
engines = ["reference", "aer"]
"""
    cfg = loads_experiment_config(text)
    assert cfg.params is None
    assert len(cfg.cases) == 2
    first, second = cfg.cases
    assert isinstance(first, ExperimentCaseConfig)
    assert first.name == "small"
    assert first.params == {"n": 1}
    assert first.execution.shots == 128
    assert first.execution.repetitions == 2
    assert first.execution.engines == ("reference",)
    assert second.params == {"n": 3}
    assert second.execution.shots is None
    assert second.execution.engines == ("reference", "aer")


def test_load_experiments_dir_reads_repository_catalog() -> None:
    catalog = load_experiments_dir(REPO_ROOT / "experiments")
    assert set(catalog) == {
        "shor_order.v1",
        "discrete_log.v1",
        "ecdlp_toy.v1",
        "grover.v1",
        "tensor_networks.v1",
    }
    shor_cfg = catalog["shor_order.v1"]
    assert len(shor_cfg.cases) >= 3
    assert shor_cfg.cases[0].params == {"N": 15, "a": 7, "counting_qubits": 3}
    assert shor_cfg.cases[0].execution.shots == 4096


def test_load_experiments_dir_rejects_missing_dir_and_duplicates(tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match="no encontrado"):
        load_experiments_dir(tmp_path / "nope")
    (tmp_path / "a.toml").write_text('[experiment]\nid = "dup.v1"\n[params]\nn = 1\n', "utf-8")
    (tmp_path / "b.toml").write_text('[experiment]\nid = "dup.v1"\n[params]\nn = 2\n', "utf-8")
    with pytest.raises(ConfigError, match="duplicado"):
        load_experiments_dir(tmp_path)


@pytest.mark.parametrize(
    ("toml_text", "match"),
    [
        ("not = [valid", "TOML inválido"),
        ("[unknown]\nx = 1\n", "nivel superior desconocidas"),
        ("[params]\nn = 1\n", "falta la tabla \\[experiment\\]"),
        ('[experiment]\nid = ""\n', "cadena no vacía"),
        ('[experiment]\nid = "x.v1"\n[params]\nn = 1\n[[case]]\nn = 1\n', "no combines"),
        ('[experiment]\nid = "x.v1"\n[execution]\nshots = 0\n', "execution.shots"),
        ('[experiment]\nid = "x.v1"\n[execution]\nresult_kind = "hardware"\n', "result_kind"),
        ('[experiment]\nid = "x.v1"\n[execution]\nfoo = 1\n', "claves desconocidas"),
        ('[experiment]\nid = "x.v1"\n[params]\nx = nan\n', "no finito"),
    ],
)
def test_loads_experiment_config_rejects_invalid_toml(toml_text: str, match: str) -> None:
    with pytest.raises(ConfigError, match=match):
        loads_experiment_config(toml_text)


def test_execution_config_invariants() -> None:
    with pytest.raises(ConfigError, match="repetitions"):
        ExecutionConfig(repetitions=0)
    with pytest.raises(ConfigError, match="root_seed"):
        ExecutionConfig(root_seed=-1)
    with pytest.raises(ConfigError, match="engines"):
        ExecutionConfig(engines=())


def test_validate_parameters_accepts_valid_and_rejects_invalid() -> None:
    exp = _DummyExperiment()
    valid = validate_parameters(exp, {"n": 2})
    assert valid == {"n": 2}
    with pytest.raises(ParameterValidationError) as exc_info:
        validate_parameters(exp, {"n": 99, "extra": True})
    assert len(exc_info.value.errors) == 2

    with pytest.raises(ParameterValidationError, match="esquema de parámetros inválido"):
        validate_parameters(_BrokenSchemaExperiment(), {"n": 1})

    bad_params: Any = "not-a-mapping"
    with pytest.raises(ParameterValidationError, match="mapeo"):
        validate_parameters(exp, bad_params)
