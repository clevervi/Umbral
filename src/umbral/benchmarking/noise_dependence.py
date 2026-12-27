"""Dependencia y heterogeneidad de los contrastes pareados de R07 (#17, R07-b).

R07 (``noise.py``) resume cada job con la autocorrelación de la serie cronológica y de las medias
de par, y estima la sensibilidad empírica remuestreando los contrastes ``d_i = ln(B_i / A_i)`` de
todos los jobs juntos, como si fueran independientes e intercambiables. Este módulo comprueba esos
supuestos sobre los mismos datos, sin medir nada nuevo:

- :func:`ac1_permutation_test`: autocorrelación lag-1 de ``d_i`` en el orden de los pares de cada
  job, contra la que daría el mismo job con sus pares barajados.
- :func:`between_job_heterogeneity`: si los jobs difieren en la media de ``d`` (sesgo A/A) o en
  su dispersión (nivel de ruido), lo que el remuestreo conjunto de R07 supone que no ocurre.
- :func:`cluster_bootstrap_sigma_paired`: intervalo de ``sigma_paired_log`` remuestreando jobs
  completos (R07 solo publica su incertidumbre Monte Carlo).
- :func:`paired_sensitivity`: proporción de veredictos correctos para un efecto dado, con el
  remuestreo de R07 (todos los jobs juntos) y con ventanas reales de ``K`` pares consecutivos de
  cada job, que conservan su orden y su sesgo.

El veredicto es el de :func:`~umbral.benchmarking.compare.compare_paired_samples`: permutación por
cambio de signo con ``p < alpha`` y efecto Hodges-Lehmann de al menos ``min_effect``.
"""

from __future__ import annotations

import math
import random
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from itertools import pairwise
from typing import Any, Final, Literal, cast

from umbral.benchmarking.compare import (
    DEFAULT_ALPHA,
    DEFAULT_MIN_EFFECT,
    hodges_lehmann,
    paired_sign_flip_test,
)
from umbral.benchmarking.stats import percentile
from umbral.core.contracts import JSONValue
from umbral.core.seeding import derive_seed

__all__ = [
    "DEFAULT_EFFECTS",
    "DEFAULT_K_GRID",
    "SCHEMA",
    "JobContrasts",
    "ac1_permutation_test",
    "analyze_dependence",
    "between_job_heterogeneity",
    "cluster_bootstrap_sigma_paired",
    "job_contrasts",
    "lag1_autocorrelation",
    "paired_sensitivity",
    "paired_verdict",
    "render_dependence_markdown",
    "sigma_paired_log",
]

SCHEMA: Final = "runner_noise_dependence.v1"
DEFAULT_K_GRID: Final = (6, 8, 10, 12)
"""Pares por comparación. Hasta 14 la permutación por cambio de signo es exacta."""
DEFAULT_EFFECTS: Final = (0.0, 0.05, 0.08, 0.10)
DEFAULT_PERMUTATIONS: Final = 2000
DEFAULT_RESAMPLES: Final = 2000
DEFAULT_TRIALS: Final = 2000
TARGET_POWER: Final = 0.8

Verdict = Literal["improved", "regressed", "inconclusive"]


@dataclass(frozen=True, slots=True)
class JobContrasts:
    """Contrastes ``d_i = ln(B_i / A_i)`` de una carga en un job, en el orden de los pares."""

    job_id: str
    cpu_model: str
    log_ratios: tuple[float, ...]


# --------------------------------------------------------------------------------------------
# Datos
# --------------------------------------------------------------------------------------------


def _positive(value: object, where: str) -> float:
    if isinstance(value, bool) or not isinstance(value, int | float):
        raise ValueError(f"{where}: wall_s no numérico")
    out = float(value)
    if not math.isfinite(out) or out <= 0.0:
        raise ValueError(f"{where}: wall_s debe ser finito y positivo")
    return out


