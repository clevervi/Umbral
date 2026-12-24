"""Tests sintéticos y de seguridad del analizador de ruido de runners (#17, R07).

Cubre los 13 casos sintéticos requeridos por R07, smoke de los tres workloads, parser de caché
sysfs y comprobaciones estructurales de ``.github/workflows/runner-noise.yml``.
"""

from __future__ import annotations

import importlib.util
import json
import math
import random
import re
from collections.abc import Mapping
from pathlib import Path
from typing import Any, Final

import pytest

from umbral.benchmarking.compare import compare_paired_samples, paired_sign_flip_test
from umbral.benchmarking.noise import (
    DEFAULT_CPU_ITERATIONS,
    DEFAULT_MEM_PASSES,
    DEFAULT_QUANTUM_LAYERS,
    NOISE_ANALYSIS_SCHEMA,
    NOISE_JOB_SCHEMA,
    WORKLOAD_NAMES,
    PowerAnalysisConfig,
    analyze_aa_calibration,
    analyze_noise_campaign,
    build_cpu_scalar_mix,
    build_mem_stream_triad,
    build_quantum_ref_rt,
    capture_cpu_cache,
    capture_wall_clock_info,
    classify_memory_workload,
    cluster_bootstrap_variability,
    cpu_scalar_mix,
    decompose_variance,
    estimate_power_and_mde,
    parse_cache_size_bytes,
    render_noise_markdown,
)
from umbral.core.contracts import JSONValue
from umbral.core.seeding import derive_seed

ROOT = Path(__file__).resolve().parents[2]
WORKFLOW = ROOT / ".github" / "workflows" / "runner-noise.yml"
CLI = ROOT / "scripts" / "runner_noise.py"


def _rng(seed: int) -> random.Random:
    return random.Random(seed)  # noqa: S311 - semilla determinista de test


_DEFAULT_CHECKSUMS: Final[dict[str, str]] = {
    "cpu_scalar_mix": "0xd209a56b8ef872ca",
    "mem_stream_triad": "1.464161727405e+07",
    "quantum_ref_rt": "1.000000000000000",
}


def _default_workload_metadata(name: str, workload_class: str | None) -> dict[str, JSONValue]:
    if name == "cpu_scalar_mix":
        return {
            "workload_class": workload_class or "cpu-bound",
            "iterations": 160_000,
            "expected_checksum": _DEFAULT_CHECKSUMS["cpu_scalar_mix"],
        }
    if name == "mem_stream_triad":
        return {
            "workload_class": workload_class or "streaming-memory workload",
            "working_set_bytes": 128 * 1024 * 1024,
            "passes": 8,
            "expected_sum": 14641617.274049237,
        }
    return {
        "workload_class": workload_class or "quantum-reference-statevector",
        "engine": "reference",
        "precision": "complex128",
        "num_qubits": 12,
        "layers": 40,
        "zero_key": "0" * 12,
    }


def _make_verified_sysfs_cache(llc_bytes: int, size_raw: str) -> dict[str, JSONValue]:
    return {
        "source": "sysfs",
        "entries": [
            {"index": "index0", "level": 1, "type": "Data", "size_raw": "48K", "size_bytes": 49152},
            {
                "index": "index1",
                "level": 1,
                "type": "Instruction",
                "size_raw": "32K",
                "size_bytes": 32768,
            },
            {
                "index": "index2",
                "level": 2,
                "type": "Unified",
                "size_raw": "1024K",
                "size_bytes": 1048576,
            },
            {
                "index": "index3",
                "level": 3,
                "type": "Unified",
                "size_raw": size_raw,
                "size_bytes": llc_bytes,
            },
        ],
        "llc_bytes": llc_bytes,
        "unverified_reason": None,
    }


def _default_cpu_cache_for_class(mem_class: str) -> dict[str, JSONValue]:
    if mem_class == "main-memory-exceeding-llc":
        return _make_verified_sysfs_cache(32 * 1024 * 1024, "32768K")
    if mem_class == "streaming-memory workload":
        return _make_verified_sysfs_cache(480 * 1024 * 1024, "491520K")
    return {
        "source": "unavailable",
        "entries": [],
        "llc_bytes": None,
        "unverified_reason": "directorio sysfs no disponible",
    }


def _build_synthetic_env(
    *,
    cpu_model: str,
    cpu_model_override: object,
    architecture: str,
    ci_runner_arch: str | None,
    run_id: str | None,
    run_attempt: str | None,
    git_sha: str | None,
    image_os: str,
    image_version: str | None,
    captured_at: str | None,
) -> dict[str, JSONValue]:
    ci_blk: dict[str, JSONValue] = {"ImageOS": image_os}
    for key, val in (
        ("ImageVersion", image_version),
        ("RUNNER_ARCH", ci_runner_arch),
        ("GITHUB_RUN_ID", run_id),
        ("GITHUB_RUN_ATTEMPT", run_attempt),
        ("GITHUB_SHA", git_sha),
    ):
        if val is not None:
            ci_blk[key] = val
    cpu_blk: dict[str, Any] = (
        {"model": cpu_model}
        if cpu_model_override == "DEFAULT"
        else ({} if cpu_model_override == "MISSING" else {"model": cpu_model_override})
    )
    env_blk: dict[str, JSONValue] = {
        "cpu": cpu_blk,
        "os": {"machine": architecture},
        "ci": ci_blk,
    }
    if git_sha is not None:
        env_blk["git"] = {"sha": git_sha}
    if captured_at is not None:
        env_blk["captured_at"] = captured_at
    return env_blk


def _make_synthetic_job(
    job_id: str,
    arm_pairs: dict[str, list[tuple[float, float]]],
    *,
    cpu_model: str = "AMD EPYC 7763",
    cpu_model_override: object = "DEFAULT",
    architecture: str = "x86_64",
    ci_runner_arch: str | None = None,
    workload_classes: dict[str, str] | None = None,
    metadata_overrides: dict[str, dict[str, JSONValue]] | None = None,
    cpu_cache_override: dict[str, JSONValue] | None = None,
    wall_clock: dict[str, JSONValue] | None = None,
    run_id: str | None = None,
    run_attempt: str | None = None,
    git_sha: str | None = None,
    image_os: str = "ubuntu26",
    image_version: str | None = None,
    captured_at: str | None = None,
    root_seed: int = 170001,
    job_seed_override: int | None = None,
    job_index: int = 0,
    warmup: int = 0,
    repetitions_override: int | None = None,
    check_ok: bool = True,
    checksum: str | None = "DEFAULT",
    checksum_overrides: Mapping[str, str | None] | None = None,
    cpu_s_quantize_s: float | None = None,
    cpu_s_override: float | None = None,
) -> dict[str, JSONValue]:
    workloads: dict[str, JSONValue] = {}
    for name in WORKLOAD_NAMES:
        pairs = arm_pairs[name]
        paired_samples: list[JSONValue] = []
        eff_cs: str | None = _DEFAULT_CHECKSUMS[name] if checksum == "DEFAULT" else checksum
        if checksum_overrides and name in checksum_overrides:
            eff_cs = checksum_overrides[name]
        for idx, (va, vb) in enumerate(pairs):
            order = "AB" if idx % 2 == 0 else "BA"
            ca = cpu_s_override if cpu_s_override is not None else va
            cb = cpu_s_override if cpu_s_override is not None else vb
            if cpu_s_quantize_s is not None:
                ca = round(ca / cpu_s_quantize_s) * cpu_s_quantize_s
                cb = round(cb / cpu_s_quantize_s) * cpu_s_quantize_s
            arm_a: dict[str, JSONValue] = {
                "wall_s": va,
                "cpu_s": ca,
                "peak_rss_bytes": 1.0,
                "check_ok": check_ok,
            }
            arm_b: dict[str, JSONValue] = {
                "wall_s": vb,
                "cpu_s": cb,
                "peak_rss_bytes": 1.0,
                "check_ok": check_ok,
            }
            if eff_cs is not None:
                arm_a["checksum"] = eff_cs
                arm_b["checksum"] = eff_cs
            paired_samples.append(
                {"pair_index": idx, "order_in_pair": order, "arm_a": arm_a, "arm_b": arm_b}
            )
        warm_samples: list[JSONValue] = []
        for idx in range(warmup):
            wa: dict[str, JSONValue] = {"wall_s": 0.02, "cpu_s": 0.02, "check_ok": check_ok}
            wb: dict[str, JSONValue] = {"wall_s": 0.02, "cpu_s": 0.02, "check_ok": check_ok}
            if eff_cs is not None:
                wa["checksum"] = eff_cs
                wb["checksum"] = eff_cs
            warm_samples.append(
                {"pair_index": idx, "order_in_pair": "AB", "arm_a": wa, "arm_b": wb}
            )
        cls_override = workload_classes.get(name) if workload_classes else None
        meta = _default_workload_metadata(name, cls_override)
        if metadata_overrides and name in metadata_overrides:
            meta.update(metadata_overrides[name])
        workloads[name] = {
            "name": name,
            "seed": 1,
            "metadata": meta,
            "warmup_samples": warm_samples,
            "paired_samples": paired_samples,
        }
    reps_val = (
        repetitions_override
        if repetitions_override is not None
        else len(arm_pairs[WORKLOAD_NAMES[0]])
    )
    mem_cls = (
        workload_classes.get("mem_stream_triad", "streaming-memory workload")
        if workload_classes
        else "streaming-memory workload"
    )
    env_blk = _build_synthetic_env(
        cpu_model=cpu_model,
        cpu_model_override=cpu_model_override,
        architecture=architecture,
        ci_runner_arch=ci_runner_arch,
        run_id=run_id,
        run_attempt=run_attempt,
        git_sha=git_sha,
        image_os=image_os,
        image_version=image_version,
        captured_at=captured_at,
    )
    eff_job_seed = (
        derive_seed(root_seed, "r07", "job", job_index)
        if job_seed_override is None
        else job_seed_override
    )
    job_out: dict[str, JSONValue] = {
        "schema": NOISE_JOB_SCHEMA,
        "job_id": job_id,
        "job_index": job_index,
        "root_seed": root_seed,
        "job_seed": eff_job_seed,
        "warmup": warmup,
        "repetitions": reps_val,
        "environment": env_blk,
        "cpu_cache": (
            cpu_cache_override
            if cpu_cache_override is not None
            else _default_cpu_cache_for_class(mem_cls)
        ),
        "workloads": workloads,
    }
    if wall_clock is not None:
        job_out["wall_clock"] = wall_clock
    return job_out


def _gen_hierarchical(
    rng: random.Random,
    n_jobs: int,
    n_pairs: int,
    *,
    sigma_inter_log: float,
    sigma_intra_log: float,
    block_drift_log: float = 0.0,
    shift_rel: float = 0.0,
) -> list[list[tuple[float, float]]]:
    shift = math.log1p(shift_rel)
    jobs: list[list[tuple[float, float]]] = []
    for _ in range(n_jobs):
        u_job = rng.gauss(0.0, sigma_inter_log) if sigma_inter_log > 0.0 else 0.0
        pairs: list[tuple[float, float]] = []
        for _ in range(n_pairs):
            drift = rng.gauss(0.0, block_drift_log) if block_drift_log > 0.0 else 0.0
            a = 0.02 * math.exp(u_job + drift + rng.gauss(0.0, sigma_intra_log))
            b = 0.02 * math.exp(u_job + drift + shift + rng.gauss(0.0, sigma_intra_log))
            pairs.append((a, b))
        jobs.append(pairs)
    return jobs


# 1. Recuperación de CV intra-job conocido.
def test_01_recovers_known_intra_job_cv() -> None:
    rng = _rng(101)
    true_sigma = 0.05
    raw = _gen_hierarchical(rng, 8, 200, sigma_inter_log=0.0, sigma_intra_log=true_sigma)
    jobs = [
        _make_synthetic_job(f"job-{i:02d}", dict.fromkeys(WORKLOAD_NAMES, raw[i])) for i in range(8)
    ]
    res = analyze_noise_campaign(
        jobs, root_seed=101, cluster_resamples=100, run_power_analysis=False
    )
    wb: Any = res["workloads"]["cpu_scalar_mix"]  # type: ignore[index]
    assert wb["intra_job_cv_median"] == pytest.approx(true_sigma, abs=0.012)
    assert wb["intra_job_cv_robust_median"] == pytest.approx(true_sigma, abs=0.012)


