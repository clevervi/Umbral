"""Adaptador de redes tensoriales con quimb + cotengra (#35, extra ``tn``).

Proporciona dos métodos de simulación en CPU (sin backends GPU):

- ``mps`` (*Matrix Product State* con ``quimb.tensor.MPS_computational_state``): aplica puertas
  de 1 y 2 qubits con dimensión de enlace máxima ``max_bond`` y umbral SVD ``cutoff`` sin
  renormalizar los valores singulares descartados, de modo que ``‖ψ‖²`` da la fidelidad estimada
  y ``1 - ‖ψ‖²`` el error de truncamiento (:class:`MPSTruncationReport`, Vidal 2003).
- ``tn-contract`` (contracción de red tensorial con ``quimb.tensor.Circuit`` y ``cotengra``):
  optimiza la ruta de contracción según ``optimizer`` (:data:`CONTRACT_OPTIMIZERS`) y soporta
  tanto la distribución completa como el cálculo de amplitudes individuales
  (:meth:`TensorNetworkEngine.amplitude`) sin materializar el vector de estado completo.

Las puertas de 3 o más qubits (``ccx``, ``cswap``, ``mcx``, ``mcz``) se descomponen exactamente
en puertas de 1 y 2 qubits (:func:`decompose_to_2q`, sin ancillas) antes de aplicarlas al MPS o
a la red tensorial. ``quimb`` y ``cotengra`` se importan de forma perezosa solo al ejecutar.
"""

from __future__ import annotations

import importlib
import math
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, Final

import numpy as np
from numpy.typing import NDArray

from umbral.core.contracts import (
    Capability,
    EngineOptions,
    EngineOutput,
    Environment,
    Precision,
)
from umbral.core.contracts import Circuit as CircuitProtocol
from umbral.engines.base import (
    BaseAdapter,
    EngineUnavailableError,
    UnsupportedCircuitError,
)
from umbral.engines.ir import Circuit, Operation
from umbral.engines.memory import measured_dense_bytes
from umbral.engines.statevector import check_terminal_measurements, output_from_amplitudes
from umbral.engines.unitary import gate_matrix

__all__ = [
    "CONTRACT_OPTIMIZERS",
    "TN_MAX_QUBITS",
    "TUNABLE_PARAMETERS",
    "ContractionCostEstimate",
    "MPSTruncationReport",
    "TensorNetworkEngine",
    "decompose_to_2q",
]

TN_MAX_QUBITS: Final = 24
"""Límite para distribución completa (``run``); ``amplitude`` y MPS acotado admiten más qubits."""

CONTRACT_OPTIMIZERS: Final[tuple[str, ...]] = (
    "auto",
    "greedy",
    "random-greedy",
    "hyper-greedy",
)
"""Optimizadores de ruta de contracción admitidos (CPU, sin dependencias opcionales extra)."""

TUNABLE_PARAMETERS: Final[Mapping[str, tuple[int, int] | tuple[str, ...]]] = {
    "optimizer": CONTRACT_OPTIMIZERS,
    "max_bond": (1, 1024),
}
"""Parámetros optimizables para el espacio de búsqueda (#48)."""

_DTYPE: Final[Mapping[Precision, type[np.complexfloating]]] = {
    "complex64": np.complex64,
    "complex128": np.complex128,
}


@dataclass(frozen=True, slots=True)
class ContractionCostEstimate:
    """Coste de contracción reportado por ``quimb`` / ``cotengra`` (#43)."""

    optimizer: str
    log10_flops: float
    log2_max_tensor_size: float
    estimated_flops: float
    max_tensor_elements: float


@dataclass(frozen=True, slots=True)
class MPSTruncationReport:
    """Fidelidad estimada y error de truncamiento de una simulación MPS (Vidal, 2003)."""

    estimated_fidelity: float
    truncation_error: float
    max_bond_reached: int
    max_bond_limit: int | None
    cutoff: float


def _mc_phase(phi: float, controls: tuple[int, ...], target: int) -> list[Operation]:
    """Descomposición unitaria exacta de ``C^m(P(phi))`` en puertas ``h``, ``cx`` y ``cp``."""
    if len(controls) == 1:
        return [Operation("cp", (controls[0], target), (phi,))]
    last = controls[-1]
    rest = controls[:-1]
    mcx_rest = _mc_x(rest, last)
    return [
        Operation("cp", (last, target), (phi / 2.0,)),
        *mcx_rest,
        Operation("cp", (last, target), (-phi / 2.0,)),
        *mcx_rest,
        *_mc_phase(phi / 2.0, rest, target),
    ]


