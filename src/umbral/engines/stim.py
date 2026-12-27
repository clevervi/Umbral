"""Adaptador Stim (#34, extra ``stim``): circuitos estabilizadores (Clifford) y muestreo QEC.

Stim (Gidney, 2021; Aaronson y Gottesman, 2004) simula circuitos Clifford en tiempo polinómico
mediante tableaux de estabilizadores:

- **Solo Clifford** (``clifford_only=True``, método ``stabilizer``): cualquier puerta no Clifford
  se rechaza con :class:`~umbral.engines.base.UnsupportedCircuitError` antes de invocar a Stim.
- **Con ``shots``**: traduce la IR (incluidas medidas intermedias y ``Reset``) a ``stim.Circuit``
  y muestrea con ``compile_sampler(seed=seed)`` en tiempo y memoria polinómicos (escala a cientos
  de qubits). Las cadenas de bits devueltas son **big-endian** (carácter 0 = bit clásico 0 o
  qubit 0).
- **Sin ``shots``** (probabilidades exactas, hasta :data:`STIM_EXACT_MAX_QUBITS` qubits, requerido
  por la suite de conformidad #31): usa ``stim.TableauSimulator.state_vector(endian="big")`` y
  proyecta el soporte del estado estabilizador a probabilidades exactas ``1 / 2^k`` en ``float64``.
- **Muestreo de detectores para M4 (#42)**: :func:`sample_detectors` y
  :meth:`StimEngine.sample_detectors` exponen ``compile_detector_sampler(seed=seed)`` sobre
  circuitos Stim anotados con ``DETECTOR`` y ``OBSERVABLE_INCLUDE``, sin decodificación (la
  decodificación con PyMatching vive en #42).

``stim`` se importa de forma perezosa solo al ejecutar.
"""

from __future__ import annotations

import importlib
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
    ResourceEstimate,
)
from umbral.core.contracts import Circuit as CircuitProtocol
from umbral.engines.base import BaseAdapter, EngineUnavailableError, UnsupportedCircuitError
from umbral.engines.ir import GATES, Barrier, Circuit, Delay, Measure, Operation, Reset
from umbral.engines.memory import measured_dense_bytes
from umbral.engines.statevector import check_terminal_measurements, output_from_probabilities

__all__ = [
    "STIM_EXACT_MAX_QUBITS",
    "STIM_GATES",
    "DetectorSample",
    "StimEngine",
    "sample_detectors",
    "to_stim_circuit",
]

STIM_EXACT_MAX_QUBITS: Final = 20
"""Límite de qubits para el cálculo exacto de probabilidades (``shots=None``; 2²⁰ estados)."""

STIM_GATES: Final[Mapping[str, str]] = {
    "id": "I",
    "x": "X",
    "y": "Y",
    "z": "Z",
    "h": "H",
    "s": "S",
    "sdg": "S_DAG",
    "sx": "SQRT_X",
    "cx": "CX",
    "cy": "CY",
    "cz": "CZ",
    "swap": "SWAP",
}
"""Puertas Clifford de la IR de UMBRAL -> mnemónico de Stim."""

_CLIFFORD: Final = frozenset(name for name, spec in GATES.items() if spec.clifford)


@dataclass(frozen=True, slots=True)
class DetectorSample:
    """Muestra reproducible de eventos de detección y observables lógicos (M4 / QEC)."""

    detection_events: NDArray[np.bool_]
    observable_flips: NDArray[np.bool_]
    num_detectors: int
    num_observables: int


def _import_stim() -> Any:
    try:
        return importlib.import_module("stim")
    except ImportError as exc:
        raise EngineUnavailableError(
            "stim", "no instalado: instala el extra 'stim' (umbral[stim])"
        ) from exc


