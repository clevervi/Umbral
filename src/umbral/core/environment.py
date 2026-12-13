"""Captura del entorno de ejecución (#26): commit, versiones, hardware y CI sin secretos.

Reutiliza los parsers de ``/proc/cpuinfo``, ``/proc/meminfo`` y ``/etc/os-release`` de la sonda
R01 (``scripts/probe_runner.py``, #11) usando solo biblioteca estándar:

- **Allowlist explícita** (:data:`ALLOWED_ENV_VARS`): nunca se leen ni serializan variables de
  entorno arbitrarias ni secretos; fuera de GitHub Actions todos los campos ``ci`` quedan ``None``.
- **Sin imports de motores**: las versiones de paquetes (:data:`TRACKED_PACKAGES`) se obtienen con
  :func:`importlib.metadata.version`.
- **Compatible con ``result.v1``**: incluye ``format = "environment.v1"`` y el campo de nivel
  superior ``memory_available_bytes`` que consume :func:`umbral.engines.base.available_memory_bytes`.
"""

from __future__ import annotations

import importlib.metadata
import os
import platform
import shutil
import subprocess
from collections.abc import Callable, Mapping, Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Final

from umbral.core.contracts import JSONValue

__all__ = [
    "ALLOWED_ENV_VARS",
    "ENVIRONMENT_FORMAT",
    "TRACKED_PACKAGES",
    "capture_ci",
    "capture_environment",
    "capture_git",
    "capture_packages",
    "parse_cpuinfo",
    "parse_meminfo",
    "parse_os_release",
]

ENVIRONMENT_FORMAT: Final = "environment.v1"
"""Identificador del formato estructurado del bloque ``environment`` en ``result.v1``."""

ALLOWED_ENV_VARS: Final[tuple[str, ...]] = (
    "GITHUB_ACTIONS",
    "GITHUB_REPOSITORY",
    "GITHUB_REF",
    "GITHUB_SHA",
    "GITHUB_RUN_ID",
    "GITHUB_RUN_ATTEMPT",
    "GITHUB_WORKFLOW",
    "RUNNER_OS",
    "RUNNER_ARCH",
    "RUNNER_ENVIRONMENT",
    "ImageOS",
    "ImageVersion",
)
"""Allowlist explícita de variables de entorno no sensibles de GitHub Actions."""

TRACKED_PACKAGES: Final[tuple[str, ...]] = (
    "umbral",
    "jsonschema",
    "numpy",
    "qiskit",
    "qiskit-aer",
    "qiskit-ibm-runtime",
    "cirq-core",
    "qsimcirq",
    "stim",
    "pymatching",
    "quimb",
    "cotengra",
)
"""Paquetes relevantes cuya versión instalada se consulta sin importarlos."""

_ARM_PARTS: Final[Mapping[str, str]] = {
    "0xd0c": "Neoverse-N1",
    "0xd40": "Neoverse-V1",
    "0xd49": "Neoverse-N2",
    "0xd4f": "Neoverse-V2",
    "0xd8e": "Neoverse-N3",
    "0xd84": "Neoverse-V3",
}

_GIT_TIMEOUT_S: Final = 5.0


def _utc_now() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def _read_text(path: Path) -> str | None:
    try:
        return path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None


def parse_cpuinfo(text: str) -> dict[str, JSONValue]:
    """Extrae modelo, CPUs lógicas y flags SIMD del contenido de ``/proc/cpuinfo``."""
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
        name = _ARM_PARTS.get(part or "") if implementer == "0x41" else None
        model = name or f"implementer {implementer} part {part}"
    avx512: list[JSONValue] = sorted(f for f in flags if f.startswith("avx512"))
    return {
        "logical_cpus": processors or None,
        "model": model,
        "avx": "avx" in flags,
        "avx2": "avx2" in flags,
        "avx512": bool(avx512),
        "avx512_flags": avx512,
        "fma": "fma" in flags,
        "neon": "asimd" in flags,
        "sve": "sve" in flags,
        "sve2": "sve2" in flags,
    }


def parse_meminfo(text: str) -> dict[str, int | None]:
    """Devuelve ``total_bytes``, ``available_bytes`` y ``swap_total_bytes`` de ``/proc/meminfo``."""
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
    """Parsea ``/etc/os-release`` (pares ``CLAVE=valor``)."""
    out: dict[str, str] = {}
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        out[key] = value.strip().strip("\"'")
    return out


def capture_ci(environ: Mapping[str, str] | None = None) -> dict[str, str | None]:
    """Lee únicamente las variables no sensibles de :data:`ALLOWED_ENV_VARS`.

    Fuera de GitHub Actions todos los valores quedan en ``None``; nunca se copian otras variables.
    """
    source = os.environ if environ is None else environ
    out: dict[str, str | None] = {}
    for key in ALLOWED_ENV_VARS:
        value = source.get(key)
        out[key] = value if value else None
    return out


