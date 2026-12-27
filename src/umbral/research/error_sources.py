"""Circuitos candidatos de P7 de #140: caracterización en QPU para separar fuentes de error.

Solo IR de UMBRAL (stdlib): sin red, sin QPU y sin dependencias opcionales. Los circuitos
son deterministas y sus referencias ideales tienen un único resultado con probabilidad 1.
La clase de evidencia de cualquier resultado será ``hardware_measured``; estos circuitos solo
describen qué se medirá y no se envían hasta que un PR publique su predicción con ruido
(``umbral qpu predict``) y lo apruebe.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Final

from umbral.core.contracts import JSONValue
from umbral.engines.ir import Circuit, CircuitBuilder

__all__ = [
    "COHERENCE_DELAYS_S",
    "CZ_COUNTS",
    "CZ_PHASE_COUNTS",
    "DURATIONS_S",
    "EDGES",
    "FOLLOWUP_EXPERIMENT_ID",
    "GATES_EXPERIMENT_ID",
    "IDLE_EXPERIMENT_ID",
    "QUBITS",
    "SX_LAYERS",
    "ErrorSourceCircuit",
    "followup_circuits",
    "followup_params",
    "gate_circuits",
    "gate_params",
    "idle_circuits",
    "idle_params",
]

QUBITS: Final = 5
"""Qubits lógicos de la etapa aprobada de 5; el layout físico lo elige la selección."""

DURATIONS_S: Final[dict[str, float]] = {
    "a": 1.884e-6,
    "b": 2.720e-6,
    "c": 4.604e-6,
}
"""Duraciones de espera de los escenarios a/b/c de #140, en segundos."""

EDGES: Final[tuple[tuple[int, int], ...]] = ((0, 1), (1, 2), (2, 3), (3, 4))
"""Cadena lógica de cuatro aristas; el layout conectado las lleva a aristas físicas."""

SX_LAYERS: Final[tuple[int, ...]] = (0, 4, 8, 12)
"""Capas de ``sx`` en los circuitos de amplificación; cada cuatro ``sx`` son identidad."""

CZ_COUNTS: Final[tuple[int, ...]] = (2, 4, 8)
"""Aplicaciones de la arista objetivo en los circuitos de amplificación de ``cz``."""

IDLE_EXPERIMENT_ID: Final = "error_sources_idle.v1"
GATES_EXPERIMENT_ID: Final = "error_sources_gates.v1"
FOLLOWUP_EXPERIMENT_ID: Final = "error_sources_followup.v1"

COHERENCE_DELAYS_S: Final[tuple[float, ...]] = (0.0, 10e-6, 20e-6, 40e-6)
"""Duración total de la espera en los circuitos de coherencia (Ramsey y eco)."""

CZ_PHASE_COUNTS: Final[tuple[int, ...]] = (4, 12, 24)
"""Aplicaciones pares de ``cz`` en los circuitos sensibles a la fase."""


@dataclass(frozen=True, slots=True)
class ErrorSourceCircuit:
    """Un circuito del lote de caracterización con su resultado ideal determinista."""

    name: str
    family: str
    ideal: str
    detail: dict[str, str | int | float]
    circuit: Circuit


def _measure_all(builder: CircuitBuilder) -> None:
    for qubit in range(QUBITS):
        builder.measure(qubit, qubit)


def _spam_circuits() -> tuple[ErrorSourceCircuit, ...]:
    circuits: list[ErrorSourceCircuit] = []
    b = CircuitBuilder(QUBITS, QUBITS, name="spam_all0")
    _measure_all(b)
    circuits.append(
        ErrorSourceCircuit("spam_all0", "spam", "00000", {"kind": "all0", "qubit": -1}, b.build())
    )
    b = CircuitBuilder(QUBITS, QUBITS, name="spam_all1")
    for q in range(QUBITS):
        b.x(q)
    _measure_all(b)
    circuits.append(
        ErrorSourceCircuit("spam_all1", "spam", "11111", {"kind": "all1", "qubit": -1}, b.build())
    )
    for qubit in range(QUBITS):
        b = CircuitBuilder(QUBITS, QUBITS, name=f"spam_x_q{qubit}")
        b.x(qubit)
        _measure_all(b)
        ideal = "".join("1" if q == qubit else "0" for q in range(QUBITS))
        circuits.append(
            ErrorSourceCircuit(
                f"spam_x_q{qubit}",
                "spam",
                ideal,
                {"kind": "single_x", "qubit": qubit},
                b.build(),
            )
        )
    return tuple(circuits)