# 2. Recuperación de CV inter-job conocido.
def test_02_recovers_known_inter_job_cv() -> None:
    rng = _rng(102)
    true_inter = 0.15
    raw = _gen_hierarchical(rng, 160, 10, sigma_inter_log=true_inter, sigma_intra_log=0.005)
    jobs = [
        _make_synthetic_job(f"job-{i:03d}", dict.fromkeys(WORKLOAD_NAMES, raw[i]))
        for i in range(160)
    ]
    res = analyze_noise_campaign(
        jobs, root_seed=102, cluster_resamples=100, run_power_analysis=False
    )
    wb: Any = res["workloads"]["cpu_scalar_mix"]  # type: ignore[index]
    assert wb["inter_job_cv"] == pytest.approx(true_inter, abs=0.03)


# 3. Recuperación de componentes de varianza conocidas.
def test_03_recovers_known_variance_components() -> None:
    rng = _rng(103)
    s_inter = 0.20
    s_intra = 0.05
    raw = _gen_hierarchical(rng, 200, 15, sigma_inter_log=s_inter, sigma_intra_log=s_intra)
    groups = [[v for pair in job for v in pair] for job in raw]
    vd = decompose_variance(groups, scale="log")
    expected_icc = (s_inter**2) / (s_inter**2 + s_intra**2)
    assert vd.sigma_intra_sq == pytest.approx(s_intra**2, rel=0.12)
    assert vd.sigma_inter_sq == pytest.approx(s_inter**2, rel=0.25)
    assert vd.icc_1_1 is not None
    assert vd.icc_1_1 == pytest.approx(expected_icc, abs=0.05)


# 4. ICC con varianza entre jobs nula (sin valores negativos ni NaN).
def test_04_icc_with_zero_between_job_variance() -> None:
    rng = _rng(104)
    raw = _gen_hierarchical(rng, 25, 20, sigma_inter_log=0.0, sigma_intra_log=0.05)
    groups = [[v for pair in job for v in pair] for job in raw]
    vd = decompose_variance(groups, scale="log")
    assert vd.sigma_inter_sq >= 0.0
    assert vd.icc_1_1 is not None
    assert 0.0 <= vd.icc_1_1 < 0.2
    assert math.isfinite(vd.icc_1_1)


# 5. Calibración de ausencia de efecto A/A.
def test_05_aa_null_calibration_paired_and_job_level() -> None:
    rng = _rng(105)
    raw = _gen_hierarchical(
        rng, 40, 14, sigma_inter_log=0.12, sigma_intra_log=0.02, block_drift_log=0.10
    )
    paired_jobs = [([a for a, _ in j], [b for _, b in j]) for j in raw]
    aa = analyze_aa_calibration(paired_jobs, alpha=0.05, partitions=60, seed=105)
    paired_fp: Any = aa["in_job_paired_sign_flip"]
    indep: Any = aa["job_level_independent_partitions"]
    assert 0.0 <= paired_fp["fpr"] <= 0.20
    assert paired_fp["wilson_ci95"] is not None
    # Nunca aplica Wilson a particiones solapadas entre los mismos jobs.
    assert indep["wilson_ci95"] is None
    assert indep["empirical_fpr"] is not None
    assert 0.0 <= indep["empirical_fpr"] <= 0.25


# 6. Detección de efecto conocido bajo fuerte deriva compartida.
def test_06_detects_known_effect_under_block_drift() -> None:
    rng = _rng(106)
    raw = _gen_hierarchical(
        rng, 1, 14, sigma_inter_log=0.0, sigma_intra_log=0.01, block_drift_log=0.25, shift_rel=0.10
    )
    arm_a = [p[0] for p in raw[0]]
    arm_b = [p[1] for p in raw[0]]
    rep = compare_paired_samples(arm_a, arm_b, log_scale=True)
    assert rep.verdict == "regressed"
    assert rep.hl_relative_change == pytest.approx(0.10, abs=0.02)
    assert rep.sign_flip.p_value < 0.01


# 7. MDE y potencia monotónica separando diseño pareado (K) e independiente (J).
def test_07_mde_and_power_curves() -> None:
    cfg = PowerAnalysisConfig(
        effect_grid=(0.0, 0.05, 0.15),
        paired_k_grid=(6, 18),
        independent_j_grid=(6, 18),
        trials=120,
        sign_flip_permutations=120,
        seed=107,
    )
    out = estimate_power_and_mde(sigma_inter_log=0.08, sigma_intra_log=0.02, config=cfg)
    p_curves: Any = out["paired_design"]["curves_by_k"]  # type: ignore[index]
    i_curves: Any = out["independent_design"]["curves_by_j_per_arm"]  # type: ignore[index]
    assert p_curves["18"][2]["power"] >= p_curves["18"][0]["power"]
    assert p_curves["18"][2]["power"] >= 0.80
    assert i_curves["18"][2]["power"] >= i_curves["18"][0]["power"]
    assert out["paired_design"]["unit"] == "pair_within_job (K)"  # type: ignore[index]
    indep_unit: Any = out["independent_design"]["unit"]  # type: ignore[index]
    assert indep_unit == "independent_job_median (J_per_arm)"


# 8. Reproducibilidad exacta con semilla fija.
def test_08_reproducibility_with_fixed_seed() -> None:
    rng = _rng(108)
    raw = _gen_hierarchical(rng, 4, 8, sigma_inter_log=0.08, sigma_intra_log=0.02)
    jobs = [
        _make_synthetic_job(f"job-{i:02d}", dict.fromkeys(WORKLOAD_NAMES, raw[i])) for i in range(4)
    ]
    r1 = analyze_noise_campaign(jobs, root_seed=17, cluster_resamples=120, run_power_analysis=False)
    r2 = analyze_noise_campaign(jobs, root_seed=17, cluster_resamples=120, run_power_analysis=False)
    r3 = analyze_noise_campaign(jobs, root_seed=18, cluster_resamples=120, run_power_analysis=False)
    assert json.dumps(r1, sort_keys=True) == json.dumps(r2, sort_keys=True)
    b1: Any = r1["workloads"]["cpu_scalar_mix"]["cluster_bootstrap_95"]  # type: ignore[index]
    b3: Any = r3["workloads"]["cpu_scalar_mix"]["cluster_bootstrap_95"]  # type: ignore[index]
    assert b1 != b3


# 9. Entradas vacías rechazadas.
def test_09_rejects_empty_inputs() -> None:
    with pytest.raises(ValueError, match=r"no se recibieron jobs"):
        analyze_noise_campaign([])
    with pytest.raises(ValueError, match=r"vacío"):
        decompose_variance([])
    with pytest.raises(ValueError, match=r"vacío"):
        paired_sign_flip_test([], [])


# 10. NaN, infinitos y tiempos <= 0 rechazados.
@pytest.mark.parametrize("bad_val", [float("nan"), float("inf"), float("-inf"), 0.0, -0.01])
def test_10_rejects_non_finite_and_non_positive(bad_val: float) -> None:
    with pytest.raises(ValueError, match=r"no finitos|<= 0"):
        decompose_variance([[0.02, bad_val], [0.02, 0.03]], scale="log")
    with pytest.raises(ValueError, match=r"no finitos|> 0"):
        paired_sign_flip_test([0.02, bad_val], [0.02, 0.03], log_scale=True)


# 11. Jobs incompletos rechazados explícitamente.
def test_11_rejects_incomplete_jobs() -> None:
    with pytest.raises(ValueError, match=r"incompleto"):
        decompose_variance([[0.02, 0.03], [0.02]], scale="log")
    rng = _rng(111)
    raw = _gen_hierarchical(rng, 2, 4, sigma_inter_log=0.05, sigma_intra_log=0.01)
    bad_job = _make_synthetic_job("job-00", dict.fromkeys(WORKLOAD_NAMES, raw[0]))
    del bad_job["workloads"]["quantum_ref_rt"]  # type: ignore[attr-defined]
    good_job = _make_synthetic_job("job-01", dict.fromkeys(WORKLOAD_NAMES, raw[1]))
    with pytest.raises(ValueError, match=r"quantum_ref_rt"):
        analyze_noise_campaign([bad_job, good_job])


# 12. Pares A/B ausentes o desordenados rechazados.
def test_12_rejects_missing_duplicate_or_invalid_pairs() -> None:
    rng = _rng(112)
    raw = _gen_hierarchical(rng, 2, 4, sigma_inter_log=0.05, sigma_intra_log=0.01)
    bad_job = _make_synthetic_job("job-00", dict.fromkeys(WORKLOAD_NAMES, raw[0]))
    good_job = _make_synthetic_job("job-01", dict.fromkeys(WORKLOAD_NAMES, raw[1]))
    wb1: Any = bad_job["workloads"]["cpu_scalar_mix"]  # type: ignore[index]
    pairs: list[Any] = wb1["paired_samples"]
    pairs[1]["pair_index"] = 0  # duplicado
    with pytest.raises(ValueError, match=r"duplicado|huecos"):
        analyze_noise_campaign([bad_job, good_job])

    bad_job2 = _make_synthetic_job("job-00", dict.fromkeys(WORKLOAD_NAMES, raw[0]))
    wb2: Any = bad_job2["workloads"]["cpu_scalar_mix"]  # type: ignore[index]
    pairs2: list[Any] = wb2["paired_samples"]
    pairs2[0]["order_in_pair"] = "INVALID"
    with pytest.raises(ValueError, match=r"order_in_pair"):
        analyze_noise_campaign([bad_job2, good_job])


# 13. Protección frente a pseudorreplicación.
def test_13_prevents_pseudoreplication() -> None:
    rng = _rng(113)
    raw = _gen_hierarchical(rng, 5, 100, sigma_inter_log=0.20, sigma_intra_log=0.01)
    groups = [[v for pair in job for v in pair] for job in raw]
    boot = cluster_bootstrap_variability(groups, resamples=300, seed=113)
    assert boot["cluster_count"] == 5
    cv_ci: Any = boot["inter_job_cv_ci95"]
    assert cv_ci is not None
    assert (cv_ci[1] - cv_ci[0]) > 0.05

    # Duplicar job_id (simular repeticiones anidadas como jobs independientes) debe fallar.
    j0 = _make_synthetic_job("dup-job", dict.fromkeys(WORKLOAD_NAMES, raw[0][:4]))
    j1 = _make_synthetic_job("dup-job", dict.fromkeys(WORKLOAD_NAMES, raw[0][:4]))
    with pytest.raises(ValueError, match=r"pseudorreplicación"):
        analyze_noise_campaign([j0, j1])