def _check_clifford(engine: str, circuit: Circuit) -> None:
    if not circuit.is_clifford:
        bad = sorted({op.gate for op in circuit.operations} - _CLIFFORD)
        raise UnsupportedCircuitError(
            engine, f"Stim solo admite circuitos Clifford; puertas no Clifford: {bad}"
        )
    unknown = sorted({op.gate for op in circuit.operations} - set(STIM_GATES))
    if unknown:
        raise UnsupportedCircuitError(engine, f"puertas Clifford no traducidas a Stim: {unknown}")


def to_stim_circuit(
    circuit: Circuit, *, include_measurements: bool = True, measure_all_if_unmeasured: bool = False
) -> tuple[Any, dict[int, int]]:
    """Traduce un :class:`~umbral.engines.ir.Circuit` Clifford a ``stim.Circuit``.

    Devuelve ``(stim_circuit, clbit_to_record)``, donde ``clbit_to_record`` asigna a cada bit
    clásico el índice en el registro de medidas de Stim de la **última** instrucción
    :class:`Measure` que escribió en él.
    """
    _check_clifford("stim", circuit)
    stim = _import_stim()
    sc: Any = stim.Circuit()
    sc.append("I", list(range(circuit.num_qubits)))

    record_index = 0
    clbit_to_record: dict[int, int] = {}
    for ins in circuit.instructions:
        if isinstance(ins, Operation):
            sc.append(STIM_GATES[ins.gate], list(ins.qubits))
        elif isinstance(ins, Reset):
            sc.append("R", [ins.qubit])
        elif isinstance(ins, Barrier | Delay):
            continue
        elif include_measurements:
            sc.append("M", [ins.qubit])
            clbit_to_record[ins.clbit] = record_index
            record_index += 1

    if include_measurements and record_index == 0 and measure_all_if_unmeasured:
        sc.append("M", list(range(circuit.num_qubits)))
        clbit_to_record = {q: q for q in range(circuit.num_qubits)}

    return sc, clbit_to_record


def sample_detectors(stim_circuit: str | Any, *, shots: int, seed: int) -> DetectorSample:
    """Muestrea detectores y observables lógicos de un circuito Stim de forma reproducible.

    Pensado para experimentos QEC de M4 (#42); no ejecuta decodificación.
    """
    if isinstance(shots, bool) or shots < 1:
        raise ValueError("shots debe ser un entero >= 1")
    if isinstance(seed, bool) or not 0 <= seed < (1 << 64):
        raise ValueError(f"semilla fuera de [0, 2**64): {seed!r}")
    stim = _import_stim()
    circuit: Any = stim.Circuit(stim_circuit) if isinstance(stim_circuit, str) else stim_circuit
    sampler: Any = circuit.compile_detector_sampler(seed=seed)
    det_raw, obs_raw = sampler.sample(shots=shots, separate_observables=True)
    det = np.asarray(det_raw, dtype=np.bool_)
    obs = np.asarray(obs_raw, dtype=np.bool_)
    return DetectorSample(
        detection_events=det,
        observable_flips=obs,
        num_detectors=int(circuit.num_detectors),
        num_observables=int(circuit.num_observables),
    )


def _counts_from_samples(
    samples: NDArray[np.bool_], width: int, clbit_to_record: Mapping[int, int]
) -> dict[str, int]:
    shots = int(samples.shape[0])
    matrix: NDArray[np.bool_] = np.zeros((shots, width), dtype=np.bool_)
    for clbit, rec_idx in clbit_to_record.items():
        matrix[:, clbit] = samples[:, rec_idx]
    unique_rows, row_counts = np.unique(matrix, axis=0, return_counts=True)
    return {
        "".join("1" if bit else "0" for bit in row): int(count)
        for row, count in zip(unique_rows, row_counts, strict=True)
    }


