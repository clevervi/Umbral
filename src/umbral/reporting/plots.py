"""Gráficos comparativos estáticos en SVG reproducibles y con incertidumbre (#60, M8).

Funciones puras ``datos -> SVG`` implementadas solo con la biblioteca estándar y ``umbral.core``
(sin JS pesado ni dependencias gráficas externas, respetando ``ARCHITECTURE.md`` §2):

- :func:`plot_scaling_svg`: tiempo o memoria frente a qubits (o eje numérico) por serie, con
  barras de error obligatorias y escala lineal o logarítmica en Y.
- :func:`plot_pareto_svg`: frentes de Pareto 2D con cruces de incertidumbre en ambos ejes y
  frontera no dominada destacada.
- :func:`plot_qec_curve_svg`: curvas QEC (tasa de error lógico frente a error físico o distancia)
  con intervalos de confianza obligatorios y escala semilog/log-log.
- :func:`plot_bundle_scaling_svg`: puente directo desde :class:`~umbral.reporting.ReportBundle`
  separando estrictamente por ``result_kind``.

Todo gráfico incrusta ``<title>``, ``<desc>``, ``<metadata>`` con ``run_ids``, ``result_kind``,
``evidence_class`` y etiqueta de incertidumbre, y usa la paleta Okabe-Ito apta para daltonismo.
"""

from __future__ import annotations

import json
import math
from collections.abc import Sequence
from dataclasses import dataclass
from html import escape
from typing import Final, Literal

from umbral.reporting.generator import ReportBundle, ResultKind

__all__ = [
    "OKABE_ITO_PALETTE",
    "PLOT_SCHEMA",
    "ChartMeta",
    "ChartSeries",
    "DataPoint",
    "ParetoPoint",
    "pareto_frontier",
    "plot_bundle_scaling_svg",
    "plot_pareto_svg",
    "plot_qec_curve_svg",
    "plot_scaling_svg",
]

PLOT_SCHEMA: Final = "umbral.plot.v1"

OKABE_ITO_PALETTE: Final[tuple[str, ...]] = (
    "#0072B2",
    "#D55E00",
    "#009E73",
    "#CC79A7",
    "#E69F00",
    "#56B4E9",
    "#333333",
)
"""Paleta Okabe-Ito accesible para daltonismo."""

_WIDTH: Final = 760
_HEIGHT: Final = 440
_LEFT: Final = 82
_RIGHT: Final = 24
_TOP: Final = 66
_BOTTOM: Final = 78

ParetoDirection = Literal["min", "max"]


def _check_finite(value: float, name: str) -> None:
    if not math.isfinite(value):
        raise ValueError(f"{name} debe ser finito; recibido {value!r}")


@dataclass(frozen=True, slots=True)
class DataPoint:
    """Punto 1D con incertidumbre vertical obligatoria (``y_low <= y <= y_high``)."""

    x: float
    y: float
    y_low: float
    y_high: float
    run_id: str
    label: str = ""

    def __post_init__(self) -> None:
        _check_finite(self.x, "x")
        _check_finite(self.y, "y")
        _check_finite(self.y_low, "y_low")
        _check_finite(self.y_high, "y_high")
        if not (self.y_low <= self.y <= self.y_high):
            raise ValueError(
                f"incertidumbre inválida: y_low={self.y_low} <= y={self.y} <= y_high={self.y_high}"
            )
        if not self.run_id.strip():
            raise ValueError("todo punto debe llevar un run_id trazable")


@dataclass(frozen=True, slots=True)
class ParetoPoint:
    """Punto 2D con incertidumbre obligatoria en ambos ejes para análisis de Pareto."""

    x: float
    x_low: float
    x_high: float
    y: float
    y_low: float
    y_high: float
    label: str
    run_id: str

    def __post_init__(self) -> None:
        for name, val in (
            ("x", self.x),
            ("x_low", self.x_low),
            ("x_high", self.x_high),
            ("y", self.y),
            ("y_low", self.y_low),
            ("y_high", self.y_high),
        ):
            _check_finite(val, name)
        if not (self.x_low <= self.x <= self.x_high):
            raise ValueError("incertidumbre X inválida: se requiere x_low <= x <= x_high")
        if not (self.y_low <= self.y <= self.y_high):
            raise ValueError("incertidumbre Y inválida: se requiere y_low <= y <= y_high")
        if not self.run_id.strip():
            raise ValueError("todo punto de Pareto debe llevar un run_id trazable")