def test_workloads_and_cache_parser_smoke(tmp_path: Path) -> None:
    assert DEFAULT_CPU_ITERATIONS == 160_000
    assert DEFAULT_MEM_PASSES == 8
    assert DEFAULT_QUANTUM_LAYERS == 40
    c1 = cpu_scalar_mix(1000, seed=5)
    c2 = cpu_scalar_mix(1000, seed=5)
    assert c1 == c2
    cpu_wl = build_cpu_scalar_mix(500, seed=5)
    ok_cpu, _ = cpu_wl.verify(cpu_wl.run())
    assert ok_cpu

    mem_wl = build_mem_stream_triad(24 * 1024, passes=DEFAULT_MEM_PASSES, seed=5)
    ok_mem, _ = mem_wl.verify(mem_wl.run())
    assert ok_mem
    assert mem_wl.metadata["passes"] == 8

    q_wl = build_quantum_ref_rt(num_qubits=6, layers=DEFAULT_QUANTUM_LAYERS, seed=5)
    ok_q, _ = q_wl.verify(q_wl.run())
    assert ok_q
    assert q_wl.metadata["engine"] == "reference"
    assert q_wl.metadata["precision"] == "complex128"
    assert q_wl.metadata["layers"] == 40
    assert q_wl.metadata["is_clifford"] is False

    # Parser sysfs y clasificación honesta.
    idx0 = tmp_path / "index0"
    idx0.mkdir()
    (idx0 / "level").write_text("1\n", encoding="utf-8")
    (idx0 / "type").write_text("Data\n", encoding="utf-8")
    (idx0 / "size").write_text("32K\n", encoding="utf-8")
    idx3 = tmp_path / "index3"
    idx3.mkdir()
    (idx3 / "level").write_text("3\n", encoding="utf-8")
    (idx3 / "type").write_text("Unified\n", encoding="utf-8")
    (idx3 / "size").write_text("32M\n", encoding="utf-8")
    cache = capture_cpu_cache(tmp_path)
    assert cache["source"] == "sysfs"
    assert cache["llc_bytes"] == 32 * 1024 * 1024
    assert parse_cache_size_bytes("256K") == 256 * 1024
    assert classify_memory_workload(128 * 1024 * 1024, cache) == "main-memory-exceeding-llc"
    assert classify_memory_workload(16 * 1024 * 1024, cache) == "streaming-memory workload"
    assert classify_memory_workload(128 * 1024 * 1024, {"llc_bytes": None}) == "llc-unverified"

    # Schema end-to-end.
    rng = _rng(200)
    raw = _gen_hierarchical(rng, 2, 4, sigma_inter_log=0.05, sigma_intra_log=0.01)
    jobs = [
        _make_synthetic_job(f"job-{i:02d}", dict.fromkeys(WORKLOAD_NAMES, raw[i])) for i in range(2)
    ]
    out = analyze_noise_campaign(jobs, cluster_resamples=40, power_trials=5)
    assert out["schema"] == NOISE_ANALYSIS_SCHEMA
    json.dumps(out, allow_nan=False)


def test_runner_noise_workflow_security_and_smoke_guard() -> None:
    text = WORKFLOW.read_text(encoding="utf-8")
    code = "\n".join(line for line in text.splitlines() if not line.lstrip().startswith("#"))
    assert "workflow_dispatch:" in code
    assert "schedule:" not in code
    assert "pull_request:" not in code
    assert "pull_request_target" not in code
    assert "permissions: {}" in code
    assert "contents: read" in code
    assert "contents: write" not in code
    assert "write-all" not in code
    assert "retention-days: 14" in code
    assert "persist-credentials: false" in code
    assert 'mode == "smoke"' in code
    assert "ubuntu-24.04-arm" not in code

    uses_lines = re.findall(r"^\s*-?\s*uses:\s*([^\s#]+)", code, flags=re.MULTILINE)
    assert uses_lines
    for ref in uses_lines:
        assert re.fullmatch(r"[^@]+@[0-9a-f]{40}", ref), f"Action sin SHA completo: {ref}"

    in_run = False
    run_indent = 0
    for idx, line in enumerate(code.splitlines(), start=1):
        stripped = line.lstrip()
        indent = len(line) - len(stripped)
        if stripped.startswith("run:"):
            in_run = True
            run_indent = indent
            assert "${{ inputs." not in stripped, f"línea {idx}: interpolación directa en run:"
            continue
        if in_run:
            if stripped and indent <= run_indent:
                in_run = False
            else:
                assert "${{ inputs." not in line, f"línea {idx}: interpolación directa en run:"


def _scale_pairs(pairs: list[tuple[float, float]], factor: float) -> list[tuple[float, float]]:
    return [(a * factor, b * factor) for a, b in pairs]


def test_stratification_separates_memory_workload_classes() -> None:
    rng = _rng(301)
    raw_llc = _gen_hierarchical(rng, 4, 6, sigma_inter_log=0.0, sigma_intra_log=0.01)
    raw_ram = _gen_hierarchical(rng, 4, 6, sigma_inter_log=0.0, sigma_intra_log=0.01)
    jobs: list[dict[str, JSONValue]] = []
    for i in range(4):
        jobs.append(
            _make_synthetic_job(
                f"llc-{i}",
                {
                    "cpu_scalar_mix": raw_llc[i],
                    "mem_stream_triad": _scale_pairs(raw_llc[i], 3.0),
                    "quantum_ref_rt": raw_llc[i],
                },
                workload_classes={"mem_stream_triad": "streaming-memory workload"},
            )
        )
        jobs.append(
            _make_synthetic_job(
                f"ram-{i}",
                {
                    "cpu_scalar_mix": raw_ram[i],
                    "mem_stream_triad": _scale_pairs(raw_ram[i], 1.0),
                    "quantum_ref_rt": raw_ram[i],
                },
                workload_classes={"mem_stream_triad": "main-memory-exceeding-llc"},
            )
        )

    out = analyze_noise_campaign(jobs, root_seed=301, cluster_resamples=40, power_trials=5)
    mem: Any = out["workloads"]["mem_stream_triad"]  # type: ignore[index]
    assert mem["is_homogeneous"] is False
    assert mem["inference_status"] == "not_estimable"
    assert mem["variance_log"]["status"] == "not_estimable"
    assert mem["power_mde"]["status"] == "not_estimable"
    assert mem["global_descriptive"]["scope"] == "descriptive_heterogeneous_pool"
    assert mem["global_descriptive"]["warning"] is not None

    s_ram = mem["strata"]["AMD EPYC 7763 | main-memory-exceeding-llc"]
    s_llc = mem["strata"]["AMD EPYC 7763 | streaming-memory workload"]
    assert s_ram["inference_status"] == "estimable"
    assert s_llc["inference_status"] == "estimable"
    assert s_ram["inter_job_median_s"] == pytest.approx(0.02, rel=0.05)
    assert s_llc["inter_job_median_s"] == pytest.approx(0.06, rel=0.05)
    # No se contaminan: varianza entre jobs nula dentro de cada clase.
    assert s_ram["variance_log"]["icc_1_1"] < 0.2
    assert s_llc["variance_log"]["icc_1_1"] < 0.2
    # Propagación real de reps_per_job (= 6 pares/brazo, nunca 20).
    assert s_ram["power_mde"]["reps_per_job"] == 6
    assert s_llc["power_mde"]["reps_per_job"] == 6

    md = render_noise_markdown(out)
    assert "descriptivo heterogéneo" in md
    assert "not_estimable" in md
    assert "main-memory-exceeding-llc" in md
    assert "streaming-memory workload" in md


def test_stratification_separates_cpu_models_without_mixing_inference() -> None:
    rng = _rng(302)
    raw_epyc = _gen_hierarchical(rng, 4, 8, sigma_inter_log=0.0, sigma_intra_log=0.01)
    raw_xeon = _gen_hierarchical(rng, 4, 8, sigma_inter_log=0.0, sigma_intra_log=0.01)
    jobs = [
        _make_synthetic_job(
            f"epyc-{i}", dict.fromkeys(WORKLOAD_NAMES, raw_epyc[i]), cpu_model="AMD EPYC 9V45"
        )
        for i in range(4)
    ] + [
        _make_synthetic_job(
            f"xeon-{i}",
            dict.fromkeys(WORKLOAD_NAMES, _scale_pairs(raw_xeon[i], 2.5)),
            cpu_model="Intel(R) Xeon(R) 6973P-C",
        )
        for i in range(4)
    ]
    out = analyze_noise_campaign(jobs, root_seed=302, cluster_resamples=40, power_trials=5)
    cpu: Any = out["workloads"]["cpu_scalar_mix"]  # type: ignore[index]
    assert cpu["is_homogeneous"] is False
    assert cpu["inference_status"] == "not_estimable"
    assert cpu["cluster_bootstrap_95"]["status"] == "not_estimable"
    assert cpu["aa_calibration"]["status"] == "not_estimable"
    s_epyc = cpu["strata"]["AMD EPYC 9V45 | cpu-bound"]
    s_xeon = cpu["strata"]["Intel(R) Xeon(R) 6973P-C | cpu-bound"]
    assert s_epyc["inter_job_median_s"] == pytest.approx(0.02, rel=0.05)
    assert s_xeon["inter_job_median_s"] == pytest.approx(0.05, rel=0.05)
    assert s_epyc["variance_log"]["icc_1_1"] < 0.2
    assert s_xeon["variance_log"]["icc_1_1"] < 0.2


def test_insufficient_jobs_marks_not_estimable() -> None:
    rng = _rng(303)
    raw = _gen_hierarchical(rng, 2, 4, sigma_inter_log=0.05, sigma_intra_log=0.01)
    single = [_make_synthetic_job("only-0", dict.fromkeys(WORKLOAD_NAMES, raw[0]))]
    out_one = analyze_noise_campaign(single, run_power_analysis=False)
    wb_one: Any = out_one["workloads"]["cpu_scalar_mix"]  # type: ignore[index]
    assert wb_one["inference_status"] == "not_estimable"
    assert wb_one["variance_log"]["status"] == "not_estimable"
    assert wb_one["inference_reason"]

    pair = [_make_synthetic_job(f"j-{i}", dict.fromkeys(WORKLOAD_NAMES, raw[i])) for i in range(2)]
    out_two = analyze_noise_campaign(pair, cluster_resamples=20, run_power_analysis=False)
    wb_two: Any = out_two["workloads"]["cpu_scalar_mix"]  # type: ignore[index]
    assert wb_two["inference_status"] == "estimable"
    part = wb_two["aa_calibration"]["job_level_independent_partitions"]
    assert part["status"] == "not_estimable"


def test_strict_integrity_rejects_bad_checks_arch_params_and_duplicates() -> None:
    rng = _rng(304)
    raw = _gen_hierarchical(rng, 2, 4, sigma_inter_log=0.05, sigma_intra_log=0.01)
    good = _make_synthetic_job(
        "good", dict.fromkeys(WORKLOAD_NAMES, raw[0]), run_id="99", job_index=0
    )

    bad_check = _make_synthetic_job(
        "bad-chk",
        dict.fromkeys(WORKLOAD_NAMES, raw[1]),
        run_id="99",
        job_index=1,
        check_ok=False,
    )
    with pytest.raises(ValueError, match=r"check_ok"):
        analyze_noise_campaign([good, bad_check])

    no_cs = _make_synthetic_job(
        "no-cs",
        dict.fromkeys(WORKLOAD_NAMES, raw[1]),
        run_id="99",
        job_index=1,
        checksum=None,
    )
    with pytest.raises(ValueError, match=r"checksum"):
        analyze_noise_campaign([good, no_cs])

    arm_job = _make_synthetic_job(
        "arm-0",
        dict.fromkeys(WORKLOAD_NAMES, raw[1]),
        run_id="99",
        job_index=1,
        architecture="arm64",
    )
    with pytest.raises(ValueError, match=r"arquitectura incompatible"):
        analyze_noise_campaign([good, arm_job])

    bad_param = _make_synthetic_job(
        "bad-p",
        dict.fromkeys(WORKLOAD_NAMES, raw[1]),
        run_id="99",
        job_index=1,
        metadata_overrides={"mem_stream_triad": {"passes": 5}},
    )
    with pytest.raises(ValueError, match=r"passes"):
        analyze_noise_campaign([good, bad_param])

    dup_run = _make_synthetic_job(
        "other-name", dict.fromkeys(WORKLOAD_NAMES, raw[1]), run_id="99", job_index=0
    )
    with pytest.raises(ValueError, match=r"GITHUB_RUN_ID"):
        analyze_noise_campaign([good, dup_run])


