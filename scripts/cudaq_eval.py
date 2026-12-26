"""Evaluación de CUDA-Q en CPU (target ``qpp-cpu``) frente a qsim y Aer (#36).

Tres mediciones, con los circuitos de la campaña del techo de qubits (#13,
:func:`umbral.benchmarking.limits.build_circuit`):

- ``validate``: el vector de estado de CUDA-Q coincide con el motor de referencia (10 qubits).
- ``ceiling FAMILY``: mayor número de qubits con 3 de 3 ejecuciones correctas en 90 segundos, con
  el mismo protocolo y vigilante que #13 (``find_limit`` y ``run_watched``). Como el «método en
  sí» de #13, cada ejecución pide la amplitud de ``|0…0⟩``.
- ``compare FAMILY N``: comparación A/B intercalada en el mismo proceso (METHODOLOGY §3) de
  CUDA-Q contra qsim y contra Aer. Cada brazo traduce el circuito, simula y devuelve las 2ⁿ
  probabilidades.

``annotate`` imprime cada resultado como anotaciones ``cudaq-eval``, legibles con la API de
check-runs sin descargar artefactos.

CUDA-Q no es una dependencia de UMBRAL: el workflow lo instala aparte (``cudaq==0.17.0``) y este
script lo importa al usarlo. CUDA-Q indexa los estados en little-endian (el qubit 0 es el bit
menos significativo); la IR, en big-endian.
"""

from __future__ import annotations

import argparse
import contextlib
import importlib
import importlib.metadata
import json
import math
import os
import sys
import tempfile
import time
import warnings
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import Any, Final, cast

import numpy as np
from numpy.typing import NDArray

from umbral.benchmarking._worker import current_peak_rss_bytes
from umbral.benchmarking.compare import CompareConfig, compare_callables
from umbral.benchmarking.limits import (
    DENSE_START,
    FAMILIES,
    REPS,
    Cause,
    Family,
    LimitResult,
    ProbeResult,
    build_circuit,
    find_limit,
    mentions_memory,
)
from umbral.benchmarking.limits_watch import WatchLimits, run_watched
from umbral.core.contracts import EngineOptions, JSONValue
from umbral.core.environment import capture_environment
from umbral.engines.aer import AerEngine
from umbral.engines.ir import Circuit
from umbral.engines.qsim import QsimEngine
from umbral.engines.reference import statevector

SCHEMA: Final = "cudaq_eval.v1"
TARGET: Final = "qpp-cpu"
VALIDATION_N: Final = 10
TOLERANCE: Final = 1e-9
"""Error máximo en amplitudes frente a la referencia (ambos en ``complex128``)."""
QSIM_TOLERANCE: Final = 1e-5
"""qsim simula en ``complex64``."""
ANNOTATION_CHARS: Final = 3500
"""Longitud máxima del JSON de cada anotación; un resultado largo se reparte en varias."""

_ONE_QUBIT: Final = frozenset({"x", "y", "z", "h", "s", "sdg", "t", "tdg"})
_ROTATIONS: Final = {"rx": "rx", "ry": "ry", "rz": "rz", "p": "r1"}
_TWO_QUBIT: Final = frozenset({"cx", "cy", "cz", "swap"})


# --------------------------------------------------------------------------------------------
# CUDA-Q
# --------------------------------------------------------------------------------------------


def import_cudaq() -> Any:
    """Importa CUDA-Q con el target de CPU. Silencia sus avisos de APIs en preview."""
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        cudaq: Any = importlib.import_module("cudaq")
    cudaq.set_target(TARGET)
    return cudaq


