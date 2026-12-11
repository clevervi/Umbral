"""Experimento ``discrete_log.v1``: logaritmo discreto sintético en (Z/pZ)* con Shor (#90).

Pregunta: dados un primo p, un generador g de un subgrupo de (Z/pZ)* de orden r y un elemento
h = gˣ, ¿con qué probabilidad devuelve una medida del algoritmo de Shor el exponente x, y coincide
la tasa observada con la teórica? Es el paso 3 de la progresión hacia el ECDLP de juguete (#41):
mismo esquema (dos registros de exponente, QFT y posprocesado) sobre un grupo más simple, para
separar los errores del algoritmo de los de la aritmética de curvas.

**Circuito genérico, no compilado.** La exponenciación usa la multiplicación modular de
Beauregard de :mod:`umbral.research.shor`, válida para cualquier entrada del registro de trabajo.
Los únicos datos clásicos que entran en el circuito son p y las potencias g^(2^j) y h^(2^j)
módulo p (con sus inversos), que se calculan en tiempo polinómico sin conocer x. No se eliminan
multiplicaciones identidad ni se restringe el registro a la órbita de 1.

Registros (índices big-endian de la IR, ``t`` qubits por exponente y n = bits de p):

- exponente a, qubits ``0 … t-1``: el qubit j controla U_g^(2^j);
- exponente b, qubits ``t … 2t-1``: el qubit t + j controla U_h^(2^j);
- trabajo, n qubits iniciados en |1⟩, que acaban en |g^a·h^b mod p⟩ = |g^(a + x·b) mod p⟩;
- acumulador de n + 1 qubits y un ancilla, como en la búsqueda de orden.

Son 2t + 2n + 2 qubits. Tras la QFT inversa de cada registro de exponente se miden los dos: la
cadena de 2t bits es ``c`` (los t primeros) seguido de ``d`` (los t últimos), cada uno leído
directamente como entero.

Posprocesado de una sola medida, con Q = 2^t y el orden r conocido (calcular el orden del grupo
es un problema aparte, que resuelve la búsqueda de orden de #39): s = round(c·r/Q) mod r,
m = round(d·r/Q) mod r. Si mcd(s, r) = 1, el candidato es x̂ = m·s⁻¹ mod r, y se acepta solo si
g^x̂ ≡ h (mod p). No se prueban más candidatos: con mcd(s, r) > 1 la medida se descarta, porque
recorrer las soluciones de s·x ≡ m acabaría siendo una búsqueda clásica.

Verificación clásica independiente: :func:`discrete_log_brute_force` y :func:`discrete_log_bsgs`
(paso de bebé, paso de gigante) deben coincidir en cada instancia.
"""

from __future__ import annotations

import cmath
import math
import tomllib
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Final, Literal, cast

from umbral.core.contracts import EngineOutput, JSONValue, Params, Verdict
from umbral.core.seeding import derive_seed
from umbral.engines.ir import Circuit, CircuitBuilder, Operation
from umbral.research.arithmetic import is_prime, mod_inverse, mod_pow, multiplicative_order
from umbral.research.phase_estimation import inverse_operations, qft_operations
from umbral.research.shor import (
    DEFAULT_CONFIDENCE,
    Layout,
    ResourceReport,
    SuccessTest,
    acceptance_region,
    controlled_multiplication,
)

__all__ = [
    "CONSTRUCTION",
    "DEFAULT_CONFIDENCE",
    "EXPERIMENT_ID",
    "MAX_EXPONENT_QUBITS",
    "MAX_PRIME",
    "DiscreteLogExperiment",
    "DiscreteLogInstance",
    "ExperimentCase",
    "candidate_logarithm",
    "discrete_log_brute_force",
    "discrete_log_bsgs",
    "discrete_log_circuit",
    "ideal_distribution",
    "load_cases",
    "logarithm_distribution",
    "recover_logarithm",
    "resources",
    "split_outcome",
    "success_probability",
    "success_test",
    "synthetic_instance",
]

EXPERIMENT_ID: Final = "discrete_log.v1"

CONSTRUCTION: Final[Literal["generic", "compiled"]] = "generic"
"""Cómo se construye la exponenciación: ``generic`` (aritmética reversible válida para cualquier
entrada, sin conocer x) o ``compiled`` (circuito reducido con la respuesta). Este módulo solo
construye circuitos genéricos."""