def job_contrasts(jobs: Sequence[Mapping[str, JSONValue]], workload: str) -> list[JobContrasts]:
    """Extrae los contrastes de ``workload`` de cada job, ordenados por ``pair_index``.

    Raises:
        ValueError: falta la carga, un tiempo no es positivo o los índices de par no son
            ``0..K-1``.
    """
    out: list[JobContrasts] = []
    for job in jobs:
        job_id = str(job.get("job_id"))
        workloads = cast("Mapping[str, Any]", job.get("workloads") or {})
        block = workloads.get(workload)
        if not isinstance(block, Mapping):
            raise ValueError(f"{job_id}: falta la carga {workload!r}")
        pairs = sorted(
            cast("list[Mapping[str, Any]]", cast("Mapping[str, Any]", block)["paired_samples"]),
            key=lambda p: int(p["pair_index"]),
        )
        if [int(p["pair_index"]) for p in pairs] != list(range(len(pairs))):
            raise ValueError(f"{job_id}/{workload}: índices de par no consecutivos")
        ratios = tuple(
            math.log(
                _positive(p["arm_b"]["wall_s"], f"{job_id}/{workload}")
                / _positive(p["arm_a"]["wall_s"], f"{job_id}/{workload}")
            )
            for p in pairs
        )
        env = cast("Mapping[str, Any]", job.get("environment") or {})
        cpu = cast("Mapping[str, Any]", env.get("cpu") or {})
        out.append(JobContrasts(job_id, str(cpu.get("model") or "desconocido"), ratios))
    return out


# --------------------------------------------------------------------------------------------
# Estadísticos
# --------------------------------------------------------------------------------------------


def _mean(values: Sequence[float]) -> float:
    return math.fsum(values) / len(values)


def _var(values: Sequence[float]) -> float:
    m = _mean(values)
    return math.fsum((v - m) ** 2 for v in values) / (len(values) - 1)


def lag1_autocorrelation(values: Sequence[float]) -> float | None:
    """Autocorrelación lag-1 muestral; ``None`` con menos de 3 valores o varianza nula."""
    if len(values) < 3:
        return None
    m = _mean(values)
    den = math.fsum((v - m) ** 2 for v in values)
    if den <= 0.0:
        return None
    return math.fsum((a - m) * (b - m) for a, b in pairwise(values)) / den


def sigma_paired_log(series: Sequence[Sequence[float]]) -> float:
    """``max(SD(d), RMS(d)) / sqrt(2)`` con todos los contrastes juntos, como en R07."""
    diffs = [d for s in series for d in s]
    rms = math.sqrt(math.fsum(d * d for d in diffs) / len(diffs))
    return max(math.sqrt(_var(diffs)), rms) / math.sqrt(2.0)


def _two_sided_p(observed: float, null: Sequence[float]) -> float:
    center = _mean(null)
    extreme = sum(1 for v in null if abs(v - center) >= abs(observed - center) - 1e-15)
    return (1 + extreme) / (1 + len(null))


