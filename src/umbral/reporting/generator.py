"""Generador de informes Markdown, CSV y JSON desde resultados validados (#59, METHODOLOGY §2).

Reglas de diseño:

- **Solo ``umbral.core`` + biblioteca estándar** (``ARCHITECTURE.md`` §2).
- **Trazabilidad total:** cada fila y cada cifra publicada queda anclada a su ``run_id``.
- **Separación estricta:** ``hardware``, ``simulated`` y ``theoretical`` nunca comparten tabla en
  Markdown ni sección en JSON, y toda fila declara explícitamente su ``evidence_class``.
- **Validación al cargar:** todo registro ``result.v1`` o ``hardware_run`` (v1/v2) se valida con
  los validadores de ``umbral.core`` antes de entrar en un informe (con soporte para líneas JSONL
  compactadas de ``UMBRAL-0013``).
"""

from __future__ import annotations

import csv
import gzip
import io
import json
import os
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Final, Literal, cast

from umbral.core.contracts import JSONValue
from umbral.core.hardware_record import (
    HardwareRunValidationError,
    upgrade_hardware_run,
    validate_hardware_run_dict,
)
from umbral.core.validation import ResultValidationError, validate_result_dict

__all__ = [
    "REPORT_CSV_COLUMNS",
    "REPORT_SCHEMA",
    "ReportBundle",
    "ReportFormat",
    "ReportInputError",
    "ReportRow",
    "build_report",
    "load_report_rows",
    "render_csv",
    "render_json",
    "render_markdown",
    "write_report",
]

REPORT_SCHEMA: Final = "umbral.report.v1"
ReportFormat = Literal["md", "csv", "json", "all"]
ResultKind = Literal["hardware", "simulated", "theoretical"]

_KIND_ORDER: Final[tuple[ResultKind, ...]] = ("hardware", "simulated", "theoretical")

REPORT_CSV_COLUMNS: Final[tuple[str, ...]] = (
    "run_id",
    "result_kind",
    "evidence_class",
    "experiment_id",
    "engine_or_backend",
    "method",
    "precision",
    "verdict_status",
    "repetitions",
    "wall_s_median",
    "wall_s_iqr",
    "cpu_s_median",
    "peak_rss_bytes_median",
    "fidelity_median",
    "qpu_seconds",
    "git_sha",
    "cpu_model",
    "runner_image",
)


class ReportInputError(ValueError):
    """Error al leer o validar un archivo de entrada para el generador de informes."""


@dataclass(frozen=True, slots=True)
class ReportRow:
    """Fila normalizada y trazable por ``run_id`` para informes MD/CSV/JSON."""

    run_id: str
    result_kind: ResultKind
    evidence_class: str
    experiment_id: str
    engine_or_backend: str
    method: str
    precision: str
    verdict_status: str
    verdict_detail: str
    repetitions: int | None
    wall_s_median: float | None
    wall_s_iqr: float | None
    cpu_s_median: float | None
    peak_rss_bytes_median: float | None
    fidelity_median: float | None
    qpu_seconds: float | None
    git_sha: str
    cpu_model: str
    runner_image: str
    extra_summary: Mapping[str, float]
    source: str

    def to_dict(self) -> dict[str, JSONValue]:
        """Serializa la fila a un diccionario JSON puro (sin ``NaN`` ni infinitos)."""
        extra = cast("dict[str, JSONValue]", dict(sorted(self.extra_summary.items())))
        return {
            "run_id": self.run_id,
            "result_kind": self.result_kind,
            "evidence_class": self.evidence_class,
            "experiment_id": self.experiment_id,
            "engine_or_backend": self.engine_or_backend,
            "method": self.method,
            "precision": self.precision,
            "verdict_status": self.verdict_status,
            "verdict_detail": self.verdict_detail,
            "repetitions": self.repetitions,
            "wall_s_median": self.wall_s_median,
            "wall_s_iqr": self.wall_s_iqr,
            "cpu_s_median": self.cpu_s_median,
            "peak_rss_bytes_median": self.peak_rss_bytes_median,
            "fidelity_median": self.fidelity_median,
            "qpu_seconds": self.qpu_seconds,
            "git_sha": self.git_sha,
            "cpu_model": self.cpu_model,
            "runner_image": self.runner_image,
            "extra_summary": extra,
            "source": self.source,
        }


