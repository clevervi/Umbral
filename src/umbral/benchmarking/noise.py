"""Caracterización del ruido de medición en runners compartidos (#17, R07).

Implementa:

- Introspección de caché de CPU (``/sys/devices/system/cpu/cpu0/cache/index*``) y clasificación
  honesta del workload de memoria (``main-memory-exceeding-llc``, ``streaming-memory workload`` o
  ``llc-unverified`` cuando la LLC no puede verificarse).
- Tres workloads deterministas con carga constante por campaña (``cpu_scalar_mix``,
  ``mem_stream_triad`` y ``quantum_ref_rt`` con ``ReferenceEngine``).
- Protocolo de medición intra-job con pares A/A intercalados y balanceados aleatoriamente.
- Análisis estadístico sin pseudorreplicación: CV intra/inter-job (clásico y robusto), ANOVA de
  efectos aleatorios e ``ICC(1,1)``, bootstrap por clústeres de jobs, calibración A/A corregida
  (sin aplicar Wilson a pares solapados de jobs) y curvas de potencia/MDE separando ``J`` y ``K``.
"""

from __future__ import annotations

import json
import math
import os
import random
import re
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from itertools import pairwise
from pathlib import Path
from typing import Any, Final, Literal, cast

from umbral.benchmarking.compare import (
    DEFAULT_ALPHA,
    DEFAULT_MIN_EFFECT,
    CompareConfig,
    PairOrderLabel,
    compare_paired_samples,
    hodges_lehmann,
    mann_whitney_u,
    min_attainable_paired_p,
    pair_orders,
    paired_sign_flip_test,
    wilcoxon_signed_rank,
)
from umbral.benchmarking.runner import measure_once_callable
from umbral.benchmarking.stats import percentile
from umbral.core.contracts import EngineOptions, JSONValue
from umbral.core.environment import capture_environment
from umbral.core.seeding import derive_seed

__all__ = [
    "DEFAULT_CPU_ITERATIONS",
    "DEFAULT_MEM_PASSES",
    "DEFAULT_MEM_WORKING_SET_BYTES",
    "DEFAULT_QUANTUM_LAYERS",
    "DEFAULT_QUANTUM_QUBITS",
    "NOISE_ANALYSIS_SCHEMA",
    "NOISE_JOB_SCHEMA",
    "ROBUST_IQR_FACTOR",
    "WORKLOAD_NAMES",
    "NoiseJobConfig",
    "PowerAnalysisConfig",
    "PreparedWorkload",
    "VarianceDecomposition",
    "analyze_aa_calibration",
    "analyze_noise_campaign",
    "build_empty_diagnostic_analysis",
    "build_mem_stream_triad",
    "build_quantum_ref_rt",
    "capture_cpu_cache",
    "capture_wall_clock_info",
    "classify_memory_workload",
    "cluster_bootstrap_variability",
    "cpu_scalar_mix",
    "decompose_variance",
    "estimate_power_and_mde",
    "parse_cache_size_bytes",
    "render_noise_markdown",
    "run_noise_job",
    "wilson_ci_95",
]

NOISE_JOB_SCHEMA: Final = "umbral.runner_noise_job.v1"
NOISE_ANALYSIS_SCHEMA: Final = "umbral.runner_noise_analysis.v1"
ROBUST_IQR_FACTOR: Final = 1.3489795003921634
WORKLOAD_NAMES: Final[tuple[str, ...]] = (
    "cpu_scalar_mix",
    "mem_stream_triad",
    "quantum_ref_rt",
)

# Opción B (dirección operativa provisional): constantes fijas por campaña.
# Ventana operativa provisional 15-75 ms sobre observaciones parciales (Smoke #2 completo en Xeon
# y solo cpu_scalar_mix en Smoke #1 en EPYC; no es requisito de R07).
DEFAULT_CPU_ITERATIONS: Final = 160_000
DEFAULT_MEM_WORKING_SET_BYTES: Final = 128 * 1024 * 1024
DEFAULT_MEM_PASSES: Final = 8
DEFAULT_QUANTUM_QUBITS: Final = 12
DEFAULT_QUANTUM_LAYERS: Final = 40

R07_MIN_INDEPENDENT_JOBS: Final = 10
DEFAULT_CLUSTER_RESAMPLES: Final = 2_000
DEFAULT_TARGET_POWER: Final = 0.80
_MASK_64: Final = 0xFFFFFFFFFFFFFFFF
_LCG_A: Final = 6364136223846793005
_LCG_C: Final = 1442695040888963407
_QUANTUM_RETURN_TOL: Final = 1e-10
_Z_95: Final = 1.959963984540054
_HEX64_RE: Final = re.compile(r"^0x[0-9a-f]{16}$")
_INVALID_CHECKSUMS: Final = frozenset({"invalid", "missing_probs"})
_VALID_MEMORY_CLASSES: Final = frozenset(
    {"main-memory-exceeding-llc", "streaming-memory workload", "llc-unverified"}
)
_WORKLOAD_REQUIRED_PARAMS: Final[dict[str, tuple[str, ...]]] = {
    "cpu_scalar_mix": ("iterations",),
    "mem_stream_triad": ("working_set_bytes", "passes"),
    "quantum_ref_rt": ("num_qubits", "layers"),
}
_ARCH_ALIASES: Final[dict[str, str]] = {
    "x86_64": "x86_64",
    "amd64": "x86_64",
    "x64": "x86_64",
    "aarch64": "arm64",
    "arm64": "arm64",
}


@dataclass(frozen=True, slots=True)
class NoiseJobConfig:
    """Configuración fija de un job de caracterización R07."""

    job_index: int = 0
    root_seed: int = 170001
    warmup: int = 3
    repetitions: int = 20
    cpu_iterations: int = DEFAULT_CPU_ITERATIONS
    mem_working_set_bytes: int = DEFAULT_MEM_WORKING_SET_BYTES
    mem_passes: int = DEFAULT_MEM_PASSES
    quantum_qubits: int = DEFAULT_QUANTUM_QUBITS
    quantum_layers: int = DEFAULT_QUANTUM_LAYERS

    def __post_init__(self) -> None:
        if isinstance(self.job_index, bool) or self.job_index < 0:
            raise ValueError(f"job_index debe ser entero >= 0; recibido {self.job_index!r}")
        if isinstance(self.warmup, bool) or self.warmup < 0:
            raise ValueError(f"warmup debe ser entero >= 0; recibido {self.warmup!r}")
        if isinstance(self.repetitions, bool) or self.repetitions < 2:
            raise ValueError(f"repetitions debe ser entero >= 2; recibido {self.repetitions!r}")
        if isinstance(self.cpu_iterations, bool) or self.cpu_iterations < 1:
            raise ValueError("cpu_iterations debe ser entero >= 1")
        if isinstance(self.mem_working_set_bytes, bool) or self.mem_working_set_bytes < 24:
            raise ValueError("mem_working_set_bytes debe ser >= 24 bytes")
        if isinstance(self.mem_passes, bool) or self.mem_passes < 1:
            raise ValueError("mem_passes debe ser entero >= 1")
        if isinstance(self.quantum_qubits, bool) or self.quantum_qubits < 2:
            raise ValueError("quantum_qubits debe ser entero >= 2")
        if isinstance(self.quantum_layers, bool) or self.quantum_layers < 1:
            raise ValueError("quantum_layers debe ser entero >= 1")


@dataclass(frozen=True, slots=True)
class PowerAnalysisConfig:
    """Parámetros del análisis de potencia y MDE (separando ``J`` y ``K``)."""

    alpha: float = DEFAULT_ALPHA
    target_power: float = DEFAULT_TARGET_POWER
    effect_grid: tuple[float, ...] = (0.0, 0.01, 0.02, 0.03, 0.05, 0.08, 0.10, 0.15, 0.20)
    paired_k_grid: tuple[int, ...] = (6, 8, 10, 15, 20, 30)
    independent_j_grid: tuple[int, ...] = (5, 10, 15, 20)
    trials: int = 500
    sign_flip_permutations: int = 500
    reps_per_job: int = 20
    min_effect: float = DEFAULT_MIN_EFFECT
    independent_method: Literal["direct_median_mc", "asymptotic_normal_approx"] = "direct_median_mc"
    seed: int = 170001

    def __post_init__(self) -> None:
        if not (0.0 < self.alpha < 1.0):
            raise ValueError(f"alpha debe estar en (0, 1); recibido {self.alpha!r}")
        if not (0.0 < self.target_power < 1.0):
            raise ValueError(f"target_power debe estar en (0, 1); recibido {self.target_power!r}")
        if isinstance(self.trials, bool) or self.trials < 1:
            raise ValueError(f"trials debe ser entero >= 1; recibido {self.trials!r}")
        if isinstance(self.sign_flip_permutations, bool) or self.sign_flip_permutations < 1:
            raise ValueError(
                "sign_flip_permutations debe ser entero >= 1; "
                f"recibido {self.sign_flip_permutations!r}"
            )
        if isinstance(self.reps_per_job, bool) or self.reps_per_job < 1:
            raise ValueError(f"reps_per_job debe ser entero >= 1; recibido {self.reps_per_job!r}")
        if not math.isfinite(self.min_effect) or self.min_effect < 0.0:
            raise ValueError(f"min_effect debe ser finito y >= 0; recibido {self.min_effect!r}")
        if self.independent_method not in ("direct_median_mc", "asymptotic_normal_approx"):
            raise ValueError(f"independent_method inválido: {self.independent_method!r}")


@dataclass(frozen=True, slots=True)
class PreparedWorkload:
    """Carga determinista preconstruida fuera de la región cronometrada."""

    name: str
    run: Callable[[], object]
    verify: Callable[[object], tuple[bool, str]]
    metadata: dict[str, JSONValue]


@dataclass(frozen=True, slots=True)
class VarianceDecomposition:
    """Componentes de varianza ANOVA de efectos aleatorios de un factor e ``ICC(1,1)``."""

    n_jobs: int
    total_samples: int
    effective_n0: float
    grand_mean: float
    ms_between: float
    ms_within: float
    sigma_inter_sq: float
    sigma_intra_sq: float
    icc_1_1: float | None
    scale: Literal["log", "linear"]

    def to_dict(self) -> dict[str, JSONValue]:
        """Serializa las componentes de varianza a JSON puro."""
        return {
            "n_jobs": self.n_jobs,
            "total_samples": self.total_samples,
            "effective_n0": self.effective_n0,
            "grand_mean": self.grand_mean,
            "ms_between": self.ms_between,
            "ms_within": self.ms_within,
            "sigma_inter_sq": self.sigma_inter_sq,
            "sigma_intra_sq": self.sigma_intra_sq,
            "sigma_inter": math.sqrt(self.sigma_inter_sq),
            "sigma_intra": math.sqrt(self.sigma_intra_sq),
            "icc_1_1": self.icc_1_1,
            "scale": self.scale,
        }


def parse_cache_size_bytes(raw: str) -> int | None:
    """Convierte tamaños sysfs (p. ej. ``32K``, ``16M``, ``1024``) a bytes."""
    text = raw.strip().upper()
    if not text:
        return None
    suffix_mult = {"K": 1024, "M": 1024**2, "G": 1024**3}
    mult = 1
    if text[-1] in suffix_mult:
        mult = suffix_mult[text[-1]]
        text = text[:-1].strip()
    if not text.isdigit():
        return None
    return int(text) * mult


_VALID_CACHE_TYPES: Final[frozenset[str]] = frozenset({"Data", "Unified", "Instruction"})
_DATA_CACHE_TYPES: Final[frozenset[str]] = frozenset({"Data", "Unified"})


def capture_cpu_cache(cache_root: Path | None = None) -> dict[str, JSONValue]:
    """Lee niveles, tipos y tamaños de caché desde ``/sys/devices/system/cpu/cpu0/cache``."""
    root = Path("/sys/devices/system/cpu/cpu0/cache") if cache_root is None else cache_root
    if not root.is_dir():
        return {
            "source": "unavailable",
            "entries": [],
            "llc_bytes": None,
            "unverified_reason": f"directorio sysfs no disponible: {root}",
        }

    entries: list[JSONValue] = []
    incomplete_entries: list[str] = []
    max_level = -1
    llc_bytes: int | None = None
    for index_dir in sorted(root.glob("index*")):
        if not index_dir.is_dir():
            continue
        level_txt = _safe_read_text(index_dir / "level")
        type_txt = _safe_read_text(index_dir / "type")
        size_txt = _safe_read_text(index_dir / "size")
        level_val = int(level_txt) if level_txt is not None and level_txt.isdigit() else None
        size_bytes = parse_cache_size_bytes(size_txt) if size_txt is not None else None
        entries.append(
            {
                "index": index_dir.name,
                "level": level_val,
                "type": type_txt,
                "size_raw": size_txt,
                "size_bytes": size_bytes,
            }
        )
        if (
            level_val is None
            or level_val < 1
            or size_bytes is None
            or size_bytes <= 0
            or type_txt not in _VALID_CACHE_TYPES
        ):
            incomplete_entries.append(index_dir.name)
            continue
        if type_txt not in _DATA_CACHE_TYPES:
            continue
        if level_val > max_level:
            max_level = level_val
            llc_bytes = size_bytes
        elif level_val == max_level and (llc_bytes is None or size_bytes > llc_bytes):
            llc_bytes = size_bytes

    source = "sysfs" if entries else "unavailable"
    reason: str | None = None
    if not entries:
        reason = f"sin entradas index* en {root}"
    elif incomplete_entries:
        llc_bytes = None
        joined = ", ".join(incomplete_entries)
        reason = f"entradas sysfs incompletas o inválidas en {root}: {joined}"
    elif llc_bytes is None or llc_bytes <= 0:
        reason = f"no se pudo determinar un tamaño LLC válido en {root}"

    return {
        "source": source,
        "entries": entries,
        "llc_bytes": llc_bytes,
        "unverified_reason": reason,
    }


def _safe_read_text(path: Path) -> str | None:
    try:
        return path.read_text(encoding="utf-8", errors="replace").strip()
    except OSError:
        return None


def _parse_cache_entry(idx: int, raw_entry: object) -> tuple[int, str, int] | str:
    if not isinstance(raw_entry, Mapping):
        return f"entrada cpu_cache.entries[{idx}] malformada"
    entry = cast("Mapping[str, Any]", raw_entry)
    level = entry.get("level")
    if isinstance(level, bool) or not isinstance(level, int) or level < 1:
        return f"entrada cpu_cache.entries[{idx}].level inválido ({level!r})"
    ctype = entry.get("type")
    if not isinstance(ctype, str) or ctype not in _VALID_CACHE_TYPES:
        return f"entrada cpu_cache.entries[{idx}].type inválido ({ctype!r})"
    size_bytes = entry.get("size_bytes")
    if isinstance(size_bytes, bool) or not isinstance(size_bytes, int) or size_bytes <= 0:
        return f"entrada cpu_cache.entries[{idx}].size_bytes inválido ({size_bytes!r})"
    if "size_raw" in entry:
        size_raw = entry["size_raw"]
        if not isinstance(size_raw, str) or parse_cache_size_bytes(size_raw) != size_bytes:
            return f"entrada cpu_cache.entries[{idx}].size_raw incoherente ({size_raw!r})"
    return level, ctype, size_bytes


def _llc_bytes_from_cache_entries(entries: object) -> tuple[int | None, str | None]:
    if not isinstance(entries, Sequence) or isinstance(entries, str | bytes | bytearray):
        return None, "cpu_cache.entries ausente o vacío"
    items = cast("Sequence[Any]", entries)
    if not items:
        return None, "cpu_cache.entries ausente o vacío"

    max_level = -1
    derived_llc: int | None = None
    for idx, raw_entry in enumerate(items):
        parsed = _parse_cache_entry(idx, raw_entry)
        if isinstance(parsed, str):
            return None, parsed
        level, ctype, size_bytes = parsed
        if ctype not in _DATA_CACHE_TYPES:
            continue
        if level > max_level:
            max_level = level
            derived_llc = size_bytes
        elif level == max_level and (derived_llc is None or size_bytes > derived_llc):
            derived_llc = size_bytes

    if derived_llc is None:
        return None, "cpu_cache.entries no contiene cachés Data/Unified válidas"
    return derived_llc, None


def _memory_llc_unverified_reason(cache_info: Mapping[str, JSONValue]) -> str | None:
    source = cache_info.get("source")
    raw_reason = cache_info.get("unverified_reason")
    has_reason = raw_reason is not None and (
        not isinstance(raw_reason, str) or bool(raw_reason.strip())
    )
    extra = f" ({raw_reason})" if isinstance(raw_reason, str) and raw_reason.strip() else ""
    if source != "sysfs":
        return f"fuente de caché no verificada (source={source!r}){extra}"
    if has_reason:
        return f"caché sysfs marcada como no verificada ({raw_reason!r})"
    llc = cache_info.get("llc_bytes")
    if isinstance(llc, bool) or not isinstance(llc, int) or llc <= 0:
        return f"llc_bytes ausente o inválido ({llc!r})"
    derived_llc, entries_err = _llc_bytes_from_cache_entries(cache_info.get("entries"))
    if entries_err is not None or derived_llc is None:
        return entries_err or "cpu_cache.entries inválido"
    if llc != derived_llc:
        return f"llc_bytes ({llc}) incoherente con cpu_cache.entries ({derived_llc})"
    return None


def classify_memory_workload(working_set_bytes: int, cache_info: Mapping[str, JSONValue]) -> str:
    """Clasifica honestamente el workload de memoria frente a la LLC verificada."""
    if isinstance(working_set_bytes, bool) or working_set_bytes < 1:
        raise ValueError(f"working_set_bytes debe ser entero >= 1; recibido {working_set_bytes!r}")
    if _memory_llc_unverified_reason(cache_info) is not None:
        return "llc-unverified"
    llc = cast("int", cache_info["llc_bytes"])
    if working_set_bytes > llc:
        return "main-memory-exceeding-llc"
    return "streaming-memory workload"


