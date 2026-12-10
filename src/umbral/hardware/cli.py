"""CLI ``umbral qpu``: ejecución manual en QPU física (#85, UMBRAL-0012).

Subcomandos::

    umbral qpu check-request --action A   valida los inputs de qpu.yml (sin red ni secretos)
    umbral qpu status                     estado del proveedor (sin red)
    umbral qpu check-account              barrera económica + backends físicos (sin enviar nada)
    umbral qpu prepare  --experiment K    registro 'prepared' con la referencia ideal (sin red)
    umbral qpu submit   --experiment K --shots N [--mitigation m3] --confirm "EJECUTAR EN QPU"
    umbral qpu predict  --experiment K --shots N  simula con ruido con la calibración del
                                                  backend (sin enviar jobs ni gastar cuota)
    umbral qpu collect  --record RUTA     espera y cierra un registro enviado
    umbral qpu recover  --job-id ID       reconstruye el registro solo con el ID remoto
    umbral qpu report   --record RUTA     informe Markdown (sin red)

Códigos de salida: 0 bien (también job pendiente tras el tiempo de espera), 2 uso incorrecto,
3 ``not_configured``, 4 barrera económica, 5 fallo del proveedor, 6 job ``error``/``cancelled``,
7 evidencia no verificada. Con ``--summary`` escribe el resumen en ``GITHUB_STEP_SUMMARY`` y el
ID del job y la ruta del registro en ``GITHUB_OUTPUT``.

Ningún valor se interpola en una shell: los workflows pasan los inputs por variables de entorno
y esta CLI los valida contra listas cerradas y patrones.
"""

from __future__ import annotations

import argparse
import os
import re
import sys
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import Any, Final, TextIO

from umbral.core.hardware import HardwareError, JobHandle, PlanNotAllowedError
from umbral.hardware import ibm
from umbral.hardware.cost import check_estimate, estimate_job
from umbral.hardware.experiments import (
    EXPERIMENTS,
    PREDICTABLE,
    HardwareExperiment,
    get_experiment,
    get_predictable,
)
from umbral.hardware.lifecycle import (
    DEFAULT_POLL_INTERVAL_S,
    Record,
    Session,
    collect,
    load_record,
    new_record,
    record_path,
    recover,
    save_record,
    submit,
)
from umbral.hardware.limits import (
    ALLOWED_SHOTS,
    DEFAULT_SHOTS,
    EXTENDED_SHOTS,
    MAX_CIRCUITS,
    MAX_EXECUTION_TIME_S,
    MAX_EXECUTIONS_PER_JOB,
    MIN_REMAINING_SECONDS,
    PREDICT_MAX_QUBITS,
    QUBIT_STAGES,
    SHOT_CHOICES,
    check_shots,
    execution_limits,
)
from umbral.hardware.prediction import predict
from umbral.hardware.prediction_report import render_prediction_report, render_prediction_summary
from umbral.hardware.readout import MITIGATION_CHOICES, MITIGATION_METHOD, calibration_size
from umbral.hardware.report import render_report, render_summary

__all__ = [
    "ACTIONS",
    "CONFIRMATION",
    "EXIT_EVIDENCE_UNVERIFIED",
    "EXIT_JOB_FAILED",
    "EXIT_USAGE",
    "SessionFactory",
    "add_parser",
    "default_session",
    "main",
]

CONFIRMATION: Final = "EJECUTAR EN QPU"
ACTIONS: Final = ("check-account", "submit", "recover", "predict")
"""Acciones de ``qpu.yml``."""
EXIT_USAGE: Final = 2
EXIT_JOB_FAILED: Final = 6
EXIT_EVIDENCE_UNVERIFIED: Final = 7
DEFAULT_WAIT_S: Final = 0.0

_JOB_ID = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
_BACKEND = re.compile(r"^[a-z0-9_]{1,64}$")

type SessionFactory = Callable[[Mapping[str, str]], Session]


def default_session(environ: Mapping[str, str]) -> Session:
    """Sesión real: proveedor IBM con credenciales del entorno y commit de ``GITHUB_SHA``."""
    provider = ibm.IBMQuantumProvider(environ=environ)
    return Session(
        provider=provider,
        adapter_version=ibm.ADAPTER_VERSION,
        execution_options=provider.execution_options(),
        commit=environ.get("GITHUB_SHA") or None,
    )


# --- Argumentos ---------------------------------------------------------------------------------


