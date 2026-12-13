"""Informe Markdown de un registro ``hardware_run`` (#87, #96).

El informe separa siempre lo medido en hardware de la referencia simulada, en columnas con su
clase de evidencia (METHODOLOGY §2). Si la evidencia no está verificada, la columna medida se
etiqueta ``unverified`` y el informe lo dice antes que cualquier cifra. No incluye credenciales
ni el identificador de la instancia: el registro no los contiene.

Un job puede llevar varios circuitos: el informe da un resumen con una fila por circuito, el
veredicto del experimento completo si lo hay, y después una sección por circuito con sus cuentas
y su validación. Los registros v1 se convierten a v2 antes de escribirse.

Con mitigación de lectura (#101), cada cifra mitigada aparece junto a la bruta, en su propia
columna con la clase ``hardware_mitigated`` (o ``unverified`` si las cuentas no lo están), y una
sección da las matrices de asignación calibradas en el mismo job. La cifra de cada circuito es
``P(ideal)``, o la paridad en los circuitos de fase de ``ghz_parity`` (#104), cuya referencia
cubre casi todos los resultados; si el experimento lo define, el análisis mitigado del lote
completo va aparte, sin veredicto.

Las tablas de cuentas muestran los :data:`MAX_TABLE_ROWS` resultados más frecuentes; el resto
está en el registro JSON.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any, Final, cast

from umbral.core.hardware import EVIDENCE_CHECKS
from umbral.core.hardware_record import upgrade_hardware_run
from umbral.research.ghz_parity import EXPERIMENT_ID as PARITY_ID
from umbral.research.ghz_parity import parity

__all__ = [
    "MAX_TABLE_ROWS",
    "render_report",
    "render_summary",
    "selection_line",
    "selection_section",
]

MAX_TABLE_ROWS: Final = 32
"""Filas de la tabla de cuentas de cada circuito: los resultados más frecuentes."""

_FIRST_LIMITATION = (
    "Una sola ejecución en un procesador concreto con su calibración del momento: no es "
    "reproducible por semilla y puede cambiar entre ejecuciones."
)
_RAW_LIMITATION = (
    "Sin mitigación de errores, twirling ni desacoplamiento dinámico: son cuentas en bruto."
)
_MITIGATION_LIMITATION = (
    "Las cuentas y su validación son en bruto. Las cifras mitigadas con M3 van aparte: suponen "
    "errores de lectura independientes por qubit, no corrigen errores de puertas y pueden dar "
    "cuasiprobabilidades negativas. Sin twirling ni desacoplamiento dinámico."
)
_POPULATIONS_LIMITATION = (
    "Medir en la base computacional solo da poblaciones; no certifica entrelazamiento."
)
_PARITY_LIMITATION = (
    "F > 0.5 certifica entrelazamiento genuino de n qubits suponiendo que los circuitos de un "
    "tamaño preparan el mismo estado (mismo job, qubits y calibración) y que las fases de las "
    "puertas son las nominales. El intervalo de F es normal (método delta) y C está sesgada "
    "hacia arriba en ~sigma²/C. La fase θ que se reporta no se corrige: la fidelidad es con el GHZ "
    "de fase óptima."
)
_SCALE_LIMITATION = (
    "Circuitos de pocos qubits: no dicen nada sobre la viabilidad de algoritmos criptográficos "
    "de tamaño real (UMBRAL-0008)."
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


def _mitigated_label(record: Mapping[str, Any]) -> str:
    return (
        "`hardware_mitigated`"
        if record["evidence"]["class"] == "hardware_measured"
        else "`unverified` (mitigada; no citar como hardware)"
    )


def _readout(record: Mapping[str, Any]) -> Mapping[str, Any] | None:
    return cast("Mapping[str, Any] | None", record.get("readout_mitigation"))


def _mitigated(circuit: Mapping[str, Any]) -> Mapping[str, Any] | None:
    return cast("Mapping[str, Any] | None", circuit.get("mitigated"))


def _raw_metric(circuit: Mapping[str, Any], name: str) -> object:
    validation = cast("Mapping[str, Any] | None", circuit["validation"])
    return validation["metrics"].get(name) if validation else None


def _headline(circuit: Mapping[str, Any]) -> tuple[str, object, object] | None:
    """Cifra que resume un circuito mitigado: ``(nombre, bruta, mitigada)``. La paridad si su
    validación la da (circuitos de fase de ``ghz_parity``); si no, ``P(ideal)``."""
    mitigated = _mitigated(circuit)
    if not mitigated:
        return None
    if _raw_metric(circuit, "parity") is not None:
        quasi = cast("Mapping[str, float]", mitigated["quasi_probabilities"])
        return "paridad", _raw_metric(circuit, "parity"), parity(quasi)
    return "P(ideal)", _raw_metric(circuit, "p_ideal"), mitigated["metrics"]["p_ideal"]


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


def _sampler_options_line(execution: Mapping[str, Any]) -> str | None:
    options = cast("Mapping[str, Any]", execution["options"])
    dd = bool(options.get("dynamical_decoupling"))
    twirl_gates = bool(options.get("twirling_enable_gates"))
    twirl_measure = bool(options.get("twirling_enable_measure"))
    rep_delay = options.get("rep_delay")
    if not (dd or twirl_gates or twirl_measure or rep_delay is not None):
        return None
    parts: list[str] = []
    if dd:
        seq = options.get("dd_sequence")
        parts.append(f"desacoplamiento dinámico ({seq})" if seq else "desacoplamiento dinámico")
    if twirl_gates or twirl_measure:
        parts.append(
            f"twirling (puertas {'sí' if twirl_gates else 'no'}, "
            f"medida {'sí' if twirl_measure else 'no'})"
        )
    if rep_delay is not None:
        parts.append(f"`rep_delay` {_fmt(rep_delay)} s")
    return "- Opciones activas del Sampler: " + " · ".join(parts)


def _quota_after(record: Mapping[str, Any]) -> Mapping[str, Any] | None:
    return cast("Mapping[str, Any] | None", record.get("quota_after"))


def _quota_summary_line(record: Mapping[str, Any]) -> str | None:
    quota = _quota_after(record)
    if not quota:
        return None
    provider = cast("Mapping[str, Any] | None", record["provider"])
    if quota["error"] is not None:
        before = f"antes {_fmt(provider['usage_remaining_seconds'])} s · " if provider else ""
        return f"- Cuota de QPU: {before}después no disponible ({quota['error']})"
    after = _fmt(quota["usage_remaining_seconds"])
    if provider is None:
        return f"- Cuota de QPU después del job: {after} s restantes"
    before = _fmt(provider["usage_remaining_seconds"])
    delta = _fmt(quota["delta_seconds"])
    return (
        f"- Cuota de QPU: antes {before} s · después {after} s "
        f"(variación {delta} s; la contabilidad del proveedor puede ir con retraso)"
    )


def _quota_report_line(record: Mapping[str, Any]) -> str | None:
    quota = _quota_after(record)
    if not quota:
        return None
    if quota["error"] is not None:
        return (
            f"- Cuota de QPU tras el job (consulta a las {quota['checked_at']}): "
            f"no disponible ({quota['error']})"
        )
    after = _fmt(quota["usage_remaining_seconds"])
    limit = _fmt(quota["usage_limit_seconds"])
    delta = _fmt(quota["delta_seconds"])
    return (
        f"- Cuota de QPU tras el job (leída a las {quota['checked_at']}): "
        f"{after} s restantes de {limit} s · variación frente a antes del envío: {delta} s "
        "(la contabilidad del proveedor puede tardar en reflejar el job)"
    )


def _selection(record: Mapping[str, Any]) -> Mapping[str, Any] | None:
    return cast("Mapping[str, Any] | None", record.get("layout_selection"))


def _cell(value: object) -> str:
    return " ".join(str(value).splitlines()).replace("|", "/")


def selection_line(record: Mapping[str, Any]) -> str | None:
    """Línea resumen de ``layout_selection`` (#99), compartida con ``prediction_report``."""
    selection = _selection(record)
    if not selection:
        return None
    chosen = cast("Mapping[str, Any]", selection["chosen"])
    discarded = cast("Sequence[Mapping[str, Any]]", selection["discarded"])
    return (
        f"- Selección de layout (`{selection['method']}`, optimización "
        f"{selection['optimization_level']}): {chosen['layout']} en `{chosen['backend']}` "
        f"(puntuación {_fmt(chosen['score'])}, {len(discarded)} descartados)"
    )


def selection_section(record: Mapping[str, Any]) -> list[str]:
    """Sección Markdown de ``layout_selection`` (#99), compartida con ``prediction_report``."""
    selection = _selection(record)
    if not selection:
        return []
    chosen = cast("Mapping[str, Any]", selection["chosen"])
    factors = cast("Mapping[str, Any]", chosen["factors"])
    discarded = cast("Sequence[Mapping[str, Any]]", selection["discarded"])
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
                f"{_fmt(item['two_qubit_gates'])} | {_fmt(item['depth'])} | "
                f"{_cell(item['reason'])} |"
                for item in discarded
            ],
        ]
    return [*lines, ""]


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
        *([line] if (line := selection_line(record)) else []),
        _cost_line(record),
        *([line] if (line := _quota_summary_line(record)) else []),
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
    readout = _readout(record)
    if readout:
        lines.append(
            f"- Mitigación de lectura: M3, {len(readout['circuits'])} circuitos de calibración "
            "en el mismo job"
        )
        for circuit in circuits:
            headline = _headline(circuit)
            if headline:
                name, raw, mitigated = headline
                lines.append(
                    f"  - `{circuit['name']}`: {name} bruta {_fmt(raw)} "
                    f"({_measured_label(record)}) · mitigada {_fmt(mitigated)} "
                    f"({_mitigated_label(record)})"
                )
        lines += [f"  - {note}" for note in readout["notes"]]
        analysis = _analysis_mitigated(record)
        if analysis:
            lines.append(
                f"- Análisis mitigado del experimento ({_mitigated_label(record)}, sin "
                f"veredicto): {_metrics_inline(analysis['metrics'])}"
            )
    return "\n".join(lines) + "\n"


