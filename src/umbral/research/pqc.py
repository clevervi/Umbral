"""Benchmarks PQC: ML-DSA (FIPS 204), SLH-DSA (FIPS 205) y ECDSA secp256k1 (#62, UMBRAL-0016).

Mide tiempos de ``keygen``, ``sign`` y ``verify`` (mediana, IQR e intervalo de confianza
bootstrap al 95 % vía :func:`umbral.benchmarking.stats.summarize_samples`) y tamaños de clave y
firma para todos los conjuntos de parámetros elegidos en UMBRAL-0016:

- ``cryptography`` (OpenSSL 3.5+): ``ML-DSA-44``, ``ML-DSA-65``, ``ML-DSA-87`` y la referencia
  clásica ``ECDSA-secp256k1`` (SHA-256, clave pública SEC1 comprimida y firma DER).
- ``pqcrypto`` (Rust PyO3): los 12 conjuntos ``SLH-DSA`` (``SHA2``/``SHAKE`` × ``128/192/256`` ×
  ``s/f``).

No implementa primitivas criptográficas propias ni realiza afirmaciones de seguridad propias.
Las dependencias PQC se importan de forma perezosa y viven en el extra opcional ``pqc``.
"""

from __future__ import annotations

import argparse
import importlib
import importlib.metadata
import json
import math
import os
import platform
import subprocess
import sys
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Final, Literal, Protocol, cast

from umbral.benchmarking.stats import (
    DEFAULT_BOOTSTRAP_RESAMPLES,
    DEFAULT_CONFIDENCE,
    MetricSummary,
    summarize_samples,
)

__all__ = [
    "PQC_BENCHMARK_SCHEMA",
    "PQC_SCHEMES",
    "PqcBenchmarkConfig",
    "PqcBenchmarkReport",
    "PqcKatResult",
    "PqcSchemeBenchmark",
    "PqcSchemeSpec",
    "SignatureBackend",
    "benchmark_scheme",
    "build_backend",
    "flip_last_bit",
    "render_pqc_markdown",
    "run_pqc_benchmarks",
    "verify_nist_kats",
]

PQC_BENCHMARK_SCHEMA: Final = "umbral.pqc_benchmark.v1"
DEFAULT_MESSAGE: Final = b"umbral-pqc-benchmark-payload-v1:" * 8  # 256 bytes
DEFAULT_KATS_PATH: Final = (
    Path(__file__).resolve().parents[3] / "tests" / "data" / "pqc_nist_kats.json"
)

SchemeFamily = Literal["ECDSA", "ML-DSA", "SLH-DSA"]
PqcLibrary = Literal["cryptography", "pqcrypto"]
SkRepresentation = Literal["scalar", "seed", "expanded"]


@dataclass(frozen=True, slots=True)
class PqcSchemeSpec:
    """Especificación declarativa de un esquema de firma evaluado en #62."""

    name: str
    family: SchemeFamily
    standard: str
    library: PqcLibrary
    nist_level: int | None
    sk_representation: SkRepresentation