def ac1_permutation_test(
    series: Sequence[Sequence[float]],
    *,
    permutations: int = DEFAULT_PERMUTATIONS,
    seed: int = 0,
) -> dict[str, JSONValue]:
    """AC1 de cada serie contra sus propias permutaciones, y la media de AC1 entre series.

    La hipótesis nula es que el orden de los pares no importa. Con ``K`` pequeño, la AC1 de una
    serie barajada tiene media cercana a ``-1/K``, no 0: por eso se compara con la permutación y
    no con 0.
    """
    rng = random.Random(derive_seed(seed, "r07b", "ac1"))  # noqa: S311 - remuestreo reproducible, no criptografía
    observed: list[float] = []
    p_values: list[float] = []
    null_means = [0.0] * permutations
    used = 0
    for s in series:
        obs = lag1_autocorrelation(s)
        if obs is None:
            continue
        used += 1
        values = list(s)
        null: list[float] = []
        for i in range(permutations):
            rng.shuffle(values)
            ac = lag1_autocorrelation(values)
            null.append(0.0 if ac is None else ac)
            null_means[i] += null[-1]
        observed.append(obs)
        p_values.append(_two_sided_p(obs, null))
    if not observed:
        return {"status": "not_estimable", "reason": "ninguna serie con AC1 definida"}
    mean_obs = _mean(observed)
    null_means = [v / used for v in null_means]
    return {
        "status": "estimable",
        "jobs": used,
        "permutations": permutations,
        "ac1_by_job": cast("list[JSONValue]", observed),
        "p_by_job": cast("list[JSONValue]", p_values),
        "median_ac1": percentile(sorted(observed), 0.5),
        "mean_ac1": mean_obs,
        "null_mean_ac1": _mean(null_means),
        "mean_ac1_p": _two_sided_p(mean_obs, null_means),
        "jobs_p_below_0_05": sum(1 for p in p_values if p < 0.05),
        "jobs_expected_below_0_05": 0.05 * used,
    }


def _dispersion_ratio(series: Sequence[Sequence[float]]) -> float:
    means = [_mean(s) for s in series]
    within = _mean([_var(s) for s in series])
    k = _mean([float(len(s)) for s in series])
    return k * _var(means) / within if within > 0.0 else math.inf


def _shuffled_ratio(rng: random.Random, groups: Sequence[Sequence[Sequence[float]]]) -> float:
    shuffled: list[list[float]] = []
    for group in groups:
        pool = [d for s in group for d in s]
        rng.shuffle(pool)
        start = 0
        for s in group:
            shuffled.append(pool[start : start + len(s)])
            start += len(s)
    return _dispersion_ratio(shuffled)


def _binomial_tail(successes: int, trials: int, p: float) -> float:
    """``P(X >= successes)`` con ``X ~ Binomial(trials, p)``."""
    return math.fsum(
        math.comb(trials, i) * p**i * (1.0 - p) ** (trials - i)
        for i in range(successes, trials + 1)
    )


def _spread_ratio(series: Sequence[Sequence[float]]) -> float:
    sds = sorted(math.sqrt(_var(s)) for s in series)
    median = percentile(sds, 0.5)
    return sds[-1] / median if median > 0.0 else math.inf


def _pooled_shuffle(rng: random.Random, series: Sequence[Sequence[float]]) -> list[list[float]]:
    pool = [d for s in series for d in s]
    rng.shuffle(pool)
    out: list[list[float]] = []
    start = 0
    for s in series:
        out.append(pool[start : start + len(s)])
        start += len(s)
    return out


