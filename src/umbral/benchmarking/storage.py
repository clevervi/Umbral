"""Almacenamiento, compactación y presupuesto del historial de benchmarks (#45, UMBRAL-0013).

Implementa la política de UMBRAL-0013 con coste cero y solo biblioteca estándar sobre ``result.v1``:

- Baselines curados en ``benchmarks/baselines/`` (JSON canónico ``<= 64 KiB``).
- Historial en JSON Lines (``.jsonl``) deduplicado por ``run_id`` (UUIDv7) y ordenado.
- Compactación idempotente de registros antiguos (``> 90`` días por defecto), preservando
  ``summary``, ``verdict`` y los campos esenciales de ``environment``.
- Archivo opcional por año cerrado en ``.jsonl.gz`` y exportación derivada ``summary.csv``.
- Estimador de crecimiento anual para verificar el presupuesto duro ``< 100 MiB/año``.
"""

from __future__ import annotations

import argparse
import csv
import gzip
import json
import os
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Final, cast

from umbral.core.contracts import JSONValue, Result
from umbral.core.validation import result_to_dict

__all__ = [
    "ANNUAL_BUDGET_BYTES",
    "DEFAULT_FULL_RETENTION_DAYS",
    "MAX_BASELINES",
    "MAX_RECORD_BYTES",
    "SUMMARY_CSV_COLUMNS",
    "CompactionOptions",
    "CompactionStats",
    "GrowthEstimate",
    "StoragePolicy",
    "append_history_record",
    "compact_history",
    "compact_record",
    "estimate_annual_growth",
    "export_summary_csv",
    "main",
    "read_jsonl",
    "record_from_result",
]

MAX_RECORD_BYTES: Final = 65_536
"""Tamaño máximo permitido por registro JSONL o baseline curado (64 KiB, UMBRAL-0013)."""
ANNUAL_BUDGET_BYTES: Final = 100 * 1024 * 1024
"""Presupuesto duro de crecimiento anual del historial (< 100 MiB, UMBRAL-0013)."""
DEFAULT_FULL_RETENTION_DAYS: Final = 90
"""Ventana por defecto en días con métricas por repetición completas (UMBRAL-0013)."""
MAX_BASELINES: Final = 100
"""Número máximo de baselines curados en ``benchmarks/baselines/`` (UMBRAL-0013)."""

SUMMARY_CSV_COLUMNS: Final[tuple[str, ...]] = (
    "run_id",
    "recorded_at",
    "experiment_id",
    "result_kind",
    "evidence_class",
    "engine_name",
    "engine_method",
    "verdict_status",
    "repetitions",
    "wall_s_median",
    "wall_s_iqr",
    "peak_rss_bytes_median",
    "git_sha",
    "cpu_model",
    "runner_image",
    "compacted",
)


@dataclass(frozen=True, slots=True)
class StoragePolicy:
    """Límites y ventana de retención definidos por UMBRAL-0013."""

    full_retention_days: int = DEFAULT_FULL_RETENTION_DAYS
    max_record_bytes: int = MAX_RECORD_BYTES
    annual_budget_bytes: int = ANNUAL_BUDGET_BYTES
    max_baselines: int = MAX_BASELINES

    def __post_init__(self) -> None:
        if isinstance(self.full_retention_days, bool) or self.full_retention_days < 0:
            raise ValueError("full_retention_days debe ser entero >= 0")
        if isinstance(self.max_record_bytes, bool) or self.max_record_bytes < 512:
            raise ValueError("max_record_bytes debe ser entero >= 512")
        if isinstance(self.annual_budget_bytes, bool) or self.annual_budget_bytes < 1024:
            raise ValueError("annual_budget_bytes debe ser entero >= 1024")
        if isinstance(self.max_baselines, bool) or self.max_baselines < 1:
            raise ValueError("max_baselines debe ser entero >= 1")


@dataclass(frozen=True, slots=True)
class CompactionOptions:
    """Opciones de ejecución para :func:`compact_history`."""

    reference_date: date | None = None
    summary_csv: Path | None = None
    archive_dir: Path | None = None
    policy: StoragePolicy = field(default_factory=StoragePolicy)