def _job_id(value: str) -> str:
    if not _JOB_ID.match(value):
        raise argparse.ArgumentTypeError("job_id con caracteres no válidos")
    return value


def _backend(value: str) -> str:
    if not _BACKEND.match(value):
        raise argparse.ArgumentTypeError("nombre de backend no válido")
    return value


def _seconds(value: str) -> float:
    number = float(value)
    if not 0 <= number <= 6 * 3600:
        raise argparse.ArgumentTypeError("segundos fuera de [0, 21600]")
    return number


def add_parser(subparsers: Any) -> argparse.ArgumentParser:
    """Añade ``qpu`` a los subcomandos de ``umbral``."""
    qpu: argparse.ArgumentParser = subparsers.add_parser(
        "qpu",
        help="ejecución manual en QPU física (IBM Quantum Open Plan)",
        description=__doc__.split("\n\n", 1)[0] if __doc__ else None,
    )
    qpu.add_argument(
        "--summary",
        action="store_true",
        help="escribir resumen y salidas para GitHub Actions",
    )
    commands = qpu.add_subparsers(dest="qpu_command", required=True)

    req = commands.add_parser("check-request", help="valida los inputs de qpu.yml, sin red")
    req.add_argument("--action", required=True, choices=ACTIONS)
    req.add_argument("--experiment", required=True, choices=sorted(PREDICTABLE))
    req.add_argument("--shots", type=int, required=True, choices=SHOT_CHOICES)
    req.add_argument("--mitigation", default="none", choices=MITIGATION_CHOICES)
    req.add_argument("--backend", default="")
    req.add_argument("--job-id", default="")
    req.add_argument("--confirm", default="")

    commands.add_parser("status", help="estado del proveedor, sin red")
    commands.add_parser("check-account", help="barrera económica y backends, sin enviar nada")

    def experiment_args(parser: argparse.ArgumentParser) -> None:
        parser.add_argument("--experiment", required=True, choices=sorted(EXPERIMENTS))
        parser.add_argument("--shots", type=int, default=DEFAULT_SHOTS, choices=SHOT_CHOICES)
        parser.add_argument(
            "--mitigation",
            default="none",
            choices=MITIGATION_CHOICES,
            help="m3: calibración de lectura en el mismo job",
        )
        parser.add_argument("--out", type=Path, default=Path("qpu-runs"))

    def wait_args(parser: argparse.ArgumentParser) -> None:
        parser.add_argument("--wait-timeout", type=_seconds, default=DEFAULT_WAIT_S)
        parser.add_argument("--poll-interval", type=_seconds, default=DEFAULT_POLL_INTERVAL_S)

    experiment_args(commands.add_parser("prepare", help="registro 'prepared', sin red"))

    sub = commands.add_parser("submit", help="envía un job y vuelve sin esperar")
    experiment_args(sub)
    sub.add_argument("--backend", type=_backend, default=None)
    sub.add_argument("--confirm", required=True, help=f'debe ser exactamente "{CONFIRMATION}"')

    pred = commands.add_parser(
        "predict", help="predicción con ruido con la calibración del backend, sin enviar nada"
    )
    pred.add_argument("--experiment", required=True, choices=sorted(PREDICTABLE))
    pred.add_argument("--shots", type=int, default=DEFAULT_SHOTS, choices=SHOT_CHOICES)
    pred.add_argument("--backend", type=_backend, default=None)
    pred.add_argument("--out", type=Path, default=Path("qpu-runs"))

    col = commands.add_parser("collect", help="espera y cierra un registro enviado")
    col.add_argument("--record", type=Path, required=True)
    wait_args(col)

    rec = commands.add_parser("recover", help="reconstruye un registro con el ID del job")
    rec.add_argument("--job-id", type=_job_id, required=True)
    rec.add_argument("--out", type=Path, default=Path("qpu-runs"))
    wait_args(rec)

    rep = commands.add_parser("report", help="informe Markdown, sin red")
    rep.add_argument("--record", type=Path, required=True)
    rep.add_argument("--output", type=Path, default=None)
    return qpu


# --- Salidas -----------------------------------------------------------------------------------


class _Out:
    def __init__(self, environ: Mapping[str, str], *, github: bool, stdout: TextIO) -> None:
        self._environ = environ
        self._github = github
        self._stdout = stdout

    def line(self, text: str) -> None:
        print(text, file=self._stdout)

    def summary(self, markdown: str) -> None:
        path = self._environ.get("GITHUB_STEP_SUMMARY")
        if self._github and path:
            with Path(path).open("a", encoding="utf-8") as handle:
                handle.write(markdown + "\n")

    def output(self, key: str, value: str) -> None:
        path = self._environ.get("GITHUB_OUTPUT")
        if self._github and path:
            with Path(path).open("a", encoding="utf-8") as handle:
                handle.write(f"{key}={value}\n")