@dataclass(frozen=True, slots=True)
class ChartSeries:
    """Serie nombrada de puntos con incertidumbre."""

    name: str
    points: tuple[DataPoint, ...]

    def __post_init__(self) -> None:
        if not self.name.strip():
            raise ValueError("el nombre de serie no puede estar vacío")
        if not self.points:
            raise ValueError(f"la serie {self.name!r} no tiene puntos")


@dataclass(frozen=True, slots=True)
class ChartMeta:
    """Metadatos obligatorios de trazabilidad y evidencia incrustados en el SVG."""

    title: str
    x_label: str
    y_label: str
    result_kind: ResultKind
    evidence_class: str
    uncertainty_label: str
    run_ids: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if not self.title.strip():
            raise ValueError("title no puede estar vacío")
        if not self.uncertainty_label.strip():
            raise ValueError("uncertainty_label es obligatorio (#60)")
        if not self.evidence_class.strip():
            raise ValueError("evidence_class es obligatorio")


def _transform(val: float, use_log: bool) -> float:
    if not use_log:
        return val
    if val <= 0.0:
        raise ValueError(f"escala logarítmica requiere valores > 0; recibido {val}")
    return math.log10(val)


def _padded_bounds(values: Sequence[float]) -> tuple[float, float]:
    lo = min(values)
    hi = max(values)
    if lo == hi:
        pad = 1.0 if lo == 0.0 else abs(lo) * 0.15
        return lo - pad, hi + pad
    pad = (hi - lo) * 0.08
    return lo - pad, hi + pad


def _map_x(val: float, x_lo: float, x_hi: float) -> float:
    span = _WIDTH - _LEFT - _RIGHT
    return _LEFT + ((val - x_lo) / (x_hi - x_lo)) * span


def _map_y(val: float, y_lo: float, y_hi: float) -> float:
    span = _HEIGHT - _TOP - _BOTTOM
    return _TOP + span - ((val - y_lo) / (y_hi - y_lo)) * span


def _fmt_tick(raw_transformed: float, use_log: bool) -> str:
    val = 10.0**raw_transformed if use_log else raw_transformed
    if use_log and abs(raw_transformed - round(raw_transformed)) < 1e-6:
        return f"1e{round(raw_transformed):d}"
    return f"{val:.4g}"


def _marker_svg(cx: float, cy: float, color: str, shape_idx: int) -> str:
    r = 4.2
    kind = shape_idx % 4
    if kind == 0:
        return f'<circle cx="{cx:.2f}" cy="{cy:.2f}" r="{r:.1f}" fill="{color}" />'
    if kind == 1:
        return (
            f'<rect x="{cx - r:.2f}" y="{cy - r:.2f}" '
            f'width="{2 * r:.1f}" height="{2 * r:.1f}" fill="{color}" />'
        )
    if kind == 2:
        pts = (
            f"{cx:.2f},{cy - r:.2f} {cx + r:.2f},{cy:.2f} "
            f"{cx:.2f},{cy + r:.2f} {cx - r:.2f},{cy:.2f}"
        )
        return f'<polygon points="{pts}" fill="{color}" />'
    pts = f"{cx:.2f},{cy - r:.2f} {cx + r:.2f},{cy + r:.2f} {cx - r:.2f},{cy + r:.2f}"
    return f'<polygon points="{pts}" fill="{color}" />'


