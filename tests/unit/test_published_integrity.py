"""Pruebas de integridad SHA-256 de registros QPU y predicciones publicadas (INT-02)."""

from __future__ import annotations

import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))

import verify_published_evidence as vpe  # noqa: E402


def test_published_hardware_runs_and_predictions_verify_cleanly() -> None:
    hw_count, pr_count, errors = vpe.verify_repository(ROOT)
    assert errors == []
    assert hw_count == 13
    assert pr_count == 10
    assert vpe.main(["--repo-root", str(ROOT)]) == 0


def test_verifier_detects_single_byte_tampering_and_unlisted_files(tmp_path: Path) -> None:
    hw_dst = tmp_path / vpe.HARDWARE_SUBDIR
    shutil.copytree(ROOT / vpe.HARDWARE_SUBDIR, hw_dst)

    # Manipular 1 byte en un registro copiado debe ser detectado inmediatamente.
    target = sorted(hw_dst.glob("*.json"))[0]
    original = target.read_bytes()
    target.write_bytes(original + b" ")
    _, errors = vpe.verify_directory(hw_dst, kind="hardware")
    assert any("SHA-256 distinto" in e for e in errors)

    # Restaurar y añadir un JSON no listado en SHA256SUMS.txt también debe fallar.
    target.write_bytes(original)
    (hw_dst / "hardware-run-unlisted.json").write_text("{}", encoding="utf-8")
    _, extra_errors = vpe.verify_directory(hw_dst, kind="hardware")
    assert any("sin huella" in e for e in extra_errors)
