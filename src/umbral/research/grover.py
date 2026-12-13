"""Experimento ``grover.v1``: búsqueda de Grover con validación teórica exacta (#40).

Pregunta: dado un espacio sintético de N = 2ⁿ estados y un subconjunto de M elementos marcados
(1 ≤ M < N), ¿coincide la probabilidad de éxito tras ``k`` iteraciones de Grover con la fórmula
exacta de Boyer, Brassard, Høyer y Tapp (1998):

    P(éxito) = sin²((2k + 1)θ),   con θ = arcsin(√(M / 2ⁿ))?

Oráculo de fase sintético (UMBRAL-0008: nunca busca claves reales): para cada elemento marcado
``m`` se invierten los bits que valen 0 con ``X``, se aplica una fase controlada ``MCZ`` sobre
los ``n`` qubits (``Z`` si ``n = 1``) y se deshacen las ``X``. Como los estados marcados son
distintos de la base computacional, los reflectores de fase conmutan y su producto es exactamente
``I - 2 ∑_{m ∈ S} |m⟩⟨m|``. El difusor es ``H⊗ⁿ X⊗ⁿ MCZ X⊗ⁿ H⊗ⁿ`` (salvo fase global −1).

Convención big-endian: el qubit 0 es el bit más significativo del índice ``m ∈ [0, 2ⁿ)``.
"""

from __future__ import annotations

import math
import tomllib
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Final, cast

from umbral.core.contracts import EngineOutput, JSONValue, Params, Verdict
from umbral.engines.ir import Circuit, CircuitBuilder
from umbral.research.shor import DEFAULT_CONFIDENCE, SuccessTest, acceptance_region

__all__ = [
    "DEFAULT_CONFIDENCE",
    "EXPERIMENT_ID",
    "MAX_ITERATIONS",
    "MAX_QUBITS",
    "PROBABILITY_TOLERANCE",
    "GroverCase",
    "GroverExperiment",
    "GroverInstance",
    "grover_angle",
    "grover_circuit",
    "ideal_distribution",
    "iteration_sweep",
    "load_cases",
    "measured_success_probability",
    "optimal_iterations",
    "success_probability",
    "success_test",
]

EXPERIMENT_ID: Final = "grover.v1"
MAX_QUBITS: Final = 20
"""Límite superior para construir circuitos de Grover en memoria en el simulador."""
MAX_ITERATIONS: Final = 512
"""Cota de seguridad para evitar circuitos de profundidad desproporcionada."""
PROBABILITY_TOLERANCE: Final = 1e-9
"""Criterio de aceptación de #40: |P_sim − P_teo| < 1e-9 en statevector complex128."""


def _int(name: str, value: object) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(f"{name} debe ser un entero; recibido {value!r}")
    return value


def grover_angle(num_qubits: int, num_marked: int) -> float:
    """Ángulo de rotación ``θ = arcsin(√(M / 2ⁿ))`` en ``(0, π/2)``."""
    n = _int("num_qubits", num_qubits)
    m = _int("num_marked", num_marked)
    if not 1 <= n <= MAX_QUBITS:
        raise ValueError(f"num_qubits debe estar entre 1 y {MAX_QUBITS}; recibido {n}")
    space = 1 << n
    if not 1 <= m < space:
        raise ValueError(f"num_marked debe estar en [1, {space - 1}]; recibido {m}")
    return math.asin(math.sqrt(m / space))


def optimal_iterations(num_qubits: int, num_marked: int = 1) -> int:
    """Iteraciones óptimas ``max(0, round(π / (4θ) − 1/2))`` (Boyer et al., 1998)."""
    theta = grover_angle(num_qubits, num_marked)
    return max(0, round(math.pi / (4.0 * theta) - 0.5))


def success_probability(num_qubits: int, num_marked: int, iterations: int) -> float:
    """Probabilidad exacta de medir un estado marcado tras ``iterations``: ``sin²((2k+1)θ)``."""
    k = _int("iterations", iterations)
    if k < 0:
        raise ValueError(f"iterations debe ser >= 0; recibido {k}")
    theta = grover_angle(num_qubits, num_marked)
    return math.sin((2 * k + 1) * theta) ** 2


