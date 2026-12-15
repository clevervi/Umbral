"""Pruebas unitarias del conjunto KAT oficial NIST y del evaluador PQC (#16)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

import pqc_eval

ROOT = Path(__file__).resolve().parents[2]
KATS_PATH = ROOT / "tests" / "data" / "pqc_nist_kats.json"

# Tamaños oficiales de clave pública y firma válida (NIST FIPS 204 Tabla 2 y FIPS 205 Tabla 2).
EXPECTED_SIZES: dict[str, tuple[int, int]] = {
    "ML-DSA-44": (1312, 2420),
    "ML-DSA-65": (1952, 3309),
    "ML-DSA-87": (2592, 4627),
    "SLH-DSA-SHA2-128s": (32, 7856),
    "SLH-DSA-SHAKE-128f": (32, 17088),
}


def test_nist_kat_dataset_integrity_and_coverage() -> None:
    raw = json.loads(KATS_PATH.read_text(encoding="utf-8"))
    assert raw["schema_version"] == 1
    assert raw["source_repo"] == "https://github.com/usnistgov/ACVP-Server"
    assert len(raw["commit_sha"]) == 40

    vectors = pqc_eval.load_kat_vectors(KATS_PATH)
    assert len(vectors) == 10

    seen_valid: set[str] = set()
    seen_invalid: set[str] = set()
    for vec in vectors:
        ps = str(vec["parameter_set"])
        assert ps in EXPECTED_SIZES
        pk = bytes.fromhex(str(vec["pk_hex"]))
        sig = bytes.fromhex(str(vec["signature_hex"]))
        bytes.fromhex(str(vec["message_hex"]))
        bytes.fromhex(str(vec["context_hex"]))
        exp_pk, exp_sig = EXPECTED_SIZES[ps]
        assert len(pk) == exp_pk
        if bool(vec["expected_valid"]):
            assert len(sig) == exp_sig
            seen_valid.add(ps)
        else:
            seen_invalid.add(ps)

    assert seen_valid == set(EXPECTED_SIZES)
    assert seen_invalid == set(EXPECTED_SIZES)


def test_flip_byte_mutates_exactly_one_bit_and_rejects_empty() -> None:
    sample = b"\x00\x10\xff"
    flipped = pqc_eval.flip_byte(sample)
    assert len(flipped) == len(sample)
    assert flipped[:-1] == sample[:-1]
    assert (flipped[-1] ^ sample[-1]) == 0x01
    with pytest.raises(ValueError, match="vacía"):
        pqc_eval.flip_byte(b"")


def test_render_markdown_summary_formats_cells_and_interop() -> None:
    cells: list[dict[str, object]] = [
        {
            "candidate": "pqcrypto",
            "python_requested": "3.12",
            "status": "ok",
            "install_s": 1.2,
            "venv_bytes_after_install": 10 * 1024 * 1024,
            "probe": {
                "import_s": 0.01,
                "ml_dsa_sets": ["ML-DSA-44", "ML-DSA-65", "ML-DSA-87"],
                "slh_dsa_sets": ["SLH-DSA-SHA2-128s"],
                "kats": [{"passed": True}, {"passed": True}],
            },
        }
    ]
    interops: list[dict[str, object]] = [
        {"python_requested": "3.12", "status": "ok", "install_s": 2.3}
    ]
    md = pqc_eval.render_markdown_summary(cells, interops)
    assert "`pqcrypto`" in md
    assert "| 3 | 1 | 2/2 |" in md
    assert "Interoperabilidad cruzada" in md