def capture_wall_clock_info() -> dict[str, JSONValue]:
    """Registra la resolución e implementación reportadas por ``perf_counter``."""
    info = time.get_clock_info("perf_counter")
    return {
        "clock_name": "perf_counter_ns",
        "unit": "nanoseconds (converted to seconds in wall_s)",
        "clock_resolution_s": float(info.resolution),
        "clock_implementation": str(info.implementation),
        "monotonic": bool(info.monotonic),
        "adjustable": bool(info.adjustable),
    }


def cpu_scalar_mix(iterations: int = DEFAULT_CPU_ITERATIONS, seed: int = 0) -> int:
    """Workload CPU-bound en Python puro (stdlib, sin asignaciones en heap en el bucle)."""
    if isinstance(iterations, bool) or iterations < 1:
        raise ValueError(f"iterations debe ser entero >= 1; recibido {iterations!r}")
    state = (seed ^ 0x9E3779B97F4A7C15) & _MASK_64
    acc_fp = 0.0
    mask = _MASK_64
    lcg_a = _LCG_A
    lcg_c = _LCG_C
    for idx in range(iterations):
        state = (state * lcg_a + lcg_c) & mask
        frac = ((state >> 11) & 0x1FFFFF) * (1.0 / 2097152.0)
        acc_fp += (frac * frac + (idx & 7) * 0.125) * 0.5
    # Checksum entero exacto (invariante frente a ligeras variaciones FP entre CPUs).
    _ = acc_fp
    return state


def build_cpu_scalar_mix(
    iterations: int = DEFAULT_CPU_ITERATIONS, seed: int = 0
) -> PreparedWorkload:
    """Prepara el workload ``cpu_scalar_mix`` y su checksum exacto de referencia."""
    expected = cpu_scalar_mix(iterations, seed)

    def _run() -> int:
        return cpu_scalar_mix(iterations, seed)

    def _verify(value: object) -> tuple[bool, str]:
        ok = isinstance(value, int) and value == expected
        return ok, f"0x{value:016x}" if isinstance(value, int) else "invalid"

    return PreparedWorkload(
        name="cpu_scalar_mix",
        run=_run,
        verify=_verify,
        metadata={
            "workload_class": "cpu-bound",
            "iterations": iterations,
            "expected_checksum": f"0x{expected:016x}",
        },
    )


def build_mem_stream_triad(
    working_set_bytes: int = DEFAULT_MEM_WORKING_SET_BYTES,
    passes: int = DEFAULT_MEM_PASSES,
    seed: int = 0,
) -> PreparedWorkload:
    """Prepara el workload ``mem_stream_triad`` con tres búferes ``float64`` preasignados."""
    import numpy as np  # noqa: PLC0415 - lazy para permitir análisis puro con stdlib

    elem_count = working_set_bytes // (3 * 8)
    if elem_count < 1:
        raise ValueError("working_set_bytes demasiado pequeño para 3 arrays float64")
    actual_bytes = elem_count * 3 * 8
    rng = np.random.default_rng(seed)
    buf_a = rng.uniform(0.5, 1.5, size=elem_count).astype(np.float64)
    buf_b = rng.uniform(0.5, 1.5, size=elem_count).astype(np.float64)
    buf_out = np.empty(elem_count, dtype=np.float64)
    scalar = 1.618033988749895

    def _run() -> float:
        for _ in range(passes):
            np.multiply(buf_b, scalar, out=buf_out)
            np.add(buf_a, buf_out, out=buf_out)
        return float(buf_out[0] + buf_out[-1])

    _ = _run()
    expected_sum = float(np.sum(buf_out, dtype=np.float64))

    def _verify(_value: object) -> tuple[bool, str]:
        current = float(np.sum(buf_out, dtype=np.float64))
        tol = max(1e-9, abs(expected_sum) * 1e-11)
        ok = math.isfinite(current) and abs(current - expected_sum) <= tol
        return ok, f"{current:.12e}"

    return PreparedWorkload(
        name="mem_stream_triad",
        run=_run,
        verify=_verify,
        metadata={
            "element_count": elem_count,
            "working_set_bytes": actual_bytes,
            "passes": passes,
            "dtype": "float64",
            "expected_sum": expected_sum,
        },
    )


def build_quantum_ref_rt(
    num_qubits: int = DEFAULT_QUANTUM_QUBITS,
    layers: int = DEFAULT_QUANTUM_LAYERS,
    seed: int = 0,
) -> PreparedWorkload:
    """Prepara ``quantum_ref_rt`` (``U† U |0…0⟩``) sobre ``ReferenceEngine`` ``complex128``."""
    from umbral.engines.ir import CircuitBuilder  # noqa: PLC0415 - lazy para análisis stdlib
    from umbral.engines.reference import ReferenceEngine  # noqa: PLC0415

    builder = CircuitBuilder(num_qubits, name="quantum_ref_rt")
    forward_ops: list[tuple[str, tuple[int, ...], tuple[float, ...]]] = []

    for layer in range(layers):
        for q in range(num_qubits):
            ry_raw = derive_seed(seed, "q_angle", layer, q, "ry")
            rz_raw = derive_seed(seed, "q_angle", layer, q, "rz")
            theta = 0.2 + 2.6 * ((ry_raw & 0xFFFFFFFF) / float(1 << 32))
            phi = 0.2 + 2.6 * ((rz_raw & 0xFFFFFFFF) / float(1 << 32))
            forward_ops.append(("ry", (q,), (theta,)))
            forward_ops.append(("rz", (q,), (phi,)))
        start = layer % 2
        for q in range(start, num_qubits - 1, 2):
            forward_ops.append(("cx", (q, q + 1), ()))

    for gate, qubits, params in forward_ops:
        builder.gate(gate, *qubits, params=params)
    for gate, qubits, params in reversed(forward_ops):
        inv_params = tuple(-p for p in params)
        builder.gate(gate, *qubits, params=inv_params)

    circuit = builder.build()
    engine = ReferenceEngine()
    options = EngineOptions(method="statevector", precision="complex128", shots=None)
    zero_key = "0" * num_qubits

    def _run() -> object:
        return engine.run(circuit, options, seed)

    def _verify(value: object) -> tuple[bool, str]:
        probs = getattr(value, "probabilities", None)
        if not isinstance(probs, Mapping):
            return False, "missing_probs"
        p0 = float(cast("Mapping[str, float]", probs).get(zero_key, 0.0))
        ok = math.isfinite(p0) and abs(p0 - 1.0) < _QUANTUM_RETURN_TOL
        return ok, f"{p0:.15f}"

    return PreparedWorkload(
        name="quantum_ref_rt",
        run=_run,
        verify=_verify,
        metadata={
            "workload_class": "quantum-reference-statevector",
            "engine": "reference",
            "precision": "complex128",
            "num_qubits": num_qubits,
            "layers": layers,
            "total_gates": len(circuit.operations),
            "depth": circuit.depth(),
            "is_clifford": circuit.is_clifford,
            "zero_key": zero_key,
        },
    )


def _measure_workload_aa(
    workload: PreparedWorkload,
    *,
    warmup: int,
    repetitions: int,
    workload_seed: int,
) -> dict[str, JSONValue]:
    warm_sched = pair_orders(warmup, "randomized_balanced", derive_seed(workload_seed, "warmup"))
    warm_rows: list[JSONValue] = []
    for idx, pair in enumerate(warm_sched):
        order_lbl: PairOrderLabel = "AB" if pair == ("baseline", "candidate") else "BA"
        arms: dict[str, JSONValue] = {}
        for arm in pair:
            key = "arm_a" if arm == "baseline" else "arm_b"
            holder: dict[str, object] = {}

            def _wrapped(h: dict[str, object] = holder) -> None:
                h["out"] = workload.run()

            metrics = measure_once_callable(_wrapped)
            ok, checksum = workload.verify(holder["out"])
            arms[key] = {
                "wall_s": metrics["wall_s"],
                "cpu_s": metrics["cpu_s"],
                "peak_rss_bytes": metrics["peak_rss_bytes"],
                "check_ok": ok,
                "checksum": checksum,
            }
        warm_rows.append(
            {
                "pair_index": idx,
                "order_in_pair": order_lbl,
                "arm_a": arms["arm_a"],
                "arm_b": arms["arm_b"],
            }
        )

    meas_sched = pair_orders(
        repetitions, "randomized_balanced", derive_seed(workload_seed, "measured")
    )
    pair_rows: list[JSONValue] = []
    for idx, pair in enumerate(meas_sched):
        order_lbl = "AB" if pair == ("baseline", "candidate") else "BA"
        arms = {}
        for arm in pair:
            key = "arm_a" if arm == "baseline" else "arm_b"
            holder = {}

            def _wrapped_m(h: dict[str, object] = holder) -> None:
                h["out"] = workload.run()

            metrics = measure_once_callable(_wrapped_m)
            ok, checksum = workload.verify(holder["out"])
            arms[key] = {
                "wall_s": metrics["wall_s"],
                "cpu_s": metrics["cpu_s"],
                "peak_rss_bytes": metrics["peak_rss_bytes"],
                "check_ok": ok,
                "checksum": checksum,
            }
        pair_rows.append(
            {
                "pair_index": idx,
                "order_in_pair": order_lbl,
                "arm_a": arms["arm_a"],
                "arm_b": arms["arm_b"],
            }
        )

    return {
        "name": workload.name,
        "seed": workload_seed,
        "metadata": dict(workload.metadata),
        "warmup_samples": warm_rows,
        "paired_samples": pair_rows,
    }


def run_noise_job(config: NoiseJobConfig) -> dict[str, JSONValue]:
    """Ejecuta un único job independiente de la campaña R07 y devuelve su registro JSON."""
    env = capture_environment()
    cache = capture_cpu_cache()
    job_seed = derive_seed(config.root_seed, "r07", "job", config.job_index)

    cpu_seed = derive_seed(job_seed, "workload", "cpu_scalar_mix")
    mem_seed = derive_seed(job_seed, "workload", "mem_stream_triad")
    q_seed = derive_seed(job_seed, "workload", "quantum_ref_rt")

    cpu_wl = build_cpu_scalar_mix(config.cpu_iterations, cpu_seed)
    mem_wl = build_mem_stream_triad(config.mem_working_set_bytes, config.mem_passes, mem_seed)
    ws_bytes = int(cast("int", mem_wl.metadata["working_set_bytes"]))
    mem_wl.metadata["workload_class"] = classify_memory_workload(ws_bytes, cache)
    mem_wl.metadata["cache_source"] = cache.get("source")
    mem_wl.metadata["llc_bytes"] = cache.get("llc_bytes")
    mem_wl.metadata["llc_unverified_reason"] = _memory_llc_unverified_reason(cache)
    q_wl = build_quantum_ref_rt(config.quantum_qubits, config.quantum_layers, q_seed)

    workloads: dict[str, JSONValue] = {}
    for wl, wl_seed in ((cpu_wl, cpu_seed), (mem_wl, mem_seed), (q_wl, q_seed)):
        workloads[wl.name] = _measure_workload_aa(
            wl,
            warmup=config.warmup,
            repetitions=config.repetitions,
            workload_seed=wl_seed,
        )

    return {
        "schema": NOISE_JOB_SCHEMA,
        "job_id": f"job-{config.job_index:02d}",
        "job_index": config.job_index,
        "root_seed": config.root_seed,
        "job_seed": job_seed,
        "warmup": config.warmup,
        "repetitions": config.repetitions,
        "environment": env,
        "wall_clock": capture_wall_clock_info(),
        "cpu_cache": cache,
        "workloads": workloads,
    }


def _validate_positive_finite(values: Sequence[float], label: str) -> list[float]:
    if not values:
        raise ValueError(f"{label} no puede estar vacío")
    out = [float(v) for v in values]
    for v in out:
        if not math.isfinite(v) or v <= 0.0:
            raise ValueError(f"{label} contiene valores no finitos o <= 0: {v!r}")
    return out


def _sample_std(values: Sequence[float]) -> float:
    n = len(values)
    if n < 2:
        raise ValueError("se necesitan al menos 2 muestras para desviación estándar muestral")
    mean = math.fsum(values) / n
    ss = math.fsum((v - mean) * (v - mean) for v in values)
    return math.sqrt(ss / (n - 1))


def _cv_stats(values: Sequence[float]) -> dict[str, float | None]:
    vals = _validate_positive_finite(values, "cv_samples")
    if len(vals) < 2:
        raise ValueError("se necesitan al menos 2 muestras para CV")
    ordered = sorted(vals)
    mean = math.fsum(ordered) / len(ordered)
    std = _sample_std(ordered)
    med = percentile(ordered, 0.5)
    iqr = percentile(ordered, 0.75) - percentile(ordered, 0.25)
    return {
        "mean": mean,
        "std": std,
        "median": med,
        "iqr": iqr,
        "cv": std / mean if mean > 0.0 else None,
        "cv_robust": iqr / (ROBUST_IQR_FACTOR * med) if med > 0.0 else None,
    }


def decompose_variance(
    groups: Sequence[Sequence[float]],
    *,
    scale: Literal["log", "linear"] = "log",
) -> VarianceDecomposition:
    """ANOVA de efectos aleatorios de un factor e ``ICC(1,1)`` sin pseudorreplicación."""
    if not groups:
        raise ValueError("groups no puede estar vacío")
    if len(groups) < 2:
        raise ValueError("se necesitan al menos 2 jobs independientes para descomponer varianza")

    cleaned: list[list[float]] = []
    for idx, g in enumerate(groups):
        vals = _validate_positive_finite(g, f"job[{idx}]")
        if len(vals) < 2:
            raise ValueError(f"job[{idx}] incompleto: requiere >= 2 muestras, tiene {len(vals)}")
        cleaned.append([math.log(v) for v in vals] if scale == "log" else vals)

    j_count = len(cleaned)
    ns = [len(g) for g in cleaned]
    total_n = sum(ns)
    sum_n_sq = sum(n * n for n in ns)
    n0 = (total_n - sum_n_sq / total_n) / (j_count - 1)

    group_means = [math.fsum(g) / len(g) for g in cleaned]
    grand_mean = math.fsum(math.fsum(g) for g in cleaned) / total_n

    ss_between = math.fsum(
        len(g) * (gm - grand_mean) ** 2 for g, gm in zip(cleaned, group_means, strict=True)
    )
    ss_within = math.fsum(
        (v - gm) ** 2 for g, gm in zip(cleaned, group_means, strict=True) for v in g
    )
    ms_between = ss_between / (j_count - 1)
    ms_within = ss_within / (total_n - j_count)
    sigma_intra_sq = ms_within
    sigma_inter_sq = max(0.0, (ms_between - ms_within) / n0)
    total_var = sigma_inter_sq + sigma_intra_sq
    icc: float | None = sigma_inter_sq / total_var if total_var > 0.0 else None

    return VarianceDecomposition(
        n_jobs=j_count,
        total_samples=total_n,
        effective_n0=n0,
        grand_mean=grand_mean,
        ms_between=ms_between,
        ms_within=ms_within,
        sigma_inter_sq=sigma_inter_sq,
        sigma_intra_sq=sigma_intra_sq,
        icc_1_1=icc,
        scale=scale,
    )


def wilson_ci_95(successes: int, total: int) -> tuple[float, float] | None:
    """Intervalo de confianza de Wilson al 95 % para ensayos Bernoulli independientes."""
    if total < 1 or successes < 0 or successes > total:
        return None
    p = successes / total
    z2 = _Z_95 * _Z_95
    denom = 1.0 + z2 / total
    center = (p + z2 / (2.0 * total)) / denom
    half = _Z_95 * math.sqrt((p * (1.0 - p) + z2 / (4.0 * total)) / total) / denom
    return max(0.0, center - half), min(1.0, center + half)


def _inter_job_cv(groups: Sequence[Sequence[float]]) -> float | None:
    medians = [percentile(sorted(g), 0.5) for g in groups]
    stats = _cv_stats(medians)
    return stats["cv"]


def cluster_bootstrap_variability(
    groups: Sequence[Sequence[float]],
    *,
    resamples: int = DEFAULT_CLUSTER_RESAMPLES,
    seed: int = 0,
) -> dict[str, JSONValue]:
    """Bootstrap por clústeres remuestreando **jobs completos** (evita pseudorreplicación)."""
    if len(groups) < 2:
        raise ValueError("bootstrap por clústeres requiere >= 2 jobs independientes")
    base = decompose_variance(groups, scale="log")
    rng = random.Random(derive_seed(seed, "cluster_bootstrap"))  # noqa: S311 - reproducible

    iccs: list[float] = []
    inter_cvs: list[float] = []
    sigma_inters: list[float] = []
    sigma_intras: list[float] = []
    j_count = len(groups)
    for _ in range(resamples):
        picked = [groups[rng.randrange(j_count)] for _ in range(j_count)]
        vd = decompose_variance(picked, scale="log")
        if vd.icc_1_1 is not None:
            iccs.append(vd.icc_1_1)
        cv_val = _inter_job_cv(picked)
        if cv_val is not None:
            inter_cvs.append(cv_val)
        sigma_inters.append(math.sqrt(vd.sigma_inter_sq))
        sigma_intras.append(math.sqrt(vd.sigma_intra_sq))

    def _ci(vals: list[float]) -> list[JSONValue] | None:
        if not vals:
            return None
        ordered = sorted(vals)
        return [percentile(ordered, 0.025), percentile(ordered, 0.975)]

    return {
        "resamples": resamples,
        "cluster_count": j_count,
        "icc_1_1_ci95": _ci(iccs),
        "inter_job_cv_ci95": _ci(inter_cvs),
        "sigma_inter_log_ci95": _ci(sigma_inters),
        "sigma_intra_log_ci95": _ci(sigma_intras),
        "base_icc_1_1": base.icc_1_1,
    }


def _not_estimable(reason: str) -> dict[str, JSONValue]:
    return {"status": "not_estimable", "reason": reason}


