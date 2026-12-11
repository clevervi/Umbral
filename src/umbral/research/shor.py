"""Experimento ``shor_order.v1``: búsqueda de orden de Shor con aritmética genérica (#39).

Pregunta: dado un módulo N y una base a coprima con N, ¿con qué probabilidad devuelve la
estimación de fase (QPE) el orden r de a módulo N, y coincide la tasa observada con la teórica?

**Circuito genérico, no compilado.** La exponenciación modular se construye con la aritmética
de Beauregard (*QIC* 3(2), 2003, arXiv:quant-ph/0205095), que sirve para cualquier x del
registro de trabajo y no usa el orden: los únicos datos clásicos que entran en el circuito son N,
las potencias a^(2^j) mod N y sus inversos, que un compilador calcula en tiempo polinómico. No se
eliminan las multiplicaciones que resultan ser la identidad ni se restringe el registro a la
órbita de 1, los atajos que según Smolin, Smith y Vargo (*Nature* 499, 163, 2013) convierten una
«factorización» en una demostración que ya conoce la respuesta. Sí se omiten las rotaciones de
ángulo nulo, que son la identidad para cualquier entrada.

Registros (índices big-endian de la IR, ``t`` qubits de conteo y n = bits de N):

- conteo, qubits ``0 … t-1``: el qubit j controla U^(2^j), con U|x⟩ = |a·x mod N⟩. Tras la
  QFT inversa, el qubit j guarda el bit ``t-1-j`` del resultado ``y``, así que la cadena medida
  (bit clásico j = qubit j) se lee directamente como ``y`` en binario;
- trabajo x, n qubits, ``x[i]`` con peso 2^i, iniciado en |1⟩;
- acumulador b, n + 1 qubits (el bit extra detecta el desbordamiento), iniciado en |0⟩;
- un ancilla, que vuelve a |0⟩ tras cada suma modular.

Son t + 2n + 2 qubits. Cada U^(2^j) controlado es CMULT(a^(2^j)), n puertas ``cswap`` y
CMULT(a^(-2^j))†; cada CMULT hace n sumas modulares en el espacio de Fourier (sumador de
Draper, *arXiv*:quant-ph/0008033), y cada suma modular con dos controles usa cuatro QFT de n + 1
qubits. Las fases con dos controles se descomponen en tres ``cp`` y dos ``cx``.

La distribución teórica de ``y`` se calcula en forma cerrada con el orden que da
:func:`umbral.research.arithmetic.multiplicative_order` (el oráculo de #38), y el posprocesado
clásico (fracciones continuas) es :func:`recover_order`.
"""

from __future__ import annotations

import math
import tomllib
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Final, Literal, cast

from umbral.core.contracts import EngineOutput, JSONValue, Params, Verdict
from umbral.engines.ir import Circuit, CircuitBuilder, Operation
from umbral.research.arithmetic import (
    convergent_denominators,
    egcd,
    mod_inverse,
    mod_pow,
    multiplicative_order,
)

__all__ = [
    "CONSTRUCTION",
    "DEFAULT_CONFIDENCE",
    "EXPERIMENT_ID",
    "MAX_COUNTING_QUBITS",
    "MAX_MODULUS",
    "ExperimentCase",
    "Layout",
    "OrderFindingInstance",
    "ResourceReport",
    "ShorOrderExperiment",
    "SuccessTest",
    "acceptance_region",
    "factors_from_order",
    "ideal_distribution",
    "load_cases",
    "modular_multiplication_circuit",
    "order_finding_circuit",
    "recover_order",
    "resources",
    "success_probability",
    "success_test",
]

EXPERIMENT_ID: Final = "shor_order.v1"

CONSTRUCTION: Final[Literal["generic", "compiled"]] = "generic"
"""Cómo se construye la exponenciación modular: ``generic`` (aritmética reversible válida para
cualquier entrada, sin conocer el orden) o ``compiled`` (circuito reducido con la respuesta).
Este módulo solo construye circuitos genéricos."""

MAX_MODULUS: Final = 4095
"""Tope de N (12 bits): el circuito tiene O(t·n³) puertas y estas instancias son de juguete."""