def _idle_circuit(state: str, label: str, seconds: float) -> ErrorSourceCircuit:
    name = f"idle_{state}_{label}"
    b = CircuitBuilder(QUBITS, QUBITS, name=name)
    if state == "z1":
        for q in range(QUBITS):
            b.x(q)
    elif state == "x":
        for q in range(QUBITS):
            b.h(q)
    elif state == "y":
        for q in range(QUBITS):
            b.h(q)
            b.gate("s", q)
    b.barrier(*range(QUBITS))
    if seconds > 0.0:
        for q in range(QUBITS):
            b.delay(q, seconds)
        b.barrier(*range(QUBITS))
    if state == "x":
        for q in range(QUBITS):
            b.h(q)
    elif state == "y":
        for q in range(QUBITS):
            b.gate("sdg", q)
            b.h(q)
    _measure_all(b)
    ideal = "11111" if state == "z1" else "00000"
    return ErrorSourceCircuit(
        name,
        "idle",
        ideal,
        {"kind": state, "duration": label, "duration_s": seconds},
        b.build(),
    )


def _echo_circuit() -> ErrorSourceCircuit:
    half = DURATIONS_S["c"] / 2.0
    b = CircuitBuilder(QUBITS, QUBITS, name="echo_x_c")
    for q in range(QUBITS):
        b.h(q)
    b.barrier(*range(QUBITS))
    for q in range(QUBITS):
        b.delay(q, half)
    b.barrier(*range(QUBITS))
    for q in range(QUBITS):
        b.x(q)
    b.barrier(*range(QUBITS))
    for q in range(QUBITS):
        b.delay(q, half)
    b.barrier(*range(QUBITS))
    for q in range(QUBITS):
        b.h(q)
    _measure_all(b)
    return ErrorSourceCircuit(
        "echo_x_c",
        "echo",
        "00000",
        {"kind": "hahn_echo", "duration": "c", "duration_s": DURATIONS_S["c"]},
        b.build(),
    )


def idle_circuits() -> tuple[ErrorSourceCircuit, ...]:
    """Job A: 7 de SPAM/crosstalk, 16 de reposo (4 estados por 4 duraciones) y 1 de eco."""
    circuits: list[ErrorSourceCircuit] = list(_spam_circuits())
    for state in ("z0", "z1", "x", "y"):
        for label in ("ref", "a", "b", "c"):
            seconds = 0.0 if label == "ref" else DURATIONS_S[label]
            circuits.append(_idle_circuit(state, label, seconds))
    circuits.append(_echo_circuit())
    return tuple(circuits)


def _sx_circuit(layers: int) -> ErrorSourceCircuit:
    name = f"sx_layers_{layers}"
    b = CircuitBuilder(QUBITS, QUBITS, name=name)
    for _ in range(layers):
        for q in range(QUBITS):
            b.gate("sx", q)
        b.barrier(*range(QUBITS))
    _measure_all(b)
    return ErrorSourceCircuit(
        name,
        "single_qubit",
        "00000",
        {"kind": "sx_amplification", "sx_layers": layers},
        b.build(),
    )


def _cz_circuit(edge_index: int, target_count: int) -> ErrorSourceCircuit:
    target = EDGES[edge_index]
    others = tuple(edge for i, edge in enumerate(EDGES) if i != edge_index)
    name = f"cz_e{edge_index}_{target_count}"
    b = CircuitBuilder(QUBITS, QUBITS, name=name)
    steps = max(target_count, 2)
    for step in range(steps):
        layer: list[tuple[int, int]] = []
        if step < target_count:
            layer.append(target)
        if step < 2:
            layer.extend(others)
        for first, second in layer:
            b.gate("cz", first, second)
        b.barrier(*range(QUBITS))
    _measure_all(b)
    return ErrorSourceCircuit(
        name,
        "two_qubit",
        "00000",
        {"kind": "cz_amplification", "edge": edge_index, "cz_count": target_count},
        b.build(),
    )


def gate_circuits() -> tuple[ErrorSourceCircuit, ...]:
    """Job B: 4 de amplificación de ``sx`` y 4 aristas por 3 longitudes de ``cz``."""
    circuits: list[ErrorSourceCircuit] = [_sx_circuit(layers) for layers in SX_LAYERS]
    for edge_index in range(len(EDGES)):
        circuits.extend(_cz_circuit(edge_index, count) for count in CZ_COUNTS)
    return tuple(circuits)


