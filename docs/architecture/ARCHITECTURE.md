# Arquitectura de UMBRAL

Estado: **propuesta aprobable** (planificación). Las secciones marcadas *pendiente de evidencia* dependen de Issues de M0.
Decisiones de soporte: [UMBRAL-0002](../decisions/UMBRAL-0002-monolito-modular.md) (monolito modular), [UMBRAL-0004](../decisions/UMBRAL-0004-motores-como-adaptadores-opcionales.md) (motores opcionales), [UMBRAL-0005](../decisions/UMBRAL-0005-github-actions-y-permisos.md) (Actions y permisos), [UMBRAL-0006](../decisions/UMBRAL-0006-contrato-de-resultados.md) (contrato de resultados), [UMBRAL-0007](../decisions/UMBRAL-0007-autoevolucion-controlada.md) (autoevolución).

## 1. Objetivos y restricciones

| Restricción | Consecuencia arquitectónica |
|---|---|
| Coste cero, sin credenciales personales | Cómputo solo en runners estándar de GitHub; orquestación con `GITHUB_TOKEN` |
| Sin GPU | Motores evaluados en CPU; capacidades detectadas en tiempo de ejecución |
| Recursos del runner no garantizados | Nada asume 4 vCPU/16 GB: el Core mide el entorno y los motores comprueban memoria antes de ejecutar |
| Reproducibilidad | Semillas jerárquicas, captura de entorno, esquema de resultados versionado |
| Evolución controlada | El optimizador produce *propuestas* (PR) sobre configuración allowlisted |
| Fácil de operar | Un paquete Python, un repositorio, sin servicios ni bases de datos |

## 2. Componentes

