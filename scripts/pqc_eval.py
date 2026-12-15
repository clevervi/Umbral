"""Evaluación empírica de bibliotecas PQC en runner (#16, R06).

Solo biblioteca estándar en el orquestador. Evalúa las candidatas PQC
(``pqcrypto``, ``cryptography``, ``liboqs-python``) en entornos ``uv`` aislados,
midiendo tiempo de instalación/compilación, tamaño en disco, cobertura real de
ML-DSA (FIPS 204) y SLH-DSA (FIPS 205), pruebas round-trip, rechazo de firmas
alteradas, vectores KAT oficiales de NIST ACVP y prueba cruzada de
interoperabilidad entre implementaciones independientes.
"""

from __future__ import annotations

import argparse
import importlib
import importlib.metadata
import json
import os
import shutil
import subprocess
import sys
import time
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import Any, Protocol, cast

HERE = Path(__file__).resolve().parent
DEFAULT_KATS_PATH = HERE.parent / "tests" / "data" / "pqc_nist_kats.json"

CANDIDATE_SPECS: dict[str, tuple[str, ...]] = {
    "pqcrypto": ("pqcrypto==1.0.0",),
    "cryptography": ("cryptography==51.0.1",),
    "liboqs-python": ("liboqs-python==0.17.0",),
}