def _exact_stabilizer_probabilities(circuit: Circuit) -> NDArray[np.float64]:
    stim = _import_stim()
    gate_circuit, _ = to_stim_circuit(circuit, include_measurements=False)
    sim: Any = stim.TableauSimulator()
    sim.do_circuit(gate_circuit)
    amps = np.asarray(sim.state_vector(endian="big"))
    raw_probs = np.abs(amps) ** 2
    # Todo estado estabilizador tiene probabilidades 0 o 1/2^k (Aaronson y Gottesman, 2004).
    # Proyectar el soporte evita el error ~1e-7 de float32 que devuelve TableauSimulator.
    threshold = 0.25 * (2.0 ** (-circuit.num_qubits))
    support = raw_probs > threshold
    support_size = int(support.sum())
    if support_size < 1 or (support_size & (support_size - 1)) != 0:
        raise RuntimeError(f"soporte estabilizador inesperado: {support_size}")
    return np.where(support, 1.0 / support_size, 0.0).astype(np.float64)


class StimEngine(BaseAdapter):
    """Adaptador Stim: estabilizadores Clifford en tiempo polinómico y muestreo QEC."""

    name = "stim"
    requires = ("stim",)
    max_qubits = None

    def _capability(self, env: Environment) -> Capability:
        return Capability(
            methods=frozenset({"stabilizer"}),
            precisions=frozenset({"complex128"}),
            clifford_only=True,
            supports_noise=True,
            max_qubits_hint=None,
        )

    def _memory_bytes(self, num_qubits: int, opts: EngineOptions) -> int:
        if opts.shots is None:
            # Probabilidades exactas (hasta STIM_EXACT_MAX_QUBITS): coste medido en #13.
            return measured_dense_bytes(self.name, num_qubits, opts)
        # Tableau de estabilizadores: O(n^2) bits + buffer de muestras (shots x n bytes).
        tableau_bytes = max(64, (num_qubits * num_qubits) // 2)
        sample_bytes = opts.shots * max(1, num_qubits)
        return tableau_bytes + sample_bytes

    def estimate(self, circuit: CircuitProtocol, opts: EngineOptions) -> ResourceEstimate:
        if opts.shots is None and circuit.num_qubits > STIM_EXACT_MAX_QUBITS:
            memory = self._memory_bytes(circuit.num_qubits, opts)
            return ResourceEstimate(
                memory,
                feasible=False,
                reason=(
                    f"probabilidades exactas en Stim limitadas a {STIM_EXACT_MAX_QUBITS} qubits "
                    f"(recibidos {circuit.num_qubits}); especifica shots para muestreo polinómico"
                ),
            )
        return super().estimate(circuit, opts)

    def _execute(self, circuit: CircuitProtocol, opts: EngineOptions, seed: int) -> EngineOutput:
        if not isinstance(circuit, Circuit):
            raise UnsupportedCircuitError(self.name, "solo admite circuitos de umbral.engines.ir")
        _check_clifford(self.name, circuit)
        if opts.shots is None:
            check_terminal_measurements(self.name, circuit)
            probs = _exact_stabilizer_probabilities(circuit)
            return output_from_probabilities(circuit, probs, None, seed)

        has_measures = any(isinstance(ins, Measure) for ins in circuit.instructions)
        stim_circuit, clbit_to_record = to_stim_circuit(
            circuit, include_measurements=True, measure_all_if_unmeasured=not has_measures
        )
        sampler: Any = stim_circuit.compile_sampler(seed=seed)
        samples = np.asarray(sampler.sample(shots=opts.shots), dtype=np.bool_)
        width = circuit.num_clbits if has_measures else circuit.num_qubits
        return EngineOutput(counts=_counts_from_samples(samples, width, clbit_to_record))

    def sample_detectors(self, stim_circuit: str | Any, *, shots: int, seed: int) -> DetectorSample:
        """Muestreo reproducible de detectores y observables para circuitos QEC (M4)."""
        if not self.available():
            raise EngineUnavailableError(self.name, "no disponible: falta stim")
        return sample_detectors(stim_circuit, shots=shots, seed=seed)