def test_power_config_validation_and_reps_per_job_behavior() -> None:
    with pytest.raises(ValueError, match=r"reps_per_job"):
        PowerAnalysisConfig(reps_per_job=0)
    with pytest.raises(ValueError, match=r"reps_per_job"):
        PowerAnalysisConfig(reps_per_job=-3)
    with pytest.raises(ValueError, match=r"reps_per_job"):
        PowerAnalysisConfig(reps_per_job=True)  # type: ignore[arg-type]

    zero_out = estimate_power_and_mde(sigma_inter_log=0.0, sigma_intra_log=0.0)
    assert zero_out["status"] == "not_estimable"

    cfg_small = PowerAnalysisConfig(
        effect_grid=(0.0, 0.05),
        paired_k_grid=(6,),
        independent_j_grid=(6,),
        trials=80,
        sign_flip_permutations=80,
        reps_per_job=2,
        independent_method="direct_median_mc",
        seed=401,
    )
    cfg_large = PowerAnalysisConfig(
        effect_grid=(0.0, 0.05),
        paired_k_grid=(6,),
        independent_j_grid=(6,),
        trials=80,
        sign_flip_permutations=80,
        reps_per_job=30,
        independent_method="asymptotic_normal_approx",
        seed=401,
    )
    r_small: Any = estimate_power_and_mde(
        sigma_inter_log=0.0, sigma_intra_log=0.05, config=cfg_small
    )
    r_large: Any = estimate_power_and_mde(
        sigma_inter_log=0.0, sigma_intra_log=0.05, config=cfg_large
    )
    assert r_small["reps_per_job"] == 2
    assert r_small["independent_method"] == "direct_median_mc"
    assert r_large["reps_per_job"] == 30
    assert r_large["independent_method"] == "asymptotic_normal_approx"
    assert r_large["asymptotic_eff_job_sd_log"] < r_small["asymptotic_eff_job_sd_log"]
    assert any("π/2" in a for a in r_small["assumptions"])
    indep_s = r_small["independent_design"]["curves_by_j_per_arm"]["6"][1]["power"]
    indep_l = r_large["independent_design"]["curves_by_j_per_arm"]["6"][1]["power"]
    assert indep_l > indep_s


def test_cpu_time_summary_detects_quantization_and_warnings() -> None:
    rng = _rng(305)
    raw = _gen_hierarchical(rng, 2, 6, sigma_inter_log=0.0, sigma_intra_log=0.15)
    jobs = [
        _make_synthetic_job(f"q-{i}", dict.fromkeys(WORKLOAD_NAMES, raw[i]), cpu_s_quantize_s=0.01)
        for i in range(2)
    ]
    out = analyze_noise_campaign(jobs, cluster_resamples=20, run_power_analysis=False)
    ct: Any = out["workloads"]["cpu_scalar_mix"]["cpu_time"]  # type: ignore[index]
    assert ct["primary_metric"] == "wall_s"
    assert ct["cpu_clock_source"] == "os.times() (user + system)"
    assert ct["clock_resolution_verified"] is False
    assert ct["clock_resolution_s"] is None
    assert ct["observed_min_step_s"] == pytest.approx(0.01, abs=1e-4)
    assert ct["inferred_quantization_step_s"] == pytest.approx(0.01, abs=1e-4)
    assert any("paso mínimo discreto observado" in w.lower() for w in ct["warnings"])
    assert any("hipótesis" in w for w in ct["warnings"])
    md = render_noise_markdown(out)
    assert "cpu_s" in md
    assert "Paso mín. obs. (ms)" in md
    assert "10.00" in md

    zero_jobs = [
        _make_synthetic_job(f"z-{i}", dict.fromkeys(WORKLOAD_NAMES, raw[i]), cpu_s_override=0.0)
        for i in range(2)
    ]
    z_out = analyze_noise_campaign(zero_jobs, cluster_resamples=20, run_power_analysis=False)
    z_ct: Any = z_out["workloads"]["cpu_scalar_mix"]["cpu_time"]  # type: ignore[index]
    assert z_ct["zero_count"] == z_ct["n_samples"]
    assert any("cpu_s == 0.0" in w for w in z_ct["warnings"])

    # Múltiplos de 20 ms: no afirmar resolución exacta del reloj.
    raw_20 = [[(0.02, 0.04), (0.06, 0.04)], [(0.02, 0.06), (0.04, 0.02)]]
    jobs_20 = [
        _make_synthetic_job(f"m20-{i}", dict.fromkeys(WORKLOAD_NAMES, raw_20[i])) for i in range(2)
    ]
    out_20 = analyze_noise_campaign(jobs_20, cluster_resamples=20, run_power_analysis=False)
    ct_20: Any = out_20["workloads"]["cpu_scalar_mix"]["cpu_time"]  # type: ignore[index]
    assert ct_20["observed_min_step_s"] == pytest.approx(0.02, abs=1e-6)
    assert ct_20["clock_resolution_verified"] is False
    assert ct_20["clock_resolution_s"] is None
    assert all("resolución exacta de 20" not in w.lower() for w in ct_20["warnings"])
    assert any("múltiplo de la resolución real" in w for w in ct_20["warnings"])


def test_b2_semantic_checksum_validation_positive_and_negative() -> None:
    rng = _rng(306)
    raw = _gen_hierarchical(rng, 2, 4, sigma_inter_log=0.02, sigma_intra_log=0.01)
    # Positivos con valores reales y tolerancia (.12e y < 1e-10).
    valid = [
        _make_synthetic_job(
            "ok-0",
            dict.fromkeys(WORKLOAD_NAMES, raw[0]),
            checksum_overrides={
                "mem_stream_triad": "1.464161727405e+07",
                "quantum_ref_rt": "0.999999999950000",
            },
        ),
        _make_synthetic_job("ok-1", dict.fromkeys(WORKLOAD_NAMES, raw[1])),
    ]
    res = analyze_noise_campaign(valid, cluster_resamples=20, run_power_analysis=False)
    assert res["n_independent_jobs"] == 2

    # Negativos con check_ok=True pero checksum manipulado/inválido en los 3 workloads.
    bad_cases = [
        ({"cpu_scalar_mix": "0x0000000000000000"}, r"expected_checksum"),
        ({"cpu_scalar_mix": "0x1234"}, r"expected_checksum"),
        ({"mem_stream_triad": "9.999999999999e+06"}, r"expected_sum"),
        ({"mem_stream_triad": "nan"}, r"no finito"),
        ({"mem_stream_triad": "inf"}, r"no finito"),
        ({"mem_stream_triad": "not-a-float"}, r"no numérico"),
        ({"quantum_ref_rt": "0.990000000000000"}, r"cuántico"),
        ({"quantum_ref_rt": "nan"}, r"no finito"),
    ]
    for override, pattern in bad_cases:
        bad_job = _make_synthetic_job(
            "tampered",
            dict.fromkeys(WORKLOAD_NAMES, raw[1]),
            check_ok=True,
            checksum_overrides=override,
        )
        with pytest.raises(ValueError, match=pattern):
            analyze_noise_campaign([valid[1], bad_job], run_power_analysis=False)

    # Metadatos esperados ausentes o inconsistentes.
    meta_cases = [
        ({"cpu_scalar_mix": {"expected_checksum": None}}, r"expected_checksum"),
        ({"mem_stream_triad": {"expected_sum": None}}, r"expected_sum"),
        ({"quantum_ref_rt": {"zero_key": "0000"}}, r"zero_key"),
        ({"quantum_ref_rt": {"engine": "aer"}}, r"engine"),
        ({"quantum_ref_rt": {"precision": "complex64"}}, r"precision"),
    ]
    for m_ov, pattern in meta_cases:
        bad_meta = _make_synthetic_job(
            "bad-meta", dict.fromkeys(WORKLOAD_NAMES, raw[1]), metadata_overrides=m_ov
        )
        with pytest.raises(ValueError, match=pattern):
            analyze_noise_campaign([valid[1], bad_meta], run_power_analysis=False)


def test_i1_sample_adequacy_levels_and_strata_vs_global() -> None:
    rng = _rng(307)
    raw = _gen_hierarchical(rng, 14, 4, sigma_inter_log=0.02, sigma_intra_log=0.01)

    cases = [
        (2, "exploratory", False),
        (4, "exploratory", False),
        (9, "exploratory", False),
        (10, "meets_min_10_jobs", True),
    ]
    for n_jobs, exp_level, exp_meets in cases:
        jobs = [
            _make_synthetic_job(f"j-{i}", dict.fromkeys(WORKLOAD_NAMES, raw[i]))
            for i in range(n_jobs)
        ]
        out = analyze_noise_campaign(jobs, cluster_resamples=20, run_power_analysis=False)
        adq: Any = out["r07_sample_adequacy"]
        wb: Any = out["workloads"]["cpu_scalar_mix"]  # type: ignore[index]
        assert adq["global_evidence_level"] == exp_level
        assert adq["global_meets_min_10_jobs"] is exp_meets
        assert wb["computationally_estimable"] is True
        assert wb["evidence_level"] == exp_level
        assert wb["meets_min_10_jobs"] is exp_meets
        if n_jobs == 4:
            part_4 = wb["aa_calibration"]["job_level_independent_partitions"]
            assert part_4["status"] == "not_estimable"
            assert part_4["can_reject_at_alpha"] is False
            assert part_4["min_attainable_p"] >= 0.05

    # 10 globales repartidos 5 + 5: global >= 10, pero ningún estrato >= 10.
    split_5_5 = [
        _make_synthetic_job(
            f"a-{i}", dict.fromkeys(WORKLOAD_NAMES, raw[i]), cpu_model="AMD EPYC 9V45"
        )
        for i in range(5)
    ] + [
        _make_synthetic_job(
            f"b-{i}",
            dict.fromkeys(WORKLOAD_NAMES, raw[5 + i]),
            cpu_model="Intel(R) Xeon(R) 6973P-C",
        )
        for i in range(5)
    ]
    out_5_5 = analyze_noise_campaign(split_5_5, cluster_resamples=20, run_power_analysis=False)
    adq_5_5: Any = out_5_5["r07_sample_adequacy"]
    pw_5_5 = adq_5_5["per_workload"]["cpu_scalar_mix"]
    assert adq_5_5["global_meets_min_10_jobs"] is True
    assert pw_5_5["any_stratum_meets_min_10_jobs"] is False
    assert pw_5_5["warning"] is not None
    wb_5_5: Any = out_5_5["workloads"]["cpu_scalar_mix"]  # type: ignore[index]
    for st in wb_5_5["strata"].values():
        assert st["evidence_level"] == "exploratory"
        assert st["meets_min_10_jobs"] is False
    md_5_5 = render_noise_markdown(out_5_5)
    assert "meets_min_10_jobs" in md_5_5
    assert "exploratory" in md_5_5

    # 14 globales repartidos 10 + 4: un estrato cumple >= 10 y el otro es exploratorio.
    split_10_4 = [
        _make_synthetic_job(
            f"a-{i}", dict.fromkeys(WORKLOAD_NAMES, raw[i]), cpu_model="AMD EPYC 9V45"
        )
        for i in range(10)
    ] + [
        _make_synthetic_job(
            f"b-{i}",
            dict.fromkeys(WORKLOAD_NAMES, raw[10 + i]),
            cpu_model="Intel(R) Xeon(R) 6973P-C",
        )
        for i in range(4)
    ]
    out_10_4 = analyze_noise_campaign(split_10_4, cluster_resamples=20, run_power_analysis=False)
    strata_10_4: Any = out_10_4["workloads"]["cpu_scalar_mix"]["strata"]  # type: ignore[index]
    assert strata_10_4["AMD EPYC 9V45 | cpu-bound"]["evidence_level"] == "meets_min_10_jobs"
    assert strata_10_4["Intel(R) Xeon(R) 6973P-C | cpu-bound"]["evidence_level"] == "exploratory"