def _write_report(record: Record, path: Path) -> Path:
    report = path.with_suffix(".md")
    report.write_text(render_report(record), encoding="utf-8")
    return report


def _exit_for(record: Record) -> int:
    if record["status"] in {"error", "cancelled"}:
        return EXIT_JOB_FAILED
    if record["status"] == "done" and record["evidence"]["class"] != "hardware_measured":
        return EXIT_EVIDENCE_UNVERIFIED
    return 0


def _finish(record: Record, path: Path, out: _Out) -> int:
    report = _write_report(record, path)
    out.line(f"registro: {path}")
    out.line(f"informe: {report}")
    out.line(f"estado: {record['status']} · evidencia: {record['evidence']['class']}")
    if record["status"] in {"submitted", "queued", "running"}:
        job_id = record["job"]["id"]
        out.line(
            f"pendiente: recoge el resultado más tarde con 'umbral qpu recover --job-id {job_id}'"
        )
    out.summary(render_summary(record))
    out.output("record", str(path))
    return _exit_for(record)


# --- Subcomandos --------------------------------------------------------------------------------


def _status(session: Session, out: _Out) -> int:
    status = session.provider.status()
    out.line(f"proveedor: {session.provider.name} · estado: {status}")
    if status == "not_configured":
        out.line(ibm.NOT_CONFIGURED_MESSAGE)
    out.line(f"experimentos permitidos: {', '.join(EXPERIMENTS)}")
    candidates = [key for key in PREDICTABLE if key not in EXPERIMENTS]
    if candidates:
        out.line(f"candidatos (solo predict): {', '.join(candidates)}")
    out.line(
        f"límites: shots {ALLOWED_SHOTS} ({' y '.join(map(str, EXTENDED_SHOTS))} solo en "
        f"circuitos marcados), etapas de qubits aprobadas {QUBIT_STAGES} (cada experimento "
        f"declara la suya), ≤ {MAX_CIRCUITS} circuitos, ≤ "
        f"{MAX_EXECUTIONS_PER_JOB} ejecuciones y ≤ {MAX_EXECUTION_TIME_S} s de QPU por job, "
        f"cuota mínima restante {MIN_REMAINING_SECONDS} s"
    )
    out.summary(f"### UMBRAL · QPU\n\n- Proveedor `{session.provider.name}`: `{status}`")
    return 0


def _check_account(session: Session, out: _Out) -> int:
    account = session.provider.verify_account()
    backends = session.provider.list_backends(min_qubits=2)
    out.line(
        f"cuenta verificada: plan {account.plan} ({account.pricing_type}), región "
        f"{account.region}, instancia {account.instance_fingerprint} (huella)"
    )
    out.line(
        f"cuota restante: {account.usage_remaining_seconds:.0f} s de "
        f"{account.usage_limit_seconds or 0:.0f} s"
    )
    lines = [
        "### UMBRAL · QPU · cuenta verificada",
        "",
        f"- Plan `{account.plan}` (`{account.pricing_type}`), región `{account.region}`",
        f"- Cuota restante: {account.usage_remaining_seconds:.0f} s",
        "",
        "| Backend físico | Qubits | Procesador | Jobs en cola |",
        "|---|---:|---|---:|",
    ]
    for backend in backends:
        out.line(
            f"backend: {backend.name} · {backend.num_qubits} qubits · "
            f"{backend.processor_type or '—'} · cola {backend.pending_jobs}"
        )
        lines.append(
            f"| `{backend.name}` | {backend.num_qubits} | {backend.processor_type or '—'} | "
            f"{'—' if backend.pending_jobs is None else backend.pending_jobs} |"
        )
    if not backends:
        out.line("no hay backends físicos operativos ahora")
    out.summary("\n".join(lines))
    return 0


def _prepare(session: Session, args: argparse.Namespace, out: _Out) -> int:
    record = new_record(
        get_experiment(args.experiment),
        shots=args.shots,
        session=session,
        mitigation=args.mitigation,
    )
    path = save_record(record, record_path(args.out, record["run_id"]))
    return _finish(record, path, out)


