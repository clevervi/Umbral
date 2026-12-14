"""Motor de benchmarks de UMBRAL (#44, METHODOLOGY §3).

Mide uniformemente cualquier experimento o función calibrada:

- ``warmup`` repeticiones descartadas + ``repetitions`` repeticiones medidas.
- Tiempo de pared con ``time.perf_counter_ns()``.
- Tiempo de CPU (usuario y sistema) con ``os.times()``.
- Memoria pico (RSS máximo) mediante aislamiento en subproceso
  (``python -m umbral.benchmarking._worker``) o medición en proceso.
- Métricas de circuito (qubits, profundidad, puertas por aridad) y fidelidad opcional frente a
  :class:`~umbral.engines.reference.ReferenceEngine`.
- Resumen estadístico robusto (mediana, IQR, IC 95 % bootstrap determinista) empaquetado en
  :class:`~umbral.core.contracts.Result` validado contra ``result.v1.schema.json`` con captura
  completa de entorno (``environment.v1``, #26).
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any, Final, cast

from umbral import __version__
from umbral.benchmarking._worker import current_peak_rss_bytes
from umbral.benchmarking.stats import (
    DEFAULT_BOOTSTRAP_RESAMPLES,
    DEFAULT_CONFIDENCE,
    MetricSummary,
    circuit_metrics,
    distribution_fidelity,
    summarize_samples,
)
from umbral.core.config import validate_parameters
from umbral.core.contracts import (
    EngineAdapter,
    EngineInfo,
    EngineOptions,
    EngineOutput,
    Environment,
    Experiment,
    JSONValue,
    Metrics,
    Params,
    Result,
    Verdict,
)
from umbral.core.environment import capture_environment
from umbral.core.seeding import component_seed, derive_seed, new_run_id, seed_tree
from umbral.core.validation import result_to_dict
from umbral.engines.ir import Circuit
from umbral.engines.reference import ReferenceEngine

__all__ = [
    "DEFAULT_REPETITIONS",
    "DEFAULT_WARMUP",
    "BenchmarkConfig",
    "BenchmarkRequest",
    "CallableBenchmark",
    "benchmark_callable",
    "benchmark_experiment",
    "current_peak_rss_bytes",
]

DEFAULT_WARMUP: Final = 1
"""Warmups descartados por defecto (METHODOLOGY §3, provisional hasta #17)."""
DEFAULT_REPETITIONS: Final = 10
"""Repeticiones medidas por defecto (METHODOLOGY §3, provisional hasta #17)."""
_WORKER_TIMEOUT_S: Final = 300.0
_MAX_REFERENCE_FIDELITY_QUBITS: Final = 16


@dataclass(frozen=True, slots=True)
class BenchmarkConfig:
    """Parámetros del protocolo de medición de un benchmark."""

    warmup: int = DEFAULT_WARMUP
    repetitions: int = DEFAULT_REPETITIONS
    root_seed: int = 0
    confidence: float = DEFAULT_CONFIDENCE
    bootstrap_resamples: int = DEFAULT_BOOTSTRAP_RESAMPLES
    isolate_subprocesses: bool = True
    compute_fidelity: bool = False

    def __post_init__(self) -> None:
        if isinstance(self.warmup, bool) or self.warmup < 0:
            raise ValueError(f"warmup debe ser entero >= 0; recibido {self.warmup!r}")
        if isinstance(self.repetitions, bool) or self.repetitions < 1:
            raise ValueError(f"repetitions debe ser entero >= 1; recibido {self.repetitions!r}")
        if isinstance(self.root_seed, bool) or not 0 <= self.root_seed < (1 << 64):
            raise ValueError(f"root_seed fuera de [0, 2**64): {self.root_seed!r}")
        if not 0.0 < self.confidence < 1.0:
            raise ValueError(f"confidence debe estar en (0, 1); recibido {self.confidence}")
        if isinstance(self.bootstrap_resamples, bool) or self.bootstrap_resamples < 1:
            raise ValueError("bootstrap_resamples debe ser entero >= 1")


@dataclass(frozen=True, slots=True)
class BenchmarkRequest:
    """Entrada completa para :func:`benchmark_experiment`."""

    experiment: Experiment
    params: Params
    engine: EngineAdapter
    options: EngineOptions
    config: BenchmarkConfig = field(default_factory=BenchmarkConfig)
    engine_version: str = __version__
    selection_reason: str | None = None
    environment: Environment | None = None


@dataclass(frozen=True, slots=True)
class CallableBenchmark:
    """Resultado de medir una función arbitraria (p. ej. carga sintética calibrada)."""

    warmup: int
    repetitions: int
    samples: tuple[Mapping[str, float], ...]
    wall_summary: MetricSummary
    cpu_summary: MetricSummary
    peak_rss_summary: MetricSummary


def _measure_once_callable(fn: Callable[[], object]) -> dict[str, float]:
    times_before = os.times()
    t0 = time.perf_counter_ns()
    fn()
    elapsed_ns = time.perf_counter_ns() - t0
    times_after = os.times()
    cpu_user = max(0.0, float(times_after.user) - float(times_before.user))
    cpu_sys = max(0.0, float(times_after.system) - float(times_before.system))
    return {
        "wall_s": elapsed_ns / 1e9,
        "cpu_user_s": cpu_user,
        "cpu_system_s": cpu_sys,
        "cpu_s": cpu_user + cpu_sys,
        "peak_rss_bytes": float(current_peak_rss_bytes()),
    }


def benchmark_callable(
    fn: Callable[[], object],
    *,
    warmup: int = DEFAULT_WARMUP,
    repetitions: int = DEFAULT_REPETITIONS,
    seed: int = 0,
    confidence: float = DEFAULT_CONFIDENCE,
) -> CallableBenchmark:
    """Mide ``fn`` con ``warmup`` descartados y ``repetitions`` repeticiones (``perf_counter_ns``).

    Útil para calibración y pruebas de exactitud del cronómetro con cargas sintéticas conocidas.
    """
    cfg = BenchmarkConfig(
        warmup=warmup, repetitions=repetitions, root_seed=seed, confidence=confidence
    )
    for _ in range(cfg.warmup):
        fn()
    samples = tuple(_measure_once_callable(fn) for _ in range(cfg.repetitions))
    boot_seed = derive_seed(cfg.root_seed, "benchmark_callable", "bootstrap")
    return CallableBenchmark(
        warmup=cfg.warmup,
        repetitions=cfg.repetitions,
        samples=samples,
        wall_summary=summarize_samples(
            [s["wall_s"] for s in samples], confidence=cfg.confidence, seed=boot_seed
        ),
        cpu_summary=summarize_samples(
            [s["cpu_s"] for s in samples], confidence=cfg.confidence, seed=boot_seed + 1
        ),
        peak_rss_summary=summarize_samples(
            [s["peak_rss_bytes"] for s in samples], confidence=cfg.confidence, seed=boot_seed + 2
        ),
    )


def _run_worker(
    experiment_id: str,
    params: Mapping[str, JSONValue],
    engine_name: str,
    options: EngineOptions,
    seed: int,
) -> tuple[dict[str, float], EngineOutput, Verdict]:
    payload = {
        "experiment_id": experiment_id,
        "params": dict(params),
        "engine_name": engine_name,
        "method": options.method,
        "precision": options.precision,
        "shots": options.shots,
        "seed": seed,
    }
    proc = subprocess.run(  # noqa: S603 - worker interno con argumentos constantes
        [sys.executable, "-m", "umbral.benchmarking._worker"],
        input=json.dumps(payload, ensure_ascii=False),
        capture_output=True,
        text=True,
        timeout=_WORKER_TIMEOUT_S,
        check=False,
    )
    if proc.returncode != 0:
        raise RuntimeError(
            f"subproceso de benchmark falló (código {proc.returncode}): {proc.stderr.strip()}"
        )
    data = cast("dict[str, Any]", json.loads(proc.stdout))
    raw_out = cast("dict[str, Any]", data["output"])
    output = EngineOutput(
        probabilities=cast("Mapping[str, float] | None", raw_out["probabilities"]),
        counts=cast("Mapping[str, int] | None", raw_out["counts"]),
    )
    raw_verdict = cast("dict[str, Any]", data["verdict"])
    verdict = Verdict(
        status=raw_verdict["status"],
        detail=raw_verdict["detail"],
        max_error=raw_verdict["max_error"],
    )
    metrics: dict[str, float] = {
        "wall_s": float(data["wall_s"]),
        "cpu_user_s": float(data["cpu_user_s"]),
        "cpu_system_s": float(data["cpu_system_s"]),
        "cpu_s": float(data["cpu_s"]),
        "peak_rss_bytes": float(data["peak_rss_bytes"]),
    }
    return metrics, output, verdict


def _run_in_process(
    request: BenchmarkRequest, validated_params: Params, circuit: Circuit, seed: int
) -> tuple[dict[str, float], EngineOutput, Verdict]:
    times_before = os.times()
    t0 = time.perf_counter_ns()
    output = request.engine.run(circuit, request.options, seed)
    elapsed_ns = time.perf_counter_ns() - t0
    times_after = os.times()
    verdict = request.experiment.validate(validated_params, output)
    cpu_user = max(0.0, float(times_after.user) - float(times_before.user))
    cpu_sys = max(0.0, float(times_after.system) - float(times_before.system))
    metrics = {
        "wall_s": elapsed_ns / 1e9,
        "cpu_user_s": cpu_user,
        "cpu_system_s": cpu_sys,
        "cpu_s": cpu_user + cpu_sys,
        "peak_rss_bytes": float(current_peak_rss_bytes()),
    }
    return metrics, output, verdict


def _aggregate_verdicts(verdicts: Sequence[Verdict]) -> Verdict:
    if len(verdicts) == 1:
        return verdicts[0]
    for status in ("fail", "inconclusive"):
        for verdict in verdicts:
            if verdict.status == status:
                return verdict
    errors = [v.max_error for v in verdicts if v.max_error is not None]
    max_err = max(errors) if errors else None
    return Verdict("pass", f"{len(verdicts)}/{len(verdicts)} repeticiones superadas", max_err)


def _reference_output(circuit: Circuit, cfg: BenchmarkConfig) -> EngineOutput | None:
    if not cfg.compute_fidelity or circuit.num_qubits > _MAX_REFERENCE_FIDELITY_QUBITS:
        return None
    return ReferenceEngine().run(circuit, EngineOptions("statevector", "complex128"), seed=0)


def _build_summary(
    per_rep: Sequence[Mapping[str, float]],
    c_metrics: Mapping[str, float],
    cfg: BenchmarkConfig,
) -> dict[str, float]:
    boot_seed = derive_seed(cfg.root_seed, "benchmark", "bootstrap")
    wall = summarize_samples(
        [m["wall_s"] for m in per_rep],
        confidence=cfg.confidence,
        resamples=cfg.bootstrap_resamples,
        seed=boot_seed,
    )
    cpu = summarize_samples(
        [m["cpu_s"] for m in per_rep],
        confidence=cfg.confidence,
        resamples=cfg.bootstrap_resamples,
        seed=boot_seed + 1,
    )
    rss = summarize_samples(
        [m["peak_rss_bytes"] for m in per_rep],
        confidence=cfg.confidence,
        resamples=cfg.bootstrap_resamples,
        seed=boot_seed + 2,
    )
    summary: dict[str, float] = {
        "warmup": float(cfg.warmup),
        "repetitions": float(cfg.repetitions),
        **c_metrics,
        **wall.to_flat_dict("wall_s"),
        **cpu.to_flat_dict("cpu_s"),
        **rss.to_flat_dict("peak_rss_bytes"),
    }
    if all("fidelity" in m for m in per_rep):
        fid = summarize_samples(
            [m["fidelity"] for m in per_rep],
            confidence=cfg.confidence,
            resamples=cfg.bootstrap_resamples,
            seed=boot_seed + 3,
        )
        summary.update(fid.to_flat_dict("fidelity"))
    return summary


def benchmark_experiment(request: BenchmarkRequest, *, run_id: str | None = None) -> Result:
    """Ejecuta un benchmark completo de ``request.experiment`` y devuelve un ``Result`` validado."""
    cfg = request.config
    validated_params = validate_parameters(request.experiment, request.params)
    program = request.experiment.build(validated_params)
    if not isinstance(program, Circuit):
        raise TypeError(
            f"el experimento {request.experiment.id!r} devolvió {type(program).__name__}; "
            "el motor de benchmarks requiere un Circuit de la IR"
        )
    c_metrics = circuit_metrics(program).to_numeric_dict()
    env = capture_environment() if request.environment is None else request.environment
    seeds = seed_tree(cfg.root_seed, request.experiment.id, dict(validated_params), cfg.repetitions)
    ref_out = _reference_output(program, cfg)

    # Warmup descartado.
    for idx in range(cfg.warmup):
        warm_seed = derive_seed(cfg.root_seed, "warmup", idx)
        if cfg.isolate_subprocesses:
            _run_worker(
                request.experiment.id,
                validated_params,
                request.engine.name,
                request.options,
                warm_seed,
            )
        else:
            _run_in_process(request, validated_params, program, warm_seed)

    per_rep: list[Metrics] = []
    verdicts: list[Verdict] = []
    for rep_seed in seeds.repetitions:
        eng_seed = component_seed(rep_seed, "engine")
        if cfg.isolate_subprocesses:
            rep_metrics, output, verdict = _run_worker(
                request.experiment.id,
                validated_params,
                request.engine.name,
                request.options,
                eng_seed,
            )
        else:
            rep_metrics, output, verdict = _run_in_process(
                request, validated_params, program, eng_seed
            )
        row: dict[str, float] = {**rep_metrics, **c_metrics}
        if ref_out is not None:
            row["fidelity"] = distribution_fidelity(output, ref_out)
        per_rep.append(row)
        verdicts.append(verdict)

    result = Result(
        run_id=new_run_id() if run_id is None else run_id,
        experiment_id=request.experiment.id,
        result_kind="simulated",
        evidence_class="simulated",
        params=validated_params,
        seeds=seeds,
        environment=env,
        engine=EngineInfo(
            name=request.engine.name,
            version=request.engine_version,
            method=request.options.method,
            precision=request.options.precision,
        ),
        selection_reason=request.selection_reason,
        metrics=tuple(per_rep),
        summary=_build_summary(per_rep, c_metrics, cfg),
        verdict=_aggregate_verdicts(verdicts),
    )
    result_to_dict(result)
    return result