def _validate_expected_checksum(
    workload_name: str,
    checksum: str,
    meta: Mapping[str, JSONValue],
    ctx: str,
) -> None:
    if workload_name == "cpu_scalar_mix":
        expected = meta.get("expected_checksum")
        if not _HEX64_RE.fullmatch(checksum) or checksum != expected:
            raise ValueError(
                f"{ctx}: checksum {checksum!r} no coincide con expected_checksum {expected!r}"
            )
        return
    try:
        parsed = float(checksum)
    except ValueError as exc:
        raise ValueError(f"{ctx}: checksum no numérico {checksum!r}") from exc
    if not math.isfinite(parsed):
        raise ValueError(f"{ctx}: checksum no finito {checksum!r}")
    if workload_name == "mem_stream_triad":
        expected_sum = float(cast("float | int", meta["expected_sum"]))
        tol = max(1e-9, abs(expected_sum) * 1e-11)
        if abs(parsed - expected_sum) > tol:
            raise ValueError(
                f"{ctx}: checksum {checksum!r} fuera de tolerancia ({tol:.3e}) "
                f"frente a expected_sum {expected_sum:.12e}"
            )
        return
    if abs(parsed - 1.0) >= _QUANTUM_RETURN_TOL:
        raise ValueError(
            f"{ctx}: checksum cuántico {checksum!r} fuera de tolerancia "
            f"({_QUANTUM_RETURN_TOL:.1e}) respecto a 1.0"
        )


def _validate_arm_sample(
    arm: object,
    ctx: str,
    *,
    workload_name: str,
    meta: Mapping[str, JSONValue],
    require_timing: bool = True,
) -> tuple[float, float]:
    if not isinstance(arm, Mapping):
        raise ValueError(f"{ctx}: brazo ausente o inválido")
    arm_map = cast("Mapping[str, Any]", arm)
    if arm_map.get("check_ok") is not True:
        raise ValueError(f"{ctx}: check_ok debe ser True; recibido {arm_map.get('check_ok')!r}")
    checksum = arm_map.get("checksum")
    if not isinstance(checksum, str) or not checksum.strip() or checksum in _INVALID_CHECKSUMS:
        raise ValueError(f"{ctx}: checksum ausente o inválido ({checksum!r})")
    _validate_expected_checksum(workload_name, checksum.strip(), meta, ctx)
    if not require_timing:
        return 0.0, 0.0
    wall = arm_map.get("wall_s")
    if not isinstance(wall, int | float) or isinstance(wall, bool):
        raise ValueError(f"{ctx}: wall_s inválido {wall!r}")
    wall_f = float(wall)
    if not math.isfinite(wall_f) or wall_f <= 0.0:
        raise ValueError(f"{ctx}: wall_s debe ser finito y > 0; recibido {wall!r}")
    cpu = arm_map.get("cpu_s")
    if not isinstance(cpu, int | float) or isinstance(cpu, bool):
        raise ValueError(f"{ctx}: cpu_s ausente o inválido {cpu!r}")
    cpu_f = float(cpu)
    if not math.isfinite(cpu_f) or cpu_f < 0.0:
        raise ValueError(f"{ctx}: cpu_s debe ser finito y >= 0; recibido {cpu!r}")
    return wall_f, cpu_f


def _validate_warmup_samples(
    workload_block: Mapping[str, JSONValue],
    workload_name: str,
    job_id: str,
    *,
    meta: Mapping[str, JSONValue],
    expected_warmup: int,
) -> list[list[float]]:
    warm = workload_block.get("warmup_samples")
    if warm is None:
        if expected_warmup > 0:
            raise ValueError(
                f"{job_id}/{workload_name}: warmup_samples ausente; se esperaban {expected_warmup}"
            )
        return []
    if not isinstance(warm, list):
        raise ValueError(f"{job_id}/{workload_name}: warmup_samples debe ser una lista")
    if len(warm) != expected_warmup:
        raise ValueError(
            f"{job_id}/{workload_name}: len(warmup_samples)={len(warm)} "
            f"no coincide con warmup declarado ({expected_warmup})"
        )
    chron_pairs: list[list[float]] = []
    for idx, item in enumerate(warm):
        if not isinstance(item, Mapping):
            raise ValueError(f"{job_id}/{workload_name}: warmup_samples[{idx}] mal formado")
        wa, _ = _validate_arm_sample(
            item.get("arm_a"),
            f"{job_id}/{workload_name}/warmup {idx}/arm_a",
            workload_name=workload_name,
            meta=meta,
            require_timing=True,
        )
        wb, _ = _validate_arm_sample(
            item.get("arm_b"),
            f"{job_id}/{workload_name}/warmup {idx}/arm_b",
            workload_name=workload_name,
            meta=meta,
            require_timing=True,
        )
        order = item.get("order_in_pair", "AB")
        if order not in ("AB", "BA"):
            raise ValueError(f"{job_id}/{workload_name}/warmup {idx}: order_in_pair inválido")
        chron_pairs.append([wa, wb] if order == "AB" else [wb, wa])
    return chron_pairs


def _extract_pairs(  # noqa: PLR0913 - validación de integridad R07 con parámetros explícitos
    workload_block: Mapping[str, JSONValue],
    workload_name: str,
    job_id: str,
    *,
    meta: Mapping[str, JSONValue],
    expected_warmup: int,
    expected_reps: int,
) -> tuple[
    list[float],
    list[float],
    list[float],
    list[float],
    list[int],
    list[PairOrderLabel],
    list[list[float]],
]:
    warm_chron = _validate_warmup_samples(
        workload_block, workload_name, job_id, meta=meta, expected_warmup=expected_warmup
    )
    raw_pairs = workload_block.get("paired_samples")
    if not isinstance(raw_pairs, list) or len(raw_pairs) < 2:
        raise ValueError(f"{job_id}/{workload_name}: paired_samples ausente o < 2 pares")
    if len(raw_pairs) != expected_reps:
        raise ValueError(
            f"{job_id}/{workload_name}: len(paired_samples)={len(raw_pairs)} "
            f"no coincide con repetitions declarado ({expected_reps})"
        )

    indices: list[int] = []
    orders: list[PairOrderLabel] = []
    arm_a_wall: list[float] = []
    arm_b_wall: list[float] = []
    arm_a_cpu: list[float] = []
    arm_b_cpu: list[float] = []
    for item in raw_pairs:
        if not isinstance(item, Mapping):
            raise ValueError(f"{job_id}/{workload_name}: par mal formado")
        p_idx = item.get("pair_index")
        order = item.get("order_in_pair")
        if isinstance(p_idx, bool) or not isinstance(p_idx, int) or p_idx < 0:
            raise ValueError(f"{job_id}/{workload_name}: pair_index inválido {p_idx!r}")
        if order not in ("AB", "BA"):
            raise ValueError(f"{job_id}/{workload_name}: order_in_pair inválido {order!r}")
        wa, ca = _validate_arm_sample(
            item.get("arm_a"),
            f"{job_id}/{workload_name}/par {p_idx}/arm_a",
            workload_name=workload_name,
            meta=meta,
        )
        wb, cb = _validate_arm_sample(
            item.get("arm_b"),
            f"{job_id}/{workload_name}/par {p_idx}/arm_b",
            workload_name=workload_name,
            meta=meta,
        )
        indices.append(p_idx)
        orders.append(order)
        arm_a_wall.append(wa)
        arm_b_wall.append(wb)
        arm_a_cpu.append(ca)
        arm_b_cpu.append(cb)

    if len(set(indices)) != len(indices) or sorted(indices) != list(range(len(indices))):
        raise ValueError(f"{job_id}/{workload_name}: pair_index duplicado o con huecos")

    order_map = sorted(range(len(indices)), key=lambda pos: indices[pos])
    return (
        [arm_a_wall[p] for p in order_map],
        [arm_b_wall[p] for p in order_map],
        [arm_a_cpu[p] for p in order_map],
        [arm_b_cpu[p] for p in order_map],
        [indices[p] for p in order_map],
        [orders[p] for p in order_map],
        warm_chron,
    )


def _min_attainable_sign_flip_p(n_nonzero: int, method: str, perms_used: int) -> float:
    if n_nonzero <= 0:
        return 1.0
    exact_min = min_attainable_paired_p(n_nonzero)
    if method == "paired_sign_flip_mc" and perms_used > 0:
        return max(exact_min, 1.0 / (1 + perms_used))
    return exact_min


def _summarize_in_job_calibration(
    min_ps: Sequence[float],
    p_vals: Sequence[float],
    *,
    alpha: float,
    label: str,
) -> dict[str, JSONValue]:
    j_count = len(p_vals)
    capable = [i for i, mp in enumerate(min_ps) if mp < alpha]
    min_p_overall = min(min_ps) if min_ps else 1.0
    if not capable:
        return {
            "status": "not_estimable",
            "computable": True,
            "can_reject_at_alpha": False,
            "min_attainable_p": min_p_overall,
            "capable_jobs": 0,
            "rejections": 0,
            "total": 0,
            "total_jobs": j_count,
            "fpr": None,
            "wilson_ci95": None,
            "note": (
                f"{label}: p-valor mínimo alcanzable ({min_p_overall:.4g}) >= alpha={alpha}; "
                "ningún job puede rechazar H0 por resolución discreta."
            ),
        }
    rejects = sum(1 for i in capable if p_vals[i] < alpha)
    ci = wilson_ci_95(rejects, len(capable))
    return {
        "status": "estimable",
        "computable": True,
        "can_reject_at_alpha": True,
        "min_attainable_p": min_p_overall,
        "capable_jobs": len(capable),
        "rejections": rejects,
        "total": len(capable),
        "total_jobs": j_count,
        "fpr": rejects / len(capable),
        "wilson_ci95": None if ci is None else [ci[0], ci[1]],
        "note": None,
    }


def _evaluate_mwu_partitions(
    paired_jobs: Sequence[tuple[list[float], list[float]]],
    *,
    alpha: float,
    partitions: int,
    seed: int,
) -> dict[str, JSONValue]:
    j_count = len(paired_jobs)
    half = j_count // 2
    computable = half >= 2
    mwu_min_p = (2.0 / math.comb(2 * half, half)) if half >= 1 else 1.0
    can_reject = computable and mwu_min_p < alpha
    if not can_reject:
        reason = (
            f"Insuficientes jobs independientes (n_jobs={j_count} < 4; >= 2 por brazo) "
            "para particiones independientes Mann-Whitney U."
            if not computable
            else (
                f"Resolución discreta insuficiente: con h={half} jobs/brazo (J={j_count}), "
                f"p_min = 2/C({2 * half},{half}) = {mwu_min_p:.4g} >= alpha={alpha}; "
                "FPR=0 sería un artefacto matemático."
            )
        )
        return {
            "status": "not_estimable",
            "computable": computable,
            "can_reject_at_alpha": False,
            "min_attainable_p": mwu_min_p,
            "partitions_evaluated": 0,
            "jobs_per_arm": half,
            "rejections": 0,
            "empirical_fpr": None,
            "wilson_ci95": None,
            "note": reason,
        }
    job_medians = [percentile(sorted(a + b), 0.5) for a, b in paired_jobs]
    rng = random.Random(derive_seed(seed, "aa_partitions"))  # noqa: S311 - reproducible
    indep_rejects = 0
    for _ in range(partitions):
        order = list(range(j_count))
        rng.shuffle(order)
        g1 = [job_medians[i] for i in order[:half]]
        g2 = [job_medians[i] for i in order[half : 2 * half]]
        if mann_whitney_u(g1, g2).p_value < alpha:
            indep_rejects += 1
    return {
        "status": "estimable",
        "computable": True,
        "can_reject_at_alpha": True,
        "min_attainable_p": mwu_min_p,
        "partitions_evaluated": partitions,
        "jobs_per_arm": half,
        "rejections": indep_rejects,
        "empirical_fpr": indep_rejects / partitions,
        "wilson_ci95": None,
        "note": (
            "Particiones solapadas de los mismos J jobs: no son ensayos Bernoulli "
            "independientes; no se aplica intervalo de Wilson."
        ),
    }


def analyze_aa_calibration(  # noqa: PLR0913 - API explícita con resultados precalculados
    paired_jobs: Sequence[tuple[list[float], list[float]]],
    *,
    alpha: float = DEFAULT_ALPHA,
    partitions: int = 100,
    seed: int = 0,
    sign_flip_permutations: int = 2_000,
    precomputed_results: Sequence[tuple[Any, Any]] | None = None,
) -> dict[str, JSONValue]:
    """Calibración A/A con verificación de estimabilidad discreta y semillas unificadas (#17)."""
    j_count = len(paired_jobs)
    if j_count < 2:
        raise ValueError("calibración A/A requiere >= 2 jobs independientes")
    if precomputed_results is not None and len(precomputed_results) != j_count:
        raise ValueError("precomputed_results debe tener la misma longitud que paired_jobs")

    sf_min_ps: list[float] = []
    sf_ps: list[float] = []
    wx_min_ps: list[float] = []
    wx_ps: list[float] = []
    for idx, (arm_a, arm_b) in enumerate(paired_jobs):
        if precomputed_results is not None:
            sf, wx = precomputed_results[idx]
        else:
            sf = paired_sign_flip_test(
                arm_a,
                arm_b,
                log_scale=True,
                permutations=sign_flip_permutations,
                seed=derive_seed(seed, "aa_job", idx),
            )
            wx = wilcoxon_signed_rank(arm_a, arm_b, log_scale=True)
        sf_min_ps.append(_min_attainable_sign_flip_p(sf.n_nonzero, sf.method, sf.permutations_used))
        sf_ps.append(sf.p_value)
        wx_min_ps.append(min_attainable_paired_p(wx.n_nonzero))
        wx_ps.append(wx.p_value)

    return {
        "n_independent_jobs": j_count,
        "alpha": alpha,
        "in_job_paired_sign_flip": _summarize_in_job_calibration(
            sf_min_ps, sf_ps, alpha=alpha, label="paired_sign_flip_test"
        ),
        "in_job_wilcoxon_sensitivity": _summarize_in_job_calibration(
            wx_min_ps, wx_ps, alpha=alpha, label="wilcoxon_signed_rank"
        ),
        "job_level_independent_partitions": _evaluate_mwu_partitions(
            paired_jobs, alpha=alpha, partitions=partitions, seed=seed
        ),
    }


def _ols_slope(xs: Sequence[float], ys: Sequence[float]) -> float | None:
    n = len(xs)
    if n < 2:
        return None
    mx = math.fsum(xs) / n
    my = math.fsum(ys) / n
    sxx = math.fsum((x - mx) ** 2 for x in xs)
    if sxx <= 0.0:
        return None
    return math.fsum((x - mx) * (y - my) for x, y in zip(xs, ys, strict=True)) / sxx


def _lag1_autocorr(values: Sequence[float]) -> float | None:
    if len(values) < 3:
        return None
    mean = math.fsum(values) / len(values)
    denom = math.fsum((v - mean) ** 2 for v in values)
    if denom <= 0.0:
        return None
    num = math.fsum((a - mean) * (b - mean) for a, b in pairwise(values))
    return num / denom


def _median_or_none(vals: Sequence[float]) -> float | None:
    return percentile(sorted(vals), 0.5) if vals else None


def _iqr_or_none(vals: Sequence[float]) -> float | None:
    if len(vals) < 2:
        return None
    s = sorted(vals)
    return percentile(s, 0.75) - percentile(s, 0.25)


def _compute_warmup_diagnostics(
    warm_jobs: Sequence[Sequence[Sequence[float]]],
    steady_meds: Sequence[float],
) -> dict[str, JSONValue]:
    by_idx: dict[int, list[float]] = {}
    first_ratios: list[float] = []
    last_ratios: list[float] = []
    for w_pairs, s_med in zip(warm_jobs, steady_meds, strict=True):
        if not w_pairs or s_med <= 0.0:
            continue
        ratios = [(0.5 * (p[0] + p[1])) / s_med for p in w_pairs]
        for idx, r in enumerate(ratios):
            by_idx.setdefault(idx, []).append(r)
        first_ratios.append(ratios[0])
        last_ratios.append(ratios[-1])
    if not by_idx:
        return _not_estimable("sin warmup_samples registrados (warmup=0)")
    return {
        "status": "estimable",
        "n_warmup_pairs": len(by_idx),
        "by_warmup_index": {str(k): _median_or_none(v) for k, v in sorted(by_idx.items())},
        "first_to_steady_ratio": _median_or_none(first_ratios),
        "last_to_steady_ratio": _median_or_none(last_ratios),
    }


def _compute_intra_job_diagnostics(
    paired_jobs: Sequence[tuple[list[float], list[float]]],
    order_lists: Sequence[Sequence[PairOrderLabel]],
    warm_jobs: Sequence[Sequence[Sequence[float]]],
    vd_log: VarianceDecomposition,
    paired_summary: Mapping[str, JSONValue],
) -> dict[str, JSONValue]:
    drifts: list[float] = []
    ac1_chron: list[float] = []
    ac1_pair: list[float] = []
    sec_vs_first: list[float] = []
    ab_logs: list[float] = []
    ba_logs: list[float] = []
    steady_meds: list[float] = []

    for (arm_a, arm_b), orders in zip(paired_jobs, order_lists, strict=True):
        chron: list[float] = []
        pair_means: list[float] = []
        for a, b, ord_lbl in zip(arm_a, arm_b, orders, strict=True):
            first, second = (a, b) if ord_lbl == "AB" else (b, a)
            chron.extend([math.log(first), math.log(second)])
            pair_means.append(0.5 * (math.log(first) + math.log(second)))
            sec_vs_first.append(math.log(second / first))
            lr = math.log(b / a)
            (ab_logs if ord_lbl == "AB" else ba_logs).append(lr)
        steady_meds.append(percentile(sorted(arm_a + arm_b), 0.5))
        xs = [i / max(1, len(chron) - 1) for i in range(len(chron))]
        slope = _ols_slope(xs, chron)
        if slope is not None:
            drifts.append(slope)
        ac_c = _lag1_autocorr(chron)
        if ac_c is not None:
            ac1_chron.append(ac_c)
        ac_p = _lag1_autocorr(pair_means)
        if ac_p is not None:
            ac1_pair.append(ac_p)

    med_drift = _median_or_none(drifts)
    med_s2f = _median_or_none(sec_vs_first)
    unblocked_var = vd_log.sigma_intra_sq
    paired_var: float | None = (
        float(cast("float", paired_summary["sigma_paired_log"])) ** 2
        if paired_summary.get("status") == "estimable"
        else None
    )
    red_ratio = (
        (paired_var / unblocked_var) if paired_var is not None and unblocked_var > 0.0 else None
    )
    total_orders = len(ab_logs) + len(ba_logs)
    return {
        "scope": "descriptive_diagnostics",
        "warmup_convergence": _compute_warmup_diagnostics(warm_jobs, steady_meds),
        "temporal_drift": {
            "median_log_drift_per_job": med_drift,
            "median_rel_drift_per_job": None if med_drift is None else math.expm1(med_drift),
            "iqr_log_drift_per_job": _iqr_or_none(drifts),
        },
        "lag1_autocorrelation": {
            "chronological_median": _median_or_none(ac1_chron),
            "chronological_iqr": _iqr_or_none(ac1_chron),
            "pair_mean_median": _median_or_none(ac1_pair),
            "pair_mean_iqr": _iqr_or_none(ac1_pair),
        },
        "order_and_carryover": {
            "ab_pairs": len(ab_logs),
            "ba_pairs": len(ba_logs),
            "ab_fraction": len(ab_logs) / total_orders if total_orders > 0 else None,
            "mean_second_vs_first_log": (
                math.fsum(sec_vs_first) / len(sec_vs_first) if sec_vs_first else None
            ),
            "median_second_vs_first_rel": None if med_s2f is None else math.expm1(med_s2f),
            "ab_mean_log_ratio": math.fsum(ab_logs) / len(ab_logs) if ab_logs else None,
            "ba_mean_log_ratio": math.fsum(ba_logs) / len(ba_logs) if ba_logs else None,
        },
        "pairing_variance_reduction": {
            "unblocked_intra_var_log": unblocked_var,
            "paired_residual_var_log": paired_var,
            "variance_reduction_ratio": red_ratio,
            "variance_fraction_eliminated": None if red_ratio is None else 1.0 - red_ratio,
        },
    }