def _submit(session: Session, args: argparse.Namespace, out: _Out) -> int:
    if args.confirm != CONFIRMATION:
        out.line(f'confirmación incorrecta: escribe exactamente "{CONFIRMATION}"')
        return EXIT_USAGE

    def on_submitted(handle: JobHandle) -> None:
        out.line(f"job enviado: {handle.job_id} en {handle.backend}")
        out.output("job_id", handle.job_id)
        out.summary(
            f"- Job remoto enviado: `{handle.job_id}` en `{handle.backend}` ({handle.submitted_at})"
        )

    record, path = submit(
        session,
        get_experiment(args.experiment),
        shots=args.shots,
        out_dir=args.out,
        backend_name=args.backend,
        mitigation=args.mitigation,
        on_submitted=on_submitted,
    )
    return _finish(record, path, out)


def _predict(session: Session, args: argparse.Namespace, out: _Out) -> int:
    record, path = predict(
        session,
        get_predictable(args.experiment),
        shots=args.shots,
        out_dir=args.out,
        backend_name=args.backend,
    )
    report = path.with_suffix(".md")
    report.write_text(render_prediction_report(record), encoding="utf-8")
    out.line(f"predicción: {path}")
    out.line(f"informe: {report}")
    for circuit in record["circuits"]:
        verdict = circuit["predicted"]["validation"]["verdict"]
        out.line(f"{circuit['name']}: {verdict['status']} — {verdict['detail']} (simulated)")
    out.summary(render_prediction_summary(record))
    out.output("record", str(path))
    return 0


def _collect(session: Session, args: argparse.Namespace, out: _Out) -> int:
    record = collect(
        session, args.record, timeout_s=args.wait_timeout, poll_interval_s=args.poll_interval
    )
    return _finish(record, args.record, out)


def _recover(session: Session, args: argparse.Namespace, out: _Out) -> int:
    record, path = recover(
        session,
        args.job_id,
        out_dir=args.out,
        timeout_s=args.wait_timeout,
        poll_interval_s=args.poll_interval,
    )
    return _finish(record, path, out)


def _check_request(args: argparse.Namespace, out: _Out) -> int:
    """Valida la petición de ``qpu.yml`` antes de pedir la aprobación del Environment."""
    problems: list[str] = []
    if args.backend and not _BACKEND.match(args.backend):
        problems.append("backend: nombre no válido")
    if args.action == "submit" and args.confirm != CONFIRMATION:
        problems.append(f'confirm: para submit escribe exactamente "{CONFIRMATION}"')
    if args.action == "recover" and not _JOB_ID.match(args.job_id):
        problems.append("job_id: obligatorio para recover, solo letras, números, '_' y '-'")
    if problems:
        for problem in problems:
            out.line(f"petición rechazada: {problem}")
        out.summary(
            "### UMBRAL · QPU · petición rechazada\n\n" + "\n".join(f"- {p}" for p in problems)
        )
        return EXIT_USAGE
    experiment = get_predictable(args.experiment)
    if args.action == "predict":
        return _check_predict(args, experiment, out)
    count = len(experiment.batch)
    widest = max(circuit.num_qubits for circuit in experiment.circuits())
    calibration = calibration_size(widest) if args.mitigation == MITIGATION_METHOD else 0
    estimate = estimate_job(count + calibration, args.shots)
    if args.action == "submit":
        try:
            limits = execution_limits(
                args.shots, max_shots=experiment.max_shots, max_qubits=experiment.max_qubits
            )
            check_estimate(None, limits, estimate)
        except PlanNotAllowedError as exc:
            return _rejected(exc, out)
    lines = [
        "### UMBRAL · QPU · petición",
        "",
        f"- Acción: `{args.action}`",
        f"- Experimento: `{experiment.key}` ({experiment.description}), {count} "
        f"{'circuito' if count == 1 else 'circuitos'} en un job, {args.shots} shots por circuito",
        f"- Backend: `{args.backend or 'el físico operativo con menor cola'}`",
        f"- Mitigación de lectura: M3, {calibration} circuitos de calibración en el mismo job"
        if calibration
        else "- Mitigación de lectura: ninguna (cuentas en bruto)",
        f"- Tiempo de QPU estimado: {estimate.seconds:.2f} s para {estimate.executions} "
        "ejecuciones (fórmula de IBM, sin red; la cuota se comprueba en el paso con secretos)",
        f"- Límites: ≤ {experiment.max_shots} shots por circuito y ≤ {experiment.max_qubits} "
        f"qubits en este experimento, ≤ {MAX_CIRCUITS} circuitos, ≤ {MAX_EXECUTIONS_PER_JOB} "
        f"ejecuciones y ≤ {MAX_EXECUTION_TIME_S} s de QPU por job, cuota mínima restante "
        f"{MIN_REMAINING_SECONDS} s; solo Open Plan gratuito en us-east",
    ]
    if args.action == "recover":
        lines.append(f"- Job a recuperar: `{args.job_id}`")
    for line in lines[2:]:
        out.line(line[2:])
    out.summary("\n".join(lines))
    return 0