MAX_COUNTING_QUBITS: Final = 16

DEFAULT_CONFIDENCE: Final = 0.99
"""Nivel de la región de aceptación de la tasa de éxito con shots (criterio de #39)."""

_PROBABILITY_TOLERANCE: Final = 1e-6
"""Error absoluto admitido por probabilidad al validar una simulación exacta."""

_ZERO_CUTOFF: Final = 1e-15


# --- Instancia y registros -----------------------------------------------------------------


def _int(name: str, value: object) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise TypeError(f"{name} debe ser int; recibido {type(value).__name__}")
    return value


@dataclass(frozen=True, slots=True)
class Layout:
    """Qubits de cada registro (índices de la IR)."""

    counting: tuple[int, ...]
    work: tuple[int, ...]
    accumulator: tuple[int, ...]
    ancilla: int

    @property
    def num_qubits(self) -> int:
        return len(self.counting) + len(self.work) + len(self.accumulator) + 1


@dataclass(frozen=True, slots=True)
class OrderFindingInstance:
    """Orden de ``base`` módulo ``modulus`` con ``counting_qubits`` qubits de conteo."""

    modulus: int
    base: int
    counting_qubits: int

    def __post_init__(self) -> None:
        n = _int("modulus", self.modulus)
        a = _int("base", self.base)
        t = _int("counting_qubits", self.counting_qubits)
        if not 3 <= n <= MAX_MODULUS:
            raise ValueError(f"shor_order.v1 admite N entre 3 y {MAX_MODULUS}; recibido {n}")
        if not 1 < a < n:
            raise ValueError(f"la base debe cumplir 1 < a < N; recibido a = {a}, N = {n}")
        if egcd(a, n)[0] != 1:
            raise ValueError(f"a = {a} no es coprimo con N = {n}: el orden no existe")
        if not 1 <= t <= MAX_COUNTING_QUBITS:
            raise ValueError(
                f"counting_qubits debe estar entre 1 y {MAX_COUNTING_QUBITS}; recibido {t}"
            )

    @property
    def work_bits(self) -> int:
        """n: bits del registro de trabajo (N < 2ⁿ)."""
        return self.modulus.bit_length()

    @property
    def num_qubits(self) -> int:
        return self.counting_qubits + 2 * self.work_bits + 2

    @property
    def order(self) -> int:
        """Orden r de a módulo N, del oráculo clásico de #38 (solo para verificar)."""
        return multiplicative_order(self.base, self.modulus)

    @property
    def layout(self) -> Layout:
        t, n = self.counting_qubits, self.work_bits
        return Layout(
            counting=tuple(range(t)),
            work=tuple(range(t, t + n)),
            accumulator=tuple(range(t + n, t + 2 * n + 1)),
            ancilla=t + 2 * n + 1,
        )

    @property
    def name(self) -> str:
        return f"shor_order_N{self.modulus}_a{self.base}_t{self.counting_qubits}"

    def to_params(self) -> dict[str, JSONValue]:
        return {"N": self.modulus, "a": self.base, "counting_qubits": self.counting_qubits}

    @classmethod
    def from_params(cls, params: Params) -> OrderFindingInstance:
        return cls(
            _int_param(params, "N"), _int_param(params, "a"), _int_param(params, "counting_qubits")
        )


def _int_param(params: Params, key: str) -> int:
    value = params.get(key)
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError("shor_order.v1 necesita los parámetros enteros N, a y counting_qubits")
    return value


# --- Bloques del circuito ------------------------------------------------------------------

_SELF_INVERSE: Final = frozenset({"h", "x", "cx", "ccx", "cswap", "swap"})
_PHASE_GATES: Final = frozenset({"p", "cp", "rz"})


def _inverse(ops: Sequence[Operation]) -> list[Operation]:
    """Inversa de una secuencia: orden inverso y cada puerta invertida."""
    inverse: list[Operation] = []
    for op in reversed(ops):
        if op.gate in _PHASE_GATES:
            inverse.append(Operation(op.gate, op.qubits, tuple(-p for p in op.params)))
        elif op.gate in _SELF_INVERSE:
            inverse.append(op)
        else:  # pragma: no cover - los bloques de este módulo solo usan las puertas de arriba
            raise ValueError(f"sin inversa definida para {op.gate}")
    return inverse


