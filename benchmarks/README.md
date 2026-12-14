# Benchmarks y baselines curados

Este directorio sigue [UMBRAL-0013](../docs/decisions/UMBRAL-0013-almacenamiento-baselines-e-historial.md) ([#45](https://github.com/clevervi/Umbral/issues/45)).

- `benchmarks/baselines/`: baselines de referencia curados en `main` (JSON `result.v1`, `<= 64 KiB` por fichero, máximo 100 baselines, actualizados solo mediante PR revisado). Convención: `<experiment_id>__<engine>__<profile>.baseline.json`.
- Rama huérfana `data` (`history/`): historial automático de ejecuciones en JSON Lines (`history/YYYY-MM.jsonl`), resumen derivado (`history/summary.csv`) y archivo anual comprimido (`history/archive/YYYY.jsonl.gz`).

Para compactar ficheros JSONL y regenerar `summary.csv` localmente o desde un job `publish-history`:

```bash
uv run --locked python scripts/compact_history.py \
  --input history/2026-12.jsonl \
  --output history/2026-12.jsonl \
  --summary-csv history/summary.csv
```
