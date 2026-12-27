"""R07-b: dependencia y heterogeneidad de los contrastes pareados de R07 (#208).

Lee los registros ``job-*.json`` de una campaña R07 y escribe ``dependence.json`` y
``dependence.md`` (ver :mod:`umbral.benchmarking.noise_dependence`). No mide nada: solo analiza.

    uv run --locked python scripts/runner_noise_dependence.py \\
        docs/research/runner-noise-campaign --seed 170001 --out-dir out/runner-noise-dependence
"""

from __future__ import annotations

import argparse
import json
from collections.abc import Sequence
from pathlib import Path

from umbral.benchmarking.noise import atomic_write_text, load_job_files
from umbral.benchmarking.noise_dependence import (
    DEFAULT_PERMUTATIONS,
    DEFAULT_RESAMPLES,
    DEFAULT_TRIALS,
    analyze_dependence,
    render_dependence_markdown,
)


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0] if __doc__ else None)
    parser.add_argument("campaign", type=Path, help="directorio con los job-*.json de R07")
    parser.add_argument("--seed", type=int, default=0, help="semilla raíz del análisis")
    parser.add_argument("--expected-jobs", type=int, default=None)
    parser.add_argument("--permutations", type=int, default=DEFAULT_PERMUTATIONS)
    parser.add_argument("--resamples", type=int, default=DEFAULT_RESAMPLES)
    parser.add_argument("--trials", type=int, default=DEFAULT_TRIALS)
    parser.add_argument("--out-dir", type=Path, required=True)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = _build_parser().parse_args(argv)
    jobs = load_job_files(args.campaign)
    if args.expected_jobs is not None and len(jobs) != args.expected_jobs:
        print(f"se esperaban {args.expected_jobs} jobs y hay {len(jobs)}")
        return 2
    analysis = analyze_dependence(
        jobs,
        seed=args.seed,
        permutations=args.permutations,
        resamples=args.resamples,
        trials=args.trials,
    )
    out_dir: Path = args.out_dir
    atomic_write_text(
        out_dir / "dependence.json", json.dumps(analysis, indent=2, sort_keys=True) + "\n"
    )
    atomic_write_text(out_dir / "dependence.md", render_dependence_markdown(analysis))
    print(f"escrito {out_dir / 'dependence.json'} y {out_dir / 'dependence.md'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
