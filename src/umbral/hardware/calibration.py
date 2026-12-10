"""Calibración de ruido de un backend físico, para predecir antes de enviar (#102).

Convierte las propiedades que publica el proveedor (el formato de ``BackendProperties.to_dict()``
de IBM: ``qubits`` como lista de parámetros por qubit y ``gates`` con ``gate_error`` y
``gate_length``) en un dict JSON neutro, solo de los qubits pedidos y de las puertas entre ellos.
Los tiempos pasan a segundos.

Solo stdlib y sin red. Lo que falta o no es un número válido se omite, nunca se inventa:
:mod:`umbral.hardware.noise` se niega a predecir si falta un dato que el circuito necesita.
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from typing import Any, Final, cast

from umbral.core.contracts import JSONValue

__all__ = ["noise_calibration"]

_TIME_UNITS: Final[Mapping[str, float]] = {
    "s": 1.0,
    "ms": 1e-3,
    "us": 1e-6,
    "µs": 1e-6,
    "ns": 1e-9,
}
_QUBIT_TIMES: Final[Mapping[str, str]] = {
    "T1": "t1_s",
    "T2": "t2_s",
    "readout_length": "readout_length_s",
}
_QUBIT_PROBABILITIES: Final[Mapping[str, str]] = {
    "readout_error": "readout_error",
    "prob_meas1_prep0": "prob_meas1_prep0",
    "prob_meas0_prep1": "prob_meas0_prep1",
}
_SKIPPED_GATES: Final = frozenset({"delay", "measure", "reset"})


def _number(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, int | float):
        return None
    number = float(value)
    return number if math.isfinite(number) else None


def _seconds(param: Mapping[str, Any]) -> float | None:
    value = _number(param.get("value"))
    scale = _TIME_UNITS.get(str(param.get("unit", "")))
    if value is None or scale is None or value < 0:
        return None
    return value * scale


def _probability(param: Mapping[str, Any]) -> float | None:
    value = _number(param.get("value"))
    return value if value is not None and 0 <= value <= 1 else None


def _params(raw: Any) -> list[Mapping[str, Any]]:
    if not isinstance(raw, list):
        return []
    items = cast("list[Any]", raw)
    return [cast("Mapping[str, Any]", p) for p in items if isinstance(p, Mapping)]


def _qubit_entry(params: list[Mapping[str, Any]]) -> dict[str, JSONValue]:
    entry: dict[str, JSONValue] = {}
    for param in params:
        name = str(param.get("name", ""))
        value: float | None = None
        if name in _QUBIT_TIMES:
            value = _seconds(param)
            key = _QUBIT_TIMES[name]
        elif name in _QUBIT_PROBABILITIES:
            value = _probability(param)
            key = _QUBIT_PROBABILITIES[name]
        else:
            continue
        if value is not None:
            entry[key] = value
    return dict(sorted(entry.items()))


def _gate_entry(gate: Mapping[str, Any], selected: set[int]) -> dict[str, JSONValue] | None:
    name = gate.get("gate")
    raw_qubits = gate.get("qubits")
    if not isinstance(name, str) or not name or name in _SKIPPED_GATES:
        return None
    if not isinstance(raw_qubits, list) or not raw_qubits:
        return None
    qubits: list[int] = []
    for q in cast("list[Any]", raw_qubits):
        if isinstance(q, bool) or not isinstance(q, int):
            return None
        qubits.append(q)
    if not set(qubits) <= selected:
        return None
    error: float | None = None
    length: float | None = None
    for param in _params(gate.get("parameters")):
        if param.get("name") == "gate_error":
            error = _probability(param)
        elif param.get("name") == "gate_length":
            length = _seconds(param)
    return {"gate": name, "qubits": list(qubits), "error": error, "length_s": length}


def noise_calibration(
    properties: Mapping[str, Any], qubits: Sequence[int], *, source: str
) -> dict[str, JSONValue]:
    """Calibración de los qubits físicos ``qubits`` y de las puertas entre ellos.

    Devuelve ``source``, ``last_update`` (texto o ``None``), ``qubits`` (por índice físico:
    ``t1_s``, ``t2_s``, ``readout_error``, ``prob_meas1_prep0``, ``prob_meas0_prep1`` y
    ``readout_length_s``, los que haya) y ``gates`` (``gate``, ``qubits``, ``error`` y
    ``length_s``, ordenadas por número de qubits, nombre y qubits).

    Raises:
        ValueError: ``qubits`` vacío o con índices repetidos o negativos, o un qubit que no
            figura en las propiedades.
    """
    selected = [int(q) for q in qubits]
    if not selected or len(set(selected)) != len(selected) or min(selected) < 0:
        raise ValueError(f"qubits no válidos para la calibración: {selected}")
    raw_qubits = properties.get("qubits")
    table = cast("list[Any]", raw_qubits) if isinstance(raw_qubits, list) else []
    missing = [q for q in selected if q >= len(table)]
    if missing:
        raise ValueError(f"las propiedades no incluyen los qubits {missing}")
    raw_gates = properties.get("gates")
    gates: list[dict[str, JSONValue]] = []
    for gate in cast("list[Any]", raw_gates) if isinstance(raw_gates, list) else []:
        if isinstance(gate, Mapping):
            entry = _gate_entry(cast("Mapping[str, Any]", gate), set(selected))
            if entry is not None:
                gates.append(entry)
    gates.sort(key=lambda g: (len(cast("list[int]", g["qubits"])), str(g["gate"]), g["qubits"]))
    last_update = properties.get("last_update_date")
    return {
        "source": source,
        "last_update": None if last_update is None else str(last_update),
        "qubits": {str(q): _qubit_entry(_params(table[q])) for q in sorted(selected)},
        "gates": cast("list[JSONValue]", gates),
    }
