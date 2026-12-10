"""Ciclo de vida de una ejecución en QPU física (#85, UMBRAL-0012).

``Experimento → QPU física → job remoto → resultado → validación → informe``, con un registro
``hardware_run.v1`` que se escribe en disco en cada transición:

``prepared`` → (cuenta verificada) → ``submitted`` → ``queued`` → ``running`` → ``done`` |
``error`` | ``cancelled``.

Reglas:

- El ID remoto se entrega a ``on_submitted`` y se escribe en el registro **antes** de la primera
  consulta de estado: si GitHub Actions corta el job mientras espera, el ID no se pierde.
- Esperar más que ``timeout_s`` no es un error: el registro queda en ``queued`` o ``running`` y
  se recoge después con :func:`collect` (registro) o :func:`recover` (solo el ID).
- Cada job lleva etiquetas ``umbral-…`` con lo necesario para reconstruir el registro sin el
  artefacto: experimento, shots, backend, layout y ``run_id``.
- Sin reintentos de envío: cada envío consume cuota.
- La evidencia se decide con :func:`umbral.core.hardware.assess_evidence`; nada se marca
  ``hardware_measured`` sin las 7 comprobaciones.
"""

from __future__ import annotations

import os
import platform
import tempfile
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Final, cast

from umbral import __version__
from umbral.core.contracts import JSONValue
from umbral.core.hardware import (
    FINAL_JOB_STATES,
    AccountCheck,
    BackendDescriptor,
    BackendSelectionError,
    CompiledCircuit,
    JobHandle,
    ProviderError,
    QPUProvider,
    assess_evidence,
)
from umbral.core.hardware_record import (
    HARDWARE_RUN_SCHEMA_VERSION,
    dumps_hardware_run,
    loads_hardware_run,
)
from umbral.core.seeding import new_run_id
from umbral.engines.qasm import to_qasm3
from umbral.hardware.experiments import (
    EXPERIMENTS,
    REFERENCE_ENGINE,
    REFERENCE_ENGINE_VERSION,
    HardwareExperiment,
    get_experiment,
)
from umbral.hardware.limits import execution_limits

__all__ = [
    "DEFAULT_POLL_INTERVAL_S",
    "TAG_PREFIX",
    "Record",
    "Session",
    "collect",
    "experiment_for",
    "finalize",
    "job_tags",
    "load_record",
    "new_record",
    "parse_tags",
    "record_path",
    "recover",
    "save_record",
    "submit",
    "utc_now",
    "wait",
]

TAG_PREFIX: Final = "umbral"
DEFAULT_POLL_INTERVAL_S: Final = 15.0

type Record = dict[str, Any]


def utc_now() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


@dataclass(frozen=True, slots=True)
class Session:
    """Lo que una ejecución necesita del entorno. Los tests sustituyen reloj y espera."""

    provider: QPUProvider
    adapter_version: str
    execution_options: Mapping[str, JSONValue] = field(default_factory=dict[str, JSONValue])
    commit: str | None = None
    clock: Callable[[], str] = utc_now
    sleep: Callable[[float], None] = time.sleep
    monotonic: Callable[[], float] = time.monotonic


# --- Persistencia -----------------------------------------------------------------------------


def record_path(out_dir: Path, run_id: str) -> Path:
    return out_dir / f"hardware-run-{run_id}.json"


def save_record(record: Mapping[str, Any], path: Path) -> Path:
    """Valida y escribe de forma atómica (archivo temporal + ``os.replace``)."""
    text = dumps_hardware_run(record)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=f".{path.name}.", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(text)
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise
    return path


def load_record(path: Path) -> Record:
    return loads_hardware_run(path.read_text(encoding="utf-8"))


# --- Construcción del registro ----------------------------------------------------------------


