# R07-b: dependencia y heterogeneidad de los contrastes pareados

Esquema `runner_noise_dependence.v1`, semilla 170001, 20 jobs, run 51681996222.

## Autocorrelación lag-1 de `d_i`

| Carga | Mediana | Media | Media nula | p (media) | Jobs con p < 0,05 | Esperados |
|---|---:|---:|---:|---:|---:|---:|
| `cpu_scalar_mix` | -0.031 | 0.023 | -0.049 | 0.0675 | 2 | 1.0 |
| `mem_stream_triad` | -0.111 | -0.088 | -0.049 | 0.3643 | 5 | 1.0 |
| `quantum_ref_rt` | -0.047 | -0.096 | -0.050 | 0.2624 | 1 | 1.0 |

## Diferencias entre jobs

| Carga | Razón de dispersión | p (todos) | p (mismo CPU) | Jobs con sesgo A/A (p < 0,05) | p binomial | SD de `d` por job: mín. / mediana / máx. | Máx./mediana | p | Job más ruidoso |
|---|---:|---:|---:|---:|---:|---|---:|---:|---|
| `cpu_scalar_mix` | 0.39 | 0.9935 | 0.9750 | 0 de 20 | 1.000 | 0.0042 / 0.0160 / 0.0575 | 3.6 | 0.0915 | job-11 |
| `mem_stream_triad` | 2.56 | 0.0010 | 0.0110 | 1 de 20 | 0.642 | 0.0039 / 0.0196 / 0.1100 | 5.6 | 0.0005 | job-06 |
| `quantum_ref_rt` | 0.75 | 0.7671 | 0.9740 | 0 de 20 | 1.000 | 0.0035 / 0.0177 / 0.0455 | 2.6 | 0.3968 | job-16 |

## `sigma_paired_log` con bootstrap por jobs

| Carga | Estimación | IC 95 % |
|---|---:|---|
| `cpu_scalar_mix` | 0.0202 | [0.0143, 0.0249] |
| `mem_stream_triad` | 0.0266 | [0.0138, 0.0386] |
| `quantum_ref_rt` | 0.0160 | [0.0119, 0.0197] |

## Veredictos correctos: remuestreo de R07 frente a ventanas reales de cada job

Con efecto 0 cuenta como correcto `inconclusive`; con efecto > 0, `regressed`.