def between_job_heterogeneity(
    contrasts: Sequence[JobContrasts],
    *,
    permutations: int = DEFAULT_PERMUTATIONS,
    seed: int = 0,
) -> dict[str, JSONValue]:
    """Si los jobs difieren en la media de ``d`` (sesgo A/A) o en su dispersión (nivel de ruido).

    El remuestreo de R07 junta los contrastes de todos los jobs: supone que no difieren en
    ninguna de las dos cosas. Tres bloques:

    - ``dispersion``: razón ``K · Var(medias) / media(Var dentro)`` y su p-valor barajando los
      contrastes entre todos los jobs (``pooled``) o solo entre jobs del mismo modelo de CPU
      (``within_cpu``, modelos con al menos 2 jobs). Sube tanto con sesgos como con jobs más
      ruidosos que otros: los otros dos bloques separan las causas.
    - ``bias``: permutación por cambio de signo de la media de ``d`` dentro de cada job. Es exacta
      bajo la hipótesis de que A y B son intercambiables en ese job, sea cual sea su ruido. Se
      compara el número de jobs con ``p < 0,05`` con una binomial ``(J, 0,05)``.
    - ``spread``: desviación típica de ``d`` por job y la razón entre la mayor y la mediana, con
      su p-valor barajando entre jobs.
    """
    if len(contrasts) < 2:
        return {"status": "not_estimable", "reason": "se necesitan al menos 2 jobs"}
    rng = random.Random(derive_seed(seed, "r07b", "heterogeneity"))  # noqa: S311 - remuestreo reproducible, no criptografía
    series = [c.log_ratios for c in contrasts]
    ratio = _dispersion_ratio(series)
    means = [_mean(s) for s in series]
    within = _mean([_var(s) for s in series])
    k = _mean([float(len(s)) for s in series])
    pooled_ratio_null: list[float] = []
    spread_null: list[float] = []
    for _ in range(permutations):
        shuffled = _pooled_shuffle(rng, series)
        pooled_ratio_null.append(_dispersion_ratio(shuffled))
        spread_null.append(_spread_ratio(shuffled))
    dispersion: dict[str, JSONValue] = {
        "ratio": ratio,
        "pooled_p": (1 + sum(1 for v in pooled_ratio_null if v >= ratio)) / (1 + permutations),
        "sd_job_means_log": math.sqrt(_var(means)),
        "sd_job_means_if_homogeneous_log": math.sqrt(within / k),
    }
    by_cpu: dict[str, list[tuple[float, ...]]] = {}
    for c in contrasts:
        by_cpu.setdefault(c.cpu_model, []).append(c.log_ratios)
    groups = [g for g in by_cpu.values() if len(g) >= 2]
    flat = [s for g in groups for s in g]
    if len(flat) >= 3:
        cpu_ratio = _dispersion_ratio(flat)
        cpu_null = [_shuffled_ratio(rng, groups) for _ in range(permutations)]
        dispersion["within_cpu"] = {
            "cpu_models": len(groups),
            "jobs": len(flat),
            "ratio": cpu_ratio,
            "p": (1 + sum(1 for v in cpu_null if v >= cpu_ratio)) / (1 + permutations),
        }
    else:
        dispersion["within_cpu"] = {"status": "not_estimable", "reason": "ningún modelo con 2 jobs"}
    bias_p = [
        paired_sign_flip_test(
            [1.0] * len(s),
            [math.exp(d) for d in s],
            statistic="mean",
            seed=derive_seed(seed, "r07b", "bias", j),
        ).p_value
        for j, s in enumerate(series)
    ]
    flagged = [
        {"job_id": c.job_id, "mean_rel": math.expm1(_mean(c.log_ratios)), "p": p}
        for c, p in zip(contrasts, bias_p, strict=True)
        if p < 0.05
    ]
    sds = [math.sqrt(_var(s)) for s in series]
    ordered_sds = sorted(sds)
    noisiest = max(range(len(sds)), key=lambda i: sds[i])
    spread = _spread_ratio(series)
    return {
        "status": "estimable",
        "jobs": len(series),
        "pairs_per_job": k,
        "permutations": permutations,
        "dispersion": dispersion,
        "bias": {
            "jobs_p_below_0_05": len(flagged),
            "jobs_expected_below_0_05": 0.05 * len(series),
            "binomial_p": _binomial_tail(len(flagged), len(series), 0.05),
            "flagged": cast("list[JSONValue]", flagged),
        },
        "spread": {
            "sd_by_job_log": cast("list[JSONValue]", sds),
            "sd_min_log": ordered_sds[0],
            "sd_median_log": percentile(ordered_sds, 0.5),
            "sd_max_log": ordered_sds[-1],
            "max_over_median": spread,
            "p": (1 + sum(1 for v in spread_null if v >= spread)) / (1 + permutations),
            "noisiest_job": contrasts[noisiest].job_id,
        },
    }


