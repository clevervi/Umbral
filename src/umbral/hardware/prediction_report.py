"""Informe Markdown de un registro ``noise_prediction`` (#102).

Todo lo que contiene es ``simulated``: una predicción con un modelo de ruido construido con la
calibración publicada del backend, nunca una medida en hardware. El informe lo dice antes que
cualquier cifra, da el veredicto que tendría cada circuito con las cuentas esperadas, la
calibración usada y las limitaciones del modelo.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

__all__ = ["render_prediction_report", "render_prediction_summary"]

_WARNING = (
    "Predicción simulada con un modelo de ruido, no una medida en hardware: clase de evidencia "
    "`simulated`. No se citan como resultados de la QPU."
)
_LIMITATIONS = (
    "El modelo incluye por puerta relajación térmica (T1, T2 y duración) y un canal "
    "despolarizante que completa el error publicado, y la matriz de asignación de cada qubit "
    "medido. No incluye decoherencia en reposo entre puertas, diafonía, fugas ni la deriva entre "
    "calibraciones: tiende a ser optimista.",
    "La calibración es la que el proveedor publicaba al predecir; la del momento de enviar puede "
    "ser otra.",
    "Las cuentas esperadas son la distribución por los shots, sin muestreo: el veredicto "
    "predicho no incluye la variación estadística de una ejecución real más allá del intervalo "
    "de cada criterio.",
)


def _fmt(value: Any, digits: int = 4) -> str:
    if value is None:
        return "—"
    if isinstance(value, float):
        return f"{value:.{digits}g}"
    return str(value)


def _stage(record: Mapping[str, Any]) -> str:
    execution = record["execution"]
    if execution["stage_approved"]:
        return f"etapa aprobada de {execution['max_qubits']} qubits (se puede enviar)"
    return (
        f"candidato de {execution['max_qubits']} qubits, aún no aprobado para enviar (solo predict)"
    )


def _verdict(validation: Mapping[str, Any]) -> str:
    verdict = validation["verdict"]
    return f"`{verdict['status']}` — {verdict['detail']}"


def _selection_line(record: Mapping[str, Any]) -> str | None:
    selection = record.get("layout_selection")
    if not selection:
        return None
    chosen = selection["chosen"]
    return (
        f"- Selección de layout (`{selection['method']}`, optimización "
        f"{selection['optimization_level']}): {chosen['layout']} en `{chosen['backend']}` "
        f"(puntuación {_fmt(chosen['score'])}, {len(selection['discarded'])} descartados)"
    )


def _selection_section(record: Mapping[str, Any]) -> list[str]:
    selection = record.get("layout_selection")
    if not selection:
        return []
    chosen = selection["chosen"]
    factors = chosen["factors"]
    discarded = selection["discarded"]
    lines = [
        "## Selección de backend y layout",
        "",
        f"- Método `{selection['method']}`, nivel de optimización "
        f"{selection['optimization_level']}, circuito de referencia "
        f"`{selection['reference_circuit']}`",
        f"- Elegido: `{chosen['backend']}`, layout inicial {chosen['layout']} "
        f"(final {chosen['final_layout']}), puntuación {_fmt(chosen['score'])} "
        f"(`2q` {_fmt(factors['two_qubit'])}, `1q` {_fmt(factors['single_qubit'])}, "
        f"lectura {_fmt(factors['readout'])}, coherencia {_fmt(factors['coherence'])}; "
        f"{chosen['two_qubit_gates']} puertas de 2 qubits, profundidad {chosen['depth']})",
    ]
    if discarded:
        lines += [
            "",
            "| Backend | Layout | Puntuación | Puertas 2q | Profundidad | Motivo |",
            "|---|---|---:|---:|---:|---|",
            *[
                f"| `{item['backend']}` | {item['layout'] or '—'} | {_fmt(item['score'])} | "
                f"{_fmt(item['two_qubit_gates'])} | {_fmt(item['depth'])} | {item['reason']} |"
                for item in discarded
            ],
        ]
    return [*lines, ""]


def render_prediction_summary(record: Mapping[str, Any]) -> str:
    """Resumen corto para ``GITHUB_STEP_SUMMARY`` o la consola."""
    backend = record["backend"]
    calibration = record["calibration"]
    lines = [
        f"### UMBRAL · QPU · predicción con ruido · `{record['experiment']}`",
        "",
        f"- {_WARNING}",
        f"- Backend: `{backend['name']}` · calibración {calibration['last_update'] or '—'}",
        *([line] if (line := _selection_line(record)) else []),
        f"- Etapa: {_stage(record)}",
        f"- Shots por circuito: {record['execution']['shots']} · no se envió ningún job",
        f"- run_id: `{record['run_id']}`",
        "- Veredicto predicho:",
    ]
    lines += [
        f"  - `{c['name']}` ({c['num_qubits']} qubits): {_verdict(c['predicted']['validation'])}"
        for c in record["circuits"]
    ]
    if record.get("analysis"):
        lines.append(f"- Veredicto predicho del experimento: {_verdict(record['analysis'])}")
    return "\n".join(lines) + "\n"


def _calibration_section(record: Mapping[str, Any]) -> list[str]:
    calibration = record["calibration"]
    lines = [
        "## Calibración usada",
        "",
        f"Fuente `{calibration['source']}`, última actualización "
        f"{calibration['last_update'] or '—'}.",
        "",
        "| Qubit físico | T1 (s) | T2 (s) | P(1\\|0) | P(0\\|1) | Error de lectura |",
        "|---:|---:|---:|---:|---:|---:|",
    ]
    for qubit, entry in sorted(calibration["qubits"].items(), key=lambda kv: int(kv[0])):
        lines.append(
            f"| {qubit} | {_fmt(entry.get('t1_s'))} | {_fmt(entry.get('t2_s'))} | "
            f"{_fmt(entry.get('prob_meas1_prep0'))} | {_fmt(entry.get('prob_meas0_prep1'))} | "
            f"{_fmt(entry.get('readout_error'))} |"
        )
    gates = [g for g in calibration["gates"] if g["error"]]
    if gates:
        lines += [
            "",
            "| Puerta | Qubits | Error | Duración (s) |",
            "|---|---|---:|---:|",
            *[
                f"| `{g['gate']}` | {g['qubits']} | {_fmt(g['error'])} | {_fmt(g['length_s'])} |"
                for g in gates
            ],
        ]
    return [*lines, ""]


def _circuit_section(index: int, circuit: Mapping[str, Any], shots: int) -> list[str]:
    predicted = circuit["predicted"]
    reference = circuit["reference"]["probabilities"]
    probabilities = predicted["probabilities"]
    counts = predicted["expected_counts"]
    keys = sorted(set(probabilities) | set(reference), key=lambda k: -probabilities.get(k, 0.0))
    shown = keys[:16]
    lines = [
        f"### {index} · `{circuit['name']}` ({circuit['num_qubits']} qubits)",
        "",
        f"- Profundidad transpilada {circuit['depth']}, layout físico {circuit['layout']}, "
        f"qubits activos {circuit['active_qubits']}",
        f"- Puertas transpiladas: {circuit['ops']}",
        "",
        "| Resultado (bit 0 a la izquierda) | Probabilidad predicha — `simulated` | "
        f"Cuentas esperadas ({shots} shots) | Probabilidad ideal — `simulated` |",
        "|---|---:|---:|---:|",
        *[
            f"| `{k}` | {_fmt(probabilities.get(k, 0.0))} | {counts.get(k, 0)} | "
            f"{_fmt(reference.get(k, 0.0))} |"
            for k in shown
        ],
    ]
    if len(keys) > len(shown):
        lines.append(f"\n{len(keys) - len(shown)} resultados más, todos en el registro JSON.")
    validation = predicted["validation"]
    lines += [
        "",
        f"Criterio: {validation['criterion']}",
        "",
        "| Métrica predicha | Valor |",
        "|---|---:|",
        *[f"| `{k}` | {_fmt(v)} |" for k, v in sorted(validation["metrics"].items())],
        "",
        f"Veredicto predicho: **{validation['verdict']['status']}** — "
        f"{validation['verdict']['detail']}",
        "",
    ]
    return lines


def _analysis_section(record: Mapping[str, Any]) -> list[str]:
    analysis = record.get("analysis")
    if not analysis:
        return []
    return [
        "## Veredicto predicho del experimento",
        "",
        f"Criterio: {analysis['criterion']}",
        "",
        "| Métrica predicha | Valor |",
        "|---|---:|",
        *[f"| `{k}` | {_fmt(v)} |" for k, v in sorted(analysis["metrics"].items())],
        "",
        f"Veredicto predicho: **{analysis['verdict']['status']}** — "
        f"{analysis['verdict']['detail']}",
        "",
    ]


def render_prediction_report(record: Mapping[str, Any]) -> str:
    """Informe completo: procedencia, modelo, resumen, sección por circuito y calibración."""
    provider = record["provider"]
    backend = record["backend"]
    model = record["model"]
    execution = record["execution"]
    software = record["software"]
    lines = [
        f"# Predicción con ruido: `{record['experiment']}` ({record['experiment_id']})",
        "",
        f"**{_WARNING}** run_id `{record['run_id']}`.",
        "",
        "## Procedencia",
        "",
        f"- Cuenta verificada: proveedor `{provider['name']}`, plan `{provider['plan']}` "
        f"(`{provider['pricing_type']}`), región `{provider['region']}`, instancia "
        f"`{provider['instance_fingerprint']}` (huella). No se envió ningún job ni se gastó "
        "cuota.",
        f"- Backend físico: `{backend['name']}` ({backend['num_qubits']} qubits, "
        f"{backend['processor_type'] or '—'}, versión {backend['version'] or '—'})",
        f"- Etapa: {_stage(record)}",
        f"- Layout inicial compartido: {execution['initial_layout']} · shots por circuito: "
        f"{execution['shots']}",
        f"- Modelo: `{model['simulator']}`, método `{model['method']}`, componentes "
        f"{', '.join(f'`{c}`' for c in model['components'])}",
        *[f"- Nota del modelo: {note}" for note in model["notes"]],
        f"- Software: umbral {software['umbral']}, adaptador {software['adapter']}, Python "
        f"{software['python']}, SDK {dict(software['sdk'])}, commit {software['commit'] or '—'}",
        "",
        *_selection_section(record),
        "## Resumen por circuito",
        "",
        "| # | Circuito | Qubits | Profundidad | Layout físico | Veredicto predicho |",
        "|---:|---|---:|---:|---|---|",
        *[
            f"| {i} | `{c['name']}` | {c['num_qubits']} | {c['depth']} | {c['layout']} | "
            f"{_verdict(c['predicted']['validation'])} |"
            for i, c in enumerate(record["circuits"])
        ],
        "",
        *_analysis_section(record),
        "## Predicción por circuito",
        "",
    ]
    for index, circuit in enumerate(record["circuits"]):
        lines += _circuit_section(index, circuit, int(execution["shots"]))
    lines += _calibration_section(record)
    lines += ["## Limitaciones", "", *[f"- {item}" for item in _LIMITATIONS]]
    return "\n".join(lines) + "\n"
