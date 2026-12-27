"""Adaptador IBM Quantum Runtime: Open Plan en ``us-east``, solo QPU físicas (UMBRAL-0012).

Implementa :class:`umbral.core.hardware.QPUProvider` sobre ``qiskit-ibm-runtime`` (extra
``ibm``), verificado con la versión 0.52.1. El SDK se importa de forma perezosa a través de una
pasarela (:class:`IBMSdk`) que los tests sustituyen por un doble sin red.

Barrera económica, en este orden y sin fallback (``verify_account``):

1. Credenciales solo desde el entorno; sin ellas, :class:`NotConfiguredError`.
2. ``QISKIT_FUNCTIONS_EXPERIMENTAL`` aborta (el SDK se salta la consulta de instancias).
3. El CRN debe ser de ``us-east``.
4. Servicio con ``channel="ibm_quantum_platform"``, token e instancia explícitos (nunca
   ``"auto"``, nunca cuentas guardadas ni variables ``QISKIT_IBM_*``); la instancia activa debe
   ser exactamente la configurada.
5. La entrada de la instancia en ``instances()`` debe tener ``plan == "open"`` y
   ``pricing_type == "free"``.
6. ``usage()`` no debe marcar el límite alcanzado y debe informar la cuota restante.

Ninguna operación de red posterior (backends, jobs) se ejecuta sin una cuenta verificada.
Un job lleva todos los circuitos de un lote en un solo ``Sampler.run`` (un PUB por circuito,
#96): la cuota, el tope de tiempo y las opciones se aplican al job completo. Las cuentas de
Qiskit son little-endian (bit clásico 0 a la derecha); aquí se invierten a big-endian, la
convención del Core.
"""

from __future__ import annotations

import importlib
import importlib.util
import math
import os
import re
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from importlib import metadata
from typing import Any, Final, Protocol, cast

from umbral.core.contracts import Circuit as CircuitProtocol
from umbral.core.contracts import JSONValue
from umbral.core.hardware import (
    AccountCheck,
    AuthenticationError,
    BackendDescriptor,
    BackendSelectionError,
    CompiledCircuit,
    ExecutionLimits,
    HardwareError,
    JobHandle,
    JobOptions,
    JobSnapshot,
    JobState,
    NotConfiguredError,
    PlanNotAllowedError,
    ProviderError,
    ProviderResult,
    ProviderStatus,
    QuotaError,
    QuotaSnapshot,
)
from umbral.engines.ir import Circuit, Delay
from umbral.engines.qasm import to_qasm2, to_qasm3
from umbral.hardware.calibration import noise_calibration
from umbral.hardware.cost import check_estimate, estimate_job
from umbral.hardware.credentials import IBMCredentials, fingerprint, parse_crn, redact
from umbral.hardware.limits import (
    ALLOWED_PLANS,
    ALLOWED_PRICING_TYPES,
    MAX_JOB_TAGS,
    REQUIRED_REGION,
    check_quota,
)

__all__ = [
    "ADAPTER_VERSION",
    "CALIBRATION_FORMAT",
    "CHANNEL",
    "NOT_CAPTURED",
    "NOT_CONFIGURED_MESSAGE",
    "OPTIMIZATION_LEVEL",
    "PROVIDER_NAME",
    "IBMQuantumProvider",
    "IBMSdk",
    "QiskitIBMSdk",
    "Transpiled",
    "two_qubit_gate_errors",
]

PROVIDER_NAME: Final = "ibm_quantum"
ADAPTER_VERSION: Final = "ibm.v2"
CHANNEL: Final = "ibm_quantum_platform"
OPTIMIZATION_LEVEL: Final = 3

NOT_CONFIGURED_MESSAGE: Final = (
    "not_configured: el adaptador IBM está implementado, pero la ejecución física está "
    "pendiente: faltan IBM_QUANTUM_API_KEY o IBM_QUANTUM_INSTANCE en el entorno. "
    "Ver docs/operations/qpu-activation.md."
)

_STATES: Final[Mapping[str, JobState]] = {
    "INITIALIZING": "queued",
    "VALIDATING": "queued",
    "QUEUED": "queued",
    "RUNNING": "running",
    "DONE": "done",
    "ERROR": "error",
    "CANCELLED": "cancelled",
}


