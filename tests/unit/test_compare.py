"""Pruebas de comparación A/B intercalada y detección de regresiones (#46, METHODOLOGY §3)."""

from __future__ import annotations

import json
import math
import time
from dataclasses import replace

import numpy as np
import pytest

from umbral.benchmarking import (
    BenchmarkRequest,
    CompareConfig,
    compare_callables,
    compare_experiments,
    compare_results,
    compare_samples,
    mann_whitney_u,
)
from umbral.core.contracts import EngineInfo, EngineOptions, Result, Verdict
from umbral.core.registry import default_registry
from umbral.core.seeding import seed_tree
from umbral.core.validation import result_to_dict
from umbral.engines.reference import ReferenceEngine


def _busy_wait_s(duration_s: float) -> None:
    target = time.perf_counter_ns() + int(duration_s * 1e9)
    while time.perf_counter_ns() < target:
        pass


def _synthetic_result(
    wall_samples: list[float],
    *,
    cpu_model: str = "Intel Xeon E5",
    image_version: str = "20260401.1",
    verdict: Verdict | None = None,
) -> Result:
    env = {
        "schema_version": 1,
        "cpu": {"model": cpu_model},
        "runner": {"image_os": "ubuntu24", "image_version": image_version},
    }
    n = len(wall_samples)
    return Result(
        run_id=f"01950000-0000-7000-8000-{n:012d}",
        experiment_id="grover.v1",
        result_kind="simulated",
        evidence_class="simulated",
        params={"num_qubits": 3, "marked": [5]},
        seeds=seed_tree(0, "grover.v1", {"num_qubits": 3, "marked": [5]}, n),
        environment=env,
        engine=EngineInfo("reference", "0.1.0", "statevector", "complex128"),
        selection_reason=None,
        metrics=tuple({"wall_s": x} for x in wall_samples),
        summary={"wall_s_median": sorted(wall_samples)[n // 2]},
        verdict=Verdict("pass", "ok") if verdict is None else verdict,
    )


def test_mann_whitney_exact_matches_known_values() -> None:
    # Separación completa n1 = n2 = 10: U = 0, p = 2 / C(20, 10).
    base = [10.0 + i for i in range(10)]
    cand = [0.0 + i for i in range(10)]
    res = mann_whitney_u(base, cand)
    assert res.method == "exact"
    assert res.u_statistic == 0.0
    assert res.cliffs_delta == pytest.approx(-1.0)
    assert res.p_value == pytest.approx(2.0 / math.comb(20, 10), rel=1e-12)

    # Valores críticos clásicos para n1 = n2 = 10: U=23 (p=0.04326 < 0.05) y U=24 (p=0.05242).
    # Construimos dos listas de 10 elementos sin empates con exactamente U=23 y U=24 inversiones.
    # Ranks 1..20: base toma 10 elementos cuya suma de rangos sea 55 + U1.
    # Para U1 = 23 -> suma rangos base = 78: [1,2,3,4,5,6,7,14,17,19] (sum=78).
    base_u23 = [1.0, 2.0, 3.0, 4.0, 5.0, 6.0, 7.0, 14.0, 17.0, 19.0]
    cand_u23 = [float(x) for x in range(1, 21) if float(x) not in base_u23]
    r23 = mann_whitney_u(base_u23, cand_u23)
    assert r23.method == "exact"
    assert r23.u_statistic == 23.0
    assert r23.p_value == pytest.approx(7992.0 / 184756.0, rel=1e-12)
    assert r23.p_value < 0.05

    base_u24 = [1.0, 2.0, 3.0, 4.0, 5.0, 6.0, 7.0, 14.0, 17.0, 20.0]
    cand_u24 = [float(x) for x in range(1, 21) if float(x) not in base_u24]
    r24 = mann_whitney_u(base_u24, cand_u24)
    assert r24.u_statistic == 24.0
    assert r24.p_value == pytest.approx(9686.0 / 184756.0, rel=1e-12)
    assert r24.p_value > 0.05


def test_mann_whitney_asymptotic_and_ties() -> None:
    identical = [1.5] * 12
    res_same = mann_whitney_u(identical, identical)
    assert res_same.method == "asymptotic"
    assert res_same.p_value == 1.0
    assert res_same.cliffs_delta == 0.0

    # Muestra grande (n1 * n2 = 625 > 400): usa vía asintótica y detecta separación clara.
    base = [10.0 + 0.01 * i for i in range(25)]
    cand = [15.0 + 0.01 * i for i in range(25)]
    res_large = mann_whitney_u(base, cand)
    assert res_large.method == "asymptotic"
    assert res_large.cliffs_delta == pytest.approx(1.0)
    assert res_large.p_value < 1e-6

    with pytest.raises(ValueError, match=r"vacío"):
        mann_whitney_u([], [1.0])
    with pytest.raises(ValueError, match=r"no finitos"):
        mann_whitney_u([1.0, float("nan")], [1.0])


def test_aa_false_positive_rate_below_five_percent_exact() -> None:
    """En simulaciones A/A (H0 cierta), la tasa de falsos positivos debe ser < 5 % (#46)."""
    rng = np.random.default_rng(20260412)
    trials = 400
    fp_pure_test = 0
    fp_default_rule = 0
    cfg_pure = CompareConfig(alpha=0.05, min_effect=0.0, bootstrap_resamples=10)
    cfg_default = CompareConfig(alpha=0.05, min_effect=0.05, bootstrap_resamples=10)

    for trial in range(trials):
        # Mezcla de normal y log-normal (colas asimétricas típicas de latencias).
        if trial % 2 == 0:
            base = rng.normal(1.0, 0.08, size=12).tolist()
            cand = rng.normal(1.0, 0.08, size=12).tolist()
        else:
            base = rng.lognormal(0.0, 0.12, size=12).tolist()
            cand = rng.lognormal(0.0, 0.12, size=12).tolist()

        if compare_samples(base, cand, config=cfg_pure).verdict != "inconclusive":
            fp_pure_test += 1
        if compare_samples(base, cand, config=cfg_default).verdict != "inconclusive":
            fp_default_rule += 1

    assert fp_pure_test / trials < 0.05
    assert fp_default_rule / trials < 0.05


def test_aa_false_positive_rate_below_five_percent_asymptotic() -> None:
    """La aproximación asintótica con empates y muestras mayores mantiene FPR < 5 %."""
    rng = np.random.default_rng(998877)
    trials = 300
    fp = 0
    cfg = CompareConfig(alpha=0.05, min_effect=0.05, bootstrap_resamples=10)

    for _ in range(trials):
        # Datos discretizados con empates frecuentes (p. ej. relojes con resolución finita).
        base = np.round(rng.lognormal(0.0, 0.1, size=25), 2).tolist()
        cand = np.round(rng.lognormal(0.0, 0.1, size=25), 2).tolist()
        if compare_samples(base, cand, config=cfg).verdict != "inconclusive":
            fp += 1

    assert fp / trials < 0.05


def test_ab_detects_known_improvement_regression_and_small_effect() -> None:
    rng = np.random.default_rng(42)
    base = rng.normal(1.0, 0.015, size=15).tolist()
    faster = rng.normal(0.80, 0.015, size=15).tolist()
    slower = rng.normal(1.20, 0.015, size=15).tolist()
    tiny = rng.normal(0.985, 0.002, size=15).tolist()

    cfg = CompareConfig(alpha=0.05, min_effect=0.05, bootstrap_resamples=400, root_seed=7)

    rep_imp = compare_samples(base, faster, config=cfg)
    assert rep_imp.verdict == "improved"
    assert rep_imp.p_value < 0.001
    assert rep_imp.relative_change is not None
    assert rep_imp.relative_change == pytest.approx(-0.20, abs=0.03)
    assert rep_imp.relative_ci_low is not None
    assert rep_imp.relative_ci_high is not None
    assert rep_imp.relative_ci_low <= rep_imp.relative_change <= rep_imp.relative_ci_high
    assert rep_imp.relative_ci_high < -0.05
    assert rep_imp.cliffs_delta < -0.9

    rep_reg = compare_samples(base, slower, config=cfg)
    assert rep_reg.verdict == "regressed"
    assert rep_reg.p_value < 0.001
    assert rep_reg.relative_change is not None
    assert rep_reg.relative_change == pytest.approx(0.20, abs=0.03)
    assert rep_reg.relative_ci_low is not None
    assert rep_reg.relative_ci_low > 0.05
    assert rep_reg.cliffs_delta > 0.9

    # Estadísticamente distinto (p < 0.05), pero efecto ~1.5 % < umbral mínimo 5 % -> inconclusive.
    rep_tiny = compare_samples(base, tiny, config=cfg)
    assert rep_tiny.p_value < 0.05
    assert rep_tiny.verdict == "inconclusive"
    assert "efecto relativo insuficiente" in rep_tiny.reason

    # Dirección higher_is_better invierte la interpretación de signo.
    cfg_hi = replace(cfg, direction="higher_is_better")
    assert compare_samples(base, slower, config=cfg_hi).verdict == "improved"
    assert compare_samples(base, faster, config=cfg_hi).verdict == "regressed"


def test_zero_baseline_and_json_serialization() -> None:
    rep = compare_samples([0.0] * 10, [1.0] * 10)
    assert rep.relative_change is None
    assert rep.verdict == "inconclusive"
    encoded = json.dumps(rep.to_dict(), allow_nan=False)
    decoded = json.loads(encoded)
    assert decoded["verdict"] == "inconclusive"
    assert decoded["relative_change"] is None
    assert decoded["relative_ci"] is None


def test_compare_callables_interleaving_order_and_real_effect() -> None:
    calls: list[str] = []

    def base_fn() -> None:
        calls.append("B")
        _busy_wait_s(0.004)

    def cand_fn() -> None:
        calls.append("C")
        _busy_wait_s(0.0005)

    cfg_alt = CompareConfig(
        warmup=1, repetitions=6, order="alternating", bootstrap_resamples=200, root_seed=11
    )
    res_alt = compare_callables(base_fn, cand_fn, config=cfg_alt)
    # 1 warmup pair (2 calls) + 6 measured pairs (12 calls) = 14 calls total.
    assert len(calls) == 14
    assert res_alt.order_executed == ("baseline", "candidate") * 6
    assert res_alt.report.interleaved is True
    assert res_alt.report.verdict == "improved"

    calls.clear()
    cfg_bal = CompareConfig(
        warmup=0, repetitions=4, order="paired_balanced", bootstrap_resamples=100, root_seed=11
    )
    res_bal = compare_callables(
        lambda: calls.append("B"), lambda: calls.append("C"), config=cfg_bal
    )
    assert res_bal.order_executed == (
        "baseline",
        "candidate",
        "candidate",
        "baseline",
        "baseline",
        "candidate",
        "candidate",
        "baseline",
    )


def test_compare_results_enforces_environment_and_correctness_gates() -> None:
    base_ok = _synthetic_result([1.0 + 0.005 * i for i in range(10)])
    cand_fast = _synthetic_result([0.5 + 0.005 * i for i in range(10)])

    # Mismo entorno: acepta mejora.
    rep_same = compare_results(base_ok, cand_fast)
    assert rep_same.verdict == "improved"
    assert rep_same.environment_compatible is True
    assert rep_same.interleaved is False

    # Distinta CPU fuera de A/B en mismo job -> inconclusive (METHODOLOGY §3.6).
    cand_other_cpu = _synthetic_result(
        [0.5 + 0.005 * i for i in range(10)], cpu_model="AMD EPYC 7763"
    )
    rep_env = compare_results(base_ok, cand_other_cpu, same_job=False)
    assert rep_env.verdict == "inconclusive"
    assert rep_env.environment_compatible is False
    assert "cpu.model" in rep_env.reason

    # Candidato más rápido pero que falla corrección -> nunca se acepta como mejora (§3.5).
    cand_bad = _synthetic_result(
        [0.5 + 0.005 * i for i in range(10)], verdict=Verdict("fail", "error de fase")
    )
    rep_bad = compare_results(base_ok, cand_bad, same_job=True)
    assert rep_bad.verdict == "inconclusive"
    assert "corrección" in rep_bad.reason

    with pytest.raises(KeyError, match=r"no_existe"):
        compare_results(base_ok, cand_fast, metric="no_existe")


def test_compare_experiments_interleaved_produces_valid_results() -> None:
    exp = default_registry().get("grover.v1")
    engine = ReferenceEngine()
    opts = EngineOptions(method="statevector", precision="complex128")
    req_base = BenchmarkRequest(
        experiment=exp, params={"num_qubits": 3, "marked": [5]}, engine=engine, options=opts
    )
    req_cand = BenchmarkRequest(
        experiment=exp, params={"num_qubits": 3, "marked": [5]}, engine=engine, options=opts
    )
    cfg = CompareConfig(
        warmup=1,
        repetitions=3,
        order="paired_balanced",
        isolate_subprocesses=False,
        bootstrap_resamples=100,
        root_seed=5,
    )
    out = compare_experiments(req_base, req_cand, config=cfg)
    assert out.order_executed == (
        "baseline",
        "candidate",
        "candidate",
        "baseline",
        "baseline",
        "candidate",
    )
    assert out.report.interleaved is True
    assert out.report.environment_compatible is True
    assert out.baseline_result.environment == out.candidate_result.environment
    # Ambos Result son válidos según result.v1.schema.json.
    assert result_to_dict(out.baseline_result)["experiment_id"] == "grover.v1"
    assert result_to_dict(out.candidate_result)["experiment_id"] == "grover.v1"


def test_compare_config_validation() -> None:
    with pytest.raises(ValueError, match=r"alpha"):
        CompareConfig(alpha=1.0)
    with pytest.raises(ValueError, match=r"min_effect"):
        CompareConfig(min_effect=-0.1)
    with pytest.raises(ValueError, match=r"order"):
        CompareConfig(order="random")  # type: ignore[arg-type]
    with pytest.raises(ValueError, match=r"direction"):
        CompareConfig(direction="sideways")  # type: ignore[arg-type]
