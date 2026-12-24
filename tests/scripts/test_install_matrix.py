"""Tests de la matriz de instalación de motores (#12). No requieren motores instalados."""

from __future__ import annotations

import json
import sys
import tomllib
from pathlib import Path
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))

import engine_smoke  # noqa: E402
import install_matrix  # noqa: E402


def test_every_engine_has_specs_and_smoke() -> None:
    assert set(install_matrix.ENGINE_SPECS) == set(engine_smoke.ENGINES)


def test_specs_are_pinned() -> None:
    # Solo numpy (dependencia auxiliar del GHZ con cotengra) queda sin fijar.
    for specs in install_matrix.ENGINE_SPECS.values():
        for spec in specs:
            assert "==" in spec or spec == "numpy", spec


def test_from_statevector_big_endian() -> None:
    amp = 2**-0.5
    probs = engine_smoke._from_statevector([amp, 0, 0, 0, 0, 0, 0, amp])
    assert probs == pytest.approx({"000": 0.5, "111": 0.5})


def test_max_error_counts_missing_and_extra_states() -> None:
    assert engine_smoke.max_error({"000": 0.5, "111": 0.5}) == 0
    assert engine_smoke.max_error({"000": 1.0}) == pytest.approx(0.5)
    assert engine_smoke.max_error({"000": 0.5, "111": 0.4, "010": 0.1}) == pytest.approx(0.1)


