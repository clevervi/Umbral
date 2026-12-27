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
    """Declara feasible=True aunque excede el presupuesto: el selector debe rechazarlo."""

    name = "leaky"

    def _capability(self, env: Environment) -> Capability:
        return Capability(methods=frozenset({"statevector"}), precisions=frozenset({"complex128"}))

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


# --- Máximos medidos en la campaña del techo de qubits (#13, #204) -------------------------------

_HUGE: Environment = {"memory_available_bytes": 2**80}
"""Presupuesto ilimitado: aquí solo deciden los máximos de las reglas."""


def _deep(n: int) -> Circuit:
    return _non_clifford(n, depth_layers=12)


@pytest.mark.parametrize(
    ("circuit", "shots", "expected_rule"),
    [
        # Vector de estado exacto: 25 en Aer y qsim.
        (_deep(25), None, "statevector_aer"),
        (_deep(26), None, None),
        # Vector de estado con muestreo: 26 en Aer, 28 en qsim.
        (_deep(26), 1024, "statevector_aer_shots"),
        (_deep(27), 1024, "statevector_qsim_shots"),
        (_deep(28), 1024, "statevector_qsim_shots"),
        (_deep(29), 1024, None),
        # Contracción, poco profundo: 24 en ambos modos; por encima, el vector de estado.
        (_non_clifford(24), None, "shallow_large_tn"),
        (_non_clifford(25), None, "statevector_aer"),
        (_non_clifford(26), None, None),
        (_non_clifford(24), 1024, "shallow_large_tn"),
        (_non_clifford(25), 1024, "statevector_aer_shots"),
        # Clifford exacto: 20 en Stim, 24 en Aer stabilizer, 25 en el vector de estado de Aer.
        (_clifford(20), None, "clifford_stim"),
        (_clifford(21), None, "clifford_aer_stabilizer"),
        (_clifford(24), None, "clifford_aer_stabilizer"),
        (_clifford(25), None, "statevector_aer"),
        (_clifford(26), None, None),
        # Clifford con muestreo: Stim hasta 1216.
        (_clifford(1216), 1024, "clifford_large_stim"),
        (_clifford(1217), 1024, None),
    ],
    ids=lambda v: v if isinstance(v, str) else None,
)
def test_default_rules_stop_at_the_measured_maxima(
    circuit: Circuit, shots: int | None, expected_rule: str | None
) -> None:
    constraints = SelectionConstraints(shots=shots)
    if expected_rule is None:
        with pytest.raises(NoFeasibleEngineError, match="ningún motor factible"):
            select_backend(
                circuit, registry=_full_fake_registry(), env=_HUGE, constraints=constraints
            )
        return
    decision = select_backend(
        circuit, registry=_full_fake_registry(), env=_HUGE, constraints=constraints
    )
    assert decision.rule_name == expected_rule


@pytest.mark.parametrize(("shots", "n"), [(None, 23), (1024, 23)])
def test_mps_and_reference_fallbacks_stop_at_their_maxima(shots: int | None, n: int) -> None:
    """Sin vector de estado de Aer ni qsim: MPS de Aer llega a 23 y el de quimb a 24."""
    registry = EngineRegistry(
        [
            RegistryEntry("aer", f"{__name__}:_FakeAer"),
            RegistryEntry("tn", f"{__name__}:_FakeTN"),
            RegistryEntry("reference", "umbral.engines.reference:ReferenceEngine"),
        ]
    )
    statevector_free = tuple(
        r
        for r in default_selection_rules()
        if not (r.engine == "aer" and r.method == "statevector")
    )
    constraints = SelectionConstraints(shots=shots)

    def pick(qubits: int) -> str:
        return select_backend(
            _deep(qubits),
            registry=registry,
            env=_HUGE,
            rules=statevector_free,
            constraints=constraints,
        ).rule_name

    assert pick(n) == "mps_aer"
    assert pick(n + 1) == "mps_tn"
    with pytest.raises(NoFeasibleEngineError):
        pick(n + 2)