@dataclass(frozen=True, slots=True)
class Transpiled:
    """Circuito transpilado por el SDK para un backend: lo que ``compile`` necesita.
    ``layout`` es el layout final (al medir) e ``initial_layout``, el inicial."""

    payload: object = field(compare=False, repr=False)
    qasm3: str
    layout: tuple[int, ...]
    depth: int
    ops: Mapping[str, int]
    initial_layout: tuple[int, ...] = ()


class IBMSdk(Protocol):
    """Pasarela mínima al SDK de IBM. La implementación real es :class:`QiskitIBMSdk`."""

    def available(self) -> bool: ...

    def versions(self) -> Mapping[str, str]: ...

    def service(self, credentials: IBMCredentials) -> Any: ...

    def sampler(self, backend: Any) -> Any: ...

    def transpile(
        self, circuit: Circuit, backend: Any, initial_layout: Sequence[int] | None = None
    ) -> Transpiled: ...


def _version(dist: str) -> str:
    try:
        return metadata.version(dist)
    except metadata.PackageNotFoundError:
        return "no instalado"


class QiskitIBMSdk:
    """Pasarela real: ``qiskit-ibm-runtime`` y ``qiskit``, importados solo al usarlos."""

    def available(self) -> bool:
        try:
            return all(
                importlib.util.find_spec(m) is not None for m in ("qiskit_ibm_runtime", "qiskit")
            )
        except (ImportError, ValueError):
            return False

    def versions(self) -> Mapping[str, str]:
        return {"qiskit-ibm-runtime": _version("qiskit-ibm-runtime"), "qiskit": _version("qiskit")}

    def service(self, credentials: IBMCredentials) -> Any:
        runtime: Any = importlib.import_module("qiskit_ibm_runtime")
        # Todo explícito: con channel + token el SDK no lee cuentas guardadas ni QISKIT_IBM_*.
        return runtime.QiskitRuntimeService(
            channel=CHANNEL, token=credentials.api_key, instance=credentials.instance_crn
        )

    def sampler(self, backend: Any) -> Any:
        runtime: Any = importlib.import_module("qiskit_ibm_runtime")
        return runtime.Sampler(mode=backend)

    def transpile(
        self, circuit: Circuit, backend: Any, initial_layout: Sequence[int] | None = None
    ) -> Transpiled:
        qasm2: Any = importlib.import_module("qiskit.qasm2")
        qasm3: Any = importlib.import_module("qiskit.qasm3")
        transpiler: Any = importlib.import_module("qiskit.transpiler")
        # IR -> Qiskit conserva índices: q[i] es el qubit i y c[i] el bit i. OpenQASM 2 no
        # tiene delay; los circuitos con esperas pasan por OpenQASM 3.
        if any(isinstance(ins, Delay) for ins in circuit.instructions):
            quantum_circuit = qasm3.loads(to_qasm3(circuit))
        else:
            quantum_circuit = qasm2.loads(
                to_qasm2(circuit), custom_instructions=qasm2.LEGACY_CUSTOM_INSTRUCTIONS
            )
        manager = transpiler.generate_preset_pass_manager(
            optimization_level=OPTIMIZATION_LEVEL,
            backend=backend,
            seed_transpiler=0,
            initial_layout=None if initial_layout is None else list(initial_layout),
        )
        isa = manager.run(quantum_circuit)
        n = circuit.num_qubits
        if isa.layout is not None:
            layout = tuple(int(q) for q in isa.layout.final_index_layout())[:n]
            initial = tuple(int(q) for q in isa.layout.initial_index_layout(filter_ancillas=True))[
                :n
            ]
        else:
            layout = initial = tuple(range(n))
        ops = {str(name): int(count) for name, count in isa.count_ops().items()}
        qasm3_text = _delays_in_seconds(str(qasm3.dumps(isa)), backend)
        return Transpiled(isa, qasm3_text, layout, int(isa.depth()), ops, initial)


