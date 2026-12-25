"""Generación y verificación allowlisted de propuestas de autotune (#57, UMBRAL-0007, UMBRAL-0014).

Separa la búsqueda de configuraciones (job ``search``, solo lectura, únicamente simuladores;
nunca QPU física según ``UMBRAL-0012``) de la publicación del PR (job ``publish``, que valida el
diff antes de aplicarlo y nunca auto-aprueba ni auto-fusiona).
"""

from __future__ import annotations

import argparse
import difflib
import json
import os
import re
import statistics
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Final

from umbral.automation.issues import sanitize_mentions
from umbral.benchmarking.compare import CompareConfig, compare_callables
from umbral.benchmarking.runner import DEFAULT_WARMUP, measure_once_callable
from umbral.core.contracts import (
    EngineAdapter,
    EngineOptions,
    EngineOutput,
    JSONValue,
    Params,
    Verdict,
)
from umbral.core.registry import default_registry as default_experiment_registry
from umbral.engines.base import EngineUnavailableError
from umbral.engines.ir import Circuit
from umbral.engines.qsim import QsimEngine
from umbral.engines.reference import ReferenceEngine
from umbral.engines.tn import TensorNetworkEngine
from umbral.optimization.bayesian import TPEOptions, tpe_search
from umbral.optimization.harness import Budget, CandidateEvaluator, SearchOptions, random_search
from umbral.optimization.space import (
    ParamValue,
    SearchSpace,
    builtin_engine_spaces,
    loads_search_space_json,
    loads_search_space_toml,
    validate_target_path,
)

__all__ = [
    "MAX_DIFF_BYTES",
    "DisallowedDiffError",
    "ProposalEvidence",
    "build_real_simulator_evaluator",
    "main",
    "parse_unified_diff_paths",
    "render_proposal_pr_body",
    "render_tuning_toml",
    "render_unified_diff",
    "validate_diff_text",
]

MAX_DIFF_BYTES: Final = 65_536
"""Tamaño máximo permitido para un diff de propuesta (64 KiB)."""

_DIFF_GIT_RE: Final = re.compile(r"^diff --git a/(.+?) b/(.+)$")
_HEADER_PATH_RE: Final = re.compile(r"^(?:---|\+\+\+) (?:a/|b/)(.+)$")
_RENAME_RE: Final = re.compile(r"^(?:rename|copy) (?:from|to) (.+)$")
_FORBIDDEN_MODES: Final[tuple[str, ...]] = ("120000", "100755", "160000")


class DisallowedDiffError(ValueError):
    """El diff contiene rutas fuera de la allowlist, archivos binarios o cambios de modo."""


@dataclass(frozen=True, slots=True)
class ProposalEvidence:
    """Evidencia obligatoria adjunta a cada PR de autotune (#57, METHODOLOGY §3)."""

    space_name: str
    target_path: str
    candidate: Mapping[str, ParamValue]
    verdict: str
    p_value: float
    relative_change: float | None
    relative_ci: tuple[float, float] | None
    cliffs_delta: float
    root_seed: int
    base_commit: str
    run_url: str
    trials_completed: int
    feasible_trials: int
    evidence_run_ids: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        normalized = validate_target_path(self.target_path)
        object.__setattr__(self, "target_path", normalized)


def parse_unified_diff_paths(diff_text: str) -> tuple[str, ...]:
    """Extrae todas las rutas tocadas por un diff unificado y rechaza binarios/modos peligrosos."""
    if not diff_text.strip():
        raise DisallowedDiffError("el diff de propuesta está vacío")
    if len(diff_text.encode("utf-8")) > MAX_DIFF_BYTES:
        raise DisallowedDiffError(f"el diff excede el límite de {MAX_DIFF_BYTES} bytes")

    paths: list[str] = []
    for line in diff_text.splitlines():
        if line.startswith(("GIT binary patch", "Binary files ")):
            raise DisallowedDiffError("no se permiten parches binarios en propuestas de autotune")
        if line.startswith(("new file mode ", "new mode ", "old mode ")):
            mode = line.rsplit(" ", maxsplit=1)[-1].strip()
            if mode in _FORBIDDEN_MODES:
                raise DisallowedDiffError(f"modo de archivo prohibido en diff: {mode}")
        match = _DIFF_GIT_RE.match(line)
        if match:
            paths.extend((match.group(1), match.group(2)))
            continue
        hdr = _HEADER_PATH_RE.match(line)
        if hdr:
            paths.append(hdr.group(1))
            continue
        ren = _RENAME_RE.match(line)
        if ren:
            paths.append(ren.group(1))

    unique = tuple(dict.fromkeys(p for p in paths if p != "/dev/null"))
    if not unique:
        raise DisallowedDiffError("el diff no declara ninguna ruta de archivo válida")
    return unique


