# Ejecuciones en QPU física

Issue: [#88](https://github.com/clevervi/Umbral/issues/88) (Q07, M10). Estado: **primera ejecución `hardware_measured` publicada** (2026-12-10).

Este documento registra cada ejecución de UMBRAL en hardware cuántico real. Cada fila enlaza el run de GitHub Actions que la produjo y su registro `hardware_run`, que se guarda en [`hardware-runs/`](hardware-runs/) porque los artefactos de Actions caducan a los 30 días. Cada cifra lleva su clase de evidencia ([METHODOLOGY §2](../methodology/METHODOLOGY.md#2-clasificación-de-la-evidencia)): `hardware_measured` para lo medido en la QPU, `simulated` para la referencia ideal y `estimated` para las interpretaciones.

[`tests/hardware/test_published_runs.py`](../../tests/hardware/test_published_runs.py) comprueba en CI que cada registro publicado es válido y canónico, que no contiene el CRN de la instancia, que la evidencia `hardware_measured` tiene las 7 comprobaciones de procedencia, que la referencia y la validación de cada circuito se recalculan igual desde las cuentas y que este documento lo cita.

## Cómo se obtienen

- Las lanza a mano la persona propietaria con [`qpu.yml`](../../.github/workflows/qpu.yml), siguiendo la [guía de activación](../operations/qpu-activation.md). Claude no lanza trabajos de QPU.
- Proveedor: IBM Quantum, instancia Open Plan gratuita en `us-east`. La barrera económica se verifica antes de cada envío.
- Lista cerrada de experimentos ([`umbral.hardware.experiments`](../../src/umbral/hardware/experiments.py)), 256–1024 shots por circuito, hasta 24 circuitos por job y un tope de 30 s de QPU por job.
- Sin mitigación de errores, twirling ni desacoplamiento dinámico: son cuentas en bruto.
- La persona propietaria lanzó el primer `check-account` y la ejecución 1 antes de activar el revisor obligatorio del Environment `ibm-quantum-open`. Desde entonces, cada ejecución necesita su aprobación.

## Registro de ejecuciones

| Fecha (UTC) | Run | Experimento | Backend | Job remoto | Shots | QPU facturada | P(ideal) [IC 95 %] | TVD | Evidencia | Registro |
|---|---|---|---|---|---:|---:|---|---:|---|---|
| 2026-12-10 15:44 | [48583966097](https://github.com/clevervi/Umbral/actions/runs/48583966097) | `bell` (`ghz.v1`, n = 2) | `ibm_marrakesh` | `dcdchjvamn1s73apu580` | 1024 | 2 s | 0,970 [0,957, 0,979] | 0,045 | `hardware_measured` | [JSON](hardware-runs/hardware-run-01a260a0-5003-7dfa-81cf-2a4f2cc655e2.json) |

Antes de esa ejecución, el run [48580106717](https://github.com/clevervi/Umbral/actions/runs/48580106717) (`check-account`, sin enviar ningún job) verificó la cuenta: plan `open` (`free`), región `us-east` y 600 s de cuota.

## Ejecución 1: Bell en `ibm_marrakesh`

Registro [`hardware-run-01a260a0-5003-7dfa-81cf-2a4f2cc655e2.json`](hardware-runs/hardware-run-01a260a0-5003-7dfa-81cf-2a4f2cc655e2.json) (`run_id` `01a260a0-5003-7dfa-81cf-2a4f2cc655e2`).

### Ejecución

| Campo | Valor |
|---|---|
| Procesador | `ibm_marrakesh`, Heron r2, 156 qubits, versión 1.0.21 |
| Job | `dcdchjvamn1s73apu580`, estado del proveedor `DONE` |
| Tiempos de IBM (UTC) | creado 15:44:15.6, en ejecución 15:44:17.1, terminado 15:45:23.8 |
| Circuito original | `h q[0]; cx q[0], q[1];` y medida de ambos qubits |
| Circuito transpilado | layout físico [0, 1], profundidad 8: 1 `cz`, 3 `sx`, 6 `rz` y 2 medidas (nivel de optimización 1) |
| Opciones | Sampler en modo job, 1024 shots, `max_execution_time` 30 s, sin twirling ni desacoplamiento dinámico |
| Software | umbral 0.1.0.dev0 (commit `f72f8fb`), adaptador `ibm.v1`, qiskit 2.6.3, qiskit-ibm-runtime 0.52.1, Python 3.12.16 |

### Resultados

Cadenas big-endian: el bit 0, el del qubit 0, va a la izquierda.

| Resultado | Cuentas — `hardware_measured` | Frecuencia | Probabilidad ideal — `simulated` |
|---|---:|---:|---:|
| `00` | 527 | 0,5146 | 0,5 |
| `11` | 466 | 0,4551 | 0,5 |
| `01` | 16 | 0,0156 | 0 |
| `10` | 15 | 0,0146 | 0 |

La referencia ideal sale del motor de referencia NumPy (simulación exacta, sin shots).

### Validación

El criterio es P(00 o 11) con un intervalo de Wilson al 95 %. El resultado es **pass** si el límite inferior supera 0,5, que es el valor que daría una distribución uniforme sobre los cuatro resultados.

| Métrica | Valor |
|---|---:|
| P(ideal) = 993/1024 | 0,9697 |
| IC 95 % (Wilson) | [0,9574, 0,9786] |
| Distancia de variación total (TVD) | 0,0449 |
| Fidelidad de Hellinger | 0,9688 |

Veredicto: **pass**. Solo se miden poblaciones en la base computacional, así que esto **no certifica entrelazamiento**. Para certificarlo harían falta medidas en otras bases, por ejemplo oscilaciones de paridad.

### Calibración de los qubits usados

Datos de `job.properties()`, con última actualización a las 15:01:22 UTC, 43 minutos antes del job.

| Qubit físico | T1 | T2 | Error de lectura |
|---:|---:|---:|---:|
| 0 | 165 µs | 30,6 µs | 1,46 % |
| 1 | 211 µs | 169 µs | 1,73 % |

Error de la puerta `cz` entre los qubits 0 y 1: 0,246 %.

### Uso de la cuota de Open Plan

- El job consumió **2 s** de QPU, el 0,33 % de los 600 s de cada ventana de 28 días.
- El campo `provider.usage_remaining_seconds` del registro vale 600 s porque se lee al verificar la cuenta, *antes* de enviar el job, y por tanto no descuenta este job. Desde esta versión, el informe y el esquema lo dicen explícitamente. Lo esperable después del job son unos 598 s. El próximo `check-account` mostrará la cifra real de IBM.

### Interpretación (`estimated`)

- Un 3,0 % de los disparos (31 de 1024) dio `01` o `10`. Eso es del mismo orden que la suma de los errores de lectura de la calibración (1,46 % + 1,73 % ≈ 3,2 %), mientras que la puerta `cz` aporta un error mucho menor (0,25 %). Por tanto, la lectura parece ser la fuente dominante de error en este circuito. Es una estimación, no una descomposición medida del error.
- Entre los resultados ideales hay más `00` (527) que `11` (466): 53,1 % frente a 46,9 %. Con 993 disparos, esa desviación respecto a 50/50 es de unas 1,9 desviaciones típicas. Es compatible con la relajación de |1⟩ a |0⟩ durante la lectura, pero una sola ejecución no basta para afirmarlo.

### Limitaciones

- Es una sola ejecución en un procesador concreto con la calibración de ese momento. No es reproducible por semilla y puede cambiar entre ejecuciones.
- Son cuentas en bruto, sin mitigación de errores.
- Mide poblaciones, no entrelazamiento.
- Usa 2 qubits de 156 y profundidad 8. No dice nada sobre la viabilidad de algoritmos criptográficos de tamaño real ([UMBRAL-0008](../decisions/UMBRAL-0008-alcance-cientifico-y-etica.md)).
