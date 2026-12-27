"""Recursos lógicos del algoritmo de Shor para el ECDLP con la aritmética de UMBRAL (#47).

Junta la suma de puntos controlada de :mod:`umbral.research.reversible_ecc` (#134) en el
algoritmo completo y la compara con las estimaciones publicadas. Supuestos, todos declarados:

- **2(n + 1) sumas de puntos controladas**, t = n + 1 qubits por exponente (por la cota de
  Hasse, el orden r < 2ⁿ⁺¹). Roetteler et al. (2017) cuentan 2n.
- **QFT semiclásica** (Griffiths y Niu, *PRL* 76, 3228, 1996): un solo qubit de control que se
  mide y se reutiliza, así que los qubits lógicos son los de una suma de puntos, 14n + 10
  (13n + 9 con la división fusionada de #142).
- La QFT semiclásica solo añade rotaciones de un qubit controladas clásicamente: no suma Toffoli.
- El registro de punto empieza en s·G con s uniforme en [1, r). Los recuentos ignoran los casos
  excepcionales: con ese s, la fracción media de caminos con alguna suma excepcional es como mucho
  4t/(r - 1) (demostrado, :func:`~umbral.research.reversible_ecc.average_exceptional_bound`;
  < 2⁻²⁴⁵ a 256 bits si G tiene orden primo) y la probabilidad de éxito cambia como mucho en
  √(2ε). Supone además que cada componente es correcto para todo n, lo que solo está probado
  exhaustivamente en tamaños pequeños y muestreado hasta 256 bits (#141).

Los recuentos son exactos para la construcción de UMBRAL (clase ``simulated``): salen de la forma
cerrada de la suma de puntos, que los tests comparan con el generador de circuitos. Las cifras de
otros trabajos son ``published`` (:data:`umbral.research.resources.PUBLISHED_ECDLP_256` y la
tabla 1 de Roetteler et al.). Nada aquí usa claves ni curvas reales (UMBRAL-0008).
"""

from __future__ import annotations

import math
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Final

from umbral.research.resources import PUBLISHED_ECDLP_256
from umbral.research.reversible_arithmetic import KaliskiMethod, toffoli_formula
from umbral.research.reversible_ecc import (
    DivisionMethod,
    MultiplicationMethod,
    point_addition_qubits,
    toffoli_point_addition,
)

__all__ = [
    "ESTIMATE_BITS",
    "RNSL_TABLE1",
    "T_PER_TOFFOLI",
    "ComponentRow",
    "EcdlpEstimate",
    "component_markdown",
    "component_rows",
    "ecdlp_estimate",
    "ecdlp_exact_estimate",
    "ecdlp_exact_markdown",
    "ecdlp_exact_rows",
    "ecdlp_kaliski_markdown",
    "ecdlp_markdown",
    "ecdlp_rows",
    "ecdlp_variants_markdown",
    "literature_markdown",
    "point_additions",
]

ESTIMATE_BITS: Final = (8, 16, 32, 64, 128, 192, 256)

T_PER_TOFFOLI: Final = 7
"""Puertas T por Toffoli sin medidas ni ancillas (Amy, Maslov, Mosca y Roetteler, *IEEE TCAD*
32(6), 2013). Con medidas y corrección clásica bastan 4 (Jones, *PRA* 87, 022328, 2013)."""


_SUPERSCRIPT: Final = str.maketrans("0123456789-", "⁰¹²³⁴⁵⁶⁷⁸⁹⁻")


def _sci(value: float) -> str:
    """Notación científica con coma decimal (1,23·10⁴), como en :mod:`umbral.research.resources`;
    enteros pequeños tal cual."""
    if abs(value) < 1e4 and float(value).is_integer():
        return str(int(value))
    exponent = math.floor(math.log10(abs(value)))
    mantissa = value / 10**exponent
    if round(abs(mantissa), 2) >= 10:  # pragma: no cover - redondeo en el borde
        mantissa, exponent = mantissa / 10, exponent + 1
    return f"{mantissa:.2f}".replace(".", ",") + "·10" + str(exponent).translate(_SUPERSCRIPT)