def _rejected(exc: PlanNotAllowedError, out: _Out) -> int:
    out.line(f"petición rechazada: {exc}")
    out.summary(f"### UMBRAL · QPU · petición rechazada\n\n- {exc}")
    return exc.exit_code


def _check_predict(args: argparse.Namespace, experiment: HardwareExperiment, out: _Out) -> int:
    """``predict`` no envía nada: solo valida shots y explica qué hará."""
    try:
        check_shots(args.shots, max_shots=experiment.max_shots)
    except PlanNotAllowedError as exc:
        return _rejected(exc, out)
    count = len(experiment.batch)
    stage = (
        f"etapa aprobada de {experiment.max_qubits} qubits"
        if experiment.approved
        else f"candidato de la etapa de {experiment.max_qubits} qubits, aún no aprobada"
    )
    lines = [
        "### UMBRAL · QPU · petición",
        "",
        "- Acción: `predict` (simulación con ruido con la calibración publicada del backend; "
        "no envía ningún job ni gasta cuota)",
        f"- Experimento: `{experiment.key}` ({experiment.description}), {count} "
        f"{'circuito' if count == 1 else 'circuitos'}, {args.shots} shots por circuito para "
        "las cuentas esperadas",
        f"- Etapa: {stage}",
        f"- Backend: `{args.backend or 'el físico operativo con menor cola'}`",
        f"- Límites: ≤ {PREDICT_MAX_QUBITS} qubits activos por circuito (matriz densidad); "
        "la barrera económica se comprueba igual que al enviar",
    ]
    for line in lines[2:]:
        out.line(line[2:])
    out.summary("\n".join(lines))
    return 0


def _report(args: argparse.Namespace, out: _Out) -> int:
    record = load_record(args.record)
    target = args.output or args.record.with_suffix(".md")
    target.write_text(render_report(record), encoding="utf-8")
    out.line(f"informe: {target}")
    out.summary(render_summary(record))
    return 0


def run(
    args: argparse.Namespace,
    *,
    environ: Mapping[str, str] | None = None,
    factory: SessionFactory = default_session,
    stdout: TextIO | None = None,
) -> int:
    """Ejecuta un subcomando ya parseado y traduce errores a códigos de salida."""
    env: Mapping[str, str] = dict(os.environ if environ is None else environ)
    out = _Out(env, github=bool(args.summary), stdout=stdout or sys.stdout)
    command: str = args.qpu_command
    try:
        if command == "report":
            return _report(args, out)
        if command == "check-request":
            return _check_request(args, out)
        session = factory(env)
        handlers: dict[str, Callable[[], int]] = {
            "status": lambda: _status(session, out),
            "check-account": lambda: _check_account(session, out),
            "prepare": lambda: _prepare(session, args, out),
            "submit": lambda: _submit(session, args, out),
            "predict": lambda: _predict(session, args, out),
            "collect": lambda: _collect(session, args, out),
            "recover": lambda: _recover(session, args, out),
        }
        return handlers[command]()
    except HardwareError as exc:
        out.line(f"error: {exc}")
        out.summary(f"### UMBRAL · QPU · error\n\n`{type(exc).__name__}`: {exc}")
        return exc.exit_code
    except (ValueError, FileNotFoundError) as exc:
        out.line(f"error: {exc}")
        return EXIT_USAGE


def main(
    argv: Sequence[str] | None = None,
    *,
    environ: Mapping[str, str] | None = None,
    factory: SessionFactory = default_session,
    stdout: TextIO | None = None,
) -> int:
    """Punto de entrada independiente (``python -m umbral.hardware.cli``) y para pruebas."""
    parser = argparse.ArgumentParser(prog="umbral")
    add_parser(parser.add_subparsers(dest="command", required=True))
    args = parser.parse_args(["qpu", *(argv if argv is not None else sys.argv[1:])])
    return run(args, environ=environ, factory=factory, stdout=stdout)


if __name__ == "__main__":
    raise SystemExit(main())
