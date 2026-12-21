# Caracterización del ruido de medición en runners compartidos (R07, #17)

Issue: [#17](https://github.com/clevervi/Umbral/issues/17) (`M0`, `R07`).  
Estado: **diseño implementado, validado con tests sintéticos y un Smoke real ejecutado; calibración de dos cargas pendiente antes de lanzar la campaña de `J = 20` jobs**.  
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

### Desviaciones y ajustes propuestos (calibración NO completada aún)

- **`cpu_scalar_mix`:** `iterations = 160_000` alcanzó `22,334 ms` (dentro de `15–45 ms`). Puede conservarse tal cual.
- **`mem_stream_triad`:** `passes = 1` resultó `~4,1×` por debajo del mínimo (`15 ms`). **Propuesta:** subir `DEFAULT_MEM_PASSES` de `1` a **`8`** (proyección lineal `~29,3 ms`, conservando `128 MiB` de conjunto de trabajo) y verificar con un nuevo Smoke.
- **`quantum_ref_rt`:** `layers = 3` resultó `~7,0×` por debajo del mínimo (`15 ms`) y cayó por debajo de la resolución de `os.times()` (`cpu_med = 0,0 ms`). **Propuesta:** subir `DEFAULT_QUANTUM_LAYERS` de `3` a **`40`** (mismos `12` qubits, `64 KiB` de statevector, proyección `~28–29 ms`, superando también la granularidad de `os.times()`) y verificar con un nuevo Smoke.

### Limitaciones y estado

- Un único job Smoke **no** mide variabilidad inter-job ni `ICC(1,1)` (por eso `CV inter` e `ICC(1,1)` figuran como `-` en `report.md`).
- El pico puntual de `3,132 ms` en el par 1 de `quantum_ref_rt` ilustra la sensibilidad del CV clásico (`17,50 %`) frente al robusto (`2,31 %`) con `6` muestras.
- Las constantes `DEFAULT_MEM_PASSES` y `DEFAULT_QUANTUM_LAYERS` **no** se dan por calibradas hasta re-verificarlas en un nuevo Smoke.
- Campaña de `20` jobs (`mode=campaign`): **NO ejecutada**.
- El workflow `.github/workflows/runner-noise.yml` vuelve a declarar exclusivamente `workflow_dispatch` tras esta validación.
