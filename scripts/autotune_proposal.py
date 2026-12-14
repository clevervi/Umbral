"""CLI de generación y validación allowlisted de propuestas de autotune (#57, UMBRAL-0007).

Delega en :func:`umbral.automation.proposals.main`.
"""

from __future__ import annotations

from umbral.automation.proposals import main

if __name__ == "__main__":
    raise SystemExit(main())
