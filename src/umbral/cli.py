"""CLI del Core de UMBRAL: ``umbral list``, ``umbral validate`` y ``umbral run`` (#28).

Punto de entrada único (solo ``argparse`` de la biblioteca estándar) para personas y workflows:

- ``umbral list``: muestra experimentos registrados, motores y configuraciones TOML.
- ``umbral validate``: valida un resultado ``result.v1`` (JSON), una configuración TOML o
  parámetros frente al esquema del experimento.
- ``umbral run``: ejecuta un experimento recorriendo el ciclo de vida del Core y guarda un
  resultado validado contra ``result.v1.schema.json`` (o el registro de fallo/omisión).

Códigos de salida documentados:

- ``0``: éxito (listado, validación correcta o ejecución completada con veredicto ``pass``).
- ``1``: fallo durante la ejecución del motor o error de E/S.
- ``2``: uso incorrecto, experimento/motor desconocido, archivo inexistente o sintaxis inválida.
- ``3``: fallo de validación (esquema ``result.v1``, configuración TOML o parámetros inválidos).
- ``4``: ejecución completada y registrada, pero con veredicto ``fail`` o ``inconclusive``.
- ``5``: ejecución omitida (estado ``skipped``).
"""

from __future__ import annotations

import argparse
import importlib.metadata
import json
import os
import sys
import tempfile
from collections.abc import Mapping
from pathlib import Path
from typing import Any, Final, TextIO, cast

from umbral import __version__
from umbral.automation.proposals import build_real_simulator_evaluator
from umbral.benchmarking import (
    DEFAULT_REPETITIONS,
    DEFAULT_WARMUP,
    BenchmarkConfig,
    BenchmarkRequest,
    benchmark_experiment,
)
from umbral.core.config import (
    ConfigError,
    ExecutionConfig,
    ExperimentConfig,
    ParameterValidationError,
    load_experiment_config,
    load_experiments_dir,
    validate_parameters,
)
from umbral.core.contracts import EngineAdapter, JSONValue, Method, Params, Precision, Verdict
from umbral.core.environment import capture_environment
from umbral.core.lifecycle import LifecycleRun, RunRequest, run_experiment
from umbral.core.registry import ExperimentRegistry
from umbral.core.registry import default_registry as default_experiment_registry
from umbral.core.validation import ResultValidationError, dumps_result, loads_result
from umbral.engines.base import EngineRegistry, EngineUnavailableError
from umbral.engines.base import default_registry as default_engine_registry
from umbral.engines.ir import Circuit
from umbral.engines.selection import (
    NoFeasibleEngineError,
    SelectionConstraints,
    select_backend,
)
from umbral.optimization import (
    Budget,
    NSGA2Options,
    ParamValue,
    SearchOptions,
    SearchSpace,
    TPEOptions,
    builtin_engine_spaces,
    loads_search_space_json,
    loads_search_space_toml,
    nsga2_search,
    random_search,
    tpe_search,
)
from umbral.reporting import (
    ReportInputError,
    build_dashboard,
    build_report,
    plot_bundle_scaling_svg,
    render_csv,
    render_json,
    render_markdown,
    write_report,
)

__all__ = [
    "EXIT_ERROR",
    "EXIT_OK",
    "EXIT_SKIPPED",
    "EXIT_USAGE",
    "EXIT_VALIDATION_FAILED",
    "EXIT_VERDICT_FAILED",
    "add_subcommands",
    "dispatch",
]

EXIT_OK: Final = 0
EXIT_ERROR: Final = 1
EXIT_USAGE: Final = 2
EXIT_VALIDATION_FAILED: Final = 3
EXIT_VERDICT_FAILED: Final = 4
EXIT_SKIPPED: Final = 5

_METHODS: Final[tuple[Method, ...]] = (
    "statevector",
    "density-matrix",
    "mps",
    "stabilizer",
    "tn-contract",
)
_PRECISIONS: Final[tuple[Precision, ...]] = ("complex64", "complex128")
_ENGINE_PACKAGES: Final[Mapping[str, str]] = {
    "reference": "umbral",
    "aer": "qiskit-aer",
    "qsim": "qsimcirq",
    "stim": "stim",
}


def _emit_json(payload: Mapping[str, JSONValue], stream: TextIO) -> None:
    stream.write(json.dumps(payload, ensure_ascii=False, sort_keys=True, indent=2) + "\n")


