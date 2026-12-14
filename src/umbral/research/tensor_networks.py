"""Redes tensoriales: coste de contracción y compromisos fidelidad/bond dimension (#43, M4).

Estudia dos familias de circuitos en la IR (:mod:`umbral.engines.ir`), sin importar motores
concretos ni hardware (``ARCHITECTURE.md`` §2):

- **Circuitos aleatorios por capas 1D (*brickwork*):** capas deterministas por semilla de
  rotaciones de 1 qubit (``ry``, ``rz``) alternadas con puertas de 2 qubits (``cz`` o ``cx``)
  en pares pares/impares. Permiten estudiar la transición de entrelazamiento de ley de área
  a ley de volumen y el compromiso fidelidad / ``max_bond`` (Schollwöck, 2011).
- **QFT sobre estados computacionales y entrelazados:** reutiliza
  :func:`umbral.research.phase_estimation.qft_operations`. Sobre un estado base ``|x⟩`` la
  QFT produce un estado producto exacto con ``P(b) = 1 / 2^n`` para toda cadena ``b``; sobre
  estados entrelazados permite medir el crecimiento del coste de contracción (Markov y Shi,
  2008; Gray y Kourtis, 2021).

Incluye estimador estructural de coste de contracción (treewidth/corte, FLOPs y tamaño
máximo de tensor), correlación coste estimado vs tiempo medido con intervalo de confianza
bootstrap al 95 % (Pearson y Spearman) y resumen del compromiso fidelidad / ``max_bond``.
Sin pretensión de «ventaja cuántica»: todos los resultados son ``simulated`` o ``estimated``.
"""

from __future__ import annotations

import math
import random
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Final, Literal, cast

from umbral.core.contracts import EngineOutput, JSONValue, Params, Verdict
from umbral.core.seeding import derive_seed
from umbral.engines.ir import Circuit, CircuitBuilder
from umbral.research.phase_estimation import qft_operations

__all__ = [
    "EXPERIMENT_ID",
    "MAX_DEPTH",
    "MAX_QUBITS",
    "QFT_PROB_TOLERANCE",
    "BondTradeoffPoint",
    "BondTradeoffSummary",
    "CircuitContractionEstimate",
    "CircuitFamily",
    "CorrelationReport",
    "EntanglerGate",
    "TensorNetworksExperiment",
    "correlate_cost_vs_time",
    "estimate_circuit_contraction_cost",
    "layered_random_circuit",
    "qft_benchmark_circuit",
    "summarize_bond_tradeoff",
]

EXPERIMENT_ID: Final = "tensor_networks.v1"
MAX_QUBITS: Final = 20
"""Límite superior para contrastar amplitudes frente a statevector en #43 (n <= 20)."""
MAX_DEPTH: Final = 32
QFT_PROB_TOLERANCE: Final = 1e-9

CircuitFamily = Literal["layered_random", "qft"]
EntanglerGate = Literal["cz", "cx"]


def _check_int(name: str, value: object, *, low: int, high: int) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(f"{name} debe ser entero; recibido {value!r}")
    if not low <= value <= high:
        raise ValueError(f"{name} debe estar en [{low}, {high}]; recibido {value}")
    return value


def layered_random_circuit(
    num_qubits: int,
    depth: int,
    *,
    seed: int = 0,
    entangler: EntanglerGate = "cz",
) -> Circuit:
    """Circuito aleatorio por capas 1D (*brickwork*) determinista por semilla (#43)."""
    n = _check_int("num_qubits", num_qubits, low=2, high=MAX_QUBITS)
    d = _check_int("depth", depth, low=1, high=MAX_DEPTH)
    if isinstance(seed, bool) or not 0 <= seed < (1 << 64):
        raise ValueError(f"seed fuera de [0, 2**64): {seed!r}")
    if entangler not in ("cz", "cx"):
        raise ValueError(f"entangler no admitido: {entangler!r}")

    derived = derive_seed(seed, EXPERIMENT_ID, "layered_random", n, d, entangler)
    rng = random.Random(derived)  # noqa: S311 - ángulos reproducibles de circuito de prueba
    builder = CircuitBuilder(n, name=f"tn_layered_n{n}_d{d}_s{seed}")

    for layer in range(d):
        for q in range(n):
            theta = rng.uniform(0.0, 2.0 * math.pi)
            phi = rng.uniform(0.0, 2.0 * math.pi)
            builder.gate("ry", q, params=(theta,))
            builder.gate("rz", q, params=(phi,))
        offset = layer % 2
        for q in range(offset, n - 1, 2):
            builder.gate(entangler, q, q + 1)
    return builder.build()


