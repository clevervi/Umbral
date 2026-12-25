"""Techo de qubits por método y motor (#13, R03): combinaciones, circuitos y búsqueda.

Para cada combinación se mide el **uso actual** de UMBRAL (``exact`` y ``shots``, a través de los
adaptadores) y el **límite del método** (``native``: una amplitud o unas muestras pedidas
directamente a la biblioteca). El diseño está en
``docs/superpowers/specs/2026-12-25-engine-limits-design.md``.

Este módulo no ejecuta motores: :func:`find_limit` recibe la función que prueba cada tamaño.
"""

from __future__ import annotations

import math
import random
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass
from typing import Final, Literal

from umbral.core.contracts import Method, Precision
from umbral.core.seeding import derive_seed
from umbral.engines.ir import Circuit, CircuitBuilder

__all__ = [
    "CAUSES",
    "COMBOS",
    "DENSE_START",
    "FAMILIES",
    "MAX_N",
    "NATIVE_SAMPLES",
    "REPS",
    "SHOTS",
    "Cause",
    "Combo",
    "Family",
    "LimitResult",
    "LimitStatus",
    "Output",
    "ProbeResult",
    "applies",
    "build_circuit",
    "combo_from_key",
    "find_limit",
    "is_scalable",
    "mentions_memory",
]

Output = Literal["exact", "shots", "native"]
Family = Literal["ghz", "qft", "layers8", "layersn"]
Cause = Literal["ok", "code_cap", "estimate", "memory", "timeout", "engine_error"]
LimitStatus = Literal["threshold", "no_limit", "none_ok", "not_measured"]

FAMILIES: Final[tuple[Family, ...]] = ("ghz", "qft", "layers8", "layersn")
CAUSES: Final[tuple[Cause, ...]] = (
    "ok",
    "code_cap",
    "estimate",
    "memory",
    "timeout",
    "engine_error",
)

DENSE_START: Final = (16, 20, 22, 24)
"""Primeros tamaños cuando la memoria crece como 2ⁿ; después se sube de uno en uno."""

MAX_N: Final = 4096
"""Mayor tamaño probado: si no falla, se publica «sin límite hasta 4096»."""

REPS: Final = 3
SHOTS: Final = 1024
NATIVE_SAMPLES: Final = 100


_MEMORY_MESSAGES: Final = (
    "insufficient memory",
    "bad_alloc",
    "unable to allocate",
    "out of memory",
)


def mentions_memory(text: str) -> bool:
    """``True`` si una biblioteca dice en ``text`` que le falta memoria."""
    lowered = text.lower()
    return any(message in lowered for message in _MEMORY_MESSAGES)


@dataclass(frozen=True, slots=True)
class Combo:
    """Motor, método, precisión y salida medidos en un mismo job."""

    engine: str
    method: Method
    precision: Precision
    output: Output

    @property
    def key(self) -> str:
        return f"{self.engine}-{self.method}-{self.precision}-{self.output}"

    @property
    def sampled(self) -> bool:
        """``True`` si la salida son cuentas y no probabilidades o una amplitud."""
        return self.output == "shots" or (self.output == "native" and self.method == "stabilizer")


_ENGINES: Final[tuple[tuple[str, Method, Precision], ...]] = (
    ("aer", "statevector", "complex64"),
    ("aer", "statevector", "complex128"),
    ("qsim", "statevector", "complex64"),
    ("aer", "mps", "complex128"),
    ("tn", "mps", "complex128"),
    ("tn", "tn-contract", "complex128"),
    ("aer", "stabilizer", "complex128"),
    ("stim", "stabilizer", "complex128"),
    ("reference", "statevector", "complex128"),
)

_OUTPUTS: Final[tuple[Output, ...]] = ("exact", "shots", "native")

