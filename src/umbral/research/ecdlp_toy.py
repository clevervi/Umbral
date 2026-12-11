"""Experimento ``ecdlp_toy.v1``: logaritmo discreto en curvas elípticas de juguete (#41).

Pregunta: dada una curva sintética E: y² = x³ + a·x + b sobre F_p, un punto P de orden r y
Q = k·P, ¿con qué probabilidad devuelve una medida del algoritmo de Shor el escalar k, y coincide
la tasa observada con la teórica? Es el paso 5 de la progresión: el mismo esquema que el
logaritmo discreto en (Z/pZ)* (:mod:`umbral.research.dlp`, #90), con la ley de grupo de una curva
en lugar de la multiplicación modular.

**Solo curvas de juguete** (UMBRAL-0008): p ≤ 2¹⁶ para la parte clásica y p ≤ 61 para los
circuitos. Nada aquí opera con claves, direcciones ni curvas reales como secp256k1, y resolver
estas instancias no dice nada sobre el problema de 256 bits.

Partes del módulo:

- **Curvas y ley de grupo**: :class:`EllipticCurve` en forma de Weierstrass corta con p ≥ 5,
  puntos afines ``(x, y)`` y el punto del infinito ``None``. Cuenta los puntos con el símbolo de
  Legendre en O(p) y calcula el orden de un punto factorizando #E.
- **Baselines clásicos**: fuerza bruta (O(r) sumas), paso de bebé, paso de gigante (O(√r)) y
  rho de Pollard con el paseo de tres conjuntos de Pollard (1978) y detección de ciclos de
  Floyd (O(√r) esperado, memoria constante). Los tres deben coincidir en cada instancia.
- **Circuito de Shor**: dos registros de exponente de t qubits y un registro de punto de 2n
  qubits (n = bits de p) que empieza en el infinito. El qubit j del registro a controla la suma
  de 2ʲ·P y el qubit t + j del registro b la de 2ʲ·Q; tras la QFT inversa de cada registro se
  miden los dos. Son 2t + 2n qubits, o 2t + ⌈log₂ #E⌉ con etiquetas (abajo).

**Construcción por tabla, no aritmética.** Cada suma controlada R ↦ R + A es la permutación de
la ley de grupo sobre *todos* los puntos de E(F_p), sintetizada como producto de transposiciones
de estados base (cada una, un ``mcx`` conjugado por ``cx`` y ``x``). Vale para cualquier punto del
registro, deja fijas las codificaciones que no son puntos y no usa k: solo entran la curva y los
puntos públicos 2ʲ·P y 2ʲ·Q. Pero la tabla recorre los #E ≈ p puntos, así que la síntesis cuesta
O(p) operaciones clásicas y el circuito O(p·t) puertas, exponencial en n. Sirve para simular y
medir instancias diminutas; la aritmética escalable (inversión modular reversible, Roetteler,
Naehrig, Svore y Lauter, ASIACRYPT 2017, arXiv:1706.06752) solo se estima con sus fórmulas
publicadas en :func:`arithmetic_estimate`.

Dos codificaciones del registro de punto (:data:`ENCODINGS`):

- ``coordinates`` (por defecto): el bit i del entero ``x + 2ⁿ·y`` va en el qubit i del
  registro, y el infinito es ``(0, 0)``, que no está en la curva porque se exige b ≠ 0.
- ``labels`` (#91): cada punto se codifica por su posición en :meth:`EllipticCurve.points`
  (el infinito es 0 y los afines siguen ordenados por (x, y)), en ⌈log₂ #E⌉ qubits. Es una
  etiqueta pública, fijada por las coordenadas y no por k: el orden de los múltiplos k·P en
  ella no es el de k. Es la **versión mínima ejecutable** en una QPU, no una mejora: la suma
  sigue siendo una tabla de la ley de grupo sobre todos los puntos, ahora sobre etiquetas, y
  la tabla ya enumera la curva entera, cosa que resuelve cualquier instancia por fuerza bruta.
  Solo acorta el circuito: con p = 5 y t = 2 pasa de 10 qubits a 6.

La distribución teórica y el posprocesado son los del logaritmo discreto
(:func:`umbral.research.dlp.logarithm_distribution` y
:func:`umbral.research.dlp.candidate_logarithm`): solo dependen de r, k y t. El candidato k̂ se
acepta solo si k̂·P = Q.
"""

from __future__ import annotations

import math
import tomllib
from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import Final, Literal, cast

from umbral.core.contracts import EngineOutput, JSONValue, Params, Verdict
from umbral.core.seeding import derive_seed
from umbral.engines.ir import Circuit, CircuitBuilder, Operation
from umbral.research.arithmetic import factorize, is_prime, mod_inverse, sqrt_mod
from umbral.research.dlp import candidate_logarithm, logarithm_distribution
from umbral.research.phase_estimation import inverse_operations, qft_operations
from umbral.research.shor import DEFAULT_CONFIDENCE, SuccessTest, acceptance_region

__all__ = [
    "CONSTRUCTION",
    "DEFAULT_CONFIDENCE",
    "ENCODINGS",
    "EXPERIMENT_ID",
    "MAX_CIRCUIT_PRIME",
    "MAX_EXPONENT_QUBITS",
    "MAX_FIELD_PRIME",
    "ArithmeticEstimate",
    "ClassicalSolution",
    "EcdlpInstance",
    "EcdlpResources",
    "EcdlpToyExperiment",
    "EllipticCurve",
    "ExperimentCase",
    "Point",
    "PointEncoding",
    "ScalingRow",
    "arithmetic_estimate",
    "decode_point",
    "ecdlp_brute_force",
    "ecdlp_bsgs",
    "ecdlp_circuit",
    "ecdlp_pollard_rho",
    "encode_point",
    "ideal_distribution",
    "label_qubits",
    "load_cases",
    "point_addition_circuit",
    "point_addition_operations",
    "recover_logarithm",
    "resource_scaling",
    "resources",
    "scaling_markdown",
    "simulate_reversible",
    "success_probability",
    "success_test",
    "successful_outcomes",
    "synthetic_curve",
    "synthetic_instance",
]

EXPERIMENT_ID: Final = "ecdlp_toy.v1"

CONSTRUCTION: Final[Literal["table"]] = "table"
"""Cómo se construye la suma de puntos: ``table`` (permutación de la ley de grupo sobre todos los
puntos de la curva, sin usar k, con coste exponencial en n). Este módulo no construye la
aritmética escalable; solo estima su coste con :func:`arithmetic_estimate`."""

MAX_FIELD_PRIME: Final = 65521
"""Mayor primo menor que 2¹⁶: tope de p para curvas, ley de grupo y baselines clásicos."""

MAX_CIRCUIT_PRIME: Final = 61
"""Tope de p (6 bits) para los circuitos: 2t + 2n ≤ 24 qubits con t ≤ 6."""

MAX_EXPONENT_QUBITS: Final = 6

type PointEncoding = Literal["coordinates", "labels"]
"""Codificación del registro de punto: coordenadas ``x + 2ⁿ·y`` o etiqueta compacta (#91)."""