def validate_diff_text(diff_text: str) -> tuple[str, ...]:
    """Valida que TODAS las rutas del diff pertenezcan a la allowlist (UMBRAL-0007, #57)."""
    paths = parse_unified_diff_paths(diff_text)
    validated: list[str] = []
    for raw in paths:
        try:
            validated.append(validate_target_path(raw))
        except ValueError as exc:
            raise DisallowedDiffError(
                f"diff rechazado: ruta fuera de allowlist ({raw!r}): {exc}"
            ) from exc
    return tuple(validated)


def _format_toml_value(val: ParamValue) -> str:
    if isinstance(val, bool):
        return "true" if val else "false"
    if isinstance(val, int):
        return str(val)
    if isinstance(val, float):
        return repr(val)
    return json.dumps(val, ensure_ascii=False)


def render_tuning_toml(
    space: SearchSpace,
    candidate: Mapping[str, ParamValue],
    *,
    root_seed: int,
    base_commit: str,
) -> str:
    """Renderiza un perfil TOML determinista para ``space.target_path``."""
    validated = space.validate_candidate(candidate)
    lines = [
        f"# Perfil de ajuste propuesto por autotune (#57, UMBRAL-0014): {space.name}",
        "# Generado solo en simulación (nunca QPU física, UMBRAL-0012). Requiere revisión humana.",
        "",
        "[tuning]",
        f"space = {json.dumps(space.name)}",
        f"root_seed = {root_seed}",
        f"base_commit = {json.dumps(base_commit)}",
        "",
        "[parameters]",
    ]
    for name in sorted(validated):
        lines.append(f"{name} = {_format_toml_value(validated[name])}")
    lines.append("")
    return "\n".join(lines)


def render_unified_diff(target_path: str, old_text: str | None, new_text: str) -> str:
    """Construye un diff unificado git aplicable con ``git apply`` solo para rutas allowlisted."""
    normalized = validate_target_path(target_path)
    old_lines = [] if old_text is None else old_text.splitlines(keepends=True)
    new_lines = new_text.splitlines(keepends=True)
    from_file = "/dev/null" if old_text is None else f"a/{normalized}"
    to_file = f"b/{normalized}"
    body = "".join(
        difflib.unified_diff(old_lines, new_lines, fromfile=from_file, tofile=to_file, n=3)
    )
    if not body:
        return ""
    header = [f"diff --git a/{normalized} b/{normalized}"]
    if old_text is None:
        header.append("new file mode 100644")
    return "\n".join(header) + "\n" + body


