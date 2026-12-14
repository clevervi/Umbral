"""Generador de informes Markdown, CSV, JSON y gráficos SVG estáticos (#59, #60).

Depende únicamente de :mod:`umbral.core` y la biblioteca estándar (``ARCHITECTURE.md`` §2).
"""

from umbral.reporting.generator import (
    REPORT_CSV_COLUMNS,
    REPORT_SCHEMA,
    ReportBundle,
    ReportFormat,
    ReportInputError,
    ReportRow,
    build_report,
    load_report_rows,
    render_csv,
    render_json,
    render_markdown,
    write_report,
)
from umbral.reporting.plots import (
    OKABE_ITO_PALETTE,
    PLOT_SCHEMA,
    ChartMeta,
    ChartSeries,
    DataPoint,
    ParetoPoint,
    pareto_frontier,
    plot_bundle_scaling_svg,
    plot_pareto_svg,
    plot_qec_curve_svg,
    plot_scaling_svg,
)

__all__ = [
    "OKABE_ITO_PALETTE",
    "PLOT_SCHEMA",
    "REPORT_CSV_COLUMNS",
    "REPORT_SCHEMA",
    "ChartMeta",
    "ChartSeries",
    "DataPoint",
    "ParetoPoint",
    "ReportBundle",
    "ReportFormat",
    "ReportInputError",
    "ReportRow",
    "build_report",
    "load_report_rows",
    "pareto_frontier",
    "plot_bundle_scaling_svg",
    "plot_pareto_svg",
    "plot_qec_curve_svg",
    "plot_scaling_svg",
    "render_csv",
    "render_json",
    "render_markdown",
    "write_report",
]
