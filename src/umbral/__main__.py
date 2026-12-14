"""Punto de entrada de la CLI ``umbral`` (#28, #44, #49, #59, UMBRAL-0012).

Subcomandos: ``list``, ``validate``, ``run``, ``bench``, ``report``, ``tune`` (Core, simulación,
benchmarks, informes y optimización) y ``qpu`` (ejecución manual en QPU física, UMBRAL-0012).
"""

from __future__ import annotations

import argparse
from collections.abc import Sequence

from umbral import __version__
from umbral import cli as core_cli
from umbral.hardware import cli as qpu_cli

_CORE_COMMANDS = frozenset({"list", "validate", "run", "bench", "report", "tune"})


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="umbral",
        description="Laboratorio reproducible de investigación cuántica y criptográfica.",
    )
    parser.add_argument("--version", action="version", version=f"umbral {__version__}")
    subcommands = parser.add_subparsers(dest="command")
    core_cli.add_subcommands(subcommands)
    qpu_cli.add_parser(subcommands)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.command in _CORE_COMMANDS:
        return core_cli.dispatch(args)
    if args.command == "qpu":
        return qpu_cli.run(args)
    parser.print_help()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