PQCRYPTO_SIGN_MODULES: dict[str, str] = {
    "ML-DSA-44": "pqcrypto.sign.ml_dsa_44",
    "ML-DSA-65": "pqcrypto.sign.ml_dsa_65",
    "ML-DSA-87": "pqcrypto.sign.ml_dsa_87",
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

PQCRYPTO_KEM_MODULES: dict[str, str] = {
    "ML-KEM-512": "pqcrypto.kem.ml_kem_512",
    "ML-KEM-768": "pqcrypto.kem.ml_kem_768",
    "ML-KEM-1024": "pqcrypto.kem.ml_kem_1024",
}

LOG_TAIL = 4000
SAMPLE_MSG = b"umbral-pqc-roundtrip-message-v1"
SAMPLE_CTX = b"umbral-r06-ctx"


class _MLDSAPub(Protocol):
    def public_bytes_raw(self) -> bytes: ...
    def verify(self, signature: bytes, data: bytes, context: bytes | None = None) -> None: ...


class _MLDSAPubCls(Protocol):
    def from_public_bytes(self, data: bytes) -> _MLDSAPub: ...


class _MLDSAPriv(Protocol):
    def public_key(self) -> _MLDSAPub: ...
    def private_bytes_raw(self) -> bytes: ...
    def sign(self, data: bytes, context: bytes | None = None) -> bytes: ...


class _MLDSAPrivCls(Protocol):
    def generate(self) -> _MLDSAPriv: ...


def flip_byte(data: bytes) -> bytes:
    """Invierte un bit del último byte para pruebas negativas de verificación."""
    if not data:
        raise ValueError("No se puede alterar una secuencia vacía")
    buf = bytearray(data)
    buf[-1] ^= 0x01
    return bytes(buf)


def load_kat_vectors(path: Path) -> list[dict[str, object]]:
    """Carga y valida mínimamente el archivo JSON de vectores KAT de NIST ACVP."""
    raw = cast("dict[str, object]", json.loads(path.read_text(encoding="utf-8")))
    raw_vectors = raw.get("vectors")
    if not isinstance(raw_vectors, list) or not raw_vectors:
        raise ValueError(f"Sin vectores válidos en {path}")
    vectors: list[dict[str, object]] = []
    for item in cast("list[object]", raw_vectors):
        if not isinstance(item, dict):
            raise ValueError("Vector KAT no es un objeto JSON")
        vectors.append(cast("dict[str, object]", item))
    return vectors


def _dir_size(path: Path) -> int:
    total = 0
    for root, _dirs, files in os.walk(path):
        for name in files:
            fp = Path(root) / name
            if not fp.is_symlink():
                total += fp.stat().st_size
    return total


def _venv_python(venv: Path) -> Path:
    return venv / ("Scripts/python.exe" if os.name == "nt" else "bin/python")


def _run(cmd: list[str], timeout: float) -> tuple[int, str, float]:
    start = time.perf_counter()
    try:
        proc = subprocess.run(  # noqa: S603 - argumentos controlados, sin shell
            cmd, capture_output=True, text=True, timeout=timeout, check=False
        )
        out = proc.stdout + proc.stderr
        code = proc.returncode
    except subprocess.TimeoutExpired as exc:
        out = f"timeout tras {timeout} s\n{exc.stdout or ''}{exc.stderr or ''}"
        code = -1
    return code, out, time.perf_counter() - start


def _dist_metadata(pkg_name: str) -> dict[str, str]:
    try:
        meta = importlib.metadata.metadata(pkg_name)
    except importlib.metadata.PackageNotFoundError:
        return {"version": "unknown", "license": "unknown"}
    lic = meta.get("License-Expression") or meta.get("License") or "unknown"
    first_line = lic.strip().splitlines()[0] if lic.strip() else "unknown"
    return {"version": meta.get("Version", "unknown"), "license": first_line}


def _check_raises(fn: Callable[..., object], *args: object, **kwargs: object) -> bool:
    try:
        fn(*args, **kwargs)
    except Exception:
        return True
    return False


def _probe_pqcrypto(kats: list[dict[str, object]]) -> dict[str, object]:
    t0 = time.perf_counter()
    importlib.import_module("pqcrypto")
    import_s = round(time.perf_counter() - t0, 4)

    sign_results: list[dict[str, object]] = []
    for name, mod_path in PQCRYPTO_SIGN_MODULES.items():
        mod = importlib.import_module(mod_path)
        keygen = cast("Callable[[], tuple[bytes, bytes]]", mod.keygen)
        sign = cast("Callable[..., bytes]", mod.sign)
        verify = cast("Callable[..., None]", mod.verify)

        pk, sk = keygen()
        sig = sign(sk, SAMPLE_MSG, SAMPLE_CTX)
        verify(pk, SAMPLE_MSG, sig, SAMPLE_CTX)
        sign_results.append(
            {
                "parameter_set": name,
                "pk_bytes": len(pk),
                "sk_bytes": len(sk),
                "sig_bytes": len(sig),
                "roundtrip_ok": True,
                "tamper_sig_rejected": _check_raises(
                    verify, pk, SAMPLE_MSG, flip_byte(sig), SAMPLE_CTX
                ),
                "tamper_msg_rejected": _check_raises(
                    verify, pk, flip_byte(SAMPLE_MSG), sig, SAMPLE_CTX
                ),
                "tamper_ctx_rejected": _check_raises(
                    verify, pk, SAMPLE_MSG, sig, flip_byte(SAMPLE_CTX)
                ),
            }
        )

    kem_ok = _probe_pqcrypto_kems()
    kat_results = _run_pqcrypto_kats(kats)
    all_ok = (
        all(
            bool(r["roundtrip_ok"])
            and bool(r["tamper_sig_rejected"])
            and bool(r["tamper_msg_rejected"])
            and bool(r["tamper_ctx_rejected"])
            for r in sign_results
        )
        and all(bool(k["passed"]) for k in kat_results)
        and len(kem_ok) == len(PQCRYPTO_KEM_MODULES)
    )
    ml_sets = [
        str(s["parameter_set"])
        for s in sign_results
        if str(s["parameter_set"]).startswith("ML-DSA")
    ]
    slh_sets = [
        str(s["parameter_set"])
        for s in sign_results
        if str(s["parameter_set"]).startswith("SLH-DSA")
    ]
    return {
        "status": "ok" if all_ok else "fail",
        "metadata": _dist_metadata("pqcrypto"),
        "import_s": import_s,
        "ml_dsa_sets": ml_sets,
        "slh_dsa_sets": slh_sets,
        "ml_kem_sets": kem_ok,
        "ecdsa_secp256k1_supported": False,
        "signatures": sign_results,
        "kats": kat_results,
    }


def _probe_pqcrypto_kems() -> list[str]:
    kem_ok: list[str] = []
    for name, mod_path in PQCRYPTO_KEM_MODULES.items():
        mod = importlib.import_module(mod_path)
        pk, sk = cast("tuple[bytes, bytes]", mod.keygen())
        ct, ss1 = cast("tuple[bytes, bytes]", mod.encaps(pk))
        ss2 = cast("bytes", mod.decaps(sk, ct))
        if ss1 == ss2:
            kem_ok.append(name)
    return kem_ok


def _run_pqcrypto_kats(kats: list[dict[str, object]]) -> list[dict[str, object]]:
    kat_results: list[dict[str, object]] = []
    for vec in kats:
        ps = str(vec["parameter_set"])
        mod = importlib.import_module(PQCRYPTO_SIGN_MODULES[ps])
        verify = cast("Callable[..., None]", mod.verify)
        pk = bytes.fromhex(str(vec["pk_hex"]))
        msg = bytes.fromhex(str(vec["message_hex"]))
        ctx = bytes.fromhex(str(vec["context_hex"]))
        sig = bytes.fromhex(str(vec["signature_hex"]))
        expected = bool(vec["expected_valid"])
        actual = not _check_raises(verify, pk, msg, sig, ctx)
        kat_results.append(
            {
                "parameter_set": ps,
                "tc_id": vec["tc_id"],
                "expected_valid": expected,
                "actual_valid": actual,
                "passed": actual == expected,
            }
        )
    return kat_results


def _cryptography_mldsa_classes(mldsa_mod: Any) -> dict[str, tuple[_MLDSAPrivCls, _MLDSAPubCls]]:
    return {
        "ML-DSA-44": (
            cast("_MLDSAPrivCls", mldsa_mod.MLDSA44PrivateKey),
            cast("_MLDSAPubCls", mldsa_mod.MLDSA44PublicKey),
        ),
        "ML-DSA-65": (
            cast("_MLDSAPrivCls", mldsa_mod.MLDSA65PrivateKey),
            cast("_MLDSAPubCls", mldsa_mod.MLDSA65PublicKey),
        ),
        "ML-DSA-87": (
            cast("_MLDSAPrivCls", mldsa_mod.MLDSA87PrivateKey),
            cast("_MLDSAPubCls", mldsa_mod.MLDSA87PublicKey),
        ),
    }


def _probe_cryptography(kats: list[dict[str, object]]) -> dict[str, object]:
    t0 = time.perf_counter()
    mldsa = importlib.import_module("cryptography.hazmat.primitives.asymmetric.mldsa")
    ec = importlib.import_module("cryptography.hazmat.primitives.asymmetric.ec")
    hashes = importlib.import_module("cryptography.hazmat.primitives.hashes")
    import_s = round(time.perf_counter() - t0, 4)

    asym_pkg = importlib.import_module("cryptography.hazmat.primitives.asymmetric")
    slh_present = any("slh" in n.lower() or "sphincs" in n.lower() for n in dir(asym_pkg))
    classes = _cryptography_mldsa_classes(mldsa)

    sign_results: list[dict[str, object]] = []
    for name, (priv_cls, _pub_cls) in classes.items():
        sk = priv_cls.generate()
        pk = sk.public_key()
        sig = sk.sign(SAMPLE_MSG, context=SAMPLE_CTX)
        pk.verify(sig, SAMPLE_MSG, context=SAMPLE_CTX)
        sign_results.append(
            {
                "parameter_set": name,
                "pk_bytes": len(pk.public_bytes_raw()),
                "sk_seed_bytes": len(sk.private_bytes_raw()),
                "sig_bytes": len(sig),
                "roundtrip_ok": True,
                "tamper_sig_rejected": _check_raises(
                    pk.verify, flip_byte(sig), SAMPLE_MSG, context=SAMPLE_CTX
                ),
                "tamper_msg_rejected": _check_raises(
                    pk.verify, sig, flip_byte(SAMPLE_MSG), context=SAMPLE_CTX
                ),
                "tamper_ctx_rejected": _check_raises(
                    pk.verify, sig, SAMPLE_MSG, context=flip_byte(SAMPLE_CTX)
                ),
            }
        )

    ec_sk = ec.generate_private_key(ec.SECP256K1())
    ec_sig = cast("bytes", ec_sk.sign(SAMPLE_MSG, ec.ECDSA(hashes.SHA256())))
    ec_pub = ec_sk.public_key()
    ec_pub.verify(ec_sig, SAMPLE_MSG, ec.ECDSA(hashes.SHA256()))
    ec_ok = _check_raises(ec_pub.verify, flip_byte(ec_sig), SAMPLE_MSG, ec.ECDSA(hashes.SHA256()))

    kat_results = _run_cryptography_kats(kats, classes)
    applicable_kats = [k for k in kat_results if k["passed"] is not None]
    all_ok = (
        ec_ok
        and all(
            bool(r["roundtrip_ok"])
            and bool(r["tamper_sig_rejected"])
            and bool(r["tamper_msg_rejected"])
            and bool(r["tamper_ctx_rejected"])
            for r in sign_results
        )
        and all(bool(k["passed"]) for k in applicable_kats)
    )
    return {
        "status": "ok" if all_ok else "fail",
        "metadata": _dist_metadata("cryptography"),
        "import_s": import_s,
        "ml_dsa_sets": list(classes.keys()),
        "slh_dsa_sets": [] if not slh_present else ["detected"],
        "ml_kem_sets": ["ML-KEM-512", "ML-KEM-768", "ML-KEM-1024"],
        "ecdsa_secp256k1_supported": ec_ok,
        "signatures": sign_results,
        "kats": kat_results,
    }


def _run_cryptography_kats(
    kats: list[dict[str, object]],
    classes: Mapping[str, tuple[_MLDSAPrivCls, _MLDSAPubCls]],
) -> list[dict[str, object]]:
    kat_results: list[dict[str, object]] = []
    for vec in kats:
        ps = str(vec["parameter_set"])
        if ps not in classes:
            kat_results.append(
                {
                    "parameter_set": ps,
                    "tc_id": vec["tc_id"],
                    "expected_valid": bool(vec["expected_valid"]),
                    "actual_valid": None,
                    "passed": None,
                    "note": "unsupported_algorithm",
                }
            )
            continue
        _priv_cls, pub_cls = classes[ps]
        pk = pub_cls.from_public_bytes(bytes.fromhex(str(vec["pk_hex"])))
        msg = bytes.fromhex(str(vec["message_hex"]))
        ctx = bytes.fromhex(str(vec["context_hex"]))
        sig = bytes.fromhex(str(vec["signature_hex"]))
        expected = bool(vec["expected_valid"])
        actual = not _check_raises(pk.verify, sig, msg, context=ctx)
        kat_results.append(
            {
                "parameter_set": ps,
                "tc_id": vec["tc_id"],
                "expected_valid": expected,
                "actual_valid": actual,
                "passed": actual == expected,
            }
        )
    return kat_results


def _match_oqs_name(nist_name: str, enabled: tuple[str, ...]) -> str | None:
    if nist_name in enabled:
        return nist_name
    norm_target = nist_name.upper().replace("-", "_")
    pure_target = norm_target.replace("SLH_DSA_", "SLH_DSA_PURE_")
    for cand in enabled:
        cand_norm = cand.upper().replace("-", "_")
        if cand_norm in (norm_target, pure_target):
            return cand
    return None


def _probe_liboqs(kats: list[dict[str, object]]) -> dict[str, object]:
    t0 = time.perf_counter()
    oqs = importlib.import_module("oqs")
    import_and_build_s = round(time.perf_counter() - t0, 4)

    enabled = cast("tuple[str, ...]", tuple(oqs.get_enabled_sig_mechanisms()))
    ml_dsa_enabled = [m for m in enabled if m.startswith("ML-DSA-")]
    slh_dsa_enabled = [
        m
        for m in enabled
        if m.upper().startswith(("SLH_DSA_PURE_", "SLH-DSA-PURE-", "SLH-DSA-SHA"))
    ]

    sign_results: list[dict[str, object]] = []
    for alg in [*ml_dsa_enabled, *slh_dsa_enabled]:
        with oqs.Signature(alg) as signer:
            pk = cast("bytes", signer.generate_keypair())
            sig = cast("bytes", signer.sign(SAMPLE_MSG))
            rt_ok = bool(signer.verify(SAMPLE_MSG, sig, pk))
            sig_rej = not bool(signer.verify(SAMPLE_MSG, flip_byte(sig), pk))
            msg_rej = not bool(signer.verify(flip_byte(SAMPLE_MSG), sig, pk))
            details = cast("dict[str, object]", signer.details)
            sign_results.append(
                {
                    "parameter_set": alg,
                    "pk_bytes": len(pk),
                    "sk_bytes": details.get("length_secret_key"),
                    "sig_bytes": len(sig),
                    "supports_ctx_str": bool(details.get("sig_with_ctx_support", False)),
                    "roundtrip_ok": rt_ok,
                    "tamper_sig_rejected": sig_rej,
                    "tamper_msg_rejected": msg_rej,
                }
            )

    kat_results = _run_liboqs_kats(oqs, enabled, kats)
    applicable = [k for k in kat_results if k["passed"] is not None]
    all_ok = (
        bool(ml_dsa_enabled)
        and bool(slh_dsa_enabled)
        and all(
            bool(r["roundtrip_ok"])
            and bool(r["tamper_sig_rejected"])
            and bool(r["tamper_msg_rejected"])
            for r in sign_results
        )
        and all(bool(k["passed"]) for k in applicable)
    )
    kems = [
        m
        for m in cast("tuple[str, ...]", tuple(oqs.get_enabled_kem_mechanisms()))
        if m.startswith("ML-KEM-")
    ]
    return {
        "status": "ok" if all_ok else "fail",
        "metadata": _dist_metadata("liboqs-python"),
        "liboqs_version": str(oqs.oqs_version()),
        "import_s": import_and_build_s,
        "ml_dsa_sets": ml_dsa_enabled,
        "slh_dsa_sets": slh_dsa_enabled,
        "ml_kem_sets": kems,
        "ecdsa_secp256k1_supported": False,
        "signatures": sign_results,
        "kats": kat_results,
    }


def _run_liboqs_kats(
    oqs: Any, enabled: tuple[str, ...], kats: list[dict[str, object]]
) -> list[dict[str, object]]:
    kat_results: list[dict[str, object]] = []
    for vec in kats:
        ps = str(vec["parameter_set"])
        alg = _match_oqs_name(ps, enabled)
        if alg is None:
            kat_results.append(
                {
                    "parameter_set": ps,
                    "tc_id": vec["tc_id"],
                    "expected_valid": bool(vec["expected_valid"]),
                    "actual_valid": None,
                    "passed": None,
                    "note": "algorithm_not_enabled",
                }
            )
            continue
        pk = bytes.fromhex(str(vec["pk_hex"]))
        msg = bytes.fromhex(str(vec["message_hex"]))
        ctx = bytes.fromhex(str(vec["context_hex"]))
        sig = bytes.fromhex(str(vec["signature_hex"]))
        expected = bool(vec["expected_valid"])
        with oqs.Signature(alg) as verifier:
            actual = bool(verifier.verify_with_ctx_str(msg, sig, ctx, pk))
        kat_results.append(
            {
                "parameter_set": ps,
                "oqs_mechanism": alg,
                "tc_id": vec["tc_id"],
                "expected_valid": expected,
                "actual_valid": actual,
                "passed": actual == expected,
            }
        )
    return kat_results


def probe_candidate(candidate: str, kats_path: Path) -> dict[str, object]:
    """Ejecuta el sondeo dentro del entorno de la biblioteca candidata."""
    kats = load_kat_vectors(kats_path)
    if candidate == "pqcrypto":
        return _probe_pqcrypto(kats)
    if candidate == "cryptography":
        return _probe_cryptography(kats)
    if candidate == "liboqs-python":
        return _probe_liboqs(kats)
    raise ValueError(f"Candidata desconocida: {candidate}")


def probe_interop() -> dict[str, object]:
    """Verifica interoperabilidad cruzada ML-DSA entre pqcrypto y cryptography."""
    mldsa = importlib.import_module("cryptography.hazmat.primitives.asymmetric.mldsa")
    classes = _cryptography_mldsa_classes(mldsa)
    checks: list[dict[str, object]] = []
    for name in ("ML-DSA-44", "ML-DSA-65", "ML-DSA-87"):
        mod = importlib.import_module(PQCRYPTO_SIGN_MODULES[name])
        keygen = cast("Callable[[], tuple[bytes, bytes]]", mod.keygen)
        sign = cast("Callable[..., bytes]", mod.sign)
        verify = cast("Callable[..., None]", mod.verify)
        priv_cls, pub_cls = classes[name]

        for ctx in (b"", SAMPLE_CTX):
            pk1, sk1 = keygen()
            sig1 = sign(sk1, SAMPLE_MSG, ctx)
            c_pub = pub_cls.from_public_bytes(pk1)
            c_pub.verify(sig1, SAMPLE_MSG, context=ctx)
            dir1_rej = _check_raises(c_pub.verify, flip_byte(sig1), SAMPLE_MSG, context=ctx)

            c_sk = priv_cls.generate()
            pk2 = c_sk.public_key().public_bytes_raw()
            sig2 = c_sk.sign(SAMPLE_MSG, context=ctx)
            verify(pk2, SAMPLE_MSG, sig2, ctx)
            dir2_rej = _check_raises(verify, pk2, SAMPLE_MSG, flip_byte(sig2), ctx)

            checks.append(
                {
                    "parameter_set": name,
                    "context_len": len(ctx),
                    "pqcrypto_to_cryptography_ok": dir1_rej,
                    "cryptography_to_pqcrypto_ok": dir2_rej,
                }
            )
    ok = all(
        bool(c["pqcrypto_to_cryptography_ok"]) and bool(c["cryptography_to_pqcrypto_ok"])
        for c in checks
    )
    return {
        "status": "ok" if ok else "fail",
        "pqcrypto": _dist_metadata("pqcrypto"),
        "cryptography": _dist_metadata("cryptography"),
        "checks": checks,
    }


def run_cell(
    candidate: str, python: str, outdir: Path, kats_path: Path, timeout: float = 900.0
) -> dict[str, object]:
    """Crea un venv aislado con ``uv``, instala la candidata y ejecuta el sondeo."""
    uv = shutil.which("uv")
    if uv is None:
        raise SystemExit("uv no está en PATH")
    outdir.mkdir(parents=True, exist_ok=True)
    venv = outdir / f".venv-{candidate}-{python}"
    shutil.rmtree(venv, ignore_errors=True)
    result: dict[str, object] = {
        "candidate": candidate,
        "python_requested": python,
        "specs": list(CANDIDATE_SPECS[candidate]),
        "status": "fail",
        "stage": "venv",
    }

    code, log, _ = _run(
        [uv, "venv", "--no-config", "--quiet", "--python", python, str(venv)], timeout
    )
    if code != 0:
        result["log_tail"] = log[-LOG_TAIL:]
        return result

    py = _venv_python(venv)
    code, install_log, install_s = _run(
        [uv, "pip", "install", "--python", str(py), "--no-cache", *CANDIDATE_SPECS[candidate]],
        timeout,
    )
    (outdir / f"install-{candidate}-{python}.log").write_text(install_log, encoding="utf-8")
    result["install_s"] = round(install_s, 3)
    if code != 0:
        result["stage"] = "install"
        result["log_tail"] = install_log[-LOG_TAIL:]
        return result

    result["venv_bytes_after_install"] = _dir_size(venv)
    probe_json = outdir / f"probe-{candidate}-{python}.json"
    code, probe_log, probe_s = _run(
        [
            str(py),
            str(HERE / "pqc_eval.py"),
            "probe",
            candidate,
            "--kats",
            str(kats_path),
            "--output",
            str(probe_json),
        ],
        timeout,
    )
    (outdir / f"probe-{candidate}-{python}.log").write_text(probe_log, encoding="utf-8")
    result["probe_wall_s"] = round(probe_s, 3)
    if probe_json.is_file():
        probe_data = cast("dict[str, object]", json.loads(probe_json.read_text(encoding="utf-8")))
        result["probe"] = probe_data
        result["status"] = probe_data.get("status", "fail")
    if code != 0 or not probe_json.is_file():
        result["stage"] = "probe"
        result["log_tail"] = probe_log[-LOG_TAIL:]
        shutil.rmtree(venv, ignore_errors=True)
        return result

    result["stage"] = "done"
    shutil.rmtree(venv, ignore_errors=True)
    return result


def probe_selected(kats_path: Path) -> dict[str, object]:
    """Verifica el stack elegido por UMBRAL-0016: cryptography (FIPS 204) + pqcrypto (FIPS 205)."""
    kats = load_kat_vectors(kats_path)
    fips204_kats = [v for v in kats if str(v["standard"]) == "FIPS 204"]
    fips205_kats = [v for v in kats if str(v["standard"]) == "FIPS 205"]

    crypto_res = _probe_cryptography(fips204_kats)
    slh_sigs: list[dict[str, object]] = []
    for name, mod_path in PQCRYPTO_SIGN_MODULES.items():
        if not name.startswith("SLH-DSA"):
            continue
        mod = importlib.import_module(mod_path)
        keygen = cast("Callable[[], tuple[bytes, bytes]]", mod.keygen)
        sign = cast("Callable[..., bytes]", mod.sign)
        verify = cast("Callable[..., None]", mod.verify)
        pk, sk = keygen()
        sig = sign(sk, SAMPLE_MSG, SAMPLE_CTX)
        verify(pk, SAMPLE_MSG, sig, SAMPLE_CTX)
        slh_sigs.append(
            {
                "parameter_set": name,
                "pk_bytes": len(pk),
                "sk_bytes": len(sk),
                "sig_bytes": len(sig),
                "roundtrip_ok": True,
                "tamper_sig_rejected": _check_raises(
                    verify, pk, SAMPLE_MSG, flip_byte(sig), SAMPLE_CTX
                ),
                "tamper_msg_rejected": _check_raises(
                    verify, pk, flip_byte(SAMPLE_MSG), sig, SAMPLE_CTX
                ),
                "tamper_ctx_rejected": _check_raises(
                    verify, pk, SAMPLE_MSG, sig, flip_byte(SAMPLE_CTX)
                ),
            }
        )
    slh_kats = _run_pqcrypto_kats(fips205_kats)
    interop_res = probe_interop()

    slh_ok = all(
        bool(r["roundtrip_ok"])
        and bool(r["tamper_sig_rejected"])
        and bool(r["tamper_msg_rejected"])
        and bool(r["tamper_ctx_rejected"])
        for r in slh_sigs
    ) and all(bool(k["passed"]) for k in slh_kats)
    all_ok = crypto_res["status"] == "ok" and slh_ok and interop_res["status"] == "ok"
    return {
        "status": "ok" if all_ok else "fail",
        "cryptography": crypto_res,
        "pqcrypto_slh_dsa": {
            "status": "ok" if slh_ok else "fail",
            "metadata": _dist_metadata("pqcrypto"),
            "slh_dsa_sets": [str(s["parameter_set"]) for s in slh_sigs],
            "signatures": slh_sigs,
            "kats": slh_kats,
        },
        "interop": interop_res,
    }


def run_selected_cell(
    python: str, outdir: Path, kats_path: Path, timeout: float = 300.0
) -> dict[str, object]:
    """Instala el stack seleccionado (cryptography + pqcrypto) y verifica 10/10 KATs + interop."""
    uv = shutil.which("uv")
    if uv is None:
        raise SystemExit("uv no está en PATH")
    outdir.mkdir(parents=True, exist_ok=True)
    venv = outdir / f".venv-selected-{python}"
    shutil.rmtree(venv, ignore_errors=True)
    result: dict[str, object] = {"python_requested": python, "status": "fail", "stage": "venv"}

    code, log, _ = _run(
        [uv, "venv", "--no-config", "--quiet", "--python", python, str(venv)], timeout
    )
    if code != 0:
        result["log_tail"] = log[-LOG_TAIL:]
        return result

    py = _venv_python(venv)
    specs = [*CANDIDATE_SPECS["cryptography"], *CANDIDATE_SPECS["pqcrypto"]]
    code, install_log, install_s = _run(
        [uv, "pip", "install", "--python", str(py), "--no-cache", *specs], timeout
    )
    result["install_s"] = round(install_s, 3)
    if code != 0:
        result["stage"] = "install"
        result["log_tail"] = install_log[-LOG_TAIL:]
        return result

    result["venv_bytes_after_install"] = _dir_size(venv)
    out_json = outdir / f"selected-probe-{python}.json"
    code, probe_log, probe_s = _run(
        [
            str(py),
            str(HERE / "pqc_eval.py"),
            "selected-probe",
            "--kats",
            str(kats_path),
            "--output",
            str(out_json),
        ],
        timeout,
    )
    result["probe_wall_s"] = round(probe_s, 3)
    if out_json.is_file():
        data = cast("dict[str, object]", json.loads(out_json.read_text(encoding="utf-8")))
        result["selected"] = data
        result["status"] = data.get("status", "fail")
    if code != 0 or not out_json.is_file():
        result["stage"] = "probe"
        result["log_tail"] = probe_log[-LOG_TAIL:]
        shutil.rmtree(venv, ignore_errors=True)
        return result

    result["stage"] = "done"
    shutil.rmtree(venv, ignore_errors=True)
    return result


def run_interop_cell(python: str, outdir: Path, timeout: float = 300.0) -> dict[str, object]:
    """Instala pqcrypto + cryptography en un venv aislado y corre la prueba cruzada."""
    uv = shutil.which("uv")
    if uv is None:
        raise SystemExit("uv no está en PATH")
    outdir.mkdir(parents=True, exist_ok=True)
    venv = outdir / f".venv-interop-{python}"
    shutil.rmtree(venv, ignore_errors=True)
    result: dict[str, object] = {"python_requested": python, "status": "fail", "stage": "venv"}

    code, log, _ = _run(
        [uv, "venv", "--no-config", "--quiet", "--python", python, str(venv)], timeout
    )
    if code != 0:
        result["log_tail"] = log[-LOG_TAIL:]
        return result

    py = _venv_python(venv)
    specs = [*CANDIDATE_SPECS["pqcrypto"], *CANDIDATE_SPECS["cryptography"]]
    code, install_log, install_s = _run(
        [uv, "pip", "install", "--python", str(py), "--no-cache", *specs], timeout
    )
    result["install_s"] = round(install_s, 3)
    if code != 0:
        result["stage"] = "install"
        result["log_tail"] = install_log[-LOG_TAIL:]
        return result

    out_json = outdir / f"interop-probe-{python}.json"
    code, probe_log, _ = _run(
        [str(py), str(HERE / "pqc_eval.py"), "interop-probe", "--output", str(out_json)],
        timeout,
    )
    if code != 0 or not out_json.is_file():
        result["stage"] = "probe"
        result["log_tail"] = probe_log[-LOG_TAIL:]
        return result

    data = cast("dict[str, object]", json.loads(out_json.read_text(encoding="utf-8")))
    result["interop"] = data
    result["status"] = data.get("status", "fail")
    result["stage"] = "done"
    shutil.rmtree(venv, ignore_errors=True)
    return result


def render_markdown_summary(
    cells: Sequence[Mapping[str, object]], interops: Sequence[Mapping[str, object]]
) -> str:
    """Construye una tabla Markdown compacta con resultados de celdas e interoperabilidad."""
    lines = [
        "## Evaluación empírica de bibliotecas PQC (#16)",
        "",
        "| Candidata | Python | Estado | Install (s) | Import/build (s) "
        "| Venv (MiB) | ML-DSA | SLH-DSA | KATs |",
        "|---|---|---|---|---|---|---|---|---|",
    ]
    ordered = sorted(
        cells, key=lambda x: (str(x.get("candidate")), str(x.get("python_requested")))
    )
    for c in ordered:
        probe = cast("Mapping[str, object]", c.get("probe") or {})
        ml = cast("list[object]", probe.get("ml_dsa_sets") or [])
        slh = cast("list[object]", probe.get("slh_dsa_sets") or [])
        kats = cast("list[Mapping[str, object]]", probe.get("kats") or [])
        kat_ok = sum(1 for k in kats if k.get("passed") is True)
        kat_app = sum(1 for k in kats if k.get("passed") is not None)
        venv_b = c.get("venv_bytes_after_install")
        venv_mib = f"{int(venv_b) / (1024 * 1024):.1f}" if isinstance(venv_b, int) else "—"
        lines.append(
            f"| `{c.get('candidate')}` | {c.get('python_requested')} | {c.get('status')} | "
            f"{c.get('install_s', '—')} | {probe.get('import_s', '—')} | {venv_mib} | "
            f"{len(ml)} | {len(slh)} | {kat_ok}/{kat_app} |"
        )
    if interops:
        lines.extend(
            ["", "### Interoperabilidad cruzada ML-DSA (`pqcrypto` ↔ `cryptography`)", ""]
        )
        for it in sorted(interops, key=lambda x: str(x.get("python_requested"))):
            lines.append(
                f"- Python {it.get('python_requested')}: **{it.get('status')}** "
                f"(install {it.get('install_s', '—')} s)"
            )
    lines.append("")
    return "\n".join(lines)


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Evaluación empírica de bibliotecas PQC (#16)")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_cell = sub.add_parser("cell")
    p_cell.add_argument("candidate", choices=sorted(CANDIDATE_SPECS))
    p_cell.add_argument("python")
    p_cell.add_argument("--outdir", type=Path, required=True)
    p_cell.add_argument("--kats", type=Path, default=DEFAULT_KATS_PATH)

    p_probe = sub.add_parser("probe")
    p_probe.add_argument("candidate", choices=sorted(CANDIDATE_SPECS))
    p_probe.add_argument("--kats", type=Path, default=DEFAULT_KATS_PATH)
    p_probe.add_argument("--output", type=Path, required=True)

    p_interop = sub.add_parser("interop")
    p_interop.add_argument("python")
    p_interop.add_argument("--outdir", type=Path, required=True)

    p_ip = sub.add_parser("interop-probe")
    p_ip.add_argument("--output", type=Path, required=True)

    p_sel = sub.add_parser("selected")
    p_sel.add_argument("python")
    p_sel.add_argument("--outdir", type=Path, required=True)
    p_sel.add_argument("--kats", type=Path, default=DEFAULT_KATS_PATH)

    p_sp = sub.add_parser("selected-probe")
    p_sp.add_argument("--kats", type=Path, default=DEFAULT_KATS_PATH)
    p_sp.add_argument("--output", type=Path, required=True)

    p_rep = sub.add_parser("report")
    p_rep.add_argument("results_dir", type=Path)
    p_rep.add_argument("--output", type=Path, required=True)
    return parser


def _write_json(path: Path, payload: Mapping[str, object]) -> int:
    path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    return 0 if payload.get("status") == "ok" else 1


def main(argv: list[str] | None = None) -> int:
    args = _build_parser().parse_args(argv)
    if args.cmd == "report":
        cells = [
            cast("dict[str, object]", json.loads(p.read_text(encoding="utf-8")))
            for p in sorted(args.results_dir.rglob("cell-*.json"))
        ]
        interops = [
            cast("dict[str, object]", json.loads(p.read_text(encoding="utf-8")))
            for p in sorted(args.results_dir.rglob("interop-*.json"))
            if not p.name.startswith("interop-probe-")
        ]
        args.output.write_text(render_markdown_summary(cells, interops), encoding="utf-8")
        return 0

    if args.cmd == "cell":
        res = run_cell(args.candidate, args.python, args.outdir, args.kats)
        out = args.outdir / f"cell-{args.candidate}-{args.python}.json"
        print(f"{args.candidate}/{args.python}: {res['status']} ({res['stage']})")
        probe = res.get("probe")
        if probe is not None and res["status"] != "ok":
            print(json.dumps(probe, indent=2), file=sys.stderr)
    elif args.cmd == "probe":
        res, out = probe_candidate(args.candidate, args.kats), args.output
    elif args.cmd == "interop":
        res = run_interop_cell(args.python, args.outdir)
        out = args.outdir / f"interop-{args.python}.json"
        print(f"interop/{args.python}: {res['status']} ({res['stage']})")
    elif args.cmd == "interop-probe":
        res, out = probe_interop(), args.output
    elif args.cmd == "selected":
        res = run_selected_cell(args.python, args.outdir, args.kats)
        out = args.outdir / f"selected-{args.python}.json"
        print(f"selected/{args.python}: {res['status']} ({res['stage']})")
    else:
        res, out = probe_selected(args.kats), args.output
    return _write_json(out, res)


if __name__ == "__main__":
    sys.exit(main())
