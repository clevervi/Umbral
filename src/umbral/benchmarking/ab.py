"""Comparación A/B intercalada entre dos checkouts/commits en la misma VM (#56, METHODOLOGY §3).

Ejecuta pares intercalados (``ABAB...`` o ``ABBA...``) invocando el worker aislado
(``umbral.benchmarking._worker``) de cada checkout en su propio entorno virtual, compara
``wall_s``, ``cpu_s`` y ``peak_rss_bytes`` con :func:`umbral.benchmarking.compare.compare_samples`,
aplica la puerta de corrección del candidato (``METHODOLOGY.md`` §3.5) y emite informes
deterministas en Markdown y JSON.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any, Final, cast

from umbral.benchmarking.compare import (
    Arm,
    CompareConfig,
    ComparisonReport,
    PairOrderLabel,
    compare_paired_samples,
    pair_orders,
)
from umbral.benchmarking.runner import DEFAULT_REPETITIONS, DEFAULT_WARMUP, aggregate_verdicts
from umbral.core.config import load_experiments_dir, validate_parameters
from umbral.core.contracts import EngineOptions, JSONValue, Method, Params, Precision, Verdict
from umbral.core.registry import default_registry as default_experiment_registry
from umbral.core.seeding import component_seed, derive_seed, seed_tree

__all__ = [
    "AB_REPORT_SCHEMA",
    "ABBenchmarkConfig",
    "ABBenchmarkResult",
    "ArmEndpoint",
    "main",
    "render_ab_markdown",
    "run_ab_between_interpreters",
]

AB_REPORT_SCHEMA: Final = "umbral.ab_benchmark.v1"
_WORKER_TIMEOUT_S: Final = 300.0
_METRICS: Final[tuple[str, ...]] = ("wall_s", "cpu_s", "peak_rss_bytes")


@dataclass(frozen=True, slots=True)
class ArmEndpoint:
    """Checkout e intérprete Python aislados de uno de los dos brazos (``base`` o ``head``)."""

    label: str
    ref: str
    python: Path
    repo_dir: Path


@dataclass(frozen=True, slots=True)
class ABBenchmarkConfig:
    """Parámetros de una comparación A/B intercalada entre dos commits."""

    experiment_id: str
    params: Params
    engine_name: str
    options: EngineOptions
    compare: CompareConfig = field(default_factory=CompareConfig)


@dataclass(frozen=True, slots=True)
class ABBenchmarkResult:
    """Resultado completo de una comparación A/B entre dos refs en el mismo job."""

    base: ArmEndpoint
    head: ArmEndpoint
    experiment_id: str
    engine_name: str
    order_executed: tuple[Arm, ...]
    base_verdict: Verdict
    head_verdict: Verdict
    base_samples: tuple[Mapping[str, float], ...]
    head_samples: tuple[Mapping[str, float], ...]
    reports: Mapping[str, ComparisonReport]

    @property
    def primary_report(self) -> ComparisonReport:
        """Informe estadístico principal (tiempo de pared ``wall_s``)."""
        return self.reports["wall_s"]

    def to_dict(self) -> dict[str, JSONValue]:
        """Serializa el resultado A/B completo a tipos JSON puros."""
        order_list: list[JSONValue] = list(self.order_executed)
        base_rows: list[JSONValue] = [
            cast("dict[str, JSONValue]", dict(row)) for row in self.base_samples
        ]
        head_rows: list[JSONValue] = [
            cast("dict[str, JSONValue]", dict(row)) for row in self.head_samples
        ]
        rep_map: dict[str, JSONValue] = {k: v.to_dict() for k, v in self.reports.items()}
        return {
            "schema": AB_REPORT_SCHEMA,
            "experiment_id": self.experiment_id,
            "engine_name": self.engine_name,
            "base": {"label": self.base.label, "ref": self.base.ref},
            "head": {"label": self.head.label, "ref": self.head.ref},
            "order_executed": order_list,
            "base_verdict": {
                "status": self.base_verdict.status,
                "detail": self.base_verdict.detail,
            },
            "head_verdict": {
                "status": self.head_verdict.status,
                "detail": self.head_verdict.detail,
            },
            "primary_verdict": self.primary_report.verdict,
            "reports": rep_map,
            "base_samples": base_rows,
            "head_samples": head_rows,
        }


def _run_arm_worker(
    endpoint: ArmEndpoint,
    cfg: ABBenchmarkConfig,
    seed: int,
) -> tuple[dict[str, float], Verdict]:
    payload = {
        "experiment_id": cfg.experiment_id,
        "params": dict(cfg.params),
        "engine_name": cfg.engine_name,
        "method": cfg.options.method,
        "precision": cfg.options.precision,
        "shots": cfg.options.shots,
        "seed": seed,
    }
    proc = subprocess.run(  # noqa: S603 - intérprete aislado del brazo en ArmEndpoint
        [str(endpoint.python), "-m", "umbral.benchmarking._worker"],
        cwd=endpoint.repo_dir,
        input=json.dumps(payload, ensure_ascii=False),
        capture_output=True,
        text=True,
        timeout=_WORKER_TIMEOUT_S,
        check=False,
    )
    if proc.returncode != 0:
        raise RuntimeError(
            f"worker A/B falló en {endpoint.label} ({endpoint.ref}, código {proc.returncode}): "
            f"{proc.stderr.strip()}"
        )
    data = cast("dict[str, Any]", json.loads(proc.stdout))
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
    return metrics, verdict


def _apply_head_correctness_gate(
    report: ComparisonReport, head_verdict: Verdict
) -> ComparisonReport:
    if head_verdict.status != "pass" and report.verdict == "improved":
        return replace(
            report,
            verdict="inconclusive",
            reason=(
                "head no superó la validación de corrección "
                f"({head_verdict.status}: {head_verdict.detail}); "
                "no se acepta mejora (METHODOLOGY §3.5)"
            ),
        )
    return report


def run_ab_between_interpreters(
    base: ArmEndpoint,
    head: ArmEndpoint,
    config: ABBenchmarkConfig,
) -> ABBenchmarkResult:
    """Ejecuta A/B intercalado en la misma VM entre ``base`` y ``head`` vía subprocesos."""
    cmp_cfg = config.compare
    seeds = seed_tree(
        cmp_cfg.root_seed,
        config.experiment_id,
        dict(config.params),
        cmp_cfg.repetitions,
    )

    warm_schedule = pair_orders(
        cmp_cfg.warmup, cmp_cfg.order, derive_seed(cmp_cfg.root_seed, "ab_warmup_order")
    )
    for idx, pair in enumerate(warm_schedule):
        for side in pair:
            warm_seed = derive_seed(cmp_cfg.root_seed, "ab_warmup", side, idx)
            _run_arm_worker(base if side == "baseline" else head, config, warm_seed)

    base_rows: list[dict[str, float]] = []
    head_rows: list[dict[str, float]] = []
    base_verdicts: list[Verdict] = []
    head_verdicts: list[Verdict] = []
    executed: list[Arm] = []
    order_labels: list[PairOrderLabel] = []
    measured_schedule = pair_orders(cmp_cfg.repetitions, cmp_cfg.order, cmp_cfg.root_seed)

    for idx, pair in enumerate(measured_schedule):
        order_labels.append("AB" if pair == ("baseline", "candidate") else "BA")
        eng_seed = component_seed(seeds.repetitions[idx], "engine")
        for side in pair:
            executed.append(side)
            if side == "baseline":
                row, verd = _run_arm_worker(base, config, eng_seed)
                base_rows.append(row)
                base_verdicts.append(verd)
            else:
                row, verd = _run_arm_worker(head, config, eng_seed)
                head_rows.append(row)
                head_verdicts.append(verd)

    base_verdict = aggregate_verdicts(base_verdicts)
    head_verdict = aggregate_verdicts(head_verdicts)

    reports: dict[str, ComparisonReport] = {}
    for metric in _METRICS:
        b_series = [r[metric] for r in base_rows]
        h_series = [r[metric] for r in head_rows]
        all_positive = all(x > 0.0 for x in b_series) and all(x > 0.0 for x in h_series)
        rep = compare_paired_samples(
            b_series,
            h_series,
            pair_indices=list(range(len(b_series))),
            pair_orders=order_labels,
            metric=metric,
            config=cmp_cfg,
            log_scale=all_positive,
        ).to_comparison_report()
        reports[metric] = _apply_head_correctness_gate(rep, head_verdict)

    return ABBenchmarkResult(
        base=base,
        head=head,
        experiment_id=config.experiment_id,
        engine_name=config.engine_name,
        order_executed=tuple(executed),
        base_verdict=base_verdict,
        head_verdict=head_verdict,
        base_samples=tuple(base_rows),
        head_samples=tuple(head_rows),
        reports=reports,
    )


def _fmt_pct(val: float | None) -> str:
    return "-" if val is None else f"{val:+.2%}"


def _fmt_ci(lo: float | None, hi: float | None) -> str:
    if lo is None or hi is None:
        return "-"
    return f"[{lo:+.2%}, {hi:+.2%}]"


def render_ab_markdown(result: ABBenchmarkResult) -> str:
    """Renderiza el informe A/B en Markdown apto para ``$GITHUB_STEP_SUMMARY``."""
    primary = result.primary_report
    lines = [
        f"# Comparación A/B intercalada: `{result.experiment_id}` (`{result.engine_name}`)",
        "",
        f"- **Base:** `{result.base.ref}` (corrección: `{result.base_verdict.status}`)",
        f"- **Head:** `{result.head.ref}` (corrección: `{result.head_verdict.status}`)",
        f"- **Repeticiones medidas por brazo:** {primary.baseline_summary.count} "
        f"(intercalado en el mismo job, `alpha={primary.alpha}`, "
        f"`min_effect={primary.min_effect:.0%}`)",
        f"- **Veredicto principal (`wall_s`):** **`{primary.verdict}`** ({primary.reason})",
        "",
        "| Métrica | Veredicto | Base med. | Head med. | Cambio rel. | "
        "IC 95 % rel. | p-valor | Delta Cliff | Método |",
        "|---|---|---:|---:|---:|---|---:|---:|---|",
    ]
    for metric in _METRICS:
        rep = result.reports[metric]
        lines.append(
            f"| `{metric}` | `{rep.verdict}` | {rep.baseline_summary.median:.6g} | "
            f"{rep.candidate_summary.median:.6g} | {_fmt_pct(rep.relative_change)} | "
            f"{_fmt_ci(rep.relative_ci_low, rep.relative_ci_high)} | "
            f"{rep.p_value:.4g} | {rep.cliffs_delta:+.3f} | `{rep.test_method}` |"
        )
    lines.append("")
    return "\n".join(lines)


def _resolve_experiment_case(
    repo_dir: Path,
    experiment_id: str,
    case_index: int,
    params_json: str | None,
) -> tuple[Params, EngineOptions]:
    exp = default_experiment_registry().get(experiment_id)
    configs = load_experiments_dir(repo_dir / "experiments")
    cfg = configs.get(experiment_id)
    if params_json is not None:
        raw_params = cast("Mapping[str, JSONValue]", json.loads(params_json))
        validated = validate_parameters(exp, raw_params)
        opts = EngineOptions(method="statevector", precision="complex128", shots=None)
        return validated, opts
    if cfg is None:
        raise ValueError(f"no existe archivo TOML para {experiment_id!r} en {repo_dir}")
    if cfg.cases:
        if not 0 <= case_index < len(cfg.cases):
            raise IndexError(f"--case {case_index} fuera de rango (0..{len(cfg.cases) - 1})")
        chosen = cfg.cases[case_index]
        validated = validate_parameters(exp, chosen.params)
        exec_cfg = chosen.execution
    elif cfg.params is not None:
        validated = validate_parameters(exp, cfg.params)
        exec_cfg = cfg.execution
    else:
        raise ValueError(f"configuración sin parámetros ni casos para {experiment_id!r}")
    method: Method = exec_cfg.method or "statevector"
    precision: Precision = exec_cfg.precision or "complex128"
    return validated, EngineOptions(method=method, precision=precision, shots=exec_cfg.shots)


def _atomic_write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.tmp.{os.getpid()}")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="run_ab_benchmark",
        description="Comparación A/B intercalada entre dos checkouts en la misma VM (#56).",
    )
    parser.add_argument("--base-repo", type=Path, required=True)
    parser.add_argument("--head-repo", type=Path, required=True)
    parser.add_argument("--base-python", type=Path, default=Path(sys.executable))
    parser.add_argument("--head-python", type=Path, default=Path(sys.executable))
    parser.add_argument("--base-ref", default="base")
    parser.add_argument("--head-ref", default="head")
    parser.add_argument("--experiment", required=True)
    parser.add_argument("--engine", default="reference")
    parser.add_argument("--case", type=int, default=0)
    parser.add_argument("--params", default=None)
    parser.add_argument("--warmup", type=int, default=DEFAULT_WARMUP)
    parser.add_argument("--repetitions", type=int, default=DEFAULT_REPETITIONS)
    parser.add_argument("--seed", type=int, default=0)
    parser.add_argument(
        "--order",
        choices=("alternating", "paired_balanced", "randomized_balanced"),
        default="paired_balanced",
    )
    parser.add_argument("--alpha", type=float, default=0.05)
    parser.add_argument("--min-effect", type=float, default=0.05)
    parser.add_argument("--out-dir", type=Path, required=True)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """Punto de entrada CLI para ejecutar A/B intercalado y escribir informes MD y JSON."""
    args = _build_parser().parse_args(argv)
    params, options = _resolve_experiment_case(
        args.head_repo, args.experiment, args.case, args.params
    )
    cmp_cfg = CompareConfig(
        warmup=args.warmup,
        repetitions=args.repetitions,
        alpha=args.alpha,
        min_effect=args.min_effect,
        order=args.order,
        root_seed=args.seed,
    )
    ab_cfg = ABBenchmarkConfig(
        experiment_id=args.experiment,
        params=params,
        engine_name=args.engine,
        options=options,
        compare=cmp_cfg,
    )
    base_ep = ArmEndpoint("base", args.base_ref, args.base_python, args.base_repo)
    head_ep = ArmEndpoint("head", args.head_ref, args.head_python, args.head_repo)
    result = run_ab_between_interpreters(base_ep, head_ep, ab_cfg)

    md_text = render_ab_markdown(result)
    json_text = (
        json.dumps(result.to_dict(), indent=2, sort_keys=True, ensure_ascii=False, allow_nan=False)
        + "\n"
    )
    _atomic_write_text(args.out_dir / "ab-report.md", md_text)
    _atomic_write_text(args.out_dir / "ab-report.json", json_text)
    print(
        json.dumps(
            {
                "primary_verdict": result.primary_report.verdict,
                "p_value": result.primary_report.p_value,
                "relative_change": result.primary_report.relative_change,
                "report_md": str(args.out_dir / "ab-report.md"),
                "report_json": str(args.out_dir / "ab-report.json"),
            },
            sort_keys=True,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