MAX_PRIME: Final = 61
"""Tope de p (6 bits): instancias de juguete. La distribución teórica cuesta O(Q²·r·min(r, Q))
operaciones en Python puro y el circuito tiene O(t·n³) puertas."""

MAX_EXPONENT_QUBITS: Final = 6

_PROBABILITY_TOLERANCE: Final = 1e-6
"""Error absoluto admitido por probabilidad al validar una simulación exacta."""

_ZERO_CUTOFF: Final = 1e-15

_SEED_LIMIT: Final = 1 << 64


def _int(name: str, value: object) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise TypeError(f"{name} debe ser int; recibido {type(value).__name__}")
    return value


# --- Verificación clásica ------------------------------------------------------------------


def _check_group(generator: int, target: int, prime: int) -> None:
    if not is_prime(prime):
        raise ValueError(f"p = {prime} no es primo")
    if not 1 <= generator < prime or not 1 <= target < prime:
        raise ValueError(f"g y h deben estar en [1, p); recibido g = {generator}, h = {target}")


def discrete_log_brute_force(generator: int, target: int, prime: int) -> int | None:
    """Menor x ≥ 0 con gˣ ≡ h (mod p), recorriendo las potencias de g; ``None`` si h ∉ ⟨g⟩.
    O(r) multiplicaciones."""
    g, h, p = _int("generator", generator), _int("target", target), _int("prime", prime)
    _check_group(g, h, p)
    value, exponent = 1, 0
    while True:
        if value == h:
            return exponent
        value = value * g % p
        exponent += 1
        if value == 1:
            return None


def discrete_log_bsgs(generator: int, target: int, prime: int) -> int | None:
    """Menor x ≥ 0 con gˣ ≡ h (mod p) por paso de bebé, paso de gigante (Shanks, 1971);
    ``None`` si h ∉ ⟨g⟩. O(√r) multiplicaciones y memoria, con r el orden de g."""
    g, h, p = _int("generator", generator), _int("target", target), _int("prime", prime)
    _check_group(g, h, p)
    order = multiplicative_order(g, p)
    m = math.isqrt(order - 1) + 1
    baby: dict[int, int] = {}
    value = 1
    for j in range(m):
        baby.setdefault(value, j)
        value = value * g % p
    giant = mod_pow(mod_inverse(g, p), m, p)
    gamma = h
    for i in range(m):
        j = baby.get(gamma)
        if j is not None:
            return i * m + j
        gamma = gamma * giant % p
    return None