def _qft(register: Sequence[int]) -> list[Operation]:
    """QFT sin intercambios finales. Si el qubit k del registro guarda el bit k (peso 2^k) de
    un entero b, al terminar está en |0⟩ + e^(2πi·b/2^(k+1))|1⟩."""
    ops: list[Operation] = []
    for k in range(len(register) - 1, -1, -1):
        ops.append(Operation("h", (register[k],)))
        for j in range(k - 1, -1, -1):
            ops.append(
                Operation("cp", (register[j], register[k]), (2 * math.pi / 2 ** (k - j + 1),))
            )
    return ops


def _angle(constant: int, k: int) -> float:
    """Fase que suma ``constant`` al qubit k de un registro en el espacio de Fourier, en
    (-π, π]; 0 si la rotación es la identidad."""
    period = 2 ** (k + 1)
    residue = constant % period
    if residue == 0:
        return 0.0
    if 2 * residue > period:
        residue -= period
    return 2 * math.pi * residue / period


def _ccp(theta: float, c1: int, c2: int, target: int) -> list[Operation]:
    """Fase θ en |111⟩ con tres ``cp`` y dos ``cx``: θ/2·(c2 + c1 - c1⊕c2) = θ·c1·c2."""
    return [
        Operation("cp", (c2, target), (theta / 2,)),
        Operation("cx", (c1, c2)),
        Operation("cp", (c2, target), (-theta / 2,)),
        Operation("cx", (c1, c2)),
        Operation("cp", (c1, target), (theta / 2,)),
    ]


def _phase_add(
    constant: int, register: Sequence[int], controls: Sequence[int] = ()
) -> list[Operation]:
    """φADD(c) de Draper: suma la constante clásica ``c`` (mod 2^len) a un registro que está en
    el espacio de Fourier, con cero, uno o dos controles."""
    ops: list[Operation] = []
    for k, qubit in enumerate(register):
        theta = _angle(constant, k)
        if theta == 0.0:
            continue
        if not controls:
            ops.append(Operation("p", (qubit,), (theta,)))
        elif len(controls) == 1:
            ops.append(Operation("cp", (controls[0], qubit), (theta,)))
        else:
            ops.extend(_ccp(theta, controls[0], controls[1], qubit))
    return ops


def _modular_add(
    constant: int, modulus: int, accumulator: Sequence[int], ancilla: int, controls: Sequence[int]
) -> list[Operation]:
    """φADD(c)MOD(N) de Beauregard con dos controles: |b⟩ → |(b + c) mod N⟩ en el espacio de
    Fourier si ambos controles valen 1 (requiere b < N y c < N); el ancilla vuelve a |0⟩."""
    msb = accumulator[-1]
    ops = _phase_add(constant, accumulator, controls)
    ops += _inverse(_phase_add(modulus, accumulator))
    ops += _inverse(_qft(accumulator))
    ops.append(Operation("cx", (msb, ancilla)))
    ops += _qft(accumulator)
    ops += _phase_add(modulus, accumulator, (ancilla,))
    ops += _inverse(_phase_add(constant, accumulator, controls))
    ops += _inverse(_qft(accumulator))
    ops += [Operation("x", (msb,)), Operation("cx", (msb, ancilla)), Operation("x", (msb,))]
    ops += _qft(accumulator)
    ops += _phase_add(constant, accumulator, controls)
    return ops


def _multiply_add(multiplier: int, modulus: int, control: int, layout: Layout) -> list[Operation]:
    """CMULT(m)MOD(N): |c⟩|x⟩|b⟩ → |c⟩|x⟩|(b + c·m·x) mod N⟩."""
    ops = _qft(layout.accumulator)
    for i, qubit in enumerate(layout.work):
        addend = (multiplier << i) % modulus
        ops += _modular_add(addend, modulus, layout.accumulator, layout.ancilla, (control, qubit))
    ops += _inverse(_qft(layout.accumulator))
    return ops