def new_record(
    experiment: HardwareExperiment,
    *,
    shots: int,
    session: Session,
    run_id: str | None = None,
) -> Record:
    """Registro ``prepared``: circuito, límites y referencia ideal; sin red."""
    circuit = experiment.circuit()
    limits = execution_limits(shots)
    return {
        "schema_version": HARDWARE_RUN_SCHEMA_VERSION,
        "record_type": "hardware_run",
        "run_id": run_id or new_run_id(),
        "experiment_id": experiment.experiment_id,
        "params": dict(experiment.params),
        "status": "prepared",
        "timestamps": {"prepared": session.clock()},
        "software": {
            "umbral": __version__,
            "adapter": session.adapter_version,
            "python": platform.python_version(),
            "commit": session.commit,
            "sdk": dict(session.provider.software_versions()),
        },
        "provider": None,
        "backend": None,
        "execution": {
            "shots": limits.shots,
            "max_execution_time_s": limits.max_execution_time_s,
            "max_qubits": limits.max_qubits,
            "options": dict(session.execution_options),
        },
        "circuit": {
            "name": circuit.name,
            "num_qubits": circuit.num_qubits,
            "num_clbits": circuit.num_clbits,
            "original_qasm3": to_qasm3(circuit),
            "transpiled_qasm3": None,
            "layout": None,
            "depth": None,
            "ops": None,
        },
        "job": None,
        "calibration": None,
        "result": None,
        "reference": {
            "evidence_class": "simulated",
            "engine": REFERENCE_ENGINE,
            "engine_version": REFERENCE_ENGINE_VERSION,
            "probabilities": experiment.reference(),
        },
        "validation": None,
        "evidence": {"class": "unverified", "checks": None},
    }


def experiment_for(record: Mapping[str, Any]) -> HardwareExperiment:
    """Experimento de la lista cerrada que corresponde a un registro."""
    for experiment in EXPERIMENTS.values():
        if experiment.experiment_id == record["experiment_id"] and dict(experiment.params) == dict(
            record["params"]
        ):
            return experiment
    raise ValueError(
        f"el registro ({record['experiment_id']}, {record['params']}) no corresponde a ningún "
        "experimento de la lista cerrada"
    )


def _apply_account(record: Record, account: AccountCheck, now: str) -> None:
    record["provider"] = {
        "name": account.provider,
        "plan": account.plan,
        "pricing_type": account.pricing_type,
        "region": account.region,
        "instance_fingerprint": account.instance_fingerprint,
        "usage_remaining_seconds": account.usage_remaining_seconds,
        "usage_limit_seconds": account.usage_limit_seconds,
    }
    record["timestamps"]["account_checked"] = now


def _apply_backend(record: Record, backend: BackendDescriptor) -> None:
    record["backend"] = {
        "name": backend.name,
        "num_qubits": backend.num_qubits,
        "version": backend.version,
        "processor_type": backend.processor_type,
        "simulator": False,
    }


def _apply_compiled(record: Record, compiled: CompiledCircuit) -> None:
    record["circuit"].update(
        transpiled_qasm3=compiled.transpiled_qasm3,
        layout=list(compiled.layout),
        depth=compiled.depth,
        ops=dict(sorted(compiled.ops.items())),
    )


def job_tags(record: Mapping[str, Any], experiment: HardwareExperiment) -> list[str]:
    """Etiquetas del job para reconstruir el registro solo con el ID remoto."""
    qubits = cast("list[int] | None", record["circuit"]["layout"]) or []
    layout = ".".join(str(q) for q in qubits)
    return [
        TAG_PREFIX,
        f"{TAG_PREFIX}-run-{record['run_id']}",
        f"{TAG_PREFIX}-exp-{experiment.key}",
        f"{TAG_PREFIX}-shots-{record['execution']['shots']}",
        f"{TAG_PREFIX}-backend-{record['backend']['name']}",
        f"{TAG_PREFIX}-layout-{layout}",
    ]


