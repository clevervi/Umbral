"""Shor para el ECDLP con suma de puntos reversible exacta (#223/#226).

Construye el circuito completo de Shor para el logaritmo discreto en una curva elíptica
sintética pequeña usando :func:`umbral.research.reversible_ecc.point_add_complete`:

- dos registros de exponente de ``t`` qubits, superposición uniforme con ``h``;
- registro de punto inicializado en el infinito;
- suma controlada de ``2^j·G`` y ``2^j·Q`` por cada bit de exponente (la multiplicación
  escalar controlada es una secuencia de sumas exactas, sin tabla de la curva);
- QFT inversa estándar de los dos registros de exponente;
- medida terminal de los exponentes y postprocesado clásico que verifica ``k·G = Q``.

La QFT semiclásica con medidas intermedias y feed-forward no cabe todavía en la IR
(no hay puertas controladas clásicamente); este módulo implementa la QFT estándar completa y
lo declara como límite.

**Validación extremo a extremo.** El circuito completo tiene decenas de qubits, demasiado
para un vector de estado denso, pero el soporte de su estado es pequeño en las instancias de
juguete: las puertas del oráculo son permutaciones de la base y el entrelazamiento con el
registro de punto está acotado por los ``4^t`` caminos de exponente.
:func:`sparse_measurement_probabilities` simula el circuito real (las mismas puertas de la IR)
sobre un diccionario disperso, sin
aproximar, y permite comprobar la distribución y la recuperación de ``k``. Es una herramienta
de validación de juguete, no un simulador para 256 bits.

Nada aquí usa curvas, claves ni fondos reales (UMBRAL-0008): solo curvas sintéticas pequeñas.
"""

from __future__ import annotations

import cmath
import math
import random
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Final, cast

from umbral.core.seeding import derive_seed
from umbral.engines.ir import (
    Barrier,
    Circuit,
    CircuitBuilder,
    Delay,
    Measure,
    Operation,
)
from umbral.research.dlp import candidate_logarithm, logarithm_distribution, split_outcome
from umbral.research.ecdlp_toy import (
    EllipticCurve,
    Point,
    ecdlp_brute_force,
    ecdlp_bsgs,
)
from umbral.research.phase_estimation import inverse_operations, qft_operations
from umbral.research.reversible_arithmetic import (
    BuilderSink,
    GateCounter,
    Machine,
    QubitPool,
)
from umbral.research.reversible_ecc import DivisionMethod, point_add_complete
from umbral.research.shor import DEFAULT_CONFIDENCE, SuccessTest, acceptance_region

__all__ = [
    "EXPERIMENT_ID",
    "MAX_EXPONENT_QUBITS",
    "MAX_FIELD_PRIME",
    "EcdlpReversibleResources",
    "ReversibleEcdlpInstance",
    "ReversibleLayout",
    "count_ecdlp_reversible",
    "ecdlp_reversible_circuit",
    "ideal_distribution",
    "recover_logarithm",
    "sample_counts",
    "sparse_measurement_probabilities",
    "split_outcome",
    "success_probability",
    "success_test",
    "synthetic_instance",
]

EXPERIMENT_ID: Final = "ecdlp_reversible.v1"

MAX_FIELD_PRIME: Final = 61
"""Tope de p para construir circuitos de juguete en este módulo (mismo que la tabla de #41)."""

MAX_EXPONENT_QUBITS: Final = 6
"""Tope de qubits por registro de exponente."""

_SEED_LIMIT: Final = 1 << 64
_PRUNE: Final = 1e-14
_SQRT1_2: Final = 1.0 / math.sqrt(2.0)


def _int(name: str, value: object) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise TypeError(f"{name} debe ser int; recibido {type(value).__name__}")
    return value


def _affine(name: str, value: object) -> tuple[int, int]:
    if not isinstance(value, tuple):
        raise TypeError(f"{name} debe ser un punto afín (x, y)")
    items = cast("tuple[object, ...]", value)
    if len(items) != 2:
        raise TypeError(f"{name} debe ser un punto afín (x, y)")
    return _int(f"{name}.x", items[0]), _int(f"{name}.y", items[1])


