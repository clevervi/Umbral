"""Caracterización del ruido de medición en runners compartidos (#17, R07).

Implementa:

- Introspección de caché de CPU (``/sys/devices/system/cpu/cpu0/cache/index*``) y clasificación
  honesta del workload de memoria (``streaming-memory workload`` cuando no se demuestra que el
  conjunto de trabajo supera la LLC verificada).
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
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Final, Literal, cast

from umbral.benchmarking.compare import (
    DEFAULT_ALPHA,
    PairOrderLabel,
    compare_paired_samples,
    mann_whitney_u,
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
    "build_mem_stream_triad",
    "build_quantum_ref_rt",
    "capture_cpu_cache",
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

# Constantes iniciales provisionales: calibrar una sola vez en Smoke y congelar antes de campaign.
DEFAULT_CPU_ITERATIONS: Final = 160_000
DEFAULT_MEM_WORKING_SET_BYTES: Final = 128 * 1024 * 1024
DEFAULT_MEM_PASSES: Final = 8
DEFAULT_QUANTUM_QUBITS: Final = 12
DEFAULT_QUANTUM_LAYERS: Final = 40

DEFAULT_CLUSTER_RESAMPLES: Final = 2_000
DEFAULT_TARGET_POWER: Final = 0.80
_MASK_64: Final = 0xFFFFFFFFFFFFFFFF
_LCG_A: Final = 6364136223846793005
_LCG_C: Final = 1442695040888963407
_QUANTUM_RETURN_TOL: Final = 1e-10
_Z_95: Final = 1.959963984540054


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
    paired_k_grid: tuple[int, ...] = (5, 8, 10, 15, 20, 30)
    independent_j_grid: tuple[int, ...] = (5, 10, 15, 20)
    trials: int = 300
    sign_flip_permutations: int = 300
    reps_per_job: int = 20
    seed: int = 170001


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


def capture_cpu_cache(cache_root: Path | None = None) -> dict[str, JSONValue]:
    """Lee niveles, tipos y tamaños de caché desde ``/sys/devices/system/cpu/cpu0/cache``."""
    root = Path("/sys/devices/system/cpu/cpu0/cache") if cache_root is None else cache_root
    if not root.is_dir():
        return {"source": "unavailable", "entries": [], "llc_bytes": None}

    entries: list[JSONValue] = []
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
        if level_val is not None and size_bytes is not None:
            if level_val > max_level:
                max_level = level_val
                llc_bytes = size_bytes
            elif level_val == max_level and (llc_bytes is None or size_bytes > llc_bytes):
                llc_bytes = size_bytes

    return {
        "source": "sysfs" if entries else "unavailable",
        "entries": entries,
        "llc_bytes": llc_bytes,
    }


def _safe_read_text(path: Path) -> str | None:
    try:
        return path.read_text(encoding="utf-8", errors="replace").strip()
    except OSError:
        return None


def classify_memory_workload(working_set_bytes: int, cache_info: Mapping[str, JSONValue]) -> str:
    """Clasifica honestamente el workload de memoria frente a la LLC verificada."""
    llc = cache_info.get("llc_bytes")
    if isinstance(llc, int) and not isinstance(llc, bool) and llc > 0 and working_set_bytes > llc:
        return "main-memory-exceeding-llc"
    return "streaming-memory workload"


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
    mem_wl.metadata["workload_class"] = classify_memory_workload(
        int(cast("int", mem_wl.metadata["working_set_bytes"])), cache
    )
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


def _extract_pairs(
    workload_block: Mapping[str, JSONValue],
    workload_name: str,
    job_id: str,
) -> tuple[list[float], list[float], list[int], list[PairOrderLabel]]:
    raw_pairs = workload_block.get("paired_samples")
    if not isinstance(raw_pairs, list) or len(raw_pairs) < 2:
        raise ValueError(f"{job_id}/{workload_name}: paired_samples ausente o < 2 pares")

    indices: list[int] = []
    orders: list[PairOrderLabel] = []
    arm_a_vals: list[float] = []
    arm_b_vals: list[float] = []
    for item in raw_pairs:
        if not isinstance(item, Mapping):
            raise ValueError(f"{job_id}/{workload_name}: par mal formado")
        p_idx = item.get("pair_index")
        order = item.get("order_in_pair")
        arm_a = item.get("arm_a")
        arm_b = item.get("arm_b")
        if isinstance(p_idx, bool) or not isinstance(p_idx, int) or p_idx < 0:
            raise ValueError(f"{job_id}/{workload_name}: pair_index inválido {p_idx!r}")
        if order not in ("AB", "BA"):
            raise ValueError(f"{job_id}/{workload_name}: order_in_pair inválido {order!r}")
        if not isinstance(arm_a, Mapping) or not isinstance(arm_b, Mapping):
            raise ValueError(f"{job_id}/{workload_name}: brazo ausente en par {p_idx}")
        wa = arm_a.get("wall_s")
        wb = arm_b.get("wall_s")
        if not isinstance(wa, int | float) or isinstance(wa, bool):
            raise ValueError(f"{job_id}/{workload_name}: wall_s inválido en arm_a del par {p_idx}")
        if not isinstance(wb, int | float) or isinstance(wb, bool):
            raise ValueError(f"{job_id}/{workload_name}: wall_s inválido en arm_b del par {p_idx}")
        if not math.isfinite(float(wa)) or float(wa) <= 0.0:
            raise ValueError(f"{job_id}/{workload_name}: wall_s no válido en arm_a par {p_idx}")
        if not math.isfinite(float(wb)) or float(wb) <= 0.0:
            raise ValueError(f"{job_id}/{workload_name}: wall_s no válido en arm_b par {p_idx}")
        indices.append(p_idx)
        orders.append(order)
        arm_a_vals.append(float(wa))
        arm_b_vals.append(float(wb))

    if len(set(indices)) != len(indices) or sorted(indices) != list(range(len(indices))):
        raise ValueError(f"{job_id}/{workload_name}: pair_index duplicado o con huecos")

    order_map = sorted(range(len(indices)), key=lambda pos: indices[pos])
    return (
        [arm_a_vals[p] for p in order_map],
        [arm_b_vals[p] for p in order_map],
        [indices[p] for p in order_map],
        [orders[p] for p in order_map],
    )


def analyze_aa_calibration(
    paired_jobs: Sequence[tuple[list[float], list[float]]],
    *,
    alpha: float = DEFAULT_ALPHA,
    partitions: int = 100,
    seed: int = 0,
) -> dict[str, JSONValue]:
    """Calibración A/A corregida (#17 §5): sin Wilson sobre pares solapados de jobs."""
    if len(paired_jobs) < 2:
        raise ValueError("calibración A/A requiere >= 2 jobs independientes")

    sf_rejects = 0
    wx_rejects = 0
    for idx, (arm_a, arm_b) in enumerate(paired_jobs):
        sf = paired_sign_flip_test(
            arm_a,
            arm_b,
            log_scale=True,
            permutations=2_000,
            seed=derive_seed(seed, "aa_job", idx),
        )
        wx = wilcoxon_signed_rank(arm_a, arm_b, log_scale=True)
        if sf.p_value < alpha:
            sf_rejects += 1
        if wx.p_value < alpha:
            wx_rejects += 1

    j_count = len(paired_jobs)
    sf_ci = wilson_ci_95(sf_rejects, j_count)
    wx_ci = wilson_ci_95(wx_rejects, j_count)

    # Comparación independiente entre jobs usando **una sola mediana por job** y particiones
    # disjuntas aleatorizadas (reconociendo explícitamente la dependencia entre particiones:
    # NO se reporta un intervalo de Wilson como si fuesen ensayos Bernoulli independientes).
    job_medians = [percentile(sorted(a + b), 0.5) for a, b in paired_jobs]
    half = j_count // 2
    indep_rejects = 0
    valid_parts = 0
    if half >= 2:
        rng = random.Random(derive_seed(seed, "aa_partitions"))  # noqa: S311 - reproducible
        for _ in range(partitions):
            order = list(range(j_count))
            rng.shuffle(order)
            g1 = [job_medians[i] for i in order[:half]]
            g2 = [job_medians[i] for i in order[half : 2 * half]]
            mwu = mann_whitney_u(g1, g2)
            valid_parts += 1
            if mwu.p_value < alpha:
                indep_rejects += 1

    return {
        "n_independent_jobs": j_count,
        "alpha": alpha,
        "in_job_paired_sign_flip": {
            "rejections": sf_rejects,
            "total": j_count,
            "fpr": sf_rejects / j_count,
            "wilson_ci95": None if sf_ci is None else [sf_ci[0], sf_ci[1]],
        },
        "in_job_wilcoxon_sensitivity": {
            "rejections": wx_rejects,
            "total": j_count,
            "fpr": wx_rejects / j_count,
            "wilson_ci95": None if wx_ci is None else [wx_ci[0], wx_ci[1]],
        },
        "job_level_independent_partitions": {
            "partitions_evaluated": valid_parts,
            "jobs_per_arm": half,
            "rejections": indep_rejects,
            "empirical_fpr": (indep_rejects / valid_parts) if valid_parts > 0 else None,
            "wilson_ci95": None,
            "note": (
                "Particiones solapadas de los mismos J jobs: no son ensayos Bernoulli "
                "independientes; no se aplica intervalo de Wilson."
            ),
        },
    }


def _find_mde(curve: Sequence[tuple[float, float]], target_power: float) -> float | None:
    for effect, power in curve:
        if effect > 0.0 and power >= target_power:
            return effect
    return None


def estimate_power_and_mde(
    *,
    sigma_inter_log: float,
    sigma_intra_log: float,
    config: PowerAnalysisConfig | None = None,
) -> dict[str, JSONValue]:
    """Curvas de potencia y MDE separando diseño **emparejado** (``K``) e **independiente**
    (``J``).

    - Emparejado: usa :func:`paired_sign_flip_test` sobre pares con ruido compartido de bloque.
    - Independiente: usa :func:`mann_whitney_u` sobre **medianas de jobs independientes** (nunca
      sobre repeticiones anidadas).
    """
    cfg = PowerAnalysisConfig() if config is None else config
    if sigma_inter_log < 0.0 or sigma_intra_log < 0.0:
        raise ValueError("las desviaciones estándar no pueden ser negativas")

    rng = random.Random(derive_seed(cfg.seed, "power_mde"))  # noqa: S311 - simulación reproducible
    paired_curves: dict[str, JSONValue] = {}
    paired_mde_by_k: dict[str, JSONValue] = {}
    min_k_for_5pct: int | None = None

    for k_pairs in cfg.paired_k_grid:
        curve: list[tuple[float, float]] = []
        curve_json: list[JSONValue] = []
        for eff in cfg.effect_grid:
            shift = math.log1p(eff)
            rejects = 0
            for trial in range(cfg.trials):
                b_vals: list[float] = []
                c_vals: list[float] = []
                for _ in range(k_pairs):
                    block = rng.gauss(0.0, sigma_inter_log * 0.25)
                    b_vals.append(math.exp(block + rng.gauss(0.0, sigma_intra_log)))
                    c_vals.append(math.exp(block + shift + rng.gauss(0.0, sigma_intra_log)))
                res = paired_sign_flip_test(
                    b_vals,
                    c_vals,
                    log_scale=True,
                    permutations=cfg.sign_flip_permutations,
                    seed=derive_seed(cfg.seed, "pw_p", k_pairs, trial),
                )
                if res.p_value < cfg.alpha:
                    rejects += 1
            pwr = rejects / cfg.trials
            curve.append((eff, pwr))
            curve_json.append({"effect": eff, "power": pwr})
            if eff == 0.05 and pwr >= cfg.target_power and min_k_for_5pct is None:
                min_k_for_5pct = k_pairs
        paired_curves[str(k_pairs)] = curve_json
        paired_mde_by_k[str(k_pairs)] = _find_mde(curve, cfg.target_power)

    indep_curves: dict[str, JSONValue] = {}
    indep_mde_by_j: dict[str, JSONValue] = {}
    eff_job_sd = math.sqrt(
        sigma_inter_log**2 + (math.pi / 2.0) * (sigma_intra_log**2) / cfg.reps_per_job
    )
    for j_arm in cfg.independent_j_grid:
        curve = []
        curve_json = []
        for eff in cfg.effect_grid:
            shift = math.log1p(eff)
            rejects = 0
            for _ in range(cfg.trials):
                b_jobs = [math.exp(rng.gauss(0.0, eff_job_sd)) for _ in range(j_arm)]
                c_jobs = [math.exp(shift + rng.gauss(0.0, eff_job_sd)) for _ in range(j_arm)]
                mwu = mann_whitney_u(b_jobs, c_jobs)
                if mwu.p_value < cfg.alpha:
                    rejects += 1
            pwr = rejects / cfg.trials
            curve.append((eff, pwr))
            curve_json.append({"effect": eff, "power": pwr})
        indep_curves[str(j_arm)] = curve_json
        indep_mde_by_j[str(j_arm)] = _find_mde(curve, cfg.target_power)

    return {
        "alpha": cfg.alpha,
        "target_power": cfg.target_power,
        "trials": cfg.trials,
        "sigma_inter_log": sigma_inter_log,
        "sigma_intra_log": sigma_intra_log,
        "paired_design": {
            "unit": "pair_within_job (K)",
            "test": "paired_sign_flip_test",
            "curves_by_k": paired_curves,
            "mde_by_k": paired_mde_by_k,
            "min_k_for_5pct": min_k_for_5pct,
        },
        "independent_design": {
            "unit": "independent_job_median (J_per_arm)",
            "test": "mann_whitney_u",
            "curves_by_j_per_arm": indep_curves,
            "mde_by_j_per_arm": indep_mde_by_j,
        },
    }


def _cpu_model_of(job: Mapping[str, JSONValue]) -> str:
    env = job.get("environment")
    if isinstance(env, Mapping):
        cpu = env.get("cpu")
        if isinstance(cpu, Mapping):
            model = cpu.get("model")
            if isinstance(model, str) and model:
                return model
    return "unknown"


def _stratify_by_cpu_model(by_cpu: Mapping[str, Sequence[Sequence[float]]]) -> dict[str, JSONValue]:
    stratified: dict[str, JSONValue] = {}
    for model, model_groups in sorted(by_cpu.items()):
        model_meds = [percentile(sorted(g), 0.5) for g in model_groups]
        stratified[model] = {
            "n_jobs": len(model_groups),
            "median_of_medians_s": percentile(sorted(model_meds), 0.5),
            "inter_job_cv": _cv_stats(model_meds)["cv"] if len(model_meds) >= 2 else None,
        }
    return stratified


def _build_group_inference(  # noqa: PLR0913 - parámetros internos de agregación R07
    groups: Sequence[Sequence[float]],
    paired_jobs: Sequence[tuple[list[float], list[float]]],
    workload_name: str,
    *,
    root_seed: int,
    cluster_resamples: int,
    power_trials: int,
    run_power_analysis: bool,
) -> dict[str, JSONValue]:
    if len(groups) < 2:
        return {
            "variance_log": None,
            "variance_linear": None,
            "cluster_bootstrap_95": None,
            "aa_calibration": None,
            "power_mde": None,
        }
    vd_log = decompose_variance(groups, scale="log")
    vd_lin = decompose_variance(groups, scale="linear")
    boot = cluster_bootstrap_variability(
        groups,
        resamples=cluster_resamples,
        seed=derive_seed(root_seed, "boot", workload_name),
    )
    aa_cal = analyze_aa_calibration(paired_jobs, seed=derive_seed(root_seed, "aa", workload_name))
    power: dict[str, JSONValue] | None = None
    if run_power_analysis:
        power = estimate_power_and_mde(
            sigma_inter_log=math.sqrt(vd_log.sigma_inter_sq),
            sigma_intra_log=math.sqrt(vd_log.sigma_intra_sq),
            config=PowerAnalysisConfig(
                seed=derive_seed(root_seed, "power", workload_name),
                trials=power_trials,
                sign_flip_permutations=200,
            ),
        )
    return {
        "variance_log": vd_log.to_dict(),
        "variance_linear": vd_lin.to_dict(),
        "cluster_bootstrap_95": boot,
        "aa_calibration": aa_cal,
        "power_mde": power,
    }


def _analyze_workload_across_jobs(  # noqa: PLR0913 - parámetros internos de agregación R07
    jobs: Sequence[Mapping[str, JSONValue]],
    workload_name: str,
    *,
    root_seed: int,
    cluster_resamples: int,
    power_trials: int,
    run_power_analysis: bool,
) -> dict[str, JSONValue]:
    groups: list[list[float]] = []
    paired_jobs: list[tuple[list[float], list[float]]] = []
    intra_cvs: list[float] = []
    intra_rob_cvs: list[float] = []
    job_medians: list[float] = []
    by_cpu: dict[str, list[list[float]]] = {}
    paired_reports: list[JSONValue] = []

    for job in jobs:
        job_id = str(job.get("job_id", "unknown"))
        workloads = job.get("workloads")
        if not isinstance(workloads, Mapping) or workload_name not in workloads:
            raise ValueError(f"{job_id}: workload {workload_name!r} ausente")
        wl_block = workloads[workload_name]
        if not isinstance(wl_block, Mapping):
            raise ValueError(f"{job_id}: bloque {workload_name!r} inválido")

        arm_a, arm_b, p_idx, p_ord = _extract_pairs(wl_block, workload_name, job_id)
        combined = arm_a + arm_b
        st = _cv_stats(combined)
        if st["cv"] is not None:
            intra_cvs.append(st["cv"])
        if st["cv_robust"] is not None:
            intra_rob_cvs.append(st["cv_robust"])
        job_medians.append(float(cast("float", st["median"])))
        groups.append(combined)
        paired_jobs.append((arm_a, arm_b))
        by_cpu.setdefault(_cpu_model_of(job), []).append(combined)

        pair_rep = compare_paired_samples(
            arm_a,
            arm_b,
            pair_indices=p_idx,
            pair_orders=p_ord,
            metric="wall_s",
            log_scale=True,
            sign_flip_permutations=2_000,
        )
        paired_reports.append(
            {"job_id": job_id, "verdict": pair_rep.verdict, "p": pair_rep.sign_flip.p_value}
        )

    inter_stats = _cv_stats(job_medians) if len(job_medians) >= 2 else None
    inference = _build_group_inference(
        groups,
        paired_jobs,
        workload_name,
        root_seed=root_seed,
        cluster_resamples=cluster_resamples,
        power_trials=power_trials,
        run_power_analysis=run_power_analysis,
    )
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
        "stratified_by_cpu_model": _stratify_by_cpu_model(by_cpu),
        "in_job_paired_aa": paired_reports,
        **inference,
    }