ENCODINGS: Final[tuple[PointEncoding, ...]] = ("coordinates", "labels")

_PROBABILITY_TOLERANCE: Final = 1e-6
"""Error absoluto admitido por probabilidad al validar una simulación exacta."""

_SEED_LIMIT: Final = 1 << 64

_MAX_CURVE_ATTEMPTS: Final = 4096

_MAX_RHO_ATTEMPTS: Final = 64

_SELF_INVERSE: Final = frozenset({"x", "cx", "ccx", "mcx", "swap", "cswap"})

Point = tuple[int, int] | None
"""Punto de una curva: ``(x, y)`` afín o ``None`` para el punto del infinito."""


def _int(name: str, value: object) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise TypeError(f"{name} debe ser int; recibido {type(value).__name__}")
    return value


def _check_seed(seed: object) -> int:
    s = _int("seed", seed)
    if not 0 <= s < _SEED_LIMIT:
        raise ValueError(f"semilla fuera de [0, 2**64): {s}")
    return s


def _encoding(value: object) -> PointEncoding:
    if value == "coordinates":
        return "coordinates"
    if value == "labels":
        return "labels"
    raise ValueError(f"codificación {value!r} no admitida; valores: {', '.join(ENCODINGS)}")


# --- Curvas y ley de grupo -----------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class EllipticCurve:
    """Curva y² = x³ + a·x + b sobre F_p, con p primo entre 5 y :data:`MAX_FIELD_PRIME` y
    discriminante no nulo (4a³ + 27b² ≢ 0). Python puro y sin tiempo constante: no es
    criptografía de producción."""

    prime: int
    a: int
    b: int

    def __post_init__(self) -> None:
        p, a, b = _int("prime", self.prime), _int("a", self.a), _int("b", self.b)
        if not 5 <= p <= MAX_FIELD_PRIME or not is_prime(p):
            raise ValueError(f"p debe ser primo entre 5 y {MAX_FIELD_PRIME}; recibido {p}")
        if not 0 <= a < p or not 0 <= b < p:
            raise ValueError(f"a y b deben estar en [0, p); recibido a = {a}, b = {b}")
        if (4 * a**3 + 27 * b**2) % p == 0:
            raise ValueError(f"la curva es singular: 4a³ + 27b² ≡ 0 (mod {p})")

    @property
    def field_bits(self) -> int:
        """n: bits de cada coordenada (p < 2ⁿ)."""
        return self.prime.bit_length()

    @property
    def name(self) -> str:
        return f"E{self.prime}_a{self.a}_b{self.b}"

    def contains(self, point: Point) -> bool:
        """``True`` si ``point`` es el infinito o un punto afín de la curva."""
        if point is None:
            return True
        x, y = point
        p = self.prime
        return 0 <= x < p and 0 <= y < p and (y * y - _rhs(self, x)) % p == 0

    def negate(self, point: Point) -> Point:
        """-P: (x, -y), y el infinito es su propio opuesto."""
        _require_point(self, point)
        if point is None:
            return None
        return (point[0], -point[1] % self.prime)

    def add(self, first: Point, second: Point) -> Point:
        """P + Q con la regla de la cuerda y la tangente, incluidos los casos excepcionales
        (infinito, P = -Q y P = Q)."""
        _require_point(self, first)
        _require_point(self, second)
        return _add_points(self, first, second)

    def double(self, point: Point) -> Point:
        return self.add(point, point)

    def multiply(self, scalar: int, point: Point) -> Point:
        """k·P por duplicación y suma; un k negativo multiplica -P."""
        k = _int("scalar", scalar)
        _require_point(self, point)
        if k < 0:
            k, point = -k, self.negate(point)
        result: Point = None
        addend = point
        while k:
            if k & 1:
                result = _add_points(self, result, addend)
            addend = _add_points(self, addend, addend)
            k >>= 1
        return result

    def points(self) -> tuple[Point, ...]:
        """Todos los puntos de E(F_p): el infinito y luego los afines en orden (x, y)."""
        found: list[Point] = [None]
        p = self.prime
        for x in range(p):
            rhs = _rhs(self, x)
            if rhs == 0:
                found.append((x, 0))
            elif pow(rhs, (p - 1) // 2, p) == 1:
                y = sqrt_mod(rhs, p)
                found.extend([(x, y), (x, p - y)])
        return tuple(found)

    def cardinality(self) -> int:
        """#E(F_p) = p + 1 + Σ_x (x³ + ax + b | p), en O(p) exponenciaciones."""
        p = self.prime
        total = 1
        for x in range(p):
            rhs = _rhs(self, x)
            if rhs == 0:
                total += 1
            elif pow(rhs, (p - 1) // 2, p) == 1:
                total += 2
        return total

    def point_order(self, point: Point, cardinality: int | None = None) -> int:
        """Menor r ≥ 1 con r·P = O, quitando a #E sus factores primos mientras se pueda."""
        _require_point(self, point)
        order = self.cardinality() if cardinality is None else _int("cardinality", cardinality)
        if self.multiply(order, point) is not None:
            raise ValueError(f"#E = {order} no anula a {point}")
        for prime in factorize(order):
            while order % prime == 0 and self.multiply(order // prime, point) is None:
                order //= prime
        return order


def _rhs(curve: EllipticCurve, x: int) -> int:
    return (x * x * x + curve.a * x + curve.b) % curve.prime


def _require_point(curve: EllipticCurve, point: Point) -> None:
    if not curve.contains(point):
        raise ValueError(f"{point} no es un punto de {curve.name}")


def _add_points(curve: EllipticCurve, first: Point, second: Point) -> Point:
    """P + Q sin comprobar que los puntos están en la curva."""
    if first is None:
        return second
    if second is None:
        return first
    p = curve.prime
    x1, y1 = first
    x2, y2 = second
    if x1 == x2:
        if (y1 + y2) % p == 0:
            return None
        slope = (3 * x1 * x1 + curve.a) * mod_inverse(2 * y1, p) % p
    else:
        slope = (y2 - y1) * mod_inverse(x2 - x1, p) % p
    x3 = (slope * slope - x1 - x2) % p
    return (x3, (slope * (x1 - x3) - y1) % p)


def _curve(value: object) -> EllipticCurve:
    if not isinstance(value, EllipticCurve):
        raise TypeError(f"curve debe ser una EllipticCurve; recibido {type(value).__name__}")
    return value


def _affine(name: str, value: object) -> tuple[int, int]:
    if not isinstance(value, tuple):
        raise TypeError(f"{name} debe ser un punto afín (x, y)")
    items = cast("tuple[object, ...]", value)
    if len(items) != 2:
        raise TypeError(f"{name} debe ser un punto afín (x, y)")
    return _int(f"{name}.x", items[0]), _int(f"{name}.y", items[1])


def synthetic_curve(prime: int, seed: int) -> tuple[EllipticCurve, tuple[int, int]]:
    """Curva sintética de orden primo r = #E ≥ 3 sobre F_p y un generador P.

    a y b ≠ 0 salen de ``seed`` con BLAKE2b (:func:`derive_seed`); se descartan las curvas
    singulares y las de orden no primo. Con #E primo todo punto afín genera el grupo: P es el
    primero cuya x, a partir de una derivada de la semilla, da un cuadrado no nulo.
    """
    p, s = _int("prime", prime), _check_seed(seed)
    if not 5 <= p <= MAX_FIELD_PRIME or not is_prime(p):
        raise ValueError(f"p debe ser primo entre 5 y {MAX_FIELD_PRIME}; recibido {p}")
    for attempt in range(_MAX_CURVE_ATTEMPTS):
        a = derive_seed(s, EXPERIMENT_ID, "curve", p, attempt, "a") % p
        b = 1 + derive_seed(s, EXPERIMENT_ID, "curve", p, attempt, "b") % (p - 1)
        if (4 * a**3 + 27 * b**2) % p == 0:
            continue
        curve = EllipticCurve(p, a, b)
        order = curve.cardinality()
        if order < 3 or not is_prime(order):
            continue
        start = derive_seed(s, EXPERIMENT_ID, "generator", p, a, b) % p
        for offset in range(p):
            x = (start + offset) % p
            rhs = _rhs(curve, x)
            if rhs != 0 and pow(rhs, (p - 1) // 2, p) == 1:
                return curve, (x, sqrt_mod(rhs, p))
    raise RuntimeError(  # pragma: no cover - las curvas de orden primo abundan
        f"sin curva de orden primo sobre F_{p} en {_MAX_CURVE_ATTEMPTS} intentos"
    )


# --- Baselines clásicos --------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class ClassicalSolution:
    """Resultado de un algoritmo clásico: el menor k ≥ 0 con k·P = Q (``None`` si Q ∉ ⟨P⟩) y las
    sumas de puntos que hizo (duplicaciones incluidas; sin contar la verificación final)."""

    logarithm: int | None
    group_operations: int


def _check_pair(curve: EllipticCurve, generator: Point, target: Point) -> None:
    _curve(curve)
    if generator is None:
        raise ValueError("el generador no puede ser el punto del infinito")
    _require_point(curve, generator)
    _require_point(curve, target)


def ecdlp_brute_force(curve: EllipticCurve, generator: Point, target: Point) -> ClassicalSolution:
    """Recorre 0·P, 1·P, 2·P… hasta Q o hasta volver al infinito. O(r) sumas."""
    _check_pair(curve, generator, target)
    current: Point = None
    k = 0
    while True:
        if current == target:
            return ClassicalSolution(k, k)
        current = _add_points(curve, current, generator)
        k += 1
        if current is None:
            return ClassicalSolution(None, k)


def ecdlp_bsgs(
    curve: EllipticCurve, generator: Point, target: Point, order: int | None = None
) -> ClassicalSolution:
    """Paso de bebé, paso de gigante (Shanks, 1971): tabla de j·P para j < m = ⌈√r⌉ y pasos
    Q - i·m·P. O(√r) sumas y memoria, con r el orden de P."""
    _check_pair(curve, generator, target)
    r = curve.point_order(generator) if order is None else _int("order", order)
    m = math.isqrt(r - 1) + 1
    baby: dict[Point, int] = {}
    current: Point = None
    operations = 0
    for j in range(m):
        baby.setdefault(current, j)
        current = _add_points(curve, current, generator)
        operations += 1
    giant = curve.negate(curve.multiply(m, generator))
    gamma = target
    for i in range(m):
        j = baby.get(gamma)
        if j is not None:
            return ClassicalSolution(i * m + j, operations)
        gamma = _add_points(curve, gamma, giant)
        operations += 1
    return ClassicalSolution(None, operations)


_HASH_MULTIPLIER: Final = 0x9E3779B97F4A7C15
_MASK64: Final = (1 << 64) - 1


def _branch(point: Point, salt: int) -> int:
    """Conjunto (0, 1 o 2) de un punto: hash multiplicativo de 64 bits de sus coordenadas con
    la sal del intento. El infinito va siempre al conjunto 0."""
    if point is None:
        return 0
    key = 1 + point[0] + (point[1] << 16)
    return (((key ^ salt) * _HASH_MULTIPLIER & _MASK64) >> 32) % 3


def _rho_step(
    curve: EllipticCurve,
    state: tuple[Point, int, int],
    walk: tuple[Point, Point, int, int],
) -> tuple[Point, int, int]:
    """Paso de Pollard: según el conjunto del punto, R + Q, 2R o R + P."""
    point, a, b = state
    generator, target, order, salt = walk
    branch = _branch(point, salt)
    if branch == 0:
        return _add_points(curve, point, target), a, (b + 1) % order
    if branch == 1:
        return _add_points(curve, point, point), 2 * a % order, 2 * b % order
    return _add_points(curve, point, generator), (a + 1) % order, b


def ecdlp_pollard_rho(
    curve: EllipticCurve,
    generator: Point,
    target: Point,
    seed: int,
    order: int | None = None,
) -> ClassicalSolution:
    """Rho de Pollard (1978) con detección de ciclos de Floyd y memoria constante.

    El paseo R = a·P + b·Q empieza en a, b derivados de ``seed`` y, según el conjunto de R, suma
    Q, duplica o suma P. Los conjuntos salen de un hash con sal de cada intento, no de x mod 3
    como en el artículo: en grupos diminutos x mod 3 degenera (en el subgrupo de orden 7 de
    y² = x³ + x + 1 sobre F_11 todas las x son múltiplos de 3 y el paseo solo suma Q, así que
    nunca da una colisión útil).

    Una colisión a₁P + b₁Q = a₂P + b₂Q da (b₁ - b₂)·k ≡ a₂ - a₁ (mod r); se prueban sus
    mcd(b₁ - b₂, r) soluciones y, si ninguna cumple k·P = Q o b₁ ≡ b₂, se reinicia con otra
    semilla derivada (hasta 64 veces).
    ``group_operations`` cuenta los tres pasos de cada iteración de Floyd.
    """
    _check_pair(curve, generator, target)
    s = _check_seed(seed)
    r = curve.point_order(generator) if order is None else _int("order", order)
    if target is None:
        return ClassicalSolution(0, 0)
    if curve.multiply(r, target) is not None:
        return ClassicalSolution(None, 0)
    operations = 0
    for attempt in range(_MAX_RHO_ATTEMPTS):
        a0 = derive_seed(s, EXPERIMENT_ID, "rho", attempt, "a") % r
        b0 = derive_seed(s, EXPERIMENT_ID, "rho", attempt, "b") % r
        salt = derive_seed(s, EXPERIMENT_ID, "rho", attempt, "salt") & _MASK64
        walk = (generator, target, r, salt)
        start = curve.add(curve.multiply(a0, generator), curve.multiply(b0, target))
        tortoise = hare = (start, a0, b0)
        while True:
            tortoise = _rho_step(curve, tortoise, walk)
            hare = _rho_step(curve, _rho_step(curve, hare, walk), walk)
            operations += 3
            if tortoise[0] == hare[0]:
                break
        db = (tortoise[2] - hare[2]) % r
        da = (hare[1] - tortoise[1]) % r
        g = math.gcd(db, r)
        if db == 0 or da % g:
            continue
        step = r // g
        base = (da // g) * mod_inverse(db // g, step) % step
        for i in range(g):
            k = base + i * step
            if curve.multiply(k, generator) == target:
                return ClassicalSolution(k, operations)
    return ClassicalSolution(None, operations)


# --- Instancia -----------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class EcdlpInstance:
    """Logaritmo de ``target`` en base ``generator`` sobre ``curve``, con ``exponent_qubits``
    qubits en cada registro de exponente y el registro de punto en la codificación
    ``encoding``. ``target`` debe ser un punto afín de ⟨P⟩."""

    curve: EllipticCurve
    generator: tuple[int, int]
    target: tuple[int, int]
    exponent_qubits: int
    encoding: PointEncoding = "coordinates"

    def __post_init__(self) -> None:
        curve = _curve(self.curve)
        if curve.prime > MAX_CIRCUIT_PRIME:
            raise ValueError(
                f"ecdlp_toy.v1 admite p ≤ {MAX_CIRCUIT_PRIME} en circuitos; recibido {curve.prime}"
            )
        if _encoding(self.encoding) == "coordinates" and curve.b == 0:
            raise ValueError("se exige b ≠ 0: (0, 0) codifica el punto del infinito")
        for name, value in (("generator", self.generator), ("target", self.target)):
            point = _affine(name, value)
            if not curve.contains(point):
                raise ValueError(f"{name} = {point} no está en {curve.name}")
        t = _int("exponent_qubits", self.exponent_qubits)
        if not 1 <= t <= MAX_EXPONENT_QUBITS:
            raise ValueError(
                f"exponent_qubits debe estar entre 1 y {MAX_EXPONENT_QUBITS}; recibido {t}"
            )
        if ecdlp_brute_force(curve, self.generator, self.target).logarithm is None:
            raise ValueError(f"Q = {self.target} no pertenece a ⟨P⟩ con P = {self.generator}")

    @property
    def field_bits(self) -> int:
        return self.curve.field_bits

    @property
    def register_qubits(self) -> int:
        """Qubits del registro de punto: 2n con coordenadas, ⌈log₂ #E⌉ con etiquetas."""
        return _register_size(self.curve, self.encoding)

    @property
    def num_qubits(self) -> int:
        return 2 * self.exponent_qubits + self.register_qubits

    @property
    def order(self) -> int:
        """Orden r de P."""
        return self.curve.point_order(self.generator)

    @property
    def logarithm(self) -> int:
        """k en [0, r) con k·P = Q, verificado por fuerza bruta y paso de bebé, paso de gigante."""
        brute = ecdlp_brute_force(self.curve, self.generator, self.target).logarithm
        bsgs = ecdlp_bsgs(self.curve, self.generator, self.target).logarithm
        if brute is None or brute != bsgs:  # pragma: no cover - los dos algoritmos son exactos
            raise RuntimeError(f"fuerza bruta ({brute}) y BSGS ({bsgs}) no coinciden")
        return brute

    @property
    def exponent_registers(self) -> tuple[tuple[int, ...], tuple[int, ...]]:
        t = self.exponent_qubits
        return tuple(range(t)), tuple(range(t, 2 * t))

    @property
    def point_register(self) -> tuple[int, ...]:
        """Qubits del registro de punto, tras los dos de exponente. Con coordenadas, x en los n
        primeros e y en los n siguientes; con etiquetas, el bit i de la etiqueta en el i-ésimo."""
        start = 2 * self.exponent_qubits
        return tuple(range(start, start + self.register_qubits))

    @property
    def name(self) -> str:
        c, (gx, gy), (qx, qy) = self.curve, self.generator, self.target
        suffix = "_labels" if self.encoding == "labels" else ""
        return (
            f"ecdlp_p{c.prime}_a{c.a}_b{c.b}_P{gx}_{gy}_Q{qx}_{qy}_t{self.exponent_qubits}{suffix}"
        )

    def to_params(self) -> dict[str, JSONValue]:
        return {
            "p": self.curve.prime,
            "a": self.curve.a,
            "b": self.curve.b,
            "gx": self.generator[0],
            "gy": self.generator[1],
            "qx": self.target[0],
            "qy": self.target[1],
            "exponent_qubits": self.exponent_qubits,
            "encoding": self.encoding,
        }

    @classmethod
    def from_params(cls, params: Params) -> EcdlpInstance:
        """Instancia desde sus parámetros; sin ``encoding``, con coordenadas."""
        values = {key: _int_param(params, key) for key in _PARAM_KEYS}
        return cls(
            EllipticCurve(values["p"], values["a"], values["b"]),
            (values["gx"], values["gy"]),
            (values["qx"], values["qy"]),
            values["exponent_qubits"],
            _encoding(params.get("encoding", "coordinates")),
        )


_PARAM_KEYS: Final = ("p", "a", "b", "gx", "gy", "qx", "qy", "exponent_qubits")


def _int_param(params: Params, key: str) -> int:
    value = params.get(key)
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(f"ecdlp_toy.v1 necesita los parámetros enteros {', '.join(_PARAM_KEYS)}")
    return value


def synthetic_instance(
    curve: EllipticCurve,
    generator: tuple[int, int],
    exponent_qubits: int,
    seed: int,
    encoding: PointEncoding = "coordinates",
) -> EcdlpInstance:
    """Instancia sintética: k en [1, r) derivado de ``seed`` con BLAKE2b y Q = k·P. El circuito
    solo recibe la curva, P y Q, nunca k. La semilla no depende de t ni de la codificación."""
    s = _check_seed(seed)
    order = _curve(curve).point_order(generator)
    if order < 2:  # pragma: no cover - solo el infinito tiene orden 1
        raise ValueError("el generador no puede ser el punto del infinito")
    labels = (curve.prime, curve.a, curve.b, generator[0], generator[1])
    k = 1 + derive_seed(s, EXPERIMENT_ID, *labels) % (order - 1) if order > 2 else 1
    target = curve.multiply(k, generator)
    if target is None:  # pragma: no cover - 1 ≤ k < r
        raise RuntimeError("k·P no puede ser el infinito con 1 ≤ k < r")
    return EcdlpInstance(curve, generator, target, exponent_qubits, encoding)


# --- Codificación y suma de puntos reversible ----------------------------------------------


def label_qubits(curve: EllipticCurve) -> int:
    """Qubits de una etiqueta compacta: ⌈log₂ #E⌉ (al menos 1)."""
    return max(1, (_curve(curve).cardinality() - 1).bit_length())


def _register_size(curve: EllipticCurve, encoding: PointEncoding) -> int:
    return label_qubits(curve) if _encoding(encoding) == "labels" else 2 * curve.field_bits


def _labels(curve: EllipticCurve) -> dict[Point, int]:
    return {point: i for i, point in enumerate(curve.points())}


def encode_point(
    curve: EllipticCurve, point: Point, *, encoding: PointEncoding = "coordinates"
) -> int:
    """Entero del registro de punto. Con coordenadas, x + 2ⁿ·y y el infinito en 0, porque
    (0, 0) no está en la curva cuando b ≠ 0; con etiquetas, la posición del punto en
    :meth:`EllipticCurve.points` (el infinito es 0)."""
    _require_point(curve, point)
    if _encoding(encoding) == "labels":
        return _labels(curve)[point]
    if curve.b == 0:
        raise ValueError("se exige b ≠ 0: (0, 0) codifica el punto del infinito")
    if point is None:
        return 0
    return point[0] | point[1] << curve.field_bits


def decode_point(
    curve: EllipticCurve, value: int, *, encoding: PointEncoding = "coordinates"
) -> Point:
    """Inverso de :func:`encode_point`; ``ValueError`` si el entero no codifica un punto."""
    v = _int("value", value)
    if _encoding(encoding) == "labels":
        points = curve.points()
        if not 0 <= v < len(points):
            raise ValueError(f"{v} no es la etiqueta de un punto de {curve.name}")
        return points[v]
    if v == 0:
        return None
    n = curve.field_bits
    if not 0 <= v < 1 << 2 * n:
        raise ValueError(f"{v} no cabe en 2n = {2 * n} bits")
    point = (v & ((1 << n) - 1), v >> n)
    if not curve.contains(point):
        raise ValueError(f"{v} no codifica un punto de {curve.name}")
    return point


def _transposition(u: int, v: int, control: int, register: Sequence[int]) -> list[Operation]:
    """Intercambia los estados base u y v del registro si el control vale 1.

    Se elige un bit «pivote» en que difieren; ``cx`` desde el pivote a los demás bits distintos
    deja los dos estados iguales salvo en el pivote, un ``mcx`` controlado por el control y por
    el resto del registro (con ``x`` en los bits que valen 0) cambia el pivote, y se deshace la
    conjugación. El resto de estados base queda fijo.
    """
    diff = u ^ v
    bits = [i for i in range(len(register)) if diff >> i & 1]
    pivot = bits[0]
    spread = [Operation("cx", (register[pivot], register[i])) for i in bits[1:]]
    base = v if u >> pivot & 1 else u
    others = [i for i in range(len(register)) if i != pivot]
    flips = [Operation("x", (register[i],)) for i in others if not base >> i & 1]
    controls = (control, *(register[i] for i in others))
    toggle = Operation("mcx", (*controls, register[pivot]))
    return [*spread, *flips, toggle, *flips, *spread]


def _cancel_adjacent(ops: Iterable[Operation]) -> list[Operation]:
    """Quita pares de puertas autoinversas idénticas y consecutivas (x·x, cx·cx…)."""
    kept: list[Operation] = []
    for op in ops:
        if kept and kept[-1] == op and op.gate in _SELF_INVERSE and not op.params:
            kept.pop()
        else:
            kept.append(op)
    return kept


def _addition_cycles(
    curve: EllipticCurve, points: Sequence[Point], addend: Point, encoding: PointEncoding
) -> list[list[int]]:
    """Ciclos de la permutación R ↦ R + A sobre las codificaciones de ``points``."""
    if encoding == "labels":
        labels = _labels(curve)
        image = {labels[point]: labels[_add_points(curve, point, addend)] for point in points}
    else:
        image = {
            encode_point(curve, point): encode_point(curve, _add_points(curve, point, addend))
            for point in points
        }
    cycles: list[list[int]] = []
    seen: set[int] = set()
    for start in sorted(image):
        if start in seen or image[start] == start:
            continue
        cycle = [start]
        seen.add(start)
        current = image[start]
        while current != start:
            cycle.append(current)
            seen.add(current)
            current = image[current]
        cycles.append(cycle)
    return cycles


def _addition_operations(  # noqa: PLR0913 - la tabla, el control y el registro
    curve: EllipticCurve,
    points: Sequence[Point],
    addend: Point,
    control: int,
    register: Sequence[int],
    *,
    encoding: PointEncoding,
) -> list[Operation]:
    ops: list[Operation] = []
    for cycle in _addition_cycles(curve, points, addend, encoding):
        # (c0 c1 … c_{L-1}) = transposiciones (c_{L-2} c_{L-1}), …, (c0 c1) en ese orden.
        for i in range(len(cycle) - 2, -1, -1):
            ops += _transposition(cycle[i], cycle[i + 1], control, register)
    return _cancel_adjacent(ops)


def point_addition_operations(
    curve: EllipticCurve,
    addend: Point,
    control: int,
    register: Sequence[int],
    *,
    encoding: PointEncoding = "coordinates",
) -> list[Operation]:
    """Suma controlada |c⟩|R⟩ → |c⟩|R + c·A⟩ para todo punto R de la curva, sintetizada desde
    la tabla de la ley de grupo; las codificaciones que no son puntos quedan fijas. ``register``
    son los qubits del registro de punto (bit i de la codificación en ``register[i]``): 2n con
    coordenadas, ⌈log₂ #E⌉ con etiquetas."""
    size = _register_size(curve, encoding)
    if len(register) != size or len(set(register)) != size or control in register:
        raise ValueError(f"el registro de punto necesita {size} qubits distintos del control")
    if encoding == "coordinates" and curve.b == 0:
        raise ValueError("se exige b ≠ 0: (0, 0) codifica el punto del infinito")
    _require_point(curve, addend)
    return _addition_operations(curve, curve.points(), addend, control, register, encoding=encoding)


def point_addition_circuit(
    curve: EllipticCurve,
    addend: Point,
    point: Point,
    *,
    control: bool = True,
    encoding: PointEncoding = "coordinates",
) -> Circuit:
    """Suma controlada de A aplicada al estado base |c⟩|R⟩, sin registros de exponente: qubit 0
    de control y registro de punto a continuación. Sirve para comprobar sobre estados base que
    la suma vale para cualquier R."""
    if curve.prime > MAX_CIRCUIT_PRIME:
        raise ValueError(f"los circuitos admiten p ≤ {MAX_CIRCUIT_PRIME}; recibido {curve.prime}")
    value = encode_point(curve, point, encoding=encoding)
    size = _register_size(curve, encoding)
    register = tuple(range(1, size + 1))
    suffix = "_labels" if encoding == "labels" else ""
    builder = CircuitBuilder(size + 1, name=f"ecadd_{curve.name}{suffix}")
    if control:
        builder.x(0)
    for i, qubit in enumerate(register):
        if value >> i & 1:
            builder.x(qubit)
    for op in point_addition_operations(curve, addend, 0, register, encoding=encoding):
        builder.gate(op.gate, *op.qubits, params=op.params)
    return builder.build()


def simulate_reversible(ops: Iterable[Operation], state: int) -> int:
    """Aplica puertas clásicas reversibles (``x``, ``cx``, ``ccx``, ``mcx``, ``swap``) a un
    estado base: el bit q del entero es el qubit q. Comprueba la aritmética sin vector de
    estado, para cualquier número de qubits."""
    value = _int("state", state)
    for op in ops:
        qubits = op.qubits
        if op.gate == "x":
            value ^= 1 << qubits[0]
        elif op.gate in {"cx", "ccx", "mcx"}:
            if all(value >> q & 1 for q in qubits[:-1]):
                value ^= 1 << qubits[-1]
        elif op.gate == "swap":
            i, j = qubits
            if (value >> i & 1) != (value >> j & 1):
                value ^= 1 << i | 1 << j
        else:
            raise ValueError(f"puerta no clásica: {op.gate}")
    return value


# --- Circuito de Shor ----------------------------------------------------------------------


def _shor_operations(instance: EcdlpInstance) -> list[Operation]:
    curve = instance.curve
    points = curve.points()
    register = instance.point_register
    ops: list[Operation] = []
    for base, exponent in zip(
        (instance.generator, instance.target), instance.exponent_registers, strict=True
    ):
        addend: Point = base
        for control in exponent:
            ops += _addition_operations(
                curve, points, addend, control, register, encoding=instance.encoding
            )
            addend = _add_points(curve, addend, addend)
    return _cancel_adjacent(ops)


def ecdlp_circuit(instance: EcdlpInstance) -> Circuit:
    """Circuito completo: H en los dos registros de exponente, registro de punto en el infinito,
    sumas controladas de 2ʲ·P y 2ʲ·Q, QFT inversa de cada registro de exponente y medida (bit
    clásico j = qubit j)."""
    t = instance.exponent_qubits
    exponent_a, exponent_b = instance.exponent_registers
    builder = CircuitBuilder(instance.num_qubits, 2 * t, name=instance.name)
    for qubit in (*exponent_a, *exponent_b):
        builder.h(qubit)
    ops = _shor_operations(instance)
    for register in (exponent_a, exponent_b):
        ops += inverse_operations(qft_operations(tuple(reversed(register))))
    for op in ops:
        builder.gate(op.gate, *op.qubits, params=op.params)
    for j, qubit in enumerate((*exponent_a, *exponent_b)):
        builder.measure(qubit, j)
    return builder.build()


# --- Teoría y posprocesado -----------------------------------------------------------------


def ideal_distribution(instance: EcdlpInstance) -> dict[str, float]:
    """Distribución exacta de los dos registros de exponente: antes de la QFT inversa el estado
    es Q⁻¹ Σ_{a,b} |a⟩|b⟩|(a + k·b)·P⟩, la misma forma que el logaritmo discreto
    (:func:`umbral.research.dlp.logarithm_distribution`). Usa k solo para verificar."""
    return logarithm_distribution(instance.order, instance.logarithm, instance.exponent_qubits)


def _split(outcome: str, t: int) -> tuple[int, int]:
    if len(outcome) != 2 * t or set(outcome) - {"0", "1"}:
        raise ValueError(f"la cadena debe tener {2 * t} bits")
    return int(outcome[:t], 2), int(outcome[t:], 2)


def _recover(instance: EcdlpInstance, c: int, d: int, order: int) -> int | None:
    candidate = candidate_logarithm(c, d, order, instance.exponent_qubits)
    if candidate is None:
        return None
    hit = instance.curve.multiply(candidate, instance.generator) == instance.target
    return candidate if hit else None


def recover_logarithm(instance: EcdlpInstance, c: int, d: int) -> int | None:
    """Posprocesado de Shor de una medida (c, d): k̂ = m·s⁻¹ mod r si mcd(s, r) = 1, aceptado
    solo si k̂·P = Q."""
    return _recover(instance, c, d, instance.order)


def success_probability(instance: EcdlpInstance) -> float:
    """Probabilidad teórica de que una medida devuelva k tras el posprocesado."""
    order, k, t = instance.order, instance.logarithm, instance.exponent_qubits
    return sum(
        p
        for outcome, p in ideal_distribution(instance).items()
        if _recover(instance, *_split(outcome, t), order) == k
    )


def successful_outcomes(instance: EcdlpInstance) -> frozenset[str]:
    """Cadenas (c, d) de 2t bits cuyo posprocesado da un k̂ con k̂·P = Q: la verificación
    clásica de cada disparo, sin usar k. Una medida uniforme acierta con probabilidad
    ``len(successful_outcomes(instance)) / 4^t``."""
    t, order = instance.exponent_qubits, instance.order
    outcomes = (format(value, f"0{2 * t}b") for value in range(1 << 2 * t))
    return frozenset(
        outcome
        for outcome in outcomes
        if _recover(instance, *_split(outcome, t), order) is not None
    )


def success_test(
    instance: EcdlpInstance,
    counts: Mapping[str, int],
    confidence: float = DEFAULT_CONFIDENCE,
) -> SuccessTest:
    """Disparos cuyo posprocesado da k frente a la región de aceptación binomial de la
    probabilidad teórica."""
    t = instance.exponent_qubits
    shots = sum(counts.values())
    if shots < 1:
        raise ValueError("sin disparos")
    if any(len(outcome) != 2 * t for outcome in counts):
        raise ValueError(f"las cadenas deben tener {2 * t} bits")
    order, k = instance.order, instance.logarithm
    successes = sum(
        n for outcome, n in counts.items() if _recover(instance, *_split(outcome, t), order) == k
    )
    theoretical = success_probability(instance)
    return SuccessTest(
        shots=shots,
        successes=successes,
        theoretical=theoretical,
        region=acceptance_region(shots, theoretical, confidence),
        confidence=confidence,
    )


# --- Recursos ------------------------------------------------------------------------------


def _toffoli_equivalent(op: Operation) -> int:
    """Toffolis de un ``mcx`` de k controles en cadena en V con k - 2 ancillas limpios:
    2k - 3 (Barenco et al. 1995); 1 para ``ccx`` y ``cswap``, 0 para el resto."""
    if op.gate in {"ccx", "cswap"}:
        return 1
    if op.gate == "mcx":
        k = len(op.qubits) - 1
        return max(0, 2 * k - 3)
    return 0


@dataclass(frozen=True, slots=True)
class EcdlpResources:
    """Recuento real del circuito construido por tabla (clase ``simulated``, no una fórmula)."""

    construction: Literal["table"]
    encoding: PointEncoding
    num_qubits: int
    exponent_qubits: int
    point_qubits: int
    depth: int
    gate_counts: Mapping[str, int]
    toffoli_equivalent: int
    max_controls: int

    @property
    def total_gates(self) -> int:
        return sum(c for gate, c in self.gate_counts.items() if gate != "measure")

    @property
    def vchain_ancillas(self) -> int:
        """Ancillas limpios que necesitaría la cadena en V del ``mcx`` más ancho."""
        return max(0, self.max_controls - 2)

    def to_dict(self) -> dict[str, JSONValue]:
        return {
            "construction": self.construction,
            "encoding": self.encoding,
            "num_qubits": self.num_qubits,
            "exponent_qubits": self.exponent_qubits,
            "point_qubits": self.point_qubits,
            "depth": self.depth,
            "total_gates": self.total_gates,
            "toffoli_equivalent": self.toffoli_equivalent,
            "max_controls": self.max_controls,
            "vchain_ancillas": self.vchain_ancillas,
            "gate_counts": dict(sorted(self.gate_counts.items())),
        }


def resources(instance: EcdlpInstance, circuit: Circuit | None = None) -> EcdlpResources:
    """Qubits, profundidad, puertas y Toffolis equivalentes del circuito de
    :func:`ecdlp_circuit`."""
    built = circuit if circuit is not None else ecdlp_circuit(instance)
    mcx = [op for op in built.operations if op.gate == "mcx"]
    return EcdlpResources(
        construction=CONSTRUCTION,
        encoding=instance.encoding,
        num_qubits=built.num_qubits,
        exponent_qubits=2 * instance.exponent_qubits,
        point_qubits=instance.register_qubits,
        depth=built.depth(),
        gate_counts=built.count_ops(),
        toffoli_equivalent=sum(_toffoli_equivalent(op) for op in built.operations),
        max_controls=max((len(op.qubits) - 1 for op in mcx), default=0),
    )


@dataclass(frozen=True, slots=True)
class ArithmeticEstimate:
    """Cotas publicadas de Roetteler, Naehrig, Svore y Lauter (ASIACRYPT 2017,
    arXiv:1706.06752) para el ECDLP sobre un primo de n bits con aritmética escalable:
    9n + 2⌈log₂ n⌉ + 10 qubits y 448·n³·log₂ n + 4090·n³ Toffolis. Clase ``estimate``."""

    field_bits: int
    qubits: int
    toffoli: float


def arithmetic_estimate(field_bits: int) -> ArithmeticEstimate:
    n = _int("field_bits", field_bits)
    if n < 2:
        raise ValueError(f"field_bits debe ser ≥ 2; recibido {n}")
    qubits = 9 * n + 2 * math.ceil(math.log2(n)) + 10
    toffoli = 448 * n**3 * math.log2(n) + 4090 * n**3
    return ArithmeticEstimate(n, qubits, toffoli)


@dataclass(frozen=True, slots=True)
class ScalingRow:
    """Una fila del informe de escalado frente a n = log₂ p.

    ``bsgs_operations`` y ``rho_operations`` son sumas de puntos medidas (clase ``simulated``);
    ``table_*`` son recuentos exactos de la construcción por tabla con t = n + 1 (``simulated``),
    sin construir el objeto ``Circuit``; ``arithmetic`` es la estimación publicada."""

    field_bits: int
    prime: int
    curve: EllipticCurve
    order: int
    bsgs_operations: int
    rho_operations: float
    table_qubits: int
    table_mcx: int
    table_toffoli_equivalent: int
    arithmetic: ArithmeticEstimate

    @property
    def rho_expected(self) -> float:
        """√(π·r/2): sumas esperadas hasta la primera colisión de un paseo aleatorio."""
        return math.sqrt(math.pi * self.order / 2)


def _largest_prime_below(limit: int) -> int:
    candidate = limit - 1
    while not is_prime(candidate):
        candidate -= 1
    return candidate


def resource_scaling(bits: Iterable[int], seed: int, rho_runs: int = 16) -> list[ScalingRow]:
    """Informe de escalado: para cada n, el mayor primo p < 2ⁿ, una curva sintética de orden
    primo r, un k derivado de ``seed``, las sumas de BSGS y la media de ``rho_runs`` ejecuciones
    de rho, el recuento exacto de la construcción por tabla y la estimación aritmética."""
    s = _check_seed(seed)
    if _int("rho_runs", rho_runs) < 1:
        raise ValueError("rho_runs debe ser ≥ 1")
    rows: list[ScalingRow] = []
    for n in bits:
        if not 3 <= _int("bits", n) <= 16:
            raise ValueError(f"n debe estar entre 3 y 16; recibido {n}")
        p = _largest_prime_below(1 << n)
        curve, generator = synthetic_curve(p, s)
        order = curve.cardinality()
        k = 1 + derive_seed(s, EXPERIMENT_ID, "scaling", p) % (order - 1)
        target = curve.multiply(k, generator)
        bsgs = ecdlp_bsgs(curve, generator, target, order)
        rho = [
            ecdlp_pollard_rho(curve, generator, target, derive_seed(s, "rho", n, i), order)
            for i in range(rho_runs)
        ]
        if bsgs.logarithm != k or any(run.logarithm != k for run in rho):
            raise RuntimeError(f"los baselines no recuperan k en n = {n}")  # pragma: no cover
        t = n + 1
        counts = _table_counts(curve, generator, target, t)
        rows.append(
            ScalingRow(
                field_bits=n,
                prime=p,
                curve=curve,
                order=order,
                bsgs_operations=bsgs.group_operations,
                rho_operations=sum(run.group_operations for run in rho) / rho_runs,
                table_qubits=2 * t + 2 * n,
                table_mcx=counts["mcx"],
                table_toffoli_equivalent=counts["toffoli"],
                arithmetic=arithmetic_estimate(n),
            )
        )
    return rows


_SUPERSCRIPT: Final = str.maketrans("0123456789-", "⁰¹²³⁴⁵⁶⁷⁸⁹⁻")


def _format_int(value: int) -> str:
    """Entero con espacios cada tres cifras a partir de 10 000 (norma de la documentación)."""
    text = str(value)
    if abs(value) < 10_000:
        return text
    groups: list[str] = []
    while len(text) > 3:
        groups.insert(0, text[-3:])
        text = text[:-3]
    return " ".join([text, *groups])


def _format_decimal(value: float, digits: int = 1) -> str:
    return f"{value:.{digits}f}".replace(".", ",")


def _format_scientific(value: float) -> str:
    exponent = math.floor(math.log10(value))
    mantissa = value / 10**exponent
    if round(mantissa, 2) >= 10:  # pragma: no cover - redondeo en el borde
        mantissa, exponent = mantissa / 10, exponent + 1
    return f"{_format_decimal(mantissa, 2)}·10{str(exponent).translate(_SUPERSCRIPT)}"


def scaling_markdown(rows: Sequence[ScalingRow]) -> str:
    """Tabla en Markdown del informe de escalado, tal como aparece en la documentación."""
    lines = [
        "| n | p | r = #E | BSGS | rho (media) | √r | Tabla: qubits + ancillas | Tabla: `mcx` "
        "| Tabla: Toffolis | RNSL: qubits | RNSL: Toffolis |",
        "|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for row in rows:
        cells = (
            str(row.field_bits),
            _format_int(row.prime),
            _format_int(row.order),
            _format_int(row.bsgs_operations),
            _format_decimal(row.rho_operations),
            _format_decimal(math.sqrt(row.order)),
            f"{row.table_qubits} + {2 * row.field_bits - 2}",
            _format_int(row.table_mcx),
            _format_scientific(row.table_toffoli_equivalent),
            str(row.arithmetic.qubits),
            _format_scientific(row.arithmetic.toffoli),
        )
        lines.append("| " + " | ".join(cells) + " |")
    return "\n".join(lines) + "\n"


def _table_counts(
    curve: EllipticCurve, generator: Point, target: Point, exponent_qubits: int
) -> Counter[str]:
    """``mcx`` y Toffolis equivalentes de las sumas controladas por tabla, sin la QFT: un
    ``mcx`` de 2n controles por transposición y #E - #E/ord(A) transposiciones por suma."""
    n = curve.field_bits
    points = curve.cardinality()
    per_mcx = max(0, 2 * (2 * n) - 3)
    counts: Counter[str] = Counter()
    for base in (generator, target):
        addend = base
        for _ in range(exponent_qubits):
            if addend is not None:
                transpositions = points - points // curve.point_order(addend, points)
                counts["mcx"] += transpositions
                counts["toffoli"] += transpositions * per_mcx
            addend = _add_points(curve, addend, addend)
    return counts


# --- Casos en TOML -------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class ExperimentCase:
    """Un caso del experimento: instancia sintética, su semilla, shots y motores."""

    instance: EcdlpInstance
    seed: int
    shots: int
    engines: tuple[str, ...]


_CASE_KEYS: Final = ("p", "a", "b", "gx", "gy", "seed", "exponent_qubits", "shots")


def load_cases(text: str) -> tuple[ExperimentCase, ...]:
    """Lee los casos de un TOML como ``experiments/ecdlp_toy.toml``.

    Formato: una tabla ``[experiment]`` con ``id = "ecdlp_toy.v1"`` y tablas ``[[case]]`` con
    ``p``, ``a``, ``b``, ``gx``, ``gy``, ``seed``, ``exponent_qubits``, ``shots`` y, opcionalmente,
    ``engines`` (por defecto ``["reference"]``) y ``encoding`` (por defecto ``"coordinates"``).
    Q se deriva de la semilla con :func:`synthetic_instance`.
    """
    data: dict[str, object] = tomllib.loads(text)
    experiment = data.get("experiment")
    if (
        not isinstance(experiment, dict)
        or cast("dict[str, object]", experiment).get("id") != EXPERIMENT_ID
    ):
        raise ValueError(f"el TOML debe declarar [experiment] id = {EXPERIMENT_ID!r}")
    raw_cases = data.get("case")
    if not isinstance(raw_cases, list) or not raw_cases:
        raise ValueError("el TOML no tiene ningún [[case]]")
    cases: list[ExperimentCase] = []
    for i, item in enumerate(cast("list[object]", raw_cases)):
        if not isinstance(item, dict):
            raise ValueError(f"case[{i}] no es una tabla")
        raw = cast("dict[str, JSONValue]", item)
        unknown = set(raw) - {*_CASE_KEYS, "engines", "encoding"}
        if unknown:
            raise ValueError(f"case[{i}]: claves desconocidas {sorted(unknown)}")
        values: dict[str, int] = {}
        for key in _CASE_KEYS:
            value = raw.get(key)
            if isinstance(value, bool) or not isinstance(value, int):
                raise ValueError(f"case[{i}]: {key} debe ser un entero")
            values[key] = value
        if values["shots"] < 1:
            raise ValueError(f"case[{i}]: shots debe ser un entero ≥ 1")
        curve = EllipticCurve(values["p"], values["a"], values["b"])
        try:
            encoding = _encoding(raw.get("encoding", "coordinates"))
        except ValueError as exc:
            raise ValueError(f"case[{i}]: {exc}") from None
        instance = synthetic_instance(
            curve,
            (values["gx"], values["gy"]),
            values["exponent_qubits"],
            values["seed"],
            encoding,
        )
        engines = raw.get("engines", ["reference"])
        names = cast("list[object]", engines) if isinstance(engines, list) else []
        if not names or not all(isinstance(name, str) for name in names):
            raise ValueError(f"case[{i}]: engines debe ser una lista de nombres de motor")
        cases.append(
            ExperimentCase(
                instance, values["seed"], values["shots"], tuple(str(name) for name in names)
            )
        )
    return tuple(cases)


# --- Experimento ---------------------------------------------------------------------------


class EcdlpToyExperiment:
    """Implementa :class:`umbral.core.contracts.Experiment`.

    ``validate`` acepta una simulación exacta (probabilidades iguales a la distribución teórica
    con tolerancia 1e-6) o cuentas (tasa de recuperación de k dentro de la región de aceptación
    al 99 % de la probabilidad teórica).
    """

    @property
    def id(self) -> str:
        return EXPERIMENT_ID

    @property
    def question(self) -> str:
        return (
            "¿Con qué probabilidad recupera el algoritmo de Shor el escalar k de Q = k·P en una "
            "curva elíptica de juguete, y coincide con la teórica?"
        )

    def parameters_schema(self) -> Mapping[str, JSONValue]:
        coordinate: dict[str, JSONValue] = {
            "type": "integer",
            "minimum": 0,
            "maximum": MAX_CIRCUIT_PRIME - 1,
        }
        return {
            "type": "object",
            "additionalProperties": False,
            "required": list(_PARAM_KEYS),
            "properties": {
                "p": {"type": "integer", "minimum": 5, "maximum": MAX_CIRCUIT_PRIME},
                "a": coordinate,
                "b": coordinate,
                "gx": coordinate,
                "gy": coordinate,
                "qx": coordinate,
                "qy": coordinate,
                "exponent_qubits": {
                    "type": "integer",
                    "minimum": 1,
                    "maximum": MAX_EXPONENT_QUBITS,
                },
                "encoding": {"type": "string", "enum": list(ENCODINGS)},
            },
        }

    def build(self, params: Params) -> Circuit:
        return ecdlp_circuit(EcdlpInstance.from_params(params))

    def validate(self, params: Params, output: EngineOutput) -> Verdict:
        instance = EcdlpInstance.from_params(params)
        k, r = instance.logarithm, instance.order
        if output.probabilities is not None:
            ideal = ideal_distribution(instance)
            keys = set(ideal) | set(output.probabilities)
            error = max(abs(output.probabilities.get(o, 0.0) - ideal.get(o, 0.0)) for o in keys)
            p = success_probability(instance)
            if error <= _PROBABILITY_TOLERANCE:
                return Verdict(
                    "pass",
                    f"distribución teórica reproducida (k = {k}, r = {r}, P(éxito) = {p:.4f})",
                    error,
                )
            return Verdict("fail", f"la distribución difiere de la teórica (k = {k})", error)
        counts = output.counts
        if counts is None:  # pragma: no cover - EngineOutput exige probabilidades o cuentas
            return Verdict("inconclusive", "salida sin probabilidades ni cuentas")
        test = success_test(instance, counts)
        detail = (
            f"k = {k}, r = {r}: éxito {test.successes}/{test.shots} = {test.rate:.4f}, teórico "
            f"{test.theoretical:.4f}, región de aceptación al {test.confidence * 100:g} % "
            f"[{test.region[0]}, {test.region[1]}]"
        )
        error = abs(test.rate - test.theoretical)
        return Verdict("pass" if test.consistent else "fail", detail, error)