@pytest.mark.parametrize("engine", ["cirq", "qiskit"])
def test_missing_engine_reports_import_failure(
    engine: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    def fail_import(name: str) -> None:
        raise ModuleNotFoundError(f"No module named '{name}'")

    monkeypatch.setattr(engine_smoke.importlib, "import_module", fail_import)
    result = engine_smoke.run(engine)
    assert result["status"] == "fail"
    assert result["stage"] == "import"
    assert "ModuleNotFoundError" in result["error"]
    assert isinstance(result["distributions"], list)


def test_smoke_main_writes_json(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def fake_ghz() -> dict[str, float]:
        return {"000": 0.5, "111": 0.5}

    tolerance = engine_smoke.ENGINES["stim"][2]
    monkeypatch.setitem(engine_smoke.ENGINES, "stim", ("json", fake_ghz, tolerance, ()))
    out = tmp_path / "smoke.json"
    assert engine_smoke.main(["stim", "--output", str(out)]) == 0
    data = json.loads(out.read_text(encoding="utf-8"))
    assert data["status"] == "ok"
    assert data["max_error"] == 0


def _cell(engine: str, python: str, **extra: Any) -> dict[str, Any]:
    return {"engine": engine, "python_requested": python, **extra}


def test_report_table_and_licenses() -> None:
    results = [
        _cell(
            "stim",
            "3.13",
            status="ok",
            stage="done",
            install_s=1.234,
            venv_bytes=64 * 2**20,
            smoke={"python": "3.13.5", "import_s": 0.012, "max_error": 3e-8, "distributions": []},
        ),
        _cell("cudaq", "3.14", status="fail", stage="install", log_tail="x\nno wheel | found\n"),
        _cell(
            "cudaq",
            "3.12",
            status="ok",
            stage="done",
            smoke={
                "python": "3.12.9",
                "max_error": 0.0,
                "distributions": [
                    {"name": "nvidia-cublas", "license": "LicenseRef-NVIDIA-Proprietary"},
                    {"name": "numpy", "license": "BSD-3-Clause"},
                ],
            },
        ),
    ]
    text = install_matrix.report(results, run_url="https://example.invalid/runs/1")
    lines = text.splitlines()
    assert "Run: https://example.invalid/runs/1" in lines
    rows = [line for line in lines if line.startswith("| ") and "---" not in line][1:]
    assert [r.split(" | ")[0] for r in rows] == ["| cudaq", "| cudaq", "| stim"]
    assert "| stim | 3.13.5 | ok | done | 1.2 | 64 | 0.01 | 3.0e-08 |  |" in lines
    assert any("fallo | install" in r and "no wheel \\| found" in r for r in rows)
    assert "- `nvidia-cublas`: LicenseRef-NVIDIA-Proprietary (motor: cudaq)" in lines
    assert "numpy" not in text


def test_report_numpy_versions_and_undeclared_licenses() -> None:
    results = [
        _cell(
            "cirq",
            "3.12",
            status="ok",
            stage="done",
            specs=["cirq-core==1.7.0"],
            smoke={
                "python": "3.12.16",
                "max_error": 0.0,
                "distributions": [
                    {"name": "cirq-core", "version": "1.7.0", "license": "Apache-2.0"},
                    {"name": "numpy", "version": "2.4.0", "license": "BSD-3-Clause"},
                ],
            },
        ),
        _cell(
            "cudaq",
            "3.12",
            status="ok",
            stage="done",
            specs=["cudaq==0.17.0"],
            smoke={
                "python": "3.12.16",
                "max_error": 0.0,
                "distributions": [
                    {"name": "cudaq", "version": "0.17.0", "license": None},
                    {"name": "numpy", "version": "2.5.5", "license": "BSD-3-Clause"},
                ],
            },
        ),
        _cell(
            "stim",
            "3.13",
            status="ok",
            stage="done",
            specs=["stim==1.16.0"],
            smoke={
                "python": "3.13.18",
                "max_error": 0.0,
                "distributions": [
                    {"name": "stim", "version": "1.16.0", "license": "Apache-2.0"},
                    {"name": "numpy", "version": "2.5.5", "license": "BSD-3-Clause"},
                ],
            },
        ),
        _cell(
            "qiskit",
            "3.13",
            status="ok",
            stage="done",
            specs=["qiskit==2.6.3"],
            smoke={
                "python": "3.13.18",
                "max_error": 0.0,
                "distributions": [
                    {"name": "qiskit", "version": "2.6.3", "license": "Apache-2.0"},
                    {"name": "numpy", "version": "2.5.5", "license": "BSD-3-Clause"},
                ],
            },
        ),
    ]
    text = install_matrix.report(results)
    assert "### Versiones de NumPy en entornos aislados" in text
    assert "- Python 3.12: `numpy==2.4.0` (cirq)" in text
    assert "- Python 3.12: `numpy==2.5.5` (cudaq)" in text
    assert (
        "- Nota: versiones diferentes de NumPy entre entornos aislados en Python 3.12 "
        "(no demuestra conflicto real; verificar restricciones o instalación conjunta)."
    ) in text
    assert (
        "- Python 3.13: versión compartida entre entornos aislados — `numpy==2.5.5` (qiskit, stim)"
    ) in text
    assert "versiones diferentes de NumPy entre entornos aislados en Python 3.13" not in text
    assert "### Paquetes raíz sin licencia declarada en METADATA" in text
    assert "- `cudaq`==`0.17.0` (motor: cudaq)" in text
    assert "### Licencias no OSI" not in text


def test_report_main_reads_cells(tmp_path: Path) -> None:
    sub = tmp_path / "cell-stim-3.13"
    sub.mkdir()
    cell = _cell("stim", "3.13", status="ok", stage="done", smoke={"max_error": 0.0})
    (sub / "cell-stim-3.13.json").write_text(json.dumps(cell), encoding="utf-8")
    out = tmp_path / "report.md"
    assert install_matrix.main(["report", str(tmp_path), "--output", str(out)]) == 0
    assert "| stim | 3.13 | ok |" in out.read_text(encoding="utf-8")


def test_pyproject_extras_match_verified_versions() -> None:
    """Las cotas inferiores de los extras (UMBRAL-0010) son las versiones verificadas en #12."""
    pyproject = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    extras: dict[str, list[str]] = pyproject["project"]["optional-dependencies"]
    verified = {
        name: version
        for specs in install_matrix.ENGINE_SPECS.values()
        for name, _, version in (spec.partition("==") for spec in specs)
        if version
    }
    engines = {"qsim", "aer", "stim", "tn"}
    # UMBRAL-0012: ``ibm`` es el SDK de un proveedor de QPU, no un motor; su versión se comprueba
    # en tests/hardware/test_ibm_sdk.py y en el job de CI con el extra instalado.
    # UMBRAL-0016: ``pqc`` agrupa las bibliotecas poscuánticas de #62; se verifica en pqc-eval.yml.
    # #42: ``qec`` combina Stim y PyMatching (MWPM) y se verifica en qec-eval.yml.
    assert set(extras) == engines | {"ibm", "pqc", "qec"}
    for extra in engines:
        for req in extras[extra]:
            name, _, lower = req.partition(">=")
            assert verified.get(name) == lower, req