def _summarize_paired_contrasts(
    paired_jobs: Sequence[tuple[list[float], list[float]]],
) -> tuple[list[float], dict[str, JSONValue]]:
    """Calcula la dispersión residual de los contrastes ``d_i = ln(arm_b_i / arm_a_i)``."""
    diffs = [
        math.log(b / a) for arm_a, arm_b in paired_jobs for a, b in zip(arm_a, arm_b, strict=True)
    ]
    n = len(diffs)
    if n < 2:
        return diffs, _not_estimable("se requieren al menos 2 contrastes pareados")
    mean_d = math.fsum(diffs) / n
    sd_d = _sample_std(diffs)
    rms_d = math.sqrt(math.fsum(d * d for d in diffs) / n)
    ordered = sorted(diffs)
    iqr_d = percentile(ordered, 0.75) - percentile(ordered, 0.25)
    inv_sqrt2 = 1.0 / math.sqrt(2.0)
    sigma_sd = sd_d * inv_sqrt2
    sigma_rms = rms_d * inv_sqrt2
    sigma_rob = (iqr_d / ROBUST_IQR_FACTOR) * inv_sqrt2
    kurt: float | None = None
    if n >= 4 and sd_d > 0.0:
        m4 = math.fsum(((d - mean_d) / sd_d) ** 4 for d in diffs) / n
        kurt = m4 - 3.0
    return diffs, {
        "status": "estimable",
        "n_pairs_total": n,
        "mean_log_ratio": mean_d,
        "sd_log_ratio": sd_d,
        "rms_log_ratio": rms_d,
        "sigma_paired_sd_log": sigma_sd,
        "sigma_paired_rms_log": sigma_rms,
        "sigma_paired_log": max(sigma_sd, sigma_rms),
        "sigma_paired_robust_log": sigma_rob,
        "excess_kurtosis": kurt,
        "heavy_tail_warning": kurt is not None and kurt > 1.0,
        "definition_note": (
            "sigma_paired_log = max(SD(d_i), RMS(d_i)) / sqrt(2) con d_i = ln(arm_b_i / arm_a_i). "
            "SD centrada mide dispersión pura; RMS sin centrar absorbe sesgo residual A/B bajo "
            "A/A; usar remuestreo empírico cuando excess_kurtosis > 1."
        ),
    }


def _mc_ci_list(successes: int, total: int) -> list[JSONValue] | None:
    ci = wilson_ci_95(successes, total)
    return None if ci is None else [ci[0], ci[1]]


def _build_power_point(
    eff: float,
    sig_rejects: int,
    eff_hits: int,
    both_hits: int,
    trials: int,
) -> dict[str, JSONValue]:
    p_sig = sig_rejects / trials
    p_eff = eff_hits / trials
    p_both = both_hits / trials
    both_ci = wilson_ci_95(both_hits, trials)
    two_ci: list[JSONValue] | None = None if both_ci is None else [both_ci[0] ** 2, both_ci[1] ** 2]
    return {
        "effect": eff,
        "power": p_sig,
        "mc_ci95": _mc_ci_list(sig_rejects, trials),
        "prob_min_effect": p_eff,
        "prob_min_effect_mc_ci95": _mc_ci_list(eff_hits, trials),
        "prob_run_accept": p_both,
        "prob_run_accept_mc_ci95": _mc_ci_list(both_hits, trials),
        "prob_two_independent_runs": p_both * p_both,
        "prob_two_independent_runs_mc_ci95": two_ci,
    }


def _mde_mc_summary(
    points: Sequence[Mapping[str, Any]],
    target_power: float,
    val_key: str,
    ci_key: str,
) -> dict[str, JSONValue]:
    point: float | None = None
    opt: float | None = None
    cons: float | None = None
    for pt in points:
        eff = float(pt["effect"])
        if eff <= 0.0:
            continue
        if point is None and float(pt[val_key]) >= target_power:
            point = eff
        ci = pt.get(ci_key)
        if isinstance(ci, list):
            ci_vals = cast("list[float]", ci)
            if len(ci_vals) == 2:
                if opt is None and float(ci_vals[1]) >= target_power:
                    opt = eff
                if cons is None and float(ci_vals[0]) >= target_power:
                    cons = eff
    return {
        "point": point,
        "mc_optimistic": opt,
        "mc_conservative": cons,
        "mc_step_uncertain": opt != cons,
    }


def _relative_median_effect(base: Sequence[float], cand: Sequence[float]) -> float:
    b_med = percentile(sorted(base), 0.5)
    c_med = percentile(sorted(cand), 0.5)
    return (c_med - b_med) / abs(b_med) if b_med > 0.0 else 0.0


def _sample_job_median(
    rng: random.Random,
    *,
    shift: float,
    sigma_inter_log: float,
    sigma_intra_log: float,
    reps_per_job: int,
) -> float:
    u_job = rng.gauss(0.0, sigma_inter_log) if sigma_inter_log > 0.0 else 0.0
    if sigma_intra_log == 0.0:
        return math.exp(shift + u_job)
    vals = sorted(rng.gauss(0.0, sigma_intra_log) for _ in range(reps_per_job))
    mid = reps_per_job // 2
    if reps_per_job % 2 == 1:
        return math.exp(shift + u_job + vals[mid])
    return 0.5 * (math.exp(shift + u_job + vals[mid - 1]) + math.exp(shift + u_job + vals[mid]))


def _pack_mde_uncertainty(
    curve_json: Sequence[Mapping[str, Any]], target_power: float
) -> dict[str, JSONValue]:
    return {
        "power": _mde_mc_summary(curve_json, target_power, "power", "mc_ci95"),
        "single_run_decision": _mde_mc_summary(
            curve_json, target_power, "prob_run_accept", "prob_run_accept_mc_ci95"
        ),
        "two_independent_runs_decision": _mde_mc_summary(
            curve_json,
            target_power,
            "prob_two_independent_runs",
            "prob_two_independent_runs_mc_ci95",
        ),
    }


def _simulate_independent_power(
    rng: random.Random,
    *,
    cfg: PowerAnalysisConfig,
    sigma_inter_log: float,
    sigma_intra_log: float,
    asymptotic_eff_job_sd_log: float,
) -> tuple[dict[str, JSONValue], dict[str, JSONValue], dict[str, JSONValue]]:
    indep_curves: dict[str, JSONValue] = {}
    indep_mde_by_j: dict[str, JSONValue] = {}
    indep_unc_by_j: dict[str, JSONValue] = {}
    use_direct = cfg.independent_method == "direct_median_mc"
    for j_arm in cfg.independent_j_grid:
        curve_json: list[dict[str, Any]] = []
        for eff in cfg.effect_grid:
            shift = math.log1p(eff)
            sig_rej = eff_hits = both_hits = 0
            for _ in range(cfg.trials):
                if use_direct:
                    b_jobs = [
                        _sample_job_median(
                            rng,
                            shift=0.0,
                            sigma_inter_log=sigma_inter_log,
                            sigma_intra_log=sigma_intra_log,
                            reps_per_job=cfg.reps_per_job,
                        )
                        for _ in range(j_arm)
                    ]
                    c_jobs = [
                        _sample_job_median(
                            rng,
                            shift=shift,
                            sigma_inter_log=sigma_inter_log,
                            sigma_intra_log=sigma_intra_log,
                            reps_per_job=cfg.reps_per_job,
                        )
                        for _ in range(j_arm)
                    ]
                else:
                    b_jobs = [
                        math.exp(rng.gauss(0.0, asymptotic_eff_job_sd_log)) for _ in range(j_arm)
                    ]
                    c_jobs = [
                        math.exp(shift + rng.gauss(0.0, asymptotic_eff_job_sd_log))
                        for _ in range(j_arm)
                    ]
                is_sig = mann_whitney_u(b_jobs, c_jobs).p_value < cfg.alpha
                meets_eff = abs(_relative_median_effect(b_jobs, c_jobs)) >= cfg.min_effect
                sig_rej += int(is_sig)
                eff_hits += int(meets_eff)
                both_hits += int(is_sig and meets_eff)
            curve_json.append(_build_power_point(eff, sig_rej, eff_hits, both_hits, cfg.trials))
        indep_curves[str(j_arm)] = cast("list[JSONValue]", curve_json)
        unc = _pack_mde_uncertainty(curve_json, cfg.target_power)
        indep_mde_by_j[str(j_arm)] = cast("Mapping[str, JSONValue]", unc["power"])["point"]
        indep_unc_by_j[str(j_arm)] = unc
    return indep_curves, indep_mde_by_j, indep_unc_by_j


def _simulate_paired_power(
    cfg: PowerAnalysisConfig,
    paired_arm_sigma_log: float,
) -> tuple[dict[str, JSONValue], dict[str, JSONValue], dict[str, JSONValue], int | None]:
    rng = random.Random(derive_seed(cfg.seed, "power_paired"))  # noqa: S311 - reproducible
    paired_curves: dict[str, JSONValue] = {}
    paired_mde_by_k: dict[str, JSONValue] = {}
    paired_unc_by_k: dict[str, JSONValue] = {}
    min_k_for_5pct: int | None = None
    for k_pairs in cfg.paired_k_grid:
        curve_json: list[dict[str, Any]] = []
        for eff in cfg.effect_grid:
            shift = math.log1p(eff)
            sig_rej = eff_hits = both_hits = 0
            for trial in range(cfg.trials):
                b_vals = [math.exp(rng.gauss(0.0, paired_arm_sigma_log)) for _ in range(k_pairs)]
                c_vals = [
                    math.exp(shift + rng.gauss(0.0, paired_arm_sigma_log)) for _ in range(k_pairs)
                ]
                res = paired_sign_flip_test(
                    b_vals,
                    c_vals,
                    log_scale=True,
                    permutations=cfg.sign_flip_permutations,
                    seed=derive_seed(cfg.seed, "pw_p", k_pairs, f"{eff:.6f}", trial),
                )
                hl_log = hodges_lehmann(
                    [math.log(c / b) for b, c in zip(b_vals, c_vals, strict=True)]
                )
                is_sig = res.p_value < cfg.alpha
                meets_eff = abs(math.expm1(hl_log)) >= cfg.min_effect
                sig_rej += int(is_sig)
                eff_hits += int(meets_eff)
                both_hits += int(is_sig and meets_eff)
            pt = _build_power_point(eff, sig_rej, eff_hits, both_hits, cfg.trials)
            curve_json.append(pt)
            if eff == 0.05 and float(cast("float", pt["power"])) >= cfg.target_power:
                min_k_for_5pct = k_pairs if min_k_for_5pct is None else min_k_for_5pct
        paired_curves[str(k_pairs)] = cast("list[JSONValue]", curve_json)
        unc = _pack_mde_uncertainty(curve_json, cfg.target_power)
        paired_mde_by_k[str(k_pairs)] = cast("Mapping[str, JSONValue]", unc["power"])["point"]
        paired_unc_by_k[str(k_pairs)] = unc
    return paired_curves, paired_mde_by_k, paired_unc_by_k, min_k_for_5pct


def _empirical_paired_sensitivity(
    cfg: PowerAnalysisConfig,
    paired_log_ratios: Sequence[float] | None,
) -> dict[str, JSONValue]:
    if paired_log_ratios is None or len(paired_log_ratios) < 10:
        return _not_estimable("se requieren >= 10 contrastes pareados para sensibilidad empírica")
    mean_d = math.fsum(paired_log_ratios) / len(paired_log_ratios)
    centered = [d - mean_d for d in paired_log_ratios]
    if all(d == 0.0 for d in centered):
        return _not_estimable("residuos pareados nulos")
    rng = random.Random(derive_seed(cfg.seed, "power_empirical_paired"))  # noqa: S311
    trials = min(cfg.trials, 300)
    curves: dict[str, JSONValue] = {}
    for k_pairs in cfg.paired_k_grid:
        pts: list[JSONValue] = []
        for eff in (0.0, 0.05, 0.10):
            shift = math.log1p(eff)
            rejects = 0
            for t in range(trials):
                res_d = [
                    (-1.0 if rng.getrandbits(1) else 1.0) * centered[rng.randrange(len(centered))]
                    for _ in range(k_pairs)
                ]
                res = paired_sign_flip_test(
                    [1.0] * k_pairs,
                    [math.exp(shift + d) for d in res_d],
                    log_scale=True,
                    permutations=cfg.sign_flip_permutations,
                    seed=derive_seed(cfg.seed, "pw_emp", k_pairs, f"{eff:.6f}", t),
                )
                if res.p_value < cfg.alpha:
                    rejects += 1
            pts.append(
                {
                    "effect": eff,
                    "power": rejects / trials,
                    "mc_ci95": _mc_ci_list(rejects, trials),
                }
            )
        curves[str(k_pairs)] = pts
    return {"status": "estimable", "trials": trials, "curves_by_k": curves}


def estimate_power_and_mde(
    *,
    sigma_inter_log: float,
    sigma_intra_log: float,
    sigma_paired_log: float | None = None,
    paired_log_ratios: Sequence[float] | None = None,
    config: PowerAnalysisConfig | None = None,
) -> dict[str, JSONValue]:
    """Curvas de potencia y MDE separando diseño **emparejado** (``K``) e **independiente**
    (``J``), e incluyendo regla compuesta de ``METHODOLOGY.md`` e incertidumbre Monte Carlo.
    """
    cfg = PowerAnalysisConfig() if config is None else config
    if not math.isfinite(sigma_inter_log) or not math.isfinite(sigma_intra_log):
        raise ValueError("las desviaciones estándar deben ser finitas")
    if sigma_inter_log < 0.0 or sigma_intra_log < 0.0:
        raise ValueError("las desviaciones estándar no pueden ser negativas")
    if sigma_paired_log is not None and (
        not math.isfinite(sigma_paired_log) or sigma_paired_log < 0.0
    ):
        raise ValueError("sigma_paired_log debe ser finito y >= 0")

    paired_source = (
        "empirical_paired_contrasts"
        if sigma_paired_log is not None
        else "fallback_unblocked_sigma_intra_log"
    )
    eff_paired_sigma = sigma_intra_log if sigma_paired_log is None else sigma_paired_log
    if sigma_inter_log == 0.0 and sigma_intra_log == 0.0 and eff_paired_sigma == 0.0:
        return {
            "status": "not_estimable",
            "reason": (
                "varianza nula (sigma_inter_log == 0 y sigma_intra_log == 0): "
                "potencia/MDE no identificable"
            ),
            "reps_per_job": cfg.reps_per_job,
            "independent_method": cfg.independent_method,
            "paired_sigma_source": paired_source,
        }

    paired_curves, paired_mde_by_k, paired_unc_by_k, min_k_for_5pct = _simulate_paired_power(
        cfg, eff_paired_sigma
    )
    rng = random.Random(derive_seed(cfg.seed, "power_mde"))  # noqa: S311 - reproducible
    asymptotic_eff_job_sd_log = math.sqrt(
        sigma_inter_log**2 + (math.pi / 2.0) * (sigma_intra_log**2) / cfg.reps_per_job
    )
    indep_curves, indep_mde_by_j, indep_unc_by_j = _simulate_independent_power(
        rng,
        cfg=cfg,
        sigma_inter_log=sigma_inter_log,
        sigma_intra_log=sigma_intra_log,
        asymptotic_eff_job_sd_log=asymptotic_eff_job_sd_log,
    )
    emp_sens = _empirical_paired_sensitivity(cfg, paired_log_ratios)
    mde_verdict_by_k: dict[str, JSONValue] = {
        k: cast("Mapping[str, Mapping[str, JSONValue]]", unc)["single_run_decision"]["point"]
        for k, unc in paired_unc_by_k.items()
    }

    assumptions: list[JSONValue] = [
        "Modelo generador log-normal en ln(wall_s) con repeticiones intra-job independientes.",
        "La potencia pareada se simula desde sigma_paired_log (sin término de bloque cancelado).",
        "direct_median_mc simula la mediana muestral de reps_per_job repeticiones por job.",
        "El factor π/2 en asymptotic_eff_job_sd_log / asymptotic_normal_approx corresponde a la "
        "aproximación asintótica de la varianza de la mediana bajo normalidad logarítmica.",
        "mc_ci95 refleja únicamente incertidumbre Monte Carlo (no la incertidumbre muestral de "
        "sigma_inter_log, sigma_intra_log ni sigma_paired_log).",
        "prob_run_accept = P(p < alpha y |efecto_rel| >= min_effect); "
        "prob_two_independent_runs = prob_run_accept**2 asume corrección funcional satisfecha.",
    ]
    if sigma_paired_log is None:
        assumptions.append(
            "ADVERTENCIA: sigma_paired_log no proporcionada; fallback a sigma_intra_log del "
            "ANOVA no bloqueado (puede sobrestimar ruido si hay deriva intra-job)."
        )

    return {
        "status": "estimable",
        "alpha": cfg.alpha,
        "target_power": cfg.target_power,
        "min_effect": cfg.min_effect,
        "trials": cfg.trials,
        "sign_flip_permutations": cfg.sign_flip_permutations,
        "reps_per_job": cfg.reps_per_job,
        "reps_unit": "single_arm_repetitions_per_job (R = K pares por brazo; A/A total = 2*K)",
        "independent_method": cfg.independent_method,
        "asymptotic_eff_job_sd_log": asymptotic_eff_job_sd_log,
        "sigma_inter_log": sigma_inter_log,
        "sigma_intra_log": sigma_intra_log,
        "sigma_paired_log": eff_paired_sigma,
        "paired_sigma_source": paired_source,
        "assumptions": assumptions,
        "paired_design": {
            "unit": "pair_within_job (K)",
            "test": "paired_sign_flip_test",
            "sigma_paired_log": eff_paired_sigma,
            "sigma_source": paired_source,
            "curves_by_k": paired_curves,
            "mde_by_k": paired_mde_by_k,
            "mde_uncertainty_by_k": paired_unc_by_k,
            "min_k_for_5pct": min_k_for_5pct,
            "min_k_for_5pct_note": (
                "Solo significación (p < alpha); el veredicto exige además |efecto| >= min_effect: "
                "usar mde_verdict_by_k para fijar repetitions."
            ),
            "mde_verdict_by_k": mde_verdict_by_k,
            "empirical_residual_sensitivity": emp_sens,
        },
        "independent_design": {
            "unit": "independent_job_median (J_per_arm)",
            "test": "mann_whitney_u",
            "method": cfg.independent_method,
            "reps_per_job": cfg.reps_per_job,
            "curves_by_j_per_arm": indep_curves,
            "mde_by_j_per_arm": indep_mde_by_j,
            "mde_uncertainty_by_j_per_arm": indep_unc_by_j,
        },
    }


