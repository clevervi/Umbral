"""CLI para crear o actualizar Issues de regresión deduplicados (#58, UMBRAL-0005).

Delega en :func:`umbral.automation.issues.main`.
"""

from __future__ import annotations

from umbral.automation.issues import main

if __name__ == "__main__":
    raise SystemExit(main())
