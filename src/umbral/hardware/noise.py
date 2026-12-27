"""Predicción con ruido de un circuito ya compilado para un backend físico (#102).

Antes de gastar cuota, simula el circuito transpilado (el mismo QASM 3 que se enviaría, con
qubits físicos ``$n``) con un modelo de ruido construido desde la calibración del backend
(:func:`umbral.hardware.calibration.noise_calibration`):

- por puerta, relajación térmica con T1, T2 y la duración de la puerta, y un canal
  despolarizante que completa el error publicado (el modelo estándar de Qiskit Aer,
  ``basic_device_gate_errors``);
- en las esperas explícitas (``delay``), relajación térmica con T1, T2 y la duración de la espera;
- en la lectura, la matriz de asignación de cada qubit medido (``prob_meas1_prep0`` y
  ``prob_meas0_prep1``; si faltan, el ``readout_error`` simétrico).

La simulación es exacta con matriz densidad sobre los qubits activos (sin muestreo ni semilla):
devuelve la distribución con ruido de los bits clásicos. Por eso el número de qubits activos
está acotado por :data:`umbral.hardware.limits.PREDICT_MAX_QUBITS`.

El modelo no incluye decoherencia en reposo entre puertas (solo en los ``delay`` explícitos),
diafonía, fugas ni deriva entre calibraciones, así que tiende a ser optimista. Si falta la
calibración de un qubit o de una puerta que el circuito usa, se niega a predecir en vez de
suponer un valor.

Qiskit, Qiskit Aer y ``qiskit_qasm3_import`` se importan solo al predecir (extras ``ibm`` y
``aer``).
"""

from __future__ import annotations

import importlib
import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from importlib import metadata
from typing import Any, Final, cast

import numpy as np

__all__ = [
    "NOISE_COMPONENTS",
    "PREDICTION_METHOD",
    "NoisePredictionError",
    "NoisyDistribution",
    "active_qubits",
    "expected_counts",
    "noisy_distribution",
    "versions",
]

PREDICTION_METHOD: Final = "density_matrix"
NOISE_COMPONENTS: Final = ("thermal_relaxation", "depolarizing", "readout")
_NEGLIGIBLE: Final = 1e-12
_IGNORED: Final = frozenset({"barrier"})
_DISTRIBUTIONS: Final = ("qiskit", "qiskit-aer", "qiskit_qasm3_import")


class NoisePredictionError(ValueError):
    """No se puede predecir: circuito no admitido o calibración incompleta."""


@dataclass(frozen=True, slots=True)
class NoisyDistribution:
    """Distribución con ruido de los bits clásicos de un circuito compilado.

    ``probabilities`` usa la convención del proyecto (bit clásico 0 a la izquierda) y omite los
    resultados de probabilidad despreciable. ``measured_qubits`` es el qubit físico medido en
    cada bit clásico y ``active_qubits``, los qubits físicos que el circuito toca.
    """

    probabilities: Mapping[str, float]
    active_qubits: tuple[int, ...]
    measured_qubits: tuple[int, ...]
    notes: tuple[str, ...] = ()


def versions() -> dict[str, str]:
    """Versiones de las bibliotecas de la simulación, para el registro."""
    found: dict[str, str] = {}
    for dist in _DISTRIBUTIONS:
        try:
            found[dist] = metadata.version(dist)
        except metadata.PackageNotFoundError:
            found[dist] = "no instalado"
    return found


def _modules() -> tuple[Any, Any, Any]:
    try:
        qiskit: Any = importlib.import_module("qiskit")
        importlib.import_module("qiskit.qasm3")
        aer: Any = importlib.import_module("qiskit_aer")
        noise: Any = importlib.import_module("qiskit_aer.noise")
    except ImportError as exc:  # pragma: no cover - depende del entorno
        raise NoisePredictionError(
            "la predicción con ruido necesita los extras ibm y aer (qiskit, qiskit-aer)"
        ) from exc
    return qiskit, aer, noise


@dataclass(frozen=True, slots=True)
class _Parsed:
    ops: tuple[tuple[str, tuple[int, ...], Any], ...]
    measured: tuple[int, ...]
    active: tuple[int, ...]