@dataclass(frozen=True, slots=True)
class ReportBundle:
    """Informe normalizado listo para renderizar a Markdown, CSV y JSON."""

    title: str
    rows: tuple[ReportRow, ...]

    def rows_for_kind(self, kind: ResultKind) -> tuple[ReportRow, ...]:
        """Devuelve únicamente las filas de ``kind`` (nunca mezcla clases de origen)."""
        return tuple(row for row in self.rows if row.result_kind == kind)


def _as_map(val: object) -> Mapping[str, JSONValue]:
    if isinstance(val, Mapping):
        return cast("Mapping[str, JSONValue]", val)
    return {}


def _as_list(val: object) -> list[JSONValue]:
    if isinstance(val, list):
        return cast("list[JSONValue]", val)
    return []


def _nested_str(mapping: Mapping[str, JSONValue], section: str, key: str) -> str:
    block = _as_map(mapping.get(section))
    val = block.get(key)
    return "" if val is None else str(val)


def _opt_float(mapping: Mapping[str, JSONValue], key: str) -> float | None:
    val = mapping.get(key)
    if isinstance(val, (int, float)) and not isinstance(val, bool):
        return float(val)
    return None


def _is_compacted_history_record(data: Mapping[str, JSONValue]) -> bool:
    hist = _as_map(data.get("_history"))
    return bool(hist.get("compacted", False))


def _strip_history_meta(data: Mapping[str, JSONValue]) -> dict[str, JSONValue]:
    return {k: v for k, v in data.items() if k != "_history"}


def _row_from_result_dict(data: Mapping[str, JSONValue], source: str) -> ReportRow:
    clean = _strip_history_meta(data)
    if not _is_compacted_history_record(data):
        try:
            validate_result_dict(clean)
        except ResultValidationError as exc:
            raise ReportInputError(f"{source}: {exc}") from exc
    else:
        for req in ("run_id", "experiment_id", "result_kind", "evidence_class", "summary"):
            if req not in clean:
                raise ReportInputError(f"{source}: registro compactado sin campo {req!r}")

    kind = str(clean["result_kind"])
    if kind not in ("simulated", "theoretical"):
        raise ReportInputError(f"{source}: result_kind inesperado {kind!r}")

    summary_map = _as_map(clean.get("summary"))
    metrics_list = _as_list(clean.get("metrics"))
    rep_float = _opt_float(summary_map, "repetitions")
    if rep_float is not None:
        reps: int | None = round(rep_float)
    elif isinstance(clean.get("metrics"), list):
        reps = len(metrics_list)
    else:
        reps = None

    env_map = _as_map(clean.get("environment"))
    img_os = _nested_str(env_map, "ci", "ImageOS") or _nested_str(env_map, "runner", "image_os")
    img_ver = _nested_str(env_map, "ci", "ImageVersion") or _nested_str(
        env_map, "runner", "image_version"
    )
    runner_image = f"{img_os}:{img_ver}".strip(":")

    known_summary = {
        "repetitions",
        "warmup",
        "wall_s_median",
        "wall_s_iqr",
        "cpu_s_median",
        "peak_rss_bytes_median",
        "fidelity_median",
    }
    extra_summary = {
        k: float(v)
        for k, v in summary_map.items()
        if k not in known_summary and isinstance(v, (int, float)) and not isinstance(v, bool)
    }

    return ReportRow(
        run_id=str(clean["run_id"]),
        result_kind=cast("ResultKind", kind),
        evidence_class=str(clean["evidence_class"]),
        experiment_id=str(clean["experiment_id"]),
        engine_or_backend=_nested_str(clean, "engine", "name"),
        method=_nested_str(clean, "engine", "method"),
        precision=_nested_str(clean, "engine", "precision"),
        verdict_status=_nested_str(clean, "verdict", "status"),
        verdict_detail=_nested_str(clean, "verdict", "detail"),
        repetitions=reps,
        wall_s_median=_opt_float(summary_map, "wall_s_median"),
        wall_s_iqr=_opt_float(summary_map, "wall_s_iqr"),
        cpu_s_median=_opt_float(summary_map, "cpu_s_median"),
        peak_rss_bytes_median=_opt_float(summary_map, "peak_rss_bytes_median"),
        fidelity_median=_opt_float(summary_map, "fidelity_median"),
        qpu_seconds=None,
        git_sha=_nested_str(env_map, "git", "sha"),
        cpu_model=_nested_str(env_map, "cpu", "model"),
        runner_image=runner_image,
        extra_summary=extra_summary,
        source=source,
    )