def to_kernel(cudaq: Any, circuit: Circuit) -> Any:
    """Kernel de CUDA-Q con las mismas puertas que ``circuit``.

    Raises:
        ValueError: si el circuito usa una puerta sin traducción.
    """
    kernel: Any = cudaq.make_kernel()
    qubits: Any = kernel.qalloc(circuit.num_qubits)
    for op in circuit.operations:
        q = [qubits[i] for i in op.qubits]
        if op.gate == "id":
            continue
        if op.gate in _ONE_QUBIT:
            getattr(kernel, op.gate)(q[0])
        elif op.gate in _ROTATIONS:
            getattr(kernel, _ROTATIONS[op.gate])(op.params[0], q[0])
        elif op.gate in _TWO_QUBIT:
            getattr(kernel, op.gate)(q[0], q[1])
        elif op.gate == "cp":
            kernel.cr1(op.params[0], q[0], q[1])
        elif op.gate == "ccx":
            kernel.cx([q[0], q[1]], q[2])
        else:
            raise ValueError(f"puerta sin traducción a CUDA-Q: {op.gate}")
    return kernel


def cudaq_statevector(cudaq: Any, circuit: Circuit) -> NDArray[np.complex128]:
    """Vector de estado final en big-endian, como el resto de UMBRAL."""
    n = circuit.num_qubits
    little = np.asarray(cudaq.get_state(to_kernel(cudaq, circuit)), dtype=np.complex128)
    return little.reshape((2,) * n).transpose(tuple(range(n - 1, -1, -1))).reshape(-1)


# --------------------------------------------------------------------------------------------
# Validación
# --------------------------------------------------------------------------------------------


def validate(n: int = VALIDATION_N) -> dict[str, JSONValue]:
    """Error máximo de amplitud frente al motor de referencia, por circuito."""
    cudaq = import_cudaq()
    errors: dict[str, JSONValue] = {}
    for family in FAMILIES:
        circuit = build_circuit(family, n, clifford=False)
        expected = statevector(circuit)
        errors[family] = float(np.max(np.abs(cudaq_statevector(cudaq, circuit) - expected)))
    valid = all(isinstance(e, float) and e <= TOLERANCE for e in errors.values())
    return {"kind": "validate", "n": n, "tolerance": TOLERANCE, "errors": errors, "valid": valid}


# --------------------------------------------------------------------------------------------
# Techo de qubits
# --------------------------------------------------------------------------------------------


def child_main(family: Family, n: int, result_path: Path) -> None:
    """Una prueba del techo, en el subproceso vigilado. Reescribe el resultado en cada fase."""
    record: dict[str, JSONValue] = {}

    def save(**fields: JSONValue) -> None:
        record.update(fields)
        tmp = result_path.with_name(result_path.name + ".tmp")
        tmp.write_text(json.dumps(record), encoding="utf-8")
        os.replace(tmp, result_path)

    with contextlib.suppress(OSError):  # fuera de Linux no existe
        Path("/proc/self/oom_score_adj").write_text("1000", encoding="ascii")
    started = time.perf_counter()
    try:
        save(phase="import")
        cudaq = import_cudaq()
        save(phase="translate")
        started = time.perf_counter()
        kernel = to_kernel(cudaq, build_circuit(family, n, clifford=False))
        save(phase="run", translate_s=time.perf_counter() - started)
        started = time.perf_counter()
        amplitude = complex(cudaq.get_state(kernel)[0])
        if not math.isfinite(amplitude.real) or not math.isfinite(amplitude.imag):
            raise ValueError(f"amplitud no finita: {amplitude!r}")
        save(cause="ok", wall_s=time.perf_counter() - started)
    except Exception as exc:  # toda causa de fallo es un resultado de la medición
        detail = f"{type(exc).__name__}: {exc}"[:500]
        cause: Cause = (
            "memory"
            if isinstance(exc, MemoryError) or mentions_memory(detail)
            else ("engine_error")
        )
        save(cause=cause, detail=detail, wall_s=time.perf_counter() - started)
    finally:
        save(peak_rss_bytes=current_peak_rss_bytes())


