# Roadmap técnico y científico

Fuente de verdad del estado: los [Issues](https://github.com/clevervi/Umbral/issues) y [Milestones](https://github.com/clevervi/Umbral/milestones). Este documento describe el orden y la lógica; no duplica criterios de aceptación (están en cada Issue).

## 1. Visión por etapas

| Milestone | Resultado verificable al cerrarlo |
|---|---|
| [M0](https://github.com/clevervi/Umbral/milestone/1) Investigación y especificación | Recursos del runner medidos, matriz de instalación real, ruido de medición caracterizado, decisiones de Python/dependencias tomadas |
| [M1](https://github.com/clevervi/Umbral/milestone/2) Gobernanza y estructura | `uv sync --locked && uv run pytest` verde en CI; `main` protegida; seguridad automatizada |
| [M2](https://github.com/clevervi/Umbral/milestone/3) Core y contratos | `umbral run` produce resultados que validan contra `result.v1` con entorno y semillas |
| [M3](https://github.com/clevervi/Umbral/milestone/4) Motores | ≥ 4 adaptadores pasan la suite de conformidad; selección de backend explicable |
| [M4](https://github.com/clevervi/Umbral/milestone/5) Experimentos | Shor/QPE, Grover, ECDLP de juguete, QEC y TN con validación matemática |
| [M5](https://github.com/clevervi/Umbral/milestone/6) Benchmarks y recursos | Veredictos A/B estadísticos; tabla de recursos propia vs literatura |
| [M6](https://github.com/clevervi/Umbral/milestone/7) Optimización | Random/Bayes/Evolutivo sobre espacios allowlisted; base de conocimiento |
| [M7](https://github.com/clevervi/Umbral/milestone/8) Automatización | Primer PR de autotune con evidencia, revisado por una persona |
| [M8](https://github.com/clevervi/Umbral/milestone/9) Reporting | Dashboard público en GitHub Pages |
| [M9](https://github.com/clevervi/Umbral/milestone/10) Seguridad y releases | Modelo de amenazas, benchmarks PQC, nota Bitcoin, release v0.1.0 |

## 2. Dependencias entre Epics

```mermaid
flowchart LR
    E0["#1 M0 Investigación"] --> E1["#2 M1 Gobernanza"]
    E0 --> E2["#3 M2 Core"]
    E1 --> E2
    E2 --> E3["#4 M3 Motores"]
    E0 --> E3
    E1 --> E4["#5 M4 Experimentos"]
    E3 --> E4
    E2 --> E5["#6 M5 Benchmarks"]
    E4 --> E5
    E0 --> E5
    E3 --> E6["#7 M6 Optimización"]
    E5 --> E6
    E1 --> E7["#8 M7 Automatización"]
    E2 --> E7
    E5 --> E7
    E6 --> E7
    E5 --> E8["#9 M8 Reporting"]
    E7 --> E8
    E0 --> E9["#10 M9 Seguridad/Release"]
    E1 --> E9
    E5 --> E9
    E7 --> E9
```

Las dependencias finas son relaciones nativas **"blocked by"** en cada Issue; el grafo es acíclico (comprobado al crearlo).

**Camino crítico** (12 Issues): [#12](https://github.com/clevervi/Umbral/issues/12) → [#14](https://github.com/clevervi/Umbral/issues/14) → [#23](https://github.com/clevervi/Umbral/issues/23) → [#29](https://github.com/clevervi/Umbral/issues/29) → [#30](https://github.com/clevervi/Umbral/issues/30) → [#32](https://github.com/clevervi/Umbral/issues/32) → [#37](https://github.com/clevervi/Umbral/issues/37) → [#48](https://github.com/clevervi/Umbral/issues/48) → [#49](https://github.com/clevervi/Umbral/issues/49) → [#52](https://github.com/clevervi/Umbral/issues/52) → [#57](https://github.com/clevervi/Umbral/issues/57) → [#64](https://github.com/clevervi/Umbral/issues/64).

## 3. Primera tarea ejecutable

**[#18 — Bootstrap del paquete](https://github.com/clevervi/Umbral/issues/18)** (`priority:p0`, `status:ready`, sin dependencias). Desbloquea CI completo (#19), seguridad (#22), contratos del Core (#23) y aritmética modular (#38).

En paralelo, sin dependencias: [#11](https://github.com/clevervi/Umbral/issues/11) (sonda del runner), [#12](https://github.com/clevervi/Umbral/issues/12) (matriz de instalación, inicio del camino crítico), [#15](https://github.com/clevervi/Umbral/issues/15) (revisión de estimaciones), [#16](https://github.com/clevervi/Umbral/issues/16) (bibliotecas PQC) y [#21](https://github.com/clevervi/Umbral/issues/21) (Project board, acción del propietario).

Requisito previo de todo lo anterior: fusionar el PR de planificación en `main`.

## 4. Issues por milestone

### M0 — Investigación verificada y cierre de decisiones técnicas

Epic: [#1](https://github.com/clevervi/Umbral/issues/1)

| Issue | Tarea | Tipo | Prioridad | Bloqueado por |
|---|---|---|---|---|
| [#11](https://github.com/clevervi/Umbral/issues/11) | Sonda de entorno del runner: CPU, RAM, disco, flags SIMD y variabilidad | research | p0 | — |
| [#12](https://github.com/clevervi/Umbral/issues/12) | Matriz de instalación de motores en runners públicos (Python 3.12/3.13) | research | p0 | — |
| [#13](https://github.com/clevervi/Umbral/issues/13) | Exploración de límites: techo de qubits por método y motor en el runner estándar | research | p1 | [#11](https://github.com/clevervi/Umbral/issues/11), [#12](https://github.com/clevervi/Umbral/issues/12) |
| [#14](https://github.com/clevervi/Umbral/issues/14) | Decisión UMBRAL: versión de Python soportada y estrategia de extras/conflictos de dependencias | architecture | p0 | [#12](https://github.com/clevervi/Umbral/issues/12) |
| [#15](https://github.com/clevervi/Umbral/issues/15) | Revisión crítica del estado del arte en estimación de recursos (RSA/ECDLP 2017–2026) | research | p1 | — |
| [#16](https://github.com/clevervi/Umbral/issues/16) | Evaluación de bibliotecas PQC para benchmarks de ML-DSA y SLH-DSA | research | p2 | — |
| [#17](https://github.com/clevervi/Umbral/issues/17) | Caracterización del ruido de medición en runners compartidos | research | p0 | [#11](https://github.com/clevervi/Umbral/issues/11) |

### M1 — Gobernanza, paquete base y CI seguro

Epic: [#2](https://github.com/clevervi/Umbral/issues/2)

| Issue | Tarea | Tipo | Prioridad | Bloqueado por |
|---|---|---|---|---|
| [#18](https://github.com/clevervi/Umbral/issues/18) | Bootstrap del paquete: pyproject, uv.lock, src/umbral, Ruff, Pyright, pytest | feature | p0 | — |
| [#19](https://github.com/clevervi/Umbral/issues/19) | CI completo: lint, tipos, tests en matriz y caché de uv | feature | p0 | [#18](https://github.com/clevervi/Umbral/issues/18), [#14](https://github.com/clevervi/Umbral/issues/14) |
| [#20](https://github.com/clevervi/Umbral/issues/20) | Protección de rama main y ajustes de seguridad del repositorio | security | p0 | [#19](https://github.com/clevervi/Umbral/issues/19) |
| [#21](https://github.com/clevervi/Umbral/issues/21) | Crear y configurar el GitHub Project «UMBRAL Roadmap» | docs | p1 | — |
| [#22](https://github.com/clevervi/Umbral/issues/22) | security.yml: dependency review, CodeQL, auditoría de dependencias y de workflows | security | p1 | [#18](https://github.com/clevervi/Umbral/issues/18) |

### M2 — Core: contratos, esquemas, semillas y ciclo de vida

Epic: [#3](https://github.com/clevervi/Umbral/issues/3)

| Issue | Tarea | Tipo | Prioridad | Bloqueado por |
|---|---|---|---|---|
| [#23](https://github.com/clevervi/Umbral/issues/23) | Especificar contratos del Core: Experiment, EngineAdapter, Capability, Result | architecture | p0 | [#18](https://github.com/clevervi/Umbral/issues/18), [#14](https://github.com/clevervi/Umbral/issues/14) |
| [#24](https://github.com/clevervi/Umbral/issues/24) | JSON Schema v1 de resultados y validación | feature | p0 | [#23](https://github.com/clevervi/Umbral/issues/23) |
| [#25](https://github.com/clevervi/Umbral/issues/25) | Semillas jerárquicas e identificadores de ejecución reproducibles | feature | p0 | [#23](https://github.com/clevervi/Umbral/issues/23) |
| [#26](https://github.com/clevervi/Umbral/issues/26) | Captura de entorno: commit, versiones, hardware detectado | feature | p1 | [#23](https://github.com/clevervi/Umbral/issues/23), [#11](https://github.com/clevervi/Umbral/issues/11) |
| [#27](https://github.com/clevervi/Umbral/issues/27) | Catálogo de experimentos, configuración centralizada y ciclo de vida | feature | p1 | [#24](https://github.com/clevervi/Umbral/issues/24), [#25](https://github.com/clevervi/Umbral/issues/25) |
| [#28](https://github.com/clevervi/Umbral/issues/28) | CLI: umbral list / validate / run | feature | p1 | [#27](https://github.com/clevervi/Umbral/issues/27), [#26](https://github.com/clevervi/Umbral/issues/26) |

### M3 — Adaptadores de motores de simulación

Epic: [#4](https://github.com/clevervi/Umbral/issues/4)

| Issue | Tarea | Tipo | Prioridad | Bloqueado por |
|---|---|---|---|---|
| [#29](https://github.com/clevervi/Umbral/issues/29) | IR mínima de circuitos y estrategia de conversión a cada motor | architecture | p0 | [#23](https://github.com/clevervi/Umbral/issues/23) |
| [#30](https://github.com/clevervi/Umbral/issues/30) | Base de adaptadores, registro de motores y motor de referencia NumPy | feature | p0 | [#29](https://github.com/clevervi/Umbral/issues/29) |
| [#31](https://github.com/clevervi/Umbral/issues/31) | Suite de conformidad de motores con resultados exactos conocidos | test | p0 | [#30](https://github.com/clevervi/Umbral/issues/30) |
| [#32](https://github.com/clevervi/Umbral/issues/32) | Adaptador Cirq + qsim (statevector CPU) | feature | p1 | [#30](https://github.com/clevervi/Umbral/issues/30), [#12](https://github.com/clevervi/Umbral/issues/12) |
| [#33](https://github.com/clevervi/Umbral/issues/33) | Adaptador Qiskit Aer (statevector, MPS, stabilizer) | feature | p1 | [#30](https://github.com/clevervi/Umbral/issues/30), [#12](https://github.com/clevervi/Umbral/issues/12) |
| [#34](https://github.com/clevervi/Umbral/issues/34) | Adaptador Stim (circuitos Clifford y QEC) | feature | p1 | [#30](https://github.com/clevervi/Umbral/issues/30), [#12](https://github.com/clevervi/Umbral/issues/12) |
| [#35](https://github.com/clevervi/Umbral/issues/35) | Adaptador quimb + cotengra (MPS y contracción de redes tensoriales) | feature | p1 | [#30](https://github.com/clevervi/Umbral/issues/30), [#12](https://github.com/clevervi/Umbral/issues/12) |
| [#36](https://github.com/clevervi/Umbral/issues/36) | Adaptador CUDA-Q en targets CPU (qpp-cpu) — evaluación de viabilidad | research | p2 | [#12](https://github.com/clevervi/Umbral/issues/12), [#13](https://github.com/clevervi/Umbral/issues/13), [#30](https://github.com/clevervi/Umbral/issues/30) |
| [#37](https://github.com/clevervi/Umbral/issues/37) | Selección de backend basada en reglas y capacidades | feature | p1 | [#32](https://github.com/clevervi/Umbral/issues/32), [#33](https://github.com/clevervi/Umbral/issues/33), [#34](https://github.com/clevervi/Umbral/issues/34), [#35](https://github.com/clevervi/Umbral/issues/35), [#13](https://github.com/clevervi/Umbral/issues/13) |

### M4 — Experimentos científicos de pequeña escala

Epic: [#5](https://github.com/clevervi/Umbral/issues/5)

| Issue | Tarea | Tipo | Prioridad | Bloqueado por |
|---|---|---|---|---|
| [#38](https://github.com/clevervi/Umbral/issues/38) | Aritmética modular y campos finitos clásicos (oráculos de verificación) | feature | p1 | [#18](https://github.com/clevervi/Umbral/issues/18) |
| [#39](https://github.com/clevervi/Umbral/issues/39) | Estimación de fase y Shor de pequeña escala (N ∈ {15, 21, 35, …}) | feature | p1 | [#38](https://github.com/clevervi/Umbral/issues/38), [#31](https://github.com/clevervi/Umbral/issues/31) |
| [#40](https://github.com/clevervi/Umbral/issues/40) | Grover con validación de probabilidad de éxito teórica | feature | p1 | [#31](https://github.com/clevervi/Umbral/issues/31) |
| [#41](https://github.com/clevervi/Umbral/issues/41) | ECDLP de juguete: curvas sobre F_p pequeños, baselines clásicos y circuitos mínimos | feature | p2 | [#38](https://github.com/clevervi/Umbral/issues/38), [#31](https://github.com/clevervi/Umbral/issues/31) |
| [#42](https://github.com/clevervi/Umbral/issues/42) | Corrección de errores: código de repetición y surface code con Stim + PyMatching | feature | p1 | [#34](https://github.com/clevervi/Umbral/issues/34) |
| [#43](https://github.com/clevervi/Umbral/issues/43) | Redes tensoriales: coste de contracción y compromisos fidelidad/bond dimension | feature | p2 | [#35](https://github.com/clevervi/Umbral/issues/35) |

### M5 — Motor de benchmarks y estimación de recursos

Epic: [#6](https://github.com/clevervi/Umbral/issues/6)

| Issue | Tarea | Tipo | Prioridad | Bloqueado por |
|---|---|---|---|---|
| [#44](https://github.com/clevervi/Umbral/issues/44) | Motor de benchmarks: tiempo, memoria pico, métricas de circuito y resumen estadístico | feature | p0 | [#24](https://github.com/clevervi/Umbral/issues/24), [#26](https://github.com/clevervi/Umbral/issues/26), [#17](https://github.com/clevervi/Umbral/issues/17) |
| [#45](https://github.com/clevervi/Umbral/issues/45) | Decisión UMBRAL: almacenamiento de baselines e historial de resultados sin coste | architecture | p1 | [#44](https://github.com/clevervi/Umbral/issues/44) |
| [#46](https://github.com/clevervi/Umbral/issues/46) | Detección de regresiones con comparación A/B intercalada | feature | p0 | [#44](https://github.com/clevervi/Umbral/issues/44), [#17](https://github.com/clevervi/Umbral/issues/17) |
| [#47](https://github.com/clevervi/Umbral/issues/47) | Estimación de recursos lógicos (exponenciación modular, suma de puntos EC) | feature | p1 | [#39](https://github.com/clevervi/Umbral/issues/39), [#41](https://github.com/clevervi/Umbral/issues/41), [#15](https://github.com/clevervi/Umbral/issues/15) |

### M6 — Motor de optimización (autooptimización)

Epic: [#7](https://github.com/clevervi/Umbral/issues/7)

| Issue | Tarea | Tipo | Prioridad | Bloqueado por |
|---|---|---|---|---|
| [#48](https://github.com/clevervi/Umbral/issues/48) | Espacio de búsqueda declarativo y objetivos con restricción de corrección | architecture | p0 | [#44](https://github.com/clevervi/Umbral/issues/44), [#37](https://github.com/clevervi/Umbral/issues/37) |
| [#49](https://github.com/clevervi/Umbral/issues/49) | Harness de evaluación de candidatos + Random Search | feature | p1 | [#48](https://github.com/clevervi/Umbral/issues/48), [#46](https://github.com/clevervi/Umbral/issues/46) |
| [#50](https://github.com/clevervi/Umbral/issues/50) | Bayesian Optimization: elección de implementación (Optuna TPE vs alternativas) | research | p2 | [#49](https://github.com/clevervi/Umbral/issues/49) |
| [#51](https://github.com/clevervi/Umbral/issues/51) | Búsqueda evolutiva multiobjetivo | feature | p2 | [#50](https://github.com/clevervi/Umbral/issues/50) |
| [#52](https://github.com/clevervi/Umbral/issues/52) | Base de conocimiento: conservación de configuraciones exitosas | feature | p1 | [#49](https://github.com/clevervi/Umbral/issues/49), [#45](https://github.com/clevervi/Umbral/issues/45) |
| [#53](https://github.com/clevervi/Umbral/issues/53) | Selección adaptativa de backend basada en evidencia acumulada | feature | p2 | [#52](https://github.com/clevervi/Umbral/issues/52), [#37](https://github.com/clevervi/Umbral/issues/37) |

### M7 — Automatización: workflows de investigación, Issues y PRs

Epic: [#8](https://github.com/clevervi/Umbral/issues/8)

| Issue | Tarea | Tipo | Prioridad | Bloqueado por |
|---|---|---|---|---|
| [#54](https://github.com/clevervi/Umbral/issues/54) | research.yml: experimentos manuales con entradas validadas | feature | p1 | [#28](https://github.com/clevervi/Umbral/issues/28), [#19](https://github.com/clevervi/Umbral/issues/19) |
| [#55](https://github.com/clevervi/Umbral/issues/55) | nightly.yml: suite pequeña programada con recuperación manual | feature | p2 | [#54](https://github.com/clevervi/Umbral/issues/54), [#44](https://github.com/clevervi/Umbral/issues/44) |
| [#56](https://github.com/clevervi/Umbral/issues/56) | benchmark.yml: medición controlada A/B entre commits | feature | p1 | [#46](https://github.com/clevervi/Umbral/issues/46), [#54](https://github.com/clevervi/Umbral/issues/54) |
| [#57](https://github.com/clevervi/Umbral/issues/57) | autotune.yml: búsqueda de optimizaciones y PR de propuesta sin auto-merge | feature | p1 | [#49](https://github.com/clevervi/Umbral/issues/49), [#46](https://github.com/clevervi/Umbral/issues/46), [#20](https://github.com/clevervi/Umbral/issues/20), [#52](https://github.com/clevervi/Umbral/issues/52) |
| [#58](https://github.com/clevervi/Umbral/issues/58) | Creación automática de Issues de regresión deduplicados | feature | p2 | [#46](https://github.com/clevervi/Umbral/issues/46), [#55](https://github.com/clevervi/Umbral/issues/55) |

### M8 — Reporting y dashboard público

Epic: [#9](https://github.com/clevervi/Umbral/issues/9)

| Issue | Tarea | Tipo | Prioridad | Bloqueado por |
|---|---|---|---|---|
| [#59](https://github.com/clevervi/Umbral/issues/59) | Generador de informes Markdown/CSV/JSON | feature | p1 | [#44](https://github.com/clevervi/Umbral/issues/44) |
| [#60](https://github.com/clevervi/Umbral/issues/60) | Gráficos comparativos estáticos (SVG) | feature | p2 | [#59](https://github.com/clevervi/Umbral/issues/59) |
| [#61](https://github.com/clevervi/Umbral/issues/61) | report.yml + dashboard estático en GitHub Pages | feature | p2 | [#60](https://github.com/clevervi/Umbral/issues/60), [#55](https://github.com/clevervi/Umbral/issues/55), [#45](https://github.com/clevervi/Umbral/issues/45) |

### M9 — Seguridad, PQC, estabilización y releases

Epic: [#10](https://github.com/clevervi/Umbral/issues/10)

| Issue | Tarea | Tipo | Prioridad | Bloqueado por |
|---|---|---|---|---|
| [#62](https://github.com/clevervi/Umbral/issues/62) | Benchmarks PQC: ML-DSA y SLH-DSA (keygen, firma, verificación, tamaños) | feature | p2 | [#16](https://github.com/clevervi/Umbral/issues/16), [#44](https://github.com/clevervi/Umbral/issues/44) |
| [#63](https://github.com/clevervi/Umbral/issues/63) | Nota de investigación: amenaza cuántica a Bitcoin (exposición, migración, estimaciones) | docs | p2 | [#15](https://github.com/clevervi/Umbral/issues/15), [#47](https://github.com/clevervi/Umbral/issues/47) |
| [#64](https://github.com/clevervi/Umbral/issues/64) | Modelo de amenazas y revisión de seguridad de la automatización | security | p1 | [#57](https://github.com/clevervi/Umbral/issues/57), [#22](https://github.com/clevervi/Umbral/issues/22) |
| [#65](https://github.com/clevervi/Umbral/issues/65) | Proceso de release: SemVer, CHANGELOG y release v0.1.0 | feature | p2 | [#19](https://github.com/clevervi/Umbral/issues/19), [#44](https://github.com/clevervi/Umbral/issues/44) |

## 5. Riesgos, limitaciones y costes potenciales

| Riesgo | Prob. | Impacto | Mitigación | Seguimiento |
|---|---|---|---|---|
| El ruido de los runners compartidos impide detectar mejoras < X % | Alta | Alto | A/B intercalado en el mismo job, umbral de efecto mínimo medido | [#17](https://github.com/clevervi/Umbral/issues/17) |
| Conflictos de dependencias entre motores (NumPy, Python) | Media | Medio | Extras separados, entornos aislados por motor en CI | [#12](https://github.com/clevervi/Umbral/issues/12), [#14](https://github.com/clevervi/Umbral/issues/14) |
| Mantenimiento irregular de un motor (p. ej. qsim) | Media | Medio | Adaptadores desacoplados; ningún experimento depende de un motor concreto | [#4](https://github.com/clevervi/Umbral/issues/4) |
| GitHub cambia límites o precios de Actions | Baja-Media | Alto | Detección de recursos en ejecución; solo runners estándar en repo público; revisar changelog en cada release | [#11](https://github.com/clevervi/Umbral/issues/11) |
| Cron desactivado por inactividad (60 días) | Alta | Bajo | `workflow_dispatch` en todos los programados | [#55](https://github.com/clevervi/Umbral/issues/55) |
| PRs creados con `GITHUB_TOKEN` no disparan CI | Cierta | Medio | Validación dentro del propio autotune + re-ejecución manual de CI | [#57](https://github.com/clevervi/Umbral/issues/57) |
| Ejecución de código no confiable de forks con permisos | Baja | Crítico | `pull_request` sin secretos, prohibido `pull_request_target`, zizmor | [#64](https://github.com/clevervi/Umbral/issues/64) |
| Optimizador degenera en cambios arbitrarios | Baja | Alto | Allowlist de rutas, diff verificado, revisión humana, sin auto-merge | [UMBRAL-0007](../decisions/UMBRAL-0007-autoevolucion-controlada.md) |
| Interpretación sensacionalista (p. ej. "UMBRAL rompe Bitcoin") | Media | Alto | Taxonomía de evidencia obligatoria, límites éticos, lenguaje revisado | [UMBRAL-0008](../decisions/UMBRAL-0008-alcance-cientifico-y-etica.md) |
| Crecimiento del repositorio por resultados | Media | Medio | Política de almacenamiento y compactación | [#45](https://github.com/clevervi/Umbral/issues/45) |
| Project board y ajustes de Actions requieren acción manual | Cierta | Bajo | Pasos documentados para el propietario | [#20](https://github.com/clevervi/Umbral/issues/20), [#21](https://github.com/clevervi/Umbral/issues/21) |

**Costes potenciales ocultos (todos evitados por diseño):** larger runners y runners con GPU (de pago); almacenamiento de artefactos por encima de la cuota en repos privados (el repo debe seguir siendo público); publicación en PyPI con tokens (se usaría Trusted Publishing OIDC si se decide); cualquier API de modelos de IA (excluida: la autooptimización no usa LLMs).

## 6. Investigación futura (fuera del alcance actual)

- Agentes LLM *open-weight* como módulo experimental opcional, ejecutado solo si cabe en el runner estándar y sin que la plataforma dependa de él. Requiere su propio Issue de investigación y registro de decisión antes de cualquier implementación.
- Kernels C++ propios solo tras demostrar un cuello de botella en código de UMBRAL.