def _hardware_verdict(upgraded: Mapping[str, JSONValue]) -> tuple[str, str]:
    analysis = _as_map(upgraded.get("analysis"))
    if isinstance(analysis.get("verdict"), str):
        return str(analysis["verdict"]), str(analysis.get("criterion", ""))
    circuits = _as_list(upgraded.get("circuits"))
    if circuits:
        first = _as_map(circuits[0])
        val = _as_map(first.get("validation"))
        if isinstance(val.get("verdict"), str):
            return str(val["verdict"]), str(val.get("criterion", ""))
    return str(upgraded.get("status", "")), ""


def _row_from_hardware_dict(data: Mapping[str, JSONValue], source: str) -> ReportRow:
    try:
        validate_hardware_run_dict(data)
    except HardwareRunValidationError as exc:
        raise ReportInputError(f"{source}: {exc}") from exc
    upgraded = cast("Mapping[str, JSONValue]", upgrade_hardware_run(data))
    verdict_status, verdict_detail = _hardware_verdict(upgraded)
    circuits = _as_list(upgraded.get("circuits"))
    n_circuits = len(circuits) if isinstance(upgraded.get("circuits"), list) else None
    qpu_s = _opt_float(_as_map(upgraded.get("job")), "qpu_seconds")
    shots = _opt_float(_as_map(upgraded.get("execution")), "shots")
    extra: dict[str, float] = {}
    if shots is not None:
        extra["shots"] = shots
    if n_circuits is not None:
        extra["circuits"] = float(n_circuits)

    return ReportRow(
        run_id=str(upgraded["run_id"]),
        result_kind="hardware",
        evidence_class=_nested_str(upgraded, "evidence", "class"),
        experiment_id=str(upgraded["experiment_id"]),
        engine_or_backend=_nested_str(upgraded, "backend", "name"),
        method="qpu",
        precision="hardware",
        verdict_status=verdict_status,
        verdict_detail=verdict_detail,
        repetitions=n_circuits,
        wall_s_median=None,
        wall_s_iqr=None,
        cpu_s_median=None,
        peak_rss_bytes_median=None,
        fidelity_median=None,
        qpu_seconds=qpu_s,
        git_sha=_nested_str(upgraded, "software", "commit"),
        cpu_model="",
        runner_image=_nested_str(upgraded, "provider", "region"),
        extra_summary=extra,
        source=source,
    )


def _normalize_object(data: Mapping[str, JSONValue], source: str) -> ReportRow:
    if data.get("record_type") == "hardware_run":
        return _row_from_hardware_dict(data, source)
    return _row_from_result_dict(data, source)


def _expand_paths(paths: Sequence[Path]) -> list[Path]:
    files: list[Path] = []
    for path in paths:
        if not path.exists():
            raise ReportInputError(f"ruta no encontrada: {path}")
        if path.is_dir():
            for child in sorted(path.iterdir()):
                if child.is_file() and child.name.endswith((".json", ".jsonl", ".jsonl.gz")):
                    files.append(child)
        else:
            files.append(path)
    return files


def _load_file_rows(path: Path) -> list[ReportRow]:
    if path.name.endswith(".jsonl.gz"):
        with gzip.open(path, "rt", encoding="utf-8") as fh:
            lines = fh.readlines()
        return _parse_jsonl_lines(lines, path)
    if path.suffix.lower() == ".jsonl":
        lines = path.read_text(encoding="utf-8").splitlines()
        return _parse_jsonl_lines(lines, path)
    try:
        parsed = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise ReportInputError(f"{path}: JSON mal formado ({exc})") from exc
    if not isinstance(parsed, dict):
        raise ReportInputError(f"{path}: se esperaba un objeto JSON")
    return [_normalize_object(cast("Mapping[str, JSONValue]", parsed), path.name)]


def _parse_jsonl_lines(lines: Sequence[str], path: Path) -> list[ReportRow]:
    rows: list[ReportRow] = []
    for lineno, line in enumerate(lines, start=1):
        stripped = line.strip()
        if not stripped:
            continue
        try:
            parsed = json.loads(stripped)
        except json.JSONDecodeError as exc:
            raise ReportInputError(f"{path}:{lineno}: JSONL mal formado ({exc})") from exc
        if not isinstance(parsed, dict):
            raise ReportInputError(f"{path}:{lineno}: cada línea JSONL debe ser un objeto JSON")
        rows.append(
            _normalize_object(cast("Mapping[str, JSONValue]", parsed), f"{path.name}:{lineno}")
        )
    return rows