COMBOS: Final[tuple[Combo, ...]] = tuple(
    Combo(engine, method, precision, output)
    for engine, method, precision in _ENGINES
    for output in _OUTPUTS
    # La única salida del motor de referencia es el vector completo.
    if not (engine == "reference" and output == "native")
)


def combo_from_key(key: str) -> Combo:
    """Combinación con esa clave.

    Raises:
        ValueError: si no existe; el mensaje lista las claves válidas.
    """
    for combo in COMBOS:
        if combo.key == key:
            return combo
    valid = ", ".join(c.key for c in COMBOS)
    raise ValueError(f"combinación desconocida: {key!r}; válidas: {valid}")


def applies(combo: Combo, family: Family) -> bool:
    """La QFT no es Clifford: no aplica a los métodos de estabilizadores."""
    return not (combo.method == "stabilizer" and family == "qft")


def is_scalable(combo: Combo) -> bool:
    """``True`` si la salida no obliga a guardar 2ⁿ valores (el tamaño puede doblarse)."""
    if combo.engine == "stim" and combo.output == "shots":
        return True
    return combo.output == "native" and combo.method != "statevector"


# --------------------------------------------------------------------------------------------
# Circuitos
# --------------------------------------------------------------------------------------------

_CLIFFORD_1Q: Final = ("h", "s", "sdg", "x")