def _analysis_mitigated(record: Mapping[str, Any]) -> Mapping[str, Any] | None:
    return cast("Mapping[str, Any] | None", record.get("analysis_mitigated"))


def _metrics_inline(metrics: Mapping[str, float]) -> str:
    return ", ".join(f"`{k}` {_fmt(v)}" for k, v in sorted(metrics.items()))


def _counts_table(record: Mapping[str, Any], circuit: Mapping[str, Any]) -> list[str]:
    reference = cast("Mapping[str, float]", circuit["reference"]["probabilities"])
    result = cast("Mapping[str, Any] | None", circuit["result"])
    counts: Mapping[str, int] = cast("Mapping[str, int]", result["counts"]) if result else {}
    shots = sum(counts.values())
    keys = sorted(
        set(reference) | set(counts), key=lambda k: (-counts.get(k, 0), -reference.get(k, 0.0), k)
    )
    mitigated = _mitigated(circuit)
    quasi = cast("Mapping[str, float]", mitigated["quasi_probabilities"]) if mitigated else None
    extra = f" Cuasiprobabilidad M3 — {_mitigated_label(record)} |" if quasi is not None else ""
    lines = [
        f"| Resultado (bit 0 a la izquierda) | Cuentas — {_measured_label(record)} | "
        f"Frecuencia medida |{extra} Probabilidad ideal — `simulated` |",
        "|---|---:|---:|" + ("---:|" if quasi is not None else "") + "---:|",
    ]
    for key in keys[:MAX_TABLE_ROWS]:
        count = counts.get(key)
        freq = None if not shots or count is None else count / shots
        column = f" {_fmt(quasi.get(key))} |" if quasi is not None else ""
        lines.append(
            f"| `{key}` | {_fmt(count)} | {_fmt(freq)} |{column} {_fmt(reference.get(key, 0.0))} |"
        )
    if len(keys) > MAX_TABLE_ROWS:
        hidden = keys[MAX_TABLE_ROWS:]
        lines += [
            "",
            f"{len(hidden)} resultados más ({sum(counts.get(k, 0) for k in hidden)} cuentas), "
            "todos en el registro JSON.",
        ]
    return lines