def point_additions(n: int) -> int:
    """Sumas de puntos controladas del algoritmo: 2(n + 1)."""
    return 2 * (n + 1)


@dataclass(frozen=True, slots=True)
class EcdlpEstimate:
    """Algoritmo de Shor para el ECDLP sobre un primo de n bits con la construcción de UMBRAL."""

    field_bits: int
    additions: int
    logical_qubits: int
    toffoli: int
    division: DivisionMethod = "bennett"
    multiplication: MultiplicationMethod = "standard"
    exact: bool = False
    flags: int = 0
    kaliski: KaliskiMethod = "restoring"

    @property
    def t_gates(self) -> int:
        return T_PER_TOFFOLI * self.toffoli


def ecdlp_estimate(
    n: int,
    division: DivisionMethod = "bennett",
    *,
    kaliski: KaliskiMethod = "restoring",
) -> EcdlpEstimate:
    """Estimación con la división de la línea base (``"bennett"``, #47) o con la división
    fusionada (``"fused"``, #142). ``kaliski="shared"`` activa el comparador de #239."""
    if n < 2:
        raise ValueError(f"n debe ser ≥ 2; recibido {n}")
    additions = point_additions(n)
    return EcdlpEstimate(
        n,
        additions,
        point_addition_qubits(n, division),
        additions * toffoli_point_addition(n, division, kaliski=kaliski),
        division=division,
        kaliski=kaliski,
    )


def ecdlp_rows(
    bits: Sequence[int] = ESTIMATE_BITS,
    division: DivisionMethod = "bennett",
    *,
    kaliski: KaliskiMethod = "restoring",
) -> list[EcdlpEstimate]:
    return [ecdlp_estimate(n, division, kaliski=kaliski) for n in bits]


def ecdlp_exact_estimate(
    n: int,
    *,
    division: DivisionMethod = "fused",
    multiplication: MultiplicationMethod = "direct",
    flags: int = 4,
    kaliski: KaliskiMethod = "restoring",
) -> EcdlpEstimate:
    """Estimación con la suma exacta de #223 (``+1`` qubit de infinito y ``flags`` banderas,
    ``1 <= flags <= 4``; por defecto la cota superior 4) y el producto elegido de #233.

    El coste por suma es ``toffoli_point_addition(n, division, multiplication) +
    flags·(8n + 4)`` Toffoli y ``point_addition_qubits(n, division) + 1 + flags`` qubits.
    Como en la línea base, se asumen ``2(n + 1)`` sumas y QFT semiclásica de un control."""
    if n < 2:
        raise ValueError(f"n debe ser ≥ 2; recibido {n}")
    if not 1 <= flags <= 4:
        raise ValueError(f"flags debe estar entre 1 y 4; recibido {flags}")
    additions = point_additions(n)
    toffoli = additions * (
        toffoli_point_addition(n, division, multiplication, kaliski) + flags * (8 * n + 4)
    )
    qubits = point_addition_qubits(n, division) + 1 + flags
    return EcdlpEstimate(
        n,
        additions,
        qubits,
        toffoli,
        division=division,
        multiplication=multiplication,
        exact=True,
        flags=flags,
        kaliski=kaliski,
    )


def ecdlp_exact_rows(
    bits: Sequence[int] = ESTIMATE_BITS,
    *,
    division: DivisionMethod = "fused",
    multiplication: MultiplicationMethod = "direct",
    flags: int = 4,
    kaliski: KaliskiMethod = "restoring",
) -> list[EcdlpEstimate]:
    return [
        ecdlp_exact_estimate(
            n,
            division=division,
            multiplication=multiplication,
            flags=flags,
            kaliski=kaliski,
        )
        for n in bits
    ]


def _log2(n: int) -> float:
    return math.log2(n)