def qft_benchmark_circuit(
    num_qubits: int,
    *,
    input_state: int = 0,
) -> Circuit:
    """Prepara ``|input_state⟩`` y aplica QFT sin intercambios finales (#43)."""
    n = _check_int("num_qubits", num_qubits, low=2, high=MAX_QUBITS)
    max_state = (1 << n) - 1
    x = _check_int("input_state", input_state, low=0, high=max_state)

    builder = CircuitBuilder(n, name=f"tn_qft_n{n}_x{x}")
    for q in range(n):
        bit = (x >> (n - 1 - q)) & 1
        if bit:
            builder.x(q)
    for op in qft_operations(range(n)):
        builder.gate(op.gate, *op.qubits, params=op.params)
    return builder.build()


@dataclass(frozen=True, slots=True)
class CircuitContractionEstimate:
    """Estimación estructural del coste de contracción de una red tensorial (Markov y Shi 2008)."""

    num_qubits: int
    depth: int
    one_qubit_gates: int
    two_qubit_gates: int
    max_cut_entanglers: int
    estimated_treewidth_bound: int
    max_bond_upper_bound: int
    log2_max_tensor_size: float
    estimated_flops: float
    log10_flops: float

    def to_dict(self) -> dict[str, JSONValue]:
        return {
            "num_qubits": self.num_qubits,
            "depth": self.depth,
            "one_qubit_gates": self.one_qubit_gates,
            "two_qubit_gates": self.two_qubit_gates,
            "max_cut_entanglers": self.max_cut_entanglers,
            "estimated_treewidth_bound": self.estimated_treewidth_bound,
            "max_bond_upper_bound": self.max_bond_upper_bound,
            "log2_max_tensor_size": self.log2_max_tensor_size,
            "estimated_flops": self.estimated_flops,
            "log10_flops": self.log10_flops,
        }


def estimate_circuit_contraction_cost(circuit: Circuit) -> CircuitContractionEstimate:
    """Estima cotas de treewidth, tamaño máximo de tensor y FLOPs desde la IR (#43).

    En 1D, cada puerta de 2 qubits que cruza un corte ``(k | k+1)`` puede a lo sumo duplicar
    el rango de Schmidt (hasta el tope ``2^min(k+1, n-k-1)``). La suma de FLOPs MPS exactos
    sobre la cadena da una cota constructiva independiente de motor.
    """
    n = circuit.num_qubits
    depth = circuit.depth()
    one_q = 0
    two_q = 0
    cut_counts = [0] * max(0, n - 1)

    for op in circuit.operations:
        if len(op.qubits) == 1:
            one_q += 1
        elif len(op.qubits) >= 2:
            two_q += 1
            lo = min(op.qubits)
            hi = max(op.qubits)
            for cut in range(lo, hi):
                cut_counts[cut] += 1

    max_cut = max(cut_counts, default=0)
    # Cota efectiva por corte: min(cruces, min(izquierda, derecha)).
    eff_widths = [min(cut_counts[c], min(c + 1, n - c - 1)) for c in range(max(0, n - 1))]
    treewidth = max(eff_widths, default=1)
    max_bond_upper = 1 << treewidth
    # Tamaño máximo de tensor al aplicar una puerta 2q en MPS: 4 * chi^2 (tope 2^n).
    log2_tensor = float(min(n, 2 * treewidth + 2))

    # Proxy constructivo de FLOPs: 1q cuesta O(chi^2) y 2q cuesta O(chi^3) en contracción/SVD.
    chi = float(max_bond_upper)
    flops = max(1.0, float(one_q) * (4.0 * chi * chi) + float(two_q) * (16.0 * chi * chi * chi))
    return CircuitContractionEstimate(
        num_qubits=n,
        depth=depth,
        one_qubit_gates=one_q,
        two_qubit_gates=two_q,
        max_cut_entanglers=max_cut,
        estimated_treewidth_bound=treewidth,
        max_bond_upper_bound=max_bond_upper,
        log2_max_tensor_size=log2_tensor,
        estimated_flops=flops,
        log10_flops=math.log10(flops),
    )


