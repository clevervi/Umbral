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

En cada PR, `ci.yml` ejecuta los jobs `lint`, `types`, `test` (Python 3.12 y 3.14; cobertura de ramas en 3.14), `hardware-sdk` y `workflow-audit` (actionlint, zizmor y enlaces), todos con permisos de solo lectura. Para ver la cobertura en local: `uv run coverage run -m pytest && uv run coverage report`.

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

Ajustes que no pueden versionarse en archivos y que aplica el propietario ([#20](https://github.com/clevervi/Umbral/issues/20)). Protección de `main` y seguridad verificadas por la API el 2026-12-10; los ajustes de Actions los confirmó el propietario.

### Protección de `main` (regla clásica de rama)

| Ajuste | Valor |
|---|---|
| PR obligatorio | Sí, con 0 aprobaciones (proyecto de un solo mantenedor; la revisión humana es el propio merge) |
| Checks requeridos | `Lint (Ruff)`, `Tipos (Pyright)`, `Tests / Python 3.12`, `Tests / Python 3.14`, `Auditoría de workflows y enlaces` |
| Rama al día antes de fusionar | Sí |
| Sin excepciones para administradores | Sí: un push directo a `main` se rechaza también para el propietario |
| Force push / borrado de `main` | Prohibidos |
| Historial lineal | No requerido (los PR se fusionan con squash) |

Si se renombra un job de `ci.yml`, hay que actualizar la lista de checks requeridos en el mismo cambio; si no, los PR quedan bloqueados esperando un check que ya no existe.

### Actions

- *Settings → Actions → General → Workflow permissions*: **Read repository contents**. Los workflows piden permisos de escritura solo por job y de forma explícita (UMBRAL-0005).
- Aprobación requerida para workflows de forks de colaboradores nuevos.
- **"Allow GitHub Actions to create and approve pull requests": desactivado.** Se activará solo la parte de *crear* PR cuando se implemente [#57](https://github.com/clevervi/Umbral/issues/57) (`autotune.yml`), nunca la de aprobar; los PR del optimizador se fusionan siempre a mano (UMBRAL-0007).
- Auto-merge del repositorio: desactivado.

### Seguridad

- Dependabot alerts y Dependabot security updates: activados.
- Private vulnerability reporting: activado (ver [SECURITY.md](SECURITY.md)).
- Secret scanning y push protection: activados.
