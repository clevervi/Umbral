"""Corrección de errores cuánticos: código de repetición y surface code (#42, S45).

Reproduce experimentos de memoria cuántica bajo ruido de circuito depolarizante uniforme con
Stim (reutilizando :func:`umbral.engines.stim.sample_detectors`) y decodificación MWPM con
PyMatching (Sparse Blossom).

Modelo de ruido uniforme de circuito (parámetro físico ``p``):
- ``after_clifford_depolarization = p``
- ``after_reset_flip_probability = p``
- ``before_measure_flip_probability = p``
- ``before_round_data_depolarization = p``

No mezcla clases de error de hardware de #140 (P2b, P2c y P7) ni presenta resultados simulados
como mediciones físicas. ``stim`` y ``pymatching`` se importan de forma perezosa desde el extra
opcional ``qec``; ``umbral.core`` no introduce ninguna dependencia nueva.
"""

from __future__ import annotations

import argparse
import importlib
import importlib.metadata
import itertools
import json
import math
import os
import platform
import subprocess
import sys
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Final, Literal

import numpy as np
from numpy.typing import NDArray

from umbral.engines.base import EngineUnavailableError
from umbral.engines.stim import sample_detectors
from umbral.reporting.plots import ChartMeta, ChartSeries, DataPoint, plot_qec_curve_svg

__all__ = [
    "DEFAULT_REPETITION_DISTANCES",
    "DEFAULT_REPETITION_RATES",
    "DEFAULT_SURFACE_DISTANCES",
    "DEFAULT_SURFACE_RATES",
    "NOISE_MODEL_DESCRIPTION",
    "QEC_SWEEP_SCHEMA",
    "WILSON_Z_95",
    "CircuitNoiseModel",
    "CodeKind",
    "CrossingBracket",
    "QecMetric",
    "QecPointResult",
    "QecSweepReport",
    "build_memory_circuit",
    "evaluate_qec_point",
    "find_crossing_brackets",
    "per_round_error_rate",
    "render_qec_markdown",
    "render_qec_svg",
    "run_default_sweeps",
    "run_qec_sweep",
    "wilson_ci",
]

QEC_SWEEP_SCHEMA: Final = "umbral.qec_sweep.v1"
WILSON_Z_95: Final = 1.959963984540054

CodeKind = Literal["repetition_memory", "surface_rotated_memory_z"]
QecMetric = Literal["logical_error_rate", "per_round_error_rate"]

NOISE_MODEL_DESCRIPTION: Final = (
    "Uniform circuit-level depolarizing noise: after_clifford_depolarization=p, "
    "after_reset_flip_probability=p, before_measure_flip_probability=p, "
    "before_round_data_depolarization=p (no hardware error classes from #140)."
)

_STIM_TASK_BY_CODE: Final[Mapping[CodeKind, str]] = {
    "repetition_memory": "repetition_code:memory",
    "surface_rotated_memory_z": "surface_code:rotated_memory_z",
}

DEFAULT_REPETITION_DISTANCES: Final[tuple[int, ...]] = (3, 5, 7)
DEFAULT_REPETITION_RATES: Final[tuple[float, ...]] = (
    0.005,
    0.01,
    0.02,
    0.04,
    0.05,
    0.06,
    0.08,
    0.10,
    0.12,
    0.15,
)
DEFAULT_SURFACE_DISTANCES: Final[tuple[int, ...]] = (3, 5, 7)
DEFAULT_SURFACE_RATES: Final[tuple[float, ...]] = (
    0.002,
    0.004,
    0.006,
    0.008,
    0.010,
    0.012,
    0.015,
)


@dataclass(frozen=True, slots=True)
class CircuitNoiseModel:
    """Modelo de ruido de circuito depolarizante uniforme parametrizado por ``p``."""

    p: float

    def __post_init__(self) -> None:
        if isinstance(self.p, bool) or not math.isfinite(self.p) or not 0.0 <= self.p <= 0.5:
            raise ValueError(f"p debe estar en [0.0, 0.5]; recibido {self.p!r}")

    def stim_kwargs(self) -> dict[str, float]:
        """Devuelve los parámetros de ruido exactos para ``stim.Circuit.generated``."""
        return {
            "after_clifford_depolarization": float(self.p),
            "after_reset_flip_probability": float(self.p),
            "before_measure_flip_probability": float(self.p),
            "before_round_data_depolarization": float(self.p),
        }