PQC_SCHEMES: Final[tuple[PqcSchemeSpec, ...]] = (
    PqcSchemeSpec("ECDSA-secp256k1", "ECDSA", "SEC 2 / FIPS 186-5", "cryptography", None, "scalar"),
    PqcSchemeSpec("ML-DSA-44", "ML-DSA", "FIPS 204", "cryptography", 2, "seed"),
    PqcSchemeSpec("ML-DSA-65", "ML-DSA", "FIPS 204", "cryptography", 3, "seed"),
    PqcSchemeSpec("ML-DSA-87", "ML-DSA", "FIPS 204", "cryptography", 5, "seed"),
    PqcSchemeSpec("SLH-DSA-SHA2-128s", "SLH-DSA", "FIPS 205", "pqcrypto", 1, "expanded"),
    PqcSchemeSpec("SLH-DSA-SHA2-128f", "SLH-DSA", "FIPS 205", "pqcrypto", 1, "expanded"),
    PqcSchemeSpec("SLH-DSA-SHA2-192s", "SLH-DSA", "FIPS 205", "pqcrypto", 3, "expanded"),
    PqcSchemeSpec("SLH-DSA-SHA2-192f", "SLH-DSA", "FIPS 205", "pqcrypto", 3, "expanded"),
    PqcSchemeSpec("SLH-DSA-SHA2-256s", "SLH-DSA", "FIPS 205", "pqcrypto", 5, "expanded"),
    PqcSchemeSpec("SLH-DSA-SHA2-256f", "SLH-DSA", "FIPS 205", "pqcrypto", 5, "expanded"),
    PqcSchemeSpec("SLH-DSA-SHAKE-128s", "SLH-DSA", "FIPS 205", "pqcrypto", 1, "expanded"),
    PqcSchemeSpec("SLH-DSA-SHAKE-128f", "SLH-DSA", "FIPS 205", "pqcrypto", 1, "expanded"),
    PqcSchemeSpec("SLH-DSA-SHAKE-192s", "SLH-DSA", "FIPS 205", "pqcrypto", 3, "expanded"),
    PqcSchemeSpec("SLH-DSA-SHAKE-192f", "SLH-DSA", "FIPS 205", "pqcrypto", 3, "expanded"),
    PqcSchemeSpec("SLH-DSA-SHAKE-256s", "SLH-DSA", "FIPS 205", "pqcrypto", 5, "expanded"),
    PqcSchemeSpec("SLH-DSA-SHAKE-256f", "SLH-DSA", "FIPS 205", "pqcrypto", 5, "expanded"),
)

SCHEME_BY_NAME: Final[dict[str, PqcSchemeSpec]] = {s.name: s for s in PQC_SCHEMES}

_PQCRYPTO_SLH_MODULES: Final[dict[str, str]] = {
    "SLH-DSA-SHA2-128s": "pqcrypto.sign.slh_dsa_sha2_128s",
    "SLH-DSA-SHA2-128f": "pqcrypto.sign.slh_dsa_sha2_128f",
    "SLH-DSA-SHA2-192s": "pqcrypto.sign.slh_dsa_sha2_192s",
    "SLH-DSA-SHA2-192f": "pqcrypto.sign.slh_dsa_sha2_192f",
    "SLH-DSA-SHA2-256s": "pqcrypto.sign.slh_dsa_sha2_256s",
    "SLH-DSA-SHA2-256f": "pqcrypto.sign.slh_dsa_sha2_256f",
    "SLH-DSA-SHAKE-128s": "pqcrypto.sign.slh_dsa_shake_128s",
    "SLH-DSA-SHAKE-128f": "pqcrypto.sign.slh_dsa_shake_128f",
    "SLH-DSA-SHAKE-192s": "pqcrypto.sign.slh_dsa_shake_192s",
    "SLH-DSA-SHAKE-192f": "pqcrypto.sign.slh_dsa_shake_192f",
    "SLH-DSA-SHAKE-256s": "pqcrypto.sign.slh_dsa_shake_256s",
    "SLH-DSA-SHAKE-256f": "pqcrypto.sign.slh_dsa_shake_256f",
}


class SignatureBackend(Protocol):
    """Interfaz mínima uniforme para medir y validar un esquema de firma."""

    spec: PqcSchemeSpec
    library_version: str

    def keygen(self) -> tuple[object, object]: ...
    def sign(self, sk: object, message: bytes) -> bytes: ...
    def verify(self, pk: object, message: bytes, signature: bytes) -> None: ...
    def pk_bytes(self, pk: object) -> int: ...
    def sk_bytes(self, sk: object) -> int: ...