def _parse(qiskit: Any, transpiled_qasm3: str) -> _Parsed:
    """Operaciones sobre qubits físicos y qubit medido en cada bit clásico. Exige medidas
    terminales, una por bit clásico."""
    try:
        circuit: Any = qiskit.qasm3.loads(transpiled_qasm3)
    except Exception as exc:
        raise NoisePredictionError(f"no se pudo leer el QASM 3 transpilado: {exc}") from exc
    measured: dict[int, int] = {}
    ops: list[tuple[str, tuple[int, ...], Any]] = []
    for instruction in circuit.data:
        name = str(instruction.operation.name)
        if name in _IGNORED:
            continue
        qubits = tuple(int(circuit.find_bit(q).index) for q in instruction.qubits)
        if any(q in measured.values() for q in qubits):
            raise NoisePredictionError(f"{name} en {list(qubits)} después de medir: no admitido")
        if name == "measure":
            clbit = int(circuit.find_bit(instruction.clbits[0]).index)
            if clbit in measured:
                raise NoisePredictionError(f"el bit clásico {clbit} se mide dos veces")
            measured[clbit] = qubits[0]
            continue
        if instruction.clbits or getattr(instruction.operation, "condition", None) is not None:
            raise NoisePredictionError(f"{name}: operaciones clásicas no admitidas")
        if name == "delay":
            duration = getattr(instruction.operation, "duration", None)
            if isinstance(duration, bool) or not isinstance(duration, int | float):
                raise NoisePredictionError("delay sin duración legible")
            if getattr(instruction.operation, "unit", "s") != "s":
                raise NoisePredictionError("delay debe estar en segundos, no en dt")
            if len(qubits) != 1 or not math.isfinite(float(duration)) or float(duration) <= 0.0:
                raise NoisePredictionError("delay con qubits o duración no admitidos")
        ops.append((name, qubits, instruction.operation))
    if sorted(measured) != list(range(int(circuit.num_clbits))):
        raise NoisePredictionError("cada bit clásico debe medirse exactamente una vez")
    order = tuple(measured[c] for c in range(len(measured)))
    active = tuple(sorted({q for _, qs, _ in ops for q in qs} | set(order)))
    return _Parsed(tuple(ops), order, active)


def active_qubits(transpiled_qasm3: str) -> tuple[int, ...]:
    """Qubits físicos que toca un circuito compilado (operaciones y medidas).

    Raises:
        NoisePredictionError: el QASM no se puede leer o el circuito no es admisible.
    """
    qiskit, _, _ = _modules()
    return _parse(qiskit, transpiled_qasm3).active


def _calibrated_gates(
    calibration: Mapping[str, Any], active: set[int]
) -> dict[tuple[str, tuple[int, ...]], Mapping[str, Any]]:
    gates: dict[tuple[str, tuple[int, ...]], Mapping[str, Any]] = {}
    for raw in cast("list[Any]", calibration.get("gates") or []):
        gate = cast("Mapping[str, Any]", raw)
        qubits = tuple(int(q) for q in gate["qubits"])
        if set(qubits) <= active:
            gates[(str(gate["gate"]), qubits)] = gate
    return gates


def _qubit(calibration: Mapping[str, Any], q: int) -> Mapping[str, Any]:
    table = cast("Mapping[str, Any]", calibration.get("qubits") or {})
    entry = table.get(str(q))
    if entry is None:
        raise NoisePredictionError(f"falta la calibración del qubit {q}")
    return cast("Mapping[str, Any]", entry)


def _noise_model(qiskit: Any, noise: Any, parsed: _Parsed, calibration: Mapping[str, Any]) -> Any:
    """Modelo de ruido de puertas sobre los qubits activos renumerados 0..k-1."""
    index = {q: i for i, q in enumerate(parsed.active)}
    library: Any = importlib.import_module("qiskit.circuit.library")
    transpiler: Any = importlib.import_module("qiskit.transpiler")
    properties: list[Any] = []
    for q in parsed.active:
        entry = _qubit(calibration, q)
        t1, t2 = entry.get("t1_s"), entry.get("t2_s")
        if t1 is None or t2 is None:
            raise NoisePredictionError(f"falta T1 o T2 del qubit {q}")
        properties.append(transpiler.QubitProperties(t1=float(t1), t2=float(t2)))
    gates = _calibrated_gates(calibration, set(parsed.active))
    used = {(name, qubits): op for name, qubits, op in parsed.ops if name != "delay"}
    missing = sorted(f"{name} {list(qs)}" for name, qs in used if (name, qs) not in gates)
    if missing:
        raise NoisePredictionError(f"falta la calibración de: {', '.join(missing)}")
    target: Any = transpiler.Target(num_qubits=len(parsed.active), qubit_properties=properties)
    mapping: Mapping[str, Any] = library.get_standard_gate_name_mapping()
    by_name: dict[str, dict[tuple[int, ...], Any]] = {}
    for name, qubits in sorted(used):
        gate = gates[(name, qubits)]
        error, length = gate.get("error"), gate.get("length_s")
        if error is None:
            raise NoisePredictionError(f"falta el error de {name} en {list(qubits)}")
        by_name.setdefault(name, {})[tuple(index[q] for q in qubits)] = (
            transpiler.InstructionProperties(
                duration=None if length is None else float(length), error=float(error)
            )
        )
    for name, qargs in by_name.items():
        operation = mapping.get(name)
        if operation is None:
            raise NoisePredictionError(f"puerta {name} desconocida para el modelo de ruido")
        target.add_instruction(operation, qargs, name=name)
    model: Any = noise.NoiseModel(basis_gates=sorted(by_name))
    for name, qargs, error in noise.device.basic_device_gate_errors(target=target):
        model.add_quantum_error(error, name, list(qargs))
    _add_delay_errors(noise, parsed, calibration, index, model)
    return model


