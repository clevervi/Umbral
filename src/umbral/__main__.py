"""Punto de entrada de la CLI ``umbral``.

Por ahora solo expone ``--version``; los subcomandos (list, validate, run) llegan en #28.
"""

from __future__ import annotations

import argparse
import os  # fallo intencional de Ruff (F401) para #19; se revierte en el siguiente commit
from collections.abc import Sequence

from umbral import __version__


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="umbral",
        description="Laboratorio reproducible de investigación cuántica y criptográfica.",
    )
    parser.add_argument("--version", action="version", version=f"umbral {__version__}")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    parser.parse_args(argv)
    parser.print_help()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