@dataclass(frozen=True, slots=True)
class QecPointResult:
    """Resultado trazable de un punto ``(código, distancia, rondas, p, semilla)``."""

    code: CodeKind
    distance: int
    rounds: int
    physical_error_rate: float
    shots: int
    seed: int
    num_detectors: int
    num_observables: int
    logical_errors: int
    logical_error_rate: float
    ci95_low: float
    ci95_high: float
    per_round_error_rate: float | None
    per_round_ci95_low: float | None
    per_round_ci95_high: float | None

    def to_dict(self) -> dict[str, object]:
        return {
            "code": self.code,
            "distance": self.distance,
            "rounds": self.rounds,
            "physical_error_rate": self.physical_error_rate,
            "shots": self.shots,
            "seed": self.seed,
            "num_detectors": self.num_detectors,
            "num_observables": self.num_observables,
            "logical_errors": self.logical_errors,
            "logical_error_rate": self.logical_error_rate,
            "ci95_low": self.ci95_low,
            "ci95_high": self.ci95_high,
            "per_round_error_rate": self.per_round_error_rate,
            "per_round_ci95_low": self.per_round_ci95_low,
            "per_round_ci95_high": self.per_round_ci95_high,
        }


@dataclass(frozen=True, slots=True)
class CrossingBracket:
    """Intervalo empírico ``[p_low, p_high]`` donde se cruzan dos curvas de distancia."""

    code: CodeKind
    low_distance: int
    high_distance: int
    p_low: float
    p_high: float
    ci_separated: bool
    metric: QecMetric
    ci_separated_low: bool = False
    ci_separated_high: bool = False

    def to_dict(self) -> dict[str, object]:
        return {
            "code": self.code,
            "low_distance": self.low_distance,
            "high_distance": self.high_distance,
            "p_low": self.p_low,
            "p_high": self.p_high,
            "ci_separated": self.ci_separated,
            "ci_separated_low": self.ci_separated_low,
            "ci_separated_high": self.ci_separated_high,
            "metric": self.metric,
        }


@dataclass(frozen=True, slots=True)
class QecSweepReport:
    """Informe completo serializable de un barrido QEC reproducible."""

    schema: str
    collected_at_utc: str
    python_version: str
    platform_info: Mapping[str, str]
    library_versions: Mapping[str, str]
    noise_model_description: str
    points: tuple[QecPointResult, ...]
    crossings: tuple[CrossingBracket, ...]

    def to_dict(self) -> dict[str, object]:
        return {
            "schema": self.schema,
            "collected_at_utc": self.collected_at_utc,
            "python_version": self.python_version,
            "platform": dict(self.platform_info),
            "library_versions": dict(self.library_versions),
            "noise_model_description": self.noise_model_description,
            "points": [p.to_dict() for p in self.points],
            "crossings": [c.to_dict() for c in self.crossings],
        }


def _import_stim() -> Any:
    try:
        return importlib.import_module("stim")
    except ImportError as exc:
        raise EngineUnavailableError(
            "stim", "no instalado: instala el extra 'qec' (umbral[qec])"
        ) from exc


def _import_pymatching() -> Any:
    try:
        return importlib.import_module("pymatching")
    except ImportError as exc:
        raise EngineUnavailableError(
            "pymatching", "no instalado: instala el extra 'qec' (umbral[qec])"
        ) from exc


def _pkg_version(name: str) -> str:
    try:
        return importlib.metadata.version(name)
    except importlib.metadata.PackageNotFoundError:
        return "unavailable"


def _validate_distance_and_rounds(distance: int, rounds: int) -> None:
    if isinstance(distance, bool) or distance < 1 or (distance > 1 and distance % 2 == 0):
        raise ValueError(f"distance debe ser 1 o un entero impar >= 3; recibido {distance!r}")
    if isinstance(rounds, bool) or rounds < 1:
        raise ValueError(f"rounds debe ser un entero >= 1; recibido {rounds!r}")