def render_proposal_pr_body(evidence: ProposalEvidence) -> str:
    """Plantilla oficial del cuerpo de PR de autotune con evidencia completa (#57)."""
    rel_str = "-" if evidence.relative_change is None else f"{evidence.relative_change:+.2%}"
    ci_str = (
        "-"
        if evidence.relative_ci is None
        else f"[{evidence.relative_ci[0]:+.2%}, {evidence.relative_ci[1]:+.2%}]"
    )
    params_json = json.dumps(
        dict(sorted(evidence.candidate.items())), sort_keys=True, ensure_ascii=False
    )
    run_ids_str = (
        ", ".join(f"`{rid}`" for rid in evidence.evidence_run_ids)
        if evidence.evidence_run_ids
        else "-"
    )

    lines = [
        f"## Propuesta automática de configuración: `{evidence.space_name}`",
        "",
        "> **Sin auto-merge ni auto-aprobación (UMBRAL-0007).** Este PR modifica únicamente",
        f"> `{evidence.target_path}` (verificado contra la *allowlist* de UMBRAL-0014) y ha sido",
        "> generado únicamente con simuladores clásicos (nunca QPU física, UMBRAL-0012).",
        "",
        "### Evidencia estadística y reproducibilidad",
        "",
        "| Campo | Valor |",
        "|---|---|",
        f"| Archivo allowlisted | `{evidence.target_path}` |",
        f"| Veredicto estadístico | `{evidence.verdict}` |",
        f"| p-valor (Mann-Whitney U) | `{evidence.p_value:.4g}` |",
        f"| Cambio relativo en mediana | `{rel_str}` |",
        f"| IC 95 % bootstrap relativo | `{ci_str}` |",
        f"| Delta de Cliff | `{evidence.cliffs_delta:+.3f}` |",
        "| Ensayos (factibles / totales) | "
        f"`{evidence.feasible_trials} / {evidence.trials_completed}` |",
        f"| Semilla raíz | `{evidence.root_seed}` |",
        f"| Commit base | `{evidence.base_commit or '-'}` |",
        f"| Ejecución de origen | {sanitize_mentions(evidence.run_url or '-')} |",
        f"| `run_id` independientes | {run_ids_str} |",
        "",
        "### Configuración propuesta",
        "",
        "```json",
        params_json,
        "```",
        "",
        "### Revisión humana obligatoria",
        "",
        "Los PRs creados con `GITHUB_TOKEN` no disparan automáticamente los workflows de",
        "`pull_request`. Antes de revisar o aprobar:",
        "",
        "1. Lanzar `ci.yml` manualmente (`workflow_dispatch`) sobre esta rama.",
        "2. Comprobar que el diff toca únicamente rutas de la *allowlist*.",
        "3. Verificar reproducibilidad en `>= 2` ejecuciones independientes "
        "(`METHODOLOGY.md` §3.5).",
        "",
    ]
    return sanitize_mentions("\n".join(lines))


def _load_space(target: str) -> SearchSpace:
    builtins = builtin_engine_spaces()
    if target in builtins:
        return builtins[target]
    path = Path(target)
    text = path.read_text(encoding="utf-8")
    if path.suffix.lower() == ".json":
        return loads_search_space_json(text)
    return loads_search_space_toml(text)


def _resolve_target_engine(space: SearchSpace, engine_name: str | None) -> str:
    if engine_name and engine_name != "auto":
        return engine_name
    for candidate_name in ("qsim", "tn", "reference"):
        if space.name == candidate_name or space.name.startswith(f"{candidate_name}-"):
            return candidate_name
    return "reference"


def _instantiate_tuned_engine(
    engine_name: str,
    candidate: Mapping[str, ParamValue],
) -> tuple[EngineAdapter, EngineOptions]:
    if engine_name == "qsim":
        threads = int(candidate.get("cpu_threads", 2))
        fused = int(candidate.get("max_fused_gate_size", 2))
        eng = QsimEngine(cpu_threads=threads, max_fused_gate_size=fused)
        if not eng.available():
            raise EngineUnavailableError("qsim", "extra 'qsim' no instalado (umbral[qsim])")
        return eng, EngineOptions(method="statevector", precision="complex64")
    if engine_name == "tn":
        opt = str(candidate.get("optimizer", "auto"))
        bond_raw = candidate.get("max_bond", 16)
        bond = int(bond_raw) if isinstance(bond_raw, (int, float)) else 16
        tn_eng = TensorNetworkEngine(optimizer=opt, max_bond=bond)
        if not tn_eng.available():
            raise EngineUnavailableError("tn", "extra 'tn' no instalado (umbral[tn])")
        return tn_eng, EngineOptions(method="mps", precision="complex128")
    if engine_name == "reference":
        return ReferenceEngine(), EngineOptions(method="statevector", precision="complex128")
    raise ValueError(f"motor no soportado para tuning real: {engine_name!r}")


def _benchmark_workload(engine_name: str) -> tuple[str, Params]:
    if engine_name == "tn":
        return (
            "tensor_networks.v1",
            {"family": "layered_random", "num_qubits": 6, "depth": 4, "seed": 0},
        )
    return ("grover.v1", {"num_qubits": 8, "marked": [42], "iterations": 12})


def _build_arm_callable(
    engine_name: str,
    candidate: Mapping[str, ParamValue],
    circuit: Circuit,
    seed: int,
) -> tuple[Callable[[], EngineOutput], EngineAdapter]:
    eng, opts = _instantiate_tuned_engine(engine_name, candidate)

    def _run_once() -> EngineOutput:
        return eng.run(circuit, opts, seed)

    return _run_once, eng


