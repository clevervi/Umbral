# Política de seguridad

## Reportar una vulnerabilidad

No abras un Issue público. Usa **Security → Report a vulnerability** (Private vulnerability reporting) en este repositorio. Responderemos en cuanto sea posible; este es un proyecto de investigación sin SLA.

## Alcance

UMBRAL es software de investigación. **No** proporciona criptografía apta para producción: las utilidades aritméticas y de curvas elípticas no son de tiempo constante y existen solo como oráculos de verificación.

## Principios de seguridad de la automatización

Detalle y justificación en [UMBRAL-0005](docs/decisions/UMBRAL-0005-github-actions-y-permisos.md), [UMBRAL-0012](docs/decisions/UMBRAL-0012-hardware-fisico-como-objetivo.md), [ARCHITECTURE §7](docs/architecture/ARCHITECTURE.md#7-automatización-github-actions-y-permisos) y el [modelo de amenazas de la automatización](docs/architecture/threat-model.md).

1. **Una única credencial personal, aislada.** Todo funciona con `GITHUB_TOKEN` salvo el workflow manual `qpu.yml`, que usa la API key de IBM Quantum (`IBM_QUANTUM_API_KEY`) y el CRN de la instancia (`IBM_QUANTUM_INSTANCE`) como secretos del Environment protegido `ibm-quantum-open` (solo rama `main`, revisor obligatorio). Nunca se escriben en código, configuración, logs, resultados ni artefactos; el código los enmascara en `repr` y mensajes de error y registra el CRN solo como huella SHA-256 truncada. No se requieren PAT.
2. **Permisos mínimos.** `permissions: {}` o `contents: read` a nivel de workflow; escrituras solo en el job que las necesita.
3. **Código no confiable.** Los PRs externos se ejecutan con el evento `pull_request` (token de solo lectura, sin secretos). **Prohibido `pull_request_target`** y `workflow_run` que ejecute código de PRs.
4. **Inyección.** Las entradas (`inputs`, títulos, ramas) nunca se interpolan con `${{ }}` dentro de `run:`; se pasan por variables de entorno.
5. **Cadena de suministro.** Actions de terceros fijadas por SHA de commit completo y actualizadas por Dependabot; `persist-credentials: false` en checkout; auditoría con zizmor y actionlint en cada PR.
6. **Optimizador acotado.** Solo puede proponer cambios en archivos allowlisted de configuración; un diff fuera de la allowlist aborta el workflow ([UMBRAL-0007](docs/decisions/UMBRAL-0007-autoevolucion-controlada.md)).
7. **Sin auto-merge** ni auto-aprobación de ningún PR.
8. **Barrera económica de QPU.** Solo instancias IBM Quantum Open Plan (`plan` `open`, `pricing_type` `free`, región `us-east`); cualquier otra instancia, la selección automática de instancia o la cuota agotada abortan antes de enviar un trabajo. Sin ejecuciones programadas de QPU ni autotune físico.

Si una credencial de IBM Quantum se filtra, revócala en IBM Cloud (API keys), crea una nueva y actualiza el secreto del Environment ([activación de la QPU](docs/operations/qpu-activation.md)).
