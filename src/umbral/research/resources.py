"""Estimación de recursos y brecha hasta un ECDLP de 256 bits (#92).

Tres piezas, cada cifra con su clase de evidencia (METHODOLOGY §2):

1. **Recuento exacto de la aritmética genérica de UMBRAL** (``simulated``). :func:`shor_counts`
   cuenta las puertas de los circuitos de Beauregard que construyen
   :func:`umbral.research.shor.order_finding_circuit` y
   :func:`umbral.research.dlp.discrete_log_circuit`, sin construir el ``Circuit``: reproduce la
   misma estructura, incluida la omisión de rotaciones de ángulo nulo. Los tests comprueban que
   coincide puerta a puerta con ``Circuit.count_ops()`` en todos los casos simulables.
2. **Forma cerrada y extrapolación** (``estimated``). :func:`beauregard_dense` es la misma cuenta
   con todas las rotaciones presentes, una cota superior del recuento exacto que se puede evaluar
   hasta n = 256 bits. :func:`scaling_rows` la tabula junto a la cota publicada de Roetteler et
   al. (2017) para el ECDLP y la retención que dejaría la pérdida agregada por ``cz`` observada
   en #89, extrapolada solo como orden de magnitud.
3. **Modelo de código de superficie** (``estimated``, supuestos declarados en
   :class:`SurfaceCodeModel`). :func:`surface_code_estimate` pasa de recursos lógicos a qubits
   físicos y tiempo con la fórmula heurística p_L ≈ A·(p/p_th)^((d+1)/2) por ciclo de código
   (Fowler et al., *PRA* 86, 032324, 2012, arXiv:1208.0928), para tasas físicas uniformes
   supuestas. Las magnitudes medidas por UMBRAL (la pérdida agregada por ``cz`` y la media de la
   calibración de IBM) no son una tasa física uniforme y no entran en el modelo (#140).

Las estimaciones publicadas (:data:`PUBLISHED_ECDLP_256`) son ``published``: UMBRAL no las ha
reproducido. Nada de este módulo se refiere a claves, direcciones o transacciones reales.
"""

from __future__ import annotations

import math
from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import Final, Literal

from umbral.research.arithmetic import mod_inverse, mod_pow
from umbral.research.ecdlp_toy import arithmetic_estimate
from umbral.research.reversible_ecc import toffoli_point_addition

__all__ = [
    "CALIBRATION_CZ_ERROR",
    "COUNTERFACTUAL_P_HEADER",
    "CZ_PER_GATE",
    "FOWLER_2012",
    "MEASURED_CZ_LOSS",
    "MEASURED_HALF_RETENTION_CZ",
    "PUBLISHED_ECDLP_256",
    "QEC_P_HEADER",
    "WILLOW_CYCLE_SECONDS",
    "WILLOW_EPS7",
    "WILLOW_LAMBDA",
    "BeauregardCounts",
    "EvidenceClass",
    "FailureBound",
    "GapRow",
    "LogicalErrorUnit",
    "PublishedEstimate",
    "QecRow",
    "ReviewStatus",
    "ScalingRow",
    "SensitivityRow",
    "SurfaceCodeEstimate",
    "SurfaceCodeModel",
    "ThresholdReference",
    "WillowRow",
    "beauregard_dense",
    "gap_markdown",
    "gap_rows",
    "max_error_for_retention",
    "qec_markdown",
    "qec_rows",
    "qec_sensitivity",
    "retention",
    "rotation_t_count",
    "scaling_markdown",
    "scaling_rows",
    "sensitivity_derivative",
    "sensitivity_markdown",
    "shor_counts",
    "surface_code_estimate",
    "willow_markdown",
    "willow_scenario",
]

EvidenceClass = Literal["hardware_measured", "published", "simulated", "estimated"]

CZ_PER_GATE: Final[Mapping[str, int]] = {"cz": 1, "cx": 1, "cp": 2, "swap": 3, "ccx": 6, "cswap": 8}
"""Puertas ``cz`` por puerta de la IR con la descomposición estándar y conectividad completa:
``cp`` con dos ``cx`` y tres rotaciones; ``ccx`` con seis ``cx`` (Nielsen y Chuang, fig. 4.9);
``cswap`` = ``cx``·``ccx``·``cx``. Sin el enrutado de un acoplamiento real, que añade ``cz``."""

MEASURED_CZ_LOSS: Final = 0.0089
"""ε: fracción de señal perdida por ``cz`` transpilada, ajustada a los 24 circuitos de QFT y QPE
ejecutados en ibm_marrakesh (#89, ``hardware_measured``; ±0,12 %). Es una observación de esa
familia de circuitos: junta el error de la ``cz``, el de lectura, las puertas de un qubit y la
decoherencia en reposo, y otros circuitos dan otra pendiente (la ejecución 9 dio una pérdida
aparente de 0,57 % a 1,01 % por ``cz``). No es el error físico de una puerta ni una tasa física
uniforme, y no es una entrada válida de :func:`surface_code_estimate` (#140)."""

MEASURED_HALF_RETENTION_CZ: Final = 81
"""m½: ``cz`` con las que la retención medida en #89 cae a 0,5 (``estimated`` desde el ajuste)."""

CALIBRATION_CZ_ERROR: Final = 0.0021
"""Media de los errores de ``cz`` publicados por IBM en la calibración de las aristas usadas en
#89 (de 0,13 % a 0,43 %; ``published``). Es una infidelidad media de benchmarking aleatorio que
incluye la capa de Cliffords de un qubit: describe una sola clase de error, no la tasa física
uniforme por operación que supone el modelo de superficie (#140)."""


# --- 1. Recuento exacto de la aritmética de Beauregard -------------------------------------