def build_real_simulator_evaluator(
    space: SearchSpace,
    *,
    engine_name: str | None = None,
    repetitions: int = 3,
) -> CandidateEvaluator:
    """Construye un evaluador real en simulador (nunca métricas sintéticas ni QPU)."""
    resolved = _resolve_target_engine(space, engine_name)
    # Comprobar disponibilidad antes de iniciar ensayos.
    _instantiate_tuned_engine(resolved, space.default_candidate())
    exp_id, exp_params = _benchmark_workload(resolved)
    exp = default_experiment_registry(include_entry_points=False).get(exp_id)
    circuit = exp.build(exp_params)
    if not isinstance(circuit, Circuit):
        raise TypeError(f"el experimento {exp_id!r} no devolvió un Circuit IR")

    def _eval(cand: Mapping[str, ParamValue], seed: int) -> tuple[dict[str, float], Verdict]:
        fn, eng = _build_arm_callable(resolved, cand, circuit, seed)
        # Warmup + mediciones reales de wall_s y peak_rss_bytes.
        last_output = fn()
        verdict = exp.validate(exp_params, last_output)
        if verdict.status != "pass":
            return {"wall_s_median": 0.0, "peak_rss_bytes_median": 0.0}, verdict

        walls: list[float] = []
        rss_vals: list[float] = []
        for _ in range(max(1, repetitions)):
            sample = measure_once_callable(fn)
            walls.append(sample["wall_s"])
            rss_vals.append(sample["peak_rss_bytes"])

        fidelity = 1.0
        if isinstance(eng, TensorNetworkEngine) and eng.last_mps_report is not None:
            fidelity = eng.last_mps_report.estimated_fidelity
        elif verdict.max_error is not None:
            fidelity = max(0.0, min(1.0, 1.0 - verdict.max_error))

        metrics: dict[str, float] = {
            "wall_s_median": statistics.median(walls),
            "peak_rss_bytes_median": statistics.median(rss_vals),
            "fidelity_median": fidelity,
        }
        return metrics, verdict

    return _eval


def _atomic_write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.tmp.{os.getpid()}")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)