def _delays_in_seconds(qasm3_text: str, backend: Any) -> str:
    """Convierte ``delay[Ndt]`` a segundos con el ``dt`` del backend.

    Qiskit serializa las esperas en unidades de muestreo ``dt``; la predicción con ruido lee
    el QASM 3 y necesita la duración física en segundos. El ``payload`` que se envía conserva
    la instrucción ISA original.
    """
    dt = getattr(backend, "dt", None)
    if isinstance(dt, bool) or not isinstance(dt, int | float) or not math.isfinite(dt):
        return qasm3_text
    if dt <= 0.0 or "dt]" not in qasm3_text:
        return qasm3_text
    factor = float(dt)

    def replace(match: re.Match[str]) -> str:
        seconds = float(match.group(1)) * factor
        return f"delay[{seconds!r}s]"

    return re.sub(r"delay\[(\d+(?:\.\d+)?)dt\]", replace, qasm3_text)


def _utc_now() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def _status_name(status: Any) -> str:
    """``job.status()`` devuelve texto en 0.52; versiones antiguas, un enum ``JobStatus``."""
    return str(getattr(status, "name", status)).upper()


def _is_simulator(backend: Any) -> bool:
    """``True`` si el backend es (o podría ser) un simulador. Ante la duda, ``True``."""
    try:
        return bool(backend.configuration().simulator)
    except Exception:  # sin configuración no se puede afirmar que sea físico
        return True


def _is_local(backend: Any) -> bool:
    """Backends falsos del SDK, mocks del servicio o simuladores locales (Aer)."""
    module = type(backend).__module__
    if module.startswith(("qiskit_ibm_runtime.fake_provider", "qiskit_aer", "qiskit.providers")):
        return True
    return bool(getattr(backend, "is_mock", False))


def _processor_type(backend: Any) -> str | None:
    try:
        value: Any = backend.configuration().processor_type
    except Exception:  # dato informativo
        return None
    if isinstance(value, Mapping):
        family = str(cast("Mapping[str, Any]", value).get("family", "")).strip()
        revision = str(cast("Mapping[str, Any]", value).get("revision", "")).strip()
        text = f"{family} r{revision}" if family and revision else family
        return text or None
    return None if value is None else str(value)


def _pending_jobs(backend: Any) -> int | None:
    try:
        return int(backend.status().pending_jobs)
    except Exception:  # dato informativo
        return None


def _rep_delay_range(backend: Any) -> tuple[float, float] | None:
    """Rango ``(min_s, max_s)`` de ``rep_delay`` publicado por el backend, o ``None``."""
    try:
        config: Any = backend.configuration()
    except Exception:
        return None
    if getattr(config, "dynamic_reprate_enabled", True) is False:
        return None
    raw: Any = getattr(config, "rep_delay_range", None)
    if not isinstance(raw, list | tuple):
        return None
    items = cast("Sequence[Any]", raw)
    if len(items) != 2:
        return None
    low, high = _as_float(items[0]), _as_float(items[1])
    if (
        low is None
        or high is None
        or not math.isfinite(low)
        or not math.isfinite(high)
        or low < 0.0
        or high < low
    ):
        return None
    return (low, high)


def _big_endian(counts: Mapping[str, int]) -> dict[str, int]:
    """Qiskit pone el bit clásico 0 a la derecha; el Core, a la izquierda."""
    return {key.replace(" ", "")[::-1]: int(value) for key, value in counts.items()}


def _as_float(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, int | float):
        return None
    return float(value)


def _qubit_calibration(props: Any, qubit: int) -> dict[str, JSONValue]:
    entry: dict[str, JSONValue] = {}
    for key, getter in (("t1_s", "t1"), ("t2_s", "t2"), ("readout_error", "readout_error")):
        try:
            value = _as_float(getattr(props, getter)(qubit))
        except Exception:  # el SDK lanza si no tiene el dato para ese qubit
            value = None
        if value is not None:
            entry[key] = value
    return entry


def _two_qubit_gate_errors(props: Any, used: set[int]) -> dict[str, JSONValue]:
    gates: dict[str, JSONValue] = {}
    try:
        entries: list[Any] = list(getattr(props, "gates", None) or [])
    except Exception:  # dato informativo: sin él, la calibración queda sin errores de puerta
        return gates
    for gate in entries:
        gate_qubits = [int(x) for x in getattr(gate, "qubits", ())]
        if len(gate_qubits) != 2 or not set(gate_qubits) <= used:
            continue
        for param in getattr(gate, "parameters", ()):
            error = _as_float(getattr(param, "value", None))
            if getattr(param, "name", None) == "gate_error" and error is not None:
                gates[f"{gate.gate}_{gate_qubits[0]}_{gate_qubits[1]}"] = error
    return gates


