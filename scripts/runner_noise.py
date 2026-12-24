"""CLI de caracterización del ruido de runners compartidos (#17, R07).

Subcomandos:
- ``measure``: ejecuta un único job independiente y escribe ``job-{index:02d}.json``.
- ``analyze``: agrega ``job-*.json``, genera ``analysis.json`` y ``report.md``.
"""

from __future__ import annotations

import argparse
import json
from collections.abc import Sequence
from pathlib import Path

from umbral.benchmarking.noise import (
    DEFAULT_CPU_ITERATIONS,
    DEFAULT_MEM_PASSES,
    DEFAULT_MEM_WORKING_SET_BYTES,
    DEFAULT_QUANTUM_LAYERS,
    DEFAULT_QUANTUM_QUBITS,
    NoiseJobConfig,
    analyze_noise_campaign,
    atomic_write_text,
    build_empty_diagnostic_analysis,
    load_job_files,
    render_noise_markdown,
    run_noise_job,
)
from umbral.core.contracts import JSONValue


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="runner_noise",
        description="Caracterización estadística del ruido de runners compartidos (#17).",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_meas = sub.add_parser("measure", help="Ejecuta un job independiente y escribe JSON.")
    p_meas.add_argument("--job-index", type=int, default=0)
    p_meas.add_argument("--root-seed", type=int, default=170001)
    p_meas.add_argument("--warmup", type=int, default=3)
    p_meas.add_argument("--repetitions", type=int, default=20)
    p_meas.add_argument("--cpu-iterations", type=int, default=DEFAULT_CPU_ITERATIONS)
    p_meas.add_argument("--mem-bytes", type=int, default=DEFAULT_MEM_WORKING_SET_BYTES)
    p_meas.add_argument("--mem-passes", type=int, default=DEFAULT_MEM_PASSES)
    p_meas.add_argument("--quantum-qubits", type=int, default=DEFAULT_QUANTUM_QUBITS)
    p_meas.add_argument("--quantum-layers", type=int, default=DEFAULT_QUANTUM_LAYERS)
    p_meas.add_argument("--out-dir", type=Path, required=True)

    p_ana = sub.add_parser("analyze", help="Agrega artefactos job-*.json y genera informes.")
    p_ana.add_argument("input_dir", type=Path)
    p_ana.add_argument("--out-dir", type=Path, required=True)
    p_ana.add_argument("--root-seed", type=int, default=170001)
    p_ana.add_argument("--cluster-resamples", type=int, default=2_000)
    p_ana.add_argument("--power-trials", type=int, default=500)
    p_ana.add_argument("--power-sign-flip-permutations", type=int, default=500)
    p_ana.add_argument("--expected-jobs", type=int, default=None)
    p_ana.add_argument("--expected-run-id", default=None)
    p_ana.add_argument("--expected-run-attempt", default=None)
    p_ana.add_argument("--expected-git-sha", default=None)
    p_ana.add_argument("--expected-root-seed", type=int, default=None)
    p_ana.add_argument("--measure-result", default=None)
    p_ana.add_argument("--allow-partial-report", action="store_true")
    p_ana.add_argument("--allow-multi-run", action="store_true")

    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """Punto de entrada CLI de R07."""
    args = _build_parser().parse_args(argv)
    if args.command == "measure":
        cfg = NoiseJobConfig(
            job_index=args.job_index,
            root_seed=args.root_seed,
            warmup=args.warmup,
            repetitions=args.repetitions,
            cpu_iterations=args.cpu_iterations,
            mem_working_set_bytes=args.mem_bytes,
            mem_passes=args.mem_passes,
            quantum_qubits=args.quantum_qubits,
            quantum_layers=args.quantum_layers,
        )
        payload = run_noise_job(cfg)
        out_path = args.out_dir / f"job-{cfg.job_index:02d}.json"
        text = json.dumps(payload, indent=2, sort_keys=True, ensure_ascii=False, allow_nan=False)
        atomic_write_text(out_path, text + "\n")
        print(json.dumps({"job_id": payload["job_id"], "path": str(out_path)}))
        return 0

    jobs: list[dict[str, JSONValue]] = []
    try:
        jobs = load_job_files(args.input_dir)
        analysis = analyze_noise_campaign(
            jobs,
            root_seed=args.root_seed,
            cluster_resamples=args.cluster_resamples,
            power_trials=args.power_trials,
            power_sign_flip_permutations=args.power_sign_flip_permutations,
            expected_jobs=args.expected_jobs,
            expected_run_id=args.expected_run_id,
            expected_run_attempt=args.expected_run_attempt,
            expected_git_sha=args.expected_git_sha,
            expected_root_seed=args.expected_root_seed,
            measure_result=args.measure_result,
            allow_incomplete=args.allow_partial_report,
            allow_multi_run=args.allow_multi_run,
        )
    except ValueError as exc:
        if not args.allow_partial_report:
            raise
        analysis = build_empty_diagnostic_analysis(
            expected_jobs=args.expected_jobs,
            expected_run_id=args.expected_run_id,
            expected_run_attempt=args.expected_run_attempt,
            expected_git_sha=args.expected_git_sha,
            expected_root_seed=args.expected_root_seed,
            measure_result=args.measure_result,
            reason=str(exc),
            received_jobs=len(jobs),
        )
    json_text = json.dumps(analysis, indent=2, sort_keys=True, ensure_ascii=False, allow_nan=False)
    md_text = render_noise_markdown(analysis)
    atomic_write_text(args.out_dir / "analysis.json", json_text + "\n")
    atomic_write_text(args.out_dir / "report.md", md_text)
    prov = analysis.get("campaign_provenance")
    comp_status = prov.get("completeness_status") if isinstance(prov, dict) else "unspecified"
    meas_failed = args.measure_result is not None and args.measure_result != "success"
    is_partial = comp_status == "incomplete_diagnostic" or meas_failed
    print(
        json.dumps(
            {
                "n_independent_jobs": analysis["n_independent_jobs"],
                "completeness_status": comp_status,
                "analysis_json": str(args.out_dir / "analysis.json"),
                "report_md": str(args.out_dir / "report.md"),
            }
        )
    )
    return 1 if is_partial else 0


if __name__ == "__main__":
    raise SystemExit(main())
