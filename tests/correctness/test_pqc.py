"""Pruebas de corrección PQC reales: round-trip, rechazo y KATs NIST ACVP (#62, UMBRAL-0016).

Se salta automáticamente si falta el extra opcional ``pqc`` (``cryptography`` + ``pqcrypto``).
"""

from __future__ import annotations

import pytest

from umbral.research.pqc import (
    PQC_SCHEMES,
    PqcBenchmarkConfig,
    PqcSchemeSpec,
    SignatureBackend,
    benchmark_scheme,
    build_backend,
    flip_last_bit,
    verify_nist_kats,
)

pytest.importorskip("cryptography")
pytest.importorskip("pqcrypto")


def _verify_rejects(backend: SignatureBackend, pk: object, msg: bytes, sig: bytes) -> bool:
    try:
        backend.verify(pk, msg, sig)
    except Exception:
        return True
    return False


def test_nist_acvp_kats_all_ten_pass_on_umbral_0016_split() -> None:
    results = verify_nist_kats()
    assert len(results) == 10
    for item in results:
        assert item.passed, f"Falló KAT {item.parameter_set} tc_id={item.tc_id}"


@pytest.mark.parametrize("spec", PQC_SCHEMES, ids=lambda s: s.name)
def test_roundtrip_and_tamper_rejection_all_16_schemes(spec: PqcSchemeSpec) -> None:
    backend = build_backend(spec.name)
    msg = b"umbral-pqc-correctness-check"
    pk, sk = backend.keygen()
    sig = backend.sign(sk, msg)
    backend.verify(pk, msg, sig)
    assert _verify_rejects(backend, pk, msg, flip_last_bit(sig))
    assert _verify_rejects(backend, pk, flip_last_bit(msg), sig)


def test_benchmark_smoke_ecdsa_mldsa44_slhdsa_sha2_128f() -> None:
    cfg = PqcBenchmarkConfig(
        repetitions=3,
        slow_repetitions=3,
        warmup=1,
        min_sample_s=0.001,
        max_batch=5,
        bootstrap_resamples=50,
        seed=7,
    )
    for name in ("ECDSA-secp256k1", "ML-DSA-44", "SLH-DSA-SHA2-128f"):
        res = benchmark_scheme(build_backend(name), cfg)
        assert res.roundtrip_ok
        assert res.tamper_sig_rejected
        assert res.tamper_msg_rejected
        assert res.keygen_s.median > 0.0
        assert res.sign_s.median > 0.0
        assert res.verify_s.median > 0.0
