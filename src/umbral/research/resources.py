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
   al. (2017) para el ECDLP y la retención que dejaría la pérdida por ``cz`` medida en #89.
3. **Modelo de código de superficie** (``estimated``, supuestos declarados en
   :class:`SurfaceCodeModel`). :func:`surface_code_estimate` pasa de recursos lógicos a qubits
   físicos y tiempo con la fórmula heurística p_L ≈ A·(p/p_th)^((d+1)/2) (Fowler et al., *PRA*
   86, 032324, 2012, arXiv:1208.0928), para las tasas de error medidas en hardware y para las
   supuestas por la literatura.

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
    "CZ_PER_GATE",
    "MEASURED_CZ_LOSS",
    "MEASURED_HALF_RETENTION_CZ",
    "PUBLISHED_ECDLP_256",
    "BeauregardCounts",
    "EvidenceClass",
    "GapRow",
    "PublishedEstimate",
    "QecRow",
    "ReviewStatus",
    "ScalingRow",
    "SurfaceCodeEstimate",
    "SurfaceCodeModel",
    "beauregard_dense",
    "gap_markdown",
    "gap_rows",
    "max_error_for_retention",
    "qec_markdown",
    "qec_rows",
    "retention",
    "rotation_t_count",
    "scaling_markdown",
    "scaling_rows",
    "shor_counts",
    "surface_code_estimate",
]

EvidenceClass = Literal["hardware_measured", "published", "simulated", "estimated"]

CZ_PER_GATE: Final[Mapping[str, int]] = {"cz": 1, "cx": 1, "cp": 2, "swap": 3, "ccx": 6, "cswap": 8}
"""Puertas ``cz`` por puerta de la IR con la descomposición estándar y conectividad completa:
``cp`` con dos ``cx`` y tres rotaciones; ``ccx`` con seis ``cx`` (Nielsen y Chuang, fig. 4.9);
``cswap`` = ``cx``·``ccx``·``cx``. Sin el enrutado de un acoplamiento real, que añade ``cz``."""

MEASURED_CZ_LOSS: Final = 0.0089
"""ε: fracción de señal perdida por ``cz`` transpilada, ajustada a los 24 circuitos de QFT y QPE
ejecutados en ibm_marrakesh (#89, ``hardware_measured``; ±0,12 %). Junta el error de la ``cz``,
el de lectura, las puertas de un qubit y la decoherencia en reposo: no es el error físico de una
puerta."""

MEASURED_HALF_RETENTION_CZ: Final = 81
"""m½: ``cz`` con las que la retención medida en #89 cae a 0,5 (``estimated`` desde el ajuste)."""

CALIBRATION_CZ_ERROR: Final = 0.0021
"""Media de los errores de ``cz`` publicados por IBM en la calibración de las aristas usadas en
#89 (de 0,13 % a 0,43 %). Es el dato del proveedor registrado con la ejecución."""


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


@dataclass(frozen=True, slots=True)
class SurfaceCodeModel:
    """Supuestos del modelo (todos declarados, ninguno medido salvo la tasa física si se pasa
    una medida).

    - p_L(d) = ``prefactor``·(p/``threshold``)^((d+1)/2) por qubit lógico y paso lógico
      (Fowler et al. 2012; Gidney y Ekerå, *Quantum* 5, 433, 2021, usan la misma forma);
    - un paso lógico son d ciclos de ``cycle_seconds``; las operaciones no Clifford se ejecutan
      de una en una, un paso cada una, y las fábricas de estados mágicos nunca las frenan;
    - cada qubit lógico ocupa 2·(d+1)² qubits físicos y ``routing_overhead`` multiplica el total
      para el enrutado; las fábricas no se cuentan;
    - el algoritmo falla con probabilidad ≤ ``failure_budget`` (unión de cotas)."""

    threshold: float = 0.01
    prefactor: float = 0.1
    cycle_seconds: float = 1e-6
    routing_overhead: float = 1.5
    failure_budget: float = 0.1
    max_distance: int = 4001


@dataclass(frozen=True, slots=True)
class SurfaceCodeEstimate:
    physical_error: float
    distance: int | None
    physical_qubits: float | None
    runtime_seconds: float | None

    @property
    def feasible(self) -> bool:
        return self.distance is not None


def surface_code_estimate(
    logical_qubits: int,
    non_clifford_steps: float,
    physical_error: float,
    model: SurfaceCodeModel | None = None,
) -> SurfaceCodeEstimate:
    """Menor distancia impar d con L·pasos·p_L(d) ≤ presupuesto, y los qubits físicos y el
    tiempo que implica. Sin solución si p ≥ umbral o d supera ``max_distance``."""
    m = model if model is not None else SurfaceCodeModel()
    if logical_qubits < 1 or non_clifford_steps <= 0 or not 0 < physical_error < 1:
        raise ValueError("se necesitan qubits lógicos ≥ 1, pasos > 0 y 0 < p < 1")
    ratio = physical_error / m.threshold
    if ratio >= 1:
        return SurfaceCodeEstimate(physical_error, None, None, None)
    log_budget = math.log(m.failure_budget)
    for d in range(3, m.max_distance + 1, 2):
        volume = logical_qubits * non_clifford_steps
        log_failure = math.log(volume) + math.log(m.prefactor) + (d + 1) / 2 * math.log(ratio)
        if log_failure <= log_budget:
            physical = m.routing_overhead * logical_qubits * 2 * (d + 1) ** 2
            runtime = non_clifford_steps * d * m.cycle_seconds
            return SurfaceCodeEstimate(physical_error, d, physical, runtime)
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
    """Modelo de superficie para cuatro cargas de 256 bits y varias tasas de error físico. La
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


# --- 5. Tabla de brecha --------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class GapRow:
    dimension: str
    measured: str
    measured_class: EvidenceClass
    required: str
    required_class: EvidenceClass
    factor: float


def gap_rows() -> list[GapRow]:
    """Lo medido por UMBRAL en hardware frente a lo que exige el ECDLP de 256 bits según la
    estimación publicada más baja (Babbush et al. 2026, variante de 1450 qubits lógicos)."""
    babbush = PUBLISHED_ECDLP_256[2]
    model = qec_rows([1e-3])[0].estimate
    measured_cz = 122
    measured_depth = 448
    ghz_qubits = 8
    distance = model.distance or 0
    cycles = 7e7 * distance
    required_logical = SurfaceCodeModel().failure_budget / ((babbush.logical_qubits or 0) * 7e7)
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
            "Error por operación",
            f"{_percent(MEASURED_CZ_LOSS)} por cz (agregado)",
            "hardware_measured",
            f"10⁻³ físico con QEC; p_L ≤ {_sci(required_logical)} lógico",
            "estimated",
            MEASURED_CZ_LOSS / 1e-3,
        ),
        GapRow(
            "Profundidad",
            f"{measured_depth} capas con señal (ECDLP de juguete, #91)",
            "hardware_measured",
            f"{_sci(cycles)} ciclos de corrección (d = {distance}, "
            f"{_duration(model.runtime_seconds or 0)} a 1 µs por ciclo)",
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
        "| Rotaciones | `cswap` | Retención con ε medido | ε máx. para retener 0,5 "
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


def qec_markdown(rows: Sequence[QecRow]) -> str:
    lines = [
        "| Carga | Qubits lógicos | Pasos no Clifford | p físico | d | Qubits físicos | Tiempo |",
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
            _sci(round(row.factor)) if row.factor >= 10 else f"{row.factor:.1f}".replace(".", ","),
        )
        lines.append("| " + " | ".join(cells) + " |")
    return "\n".join(lines) + "\n"
