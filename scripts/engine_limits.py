"""CLI de medición del techo de qubits por método y motor (#13, R03).

Subcomandos:
- ``plan``: claves de los jobs de cada modo, en JSON.
- ``sweep``: mide una combinación y escribe ``<clave>.json`` y ``<clave>.jsonl``.
- ``analyze``: reúne los jobs en ``analysis.json``, ``report.md`` y ``curves/``.
- ``probe``: una sola prueba; lo lanza ``sweep`` en un subproceso vigilado.
"""

from __future__ import annotations

import argparse
import dataclasses
import json
import os
import sys
import tempfile
import time
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any, Final

from umbral.benchmarking.limits import (
    COMBOS,
    FAMILIES,
    Combo,
    Family,
    LimitResult,
    ProbeResult,
    applies,
    combo_from_key,
    find_limit,
    is_scalable,
)
from umbral.benchmarking.limits_probe import child_main
from umbral.benchmarking.limits_report import (
    SCHEMA,
    analyze,
    load_results,
    render_curves,
    render_markdown,
)
from umbral.benchmarking.limits_watch import WatchLimits, run_watched
from umbral.benchmarking.noise import atomic_write_text
from umbral.core.contracts import JSONValue
from umbral.core.environment import capture_environment

SEED: Final = 13
SMOKE_N: Final = 12
CAMPAIGN_VALIDATION_N: Final = 16
SAMPLED_VALIDATION_N: Final = 4
"""Con 16 resultados posibles y 1024 muestras, χ² es válido; con 2¹⁶ no lo sería."""


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="engine_limits", description="Techo de qubits por método y motor (#13)."
    )
    sub = parser.add_subparsers(dest="command", required=True)
    modes = ("smoke", "campaign")

    p_plan = sub.add_parser("plan", help="Imprime las claves de los jobs en JSON.")
    p_plan.add_argument("--mode", choices=modes, required=True)

    p_probe = sub.add_parser("probe", help="Ejecuta una prueba (uso interno de sweep).")
    p_probe.add_argument("--payload", required=True)
    p_probe.add_argument("--result", type=Path, required=True)

    p_sweep = sub.add_parser("sweep", help="Mide una combinación, o todas en modo smoke.")
    p_sweep.add_argument("--combo", required=True)
    p_sweep.add_argument("--mode", choices=modes, required=True)
    p_sweep.add_argument("--out-dir", type=Path, required=True)
    p_sweep.add_argument("--deadline-s", type=float, default=2880.0)

    p_ana = sub.add_parser("analyze", help="Reúne los resultados de los jobs en un informe.")
    p_ana.add_argument("input_dir", type=Path)
    p_ana.add_argument("--out-dir", type=Path, required=True)
    return parser


def run_child(
    payload: dict[str, JSONValue], result_path: Path
) -> tuple[ProbeResult, dict[str, JSONValue]]:
    """Lanza ``probe`` en un subproceso vigilado."""
    argv = [
        sys.executable,
        str(Path(__file__).resolve()),
        "probe",
        "--payload",
        json.dumps(payload),
        "--result",
        str(result_path),
    ]
    n = payload["n"]
    if not isinstance(n, int):
        raise TypeError(f"n debe ser entero: {n!r}")
    return run_watched(argv, n, result_path, WatchLimits())