def _normalize_architecture(raw: object) -> str | None:
    if not isinstance(raw, str):
        return None
    return _ARCH_ALIASES.get(raw.strip().lower())


def _architecture_of(job: Mapping[str, JSONValue], job_id: str) -> str:
    env = job.get("environment")
    os_arch: str | None = None
    ci_arch: str | None = None
    if isinstance(env, Mapping):
        os_blk = env.get("os")
        if isinstance(os_blk, Mapping):
            os_arch = _normalize_architecture(os_blk.get("machine"))
        ci_blk = env.get("ci")
        if isinstance(ci_blk, Mapping):
            ci_arch = _normalize_architecture(ci_blk.get("RUNNER_ARCH"))
    if os_arch is not None and ci_arch is not None and os_arch != ci_arch:
        raise ValueError(
            f"{job_id}: discrepancia de arquitectura en environment "
            f"(os.machine={os_arch!r}, ci.RUNNER_ARCH={ci_arch!r})"
        )
    arch = os_arch or ci_arch
    if arch is None:
        raise ValueError(f"{job_id}: arquitectura ausente o no reconocida en environment")
    return arch


def _extract_env_submapping(job: Mapping[str, JSONValue], key: str) -> Mapping[str, Any] | None:
    env = job.get("environment")
    if not isinstance(env, Mapping):
        return None
    sub = env.get(key)
    return cast("Mapping[str, Any]", sub) if isinstance(sub, Mapping) else None


def _clean_nonempty_str(value: object) -> str | None:
    return value.strip() if isinstance(value, str) and value.strip() else None


def _extract_ci_field(job: Mapping[str, JSONValue], key: str) -> str | None:
    ci_blk = _extract_env_submapping(job, "ci")
    return None if ci_blk is None else _clean_nonempty_str(ci_blk.get(key))


def _extract_github_run_id(job: Mapping[str, JSONValue]) -> str | None:
    return _extract_ci_field(job, "GITHUB_RUN_ID")


def _extract_image_pair(job: Mapping[str, JSONValue]) -> tuple[str | None, str | None]:
    ci_blk = _extract_env_submapping(job, "ci")
    run_blk = _extract_env_submapping(job, "runner")
    img_os = _clean_nonempty_str(ci_blk.get("ImageOS")) if ci_blk else None
    img_ver = _clean_nonempty_str(ci_blk.get("ImageVersion")) if ci_blk else None
    if img_os is None and run_blk:
        img_os = _clean_nonempty_str(run_blk.get("image_os"))
    if img_ver is None and run_blk:
        img_ver = _clean_nonempty_str(run_blk.get("image_version"))
    return img_os, img_ver


def _image_label(img_os: str | None, img_ver: str | None) -> str:
    return f"{img_os or 'unknown'} ({img_ver or 'unknown'})"


def _extract_git_sha(job: Mapping[str, JSONValue], job_id: str) -> str | None:
    git_blk = _extract_env_submapping(job, "git")
    ci_blk = _extract_env_submapping(job, "ci")
    git_sha = _clean_nonempty_str(git_blk.get("sha")) if git_blk else None
    ci_sha = _clean_nonempty_str(ci_blk.get("GITHUB_SHA")) if ci_blk else None
    if git_sha is not None and ci_sha is not None and git_sha != ci_sha:
        raise ValueError(
            f"{job_id}: discrepancia de SHA entre environment.git.sha ({git_sha!r}) "
            f"y ci.GITHUB_SHA ({ci_sha!r})"
        )
    return git_sha or ci_sha


def _validate_job_seeds(
    job: Mapping[str, JSONValue],
    job_id: str,
    *,
    expected_root_seed: int | None,
    ref_root_seed: int | None,
) -> tuple[int, int]:
    job_idx = job.get("job_index")
    if isinstance(job_idx, bool) or not isinstance(job_idx, int) or job_idx < 0:
        raise ValueError(f"{job_id}: job_index debe ser entero >= 0; recibido {job_idx!r}")
    r_seed = job.get("root_seed")
    if isinstance(r_seed, bool) or not isinstance(r_seed, int) or not 0 <= r_seed < (1 << 64):
        raise ValueError(f"{job_id}: root_seed inválido ({r_seed!r})")
    if expected_root_seed is not None and r_seed != expected_root_seed:
        raise ValueError(
            f"{job_id}: root_seed={r_seed} no coincide con esperado ({expected_root_seed})"
        )
    if ref_root_seed is not None and r_seed != ref_root_seed:
        raise ValueError(
            f"{job_id}: root_seed incompatible ({r_seed} != {ref_root_seed}); "
            "no mezclar campañas con semillas raíz distintas"
        )
    expected_js = derive_seed(r_seed, "r07", "job", job_idx)
    j_seed = job.get("job_seed")
    if isinstance(j_seed, bool) or not isinstance(j_seed, int) or j_seed != expected_js:
        raise ValueError(
            f"{job_id}: job_seed inválido ({j_seed!r}); se esperaba {expected_js} "
            f"para root_seed={r_seed}, job_index={job_idx}"
        )
    return job_idx, r_seed


def _check_provenance_value(  # noqa: PLR0913 - validación explícita de procedencia
    label: str,
    val: str | None,
    seen: set[str | None],
    job_id: str,
    *,
    expected: str | None = None,
    allow_multi: bool = False,
) -> None:
    if expected is not None and val != expected:
        raise ValueError(f"{job_id}: {label}={val!r} no coincide con esperado ({expected!r})")
    if seen and val not in seen and not allow_multi:
        raise ValueError(
            f"{job_id}: {label} incompatible ({val!r} frente a {sorted(str(x) for x in seen)}); "
            "no mezclar ejecuciones o entornos distintos"
        )
    seen.add(val)


def _capture_window_utc(jobs: Sequence[Mapping[str, JSONValue]]) -> dict[str, JSONValue]:
    stamps: list[str] = []
    for job in jobs:
        env = job.get("environment")
        if isinstance(env, Mapping):
            ts = _clean_nonempty_str(cast("Mapping[str, Any]", env).get("captured_at"))
            if ts is not None:
                stamps.append(ts)
    if not stamps:
        return {"start": None, "end": None, "recorded_jobs": 0, "total_jobs": len(jobs)}
    stamps.sort()
    return {
        "start": stamps[0],
        "end": stamps[-1],
        "recorded_jobs": len(stamps),
        "total_jobs": len(jobs),
    }


def _resolve_expected_indices(
    expected_jobs: object, expected_job_indices: Sequence[object] | None
) -> list[int] | None:
    if expected_job_indices is not None:
        cleaned: list[int] = []
        for idx in expected_job_indices:
            if isinstance(idx, bool) or not isinstance(idx, int) or idx < 0:
                raise ValueError(f"expected_job_indices contiene valor inválido: {idx!r}")
            cleaned.append(idx)
        if not cleaned or len(set(cleaned)) != len(cleaned):
            raise ValueError("expected_job_indices debe ser no vacío y sin duplicados")
        if expected_jobs is not None and expected_jobs != len(cleaned):
            raise ValueError(
                f"expected_jobs ({expected_jobs}) != len(expected_job_indices) ({len(cleaned)})"
            )
        return sorted(cleaned)
    if expected_jobs is None:
        return None
    if isinstance(expected_jobs, bool) or not isinstance(expected_jobs, int) or expected_jobs < 1:
        raise ValueError(f"expected_jobs debe ser entero >= 1; recibido {expected_jobs!r}")
    return list(range(expected_jobs))


def _evaluate_completeness(
    expected_indices: list[int] | None,
    received_indices: Sequence[int],
    *,
    measure_result: str | None,
    allow_incomplete: bool,
) -> dict[str, JSONValue]:
    if expected_indices is None:
        failed_meas = measure_result is not None and measure_result != "success"
        status = "incomplete_diagnostic" if failed_meas else "unspecified"
        valid: bool | None = False if failed_meas else None
        if failed_meas and not allow_incomplete:
            raise ValueError(f"campaña fallida: measure_result={measure_result!r}")
        return {
            "expected_jobs": None,
            "received_jobs": len(received_indices),
            "missing_job_indices": [],
            "extra_job_indices": [],
            "completeness_status": status,
            "scientific_campaign_valid": valid,
        }
    exp_set = set(expected_indices)
    rec_set = set(received_indices)
    missing = sorted(exp_set - rec_set)
    extra = sorted(rec_set - exp_set)
    meas_ok = measure_result is None or measure_result == "success"
    is_complete = not missing and not extra and len(received_indices) == len(exp_set) and meas_ok
    if not is_complete and not allow_incomplete:
        raise ValueError(
            f"campaña incompleta o con discrepancias: recibidos={len(received_indices)}/"
            f"{len(exp_set)}, missing={missing}, extra={extra}, measure_result={measure_result!r}"
        )
    return {
        "expected_jobs": len(exp_set),
        "received_jobs": len(received_indices),
        "missing_job_indices": cast("list[JSONValue]", missing),
        "extra_job_indices": cast("list[JSONValue]", extra),
        "completeness_status": "complete" if is_complete else "incomplete_diagnostic",
        "scientific_campaign_valid": is_complete,
    }


def _validate_job_protocol(
    job: Mapping[str, JSONValue],
    job_id: str,
    ref_warmup: int | None,
    ref_reps: int | None,
    ref_job_id: str,
) -> tuple[int, int]:
    warmup = job.get("warmup")
    if isinstance(warmup, bool) or not isinstance(warmup, int) or warmup < 0:
        raise ValueError(f"{job_id}: warmup debe ser entero >= 0; recibido {warmup!r}")
    reps = job.get("repetitions")
    if isinstance(reps, bool) or not isinstance(reps, int) or reps < 2:
        raise ValueError(f"{job_id}: repetitions debe ser entero >= 2; recibido {reps!r}")
    if ref_warmup is not None and warmup != ref_warmup:
        raise ValueError(
            f"{job_id}: warmup incompatible ({warmup}); se esperaba {ref_warmup} "
            f"(definido por {ref_job_id!r}); no mezclar configuraciones Smoke y Campaign"
        )
    if ref_reps is not None and reps != ref_reps:
        raise ValueError(
            f"{job_id}: repetitions incompatible (K={reps}); se esperaba K={ref_reps} "
            f"(definido por {ref_job_id!r}); no mezclar configuraciones Smoke y Campaign"
        )
    return warmup, reps


def _build_provenance_summary(  # noqa: PLR0913 - agregación explícita de procedencia
    jobs: Sequence[Mapping[str, JSONValue]],
    comp: Mapping[str, JSONValue],
    *,
    measure_result: str | None,
    ref_root_seed: int | None,
    seen_runs: set[str | None],
    seen_attempts: set[str | None],
    seen_shas: set[str | None],
    seen_images: set[str],
) -> dict[str, JSONValue]:
    return {
        **comp,
        "measure_result": measure_result,
        "root_seed": ref_root_seed,
        "github_run_ids": cast("list[JSONValue]", sorted(x for x in seen_runs if x is not None)),
        "github_run_attempts": cast(
            "list[JSONValue]", sorted(x for x in seen_attempts if x is not None)
        ),
        "git_shas": cast("list[JSONValue]", sorted(x for x in seen_shas if x is not None)),
        "image_versions": cast("list[JSONValue]", sorted(seen_images)),
        "capture_window_utc": _capture_window_utc(jobs),
    }


def _record_job_index(  # noqa: PLR0913 - protección de unicidad de índices
    run_id: str | None,
    job_idx: int,
    job_id: str,
    *,
    exp_indices: list[int] | None,
    seen_run_idx: dict[tuple[str, int], str],
    seen_plain_idx: dict[int, str],
) -> None:
    if run_id is not None:
        key = (run_id, job_idx)
        if key in seen_run_idx:
            raise ValueError(
                f"combinación duplicada (GITHUB_RUN_ID={key[0]!r}, job_index={key[1]}) "
                f"entre {seen_run_idx[key]!r} y {job_id!r} "
                "(protección contra pseudorreplicación)"
            )
        seen_run_idx[key] = job_id
    elif exp_indices is not None and job_idx in seen_plain_idx:
        raise ValueError(
            f"job_index duplicado ({job_idx}) entre {seen_plain_idx[job_idx]!r} y {job_id!r}"
        )
    seen_plain_idx[job_idx] = job_id


def _validate_campaign_jobs(  # noqa: PLR0913 - validación integral de campaña R07
    jobs: Sequence[Mapping[str, JSONValue]],
    *,
    expected_jobs: int | None = None,
    expected_job_indices: Sequence[int] | None = None,
    expected_run_id: str | None = None,
    expected_run_attempt: str | None = None,
    expected_git_sha: str | None = None,
    expected_root_seed: int | None = None,
    measure_result: str | None = None,
    allow_incomplete: bool = False,
    allow_multi_run: bool = False,
) -> tuple[str, int, int, dict[str, JSONValue]]:
    if not jobs:
        raise ValueError("no se recibieron jobs para analizar")
    exp_indices = _resolve_expected_indices(expected_jobs, expected_job_indices)

    seen_ids: set[tuple[str | None, str]] = set()
    seen_run_idx: dict[tuple[str, int], str] = {}
    seen_plain_idx: dict[int, str] = {}
    seen_runs: set[str | None] = set()
    seen_attempts: set[str | None] = set()
    seen_shas: set[str | None] = set()
    seen_images: set[str] = set()
    received_indices: list[int] = []
    ref_arch: str | None = None
    ref_warmup: int | None = None
    ref_reps: int | None = None
    ref_root_seed: int | None = None
    ref_job_id: str = ""

    for job in jobs:
        raw_id = job.get("job_id")
        if not isinstance(raw_id, str) or not raw_id.strip():
            raise ValueError("cada job debe tener un job_id no vacío")
        job_id = raw_id.strip()
        run_id = _extract_github_run_id(job)
        identity = (run_id if allow_multi_run else None, job_id)
        if identity in seen_ids:
            raise ValueError(
                f"job_id duplicado detectado ({job_id!r}): las repeticiones anidadas no pueden "
                "pasarse como jobs independientes (protección contra pseudorreplicación)"
            )
        seen_ids.add(identity)

        job_idx, r_seed = _validate_job_seeds(
            job, job_id, expected_root_seed=expected_root_seed, ref_root_seed=ref_root_seed
        )
        img_os, img_ver = _extract_image_pair(job)
        _check_provenance_value(
            "GITHUB_RUN_ID",
            run_id,
            seen_runs,
            job_id,
            expected=expected_run_id,
            allow_multi=allow_multi_run,
        )
        _check_provenance_value(
            "GITHUB_RUN_ATTEMPT",
            _extract_ci_field(job, "GITHUB_RUN_ATTEMPT"),
            seen_attempts,
            job_id,
            expected=expected_run_attempt,
            # «Re-run failed jobs» conserva los artefactos de intentos previos del mismo run.
            allow_multi=True,
        )
        _check_provenance_value(
            "git.sha", _extract_git_sha(job, job_id), seen_shas, job_id, expected=expected_git_sha
        )
        if img_os is not None or img_ver is not None:
            seen_images.add(_image_label(img_os, img_ver))
        _record_job_index(
            run_id,
            job_idx,
            job_id,
            exp_indices=exp_indices,
            seen_run_idx=seen_run_idx,
            seen_plain_idx=seen_plain_idx,
        )
        received_indices.append(job_idx)

        arch = _architecture_of(job, job_id)
        _cpu_model_of(job, job_id)
        warmup, reps = _validate_job_protocol(job, job_id, ref_warmup, ref_reps, ref_job_id)
        if ref_arch is None:
            ref_arch, ref_warmup, ref_reps = arch, warmup, reps
            ref_root_seed, ref_job_id = r_seed, job_id
        elif arch != ref_arch:
            raise ValueError(
                f"{job_id}: arquitectura incompatible {arch!r}; se esperaba {ref_arch!r} "
                f"(definida por {ref_job_id!r}); no mezclar x86_64 y ARM64"
            )

    comp = _evaluate_completeness(
        exp_indices,
        received_indices,
        measure_result=measure_result,
        allow_incomplete=allow_incomplete,
    )
    provenance = _build_provenance_summary(
        jobs,
        comp,
        measure_result=measure_result,
        ref_root_seed=ref_root_seed,
        seen_runs=seen_runs,
        seen_attempts=seen_attempts,
        seen_shas=seen_shas,
        seen_images=seen_images,
    )
    return cast("str", ref_arch), cast("int", ref_warmup), cast("int", ref_reps), provenance