def _svg_header_and_frame(
    meta: ChartMeta,
    run_ids: Sequence[str],
    chart_type: str,
    bounds: tuple[float, float, float, float],
    log_axes: tuple[bool, bool],
) -> list[str]:
    x_lo, x_hi, y_lo, y_hi = bounds
    log_x, log_y = log_axes
    unique_runs = sorted(set(run_ids))
    meta_json = json.dumps(
        {
            "schema": PLOT_SCHEMA,
            "chart_type": chart_type,
            "result_kind": meta.result_kind,
            "evidence_class": meta.evidence_class,
            "uncertainty": meta.uncertainty_label,
            "run_ids": unique_runs,
        },
        sort_keys=True,
        ensure_ascii=False,
    )
    subtitle = (
        f"Origen: {meta.result_kind} | Evidencia: {meta.evidence_class} | "
        f"Incertidumbre: {meta.uncertainty_label}"
    )
    plot_bottom = _HEIGHT - _BOTTOM
    plot_right = _WIDTH - _RIGHT

    lines = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {_WIDTH} {_HEIGHT}" '
        f'width="{_WIDTH}" height="{_HEIGHT}" role="img" '
        f'aria-label="{escape(meta.title)}">',
        f"  <title>{escape(meta.title)}</title>",
        f"  <desc>{escape(subtitle)}</desc>",
        f"  <metadata>{escape(meta_json)}</metadata>",
        '  <rect x="0" y="0" width="100%" height="100%" fill="#FFFFFF" />',
        f'  <text x="{_WIDTH / 2:.1f}" y="26" text-anchor="middle" '
        'font-family="sans-serif" font-size="16" font-weight="bold" fill="#111111">'
        f"{escape(meta.title)}</text>",
        f'  <text x="{_WIDTH / 2:.1f}" y="46" text-anchor="middle" '
        'font-family="sans-serif" font-size="11" fill="#444444">'
        f"{escape(subtitle)}</text>",
        f'  <rect x="{_LEFT}" y="{_TOP}" width="{plot_right - _LEFT}" '
        f'height="{plot_bottom - _TOP}" fill="#FAFAFA" stroke="#CCCCCC" stroke-width="1" />',
    ]

    for step in range(5):
        frac = step / 4.0
        xv = x_lo + frac * (x_hi - x_lo)
        px = _map_x(xv, x_lo, x_hi)
        lines.append(
            f'  <line x1="{px:.2f}" y1="{_TOP}" x2="{px:.2f}" y2="{plot_bottom}" '
            'stroke="#E5E5E5" stroke-width="1" />'
        )
        lines.append(
            f'  <text x="{px:.2f}" y="{plot_bottom + 18}" text-anchor="middle" '
            f'font-family="sans-serif" font-size="11" fill="#333333">'
            f"{escape(_fmt_tick(xv, log_x))}</text>"
        )

        yv = y_lo + frac * (y_hi - y_lo)
        py = _map_y(yv, y_lo, y_hi)
        lines.append(
            f'  <line x1="{_LEFT}" y1="{py:.2f}" x2="{plot_right}" y2="{py:.2f}" '
            'stroke="#E5E5E5" stroke-width="1" />'
        )
        lines.append(
            f'  <text x="{_LEFT - 8}" y="{py + 4:.2f}" text-anchor="end" '
            f'font-family="sans-serif" font-size="11" fill="#333333">'
            f"{escape(_fmt_tick(yv, log_y))}</text>"
        )

    lines.append(
        f'  <text x="{(_LEFT + plot_right) / 2:.1f}" y="{_HEIGHT - 30}" text-anchor="middle" '
        'font-family="sans-serif" font-size="12" fill="#222222">'
        f"{escape(meta.x_label)}</text>"
    )
    lines.append(
        f'  <text x="18" y="{(_TOP + plot_bottom) / 2:.1f}" text-anchor="middle" '
        f'font-family="sans-serif" font-size="12" fill="#222222" '
        f'transform="rotate(-90 18 {(_TOP + plot_bottom) / 2:.1f})">'
        f"{escape(meta.y_label)}</text>"
    )
    footer = f"run_ids: {', '.join(unique_runs[:4])}" + (
        f" (+{len(unique_runs) - 4})" if len(unique_runs) > 4 else ""
    )
    lines.append(
        f'  <text x="{_LEFT}" y="{_HEIGHT - 10}" font-family="monospace" '
        f'font-size="9.5" fill="#666666">{escape(footer)}</text>'
    )
    return lines


