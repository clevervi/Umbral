# Caracterización del ruido de medición en runners compartidos (R07, #17)

Issue: [#17](https://github.com/clevervi/Umbral/issues/17) (`M0`, `R07`).  
Estado: **diseño implementado, validado con tests sintéticos y dos Smoke reales ejecutados; calibración aún NO completada en `15–45 ms` antes de lanzar la campaña de `J = 20` jobs**.  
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

Constantes actuales en la rama (ajustadas en `ade08b5` tras Smoke #1; no se adaptan por host y **aún no están congeladas** para `campaign`):

| Workload | Clase | Configuración actual | Verificación fuera de cronómetro |
|---|---|---|---|
| `cpu_scalar_mix` | CPU-bound (Python puro, stdlib) | `iterations = 160_000` | Checksum entero exacto de 64 bits |
| `mem_stream_triad` | `streaming-memory workload` (o `main-memory-exceeding-llc` si sysfs confirma `working_set > LLC`) | `128 MiB`, `3` arrays `float64`, `passes = 8` (inicial `1`) | Suma `float64` determinista |
| `quantum_ref_rt` | `ReferenceEngine` (`statevector`, `complex128`, `shots=None`) | `12` qubits, `layers = 40` ida + `40` vuelta brickwork (`ry`, `rz`, `cx`; inicial `3`) | `abs(probs["0"*12] - 1.0) < 1e-10` |

## 4. Calibración A/A, variabilidad y potencia

Implementados en `umbral.benchmarking.noise` (`scripts/runner_noise.py`):

- **CV intra-job** (clásico y robusto `IQR / (1.34898 * mediana)`), **CV inter-job sobre medianas**, mediana e IQR entre jobs, global y estratificado por `cpu.model`.
- **ANOVA de efectos aleatorios e `ICC(1,1)`** en escala logarítmica y lineal, sin valores `NaN` silenciosos y con **bootstrap por clústeres de jobs completos** (sin pseudorreplicación).
- **FPR A/A corregida:** nunca aplica intervalo de Wilson a pares solapados de los mismos jobs; separa (1) A/A emparejado intra-job sobre `J` jobs independientes (Wilson sobre `J`), (2) comparación independiente con una mediana por job en particiones aleatorizadas (indicando su dependencia y omitiendo Wilson), y (3) simulación jerárquica sintética en `estimate_power_and_mde` (que ahora incorpora `reps_per_job = 20` y el factor asintótico de la mediana `(π/2) · σ_intra² / reps_per_job`).

## 5. Validación Smoke y estado de calibración

- **Ejecución Smoke (1 único job en `ubuntu-latest`, disparador `pull_request` temporal ya retirado):**
  - Run: [#50717971266](https://github.com/clevervi/Umbral/actions/runs/50717971266) (`2026-12-21T02:59:24Z`, SHA de rama `00d5864d851f626c4e6403eb96cf415bd18bb02b`, merge temporal `5890e35f15d2a3639bdea6e246398ced64c1d15a`, `root_seed = 170001`, `job_seed = 30853694411752221`, `warmup = 1`, `repetitions = 3`).
  - Jobs ejecutados: `Preparar matriz R07`, `R07 job 0` (único job de medición) y `Agregar informe R07` — los tres en `success`.
  - Artefactos: `runner-noise-job-0` (`2 036` B) y `runner-noise-report-50717971266` (`1 489` B).
- **Entorno y caché capturados (`job-00.json`):**
  - CPU: `AMD EPYC 9V45 96-Core Processor`, `4` vCPU lógicas (`affinity_cpus = 4`), `AVX` / `AVX2` / `AVX-512` (13 flags) / `FMA`.
  - SO / imagen / Python: `Ubuntu 26.04.1 LTS`, kernel `7.0.0-1024-azure`, `ubuntu26` (`20261214.36.1`), CPython `3.12.16`.
  - RAM: `16 759 394 304` B (`15,61 GiB`) total · `15 231 844 352` B (`14,19 GiB`) disponible · swap `3,00 GiB`.
  - Caché sysfs (`source = "sysfs"`): L1d `48K`, L1i `32K`, L2 `1024K`, L3 `32768K` (`llc_bytes = 33 554 432` B = `32 MiB`).
  - Clasificación real de `mem_stream_triad`: **`main-memory-exceeding-llc`** (`134 217 720` B ≈ `128 MiB` > `33 554 432` B = `32 MiB` en este host; en otros hosts con LLC mayor deberá reevaluarse por job).

### Resultados medidos (`6` muestras medidas por workload, `18/18` checks correctos)

| Workload | Configuración medida | Warmup (ms, A / B) | Muestras medidas (ms: min / med / max) | `cpu_s` med. (ms) | RSS máx. (MiB) | CV intra (clásico / rob.) | Checksum (`6/6` ok) | Frente a `15–45 ms` |
|---|---|---|---|---:|---:|---:|---|---|
| `cpu_scalar_mix` | `iterations = 160_000` | `23,554` / `25,064` | `22,141` / **`22,334`** / `22,698` | `20,0` | `188,2` | `0,99 %` / `1,05 %` | `0xd209a56b8ef872ca` | **En rango** |
| `mem_stream_triad` | `134 217 720` B (`5 592 405` elem.), `passes = 1` | `4,103` / `5,870` | `3,568` / **`3,668`** / `4,009` | `5,0` | `188,2` | `4,70 %` / `4,58 %` | `1.464161727405e+07` | **Fuera (bajo)** |
| `quantum_ref_rt` | `12` qubits, `layers = 3`, `178` puertas, `depth = 18`, `is_clifford = False` | `3,515` / `2,303` | `2,119` / **`2,139`** / `3,132` | `0,0` | `190,3` | `17,50 %` / `2,31 %` | `1.000000000000000` | **Fuera (bajo)** |

Muestras individuales medidas (`wall_s`, ms):
- `cpu_scalar_mix`: par 0 `BA` (`22,299` / `22,698`), par 1 `AB` (`22,194` / `22,369`), par 2 `BA` (`22,594` / `22,141`).
- `mem_stream_triad`: par 0 `AB` (`4,009` / `3,896`), par 1 `BA` (`3,631` / `3,705`), par 2 `AB` (`3,619` / `3,568`).
- `quantum_ref_rt`: par 0 `AB` (`2,204` / `2,152`), par 1 `BA` (`3,132` / `2,126`), par 2 `AB` (`2,124` / `2,119`).

### Desviaciones y ajustes tras Smoke #1

- **`cpu_scalar_mix`:** `iterations = 160_000` alcanzó `22,334 ms` (dentro de `15–45 ms`). Se conservó sin cambios.
- **`mem_stream_triad`:** `passes = 1` resultó `~4,1×` por debajo del mínimo (`15 ms`). Se probó `DEFAULT_MEM_PASSES = 8` en Smoke #2.
- **`quantum_ref_rt`:** `layers = 3` resultó `~7,0×` por debajo del mínimo (`15 ms`) y cayó por debajo de la resolución de `os.times()` (`cpu_med = 0,0 ms`). Se probó `DEFAULT_QUANTUM_LAYERS = 40` en Smoke #2.

### Smoke #2 — Confirmación con constantes candidatas (`passes = 8`, `layers = 40`)

- **Ejecución Smoke #2 (1 único job en `ubuntu-latest`, disparador `pull_request` temporal ya retirado):**
  - Run: [#50728754121](https://github.com/clevervi/Umbral/actions/runs/50728754121) (`2026-12-21T04:32:04Z`, SHA de rama `ec5feb2251d110b8245cf4d56b941cb6cd67513e`, merge temporal `33e997b9fbf4cbda65784a6e4804aedb7f513abb`, `root_seed = 170001`, `job_seed = 30853694411752221`, `warmup = 1`, `repetitions = 3`).
  - Jobs ejecutados: `Preparar matriz R07`, `R07 job 0` (único job de medición) y `Agregar informe R07` — los tres en `success`.
  - Artefactos: `runner-noise-job-0` (`2 058` B) y `runner-noise-report-50728754121` (`1 488` B).
- **Entorno y caché capturados (`job-00.json`):**
  - CPU: **`Intel(R) Xeon(R) 6973P-C`** (SKU distinto al de Smoke #1), `4` vCPU lógicas (`affinity_cpus = 4`), `AVX` / `AVX2` / `AVX-512` (13 flags) / `FMA`.
  - SO / imagen / Python: `Ubuntu 26.04.1 LTS`, kernel `7.0.0-1024-azure`, `ubuntu26` (`20261214.36.1`), CPython `3.12.16`.
  - RAM: `16 758 362 112` B (`15,61 GiB`) total · `15 242 321 920` B (`14,19 GiB`) disponible · swap `3,00 GiB`.
  - Caché sysfs (`source = "sysfs"`): L1d `48K`, L1i `64K`, L2 `2048K`, L3 `491520K` (`llc_bytes = 503 316 480` B = `480 MiB`; corresponde al LLC de socket expuesto por sysfs en la VM).
  - Clasificación real de `mem_stream_triad`: **`streaming-memory workload`** (`134 217 720` B ≈ `128 MiB` < `503 316 480` B = `480 MiB` en este host; **no** excede la LLC expuesta por sysfs en `Intel(R) Xeon(R) 6973P-C`, a diferencia de Smoke #1 en `AMD EPYC 9V45` con `32 MiB` de L3).

| Workload | Configuración medida | Warmup (ms, A / B) | Muestras medidas (ms: min / med / max) | `cpu_s` med. (ms) | RSS máx. (MiB) | CV intra (clásico / rob.) | Outliers IQR | Checksum (`6/6` ok) | Frente a `15–45 ms` |
|---|---|---|---|---:|---:|---:|---|---|---|
| `cpu_scalar_mix` | `iterations = 160_000` | `26,544` / `26,621` | `26,402` / **`26,549`** / `26,769` | `30,0` | `188,3` | `0,47 %` / `0,26 %` | `1` (`26,769` ms; valla `[26,351, 26,716]`) | `0xd209a56b8ef872ca` | **En rango** |
| `mem_stream_triad` | `134 217 720` B (`5 592 405` elem.), `passes = 8` | `70,557` / `76,532` | `64,486` / **`66,408`** / `70,172` | `70,0` | `188,3` | `3,49 %` / `3,89 %` | `0` (valla `[59,821, 73,751]`) | `1.464161727405e+07` | **Fuera (alto)** |
| `quantum_ref_rt` | `12` qubits, `layers = 40`, `2 360` puertas, `depth = 240`, `is_clifford = False` | `48,974` / `51,591` | `44,767` / **`51,084`** / `57,718` | `50,0` | `190,6` | `9,35 %` / `7,25 %` | `0` (valla `[39,576, 59,547]`) | `1.000000000000000` | **Fuera (alto)** |

Muestras individuales medidas (`wall_s`, ms) y `cpu_s` (ms):
- `cpu_scalar_mix`: par 0 `BA` (`26,402` / `26,536`; cpu `30` / `20`), par 1 `AB` (`26,584` / `26,472`; cpu `30` / `20`), par 2 `BA` (`26,769` / `26,563`; cpu `30` / `30`).
- `mem_stream_triad`: par 0 `AB` (`70,172` / `69,173`; cpu `70` / `70`), par 1 `BA` (`64,652` / `66,592`; cpu `70` / `70`), par 2 `AB` (`64,486` / `66,225`; cpu `60` / `60`).
- `quantum_ref_rt`: par 0 `AB` (`50,944` / `45,773`; cpu `50` / `40`), par 1 `BA` (`57,718` / `51,224`; cpu `60` / `50`), par 2 `AB` (`52,336` / `44,767`; cpu `50` / `50`).

### Resolución de relojes y lectura técnica

- **`wall_s` (`time.perf_counter_ns()`):** resolución nanométrica/sub-microsegundo; no introduce cuantización visible en ninguno de los tres workloads.
- **`cpu_s` (`os.times()`):** cuantizado en ticks de **`10 ms`** en Linux (todas las lecturas de Smoke #1 y #2 son múltiplos exactos de `10 ms`). En Smoke #2 los tres workloads superan varios ticks (`cpu_med = 30 / 70 / 50 ms`).
- **Heterogeneidad real de `ubuntu-latest`:** las dos ejecuciones asignaron CPUs muy distintas (`AMD EPYC 9V45` con `L3 = 32 MiB` en Smoke #1 frente a `Intel(R) Xeon(R) 6973P-C` con `L3 = 480 MiB` expuesto por sysfs en Smoke #2). Eso explica por qué `mem_stream_triad` pasó de `~3,67 ms/pasada` a `~8,30 ms/pasada` (`~2,26×`) y `quantum_ref_rt` de `~0,71 ms/capa` a `~1,28 ms/capa` (`~1,80×`).
- **Veredicto estricto frente a `15–45 ms`:** **calibración NO completada todavía**. Solo `cpu_scalar_mix` (`26,549 ms`) queda dentro de `15–45 ms` en ambos SKUs (`22,334 ms` en EPYC, `26,549 ms` en Xeon); `mem_stream_triad` (`66,408 ms`) y `quantum_ref_rt` (`51,084 ms`) superan `45 ms` en `Intel(R) Xeon(R) 6973P-C`.
- **Propuesta candidata para revisión humana (sin aplicar aún):** mantener `DEFAULT_CPU_ITERATIONS = 160_000`, bajar `DEFAULT_MEM_PASSES` de `8` a **`5`** (proyección `~18,3 ms` en EPYC y `~41,5 ms` en Xeon) y `DEFAULT_QUANTUM_LAYERS` de `40` a **`28`** (proyección `~20,0 ms` en EPYC y `~35,8 ms` en Xeon), o aceptar explícitamente una ventana ampliada (`15–75 ms`) dado que `ubuntu-latest` mezcla SKUs con un factor `~1,8–2,3×`.

### Limitaciones y estado

- Un único job Smoke **no** mide variabilidad inter-job ni `ICC(1,1)` (por eso `CV inter` e `ICC(1,1)` figuran como `-` en `report.md`).
- El pico puntual de `3,132 ms` en Smoke #1 (`quantum_ref_rt`) y el outlier leve de `26,769 ms` en Smoke #2 (`cpu_scalar_mix`, valla IQR muy estrecha `0,365 ms`) ilustran las limitaciones de `n = 6` muestras.
- La clasificación de `mem_stream_triad` depende del LLC real expuesto por sysfs en cada runner (`main-memory-exceeding-llc` en EPYC `32 MiB`, `streaming-memory workload` en Xeon `480 MiB`); `report.md` y el análisis deben seguir estratificando por `cpu.model` y `workload_class`.
- Las constantes `DEFAULT_MEM_PASSES = 8` y `DEFAULT_QUANTUM_LAYERS = 40` **no** se dan por calibradas en `15–45 ms`.
- Campaña de `20` jobs (`mode=campaign`): **NO ejecutada**.
- El workflow `.github/workflows/runner-noise.yml` vuelve a declarar exclusivamente `workflow_dispatch` tras esta validación.