RNSL_TABLE1: Final[dict[str, tuple[Callable[[int], float], Callable[[int], int]]]] = {
    "mod_mul": (lambda n: 16 * n * n * _log2(n) - 26.3 * n * n, lambda n: 5 * n + 4),
    "mod_square": (lambda n: 16 * n * n * _log2(n) - 26.3 * n * n, lambda n: 4 * n + 5),
    "mod_inv": (
        lambda n: 32 * n * n * _log2(n),
        lambda n: 7 * n + 2 * math.ceil(_log2(n)) + 9,
    ),
    "point_addition": (
        lambda n: 224 * n * n * _log2(n) + 2045 * n * n,
        lambda n: 9 * n + 2 * math.ceil(_log2(n)) + 10,
    ),
}
"""Toffoli y qubits de Roetteler, Naehrig, Svore y Lauter (2017, arXiv:1706.06752, tabla 1 y
§5): multiplicación y cuadrado de Montgomery, inversión y suma de puntos controlada. Sus
sumadores de constantes no usan ancillas y cuestan O(n log n) Toffoli; los de UMBRAL cargan la
constante en n ancillas y cuestan 2n."""


@dataclass(frozen=True, slots=True)
class ComponentRow:
    operation: str
    umbral_toffoli: int
    umbral_qubits: int
    rnsl_toffoli: float
    rnsl_qubits: int


_UMBRAL_QUBITS: Final[dict[str, Callable[[int], int]]] = {
    "mod_mul": lambda n: 5 * n + 4,
    "mod_square": lambda n: 4 * n + 4,
    "mod_inv": lambda n: 12 * n + 6,
    "point_addition": lambda n: 14 * n + 10,
}


def component_rows(n: int = 256) -> list[ComponentRow]:
    rows: list[ComponentRow] = []
    for op, (rnsl_toffoli, rnsl_qubits) in RNSL_TABLE1.items():
        toffoli = (
            toffoli_point_addition(n) if op == "point_addition" else toffoli_formula(op, n)  # pyright: ignore[reportArgumentType]
        )
        rows.append(
            ComponentRow(op, toffoli, _UMBRAL_QUBITS[op](n), rnsl_toffoli(n), rnsl_qubits(n))
        )
    return rows


_NAMES: Final = {
    "mod_mul": "Multiplicación modular",
    "mod_square": "Cuadrado modular",
    "mod_inv": "Inversión modular",
    "point_addition": "Suma de puntos controlada",
}


def component_markdown(rows: Sequence[ComponentRow]) -> str:
    lines = [
        "| Operación | Toffoli UMBRAL | Toffoli RNSL | Cociente | Qubits UMBRAL | Qubits RNSL |",
        "|---|---:|---:|---:|---:|---:|",
    ]
    for r in rows:
        lines.append(
            f"| {_NAMES[r.operation]} | {_sci(r.umbral_toffoli)} | {_sci(r.rnsl_toffoli)} | "
            f"{r.rnsl_toffoli / r.umbral_toffoli:.1f}".replace(".", ",")
            + f" | {r.umbral_qubits} | {r.rnsl_qubits} |"
        )
    return "\n".join(lines)


def ecdlp_markdown(rows: Sequence[EcdlpEstimate]) -> str:
    lines = [
        "| n | Sumas de puntos | Qubits lógicos | Toffoli | T (7 por Toffoli) |",
        "|---:|---:|---:|---:|---:|",
    ]
    lines += [
        f"| {r.field_bits} | {r.additions} | {r.logical_qubits} | {_sci(r.toffoli)} | "
        f"{_sci(r.t_gates)} |"
        for r in rows
    ]
    return "\n".join(lines)


def ecdlp_exact_markdown(rows: Sequence[EcdlpEstimate]) -> str:
    lines = [
        "| n | Sumas de puntos | Qubits lógicos | Toffoli | T (7 por Toffoli) |",
        "|---:|---:|---:|---:|---:|",
    ]
    lines += [
        f"| {r.field_bits} | {r.additions} | {r.logical_qubits} | {_sci(r.toffoli)} | "
        f"{_sci(r.t_gates)} |"
        for r in rows
    ]
    return "\n".join(lines)