def _write_atomic(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(text)
        tmp_path.replace(path)
    except BaseException:
        tmp_path.unlink(missing_ok=True)
        raise
    return path


def _engine_version(engine_name: str) -> str:
    pkg = _ENGINE_PACKAGES.get(engine_name)
    if pkg is not None:
        try:
            return importlib.metadata.version(pkg)
        except importlib.metadata.PackageNotFoundError:
            pass
    return __version__


def _parse_json_params(raw: str) -> dict[str, JSONValue]:
    try:
        parsed: object = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise ValueError(f"--params no es JSON válido: {exc}") from exc
    if not isinstance(parsed, dict):
        raise ValueError("--params debe ser un objeto JSON")
    return cast("dict[str, JSONValue]", parsed)


def _discover_configs(experiments_dir: Path | None) -> list[dict[str, JSONValue]]:
    directory = Path("experiments") if experiments_dir is None else experiments_dir
    if not directory.is_dir():
        return []
    found: list[dict[str, JSONValue]] = []
    for path in sorted(directory.glob("*.toml")):
        try:
            cfg = load_experiment_config(path)
        except ConfigError as exc:
            found.append({"path": str(path), "experiment_id": None, "error": str(exc)})
            continue
        found.append(
            {
                "path": str(path),
                "experiment_id": cfg.experiment_id,
                "cases": len(cfg.cases),
                "has_params": cfg.params is not None,
            }
        )
    return found


def _cmd_list(args: argparse.Namespace, out: TextIO) -> int:
    exp_registry = default_experiment_registry()
    eng_registry = default_engine_registry()
    configs = _discover_configs(args.experiments_dir)
    if args.json:
        exps: list[JSONValue] = list(exp_registry.ids())
        engines: dict[str, JSONValue] = dict(eng_registry.status())
        cfg_list: list[JSONValue] = list(configs)
        _emit_json({"experiments": exps, "engines": engines, "configs": cfg_list}, out)
        return EXIT_OK

    out.write("Experimentos registrados:\n")
    for exp_id in exp_registry.ids():
        out.write(f"  - {exp_id}\n")
    out.write("Motores:\n")
    for name, available in eng_registry.status().items():
        status = "disponible" if available else "no instalado"
        out.write(f"  - {name}: {status}\n")
    if configs:
        out.write("Configuraciones TOML:\n")
        for item in configs:
            out.write(f"  - {item['path']} ({item['experiment_id']})\n")
    return EXIT_OK


def _validate_result_file(path: Path, *, as_json: bool, out: TextIO, err: TextIO) -> int:
    try:
        result = loads_result(path.read_text(encoding="utf-8"))
    except OSError as exc:
        err.write(f"error al leer {path}: {exc}\n")
        return EXIT_USAGE
    except (ResultValidationError, json.JSONDecodeError) as exc:
        errors: list[JSONValue] = (
            list(exc.errors) if isinstance(exc, ResultValidationError) else [str(exc)]
        )
        if as_json:
            _emit_json(
                {"valid": False, "kind": "result.v1", "path": str(path), "errors": errors}, out
            )
        else:
            err.write(f"{exc}\n")
        return EXIT_VALIDATION_FAILED

    if as_json:
        _emit_json(
            {
                "valid": True,
                "kind": "result.v1",
                "path": str(path),
                "run_id": result.run_id,
                "experiment_id": result.experiment_id,
                "verdict": result.verdict.status,
            },
            out,
        )
    else:
        out.write(
            f"OK: {path} (result.v1, run_id={result.run_id}, "
            f"experiment_id={result.experiment_id})\n"
        )
    return EXIT_OK


def _emit_toml_failure(
    path: Path, errors: list[str], *, as_json: bool, out: TextIO, err: TextIO
) -> int:
    if as_json:
        payload_errors: list[JSONValue] = list(errors)
        _emit_json(
            {"valid": False, "kind": "toml", "path": str(path), "errors": payload_errors}, out
        )
    else:
        for item in errors:
            err.write(f"error: {item}\n")
    return EXIT_VALIDATION_FAILED


def _validate_toml_file(
    path: Path, args: argparse.Namespace, registry: ExperimentRegistry, out: TextIO, err: TextIO
) -> int:
    try:
        cfg = load_experiment_config(path)
    except OSError as exc:
        err.write(f"error al leer {path}: {exc}\n")
        return EXIT_USAGE
    except ConfigError as exc:
        return _emit_toml_failure(path, list(exc.errors), as_json=args.json, out=out, err=err)

    if cfg.experiment_id not in registry:
        msg = f"experimento no registrado en el catálogo: {cfg.experiment_id}"
        return _emit_toml_failure(path, [msg], as_json=args.json, out=out, err=err)

    if cfg.params is not None or args.case is not None:
        experiment = registry.get(cfg.experiment_id)
        try:
            target_params = _select_config_params(cfg, args.case)
            validate_parameters(experiment, target_params)
        except (IndexError, ParameterValidationError) as exc:
            errs = list(exc.errors) if isinstance(exc, ParameterValidationError) else [str(exc)]
            return _emit_toml_failure(path, errs, as_json=args.json, out=out, err=err)

    if args.json:
        _emit_json(
            {
                "valid": True,
                "kind": "toml",
                "path": str(path),
                "experiment_id": cfg.experiment_id,
                "cases": len(cfg.cases),
            },
            out,
        )
    else:
        out.write(f"OK: {path} (experiment_id={cfg.experiment_id}, cases={len(cfg.cases)})\n")
    return EXIT_OK


def _validate_inline_params(
    args: argparse.Namespace, registry: ExperimentRegistry, out: TextIO, err: TextIO
) -> int:
    if not args.experiment or not args.params:
        err.write("error: indica un archivo (.json/.toml) o --experiment junto con --params\n")
        return EXIT_USAGE
    try:
        experiment = registry.get(args.experiment)
        params = _parse_json_params(args.params)
    except (KeyError, ValueError) as exc:
        err.write(f"error: {exc}\n")
        return EXIT_USAGE
    try:
        validated = validate_parameters(experiment, params)
    except ParameterValidationError as exc:
        if args.json:
            errs: list[JSONValue] = list(exc.errors)
            _emit_json(
                {
                    "valid": False,
                    "kind": "params",
                    "experiment_id": experiment.id,
                    "errors": errs,
                },
                out,
            )
        else:
            err.write(f"{exc}\n")
        return EXIT_VALIDATION_FAILED
    if args.json:
        _emit_json(
            {
                "valid": True,
                "kind": "params",
                "experiment_id": experiment.id,
                "params": dict(validated),
            },
            out,
        )
    else:
        out.write(f"OK: parámetros válidos para {experiment.id}\n")
    return EXIT_OK


def _cmd_validate(args: argparse.Namespace, out: TextIO, err: TextIO) -> int:
    registry = default_experiment_registry()
    if args.target is None:
        return _validate_inline_params(args, registry, out, err)
    path = Path(args.target)
    if not path.is_file():
        err.write(f"error: archivo no encontrado: {path}\n")
        return EXIT_USAGE
    if path.suffix.lower() == ".toml":
        return _validate_toml_file(path, args, registry, out, err)
    return _validate_result_file(path, as_json=args.json, out=out, err=err)


def _select_config_params(cfg: ExperimentConfig, case_index: int | None) -> Params:
    if cfg.params is not None:
        if case_index is not None:
            raise IndexError("la configuración define [params], no [[case]]")
        return cfg.params
    if not cfg.cases:
        return {}
    idx = 0 if case_index is None else case_index
    if not 0 <= idx < len(cfg.cases):
        raise IndexError(f"--case {idx} fuera de rango (0..{len(cfg.cases) - 1})")
    return cfg.cases[idx].params


def _select_config_execution(cfg: ExperimentConfig, case_index: int | None) -> ExecutionConfig:
    if cfg.cases:
        idx = 0 if case_index is None else case_index
        if not 0 <= idx < len(cfg.cases):
            raise IndexError(f"--case {idx} fuera de rango (0..{len(cfg.cases) - 1})")
        return cfg.cases[idx].execution
    return cfg.execution


def _resolve_run_inputs(
    args: argparse.Namespace, exp_registry: ExperimentRegistry
) -> tuple[str, Params, ExecutionConfig]:
    target_path = Path(args.target)
    cfg: ExperimentConfig | None = None
    if args.config is not None:
        cfg = load_experiment_config(Path(args.config))
        exp_id = cfg.experiment_id
    elif target_path.suffix.lower() == ".toml" and target_path.is_file():
        cfg = load_experiment_config(target_path)
        exp_id = cfg.experiment_id
    else:
        exp_id = args.target
        if exp_id not in exp_registry:
            raise KeyError(f"experimento no registrado: {exp_id}")
        if args.params is None:
            catalog_dir = (
                Path("experiments") if args.experiments_dir is None else args.experiments_dir
            )
            if catalog_dir.is_dir():
                cfg = load_experiments_dir(catalog_dir).get(exp_id)

    base_exec = _select_config_execution(cfg, args.case) if cfg is not None else ExecutionConfig()
    if args.params is not None:
        params: Params = _parse_json_params(args.params)
    elif cfg is not None:
        params = _select_config_params(cfg, args.case)
    else:
        params = {}

    shots = None if args.exact else (base_exec.shots if args.shots is None else args.shots)
    execution = ExecutionConfig(
        method=base_exec.method if args.method is None else args.method,
        precision=base_exec.precision if args.precision is None else args.precision,
        shots=shots,
        repetitions=base_exec.repetitions if args.repetitions is None else args.repetitions,
        root_seed=args.seed,
        engines=(args.engine,) if args.engine is not None else base_exec.engines,
        result_kind=base_exec.result_kind,
        evidence_class=base_exec.evidence_class,
    )
    return exp_id, params, execution


def _choose_engine(
    eng_registry: EngineRegistry, requested: str | None, candidates: tuple[str, ...]
) -> tuple[str, str]:
    if requested is not None:
        if requested not in eng_registry.names():
            raise KeyError(f"motor no registrado: {requested}")
        return requested, f"motor pedido por CLI: {requested}"
    for name in candidates:
        if name in eng_registry.names() and eng_registry.is_available(name):
            return name, f"primer motor disponible de {list(candidates)}: {name}"
    first = candidates[0]
    if first not in eng_registry.names():
        raise KeyError(f"motor no registrado: {first}")
    return first, f"motor configurado (no disponible): {first}"


def _persist_run(run: LifecycleRun, out_dir: Path | None) -> Path | None:
    if out_dir is None:
        return None
    if run.result is not None:
        return _write_atomic(out_dir / f"{run.run_id}.result.json", dumps_result(run.result) + "\n")
    return _write_atomic(out_dir / f"{run.run_id}.lifecycle.json", run.dumps() + "\n")


def _run_exit_code(run: LifecycleRun) -> int:
    if run.state == "completed":
        if run.result is not None and run.result.verdict.passed:
            return EXIT_OK
        return EXIT_VERDICT_FAILED
    if run.state == "skipped":
        return EXIT_SKIPPED
    if run.failure is not None and run.failure.stage == "validated":
        return EXIT_VALIDATION_FAILED
    return EXIT_ERROR


def _resolve_auto_engine(
    args: argparse.Namespace,
    eng_registry: EngineRegistry,
    circuit: Circuit,
    execution: ExecutionConfig,
    env: Mapping[str, JSONValue],
) -> tuple[str, EngineAdapter, ExecutionConfig, str]:
    constraints = SelectionConstraints(
        shots=execution.shots,
        method=args.method,
        precision=args.precision,
        apply_time_ceilings=not getattr(args, "no_time_ceilings", False),
    )
    selected = select_backend(circuit, registry=eng_registry, env=env, constraints=constraints)
    updated = ExecutionConfig(
        method=selected.options.method,
        precision=selected.options.precision,
        shots=selected.options.shots,
        repetitions=execution.repetitions,
        root_seed=execution.root_seed,
        engines=(selected.engine_name,),
        result_kind=execution.result_kind,
        evidence_class=execution.evidence_class,
    )
    return selected.engine_name, selected.engine, updated, selected.selection_reason


def _cmd_run(args: argparse.Namespace, out: TextIO, err: TextIO) -> int:
    exp_registry = default_experiment_registry()
    eng_registry = default_engine_registry()
    env = capture_environment()
    try:
        exp_id, params, execution = _resolve_run_inputs(args, exp_registry)
        experiment = exp_registry.get(exp_id)
        if args.engine == "auto":
            program = experiment.build(validate_parameters(experiment, params))
            if not isinstance(program, Circuit):
                raise ValueError("la selección automática requiere un Circuit de la IR")
            engine_name, engine, execution, reason = _resolve_auto_engine(
                args, eng_registry, program, execution, env
            )
        else:
            engine_name, reason = _choose_engine(eng_registry, args.engine, execution.engines)
            engine = eng_registry.create(engine_name)
    except (KeyError, ValueError, ConfigError, IndexError, OSError) as exc:
        err.write(f"error: {exc}\n")
        return EXIT_USAGE
    except (EngineUnavailableError, NoFeasibleEngineError) as exc:
        err.write(f"error: {exc}\n")
        return EXIT_SKIPPED if args.skip_unavailable else EXIT_ERROR

    run = run_experiment(
        RunRequest(
            experiment=experiment,
            params=params,
            engine=engine,
            execution=execution,
            engine_version=_engine_version(engine_name),
            environment=env,
            selection_reason=reason,
            skip_if_unavailable=args.skip_unavailable,
            skip_if_infeasible=args.skip_unavailable,
        )
    )
    saved_path = _persist_run(run, args.out)
    summary: dict[str, JSONValue] = {
        "run_id": run.run_id,
        "experiment_id": run.experiment_id,
        "state": run.state,
        "engine": engine_name,
        "result_path": None if saved_path is None else str(saved_path),
        "verdict": None if run.result is None else run.result.verdict.status,
        "failure": None if run.failure is None else run.failure.to_dict(),
        "skip_reason": run.skip_reason,
    }
    _emit_json(summary, out)
    return _run_exit_code(run)


def _cmd_bench(args: argparse.Namespace, out: TextIO, err: TextIO) -> int:
    exp_registry = default_experiment_registry()
    eng_registry = default_engine_registry()
    env = capture_environment()
    try:
        exp_id, params, execution = _resolve_run_inputs(args, exp_registry)
        experiment = exp_registry.get(exp_id)
        if args.engine == "auto":
            program = experiment.build(validate_parameters(experiment, params))
            if not isinstance(program, Circuit):
                raise ValueError("la selección automática requiere un Circuit de la IR")
            engine_name, engine, execution, reason = _resolve_auto_engine(
                args, eng_registry, program, execution, env
            )
        else:
            engine_name, reason = _choose_engine(eng_registry, args.engine, execution.engines)
            engine = eng_registry.create(engine_name)
        config = BenchmarkConfig(
            warmup=args.warmup,
            repetitions=args.repetitions,
            root_seed=args.seed,
            isolate_subprocesses=not args.in_process,
            compute_fidelity=args.fidelity,
        )
        result = benchmark_experiment(
            BenchmarkRequest(
                experiment=experiment,
                params=params,
                engine=engine,
                options=execution.engine_options(),
                config=config,
                engine_version=_engine_version(engine_name),
                selection_reason=reason,
                environment=env,
            )
        )
    except ParameterValidationError as exc:
        err.write(f"error: {exc}\n")
        return EXIT_VALIDATION_FAILED
    except (KeyError, ValueError, ConfigError, IndexError, OSError) as exc:
        err.write(f"error: {exc}\n")
        return EXIT_USAGE
    except (EngineUnavailableError, NoFeasibleEngineError, RuntimeError) as exc:
        err.write(f"error: {exc}\n")
        return EXIT_ERROR

    saved_path: Path | None = None
    if args.out is not None:
        saved_path = _write_atomic(
            args.out / f"{result.run_id}.result.json", dumps_result(result) + "\n"
        )
    summary: dict[str, JSONValue] = {
        "run_id": result.run_id,
        "experiment_id": result.experiment_id,
        "engine": engine_name,
        "repetitions": result.repetitions,
        "warmup": args.warmup,
        "wall_s_median": result.summary["wall_s_median"],
        "wall_s_iqr": result.summary["wall_s_iqr"],
        "peak_rss_bytes_median": result.summary["peak_rss_bytes_median"],
        "verdict": result.verdict.status,
        "result_path": None if saved_path is None else str(saved_path),
    }
    _emit_json(summary, out)
    return EXIT_OK if result.verdict.passed else EXIT_VERDICT_FAILED


def _add_bench_parser(subcommands: Any) -> None:
    bench_p: argparse.ArgumentParser = subcommands.add_parser(
        "bench",
        help="Ejecuta un benchmark con warmup, repeticiones, RSS pico y resumen estadístico.",
    )
    bench_p.add_argument("target", help="ID del experimento registrado o ruta a un archivo .toml.")
    bench_p.add_argument(
        "--seed", type=int, default=0, help="Semilla raíz (uint64, por defecto 0)."
    )
    bench_p.add_argument(
        "--warmup",
        type=int,
        default=DEFAULT_WARMUP,
        help=f"Repeticiones de calentamiento descartadas (por defecto {DEFAULT_WARMUP}).",
    )
    bench_p.add_argument(
        "--repetitions",
        type=int,
        default=DEFAULT_REPETITIONS,
        help=f"Repeticiones medidas (por defecto {DEFAULT_REPETITIONS}).",
    )
    bench_p.add_argument(
        "--out",
        type=Path,
        default=None,
        help="Directorio de salida para escribir <run_id>.result.json.",
    )
    bench_p.add_argument("--params", default=None, help="Parámetros del experimento como JSON.")
    bench_p.add_argument("--config", type=Path, default=None, help="Archivo TOML de configuración.")
    bench_p.add_argument(
        "--experiments-dir",
        type=Path,
        default=None,
        help="Directorio donde buscar TOML por defecto si se omite --params y --config.",
    )
    bench_p.add_argument("--case", type=int, default=None, help="Índice [[case]] del TOML.")
    bench_p.add_argument(
        "--engine",
        default=None,
        help="Motor a usar (p. ej. auto, reference, aer, qsim, stim, tn).",
    )
    bench_p.add_argument("--method", choices=_METHODS, default=None, help="Método de simulación.")
    bench_p.add_argument(
        "--precision", choices=_PRECISIONS, default=None, help="Precisión numérica."
    )
    bench_p.add_argument("--shots", type=int, default=None, help="Número de disparos (muestreo).")
    bench_p.add_argument(
        "--exact", action="store_true", help="Fuerza cálculo exacto de probabilidades (shots=None)."
    )
    bench_p.add_argument(
        "--no-time-ceilings",
        action="store_true",
        help=(
            "Con --engine auto, ignora los techos de qubits medidos en 90 s en un runner "
            "estándar (#13); la memoria sigue limitando."
        ),
    )
    bench_p.add_argument(
        "--in-process",
        action="store_true",
        help="Mide en el mismo proceso en lugar de aislar cada repetición en un subproceso.",
    )
    bench_p.add_argument(
        "--fidelity",
        action="store_true",
        help="Calcula fidelidad clásica frente al motor de referencia (n <= 16).",
    )


def _write_optional_plots(bundle: Any, out_dir: Path) -> list[Path]:
    created: list[Path] = []
    for metric in ("wall_s", "peak_rss_bytes"):
        try:
            svg = plot_bundle_scaling_svg(bundle, metric=metric)
        except ValueError:
            continue
        target = out_dir / f"scaling-{metric}.svg"
        target.write_text(svg, encoding="utf-8")
        created.append(target)
    return created


def _cmd_report(args: argparse.Namespace, out: TextIO, err: TextIO) -> int:
    if (args.format in ("all", "dashboard") or args.plots) and args.out is None:
        err.write("error: --format all/dashboard y --plots requieren --out <directorio>\n")
        return EXIT_USAGE
    try:
        bundle = build_report(args.inputs, title=args.title)
    except ReportInputError as exc:
        err.write(f"error: {exc}\n")
        return EXIT_USAGE if "ruta no encontrada" in str(exc) else EXIT_VALIDATION_FAILED

    if args.format == "dashboard":
        site = build_dashboard(bundle, args.out)
        for path in site.files:
            out.write(f"{path}\n")
        return EXIT_OK

    if args.out is not None:
        written = write_report(bundle, args.out, fmt=args.format)
        if args.plots:
            plot_dir = args.out if args.format == "all" else args.out.parent
            written.extend(_write_optional_plots(bundle, plot_dir))
        for path in written:
            out.write(f"{path}\n")
        return EXIT_OK

    renderers = {"md": render_markdown, "csv": render_csv, "json": render_json}
    out.write(renderers[args.format](bundle))
    return EXIT_OK


def _add_report_parser(subcommands: Any) -> None:
    rep_p: argparse.ArgumentParser = subcommands.add_parser(
        "report",
        help="Genera informes MD/CSV/JSON, SVGs o dashboard estático desde resultados validados.",
    )
    rep_p.add_argument(
        "inputs",
        nargs="+",
        type=Path,
        help="Archivos o directorios con resultados (result.v1, hardware_run, .jsonl, .jsonl.gz).",
    )
    rep_p.add_argument(
        "--format",
        choices=("md", "csv", "json", "all", "dashboard"),
        default="md",
        help="Formato de salida (md, csv, json, all o dashboard con --out <directorio>).",
    )
    rep_p.add_argument(
        "--out",
        type=Path,
        default=None,
        help="Archivo de salida (o directorio si --format all); por defecto stdout.",
    )
    rep_p.add_argument(
        "--title",
        default="Informe de resultados UMBRAL",
        help="Título del informe.",
    )
    rep_p.add_argument(
        "--plots",
        action="store_true",
        help="Genera también gráficos SVG estáticos de escalado (requiere --out).",
    )


def _load_tune_space(target: str) -> SearchSpace:
    builtins = builtin_engine_spaces()
    if target in builtins:
        return builtins[target]
    path = Path(target)
    if not path.is_file():
        raise FileNotFoundError(f"espacio de búsqueda no encontrado: {target}")
    text = path.read_text(encoding="utf-8")
    if path.suffix.lower() == ".json":
        return loads_search_space_json(text)
    return loads_search_space_toml(text)


def _synthetic_space_evaluator(
    space: SearchSpace,
) -> Any:
    def _eval(candidate: Mapping[str, ParamValue], seed: int) -> tuple[dict[str, float], Verdict]:
        del seed
        score = 0.0
        for p in space.parameters:
            val = candidate[p.name]
            if isinstance(val, bool):
                score += 0.0 if val else 0.5
            elif isinstance(val, (int, float)):
                score += abs(float(val)) * 1e-3
            else:
                score += 0.01 * (len(val) % 5)
        metrics: dict[str, float] = {
            "wall_s_median": 0.01 + score,
            "peak_rss_bytes_median": 32_000_000.0 + score * 1000.0,
            "fidelity_median": 0.999,
        }
        for term in space.objective.terms:
            metrics.setdefault(term.metric, 0.01 + score)
        return metrics, Verdict("pass", "evaluación sintética")

    return _eval


def _cmd_tune(args: argparse.Namespace, out: TextIO, err: TextIO) -> int:
    try:
        space = _load_tune_space(args.space)
        budget = Budget(max_trials=args.trials, max_wall_s=args.budget_s)
        out_jsonl = None if args.out is None else Path(args.out) / "trials.jsonl"
        opts = SearchOptions(budget=budget, seed=args.seed, out_jsonl=out_jsonl)
    except (FileNotFoundError, OSError, ValueError) as exc:
        err.write(f"error: {exc}\n")
        return EXIT_USAGE

    if args.synthetic_demo:
        evaluator = _synthetic_space_evaluator(space)
        eval_mode = "synthetic_demo"
    else:
        try:
            evaluator = build_real_simulator_evaluator(
                space,
                engine_name=args.engine,
                repetitions=2,
            )
        except EngineUnavailableError as exc:
            err.write(f"skipped: {exc} (usa --engine reference o --synthetic-demo)\n")
            return EXIT_SKIPPED
        except (ValueError, TypeError) as exc:
            err.write(f"error: {exc}\n")
            return EXIT_USAGE
        eval_mode = "real_simulator"

    if args.strategy == "tpe":
        run = tpe_search(space, evaluator, options=TPEOptions(search=opts))
    elif args.strategy == "nsga2":
        pareto_out = None if args.out is None else Path(args.out) / "pareto-front.json"
        pop = min(20, max(4, args.trials // 2)) if args.trials is not None else 20
        run = nsga2_search(
            space,
            evaluator,
            options=NSGA2Options(search=opts, population_size=pop, pareto_out_json=pareto_out),
        )
    else:
        run = random_search(space, evaluator, options=opts)
    payload = run.to_dict()
    payload["evaluation_mode"] = eval_mode
    if eval_mode == "synthetic_demo":
        payload["evidence_class"] = "synthetic_demo"
    if args.out is not None:
        out_dir = Path(args.out)
        out_dir.mkdir(parents=True, exist_ok=True)
        _write_atomic(
            out_dir / "tuning-summary.json",
            json.dumps(payload, indent=2, sort_keys=True, ensure_ascii=False) + "\n",
        )
    _emit_json(payload, out)
    return EXIT_OK


def _add_tune_parser(subcommands: Any) -> None:
    tune_p: argparse.ArgumentParser = subcommands.add_parser(
        "tune",
        help="Ejecuta búsqueda reproducible de configuraciones dentro de la allowlist (#49).",
    )
    tune_p.add_argument(
        "space",
        help="Nombre de espacio incorporado (qsim, tn) o ruta a archivo TOML/JSON.",
    )
    tune_p.add_argument(
        "--strategy",
        choices=("random", "tpe", "nsga2"),
        default="random",
        help="Estrategia de búsqueda (por defecto random).",
    )
    tune_p.add_argument(
        "--engine",
        choices=("auto", "reference", "qsim", "tn"),
        default="auto",
        help="Motor de simulación real para evaluar candidatos (por defecto auto).",
    )
    tune_p.add_argument(
        "--synthetic-demo",
        action="store_true",
        help="Usa evaluador sintético explícito de demostración (nunca evidencia real).",
    )
    tune_p.add_argument("--trials", type=int, default=10, help="Presupuesto máximo de ensayos.")
    tune_p.add_argument(
        "--budget-s", type=float, default=None, help="Presupuesto máximo de tiempo en segundos."
    )
    tune_p.add_argument("--seed", type=int, default=0, help="Semilla raíz reproducible.")
    tune_p.add_argument(
        "--out",
        type=Path,
        default=None,
        help="Directorio de salida para trials.jsonl y tuning-summary.json.",
    )


def add_subcommands(subcommands: Any) -> None:
    """Registra ``list``, ``validate``, ``run``, ``bench``, ``report`` y ``tune``."""
    list_p: argparse.ArgumentParser = subcommands.add_parser(
        "list", help="Lista experimentos, motores y archivos TOML."
    )
    list_p.add_argument("--json", action="store_true", help="Salida en JSON canónico.")
    list_p.add_argument(
        "--experiments-dir",
        type=Path,
        default=None,
        help="Directorio con configuraciones TOML (por defecto ./experiments si existe).",
    )

    val_p: argparse.ArgumentParser = subcommands.add_parser(
        "validate",
        help="Valida un resultado result.v1 (JSON), un TOML de experimento o parámetros.",
    )
    val_p.add_argument("target", nargs="?", default=None, help="Ruta a un .json o .toml.")
    val_p.add_argument("--experiment", default=None, help="ID del experimento para --params.")
    val_p.add_argument("--params", default=None, help="Objeto JSON de parámetros a validar.")
    val_p.add_argument("--case", type=int, default=None, help="Índice [[case]] en un TOML.")
    val_p.add_argument("--json", action="store_true", help="Salida en JSON canónico.")

    run_p: argparse.ArgumentParser = subcommands.add_parser(
        "run", help="Ejecuta un experimento y guarda su resultado validado."
    )
    run_p.add_argument("target", help="ID del experimento registrado o ruta a un archivo .toml.")
    run_p.add_argument("--seed", type=int, default=0, help="Semilla raíz (uint64, por defecto 0).")
    run_p.add_argument(
        "--out",
        type=Path,
        default=None,
        help="Directorio de salida para escribir <run_id>.result.json.",
    )
    run_p.add_argument("--params", default=None, help="Parámetros del experimento como JSON.")
    run_p.add_argument("--config", type=Path, default=None, help="Archivo TOML de configuración.")
    run_p.add_argument(
        "--experiments-dir",
        type=Path,
        default=None,
        help="Directorio donde buscar TOML por defecto si se omite --params y --config.",
    )
    run_p.add_argument("--case", type=int, default=None, help="Índice [[case]] del TOML.")
    run_p.add_argument(
        "--engine",
        default=None,
        help="Motor a usar (p. ej. auto, reference, aer, qsim, stim, tn).",
    )
    run_p.add_argument("--method", choices=_METHODS, default=None, help="Método de simulación.")
    run_p.add_argument("--precision", choices=_PRECISIONS, default=None, help="Precisión numérica.")
    run_p.add_argument("--shots", type=int, default=None, help="Número de disparos (muestreo).")
    run_p.add_argument(
        "--exact", action="store_true", help="Fuerza cálculo exacto de probabilidades (shots=None)."
    )
    run_p.add_argument(
        "--no-time-ceilings",
        action="store_true",
        help=(
            "Con --engine auto, ignora los techos de qubits medidos en 90 s en un runner "
            "estándar (#13); la memoria sigue limitando."
        ),
    )
    run_p.add_argument("--repetitions", type=int, default=None, help="Número de repeticiones.")
    run_p.add_argument(
        "--skip-unavailable",
        action="store_true",
        help="Marca skipped (código 5) si el motor no está disponible o no cabe en memoria.",
    )
    _add_bench_parser(subcommands)
    _add_report_parser(subcommands)
    _add_tune_parser(subcommands)


def dispatch(
    args: argparse.Namespace, *, out: TextIO | None = None, err: TextIO | None = None
) -> int:
    """Despacha los subcomandos del Core y utilidades (``list``..``tune``)."""
    stdout = sys.stdout if out is None else out
    stderr = sys.stderr if err is None else err
    if args.command == "list":
        return _cmd_list(args, stdout)
    handlers = {
        "validate": _cmd_validate,
        "run": _cmd_run,
        "bench": _cmd_bench,
        "report": _cmd_report,
        "tune": _cmd_tune,
    }
    handler = handlers.get(args.command)
    if handler is not None:
        return handler(args, stdout, stderr)
    return EXIT_USAGE