def test_i2_warmup_and_repetitions_homogeneity() -> None:
    rng = _rng(308)
    raw = _gen_hierarchical(rng, 2, 6, sigma_inter_log=0.02, sigma_intra_log=0.01)
    ok_jobs = [
        _make_synthetic_job(f"h-{i}", dict.fromkeys(WORKLOAD_NAMES, raw[i]), warmup=2)
        for i in range(2)
    ]
    out = analyze_noise_campaign(ok_jobs, cluster_resamples=20, run_power_analysis=False)
    assert out["warmup"] == 2
    assert out["repetitions_per_arm"] == 6

    w_mismatch = _make_synthetic_job("w-1", dict.fromkeys(WORKLOAD_NAMES, raw[1]), warmup=1)
    with pytest.raises(ValueError, match=r"warmup incompatible"):
        analyze_noise_campaign([ok_jobs[0], w_mismatch], run_power_analysis=False)

    raw_small = _gen_hierarchical(rng, 1, 3, sigma_inter_log=0.02, sigma_intra_log=0.01)
    k_mismatch = _make_synthetic_job("k-3", dict.fromkeys(WORKLOAD_NAMES, raw_small[0]), warmup=2)
    with pytest.raises(ValueError, match=r"repetitions incompatible"):
        analyze_noise_campaign([ok_jobs[0], k_mismatch], run_power_analysis=False)

    bad_declared = _make_synthetic_job(
        "k-bad", dict.fromkeys(WORKLOAD_NAMES, raw[1]), warmup=2, repetitions_override=8
    )
    with pytest.raises(ValueError, match=r"len\(paired_samples\)"):
        analyze_noise_campaign([bad_declared], run_power_analysis=False)


def test_m1_edge_cases_warmup_arch_cpu_and_params() -> None:
    rng = _rng(309)
    raw = _gen_hierarchical(rng, 2, 4, sigma_inter_log=0.02, sigma_intra_log=0.01)
    good = _make_synthetic_job("good", dict.fromkeys(WORKLOAD_NAMES, raw[0]), warmup=1)
    good_no_w = _make_synthetic_job("good0", dict.fromkeys(WORKLOAD_NAMES, raw[0]), warmup=0)

    # warmup_samples con check_ok=False y sin checksum.
    bad_w_ok: Any = _make_synthetic_job("bw-ok", dict.fromkeys(WORKLOAD_NAMES, raw[1]), warmup=1)
    bad_w_ok["workloads"]["cpu_scalar_mix"]["warmup_samples"][0]["arm_a"]["check_ok"] = False
    with pytest.raises(ValueError, match=r"check_ok"):
        analyze_noise_campaign([good, bad_w_ok], run_power_analysis=False)

    bad_w_cs: Any = _make_synthetic_job("bw-cs", dict.fromkeys(WORKLOAD_NAMES, raw[1]), warmup=1)
    del bad_w_cs["workloads"]["cpu_scalar_mix"]["warmup_samples"][0]["arm_b"]["checksum"]
    with pytest.raises(ValueError, match=r"checksum"):
        analyze_noise_campaign([good, bad_w_cs], run_power_analysis=False)

    # Discrepancia os.machine vs ci.RUNNER_ARCH y arquitectura ausente.
    arch_diff = _make_synthetic_job(
        "ad", dict.fromkeys(WORKLOAD_NAMES, raw[1]), architecture="x86_64", ci_runner_arch="ARM64"
    )
    with pytest.raises(ValueError, match=r"discrepancia de arquitectura"):
        analyze_noise_campaign([good_no_w, arch_diff], run_power_analysis=False)

    no_arch = _make_synthetic_job(
        "na", dict.fromkeys(WORKLOAD_NAMES, raw[1]), architecture="unknown"
    )
    with pytest.raises(ValueError, match=r"arquitectura ausente"):
        analyze_noise_campaign([no_arch], run_power_analysis=False)

    # cpu_s negativo, NaN y ausente.
    for bad_cpu in (-0.01, float("nan"), None):
        j_cpu: Any = _make_synthetic_job("jc", dict.fromkeys(WORKLOAD_NAMES, raw[1]))
        arm_a = j_cpu["workloads"]["cpu_scalar_mix"]["paired_samples"][0]["arm_a"]
        if bad_cpu is None:
            del arm_a["cpu_s"]
        else:
            arm_a["cpu_s"] = bad_cpu
        with pytest.raises(ValueError, match=r"cpu_s"):
            analyze_noise_campaign([good_no_w, j_cpu], run_power_analysis=False)

    # workload_class ausente o inválido en mem_stream_triad.
    for bad_cls in ("", "invalid-class"):
        j_cls = _make_synthetic_job(
            "jcls",
            dict.fromkeys(WORKLOAD_NAMES, raw[1]),
            metadata_overrides={"mem_stream_triad": {"workload_class": bad_cls}},
        )
        with pytest.raises(ValueError, match=r"workload_class"):
            analyze_noise_campaign([good_no_w, j_cls], run_power_analysis=False)

    # Diferencias entre jobs en iterations, working_set_bytes, num_qubits y layers.
    param_cases = [
        ({"cpu_scalar_mix": {"iterations": 100_000}}, r"iterations"),
        ({"mem_stream_triad": {"working_set_bytes": 64 * 1024 * 1024}}, r"working_set_bytes"),
        ({"quantum_ref_rt": {"num_qubits": 10, "zero_key": "0" * 10}}, r"num_qubits"),
        ({"quantum_ref_rt": {"layers": 20}}, r"layers"),
    ]
    for m_ov, pattern in param_cases:
        j_p = _make_synthetic_job(
            "jp", dict.fromkeys(WORKLOAD_NAMES, raw[1]), metadata_overrides=m_ov
        )
        with pytest.raises(ValueError, match=pattern):
            analyze_noise_campaign([good_no_w, j_p], run_power_analysis=False)


def test_llc_unverified_classification_and_coherence() -> None:
    verified = _make_verified_sysfs_cache(32 * 1024 * 1024, "32768K")
    assert classify_memory_workload(64 * 1024 * 1024, verified) == "main-memory-exceeding-llc"
    assert classify_memory_workload(32 * 1024 * 1024, verified) == "streaming-memory workload"
    assert classify_memory_workload(16 * 1024 * 1024, verified) == "streaming-memory workload"
    assert (
        classify_memory_workload(128 * 1024 * 1024, {"source": "sysfs", "llc_bytes": None})
        == "llc-unverified"
    )
    assert (
        classify_memory_workload(128 * 1024 * 1024, {"source": "unavailable", "llc_bytes": 32})
        == "llc-unverified"
    )
    for bad_llc in (0, -1024, "32M", True):
        assert (
            classify_memory_workload(
                128 * 1024 * 1024,
                {"source": "sysfs", "llc_bytes": bad_llc},  # type: ignore[dict-item]
            )
            == "llc-unverified"
        )

    rng = _rng(310)
    raw = _gen_hierarchical(rng, 4, 4, sigma_inter_log=0.02, sigma_intra_log=0.01)
    # Incoherente: LLC ausente pero metadata declara streaming-memory workload.
    bad_unv = _make_synthetic_job(
        "unv-fake",
        dict.fromkeys(WORKLOAD_NAMES, raw[0]),
        workload_classes={"mem_stream_triad": "streaming-memory workload"},
        cpu_cache_override={"source": "unavailable", "entries": [], "llc_bytes": None},
    )
    with pytest.raises(ValueError, match=r"unv-fake.*incoherente"):
        analyze_noise_campaign([bad_unv], run_power_analysis=False)

    # Incoherente: LLC 480 MiB pero metadata declara main-memory-exceeding-llc.
    bad_hi = _make_synthetic_job(
        "hi-fake",
        dict.fromkeys(WORKLOAD_NAMES, raw[1]),
        workload_classes={"mem_stream_triad": "main-memory-exceeding-llc"},
        cpu_cache_override=_make_verified_sysfs_cache(480 * 1024 * 1024, "491520K"),
    )
    with pytest.raises(ValueError, match=r"hi-fake.*incoherente"):
        analyze_noise_campaign([bad_hi], run_power_analysis=False)

    # Separación real: llc-unverified no se mezcla con streaming-memory workload.
    mixed = [
        _make_synthetic_job(
            f"u-{i}",
            dict.fromkeys(WORKLOAD_NAMES, raw[i]),
            workload_classes={"mem_stream_triad": "llc-unverified"},
        )
        for i in range(2)
    ] + [
        _make_synthetic_job(
            f"s-{i}",
            dict.fromkeys(WORKLOAD_NAMES, raw[2 + i]),
            workload_classes={"mem_stream_triad": "streaming-memory workload"},
        )
        for i in range(2)
    ]
    out = analyze_noise_campaign(mixed, cluster_resamples=20, run_power_analysis=False)
    mem: Any = out["workloads"]["mem_stream_triad"]  # type: ignore[index]
    assert mem["is_homogeneous"] is False
    assert mem["inference_status"] == "not_estimable"
    assert mem["strata"]["AMD EPYC 7763 | llc-unverified"]["llc_unverified_note"] is not None
    assert any("llc-unverified" in lim for lim in out["limitations"])  # type: ignore[union-attr]


def test_cpu_model_missing_empty_or_whitespace_rejected() -> None:
    rng = _rng(311)
    raw = _gen_hierarchical(rng, 2, 4, sigma_inter_log=0.02, sigma_intra_log=0.01)
    for bad_model in ("MISSING", None, "", "   "):
        bad = _make_synthetic_job(
            "bad-cpu",
            dict.fromkeys(WORKLOAD_NAMES, raw[0]),
            cpu_model_override=bad_model,
        )
        with pytest.raises(ValueError, match=r"bad-cpu.*environment\.cpu\.model"):
            analyze_noise_campaign([bad], run_power_analysis=False)


def test_quantum_engine_and_precision_mandatory() -> None:
    rng = _rng(312)
    raw = _gen_hierarchical(rng, 1, 4, sigma_inter_log=0.02, sigma_intra_log=0.01)
    for field, value in (
        ("engine", "MISSING"),
        ("engine", None),
        ("engine", "aer"),
        ("precision", "MISSING"),
        ("precision", None),
        ("precision", "complex64"),
    ):
        job: Any = _make_synthetic_job("q-bad", dict.fromkeys(WORKLOAD_NAMES, raw[0]))
        meta = job["workloads"]["quantum_ref_rt"]["metadata"]
        if value == "MISSING":
            del meta[field]
        else:
            meta[field] = value
        with pytest.raises(ValueError, match=rf"metadata\.{field}"):
            analyze_noise_campaign([job], run_power_analysis=False)


def test_wall_clock_info_capture_and_backwards_compatibility() -> None:
    info = capture_wall_clock_info()
    assert float(info["clock_resolution_s"]) > 0.0  # type: ignore[arg-type]
    assert isinstance(info["clock_implementation"], str)
    assert info["clock_implementation"]

    rng = _rng(313)
    raw = _gen_hierarchical(rng, 2, 4, sigma_inter_log=0.02, sigma_intra_log=0.01)
    legacy = [
        _make_synthetic_job(f"leg-{i}", dict.fromkeys(WORKLOAD_NAMES, raw[i])) for i in range(2)
    ]
    out_leg = analyze_noise_campaign(legacy, cluster_resamples=20, run_power_analysis=False)
    assert out_leg["wall_clock_info"]["status"] == "not_recorded"  # type: ignore[index]

    with_wc = [
        _make_synthetic_job(f"wc-{i}", dict.fromkeys(WORKLOAD_NAMES, raw[i]), wall_clock=info)
        for i in range(2)
    ]
    out_wc = analyze_noise_campaign(with_wc, cluster_resamples=20, run_power_analysis=False)
    assert out_wc["wall_clock_info"]["status"] == "recorded"  # type: ignore[index]