def capture_packages(packages: Sequence[str] = TRACKED_PACKAGES) -> dict[str, str | None]:
    """Versiones instaladas de ``packages`` mediante ``importlib.metadata`` (sin importarlos)."""
    versions: dict[str, str | None] = {}
    for name in packages:
        try:
            versions[name] = importlib.metadata.version(name)
        except importlib.metadata.PackageNotFoundError:
            versions[name] = None
    return versions


def _run_git(git_exe: str, args: Sequence[str], cwd: Path | None) -> str | None:
    try:
        completed = subprocess.run(  # noqa: S603 - ejecutable resuelto y argumentos constantes
            [git_exe, *args],
            cwd=cwd,
            capture_output=True,
            text=True,
            timeout=_GIT_TIMEOUT_S,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    return completed.stdout if completed.returncode == 0 else None


def capture_git(repo_dir: Path | None = None) -> dict[str, str | bool | None]:
    """Captura commit SHA, rama y flag ``dirty``; devuelve campos ``None`` fuera de un repo Git."""
    git_exe = shutil.which("git")
    if git_exe is None:
        return {"sha": None, "branch": None, "dirty": None}
    sha_out = _run_git(git_exe, ("rev-parse", "HEAD"), repo_dir)
    if sha_out is None:
        return {"sha": None, "branch": None, "dirty": None}
    branch_out = _run_git(git_exe, ("rev-parse", "--abbrev-ref", "HEAD"), repo_dir)
    status_out = _run_git(git_exe, ("status", "--porcelain"), repo_dir)
    return {
        "sha": sha_out.strip() or None,
        "branch": branch_out.strip() if branch_out is not None and branch_out.strip() else None,
        "dirty": None if status_out is None else bool(status_out.strip()),
    }


def _sysconf_memory_bytes() -> tuple[int | None, int | None]:
    try:
        page = os.sysconf("SC_PAGE_SIZE")
        total = os.sysconf("SC_PHYS_PAGES") * page
        avail = os.sysconf("SC_AVPHYS_PAGES") * page
    except (AttributeError, ValueError, OSError):
        return None, None
    return (total if total >= 0 else None, avail if avail >= 0 else None)


def _capture_memory() -> dict[str, int | None]:
    meminfo = parse_meminfo(_read_text(Path("/proc/meminfo")) or "")
    if meminfo["total_bytes"] is None or meminfo["available_bytes"] is None:
        total, avail = _sysconf_memory_bytes()
        if meminfo["total_bytes"] is None:
            meminfo["total_bytes"] = total
        if meminfo["available_bytes"] is None:
            meminfo["available_bytes"] = avail
    return meminfo


def _cpu_affinity() -> int | None:
    getaffinity = getattr(os, "sched_getaffinity", None)
    if getaffinity is None:
        return None
    try:
        return len(getaffinity(0))
    except OSError:
        return None


def capture_environment(
    *,
    environ: Mapping[str, str] | None = None,
    repo_dir: Path | None = None,
    clock: Callable[[], str] = _utc_now,
) -> dict[str, JSONValue]:
    """Captura el entorno completo en formato ``environment.v1`` compatible con ``result.v1``.

    No registra secretos ni variables fuera de :data:`ALLOWED_ENV_VARS`.
    """
    cpuinfo = parse_cpuinfo(_read_text(Path("/proc/cpuinfo")) or "")
    memory = _capture_memory()
    os_release = parse_os_release(_read_text(Path("/etc/os-release")) or "")
    git_info: dict[str, JSONValue] = dict(capture_git(repo_dir))
    packages: dict[str, JSONValue] = dict(capture_packages())
    ci_vars: dict[str, JSONValue] = dict(capture_ci(environ))
    mem_dict: dict[str, JSONValue] = dict(memory)
    return {
        "format": ENVIRONMENT_FORMAT,
        "captured_at": clock(),
        "git": git_info,
        "python": {
            "version": platform.python_version(),
            "implementation": platform.python_implementation(),
        },
        "os": {
            "system": platform.system(),
            "release": platform.release(),
            "machine": platform.machine(),
            "pretty_name": os_release.get("PRETTY_NAME"),
            "version_id": os_release.get("VERSION_ID"),
        },
        "cpu": {
            **cpuinfo,
            "os_cpu_count": os.cpu_count(),
            "affinity_cpus": _cpu_affinity(),
        },
        "memory": mem_dict,
        "memory_available_bytes": memory["available_bytes"],
        "packages": packages,
        "ci": ci_vars,
    }