def wilson_ci(successes: int, trials: int, *, z: float = WILSON_Z_95) -> tuple[float, float]:
    """Intervalo de confianza de Wilson para una proporción binomial ``k / n``."""
    if isinstance(trials, bool) or trials < 1:
        raise ValueError(f"trials debe ser entero >= 1; recibido {trials!r}")
    if isinstance(successes, bool) or not 0 <= successes <= trials:
        raise ValueError(f"successes fuera de [0, {trials}]: {successes!r}")
    if not math.isfinite(z) or z <= 0.0:
        raise ValueError(f"z debe ser finito y > 0; recibido {z!r}")

    n = float(trials)
    p_hat = successes / n
    z2 = z * z
    denom = 1.0 + z2 / n
    center = (p_hat + z2 / (2.0 * n)) / denom
    half = (z / denom) * math.sqrt((p_hat * (1.0 - p_hat) / n) + (z2 / (4.0 * n * n)))
    lo = max(0.0, min(center - half, p_hat))
    hi = min(1.0, max(center + half, p_hat))
    return lo, hi


def per_round_error_rate(logical_error_rate: float, rounds: int) -> float | None:
    """Convierte error lógico total en ``rounds`` rondas a tasa por ronda ``epsilon_L``.

    Asume errores lógicos estacionarios e i.i.d. por ronda, sin efectos de borde temporal ni
    correlaciones entre rondas. Con ``rounds = d`` pequeño, los efectos de borde pueden desplazar
    el cruce de ``epsilon_L`` respecto al cruce de ``p_L`` y al umbral asintótico.
    """
    if isinstance(rounds, bool) or rounds < 1:
        raise ValueError(f"rounds debe ser entero >= 1; recibido {rounds!r}")
    if not math.isfinite(logical_error_rate) or not 0.0 <= logical_error_rate <= 1.0:
        raise ValueError(f"logical_error_rate fuera de [0, 1]: {logical_error_rate!r}")
    if logical_error_rate == 0.0:
        return 0.0
    if logical_error_rate >= 0.5:
        return None
    return 0.5 * (1.0 - (1.0 - 2.0 * logical_error_rate) ** (1.0 / rounds))


def _unencoded_distance_one_circuit(rounds: int, noise: CircuitNoiseModel) -> Any:
    """Circuito base d=1 sin codificación (1 qubit de memoria) bajo el mismo parámetro ``p``."""
    stim = _import_stim()
    circuit: Any = stim.Circuit()
    circuit.append("R", [0])
    if noise.p > 0.0:
        circuit.append("X_ERROR", [0], noise.p)
    for _ in range(rounds):
        circuit.append("TICK")
        if noise.p > 0.0:
            circuit.append("DEPOLARIZE1", [0], noise.p)
    if noise.p > 0.0:
        circuit.append("X_ERROR", [0], noise.p)
    circuit.append("M", [0])
    circuit.append("OBSERVABLE_INCLUDE", [stim.target_rec(-1)], 0)
    return circuit


def build_memory_circuit(
    code: CodeKind, *, distance: int, rounds: int, noise: CircuitNoiseModel
) -> Any:
    """Construye el circuito Stim anotado para memoria cuántica (d=1 o impar d >= 3)."""
    _validate_distance_and_rounds(distance, rounds)
    if code not in _STIM_TASK_BY_CODE:
        raise ValueError(f"código QEC desconocido: {code!r}")
    if distance == 1:
        return _unencoded_distance_one_circuit(rounds, noise)
    stim = _import_stim()
    return stim.Circuit.generated(
        _STIM_TASK_BY_CODE[code],
        distance=distance,
        rounds=rounds,
        **noise.stim_kwargs(),
    )


def _decode_batch(
    circuit: Any,
    det_events: NDArray[np.bool_],
    obs_flips: NDArray[np.bool_],
    physical_error_rate: float,
    distance: int,
) -> NDArray[np.bool_]:
    if physical_error_rate == 0.0:
        if bool(np.any(det_events)):
            raise RuntimeError("se detectaron eventos de síndrome con ruido físico cero")
        return np.zeros_like(obs_flips, dtype=np.bool_)
    if distance == 1:
        return np.zeros_like(obs_flips, dtype=np.bool_)

    pymatching = _import_pymatching()
    dem = circuit.detector_error_model(decompose_errors=True)
    matcher = pymatching.Matching.from_detector_error_model(dem)
    predicted_raw = matcher.decode_batch(det_events)
    predicted = np.asarray(predicted_raw, dtype=np.bool_)
    if predicted.shape != obs_flips.shape:
        predicted = predicted.reshape(obs_flips.shape)
    return predicted