def _pearson(xs: Sequence[float], ys: Sequence[float]) -> float:
    n = len(xs)
    mx = math.fsum(xs) / float(n)
    my = math.fsum(ys) / float(n)
    num = math.fsum((x - mx) * (y - my) for x, y in zip(xs, ys, strict=True))
    dx = math.sqrt(math.fsum((x - mx) ** 2 for x in xs))
    dy = math.sqrt(math.fsum((y - my) ** 2 for y in ys))
    if dx <= 0.0 or dy <= 0.0:
        return 0.0
    return min(1.0, max(-1.0, num / (dx * dy)))


def _average_ranks(values: Sequence[float]) -> list[float]:
    n = len(values)
    order = sorted(range(n), key=lambda i: values[i])
    ranks = [0.0] * n
    pos = 0
    while pos < n:
        end = pos + 1
        while end < n and values[order[end]] == values[order[pos]]:
            end += 1
        avg = 0.5 * float(pos + 1 + end)
        for k in range(pos, end):
            ranks[order[k]] = avg
        pos = end
    return ranks


def _spearman(xs: Sequence[float], ys: Sequence[float]) -> float:
    return _pearson(_average_ranks(xs), _average_ranks(ys))


@dataclass(frozen=True, slots=True)
class CorrelationReport:
    """Correlación coste estimado vs tiempo real medido con IC bootstrap (#43)."""

    sample_count: int
    confidence: float
    log_transform: bool
    pearson_r: float
    pearson_ci: tuple[float, float]
    spearman_rho: float
    spearman_ci: tuple[float, float]

    def to_dict(self) -> dict[str, JSONValue]:
        return {
            "sample_count": self.sample_count,
            "confidence": self.confidence,
            "log_transform": self.log_transform,
            "pearson_r": self.pearson_r,
            "pearson_ci": [self.pearson_ci[0], self.pearson_ci[1]],
            "spearman_rho": self.spearman_rho,
            "spearman_ci": [self.spearman_ci[0], self.spearman_ci[1]],
        }


def _bootstrap_ci(
    xs: Sequence[float],
    ys: Sequence[float],
    *,
    confidence: float,
    n_bootstrap: int,
    seed: int,
) -> tuple[tuple[float, float], tuple[float, float]]:
    n = len(xs)
    boot_seed = derive_seed(seed, EXPERIMENT_ID, "bootstrap_corr", n, n_bootstrap)
    rng = random.Random(boot_seed)  # noqa: S311 - bootstrap determinista por semilla
    p_samples: list[float] = []
    s_samples: list[float] = []
    for _ in range(n_bootstrap):
        idxs = [rng.randrange(n) for _ in range(n)]
        bx = [xs[i] for i in idxs]
        by = [ys[i] for i in idxs]
        p_samples.append(_pearson(bx, by))
        s_samples.append(_spearman(bx, by))

    p_samples.sort()
    s_samples.sort()
    alpha = 0.5 * (1.0 - confidence)
    lo_i = max(0, min(n_bootstrap - 1, math.floor(alpha * n_bootstrap)))
    hi_i = max(0, min(n_bootstrap - 1, math.ceil((1.0 - alpha) * n_bootstrap) - 1))
    return (p_samples[lo_i], p_samples[hi_i]), (s_samples[lo_i], s_samples[hi_i])