def analyze_noise_campaign(
    jobs: Sequence[Mapping[str, JSONValue]],
    *,
    root_seed: int = 170001,
    cluster_resamples: int = DEFAULT_CLUSTER_RESAMPLES,
    power_trials: int = 200,
    run_power_analysis: bool = True,
) -> dict[str, JSONValue]:
    """Analiza una colección de jobs independientes R07 (protegido contra pseudorreplicación)."""
    if not jobs:
        raise ValueError("no se recibieron jobs para analizar")

    job_ids = [str(job.get("job_id", "")) for job in jobs]
    if any(not jid for jid in job_ids):
        raise ValueError("cada job debe tener un job_id no vacío")
    if len(set(job_ids)) != len(job_ids):
        raise ValueError(
            "job_id duplicado detectado: las repeticiones anidadas no pueden pasarse como "
            "jobs independientes (protección contra pseudorreplicación)"
        )

    cpu_counts: dict[str, JSONValue] = {}
    for job in jobs:
        model = _cpu_model_of(job)
        prev = int(cast("int", cpu_counts.get(model, 0)))
        cpu_counts[model] = prev + 1

    workloads_out: dict[str, JSONValue] = {}
    for name in WORKLOAD_NAMES:
        workloads_out[name] = _analyze_workload_across_jobs(
            jobs,
            name,
            root_seed=root_seed,
            cluster_resamples=cluster_resamples,
            power_trials=power_trials,
            run_power_analysis=run_power_analysis,
        )

    return {
        "schema": NOISE_ANALYSIS_SCHEMA,
        "n_independent_jobs": len(jobs),
        "cpu_model_counts": cpu_counts,
        "workloads": workloads_out,
        "limitations": [
            "Una única ejecución de J jobs representa una ventana temporal limitada y no "
            "caracteriza por completo la variabilidad entre días.",
            "Los resultados se estratifican por cpu.model; no mezclar x86_64 y ARM64.",
            "Los valores de warmup, repetitions y min_effect en METHODOLOGY.md permanecen "
            "provisionales hasta completar la campaña empírica.",
        ],
    }


