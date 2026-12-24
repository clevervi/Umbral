"""Matriz de instalación de motores (#12): una celda {motor} x {python} y el informe agregado.

Solo stdlib. ``cell`` crea un entorno aislado con ``uv``, instala el motor con versiones fijadas,
mide tiempo de instalación y tamaño en disco y ejecuta ``engine_smoke.py`` con el Python del
entorno. ``report`` reúne los JSON de todas las celdas en una tabla Markdown.

Uso::

    python3 scripts/install_matrix.py cell <motor> <python> --outdir resultados/
    python3 scripts/install_matrix.py report resultados/ --output informe.md
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent

# Versiones consultadas en PyPI el 2026-12-10 (issue #12). La resolución transitiva la hace uv.
ENGINE_SPECS: dict[str, tuple[str, ...]] = {
    "cirq": ("cirq-core==1.7.0",),
    "qsimcirq": ("qsimcirq==0.22.1", "cirq-core==1.7.0"),
    "qiskit": ("qiskit==2.6.3",),
    "qiskit-aer": ("qiskit==2.6.3", "qiskit-aer==0.18.4"),
    "stim": ("stim==1.16.0",),
    "quimb": ("quimb==1.16.0", "cotengra==0.8.4"),
    "cotengra": ("cotengra==0.8.4", "numpy"),
    "cudaq": ("cudaq==0.17.0",),
}

LOG_TAIL = 4000


def _dir_size(path: Path) -> int:
    total = 0
    for root, _dirs, files in os.walk(path):
        for name in files:
            fp = Path(root) / name
            if not fp.is_symlink():
                total += fp.stat().st_size
    return total


def _venv_python(venv: Path) -> Path:
    return venv / ("Scripts/python.exe" if os.name == "nt" else "bin/python")


def _run(cmd: list[str], timeout: float) -> tuple[int, str, float]:
    start = time.perf_counter()
    try:
        proc = subprocess.run(  # noqa: S603 - argumentos controlados, sin shell
            cmd, capture_output=True, text=True, timeout=timeout, check=False
        )
        out = proc.stdout + proc.stderr
        code = proc.returncode
    except subprocess.TimeoutExpired as exc:
        out = f"timeout tras {timeout} s\n{exc.stdout or ''}{exc.stderr or ''}"
        code = -1
    return code, out, time.perf_counter() - start


def cell(engine: str, python: str, outdir: Path, timeout: float = 900) -> dict[str, Any]:
    uv = shutil.which("uv")
    if uv is None:
        raise SystemExit("uv no está en PATH")
    outdir.mkdir(parents=True, exist_ok=True)
    venv = outdir / f".venv-{engine}-{python}"
    shutil.rmtree(venv, ignore_errors=True)
    result: dict[str, Any] = {
        "engine": engine,
        "python_requested": python,
        "specs": list(ENGINE_SPECS[engine]),
        "status": "fail",
        "stage": "venv",
    }

    code, log, _ = _run(
        [uv, "venv", "--no-config", "--quiet", "--python", python, str(venv)], timeout
    )
    if code != 0:
        result["log_tail"] = log[-LOG_TAIL:]
        return result

    result["stage"] = "install"
    install = [
        uv,
        "pip",
        "install",
        "--no-config",
        "--python",
        str(_venv_python(venv)),
        *ENGINE_SPECS[engine],
    ]
    code, log, seconds = _run(install, timeout)
    result["install_s"] = seconds
    (outdir / f"install-{engine}-{python}.log").write_text(log, encoding="utf-8")
    if code != 0:
        result["log_tail"] = log[-LOG_TAIL:]
        return result
    result["venv_bytes"] = _dir_size(venv)

    result["stage"] = "smoke"
    smoke_json = outdir / f"smoke-{engine}-{python}.json"
    smoke = [str(_venv_python(venv)), str(HERE / "engine_smoke.py"), engine, "--output"]
    code, log, _ = _run([*smoke, str(smoke_json)], timeout)
    if smoke_json.exists():
        result["smoke"] = json.loads(smoke_json.read_text(encoding="utf-8"))
        smoke_json.unlink()
    if code != 0:
        result["log_tail"] = log[-LOG_TAIL:]
        return result
    result["status"] = "ok"
    result["stage"] = "done"
    shutil.rmtree(venv, ignore_errors=True)
    return result


def _num(value: float | None, spec: str) -> str:
    return "—" if value is None else format(value, spec)


def _detail(result: dict[str, Any]) -> str:
    """Primera causa legible de un fallo: el error del smoke o la última línea del log."""
    smoke: dict[str, Any] = result.get("smoke") or {}
    text = smoke.get("error") or ""
    if not text and result["status"] != "ok":
        tail = (result.get("log_tail") or "").strip().splitlines()
        text = tail[-1] if tail else ""
    return str(text).replace("|", "\\|")[:120]


def report(results: list[dict[str, Any]], run_url: str | None = None) -> str:
    """Tabla Markdown motor x Python con estado, tiempos, tamaño y error."""
    rows = sorted(results, key=lambda r: (r["engine"], r["python_requested"]))
    lines = ["## Matriz de instalación de motores", ""]
    if run_url:
        lines += [f"Run: {run_url}", ""]
    lines += [
        "| Motor | Python | Estado | Etapa | Instalación (s) | Entorno (MiB) "
        "| Import (s) | Error máx. GHZ | Detalle |",
        "|---|---|---|---|---|---|---|---|---|",
    ]
    for r in rows:
        smoke: dict[str, Any] = r.get("smoke") or {}
        size = r.get("venv_bytes")
        detail_text = _detail(r)
        lines.append(
            f"| {r['engine']} | {smoke.get('python') or r['python_requested']} "
            f"| {'ok' if r['status'] == 'ok' else 'fallo'} | {r['stage']} "
            f"| {_num(r.get('install_s'), '.1f')} "
            f"| {_num(size / 2**20 if size else None, '.0f')} "
            f"| {_num(smoke.get('import_s'), '.2f')} | {_num(smoke.get('max_error'), '.1e')} "
            f"| {detail_text} |"
        )
    numpy_lines = _numpy_summary(rows)
    if numpy_lines:
        lines += ["", "### Versiones de NumPy en entornos aislados", "", *numpy_lines]
    licenses = _non_osi_licenses(rows)
    if licenses:
        lines += ["", "### Licencias no OSI declaradas por dependencias", ""]
        lines += [f"- `{name}`: {lic} (motor: {eng})" for eng, name, lic in licenses]
    undeclared = _undeclared_engine_licenses(rows)
    if undeclared:
        lines += ["", "### Paquetes raíz sin licencia declarada en METADATA", ""]
        lines += [f"- `{name}`==`{ver}` (motor: {eng})" for eng, name, ver in undeclared]
    return "\n".join(lines) + "\n"


def _numpy_summary(rows: list[dict[str, Any]]) -> list[str]:
    """Resume NumPy por Python en entornos aislados sin equiparar diferencias a conflictos."""
    versions_by_py: dict[str, dict[str, set[str]]] = {}
    for r in rows:
        smoke: dict[str, Any] = r.get("smoke") or {}
        dists: list[dict[str, str | None]] = smoke.get("distributions", [])
        py = str(r["python_requested"])
        for dist in dists:
            name = (dist.get("name") or "").lower()
            ver = dist.get("version") or ""
            if name == "numpy" and ver:
                versions_by_py.setdefault(py, {}).setdefault(ver, set()).add(str(r["engine"]))
    out: list[str] = []
    for py, ver_map in sorted(versions_by_py.items()):
        if len(ver_map) == 1:
            ver, engines = next(iter(ver_map.items()))
            out.append(
                f"- Python {py}: versión compartida entre entornos aislados — "
                f"`numpy=={ver}` ({', '.join(sorted(engines))})"
            )
            continue
        for ver, engines in sorted(ver_map.items()):
            out.append(f"- Python {py}: `numpy=={ver}` ({', '.join(sorted(engines))})")
        out.append(
            f"- Nota: versiones diferentes de NumPy entre entornos aislados en Python {py} "
            "(no demuestra conflicto real; verificar restricciones o instalación conjunta)."
        )
    return out


def _undeclared_engine_licenses(rows: list[dict[str, Any]]) -> list[tuple[str, str, str]]:
    seen: set[tuple[str, str, str]] = set()
    out: list[tuple[str, str, str]] = []
    for r in rows:
        eng = str(r["engine"])
        specs = r.get("specs") or ENGINE_SPECS.get(eng, ())
        primary = {str(s).partition("==")[0].lower() for s in specs}
        smoke: dict[str, Any] = r.get("smoke") or {}
        dists: list[dict[str, str | None]] = smoke.get("distributions", [])
        for dist in dists:
            name = dist.get("name") or ""
            ver = dist.get("version") or "?"
            if name.lower() in primary and not dist.get("license"):
                key = (eng, name, ver)
                if key not in seen:
                    seen.add(key)
                    out.append(key)
    return out


def _non_osi_licenses(rows: list[dict[str, Any]]) -> list[tuple[str, str, str]]:
    seen: set[tuple[str, str]] = set()
    out: list[tuple[str, str, str]] = []
    for r in rows:
        smoke: dict[str, Any] = r.get("smoke") or {}
        dists: list[dict[str, str | None]] = smoke.get("distributions", [])
        for dist in dists:
            lic = dist.get("license") or ""
            name = dist.get("name") or "?"
            non_osi = "LicenseRef" in lic or "Proprietary" in lic
            if non_osi and (name, lic) not in seen:
                seen.add((name, lic))
                out.append((r["engine"], name, lic))
    return out


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0] if __doc__ else None)
    sub = parser.add_subparsers(dest="command", required=True)
    p_cell = sub.add_parser("cell", help="Instala y prueba un motor en un Python.")
    p_cell.add_argument("engine", choices=sorted(ENGINE_SPECS))
    p_cell.add_argument("python")
    p_cell.add_argument("--outdir", type=Path, required=True)
    p_rep = sub.add_parser("report", help="Agrega los JSON de las celdas.")
    p_rep.add_argument("indir", type=Path)
    p_rep.add_argument("--output", type=Path, help="Añade el Markdown a este archivo.")
    p_rep.add_argument("--run-url")
    args = parser.parse_args(argv)

    if args.command == "cell":
        result = cell(args.engine, args.python, args.outdir)
        name = f"cell-{args.engine}-{args.python}.json"
        (args.outdir / name).write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
        print(json.dumps({k: result.get(k) for k in ("engine", "python_requested", "status")}))
        return 0 if result["status"] == "ok" else 1

    files = sorted(args.indir.rglob("cell-*.json"))
    results = [json.loads(f.read_text(encoding="utf-8")) for f in files]
    text = report(results, args.run_url)
    if args.output:
        with args.output.open("a", encoding="utf-8") as fh:
            fh.write(text)
    else:
        sys.stdout.write(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
