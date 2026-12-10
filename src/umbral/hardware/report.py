"""Informe Markdown de un registro ``hardware_run`` (#87, #96).

El informe separa siempre lo medido en hardware de la referencia simulada, en columnas con su
clase de evidencia (METHODOLOGY §2). Si la evidencia no está verificada, la columna medida se
etiqueta ``unverified`` y el informe lo dice antes que cualquier cifra. No incluye credenciales
ni el identificador de la instancia: el registro no los contiene.

Un job puede llevar varios circuitos: el informe da un resumen con una fila por circuito, el
veredicto del experimento completo si lo hay, y después una sección por circuito con sus cuentas
y su validación. Los registros v1 se convierten a v2 antes de escribirse.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any, cast

from umbral.core.hardware import EVIDENCE_CHECKS
from umbral.core.hardware_record import upgrade_hardware_run

__all__ = ["render_report", "render_summary"]

_LIMITATIONS = (
    "Una sola ejecución en un procesador concreto con su calibración del momento: no es "
    "reproducible por semilla y puede cambiar entre ejecuciones.",
    "Sin mitigación de errores, twirling ni desacoplamiento dinámico: son cuentas en bruto.",
    "Medir en la base computacional solo da poblaciones; no certifica entrelazamiento.",
    "Circuitos de pocos qubits: no dicen nada sobre la viabilidad de algoritmos criptográficos "
    "de tamaño real (UMBRAL-0008).",
)

_BATCH_LIMITATION = (
    "Los circuitos de un mismo job comparten calibración, qubits físicos y ventana de "
    "ejecución: sus resultados no son independientes entre sí."
)


def _fmt(value: Any, digits: int = 4) -> str:
    if value is None:
        return "—"
    if isinstance(value, float):
        return f"{value:.{digits}g}"
    return str(value)


def _measured_label(record: Mapping[str, Any]) -> str:
    return (
        "`hardware_measured`"
        if record["evidence"]["class"] == "hardware_measured"
        else "`unverified` (no citar como hardware)"
    )


def _circuits(record: Mapping[str, Any]) -> Sequence[Mapping[str, Any]]:
    return cast("Sequence[Mapping[str, Any]]", record["circuits"])


def _title(record: Mapping[str, Any]) -> str:
    circuits = _circuits(record)
    name = circuits[0]["name"] if len(circuits) == 1 else f"lote de {len(circuits)} circuitos"
    return f"{name} ({record['experiment_id']})"


def _verdict(validation: Mapping[str, Any] | None) -> str:
    if not validation:
        return "—"
    verdict = validation["verdict"]
    return f"`{verdict['status']}` — {verdict['detail']}"


def _cost_line(record: Mapping[str, Any]) -> str:
    """Tiempo de QPU estimado antes del envío frente al facturado por el proveedor."""
    cost = cast("Mapping[str, Any] | None", record.get("cost_estimate"))
    job = cast("Mapping[str, Any] | None", record["job"])
    estimated = (
        f"estimado {_fmt(cost['seconds'])} s antes del envío ({cost['executions']} ejecuciones; "
        f"`estimated`)"
        if cost
        else "estimado —"
    )
    billed = job["qpu_seconds"] if job else None
    billed_text = "— (sin facturar todavía)" if billed is None else f"{_fmt(billed)} s"
    return f"- Tiempo de QPU: {estimated} · facturado {billed_text}"


def render_summary(record: Mapping[str, Any]) -> str:
    """Resumen corto para ``GITHUB_STEP_SUMMARY`` o la consola: estado, job y siguiente paso."""
    record = upgrade_hardware_run(record)
    job = cast("Mapping[str, Any] | None", record["job"])
    backend = cast("Mapping[str, Any] | None", record["backend"])
    circuits = _circuits(record)
    lines = [
        f"### UMBRAL · QPU · {_title(record)}",
        "",
        f"- Estado: `{record['status']}`",
        f"- Evidencia: {_measured_label(record)}",
        f"- Backend: `{backend['name']}`" if backend else "- Backend: —",
        f"- Job remoto: `{job['id']}`" if job else "- Job remoto: — (no enviado)",
        f"- Circuitos en el job: {len(circuits)}",
        _cost_line(record),
        f"- run_id: `{record['run_id']}`",
    ]
    if record["status"] == "submitted" and job:
        lines.append(
            "- Siguiente: `collect` espera el resultado (en `qpu.yml` es el paso siguiente); "
            "si la espera se agota, lanza `qpu.yml` con `action=recover` y "
            f"`job_id={job['id']}`."
        )
    elif record["status"] in {"queued", "running"} and job:
        lines.append(
            "- Pendiente: lanza `qpu.yml` con `action=recover` y "
            f"`job_id={job['id']}` para recoger el resultado."
        )
    validated = [c for c in circuits if c["validation"]]
    if len(circuits) == 1 and validated:
        lines.append(f"- Veredicto: {_verdict(validated[0]['validation'])}")
    elif validated:
        lines.append("- Veredictos:")
        lines += [f"  - `{c['name']}`: {_verdict(c['validation'])}" for c in validated]
    if record["analysis"]:
        lines.append(f"- Veredicto del experimento: {_verdict(record['analysis'])}")
    return "\n".join(lines) + "\n"


def _counts_table(record: Mapping[str, Any], circuit: Mapping[str, Any]) -> list[str]:
    reference = cast("Mapping[str, float]", circuit["reference"]["probabilities"])
    result = cast("Mapping[str, Any] | None", circuit["result"])
    counts: Mapping[str, int] = cast("Mapping[str, int]", result["counts"]) if result else {}
    shots = sum(counts.values())
    keys = sorted(set(reference) | set(counts), key=lambda k: (-counts.get(k, 0), k))
    lines = [
        f"| Resultado (bit 0 a la izquierda) | Cuentas — {_measured_label(record)} | "
        "Frecuencia medida | Probabilidad ideal — `simulated` |",
        "|---|---:|---:|---:|",
    ]
    for key in keys:
        count = counts.get(key)
        freq = None if not shots or count is None else count / shots
        lines.append(
            f"| `{key}` | {_fmt(count)} | {_fmt(freq)} | {_fmt(reference.get(key, 0.0))} |"
        )
    return lines


def _validation_section(validation: Mapping[str, Any], heading: str) -> list[str]:
    verdict = validation["verdict"]
    return [
        heading,
        "",
        f"Criterio: {validation['criterion']}",
        "",
        "| Métrica | Valor |",
        "|---|---:|",
        *[f"| `{k}` | {_fmt(v)} |" for k, v in sorted(validation["metrics"].items())],
        "",
        f"Veredicto: **{verdict['status']}** — {verdict['detail']}",
        "",
    ]


def _summary_table(record: Mapping[str, Any]) -> list[str]:
    lines = [
        "## Resumen por circuito",
        "",
        "| # | Circuito | Qubits | Profundidad transpilada | Layout físico | Veredicto |",
        "|---:|---|---:|---:|---|---|",
    ]
    for index, circuit in enumerate(_circuits(record)):
        lines.append(
            f"| {index} | `{circuit['name']}` | {circuit['num_qubits']} | "
            f"{_fmt(circuit['depth'])} | {circuit['layout'] or '—'} | "
            f"{_verdict(circuit['validation'])} |"
        )
    return [*lines, ""]


def _circuit_section(
    record: Mapping[str, Any], index: int, circuit: Mapping[str, Any]
) -> list[str]:
    lines = [
        f"### {index} · `{circuit['name']}` ({circuit['num_qubits']} qubits)",
        "",
        f"- Profundidad transpilada {_fmt(circuit['depth'])}, layout físico "
        f"{circuit['layout'] or '—'}",
        f"- Puertas transpiladas: {circuit['ops'] or '—'}",
        "",
        *_counts_table(record, circuit),
        "",
        f"Referencia: motor `{circuit['reference']['engine']}` v"
        f"{circuit['reference']['engine_version']} (simulación exacta).",
        "",
    ]
    validation = cast("Mapping[str, Any] | None", circuit["validation"])
    if validation:
        lines += _validation_section(validation, f"#### Validación de `{circuit['name']}`")
    return lines


def render_report(record: Mapping[str, Any]) -> str:
    """Informe completo de una ejecución, validado antes de escribirse."""
    record = upgrade_hardware_run(record)
    provider = cast("Mapping[str, Any] | None", record["provider"])
    backend = cast("Mapping[str, Any] | None", record["backend"])
    job = cast("Mapping[str, Any] | None", record["job"])
    circuits = _circuits(record)
    execution = cast("Mapping[str, Any]", record["execution"])
    software = cast("Mapping[str, Any]", record["software"])
    lines = [
        f"# Ejecución en QPU: {_title(record)}",
        "",
        f"**Evidencia: {_measured_label(record)}** · estado `{record['status']}` · "
        f"run_id `{record['run_id']}`",
        "",
    ]
    checks = cast("Mapping[str, bool] | None", record["evidence"]["checks"])
    if checks is not None:
        lines += ["## Procedencia", "", "| Comprobación | Resultado |", "|---|---|"]
        lines += [f"| `{c}` | {'sí' if checks[c] else '**no**'} |" for c in EVIDENCE_CHECKS]
        lines.append("")
    bullets = [
        f"- Proveedor: `{provider['name']}`, plan `{provider['plan']}` "
        f"(`{provider['pricing_type']}`), región `{provider['region']}`, instancia "
        f"`{provider['instance_fingerprint']}` (huella)"
        if provider
        else "- Proveedor: — (cuenta no verificada)",
        f"- Backend físico: `{backend['name']}` ({backend['num_qubits']} qubits, "
        f"{backend['processor_type'] or 'procesador sin informar'}, versión "
        f"{backend['version'] or '—'})"
        if backend
        else "- Backend físico: —",
        f"- Job remoto: `{job['id']}` (estado del proveedor `{job['provider_status']}`), "
        f"tiempo de QPU facturado al plan: {_fmt(job['qpu_seconds'])} s"
        if job
        else "- Job remoto: —",
        _cost_line(record),
        f"- Cuota de QPU al verificar la cuenta, antes del envío: "
        f"{_fmt(provider['usage_remaining_seconds'])} s restantes de "
        f"{_fmt(provider['usage_limit_seconds'])} s (no descuenta este job)"
        if provider
        else "- Cuota de QPU: —",
        f"- Circuitos en el job: {len(circuits)} (un PUB cada uno) · shots por circuito: "
        f"{execution['shots']} · tiempo máximo de QPU del job: "
        f"{execution['max_execution_time_s']} s",
        f"- Layout inicial compartido: {execution['initial_layout'] or '—'}",
        f"- Software: umbral {software['umbral']}, adaptador {software['adapter']}, "
        f"Python {software['python']}, SDK {dict(software['sdk'])}, commit "
        f"{software['commit'] or '—'}",
    ]
    lines += ["## Ejecución", "", *bullets, "", *_summary_table(record)]
    analysis = cast("Mapping[str, Any] | None", record["analysis"])
    if analysis:
        lines += _validation_section(analysis, "## Veredicto del experimento")
    lines += ["## Resultados por circuito", ""]
    for index, circuit in enumerate(circuits):
        lines += _circuit_section(record, index, circuit)
    calibration = cast("Mapping[str, Any] | None", record["calibration"])
    if calibration and calibration.get("qubits"):
        lines += [
            "## Calibración de los qubits usados",
            "",
            "| Qubit físico | T1 (s) | T2 (s) | Error de lectura |",
            "|---:|---:|---:|---:|",
        ]
        for qubit, values in sorted(
            cast("Mapping[str, Mapping[str, Any]]", calibration["qubits"]).items(),
            key=lambda item: int(item[0]),
        ):
            lines.append(
                f"| {qubit} | {_fmt(values.get('t1_s'))} | {_fmt(values.get('t2_s'))} | "
                f"{_fmt(values.get('readout_error'))} |"
            )
        gates = cast("Mapping[str, float]", calibration.get("two_qubit_gate_errors") or {})
        if gates:
            lines += [
                "",
                "Errores de puertas de dos qubits: "
                + ", ".join(f"`{name}` {_fmt(err)}" for name, err in sorted(gates.items())),
            ]
        lines.append("")
    limitations = [*_LIMITATIONS, *([_BATCH_LIMITATION] if len(circuits) > 1 else [])]
    lines += ["## Limitaciones", "", *[f"- {text}" for text in limitations], ""]
    return "\n".join(lines) + "\n"