@dataclass(frozen=True, slots=True)
class ReversibleEcdlpInstance:
    """Instancia ECDLP para el circuito de Shor con suma reversible exacta."""

    curve: EllipticCurve
    generator: tuple[int, int]
    target: tuple[int, int]
    exponent_qubits: int

    def __post_init__(self) -> None:
        if self.curve.prime > MAX_FIELD_PRIME:
            raise ValueError(
                f"ecdlp_reversible.v1 admite p ≤ {MAX_FIELD_PRIME}; recibido {self.curve.prime}"
            )
        generator = _affine("generator", self.generator)
        target = _affine("target", self.target)
        if not self.curve.contains(generator):
            raise ValueError(f"generator = {generator} no está en {self.curve.name}")
        if not self.curve.contains(target):
            raise ValueError(f"target = {target} no está en {self.curve.name}")
        t = _int("exponent_qubits", self.exponent_qubits)
        if not 1 <= t <= MAX_EXPONENT_QUBITS:
            raise ValueError(
                f"exponent_qubits debe estar entre 1 y {MAX_EXPONENT_QUBITS}; recibido {t}"
            )
        order = self.curve.point_order(generator)
        if 1 << t < order:
            raise ValueError(
                f"2^t = {1 << t} debe ser ≥ ord(G) = {order} para estimar la fase"
            )
        if ecdlp_brute_force(self.curve, generator, target).logarithm is None:
            raise ValueError(f"target = {target} no pertenece a ⟨generator⟩")

    @property
    def field_bits(self) -> int:
        return self.curve.prime.bit_length()

    @property
    def order(self) -> int:
        """Orden r de ``generator``."""
        return self.curve.point_order(self.generator)

    @property
    def logarithm(self) -> int:
        """k en [0, r) con k·G = Q, verificado por fuerza bruta y BSGS."""
        brute = ecdlp_brute_force(self.curve, self.generator, self.target).logarithm
        bsgs = ecdlp_bsgs(self.curve, self.generator, self.target).logarithm
        if brute is None or brute != bsgs:  # pragma: no cover - ambos algoritmos son exactos
            raise RuntimeError(f"fuerza bruta ({brute}) y BSGS ({bsgs}) no coinciden")
        return brute

    @property
    def name(self) -> str:
        c, (gx, gy), (qx, qy) = self.curve, self.generator, self.target
        return (
            f"ecdlp_rev_p{c.prime}_a{c.a}_b{c.b}_P{gx}_{gy}_Q{qx}_{qy}"
            f"_t{self.exponent_qubits}"
        )

    def to_params(self) -> dict[str, int]:
        c = self.curve
        return {
            "p": c.prime,
            "a": c.a,
            "b": c.b,
            "gx": self.generator[0],
            "gy": self.generator[1],
            "qx": self.target[0],
            "qy": self.target[1],
            "exponent_qubits": self.exponent_qubits,
        }


def synthetic_instance(
    curve: EllipticCurve,
    generator: tuple[int, int],
    seed: int,
    exponent_qubits: int | None = None,
) -> ReversibleEcdlpInstance:
    """Instancia sintética Q = k·G con k derivado de ``seed`` (BLAKE2b), nunca de una clave
    real. Si ``exponent_qubits`` es ``None``, t = ⌈log₂ r⌉ con 2^t ≥ r."""
    s = _int("seed", seed)
    if not 0 <= s < _SEED_LIMIT:
        raise ValueError(f"semilla fuera de [0, 2**64): {s}")
    order = curve.point_order(generator)
    if order < 2:
        raise ValueError("el generador no puede tener orden < 2")
    t = (
        _int("exponent_qubits", exponent_qubits)
        if exponent_qubits is not None
        else max(1, (order - 1).bit_length())
    )
    labels = (curve.prime, curve.a, curve.b, generator[0], generator[1])
    k = 1 + derive_seed(s, EXPERIMENT_ID, *labels) % (order - 1) if order > 2 else 1
    target = curve.multiply(k, generator)
    if target is None:  # pragma: no cover - 1 ≤ k < r
        raise RuntimeError("k·G no puede ser el infinito con 1 ≤ k < r")
    return ReversibleEcdlpInstance(curve, generator, target, t)


