# Contribuir a UMBRAL

## Flujo de trabajo

1. **Todo empieza en un Issue** con objetivo, alcance, criterios de aceptación y dependencias (usa las plantillas). Si el trabajo no tiene Issue, crea uno primero.
2. **Una rama por Issue**, con prefijo según el tipo:
   `feat/` · `fix/` · `research/` · `perf/` · `docs/` · `ci/` · `sec/` — por ejemplo `feat/18-bootstrap-paquete`.
3. **Commits con [Conventional Commits](https://www.conventionalcommits.org/es/v1.0.0/)**: `feat(core): añade validador de esquema v1`.
4. **Un cambio coherente por PR**, enlazado con `Closes #N`. Rellena la plantilla: problema, solución, evidencia de pruebas (enlace al run de Actions), benchmark antes/después si aplica, riesgos y documentación afectada.
5. **Revisión humana obligatoria.** Nada se fusiona automáticamente, tampoco los PRs generados por el optimizador.

## Dónde se ejecutan las pruebas

La fuente de verdad es **GitHub Actions**. Ejecutar en local es opcional y nunca sustituye la evidencia de CI. Si quieres reproducir los checks de CI en local (opcional), con `uv` instalado:

```bash
uv sync --locked            # añade --extra qsim|aer|stim|tn para instalar motores
```

Versiones de Python soportadas: 3.12 a 3.14 ([UMBRAL-0010](docs/decisions/UMBRAL-0010-version-de-python-y-extras.md)).

```bash
uv lock --check && uv run ruff check && uv run ruff format --check && uv run pyright && uv run pytest
```

En cada PR, `ci.yml` ejecuta los jobs `lint`, `types`, `test` (Python 3.12 y 3.14) y `workflow-audit` (actionlint, zizmor y enlaces), todos con permisos de solo lectura.

Los experimentos costosos se lanzan con `workflow_dispatch` (ver [ARCHITECTURE §Automatización](docs/architecture/ARCHITECTURE.md#7-automatización-github-actions-y-permisos)).

## Labels

| Grupo | Valores | Uso |
|---|---|---|
| `type:` | `epic`, `research`, `architecture`, `feature`, `test`, `bug`, `docs`, `security` | Exactamente uno por Issue |
| `area:` | `core`, `engines`, `research`, `optimization`, `benchmark`, `automation`, `reporting`, `infra` | Uno (excepcionalmente dos) |
| `priority:` | `p0` (bloqueante) … `p3` (baja) | Uno |
| `status:` | `ready`, `blocked`, `needs-research` | Opcional; `blocked` debe citar el Issue bloqueante |
| — | `good first issue`, `help wanted`, `duplicate`, `invalid`, `wontfix` | Según corresponda |

Las dependencias se registran con la relación nativa **"blocked by"** de GitHub y las tareas cuelgan de su Epic como **sub-issues**.

## Decisiones

Toda decisión arquitectónica relevante se registra como `docs/decisions/UMBRAL-NNNN-titulo.md` (plantilla en [docs/decisions/README.md](docs/decisions/README.md)). Una decisión aceptada no se edita: se sustituye por otra que la marque como *reemplazada*.

## Documentación

Una sola fuente de verdad por tema (ver tabla del README). Antes de crear un documento nuevo, comprueba si el contenido pertenece a uno existente.

## Ética y alcance

Los experimentos criptográficos usan exclusivamente instancias de juguete y datos sintéticos ([UMBRAL-0008](docs/decisions/UMBRAL-0008-alcance-cientifico-y-etica.md)). Se rechazarán contribuciones que operen sobre claves, direcciones o fondos reales de terceros.

## Configuración del repositorio (propietario)

Ajustes que no pueden versionarse en archivos y que el propietario debe aplicar (seguimiento en [#20](https://github.com/clevervi/Umbral/issues/20)):

- Ruleset en `main`: PR obligatorio, checks requeridos, sin force-push.
- *Settings → Actions → General*: permisos de workflow por defecto **Read**; aprobación requerida para workflows de forks de colaboradores nuevos. Habilitar "Allow GitHub Actions to create pull requests" solo cuando se implemente [#57](https://github.com/clevervi/Umbral/issues/57); nunca "approve".
- *Settings → Code security*: Dependabot alerts y security updates, Private vulnerability reporting.