def test_reference_fallback_stops_at_23_qubits() -> None:
    """Solo con el motor de referencia: hasta 20 la regla pequeña, hasta 23 el respaldo."""
    registry = EngineRegistry(
        [RegistryEntry("reference", "umbral.engines.reference:ReferenceEngine")]
    )

    def pick(qubits: int) -> str:
        return select_backend(_deep(qubits), registry=registry, env=_HUGE).rule_name

    assert pick(20) == "statevector_reference_small"
    assert pick(21) == "statevector_reference_fallback"
    assert pick(23) == "statevector_reference_fallback"
    with pytest.raises(NoFeasibleEngineError):
        pick(24)


# --- Techos de tiempo (time_max_qubits) separados de la memoria ---------------------------------


def test_time_ceiling_can_be_disabled_but_memory_still_limits() -> None:
    """El techo medido de 23 qubits del respaldo se puede desactivar; la memoria no."""
    registry = EngineRegistry(
        [RegistryEntry("reference", "umbral.engines.reference:ReferenceEngine")]
    )
    no_ceiling = SelectionConstraints(apply_time_ceilings=False)

    with pytest.raises(NoFeasibleEngineError, match="techo medido de 23"):
        select_backend(_deep(24), registry=registry, env=_HUGE)
    chosen = select_backend(_deep(24), registry=registry, env=_HUGE, constraints=no_ceiling)
    assert chosen.rule_name == "statevector_reference_fallback"

    tight = SelectionConstraints(apply_time_ceilings=False, memory_limit_bytes=2**20)
    with pytest.raises(NoFeasibleEngineError, match="presupuesto"):
        select_backend(_deep(24), registry=registry, env=_HUGE, constraints=tight)


def test_disabling_time_ceilings_keeps_rule_domains() -> None:
    """max_qubits sigue acotando el dominio: la regla de circuitos pequeños no crece."""
    registry = EngineRegistry(
        [RegistryEntry("reference", "umbral.engines.reference:ReferenceEngine")]
    )
    no_ceiling = SelectionConstraints(apply_time_ceilings=False)
    pick = select_backend(_deep(21), registry=registry, env=_HUGE, constraints=no_ceiling)
    assert pick.rule_name == "statevector_reference_fallback"


def test_default_rules_split_domains_from_measured_ceilings() -> None:
    """Los techos de #13 están en time_max_qubits; max_qubits queda para dominios y topes."""
    rules = {r.name: r for r in default_selection_rules()}
    expected_ceilings = {
        "clifford_large_stim": 1216,
        "clifford_aer_stabilizer": 24,
        "clifford_aer_stabilizer_shots": 25,
        "statevector_aer": 25,
        "statevector_qsim": 25,
        "statevector_aer_shots": 26,
        "statevector_qsim_shots": 28,
        "mps_aer": 23,
        "statevector_reference_fallback": 23,
    }
    for name, ceiling in expected_ceilings.items():
        assert rules[name].time_max_qubits == ceiling, name
        assert rules[name].max_qubits is None, name
    assert rules["clifford_stim"].max_qubits == 20  # tope del código de Stim exacto
    assert rules["shallow_large_tn"].max_qubits == 24  # tope del código de quimb
    assert rules["statevector_reference_small"].time_max_qubits is None


def test_time_max_qubits_is_validated() -> None:
    base = (
        '[[rule]]\nname = "r"\nengine = "reference"\nmethod = "statevector"\n'
        'precision = "complex128"\nrationale = "x"\n'
    )
    assert loads_selection_rules(base + "time_max_qubits = 5\n")[0].time_max_qubits == 5
    with pytest.raises(ValueError, match="time_max_qubits"):
        loads_selection_rules(base + "time_max_qubits = 0\n")
    with pytest.raises(ValueError, match="min_qubits > time_max_qubits"):
        loads_selection_rules(base + "min_qubits = 6\ntime_max_qubits = 5\n")
    with pytest.raises(ValueError, match="apply_time_ceilings"):
        SelectionConstraints(apply_time_ceilings=1)  # type: ignore[arg-type]
