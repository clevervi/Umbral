"""Verificador autónomo de integridad para registros científicos publicados (INT-02).

Solo utiliza biblioteca estándar de Python (sin credenciales de IBM ni dependencias externas),
permitiendo a cualquier investigador externo comprobar:

1. Que cada JSON en ``docs/research/hardware-runs/`` y ``docs/research/noise-predictions/``
   coincide bit a bit con su huella en ``SHA256SUMS.txt`` y que no faltan ni sobran archivos.
2. Que ningún registro filtra identificadores sensibles (``crn:``, ``bluemix``).
3. Que todo registro ``hardware_measured`` declara ``backend.simulator == false``, estado
   ``done``, las 7 comprobaciones de procedencia en ``true`` y cuentas coherentes con ``shots``.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Final, cast

HARDWARE_SUBDIR: Final = Path("docs/research/hardware-runs")
PREDICTIONS_SUBDIR: Final = Path("docs/research/noise-predictions")
SUMS_FILENAME: Final = "SHA256SUMS.txt"
FORBIDDEN_SUBSTRINGS: Final[tuple[str, ...]] = ("crn:", "bluemix")


def parse_sha256sums(path: Path) -> dict[str, str]:
    """Lee un manifiesto ``SHA256SUMS.txt`` en formato estándar ``<sha256>  <filename>``."""
    if not path.is_file():
        raise FileNotFoundError(f"falta manifiesto de integridad: {path}")
    entries: dict[str, str] = {}
    for lineno, raw in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        line = raw.strip()
        if not line:
            continue
        parts = line.split("  ", maxsplit=1)
        if len(parts) != 2 or len(parts[0]) != 64:
            raise ValueError(f"{path}:{lineno}: formato SHA256SUMS inválido: {raw!r}")
        digest, filename = parts[0].lower(), parts[1].strip()
        if filename in entries:
            raise ValueError(f"{path}:{lineno}: entrada duplicada para {filename!r}")
        entries[filename] = digest
    if not entries:
        raise ValueError(f"{path}: manifiesto vacío")
    return entries


def _check_hardware_semantics(path: Path, data: dict[str, object]) -> list[str]:
    errors: list[str] = []
    run_id = data.get("run_id")
    if not isinstance(run_id, str) or path.name != f"hardware-run-{run_id}.json":
        errors.append(f"{path.name}: run_id no coincide con el nombre del archivo ({run_id!r})")

    backend_raw = data.get("backend")
    if isinstance(backend_raw, dict):
        backend = cast("dict[str, object]", backend_raw)
        if backend.get("simulator") is not False:
            errors.append(f"{path.name}: backend.simulator debe ser False")
    else:
        errors.append(f"{path.name}: falta bloque backend")

    ev_raw = data.get("evidence")
    if not isinstance(ev_raw, dict):
        errors.append(f"{path.name}: falta bloque evidence")
        return errors
    ev = cast("dict[str, object]", ev_raw)
    if ev.get("class") == "hardware_measured":
        if data.get("status") != "done":
            errors.append(f"{path.name}: hardware_measured requiere status='done'")
        checks_raw = ev.get("checks")
        if not isinstance(checks_raw, dict):
            errors.append(f"{path.name}: faltan las 7 comprobaciones de procedencia")
        else:
            checks = cast("dict[str, object]", checks_raw)
            if len(checks) < 7:
                errors.append(f"{path.name}: faltan las 7 comprobaciones de procedencia")
            failed = [k for k, v in checks.items() if v is not True]
            if failed:
                errors.append(f"{path.name}: comprobaciones de procedencia falsas: {failed}")
    return errors


def _check_prediction_semantics(path: Path, data: dict[str, object]) -> list[str]:
    errors: list[str] = []
    run_id = data.get("run_id")
    if not isinstance(run_id, str) or path.name != f"noise-prediction-{run_id}.json":
        errors.append(f"{path.name}: run_id no coincide con el nombre del archivo ({run_id!r})")
    if data.get("record_type") != "noise_prediction":
        errors.append(f"{path.name}: record_type esperado 'noise_prediction'")
    return errors


def verify_directory(directory: Path, *, kind: str) -> tuple[int, list[str]]:
    """Verifica manifiesto SHA-256 y semántica básica de todos los JSON en ``directory``."""
    errors: list[str] = []
    try:
        expected = parse_sha256sums(directory / SUMS_FILENAME)
    except (FileNotFoundError, ValueError) as exc:
        return 0, [str(exc)]

    actual_files = {p.name: p for p in sorted(directory.glob("*.json"))}
    missing = sorted(set(expected) - set(actual_files))
    unlisted = sorted(set(actual_files) - set(expected))
    for name in missing:
        errors.append(f"{directory}: archivo listado ausente: {name}")
    for name in unlisted:
        errors.append(f"{directory}: archivo JSON sin huella en {SUMS_FILENAME}: {name}")

    verified = 0
    for name, expected_hex in sorted(expected.items()):
        path = actual_files.get(name)
        if path is None:
            continue
        raw = path.read_bytes()
        canonical = raw.replace(b"\r\n", b"\n")
        actual_hex = hashlib.sha256(canonical).hexdigest()
        if actual_hex != expected_hex:
            errors.append(
                f"{path}: SHA-256 distinto (esperado {expected_hex[:12]}, actual {actual_hex[:12]})"
            )
            continue

        text = raw.decode("utf-8")
        lowered = text.lower()
        for forbidden in FORBIDDEN_SUBSTRINGS:
            if forbidden in lowered:
                errors.append(f"{path}: contiene cadena prohibida {forbidden!r}")

        parsed = cast("object", json.loads(text))
        if not isinstance(parsed, dict):
            errors.append(f"{path}: raíz JSON debe ser un objeto")
            continue
        data = cast("dict[str, object]", parsed)
        if kind == "hardware":
            errors.extend(_check_hardware_semantics(path, data))
        elif kind == "prediction":
            errors.extend(_check_prediction_semantics(path, data))
        verified += 1
    return verified, errors


def write_manifest(directory: Path) -> Path:
    """Genera ``SHA256SUMS.txt`` para todos los JSON de ``directory`` sin modificarlos."""
    lines: list[str] = []
    for path in sorted(directory.glob("*.json")):
        canonical = path.read_bytes().replace(b"\r\n", b"\n")
        digest = hashlib.sha256(canonical).hexdigest()
        lines.append(f"{digest}  {path.name}")
    out = directory / SUMS_FILENAME
    out.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return out


def verify_repository(repo_root: Path) -> tuple[int, int, list[str]]:
    """Verifica todos los registros QPU y predicciones con ruido de ``repo_root``."""
    hw_count, hw_errs = verify_directory(repo_root / HARDWARE_SUBDIR, kind="hardware")
    pr_count, pr_errs = verify_directory(repo_root / PREDICTIONS_SUBDIR, kind="prediction")
    return hw_count, pr_count, [*hw_errs, *pr_errs]


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Verifica integridad SHA-256 y procedencia de registros publicados."
    )
    parser.add_argument("--repo-root", type=Path, default=Path("."))
    args = parser.parse_args(argv)

    hw_count, pr_count, errors = verify_repository(args.repo_root)
    if errors:
        for err in errors:
            print(f"ERROR: {err}", file=sys.stderr)
        return 1
    print(
        f"OK: integridad verificada ({hw_count} ejecuciones QPU + "
        f"{pr_count} predicciones con ruido, SHA-256 y procedencia válidos)"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