def _mc_x(controls: tuple[int, ...], target: int) -> list[Operation]:
    if len(controls) == 1:
        return [Operation("cx", (controls[0], target))]
    return [
        Operation("h", (target,)),
        *_mc_phase(math.pi, controls, target),
        Operation("h", (target,)),
    ]


def decompose_to_2q(circuit: Circuit) -> tuple[Operation, ...]:
    """Convierte todas las operaciones de ``circuit`` a puertas equivalentes de 1 y 2 qubits."""
    ops: list[Operation] = []
    for op in circuit.operations:
        if len(op.qubits) <= 2:
            ops.append(op)
        elif op.gate in {"ccx", "mcx"}:
            ops.extend(_mc_x(op.qubits[:-1], op.qubits[-1]))
        elif op.gate == "mcz":
            ops.extend(_mc_phase(math.pi, op.qubits[:-1], op.qubits[-1]))
        elif op.gate == "cswap":
            c, a, b = op.qubits
            ops.append(Operation("cx", (b, a)))
            ops.extend(_mc_x((c, a), b))
            ops.append(Operation("cx", (b, a)))
        else:  # pragma: no cover - todas las puertas de GATES quedan cubiertas
            raise UnsupportedCircuitError("tn", f"puerta de >2 qubits no soportada: {op.gate}")
    return tuple(ops)


def _import_tn() -> tuple[Any, Any]:
    try:
        qtn = importlib.import_module("quimb.tensor")
        ctg = importlib.import_module("cotengra")
    except ImportError as exc:
        raise EngineUnavailableError(
            "tn", "no instalado: instala el extra 'tn' (umbral[tn])"
        ) from exc
    return qtn, ctg


def _resolve_optimizer(ctg: Any, name: str) -> Any:
    if name == "hyper-greedy":
        return ctg.HyperOptimizer(
            methods=["greedy", "random-greedy"], max_repeats=16, progbar=False
        )
    return name


def _build_quimb_circuit(qtn: Any, circuit: Circuit, precision: Precision) -> Any:
    dtype = _DTYPE[precision]
    qc: Any = qtn.Circuit(circuit.num_qubits, dtype=precision)
    for op in decompose_to_2q(circuit):
        matrix = np.asarray(gate_matrix(op), dtype=dtype)
        qc.apply_gate_raw(matrix, where=op.qubits)
    return qc


