"""Adaptador qsim (Cirq + qsimcirq): statevector optimizado para CPU (#32, extra ``qsim``).

qsim simula en precisión simple (complex64) y fusiona puertas contiguas en bloques de hasta
``max_fused_gate_size`` qubits antes de aplicarlas con ``cpu_threads`` hilos. Ambas opciones son
parámetros optimizables (:data:`TUNABLE_PARAMETERS`); el espacio de búsqueda del optimizador
(#48) los tomará de aquí.

Cirq y qsimcirq se importan solo al ejecutar: sin el extra, el adaptador existe pero
``available()`` es ``False``. El orden de qubits es ``LineQubit(0..n-1)``, cuyo vector de estado
ya es big-endian como el del Core. Resets iniciales y medidas terminales se resuelven como en el
motor de referencia (:mod:`umbral.engines.statevector`).
"""

from __future__ import annotations

import importlib
import math
import os
from collections.abc import Callable, Mapping
from typing import Any, Final

import numpy as np
from numpy.typing import NDArray

from umbral.core.contracts import Capability, EngineOptions, EngineOutput, Environment
from umbral.core.contracts import Circuit as CircuitProtocol
from umbral.engines.base import BaseAdapter, UnsupportedCircuitError
from umbral.engines.ir import Circuit, Operation
from umbral.engines.memory import measured_dense_bytes
from umbral.engines.statevector import check_terminal_measurements, output_from_amplitudes
from umbral.engines.unitary import gate_matrix

__all__ = ["QSIM_MAX_QUBITS", "TUNABLE_PARAMETERS", "QsimEngine"]

QSIM_MAX_QUBITS = 32
"""Límite duro: 2³² amplitudes complex64 son 32 GiB; el presupuesto de memoria manda antes."""

TUNABLE_PARAMETERS: Final[Mapping[str, tuple[int, int]]] = {
    "cpu_threads": (1, 256),
    "max_fused_gate_size": (1, 6),
}
"""Parámetros optimizables y su dominio entero cerrado [mín, máx] (qsim admite fusión de 1 a 6
qubits). No cambian el resultado, solo el rendimiento."""


def _check_tunable(name: str, value: int) -> int:
    low, high = TUNABLE_PARAMETERS[name]
    if not low <= value <= high:
        raise ValueError(f"{name}={value} fuera de [{low}, {high}]")
    return value


def _to_cirq(cirq: Any, circuit: Circuit) -> tuple[Any, list[Any]]:
    """Circuito Cirq equivalente (solo puertas) y el orden de qubits big-endian."""
    qubits: list[Any] = cirq.LineQubit.range(circuit.num_qubits)
    gates: Mapping[str, Callable[[Operation], Any]] = {
        "id": lambda _: cirq.I,
        "x": lambda _: cirq.X,
        "y": lambda _: cirq.Y,
        "z": lambda _: cirq.Z,
        "h": lambda _: cirq.H,
        "s": lambda _: cirq.S,
        "sdg": lambda _: cirq.S**-1,
        "sx": lambda _: cirq.XPowGate(exponent=0.5),
        "t": lambda _: cirq.T,
        "tdg": lambda _: cirq.T**-1,
        "rx": lambda op: cirq.rx(op.params[0]),
        "ry": lambda op: cirq.ry(op.params[0]),
        "rz": lambda op: cirq.rz(op.params[0]),
        "p": lambda op: cirq.ZPowGate(exponent=op.params[0] / math.pi),
        "u": lambda op: cirq.MatrixGate(gate_matrix(op)),
        "cx": lambda _: cirq.CNOT,
        "cy": lambda _: cirq.ControlledGate(cirq.Y),
        "cz": lambda _: cirq.CZ,
        "swap": lambda _: cirq.SWAP,
        "cp": lambda op: cirq.CZPowGate(exponent=op.params[0] / math.pi),
        "rzz": lambda op: cirq.ZZPowGate(exponent=op.params[0] / math.pi, global_shift=-0.5),
        "ccx": lambda _: cirq.CCX,
        "cswap": lambda _: cirq.CSWAP,
        "mcx": lambda op: cirq.X.controlled(len(op.qubits) - 1),
        "mcz": lambda op: cirq.Z.controlled(len(op.qubits) - 1),
    }
    ops = [gates[op.gate](op).on(*(qubits[q] for q in op.qubits)) for op in circuit.operations]
    # qubit_order fija el ancho aunque algún qubit no tenga puertas.
    return cirq.Circuit(ops), qubits


class QsimEngine(BaseAdapter):
    """Statevector CPU de qsim (complex64). Las amplitudes son deterministas; las cuentas se
    muestrean con ``numpy.random.default_rng(seed)`` como en el motor de referencia."""

    name = "qsim"
    requires = ("cirq", "qsimcirq")
    max_qubits = QSIM_MAX_QUBITS

    def __init__(
        self,
        *,
        memory_limit_bytes: int | None = None,
        cpu_threads: int | None = None,
        max_fused_gate_size: int = 2,
    ) -> None:
        super().__init__(memory_limit_bytes=memory_limit_bytes)
        threads = cpu_threads if cpu_threads is not None else (os.cpu_count() or 1)
        self.cpu_threads = _check_tunable("cpu_threads", threads)
        self.max_fused_gate_size = _check_tunable("max_fused_gate_size", max_fused_gate_size)

    def _capability(self, env: Environment) -> Capability:
        return Capability(
            methods=frozenset({"statevector"}),
            precisions=frozenset({"complex64"}),
            max_qubits_hint=28,
        )

    def _memory_bytes(self, num_qubits: int, opts: EngineOptions) -> int:
        # Estado de qsim, copia de qsimcirq, probabilidades y salida: coste medido en #13.
        return measured_dense_bytes(self.name, num_qubits, opts)

    def _execute(self, circuit: CircuitProtocol, opts: EngineOptions, seed: int) -> EngineOutput:
        if not isinstance(circuit, Circuit):
            raise UnsupportedCircuitError(self.name, "solo admite circuitos de umbral.engines.ir")
        check_terminal_measurements(self.name, circuit)
        return output_from_amplitudes(circuit, self.statevector(circuit), opts.shots, seed)

    def statevector(self, circuit: Circuit) -> NDArray[np.complex64]:
        """Vector de estado final (big-endian) de las puertas del circuito, calculado por qsim."""
        cirq: Any = importlib.import_module("cirq")
        qsimcirq: Any = importlib.import_module("qsimcirq")
        program, qubits = _to_cirq(cirq, circuit)
        options = qsimcirq.QSimOptions(
            max_fused_gate_size=self.max_fused_gate_size, cpu_threads=self.cpu_threads
        )
        simulator = qsimcirq.QSimSimulator(qsim_options=options)
        result = simulator.simulate(program, qubit_order=qubits)
        return np.asarray(result.final_state_vector, dtype=np.complex64)