def parse_tags(tags: Sequence[str]) -> dict[str, str]:
    """Inverso de :func:`job_tags`: ``{"run": …, "exp": …, "shots": …, …}``."""
    parsed: dict[str, str] = {}
    for tag in tags:
        prefix, _, rest = tag.partition("-")
        if prefix != TAG_PREFIX or not rest:
            continue
        key, _, value = rest.partition("-")
        if key and value:
            parsed[key] = value
    return parsed


def _select_backend(
    provider: QPUProvider, backends: Sequence[BackendDescriptor], name: str | None, qubits: int
) -> BackendDescriptor:
    if not backends:
        raise BackendSelectionError(
            provider.name, f"no hay backends físicos operativos con al menos {qubits} qubits"
        )
    if name is None:
        return backends[0]
    for backend in backends:
        if backend.name == name:
            return backend
    available = ", ".join(b.name for b in backends)
    raise BackendSelectionError(
        provider.name, f"{name} no es un backend físico operativo; disponibles: {available}"
    )


# --- Transiciones -----------------------------------------------------------------------------


def submit(  # noqa: PLR0913 - todos salvo session y experiment son keyword-only
    session: Session,
    experiment: HardwareExperiment,
    *,
    shots: int,
    out_dir: Path,
    backend_name: str | None = None,
    on_submitted: Callable[[JobHandle], None] | None = None,
) -> tuple[Record, Path]:
    """Verifica la cuenta, elige backend, compila y envía. Vuelve sin esperar el resultado."""
    provider = session.provider
    record = new_record(experiment, shots=shots, session=session)
    path = save_record(record, record_path(out_dir, record["run_id"]))

    account = provider.verify_account()
    _apply_account(record, account, session.clock())
    save_record(record, path)

    circuit = experiment.circuit()
    backends = provider.list_backends(min_qubits=circuit.num_qubits)
    backend = _select_backend(provider, backends, backend_name, circuit.num_qubits)
    compiled = provider.compile(circuit, backend)
    _apply_backend(record, backend)
    _apply_compiled(record, compiled)
    save_record(record, path)

    limits = execution_limits(shots)
    tags = job_tags(record, experiment)
    handle = provider.submit(compiled, limits, tags)
    if on_submitted is not None:
        on_submitted(handle)
    record["status"] = "submitted"
    record["timestamps"]["submitted"] = handle.submitted_at
    record["job"] = {
        "id": handle.job_id,
        "provider_status": "SUBMITTED",
        "error": None,
        "timestamps": {},
        "qpu_seconds": None,
        "tags": tags,
    }
    try:
        save_record(record, path)
    except Exception as exc:
        raise ProviderError(
            provider.name,
            f"job {handle.job_id} enviado pero no se pudo guardar el registro ({exc}); "
            f"recupéralo con 'umbral qpu recover --job-id {handle.job_id}'",
        ) from exc
    return record, path


def wait(
    session: Session,
    record: Record,
    path: Path,
    *,
    timeout_s: float,
    poll_interval_s: float = DEFAULT_POLL_INTERVAL_S,
) -> Record:
    """Consulta el estado hasta un estado final o ``timeout_s``. Guarda cada cambio."""
    job = record["job"]
    if job is None:
        raise ValueError("el registro no tiene job: nada que esperar")
    start = session.monotonic()
    while True:
        snapshot = session.provider.poll(job["id"])
        if (snapshot.state, snapshot.provider_status) != (record["status"], job["provider_status"]):
            record["status"] = snapshot.state
            job["provider_status"] = snapshot.provider_status
            job["error"] = snapshot.error
            save_record(record, path)
        if snapshot.state in FINAL_JOB_STATES:
            return record
        remaining = timeout_s - (session.monotonic() - start)
        if remaining <= 0:
            return record
        session.sleep(min(poll_interval_s, remaining))