| Carga | K | Efecto | R07 (todos juntos) | Ventanas: media | Mediana por job | Peor job | Jobs < 80 % |
|---|---:|---:|---:|---:|---:|---:|---:|
| `cpu_scalar_mix` | 6 | 0.0 % | 100.0 % | 100.0 % | 100.0 % | 100.0 % | — |
| `cpu_scalar_mix` | 6 | 5.0 % | 47.2 % | 52.7 % | 50.0 % | 20.0 % | 17 |
| `cpu_scalar_mix` | 6 | 8.0 % | 91.6 % | 98.3 % | 100.0 % | 80.0 % | 0 |
| `cpu_scalar_mix` | 6 | 10.0 % | 94.6 % | 99.3 % | 100.0 % | 93.3 % | 0 |
| `cpu_scalar_mix` | 8 | 0.0 % | 100.0 % | 100.0 % | 100.0 % | 100.0 % | — |
| `cpu_scalar_mix` | 8 | 5.0 % | 46.6 % | 58.5 % | 61.5 % | 15.4 % | 15 |
| `cpu_scalar_mix` | 8 | 8.0 % | 95.2 % | 99.2 % | 100.0 % | 92.3 % | 0 |
| `cpu_scalar_mix` | 8 | 10.0 % | 98.7 % | 99.6 % | 100.0 % | 92.3 % | 0 |
| `cpu_scalar_mix` | 10 | 0.0 % | 100.0 % | 100.0 % | 100.0 % | 100.0 % | — |
| `cpu_scalar_mix` | 10 | 5.0 % | 49.9 % | 62.3 % | 72.7 % | 0.0 % | 10 |
| `cpu_scalar_mix` | 10 | 8.0 % | 99.6 % | 100.0 % | 100.0 % | 100.0 % | 0 |
| `cpu_scalar_mix` | 10 | 10.0 % | 100.0 % | 100.0 % | 100.0 % | 100.0 % | 0 |
| `cpu_scalar_mix` | 12 | 0.0 % | 100.0 % | 100.0 % | 100.0 % | 100.0 % | — |
| `cpu_scalar_mix` | 12 | 5.0 % | 47.3 % | 62.8 % | 72.2 % | 0.0 % | 11 |
| `cpu_scalar_mix` | 12 | 8.0 % | 99.9 % | 100.0 % | 100.0 % | 100.0 % | 0 |
| `cpu_scalar_mix` | 12 | 10.0 % | 100.0 % | 100.0 % | 100.0 % | 100.0 % | 0 |
| `mem_stream_triad` | 6 | 0.0 % | 100.0 % | 99.0 % | 100.0 % | 86.7 % | — |
| `mem_stream_triad` | 6 | 5.0 % | 46.9 % | 47.0 % | 46.7 % | 0.0 % | 18 |
| `mem_stream_triad` | 6 | 8.0 % | 92.8 % | 94.3 % | 100.0 % | 0.0 % | 1 |
| `mem_stream_triad` | 6 | 10.0 % | 93.5 % | 95.0 % | 100.0 % | 0.0 % | 1 |
| `mem_stream_triad` | 8 | 0.0 % | 100.0 % | 99.2 % | 100.0 % | 84.6 % | — |
| `mem_stream_triad` | 8 | 5.0 % | 47.9 % | 46.2 % | 46.2 % | 0.0 % | 18 |
| `mem_stream_triad` | 8 | 8.0 % | 95.8 % | 93.5 % | 100.0 % | 0.0 % | 2 |
| `mem_stream_triad` | 8 | 10.0 % | 97.5 % | 96.2 % | 100.0 % | 23.1 % | 1 |
| `mem_stream_triad` | 10 | 0.0 % | 100.0 % | 99.5 % | 100.0 % | 90.9 % | — |
| `mem_stream_triad` | 10 | 5.0 % | 52.6 % | 46.8 % | 54.5 % | 0.0 % | 18 |
| `mem_stream_triad` | 10 | 8.0 % | 99.6 % | 93.6 % | 100.0 % | 0.0 % | 2 |
| `mem_stream_triad` | 10 | 10.0 % | 99.9 % | 95.5 % | 100.0 % | 9.1 % | 1 |
| `mem_stream_triad` | 12 | 0.0 % | 100.0 % | 99.4 % | 100.0 % | 88.9 % | — |
| `mem_stream_triad` | 12 | 5.0 % | 49.5 % | 44.4 % | 50.0 % | 0.0 % | 16 |
| `mem_stream_triad` | 12 | 8.0 % | 99.8 % | 95.0 % | 100.0 % | 0.0 % | 1 |
| `mem_stream_triad` | 12 | 10.0 % | 100.0 % | 96.1 % | 100.0 % | 22.2 % | 1 |
| `quantum_ref_rt` | 6 | 0.0 % | 100.0 % | 100.0 % | 100.0 % | 100.0 % | — |
| `quantum_ref_rt` | 6 | 5.0 % | 48.2 % | 50.3 % | 50.0 % | 13.3 % | 17 |
| `quantum_ref_rt` | 6 | 8.0 % | 92.2 % | 90.3 % | 100.0 % | 53.3 % | 4 |
| `quantum_ref_rt` | 6 | 10.0 % | 94.9 % | 93.0 % | 100.0 % | 53.3 % | 3 |
| `quantum_ref_rt` | 8 | 0.0 % | 100.0 % | 100.0 % | 100.0 % | 100.0 % | — |
| `quantum_ref_rt` | 8 | 5.0 % | 48.0 % | 47.3 % | 42.3 % | 7.7 % | 18 |
| `quantum_ref_rt` | 8 | 8.0 % | 99.4 % | 98.1 % | 100.0 % | 61.5 % | 1 |
| `quantum_ref_rt` | 8 | 10.0 % | 100.0 % | 100.0 % | 100.0 % | 100.0 % | 0 |
| `quantum_ref_rt` | 10 | 0.0 % | 100.0 % | 100.0 % | 100.0 % | 100.0 % | — |
| `quantum_ref_rt` | 10 | 5.0 % | 50.0 % | 55.9 % | 50.0 % | 0.0 % | 13 |
| `quantum_ref_rt` | 10 | 8.0 % | 100.0 % | 100.0 % | 100.0 % | 100.0 % | 0 |
| `quantum_ref_rt` | 10 | 10.0 % | 100.0 % | 100.0 % | 100.0 % | 100.0 % | 0 |
| `quantum_ref_rt` | 12 | 0.0 % | 100.0 % | 100.0 % | 100.0 % | 100.0 % | — |
| `quantum_ref_rt` | 12 | 5.0 % | 51.0 % | 57.2 % | 55.6 % | 0.0 % | 14 |
| `quantum_ref_rt` | 12 | 8.0 % | 100.0 % | 100.0 % | 100.0 % | 100.0 % | 0 |
| `quantum_ref_rt` | 12 | 10.0 % | 100.0 % | 100.0 % | 100.0 % | 100.0 % | 0 |