def _add_delay_errors(
    noise: Any,
    parsed: _Parsed,
    calibration: Mapping[str, Any],
    index: Mapping[int, int],
    model: Any,
) -> None:
    delays: dict[tuple[int, ...], float] = {}
    for name, qs, op in parsed.ops:
        if name != "delay":
            continue
        duration = float(op.duration)
        key = tuple(index[q] for q in qs)
        if key in delays and not math.isclose(delays[key], duration, rel_tol=1e-12):
            raise NoisePredictionError(
                f"delays con duraciones distintas en el qubit {list(qs)}: no admitido"
            )
        delays[key] = duration
    if not delays:
        return
    thermal = importlib.import_module("qiskit_aer.noise").thermal_relaxation_error
    for key, duration in sorted(delays.items()):
        entry = _qubit(calibration, parsed.active[key[0]])
        t1, t2 = entry.get("t1_s"), entry.get("t2_s")
        if t1 is None or t2 is None:
            raise NoisePredictionError(
                f"falta T1 o T2 del qubit {parsed.active[key[0]]} para el delay"
            )
        model.add_quantum_error(thermal(float(t1), float(t2), duration), "delay", list(key))


def _readout(calibration: Mapping[str, Any], q: int, notes: list[str]) -> tuple[float, float]:
    entry = _qubit(calibration, q)
    p10, p01 = entry.get("prob_meas1_prep0"), entry.get("prob_meas0_prep1")
    if p10 is not None and p01 is not None:
        return float(p10), float(p01)
    symmetric = entry.get("readout_error")
    if symmetric is None:
        raise NoisePredictionError(f"falta el error de lectura del qubit {q}")
    notes.append(
        f"qubit {q}: error de lectura simétrico (faltan prob_meas1_prep0/prob_meas0_prep1)"
    )
    return float(symmetric), float(symmetric)


def _apply_readout(probs: Any, flips: Sequence[tuple[float, float]]) -> Any:
    """Aplica la matriz de asignación de cada bit (índice little-endian: bit j vale 2**j)."""
    m = len(flips)
    tensor: Any = np.asarray(probs, dtype=float).reshape([2] * m)
    for j, (p10, p01) in enumerate(flips):
        axis = m - 1 - j
        matrix = np.array([[1 - p10, p01], [p10, 1 - p01]])
        tensor = np.moveaxis(np.tensordot(matrix, tensor, axes=([1], [axis])), 0, axis)
    return tensor.reshape(-1)


def noisy_distribution(
    transpiled_qasm3: str, calibration: Mapping[str, Any], *, max_qubits: int
) -> NoisyDistribution:
    """Distribución con ruido de los bits clásicos del circuito compilado.

    Raises:
        NoisePredictionError: el QASM no se puede leer, hay medidas no terminales u operaciones
            clásicas, los qubits activos superan ``max_qubits`` o falta calibración.
    """
    qiskit, aer, noise = _modules()
    parsed = _parse(qiskit, transpiled_qasm3)
    if len(parsed.active) > max_qubits:
        raise NoisePredictionError(
            f"{len(parsed.active)} qubits activos superan el máximo de {max_qubits} para "
            "predecir con matriz densidad"
        )
    model = _noise_model(qiskit, noise, parsed, calibration)
    index = {q: i for i, q in enumerate(parsed.active)}
    body: Any = qiskit.QuantumCircuit(len(parsed.active))
    for _, qubits, operation in parsed.ops:
        body.append(operation, [index[q] for q in qubits])
    save: Any = importlib.import_module("qiskit_aer.library").SaveProbabilities
    body.append(save(len(parsed.measured)), [index[q] for q in parsed.measured])
    simulator: Any = aer.AerSimulator(method=PREDICTION_METHOD, noise_model=model)
    try:
        data: Any = simulator.run(body, shots=1).result().data(0)
    except Exception as exc:
        raise NoisePredictionError(f"falló la simulación con ruido: {exc}") from exc
    notes: list[str] = []
    if any(name == "delay" for name, _, _ in parsed.ops):
        notes.append("delay modelado como thermal_relaxation_error(T1, T2, duración)")
    flips = [_readout(calibration, q, notes) for q in parsed.measured]
    probs = _apply_readout(data["probabilities"], flips)
    m = len(parsed.measured)
    distribution: dict[str, float] = {}
    for value, p in enumerate(probs.tolist()):
        if p > _NEGLIGIBLE:
            distribution["".join("1" if value >> j & 1 else "0" for j in range(m))] = float(p)
    total = sum(distribution.values())
    return NoisyDistribution(
        probabilities={k: p / total for k, p in sorted(distribution.items())},
        active_qubits=parsed.active,
        measured_qubits=parsed.measured,
        notes=tuple(notes),
    )


def expected_counts(probabilities: Mapping[str, float], shots: int) -> dict[str, int]:
    """Cuentas esperadas que suman ``shots`` (mayor resto); sin muestreo."""
    if shots < 1:
        raise ValueError("shots debe ser >= 1")
    raw = {k: p * shots for k, p in probabilities.items()}
    counts = {k: int(v) for k, v in raw.items()}
    remaining = shots - sum(counts.values())
    for key in sorted(raw, key=lambda k: (-(raw[k] - counts[k]), k))[:remaining]:
        counts[key] += 1
    return {k: v for k, v in sorted(counts.items()) if v > 0}
