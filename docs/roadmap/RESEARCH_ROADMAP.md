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
| [M10](https://github.com/clevervi/Umbral/milestone/11) Hardware cuántico físico | Resultados `hardware_measured` en QPU de IBM (Open Plan) con procedencia demostrada; progresión hasta ECDLP de juguete en hardware y brecha medida hasta secp256k1 |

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
    E2 --> E10["#81 M10 Hardware físico"]
    E1 --> E10
    E4 --> E10
    E10 --> E9
```

Desde [UMBRAL-0012](../decisions/UMBRAL-0012-hardware-fisico-como-objetivo.md) el objetivo principal es M10; M5–M7 (benchmarks y optimización de simuladores) pasan a ser auxiliares.

Las dependencias finas son relaciones nativas **"blocked by"** en cada Issue; el grafo es acíclico (comprobado al crearlo).

**Camino crítico** (hardware-first, desde 2026-12-10): QPU Provider → ciclo de vida del job → primer experimento físico → circuitos cuánticos progresivos → ECDLP de juguete → investigación de secp256k1.

[#82](https://github.com/clevervi/Umbral/issues/82) → [#83](https://github.com/clevervi/Umbral/issues/83) → [#84](https://github.com/clevervi/Umbral/issues/84) / [#85](https://github.com/clevervi/Umbral/issues/85) → [#86](https://github.com/clevervi/Umbral/issues/86) → [#87](https://github.com/clevervi/Umbral/issues/87) → [#88](https://github.com/clevervi/Umbral/issues/88) → [#89](https://github.com/clevervi/Umbral/issues/89) / [#90](https://github.com/clevervi/Umbral/issues/90) → [#41](https://github.com/clevervi/Umbral/issues/41) → [#91](https://github.com/clevervi/Umbral/issues/91) → [#92](https://github.com/clevervi/Umbral/issues/92) → [#63](https://github.com/clevervi/Umbral/issues/63).

```mermaid
flowchart LR
    Q01["#82 UMBRAL-0012"] --> Q02["#83 QPUProvider + hardware_run.v1"]
    Q02 --> Q03["#84 Adaptador IBM + barrera"]
    Q02 --> Q04["#85 Ciclo de vida del job"]
    Q03 --> Q05["#86 qpu.yml"]
    Q04 --> Q05
    Q05 --> Q06["#87 Bell/GHZ"]
    Q06 --> Q07["#88 Primera ejecución física"]
    I38["#38 Aritmética modular"] --> I39["#39 QPE y Shor pequeño"]
    Q07 --> Q08["#89 QFT/QPE en QPU"]
    I39 --> Q08
    I38 --> Q09["#90 Log. discreto sintético"]
    I39 --> Q09
    Q07 --> Q09
    Q09 --> I41["#41 ECDLP de juguete"]
    I41 --> Q10["#91 ECDLP en QPU"]
    Q07 --> Q10
    I47["#47 Recursos lógicos"] --> Q11["#92 Brecha secp256k1"]
    I15["#15 Estimaciones publicadas"] --> Q11
    Q10 --> Q11
    Q11 --> I63["#63 Nota Bitcoin"]
```

[#88](https://github.com/clevervi/Umbral/issues/88) se completó el 2026-12-10: la persona propietaria activó la credencial ([activación](../operations/qpu-activation.md)) y lanzó el primer Bell, con evidencia `hardware_measured` ([ejecuciones en QPU](../research/hardware-runs.md)).

El camino crítico anterior (optimización de simuladores: #37 → #48 → #49 → #52 → #57 → #64) sigue siendo válido pero con prioridad menor.

## 3. Siguiente tarea ejecutable

Con [#15](https://github.com/clevervi/Umbral/issues/15), [#47](https://github.com/clevervi/Umbral/issues/47), [#91](https://github.com/clevervi/Umbral/issues/91), [#92](https://github.com/clevervi/Umbral/issues/92) y [#63](https://github.com/clevervi/Umbral/issues/63) completadas ([amenaza cuántica a Bitcoin](../research/bitcoin-quantum-threat.md), [brecha hasta secp256k1](../research/secp256k1-gap.md), [ejecución 8](../research/hardware-runs.md#ejecución-8-ecdlp-de-juguete-con-etiquetas-compactas-en-ibm_marrakesh), [ejecución 9](../research/hardware-runs.md#ejecución-9-piezas-de-aritmética-reversible-en-ibm_marrakesh)), queda cerrada la cadena inicial del camino crítico hardware-first (`#82 → … → #92 → #63`).

Siguientes tareas abiertas (ver estado y criterios de aceptación en cada Issue):

- **M0, M1, M3 y M4:** sin tareas abiertas. [#208](https://github.com/clevervi/Umbral/issues/208) ([dependencia entre jobs](../research/runner-noise.md)), [#204](https://github.com/clevervi/Umbral/issues/204) (memoria y techos en la selección de motor) y [#36](https://github.com/clevervi/Umbral/issues/36) (viabilidad CUDA-Q CPU; [campaña ejecutada](../research/cudaq-cpu.md), decisión de no integrar `qpp-cpu` en [UMBRAL-0017](../decisions/UMBRAL-0017-cuda-q-en-cpu.md)) completadas, junto con [#21](https://github.com/clevervi/Umbral/issues/21) y [#42](https://github.com/clevervi/Umbral/issues/42); con ellas se cierra el epic [#4](https://github.com/clevervi/Umbral/issues/4).
- **M10 (hardware y ruido, bajo autorización explícita):** [#140](https://github.com/clevervi/Umbral/issues/140) (P2b y P2c completadas; P7 diseñado en [#214](https://github.com/clevervi/Umbral/issues/214): Job A `error_sources_idle`, Job B `error_sources_gates`, P7c `error_sources_followup`, P7d `error_sources_rb` y P7e `error_sources_ramsey` ejecutados en las [ejecuciones 10](../research/hardware-runs.md#ejecución-10-fuentes-de-error-p7-en-ibm_fez), [11](../research/hardware-runs.md#ejecución-11-puertas-y-capa-de-clifford-p7-en-ibm_kingston), [12](../research/hardware-runs.md#ejecución-12-coherencia-y-fase-de-cz-p7c-en-ibm_kingston), [13](../research/hardware-runs.md#ejecución-13-1q-clifford-rb-p7d-en-ibm_kingston) y [14](../research/hardware-runs.md#ejecución-14-ramsey-y-eco-p7e-en-ibm_fez); el error medio por Clifford de un qubit se midió en la 13 (0,025-0,048 %) y T2* se estimó en la 14 (44-107 µs, q0 sin acotar por arriba) frente a T2 de eco de 71-148 µs; el error total de `cz` y su de-embedding siguen no determinados).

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
| [#17](https://github.com/clevervi/Umbral/issues/17) | Caracterización del ruido de medición en runners compartidos | research | p1 | [#11](https://github.com/clevervi/Umbral/issues/11) |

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
| [#37](https://github.com/clevervi/Umbral/issues/37) | Selección de backend basada en reglas y capacidades | feature | p2 | [#32](https://github.com/clevervi/Umbral/issues/32), [#33](https://github.com/clevervi/Umbral/issues/33), [#34](https://github.com/clevervi/Umbral/issues/34), [#35](https://github.com/clevervi/Umbral/issues/35), [#13](https://github.com/clevervi/Umbral/issues/13) |

### M4 — Experimentos científicos de pequeña escala

Epic: [#5](https://github.com/clevervi/Umbral/issues/5)

| Issue | Tarea | Tipo | Prioridad | Bloqueado por |
|---|---|---|---|---|
| [#38](https://github.com/clevervi/Umbral/issues/38) | Aritmética modular y campos finitos clásicos (oráculos de verificación) | feature | p1 | [#18](https://github.com/clevervi/Umbral/issues/18) |
| [#39](https://github.com/clevervi/Umbral/issues/39) | Estimación de fase y Shor de pequeña escala (N ∈ {15, 21, 35, …}) | feature | p1 | [#38](https://github.com/clevervi/Umbral/issues/38), [#31](https://github.com/clevervi/Umbral/issues/31) |
| [#40](https://github.com/clevervi/Umbral/issues/40) | Grover con validación de probabilidad de éxito teórica | feature | p1 | [#31](https://github.com/clevervi/Umbral/issues/31) |
| [#41](https://github.com/clevervi/Umbral/issues/41) | ECDLP de juguete: curvas sobre F_p pequeños, baselines clásicos y circuitos mínimos | feature | p1 | [#38](https://github.com/clevervi/Umbral/issues/38), [#31](https://github.com/clevervi/Umbral/issues/31), [#90](https://github.com/clevervi/Umbral/issues/90) |
| [#42](https://github.com/clevervi/Umbral/issues/42) | Corrección de errores: código de repetición y surface code con Stim + PyMatching | feature | p1 | [#34](https://github.com/clevervi/Umbral/issues/34) |
| [#43](https://github.com/clevervi/Umbral/issues/43) | Redes tensoriales: coste de contracción y compromisos fidelidad/bond dimension | feature | p2 | [#35](https://github.com/clevervi/Umbral/issues/35) |

### M5 — Motor de benchmarks y estimación de recursos

Epic: [#6](https://github.com/clevervi/Umbral/issues/6)

| Issue | Tarea | Tipo | Prioridad | Bloqueado por |
|---|---|---|---|---|
| [#44](https://github.com/clevervi/Umbral/issues/44) | Motor de benchmarks: tiempo, memoria pico, métricas de circuito y resumen estadístico | feature | p1 | [#24](https://github.com/clevervi/Umbral/issues/24), [#26](https://github.com/clevervi/Umbral/issues/26), [#17](https://github.com/clevervi/Umbral/issues/17) |
| [#45](https://github.com/clevervi/Umbral/issues/45) | Decisión UMBRAL: almacenamiento de baselines e historial de resultados sin coste | architecture | p1 | [#44](https://github.com/clevervi/Umbral/issues/44) |
| [#46](https://github.com/clevervi/Umbral/issues/46) | Detección de regresiones con comparación A/B intercalada | feature | p1 | [#44](https://github.com/clevervi/Umbral/issues/44), [#17](https://github.com/clevervi/Umbral/issues/17) |
| [#47](https://github.com/clevervi/Umbral/issues/47) | Estimación de recursos lógicos (exponenciación modular, suma de puntos EC) | feature | p1 | [#39](https://github.com/clevervi/Umbral/issues/39), [#41](https://github.com/clevervi/Umbral/issues/41), [#15](https://github.com/clevervi/Umbral/issues/15) |

### M6 — Motor de optimización (autooptimización)

Epic: [#7](https://github.com/clevervi/Umbral/issues/7)

| Issue | Tarea | Tipo | Prioridad | Bloqueado por |
|---|---|---|---|---|
| [#48](https://github.com/clevervi/Umbral/issues/48) | Espacio de búsqueda declarativo y objetivos con restricción de corrección | architecture | p2 | [#44](https://github.com/clevervi/Umbral/issues/44), [#37](https://github.com/clevervi/Umbral/issues/37) |
| [#49](https://github.com/clevervi/Umbral/issues/49) | Harness de evaluación de candidatos + Random Search | feature | p2 | [#48](https://github.com/clevervi/Umbral/issues/48), [#46](https://github.com/clevervi/Umbral/issues/46) |
| [#50](https://github.com/clevervi/Umbral/issues/50) | Bayesian Optimization: elección de implementación (Optuna TPE vs alternativas) | research | p2 | [#49](https://github.com/clevervi/Umbral/issues/49) |
| [#51](https://github.com/clevervi/Umbral/issues/51) | Búsqueda evolutiva multiobjetivo | feature | p2 | [#50](https://github.com/clevervi/Umbral/issues/50) |
| [#52](https://github.com/clevervi/Umbral/issues/52) | Base de conocimiento: conservación de configuraciones exitosas | feature | p2 | [#49](https://github.com/clevervi/Umbral/issues/49), [#45](https://github.com/clevervi/Umbral/issues/45) |
| [#53](https://github.com/clevervi/Umbral/issues/53) | Selección adaptativa de backend basada en evidencia acumulada | feature | p2 | [#52](https://github.com/clevervi/Umbral/issues/52), [#37](https://github.com/clevervi/Umbral/issues/37) |

### M7 — Automatización: workflows de investigación, Issues y PRs

Epic: [#8](https://github.com/clevervi/Umbral/issues/8)

| Issue | Tarea | Tipo | Prioridad | Bloqueado por |
|---|---|---|---|---|
| [#54](https://github.com/clevervi/Umbral/issues/54) | research.yml: experimentos manuales con entradas validadas | feature | p1 | [#28](https://github.com/clevervi/Umbral/issues/28), [#19](https://github.com/clevervi/Umbral/issues/19) |
| [#55](https://github.com/clevervi/Umbral/issues/55) | nightly.yml: suite pequeña programada con recuperación manual | feature | p2 | [#54](https://github.com/clevervi/Umbral/issues/54), [#44](https://github.com/clevervi/Umbral/issues/44) |
| [#56](https://github.com/clevervi/Umbral/issues/56) | benchmark.yml: medición controlada A/B entre commits | feature | p1 | [#46](https://github.com/clevervi/Umbral/issues/46), [#54](https://github.com/clevervi/Umbral/issues/54) |
| [#57](https://github.com/clevervi/Umbral/issues/57) | autotune.yml: búsqueda de optimizaciones y PR de propuesta sin auto-merge | feature | p2 | [#49](https://github.com/clevervi/Umbral/issues/49), [#46](https://github.com/clevervi/Umbral/issues/46), [#20](https://github.com/clevervi/Umbral/issues/20), [#52](https://github.com/clevervi/Umbral/issues/52) |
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
| [#63](https://github.com/clevervi/Umbral/issues/63) | Nota de investigación: amenaza cuántica a Bitcoin (exposición, migración, estimaciones) | docs | p1 | [#15](https://github.com/clevervi/Umbral/issues/15), [#47](https://github.com/clevervi/Umbral/issues/47), [#92](https://github.com/clevervi/Umbral/issues/92) |
| [#64](https://github.com/clevervi/Umbral/issues/64) | Modelo de amenazas y revisión de seguridad de la automatización | security | p1 | [#57](https://github.com/clevervi/Umbral/issues/57), [#22](https://github.com/clevervi/Umbral/issues/22) |
| [#65](https://github.com/clevervi/Umbral/issues/65) | Proceso de release: SemVer, CHANGELOG y release v0.1.0 | feature | p2 | [#19](https://github.com/clevervi/Umbral/issues/19), [#44](https://github.com/clevervi/Umbral/issues/44) |

### M10 — Hardware cuántico físico (QPU)

Epic: [#81](https://github.com/clevervi/Umbral/issues/81) · Decisión: [UMBRAL-0012](../decisions/UMBRAL-0012-hardware-fisico-como-objetivo.md)

| Issue | Tarea | Tipo | Prioridad | Bloqueado por |
|---|---|---|---|---|
| [#82](https://github.com/clevervi/Umbral/issues/82) | UMBRAL-0012: hardware cuántico físico como objetivo principal | architecture | p0 | — |
| [#83](https://github.com/clevervi/Umbral/issues/83) | Contrato QPUProvider y registro hardware_run.v1 con evidencia hardware_measured | architecture | p0 | [#82](https://github.com/clevervi/Umbral/issues/82) |
| [#84](https://github.com/clevervi/Umbral/issues/84) | Adaptador IBM Quantum Runtime: Open Plan en us-east, solo backends físicos y barrera económica | security | p0 | [#83](https://github.com/clevervi/Umbral/issues/83) |
| [#85](https://github.com/clevervi/Umbral/issues/85) | Ciclo de vida de jobs de hardware: ID guardado antes de esperar, estados y recuperación | feature | p0 | [#83](https://github.com/clevervi/Umbral/issues/83) |
| [#86](https://github.com/clevervi/Umbral/issues/86) | Workflow manual qpu.yml con entorno protegido y procedimiento de activación del secreto | security | p0 | [#84](https://github.com/clevervi/Umbral/issues/84), [#85](https://github.com/clevervi/Umbral/issues/85) |
| [#87](https://github.com/clevervi/Umbral/issues/87) | Primer experimento físico: Bell y GHZ con validación frente a la referencia ideal | feature | p0 | [#86](https://github.com/clevervi/Umbral/issues/86) |
| [#88](https://github.com/clevervi/Umbral/issues/88) | Primera ejecución física autorizada y publicación de su evidencia | research | p0 | [#87](https://github.com/clevervi/Umbral/issues/87) |
| [#89](https://github.com/clevervi/Umbral/issues/89) | QFT y estimación de fase de pocos qubits en QPU física | research | p1 | [#88](https://github.com/clevervi/Umbral/issues/88), [#39](https://github.com/clevervi/Umbral/issues/39) |
| [#90](https://github.com/clevervi/Umbral/issues/90) | Logaritmo discreto sintético en (ℤ/pℤ)*: circuitos, simulación y QPU | feature | p1 | [#38](https://github.com/clevervi/Umbral/issues/38), [#39](https://github.com/clevervi/Umbral/issues/39), [#88](https://github.com/clevervi/Umbral/issues/88) |
| [#91](https://github.com/clevervi/Umbral/issues/91) | ECDLP de juguete en QPU física: circuitos mínimos y degradación medida | research | p1 | [#41](https://github.com/clevervi/Umbral/issues/41), [#88](https://github.com/clevervi/Umbral/issues/88) |
| [#92](https://github.com/clevervi/Umbral/issues/92) | Brecha hasta secp256k1: qubits lógicos y físicos, puertas, profundidad y QEC | research | p1 | [#47](https://github.com/clevervi/Umbral/issues/47), [#15](https://github.com/clevervi/Umbral/issues/15), [#91](https://github.com/clevervi/Umbral/issues/91) |

## 5. Riesgos, limitaciones y costes potenciales

| Riesgo | Prob. | Impacto | Mitigación | Seguimiento |
|---|---|---|---|---|
| El ruido de los runners compartidos impide detectar mejoras pequeñas: con 10 pares, el efecto detectable con potencia ≥ 80 % es del 8 % ([R07](../research/runner-noise.md#6-campaña-r07-20-jobs)) | Alta | Alto | A/B intercalado en el mismo job, umbral de efecto mínimo medido | [#17](https://github.com/clevervi/Umbral/issues/17) |
| Conflictos de dependencias entre motores (NumPy, Python) | Media | Medio | Extras separados, entornos aislados por motor en CI | [#12](https://github.com/clevervi/Umbral/issues/12), [#14](https://github.com/clevervi/Umbral/issues/14) |
| Mantenimiento irregular de un motor (p. ej. qsim) | Media | Medio | Adaptadores desacoplados; ningún experimento depende de un motor concreto | [#4](https://github.com/clevervi/Umbral/issues/4) |
| GitHub cambia límites o precios de Actions | Baja-Media | Alto | Detección de recursos en ejecución; solo runners estándar en repo público; revisar changelog en cada release | [#11](https://github.com/clevervi/Umbral/issues/11) |
| Cron desactivado por inactividad (60 días) | Alta | Bajo | `workflow_dispatch` en todos los programados | [#55](https://github.com/clevervi/Umbral/issues/55) |
| PRs creados con `GITHUB_TOKEN` no disparan CI | Cierta | Medio | Validación dentro del propio autotune + re-ejecución manual de CI | [#57](https://github.com/clevervi/Umbral/issues/57) |
| Ejecución de código no confiable de forks con permisos | Baja | Crítico | `pull_request` sin secretos, prohibido `pull_request_target`, zizmor | [#64](https://github.com/clevervi/Umbral/issues/64) |
| Optimizador degenera en cambios arbitrarios | Baja | Alto | Allowlist de rutas, diff verificado, revisión humana, sin auto-merge | [UMBRAL-0007](../decisions/UMBRAL-0007-autoevolucion-controlada.md) |
| Interpretación sensacionalista (p. ej. "UMBRAL rompe Bitcoin") | Media | Alto | Taxonomía de evidencia obligatoria, límites éticos, lenguaje revisado | [UMBRAL-0008](../decisions/UMBRAL-0008-alcance-cientifico-y-etica.md) |
| Crecimiento del repositorio por resultados | Media | Medio | Política de almacenamiento y compactación | [#45](https://github.com/clevervi/Umbral/issues/45) |
| Gasto accidental en una instancia de pago de IBM Quantum | Baja | Crítico | Barrera económica sin fallback (plan `open`, `pricing_type` `free`, `us-east`, instancia explícita), pruebas que comprueban que no se envía nada si falla | [#84](https://github.com/clevervi/Umbral/issues/84) |
| Cuota de QPU agotada (≈ 10 min / 28 días) o colas largas | Alta | Medio | Comprobación de cuota antes de enviar, shots y `max_execution_time` acotados, sin reintentos; ID persistido y `recover` | [#85](https://github.com/clevervi/Umbral/issues/85), [#86](https://github.com/clevervi/Umbral/issues/86) |
| Filtración de la API key de IBM Quantum | Baja | Alto | Solo en Environment protegido; enmascarada en `repr`, errores y registros; procedimiento de revocación | [SECURITY](../../SECURITY.md), [#86](https://github.com/clevervi/Umbral/issues/86) |
| IBM cambia el Open Plan o la API de `qiskit-ibm-runtime` | Media | Medio | La barrera falla cerrada; versión mínima fijada en el extra `ibm`; Dependabot | [UMBRAL-0012](../decisions/UMBRAL-0012-hardware-fisico-como-objetivo.md) |
| El ruido del hardware borra la señal de circuitos profundos (QPE, ECDLP) | Alta | Medio | Medir y publicar la degradación como resultado; nunca extrapolar a tamaños criptográficos | [#89](https://github.com/clevervi/Umbral/issues/89), [#91](https://github.com/clevervi/Umbral/issues/91) |
| Project board y ajustes de Actions requieren acción manual | Cierta | Bajo | Pasos documentados para el propietario | [#20](https://github.com/clevervi/Umbral/issues/20), [#21](https://github.com/clevervi/Umbral/issues/21) |

**Costes potenciales ocultos (todos evitados por diseño):** larger runners y runners con GPU (de pago); planes de pago de IBM Quantum (Pay-As-You-Go, Flex, Premium), bloqueados por la barrera económica; almacenamiento de artefactos por encima de la cuota en repos privados (el repo debe seguir siendo público); publicación en PyPI con tokens (se usaría Trusted Publishing OIDC si se decide); cualquier API de modelos de IA (excluida: la autooptimización no usa LLMs).

## 6. Investigación futura (fuera del alcance actual)

- Agentes LLM *open-weight* como módulo experimental opcional, ejecutado solo si cabe en el runner estándar y sin que la plataforma dependa de él. Requiere su propio Issue de investigación y registro de decisión antes de cualquier implementación.
- Kernels C++ propios solo tras demostrar un cuello de botella en código de UMBRAL.