CALIBRATION_FORMAT: Final = "noise_calibration.v1"
"""Valor de ``calibration.format`` en los registros con la calibración completa (#140)."""

NOT_CAPTURED: Final[tuple[str, ...]] = (
    "t2_star",
    "cz_without_single_qubit_layer",
    "crosstalk_leakage_and_measurement_dephasing",
    "coherent_errors",
    "drift_during_job",
    "rep_delay",
)
"""Magnitudes que ``job.properties()`` no publica y que el registro declara sin rellenar:
T2* (IBM da T2 de eco de Hahn), el error de la ``cz`` sin la capa de Cliffords de un qubit del
RB, la diafonía, las fugas y el desfase de los espectadores durante la medida, los errores
coherentes, la deriva durante el job y el ``rep_delay`` efectivo (#100)."""


def _legacy_calibration(props: Any, used: set[int]) -> dict[str, JSONValue]:
    """Captura anterior a #140, sin ``format``: respaldo si las propiedades no se pueden
    normalizar con :func:`noise_calibration`."""
    data: dict[str, JSONValue] = {"source": "job.properties()"}
    last_update: Any = getattr(props, "last_update_date", None)
    if last_update is not None:
        data["last_update"] = str(last_update)
    data["qubits"] = {str(q): _qubit_calibration(props, q) for q in sorted(used)}
    data["two_qubit_gate_errors"] = _two_qubit_gate_errors(props, used)
    return data


def two_qubit_gate_errors(gates: Sequence[Mapping[str, Any]]) -> dict[str, JSONValue]:
    """Errores publicados de las puertas de dos qubits de ``gates`` (formato de
    :func:`noise_calibration`), con la clave ``"{puerta}_{q0}_{q1}"`` de los registros
    anteriores. Una puerta sin error publicado no aparece."""
    errors: dict[str, JSONValue] = {}
    for gate in gates:
        gate_qubits = [int(q) for q in gate["qubits"]]
        error = gate["error"]
        if len(gate_qubits) == 2 and error is not None:
            errors[f"{gate['gate']}_{gate_qubits[0]}_{gate_qubits[1]}"] = float(error)
    return errors


def _calibration(
    job: Any, qubits: Sequence[int], backend: str | None = None
) -> dict[str, JSONValue]:
    """Calibración con la que se ejecutó el job, solo de los qubits físicos usados y de las
    puertas entre ellos (#140).

    ``job.properties()`` devuelve, según el SDK, las propiedades del backend al empezar a
    ejecutar el job. Se normalizan con :func:`noise_calibration`, el mismo contrato que la
    calibración de las predicciones, y se añaden ``format``, ``captured_at`` (hora de la
    lectura), ``backend``, ``two_qubit_gate_errors`` (derivado de ``gates``) y
    ``not_captured``. Lo que el SDK no da se omite o queda ``null``, nunca se inventa. Si las
    propiedades no se pueden normalizar, se guarda la captura anterior (sin ``format``); si
    no hay propiedades, un objeto vacío (el registro guardará ``null``)."""
    try:
        props: Any = job.properties()
    except Exception:  # la calibración es informativa: su falta no invalida el resultado
        return {}
    if props is None:
        return {}
    try:
        raw: Any = props.to_dict()
    except Exception:  # sin to_dict no hay formato normalizado: queda el respaldo
        raw = None
    if isinstance(raw, Mapping):
        try:
            data = noise_calibration(
                cast("Mapping[str, Any]", raw), qubits, source="job.properties()"
            )
        except ValueError:
            pass
        else:
            data["format"] = CALIBRATION_FORMAT
            data["captured_at"] = _utc_now()
            if backend is not None:
                data["backend"] = backend
            data["two_qubit_gate_errors"] = two_qubit_gate_errors(
                cast("list[Mapping[str, Any]]", data["gates"])
            )
            data["not_captured"] = list(NOT_CAPTURED)
            return data
    return _legacy_calibration(props, set(qubits))


