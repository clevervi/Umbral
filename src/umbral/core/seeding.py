"""Semillas jerárquicas reproducibles e identificadores de ejecución (#25).

Jerarquía de derivación (METHODOLOGY §4)::

    raíz ─▶ experimento (id + huella de parámetros) ─▶ repetición i ─▶ componente (motor, datos…)

Cada nivel se obtiene con :func:`derive_seed`, que aplica BLAKE2b a la semilla padre y a una
etiqueta codificada sin ambigüedad. Es una función pura de solo stdlib (el Core no puede depender
de NumPy, UMBRAL-0004): misma semilla padre y misma etiqueta ⇒ misma semilla hija, y etiquetas
distintas dan semillas independientes salvo colisión de un hash de 64 bits (≈ 2⁻⁶⁴ por par).

Las semillas son enteros en [0, 2**64). Un motor que use NumPy puede construir
``numpy.random.SeedSequence(seed)`` a partir de su semilla de componente; uno que acepte una
semilla de 32 bits recibe :func:`to_uint32`.

El ``run_id`` identifica una ejecución, no sus entradas: es único y ordenable en el tiempo
(UUIDv7, RFC 9562) y **no** es reproducible a propósito. Lo reproducible es el árbol de semillas.
"""

from __future__ import annotations

import hashlib
import json
import os
import time
import uuid
from collections.abc import Mapping

from umbral.core.contracts import JSONValue, SeedTree

__all__ = [
    "SEED_BITS",
    "component_seed",
    "derive_seed",
    "experiment_seed",
    "new_run_id",
    "params_digest",
    "repetition_seed",
    "seed_tree",
    "to_uint32",
]

SEED_BITS = 64
_SEED_LIMIT = 1 << SEED_BITS
# Prefijo de dominio: cambiar el algoritmo exige cambiar la versión y documentarlo.
_DOMAIN = b"umbral.seed.v1"


def _check_seed(seed: int) -> None:
    if isinstance(seed, bool) or not 0 <= seed < _SEED_LIMIT:  # pyright: ignore[reportUnnecessaryIsInstance]
        raise ValueError(f"semilla fuera de [0, 2**{SEED_BITS}): {seed!r}")


def _encode_label(label: str | int) -> bytes:
    """Codificación inyectiva: tipo + longitud + contenido, para que ("ab",) ≠ ("a", "b")."""
    if isinstance(label, bool):
        raise TypeError("las etiquetas no pueden ser bool")
    if isinstance(label, int):
        if label < 0:
            raise ValueError("las etiquetas enteras deben ser >= 0")
        body = str(label).encode("ascii")
        tag = b"i"
    else:
        body = label.encode("utf-8")
        tag = b"s"
    return tag + len(body).to_bytes(8, "big") + body


def derive_seed(parent: int, *labels: str | int) -> int:
    """Semilla hija de ``parent`` para la ruta ``labels``. Pura y determinista."""
    _check_seed(parent)
    h = hashlib.blake2b(digest_size=SEED_BITS // 8, person=b"umbral-seed")
    h.update(_DOMAIN)
    h.update(parent.to_bytes(SEED_BITS // 8, "big"))
    for label in labels:
        h.update(_encode_label(label))
    return int.from_bytes(h.digest(), "big")


def params_digest(params: Mapping[str, JSONValue]) -> str:
    """Huella SHA-256 de los parámetros en JSON canónico (claves ordenadas, sin espacios).

    Dos diccionarios iguales dan la misma huella aunque el orden de inserción difiera.
    """
    text = json.dumps(
        params, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False
    )
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def experiment_seed(root: int, experiment_id: str, params: Mapping[str, JSONValue]) -> int:
    """Semilla de un experimento: depende de la raíz, del id y de los parámetros."""
    if not experiment_id:
        raise ValueError("experiment_id no puede estar vacío")
    return derive_seed(root, "experiment", experiment_id, params_digest(params))


def repetition_seed(experiment: int, index: int) -> int:
    """Semilla de la repetición ``index`` (desde 0) de un experimento."""
    return derive_seed(experiment, "repetition", index)


def component_seed(repetition: int, component: str) -> int:
    """Semilla de un componente dentro de una repetición (p. ej. ``"engine"``, ``"data"``)."""
    if not component:
        raise ValueError("component no puede estar vacío")
    return derive_seed(repetition, "component", component)


def seed_tree(
    root: int, experiment_id: str, params: Mapping[str, JSONValue], repetitions: int
) -> SeedTree:
    """Árbol de semillas de una ejecución, tal como se registra en ``Result.seeds``."""
    if repetitions < 1:
        raise ValueError("repetitions debe ser >= 1")
    exp = experiment_seed(root, experiment_id, params)
    return SeedTree(
        root=root, repetitions=tuple(repetition_seed(exp, i) for i in range(repetitions))
    )


def to_uint32(seed: int) -> int:
    """Reduce una semilla de 64 bits a 32 para motores que solo aceptan ``uint32``."""
    _check_seed(seed)
    return (seed ^ (seed >> 32)) & 0xFFFFFFFF


def new_run_id(*, unix_ms: int | None = None, random_bytes: bytes | None = None) -> str:
    """Nuevo ``run_id`` UUIDv7 (RFC 9562): 48 bits de milisegundos Unix + 74 bits aleatorios.

    Los ids generados en milisegundos distintos se ordenan cronológicamente como texto. Los
    argumentos solo existen para pruebas; en uso normal se toman del reloj y de ``os.urandom``.
    """
    ms = time.time_ns() // 1_000_000 if unix_ms is None else unix_ms
    if not 0 <= ms < 1 << 48:
        raise ValueError("unix_ms fuera de 48 bits")
    rand = os.urandom(10) if random_bytes is None else random_bytes
    if len(rand) != 10:
        raise ValueError("random_bytes debe tener 10 bytes")
    rand_int = int.from_bytes(rand, "big")
    rand_a = rand_int >> 68 & 0xFFF  # 12 bits
    rand_b = rand_int & ((1 << 62) - 1)  # 62 bits
    value = ms << 80 | 0x7 << 76 | rand_a << 64 | 0b10 << 62 | rand_b
    return str(uuid.UUID(int=value))
