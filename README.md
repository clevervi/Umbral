# UMBRAL

Laboratorio público y reproducible para investigar computación cuántica **en procesadores cuánticos físicos (QPU)** y su relación con la criptografía. Los simuladores clásicos son herramientas auxiliares: validan circuitos, dan la distribución ideal y estiman recursos antes de gastar tiempo de QPU ([UMBRAL-0012](docs/decisions/UMBRAL-0012-hardware-fisico-como-objetivo.md)). Todo se orquesta desde GitHub Actions y el acceso a QPU usa solo el plan gratuito IBM Quantum Open Plan.

> **Estado: núcleo, motores de simulación y flujo de hardware implementados. Nueve ejecuciones físicas publicadas con evidencia `hardware_measured`: Bell y GHZ de hasta 8 qubits en `ibm_marrakesh` e `ibm_kingston`, cuatro de ellas con mitigación de lectura M3 en el mismo job. La sexta certifica entrelazamiento genuino de 2, 3, 5 y 8 qubits por oscilaciones de paridad, con fidelidad GHZ de 8 qubits 0,797 [0,781, 0,812] en bruto. La séptima mide la QFT inversa y la estimación de fase de 2 a 4 qubits sin mitigación: los 24 circuitos dan la fase correcta, y el límite práctico en esos qubits es de unas 80 puertas `cz`. La octava ejecuta el ECDLP de juguete con etiquetas compactas: hay señal sobre el azar en cinco de los seis circuitos del veredicto, hasta 122 `cz`, y el veredicto queda `inconclusive`. La novena mide piezas de aritmética reversible plegadas por evaluación parcial (120 y 65 `cz`): los 6 circuitos dan la cadena exacta muy por encima del azar y el veredicto es `pass` ([ejecuciones en QPU](docs/research/hardware-runs.md)).** Lo siguiente es la progresión criptográfica en hardware. El trabajo se sigue en los [Issues](https://github.com/clevervi/Umbral/issues) y los [Milestones](https://github.com/clevervi/Umbral/milestones).

## Qué es y qué no es

| Es | No es |
|---|---|
| Un laboratorio que ejecuta circuitos en QPU físicas y los contrasta con su referencia ideal simulada | Una colección de ejemplos sueltos |
| Un registro de cada ejecución física con la prueba de dónde se ejecutó (`hardware_measured`) | Un simulador presentado como hardware |
| Un sistema que busca configuraciones mejores y las propone mediante Pull Requests con evidencia | Un sistema que se modifica a sí mismo sin revisión humana |
| Investigación criptográfica con **instancias de juguete y datos sintéticos** | Una herramienta de ataque a claves, monederos o fondos reales |
| Coste cero: runners públicos de GitHub y solo IBM Quantum Open Plan, con una barrera que aborta ante cualquier instancia de pago | Algo que dependa de GPU de pago, planes de pago de QPU o el ordenador de alguien |

## Principios

1. **Un único repositorio.** Todo (código, docs, benchmarks, decisiones) vive aquí.
2. **Evidencia antes que afirmaciones.** Cada resultado se clasifica como *medido en hardware* (`hardware_measured`), *publicado*, *reproducido*, *simulado*, *estimado* o *hipótesis* ([METHODOLOGY](docs/methodology/METHODOLOGY.md)); los datos de hardware nunca se mezclan con los simulados sin etiquetarlos.
3. **Ejecución remota.** Experimentos y pruebas corren en GitHub Actions; las ejecuciones en QPU, solo con el workflow manual `qpu.yml` y autorización del propietario. Nunca en equipos personales.
4. **Una sola credencial, protegida.** La API key de IBM Quantum vive solo en un GitHub Environment protegido; nunca en código, configuración, logs ni artefactos. Sin ella, el flujo de QPU indica `not_configured` y el CI ordinario sigue funcionando.
5. **Evolución controlada.** El optimizador solo propone cambios en archivos de configuración permitidos y siempre mediante PR; nunca fusiona por sí mismo ([UMBRAL-0007](docs/decisions/UMBRAL-0007-autoevolucion-controlada.md)).

## Documentación (una fuente de verdad por tema)

| Documento | Contenido |
|---|---|
| [ARCHITECTURE](docs/architecture/ARCHITECTURE.md) | Módulos, contratos, flujo de datos, workflows y modelo de permisos |
| [TECHNOLOGY_MATRIX](docs/research/TECHNOLOGY_MATRIX.md) | Comparativa de motores, herramientas e infraestructura, con fuentes |
| [SCIENTIFIC_BACKGROUND](docs/research/SCIENTIFIC_BACKGROUND.md) | Algoritmos, QEC, redes tensoriales, PQC, Bitcoin y estimaciones publicadas |
| [Búsqueda de orden de Shor](docs/research/shor-order-finding.md) | Circuito genérico, teoría, casos y recursos del experimento `shor_order.v1` en simulación |
| [QFT inversa y estimación de fase](docs/research/qft-phase-estimation.md) | Circuitos, criterio, recursos y procedimiento del experimento de QPU `qft_qpe.v1` |
| [Logaritmo discreto sintético](docs/research/discrete-log.md) | Circuito genérico, verificación clásica, teoría, casos y recursos del experimento `discrete_log.v1` en simulación |
| [ECDLP de juguete](docs/research/ecdlp-toy.md) | Curvas sintéticas, baselines clásicos, circuito de Shor por tabla e informe de escalado frente a log₂ p del experimento `ecdlp_toy.v1` |
| [Aritmética modular reversible](docs/research/reversible-arithmetic.md) | Suma, multiplicación, inversión módulo p y suma de puntos controlada con Toffoli, sin tablas, validadas contra la aritmética clásica y contadas hasta 256 bits; fracción de caminos excepcionales en curvas pequeñas; algoritmo de Shor completo hasta 256 bits frente a la literatura |
| [Brecha hasta secp256k1](docs/research/secp256k1-gap.md) | Curva de recursos de Shor frente a log₂ p hasta 256 bits, estimaciones publicadas, modelo de código de superficie y brecha con lo medido en QPU |
| [Amenaza cuántica a Bitcoin](docs/research/bitcoin-quantum-threat.md) | Exposición de claves públicas (reutilización y Taproot *key-path*), estado verificado de BIP-360 (`P2MR`), estimaciones publicadas y contraste con la evidencia de UMBRAL |
| [Clases de error de la ejecución 7](docs/research/noise-error-classes.md) | Qué publica IBM por clase de error (dos qubits, un qubit, SPAM, reposo) en los qubits de la ejecución 7, con el campo de origen de cada cifra y λ por clase y circuito |
| [METHODOLOGY](docs/methodology/METHODOLOGY.md) | Protocolo experimental, benchmarks, pruebas y criterios de aceptación |
| [RESEARCH_ROADMAP](docs/roadmap/RESEARCH_ROADMAP.md) | Milestones, grafo de dependencias, riesgos y primera tarea |
| [Registros de decisión UMBRAL](docs/decisions/README.md) | Decisiones arquitectónicas `UMBRAL-NNNN` |
| [Activación de la QPU](docs/operations/qpu-activation.md) | Cómo configurar la credencial de IBM Quantum y lanzar una ejecución física |
| [Dashboard estático](https://clevervi.github.io/Umbral/) | Panel público consolidado en GitHub Pages generado por `report.yml` ([#61](https://github.com/clevervi/Umbral/issues/61)) |
| [CONTRIBUTING](CONTRIBUTING.md) · [SECURITY](SECURITY.md) · [CHANGELOG](CHANGELOG.md) | Colaboración, seguridad y cambios publicados |

## Estado por milestone

| Milestone | Estado |
|---|---|
| [M0 — Investigación y especificación](https://github.com/clevervi/Umbral/milestone/1) | Investigación documental hecha; verificación empírica pendiente |
| [M1 — Gobernanza y estructura](https://github.com/clevervi/Umbral/milestone/2) | Completado: CI, protección de `main` y seguridad automatizada (`security.yml`, [#22](https://github.com/clevervi/Umbral/issues/22)) |
| [M2 — Core y contratos](https://github.com/clevervi/Umbral/milestone/3) | Completado: contratos, `result.v1`, semillas, entorno `environment.v1`, catálogo/ciclo de vida y CLI `umbral` ([#23](https://github.com/clevervi/Umbral/issues/23)–[#28](https://github.com/clevervi/Umbral/issues/28)) |
| [M3 — Motores](https://github.com/clevervi/Umbral/milestone/4) | IR, referencia, conformidad, `qsim`, `aer`, `stim` ([#34](https://github.com/clevervi/Umbral/issues/34)), `tn` (`quimb` + `cotengra`, [#35](https://github.com/clevervi/Umbral/issues/35)) y selector por reglas ([#37](https://github.com/clevervi/Umbral/issues/37)) listos; evaluación CUDA-Q ([#36](https://github.com/clevervi/Umbral/issues/36)) pendiente |
| [M10 — Hardware cuántico físico](https://github.com/clevervi/Umbral/milestone/11) | Contrato `QPUProvider`, adaptador IBM con barrera económica, ciclo de vida del job, `qpu.yml` y Bell/GHZ implementados; varios circuitos por job, estimación de coste antes del envío, mitigación de lectura M3, hasta 4096 shots por circuito y predicción con ruido antes de enviar; etapa de 8 qubits (`ghz8`) aprobada con su predicción ([predicciones](docs/research/noise-predictions.md)); fidelidad GHZ por oscilaciones de paridad (`ghz_parity`, n = 2, 3, 5 y 8) medida en QPU, con entrelazamiento genuino certificado hasta 8 qubits ([#104](https://github.com/clevervi/Umbral/issues/104)); nueve ejecuciones `hardware_measured` publicadas ([ejecuciones](docs/research/hardware-runs.md)); QFT inversa y estimación de fase (`qft_qpe`, 24 circuitos) medidas en QPU, con P(estimación correcta) de 0,98 a 0,71 según la familia y un límite práctico de unas 80 `cz` ([#89](https://github.com/clevervi/Umbral/issues/89), [QFT y QPE](docs/research/qft-phase-estimation.md)); logaritmo discreto sintético verificado en simulación con tres motores, sin ejecución en QPU por su profundidad ([#90](https://github.com/clevervi/Umbral/issues/90), [logaritmo discreto](docs/research/discrete-log.md)); ECDLP de juguete con etiquetas compactas (`ecdlp_toy`, 10 circuitos de 4 a 7 qubits) medido en QPU: señal sobre el azar en cinco de los seis circuitos del veredicto, que queda `inconclusive` ([#91](https://github.com/clevervi/Umbral/issues/91), [ECDLP de juguete](docs/research/ecdlp-toy.md)); duplicación modular plegada (120 `cz`) y suma de 2 bits (`reversible_pieces`) medidas en QPU con veredicto `pass` ([#135](https://github.com/clevervi/Umbral/issues/135), [aritmética reversible](docs/research/reversible-arithmetic.md#en-qpu-evaluación-parcial-135)) |
| [M4 — Experimentos científicos](https://github.com/clevervi/Umbral/milestone/5) | Oráculos de aritmética modular listos; búsqueda de orden de Shor con exponenciación modular genérica verificada en simulación con tres motores ([#39](https://github.com/clevervi/Umbral/issues/39), [búsqueda de orden](docs/research/shor-order-finding.md)); ECDLP de juguete con baselines clásicos, circuito de Shor por tabla verificado en simulación e informe de escalado frente a log₂ p ([#41](https://github.com/clevervi/Umbral/issues/41), [ECDLP de juguete](docs/research/ecdlp-toy.md)); aritmética modular reversible, inversión y suma de puntos controlada sin tablas, validadas hasta 256 bits ([#132](https://github.com/clevervi/Umbral/issues/132)–[#134](https://github.com/clevervi/Umbral/issues/134), [aritmética reversible](docs/research/reversible-arithmetic.md)); Grover, QEC y redes tensoriales pendientes |
| [M5 — Benchmarks y estimación de recursos](https://github.com/clevervi/Umbral/milestone/6) | Completado: recursos lógicos ECDLP 256 bits ([#47](https://github.com/clevervi/Umbral/issues/47)), motor `umbral bench` ([#44](https://github.com/clevervi/Umbral/issues/44)), comparación A/B intercalada ([#46](https://github.com/clevervi/Umbral/issues/46)) y [UMBRAL-0013](docs/decisions/UMBRAL-0013-almacenamiento-baselines-e-historial.md) ([#45](https://github.com/clevervi/Umbral/issues/45)) |
| M6–M7 | M6 planificado; en M7 listos `research.yml` ([#54](https://github.com/clevervi/Umbral/issues/54)), `nightly.yml` ([#55](https://github.com/clevervi/Umbral/issues/55)) y `benchmark.yml` ([#56](https://github.com/clevervi/Umbral/issues/56)) |
| [M8 — Informes y dashboard](https://github.com/clevervi/Umbral/milestone/9) | Completado: `umbral report` MD/CSV/JSON ([#59](https://github.com/clevervi/Umbral/issues/59)), gráficos SVG con incertidumbre ([#60](https://github.com/clevervi/Umbral/issues/60)) y `report.yml` + [dashboard estático](https://clevervi.github.io/Umbral/) ([#61](https://github.com/clevervi/Umbral/issues/61)) |
| [M9 — Seguridad, estabilización y releases](https://github.com/clevervi/Umbral/milestone/10) | Nota sobre la amenaza cuántica a Bitcoin publicada ([#63](https://github.com/clevervi/Umbral/issues/63), [amenaza cuántica a Bitcoin](docs/research/bitcoin-quantum-threat.md)); benchmarks PQC ([#62](https://github.com/clevervi/Umbral/issues/62)), modelo de amenazas ([#64](https://github.com/clevervi/Umbral/issues/64)) y release ([#65](https://github.com/clevervi/Umbral/issues/65)) pendientes |

## Licencia

[Apache-2.0](LICENSE) ([UMBRAL-0009](docs/decisions/UMBRAL-0009-licencia.md)).
