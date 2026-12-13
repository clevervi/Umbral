"""Pruebas de tabla de decisiones para ``umbral.engines.selection`` (#37)."""

from __future__ import annotations

import pytest

from umbral.core.contracts import (
    Capability,
    EngineOptions,
    EngineOutput,
    Environment,
    Method,
    Precision,
    ResourceEstimate,
)
from umbral.core.contracts import Circuit as CircuitProtocol
from umbral.engines.base import BaseAdapter, EngineRegistry, RegistryEntry, statevector_bytes
from umbral.engines.ir import Circuit, CircuitBuilder
from umbral.engines.selection import (
    NoFeasibleEngineError,
    SelectionConstraints,
    SelectionRule,
    default_selection_rules,
    extract_features,
    loads_selection_rules,
    select_backend,
)

# --- Adaptadores sintéticos para probar todas las ramas de la tabla sin instalar extras ---------


class _FakeStim(BaseAdapter):
    name = "stim"

    def _capability(self, env: Environment) -> Capability:
        return Capability(
            methods=frozenset({"stabilizer"}),
            precisions=frozenset({"complex128"}),
            clifford_only=True,
        )

    def _memory_bytes(self, num_qubits: int, opts: EngineOptions) -> int:
        if opts.shots is None:
            return (2**num_qubits) * 16
        return max(64, num_qubits * num_qubits) + opts.shots * num_qubits

    def _execute(self, circuit: CircuitProtocol, opts: EngineOptions, seed: int) -> EngineOutput:
        return EngineOutput(probabilities={"0" * circuit.num_qubits: 1.0})


class _FakeAer(BaseAdapter):
    name = "aer"

    def _capability(self, env: Environment) -> Capability:
        return Capability(
            methods=frozenset({"statevector", "mps", "stabilizer"}),
            precisions=frozenset({"complex64", "complex128"}),
        )

    def _memory_bytes(self, num_qubits: int, opts: EngineOptions) -> int:
        if opts.method == "mps":
            return num_qubits * 4096
        return statevector_bytes(num_qubits, opts.precision)

    def _execute(self, circuit: CircuitProtocol, opts: EngineOptions, seed: int) -> EngineOutput:
        return EngineOutput(probabilities={"0" * circuit.num_qubits: 1.0})


class _FakeQsim(BaseAdapter):
    name = "qsim"

    def _capability(self, env: Environment) -> Capability:
        return Capability(methods=frozenset({"statevector"}), precisions=frozenset({"complex64"}))

    def _memory_bytes(self, num_qubits: int, opts: EngineOptions) -> int:
        return statevector_bytes(num_qubits, "complex64")

    def _execute(self, circuit: CircuitProtocol, opts: EngineOptions, seed: int) -> EngineOutput:
        return EngineOutput(probabilities={"0" * circuit.num_qubits: 1.0})


class _FakeTN(BaseAdapter):
    name = "tn"

    def _capability(self, env: Environment) -> Capability:
        return Capability(
            methods=frozenset({"mps", "tn-contract"}),
            precisions=frozenset({"complex64", "complex128"}),
        )

    def _memory_bytes(self, num_qubits: int, opts: EngineOptions) -> int:
        return num_qubits * 2048

    def _execute(self, circuit: CircuitProtocol, opts: EngineOptions, seed: int) -> EngineOutput:
        return EngineOutput(probabilities={"0" * circuit.num_qubits: 1.0})


class _LeakyEstimateAdapter(BaseAdapter):
    """Declara feasible=True aunque su memoria supera el presupuesto: el selector debe rechazarlo."""

    name = "leaky"

    def _capability(self, env: Environment) -> Capability:
        return Capability(
            methods=frozenset({"statevector"}), precisions=frozenset({"complex128"})
        )

    def estimate(self, circuit: CircuitProtocol, opts: EngineOptions) -> ResourceEstimate:
        return ResourceEstimate(memory_bytes=10**12, feasible=True)

    def _execute(self, circuit: CircuitProtocol, opts: EngineOptions, seed: int) -> EngineOutput:
        return EngineOutput(probabilities={"0" * circuit.num_qubits: 1.0})


def _full_fake_registry() -> EngineRegistry:
    mod = __name__
    return EngineRegistry(
        [
            RegistryEntry("stim", f"{mod}:_FakeStim"),
            RegistryEntry("aer", f"{mod}:_FakeAer"),
            RegistryEntry("qsim", f"{mod}:_FakeQsim"),
            RegistryEntry("tn", f"{mod}:_FakeTN"),
            RegistryEntry("reference", "umbral.engines.reference:ReferenceEngine"),
        ]
    )


def _clifford(n: int) -> Circuit:
    b = CircuitBuilder(n).h(0)
    for q in range(n - 1):
        b.cx(q, q + 1)
    return b.build()


def _non_clifford(n: int, depth_layers: int = 1) -> Circuit:
    b = CircuitBuilder(n)
    for _ in range(depth_layers):
        b.h(0).gate("t", 0)
        if n > 1:
            b.cx(0, 1)
    return b.build()


# --- Tabla de reglas y decisiones ---------------------------------------------------------------


def test_default_selection_rules_load_cleanly_and_have_unique_names() -> None:
    rules = default_selection_rules()
    assert len(rules) >= 8
    assert len({r.name for r in rules}) == len(rules)