def _cmd_generate(args: argparse.Namespace) -> int:
    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    if args.simulate_disallowed_diff:
        bad_diff = (
            "diff --git a/pyproject.toml b/pyproject.toml\n"
            "--- a/pyproject.toml\n"
            "+++ b/pyproject.toml\n"
            "@@ -1 +1 @@\n"
            '-name = "umbral"\n'
            '+name = "tampered"\n'
        )
        _atomic_write(out_dir / "proposal.diff", bad_diff)
        _atomic_write(out_dir / "pr-body.md", "Diff no permitido simulado (#57).\n")
        _atomic_write(
            out_dir / "proposal-meta.json",
            json.dumps({"has_proposal": True, "target_path": "pyproject.toml"}, sort_keys=True)
            + "\n",
        )
        print(json.dumps({"has_proposal": True, "simulated_disallowed": True}, sort_keys=True))
        return 0

    space = _load_space(args.space)
    resolved_engine = _resolve_target_engine(space, args.engine or None)
    evaluator = build_real_simulator_evaluator(space, engine_name=resolved_engine, repetitions=3)
    search_opts = SearchOptions(
        budget=Budget(max_trials=args.trials),
        seed=args.seed,
        out_jsonl=out_dir / "trials.jsonl",
    )
    run = (
        tpe_search(space, evaluator, options=TPEOptions(search=search_opts))
        if args.trials >= 10
        else random_search(space, evaluator, options=search_opts)
    )
    if run.best_trial is None:
        _atomic_write(
            out_dir / "pr-body.md",
            f"Sin candidatos factibles para `{space.name}` ({resolved_engine}).\n",
        )
        _atomic_write(
            out_dir / "proposal-meta.json",
            json.dumps({"has_proposal": False, "reason": "sin candidatos factibles"}) + "\n",
        )
        print(json.dumps({"has_proposal": False}, sort_keys=True))
        return 0

    best_cand = run.best_trial.evaluation.candidate
    base_cand = space.default_candidate()
    exp_id, exp_params = _benchmark_workload(resolved_engine)
    exp = default_experiment_registry(include_entry_points=False).get(exp_id)
    circuit = exp.build(exp_params)
    if not isinstance(circuit, Circuit):
        raise TypeError(f"el experimento {exp_id!r} no devolvió un Circuit IR")

    base_fn, _ = _build_arm_callable(resolved_engine, base_cand, circuit, args.seed)
    cand_fn, _ = _build_arm_callable(resolved_engine, best_cand, circuit, args.seed)
    ab_res = compare_callables(
        base_fn,
        cand_fn,
        metric="wall_s",
        config=CompareConfig(
            warmup=DEFAULT_WARMUP,
            repetitions=max(6, args.ab_repetitions),
            alpha=0.05,
            min_effect=0.05,
            order="paired_balanced",
            root_seed=args.seed,
        ),
    )
    rep = ab_res.report
    rel_ci = (
        None
        if rep.relative_ci_low is None or rep.relative_ci_high is None
        else (rep.relative_ci_low, rep.relative_ci_high)
    )

    toml_text = render_tuning_toml(
        space, best_cand, root_seed=args.seed, base_commit=args.base_commit
    )
    repo_target = Path(args.repo_dir) / space.target_path
    old_text = repo_target.read_text(encoding="utf-8") if repo_target.is_file() else None
    diff_text = render_unified_diff(space.target_path, old_text, toml_text)
    has_proposal = bool(diff_text.strip()) and rep.verdict == "improved"
    if has_proposal:
        validate_diff_text(diff_text)
        _atomic_write(out_dir / "proposal.diff", diff_text)

    evidence = ProposalEvidence(
        space_name=space.name,
        target_path=space.target_path,
        candidate=best_cand,
        verdict=rep.verdict,
        p_value=rep.p_value,
        relative_change=rep.relative_change,
        relative_ci=rel_ci,
        cliffs_delta=rep.cliffs_delta,
        root_seed=args.seed,
        base_commit=args.base_commit,
        run_url=args.run_url,
        trials_completed=len(run.trials),
        feasible_trials=run.feasible_count,
    )
    _atomic_write(out_dir / "pr-body.md", render_proposal_pr_body(evidence))
    meta: dict[str, JSONValue] = {
        "has_proposal": has_proposal,
        "space_name": space.name,
        "engine_name": resolved_engine,
        "target_path": space.target_path,
        "verdict": rep.verdict,
        "p_value": rep.p_value,
        "cliffs_delta": rep.cliffs_delta,
        "trials_completed": len(run.trials),
    }
    _atomic_write(out_dir / "proposal-meta.json", json.dumps(meta, sort_keys=True) + "\n")
    print(json.dumps(meta, sort_keys=True))
    return 0


def _cmd_verify_diff(args: argparse.Namespace) -> int:
    diff_path = Path(args.diff)
    if not diff_path.is_file():
        raise DisallowedDiffError(f"archivo de diff no encontrado: {diff_path}")
    paths = validate_diff_text(diff_path.read_text(encoding="utf-8"))
    print(json.dumps({"valid": True, "paths": list(paths)}, sort_keys=True))
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    """CLI de generación y verificación allowlisted para ``autotune.yml`` (#57)."""
    parser = argparse.ArgumentParser(prog="autotune_proposal")
    sub = parser.add_subparsers(dest="cmd", required=True)

    gen = sub.add_parser("generate")
    gen.add_argument("--space", default="qsim")
    gen.add_argument("--engine", default="")
    gen.add_argument("--trials", type=int, default=10)
    gen.add_argument("--ab-repetitions", type=int, default=10)
    gen.add_argument("--seed", type=int, default=0)
    gen.add_argument("--repo-dir", default=".")
    gen.add_argument("--base-commit", default="")
    gen.add_argument("--run-url", default="")
    gen.add_argument("--out-dir", required=True)
    gen.add_argument("--simulate-disallowed-diff", action="store_true")

    ver = sub.add_parser("verify-diff")
    ver.add_argument("--diff", required=True)

    args = parser.parse_args(argv)
    if args.cmd == "generate":
        return _cmd_generate(args)
    return _cmd_verify_diff(args)


if __name__ == "__main__":
    raise SystemExit(main())
