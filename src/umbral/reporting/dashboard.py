"""Generador de dashboard HTML estático y verificador de enlaces para GitHub Pages (#61, M8).

Depende únicamente de :mod:`umbral.core` y la biblioteca estándar (``ARCHITECTURE.md`` §2):

- Sin servidores, sin bases de datos y sin JavaScript pesado (HTML5 + CSS ligero + SVGs).
- Separa estrictamente ``hardware``, ``simulated`` y ``theoretical`` en secciones independientes,
  etiquetando cada ``evidence_class`` y anclando cada fila a su ``run_id``.
- Comprueba el presupuesto de tamaño del sitio (``< 50 MiB``, #61) e incluye
  :func:`check_site_links` para validar todos los enlaces relativos del sitio generado.
"""

from __future__ import annotations

import os
from collections.abc import Sequence
from dataclasses import dataclass
from html import escape
from html.parser import HTMLParser
from pathlib import Path
from typing import Final
from urllib.parse import urlparse

from umbral.reporting.generator import ReportBundle, ReportRow, write_report
from umbral.reporting.plots import plot_bundle_scaling_svg

__all__ = [
    "DEFAULT_DASHBOARD_URL",
    "MAX_SITE_BYTES",
    "DashboardBuild",
    "build_dashboard",
    "check_site_links",
    "render_dashboard_html",
]

DEFAULT_DASHBOARD_URL: Final = "https://clevervi.github.io/Umbral/"
MAX_SITE_BYTES: Final = 50 * 1024 * 1024
"""Límite duro de tamaño del sitio estático en GitHub Pages (< 50 MiB, #61)."""

_CSS: Final = """
:root { color-scheme: light; --bg: #f8fafc; --card: #ffffff; --fg: #0f172a; --muted: #475569;
  --border: #e2e8f0; --accent: #0072b2; --hw: #009e73; --sim: #0072b2; --theo: #cc79a7; }
* { box-sizing: border-box; }
body { margin: 0; font-family: system-ui, -apple-system, Segoe UI, sans-serif;
  background: var(--bg); color: var(--fg); line-height: 1.5; }
header, main, footer { max-width: 1120px; margin: 0 auto; padding: 1.25rem; }
header { border-bottom: 1px solid var(--border); background: var(--card); }
h1 { margin: 0 0 0.35rem 0; font-size: 1.7rem; }
h2 { margin-top: 2rem; font-size: 1.25rem; border-bottom: 2px solid var(--border);
  padding-bottom: 0.3rem; }
.subtitle { color: var(--muted); margin: 0; font-size: 0.95rem; }
.cards { display: grid; grid-template-columns: repeat(auto-fit, minmax(170px, 1fr));
  gap: 0.9rem; margin: 1.25rem 0; }
.card { background: var(--card); border: 1px solid var(--border); border-radius: 8px;
  padding: 0.9rem 1rem; }
.card-label { font-size: 0.8rem; color: var(--muted); text-transform: uppercase;
  letter-spacing: 0.04em; }
.card-value { font-size: 1.6rem; font-weight: 700; margin-top: 0.2rem; }
.downloads { display: flex; flex-wrap: wrap; gap: 0.6rem; margin: 1rem 0; }
.downloads a { background: var(--card); border: 1px solid var(--border); border-radius: 6px;
  padding: 0.4rem 0.75rem; color: var(--accent); text-decoration: none; font-size: 0.9rem; }
.downloads a:hover { border-color: var(--accent); }
.table-wrap { overflow-x: auto; background: var(--card); border: 1px solid var(--border);
  border-radius: 8px; }
table { width: 100%; border-collapse: collapse; font-size: 0.88rem; }
th, td { text-align: left; padding: 0.55rem 0.7rem; border-bottom: 1px solid var(--border); }
th { background: #f1f5f9; font-weight: 600; white-space: nowrap; }
td.num, th.num { text-align: right; font-variant-numeric: tabular-nums; }
code { font-family: ui-monospace, SFMono-Regular, Consolas, monospace; font-size: 0.82rem; }
.badge { display: inline-block; padding: 0.12rem 0.45rem; border-radius: 4px;
  font-size: 0.78rem; font-weight: 600; background: #e2e8f0; color: #1e293b; }
.badge-hw { background: #dcfce7; color: #166534; }
.badge-sim { background: #e0f2fe; color: #075985; }
.badge-theo { background: #f3e8ff; color: #6b21a8; }
.plots { display: grid; grid-template-columns: repeat(auto-fit, minmax(340px, 1fr));
  gap: 1rem; margin: 1rem 0; }
.plot-card { background: var(--card); border: 1px solid var(--border); border-radius: 8px;
  padding: 0.75rem; }
.plot-card img { width: 100%; height: auto; display: block; }
footer { color: var(--muted); font-size: 0.85rem; border-top: 1px solid var(--border);
  margin-top: 2rem; }
""".strip()


