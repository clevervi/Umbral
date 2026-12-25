"""Agregación e informe del techo de qubits por método y motor (#13, R03).

El informe separa los límites de UMBRAL (``code_cap`` y ``estimate``) de los del método y propone
umbrales para la selección automática, sin aplicarlos.
"""

from __future__ import annotations

import json
import statistics
from collections import defaultdict
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any, Final, cast

from umbral.benchmarking.limits import (
    COMBOS,
    DENSE_START,
    FAMILIES,
    MAX_N,
    REPS,
    Combo,
    Family,
    Output,
    applies,
    combo_from_key,
    is_scalable,
)
from umbral.core.contracts import JSONValue
from umbral.reporting.plots import ChartMeta, ChartSeries, DataPoint, plot_scaling_svg

__all__ = ["SCHEMA", "analyze", "load_results", "render_curves", "render_markdown"]

SCHEMA: Final = "umbral.engine-limits.v1"

_FAMILY_LABEL: Final[dict[Family, str]] = {
    "ghz": "GHZ",
    "qft": "QFT",
    "layers8": "Capas, profundidad 8",
    "layersn": "Capas, profundidad n",
}
_CAUSE_LABEL: Final[dict[str, str]] = {
    "code_cap": "tope de UMBRAL",
    "estimate": "estimación de UMBRAL",
    "memory": "memoria",
    "timeout": "tiempo",
    "engine_error": "error del motor",
}
_PHASE_LABEL: Final = {
    "build": "al construir el circuito",
    "translate": "al traducir el circuito",
}
"""Fases anteriores a la simulación: ahí el límite es del código Python, no del método."""

_OUTPUTS: Final[tuple[Output, ...]] = ("exact", "shots", "native")
_GIB: Final = 1 << 30
_MIN_SECONDS: Final = 1e-6
"""El eje logarítmico no admite 0 s."""


def _engine_label(combo: Combo) -> str:
    return f"{combo.engine} · {combo.method} · {combo.precision}"


def load_results(input_dir: Path) -> dict[str, dict[str, JSONValue]]:
    """Resúmenes de job de ``input_dir``, por clave y en orden alfabético.

    Raises:
        ValueError: si un archivo no es un resumen válido o una combinación aparece dos veces.
    """
    results: dict[str, dict[str, JSONValue]] = {}
    for path in sorted(input_dir.rglob("*.json")):
        data: Any = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            raise ValueError(f"{path.name}: no es un resumen {SCHEMA}")
        job = cast("dict[str, JSONValue]", data)
        if job.get("schema") != SCHEMA:
            raise ValueError(f"{path.name}: esquema inesperado {job.get('schema')!r}")
        key = combo_from_key(str(job.get("combo"))).key
        if key in results:
            raise ValueError(f"combinación repetida: {key}")
        results[key] = job
    return dict(sorted(results.items()))


# --------------------------------------------------------------------------------------------
# Análisis
# --------------------------------------------------------------------------------------------


def _incompatible(results: Mapping[str, Mapping[str, JSONValue]]) -> list[JSONValue]:
    problems: list[JSONValue] = []
    for field in ("git_sha", "run_id"):
        values = sorted({str(job.get(field)) for job in results.values()})
        if len(values) > 1:
            problems.append(f"{field} distintos: {', '.join(values)}")
    smoke = sorted(key for key, job in results.items() if job.get("mode") != "campaign")
    if smoke:
        problems.append(f"no son de campaña: {', '.join(smoke)}")
    return problems


def _families(job: Mapping[str, JSONValue]) -> dict[str, dict[str, JSONValue]]:
    return cast("dict[str, dict[str, JSONValue]]", job["families"])


def _proposal(combo: Combo, job: Mapping[str, JSONValue]) -> dict[str, JSONValue] | None:
    """Menor umbral entre las familias; ``None`` si falta alguna o ninguna tiene límite."""
    if combo.output == "native":
        return None
    entries = _families(job)
    worst: tuple[int, str, str] | None = None
    for family in FAMILIES:
        if not applies(combo, family):
            continue
        entry = entries.get(family)
        if entry is None or entry["valid"] is not True:
            return None
        if entry["status"] == "no_limit":
            continue
        threshold = entry["threshold"]
        if not isinstance(threshold, int):
            return None
        if worst is None or threshold < worst[0]:
            worst = (threshold, family, str(entry["cause"]))
    if worst is None:
        return None
    return {"combo": combo.key, "max_qubits": worst[0], "family": worst[1], "cause": worst[2]}