@dataclass(frozen=True, slots=True)
class ReversibleLayout:
    """Registros de datos del circuito reversible (antes de las ancillas)."""

    exponent_a: tuple[int, ...]
    exponent_b: tuple[int, ...]
    infinity: int
    x: tuple[int, ...]
    y: tuple[int, ...]

    @property
    def counting(self) -> tuple[int, ...]:
        return (*self.exponent_a, *self.exponent_b)

    @property
    def point_qubits(self) -> tuple[int, ...]:
        return (self.infinity, *self.x, *self.y)

    @property
    def data_qubits(self) -> int:
        """Número de qubits de datos (los siguientes son ancillas prestadas)."""
        return 2 * len(self.exponent_a) + 1 + len(self.x) + len(self.y)


def _layout(instance: ReversibleEcdlpInstance) -> ReversibleLayout:
    t, n = instance.exponent_qubits, instance.field_bits
    exponent_a = tuple(range(t))
    exponent_b = tuple(range(t, 2 * t))
    infinity = 2 * t
    x = tuple(range(infinity + 1, infinity + 1 + n + 1))
    y = tuple(range(x[-1] + 1, x[-1] + 1 + n + 1))
    return ReversibleLayout(exponent_a, exponent_b, infinity, x, y)


def _allocate(m: Machine, instance: ReversibleEcdlpInstance) -> ReversibleLayout:
    t, n = instance.exponent_qubits, instance.field_bits
    expected = _layout(instance)
    exponent_a = tuple(m.pool.register(t))
    exponent_b = tuple(m.pool.register(t))
    infinity = m.pool.register(1)[0]
    x = tuple(m.pool.register(n + 1))
    y = tuple(m.pool.register(n + 1))
    layout = ReversibleLayout(exponent_a, exponent_b, infinity, x, y)
    if layout != expected:  # pragma: no cover - el orden de asignación es fijo
        raise AssertionError("el layout reservado no coincide con el esperado")
    return layout


def _run_oracle(
    m: Machine,
    instance: ReversibleEcdlpInstance,
    layout: ReversibleLayout,
    division: DivisionMethod,
) -> int:
    """Ejecuta las 2t sumas exactas controladas y devuelve cuántas son activas (no suman O)."""
    active = 0
    curve, p, a = instance.curve, instance.curve.prime, instance.curve.a
    for base, register in (
        (instance.generator, layout.exponent_a),
        (instance.target, layout.exponent_b),
    ):
        addend: Point = base
        for control in register:
            if addend is not None:
                point_add_complete(
                    m,
                    control,
                    layout.infinity,
                    layout.x,
                    layout.y,
                    addend,
                    p,
                    a,
                    division=division,
                )
                active += 1
            addend = curve.add(addend, addend) if addend is not None else None
    return active


def ecdlp_reversible_circuit(
    instance: ReversibleEcdlpInstance, *, division: DivisionMethod = "fused"
) -> Circuit:
    """Circuito Shor-ECDLP completo con suma reversible exacta y QFT estándar.

    Los qubits de los exponentes son ``layout.exponent_a`` (bits de ``a``) y
    ``layout.exponent_b`` (bits de ``b``); se miden en los bits clásicos 0..2t-1 en ese orden.
    El registro de punto empieza en el infinito (``infinity = 1``) y no se mide.
    """
    sink = BuilderSink()
    pool = QubitPool()
    m = Machine(sink, pool)
    layout = _allocate(m, instance)
    active = _run_oracle(m, instance, layout, division)
    if active == 0:  # pragma: no cover - generador de orden ≥ 2
        raise ValueError("la instancia no tiene sumas activas")
    t = instance.exponent_qubits
    builder = CircuitBuilder(pool.num_qubits, 2 * t, name=instance.name)
    for qubit in layout.counting:
        builder.h(qubit)
    builder.x(layout.infinity)
    for gate, qubits in sink.gates:
        builder.gate(gate, *qubits)
    for register in (layout.exponent_a, layout.exponent_b):
        for op in inverse_operations(qft_operations(tuple(reversed(register)))):
            builder.gate(op.gate, *op.qubits, params=op.params)
    for j, qubit in enumerate(layout.counting):
        builder.measure(qubit, j)
    return builder.build()