@dataclass(frozen=True, slots=True)
class CompactionStats:
    """Resumen cuantitativo de una pasada de compactación."""

    input_records: int
    output_records: int
    duplicates_removed: int
    compacted_records: int
    archived_records: int
    input_bytes: int
    output_bytes: int


@dataclass(frozen=True, slots=True)
class GrowthEstimate:
    """Estimación anual de crecimiento del historial bajo :class:`StoragePolicy`."""

    records_per_year: int
    estimated_annual_bytes: int
    archived_annual_bytes: int
    budget_bytes: int
    within_budget: bool


def _encode_jsonl_line(record: Mapping[str, JSONValue]) -> bytes:
    text = json.dumps(
        record,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        allow_nan=False,
    )
    return (text + "\n").encode("utf-8")


def _utc_now_iso() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _parse_record_date(record: Mapping[str, JSONValue]) -> date:
    history = record.get("_history")
    if isinstance(history, Mapping):
        raw = history.get("recorded_at")
        if isinstance(raw, str) and len(raw) >= 10:
            return date.fromisoformat(raw[:10])
    raise ValueError(f"registro sin _history.recorded_at ISO-8601 válido: {record.get('run_id')!r}")


def _is_compacted(record: Mapping[str, JSONValue]) -> bool:
    history = record.get("_history")
    return isinstance(history, Mapping) and bool(history.get("compacted", False))


def _record_run_id(record: Mapping[str, JSONValue]) -> str:
    run_id = record.get("run_id")
    if not isinstance(run_id, str) or not run_id:
        raise ValueError("registro de historial sin run_id válido")
    return run_id


def _recorded_at_str(record: Mapping[str, JSONValue]) -> str:
    history = record.get("_history")
    if isinstance(history, Mapping):
        raw = history.get("recorded_at")
        if isinstance(raw, str):
            return raw
    return ""


def record_from_result(
    result: Result,
    *,
    recorded_at: str | None = None,
    policy: StoragePolicy | None = None,
) -> dict[str, JSONValue]:
    """Valida ``result`` contra ``result.v1`` y construye un registro listo para JSONL."""
    pol = StoragePolicy() if policy is None else policy
    payload = result_to_dict(result)
    ts = _utc_now_iso() if recorded_at is None else recorded_at
    # Valida formato ISO-8601 de fecha.
    date.fromisoformat(ts[:10])
    history_meta: dict[str, JSONValue] = {"recorded_at": ts, "compacted": False}
    payload["_history"] = history_meta
    encoded = _encode_jsonl_line(payload)
    if len(encoded) > pol.max_record_bytes:
        raise ValueError(
            f"registro {result.run_id!r} excede el límite de tamaño "
            f"({len(encoded)} > {pol.max_record_bytes} bytes)"
        )
    return payload


def read_jsonl(path: Path) -> list[dict[str, JSONValue]]:
    """Lee registros JSONL desde fichero plano o ``.jsonl.gz``."""
    if not path.exists():
        return []
    records: list[dict[str, JSONValue]] = []
    if path.suffix == ".gz":
        with gzip.open(path, "rt", encoding="utf-8") as fh:
            raw_lines = fh.readlines()
    else:
        raw_lines = path.read_text(encoding="utf-8").splitlines()
    for lineno, line in enumerate(raw_lines, start=1):
        stripped = line.strip()
        if not stripped:
            continue
        parsed = json.loads(stripped)
        if not isinstance(parsed, dict):
            raise ValueError(f"{path}:{lineno}: cada línea JSONL debe ser un objeto JSON")
        records.append(cast("dict[str, JSONValue]", parsed))
    return records