def _job_host(job: Mapping[str, JSONValue]) -> dict[str, JSONValue]:
    environment = cast("dict[str, Any]", job.get("environment") or {})
    return {
        "cpu": environment.get("cpu", {}).get("model"),
        "memory_total_bytes": environment.get("memory", {}).get("total_bytes"),
    }


def analyze(results: Mapping[str, Mapping[str, JSONValue]]) -> dict[str, JSONValue]:
    """Reúne los límites de todos los jobs. No depende del orden de ``results``."""
    present = [c for c in COMBOS if c.key in results]
    limits: dict[str, JSONValue] = {
        c.key: cast("JSONValue", _families(results[c.key])) for c in present
    }
    proposals = [p for c in present if (p := _proposal(c, results[c.key])) is not None]
    first: Mapping[str, JSONValue] = results[present[0].key] if present else {}
    return {
        "schema": "umbral.engine-limits-analysis.v1",
        "git_sha": first.get("git_sha"),
        "run_id": first.get("run_id"),
        "missing": [c.key for c in COMBOS if c.key not in results],
        "incompatible": _incompatible(results),
        "limits": limits,
        "proposals": cast("list[JSONValue]", proposals),
        "hosts": {c.key: _job_host(results[c.key]) for c in present},
    }


# --------------------------------------------------------------------------------------------
# Informe
# --------------------------------------------------------------------------------------------


def _cause_text(entry: Mapping[str, JSONValue]) -> str:
    text = _CAUSE_LABEL.get(str(entry["cause"]), str(entry["cause"]))
    where = _PHASE_LABEL.get(str(entry["failure_phase"]))
    return text if where is None else f"{text}, {where}"


def _measured_text(entry: Mapping[str, JSONValue]) -> str:
    match entry["status"]:
        case "threshold":
            return f"{entry['threshold']} ({_cause_text(entry)})"
        case "no_limit":
            return f"sin límite hasta {MAX_N}"
        case "none_ok":
            return f"menos de {DENSE_START[0]} ({_cause_text(entry)})"
        case _:
            return "no medido"


def _cell(combo: Combo | None, family: Family, limits: Mapping[str, Any]) -> str:
    if combo is None or not applies(combo, family):
        return "no aplica"
    if combo.key not in limits:
        return "falta el job"
    entry = limits[combo.key].get(family)
    if entry is None or entry["valid"] is None:
        return "no medido"
    if entry["valid"] is True:
        return _measured_text(entry)
    # Con detalle, la validación se cortó o falló: no llegó a comparar ningún resultado.
    return "validación no completada" if entry["validation_detail"] else "inválido"


def _limits_table(limits: Mapping[str, Any]) -> list[str]:
    by_engine: dict[str, dict[Output, Combo]] = defaultdict(dict)
    for combo in COMBOS:
        by_engine[_engine_label(combo)][combo.output] = combo
    lines = [
        "| Motor y método | Circuito | Uso actual, exacto | Uso actual, muestreado "
        "| Límite del método |",
        "|---|---|---|---|---|",
    ]
    for label, outputs in by_engine.items():
        for family in FAMILIES:
            cells = [_cell(outputs.get(output), family, limits) for output in _OUTPUTS]
            lines.append(f"| {label} | {_FAMILY_LABEL[family]} | {' | '.join(cells)} |")
    return lines


def _proposal_lines(proposals: Sequence[Mapping[str, Any]]) -> list[str]:
    if not proposals:
        return ["Ninguna combinación tiene todas sus familias medidas y validadas."]
    lines = ["| Combinación | `max_qubits` | Circuito que lo fija | Causa |", "|---|---:|---|---|"]
    lines.extend(
        f"| `{p['combo']}` | {p['max_qubits']} | {_FAMILY_LABEL[p['family']]} "
        f"| {_CAUSE_LABEL.get(p['cause'], p['cause'])} |"
        for p in proposals
    )
    return lines


def _host_lines(hosts: Mapping[str, Mapping[str, Any]]) -> list[str]:
    lines = ["| Job | CPU | Memoria total |", "|---|---|---:|"]
    for key, host in hosts.items():
        total = host["memory_total_bytes"]
        memory = f"{total / _GIB:.2f} GiB" if isinstance(total, int) else "desconocida"
        lines.append(f"| `{key}` | {host['cpu'] or 'desconocida'} | {memory} |")
    return lines