def test_llc_provenance_requires_sysfs_and_clean_reason() -> None:
    ws = 128 * 1024 * 1024
    llc_32m = 32 * 1024 * 1024

    # 1. Sin campo source -> llc-unverified.
    assert classify_memory_workload(ws, {"llc_bytes": llc_32m}) == "llc-unverified"
    # 2. source=None -> llc-unverified.
    assert classify_memory_workload(ws, {"source": None, "llc_bytes": llc_32m}) == "llc-unverified"
    # 3. source="unknown" -> llc-unverified.
    assert (
        classify_memory_workload(ws, {"source": "unknown", "llc_bytes": llc_32m})
        == "llc-unverified"
    )
    # 4. source="sysfs" con unverified_reason no vacío -> llc-unverified.
    err_cache = _make_verified_sysfs_cache(llc_32m, "32768K")
    err_cache["unverified_reason"] = "read error"
    assert classify_memory_workload(ws, err_cache) == "llc-unverified"
    # 5. source="sysfs" con unverified_reason=None (y vacío/espacios) -> verificada.
    for clean_reason in (None, "", "   "):
        ok_cache = _make_verified_sysfs_cache(llc_32m, "32768K")
        ok_cache["unverified_reason"] = clean_reason
        assert classify_memory_workload(ws, ok_cache) == "main-memory-exceeding-llc"
        assert classify_memory_workload(llc_32m, ok_cache) == "streaming-memory workload"
        assert classify_memory_workload(16 * 1024 * 1024, ok_cache) == "streaming-memory workload"

    # 6. Job con llc_bytes positivo pero sin source y clase declarada -> rechazado.
    rng = _rng(314)
    raw = _gen_hierarchical(rng, 1, 4, sigma_inter_log=0.02, sigma_intra_log=0.01)
    bad_no_src = _make_synthetic_job(
        "no-src-llc",
        dict.fromkeys(WORKLOAD_NAMES, raw[0]),
        workload_classes={"mem_stream_triad": "main-memory-exceeding-llc"},
        cpu_cache_override={"llc_bytes": llc_32m},
    )
    with pytest.raises(ValueError, match=r"no-src-llc.*llc-unverified"):
        analyze_noise_campaign([bad_no_src], run_power_analysis=False)


def test_capture_cpu_cache_rejects_incomplete_and_instruction_only(tmp_path: Path) -> None:
    ws = 128 * 1024 * 1024

    # Auditoría capture_cpu_cache: index3 incompleto no debe promover L2 como LLC verificada.
    partial = tmp_path / "partial_sysfs"
    for name, level, ctype, size in (
        ("index0", "1", "Data", "48K"),
        ("index2", "2", "Unified", "1024K"),
    ):
        d = partial / name
        d.mkdir(parents=True)
        (d / "level").write_text(f"{level}\n", encoding="utf-8")
        (d / "type").write_text(f"{ctype}\n", encoding="utf-8")
        (d / "size").write_text(f"{size}\n", encoding="utf-8")
    idx3 = partial / "index3"
    idx3.mkdir(parents=True)
    (idx3 / "level").write_text("3\n", encoding="utf-8")
    (idx3 / "type").write_text("Unified\n", encoding="utf-8")
    cache_partial = capture_cpu_cache(partial)
    assert cache_partial["llc_bytes"] is None
    assert "index3" in str(cache_partial["unverified_reason"])
    assert classify_memory_workload(ws, cache_partial) == "llc-unverified"

    # Tamaño 0K en index3 también invalida la LLC en lugar de promover L2.
    (idx3 / "size").write_text("0K\n", encoding="utf-8")
    cache_zero = capture_cpu_cache(partial)
    assert cache_zero["llc_bytes"] is None
    assert "index3" in str(cache_zero["unverified_reason"])
    assert classify_memory_workload(ws, cache_zero) == "llc-unverified"

    # Entrada solo de instrucciones no se toma como LLC de datos/unificada.
    instr_only = tmp_path / "instr_only"
    idx_i = instr_only / "index0"
    idx_i.mkdir(parents=True)
    (idx_i / "level").write_text("1\n", encoding="utf-8")
    (idx_i / "type").write_text("Instruction\n", encoding="utf-8")
    (idx_i / "size").write_text("32K\n", encoding="utf-8")
    cache_instr = capture_cpu_cache(instr_only)
    assert cache_instr["llc_bytes"] is None
    assert cache_instr["unverified_reason"] is not None
    assert classify_memory_workload(ws, cache_instr) == "llc-unverified"

    # Directorio existente vacío y directorio inexistente -> unavailable + llc-unverified.
    empty_dir = tmp_path / "empty_sysfs"
    empty_dir.mkdir()
    for missing_or_empty in (empty_dir, tmp_path / "does_not_exist"):
        cache_unav = capture_cpu_cache(missing_or_empty)
        assert cache_unav["source"] == "unavailable"
        assert cache_unav["llc_bytes"] is None
        assert cache_unav["unverified_reason"] is not None
        assert classify_memory_workload(ws, cache_unav) == "llc-unverified"


def test_llc_entries_validation_rejects_missing_empty_malformed_and_mismatched() -> None:
    ws = 128 * 1024 * 1024
    llc_32m = 32 * 1024 * 1024

    def _sysfs(entries: Any, *, llc: int = llc_32m) -> dict[str, JSONValue]:
        return {"source": "sysfs", "entries": entries, "llc_bytes": llc, "unverified_reason": None}

    # Caso reproducido: entries=[] con source="sysfs", llc_bytes positivo y sin razón.
    assert classify_memory_workload(ws, _sysfs([])) == "llc-unverified"
    # entries ausente y tipos no secuencia.
    no_entries: dict[str, JSONValue] = {
        "source": "sysfs",
        "llc_bytes": llc_32m,
        "unverified_reason": None,
    }
    assert classify_memory_workload(ws, no_entries) == "llc-unverified"
    for bad_entries in (None, "index0", 123, {"level": 3}):
        assert classify_memory_workload(ws, _sysfs(bad_entries)) == "llc-unverified"

    # Entradas malformadas, nivel/tipo/tamaño inválidos, size_raw incoherente y solo Instruction.
    invalid_cases: list[list[JSONValue]] = [
        ["bad"],
        [{}],
        [None],
        [{"level": True, "type": "Unified", "size_bytes": llc_32m}],
        [{"level": 0, "type": "Unified", "size_bytes": llc_32m}],
        [{"level": -1, "type": "Unified", "size_bytes": llc_32m}],
        [{"level": "3", "type": "Unified", "size_bytes": llc_32m}],
        [{"level": None, "type": "Unified", "size_bytes": llc_32m}],
        [{"level": 3, "type": "Unknown", "size_bytes": llc_32m}],
        [{"level": 3, "type": "data", "size_bytes": llc_32m}],
        [{"level": 3, "type": "", "size_bytes": llc_32m}],
        [{"level": 3, "type": None, "size_bytes": llc_32m}],
        [{"level": 3, "type": "Unified", "size_bytes": 0}],
        [{"level": 3, "type": "Unified", "size_bytes": -1024}],
        [{"level": 3, "type": "Unified", "size_bytes": True}],
        [{"level": 3, "type": "Unified", "size_bytes": "32M"}],
        [{"level": 3, "type": "Unified", "size_bytes": None}],
        [{"level": 3, "type": "Unified", "size_raw": "16M", "size_bytes": llc_32m}],
        [
            {"level": 1, "type": "Instruction", "size_raw": "32K", "size_bytes": 32768},
            {"level": 2, "type": "Instruction", "size_raw": "32M", "size_bytes": llc_32m},
        ],
        [
            {"level": 3, "type": "Unified", "size_raw": "32768K", "size_bytes": llc_32m},
            {"level": 2, "type": "Unified", "size_raw": None, "size_bytes": None},
        ],
    ]
    for bad in invalid_cases:
        assert classify_memory_workload(ws, _sysfs(bad)) == "llc-unverified"

    # llc_bytes resumido incoherente con la entrada Data/Unified del nivel más alto.
    valid_entries = _make_verified_sysfs_cache(llc_32m, "32768K")["entries"]
    assert classify_memory_workload(ws, _sysfs(valid_entries, llc=64 * 1024 * 1024)) == (
        "llc-unverified"
    )


def test_llc_entries_valid_multilevel_smoke_compatible_and_campaign_rejection() -> None:
    ws = 134217720
    # Varios niveles y varias entradas en el nivel más alto: toma max(Data, Unified).
    multilevel: dict[str, JSONValue] = {
        "source": "sysfs",
        "entries": [
            {"index": "index0", "level": 1, "type": "Data", "size_raw": "48K", "size_bytes": 49152},
            {
                "index": "index1",
                "level": 1,
                "type": "Instruction",
                "size_raw": "64K",
                "size_bytes": 65536,
            },
            {
                "index": "index2",
                "level": 3,
                "type": "Instruction",
                "size_raw": "64M",
                "size_bytes": 67108864,
            },
            {
                "index": "index3",
                "level": 3,
                "type": "Data",
                "size_raw": "16M",
                "size_bytes": 16777216,
            },
            {
                "index": "index4",
                "level": 3,
                "type": "Unified",
                "size_raw": "32M",
                "size_bytes": 33554432,
            },
        ],
        "llc_bytes": 33554432,
        "unverified_reason": None,
    }
    assert classify_memory_workload(ws, multilevel) == "main-memory-exceeding-llc"

    # Esquemas compatibles con Smoke #1 y Smoke #2 (sin unverified_reason explícito).
    smoke1: dict[str, JSONValue] = {
        "source": "sysfs",
        "entries": [
            {"index": "index0", "level": 1, "type": "Data", "size_raw": "48K", "size_bytes": 49152},
            {
                "index": "index1",
                "level": 1,
                "type": "Instruction",
                "size_raw": "32K",
                "size_bytes": 32768,
            },
            {
                "index": "index2",
                "level": 2,
                "type": "Unified",
                "size_raw": "1024K",
                "size_bytes": 1048576,
            },
            {
                "index": "index3",
                "level": 3,
                "type": "Unified",
                "size_raw": "32768K",
                "size_bytes": 33554432,
            },
        ],
        "llc_bytes": 33554432,
    }
    smoke2: dict[str, JSONValue] = {
        "source": "sysfs",
        "entries": [
            {"index": "index0", "level": 1, "type": "Data", "size_raw": "48K", "size_bytes": 49152},
            {
                "index": "index1",
                "level": 1,
                "type": "Instruction",
                "size_raw": "64K",
                "size_bytes": 65536,
            },
            {
                "index": "index2",
                "level": 2,
                "type": "Unified",
                "size_raw": "2048K",
                "size_bytes": 2097152,
            },
            {
                "index": "index3",
                "level": 3,
                "type": "Unified",
                "size_raw": "491520K",
                "size_bytes": 503316480,
            },
        ],
        "llc_bytes": 503316480,
    }
    assert classify_memory_workload(ws, smoke1) == "main-memory-exceeding-llc"
    assert classify_memory_workload(ws, smoke2) == "streaming-memory workload"

    rng = _rng(315)
    raw = _gen_hierarchical(rng, 2, 4, sigma_inter_log=0.02, sigma_intra_log=0.01)
    # Job válido compatible con Smoke #1 se acepta y conserva su estrato.
    ok_job = _make_synthetic_job(
        "smoke1-ok",
        dict.fromkeys(WORKLOAD_NAMES, raw[0]),
        workload_classes={"mem_stream_triad": "main-memory-exceeding-llc"},
        cpu_cache_override=smoke1,
    )
    ok_out = analyze_noise_campaign([ok_job], cluster_resamples=20, run_power_analysis=False)
    mem_out: Any = ok_out["workloads"]["mem_stream_triad"]  # type: ignore[index]
    assert "AMD EPYC 7763 | main-memory-exceeding-llc" in mem_out["strata"]

    # Campaña rechaza entries=[] aunque workload_class coincida con el resumen falso.
    fake_empty = _make_synthetic_job(
        "empty-entries-fake",
        dict.fromkeys(WORKLOAD_NAMES, raw[1]),
        workload_classes={"mem_stream_triad": "main-memory-exceeding-llc"},
        cpu_cache_override={
            "source": "sysfs",
            "entries": [],
            "llc_bytes": 33554432,
            "unverified_reason": None,
        },
    )
    with pytest.raises(ValueError, match=r"empty-entries-fake.*llc-unverified"):
        analyze_noise_campaign([fake_empty], run_power_analysis=False)

    # Campaña rechaza entries válidas de 480 MiB cuando llc_bytes resume 32 MiB.
    mismatch_cache = _make_verified_sysfs_cache(480 * 1024 * 1024, "491520K")
    mismatch_cache["llc_bytes"] = 33554432
    fake_mismatch = _make_synthetic_job(
        "mismatch-llc-fake",
        dict.fromkeys(WORKLOAD_NAMES, raw[1]),
        workload_classes={"mem_stream_triad": "main-memory-exceeding-llc"},
        cpu_cache_override=mismatch_cache,
    )
    with pytest.raises(ValueError, match=r"mismatch-llc-fake.*llc-unverified"):
        analyze_noise_campaign([fake_mismatch], run_power_analysis=False)