def _validate_expected_metadata(
    meta: Mapping[str, JSONValue],
    workload_name: str,
    params: Mapping[str, int],
    job_id: str,
) -> None:
    if workload_name == "cpu_scalar_mix":
        exp_cs = meta.get("expected_checksum")
        if not isinstance(exp_cs, str) or not _HEX64_RE.fullmatch(exp_cs):
            raise ValueError(
                f"{job_id}/{workload_name}: metadata.expected_checksum ausente o inválido "
                f"({exp_cs!r}; esperado formato 0x + 16 dígitos hex)"
            )
        return
    if workload_name == "mem_stream_triad":
        exp_sum = meta.get("expected_sum")
        if (
            isinstance(exp_sum, bool)
            or not isinstance(exp_sum, int | float)
            or not math.isfinite(float(exp_sum))
        ):
            raise ValueError(
                f"{job_id}/{workload_name}: metadata.expected_sum ausente o no finito ({exp_sum!r})"
            )
        return
    zero_key = meta.get("zero_key")
    expected_zero = "0" * params["num_qubits"]
    if zero_key != expected_zero:
        raise ValueError(
            f"{job_id}/{workload_name}: metadata.zero_key inválido ({zero_key!r}; "
            f"se esperaba {expected_zero!r})"
        )
    if meta.get("engine") != "reference":
        raise ValueError(
            f"{job_id}/{workload_name}: metadata.engine obligatorio y debe ser 'reference'; "
            f"recibido {meta.get('engine')!r}"
        )
    if meta.get("precision") != "complex128":
        raise ValueError(
            f"{job_id}/{workload_name}: metadata.precision obligatorio y debe ser 'complex128'; "
            f"recibido {meta.get('precision')!r}"
        )


def _validate_workload_metadata(
    wl_block: Mapping[str, JSONValue],
    workload_name: str,
    job_id: str,
    ref_params: Mapping[str, int] | None,
    *,
    cpu_cache: object = None,
) -> tuple[str, dict[str, int], Mapping[str, JSONValue]]:
    meta = wl_block.get("metadata")
    if not isinstance(meta, Mapping):
        raise ValueError(f"{job_id}/{workload_name}: metadata ausente o inválida")
    wl_class = meta.get("workload_class")
    if not isinstance(wl_class, str) or not wl_class.strip():
        raise ValueError(f"{job_id}/{workload_name}: metadata.workload_class ausente o inválido")
    wl_class = wl_class.strip()
    if workload_name == "mem_stream_triad" and wl_class not in _VALID_MEMORY_CLASSES:
        raise ValueError(f"{job_id}/{workload_name}: metadata.workload_class inválido {wl_class!r}")

    params: dict[str, int] = {}
    for field in _WORKLOAD_REQUIRED_PARAMS[workload_name]:
        val = meta.get(field)
        if isinstance(val, bool) or not isinstance(val, int) or val < 1:
            raise ValueError(
                f"{job_id}/{workload_name}: metadata.{field} debe ser entero >= 1; recibido {val!r}"
            )
        params[field] = val
        if ref_params is not None and val != ref_params[field]:
            raise ValueError(
                f"{job_id}/{workload_name}: parámetro incompatible metadata.{field}={val!r}; "
                f"se esperaba {ref_params[field]!r}"
            )
    if workload_name == "mem_stream_triad":
        if not isinstance(cpu_cache, Mapping):
            raise ValueError(
                f"{job_id}/{workload_name}: cpu_cache ausente o inválido para verificar "
                "workload_class"
            )
        cache_map = cast("Mapping[str, JSONValue]", cpu_cache)
        expected_cls = classify_memory_workload(params["working_set_bytes"], cache_map)
        if wl_class != expected_cls:
            reason = _memory_llc_unverified_reason(cache_map)
            detail = f"; motivo={reason}" if reason is not None else ""
            raise ValueError(
                f"{job_id}/{workload_name}: metadata.workload_class={wl_class!r} incoherente "
                f"con cpu_cache (source={cache_map.get('source')!r}, "
                f"llc_bytes={cache_map.get('llc_bytes')!r}, "
                f"working_set_bytes={params['working_set_bytes']}): "
                f"se esperaba {expected_cls!r}{detail}"
            )
    _validate_expected_metadata(meta, workload_name, params, job_id)
    return wl_class, params, meta


def _summarize_cpu_time(cpu_samples_s: Sequence[float]) -> dict[str, JSONValue]:
    if not cpu_samples_s:
        return _not_estimable("sin muestras de cpu_s")
    ordered = sorted(float(v) for v in cpu_samples_s)
    med = percentile(ordered, 0.5)
    iqr = percentile(ordered, 0.75) - percentile(ordered, 0.25)
    zero_count = sum(1 for v in ordered if v == 0.0)
    unique_vals = sorted({round(v, 9) for v in ordered})
    steps = [b - a for a, b in pairwise(unique_vals) if b - a > 1e-9]
    min_step = min(steps) if steps else None

    inferred_quant_s: float | None = None
    if (
        min_step is not None
        and min_step >= 0.005
        and all(abs(v / min_step - round(v / min_step)) * min_step <= 1e-4 for v in unique_vals)
    ):
        inferred_quant_s = min_step

    warnings: list[JSONValue] = [
        "wall_s (time.perf_counter_ns()) es la métrica principal; cpu_s es auxiliar descriptiva."
    ]
    if zero_count > 0:
        warnings.append(
            f"{zero_count}/{len(ordered)} muestras con cpu_s == 0.0: resolución del reloj "
            "insuficiente frente a la duración de la carga."
        )
    if inferred_quant_s is not None:
        warnings.append(
            f"Paso mínimo discreto observado en cpu_s de ~{inferred_quant_s * 1e3:.1f} ms "
            "(cuantización inferida como hipótesis; puede ser un múltiplo de la resolución real "
            "del reloj y no se generaliza a otras plataformas)."
        )
    if med > 0.0 and min_step is not None and (min_step / med) >= 0.10:
        warnings.append(
            f"Paso mínimo observado ({min_step * 1e3:.1f} ms) >= 10 % de la mediana de cpu_s "
            f"({med * 1e3:.1f} ms)."
        )

    return {
        "primary_metric": "wall_s",
        "wall_clock_source": "time.perf_counter_ns()",
        "cpu_clock_source": "os.times() (user + system)",
        "clock_resolution_verified": False,
        "clock_resolution_s": None,
        "resolution_note": (
            "observed_min_step_s es el paso mínimo discreto observado entre muestras y puede ser "
            "un múltiplo de la resolución real del reloj del SO; no demuestra un tick exacto."
        ),
        "n_samples": len(ordered),
        "min_s": ordered[0],
        "median_s": med,
        "max_s": ordered[-1],
        "iqr_s": iqr,
        "zero_count": zero_count,
        "zero_fraction": zero_count / len(ordered),
        "distinct_values_count": len(unique_vals),
        "observed_min_step_s": min_step,
        "inferred_quantization_step_s": inferred_quant_s,
        "warnings": warnings,
    }


def _cpu_model_of(job: Mapping[str, JSONValue], job_id: str) -> str:
    env = job.get("environment")
    model: object = None
    if isinstance(env, Mapping):
        cpu = env.get("cpu")
        if isinstance(cpu, Mapping):
            model = cpu.get("model")
    if not isinstance(model, str) or not model.strip():
        raise ValueError(
            f"{job_id}: environment.cpu.model ausente, vacío o solo espacios ({model!r})"
        )
    return model.strip()


def _stratify_by_cpu_model(
    by_cpu: Mapping[str, Sequence[Sequence[float]]],
    classes_by_cpu: Mapping[str, set[str]],
) -> dict[str, JSONValue]:
    stratified: dict[str, JSONValue] = {}
    for model, model_groups in sorted(by_cpu.items()):
        model_meds = [percentile(sorted(g), 0.5) for g in model_groups]
        wl_classes: list[JSONValue] = [*sorted(classes_by_cpu[model])]
        is_homo = len(wl_classes) == 1
        entry: dict[str, JSONValue] = {
            "n_jobs": len(model_groups),
            "workload_classes": wl_classes,
            "is_homogeneous_workload_class": is_homo,
            "median_of_medians_s": percentile(sorted(model_meds), 0.5),
            "inter_job_cv": _cv_stats(model_meds)["cv"] if len(model_meds) >= 2 else None,
        }
        if not is_homo:
            entry["note"] = (
                "Descriptivo únicamente: mezcla distintas workload_class dentro del mismo "
                "cpu.model; consultar 'strata' para inferencia compatible."
            )
        stratified[model] = entry
    return stratified


def _stratify_by_workload_class(
    by_class: Mapping[str, Sequence[Sequence[float]]],
    cpus_by_class: Mapping[str, set[str]],
) -> dict[str, JSONValue]:
    stratified: dict[str, JSONValue] = {}
    for wl_class, class_groups in sorted(by_class.items()):
        class_meds = [percentile(sorted(g), 0.5) for g in class_groups]
        cpu_models: list[JSONValue] = [*sorted(cpus_by_class[wl_class])]
        is_homo = len(cpu_models) == 1
        entry: dict[str, JSONValue] = {
            "n_jobs": len(class_groups),
            "cpu_models": cpu_models,
            "is_homogeneous_cpu_model": is_homo,
            "median_of_medians_s": percentile(sorted(class_meds), 0.5),
            "inter_job_cv": _cv_stats(class_meds)["cv"] if len(class_meds) >= 2 else None,
        }
        if not is_homo:
            entry["note"] = (
                "Descriptivo únicamente: mezcla distintos cpu.model dentro de la misma "
                "workload_class; consultar 'strata' para inferencia compatible."
            )
        stratified[wl_class] = entry
    return stratified


def _build_group_inference(  # noqa: PLR0913 - parámetros internos de agregación R07
    groups: Sequence[Sequence[float]],
    paired_jobs: Sequence[tuple[list[float], list[float]]],
    *,
    order_lists: Sequence[Sequence[PairOrderLabel]],
    warm_jobs: Sequence[Sequence[Sequence[float]]],
    precomputed_aa: Sequence[tuple[Any, Any]],
    stratum_key: str,
    reps_per_job: int,
    root_seed: int,
    cluster_resamples: int,
    power_trials: int,
    power_sign_flip_permutations: int,
    run_power_analysis: bool,
) -> dict[str, JSONValue]:
    if len(groups) < 2:
        reason = (
            f"estrato {stratum_key!r} con n_jobs={len(groups)} (< 2): "
            "se requieren al menos 2 jobs independientes para inferencia."
        )
        na = _not_estimable(reason)
        return {
            "inference_status": "not_estimable",
            "inference_reason": reason,
            "variance_log": na,
            "variance_linear": na,
            "paired_contrast_summary": na,
            "intra_job_diagnostics": na,
            "cluster_bootstrap_95": na,
            "aa_calibration": na,
            "power_mde": na,
        }
    vd_log = decompose_variance(groups, scale="log")
    vd_lin = decompose_variance(groups, scale="linear")
    paired_diffs, paired_summary = _summarize_paired_contrasts(paired_jobs)
    diagnostics = _compute_intra_job_diagnostics(
        paired_jobs, order_lists, warm_jobs, vd_log, paired_summary
    )
    sigma_paired_val: float | None = (
        float(cast("float", paired_summary["sigma_paired_log"]))
        if paired_summary.get("status") == "estimable"
        else None
    )
    boot = cluster_bootstrap_variability(
        groups,
        resamples=cluster_resamples,
        seed=derive_seed(root_seed, "boot", stratum_key),
    )
    aa_cal = analyze_aa_calibration(
        paired_jobs,
        seed=derive_seed(root_seed, "aa", stratum_key),
        precomputed_results=precomputed_aa,
    )
    if run_power_analysis:
        power: dict[str, JSONValue] = estimate_power_and_mde(
            sigma_inter_log=math.sqrt(vd_log.sigma_inter_sq),
            sigma_intra_log=math.sqrt(vd_log.sigma_intra_sq),
            sigma_paired_log=sigma_paired_val,
            paired_log_ratios=paired_diffs,
            config=PowerAnalysisConfig(
                seed=derive_seed(root_seed, "power", stratum_key),
                trials=power_trials,
                sign_flip_permutations=power_sign_flip_permutations,
                reps_per_job=reps_per_job,
            ),
        )
    else:
        power = _not_estimable(
            "análisis de potencia desactivado por configuración (run_power_analysis=False)"
        )
    return {
        "inference_status": "estimable",
        "inference_reason": None,
        "variance_log": vd_log.to_dict(),
        "variance_linear": vd_lin.to_dict(),
        "paired_contrast_summary": paired_summary,
        "intra_job_diagnostics": diagnostics,
        "cluster_bootstrap_95": boot,
        "aa_calibration": aa_cal,
        "power_mde": power,
    }


def _descriptive_block(
    groups: Sequence[Sequence[float]],
    intra_cvs: Sequence[float],
    intra_rob_cvs: Sequence[float],
    job_medians: Sequence[float],
) -> dict[str, JSONValue]:
    inter_stats = _cv_stats(job_medians) if len(job_medians) >= 2 else None
    return {
        "n_jobs": len(groups),
        "intra_job_cv_median": percentile(sorted(intra_cvs), 0.5) if intra_cvs else None,
        "intra_job_cv_iqr": (
            percentile(sorted(intra_cvs), 0.75) - percentile(sorted(intra_cvs), 0.25)
            if len(intra_cvs) >= 2
            else None
        ),
        "intra_job_cv_robust_median": (
            percentile(sorted(intra_rob_cvs), 0.5) if intra_rob_cvs else None
        ),
        "inter_job_median_s": inter_stats["median"] if inter_stats is not None else job_medians[0],
        "inter_job_iqr_s": inter_stats["iqr"] if inter_stats is not None else None,
        "inter_job_cv": inter_stats["cv"] if inter_stats is not None else None,
        "inter_job_cv_robust": inter_stats["cv_robust"] if inter_stats is not None else None,
    }


def _sample_adequacy(n_jobs: int, *, inference_status: str, label: str) -> dict[str, JSONValue]:
    comp_est = inference_status == "estimable"
    meets_10 = n_jobs >= R07_MIN_INDEPENDENT_JOBS
    if not comp_est:
        level = "not_estimable"
        note = f"{label}: no estimable computacionalmente (n_jobs={n_jobs})."
    elif meets_10:
        level = "meets_min_10_jobs"
        note = (
            f"{label}: n_jobs={n_jobs} alcanza el umbral de referencia de >= 10 jobs "
            "del alcance de Issue #17 (no implica por sí solo el cierre de R07)."
        )
    else:
        level = "exploratory"
        note = (
            f"{label}: evidencia exploratoria (n_jobs={n_jobs} < 10); estimable "
            "computacionalmente pero insuficiente frente al umbral de >= 10 jobs de Issue #17."
        )
    return {
        "n_jobs": n_jobs,
        "min_jobs_reference": R07_MIN_INDEPENDENT_JOBS,
        "computationally_estimable": comp_est,
        "meets_min_10_jobs": meets_10,
        "evidence_level": level,
        "note": note,
    }


def _stratum_key(cpu_model: str, wl_class: str, image: str, *, split_images: bool) -> str:
    """Clave del estrato; añade la imagen del runner solo cuando la campaña mezcla varias."""
    base = f"{cpu_model} | {wl_class}"
    return f"{base} | {image}" if split_images else base


def _finalize_strata(  # noqa: PLR0913 - agregación interna de estratos R07
    strata_raw: Mapping[tuple[str, str, str], Mapping[str, Any]],
    workload_name: str,
    *,
    expected_reps: int,
    root_seed: int,
    cluster_resamples: int,
    power_trials: int,
    power_sign_flip_permutations: int,
    run_power_analysis: bool,
) -> dict[str, JSONValue]:
    strata_out: dict[str, JSONValue] = {}
    split_images = len({image for _, _, image in strata_raw}) > 1
    for (cpu_model, wl_class, image), bkt in sorted(strata_raw.items()):
        s_key = _stratum_key(cpu_model, wl_class, image, split_images=split_images)
        rep_counts = {len(a) for a, _ in bkt["paired_jobs"]}
        if len(rep_counts) != 1 or next(iter(rep_counts)) != expected_reps:
            raise ValueError(
                f"{workload_name}:{s_key}: K inconsistente entre jobs ({sorted(rep_counts)}); "
                f"se esperaba {expected_reps}"
            )
        reps_arm = expected_reps
        s_desc = _descriptive_block(
            bkt["groups"], bkt["intra_cvs"], bkt["intra_rob_cvs"], bkt["job_medians"]
        )
        s_inf = _build_group_inference(
            bkt["groups"],
            bkt["paired_jobs"],
            order_lists=bkt["order_lists"],
            warm_jobs=bkt["warm_jobs"],
            precomputed_aa=bkt["precomputed_aa"],
            stratum_key=f"{workload_name}:{s_key}",
            reps_per_job=reps_arm,
            root_seed=root_seed,
            cluster_resamples=cluster_resamples,
            power_trials=power_trials,
            power_sign_flip_permutations=power_sign_flip_permutations,
            run_power_analysis=run_power_analysis,
        )
        adequacy = _sample_adequacy(
            len(bkt["groups"]),
            inference_status=cast("str", s_inf["inference_status"]),
            label=f"estrato {s_key}",
        )
        strata_out[s_key] = {
            "cpu_model": cpu_model,
            "workload_class": wl_class,
            "runner_image": image,
            "job_ids": bkt["job_ids"],
            "reps_per_job_arm": reps_arm,
            "samples_per_job_aa": reps_arm * 2,
            **s_desc,
            "cpu_time": _summarize_cpu_time(bkt["cpu_samples"]),
            "in_job_paired_aa": bkt["paired_reports"],
            "computationally_estimable": adequacy["computationally_estimable"],
            "meets_min_10_jobs": adequacy["meets_min_10_jobs"],
            "evidence_level": adequacy["evidence_level"],
            "sample_adequacy": adequacy,
            "llc_unverified_note": (
                "LLC no verificada: no se afirma que el working set exceda o quepa en la LLC."
                if wl_class == "llc-unverified"
                else None
            ),
            **s_inf,
        }
    return strata_out