def _qft(n: int) -> Circuit:
    """QFT de libro sobre ``|1010…⟩``: desde ``|0…0⟩`` las fases controladas no actuarían."""
    b = CircuitBuilder(n, name=f"limits_qft_n{n}")
    for q in range(0, n, 2):
        b.x(q)
    for j in range(n):
        b.h(j)
        for k in range(j + 1, n):
            # ldexp y no pi / 2 ** (k - j): el entero desborda el float a partir de 2 ** 1024.
            b.cp(math.ldexp(math.pi, -(k - j)), k, j)
    for j in range(n // 2):
        b.swap(j, n - 1 - j)
    return b.build()


def _layers(n: int, depth: int, *, clifford: bool, seed: int) -> Circuit:
    """Capas 1D en ladrillo: dos puertas por qubit y ``cz`` entre vecinos alternos."""
    rng = random.Random(  # noqa: S311 - circuito de prueba reproducible, no criptografía
        derive_seed(seed, "engine_limits", "layers", n, depth, int(clifford))
    )
    b = CircuitBuilder(n, name=f"limits_layers_n{n}_d{depth}")
    for layer in range(depth):
        for q in range(n):
            if clifford:
                b.gate(rng.choice(_CLIFFORD_1Q), q)
                b.gate(rng.choice(_CLIFFORD_1Q), q)
            else:
                b.gate("ry", q, params=(rng.uniform(0.0, 2.0 * math.pi),))
                b.gate("rz", q, params=(rng.uniform(0.0, 2.0 * math.pi),))
        for q in range(layer % 2, n - 1, 2):
            b.gate("cz", q, q + 1)
    return b.build()


def build_circuit(family: Family, n: int, *, clifford: bool, seed: int = 13) -> Circuit:
    """Circuito de ``family`` con ``n`` qubits, determinista por semilla y sin medidas."""
    if family == "ghz":
        b = CircuitBuilder(n, name=f"limits_ghz_n{n}").h(0)
        for q in range(n - 1):
            b.cx(q, q + 1)
        return b.build()
    if family == "qft":
        if clifford:
            raise ValueError("la QFT no es un circuito Clifford")
        return _qft(n)
    return _layers(n, 8 if family == "layers8" else n, clifford=clifford, seed=seed)


# --------------------------------------------------------------------------------------------
# Búsqueda del límite
# --------------------------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class ProbeResult:
    """Una ejecución con ``n`` qubits. ``phase`` es la última fase alcanzada por el hijo."""

    n: int
    cause: Cause
    phase: str
    wall_s: float
    peak_rss_bytes: int
    detail: str = ""

    @property
    def ok(self) -> bool:
        return self.cause == "ok"


@dataclass(frozen=True, slots=True)
class LimitResult:
    """Resultado de una búsqueda.

    ``threshold`` solo existe con ``status="threshold"``: el mayor tamaño con todas sus
    repeticiones correctas. ``none_ok`` indica que ya falla el primer tamaño y ``not_measured``
    que se agotó el tiempo del job.
    """

    status: LimitStatus
    threshold: int | None
    first_failure: int | None
    cause: Cause | None
    probes: tuple[ProbeResult, ...]


class _BudgetExpiredError(Exception):
    """No queda tiempo de job para otra ejecución."""


class _Search:
    def __init__(
        self, probe: Callable[[int], ProbeResult], expired: Callable[[], bool], reps: int
    ) -> None:
        self._probe = probe
        self._expired = expired
        self._reps = reps
        self.probes: list[ProbeResult] = []

    def run(self, n: int) -> bool:
        if self._expired():
            raise _BudgetExpiredError
        result = self._probe(n)
        self.probes.append(result)
        return result.ok

    def at(self, n: int) -> list[ProbeResult]:
        return [p for p in self.probes if p.n == n]

    def confirm(self, n: int) -> bool:
        """Completa las repeticiones de ``n``; se detiene en el primer fallo."""
        while len(self.at(n)) < self._reps:
            if not self.run(n):
                return False
        return all(p.ok for p in self.at(n))

    def complete(self, n: int) -> Cause:
        """Completa las repeticiones de un tamaño que falla y devuelve la causa más frecuente."""
        while len(self.at(n)) < self._reps:
            self.run(n)
        causes: Counter[Cause] = Counter(p.cause for p in self.at(n) if not p.ok)
        return causes.most_common(1)[0][0]

    def largest_ok_below(self, n: int) -> int | None:
        failed = {p.n for p in self.probes if not p.ok}
        return max((p.n for p in self.probes if p.n < n and p.n not in failed), default=None)


def _climb(search: _Search, *, scalable: bool) -> tuple[int | None, int | None]:
    """Sube hasta el primer fallo: (mayor tamaño correcto, primer tamaño que falla)."""
    last_ok: int | None = None
    n = DENSE_START[0]
    while True:
        if not search.run(n):
            return last_ok, n
        last_ok = n
        if n >= MAX_N:
            return last_ok, None
        n = min(2 * n, MAX_N) if scalable else next((s for s in DENSE_START if s > n), n + 1)


def find_limit(
    probe: Callable[[int], ProbeResult],
    *,
    scalable: bool,
    expired: Callable[[], bool],
    reps: int = REPS,
) -> LimitResult:
    """Busca el mayor tamaño con ``reps`` de ``reps`` ejecuciones correctas.

    Sube hasta el primer fallo y reduce el hueco: hasta 1 qubit si la memoria crece como 2ⁿ y
    hasta el 10 % si ``scalable``. ``expired`` se consulta antes de cada ejecución; si se agota
    el tiempo no se publica ningún umbral, pero se conservan las ejecuciones hechas.
    """
    search = _Search(probe, expired, reps)
    try:
        good, bad = _climb(search, scalable=scalable)
        while good is not None:
            while bad is not None and bad - good > (max(1.0, 0.1 * good) if scalable else 1):
                middle = (good + bad) // 2
                if search.run(middle):
                    good = middle
                else:
                    bad = middle
            if search.confirm(good):
                break
            bad = good
            good = search.largest_ok_below(bad)
        cause = None if bad is None else search.complete(bad)
    except _BudgetExpiredError:
        return LimitResult("not_measured", None, None, None, tuple(search.probes))
    probes = tuple(search.probes)
    if good is None:
        return LimitResult("none_ok", None, bad, cause, probes)
    if bad is None:
        return LimitResult("no_limit", None, None, None, probes)
    return LimitResult("threshold", good, bad, cause, probes)