def _mitigation_section(record: Mapping[str, Any], circuit: Mapping[str, Any]) -> list[str]:
    mitigated = _mitigated(circuit)
    headline = _headline(circuit)
    if not mitigated or not headline:
        return []
    metrics = cast("Mapping[str, float]", mitigated["metrics"])
    name, raw, value = headline
    first = (
        f"| `p_ideal` | {_fmt(raw)} | {_fmt(value)} |"
        if name == "P(ideal)"
        else f"| `parity` | {_fmt(raw)} | {_fmt(value)} |"
    )
    return [
        f"#### Mitigación de lectura de `{circuit['name']}` (M3)",
        "",
        f"| Métrica | Bruta — {_measured_label(record)} | Mitigada — {_mitigated_label(record)} |",
        "|---|---:|---:|",
        first,
        f"| `tvd` | {_fmt(_raw_metric(circuit, 'tvd'))} | {_fmt(metrics['tvd'])} |",
        "",
        f"Distancia de Hamming {mitigated['distance']}; sobrecoste de muestreo "
        f"‖W⁻¹‖₁² = {_fmt(mitigated['mitigation_overhead'])}. El veredicto usa las cuentas en "
        "bruto.",
        "",
    ]


def _readout_section(record: Mapping[str, Any]) -> list[str]:
    readout = _readout(record)
    if not readout:
        return []
    lines = [
        "## Calibración de lectura (M3, en el mismo job)",
        "",
        f"- Método `{readout['method']}` con calibración `{readout['calibration']}` "
        f"({len(readout['circuits'])} circuitos), implementación `{readout['implementation']}`",
        f"- Qubits físicos calibrados: {readout['qubits'] or '—'}",
    ]
    assignment = cast("Sequence[Mapping[str, Any]] | None", readout["assignment"])
    if assignment:
        lines += [
            "",
            f"| Qubit físico | P(0 \\| 0) — {_measured_label(record)} | P(1 \\| 1) | "
            "Error de lectura medio |",
            "|---:|---:|---:|---:|",
        ]
        for item in assignment:
            error = 1 - (float(item["p0_given_0"]) + float(item["p1_given_1"])) / 2
            lines.append(
                f"| {item['qubit']} | {_fmt(item['p0_given_0'])} | {_fmt(item['p1_given_1'])} | "
                f"{_fmt(error)} |"
            )
    lines += ["", *[f"- {note}" for note in readout["notes"]]]
    return [*lines, ""] if readout["notes"] else lines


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