def _top_level_inference(
    strata_out: Mapping[str, JSONValue],
) -> tuple[str, str | None, dict[str, JSONValue]]:
    if len(strata_out) == 1:
        only = cast("Mapping[str, JSONValue]", next(iter(strata_out.values())))
        return (
            "homogeneous",
            None,
            {
                "inference_status": only["inference_status"],
                "inference_reason": only["inference_reason"],
                "variance_log": only["variance_log"],
                "variance_linear": only["variance_linear"],
                "paired_contrast_summary": only["paired_contrast_summary"],
                "intra_job_diagnostics": only["intra_job_diagnostics"],
                "cluster_bootstrap_95": only["cluster_bootstrap_95"],
                "aa_calibration": only["aa_calibration"],
                "power_mde": only["power_mde"],
            },
        )
    reason = (
        f"Mezcla heterogénea de {len(strata_out)} estratos incompatibles "
        f"({', '.join(sorted(strata_out))}): no se combina inferencialmente ANOVA, ICC, "
        "bootstrap, calibración A/A ni potencia; consultar 'strata'."
    )
    na = _not_estimable(reason)
    return (
        "descriptive_heterogeneous_pool",
        reason,
        {
            "inference_status": "not_estimable",
            "inference_reason": reason,
            "variance_log": na,
            "variance_linear": na,
            "paired_contrast_summary": na,
            "intra_job_diagnostics": na,
            "cluster_bootstrap_95": na,
            "aa_calibration": na,
            "power_mde": na,
        },
    )


def _new_stratum_bucket() -> dict[str, Any]:
    return {
        "job_ids": [],
        "groups": [],
        "paired_jobs": [],
        "order_lists": [],
        "warm_jobs": [],
        "precomputed_aa": [],
        "intra_cvs": [],
        "intra_rob_cvs": [],
        "job_medians": [],
        "cpu_samples": [],
        "paired_reports": [],
    }


def _append_to_stratum(  # noqa: PLR0913 - agregación interna de un job en su estrato
    bkt: dict[str, Any],
    *,
    job_id: str,
    combined: list[float],
    arm_a: list[float],
    arm_b: list[float],
    orders: list[PairOrderLabel],
    warm_chron: list[list[float]],
    aa_pair_res: tuple[Any, Any],
    cv_val: float | None,
    cv_rob: float | None,
    med_val: float,
    cpu_comb: list[float],
    rep_row: dict[str, JSONValue],
) -> None:
    bkt["job_ids"].append(job_id)
    bkt["groups"].append(combined)
    bkt["paired_jobs"].append((arm_a, arm_b))
    bkt["order_lists"].append(orders)
    bkt["warm_jobs"].append(warm_chron)
    bkt["precomputed_aa"].append(aa_pair_res)
    if cv_val is not None:
        bkt["intra_cvs"].append(cv_val)
    if cv_rob is not None:
        bkt["intra_rob_cvs"].append(cv_rob)
    bkt["job_medians"].append(med_val)
    bkt["cpu_samples"].extend(cpu_comb)
    bkt["paired_reports"].append(rep_row)


def _get_workload_block(
    job: Mapping[str, JSONValue], workload_name: str, job_id: str
) -> Mapping[str, JSONValue]:
    workloads = job.get("workloads")
    if not isinstance(workloads, Mapping) or workload_name not in workloads:
        raise ValueError(f"{job_id}: workload {workload_name!r} ausente")
    wl_block = workloads[workload_name]
    if not isinstance(wl_block, Mapping):
        raise ValueError(f"{job_id}: bloque {workload_name!r} inválido")
    return wl_block


def _analyze_workload_across_jobs(  # noqa: PLR0913 - parámetros internos de agregación R07
    jobs: Sequence[Mapping[str, JSONValue]],
    workload_name: str,
    *,
    expected_warmup: int,
    expected_reps: int,
    root_seed: int,
    cluster_resamples: int,
    power_trials: int,
    power_sign_flip_permutations: int,
    run_power_analysis: bool,
) -> dict[str, JSONValue]:
    groups: list[list[float]] = []
    intra_cvs: list[float] = []
    intra_rob_cvs: list[float] = []
    job_medians: list[float] = []
    all_cpu_samples: list[float] = []
    by_cpu: dict[str, list[list[float]]] = {}
    classes_by_cpu: dict[str, set[str]] = {}
    by_class: dict[str, list[list[float]]] = {}
    cpus_by_class: dict[str, set[str]] = {}
    strata_raw: dict[tuple[str, str, str], dict[str, Any]] = {}
    split_images = len({_image_label(*_extract_image_pair(job)) for job in jobs}) > 1
    paired_reports: list[JSONValue] = []
    ref_params: dict[str, int] | None = None

    for job in jobs:
        job_id = str(job.get("job_id", "unknown")).strip()
        wl_block = _get_workload_block(job, workload_name, job_id)

        wl_class, params, meta = _validate_workload_metadata(
            wl_block, workload_name, job_id, ref_params, cpu_cache=job.get("cpu_cache")
        )
        if ref_params is None:
            ref_params = params
        arm_a, arm_b, cpu_a, cpu_b, p_idx, p_ord, warm_chron = _extract_pairs(
            wl_block,
            workload_name,
            job_id,
            meta=meta,
            expected_warmup=expected_warmup,
            expected_reps=expected_reps,
        )
        combined = arm_a + arm_b
        cpu_comb = cpu_a + cpu_b
        st = _cv_stats(combined)
        cv_val, cv_rob = st["cv"], st["cv_robust"]
        med_val = float(cast("float", st["median"]))
        if cv_val is not None:
            intra_cvs.append(cv_val)
        if cv_rob is not None:
            intra_rob_cvs.append(cv_rob)
        job_medians.append(med_val)
        groups.append(combined)
        all_cpu_samples.extend(cpu_comb)

        cpu_model = _cpu_model_of(job, job_id)
        by_cpu.setdefault(cpu_model, []).append(combined)
        classes_by_cpu.setdefault(cpu_model, set()).add(wl_class)
        by_class.setdefault(wl_class, []).append(combined)
        cpus_by_class.setdefault(wl_class, set()).add(cpu_model)

        image = _image_label(*_extract_image_pair(job))
        s_key = _stratum_key(cpu_model, wl_class, image, split_images=split_images)
        job_aa_seed = derive_seed(root_seed, "aa_paired", workload_name, s_key, job_id)
        pair_rep = compare_paired_samples(
            arm_a,
            arm_b,
            pair_indices=p_idx,
            pair_orders=p_ord,
            metric="wall_s",
            config=CompareConfig(root_seed=job_aa_seed),
            log_scale=True,
            sign_flip_permutations=2_000,
        )
        rep_row: dict[str, JSONValue] = {
            "job_id": job_id,
            "cpu_model": cpu_model,
            "workload_class": wl_class,
            "seed": job_aa_seed,
            "verdict": pair_rep.verdict,
            "p": pair_rep.sign_flip.p_value,
            "wilcoxon_p": pair_rep.wilcoxon.p_value,
        }
        paired_reports.append(rep_row)
        _append_to_stratum(
            strata_raw.setdefault((cpu_model, wl_class, image), _new_stratum_bucket()),
            job_id=job_id,
            combined=combined,
            arm_a=arm_a,
            arm_b=arm_b,
            orders=p_ord,
            warm_chron=warm_chron,
            aa_pair_res=(pair_rep.sign_flip, pair_rep.wilcoxon),
            cv_val=cv_val,
            cv_rob=cv_rob,
            med_val=med_val,
            cpu_comb=cpu_comb,
            rep_row=rep_row,
        )

    strata_out = _finalize_strata(
        strata_raw,
        workload_name,
        expected_reps=expected_reps,
        root_seed=root_seed,
        cluster_resamples=cluster_resamples,
        power_trials=power_trials,
        power_sign_flip_permutations=power_sign_flip_permutations,
        run_power_analysis=run_power_analysis,
    )
    scope, hetero_warning, top_inf = _top_level_inference(strata_out)
    is_homogeneous = scope == "homogeneous"
    wl_adequacy = _sample_adequacy(
        len(groups),
        inference_status=cast("str", top_inf["inference_status"]),
        label=f"workload {workload_name}",
    )
    global_desc = _descriptive_block(groups, intra_cvs, intra_rob_cvs, job_medians)
    cpu_summary = _summarize_cpu_time(all_cpu_samples)
    return {
        "is_homogeneous": is_homogeneous,
        "workload_parameters": cast("dict[str, JSONValue]", ref_params or {}),
        "warmup": expected_warmup,
        "repetitions_per_arm": expected_reps,
        **global_desc,
        "cpu_time": cpu_summary,
        "global_descriptive": {
            "scope": scope,
            "is_homogeneous": is_homogeneous,
            "warning": hetero_warning,
            **global_desc,
            "cpu_time": cpu_summary,
        },
        "stratified_by_cpu_model": _stratify_by_cpu_model(by_cpu, classes_by_cpu),
        "stratified_by_workload_class": _stratify_by_workload_class(by_class, cpus_by_class),
        "strata": strata_out,
        "in_job_paired_aa": paired_reports,
        "computationally_estimable": wl_adequacy["computationally_estimable"],
        "meets_min_10_jobs": wl_adequacy["meets_min_10_jobs"],
        "evidence_level": wl_adequacy["evidence_level"],
        "sample_adequacy": wl_adequacy,
        **top_inf,
    }


def _build_global_adequacy(
    n_jobs: int,
    workloads_out: Mapping[str, JSONValue],
    provenance: Mapping[str, JSONValue] | None = None,
) -> dict[str, JSONValue]:
    comp_status = (
        str(provenance.get("completeness_status", "unspecified"))
        if provenance is not None
        else "unspecified"
    )
    is_incomplete = comp_status == "incomplete_diagnostic"
    raw_meets = n_jobs >= R07_MIN_INDEPENDENT_JOBS
    global_meets = False if is_incomplete else raw_meets
    if is_incomplete:
        global_level = "incomplete_campaign_diagnostic"
    elif n_jobs < 2:
        global_level = "not_estimable"
    elif raw_meets:
        global_level = "meets_min_10_jobs"
    else:
        global_level = "exploratory"

    per_workload: dict[str, JSONValue] = {}
    for name in WORKLOAD_NAMES:
        wb = cast("Mapping[str, Any]", workloads_out[name])
        strata = cast("Mapping[str, Mapping[str, Any]]", wb["strata"])
        meeting = sorted(k for k, v in strata.items() if v["evidence_level"] == "meets_min_10_jobs")
        expl = sorted(k for k, v in strata.items() if v["evidence_level"] == "exploratory")
        na = sorted(k for k, v in strata.items() if v["evidence_level"] == "not_estimable")
        warning: str | None = None
        if is_incomplete:
            warning = (
                "Campaña incompleta (diagnóstico parcial): no se interpreta como evidencia "
                "científica completa aunque el número recibido alcance 10 jobs."
            )
        elif raw_meets and not meeting:
            warning = (
                f"El total global alcanza {n_jobs} jobs (>= 10), pero ningún estrato individual "
                "alcanza 10 jobs; las inferencias específicas por estrato siguen siendo "
                "exploratorias."
            )
        per_workload[name] = {
            "n_strata": len(strata),
            "strata_meeting_min_10_jobs": cast("list[JSONValue]", meeting),
            "strata_exploratory": cast("list[JSONValue]", expl),
            "strata_not_estimable": cast("list[JSONValue]", na),
            "any_stratum_meets_min_10_jobs": bool(meeting) and not is_incomplete,
            "warning": warning,
        }

    return {
        "min_jobs_reference": R07_MIN_INDEPENDENT_JOBS,
        "global_n_jobs": n_jobs,
        "raw_meets_min_10_jobs": raw_meets,
        "campaign_complete": None if comp_status == "unspecified" else not is_incomplete,
        "global_meets_min_10_jobs": global_meets,
        "global_evidence_level": global_level,
        "per_workload": per_workload,
    }


def build_empty_diagnostic_analysis(  # noqa: PLR0913 - metadatos explícitos de diagnóstico
    *,
    expected_jobs: int | None,
    expected_run_id: str | None = None,
    expected_run_attempt: str | None = None,
    expected_git_sha: str | None = None,
    expected_root_seed: int | None = None,
    measure_result: str | None = None,
    reason: str = "no se encontraron archivos job-*.json",
    received_jobs: int = 0,
) -> dict[str, JSONValue]:
    """Construye un informe diagnóstico parcial cuando no hay ningún job utilizable."""
    # Con jobs recibidos pero no analizables, los índices ausentes no se conocen con certeza.
    missing = list(range(expected_jobs)) if expected_jobs is not None and not received_jobs else []
    prov: dict[str, JSONValue] = {
        "expected_jobs": expected_jobs,
        "received_jobs": received_jobs,
        "missing_job_indices": cast("list[JSONValue]", missing),
        "extra_job_indices": [],
        "completeness_status": "incomplete_diagnostic",
        "scientific_campaign_valid": False,
        "measure_result": measure_result,
        "root_seed": expected_root_seed,
        "github_run_ids": [expected_run_id] if expected_run_id else [],
        "github_run_attempts": [expected_run_attempt] if expected_run_attempt else [],
        "git_shas": [expected_git_sha] if expected_git_sha else [],
        "image_versions": [],
        "capture_window_utc": {"start": None, "end": None, "recorded_jobs": 0, "total_jobs": 0},
    }
    na = _not_estimable(reason)
    empty_wls: dict[str, JSONValue] = {
        name: {
            "is_homogeneous": False,
            "workload_parameters": {},
            "strata": {},
            "inference_status": "not_estimable",
            "inference_reason": reason,
            "variance_log": na,
            "variance_linear": na,
            "cluster_bootstrap_95": na,
            "aa_calibration": na,
            "power_mde": na,
            "cpu_time": na,
        }
        for name in WORKLOAD_NAMES
    }
    return {
        "schema": NOISE_ANALYSIS_SCHEMA,
        "architecture": "unknown",
        "warmup": None,
        "repetitions_per_arm": None,
        "n_independent_jobs": 0,
        "campaign_provenance": prov,
        "wall_clock_info": {"status": "not_recorded"},
        "r07_sample_adequacy": _build_global_adequacy(0, empty_wls, prov),
        "cpu_model_counts": {},
        "workload_class_counts": {},
        "workloads": empty_wls,
        "limitations": [f"Diagnóstico parcial sin evidencia científica completa: {reason}."],
    }


def _exclude_invalid_jobs(
    jobs: Sequence[Mapping[str, JSONValue]],
    *,
    expected_run_id: str | None,
    expected_run_attempt: str | None,
    expected_git_sha: str | None,
    expected_root_seed: int | None,
) -> tuple[list[Mapping[str, JSONValue]], list[JSONValue]]:
    """Separa los jobs inválidos por sí mismos, con su motivo, para el diagnóstico parcial."""
    valid: list[Mapping[str, JSONValue]] = []
    excluded: list[JSONValue] = []
    for job in jobs:
        job_id = str(job.get("job_id", "unknown")).strip()
        try:
            _, warmup, reps, _ = _validate_campaign_jobs(
                [job],
                expected_run_id=expected_run_id,
                expected_run_attempt=expected_run_attempt,
                expected_git_sha=expected_git_sha,
                expected_root_seed=expected_root_seed,
            )
            for name in WORKLOAD_NAMES:
                wl_block = _get_workload_block(job, name, job_id)
                _, _, meta = _validate_workload_metadata(
                    wl_block, name, job_id, None, cpu_cache=job.get("cpu_cache")
                )
                _extract_pairs(
                    wl_block, name, job_id, meta=meta, expected_warmup=warmup, expected_reps=reps
                )
        except ValueError as exc:
            excluded.append({"job_id": job_id, "reason": str(exc)})
        else:
            valid.append(job)
    if not valid and excluded:
        first = cast("Mapping[str, str]", excluded[0])
        raise ValueError(f"ningún job válido de {len(excluded)}; primer motivo: {first['reason']}")
    return valid, excluded


def _qualify_job_ids_by_run(
    jobs: Sequence[Mapping[str, JSONValue]],
) -> list[Mapping[str, JSONValue]]:
    """Antepone ``GITHUB_RUN_ID`` al ``job_id``: cada run numera sus jobs desde ``job-00``."""
    out: list[Mapping[str, JSONValue]] = []
    for job in jobs:
        run_id = _extract_github_run_id(job)
        job_id = str(job["job_id"]).strip()
        out.append(job if run_id is None else {**job, "job_id": f"{run_id}/{job_id}"})
    return out


def _summarize_wall_clock_info(jobs: Sequence[Mapping[str, JSONValue]]) -> dict[str, JSONValue]:
    entries: list[Mapping[str, Any]] = []
    for job in jobs:
        wc = job.get("wall_clock")
        if isinstance(wc, Mapping):
            entries.append(cast("Mapping[str, Any]", wc))
    if not entries:
        return {
            "status": "not_recorded",
            "note": (
                "Los registros no incluyen time.get_clock_info('perf_counter'); "
                "la resolución reportada del reloj no se infiere retrospectivamente."
            ),
        }
    resolutions = sorted(
        {float(e["clock_resolution_s"]) for e in entries if "clock_resolution_s" in e}
    )
    impls = sorted({str(e["clock_implementation"]) for e in entries if "clock_implementation" in e})
    return {
        "status": "recorded" if len(entries) == len(jobs) else "partially_recorded",
        "recorded_jobs": len(entries),
        "total_jobs": len(jobs),
        "clock_name": "perf_counter_ns",
        "unit": "nanoseconds (converted to seconds in wall_s)",
        "reported_resolutions_s": cast("list[JSONValue]", resolutions),
        "implementations": cast("list[JSONValue]", impls),
    }