@dataclass(frozen=True, slots=True)
class PqcBenchmarkConfig:
    """Parámetros de medición y remuestreo bootstrap para benchmarks PQC."""

    repetitions: int = 21
    slow_repetitions: int = 9
    warmup: int = 2
    min_sample_s: float = 0.005
    max_batch: int = 200
    slow_threshold_s: float = 0.05
    message: bytes = DEFAULT_MESSAGE
    confidence: float = DEFAULT_CONFIDENCE
    bootstrap_resamples: int = DEFAULT_BOOTSTRAP_RESAMPLES
    seed: int = 0

    def __post_init__(self) -> None:
        if self.repetitions < 3 or self.slow_repetitions < 3:
            raise ValueError("repetitions y slow_repetitions deben ser >= 3")
        if self.warmup < 0:
            raise ValueError("warmup debe ser >= 0")
        if self.min_sample_s <= 0 or self.max_batch < 1:
            raise ValueError("min_sample_s > 0 y max_batch >= 1 requeridos")


@dataclass(frozen=True, slots=True)
class PqcKatResult:
    """Resultado de un vector KAT oficial NIST ACVP."""

    standard: str
    parameter_set: str
    library: PqcLibrary
    tc_id: int
    expected_valid: bool
    actual_valid: bool
    passed: bool

    def to_dict(self) -> dict[str, object]:
        return {
            "standard": self.standard,
            "parameter_set": self.parameter_set,
            "library": self.library,
            "tc_id": self.tc_id,
            "expected_valid": self.expected_valid,
            "actual_valid": self.actual_valid,
            "passed": self.passed,
        }


@dataclass(frozen=True, slots=True)
class PqcSchemeBenchmark:
    """Resultados medidos de un esquema de firma (tamaños + tiempos con IC 95 %)."""

    spec: PqcSchemeSpec
    library_version: str
    pk_bytes: int
    sk_bytes: int
    sig_bytes: int
    sig_bytes_min: int
    sig_bytes_max: int
    message_bytes: int
    warmup: int
    keygen_s: MetricSummary
    sign_s: MetricSummary
    verify_s: MetricSummary
    keygen_batch: int
    sign_batch: int
    verify_batch: int
    roundtrip_ok: bool
    tamper_sig_rejected: bool
    tamper_msg_rejected: bool

    def to_dict(self) -> dict[str, object]:
        return {
            "name": self.spec.name,
            "family": self.spec.family,
            "standard": self.spec.standard,
            "library": self.spec.library,
            "library_version": self.library_version,
            "nist_level": self.spec.nist_level,
            "sk_representation": self.spec.sk_representation,
            "pk_bytes": self.pk_bytes,
            "sk_bytes": self.sk_bytes,
            "sig_bytes": self.sig_bytes,
            "sig_bytes_min": self.sig_bytes_min,
            "sig_bytes_max": self.sig_bytes_max,
            "message_bytes": self.message_bytes,
            "warmup": self.warmup,
            "keygen_batch": self.keygen_batch,
            "sign_batch": self.sign_batch,
            "verify_batch": self.verify_batch,
            "keygen_s": self.keygen_s.to_flat_dict("keygen_s"),
            "sign_s": self.sign_s.to_flat_dict("sign_s"),
            "verify_s": self.verify_s.to_flat_dict("verify_s"),
            "keygen_count": self.keygen_s.count,
            "sign_count": self.sign_s.count,
            "verify_count": self.verify_s.count,
            "roundtrip_ok": self.roundtrip_ok,
            "tamper_sig_rejected": self.tamper_sig_rejected,
            "tamper_msg_rejected": self.tamper_msg_rejected,
        }


@dataclass(frozen=True, slots=True)
class PqcBenchmarkReport:
    """Informe completo serializable y trazable de una corrida de benchmarks PQC."""

    schema: str
    collected_at_utc: str
    python_version: str
    platform_info: Mapping[str, str]
    library_versions: Mapping[str, str]
    kats: tuple[PqcKatResult, ...]
    results: tuple[PqcSchemeBenchmark, ...]

    @property
    def all_passed(self) -> bool:
        kats_ok = all(k.passed for k in self.kats)
        schemes_ok = all(
            r.roundtrip_ok and r.tamper_sig_rejected and r.tamper_msg_rejected for r in self.results
        )
        return kats_ok and schemes_ok and bool(self.results)

    def to_dict(self) -> dict[str, object]:
        return {
            "schema": self.schema,
            "collected_at_utc": self.collected_at_utc,
            "python_version": self.python_version,
            "platform": dict(self.platform_info),
            "library_versions": dict(self.library_versions),
            "kats_passed": sum(1 for k in self.kats if k.passed),
            "kats_total": len(self.kats),
            "all_passed": self.all_passed,
            "kats": [k.to_dict() for k in self.kats],
            "results": [r.to_dict() for r in self.results],
        }


