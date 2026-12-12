"""Sonda de entorno del runner: CPU, RAM, disco, flags SIMD y variabilidad (#11).

Solo stdlib y ``/proc``: se ejecuta en GitHub Actions sin instalar el paquete ``umbral`` ni
dependencias. Los recursos se detectan en tiempo de ejecución en lugar de suponer las cifras
documentadas del runner.

Uso::

    python3 scripts/probe_runner.py --output probe.json [--summary resumen.md]
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import platform
import shutil
import statistics
import sys
import time
from pathlib import Path
from typing import Any

SCHEMA_VERSION = 1

# Variables de entorno que GitHub Actions define en sus runners alojados.
GITHUB_ENV_KEYS = (
    "RUNNER_OS",
    "RUNNER_ARCH",
    "RUNNER_ENVIRONMENT",
    "ImageOS",
    "ImageVersion",
    "GITHUB_REPOSITORY",
    "GITHUB_SHA",
    "GITHUB_REF",
    "GITHUB_RUN_ID",
    "GITHUB_RUN_ATTEMPT",
    "GITHUB_WORKFLOW",
    "GITHUB_SERVER_URL",
)


# Identificadores «CPU part» de Arm Ltd. (implementer 0x41) en servidores habituales.
ARM_PARTS = {
    "0xd0c": "Neoverse-N1",
    "0xd40": "Neoverse-V1",
    "0xd49": "Neoverse-N2",
    "0xd4f": "Neoverse-V2",
    "0xd8e": "Neoverse-N3",
    "0xd84": "Neoverse-V3",
}


def parse_cpuinfo(text: str) -> dict[str, Any]:
    """Extrae modelo, CPUs lógicas y flags SIMD del contenido de ``/proc/cpuinfo``.

    Admite el formato x86 (``model name``/``flags``) y el de ARM (``Features``/``CPU part``).
    """
    processors = 0
    model: str | None = None
    flags: set[str] = set()
    implementer: str | None = None
    part: str | None = None
    for raw in text.splitlines():
        key, sep, value = raw.partition(":")
        if not sep:
            continue
        key = key.strip().lower()
        value = value.strip()
        if key == "processor":
            processors += 1
        elif key in {"model name", "hardware", "cpu model"} and model is None and value:
            model = value
        elif key in {"flags", "features"} and not flags:
            flags = set(value.split())
        elif key == "cpu implementer" and implementer is None:
            implementer = value
        elif key == "cpu part" and part is None:
            part = value
    if model is None and implementer is not None:
        name = ARM_PARTS.get(part or "") if implementer == "0x41" else None
        model = name or f"implementer {implementer} part {part}"
    avx512 = sorted(f for f in flags if f.startswith("avx512"))
    return {
        "logical_cpus": processors or None,
        "model": model,
        "avx": "avx" in flags,
        "avx2": "avx2" in flags,
        "avx512": bool(avx512),
        "avx512_flags": avx512,
        "fma": "fma" in flags,
        # ARM: Advanced SIMD (NEON) se anuncia como «asimd»; SVE/SVE2 como «sve»/«sve2».
        "neon": "asimd" in flags,
        "sve": "sve" in flags,
        "sve2": "sve2" in flags,
    }


def parse_meminfo(text: str) -> dict[str, int | None]:
    """Devuelve MemTotal, MemAvailable y SwapTotal de ``/proc/meminfo`` en bytes."""
    wanted = {
        "MemTotal": "total_bytes",
        "MemAvailable": "available_bytes",
        "SwapTotal": "swap_total_bytes",
    }
    out: dict[str, int | None] = dict.fromkeys(wanted.values())
    for raw in text.splitlines():
        key, sep, value = raw.partition(":")
        if not sep or key not in wanted:
            continue
        parts = value.split()
        if not parts or not parts[0].isdigit():
            continue
        factor = 1024 if len(parts) > 1 and parts[1].lower() == "kb" else 1
        out[wanted[key]] = int(parts[0]) * factor
    return out


def parse_os_release(text: str) -> dict[str, str]:
    """Parsea ``/etc/os-release`` (pares CLAVE=valor, valores opcionalmente entrecomillados)."""
    out: dict[str, str] = {}
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        out[key] = value.strip().strip("\"'")
    return out


def _read(path: str) -> str | None:
    try:
        return Path(path).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None


def cgroup_limits() -> dict[str, str | None]:
    """Límites de cgroup v2 (si existen): pueden ser menores que lo que muestra ``/proc``."""
    cpu_max = _read("/sys/fs/cgroup/cpu.max")
    mem_max = _read("/sys/fs/cgroup/memory.max")
    return {
        "cpu_max": cpu_max.strip() if cpu_max else None,
        "memory_max": mem_max.strip() if mem_max else None,
    }


def disk_info(paths: list[str]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    for path in paths:
        if not path or path in seen or not Path(path).exists():
            continue
        seen.add(path)
        usage = shutil.disk_usage(path)
        out.append(
            {"path": path, "total_bytes": usage.total, "free_bytes": usage.free},
        )
    return out


def _spin(n: int) -> int:
    acc = 0
    for i in range(n):
        acc = (acc + i * i) % 1_000_003
    return acc


def timing_variability(repeats: int, iterations: int) -> dict[str, Any]:
    """Mide repetidamente un bucle CPU-bound fijo para estimar la variabilidad del runner.

    No es un benchmark: solo un indicador grueso (coeficiente de variación) que se
    complementa con la caracterización de ruido de #17.
    """
    _spin(iterations)  # calentamiento
    samples: list[float] = []
    for _ in range(repeats):
        start = time.perf_counter()
        _spin(iterations)
        samples.append(time.perf_counter() - start)
    mean = statistics.fmean(samples)
    stdev = statistics.stdev(samples) if len(samples) > 1 else 0.0
    return {
        "workload": f"bucle aritmético puro de {iterations} iteraciones",
        "repeats": repeats,
        "min_s": min(samples),
        "median_s": statistics.median(samples),
        "max_s": max(samples),
        "mean_s": mean,
        "stdev_s": stdev,
        "cv": stdev / mean if mean else None,
        "samples_s": samples,
    }


def collect(repeats: int = 15, iterations: int = 200_000) -> dict[str, Any]:
    cpuinfo = parse_cpuinfo(_read("/proc/cpuinfo") or "")
    affinity = len(os.sched_getaffinity(0)) if hasattr(os, "sched_getaffinity") else None
    os_release = parse_os_release(_read("/etc/os-release") or "")
    workspace = os.environ.get("GITHUB_WORKSPACE", "")
    try:
        load = list(os.getloadavg())
    except OSError:
        load = None
    return {
        "schema_version": SCHEMA_VERSION,
        "collected_at": dt.datetime.now(dt.UTC).isoformat(timespec="seconds"),
        "cpu": {
            **cpuinfo,
            "os_cpu_count": os.cpu_count(),
            "affinity_cpus": affinity,
            "machine": platform.machine(),
        },
        "memory": parse_meminfo(_read("/proc/meminfo") or ""),
        "disk": disk_info(["/", workspace, os.environ.get("RUNNER_TEMP", "")]),
        "cgroup": cgroup_limits(),
        "os": {
            "system": platform.system(),
            "kernel": platform.release(),
            "pretty_name": os_release.get("PRETTY_NAME"),
            "version_id": os_release.get("VERSION_ID"),
        },
        "python": {
            "implementation": platform.python_implementation(),
            "version": platform.python_version(),
            "executable": sys.executable,
        },
        "runner": {key: os.environ.get(key) for key in GITHUB_ENV_KEYS},
        "loadavg": load,
        "timing": timing_variability(repeats, iterations),
    }


def _yes_no(value: object) -> str:
    return "sí" if value else "no"


def _or_dash(*values: object) -> str:
    return " ".join(str(v) for v in values if v) or "—"


def _gib(value: int | None) -> str:
    return "—" if value is None else f"{value / 2**30:.1f} GiB"


def markdown_summary(data: dict[str, Any]) -> str:
    """Resumen legible para ``$GITHUB_STEP_SUMMARY``."""
    cpu = data["cpu"]
    mem = data["memory"]
    runner = data["runner"]
    timing = data["timing"]
    root = next((d for d in data["disk"] if d["path"] == "/"), None)
    avx512 = f"sí ({len(cpu['avx512_flags'])} flags)" if cpu["avx512"] else "no"
    cv = timing["cv"]
    rows = [
        ("Imagen del runner", _or_dash(runner.get("ImageOS"), runner.get("ImageVersion"))),
        ("Arquitectura", _or_dash(cpu["machine"], runner.get("RUNNER_ARCH"))),
        ("Modelo CPU", cpu["model"] or "—"),
        ("CPUs lógicas (cpuinfo / afinidad)", f"{cpu['logical_cpus']} / {cpu['affinity_cpus']}"),
        ("AVX2", _yes_no(cpu["avx2"])),
        ("AVX-512", avx512),
        ("NEON / SVE", f"{_yes_no(cpu['neon'])} / {_yes_no(cpu['sve'])}"),
        ("RAM total / disponible", f"{_gib(mem['total_bytes'])} / {_gib(mem['available_bytes'])}"),
        ("Disco libre en /", _gib(root["free_bytes"]) if root else "—"),
        ("SO / kernel", f"{data['os']['pretty_name']} / {data['os']['kernel']}"),
        ("Python", f"{data['python']['implementation']} {data['python']['version']}"),
        ("Variabilidad (CV del bucle)", "—" if cv is None else f"{cv:.2%}"),
    ]
    lines = ["## Sonda del runner", "", "| Dato | Valor |", "|---|---|"]
    lines += [f"| {k} | {v} |" for k, v in rows]
    return "\n".join(lines) + "\n"


def compact_record(data: dict[str, Any]) -> dict[str, Any]:
    """Subconjunto estable de la sonda para la tabla de resultados de runner-probe.md.

    Las claves están documentadas en ``docs/research/runner-probe.md`` y su orden es fijo. Un
    dato que la sonda no pudo leer sale como ``None`` (``null`` en JSON), nunca como texto de
    relleno: la tabla debe poder distinguir «ausente» de un valor medido.
    """
    cpu = data["cpu"]
    memory = data["memory"]
    runner = data["runner"]
    root = next((d for d in data["disk"] if d["path"] == "/"), None)
    return {
        "schema_version": data["schema_version"],
        "collected_at": data["collected_at"],
        "run_id": runner.get("GITHUB_RUN_ID"),
        "run_attempt": runner.get("GITHUB_RUN_ATTEMPT"),
        "sha": runner.get("GITHUB_SHA"),
        "image_os": runner.get("ImageOS"),
        "image_version": runner.get("ImageVersion"),
        "arch": cpu["machine"],
        "cpu": cpu["model"],
        "vcpu": cpu["logical_cpus"],
        "avx2": cpu["avx2"],
        "avx512": cpu["avx512"],
        "ram_total_bytes": memory["total_bytes"],
        "ram_available_bytes": memory["available_bytes"],
        "disk_free_root_bytes": root["free_bytes"] if root else None,
        "os": data["os"]["pretty_name"],
        "kernel": data["os"]["kernel"],
        "python": data["python"]["version"],
        "cv": data["timing"]["cv"],
    }


def annotation_line(data: dict[str, Any]) -> str:
    """Comando de workflow ``::notice`` con el registro compacto en JSON de una línea.

    Las anotaciones se pueden leer con la API REST de check-runs, sin descargar artefactos.
    Se escapan ``%``, ``\r`` y ``\n`` como exige la sintaxis de comandos de workflow.
    """
    body = json.dumps(compact_record(data), ensure_ascii=False, separators=(",", ":"))
    body = body.replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A")
    return f"::notice title=runner-probe::{body}"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0] if __doc__ else None)
    parser.add_argument("--output", type=Path, help="Ruta del JSON (por defecto, stdout).")
    parser.add_argument("--summary", type=Path, help="Añade un resumen Markdown a este archivo.")
    parser.add_argument("--repeats", type=int, default=15, help="Repeticiones del bucle.")
    parser.add_argument("--iterations", type=int, default=200_000, help="Tamaño del bucle.")
    parser.add_argument(
        "--annotation",
        action="store_true",
        help="Emite en stdout un ::notice con el registro compacto (requiere --output).",
    )
    args = parser.parse_args(argv)
    if args.repeats < 2 or args.iterations < 1:
        parser.error("--repeats debe ser >= 2 y --iterations >= 1")
    if args.annotation and not args.output:
        parser.error("--annotation requiere --output para no mezclar el JSON con la anotación")

    data = collect(args.repeats, args.iterations)
    payload = json.dumps(data, indent=2, ensure_ascii=False) + "\n"
    if args.output:
        args.output.write_text(payload, encoding="utf-8")
    else:
        sys.stdout.write(payload)
    if args.summary:
        with args.summary.open("a", encoding="utf-8") as fh:
            fh.write(markdown_summary(data))
    if args.annotation:
        sys.stdout.write(annotation_line(data) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