class TensorNetworkEngine(BaseAdapter):
    """Simulador de redes tensoriales (``quimb`` + ``cotengra``) en CPU: MPS y contracción."""

    name = "tn"
    requires = ("quimb", "cotengra")
    max_qubits = TN_MAX_QUBITS

    def __init__(
        self,
        *,
        memory_limit_bytes: int | None = None,
        max_bond: int | None = None,
        cutoff: float = 1e-12,
        optimizer: str = "auto",
    ) -> None:
        super().__init__(memory_limit_bytes=memory_limit_bytes)
        if max_bond is not None and (isinstance(max_bond, bool) or max_bond < 1):
            raise ValueError(f"max_bond debe ser entero >= 1 o None; recibido {max_bond!r}")
        if not math.isfinite(cutoff) or cutoff < 0.0:
            raise ValueError(f"cutoff debe ser finito y >= 0; recibido {cutoff!r}")
        if optimizer not in CONTRACT_OPTIMIZERS:
            raise ValueError(
                f"optimizer no admitido: {optimizer!r}; válidos: {CONTRACT_OPTIMIZERS}"
            )
        self.max_bond = max_bond
        self.cutoff = cutoff
        self.optimizer = optimizer
        self._last_mps_report: MPSTruncationReport | None = None

    @property
    def last_mps_report(self) -> MPSTruncationReport | None:
        """Informe de fidelidad y truncamiento de la última ejecución MPS (o ``None``)."""
        return self._last_mps_report

    def _capability(self, env: Environment) -> Capability:
        return Capability(
            methods=frozenset({"mps", "tn-contract"}),
            precisions=frozenset({"complex64", "complex128"}),
            max_qubits_hint=TN_MAX_QUBITS,
        )

    def _memory_bytes(self, num_qubits: int, opts: EngineOptions) -> int:
        # run() materializa la distribución completa (2ⁿ): coste medido en #13 sin max_bond.
        # Con max_bond se suma además el MPS truncado.
        dense = measured_dense_bytes(self.name, num_qubits, opts)
        if opts.method == "mps" and self.max_bond is not None:
            itemsize = 8 if opts.precision == "complex64" else 16
            return num_qubits * 2 * (self.max_bond**2) * itemsize + dense
        return dense

    def mps_simulate(
        self, circuit: Circuit, precision: Precision = "complex128"
    ) -> tuple[NDArray[np.complexfloating], MPSTruncationReport]:
        """Simula ``circuit`` como MPS con ``max_bond`` y ``cutoff``; devuelve vector e informe."""
        check_terminal_measurements(self.name, circuit)
        qtn, _ = _import_tn()
        dtype = _DTYPE[precision]
        psi: Any = qtn.MPS_computational_state("0" * circuit.num_qubits, dtype=precision)
        for op in decompose_to_2q(circuit):
            matrix = np.asarray(gate_matrix(op), dtype=dtype)
            if len(op.qubits) == 1:
                psi.gate_(matrix, where=op.qubits, contract=True)
            else:
                psi.gate_(
                    matrix,
                    where=op.qubits,
                    contract="swap+split",
                    max_bond=self.max_bond,
                    cutoff=self.cutoff,
                    renorm=False,
                )
        norm_sq = float(abs(psi.norm()) ** 2)
        fidelity = min(1.0, max(0.0, norm_sq))
        report = MPSTruncationReport(
            estimated_fidelity=fidelity,
            truncation_error=max(0.0, 1.0 - fidelity),
            max_bond_reached=int(psi.max_bond()) if circuit.num_qubits > 1 else 1,
            max_bond_limit=self.max_bond,
            cutoff=self.cutoff,
        )
        self._last_mps_report = report
        amplitudes = np.asarray(psi.to_dense(), dtype=dtype).reshape(-1)
        return amplitudes, report

    def contraction_cost(
        self,
        circuit: Circuit,
        *,
        bitstring: str | None = None,
        precision: Precision = "complex128",
    ) -> ContractionCostEstimate:
        """Estima FLOPs y tamaño máximo de tensor con ``cotengra`` sin ejecutar contracción."""
        if not self.available():
            raise EngineUnavailableError(self.name, "no instalado: falta quimb o cotengra")
        check_terminal_measurements(self.name, circuit)
        qtn, ctg = _import_tn()
        qc = _build_quimb_circuit(qtn, circuit, precision)
        opt = _resolve_optimizer(ctg, self.optimizer)
        target = "0" * circuit.num_qubits if bitstring is None else bitstring
        if len(target) != circuit.num_qubits or set(target) - {"0", "1"}:
            raise ValueError(f"bitstring debe tener {circuit.num_qubits} bits: {target!r}")
        rehearsal: Any = qc.amplitude_rehearse(target, optimize=opt)
        log10_flops = float(rehearsal["C"])
        log2_width = float(rehearsal["W"])
        return ContractionCostEstimate(
            optimizer=self.optimizer,
            log10_flops=log10_flops,
            log2_max_tensor_size=log2_width,
            estimated_flops=10.0**log10_flops,
            max_tensor_elements=2.0**log2_width,
        )

    def amplitude(
        self, circuit: Circuit, bitstring: str, precision: Precision = "complex128"
    ) -> complex:
        """Amplitud individual ``⟨bitstring|ψ⟩`` por contracción con ``cotengra`` (big-endian)."""
        if not self.available():
            raise EngineUnavailableError(self.name, "no instalado: falta quimb o cotengra")
        if len(bitstring) != circuit.num_qubits or set(bitstring) - {"0", "1"}:
            raise ValueError(f"bitstring debe tener {circuit.num_qubits} bits: {bitstring!r}")
        check_terminal_measurements(self.name, circuit)
        qtn, ctg = _import_tn()
        qc = _build_quimb_circuit(qtn, circuit, precision)
        opt = _resolve_optimizer(ctg, self.optimizer)
        return complex(qc.amplitude(bitstring, optimize=opt))

    def _contract_statevector(
        self, circuit: Circuit, precision: Precision
    ) -> NDArray[np.complexfloating]:
        qtn, ctg = _import_tn()
        qc = _build_quimb_circuit(qtn, circuit, precision)
        opt = _resolve_optimizer(ctg, self.optimizer)
        return np.asarray(qc.to_dense(optimize=opt), dtype=_DTYPE[precision]).reshape(-1)

    def _execute(self, circuit: CircuitProtocol, opts: EngineOptions, seed: int) -> EngineOutput:
        if not isinstance(circuit, Circuit):
            raise UnsupportedCircuitError(self.name, "solo admite circuitos de umbral.engines.ir")
        check_terminal_measurements(self.name, circuit)
        if opts.method == "mps":
            amplitudes, _ = self.mps_simulate(circuit, opts.precision)
            return output_from_amplitudes(circuit, amplitudes, opts.shots, seed)
        self._last_mps_report = None
        amplitudes = self._contract_statevector(circuit, opts.precision)
        return output_from_amplitudes(circuit, amplitudes, opts.shots, seed)
