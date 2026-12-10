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
from umbral.engines.base import BaseAdapter, UnsupportedCircuitError, statevector_bytes
from umbral.engines.ir import Circuit, Measure, Reset
from umbral.engines.unitary import gate_matrix

__all__ = ["REFERENCE_MAX_QUBITS", "REFERENCE_VERSION", "ReferenceEngine", "statevector"]

REFERENCE_MAX_QUBITS = 24
"""Límite duro: 2²⁴ amplitudes complex128 ocupan 256 MiB, más temporales."""

REFERENCE_VERSION = "1"
"""Versión del algoritmo del motor de referencia; cambia si cambia su salida."""

_ZERO_CUTOFF = 1e-15
"""Probabilidades por debajo de este valor se omiten de la salida (ruido de redondeo)."""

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


def _check_supported(engine: str, circuit: Circuit) -> None:
    """Resets solo antes de cualquier puerta en su qubit; medidas solo al final de su qubit."""
    touched: set[int] = set()
    measured: set[int] = set()
    for ins in circuit.instructions:
        if isinstance(ins, Reset):
            if ins.qubit in touched or ins.qubit in measured:
                raise UnsupportedCircuitError(engine, f"reset no inicial en el qubit {ins.qubit}")
        elif isinstance(ins, Measure):
            measured.add(ins.qubit)
        else:
            if measured.intersection(ins.qubits):
                raise UnsupportedCircuitError(
                    engine, f"{ins.gate} actúa sobre un qubit ya medido: medida no terminal"
                )
            touched.update(ins.qubits)


def _labelled(
    width: int, values: NDArray[np.float64] | NDArray[np.int64], cutoff: float
) -> dict[str, float]:
    """Mapa cadena de bits -> valor para los índices con valor mayor que ``cutoff``."""
    return {format(int(i), f"0{width}b"): values[i].item() for i in np.flatnonzero(values > cutoff)}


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
        # Estado + salida de tensordot + probabilidades float64.
        return 2 * statevector_bytes(num_qubits, opts.precision) + (2**num_qubits) * 8

    def _execute(self, circuit: CircuitProtocol, opts: EngineOptions, seed: int) -> EngineOutput:
        if not isinstance(circuit, Circuit):
            raise UnsupportedCircuitError(self.name, "solo admite circuitos de umbral.engines.ir")
        _check_supported(self.name, circuit)
        amplitudes = statevector(circuit, opts.precision)
        probs = np.abs(amplitudes.astype(np.complex128)) ** 2
        probs /= probs.sum()
        width, probs = self._register_view(circuit, probs)
        if opts.shots is None:
            return EngineOutput(probabilities=_labelled(width, probs, _ZERO_CUTOFF))
        rng = np.random.default_rng(seed)
        sampled = rng.multinomial(opts.shots, probs).astype(np.int64)
        counts = {label: int(c) for label, c in _labelled(width, sampled, 0).items()}
        return EngineOutput(counts=counts)

    @staticmethod
    def _register_view(
        circuit: Circuit, probs: NDArray[np.float64]
    ) -> tuple[int, NDArray[np.float64]]:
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