@dataclass(frozen=True, slots=True)
class DashboardBuild:
    """Resumen de un sitio estático generado por :func:`build_dashboard`."""

    out_dir: Path
    index_html: Path
    files: tuple[Path, ...]
    total_bytes: int
    plots: tuple[Path, ...]


def _fmt_opt(val: float | None, fmt: str = ".6g") -> str:
    return "-" if val is None else format(val, fmt)


def _fmt_rss(val: float | None) -> str:
    return "-" if val is None else f"{val / (1024 * 1024):.2f} MiB"


def _render_hardware_section(rows: Sequence[ReportRow]) -> str:
    if not rows:
        return ""
    body_rows: list[str] = []
    for r in rows:
        reps = "-" if r.repetitions is None else str(r.repetitions)
        sha = r.git_sha[:8] if r.git_sha else "-"
        body_rows.append(
            "<tr>"
            f"<td><code>{escape(r.run_id)}</code></td>"
            f'<td><span class="badge badge-hw">{escape(r.evidence_class)}</span></td>'
            f"<td><code>{escape(r.experiment_id)}</code></td>"
            f"<td><code>{escape(r.engine_or_backend or '-')}</code></td>"
            f"<td><code>{escape(r.verdict_status or '-')}</code></td>"
            f'<td class="num">{escape(reps)}</td>'
            f'<td class="num">{escape(_fmt_opt(r.qpu_seconds, ".3f"))}</td>'
            f"<td><code>{escape(sha)}</code></td>"
            "</tr>"
        )
    return (
        "<section>\n"
        "<h2>Resultados de hardware físico (<code>hardware</code>)</h2>\n"
        '<div class="table-wrap"><table><thead><tr>'
        "<th>run_id</th><th>Evidencia</th><th>Experimento</th><th>Backend</th>"
        '<th>Veredicto</th><th class="num">Circuitos</th><th class="num">QPU (s)</th>'
        "<th>Commit</th></tr></thead><tbody>\n"
        + "\n".join(body_rows)
        + "\n</tbody></table></div>\n</section>"
    )


def _render_simulated_section(rows: Sequence[ReportRow]) -> str:
    if not rows:
        return ""
    body_rows: list[str] = []
    for r in rows:
        reps = "-" if r.repetitions is None else str(r.repetitions)
        sha = r.git_sha[:8] if r.git_sha else "-"
        body_rows.append(
            "<tr>"
            f"<td><code>{escape(r.run_id)}</code></td>"
            f'<td><span class="badge badge-sim">{escape(r.evidence_class)}</span></td>'
            f"<td><code>{escape(r.experiment_id)}</code></td>"
            f"<td><code>{escape(r.engine_or_backend or '-')}</code></td>"
            f"<td><code>{escape(r.method or '-')}</code></td>"
            f"<td><code>{escape(r.verdict_status or '-')}</code></td>"
            f'<td class="num">{escape(reps)}</td>'
            f'<td class="num">{escape(_fmt_opt(r.wall_s_median))}</td>'
            f'<td class="num">{escape(_fmt_opt(r.wall_s_iqr))}</td>'
            f'<td class="num">{escape(_fmt_rss(r.peak_rss_bytes_median))}</td>'
            f"<td><code>{escape(sha)}</code></td>"
            "</tr>"
        )
    return (
        "<section>\n"
        "<h2>Resultados simulados (<code>simulated</code>)</h2>\n"
        '<div class="table-wrap"><table><thead><tr>'
        "<th>run_id</th><th>Evidencia</th><th>Experimento</th><th>Motor</th><th>Método</th>"
        '<th>Veredicto</th><th class="num">Rep.</th><th class="num">Wall med. (s)</th>'
        '<th class="num">Wall IQR (s)</th><th class="num">RSS pico</th>'
        "<th>Commit</th></tr></thead><tbody>\n"
        + "\n".join(body_rows)
        + "\n</tbody></table></div>\n</section>"
    )