def evaluate_qec_point(  # noqa: PLR0913 - parámetros científicos explícitos por punto
    code: CodeKind,
    *,
    distance: int,
    rounds: int,
    physical_error_rate: float,
    shots: int,
    seed: int,
) -> QecPointResult:
    """Simula un punto QEC en Stim, decodifica con PyMatching y calcula IC Wilson 95 %."""
    noise = CircuitNoiseModel(p=physical_error_rate)
    circuit = build_memory_circuit(code, distance=distance, rounds=rounds, noise=noise)
    sample = sample_detectors(circuit, shots=shots, seed=seed)
    predicted = _decode_batch(
        circuit,
        sample.detection_events,
        sample.observable_flips,
        physical_error_rate,
        distance,
    )
    obs = sample.observable_flips
    if obs.ndim == 1:
        obs = obs[:, np.newaxis]
        predicted = predicted[:, np.newaxis]

    mismatches = np.any(predicted != obs, axis=1)
    logical_errors = int(np.count_nonzero(mismatches))
    p_l = logical_errors / float(shots)
    ci_lo, ci_hi = wilson_ci(logical_errors, shots)
    eps = per_round_error_rate(p_l, rounds)
    eps_lo = per_round_error_rate(ci_lo, rounds)
    eps_hi = per_round_error_rate(ci_hi, rounds)
    return QecPointResult(
        code=code,
        distance=distance,
        rounds=rounds,
        physical_error_rate=float(physical_error_rate),
        shots=shots,
        seed=seed,
        num_detectors=sample.num_detectors,
        num_observables=sample.num_observables,
        logical_errors=logical_errors,
        logical_error_rate=p_l,
        ci95_low=ci_lo,
        ci95_high=ci_hi,
        per_round_error_rate=eps,
        per_round_ci95_low=eps_lo,
        per_round_ci95_high=eps_hi,
    )


def run_qec_sweep(  # noqa: PLR0913 - parámetros científicos explícitos del barrido
    code: CodeKind,
    *,
    distances: Sequence[int],
    physical_rates: Sequence[float],
    shots: int,
    base_seed: int = 0,
    rounds_multiplier: int = 1,
) -> tuple[QecPointResult, ...]:
    """Ejecuta un barrido determinista ``(distancia, p)`` con ``rounds = d * rounds_multiplier``."""
    if isinstance(rounds_multiplier, bool) or rounds_multiplier < 1:
        raise ValueError(f"rounds_multiplier debe ser >= 1; recibido {rounds_multiplier!r}")
    results: list[QecPointResult] = []
    idx = 0
    for distance in distances:
        rounds = max(1, distance * rounds_multiplier)
        for p in physical_rates:
            seed = base_seed + idx * 1009
            results.append(
                evaluate_qec_point(
                    code,
                    distance=distance,
                    rounds=rounds,
                    physical_error_rate=p,
                    shots=shots,
                    seed=seed,
                )
            )
            idx += 1
    return tuple(results)


def _metric_triple(pt: QecPointResult, metric: QecMetric) -> tuple[float, float, float] | None:
    if metric == "logical_error_rate":
        return pt.logical_error_rate, pt.ci95_low, pt.ci95_high
    if (
        pt.per_round_error_rate is None
        or pt.per_round_ci95_low is None
        or pt.per_round_ci95_high is None
    ):
        return None
    return pt.per_round_error_rate, pt.per_round_ci95_low, pt.per_round_ci95_high


_DistSeries = Mapping[float, tuple[float, float, float]]


def _find_pair_crossings(
    code: CodeKind,
    dists: tuple[int, int],
    maps: tuple[_DistSeries, _DistSeries],
    metric: QecMetric,
) -> list[CrossingBracket]:
    d_low, d_high = dists
    map_low, map_high = maps
    common_ps = sorted(set(map_low) & set(map_high))
    brackets: list[CrossingBracket] = []
    idx = 0
    while idx < len(common_ps) - 1:
        p1 = common_ps[idx]
        v_lo_1, lo_1, _hi_1 = map_low[p1]
        v_hi_1, _lo_h1, hi_h1 = map_high[p1]
        if v_hi_1 >= v_lo_1:
            idx += 1
            continue
        nxt = idx + 1
        while nxt < len(common_ps) and map_high[common_ps[nxt]][0] == map_low[common_ps[nxt]][0]:
            nxt += 1
        if nxt < len(common_ps):
            p2 = common_ps[nxt]
            v_lo_2, _lo_2, hi_2 = map_low[p2]
            v_hi_2, lo_h2, _hi_h2 = map_high[p2]
            if v_hi_2 > v_lo_2:
                sep_low = hi_h1 < lo_1
                sep_high = hi_2 < lo_h2
                brackets.append(
                    CrossingBracket(
                        code=code,
                        low_distance=d_low,
                        high_distance=d_high,
                        p_low=p1,
                        p_high=p2,
                        ci_separated=sep_low and sep_high,
                        metric=metric,
                        ci_separated_low=sep_low,
                        ci_separated_high=sep_high,
                    )
                )
        idx = nxt
    return brackets


