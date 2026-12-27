"""Modelo de fábricas de estados mágicos y coste fault-tolerant (#241).

Los parámetros de los tres escenarios de ejemplo son **hipótesis didácticas** para probar la
contabilidad y la sensibilidad, no cifras publicadas ni una simulación de fábrica.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from umbral.research.ecdlp_estimates import ecdlp_exact_estimate
from umbral.research.fault_tolerant import (
    FaultTolerantScenario,
    MagicStateFactoryModel,
    fault_tolerant_estimate,
    fault_tolerant_from_estimate,
    scenario_markdown,
    scenario_rows,
)
from umbral.research.resources import SurfaceCodeModel

ROOT = Path(__file__).resolve().parents[2]
DOC = ROOT / "docs" / "research" / "fault-tolerant-factories.md"

SCENARIOS = (
    FaultTolerantScenario(
        "optimista (hipótesis)",
        MagicStateFactoryModel(
            "fábrica optimista",
            output_error=1e-14,
            code_cycles_per_state=60,
            logical_qubits=12,
            provenance="hypothesis",
        ),
        factory_count=500,
        compute_failure_budget=0.05,
    ),
    FaultTolerantScenario(
        "central (hipótesis)",
        MagicStateFactoryModel(
            "fábrica central",
            output_error=1e-13,
            code_cycles_per_state=250,
            logical_qubits=20,
            provenance="hypothesis",
        ),
        factory_count=100,
        compute_failure_budget=0.05,
    ),
    FaultTolerantScenario(
        "conservador (hipótesis)",
        MagicStateFactoryModel(
            "fábrica conservadora",
            output_error=1e-11,
            code_cycles_per_state=1200,
            logical_qubits=32,
            provenance="hypothesis",
        ),
        factory_count=20,
        compute_failure_budget=0.05,
    ),
)


def test_factory_validation() -> None:
    with pytest.raises(ValueError, match="nombre"):
        MagicStateFactoryModel("", 1e-8, 100, 10)
    with pytest.raises(ValueError, match="output_error"):
        MagicStateFactoryModel("f", 0.0, 100, 10)
    with pytest.raises(ValueError, match="code_cycles"):
        MagicStateFactoryModel("f", 1e-8, 0, 10)
    with pytest.raises(ValueError, match="logical_qubits"):
        MagicStateFactoryModel("f", 1e-8, 100, 0)
    with pytest.raises(TypeError, match="logical_qubits"):
        MagicStateFactoryModel("f", 1e-8, 100, True)  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="procedencia"):
        MagicStateFactoryModel("f", 1e-8, 100, 10, provenance="")


def test_estimate_arithmetic_and_bottleneck() -> None:
    factory = MagicStateFactoryModel("f", 1e-9, 1, 7, provenance="hypothesis")
    model = SurfaceCodeModel(cycle_seconds=1e-6)
    result = fault_tolerant_estimate(100, 1000.0, 7000, 0.001, factory, model=model)
    surface = result.surface
    assert surface.distance == result.distance
    assert surface.code_cycles == result.compute_cycles == 1000 * result.distance
    assert result.factory_cycles == 7000
    assert result.total_cycles == max(result.compute_cycles, result.factory_cycles)
    assert result.runtime_seconds == result.total_cycles * 1e-6
    patch = model.routing_overhead * 2 * (result.distance + 1) ** 2
    assert result.physical_qubits_factories == 7 * patch
    assert result.physical_qubits_total == (
        result.physical_qubits_compute + result.physical_qubits_factories
    )
    assert result.magic_state_failure_bound == pytest.approx(7000 * 1e-9)
    assert result.total_failure_bound == min(
        1.0, result.compute_failure_bound + result.magic_state_failure_bound
    )
    assert result.within_failure_budget is (result.total_failure_bound <= model.failure_budget)
    assert result.factory_bottleneck is False
    # Más fábricas no cambian los ciclos de cómputo pero sí los qubits de fábrica.
    more = fault_tolerant_estimate(100, 1000.0, 7000, 0.001, factory, model=model, factory_count=10)
    assert more.factory_cycles == result.factory_cycles // 10
    assert more.physical_qubits_factories == result.physical_qubits_factories * 10


def test_factory_bottleneck_and_latency() -> None:
    factory = MagicStateFactoryModel("slow", 1e-9, 1e6, 5)
    result = fault_tolerant_estimate(
        50,
        10.0,
        100,
        0.001,
        factory,
        factory_count=1,
        classical_latency_cycles=7.0,
    )
    assert result.factory_bottleneck is True
    assert result.total_cycles == result.factory_cycles + 7.0
    assert result.factory_cycles == 1e8


def test_invalid_inputs_and_infeasible_surface() -> None:
    factory = MagicStateFactoryModel("f", 1e-9, 10, 5)
    with pytest.raises(ValueError, match="logical_qubits"):
        fault_tolerant_estimate(0, 10.0, 1, 0.001, factory)
    with pytest.raises(ValueError, match="non_clifford_steps"):
        fault_tolerant_estimate(10, 0.0, 1, 0.001, factory)
    with pytest.raises(ValueError, match="t_states"):
        fault_tolerant_estimate(10, 10.0, 0, 0.001, factory)
    with pytest.raises(ValueError, match="factory_count"):
        fault_tolerant_estimate(10, 10.0, 1, 0.001, factory, factory_count=0)
    with pytest.raises(ValueError, match="classical_latency"):
        fault_tolerant_estimate(10, 10.0, 1, 0.001, factory, classical_latency_cycles=-1)
    with pytest.raises(ValueError, match="compute_failure_budget"):
        fault_tolerant_estimate(10, 10.0, 1, 0.001, factory, compute_failure_budget=0.0)
    with pytest.raises(ValueError, match="compute_failure_budget"):
        fault_tolerant_estimate(10, 10.0, 1, 0.001, factory, compute_failure_budget=0.2)
    with pytest.raises(ValueError, match="distancia factible"):
        fault_tolerant_estimate(10, 10.0, 1, 0.02, factory)


def test_compute_failure_budget_is_reserved_from_total() -> None:
    factory = MagicStateFactoryModel("f", 1e-12, 10, 5)
    model = SurfaceCodeModel(failure_budget=0.2)
    full = fault_tolerant_estimate(10, 10.0, 100, 0.001, factory, model=model)
    part = fault_tolerant_estimate(
        10, 10.0, 100, 0.001, factory, model=model, compute_failure_budget=0.1
    )
    assert full.compute_failure_bound <= 0.2
    assert part.compute_failure_bound <= 0.1
    assert part.compute_failure_bound <= full.compute_failure_bound
    assert part.magic_state_failure_bound == pytest.approx(100 * 1e-12)
    assert part.total_failure_bound == min(
        1.0, part.compute_failure_bound + part.magic_state_failure_bound
    )
    assert part.within_failure_budget is (part.total_failure_bound <= 0.2)


def test_from_exact_256_estimate_and_published_table() -> None:
    estimate = ecdlp_exact_estimate(256)
    result = fault_tolerant_from_estimate(estimate, SCENARIOS[0].factory, 0.001)
    assert result.logical_qubits == estimate.logical_qubits == 3342
    assert result.non_clifford_steps == float(estimate.toffoli)
    assert result.t_states == estimate.t_gates
    assert result.distance >= 3
    assert result.distance % 2 == 1
    rows = scenario_rows(estimate, SCENARIOS, 0.001)
    assert len(rows) == 3
    assert rows[0][1].physical_qubits_total > rows[2][1].physical_qubits_total
    assert rows[0][1].compute_cycles == rows[1][1].compute_cycles == rows[2][1].compute_cycles
    assert rows[0][1].factory_bottleneck is False
    assert rows[1][1].factory_bottleneck is False
    assert rows[2][1].factory_bottleneck is True
    assert rows[0][1].within_failure_budget is True
    assert rows[1][1].within_failure_budget is True
    assert rows[2][1].within_failure_budget is False
    assert scenario_markdown(rows) in DOC.read_text(encoding="utf-8")