def _atomic_write_bytes(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.tmp.{os.getpid()}")
    tmp.write_bytes(data)
    os.replace(tmp, path)


def append_history_record(
    path: Path,
    result: Result,
    *,
    recorded_at: str | None = None,
    policy: StoragePolicy | None = None,
) -> dict[str, JSONValue]:
    """Añade ``result`` a ``path`` (JSONL) deduplicando por ``run_id`` de forma atómica."""
    pol = StoragePolicy() if policy is None else policy
    record = record_from_result(result, recorded_at=recorded_at, policy=pol)
    existing = read_jsonl(path)
    run_id = _record_run_id(record)
    merged = [row for row in existing if _record_run_id(row) != run_id]
    merged.append(record)
    merged.sort(key=lambda row: (_recorded_at_str(row), _record_run_id(row)))
    data = b"".join(_encode_jsonl_line(row) for row in merged)
    _atomic_write_bytes(path, data)
    return record


def _compact_environment(env: JSONValue) -> JSONValue:
    if not isinstance(env, Mapping):
        return env
    compact: dict[str, JSONValue] = {}
    if "git" in env:
        compact["git"] = env["git"]
    cpu = env.get("cpu")
    if isinstance(cpu, Mapping) and "model" in cpu:
        cpu_compact: dict[str, JSONValue] = {"model": cpu["model"]}
        compact["cpu"] = cpu_compact
    ci = env.get("ci")
    if isinstance(ci, Mapping):
        ci_compact: dict[str, JSONValue] = {
            k: ci[k]
            for k in ("ImageOS", "ImageVersion", "RUNNER_OS", "RUNNER_ARCH", "GITHUB_RUN_ID")
            if k in ci
        }
        compact["ci"] = ci_compact
    if "runner" in env:
        compact["runner"] = env["runner"]
    return compact


def compact_record(record: Mapping[str, JSONValue]) -> dict[str, JSONValue]:
    """Compacta un registro de historial de forma idempotente (UMBRAL-0013 §3).

    Elimina ``metrics`` por repetición (ya resumidas en ``summary``) y reduce ``environment`` a
    los campos de comparabilidad esenciales (``git``, ``cpu.model``, ``runner``).
    """
    compacted: dict[str, JSONValue] = dict(record)
    empty_metrics: list[JSONValue] = []
    compacted["metrics"] = empty_metrics
    if "environment" in compacted:
        compacted["environment"] = _compact_environment(compacted["environment"])
    prev_hist = record.get("_history")
    recorded_at = (
        prev_hist["recorded_at"]
        if isinstance(prev_hist, Mapping) and isinstance(prev_hist.get("recorded_at"), str)
        else _utc_now_iso()
    )
    new_hist: dict[str, JSONValue] = {"recorded_at": recorded_at, "compacted": True}
    compacted["_history"] = new_hist
    return compacted


def _deduplicate_records(
    records: Sequence[dict[str, JSONValue]],
) -> tuple[list[dict[str, JSONValue]], int]:
    by_id: dict[str, dict[str, JSONValue]] = {}
    duplicates = 0
    for rec in records:
        rid = _record_run_id(rec)
        if rid in by_id:
            duplicates += 1
            # Conserva el registro sin compactar si existe frente a una copia compactada.
            if _is_compacted(by_id[rid]) or not _is_compacted(rec):
                by_id[rid] = rec
        else:
            by_id[rid] = rec
    ordered = sorted(by_id.values(), key=lambda row: (_recorded_at_str(row), _record_run_id(row)))
    return ordered, duplicates


def _nested_str(mapping: Mapping[str, JSONValue], section: str, key: str) -> str:
    block = mapping.get(section)
    if isinstance(block, Mapping):
        val = block.get(key)
        return "" if val is None else str(val)
    return ""


def _csv_row_from_record(record: Mapping[str, JSONValue]) -> dict[str, str]:
    summary = record.get("summary")
    summary_map = summary if isinstance(summary, Mapping) else {}
    metrics = record.get("metrics")
    rep_val = summary_map.get("repetitions")
    if rep_val is None and isinstance(metrics, Sequence):
        rep_val = len(metrics)

    env = record.get("environment")
    env_map = env if isinstance(env, Mapping) else {}
    os_name = _nested_str(env_map, "ci", "ImageOS") or _nested_str(env_map, "runner", "image_os")
    ver = _nested_str(env_map, "ci", "ImageVersion") or _nested_str(
        env_map, "runner", "image_version"
    )
    runner_image = f"{os_name}:{ver}".strip(":")

    def _num(key: str) -> str:
        val = summary_map.get(key)
        return "" if val is None else str(val)

    return {
        "run_id": _record_run_id(record),
        "recorded_at": _recorded_at_str(record),
        "experiment_id": str(record.get("experiment_id", "")),
        "result_kind": str(record.get("result_kind", "")),
        "evidence_class": str(record.get("evidence_class", "")),
        "engine_name": _nested_str(record, "engine", "name"),
        "engine_method": _nested_str(record, "engine", "method"),
        "verdict_status": _nested_str(record, "verdict", "status"),
        "repetitions": "" if rep_val is None else str(rep_val),
        "wall_s_median": _num("wall_s_median"),
        "wall_s_iqr": _num("wall_s_iqr"),
        "peak_rss_bytes_median": _num("peak_rss_bytes_median"),
        "git_sha": _nested_str(env_map, "git", "sha"),
        "cpu_model": _nested_str(env_map, "cpu", "model"),
        "runner_image": runner_image,
        "compacted": "true" if _is_compacted(record) else "false",
    }


def export_summary_csv(
    records: Sequence[Mapping[str, JSONValue]],
    output_csv: Path,
) -> int:
    """Exporta ``summary.csv`` derivado de los registros JSONL (UMBRAL-0006, UMBRAL-0013)."""
    output_csv.parent.mkdir(parents=True, exist_ok=True)
    tmp = output_csv.with_name(f".{output_csv.name}.tmp.{os.getpid()}")
    with tmp.open("w", encoding="utf-8", newline="") as fh:
        writer = csv.writer(fh)
        writer.writerow(SUMMARY_CSV_COLUMNS)
        for rec in records:
            row = _csv_row_from_record(rec)
            writer.writerow([row[col] for col in SUMMARY_CSV_COLUMNS])
    os.replace(tmp, output_csv)
    return len(records)


def _write_archive_year(
    archive_dir: Path,
    year: int,
    new_records: Sequence[dict[str, JSONValue]],
) -> int:
    target = archive_dir / f"{year}.jsonl.gz"
    existing = read_jsonl(target)
    merged, _ = _deduplicate_records([*existing, *new_records])
    raw = b"".join(_encode_jsonl_line(rec) for rec in merged)
    compressed = gzip.compress(raw, mtime=0)
    _atomic_write_bytes(target, compressed)
    return len(compressed)


def _partition_and_compact(
    deduped: Sequence[dict[str, JSONValue]],
    ref_date: date,
    opts: CompactionOptions,
) -> tuple[list[dict[str, JSONValue]], dict[int, list[dict[str, JSONValue]]], int]:
    active_out: list[dict[str, JSONValue]] = []
    archived_by_year: dict[int, list[dict[str, JSONValue]]] = {}
    compacted_count = 0

    for rec in deduped:
        rec_date = _parse_record_date(rec)
        processed = rec
        if (ref_date - rec_date).days > opts.policy.full_retention_days:
            if not _is_compacted(rec):
                compacted_count += 1
            processed = compact_record(rec)

        encoded = _encode_jsonl_line(processed)
        if len(encoded) > opts.policy.max_record_bytes:
            raise ValueError(
                f"registro {_record_run_id(processed)!r} supera max_record_bytes "
                f"({len(encoded)} > {opts.policy.max_record_bytes})"
            )

        if opts.archive_dir is not None and rec_date.year < ref_date.year:
            archived_by_year.setdefault(rec_date.year, []).append(compact_record(processed))
        else:
            active_out.append(processed)

    return active_out, archived_by_year, compacted_count


def compact_history(
    input_paths: Sequence[Path],
    output_jsonl: Path,
    *,
    options: CompactionOptions | None = None,
) -> CompactionStats:
    """Deduplica, compacta por antigüedad, archiva opcionalmente años cerrados y genera CSV."""
    opts = CompactionOptions() if options is None else options
    ref_date = datetime.now(UTC).date() if opts.reference_date is None else opts.reference_date

    raw_records: list[dict[str, JSONValue]] = []
    input_bytes = 0
    for path in input_paths:
        if path.exists():
            input_bytes += path.stat().st_size
            raw_records.extend(read_jsonl(path))

    deduped, duplicates = _deduplicate_records(raw_records)
    active_out, archived_by_year, compacted_count = _partition_and_compact(deduped, ref_date, opts)

    active_bytes = b"".join(_encode_jsonl_line(rec) for rec in active_out)
    _atomic_write_bytes(output_jsonl, active_bytes)
    output_bytes = len(active_bytes)

    archived_count = 0
    if opts.archive_dir is not None:
        for year, year_recs in sorted(archived_by_year.items()):
            archived_count += len(year_recs)
            output_bytes += _write_archive_year(opts.archive_dir, year, year_recs)

    if opts.summary_csv is not None:
        all_for_csv = [
            *active_out,
            *(rec for recs in archived_by_year.values() for rec in recs),
        ]
        all_for_csv.sort(key=lambda row: (_recorded_at_str(row), _record_run_id(row)))
        export_summary_csv(all_for_csv, opts.summary_csv)

    return CompactionStats(
        input_records=len(raw_records),
        output_records=len(active_out),
        duplicates_removed=duplicates,
        compacted_records=compacted_count,
        archived_records=archived_count,
        input_bytes=input_bytes,
        output_bytes=output_bytes,
    )


def estimate_annual_growth(
    records_per_year: int,
    *,
    avg_full_bytes: int = 4096,
    avg_compacted_bytes: int = 1200,
    avg_csv_row_bytes: int = 160,
    policy: StoragePolicy | None = None,
) -> GrowthEstimate:
    """Calcula el crecimiento anual estimado (sin comprimir y archivado) frente a 100 MiB."""
    if isinstance(records_per_year, bool) or records_per_year < 0:
        raise ValueError("records_per_year debe ser entero >= 0")
    if avg_full_bytes < 1 or avg_compacted_bytes < 1 or avg_csv_row_bytes < 1:
        raise ValueError("los tamaños medios deben ser positivos")
    pol = StoragePolicy() if policy is None else policy

    full_fraction = min(1.0, pol.full_retention_days / 365.0)
    full_count = round(records_per_year * full_fraction)
    compacted_count = max(0, records_per_year - full_count)
    estimated = (
        full_count * avg_full_bytes
        + compacted_count * avg_compacted_bytes
        + records_per_year * avg_csv_row_bytes
    )
    # Compresión conservadora ~5:1 sobre JSONL compactado en .jsonl.gz.
    archived = round((records_per_year * avg_compacted_bytes) / 5.0)
    return GrowthEstimate(
        records_per_year=records_per_year,
        estimated_annual_bytes=estimated,
        archived_annual_bytes=archived,
        budget_bytes=pol.annual_budget_bytes,
        within_budget=estimated < pol.annual_budget_bytes,
    )


def main(argv: Sequence[str] | None = None) -> int:
    """CLI para compactar ficheros JSONL del historial y regenerar ``summary.csv``."""
    parser = argparse.ArgumentParser(
        prog="compact_history",
        description="Compacta y deduplica el historial JSONL de benchmarks (UMBRAL-0013).",
    )
    parser.add_argument(
        "--input",
        dest="inputs",
        action="append",
        required=True,
        help="Ruta de entrada JSONL o JSONL.GZ (repetible).",
    )
    parser.add_argument("--output", required=True, help="Ruta de salida JSONL compactada.")
    parser.add_argument("--summary-csv", default=None, help="Ruta opcional para summary.csv.")
    parser.add_argument(
        "--archive-dir",
        default=None,
        help="Directorio opcional para archivar años cerrados en YYYY.jsonl.gz.",
    )
    parser.add_argument(
        "--reference-date",
        default=None,
        help="Fecha de referencia ISO-8601 (YYYY-MM-DD); por defecto hoy UTC.",
    )
    parser.add_argument(
        "--retention-days",
        type=int,
        default=DEFAULT_FULL_RETENTION_DAYS,
        help="Días de retención de métricas por repetición completas.",
    )
    args = parser.parse_args(argv)
    ref = date.fromisoformat(args.reference_date) if args.reference_date else None
    opts = CompactionOptions(
        reference_date=ref,
        summary_csv=Path(args.summary_csv) if args.summary_csv else None,
        archive_dir=Path(args.archive_dir) if args.archive_dir else None,
        policy=StoragePolicy(full_retention_days=args.retention_days),
    )
    stats = compact_history([Path(p) for p in args.inputs], Path(args.output), options=opts)
    print(
        json.dumps(
            {
                "input_records": stats.input_records,
                "output_records": stats.output_records,
                "duplicates_removed": stats.duplicates_removed,
                "compacted_records": stats.compacted_records,
                "archived_records": stats.archived_records,
                "input_bytes": stats.input_bytes,
                "output_bytes": stats.output_bytes,
            },
            sort_keys=True,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