def finalize(session: Session, record: Record, path: Path, *, account: AccountCheck) -> Record:
    """Recoge resultado y metadatos de un job en estado final, valida y decide la evidencia."""
    job = record["job"]
    if job is None:
        raise ValueError("el registro no tiene job: nada que recoger")
    layout = cast("list[int] | None", record["circuit"]["layout"]) or []
    result = session.provider.fetch(job["id"], qubits=layout)
    backend = record["backend"]
    assessment = assess_evidence(
        result, account=account, expected_backend=None if backend is None else backend["name"]
    )
    now = session.clock()
    if record["provider"] is None:
        _apply_account(record, account, now)
    record["status"] = result.state
    job.update(
        provider_status=result.provider_status,
        error=result.error,
        timestamps=dict(result.timestamps),
        qpu_seconds=result.qpu_seconds,
        tags=list(result.tags),
    )
    if result.state in FINAL_JOB_STATES:
        record["timestamps"]["finished"] = now
    if result.state == "done" and result.counts is not None:
        counts = dict(result.counts)
        record["result"] = {"counts": counts}
        record["calibration"] = dict(result.calibration) or None
        record["validation"] = experiment_for(record).validate(counts).to_dict()
        record["timestamps"]["validated"] = now
    record["evidence"] = {
        "class": assessment.evidence_class,
        "checks": dict(assessment.checks),
    }
    save_record(record, path)
    return record


def collect(
    session: Session,
    path: Path,
    *,
    timeout_s: float,
    poll_interval_s: float = DEFAULT_POLL_INTERVAL_S,
) -> Record:
    """Espera (si hace falta) y cierra un registro ya enviado."""
    record = load_record(path)
    if record["job"] is None:
        raise ValueError("el registro no tiene job: nada que recoger")
    account = session.provider.verify_account()
    if record["status"] not in FINAL_JOB_STATES:
        record = wait(session, record, path, timeout_s=timeout_s, poll_interval_s=poll_interval_s)
    if record["status"] in FINAL_JOB_STATES:
        record = finalize(session, record, path, account=account)
    return record


def recover(
    session: Session,
    job_id: str,
    *,
    out_dir: Path,
    timeout_s: float,
    poll_interval_s: float = DEFAULT_POLL_INTERVAL_S,
) -> tuple[Record, Path]:
    """Reconstruye el registro de un job con solo su ID (etiquetas ``umbral-…``) y lo recoge.

    El circuito transpilado no se puede recuperar: queda ``null`` en el registro.
    """
    provider = session.provider
    account = provider.verify_account()
    first = provider.fetch(job_id)
    tags = parse_tags(first.tags)
    if "exp" not in tags or "shots" not in tags or "backend" not in tags:
        raise ProviderError(
            provider.name, f"el job {job_id} no lleva etiquetas de UMBRAL: no se puede reconstruir"
        )
    experiment = get_experiment(tags["exp"])
    record = new_record(
        experiment, shots=int(tags["shots"]), session=session, run_id=tags.get("run")
    )
    _apply_account(record, account, session.clock())
    circuit = experiment.circuit()
    backends = provider.list_backends(min_qubits=circuit.num_qubits)
    descriptor = next((b for b in backends if b.name == tags["backend"]), None)
    if descriptor is None:
        raise BackendSelectionError(
            provider.name,
            f"el backend {tags['backend']} del job no está operativo ahora; reintenta más tarde",
        )
    _apply_backend(record, descriptor)
    if tags.get("layout"):
        record["circuit"]["layout"] = [int(q) for q in tags["layout"].split(".")]
    record["status"] = first.state
    record["job"] = {
        "id": job_id,
        "provider_status": first.provider_status,
        "error": first.error,
        "timestamps": dict(first.timestamps),
        "qpu_seconds": first.qpu_seconds,
        "tags": list(first.tags),
    }
    path = save_record(record, record_path(out_dir, record["run_id"]))
    if record["status"] not in FINAL_JOB_STATES:
        record = wait(session, record, path, timeout_s=timeout_s, poll_interval_s=poll_interval_s)
    if record["status"] in FINAL_JOB_STATES:
        record = finalize(session, record, path, account=account)
    return record, path