def render_noise_markdown(analysis: Mapping[str, JSONValue]) -> str:
    """Renderiza el resumen R07 en Markdown para ``$GITHUB_STEP_SUMMARY``."""
    n_jobs = analysis.get("n_independent_jobs", 0)
    lines = [
        f"# Caracterización del ruido de runners (R07, `J={n_jobs}`)",
        "",
        "| Workload | CV intra (med.) | CV intra rob. | Mediana inter (ms) | CV inter | ICC(1,1) |",
        "|---|---:|---:|---:|---:|---:|",
    ]
    workloads = cast("Mapping[str, Any]", analysis.get("workloads", {}))
    for name in WORKLOAD_NAMES:
        wb = cast("Mapping[str, Any]", workloads.get(name, {}))
        intra = wb.get("intra_job_cv_median")
        intra_r = wb.get("intra_job_cv_robust_median")
        med_s = wb.get("inter_job_median_s")
        inter = wb.get("inter_job_cv")
        vd = wb.get("variance_log")
        icc: object = (
            cast("Mapping[str, Any]", vd).get("icc_1_1") if isinstance(vd, Mapping) else None
        )

        def _pct(val: object) -> str:
            return "-" if not isinstance(val, int | float) else f"{val:.2%}"

        med_ms = "-" if not isinstance(med_s, int | float) else f"{med_s * 1e3:.2f}"
        icc_s = "-" if not isinstance(icc, int | float) else f"{icc:.3f}"
        lines.append(
            f"| `{name}` | {_pct(intra)} | {_pct(intra_r)} | {med_ms} | {_pct(inter)} | {icc_s} |"
        )
    lines.append("")
    lines.append("## Limitaciones")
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