def _controlled_multiply(
    multiplier: int, modulus: int, control: int, layout: Layout
) -> list[Operation]:
    """U_m controlado: |c⟩|x⟩|0⟩ → |c⟩|m^c·x mod N⟩|0⟩ para todo x < N."""
    ops = _multiply_add(multiplier, modulus, control, layout)
    for i, qubit in enumerate(layout.work):
        ops.append(Operation("cswap", (control, qubit, layout.accumulator[i])))
    ops += _inverse(_multiply_add(mod_inverse(multiplier, modulus), modulus, control, layout))
    return ops


def modular_multiplication_circuit(
    modulus: int, multiplier: int, value: int, *, control: bool = True
) -> Circuit:
    """U_m controlado aplicado al estado base |c⟩|x⟩|0⟩|0⟩, sin registro de conteo.

    Sirve para comprobar sobre estados base que la multiplicación modular es genérica: para todo
    x < N debe dejar |c⟩|m^c·x mod N⟩|0⟩|0⟩. Qubits: control 0, trabajo ``1 … n`` (bit i en el
    qubit 1 + i), acumulador ``n+1 … 2n+1`` y ancilla ``2n+2``.
    """
    n_mod = _int("modulus", modulus)
    m = _int("multiplier", multiplier)
    x = _int("value", value)
    if not 3 <= n_mod <= MAX_MODULUS:
        raise ValueError(f"N debe estar entre 3 y {MAX_MODULUS}; recibido {n_mod}")
    if not 1 <= m < n_mod or egcd(m, n_mod)[0] != 1:
        raise ValueError(f"el multiplicador debe ser coprimo con N y estar en [1, N); recibido {m}")
    if not 0 <= x < n_mod:
        raise ValueError(f"x debe estar en [0, N); recibido {x}")
    n = n_mod.bit_length()
    layout = Layout(
        counting=(0,),
        work=tuple(range(1, n + 1)),
        accumulator=tuple(range(n + 1, 2 * n + 2)),
        ancilla=2 * n + 2,
    )
    builder = CircuitBuilder(layout.num_qubits, name=f"cmult_N{n_mod}_m{m}_x{x}")
    if control:
        builder.x(0)
    for i, qubit in enumerate(layout.work):
        if (x >> i) & 1:
            builder.x(qubit)
    for op in _controlled_multiply(m, n_mod, 0, layout):
        builder.gate(op.gate, *op.qubits, params=op.params)
    return builder.build()


def order_finding_circuit(instance: OrderFindingInstance) -> Circuit:
    """Circuito completo: H en el conteo, x = 1, U^(2^j) controlados, QFT inversa y medida del
    registro de conteo (bit clásico j = qubit de conteo j; la cadena se lee como ``y``)."""
    layout = instance.layout
    t = instance.counting_qubits
    builder = CircuitBuilder(instance.num_qubits, t, name=instance.name)
    for qubit in layout.counting:
        builder.h(qubit)
    builder.x(layout.work[0])
    ops: list[Operation] = []
    for j, control in enumerate(layout.counting):
        multiplier = mod_pow(instance.base, 2**j, instance.modulus)
        ops += _controlled_multiply(multiplier, instance.modulus, control, layout)
    ops += _inverse(_qft(tuple(reversed(layout.counting))))
    for op in ops:
        builder.gate(op.gate, *op.qubits, params=op.params)
    for j, qubit in enumerate(layout.counting):
        builder.measure(qubit, j)
    return builder.build()


# --- Teoría y posprocesado -----------------------------------------------------------------


def _geometric_power(terms: int, numerator: int, denominator: int) -> float:
    """|Σ_{j<terms} e^(2πi·j·numerator/denominator)|²."""
    if terms == 0:
        return 0.0
    residue = numerator % denominator
    if residue == 0:
        return float(terms * terms)
    x = math.pi * residue / denominator
    return (math.sin(terms * x) / math.sin(x)) ** 2


