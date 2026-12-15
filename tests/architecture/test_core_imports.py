"""Test de arquitectura (#23): ``umbral.core`` no importa motores ni dependencias no permitidas.

UMBRAL-0004 y ARCHITECTURE §2: el Core solo depende de la stdlib y ``jsonschema``.
UMBRAL-0012: ni los motores ni los experimentos importan ``umbral.hardware``, y el SDK de cada
proveedor de QPU solo aparece en su adaptador.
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

ALLOWED_THIRD_PARTY = frozenset({"jsonschema"})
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
        "qiskit_ibm_runtime",
        "cryptography",
        "pqcrypto",
    }
)

SRC = CORE.parent
# SDK de proveedores de QPU -> único módulo que puede nombrarlos (import o import perezoso).
PROVIDER_SDKS = {"qiskit_ibm_runtime": SRC / "hardware" / "ibm.py"}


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


def _modules(package: str) -> list[Path]:
    return sorted((SRC / package).rglob("*.py"))


def _umbral_imports(path: Path) -> set[str]:
    names: set[str] = set()
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"), filename=str(path))):
        if isinstance(node, ast.Import):
            names.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            names.add(node.module)
        elif isinstance(node, ast.Constant) and isinstance(node.value, str):
            names.add(node.value)
    return {n for n in names if n == "umbral.hardware" or n.startswith("umbral.hardware.")}


@pytest.mark.parametrize(
    "path", _modules("core") + _modules("engines") + _modules("research"), ids=lambda p: p.name
)
def test_hardware_is_not_imported_by_lower_layers(path: Path) -> None:
    assert not _umbral_imports(path), f"{path} importa umbral.hardware"


@pytest.mark.parametrize("sdk", sorted(PROVIDER_SDKS))
def test_provider_sdk_only_in_its_adapter(sdk: str) -> None:
    owner = PROVIDER_SDKS[sdk]
    offenders = [
        str(path.relative_to(SRC))
        for path in sorted(SRC.rglob("*.py"))
        if path != owner and sdk in path.read_text(encoding="utf-8")
    ]
    assert owner.exists()
    assert sdk in owner.read_text(encoding="utf-8")
    assert not offenders, f"{sdk} aparece fuera de {owner.name}: {offenders}"