def ecdlp_variants_markdown(n: int = 256) -> str:
    """Comparación a n bits entre línea base, suma exacta y producto directo (#237)."""
    rows: list[tuple[str, EcdlpEstimate]] = [
        ("Línea base #47", ecdlp_estimate(n, "bennett")),
        ("Fusionada #142", ecdlp_estimate(n, "fused")),
        (
            "Exacta + producto directo #223/#233",
            ecdlp_exact_estimate(n, division="fused", multiplication="direct"),
        ),
        (
            "Exacta, producto estándar, fusionada",
            ecdlp_exact_estimate(n, division="fused", multiplication="standard"),
        ),
        (
            "Exacta + producto directo, Bennett",
            ecdlp_exact_estimate(n, division="bennett", multiplication="direct"),
        ),
    ]
    base = rows[1][1].toffoli
    lines = [
        "| Variante | División | Producto | Banderas | Qubits lógicos | Toffoli | T | "
        "Toffoli / fusionada #142 |",
        "|---|---|---|---:|---:|---:|---:|---:|",
    ]
    for label, estimate in rows:
        flags = str(estimate.flags) if estimate.exact else "—"
        ratio = estimate.toffoli / base
        ratio_text = (
            "1"
            if not estimate.exact and estimate.division == "fused"
            else (f"{ratio:.2f}".replace(".", ","))
        )
        lines.append(
            f"| {label} | `{estimate.division}` | `{estimate.multiplication}` | {flags} | "
            f"{estimate.logical_qubits} | {_sci(estimate.toffoli)} | {_sci(estimate.t_gates)} | "
            f"{ratio_text} |"
        )
    return "\n".join(lines)


def ecdlp_kaliski_markdown(n: int = 256) -> str:
    """Comparación a n bits entre la estimación exacta de #237 y el Kaliski compartido #239."""
    rows: list[tuple[str, EcdlpEstimate]] = [
        (
            "Exacta + producto directo #237",
            ecdlp_exact_estimate(n, division="fused", multiplication="direct"),
        ),
        (
            "Exacta + producto directo + Kaliski compartido #239/#248/#250/#254/#259",
            ecdlp_exact_estimate(n, division="fused", multiplication="direct", kaliski="shared"),
        ),
    ]
    base = rows[0][1].toffoli
    lines = [
        "| Variante | Kaliski | Qubits lógicos | Toffoli | T (7 por Toffoli) | "
        "Toffoli / base #237 |",
        "|---|---|---:|---:|---:|---:|",
    ]
    for label, estimate in rows:
        ratio = estimate.toffoli / base
        ratio_text = "1" if estimate.kaliski == "restoring" else f"{ratio:.3f}".replace(".", ",")
        lines.append(
            f"| {label} | `{estimate.kaliski}` | {estimate.logical_qubits} | "
            f"{_sci(estimate.toffoli)} | {_sci(estimate.t_gates)} | {ratio_text} |"
        )
    return "\n".join(lines)


def literature_markdown(n: int = 256) -> str:
    """UMBRAL frente a cada estimación publicada de :data:`PUBLISHED_ECDLP_256`."""
    ours = ecdlp_estimate(n)
    fused = ecdlp_estimate(n, "fused")
    lines = [
        "| Trabajo | Estado | Qubits lógicos | Toffoli | Toffoli de UMBRAL / publicado |",
        "|---|---|---:|---:|---:|",
        f"| UMBRAL, aritmética reversible (este trabajo) | `simulated` | {ours.logical_qubits} | "
        f"{_sci(ours.toffoli)} | 1 |",
        f"| UMBRAL, con la división fusionada (#142) | `simulated` | {fused.logical_qubits} | "
        f"{_sci(fused.toffoli)} | — |",
    ]
    for est in PUBLISHED_ECDLP_256:
        if est.toffoli is None or est.logical_qubits is None:
            continue
        ratio = ours.toffoli / est.toffoli
        status = "revisado" if est.status == "peer_reviewed" else "preprint"
        lines.append(
            f"| {est.reference} | {status} | {est.logical_qubits} | {_sci(est.toffoli)} | "
            + (f"{ratio:.2g}" if ratio < 10 else f"{ratio:.0f}").replace(".", ",")
            + " |"
        )
    return "\n".join(lines)