@pytest.mark.parametrize(
    "case",
    [
        # 1) Clifford grande con shots -> Stim polinómico
        (_clifford(40), 1024, 16 * 1024**3, "stim", "stabilizer", "clifford_large_stim"),
        # 2) Clifford pequeño -> Stim
        (_clifford(8), None, 16 * 1024**3, "stim", "stabilizer", "clifford_stim"),
        # 3) Circuito ancho y poco profundo (no Clifford, n=22, depth=3 <= 20) -> tn-contract
        (
            _non_clifford(22, depth_layers=1),
            None,
            16 * 1024**3,
            "tn",
            "tn-contract",
            "shallow_large_tn",
        ),
        # 4) Circuito general mediano (n=16, profundidad alta) -> Aer statevector
        (
            _non_clifford(16, depth_layers=10),
            None,
            16 * 1024**3,
            "aer",
            "statevector",
            "statevector_aer",
        ),
        # 5) Circuito general pequeño (n=6) -> reference exacto
        (
            _non_clifford(6, depth_layers=2),
            None,
            16 * 1024**3,
            "reference",
            "statevector",
            "statevector_reference_small",
        ),
        # 6) Presupuesto ajustado: n=16 statevector f64 (1 MiB) no cabe, qsim f32 (512 KiB) sí
        (
            _non_clifford(16, depth_layers=10),
            None,
            768 * 1024,
            "qsim",
            "statevector",
            "statevector_qsim",
        ),
        # 7) Presupuesto aún más bajo en n=20 profundo: cae a MPS en Aer
        (_non_clifford(20, depth_layers=12), None, 512 * 1024, "aer", "mps", "mps_aer"),
    ],
)
def test_decision_table_selects_expected_backend_and_records_reason(
    case: tuple[Circuit, int | None, int, str, Method, str],
) -> None:
    circuit, shots, env_mem, expected_engine, expected_method, expected_rule = case
    decision = select_backend(
        circuit,
        registry=_full_fake_registry(),
        env={"memory_available_bytes": env_mem},
        constraints=SelectionConstraints(shots=shots),
    )
    assert decision.engine_name == expected_engine
    assert decision.options.method == expected_method
    assert decision.rule_name == expected_rule
    assert decision.selection_reason
    assert expected_rule in decision.selection_reason
    assert expected_engine in decision.selection_reason
    assert decision.memory_budget_bytes is not None
    assert decision.estimated_memory_bytes <= decision.memory_budget_bytes


def test_never_selects_engine_exceeding_memory_budget() -> None:
    """Criterio #37: nunca selecciona un motor que exceda la memoria estimada disponible."""
    rules = (
        SelectionRule("leaky", "leaky", "statevector", "complex128", "estimación desbordada"),
        SelectionRule("ref", "reference", "statevector", "complex128", "respaldo pequeño"),
    )
    registry = EngineRegistry(
        [
            RegistryEntry("leaky", f"{__name__}:_LeakyEstimateAdapter"),
            RegistryEntry("reference", "umbral.engines.reference:ReferenceEngine"),
        ]
    )
    decision = select_backend(
        _non_clifford(4),
        registry=registry,
        env={"memory_available_bytes": 1024 * 1024},
        rules=rules,
    )
    assert decision.engine_name == "reference"
    assert decision.evaluated[0].selected is False
    assert "supera el presupuesto" in decision.evaluated[0].reason

    with pytest.raises(NoFeasibleEngineError, match="ningún motor factible") as exc_info:
        select_backend(
            _non_clifford(12),
            registry=registry,
            rules=rules,
            constraints=SelectionConstraints(memory_limit_bytes=128),
        )
    assert len(exc_info.value.evaluated) == 2


def test_selection_respects_caller_method_and_precision_constraints() -> None:
    decision = select_backend(
        _non_clifford(16, depth_layers=10),
        registry=_full_fake_registry(),
        env={"memory_available_bytes": 16 * 1024**3},
        constraints=SelectionConstraints(precision="complex64"),
    )
    assert decision.engine_name == "qsim"
    assert decision.options.precision == "complex64"


def test_selection_falls_back_to_reference_when_optional_extras_missing() -> None:
    only_ref = EngineRegistry(
        [
            RegistryEntry("reference", "umbral.engines.reference:ReferenceEngine"),
            RegistryEntry("stim", "no_existe:Stim", requires=("umbral_missing_stim",)),
        ]
    )
    decision = select_backend(
        _clifford(4), registry=only_ref, env={"memory_available_bytes": 1024**3}
    )
    assert decision.engine_name == "reference"
    assert decision.options.method == "statevector"
    assert "reference" in decision.selection_reason


def test_extract_features_and_rules_validation() -> None:
    feat = extract_features(_clifford(5))
    assert feat.num_qubits == 5
    assert feat.is_clifford is True
    assert feat.depth == 5

    with pytest.raises(ValueError, match="al menos una"):
        loads_selection_rules("[selection]\nschema_version = 1\n")
    with pytest.raises(ValueError, match="duplicado"):
        loads_selection_rules(
            '[[rule]]\nname="a"\nengine="reference"\nmethod="statevector"\n'
            'precision="complex128"\nrationale="x"\n'
            '[[rule]]\nname="a"\nengine="reference"\nmethod="statevector"\n'
            'precision="complex128"\nrationale="y"\n'
        )
    with pytest.raises(ValueError, match="min_qubits > max_qubits"):
        SelectionRule(
            "bad", "reference", "statevector", "complex128", "x", min_qubits=10, max_qubits=5
        )
    bad_prec: Precision = "complex128"
    assert SelectionConstraints(precision=bad_prec).precision == "complex128"
    with pytest.raises(ValueError, match="shots"):
        SelectionConstraints(shots=0)