def analyze_noise_campaign(  # noqa: PLR0913 - API explícita de integridad y procedencia R07
    jobs: Sequence[Mapping[str, JSONValue]],
    *,
    root_seed: int = 170001,
    cluster_resamples: int = DEFAULT_CLUSTER_RESAMPLES,
    power_trials: int = 500,
    power_sign_flip_permutations: int = 500,
    run_power_analysis: bool = True,
    expected_jobs: int | None = None,
    expected_job_indices: Sequence[int] | None = None,
    expected_run_id: str | None = None,
    expected_run_attempt: str | None = None,
    expected_git_sha: str | None = None,
    expected_root_seed: int | None = None,
    measure_result: str | None = None,
    allow_incomplete: bool = False,
    allow_multi_run: bool = False,
) -> dict[str, JSONValue]:
    """Analiza una colección de jobs independientes R07 (estratificado y sin pseudorreplicación).

    Con ``allow_incomplete=True``, los jobs inválidos por sí mismos se excluyen y se listan en
    ``campaign_provenance.excluded_jobs`` (la campaña queda como ``incomplete_diagnostic``). Las
    incompatibilidades entre jobs siguen lanzando ``ValueError``.
    """
    excluded: list[JSONValue] = []
    if allow_incomplete:
        jobs, excluded = _exclude_invalid_jobs(
            jobs,
            expected_run_id=expected_run_id,
            expected_run_attempt=expected_run_attempt,
            expected_git_sha=expected_git_sha,
            expected_root_seed=expected_root_seed,
        )
    arch, expected_warmup, expected_reps, provenance = _validate_campaign_jobs(
        jobs,
        expected_jobs=expected_jobs,
        expected_job_indices=expected_job_indices,
        expected_run_id=expected_run_id,
        expected_run_attempt=expected_run_attempt,
        expected_git_sha=expected_git_sha,
        expected_root_seed=expected_root_seed,
        measure_result=measure_result,
        allow_incomplete=allow_incomplete,
        allow_multi_run=allow_multi_run,
    )
    provenance["excluded_jobs"] = excluded
    if excluded:
        provenance["completeness_status"] = "incomplete_diagnostic"
        provenance["scientific_campaign_valid"] = False
    if allow_multi_run:
        jobs = _qualify_job_ids_by_run(jobs)

    cpu_counts: dict[str, JSONValue] = {}
    for job in jobs:
        jid = str(job.get("job_id", "")).strip()
        model = _cpu_model_of(job, jid)
        prev = int(cast("int", cpu_counts.get(model, 0)))
        cpu_counts[model] = prev + 1

    workloads_out: dict[str, JSONValue] = {}
    workload_class_counts: dict[str, JSONValue] = {}
    for name in WORKLOAD_NAMES:
        wb = _analyze_workload_across_jobs(
            jobs,
            name,
            expected_warmup=expected_warmup,
            expected_reps=expected_reps,
            root_seed=root_seed,
            cluster_resamples=cluster_resamples,
            power_trials=power_trials,
            power_sign_flip_permutations=power_sign_flip_permutations,
            run_power_analysis=run_power_analysis,
        )
        workloads_out[name] = wb
        by_cls = cast("Mapping[str, Mapping[str, JSONValue]]", wb["stratified_by_workload_class"])
        workload_class_counts[name] = {k: v["n_jobs"] for k, v in by_cls.items()}

    limitations: list[JSONValue] = [
        "Una única ejecución de J jobs representa una ventana temporal limitada y no "
        "caracteriza por completo la variabilidad entre días.",
        "La inferencia (ANOVA, ICC, bootstrap, A/A y potencia) solo se calcula dentro de "
        "estratos compatibles (cpu.model, workload_class); no se mezclan SKUs ni clases de "
        "memoria en la misma inferencia.",
        "Los agregados globales de múltiples estratos son estrictamente descriptivos.",
        "El umbral >= 10 jobs procede del alcance de Issue #17; un estrato con < 10 jobs se "
        "etiqueta como exploratory aunque el total global alcance 10 jobs.",
        "wall_s (perf_counter_ns) es la métrica temporal principal; cpu_s (os.times) es "
        "descriptiva auxiliar y observed_min_step_s no demuestra la resolución exacta del "
        "reloj del SO.",
        "Los valores de warmup, repetitions y min_effect en METHODOLOGY.md permanecen "
        "provisionales hasta completar la campaña empírica.",
        "R07 mide in-process con búferes preasignados y no incluye el overhead de arranque de "
        "subprocesos de isolate_subprocesses=True usado en benchmark_experiment / ab.py.",
        "El bootstrap por clústeres remuestreando J jobs completos presenta un sesgo a la baja "
        "aproximado de (J-1)/J en varianza inter-job para J pequeño.",
        "En power_mde se separan potencia por run (P(p < alpha)), efecto mínimo y regla compuesta "
        "de dos runs independientes (prob_two_independent_runs = prob_run_accept**2).",
    ]
    mem_counts = cast("Mapping[str, JSONValue]", workload_class_counts.get("mem_stream_triad", {}))
    if len(cast("Sequence[str]", provenance["image_versions"])) > 1:
        limitations.append(
            "La campaña mezcla varias imágenes de runner: se analizan en estratos separados y los "
            "resúmenes por cpu.model o workload_class que las agregan son solo descriptivos."
        )
    if "llc-unverified" in mem_counts:
        limitations.append(
            "Algunos jobs presentan mem_stream_triad con workload_class='llc-unverified' "
            "(LLC ausente, inválida o no verificable); no se afirma si el working set excede "
            "o cabe en la LLC."
        )

    return {
        "schema": NOISE_ANALYSIS_SCHEMA,
        "architecture": arch,
        "warmup": expected_warmup,
        "repetitions_per_arm": expected_reps,
        "n_independent_jobs": len(jobs),
        "campaign_provenance": provenance,
        "wall_clock_info": _summarize_wall_clock_info(jobs),
        "r07_sample_adequacy": _build_global_adequacy(len(jobs), workloads_out, provenance),
        "cpu_model_counts": cpu_counts,
        "workload_class_counts": workload_class_counts,
        "workloads": workloads_out,
        "limitations": limitations,
    }


def _fmt_pct(val: object) -> str:
    return "-" if not isinstance(val, int | float) or isinstance(val, bool) else f"{val:.2%}"


def _fmt_ms(val: object) -> str:
    return "-" if not isinstance(val, int | float) or isinstance(val, bool) else f"{val * 1e3:.2f}"


def _fmt_icc(vd: object) -> str:
    if not isinstance(vd, Mapping):
        return "-"
    vd_map = cast("Mapping[str, Any]", vd)
    if vd_map.get("status") == "not_estimable":
        return "not_estimable"
    icc = vd_map.get("icc_1_1")
    return "-" if not isinstance(icc, int | float) or isinstance(icc, bool) else f"{icc:.3f}"


def _render_provenance_lines(prov: object) -> list[str]:
    if not isinstance(prov, Mapping):
        return []
    pm = cast("Mapping[str, Any]", prov)
    win = cast("Mapping[str, Any]", pm.get("capture_window_utc", {}))
    return [
        "## 0. Procedencia y completitud de la campaña",
        "",
        f"- **Estado de completitud:** `{pm.get('completeness_status')}` "
        f"(válida científicamente: `{pm.get('scientific_campaign_valid')}`)",
        f"- **Jobs recibidos / esperados:** `{pm.get('received_jobs')}` / "
        f"`{pm.get('expected_jobs')}` (ausentes: `{pm.get('missing_job_indices')}`, "
        f"extra: `{pm.get('extra_job_indices')}`)",
        f"- **Resultado `measure`:** `{pm.get('measure_result')}` · "
        f"`root_seed`: `{pm.get('root_seed')}`",
        f"- **`GITHUB_RUN_ID`:** `{pm.get('github_run_ids')}` · "
        f"attempts: `{pm.get('github_run_attempts')}`",
        f"- **`git.sha`:** `{pm.get('git_shas')}` · imágenes: `{pm.get('image_versions')}`",
        *(
            f"- **Job excluido:** `{row['job_id']}` — {row['reason']}"
            for row in cast("Sequence[Mapping[str, str]]", pm.get("excluded_jobs", ()))
        ),
        f"- **Ventana UTC:** `{win.get('start')}` .. `{win.get('end')}` "
        f"({win.get('recorded_jobs')}/{win.get('total_jobs')} jobs)",
        "",
    ]


def _fmt_aa_cell(block: object, key: str) -> str:
    if not isinstance(block, Mapping):
        return "-"
    blk = cast("Mapping[str, Any]", block)
    st = blk.get("status")
    return f"`{st}` ({_fmt_pct(blk.get(key))})" if st == "estimable" else "`not_estimable`"


def _fmt_verdict_mde(paired_design: object, reps: object) -> str:
    """MDE con la regla completa del veredicto para el mayor ``K`` simulado ``<= reps``."""
    if not isinstance(paired_design, Mapping) or not isinstance(reps, int):
        return "-"
    by_k = cast("Mapping[str, Any]", paired_design).get("mde_verdict_by_k")
    if not isinstance(by_k, Mapping):
        return "-"
    mde_map = cast("Mapping[str, Any]", by_k)
    usable = [int(k) for k in mde_map if int(k) <= reps]
    if not usable:
        return "-"
    k_ref = max(usable)
    mde = mde_map[str(k_ref)]
    return f"no alcanzado (K={k_ref})" if mde is None else f"{_fmt_pct(mde)} (K={k_ref})"


def _render_diagnostics_row(name: str, s_key: str, sd: Mapping[str, Any]) -> str:
    pcs = sd.get("paired_contrast_summary")
    pcs_m = cast("Mapping[str, Any]", pcs) if isinstance(pcs, Mapping) else None
    sp_val = pcs_m.get("sigma_paired_log") if pcs_m is not None else None
    aa = sd.get("aa_calibration")
    aa_m = cast("Mapping[str, Any]", aa) if isinstance(aa, Mapping) else None
    sf_s = _fmt_aa_cell(aa_m.get("in_job_paired_sign_flip"), "fpr") if aa_m is not None else "-"
    mw_s = (
        _fmt_aa_cell(aa_m.get("job_level_independent_partitions"), "empirical_fpr")
        if aa_m is not None
        else "-"
    )
    pm = sd.get("power_mde")
    pm_m = cast("Mapping[str, Any]", pm) if isinstance(pm, Mapping) else None
    pd_raw = pm_m.get("paired_design") if pm_m is not None else None
    mde_s = _fmt_verdict_mde(pd_raw, sd.get("reps_per_job_arm"))
    dg = sd.get("intra_job_diagnostics")
    dg_m: Mapping[str, Any] = cast("Mapping[str, Any]", dg) if isinstance(dg, Mapping) else {}
    td = cast("Mapping[str, Any]", dg_m.get("temporal_drift", {}))
    ac = cast("Mapping[str, Any]", dg_m.get("lag1_autocorrelation", {}))
    od = cast("Mapping[str, Any]", dg_m.get("order_and_carryover", {}))
    pv = cast("Mapping[str, Any]", dg_m.get("pairing_variance_reduction", {}))
    ac_raw = ac.get("chronological_median")
    ac_s = f"{ac_raw:.3f}" if isinstance(ac_raw, float) else "-"
    return (
        f"| `{name}` | `{s_key}` | {_fmt_pct(sp_val)} | {sf_s} | {mw_s} | "
        f"{mde_s} | {_fmt_pct(td.get('median_rel_drift_per_job'))} | {ac_s} | "
        f"{_fmt_pct(od.get('median_second_vs_first_rel'))} | "
        f"{_fmt_pct(pv.get('variance_fraction_eliminated'))} |"
    )


def _render_diagnostics_section(workloads: Mapping[str, Any]) -> list[str]:
    rows = [
        "",
        "## 4. Calibración A/A, potencia/MDE y diagnósticos intra-job por estrato",
        "",
        "| Workload | Estrato | `sigma_paired` | A/A SF | A/A MWU | "
        "MDE veredicto | Deriva med. | AC1 cron. | 2.º vs 1.º | Red. var. |",
        "|---|---|---:|---|---|---:|---:|---:|---:|---:|",
    ]
    for name in WORKLOAD_NAMES:
        wb = cast("Mapping[str, Any]", workloads.get(name, {}))
        strata = wb.get("strata", {})
        if isinstance(strata, Mapping):
            for s_key, s_data in cast("Mapping[str, Any]", strata).items():
                rows.append(
                    _render_diagnostics_row(name, str(s_key), cast("Mapping[str, Any]", s_data))
                )
    rows.extend(
        [
            "",
            "`MDE veredicto`: menor efecto de la rejilla que un run acepta con la potencia "
            "objetivo aplicando la regla completa (`p < alpha` y `|efecto| >= min_effect`) con "
            "`K` pares.",
        ]
    )
    return rows


def _render_cpu_time_section(workloads: Mapping[str, Any]) -> list[str]:
    rows = [
        "",
        "## 3. Resumen descriptivo de `cpu_s` (auxiliar; métrica principal: `wall_s`)",
        "",
        "La resolución real del reloj del SO no está verificada desde las muestras.",
        "",
        "| Workload | `cpu_s` med. (ms) | Ceros | Paso mín. obs. (ms) | Advertencias |",
        "|---|---:|---:|---:|---|",
    ]
    for name in WORKLOAD_NAMES:
        wb = cast("Mapping[str, Any]", workloads.get(name, {}))
        ct = wb.get("cpu_time", {})
        if not isinstance(ct, Mapping):
            continue
        ct_map = cast("Mapping[str, Any]", ct)
        zeros = f"{ct_map.get('zero_count', 0)}/{ct_map.get('n_samples', 0)}"
        step_ms = _fmt_ms(ct_map.get("observed_min_step_s"))
        warns = "; ".join(cast("Sequence[str]", ct_map.get("warnings", ())))
        rows.append(
            f"| `{name}` | {_fmt_ms(ct_map.get('median_s'))} | {zeros} | {step_ms} | {warns} |"
        )
    return rows


def render_noise_markdown(analysis: Mapping[str, JSONValue]) -> str:
    """Renderiza el resumen R07 en Markdown para ``$GITHUB_STEP_SUMMARY`` y ``report.md``."""
    n_jobs = analysis.get("n_independent_jobs", 0)
    arch = analysis.get("architecture", "unknown")
    adequacy = analysis.get("r07_sample_adequacy", {})
    global_level: object = "unknown"
    per_wl: object = None
    if isinstance(adequacy, Mapping):
        adq_map = cast("Mapping[str, Any]", adequacy)
        global_level = adq_map.get("global_evidence_level", "unknown")
        per_wl = adq_map.get("per_workload")
    lines = [
        f"# Caracterización del ruido de runners (R07, `J={n_jobs}`, `{arch}`)",
        "",
        f"Suficiencia global (referencia Issue #17: `>= 10` jobs): **`{global_level}`**.",
        "",
    ]
    lines.extend(_render_provenance_lines(analysis.get("campaign_provenance")))
    lines.extend(
        [
            "## 1. Resumen global (descriptivo cuando hay múltiples estratos)",
            "",
            "| Workload | Ámbito | CV intra (med.) | CV intra rob. "
            "| Mediana inter (ms) | CV inter | ICC(1,1) |",
            "|---|---|---:|---:|---:|---:|---:|",
        ]
    )
    workloads = cast("Mapping[str, Any]", analysis.get("workloads", {}))
    for name in WORKLOAD_NAMES:
        wb = cast("Mapping[str, Any]", workloads.get(name, {}))
        scope = "homogéneo" if wb.get("is_homogeneous") else "descriptivo heterogéneo"
        lines.append(
            f"| `{name}` | {scope} | {_fmt_pct(wb.get('intra_job_cv_median'))} | "
            f"{_fmt_pct(wb.get('intra_job_cv_robust_median'))} | "
            f"{_fmt_ms(wb.get('inter_job_median_s'))} | {_fmt_pct(wb.get('inter_job_cv'))} | "
            f"{_fmt_icc(wb.get('variance_log'))} |"
        )

    lines.extend(
        [
            "",
            "## 2. Resultados por estrato compatible `(cpu.model, workload_class)`",
            "",
            "| Workload | `cpu.model` | `workload_class` | `J` | CV intra "
            "| Mediana (ms) | CV inter | ICC(1,1) | Inferencia | Evidencia |",
            "|---|---|---|---:|---:|---:|---:|---:|---|---|",
        ]
    )
    for name in WORKLOAD_NAMES:
        wb = cast("Mapping[str, Any]", workloads.get(name, {}))
        strata = wb.get("strata", {})
        if not isinstance(strata, Mapping):
            continue
        for s_data in cast("Mapping[str, Any]", strata).values():
            sd = cast("Mapping[str, Any]", s_data)
            lines.append(
                f"| `{name}` | `{sd.get('cpu_model')}` | `{sd.get('workload_class')}` | "
                f"{sd.get('n_jobs')} | {_fmt_pct(sd.get('intra_job_cv_median'))} | "
                f"{_fmt_ms(sd.get('inter_job_median_s'))} | {_fmt_pct(sd.get('inter_job_cv'))} | "
                f"{_fmt_icc(sd.get('variance_log'))} | `{sd.get('inference_status')}` | "
                f"`{sd.get('evidence_level')}` |"
            )

    if isinstance(per_wl, Mapping):
        for name in WORKLOAD_NAMES:
            pw = cast("Mapping[str, Any]", per_wl).get(name)
            if isinstance(pw, Mapping):
                warn = cast("Mapping[str, Any]", pw).get("warning")
                if isinstance(warn, str) and warn:
                    lines.append(f"\n> **{name}:** {warn}")

    lines.extend(_render_cpu_time_section(workloads))
    lines.extend(_render_diagnostics_section(workloads))
    lines.extend(["", "## 5. Limitaciones"])
    for item in cast("Sequence[str]", analysis.get("limitations", ())):
        lines.append(f"- {item}")
    lines.append("")
    return "\n".join(lines)


def load_job_files(directory: Path) -> list[dict[str, JSONValue]]:
    """Carga todos los archivos ``job-*.json`` ordenados de un directorio."""
    paths = sorted(directory.rglob("job-*.json"))
    if not paths:
        raise ValueError(f"no se encontraron archivos job-*.json en {directory}")
    out: list[dict[str, JSONValue]] = []
    for path in paths:
        out.append(cast("dict[str, JSONValue]", json.loads(path.read_text(encoding="utf-8"))))
    return out


def atomic_write_text(path: Path, text: str) -> None:
    """Escribe un archivo de forma atómica."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.tmp.{os.getpid()}")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)
