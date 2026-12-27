"""Corrección de errores cuánticos: código de repetición y surface code (#42, S45).

Reproduce experimentos de memoria cuántica bajo ruido de circuito depolarizante uniforme con
Stim (reutilizando :func:`umbral.engines.stim.sample_detectors`) y decodificación MWPM con
PyMatching (Sparse Blossom).

Modelo de ruido uniforme de circuito (parámetro físico ``p``) de #42:
- ``after_clifford_depolarization = p``
- ``after_reset_flip_probability = p``
- ``before_measure_flip_probability = p``
- ``before_round_data_depolarization = p``

La sección P2c de #140 simula aparte clases de error calibradas de la ejecución 7 en escenarios
condicionados (``simulated``), sin usar 0,89 %/0,21 % como ``p`` uniforme ni estimar umbrales;
sus tablas se regeneran en :mod:`tests.correctness.test_qec`. No presenta resultados simulados
como mediciones físicas ni modifica registros históricos. ``stim`` y ``pymatching`` se importan
de forma perezosa desde el extra opcional ``qec``; ``umbral.core`` no introduce dependencias
nuevas.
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
    "P2C_BASE_SEED",
    "P2C_DISTANCES",
    "P2C_EVIDENCE",
    "P2C_SHOTS",
    "QEC_SWEEP_SCHEMA",
    "WILSON_Z_95",
    "CircuitNoiseModel",
    "CodeKind",
    "CrossingBracket",
    "ErrorClassCorner",
    "ErrorClassDuration",
    "ErrorClassKind",
    "ErrorClassPoint",
    "ErrorClassScenario",
    "QecMetric",
    "QecPointResult",
    "QecSweepReport",
    "build_error_class_circuit",
    "build_memory_circuit",
    "error_class_results_markdown",
    "error_class_scenarios",
    "error_class_scenarios_markdown",
    "evaluate_error_class_point",
    "evaluate_qec_point",
    "find_crossing_brackets",
    "per_round_error_rate",
    "render_qec_markdown",
    "render_qec_svg",
    "run_default_sweeps",
    "run_error_class_simulation",
    "run_qec_sweep",
    "wilson_ci",
]

QEC_SWEEP_SCHEMA: Final = "umbral.qec_sweep.v1"
WILSON_Z_95: Final = 1.959963984540054

P2C_DISTANCES: Final = (3, 5, 7)
P2C_SHOTS: Final = 50_000
P2C_BASE_SEED: Final = 1000
P2C_EVIDENCE: Final = "simulated"

CodeKind = Literal["repetition_memory", "surface_rotated_memory_z"]
QecMetric = Literal["logical_error_rate", "per_round_error_rate"]
ErrorClassCorner = Literal["low", "high"]
ErrorClassDuration = Literal["a", "b", "c"]
ErrorClassKind = Literal["reposo", "spam_un_qubit", "dos_qubits", "combinado"]

_P2C_CLASSES: Final[tuple[ErrorClassKind, ...]] = (
    "reposo",
    "spam_un_qubit",
    "dos_qubits",
    "combinado",
)
_P2C_CLASS_LABELS: Final[Mapping[ErrorClassKind, str]] = {
    "reposo": "Reposo (clase 0)",
    "spam_un_qubit": "SPAM + H (clase 1)",
    "dos_qubits": "CZ (clase 2)",
    "combinado": "Combinado (0+1+2)",
}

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


@dataclass(frozen=True, slots=True)
class ErrorClassScenario:
    """Esquina de calibración (baja/alta) y duración (a/b/c) de P2c de #140.

    Las tasas son errores de canal ``estimated`` de la ejecución 7: reposo sesgado con
    T1/T2, SPAM agregado, H de un qubit (3/2·r_sx) y CZ de dos qubits (5/4·r_cz). La esquina
    mezcla mínimos o máximos por clase sobre los qubits usados; no es un solo qubit físico.
    """

    name: str
    corner: ErrorClassCorner
    duration: ErrorClassDuration
    duration_s: float
    idle_qubit: int
    idle_xy: float
    idle_z: float
    spam: float
    one_qubit: float
    two_qubit: float

    def __post_init__(self) -> None:
        if self.corner not in {"low", "high"}:
            raise ValueError(f"corner debe ser 'low' o 'high'; recibido {self.corner!r}")
        if self.duration not in {"a", "b", "c"}:
            raise ValueError(f"duration debe ser 'a', 'b' o 'c'; recibido {self.duration!r}")
        values = {
            "duration_s": self.duration_s,
            "idle_xy": self.idle_xy,
            "idle_z": self.idle_z,
            "spam": self.spam,
            "one_qubit": self.one_qubit,
            "two_qubit": self.two_qubit,
        }
        if not all(math.isfinite(v) for v in values.values()):
            raise ValueError("las tasas y la duración deben ser finitas")
        if self.duration_s <= 0.0:
            raise ValueError("duration_s debe ser > 0")
        if min(self.idle_xy, self.idle_z, self.spam, self.one_qubit, self.two_qubit) < 0.0:
            raise ValueError("las tasas de error deben ser >= 0")
        if 2.0 * self.idle_xy + self.idle_z > 1.0:
            raise ValueError("p_X + p_Y + p_Z del reposo debe ser <= 1")
        if max(self.spam, self.one_qubit, self.two_qubit) > 1.0:
            raise ValueError("las tasas de error deben ser <= 1")


@dataclass(frozen=True, slots=True)
class ErrorClassPoint:
    """Punto de simulación P2c (``simulated``) para una clase y una distancia."""

    scenario: str
    active_class: ErrorClassKind
    distance: int
    rounds: int
    shots: int
    seed: int
    logical_errors: int
    logical_error_rate: float
    ci95_low: float
    ci95_high: float
    per_cycle_error_rate: float | None
    per_cycle_ci95_low: float | None
    per_cycle_ci95_high: float | None
    evidence: str = P2C_EVIDENCE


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


def _decode_events(
    circuit: Any,
    det_events: NDArray[np.bool_],
    obs_flips: NDArray[np.bool_],
) -> NDArray[np.bool_]:
    pymatching = _import_pymatching()
    dem = circuit.detector_error_model(decompose_errors=True)
    matcher = pymatching.Matching.from_detector_error_model(dem)
    predicted_raw = matcher.decode_batch(det_events)
    predicted = np.asarray(predicted_raw, dtype=np.bool_)
    if predicted.shape != obs_flips.shape:
        predicted = predicted.reshape(obs_flips.shape)
    return predicted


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
    return _decode_events(circuit, det_events, obs_flips)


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


def _p2c_used_qubits(run: Mapping[str, Any]) -> list[int]:
    qubits = {int(q) for circuit in run["circuits"] for q in (circuit.get("layout") or ())}
    if not qubits:
        raise ValueError("la ejecución no declara qubits usados en layout")
    return sorted(qubits)


def _p2c_number(container: Mapping[str, Any], key: str, label: str) -> float:
    value = container.get(key)
    if value is None:
        raise ValueError(f"falta {label}")
    number = float(value)
    if not math.isfinite(number):
        raise ValueError(f"{label} no es finito")
    return number


def _p2c_gate_value(
    mapping: Mapping[tuple[str, tuple[int, ...]], float],
    name: str,
    qubit: int,
    label: str,
) -> float:
    value = mapping.get((name, (qubit,)))
    if value is None:
        raise ValueError(f"falta {label} para el qubit {qubit}")
    return value


def _p2c_idle_rates(t: float, t1: float, t2: float) -> tuple[float, float]:
    if not all(math.isfinite(v) for v in (t, t1, t2)):
        raise ValueError("duración, T1 y T2 deben ser finitos")
    if t <= 0.0 or t1 <= 0.0 or t2 <= 0.0 or t2 > 2.0 * t1:
        raise ValueError("se necesita t > 0, T1 > 0 y 0 < T2 <= 2·T1")
    xy = -math.expm1(-t / t1) / 4.0
    z = -math.expm1(-t / t2) / 2.0 - xy
    if xy < 0.0 or z < 0.0 or 2.0 * xy + z > 1.0:
        raise ValueError("probabilidades del reposo fuera de [0, 1]")
    return xy, z


def _p2c_cz_rates(run: Mapping[str, Any], used: Sequence[int]) -> list[float]:
    used_set = set(used)
    raw = run["calibration"]["two_qubit_gate_errors"]
    edges: dict[tuple[int, int], float] = {}
    for key, value in raw.items():
        parts = str(key).split("_")
        if len(parts) != 3 or parts[0] != "cz":
            continue
        try:
            first, second = int(parts[1]), int(parts[2])
        except ValueError:
            continue
        if first == second or first not in used_set or second not in used_set:
            continue
        rate = float(value)
        if not math.isfinite(rate) or not 0.0 <= rate <= 1.0:
            raise ValueError(f"tasa cz inválida para {key!r}: {rate!r}")
        edge = (min(first, second), max(first, second))
        if edge in edges and not math.isclose(edges[edge], rate, rel_tol=1e-12):
            raise ValueError(f"tasas cz inconsistentes para la arista {edge}")
        edges[edge] = rate
    if not edges:
        raise ValueError("faltan errores cz de los qubits usados en la ejecución")
    rates = [1.25 * rate for rate in edges.values()]
    if any(not 0.0 <= rate <= 1.0 for rate in rates):
        raise ValueError("tasa de dos qubits fuera de [0, 1]")
    return rates


def error_class_scenarios(  # noqa: PLR0912, PLR0915 - tasas y seis escenarios explícitos
    prediction: Mapping[str, Any], run: Mapping[str, Any]
) -> tuple[ErrorClassScenario, ...]:
    """Seis escenarios P2c (esquinas baja/alta y duraciones a/b/c) desde la calibración de #140.

    Las tasas son ``estimated``: reposo sesgado con T1/T2 (eco) y duración (a) ``measure_2``
    (inferior o incompleto), (b) ``measure_reset`` o (c) ``readout_length_s + reset_2``; SPAM
    agregado (``readout_error``); H como 3/2·r_sx; CZ como 5/4·r_cz (capa, no desnuda). Las
    esquinas toman mínimos o máximos por clase sobre los qubits y aristas usados.
    """
    used = _p2c_used_qubits(run)
    gate_errors: dict[tuple[str, tuple[int, ...]], float] = {}
    gate_lengths: dict[tuple[str, tuple[int, ...]], float] = {}
    for gate in prediction["calibration"]["gates"]:
        key = (str(gate["gate"]), tuple(int(q) for q in gate["qubits"]))
        if gate.get("error") is not None:
            gate_errors[key] = float(gate["error"])
        if gate.get("length_s") is not None:
            gate_lengths[key] = float(gate["length_s"])

    run_qubits: Mapping[str, Mapping[str, Any]] = run["calibration"]["qubits"]
    pred_qubits: Mapping[str, Mapping[str, Any]] = prediction["calibration"]["qubits"]
    readouts: dict[int, float] = {}
    singles: dict[int, float] = {}
    for qubit in used:
        record = run_qubits.get(str(qubit))
        if record is None:
            raise ValueError(f"falta la calibración del qubit {qubit}")
        readout = _p2c_number(record, "readout_error", f"readout_error q{qubit}")
        if not 0.0 <= readout <= 1.0:
            raise ValueError(f"readout_error fuera de [0, 1] en q{qubit}: {readout!r}")
        readouts[qubit] = readout
        sx_rate = _p2c_gate_value(gate_errors, "sx", qubit, "error sx")
        if not 0.0 <= sx_rate <= 1.0:
            raise ValueError(f"error sx fuera de [0, 1] en q{qubit}: {sx_rate!r}")
        one_rate = 1.5 * sx_rate
        if one_rate > 1.0:
            raise ValueError(f"error de un qubit fuera de [0, 1] en q{qubit}: {one_rate!r}")
        singles[qubit] = one_rate
    cz_rates = _p2c_cz_rates(run, used)

    scenarios: list[ErrorClassScenario] = []
    for duration in ("a", "b", "c"):
        idles: dict[int, tuple[float, float, float]] = {}
        for qubit in used:
            record = run_qubits[str(qubit)]
            t1 = _p2c_number(record, "t1_s", f"t1_s q{qubit}")
            t2 = _p2c_number(record, "t2_s", f"t2_s q{qubit}")
            if duration == "a":
                t = _p2c_gate_value(gate_lengths, "measure_2", qubit, "duración measure_2")
            elif duration == "b":
                t = _p2c_gate_value(gate_lengths, "measure_reset", qubit, "duración measure_reset")
            else:
                pred_record = pred_qubits.get(str(qubit))
                if pred_record is None:
                    raise ValueError(f"falta la predicción del qubit {qubit}")
                readout_length = _p2c_number(
                    pred_record, "readout_length_s", f"readout_length_s q{qubit}"
                )
                reset_length = _p2c_gate_value(gate_lengths, "reset_2", qubit, "duración reset_2")
                t = readout_length + reset_length
            xy, z = _p2c_idle_rates(t, t1, t2)
            idles[qubit] = (t, xy, z)
        low_q = min(used, key=lambda q: 2.0 * idles[q][1] + idles[q][2])
        high_q = max(used, key=lambda q: 2.0 * idles[q][1] + idles[q][2])
        corners: tuple[tuple[ErrorClassCorner, int], ...] = (("low", low_q), ("high", high_q))
        for corner, qubit in corners:
            t, xy, z = idles[qubit]
            scenarios.append(
                ErrorClassScenario(
                    name=f"{corner}_{duration}",
                    corner=corner,
                    duration=duration,
                    duration_s=t,
                    idle_qubit=qubit,
                    idle_xy=xy,
                    idle_z=z,
                    spam=min(readouts.values()) if corner == "low" else max(readouts.values()),
                    one_qubit=(min(singles.values()) if corner == "low" else max(singles.values())),
                    two_qubit=min(cz_rates) if corner == "low" else max(cz_rates),
                )
            )
    return tuple(scenarios)


def _p2c_active_noise(
    scenario: ErrorClassScenario, active_class: ErrorClassKind
) -> tuple[float, float, float, float, float]:
    if active_class == "reposo":
        return scenario.idle_xy, scenario.idle_z, 0.0, 0.0, 0.0
    if active_class == "spam_un_qubit":
        return 0.0, 0.0, scenario.spam, scenario.one_qubit, 0.0
    if active_class == "dos_qubits":
        return 0.0, 0.0, 0.0, 0.0, scenario.two_qubit
    if active_class == "combinado":
        return (
            scenario.idle_xy,
            scenario.idle_z,
            scenario.spam,
            scenario.one_qubit,
            scenario.two_qubit,
        )
    raise ValueError(f"clase de error desconocida: {active_class!r}")


def build_error_class_circuit(
    scenario: ErrorClassScenario,
    active_class: ErrorClassKind,
    *,
    distance: int,
    rounds: int,
) -> Any:
    """Circuito Stim de memoria Z rotada con las clases de error de #140 activas.

    Inyecta reposo sesgado (``PAULI_CHANNEL_1`` en datos tras ``MR``), SPAM agregado
    (``X_ERROR`` antes de ``M``/``MR``), H de un qubit (``DEPOLARIZE1`` tras ``H``) y CZ de dos
    qubits (``DEPOLARIZE2`` tras cada ``CX``). Es un circuito estándar con CX nativas, no la
    compilación CZ+H de D4; no modela fugas, diafonía, errores coherentes ni conectividad
    heavy-hex. Las clases inactivas quedan a cero.
    """
    _validate_distance_and_rounds(distance, rounds)
    idle_xy, idle_z, spam, one_qubit, two_qubit = _p2c_active_noise(scenario, active_class)
    stim = _import_stim()
    flat = stim.Circuit.generated(
        "surface_code:rotated_memory_z", distance=distance, rounds=rounds
    ).flattened()
    measurements = [inst for inst in flat if inst.name == "M"]
    if not measurements:
        raise RuntimeError("el circuito QEC generado no contiene una medida final M")
    data_targets = [int(target.value) for target in measurements[-1].targets_copy()]
    if not data_targets:
        raise RuntimeError("no se pudieron identificar los qubits de datos del circuito")
    out = stim.Circuit()
    for inst in flat:
        name = inst.name
        targets = inst.targets_copy()
        if name in {"M", "MR"}:
            if spam > 0.0:
                out.append("X_ERROR", targets, spam)
            out.append(inst)
            if name == "MR" and (idle_xy > 0.0 or idle_z > 0.0):
                out.append("PAULI_CHANNEL_1", data_targets, [idle_xy, idle_xy, idle_z])
        elif name == "CX":
            out.append(inst)
            if two_qubit > 0.0:
                out.append("DEPOLARIZE2", targets, two_qubit)
        elif name == "H":
            out.append(inst)
            if one_qubit > 0.0:
                out.append("DEPOLARIZE1", targets, one_qubit)
        else:
            out.append(inst)
    return out


def evaluate_error_class_point(  # noqa: PLR0913 - parámetros científicos explícitos
    scenario: ErrorClassScenario,
    active_class: ErrorClassKind,
    *,
    distance: int,
    rounds: int,
    shots: int,
    seed: int,
) -> ErrorClassPoint:
    """Simula un punto P2c (``simulated``) y devuelve errores lógicos e IC Wilson 95 %."""
    if isinstance(shots, bool) or shots < 1:
        raise ValueError(f"shots debe ser entero >= 1; recibido {shots!r}")
    circuit = build_error_class_circuit(scenario, active_class, distance=distance, rounds=rounds)
    sample = sample_detectors(circuit, shots=shots, seed=seed)
    predicted = _decode_events(circuit, sample.detection_events, sample.observable_flips)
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
    return ErrorClassPoint(
        scenario=scenario.name,
        active_class=active_class,
        distance=distance,
        rounds=rounds,
        shots=shots,
        seed=seed,
        logical_errors=logical_errors,
        logical_error_rate=p_l,
        ci95_low=ci_lo,
        ci95_high=ci_hi,
        per_cycle_error_rate=eps,
        per_cycle_ci95_low=eps_lo,
        per_cycle_ci95_high=eps_hi,
    )


def run_error_class_simulation(  # noqa: PLR0913 - selección y muestreo explícitos
    prediction: Mapping[str, Any],
    run: Mapping[str, Any],
    *,
    scenarios: Sequence[ErrorClassScenario] | None = None,
    classes: Sequence[ErrorClassKind] = _P2C_CLASSES,
    distances: Sequence[int] = P2C_DISTANCES,
    shots: int = P2C_SHOTS,
    base_seed: int = P2C_BASE_SEED,
) -> tuple[ErrorClassPoint, ...]:
    """Ejecuta P2c con semilla ``base_seed + d``, ``rounds = d`` y evidencia ``simulated``."""
    chosen = error_class_scenarios(prediction, run) if scenarios is None else tuple(scenarios)
    points: list[ErrorClassPoint] = []
    for scenario in chosen:
        for active_class in classes:
            for distance in distances:
                points.append(
                    evaluate_error_class_point(
                        scenario,
                        active_class,
                        distance=distance,
                        rounds=distance,
                        shots=shots,
                        seed=base_seed + distance,
                    )
                )
    return tuple(points)


def _p2c_fixed(value: float, digits: int) -> str:
    return f"{value:.{digits}f}".replace(".", ",")


def _p2c_int(value: int) -> str:
    return f"{value:,}".replace(",", " ")


def _p2c_percent(value: float, digits: int = 3) -> str:
    return _p2c_fixed(100.0 * value, digits) + " %"


def _p2c_rate_ci(value: float | None, low: float | None, high: float | None) -> str:
    if value is None or low is None or high is None:
        return "n/a (>= 0,5)"
    return f"{_p2c_fixed(value, 5)} [{_p2c_fixed(low, 5)}, {_p2c_fixed(high, 5)}]"


def error_class_scenarios_markdown(scenarios: Sequence[ErrorClassScenario]) -> str:
    """Tabla Markdown de tasas de canal ``estimated`` por escenario P2c."""
    lines = [
        "| Escenario | Esquina | Duración | `t` (µs) | Qubit | "
        "`p_X=p_Y` | `p_Z` | SPAM | H (1Q) | CZ (2Q) |",
        "|---|---|---|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for sc in scenarios:
        cells = (
            f"`{sc.name}`",
            "baja" if sc.corner == "low" else "alta",
            sc.duration,
            _p2c_fixed(sc.duration_s * 1e6, 3),
            str(sc.idle_qubit),
            _p2c_percent(sc.idle_xy),
            _p2c_percent(sc.idle_z),
            _p2c_percent(sc.spam),
            _p2c_percent(sc.one_qubit),
            _p2c_percent(sc.two_qubit),
        )
        lines.append("| " + " | ".join(cells) + " |")
    return "\n".join(lines) + "\n"


def error_class_results_markdown(points: Sequence[ErrorClassPoint]) -> str:
    """Tabla Markdown de resultados P2c (``simulated``) con IC Wilson 95 %."""
    lines = [
        "| Escenario | Clase | `d` | Rondas | Errores / shots | "
        "`p_L` [IC Wilson 95 %] | `ε`/ciclo [IC 95 %] | Semilla |",
        "|---|---|---:|---:|---:|---:|---:|---:|",
    ]
    for point in points:
        cells = (
            f"`{point.scenario}`",
            _P2C_CLASS_LABELS[point.active_class],
            str(point.distance),
            str(point.rounds),
            f"{point.logical_errors} / {_p2c_int(point.shots)}",
            _p2c_rate_ci(point.logical_error_rate, point.ci95_low, point.ci95_high),
            _p2c_rate_ci(
                point.per_cycle_error_rate,
                point.per_cycle_ci95_low,
                point.per_cycle_ci95_high,
            ),
            str(point.seed),
        )
        lines.append("| " + " | ".join(cells) + " |")
    return "\n".join(lines) + "\n"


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