# --- Instancia -----------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class DiscreteLogInstance:
    """Logaritmo de ``target`` en base ``generator`` módulo ``prime``, con ``exponent_qubits``
    qubits en cada registro de exponente."""

    prime: int
    generator: int
    target: int
    exponent_qubits: int

    def __post_init__(self) -> None:
        p = _int("prime", self.prime)
        g = _int("generator", self.generator)
        h = _int("target", self.target)
        t = _int("exponent_qubits", self.exponent_qubits)
        if not 3 <= p <= MAX_PRIME or not is_prime(p):
            raise ValueError(f"discrete_log.v1 admite p primo entre 3 y {MAX_PRIME}; recibido {p}")
        if not 1 < g < p:
            raise ValueError(f"el generador debe cumplir 1 < g < p; recibido g = {g}, p = {p}")
        if not 1 <= h < p:
            raise ValueError(f"h debe estar en [1, p); recibido {h}")
        if not 1 <= t <= MAX_EXPONENT_QUBITS:
            raise ValueError(
                f"exponent_qubits debe estar entre 1 y {MAX_EXPONENT_QUBITS}; recibido {t}"
            )
        if discrete_log_brute_force(g, h, p) is None:
            raise ValueError(f"h = {h} no pertenece al subgrupo generado por g = {g} módulo {p}")

    @property
    def work_bits(self) -> int:
        """n: bits del registro de trabajo (p < 2ⁿ)."""
        return self.prime.bit_length()

    @property
    def num_qubits(self) -> int:
        return 2 * self.exponent_qubits + 2 * self.work_bits + 2

    @property
    def order(self) -> int:
        """Orden r de g (tamaño del grupo ⟨g⟩), del oráculo clásico de #38."""
        return multiplicative_order(self.generator, self.prime)

    @property
    def logarithm(self) -> int:
        """x en [0, r) con gˣ ≡ h, verificado por dos algoritmos clásicos independientes."""
        brute = discrete_log_brute_force(self.generator, self.target, self.prime)
        bsgs = discrete_log_bsgs(self.generator, self.target, self.prime)
        if brute is None or brute != bsgs:  # pragma: no cover - los dos algoritmos son exactos
            raise RuntimeError(f"fuerza bruta ({brute}) y BSGS ({bsgs}) no coinciden")
        return brute

    @property
    def is_generator_of_group(self) -> bool:
        """``True`` si g genera todo (Z/pZ)* (r = p - 1)."""
        return self.order == self.prime - 1

    @property
    def layout(self) -> Layout:
        """Registros de la IR; ``counting`` reúne los dos registros de exponente (a y luego b)."""
        t, n = self.exponent_qubits, self.work_bits
        return Layout(
            counting=tuple(range(2 * t)),
            work=tuple(range(2 * t, 2 * t + n)),
            accumulator=tuple(range(2 * t + n, 2 * t + 2 * n + 1)),
            ancilla=2 * t + 2 * n + 1,
        )

    @property
    def name(self) -> str:
        return f"dlp_p{self.prime}_g{self.generator}_h{self.target}_t{self.exponent_qubits}"

    def to_params(self) -> dict[str, JSONValue]:
        return {
            "p": self.prime,
            "g": self.generator,
            "h": self.target,
            "exponent_qubits": self.exponent_qubits,
        }

    @classmethod
    def from_params(cls, params: Params) -> DiscreteLogInstance:
        return cls(
            _int_param(params, "p"),
            _int_param(params, "g"),
            _int_param(params, "h"),
            _int_param(params, "exponent_qubits"),
        )


def _int_param(params: Params, key: str) -> int:
    value = params.get(key)
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(
            "discrete_log.v1 necesita los parámetros enteros p, g, h y exponent_qubits"
        )
    return value


def synthetic_instance(
    prime: int, generator: int, exponent_qubits: int, seed: int
) -> DiscreteLogInstance:
    """Instancia sintética: x en [1, r) derivado de ``seed`` con BLAKE2b (:func:`derive_seed`)
    y h = gˣ mod p. El circuito solo recibe h, nunca x."""
    p, g, s = _int("prime", prime), _int("generator", generator), _int("seed", seed)
    if not 0 <= s < _SEED_LIMIT:
        raise ValueError(f"semilla fuera de [0, 2**64): {s}")
    if not 3 <= p <= MAX_PRIME or not is_prime(p) or not 1 < g < p:
        raise ValueError(f"se necesita p primo entre 3 y {MAX_PRIME} y 1 < g < p")
    order = multiplicative_order(g, p)
    x = 1 + derive_seed(s, EXPERIMENT_ID, p, g) % (order - 1) if order > 2 else 1
    return DiscreteLogInstance(p, g, mod_pow(g, x, p), exponent_qubits)


# --- Circuito ------------------------------------------------------------------------------


def discrete_log_circuit(instance: DiscreteLogInstance) -> Circuit:
    """Circuito completo: H en los dos registros de exponente, trabajo = 1, U_g^(2^j) y
    U_h^(2^j) controlados, QFT inversa de cada registro y medida (bit clásico j = qubit j)."""
    layout = instance.layout
    t, p = instance.exponent_qubits, instance.prime
    exponent_a = layout.counting[:t]
    exponent_b = layout.counting[t:]
    builder = CircuitBuilder(instance.num_qubits, 2 * t, name=instance.name)
    for qubit in layout.counting:
        builder.h(qubit)
    builder.x(layout.work[0])
    ops: list[Operation] = []
    for base, register in ((instance.generator, exponent_a), (instance.target, exponent_b)):
        for j, control in enumerate(register):
            ops += controlled_multiplication(mod_pow(base, 2**j, p), p, control, layout)
    for register in (exponent_a, exponent_b):
        ops += inverse_operations(qft_operations(tuple(reversed(register))))
    for op in ops:
        builder.gate(op.gate, *op.qubits, params=op.params)
    for j, qubit in enumerate(layout.counting):
        builder.measure(qubit, j)
    return builder.build()


