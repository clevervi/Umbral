"""CLI de comparación A/B intercalada entre dos checkouts (#56, METHODOLOGY §3).

Delega en :func:`umbral.benchmarking.ab.main` para reutilizar el protocolo estadístico de
:mod:`umbral.benchmarking.compare` y los workers aislados por checkout.
"""

from __future__ import annotations

from umbral.benchmarking.ab import main

if __name__ == "__main__":
    raise SystemExit(main())
