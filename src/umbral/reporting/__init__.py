"""Generador de informes Markdown, CSV y JSON a partir de resultados validados (#59).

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

__all__ = [
    "REPORT_CSV_COLUMNS",
    "REPORT_SCHEMA",
    "ReportBundle",
    "ReportFormat",
    "ReportInputError",
    "ReportRow",
    "build_report",
    "load_report_rows",
    "render_csv",
    "render_json",
    "render_markdown",
    "write_report",
]