def _nonzero_rotations(constant: int, size: int) -> int:
    """Rotaciones no nulas de φADD(c) sobre ``size`` qubits: la del qubit k es nula si y solo si
    2^(k+1) divide a c (``umbral.research.shor._angle``)."""
    if constant == 0:
        return 0
    trailing = (constant & -constant).bit_length() - 1
    return size - min(trailing, size)


def _qft(size: int) -> Counter[str]:
    return Counter({"h": size, "cp": size * (size - 1) // 2})


def _modular_add(constant: int, modulus: int, size: int) -> Counter[str]:
    """φADD(c)MOD(N) con dos controles (shor._modular_add)."""
    c = _nonzero_rotations(constant, size)
    n = _nonzero_rotations(modulus, size)
    counts: Counter[str] = Counter()
    for _ in range(4):
        counts += _qft(size)
    counts += Counter({"cp": 3 * 3 * c + n, "cx": 3 * 2 * c + 2, "p": n, "x": 2})
    return counts


def _multiply_add(multiplier: int, modulus: int, bits: int) -> Counter[str]:
    size = bits + 1
    counts = _qft(size) + _qft(size)
    for i in range(bits):
        counts += _modular_add((multiplier << i) % modulus, modulus, size)
    return counts


def _controlled_multiply(multiplier: int, modulus: int, bits: int) -> Counter[str]:
    return (
        _multiply_add(multiplier, modulus, bits)
        + Counter({"cswap": bits})
        + _multiply_add(mod_inverse(multiplier, modulus), modulus, bits)
    )


def shor_counts(modulus: int, bases: Sequence[int], exponent_qubits: int) -> dict[str, int]:
    """Puertas exactas del circuito de Shor con aritmética de Beauregard y un registro de
    ``exponent_qubits`` qubits por base: ``bases = (a,)`` es la búsqueda de orden de
    ``shor_order.v1`` y ``bases = (g, h)`` el logaritmo discreto de ``discrete_log.v1``.
    Incluye las H iniciales, la X del registro de trabajo, las QFT inversas y las medidas."""
    if modulus < 3 or not bases or exponent_qubits < 1:
        raise ValueError("se necesita N ≥ 3, al menos una base y exponent_qubits ≥ 1")
    bits = modulus.bit_length()
    t = exponent_qubits
    registers = len(bases)
    counts: Counter[str] = Counter({"h": registers * t, "x": 1, "measure": registers * t})
    for base in bases:
        for j in range(t):
            counts += _controlled_multiply(mod_pow(base, 2**j, modulus), modulus, bits)
    for _ in range(registers):
        counts += _qft(t)
    return dict(counts)


# --- 2. Forma cerrada (todas las rotaciones presentes) -------------------------------------


@dataclass(frozen=True, slots=True)
class BeauregardCounts:
    """Recuento de la construcción de Beauregard con todas las rotaciones de φADD presentes.

    Es una cota superior de :func:`shor_counts` (las rotaciones nulas solo se omiten) y depende
    solo de n = bits del módulo, t y el número de registros de exponente."""

    field_bits: int
    exponent_qubits: int
    registers: int
    gate_counts: Mapping[str, int]

    @property
    def qubits(self) -> int:
        """Registros completos: R·t + 2n + 2 (los circuitos de UMBRAL)."""
        return self.registers * self.exponent_qubits + 2 * self.field_bits + 2

    @property
    def semiclassical_qubits(self) -> int:
        """2n + 3: un solo qubit de control reciclado con QFT semiclásica (Beauregard 2003)."""
        return 2 * self.field_bits + 3

    @property
    def cz_equivalent(self) -> int:
        """``cz`` con :data:`CZ_PER_GATE`, sin enrutado."""
        return sum(CZ_PER_GATE.get(g, 0) * c for g, c in self.gate_counts.items())

    @property
    def rotations(self) -> int:
        """Rotaciones z de ángulo arbitrario: tres por ``cp`` y una por ``p``. Las de ángulo π
        o π/2 son Clifford o casi; contarlas todas es una cota superior."""
        return 3 * self.gate_counts.get("cp", 0) + self.gate_counts.get("p", 0)

    @property
    def toffoli_like(self) -> int:
        """Puertas de tres qubits (``cswap``)."""
        return self.gate_counts.get("cswap", 0)


def beauregard_dense(field_bits: int, exponent_qubits: int, registers: int = 2) -> BeauregardCounts:
    """Forma cerrada, con m = n + 1 y R·t multiplicaciones controladas:

    - suma modular: 2m² + 8m ``cp``, 6m + 2 ``cx``, m ``p``, 4m ``h``, 2 ``x``;
    - multiplicación controlada: 2·(n sumas + 2 QFT de m qubits) y n ``cswap``;
    - más R·t ``h`` y medidas, una ``x`` y R QFT inversas de t qubits.

    El término dominante es 4·R·t·n·m² ``cp``: O(n⁴) para el logaritmo discreto con t = n."""
    n, t, r = field_bits, exponent_qubits, registers
    if n < 2 or t < 1 or r < 1:
        raise ValueError("se necesita n ≥ 2, t ≥ 1 y al menos un registro")
    m = n + 1
    add = Counter({"cp": 2 * m * m + 8 * m, "cx": 6 * m + 2, "p": m, "h": 4 * m, "x": 2})
    mult: Counter[str] = Counter({"cp": m * (m - 1), "h": 2 * m})
    for gate, count in add.items():
        mult[gate] += n * count
    cmult = Counter({gate: 2 * count for gate, count in mult.items()})
    cmult["cswap"] = n
    total: Counter[str] = Counter({"h": r * t, "x": 1, "measure": r * t})
    for gate, count in cmult.items():
        total[gate] += r * t * count
    total["h"] += r * t
    total["cp"] += r * t * (t - 1) // 2
    return BeauregardCounts(n, t, r, dict(total))


def retention(cz: int, loss: float = MEASURED_CZ_LOSS) -> float:
    """(1 - ε)^cz: fracción de señal que deja la pérdida por ``cz`` medida (modelo de #89)."""
    return math.exp(cz * math.log1p(-loss))


def max_error_for_retention(cz: int, target: float = 0.5) -> float:
    """ε máximo por ``cz`` para conservar ``target`` de la señal sin corrección de errores."""
    return -math.expm1(math.log(target) / cz)


def rotation_t_count(precision: float) -> float:
    """Puertas T para aproximar una rotación z con error ``precision``: 3·log₂(1/δ), el
    término dominante de Ross y Selinger (*QIC* 16, 901, 2016, arXiv:1403.2975)."""
    return 3 * math.log2(1 / precision)


@dataclass(frozen=True, slots=True)
class ScalingRow:
    """Una fila de la curva de escalado frente a n = log₂ p."""

    field_bits: int
    beauregard: BeauregardCounts
    rnsl_qubits: int
    rnsl_toffoli: float

    @property
    def retention(self) -> float:
        return retention(self.beauregard.cz_equivalent)


def scaling_rows(bits: Iterable[int]) -> list[ScalingRow]:
    """Logaritmo discreto de Shor con la aritmética de UMBRAL (dos registros de t = n qubits)
    frente a la cota de Roetteler et al. (2017) para el ECDLP del mismo n."""
    rows: list[ScalingRow] = []
    for n in bits:
        rnsl = arithmetic_estimate(n)
        rows.append(ScalingRow(n, beauregard_dense(n, n, 2), rnsl.qubits, rnsl.toffoli))
    return rows


# --- 3. Estimaciones publicadas ------------------------------------------------------------


ReviewStatus = Literal["peer_reviewed", "preprint"]


@dataclass(frozen=True, slots=True)
class PublishedEstimate:
    """Cifras de un trabajo publicado para el ECDLP de 256 bits (clase ``published``).

    ``source`` dice de qué parte del trabajo sale cada cifra y ``status`` si había pasado
    revisión por pares a la fecha de consulta (2026-12-11, revisión crítica de #15). Un
    ``preprint`` no se presenta como consenso.
    """

    key: str
    reference: str
    logical_qubits: int | None
    toffoli: float | None
    physical_qubits: float | None
    runtime: str
    assumptions: str
    source: str
    status: ReviewStatus


PUBLISHED_ECDLP_256: Final[tuple[PublishedEstimate, ...]] = (
    PublishedEstimate(
        "rnsl2017",
        "Roetteler, Naehrig, Svore y Lauter (2017), arXiv:1706.06752",
        2330,
        1.26e11,
        None,
        "—",
        "Recuento lógico; cotas 9n + 2⌈log₂ n⌉ + 10 qubits y 448n³log₂n + 4090n³ Toffolis",
        "§5, Tabla 2, fila de 256 bits",
        "peer_reviewed",
    ),
    PublishedEstimate(
        "litinski2023",
        "Litinski (2023), arXiv:2306.08585",
        6000,
        1.09e8,
        6000 * 1152,
        "10 min por clave (38 h en 2D local)",
        "Una instancia: (44k + 65)·10⁶ Toffolis con k = 1; los 5·10⁷ del título son por clave "
        "amortizados entre k ≥ 11 instancias. Volumen activo fotónico: 6000 módulos de 1152 "
        "qubits, ciclo de 10 µs, error al 10 % del umbral; 3000 qubits de memoria sobrestimados",
        "Resumen; fig. 2 y §2 a §2.2 (pp. 2, 10 y 11)",
        "preprint",
    ),
    PublishedEstimate(
        "babbush2026_low_toffoli",
        "Babbush et al. (2026), arXiv:2603.28846; PRX Quantum 7, 031001",
        1450,
        7e7,
        5e5,
        "≈ 18 min",
        "Superconductores, error físico 10⁻³, conectividad plana, ciclo de 1 µs; cotas "
        "(«menos de»); circuitos no publicados, validados con prueba de conocimiento cero",
        "Resumen; §II.B y fig. 2 (pp. 7 y 8)",
        "peer_reviewed",
    ),
    PublishedEstimate(
        "babbush2026_low_qubits",
        "Babbush et al. (2026), arXiv:2603.28846; PRX Quantum 7, 031001",
        1200,
        9e7,
        5e5,
        "≈ 23 min",
        "Igual que la variante anterior, con menos qubits lógicos y más Toffolis",
        "Resumen; §II.B y fig. 2 (pp. 7 y 8)",
        "peer_reviewed",
    ),
    PublishedEstimate(
        "cfs2026",
        "Chevignard, Fouque y Schrottenloher (2026), IACR ePrint 2026/280",
        1193,
        22 * 2**38.98,
        None,
        "—",
        "Recuento lógico; 22 ejecuciones independientes de 2^38,98 Toffolis cada una",
        "Resumen de ePrint (revisión del 2026-06-04)",
        "peer_reviewed",
    ),
    PublishedEstimate(
        "luo2026",
        "Luo et al. (2026), arXiv:2607.13816",
        835,
        2**30.88,
        None,
        "—",
        "Recuento lógico; medidas a mitad de circuito con corrección clásica",
        "§1.2, Tabla 2",
        "preprint",
    ),
    PublishedEstimate(
        "haner2026",
        "Häner et al. (2026), arXiv:2609.05625",
        1450,
        4e7,
        19397,
        "≈ 25,7 días",
        "Iones atrapados («Walking Cat»), circuitos de Schrottenloher; éxito estimado del 63 %",
        "Resumen",
        "preprint",
    ),
)


# --- 4. Modelo de código de superficie -----------------------------------------------------


LogicalErrorUnit = Literal["cycle", "step"]
"""Unidad de p_L: ``"cycle"`` (por ciclo de código, como Fowler et al. y Gidney y Ekerå) o
``"step"`` (por paso lógico, la convención anterior de UMBRAL, que se conserva solo para
reproducir las cifras históricas; #140)."""

FailureBound = Literal["union", "independent"]
"""Cómo se acumula el fallo: ``"union"`` (cota de la unión, suma de probabilidades) o
``"independent"`` (probabilidad exacta si los fallos de cada qubit y ciclo son independientes)."""


@dataclass(frozen=True, slots=True)
class SurfaceCodeModel:
    """Supuestos del modelo heurístico de código de superficie (todos declarados, ninguno medido).

    Es una fórmula de una línea, no una simulación con decodificador:

    - p es una tasa de error física **uniforme por oportunidad** (cada puerta, medida, reinicio y
      reposo del ciclo), supuesta;
    - p_L(d) = ``prefactor``·(p/``threshold``)^((d+1)/2) es el error lógico **por qubit lógico y
      por ciclo de código** (Fowler et al., *PRA* 86, 032324, 2012, ec. 11; Gidney y Ekerå,
      *Quantum* 5, 433, 2021);
    - un paso lógico no Clifford dura d ciclos de ``cycle_seconds``, así que un qubit lógico falla
      en un paso con probabilidad ≤ d·p_L (unión) o exactamente 1 - (1 - p_L)^d (independencia);
      las operaciones no Clifford van de una en una, un paso cada una, y las fábricas de estados
      mágicos nunca las frenan;
    - el algoritmo, con L qubits lógicos y S pasos (L·S·d ciclos de qubit lógico), falla con
      probabilidad ≤ ``failure_budget``: L·S·d·p_L(d) ≤ B con ``failure_bound = "union"``, o
      1 - (1 - p_L)^(L·S·d) ≤ B con ``"independent"``;
    - cada qubit lógico ocupa 2·(d+1)² qubits físicos y ``routing_overhead`` multiplica el total
      para el enrutado; las fábricas no se cuentan.

    ``logical_error_unit = "step"`` reproduce la convención anterior de UMBRAL (p_L por paso
    lógico, sin el factor d en el fallo). Solo sirve para regenerar las cifras históricas; no es
    la definición de las referencias (#140)."""

    threshold: float = 0.01
    """p_th: umbral de la tasa física uniforme."""
    prefactor: float = 0.1
    """A: prefactor de p_L."""
    cycle_seconds: float = 1e-6
    """Duración de un ciclo de código."""
    routing_overhead: float = 1.5
    """Factor de enrutado sobre los qubits físicos de los parches."""
    failure_budget: float = 0.1
    """B: probabilidad máxima de que falle el algoritmo completo."""
    max_distance: int = 4001
    """Mayor distancia impar que se busca."""
    logical_error_unit: LogicalErrorUnit = "cycle"
    failure_bound: FailureBound = "union"

    def __post_init__(self) -> None:
        if not 0 < self.threshold < 1:
            raise ValueError(f"se necesita 0 < threshold < 1, no {self.threshold}")
        if not self.prefactor > 0:
            raise ValueError(f"se necesita prefactor > 0, no {self.prefactor}")
        if not self.cycle_seconds > 0:
            raise ValueError(f"se necesita cycle_seconds > 0, no {self.cycle_seconds}")
        if not self.routing_overhead >= 1:
            raise ValueError(f"se necesita routing_overhead ≥ 1, no {self.routing_overhead}")
        if not 0 < self.failure_budget < 1:
            raise ValueError(f"se necesita 0 < failure_budget < 1, no {self.failure_budget}")
        if self.max_distance < 3 or self.max_distance % 2 == 0:
            raise ValueError(f"max_distance debe ser impar y ≥ 3, no {self.max_distance}")
        if self.logical_error_unit not in ("cycle", "step"):
            raise ValueError(f"logical_error_unit desconocida: {self.logical_error_unit!r}")
        if self.failure_bound not in ("union", "independent"):
            raise ValueError(f"failure_bound desconocido: {self.failure_bound!r}")

    def logical_error(self, physical_error: float, distance: int) -> float:
        """p_L(d) = A·(p/p_th)^((d+1)/2), en la unidad de ``logical_error_unit``."""
        return self.prefactor * (physical_error / self.threshold) ** ((distance + 1) / 2)


@dataclass(frozen=True, slots=True)
class SurfaceCodeEstimate:
    """Resultado de :func:`surface_code_estimate`. Sin solución, todo salvo ``physical_error``
    es ``None``."""

    physical_error: float
    """p: tasa de error física uniforme por oportunidad (supuesta)."""
    distance: int | None
    """d: menor distancia impar que cumple el presupuesto."""
    physical_qubits: float | None
    """Qubits físicos: ``routing_overhead``·L·2·(d+1)²."""
    runtime_seconds: float | None
    """Tiempo: ``code_cycles``·``cycle_seconds``."""
    logical_error_per_cycle: float | None = None
    """p_L(d) por qubit lógico y ciclo. ``None`` con la convención histórica por paso."""
    step_failure_bound: float | None = None
    """Fallo de un qubit lógico en un paso, cota de la unión: d·p_L (por paso: p_L)."""
    step_failure_independent: float | None = None
    """Fallo de un qubit lógico en un paso con independencia: 1 - (1 - p_L)^d (por paso: p_L)."""
    algorithm_failure: float | None = None
    """Fallo del algoritmo según ``failure_bound``; ≤ ``failure_budget``."""
    code_cycles: float | None = None
    """Ciclos de código del algoritmo: pasos·d."""

    @property
    def feasible(self) -> bool:
        return self.distance is not None


def surface_code_estimate(
    logical_qubits: int,
    non_clifford_steps: float,
    physical_error: float,
    model: SurfaceCodeModel | None = None,
) -> SurfaceCodeEstimate:
    """Menor distancia impar d con la que el algoritmo cumple el presupuesto de fallo (ver
    :class:`SurfaceCodeModel`), y los qubits físicos y el tiempo que implica. Sin solución si
    p ≥ umbral o d supera ``max_distance``."""
    m = model if model is not None else SurfaceCodeModel()
    if logical_qubits < 1 or non_clifford_steps <= 0 or not 0 < physical_error < 1:
        raise ValueError("se necesitan qubits lógicos ≥ 1, pasos > 0 y 0 < p < 1")
    ratio = physical_error / m.threshold
    if ratio >= 1:
        return SurfaceCodeEstimate(physical_error, None, None, None)
    per_cycle = m.logical_error_unit == "cycle"
    volume = logical_qubits * non_clifford_steps
    log_budget = math.log(m.failure_budget)
    log1p_budget = math.log1p(-m.failure_budget)
    for d in range(3, m.max_distance + 1, 2):
        cycles_per_step = d if per_cycle else 1
        if m.failure_bound == "union":
            log_failure = math.log(volume) + math.log(m.prefactor) + (d + 1) / 2 * math.log(ratio)
            if per_cycle:
                log_failure += math.log(d)
            accepted = log_failure <= log_budget
        else:
            p_l = m.logical_error(physical_error, d)
            accepted = p_l < 1 and volume * cycles_per_step * math.log1p(-p_l) >= log1p_budget
        if not accepted:
            continue
        p_l = m.logical_error(physical_error, d)
        if per_cycle:
            step_bound = d * p_l
            step_independent = -math.expm1(d * math.log1p(-p_l))
        else:
            step_bound = step_independent = p_l
        if m.failure_bound == "union":
            algorithm = volume * step_bound
        else:
            algorithm = -math.expm1(volume * cycles_per_step * math.log1p(-p_l))
        cycles = non_clifford_steps * d
        return SurfaceCodeEstimate(
            physical_error,
            d,
            m.routing_overhead * logical_qubits * 2 * (d + 1) ** 2,
            cycles * m.cycle_seconds,
            p_l if per_cycle else None,
            step_bound,
            step_independent,
            algorithm,
            cycles,
        )
    return SurfaceCodeEstimate(physical_error, None, None, None)


@dataclass(frozen=True, slots=True)
class QecRow:
    workload: str
    logical_qubits: int
    non_clifford_steps: float
    estimate: SurfaceCodeEstimate


def _umbral_workload() -> tuple[int, float]:
    """Logaritmo discreto de 256 bits con la aritmética de UMBRAL y QFT semiclásica: 2n + 3
    qubits lógicos; cada rotación con 3·log₂(1/δ) T (δ = 0,01 / rotaciones) y 4 T por paso no
    Clifford, el coste de un Toffoli (Jones, *PRA* 87, 022328, 2013)."""
    counts = beauregard_dense(256, 256, 2)
    rotations = counts.rotations
    t_gates = rotations * rotation_t_count(0.01 / rotations)
    return counts.semiclassical_qubits, t_gates / 4 + counts.toffoli_like


def qec_rows(
    physical_errors: Sequence[float], model: SurfaceCodeModel | None = None
) -> list[QecRow]:
    """Modelo de superficie para cuatro cargas de 256 bits y varias tasas físicas uniformes
    supuestas (no medidas: ver :data:`MEASURED_CZ_LOSS` y :data:`CALIBRATION_CZ_ERROR`). La
    última es el ECDLP con la suma de puntos de :mod:`umbral.research.reversible_ecc` (#47):
    14n + 10 qubits con QFT semiclásica y 2(n + 1) sumas de puntos."""
    umbral_qubits, umbral_steps = _umbral_workload()
    babbush = PUBLISHED_ECDLP_256[2]
    rnsl = PUBLISHED_ECDLP_256[0]
    workloads: list[tuple[str, int, float]] = [
        ("Babbush et al. 2026 (1450 q, 7·10⁷ Toffoli)", babbush.logical_qubits or 0, 7e7),
        ("Roetteler et al. 2017 (2330 q, 1,26·10¹¹ Toffoli)", rnsl.logical_qubits or 0, 1.26e11),
        ("UMBRAL, Beauregard, logaritmo discreto n = 256", umbral_qubits, umbral_steps),
        (
            "UMBRAL, aritmética reversible, ECDLP n = 256 (3594 q, 2,08·10¹⁰ Toffoli)",
            14 * 256 + 10,
            float(2 * 257 * toffoli_point_addition(256)),
        ),
    ]
    return [
        QecRow(name, qubits, steps, surface_code_estimate(qubits, steps, p, model))
        for name, qubits, steps in workloads
        for p in physical_errors
    ]


# --- 4b. Sensibilidad del modelo y escenario Willow (#140, P3) ------------------------------


@dataclass(frozen=True, slots=True)
class ThresholdReference:
    """Parámetros publicados de un umbral, para usarlos como una combinación más de la rejilla de
    :func:`qec_sensitivity`. Los umbrales por clase son solo una tabla de referencia: ninguna
    función de distancia los acepta, porque combinarlos exige una simulación con decodificador
    (#42)."""

    source: str
    prefactor: float
    threshold: float
    scope: str
    per: str
    class_thresholds: Mapping[str, float]
    """Umbral por paso de cada clase, con las demás clases a cero (no combinables)."""


FOWLER_2012: Final = ThresholdReference(
    source="Fowler et al., PRA 86, 032324 (2012), ec. 11 y ec. 13",
    prefactor=0.03,
    threshold=0.0057,
    scope="solo error lógico X",
    per="ciclo",
    class_thresholds={"datos (reposo)": 0.043, "medida": 0.12, "CNOT": 0.0125},
)
"""Fowler et al. 2012: p_L ≈ 0,03·(p/0,57 %)^((d+1)/2) por ciclo, solo errores lógicos X; y los
umbrales por paso de cada clase con las demás a cero (4,3 % datos, ≈ 12 % medida, 1,25 % CNOT)."""


@dataclass(frozen=True, slots=True)
class SensitivityRow:
    physical_error: float
    prefactor: float
    threshold: float
    budget: float
    unit: LogicalErrorUnit
    estimate: SurfaceCodeEstimate
    distance_continuous: float | None
    """Raíz continua de la frontera del presupuesto (antes de redondear a la impar)."""
    derivative: float | None
    """∂d/∂ln A = ∂d/∂ln(1/B) sobre la raíz continua: 2/|ln r| por paso y 2/(|ln r| - 2/d) por
    ciclo, con r = p/p_th."""


def _continuous_distance(
    volume: float, model: SurfaceCodeModel, physical_error: float
) -> float | None:
    """Raíz continua d* de ln(L·S·A) + [ln d] + (d+1)/2·ln r = ln B (unión), por bisección en la
    rama decreciente; ``None`` sin solución."""
    log_r = math.log(physical_error / model.threshold)
    if log_r >= 0:
        return None
    base = math.log(volume * model.prefactor) - math.log(model.failure_budget)
    per_cycle = model.logical_error_unit == "cycle"

    def g(d: float) -> float:
        return base + (math.log(d) if per_cycle else 0.0) + (d + 1) / 2 * log_r

    low = max(2 / -log_r, 1.0) if per_cycle else 1.0  # g decrece a partir de aquí
    high = float(model.max_distance)
    if g(low) <= 0:
        return low
    if g(high) > 0:
        return None
    for _ in range(200):
        mid = (low + high) / 2
        low, high = (mid, high) if g(mid) > 0 else (low, mid)
    return (low + high) / 2


def sensitivity_derivative(
    physical_error: float, threshold: float, distance: float, unit: LogicalErrorUnit
) -> float:
    """∂d/∂ln A = ∂d/∂ln(1/B) de la frontera continua del presupuesto (cota de la unión):
    2/|ln r| por paso y 2/(|ln r| - 2/d) por ciclo, con r = p/p_th (#140, D6)."""
    log_r = abs(math.log(physical_error / threshold))
    if unit == "step":
        return 2 / log_r
    if log_r <= 2 / distance:
        raise ValueError("fuera de la rama decreciente: |ln r| ≤ 2/d")
    return 2 / (log_r - 2 / distance)


def qec_sensitivity(  # noqa: PLR0913 - carga y las cinco rejillas, keyword-only
    logical_qubits: int,
    steps: float,
    *,
    physical_errors: Sequence[float],
    prefactors: Sequence[float],
    thresholds: Sequence[float],
    budgets: Sequence[float],
    units: Sequence[LogicalErrorUnit] = ("cycle",),
) -> list[SensitivityRow]:
    """Distancia del modelo de superficie para cada combinación de p, A, p_th, B y unidad. Cada
    fila es :func:`surface_code_estimate` con un :class:`SurfaceCodeModel` construido para esa
    combinación (cota de la unión): no hay otra fórmula. La unidad es una columna explícita."""
    rows: list[SensitivityRow] = []
    for unit in units:
        for p in physical_errors:
            for threshold in thresholds:
                for prefactor in prefactors:
                    for budget in budgets:
                        model = SurfaceCodeModel(
                            threshold=threshold,
                            prefactor=prefactor,
                            failure_budget=budget,
                            logical_error_unit=unit,
                        )
                        estimate = surface_code_estimate(logical_qubits, steps, p, model)
                        root = _continuous_distance(logical_qubits * steps, model, p)
                        derivative = (
                            None
                            if root is None
                            else sensitivity_derivative(p, threshold, root, unit)
                        )
                        rows.append(
                            SensitivityRow(
                                p, prefactor, threshold, budget, unit, estimate, root, derivative
                            )
                        )
    return rows


@dataclass(frozen=True, slots=True)
class WillowRow:
    lam: float
    eps7: float
    distance: int | None
    logical_error_per_cycle: float | None
    physical_qubits: float | None
    runtime_seconds: float | None


WILLOW_EPS7: Final = 1.43e-3
"""ε₇: error lógico por ciclo del código de distancia 7 de Willow con decodificador neuronal
offline (Google Quantum AI, *Nature* 638, 920, 2025; ``published``)."""

WILLOW_LAMBDA: Final = 2.14
"""Λ = ε_d/ε_(d+2) = 2,14 ± 0,02 en Willow (misma fuente; ``published``)."""

WILLOW_CYCLE_SECONDS: Final = 1.1e-6
"""Ciclo de corrección de Willow, 1,1 µs (misma fuente; ``published``)."""


def willow_scenario(  # noqa: PLR0913 - carga y parámetros publicados, keyword-only
    logical_qubits: int,
    steps: float,
    *,
    lam: float = WILLOW_LAMBDA,
    eps7: float = WILLOW_EPS7,
    cycle_seconds: float = WILLOW_CYCLE_SECONDS,
    budget: float = 0.1,
    routing_overhead: float = 1.5,
    max_distance: int = 4001,
) -> WillowRow:
    """Escenario ilustrativo con los datos de Willow, independiente de p y p_th: menor d impar con
    L·S·d·ε_d ≤ B (d ciclos por paso, cota de la unión, como el modelo) y
    ε_d = ε₇·Λ^(-(d-7)/2) por ciclo. Físicos con el encaje del modelo (2·(d+1)²·enrutado).

    Cinco supuestos, ninguno demostrado: Λ constante desde d = 7 hasta d (Willow ve un suelo
    aparente y ráfagas); la misma tasa en L qubits lógicos simultáneos; memoria igual a cómputo;
    el decodificador offline vale en tiempo real; hardware de Google, no de IBM. No es una
    conversión a p/p_th y no se combina con datos de IBM."""
    if logical_qubits < 1 or steps <= 0 or lam <= 1 or not 0 < eps7 < 1 or not 0 < budget < 1:
        raise ValueError("se necesitan L ≥ 1, pasos > 0, Λ > 1, 0 < ε₇ < 1 y 0 < B < 1")
    volume = logical_qubits * steps
    for d in range(7, max_distance + 1, 2):
        eps = eps7 * lam ** (-(d - 7) / 2)
        if volume * d * eps <= budget:
            return WillowRow(
                lam,
                eps7,
                d,
                eps,
                routing_overhead * logical_qubits * 2 * (d + 1) ** 2,
                steps * d * cycle_seconds,
            )
    return WillowRow(lam, eps7, None, None, None, None)


def sensitivity_markdown(rows: Sequence[SensitivityRow]) -> str:
    """Tabla Markdown de :func:`qec_sensitivity`."""
    lines = [
        "| p supuesto (uniforme) | A | p_th | B | p_L por | d | d continua "
        "| ∂d/∂ln A = ∂d/∂ln(1/B) | Qubits físicos | Tiempo |",
        "|---:|---:|---:|---:|---|---:|---:|---:|---:|---|",
    ]
    for row in rows:
        e = row.estimate
        solved = e.distance is not None and e.physical_qubits is not None
        cells = (
            _percent(row.physical_error),
            f"{row.prefactor:g}".replace(".", ","),
            _percent(row.threshold),
            f"{row.budget:g}".replace(".", ","),
            "ciclo" if row.unit == "cycle" else "paso",
            str(e.distance) if solved else "—",
            "—"
            if row.distance_continuous is None
            else f"{row.distance_continuous:.2f}".replace(".", ","),
            "—" if row.derivative is None else f"{row.derivative:.3f}".replace(".", ","),
            _sci(e.physical_qubits) if solved and e.physical_qubits is not None else "sin solución",
            _duration(e.runtime_seconds) if solved and e.runtime_seconds is not None else "—",
        )
        lines.append("| " + " | ".join(cells) + " |")
    return "\n".join(lines) + "\n"


def willow_markdown(rows: Sequence[WillowRow]) -> str:
    """Tabla Markdown de :func:`willow_scenario`."""
    lines = [
        "| Λ | ε₇ por ciclo | d | ε_d por ciclo | Qubits físicos | Tiempo |",
        "|---:|---:|---:|---:|---:|---|",
    ]
    for row in rows:
        solved = row.distance is not None
        cells = (
            f"{row.lam:.2f}".replace(".", ","),
            _sci(row.eps7),
            str(row.distance) if solved else "—",
            _sci(row.logical_error_per_cycle) if row.logical_error_per_cycle else "—",
            _sci(row.physical_qubits) if row.physical_qubits else "sin solución",
            _duration(row.runtime_seconds) if row.runtime_seconds else "—",
        )
        lines.append("| " + " | ".join(cells) + " |")
    return "\n".join(lines) + "\n"


# --- 5. Tabla de brecha --------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class GapRow:
    dimension: str
    measured: str
    measured_class: EvidenceClass
    required: str
    required_class: EvidenceClass
    factor: float | None
    """Cociente necesario / medido, o ``None`` si las dos columnas son magnitudes distintas que no
    se pueden dividir (por ejemplo, una pérdida agregada frente a una tasa física)."""


def gap_rows() -> list[GapRow]:
    """Lo medido por UMBRAL en hardware frente a lo que exige el ECDLP de 256 bits según la
    estimación publicada más baja (Babbush et al. 2026, variante de 1450 qubits lógicos), con el
    modelo de superficie de :func:`surface_code_estimate` y p = 10⁻³ (el supuesto de los autores).

    La pérdida agregada por ``cz`` y la media de la calibración de IBM salen en filas propias y
    sin factor: no son la tasa física uniforme que supone el modelo (#140)."""
    babbush = PUBLISHED_ECDLP_256[2]
    estimate = qec_rows([1e-3])[0].estimate
    measured_cz = 122
    measured_depth = 448
    ghz_qubits = 8
    distance = estimate.distance or 0
    cycles = estimate.code_cycles or 0
    required_logical = SurfaceCodeModel().failure_budget / ((babbush.logical_qubits or 0) * cycles)
    rows = [
        GapRow(
            "Qubits entrelazados (GHZ con F > 0,5)",
            str(ghz_qubits),
            "hardware_measured",
            f"{babbush.logical_qubits} lógicos",
            "published",
            (babbush.logical_qubits or 0) / ghz_qubits,
        ),
        GapRow(
            "Qubits físicos",
            "156 en ibm_marrakesh (8 usados a la vez)",
            "published",
            "< 5·10⁵",
            "published",
            5e5 / 156,
        ),
        GapRow(
            "Puertas de dos qubits con señal útil",
            f"{measured_cz} con señal (ECDLP de juguete, #91); m½ ≈ {MEASURED_HALF_RETENTION_CZ}",
            "hardware_measured",
            "7·10⁷ Toffolis lógicos",
            "published",
            7e7 / MEASURED_HALF_RETENTION_CZ,
        ),
        GapRow(
            "Pérdida de señal por `cz` (observación agregada)",
            f"{_percent(MEASURED_CZ_LOSS)} en QFT y QPE (#89); otros circuitos dan otra pendiente",
            "hardware_measured",
            "Sin equivalente: el modelo pide una tasa física uniforme, no una pérdida agregada",
            "estimated",
            None,
        ),
        GapRow(
            "Error de `cz` publicado por IBM (calibración)",
            f"{_percent(CALIBRATION_CZ_ERROR)} de media en las aristas de #89 "
            "(benchmarking aleatorio con la capa de un qubit)",
            "published",
            f"p ≤ 10⁻³ uniforme en todas las operaciones (supuesto); "
            f"p_L ≤ {_sci(required_logical)} por qubit lógico y ciclo",
            "estimated",
            None,
        ),
        GapRow(
            "Profundidad",
            f"{measured_depth} capas con señal (ECDLP de juguete, #91)",
            "hardware_measured",
            f"{_sci(cycles)} ciclos de corrección (d = {distance}, "
            f"{_duration(estimate.runtime_seconds or 0)} a 1 µs por ciclo)",
            "estimated",
            cycles / measured_depth,
        ),
    ]
    return rows


# --- Formato ------------------------------------------------------------------------------

_SUPERSCRIPT: Final = str.maketrans("0123456789-", "⁰¹²³⁴⁵⁶⁷⁸⁹⁻")


def _sci(value: float) -> str:
    """Notación científica con coma decimal: 1,23·10⁴; enteros pequeños tal cual."""
    if value == 0:
        return "0"
    if abs(value) < 1e4 and float(value).is_integer():
        return str(int(value))
    exponent = math.floor(math.log10(abs(value)))
    mantissa = value / 10**exponent
    if round(abs(mantissa), 2) >= 10:  # pragma: no cover - redondeo en el borde
        mantissa, exponent = mantissa / 10, exponent + 1
    return f"{mantissa:.2f}".replace(".", ",") + "·10" + str(exponent).translate(_SUPERSCRIPT)


def _power(value: float) -> str:
    """Orden de magnitud de un número muy pequeño: 10⁻¹²³ (sin desbordar a 0)."""
    return "10" + str(math.floor(value)).translate(_SUPERSCRIPT)


def scaling_markdown(rows: Sequence[ScalingRow]) -> str:
    lines = [
        "| n | Qubits (registros completos) | Qubits (semiclásica) | `cz` equivalentes "
        "| Rotaciones | `cswap` | Retención extrapolando ε observado | ε máx. para retener 0,5 "
        "| RNSL: qubits | RNSL: Toffolis |",
        "|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for row in rows:
        b = row.beauregard
        log10_retention = b.cz_equivalent * math.log1p(-MEASURED_CZ_LOSS) / math.log(10)
        cells = (
            str(row.field_bits),
            str(b.qubits),
            str(b.semiclassical_qubits),
            _sci(b.cz_equivalent),
            _sci(b.rotations),
            _sci(b.toffoli_like),
            _power(log10_retention),
            _sci(max_error_for_retention(b.cz_equivalent)),
            str(row.rnsl_qubits),
            _sci(row.rnsl_toffoli),
        )
        lines.append("| " + " | ".join(cells) + " |")
    return "\n".join(lines) + "\n"


QEC_P_HEADER: Final = "p físico supuesto (uniforme)"
"""Encabezado de la columna de p en la tabla de estimaciones: tasas uniformes supuestas."""

COUNTERFACTUAL_P_HEADER: Final = "Valor introducido en p por el modelo anterior (solo histórico)"
"""Encabezado de la columna de p en el contrafactual histórico (#140): valores que el modelo
anterior metía en la variable p, que no son tasas físicas."""


def qec_markdown(rows: Sequence[QecRow], p_header: str = QEC_P_HEADER) -> str:
    """Tabla Markdown de :func:`qec_rows`. ``p_header`` solo cambia el texto del encabezado de la
    columna de p (el contrafactual usa :data:`COUNTERFACTUAL_P_HEADER`)."""
    lines = [
        f"| Carga | Qubits lógicos | Pasos no Clifford | {p_header} | d "
        "| Qubits físicos | Tiempo |",
        "|---|---:|---:|---:|---:|---:|---|",
    ]
    for row in rows:
        e = row.estimate
        if e.distance is None or e.physical_qubits is None or e.runtime_seconds is None:
            d, physical, time = "—", "sin solución (p ≥ umbral)", "—"
            if e.physical_error < SurfaceCodeModel().threshold:
                physical = "sin solución (d > 4001)"
        else:
            d, physical, time = (
                str(e.distance),
                _sci(e.physical_qubits),
                _duration(e.runtime_seconds),
            )
        p = _percent(e.physical_error)
        cells = (row.workload, str(row.logical_qubits), _sci(row.non_clifford_steps), p, d)
        lines.append("| " + " | ".join((*cells, physical, time)) + " |")
    return "\n".join(lines) + "\n"


def _percent(value: float) -> str:
    return f"{100 * value:.2f} %".replace(".", ",")


def _duration(seconds: float) -> str:
    for unit, size in (("años", 365.25 * 86400), ("días", 86400), ("h", 3600), ("min", 60)):
        if seconds >= size:
            return f"{seconds / size:.1f} {unit}".replace(".", ",")
    return f"{seconds:.1f} s".replace(".", ",")


def _factor(value: float | None) -> str:
    if value is None:
        return "no comparable"
    return _sci(round(value)) if value >= 10 else f"{value:.1f}".replace(".", ",")


def gap_markdown(rows: Sequence[GapRow]) -> str:
    lines = [
        "| Dimensión | Medido o disponible | Clase | Necesario (256 bits) | Clase | Factor |",
        "|---|---|---|---|---|---:|",
    ]
    for row in rows:
        cells = (
            row.dimension,
            row.measured,
            f"`{row.measured_class}`",
            row.required,
            f"`{row.required_class}`",
            _factor(row.factor),
        )
        lines.append("| " + " | ".join(cells) + " |")
    return "\n".join(lines) + "\n"
