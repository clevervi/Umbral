"""Verifica que los enlaces relativos de los archivos Markdown apunten a archivos existentes.

Solo stdlib: se ejecuta en CI sin instalar el paquete. Los enlaces externos no se comprueban
(evita dependencias de red y falsos positivos).
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

LINK = re.compile(r"\[[^\]]*\]\(([^)\s]+)\)")
ROOT = Path(__file__).resolve().parent.parent


def _ignored(rel: Path) -> bool:
    """Ignora directorios ocultos (.git, .venv, cachés) salvo .github, y node_modules."""
    return any(
        (part.startswith(".") and part != ".github") or part == "node_modules"
        for part in rel.parts[:-1]
    )


def broken_links(md: Path) -> list[str]:
    errors: list[str] = []
    text = md.read_text(encoding="utf-8")
    for target in LINK.findall(text):
        if target.startswith(("http://", "https://", "mailto:", "#")):
            continue
        path = target.split("#", 1)[0]
        if path and not (md.parent / path).resolve().exists():
            errors.append(f"{md.relative_to(ROOT)}: enlace roto -> {target}")
    return errors


def main() -> int:
    files = [p for p in ROOT.rglob("*.md") if not _ignored(p.relative_to(ROOT))]
    errors = [e for f in files for e in broken_links(f)]
    print("\n".join(errors) or f"OK: {len(files)} archivos Markdown sin enlaces relativos rotos")
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