# --- Teoría y posprocesado -----------------------------------------------------------------


def split_outcome(outcome: str, exponent_qubits: int) -> tuple[int, int]:
    """(c, d) de una cadena de 2t bits: los t primeros son c y los t últimos d."""
    t = exponent_qubits
    if len(outcome) != 2 * t or set(outcome) - {"0", "1"}:
        raise ValueError(f"la cadena debe tener {2 * t} bits")
    return int(outcome[:t], 2), int(outcome[t:], 2)


def _class_sums(order: int, q: int) -> list[list[complex]]:
    """S[a₀][c] = Σ_{a<Q, a≡a₀ (mod r)} ω^(a·c), con ω = e^(2πi/Q), en forma cerrada."""
    table: list[list[complex]] = []
    for residue in range(order):
        terms = 0 if residue >= q else (q - 1 - residue) // order + 1
        row: list[complex] = []
        for c in range(q):
            step = order * c % q
            if terms == 0:
                total = 0j
            elif step == 0:
                total = complex(terms)
            else:
                w = cmath.exp(2j * math.pi * step / q)
                total = (1 - w**terms) / (1 - w)
            row.append(cmath.exp(2j * math.pi * (residue * c % q) / q) * total)
        table.append(row)
    return table


def logarithm_distribution(order: int, logarithm: int, exponent_qubits: int) -> dict[str, float]:
    """Distribución exacta de los dos registros de exponente (cadenas de 2t bits, c y luego d)
    para cualquier grupo cíclico de orden r en el que el registro de trabajo acaba en el elemento
    de índice a + x·b: gᵃ·hᵇ en (Z/pZ)* o aP + bQ en una curva elíptica (#41).

    Antes de la QFT inversa el estado es Q⁻¹ Σ_{a,b} |a⟩|b⟩|e_{(a + x·b) mod r}⟩, con los e_k
    ortogonales, así que P(c, d) = Q⁻⁴ Σ_{k<r} |Σ_{β<r} S[β][d]·S[(k - x·β) mod r][c]|², con S las
    sumas por clase de residuo de :func:`_class_sums`.
    """
    r = _int("order", order)
    x = _int("logarithm", logarithm)
    t = _int("exponent_qubits", exponent_qubits)
    if r < 1 or not 0 <= x < r:
        raise ValueError(f"se necesita r ≥ 1 y x en [0, r); recibido r = {r}, x = {x}")
    if t < 1:
        raise ValueError(f"exponent_qubits debe ser ≥ 1; recibido {t}")
    q = 2**t
    sums = _class_sums(r, q)
    residues = list(range(min(r, q)))
    shifts = [[(k - x * beta) % r for beta in residues] for k in range(r)]
    norm = float(q) ** 4
    probabilities: dict[str, float] = {}
    for c in range(q):
        column = [sums[a0][c] for a0 in range(r)]
        for d in range(q):
            weights = [sums[beta][d] for beta in residues]
            total = 0.0
            for k in range(r):
                row = shifts[k]
                amplitude = sum(
                    (weights[i] * column[row[i]] for i in range(len(residues))), start=0j
                )
                total += amplitude.real**2 + amplitude.imag**2
            p = total / norm
            if p > _ZERO_CUTOFF:
                probabilities[format(c, f"0{t}b") + format(d, f"0{t}b")] = p
    return probabilities


def ideal_distribution(instance: DiscreteLogInstance) -> dict[str, float]:
    """Distribución exacta de los dos registros de exponente (cadenas de 2t bits, c y luego d).

    Antes de la QFT inversa el estado es Q⁻¹ Σ_{a,b} |a⟩|b⟩|g^(a+x·b)⟩: es
    :func:`logarithm_distribution` con el orden r de g. Usa x (la respuesta) solo para verificar.
    """
    return logarithm_distribution(instance.order, instance.logarithm, instance.exponent_qubits)


def _rounded_ratio(value: int, order: int, q: int) -> int:
    """round(value·r/Q) mod r con aritmética entera (las mitades redondean hacia arriba)."""
    return (2 * value * order + q) // (2 * q) % order


