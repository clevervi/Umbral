"""R07-b: dependencia y heterogeneidad de los contrastes pareados (#208), con datos sintéticos."""

from __future__ import annotations

import json
import math
import random
from pathlib import Path
from typing import Any

import pytest

from umbral.benchmarking.noise_dependence import (
    JobContrasts,
    ac1_permutation_test,
    analyze_dependence,
    between_job_heterogeneity,
    cluster_bootstrap_sigma_paired,
    job_contrasts,
    lag1_autocorrelation,
    paired_sensitivity,
    paired_verdict,
    render_dependence_markdown,
    sigma_paired_log,
)

K = 20


def _iid(rng: random.Random, sd: float, k: int = K, mean: float = 0.0) -> tuple[float, ...]:
    return tuple(rng.gauss(mean, sd) for _ in range(k))


def _ar1(rng: random.Random, phi: float, sd: float, k: int = K) -> tuple[float, ...]:
    out = [rng.gauss(0.0, sd)]
    for _ in range(k - 1):
        out.append(phi * out[-1] + rng.gauss(0.0, sd * math.sqrt(1.0 - phi * phi)))
    return tuple(out)


def _jobs(series: list[tuple[float, ...]], cpus: list[str] | None = None) -> list[JobContrasts]:
    cpus = cpus or ["cpu"] * len(series)
    return [
        JobContrasts(f"job-{i:02d}", cpu, s)
        for i, (s, cpu) in enumerate(zip(series, cpus, strict=True))
    ]


def _record(job_index: int, series: dict[str, tuple[float, ...]], cpu: str) -> dict[str, Any]:
    """Registro R07 mínimo con los contrastes dados (A = 1 s, B = exp(d) s, pares desordenados)."""
    workloads: dict[str, Any] = {}
    for name, ratios in series.items():
        pairs = [
            {
                "pair_index": i,
                "order_in_pair": "AB" if i % 2 else "BA",
                "arm_a": {"wall_s": 1.0},
                "arm_b": {"wall_s": math.exp(d)},
            }
            for i, d in enumerate(ratios)
        ]
        workloads[name] = {"name": name, "paired_samples": list(reversed(pairs))}
    return {
        "job_id": f"job-{job_index:02d}",
        "environment": {"cpu": {"model": cpu}, "ci": {"GITHUB_RUN_ID": "123"}},
        "workloads": workloads,
    }


# --- Datos ------------------------------------------------------------------------------------


def test_job_contrasts_orders_pairs_and_takes_log_ratio() -> None:
    record = _record(0, {"w": (0.1, -0.2, 0.3)}, "EPYC")
    (contrast,) = job_contrasts([record], "w")
    assert contrast.cpu_model == "EPYC"
    assert contrast.log_ratios == pytest.approx((0.1, -0.2, 0.3))


@pytest.mark.parametrize(
    ("mutate", "match"),
    [
        (lambda r: r["workloads"].pop("w"), "falta la carga"),
        (lambda r: r["workloads"]["w"]["paired_samples"].pop(1), "no consecutivos"),
        (
            lambda r: r["workloads"]["w"]["paired_samples"][0]["arm_a"].update(wall_s=0.0),
            "finito y positivo",
        ),
        (
            lambda r: r["workloads"]["w"]["paired_samples"][0]["arm_b"].update(wall_s="x"),
            "no numérico",
        ),
    ],
)
def test_job_contrasts_rejects_broken_records(mutate: Any, match: str) -> None:
    record = _record(0, {"w": (0.1, -0.2, 0.3)}, "EPYC")
    mutate(record)
    with pytest.raises(ValueError, match=match):
        job_contrasts([record], "w")


# --- Estadísticos -----------------------------------------------------------------------------


def test_lag1_autocorrelation_edge_cases() -> None:
    assert lag1_autocorrelation([1.0, 2.0]) is None
    assert lag1_autocorrelation([1.0, 1.0, 1.0]) is None
    assert lag1_autocorrelation([1.0, -1.0, 1.0, -1.0]) == pytest.approx(-0.75)


def test_sigma_paired_matches_r07_definition() -> None:
    series = [(0.02, -0.02), (0.04, 0.0)]
    diffs = [0.02, -0.02, 0.04, 0.0]
    mean = sum(diffs) / 4
    sd = math.sqrt(sum((d - mean) ** 2 for d in diffs) / 3)
    rms = math.sqrt(sum(d * d for d in diffs) / 4)
    assert sigma_paired_log(series) == pytest.approx(max(sd, rms) / math.sqrt(2))


def test_ac1_test_detects_injected_ar1_and_not_iid() -> None:
    rng = random.Random(1)  # noqa: S311 - datos sintéticos
    ar = ac1_permutation_test([_ar1(rng, 0.7, 0.02) for _ in range(20)], permutations=400)
    iid = ac1_permutation_test([_iid(rng, 0.02) for _ in range(20)], permutations=400)
    assert float(ar["mean_ac1_p"]) < 0.01  # type: ignore[arg-type]
    assert float(iid["mean_ac1_p"]) > 0.05  # type: ignore[arg-type]
    # La AC1 de una serie barajada de 20 valores tiene media cercana a -1/20, no a 0.
    assert float(iid["null_mean_ac1"]) == pytest.approx(-1 / K, abs=0.02)  # type: ignore[arg-type]