class IBMQuantumProvider:
    """Proveedor IBM Quantum (Open Plan, ``us-east``) que cumple ``QPUProvider``."""

    def __init__(
        self,
        *,
        environ: Mapping[str, str] | None = None,
        sdk: IBMSdk | None = None,
        clock: Callable[[], str] = _utc_now,
    ) -> None:
        self._environ: Mapping[str, str] = dict(os.environ if environ is None else environ)
        self._credentials = IBMCredentials.from_env(self._environ)
        self._sdk: IBMSdk = QiskitIBMSdk() if sdk is None else sdk
        self._clock = clock
        self._service_obj: Any = None
        self._account: AccountCheck | None = None
        self._backends: dict[str, Any] = {}
        self._jobs: dict[str, Any] = {}

    @property
    def name(self) -> str:
        return PROVIDER_NAME

    @property
    def account(self) -> AccountCheck | None:
        """Cuenta verificada en esta sesión, o ``None``."""
        return self._account

    # --- utilidades --------------------------------------------------------------------------

    def _redact(self, text: str) -> str:
        return text if self._credentials is None else redact(text, self._credentials.secrets)

    def _wrap[E: HardwareError](self, error: type[E], context: str, exc: BaseException) -> E:
        detail = self._redact(f"{type(exc).__name__}: {exc}")
        return error(self.name, f"{context}: {detail}")

    def _require_credentials(self) -> IBMCredentials:
        if self._credentials is None:
            raise NotConfiguredError(self.name, NOT_CONFIGURED_MESSAGE)
        return self._credentials

    def _verified(self) -> tuple[Any, AccountCheck]:
        if self._service_obj is None or self._account is None:
            raise PlanNotAllowedError(
                self.name, "la cuenta no está verificada: llama a verify_account() antes"
            )
        return self._service_obj, self._account

    # --- QPUProvider -------------------------------------------------------------------------

    def status(self) -> ProviderStatus:
        if self._credentials is None:
            return "not_configured"
        if not self._sdk.available():
            return "unavailable"
        return "configured"

    def software_versions(self) -> Mapping[str, str]:
        return dict(self._sdk.versions())

    def verify_account(self) -> AccountCheck:
        credentials = self._require_credentials()
        if not self._sdk.available():
            raise ProviderError(self.name, "falta el SDK: instala el extra 'ibm' (umbral[ibm])")
        if self._environ.get("QISKIT_FUNCTIONS_EXPERIMENTAL"):
            raise PlanNotAllowedError(
                self.name,
                "QISKIT_FUNCTIONS_EXPERIMENTAL está definida: el SDK no verificaría el plan",
            )
        try:
            crn = parse_crn(credentials.instance_crn)
        except ValueError as exc:
            raise PlanNotAllowedError(self.name, str(exc)) from None
        if crn.region != REQUIRED_REGION:
            raise PlanNotAllowedError(
                self.name, f"la instancia es de la región {crn.region}; Open Plan exige us-east"
            )
        try:
            service: Any = self._sdk.service(credentials)
        except Exception as exc:  # cualquier fallo de inicio es de credencial o red
            raise self._wrap(
                AuthenticationError, "el proveedor rechazó la credencial", exc
            ) from None
        try:
            active = str(service.active_instance())
            instances = [cast("Mapping[str, Any]", i) for i in service.instances()]
            usage = dict(cast("Mapping[str, Any]", service.usage()))
        except Exception as exc:
            raise self._wrap(ProviderError, "no se pudo leer la cuenta", exc) from None

        if active != credentials.instance_crn:
            raise PlanNotAllowedError(
                self.name, "la instancia activa no es la configurada: no se admite otra"
            )
        entry = next((i for i in instances if i.get("crn") == credentials.instance_crn), None)
        if entry is None:
            raise PlanNotAllowedError(
                self.name, "la instancia configurada no aparece entre las de la cuenta"
            )
        plan = str(entry.get("plan", "")).strip().lower()
        pricing = str(entry.get("pricing_type", "")).strip().lower()
        if plan not in ALLOWED_PLANS or pricing not in ALLOWED_PRICING_TYPES:
            raise PlanNotAllowedError(
                self.name,
                f"plan {plan or 'desconocido'!r} con precio {pricing or 'desconocido'!r} no "
                "permitido: solo Open Plan gratuito",
            )
        if usage.get("usage_limit_reached"):
            raise QuotaError(self.name, "la instancia alcanzó su límite de uso")
        remaining = _as_float(usage.get("usage_remaining_seconds"))
        if remaining is None:
            raise QuotaError(self.name, "el proveedor no informa la cuota restante")
        self._service_obj = service
        self._account = AccountCheck(
            provider=self.name,
            plan=plan,
            pricing_type=pricing,
            region=crn.region,
            instance_fingerprint=credentials.instance_fingerprint,
            usage_remaining_seconds=max(remaining, 0.0),
            usage_limit_seconds=_as_float(usage.get("usage_limit_seconds")),
        )
        return self._account

    def list_backends(self, min_qubits: int = 1) -> tuple[BackendDescriptor, ...]:
        service, _ = self._verified()
        try:
            raw: list[Any] = list(
                service.backends(simulator=False, operational=True, min_num_qubits=min_qubits)
            )
        except Exception as exc:
            raise self._wrap(ProviderError, "no se pudieron listar los backends", exc) from None
        found: list[BackendDescriptor] = []
        for backend in raw:
            if _is_simulator(backend) or _is_local(backend):
                continue
            descriptor = BackendDescriptor(
                provider=self.name,
                name=str(backend.name),
                num_qubits=int(backend.num_qubits),
                version=None
                if getattr(backend, "backend_version", None) is None
                else str(backend.backend_version),
                processor_type=_processor_type(backend),
                pending_jobs=_pending_jobs(backend),
                rep_delay_range=_rep_delay_range(backend),
            )
            self._backends[descriptor.name] = backend
            found.append(descriptor)
        return tuple(
            sorted(found, key=lambda d: (d.pending_jobs is None, d.pending_jobs or 0, d.name))
        )

    def compile(
        self,
        circuit: CircuitProtocol,
        backend: BackendDescriptor,
        initial_layout: Sequence[int] | None = None,
    ) -> CompiledCircuit:
        if not isinstance(circuit, Circuit):
            raise ProviderError(self.name, "solo admite circuitos de umbral.engines.ir")
        native = self._backends.get(backend.name)
        if native is None:
            raise BackendSelectionError(
                self.name, f"{backend.name} no salió de list_backends() en esta sesión"
            )
        if initial_layout is not None and (
            len(initial_layout) != circuit.num_qubits
            or len(set(initial_layout)) != len(initial_layout)
            or not all(0 <= q < backend.num_qubits for q in initial_layout)
        ):
            raise BackendSelectionError(
                self.name,
                f"layout inicial {list(initial_layout)} no válido para {circuit.num_qubits} "
                f"qubits en {backend.name}",
            )
        try:
            transpiled = self._sdk.transpile(circuit, native, initial_layout)
        except Exception as exc:
            raise self._wrap(ProviderError, "falló la transpilación", exc) from None
        return CompiledCircuit(
            backend=backend.name,
            num_qubits=circuit.num_qubits,
            num_clbits=circuit.num_clbits,
            original_qasm3=to_qasm3(circuit),
            transpiled_qasm3=transpiled.qasm3,
            layout=transpiled.layout,
            depth=transpiled.depth,
            ops=transpiled.ops,
            initial_layout=transpiled.initial_layout,
            payload=transpiled.payload,
        )

    def execution_options(self, job_options: JobOptions | None = None) -> dict[str, JSONValue]:
        """Opciones que ``submit`` fija en el Sampler, para el registro."""
        resolved = JobOptions() if job_options is None else job_options
        return {
            "primitive": "Sampler",
            "mode": "job",
            "optimization_level": OPTIMIZATION_LEVEL,
            **resolved.to_dict(),
        }

    def _check_rep_delay(self, backend_name: str, native: Any, rep_delay: float | None) -> None:
        if rep_delay is None:
            return
        allowed = _rep_delay_range(native)
        if allowed is None:
            raise BackendSelectionError(
                self.name,
                f"{backend_name} no informa rep_delay_range: no se admite rep_delay={rep_delay} s",
            )
        low, high = allowed
        if not low <= rep_delay <= high:
            raise BackendSelectionError(
                self.name,
                f"rep_delay={rep_delay} s fuera de rep_delay_range [{low}, {high}] s "
                f"en {backend_name}",
            )

    def submit(
        self,
        compiled: Sequence[CompiledCircuit],
        limits: ExecutionLimits,
        tags: Sequence[str],
        options: JobOptions | None = None,
    ) -> JobHandle:
        """Un solo job con un PUB por circuito, en el orden dado. Los límites son del job, y el
        tiempo estimado (:mod:`umbral.hardware.cost`) debe caber en el tope y en la cuota."""
        _, account = self._verified()
        check_quota(account, limits)
        batch = tuple(compiled)
        if not batch:
            raise ProviderError(self.name, "el job no tiene circuitos")
        if len(tags) > MAX_JOB_TAGS:
            raise ProviderError(
                self.name, f"{len(tags)} etiquetas superan el máximo de {MAX_JOB_TAGS} por job"
            )
        if len(batch) > limits.max_circuits:
            raise PlanNotAllowedError(
                self.name,
                f"{len(batch)} circuitos superan el límite de {limits.max_circuits} por job",
            )
        widest = max(c.num_qubits for c in batch)
        if widest > limits.max_qubits:
            raise PlanNotAllowedError(
                self.name, f"{widest} qubits superan el límite de {limits.max_qubits}"
            )
        names = {c.backend for c in batch}
        if len(names) != 1:
            raise BackendSelectionError(
                self.name, "todos los circuitos de un job deben ir al mismo backend"
            )
        (backend_name,) = names
        native = self._backends.get(backend_name)
        if native is None:
            raise BackendSelectionError(self.name, f"{backend_name} no está seleccionado")
        job_options = JobOptions() if options is None else options
        self._check_rep_delay(backend_name, native, job_options.rep_delay)
        # Última barrera antes de crear el Sampler: coste estimado del job completo (#98).
        check_estimate(account, limits, estimate_job(len(batch), limits.shots))
        try:
            sampler: Any = self._sdk.sampler(native)
            sampler_options: Any = sampler.options
            sampler_options.default_shots = limits.shots
            sampler_options.max_execution_time = limits.max_execution_time_s
            sampler_options.environment.job_tags = list(tags)
            sampler_options.twirling.enable_gates = job_options.twirling_gates
            sampler_options.twirling.enable_measure = job_options.twirling_measure
            sampler_options.dynamical_decoupling.enable = job_options.dynamical_decoupling
            if job_options.dd_sequence is not None:
                sampler_options.dynamical_decoupling.sequence_type = job_options.dd_sequence
            if job_options.rep_delay is not None:
                sampler_options.execution.rep_delay = job_options.rep_delay
            job: Any = sampler.run([c.payload for c in batch], shots=limits.shots)
            job_id = str(job.job_id())
        except Exception as exc:
            raise self._wrap(ProviderError, "el proveedor no aceptó el job", exc) from None
        self._jobs[job_id] = job
        return JobHandle(self.name, job_id, backend_name, self._clock())

    def _job(self, job_id: str) -> Any:
        if job_id in self._jobs:
            return self._jobs[job_id]
        service, _ = self._verified()
        try:
            job: Any = service.job(job_id)
        except Exception as exc:
            raise self._wrap(ProviderError, f"no se encontró el job {job_id}", exc) from None
        self._jobs[job_id] = job
        return job

    def poll(self, job_id: str) -> JobSnapshot:
        job = self._job(job_id)
        try:
            status = _status_name(job.status())
            error = (
                None if status != "ERROR" else self._redact(str(job.error_message() or ""))
            ) or None
        except Exception as exc:
            raise self._wrap(ProviderError, f"no se pudo consultar el job {job_id}", exc) from None
        state = _STATES.get(status)
        if state is None:
            raise ProviderError(self.name, f"estado de job desconocido: {status}")
        return JobSnapshot(job_id, state, status, error)

    def fetch(self, job_id: str, qubits: Sequence[int] = ()) -> ProviderResult:
        snapshot = self.poll(job_id)
        job = self._job(job_id)
        counts: tuple[dict[str, int], ...] | None = None
        try:
            if snapshot.state == "done":
                # PrimitiveResult: un resultado por PUB, en el orden de envío.
                counts = tuple(
                    _big_endian(cast("Mapping[str, int]", pub.join_data().get_counts()))
                    for pub in job.result()
                )
            metrics = dict(cast("Mapping[str, Any]", job.metrics() or {}))
            backend: Any = job.backend()
            instance: Any = getattr(job, "instance", None)
            tags = tuple(str(t) for t in (getattr(job, "tags", None) or ()))
        except Exception as exc:
            raise self._wrap(ProviderError, f"no se pudo recuperar el job {job_id}", exc) from None
        timestamps_raw = cast("Mapping[str, Any]", metrics.get("timestamps") or {})
        usage = cast("Mapping[str, Any]", metrics.get("usage") or {})
        qpu_seconds = _as_float(usage.get("qpu_charge_time_seconds", usage.get("quantum_seconds")))
        return ProviderResult(
            job_id=job_id,
            state=snapshot.state,
            provider_status=snapshot.provider_status,
            backend=None if backend is None else str(backend.name),
            backend_is_simulator=True if backend is None else _is_simulator(backend),
            backend_is_local=True if backend is None else _is_local(backend),
            instance_fingerprint=None if not instance else fingerprint(str(instance)),
            counts=counts,
            timestamps={str(k): str(v) for k, v in timestamps_raw.items() if v},
            qpu_seconds=qpu_seconds,
            tags=tags,
            calibration=(
                _calibration(job, qubits, None if backend is None else str(backend.name))
                if snapshot.state == "done"
                else {}
            ),
            error=snapshot.error,
        )

    def noise_calibration(
        self, backend: BackendDescriptor, qubits: Sequence[int]
    ) -> dict[str, JSONValue]:
        """Calibración publicada del backend (``properties(refresh=True)``) de ``qubits`` y de
        las puertas entre ellos. No envía nada ni gasta cuota (#102)."""
        native = self._backends.get(backend.name)
        if native is None:
            raise BackendSelectionError(
                self.name, f"{backend.name} no salió de list_backends() en esta sesión"
            )
        try:
            try:
                props: Any = native.properties(refresh=True)
            except TypeError:
                props = native.properties()
            data: Any = None if props is None else props.to_dict()
        except Exception as exc:
            raise self._wrap(ProviderError, "no se pudo leer la calibración", exc) from None
        if not isinstance(data, Mapping):
            raise ProviderError(self.name, f"{backend.name} no publica calibración ahora")
        try:
            return noise_calibration(
                cast("Mapping[str, Any]", data), qubits, source="backend.properties()"
            )
        except ValueError as exc:
            raise ProviderError(self.name, str(exc)) from None

    def read_quota(self) -> QuotaSnapshot:
        """Lee la cuota actual del proveedor (``service.usage()``) sin gastar cuota (#103)."""
        service, _ = self._verified()
        try:
            usage = dict(cast("Mapping[str, Any]", service.usage()))
        except Exception as exc:
            raise self._wrap(ProviderError, "no se pudo leer la cuota", exc) from None
        remaining = _as_float(usage.get("usage_remaining_seconds"))
        if remaining is None or not math.isfinite(remaining):
            raise QuotaError(self.name, "el proveedor no informa la cuota restante")
        limit = _as_float(usage.get("usage_limit_seconds"))
        consumed = _as_float(usage.get("usage_consumed_seconds"))
        reached = usage.get("usage_limit_reached")
        return QuotaSnapshot(
            usage_remaining_seconds=max(remaining, 0.0),
            usage_limit_seconds=(
                None if limit is None or not math.isfinite(limit) else max(limit, 0.0)
            ),
            usage_consumed_seconds=(
                None if consumed is None or not math.isfinite(consumed) else max(consumed, 0.0)
            ),
            usage_limit_reached=reached if isinstance(reached, bool) else None,
        )

    def cancel(self, job_id: str) -> None:
        job = self._job(job_id)
        try:
            job.cancel()
        except Exception as exc:
            raise self._wrap(ProviderError, f"no se pudo cancelar el job {job_id}", exc) from None