def correlate_cost_vs_time(
    estimated_costs: Sequence[float],
    measured_times_s: Sequence[float],
    *,
    confidence: float = 0.95,
    n_bootstrap: int = 1000,
    seed: int = 0,
) -> CorrelationReport:
    """Calcula Pearson y Spearman (en escala log10) con IC bootstrap (#43)."""
    if len(estimated_costs) != len(measured_times_s):
        raise ValueError("estimated_costs y measured_times_s deben tener la misma longitud")
    if len(estimated_costs) < 3:
        raise ValueError("se requieren al menos 3 observaciones para calcular correlación con IC")
    if not math.isfinite(confidence) or not 0.5 <= confidence < 1.0:
        raise ValueError(f"confidence debe estar en [0.5, 1.0); recibido {confidence}")
    if isinstance(n_bootstrap, bool) or n_bootstrap < 50:
        raise ValueError("n_bootstrap debe ser entero >= 50")

    xs_raw = [float(c) for c in estimated_costs]
    ys_raw = [float(t) for t in measured_times_s]
    if any(not math.isfinite(v) or v <= 0.0 for v in (*xs_raw, *ys_raw)):
        raise ValueError("costes y tiempos deben ser finitos y estrictamente positivos")

    xs = [math.log10(v) for v in xs_raw]
    ys = [math.log10(v) for v in ys_raw]

    r = _pearson(xs, ys)
    rho = _spearman(xs, ys)
    p_ci, s_ci = _bootstrap_ci(
        xs,
        ys,
        confidence=confidence,
        n_bootstrap=n_bootstrap,
        seed=seed,
    )
    return CorrelationReport(
        sample_count=len(xs),
        confidence=confidence,
        log_transform=True,
        pearson_r=r,
        pearson_ci=(min(p_ci[0], r), max(p_ci[1], r)),
        spearman_rho=rho,
        spearman_ci=(min(s_ci[0], rho), max(s_ci[1], rho)),
    )


@dataclass(frozen=True, slots=True)
class BondTradeoffPoint:
    """Observación individual de un barrido de ``max_bond`` en simulación MPS (#43)."""

    max_bond: int
    estimated_fidelity: float
    truncation_error: float
    wall_s: float
    statevector_l2_error: float | None = None

    def __post_init__(self) -> None:
        if isinstance(self.max_bond, bool) or self.max_bond < 1:
            raise ValueError("max_bond debe ser entero >= 1")
        if not 0.0 <= self.estimated_fidelity <= 1.0:
            raise ValueError("estimated_fidelity debe estar en [0, 1]")
        if not 0.0 <= self.truncation_error <= 1.0:
            raise ValueError("truncation_error debe estar en [0, 1]")
        if not math.isfinite(self.wall_s) or self.wall_s < 0.0:
            raise ValueError("wall_s debe ser finito y >= 0")


@dataclass(frozen=True, slots=True)
class BondTradeoffSummary:
    """Resumen del compromiso fidelidad / ``max_bond`` / tiempo (#43)."""

    points: tuple[BondTradeoffPoint, ...]
    monotone_fidelity: bool
    min_bond_for_95: int | None
    min_bond_for_99: int | None
    best_fidelity: float

    def to_dict(self) -> dict[str, JSONValue]:
        rows: list[JSONValue] = [
            {
                "max_bond": p.max_bond,
                "estimated_fidelity": p.estimated_fidelity,
                "truncation_error": p.truncation_error,
                "wall_s": p.wall_s,
                "statevector_l2_error": p.statevector_l2_error,
            }
            for p in self.points
        ]
        return {
            "points": rows,
            "monotone_fidelity": self.monotone_fidelity,
            "min_bond_for_95": self.min_bond_for_95,
            "min_bond_for_99": self.min_bond_for_99,
            "best_fidelity": self.best_fidelity,
        }


