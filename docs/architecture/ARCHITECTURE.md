# Arquitectura de UMBRAL

Estado: **vigente (`v0.1.0`)**. Las caracterizaciones empíricas de runners públicos ([#11](https://github.com/clevervi/Umbral/issues/11), [#13](https://github.com/clevervi/Umbral/issues/13), [#17](https://github.com/clevervi/Umbral/issues/17)) permanecen abiertas en M0.
Objetivo principal: ejecución en QPU físicas, con los simuladores como herramientas auxiliares ([UMBRAL-0012](../decisions/UMBRAL-0012-hardware-fisico-como-objetivo.md)).
Decisiones de soporte: [UMBRAL-0002](../decisions/UMBRAL-0002-monolito-modular.md) (monolito modular), [UMBRAL-0004](../decisions/UMBRAL-0004-motores-como-adaptadores-opcionales.md) (motores opcionales), [UMBRAL-0005](../decisions/UMBRAL-0005-github-actions-y-permisos.md) (Actions y permisos), [UMBRAL-0006](../decisions/UMBRAL-0006-contrato-de-resultados.md) (contrato de resultados), [UMBRAL-0007](../decisions/UMBRAL-0007-autoevolucion-controlada.md) (autoevolución).

## 1. Objetivos y restricciones

| Restricción | Consecuencia arquitectónica |
|---|---|
| Evidencia principal de hardware físico | Contrato `QPUProvider` separado de los motores de simulación; registro `hardware_run` con prueba de procedencia |
| Coste cero | Runners estándar de GitHub; QPU solo con IBM Quantum Open Plan y una barrera que aborta antes de enviar ante cualquier instancia de pago |
| Una sola credencial personal | La API key de IBM Quantum solo en el Environment protegido de `qpu.yml`; el resto se orquesta con `GITHUB_TOKEN` y el CI no la necesita |
| Cuota de QPU mínima (≈ 10 min / 28 días) | Ejecución solo manual, lista cerrada de experimentos, shots y tiempo máximo acotados; sin reintentos ni ejecuciones programadas |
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
    subgraph Hardware["hardware — QPU físicas"]
        prov[QPUProvider<br/>ibm]
        barrier[barrera económica]
        life[ciclo de vida del job]
        hval[validación + informe]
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
    Hardware --> contracts
    Hardware --> Research
    Hardware -. referencia ideal .-> ref
    CLI --> Hardware
    Bench --> Core
    Bench --> Engines
    Opt --> Bench
    Auto --> Opt & Bench & Rep
    Rep --> validation
```
\* CUDA-Q no se integra: con el target `qpp-cpu` es más lento que qsim y Aer ([#36](https://github.com/clevervi/Umbral/issues/36), [UMBRAL-0017](../decisions/UMBRAL-0017-cuda-q-en-cpu.md)).

### Responsabilidades y reglas de dependencia

| Paquete | Responsabilidad | Puede importar |
|---|---|---|
| `umbral.core` | Contratos (incluido `QPUProvider` y `hardware_run`), registro, configuración, semillas, entorno, validación, ciclo de vida | stdlib, `jsonschema` |
| `umbral.engines` | IR ([UMBRAL-0011](../decisions/UMBRAL-0011-ir-de-circuitos.md)), OpenQASM, adaptadores, detección de capacidades, selección de backend | `core`, NumPy; cada motor solo dentro de su adaptador y con import perezoso |
| `umbral.research` | Definición de experimentos, su validación matemática y oráculos clásicos exactos (`research.arithmetic`: aritmética modular, fracciones continuas y F_p) | `core`, `engines.ir` (nunca un motor concreto ni un proveedor de QPU) |
| `umbral.hardware` | Proveedores de QPU, barrera económica, ciclo de vida de jobs remotos, validación frente a la referencia, informes y CLI `umbral qpu` | `core`, `engines.ir`, `engines.reference`, `research`; cada SDK de proveedor solo dentro de su módulo y con import perezoso |
| `umbral.benchmarking` | Medición, estadística, comparación, historial | `core`, `engines` (vía registro) |
| `umbral.optimization` | Espacios de búsqueda, buscadores, base de conocimiento | `core`, `benchmarking` |
| `umbral.automation` | Generar diffs allowlisted, cuerpos de PR/Issue | todos menos `reporting` interno |
| `umbral.reporting` | Informes y gráficos a partir de resultados validados | `core` |

Un test de arquitectura ([`tests/architecture`](../../tests/architecture/test_core_imports.py), [#23](https://github.com/clevervi/Umbral/issues/23)) falla si `umbral.core` importa algo fuera de la stdlib y `jsonschema`, también en imports perezosos, si `umbral.engines` o `umbral.research` importan `umbral.hardware`, o si un SDK de proveedor se importa fuera de su adaptador.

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

### Catálogo de experimentos, configuración y ciclo de vida del Core

[`umbral.core.registry`](../../src/umbral/core/registry.py), [`umbral.core.config`](../../src/umbral/core/config.py) y [`umbral.core.lifecycle`](../../src/umbral/core/lifecycle.py) ([#27](https://github.com/clevervi/Umbral/issues/27)) gestionan el registro declarativo, la configuración en TOML (`tomllib` de la stdlib) y la máquina de estados del Core sin importar motores:

- `ExperimentRegistry` registra experimentos por instancia, factoría, ruta perezosa `"modulo:Clase"` o *entry points* del grupo `umbral.experiments` (`default_registry()` declara `shor_order.v1`, `discrete_log.v1`, `ecdlp_toy.v1`, `grover.v1` y `tensor_networks.v1` sin importarlos hasta `get()`).
- `loads_experiment_config`, `load_experiment_config` y `load_experiments_dir` leen ficheros `experiments/*.toml` (tanto catálogos `[[case]]` como ejecuciones con `[params]` y `[execution]`); `validate_parameters` valida los parámetros contra `Experiment.parameters_schema()` (JSON Schema 2020-12).
- `LifecycleRun` y `run_experiment` aplican las transiciones `declared → validated → running → completed | failed | skipped`: un experimento o conjunto de parámetros inválido falla en la fase `validated` sin construir ni ejecutar en el motor, un fallo del motor deja estado `failed` con `FailureCause` serializable en JSON y toda ejecución completada valida su `Result` contra `result.v1`.
- [`umbral.core.environment`](../../src/umbral/core/environment.py) ([#26](https://github.com/clevervi/Umbral/issues/26)) captura commit Git (`sha`, `branch`, `dirty`), versiones de paquetes instalados sin importarlos (`TRACKED_PACKAGES`), Python, SO, CPU/flags SIMD y RAM (reutilizando los parsers de la sonda R01) y únicamente la *allowlist* explícita `ALLOWED_ENV_VARS` de GitHub Actions (`None` fuera de Actions), en formato `environment.v1` validado por `result.v1.schema.json` y con `memory_available_bytes` para `umbral.engines.base`.
- CLI unificada ([`umbral.cli`](../../src/umbral/cli.py), [`umbral.__main__`](../../src/umbral/__main__.py), [#28](https://github.com/clevervi/Umbral/issues/28), [#44](https://github.com/clevervi/Umbral/issues/44), [#49](https://github.com/clevervi/Umbral/issues/49), [#59](https://github.com/clevervi/Umbral/issues/59)): `umbral list | validate | run | bench | report | tune` (con `argparse` de la stdlib, junto a `umbral qpu`). `umbral run <exp> --seed N --out dir` ejecuta el ciclo de vida del Core capturando `environment.v1` y escribe `<run_id>.result.json` validado contra `result.v1.schema.json` (o `<run_id>.lifecycle.json` si falla/omite); `umbral bench` mide warmup, repeticiones, tiempo (`perf_counter_ns`), CPU, RSS pico en subproceso aislado, métricas de circuito y resumen estadístico (mediana, IQR, IC 95 % bootstrap, [`umbral.benchmarking`](../../src/umbral/benchmarking/__init__.py)), [`umbral.benchmarking.compare`](../../src/umbral/benchmarking/compare.py) ([#46](https://github.com/clevervi/Umbral/issues/46)) implementa la comparación A/B intercalada en el mismo job (Mann-Whitney U, tamaño de efecto relativo con IC bootstrap y delta de Cliff, control de entorno y corrección), [`umbral.benchmarking.storage`](../../src/umbral/benchmarking/storage.py) + [`scripts/compact_history.py`](../../scripts/compact_history.py) ([UMBRAL-0013](../decisions/UMBRAL-0013-almacenamiento-baselines-e-historial.md), [#45](https://github.com/clevervi/Umbral/issues/45)) gestionan baselines curados en `benchmarks/baselines/`, el historial JSONL/CSV en la rama huérfana `data`, la compactación a 90 días y el presupuesto anual `< 100 MiB`, `umbral report` ([`umbral.reporting`](../../src/umbral/reporting/__init__.py), solo `umbral.core` + stdlib) genera informes trazables por `run_id` en Markdown, CSV y JSON separando `hardware`, `simulated` y `theoretical`, gráficos comparativos estáticos en SVG con barras de error y metadatos ([`umbral.reporting.plots`](../../src/umbral/reporting/plots.py), [#60](https://github.com/clevervi/Umbral/issues/60), opción `--plots`) y dashboard estático (`--format dashboard`, [#61](https://github.com/clevervi/Umbral/issues/61)), y `umbral tune` ([`umbral.optimization.harness`](../../src/umbral/optimization/harness.py), [`umbral.optimization.bayesian`](../../src/umbral/optimization/bayesian.py), [`umbral.optimization.evolutionary`](../../src/umbral/optimization/evolutionary.py), [#49](https://github.com/clevervi/Umbral/issues/49), [#50](https://github.com/clevervi/Umbral/issues/50), [#51](https://github.com/clevervi/Umbral/issues/51), [UMBRAL-0015](../decisions/UMBRAL-0015-optimizacion-bayesiana-tpe-nativa.md)) ejecuta búsqueda reproducible por semilla y presupuesto (`random_search`, `tpe_search` y `nsga2_search` multiobjetivo nativos sin dependencias externas) persistiendo ensayos en JSONL y frentes de Pareto en JSON. Códigos de salida: `0` éxito (`pass`), `1` fallo de ejecución, `2` uso/argumentos, `3` validación fallida, `4` veredicto `fail`/`inconclusive`, `5` omitido (`skipped`).

### Adaptadores y registro de motores

[`umbral.engines.base`](../../src/umbral/engines/base.py) ([#30](https://github.com/clevervi/Umbral/issues/30)) implementa `EngineAdapter` con el flujo común: `BaseAdapter.run` comprueba disponibilidad, método, precisión y memoria (`estimate`, con un presupuesto del 80 % de la memoria disponible o un límite explícito) **antes** de llamar a `_execute`. Los fallos son subclases de `EngineError` (`EngineUnavailableError`, `UnsupportedCircuitError`, `CapacityExceededError`) con el nombre del motor en el mensaje. `EngineRegistry` guarda cada adaptador como `"modulo:Clase"` más los módulos que requiere, y comprueba la disponibilidad con `importlib.util.find_spec` sin importar nada: un extra que falta se reporta como no disponible.

Adaptadores registrados en `default_registry()`:

| Motor | Módulo | Extra | Métodos | Precisión | Parámetros optimizables |
|---|---|---|---|---|---|
| `reference` | [`umbral.engines.reference`](../../src/umbral/engines/reference.py) | — | statevector | complex64, complex128 | — |
| `aer` | [`umbral.engines.aer`](../../src/umbral/engines/aer.py) ([#33](https://github.com/clevervi/Umbral/issues/33)) | `aer` | statevector, mps, stabilizer (solo Clifford: si no, `UnsupportedCircuitError`) | complex64, complex128 | — |
| `qsim` | [`umbral.engines.qsim`](../../src/umbral/engines/qsim.py) ([#32](https://github.com/clevervi/Umbral/issues/32)) | `qsim` | statevector | complex64 | `cpu_threads`, `max_fused_gate_size` (`TUNABLE_PARAMETERS`) |
| `stim` | [`umbral.engines.stim`](../../src/umbral/engines/stim.py) ([#34](https://github.com/clevervi/Umbral/issues/34)) | `stim` | stabilizer (solo Clifford; con `shots` escala polinómicamente y admite medidas intermedias, `Reset` y muestreo de detectores QEC) | complex128 | — |
| `tn` | [`umbral.engines.tn`](../../src/umbral/engines/tn.py) ([#35](https://github.com/clevervi/Umbral/issues/35)) | `tn` (`quimb`, `cotengra`) | mps (con `MPSTruncationReport`: fidelidad estimada y error de truncamiento), tn-contract (y amplitudes individuales) | complex64, complex128 | `optimizer`, `max_bond` (`TUNABLE_PARAMETERS`) |

Selección de backend basada en reglas ([`umbral.engines.selection`](../../src/umbral/engines/selection.py), [`selection_rules.toml`](../../src/umbral/engines/selection_rules.toml), [#37](https://github.com/clevervi/Umbral/issues/37)): evalúa determinísticamente una tabla declarativa en TOML según qubits, profundidad, propiedad Clifford, `shots`, capacidades y presupuesto de memoria (`available_memory_bytes(env)` × 0,8 o límite explícito). Los máximos de qubits por regla y modo (exacto o con muestreo) y la memoria por estado de cada motor ([`umbral.engines.memory`](../../src/umbral/engines/memory.py)) salen de la campaña del techo de qubits ([#13](https://github.com/clevervi/Umbral/issues/13), [#204](https://github.com/clevervi/Umbral/issues/204)); por encima de todos los máximos no propone motor. Nunca selecciona un motor que exceda la memoria estimada, serializa siempre `selection_reason` en `Result` y se invoca desde la CLI con `umbral run --engine auto`.

Los motores statevector comparten [`umbral.engines.statevector`](../../src/umbral/engines/statevector.py): solo calculan amplitudes, y ese módulo resuelve resets iniciales, medidas terminales, la proyección sobre bits clásicos y el muestreo con la semilla.

El motor de referencia [`umbral.engines.reference`](../../src/umbral/engines/reference.py) es un statevector NumPy (complex64 o complex128) sin extras, pensado como oráculo de corrección hasta ~20 qubits (límite duro 24). Admite resets iniciales y medidas terminales; sin medidas devuelve cadenas sobre los qubits y con medidas sobre los bits clásicos.

### Hardware cuántico físico ([UMBRAL-0012](../decisions/UMBRAL-0012-hardware-fisico-como-objetivo.md))

Un QPU remoto no es un motor: es asíncrono, espera en cola, consume cuota y su resultado necesita prueba de procedencia. Por eso no implementa `EngineAdapter`, sino su propio contrato en [`umbral.core.hardware`](../../src/umbral/core/hardware.py) ([#83](https://github.com/clevervi/Umbral/issues/83)):

| Contrato | Papel |
|---|---|
| `QPUProvider` (`Protocol`) | `name`, `status()` (`not_configured` / `configured` / `unavailable`), `verify_account()`, `list_backends(min_qubits)`, `compile(circuit, backend)`, `submit(compiled, limits, tags)`, `poll(job_id)`, `fetch(job_id, qubits)`, `cancel(job_id)`, `software_versions()` |
| `AccountCheck` | Plan, tipo de precio, región, huella de la instancia y cuota restante verificados antes de enviar |
| `BackendDescriptor` | Procesador físico (nombre, qubits, versión, tipo de procesador, cola); **no se puede construir con `simulator=True`** |
| `ExecutionLimits`, `CompiledCircuit` | Shots por circuito, tiempo máximo del job, qubits por circuito y circuitos por job; circuito original y transpilado en OpenQASM 3 con su layout físico inicial y final |
| `JobHandle`, `JobSnapshot`, `ProviderResult` | ID remoto, estado normalizado (`queued`, `running`, `done`, `error`, `cancelled`) y resultado con metadatos de procedencia |
| `assess_evidence` | Calcula las 7 comprobaciones de procedencia y la clase `hardware_measured` o `unverified` ([METHODOLOGY §2](../methodology/METHODOLOGY.md#2-clasificación-de-la-evidencia)) |

Errores con código de salida propio: `NotConfiguredError` (3), `PlanNotAllowedError` y `QuotaError` (4, barrera económica), `AuthenticationError`, `BackendSelectionError` y `ProviderError` (5).

Un job lleva todos los circuitos de un experimento, un PUB por circuito, para pagar una sola vez el coste fijo por job ([#96](https://github.com/clevervi/Umbral/issues/96)). `umbral.hardware.lifecycle` compila primero el circuito más ancho e impone el prefijo de su layout inicial a los demás, así que todos usan los mismos qubits físicos; la cuota, el tope de tiempo y la evidencia son del job, y la validación, de cada circuito. El registro de cada ejecución es [`hardware_run.v2.schema.json`](../../src/umbral/core/schemas/hardware_run.v2.schema.json), validado por [`umbral.core.hardware_record`](../../src/umbral/core/hardware_record.py) con las mismas reglas que `result.v1` (JSON canónico, sin `NaN`) más invariantes propias: anchura de las cuentas igual a los bits clásicos, cuentas que suman los shots, resultados de todos los circuitos o de ninguno, `hardware_measured` solo con estado `done`, proveedor, backend, job, cuentas de cada circuito y las 7 comprobaciones verdaderas, una estimación de coste (`cost_estimate`, opcional) coherente con los PUB y shots del job, y una mitigación de lectura (`readout_mitigation`, opcional) con cuentas de calibración de todos los PUB o de ninguno, una matriz por qubit calibrado y cuasiprobabilidades que suman 1, y un análisis mitigado del experimento (`analysis_mitigated`, opcional, [#104](https://github.com/clevervi/Umbral/issues/104)) solo si todos los circuitos están mitigados. Los registros [`hardware_run.v1`](../../src/umbral/core/schemas/hardware_run.v1.schema.json) (un solo circuito) siguen validando y `upgrade_hardware_run` los convierte a v2 sin inventar datos. La calibración del job (`calibration`) es `null`, el objeto libre de los registros publicados o, desde [#140](https://github.com/clevervi/Umbral/issues/140), el formato `noise_calibration.v1`: `job.properties()` normalizado con el contrato de la calibración de las predicciones, más la hora de captura, los errores de dos qubits derivados y la lista de magnitudes que IBM no publica (`not_captured`). La API key nunca forma parte del registro; la instancia se guarda como huella SHA-256 truncada.

Tope de qubits y predicción con ruido ([#102](https://github.com/clevervi/Umbral/issues/102)): cada `HardwareExperiment` declara `max_qubits`. [`umbral.hardware.experiments`](../../src/umbral/hardware/experiments.py) separa `EXPERIMENTS`, cuyo tope es una etapa aprobada (`QUBIT_STAGES` en `limits`), de `CANDIDATES`, que solo admiten `predict`; `execution_limits` rechaza con código 4 un tope sin etapa aprobada, y `submission_limits`, que usan `check-request`, `prepare` y `submit`, rechaza además un experimento marcado `candidate` aunque su etapa esté aprobada, así que un candidato nunca llega a `submit`. Hoy las etapas son 5 y 8 y no hay candidatos: `ghz_parity` ([#104](https://github.com/clevervi/Umbral/issues/104)), `qft_qpe` ([#89](https://github.com/clevervi/Umbral/issues/89)) y `ecdlp_toy` ([#91](https://github.com/clevervi/Umbral/issues/91)) entraron como candidatos y se aprobaron con sus predicciones, en las etapas de 8, 5 y 8. Un experimento puede rechazar la mitigación de lectura (`readout_mitigation=False`, como `qft_qpe` y `ecdlp_toy`), y `submission_limits` rechaza entonces `--mitigation m3` con código 4; cada etapa por encima de 5, y cada candidato aprobado, tiene su predicción publicada en [predicciones con ruido](../research/noise-predictions.md), y `tests/hardware/test_published_predictions.py` la exige y la reproduce. [`umbral.hardware.prediction`](../../src/umbral/hardware/prediction.py) reutiliza la barrera, la elección de backend y la compilación del lote de `lifecycle`, y en vez de enviar pide al proveedor `noise_calibration` (para IBM, `backend.properties(refresh=True)`, sin crear jobs). [`umbral.hardware.calibration`](../../src/umbral/hardware/calibration.py) la convierte a un formato neutro en segundos, sin inventar datos que falten. [`umbral.hardware.noise`](../../src/umbral/hardware/noise.py) construye un `Target` de Qiskit con esos datos sobre los qubits activos y usa `basic_device_gate_errors` de Aer. Simula el QASM 3 transpilado con matriz densidad (`save_probabilities`) y aplica la lectura de cada bit clásico. En los tests coincide a 1e-9 con `NoiseModel.from_backend` de Aer sobre un backend falso del SDK. El registro es [`noise_prediction.v1.schema.json`](../../src/umbral/core/schemas/noise_prediction.v1.schema.json), validado por [`umbral.core.prediction_record`](../../src/umbral/core/prediction_record.py). Qiskit Aer y `qiskit_qasm3_import` solo se importan al predecir (extras `ibm` y `aer`).

Mitigación de lectura M3 ([#101](https://github.com/clevervi/Umbral/issues/101), opcional con `--mitigation m3`): `lifecycle.submit` añade al mismo job los circuitos de calibración balanceada de [`umbral.hardware.readout`](../../src/umbral/hardware/readout.py), compilados con `initial_layout` igual a los qubits físicos medidos. Si el transpilador mueve alguno, aborta antes de enviar. Esos PUB cuentan en la estimación de coste y en las barreras. `finalize` valida solo los circuitos del experimento con sus cuentas en bruto; después estima las matrices de asignación y guarda las cuasiprobabilidades M3 de cada circuito junto a las cuentas, con clase `hardware_mitigated` ([METHODOLOGY §2](../methodology/METHODOLOGY.md#2-clasificación-de-la-evidencia)). Es una reimplementación en NumPy, sin dependencias nuevas.

Proveedores registrados:

| Proveedor | Módulo | Extra | Plan permitido | Región |
|---|---|---|---|---|
| `ibm_quantum` | [`umbral.hardware.ibm`](../../src/umbral/hardware/ibm.py) ([#84](https://github.com/clevervi/Umbral/issues/84)) | `ibm` (`qiskit-ibm-runtime`) | Open (`pricing_type` `free`) | `us-east` |

Barrera económica del adaptador IBM ([`umbral.hardware.limits`](../../src/umbral/hardware/limits.py)), en este orden y sin fallback: credenciales del entorno → SDK instalado → sin `QISKIT_FUNCTIONS_EXPERIMENTAL` → CRN de `us-east` → servicio con canal `ibm_quantum_platform`, clave e instancia explícitas → instancia activa = configurada → `plan == open` y `pricing_type == free` → cuota no agotada y suficiente para el `max_execution_time` del job → shots dentro del máximo del experimento (4096, o 8192 y 16 384 en circuitos marcados) y ejecuciones (PUB · shots) ≤ 65 536 por job ([#97](https://github.com/clevervi/Umbral/issues/97)) → tiempo de QPU estimado con la fórmula de IBM ([`umbral.hardware.cost`](../../src/umbral/hardware/cost.py), [#98](https://github.com/clevervi/Umbral/issues/98)) que cabe en el tope del job y en la cuota restante menos la reserva de 60 s. Solo entonces se listan backends (`simulator=False`, operativos, sin mocks ni backends falsos del SDK) y se envía con el `Sampler` en modo job (sin sesiones), sin twirling ni desacoplamiento dinámico.

Ciclo de vida ([`umbral.hardware.lifecycle`](../../src/umbral/hardware/lifecycle.py), [#85](https://github.com/clevervi/Umbral/issues/85)):

```mermaid
stateDiagram-v2
    [*] --> prepared: referencia ideal + circuito
    prepared --> submitted: barrera OK + envío (ID persistido antes de esperar)
    submitted --> queued
    queued --> running
    running --> done
    queued --> cancelled
    running --> error
    done --> validated: evidencia + validación + informe
    queued --> queued: timeout de espera (recuperable con el ID)
    running --> running: timeout de espera (recuperable con el ID)
```

Los jobs se etiquetan (`umbral-run-…`, `umbral-exp-…`, `umbral-shots-…`, `umbral-backend-…`, `umbral-init-…` con el layout inicial y `umbral-qubits-…` con los qubits medidos; los jobs v1 llevaban `umbral-layout-…`) para que `umbral qpu recover --job-id` reconstruya el registro aunque se haya perdido el artefacto del run (sin el circuito transpilado, que queda `null`). Las opciones del job van juntas en una sola etiqueta, `umbral-opt-…`, separadas por puntos, porque IBM admite como máximo 8 etiquetas por job y rechaza el job si lleva más (`MAX_JOB_TAGS`, comprobado por el adaptador antes de crear el `Sampler`). `prefix` indica que el layout final de cada circuito es un prefijo del inicial, así que `recover` puede restaurarlo, y `m3`, que el job lleva la calibración M3. Una opción desconocida hace que `recover` se niegue a reconstruir el registro. Sin layouts finales, `recover` guarda la calibración pero no mitiga, y lo explica en `readout_mitigation.notes`.

CLI ([`umbral.hardware.cli`](../../src/umbral/hardware/cli.py)): `umbral qpu check-request | status | check-account | prepare | submit | collect | recover | report`. Códigos de salida: 3 `not_configured`, 4 barrera económica, 5 proveedor, 6 job `error`/`cancelled`, 7 evidencia no verificada; un job pendiente tras la espera sale con 0. Procedimiento del propietario: [activación de la QPU](../operations/qpu-activation.md).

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

Lo que el optimizador **puede** cambiar: valores en archivos de configuración declarados en la *allowlist* de [`umbral.optimization.space`](../../src/umbral/optimization/space.py) ([UMBRAL-0014](../decisions/UMBRAL-0014-espacio-de-busqueda-y-objetivos.md), [#48](https://github.com/clevervi/Umbral/issues/48): `src/umbral/engines/selection_rules.toml`, `experiments/*.toml`, `benchmarks/tuning/*.toml`, incluyendo los `TUNABLE_PARAMETERS` de `qsim` y `tn` con puerta dura de corrección). Las configuraciones verificadas en `>= 2` ejecuciones independientes se persisten por `(experimento, motor, versión, entorno)` con invalidación por cambio de versión en [`umbral.optimization.knowledge`](../../src/umbral/optimization/knowledge.py) ([#52](https://github.com/clevervi/Umbral/issues/52)), y [`umbral.optimization.adaptive`](../../src/umbral/optimization/adaptive.py) ([#53](https://github.com/clevervi/Umbral/issues/53)) genera propuestas trazables por PR (diff allowlisted + informe con `entry_id`/`run_id`) sobre `selection_rules.toml` sin aplicar cambios en caliente. Lo que **no**: código, `.github/`, `pyproject.toml`, `uv.lock`, permisos, controles de seguridad.

## 6. Estructura del repositorio

Solo se crean directorios cuando tienen contenido real (no se versionan carpetas vacías).

```
umbral/
├── .github/            ISSUE_TEMPLATE/, workflows/, PULL_REQUEST_TEMPLATE.md, dependabot.yml, CODEOWNERS
├── src/umbral/         core/ engines/ research/ hardware/ benchmarking/ optimization/ automation/ reporting/
├── tests/              unit/ integration/ property/ correctness/ architecture/ hardware/ scripts/
├── experiments/        definiciones TOML de experimentos (shor_order, #39; discrete_log, #90; ecdlp_toy, #41; grover, #40; tensor_networks, #43; catálogo en #27) (M4+)
├── benchmarks/         baselines/ (curados)                                                         (M5+, historial según #45)
├── scripts/            utilidades autónomas para workflows (sonda de runner, etc.)                  (M0+)
├── docs/               architecture/ research/ methodology/ decisions/ roadmap/ operations/
├── pyproject.toml · uv.lock                                                                         (M1, #18)
└── README.md · CONTRIBUTING.md · SECURITY.md · CHANGELOG.md · LICENSE
```

Cambios respecto a la propuesta inicial: los JSON Schema viven en `src/umbral/core/schemas/` y no en `benchmarks/schemas/`, para que viajen dentro del paquete instalado y el validador los cargue con `importlib.resources` ([#24](https://github.com/clevervi/Umbral/issues/24)); `benchmarks/results/` se sustituye por la decisión de almacenamiento de [#45](https://github.com/clevervi/Umbral/issues/45) (evitar que el historial crezca sin control en `main`); se añade `CODEOWNERS`; `scripts/` solo para utilidades que deban ejecutarse sin instalar el paquete.

## 7. Automatización: GitHub Actions y permisos

### Workflows

| Workflow | Disparadores | Permisos (workflow → job) | Límites | Issue |
|---|---|---|---|---|
| `ci.yml` | `pull_request`, `push` a `main`, manual | `contents: read` | ≤ 15 min por job, concurrency cancela obsoletos | jobs `lint`, `types`, `test` (Python 3.12 y 3.14; cobertura de ramas en 3.14), `hardware-sdk` (extra `ibm` con backends falsos del SDK, sin red ni secretos) y `workflow-audit`; caché de uv guardada solo en `main` ([#19](https://github.com/clevervi/Umbral/issues/19)) |
| `security.yml` | `pull_request`, `push` a `main`, semanal (lunes 06:17 UTC), manual | `{}` → `contents: read`; CodeQL añade `actions: read` y `security-events: write` | ≤ 30 min por job; concurrency cancela PRs obsoletos | jobs `dependency-review` (PR, falla en severidad `moderate`+), `codeql` (`python` y `actions`), `pip-audit` sobre `uv.lock` exportado y `workflow-audit` (`actionlint` + `zizmor`) ([#22](https://github.com/clevervi/Umbral/issues/22)) |
| `probe.yml` | manual, PR que cambia la sonda (sin cron) | `contents: read` | 10 min | [#11](https://github.com/clevervi/Umbral/issues/11) |
| `install-matrix.yml` | manual | `{}` → `contents: read` | 20 min por celda | [#12](https://github.com/clevervi/Umbral/issues/12) |
| `conformance.yml` | manual | `{}` → `contents: read` | 30 min, todos los extras de simulación | [#31](https://github.com/clevervi/Umbral/issues/31) |
| `research.yml` | manual (`experiment`, `engine`, `mode`, `case`, `seed`, `repetitions` por `env:`) | `{}` → `contents: read` | 60 min, artefactos ≤ 25 MiB y 14 días | [#54](https://github.com/clevervi/Umbral/issues/54) |
| `nightly.yml` | cron diario (`23 4 * * *`) + recuperación manual (`workflow_dispatch`) | `{}` → `nightly`: `contents: read`; `report-regression`: `issues: write` ([#58](https://github.com/clevervi/Umbral/issues/58)) | 30 min, artefactos ≤ 25 MiB y 14 días | [#55](https://github.com/clevervi/Umbral/issues/55) |
| `report-regression.yml` | reutilizable (`workflow_call`) desde `nightly.yml` / `benchmark.yml` | `{}` → `contents: read`, `issues: write` (solo job dedicado) | 10 min; deduplicación por huella SHA-256, sin `@menciones` | [#58](https://github.com/clevervi/Umbral/issues/58) |
| `benchmark.yml` | manual (`base`, `head`, `experiment`, `engine`, `repetitions`, `order` por `env:`) | `{}` → `contents: read` | 120 min, artefactos ≤ 25 MiB y 14 días | [#56](https://github.com/clevervi/Umbral/issues/56) |
| `autotune.yml` | semanal (`41 3 * * 1`) + manual (`space`, `trials`, `seed`, `open_pr`) | `{}` → `search`: `contents: read`; `publish`: `contents: write`, `pull-requests: write` (sin auto-merge, solo simuladores) | 150 + 30 min; `verify-diff` aborta fuera de allowlist | [#57](https://github.com/clevervi/Umbral/issues/57) |
| `report.yml` | semanal (`17 6 * * 0`) + manual (`deploy` bool) | `{}` → `build`: `contents: read`; `deploy`: `pages: write`, `id-token: write` | 20 + 10 min, sitio `< 50 MiB`, link checker | [#61](https://github.com/clevervi/Umbral/issues/61) |
| `release.yml` | tag `v*` + `workflow_dispatch` (dry-run) | `{}` → `build-and-verify`: `contents: read`; `publish`: `contents: write` (solo tag `v*`, sin PyPI) | 20 + 10 min; wheel verificado en venv limpio + SBOM CycloneDX + `SHA256SUMS.txt` | [#65](https://github.com/clevervi/Umbral/issues/65) |
| `qpu.yml` | solo manual (acción, experimento de una lista cerrada, shots 256/512/1024, confirmación literal) | `{}` → `contents: read`; secretos solo en el job `qpu` con Environment `ibm-quantum-open` | 10 min de preparación, 60 min de QPU; concurrency `qpu` sin cancelar; artefactos 30 días | [#86](https://github.com/clevervi/Umbral/issues/86) |
| `pqc-eval.yml` | `pull_request` (rutas PQC) + manual (`include_all_candidates` bool) | `{}` → `contents: read` | ≤ 20 min por job; `enable-cache: false`; extra `pqc` desde `uv.lock`, 10/10 KATs NIST y benchmarks de 16 esquemas; artefactos 14 días | [#16](https://github.com/clevervi/Umbral/issues/16), [#62](https://github.com/clevervi/Umbral/issues/62) |
| `qec-eval.yml` | `pull_request` (rutas QEC) + manual | `{}` → `contents: read` | ≤ 20 min; `enable-cache: false`; extra `qec` desde `uv.lock`, verificación `p=0`, barridos `p_L` vs `p` con IC Wilson 95 % y curvas SVG; artefactos 14 días | [#42](https://github.com/clevervi/Umbral/issues/42) |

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
- Auditoría estática con `zizmor` (`--persona=pedantic --min-severity=low`) y `actionlint` en `ci.yml` y `security.yml`; el modelo de amenazas, la justificación por workflow y la checklist de revisión viven en [threat-model.md](threat-model.md) ([#64](https://github.com/clevervi/Umbral/issues/64)).
- Secretos solo en `qpu.yml`, dentro de un Environment protegido y en el job y los pasos que los usan; ningún otro workflow recibe secretos ni ejecuta en QPU.

## 8. Cómo extender

- **Nuevo motor:** adaptador en `umbral/engines/<motor>.py` que hereda de `BaseAdapter` y se añade a `default_registry()` con sus `requires`, extra en `pyproject.toml`, declarar capacidades, pasar la suite de conformidad ([#31](https://github.com/clevervi/Umbral/issues/31)), registro de decisión si introduce una dependencia pesada.
- **Nuevo experimento:** clase en `umbral/research/`, TOML en `experiments/`, `validate()` con criterio matemático explícito y tests de corrección.
- **Nuevo experimento en QPU:** además, una entrada en la lista cerrada de [`umbral.hardware.experiments`](../../src/umbral/hardware/experiments.py) y en las opciones de `qpu.yml`: un lote de uno o más circuitos que viajan en el mismo job, cada uno con su criterio de validación frente a la referencia ideal, dentro de los límites de qubits y de circuitos por job, y opcionalmente un `analyzer` que da el veredicto del lote y un `mitigated_analyzer` con sus métricas mitigadas. Entra como candidato (solo `predict`) y se aprueba en un PR que publica su predicción.
- **Nuevo proveedor de QPU:** módulo `umbral/hardware/<proveedor>.py` que implementa `QPUProvider`, con su barrera económica (aborta sin fallback si no puede verificar un plan gratuito), exclusión de simuladores, pruebas con dobles de su SDK y registro de decisión.
