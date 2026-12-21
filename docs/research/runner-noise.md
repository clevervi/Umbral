# Caracterización del ruido de medición en runners compartidos (R07, #17)

Issue: [#17](https://github.com/clevervi/Umbral/issues/17) (`M0`, `R07`).  
Estado: **diseño implementado y validado con tests sintéticos; pendiente de Smoke y de la campaña empírica de `J = 20` jobs**.  
Los parámetros provisionales `warmup`, `repetitions` y `min_effect` de [METHODOLOGY.md](../methodology/METHODOLOGY.md) **no** se modifican hasta disponer de evidencia empírica de la campaña.

## 1. Decisiones metodológicas aprobadas

- **Campaña prevista (aún NO ejecutada):** `J = 20` jobs independientes en un único disparo manual de `ubuntu-latest` (x86_64). Arquitectura ARM64 fuera de esta primera campaña.
- **Protocolo intra-job:** `W = 3` pares de warmup descartados (registrados aparte) y `K = 20` pares A/A medidos por workload (`40` mediciones cronometradas por workload/job) en orden `randomized_balanced` (`AB`/`BA` equilibrado y aleatorizado por `derive_seed`).
- **Criterios inferenciales:** `alpha = 0.05` bilateral, potencia objetivo `0.80`; `min_effect = 5 %` permanece provisional.
- **Limitación temporal explícita:** un único disparo de `20` jobs caracteriza una ventana temporal limitada y no sustituye campañas separadas en distintos días para medir deriva temporal entre días.

## 2. Corrección estadística: emparejado vs. independiente

En `umbral.benchmarking.compare` se separaron estrictamente los dos diseños:

- **Diseño emparejado / intercalado (mismo job):**
  - `paired_sign_flip_test` (inferencia principal basada en la asignación aleatorizada `AB`/`BA` por par; enumeración exacta para `m <= 14` y Monte Carlo determinista con corrección `(1 + extremos) / (1 + permutaciones)` para `m > 14`).
  - `wilcoxon_signed_rank` (sensibilidad complementaria; requiere simetría alrededor de cero bajo `H0`, por lo que no se presenta como prueba universal).
  - `compare_paired_samples` (valida `pair_index` y `order_in_pair`, calcula diferencias absolutas, log-razones, Hodges–Lehmann y bootstrap emparejado remuestreando índices de par conjuntamente).
- **Diseño independiente (entre jobs distintos):**
  - `mann_whitney_u` y `compare_samples` permanecen sin cambios para unidades independientes (medianas por job).
- **Corrección de metadatos de entorno:** `_environment_mismatches` lee ahora `ci.ImageOS` y `ci.ImageVersion` (con fallback a `runner.image_os` / `runner.image_version` para registros históricos o sintéticos).

## 3. Workloads deterministas fijos

Constantes iniciales provisionales (a calibrar una sola vez durante el `smoke` y congelar antes de `campaign`; no se adaptan por host):

| Workload | Clase | Configuración inicial | Verificación fuera de cronómetro |
|---|---|---|---|
| `cpu_scalar_mix` | CPU-bound (Python puro, stdlib) | `iterations = 160_000` | Checksum entero exacto de 64 bits |
| `mem_stream_triad` | `streaming-memory workload` (o `main-memory-exceeding-llc` si sysfs confirma `working_set > LLC`) | `128 MiB`, `3` arrays `float64`, `passes = 1` | Suma `float64` determinista |
| `quantum_ref_rt` | `ReferenceEngine` (`statevector`, `complex128`, `shots=None`) | `12` qubits, `layers = 3` ida + `3` vuelta brickwork (`ry`, `rz`, `cx`) | `abs(probs["0"*12] - 1.0) < 1e-10` |

## 4. Calibración A/A, variabilidad y potencia

Implementados en `umbral.benchmarking.noise` (`scripts/runner_noise.py`):

- **CV intra-job** (clásico y robusto `IQR / (1.34898 * mediana)`), **CV inter-job sobre medianas**, mediana e IQR entre jobs, global y estratificado por `cpu.model`.
- **ANOVA de efectos aleatorios e `ICC(1,1)`** en escala logarítmica y lineal, sin valores `NaN` silenciosos y con **bootstrap por clústeres de jobs completos** (sin pseudorreplicación).
- **FPR A/A corregida:** nunca aplica intervalo de Wilson a pares solapados de los mismos jobs; separa (1) A/A emparejado intra-job sobre `J` jobs independientes (Wilson sobre `J`), (2) comparación independiente con una mediana por job en particiones aleatorizadas (indicando su dependencia y omitiendo Wilson), y (3) simulación jerárquica sintética en `estimate_power_and_mde`.

## 5. Validación Smoke y constantes congeladas

*Pendiente de ejecución del workflow manual `.github/workflows/runner-noise.yml` (`mode=smoke`, `1` job en `ubuntu-latest`).*

- Campaña de `20` jobs (`mode=campaign`): **NO ejecutada**.