def flip_last_bit(data: bytes) -> bytes:
    """Invierte el bit menos significativo del último byte."""
    if not data:
        raise ValueError("No se puede alterar una secuencia vacía")
    buf = bytearray(data)
    buf[-1] ^= 0x01
    return bytes(buf)


def _pkg_version(name: str) -> str:
    try:
        return importlib.metadata.version(name)
    except importlib.metadata.PackageNotFoundError:
        return "unavailable"


def _check_raises(fn: Callable[..., object], *args: object, **kwargs: object) -> bool:
    try:
        fn(*args, **kwargs)
    except Exception:
        return True
    return False


class _EcdsaSecp256k1Backend:
    """Backend clásico ECDSA secp256k1 (SHA-256) sobre ``cryptography``."""

    def __init__(self, spec: PqcSchemeSpec) -> None:
        try:
            self._ec: Any = importlib.import_module("cryptography.hazmat.primitives.asymmetric.ec")
            self._hashes: Any = importlib.import_module("cryptography.hazmat.primitives.hashes")
            self._ser: Any = importlib.import_module("cryptography.hazmat.primitives.serialization")
        except ImportError as exc:
            raise RuntimeError("Falta el extra opcional 'pqc' (cryptography)") from exc
        self.spec = spec
        self.library_version = _pkg_version("cryptography")
        self._curve = self._ec.SECP256K1()
        self._algo = self._ec.ECDSA(self._hashes.SHA256())

    def keygen(self) -> tuple[object, object]:
        sk = self._ec.generate_private_key(self._curve)
        return sk.public_key(), sk

    def sign(self, sk: object, message: bytes) -> bytes:
        return cast("bytes", cast("Any", sk).sign(message, self._algo))

    def verify(self, pk: object, message: bytes, signature: bytes) -> None:
        cast("Any", pk).verify(signature, message, self._algo)

    def pk_bytes(self, pk: object) -> int:
        raw = cast(
            "bytes",
            cast("Any", pk).public_bytes(
                self._ser.Encoding.X962, self._ser.PublicFormat.CompressedPoint
            ),
        )
        return len(raw)

    def sk_bytes(self, sk: object) -> int:
        # Escalar privado de secp256k1: 32 bytes (256 bits).
        priv_val = int(cast("Any", sk).private_numbers().private_value)
        return max(32, (priv_val.bit_length() + 7) // 8)


class _CryptoMldsaBackend:
    """Backend ML-DSA (FIPS 204) sobre ``cryptography`` (OpenSSL 3.5+)."""

    _CLASS_NAMES: Final[dict[str, str]] = {
        "ML-DSA-44": "MLDSA44PrivateKey",
        "ML-DSA-65": "MLDSA65PrivateKey",
        "ML-DSA-87": "MLDSA87PrivateKey",
    }

    def __init__(self, spec: PqcSchemeSpec) -> None:
        try:
            mldsa_mod: Any = importlib.import_module(
                "cryptography.hazmat.primitives.asymmetric.mldsa"
            )
        except ImportError as exc:
            raise RuntimeError("Falta el extra opcional 'pqc' (cryptography)") from exc
        self.spec = spec
        self.library_version = _pkg_version("cryptography")
        self._priv_cls: Any = getattr(mldsa_mod, self._CLASS_NAMES[spec.name])

    def keygen(self) -> tuple[object, object]:
        sk = self._priv_cls.generate()
        return sk.public_key(), sk

    def sign(self, sk: object, message: bytes) -> bytes:
        return cast("bytes", cast("Any", sk).sign(message))

    def verify(self, pk: object, message: bytes, signature: bytes) -> None:
        cast("Any", pk).verify(signature, message)

    def pk_bytes(self, pk: object) -> int:
        return len(cast("bytes", cast("Any", pk).public_bytes_raw()))

    def sk_bytes(self, sk: object) -> int:
        return len(cast("bytes", cast("Any", sk).private_bytes_raw()))


class _PqcryptoSlhBackend:
    """Backend SLH-DSA (FIPS 205) sobre ``pqcrypto`` (Rust PyO3)."""

    def __init__(self, spec: PqcSchemeSpec) -> None:
        mod_path = _PQCRYPTO_SLH_MODULES[spec.name]
        try:
            self._mod: Any = importlib.import_module(mod_path)
        except ImportError as exc:
            raise RuntimeError("Falta el extra opcional 'pqc' (pqcrypto)") from exc
        self.spec = spec
        self.library_version = _pkg_version("pqcrypto")

    def keygen(self) -> tuple[object, object]:
        pk, sk = cast("tuple[bytes, bytes]", self._mod.keygen())
        return pk, sk

    def sign(self, sk: object, message: bytes) -> bytes:
        return cast("bytes", self._mod.sign(sk, message))

    def verify(self, pk: object, message: bytes, signature: bytes) -> None:
        self._mod.verify(pk, message, signature)

    def pk_bytes(self, pk: object) -> int:
        return len(cast("bytes", pk))

    def sk_bytes(self, sk: object) -> int:
        return len(cast("bytes", sk))


def build_backend(scheme_name: str) -> SignatureBackend:
    """Construye el backend correspondiente al esquema elegido en UMBRAL-0016."""
    if scheme_name not in SCHEME_BY_NAME:
        raise ValueError(f"Esquema PQC desconocido: {scheme_name}")
    spec = SCHEME_BY_NAME[scheme_name]
    if spec.family == "ECDSA":
        return _EcdsaSecp256k1Backend(spec)
    if spec.family == "ML-DSA":
        return _CryptoMldsaBackend(spec)
    return _PqcryptoSlhBackend(spec)


def _calibrate_and_measure(
    op: Callable[[], object],
    cfg: PqcBenchmarkConfig,
    seed: int,
    clock: Callable[[], float] = time.perf_counter,
) -> tuple[MetricSummary, int]:
    """Calibra el tamaño de lote para superar ``min_sample_s`` y recoge muestras cronometradas."""
    for _ in range(cfg.warmup):
        op()

    t0 = clock()
    op()
    probe_s = max(clock() - t0, 1e-9)

    if probe_s >= cfg.slow_threshold_s:
        batch = 1
        reps = cfg.slow_repetitions
    elif probe_s < cfg.min_sample_s:
        batch = min(cfg.max_batch, max(1, math.ceil(cfg.min_sample_s / probe_s)))
        reps = cfg.repetitions
    else:
        batch = 1
        reps = cfg.repetitions

    samples: list[float] = []
    for _ in range(reps):
        start = clock()
        for _ in range(batch):
            op()
        elapsed = clock() - start
        samples.append(elapsed / batch)

    summary = summarize_samples(
        samples,
        confidence=cfg.confidence,
        resamples=cfg.bootstrap_resamples,
        seed=seed,
    )
    return summary, batch


def benchmark_scheme(
    backend: SignatureBackend,
    cfg: PqcBenchmarkConfig | None = None,
    *,
    clock: Callable[[], float] = time.perf_counter,
) -> PqcSchemeBenchmark:
    """Valida round-trip/tamper y mide ``keygen``, ``sign`` y ``verify`` para un esquema."""
    active_cfg = cfg or PqcBenchmarkConfig()
    msg = active_cfg.message

    pk, sk = backend.keygen()
    sig = backend.sign(sk, msg)
    backend.verify(pk, msg, sig)
    sig_rej = _check_raises(backend.verify, pk, msg, flip_last_bit(sig))
    msg_rej = _check_raises(backend.verify, pk, flip_last_bit(msg), sig)

    sig_lengths: list[int] = [len(sig)]
    for _ in range(4):
        sig_lengths.append(len(backend.sign(sk, msg)))

    kg_summary, kg_batch = _calibrate_and_measure(
        backend.keygen, active_cfg, seed=active_cfg.seed + 1, clock=clock
    )
    sign_summary, sign_batch = _calibrate_and_measure(
        lambda: backend.sign(sk, msg), active_cfg, seed=active_cfg.seed + 2, clock=clock
    )
    ver_summary, ver_batch = _calibrate_and_measure(
        lambda: backend.verify(pk, msg, sig), active_cfg, seed=active_cfg.seed + 3, clock=clock
    )

    sig_lengths.sort()
    return PqcSchemeBenchmark(
        spec=backend.spec,
        library_version=backend.library_version,
        pk_bytes=backend.pk_bytes(pk),
        sk_bytes=backend.sk_bytes(sk),
        sig_bytes=sig_lengths[len(sig_lengths) // 2],
        sig_bytes_min=sig_lengths[0],
        sig_bytes_max=sig_lengths[-1],
        message_bytes=len(msg),
        warmup=active_cfg.warmup,
        keygen_s=kg_summary,
        sign_s=sign_summary,
        verify_s=ver_summary,
        keygen_batch=kg_batch,
        sign_batch=sign_batch,
        verify_batch=ver_batch,
        roundtrip_ok=True,
        tamper_sig_rejected=sig_rej,
        tamper_msg_rejected=msg_rej,
    )


def verify_nist_kats(kats_path: Path = DEFAULT_KATS_PATH) -> tuple[PqcKatResult, ...]:
    """Ejecuta los 10 vectores KAT oficiales NIST ACVP sobre el reparto de UMBRAL-0016."""
    raw = cast("dict[str, object]", json.loads(kats_path.read_text(encoding="utf-8")))
    raw_vectors = cast("list[dict[str, object]]", raw["vectors"])

    mldsa_mod: Any = importlib.import_module("cryptography.hazmat.primitives.asymmetric.mldsa")
    pub_classes: dict[str, Any] = {
        "ML-DSA-44": mldsa_mod.MLDSA44PublicKey,
        "ML-DSA-65": mldsa_mod.MLDSA65PublicKey,
        "ML-DSA-87": mldsa_mod.MLDSA87PublicKey,
    }

    results: list[PqcKatResult] = []
    for vec in raw_vectors:
        standard = str(vec["standard"])
        ps = str(vec["parameter_set"])
        tc_id = int(cast("int", vec["tc_id"]))
        expected = bool(vec["expected_valid"])
        pk_b = bytes.fromhex(str(vec["pk_hex"]))
        msg_b = bytes.fromhex(str(vec["message_hex"]))
        ctx_b = bytes.fromhex(str(vec["context_hex"]))
        sig_b = bytes.fromhex(str(vec["signature_hex"]))

        if standard == "FIPS 204":
            lib: PqcLibrary = "cryptography"
            pub = pub_classes[ps].from_public_bytes(pk_b)
            actual = not _check_raises(pub.verify, sig_b, msg_b, context=ctx_b)
        else:
            lib = "pqcrypto"
            mod: Any = importlib.import_module(_PQCRYPTO_SLH_MODULES[ps])
            actual = not _check_raises(mod.verify, pk_b, msg_b, sig_b, ctx_b)

        results.append(
            PqcKatResult(
                standard=standard,
                parameter_set=ps,
                library=lib,
                tc_id=tc_id,
                expected_valid=expected,
                actual_valid=actual,
                passed=actual == expected,
            )
        )
    return tuple(results)


def _detect_cpu_model() -> str:
    cpuinfo = Path("/proc/cpuinfo")
    if cpuinfo.is_file():
        for line in cpuinfo.read_text(encoding="utf-8", errors="ignore").splitlines():
            if line.lower().startswith("model name"):
                return line.split(":", 1)[1].strip()
    return platform.processor() or platform.machine()


def _detect_git_sha() -> str:
    try:
        proc = subprocess.run(  # noqa: S603 - comando fijo sin entrada externa
            ["git", "rev-parse", "HEAD"],  # noqa: S607
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
        if proc.returncode == 0:
            return proc.stdout.strip()
    except OSError:
        pass
    return "unknown"


def run_pqc_benchmarks(
    scheme_names: Sequence[str] | None = None,
    cfg: PqcBenchmarkConfig | None = None,
    *,
    kats_path: Path | None = DEFAULT_KATS_PATH,
) -> PqcBenchmarkReport:
    """Ejecuta la suite completa de KATs NIST + benchmarks PQC y devuelve el informe."""
    active_cfg = cfg or PqcBenchmarkConfig()
    names = tuple(scheme_names) if scheme_names is not None else tuple(SCHEME_BY_NAME)
    kats = verify_nist_kats(kats_path) if kats_path is not None and kats_path.is_file() else ()

    rows: list[PqcSchemeBenchmark] = []
    for idx, name in enumerate(names):
        backend = build_backend(name)
        per_cfg = PqcBenchmarkConfig(
            repetitions=active_cfg.repetitions,
            slow_repetitions=active_cfg.slow_repetitions,
            warmup=active_cfg.warmup,
            min_sample_s=active_cfg.min_sample_s,
            max_batch=active_cfg.max_batch,
            slow_threshold_s=active_cfg.slow_threshold_s,
            message=active_cfg.message,
            confidence=active_cfg.confidence,
            bootstrap_resamples=active_cfg.bootstrap_resamples,
            seed=active_cfg.seed + idx * 10,
        )
        rows.append(benchmark_scheme(backend, per_cfg))

    platform_info = {
        "os": f"{platform.system()} {platform.release()}",
        "arch": platform.machine(),
        "cpu": _detect_cpu_model(),
        "vcpu": str(os.cpu_count() or 0),
        "git_sha": _detect_git_sha(),
    }
    lib_versions = {
        "cryptography": _pkg_version("cryptography"),
        "pqcrypto": _pkg_version("pqcrypto"),
    }
    return PqcBenchmarkReport(
        schema=PQC_BENCHMARK_SCHEMA,
        collected_at_utc=datetime.now(UTC).isoformat(timespec="seconds"),
        python_version=platform.python_version(),
        platform_info=platform_info,
        library_versions=lib_versions,
        kats=kats,
        results=tuple(rows),
    )


def _fmt_ms_ci(summary: MetricSummary) -> str:
    med = summary.median * 1000.0
    lo = summary.ci_low * 1000.0
    hi = summary.ci_high * 1000.0
    if med < 1.0:
        return f"{med:.3f} [{lo:.3f}, {hi:.3f}]"
    if med < 100.0:
        return f"{med:.2f} [{lo:.2f}, {hi:.2f}]"
    return f"{med:.1f} [{lo:.1f}, {hi:.1f}]"


def render_pqc_markdown(report: PqcBenchmarkReport) -> str:
    """Renderiza tablas Markdown trazables de tamaños y tiempos con IC 95 %."""
    ecdsa = next((r for r in report.results if r.spec.family == "ECDSA"), None)
    base_pk = ecdsa.pk_bytes if ecdsa else None
    base_sig = ecdsa.sig_bytes if ecdsa else None

    lines = [
        "## Resultados empíricos de benchmarks PQC (#62)",
        "",
        f"- **Fecha (UTC):** `{report.collected_at_utc}`",
        f"- **Entorno:** `{report.platform_info.get('cpu', '—')}` "
        f"({report.platform_info.get('vcpu', '—')} vCPU, "
        f"`{report.platform_info.get('arch', '—')}`, Python `{report.python_version}`)",
        f"- **Bibliotecas:** `cryptography=={report.library_versions.get('cryptography', '—')}` "
        f"(OpenSSL C/ASM: ECDSA + ML-DSA), "
        f"`pqcrypto=={report.library_versions.get('pqcrypto', '—')}` (Rust PyO3: SLH-DSA)",
        f"- **KATs NIST ACVP:** {sum(1 for k in report.kats if k.passed)}/{len(report.kats)} "
        "en verde",
        "",
        "> **Nota metodológica:** ML-DSA y ECDSA se miden en OpenSSL (C/ASM vía `cryptography`), "
        "mientras que SLH-DSA se mide en Rust (`pqcrypto`). Las diferencias de tiempo reflejan "
        "tanto el coste algorítmico como la implementación; no se realizan afirmaciones de "
        "seguridad propias.",
        "",
        "### Tamaños de clave y firma (bytes)",
        "",
        "| Esquema | Estándar | Nivel NIST | Biblioteca | Clave pública (B) | "
        "Clave secreta (B) | Firma (B) | Ratio firma vs ECDSA |",
        "|---|---|---|---|---:|---:|---:|---:|",
    ]
    for r in report.results:
        lvl = str(r.spec.nist_level) if r.spec.nist_level is not None else "clásico"
        sig_col = (
            f"{r.sig_bytes}"
            if r.sig_bytes_min == r.sig_bytes_max
            else f"{r.sig_bytes} ({r.sig_bytes_min}–{r.sig_bytes_max})"
        )
        ratio = f"{r.sig_bytes / base_sig:.1f}×" if base_sig else "—"
        pk_note = f"{r.pk_bytes}" + (
            f" ({r.pk_bytes / base_pk:.1f}×)" if base_pk and r.spec.family != "ECDSA" else ""
        )
        sk_col = f"{r.sk_bytes} ({r.spec.sk_representation})"
        lines.append(
            f"| `{r.spec.name}` | {r.spec.standard} | {lvl} | `{r.spec.library}` | "
            f"{pk_note} | {sk_col} | {sig_col} | {ratio} |"
        )

    lines.extend(
        [
            "",
            "### Tiempos por operación — mediana e IC bootstrap 95 % (ms)",
            "",
            "| Esquema | Biblioteca | `keygen` ms [IC 95 %] | `sign` ms [IC 95 %] | "
            "`verify` ms [IC 95 %] | n (kg/s/v) | batch (kg/s/v) |",
            "|---|---|---:|---:|---:|---|---|",
        ]
    )
    for r in report.results:
        lines.append(
            f"| `{r.spec.name}` | `{r.spec.library}` | {_fmt_ms_ci(r.keygen_s)} | "
            f"{_fmt_ms_ci(r.sign_s)} | {_fmt_ms_ci(r.verify_s)} | "
            f"{r.keygen_s.count}/{r.sign_s.count}/{r.verify_s.count} | "
            f"{r.keygen_batch}/{r.sign_batch}/{r.verify_batch} |"
        )
    lines.append("")
    return "\n".join(lines)


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Benchmarks PQC (#62, UMBRAL-0016)")
    parser.add_argument("--schemes", nargs="*", default=None, help="Subconjunto de esquemas")
    parser.add_argument("--repetitions", type=int, default=21)
    parser.add_argument("--slow-repetitions", type=int, default=9)
    parser.add_argument("--warmup", type=int, default=2)
    parser.add_argument("--seed", type=int, default=0)
    parser.add_argument("--kats", type=Path, default=DEFAULT_KATS_PATH)
    parser.add_argument("--output-json", type=Path, required=True)
    parser.add_argument("--output-md", type=Path, default=None)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = _build_parser().parse_args(argv)
    cfg = PqcBenchmarkConfig(
        repetitions=args.repetitions,
        slow_repetitions=args.slow_repetitions,
        warmup=args.warmup,
        seed=args.seed,
    )
    report = run_pqc_benchmarks(args.schemes, cfg, kats_path=args.kats)
    args.output_json.parent.mkdir(parents=True, exist_ok=True)
    args.output_json.write_text(json.dumps(report.to_dict(), indent=2) + "\n", encoding="utf-8")
    if args.output_md is not None:
        args.output_md.parent.mkdir(parents=True, exist_ok=True)
        args.output_md.write_text(render_pqc_markdown(report), encoding="utf-8")
    print(
        f"PQC benchmarks: {len(report.results)} esquemas, "
        f"KATs {sum(1 for k in report.kats if k.passed)}/{len(report.kats)}, "
        f"all_passed={report.all_passed}"
    )
    return 0 if report.all_passed else 1


if __name__ == "__main__":
    sys.exit(main())
