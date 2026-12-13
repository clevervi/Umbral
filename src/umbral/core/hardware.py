"""Contratos de hardware cuántico físico (UMBRAL-0012).

Un procesador cuántico remoto (QPU) **no** es un motor de simulación: es asíncrono, consume una
cuota limitada, no es determinista por semilla y su resultado necesita prueba de procedencia. Por
eso no implementa :class:`umbral.core.contracts.EngineAdapter`, sino :class:`QPUProvider`, un
contrato independiente del proveedor (IBM es el primero, no el único).

Este módulo solo declara tipos, errores y la regla de evidencia; no importa ningún SDK. El
adaptador de cada proveedor vive en ``umbral.hardware`` e importa su SDK de forma perezosa.

Invariantes:

- Un :class:`BackendDescriptor` no puede describir un simulador: el constructor lo rechaza.
- Un job lleva uno o varios circuitos (un PUB por circuito, #96) que comparten backend, límites
  y etiquetas; :class:`ProviderResult` devuelve las cuentas de cada uno en el orden de envío.
- Las cuentas de :class:`ProviderResult` son big-endian (carácter 0 = bit clásico 0), como
  :class:`umbral.core.contracts.EngineOutput`.
- Un resultado solo es ``hardware_measured`` si :func:`assess_evidence` comprueba con datos del
  proveedor que se ejecutó en un procesador físico; si falta una prueba, es ``unverified``.
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from types import MappingProxyType
from typing import Final, Literal, Protocol, runtime_checkable

from umbral.core.contracts import Circuit, JSONValue

__all__ = [
    "ALLOWED_DD_SEQUENCES",
    "EVIDENCE_CHECKS",
    "FINAL_JOB_STATES",
    "AccountCheck",
    "AuthenticationError",
    "BackendDescriptor",
    "BackendSelectionError",
    "CompiledCircuit",
    "EvidenceAssessment",
    "ExecutionLimits",
    "HardwareError",
    "HardwareEvidenceClass",
    "JobHandle",
    "JobOptions",
    "JobSnapshot",
    "JobState",
    "NotConfiguredError",
    "PlanNotAllowedError",
    "ProviderError",
    "ProviderResult",
    "ProviderStatus",
    "QPUProvider",
    "QuotaError",
    "QuotaSnapshot",
    "RunStatus",
    "assess_evidence",
]

type ProviderStatus = Literal["not_configured", "configured", "unavailable"]
"""``not_configured``: faltan credenciales; ``unavailable``: falta el SDK (extra no instalado)."""

type JobState = Literal["queued", "running", "done", "error", "cancelled"]
"""Estado normalizado de un job remoto. Cada proveedor traduce sus estados a estos."""

type RunStatus = Literal["prepared", "submitted", "queued", "running", "done", "error", "cancelled"]
"""Estado de un registro ``hardware_run``: ``prepared`` y ``submitted`` son locales."""

type HardwareEvidenceClass = Literal["hardware_measured", "unverified"]

ALLOWED_DD_SEQUENCES: Final[tuple[str, ...]] = ("XX", "XpXm", "XY4")
"""Secuencias de desacoplamiento dinámico admitidas por el Sampler (#100)."""

FINAL_JOB_STATES: Final[frozenset[JobState]] = frozenset({"done", "error", "cancelled"})

EVIDENCE_CHECKS: Final[tuple[str, ...]] = (
    "plan_verified",
    "instance_matches",
    "job_done",
    "backend_matches",
    "backend_physical",
    "executed_timestamp",
    "qpu_usage_positive",
)
"""Comprobaciones que exige ``hardware_measured``, en el orden en que se informan."""


def _freeze[K, V](mapping: Mapping[K, V]) -> Mapping[K, V]:
    return MappingProxyType(dict(mapping))


# --------------------------------------------------------------------------------------------
# Errores
# --------------------------------------------------------------------------------------------


class HardwareError(RuntimeError):
    """Error de un proveedor de hardware. El mensaje identifica al proveedor y nunca contiene
    credenciales (los adaptadores las redactan antes de construir el error)."""

    exit_code: int = 5

    def __init__(self, provider: str, message: str) -> None:
        super().__init__(f"[{provider}] {message}")
        self.provider = provider


class NotConfiguredError(HardwareError):
    """Faltan credenciales: el adaptador existe, pero la ejecución física está pendiente."""

    exit_code = 3


class PlanNotAllowedError(HardwareError):
    """Barrera económica: la instancia no es de un plan permitido o no se pudo verificar."""

    exit_code = 4


class QuotaError(PlanNotAllowedError):
    """La cuota restante no alcanza o no se pudo leer."""


class AuthenticationError(HardwareError):
    """El proveedor rechazó la credencial."""


class BackendSelectionError(HardwareError):
    """No hay un backend físico que cumpla la petición."""


class ProviderError(HardwareError):
    """Fallo del proveedor o de su SDK (red, API, job inexistente)."""


# --------------------------------------------------------------------------------------------
# Valores
# --------------------------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class AccountCheck:
    """Cuenta verificada por la barrera económica. ``instance_fingerprint`` sustituye al
    identificador de la instancia, que no se publica. ``usage_remaining_seconds`` es la cuota
    en el momento de la verificación, antes de enviar ningún job."""

    provider: str
    plan: str
    pricing_type: str
    region: str
    instance_fingerprint: str
    usage_remaining_seconds: float
    usage_limit_seconds: float | None = None

    def __post_init__(self) -> None:
        if not self.instance_fingerprint:
            raise ValueError("AccountCheck necesita instance_fingerprint")
        if self.usage_remaining_seconds < 0:
            raise ValueError("usage_remaining_seconds no puede ser negativo")


@dataclass(frozen=True, slots=True)
class QuotaSnapshot:
    """Lectura puntual de la cuota del proveedor (p. ej. tras completar un job, #103)."""

    usage_remaining_seconds: float
    usage_limit_seconds: float | None = None
    usage_consumed_seconds: float | None = None
    usage_limit_reached: bool | None = None

    def __post_init__(self) -> None:
        if not math.isfinite(self.usage_remaining_seconds) or self.usage_remaining_seconds < 0:
            raise ValueError("usage_remaining_seconds debe ser finito y >= 0")
        if self.usage_limit_seconds is not None and (
            not math.isfinite(self.usage_limit_seconds) or self.usage_limit_seconds < 0
        ):
            raise ValueError("usage_limit_seconds debe ser finito y >= 0")
        if self.usage_consumed_seconds is not None and (
            not math.isfinite(self.usage_consumed_seconds) or self.usage_consumed_seconds < 0
        ):
            raise ValueError("usage_consumed_seconds debe ser finito y >= 0")


@dataclass(frozen=True, slots=True)
class BackendDescriptor:
    """Procesador físico tal como lo describe su proveedor. Nunca un simulador."""

    provider: str
    name: str
    num_qubits: int
    version: str | None = None
    processor_type: str | None = None
    pending_jobs: int | None = None
    simulator: bool = False
    rep_delay_range: tuple[float, float] | None = None

    def __post_init__(self) -> None:
        if not self.name:
            raise ValueError("BackendDescriptor necesita name")
        if self.simulator:
            raise ValueError(f"{self.name} es un simulador, no un procesador físico")
        if self.num_qubits < 1:
            raise ValueError("BackendDescriptor.num_qubits debe ser >= 1")
        if self.rep_delay_range is not None:
            low, high = self.rep_delay_range
            if not math.isfinite(low) or not math.isfinite(high) or low < 0.0 or high < low:
                raise ValueError(
                    "BackendDescriptor.rep_delay_range debe ser (min, max) con 0 <= min <= max"
                )


@dataclass(frozen=True, slots=True)
class ExecutionLimits:
    """Límites de un job completo: shots por circuito, tiempo máximo de QPU del job, tamaño de
    cada circuito, número de circuitos (PUB) del job y, si se fija, ejecuciones (PUB · shots)
    del job."""

    shots: int
    max_execution_time_s: int
    max_qubits: int
    max_circuits: int = 1
    max_executions: int | None = None

    def __post_init__(self) -> None:
        if self.shots < 1:
            raise ValueError("ExecutionLimits.shots debe ser >= 1")
        if self.max_execution_time_s < 1:
            raise ValueError("ExecutionLimits.max_execution_time_s debe ser >= 1")
        if self.max_qubits < 1:
            raise ValueError("ExecutionLimits.max_qubits debe ser >= 1")
        if self.max_circuits < 1:
            raise ValueError("ExecutionLimits.max_circuits debe ser >= 1")
        if self.max_executions is not None and self.max_executions < 1:
            raise ValueError("ExecutionLimits.max_executions debe ser >= 1")


@dataclass(frozen=True, slots=True)
class JobOptions:
    """Opciones de ejecución por job para el Sampler (#100).

    Por defecto desactiva el desacoplamiento dinámico y el twirling y deja ``rep_delay`` al valor
    del proveedor (comportamiento anterior a #100). No incluye ZNE, PEA ni PEC (son del Estimator).
    """

    dynamical_decoupling: bool = False
    dd_sequence: str | None = None
    twirling_gates: bool = False
    twirling_measure: bool = False
    rep_delay: float | None = None

    def __post_init__(self) -> None:
        if self.dd_sequence is not None:
            if not self.dynamical_decoupling:
                raise ValueError("dd_sequence exige dynamical_decoupling=True")
            if self.dd_sequence not in ALLOWED_DD_SEQUENCES:
                raise ValueError(
                    f"dd_sequence {self.dd_sequence!r} no admitida; valores: {ALLOWED_DD_SEQUENCES}"
                )
        if self.rep_delay is not None and (
            isinstance(self.rep_delay, bool)
            or not math.isfinite(self.rep_delay)
            or self.rep_delay < 0.0
        ):
            raise ValueError("rep_delay debe ser finito y >= 0 (en segundos)")

    def to_dict(self) -> dict[str, JSONValue]:
        """Representación JSON para ``execution.options`` del registro."""
        data: dict[str, JSONValue] = {
            "dynamical_decoupling": self.dynamical_decoupling,
            "twirling": self.twirling_gates or self.twirling_measure,
            "twirling_enable_gates": self.twirling_gates,
            "twirling_enable_measure": self.twirling_measure,
            "rep_delay": self.rep_delay,
        }
        if self.dd_sequence is not None:
            data["dd_sequence"] = self.dd_sequence
        return data


@dataclass(frozen=True, slots=True)
class CompiledCircuit:
    """Circuito transpilado para un backend concreto.

    ``layout[i]`` es el qubit físico que ocupa el qubit lógico ``i`` al medir (tras el
    enrutado); ``initial_layout[i]``, el que ocupa al empezar (vacío si el proveedor no lo
    informa). ``payload`` es el objeto nativo del SDK que se envía; no se serializa ni se
    compara.
    """

    backend: str
    num_qubits: int
    num_clbits: int
    original_qasm3: str
    transpiled_qasm3: str
    layout: tuple[int, ...]
    depth: int
    ops: Mapping[str, int]
    initial_layout: tuple[int, ...] = ()
    payload: object = field(default=None, compare=False, repr=False)

    def __post_init__(self) -> None:
        if len(self.layout) != self.num_qubits:
            raise ValueError("CompiledCircuit.layout debe tener un qubit físico por qubit lógico")
        if self.initial_layout and len(self.initial_layout) != self.num_qubits:
            raise ValueError(
                "CompiledCircuit.initial_layout debe tener un qubit físico por qubit lógico"
            )
        if self.num_clbits < 1:
            raise ValueError("un circuito para QPU necesita al menos una medida")
        object.__setattr__(self, "ops", _freeze(self.ops))
        object.__setattr__(self, "layout", tuple(self.layout))
        object.__setattr__(self, "initial_layout", tuple(self.initial_layout))


@dataclass(frozen=True, slots=True)
class JobHandle:
    """Job aceptado por el proveedor. Se persiste antes de esperar su resultado."""

    provider: str
    job_id: str
    backend: str
    submitted_at: str

    def __post_init__(self) -> None:
        if not self.job_id:
            raise ValueError("JobHandle necesita job_id")


@dataclass(frozen=True, slots=True)
class JobSnapshot:
    """Estado de un job en un instante. ``provider_status`` es el valor literal del proveedor."""

    job_id: str
    state: JobState
    provider_status: str
    error: str | None = None


@dataclass(frozen=True, slots=True)
class ProviderResult:
    """Lo que el proveedor devuelve de un job, con los datos que prueban dónde se ejecutó.

    ``counts`` tiene las cuentas de cada circuito (PUB) en el orden de envío, o es ``None`` si
    el job no terminó bien. ``timestamps`` usa las claves del proveedor (p. ej. ``created``,
    ``running``, ``finished``) con fechas ISO 8601.
    """

    job_id: str
    state: JobState
    provider_status: str
    backend: str | None
    backend_is_simulator: bool
    backend_is_local: bool
    instance_fingerprint: str | None
    counts: tuple[Mapping[str, int], ...] | None
    timestamps: Mapping[str, str]
    qpu_seconds: float | None
    tags: tuple[str, ...] = ()
    calibration: Mapping[str, JSONValue] = field(default_factory=dict[str, JSONValue])
    error: str | None = None

    def __post_init__(self) -> None:
        if self.counts is not None:
            frozen = tuple(_freeze(pub) for pub in self.counts)
            object.__setattr__(self, "counts", frozen)
            for index, pub in enumerate(frozen):
                widths = {len(k) for k in pub}
                if len(widths) > 1 or any(set(k) - {"0", "1"} for k in pub):
                    raise ValueError(
                        f"counts[{index}]: claves que no son cadenas de bits de igual longitud"
                    )
                if any(v < 0 for v in pub.values()):
                    raise ValueError(f"counts[{index}]: valores negativos")
        object.__setattr__(self, "timestamps", _freeze(self.timestamps))
        object.__setattr__(self, "calibration", _freeze(self.calibration))
        object.__setattr__(self, "tags", tuple(self.tags))


@dataclass(frozen=True, slots=True)
class EvidenceAssessment:
    """Clase de evidencia de un resultado de hardware y las comprobaciones que la sostienen."""

    evidence_class: HardwareEvidenceClass
    checks: Mapping[str, bool]

    def __post_init__(self) -> None:
        object.__setattr__(self, "checks", _freeze(self.checks))
        if set(self.checks) != set(EVIDENCE_CHECKS):
            raise ValueError("EvidenceAssessment.checks debe contener exactamente EVIDENCE_CHECKS")
        verified = all(self.checks.values())
        if (self.evidence_class == "hardware_measured") != verified:
            raise ValueError("hardware_measured exige todas las comprobaciones en verdadero")

    @property
    def failed(self) -> tuple[str, ...]:
        return tuple(name for name in EVIDENCE_CHECKS if not self.checks[name])


def assess_evidence(
    result: ProviderResult,
    *,
    account: AccountCheck | None,
    expected_backend: str | None,
) -> EvidenceAssessment:
    """Decide si ``result`` es ``hardware_measured``.

    Args:
        result: datos del job tal como los devuelve el proveedor.
        account: cuenta verificada por la barrera económica en esta ejecución (``None`` si no se
            verificó).
        expected_backend: backend elegido al enviar el job (registro local o etiqueta del job).
    """
    checks = {
        "plan_verified": account is not None,
        "instance_matches": account is not None
        and result.instance_fingerprint == account.instance_fingerprint,
        "job_done": result.state == "done" and bool(result.counts),
        "backend_matches": expected_backend is not None and result.backend == expected_backend,
        "backend_physical": result.backend is not None
        and not result.backend_is_simulator
        and not result.backend_is_local,
        "executed_timestamp": bool(result.timestamps.get("running")),
        "qpu_usage_positive": result.qpu_seconds is not None and result.qpu_seconds > 0,
    }
    verified = all(checks.values())
    return EvidenceAssessment("hardware_measured" if verified else "unverified", checks)


# --------------------------------------------------------------------------------------------
# Contrato
# --------------------------------------------------------------------------------------------


@runtime_checkable
class QPUProvider(Protocol):
    """Proveedor de procesadores cuánticos físicos remotos (UMBRAL-0012).

    Reglas que todo proveedor cumple:

    - ``status`` no hace red ni lanza: sin credenciales devuelve ``not_configured``.
    - ``verify_account`` aplica la barrera económica y lanza :class:`PlanNotAllowedError` antes
      de tocar ningún backend si el plan no está permitido o no se puede verificar.
    - ``list_backends`` solo devuelve procesadores físicos operativos.
    - ``compile`` respeta ``initial_layout`` si se da: así los circuitos de un lote comparten
      qubits físicos.
    - ``submit`` envía todos los circuitos en un solo job (un PUB cada uno), aplica los límites
      al job completo y vuelve en cuanto el proveedor lo acepta, sin esperar su resultado.
    - ``fetch`` funciona con solo el ``job_id``, también días después del envío, y devuelve las
      cuentas de cada circuito en el orden de envío.
    - ``noise_calibration`` lee la calibración publicada de un backend ya listado, solo de los
      qubits pedidos y de las puertas entre ellos, sin enviar nada ni gastar cuota (#102).
    """

    @property
    def name(self) -> str: ...

    def status(self) -> ProviderStatus: ...

    def verify_account(self) -> AccountCheck: ...

    def list_backends(self, min_qubits: int = 1) -> tuple[BackendDescriptor, ...]: ...

    def compile(
        self,
        circuit: Circuit,
        backend: BackendDescriptor,
        initial_layout: Sequence[int] | None = None,
    ) -> CompiledCircuit: ...

    def submit(
        self,
        compiled: Sequence[CompiledCircuit],
        limits: ExecutionLimits,
        tags: Sequence[str],
        options: JobOptions | None = None,
    ) -> JobHandle: ...

    def poll(self, job_id: str) -> JobSnapshot: ...

    def fetch(self, job_id: str, qubits: Sequence[int] = ()) -> ProviderResult: ...

    def cancel(self, job_id: str) -> None: ...

    def read_quota(self) -> QuotaSnapshot: ...

    def noise_calibration(
        self, backend: BackendDescriptor, qubits: Sequence[int]
    ) -> Mapping[str, JSONValue]: ...

    def software_versions(self) -> Mapping[str, str]: ...
