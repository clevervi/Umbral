# Predicciones con ruido

Issues: [#102](https://github.com/clevervi/Umbral/issues/102) (Q18), [#104](https://github.com/clevervi/Umbral/issues/104) y [#89](https://github.com/clevervi/Umbral/issues/89), M10. Estado: **4 predicciones publicadas** (2026-12-10 y 2026-12-11). La de `ghz8` aprobó la etapa de 8 qubits, y la [ejecución 5](hardware-runs.md#ejecución-5-ghz-de-8-qubits-con-m3-en-ibm_marrakesh) la midió después en la QPU. La de `ghz_parity` aprobó ese experimento para enviarlo, y la [ejecución 6](hardware-runs.md#ejecución-6-fidelidad-ghz-por-oscilaciones-de-paridad-con-m3-en-ibm_marrakesh) lo midió después. La de `qft_qpe` aprobó ese experimento para enviarlo, y la [ejecución 7](hardware-runs.md#ejecución-7-qft-inversa-y-estimación-de-fase-en-ibm_marrakesh) lo midió después.

Una predicción con ruido (`umbral qpu predict`, `action = predict` en [`qpu.yml`](../../.github/workflows/qpu.yml)) pasa la misma barrera económica que un envío, compila el experimento como lo haría `submit`, lee la calibración que el backend publica en ese momento y simula el circuito transpilado con Qiskit Aer (matriz densidad). No envía ningún job ni gasta cuota. Todo lo que produce es clase `simulated` ([METHODOLOGY §2](../methodology/METHODOLOGY.md#2-clasificación-de-la-evidencia)): sirve para decidir si un experimento dará señal antes de gastar cuota, nunca como resultado de hardware. Cómo lanzarla: [activación de QPU](../operations/qpu-activation.md#predecir-con-ruido-antes-de-enviar).

Cada etapa de qubits por encima de 5 (`QUBIT_STAGES` en [`umbral.hardware.limits`](../../src/umbral/hardware/limits.py)) se aprueba en su propio PR con la predicción del experimento que la usa. Un experimento nuevo en una etapa ya aprobada entra como candidato y se aprueba igual. El registro `noise_prediction` se guarda en [`noise-predictions/`](noise-predictions/) porque los artefactos de Actions caducan a los 30 días.

[`tests/hardware/test_published_predictions.py`](../../tests/hardware/test_published_predictions.py) comprueba en CI que cada registro publicado es válido y canónico, que no contiene el CRN de la instancia, que es `simulated` sobre un backend físico del plan Open, que la referencia ideal, las cuentas esperadas y el veredicto de cada circuito se recalculan igual, que este documento lo cita y que cada etapa aprobada por encima de 5, cada experimento que la usa y cada experimento que entró como candidato en una etapa ya aprobada (`ghz_parity` y `qft_qpe`) tiene una predicción publicada que pasa: el veredicto de conjunto si el experimento lo tiene (`ghz_parity`) y, si no, el de todos sus circuitos. En el job de hardware del CI, que instala Aer, también reproduce cada distribución predicha desde la calibración y el QASM transpilado guardados.

## Registro de predicciones

| Fecha (UTC) | Run | Experimento | Backend y calibración | Etapa | Shots | Cifra predicha [IC 95 %] | Evidencia | Registro |
|---|---|---|---|---|---:|---|---|---|
| 2026-12-10 21:13 | [48648764998](https://github.com/clevervi/Umbral/actions/runs/48648764998) | `ghz8` (`ghz.v1`, n = 8) | `ibm_marrakesh`, calibración del 2026-12-10 18:20:11 | 8 (candidato al predecir) | 4096 | P(ideal) 0,874 [0,863, 0,884] | `simulated` | [JSON](noise-predictions/noise-prediction-01a261ce-4956-7187-9e2a-772751945fe6.json) |
| 2026-12-10 21:15 | [48648883698](https://github.com/clevervi/Umbral/actions/runs/48648883698) | `ghz_sizes` (`ghz.v1`, n = 2, 3 y 5) | `ibm_marrakesh`, calibración del 2026-12-10 18:20:11 | 5 (aprobada) | 4096 por circuito | P(ideal) 0,967 / 0,960 / 0,916 | `simulated` | [JSON](noise-predictions/noise-prediction-01a261cf-a95d-72c2-bfab-afa3c2f56ab8.json) |
| 2026-12-11 03:01 | [48702537154](https://github.com/clevervi/Umbral/actions/runs/48702537154) | `ghz_parity` (`ghz_parity.v1`, n = 2, 3, 5 y 8, 28 circuitos) | `ibm_marrakesh`, calibración del 2026-12-11 02:05:07 | 8 (candidato al predecir) | 1024 por circuito | F 0,955 / 0,937 / 0,896 / 0,828 | `simulated` | [JSON](noise-predictions/noise-prediction-01a2630c-408c-7f79-bbca-bfd518cd537a.json) |
| 2026-12-11 05:52 | [48723892632](https://github.com/clevervi/Umbral/actions/runs/48723892632) | `qft_qpe` (`qft_qpe.v1`, QFT inversa de 2, 3 y 4 qubits y QPE con t = 2, 3 y 4, 24 circuitos) | `ibm_marrakesh`, calibración del 2026-12-11 04:09:54 | 5 (candidato al predecir) | 2048 por circuito | P(estimación correcta) 0,970 / 0,946 / 0,861 (QFT) y 0,899 / 0,821 / 0,812 (QPE) | `simulated` | [JSON](noise-predictions/noise-prediction-01a263a9-6970-722b-a322-74f4b44626d9.json) |

Las dos primeras salen de main en `d5305e2`, con `run_id` `01a261ce-4956-7187-9e2a-772751945fe6` y `01a261cf-a95d-72c2-bfab-afa3c2f56ab8`; la de `ghz_parity`, de main en `8593064`, con `run_id` `01a2630c-408c-7f79-bbca-bfd518cd537a`, y la de `qft_qpe`, de main en `eac1a2f`, con `run_id` `01a263a9-6970-722b-a322-74f4b44626d9`. Usan los qubits físicos 0 a 7 y 0 a 4 de `ibm_marrakesh` (Heron r2), salvo `qft_qpe`, que usa el 39 y del 52 al 55, con nivel de optimización 1 y sin twirling ni desacoplamiento dinámico. El modelo incluye relajación térmica, un canal despolarizante que completa el error publicado de cada puerta y la matriz de lectura asimétrica de cada qubit. IBM informaba de 576 s de cuota restante en las dos primeras, de 565 s en la tercera y de 551 s en la cuarta; una predicción no la consume.

## Contraste con la ejecución 4

La [ejecución 4](hardware-runs.md#ejecución-4-ghz-de-2-3-y-5-qubits-con-4096-shots-y-m3-en-ibm_marrakesh) (run [48631465102](https://github.com/clevervi/Umbral/actions/runs/48631465102), `hardware_measured`) usó el mismo backend, el mismo layout [0, 1, 2, 3, 4], los mismos circuitos transpilados (el QASM es idéntico) y una calibración publicada con la misma fecha (2026-12-10 18:20:11). La predicción de `ghz_sizes` es, por tanto, la del modelo para ese mismo job.

| Circuito | P(ideal) predicha (`simulated`) | P(ideal) medida en bruto [IC 95 %] (`hardware_measured`) | Diferencia | Error medido / error predicho | Fidelidad de Hellinger predicha frente a medida (`estimated`) |
|---|---:|---|---:|---:|---:|
| `bell` | 0,967 | 0,952 [0,945, 0,958] | −0,015 | 1,45 | 0,995 |
| `ghz3` | 0,960 | 0,936 [0,928, 0,943] | −0,024 | 1,61 | 0,991 |
| `ghz5` | 0,916 | 0,886 [0,876, 0,895] | −0,030 | 1,35 | 0,976 |

Lectura (`estimated`):

- El modelo es optimista en los tres circuitos, como anuncian sus limitaciones: la QPU dio entre 1,35 y 1,61 veces el error que predijo. La diferencia crece con el tamaño (1,5, 2,4 y 3,0 puntos).
- El modelo no reparte bien el error entre resultados. Predice que el resultado erróneo más frecuente de `ghz5` es `11110` (3,2 %), porque IBM publica para el qubit 4 un error de lectura P(0|1) del 6,6 %. En la ejecución 4, la calibración de lectura del mismo job midió para ese qubit un 2,9 %, y `11110` salió un 1,3 %. La lectura publicada exagera unos errores y la QPU tiene otros que el modelo no incluye (decoherencia en reposo, diafonía).
- El intervalo de la predicción es solo el de Wilson de las cuentas esperadas. No mide la incertidumbre del modelo, así que no se espera que la medida caiga dentro.

## Etapa de 8 qubits

`ghz8` en los qubits 0 a 7 de `ibm_marrakesh` se compila con profundidad 32 y 7 `cz` en cadena. La predicción da P(ideal) = 0,874 [0,863, 0,884] con 4096 shots: `pass`, muy por encima del umbral de 0,5. El error más frecuente predicho vuelve a ser el del qubit 4 (`11110111`, 2,9 %).

Con el contraste anterior, una corrección pesimista (`estimated`) multiplica el error predicho por 1,61, el peor cociente visto. Da P(ideal) ≈ 1 − 1,61 × 0,126 ≈ 0,80. Para no pasar el umbral, el error real tendría que ser unas 4 veces el predicho. Por eso el [PR 116](https://github.com/clevervi/Umbral/pull/116) añadió 8 a `QUBIT_STAGES` y pasó `ghz8` de candidato a la lista de experimentos que se pueden enviar.

Coste estimado del envío (fórmula de IBM, `estimated`): 3,43 s con 4096 shots y sin mitigación. Con `mitigation = m3`, las 8 lecturas añaden 16 circuitos de calibración: con 4096 shots el job sumaría 69 632 ejecuciones y `check-request` lo rechaza por superar el tope de 65 536; con 2048 shots se estima en 14,19 s. La predicción vale para `ibm_marrakesh` y la calibración que tenía al predecir; un envío con otro backend o tras otra calibración no está cubierto por ella.

### Resultado en la QPU

La [ejecución 5](hardware-runs.md#ejecución-5-ghz-de-8-qubits-con-m3-en-ibm_marrakesh) (run [48696620916](https://github.com/clevervi/Umbral/actions/runs/48696620916)) envió `ghz8` a `ibm_marrakesh` con 2048 shots y M3. El QASM transpilado es el mismo que el de la predicción. IBM había publicado otra calibración a las 01:53 del 2026-12-11, con los mismos T1, T2 y errores de dos qubits, y otros errores de lectura.

| | P(ideal) | Clase |
|---|---|---|
| Predicción (4096 shots) | 0,874 [0,863, 0,884] | `simulated` |
| Corrección pesimista con la que se aprobó la etapa | ≈ 0,80 | `estimated` |
| Medida en bruto (2048 shots) | 0,843 [0,827, 0,858], **pass** | `hardware_measured` |
| Mitigada con M3 | 0,943 | `hardware_mitigated` |

El error medido es 1,24 veces el predicho, dentro del margen que dio el contraste con la ejecución 4. El modelo vuelve a ser optimista, y la corrección pesimista fue conservadora.

## `ghz_parity`: fidelidad GHZ por oscilaciones de paridad

`ghz_parity` ([#104](https://github.com/clevervi/Umbral/issues/104), [METHODOLOGY §2](../methodology/METHODOLOGY.md#2-clasificación-de-la-evidencia)) estima la fidelidad con el GHZ, F = (P + C)/2, para n = 2, 3, 5 y 8 en un solo job: el GHZ medido tal cual da las poblaciones P y 3, 5, 7 y 9 circuitos de fase dan la coherencia C. Usa los qubits 0 a 7 de `ibm_marrakesh`, como la ejecución 5. Los circuitos de fase añaden una capa de `rz` y `sx` por qubit: `ghz8` tiene profundidad 32 y `ghz8_phi1`, 34. La calibración (2026-12-11 02:05:07) tiene los mismos T1, T2 y errores de dos qubits que la de la ejecución 5 (01:53:02); cambian los errores de lectura.

| n | P predicha | C predicha | F predicha [IC 95 %] | Veredicto predicho |
|---:|---:|---:|---|---|
| 2 | 0,971 | 0,939 | 0,955 [0,939, 0,970] | pass |
| 3 | 0,958 | 0,916 | 0,937 [0,923, 0,950] | pass |
| 5 | 0,931 | 0,862 | 0,896 [0,883, 0,909] | pass |
| 8 | 0,882 | 0,774 | 0,828 [0,813, 0,843] | pass |

Todo es `simulated`, con 1024 shots por circuito. Los 24 circuitos de fase pasan también su validación propia (paridad con el signo de la ideal). La fase θ predicha es ≈ 0 porque el modelo no tiene errores coherentes. El modelo incluye el error de lectura, así que la predicción corresponde a las cuentas en bruto, que son las que deciden el veredicto.

Lectura (`estimated`):

- Con la corrección pesimista usada para `ghz8` (el error predicho por 1,61, el peor cociente visto), F queda en 0,927, 0,898, 0,833 y 0,723. Para que F de 8 qubits no pase el umbral de 0,5, el error real tendría que ser 2,9 veces el predicho.
- Esos cocientes (1,24 a 1,61) se midieron sobre poblaciones. La coherencia es además sensible al desfase en reposo, que el modelo no incluye, y el qubit 0, que queda en superposición desde la primera puerta y espera mientras avanza la cadena de `cz`, tiene T2 = 30,6 µs, de 4 a 9 veces menos que los demás. El error de C puede ser, por tanto, proporcionalmente mayor que el de P. Aun con el error de C tres veces el predicho (C ≈ 0,32 para n = 8) y el de P 1,61 veces (P ≈ 0,81), F de 8 qubits sería ≈ 0,57.
- Por eso el [PR 119](https://github.com/clevervi/Umbral/pull/119) pasó `ghz_parity` de candidato a la lista de experimentos que se pueden enviar.

Coste estimado del envío (fórmula de IBM, `estimated`): 22,07 s con 2048 shots sin mitigación (57 344 ejecuciones), y 17,77 s con `mitigation = m3` y 1024 shots (28 + 16 = 44 PUB, 45 056 ejecuciones). Son las mismas ejecuciones que la ejecución 4, que facturó 14 s. Con M3 y 2048 shots, o sin M3 y 4096, el job supera el tope de 65 536 ejecuciones y se rechaza. La predicción vale para `ibm_marrakesh` y la calibración que tenía al predecir.

### Resultado en la QPU

La [ejecución 6](hardware-runs.md#ejecución-6-fidelidad-ghz-por-oscilaciones-de-paridad-con-m3-en-ibm_marrakesh) (run [48705128504](https://github.com/clevervi/Umbral/actions/runs/48705128504)) envió `ghz_parity` a `ibm_marrakesh` con 1024 shots y M3. Los 28 QASM transpilados son los de la predicción, y la calibración publicada era la misma (2026-12-11 02:05:07).

| n | F predicha — `simulated` | Corrección pesimista — `estimated` | F medida en bruto [IC 95 %] — `hardware_measured` | F mitigada con M3 — `hardware_mitigated` | Error medido / predicho |
|---:|---:|---:|---|---:|---:|
| 2 | 0,955 | 0,927 | 0,963 [0,948, 0,978], **pass** | 1,006 | 0,82 |
| 3 | 0,937 | 0,898 | 0,936 [0,923, 0,949], **pass** | 0,987 | 1,01 |
| 5 | 0,896 | 0,833 | 0,887 [0,873, 0,901], **pass** | 0,974 | 1,09 |
| 8 | 0,828 | 0,723 | 0,797 [0,781, 0,812], **pass** | 0,904 | 1,18 |

El error medido, 1 − F, queda entre 0,82 y 1,18 veces el predicho, más cerca que en los contrastes con poblaciones (1,24 a 1,61). El temor a que la coherencia se degradara mucho más que lo predicho por el T2 del qubit 0 no se cumplió: el error de C fue de 0,59 a 1,15 veces el predicho. Lo que el modelo no previó es un giro de fase de −0,114 rad en 8 qubits, porque no tiene errores coherentes. No baja F, pero deja `ghz8_phi2`, cuya paridad ideal es pequeña, en **inconclusive** en lugar del **pass** predicho.

## `qft_qpe`: QFT inversa y estimación de fase

`qft_qpe` ([#89](https://github.com/clevervi/Umbral/issues/89), [QFT inversa y QPE](qft-phase-estimation.md)) mide en un solo job la QFT inversa de 2, 3 y 4 qubits y la estimación de fase con 2, 3 y 4 qubits de conteo: 24 circuitos, sin mitigación. El transpilador eligió los qubits 39, 52, 53, 54 y 55 de `ibm_marrakesh` (layout inicial [55, 53, 52, 39, 54]). Los circuitos tienen las mismas CZ que con el Marrakesh falso: 5, 12 y 24 en la QFT inversa y 15, 24 y 35 en la QPE. Los dos primeros qubits del layout compartido (55 y 53) no son vecinos, así que el enrutado añade SWAP: la mitad de las 24 CZ de la QFT de 4 qubits son de enrutado. Con las duraciones de la calibración, los circuitos duran de 0,6 a 4,0 µs antes de medir.

| Familia | CZ | P(estimación correcta) predicha [IC 95 %] | Ideal | Retención | Circuito más bajo |
|---|---:|---|---:|---:|---|
| `qft_n2` | 5 | 0,970 [0,966, 0,973] | 1 | 0,970 | `qft_n2_x3`, 0,962 |
| `qft_n3` | 12 | 0,946 [0,941, 0,951] | 1 | 0,946 | `qft_n3_x7`, 0,922 |
| `qft_n4` | 24 | 0,861 [0,854, 0,869] | 1 | 0,861 | `qft_n4_x15`, 0,829 |
| `qpe_t2` | 15 | 0,899 [0,892, 0,905] | 0,944 | 0,953 | `qpe_t2_phi1_3`, 0,854 |
| `qpe_t3` | 24 | 0,821 [0,812, 0,829] | 0,931 | 0,881 | `qpe_t3_phi2_3`, 0,767 |
| `qpe_t4` | 35 | 0,812 [0,803, 0,820] | 0,928 | 0,874 | `qpe_t4_phi2_3`, 0,758 |

Todo es `simulated`, con 2048 shots por circuito. Los 24 circuitos pasan, y con ellos el experimento. Sin mitigación, la predicción incluye el error de lectura, como las cuentas en bruto que decidirán el veredicto. La retención baja con las CZ: el ajuste P/P_ideal = P₀·(1 − ε)^m a los 24 circuitos da ε ≈ 0,42 % por CZ y m½ ≈ 160 CZ, más pesimista que con el Marrakesh falso (0,27 % y 260 CZ; [límite de profundidad](qft-phase-estimation.md#límite-práctico-de-profundidad)).

Lectura (`estimated`):

- El qubit 54, que está en el layout de todos los circuitos, tiene T1 = 36,9 µs y T2 = 17,9 µs: su T2 es de 2,8 a 18 veces menor que el de los otros cuatro. El transpilador lo eligió por su lectura (0,43 %, la mejor de los cinco) y por sus CZ, no por su coherencia. El modelo solo le aplica la relajación durante sus puertas, no mientras espera en superposición.
- Para acotarlo, se repitió la simulación en local añadiendo relajación térmica en los intervalos de reposo: programación ALAP con las duraciones de la calibración y `RelaxationNoisePass` de Aer. No forma parte del registro. La P de las familias baja a 0,970, 0,936, 0,841, 0,883, 0,785 y 0,753, entre 1,0 y 1,5 veces el error predicho, dentro de los cocientes vistos en los contrastes anteriores (0,82 a 1,61). El circuito más bajo queda en 0,70 (`qpe_t4_phi1_3`).
- Con la corrección pesimista de siempre (el error predicho por 1,61), el circuito más bajo queda en 0,70 (`qpe_t4_phi2_3`) y la familia más baja, `qpe_t4`, en 0,74. Con 2048 shots, un circuito pasa si P ≥ 0,522. Para que alguno no pase, el error real tendría que ser 2,8 veces el predicho en `qft_n4_x15`, y más de 3,2 veces en los demás.
- Por eso el [PR 123](https://github.com/clevervi/Umbral/pull/123) pasó `qft_qpe` de candidato a la lista de experimentos que se pueden enviar.

Coste estimado del envío (fórmula de IBM, `estimated`): 19,20 s con 2048 shots (49 152 ejecuciones) y 10,60 s con 1024. Con 4096 shots se supera el tope de 65 536 ejecuciones, y el experimento no admite M3. La predicción vale para `ibm_marrakesh` y la calibración que tenía al predecir: si IBM publica otra antes del envío, el transpilador puede elegir otros qubits.

### Resultado en la QPU

La [ejecución 7](hardware-runs.md#ejecución-7-qft-inversa-y-estimación-de-fase-en-ibm_marrakesh) (run [48727997367](https://github.com/clevervi/Umbral/actions/runs/48727997367)) envió `qft_qpe` a `ibm_marrakesh` con 2048 shots y sin mitigación. Los 24 QASM transpilados son los de la predicción, y la calibración publicada tenía los mismos valores (con fecha 2026-12-11 05:37:53).

| Familia | Predicha — `simulated` | Con relajación en reposo — `estimated` | Corrección pesimista — `estimated` | Medida en bruto [IC 95 %] — `hardware_measured` | Error medido / predicho |
|---|---:|---:|---:|---|---:|
| `qft_n2` | 0,970 | 0,970 | 0,952 | 0,979 [0,975, 0,982] | 0,71 |
| `qft_n3` | 0,946 | 0,936 | 0,913 | 0,910 [0,904, 0,916] | 1,67 |
| `qft_n4` | 0,861 | 0,841 | 0,777 | 0,797 [0,789, 0,806] | 1,46 |
| `qpe_t2` | 0,899 | 0,883 | 0,872 | 0,896 [0,889, 0,902] | 1,08 |
| `qpe_t3` | 0,821 | 0,785 | 0,754 | 0,783 [0,774, 0,792] | 1,34 |
| `qpe_t4` | 0,812 | 0,753 | 0,740 | 0,707 [0,697, 0,717] | 1,89 |

Los 24 circuitos pasan, como se predijo. El error medido es de 0,71 a 1,89 veces el predicho por familia y de 0,50 a 2,06 por circuito: el modelo es más optimista aquí que con GHZ (1,24 a 1,61). La corrección pesimista se superó en `qft_n3` y `qpe_t4`, pero ningún circuito se acercó al margen de 2,8 veces que hacía falta para fallar. La estimación con relajación en reposo explica parte de la diferencia (el error medido es de 0,71 a 1,41 veces el suyo). El resto se concentra en el qubit 52, que lee 0 cuando debería leer 1 tres veces más de lo predicho; el qubit 54, el que preocupaba por su T2, queda en 1,4 a 1,5 veces. El ajuste de profundidad medido da ε = 0,89 % por `cz` y m½ ≈ 81 `cz`, frente a 0,42 % y 160 `cz` de la predicción.

## Limitaciones

- Una predicción no es un resultado de hardware: sus cifras nunca se citan como medidas.
- El modelo no incluye decoherencia en reposo entre puertas, diafonía, fugas ni la deriva entre calibraciones. El contraste con la ejecución 4 cuantifica su optimismo solo para 2 a 5 qubits de esta cadena y esta calibración.
- La corrección de `ghz8` extrapola ese contraste de 5 a 8 qubits: es una estimación, no una medida. La de `ghz_parity` lo extrapola además de poblaciones a coherencias. La de `qft_qpe` lo extrapola a otros qubits y a circuitos de hasta 35 CZ.
- La calibración que usa es la que IBM publicaba al predecir. La del momento de enviar puede ser otra.
- La estimación de `qft_qpe` con relajación en reposo es un cálculo local: no se guarda en el registro ni la reproduce un test.
