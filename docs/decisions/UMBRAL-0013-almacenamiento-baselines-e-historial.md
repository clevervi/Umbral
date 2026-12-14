# UMBRAL-0013 — Almacenamiento de baselines e historial de resultados sin coste

- Estado: Aceptada
- Fecha: 2026-12-14
- Issue: [#45](https://github.com/clevervi/Umbral/issues/45)

## Contexto

Con el motor de benchmarks ([#44](https://github.com/clevervi/Umbral/issues/44)) y la comparación A/B intercalada ([#46](https://github.com/clevervi/Umbral/issues/46)), UMBRAL empieza a producir series periódicas de resultados validados (`result.v1`, [UMBRAL-0006](UMBRAL-0006-contrato-de-resultados.md)) desde los workflows de GitHub Actions (`nightly.yml`, `benchmark.yml`, `research.yml`, `report.yml`).

Requisitos:

1. **Coste cero y un único repositorio:** sin bases de datos externas ni almacenamiento de pago.
2. **Sin inflar `main`:** el clon ordinario del repositorio no debe acumular commits automáticos ni megabytes de datos de ejecuciones pasadas.
3. **Permisos mínimos ([UMBRAL-0005](UMBRAL-0005-github-actions-y-permisos.md)):** cualquier escritura automática debe estar aislada en un único job con `contents: write` acotado, sin tocar `main` sin revisión humana ([UMBRAL-0007](UMBRAL-0007-autoevolucion-controlada.md)).
4. **Crecimiento anual acotado:** `< 100 MB/año`, auditable y con compactación determinista.

## Alternativas consideradas

1. **Todo en `main` (`benchmarks/` completo):** mezcla commits automáticos de datos con el historial de código y penaliza cada `git clone` y cada PR.
2. **Baselines curados en `main` (`benchmarks/baselines/`) + historial en rama huérfana `data` + artefactos efímeros de Actions:** mantiene todo en el mismo repositorio a coste cero, conserva los baselines de referencia junto al código revisado, aísla el historial continuo en una rama independiente y permite que `report.yml` lea `data` sin ensuciar `main`.
3. **Assets de Releases:** no sirve para series continuas diarias sin crear releases artificiales ni admite diffs/compactación por líneas.
4. **Solo artefactos de GitHub Actions:** retención máxima de 90 días (GitHub Docs — Actions limits, consultado el 2026-12-10); válidos como salida efímera del run, no como historial anual.

## Decisión

Se adopta la **opción 2** (esquema en tres capas dentro del mismo repositorio):

### 1. Baselines curados en `main` (`benchmarks/baselines/`)

- Contienen únicamente referencias curadas (`result.v1` JSON canónico), actualizadas mediante PR revisado.
- Convención de nombres: `<experiment_id>__<engine>__<profile>.baseline.json`.
- Límites duros: `<= 64 KiB` por fichero (`MAX_RECORD_BYTES = 65_536`) y `<= 100` baselines curados en `main` (`<= 6,4 MiB` totales).

### 2. Historial continuo en rama huérfana `data` (`history/`)

- **Formato primario:** JSON Lines (`.jsonl`), una línea JSON canónica por ejecución validada con `result.v1` más un bloque auxiliar `_history` (`recorded_at` en UTC ISO-8601 y bandera `compacted: bool`), particionado por mes (`history/YYYY-MM.jsonl`), deduplicado por `run_id` (UUIDv7) y ordenado cronológicamente.
- **Exportación derivada:** `history/summary.csv`, regenerado determinísticamente desde los JSONL (una fila por ejecución; nunca fuente de verdad, [UMBRAL-0006](UMBRAL-0006-contrato-de-resultados.md)).
- **Artefactos de Actions:** los runs suben sus resultados brutos como artefacto efímero (retención `<= 14` días) para inspección inmediata, sin sustituir al historial de `data`.

### 3. Política de compactación y límites de tamaño

Implementada en [`umbral.benchmarking.storage`](../../src/umbral/benchmarking/storage.py) y el CLI [`scripts/compact_history.py`](../../scripts/compact_history.py):

- **Tamaño máximo de registro entrante:** `64 KiB` (`65 536` bytes). Cualquier registro que supere el límite se rechaza antes de escribirse.
- **Ventana de detalle completo:** **90 días** (`DEFAULT_FULL_RETENTION_DAYS = 90`). Dentro de esa ventana se conservan las métricas por repetición (`metrics`) y el entorno completo (`environment.v1`).
- **Compactación de registros `> 90 días`:** idempotente; sustituye el array `metrics` por repetición por `[]` (conservando íntegro `summary` con mediana, IQR, IC 95 %, número de repeticiones y `verdict`) y reduce `environment` al subconjunto esencial de comparabilidad (`format`, `git`, `cpu.model`, `runner`), marcando `_history.compacted = true`. Reduce el tamaño típico de `~4 KiB` a `~1,2 KiB` (`~70 %` menos).
- **Archivo anual opcional:** los registros de años calendario cerrados pueden archivarse en `history/archive/YYYY.jsonl.gz` (gzip estándar, `~6:1`, `~200 B/registro`).

### 4. Estimación de crecimiento anual (`< 100 MB`)

Cálculo reproducible mediante `umbral.benchmarking.storage.estimate_annual_growth`:

| Escenario | Registros / año | Ventana completa (90 d, ~4 KiB) | Compactados (275 d, ~1,2 KiB) | `summary.csv` (~160 B/fila) | Total anual estimado | Tras archivo `.jsonl.gz` |
|---|---:|---:|---:|---:|---:|---:|
| Nominal (nightly 10 exp/día + 20 A/B/sem + 5 manuales/sem) | 6 000 | ~6,0 MB | ~5,4 MB | ~1,0 MB | **~12,4 MB** | ~1,5 MB |
| Pico 5× | 30 000 | ~30,2 MB | ~27,1 MB | ~4,8 MB | **~62,1 MB** | ~7,5 MB |

Ambos escenarios permanecen holgadamente por debajo del presupuesto anual duro de **100 MiB** (`ANNUAL_BUDGET_BYTES = 104_857_600`).

### 5. Permisos en GitHub Actions ([UMBRAL-0005](UMBRAL-0005-github-actions-y-permisos.md))

- Todos los workflows declaran `permissions: contents: read` a nivel global.
- El job que ejecuta simulaciones o benchmarks **nunca** tiene `contents: write`: produce los ficheros `result.v1` y los entrega como artefacto del workflow.
- Un job posterior dedicado (`publish-history`), separado del código experimental, declara únicamente `permissions: contents: write`, usa `concurrency` exclusiva (`group: benchmark-history-data`, `cancel-in-progress: false`), hace `checkout` de la rama huérfana `data` con `persist-credentials: false`, valida y compacta con `scripts/compact_history.py` y empuja únicamente a `data`.
- Ningún workflow empuja directamente a `main`.

## Justificación

Cumple las cuatro restricciones simultáneamente sin infraestructura externa, mantiene `main` limpio y auditable, preserva todos los campos necesarios para detectar tendencias y generar informes (`#59`, `#60`, `#61`) y acota el privilegio de escritura a un único job aislado sobre una rama sin código ejecutable.

## Consecuencias

- La rama `data` se crea de forma huérfana (`git checkout --orphan data`) la primera vez que `nightly.yml` o `benchmark.yml` publique historial; no existe ningún requisito de precrear commits vacíos en `main`.
- Los comparadores de tendencias (`#59`–`#61`) deben leer los registros compactados por `summary` (y `metrics` solo cuando `_history.compacted` sea `false`), sin romper compatibilidad con `result.v1`.
- Si el volumen real superara 40 000 registros/año en el futuro, bastaría acortar la ventana completa (p. ej. a 30 días) o archivar mensualmente en `.jsonl.gz` mediante una enmienda a esta decisión.
