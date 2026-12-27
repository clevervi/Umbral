"""Motor de referencia: statevector NumPy sin dependencias opcionales (#30).

Es el oráculo de corrección de los demás motores, no un motor rápido: aplica cada puerta con
``tensordot`` sobre el estado en forma ``(2,)*n`` y está pensado para hasta ~20 qubits
(límite duro :data:`REFERENCE_MAX_QUBITS`).

Admite puertas, ``reset`` al principio (sobre ``|0…0⟩`` no hace nada) y medidas **terminales**
(ninguna puerta ni reset actúa sobre un qubit ya medido). La salida usa el orden big-endian del
Core:

- sin medidas, las cadenas tienen ``num_qubits`` caracteres y el carácter ``i`` es el qubit ``i``;
- con medidas, tienen ``num_clbits`` caracteres y el carácter ``j`` es el bit clásico ``j``
  (los bits clásicos sin medir quedan a ``0``).
"""

from __future__ import annotations

import numpy as np
from numpy.typing import NDArray

from umbral.core.contracts import (
    Capability,
    EngineOptions,
    EngineOutput,
    Environment,
)
from umbral.core.contracts import Circuit as CircuitProtocol
from umbral.engines.base import BaseAdapter, UnsupportedCircuitError
from umbral.engines.ir import Circuit
from umbral.engines.memory import measured_dense_bytes
from umbral.engines.statevector import check_terminal_measurements, output_from_amplitudes
from umbral.engines.unitary import gate_matrix

__all__ = ["REFERENCE_MAX_QUBITS", "REFERENCE_VERSION", "ReferenceEngine", "statevector"]

REFERENCE_MAX_QUBITS = 24
"""Límite duro: 2²⁴ amplitudes complex128 ocupan 256 MiB, más temporales."""

REFERENCE_VERSION = "1"
"""Versión del algoritmo del motor de referencia; cambia si cambia su salida."""

type State = NDArray[np.complexfloating]


def _dtype(precision: str) -> type[np.complexfloating]:
    return np.complex64 if precision == "complex64" else np.complex128


def statevector(circuit: Circuit, precision: str = "complex128") -> State:
    """Estado final (vector de 2ⁿ amplitudes, big-endian) de las puertas del circuito.

    Ignora medidas y resets; :class:`ReferenceEngine` comprueba antes que sean terminales o
    iniciales.
    """
    n = circuit.num_qubits
    dtype = _dtype(precision)
    state: State = np.zeros((2,) * n, dtype=dtype)
    state[(0,) * n] = 1
    for op in circuit.operations:
        k = len(op.qubits)
        gate = gate_matrix(op).astype(dtype, copy=False).reshape((2,) * (2 * k))
        state = np.tensordot(gate, state, axes=(list(range(k, 2 * k)), list(op.qubits)))
        state = np.moveaxis(state, list(range(k)), list(op.qubits))
    return state.reshape(2**n)


class ReferenceEngine(BaseAdapter):
    """Statevector NumPy (complex64 o complex128). Determinista para una misma semilla."""

    name = "reference"
    requires = ()
    max_qubits = REFERENCE_MAX_QUBITS

    def _capability(self, env: Environment) -> Capability:
        return Capability(
            methods=frozenset({"statevector"}),
            precisions=frozenset({"complex64", "complex128"}),
            max_qubits_hint=20,
        )

    def _memory_bytes(self, num_qubits: int, opts: EngineOptions) -> int:
        # Estado, salida de tensordot, probabilidades y salida: coste medido en #13.
        return measured_dense_bytes(self.name, num_qubits, opts)

    def _execute(self, circuit: CircuitProtocol, opts: EngineOptions, seed: int) -> EngineOutput:
        if not isinstance(circuit, Circuit):
            raise UnsupportedCircuitError(self.name, "solo admite circuitos de umbral.engines.ir")
        check_terminal_measurements(self.name, circuit)
        amplitudes = statevector(circuit, opts.precision)
        return output_from_amplitudes(circuit, amplitudes, opts.shots, seed)