@dataclass(frozen=True, slots=True)
class GroverInstance:
    """Instancia validada de búsqueda de Grover sintética (uno o varios elementos marcados)."""

    num_qubits: int
    marked: tuple[int, ...]
    iterations: int

    def __post_init__(self) -> None:
        n = _int("num_qubits", self.num_qubits)
        k = _int("iterations", self.iterations)
        if not 1 <= n <= MAX_QUBITS:
            raise ValueError(f"num_qubits debe estar entre 1 y {MAX_QUBITS}; recibido {n}")
        if not 0 <= k <= MAX_ITERATIONS:
            raise ValueError(f"iterations debe estar entre 0 y {MAX_ITERATIONS}; recibido {k}")
        space = 1 << n
        items = tuple(sorted({_int("marked", item) for item in self.marked}))
        if len(items) != len(self.marked):
            raise ValueError("marked no puede contener duplicados")
        if not items or len(items) >= space:
            raise ValueError(f"marked debe tener entre 1 y {space - 1} elementos")
        if any(not 0 <= item < space for item in items):
            raise ValueError(f"todos los elementos marcados deben estar en [0, {space})")
        object.__setattr__(self, "marked", items)

    @classmethod
    def optimal(cls, num_qubits: int, marked: Sequence[int]) -> GroverInstance:
        """Instancia con el número óptimo de iteraciones para ``(num_qubits, len(marked))``."""
        unique = tuple(sorted({_int("marked", item) for item in marked}))
        if len(unique) != len(marked):
            raise ValueError("marked no puede contener duplicados")
        return cls(num_qubits, unique, optimal_iterations(num_qubits, len(unique)))

    @property
    def search_space(self) -> int:
        return 1 << self.num_qubits

    @property
    def num_marked(self) -> int:
        return len(self.marked)

    @property
    def marked_bitstrings(self) -> frozenset[str]:
        return frozenset(format(item, f"0{self.num_qubits}b") for item in self.marked)

    @property
    def theta(self) -> float:
        return grover_angle(self.num_qubits, self.num_marked)

    @property
    def theoretical_success_probability(self) -> float:
        return success_probability(self.num_qubits, self.num_marked, self.iterations)

    @property
    def name(self) -> str:
        tag = "_".join(str(m) for m in self.marked[:4])
        suffix = f"_{tag}_etc" if len(self.marked) > 4 else f"_{tag}"
        return f"grover_n{self.num_qubits}_m{self.num_marked}{suffix}_k{self.iterations}"

    def to_params(self) -> dict[str, JSONValue]:
        marked_list: list[JSONValue] = list(self.marked)
        return {
            "num_qubits": self.num_qubits,
            "marked": marked_list,
            "iterations": self.iterations,
        }

    @classmethod
    def from_params(cls, params: Params) -> GroverInstance:
        n = _int("num_qubits", params.get("num_qubits"))
        raw_marked = params.get("marked")
        if not isinstance(raw_marked, list) or not raw_marked:
            raise ValueError("marked debe ser una lista no vacía de enteros")
        marked = tuple(_int("marked", item) for item in cast("list[object]", raw_marked))
        raw_iters = params.get("iterations")
        if raw_iters is None:
            return cls.optimal(n, marked)
        return cls(n, marked, _int("iterations", raw_iters))


def iteration_sweep(
    num_qubits: int, marked: Sequence[int], max_iterations: int
) -> tuple[GroverInstance, ...]:
    """Barrido ``k = 0, 1, …, max_iterations`` para observar la oscilación ``sin²((2k+1)θ)``."""
    k_max = _int("max_iterations", max_iterations)
    if not 0 <= k_max <= MAX_ITERATIONS:
        raise ValueError(f"max_iterations debe estar entre 0 y {MAX_ITERATIONS}; recibido {k_max}")
    base = tuple(_int("marked", item) for item in marked)
    return tuple(GroverInstance(num_qubits, base, k) for k in range(k_max + 1))