def summarize_bond_tradeoff(
    points: Sequence[BondTradeoffPoint],
    *,
    monotonicity_tol: float = 1e-6,
) -> BondTradeoffSummary:
    """Analiza la curva fidelidad vs ``max_bond`` ordenada por dimensión de enlace."""
    if not points:
        raise ValueError("se requiere al menos un BondTradeoffPoint")
    ordered = tuple(sorted(points, key=lambda p: p.max_bond))
    monotone = all(
        ordered[i + 1].estimated_fidelity + monotonicity_tol >= ordered[i].estimated_fidelity
        for i in range(len(ordered) - 1)
    )
    bond_95 = next((p.max_bond for p in ordered if p.estimated_fidelity >= 0.95), None)
    bond_99 = next((p.max_bond for p in ordered if p.estimated_fidelity >= 0.99), None)
    best_fid = max(p.estimated_fidelity for p in ordered)
    return BondTradeoffSummary(
        points=ordered,
        monotone_fidelity=monotone,
        min_bond_for_95=bond_95,
        min_bond_for_99=bond_99,
        best_fidelity=best_fid,
    )


class TensorNetworksExperiment:
    """Experimento ``tensor_networks.v1`` (protocolo :class:`~umbral.core.contracts.Experiment`)."""

    id: Final = EXPERIMENT_ID
    question: Final = (
        "¿Cómo escalan el coste de contracción y el compromiso fidelidad/bond dimension "
        "en circuitos aleatorios por capas y QFT?"
    )

    def parameters_schema(self) -> Mapping[str, JSONValue]:
        return {
            "$schema": "https://json-schema.org/draft/2020-12/schema",
            "type": "object",
            "required": ["family", "num_qubits"],
            "additionalProperties": False,
            "properties": {
                "family": {"type": "string", "enum": ["layered_random", "qft"]},
                "num_qubits": {"type": "integer", "minimum": 2, "maximum": MAX_QUBITS},
                "depth": {"type": "integer", "minimum": 1, "maximum": MAX_DEPTH},
                "seed": {"type": "integer", "minimum": 0},
                "entangler": {"type": "string", "enum": ["cz", "cx"]},
                "input_state": {"type": "integer", "minimum": 0},
            },
        }

    def build(self, params: Params) -> Circuit:
        family = str(params["family"])
        n = _check_int("num_qubits", params["num_qubits"], low=2, high=MAX_QUBITS)
        if family == "layered_random":
            depth = _check_int("depth", params.get("depth", 4), low=1, high=MAX_DEPTH)
            seed = int(cast("int", params.get("seed", 0)))
            ent = cast("EntanglerGate", str(params.get("entangler", "cz")))
            return layered_random_circuit(n, depth, seed=seed, entangler=ent)
        if family == "qft":
            x = int(cast("int", params.get("input_state", 0)))
            return qft_benchmark_circuit(n, input_state=x)
        raise ValueError(f"familia no soportada: {family!r}")

    def validate(self, params: Params, output: EngineOutput) -> Verdict:
        family = str(params["family"])
        n = _check_int("num_qubits", params["num_qubits"], low=2, high=MAX_QUBITS)

        if output.probabilities is not None:
            probs = output.probabilities
            total = math.fsum(probs.values())
            if abs(total - 1.0) > 1e-5:
                return Verdict("fail", f"distribución no normalizada: suma={total:.6f}")
            if any(len(bits) != n for bits in probs):
                return Verdict("fail", f"anchura de bitstring distinta de {n}")
            if family == "qft":
                expected = 1.0 / float(1 << n)
                max_err = max(
                    abs(probs.get(format(i, f"0{n}b"), 0.0) - expected) for i in range(1 << n)
                )
                if max_err <= QFT_PROB_TOLERANCE:
                    return Verdict(
                        "pass",
                        f"QFT uniforme exacta en {n} qubits (max_err={max_err:.2e})",
                        max_error=max_err,
                    )
                return Verdict(
                    "fail",
                    f"QFT difiere de 1/2^{n} en {max_err:.2e}",
                    max_error=max_err,
                )
            return Verdict(
                "pass",
                f"circuito layered_random válido en {n} qubits ({len(probs)} estados con soporte)",
                max_error=abs(total - 1.0),
            )

        if output.counts is not None:
            shots = sum(output.counts.values())
            if shots <= 0 or any(len(bits) != n for bits in output.counts):
                return Verdict("fail", "cuentas vacías o con anchura inválida")
            return Verdict("pass", f"muestreo válido en {n} qubits ({shots} shots)")

        return Verdict("inconclusive", "la salida no contiene probabilities ni counts")
