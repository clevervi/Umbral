# Caracterización del ruido de runners (R07, `J=20`, `x86_64`)

Suficiencia global (referencia Issue #17: `>= 10` jobs): **`meets_min_10_jobs`**.

## 0. Procedencia y completitud de la campaña

- **Estado de completitud:** `complete` (válida científicamente: `True`)
- **Jobs recibidos / esperados:** `20` / `20` (ausentes: `[]`, extra: `[]`)
- **Resultado `measure`:** `success` · `root_seed`: `170001`
- **`GITHUB_RUN_ID`:** `['51681996222']` · attempts: `['1']`
- **`git.sha`:** `['0ab5797deac6deccb92f6711630c0b37a498409b']` · imágenes: `['ubuntu26 (20261214.36.1)']`
- **Ventana UTC:** `2026-12-24T22:55:46.402795Z` .. `2026-12-24T22:56:21.582072Z` (20/20 jobs)

## 1. Resumen global (descriptivo cuando hay múltiples estratos)

| Workload | Ámbito | CV intra (med.) | CV intra rob. | Mediana inter (ms) | CV inter | ICC(1,1) |
|---|---|---:|---:|---:|---:|---:|
| `cpu_scalar_mix` | descriptivo heterogéneo | 1.71% | 0.77% | 31.04 | 18.19% | not_estimable |
| `mem_stream_triad` | descriptivo heterogéneo | 2.02% | 1.67% | 36.65 | 39.85% | not_estimable |
| `quantum_ref_rt` | descriptivo heterogéneo | 1.67% | 0.47% | 42.55 | 22.75% | not_estimable |

## 2. Resultados por estrato compatible `(cpu.model, workload_class)`

| Workload | `cpu.model` | `workload_class` | `J` | CV intra | Mediana (ms) | CV inter | ICC(1,1) | Inferencia | Evidencia |
|---|---|---|---:|---:|---:|---:|---:|---|---|
| `cpu_scalar_mix` | `AMD EPYC 7763 64-Core Processor` | `cpu-bound` | 4 | 3.11% | 37.44 | 6.54% | 0.736 | `estimable` | `exploratory` |
| `cpu_scalar_mix` | `AMD EPYC 9V45 96-Core Processor` | `cpu-bound` | 2 | 1.71% | 21.71 | 2.64% | 0.693 | `estimable` | `exploratory` |
| `cpu_scalar_mix` | `AMD EPYC 9V74 80-Core Processor` | `cpu-bound` | 7 | 0.81% | 31.02 | 1.50% | 0.383 | `estimable` | `exploratory` |
| `cpu_scalar_mix` | `INTEL(R) XEON(R) PLATINUM 8573C` | `cpu-bound` | 2 | 0.75% | 32.32 | 0.08% | 0.000 | `estimable` | `exploratory` |
| `cpu_scalar_mix` | `Intel(R) Xeon(R) 6973P-C` | `cpu-bound` | 1 | 7.31% | 26.32 | - | not_estimable | `not_estimable` | `not_estimable` |
| `cpu_scalar_mix` | `Intel(R) Xeon(R) 6975P-C` | `cpu-bound` | 3 | 0.71% | 24.42 | 1.14% | 0.256 | `estimable` | `exploratory` |
| `cpu_scalar_mix` | `Intel(R) Xeon(R) Platinum 8370C CPU @ 2.80GHz` | `cpu-bound` | 1 | 8.17% | 35.80 | - | not_estimable | `not_estimable` | `not_estimable` |
| `mem_stream_triad` | `AMD EPYC 7763 64-Core Processor` | `main-memory-exceeding-llc` | 4 | 4.24% | 42.73 | 23.24% | 0.917 | `estimable` | `exploratory` |
| `mem_stream_triad` | `AMD EPYC 9V45 96-Core Processor` | `main-memory-exceeding-llc` | 2 | 1.57% | 26.51 | 0.21% | 0.033 | `estimable` | `exploratory` |
| `mem_stream_triad` | `AMD EPYC 9V74 80-Core Processor` | `main-memory-exceeding-llc` | 7 | 1.82% | 34.24 | 2.24% | 0.306 | `estimable` | `exploratory` |
| `mem_stream_triad` | `INTEL(R) XEON(R) PLATINUM 8573C` | `streaming-memory workload` | 2 | 4.04% | 65.90 | 22.19% | 0.966 | `estimable` | `exploratory` |
| `mem_stream_triad` | `Intel(R) Xeon(R) 6973P-C` | `streaming-memory workload` | 1 | 3.68% | 56.00 | - | not_estimable | `not_estimable` | `not_estimable` |
| `mem_stream_triad` | `Intel(R) Xeon(R) 6975P-C` | `streaming-memory workload` | 3 | 0.72% | 49.72 | 1.44% | 0.595 | `estimable` | `exploratory` |
| `mem_stream_triad` | `Intel(R) Xeon(R) Platinum 8370C CPU @ 2.80GHz` | `main-memory-exceeding-llc` | 1 | 2.55% | 101.78 | - | not_estimable | `not_estimable` | `not_estimable` |
| `quantum_ref_rt` | `AMD EPYC 7763 64-Core Processor` | `quantum-reference-statevector` | 4 | 1.22% | 58.60 | 3.61% | 0.828 | `estimable` | `exploratory` |
| `quantum_ref_rt` | `AMD EPYC 9V45 96-Core Processor` | `quantum-reference-statevector` | 2 | 1.93% | 28.50 | 3.60% | 0.760 | `estimable` | `exploratory` |
| `quantum_ref_rt` | `AMD EPYC 9V74 80-Core Processor` | `quantum-reference-statevector` | 7 | 1.42% | 42.55 | 0.75% | 0.111 | `estimable` | `exploratory` |
| `quantum_ref_rt` | `INTEL(R) XEON(R) PLATINUM 8573C` | `quantum-reference-statevector` | 2 | 1.25% | 52.19 | 1.20% | 0.400 | `estimable` | `exploratory` |
| `quantum_ref_rt` | `Intel(R) Xeon(R) 6973P-C` | `quantum-reference-statevector` | 1 | 1.90% | 39.53 | - | not_estimable | `not_estimable` | `not_estimable` |
| `quantum_ref_rt` | `Intel(R) Xeon(R) 6975P-C` | `quantum-reference-statevector` | 3 | 0.41% | 38.73 | 0.59% | 0.282 | `estimable` | `exploratory` |
| `quantum_ref_rt` | `Intel(R) Xeon(R) Platinum 8370C CPU @ 2.80GHz` | `quantum-reference-statevector` | 1 | 4.52% | 64.11 | - | not_estimable | `not_estimable` | `not_estimable` |

> **cpu_scalar_mix:** El total global alcanza 20 jobs (>= 10), pero ningún estrato individual alcanza 10 jobs; las inferencias específicas por estrato siguen siendo exploratorias.

> **mem_stream_triad:** El total global alcanza 20 jobs (>= 10), pero ningún estrato individual alcanza 10 jobs; las inferencias específicas por estrato siguen siendo exploratorias.

> **quantum_ref_rt:** El total global alcanza 20 jobs (>= 10), pero ningún estrato individual alcanza 10 jobs; las inferencias específicas por estrato siguen siendo exploratorias.

## 3. Resumen descriptivo de `cpu_s` (auxiliar; métrica principal: `wall_s`)

La resolución real del reloj del SO no está verificada desde las muestras.

| Workload | `cpu_s` med. (ms) | Ceros | Paso mín. obs. (ms) | Advertencias |
|---|---:|---:|---:|---|
| `cpu_scalar_mix` | 30.00 | 0/800 | 10.00 | wall_s (time.perf_counter_ns()) es la métrica principal; cpu_s es auxiliar descriptiva.; Paso mínimo discreto observado en cpu_s de ~10.0 ms (cuantización inferida como hipótesis; puede ser un múltiplo de la resolución real del reloj y no se generaliza a otras plataformas).; Paso mínimo observado (10.0 ms) >= 10 % de la mediana de cpu_s (30.0 ms). |
| `mem_stream_triad` | 40.00 | 0/800 | 10.00 | wall_s (time.perf_counter_ns()) es la métrica principal; cpu_s es auxiliar descriptiva.; Paso mínimo discreto observado en cpu_s de ~10.0 ms (cuantización inferida como hipótesis; puede ser un múltiplo de la resolución real del reloj y no se generaliza a otras plataformas).; Paso mínimo observado (10.0 ms) >= 10 % de la mediana de cpu_s (40.0 ms). |
| `quantum_ref_rt` | 40.00 | 0/800 | 10.00 | wall_s (time.perf_counter_ns()) es la métrica principal; cpu_s es auxiliar descriptiva.; Paso mínimo discreto observado en cpu_s de ~10.0 ms (cuantización inferida como hipótesis; puede ser un múltiplo de la resolución real del reloj y no se generaliza a otras plataformas).; Paso mínimo observado (10.0 ms) >= 10 % de la mediana de cpu_s (40.0 ms). |

## 4. Calibración A/A, potencia/MDE y diagnósticos intra-job por estrato

| Workload | Estrato | `sigma_paired` | A/A SF | A/A MWU | MDE veredicto | Deriva med. | AC1 cron. | 2.º vs 1.º | Red. var. |
|---|---|---:|---|---|---:|---:|---:|---:|---:|
| `cpu_scalar_mix` | `AMD EPYC 7763 64-Core Processor | cpu-bound` | 2.31% | `estimable` (0.00%) | `not_estimable` | 8.00% (K=20) | -0.19% | 0.011 | -0.06% | 59.34% |
| `cpu_scalar_mix` | `AMD EPYC 9V45 96-Core Processor | cpu-bound` | 1.39% | `estimable` (0.00%) | `not_estimable` | 8.00% (K=20) | 0.22% | 0.260 | 0.02% | 32.46% |
| `cpu_scalar_mix` | `AMD EPYC 9V74 80-Core Processor | cpu-bound` | 2.00% | `estimable` (0.00%) | `not_estimable` | 8.00% (K=20) | -0.10% | 0.081 | -0.00% | 31.30% |
| `cpu_scalar_mix` | `INTEL(R) XEON(R) PLATINUM 8573C | cpu-bound` | 0.82% | `estimable` (0.00%) | `not_estimable` | 8.00% (K=20) | -0.10% | 0.071 | 0.03% | -1.29% |
| `cpu_scalar_mix` | `Intel(R) Xeon(R) 6973P-C | cpu-bound` | - | - | - | - | - | - | - | - |
| `cpu_scalar_mix` | `Intel(R) Xeon(R) 6975P-C | cpu-bound` | 2.00% | `estimable` (0.00%) | `not_estimable` | 8.00% (K=20) | -0.16% | -0.042 | -0.40% | 3.66% |
| `cpu_scalar_mix` | `Intel(R) Xeon(R) Platinum 8370C CPU @ 2.80GHz | cpu-bound` | - | - | - | - | - | - | - | - |
| `mem_stream_triad` | `AMD EPYC 7763 64-Core Processor | main-memory-exceeding-llc` | 4.38% | `estimable` (0.00%) | `not_estimable` | 8.00% (K=20) | 7.46% | 0.355 | -0.05% | 57.04% |
| `mem_stream_triad` | `AMD EPYC 9V45 96-Core Processor | main-memory-exceeding-llc` | 1.55% | `estimable` (0.00%) | `not_estimable` | 8.00% (K=20) | -0.35% | 0.159 | 0.20% | 14.39% |
| `mem_stream_triad` | `AMD EPYC 9V74 80-Core Processor | main-memory-exceeding-llc` | 2.56% | `estimable` (14.29%) | `not_estimable` | 8.00% (K=20) | -0.85% | 0.271 | -0.00% | 47.91% |
| `mem_stream_triad` | `INTEL(R) XEON(R) PLATINUM 8573C | streaming-memory workload` | 2.02% | `estimable` (0.00%) | `not_estimable` | 8.00% (K=20) | -2.66% | 0.667 | 0.72% | 79.32% |
| `mem_stream_triad` | `Intel(R) Xeon(R) 6973P-C | streaming-memory workload` | - | - | - | - | - | - | - | - |
| `mem_stream_triad` | `Intel(R) Xeon(R) 6975P-C | streaming-memory workload` | 0.82% | `estimable` (0.00%) | `not_estimable` | 8.00% (K=20) | -0.17% | 0.245 | 0.09% | 66.28% |
| `mem_stream_triad` | `Intel(R) Xeon(R) Platinum 8370C CPU @ 2.80GHz | main-memory-exceeding-llc` | - | - | - | - | - | - | - | - |
| `quantum_ref_rt` | `AMD EPYC 7763 64-Core Processor | quantum-reference-statevector` | 1.11% | `estimable` (0.00%) | `not_estimable` | 8.00% (K=20) | -0.38% | 0.164 | 0.05% | 45.09% |
| `quantum_ref_rt` | `AMD EPYC 9V45 96-Core Processor | quantum-reference-statevector` | 1.38% | `estimable` (0.00%) | `not_estimable` | 8.00% (K=20) | -2.36% | 0.373 | -0.19% | 48.51% |
| `quantum_ref_rt` | `AMD EPYC 9V74 80-Core Processor | quantum-reference-statevector` | 1.82% | `estimable` (0.00%) | `not_estimable` | 8.00% (K=20) | -0.10% | 0.038 | 0.12% | 68.46% |
| `quantum_ref_rt` | `INTEL(R) XEON(R) PLATINUM 8573C | quantum-reference-statevector` | 1.32% | `estimable` (0.00%) | `not_estimable` | 8.00% (K=20) | 1.76% | 0.082 | -0.31% | 6.75% |
| `quantum_ref_rt` | `Intel(R) Xeon(R) 6973P-C | quantum-reference-statevector` | - | - | - | - | - | - | - | - |
| `quantum_ref_rt` | `Intel(R) Xeon(R) 6975P-C | quantum-reference-statevector` | 1.31% | `estimable` (0.00%) | `not_estimable` | 8.00% (K=20) | -0.41% | 0.238 | -0.09% | -14.48% |
| `quantum_ref_rt` | `Intel(R) Xeon(R) Platinum 8370C CPU @ 2.80GHz | quantum-reference-statevector` | - | - | - | - | - | - | - | - |

`MDE veredicto`: menor efecto de la rejilla que un run acepta con la potencia objetivo aplicando la regla completa (`p < alpha` y `|efecto| >= min_effect`) con `K` pares.

## 5. Limitaciones
- Una única ejecución de J jobs representa una ventana temporal limitada y no caracteriza por completo la variabilidad entre días.
- La inferencia (ANOVA, ICC, bootstrap, A/A y potencia) solo se calcula dentro de estratos compatibles (cpu.model, workload_class); no se mezclan SKUs ni clases de memoria en la misma inferencia.
- Los agregados globales de múltiples estratos son estrictamente descriptivos.
- El umbral >= 10 jobs procede del alcance de Issue #17; un estrato con < 10 jobs se etiqueta como exploratory aunque el total global alcance 10 jobs.
- wall_s (perf_counter_ns) es la métrica temporal principal; cpu_s (os.times) es descriptiva auxiliar y observed_min_step_s no demuestra la resolución exacta del reloj del SO.
- Los valores de warmup, repetitions y min_effect en METHODOLOGY.md permanecen provisionales hasta completar la campaña empírica.
- R07 mide in-process con búferes preasignados y no incluye el overhead de arranque de subprocesos de isolate_subprocesses=True usado en benchmark_experiment / ab.py.
- El bootstrap por clústeres remuestreando J jobs completos presenta un sesgo a la baja aproximado de (J-1)/J en varianza inter-job para J pequeño.
- En power_mde se separan potencia por run (P(p < alpha)), efecto mínimo y regla compuesta de dos runs independientes (prob_two_independent_runs = prob_run_accept**2).