def render_markdown(analysis: Mapping[str, JSONValue]) -> str:
    """Informe legible: avisos, límites, propuestas, máquinas y advertencias."""
    data = cast("Mapping[str, Any]", analysis)
    lines = [
        "# Techo de qubits por método y motor",
        "",
        f"Run `{data['run_id']}`, commit `{data['git_sha']}`.",
        "",
    ]
    if data["missing"]:
        lines += ["**Faltan jobs:** " + ", ".join(f"`{k}`" for k in data["missing"]) + ".", ""]
    if data["incompatible"]:
        lines += ["**Resultados incompatibles:** " + "; ".join(data["incompatible"]) + ".", ""]
    lines += [
        "## Límites",
        "",
        f"Cada umbral es el mayor número de qubits con {REPS} de {REPS} ejecuciones correctas en "
        "el mismo job. Entre paréntesis, la causa del primer fallo.",
        "",
        "«Tope de UMBRAL» y «estimación de UMBRAL» son límites de UMBRAL, no del método. Tampoco "
        "lo son los fallos «al construir» o «al traducir» el circuito: ahí el tiempo o la memoria "
        "los gasta el código Python que lo prepara.",
        "",
        *_limits_table(data["limits"]),
        "",
        "## Umbrales propuestos",
        "",
        "Menor umbral entre los circuitos medidos. Son una propuesta para "
        "`selection_rules.toml`: no se aplican automáticamente.",
        "",
        *_proposal_lines(data["proposals"]),
        "",
        "## Máquinas",
        "",
        *_host_lines(data["hosts"]),
        "",
        "## Límites conocidos",
        "",
        "- Una sola ventana temporal, y cada job puede recibir una CPU distinta: los umbrales por "
        "tiempo dependen de la CPU; los de memoria, mucho menos.",
        "- Cada ejecución tiene 90 segundos, incluida la construcción del circuito. Con más "
        "tiempo, algunos umbrales subirían.",
        "- Los umbrales de cientos o miles de qubits tienen un margen del 10 %.",
        "- El motor de referencia se valida contra su propio cálculo del vector de estado.",
        "",
    ]
    return "\n".join(lines)


# --------------------------------------------------------------------------------------------
# Curvas
# --------------------------------------------------------------------------------------------


def _read_records(input_dir: Path) -> dict[str, list[dict[str, Any]]]:
    return {
        path.stem: [
            json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line
        ]
        for path in sorted(input_dir.rglob("*.jsonl"))
    }


def _points(records: Sequence[Mapping[str, Any]], field: str, run_id: str) -> list[DataPoint]:
    values: dict[int, list[float]] = defaultdict(list)
    for record in records:
        if record["cause"] == "ok":
            raw = float(record[field])
            values[record["n"]].append(
                raw / _GIB if field == "peak_rss_bytes" else max(raw, _MIN_SECONDS)
            )
    return [
        DataPoint(x=n, y=statistics.median(v), y_low=min(v), y_high=max(v), run_id=run_id)
        for n, v in sorted(values.items())
    ]


def render_curves(input_dir: Path) -> dict[str, str]:
    """SVG de tiempo y de memoria por familia y salida, con las ejecuciones correctas.

    Las combinaciones que llegan a miles de qubits van aparte: en el mismo eje, las demás
    quedarían aplastadas.
    """
    records = _read_records(input_dir)
    run_ids = {key: str(job.get("run_id")) for key, job in load_results(input_dir).items()}
    metrics = (
        ("time", "wall_s", "Tiempo de ejecución (s)"),
        ("memory", "peak_rss_bytes", "Memoria pico (GiB)"),
    )
    charts: dict[str, str] = {}
    for family in FAMILIES:
        for output in _OUTPUTS:
            for scale in ("dense", "scalable"):
                combos = [
                    c
                    for c in COMBOS
                    if c.output == output and is_scalable(c) == (scale == "scalable")
                ]
                for name, field, y_label in metrics:
                    series: list[ChartSeries] = []
                    for combo in combos:
                        rows = [r for r in records.get(combo.key, []) if r["family"] == family]
                        points = _points(rows, field, run_ids.get(combo.key, "local"))
                        if points:
                            series.append(ChartSeries(_engine_label(combo), tuple(points)))
                    if not series:
                        continue
                    meta = ChartMeta(
                        title=f"{_FAMILY_LABEL[family]} · {output}",
                        x_label="Qubits",
                        y_label=y_label,
                        result_kind="simulated",
                        evidence_class="simulated",
                        uncertainty_label="mediana y rango de las repeticiones",
                    )
                    charts[f"{family}-{output}-{scale}-{name}.svg"] = plot_scaling_svg(
                        series, meta, log_y=True
                    )
    return charts