def cluster_bootstrap_sigma_paired(
    series: Sequence[Sequence[float]],
    *,
    resamples: int = DEFAULT_RESAMPLES,
    seed: int = 0,
) -> dict[str, JSONValue]:
    """``sigma_paired_log`` con intervalo del 95 % remuestreando jobs completos."""
    if len(series) < 2:
        return {"status": "not_estimable", "reason": "se necesitan al menos 2 jobs"}
    rng = random.Random(derive_seed(seed, "r07b", "sigma_bootstrap"))  # noqa: S311 - remuestreo reproducible, no criptografía
    values = sorted(
        sigma_paired_log([series[rng.randrange(len(series))] for _ in series])
        for _ in range(resamples)
    )
    return {
        "status": "estimable",
        "sigma_paired_log": sigma_paired_log(series),
        "ci95": [percentile(values, 0.025), percentile(values, 0.975)],
        "resamples": resamples,
    }


# --------------------------------------------------------------------------------------------
# Sensibilidad
# --------------------------------------------------------------------------------------------


def paired_verdict(
    log_ratios: Sequence[float],
    *,
    alpha: float = DEFAULT_ALPHA,
    min_effect: float = DEFAULT_MIN_EFFECT,
    seed: int = 0,
) -> Verdict:
    """Veredicto de :func:`compare_paired_samples` sobre contrastes ``ln(B/A)`` ya calculados."""
    k = len(log_ratios)
    p = paired_sign_flip_test([1.0] * k, [math.exp(d) for d in log_ratios], seed=seed).p_value
    effect = math.expm1(hodges_lehmann(log_ratios))
    if p >= alpha or abs(effect) < min_effect:
        return "inconclusive"
    return "regressed" if effect > 0.0 else "improved"


def _expected(effect: float) -> Verdict:
    return "inconclusive" if effect == 0.0 else ("regressed" if effect > 0.0 else "improved")


def _rate(hits: int, total: int) -> float:
    return hits / total if total else math.nan


def paired_sensitivity(  # noqa: PLR0913 - parámetros explícitos del análisis
    series: Sequence[Sequence[float]],
    *,
    k_grid: Sequence[int] = DEFAULT_K_GRID,
    effects: Sequence[float] = DEFAULT_EFFECTS,
    trials: int = DEFAULT_TRIALS,
    alpha: float = DEFAULT_ALPHA,
    min_effect: float = DEFAULT_MIN_EFFECT,
    seed: int = 0,
) -> dict[str, JSONValue]:
    """Veredictos correctos con el efecto ``e`` sumado a B, por dos vías.

    - ``pooled_iid``: ``K`` contrastes centrados, sacados con reemplazo de todos los jobs y con
      signo aleatorio, más ``ln(1 + e)``. Es el remuestreo de ``_empirical_paired_sensitivity``
      en R07, con el veredicto completo en vez de solo ``p < alpha``.
    - ``within_job``: cada ventana de ``K`` pares consecutivos reales de cada job, sin centrar,
      más ``ln(1 + e)``. Conserva el orden y el sesgo A/A de ese job. Las ventanas de un job se
      solapan: sus proporciones describen el job, no son ensayos independientes.

    Con ``e = 0`` se cuenta como correcto ``inconclusive``; con ``e > 0``, ``regressed``.
    """
    rng = random.Random(derive_seed(seed, "r07b", "pooled"))  # noqa: S311 - remuestreo reproducible, no criptografía
    pooled = [d for s in series for d in s]
    center = _mean(pooled)
    centered = [d - center for d in pooled]
    out: dict[str, JSONValue] = {}
    for k in k_grid:
        by_effect: dict[str, JSONValue] = {}
        for effect in effects:
            shift = math.log1p(effect)
            want = _expected(effect)
            hits = 0
            for t in range(trials):
                draw = [
                    shift + (-1.0 if rng.getrandbits(1) else 1.0) * rng.choice(centered)
                    for _ in range(k)
                ]
                hits += (
                    paired_verdict(
                        draw, alpha=alpha, min_effect=min_effect, seed=derive_seed(seed, k, t)
                    )
                    == want
                )
            job_rates: list[float] = []
            for j, s in enumerate(series):
                windows = [s[i : i + k] for i in range(len(s) - k + 1)]
                job_hits = sum(
                    paired_verdict(
                        [d + shift for d in w],
                        alpha=alpha,
                        min_effect=min_effect,
                        seed=derive_seed(seed, "w", j, k, i),
                    )
                    == want
                    for i, w in enumerate(windows)
                )
                job_rates.append(_rate(job_hits, len(windows)))
            ordered = sorted(job_rates)
            by_effect[f"{effect:.2f}"] = {
                "pooled_iid": _rate(hits, trials),
                "within_job_mean": _mean(job_rates),
                "within_job_median": percentile(ordered, 0.5),
                "within_job_min": ordered[0],
                "jobs_below_target": sum(1 for r in job_rates if r < TARGET_POWER),
                "within_job_by_job": cast("list[JSONValue]", job_rates),
            }
        out[str(k)] = by_effect
    return {
        "status": "estimable",
        "trials": trials,
        "alpha": alpha,
        "min_effect": min_effect,
        "target": TARGET_POWER,
        "by_k": out,
    }