def load_report_rows(paths: Sequence[Path]) -> tuple[ReportRow, ...]:
    """Carga, valida y ordena determinísticamente todos los resultados de ``paths``."""
    files = _expand_paths(paths)
    by_run_id: dict[str, ReportRow] = {}
    for file_path in files:
        for row in _load_file_rows(file_path):
            by_run_id[row.run_id] = row
    ordered = sorted(
        by_run_id.values(),
        key=lambda r: (
            _KIND_ORDER.index(r.result_kind),
            r.evidence_class,
            r.experiment_id,
            r.run_id,
        ),
    )
    return tuple(ordered)


def build_report(
    paths: Sequence[Path], *, title: str = "Informe de resultados UMBRAL"
) -> ReportBundle:
    """Construye un :class:`ReportBundle` validado a partir de ficheros o directorios."""
    return ReportBundle(title=title, rows=load_report_rows(paths))


def _fmt_float(val: float | None, fmt: str = ".6g") -> str:
    return "-" if val is None else format(val, fmt)


def _fmt_rss_mib(val: float | None) -> str:
    if val is None:
        return "-"
    return f"{val / (1024 * 1024):.2f} MiB"


def _fmt_short_sha(sha: str) -> str:
    return sha[:8] if sha else "-"


def _render_hardware_table(rows: Sequence[ReportRow]) -> list[str]:
    lines = [
        "## Resultados de hardware físico (`hardware`)",
        "",
        "| `run_id` | Evidencia | Experimento | Backend | Veredicto | "
        "Circuitos | QPU (s) | Commit |",
        "|---|---|---|---|---|---:|---:|---|",
    ]
    for r in rows:
        reps = "-" if r.repetitions is None else str(r.repetitions)
        lines.append(
            f"| `{r.run_id}` | `{r.evidence_class}` | `{r.experiment_id}` | "
            f"`{r.engine_or_backend or '-'}` | `{r.verdict_status or '-'}` | "
            f"{reps} | {_fmt_float(r.qpu_seconds, '.3f')} | `{_fmt_short_sha(r.git_sha)}` |"
        )
    lines.append("")
    return lines


def _render_simulated_table(rows: Sequence[ReportRow]) -> list[str]:
    lines = [
        "## Resultados simulados (`simulated`)",
        "",
        "| `run_id` | Evidencia | Experimento | Motor | Método | Veredicto | Rep. | "
        "Wall med. (s) | Wall IQR (s) | RSS pico med. | Commit |",
        "|---|---|---|---|---|---|---:|---:|---:|---:|---|",
    ]
    for r in rows:
        reps = "-" if r.repetitions is None else str(r.repetitions)
        lines.append(
            f"| `{r.run_id}` | `{r.evidence_class}` | `{r.experiment_id}` | "
            f"`{r.engine_or_backend or '-'}` | `{r.method or '-'}` | "
            f"`{r.verdict_status or '-'}` | {reps} | "
            f"{_fmt_float(r.wall_s_median)} | {_fmt_float(r.wall_s_iqr)} | "
            f"{_fmt_rss_mib(r.peak_rss_bytes_median)} | `{_fmt_short_sha(r.git_sha)}` |"
        )
    lines.append("")
    return lines


def _render_theoretical_table(rows: Sequence[ReportRow]) -> list[str]:
    lines = [
        "## Resultados teóricos (`theoretical`)",
        "",
        "| `run_id` | Evidencia | Experimento | Veredicto | Métricas de resumen | Commit |",
        "|---|---|---|---|---|---|",
    ]
    for r in rows:
        pairs = ", ".join(f"{k}={format(v, '.6g')}" for k, v in sorted(r.extra_summary.items()))
        lines.append(
            f"| `{r.run_id}` | `{r.evidence_class}` | `{r.experiment_id}` | "
            f"`{r.verdict_status or '-'}` | {pairs or '-'} | `{_fmt_short_sha(r.git_sha)}` |"
        )
    lines.append("")
    return lines


