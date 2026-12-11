# Ejecuciones en QPU física

Issues: [#88](https://github.com/clevervi/Umbral/issues/88) (Q07), [#96](https://github.com/clevervi/Umbral/issues/96) (Q12), [#97](https://github.com/clevervi/Umbral/issues/97) (Q13), [#98](https://github.com/clevervi/Umbral/issues/98) (Q14), [#101](https://github.com/clevervi/Umbral/issues/101) (Q17), [#102](https://github.com/clevervi/Umbral/issues/102) (Q18) y [#104](https://github.com/clevervi/Umbral/issues/104) (Q20), M10. Estado: **6 ejecuciones `hardware_measured` publicadas** (2026-12-10 y 2026-12-11), cuatro de ellas con mitigación de lectura M3. La sexta certifica entrelazamiento genuino de hasta 8 qubits.

Este documento registra cada ejecución de UMBRAL en hardware cuántico real. Cada fila enlaza el run de GitHub Actions que la produjo y su registro `hardware_run`, que se guarda en [`hardware-runs/`](hardware-runs/) porque los artefactos de Actions caducan a los 30 días. Cada cifra lleva su clase de evidencia ([METHODOLOGY §2](../methodology/METHODOLOGY.md#2-clasificación-de-la-evidencia)): `hardware_measured` para lo medido en la QPU, `hardware_mitigated` para las cifras corregidas con M3 (siempre junto a las brutas), `simulated` para la referencia ideal y `estimated` para las estimaciones previas al envío y las interpretaciones.

[`tests/hardware/test_published_runs.py`](../../tests/hardware/test_published_runs.py) comprueba en CI que cada registro publicado es válido y canónico, que no contiene el CRN de la instancia, que la evidencia `hardware_measured` tiene las 7 comprobaciones de procedencia, que la referencia y la validación de cada circuito se recalculan igual desde las cuentas, que las matrices de lectura y las cuasiprobabilidades M3 se recalculan igual desde las cuentas de calibración del mismo job y que este documento lo cita.

## Cómo se obtienen

- Las lanza a mano la persona propietaria con [`qpu.yml`](../../.github/workflows/qpu.yml), siguiendo la [guía de activación](../operations/qpu-activation.md). Ningún proceso automático lanza trabajos de QPU.
- Proveedor: IBM Quantum, instancia Open Plan gratuita en `us-east`. La barrera económica se verifica antes de cada envío.
- Lista cerrada de experimentos ([`umbral.hardware.experiments`](../../src/umbral/hardware/experiments.py)), 256–4096 shots por circuito (8192 y 16 384 solo en circuitos marcados), hasta 48 circuitos (24 hasta la ejecución 5), 65 536 ejecuciones y 30 s de QPU por job. Las ejecuciones 1 a 3 y la 6 usaron 1024 shots, la 4, 4096, y la 5, 2048. Cada experimento tiene su tope de qubits: 5, salvo `ghz8` y `ghz_parity`, que usan la etapa de 8, aprobados con su [predicción con ruido](noise-predictions.md).
- Sin twirling ni desacoplamiento dinámico. La validación usa siempre las cuentas en bruto. La mitigación de lectura M3 es opcional desde la ejecución 3 y sus cifras van aparte, junto a las brutas.
- La persona propietaria lanzó el primer `check-account` y la ejecución 1 antes de activar el revisor obligatorio del Environment `ibm-quantum-open`. Desde entonces, cada ejecución necesita su aprobación: las ejecuciones 2 a 6 la pidieron y la obtuvieron.

## Registro de ejecuciones

| Fecha (UTC) | Run | Experimento | Backend | Job remoto | Shots | QPU facturada | P(ideal) [IC 95 %] | TVD | Evidencia | Registro |
|---|---|---|---|---|---:|---:|---|---:|---|---|
| 2026-12-10 15:44 | [48583966097](https://github.com/clevervi/Umbral/actions/runs/48583966097) | `bell` (`ghz.v1`, n = 2) | `ibm_marrakesh` | `dcdchjvamn1s73apu580` | 1024 | 2 s | 0,970 [0,957, 0,979] | 0,045 | `hardware_measured` | [JSON](hardware-runs/hardware-run-01a260a0-5003-7dfa-81cf-2a4f2cc655e2.json) |
| 2026-12-10 16:55 | [48598362700](https://github.com/clevervi/Umbral/actions/runs/48598362700) | `ghz_sizes` (`ghz.v1`, n = 2, 3 y 5 en un job) | `ibm_kingston` | `dcddist97ukc738r0um0` | 1024 por circuito | 3 s | 0,971 / 0,967 / 0,946 | 0,032 / 0,033 / 0,054 | `hardware_measured` | [JSON](hardware-runs/hardware-run-01a260e1-4d54-77a2-862f-5eee43a0434e.json) |
| 2026-12-10 18:41 | [48617701703](https://github.com/clevervi/Umbral/actions/runs/48617701703) | `ghz_sizes` con M3 (n = 2, 3 y 5 + 8 circuitos de calibración en un job) | `ibm_marrakesh` | `dcdf4qlorb1c738sc7k0` | 1024 por circuito | 5 s (estimado 5,94 s) | 0,967 / 0,956 / 0,923 | 0,046 / 0,044 / 0,077 | `hardware_measured` (brutas) | [JSON](hardware-runs/hardware-run-01a26142-d8f5-7737-aa9b-726438f8f0e6.json) |
| 2026-12-10 19:43 | [48631465102](https://github.com/clevervi/Umbral/actions/runs/48631465102) | `ghz_sizes` con M3 (n = 2, 3 y 5 + 8 circuitos de calibración en un job) | `ibm_marrakesh` | `dcdg1u5orb1c738sde60` | 4096 por circuito | 14 s (estimado 17,77 s) | 0,952 / 0,936 / 0,886 | 0,048 / 0,064 / 0,114 | `hardware_measured` (brutas) | [JSON](hardware-runs/hardware-run-01a2617b-b070-7842-86a8-d52fe2e572ea.json) |
| 2026-12-11 02:16 | [48696620916](https://github.com/clevervi/Umbral/actions/runs/48696620916) | `ghz8` con M3 (`ghz.v1`, n = 8 + 16 circuitos de calibración en un job) | `ibm_marrakesh` | `dcdlpvnamn1s73aqbjm0` | 2048 por circuito | 11 s (estimado 14,19 s) | 0,843 [0,827, 0,858] | 0,157 | `hardware_measured` (brutas) | [JSON](hardware-runs/hardware-run-01a262e3-2280-7464-a07a-e69332d92983.json) |
| 2026-12-11 03:21 | [48705128504](https://github.com/clevervi/Umbral/actions/runs/48705128504) | `ghz_parity` con M3 (`ghz_parity.v1`, n = 2, 3, 5 y 8: 4 circuitos de poblaciones, 24 de fase y 16 de calibración en un job) | `ibm_marrakesh` | `dcdmoh8m0k8s738lbum0` | 1024 por circuito | 14 s (estimado 17,77 s) | F = 0,963 / 0,936 / 0,887 / 0,797; P(ideal) = 0,962 / 0,958 / 0,919 / 0,854 | 0,038 / 0,042 / 0,081 / 0,146 | `hardware_measured` (brutas) | [JSON](hardware-runs/hardware-run-01a2631e-ca30-7895-94b8-93b033155b1d.json) |

En la ejecución 6, la cifra que decide es la fidelidad GHZ F de cada tamaño, que certifica entrelazamiento. P(ideal) y la TVD son las de sus cuatro circuitos de poblaciones.

Antes de la ejecución 1, el run [48580106717](https://github.com/clevervi/Umbral/actions/runs/48580106717) (`check-account`, sin enviar ningún job) verificó la cuenta: plan `open` (`free`), región `us-east` y 600 s de cuota. Antes de la ejecución 3, el run [48614930718](https://github.com/clevervi/Umbral/actions/runs/48614930718) intentó el mismo envío y la API de IBM lo rechazó al crear el job: llevaba 9 etiquetas y el máximo es 8 (error 1204). No se creó ningún job ni se gastó cuota, y lo corrigió el [PR 110](https://github.com/clevervi/Umbral/pull/110).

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

## Ejecución 2: GHZ de 2, 3 y 5 qubits en un solo job en `ibm_kingston`

Registro [`hardware-run-01a260e1-4d54-77a2-862f-5eee43a0434e.json`](hardware-runs/hardware-run-01a260e1-4d54-77a2-862f-5eee43a0434e.json) (`hardware_run.v2`, `run_id` `01a260e1-4d54-77a2-862f-5eee43a0434e`). Es la primera ejecución con varios circuitos por job ([#96](https://github.com/clevervi/Umbral/issues/96)): los tres circuitos viajaron como tres PUB de un solo `Sampler.run`.

### Ejecución

| Campo | Valor |
|---|---|
| Procesador | `ibm_kingston`, Heron r2, 156 qubits, versión 1.0.0 |
| Job | `dcddist97ukc738r0um0`, estado del proveedor `DONE` |
| Tiempos de IBM (UTC) | creado 16:55:15.9, en ejecución 16:55:17.8, terminado 16:55:21.9 |
| Circuitos | `bell`, `ghz3` y `ghz5`: H en el qubit 0, cadena de CNOT y medida de todos los qubits |
| Layout | Inicial compartido [0, 1, 2, 3, 4]: el de `ghz5`, impuesto como prefijo a `ghz3` ([0, 1, 2]) y a `bell` ([0, 1]). Sin enrutado: el layout final de cada circuito coincide con el inicial |
| Opciones | Sampler en modo job, 1024 shots por circuito, `max_execution_time` 30 s para el job completo, nivel de optimización 1, sin twirling ni desacoplamiento dinámico |
| Software | umbral 0.1.0.dev0 (commit `c3207fa`), adaptador `ibm.v2`, qiskit 2.6.3, qiskit-ibm-runtime 0.52.1, Python 3.12.16 |

### Resultados y validación

Mismo criterio que la ejecución 1, aplicado a cada circuito: P(0…0 o 1…1) con intervalo de Wilson al 95 %, **pass** si el límite inferior supera 0,5. Las cuentas completas de cada circuito están en el registro.

| Circuito | Qubits | Puertas transpiladas | Profundidad | 0…0 / 1…1 | P(ideal) — `hardware_measured` | IC 95 % (Wilson) | TVD | Fidelidad de Hellinger | Veredicto |
|---|---:|---|---:|---|---:|---|---:|---:|---|
| `bell` | 2 | 1 `cz`, 3 `sx`, 6 `rz` | 8 | 515 / 479 | 994/1024 = 0,9707 | [0,9585, 0,9794] | 0,0322 | 0,9704 | **pass** |
| `ghz3` | 3 | 2 `cz`, 5 `sx`, 10 `rz` | 12 | 496 / 494 | 990/1024 = 0,9668 | [0,9540, 0,9761] | 0,0332 | 0,9668 | **pass** |
| `ghz5` | 5 | 4 `cz`, 9 `sx`, 18 `rz` | 20 | 508 / 461 | 969/1024 = 0,9463 | [0,9307, 0,9585] | 0,0537 | 0,9457 | **pass** |

La probabilidad ideal (`simulated`) es 0,5 para 0…0 y 0,5 para 1…1 en los tres casos. Como en la ejecución 1, esto mide poblaciones y **no certifica entrelazamiento**: la certificación por oscilaciones de paridad es [#104](https://github.com/clevervi/Umbral/issues/104).

### Calibración de los qubits usados

Datos de `job.properties()`, con última actualización a las 14:18:05 UTC, 2 h 37 min antes del job.

| Qubit físico | T1 | T2 | Error de lectura |
|---:|---:|---:|---:|
| 0 | 363 µs | 439 µs | 1,55 % |
| 1 | 198 µs | 269 µs | 0,72 % |
| 2 | 232 µs | 124 µs | 1,39 % |
| 3 | 167 µs | 260 µs | 0,56 % |
| 4 | 306 µs | 81,3 µs | 0,43 % |

Errores de la puerta `cz`: 0,461 % (0–1), 0,092 % (1–2), 0,103 % (2–3) y 0,131 % (3–4).

### Uso de la cuota de Open Plan

- El job consumió **3 s** de QPU según el propio job (métrica de uso de IBM), lo mismo que se había estimado antes de lanzarlo. Es el 0,5 % de los 600 s de la ventana.
- Al verificar la cuenta, antes de enviar, IBM informaba 598 s restantes: confirma los 2 s de la ejecución 1. Después de este job lo esperable son unos 595 s; el próximo `check-account`, que no gasta QPU, mostrará la cifra real.
- El run de Actions duró unos 45 s (de `prepared` a `validated`) y el job, unos 6 s desde su creación en IBM, pero ninguna de esas duraciones es cuota: IBM factura el tiempo de QPU del job.

### Interpretación (`estimated`)

- **Coste del lote.** Tres circuitos con 1024 shots cada uno costaron 3 s en un job. La ejecución 1 costó 2 s por un solo circuito, así que tres jobs separados habrían costado unos 6 s: el lote ahorró aproximadamente la mitad. Los dos usos facturados son segundos enteros, lo que sugiere que IBM redondea al segundo (hipótesis pendiente de comprobar con más jobs, relevante para [#98](https://github.com/clevervi/Umbral/issues/98)).
- **Degradación con el tamaño.** Los disparos fuera de 0…0 y 1…1 pasan del 2,9 % (n = 2) al 3,3 % (n = 3) y al 5,4 % (n = 5). Una aproximación de primer orden, sumando los errores de lectura de los qubits medidos y los de las `cz` usadas, predice 2,7 %, 4,2 % y 5,4 %. La lectura vuelve a ser la contribución dominante; es una estimación, no una descomposición medida del error.
- **Asimetría 0…0 frente a 1…1.** Entre los resultados ideales, 0…0 representa el 51,8 %, el 50,1 % y el 52,4 %. La tendencia de la ejecución 1 (53,1 %) no se repite de forma consistente: con una ejecución por tamaño no se puede afirmar un sesgo.
- **Comparación entre procesadores.** El Bell dio P(ideal) = 0,970 en `ibm_marrakesh` y 0,971 en `ibm_kingston`, con intervalos solapados. Son procesadores y calibraciones distintos: la coincidencia no implica que rindan igual en general.

### Limitaciones

- Es una sola ejecución en un procesador concreto con la calibración de ese momento.
- Los tres circuitos comparten qubits físicos, calibración y ventana de ejecución: sus resultados no son independientes entre sí.
- Son cuentas en bruto, sin mitigación de errores.
- Mide poblaciones, no entrelazamiento.
- Usa 5 qubits de 156 y profundidad 20 como máximo. No dice nada sobre la viabilidad de algoritmos criptográficos de tamaño real ([UMBRAL-0008](../decisions/UMBRAL-0008-alcance-cientifico-y-etica.md)).

## Ejecución 3: GHZ de 2, 3 y 5 qubits con mitigación de lectura M3 en `ibm_marrakesh`

Registro [`hardware-run-01a26142-d8f5-7737-aa9b-726438f8f0e6.json`](hardware-runs/hardware-run-01a26142-d8f5-7737-aa9b-726438f8f0e6.json) (`hardware_run.v2`, `run_id` `01a26142-d8f5-7737-aa9b-726438f8f0e6`). Es la primera ejecución con la estimación de coste antes del envío ([#98](https://github.com/clevervi/Umbral/issues/98)) y con mitigación de lectura M3 calibrada en el mismo job ([#101](https://github.com/clevervi/Umbral/issues/101)). Los 3 circuitos del experimento y los 8 de calibración viajaron como 11 PUB de un solo `Sampler.run`: la calibración no añadió jobs.

### Ejecución

| Campo | Valor |
|---|---|
| Procesador | `ibm_marrakesh`, Heron r2, 156 qubits, versión 1.0.21 |
| Job | `dcdf4qlorb1c738sc7k0`, estado del proveedor `DONE` |
| Tiempos de IBM (UTC) | creado 18:41:46.96, en ejecución 18:41:48.21, terminado 18:41:55.43 |
| Circuitos | `bell`, `ghz3` y `ghz5`, como en la ejecución 2, más 8 circuitos de calibración balanceada (`m3_cal_0` a `m3_cal_7`) sobre los qubits [0, 1, 2, 3, 4] |
| Layout | Inicial compartido [0, 1, 2, 3, 4], sin enrutado. Los circuitos de calibración se compilaron con ese mismo layout |
| Opciones | Sampler en modo job, 1024 shots por PUB, `max_execution_time` 30 s para el job completo, nivel de optimización 1, sin twirling ni desacoplamiento dinámico |
| Etiquetas | 8, el máximo de IBM, con las opciones `prefix` y `m3` en una sola etiqueta |
| Software | umbral 0.1.0.dev0 (commit `adf7e12`), adaptador `ibm.v2`, qiskit 2.6.3, qiskit-ibm-runtime 0.52.1, Python 3.12.16 |

### Resultados y validación (cuentas en bruto)

Mismo criterio que las ejecuciones anteriores: P(0…0 o 1…1) con intervalo de Wilson al 95 %, **pass** si el límite inferior supera 0,5. La validación y el veredicto usan solo las cuentas en bruto.

| Circuito | Qubits | Puertas transpiladas | Profundidad | 0…0 / 1…1 | P(ideal) — `hardware_measured` | IC 95 % (Wilson) | TVD | Fidelidad de Hellinger | Veredicto |
|---|---:|---|---:|---|---:|---|---:|---:|---|
| `bell` | 2 | 1 `cz`, 3 `sx`, 6 `rz` | 8 | 525 / 465 | 990/1024 = 0,9668 | [0,9540, 0,9761] | 0,0459 | 0,9659 | **pass** |
| `ghz3` | 3 | 2 `cz`, 5 `sx`, 10 `rz` | 12 | 485 / 494 | 979/1024 = 0,9561 | [0,9417, 0,9670] | 0,0439 | 0,9560 | **pass** |
| `ghz5` | 5 | 4 `cz`, 9 `sx`, 18 `rz` | 20 | 497 / 448 | 945/1024 = 0,9229 | [0,9049, 0,9377] | 0,0771 | 0,9222 | **pass** |

### Mitigación de lectura M3

Cifras corregidas con las matrices de asignación medidas en este mismo job. Son cuasiprobabilidades: suman 1 y pueden ser negativas o superar 1. No tienen intervalo de confianza, y su dispersión estadística es mayor que la de las brutas en un factor √‖W⁻¹‖₁² de 1,09, 1,11 y 1,19.

| Circuito | P(ideal) bruta — `hardware_measured` | P(ideal) mitigada — `hardware_mitigated` | TVD bruta | TVD mitigada | Distancia de Hamming | ‖W⁻¹‖₁² |
|---|---:|---:|---:|---:|---:|---:|
| `bell` | 0,9668 | 1,0013 | 0,0459 | 0,0297 | 2 | 1,19 |
| `ghz3` | 0,9561 | 0,9969 | 0,0439 | 0,0219 | 3 | 1,24 |
| `ghz5` | 0,9229 | 0,9860 | 0,0771 | 0,0359 | 3 | 1,41 |

Calibración de lectura medida en el job (8 circuitos de 1024 shots, cada qubit preparado en 0 y en 1 en la mitad de ellos), comparada con la que IBM publicaba para esos qubits:

| Qubit físico | P(0\|0) — `hardware_measured` | P(1\|1) — `hardware_measured` | Error medio en el job | Error de lectura según IBM |
|---:|---:|---:|---:|---:|
| 0 | 0,9980 | 0,9841 | 0,89 % | 1,46 % |
| 1 | 0,9731 | 0,9744 | 2,62 % | 1,73 % |
| 2 | 0,9985 | 0,9895 | 0,60 % | 0,46 % |
| 3 | 0,9941 | 0,9927 | 0,66 % | 0,46 % |
| 4 | 0,9814 | 0,9729 | 2,28 % | 3,71 % |

### Calibración de los qubits usados

Datos de `job.properties()`, con última actualización a las 17:39:47 UTC, 1 h 2 min antes del job.

| Qubit físico | T1 | T2 | Error de lectura |
|---:|---:|---:|---:|
| 0 | 165 µs | 30,6 µs | 1,46 % |
| 1 | 211 µs | 169 µs | 1,73 % |
| 2 | 199 µs | 266 µs | 0,46 % |
| 3 | 320 µs | 198 µs | 0,46 % |
| 4 | 138 µs | 120 µs | 3,71 % |

Errores de la puerta `cz`: 0,246 % (0–1), 0,144 % (1–2), 0,206 % (2–3) y 0,224 % (3–4).

### Uso de la cuota de Open Plan

- Antes del envío, UMBRAL estimó 5,94 s (`estimated`) con la fórmula de IBM: 2 s + 350 µs × 11 PUB × 1024 shots. IBM facturó **5 s**. Sin M3, el mismo experimento se estima en 3,08 s.
- Al verificar la cuenta, antes de enviar, IBM informaba 595 s restantes: confirma los 2 s y 3 s de las ejecuciones 1 y 2. Después de este job lo esperable son unos 590 s; el próximo `check-account` mostrará la cifra real.

### Interpretación (`estimated`)

- **Estimación frente a facturación.** En las tres ejecuciones, lo facturado (2 s, 3 s y 5 s) es un número entero de segundos y nunca supera la estimación (2,36 s, 3,08 s y 5,94 s). La fórmula funciona como cota conservadora para la barrera de coste. Las tres cifras coinciden con la estimación truncada al segundo, pero tres jobs no bastan para afirmar cómo redondea IBM.
- **Coste de la mitigación.** Los 8 circuitos de calibración subieron la estimación de 3,08 s a 5,94 s. Lo facturado pasó de 3 s (ejecución 2, en `ibm_kingston`) a 5 s, aunque son procesadores distintos.
- **Efecto de M3.** La mitigación lleva P(ideal) a 1,001, 0,997 y 0,986 y reduce la TVD a menos de la mitad en `ghz3` y `ghz5`. Lo que queda fuera de 0…0 y 1…1 tras mitigar (−0,1 %, 0,3 % y 1,4 %) es del mismo orden que la suma de los errores de `cz` publicados para esos qubits (0,25 %, 0,39 % y 0,82 %). Encaja con que M3 corrige la lectura pero no las puertas, aunque no es una descomposición medida del error.
- **Calibración en el job frente a la publicada.** El error de lectura medido en el job difiere hasta 1,4 puntos del que IBM publicaba una hora antes (qubit 4: 2,28 % frente a 3,71 %; qubit 1: 2,62 % frente a 1,73 %). Esto justifica calibrar dentro del mismo job. Además, los valores publicados para los qubits 0 y 1 son idénticos a los de la ejecución 1, aunque su `last_update` cambió.
- **Repetición del Bell en el mismo procesador.** El Bell bruto dio 0,967 sobre los qubits [0, 1] de `ibm_marrakesh`, y 0,970 en la ejecución 1 con los mismos qubits. Los intervalos se solapan.

### Limitaciones

- Es una sola ejecución en un procesador concreto con la calibración de ese momento.
- Los 11 PUB comparten qubits físicos, calibración y ventana de ejecución: sus resultados no son independientes entre sí, y la calibración M3 corrige con datos del mismo job.
- M3 supone errores de lectura independientes por qubit y corrige solo la lectura. Las cifras mitigadas no tienen intervalo de confianza y no sustituyen a las brutas, que son las que deciden el veredicto.
- Mide poblaciones, no entrelazamiento: la certificación por oscilaciones de paridad es [#104](https://github.com/clevervi/Umbral/issues/104).
- Usa 5 qubits de 156 y profundidad 20 como máximo. No dice nada sobre la viabilidad de algoritmos criptográficos de tamaño real ([UMBRAL-0008](../decisions/UMBRAL-0008-alcance-cientifico-y-etica.md)).

## Ejecución 4: GHZ de 2, 3 y 5 qubits con 4096 shots y M3 en `ibm_marrakesh`

Registro [`hardware-run-01a2617b-b070-7842-86a8-d52fe2e572ea.json`](hardware-runs/hardware-run-01a2617b-b070-7842-86a8-d52fe2e572ea.json) (`hardware_run.v2`, `run_id` `01a2617b-b070-7842-86a8-d52fe2e572ea`). Es la primera ejecución con 4096 shots por circuito y con el tope de ejecuciones por job ([#97](https://github.com/clevervi/Umbral/issues/97)). Repite la ejecución 3 una hora después, con el mismo experimento, los mismos qubits físicos y la misma mitigación, y solo cambian los shots. El job tuvo 11 PUB · 4096 shots = 45 056 ejecuciones, el 69 % del tope de 65 536.

### Ejecución

| Campo | Valor |
|---|---|
| Procesador | `ibm_marrakesh`, Heron r2, 156 qubits, versión 1.0.21 |
| Job | `dcdg1u5orb1c738sde60`, estado del proveedor `DONE` |
| Tiempos de IBM (UTC) | creado 19:43:52.41, en ejecución 19:43:53.54, terminado 19:44:10.48 |
| Circuitos | `bell`, `ghz3` y `ghz5` más 8 circuitos de calibración balanceada (`m3_cal_0` a `m3_cal_7`) sobre los qubits [0, 1, 2, 3, 4], como en la ejecución 3 |
| Layout | Inicial compartido [0, 1, 2, 3, 4], sin enrutado; finales [0, 1], [0, 1, 2] y [0, 1, 2, 3, 4] |
| Opciones | Sampler en modo job, 4096 shots por PUB, `max_execution_time` 30 s para el job completo, tope de 65 536 ejecuciones, nivel de optimización 1, sin twirling ni desacoplamiento dinámico |
| Etiquetas | 8, el máximo de IBM |
| Software | umbral 0.1.0.dev0 (commit `4996cae`), adaptador `ibm.v2`, qiskit 2.6.3, qiskit-ibm-runtime 0.52.1, Python 3.12.16 |

### Resultados y validación (cuentas en bruto)

Mismo criterio que las ejecuciones anteriores: P(0…0 o 1…1) con intervalo de Wilson al 95 %, **pass** si el límite inferior supera 0,5. La validación y el veredicto usan solo las cuentas en bruto. Las puertas y la profundidad transpiladas son las mismas que en la ejecución 3.

| Circuito | Qubits | Profundidad | 0…0 / 1…1 | P(ideal) — `hardware_measured` | IC 95 % (Wilson) | TVD | Fidelidad de Hellinger | Veredicto |
|---|---:|---:|---|---:|---|---:|---:|---|
| `bell` | 2 | 8 | 2002 / 1898 | 3900/4096 = 0,9521 | [0,9452, 0,9583] | 0,0479 | 0,9520 | **pass** |
| `ghz3` | 3 | 12 | 2001 / 1833 | 3834/4096 = 0,9360 | [0,9281, 0,9431] | 0,0640 | 0,9356 | **pass** |
| `ghz5` | 5 | 20 | 1880 / 1749 | 3629/4096 = 0,8860 | [0,8759, 0,8954] | 0,1140 | 0,8857 | **pass** |

### Mitigación de lectura M3

Cifras corregidas con las matrices de asignación medidas en este mismo job. Son cuasiprobabilidades sin intervalo de confianza, y su dispersión estadística es mayor que la de las brutas en un factor √‖W⁻¹‖₁² de 1,09, 1,10 y 1,20.

| Circuito | P(ideal) bruta — `hardware_measured` | P(ideal) mitigada — `hardware_mitigated` | TVD bruta | TVD mitigada | Distancia de Hamming | ‖W⁻¹‖₁² |
|---|---:|---:|---:|---:|---:|---:|
| `bell` | 0,9521 | 0,9801 | 0,0479 | 0,0199 | 2 | 1,19 |
| `ghz3` | 0,9360 | 0,9669 | 0,0640 | 0,0355 | 3 | 1,22 |
| `ghz5` | 0,8860 | 0,9473 | 0,1140 | 0,0566 | 3 | 1,43 |

Calibración de lectura medida en el job (8 circuitos de 4096 shots), comparada con la de la ejecución 3 y con la que IBM publicaba:

| Qubit físico | P(0\|0) — `hardware_measured` | P(1\|1) — `hardware_measured` | Error medio en el job | Error medio en la ejecución 3 | Error de lectura según IBM |
|---:|---:|---:|---:|---:|---:|
| 0 | 0,9987 | 0,9883 | 0,65 % | 0,89 % | 1,46 % |
| 1 | 0,9857 | 0,9682 | 2,31 % | 2,62 % | 1,73 % |
| 2 | 0,9985 | 0,9949 | 0,33 % | 0,60 % | 0,46 % |
| 3 | 0,9940 | 0,9872 | 0,94 % | 0,66 % | 0,46 % |
| 4 | 0,9782 | 0,9715 | 2,51 % | 2,28 % | 3,71 % |

### Calibración de los qubits usados

Los valores de `job.properties()` (T1, T2, error de lectura y errores de `cz` y `rzz`) son idénticos, qubit a qubit, a los de la [ejecución 3](#calibración-de-los-qubits-usados-2), aunque su `last_update` pasó de 17:39:47 a 18:20:11 UTC, 1 h 24 min antes de este job.

### Uso de la cuota de Open Plan

- Antes del envío, UMBRAL estimó 17,77 s (`estimated`): 2 s + 350 µs × 11 PUB × 4096 shots. IBM facturó **14 s**. Sin M3, el mismo experimento con 4096 shots se estima en 6,30 s.
- IBM registra 16,9 s entre «en ejecución» y «terminado» (7,2 s en la ejecución 3, que facturó 5 s).
- Al verificar la cuenta, antes de enviar, IBM informaba 590 s restantes: confirma los 5 s de la ejecución 3. Después de este job lo esperable son unos 576 s; el próximo `check-account` mostrará la cifra real. Las 4 ejecuciones suman 24 s facturados.

### Interpretación (`estimated`)

- **Intervalos más estrechos.** Con 4 veces más shots, la semianchura del IC 95 % baja de ±1,11, ±1,26 y ±1,64 puntos (ejecución 3) a ±0,65, ±0,75 y ±0,97. No llega a la mitad exacta porque P(ideal) también bajó.
- **Deriva en una hora.** Con los mismos qubits, circuitos y mitigación, P(ideal) bruta bajó respecto a la ejecución 3, enviada 1 h 2 min antes. Contraste de dos proporciones, bilateral:

  | Circuito | Ejecución 3 (1024 shots) | Ejecución 4 (4096 shots) | Diferencia | z | p | Mitigada 3 → 4 |
  |---|---:|---:|---:|---:|---:|---:|
  | `bell` | 0,9668 | 0,9521 | −1,5 puntos | 2,02 | 0,043 | 1,001 → 0,980 |
  | `ghz3` | 0,9561 | 0,9360 | −2,0 puntos | 2,41 | 0,016 | 0,997 → 0,967 |
  | `ghz5` | 0,9229 | 0,8860 | −3,7 puntos | 3,42 | 0,0006 | 0,986 → 0,947 |

  Con corrección de Bonferroni para tres contrastes (p · 3 = 0,13, 0,048 y 0,002), la caída de `ghz5` es clara, la de `ghz3` queda justo en el límite de 0,05 y la del Bell no es significativa. Los tres contrastes no son independientes, porque los circuitos de cada ejecución comparten job.
- **La caída no viene de la lectura.** El error de lectura medido en el job cambió como mucho 0,3 puntos respecto a la ejecución 3, y la caída sigue después de mitigar. Lo que queda fuera de 0…0 y 1…1 tras M3 (2,0 %, 3,3 % y 5,3 %) es ahora entre 6 y 9 veces la suma de los errores de `cz` publicados para esos qubits (0,25 %, 0,39 % y 0,82 %). En la ejecución 3 era del mismo orden. Como IBM publicó los mismos valores en las dos ejecuciones, su calibración no recoge este cambio. No sabemos la causa. Son candidatas las fluctuaciones de coherencia o de error de puertas entre calibraciones, pero estos datos no permiten confirmarlo.
- **Estimación frente a facturación.** Lo facturado (14 s) queda 3,8 s por debajo de la estimación, así que la coincidencia de las ejecuciones 1 a 3 con la estimación truncada al segundo no se mantiene. Las ejecuciones 3 y 4 solo difieren en los shots, y la 4 facturó 9 s más por 33 792 ejecuciones más. Eso son unos 266 µs por ejecución, o entre 237 y 296 µs si cada cifra facturada se aparta hasta 1 s del tiempo real por redondeo. Con 266 µs, la recta pasa por unos 2,0 s con cero ejecuciones, como el coste fijo de IBM. La fórmula supone 350 µs por ejecución, un 30 % más que lo observado con estos circuitos cortos, y sigue siendo una cota conservadora para la barrera de coste. Son solo dos puntos.

### Limitaciones

- Es una sola ejecución en un procesador concreto con la calibración de ese momento. La comparación con la ejecución 3 son dos instantes, no una medida continua de la deriva.
- Los 11 PUB comparten qubits físicos, calibración y ventana de ejecución: sus resultados no son independientes entre sí, y la calibración M3 corrige con datos del mismo job.
- M3 supone errores de lectura independientes por qubit y corrige solo la lectura. Las cifras mitigadas no tienen intervalo de confianza y no sustituyen a las brutas, que son las que deciden el veredicto.
- Mide poblaciones, no entrelazamiento: la certificación por oscilaciones de paridad es [#104](https://github.com/clevervi/Umbral/issues/104).
- Usa 5 qubits de 156 y profundidad 20 como máximo. No dice nada sobre la viabilidad de algoritmos criptográficos de tamaño real ([UMBRAL-0008](../decisions/UMBRAL-0008-alcance-cientifico-y-etica.md)).

## Ejecución 5: GHZ de 8 qubits con M3 en `ibm_marrakesh`

Registro [`hardware-run-01a262e3-2280-7464-a07a-e69332d92983.json`](hardware-runs/hardware-run-01a262e3-2280-7464-a07a-e69332d92983.json) (`hardware_run.v2`, `run_id` `01a262e3-2280-7464-a07a-e69332d92983`). Es la primera ejecución por encima de 5 qubits. Usa la etapa de 8 qubits, que se aprobó con la [predicción con ruido](noise-predictions.md) de `ghz8` en el mismo backend ([#102](https://github.com/clevervi/Umbral/issues/102)). El job tuvo 17 PUB · 2048 shots = 34 816 ejecuciones: con 4096 shots, los 16 circuitos de calibración M3 habrían superado el tope de 65 536.

### Ejecución

| Campo | Valor |
|---|---|
| Procesador | `ibm_marrakesh`, Heron r2, 156 qubits, versión 1.0.21 |
| Job | `dcdlpvnamn1s73aqbjm0`, estado del proveedor `DONE` |
| Tiempos de IBM (UTC) | creado 02:16:30.34, en ejecución 02:16:32.24, terminado 02:16:47.55 (2026-12-11) |
| Circuitos | `ghz8` más 16 circuitos de calibración balanceada sobre los qubits [0, 1, 2, 3, 4, 5, 6, 7] |
| Circuito transpilado | layout físico [0, 1, 2, 3, 4, 5, 6, 7], sin enrutado, profundidad 32: 7 `cz`, 15 `sx`, 30 `rz` y 8 medidas. Es el mismo QASM que simuló la predicción |
| Opciones | Sampler en modo job, 2048 shots por PUB, `max_execution_time` 30 s para el job completo, tope de 65 536 ejecuciones, nivel de optimización 1, sin twirling ni desacoplamiento dinámico |
| Etiquetas | 8, el máximo de IBM |
| Software | umbral 0.1.0.dev0 (commit `247498c`), adaptador `ibm.v2`, qiskit 2.6.3, qiskit-ibm-runtime 0.52.1, Python 3.12.16 |

### Resultados y validación (cuentas en bruto)

Mismo criterio que las ejecuciones anteriores: P(0…0 o 1…1) con intervalo de Wilson al 95 %, **pass** si el límite inferior supera 0,5. La validación y el veredicto usan solo las cuentas en bruto.

| Circuito | Qubits | Profundidad | 0…0 / 1…1 | P(ideal) — `hardware_measured` | IC 95 % (Wilson) | TVD | Fidelidad de Hellinger | Veredicto |
|---|---:|---:|---|---:|---|---:|---:|---|
| `ghz8` | 8 | 32 | 898 / 829 | 1727/2048 = 0,8433 | [0,8269, 0,8584] | 0,1567 | 0,8429 | **pass** |

Los resultados erróneos más frecuentes son `11111110` (2,4 %) y `00000001` (1,6 %), que difieren de los ideales solo en el qubit 7. M3 los baja a 0,7 % y 0,3 %, así que vienen sobre todo de la lectura de ese qubit, la peor de este job.

### Mitigación de lectura M3

Cifras corregidas con las matrices de asignación medidas en este mismo job. Son cuasiprobabilidades sin intervalo de confianza, y su dispersión estadística es mayor que la de las brutas en un factor √‖W⁻¹‖₁² de 1,31.

| Circuito | P(ideal) bruta — `hardware_measured` | P(ideal) mitigada — `hardware_mitigated` | TVD bruta | TVD mitigada | Distancia de Hamming | ‖W⁻¹‖₁² |
|---|---:|---:|---:|---:|---:|---:|
| `ghz8` | 0,8433 | 0,9432 | 0,1567 | 0,0759 | 3 | 1,71 |

Calibración de lectura medida en el job (16 circuitos de 2048 shots), comparada con la que IBM publicaba al ejecutar y con la que usó la predicción:

| Qubit físico | P(0\|0) — `hardware_measured` | P(1\|1) — `hardware_measured` | Error medio en el job | Error de lectura según IBM al ejecutar | Error de lectura en la predicción |
|---:|---:|---:|---:|---:|---:|
| 0 | 0,9982 | 0,9910 | 0,54 % | 0,56 % | 1,46 % |
| 1 | 0,9846 | 0,9789 | 1,82 % | 2,20 % | 1,73 % |
| 2 | 0,9997 | 0,9821 | 0,91 % | 1,11 % | 0,46 % |
| 3 | 0,9889 | 0,9911 | 1,00 % | 0,78 % | 0,46 % |
| 4 | 0,9730 | 0,9706 | 2,82 % | 1,65 % | 3,71 % |
| 5 | 0,9989 | 0,9936 | 0,38 % | 0,92 % | 0,42 % |
| 6 | 0,9969 | 0,9932 | 0,49 % | 0,96 % | 0,55 % |
| 7 | 0,9709 | 0,9586 | 3,53 % | 2,50 % | 2,76 % |

### Calibración de los qubits usados

`job.properties()` tiene `last_update` 2026-12-11 01:53:02 UTC, 23 min antes del job. Frente a la calibración que usó la predicción (2026-12-10 18:20:11), T1, T2 y los errores de `cz` y `rzz` de los qubits 0 a 7 son los mismos y solo cambia el error de lectura (tabla anterior). Errores de `cz` publicados: 0,25 % (0–1), 0,14 % (1–2), 0,21 % (2–3), 0,22 % (3–4), 0,22 % (4–5), 0,30 % (5–6) y 0,32 % (6–7), que suman 1,66 %.

### Uso de la cuota de Open Plan

- Antes del envío, UMBRAL estimó 14,19 s (`estimated`): 2 s + 350 µs × 17 PUB × 2048 shots. IBM facturó **11 s**. Sin M3, `ghz8` con 4096 shots se estima en 3,43 s.
- IBM registra 15,3 s entre «en ejecución» y «terminado».
- Al verificar la cuenta, antes de enviar, IBM informaba 576 s restantes: confirma los 14 s de la ejecución 4. Después de este job lo esperable son unos 565 s. Las 5 ejecuciones suman 35 s facturados.

### Interpretación (`estimated`)

- **La predicción se cumple en el veredicto y es optimista en la cifra.** La predicción con ruido daba P(ideal) = 0,874 con 4096 shots (`simulated`), y la QPU dio 0,843 [0,827, 0,858], 3,1 puntos menos. El error medido es 1,24 veces el predicho, dentro de lo visto al contrastar la predicción de `ghz_sizes` con la ejecución 4 (de 1,35 a 1,61 veces). La corrección pesimista con la que se aprobó la etapa (≈ 0,80) era conservadora. La fidelidad de Hellinger entre la distribución predicha y la medida es 0,964.
- **La lectura publicada cambió entre la predicción y el envío.** IBM renovó la calibración de lectura a las 01:53 y el qubit 4, el peor según la calibración que usó la predicción (3,71 %), pasó a 1,65 %. La predicción esperaba que el error más frecuente fuera el del qubit 4 (`11110111`, 2,9 %), y salió un 1,1 %. En el job, el peor fue el qubit 7 (3,53 % medido frente a 2,50 % publicado). T1, T2 y los errores de las puertas de dos qubits, que el registro sí guarda, no cambiaron.
- **Tras M3 queda un error del 5,7 %.** Es 3,4 veces la suma de los errores de `cz` publicados (1,66 %). Es casi lo mismo que dejó `ghz5` en la ejecución 4 (0,947 mitigada) con 4 `cz` en vez de 7. Las dos ejecuciones distan 6,5 horas y la deriva entre las ejecuciones 3 y 4 ya llegó a 3,7 puntos en una hora, así que no se puede atribuir la diferencia al tamaño. Para medir cómo crece el error con n hacen falta `ghz5` y `ghz8` en el mismo job.
- **Estimación frente a facturación.** Con un coste fijo de 2 s, los 11 s facturados equivalen a unos 258 µs por ejecución, o entre 230 y 287 µs si lo facturado se aparta hasta 1 s del tiempo real por redondeo. Coincide con los 266 µs de la ejecución 4. La fórmula sigue siendo una cota conservadora para la barrera de coste.

### Limitaciones

- Es una sola ejecución en un procesador concreto con la calibración de ese momento.
- Los 17 PUB comparten qubits físicos, calibración y ventana de ejecución, y la calibración M3 corrige con datos del mismo job.
- M3 supone errores de lectura independientes por qubit y corrige solo la lectura. Las cifras mitigadas no tienen intervalo de confianza y no sustituyen a las brutas, que son las que deciden el veredicto.
- Mide poblaciones, no entrelazamiento: la certificación por oscilaciones de paridad es [#104](https://github.com/clevervi/Umbral/issues/104).
- Usa 8 qubits de 156 y profundidad 32. No dice nada sobre la viabilidad de algoritmos criptográficos de tamaño real ([UMBRAL-0008](../decisions/UMBRAL-0008-alcance-cientifico-y-etica.md)).

## Ejecución 6: fidelidad GHZ por oscilaciones de paridad con M3 en `ibm_marrakesh`

Registro [`hardware-run-01a2631e-ca30-7895-94b8-93b033155b1d.json`](hardware-runs/hardware-run-01a2631e-ca30-7895-94b8-93b033155b1d.json) (`hardware_run.v2`, `run_id` `01a2631e-ca30-7895-94b8-93b033155b1d`). Es la primera ejecución que certifica entrelazamiento, y no solo poblaciones: mide la fidelidad con el GHZ, F = (P + C)/2, para n = 2, 3, 5 y 8 en un solo job ([#104](https://github.com/clevervi/Umbral/issues/104), [METHODOLOGY §2](../methodology/METHODOLOGY.md#2-clasificación-de-la-evidencia)). `ghz_parity` se aprobó con su [predicción con ruido](noise-predictions.md#ghz_parity-fidelidad-ghz-por-oscilaciones-de-paridad), y este job usa los mismos 28 circuitos transpilados y la misma calibración publicada que ella. El job tuvo 28 + 16 = 44 PUB · 1024 shots = 45 056 ejecuciones: con M3 y 2048 shots habría superado el tope de 65 536.

### Ejecución

| Campo | Valor |
|---|---|
| Procesador | `ibm_marrakesh`, Heron r2, 156 qubits, versión 1.0.21 |
| Job | `dcdmoh8m0k8s738lbum0`, estado del proveedor `DONE` |
| Tiempos de IBM (UTC) | creado 03:21:41.79, en ejecución 03:21:43.41, terminado 03:22:02.56 (2026-12-11) |
| Circuitos | 4 GHZ medidos tal cual (`bell`, `ghz3`, `ghz5` y `ghz8`), que dan las poblaciones; 24 circuitos de fase (3, 5, 7 y 9 para n = 2, 3, 5 y 8), que dan la coherencia; y 16 circuitos de calibración balanceada sobre los qubits [0, 1, 2, 3, 4, 5, 6, 7] |
| Circuitos transpilados | layout compartido [0, 1, 2, 3, 4, 5, 6, 7], sin enrutado (n − 1 `cz` en cada circuito), profundidad de 8 (`bell`) a 34 (fases de `ghz8`). `ghz8` tiene 7 `cz`, 15 `sx`, 30 `rz` y 8 medidas, y `ghz8_phi1`, 7 `cz`, 23 `sx`, 45 `rz` y 8 medidas. Los 28 QASM son idénticos a los que simuló la predicción |
| Opciones | Sampler en modo job, 1024 shots por PUB, `max_execution_time` 30 s para el job completo, tope de 65 536 ejecuciones, nivel de optimización 1, sin twirling ni desacoplamiento dinámico |
| Etiquetas | 8, el máximo de IBM |
| Software | umbral 0.1.0.dev0 (commit `4d2ed40`), adaptador `ibm.v2`, qiskit 2.6.3, qiskit-ibm-runtime 0.52.1, Python 3.12.16 |

### Fidelidad GHZ (cuentas en bruto)

Criterio del experimento: F = (P + C)/2 por tamaño, con P = P(0…0) + P(1…1) y C = 2|I_n|, la componente de frecuencia n de la paridad en N fases equiespaciadas (N, el menor impar mayor que n), con intervalo normal al 95 % por propagación de errores. Cada tamaño pasa si el límite inferior supera 0,5, el umbral del entrelazamiento genuino de n qubits. El veredicto usa solo las cuentas en bruto. La referencia ideal (`simulated`, motor `reference`) da P = C = F = 1.

| n | Fases | P — `hardware_measured` | C ± σ — `hardware_measured` | θ (rad) | F [IC 95 %] — `hardware_measured` | Veredicto | F predicha — `simulated` | F mitigada — `hardware_mitigated` |
|---:|---:|---:|---:|---:|---|---|---:|---:|
| 2 | 3 | 0,962 | 0,964 ± 0,014 | −0,001 | 0,963 [0,948, 0,978] | **pass** | 0,955 | 1,006 |
| 3 | 5 | 0,958 | 0,914 ± 0,012 | 0,019 | 0,936 [0,923, 0,949] | **pass** | 0,937 | 0,987 |
| 5 | 7 | 0,919 | 0,855 ± 0,011 | −0,002 | 0,887 [0,873, 0,901] | **pass** | 0,896 | 0,974 |
| 8 | 9 | 0,854 | 0,740 ± 0,011 | −0,114 | 0,797 [0,781, 0,812] | **pass** | 0,828 | 0,904 |

Veredicto del experimento: **pass**. El límite inferior de F supera 0,5 en los cuatro tamaños, por 37 desviaciones típicas o más.

### Oscilación de paridad de 8 qubits

Cada circuito de fase tiene además su propia validación: pasa si el intervalo al 95 % de su paridad excluye 0 con el signo de la ideal. Pasan 23 de los 24. El que no pasa es `ghz8_phi2`, que queda **inconclusive**. Su paridad ideal es pequeña (0,174), y con la coherencia y la fase medidas se espera 0,045, así que con 1024 shots su intervalo contiene 0.

| j | φ_j | Paridad ideal — `simulated` | Paridad predicha — `simulated` | Paridad medida [IC 95 %] — `hardware_measured` | C cos(8φ_j + θ) con C y θ medidos | Veredicto |
|---:|---:|---:|---:|---|---:|---|
| 0 | 0° | 1,000 | 0,750 | 0,756 [0,716, 0,796] | 0,735 | pass |
| 1 | 40° | 0,766 | 0,570 | 0,541 [0,490, 0,593] | 0,509 | pass |
| 2 | 80° | 0,174 | 0,143 | 0,051 [−0,010, 0,112] | 0,045 | inconclusive |
| 3 | 120° | −0,500 | −0,400 | −0,453 [−0,508, −0,399] | −0,440 | pass |
| 4 | 160° | −0,940 | −0,750 | −0,699 [−0,743, −0,655] | −0,719 | pass |
| 5 | 200° | −0,940 | −0,750 | −0,637 [−0,684, −0,589] | −0,662 | pass |
| 6 | 240° | −0,500 | −0,400 | −0,283 [−0,342, −0,224] | −0,295 | pass |
| 7 | 280° | 0,174 | 0,143 | 0,221 [0,161, 0,280] | 0,210 | pass |
| 8 | 320° | 0,766 | 0,570 | 0,607 [0,559, 0,656] | 0,617 | pass |

Las 9 paridades medidas se apartan de C cos(8φ_j + θ) como mucho 1,2 desviaciones típicas. La asimetría entre fases simétricas (j = 2 y 7, 3 y 6, 4 y 5) es la huella de θ.

### Poblaciones (cuentas en bruto)

Los 4 circuitos medidos tal cual llevan también la validación de `ghz.v1`: P(0…0 o 1…1) con intervalo de Wilson al 95 %, **pass** si el límite inferior supera 0,5.

| Circuito | Qubits | Profundidad | 0…0 / 1…1 | P(ideal) — `hardware_measured` | IC 95 % (Wilson) | TVD | Veredicto |
|---|---:|---:|---|---:|---|---:|---|
| `bell` | 2 | 8 | 495 / 490 | 985/1024 = 0,9619 | [0,9484, 0,9720] | 0,0381 | **pass** |
| `ghz3` | 3 | 12 | 496 / 485 | 981/1024 = 0,9580 | [0,9439, 0,9687] | 0,0420 | **pass** |
| `ghz5` | 5 | 20 | 496 / 445 | 941/1024 = 0,9189 | [0,9006, 0,9341] | 0,0811 | **pass** |
| `ghz8` | 8 | 32 | 446 / 428 | 874/1024 = 0,8535 | [0,8305, 0,8739] | 0,1465 | **pass** |

### Mitigación de lectura M3

Cifras corregidas con las matrices de asignación medidas en este mismo job. Son cuasiprobabilidades sin intervalo de confianza. Su dispersión es mayor que la de las brutas en un factor √‖W⁻¹‖₁², que va de 1,07 (`bell`) a 1,30 (fases de `ghz8`).

| n | P mitigada | C mitigada | F mitigada | θ mitigada (rad) | TVD de poblaciones bruta / mitigada | ‖W⁻¹‖₁² de poblaciones |
|---:|---:|---:|---:|---:|---|---:|
| 2 | 0,990 | 1,023 | 1,006 | −0,001 | 0,038 / 0,010 | 1,15 |
| 3 | 0,993 | 0,982 | 0,987 | 0,018 | 0,042 / 0,013 | 1,21 |
| 5 | 0,978 | 0,969 | 0,974 | −0,002 | 0,081 / 0,051 | 1,35 |
| 8 | 0,945 | 0,863 | 0,904 | −0,117 | 0,146 / 0,070 | 1,61 |

Para n = 2, C y F mitigadas superan 1, lo que ningún estado físico puede dar. Es la incertidumbre de las cuasiprobabilidades: la C bruta de n = 2 ya tiene σ = 0,014.

Calibración de lectura medida en el job (16 circuitos de 1024 shots), comparada con la que IBM publicaba al ejecutar, que es la misma que usó la predicción:

| Qubit físico | P(0\|0) — `hardware_measured` | P(1\|1) — `hardware_measured` | Error medio en el job | Error de lectura según IBM |
|---:|---:|---:|---:|---:|
| 0 | 0,9987 | 0,9937 | 0,38 % | 0,56 % |
| 1 | 0,9784 | 0,9718 | 2,49 % | 2,20 % |
| 2 | 0,9998 | 0,9873 | 0,65 % | 1,11 % |
| 3 | 0,9934 | 0,9939 | 0,63 % | 0,78 % |
| 4 | 0,9797 | 0,9779 | 2,12 % | 1,65 % |
| 5 | 0,9988 | 0,9875 | 0,68 % | 0,92 % |
| 6 | 0,9978 | 0,9888 | 0,67 % | 0,96 % |
| 7 | 0,9695 | 0,9733 | 2,86 % | 2,50 % |

### Calibración de los qubits usados

`job.properties()` tiene `last_update` 2026-12-11 02:05:07 UTC, 1 h 16 min antes del job. Es la misma calibración que usó la predicción: T1, T2, errores de lectura y errores de `cz` y `rzz` coinciden. El qubit 0 tiene T2 = 30,6 µs, de 4 a 9 veces menos que los demás. Errores de `cz` publicados: 0,25 % (0–1), 0,14 % (1–2), 0,21 % (2–3), 0,22 % (3–4), 0,22 % (4–5), 0,30 % (5–6) y 0,32 % (6–7), que suman 0,82 % en la cadena de `ghz5` y 1,66 % en la de `ghz8`.

### Uso de la cuota de Open Plan

- Antes del envío, UMBRAL estimó 17,77 s (`estimated`): 2 s + 350 µs × 44 PUB × 1024 shots. IBM facturó **14 s**, lo mismo que en la ejecución 4, que tuvo las mismas 45 056 ejecuciones.
- IBM registra 19,2 s entre «en ejecución» y «terminado».
- Al verificar la cuenta, antes de enviar, IBM informaba 565 s restantes: confirma los 11 s de la ejecución 5. Después de este job lo esperable son unos 551 s. Las 6 ejecuciones suman 49 s facturados.

### Interpretación (`estimated`)

- **Entrelazamiento genuino de 2, 3, 5 y 8 qubits, certificado con las cuentas en bruto.** El límite inferior al 95 % de F es 0,948, 0,923, 0,873 y 0,781, todos por encima de 0,5. El veredicto no depende de la mitigación. Vale para el estado preparado y medido en este job, en los qubits 0 a 7 de `ibm_marrakesh`.
- **La predicción acierta más que en las ejecuciones anteriores.** El error medido, 1 − F, es 0,82, 1,01, 1,09 y 1,18 veces el predicho para n = 2, 3, 5 y 8, por debajo de los cocientes de 1,24 a 1,61 vistos con poblaciones. El job y la predicción usan la misma calibración publicada, como la ejecución 4 y la predicción de `ghz_sizes`; en la ejecución 5, IBM había renovado la lectura entre una y otro. La corrección pesimista con la que se aprobó el experimento daba F = 0,723 para n = 8, y la QPU dio 0,797.
- **La coherencia no se degradó más de lo predicho.** La predicción advertía que el T2 de 30,6 µs del qubit 0 podía hacer que el error de C fuera mucho mayor que el predicho. El error medido de C es de 0,59 a 1,15 veces el predicho. Para n = 2, C medida (0,964) supera a la predicha (0,939), así que el modelo penalizó este circuito más que la QPU. El T2 publicado del qubit 0 es la causa más probable.
- **Hay un giro de fase en 8 qubits.** θ = −0,114 rad (−6,5°) está a 7,4 desviaciones típicas de 0, mientras que n = 2, 3 y 5 dan |θ| ≤ 0,019 rad (1,4 desviaciones típicas como mucho). El modelo de ruido no tiene errores coherentes y predice θ = 0. Como n = 5 usa los qubits 0 a 4 y no muestra giro, este viene de los qubits 5 a 7 o de la mayor duración del circuito; este job no permite separarlos. El giro no baja F: C usa el módulo de I_n, y un GHZ con otra fase es igual de entrelazado (difiere en una rotación local). La fidelidad con el GHZ de fase 0 sería (P + C cos θ)/2 = 0,794.
- **Los cuatro tamaños comparten job, qubits y calibración.** Por eso esta curva de F frente a n no tiene la deriva entre jobs que impidió comparar `ghz5` y `ghz8` entre las ejecuciones 4 y 5. Tras M3, el error de poblaciones que queda es 2,2 % para `ghz5` y 5,5 % para `ghz8`, 2,6 y 3,3 veces la suma de los errores de `cz` publicados en sus cadenas. En la ejecución 5, `ghz8` dejó 5,7 %. Es el primer punto de la curva de degradación que usará [#92](https://github.com/clevervi/Umbral/issues/92).
- **Estimación frente a facturación.** Con un coste fijo de 2 s, los 14 s facturados equivalen a unos 266 µs por ejecución, o entre 244 y 289 µs si lo facturado se aparta hasta 1 s del tiempo real por redondeo. Coincide con las ejecuciones 4 y 5.

### Limitaciones

- Es una sola ejecución en un procesador concreto con la calibración de ese momento.
- Los 44 PUB comparten qubits físicos, calibración y ventana de ejecución, y la calibración M3 corrige con datos del mismo job.
- El intervalo de F es normal, por el método delta. C está sesgada hacia arriba en ~σ²/C, unas 2 diezmilésimas para n = 8.
- La certificación depende del dispositivo: supone que las rotaciones de análisis y la medida hacen lo que dicen, como en Monz et al. (2011). No es una prueba independiente del dispositivo ni una tomografía. F es la fidelidad con el GHZ de fase óptima, no una caracterización completa del estado.
- M3 supone errores de lectura independientes por qubit y corrige solo la lectura. Las cifras mitigadas no tienen intervalo de confianza, pueden superar 1 y no sustituyen a las brutas, que son las que deciden el veredicto.
- Usa 8 qubits de 156 y profundidad 34. No dice nada sobre la viabilidad de algoritmos criptográficos de tamaño real ([UMBRAL-0008](../decisions/UMBRAL-0008-alcance-cientifico-y-etica.md)).