```mermaid
flowchart TB
    subgraph CLI["CLI umbral (run · bench · tune · report)"]
    end
    subgraph Core["core — sin dependencias de motores"]
        contracts[contracts<br/>Experiment · EngineAdapter · Capability · Result]
        registry[registry + config TOML]
        lifecycle[lifecycle]
        seeding[seeding]
        env[environment capture]
        validation[validation JSON Schema]
    end
    subgraph Engines["engines — adaptadores opcionales"]
        ir[IR de circuitos]
        ref[reference NumPy]
        qsim[qsim/Cirq]
        aer[Qiskit Aer]
        stim[Stim]
        tn[quimb + cotengra]
        cudaq[CUDA-Q CPU*]
        select[selection]
    end
    subgraph Research["research — experimentos"]
        arith[arithmetic] --> shor[shor / QPE]
        arith --> ecdlp[ecdlp_toy]
        grover[grover]
        qec[qec]
        tnexp[tensor_networks]
        res[resources]
    end
    Bench[benchmarking<br/>medición · comparación A/B · historial]
    Opt[optimization<br/>space · random · bayes · evolutionary · knowledge]
    Auto[automation<br/>propuestas de PR · Issues de regresión]
    Rep[reporting<br/>MD · CSV · JSON · SVG · dashboard]

    CLI --> Core
    CLI --> Bench & Opt & Rep
    Research --> contracts
    Research --> ir
    Engines --> contracts
    Bench --> Core
    Bench --> Engines
    Opt --> Bench
    Auto --> Opt & Bench & Rep
    Rep --> validation
```
\* CUDA-Q solo si [#36](https://github.com/clevervi/Umbral/issues/36) demuestra que aporta valor en CPU.

### Responsabilidades y reglas de dependencia

| Paquete | Responsabilidad | Puede importar |
|---|---|---|
| `umbral.core` | Contratos, registro, configuración, semillas, entorno, validación, ciclo de vida | stdlib, `jsonschema`, `psutil` |
| `umbral.engines` | IR ([UMBRAL-0011](../decisions/UMBRAL-0011-ir-de-circuitos.md)), OpenQASM, adaptadores, detección de capacidades, selección de backend | `core`, NumPy; cada motor solo dentro de su adaptador y con import perezoso |
| `umbral.research` | Definición de experimentos y su validación matemática | `core`, `engines.ir` (nunca un motor concreto) |
| `umbral.benchmarking` | Medición, estadística, comparación, historial | `core`, `engines` (vía registro) |
| `umbral.optimization` | Espacios de búsqueda, buscadores, base de conocimiento | `core`, `benchmarking` |
| `umbral.automation` | Generar diffs allowlisted, cuerpos de PR/Issue | todos menos `reporting` interno |
| `umbral.reporting` | Informes y gráficos a partir de resultados validados | `core` |

Un test de arquitectura ([`tests/architecture`](../../tests/architecture/test_core_imports.py), [#23](https://github.com/clevervi/Umbral/issues/23)) falla si `umbral.core` importa algo fuera de la stdlib, `jsonschema` y `psutil`, también en imports perezosos.

## 3. Contratos

La fuente de verdad es [`src/umbral/core/contracts.py`](../../src/umbral/core/contracts.py) ([#23](https://github.com/clevervi/Umbral/issues/23)); aquí solo se resume.

| Contrato | Tipo | Papel |
|---|---|---|
| `EngineAdapter` | `Protocol` | `name`, `available()`, `capabilities(env)`, `estimate(circuit, opts)`, `run(circuit, opts, seed)` |
| `Experiment` | `Protocol` | `id` versionado, `question`, `parameters_schema()`, `build(params)`, `validate(params, output)` |
| `Capability` | dataclass congelada | métodos, precisiones, `clifford_only`, `supports_noise`, `max_qubits_hint` |
| `EngineOptions`, `ResourceEstimate`, `EngineOutput`, `EngineInfo` | dataclasses congeladas | entrada y salida de un motor |
| `Verdict` | dataclass congelada | corrección matemática: `pass` / `fail` / `inconclusive` |
| `SeedTree`, `Result` | dataclasses congeladas | resultado serializable (UMBRAL-0006) |

Invariantes que todo adaptador y experimento debe respetar:

- **Inmutabilidad:** los valores son dataclasses congeladas y sus mapas se copian a `MappingProxyType`.
- **Orden de bits big-endian:** en `EngineOutput` el carácter 0 de cada cadena es el qubit 0. Cada adaptador convierte desde el orden de su motor (Qiskit y CUDA-Q son little-endian).
- **Probabilidades normalizadas** con tolerancia 1e-6 (float32, la menor precisión admitida); cuentas no negativas.
- **Validación en el constructor:** un valor inválido lanza `ValueError`, nunca llega a un `Result`.
- `Result` se serializa a [`result.v1.schema.json`](../../src/umbral/core/schemas/result.v1.schema.json) (JSON Schema 2020-12) con `umbral.core.validation` ([#24](https://github.com/clevervi/Umbral/issues/24)): todo resultado persistido se valida antes de escribirse, el JSON es canónico (claves ordenadas) y rechaza `NaN` e infinitos. Las invariantes entre campos que el esquema no expresa se comprueban al construir `Result`.
- `Result` guarda métricas **por repetición** y un resumen; hay una semilla por repetición; solo un resultado `theoretical` puede omitir el motor.

Cambios respecto al borrador inicial: `Capability` es una dataclass congelada en lugar de `TypedDict`; `Result` separa métricas por repetición (`metrics`) y `summary`, y `repetitions` se deriva de ellas. La IR concreta está en `umbral.engines.ir` ([UMBRAL-0011](../decisions/UMBRAL-0011-ir-de-circuitos.md)); el árbol de semillas ([#25](https://github.com/clevervi/Umbral/issues/25)) y el entorno ([#26](https://github.com/clevervi/Umbral/issues/26)) se refinan sin cambiar estas firmas.

### Adaptadores y registro de motores

[`umbral.engines.base`](../../src/umbral/engines/base.py) ([#30](https://github.com/clevervi/Umbral/issues/30)) implementa `EngineAdapter` con el flujo común: `BaseAdapter.run` comprueba disponibilidad, método, precisión y memoria (`estimate`, con un presupuesto del 80 % de la memoria disponible o un límite explícito) **antes** de llamar a `_execute`. Los fallos son subclases de `EngineError` (`EngineUnavailableError`, `UnsupportedCircuitError`, `CapacityExceededError`) con el nombre del motor en el mensaje. `EngineRegistry` guarda cada adaptador como `"modulo:Clase"` más los módulos que requiere, y comprueba la disponibilidad con `importlib.util.find_spec` sin importar nada: un extra que falta se reporta como no disponible.

Adaptadores registrados en `default_registry()`:

| Motor | Módulo | Extra | Métodos | Precisión | Parámetros optimizables |
|---|---|---|---|---|---|
| `reference` | [`umbral.engines.reference`](../../src/umbral/engines/reference.py) | — | statevector | complex64, complex128 | — |
| `aer` | [`umbral.engines.aer`](../../src/umbral/engines/aer.py) ([#33](https://github.com/clevervi/Umbral/issues/33)) | `aer` | statevector, mps, stabilizer (solo Clifford: si no, `UnsupportedCircuitError`) | complex64, complex128 | — |
| `qsim` | [`umbral.engines.qsim`](../../src/umbral/engines/qsim.py) ([#32](https://github.com/clevervi/Umbral/issues/32)) | `qsim` | statevector | complex64 | `cpu_threads`, `max_fused_gate_size` (`TUNABLE_PARAMETERS`) |

Los motores statevector comparten [`umbral.engines.statevector`](../../src/umbral/engines/statevector.py): solo calculan amplitudes, y ese módulo resuelve resets iniciales, medidas terminales, la proyección sobre bits clásicos y el muestreo con la semilla.

El motor de referencia [`umbral.engines.reference`](../../src/umbral/engines/reference.py) es un statevector NumPy (complex64 o complex128) sin extras, pensado como oráculo de corrección hasta ~20 qubits (límite duro 24). Admite resets iniciales y medidas terminales; sin medidas devuelve cadenas sobre los qubits y con medidas sobre los bits clásicos.

## 4. Flujo de datos de una ejecución

```mermaid
sequenceDiagram
    participant U as CLI / workflow
    participant R as core.registry
    participant L as core.lifecycle
    participant S as engines.selection
    participant E as EngineAdapter
    participant B as benchmarking
    participant V as core.validation
    U->>R: experimento + parámetros + semilla raíz
    R->>L: declared → validated (parámetros contra schema)
    L->>S: circuito IR + entorno detectado
    S-->>L: motor, método, razón de selección
    loop repeticiones (semillas derivadas)
        L->>B: medir(run)
        B->>E: run(circuit, opts, seed)
        E-->>B: salida normalizada
    end
    B->>L: métricas + resumen estadístico
    L->>L: Experiment.validate → veredicto de corrección
    L->>V: Result
    V-->>U: JSON validado (o fallo explícito)
```

## 5. Bucle de autooptimización

```mermaid
flowchart LR
    A[Espacio de búsqueda allowlisted] --> B[Generar candidatos<br/>random · bayes · evolutivo]
    B --> C[Ejecutar en runner]
    C --> D{¿Correcto?}
    D -- no --> X[Descartar y registrar]
    D -- sí --> E[Comparación A/B intercalada<br/>contra baseline]
    E --> F{¿Mejora significativa<br/>y reproducible ≥2 runs?}
    F -- no --> K[Guardar en base de conocimiento]
    F -- sí --> G[Diff solo en archivos allowlisted]
    G --> H{¿Diff dentro de allowlist?}
    H -- no --> X
    H -- sí --> I[PR con evidencia<br/>GITHUB_TOKEN, sin auto-merge]
    I --> J[Revisión humana + re-ejecución de CI]
    J --> K
```

Lo que el optimizador **puede** cambiar: valores en archivos de configuración declarados (p. ej. reglas de selección de backend, parámetros por defecto de motores). Lo que **no**: código, `.github/`, `pyproject.toml`, `uv.lock`, permisos, controles de seguridad.

## 6. Estructura del repositorio

Solo se crean directorios cuando tienen contenido real (no se versionan carpetas vacías).

```
umbral/
├── .github/            ISSUE_TEMPLATE/, workflows/, PULL_REQUEST_TEMPLATE.md, dependabot.yml, CODEOWNERS
├── src/umbral/         core/ engines/ research/ benchmarking/ optimization/ automation/ reporting/   (M1+)
├── tests/              unit/ integration/ property/ correctness/                                    (M1+)
├── experiments/        definiciones TOML de experimentos del catálogo                               (M2+)
├── benchmarks/         baselines/ (curados)                                                         (M5+, historial según #45)
├── scripts/            utilidades autónomas para workflows (sonda de runner, etc.)                  (M0+)
├── docs/               architecture/ research/ methodology/ decisions/ roadmap/
├── pyproject.toml · uv.lock                                                                         (M1, #18)
└── README.md · CONTRIBUTING.md · SECURITY.md · CHANGELOG.md · LICENSE
```

Cambios respecto a la propuesta inicial: los JSON Schema viven en `src/umbral/core/schemas/` y no en `benchmarks/schemas/`, para que viajen dentro del paquete instalado y el validador los cargue con `importlib.resources` ([#24](https://github.com/clevervi/Umbral/issues/24)); `benchmarks/results/` se sustituye por la decisión de almacenamiento de [#45](https://github.com/clevervi/Umbral/issues/45) (evitar que el historial crezca sin control en `main`); se añade `CODEOWNERS`; `scripts/` solo para utilidades que deban ejecutarse sin instalar el paquete.

## 7. Automatización: GitHub Actions y permisos

### Workflows

| Workflow | Disparadores | Permisos (workflow → job) | Límites | Issue |
|---|---|---|---|---|
| `ci.yml` | `pull_request`, `push` a `main`, manual | `contents: read` | ≤ 15 min por job, concurrency cancela obsoletos | jobs `lint`, `types`, `test` (Python 3.12 y 3.14) y `workflow-audit`; caché de uv guardada solo en `main` ([#19](https://github.com/clevervi/Umbral/issues/19)) |
| `security.yml` | `pull_request`, semanal, manual | `{}` → `contents: read`; CodeQL `security-events: write` | 30 min | [#22](https://github.com/clevervi/Umbral/issues/22) |
| `probe.yml` / `install-matrix` | manual | `contents: read` | 30 min | [#11](https://github.com/clevervi/Umbral/issues/11), [#12](https://github.com/clevervi/Umbral/issues/12) |
| `research.yml` | manual (inputs validados) | `contents: read` | 60 min, artefactos ≤ 30 días | [#54](https://github.com/clevervi/Umbral/issues/54) |
| `nightly.yml` | cron moderado + manual | `contents: read`; job de Issue `issues: write` | 30 min | [#55](https://github.com/clevervi/Umbral/issues/55) |
| `benchmark.yml` | manual (`base`, `head`) | `contents: read` | 120 min | [#56](https://github.com/clevervi/Umbral/issues/56) |
| `autotune.yml` | manual + cron semanal | búsqueda: `contents: read`; publicación: `contents: write`, `pull-requests: write` | 180 min | [#57](https://github.com/clevervi/Umbral/issues/57) |
| `report.yml` | semanal + manual | build: `contents: read`; deploy: `pages: write`, `id-token: write` | 30 min | [#61](https://github.com/clevervi/Umbral/issues/61) |
| `release.yml` | tag `v*` | `contents: write` (solo job de release) | 30 min | [#65](https://github.com/clevervi/Umbral/issues/65) |

### Orquestación sin PAT

Los eventos generados con `GITHUB_TOKEN` **no** crean nuevas ejecuciones de workflows, salvo `workflow_dispatch` y `repository_dispatch` ([docs](https://docs.github.com/en/actions/how-tos/write-workflows/choose-when-workflows-run/trigger-a-workflow)). Diseño resultante:

1. **Sin cadenas implícitas.** Cada workflow es autosuficiente: el que produce resultados también los valida y resume.
2. **PRs del optimizador.** Como su apertura no dispara `pull_request`, `autotune.yml` incluye en el propio run la validación completa (corrección + A/B) y la adjunta al PR. El mantenedor re-ejecuta CI sobre la rama con `workflow_dispatch` antes de revisar (acción humana deliberada).
3. **Encadenamiento explícito** cuando haga falta: un job con `actions: write` puede llamar a `workflow_dispatch` de otro workflow vía API; se usará solo si un Issue lo justifica.
4. **Recuperación.** Todo workflow programado acepta `workflow_dispatch`. En repos públicos los cron se desactivan tras 60 días sin actividad; el nightly se reactiva manualmente.

### Reglas obligatorias para todos los workflows

- Bloque `permissions` explícito; nunca `write-all`.
- Actions fijadas por SHA de commit completo (Dependabot las actualiza).
- `actions/checkout` con `persist-credentials: false` salvo en jobs que hagan push.
- `concurrency` con `cancel-in-progress` en workflows de PR; `timeout-minutes` en todos los jobs.
- Entradas no confiables solo vía `env:`; prohibidos `pull_request_target` y la ejecución de código de PRs desde `workflow_run`.
- Artefactos con `retention-days` explícito y tamaño acotado.
- Auditoría estática con zizmor y actionlint en `ci.yml`.

## 8. Cómo extender

- **Nuevo motor:** adaptador en `umbral/engines/<motor>.py` que hereda de `BaseAdapter` y se añade a `default_registry()` con sus `requires`, extra en `pyproject.toml`, declarar capacidades, pasar la suite de conformidad ([#31](https://github.com/clevervi/Umbral/issues/31)), registro de decisión si introduce una dependencia pesada.
- **Nuevo experimento:** clase en `umbral/research/`, TOML en `experiments/`, `validate()` con criterio matemático explícito y tests de corrección.
