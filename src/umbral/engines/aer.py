"""Adaptador Qiskit Aer (#33, extra ``aer``): statevector, MPS y stabilizer.

Cada ejecución construye un ``AerSimulator`` con el método pedido (``statevector``,
``matrix_product_state`` para ``mps`` o ``stabilizer``) y la precisión (``single`` para
complex64, ``double`` para complex128) y guarda las probabilidades de los 2ⁿ estados base con
``save_probabilities``.

Orden de bits: Qiskit es little-endian (qubit 0 = bit menos significativo). El qubit ``i`` de la
IR se coloca en el qubit ``n-1-i`` de Qiskit, de modo que el índice que devuelve Aer ya es el
big-endian del Core sin reordenar nada.

El método ``stabilizer`` solo admite circuitos Clifford (Aaronson y Gottesman, 2004); otro
circuito se rechaza con :class:`~umbral.engines.base.UnsupportedCircuitError` antes de llamar a
Aer. Qiskit y Aer se importan solo al ejecutar.
"""

from __future__ import annotations

import importlib
from collections.abc import Mapping
from typing import Any, Final

import numpy as np
from numpy.typing import NDArray

from umbral.core.contracts import Capability, EngineOptions, EngineOutput, Environment, Method
from umbral.core.contracts import Circuit as CircuitProtocol
from umbral.engines.base import BaseAdapter, UnsupportedCircuitError, statevector_bytes
from umbral.engines.ir import GATES, Circuit
from umbral.engines.statevector import check_terminal_measurements, output_from_probabilities

__all__ = ["AER_MAX_QUBITS", "AER_METHODS", "AerEngine"]

AER_MAX_QUBITS = 30
"""Límite duro: la salida son las 2ⁿ probabilidades, también con MPS y stabilizer."""

AER_METHODS: Final[Mapping[Method, str]] = {
    "statevector": "statevector",
    "mps": "matrix_product_state",
    "stabilizer": "stabilizer",
}
"""Método del Core -> método de ``AerSimulator``."""

_CLIFFORD: Final = frozenset(name for name, spec in GATES.items() if spec.clifford)

_PRECISION: Final = {"complex64": "single", "complex128": "double"}

# Puertas de la IR -> nombre del método de QuantumCircuit (mismo orden de argumentos).
_SIMPLE: Final = {
    "id": "id",
    "x": "x",
    "y": "y",
    "z": "z",
    "h": "h",
    "s": "s",
    "sdg": "sdg",
    "sx": "sx",
    "t": "t",
    "tdg": "tdg",
    "rx": "rx",
    "ry": "ry",
    "rz": "rz",
    "p": "p",
    "u": "u",
    "cx": "cx",
    "cy": "cy",
    "cz": "cz",
    "swap": "swap",
    "cp": "cp",
    "rzz": "rzz",
    "ccx": "ccx",
    "cswap": "cswap",
}


def _to_qiskit(circuit: Circuit) -> Any:
    """``QuantumCircuit`` con solo las puertas, qubits invertidos (ver docstring del módulo)."""
    qiskit: Any = importlib.import_module("qiskit")
    library: Any = importlib.import_module("qiskit.circuit.library")
    n = circuit.num_qubits
    qc: Any = qiskit.QuantumCircuit(n)
    for op in circuit.operations:
        qubits = [n - 1 - q for q in op.qubits]
        if op.gate in _SIMPLE:
            getattr(qc, _SIMPLE[op.gate])(*op.params, *qubits)
        elif op.gate == "mcx":
            qc.append(library.MCXGate(len(qubits) - 1), qubits)
        else:  # mcz = H · MCX · H sobre el objetivo (exacto: HXH = Z)
            qc.h(qubits[-1])
            qc.append(library.MCXGate(len(qubits) - 1), qubits)
            qc.h(qubits[-1])
    return qc


class AerEngine(BaseAdapter):
    """Qiskit Aer en CPU: statevector y MPS en complex64/complex128, stabilizer para Clifford."""

    name = "aer"
    requires = ("qiskit", "qiskit_aer")
    max_qubits = AER_MAX_QUBITS

    def _capability(self, env: Environment) -> Capability:
        return Capability(
            methods=frozenset(AER_METHODS),
            precisions=frozenset({"complex64", "complex128"}),
            max_qubits_hint=28,
        )

    def _memory_bytes(self, num_qubits: int, opts: EngineOptions) -> int:
        # Las probabilidades de salida (float64) se calculan con cualquier método.
        probs = (2**num_qubits) * 8 * 2
        if opts.method == "statevector":
            return statevector_bytes(num_qubits, opts.precision) + probs
        return probs

    def _execute(self, circuit: CircuitProtocol, opts: EngineOptions, seed: int) -> EngineOutput:
        if not isinstance(circuit, Circuit):
            raise UnsupportedCircuitError(self.name, "solo admite circuitos de umbral.engines.ir")
        if opts.method == "stabilizer" and not circuit.is_clifford:
            gates = sorted({op.gate for op in circuit.operations} - _CLIFFORD)
            raise UnsupportedCircuitError(
                self.name,
                f"el método stabilizer solo admite Clifford; puertas no Clifford: {gates}",
            )
        check_terminal_measurements(self.name, circuit)
        return output_from_probabilities(
            circuit, self.probabilities(circuit, opts), opts.shots, seed
        )

    def probabilities(self, circuit: Circuit, opts: EngineOptions) -> NDArray[np.float64]:
        """Probabilidades de los 2ⁿ estados base (big-endian) con el método y precisión de
        ``opts``."""
        qiskit: Any = importlib.import_module("qiskit")
        aer: Any = importlib.import_module("qiskit_aer")
        simulator: Any = aer.AerSimulator(
            method=AER_METHODS[opts.method], precision=_PRECISION[opts.precision]
        )
        qc = _to_qiskit(circuit)
        qc.save_probabilities()
        compiled = qiskit.transpile(qc, simulator, optimization_level=0)
        result: Any = simulator.run(compiled).result()
        if not result.success:
            raise UnsupportedCircuitError(self.name, str(result.status))
        return np.asarray(result.data(0)["probabilities"], dtype=np.float64)