@dataclass(frozen=True, slots=True)
class EcdlpReversibleResources:
    """Recuento exacto del circuito construido (clase ``simulated``)."""

    field_bits: int
    exponent_qubits: int
    point_additions: int
    num_qubits: int
    toffoli: int
    cx: int
    x: int
    h: int
    cp: int
    measurements: int

    @property
    def t_gates(self) -> int:
        """7 T por Toffoli (Amy et al.); estimación lógica, no una síntesis."""
        return 7 * self.toffoli

    @property
    def data_qubits(self) -> int:
        return 2 * self.exponent_qubits + 1 + 2 * (self.field_bits + 1)


def count_ecdlp_reversible(
    instance: ReversibleEcdlpInstance, *, division: DivisionMethod = "fused"
) -> EcdlpReversibleResources:
    """Cuenta puertas y qubits del mismo generador que construye el circuito, sin guardar
    las puertas. Incluye la QFT inversa estándar y las medidas."""
    counter = GateCounter()
    pool = QubitPool()
    m = Machine(counter, pool)
    layout = _allocate(m, instance)
    active = _run_oracle(m, instance, layout, division)
    t = instance.exponent_qubits
    return EcdlpReversibleResources(
        field_bits=instance.field_bits,
        exponent_qubits=t,
        point_additions=active,
        num_qubits=pool.num_qubits,
        toffoli=counter.ccx_count,
        cx=counter.cx_count,
        x=counter.x_count + 1,
        h=4 * t,
        cp=t * (t - 1),
        measurements=2 * t,
    )


def _apply_phase(support: dict[int, complex], gate: Operation) -> None:
    qubits = gate.qubits
    if gate.gate == "p" and len(qubits) == 1:
        theta = gate.params[0]
        phase = cmath.exp(1j * theta)
        q = qubits[0]
        for state in list(support):
            if (state >> q) & 1:
                support[state] *= phase
    elif gate.gate == "cp" and len(qubits) == 2:
        theta = gate.params[0]
        phase = cmath.exp(1j * theta)
        c, target = qubits
        for state in list(support):
            if (state >> c) & 1 and (state >> target) & 1:
                support[state] *= phase
    else:  # pragma: no cover - no se generan otras puertas de fase
        raise ValueError(f"puerta de fase no admitida: {gate.gate}")


def _apply_sparse_gate(
    support: dict[int, complex], gate: Operation, max_terms: int
) -> dict[int, complex]:
    qubits = gate.qubits
    if gate.gate in ("x", "cx", "ccx", "mcx"):
        if gate.gate == "x":
            q = qubits[0]
            return {state ^ (1 << q): amp for state, amp in support.items()}
        controls, target = qubits[:-1], qubits[-1]
        mask = 1 << target
        return {
            state ^ mask
            if all((state >> c) & 1 for c in controls)
            else state: amp
            for state, amp in support.items()
        }
    if gate.gate in ("p", "cp"):
        new = dict(support)
        _apply_phase(new, gate)
        return new
    if gate.gate == "h":
        q = qubits[0]
        mask = 1 << q
        new: dict[int, complex] = {}
        for state, amp in support.items():
            base = state & ~mask
            if state & mask:
                values = ((base, amp * _SQRT1_2), (state, -amp * _SQRT1_2))
            else:
                values = ((state, amp * _SQRT1_2), (state | mask, amp * _SQRT1_2))
            for key, value in values:
                total = new.get(key, 0j) + value
                if abs(total) > _PRUNE:
                    new[key] = total
                elif key in new:
                    del new[key]
        if len(new) > max_terms:
            raise RuntimeError(f"el soporte disperso supera max_terms={max_terms}")
        return new
    raise ValueError(f"puerta no admitida por el simulador disperso: {gate.gate}")


