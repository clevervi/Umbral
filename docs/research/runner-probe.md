# Sonda de entorno del runner

Issue: [#11](https://github.com/clevervi/Umbral/issues/11) (R01, M0). Estado: **herramienta lista, datos pendientes**.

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

| Fecha (UTC) | Run | Runner / imagen | CPU | vCPU | AVX2 / AVX-512 | RAM total | Disco libre `/` | CV bucle |
|---|---|---|---|---|---|---|---|---|
| — | pendiente | — | — | — | — | — | — | — |

## Conclusiones

Pendientes hasta reunir las 5 ejecuciones.
