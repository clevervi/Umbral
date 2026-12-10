# Política de seguridad

## Reportar una vulnerabilidad

No abras un Issue público. Usa **Security → Report a vulnerability** (Private vulnerability reporting) en este repositorio. Responderemos en cuanto sea posible; este es un proyecto de investigación sin SLA.

## Alcance

UMBRAL es software de investigación. **No** proporciona criptografía apta para producción: las utilidades aritméticas y de curvas elípticas no son de tiempo constante y existen solo como oráculos de verificación.

## Principios de seguridad de la automatización

Detalle y justificación en [UMBRAL-0005](docs/decisions/UMBRAL-0005-github-actions-y-permisos.md) y [ARCHITECTURE §7](docs/architecture/ARCHITECTURE.md#7-automatización-github-actions-y-permisos).

1. **Sin credenciales personales.** Solo `GITHUB_TOKEN`; no se requieren PAT, API keys ni secretos.
2. **Permisos mínimos.** `permissions: {}` o `contents: read` a nivel de workflow; escrituras solo en el job que las necesita.
3. **Código no confiable.** Los PRs externos se ejecutan con el evento `pull_request` (token de solo lectura, sin secretos). **Prohibido `pull_request_target`** y `workflow_run` que ejecute código de PRs.
4. **Inyección.** Las entradas (`inputs`, títulos, ramas) nunca se interpolan con `${{ }}` dentro de `run:`; se pasan por variables de entorno.
5. **Cadena de suministro.** Actions de terceros fijadas por SHA de commit completo y actualizadas por Dependabot; `persist-credentials: false` en checkout; auditoría con zizmor y actionlint en cada PR.
6. **Optimizador acotado.** Solo puede proponer cambios en archivos allowlisted de configuración; un diff fuera de la allowlist aborta el workflow ([UMBRAL-0007](docs/decisions/UMBRAL-0007-autoevolucion-controlada.md)).
7. **Sin auto-merge** ni auto-aprobación de ningún PR.