def _render_series_chart(
    series: Sequence[ChartSeries],
    meta: ChartMeta,
    *,
    chart_type: str,
    log_x: bool = False,
    log_y: bool = False,
) -> str:
    if not series:
        raise ValueError("se requiere al menos una serie para generar el gráfico")

    xs: list[float] = []
    ys: list[float] = []
    run_ids: list[str] = list(meta.run_ids)
    for s in series:
        for p in s.points:
            xs.append(_transform(p.x, log_x))
            ys.extend(
                [
                    _transform(p.y_low, log_y),
                    _transform(p.y, log_y),
                    _transform(p.y_high, log_y),
                ]
            )
            run_ids.append(p.run_id)

    x_lo, x_hi = _padded_bounds(xs)
    y_lo, y_hi = _padded_bounds(ys)
    lines = _svg_header_and_frame(
        meta, run_ids, chart_type, (x_lo, x_hi, y_lo, y_hi), (log_x, log_y)
    )

    legend_x = _LEFT + 10
    legend_y = _TOP + 16
    for idx, s in enumerate(series):
        color = OKABE_ITO_PALETTE[idx % len(OKABE_ITO_PALETTE)]
        ordered = sorted(s.points, key=lambda p: p.x)
        coords: list[str] = []
        for p in ordered:
            px = _map_x(_transform(p.x, log_x), x_lo, x_hi)
            py = _map_y(_transform(p.y, log_y), y_lo, y_hi)
            py_lo = _map_y(_transform(p.y_low, log_y), y_lo, y_hi)
            py_hi = _map_y(_transform(p.y_high, log_y), y_lo, y_hi)
            coords.append(f"{px:.2f},{py:.2f}")
            lines.append(
                f'  <line class="error-bar" x1="{px:.2f}" y1="{py_hi:.2f}" '
                f'x2="{px:.2f}" y2="{py_lo:.2f}" stroke="{color}" stroke-width="1.5" />'
            )
            lines.append(
                f'  <line class="error-cap" x1="{px - 4:.2f}" y1="{py_hi:.2f}" '
                f'x2="{px + 4:.2f}" y2="{py_hi:.2f}" stroke="{color}" stroke-width="1.3" />'
            )
            lines.append(
                f'  <line class="error-cap" x1="{px - 4:.2f}" y1="{py_lo:.2f}" '
                f'x2="{px + 4:.2f}" y2="{py_lo:.2f}" stroke="{color}" stroke-width="1.3" />'
            )
        if len(coords) >= 2:
            lines.append(
                f'  <polyline fill="none" stroke="{color}" stroke-width="2" '
                f'points="{" ".join(coords)}" />'
            )
        for p in ordered:
            px = _map_x(_transform(p.x, log_x), x_lo, x_hi)
            py = _map_y(_transform(p.y, log_y), y_lo, y_hi)
            lines.append("  " + _marker_svg(px, py, color, idx))

        ly = legend_y + idx * 18
        lines.append("  " + _marker_svg(float(legend_x), float(ly - 3), color, idx))
        lines.append(
            f'  <text x="{legend_x + 10}" y="{ly}" font-family="sans-serif" '
            f'font-size="11" fill="#111111">{escape(s.name)}</text>'
        )

    lines.append("</svg>")
    return "\n".join(lines) + "\n"


def plot_scaling_svg(
    series: Sequence[ChartSeries],
    meta: ChartMeta,
    *,
    log_y: bool = False,
) -> str:
    """Genera un SVG reproducible de escalado (tiempo o memoria vs qubits) con barras de error."""
    return _render_series_chart(series, meta, chart_type="scaling", log_x=False, log_y=log_y)


def plot_qec_curve_svg(
    series: Sequence[ChartSeries],
    meta: ChartMeta,
    *,
    log_x: bool = True,
    log_y: bool = True,
) -> str:
    """Genera un SVG de curvas QEC (error lógico vs error físico o distancia) con incertidumbre."""
    return _render_series_chart(series, meta, chart_type="qec_curve", log_x=log_x, log_y=log_y)


def _dominates(
    a: ParetoPoint,
    b: ParetoPoint,
    x_dir: ParetoDirection,
    y_dir: ParetoDirection,
) -> bool:
    ax, bx = (a.x, b.x) if x_dir == "min" else (-a.x, -b.x)
    ay, by = (a.y, b.y) if y_dir == "min" else (-a.y, -b.y)
    return ax <= bx and ay <= by and (ax < bx or ay < by)


def pareto_frontier(
    points: Sequence[ParetoPoint],
    *,
    x_direction: ParetoDirection = "min",
    y_direction: ParetoDirection = "min",
) -> tuple[ParetoPoint, ...]:
    """Devuelve los puntos no dominados ordenados por ``x`` ascendente."""
    frontier = [
        p
        for idx, p in enumerate(points)
        if not any(
            _dominates(other, p, x_direction, y_direction)
            for j, other in enumerate(points)
            if j != idx
        )
    ]
    frontier.sort(key=lambda p: (p.x, p.y))
    return tuple(frontier)


