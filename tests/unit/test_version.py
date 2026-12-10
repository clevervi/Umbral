"""Tests del paquete base (#18)."""

from __future__ import annotations

import subprocess
import sys
from importlib.metadata import version

import pytest

import umbral
from umbral.__main__ import main

OPTIONAL_ENGINES = (
    "cirq",
    "qsimcirq",
    "qiskit",
    "qiskit_aer",
    "stim",
    "quimb",
    "cotengra",
    "cudaq",
)


def test_version_matches_distribution_metadata() -> None:
    assert umbral.__version__ == version("umbral")


def test_cli_version_flag(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as exc:
        main(["--version"])
    assert exc.value.code == 0
    assert capsys.readouterr().out.strip() == f"umbral {umbral.__version__}"


def test_cli_without_arguments_succeeds() -> None:
    assert main([]) == 0


def test_import_does_not_load_optional_engines() -> None:
    """Importar umbral en un intérprete limpio no debe cargar ningún motor (UMBRAL-0004)."""
    code = (
        "import sys, umbral; "
        f"loaded = [m for m in {OPTIONAL_ENGINES!r} if m in sys.modules]; "
        "print(','.join(loaded))"
    )
    result = subprocess.run(
        [sys.executable, "-c", code], capture_output=True, text=True, check=True
    )
    assert result.stdout.strip() == ""
