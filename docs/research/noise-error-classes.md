# Clases de error de la ejecución 7

Issue: [#140](https://github.com/clevervi/Umbral/issues/140) (entrega B2, P2a), M10. Qué publica IBM para cada clase de error de los qubits que usó la [ejecución 7](hardware-runs.md#ejecución-7-qft-inversa-y-estimación-de-fase-en-ibm_marrakesh) (`qft_qpe`, 24 circuitos, `ibm_marrakesh`, qubits 39, 52, 53, 54 y 55), con el fichero y el campo exacto de cada cifra. Las tablas las genera `umbral.research.error_classes` a partir de los dos registros publicados, y `tests/unit/test_error_classes.py` comprueba que coinciden con esta página. No hay ninguna cifra escrita a mano.

Fuentes:

- [Registro de la ejecución](hardware-runs/hardware-run-01a263c6-5dd3-7470-b48e-7f4a01393b9a.json) (`hardware-runs`): calibración de `job.properties()` con `last_update` 2026-12-11 05:37:53 UTC, en el formato anterior a la entrega C de #140: solo T1, T2, `readout_error` y errores de puertas de dos qubits. También el QASM transpilado y la retención medida de cada circuito.
- [Registro de la predicción](noise-predictions/noise-prediction-01a263a9-6970-722b-a322-74f4b44626d9.json) (`noise-predictions`): calibración de `backend.properties()` con `last_update` 2026-12-11 04:09:54 UTC, con los errores de un qubit, P(0\|1), P(1\|0) y las duraciones. Es la única que los tiene.

Las dos horas son distintas y se muestran por separado: que los errores de un qubit, P(0\|1), P(1\|0) y las duraciones de las 04:09:54 siguieran vigentes a las 06:24, la hora del job, está **no determinado**. En los campos comunes, los dos registros tienen los mismos valores.

## Magnitudes

No se mezclan:

| Magnitud | Definición | Clase de evidencia |
|---|---|---|
| r | Infidelidad media de puerta, 1 − F_media, del benchmarking aleatorio (RB) de IBM. En la `cz` incluye la capa de Cliffords de un qubit del RB; en `sx` y `x` es RB simultáneo | `published` |
| e | Error de canal (infidelidad de proceso) de un canal despolarizante con esa r: e = (D + 1)/D·r, 5/4·r en dos qubits y 3/2·r en uno | `estimated` |
| P(0\|1), P(1\|0), `readout_error` | Probabilidad de leer mal tras preparar 1 o 0, y su media. Juntan preparación, la X de la preparación de 1, el decaimiento durante la lectura y la discriminación: es SPAM agregado | `published` |
| Reposo | Error de proceso del twirl de Pauli del amortiguamiento de amplitud y fase durante un intervalo t: p_X = p_Y = (1 − e^(−t/T1))/4, p_Z = (1 − e^(−t/T2))/2 − p_X. Es un escenario: T2 es de eco de Hahn y un reposo libre decae con T2* ≤ T2, que IBM no publica, así que subestima el desfase | `estimated` |
| λ | Número esperado de eventos de una clase en un circuito, Σe. Puede pasar de 1 | `estimated` |
| P≥1 | Probabilidad de al menos un evento de esa clase si son independientes, 1 − Π(1 − e) ≤ λ | `estimated` |
| Pérdida observada | 1 − P/P_ideal del circuito (`validation.metrics.retention`) | `hardware_measured` |

## Por clase

Rango sobre los cinco qubits y las cuatro aristas usadas (las dos direcciones de cada arista llevan el mismo valor). En «Campos», `{q}` es el qubit, `{a}_{b}` la arista e `[i]` el índice en `calibration.gates`. El intervalo de reposo durante una `cz` es la duración de la `cz` (68 ns) y el de una lectura, `readout_length_s` (2,684 µs); los dos salen de la predicción.

| Clase | Magnitud | Unidad | Valor o rango | Fichero | Campos | `source` | `last_update` | Evidencia |
|---|---|---|---|---|---|---|---|---|
| dos qubits | r: infidelidad media de RB de `cz` (incluye la capa de Cliffords de un qubit) | por puerta | 0,00129 a 0,00425 | `hardware-runs` | `calibration.two_qubit_gate_errors.cz_{a}_{b}` | `job.properties()` | 2026-12-11 05:37:53+00:00 | `published` |
| dos qubits | r: infidelidad media de RB de `cz` (incluye la capa de Cliffords de un qubit) | por puerta | 0,00129 a 0,00425 | `noise-predictions` | `calibration.gates[i].error` | `backend.properties()` | 2026-12-11 04:09:54+00:00 | `published` |
| dos qubits | e = 5/4·r: error de canal de `cz` (conversión despolarizante) | por puerta | 0,00161 a 0,00532 | `hardware-runs` | `calibration.two_qubit_gate_errors.cz_{a}_{b}` | `job.properties()` | 2026-12-11 05:37:53+00:00 | `estimated` |
| un qubit | r: infidelidad media de RB de `sx` (RB simultáneo) | por puerta | 1,53·10⁻⁴ a 8,77·10⁻⁴ | `noise-predictions` | `calibration.gates[i].error` | `backend.properties()` | 2026-12-11 04:09:54+00:00 | `published` |
| un qubit | e = 3/2·r: error de canal de `sx` (conversión despolarizante) | por puerta | 2,30·10⁻⁴ a 0,00132 | `noise-predictions` | `calibration.gates[i].error` | `backend.properties()` | 2026-12-11 04:09:54+00:00 | `estimated` |
| un qubit | r: infidelidad media de RB de `x` (RB simultáneo) | por puerta | 1,53·10⁻⁴ a 8,77·10⁻⁴ | `noise-predictions` | `calibration.gates[i].error` | `backend.properties()` | 2026-12-11 04:09:54+00:00 | `published` |
| un qubit | e = 3/2·r: error de canal de `x` (conversión despolarizante) | por puerta | 2,30·10⁻⁴ a 0,00132 | `noise-predictions` | `calibration.gates[i].error` | `backend.properties()` | 2026-12-11 04:09:54+00:00 | `estimated` |
| SPAM | P(0\|1): leer 0 tras preparar 1 (SPAM agregado) | por medida | 0,00732 a 0,0422 | `noise-predictions` | `calibration.qubits.{q}.prob_meas0_prep1` | `backend.properties()` | 2026-12-11 04:09:54+00:00 | `published` |
| SPAM | P(1\|0): leer 1 tras preparar 0 (SPAM agregado) | por medida | 7,32·10⁻⁴ a 0,0142 | `noise-predictions` | `calibration.qubits.{q}.prob_meas1_prep0` | `backend.properties()` | 2026-12-11 04:09:54+00:00 | `published` |
| SPAM | `readout_error`: media de P(0\|1) y P(1\|0) | por medida | 0,00427 a 0,0282 | `noise-predictions` | `calibration.qubits.{q}.readout_error` | `backend.properties()` | 2026-12-11 04:09:54+00:00 | `published` |
| SPAM | `readout_error`: media de P(0\|1) y P(1\|0) | por medida | 0,00427 a 0,0282 | `hardware-runs` | `calibration.qubits.{q}.readout_error` | `job.properties()` | 2026-12-11 05:37:53+00:00 | `published` |
| reposo | Error de proceso del twirl durante una `cz` (escenario; T2 de eco, T2* no publicado) | por intervalo | 1,55·10⁻⁴ a 0,00235 | `noise-predictions` | `calibration.gates[i].length_s`<br>`calibration.qubits.{q}.t1_s`<br>`calibration.qubits.{q}.t2_s` | `backend.properties()` | 2026-12-11 04:09:54+00:00 | `estimated` |
| reposo | Error de proceso del twirl durante una lectura (escenario; T2 de eco, T2* no publicado) | por intervalo | 0,0061 a 0,087 | `noise-predictions` | `calibration.qubits.{q}.readout_length_s`<br>`calibration.qubits.{q}.t1_s`<br>`calibration.qubits.{q}.t2_s` | `backend.properties()` | 2026-12-11 04:09:54+00:00 | `estimated` |

## Por circuito

Cada clase por separado, sin sumarlas:

- `cz`: con la e de su arista en la calibración del job.
- Un qubit: con la e de `sx` y de `x` de la predicción. `rz` es virtual y no cuenta.
- SPAM: con el `readout_error` de cada qubit medido en la calibración del job, sin distinguir el valor ideal del bit.

Los recuentos salen del QASM transpilado de cada circuito y coinciden con `circuits[i].ops`. La pérdida observada va en su propia columna.

| Circuito | `cz` | λ `cz` | P≥1 `cz` | 1 qubit | λ 1 qubit | P≥1 1 qubit | Medidas | λ SPAM | P≥1 SPAM | Pérdida observada (`hardware_measured`) |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `qft_n2_x0` | 5 | 0,00839 | 0,00836 | 11 | 0,00476 | 0,00475 | 2 | 0,0164 | 0,0163 | 0,0117 |
| `qft_n2_x1` | 5 | 0,00839 | 0,00836 | 11 | 0,00486 | 0,00485 | 2 | 0,0164 | 0,0163 | 0,0151 |
| `qft_n2_x2` | 5 | 0,00839 | 0,00836 | 11 | 0,00476 | 0,00475 | 2 | 0,0164 | 0,0163 | 0,0225 |
| `qft_n2_x3` | 5 | 0,00839 | 0,00836 | 12 | 0,00509 | 0,00508 | 2 | 0,0164 | 0,0163 | 0,0361 |
| `qft_n3_x0` | 12 | 0,0227 | 0,0225 | 24 | 0,00867 | 0,00864 | 3 | 0,0282 | 0,028 | 0,0215 |
| `qft_n3_x2` | 12 | 0,0227 | 0,0225 | 24 | 0,00877 | 0,00873 | 3 | 0,0282 | 0,028 | 0,0464 |
| `qft_n3_x5` | 12 | 0,0227 | 0,0225 | 27 | 0,0105 | 0,0105 | 3 | 0,0282 | 0,028 | 0,135 |
| `qft_n3_x7` | 12 | 0,0227 | 0,0225 | 27 | 0,0105 | 0,0105 | 3 | 0,0282 | 0,028 | 0,157 |
| `qft_n4_x0` | 24 | 0,0799 | 0,0769 | 48 | 0,0308 | 0,0303 | 4 | 0,0564 | 0,0554 | 0,125 |
| `qft_n4_x5` | 24 | 0,0799 | 0,0769 | 51 | 0,0327 | 0,0321 | 4 | 0,0564 | 0,0554 | 0,232 |
| `qft_n4_x10` | 24 | 0,0799 | 0,0769 | 49 | 0,032 | 0,0315 | 4 | 0,0564 | 0,0554 | 0,204 |
| `qft_n4_x15` | 24 | 0,0799 | 0,0769 | 51 | 0,0327 | 0,0321 | 4 | 0,0564 | 0,0554 | 0,25 |
| `qpe_t2_phi1_4` | 15 | 0,0306 | 0,0302 | 28 | 0,0163 | 0,0161 | 2 | 0,0164 | 0,0163 | 0,0615 |
| `qpe_t2_phi3_4` | 15 | 0,0306 | 0,0302 | 28 | 0,0163 | 0,0161 | 2 | 0,0164 | 0,0163 | 0,0723 |
| `qpe_t2_phi1_3` | 15 | 0,0306 | 0,0302 | 31 | 0,0173 | 0,0171 | 2 | 0,0164 | 0,0163 | 0,0452 |
| `qpe_t2_phi2_3` | 15 | 0,0306 | 0,0302 | 31 | 0,0173 | 0,0171 | 2 | 0,0164 | 0,0163 | 0,021 |
| `qpe_t3_phi3_8` | 24 | 0,0799 | 0,0769 | 47 | 0,0259 | 0,0256 | 3 | 0,0446 | 0,044 | 0,177 |
| `qpe_t3_phi5_8` | 24 | 0,0799 | 0,0769 | 47 | 0,0259 | 0,0256 | 3 | 0,0446 | 0,044 | 0,185 |
| `qpe_t3_phi1_3` | 24 | 0,0799 | 0,0769 | 50 | 0,0269 | 0,0265 | 3 | 0,0446 | 0,044 | 0,117 |
| `qpe_t3_phi2_3` | 24 | 0,0799 | 0,0769 | 50 | 0,0269 | 0,0265 | 3 | 0,0446 | 0,044 | 0,152 |
| `qpe_t4_phi7_16` | 35 | 0,0818 | 0,0786 | 73 | 0,0353 | 0,0347 | 4 | 0,0344 | 0,034 | 0,295 |
| `qpe_t4_phi9_16` | 35 | 0,0818 | 0,0786 | 73 | 0,0353 | 0,0347 | 4 | 0,0344 | 0,034 | 0,195 |
| `qpe_t4_phi1_3` | 35 | 0,0818 | 0,0786 | 76 | 0,0363 | 0,0357 | 4 | 0,0344 | 0,034 | 0,222 |
| `qpe_t4_phi2_3` | 35 | 0,0818 | 0,0786 | 76 | 0,0363 | 0,0357 | 4 | 0,0344 | 0,034 | 0,239 |

## Qué no se puede decir con estos datos

- **Cuánto pesa cada clase en la pérdida observada.** No hay reparto en porcentaje, ni suma de λ entre clases, ni cociente con la pérdida: en estos 24 circuitos el número de `cz` y el de bits medidos tienen una correlación de 0,82 y no se pueden separar por regresión.
- **El error de la `cz` sin la capa de un qubit.** El r de dos qubits la incluye, y restarla exigiría saber qué síntesis usa el RB de IBM. Queda entre 0 y 5/4·r por arista.
- **El reposo de cada circuito.** Exigiría programar el circuito en el tiempo: es el presupuesto por fuente de la auditoría de #140 (P2b), que no se implementa.
- **Preparación frente a lectura.** P(0\|1) y P(1\|0) las juntan.
- **Fugas, diafonía y errores coherentes.** No se publican ni se miden aquí.
- **La combinación de clases frente a un umbral** de código de superficie: exige una simulación con decodificador ([#42](https://github.com/clevervi/Umbral/issues/42)).