def find_crossing_brackets(
    points: Sequence[QecPointResult],
    *,
    code: CodeKind,
    metric: QecMetric = "logical_error_rate",
) -> tuple[CrossingBracket, ...]:
    """Detecta intervalos ``[p_low, p_high]`` donde se cruzan curvas de distancias adyacentes."""
    by_dist: dict[int, dict[float, tuple[float, float, float]]] = {}
    for pt in points:
        if pt.code != code or pt.distance < 3 or pt.physical_error_rate <= 0.0:
            continue
        triple = _metric_triple(pt, metric)
        if triple is not None:
            by_dist.setdefault(pt.distance, {})[pt.physical_error_rate] = triple

    sorted_dists = sorted(by_dist)
    brackets: list[CrossingBracket] = []
    for d_low, d_high in itertools.pairwise(sorted_dists):
        brackets.extend(
            _find_pair_crossings(code, (d_low, d_high), (by_dist[d_low], by_dist[d_high]), metric)
        )
    return tuple(brackets)


def render_qec_svg(
    points: Sequence[QecPointResult],
    *,
    code: CodeKind,
    title: str,
    run_id: str,
    metric: QecMetric = "logical_error_rate",
) -> str:
    """Genera el gráfico SVG log-log reutilizando ``umbral.reporting.plots.plot_qec_curve_svg``."""
    grouped: dict[int, list[DataPoint]] = {}
    zero_error_counts: dict[int, int] = {}
    for pt in points:
        if pt.code != code or pt.physical_error_rate <= 0.0:
            continue
        triple = _metric_triple(pt, metric)
        if triple is None:
            continue
        val, lo, hi = triple
        if val <= 0.0:
            # Con 0 errores la estimación puntual (0) no cabe en un eje logarítmico. En lugar de
            # descartar el punto (y, si todos son 0, la distancia entera), se dibuja en la cota
            # superior Wilson 95 % y se indica en la leyenda; no se inventa una cota inferior.
            if hi <= 0.0:
                continue
            zero_error_counts[pt.distance] = zero_error_counts.get(pt.distance, 0) + 1
            grouped.setdefault(pt.distance, []).append(
                DataPoint(x=pt.physical_error_rate, y=hi, y_low=hi, y_high=hi, run_id=run_id)
            )
            continue
        floor = min(val * 0.5, 0.5 / float(pt.shots))
        y_low = lo if lo > 0.0 else floor
        y_low = min(y_low, val)
        y_high = max(val, hi)
        grouped.setdefault(pt.distance, []).append(
            DataPoint(
                x=pt.physical_error_rate,
                y=val,
                y_low=y_low,
                y_high=y_high,
                run_id=run_id,
            )
        )

    if not grouped:
        raise ValueError(f"sin puntos positivos de {code!r} para graficar {metric!r}")

    def _series_name(d: int) -> str:
        zeros = zero_error_counts.get(d, 0)
        if zeros == 0:
            return f"d = {d}"
        return f"d = {d} ({zeros} con 0 errores: cota superior IC 95 %)"

    series = tuple(
        ChartSeries(name=_series_name(d), points=tuple(pts)) for d, pts in sorted(grouped.items())
    )
    y_label = (
        "Tasa de error logico por ronda (epsilon_L)"
        if metric == "per_round_error_rate"
        else "Tasa de error logico total (p_L)"
    )
    meta = ChartMeta(
        title=title,
        x_label="Tasa de error fisico de circuito (p)",
        y_label=y_label,
        result_kind="simulated",
        evidence_class="simulated",
        uncertainty_label="IC Wilson 95 %",
        run_ids=(run_id,),
    )
    return plot_qec_curve_svg(series, meta, log_x=True, log_y=True)