def _probe(
    family: Family, n: int, scratch: Path, records: list[dict[str, JSONValue]]
) -> ProbeResult:
    argv = [sys.executable, str(Path(__file__).resolve()), "child", family, str(n), str(scratch)]
    result, record = run_watched(argv, n, scratch, WatchLimits())
    records.append(
        {
            "n": n,
            "cause": result.cause,
            "phase": result.phase,
            "wall_s": round(result.wall_s, 3),
            "translate_s": record.get("translate_s"),
            "peak_rss_bytes": result.peak_rss_bytes,
            "detail": result.detail or None,
        }
    )
    print(f"{family} n={n}: {result.cause} {result.wall_s:.2f} s", flush=True)
    return result


def ceiling(family: Family, deadline_s: float) -> dict[str, JSONValue]:
    """Busca el techo de ``family`` con el protocolo de #13."""
    started = time.monotonic()
    records: list[dict[str, JSONValue]] = []
    with tempfile.TemporaryDirectory() as tmp:
        scratch = Path(tmp) / "result.json"
        limit: LimitResult = find_limit(
            lambda n: _probe(family, n, scratch, records),
            scalable=False,
            expired=lambda: time.monotonic() - started >= deadline_s,
        )
    return {
        "kind": "ceiling",
        "family": family,
        "status": limit.status,
        "threshold": limit.threshold,
        "first_failure": limit.first_failure,
        "cause": limit.cause,
        "reps": REPS,
        "timeout_s": WatchLimits().timeout_s,
        "start_n": DENSE_START[0],
        "probes": cast("list[JSONValue]", records),
    }


# --------------------------------------------------------------------------------------------
# Comparación A/B
# --------------------------------------------------------------------------------------------


_REPORT_KEYS: Final = (
    "verdict",
    "p_value",
    "cliffs_delta",
    "relative_change",
    "relative_ci",
    "baseline_median",
    "candidate_median",
    "interleaved",
)


def _baselines(circuit: Circuit) -> dict[str, tuple[Callable[[], NDArray[np.float64]], float]]:
    """Brazos de referencia: función que da las probabilidades y tolerancia frente a CUDA-Q."""
    qsim = QsimEngine()
    aer = AerEngine()
    aer_opts = EngineOptions(method="statevector", precision="complex128")

    def run_qsim() -> NDArray[np.float64]:
        return np.abs(qsim.statevector(circuit).astype(np.complex128)) ** 2

    def run_aer() -> NDArray[np.float64]:
        return aer.probabilities(circuit, aer_opts)

    return {"qsim": (run_qsim, QSIM_TOLERANCE), "aer": (run_aer, TOLERANCE)}


def compare(family: Family, n: int, config: CompareConfig | None = None) -> dict[str, JSONValue]:
    """CUDA-Q (candidato) contra qsim y Aer (referencias), intercalados en el mismo proceso."""
    cudaq = import_cudaq()
    circuit = build_circuit(family, n, clifford=False)

    def run_cudaq() -> NDArray[np.float64]:
        return np.abs(cudaq_statevector(cudaq, circuit)) ** 2

    reference = run_cudaq()
    arms: dict[str, JSONValue] = {}
    for name, (baseline, tolerance) in _baselines(circuit).items():
        error = float(np.max(np.abs(baseline() - reference)))
        comparison = compare_callables(baseline, run_cudaq, config=config)
        report = comparison.report.to_dict()
        arms[name] = {
            "max_probability_error": error,
            "agrees": error <= tolerance,
            "baseline_wall_s": [round(s["wall_s"], 4) for s in comparison.baseline_samples],
            "cudaq_wall_s": [round(s["wall_s"], 4) for s in comparison.candidate_samples],
            **{k: report[k] for k in _REPORT_KEYS if k in report},
        }
        print(f"{family} n={n} cudaq vs {name}: {report.get('verdict')}", flush=True)
    return {
        "kind": "compare",
        "family": family,
        "n": n,
        "gates": len(circuit.operations),
        "arms": arms,
    }


# --------------------------------------------------------------------------------------------
# Salida
# --------------------------------------------------------------------------------------------