# --------------------------------------------------------------------------------------------
# Análisis completo
# --------------------------------------------------------------------------------------------


def analyze_dependence(  # noqa: PLR0913 - parámetros explícitos del análisis
    jobs: Sequence[Mapping[str, JSONValue]],
    *,
    workloads: Sequence[str] | None = None,
    seed: int = 0,
    permutations: int = DEFAULT_PERMUTATIONS,
    resamples: int = DEFAULT_RESAMPLES,
    trials: int = DEFAULT_TRIALS,
    k_grid: Sequence[int] = DEFAULT_K_GRID,
    effects: Sequence[float] = DEFAULT_EFFECTS,
) -> dict[str, JSONValue]:
    """Los cuatro análisis para cada carga de una campaña R07."""
    if not jobs:
        raise ValueError("no hay jobs")
    names = (
        sorted(cast("Mapping[str, Any]", jobs[0]["workloads"])) if workloads is None else workloads
    )
    run_ids = sorted(
        {
            str(
                cast("Mapping[str, Any]", cast("Mapping[str, Any]", j["environment"])["ci"]).get(
                    "GITHUB_RUN_ID"
                )
            )
            for j in jobs
        }
    )
    result: dict[str, JSONValue] = {
        "schema": SCHEMA,
        "seed": seed,
        "jobs": len(jobs),
        "run_ids": cast("list[JSONValue]", run_ids),
        "workloads": {},
    }
    blocks = cast("dict[str, JSONValue]", result["workloads"])
    for name in names:
        contrasts = job_contrasts(jobs, name)
        series = [c.log_ratios for c in contrasts]
        wl_seed = derive_seed(seed, name)
        blocks[name] = {
            "job_ids": cast("list[JSONValue]", [c.job_id for c in contrasts]),
            "cpu_models": cast("list[JSONValue]", [c.cpu_model for c in contrasts]),
            "ac1": ac1_permutation_test(series, permutations=permutations, seed=wl_seed),
            "heterogeneity": between_job_heterogeneity(
                contrasts, permutations=permutations, seed=wl_seed
            ),
            "sigma_paired": cluster_bootstrap_sigma_paired(
                series, resamples=resamples, seed=wl_seed
            ),
            "sensitivity": paired_sensitivity(
                series, k_grid=k_grid, effects=effects, trials=trials, seed=wl_seed
            ),
        }
    return result


def _pct(value: object) -> str:
    return f"{100.0 * float(cast('float', value)):.1f} %"


def _num(value: object, digits: int = 3) -> str:
    return f"{float(cast('float', value)):.{digits}f}"