class _Sweep:
    """Barrido de una combinación. Guarda lo medido tras cada prueba y cada familia."""

    def __init__(
        self,
        combo: Combo,
        mode: str,
        out_dir: Path,
        expired: Callable[[], bool],
        environment: dict[str, JSONValue],
    ) -> None:
        self.combo = combo
        self.smoke = mode == "smoke"
        self.expired = expired
        self.summary_path = out_dir / f"{combo.key}.json"
        self.records_path = out_dir / f"{combo.key}.jsonl"
        git = environment.get("git")
        local_sha = git.get("sha") if isinstance(git, dict) else None
        self.families: dict[str, dict[str, JSONValue]] = {
            family: self._entry(None) for family in FAMILIES if applies(combo, family)
        }
        self.header: dict[str, JSONValue] = {
            "schema": SCHEMA,
            "combo": combo.key,
            "mode": mode,
            "git_sha": os.environ.get("GITHUB_SHA") or local_sha,
            "run_id": os.environ.get("GITHUB_RUN_ID"),
            "environment": environment,
        }

    def _entry(self, limit: LimitResult | None, **validation: JSONValue) -> dict[str, JSONValue]:
        failure = None
        if limit is not None and limit.first_failure is not None:
            failure = next(
                p for p in limit.probes if p.n == limit.first_failure and p.cause == limit.cause
            )
        return {
            "status": "not_measured" if limit is None else limit.status,
            "threshold": None if limit is None else limit.threshold,
            "first_failure": None if limit is None else limit.first_failure,
            "cause": None if limit is None else limit.cause,
            "failure_phase": None if failure is None else failure.phase,
            "failure_detail": None if failure is None else failure.detail,
            "valid": None,
            "validation_n": None,
            "validation_metric": None,
            "validation_detail": None,
            **validation,
        }

    def _payload(self, family: Family, n: int, mode: str) -> dict[str, JSONValue]:
        return {"combo": self.combo.key, "family": family, "n": n, "seed": SEED, "mode": mode}

    def _save(self) -> None:
        data = {**self.header, "families": self.families}
        text = json.dumps(data, indent=2, sort_keys=True, ensure_ascii=False, allow_nan=False)
        atomic_write_text(self.summary_path, text + "\n")

    def _validate(self, family: Family, scratch: Path) -> dict[str, JSONValue]:
        if self.combo.sampled:
            n = SAMPLED_VALIDATION_N
        else:
            n = SMOKE_N if self.smoke else CAMPAIGN_VALIDATION_N
        result, record = run_child(self._payload(family, n, "validate"), scratch)
        return {
            "valid": result.ok and record.get("valid") is True,
            "validation_n": n,
            "validation_metric": record.get("metric"),
            "validation_detail": result.detail or None,
        }

    def _probe(self, family: Family, n: int, scratch: Path) -> ProbeResult:
        result, record = run_child(self._payload(family, n, "probe"), scratch)
        line = {
            "family": family,
            **dataclasses.asdict(result),
            "build_s": record.get("build_s"),
            "translate_s": record.get("translate_s"),
            "gates": record.get("gates"),
            "depth": record.get("depth"),
        }
        with self.records_path.open("a", encoding="utf-8") as stream:
            stream.write(json.dumps(line, ensure_ascii=False) + "\n")
            stream.flush()
            os.fsync(stream.fileno())
        print(f"{self.combo.key} {family} n={n}: {result.cause} {result.wall_s:.2f} s", flush=True)
        return result

    def run(self) -> bool:
        """Mide todas las familias. ``False`` si alguna validación o prueba de smoke falla."""
        self.records_path.parent.mkdir(parents=True, exist_ok=True)
        self.records_path.write_text("", encoding="utf-8")
        self._save()
        good = True
        with tempfile.TemporaryDirectory() as tmp:
            scratch = Path(tmp) / "result.json"
            for family in FAMILIES:
                if family not in self.families or self.expired():
                    continue
                validation = self._validate(family, scratch)
                limit: LimitResult | None = None
                if not validation["valid"]:
                    good = False
                elif self.smoke:
                    good = self._probe(family, SMOKE_N, scratch).ok and good
                else:
                    limit = find_limit(
                        lambda n, family=family: self._probe(family, n, scratch),
                        scalable=is_scalable(self.combo),
                        expired=self.expired,
                    )
                self.families[family] = self._entry(limit, **validation)
                self._save()
        return good


def _sweep(args: argparse.Namespace) -> int:
    smoke = args.mode == "smoke"
    try:
        combos = COMBOS if smoke and args.combo == "all" else (combo_from_key(args.combo),)
    except ValueError as exc:
        print(exc, file=sys.stderr)
        return 2
    started = time.monotonic()
    environment = capture_environment()

    def expired() -> bool:
        return time.monotonic() - started >= args.deadline_s

    results = [_Sweep(c, args.mode, args.out_dir, expired, environment).run() for c in combos]
    # En campaign una validación fallida es un dato: analyze la marca como inválida.
    return 1 if smoke and not all(results) else 0


def _analyze(args: argparse.Namespace) -> int:
    analysis = analyze(load_results(args.input_dir))
    text = json.dumps(analysis, indent=2, sort_keys=True, ensure_ascii=False, allow_nan=False)
    atomic_write_text(args.out_dir / "analysis.json", text + "\n")
    atomic_write_text(args.out_dir / "report.md", render_markdown(analysis))
    for name, svg in render_curves(args.input_dir).items():
        atomic_write_text(args.out_dir / "curves" / name, svg)
    return 1 if analysis["missing"] or analysis["incompatible"] else 0


def main(argv: Sequence[str] | None = None) -> int:
    """Punto de entrada CLI de R03."""
    args = _build_parser().parse_args(argv)
    if args.command == "plan":
        print(json.dumps(["all"] if args.mode == "smoke" else [c.key for c in COMBOS]))
        return 0
    if args.command == "probe":
        payload: dict[str, Any] = json.loads(args.payload)
        child_main(payload, args.result)
        return 0
    if args.command == "analyze":
        return _analyze(args)
    return _sweep(args)


if __name__ == "__main__":
    raise SystemExit(main())
