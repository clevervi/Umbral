"""Test de arquitectura (#23): ``umbral.core`` no importa motores ni dependencias no permitidas.

UMBRAL-0004 y ARCHITECTURE §2: el Core solo depende de la stdlib, ``jsonschema`` y ``psutil``.
Se comprueba de dos formas: estáticamente (AST de cada módulo, incluidos imports perezosos dentro
de funciones) y en ejecución (``sys.modules`` tras importar todo ``umbral.core`` en un proceso
limpio).
"""

from __future__ import annotations

import ast
import json
import subprocess
import sys
from pathlib import Path

import pytest

CORE = Path(__file__).resolve().parents[2] / "src" / "umbral" / "core"

ALLOWED_THIRD_PARTY = frozenset({"jsonschema", "psutil"})
ENGINE_PACKAGES = frozenset(
    {
        "cirq",
        "qsimcirq",
        "qiskit",
        "qiskit_aer",
        "stim",
        "pymatching",
        "quimb",
        "cotengra",
        "cudaq",
        "numpy",
    }
)


def _core_modules() -> list[Path]:
    return sorted(CORE.rglob("*.py"))


def _imported_roots(path: Path) -> set[str]:
    roots: set[str] = set()
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"), filename=str(path))):
        if isinstance(node, ast.Import):
            roots.update(alias.name.split(".")[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            roots.add(node.module.split(".")[0])
    return roots


def test_core_has_modules() -> None:
    assert (CORE / "contracts.py") in _core_modules()


@pytest.mark.parametrize("path", _core_modules(), ids=lambda p: p.name)
def test_core_imports_only_allowed_packages(path: Path) -> None:
    allowed = set(sys.stdlib_module_names) | ALLOWED_THIRD_PARTY | {"umbral", "__future__"}
    forbidden = _imported_roots(path) - allowed
    assert not forbidden, f"{path.name} importa paquetes no permitidos en core: {forbidden}"


def test_engine_packages_are_never_allowed() -> None:
    assert not ENGINE_PACKAGES & ALLOWED_THIRD_PARTY


def test_importing_core_loads_no_engine() -> None:
    names = [
        "umbral.core" + ("" if p.stem == "__init__" else f".{p.stem}")
        for p in _core_modules()
        if p.parent == CORE
    ]
    code = (
        "import importlib, json, sys\n"
        f"for name in {names!r}: importlib.import_module(name)\n"
        "print(json.dumps(sorted({m.split('.')[0] for m in sys.modules})))"
    )
    out = subprocess.run(
        [sys.executable, "-c", code], capture_output=True, text=True, check=True
    ).stdout
    loaded = set(json.loads(out))
    assert not loaded & ENGINE_PACKAGES, loaded & ENGINE_PACKAGES
