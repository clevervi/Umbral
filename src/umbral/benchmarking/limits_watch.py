"""Vigilante de una prueba de límite (#13): corta por memoria o tiempo antes de que caiga el runner.

No usa ``ulimit -v``: limita direcciones reservadas, no memoria usada, y las bibliotecas con
varios hilos reservan mucho más de lo que tocan.
"""

from __future__ import annotations

import json
import os
import signal
import subprocess
import tempfile
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import IO, Final, cast

from umbral.benchmarking.limits import CAUSES, Cause, ProbeResult, mentions_memory
from umbral.core.contracts import JSONValue
from umbral.engines.base import available_memory_bytes

__all__ = ["WatchLimits", "run_watched"]

_DETAIL_CHARS: Final = 500


@dataclass(frozen=True, slots=True)
class WatchLimits:
    """Límites de una prueba, incluida la construcción del circuito."""

    timeout_s: float = 90.0
    min_available_bytes: int = 1 << 30
    poll_s: float = 0.05
    settle_s: float = 10.0
    """Espera máxima, tras cada prueba, a que el sistema devuelva la memoria."""


def _rss_bytes(pid: int) -> int:
    try:
        text = Path(f"/proc/{pid}/status").read_text(encoding="ascii", errors="replace")
    except OSError:
        return 0
    for line in text.splitlines():
        if line.startswith("VmRSS:"):
            return int(line.split()[1]) * 1024
    return 0


def _kill_group(pid: int) -> None:
    """Mata el grupo entero: un proceso nieto vivo ocuparía memoria en la prueba siguiente."""
    try:
        os.killpg(pid, signal.SIGKILL)
    except ProcessLookupError:
        return


def _settle(before: int | None, limits: WatchLimits, available: Callable[[], int | None]) -> None:
    """Espera a recuperar el 90 % de la memoria que había antes de la prueba.

    La memoria de un proceso muerto puede tardar en volver: sin esta espera, la prueba siguiente
    se cortaría sin haber gastado nada.
    """
    if before is None:
        return
    deadline = time.monotonic() + limits.settle_s
    while time.monotonic() < deadline:
        free = available()
        if free is None or free >= 0.9 * before:
            return
        time.sleep(limits.poll_s)


def _read_record(path: Path) -> dict[str, JSONValue]:
    try:
        loaded: object = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return cast("dict[str, JSONValue]", loaded) if isinstance(loaded, dict) else {}


def _tail(stream: IO[bytes]) -> str:
    size = stream.seek(0, os.SEEK_END)
    stream.seek(max(0, size - 4 * _DETAIL_CHARS))
    return stream.read().decode("utf-8", errors="replace").strip()[-_DETAIL_CHARS:]


def _number(value: JSONValue, default: float) -> float:
    return default if isinstance(value, bool) or not isinstance(value, int | float) else value


def _signal_name(code: int) -> str:
    try:
        return signal.Signals(-code).name
    except ValueError:
        return f"señal {-code}"


def _outcome(
    record: dict[str, JSONValue], code: int, killed: tuple[Cause, str] | None, stderr: str
) -> tuple[Cause, str]:
    if killed is not None:
        return killed
    if code == -signal.SIGKILL:
        return "memory", "el sistema terminó el proceso con SIGKILL (falta de memoria)"
    if code != 0:
        how = _signal_name(code) if code < 0 else f"código {code}"
        cause: Cause = "memory" if mentions_memory(stderr) else "engine_error"
        return cause, f"el proceso terminó con {how}: {stderr}"[:_DETAIL_CHARS]
    reported = record.get("cause")
    if reported not in CAUSES:
        return "engine_error", f"el proceso no dejó resultado: {stderr}"[:_DETAIL_CHARS]
    return reported, str(record.get("detail", ""))


def run_watched(
    argv: Sequence[str],
    n: int,
    result_path: Path,
    limits: WatchLimits,
    *,
    available: Callable[[], int | None] = available_memory_bytes,
) -> tuple[ProbeResult, dict[str, JSONValue]]:
    """Ejecuta ``argv`` en su propio grupo de procesos y lo mata si supera ``limits``.

    El hijo deja su resultado en ``result_path``; ``stdout`` se descarta, porque las bibliotecas
    escriben avisos en él. Devuelve el resultado y el JSON del hijo (vacío si no lo dejó).
    """
    result_path.unlink(missing_ok=True)
    before = available()
    killed: tuple[Cause, str] | None = None
    peak = 0
    with tempfile.TemporaryFile() as stderr:
        started = time.monotonic()
        with subprocess.Popen(  # noqa: S603 - argv lo construye el barrido, sin shell
            list(argv), stdout=subprocess.DEVNULL, stderr=stderr, start_new_session=True
        ) as proc:
            try:
                while proc.poll() is None:
                    peak = max(peak, _rss_bytes(proc.pid))
                    free = available()
                    if free is not None and free < limits.min_available_bytes:
                        killed = ("memory", f"cortado con {free} bytes disponibles")
                        break
                    if time.monotonic() - started > limits.timeout_s:
                        killed = ("timeout", f"superó {limits.timeout_s:g} s")
                        break
                    time.sleep(limits.poll_s)
            finally:
                _kill_group(proc.pid)
            code = proc.wait()
        elapsed = time.monotonic() - started
        _settle(before, limits, available)
        record = _read_record(result_path)
        cause, detail = _outcome(record, code, killed, _tail(stderr))
    result = ProbeResult(
        n=n,
        cause=cause,
        phase=str(record.get("phase", "start")),
        wall_s=_number(record.get("wall_s"), elapsed),
        peak_rss_bytes=max(peak, int(_number(record.get("peak_rss_bytes"), 0))),
        detail=detail,
    )
    return result, record
