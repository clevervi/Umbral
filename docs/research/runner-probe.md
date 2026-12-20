# Sonda de entorno del runner

Issue: [#11](https://github.com/clevervi/Umbral/issues/11) (R01, M0). Estado: **criterio formal de 5 días UTC cumplido (6/5 días UTC distintos registrados)** · métrica adicional de cobertura estricta: **4/5 jornadas `workflow_dispatch` duales x86+ARM en `main`** (issue abierto hasta revisión e integración humana).

## Objetivo

Sustituir las cifras nominales de GitHub (4 vCPU, 16 GB RAM, 14 GB SSD en `ubuntu-latest` para repos públicos, ver [matriz tecnológica](TECHNOLOGY_MATRIX.md)) por mediciones reales de cada ejecución, y estimar cuánto varían entre runs y días.

## Cómo se mide

- Script: [`scripts/probe_runner.py`](../../scripts/probe_runner.py), solo stdlib y `/proc`, sin instalar el paquete.
- Workflow: [`probe.yml`](../../.github/workflows/probe.yml), `permissions: contents: read`, sin cron. Se lanza a mano (`workflow_dispatch`) en `ubuntu-latest` y, opcionalmente, en `ubuntu-24.04-arm`; un fallo del runner ARM no invalida la sonda x86. También corre en los PRs que cambian la sonda o su workflow (solo x86, sin secretos), para validar el cambio.
- Salida: un JSON por runner como artefacto `probe-<runner>-<run_id>` (retención 14 días), un resumen en la página del run y una anotación `runner-probe` con el registro compacto en JSON de una línea, que puede leerse con la API REST de check-runs (`GET /repos/{owner}/{repo}/check-runs/{job_id}/annotations`) sin descargar artefactos.

Para lanzarlo: pestaña *Actions* → *probe* → *Run workflow*.

### Campos del JSON (`schema_version` 1)

| Bloque | Contenido |
|---|---|
| `cpu` | Modelo, CPUs lógicas (`/proc/cpuinfo`, `os.cpu_count`, afinidad), AVX/AVX2/FMA, AVX-512 y sus flags, NEON/SVE en ARM |
| `memory` | RAM total y disponible, swap (`/proc/meminfo`) |
| `disk` | Total y libre en `/`, `$GITHUB_WORKSPACE` y `$RUNNER_TEMP` |
| `cgroup` | `cpu.max` y `memory.max` de cgroup v2, si existen |
| `os` | Sistema, kernel, `PRETTY_NAME` de `/etc/os-release` |
| `python` | Implementación, versión y ejecutable del Python del sistema |
| `runner` | `ImageOS`, `ImageVersion`, `RUNNER_ARCH`, commit y `run_id` |
| `timing` | 15 repeticiones de un bucle aritmético fijo: mínimo, mediana, máximo, desviación y coeficiente de variación |

### Registro compacto (anotación `runner-probe`)

Subconjunto estable del JSON, en este orden, pensado para la tabla de resultados. Un dato que la sonda no pudo leer sale como `null`, nunca como texto de relleno.

| Clave | Origen |
|---|---|
| `schema_version`, `collected_at` | Versión del esquema y hora UTC de la medición |
| `run_id`, `run_attempt`, `sha` | `GITHUB_RUN_ID`, `GITHUB_RUN_ATTEMPT`, `GITHUB_SHA` |
| `image_os`, `image_version` | `ImageOS`, `ImageVersion` del runner |
| `arch`, `cpu`, `vcpu`, `avx2`, `avx512` | Bloque `cpu` |
| `ram_total_bytes`, `ram_available_bytes` | Bloque `memory` |
| `disk_free_root_bytes` | Disco libre en `/` |
| `os`, `kernel`, `python` | `PRETTY_NAME`, versión del kernel y del Python del sistema |
| `cv` | Coeficiente de variación del bucle |

El bloque `timing` es solo un indicador grueso de ruido; la caracterización rigurosa es [#17](https://github.com/clevervi/Umbral/issues/17).

## Resultados

Ninguna cifra se publica aquí sin enlace al run que la produjo. El criterio de aceptación pide al menos 5 ejecuciones en días distintos.

| Fecha (UTC) | Run | Evento | Runner / imagen | CPU | vCPU | AVX2 / AVX-512 | RAM total | Disco libre `/` | CV bucle |
|---|---|---|---|---|---|---|---|---|---|
| 2026-12-10 11:23 | [#48534892909](https://github.com/clevervi/Umbral/actions/runs/48534892909) | `workflow_dispatch` | `ubuntu-latest` (`ubuntu26` `20261129.15.1`) | AMD EPYC 9V74 80-Core Processor | 4 | sí / no | 15,61 GiB | 86,77 GiB | 4,26 % |
| 2026-12-10 11:23 | [#48534892909](https://github.com/clevervi/Umbral/actions/runs/48534892909) | `workflow_dispatch` | `ubuntu-24.04-arm` (`ubuntu24-arm64` `20261207.207.1`) | Neoverse-N2 | 4 | no / no | 15,57 GiB | 105,71 GiB | 0,05 % |
| 2026-12-11 01:56 | [#48694131293](https://github.com/clevervi/Umbral/actions/runs/48694131293) | `pull_request` | `ubuntu-latest` (`ubuntu26` `20261129.15.1`) | AMD EPYC 9V74 80-Core Processor | 4 | sí / sí | 15,61 GiB | 86,77 GiB | 8,21 % |
| 2026-12-12 09:07 | [#48955974265](https://github.com/clevervi/Umbral/actions/runs/48955974265) | `pull_request` | `ubuntu-latest` (`ubuntu26` `20261129.15.1`) | AMD EPYC 9V45 96-Core Processor | 4 | sí / sí | 15,61 GiB | 86,76 GiB | 18,28 % |
| 2026-12-12 09:50 | [#48959818998](https://github.com/clevervi/Umbral/actions/runs/48959818998) | `pull_request` | `ubuntu-latest` (`ubuntu26` `20261129.15.1`) | AMD EPYC 7763 64-Core Processor | 4 | sí / no | 15,61 GiB | 86,76 GiB | 1,05 % |
| 2026-12-14 19:10 | [#49369107003](https://github.com/clevervi/Umbral/actions/runs/49369107003) | `workflow_dispatch` | `ubuntu-latest` (`ubuntu26` `20261129.15.1`) | AMD EPYC 9V74 80-Core Processor | 4 | sí / sí | 15,61 GiB | 86,76 GiB | 1,01 % |
| 2026-12-14 19:10 | [#49369107003](https://github.com/clevervi/Umbral/actions/runs/49369107003) | `workflow_dispatch` | `ubuntu-24.04-arm` (`ubuntu24-arm64` `20261207.207.1`) | Neoverse-N2 | 4 | no / no | 15,57 GiB | 105,71 GiB | 0,09 % |
| 2026-12-15 01:32 | [#49439109564](https://github.com/clevervi/Umbral/actions/runs/49439109564) | `workflow_dispatch` | `ubuntu-latest` (`ubuntu26` `20261129.15.1`) | Intel(R) Xeon(R) 6975P-C | 4 | sí / sí | 15,33 GiB | 90,17 GiB | 1,99 % |
| 2026-12-15 01:32 | [#49439109564](https://github.com/clevervi/Umbral/actions/runs/49439109564) | `workflow_dispatch` | `ubuntu-24.04-arm` (`ubuntu24-arm64` `20261207.207.1`) | Neoverse-N2 | 4 | no / no | 15,57 GiB | 105,71 GiB | 0,14 % |
| 2026-12-20 14:26 | [#50637285596](https://github.com/clevervi/Umbral/actions/runs/50637285596) | `workflow_dispatch` | `ubuntu-latest` (`ubuntu26` `20261214.36.1`) | AMD EPYC 7763 64-Core Processor | 4 | sí / no | 15,61 GiB | 85,86 GiB | 9,87 % |
| 2026-12-20 14:26 | [#50637285596](https://github.com/clevervi/Umbral/actions/runs/50637285596) | `workflow_dispatch` | `ubuntu-24.04-arm` (`ubuntu24-arm64` `20261213.212.1`) | Neoverse-V3 | 4 | no / no | 15,57 GiB | 105,93 GiB | 0,17 % |

*Nota SIMD/SO en ARM y kernel:* en `ubuntu-24.04-arm` (`Ubuntu 24.04.5 LTS`, kernel `7.0.0-1020-azure`, Python `3.12.3`) no aplican AVX2/AVX-512; los hosts `Neoverse-N2` (10, 14 y 15 dic.) anunciaron `NEON` y `SVE`, mientras que `Neoverse-V3` (20 dic.) anunció `NEON`, `SVE` y `SVE2`. En `ubuntu-latest` (`Ubuntu 26.04.1 LTS`, Python `3.14.4`), el kernel observado fue `7.0.0-1020-azure` (10, 12 y 14 dic.), `7.0.0-1018-aws` (15 dic.) y `7.0.0-1024-azure` (20 dic.).

## Conclusiones

- **Criterio formal de #11 cumplido (`6/5` días UTC distintos):** el issue exige al menos 5 ejecuciones registradas en días UTC distintos, sin restringir el tipo de evento ni exigir cobertura simultánea x86+ARM. Quedan verificados 6 días UTC (`2026-12-10`, `2026-12-11`, `2026-12-12`, `2026-12-14`, `2026-12-15` y `2026-12-20`).
- **Métrica adicional de cobertura estricta (`4/5`):** cuatro de esos días corresponden a ejecuciones manuales `workflow_dispatch` en `main` con cobertura dual x86+ARM (`10`, `14`, `15` y `20` dic.). No es una condición obligatoria de `#11`; añadir una quinta jornada manual dual sería opcional.
- En `ubuntu-latest` (x86_64) han aparecido cuatro modelos de CPU distintos (`AMD EPYC 9V74`, `AMD EPYC 9V45`, `AMD EPYC 7763` e `Intel(R) Xeon(R) 6975P-C`), con presencia variable de `AVX-512` (ausente en `7763` y en el `9V74` del 10 dic.) y variación puntual de proveedor/kernel (`7.0.0-1018-aws` el 15 dic. con `15,33 GiB` RAM y `90,17 GiB` libres en `/` frente a Azure), reforzando la necesidad de pruebas A/B intercaladas en el mismo job.
- En `ubuntu-24.04-arm` (aarch64), las tres primeras jornadas corrieron en `Neoverse-N2` y la del 20 dic. pasó a `Neoverse-V3` (con `SVE2`, imagen `20261213.212.1`), manteniendo un CV del bucle acotado (`0,05 %–0,17 %` frente a `1,01 %–18,28 %` en x86).
