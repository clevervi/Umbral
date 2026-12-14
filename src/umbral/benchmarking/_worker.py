"""Subproceso aislado para medir tiempo, CPU y RSS pico de una repetición (#44).

Recibe la petición en JSON por ``stdin`` y devuelve las métricas y la salida normalizada en JSON
por ``stdout``. Aislar cada repetición en un subproceso propio garantiza que ``ru_maxrss`` (Unix)
o ``PeakWorkingSetSize`` (Windows) mida el pico real de esa repetición y no un máximo acumulado.
"""

from __future__ import annotations

import ctypes
import importlib
import json
import os
import sys
import time
from typing import Any, cast

from umbral.core.contracts import EngineOptions, EngineOutput, JSONValue, Method, Precision
from umbral.core.registry import default_registry as default_experiment_registry
from umbral.engines.base import default_registry as default_engine_registry
from umbral.engines.ir import Circuit


def current_peak_rss_bytes() -> int:
    """RSS pico del proceso actual en bytes (``ru_maxrss`` en Unix, ``GetProcessMemoryInfo`` en
    Windows)."""
    if sys.platform != "win32":
        resource: Any = importlib.import_module("resource")
        rss = int(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss)
        # Linux devuelve KiB; macOS devuelve bytes.
        return rss if sys.platform == "darwin" else rss * 1024
    return _windows_peak_rss_bytes()


def _windows_peak_rss_bytes() -> int:
    wintypes: Any = importlib.import_module("ctypes.wintypes")

    class _ProcessMemoryCounters(ctypes.Structure):
        _fields_ = [
            ("cb", wintypes.DWORD),
            ("PageFaultCount", wintypes.DWORD),
            ("PeakWorkingSetSize", ctypes.c_size_t),
            ("WorkingSetSize", ctypes.c_size_t),
            ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
            ("QuotaPagedPoolUsage", ctypes.c_size_t),
            ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
            ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
            ("PagefileUsage", ctypes.c_size_t),
            ("PeakPagefileUsage", ctypes.c_size_t),
        ]

    counters = _ProcessMemoryCounters()
    counters.cb = ctypes.sizeof(counters)
    windll: Any = getattr(ctypes, "windll", None)
    if windll is None:
        return 0
    handle = windll.kernel32.GetCurrentProcess()
    if windll.psapi.GetProcessMemoryInfo(handle, ctypes.byref(counters), counters.cb):
        return int(counters.PeakWorkingSetSize)
    return 0


def _cpu_times() -> tuple[float, float]:
    times = os.times()
    return float(times.user), float(times.system)


def _output_to_json(output: EngineOutput) -> dict[str, JSONValue]:
    probs: dict[str, JSONValue] | None = (
        None if output.probabilities is None else dict(output.probabilities)
    )
    counts: dict[str, JSONValue] | None = (
        None if output.counts is None else dict(output.counts)
    )
    return {"probabilities": probs, "counts": counts}


def _run_payload(payload: dict[str, Any]) -> dict[str, JSONValue]:
    exp_id = str(payload["experiment_id"])
    params = cast("dict[str, JSONValue]", payload["params"])
    engine_name = str(payload["engine_name"])
    opts = EngineOptions(
        method=cast("Method", payload["method"]),
        precision=cast("Precision", payload["precision"]),
        shots=cast("int | None", payload["shots"]),
    )
    seed = int(payload["seed"])

    experiment = default_experiment_registry().get(exp_id)
    circuit = experiment.build(params)
    if not isinstance(circuit, Circuit):
        raise TypeError(f"se requiere un Circuit de la IR, recibido {type(circuit).__name__}")
    engine = default_engine_registry().create(engine_name)

    user_before, sys_before = _cpu_times()
    t0 = time.perf_counter_ns()
    output = engine.run(circuit, opts, seed)
    elapsed_ns = time.perf_counter_ns() - t0
    user_after, sys_after = _cpu_times()
    verdict = experiment.validate(params, output)

    cpu_user = max(0.0, user_after - user_before)
    cpu_sys = max(0.0, sys_after - sys_before)
    return {
        "wall_s": elapsed_ns / 1e9,
        "cpu_user_s": cpu_user,
        "cpu_system_s": cpu_sys,
        "cpu_s": cpu_user + cpu_sys,
        "peak_rss_bytes": float(current_peak_rss_bytes()),
        "output": _output_to_json(output),
        "verdict": {
            "status": verdict.status,
            "detail": verdict.detail,
            "max_error": verdict.max_error,
        },
    }


def main() -> int:
    raw = sys.stdin.read()
    payload = cast("dict[str, Any]", json.loads(raw))
    result = _run_payload(payload)
    sys.stdout.write(json.dumps(result, ensure_ascii=False, allow_nan=False) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
