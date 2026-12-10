# Changelog

Formato basado en [Keep a Changelog](https://keepachangelog.com/es-ES/1.1.0/). Versionado [SemVer](https://semver.org/lang/es/) a partir de la primera release ([#65](https://github.com/clevervi/Umbral/issues/65)).

## [Sin publicar]

### Añadido
- Planificación inicial: arquitectura, matriz tecnológica, fundamentos científicos, metodología y roadmap.
- Registros de decisión UMBRAL-0001 a UMBRAL-0009.
- Plantillas de Issues y PR, Dependabot y workflow de higiene `ci.yml` (auditoría de workflows).
- Paquete `umbral` instalable con `uv` (`uv_build`, layout `src/`), CLI `umbral --version`, configuración de Ruff, Pyright y pytest, y job `package` en CI ([#18](https://github.com/clevervi/Umbral/issues/18)).
- Sonda de entorno del runner: `scripts/probe_runner.py` (solo stdlib), workflow manual `probe.yml` e informe `docs/research/runner-probe.md` ([#11](https://github.com/clevervi/Umbral/issues/11)).
- Matriz de instalación de motores: workflow manual `install-matrix.yml`, `scripts/install_matrix.py` y prueba GHZ por motor `scripts/engine_smoke.py` ([#12](https://github.com/clevervi/Umbral/issues/12)).
- UMBRAL-0010: Python 3.12–3.14 (CI de PR en 3.12 y 3.14) y extras `qsim`, `aer`, `stim`, `tn` probados en entorno limpio por `install-matrix` ([#14](https://github.com/clevervi/Umbral/issues/14)).
- CI completo: jobs `lint`, `types`, `test` (Python 3.12 y 3.14) y `workflow-audit`, `uv lock --check` y caché de uv que solo se guarda en `main` ([#19](https://github.com/clevervi/Umbral/issues/19)).
- Documentada la configuración del repositorio: protección de `main` con los 5 checks requeridos, sin excepciones para administradores, permisos de Actions en lectura y ajustes de seguridad ([#20](https://github.com/clevervi/Umbral/issues/20)).
- Contratos del Core en `umbral.core.contracts` (`EngineAdapter`, `Experiment`, `Capability`, `EngineOutput`, `Result`…) con invariantes validadas y test de arquitectura que impide imports de motores en `umbral.core` ([#23](https://github.com/clevervi/Umbral/issues/23)).
- Esquema `result.v1` (JSON Schema 2020-12) empaquetado en `umbral/core/schemas/` y validador `umbral.core.validation` con serialización canónica, fixtures válidos/inválidos y round-trip con Hypothesis; `jsonschema` pasa a ser dependencia del Core ([#24](https://github.com/clevervi/Umbral/issues/24)).
- Semillas jerárquicas reproducibles (raíz → experimento → repetición → componente, BLAKE2b, solo stdlib) y `run_id` UUIDv7 en `umbral.core.seeding`, con property tests de determinismo e independencia ([#25](https://github.com/clevervi/Umbral/issues/25)).
- IR de circuitos `umbral.engines.ir` (UMBRAL-0011) con 25 puertas, exportación/importación OpenQASM 2/3, unitario de referencia con NumPy y property test de ida y vuelta; NumPy pasa a ser dependencia del paquete fuera del Core ([#29](https://github.com/clevervi/Umbral/issues/29)).
- Base de adaptadores `umbral.engines.base` (comprobación de memoria antes de ejecutar, errores uniformes) y registro de motores con import perezoso; motor de referencia statevector NumPy `umbral.engines.reference` contrastado con el unitario de #29 y, si está instalado, con Qiskit ([#30](https://github.com/clevervi/Umbral/issues/30)).
- Suite de conformidad de motores `tests/correctness/test_conformance.py`, parametrizada por motor disponible, con casos analíticos en `umbral.engines.conformance` (Bell, GHZ, QFT, QFT², Grover, Clifford aleatorios), tolerancias por precisión, test χ² con α = 1e-4 y workflow manual `conformance.yml` con todos los extras ([#31](https://github.com/clevervi/Umbral/issues/31)).
- Adaptador qsim `umbral.engines.qsim` (extra `qsim`, complex64) con `cpu_threads` y `max_fused_gate_size` como parámetros optimizables; utilidades statevector comunes en `umbral.engines.statevector`; la suite de conformidad usa la mejor precisión de cada motor ([#32](https://github.com/clevervi/Umbral/issues/32)).
- Adaptador Qiskit Aer `umbral.engines.aer` (extra `aer`) con métodos `statevector`, `mps` y `stabilizer`; el stabilizer rechaza circuitos no Clifford con `UnsupportedCircuitError`. La suite de conformidad se parametriza por motor, método y precisión ([#33](https://github.com/clevervi/Umbral/issues/33)).
- UMBRAL-0012: el hardware cuántico físico (QPU) pasa a ser el objetivo principal y los simuladores, herramientas auxiliares; enmienda parcial de UMBRAL-0005 (una credencial de IBM Quantum en un Environment protegido) y UMBRAL-0006; nueva clase de evidencia `hardware_measured`; milestone M10 con el Epic [#81](https://github.com/clevervi/Umbral/issues/81) y nuevo camino crítico en el roadmap ([#82](https://github.com/clevervi/Umbral/issues/82)).
- Contrato `QPUProvider` en `umbral.core.hardware` (backends que no admiten simuladores, errores con código de salida, `assess_evidence` con 7 comprobaciones de procedencia) y registro `hardware_run.v1` con su validador; `Result` rechaza `result_kind="hardware"` ([#83](https://github.com/clevervi/Umbral/issues/83)).
- Adaptador IBM Quantum `umbral.hardware.ibm` (extra `ibm`, `qiskit-ibm-runtime` ≥ 0.52.1) con barrera económica sin fallback (solo Open Plan gratuito en `us-east`, instancia explícita, cuota suficiente), credenciales solo desde el entorno y enmascaradas, y exclusión de simuladores, mocks y backends falsos; job de CI `hardware-sdk` con el SDK real sin red ([#84](https://github.com/clevervi/Umbral/issues/84)).
- Ciclo de vida de jobs de hardware `umbral.hardware.lifecycle` (ID persistido antes de esperar, timeouts sin error, recuperación con solo el ID) y CLI `umbral qpu` ([#85](https://github.com/clevervi/Umbral/issues/85)).
- Workflow manual `qpu.yml` con Environment protegido `ibm-quantum-open` y guía `docs/operations/qpu-activation.md` ([#86](https://github.com/clevervi/Umbral/issues/86)).
- Experimento `ghz.v1` (Bell y GHZ) en `umbral.research.entanglement`, lista cerrada de experimentos de QPU, validación (variación total, fidelidad de Hellinger, IC de Wilson) e informe Markdown que separa `hardware_measured` de `simulated` ([#87](https://github.com/clevervi/Umbral/issues/87)).
- Labels, Milestones M0–M9 y 65 Issues (10 Epics + 55 tareas) en GitHub.
