"""Punto de entrada de la CLI ``umbral``.

Subcomandos: ``qpu`` (ejecución manual en QPU física, UMBRAL-0012). Los de simulación (list,
validate, run) llegan en #28.
"""

from __future__ import annotations

import argparse
from collections.abc import Sequence

from umbral import __version__
from umbral.hardware import cli as qpu_cli


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="umbral",
        description="Laboratorio reproducible de investigación cuántica y criptográfica.",
    )
    parser.add_argument("--version", action="version", version=f"umbral {__version__}")
    subcommands = parser.add_subparsers(dest="command")
    qpu_cli.add_parser(subcommands)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.command == "qpu":
        return qpu_cli.run(args)
    parser.print_help()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
