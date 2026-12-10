"""Estimación del tiempo de QPU de un job antes de enviarlo (#98, UMBRAL-0012).

Fórmula de IBM sin mitigación avanzada ([Estimate job run time], consultada el 2026-12-10,
clase ``published``)::

    tiempo ≈ sobrecoste por sub-job + (rep_delay + duración del circuito) · ejecuciones

con unos 2 s de sobrecoste por sub-job, ``rep_delay`` de 250 µs en la mayoría de backends y una
duración típica de circuito de 50 a 100 µs. Ejecuciones = circuitos · shots. Con los valores por
defecto de este módulo (250 µs + 100 µs, el extremo alto del rango típico) da exactamente la
fórmula rápida de IBM, ``2 + 0,00035 · ejecuciones``.

La estimación se calcula en microsegundos enteros y el presupuesto se redondea al microsegundo,
para que los bordes (p. ej. exactamente 30 s) sean exactos. Es de clase ``estimated``: no usa
red ni datos del backend, y no cubre jobs que IBM parta en varios sub-jobs (cada uno añadiría
unos 2 s).

[Estimate job run time]: https://quantum.cloud.ibm.com/docs/en/guides/estimate-job-run-time
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Final

from umbral.core.contracts import JSONValue
from umbral.core.hardware import AccountCheck, ExecutionLimits, PlanNotAllowedError, QuotaError
from umbral.hardware.limits import MIN_REMAINING_SECONDS

__all__ = [
    "DEFAULT_REP_DELAY_US",
    "ESTIMATE_METHOD",
    "JOB_OVERHEAD_US",
    "TYPICAL_CIRCUIT_LENGTH_US",
    "CostEstimate",
    "check_estimate",
    "estimate_job",
]

ESTIMATE_METHOD: Final = "ibm-estimate-job-run-time"
"""Identificador del método, que se guarda en el registro."""

JOB_OVERHEAD_US: Final = 2_000_000
"""Sobrecoste fijo por sub-job: unos 2 s (carga del payload en la electrónica de control)."""

DEFAULT_REP_DELAY_US: Final = 250
"""``rep_delay`` por defecto de la mayoría de backends de IBM: 250 µs por ejecución."""

TYPICAL_CIRCUIT_LENGTH_US: Final = 100
"""Duración de circuito supuesta: extremo alto del rango típico de IBM (50 a 100 µs)."""

_US_PER_S: Final = 1_000_000


@dataclass(frozen=True, slots=True)
class CostEstimate:
    """Tiempo de QPU estimado de un job. ``total_us`` es exacto (microsegundos enteros)."""

    circuits: int
    shots: int
    overhead_us: int
    per_execution_us: int

    def __post_init__(self) -> None:
        if self.circuits < 1 or self.shots < 1:
            raise ValueError("CostEstimate necesita al menos un circuito y un shot")
        if self.overhead_us < 0 or self.per_execution_us < 0:
            raise ValueError("CostEstimate no admite tiempos negativos")

    @property
    def executions(self) -> int:
        """Circuitos · shots: lo que IBM llama ejecuciones."""
        return self.circuits * self.shots

    @property
    def total_us(self) -> int:
        return self.overhead_us + self.per_execution_us * self.executions

    @property
    def seconds(self) -> float:
        return self.total_us / _US_PER_S

    def fits(self, seconds: float) -> bool:
        """``True`` si la estimación no supera ``seconds``.

        Compara en microsegundos enteros: ``seconds`` se redondea al microsegundo para que un
        resto de coma flotante (p. ej. ``62.1792 - 60``) no decida un borde exacto.
        """
        return self.total_us <= round(seconds * _US_PER_S)

    def to_dict(self) -> dict[str, JSONValue]:
        """Forma de ``cost_estimate`` en ``hardware_run.v2``."""
        return {
            "method": ESTIMATE_METHOD,
            "circuits": self.circuits,
            "shots": self.shots,
            "executions": self.executions,
            "overhead_us": self.overhead_us,
            "per_execution_us": self.per_execution_us,
            "seconds": self.seconds,
        }


def estimate_job(
    circuits: int,
    shots: int,
    *,
    rep_delay_us: int = DEFAULT_REP_DELAY_US,
    circuit_length_us: int = TYPICAL_CIRCUIT_LENGTH_US,
) -> CostEstimate:
    """Estimación del tiempo de QPU de un job con ``circuits`` circuitos de ``shots`` shots.

    ``circuit_length_us`` es la duración del circuito más largo del lote si se conoce (cota
    superior por circuito); si no, la típica de IBM. Sin red.

    Raises:
        ValueError: argumentos no positivos o tiempos negativos.
    """
    if rep_delay_us < 0 or circuit_length_us < 0:
        raise ValueError("rep_delay_us y circuit_length_us no pueden ser negativos")
    return CostEstimate(
        circuits=circuits,
        shots=shots,
        overhead_us=JOB_OVERHEAD_US,
        per_execution_us=rep_delay_us + circuit_length_us,
    )


def check_estimate(
    account: AccountCheck | None, limits: ExecutionLimits, estimate: CostEstimate
) -> None:
    """Barrera de coste estimado, antes de crear ningún Sampler.

    - Las ejecuciones del job no pueden superar ``limits.max_executions`` si está fijado (#97).
    - La estimación no puede superar el tope de tiempo del job (``max_execution_time_s``).
    - Con cuenta verificada, debe caber en la cuota restante menos la reserva
      (:data:`~umbral.hardware.limits.MIN_REMAINING_SECONDS`).

    Raises:
        PlanNotAllowedError: el job supera el tope de ejecuciones o la estimación supera el tope
            de tiempo por job (código de salida 4).
        QuotaError: la estimación no cabe en la cuota restante menos la reserva (código 4).
    """
    provider = "umbral" if account is None else account.provider
    if limits.max_executions is not None and estimate.executions > limits.max_executions:
        raise PlanNotAllowedError(
            provider,
            f"el job tiene {estimate.executions} ejecuciones ({estimate.circuits} circuitos · "
            f"{estimate.shots} shots) y supera el tope de {limits.max_executions} por job",
        )
    if not estimate.fits(limits.max_execution_time_s):
        raise PlanNotAllowedError(
            provider,
            f"el job estimado ({estimate.seconds:.2f} s para {estimate.executions} ejecuciones) "
            f"supera el tope de {limits.max_execution_time_s} s por job",
        )
    if account is None:
        return
    available = account.usage_remaining_seconds - MIN_REMAINING_SECONDS
    if not estimate.fits(available):
        raise QuotaError(
            provider,
            f"el job estimado ({estimate.seconds:.2f} s) no cabe en la cuota restante "
            f"({account.usage_remaining_seconds:.0f} s) menos la reserva de "
            f"{MIN_REMAINING_SECONDS} s",
        )
