# Ejecuciones en QPU física

Issues: [#88](https://github.com/clevervi/Umbral/issues/88) (Q07), [#96](https://github.com/clevervi/Umbral/issues/96) (Q12), [#97](https://github.com/clevervi/Umbral/issues/97) (Q13), [#98](https://github.com/clevervi/Umbral/issues/98) (Q14), [#101](https://github.com/clevervi/Umbral/issues/101) (Q17), [#102](https://github.com/clevervi/Umbral/issues/102) (Q18), [#104](https://github.com/clevervi/Umbral/issues/104) (Q20), [#89](https://github.com/clevervi/Umbral/issues/89) (Q08), [#91](https://github.com/clevervi/Umbral/issues/91) (Q10) y [#135](https://github.com/clevervi/Umbral/issues/135), M10. Estado: **14 ejecuciones `hardware_measured` publicadas** (2026-12-10 a 2026-12-27), cuatro de ellas con mitigación de lectura M3. La sexta certifica entrelazamiento genuino de hasta 8 qubits. La séptima mide la QFT inversa y la estimación de fase sin mitigación, y da el límite práctico de profundidad de esos qubits. La octava ejecuta el ECDLP de juguete con etiquetas compactas: da señal sobre el azar en cinco de los seis circuitos del veredicto, que queda `inconclusive`. La novena mide piezas de aritmética reversible (una duplicación modular plegada de 120 `cz` y una suma de 2 bits de 65): los 6 circuitos dan la cadena exacta muy por encima del azar y de las nulas, y el veredicto es `pass`. La décima mide el Job A de P7 de [#140](https://github.com/clevervi/Umbral/issues/140) ([#214](https://github.com/clevervi/Umbral/issues/214)): 24 circuitos de SPAM/crosstalk, reposo y eco; los 24 dan señal sobre el azar y el análisis de fuentes queda en #214. La undécima mide el Job B de P7: 4 circuitos de amplificación de `sx` y 12 de `cz`; cuantifica la componente de bit-flip de `sx` y no mide el error total de `cz`. La duodécima (P7c) añade Ramsey/eco a varias longitudes y una secuencia sensible a la fase de `cz`: separa la precesión coherente del eco y ve la componente de fase que el Job B no veía. La decimotercera (P7d) mide 1Q Clifford RB en 5 qubits: 24 circuitos, error medio por Clifford de 0,025 % a 0,048 % y 24/24 `pass`, por encima de la estimación estrecha con la calibración de `sx`/`x`; el error total de `cz` sigue no determinado. La decimocuarta (P7e) mide Ramsey X a 10 retrasos y eco de Hahn a 5 en 5 qubits: 30/30 `pass`, T2* de 44 a 107 µs, T2 de eco de 71 a 148 µs y q0 sin acotar por arriba con la ventana de 40 µs.

Este documento registra cada ejecución de UMBRAL en hardware cuántico real. Cada fila enlaza el run de GitHub Actions que la produjo y su registro `hardware_run`, que se guarda en [`hardware-runs/`](hardware-runs/) porque los artefactos de Actions caducan a los 30 días. Cada cifra lleva su clase de evidencia ([METHODOLOGY §2](../methodology/METHODOLOGY.md#2-clasificación-de-la-evidencia)): `hardware_measured` para lo medido en la QPU, `hardware_mitigated` para las cifras corregidas con M3 (siempre junto a las brutas), `simulated` para la referencia ideal y `estimated` para las estimaciones previas al envío y las interpretaciones.

[`tests/hardware/test_published_runs.py`](../../tests/hardware/test_published_runs.py) comprueba en CI que cada registro publicado es válido y canónico, que no contiene el CRN de la instancia, que la evidencia `hardware_measured` tiene las 7 comprobaciones de procedencia, que la referencia y la validación de cada circuito se recalculan igual desde las cuentas, que las matrices de lectura y las cuasiprobabilidades M3 se recalculan igual desde las cuentas de calibración del mismo job y que este documento lo cita.

## Cómo se obtienen

- Las lanza a mano la persona propietaria con [`qpu.yml`](../../.github/workflows/qpu.yml), siguiendo la [guía de activación](../operations/qpu-activation.md). Ningún proceso automático lanza trabajos de QPU.
- Proveedor: IBM Quantum, instancia Open Plan gratuita en `us-east`. La barrera económica se verifica antes de cada envío.
- Lista cerrada de experimentos ([`umbral.hardware.experiments`](../../src/umbral/hardware/experiments.py)), 256–4096 shots por circuito (8192 y 16 384 solo en circuitos marcados), hasta 48 circuitos (24 hasta la ejecución 5), 65 536 ejecuciones y 30 s de QPU por job. Las ejecuciones 1 a 3 y la 6 usaron 1024 shots, la 4 y la 8, 4096, y la 5 y la 7, 2048. Cada experimento tiene su tope de qubits: 5, salvo `ghz8`, `ghz_parity` y `ecdlp_toy`, que usan la etapa de 8, aprobados con su [predicción con ruido](noise-predictions.md).
- Sin twirling ni desacoplamiento dinámico. La validación usa siempre las cuentas en bruto. La mitigación de lectura M3 es opcional desde la ejecución 3 y sus cifras van aparte, junto a las brutas.
- La persona propietaria lanzó el primer `check-account` y la ejecución 1 antes de activar el revisor obligatorio del Environment `ibm-quantum-open`. Desde entonces, cada ejecución necesita su aprobación: las ejecuciones 2 a 8 la pidieron y la obtuvieron.

## Registro de ejecuciones

| Fecha (UTC) | Run | Experimento | Backend | Job remoto | Shots | QPU facturada | P(ideal) [IC 95 %] | TVD | Evidencia | Registro |
|---|---|---|---|---|---:|---:|---|---:|---|---|
| 2026-12-10 15:44 | [48583966097](https://github.com/clevervi/Umbral/actions/runs/48583966097) | `bell` (`ghz.v1`, n = 2) | `ibm_marrakesh` | `dcdchjvamn1s73apu580` | 1024 | 2 s | 0,970 [0,957, 0,979] | 0,045 | `hardware_measured` | [JSON](hardware-runs/hardware-run-01a260a0-5003-7dfa-81cf-2a4f2cc655e2.json) |
| 2026-12-10 16:55 | [48598362700](https://github.com/clevervi/Umbral/actions/runs/48598362700) | `ghz_sizes` (`ghz.v1`, n = 2, 3 y 5 en un job) | `ibm_kingston` | `dcddist97ukc738r0um0` | 1024 por circuito | 3 s | 0,971 / 0,967 / 0,946 | 0,032 / 0,033 / 0,054 | `hardware_measured` | [JSON](hardware-runs/hardware-run-01a260e1-4d54-77a2-862f-5eee43a0434e.json) |
| 2026-12-10 18:41 | [48617701703](https://github.com/clevervi/Umbral/actions/runs/48617701703) | `ghz_sizes` con M3 (n = 2, 3 y 5 + 8 circuitos de calibración en un job) | `ibm_marrakesh` | `dcdf4qlorb1c738sc7k0` | 1024 por circuito | 5 s (estimado 5,94 s) | 0,967 / 0,956 / 0,923 | 0,046 / 0,044 / 0,077 | `hardware_measured` (brutas) | [JSON](hardware-runs/hardware-run-01a26142-d8f5-7737-aa9b-726438f8f0e6.json) |
| 2026-12-10 19:43 | [48631465102](https://github.com/clevervi/Umbral/actions/runs/48631465102) | `ghz_sizes` con M3 (n = 2, 3 y 5 + 8 circuitos de calibración en un job) | `ibm_marrakesh` | `dcdg1u5orb1c738sde60` | 4096 por circuito | 14 s (estimado 17,77 s) | 0,952 / 0,936 / 0,886 | 0,048 / 0,064 / 0,114 | `hardware_measured` (brutas) | [JSON](hardware-runs/hardware-run-01a2617b-b070-7842-86a8-d52fe2e572ea.json) |
| 2026-12-11 02:16 | [48696620916](https://github.com/clevervi/Umbral/actions/runs/48696620916) | `ghz8` con M3 (`ghz.v1`, n = 8 + 16 circuitos de calibración en un job) | `ibm_marrakesh` | `dcdlpvnamn1s73aqbjm0` | 2048 por circuito | 11 s (estimado 14,19 s) | 0,843 [0,827, 0,858] | 0,157 | `hardware_measured` (brutas) | [JSON](hardware-runs/hardware-run-01a262e3-2280-7464-a07a-e69332d92983.json) |
| 2026-12-11 03:21 | [48705128504](https://github.com/clevervi/Umbral/actions/runs/48705128504) | `ghz_parity` con M3 (`ghz_parity.v1`, n = 2, 3, 5 y 8: 4 circuitos de poblaciones, 24 de fase y 16 de calibración en un job) | `ibm_marrakesh` | `dcdmoh8m0k8s738lbum0` | 1024 por circuito | 14 s (estimado 17,77 s) | F = 0,963 / 0,936 / 0,887 / 0,797; P(ideal) = 0,962 / 0,958 / 0,919 / 0,854 | 0,038 / 0,042 / 0,081 / 0,146 | `hardware_measured` (brutas) | [JSON](hardware-runs/hardware-run-01a2631e-ca30-7895-94b8-93b033155b1d.json) |
| 2026-12-11 06:24 | [48727997367](https://github.com/clevervi/Umbral/actions/runs/48727997367) | `qft_qpe` (`qft_qpe.v1`, QFT inversa de 2, 3 y 4 qubits y QPE con t = 2, 3 y 4: 24 circuitos en un job, sin mitigación) | `ibm_marrakesh` | `dcdpeadorb1c738sqpt0` | 2048 por circuito | 15 s (estimado 19,20 s) | P(estimación correcta) = 0,979 / 0,910 / 0,797 (QFT) y 0,896 / 0,783 / 0,707 (QPE) | 0,012 a 0,295 por circuito | `hardware_measured` | [JSON](hardware-runs/hardware-run-01a263c6-5dd3-7470-b48e-7f4a01393b9a.json) |
| 2026-12-11 20:14 | [48866561554](https://github.com/clevervi/Umbral/actions/runs/48866561554) | `ecdlp_toy` (`ecdlp_toy.v1`, etiquetas compactas, r = 2, 3, 4 y 5 sobre F_5: 10 circuitos en un job, sin mitigación) | `ibm_marrakesh` | `dce5j9om0k8s738m1v0g` | 4096 por circuito | 14 s (estimado 16,34 s) | P(éxito) = 0,415 / 0,306 / 0,300 / 0,118 por familia, con azar 0,250 / 0,281 / 0,125 / 0,141 | 0,17 a 0,48 por circuito | `hardware_measured` | [JSON](hardware-runs/hardware-run-01a266be-1a6d-73c8-926d-f12a4080365e.json) |
| 2026-12-12 02:52 | [48921644496](https://github.com/clevervi/Umbral/actions/runs/48921644496) | `reversible_pieces` (`reversible_pieces.v1`, duplicación modular con p = 3 plegada y suma entera de 2 bits: 6 circuitos de 5 a 8 qubits en un job, sin mitigación) | `ibm_marrakesh` | `dcebdkvamn1s73ar9vu0` | 4096 por circuito | 9 s (estimado 10,60 s) | P(exacta) = 0,408 / 0,578 / 0,296 por familia (duplicación, suma, control x = 0), con azar 0,0039 / 0,031 / 0,0039 | 0,37 a 0,70 por circuito | `hardware_measured` | [JSON](hardware-runs/hardware-run-01a2682a-0271-7c81-86f3-4975357760a5.json) |
| 2026-12-27 13:11 | [52113484856](https://github.com/clevervi/Umbral/actions/runs/52113484856) | `error_sources_idle` (`error_sources_idle.v1`, SPAM/crosstalk, reposo y eco: 24 circuitos en un job, sin mitigación) | `ibm_fez` | `dcogsq1kg2os73es0bjg` | 2048 por circuito | 15 s (estimado 19,20 s) | P(éxito) = 0,703 a 0,992; los 24 circuitos `pass` | 0,008 a 0,297 por circuito | `hardware_measured` | [JSON](hardware-runs/hardware-run-01a2b7a0-2a9f-7a7d-86e4-fd416596e30b.json) |
| 2026-12-27 14:45 | [52124753807](https://github.com/clevervi/Umbral/actions/runs/52124753807) | `error_sources_gates` (`error_sources_gates.v1`, amplificación de `sx` y de `cz` por arista: 16 circuitos en un job, sin mitigación) | `ibm_kingston` | `dcoi8re3bgfs73e05ovg` | 4096 por circuito | 20 s (estimado 24,94 s) | P(éxito) = 0,986 a 0,993; los 16 circuitos `pass` | 0,007 a 0,029 por circuito | `hardware_measured` | [JSON](hardware-runs/hardware-run-01a2b7f6-2b3a-7623-a1fa-3dc89a69220c.json) |
| 2026-12-27 19:02 | [52156485651](https://github.com/clevervi/Umbral/actions/runs/52156485651) | `error_sources_followup` (`error_sources_followup.v1`, coherencia Ramsey/eco y fase de `cz`: 25 circuitos en un job, sin mitigación) | `ibm_kingston` | `dcom1e63bgfs73e0a1k0` | 2048 por circuito | 16 s (estimado 19,92 s) | P(éxito) = 0,008 a 0,986; 23/25 `pass` (2 Ramsey a 40 µs por fase coherente) | 0,014 a 0,992 por circuito | `hardware_measured` | [JSON](hardware-runs/hardware-run-01a2b8e1-b2b8-7d13-9dd6-5b859334f284.json) |
| 2026-12-27 21:10 | [52171883437](https://github.com/clevervi/Umbral/actions/runs/52171883437) | `error_sources_rb` (`error_sources_rb.v1`, 1Q Clifford RB, longitudes 1/8/32/64 x 6 secuencias en 5 qubits: 24 circuitos en un job, sin mitigación) | `ibm_kingston` | `dcontdhkg2os73es8ccg` | 2048 por circuito | 16 s (estimado 19,20 s) | P(éxito) = 0,849 a 0,966; los 24 circuitos `pass`; r medio 0,025-0,048 % por Clifford | 0,034 a 0,151 por circuito | `hardware_measured` | [JSON](hardware-runs/hardware-run-01a2b956-d6dc-7030-af6a-9c815c120beb.json) |
| 2026-12-27 22:36 | [52182125415](https://github.com/clevervi/Umbral/actions/runs/52182125415) | `error_sources_ramsey` (`error_sources_ramsey.v1`, Ramsey X a 10 retrasos y eco de Hahn a 5 en dos grupos: 30 circuitos en un job, sin mitigación) | `ibm_fez` | `dcop5s63bgfs73e0dg6g` | 2048 por circuito | 20 s (estimado 23,50 s) | P(éxito) = 0,971 a 0,999; los 30 circuitos `pass`; T2* 44-107 µs, eco 71-148 µs | 0,021 a 0,951 por circuito | `hardware_measured` | [JSON](hardware-runs/hardware-run-01a2b9a5-dc91-7154-8d8a-4f363d3e25e9.json) |

En la ejecución 6, la cifra que decide es la fidelidad GHZ F de cada tamaño, que certifica entrelazamiento. P(ideal) y la TVD son las de sus cuatro circuitos de poblaciones. En la 7, la cifra es P(estimación correcta): la tabla da la de cada familia, juntando sus cuatro circuitos, y el veredicto se decide circuito a circuito. En la 8, la cifra es P(éxito) frente al azar u de cada familia, y el veredicto también se decide circuito a circuito. En la 9, la cifra es P(exacta), la fracción de disparos con la cadena correcta completa, frente al azar u = 1/2^bits y a las nulas, con el veredicto también circuito a circuito. En la 10, la cifra es P(éxito) de cada circuito determinista frente al azar uniforme 1/32, y los 24 circuitos pasan. En la 11, la misma cifra de P(éxito) en los 16 circuitos de puertas, con P(éxito) de 0,986 a 0,993. En la 12, P(éxito) de los 25 circuitos de coherencia y fase; 23 pasan y 2 Ramsey a 40 µs quedan por debajo del azar por la fase coherente. En la 13, P(éxito) de los 24 circuitos de 1Q Clifford RB; los 24 pasan y el ajuste por qubit da 0,025-0,048 % de error medio por Clifford. En la 14, P(éxito) de los 30 circuitos de Ramsey y eco; los 30 pasan y el ajuste de las marginales da T2* de 44 a 107 µs (q0 sin acotar por arriba) y T2 de eco de 71 a 148 µs.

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

## Ejecución 7: QFT inversa y estimación de fase en `ibm_marrakesh`

Registro [`hardware-run-01a263c6-5dd3-7470-b48e-7f4a01393b9a.json`](hardware-runs/hardware-run-01a263c6-5dd3-7470-b48e-7f4a01393b9a.json) (`hardware_run.v2`, `run_id` `01a263c6-5dd3-7470-b48e-7f4a01393b9a`). Mide la QFT inversa de 2, 3 y 4 qubits y la estimación de fase (QPE) con 2, 3 y 4 qubits de conteo en un solo job de 24 circuitos, sin mitigación de errores, como pide el issue ([#89](https://github.com/clevervi/Umbral/issues/89), [QFT inversa y QPE](qft-phase-estimation.md)). `qft_qpe` se aprobó con su [predicción con ruido](noise-predictions.md#qft_qpe-qft-inversa-y-estimación-de-fase), y este job usa los mismos 24 circuitos transpilados y una calibración publicada con los mismos valores. Son 24 PUB · 2048 shots = 49 152 ejecuciones.

### Ejecución

| Campo | Valor |
|---|---|
| Procesador | `ibm_marrakesh`, Heron r2, 156 qubits, versión 1.0.21 |
| Job | `dcdpeadorb1c738sqpt0`, estado del proveedor `DONE` |
| Tiempos de IBM (UTC) | creado 06:24:41.56, en ejecución 06:24:42.64, terminado 06:25:02.78 (2026-12-11) |
| Circuitos | QFT inversa sobre el estado de Fourier de x con n = 2 (x = 0 a 3), n = 3 (x = 0, 2, 5 y 7) y n = 4 (x = 0, 5, 10 y 15); QPE de U = p(2πφ) con t = 2 (φ = 1/4, 3/4, 1/3 y 2/3), t = 3 (3/8, 5/8, 1/3 y 2/3) y t = 4 (7/16, 9/16, 1/3 y 2/3) |
| Circuitos transpilados | layout inicial compartido [55, 53, 52, 39, 54], es decir, los qubits 39 y 52 a 55. Tienen 5, 12 y 24 `cz` en la QFT inversa de 2, 3 y 4 qubits y 15, 24 y 35 en la QPE con t = 2, 3 y 4, y profundidad de 22 a 138. Como 55 y 53 no son vecinos, el enrutado añade SWAP: son la mitad de las 24 `cz` de la QFT de 4 qubits. Los 24 QASM son idénticos a los que simuló la predicción |
| Opciones | Sampler en modo job, 2048 shots por PUB, `max_execution_time` 30 s para el job completo, tope de 65 536 ejecuciones, nivel de optimización 1, sin twirling, desacoplamiento dinámico ni mitigación |
| Etiquetas | 7 |
| Software | umbral 0.1.0.dev0 (commit `e441c77`), adaptador `ibm.v2`, qiskit 2.6.3, qiskit-ibm-runtime 0.52.1, Python 3.12.16 |

### Resultados por familia (cuentas en bruto)

Una estimación es correcta si está a distancia circular menor que 1/2^t de φ. Con φ exacta solo cuenta y = 2^t·φ, y con 1/3 y 2/3, las dos estimaciones más cercanas. Cada circuito pasa si el límite inferior del intervalo de Wilson al 95 % supera 0,5, y el experimento pasa si pasan todos. La probabilidad ideal sale del motor de referencia.

| Familia | `cz` | P(estimación correcta) [IC 95 %] — `hardware_measured` | Ideal — `simulated` | Retención P/P_ideal | Predicha — `simulated` | Error medido / predicho |
|---|---:|---|---:|---:|---:|---:|
| `qft_n2` | 5 | 0,979 [0,975, 0,982] | 1 | 0,979 | 0,970 | 0,71 |
| `qft_n3` | 12 | 0,910 [0,904, 0,916] | 1 | 0,910 | 0,946 | 1,67 |
| `qft_n4` | 24 | 0,797 [0,789, 0,806] | 1 | 0,797 | 0,861 | 1,46 |
| `qpe_t2` | 15 | 0,896 [0,889, 0,902] | 0,944 | 0,949 | 0,899 | 1,08 |
| `qpe_t3` | 24 | 0,783 [0,774, 0,792] | 0,931 | 0,841 | 0,821 | 1,34 |
| `qpe_t4` | 35 | 0,707 [0,697, 0,717] | 0,928 | 0,762 | 0,812 | 1,89 |

Veredicto del experimento: **pass**. Pasan los 24 circuitos. El más bajo, `qpe_t4_phi2_3`, da 0,652 [0,631, 0,673] con un ideal de 0,857. En las tablas, el error es P_ideal − P.

### Resultados por circuito (cuentas en bruto)

| Circuito | `cz` | P(estimación correcta) [IC 95 %] — `hardware_measured` | Predicha — `simulated` | Ideal — `simulated` | Error medido / predicho | Veredicto |
|---|---:|---|---:|---:|---:|---|
| `qft_n2_x0` | 5 | 0,988 [0,983, 0,992] | 0,980 | 1 | 0,59 | **pass** |
| `qft_n2_x1` | 5 | 0,985 [0,979, 0,989] | 0,970 | 1 | 0,50 | **pass** |
| `qft_n2_x2` | 5 | 0,978 [0,970, 0,983] | 0,968 | 1 | 0,71 | **pass** |
| `qft_n2_x3` | 5 | 0,964 [0,955, 0,971] | 0,962 | 1 | 0,95 | **pass** |
| `qft_n3_x0` | 12 | 0,979 [0,971, 0,984] | 0,968 | 1 | 0,67 | **pass** |
| `qft_n3_x2` | 12 | 0,954 [0,944, 0,962] | 0,961 | 1 | 1,19 | **pass** |
| `qft_n3_x5` | 12 | 0,865 [0,849, 0,879] | 0,934 | 1 | 2,04 | **pass** |
| `qft_n3_x7` | 12 | 0,843 [0,826, 0,858] | 0,922 | 1 | 2,01 | **pass** |
| `qft_n4_x0` | 24 | 0,875 [0,860, 0,889] | 0,904 | 1 | 1,29 | **pass** |
| `qft_n4_x5` | 24 | 0,768 [0,749, 0,785] | 0,858 | 1 | 1,64 | **pass** |
| `qft_n4_x10` | 24 | 0,796 [0,778, 0,813] | 0,854 | 1 | 1,40 | **pass** |
| `qft_n4_x15` | 24 | 0,750 [0,731, 0,769] | 0,829 | 1 | 1,46 | **pass** |
| `qpe_t2_phi1_4` | 15 | 0,938 [0,927, 0,948] | 0,946 | 1 | 1,14 | **pass** |
| `qpe_t2_phi3_4` | 15 | 0,928 [0,916, 0,938] | 0,937 | 1 | 1,15 | **pass** |
| `qpe_t2_phi1_3` | 15 | 0,847 [0,831, 0,862] | 0,854 | 0,887 | 1,21 | **pass** |
| `qpe_t2_phi2_3` | 15 | 0,869 [0,853, 0,883] | 0,859 | 0,887 | 0,66 | **pass** |
| `qpe_t3_phi3_8` | 24 | 0,823 [0,806, 0,839] | 0,859 | 1 | 1,26 | **pass** |
| `qpe_t3_phi5_8` | 24 | 0,815 [0,798, 0,831] | 0,861 | 1 | 1,33 | **pass** |
| `qpe_t3_phi1_3` | 24 | 0,762 [0,743, 0,780] | 0,796 | 0,863 | 1,50 | **pass** |
| `qpe_t3_phi2_3` | 24 | 0,732 [0,712, 0,751] | 0,767 | 0,863 | 1,37 | **pass** |
| `qpe_t4_phi7_16` | 35 | 0,705 [0,684, 0,724] | 0,851 | 1 | 1,98 | **pass** |
| `qpe_t4_phi9_16` | 35 | 0,805 [0,787, 0,821] | 0,875 | 1 | 1,56 | **pass** |
| `qpe_t4_phi1_3` | 35 | 0,667 [0,646, 0,687] | 0,762 | 0,857 | 2,01 | **pass** |
| `qpe_t4_phi2_3` | 35 | 0,652 [0,631, 0,673] | 0,758 | 0,857 | 2,06 | **pass** |

Las cuentas completas de cada circuito están en el registro.

### Dónde se aparta del modelo

En los 18 circuitos con un único resultado ideal (las 12 QFT y las 6 QPE de fase exacta), cada bit medido se puede comparar con su valor ideal. Agrupados por el qubit físico que lo mide:

| Qubit físico | Bit ideal | Circuitos | Bit erróneo — `hardware_measured` | Bit erróneo predicho — `simulated` | Cociente |
|---:|---:|---:|---:|---:|---:|
| 39 | 0 | 2 | 5,7 % | 4,1 % | 1,39 |
| 39 | 1 | 4 | 8,0 % | 7,7 % | 1,03 |
| 52 | 0 | 5 | 2,6 % | 1,5 % | 1,76 |
| 52 | 1 | 5 | 12,7 % | 4,4 % | 2,90 |
| 53 | 0 | 8 | 6,1 % | 3,3 % | 1,85 |
| 53 | 1 | 10 | 6,7 % | 4,1 % | 1,63 |
| 54 | 0 | 9 | 3,7 % | 2,7 % | 1,37 |
| 54 | 1 | 9 | 6,0 % | 4,1 % | 1,47 |
| 55 | 1 | 2 | 8,5 % | 6,3 % | 1,36 |

El qubit 52 lee 0 cuando debería leer 1 en el 12,7 % de los disparos, casi tres veces lo predicho. Es el error más frecuente de `qft_n3_x5` y `qft_n3_x7` (`100` y `110`, 7,3 % y 8,1 %), de `qft_n4_x5` y `qft_n4_x15` (`0100` y `1110`, 9,2 % y 7,3 %) y de `qpe_t4_phi7_16` (`0101`, 6,7 %). Esos cinco circuitos están entre los que más se apartan de la predicción, con un error de 1,46 a 2,04 veces el predicho. La calibración publicada le da T1 = 103 µs y P(0|1) = 2,3 %. Una asimetría así apunta a una relajación o una lectura del qubit 52 peores que las publicadas en el momento del job; sin calibración de lectura en el job, que el issue excluye, no se pueden separar. El qubit 54, con T2 = 17,9 µs y que la predicción señalaba como riesgo, queda en 1,37 y 1,47 veces lo predicho, dentro de los cocientes de las ejecuciones anteriores.

### Límite práctico de profundidad

El ajuste de la retención de los 24 circuitos frente a sus `cz` transpiladas, P/P_ideal = P₀·(1 − ε)^m, da ε = 0,89 % ± 0,12 % por `cz` y P₀ = 1,03, y la retención cae a 0,5 en m½ = ln(0,5/P₀)/ln(1 − ε) ≈ 81 `cz` (`estimated`). P₀ supera 1 porque los circuitos de 5 `cz` retienen más de lo que da una sola exponencial. Con P₀ fijo en 1, ε = 0,76 % y m½ ≈ 91 `cz`. La predicción daba ε = 0,42 % y m½ ≈ 160 `cz`.

Contraste con la calibración del job:

- Los errores de `cz` publicados en las aristas usadas van de 0,13 % (53–54) a 0,43 % (39–53), con una media de 0,21 % por `cz` en estos circuitos. Si solo contaran ellos, m½ sería de unas 330 `cz`, cuatro veces más de lo medido.
- La suma de los errores publicados de cada circuito (`cz`, puertas de un qubit y lectura de los bits medidos) va del 2,6 % (`qft_n2`) al 14,2 % (`qft_n4`). La pérdida medida, 1 − retención, es de 0,40 a 2,94 veces esa suma, con mediana 1,38.
- Por eso ε no es el error de una `cz`. En este lote, cada `cz` de más llega con más bits leídos, más puertas de un qubit, circuitos más largos (decoherencia en reposo) y más SWAP de enrutado, y ε lo junta todo.

Con estos qubits y esta calibración, la QPE con fase exacta da la estimación correcta en más de la mitad de los disparos hasta unas 80 `cz`. Es una extrapolación desde 35. La búsqueda de orden de N = 15 necesita más de 4700 `cz` ([búsqueda de orden](shor-order-finding.md#lo-que-supone-para-la-qpu-estimated)), y la misma exponencial le da una retención del orden de 10⁻¹⁸. El caso más pequeño del logaritmo discreto, con 1357 `cz` ([logaritmo discreto](discrete-log.md#por-qué-no-se-ejecuta-en-qpu-estimated)), queda en el orden de 10⁻⁵.

### Calibración de los qubits usados

`job.properties()` tiene `last_update` 2026-12-11 05:37:53 UTC, 47 min antes del job. Sus T1, T2, errores de lectura y errores de `cz` y `rzz` son los mismos que los de la calibración que usó la predicción (04:09:54): IBM renovó la fecha sin cambiar los valores.

| Qubit físico | T1 (µs) | T2 (µs) | Error de lectura |
|---:|---:|---:|---:|
| 39 | 175,8 | 74,8 | 2,82 % |
| 52 | 103,2 | 99,2 | 1,18 % |
| 53 | 341,0 | 322,7 | 1,21 % |
| 54 | 36,9 | 17,9 | 0,43 % |
| 55 | 120,8 | 49,9 | 0,62 % |

Errores de `cz` publicados: 0,13 % (53–54), 0,14 % (54–55), 0,19 % (52–53) y 0,43 % (39–53).

### Uso de la cuota de Open Plan

- Antes del envío, UMBRAL estimó 19,20 s (`estimated`): 2 s + 350 µs × 24 PUB × 2048 shots. IBM facturó **15 s**, el 78 % de lo estimado.
- IBM registra 20,1 s entre «en ejecución» y «terminado».
- Al verificar la cuenta, antes de enviar, IBM informaba 551 s restantes: confirma los 14 s de la ejecución 6. Después de este job lo esperable son unos 536 s. Las 7 ejecuciones suman 64 s facturados.
- Con un coste fijo de 2 s, los 15 s equivalen a unos 264 µs por ejecución, o entre 244 y 285 µs si lo facturado se aparta hasta 1 s del tiempo real. Coincide con las ejecuciones 4 a 6.

### Interpretación (`estimated`)

- **La QFT inversa y la QPE dan la fase correcta en los 24 circuitos con las cuentas en bruto.** P(estimación correcta) va de 0,988 (`qft_n2_x0`) a 0,652 (`qpe_t4_phi2_3`), y el límite inferior más bajo, 0,631, queda lejos de 0,5.
- **La degradación sigue al número de `cz`.** La retención baja de 0,96 a 0,99 con 5 `cz` a entre 0,70 y 0,80 con 35, y el ajuste da el límite práctico de unas 80 `cz` en estos qubits.
- **El modelo es optimista, más que con GHZ.** El error medido es de 0,71 a 1,89 veces el predicho por familia y de 0,50 a 2,06 por circuito, por encima de los cocientes de 1,24 a 1,61 vistos con poblaciones de GHZ. La corrección pesimista con la que se aprobó el experimento (1,61) se superó en `qft_n3` y `qpe_t4`, pero no el margen de 2,8 veces que hacía falta para que un circuito fallara. La estimación local con relajación en reposo de la predicción se acerca más (de 0,71 a 1,41 veces por familia), y el resto se concentra en el qubit 52.
- **La relajación hacia |0⟩ favorece las salidas con más ceros.** `qft_n4_x0` retiene 0,875 y las otras tres entradas de 4 qubits, de 0,750 a 0,796, como anticipaban las limitaciones del experimento. Los pares complementarios lo compensan en la cifra de cada familia, no circuito a circuito.

### Limitaciones

- Es una sola ejecución en un procesador concreto con la calibración de ese momento.
- Los 24 PUB comparten qubits físicos, calibración y ventana de ejecución: sus resultados no son independientes.
- Sin mitigación, como pide el issue: P incluye el error de lectura, y la anomalía del qubit 52 no se puede atribuir a la relajación o a la lectura.
- El ajuste extrapola desde 35 `cz` y vale para estos qubits, este layout y esta calibración. ε junta errores de `cz`, de puertas de un qubit, de lectura y de reposo.
- El diagnóstico por bit atribuye cada bit erróneo al qubit que lo mide, pero un error en cualquier punto del circuito puede acabar en ese bit.
- Usa 5 qubits de 156 y profundidad 138. No dice nada sobre la viabilidad de algoritmos criptográficos de tamaño real ([UMBRAL-0008](../decisions/UMBRAL-0008-alcance-cientifico-y-etica.md)).

## Ejecución 8: ECDLP de juguete con etiquetas compactas en `ibm_marrakesh`

Registro [`hardware-run-01a266be-1a6d-73c8-926d-f12a4080365e.json`](hardware-runs/hardware-run-01a266be-1a6d-73c8-926d-f12a4080365e.json) (`hardware_run.v2`, `run_id` `01a266be-1a6d-73c8-926d-f12a4080365e`). Ejecuta el algoritmo de Shor para el logaritmo discreto en curvas elípticas de juguete sobre F_5, en la versión mínima con etiquetas compactas: 10 circuitos de 4 a 7 qubits en un solo job, sin mitigación de errores, como pide el issue ([#91](https://github.com/clevervi/Umbral/issues/91), [ECDLP de juguete](ecdlp-toy.md#en-qpu-versión-mínima-con-etiquetas-91)). Para escribir las etiquetas, el compilador enumera la curva entera: es la versión mínima ejecutable, no un atajo, y no dice nada del problema de 256 bits. `ecdlp_toy` se aprobó con su [predicción con ruido](noise-predictions.md#ecdlp_toy-ecdlp-de-juguete-con-etiquetas-compactas), pero entre la predicción y el envío IBM publicó otra calibración y el transpilador eligió otros qubits: los circuitos tienen las mismas `cz` y la misma profundidad sobre un layout distinto. Son 10 PUB · 4096 shots = 40 960 ejecuciones.

### Ejecución

| Campo | Valor |
|---|---|
| Procesador | `ibm_marrakesh`, Heron r2, 156 qubits, versión 1.0.21 |
| Job | `dce5j9om0k8s738m1v0g`, estado del proveedor `DONE` |
| Tiempos de IBM (UTC) | creado 20:14:31.99, en ejecución 20:14:33.02, terminado 20:14:50.17 (2026-12-11) |
| Instancias | r = 2: y² = x³ + x + 2, P = (4, 0), t = 1, k = 1. r = 3: y² = x³ + 4x + 2, P = (3, 1), k = 1 y 2. r = 4: y² = x³ + x + 2, P = (1, 2), k = 1, 2 y 3. r = 5: y² = x³ + 3x + 2, P = (1, 1), k = 1 a 4. t = 2 salvo en r = 2. Cada instancia está verificada con fuerza bruta, paso de bebé, paso de gigante y rho de Pollard |
| Circuitos transpilados | layout inicial compartido [97, 110, 87, 106, 107, 109, 108], es decir, los qubits 87, 97 y 106 a 110. Tienen 56 `cz` (r = 2), 108 (r = 3), de 90 a 122 (r = 4) y de 520 a 555 (r = 5), con profundidad de 180 a 1829, igual que en la predicción. La predicción usaba los qubits 85 a 88, 97, 107 y 108: con la calibración del job, el transpilador cambió el 85, el 86 y el 88 por el 106, el 109 y el 110 |
| Opciones | Sampler en modo job, 4096 shots por PUB, `max_execution_time` 30 s para el job completo, tope de 65 536 ejecuciones, nivel de optimización 1, sin twirling, desacoplamiento dinámico ni mitigación |
| Etiquetas | 7 |
| Software | umbral 0.1.0.dev0 (commit `cb29b81`), adaptador `ibm.v2`, qiskit 2.6.3, qiskit-ibm-runtime 0.52.1, Python 3.12.16 |

### Resultados por circuito (cuentas en bruto)

Un disparo acierta si su posprocesado da un k̂ con k̂·P = Q, y la verificación no usa k. El azar u es la tasa de acierto de una medida uniforme, y la visibilidad V = (P − u)/(P_ideal − u) vale 1 en el ideal y 0 con ruido despolarizante total. Cada circuito pasa si el límite inferior del intervalo de Wilson al 95 % supera u, falla si el superior no llega y es `inconclusive` si contiene u. El veredicto del experimento usa solo r = 3 y 4, y pasa si pasan todos.

| Circuito | `cz` | P(éxito) [IC 95 %] — `hardware_measured` | Azar | Ideal — `simulated` | V medida [IC 95 %] | V predicha — `simulated` | Veredicto |
|---|---:|---|---:|---:|---|---:|---|
| r = 2, k = 1 | 56 | 0,415 [0,400, 0,430] | 0,250 | 0,500 | 0,66 [0,60, 0,72] | 0,71 | **pass** (sin veredicto) |
| r = 3, k = 1 | 108 | 0,308 [0,294, 0,323] | 0,312 | 0,445 | −0,03 [−0,14, 0,08] | 0,39 | **inconclusive** |
| r = 3, k = 2 | 108 | 0,304 [0,290, 0,318] | 0,250 | 0,422 | 0,32 [0,23, 0,40] | 0,53 | **pass** |
| r = 4, k = 1 | 119 | 0,239 [0,226, 0,252] | 0,125 | 0,500 | 0,30 [0,27, 0,34] | 0,60 | **pass** |
| r = 4, k = 2 | 90 | 0,374 [0,359, 0,389] | 0,125 | 0,500 | 0,66 [0,62, 0,70] | 0,79 | **pass** |
| r = 4, k = 3 | 122 | 0,288 [0,274, 0,302] | 0,125 | 0,500 | 0,43 [0,40, 0,47] | 0,60 | **pass** |
| r = 5, k = 1 | 555 | 0,158 [0,147, 0,170] | 0,188 | 0,484 | −0,10 [−0,14, −0,06] | 0,00 | **fail** (sin veredicto) |
| r = 5, k = 2 | 528 | 0,115 [0,106, 0,126] | 0,125 | 0,219 | −0,10 [−0,20, 0,01] | −0,07 | **inconclusive** (sin veredicto) |
| r = 5, k = 3 | 520 | 0,102 [0,093, 0,112] | 0,125 | 0,219 | −0,24 [−0,34, −0,14] | −0,04 | **fail** (sin veredicto) |
| r = 5, k = 4 | 532 | 0,096 [0,088, 0,106] | 0,125 | 0,344 | −0,13 [−0,17, −0,09] | −0,04 | **fail** (sin veredicto) |

Veredicto del experimento: **inconclusive**. Cinco de los seis circuitos del veredicto pasan, entre 7,5 y 33 desviaciones típicas sobre el azar, y r = 3 con k = 1 queda indistinguible del azar. Por familia, juntando sus circuitos, V = 0,66 [0,60, 0,72] en r = 2, 0,16 [0,10, 0,23] en r = 3, 0,47 [0,45, 0,49] en r = 4 y −0,13 [−0,16, −0,10] en r = 5, pero el veredicto se decide circuito a circuito. La V predicha es la de la predicción publicada, que usaba otros qubits. Las cuentas completas de cada circuito están en el registro.

### Contraste con el modelo en los qubits del job

Como el job usó otros qubits, se repitió en local el modelo de `predict` sobre los 10 QASM transpilados del job (`estimated`; no forma parte del registro). La calibración del job solo trae T1, T2, el error de lectura medio y los errores de `cz`. Los errores de las puertas de un qubit y las duraciones se tomaron de la calibración de la predicción (la mediana, para los qubits 106, 109 y 110), y la lectura se trató como simétrica. «Con reposo» añade la relajación T1/T2 de los tiempos muertos (programación ALAP), como en la [predicción](noise-predictions.md#ecdlp_toy-ecdlp-de-juguete-con-etiquetas-compactas).

| Circuito | V del modelo — `estimated` | V con reposo — `estimated` | V medida — `hardware_measured` | Pérdida medida / del modelo |
|---|---:|---:|---:|---:|
| r = 2, k = 1 | 0,80 | 0,76 | 0,66 | 1,88 |
| r = 3, k = 1 | 0,45 | 0,32 | −0,03 | — |
| r = 3, k = 2 | 0,56 | 0,44 | 0,32 | 2,00 |
| r = 4, k = 1 | 0,64 | 0,53 | 0,30 | 2,70 |
| r = 4, k = 2 | 0,81 | 0,77 | 0,66 | 1,94 |
| r = 4, k = 3 | 0,61 | 0,50 | 0,43 | 1,70 |
| r = 5 (4 circuitos) | −0,01 a 0,04 | −0,12 a −0,08 | −0,24 a −0,10 | — |

La pérdida es −ln V.

- **El cambio de qubits no explica el resultado.** Los qubits del job tenían mejor coherencia: su menor T2 es 77,0 µs (qubit 97), frente a los 37,9 µs del qubit 86 en la predicción. El modelo les da más visibilidad, no menos: a r = 3 con k = 1, 0,45 frente a 0,39.
- **La pérdida medida es de 1,7 a 2,7 veces la del modelo en los mismos qubits**, y de 1,2 a 1,9 veces la de la estimación con reposo. Frente a la predicción publicada, que usaba otros qubits, es de 1,2 a 2,4 veces. Es el mismo orden que en la [ejecución 7](#ejecución-7-qft-inversa-y-estimación-de-fase-en-ibm_marrakesh), donde el ε medido fue 2,1 veces el predicho. El experimento se aprobó sabiendo que r = 3 con k = 1 dejaría de pasar a partir de 2,35 veces, y los demás, por encima de 4.
- **r = 3 pierde además la interferencia en un pico concreto.** En sus dos circuitos, los dos picos principales tienen el mismo peso ideal, y el modelo les da el mismo peso con ruido:

| Circuito | Resultado aceptado | Ideal — `simulated` | Predicho — `simulated` | Medido — `hardware_measured` | Medido / ideal |
|---|---|---:|---:|---:|---:|
| r = 3, k = 1 | `0101` | 0,164 | 0,125 | 0,068 | 0,42 |
| r = 3, k = 1 | `1111` | 0,164 | 0,120 | 0,129 | 0,79 |
| r = 3, k = 2 | `0111` | 0,164 | 0,125 | 0,086 | 0,52 |
| r = 3, k = 2 | `1101` | 0,164 | 0,121 | 0,123 | 0,75 |

  En el hardware, el pico cuyo primer registro de exponente lee `01` pierde más de la mitad de su peso, y el que lee `11` conserva tres cuartas partes. El bit que los distingue lo mide el qubit 108 en k = 1 y el 87 en k = 2, así que no es la lectura de un qubit concreto. Tampoco es relajación hacia \|0⟩, que favorecería a los que empiezan por `01`. Apunta a un error que desplaza la interferencia, como una fase coherente o diafonía, que el modelo no incluye; con una sola ejecución no se puede atribuir. En r = 4 aparece la misma tendencia, más débil (de 0,01 a 0,09 de diferencia en medido/ideal). En k = 2, el pico perdido no basta para quitarle la señal. En k = 1, cuyo azar es alto (0,3125), sí.
- **r = 5 queda bajo el azar.** Sus circuitos duran de 56 a 59 µs (`estimated`), entre el 73 y el 76 % del menor T2 de esos qubits y el 45 % del menor T1 (128 µs, qubit 108). La relajación concentra los disparos en resultados con pocos unos: los de peso 0 o 1 suman del 40 al 47 % de los disparos, frente al 27 % ideal y el 31 % de una medida uniforme, y ninguno de ellos da un k̂ válido en estas instancias. Por eso P cae por debajo de u y V sale negativa: el ruido no es despolarizante. La predicción publicada ya daba V ligeramente negativa en tres de los cuatro circuitos, y la estimación con reposo, de −0,12 a −0,08. Un `fail` en r = 5 mide ese sesgo, no que el algoritmo apunte a un k equivocado.

### Degradación frente a profundidad y coherencia

| Familia | `cz` | Profundidad | Duración — `estimated` | Duración / menor T2 | V medida |
|---|---:|---:|---:|---:|---|
| r = 2 | 56 | 180 | 5,4 µs | 0,07 | 0,66 |
| r = 3 | 108 | 378 y 381 | 11,4 y 11,5 µs | 0,15 | −0,03 y 0,32 |
| r = 4 | 90 a 122 | 317 a 448 | 9,5 a 13,2 µs | 0,12 a 0,17 | 0,30 a 0,66 |
| r = 5 | 520 a 555 | 1787 a 1829 | 56,4 a 58,8 µs | 0,73 a 0,76 | −0,24 a −0,10 |

Las duraciones salen de programar cada circuito, antes de medir, con las duraciones de puerta de la calibración de la predicción (68 ns por `cz` y 36 ns por puerta de un qubit). El menor T2 de los siete qubits es el del 97, 77,0 µs. Hasta unas 120 `cz` y 13 µs, una sexta parte de ese T2, queda señal en cinco de los seis circuitos. Con unas 530 `cz` y 57 µs no queda nada. Un ajuste exponencial de V a los cinco circuitos con V > 0 da 1,1 % ± 0,5 % por `cz`, compatible con el 0,89 % de la ejecución 7, pero dice poco: su V₀ = 1,3 no tiene sentido físico, porque entre 56 y 122 `cz`, con circuitos de estructura distinta, el número de `cz` no ordena la pérdida. r = 4 con k = 2 retiene 0,66 con 90 `cz`, y r = 4 con k = 1, 0,30 con 119.

### Calibración de los qubits usados

`job.properties()` tiene `last_update` 2026-12-11 19:52:50 UTC, 22 min antes del job. En los cuatro qubits que comparte con la predicción (87, 97, 107 y 108), T1, T2 y los errores de `cz` son los mismos que en la calibración de la predicción (11:53:21); cambian los errores de lectura.

| Qubit físico | T1 (µs) | T2 (µs) | Error de lectura |
|---:|---:|---:|---:|
| 87 | 195,5 | 166,1 | 1,12 % |
| 97 | 135,5 | 77,0 | 1,81 % |
| 106 | 255,0 | 114,3 | 1,79 % |
| 107 | 288,4 | 196,7 | 1,15 % |
| 108 | 128,1 | 106,3 | 0,88 % |
| 109 | 281,8 | 95,8 | 1,42 % |
| 110 | 260,1 | 184,4 | 2,05 % |

Errores de `cz` publicados: 0,19 % (107–108), 0,21 % (97–107 y 109–110), 0,24 % (106–107), 0,25 % (108–109) y 0,26 % (87–97).

### Uso de la cuota de Open Plan

- Antes del envío, UMBRAL estimó 16,34 s (`estimated`): 2 s + 350 µs × 10 PUB × 4096 shots. IBM facturó **14 s**, el 86 % de lo estimado.
- IBM registra 17,1 s entre «en ejecución» y «terminado».
- Al verificar la cuenta, antes de enviar, IBM informaba 536 s restantes: confirma los 15 s de la ejecución 7. Después de este job lo esperable son unos 522 s. Las 8 ejecuciones suman 78 s facturados.
- Con un coste fijo de 2 s, los 14 s equivalen a unos 293 µs por ejecución, o entre 269 y 317 µs si lo facturado se aparta hasta 1 s del tiempo real. Es más que los unos 264 µs de las ejecuciones 4 a 7, y la diferencia coincide con la duración media de estos circuitos, unos 30 µs: los de r = 5 duran unos 57 µs por disparo.

### Interpretación (`estimated`)

- **Hay señal sobre el azar en cinco de los seis circuitos del veredicto, pero el veredicto es `inconclusive`.** El hardware conserva la interferencia del algoritmo de Shor en circuitos de 6 qubits y hasta 122 `cz` (V de 0,30 a 0,66), sobre instancias de juguete cuya tabla enumera la curva entera. r = 3 con k = 1 quedó en el azar, el riesgo que señalaba la predicción. El criterio se fijó antes de predecir, y el resultado se publica tal como salió.
- **El modelo es optimista**: la pérdida de visibilidad medida es de 1,7 a 2,7 veces la que da en los mismos qubits, como en `qft_qpe`.
- **Hay un error que el modelo no tiene.** En r = 3 desequilibra dos picos que el modelo da iguales, y es lo que deja a k = 1 sin señal.
- **Con más de 500 `cz`, el resultado cae bajo el azar** por la relajación hacia \|0⟩, que el modelo con reposo anticipó.
- **Nada de esto se acerca al problema de 256 bits.** Con etiquetas, cada circuito lleva la tabla de la curva entera. La aritmética escalable que necesitaría una curva real ([escalado](ecdlp-toy.md#escalado-frente-a-log₂-p)) queda órdenes de magnitud por encima de las unas 120 `cz` que aquí dejan señal.

### Limitaciones

- Es una sola ejecución en un procesador concreto, con una calibración distinta de la que usó la predicción.
- Los 10 PUB comparten qubits físicos, calibración y ventana de ejecución: sus resultados no son independientes.
- Sin mitigación, como pide el issue: P incluye el error de lectura.
- V supone ruido despolarizante. Con ruido sesgado puede salir negativa, y entonces mide el sesgo, no la señal.
- El contraste en los qubits del job es un cálculo local con una calibración incompleta (errores de un qubit y duraciones de la calibración anterior, lectura simétrica): no se guarda en el registro ni lo reproduce un test.
- La asimetría de r = 3 sale de una sola ejecución y no se puede atribuir a una causa concreta.
- Usa 7 qubits de 156 y la versión mínima con etiquetas. No dice nada sobre la viabilidad de algoritmos criptográficos de tamaño real ([UMBRAL-0008](../decisions/UMBRAL-0008-alcance-cientifico-y-etica.md)).

## Ejecución 9: piezas de aritmética reversible en `ibm_marrakesh`

Registro [`hardware-run-01a2682a-0271-7c81-86f3-4975357760a5.json`](hardware-runs/hardware-run-01a2682a-0271-7c81-86f3-4975357760a5.json) (`hardware_run.v2`, `run_id` `01a2682a-0271-7c81-86f3-4975357760a5`). Mide en un solo job, sin mitigación, 6 circuitos deterministas de la [aritmética reversible](reversible-arithmetic.md#en-qpu-evaluación-parcial-135) ([#135](https://github.com/clevervi/Umbral/issues/135)): la duplicación modular con p = 3, plegada por evaluación parcial, con x = 1 y 2 (veredicto) y x = 0 (control), y la suma entera de Cuccaro de 2 bits con tres entradas. `reversible_pieces` se aprobó con su [predicción con ruido](noise-predictions.md#reversible_pieces-piezas-de-aritmética-reversible), y el criterio, las nulas y las familias del veredicto quedaron fijados en el código antes de predecir. Son 6 PUB · 4096 shots = 24 576 ejecuciones.

### Ejecución

| Campo | Valor |
|---|---|
| Procesador | `ibm_marrakesh`, Heron r2, 156 qubits, versión 1.0.21 |
| Job | `dcebdkvamn1s73ar9vu0`, estado del proveedor `DONE` |
| Tiempos de IBM (UTC) | creado 02:52:03.34, en ejecución 02:52:04.62, terminado 02:52:15.92 (2026-12-12) |
| Circuitos | `mod_double_p3_x1` y `mod_double_p3_x2` (8 qubits, veredicto), `add_n2_a1_b2`, `add_n2_a3_b1` y `add_n2_a2_b3` (5 qubits) y `mod_double_p3_zero_x0` (8 qubits). Cada uno prepara sus entradas con `x`, aplica la operación y mide todos los qubits |
| Circuitos transpilados | layout inicial compartido [87, 108, 104, 109, 97, 107, 106, 105]: 120 `cz` y profundidad 351 en la duplicación, 65 `cz` y profundidad 205 a 207 en la suma. El QASM transpilado y el layout de cada circuito son idénticos a los de la predicción |
| Opciones | Sampler en modo job, 4096 shots por PUB, `max_execution_time` 30 s para el job completo, tope de 65 536 ejecuciones, nivel de optimización 1, sin twirling, desacoplamiento dinámico ni mitigación |
| Etiquetas | 7 |
| Software | umbral 0.1.0.dev0 (commit `338c66a`), adaptador `ibm.v2`, qiskit 2.6.3, qiskit-ibm-runtime 0.52.1, Python 3.12.16 |

### Resultados por circuito (cuentas en bruto)

Cada circuito tiene una sola cadena correcta: el resultado bien calculado, los operandos intactos y las ancillas a 0. Pasa si el límite inferior del intervalo de Wilson al 99 % de P(exacta) supera el azar u = 1/2^bits y el límite superior de cada nula que discrimina («identidad»: las entradas tal cual; «relajación»: todo ceros), falla si no supera u o si una nula queda por encima, y es `inconclusive` en otro caso. En x = 1 la duplicación es un reetiquetado de qubits, así que la nula «identidad» coincide con la salida correcta y no cuenta; en x = 0 las dos nulas coinciden con ella. El veredicto del experimento usa solo `mod_double_p3` y pasa si pasan sus dos circuitos.

| Circuito | `cz` | P(exacta) [IC 99 %] — `hardware_measured` | Azar | P(exacta) predicha — `simulated` | Nula más alta — `hardware_measured` | P(resultado) | P(ancillas a 0) | Veredicto |
|---|---:|---|---:|---:|---|---:|---:|---|
| `mod_double_p3_x1` | 120 | 0,310 [0,292, 0,329] | 0,0039 | 0,667 | relajación 0,026 | 0,475 | 0,460 | **pass** |
| `mod_double_p3_x2` | 120 | 0,505 [0,485, 0,525] | 0,0039 | 0,677 | relajación 0,038 | 0,604 | 0,639 | **pass** |
| `add_n2_a1_b2` | 65 | 0,557 [0,537, 0,577] | 0,031 | 0,796 | identidad 0,008 | 0,760 | 0,860 | **pass** (sin veredicto) |
| `add_n2_a3_b1` | 65 | 0,552 [0,532, 0,572] | 0,031 | 0,798 | identidad 0,011 | 0,639 | 0,741 | **pass** (sin veredicto) |
| `add_n2_a2_b3` | 65 | 0,626 [0,606, 0,645] | 0,031 | 0,812 | identidad 0,039 | 0,671 | 0,871 | **pass** (sin veredicto) |
| `mod_double_p3_zero_x0` | 120 | 0,296 [0,278, 0,315] | 0,0039 | 0,672 | — | 0,440 | 0,482 | **pass** (sin veredicto) |

Veredicto del experimento: **pass**, el mismo que predijo el modelo. Por familia, juntando sus circuitos, P(exacta) = 0,408 [0,394, 0,422] en `mod_double_p3`, 0,578 [0,567, 0,590] en `add_n2` y 0,296 [0,278, 0,315] en el control x = 0. La nula más alta queda más de 10 veces por debajo de P(exacta) en todos los circuitos. P(operandos) vale 1 en la duplicación por construcción, porque opera sobre su propio registro y no tiene operandos aparte; en la suma, de 0,65 a 0,77. Las cuentas completas de cada circuito están en el registro.

### Contraste con la predicción

Esta vez la predicción y el job coinciden en todo lo que publica IBM: el QASM transpilado, el layout y la calibración. IBM publicó una calibración nueva a las 02:19:24, 33 min antes del job, con los mismos T1, T2, errores de lectura y errores de `cz` en los ocho qubits que la de la predicción (01:43:37). El contraste mide por tanto el modelo, no un cambio de qubits ni de calibración.

| Circuito | Predicha — `simulated` | Con reposo — `estimated` | Medida — `hardware_measured` | Pérdida medida / predicha | Pérdida medida / con reposo | Pérdida aparente por `cz` |
|---|---:|---:|---:|---:|---:|---:|
| `mod_double_p3_x1` | 0,667 | 0,57 | 0,310 | 2,89 | 2,1 | 0,98 % |
| `mod_double_p3_x2` | 0,677 | 0,63 | 0,505 | 1,75 | 1,5 | 0,57 % |
| `add_n2` (3 circuitos) | 0,796 a 0,812 | 0,74 a 0,77 | 0,552 a 0,626 | 2,25 a 2,64 | 1,6 a 2,3 | 0,72 a 0,91 % |
| `mod_double_p3_zero_x0` | 0,672 | 0,57 | 0,296 | 3,06 | 2,2 | 1,01 % |

La pérdida es −ln P(exacta). «Con reposo» es la estimación local publicada con la predicción (relajación T1/T2 en los tiempos muertos, programación ALAP); su script no forma parte del repositorio, y en la suma se da el intervalo de los tres circuitos. La pérdida aparente por `cz` es −ln P / `cz`: reparte entre las `cz` todo lo que se pierde (lectura, puertas de un qubit, reposo), así que no es el error físico de una `cz`.

- **El modelo vuelve a ser optimista**: la pérdida medida es de 1,75 a 3,06 veces la predicha, algo más que el intervalo de 1,2 a 2,7 de las ejecuciones anteriores, y de 1,5 a 2,3 veces la de la estimación con reposo. El experimento se aprobó sabiendo que x = 1 dejaría de pasar a partir de 8,7 veces y x = 2 a partir de 8,2.
- **El mismo circuito pierde distinto según la entrada.** Los tres circuitos de la duplicación tienen las mismas 120 `cz` en el mismo orden y solo difieren en rotaciones de un qubit, donde el transpilador absorbió las `x` de preparación; el modelo les da casi la misma P(exacta) (0,667 a 0,677). El hardware da 0,310, 0,505 y 0,296. En x = 2 la tasa de bits erróneos es menor en las ocho posiciones (de 0,11 a 0,23, frente a 0,19 a 0,35 en x = 1 y x = 0). La estimación con reposo apunta en la misma dirección (0,63 frente a 0,57), pero se queda corta en la magnitud. Con una sola ejecución no se puede atribuir a una causa concreta.
- **Acabar en todo ceros no protege.** El control x = 0, cuya salida correcta es la que favorece la relajación final hacia \|0⟩, es el circuito más bajo. La relajación al final no es lo que domina la pérdida en estos circuitos, aunque la nula de relajación crece un poco respecto a la predicción (de 0,018 a 0,026 en x = 1 y de 0,026 a 0,038 en x = 2).
- **El error no se queda en el borrado de las ancillas.** En la duplicación, P(resultado) y P(ancillas a 0) caen juntas (de 0,44 a 0,60 y de 0,46 a 0,64): el error alcanza el registro del resultado tanto como las ancillas. En la suma, las ancillas aguantan mejor (de 0,74 a 0,87) que los operandos (de 0,65 a 0,77).
- **La regla agregada se acerca más que el modelo de puertas.** P ≈ (1 − 0,0089)^cz, con el 0,89 % de la ejecución 7 como observación agregada, daba 0,34 para 120 `cz` y 0,56 para 65; la medida es 0,408 y 0,296 en las familias de 120 y 0,578 en la de 65. La pérdida aparente por `cz` va del 0,57 al 1,01 %. Que coincida en orden de magnitud no identifica el error de una `cz`: son circuitos distintos sobre otros qubits, y la propia dispersión entre entradas del mismo circuito es tan grande como la diferencia con la regla.

### Calibración de los qubits usados

`job.properties()` tiene `last_update` 2026-12-12 02:19:24 UTC.

| Qubit físico | T1 (µs) | T2 (µs) | Error de lectura |
|---:|---:|---:|---:|
| 87 | 195,5 | 166,1 | 0,60 % |
| 97 | 135,5 | 77,0 | 1,11 % |
| 104 | 264,9 | 145,6 | 0,68 % |
| 105 | 150,4 | 88,0 | 1,66 % |
| 106 | 255,0 | 114,3 | 2,37 % |
| 107 | 288,4 | 196,7 | 0,29 % |
| 108 | 128,1 | 106,3 | 0,63 % |
| 109 | 281,8 | 95,7 | 1,54 % |

Errores de `cz` publicados: 0,18 % (105–106), 0,19 % (107–108), 0,21 % (97–107), 0,23 % (104–105), 0,24 % (106–107), 0,25 % (108–109) y 0,26 % (87–97).

### Uso de la cuota de Open Plan

- Antes del envío, UMBRAL estimó 10,60 s (`estimated`): 2 s + 350 µs × 6 PUB × 4096 shots. IBM facturó **9 s**, el 85 % de lo estimado.
- IBM registra 11,3 s entre «en ejecución» y «terminado».
- Al verificar la cuenta, antes de enviar, IBM informaba 522 s restantes: confirma los 14 s de la ejecución 8. Después de este job lo esperable son unos 513 s. Las 9 ejecuciones suman 87 s facturados.
- Con un coste fijo de 2 s, los 9 s equivalen a unos 285 µs por ejecución, o entre 244 y 326 µs si lo facturado se aparta hasta 1 s del tiempo real.

### Interpretación (`estimated`)

- **La pieza funciona en la base Z a 120 `cz`.** La duplicación modular plegada da la cadena exacta (resultado y ancillas limpias) en el 31 y el 51 % de los disparos, frente a un azar del 0,39 % y nulas de como mucho el 3,8 %. El veredicto, con el criterio fijado antes de predecir, es `pass`.
- **El modelo de `predict` subestima la pérdida de 1,75 a 3 veces** en las mismas condiciones publicadas, y no reproduce que la pérdida dependa de la entrada.
- **No prueba coherencia.** Medir en la base Z no distingue una superposición de una mezcla; la duplicación con entradas en superposición no se ha medido.
- **Nada de esto se acerca a 256 bits.** Es una primitiva de 2 bits con p = 3 que solo cabe gracias a la evaluación parcial: la duplicación sin plegar tiene 195 `cz` y la suma modular 396.

### Limitaciones

- Es una sola ejecución en un procesador concreto con su calibración del momento.
- Los 6 PUB comparten qubits físicos, calibración y ventana de ejecución: sus resultados no son independientes.
- Sin mitigación, como fija el experimento: P(exacta) incluye el error de lectura.
- Tres entradas de la duplicación y tres de la suma, no la tabla completa.
- La estimación con reposo es un cálculo local que no forma parte del registro ni lo reproduce un test.
- La dependencia de la entrada sale de una sola ejecución y no se puede atribuir a una causa concreta.
- Usa 8 qubits de 156. No dice nada sobre la viabilidad de algoritmos criptográficos de tamaño real ([UMBRAL-0008](../decisions/UMBRAL-0008-alcance-cientifico-y-etica.md)).

## Ejecución 10: fuentes de error (P7) en `ibm_fez`

Registro [`hardware-run-01a2b7a0-2a9f-7a7d-86e4-fd416596e30b.json`](hardware-runs/hardware-run-01a2b7a0-2a9f-7a7d-86e4-fd416596e30b.json) (`hardware_run.v2`, `run_id` `01a2b7a0-2a9f-7a7d-86e4-fd416596e30b`). Es el Job A de P7 de [#140](https://github.com/clevervi/Umbral/issues/140) ([#214](https://github.com/clevervi/Umbral/issues/214)): 24 circuitos deterministas de `error_sources_idle`, sin mitigación, 7 de SPAM/crosstalk, 16 de reposo (|0⟩, |1⟩, |+⟩ y |+i⟩ en referencias y duraciones a/b/c) y 1 de eco de Hahn. `error_sources_idle` se aprobó con su [predicción con ruido](noise-predictions.md#p7-de-140-error_sources_idle-y-error_sources_gates) y recibió autorización expresa antes del envío. Son 24 PUB × 2048 shots = 49 152 ejecuciones.

### Ejecución

| Campo | Valor |
|---|---|
| Procesador | `ibm_fez`, Heron r2, 156 qubits, versión 1.3.37 |
| Job | `dcogsq1kg2os73es0bjg`, estado del proveedor `DONE` |
| Tiempos de IBM (UTC) | creado 13:11:04.88, en ejecución 13:11:06.12, terminado 13:11:24.65 (2026-12-27) |
| Circuitos | 24: `spam_all0`, `spam_all1`, `spam_x_q0`…`spam_x_q4`, `idle_<estado>_<duración>` para estados `z0`, `z1`, `x`, `y` y duraciones `ref`, `a`, `b`, `c`, y `echo_x_c`. Todos miden los 5 qubits |
| Circuitos transpilados | layout compartido [132, 58, 2, 4, 50] (referencia `idle_y_ref`): solo puertas de un qubit (`rz`, `sx`, `x`), `barrier`, `delay` y `measure`; profundidad máxima 10. Las esperas quedan cuantizadas a `dt` de 4 ns (`delay[471dt]` para 1,884 µs y `delay[576dt]` para el medio tramo del eco, 2,304 µs) |
| Opciones | Sampler en modo job, 2048 shots por PUB, `max_execution_time` 30 s para el job completo, tope de 65 536 ejecuciones, nivel de optimización 3, sin twirling, desacoplamiento dinámico ni mitigación |
| Etiquetas | 8 |
| Software | umbral 0.1.0 (commit `b4d7bfd`), adaptador `ibm.v2`, qiskit 2.6.3, qiskit-ibm-runtime 0.52.1, Python 3.12.16 |

### Resultados por circuito (cuentas en bruto)

Cada circuito tiene un resultado ideal determinista de 5 bits y pasa si el intervalo de Wilson al 95 % de P(éxito) excluye por debajo el azar uniforme 1/32 = 0,03125. La columna predicha sale de la predicción del run 52104459901 (`simulated`, mismo backend y layout, calibración publicada a las 11:09:02 UTC; el job usó `job.properties()` de las 11:57:08 UTC). P(éxito) medido va de 0.703 a 0.992 y el predicho de 0.852 a 0.995; la pérdida medida es de 0.84 a 5.09 veces la predicha.

| Circuito | Familia | P(éxito) [IC 95 %] — `hardware_measured` | Predicha — `simulated` | Veredicto |
|---|---|---|---:|---|
| `spam_all0` | spam | 0.9790 [0.9718, 0.9844] | 0.9946 | pass |
| `spam_all1` | spam | 0.9629 [0.9538, 0.9702] | 0.9731 | pass |
| `spam_x_q0` | spam | 0.9707 [0.9625, 0.9772] | 0.9888 | pass |
| `spam_x_q1` | spam | 0.9761 [0.9685, 0.9819] | 0.9893 | pass |
| `spam_x_q2` | spam | 0.9922 [0.9873, 0.9952] | 0.9907 | pass |
| `spam_x_q3` | spam | 0.9717 [0.9636, 0.9780] | 0.9917 | pass |
| `spam_x_q4` | spam | 0.9707 [0.9625, 0.9772] | 0.9902 | pass |
| `idle_z0_ref` | idle | 0.9805 [0.9735, 0.9856] | 0.9946 | pass |
| `idle_z0_a` | idle | 0.9810 [0.9741, 0.9860] | 0.9946 | pass |
| `idle_z0_b` | idle | 0.9727 [0.9647, 0.9789] | 0.9946 | pass |
| `idle_z0_c` | idle | 0.9785 [0.9713, 0.9840] | 0.9946 | pass |
| `idle_z1_ref` | idle | 0.9634 [0.9543, 0.9707] | 0.9731 | pass |
| `idle_z1_a` | idle | 0.8555 [0.8396, 0.8700] | 0.9214 | pass |
| `idle_z1_b` | idle | 0.8140 [0.7965, 0.8302] | 0.8994 | pass |
| `idle_z1_c` | idle | 0.7026 [0.6825, 0.7220] | 0.8516 | pass |
| `idle_x_ref` | idle | 0.9712 [0.9630, 0.9776] | 0.9917 | pass |
| `idle_x_a` | idle | 0.8394 [0.8228, 0.8546] | 0.9609 | pass |
| `idle_x_b` | idle | 0.8418 [0.8254, 0.8570] | 0.9478 | pass |
| `idle_x_c` | idle | 0.7568 [0.7378, 0.7749] | 0.9185 | pass |
| `idle_y_ref` | idle | 0.9771 [0.9696, 0.9827] | 0.9917 | pass |
| `idle_y_a` | idle | 0.8589 [0.8431, 0.8733] | 0.9609 | pass |
| `idle_y_b` | idle | 0.8555 [0.8396, 0.8700] | 0.9478 | pass |
| `idle_y_c` | idle | 0.7495 [0.7303, 0.7678] | 0.9185 | pass |
| `echo_x_c` | echo | 0.8447 [0.8284, 0.8598] | 0.9170 | pass |

Los 24 circuitos pasan. Las cuentas completas de cada circuito están en el registro; `analysis` es `null` porque el lote de caracterización no define un veredicto de conjunto.

### Contraste con la predicción y lectura

- **Reposo Z:** `idle_z1_ref` da 0,963 y baja a 0,856, 0,814 y 0,703 en a, b y c; `idle_z0_ref` se queda en 0,981–0,973. El decaimiento de |1⟩ es mayor que el de |0⟩, coherente con relajación además de desfase.
- **Reposo X/Y:** los estados en la base X/Y caen a 0,839–0,859 en a/b y a 0,750–0,757 en c; su comportamiento es parecido entre X e Y, con más pérdida de la que predice el modelo térmico con los T1/T2 publicados (predicho 0,961/0,948/0,918 en a/b/c). El eco de Hahn en c da 0,845, frente a 0,757 del reposo libre en X; es compatible con una recuperación parcial de coherencia, aunque con una sola longitud no se separa T2* de T2 de eco ni el error de la X del eco.
- **SPAM y crosstalk:** los circuitos de preparación y lectura dan P(éxito) de 0,963 a 0,992; `spam_all0` mide 0,979 y `spam_all1` 0,963. No se separan preparación y lectura, ni se convierte aquí en una tasa de canal.
- **Modelo:** el modelo de `predict` reproduce el orden cualitativo (Z cae menos que X/Y, los circuitos de c pierden más) pero subestima la pérdida de forma sistemática; la calibración del job es 48 min posterior a la de la predicción, así que la diferencia mezcla deriva de calibración y física no modelada. No se usa para afirmar un umbral QEC ni se mezcla con P2b/P2c.

### Calibración de los qubits usados

`job.properties()` tiene `last_update` 2026-12-27 11:57:08 UTC.

| Qubit físico | T1 (µs) | T2 (µs) | Error de lectura |
|---:|---:|---:|---:|
| 2 | 189,9 | 156,8 | 0,34 % |
| 4 | 148,3 | 126,3 | 0,37 % |
| 50 | 114,2 | 95,6 | 0,24 % |
| 58 | 160,3 | 131,6 | 0,28 % |
| 132 | 193,6 | 167,0 | 0,31 % |

### Análisis de canales (`estimated`)

- **SPAM por qubit:** P(1\|0) sale de `spam_all0` y P(0\|1) de `spam_all1`; la segunda incluye el error de la X de preparación además de la lectura, así que no separa preparación y medida. La media publicada en `job.properties()` es el `readout_error` simétrico.

| Qubit lógico | Físico | P(1\|0) medido | P(0\|1) medido | `readout_error` del job |
|---:|---:|---:|---:|---:|
| 0 | 132 | 0,0020 (4/2048) | 0,0063 (13/2048) | 0,31 % |
| 1 | 58 | 0,0005 (1/2048) | 0,0083 (17/2048) | 0,28 % |
| 2 | 2 | 0,0166 (34/2048) | 0,0049 (10/2048) | 0,34 % |
| 3 | 4 | 0,0010 (2/2048) | 0,0059 (12/2048) | 0,37 % |
| 4 | 50 | 0,0010 (2/2048) | 0,0122 (25/2048) | 0,24 % |

- **Reposo (canal de Pauli aproximado):** para cada qubit y duración se normaliza la polarización de cada base frente a su referencia sin espera y se resuelven `p_X`, `p_Y`, `p_Z` con las ecuaciones del canal de Pauli de un qubit (`λ_X = 1 − 2(p_Y+p_Z)`, etc.). Es una estimación de primer orden con 2048 shots por circuito: cancela SPAM solo por cociente, supone errores simétricos y algunas componentes individuales compatibles con 0 pueden salir negativas; se da la media de los 5 qubits. El modelo térmico usa T1 y T2 del job con la fórmula del twirl de #140.

| Duración | `t` (µs) | `p_X` medio | `p_Y` medio | `p_Z` medio | `p_X=p_Y` térmico | `p_Z` térmico |
|---|---:|---:|---:|---:|---:|---:|
| a | 1,884 | 0,0041 | 0,0073 | 0,0214 | 0,0030 | 0,0042 |
| b | 2,720 | 0,0081 | 0,0098 | 0,0185 | 0,0043 | 0,0060 |
| c | 4,604 | 0,0166 | 0,0140 | 0,0354 | 0,0073 | 0,0100 |

- El reposo medido crece más rápido que el térmico: en c la media es 0,017/0,014/0,035 (X/Y/Z) frente a 0,007/0,007/0,010 del modelo con T1/T2 del job. El peor qubit es el 50 (físico 4): T1 = 114,2 µs y T2 = 95,6 µs, y a c da `p_X` ≈ 0,037, `p_Y` ≈ 0,039 y `p_Z` ≈ 0,037.
- **Eco frente a reposo libre:** en c, P(ideal) del eco de Hahn está entre 0,9512 y 0,9756 por qubit, frente a 0,9224–0,9629 del reposo libre en X; mejora en los 5 qubits, compatible con recuperación parcial de coherencia. Con una sola longitud el eco mezcla T2* y T2 de eco y el error de la X, así que no se separa T2* de T2 de eco.

### Uso de la cuota de Open Plan

- Antes del envío, UMBRAL estimó 19,20 s (`estimated`): 2 s + 350 µs × 24 PUB × 2048 shots (49 152 ejecuciones). IBM facturó **15 s**, el 78 % de lo estimado.
- IBM registra 18,5 s entre «en ejecución» y «terminado» (20,6 s entre creado y terminado), que no son cuota facturada.
- `check-account` previo (run 52106809962) informaba de 513 s restantes. `quota_after` del registro confirma 498 s restantes y 15 s consumidos: 10 ejecuciones suman 102 s facturados.
- Con un coste fijo de 2 s, los 15 s equivalen a unos 264 µs por ejecución, o entre 244 y 285 µs si lo facturado se aparta hasta 1 s del tiempo real; coincide con las ejecuciones 4–9.

### Limitaciones

- Es una sola ejecución en `ibm_fez` con la calibración de ese momento; los 5 qubits son los 132, 58, 2, 4 y 50, distintos de los de la ejecución 7.
- El lote mide todas las operaciones sobre los 5 qubits a la vez; los resultados no son independientes del crosstalk ni de la deriva dentro del job.
- No hay mitigación de lectura ni separación de preparación frente a lectura; la asimetría P(1\|0)/P(0\|1) se mide, pero preparación y lectura quedan agregadas.
- Las esperas se cuantizan a `dt` = 4 ns; el eco incluye una X y usa dos esperas de `c/2`; no se hizo tomografía completa ni RB.
- Este documento publica el registro, la lectura descriptiva y el análisis de canales (`estimated`); la separación fina de fuentes y las cuestiones abiertas quedan en [#214](https://github.com/clevervi/Umbral/issues/214). El Job B (`error_sources_gates`) se ejecutó en la [ejecución 11](#ejecución-11-puertas-y-capa-de-clifford-p7-en-ibm_kingston).

## Ejecución 11: puertas y capa de Clifford (P7) en `ibm_kingston`

Registro [`hardware-run-01a2b7f6-2b3a-7623-a1fa-3dc89a69220c.json`](hardware-runs/hardware-run-01a2b7f6-2b3a-7623-a1fa-3dc89a69220c.json) (`hardware_run.v2`, `run_id` `01a2b7f6-2b3a-7623-a1fa-3dc89a69220c`). Es el Job B de P7 de [#140](https://github.com/clevervi/Umbral/issues/140) ([#214](https://github.com/clevervi/Umbral/issues/214)): 16 circuitos deterministas de `error_sources_gates`, sin mitigación, 4 de amplificación de `sx` (0, 4, 8 y 12 capas de `sx` en los 5 qubits) y 4 aristas × 3 longitudes de `cz` (2, 4 y 8 aplicaciones de la arista objetivo más 2 de cada una de las otras tres, con `barrier` entre capas). Son 16 PUB × 4096 shots = 65 536 ejecuciones, el máximo por job. `error_sources_gates` se aprobó con su [predicción con ruido](noise-predictions.md#p7-de-140-error_sources_idle-y-error_sources_gates) y recibió autorización expresa antes del envío.

### Ejecución

| Campo | Valor |
|---|---|
| Procesador | `ibm_kingston`, Heron r2, 156 qubits, versión 1.0.0 |
| Job | `dcoi8re3bgfs73e05ovg`, estado del proveedor `DONE` |
| Tiempos de IBM (UTC) | creado 14:45:01.24, en ejecución 14:45:02.88, terminado 14:45:25.83 (2026-12-27) |
| Circuitos | `sx_layers_0`, `sx_layers_4`, `sx_layers_8`, `sx_layers_12` y `cz_e0_2`…`cz_e3_8`; todos miden los 5 qubits |
| Circuitos transpilados | layout compartido [108, 109, 118, 129, 128] (referencia `cz_e0_2`, cadena conectada): 0, 20, 40 o 60 `sx` y 8, 10 o 14 `cz` según el circuito; profundidad máxima 15; todos usan 5 qubits activos |
| Opciones | Sampler en modo job, 4096 shots por PUB, `max_execution_time` 30 s para el job completo, tope de 65 536 ejecuciones, nivel de optimización 3, sin twirling, desacoplamiento dinámico ni mitigación |
| Etiquetas | 8 |
| Software | umbral 0.1.0 (commit `5bfd7d1`), adaptador `ibm.v2`, qiskit 2.6.3, qiskit-ibm-runtime 0.52.1, Python 3.12.16 |

### Resultados por circuito (cuentas en bruto)

Cada circuito tiene el resultado ideal `00000` y pasa si el intervalo de Wilson al 95 % de P(éxito) excluye por debajo el azar uniforme 1/32 = 0,03125. La columna predicha sale de la predicción del run 52106281853 (`simulated`, también en `ibm_kingston`, pero con layout [89, 78, 69, 68, 67] y calibración de las 11:47:23 UTC; el job usó layout [108, 109, 118, 129, 128] y `job.properties()` de las 14:38:03 UTC, así que el contraste directo solo es cualitativo). P(éxito) medido va de 0,971 a 0,993 y el predicho de 0,970 a 0,985.

| Circuito | `sx` | `cz` | P(éxito) [IC 95 %] — `hardware_measured` | Predicha — `simulated` | Veredicto |
|---|---:|---:|---|---:|---|
| `sx_layers_0` | 0 | 0 | 0,9893 [0,9856, 0,9920] | 0,9854 | pass |
| `sx_layers_4` | 20 | 0 | 0,9868 [0,9828, 0,9899] | 0,9810 | pass |
| `sx_layers_8` | 40 | 0 | 0,9814 [0,9768, 0,9851] | 0,9763 | pass |
| `sx_layers_12` | 60 | 0 | 0,9714 [0,9659, 0,9761] | 0,9719 | pass |
| `cz_e0_2` | 0 | 8 | 0,9905 [0,9870, 0,9930] | 0,9771 | pass |
| `cz_e0_4` | 0 | 10 | 0,9902 [0,9867, 0,9928] | 0,9749 | pass |
| `cz_e0_8` | 0 | 14 | 0,9907 [0,9873, 0,9932] | 0,9702 | pass |
| `cz_e1_2` | 0 | 8 | 0,9883 [0,9845, 0,9911] | 0,9771 | pass |
| `cz_e1_4` | 0 | 10 | 0,9912 [0,9879, 0,9936] | 0,9746 | pass |
| `cz_e1_8` | 0 | 14 | 0,9917 [0,9884, 0,9941] | 0,9700 | pass |
| `cz_e2_2` | 0 | 8 | 0,9919 [0,9887, 0,9943] | 0,9771 | pass |
| `cz_e2_4` | 0 | 10 | 0,9890 [0,9853, 0,9918] | 0,9746 | pass |
| `cz_e2_8` | 0 | 14 | 0,9919 [0,9887, 0,9943] | 0,9697 | pass |
| `cz_e3_2` | 0 | 8 | 0,9905 [0,9870, 0,9930] | 0,9771 | pass |
| `cz_e3_4` | 0 | 10 | 0,9927 [0,9896, 0,9949] | 0,9758 | pass |
| `cz_e3_8` | 0 | 14 | 0,9861 [0,9820, 0,9892] | 0,9734 | pass |

Los 16 circuitos pasan. Las cuentas completas de cada circuito están en el registro; `analysis` es `null` porque el lote de caracterización no define un veredicto de conjunto.

### Contraste, lectura y límites del Job B

- **`sx`:** P(éxito) baja de 0,9893 con 0 capas a 0,9714 con 12 capas (60 `sx` por circuito, 5 qubits en paralelo). El ajuste de `ln P(éxito)` frente a las capas da una pérdida de ≈ 0,030 % por `sx`, consistente con la calibración del job (`sx` de 0,019 % a 0,046 %, media 0,029 %): es la fracción de error que invierte el bit, aproximadamente 2/3 del error de proceso despolarizante. El Job B mide, por tanto, la componente de bit-flip de `sx` en 5 qubits y coincide con lo publicado; no es una medida de RB ni separa errores coherentes.
- **`cz`:** las 12 medidas, con 8 a 14 `cz` en el circuito, dan P(éxito) de 0,9861 a 0,9927, sin aumento apreciable al pasar de 8 a 14 `cz`: la regresión conjunta de `ln P(éxito)` frente al total de `cz` es compatible con cero y el error observado es del orden del de `sx_layers_0` (44 errores en 4096, dentro de las fluctuaciones de 4096 shots). Con esta estadística no se mide el error de `cz` publicado (r de 0,13 % a 0,23 %, e = 5/4·r de 0,16 % a 0,28 %) y, sobre todo, una secuencia de `cz` que es identidad en la base Z es ciega a errores Z y ZZ; solo vería la componente que invierte bits. El Job B **no resuelve** el de-embedding de la capa de Clifford de `cz` ni la parte de fase: hace falta una secuencia sensible a la fase o RB interleaved, no incluida en esta autorización.
- **Contraste con la predicción:** el layout y la calibración cambiaron entre predecir y enviar, de modo que la predicción del run 52106281853 no se refiere a los mismos qubits; ambas coinciden en que los circuitos de `sx` pierden más con más capas (`sx_layers_12` predicho 0,9719 y medido 0,9714) y en que `cz` queda cerca de 0,99. La predicción no sirve para cuantificar el error de `cz` de esta ejecución.
- **Sin umbral:** todo es caracterización de compuertas en 5 qubits; no se deriva ningún umbral QEC ni se mezcla con P2b/P2c.

### Calibración de los qubits usados

`job.properties()` tiene `last_update` 2026-12-27 14:38:03 UTC.

| Qubit físico | T1 (µs) | T2 (µs) | Error de lectura |
|---:|---:|---:|---:|
| 108 | 121,0 | 118,6 | 0,90 % |
| 109 | 150,9 | 152,8 | 0,61 % |
| 118 | 217,0 | 150,7 | 0,56 % |
| 128 | 275,2 | 78,2 | 0,27 % |
| 129 | 246,5 | 143,8 | 0,51 % |

Errores publicados de `cz` en las aristas usadas: 0,13 % a 0,23 % (r de RB, con la capa de Clifford incluida). Errores de `sx`: 0,019 % a 0,046 %.

### Uso de la cuota de Open Plan

- Antes del envío, UMBRAL estimó 24,94 s (`estimated`): 2 s + 350 µs × 16 PUB × 4096 shots (65 536 ejecuciones). IBM facturó **20 s**, el 80 % de lo estimado.
- IBM registra 23,0 s entre «en ejecución» y «terminado» (24,6 s entre creado y terminado), que no son cuota facturada.
- `quota_after` confirma 478 s restantes y 20 s consumidos: 11 ejecuciones suman 122 s facturados.
- Con un coste fijo de 2 s, los 20 s equivalen a unos 275 µs por ejecución, o entre 259 y 290 µs si lo facturado se aparta hasta 1 s del tiempo real; el rango solapa con el de las ejecuciones 4–10.

### Limitaciones

- Es una sola ejecución en `ibm_kingston`; el layout [108, 109, 118, 129, 128] no es el de la predicción y la calibración es 2 h 51 min posterior.
- Sin mitigación de lectura: P(éxito) incluye el error de lectura y SPAM.
- La secuencia de `cz` está en la base Z y solo es sensible a errores que invierten el bit; no mide la componente de fase/ZZ ni el error total de `cz`.
- 4096 shots por circuito dan intervalos de ±0,4 puntos porcentuales en P(éxito) cerca de 0,99: insuficientes para una tasa de `cz` de 0,2 % con 8 a 14 puertas.
- El Job B no incluye RB, tomografía ni secuencias de eco; sus conclusiones son cotas cualitativas de la componente de bit-flip.

## Ejecución 12: coherencia y fase de `cz` (P7c) en `ibm_kingston`

Registro [`hardware-run-01a2b8e1-b2b8-7d13-9dd6-5b859334f284.json`](hardware-runs/hardware-run-01a2b8e1-b2b8-7d13-9dd6-5b859334f284.json) (`hardware_run.v2`, `run_id` `01a2b8e1-b2b8-7d13-9dd6-5b859334f284`). Es P7c de [#140](https://github.com/clevervi/Umbral/issues/140) ([#214](https://github.com/clevervi/Umbral/issues/214)): 25 circuitos deterministas de `error_sources_followup`, sin mitigación, 12 de coherencia (Ramsey X/Y y eco X a 0/10/20/40 µs), `layout_chain` y 12 de fase de `cz` (4 aristas × 3 longitudes pares 4/12/24). Son 25 PUB × 2048 shots = 51 200 ejecuciones. `error_sources_followup` se aprobó con su [predicción con ruido](noise-predictions.md#p7c-coherencia-y-fase-de-cz) y recibió autorización expresa antes del envío.

### Ejecución

| Campo | Valor |
|---|---|
| Procesador | `ibm_kingston`, Heron r2, 156 qubits, versión 1.0.0 |
| Job | `dcom1e63bgfs73e0a1k0`, estado del proveedor `DONE` |
| Tiempos de IBM (UTC) | creado 19:02:16.91, en ejecución 19:02:18.56, terminado 19:02:53.26 (2026-12-27) |
| Circuitos | `ramsey_{x,y}_{0,10,20,40}us`, `echo_x_{0,10,20,40}us`, `layout_chain` y `phase_e{0..3}_{4,12,24}`; todos miden los 5 qubits |
| Circuitos transpilados | layout compartido [110, 109, 118, 129, 128] (referencia `layout_chain`): cadena conectada; profundidad máxima 31; esperas de hasta 40 µs cuantizadas a `dt` de 4 ns; 5 qubits activos |
| Opciones | Sampler en modo job, 2048 shots por PUB, `max_execution_time` 30 s, tope de 65 536 ejecuciones, nivel de optimización 3, sin twirling, desacoplamiento dinámico ni mitigación |
| Etiquetas | 8 |
| Software | umbral 0.1.0 (commit `4037650`), adaptador `ibm.v2`, qiskit 2.6.3, qiskit-ibm-runtime 0.52.1, Python 3.12.16 |

### Resultados por circuito (cuentas en bruto)

Cada circuito tiene un resultado ideal determinista y pasa si el intervalo de Wilson al 95 % de P(éxito) excluye por debajo el azar uniforme 1/32 = 0,03125. La columna predicha sale de la predicción del run 52153058669 (`simulated`, mismo backend, mismo layout y calibración publicada a las 17:21:20 UTC; el job usó `job.properties()` de las 18:39:13 UTC). P(éxito) medido va de 0,008 a 0,986 y el predicho de 0,475 a 0,983; **23 de 25 circuitos pasan**; `ramsey_x_40us` y `ramsey_y_40us` quedan `fail` con P(éxito) 0,008 y 0,010 (fuera de la base de 00000 por la fase coherente de la precesión libre, no por un fallo del job; el registro conserva las 7 comprobaciones de procedencia en `hardware_measured`).

| Circuito | Familia | P(éxito) [IC 95 %] — `hardware_measured` | Predicha — `simulated` | Veredicto |
|---|---|---|---:|---|
| `ramsey_x_0us` | coherence | 0,9819 [0,9752, 0,9869] | 0,9834 | pass |
| `ramsey_x_10us` | coherence | 0,3740 [0,3533, 0,3952] | 0,8091 | pass |
| `ramsey_x_20us` | coherence | 0,0610 [0,0515, 0,0722] | 0,6719 | pass |
| `ramsey_x_40us` | coherence | 0,0083 [0,0052, 0,0133] | 0,4751 | fail |
| `ramsey_y_0us` | coherence | 0,9746 [0,9669, 0,9806] | 0,9834 | pass |
| `ramsey_y_10us` | coherence | 0,3862 [0,3654, 0,4075] | 0,8091 | pass |
| `ramsey_y_20us` | coherence | 0,0723 [0,0618, 0,0843] | 0,6719 | pass |
| `ramsey_y_40us` | coherence | 0,0098 [0,0063, 0,0150] | 0,4751 | fail |
| `echo_x_0us` | coherence | 0,9771 [0,9696, 0,9827] | 0,9819 | pass |
| `echo_x_10us` | coherence | 0,6982 [0,6780, 0,7177] | 0,8081 | pass |
| `echo_x_20us` | coherence | 0,5410 [0,5194, 0,5625] | 0,6709 | pass |
| `echo_x_40us` | coherence | 0,3032 [0,2837, 0,3235] | 0,4746 | pass |
| `layout_chain` | layout | 0,9858 [0,9797, 0,9901] | 0,9805 | pass |
| `phase_e0_4` | cz_phase | 0,9492 [0,9388, 0,9579] | 0,9727 | pass |
| `phase_e0_12` | cz_phase | 0,9282 [0,9162, 0,9386] | 0,9546 | pass |
| `phase_e0_24` | cz_phase | 0,8721 [0,8569, 0,8858] | 0,9287 | pass |
| `phase_e1_4` | cz_phase | 0,9458 [0,9351, 0,9548] | 0,9678 | pass |
| `phase_e1_12` | cz_phase | 0,8984 [0,8846, 0,9108] | 0,9502 | pass |
| `phase_e1_24` | cz_phase | 0,8574 [0,8416, 0,8719] | 0,9253 | pass |
| `phase_e2_4` | cz_phase | 0,9761 [0,9685, 0,9819] | 0,9731 | pass |
| `phase_e2_12` | cz_phase | 0,9580 [0,9484, 0,9659] | 0,9634 | pass |
| `phase_e2_24` | cz_phase | 0,9399 [0,9288, 0,9494] | 0,9492 | pass |
| `phase_e3_4` | cz_phase | 0,9458 [0,9351, 0,9548] | 0,9766 | pass |
| `phase_e3_12` | cz_phase | 0,9468 [0,9362, 0,9557] | 0,9658 | pass |
| `phase_e3_24` | cz_phase | 0,9258 [0,9136, 0,9364] | 0,9507 | pass |

Las cuentas completas están en el registro; `analysis` es `null` porque el lote de caracterización no define veredicto de conjunto. El validador genérico de señal de un solo resultado ideal no es adecuado para Ramsey con fase coherente: sirve para comprobar que hay señal, pero dos circuitos a 40 µs caen por debajo del azar uniforme al rotar la fase.

### Lectura: coherencia (`estimated`)

- **Ramsey libre X/Y:** P(éxito) cae de 0,982/0,975 en 0 µs a 0,374/0,386 en 10 µs, 0,061/0,072 en 20 µs y 0,008/0,010 en 40 µs. El contraste por qubit cambia de signo en varios qubits a 40 µs (por ejemplo, q0 pasa de 0,984 a −0,442): hay una precesión coherente dependiente del qubit que no está en el modelo térmico.
- **Eco de Hahn X:** P(éxito) baja de 0,977 en 0 µs a 0,698, 0,541 y 0,303 en 10/20/40 µs, muy por encima del Ramsey libre a partir de 10 µs. Los contrastes por qubit siguen positivos a 40 µs (0,37–0,57); un ajuste aproximado de `ln |contraste|` frente al tiempo da constantes de decaimiento de 40 a 78 µs, todas por debajo del T2 de eco publicado del job (78–153 µs) y sensibles a SPAM y al error de la X del eco. El eco recupera coherencia; no se identifica T2* numérico con solo tres longitudes y fases desconocidas.
- **Modelo:** la predicción térmica daba la misma P(éxito) para Ramsey y eco (0,983/0,809/0,672/0,475), porque no modela desfase de baja frecuencia ni precesión coherente; el hardware marca una diferencia grande a 10–40 µs. Es una limitación del modelo, no un fallo de la secuencia.

### Lectura: fase de `cz` (`estimated`)

- **Secuencia sensible a fase:** el control se prepara en |+⟩, el objetivo en |1⟩ y se aplican pares de `cz`; al medir el control en X, una fase ZZ/Z por `cz` se acumula y reduce P(éxito). P(éxito) cae con el número de `cz` en las cuatro aristas: de 0,949 a 0,872 (arista 0), 0,946 a 0,857 (arista 1), 0,976 a 0,940 (arista 2) y 0,946 a 0,926 (arista 3) entre 4 y 24 `cz`. La pendiente de `ln P(éxito)` por `cz` va de 0,11 % a 0,48 % por arista, del mismo orden que la calibración publicada de `cz` (r de 0,13 % a 0,23 %), aunque no es un error por puerta corregido: incluye preparación, lectura y errores de un qubit y no se descompone en fase y bit-flip.
- **Comparación con Job B:** el Job B, en base Z, no veía caída con 8–14 `cz`; esta secuencia sí ve una caída con 4–24 `cz`, como corresponde a una componente de fase/ZZ invisible en Z. No se obtiene el de-embedding de la capa de Clifford ni una tasa total de `cz`; haría falta RB interleaved o un modelo con las fases medidas.

### Calibración de los qubits usados

`job.properties()` tiene `last_update` 2026-12-27 18:39:13 UTC.

| Qubit físico | T1 (µs) | T2 (µs) | Error de lectura |
|---:|---:|---:|---:|
| 109 | 150,9 | 152,8 | 0,61 % |
| 110 | 194,6 | 137,8 | 0,78 % |
| 118 | 217,0 | 150,7 | 0,56 % |
| 128 | 275,2 | 78,2 | 0,27 % |
| 129 | 246,5 | 143,8 | 0,51 % |

### Uso de la cuota de Open Plan

- Antes del envío, UMBRAL estimó 19,92 s (`estimated`): 2 s + 350 µs × 25 PUB × 2048 shots (51 200 ejecuciones). IBM facturó **16 s**, el 80 % de lo estimado.
- IBM registra 34,7 s entre «en ejecución» y «terminado» (36,3 s entre creado y terminado), que no son cuota facturada: los circuitos duran hasta 40 µs y el `rep_delay` de 250 µs domina el coste por ejecución.
- `quota_after` confirma 462 s restantes y 16 s consumidos: 12 ejecuciones suman 138 s facturados.
- Con un coste fijo de 2 s, los 16 s equivalen a unos 273 µs por ejecución, o entre 254 y 293 µs si lo facturado se aparta hasta 1 s del tiempo real; coincide con el rango de las ejecuciones 4–11.

### Limitaciones

- Es una sola ejecución en `ibm_kingston`; la calibración es 1 h 18 min posterior a la de la predicción (mismo backend y layout).
- Sin mitigación de lectura ni tomografía; SPAM y errores de un qubit van dentro de P(éxito).
- Ramsey libre a 40 µs queda por debajo del azar uniforme por la precesión coherente; el validador genérico lo marca `fail` aunque el registro es `hardware_measured` y los datos son utilizables.
- Con 0/10/20/40 µs y una sola secuencia de eco no se separa T2* de T2 de eco ni el error de la X del eco; los tiempos de contraste son aproximados.
- La secuencia de fase de `cz` no es RB ni tomografía; no mide el error total de `cz` ni el de-embedding de la capa de Clifford. No se deduce ningún umbral QEC.

## Ejecución 13: 1Q Clifford RB (P7d) en `ibm_kingston`

Registro [`hardware-run-01a2b956-d6dc-7030-af6a-9c815c120beb.json`](hardware-runs/hardware-run-01a2b956-d6dc-7030-af6a-9c815c120beb.json) (`hardware_run.v2`, `run_id` `01a2b956-d6dc-7030-af6a-9c815c120beb`). Es P7d de [#140](https://github.com/clevervi/Umbral/issues/140) ([#214](https://github.com/clevervi/Umbral/issues/214)): 24 circuitos deterministas de `error_sources_rb`, sin mitigación, con 4 longitudes de 1Q Clifford RB (1/8/32/64 Cliffords) x 6 secuencias aleatorias por longitud, cada una con su inversa exacta, sobre los 5 qubits en paralelo. Son 24 PUB x 2048 shots = 49 152 ejecuciones. `error_sources_rb` se aprobó con su [predicción con ruido](noise-predictions.md#p7d-1q-clifford-rb) (run 52161910304) y recibió autorización expresa antes del envío.

### Ejecución

| Campo | Valor |
|---|---|
| Procesador | `ibm_kingston`, Heron r2, 156 qubits, versión 1.0.0 |
| Job | `dcontdhkg2os73es8ccg`, estado del proveedor `DONE` |
| Tiempos de IBM (UTC) | creado 21:10:14.79, en ejecución 21:28:19.38, terminado 21:28:37.80 (2026-12-27); unos 18 min de espera en cola y 18,4 s en ejecución |
| Circuitos | `rb_len{1,8,32,64}_t{0..5}`; todos miden los 5 qubits; los nombres, longitudes y parámetros públicos están en el registro |
| Circuitos transpilados | layout compartido [89, 90, 91, 98, 111] (referencia `rb_len64_t5`): profundidades 6-7 (longitud 1), 27-28 (8), 95-98 (32) y 186-192 (64); profundidad máxima 192; 5 qubits activos y ninguna puerta de dos qubits; las barreras entre Cliffords conservan la secuencia RB bajo optimización 3 |
| Opciones | Sampler en modo job, 2048 shots por PUB, `max_execution_time` 30 s, tope de 65 536 ejecuciones, nivel de optimización 3, sin twirling, desacoplamiento dinámico ni mitigación |
| Etiquetas | 8 |
| Software | umbral 0.1.0 (commit `3e2e935`), adaptador `ibm.v2`, qiskit 2.6.3, qiskit-ibm-runtime 0.52.1, Python 3.12.16 |

### Resultados por circuito (cuentas en bruto)

Cada circuito tiene un resultado ideal determinista (`00000`) y pasa si el intervalo de Wilson al 95 % de P(éxito) excluye por debajo el azar uniforme 1/32 = 0,03125. La columna predicha sale de la predicción del run 52161910304 (`simulated`, `ibm_kingston`, calibración del 2026-12-27 19:50:36, layout [128, 89, 117, 149, 148]). El envío usó `ibm_kingston` pero la selección de layout con la calibración del 2026-12-27 20:04:32 eligió [89, 90, 91, 98, 111]; la calibración del job es del 2026-12-27 21:02:48. P(éxito) medido va de 0,849 a 0,966 y el predicho de 0,927 a 0,990; **24 de 24 circuitos pasan** (`hardware_measured`).

| Circuito | Longitud (Cliffords) | P(éxito) [IC 95 %] — `hardware_measured` | Predicha — `simulated` (otro layout) | Veredicto |
|---|---:|---|---:|---|
| `rb_len1_t0` | 1 | 0,9634 [0,9543, 0,9707] | 0,9888 | pass |
| `rb_len1_t1` | 1 | 0,9531 [0,9431, 0,9615] | 0,9893 | pass |
| `rb_len1_t2` | 1 | 0,9600 [0,9506, 0,9676] | 0,9888 | pass |
| `rb_len1_t3` | 1 | 0,9609 [0,9516, 0,9685] | 0,9897 | pass |
| `rb_len1_t4` | 1 | 0,9658 [0,9570, 0,9729] | 0,9893 | pass |
| `rb_len1_t5` | 1 | 0,9624 [0,9533, 0,9698] | 0,9883 | pass |
| `rb_len8_t0` | 8 | 0,9448 [0,9341, 0,9539] | 0,9814 | pass |
| `rb_len8_t1` | 8 | 0,9526 [0,9426, 0,9610] | 0,9829 | pass |
| `rb_len8_t2` | 8 | 0,9492 [0,9388, 0,9579] | 0,9814 | pass |
| `rb_len8_t3` | 8 | 0,9526 [0,9426, 0,9610] | 0,9814 | pass |
| `rb_len8_t4` | 8 | 0,9312 [0,9194, 0,9413] | 0,9819 | pass |
| `rb_len8_t5` | 8 | 0,9438 [0,9330, 0,9530] | 0,9819 | pass |
| `rb_len32_t0` | 32 | 0,9087 [0,8954, 0,9204] | 0,9590 | pass |
| `rb_len32_t1` | 32 | 0,8804 [0,8656, 0,8937] | 0,9585 | pass |
| `rb_len32_t2` | 32 | 0,9009 [0,8872, 0,9131] | 0,9575 | pass |
| `rb_len32_t3` | 32 | 0,9014 [0,8877, 0,9135] | 0,9600 | pass |
| `rb_len32_t4` | 32 | 0,9028 [0,8892, 0,9149] | 0,9590 | pass |
| `rb_len32_t5` | 32 | 0,8848 [0,8702, 0,8979] | 0,9600 | pass |
| `rb_len64_t0` | 64 | 0,8784 [0,8636, 0,8919] | 0,9336 | pass |
| `rb_len64_t1` | 64 | 0,8516 [0,8355, 0,8663] | 0,9282 | pass |
| `rb_len64_t2` | 64 | 0,8667 [0,8513, 0,8807] | 0,9297 | pass |
| `rb_len64_t3` | 64 | 0,8486 [0,8325, 0,8635] | 0,9312 | pass |
| `rb_len64_t4` | 64 | 0,8677 [0,8523, 0,8817] | 0,9272 | pass |
| `rb_len64_t5` | 64 | 0,8740 [0,8589, 0,8877] | 0,9282 | pass |

Las cuentas completas están en el registro; `analysis` es `null` porque el lote de caracterización no define veredicto de conjunto. La P(éxito) media por longitud baja de 0,961 en 1 Clifford a 0,946 en 8, 0,896 en 32 y 0,865 en 64; la predicción daba 0,989, 0,982, 0,959 y 0,930. La diferencia no es una validación limpia del modelo porque el layout cambió entre predecir y enviar; el modelo acertó el veredicto (24/24 `pass`) pero fue optimista en las cifras.

### Lectura: error medio por Clifford (`estimated`)

- **Ajuste:** para cada qubit físico se usa la marginal P(0) de las 24 secuencias (6 por longitud) y se ajusta P(0) = 0,5 + A·p^L con mínimos cuadrados ponderados por la varianza binomial de 2048 shots. El error medio por Clifford es r = (1 − p)/2; la incertidumbre es la del ajuste con esa varianza binomial (no incluye deriva ni sistemáticos).
- **Resultado:** r va de 0,0253 % a 0,0478 % por Clifford, con media 0,0384 %. El qubit 98 tiene el menor (0,0253 ± 0,0019 %) y el 111 el mayor (0,0478 ± 0,0031 %). La amplitud A (0,486 a 0,498) corresponde a P(0) en L = 0 de 0,986 a 0,998, coherente con P(0|0) de la calibración (0,9885 a 0,9978).
- **Comparación con la calibración:** los circuitos transpilados usan de media 0,63 a 0,70 `sx` y 0,14 a 0,17 `x` por Clifford y qubit. Con los errores publicados de `sx`/`x` (0,0156 % a 0,0258 % por puerta) eso da entre 0,0130 % y 0,0214 % por Clifford; lo medido es 1,19 a 3,68 veces esa estimación. La calibración publicada de un qubit subestima el error medio de Clifford de estas secuencias; el RB incluye además errores coherentes, desfase, fugas o deriva que la calibración no resuelve, y cada Clifford se sintetiza con un número variable de `sx`/`x` y `rz` virtuales.
- **Lectura:** es un error medio por Clifford sobre el conjunto de 24 Cliffords muestreados con palabras H/S, no el error de una puerta concreta ni el error total de `cz`. Sirve como capa de un qubit medida para separar fuentes y como referencia frente al error total de `cz`, que sigue necesitando RB interleaved de dos qubits.

### Calibración de los qubits usados

`job.properties()` tiene `last_update` 2026-12-27 21:02:48 UTC. La última columna es el cociente entre el r medido y la estimación estrecha con `sx`/`x` publicados en la tabla.

| Qubit físico | T1 (µs) | T2 (µs) | Error de lectura | Error `sx`/`x` | r RB (% por Clifford) | Medido / calibración |
|---:|---:|---:|---:|---:|---:|---:|
| 89 | 307,6 | 197,4 | 0,67 % | 0,0248 % | 0,0358 ± 0,0025 % | 1,70 |
| 90 | 191,6 | 173,3 | 1,65 % | 0,0175 % | 0,0392 ± 0,0031 % | 2,72 |
| 91 | 230,5 | 112,1 | 0,62 % | 0,0257 % | 0,0439 ± 0,0023 % | 2,14 |
| 98 | 291,2 | 78,2 | 0,52 % | 0,0255 % | 0,0253 ± 0,0019 % | 1,19 |
| 111 | 353,1 | 230,0 | 0,98 % | 0,0156 % | 0,0478 ± 0,0031 % | 3,68 |

### Uso de la cuota de Open Plan

- Antes del envío, UMBRAL estimó 19,20 s (`estimated`): 2 s + 350 µs x 24 PUB x 2048 shots (49 152 ejecuciones). IBM facturó **16 s**, el 83 % de lo estimado.
- IBM registra 18,4 s entre «en ejecución» y «terminado» (18 min 23 s entre creado y terminado, casi todo espera en cola), que no son cuota facturada: el `rep_delay` de 250 µs domina el coste por ejecución.
- `quota_after` confirma 446 s restantes y 16 s consumidos: 13 ejecuciones suman 154 s facturados.
- Con un coste fijo de 2 s, los 16 s equivalen a unos 285 µs por ejecución, dentro del rango de las ejecuciones 4-12.

### Limitaciones

- Es una sola ejecución en `ibm_kingston`; la predicción usó otra calibración y otro layout, así que la comparación de P(éxito) es cualitativa.
- Solo 5 qubits, 6 secuencias aleatorias por longitud (deterministas) y 2048 shots por circuito; el ajuste supone un decaimiento exponencial único y no separa relajación, desfase, errores coherentes ni deriva.
- 1Q Clifford RB mide el error medio por Clifford de un qubit sintetizado; no mide el error total ni la fase de `cz`, no es RB interleaved de dos qubits y no aísla la preparación/lectura.
- Sin mitigación de lectura ni tomografía; no se deduce ningún umbral QEC. Los registros históricos anteriores no se modifican.

## Ejecución 14: Ramsey y eco (P7e) en `ibm_fez`

Registro [`hardware-run-01a2b9a5-dc91-7154-8d8a-4f363d3e25e9.json`](hardware-runs/hardware-run-01a2b9a5-dc91-7154-8d8a-4f363d3e25e9.json) (`hardware_run.v2`, `run_id` `01a2b9a5-dc91-7154-8d8a-4f363d3e25e9`). Es P7e de [#140](https://github.com/clevervi/Umbral/issues/140) ([#214](https://github.com/clevervi/Umbral/issues/214)): 30 circuitos deterministas de `error_sources_ramsey`, sin mitigación, con 10 retrasos de Ramsey X (0, 2, 5, 8, 12, 16, 20, 25, 30 y 40 µs) y 5 de eco de Hahn X (0, 10, 20, 40 y 60 µs) en dos grupos activos (qubits 012 y 34; los inactivos quedan en |0⟩). Son 30 PUB x 2048 shots = 61 440 ejecuciones. `error_sources_ramsey` se aprobó con su [predicción con ruido](noise-predictions.md#p7e-ramsey-y-eco-para-t2) (run 52179075985) y recibió autorización expresa antes del envío.

### Ejecución

| Campo | Valor |
|---|---|
| Procesador | `ibm_fez`, Heron r2, 156 qubits, versión 1.3.37 |
| Job | `dcop5s63bgfs73e0dg6g`, estado del proveedor `DONE` |
| Tiempos de IBM (UTC) | creado 22:36:32.65, en ejecución 22:36:33.53, terminado 22:39:00.70 (2026-12-27); 2 min 28 s de reloj y 20 s facturados |
| Circuitos | `ramsey_{012,34}_{0,2,5,8,12,16,20,25,30,40}us` y `echo_{012,34}_{0,10,20,40,60}us`; todos miden los 5 qubits |
| Circuitos transpilados | layout compartido [2, 4, 50, 132, 58] (referencia `echo_012_0us`, el mismo de la predicción): profundidades 7-8 en Ramsey y 8-10 en eco; 4-6 `sx`, 8-12 `rz` y hasta 6 esperas por circuito; 5 qubits activos y ninguna puerta de dos qubits; las barreras entre bloques conservan las esperas |
| Opciones | Sampler en modo job, 2048 shots por PUB, `max_execution_time` 30 s, tope de 65 536 ejecuciones, nivel de optimización 3, sin twirling, desacoplamiento dinámico ni mitigación |
| Etiquetas | 8 |
| Software | umbral 0.1.0 (commit `594bb28`), adaptador `ibm.v2`, qiskit 2.6.3, qiskit-ibm-runtime 0.52.1, Python 3.12.16 |

### Resultados por circuito (cuentas en bruto)

El validador acepta cualquier resultado de los qubits activos y exige los inactivos en 0: así P(éxito) no depende de la fase de Ramsey y mide sobre todo la fidelidad de los qubits inactivos y de lectura. P(éxito) medido va de 0,971 a 0,999 y el predicho de 0,995 a 0,999; **30 de 30 circuitos pasan**. La TVD va de 0,021 a 0,951 porque la referencia ideal es determinista (`00000`) mientras los qubits activos se reparten entre los resultados aceptados; no es una medida de coherencia. La calibración del job es la misma que la de la predicción (`last_update` 2026-12-27 11:57:08 UTC) y el layout también, así que la comparación de P(éxito) es directa: el modelo acertó el veredicto y fue ligeramente optimista en la fidelidad de lectura/inactivos.

| Circuito | P(éxito) [IC 95 %] — `hardware_measured` | Predicha — `simulated` | Veredicto |
|---|---|---:|---|
| `ramsey_012_0us` | 0,9976 [0,9943, 0,9990] | 0,9990 | pass |
| `ramsey_34_0us` | 0,9790 [0,9718, 0,9844] | 0,9956 | pass |
| `ramsey_012_2us` | 0,9980 [0,9950, 0,9992] | 0,9990 | pass |
| `ramsey_34_2us` | 0,9712 [0,9630, 0,9776] | 0,9951 | pass |
| `ramsey_012_5us` | 0,9961 [0,9923, 0,9980] | 0,9990 | pass |
| `ramsey_34_5us` | 0,9829 [0,9763, 0,9877] | 0,9956 | pass |
| `ramsey_012_8us` | 0,9985 [0,9957, 0,9995] | 0,9990 | pass |
| `ramsey_34_8us` | 0,9795 [0,9724, 0,9848] | 0,9956 | pass |
| `ramsey_012_12us` | 0,9966 [0,9930, 0,9983] | 0,9990 | pass |
| `ramsey_34_12us` | 0,9800 [0,9730, 0,9852] | 0,9956 | pass |
| `ramsey_012_16us` | 0,9937 [0,9892, 0,9963] | 0,9990 | pass |
| `ramsey_34_16us` | 0,9834 [0,9769, 0,9881] | 0,9956 | pass |
| `ramsey_012_20us` | 0,9990 [0,9964, 0,9997] | 0,9990 | pass |
| `ramsey_34_20us` | 0,9717 [0,9636, 0,9780] | 0,9956 | pass |
| `ramsey_012_25us` | 0,9966 [0,9930, 0,9983] | 0,9990 | pass |
| `ramsey_34_25us` | 0,9756 [0,9680, 0,9814] | 0,9956 | pass |
| `ramsey_012_30us` | 0,9961 [0,9923, 0,9980] | 0,9990 | pass |
| `ramsey_34_30us` | 0,9795 [0,9724, 0,9848] | 0,9956 | pass |
| `ramsey_012_40us` | 0,9951 [0,9910, 0,9973] | 0,9990 | pass |
| `ramsey_34_40us` | 0,9766 [0,9691, 0,9823] | 0,9951 | pass |
| `echo_012_0us` | 0,9966 [0,9930, 0,9983] | 0,9990 | pass |
| `echo_34_0us` | 0,9775 [0,9702, 0,9831] | 0,9951 | pass |
| `echo_012_10us` | 0,9985 [0,9957, 0,9995] | 0,9990 | pass |
| `echo_34_10us` | 0,9795 [0,9724, 0,9848] | 0,9956 | pass |
| `echo_012_20us` | 0,9976 [0,9943, 0,9990] | 0,9990 | pass |
| `echo_34_20us` | 0,9746 [0,9669, 0,9806] | 0,9961 | pass |
| `echo_012_40us` | 0,9956 [0,9917, 0,9977] | 0,9990 | pass |
| `echo_34_40us` | 0,9722 [0,9641, 0,9785] | 0,9956 | pass |
| `echo_012_60us` | 0,9961 [0,9923, 0,9980] | 0,9990 | pass |
| `echo_34_60us` | 0,9780 [0,9707, 0,9835] | 0,9956 | pass |

Las cuentas completas están en el registro; `analysis` es `null` porque el lote de caracterización no define veredicto de conjunto.

### Lectura: T2* frente a T2 de eco (`estimated`)

- **Método:** para cada qubit activo se toma la marginal P(0) de sus circuitos y el contraste c = 2·P(0) − 1. Se ajusta un coseno amortiguado c(t) = A·exp(−t/T2*)·cos(2πft + φ) por mínimos cuadrados ponderados con la varianza binomial de 2048 shots, y al eco c(t) = A·exp(−t/T2eco). El contraste se usa sin corregir lectura (la asimetría publicada es ≤ 0,5 % y la corrección cambia T2* menos del 2 %). La incertidumbre es la del ajuste con esa varianza binomial; no incluye deriva ni error de modelo.
- **Resultado:** T2* es de 43,7 a 106,7 µs sobre los qubits donde el ajuste está acotado (q1, q2, q3 y q4), con una incertidumbre de 2 a 67 µs; q4 muestra el T2* más corto (43,7 ± 2,4 µs) y el mayor desfase (16,37 kHz), mientras que q1 y q2 quedan cerca de su T2 de eco. El eco da T2eco de 70,9 a 148,2 µs, sistemáticamente por debajo del T2 publicado salvo en q0 (148,2 frente a 156,8 µs); q1 cae a 70,9 µs frente a 126,3 µs publicados.
- **q0 no queda acotado:** con la ventana de 40 µs, el decaimiento lento de q0 se confunde con la oscilación (T2* ≈ 89 µs, incertidumbre ±224 µs); el perfil de χ² solo da T2* ≳ 60 µs. Para acotarlo haría falta una ventana más larga o medir dos cuadraturas.
- **Modelo de envolvente:** una envolvente gaussiana da T2* de 36 a 83 µs (20-30 % menor que la exponencial); el ajuste exponencial es el estándar y el que se reporta. El residuo de q3 es algo mayor que el binomial (RMS 0,034), señal de que un modelo exponencial simple no captura toda su señal.
- **Por qué P7e y no P7c:** los circuitos `ramsey_x` y `ramsey_y` de P7c miden la misma supervivencia en la base de preparación (cos φ), no dos cuadraturas, y con 4 retrasos no se separa T2* de la frecuencia. P7e muestrea 10 retrasos en una base y ajusta frecuencia, fase y envolvente; la diferencia con T2 de eco se ve en q4 (44 frente a 120 µs) y en q2 (71 frente a 75 µs).

### Calibración de los qubits usados

`job.properties()` tiene `last_update` 2026-12-27 11:57:08 UTC; la tabla da T1 y T2 publicados junto al ajuste de esta ejecución. f es la frecuencia de detuning del ajuste de Ramsey.

| Qubit lógico / físico | T1 (µs) | T2 cal. (µs) | T2* Ramsey (µs) | f (kHz) | T2 eco Hahn (µs) | T2* / T2 eco |
|---:|---:|---:|---:|---:|---:|---:|
| 0 / 2 | 189,9 | 156,8 | 89,1 ± 223,7 | 3,88 | 148,2 ± 13,4 | 0,60 |
| 1 / 4 | 148,3 | 126,3 | 77,4 ± 17,7 | 8,97 | 70,9 ± 3,9 | 1,09 |
| 2 / 50 | 114,2 | 95,6 | 71,4 ± 5,3 | 12,37 | 75,4 ± 4,2 | 0,95 |
| 3 / 132 | 193,6 | 167,0 | 106,7 ± 67,3 | 6,17 | 147,3 ± 12,8 | 0,72 |
| 4 / 58 | 160,3 | 131,6 | 43,7 ± 2,4 | 16,37 | 119,6 ± 9,1 | 0,37 |

### Uso de la cuota de Open Plan

- Antes del envío, UMBRAL estimó 23,50 s (`estimated`): 2 s + 350 µs x 30 PUB x 2048 shots (61 440 ejecuciones). IBM facturó **20 s**, el 85 % de lo estimado.
- IBM registra 2 min 28 s entre creado y terminado (147 s entre «en ejecución» y «terminado»), que no son cuota facturada: las esperas de hasta 60 µs y el `rep_delay` de 250 µs alargan el reloj del job.
- `quota_after` confirma 426 s restantes y 20 s consumidos: 14 ejecuciones suman 174 s facturados.
- Con un coste fijo de 2 s, los 20 s equivalen a unos 293 µs por ejecución, dentro del rango de las ejecuciones 4-13.

### Limitaciones

- Es una sola ejecución en `ibm_fez`; las esperas de Ramsey se limitan a 40 µs, así que q0 queda degenerado con la frecuencia y su T2* no está acotado por arriba.
- La exponencial es un modelo elegido; la gaussiana da valores 20-30 % menores y el residuo de q3 es mayor que el binomial. No se separan desfase lento, ruido de baja frecuencia y errores coherentes.
- El validador de P(éxito) no mide coherencia (acepta cualquier resultado de los qubits activos); la señal está en las marginales por qubit.
- Sin mitigación de lectura ni tomografía; no se mide el error total de `cz` ni su de-embedding, y no se deduce ningún umbral QEC. Los registros históricos anteriores no se modifican.