def sparse_measurement_probabilities(
    circuit: Circuit,
    *,
    max_terms: int = 200_000,
    require_zero: Sequence[int] = (),
) -> dict[str, float]:
    """Probabilidades exactas de medida del circuito real mediante un estado disperso.

    Admite las puertas ``x``, ``cx``, ``ccx``, ``h``, ``p`` y ``cp`` (las que usan los circuitos
    de este módulo) y medidas terminales. Si ``require_zero`` no está vacío, exige que esos
    qubits (por ejemplo las ancillas) valgan 0 en todo el soporte final. El número de términos
    del soporte debe quedar por debajo de ``max_terms``; si se supera, falla en vez de
    aproximar.
    """
    support: dict[int, complex] = {0: 1.0 + 0j}
    for ins in circuit.instructions:
        if isinstance(ins, Operation):
            support = _apply_sparse_gate(support, ins, max_terms)
        elif isinstance(ins, (Barrier, Delay, Measure)):
            continue
        else:
            raise ValueError("el simulador disperso no admite reset")
    if require_zero:
        dirty = next(
            (
                state
                for state in support
                if any((state >> q) & 1 for q in require_zero)
            ),
            None,
        )
        if dirty is not None:
            raise AssertionError(f"ancillas sucias en el soporte final: estado {dirty:#x}")
    measurements = [
        (ins.qubit, ins.clbit)
        for ins in circuit.instructions
        if isinstance(ins, Measure)
    ]
    probabilities: dict[str, float] = {}
    for state, amp in support.items():
        chars = ["0"] * circuit.num_clbits
        for qubit, clbit in measurements:
            if (state >> qubit) & 1:
                chars[clbit] = "1"
        key = "".join(chars)
        probabilities[key] = probabilities.get(key, 0.0) + abs(amp) ** 2
    return {key: value for key, value in probabilities.items() if value > _PRUNE}


def ideal_distribution(instance: ReversibleEcdlpInstance) -> dict[str, float]:
    """Distribución teórica de los 2t bits medidos, igual que en el ECDLP de juguete."""
    return logarithm_distribution(instance.order, instance.logarithm, instance.exponent_qubits)


def recover_logarithm(
    instance: ReversibleEcdlpInstance, c: int, d: int
) -> int | None:
    """Postprocesado de una medida (c, d), aceptado solo si k'·G = Q."""
    candidate = candidate_logarithm(c, d, instance.order, instance.exponent_qubits)
    if candidate is None:
        return None
    hit = instance.curve.multiply(candidate, instance.generator) == instance.target
    return candidate if hit else None


def success_probability(instance: ReversibleEcdlpInstance) -> float:
    """Probabilidad teórica de recuperar k en una medida."""
    t = instance.exponent_qubits
    k = instance.logarithm
    return sum(
        p
        for outcome, p in ideal_distribution(instance).items()
        if recover_logarithm(instance, *split_outcome(outcome, t)) == k
    )


def sample_counts(
    probabilities: Mapping[str, float], shots: int, seed: int = 0
) -> dict[str, int]:
    """Muestrea ``shots`` medidas de una distribución, con semilla reproducible."""
    if shots < 1:
        raise ValueError("shots debe ser ≥ 1")
    rng = random.Random(seed)  # noqa: S311 - muestreo de medidas, no criptografía
    keys = tuple(probabilities)
    weights = tuple(probabilities[key] for key in keys)
    if not keys or math.fsum(weights) <= 0.0:
        raise ValueError("la distribución está vacía")
    counts: dict[str, int] = {}
    for outcome in rng.choices(keys, weights=weights, k=shots):
        counts[outcome] = counts.get(outcome, 0) + 1
    return counts


def success_test(
    instance: ReversibleEcdlpInstance,
    counts: Mapping[str, int],
    confidence: float = DEFAULT_CONFIDENCE,
) -> SuccessTest:
    """Compara la tasa de recuperación de k con la distribución teórica (región binomial)."""
    t = instance.exponent_qubits
    shots = sum(counts.values())
    if shots < 1:
        raise ValueError("sin disparos")
    if any(len(outcome) != 2 * t for outcome in counts):
        raise ValueError(f"las cadenas deben tener {2 * t} bits")
    k = instance.logarithm
    successes = sum(
        n
        for outcome, n in counts.items()
        if recover_logarithm(instance, *split_outcome(outcome, t)) == k
    )
    theoretical = success_probability(instance)
    return SuccessTest(
        shots=shots,
        successes=successes,
        theoretical=theoretical,
        region=acceptance_region(shots, theoretical, confidence),
        confidence=confidence,
    )
