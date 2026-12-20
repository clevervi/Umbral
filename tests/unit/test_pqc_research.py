"""Tests unitarios de ``umbral.research.pqc`` sin dependencias PQC externas (#62)."""

from __future__ import annotations

import hashlib
import hmac

import pytest

from umbral.research.pqc import (
    PQC_BENCHMARK_SCHEMA,
    PQC_SCHEMES,
    PqcBenchmarkConfig,
    PqcBenchmarkReport,
    PqcKatResult,
    PqcSchemeSpec,
    benchmark_scheme,
    build_backend,
    flip_last_bit,
    render_pqc_markdown,
)


class _FakeClock:
    def __init__(self, step_s: float) -> None:
        self._now = 0.0
        self._step = step_s

    def __call__(self) -> float:
        self._now += self._step
        return self._now


class _FakeBackend:
    """Backend determinista basado en HMAC-SHA256 para probar la lógica de medición."""

    def __init__(self, spec: PqcSchemeSpec, pk_len: int, sk_len: int, sig_len: int) -> None:
        self.spec = spec
        self.library_version = "0.0-test"
        self._pk_len = pk_len
        self._sk_len = sk_len
        self._sig_len = sig_len
        self._counter = 0

    def keygen(self) -> tuple[object, object]:
        self._counter += 1
        seed = f"key-{self._counter}".encode()
        sk = hashlib.sha256(seed).digest().ljust(self._sk_len, b"\x01")[: self._sk_len]
        pk = hashlib.sha256(sk).digest().ljust(self._pk_len, b"\x02")[: self._pk_len]
        return (pk, sk), sk

    def sign(self, sk: object, message: bytes) -> bytes:
        assert isinstance(sk, bytes)
        tag = hmac.new(sk, message, hashlib.sha256).digest()
        return tag.ljust(self._sig_len, b"\x03")[: self._sig_len]

    def verify(self, pk: object, message: bytes, signature: bytes) -> None:
        assert isinstance(pk, tuple)
        assert len(pk) == 2
        _pk_raw, sk = pk
        expected = self.sign(sk, message)
        if not hmac.compare_digest(expected, signature):
            raise ValueError("firma inválida")

    def pk_bytes(self, pk: object) -> int:
        assert isinstance(pk, tuple)
        assert isinstance(pk[0], bytes)
        return len(pk[0])

    def sk_bytes(self, sk: object) -> int:
        assert isinstance(sk, bytes)
        return len(sk)


def test_scheme_catalog_covers_all_16_umbral_0016_schemes() -> None:
    names = {s.name for s in PQC_SCHEMES}
    assert len(PQC_SCHEMES) == 16
    assert "ECDSA-secp256k1" in names
    assert {"ML-DSA-44", "ML-DSA-65", "ML-DSA-87"} <= names
    slh = [s for s in PQC_SCHEMES if s.family == "SLH-DSA"]
    assert len(slh) == 12
    assert all(s.library == "pqcrypto" for s in slh)
    assert all(s.library == "cryptography" for s in PQC_SCHEMES if s.family != "SLH-DSA")


def test_benchmark_scheme_calibrates_batches_and_verifies_tamper() -> None:
    fast_spec = PqcSchemeSpec("ML-DSA-44", "ML-DSA", "FIPS 204", "cryptography", 2, "seed")
    fast_backend = _FakeBackend(fast_spec, pk_len=1312, sk_len=32, sig_len=2420)
    cfg = PqcBenchmarkConfig(
        repetitions=7,
        slow_repetitions=5,
        warmup=1,
        min_sample_s=0.005,
        max_batch=10,
        slow_threshold_s=0.05,
        bootstrap_resamples=50,
        seed=42,
    )
    fast_res = benchmark_scheme(fast_backend, cfg, clock=_FakeClock(0.001))
    assert fast_res.roundtrip_ok is True
    assert fast_res.tamper_sig_rejected is True
    assert fast_res.tamper_msg_rejected is True
    assert fast_res.pk_bytes == 1312
    assert fast_res.sk_bytes == 32
    assert fast_res.sig_bytes == 2420
    assert fast_res.keygen_batch == 5
    assert fast_res.keygen_s.count == 7
    assert fast_res.keygen_s.median == pytest.approx(0.0002, rel=1e-9)
    assert fast_res.keygen_s.ci_low == pytest.approx(0.0002, rel=1e-9)
    assert fast_res.keygen_s.ci_high == pytest.approx(0.0002, rel=1e-9)

    slow_spec = PqcSchemeSpec("SLH-DSA-SHA2-256s", "SLH-DSA", "FIPS 205", "pqcrypto", 5, "expanded")
    slow_backend = _FakeBackend(slow_spec, pk_len=64, sk_len=128, sig_len=29792)
    slow_res = benchmark_scheme(slow_backend, cfg, clock=_FakeClock(0.1))
    assert slow_res.keygen_batch == 1
    assert slow_res.keygen_s.count == 5


def test_render_pqc_markdown_and_report_serialization() -> None:
    cfg = PqcBenchmarkConfig(
        repetitions=5, slow_repetitions=5, warmup=0, bootstrap_resamples=20, seed=1
    )
    ec_spec = PqcSchemeSpec("ECDSA-secp256k1", "ECDSA", "SEC 2", "cryptography", None, "scalar")
    ml_spec = PqcSchemeSpec("ML-DSA-44", "ML-DSA", "FIPS 204", "cryptography", 2, "seed")
    r_ec = benchmark_scheme(_FakeBackend(ec_spec, 33, 32, 71), cfg, clock=_FakeClock(0.002))
    r_ml = benchmark_scheme(_FakeBackend(ml_spec, 1312, 32, 2420), cfg, clock=_FakeClock(0.002))

    report = PqcBenchmarkReport(
        schema=PQC_BENCHMARK_SCHEMA,
        collected_at_utc="2026-12-15T00:00:00+00:00",
        python_version="3.12.0",
        platform_info={"cpu": "TestCPU", "vcpu": "4", "arch": "x86_64"},
        library_versions={"cryptography": "51.0.1", "pqcrypto": "1.0.0"},
        kats=(PqcKatResult("FIPS 204", "ML-DSA-44", "cryptography", 3, True, True, True),),
        results=(r_ec, r_ml),
    )
    assert report.all_passed is True
    payload = report.to_dict()
    assert payload["kats_passed"] == 1
    assert payload["kats_total"] == 1

    md = render_pqc_markdown(report)
    assert "ECDSA-secp256k1" in md
    assert "ML-DSA-44" in md
    assert "34.1x" in md  # 2420 / 71
    assert "OpenSSL (C/ASM" in md


def test_validation_guards() -> None:
    assert flip_last_bit(b"\x00\x02") == b"\x00\x03"
    with pytest.raises(ValueError, match="vacía"):
        flip_last_bit(b"")
    with pytest.raises(ValueError, match="desconocido"):
        build_backend("NOT-A-SCHEME")
    with pytest.raises(ValueError, match="repetitions"):
        PqcBenchmarkConfig(repetitions=2)