def recover_logarithm(instance: DiscreteLogInstance, c: int, d: int) -> int | None:
    """Posprocesado de Shor de una medida (c, d): s = round(c·r/Q), m = round(d·r/Q); si
    mcd(s, r) = 1 devuelve x̂ = m·s⁻¹ mod r cuando g^x̂ ≡ h (mod p), y si no ``None``."""
    return _recover(instance, c, d, instance.order)


def candidate_logarithm(c: int, d: int, order: int, exponent_qubits: int) -> int | None:
    """Candidato de Shor de una medida (c, d), sin verificar: s = round(c·r/Q) mod r,
    m = round(d·r/Q) mod r y, si mcd(s, r) = 1, x̂ = m·s⁻¹ mod r; ``None`` si mcd(s, r) > 1.
    Sirve para cualquier grupo cíclico de orden r conocido (#41)."""
    r = _int("order", order)
    t = _int("exponent_qubits", exponent_qubits)
    if r < 1 or t < 1:
        raise ValueError(f"se necesita r ≥ 1 y t ≥ 1; recibido r = {r}, t = {t}")
    q = 2**t
    if not 0 <= _int("c", c) < q or not 0 <= _int("d", d) < q:
        raise ValueError(f"c y d deben estar en [0, {q})")
    s = _rounded_ratio(c, r, q)
    m = _rounded_ratio(d, r, q)
    if math.gcd(s, r) != 1:
        return None
    return m * mod_inverse(s, r) % r


def _recover(instance: DiscreteLogInstance, c: int, d: int, order: int) -> int | None:
    candidate = candidate_logarithm(c, d, order, instance.exponent_qubits)
    if candidate is None:
        return None
    return (
        candidate
        if mod_pow(instance.generator, candidate, instance.prime) == instance.target
        else None
    )


def _recovers(instance: DiscreteLogInstance, outcome: str, order: int, x: int) -> bool:
    c, d = split_outcome(outcome, instance.exponent_qubits)
    return _recover(instance, c, d, order) == x


def success_probability(instance: DiscreteLogInstance) -> float:
    """Probabilidad teórica de que una medida devuelva x tras el posprocesado."""
    order, x = instance.order, instance.logarithm
    return sum(
        p
        for outcome, p in ideal_distribution(instance).items()
        if _recovers(instance, outcome, order, x)
    )


def success_test(
    instance: DiscreteLogInstance,
    counts: Mapping[str, int],
    confidence: float = DEFAULT_CONFIDENCE,
) -> SuccessTest:
    """Cuenta los disparos cuyo posprocesado da x y los compara con la región de aceptación
    binomial de la probabilidad teórica."""
    shots = sum(counts.values())
    if shots < 1:
        raise ValueError("sin disparos")
    if any(len(outcome) != 2 * instance.exponent_qubits for outcome in counts):
        raise ValueError(f"las cadenas deben tener {2 * instance.exponent_qubits} bits")
    order, x = instance.order, instance.logarithm
    successes = sum(c for o, c in counts.items() if _recovers(instance, o, order, x))
    theoretical = success_probability(instance)
    return SuccessTest(
        shots=shots,
        successes=successes,
        theoretical=theoretical,
        region=acceptance_region(shots, theoretical, confidence),
        confidence=confidence,
    )


# --- Recursos ------------------------------------------------------------------------------


def resources(instance: DiscreteLogInstance, circuit: Circuit | None = None) -> ResourceReport:
    """Qubits, profundidad y puertas del circuito de :func:`discrete_log_circuit`.
    ``counting_qubits`` cuenta los dos registros de exponente (2t)."""
    built = circuit if circuit is not None else discrete_log_circuit(instance)
    n = instance.work_bits
    return ResourceReport(
        construction=CONSTRUCTION,
        num_qubits=built.num_qubits,
        counting_qubits=2 * instance.exponent_qubits,
        work_qubits=n,
        accumulator_qubits=n + 1,
        ancilla_qubits=1,
        depth=built.depth(),
        gate_counts=built.count_ops(),
    )


