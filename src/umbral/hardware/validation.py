"""Validación de cuentas medidas en hardware frente a la referencia ideal (#87).

Métricas (todas sobre la distribución empírica ``p̂`` de las cuentas y la ideal ``q``):

- distancia de variación total ``TVD = ½ Σ |p̂ - q|``;
- fidelidad de Hellinger (clásica) ``F = (Σ √(p̂·q))²``;
- ``P(ideal)``: fracción de disparos en los resultados de probabilidad ideal no nula, con
  intervalo de Wilson al 95 % (Wilson, 1927, doi:10.1080/01621459.1927.10502953).

Criterio del veredicto GHZ (documentado en METHODOLOGY §2 y en el informe):

- ``pass`` si el límite inferior del intervalo de ``P(0…0 o 1…1)`` supera 0.5: más de la mitad
  de los disparos cae en los resultados ideales con 95 % de confianza. 0.5 es el valor de una
  distribución uniforme para n = 2 y está por encima de ella para n > 2 (2/2ⁿ);
- ``fail`` si el límite superior no llega a 0.5;
- ``inconclusive`` en otro caso (pocos disparos para decidir).

Un ``pass`` no certifica entrelazamiento: solo mide poblaciones, no coherencias.
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from dataclasses import dataclass
from types import MappingProxyType
from typing import Final

from umbral.core.contracts import JSONValue, Verdict, VerdictStatus

__all__ = [
    "GHZ_THRESHOLD",
    "Z_95",
    "HardwareValidation",
    "hellinger_fidelity",
    "total_variation",
    "validate_ghz",
    "wilson_interval",
]

Z_95: Final = 1.959963984540054
"""Cuantil 0.975 de la normal estándar."""

GHZ_THRESHOLD: Final = 0.5

GHZ_CRITERION: Final = (
    "P(0…0 o 1…1) con intervalo de Wilson al 95 %: pass si el límite inferior > 0.5, "
    "fail si el límite superior ≤ 0.5, inconclusive en otro caso. Solo poblaciones: no "
    "certifica entrelazamiento."
)


def _empirical(counts: Mapping[str, int]) -> dict[str, float]:
    shots = sum(counts.values())
    if shots <= 0:
        raise ValueError("cuentas vacías: no hay disparos que validar")
    return {k: v / shots for k, v in counts.items()}


def _check_widths(counts: Mapping[str, int], reference: Mapping[str, float]) -> None:
    widths = {len(k) for k in (*counts, *reference)}
    if len(widths) != 1:
        raise ValueError("cuentas y referencia con cadenas de bits de distinto ancho")


def total_variation(counts: Mapping[str, int], reference: Mapping[str, float]) -> float:
    _check_widths(counts, reference)
    empirical = _empirical(counts)
    keys = set(empirical) | set(reference)
    return 0.5 * math.fsum(abs(empirical.get(k, 0.0) - reference.get(k, 0.0)) for k in keys)


def hellinger_fidelity(counts: Mapping[str, int], reference: Mapping[str, float]) -> float:
    _check_widths(counts, reference)
    empirical = _empirical(counts)
    overlap = math.fsum(math.sqrt(p * reference.get(k, 0.0)) for k, p in empirical.items())
    return min(overlap * overlap, 1.0)


def wilson_interval(successes: int, trials: int, z: float = Z_95) -> tuple[float, float]:
    """Intervalo de Wilson para una proporción binomial."""
    if trials <= 0 or not 0 <= successes <= trials:
        raise ValueError("wilson_interval necesita 0 <= successes <= trials y trials > 0")
    p = successes / trials
    denom = 1 + z * z / trials
    centre = (p + z * z / (2 * trials)) / denom
    half = z * math.sqrt(p * (1 - p) / trials + z * z / (4 * trials * trials)) / denom
    low = 0.0 if successes == 0 else max(0.0, centre - half)
    high = 1.0 if successes == trials else min(1.0, centre + half)
    return low, high


@dataclass(frozen=True, slots=True)
class HardwareValidation:
    """Resultado de validar cuentas de hardware. Se serializa en ``hardware_run.validation``."""

    criterion: str
    metrics: Mapping[str, float]
    verdict: Verdict

    def __post_init__(self) -> None:
        object.__setattr__(self, "metrics", MappingProxyType(dict(self.metrics)))

    def to_dict(self) -> dict[str, JSONValue]:
        return {
            "criterion": self.criterion,
            "metrics": {k: float(v) for k, v in sorted(self.metrics.items())},
            "verdict": {
                "status": self.verdict.status,
                "detail": self.verdict.detail,
                "max_error": self.verdict.max_error,
            },
        }


def validate_ghz(counts: Mapping[str, int], reference: Mapping[str, float]) -> HardwareValidation:
    """Valida cuentas de un GHZ de n qubits (n = ancho de las claves) frente a su referencia."""
    _check_widths(counts, reference)
    n = len(next(iter(reference)))
    ideal = {"0" * n, "1" * n}
    if {k for k, v in reference.items() if v > 0} != ideal:
        raise ValueError("la referencia no es la de un GHZ: se esperaba soporte {0…0, 1…1}")
    shots = sum(counts.values())
    hits = sum(v for k, v in counts.items() if k in ideal)
    low, high = wilson_interval(hits, shots)
    tvd = total_variation(counts, reference)
    metrics = {
        "shots": float(shots),
        "p_ideal": hits / shots,
        "p_ideal_ci95_low": low,
        "p_ideal_ci95_high": high,
        "uniform_baseline": 2 / 2**n,
        "tvd": tvd,
        "hellinger_fidelity": hellinger_fidelity(counts, reference),
    }
    summary = f"P(ideal) = {hits / shots:.3f}, IC95 [{low:.3f}, {high:.3f}]"
    status: VerdictStatus
    if low > GHZ_THRESHOLD:
        status, detail = "pass", f"{summary} > 0.5"
    elif high <= GHZ_THRESHOLD:
        status, detail = "fail", f"{summary} ≤ 0.5"
    else:
        status, detail = "inconclusive", f"{summary} contiene 0.5"
    return HardwareValidation(GHZ_CRITERION, metrics, Verdict(status, detail, tvd))