def render_dependence_markdown(analysis: Mapping[str, JSONValue]) -> str:
    """Tablas resumen del análisis."""
    wls = cast("Mapping[str, Mapping[str, Any]]", analysis["workloads"])
    lines = [
        "# R07-b: dependencia y heterogeneidad de los contrastes pareados",
        "",
        f"Esquema `{analysis['schema']}`, semilla {analysis['seed']}, {analysis['jobs']} jobs, "
        f"run {', '.join(str(r) for r in cast('list[object]', analysis['run_ids']))}.",
        "",
        "## Autocorrelación lag-1 de `d_i`",
        "",
        "| Carga | Mediana | Media | Media nula | p (media) | Jobs con p < 0,05 | Esperados |",
        "|---|---:|---:|---:|---:|---:|---:|",
    ]
    for name, b in wls.items():
        a = b["ac1"]
        lines.append(
            f"| `{name}` | {_num(a['median_ac1'])} | {_num(a['mean_ac1'])} | "
            f"{_num(a['null_mean_ac1'])} | {_num(a['mean_ac1_p'], 4)} | "
            f"{a['jobs_p_below_0_05']} | {_num(a['jobs_expected_below_0_05'], 1)} |"
        )
    lines += [
        "",
        "## Diferencias entre jobs",
        "",
        "| Carga | Razón de dispersión | p (todos) | p (mismo CPU) | Jobs con sesgo A/A "
        "(p < 0,05) | p binomial | SD de `d` por job: mín. / mediana / máx. | Máx./mediana "
        "| p | Job más ruidoso |",
        "|---|---:|---:|---:|---:|---:|---|---:|---:|---|",
    ]
    for name, b in wls.items():
        h = b["heterogeneity"]
        d, bias, sp = h["dispersion"], h["bias"], h["spread"]
        w = d["within_cpu"]
        w_p = _num(w["p"], 4) if "p" in w else "—"
        lines.append(
            f"| `{name}` | {_num(d['ratio'], 2)} | {_num(d['pooled_p'], 4)} | {w_p} | "
            f"{bias['jobs_p_below_0_05']} de {h['jobs']} | {_num(bias['binomial_p'], 3)} | "
            f"{_num(sp['sd_min_log'], 4)} / {_num(sp['sd_median_log'], 4)} / "
            f"{_num(sp['sd_max_log'], 4)} | {_num(sp['max_over_median'], 1)} | "
            f"{_num(sp['p'], 4)} | {sp['noisiest_job']} |"
        )
    lines += [
        "",
        "## `sigma_paired_log` con bootstrap por jobs",
        "",
        "| Carga | Estimación | IC 95 % |",
        "|---|---:|---|",
    ]
    for name, b in wls.items():
        s = b["sigma_paired"]
        lo, hi = cast("list[float]", s["ci95"])
        lines.append(f"| `{name}` | {_num(s['sigma_paired_log'], 4)} | [{lo:.4f}, {hi:.4f}] |")
    lines += [
        "",
        "## Veredictos correctos: remuestreo de R07 frente a ventanas reales de cada job",
        "",
        "Con efecto 0 cuenta como correcto `inconclusive`; con efecto > 0, `regressed`.",
        "",
        "| Carga | K | Efecto | R07 (todos juntos) | Ventanas: media | Mediana por job "
        "| Peor job | Jobs < 80 % |",
        "|---|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for name, b in wls.items():
        for k, by_effect in cast(
            "Mapping[str, Mapping[str, Any]]", b["sensitivity"]["by_k"]
        ).items():
            for eff, r in by_effect.items():
                below = r["jobs_below_target"] if float(eff) > 0.0 else "—"
                lines.append(
                    f"| `{name}` | {k} | {_pct(eff)} | {_pct(r['pooled_iid'])} | "
                    f"{_pct(r['within_job_mean'])} | {_pct(r['within_job_median'])} | "
                    f"{_pct(r['within_job_min'])} | {below} |"
                )
    return "\n".join(lines) + "\n"