def _render_theoretical_section(rows: Sequence[ReportRow]) -> str:
    if not rows:
        return ""
    body_rows: list[str] = []
    for r in rows:
        sha = r.git_sha[:8] if r.git_sha else "-"
        summary = ", ".join(f"{k}={format(v, '.6g')}" for k, v in sorted(r.extra_summary.items()))
        body_rows.append(
            "<tr>"
            f"<td><code>{escape(r.run_id)}</code></td>"
            f'<td><span class="badge badge-theo">{escape(r.evidence_class)}</span></td>'
            f"<td><code>{escape(r.experiment_id)}</code></td>"
            f"<td><code>{escape(r.verdict_status or '-')}</code></td>"
            f"<td>{escape(summary or '-')}</td>"
            f"<td><code>{escape(sha)}</code></td>"
            "</tr>"
        )
    return (
        "<section>\n"
        "<h2>Resultados teóricos (<code>theoretical</code>)</h2>\n"
        '<div class="table-wrap"><table><thead><tr>'
        "<th>run_id</th><th>Evidencia</th><th>Experimento</th><th>Veredicto</th>"
        "<th>Resumen</th><th>Commit</th></tr></thead><tbody>\n"
        + "\n".join(body_rows)
        + "\n</tbody></table></div>\n</section>"
    )


def _render_plots_section(plot_relpaths: Sequence[str]) -> str:
    if not plot_relpaths:
        return ""
    cards = [
        '<div class="plot-card">'
        f'<a href="{escape(rel)}"><img src="{escape(rel)}" alt="{escape(Path(rel).stem)}" /></a>'
        "</div>"
        for rel in plot_relpaths
    ]
    return (
        "<section>\n"
        "<h2>Gráficos comparativos estáticos (SVG con incertidumbre)</h2>\n"
        '<div class="plots">\n' + "\n".join(cards) + "\n</div>\n</section>"
    )


def render_dashboard_html(
    bundle: ReportBundle,
    *,
    plot_relpaths: Sequence[str] = (),
    repo_url: str = "https://github.com/clevervi/Umbral",
) -> str:
    """Renderiza ``index.html`` estático (sin JS) separando hardware, simulación y teoría."""
    hw = bundle.rows_for_kind("hardware")
    sim = bundle.rows_for_kind("simulated")
    theo = bundle.rows_for_kind("theoretical")
    sections = [
        _render_plots_section(plot_relpaths),
        _render_hardware_section(hw),
        _render_simulated_section(sim),
        _render_theoretical_section(theo),
    ]
    non_empty = "\n".join(sec for sec in sections if sec)
    if not non_empty:
        non_empty = "<p>Sin resultados validados para mostrar.</p>"

    return (
        "<!DOCTYPE html>\n"
        '<html lang="es">\n'
        "<head>\n"
        '  <meta charset="utf-8" />\n'
        '  <meta name="viewport" content="width=device-width, initial-scale=1" />\n'
        f"  <title>{escape(bundle.title)}</title>\n"
        f"  <style>{_CSS}</style>\n"
        "</head>\n"
        "<body>\n"
        "<header>\n"
        f"  <h1>{escape(bundle.title)}</h1>\n"
        '  <p class="subtitle">Panel estático generado por <code>umbral report</code> '
        "(hardware, simulación y teoría separados; cada fila trazada por <code>run_id</code>)."
        "</p>\n"
        "</header>\n"
        "<main>\n"
        '  <div class="cards">\n'
        '    <div class="card"><div class="card-label">Total registros</div>'
        f'<div class="card-value">{len(bundle.rows)}</div></div>\n'
        '    <div class="card"><div class="card-label">Hardware físico</div>'
        f'<div class="card-value">{len(hw)}</div></div>\n'
        '    <div class="card"><div class="card-label">Simulación</div>'
        f'<div class="card-value">{len(sim)}</div></div>\n'
        '    <div class="card"><div class="card-label">Teoría / Estimación</div>'
        f'<div class="card-value">{len(theo)}</div></div>\n'
        "  </div>\n"
        '  <nav class="downloads" aria-label="Descargas de datos">\n'
        '    <a href="data/report.md">Informe Markdown</a>\n'
        '    <a href="data/report.csv">Tabla CSV</a>\n'
        '    <a href="data/report.json">Datos JSON</a>\n'
        "  </nav>\n"
        f"{non_empty}\n"
        "</main>\n"
        "<footer>\n"
        f'  <p>UMBRAL — <a href="{escape(repo_url)}">Repositorio GitHub</a> '
        "(sitio estático reproducible sin servidores ni bases de datos).</p>\n"
        "</footer>\n"
        "</body>\n"
        "</html>\n"
    )