def test_heterogeneity_separates_bias_from_a_noisier_job() -> None:
    rng = random.Random(2)  # noqa: S311 - datos sintéticos
    base = [_iid(rng, 0.02) for _ in range(19)]
    biased = between_job_heterogeneity(_jobs([*base, _iid(rng, 0.02, mean=0.05)]))
    noisy = between_job_heterogeneity(_jobs([*base, _iid(rng, 0.12)]))

    def block(result: dict[str, Any], key: str) -> dict[str, Any]:
        return result[key]

    assert block(biased, "bias")["jobs_p_below_0_05"] >= 1
    assert block(biased, "bias")["flagged"][-1]["job_id"] == "job-19"
    assert block(biased, "dispersion")["pooled_p"] < 0.01
    assert block(noisy, "bias")["jobs_p_below_0_05"] <= 1
    assert block(noisy, "spread")["noisiest_job"] == "job-19"
    assert block(noisy, "spread")["p"] < 0.01
    assert block(biased, "spread")["p"] > 0.05


def test_heterogeneity_within_cpu_absorbs_a_cpu_level_shift() -> None:
    """Si el sesgo es del modelo de CPU, desaparece al barajar solo dentro de cada modelo."""
    rng = random.Random(3)  # noqa: S311 - datos sintéticos
    series = [_iid(rng, 0.01, mean=0.03 if i < 5 else 0.0) for i in range(10)]
    cpus = ["A"] * 5 + ["B"] * 5
    result: dict[str, Any] = between_job_heterogeneity(_jobs(series, cpus), permutations=400)
    assert result["dispersion"]["pooled_p"] < 0.01
    assert result["dispersion"]["within_cpu"]["p"] > 0.05


def test_heterogeneity_needs_two_jobs() -> None:
    result = between_job_heterogeneity(_jobs([(0.0, 0.1, 0.2)]))
    assert result["status"] == "not_estimable"


def test_cluster_bootstrap_interval_covers_true_sigma() -> None:
    rng = random.Random(4)  # noqa: S311 - datos sintéticos
    true_arm_sigma = 0.02
    series = [_iid(rng, true_arm_sigma * math.sqrt(2)) for _ in range(20)]
    result: dict[str, Any] = cluster_bootstrap_sigma_paired(series, resamples=500)
    low, high = result["ci95"]
    assert low <= true_arm_sigma <= high
    assert low <= result["sigma_paired_log"] <= high


# --- Sensibilidad -----------------------------------------------------------------------------


def test_paired_verdict_follows_compare_rule() -> None:
    assert paired_verdict([0.10] * 10) == "regressed"
    assert paired_verdict([-0.10] * 10) == "improved"
    assert paired_verdict([0.02] * 10) == "inconclusive"  # significativo pero < 5 %
    assert paired_verdict([0.10, -0.10] * 5) == "inconclusive"


def test_within_job_windows_expose_a_noisy_job_that_pooling_hides() -> None:
    rng = random.Random(5)  # noqa: S311 - datos sintéticos
    series = [_iid(rng, 0.01) for _ in range(19)] + [_iid(rng, 0.30)]
    result: dict[str, Any] = paired_sensitivity(
        series, k_grid=(10,), effects=(0.0, 0.10), trials=300
    )
    at_10 = result["by_k"]["10"]["0.10"]
    assert at_10["pooled_iid"] > 0.8
    assert at_10["within_job_median"] == 1.0
    assert at_10["within_job_min"] < 0.8
    assert at_10["jobs_below_target"] == 1
    assert len(at_10["within_job_by_job"]) == 20


# --- Análisis completo ------------------------------------------------------------------------


def _campaign(seed: int) -> list[dict[str, Any]]:
    rng = random.Random(seed)  # noqa: S311 - datos sintéticos
    return [
        _record(i, {"a": _iid(rng, 0.02), "b": _iid(rng, 0.03)}, "EPYC" if i % 2 else "Xeon")
        for i in range(6)
    ]


def _small(jobs: list[dict[str, Any]], seed: int = 7) -> dict[str, Any]:
    return analyze_dependence(  # type: ignore[return-value]
        jobs, seed=seed, permutations=50, resamples=50, trials=30, k_grid=(6,), effects=(0.0, 0.1)
    )


def test_analysis_is_deterministic_and_renders() -> None:
    jobs = _campaign(8)
    first = _small(jobs)
    assert json.dumps(first, sort_keys=True) == json.dumps(_small(jobs), sort_keys=True)
    assert json.dumps(first, sort_keys=True) != json.dumps(_small(jobs, seed=9), sort_keys=True)
    assert first["schema"] == "runner_noise_dependence.v1"
    assert set(first["workloads"]) == {"a", "b"}
    assert first["run_ids"] == ["123"]
    markdown = render_dependence_markdown(first)
    assert "## Autocorrelación lag-1 de `d_i`" in markdown
    assert "| `b` | 6 | 10.0 % |" in markdown


def test_analysis_rejects_empty_campaign() -> None:
    with pytest.raises(ValueError, match="no hay jobs"):
        analyze_dependence([])


def test_published_results_match_the_campaign() -> None:
    """Los resultados publicados salen de los registros publicados (esquema y jobs)."""
    root = Path(__file__).resolve().parents[2] / "docs/research/runner-noise-campaign"
    published = json.loads((root / "dependence.json").read_text("utf-8"))
    assert published["schema"] == "runner_noise_dependence.v1"
    assert published["jobs"] == len(list(root.glob("job-*.json"))) == 20
    assert published["run_ids"] == ["51681996222"]
    for block in published["workloads"].values():
        assert block["job_ids"] == [f"job-{i:02d}" for i in range(20)]