def _apply_phase_flip(builder: CircuitBuilder, qubits: Sequence[int]) -> None:
    if len(qubits) == 1:
        builder.z(qubits[0])
    else:
        builder.mcz(qubits)


def _flip_zero_bits(builder: CircuitBuilder, num_qubits: int, target: int) -> None:
    for q in range(num_qubits):
        if not (target >> (num_qubits - 1 - q)) & 1:
            builder.x(q)


def grover_circuit(instance: GroverInstance) -> Circuit:
    """Circuito de Grover en la IR de UMBRAL: ``H⊗ⁿ`` seguido de ``k`` pares oráculo+difusor."""
    n = instance.num_qubits
    qubits = list(range(n))
    builder = CircuitBuilder(n, name=instance.name)
    for q in qubits:
        builder.h(q)
    for _ in range(instance.iterations):
        for target in instance.marked:
            _flip_zero_bits(builder, n, target)
            _apply_phase_flip(builder, qubits)
            _flip_zero_bits(builder, n, target)
        for q in qubits:
            builder.h(q).x(q)
        _apply_phase_flip(builder, qubits)
        for q in qubits:
            builder.x(q).h(q)
    return builder.build()


def ideal_distribution(instance: GroverInstance) -> dict[str, float]:
    """Distribución exacta sobre los ``2ⁿ`` estados base (cadenas big-endian)."""
    p_success = instance.theoretical_success_probability
    p_marked = p_success / instance.num_marked
    p_unmarked = (1.0 - p_success) / (instance.search_space - instance.num_marked)
    marked_set = set(instance.marked)
    return {
        format(i, f"0{instance.num_qubits}b"): (p_marked if i in marked_set else p_unmarked)
        for i in range(instance.search_space)
    }


def measured_success_probability(instance: GroverInstance, output: EngineOutput) -> float:
    """Probabilidad de éxito observada a partir de ``probabilities`` o ``counts``."""
    targets = instance.marked_bitstrings
    if output.probabilities is not None:
        return math.fsum(output.probabilities.get(bits, 0.0) for bits in targets)
    if output.counts is None:  # pragma: no cover - invariante de EngineOutput
        raise ValueError("EngineOutput sin probabilities ni counts")
    total = sum(output.counts.values())
    if total < 1:
        raise ValueError("counts sin disparos")
    hits = sum(output.counts.get(bits, 0) for bits in targets)
    return hits / total


def success_test(
    instance: GroverInstance,
    counts: Mapping[str, int],
    confidence: float = DEFAULT_CONFIDENCE,
) -> SuccessTest:
    """Contrasta los aciertos observados en ``counts`` con la región binomial exacta."""
    shots = sum(counts.values())
    if shots < 1:
        raise ValueError("sin disparos")
    if any(len(bits) != instance.num_qubits for bits in counts):
        raise ValueError(f"las cadenas deben tener {instance.num_qubits} bits")
    targets = instance.marked_bitstrings
    hits = sum(c for bits, c in counts.items() if bits in targets)
    theoretical = instance.theoretical_success_probability
    return SuccessTest(
        shots=shots,
        successes=hits,
        theoretical=theoretical,
        region=acceptance_region(shots, theoretical, confidence),
        confidence=confidence,
    )


# --- Carga de casos TOML -----------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class GroverCase:
    """Caso declarado en ``experiments/grover.toml``."""

    instance: GroverInstance
    shots: int
    engines: tuple[str, ...]
    name: str | None = None


