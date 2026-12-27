"""Ciclo de vida de una ejecución en QPU física (#85, UMBRAL-0012).

``Experimento → QPU física → job remoto → resultado → validación → informe``, con un registro
``hardware_run`` (v2) que se escribe en disco en cada transición:

``prepared`` → (cuenta verificada) → ``submitted`` → ``queued`` → ``running`` → ``done`` |
``error`` | ``cancelled``.

Reglas:

- El ID remoto se entrega a ``on_submitted`` y se escribe en el registro **antes** de la primera
  consulta de estado: si GitHub Actions corta el job mientras espera, el ID no se pierde.
- Esperar más que ``timeout_s`` no es un error: el registro queda en ``queued`` o ``running`` y
  se recoge después con :func:`collect` (registro) o :func:`recover` (solo el ID).
- Un job lleva todos los circuitos del experimento, un PUB por circuito y en el orden del lote
  (#96). Se compila primero el circuito más ancho; su layout inicial se impone (como prefijo) a
  los demás, para que todos usen los mismos qubits físicos. La cuota, el tope de tiempo y la
  evidencia son del job; la validación, de cada circuito.
- Cada job lleva etiquetas ``umbral-…`` con lo necesario para reconstruir el registro sin el
  artefacto: experimento, shots, backend, layout inicial compartido, qubits físicos medidos y
  ``run_id``.
- Con ``mitigation="m3"`` los circuitos de calibración de lectura (:mod:`umbral.hardware.readout`)
  viajan como PUB adicionales del mismo job, sobre los qubits físicos que miden los circuitos del
  experimento; la validación usa siempre las cuentas en bruto y la versión mitigada se guarda
  aparte, con clase ``hardware_mitigated``.
- Antes de listar backends se comprueba el coste estimado del job (:mod:`umbral.hardware.cost`)
  contra el tope por job y la cuota restante menos la reserva; el registro guarda la estimación
  para compararla con lo facturado.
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
    upgrade_hardware_run,
)
from umbral.core.seeding import new_run_id
from umbral.engines.ir import Circuit, Measure
from umbral.engines.qasm import to_qasm3
from umbral.hardware.cost import check_estimate, estimate_job
from umbral.hardware.experiments import (
    EXPERIMENTS,
    REFERENCE_ENGINE,
    REFERENCE_ENGINE_VERSION,
    HardwareExperiment,
    get_experiment,
    reference_probabilities,
    submission_limits,
)
from umbral.hardware.ibm import OPTIMIZATION_LEVEL
from umbral.hardware.readout import (
    CALIBRATION_METHOD,
    IMPLEMENTATION,
    MITIGATED_CLASS,
    MITIGATION_CHOICES,
    MITIGATION_METHOD,
    assignment_matrices,
    balanced_preparations,
    calibration_circuits,
    mitigate,
    mitigated_metrics,
)
from umbral.hardware.selection import select_backend_and_layout

__all__ = [
    "DEFAULT_POLL_INTERVAL_S",
    "TAG_PREFIX",
    "Record",
    "Session",
    "account_entry",
    "backend_entry",
    "collect",
    "compile_batch",
    "experiment_for",
    "finalize",
    "job_tags",
    "load_record",
    "new_record",
    "parse_tags",
    "record_path",
    "recover",
    "save_record",
    "select_backend",
    "submit",
    "utc_now",
    "wait",
]

TAG_PREFIX: Final = "umbral"
FINAL_PREFIX_OPTION: Final = "prefix"
"""Opción de job: el layout final de cada circuito es el prefijo del layout inicial."""
JOB_OPTIONS: Final[frozenset[str]] = frozenset({FINAL_PREFIX_OPTION, MITIGATION_METHOD})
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
    """Lee y valida un registro; uno v1 se devuelve convertido a la versión actual."""
    return upgrade_hardware_run(loads_hardware_run(path.read_text(encoding="utf-8")))


# --- Construcción del registro ----------------------------------------------------------------


def new_record(
    experiment: HardwareExperiment,
    *,
    shots: int,
    session: Session,
    run_id: str | None = None,
    mitigation: str = "none",
) -> Record:
    """Registro ``prepared``: circuitos del lote, límites y referencias ideales; sin red.

    Con ``mitigation="m3"`` incluye la calibración de lectura prevista para el circuito más ancho;
    tras compilar se rehace sobre los qubits físicos medidos de verdad.

    Raises:
        ValueError: mitigación o shots no admitidos.
        PlanNotAllowedError: los shots superan el máximo del experimento, este rechaza la
            mitigación pedida o el job supera el tope de ejecuciones o de tiempo (código 4),
            antes de guardar nada.
    """
    if mitigation not in MITIGATION_CHOICES:
        raise ValueError(f"mitigación {mitigation!r} no admitida; valores: {MITIGATION_CHOICES}")
    circuits = experiment.circuits()
    limits = submission_limits(experiment, shots, mitigation=mitigation)
    readout = (
        _readout_entry(max(c.num_qubits for c in circuits))
        if mitigation == MITIGATION_METHOD
        else None
    )
    pubs = len(circuits) + (len(readout["circuits"]) if readout else 0)
    estimate = estimate_job(pubs, limits.shots)
    check_estimate(None, limits, estimate)  # topes del job (#97, #98) antes de guardar nada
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
            "max_circuits": limits.max_circuits,
            "max_executions": limits.max_executions,
            "initial_layout": None,
            "options": {**session.execution_options, **experiment.job_options.to_dict()},
        },
        "circuits": [_circuit_entry(circuit) for circuit in circuits],
        "job": None,
        "calibration": None,
        "cost_estimate": estimate.to_dict(),
        "readout_mitigation": readout,
        "analysis": None,
        "evidence": {"class": "unverified", "checks": None},
    }


def _circuit_entry(circuit: Circuit) -> dict[str, Any]:
    return {
        "name": circuit.name,
        "num_qubits": circuit.num_qubits,
        "num_clbits": circuit.num_clbits,
        "original_qasm3": to_qasm3(circuit),
        "transpiled_qasm3": None,
        "layout": None,
        "depth": None,
        "ops": None,
        "reference": {
            "evidence_class": "simulated",
            "engine": REFERENCE_ENGINE,
            "engine_version": REFERENCE_ENGINE_VERSION,
            "probabilities": reference_probabilities(circuit),
        },
        "result": None,
        "validation": None,
        "mitigated": None,
    }


def _readout_entry(width: int, qubits: Sequence[int] | None = None) -> dict[str, Any]:
    """Calibración balanceada de ``width`` qubits (``qubits``: los físicos, si ya se saben)."""
    return {
        "method": MITIGATION_METHOD,
        "implementation": IMPLEMENTATION,
        "calibration": CALIBRATION_METHOD,
        "qubits": None if qubits is None else list(qubits),
        "circuits": [
            {"name": circuit.name, "prepared": prepared, "counts": None}
            for circuit, prepared in zip(
                calibration_circuits(width), balanced_preparations(width), strict=True
            )
        ],
        "assignment": None,
        "notes": [],
    }


def _pub_count(record: Mapping[str, Any]) -> int:
    """PUB del job: circuitos del experimento más los de calibración de lectura."""
    readout = cast("Mapping[str, Any] | None", record.get("readout_mitigation"))
    return len(record["circuits"]) + (len(readout["circuits"]) if readout else 0)


def experiment_for(record: Mapping[str, Any]) -> HardwareExperiment:
    """Experimento de la lista cerrada que corresponde a un registro (v2): mismo
    ``experiment_id``, mismos parámetros y mismos circuitos, en el mismo orden."""
    for experiment in EXPERIMENTS.values():
        if experiment.experiment_id == record["experiment_id"] and dict(experiment.params) == dict(
            record["params"]
        ):
            expected = [circuit.name for circuit in experiment.circuits()]
            found = [circuit["name"] for circuit in record["circuits"]]
            if expected != found:
                raise ValueError(
                    f"el registro tiene los circuitos {found}; {experiment.key} define {expected}"
                )
            return experiment
    raise ValueError(
        f"el registro ({record['experiment_id']}, {record['params']}) no corresponde a ningún "
        "experimento de la lista cerrada"
    )


def account_entry(account: AccountCheck) -> dict[str, Any]:
    """Bloque ``provider`` de un registro: la cuenta verificada, con la instancia como huella."""
    return {
        "name": account.provider,
        "plan": account.plan,
        "pricing_type": account.pricing_type,
        "region": account.region,
        "instance_fingerprint": account.instance_fingerprint,
        "usage_remaining_seconds": account.usage_remaining_seconds,
        "usage_limit_seconds": account.usage_limit_seconds,
    }


def backend_entry(backend: BackendDescriptor) -> dict[str, Any]:
    """Bloque ``backend`` de un registro."""
    return {
        "name": backend.name,
        "num_qubits": backend.num_qubits,
        "version": backend.version,
        "processor_type": backend.processor_type,
        "simulator": False,
    }


def _apply_account(record: Record, account: AccountCheck, now: str) -> None:
    record["provider"] = account_entry(account)
    record["timestamps"]["account_checked"] = now


def _apply_backend(record: Record, backend: BackendDescriptor) -> None:
    record["backend"] = backend_entry(backend)


def _apply_compiled(
    record: Record, compiled: Sequence[CompiledCircuit], initial_layout: Sequence[int]
) -> None:
    record["execution"]["initial_layout"] = list(initial_layout) or None
    for entry, circuit in zip(record["circuits"], compiled, strict=True):
        entry.update(
            transpiled_qasm3=circuit.transpiled_qasm3,
            layout=list(circuit.layout),
            depth=circuit.depth,
            ops=dict(sorted(circuit.ops.items())),
        )


def compile_batch(
    provider: QPUProvider,
    circuits: Sequence[Circuit],
    backend: BackendDescriptor,
    initial_layout: Sequence[int] | None = None,
    *,
    precompiled: Mapping[int, CompiledCircuit] | None = None,
) -> tuple[tuple[CompiledCircuit, ...], tuple[int, ...]]:
    """Compila el lote con un layout inicial compartido. Devuelve los circuitos compilados en
    el orden del lote y el layout inicial del más ancho (vacío si el proveedor no lo informa y
    el lote tiene un solo circuito)."""
    cached = precompiled or {}
    if initial_layout is not None:
        shared = tuple(initial_layout)
        compiled = {
            i: cached[i]
            if i in cached
            else provider.compile(circuits[i], backend, shared[: circuits[i].num_qubits])
            for i in range(len(circuits))
        }
        return tuple(compiled[i] for i in range(len(circuits))), shared
    order = sorted(range(len(circuits)), key=lambda i: -circuits[i].num_qubits)
    first = order[0]
    compiled = {
        first: cached[first] if first in cached else provider.compile(circuits[first], backend)
    }
    shared = compiled[first].initial_layout
    if len(circuits) > 1 and not shared:
        raise ProviderError(
            provider.name, "el proveedor no informa el layout inicial: no se puede compartir"
        )
    for index in order[1:]:
        width = circuits[index].num_qubits
        compiled[index] = (
            cached[index]
            if index in cached
            else provider.compile(circuits[index], backend, shared[:width])
        )
    return tuple(compiled[i] for i in range(len(circuits))), shared


def _compile_calibration(
    provider: QPUProvider, record: Record, backend: BackendDescriptor
) -> tuple[CompiledCircuit, ...]:
    """Compila la calibración de lectura sobre los qubits físicos que miden los circuitos ya
    compilados del registro, en ese orden. Sin mitigación devuelve una tupla vacía.

    Raises:
        ProviderError: un circuito de calibración no mide exactamente esos qubits.
    """
    if record.get("readout_mitigation") is None:
        return ()
    qubits = _measured_qubits(record)
    record["readout_mitigation"] = _readout_entry(len(qubits), qubits)
    compiled: list[CompiledCircuit] = []
    for circuit in calibration_circuits(len(qubits)):
        item = provider.compile(circuit, backend, qubits)
        if list(item.layout) != qubits:
            raise ProviderError(
                provider.name,
                f"la calibración {circuit.name} mide {list(item.layout)} en vez de {qubits}",
            )
        compiled.append(item)
    return tuple(compiled)


def _clbit_qubits(circuit: Circuit) -> list[int]:
    """Qubit lógico que mide cada bit clásico (la última medida sobre ese bit).

    Raises:
        ValueError: algún bit clásico no se mide.
    """
    measured: dict[int, int] = {}
    for instruction in circuit.instructions:
        if isinstance(instruction, Measure):
            measured[instruction.clbit] = instruction.qubit
    if sorted(measured) != list(range(circuit.num_clbits)):
        raise ValueError("no todos los bits clásicos se miden: no se puede mitigar")
    return [measured[k] for k in range(circuit.num_clbits)]


def _apply_readout(
    record: Record, experiment: HardwareExperiment, counts: Sequence[Mapping[str, int]]
) -> None:
    """Guarda las cuentas de calibración, estima las matrices de asignación y añade a cada
    circuito su versión mitigada. Lo que no se puede mitigar queda en ``notes``. Si se mitigan
    todos y el experimento lo define, añade ``analysis_mitigated`` (#104)."""
    readout = cast("dict[str, Any]", record["readout_mitigation"])
    for entry, pub in zip(readout["circuits"], counts, strict=True):
        entry["counts"] = dict(pub)
    qubits = cast("list[int] | None", readout["qubits"])
    try:
        if qubits is None:
            raise ValueError("no se saben los qubits físicos calibrados")
        matrices = assignment_matrices([c["prepared"] for c in readout["circuits"]], counts)
    except ValueError as exc:
        readout["notes"] = [f"calibración no utilizable: {exc}"]
        return
    readout["assignment"] = [
        {"qubit": q, "p0_given_0": m.p0_given_0, "p1_given_1": m.p1_given_1}
        for q, m in zip(qubits, matrices, strict=True)
    ]
    by_qubit = dict(zip(qubits, matrices, strict=True))
    notes: list[str] = []
    for entry, circuit in zip(record["circuits"], experiment.circuits(), strict=True):
        layout = cast("list[int] | None", entry["layout"])
        try:
            if layout is None:
                raise ValueError("sin layout final (registro recuperado por ID)")
            physical = [layout[q] for q in _clbit_qubits(circuit)]
            missing = [q for q in physical if q not in by_qubit]
            if missing:
                raise ValueError(f"qubits {missing} sin calibrar")
            result = mitigate(entry["result"]["counts"], [by_qubit[q] for q in physical])
        except ValueError as exc:
            notes.append(f"{entry['name']}: no se mitiga: {exc}")
            continue
        entry["mitigated"] = {
            "evidence_class": MITIGATED_CLASS,
            "method": MITIGATION_METHOD,
            "distance": result.distance,
            "quasi_probabilities": dict(result.quasi_probabilities),
            "mitigation_overhead": result.mitigation_overhead,
            "metrics": mitigated_metrics(
                result.quasi_probabilities, entry["reference"]["probabilities"]
            ),
        }
    readout["notes"] = notes
    mitigated = [entry.get("mitigated") for entry in record["circuits"]]
    if not all(mitigated):
        return
    quasi = [cast("dict[str, Any]", m)["quasi_probabilities"] for m in mitigated]
    try:
        metrics = experiment.analyze_mitigated(quasi)
    except ValueError as exc:  # nunca se pierde un job ya ejecutado por el análisis mitigado
        notes.append(f"análisis mitigado no calculable: {exc}")
        return
    if metrics is not None:
        record["analysis_mitigated"] = {
            "evidence_class": MITIGATED_CLASS,
            "method": MITIGATION_METHOD,
            "metrics": dict(metrics),
        }


def _measured_qubits(record: Mapping[str, Any]) -> list[int]:
    """Qubits físicos medidos por algún circuito: de los layouts del registro o, si se
    reconstruyó por ID, de las etiquetas del job."""
    qubits = {q for c in record["circuits"] for q in cast("list[int] | None", c["layout"]) or []}
    if not qubits and record["job"] is not None:
        tags = parse_tags(cast("list[str]", record["job"]["tags"]))
        qubits = set(_layout(tags.get("qubits") or tags.get("layout") or ""))
    return sorted(qubits)


def _layout(text: str) -> list[int]:
    return [int(q) for q in text.split(".") if q]


def job_tags(record: Mapping[str, Any], experiment: HardwareExperiment) -> list[str]:
    """Etiquetas del job para reconstruir el registro solo con el ID remoto.

    ``init`` es el layout inicial compartido (qubit físico de cada qubit lógico del circuito más
    ancho) y ``qubits``, los qubits físicos que mide algún circuito, para la calibración.
    ``opt`` junta en una sola etiqueta las opciones del job, separadas por puntos, porque IBM
    admite como máximo :data:`~umbral.hardware.limits.MAX_JOB_TAGS` etiquetas por job:
    ``prefix`` indica que el layout final de cada circuito es el prefijo de ``init`` (sin
    enrutado), así que ``recover`` puede reconstruirlo, y ``m3`` marca la calibración de lectura
    en el job.
    """
    initial = cast("list[int] | None", record["execution"]["initial_layout"]) or []
    readout = record.get("readout_mitigation")
    layouts = [cast("list[int] | None", c["layout"]) for c in record["circuits"]]
    prefix = bool(initial) and all(
        layout is not None and layout == initial[: len(layout)] for layout in layouts
    )
    flags = ((FINAL_PREFIX_OPTION, prefix), (MITIGATION_METHOD, bool(readout)))
    options = [option for option, enabled in flags if enabled]
    return [
        TAG_PREFIX,
        f"{TAG_PREFIX}-run-{record['run_id']}",
        f"{TAG_PREFIX}-exp-{experiment.key}",
        f"{TAG_PREFIX}-shots-{record['execution']['shots']}",
        f"{TAG_PREFIX}-backend-{record['backend']['name']}",
        f"{TAG_PREFIX}-init-{'.'.join(str(q) for q in initial)}",
        f"{TAG_PREFIX}-qubits-{'.'.join(str(q) for q in _measured_qubits(record))}",
        *([f"{TAG_PREFIX}-opt-{'.'.join(options)}"] if options else []),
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


def select_backend(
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


def _check_backend_rep_delay(
    provider_name: str, backend: BackendDescriptor, rep_delay: float
) -> None:
    if backend.rep_delay_range is None:
        raise BackendSelectionError(
            provider_name,
            f"{backend.name} no informa rep_delay_range: no se admite rep_delay={rep_delay} s",
        )
    low, high = backend.rep_delay_range
    if not low <= rep_delay <= high:
        raise BackendSelectionError(
            provider_name,
            f"rep_delay={rep_delay} s fuera de rep_delay_range [{low}, {high}] s en {backend.name}",
        )


def _filter_rep_delay(
    provider: QPUProvider,
    backends: Sequence[BackendDescriptor],
    backend_name: str | None,
    widest: int,
    rep_delay: float | None,
) -> tuple[BackendDescriptor, ...]:
    """Valida ``rep_delay`` contra ``rep_delay_range`` antes de transpilar o crear el Sampler."""
    if rep_delay is None or not backends:
        return tuple(backends)
    if backend_name is not None:
        target = select_backend(provider, backends, backend_name, widest)
        _check_backend_rep_delay(provider.name, target, rep_delay)
        return (target,)
    compatible = tuple(
        backend
        for backend in backends
        if backend.rep_delay_range is not None
        and backend.rep_delay_range[0] <= rep_delay <= backend.rep_delay_range[1]
    )
    if compatible:
        return compatible
    if len(backends) == 1:
        _check_backend_rep_delay(provider.name, backends[0], rep_delay)
    raise BackendSelectionError(
        provider.name, f"ningún backend físico operativo admite rep_delay={rep_delay} s"
    )


def submit(  # noqa: PLR0913 - todos salvo session y experiment son keyword-only
    session: Session,
    experiment: HardwareExperiment,
    *,
    shots: int,
    out_dir: Path,
    backend_name: str | None = None,
    mitigation: str = "none",
    on_submitted: Callable[[JobHandle], None] | None = None,
) -> tuple[Record, Path]:
    """Verifica la cuenta, elige backend, compila y envía. Vuelve sin esperar el resultado."""
    provider = session.provider
    record = new_record(experiment, shots=shots, session=session, mitigation=mitigation)
    path = save_record(record, record_path(out_dir, record["run_id"]))

    account = provider.verify_account()
    _apply_account(record, account, session.clock())
    save_record(record, path)
    limits = submission_limits(experiment, shots, mitigation=mitigation)
    check_estimate(account, limits, estimate_job(_pub_count(record), limits.shots))

    circuits = experiment.circuits()
    widest = max(circuit.num_qubits for circuit in circuits)
    backends = provider.list_backends(min_qubits=widest)
    candidates = _filter_rep_delay(
        provider, backends, backend_name, widest, experiment.job_options.rep_delay
    )
    opt_level = session.execution_options.get("optimization_level", OPTIMIZATION_LEVEL)
    level = (
        int(opt_level)
        if isinstance(opt_level, int) and not isinstance(opt_level, bool)
        else OPTIMIZATION_LEVEL
    )
    selection = select_backend_and_layout(
        provider,
        candidates,
        circuits,
        backend_name=backend_name,
        optimization_level=level,
        reference_index=experiment.layout_reference,
    )
    backend = selection.backend
    compiled, initial_layout = compile_batch(
        provider,
        circuits,
        backend,
        selection.initial_layout or None,
        precompiled={selection.reference_index: selection.reference_compiled},
    )
    _apply_backend(record, backend)
    _apply_compiled(record, compiled, initial_layout)
    record["layout_selection"] = selection.to_dict()
    calibration = _compile_calibration(provider, record, backend)
    estimate = estimate_job(_pub_count(record), limits.shots)
    record["cost_estimate"] = estimate.to_dict()
    save_record(record, path)
    check_estimate(account, limits, estimate)

    tags = job_tags(record, experiment)
    handle = provider.submit(
        (*compiled, *calibration), limits, tags, options=experiment.job_options
    )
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


def _read_quota_after(provider: QPUProvider, record: Mapping[str, Any], now: str) -> dict[str, Any]:
    """Vuelve a leer la cuota del proveedor tras un job final (#103).

    Nunca lanza: un fallo al consultar ``usage()`` queda registrado en ``error`` sin invalidar
    el resultado ni la evidencia del job.
    """
    try:
        snapshot = provider.read_quota()
    except Exception as exc:
        return {
            "usage_remaining_seconds": None,
            "usage_consumed_seconds": None,
            "usage_limit_seconds": None,
            "usage_limit_reached": None,
            "checked_at": now,
            "delta_seconds": None,
            "error": str(exc) or type(exc).__name__,
        }
    before_entry = cast("Mapping[str, Any] | None", record.get("provider"))
    before = None if before_entry is None else before_entry.get("usage_remaining_seconds")
    delta = None if before is None else round(float(before) - snapshot.usage_remaining_seconds, 6)
    return {
        "usage_remaining_seconds": snapshot.usage_remaining_seconds,
        "usage_consumed_seconds": snapshot.usage_consumed_seconds,
        "usage_limit_seconds": snapshot.usage_limit_seconds,
        "usage_limit_reached": snapshot.usage_limit_reached,
        "checked_at": now,
        "delta_seconds": delta,
        "error": None,
    }


def finalize(session: Session, record: Record, path: Path, *, account: AccountCheck) -> Record:
    """Recoge resultado y metadatos de un job en estado final, valida cada circuito, analiza el
    lote y decide la evidencia del job.

    Raises:
        ProviderError: el job devolvió un número de resultados distinto del de circuitos.
    """
    job = record["job"]
    if job is None:
        raise ValueError("el registro no tiene job: nada que recoger")
    experiment = experiment_for(record)
    result = session.provider.fetch(job["id"], qubits=_measured_qubits(record))
    circuits = cast("list[dict[str, Any]]", record["circuits"])
    expected = _pub_count(record)
    if result.counts is not None and len(result.counts) != expected:
        raise ProviderError(
            session.provider.name,
            f"el job {job['id']} devolvió {len(result.counts)} resultados para "
            f"{expected} circuitos",
        )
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
        record["quota_after"] = _read_quota_after(session.provider, record, now)
    if result.state == "done" and result.counts:
        measured = result.counts[: len(circuits)]
        validations = experiment.validate(measured)
        for entry, counts, validation in zip(circuits, measured, validations, strict=True):
            entry["result"] = {"counts": dict(counts)}
            entry["validation"] = validation.to_dict()
        if record.get("readout_mitigation") is not None:
            _apply_readout(record, experiment, result.counts[len(circuits) :])
        analysis = experiment.analyze(measured)
        record["analysis"] = None if analysis is None else analysis.to_dict()
        record["calibration"] = dict(result.calibration) or None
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

    El circuito transpilado de cada circuito no se puede recuperar y queda ``null``. El layout
    final se reconstruye si el job lleva la opción ``prefix`` (o ``layout``, en los jobs de un
    circuito enviados con v1); si no, queda ``null`` y esos circuitos no se mitigan. El layout
    inicial compartido y los qubits medidos salen de las etiquetas.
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
    options = set(filter(None, tags.get("opt", "").split(".")))
    if unknown := sorted(options - JOB_OPTIONS):
        raise ProviderError(
            provider.name, f"el job {job_id} lleva opciones desconocidas: {unknown}"
        )
    mitigation = MITIGATION_METHOD if MITIGATION_METHOD in options else "none"
    record = new_record(
        experiment,
        shots=int(tags["shots"]),
        session=session,
        run_id=tags.get("run"),
        mitigation=mitigation,
    )
    if record["readout_mitigation"] is not None:
        qubits = _layout(tags.get("qubits", ""))
        if not qubits:
            raise ProviderError(
                provider.name, f"el job {job_id} lleva calibración M3 pero no sus qubits"
            )
        record["readout_mitigation"] = _readout_entry(len(qubits), qubits)
        record["cost_estimate"] = estimate_job(_pub_count(record), int(tags["shots"])).to_dict()
    _apply_account(record, account, session.clock())
    widest = max(circuit.num_qubits for circuit in experiment.circuits())
    backends = provider.list_backends(min_qubits=widest)
    descriptor = next((b for b in backends if b.name == tags["backend"]), None)
    if descriptor is None:
        raise BackendSelectionError(
            provider.name,
            f"el backend {tags['backend']} del job no está operativo ahora; reintenta más tarde",
        )
    _apply_backend(record, descriptor)
    if tags.get("init"):
        record["execution"]["initial_layout"] = _layout(tags["init"])
    if tags.get("layout") and len(record["circuits"]) == 1:  # job enviado con el registro v1
        record["circuits"][0]["layout"] = _layout(tags["layout"])
    initial = cast("list[int] | None", record["execution"]["initial_layout"])
    if FINAL_PREFIX_OPTION in options and initial:
        for entry in record["circuits"]:
            entry["layout"] = initial[: entry["num_qubits"]]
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