def plot_pareto_svg(
    points: Sequence[ParetoPoint],
    meta: ChartMeta,
    *,
    x_direction: ParetoDirection = "min",
    y_direction: ParetoDirection = "min",
) -> str:
    """Genera un SVG de frente de Pareto 2D con cruces de incertidumbre en ambos ejes."""
    if not points:
        raise ValueError("se requiere al menos un punto para el frente de Pareto")

    xs = [v for p in points for v in (p.x_low, p.x, p.x_high)]
    ys = [v for p in points for v in (p.y_low, p.y, p.y_high)]
    x_lo, x_hi = _padded_bounds(xs)
    y_lo, y_hi = _padded_bounds(ys)
    run_ids = [*meta.run_ids, *(p.run_id for p in points)]
    lines = _svg_header_and_frame(meta, run_ids, "pareto", (x_lo, x_hi, y_lo, y_hi), (False, False))

    front = pareto_frontier(points, x_direction=x_direction, y_direction=y_direction)
    front_set = set(front)
    if len(front) >= 2:
        front_coords = " ".join(
            f"{_map_x(p.x, x_lo, x_hi):.2f},{_map_y(p.y, y_lo, y_hi):.2f}" for p in front
        )
        lines.append(
            f'  <polyline class="pareto-frontier" fill="none" stroke="{OKABE_ITO_PALETTE[0]}" '
            f'stroke-width="2" stroke-dasharray="6,3" points="{front_coords}" />'
        )

    for p in points:
        is_front = p in front_set
        color = OKABE_ITO_PALETTE[0] if is_front else "#888888"
        px = _map_x(p.x, x_lo, x_hi)
        px_lo = _map_x(p.x_low, x_lo, x_hi)
        px_hi = _map_x(p.x_high, x_lo, x_hi)
        py = _map_y(p.y, y_lo, y_hi)
        py_lo = _map_y(p.y_low, y_lo, y_hi)
        py_hi = _map_y(p.y_high, y_lo, y_hi)
        lines.append(
            f'  <line class="error-bar" x1="{px_lo:.2f}" y1="{py:.2f}" '
            f'x2="{px_hi:.2f}" y2="{py:.2f}" stroke="{color}" stroke-width="1.3" />'
        )
        lines.append(
            f'  <line class="error-bar" x1="{px:.2f}" y1="{py_hi:.2f}" '
            f'x2="{px:.2f}" y2="{py_lo:.2f}" stroke="{color}" stroke-width="1.3" />'
        )
        lines.append("  " + _marker_svg(px, py, color, 0 if is_front else 1))
        if p.label:
            lines.append(
                f'  <text x="{px + 7:.2f}" y="{py - 6:.2f}" font-family="sans-serif" '
                f'font-size="10.5" fill="#222222">{escape(p.label)}</text>'
            )

    lines.append("</svg>")
    return "\n".join(lines) + "\n"


def plot_bundle_scaling_svg(
    bundle: ReportBundle,
    *,
    metric: Literal["wall_s", "peak_rss_bytes"] = "wall_s",
    result_kind: ResultKind = "simulated",
    log_y: bool = False,
) -> str:
    """Construye un SVG de escalado (``metric`` vs ``num_qubits``) desde un :class:`ReportBundle`.

    Filtra estrictamente a ``result_kind`` para nunca mezclar hardware, simulación y teoría.
    Usa ``mediana +/- IQR/2`` (o ``mediana`` con barra nula si IQR = 0) como incertidumbre visible.
    """
    rows = bundle.rows_for_kind(result_kind)
    grouped: dict[str, list[DataPoint]] = {}
    evidence_classes: set[str] = set()
    for row in rows:
        qubits = row.extra_summary.get("num_qubits")
        if qubits is None:
            continue
        if metric == "wall_s":
            val = row.wall_s_median
            half_iqr = 0.0 if row.wall_s_iqr is None else max(0.0, row.wall_s_iqr / 2.0)
        else:
            val = row.peak_rss_bytes_median
            iqr = row.extra_summary.get("peak_rss_bytes_iqr", 0.0)
            half_iqr = max(0.0, iqr / 2.0)
        if val is None:
            continue
        y_lo = max(1e-12, val - half_iqr) if log_y else max(0.0, val - half_iqr)
        y_hi = val + half_iqr
        series_name = f"{row.engine_or_backend or 'n/a'} ({row.method or '-'})"
        grouped.setdefault(series_name, []).append(
            DataPoint(x=qubits, y=val, y_low=y_lo, y_high=y_hi, run_id=row.run_id)
        )
        evidence_classes.add(row.evidence_class)

    if not grouped:
        raise ValueError(f"sin filas {result_kind!r} con num_qubits y {metric!r} para graficar")

    series = tuple(
        ChartSeries(name=name, points=tuple(pts)) for name, pts in sorted(grouped.items())
    )
    y_label = "Tiempo de pared mediana (s)" if metric == "wall_s" else "RSS pico mediana (bytes)"
    meta = ChartMeta(
        title=f"{bundle.title}: {metric} vs qubits",
        x_label="Qubits (num_qubits)",
        y_label=y_label,
        result_kind=result_kind,
        evidence_class=", ".join(sorted(evidence_classes)),
        uncertainty_label="mediana +/- IQR/2",
    )
    return plot_scaling_svg(series, meta, log_y=log_y)