def _fmt_rate_ci(val: float | None, lo: float | None, hi: float | None) -> str:
    if val is None or lo is None or hi is None:
        return "n/a (>= 0.5)"
    return f"{val:.5f} [{lo:.5f}, {hi:.5f}]"


def _ci_sep_label(c: CrossingBracket) -> str:
    if c.ci_separated_low and c.ci_separated_high:
        return "IC 95 % disjuntos en ambos extremos"
    if c.ci_separated_low:
        return "IC 95 % disjuntos solo en p_low"
    if c.ci_separated_high:
        return "IC 95 % disjuntos solo en p_high"
    return "IC 95 % solapados en ambos extremos"


def _append_code_section(lines: list[str], report: QecSweepReport, code: CodeKind) -> None:
    pts = [p for p in report.points if p.code == code]
    if not pts:
        return
    label = "Codigo de repeticion" if code == "repetition_memory" else "Surface code rotado (Z)"
    lines.extend(
        [
            f"### {label} (`{code}`)",
            "",
            "| d | Rondas | p | Errores / shots | p_L [IC Wilson 95 %] | "
            "epsilon_L/ronda [IC 95 %] | Semilla |",
            "|---:|---:|---:|---:|---:|---:|---:|",
        ]
    )
    for pt in sorted(pts, key=lambda item: (item.distance, item.physical_error_rate)):
        pl_s = _fmt_rate_ci(pt.logical_error_rate, pt.ci95_low, pt.ci95_high)
        ep_s = _fmt_rate_ci(pt.per_round_error_rate, pt.per_round_ci95_low, pt.per_round_ci95_high)
        lines.append(
            f"| {pt.distance} | {pt.rounds} | {pt.physical_error_rate:.4f} | "
            f"{pt.logical_errors} / {pt.shots} | {pl_s} | {ep_s} | {pt.seed} |"
        )
    crosses = [c for c in report.crossings if c.code == code]
    lines.append("")
    if crosses:
        metric_name = crosses[0].metric
        lines.append(f"Intervalos empiricos de cruce (`{metric_name}`):")
        for c in crosses:
            sep = _ci_sep_label(c)
            lines.append(
                f"- `d={c.low_distance}` vs `d={c.high_distance}`: "
                f"`p in [{c.p_low:.4f}, {c.p_high:.4f}]` ({sep})"
            )
    else:
        lines.append("Sin cruce empirico detectado en la rejilla evaluada.")
    lines.append("")


def render_qec_markdown(report: QecSweepReport) -> str:
    """Renderiza un resumen Markdown compacto y trazable de un barrido QEC."""
    lines = [
        "## Resultados de simulacion QEC: Stim + PyMatching (#42)",
        "",
        f"- **Fecha (UTC):** `{report.collected_at_utc}`",
        f"- **Entorno:** `{report.platform_info.get('cpu', '-')}` "
        f"({report.platform_info.get('vcpu', '-')} vCPU, "
        f"`{report.platform_info.get('arch', '-')}`, Python `{report.python_version}`)",
        f"- **Bibliotecas:** `stim=={report.library_versions.get('stim', '-')}`, "
        f"`pymatching=={report.library_versions.get('pymatching', '-')}`",
        f"- **Modelo de ruido:** {report.noise_model_description}",
        "- **Clase de evidencia:** `simulated` (no medicion fisica ni datos de #140).",
        "",
    ]
    _append_code_section(lines, report, "repetition_memory")
    _append_code_section(lines, report, "surface_rotated_memory_z")
    return "\n".join(lines)


def _detect_cpu_model() -> str:
    cpuinfo = Path("/proc/cpuinfo")
    if cpuinfo.is_file():
        for line in cpuinfo.read_text(encoding="utf-8", errors="ignore").splitlines():
            if line.lower().startswith("model name"):
                return line.split(":", 1)[1].strip()
    return platform.processor() or platform.machine()