def ideal_distribution(instance: OrderFindingInstance) -> dict[str, float]:
    """Distribución exacta del registro de conteo (cadenas de t bits que se leen como ``y``).

    Con Q = 2^t y r el orden, el estado antes de la QFT inversa es Σ_k |k⟩|a^k mod N⟩/√Q, y
    P(y) = Q⁻² Σ_{k₀<r} |Σ_{j<m(k₀)} e^(2πi·j·r·y/Q)|², con m(k₀) los k < Q congruentes con k₀
    módulo r. Cada suma geométrica tiene forma cerrada.
    """
    t = instance.counting_qubits
    q = 2**t
    r = instance.order
    blocks, remainder = divmod(q, r)
    probabilities: dict[str, float] = {}
    for y in range(q):
        total = remainder * _geometric_power(blocks + 1, r * y, q)
        total += (r - remainder) * _geometric_power(blocks, r * y, q)
        p = total / (q * q)
        if p > _ZERO_CUTOFF:
            probabilities[format(y, f"0{t}b")] = p
    return probabilities


def recover_order(y: int, counting_qubits: int, modulus: int, base: int) -> int | None:
    """Posprocesado clásico de Shor: el menor denominador d de los convergentes de y/2^t con
    d < N y a^d ≡ 1 (mod N), o ``None`` si no hay ninguno."""
    for d in convergent_denominators(y, 2**counting_qubits, modulus - 1):
        if mod_pow(base, d, modulus) == 1:
            return d
    return None


def _is_success(instance: OrderFindingInstance, outcome: str, order: int) -> bool:
    found = recover_order(
        int(outcome, 2), instance.counting_qubits, instance.modulus, instance.base
    )
    return found == order


def success_probability(instance: OrderFindingInstance) -> float:
    """Probabilidad teórica de que una medida devuelva el orden exacto tras el posprocesado."""
    order = instance.order
    return sum(
        p
        for outcome, p in ideal_distribution(instance).items()
        if _is_success(instance, outcome, order)
    )


