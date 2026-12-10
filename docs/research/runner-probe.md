# Sonda de entorno del runner

Issue: [#11](https://github.com/clevervi/Umbral/issues/11) (R01, M0). Estado: **herramienta lista, datos pendientes**.

## Objetivo

Sustituir las cifras nominales de GitHub (4 vCPU, 16 GB RAM, 14 GB SSD en `ubuntu-latest` para repos públicos, ver [matriz tecnológica](TECHNOLOGY_MATRIX.md)) por mediciones reales de cada ejecución, y estimar cuánto varían entre runs y días.

## Cómo se mide

- Script: [`scripts/probe_runner.py`](../../scripts/probe_runner.py), solo stdlib y `/proc`, sin instalar el paquete.
- Workflow: [`probe.yml`](../../.github/workflows/probe.yml), manual (`workflow_dispatch`), `permissions: contents: read`, sin cron. Ejecuta en `ubuntu-latest` y, opcionalmente, en `ubuntu-24.04-arm`.
- Salida: un JSON por runner como artefacto `probe-<runner>-<run_id>` (retención 14 días) y un resumen en la página del run.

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

El bloque `timing` es solo un indicador grueso de ruido; la caracterización rigurosa es [#17](https://github.com/clevervi/Umbral/issues/17).

## Resultados

Ninguna cifra se publica aquí sin enlace al run que la produjo. El criterio de aceptación pide al menos 5 ejecuciones en días distintos.

| Fecha (UTC) | Run | Runner / imagen | CPU | vCPU | AVX2 / AVX-512 | RAM total | Disco libre `/` | CV bucle |
|---|---|---|---|---|---|---|---|---|
| — | pendiente | — | — | — | — | — | — | — |

## Conclusiones

Pendientes hasta reunir las 5 ejecuciones.
