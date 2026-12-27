"""Utilidades comunes a los motores statevector (#30, #32).

Un motor statevector solo calcula las amplitudes finales de las puertas; desde ahí, este módulo
comprueba que medidas y resets sean compatibles (resets iniciales, medidas terminales), proyecta
la distribución sobre los qubits o sobre los bits clásicos medidos y produce la salida
normalizada del Core (probabilidades exactas o cuentas muestreadas con la semilla).
"""

from __future__ import annotations

import numpy as np
from numpy.typing import NDArray

from umbral.core.contracts import EngineOutput
from umbral.engines.base import UnsupportedCircuitError
from umbral.engines.ir import Barrier, Circuit, Delay, Measure, Reset

__all__ = [
    "ZERO_CUTOFF",
    "check_terminal_measurements",
    "output_from_amplitudes",
    "output_from_probabilities",
]

ZERO_CUTOFF = 1e-15
"""Probabilidades por debajo de este valor se omiten de la salida (ruido de redondeo)."""


def check_terminal_measurements(engine: str, circuit: Circuit) -> None:
    """Resets solo antes de cualquier puerta en su qubit; medidas solo al final de su qubit.

    Raises:
        UnsupportedCircuitError: si hay un reset no inicial o una medida no terminal.
    """
    touched: set[int] = set()
    measured: set[int] = set()
    for ins in circuit.instructions:
        if isinstance(ins, Reset):
            if ins.qubit in touched or ins.qubit in measured:
                raise UnsupportedCircuitError(engine, f"reset no inicial en el qubit {ins.qubit}")
        elif isinstance(ins, Measure):
            measured.add(ins.qubit)
        elif isinstance(ins, Barrier | Delay):
            continue
        else:
            if measured.intersection(ins.qubits):
                raise UnsupportedCircuitError(
                    engine, f"{ins.gate} actúa sobre un qubit ya medido: medida no terminal"
                )
            touched.update(ins.qubits)


def _register_view(circuit: Circuit, probs: NDArray[np.float64]) -> tuple[int, NDArray[np.float64]]:
    """Ancho y probabilidades sobre qubits (sin medidas) o sobre bits clásicos."""
    n = circuit.num_qubits
    measures = [ins for ins in circuit.instructions if isinstance(ins, Measure)]
    if not measures:
        return n, probs
    m = circuit.num_clbits
    # Último qubit medido en cada bit clásico (como en OpenQASM, gana la última medida).
    target: dict[int, int] = {ins.clbit: ins.qubit for ins in measures}
    index: NDArray[np.int64] = np.arange(2**n, dtype=np.int64)
    out: NDArray[np.int64] = np.zeros(2**n, dtype=np.int64)
    for clbit, qubit in target.items():
        bit: NDArray[np.int64] = np.right_shift(index, n - 1 - qubit) & 1
        out |= np.left_shift(bit, m - 1 - clbit)
    marginal = np.bincount(out, weights=probs, minlength=2**m)
    return m, marginal


def _labelled(
    width: int, values: NDArray[np.float64] | NDArray[np.int64], cutoff: float
) -> dict[str, float]:
    """Mapa cadena de bits -> valor para los índices con valor mayor que ``cutoff``."""
    return {format(int(i), f"0{width}b"): values[i].item() for i in np.flatnonzero(values > cutoff)}


def output_from_amplitudes(
    circuit: Circuit,
    amplitudes: NDArray[np.complexfloating],
    shots: int | None,
    seed: int,
) -> EngineOutput:
    """Salida big-endian a partir del vector de estado final (índice con el qubit 0 como bit más
    significativo). Con ``shots`` muestrea con ``numpy.random.default_rng(seed)``."""
    probs: NDArray[np.float64] = np.abs(amplitudes.astype(np.complex128)) ** 2
    return output_from_probabilities(circuit, probs, shots, seed)


def output_from_probabilities(
    circuit: Circuit,
    probabilities: NDArray[np.floating],
    shots: int | None,
    seed: int,
) -> EngineOutput:
    """Como :func:`output_from_amplitudes`, a partir de las probabilidades de los 2ⁿ estados
    base (big-endian). Se renormalizan en float64 para absorber el redondeo de complex64."""
    probs: NDArray[np.float64] = np.clip(probabilities.astype(np.float64), 0.0, None)
    probs /= probs.sum()
    width, probs = _register_view(circuit, probs)
    if shots is None:
        return EngineOutput(probabilities=_labelled(width, probs, ZERO_CUTOFF))
    rng = np.random.default_rng(seed)
    sampled = rng.multinomial(shots, probs).astype(np.int64)
    counts = {label: int(c) for label, c in _labelled(width, sampled, 0).items()}
    return EngineOutput(counts=counts)
