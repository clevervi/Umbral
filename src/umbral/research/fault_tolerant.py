"""Modelo explícito de fábricas de estados mágicos y coste fault-tolerant (#241).

Extiende el modelo heurístico de código de superficie de :mod:`umbral.research.resources` con
el coste de suministro de estados mágicos. **Ningún parámetro de fábrica se presenta como
publicado si no lo es**: cada fábrica declara su procedencia y los escenarios de ejemplo son
hipótesis para probar el modelo.

Supuestos declarados del modelo:

- el cómputo se modela con :func:`~umbral.research.resources.surface_code_estimate`:
  ``P(superficie)``, ``d``, ``ciclos_cómputo = pasos_no_Clifford · d``;
- cada fábrica produce un estado mágico por ``code_cycles_per_state`` ciclos de código y ocupa
  ``logical_qubits`` parches lógicos; ``factory_count`` fábricas trabajan en paralelo;
- tiempo de fábrica = ``ceil(t_states / factory_count) · code_cycles_per_state``;
- los ciclos totales son ``max(ciclos_cómputo, ciclos_fábrica) + classical_latency_cycles``
  (las fábricas y el cómputo se solapan; el latencia clásica se suma como coste declarado);
- los qubits físicos de cada fábrica usan la misma distancia ``d`` que el cómputo y el mismo
  ``routing_overhead`` del modelo de superficie; no se modela una distancia propia de fábrica;
- fallo por estados mágicos ≤ ``t_states · output_error`` (cota de la unión); fallo total ≤
  fallo de superficie + fallo mágico (cota de la unión). El presupuesto no se reparte
  automáticamente entre ambos: por defecto la superficie usa el presupuesto completo y la suma
  puede superarlo. ``compute_failure_budget`` permite reservar explícitamente una parte del
  presupuesto total para el cómputo.

Es un modelo de contabilidad de escenarios, no una simulación de fábrica ni una estimación
física validada. Sin QPU, sin claves reales (UMBRAL-0008).
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass, replace

from umbral.research.ecdlp_estimates import EcdlpEstimate
from umbral.research.resources import (
    SurfaceCodeEstimate,
    SurfaceCodeModel,
    surface_code_estimate,
)

__all__ = [
    "FaultTolerantEstimate",
    "FaultTolerantScenario",
    "MagicStateFactoryModel",
    "fault_tolerant_estimate",
    "fault_tolerant_from_estimate",
    "scenario_markdown",
    "scenario_rows",
]


def _positive(name: str, value: float) -> float:
    if not math.isfinite(value) or value <= 0:
        raise ValueError(f"{name} debe ser finito y > 0; recibido {value}")
    return value


def _probability(name: str, value: float) -> float:
    if not math.isfinite(value) or not 0 < value < 1:
        raise ValueError(f"{name} debe estar en (0, 1); recibido {value}")
    return value


def _integer(name: str, value: object) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise TypeError(f"{name} debe ser int; recibido {type(value).__name__}")
    if value < 1:
        raise ValueError(f"{name} debe ser ≥ 1; recibido {value}")
    return value


@dataclass(frozen=True, slots=True)
class MagicStateFactoryModel:
    """Parámetros declarados de una fábrica de estados mágicos.

    ``code_cycles_per_state`` es el número de ciclos de código por estado producido por una
    fábrica; ``logical_qubits`` son los parches lógicos que ocupa cada fábrica; ``output_error``
    es la probabilidad de error por estado mágico producido; ``provenance`` documenta de dónde
    salen los valores (``published``, ``hypothesis``, ``hardware_measured``...).
    """

    name: str
    output_error: float
    code_cycles_per_state: float
    logical_qubits: int
    provenance: str = "hypothesis"

    def __post_init__(self) -> None:
        if not self.name:
            raise ValueError("la fábrica necesita un nombre")
        _integer("logical_qubits", self.logical_qubits)
        _probability("output_error", self.output_error)
        _positive("code_cycles_per_state", self.code_cycles_per_state)
        if not self.provenance:
            raise ValueError("la fábrica necesita procedencia")


@dataclass(frozen=True, slots=True)
class FaultTolerantEstimate:
    """Resultado del modelo de cómputo + fábricas para un presupuesto declarado."""

    logical_qubits: int
    non_clifford_steps: float
    t_states: int
    physical_error: float
    distance: int
    compute_cycles: float
    factory_cycles: float
    classical_latency_cycles: float
    total_cycles: float
    runtime_seconds: float
    physical_qubits_compute: float
    physical_qubits_factories: float
    physical_qubits_total: float
    compute_failure_bound: float
    magic_state_failure_bound: float
    total_failure_bound: float
    within_failure_budget: bool
    factory_bottleneck: bool
    factory_count: int
    surface: SurfaceCodeEstimate
    factory: MagicStateFactoryModel


def fault_tolerant_estimate(  # noqa: PLR0913 - parámetros científicos explícitos
    logical_qubits: int,
    non_clifford_steps: float,
    t_states: int,
    physical_error: float,
    factory: MagicStateFactoryModel,
    *,
    model: SurfaceCodeModel | None = None,
    factory_count: int = 1,
    classical_latency_cycles: float = 0.0,
    compute_failure_budget: float | None = None,
) -> FaultTolerantEstimate:
    """Estima cómputo + fábricas con los supuestos declarados del módulo.

    ``non_clifford_steps`` se pasa a :func:`surface_code_estimate`; ``t_states`` es el número
    total de estados mágicos que hay que producir. ``compute_failure_budget`` limita el fallo de
    superficie (por defecto, ``model.failure_budget``); ``within_failure_budget`` compara la cota
    total con el presupuesto del modelo. Lanza ``ValueError`` si el modelo de superficie no
    encuentra distancia factible.
    """
    _integer("logical_qubits", logical_qubits)
    _positive("non_clifford_steps", non_clifford_steps)
    _integer("t_states", t_states)
    _integer("factory_count", factory_count)
    if not math.isfinite(classical_latency_cycles) or classical_latency_cycles < 0:
        raise ValueError("classical_latency_cycles debe ser finito y ≥ 0")
    m = model if model is not None else SurfaceCodeModel()
    if compute_failure_budget is not None:
        _probability("compute_failure_budget", compute_failure_budget)
        if compute_failure_budget > m.failure_budget:
            raise ValueError("compute_failure_budget no puede superar failure_budget")
        surface_model = replace(m, failure_budget=compute_failure_budget)
    else:
        surface_model = m
    surface = surface_code_estimate(
        logical_qubits, non_clifford_steps, physical_error, surface_model
    )
    if not surface.feasible or surface.distance is None or surface.code_cycles is None:
        raise ValueError("el modelo de superficie no encuentra una distancia factible")
    d = surface.distance
    compute_cycles = surface.code_cycles
    factory_cycles = math.ceil(t_states / factory_count) * factory.code_cycles_per_state
    total_cycles = max(compute_cycles, factory_cycles) + classical_latency_cycles
    physical_compute = surface.physical_qubits or 0.0
    patch_qubits = m.routing_overhead * 2 * (d + 1) ** 2
    physical_factories = factory_count * factory.logical_qubits * patch_qubits
    compute_failure = surface.algorithm_failure or 0.0
    magic_failure = min(1.0, t_states * factory.output_error)
    total_failure = min(1.0, compute_failure + magic_failure)
    return FaultTolerantEstimate(
        logical_qubits=logical_qubits,
        non_clifford_steps=non_clifford_steps,
        t_states=t_states,
        physical_error=physical_error,
        distance=d,
        compute_cycles=compute_cycles,
        factory_cycles=factory_cycles,
        classical_latency_cycles=classical_latency_cycles,
        total_cycles=total_cycles,
        runtime_seconds=total_cycles * m.cycle_seconds,
        physical_qubits_compute=physical_compute,
        physical_qubits_factories=physical_factories,
        physical_qubits_total=physical_compute + physical_factories,
        compute_failure_bound=compute_failure,
        magic_state_failure_bound=magic_failure,
        total_failure_bound=total_failure,
        within_failure_budget=total_failure <= m.failure_budget,
        factory_bottleneck=factory_cycles > compute_cycles,
        factory_count=factory_count,
        surface=surface,
        factory=factory,
    )


def fault_tolerant_from_estimate(  # noqa: PLR0913 - parámetros científicos explícitos
    estimate: EcdlpEstimate,
    factory: MagicStateFactoryModel,
    physical_error: float,
    *,
    model: SurfaceCodeModel | None = None,
    factory_count: int = 1,
    classical_latency_cycles: float = 0.0,
    compute_failure_budget: float | None = None,
) -> FaultTolerantEstimate:
    """Aplica el modelo a una estimación lógica de Shor-ECDLP.

    Convención: ``non_clifford_steps = estimate.toffoli`` y ``t_states = estimate.t_gates``
    (7 T por Toffoli, la convención de :mod:`umbral.research.ecdlp_estimates`)."""
    return fault_tolerant_estimate(
        estimate.logical_qubits,
        float(estimate.toffoli),
        estimate.t_gates,
        physical_error,
        factory,
        model=model,
        factory_count=factory_count,
        classical_latency_cycles=classical_latency_cycles,
        compute_failure_budget=compute_failure_budget,
    )


@dataclass(frozen=True, slots=True)
class FaultTolerantScenario:
    name: str
    factory: MagicStateFactoryModel
    factory_count: int = 1
    classical_latency_cycles: float = 0.0
    compute_failure_budget: float | None = None


def scenario_rows(
    estimate: EcdlpEstimate,
    scenarios: Sequence[FaultTolerantScenario],
    physical_error: float,
    *,
    model: SurfaceCodeModel | None = None,
) -> list[tuple[FaultTolerantScenario, FaultTolerantEstimate]]:
    """Ejecuta una lista de escenarios sobre la misma estimación lógica."""
    return [
        (
            scenario,
            fault_tolerant_from_estimate(
                estimate,
                scenario.factory,
                physical_error,
                model=model,
                factory_count=scenario.factory_count,
                classical_latency_cycles=scenario.classical_latency_cycles,
                compute_failure_budget=scenario.compute_failure_budget,
            ),
        )
        for scenario in scenarios
    ]


def _fmt(value: float) -> str:
    if value == 0:
        return "0"
    if abs(value) >= 1e4 or abs(value) < 1e-2:
        exponent = math.floor(math.log10(abs(value)))
        mantissa = value / 10**exponent
        sup = str.maketrans("0123456789-", "⁰¹²³⁴⁵⁶⁷⁸⁹⁻")
        return f"{mantissa:.2f}".replace(".", ",") + "·10" + str(exponent).translate(sup)
    return f"{value:.2f}".replace(".", ",")


def scenario_markdown(
    rows: Sequence[tuple[FaultTolerantScenario, FaultTolerantEstimate]],
) -> str:
    lines = [
        "| Escenario | Fábricas | Ciclos cómputo | Ciclos fábrica | Ciclos totales | "
        "Tiempo | Qubits físicos cómputo | Qubits físicos fábricas | Qubits físicos total | "
        "Cuello | Fallo cómputo | Fallo mágico | Fallo total |",
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|---|---:|---:|---:|",
    ]
    for scenario, result in rows:
        bottleneck = "fábrica" if result.factory_bottleneck else "cómputo"
        lines.append(
            f"| {scenario.name} | {result.factory_count} | {_fmt(result.compute_cycles)} | "
            f"{_fmt(result.factory_cycles)} | {_fmt(result.total_cycles)} | "
            f"{_fmt(result.runtime_seconds)} s | {_fmt(result.physical_qubits_compute)} | "
            f"{_fmt(result.physical_qubits_factories)} | {_fmt(result.physical_qubits_total)} | "
            f"{bottleneck} | {_fmt(result.compute_failure_bound)} | "
            f"{_fmt(result.magic_state_failure_bound)} | {_fmt(result.total_failure_bound)} |"
        )
    return "\n".join(lines)
