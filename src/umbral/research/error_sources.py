"""Circuitos candidatos de P7 de #140: caracterización en QPU para separar fuentes de error.

Solo IR de UMBRAL (stdlib): sin red, sin QPU y sin dependencias opcionales. Los circuitos
son deterministas y sus referencias ideales tienen un único resultado con probabilidad 1.
La clase de evidencia de cualquier resultado será ``hardware_measured``; estos circuitos solo
describen qué se medirá y no se envían hasta que un PR publique su predicción con ruido
(``umbral qpu predict``) y lo apruebe.
"""

from __future__ import annotations

import math
import random
from dataclasses import dataclass
from functools import lru_cache
from typing import Final, NamedTuple

from umbral.core.contracts import JSONValue
from umbral.engines.ir import Circuit, CircuitBuilder

__all__ = [
    "COHERENCE_DELAYS_S",
    "COHERENCE_GROUPS",
    "CZ_COUNTS",
    "CZ_PHASE_COUNTS",
    "DURATIONS_S",
    "ECHO_DELAYS_S",
    "EDGES",
    "FOLLOWUP_EXPERIMENT_ID",
    "GATES_EXPERIMENT_ID",
    "IDLE_EXPERIMENT_ID",
    "QUBITS",
    "RAMSEY_DELAYS_S",
    "RAMSEY_EXPERIMENT_ID",
    "RB_EXPERIMENT_ID",
    "RB_LENGTHS",
    "RB_TRIALS",
    "SX_LAYERS",
    "ErrorSourceCircuit",
    "coherence_circuits",
    "coherence_params",
    "followup_circuits",
    "followup_params",
    "gate_circuits",
    "gate_params",
    "idle_circuits",
    "idle_params",
    "rb_circuits",
    "rb_params",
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
RB_EXPERIMENT_ID: Final = "error_sources_rb.v1"
RAMSEY_EXPERIMENT_ID: Final = "error_sources_ramsey.v1"

COHERENCE_DELAYS_S: Final[tuple[float, ...]] = (0.0, 10e-6, 20e-6, 40e-6)
"""Duración total de la espera en los circuitos de coherencia (Ramsey y eco)."""

CZ_PHASE_COUNTS: Final[tuple[int, ...]] = (4, 12, 24)
"""Aplicaciones pares de ``cz`` en los circuitos sensibles a la fase."""

RB_LENGTHS: Final[tuple[int, ...]] = (1, 8, 32, 64)
"""Longitudes (en cliffords) de los circuitos de 1Q RB."""

RB_TRIALS: Final = 6
"""Secuencias aleatorias independientes por longitud en 1Q RB."""

RAMSEY_DELAYS_S: Final[tuple[float, ...]] = (
    0.0,
    2e-6,
    5e-6,
    8e-6,
    12e-6,
    16e-6,
    20e-6,
    25e-6,
    30e-6,
    40e-6,
)
"""Duración total de la espera de Ramsey para el ajuste de T2*."""

ECHO_DELAYS_S: Final[tuple[float, ...]] = (0.0, 10e-6, 20e-6, 40e-6, 60e-6)
"""Duración total de la espera del eco de Hahn."""

COHERENCE_GROUPS: Final[tuple[tuple[int, ...], ...]] = ((0, 1, 2), (3, 4))
"""Grupos activos por circuito: los qubits inactivos quedan en |0> y validan el lote."""


@dataclass(frozen=True, slots=True)
class ErrorSourceCircuit:
    """Un circuito del lote de caracterización con su resultado ideal determinista.

    ``successes`` es el conjunto de cadenas aceptadas por el validador cuando la validación
    no debe depender de la fase de los qubits activos; si está vacío se usa ``ideal``.
    """

    name: str
    family: str
    ideal: str
    detail: dict[str, str | int | float]
    circuit: Circuit
    successes: tuple[str, ...] = ()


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


_Matrix = tuple[tuple[complex, complex], tuple[complex, complex]]


class _CliffordElement(NamedTuple):
    matrix: _Matrix
    word: tuple[str, ...]


def _mat_mul(left: _Matrix, right: _Matrix) -> _Matrix:
    return (
        (
            left[0][0] * right[0][0] + left[0][1] * right[1][0],
            left[0][0] * right[0][1] + left[0][1] * right[1][1],
        ),
        (
            left[1][0] * right[0][0] + left[1][1] * right[1][0],
            left[1][0] * right[0][1] + left[1][1] * right[1][1],
        ),
    )


def _mat_adjoint(matrix: _Matrix) -> _Matrix:
    return (
        (matrix[0][0].conjugate(), matrix[1][0].conjugate()),
        (matrix[0][1].conjugate(), matrix[1][1].conjugate()),
    )


def _normalize(matrix: _Matrix) -> _Matrix:
    first = next(value for row in matrix for value in row if abs(value) > 1e-9)
    phase = first / abs(first)
    return (
        (matrix[0][0] / phase, matrix[0][1] / phase),
        (matrix[1][0] / phase, matrix[1][1] / phase),
    )


def _mat_key(matrix: _Matrix) -> tuple[float, ...]:
    normalized = _normalize(matrix)
    values = [value for row in normalized for value in row]
    return tuple(round(value.real, 9) if abs(value.real) > 1e-9 else 0 for value in values) + tuple(
        round(value.imag, 9) if abs(value.imag) > 1e-9 else 0 for value in values
    )


@lru_cache(maxsize=1)
def _clifford_group() -> tuple[_CliffordElement, ...]:
    """Las 24 puertas de Clifford de un qubit como palabras en H y S (módulo fase global)."""
    root = math.sqrt(0.5)
    identity: _Matrix = ((1 + 0j, 0j), (0j, 1 + 0j))
    generators = {
        "h": ((root, root), (root, -root)),
        "s": ((1 + 0j, 0j), (0j, 1j)),
    }
    seen: dict[tuple[float, ...], _CliffordElement] = {
        _mat_key(identity): _CliffordElement(identity, ())
    }
    queue: list[_CliffordElement] = [seen[_mat_key(identity)]]
    index = 0
    while index < len(queue):
        current = queue[index]
        index += 1
        for name, generator in generators.items():
            matrix = _normalize(_mat_mul(generator, current.matrix))
            key = _mat_key(matrix)
            if key not in seen:
                element = _CliffordElement(matrix, (*current.word, name))
                seen[key] = element
                queue.append(element)
                if len(queue) == 24:
                    break
        if len(queue) == 24:
            break
    if len(queue) != 24:
        raise RuntimeError(f"el grupo de Clifford de un qubit tiene {len(queue)} elementos")
    return tuple(queue)


def _rb_circuit(length: int, trial: int) -> ErrorSourceCircuit:
    group = _clifford_group()
    by_key = {_mat_key(element.matrix): element for element in group}
    rng = random.Random(100_000 + 100 * length + trial)  # noqa: S311 - secuencias RB públicas deterministas
    sequences: list[list[tuple[str, ...]]] = []
    for _ in range(QUBITS):
        elements = [group[rng.randrange(24)] for _ in range(length)]
        product = ((1 + 0j, 0j), (0j, 1 + 0j))
        words: list[tuple[str, ...]] = []
        for element in elements:
            product = _normalize(_mat_mul(element.matrix, product))
            words.append(element.word)
        inverse = by_key[_mat_key(_mat_adjoint(product))]
        words.append(inverse.word)
        sequences.append(words)
    name = f"rb_len{length}_t{trial}"
    b = CircuitBuilder(QUBITS, QUBITS, name=name)
    for step in range(length + 1):
        for qubit in range(QUBITS):
            for gate in sequences[qubit][step]:
                b.gate(gate, qubit)
        b.barrier(*range(QUBITS))
    _measure_all(b)
    return ErrorSourceCircuit(
        name,
        "rb_1q",
        "00000",
        {"kind": "single_qubit_rb", "length": length, "trial": trial},
        b.build(),
    )


def rb_circuits() -> tuple[ErrorSourceCircuit, ...]:
    """P7d: 24 circuitos de 1Q RB sobre los 5 qubits en paralelo (4 longitudes x 6 secuencias)."""
    return tuple(_rb_circuit(length, trial) for length in RB_LENGTHS for trial in range(RB_TRIALS))


def _accepted_active_strings(group: tuple[int, ...]) -> tuple[str, ...]:
    accepted: list[str] = []
    for mask in range(1 << len(group)):
        bits = ["0"] * QUBITS
        for index, qubit in enumerate(group):
            if mask >> index & 1:
                bits[qubit] = "1"
        accepted.append("".join(bits))
    return tuple(accepted)


def _group_label(group: tuple[int, ...]) -> str:
    return "".join(str(qubit) for qubit in group)


def _ramsey_t2star_circuit(group: tuple[int, ...], delay_s: float) -> ErrorSourceCircuit:
    label = f"{delay_s * 1e6:g}us"
    group_label = _group_label(group)
    name = f"ramsey_{group_label}_{label}"
    b = CircuitBuilder(QUBITS, QUBITS, name=name)
    for qubit in group:
        b.h(qubit)
    b.barrier(*range(QUBITS))
    if delay_s > 0.0:
        for qubit in group:
            b.delay(qubit, delay_s)
        b.barrier(*range(QUBITS))
    for qubit in group:
        b.h(qubit)
    _measure_all(b)
    return ErrorSourceCircuit(
        name,
        "coherence",
        "00000",
        {"kind": "ramsey_t2star", "group": group_label, "delay_s": delay_s},
        b.build(),
        successes=_accepted_active_strings(group),
    )


def _echo_t2star_circuit(group: tuple[int, ...], delay_s: float) -> ErrorSourceCircuit:
    label = f"{delay_s * 1e6:g}us"
    group_label = _group_label(group)
    name = f"echo_{group_label}_{label}"
    b = CircuitBuilder(QUBITS, QUBITS, name=name)
    for qubit in group:
        b.h(qubit)
    b.barrier(*range(QUBITS))
    if delay_s > 0.0:
        for qubit in group:
            b.delay(qubit, delay_s / 2.0)
        b.barrier(*range(QUBITS))
    for qubit in group:
        b.x(qubit)
    b.barrier(*range(QUBITS))
    if delay_s > 0.0:
        for qubit in group:
            b.delay(qubit, delay_s / 2.0)
        b.barrier(*range(QUBITS))
    for qubit in group:
        b.h(qubit)
    _measure_all(b)
    return ErrorSourceCircuit(
        name,
        "coherence",
        "00000",
        {"kind": "hahn_echo_t2star", "group": group_label, "delay_s": delay_s},
        b.build(),
        successes=_accepted_active_strings(group),
    )


def coherence_circuits() -> tuple[ErrorSourceCircuit, ...]:
    """P7e: Ramsey a 10 retrasos y eco de Hahn a 5 en dos grupos de qubits (30 circuitos)."""
    circuits: list[ErrorSourceCircuit] = []
    for delay_s in RAMSEY_DELAYS_S:
        for group in COHERENCE_GROUPS:
            circuits.append(_ramsey_t2star_circuit(group, delay_s))
    for delay_s in ECHO_DELAYS_S:
        for group in COHERENCE_GROUPS:
            circuits.append(_echo_t2star_circuit(group, delay_s))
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


def rb_params() -> dict[str, JSONValue]:
    """Parámetros públicos del lote de 1Q RB."""
    return _params(rb_circuits())


def coherence_params() -> dict[str, JSONValue]:
    """Parámetros públicos del lote de Ramsey y eco para T2*."""
    return _params(coherence_circuits())