def _atomic_write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.tmp.{os.getpid()}")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)


def build_dashboard(
    bundle: ReportBundle,
    out_dir: Path,
    *,
    repo_url: str = "https://github.com/clevervi/Umbral",
    max_site_bytes: int = MAX_SITE_BYTES,
) -> DashboardBuild:
    """Genera el sitio estático completo (HTML + MD/CSV/JSON + SVGs + ``.nojekyll``)."""
    out_dir.mkdir(parents=True, exist_ok=True)
    written: list[Path] = []

    written.extend(write_report(bundle, out_dir / "data", fmt="all"))

    plot_paths: list[Path] = []
    plot_relpaths: list[str] = []
    for metric in ("wall_s", "peak_rss_bytes"):
        try:
            svg = plot_bundle_scaling_svg(bundle, metric=metric)
        except ValueError:
            continue
        rel = f"plots/scaling-{metric}.svg"
        target = out_dir / rel
        _atomic_write_text(target, svg)
        plot_paths.append(target)
        plot_relpaths.append(rel)
        written.append(target)

    index_path = out_dir / "index.html"
    html_text = render_dashboard_html(bundle, plot_relpaths=plot_relpaths, repo_url=repo_url)
    _atomic_write_text(index_path, html_text)
    written.append(index_path)

    nojekyll = out_dir / ".nojekyll"
    _atomic_write_text(nojekyll, "")
    written.append(nojekyll)

    total_bytes = sum(p.stat().st_size for p in out_dir.rglob("*") if p.is_file())
    if total_bytes >= max_site_bytes:
        raise ValueError(
            f"el sitio generado supera el límite de tamaño ({total_bytes} >= {max_site_bytes} B)"
        )

    return DashboardBuild(
        out_dir=out_dir,
        index_html=index_path,
        files=tuple(sorted(written)),
        total_bytes=total_bytes,
        plots=tuple(plot_paths),
    )


class _LinkCollector(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.links: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attr_map = dict(attrs)
        for key in ("href", "src", "data"):
            val = attr_map.get(key)
            if val:
                self.links.append(val)


def check_site_links(site_dir: Path) -> list[str]:
    """Comprueba que todos los enlaces relativos de cada HTML existan dentro de ``site_dir``."""
    root = site_dir.resolve()
    errors: list[str] = []
    for html_file in sorted(root.rglob("*.html")):
        collector = _LinkCollector()
        collector.feed(html_file.read_text(encoding="utf-8"))
        for raw_link in collector.links:
            parsed = urlparse(raw_link)
            if parsed.scheme in ("http", "https", "mailto") or raw_link.startswith("#"):
                continue
            rel_path = parsed.path
            if not rel_path:
                continue
            target = (html_file.parent / rel_path).resolve()
            if not target.is_relative_to(root):
                errors.append(f"{html_file.name}: enlace fuera del sitio ({raw_link})")
            elif not target.exists():
                errors.append(f"{html_file.name}: enlace roto ({raw_link})")
    return errors
