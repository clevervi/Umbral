"""Estadística de benchmarks y métricas de circuito (#44, METHODOLOGY §3).

Calcula mediana, cuartiles, rango intercuartílico (IQR), intervalo de confianza bootstrap por
percentiles (determinista por semilla, solo biblioteca estándar), métricas estructurales de un
circuito de la IR y fidelidad clásica (Bhattacharyya) entre distribuciones.
"""

from __future__ import annotations

import math
import random
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Final

from umbral.core.contracts import EngineOutput
from umbral.engines.ir import Circuit

__all__ = [
    "DEFAULT_BOOTSTRAP_RESAMPLES",
    "DEFAULT_CONFIDENCE",
    "CircuitMetrics",
    "MetricSummary",
    "circuit_metrics",
    "distribution_fidelity",
    "percentile",
    "summarize_samples",
]

DEFAULT_CONFIDENCE: Final = 0.95
DEFAULT_BOOTSTRAP_RESAMPLES: Final = 1000


@dataclass(frozen=True, slots=True)
class MetricSummary:
    """Resumen robusto de una serie de mediciones (METHODOLOGY §1 y §3)."""

    count: int
    minimum: float
    maximum: float
    mean: float
    median: float
    q1: float
    q3: float
    iqr: float
    ci_low: float
    ci_high: float
    confidence: float

    def to_flat_dict(self, prefix: str) -> dict[str, float]:
        """Aplana el resumen a floats compatibles con ``Result.summary`` (``result.v1``)."""
        pct = round(self.confidence * 100)
        return {
            f"{prefix}_mean": self.mean,
            f"{prefix}_median": self.median,
            f"{prefix}_min": self.minimum,
            f"{prefix}_max": self.maximum,
            f"{prefix}_q1": self.q1,
            f"{prefix}_q3": self.q3,
            f"{prefix}_iqr": self.iqr,
            f"{prefix}_ci{pct}_low": self.ci_low,
            f"{prefix}_ci{pct}_high": self.ci_high,
        }


@dataclass(frozen=True, slots=True)
class CircuitMetrics:
    """Métricas estructurales de un circuito de la IR."""

    num_qubits: int
    num_clbits: int
    depth: int
    total_gates: int
    one_qubit_gates: int
    two_qubit_gates: int
    multi_qubit_gates: int
    is_clifford: bool
    gate_counts: Mapping[str, int]

    def to_numeric_dict(self) -> dict[str, float]:
        """Subconjunto numérico serializable en ``Result.metrics`` / ``Result.summary``."""
        return {
            "num_qubits": float(self.num_qubits),
            "depth": float(self.depth),
            "total_gates": float(self.total_gates),
            "one_qubit_gates": float(self.one_qubit_gates),
            "two_qubit_gates": float(self.two_qubit_gates),
            "multi_qubit_gates": float(self.multi_qubit_gates),
        }


def percentile(ordered: Sequence[float], q: float) -> float:
    """Percentil con interpolación lineal sobre una secuencia ya ordenada (``0 <= q <= 1``)."""
    if not ordered:
        raise ValueError("se necesita al menos una muestra")
    if not 0.0 <= q <= 1.0:
        raise ValueError(f"cuantil fuera de [0, 1]: {q}")
    n = len(ordered)
    if n == 1:
        return float(ordered[0])
    pos = q * (n - 1)
    lo = math.floor(pos)
    hi = math.ceil(pos)
    if lo == hi:
        return float(ordered[lo])
    weight = pos - lo
    return float(ordered[lo] * (1.0 - weight) + ordered[hi] * weight)


def summarize_samples(
    samples: Sequence[float],
    *,
    confidence: float = DEFAULT_CONFIDENCE,
    resamples: int = DEFAULT_BOOTSTRAP_RESAMPLES,
    seed: int = 0,
) -> MetricSummary:
    """Calcula mediana, IQR e intervalo de confianza bootstrap determinista para la mediana."""
    if not samples:
        raise ValueError("samples no puede estar vacío")
    if not 0.0 < confidence < 1.0:
        raise ValueError(f"confidence debe estar en (0, 1); recibido {confidence}")
    if isinstance(resamples, bool) or resamples < 1:
        raise ValueError(f"resamples debe ser entero >= 1; recibido {resamples!r}")
    values = [float(x) for x in samples]
    if any(not math.isfinite(x) for x in values):
        raise ValueError("samples contiene valores no finitos")

    ordered = sorted(values)
    n = len(ordered)
    q1 = percentile(ordered, 0.25)
    med = percentile(ordered, 0.5)
    q3 = percentile(ordered, 0.75)

    if n == 1:
        ci_low = ci_high = med
    else:
        rng = random.Random(seed)  # noqa: S311 - remuestreo bootstrap reproducible
        boot_medians = sorted(
            percentile(sorted(rng.choices(values, k=n)), 0.5) for _ in range(resamples)
        )
        alpha = (1.0 - confidence) / 2.0
        ci_low = percentile(boot_medians, alpha)
        ci_high = percentile(boot_medians, 1.0 - alpha)

    return MetricSummary(
        count=n,
        minimum=ordered[0],
        maximum=ordered[-1],
        mean=math.fsum(ordered) / n,
        median=med,
        q1=q1,
        q3=q3,
        iqr=q3 - q1,
        ci_low=ci_low,
        ci_high=ci_high,
        confidence=confidence,
    )


def circuit_metrics(circuit: Circuit) -> CircuitMetrics:
    """Extrae tamaño, profundidad y recuento de puertas por aridad de un circuito IR."""
    one_q = sum(1 for op in circuit.operations if len(op.qubits) == 1)
    two_q = sum(1 for op in circuit.operations if len(op.qubits) == 2)
    multi_q = sum(1 for op in circuit.operations if len(op.qubits) >= 3)
    return CircuitMetrics(
        num_qubits=circuit.num_qubits,
        num_clbits=circuit.num_clbits,
        depth=circuit.depth(),
        total_gates=len(circuit.operations),
        one_qubit_gates=one_q,
        two_qubit_gates=two_q,
        multi_qubit_gates=multi_q,
        is_clifford=circuit.is_clifford,
        gate_counts=dict(sorted(circuit.count_ops().items())),
    )


def _as_probabilities(output: EngineOutput) -> Mapping[str, float]:
    if output.probabilities is not None:
        return output.probabilities
    if output.counts is None:  # pragma: no cover - invariante de EngineOutput
        raise ValueError("EngineOutput sin probabilities ni counts")
    total = sum(output.counts.values())
    if total < 1:
        raise ValueError("counts sin disparos")
    return {k: v / total for k, v in output.counts.items()}


def distribution_fidelity(measured: EngineOutput, reference: EngineOutput) -> float:
    """Fidelidad clásica (Bhattacharyya) ``(∑ √(p_i · q_i))²`` en ``[0, 1]``."""
    p = _as_probabilities(measured)
    q = _as_probabilities(reference)
    overlap = math.fsum(math.sqrt(max(0.0, p[k]) * max(0.0, q[k])) for k in set(p) & set(q))
    return min(1.0, max(0.0, overlap * overlap))
