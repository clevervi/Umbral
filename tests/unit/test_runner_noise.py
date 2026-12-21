"""Tests sintéticos y de seguridad del analizador de ruido de runners (#17, R07).

Cubre los 13 casos sintéticos requeridos por R07, smoke de los tres workloads, parser de caché
sysfs y comprobaciones estructurales de ``.github/workflows/runner-noise.yml``.
"""

from __future__ import annotations

import json
import math
import random
import re
from pathlib import Path
from typing import Any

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
    classify_memory_workload,
    cluster_bootstrap_variability,
    cpu_scalar_mix,
    decompose_variance,
    estimate_power_and_mde,
    parse_cache_size_bytes,
)
from umbral.core.contracts import JSONValue

ROOT = Path(__file__).resolve().parents[2]
WORKFLOW = ROOT / ".github" / "workflows" / "runner-noise.yml"


def _rng(seed: int) -> random.Random:
    return random.Random(seed)  # noqa: S311 - semilla determinista de test


def _make_synthetic_job(
    job_id: str,
    arm_pairs: dict[str, list[tuple[float, float]]],
    *,
    cpu_model: str = "AMD EPYC 7763",
) -> dict[str, JSONValue]:
    workloads: dict[str, JSONValue] = {}
    for name in WORKLOAD_NAMES:
        pairs = arm_pairs[name]
        paired_samples: list[JSONValue] = []
        for idx, (va, vb) in enumerate(pairs):
            order = "AB" if idx % 2 == 0 else "BA"
            paired_samples.append(
                {
                    "pair_index": idx,
                    "order_in_pair": order,
                    "arm_a": {"wall_s": va, "cpu_s": va, "peak_rss_bytes": 1.0, "check_ok": True},
                    "arm_b": {"wall_s": vb, "cpu_s": vb, "peak_rss_bytes": 1.0, "check_ok": True},
                }
            )
        workloads[name] = {
            "name": name,
            "seed": 1,
            "metadata": {},
            "warmup_samples": [],
            "paired_samples": paired_samples,
        }
    return {
        "schema": NOISE_JOB_SCHEMA,
        "job_id": job_id,
        "job_index": 0,
        "root_seed": 170001,
        "job_seed": 1,
        "warmup": 0,
        "repetitions": len(arm_pairs[WORKLOAD_NAMES[0]]),
        "environment": {"cpu": {"model": cpu_model}, "ci": {"ImageOS": "ubuntu26"}},
        "cpu_cache": {"source": "unavailable", "entries": [], "llc_bytes": None},
        "workloads": workloads,
    }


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
    assert (
        classify_memory_workload(128 * 1024 * 1024, {"llc_bytes": None})
        == "streaming-memory workload"
    )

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