def _make_campaign_job(
    idx: int,
    pairs: list[tuple[float, float]],
    *,
    run_id: str = "500001",
    run_attempt: str = "1",
    git_sha: str = "a" * 40,
    image_version: str = "20261214.36.1",
    root_seed: int = 170001,
    job_seed_override: int | None = None,
) -> dict[str, JSONValue]:
    return _make_synthetic_job(
        f"job-{idx:02d}",
        dict.fromkeys(WORKLOAD_NAMES, pairs),
        job_index=idx,
        run_id=run_id,
        run_attempt=run_attempt,
        git_sha=git_sha,
        image_version=image_version,
        captured_at=f"2026-12-21T12:{idx:02d}:00.000000Z",
        root_seed=root_seed,
        job_seed_override=job_seed_override,
    )


def test_c1_campaign_completeness_20_of_20_and_18_of_20_diagnostic() -> None:
    rng = _rng(501)
    raw = _gen_hierarchical(rng, 21, 6, sigma_inter_log=0.02, sigma_intra_log=0.01)
    jobs_20 = [_make_campaign_job(i, raw[i]) for i in range(20)]

    out_ok = analyze_noise_campaign(
        jobs_20,
        expected_jobs=20,
        expected_run_id="500001",
        expected_run_attempt="1",
        expected_git_sha="a" * 40,
        expected_root_seed=170001,
        measure_result="success",
        cluster_resamples=20,
        run_power_analysis=False,
    )
    prov_ok: Any = out_ok["campaign_provenance"]
    assert prov_ok["expected_jobs"] == 20
    assert prov_ok["received_jobs"] == 20
    assert prov_ok["missing_job_indices"] == []
    assert prov_ok["extra_job_indices"] == []
    assert prov_ok["completeness_status"] == "complete"
    assert prov_ok["scientific_campaign_valid"] is True
    assert prov_ok["capture_window_utc"]["start"] == "2026-12-21T12:00:00.000000Z"
    assert prov_ok["capture_window_utc"]["end"] == "2026-12-21T12:19:00.000000Z"
    adq_ok: Any = out_ok["r07_sample_adequacy"]
    assert adq_ok["global_evidence_level"] == "meets_min_10_jobs"
    assert adq_ok["campaign_complete"] is True

    # Campaña 18/20: rechaza por defecto y en modo diagnóstico nunca marca meets_min_10_jobs.
    jobs_18 = [_make_campaign_job(i, raw[i]) for i in range(20) if i not in (3, 17)]
    with pytest.raises(ValueError, match=r"missing=\[3, 17\]"):
        analyze_noise_campaign(jobs_18, expected_jobs=20, run_power_analysis=False)

    diag = analyze_noise_campaign(
        jobs_18,
        expected_jobs=20,
        measure_result="failure",
        allow_incomplete=True,
        cluster_resamples=20,
        run_power_analysis=False,
    )
    prov_d: Any = diag["campaign_provenance"]
    adq_d: Any = diag["r07_sample_adequacy"]
    assert prov_d["completeness_status"] == "incomplete_diagnostic"
    assert prov_d["scientific_campaign_valid"] is False
    assert prov_d["missing_job_indices"] == [3, 17]
    assert adq_d["global_evidence_level"] == "incomplete_campaign_diagnostic"
    assert adq_d["global_meets_min_10_jobs"] is False
    assert adq_d["raw_meets_min_10_jobs"] is True
    assert "incomplete_diagnostic" in render_noise_markdown(diag)


def test_c1_rejects_extra_indices_mixed_runs_seeds_sha_and_image() -> None:
    rng = _rng(502)
    raw = _gen_hierarchical(rng, 4, 6, sigma_inter_log=0.02, sigma_intra_log=0.01)
    j0 = _make_campaign_job(0, raw[0])
    j1 = _make_campaign_job(1, raw[1])

    with pytest.raises(ValueError, match=r"extra=\[2\]"):
        analyze_noise_campaign(
            [j0, _make_campaign_job(2, raw[2])], expected_jobs=2, run_power_analysis=False
        )
    with pytest.raises(ValueError, match=r"GITHUB_RUN_ID incompatible"):
        analyze_noise_campaign(
            [j0, _make_campaign_job(1, raw[1], run_id="999")], run_power_analysis=False
        )
    with pytest.raises(ValueError, match=r"GITHUB_RUN_ATTEMPT='2' no coincide"):
        analyze_noise_campaign(
            [j0, _make_campaign_job(1, raw[1], run_attempt="2")],
            expected_run_attempt="1",
            run_power_analysis=False,
        )
    with pytest.raises(ValueError, match=r"root_seed incompatible"):
        analyze_noise_campaign(
            [j0, _make_campaign_job(1, raw[1], root_seed=999999)], run_power_analysis=False
        )
    with pytest.raises(ValueError, match=r"job_seed inválido"):
        analyze_noise_campaign(
            [j0, _make_campaign_job(1, raw[1], job_seed_override=12345)], run_power_analysis=False
        )
    with pytest.raises(ValueError, match=r"git\.sha incompatible"):
        analyze_noise_campaign(
            [j0, _make_campaign_job(1, raw[1], git_sha="b" * 40)], run_power_analysis=False
        )
    # Permite multi-run únicamente cuando se solicita explícitamente.
    multi = analyze_noise_campaign(
        [j0, _make_campaign_job(1, raw[1], run_id="999", run_attempt="2")],
        allow_multi_run=True,
        cluster_resamples=20,
        run_power_analysis=False,
    )
    prov_m: Any = multi["campaign_provenance"]
    assert prov_m["github_run_ids"] == ["500001", "999"]
    assert "allow_multi_run" not in str(j1)


def _load_cli() -> Any:
    spec = importlib.util.spec_from_file_location("runner_noise_cli", CLI)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _campaign(count: int, seed: int, **overrides: Any) -> list[dict[str, JSONValue]]:
    raw = _gen_hierarchical(_rng(seed), count, 6, sigma_inter_log=0.02, sigma_intra_log=0.01)
    return [_make_campaign_job(i, raw[i], **overrides) for i in range(count)]


def test_rerun_of_failed_jobs_completes_the_campaign() -> None:
    jobs = [*_campaign(4, 701)[:3], _campaign(4, 701, run_attempt="2")[3]]
    out = analyze_noise_campaign(
        jobs,
        expected_jobs=4,
        expected_run_id="500001",
        cluster_resamples=20,
        run_power_analysis=False,
    )
    prov: Any = out["campaign_provenance"]
    assert prov["completeness_status"] == "complete"
    assert prov["github_run_attempts"] == ["1", "2"]


def test_mixed_runner_images_are_analyzed_in_separate_strata() -> None:
    jobs = [*_campaign(5, 702)[:3], *_campaign(5, 702, image_version="20261215.99.0")[3:]]
    out = analyze_noise_campaign(
        jobs, expected_jobs=5, cluster_resamples=20, run_power_analysis=False
    )
    prov: Any = out["campaign_provenance"]
    assert prov["scientific_campaign_valid"] is True
    assert prov["image_versions"] == ["ubuntu26 (20261214.36.1)", "ubuntu26 (20261215.99.0)"]
    wb: Any = out["workloads"]["cpu_scalar_mix"]  # type: ignore[index]
    assert {s["runner_image"]: s["n_jobs"] for s in wb["strata"].values()} == {
        "ubuntu26 (20261214.36.1)": 3,
        "ubuntu26 (20261215.99.0)": 2,
    }
    assert wb["is_homogeneous"] is False
    assert wb["inference_status"] == "not_estimable"


def test_multi_run_accepts_overlapping_job_indices() -> None:
    jobs = [*_campaign(3, 703), *_campaign(3, 704, run_id="500002")]
    with pytest.raises(ValueError, match=r"duplicado"):
        analyze_noise_campaign(jobs, run_power_analysis=False)
    out = analyze_noise_campaign(
        jobs, allow_multi_run=True, cluster_resamples=20, run_power_analysis=False
    )
    wb: Any = out["workloads"]["cpu_scalar_mix"]  # type: ignore[index]
    ids = [row["job_id"] for row in wb["in_job_paired_aa"]]
    assert out["n_independent_jobs"] == 6
    assert len(set(ids)) == 6
    assert "500002/job-00" in ids
    # El mismo job del mismo run sigue sin poder contarse dos veces.
    with pytest.raises(ValueError, match=r"duplicado"):
        analyze_noise_campaign([jobs[0], jobs[0]], allow_multi_run=True, run_power_analysis=False)


def _run_partial_cli(tmp_path: Path, jobs: list[dict[str, JSONValue]]) -> tuple[int, Any, str]:
    for pos, job in enumerate(jobs):
        (tmp_path / f"job-{pos:02d}.json").write_text(json.dumps(job), encoding="utf-8")
    out_dir = tmp_path / "report"
    argv = ["analyze", str(tmp_path), "--out-dir", str(out_dir), "--allow-partial-report"]
    rc = _load_cli().main([*argv, "--expected-jobs", str(len(jobs)), "--power-trials", "2"])
    data = json.loads((out_dir / "analysis.json").read_text(encoding="utf-8"))
    return rc, data, (out_dir / "report.md").read_text(encoding="utf-8")


def test_partial_report_excludes_only_the_invalid_job(tmp_path: Path) -> None:
    jobs: Any = _campaign(4, 705)
    jobs[2]["workloads"]["cpu_scalar_mix"]["paired_samples"][0]["arm_a"]["check_ok"] = False
    rc, data, report = _run_partial_cli(tmp_path, jobs)
    prov = data["campaign_provenance"]
    assert rc == 1
    assert data["n_independent_jobs"] == 3
    assert prov["completeness_status"] == "incomplete_diagnostic"
    assert prov["missing_job_indices"] == [2]
    assert [row["job_id"] for row in prov["excluded_jobs"]] == ["job-02"]
    assert "check_ok" in report


def test_partial_report_survives_incompatible_jobs(tmp_path: Path) -> None:
    jobs = [_campaign(2, 706)[0], _campaign(2, 706, root_seed=9)[1]]
    rc, data, report = _run_partial_cli(tmp_path, jobs)
    assert rc == 1
    assert data["campaign_provenance"]["received_jobs"] == 2
    assert data["campaign_provenance"]["scientific_campaign_valid"] is False
    assert "root_seed incompatible" in report


def test_c1_cli_partial_report_and_workflow_completeness_gate(tmp_path: Path) -> None:
    rn_cli = _load_cli()

    empty_in = tmp_path / "empty"
    empty_in.mkdir()
    out_dir = tmp_path / "report"
    rc = rn_cli.main(
        [
            "analyze",
            str(empty_in),
            "--out-dir",
            str(out_dir),
            "--expected-jobs",
            "20",
            "--expected-run-id",
            "777",
            "--measure-result",
            "failure",
            "--allow-partial-report",
        ]
    )
    assert rc == 1
    data = json.loads((out_dir / "analysis.json").read_text(encoding="utf-8"))
    assert data["campaign_provenance"]["completeness_status"] == "incomplete_diagnostic"
    assert data["campaign_provenance"]["received_jobs"] == 0
    assert (out_dir / "report.md").is_file()

    wf_text = WORKFLOW.read_text(encoding="utf-8")
    assert "--expected-jobs" in wf_text
    assert "--expected-run-id" in wf_text
    # Relanzar solo los jobs fallidos debe poder completar la campaña.
    assert "--expected-run-attempt" not in wf_text
    assert "--allow-partial-report" in wf_text
    assert "Verificar completitud de la campaña R07" in wf_text