def _header() -> dict[str, JSONValue]:
    env = capture_environment()
    cpu = env.get("cpu")
    packages = env.get("packages")
    cudaq_version: str | None = None
    with contextlib.suppress(importlib.metadata.PackageNotFoundError):
        cudaq_version = importlib.metadata.version("cudaq")
    return {
        "schema": SCHEMA,
        "target": TARGET,
        "cudaq": cudaq_version,
        "run_id": os.environ.get("GITHUB_RUN_ID"),
        "git_sha": os.environ.get("GITHUB_SHA"),
        "omp_num_threads": os.environ.get("OMP_NUM_THREADS"),
        "cpu": cpu.get("model") if isinstance(cpu, dict) else None,
        "logical_cpus": cpu.get("logical_cpus") if isinstance(cpu, dict) else None,
        "qsimcirq": packages.get("qsimcirq") if isinstance(packages, dict) else None,
        "qiskit_aer": packages.get("qiskit-aer") if isinstance(packages, dict) else None,
    }


def annotation_lines(result: Mapping[str, JSONValue], label: str) -> list[str]:
    """Anotaciones ``::notice`` con el JSON compacto, repartido en trozos de ``ANNOTATION_CHARS``.

    Se escapan ``%``, ``\\r`` y ``\\n`` como pide el formato de comandos de GitHub Actions.
    """
    text = json.dumps(result, separators=(",", ":"), ensure_ascii=True)
    chunks = [text[i : i + ANNOTATION_CHARS] for i in range(0, len(text), ANNOTATION_CHARS)]
    lines: list[str] = []
    for index, chunk in enumerate(chunks, start=1):
        escaped = chunk.replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A")
        lines.append(f"::notice title=cudaq-eval {label} {index}/{len(chunks)}::{escaped}")
    return lines


def _write(result: dict[str, JSONValue], out: Path) -> None:
    out.parent.mkdir(parents=True, exist_ok=True)
    payload = {**_header(), **result}
    out.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"escrito {out}")


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0] if __doc__ else None)
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("validate", help="compara con el motor de referencia")
    p.add_argument("--out", type=Path, required=True)
    p = sub.add_parser("ceiling", help="techo de qubits de una familia")
    p.add_argument("family", choices=FAMILIES)
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--deadline-s", type=float, default=45 * 60)
    p = sub.add_parser("compare", help="A/B intercalado contra qsim y Aer")
    p.add_argument("family", choices=FAMILIES)
    p.add_argument("n", type=int)
    p.add_argument("--out", type=Path, required=True)
    p = sub.add_parser("annotate", help="imprime resultados como anotaciones")
    p.add_argument("files", type=Path, nargs="+")
    p = sub.add_parser("child", help=argparse.SUPPRESS)
    p.add_argument("family", choices=FAMILIES)
    p.add_argument("n", type=int)
    p.add_argument("result", type=Path)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = _build_parser().parse_args(argv)
    command = cast("str", args.command)
    if command == "child":
        child_main(cast("Family", args.family), cast("int", args.n), cast("Path", args.result))
        return 0
    if command == "annotate":
        for path in cast("list[Path]", args.files):
            result = cast("dict[str, JSONValue]", json.loads(path.read_text(encoding="utf-8")))
            for line in annotation_lines(result, path.stem):
                print(line)
        return 0
    out = cast("Path", args.out)
    if command == "validate":
        result = validate()
        _write(result, out)
        return 0 if result["valid"] else 1
    family = cast("Family", args.family)
    if command == "ceiling":
        _write(ceiling(family, cast("float", args.deadline_s)), out)
        return 0
    result = compare(family, cast("int", args.n))
    _write(result, out)
    arms = cast("dict[str, dict[str, JSONValue]]", result["arms"])
    return 0 if all(arm["agrees"] is True for arm in arms.values()) else 1


if __name__ == "__main__":
    raise SystemExit(main())
