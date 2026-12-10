# UMBRAL-0005 — GitHub Actions como única infraestructura y modelo de permisos

- Estado: Aceptada (enmendada parcialmente por [UMBRAL-0012](UMBRAL-0012-hardware-fisico-como-objetivo.md): una credencial de IBM Quantum en un Environment protegido, solo para `qpu.yml`)
- Fecha: 2026-12-10

## Contexto
Requisitos: coste cero, sin PAT ni secretos personales, sin equipos domésticos, seguridad frente a contribuciones externas. Según la documentación consultada el 2026-12-10, el uso de runners estándar en repos públicos es gratuito; los runners con GPU o *larger* son de pago; los eventos creados con `GITHUB_TOKEN` no disparan workflows salvo `workflow_dispatch`/`repository_dispatch`.

## Alternativas consideradas
1. Runners autoalojados: infraestructura privada, riesgo de seguridad con PRs públicos y cargo anunciado (pospuesto) por GitHub.
2. Servicios cloud gratuitos con cuotas (notebooks, etc.): requieren cuentas personales y no son automatizables sin credenciales.
3. GitHub Actions con runners estándar y `GITHUB_TOKEN`.

## Decisión
Opción 3, con las reglas de [ARCHITECTURE §7](../architecture/ARCHITECTURE.md#7-automatización-github-actions-y-permisos): permisos explícitos mínimos por job, Actions fijadas por SHA, `persist-credentials: false`, entradas solo por `env`, `concurrency` y `timeout-minutes` obligatorios, prohibido `pull_request_target`, auditoría con zizmor y actionlint, PAT nunca obligatorio.

## Justificación
Es la única opción que cumple todos los requisitos simultáneamente.

## Consecuencias
Recursos limitados (≈4 vCPU/16 GB, sin GPU) y ruidosos: se detectan en ejecución y se compara solo dentro del mismo job. Los PRs del optimizador no disparan CI automáticamente; se compensa con validación integrada y re-ejecución manual. El repositorio debe seguir siendo público.