# --- Casos en TOML -------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class ExperimentCase:
    """Un caso del experimento: instancia sintética, su semilla, shots y motores."""

    instance: DiscreteLogInstance
    seed: int
    shots: int
    engines: tuple[str, ...]


def load_cases(text: str) -> tuple[ExperimentCase, ...]:
    """Lee los casos de un TOML como ``experiments/discrete_log.toml``.

    Formato: una tabla ``[experiment]`` con ``id = "discrete_log.v1"`` y tablas ``[[case]]`` con
    ``p``, ``g``, ``seed``, ``exponent_qubits``, ``shots`` y, opcionalmente, ``engines`` (por
    defecto ``["reference"]``). h se deriva de la semilla con :func:`synthetic_instance`.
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
        unknown = set(raw) - {"p", "g", "seed", "exponent_qubits", "shots", "engines"}
        if unknown:
            raise ValueError(f"case[{i}]: claves desconocidas {sorted(unknown)}")
        values: dict[str, int] = {}
        for key in ("p", "g", "seed", "exponent_qubits", "shots"):
            value = raw.get(key)
            if isinstance(value, bool) or not isinstance(value, int):
                raise ValueError(f"case[{i}]: {key} debe ser un entero")
            values[key] = value
        if values["shots"] < 1:
            raise ValueError(f"case[{i}]: shots debe ser un entero ≥ 1")
        instance = synthetic_instance(
            values["p"], values["g"], values["exponent_qubits"], values["seed"]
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


class DiscreteLogExperiment:
    """Implementa :class:`umbral.core.contracts.Experiment`.

    ``validate`` acepta una simulación exacta (probabilidades iguales a la distribución teórica
    con tolerancia 1e-6) o cuentas (tasa de recuperación de x dentro de la región de aceptación
    al 99 % de la probabilidad teórica).
    """

    @property
    def id(self) -> str:
        return EXPERIMENT_ID

    @property
    def question(self) -> str:
        return (
            "¿Con qué probabilidad recupera el algoritmo de Shor el logaritmo discreto x de "
            "h = g^x módulo p con un circuito de exponenciación genérico, y coincide con la "
            "teórica?"
        )

    def parameters_schema(self) -> Mapping[str, JSONValue]:
        return {
            "type": "object",
            "additionalProperties": False,
            "required": ["p", "g", "h", "exponent_qubits"],
            "properties": {
                "p": {"type": "integer", "minimum": 3, "maximum": MAX_PRIME},
                "g": {"type": "integer", "minimum": 2},
                "h": {"type": "integer", "minimum": 1},
                "exponent_qubits": {
                    "type": "integer",
                    "minimum": 1,
                    "maximum": MAX_EXPONENT_QUBITS,
                },
            },
        }

    def build(self, params: Params) -> Circuit:
        return discrete_log_circuit(DiscreteLogInstance.from_params(params))

    def validate(self, params: Params, output: EngineOutput) -> Verdict:
        instance = DiscreteLogInstance.from_params(params)
        x, r = instance.logarithm, instance.order
        if output.probabilities is not None:
            ideal = ideal_distribution(instance)
            keys = set(ideal) | set(output.probabilities)
            error = max(abs(output.probabilities.get(k, 0.0) - ideal.get(k, 0.0)) for k in keys)
            p = success_probability(instance)
            if error <= _PROBABILITY_TOLERANCE:
                return Verdict(
                    "pass",
                    f"distribución teórica reproducida (x = {x}, r = {r}, P(éxito) = {p:.4f})",
                    error,
                )
            return Verdict("fail", f"la distribución difiere de la teórica (x = {x})", error)
        counts = output.counts
        if counts is None:  # pragma: no cover - EngineOutput exige probabilidades o cuentas
            return Verdict("inconclusive", "salida sin probabilidades ni cuentas")
        test = success_test(instance, counts)
        detail = (
            f"x = {x}, r = {r}: éxito {test.successes}/{test.shots} = {test.rate:.4f}, teórico "
            f"{test.theoretical:.4f}, región de aceptación al {test.confidence * 100:g} % "
            f"[{test.region[0]}, {test.region[1]}]"
        )
        error = abs(test.rate - test.theoretical)
        if test.consistent:
            return Verdict("pass", detail, error)
        return Verdict("fail", detail, error)