def _ramsey_circuit(basis: str, delay_s: float) -> ErrorSourceCircuit:
    label = f"{delay_s * 1e6:g}us"
    name = f"ramsey_{basis}_{label}"
    b = CircuitBuilder(QUBITS, QUBITS, name=name)
    for q in range(QUBITS):
        b.h(q)
        if basis == "y":
            b.gate("s", q)
    b.barrier(*range(QUBITS))
    if delay_s > 0.0:
        for q in range(QUBITS):
            b.delay(q, delay_s)
        b.barrier(*range(QUBITS))
    for q in range(QUBITS):
        if basis == "y":
            b.gate("sdg", q)
        b.h(q)
    _measure_all(b)
    return ErrorSourceCircuit(
        name,
        "coherence",
        "00000",
        {"kind": f"ramsey_{basis}", "delay_s": delay_s},
        b.build(),
    )


def _echo_followup_circuit(delay_s: float) -> ErrorSourceCircuit:
    label = f"{delay_s * 1e6:g}us"
    name = f"echo_x_{label}"
    b = CircuitBuilder(QUBITS, QUBITS, name=name)
    for q in range(QUBITS):
        b.h(q)
    b.barrier(*range(QUBITS))
    if delay_s > 0.0:
        for q in range(QUBITS):
            b.delay(q, delay_s / 2.0)
        b.barrier(*range(QUBITS))
    for q in range(QUBITS):
        b.x(q)
    b.barrier(*range(QUBITS))
    if delay_s > 0.0:
        for q in range(QUBITS):
            b.delay(q, delay_s / 2.0)
        b.barrier(*range(QUBITS))
    for q in range(QUBITS):
        b.h(q)
    _measure_all(b)
    return ErrorSourceCircuit(
        name,
        "coherence",
        "00000",
        {"kind": "hahn_echo_x", "delay_s": delay_s},
        b.build(),
    )


def _layout_chain_circuit() -> ErrorSourceCircuit:
    name = "layout_chain"
    b = CircuitBuilder(QUBITS, QUBITS, name=name)
    for first, second in EDGES:
        b.gate("cz", first, second)
        b.barrier(*range(QUBITS))
    _measure_all(b)
    return ErrorSourceCircuit(name, "layout", "00000", {"kind": "layout_chain"}, b.build())


def _phase_circuit(edge_index: int, cz_count: int) -> ErrorSourceCircuit:
    control, target = EDGES[edge_index]
    name = f"phase_e{edge_index}_{cz_count}"
    b = CircuitBuilder(QUBITS, QUBITS, name=name)
    b.h(control)
    b.x(target)
    b.barrier(*range(QUBITS))
    for _ in range(cz_count):
        b.gate("cz", control, target)
        b.barrier(*range(QUBITS))
    b.h(control)
    _measure_all(b)
    ideal = "".join("1" if q == target else "0" for q in range(QUBITS))
    return ErrorSourceCircuit(
        name,
        "cz_phase",
        ideal,
        {
            "kind": "cz_phase",
            "edge": edge_index,
            "cz_count": cz_count,
            "control": control,
            "target": target,
        },
        b.build(),
    )


def followup_circuits() -> tuple[ErrorSourceCircuit, ...]:
    """P7c: Ramsey X/Y y eco X a 0/10/20/40 µs, y fase de ``cz`` en 4 aristas x 3 longitudes."""
    circuits: list[ErrorSourceCircuit] = []
    for basis in ("x", "y"):
        circuits.extend(_ramsey_circuit(basis, delay) for delay in COHERENCE_DELAYS_S)
    circuits.extend(_echo_followup_circuit(delay) for delay in COHERENCE_DELAYS_S)
    circuits.append(_layout_chain_circuit())
    for edge_index in range(len(EDGES)):
        circuits.extend(_phase_circuit(edge_index, count) for count in CZ_PHASE_COUNTS)
    return tuple(circuits)


def _params(circuits: tuple[ErrorSourceCircuit, ...]) -> dict[str, JSONValue]:
    return {
        "criterion": "error_sources.v1",
        "circuits": [
            {
                "name": item.name,
                "family": item.family,
                "ideal": item.ideal,
                **item.detail,
            }
            for item in circuits
        ],
    }


def idle_params() -> dict[str, JSONValue]:
    """Parámetros públicos del lote de reposo y lectura (sin objetos Python no JSON)."""
    return _params(idle_circuits())


def gate_params() -> dict[str, JSONValue]:
    """Parámetros públicos del lote de puertas."""
    return _params(gate_circuits())


def followup_params() -> dict[str, JSONValue]:
    """Parámetros públicos del lote de coherencia y fase."""
    return _params(followup_circuits())