def factors_from_order(modulus: int, base: int, order: int) -> tuple[int, int] | None:
    """Paso clásico final de Shor: si r es par y a^(r/2) ≢ -1 (mod N), mcd(a^(r/2) ± 1, N)
    da un factor no trivial. Devuelve ``(p, N/p)`` con p ≤ N/p, o ``None``."""
    if order % 2:
        return None
    half = mod_pow(base, order // 2, modulus)
    if half == modulus - 1:
        return None
    for candidate in (half - 1, half + 1):
        p = math.gcd(candidate, modulus)
        if 1 < p < modulus:
            return (min(p, modulus // p), max(p, modulus // p))
    return None  # pragma: no cover - con a^(r/2) ≢ ±1 siempre hay factor (r es el orden)


# --- Criterio con shots --------------------------------------------------------------------


def _log_binomial_pmf(k: int, shots: int, p: float) -> float:
    if p == 0.0:
        return 0.0 if k == 0 else -math.inf
    if p == 1.0:
        return 0.0 if k == shots else -math.inf
    return (
        math.lgamma(shots + 1)
        - math.lgamma(k + 1)
        - math.lgamma(shots - k + 1)
        + k * math.log(p)
        + (shots - k) * math.log1p(-p)
    )


def acceptance_region(
    shots: int, p: float, confidence: float = DEFAULT_CONFIDENCE
) -> tuple[int, int]:
    """Región de aceptación binomial exacta y central: el ``[lo, hi]`` más estrecho con
    P(X < lo) ≤ (1 - confidence)/2 y P(X > hi) ≤ (1 - confidence)/2 para X ~ Bin(shots, p)."""
    if shots < 1:
        raise ValueError("shots debe ser ≥ 1")
    if not 0.0 <= p <= 1.0:
        raise ValueError(f"probabilidad fuera de [0, 1]: {p}")
    if not 0.0 < confidence < 1.0:
        raise ValueError(f"confidence debe estar en (0, 1); recibido {confidence}")
    tail = (1.0 - confidence) / 2
    pmf = [math.exp(_log_binomial_pmf(k, shots, p)) for k in range(shots + 1)]
    lo, below = 0, 0.0
    while lo < shots and below + pmf[lo] <= tail:
        below += pmf[lo]
        lo += 1
    hi, above = shots, 0.0
    while hi > 0 and above + pmf[hi] <= tail:
        above += pmf[hi]
        hi -= 1
    return lo, hi


@dataclass(frozen=True, slots=True)
class SuccessTest:
    """Tasa de éxito observada frente a la teórica, con su región de aceptación."""

    shots: int
    successes: int
    theoretical: float
    region: tuple[int, int]
    confidence: float

    @property
    def rate(self) -> float:
        return self.successes / self.shots

    @property
    def consistent(self) -> bool:
        return self.region[0] <= self.successes <= self.region[1]


def success_test(
    instance: OrderFindingInstance,
    counts: Mapping[str, int],
    confidence: float = DEFAULT_CONFIDENCE,
) -> SuccessTest:
    """Cuenta los disparos cuyo posprocesado da el orden exacto y los compara con la región de
    aceptación de la probabilidad teórica."""
    t = instance.counting_qubits
    shots = sum(counts.values())
    if shots < 1:
        raise ValueError("sin disparos")
    if any(len(outcome) != t for outcome in counts):
        raise ValueError(f"las cadenas deben tener {t} bits")
    order = instance.order
    successes = sum(c for outcome, c in counts.items() if _is_success(instance, outcome, order))
    theoretical = success_probability(instance)
    return SuccessTest(
        shots=shots,
        successes=successes,
        theoretical=theoretical,
        region=acceptance_region(shots, theoretical, confidence),
        confidence=confidence,
    )


# --- Recursos ------------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class ResourceReport:
    """Recuento real del circuito construido (no una fórmula asintótica)."""

    construction: Literal["generic", "compiled"]
    num_qubits: int
    counting_qubits: int
    work_qubits: int
    accumulator_qubits: int
    ancilla_qubits: int
    depth: int
    gate_counts: Mapping[str, int]

    @property
    def total_gates(self) -> int:
        return sum(c for gate, c in self.gate_counts.items() if gate != "measure")

    @property
    def two_qubit_gates(self) -> int:
        return sum(self.gate_counts.get(g, 0) for g in ("cx", "cp", "swap", "cz"))

    @property
    def three_qubit_gates(self) -> int:
        return sum(self.gate_counts.get(g, 0) for g in ("ccx", "cswap"))

    def to_dict(self) -> dict[str, JSONValue]:
        return {
            "construction": self.construction,
            "num_qubits": self.num_qubits,
            "counting_qubits": self.counting_qubits,
            "work_qubits": self.work_qubits,
            "accumulator_qubits": self.accumulator_qubits,
            "ancilla_qubits": self.ancilla_qubits,
            "depth": self.depth,
            "total_gates": self.total_gates,
            "two_qubit_gates": self.two_qubit_gates,
            "three_qubit_gates": self.three_qubit_gates,
            "gate_counts": dict(sorted(self.gate_counts.items())),
        }


def resources(instance: OrderFindingInstance, circuit: Circuit | None = None) -> ResourceReport:
    """Qubits, profundidad y puertas del circuito de :func:`order_finding_circuit`."""
    built = circuit if circuit is not None else order_finding_circuit(instance)
    n = instance.work_bits
    return ResourceReport(
        construction=CONSTRUCTION,
        num_qubits=built.num_qubits,
        counting_qubits=instance.counting_qubits,
        work_qubits=n,
        accumulator_qubits=n + 1,
        ancilla_qubits=1,
        depth=built.depth(),
        gate_counts=built.count_ops(),
    )


# --- Casos en TOML -------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class ExperimentCase:
    """Un caso del experimento: instancia, shots y motores en los que se ejecuta."""

    instance: OrderFindingInstance
    shots: int
    engines: tuple[str, ...]


def load_cases(text: str) -> tuple[ExperimentCase, ...]:
    """Lee los casos de un TOML como ``experiments/shor_order.toml``.

    Formato: una tabla ``[experiment]`` con ``id = "shor_order.v1"`` y tablas ``[[case]]`` con
    ``N``, ``a``, ``counting_qubits``, ``shots`` y, opcionalmente, ``engines`` (por defecto
    ``["reference"]``).
    """
    data: dict[str, object] = tomllib.loads(text)
    experiment = data.get("experiment")
    if not isinstance(experiment, dict):
        raise ValueError(f"el TOML debe declarar [experiment] id = {EXPERIMENT_ID!r}")
    if cast("dict[str, object]", experiment).get("id") != EXPERIMENT_ID:
        raise ValueError(f"el TOML debe declarar [experiment] id = {EXPERIMENT_ID!r}")
    raw_cases = data.get("case")
    if not isinstance(raw_cases, list) or not raw_cases:
        raise ValueError("el TOML no tiene ningún [[case]]")
    cases: list[ExperimentCase] = []
    for i, item in enumerate(cast("list[object]", raw_cases)):
        if not isinstance(item, dict):
            raise ValueError(f"case[{i}] no es una tabla")
        raw = cast("dict[str, JSONValue]", item)
        unknown = set(raw) - {"N", "a", "counting_qubits", "shots", "engines"}
        if unknown:
            raise ValueError(f"case[{i}]: claves desconocidas {sorted(unknown)}")
        instance = OrderFindingInstance.from_params(raw)
        shots = raw.get("shots")
        if isinstance(shots, bool) or not isinstance(shots, int) or shots < 1:
            raise ValueError(f"case[{i}]: shots debe ser un entero ≥ 1")
        engines = raw.get("engines", ["reference"])
        names = cast("list[object]", engines) if isinstance(engines, list) else []
        if not names or not all(isinstance(name, str) for name in names):
            raise ValueError(f"case[{i}]: engines debe ser una lista de nombres de motor")
        cases.append(ExperimentCase(instance, shots, tuple(str(name) for name in names)))
    return tuple(cases)


# --- Experimento ---------------------------------------------------------------------------


class ShorOrderExperiment:
    """Implementa :class:`umbral.core.contracts.Experiment`.

    ``validate`` acepta una simulación exacta (probabilidades iguales a la distribución teórica
    con tolerancia 1e-6) o cuentas (tasa de éxito dentro de la región de aceptación al 99 % de
    la probabilidad teórica).
    """

    @property
    def id(self) -> str:
        return EXPERIMENT_ID

    @property
    def question(self) -> str:
        return (
            "¿Con qué probabilidad recupera la estimación de fase el orden de a módulo N con un "
            "circuito de exponenciación modular genérico, y coincide con la teórica?"
        )

    def parameters_schema(self) -> Mapping[str, JSONValue]:
        return {
            "type": "object",
            "additionalProperties": False,
            "required": ["N", "a", "counting_qubits"],
            "properties": {
                "N": {"type": "integer", "minimum": 3, "maximum": MAX_MODULUS},
                "a": {"type": "integer", "minimum": 2},
                "counting_qubits": {
                    "type": "integer",
                    "minimum": 1,
                    "maximum": MAX_COUNTING_QUBITS,
                },
            },
        }

    def build(self, params: Params) -> Circuit:
        return order_finding_circuit(OrderFindingInstance.from_params(params))

    def validate(self, params: Params, output: EngineOutput) -> Verdict:
        instance = OrderFindingInstance.from_params(params)
        r = instance.order
        if output.probabilities is not None:
            ideal = ideal_distribution(instance)
            keys = set(ideal) | set(output.probabilities)
            error = max(abs(output.probabilities.get(k, 0.0) - ideal.get(k, 0.0)) for k in keys)
            p = success_probability(instance)
            if error <= _PROBABILITY_TOLERANCE:
                return Verdict(
                    "pass", f"distribución teórica reproducida (r = {r}, P(éxito) = {p:.4f})", error
                )
            return Verdict("fail", f"la distribución difiere de la teórica (r = {r})", error)
        counts = output.counts
        if counts is None:  # pragma: no cover - EngineOutput exige probabilidades o cuentas
            return Verdict("inconclusive", "salida sin probabilidades ni cuentas")
        test = success_test(instance, counts)
        detail = (
            f"r = {r}: éxito {test.successes}/{test.shots} = {test.rate:.4f}, teórico "
            f"{test.theoretical:.4f}, región de aceptación al {test.confidence * 100:g} % "
            f"[{test.region[0]}, {test.region[1]}]"
        )
        error = abs(test.rate - test.theoretical)
        if test.consistent:
            return Verdict("pass", detail, error)
        return Verdict("fail", detail, error)