def _mitigated_analysis_section(record: Mapping[str, Any]) -> list[str]:
    analysis = _analysis_mitigated(record)
    if not analysis:
        return []
    return [
        f"## Análisis mitigado del experimento (M3) — {_mitigated_label(record)}",
        "",
        "Mismas métricas que el veredicto del experimento, calculadas con las cuasiprobabilidades "
        "mitigadas de todos los circuitos. Sin intervalo ni veredicto: el veredicto usa las "
        "cuentas en bruto.",
        "",
        "| Métrica | Mitigada |",
        "|---|---:|",
        *[f"| `{k}` | {_fmt(v)} |" for k, v in sorted(analysis["metrics"].items())],
        "",
    ]


def _summary_table(record: Mapping[str, Any]) -> list[str]:
    with_readout = _readout(record) is not None
    extra = " P(ideal) mitigada (M3) |" if with_readout else ""
    lines = [
        "## Resumen por circuito",
        "",
        f"| # | Circuito | Qubits | Profundidad transpilada | Layout físico | Veredicto |{extra}",
        "|---:|---|---:|---:|---|---|" + ("---:|" if with_readout else ""),
    ]
    for index, circuit in enumerate(_circuits(record)):
        headline = _headline(circuit)
        value = "—"
        if headline is not None:
            name, _, mitigated = headline
            value = _fmt(mitigated) + ("" if name == "P(ideal)" else " (paridad)")
        column = f" {value} |" if with_readout else ""
        lines.append(
            f"| {index} | `{circuit['name']}` | {circuit['num_qubits']} | "
            f"{_fmt(circuit['depth'])} | {circuit['layout'] or '—'} | "
            f"{_verdict(circuit['validation'])} |{column}"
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
    return lines + _mitigation_section(record, circuit)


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
        *([line] if (line := _quota_report_line(record)) else []),
        f"- Circuitos en el job: {len(circuits)} (un PUB cada uno) · shots por circuito: "
        f"{execution['shots']} · tiempo máximo de QPU del job: "
        f"{execution['max_execution_time_s']} s",
        f"- Layout inicial compartido: {execution['initial_layout'] or '—'}",
        *([line] if (line := _sampler_options_line(execution)) else []),
        f"- Software: umbral {software['umbral']}, adaptador {software['adapter']}, "
        f"Python {software['python']}, SDK {dict(software['sdk'])}, commit "
        f"{software['commit'] or '—'}",
    ]
    lines += [
        "## Ejecución",
        "",
        *bullets,
        "",
        *selection_section(record),
        *_summary_table(record),
    ]
    analysis = cast("Mapping[str, Any] | None", record["analysis"])
    if analysis:
        lines += _validation_section(analysis, "## Veredicto del experimento")
    lines += _mitigated_analysis_section(record)
    lines += ["## Resultados por circuito", ""]
    for index, circuit in enumerate(circuits):
        lines += _circuit_section(record, index, circuit)
    calibration = cast("Mapping[str, Any] | None", record["calibration"])
    if calibration and calibration.get("qubits"):
        complete = "format" in calibration  # noise_calibration.v1 (#140)
        lines += ["## Calibración de los qubits usados", ""]
        if complete:
            lines += [
                f"Calibración `{calibration['source']}` con `last_update` "
                f"{calibration['last_update'] or 'no publicado'}, leída por UMBRAL a las "
                f"{calibration['captured_at']}. Formato `{calibration['format']}`.",
                "",
                "| Qubit físico | T1 (s) | T2 (s) | Error de lectura | P(1\\|0) | P(0\\|1) "
                "| Duración de lectura (s) |",
                "|---:|---:|---:|---:|---:|---:|---:|",
            ]
        else:
            lines += [
                "| Qubit físico | T1 (s) | T2 (s) | Error de lectura |",
                "|---:|---:|---:|---:|",
            ]
        for qubit, values in sorted(
            cast("Mapping[str, Mapping[str, Any]]", calibration["qubits"]).items(),
            key=lambda item: int(item[0]),
        ):
            row = (
                f"| {qubit} | {_fmt(values.get('t1_s'))} | {_fmt(values.get('t2_s'))} | "
                f"{_fmt(values.get('readout_error'))} |"
            )
            if complete:
                row += (
                    f" {_fmt(values.get('prob_meas1_prep0'))} |"
                    f" {_fmt(values.get('prob_meas0_prep1'))} |"
                    f" {_fmt(values.get('readout_length_s'))} |"
                )
            lines.append(row)
        gates = cast("Mapping[str, float]", calibration.get("two_qubit_gate_errors") or {})
        if gates:
            lines += [
                "",
                "Errores de puertas de dos qubits: "
                + ", ".join(f"`{name}` {_fmt(err)}" for name, err in sorted(gates.items())),
            ]
        lines.append("")
    lines += _readout_section(record)
    options = cast("Mapping[str, Any]", execution["options"])
    has_dd_or_twirl = bool(
        options.get("dynamical_decoupling")
        or options.get("twirling")
        or options.get("twirling_enable_gates")
        or options.get("twirling_enable_measure")
    )
    raw_limitation = (
        "Las cuentas y su validación son en bruto (sin mitigación de lectura M3)."
        if has_dd_or_twirl
        else _RAW_LIMITATION
    )
    mitigation_limitation = (
        "Las cuentas y su validación son en bruto. Las cifras mitigadas con M3 van aparte: "
        "suponen errores de lectura independientes por qubit, no corrigen errores de puertas y "
        "pueden dar cuasiprobabilidades negativas."
        if has_dd_or_twirl
        else _MITIGATION_LIMITATION
    )
    limitations = [
        _FIRST_LIMITATION,
        mitigation_limitation if _readout(record) else raw_limitation,
        _PARITY_LIMITATION if record["experiment_id"] == PARITY_ID else _POPULATIONS_LIMITATION,
        _SCALE_LIMITATION,
        *([_BATCH_LIMITATION] if len(circuits) > 1 else []),
    ]
    lines += ["## Limitaciones", "", *[f"- {text}" for text in limitations], ""]
    return "\n".join(lines) + "\n"
