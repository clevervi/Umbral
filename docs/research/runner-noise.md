# Caracterización del ruido de medición en runners compartidos (R07, #17)

Issue: [#17](https://github.com/clevervi/Umbral/issues/17) (`M0`, `R07`).  
Estado: **campaña de `J = 20` jobs ejecutada el 2026-12-24 (run [#51681996222](https://github.com/clevervi/Umbral/actions/runs/51681996222)) y parámetros fijados** en [METHODOLOGY.md §3](../methodology/METHODOLOGY.md#3-benchmarks). Resultados y decisión en la [sección 6](#6-campaña-r07-20-jobs); las secciones 1 a 5 describen el diseño y los Smoke previos.

## 1. Decisiones metodológicas aprobadas

- **Campaña:** `J = 20` jobs independientes en un único disparo manual de `ubuntu-latest` (x86_64). Arquitectura ARM64 fuera de esta primera campaña.
- **Protocolo intra-job:** `W = 3` pares de warmup descartados (registrados aparte) y `K = 20` pares A/A medidos por workload (`40` mediciones cronometradas por workload/job) en orden `randomized_balanced` (`AB`/`BA` equilibrado y aleatorizado por `derive_seed`).
- **Criterios inferenciales:** `alpha = 0.05` bilateral, potencia objetivo `0.80`; `min_effect = 5 %`.
- **Limitación temporal explícita:** un único disparo de `20` jobs caracteriza una ventana temporal limitada y no sustituye campañas separadas en distintos días para medir deriva temporal entre días.

## 2. Corrección estadística: emparejado vs. independiente

En `umbral.benchmarking.compare` se separaron estrictamente los dos diseños:

- **Diseño emparejado / intercalado (mismo job):**
  - `paired_sign_flip_test` (inferencia principal basada en la asignación aleatorizada `AB`/`BA` por par; enumeración exacta para `m <= 14` y Monte Carlo determinista con corrección `(1 + extremos) / (1 + permutaciones)` para `m > 14`). Usa la media de los contrastes recortados a `±1,5 · mediana(|d_i|)` para que un pico aislado del runner no oculte un efecto claro; el recorte es simétrico y solo depende de `|d_i|`, así que la prueba sigue siendo exacta bajo `H0`.
  - `wilcoxon_signed_rank` (sensibilidad complementaria; requiere simetría alrededor de cero bajo `H0`, por lo que no se presenta como prueba universal).
  - `compare_paired_samples` (valida `pair_index` y `order_in_pair`, calcula diferencias absolutas, log-razones, Hodges–Lehmann y bootstrap emparejado remuestreando índices de par conjuntamente). Con `alpha = 0.05` necesita al menos 6 pares (`2 / 2**6 < 0.05`); con menos, el veredicto es `inconclusive` y el motivo lo indica. `benchmark.yml` exige `repetitions >= 6`.
- **Diseño independiente (entre jobs distintos):**
  - `mann_whitney_u` y `compare_samples` permanecen sin cambios para unidades independientes (medianas por job).
- **Corrección de metadatos de entorno:** `_environment_mismatches` lee ahora `ci.ImageOS` y `ci.ImageVersion` (con fallback a `runner.image_os` / `runner.image_version` para registros históricos o sintéticos).

## 3. Workloads deterministas fijos

Constantes fijas por campaña en la rama (dirección operativa provisional **Opción B**: no se adaptan por host y **no** implican que la campaña esté validada):

| Workload | Clase | Configuración actual | Verificación fuera de cronómetro |
|---|---|---|---|
| `cpu_scalar_mix` | CPU-bound (Python puro, stdlib) | `iterations = 160_000` | Checksum entero exacto de 64 bits |
| `mem_stream_triad` | `main-memory-exceeding-llc` (LLC verificada y `working_set > LLC`), `streaming-memory workload` (LLC verificada y `working_set <= LLC`) o `llc-unverified` (LLC ausente, inválida o fuente no verificable) | `128 MiB`, `3` arrays `float64`, `passes = 8` (inicial `1`) | Suma `float64` determinista |
| `quantum_ref_rt` | `ReferenceEngine` (`statevector`, `complex128`, `shots=None`) | `12` qubits, `layers = 40` ida + `40` vuelta brickwork (`ry`, `rz`, `cx`; inicial `3`) | `abs(probs["0"*12] - 1.0) < 1e-10` |

> **Nota sobre `15–75 ms`:** es exclusivamente una **ventana operativa provisional** que engloba observaciones parciales: **Smoke #2 completo bajo Opción B** en `Intel(R) Xeon(R) 6973P-C` (`26,549 / 66,408 / 51,084 ms`, muestras `26,402–70,172 ms`) más `cpu_scalar_mix` en **Smoke #1** (`AMD EPYC 9V45`: `22,334 ms`). Las cargas `mem_stream_triad(passes=8)` y `quantum_ref_rt(layers=40)` **no** han sido medidas en `AMD EPYC 9V45`. **No** es un requisito metodológico de R07, **no** constituye garantía para todos los runners de GitHub Actions y **no** modifica `METHODOLOGY.md` ni los criterios de aceptación de `#17`.

## 4. Validación de integridad, estratificación real, potencia y `cpu_s`

Implementados en `umbral.benchmarking.noise` (`scripts/runner_noise.py`) y `umbral.benchmarking.compare`:

- **Integridad estricta antes del análisis:**
  - Exige `check_ok is True` y valida semánticamente `checksum` **contra el resultado esperado** en muestras medidas y en `warmup_samples`: igualdad exacta con `expected_checksum` (`0x` + 16 dígitos hex) en `cpu_scalar_mix`, desviación dentro de `max(1e-9, |expected_sum| * 1e-11)` (sin `NaN`/`inf`) en `mem_stream_triad`, y `|float(checksum) - 1.0| < 1e-10` con `zero_key` exacto y `engine="reference"`/`precision="complex128"` **obligatorios** en `quantum_ref_rt`. `check_ok is True` no sustituye esta comprobación.
  - Exige coherencia entre `cpu_cache` (`source`, `llc_bytes`), `working_set_bytes` y `metadata.workload_class` en `mem_stream_triad`; una LLC ausente, inválida o no verificable se clasifica como **`llc-unverified`** (nunca como `streaming-memory workload`) y se conserva su razón explícita.
  - Exige `environment.cpu.model` presente, no nulo, no vacío y no compuesto solo por espacios; los jobs con modelo de CPU desconocido se rechazan.
  - Exige `warmup` y `repetitions` (`K`) homogéneos entre todos los jobs, verifica `len(paired_samples) == job["repetitions"]` y `len(warmup_samples) == job["warmup"]`, y elimina cualquier truncamiento silencioso por `min(...)` (impidiendo mezclar Smoke y Campaign).
  - Rechaza arquitecturas incompatibles (p. ej. mezcla `x86_64` y `arm64`) y discrepancias entre `os.machine` y `ci.RUNNER_ARCH`.
  - Rechaza parámetros incompatibles entre jobs (`iterations`, `working_set_bytes`, `passes`, `num_qubits`, `layers`) y valores inválidos/ausentes de `workload_class`.
  - Rechaza `job_id` duplicados y combinaciones duplicadas de `(GITHUB_RUN_ID, job_index)` cuando están presentes.
  - Permite distintos `cpu.model` dentro de la misma arquitectura para analizarlos en estratos separados.
- **Estratificación efectiva (sin inferencia mixta):**
  - **Resultados descriptivos:** `global_descriptive`, `stratified_by_cpu_model` y `stratified_by_workload_class` se etiquetan explícitamente como descriptivos cuando mezclan múltiples estratos.
  - **Resultados inferenciales:** CV intra/inter-job, ANOVA de efectos aleatorios, `ICC(1,1)`, bootstrap por clústeres de jobs completos, calibración A/A y potencia/MDE se calculan **exclusivamente dentro de estratos compatibles `(cpu.model, workload_class, imagen del runner)`** (`strata` en `analysis.json` y sección 2 de `report.md`).
  - Nunca se combinan inferencialmente `main-memory-exceeding-llc`, `streaming-memory workload` y `llc-unverified`, ni distintos `cpu.model`, ni distintas imágenes (`ImageOS`/`ImageVersion`). La imagen solo aparece en la clave del estrato cuando la campaña mezcla varias.
  - **Estimabilidad computacional vs. suficiencia experimental (Issue #17: `>= 10` jobs):** distingue explícitamente `not_estimable` (`n_jobs < 2` o mezcla heterogénea), `exploratory` (`2 <= n_jobs < 10`, estimable computacionalmente pero insuficiente frente al alcance de `>= 10` jobs) y `meets_min_10_jobs` (`n_jobs >= 10`), tanto a nivel global (`r07_sample_adequacy`) como informativo por estrato sin inventar un criterio nuevo de 10 jobs por estrato. Para particiones independientes A/A se exigen `n_jobs >= 4` (`>= 2` por brazo).
- **FPR A/A corregida:** nunca aplica intervalo de Wilson a pares solapados de los mismos jobs.
- **Potencia y MDE (`PowerAnalysisConfig`, `estimate_power_and_mde`):**
  - Valida `reps_per_job >= 1` (rechaza `<= 0` y booleanos), `alpha`/`target_power` en `(0, 1)`, `min_effect >= 0`, `trials >= 1` y `sign_flip_permutations >= 1`.
  - Propaga el número real de repeticiones por brazo (`reps_per_job = K` pares/brazo; muestras A/A por job = `2*K`), `power_trials` y `power_sign_flip_permutations` (defaults `500/500`, sin hardcode) desde cada estrato hacia `PowerAnalysisConfig`.
  - **C2 (dispersión pareada empírica):** el diseño pareado usa `sigma_paired_log = max(SD(d_i), RMS(d_i)) / sqrt(2)` calculado sobre `d_i = ln(arm_b_i / arm_a_i)` en lugar de `sigma_intra_log` del ANOVA no bloqueado (sin término muerto de bloque compartido), y añade `empirical_residual_sensitivity` para contrastes no normales o con colas pesadas.
  - **I2 y regla compuesta de `METHODOLOGY.md`:** cada punto reporta `power` (`P(p < alpha)`), `prob_min_effect`, `prob_run_accept` (`P(p < alpha ∧ |efecto_rel| >= min_effect)`), `prob_two_independent_runs` (`prob_run_accept**2`), sus intervalos de confianza Wilson al 95 % de incertidumbre Monte Carlo (`mc_ci95`), y `mc_step_uncertain` cuando la incertidumbre MC puede desplazar el escalón de MDE. `report.md` muestra el MDE con la regla completa del veredicto (`mde_verdict_by_k`); `min_k_for_5pct` solo mide significación y no basta para fijar `repetitions`.
  - **I1 (estimabilidad discreta en calibración A/A):** `analyze_aa_calibration()` exige `p_min < alpha` (`2 / C(2h, h) < alpha` en Mann–Whitney, i.e. `J >= 8` a `alpha = 0.05`; `2 / 2**m < alpha` en sign-flip/Wilcoxon sobre `m` diferencias no nulas, i.e. `m >= 6`). De lo contrario devuelve `status = "not_estimable"`.
  - **I3 (diagnósticos intra-job):** valida tiempos de `warmup_samples`, reconstruye el orden cronológico real mediante `(pair_index, order_in_pair)` y publica por estrato convergencia de warmup, deriva temporal OLS, autocorrelación lag-1, efecto de posición `2.º vs 1.º` bajo `AB`/`BA` y fracción de varianza eliminada por emparejamiento.
  - **I4 (semillas unificadas):** `in_job_paired_aa` y `aa_calibration` comparten los mismos resultados precalculados con semilla derivada de `(root_seed, workload_name, stratum, job_id)`.
  - **C1 (integridad y procedencia de campaña):** `analyze_noise_campaign()` y `scripts/runner_noise.py analyze` validan `expected_jobs`, `GITHUB_RUN_ID`, `GITHUB_RUN_ATTEMPT`, `git.sha`, `root_seed`, `job_seed == derive_seed(root_seed, "r07", "job", job_index)`, y publican `ImageOS`/`ImageVersion` y `campaign_provenance` (`missing_job_indices`, `extra_job_indices`, `completeness_status`, `scientific_campaign_valid`, ventana UTC). En `runner-noise.yml`, los fallos parciales conservan un informe diagnóstico marcado `incomplete_campaign_diagnostic` y terminan el job `analyze` con estado fallido. En modo parcial, los jobs inválidos se excluyen uno a uno (`excluded_jobs`, con su motivo); si los jobs son incompatibles entre sí, el informe conserva la causa sin resultados. Se admiten varios `GITHUB_RUN_ATTEMPT` del mismo run, de modo que relanzar solo los jobs fallidos completa la campaña. `--allow-multi-run` combina varios runs e identifica cada job por `(GITHUB_RUN_ID, job_id)`.
  - El diseño independiente usa por defecto **`direct_median_mc`** y conserva **`asymptotic_normal_approx`** (factor `π/2`).
  - Si `sigma_inter_log == 0`, `sigma_intra_log == 0` y `sigma_paired_log == 0`, devuelve `status: "not_estimable"`.
- **Auditoría de `cpu_s` (`wall_s` como métrica principal):**
  - `analysis.json` (`cpu_time`) y `report.md` (sección 3) reportan mediana, mínimo, máximo, IQR, ceros, `observed_min_step_s`, `inferred_quantization_step_s` (como hipótesis), `clock_resolution_verified: false` y advertencias explícitas para `cpu_s` (`os.times()`), distinguiéndolo de `wall_s` (`time.perf_counter_ns()`).
  - Un paso mínimo discreto observado (p. ej. `10 ms` o `20 ms`) puede ser un múltiplo de la resolución real del reloj del SO; no se afirma un tick exacto ni se generaliza a otras plataformas.
- **Contrato estricto de `compare_results(..., same_job=True)`:**
  - Si `same_job=True` pero las longitudes difieren, faltan pares o los entornos no coinciden (`cpu.model`, `ci.ImageOS`, `ci.ImageVersion`), lanza `ValueError` en lugar de caer silenciosamente a Mann–Whitney independiente.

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

- **`wall_s` (`time.perf_counter_ns()`):** su unidad de retorno son **nanosegundos** (convertidos a segundos en `wall_s`), y no se observó cuantización visible en las muestras de Smoke #1 ni #2. Sin embargo, **`time.get_clock_info("perf_counter").resolution` y `implementation` no se registraron en los artefactos de Smoke #1 y Smoke #2**, por lo que la resolución reportada por Python en aquellas ejecuciones queda como **no medida retrospectivamente**. Para futuras campañas, `run_noise_job` incorpora el bloque `wall_clock` (`capture_wall_clock_info()`) manteniendo compatibilidad con registros históricos (`wall_clock_info.status = "not_recorded"`).
- **`cpu_s` (`os.times()`):** en Smoke #1 y #2 todas las lecturas fueron múltiplos de `10 ms` (en Linux, paso mínimo discreto observado consistente con cuantización inferida de `~10 ms`, sin haberse verificado independientemente la resolución exacta del reloj del SO desde una fuente del kernel). En Smoke #2 los tres workloads superan varios pasos discretos (`cpu_med = 30 / 70 / 50 ms`).
- **Heterogeneidad real de `ubuntu-latest`:** las dos ejecuciones asignaron CPUs muy distintas (`AMD EPYC 9V45` con `L3 = 32 MiB` en Smoke #1 frente a `Intel(R) Xeon(R) 6973P-C` con `L3 = 480 MiB` expuesto por sysfs en Smoke #2). Eso explica por qué `mem_stream_triad` pasó de `~3,67 ms/pasada` a `~8,30 ms/pasada` (`~2,26×`) y `quantum_ref_rt` de `~0,71 ms/capa` a `~1,28 ms/capa` (`~1,80×`).
- **Veredicto operativo frente a `15–45 ms` y Opción B provisional:**
  - Frente al objetivo previo `15–45 ms`, solo `cpu_scalar_mix` (`26,549 ms`) quedó dentro en ambos SKUs (`22,334 ms` en EPYC, `26,549 ms` en Xeon); `mem_stream_triad` (`66,408 ms`) y `quantum_ref_rt` (`51,084 ms`) superaron `45 ms` en `Intel(R) Xeon(R) 6973P-C`.
  - **Opción B adoptada como dirección operativa provisional** (constantes `iterations = 160_000`, `passes = 8`, `layers = 40`): solo **Smoke #2 (`Intel(R) Xeon(R) 6973P-C`)** midió las tres cargas bajo Opción B (`26,549 / 66,408 / 51,084 ms`; muestras `26,402–70,172 ms`), mientras que en **Smoke #1 (`AMD EPYC 9V45`)** únicamente `cpu_scalar_mix` (`22,334 ms`) coincidió con la configuración B (`mem_stream_triad(passes=8)` y `quantum_ref_rt(layers=40)` **no** se han medido en EPYC). El intervalo operativo provisional **`15–75 ms`** engloba esas observaciones parciales; **no** es un rango verificado para Opción B en ambos SKUs, **no** modifica `METHODOLOGY.md` ni redefine los criterios de aceptación de `#17`.

### Limitaciones y datos no disponibles

- Un único job Smoke (`J = 1`) **no** permite estimar variabilidad inter-job, `ICC(1,1)`, calibración A/A ni potencia (`not_estimable`).
- El pico puntual de `3,132 ms` en Smoke #1 (`quantum_ref_rt`) y el outlier leve de `26,769 ms` en Smoke #2 (`cpu_scalar_mix`, valla IQR muy estrecha `0,365 ms`) ilustran las limitaciones de `n = 6` muestras.
- La clasificación de `mem_stream_triad` depende del LLC real expuesto por sysfs en cada runner (`main-memory-exceeding-llc` en EPYC `32 MiB`, `streaming-memory workload` en Xeon `480 MiB`). `analyze_noise_campaign` separa ambas clases en `strata` y marca como `not_estimable` cualquier inferencia global heterogénea.
- El diseño de potencia asume log-normalidad e independencia intra-job; el ruido real de VMs compartidas puede presentar colas pesadas o deriva temporal entre días no capturada en una sola ejecución.
- Los múltiplos de `10 ms` observados en Smoke #1/#2 corresponden únicamente al paso mínimo discreto observado de `os.times()` en los runners Linux evaluados; no prueban por sí solos la resolución exacta del kernel ni se generalizan a otras plataformas.
- El workflow `.github/workflows/runner-noise.yml` declara exclusivamente `workflow_dispatch`.

## 6. Campaña R07 (20 jobs)

- **Run:** [#51681996222](https://github.com/clevervi/Umbral/actions/runs/51681996222), `main` en `0ab5797deac6deccb92f6711630c0b37a498409b`, `root_seed = 170001`, `W = 3`, `K = 20`, imagen `ubuntu26` (`20261214.36.1`). Los 20 jobs son válidos y no falta ninguno.
- **Datos:** [`runner-noise-campaign/`](runner-noise-campaign/) guarda los 20 registros originales, el [informe completo](runner-noise-campaign/report.md) y `SHA256SUMS.txt`. El análisis se rehace con:

```bash
uv run --locked python scripts/runner_noise.py analyze docs/research/runner-noise-campaign --root-seed 170001 --expected-jobs 20 --expected-run-id 51681996222 --expected-git-sha 0ab5797deac6deccb92f6711630c0b37a498409b --expected-root-seed 170001 --measure-result success --out-dir out/runner-noise
```

### Variabilidad

Los jobs cayeron en 7 modelos de CPU: `EPYC 9V74` (7), `EPYC 7763` (4), `Xeon 6975P-C` (3), `EPYC 9V45` (2), `Xeon 8573C` (2), `Xeon 6973P-C` (1) y `Xeon 8370C` (1).

| Workload | CV intra-job (mediana) | CV inter-job (todos los modelos) | CV inter-job dentro de un modelo | Mediana más lenta / más rápida entre modelos |
|---|---:|---:|---:|---:|
| `cpu_scalar_mix` | 1,71 % | 18,19 % | 0,08–6,54 % | 1,7 |
| `mem_stream_triad` | 2,02 % | 39,85 % | 0,21–23,24 % | 3,8 |
| `quantum_ref_rt` | 1,67 % | 22,75 % | 0,59–3,61 % | 2,2 |

### Comparador real sobre los datos medidos

Además del modelo de potencia del informe, se aplicó `compare_paired_samples` a todas las ventanas de `K` pares consecutivos de las 60 series (20 jobs × 3 cargas), multiplicando el brazo B por el efecto. Las ventanas se solapan, así que las proporciones son descriptivas.

| Efecto aplicado a B | Veredicto contado | `K = 6` | `K = 10` | Series con < 80 % (`K = 10`) |
|---:|---|---:|---:|---:|
| 0 % (A/A) | cualquiera distinto de `inconclusive` | 0,3 % | 0,2 % | — |
| +5 % | `regressed` | 50,0 % | 55,0 % | 41 / 60 |
| +8 % | `regressed` | 94,3 % | 97,9 % | 2 / 60 |
| −8 % | `improved` | 93,9 % | 99,7 % | 0 / 60 |
| +10 % | `regressed` | 95,8 % | 98,5 % | 1 / 60 |

Con los 20 pares completos, ninguna de las 60 comparaciones A/A dio `improved` ni `regressed`; una tuvo `p < 0,05`. En el modelo de potencia, el peor de los 15 estratos con al menos 2 jobs acepta un efecto del 8 % el 86 % de las veces con `K = 10` y el 77 % con `K = 8`.

### Calentamiento

Tiempo medio del par de warmup dividido por la mediana medida de su serie (60 series):

| Par | Mediana | Percentil 90 | Series con > 3 % de exceso |
|---:|---:|---:|---:|
| 1.º | 1,032 | 1,092 | 31 |
| 2.º | 1,004 | 1,034 | 9 |
| 3.º | 1,003 | 1,027 | 4 |

### Decisión

| Parámetro | Valor | Motivo |
|---|---|---|
| Repeticiones | ≥ 10 pares | Primer `K` evaluado (6, 8, 10, 15, 20, 30) con potencia ≥ 80 % para un 8 % en todos los estratos analizados |
| Warmup | ≥ 2 pares | El exceso típico desaparece tras el primero; el segundo reduce los casos con más del 3 % de 9 a 4 |
| Efecto mínimo | 5 % en mediana | Sin falsos veredictos A/A con 20 pares; el efecto detectable con fiabilidad es del 8 % |
| A/B intercalado en el mismo job | obligatorio | Entre jobs, el modelo de CPU cambia la mediana hasta 3,8 veces |

### Límites de la campaña

- Los 20 jobs arrancaron en unos 35 segundos: no se midió la variación entre horas ni entre días.
- Ningún modelo de CPU llegó a 10 jobs y dos tuvieron uno solo, sin inferencia. Los resultados por estrato son exploratorios.
- Un job concreto puede salir desfavorable: en el job 6, `mem_stream_triad` solo detectó un +10 % en el 9 % de las ventanas. La repetición en ≥ 2 runs (METHODOLOGY §3.5) sigue siendo necesaria.
- Las cargas se miden dentro de un proceso. `ab.py` lanza subprocesos, cuyo ruido adicional no está incluido.
- Solo x86_64; ARM64 no se ha medido.

## 7. Dependencia y heterogeneidad entre jobs (R07-b)

Issue [#208](https://github.com/clevervi/Umbral/issues/208). Análisis de los mismos 20 registros de la campaña R07, sin mediciones nuevas, con [`umbral.benchmarking.noise_dependence`](../../src/umbral/benchmarking/noise_dependence.py). Resultados completos en [`dependence.md`](runner-noise-campaign/dependence.md) y [`dependence.json`](runner-noise-campaign/dependence.json), incluidos en `SHA256SUMS.txt`. Se regeneran con:

```bash
uv run --locked python scripts/runner_noise_dependence.py docs/research/runner-noise-campaign --seed 170001 --expected-jobs 20 --out-dir out/runner-noise-dependence
```

### Qué se comprueba

El análisis de R07 (§6) supone tres cosas que no había medido:

- **Que los contrastes `d_i = ln(B_i/A_i)` de un job son independientes entre sí.** R07 publica la autocorrelación de la serie cronológica y de las medias de par, no la de `d_i`.
- **Que los jobs son intercambiables.** El remuestreo de sensibilidad junta los `d_i` de todos los jobs, centrados y con signo aleatorio.
- **Que la incertidumbre de la potencia es solo de Monte Carlo.** `sigma_paired_log` no tenía intervalo.

### Resultados

| Carga | AC1 de `d_i`: media (nula) | Jobs con AC1 distinta de su permutación (p < 0,05) | Sesgo A/A: jobs con p < 0,05 | SD de `d` por job: mediana / máx. | `sigma_paired_log` (IC 95 % por jobs) |
|---|---:|---:|---:|---:|---:|
| `cpu_scalar_mix` | 0,023 (−0,049), p = 0,07 | 2 de 20 | 0 de 20 | 1,6 % / 5,8 % | 2,02 % [1,43, 2,49] |
| `mem_stream_triad` | −0,088 (−0,049), p = 0,36 | **5 de 20** (binomial p = 0,003) | 1 de 20 (p = 0,64) | 2,0 % / **11,0 %** (p = 0,0005) | 2,66 % [1,38, 3,86] |
| `quantum_ref_rt` | −0,096 (−0,050), p = 0,26 | 1 de 20 | 0 de 20 | 1,8 % / 4,6 % | 1,60 % [1,19, 1,97] |

- **Dependencia serial.** La AC1 media de `d_i` no se distingue de la de los mismos pares barajados en ninguna carga. En `mem_stream_triad`, 5 jobs tienen una AC1 propia (3 positivas y 2 negativas): hay dependencia en algunos jobs, pero sin un signo común. Con 20 pares, cada AC1 tiene un error típico en torno a 0,2: es un indicio, no una medida precisa.
- **Sesgo A/A.** Ningún indicio de que A y B difieran dentro de un job: 1 de 60 combinaciones de job y carga da p < 0,05, menos de las 3 esperables por azar.
- **Nivel de ruido.** En `mem_stream_triad`, el ruido cambia mucho de un job a otro: el job 6 tiene una SD de `d` del 11 %, 5,6 veces la mediana. Esa diferencia persiste entre jobs del mismo modelo de CPU (p = 0,011), así que no la explica el modelo. En las otras dos cargas, la variación es compatible con el azar.
- **Incertidumbre de `sigma_paired_log`.** Con bootstrap por jobs, el intervalo del 95 % va de −29 % a +23 % de la estimación en `cpu_scalar_mix` y de −48 % a +45 % en `mem_stream_triad`.

### Sensibilidad por job frente al remuestreo conjunto

Veredictos correctos con `K = 10` pares (efecto 0: `inconclusive`; efecto > 0: `regressed`). «Ventanas» son todas las series de 10 pares consecutivos reales de cada job, con el efecto sumado a B.

| Carga | Efecto | Remuestreo de R07 | Ventanas: media | Peor job | Jobs con < 80 % |
|---|---:|---:|---:|---:|---:|
| `cpu_scalar_mix` | 8 % | 99,6 % | 100 % | 100 % | 0 |
| `mem_stream_triad` | 0 % | 100 % | 99,5 % | 90,9 % (job 6) | — |
| `mem_stream_triad` | 8 % | 99,6 % | 93,6 % | 0 % (job 6) | 2 (jobs 6 y 10) |
| `mem_stream_triad` | 10 % | 99,9 % | 95,5 % | 9,1 % (job 6) | 1 |
| `quantum_ref_rt` | 8 % | 100 % | 100 % | 100 % | 0 |

El remuestreo conjunto acierta en la media, pero reparte el ruido del job 6 entre todos: no deja ver que un job ruidoso puede no detectar ni un 10 % y dar algún veredicto falso sin efecto. Con `K = 8`, `quantum_ref_rt` ya tiene un job por debajo del 80 % para un 8 % (61,5 %).

### Qué se puede afirmar

- Con ≥ 10 pares intercalados en el mismo job, un efecto del 8 % se detecta en todas las ventanas de todos los jobs en las cargas de CPU (`cpu_scalar_mix` y `quantum_ref_rt`).
- En la carga limitada por memoria, la potencia del 80 % para un 8 % se cumple en 18 de 20 jobs, no en todos. La causa es un nivel de ruido muy distinto entre jobs, no un sesgo entre brazos ni una dependencia serial común.
- Los parámetros de METHODOLOGY §3 se mantienen. Esto refuerza la exigencia de repetir en ≥ 2 runs independientes (§3.5), porque un solo job no basta: un job ruidoso falla de forma sistemática, no por azar.

### Límites

- Los mismos 20 jobs de una sola ventana de unos 35 segundos: la heterogeneidad entre horas o días puede ser mayor.
- Las ventanas de un mismo job se solapan. Sus proporciones describen el job, no son ensayos independientes.
- La prueba de sesgo por job tiene poca potencia con 20 pares cuando el job es ruidoso. «Sin indicio de sesgo» no demuestra que no lo haya.
- No se ha cambiado `noise.py`. Sus diagnósticos y su sensibilidad empírica siguen calculándose como antes. Este análisis los complementa, no los sustituye.