def render_markdown(bundle: ReportBundle) -> str:
    """Renderiza el informe en Markdown separando ``hardware``, ``simulated`` y ``theoretical``."""
    lines: list[str] = [f"# {bundle.title}", ""]
    if not bundle.rows:
        lines.extend(["Sin resultados validados para mostrar.", ""])
        return "\n".join(lines)

    by_evidence: dict[str, list[str]] = {}
    for row in bundle.rows:
        by_evidence.setdefault(row.evidence_class, []).append(row.run_id)

    lines.extend(
        [
            "## Resumen por clase de evidencia",
            "",
            "| Clase de evidencia | Registros | `run_id` trazados |",
            "|---|---:|---|",
        ]
    )
    for ev_class in sorted(by_evidence):
        rids = ", ".join(f"`{rid}`" for rid in by_evidence[ev_class])
        lines.append(f"| `{ev_class}` | {len(by_evidence[ev_class])} | {rids} |")
    lines.append("")

    hw_rows = bundle.rows_for_kind("hardware")
    if hw_rows:
        lines.extend(_render_hardware_table(hw_rows))
    sim_rows = bundle.rows_for_kind("simulated")
    if sim_rows:
        lines.extend(_render_simulated_table(sim_rows))
    theo_rows = bundle.rows_for_kind("theoretical")
    if theo_rows:
        lines.extend(_render_theoretical_table(theo_rows))

    return "\n".join(lines)


def _csv_cell(val: object) -> str:
    return "" if val is None else str(val)


def render_csv(bundle: ReportBundle) -> str:
    """Renderiza el informe tabular normalizado en CSV con ``run_id`` en cada fila."""
    buf = io.StringIO()
    writer = csv.writer(buf, lineterminator="\n")
    writer.writerow(REPORT_CSV_COLUMNS)
    for r in bundle.rows:
        writer.writerow(
            [
                r.run_id,
                r.result_kind,
                r.evidence_class,
                r.experiment_id,
                r.engine_or_backend,
                r.method,
                r.precision,
                r.verdict_status,
                _csv_cell(r.repetitions),
                _csv_cell(r.wall_s_median),
                _csv_cell(r.wall_s_iqr),
                _csv_cell(r.cpu_s_median),
                _csv_cell(r.peak_rss_bytes_median),
                _csv_cell(r.fidelity_median),
                _csv_cell(r.qpu_seconds),
                r.git_sha,
                r.cpu_model,
                r.runner_image,
            ]
        )
    return buf.getvalue()


def render_json(bundle: ReportBundle) -> str:
    """Renderiza el informe en JSON canónico con secciones separadas por ``result_kind``."""
    counts_kind: dict[str, JSONValue] = {}
    counts_ev: dict[str, JSONValue] = {}
    for row in bundle.rows:
        prev_k = counts_kind.get(row.result_kind, 0)
        counts_kind[row.result_kind] = (prev_k if isinstance(prev_k, int) else 0) + 1
        prev_e = counts_ev.get(row.evidence_class, 0)
        counts_ev[row.evidence_class] = (prev_e if isinstance(prev_e, int) else 0) + 1

    sections: dict[str, JSONValue] = {}
    for kind in _KIND_ORDER:
        kind_rows: list[JSONValue] = [r.to_dict() for r in bundle.rows_for_kind(kind)]
        sections[kind] = kind_rows
    all_rows: list[JSONValue] = [r.to_dict() for r in bundle.rows]

    payload: dict[str, JSONValue] = {
        "schema": REPORT_SCHEMA,
        "title": bundle.title,
        "total_records": len(bundle.rows),
        "counts_by_kind": counts_kind,
        "counts_by_evidence_class": counts_ev,
        "sections": sections,
        "rows": all_rows,
    }
    return json.dumps(payload, indent=2, sort_keys=True, ensure_ascii=False, allow_nan=False) + "\n"


def _atomic_write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.tmp.{os.getpid()}")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)


def write_report(bundle: ReportBundle, out_path: Path, *, fmt: ReportFormat = "md") -> list[Path]:
    """Escribe el informe en disco de forma atómica y devuelve las rutas creadas."""
    if fmt == "all":
        written: list[Path] = []
        for ext, content in (
            ("report.md", render_markdown(bundle)),
            ("report.csv", render_csv(bundle)),
            ("report.json", render_json(bundle)),
        ):
            target = out_path / ext
            _atomic_write_text(target, content)
            written.append(target)
        return written

    renderers = {"md": render_markdown, "csv": render_csv, "json": render_json}
    content = renderers[fmt](bundle)
    _atomic_write_text(out_path, content)
    return [out_path]