def _detect_git_sha() -> str:
    try:
        proc = subprocess.run(
            ["git", "rev-parse", "HEAD"],  # noqa: S607
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
        if proc.returncode == 0:
            return proc.stdout.strip()
    except OSError:
        pass
    return "unknown"


def run_default_sweeps(
    *, shots: int = 50_000, zero_noise_shots: int = 10_000, seed: int = 42
) -> QecSweepReport:
    """Ejecuta controles p=0 (d=1, 3) y barridos de repeticion y surface code rotado."""
    points: list[QecPointResult] = []
    idx = 0
    for code in ("repetition_memory", "surface_rotated_memory_z"):
        code_lit: CodeKind = code
        for d in (1, 3):
            points.append(
                evaluate_qec_point(
                    code_lit,
                    distance=d,
                    rounds=d,
                    physical_error_rate=0.0,
                    shots=zero_noise_shots,
                    seed=seed + idx * 97,
                )
            )
            idx += 1

    points.extend(
        run_qec_sweep(
            "repetition_memory",
            distances=DEFAULT_REPETITION_DISTANCES,
            physical_rates=DEFAULT_REPETITION_RATES,
            shots=shots,
            base_seed=seed + 10_000,
        )
    )
    points.extend(
        run_qec_sweep(
            "surface_rotated_memory_z",
            distances=DEFAULT_SURFACE_DISTANCES,
            physical_rates=DEFAULT_SURFACE_RATES,
            shots=shots,
            base_seed=seed + 50_000,
        )
    )

    crossings = (
        *find_crossing_brackets(points, code="repetition_memory"),
        *find_crossing_brackets(points, code="surface_rotated_memory_z"),
    )
    return QecSweepReport(
        schema=QEC_SWEEP_SCHEMA,
        collected_at_utc=datetime.now(UTC).isoformat(timespec="seconds"),
        python_version=platform.python_version(),
        platform_info={
            "os": f"{platform.system()} {platform.release()}",
            "arch": platform.machine(),
            "cpu": _detect_cpu_model(),
            "vcpu": str(os.cpu_count() or 0),
            "git_sha": _detect_git_sha(),
        },
        library_versions={
            "stim": _pkg_version("stim"),
            "pymatching": _pkg_version("pymatching"),
        },
        noise_model_description=NOISE_MODEL_DESCRIPTION,
        points=tuple(points),
        crossings=crossings,
    )


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Barridos QEC con Stim + PyMatching (#42)")
    parser.add_argument("--shots", type=int, default=50_000)
    parser.add_argument("--zero-noise-shots", type=int, default=10_000)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--run-id", default=None)
    parser.add_argument("--output-json", type=Path, required=True)
    parser.add_argument("--output-md", type=Path, default=None)
    parser.add_argument("--output-dir", type=Path, default=None)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = _build_parser().parse_args(argv)
    run_id = str(args.run_id or os.environ.get("QEC_RUN_ID") or f"qec-local-seed{args.seed}")
    report = run_default_sweeps(
        shots=args.shots, zero_noise_shots=args.zero_noise_shots, seed=args.seed
    )
    args.output_json.parent.mkdir(parents=True, exist_ok=True)
    args.output_json.write_text(json.dumps(report.to_dict(), indent=2) + "\n", encoding="utf-8")

    if args.output_md is not None:
        args.output_md.parent.mkdir(parents=True, exist_ok=True)
        args.output_md.write_text(render_qec_markdown(report), encoding="utf-8")

    if args.output_dir is not None:
        args.output_dir.mkdir(parents=True, exist_ok=True)
        rep_svg = render_qec_svg(
            report.points,
            code="repetition_memory",
            title="Codigo de repeticion (Stim + PyMatching, ruido de circuito uniforme)",
            run_id=run_id,
        )
        surf_svg = render_qec_svg(
            report.points,
            code="surface_rotated_memory_z",
            title="Surface code rotado Z (Stim + PyMatching, ruido de circuito uniforme)",
            run_id=run_id,
        )
        (args.output_dir / "qec-repetition-curve.svg").write_text(rep_svg, encoding="utf-8")
        (args.output_dir / "qec-surface-curve.svg").write_text(surf_svg, encoding="utf-8")

    zero_ok = all(p.logical_errors == 0 for p in report.points if p.physical_error_rate == 0.0)
    print(
        f"QEC sweep: {len(report.points)} puntos, "
        f"{len(report.crossings)} cruces empiricos, zero_noise_ok={zero_ok}"
    )
    return 0 if zero_ok else 1


if __name__ == "__main__":
    sys.exit(main())
