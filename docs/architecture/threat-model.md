# Modelo de amenazas y revisión de seguridad de la automatización

Estado: **vigente** ([#64](https://github.com/clevervi/Umbral/issues/64)).
Fuente normativa de principios y decisiones: [SECURITY.md](../../SECURITY.md), [UMBRAL-0005](../decisions/UMBRAL-0005-github-actions-y-permisos.md), [UMBRAL-0007](../decisions/UMBRAL-0007-autoevolucion-controlada.md), [UMBRAL-0012](../decisions/UMBRAL-0012-hardware-fisico-como-objetivo.md), [UMBRAL-0014](../decisions/UMBRAL-0014-espacio-de-busqueda-y-objetivos.md) y [ARCHITECTURE §7](ARCHITECTURE.md#7-automatización-github-actions-y-permisos).

Este documento modela las amenazas sobre la automatización en GitHub Actions (`.github/workflows/*.yml`), justifica cada permiso de escritura o acceso a secretos, registra los controles técnicos verificados en el repositorio y establece la lista de comprobación obligatoria para cualquier cambio futuro.

---

## 1. Alcance, activos y fronteras de confianza

### Activos protegidos
- **Integridad de `main` y del historial de releases:** código en `src/`, workflows en `.github/workflows/`, `pyproject.toml`, `uv.lock` y registros científicos publicados (`docs/research/hardware-runs/`, `docs/research/noise-predictions/`).
- **Credenciales y barrera económica de QPU:** `IBM_QUANTUM_API_KEY` e `IBM_QUANTUM_INSTANCE`, restringidos al Environment protegido `ibm-quantum-open` (solo `qpu.yml` en `main`, Open Plan gratuito).
- **Integridad del ecosistema del repositorio:** Issues, Pull Requests, GitHub Pages, alertas SARIF en Code Scanning y caché de dependencias de `uv`.

### Fronteras de confianza

```mermaid
flowchart LR
    EXT[PRs de forks / contribuidores externos<br/>no confiable] -->|pull_request<br/>GITHUB_TOKEN RO, sin secretos| CI[ci.yml · security.yml · probe.yml · cudaq-eval.yml]
    MNT[Mantenedores en main<br/>confiable con revisión] -->|workflow_dispatch / schedule| AUTO[Workflows de operación y escritura acotada]
    MNT -->|workflow_dispatch + Environment approval| QPU[qpu.yml<br/>ibm-quantum-open]
    AUTO -->|artefacto no confiable entre jobs| PUB[Job publish / deploy / report-regression<br/>re-validación antes de escribir]
    THIRD[Actions de terceros y PyPI<br/>dependencias externas] -->|SHA 40 hex + uv.lock| CI & AUTO
```

Regla invariante: **ningún workflow ejecuta código no confiable (PRs externos, ramas arbitrarias o artefactos sin re-validar) dentro de un job con permisos de escritura o secretos.**

---

## 2. Inventario de workflows, permisos de escritura y justificación

Todos los workflows declaran `permissions: {}` a nivel superior y otorgan permisos únicamente a nivel de job. Ninguno usa `pull_request_target`, `workflow_run` ni `write-all`.

### 2.1 Workflows con permisos de escritura o secretos

| Workflow | Disparadores | Job con escritura / secreto | Permisos del job | Justificación | Mitigaciones clave |
|---|---|---|---|---|---|
| `security.yml` | `pull_request`, `push` (`main`), `schedule`, `workflow_dispatch` | `codeql` | `contents: read`, `actions: read`, `security-events: write` | Subir resultados SARIF de CodeQL (`python`, `actions`) a GitHub Code Scanning. | `build-mode: none` (no ejecuta código del PR al analizar); `persist-credentials: false`; `dependency-review`, `pip-audit` y `workflow-audit` quedan en `contents: read`; sin secretos personales. |
| `nightly.yml` | `schedule`, `workflow_dispatch` | `report-regression` (vía `report-regression.yml`) | `contents: read`, `issues: write` | Abrir o actualizar un único Issue deduplicado ante fallos del nightly en `main`. | Solo se invoca con `failure() && (github.ref == 'refs/heads/main' \|\| inputs.simulate_failure == true)`; nunca se dispara en `pull_request`; el job `nightly` que ejecuta código del repo es solo `contents: read`. |
| `report-regression.yml` | `workflow_call` (reutilizable) | `report-regression` | `contents: read`, `issues: write` | Crear/comentar Issues de regresión con `GITHUB_TOKEN`. | Recibe entradas tipadas solo vía `env:`; deduplica por huella SHA-256 (`umbral.automation.issues`) para impedir spam de Issues; neutraliza cualquier `@mención`; `persist-credentials: false`; `enable-cache: false`. |
| `autotune.yml` | `schedule`, `workflow_dispatch` | `publish` | `contents: write`, `pull-requests: write` | Crear rama y PR de propuesta con configuración optimizada, sin auto-merge. | Separación estricta de privilegios: `search` corre solo con `contents: read` (solo simuladores, sin secretos QPU). `publish` ejecuta `scripts/autotune_proposal.py verify-diff` **antes** de `git apply` o `gh pr create`, abortando ante cualquier ruta fuera de la allowlist de [UMBRAL-0014](../decisions/UMBRAL-0014-espacio-de-busqueda-y-objetivos.md), binarios, symlinks o modos ejecutables. Usa `GITHUB_TOKEN` (no dispara CI ni auto-merge ni auto-aprobación). |
| `report.yml` | `schedule`, `workflow_dispatch` | `deploy` | `pages: write`, `id-token: write` | Publicar el dashboard estático en GitHub Pages vía OIDC. | Separado del job `build` (`contents: read`); restringido a `github.ref == 'refs/heads/main'` y al Environment `github-pages`; el sitio es HTML+CSS estático sin JS, verificado con `check_site_links` y tope `< 50 MiB`. |
| `release.yml` | `push` (tag `v*`), `workflow_dispatch` | `publish` | `contents: write` | Crear GitHub Release y adjuntar wheel, sdist, SBOM CycloneDX y `SHA256SUMS.txt`. | Separación de privilegios: `build-and-verify` (`contents: read`) valida SemVer, `uv.lock`, instala el wheel en venv limpio y pasa `test_conformance.py`; `publish` solo corre en tags `v*`, re-verifica `sha256sum -c` antes de `gh release create --verify-tag` y usa `GITHUB_TOKEN` (sin tokens de PyPI). |
| `qpu.yml` | `workflow_dispatch` | `qpu` | `contents: read` + Environment `ibm-quantum-open` (`IBM_QUANTUM_API_KEY`, `IBM_QUANTUM_INSTANCE`) | Enviar y recoger jobs en IBM Quantum Open Plan. | Nunca escribe en el repositorio ni abre PRs; solo manual en `main` con revisor obligatorio en el Environment; lista cerrada de experimentos, shots acotados y confirmación literal; barrera económica sin fallback (`plan == open`, `pricing_type == free`, región `us-east`); secretos pasados solo a los pasos que los consumen y nunca escritos en logs/artefactos; `concurrency` sin cancelación para no perder IDs de jobs. |

### 2.2 Workflows estrictamente de solo lectura (`contents: read`)

| Workflow | Disparadores | Controles relevantes |
|---|---|---|
| `ci.yml` | `pull_request`, `push` (`main`), `workflow_dispatch` | Todos los jobs (`lint`, `types`, `test`, `hardware-sdk`, `workflow-audit`) en `contents: read`; caché de `uv` guardada únicamente en `push` a `main` (`save-cache: ${{ github.event_name == 'push' }}`); `uv lock --check` y `uv run --locked`; sin secretos. |
| `probe.yml` | `pull_request` (rutas de sonda), `workflow_dispatch` | `contents: read`, `persist-credentials: false`, `timeout-minutes: 10`, solo stdlib, artefacto con `retention-days: 14`. |
| `install-matrix.yml` | `workflow_dispatch` | `contents: read`, `enable-cache: false`, `persist-credentials: false`, artefactos con `retention-days: 14`. |
| `conformance.yml` | `workflow_dispatch` | `contents: read`, `enable-cache: false`, `persist-credentials: false`, `timeout-minutes: 30`. |
| `research.yml` | `workflow_dispatch` | `contents: read`, entradas por `env:` y validadas contra allowlist de experimentos/motores, `enable-cache: false`, artefactos `<= 25 MiB` y 14 días. |
| `benchmark.yml` | `workflow_dispatch` | `contents: read`, checkout aislado de `base` y `head` con `persist-credentials: false`, `enable-cache: false`, artefactos `<= 25 MiB` y 14 días. |
| `pqc-eval.yml` | `pull_request` (rutas de evaluación PQC), `workflow_dispatch` | `contents: read`, `enable-cache: false`, `persist-credentials: false`, entornos aislados con `uv`, artefactos con `retention-days: 14`. |
| `qec-eval.yml` | `pull_request` (rutas QEC), `workflow_dispatch` | `contents: read`, `enable-cache: false`, `persist-credentials: false`, extra `qec` aislado, artefactos con `retention-days: 14`. |
| `runner-noise.yml` | `workflow_dispatch` | `contents: read`, `enable-cache: false`, `persist-credentials: false`, entradas por `env:`, `mode=smoke` fuerza `1` job, `ubuntu-latest` únicamente, artefactos `<= 25 MiB` y 14 días. |
| `engine-limits.yml` | `workflow_dispatch` | `contents: read`, `enable-cache: false`, `persist-credentials: false`, entradas por `env:`, `mode=smoke` fuerza `1` job, `ubuntu-latest` únicamente, cada prueba en un subproceso vigilado (90 s y 1 GiB libre), artefactos `<= 25 MiB` y 14 días. |
| `cudaq-eval.yml` | `pull_request` (rutas de la evaluación de CUDA-Q; solo el job `validate`), `workflow_dispatch` (campaña completa) | `contents: read`, `enable-cache: false`, `persist-credentials: false`, `ubuntu-latest` únicamente, `cudaq==0.17.0` con versión fija fuera de `uv.lock` (no es dependencia de UMBRAL, [#36](https://github.com/clevervi/Umbral/issues/36)), cada prueba de techo en un subproceso vigilado (90 s y 1 GiB libre), resultados como anotaciones y artefactos con `retention-days: 14`. |

---

## 3. Matriz de amenazas y mitigaciones

| ID | Amenaza | Vector de ataque | Controles implantados | Verificación |
|---|---|---|---|---|
| **T1** | **Ejecución de código de forks con permisos de escritura o secretos** | Un PR externo modifica scripts, tests o código importado por un workflow privilegiado (`pull_request_target` o `workflow_run`). | Prohibición absoluta de `pull_request_target` y `workflow_run`. Los únicos workflows con trigger `pull_request` son `ci.yml`, `security.yml`, `probe.yml`, `pqc-eval.yml`, `qec-eval.yml` y `cudaq-eval.yml`, todos con token de solo lectura para forks, sin secretos y con `codeql` en `build-mode: none`. | `tests/unit/test_threat_model.py`, `zizmor --persona=pedantic`, `actionlint`, CodeQL `actions`. |
| **T2** | **Inyección de comandos en shell por inputs, títulos, ramas o cuerpos** | Interpolación directa de `${{ github.event.* }}` o `${{ inputs.* }}` dentro de `run:` permitiendo ejecutar comandos arbitrarios o manipular menciones/markdown. | Cero expresiones `${{ ... }}` dentro de bloques `run:` en todos los workflows: toda entrada se transfiere exclusivamente vía `env:` y se entrecomilla en bash o se valida en Python (`choice`, enteros acotados, regex de refs). `umbral.automation.issues` neutraliza `@menciones`. | `tests/unit/test_threat_model.py` (escaneo AST/línea de `run:`), `zizmor` (`template-injection`), `actionlint`. |
| **T3** | **Envenenamiento de caché (`cache poisoning`)** | Un PR de fork o rama no confiable escribe artefactos maliciosos en la caché compartida de `uv` que luego consume un job en `main`. | Solo `ci.yml` activa `enable-cache: true`, y restringe la escritura con `save-cache: ${{ github.event_name == 'push' }}` (solo `push` a `main`). Los demás workflows que instalan `uv` fijan `enable-cache: false`. Además, `uv sync --locked` exige coincidencia exacta con los hashes de `uv.lock`. | `tests/unit/test_threat_model.py`, `zizmor` (`cache-poisoning`). |
| **T4** | **Compromiso de cadena de suministro en Actions de terceros y dependencias Python** | Re-etiquetado malicioso de una tag mutable (`@v4`), robo de token persistido en `.git/config`, o paquete comprometido en PyPI. | 100 % de las Actions externas fijadas a SHA de commit completo (40 hex) y actualizadas mediante PRs de Dependabot; `persist-credentials: false` en todos los `actions/checkout` (en `autotune.yml` el push usa un `extraheader` efímero solo en el paso final); `pip-audit --strict` + `dependency-review` (`moderate`+) + `uv.lock` congelado. | `tests/unit/test_threat_model.py`, `zizmor` (`unpinned-uses`, `artipacked`), `security.yml`. |
| **T5** | **Artefactos manipulados entre jobs o agotamiento de almacenamiento** | Un job de cómputo manipula `proposal.diff` (rutas fuera de allowlist, `..`, symlinks, ficheros binarios, modos ejecutables) o sube artefactos desmesurados que luego consume un job con privilegios. | En `autotune.yml`, `publish` trata el artefacto descargado como **no confiable**: valida `proposal.diff` con `scripts/autotune_proposal.py verify-diff` (re-chequeando cabeceras `diff --git`/`---`/`+++`, prohibiendo `..`, rutas absolutas, `/dev/null` sospechosos, `GIT binary patch`, `new file mode 100755` o `120000` y exigiendo coincidencia con `ALLOWLISTED_PATHS`) **antes** de `git apply`. Todos los artefactos tienen `retention-days` explícito (14 o 30 días) y cotas de tamaño (`<= 25 MiB` en ejecución, `< 50 MiB` en Pages). | `tests/unit/test_autotune.py`, ejecución real en `main` con `simulate_disallowed_diff=true` ([#57](https://github.com/clevervi/Umbral/issues/57)). |
| **T6** | **Escalada de privilegios del optimizador o fusión autónoma** | El optimizador intenta modificar `.github/workflows/`, `pyproject.toml`, `uv.lock`, `src/*.py`, aprobar su propio PR o disparar ejecución en QPU física. | Separación de jobs en `autotune.yml` (`search` RO vs `publish` RW); espacio declarativo acotado a archivos TOML allowlisted ([UMBRAL-0014](../decisions/UMBRAL-0014-espacio-de-busqueda-y-objetivos.md)); puerta dura de corrección (`verdict.status == "pass"`); `GITHUB_TOKEN` impide disparar workflows o auto-aprobar PRs; nunca habilita auto-merge; `autotune.yml` no tiene acceso al Environment `ibm-quantum-open` ni a secretos de QPU. | `tests/unit/test_optimization_space.py`, `tests/unit/test_autotune.py`, `tests/unit/test_threat_model.py`. |
| **T7** | **Exfiltración de credenciales QPU o consumo accidental de cuota / facturación** | Acceso a `IBM_QUANTUM_API_KEY` desde PRs, logs, artefactos o envío no autorizado a instancias de pago o con cron. | `qpu.yml` es exclusivamente `workflow_dispatch`, protegido por el Environment `ibm-quantum-open` (solo `main`, revisor humano), sin cron y sin permisos de escritura en el repo. Enmascarado de secretos en `repr`/errores, huella SHA-256 truncada del CRN y barrera económica obligatoria antes de enviar (`umbral.hardware.limits`). | `tests/hardware/`, `tests/unit/test_threat_model.py`. |

### Excepciones documentadas de auditoría estática
- `./.github/workflows/report-regression.yml # zizmor: ignore[self-repository]` en `nightly.yml`: `actionlint 1.7.12` rechaza la sintaxis `$/` mientras que `zizmor 1.33.1` emite un hallazgo informativo/bajo (`self-repository`) sobre `./`. El workflow reutilizable reside en el mismo repositorio y mismo commit en `main`, sin cruce de confianza ni exposición de secretos.

---

## 4. Lista de comprobación de seguridad para cambios en automatización

Todo PR que cree o modifique un archivo en `.github/workflows/` o en `src/umbral/automation/` debe verificar:

- [ ] `permissions: {}` en el nivel superior y permisos mínimos declarados por job; cualquier permiso `: write` añadido queda justificado en §2.1 de este documento y en `tests/unit/test_threat_model.py`.
- [ ] Sin `pull_request_target`, sin `workflow_run` que ejecute código de PR y sin `write-all`.
- [ ] Todas las Actions externas fijadas por SHA de commit completo de 40 caracteres hexadecimales (sin tags flotantes).
- [ ] `persist-credentials: false` en cada paso `actions/checkout`.
- [ ] Cero interpolaciones `${{ ... }}` dentro de `run:` (solo variables en `env:`).
- [ ] `timeout-minutes` explícito en cada job y `concurrency` declarada en el workflow.
- [ ] `enable-cache: false` en todo workflow salvo `ci.yml` (donde `save-cache` está restringido a `push` en `main`).
- [ ] `retention-days` y cotas de tamaño explícitas en todos los artefactos subidos.
- [ ] Todo artefacto que cruza de un job no privilegiado a un job con escritura se re-valida en el job destino antes de escribir o aplicar cambios.
- [ ] Ningún workflow nuevo accede a `secrets.*` salvo revisión explícita del Environment protegido.
- [ ] `actionlint`, `zizmor --offline --persona=pedantic --min-severity=low .github`, CodeQL (`actions` y `python`) y `tests/unit/test_threat_model.py` en verde.

---

## 5. Registro de revisión manual

- **Fecha de revisión:** 2026-12-14.
- **Alcance auditado:** los 12 workflows presentes en `.github/workflows/` (`autotune.yml`, `benchmark.yml`, `ci.yml`, `conformance.yml`, `install-matrix.yml`, `nightly.yml`, `probe.yml`, `qpu.yml`, `report-regression.yml`, `report.yml`, `research.yml`, `security.yml`); `pqc-eval.yml` (solo lectura) se añadió el 2026-12-15 en #16 `qec-eval.yml` (solo lectura) el 2026-12-20 en #42 y `cudaq-eval.yml` (solo lectura) el 2026-12-26 en #36; todos los cubre `tests/unit/test_threat_model.py`, junto con `src/umbral/automation/issues.py`, `src/umbral/automation/proposals.py` y `src/umbral/optimization/space.py`.
- **Hallazgos críticos/altos/medios:** 0.
- **Hallazgos bajos detectados por `zizmor --persona=pedantic` y remediados en #64:** 5 avisos `undocumented-permissions` (`autotune.yml`, `nightly.yml`, `report-regression.yml`, `report.yml`, `security.yml`) corregidos con justificación en línea junto a cada permiso elevado.
- **Endurecimiento aplicado en esta revisión (#64):**
  - Activación de `zizmor` en modo estricto (`--persona=pedantic --min-severity=low`) en `ci.yml` y `security.yml`.
  - Incorporación de `tests/unit/test_threat_model.py` como guardián automático de las invariantes del modelo de amenazas sobre todos los workflows.
  - Sincronización de [ARCHITECTURE §7](ARCHITECTURE.md#7-automatización-github-actions-y-permisos) (añadido `conformance.yml` y enlace a este documento) y [SECURITY.md](../../SECURITY.md).

---

## 6. Referencias

- GitHub Docs — *Security hardening for GitHub Actions* — https://docs.github.com/en/actions/security-for-github-actions/security-guides/security-hardening-for-github-actions (consultada inicialmente el 2026-12-10; revisada el 2026-12-14).
- `zizmor` — *Static analysis for GitHub Actions* — https://docs.zizmor.sh/ (versión fijada `1.33.1`, modo `--offline --persona=pedantic --min-severity=low`).
- `actionlint` — *Static checker for GitHub Actions workflow files* (versión fijada `actionlint-py==1.7.12.25`).
