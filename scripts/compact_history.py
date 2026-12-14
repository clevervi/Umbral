"""CLI de compactación del historial de benchmarks (#45, UMBRAL-0013).

Delega en :func:`umbral.benchmarking.storage.main` para evitar duplicar la lógica de validación,
deduplicación, compactación por antigüedad, archivo anual ``.jsonl.gz`` y exportación CSV.
"""

from __future__ import annotations

from umbral.benchmarking.storage import main

if __name__ == "__main__":
    raise SystemExit(main())
