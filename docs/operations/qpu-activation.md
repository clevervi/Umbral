# Activación de la QPU física (IBM Quantum Open Plan)

Procedimiento para el propietario del repositorio ([UMBRAL-0012](../decisions/UMBRAL-0012-hardware-fisico-como-objetivo.md), [#86](https://github.com/clevervi/Umbral/issues/86), [#88](https://github.com/clevervi/Umbral/issues/88)). Solo la persona propietaria crea la credencial y la guarda en GitHub: **nunca se comparte en un chat, un Issue, un PR ni un commit**, y nadie la pide.

Sin este procedimiento todo sigue funcionando: el CI no necesita la credencial y `umbral qpu status` indica `not_configured`.

## 1. En IBM Quantum Platform

Pasos según la documentación de IBM consultada el 2026-12-10 ([configurar la cuenta](https://quantum.cloud.ibm.com/docs/guides/cloud-setup), [instancias](https://quantum.cloud.ibm.com/docs/guides/instances), [guardar credenciales](https://quantum.cloud.ibm.com/docs/guides/save-credentials), [planes](https://quantum.cloud.ibm.com/docs/en/ibm-quantum-platform/plans-overview)):

1. Crea una cuenta de IBM Cloud si no tienes una y entra en IBM Quantum Platform.
2. En el selector de cuenta de la cabecera, elige tu cuenta y la región **us-east** (las instancias Open solo existen ahí).
3. En **Instances**, pulsa **Create instance**, dale un nombre y elige el plan **Open**. No elijas Pay-As-You-Go, Flex ni Premium: UMBRAL abortará antes de enviar nada si la instancia no es Open y gratuita.
4. En la página **Instances**, pasa el cursor sobre el CRN de la instancia y cópialo con el icono de copiar. Tiene la forma `crn:v1:bluemix:public:quantum-computing:us-east:a/…::`.
5. En el panel principal (Home), crea una API key y cópiala a un lugar seguro.

**Cuenta de prueba de IBM Cloud.** Una cuenta nueva puede empezar como cuenta de prueba (el panel avisa de cuándo caduca). Según IBM, con ella se puede usar Open Plan 30 días sin datos de facturación. Al terminar la prueba, IBM pide esos datos para mantener la cuenta y no cobra mientras solo se use una instancia Open ([soporte](https://quantum.cloud.ibm.com/docs/en/guides/support), [salir de Open Plan](https://quantum.cloud.ibm.com/docs/en/guides/upgrade-from-open)). Ese cambio afecta al tipo de cuenta de IBM Cloud, no al plan de la instancia: la barrera sigue exigiendo `plan == open` y `pricing_type == free`, que el SDK lee del catálogo del plan y no del tipo de cuenta.

## 2. En GitHub: Environment protegido

Referencias: [gestionar entornos](https://docs.github.com/en/actions/how-tos/deploy/configure-and-manage-deployments/manage-environments), [referencia de despliegues y entornos](https://docs.github.com/en/actions/reference/workflows-and-actions/deployments-and-environments).

1. **Settings → Environments → New environment**, con el nombre exacto `ibm-quantum-open`.
2. **Required reviewers**: añádete y pulsa *Save protection rules*. Si eres la única persona revisora, deja desactivado *Prevent self-review*; si no, nadie podría aprobar la ejecución. Comprueba que el primer run se detiene a esperar tu aprobación: si arranca sin pedirla, el revisor no está guardado.
3. **Deployment branches and tags**: *Selected branches and tags* con la regla `main`.
4. **Environment secrets** (no secretos del repositorio):
   - `IBM_QUANTUM_API_KEY`: la API key del paso 1.5.
   - `IBM_QUANTUM_INSTANCE`: el CRN del paso 1.4.

Solo el job `qpu` de [`qpu.yml`](../../.github/workflows/qpu.yml) usa ese Environment, y solo los pasos que hablan con IBM reciben los secretos.

## 3. Primera ejecución

Todo desde **Actions → qpu → Run workflow**, rama `main`. Cada ejecución pide tu aprobación en el Environment antes de tocar los secretos.

1. **Comprobar la cuenta** (no envía nada): `action = check-account`. El resumen del run debe mostrar plan `open` (`free`), región `us-east`, la cuota restante y los backends físicos con su cola.
2. **Enviar el primer experimento**: `action = submit`, `experiment = bell`, `shots = 1024`, `confirm = EJECUTAR EN QPU`. El resumen muestra el ID del job en cuanto IBM lo acepta, y el artefacto `qpu-submitted-<run>` guarda el registro antes de esperar. Después el workflow espera hasta 40 minutos.
3. **Si la cola tarda más**: el run termina en verde con el job `queued` o `running`. Lanza `action = recover` con ese `job_id` cuando quieras recogerlo.
4. **Resultado**: el artefacto `qpu-run-<run>` contiene el registro `hardware-run-<run_id>.json` (`hardware_run.v2`, con un bloque por circuito) y su informe `.md`. La evidencia es `hardware_measured` solo si se cumplen las 7 comprobaciones de procedencia ([METHODOLOGY §2](../methodology/METHODOLOGY.md#2-clasificación-de-la-evidencia)).
5. **Publicación**: el registro se copia a [`docs/research/hardware-runs/`](../research/hardware-runs/) y se añade su fila a [ejecuciones en QPU](../research/hardware-runs.md), con enlace al run. `tests/hardware/test_published_runs.py` comprueba que cada registro es válido, que su validación se recalcula igual desde las cuentas y que el informe lo cita. La primera ejecución ([#88](https://github.com/clevervi/Umbral/issues/88)) se publicó así el 2026-12-10.

Los artefactos se conservan 30 días. El registro nunca contiene la API key ni el CRN: la instancia aparece como huella SHA-256 de 16 caracteres.

### Predecir con ruido antes de enviar

`action = predict` ([#102](https://github.com/clevervi/Umbral/issues/102)) no envía ningún job ni gasta cuota. Pasa la misma barrera económica que `submit`, elige el backend y el layout inicial compartido por calibración con nivel de optimización 3 ([#99](https://github.com/clevervi/Umbral/issues/99)) y compila el lote. Después simula los circuitos con la calibración publicada de los qubits activos. Usa el Environment y sus secretos porque leer la calibración exige la API key, así que también pide tu aprobación. No necesita `confirm` ni admite `mitigation`.

El artefacto `qpu-run-<run>` contiene `noise-prediction-<run_id>.json` (registro [`noise_prediction.v1`](../../src/umbral/core/schemas/noise_prediction.v1.schema.json)) y su informe `.md`. Para cada circuito dan la distribución predicha, las cuentas esperadas con los shots elegidos y el veredicto que daría su criterio de validación; si el experimento tiene veredicto de conjunto (`ghz_parity`), también el que daría ese. Todo es clase `simulated`: sirve para decidir si un experimento dará señal, no como resultado de hardware.

Para subir una etapa de qubits: lanza `predict` con el candidato, revisa el veredicto predicho y abre un PR que añada la etapa a `QUBIT_STAGES`, pase el candidato a `EXPERIMENTS` y publique el registro de la predicción en [predicciones con ruido](../research/noise-predictions.md), con el enlace al run. Solo después `submit` lo admite. Así se aprobó la etapa de 8 qubits para `ghz8`, con la predicción del run 48648764998 en `ibm_marrakesh`. Un experimento nuevo en una etapa ya aprobada entra también como candidato y se aprueba igual, quitándole la marca `candidate` en el PR que publica su predicción. Así se aprobaron `ghz_parity`, con la predicción del run 48702537154, `qft_qpe`, con la del run 48723892632, y `ecdlp_toy`, con la del run 48778395580.

## 4. Límites y barrera económica

Valores en [`umbral.hardware.limits`](../../src/umbral/hardware/limits.py); cambiarlos exige un PR revisado.

| Control | Valor |
|---|---|
| Plan e instancia | `plan == open`, `pricing_type == free`, CRN de `us-east`, instancia activa = configurada; nunca selección automática de instancia |
| Experimentos | Lista cerrada: `bell`, `ghz3`, `ghz5`, `ghz_sizes` (GHZ de 2, 3 y 5 qubits en un job), `ghz8`, `ghz_parity` (fidelidad GHZ por oscilaciones de paridad, n = 2, 3, 5 y 8 en un job de 28 circuitos, [#104](https://github.com/clevervi/Umbral/issues/104)) y `qft_qpe` (QFT inversa de 2, 3 y 4 qubits y estimación de fase con 2, 3 y 4 qubits de conteo en un job de 24 circuitos, [#89](https://github.com/clevervi/Umbral/issues/89), [QFT inversa y QPE](../research/qft-phase-estimation.md)), `ecdlp_toy` (ECDLP de juguete con etiquetas compactas, r = 2, 3, 4 y 5 sobre F_5 con todos los k, en un job de 10 circuitos de 4 a 7 qubits, [#91](https://github.com/clevervi/Umbral/issues/91), [ECDLP de juguete](../research/ecdlp-toy.md#en-qpu-versión-mínima-con-etiquetas-91)), `reversible_pieces` (duplicación modular con p = 3 por evaluación parcial y suma entera de 2 bits, en un job de 6 circuitos de 5 a 8 qubits, sin mitigación, [#135](https://github.com/clevervi/Umbral/issues/135), [aritmética reversible](../research/reversible-arithmetic.md#en-qpu-evaluación-parcial-135)) y `error_sources_idle` (P7 de [#140](https://github.com/clevervi/Umbral/issues/140), 24 circuitos de SPAM/crosstalk, reposo y eco, sin mitigación, aprobado con la predicción del run 52104459901) y `error_sources_gates` (P7 de [#140](https://github.com/clevervi/Umbral/issues/140), 16 circuitos de amplificación de `sx` y de `cz`, sin mitigación, aprobado con la predicción del run 52106281853) y `error_sources_followup` (P7c de [#140](https://github.com/clevervi/Umbral/issues/140), 25 circuitos de coherencia y fase de `cz`, sin mitigación, aprobado con la predicción del run 52153058669) y `error_sources_rb` (P7d de [#140](https://github.com/clevervi/Umbral/issues/140), 24 circuitos de 1Q Clifford RB sobre 5 qubits, sin mitigación, aprobado con la predicción del run 52161910304) y `error_sources_ramsey` (P7e de [#140](https://github.com/clevervi/Umbral/issues/140), 30 circuitos de Ramsey X y eco de Hahn en dos grupos para separar T2* de T2 de eco, sin mitigación, aprobado con la predicción del run 52179075985). Cada experimento declara su tope de qubits y solo se envía si es una etapa aprobada: hoy 5 y 8 (`ghz8` y `ghz_parity`) ([#102](https://github.com/clevervi/Umbral/issues/102)) |
| Candidatos | Ninguno (`error_sources_idle`, `error_sources_gates`, `error_sources_followup`, `error_sources_rb` y `error_sources_ramsey` ya están aprobados con sus predicciones). Un candidato solo admite `action = predict` hasta que un PR publique su predicción y lo apruebe; `submit` lo rechaza con código 4 |
| Circuitos por job | ≤ 48, un PUB cada uno, con los de calibración M3; el tope de tiempo y la cuota son del job completo. IBM no limita los PUB por job, sino las ejecuciones y los bits de salida ([límites de jobs](https://quantum.cloud.ibm.com/docs/en/guides/job-limits)); el tope que manda es el de ejecuciones |
| Shots | 256, 512, 1024, 2048 o 4096 por circuito (los que ofrece `qpu.yml`). 8192 y 16 384 solo si todos los circuitos del experimento están marcados para ello en [`umbral.hardware.experiments`](../../src/umbral/hardware/experiments.py) (`BatchCircuit.max_shots`), en un PR revisado; hoy ninguno lo está ([#97](https://github.com/clevervi/Umbral/issues/97)) |
| Ejecuciones por job | ≤ 65 536 (PUB · shots, con los de calibración M3), p. ej. 16 circuitos de 4096 shots. Con la fórmula de IBM son ≈ 24,9 s: deja unos 5 s de margen bajo el tope de 30 s por si los circuitos duran más de lo que supone la fórmula ([#97](https://github.com/clevervi/Umbral/issues/97)) |
| Tiempo de QPU por job | ≤ 30 s (`max_execution_time`; IBM cancela el job si lo supera) |
| Cuota mínima restante para enviar | 60 s |
| Coste estimado del job | Fórmula de IBM: 2 s + 350 µs × circuitos × shots ([`umbral.hardware.cost`](../../src/umbral/hardware/cost.py)). Debe caber en 30 s y en la cuota restante menos 60 s; si no, `submit` aborta antes de listar backends y el adaptador lo comprueba otra vez antes de crear el `Sampler` |
| Mitigación de lectura | `mitigation = none` (por defecto) o `m3`: añade al mismo job 2^(⌊log₂ n⌋ + 1) circuitos de calibración sobre los n qubits medidos (4 para `bell`, 8 para `ghz5` o `ghz_sizes`, 16 para `ghz8`), con los mismos shots. Cuentan como PUB en el coste, en el límite de 48 por job y en el tope de 30 s ([#101](https://github.com/clevervi/Umbral/issues/101)). `qft_qpe`, `ecdlp_toy` y `reversible_pieces` no la admiten: miden la degradación en bruto, y `m3` se rechaza con código 4 |
| Selección de backend y layout | Determinista dada la calibración publicada (`backend.properties()`, sin coste de QPU; [`umbral.hardware.selection`](../../src/umbral/hardware/selection.py), [#99](https://github.com/clevervi/Umbral/issues/99)): transpila el circuito de referencia del lote con `optimization_level = 3` sobre layouts candidatos en los backends físicos operativos (o en el backend pedido), puntúa por producto de fidelidades (`F_2q · F_1q · F_ro · F_coh` con T1, T2, lectura y puertas), impone el mismo backend y layout inicial a todo el lote y guarda el elegido y los descartados en `layout_selection` |
| Modo y opciones | Job suelto, sin sesiones; por defecto sin twirling ni desacoplamiento dinámico y `rep_delay` del proveedor. Cada experimento de la lista cerrada puede declarar `JobOptions` (`dynamical_decoupling` con `dd_sequence` en `XX`/`XpXm`/`XY4`, `twirling_gates`, `twirling_measure`, `rep_delay` comprobado contra `rep_delay_range` del backend antes de enviar; guardadas en `execution.options`, [#100](https://github.com/clevervi/Umbral/issues/100)). ZNE, PEA y PEC quedan excluidas (son del Estimator y multiplican el coste) |
| Reintentos de envío | Ninguno |
| Ejecuciones programadas o automáticas | Ninguna |

`check-request` muestra la estimación sin red y rechaza con código 4 un `submit` que supere los shots del experimento, el tope de ejecuciones o el tope de tiempo por job; `prepare` y `submit` vuelven a comprobarlo antes de guardar el registro. La cuota solo se comprueba en el paso con secretos. El registro guarda la estimación en `cost_estimate` (clase `estimated`), la cuota antes del envío en `provider.usage_remaining_seconds` y, al cerrarse el job en `finalize`, vuelve a leer `usage()` para guardar la cuota posterior y su variación en `quota_after` ([#103](https://github.com/clevervi/Umbral/issues/103); si esa lectura falla, el error se anota sin invalidar el resultado). El informe compara lo estimado, lo facturado (`job.qpu_seconds`) y la cuota antes y después. Con las ejecuciones publicadas, la fórmula da 2,36 s, 3,08 s, 5,94 s, 17,77 s, 14,19 s, 17,77 s, 19,20 s, 16,34 s y 10,60 s, y IBM facturó 2 s, 3 s, 5 s, 14 s, 11 s, 14 s, 15 s, 14 s y 9 s ([ejecuciones en QPU](../research/hardware-runs.md)). Con 4096 shots, `ghz_sizes` se estima en 6,30 s, y con `m3`, en 17,77 s. Con `m3`, `ghz_sizes` a 1024 shots pasa de 3 a 11 PUB y la estimación sube de 3,08 s a 5,94 s. `ghz8` con 4096 shots se estima en 3,43 s; con `m3` y 4096 shots tendría 69 632 ejecuciones y se rechaza, y con `m3` y 2048 shots se estima en 14,19 s. `ghz_parity` se estima en 22,07 s con 2048 shots (57 344 ejecuciones) y en 17,77 s con `m3` y 1024 shots (44 PUB); con `m3` y 2048 shots o sin `m3` y 4096 shots supera el tope de ejecuciones y se rechaza. `qft_qpe` (24 PUB) se estima en 10,60 s con 1024 shots y en 19,20 s con 2048; con 4096 shots supera el tope de ejecuciones y se rechaza. `ecdlp_toy` (10 PUB) se estima en 9,17 s con 2048 shots y en 16,34 s con 4096 (40 960 ejecuciones).

Con `mitigation = m3`, el informe pone cada cifra mitigada (clase `hardware_mitigated`) en su propia columna, junto a la cifra en bruto y nunca en su lugar. También muestra la tabla de calibración de lectura por qubit. El veredicto y la clase del registro siguen saliendo de las cuentas en bruto ([METHODOLOGY §2](../methodology/METHODOLOGY.md#2-clasificación-de-la-evidencia)).

### Opciones por experimento y propuesta A/B de `rep_delay` (#100)

`dynamical_decoupling`, `twirling` (`enable_gates`, `enable_measure`) y `rep_delay` son opciones a nivel de **job** del `Sampler` (no por PUB): comparar una opción activada frente a desactivada exige dos jobs separados. Un experimento sin `job_options` declaradas se ejecuta exactamente como antes (`dynamical_decoupling = false`, `twirling_enable_gates = false`, `twirling_enable_measure = false`, `rep_delay = null`). Cuando un experimento fija `rep_delay`, el ciclo de vida y el adaptador comprueban que esté dentro de `backend.configuration().rep_delay_range` (consulta gratuita) antes de crear el `Sampler`.

**Propuesta de experimento A/B de `rep_delay` (dos jobs Bell, sin ejecutar todavía):** dado que `rep_delay` representa en torno al 70 % del tiempo estimado por disparo (`250 µs` de `350 µs` en `umbral.hardware.cost`, clase `estimated`), se propone medir su impacto real en coste y fidelidad con dos jobs consecutivos de `bell` (4096 shots cada uno, mismo backend y mismo layout físico):

- **Job A (control):** `bell` con `JobOptions(rep_delay=None)` (valor por defecto del backend, típicamente `250 µs` en Heron r2).
- **Job B (tratamiento):** `bell` con `JobOptions(rep_delay=5e-5)` (`50 µs`, dentro de `rep_delay_range`, o el mínimo admitido si es mayor).
- **Criterio de contraste** ([METHODOLOGY §3](../methodology/METHODOLOGY.md#3-experimentos-y-comparación-ab)): comparar el tiempo facturado (`job.qpu_seconds`), `P(00 o 11)` con intervalo de Wilson al 95 % y la variación total (TVD) para detectar calentamiento o reinicialización incompleta de qubits al reducir `rep_delay`. Si se repite, intercalar el orden A/B/B/A. ZNE, PEA y PEC quedan excluidas por ser opciones del `Estimator` que multiplican el coste.

## 5. Códigos de salida de `umbral qpu`

| Código | Significado | Qué hacer |
|---|---|---|
| 0 | Bien (también: job pendiente tras la espera) | Revisar el resumen; si está pendiente, `recover` más tarde |
| 2 | Petición inválida (inputs o confirmación) | Corregir los inputs |
| 3 | `not_configured`: faltan los secretos | Completar la sección 2 |
| 4 | Barrera económica: plan, región, instancia, cuota o coste estimado no permitidos | Revisar la instancia en IBM o reducir shots o circuitos; no se envió nada |
| 5 | Fallo del proveedor (credencial rechazada, red, backend no disponible o sin calibración publicada) | Reintentar más tarde o revisar la API key |
| 6 | El job terminó en `error` o `cancelled` | Ver el error en el registro |
| 7 | Resultado sin evidencia verificada (`unverified`) | No citarlo como hardware; revisar las comprobaciones que fallaron |

## 6. Rotar o revocar la credencial

Si la API key se expone o ya no se usa: revócala en IBM Cloud (gestión de API keys de la cuenta), crea una nueva y actualiza el secreto `IBM_QUANTUM_API_KEY` del Environment. Para desactivar la QPU por completo basta con borrar los dos secretos: el flujo vuelve a `not_configured`.