def test_c2_paired_power_uses_empirical_contrast_dispersion_under_drift() -> None:
    rng = _rng(601)
    # Deriva común por bloques ~0.20 en escala log y ruido residual independiente ~0.01.
    raw = _gen_hierarchical(
        rng,
        12,
        20,
        sigma_inter_log=0.05,
        sigma_intra_log=0.01,
        block_drift_log=0.20,
    )
    jobs = [_make_campaign_job(i, raw[i]) for i in range(12)]
    out = analyze_noise_campaign(
        jobs,
        root_seed=601,
        cluster_resamples=30,
        power_trials=120,
        power_sign_flip_permutations=150,
        run_power_analysis=True,
    )
    cpu: Any = out["workloads"]["cpu_scalar_mix"]  # type: ignore[index]
    s_intra = math.sqrt(cpu["variance_log"]["sigma_intra_sq"])
    pcs = cpu["paired_contrast_summary"]
    s_paired = pcs["sigma_paired_log"]
    assert s_intra > 0.14
    assert 0.006 <= s_paired <= 0.018
    assert s_paired < s_intra * 0.2

    pm = cpu["power_mde"]
    assert pm["paired_sigma_source"] == "empirical_paired_contrasts"
    assert pm["sign_flip_permutations"] == 150
    assert pm["sigma_paired_log"] == pytest.approx(s_paired, rel=1e-12)
    p20_5 = next(pt for pt in pm["paired_design"]["curves_by_k"]["20"] if pt["effect"] == 0.05)
    assert p20_5["power"] >= 0.90
    assert pm["paired_design"]["min_k_for_5pct"] is not None
    assert pm["paired_design"]["min_k_for_5pct"] <= 10
    # Un efecto real igual a min_effect se acepta ~50 % de las veces: el veredicto pide más.
    assert p20_5["prob_run_accept"] < 0.80
    assert pm["paired_design"]["mde_verdict_by_k"]["20"] == 0.08
    assert "8.00% (K=20)" in render_noise_markdown(out)
    assert pm["paired_design"]["empirical_residual_sensitivity"]["status"] == "estimable"


def test_i2_and_methodology_composite_decision_rule_and_mc_ci() -> None:
    assert PowerAnalysisConfig().trials == 500
    assert PowerAnalysisConfig().sign_flip_permutations == 500
    assert 5 not in PowerAnalysisConfig().paired_k_grid

    cfg = PowerAnalysisConfig(
        effect_grid=(0.0, 0.05, 0.10),
        paired_k_grid=(8, 12),
        independent_j_grid=(8,),
        trials=120,
        sign_flip_permutations=200,
        min_effect=0.05,
        seed=602,
    )
    # Fallback explícito cuando sigma_paired_log no se proporciona.
    out_fb: Any = estimate_power_and_mde(sigma_inter_log=0.04, sigma_intra_log=0.03, config=cfg)
    assert out_fb["paired_sigma_source"] == "fallback_unblocked_sigma_intra_log"
    assert any("ADVERTENCIA" in a for a in out_fb["assumptions"])
    pt = out_fb["paired_design"]["curves_by_k"]["12"][1]
    assert pt["mc_ci95"][0] <= pt["power"] <= pt["mc_ci95"][1]
    assert pt["prob_run_accept"] <= pt["power"]
    assert pt["prob_run_accept"] <= pt["prob_min_effect"]
    assert pt["prob_two_independent_runs"] == pytest.approx(pt["prob_run_accept"] ** 2, rel=1e-12)
    unc = out_fb["paired_design"]["mde_uncertainty_by_k"]["12"]["power"]
    assert isinstance(unc["mc_step_uncertain"], bool)

    # Estabilidad entre dos semillas distintas (las proporciones difieren <= margen MC).
    cfg2 = PowerAnalysisConfig(
        effect_grid=(0.0, 0.05, 0.10),
        paired_k_grid=(8, 12),
        independent_j_grid=(8,),
        trials=120,
        sign_flip_permutations=200,
        min_effect=0.05,
        seed=603,
    )
    out2: Any = estimate_power_and_mde(
        sigma_inter_log=0.04, sigma_intra_log=0.03, sigma_paired_log=0.03, config=cfg2
    )
    out1: Any = estimate_power_and_mde(
        sigma_inter_log=0.04, sigma_intra_log=0.03, sigma_paired_log=0.03, config=cfg
    )
    p1 = out1["paired_design"]["curves_by_k"]["12"][1]["power"]
    p2 = out2["paired_design"]["curves_by_k"]["12"][1]["power"]
    assert abs(p1 - p2) <= 0.20

    # Sensibilidad frente a colas pesadas con residuos empíricos.
    heavy = [0.005 if i % 10 != 0 else 0.12 for i in range(40)]
    heavy = [d if i % 2 == 0 else -d for i, d in enumerate(heavy)]
    out_h: Any = estimate_power_and_mde(
        sigma_inter_log=0.02,
        sigma_intra_log=0.02,
        sigma_paired_log=0.02,
        paired_log_ratios=heavy,
        config=cfg,
    )
    assert out_h["paired_design"]["empirical_residual_sensitivity"]["status"] == "estimable"


def test_i1_aa_calibration_discrete_estimability_thresholds() -> None:
    rng = _rng(701)
    # J = 4, 6, 7 -> p_min >= 0.05 en Mann-Whitney bilateral -> not_estimable.
    for j_n in (4, 6, 7):
        raw = _gen_hierarchical(rng, j_n, 8, sigma_inter_log=0.04, sigma_intra_log=0.01)
        p_jobs = [([a for a, _ in j], [b for _, b in j]) for j in raw]
        cal: Any = analyze_aa_calibration(p_jobs, alpha=0.05, partitions=20, seed=701)
        part = cal["job_level_independent_partitions"]
        assert part["status"] == "not_estimable"
        assert part["can_reject_at_alpha"] is False
        assert part["empirical_fpr"] is None
        assert part["min_attainable_p"] >= 0.05

    # J = 8 -> h = 4 -> 2/C(8,4) = 2/70 = 0.02857 < 0.05 -> estimable.
    raw8 = _gen_hierarchical(rng, 8, 8, sigma_inter_log=0.04, sigma_intra_log=0.01)
    p8 = [([a for a, _ in j], [b for _, b in j]) for j in raw8]
    cal8: Any = analyze_aa_calibration(p8, alpha=0.05, partitions=20, seed=701)
    assert cal8["job_level_independent_partitions"]["status"] == "estimable"
    assert cal8["job_level_independent_partitions"]["can_reject_at_alpha"] is True
    assert cal8["job_level_independent_partitions"]["min_attainable_p"] < 0.05

    # Sign-flip: K = 5 -> 2/32 = 0.0625 >= 0.05 -> not_estimable; K = 6 -> estimable.
    raw_k5 = _gen_hierarchical(rng, 4, 5, sigma_inter_log=0.02, sigma_intra_log=0.01)
    c5: Any = analyze_aa_calibration(
        [([a for a, _ in j], [b for _, b in j]) for j in raw_k5], alpha=0.05, seed=701
    )
    assert c5["in_job_paired_sign_flip"]["status"] == "not_estimable"
    assert c5["in_job_paired_sign_flip"]["fpr"] is None
    # K = 6 con un par exactamente empatado -> m = 5 no nulas -> not_estimable.
    raw_k6_tie = [
        ([0.02, 0.021, 0.022, 0.023, 0.024, 0.025], [0.02, 0.022, 0.021, 0.024, 0.023, 0.026])
        for _ in range(3)
    ]
    c6_tie: Any = analyze_aa_calibration(raw_k6_tie, alpha=0.05, seed=701)
    assert c6_tie["in_job_paired_sign_flip"]["status"] == "not_estimable"
    # K = 6 sin ceros -> 2/64 = 0.03125 < 0.05 -> estimable.
    raw_k6 = _gen_hierarchical(rng, 4, 6, sigma_inter_log=0.02, sigma_intra_log=0.01)
    c6: Any = analyze_aa_calibration(
        [([a for a, _ in j], [b for _, b in j]) for j in raw_k6], alpha=0.05, seed=701
    )
    assert c6["in_job_paired_sign_flip"]["status"] == "estimable"
    assert c6["in_job_paired_sign_flip"]["can_reject_at_alpha"] is True


def test_i3_intra_job_diagnostics_warmup_drift_autocorr_and_order() -> None:
    jobs: list[dict[str, JSONValue]] = []
    for j in range(4):
        pairs: list[tuple[float, float]] = []
        # Orden AB/BA equilibrado: segundo elemento de cada par 10 % más lento (carryover).
        # Además deriva lineal +20 % a lo largo de los 12 pares.
        for p in range(12):
            drift = math.exp(0.20 * (p / 11.0))
            base = 0.02 * drift
            first, second = base, base * 1.10
            pairs.append((first, second) if p % 2 == 0 else (second, first))
        job = _make_synthetic_job(f"dg-{j}", dict.fromkeys(WORKLOAD_NAMES, pairs), warmup=2)
        # Warmup 0 deliberadamente 2x lento; warmup 1 cerca de steady-state.
        for wname in WORKLOAD_NAMES:
            wl_blk: Any = job["workloads"][wname]  # type: ignore[index]
            wl_blk["warmup_samples"][0]["arm_a"]["wall_s"] = 0.044
            wl_blk["warmup_samples"][0]["arm_b"]["wall_s"] = 0.040
            wl_blk["warmup_samples"][1]["arm_a"]["wall_s"] = 0.022
            wl_blk["warmup_samples"][1]["arm_b"]["wall_s"] = 0.022
        jobs.append(job)

    out = analyze_noise_campaign(jobs, cluster_resamples=20, run_power_analysis=False)
    dg: Any = out["workloads"]["cpu_scalar_mix"]["intra_job_diagnostics"]  # type: ignore[index]
    assert dg["scope"] == "descriptive_diagnostics"
    assert dg["warmup_convergence"]["first_to_steady_ratio"] > 1.5
    assert dg["warmup_convergence"]["last_to_steady_ratio"] < 1.2
    assert dg["temporal_drift"]["median_rel_drift_per_job"] > 0.15
    assert dg["lag1_autocorrelation"]["pair_mean_median"] > 0.5
    assert dg["order_and_carryover"]["ab_fraction"] == pytest.approx(0.5, abs=1e-9)
    assert dg["order_and_carryover"]["median_second_vs_first_rel"] == pytest.approx(0.10, abs=0.02)
    assert dg["pairing_variance_reduction"]["unblocked_intra_var_log"] > 0.0


def test_i4_unified_seed_hierarchy_matches_individual_and_aggregate_k20() -> None:
    rng = _rng(704)
    raw = _gen_hierarchical(rng, 4, 20, sigma_inter_log=0.02, sigma_intra_log=0.01)
    jobs = [_make_campaign_job(i, raw[i]) for i in range(4)]

    out1 = analyze_noise_campaign(
        jobs, root_seed=111, cluster_resamples=20, run_power_analysis=False
    )
    out2 = analyze_noise_campaign(
        jobs, root_seed=111, cluster_resamples=20, run_power_analysis=False
    )
    out3 = analyze_noise_campaign(
        jobs, root_seed=222, cluster_resamples=20, run_power_analysis=False
    )

    w1: Any = out1["workloads"]["cpu_scalar_mix"]  # type: ignore[index]
    w2: Any = out2["workloads"]["cpu_scalar_mix"]  # type: ignore[index]
    w3: Any = out3["workloads"]["cpu_scalar_mix"]  # type: ignore[index]
    assert w1["in_job_paired_aa"] == w2["in_job_paired_aa"]
    assert w1["in_job_paired_aa"] != w3["in_job_paired_aa"]

    p_rows = w1["strata"]["AMD EPYC 7763 | cpu-bound"]["in_job_paired_aa"]
    sf_agg = w1["strata"]["AMD EPYC 7763 | cpu-bound"]["aa_calibration"]["in_job_paired_sign_flip"]
    assert sum(1 for r in p_rows if r["p"] < 0.05) == sf_agg["rejections"]
    assert {r["seed"] for r in p_rows} != {0}