def load_cases(text: str) -> tuple[GroverCase, ...]:
    """Lee los casos de un archivo TOML como ``experiments/grover.toml``."""
    data: dict[str, object] = tomllib.loads(text)
    experiment = data.get("experiment")
    if not isinstance(experiment, dict) or (
        cast("dict[str, object]", experiment).get("id") != EXPERIMENT_ID
    ):
        raise ValueError(f"el TOML debe declarar [experiment] id = {EXPERIMENT_ID!r}")
    raw_cases = data.get("case")
    if not isinstance(raw_cases, list) or not raw_cases:
        raise ValueError("el TOML no tiene ningún [[case]]")
    allowed = {"name", "num_qubits", "marked", "iterations", "shots", "engines"}
    cases: list[GroverCase] = []
    for idx, item in enumerate(cast("list[object]", raw_cases)):
        if not isinstance(item, dict):
            raise ValueError(f"case[{idx}] no es una tabla")
        raw = cast("dict[str, JSONValue]", item)
        unknown = set(raw) - allowed
        if unknown:
            raise ValueError(f"case[{idx}]: claves desconocidas {sorted(unknown)}")
        instance = GroverInstance.from_params(raw)
        shots = _int(f"case[{idx}].shots", raw.get("shots"))
        if shots < 1:
            raise ValueError(f"case[{idx}]: shots debe ser un entero >= 1")
        engines_raw = raw.get("engines", ["reference"])
        names = cast("list[object]", engines_raw) if isinstance(engines_raw, list) else []
        if not names or not all(isinstance(name, str) for name in names):
            raise ValueError(f"case[{idx}]: engines debe ser una lista de nombres de motor")
        case_name = raw.get("name")
        if case_name is not None and not isinstance(case_name, str):
            raise ValueError(f"case[{idx}].name debe ser una cadena")
        cases.append(
            GroverCase(instance, shots, tuple(str(name) for name in names), name=case_name)
        )
    return tuple(cases)


# --- Experimento -------------------------------------------------------------------------------


class GroverExperiment:
    """Implementa :class:`umbral.core.contracts.Experiment` para ``grover.v1``."""

    @property
    def id(self) -> str:
        return EXPERIMENT_ID

    @property
    def question(self) -> str:
        return (
            "¿Coincide la probabilidad de éxito de la búsqueda de Grover con la teórica "
            "sin²((2k+1)θ) para uno o varios estados marcados y distintos números de iteraciones?"
        )

    def parameters_schema(self) -> Mapping[str, JSONValue]:
        return {
            "type": "object",
            "additionalProperties": False,
            "required": ["num_qubits", "marked"],
            "properties": {
                "num_qubits": {"type": "integer", "minimum": 1, "maximum": MAX_QUBITS},
                "marked": {
                    "type": "array",
                    "minItems": 1,
                    "uniqueItems": True,
                    "items": {"type": "integer", "minimum": 0},
                },
                "iterations": {"type": "integer", "minimum": 0, "maximum": MAX_ITERATIONS},
            },
        }

    def build(self, params: Params) -> Circuit:
        return grover_circuit(GroverInstance.from_params(params))

    def validate(self, params: Params, output: EngineOutput) -> Verdict:
        instance = GroverInstance.from_params(params)
        p_teo = instance.theoretical_success_probability
        if output.probabilities is not None:
            p_sim = measured_success_probability(instance, output)
            err = abs(p_sim - p_teo)
            detail = (
                f"n={instance.num_qubits}, M={instance.num_marked}, k={instance.iterations}: "
                f"P_sim={p_sim:.12f}, P_teo={p_teo:.12f}, |ΔP|={err:.2e}"
            )
            return Verdict("pass" if err < PROBABILITY_TOLERANCE else "fail", detail, err)
        counts = output.counts
        if counts is None:  # pragma: no cover - invariante de EngineOutput
            return Verdict("inconclusive", "salida sin probabilidades ni cuentas")
        test = success_test(instance, counts)
        detail = (
            f"n={instance.num_qubits}, M={instance.num_marked}, k={instance.iterations}: "
            f"éxito {test.successes}/{test.shots} = {test.rate:.4f}, "
            f"teórico {test.theoretical:.4f}, "
            f"región al {test.confidence * 100:g} % [{test.region[0]}, {test.region[1]}]"
        )
        err = abs(test.rate - test.theoretical)
        return Verdict("pass" if test.consistent else "fail", detail, err)
