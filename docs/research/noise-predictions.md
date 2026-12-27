# Predicciones con ruido

Issues: [#102](https://github.com/clevervi/Umbral/issues/102) (Q18), [#104](https://github.com/clevervi/Umbral/issues/104), [#89](https://github.com/clevervi/Umbral/issues/89), [#91](https://github.com/clevervi/Umbral/issues/91), [#135](https://github.com/clevervi/Umbral/issues/135) y [#140](https://github.com/clevervi/Umbral/issues/140)/[#214](https://github.com/clevervi/Umbral/issues/214), M10. Estado: **11 predicciones publicadas** (2026-12-10 a 2026-12-27). La de `ghz8` aprobó la etapa de 8 qubits, y la [ejecución 5](hardware-runs.md#ejecución-5-ghz-de-8-qubits-con-m3-en-ibm_marrakesh) la midió después en la QPU. La de `ghz_parity` aprobó ese experimento para enviarlo, y la [ejecución 6](hardware-runs.md#ejecución-6-fidelidad-ghz-por-oscilaciones-de-paridad-con-m3-en-ibm_marrakesh) lo midió después. La de `qft_qpe` aprobó ese experimento para enviarlo, y la [ejecución 7](hardware-runs.md#ejecución-7-qft-inversa-y-estimación-de-fase-en-ibm_marrakesh) lo midió después. La de `ecdlp_toy` aprobó ese experimento para enviarlo, y la [ejecución 8](hardware-runs.md#ejecución-8-ecdlp-de-juguete-con-etiquetas-compactas-en-ibm_marrakesh) lo midió después, con un veredicto `inconclusive` en lugar del `pass` predicho. La de `reversible_pieces` aprobó ese experimento para enviarlo, y la [ejecución 9](hardware-runs.md#ejecución-9-piezas-de-aritmética-reversible-en-ibm_marrakesh) lo midió después con el mismo QASM, el mismo layout y la misma calibración publicada: veredicto `pass`, como el predicho, con una pérdida de 1,75 a 3,06 veces la predicha.

Una predicción con ruido (`umbral qpu predict`, `action = predict` en [`qpu.yml`](../../.github/workflows/qpu.yml)) pasa la misma barrera económica que un envío, compila el experimento como lo haría `submit`, lee la calibración que el backend publica en ese momento y simula el circuito transpilado con Qiskit Aer (matriz densidad). No envía ningún job ni gasta cuota. Todo lo que produce es clase `simulated` ([METHODOLOGY §2](../methodology/METHODOLOGY.md#2-clasificación-de-la-evidencia)): sirve para decidir si un experimento dará señal antes de gastar cuota, nunca como resultado de hardware. Cómo lanzarla: [activación de QPU](../operations/qpu-activation.md#predecir-con-ruido-antes-de-enviar).

Cada etapa de qubits por encima de 5 (`QUBIT_STAGES` en [`umbral.hardware.limits`](../../src/umbral/hardware/limits.py)) se aprueba en su propio PR con la predicción del experimento que la usa. Un experimento nuevo en una etapa ya aprobada entra como candidato y se aprueba igual. El registro `noise_prediction` se guarda en [`noise-predictions/`](noise-predictions/) porque los artefactos de Actions caducan a los 30 días.

[`tests/hardware/test_published_predictions.py`](../../tests/hardware/test_published_predictions.py) comprueba en CI que cada registro publicado es válido y canónico, que no contiene el CRN de la instancia, que es `simulated` sobre un backend físico del plan Open, que la referencia ideal, las cuentas esperadas y el veredicto de cada circuito se recalculan igual, que este documento lo cita y que cada etapa aprobada por encima de 5, cada experimento que la usa y cada experimento que entró como candidato en una etapa ya aprobada (`ghz_parity`, `qft_qpe`, `ecdlp_toy` y `reversible_pieces`) tiene una predicción publicada que pasa: el veredicto de conjunto si el experimento lo tiene (como esos cuatro) y, si no, el de todos sus circuitos. En el job de hardware del CI, que instala Aer, también reproduce cada distribución predicha desde la calibración y el QASM transpilado guardados.

## Registro de predicciones

| Fecha (UTC) | Run | Experimento | Backend y calibración | Etapa | Shots | Cifra predicha [IC 95 %] | Evidencia | Registro |
|---|---|---|---|---|---:|---|---|---|
| 2026-12-10 21:13 | [48648764998](https://github.com/clevervi/Umbral/actions/runs/48648764998) | `ghz8` (`ghz.v1`, n = 8) | `ibm_marrakesh`, calibración del 2026-12-10 18:20:11 | 8 (candidato al predecir) | 4096 | P(ideal) 0,874 [0,863, 0,884] | `simulated` | [JSON](noise-predictions/noise-prediction-01a261ce-4956-7187-9e2a-772751945fe6.json) |
| 2026-12-10 21:15 | [48648883698](https://github.com/clevervi/Umbral/actions/runs/48648883698) | `ghz_sizes` (`ghz.v1`, n = 2, 3 y 5) | `ibm_marrakesh`, calibración del 2026-12-10 18:20:11 | 5 (aprobada) | 4096 por circuito | P(ideal) 0,967 / 0,960 / 0,916 | `simulated` | [JSON](noise-predictions/noise-prediction-01a261cf-a95d-72c2-bfab-afa3c2f56ab8.json) |
| 2026-12-11 03:01 | [48702537154](https://github.com/clevervi/Umbral/actions/runs/48702537154) | `ghz_parity` (`ghz_parity.v1`, n = 2, 3, 5 y 8, 28 circuitos) | `ibm_marrakesh`, calibración del 2026-12-11 02:05:07 | 8 (candidato al predecir) | 1024 por circuito | F 0,955 / 0,937 / 0,896 / 0,828 | `simulated` | [JSON](noise-predictions/noise-prediction-01a2630c-408c-7f79-bbca-bfd518cd537a.json) |
| 2026-12-11 05:52 | [48723892632](https://github.com/clevervi/Umbral/actions/runs/48723892632) | `qft_qpe` (`qft_qpe.v1`, QFT inversa de 2, 3 y 4 qubits y QPE con t = 2, 3 y 4, 24 circuitos) | `ibm_marrakesh`, calibración del 2026-12-11 04:09:54 | 5 (candidato al predecir) | 2048 por circuito | P(estimación correcta) 0,970 / 0,946 / 0,861 (QFT) y 0,899 / 0,821 / 0,812 (QPE) | `simulated` | [JSON](noise-predictions/noise-prediction-01a263a9-6970-722b-a322-74f4b44626d9.json) |
| 2026-12-11 12:07 | [48778395580](https://github.com/clevervi/Umbral/actions/runs/48778395580) | `ecdlp_toy` (`ecdlp_toy.v1`, etiquetas compactas, r = 2, 3, 4 y 5 sobre F_5, 10 circuitos) | `ibm_marrakesh`, calibración del 2026-12-11 11:53:21 | 8 (candidato al predecir) | 4096 por circuito | V 0,71 / 0,47 / 0,67 / −0,03 (r = 2, 3, 4 y 5); veredicto (r = 3 y 4) `pass` | `simulated` | [JSON](noise-predictions/noise-prediction-01a26500-288f-730a-b1da-7ba9875fb2a2.json) |
| 2026-12-12 01:53 | [48915674143](https://github.com/clevervi/Umbral/actions/runs/48915674143) | `reversible_pieces` (`reversible_pieces.v1`, duplicación modular con p = 3 plegada y suma entera de 2 bits, 6 circuitos) | `ibm_marrakesh`, calibración del 2026-12-12 01:43:37 | 8 (candidato al predecir) | 4096 por circuito | P(exacta) 0,672 / 0,802 / 0,672 (duplicación, suma, control x = 0); veredicto (duplicación) `pass` | `simulated` | [JSON](noise-predictions/noise-prediction-01a267f4-f005-7dda-bfb9-a4df920f2128.json) |
| 2026-12-27 11:53 | [52104459901](https://github.com/clevervi/Umbral/actions/runs/52104459901) | `error_sources_idle` (`error_sources_idle.v1`, 24 circuitos: SPAM/crosstalk, reposo a/b/c y eco) | `ibm_fez`, calibración del 2026-12-27 11:09:02 | 5 (candidato al predecir) | 2048 por circuito | P(éxito) 0,852 a 0,995; los 24 circuitos `pass` | `simulated` | [JSON](noise-predictions/noise-prediction-01a2b759-9f46-7d0c-ac0e-90ba26f2185f.json) |
| 2026-12-27 12:09 | [52106281853](https://github.com/clevervi/Umbral/actions/runs/52106281853) | `error_sources_gates` (`error_sources_gates.v1`, 16 circuitos: amplificación de `sx` y de `cz` por arista) | `ibm_kingston`, calibración del 2026-12-27 11:47:23 | 5 (candidato al predecir) | 4096 por circuito | P(éxito) 0,970 a 0,985; los 16 circuitos `pass` | `simulated` | [JSON](noise-predictions/noise-prediction-01a2b768-38ca-7e26-bb7c-3c7ce4851248.json) |
| 2026-12-27 18:33 | [52153058669](https://github.com/clevervi/Umbral/actions/runs/52153058669) | `error_sources_followup` (`error_sources_followup.v1`, 25 circuitos: Ramsey X/Y y eco X a 0/10/20/40 µs, y fase de `cz` en 4 aristas) | `ibm_kingston`, calibración del 2026-12-27 17:21:20 | 5 (candidato al predecir) | 2048 por circuito | P(éxito) 0,475 a 0,983; los 25 circuitos `pass` | `simulated` | [JSON](noise-predictions/noise-prediction-01a2b8c7-a9fa-76ec-9ca9-958c7b44f375.json) |
| 2026-12-27 20:02 | [52161910304](https://github.com/clevervi/Umbral/actions/runs/52161910304) | `error_sources_rb` (`error_sources_rb.v1`, 24 circuitos: 1Q Clifford RB, longitudes 1/8/32/64 x 6 secuencias sobre 5 qubits) | `ibm_kingston`, calibración del 2026-12-27 19:50:36 | 5 (candidato al predecir) | 2048 por circuito | P(éxito) 0,927 a 0,990; los 24 circuitos `pass` | `simulated` | [JSON](noise-predictions/noise-prediction-01a2b919-068b-7e58-8786-64d9d1db8df7.json) |
| 2026-12-27 22:10 | [52179075985](https://github.com/clevervi/Umbral/actions/runs/52179075985) | `error_sources_ramsey` (`error_sources_ramsey.v1`, 30 circuitos: Ramsey X a 10 retrasos y eco de Hahn X a 5 en los grupos 012 y 34) | `ibm_fez`, calibración del 2026-12-27 11:57:08 | 5 (candidato al predecir) | 2048 por circuito | P(éxito) 0,995 a 0,999; los 30 circuitos `pass` | `simulated` | [JSON](noise-predictions/noise-prediction-01a2b98e-75fa-759c-9600-64813c3d14ef.json) |

Las dos primeras salen de main en `d5305e2`, con `run_id` `01a261ce-4956-7187-9e2a-772751945fe6` y `01a261cf-a95d-72c2-bfab-afa3c2f56ab8`; la de `ghz_parity`, de main en `8593064`, con `run_id` `01a2630c-408c-7f79-bbca-bfd518cd537a`, la de `qft_qpe`, de main en `eac1a2f`, con `run_id` `01a263a9-6970-722b-a322-74f4b44626d9`, la de `ecdlp_toy`, de main en `04bdc54`, con `run_id` `01a26500-288f-730a-b1da-7ba9875fb2a2`, y la de `reversible_pieces`, de main en `8d694f8`, con `run_id` `01a267f4-f005-7dda-bfb9-a4df920f2128`. Usan los qubits físicos 0 a 7 y 0 a 4 de `ibm_marrakesh` (Heron r2), salvo `qft_qpe`, que usa el 39 y del 52 al 55, `ecdlp_toy`, que usa del 85 al 88, el 97, el 107 y el 108, y `reversible_pieces`, que usa el 87, el 97 y del 104 al 109, con nivel de optimización 1 y sin twirling ni desacoplamiento dinámico. El modelo incluye relajación térmica, un canal despolarizante que completa el error publicado de cada puerta y la matriz de lectura asimétrica de cada qubit. IBM informaba de 576 s de cuota restante en las dos primeras, de 565 s en la tercera, de 551 s en la cuarta, de 536 s en la quinta y de 522 s en la sexta; una predicción no la consume.

Las dos predicciones de P7 de [#140](https://github.com/clevervi/Umbral/issues/140) (propuesta en [#214](https://github.com/clevervi/Umbral/issues/214)) salen de main en `8902f6c` (`run_id` `01a2b759-9f46-7d0c-ac0e-90ba26f2185f`) y `b838948` (`run_id` `01a2b768-38ca-7e26-bb7c-3c7ce4851248`). Usan `ibm_fez` (qubits 132, 58, 2, 4 y 50; calibración del 2026-12-27 11:09:02) y `ibm_kingston` (qubits 89, 78, 69, 68 y 67; calibración del 2026-12-27 11:47:23), con 2048 y 4096 shots por circuito y nivel de optimización 3. El modelo añade el `delay` explícito como `thermal_relaxation_error(T1, T2, duración)`; el resto de sus límites no cambia. `error_sources_idle` se aprobó con su predicción y `error_sources_gates` también, tras corregir el layout de referencia; los dos se enviaron como Job A (ejecución 10) y Job B (ejecución 11). La predicción de P7c `error_sources_followup` salió de main en `72b619f` (`run_id` `01a2b8c7-a9fa-76ec-9ca9-958c7b44f375`), con `ibm_kingston` y calibración del 2026-12-27 17:21:20, 2048 shots por circuito y layout [110, 109, 118, 129, 128] fijado por `layout_chain`; `error_sources_followup` se aprobó con esta predicción y se envió como P7c ([ejecución 12](hardware-runs.md#ejecución-12-coherencia-y-fase-de-cz-p7c-en-ibm_kingston)): 23/25 circuitos `pass` (los 2 Ramsey a 40 µs fallan el validador genérico por la fase coherente), P(éxito) medida 0,008–0,986 y 16 s facturados (estimado 19,92 s; cuota restante 462 s). El modelo térmico no reproduce la precesión libre ni la mejoría del eco, y la secuencia de fase de `cz` sí muestra caída con el número de `cz`. La predicción de P7d `error_sources_rb` salió de main en `59941fc` (`run_id` `01a2b919-068b-7e58-8786-64d9d1db8df7`), con `ibm_kingston` y calibración del 2026-12-27 19:50:36, 2048 shots por circuito y layout [128, 89, 117, 149, 148]; `error_sources_rb` se aprobó con esta predicción y queda listo para enviar. La predicción de P7e `error_sources_ramsey` salió de main en `04c39e1` (`run_id` `01a2b98e-75fa-759c-9600-64813c3d14ef`), con `ibm_fez` y calibración del 2026-12-27 11:57:08, 2048 shots por circuito y layout [2, 4, 50, 132, 58] (referencia `echo_012_0us`); `error_sources_ramsey` se aprobó con esta predicción y queda listo para enviar.

## P7 de #140: `error_sources_idle` y `error_sources_gates`

Los dos lotes deterministas de P7 ([#214](https://github.com/clevervi/Umbral/issues/214), [Clases de error](noise-error-classes.md)) se predijeron con ruido antes de pedir autorización de QPU. Todo es `simulated`.

- **`error_sources_idle`** (24 circuitos, 2048 shots, `ibm_fez`): los 24 pasan el criterio de señal frente al azar. P(éxito) va de 0,852 a 0,995; los extremos del reposo del peor qubit en la envolvente son `idle_z1_a` 0,921, `idle_x_c` 0,918, `idle_y_c` 0,918 y el eco `echo_x_c` 0,917. El layout [132, 58, 2, 4, 50] es el que maximiza la fidelidad para circuitos de un qubit, donde la conectividad no importa.
- **`error_sources_gates`** (16 circuitos, 4096 shots, `ibm_kingston`): los 16 pasan. La amplificación de `sx` baja P(éxito) de 0,985 (0 capas) a 0,972 (12 capas); la de `cz` queda entre 0,970 y 0,977 según la arista y la longitud. El layout [89, 78, 69, 68, 67] es una cadena conectada fijada por `cz_e0_2` (referencia de layout), de modo que las cuatro aristas lógicas caben sin SWAP y todos los circuitos usan 5 qubits activos.
- **Coste y estado:** 19,20 s estimados para `error_sources_idle` con 2048 shots (49 152 ejecuciones) y 24,94 s para `error_sources_gates` con 4096 (65 536 ejecuciones). `error_sources_idle` se envió como Job A ([ejecución 10](hardware-runs.md#ejecución-10-fuentes-de-error-p7-en-ibm_fez)): 24/24 circuitos `pass`, P(éxito) medida 0,703–0,992, 15 s facturados (estimado 19,20 s) y cuota restante 498 s. El modelo fue optimista en las esperas. `error_sources_gates` se envió como Job B ([ejecución 11](hardware-runs.md#ejecución-11-puertas-y-capa-de-clifford-p7-en-ibm_kingston)): 16/16 circuitos `pass`, P(éxito) medida 0,986–0,993, 20 s facturados (estimado 24,94 s) y cuota restante 478 s. El layout y la calibración cambiaron respecto a la predicción, así que el contraste solo es cualitativo; la componente de bit-flip de `sx` coincide con la calibración y la secuencia de `cz` no mide su error total.

### P7c: coherencia y fase de `cz`

Predicción `error_sources_followup` (25 circuitos, 2048 shots, `ibm_kingston`; run 52153058669): los 25 circuitos pasan (`simulated`). En el modelo térmico Ramsey X/Y y eco X dan la misma P(éxito) (0,983 / 0,809 / 0,672 / 0,475 en 0/10/20/40 µs), porque no incluye desfase de baja frecuencia; la fase de `cz` baja de 0,973 a 0,929 en la arista 0 y de 0,978 a 0,951 en la arista 3 al pasar de 4 a 24 `cz`. El layout [110, 109, 118, 129, 128] lo fija `layout_chain` como referencia. Coste estimado 19,92 s (25 × 2048 = 51 200 ejecuciones); se envió en la [ejecución 12](hardware-runs.md#ejecución-12-coherencia-y-fase-de-cz-p7c-en-ibm_kingston).

### P7d: 1Q Clifford RB

Predicción `error_sources_rb` (24 circuitos, 2048 shots, `ibm_kingston`; run 52161910304): los 24 circuitos pasan (`simulated`). Son 4 longitudes (1/8/32/64 Cliffords) × 6 secuencias aleatorias en los 5 qubits en paralelo; cada secuencia usa palabras H/S uniformes del grupo de Clifford y termina con su inversa exacta. La P(éxito) media baja de 0,989 en 1 Clifford a 0,982 en 8, 0,959 en 32 y 0,930 en 64; el rango por circuito es 0,927 a 0,990. El layout [128, 89, 117, 149, 148] es el que maximiza la fidelidad para circuitos de un qubit, donde la conectividad no importa. Los circuitos transpilados conservan la estructura RB (las barreras entre Cliffords evitan que el nivel de optimización 3 cancele la secuencia); los `sx` crecen de 4–8 en la longitud 1 a 207–227 en la 64. Coste estimado 19,20 s (24 × 2048 = 49 152 ejecuciones); `error_sources_rb` se aprobó con esta predicción y se envió como P7d ([ejecución 13](hardware-runs.md#ejecución-13-1q-clifford-rb-p7d-en-ibm_kingston)): 24/24 circuitos `pass`, P(éxito) medida 0,849-0,966 frente a 0,927-0,990 predicha (la calibración cambió y el layout pasó de [128, 89, 117, 149, 148] a [89, 90, 91, 98, 111]), 16 s facturados (estimado 19,20 s; cuota restante 446 s) y error medio por Clifford de 0,025-0,048 % (media 0,038 %), 1,2-3,7 veces la estimación estrecha con la calibración de `sx`/`x`; el error total de `cz` sigue no determinado.

### P7e: Ramsey y eco para T2*

Predicción `error_sources_ramsey` (30 circuitos, 2048 shots, `ibm_fez`; run 52179075985): los 30 circuitos pasan (`simulated`). Son 10 retrasos de Ramsey X (0, 2, 5, 8, 12, 16, 20, 25, 30 y 40 µs) y 5 de eco de Hahn X (0, 10, 20, 40 y 60 µs) en dos grupos activos (qubits 012 y 34). El validador acepta cualquier resultado de los qubits activos y exige los inactivos en 0, así que P(éxito) va de 0,995 a 0,999 y mide sobre todo la fidelidad de los qubits inactivos y de lectura, no la coherencia; el modelo térmico no tiene desfase coherente, por lo que el decaimiento de las marginales de Ramsey y eco se analizará en la QPU. El layout [2, 4, 50, 132, 58] lo fija `echo_012_0us` como referencia. Coste estimado 23,50 s (30 × 2048 = 61 440 ejecuciones); `error_sources_ramsey` se aprobó con esta predicción y se envió como P7e ([ejecución 14](hardware-runs.md#ejecución-14-ramsey-y-eco-p7e-en-ibm_fez)): 30/30 circuitos `pass`, P(éxito) medida 0,971-0,999 frente a 0,995-0,999 predicha (mismo layout y calibración), 20 s facturados (estimado 23,50 s; cuota restante 426 s). El ajuste de las marginales da T2* de 44 a 107 µs (q0 degenerado con la frecuencia, ≳ 60 µs) y T2 de eco de 71 a 148 µs; el error total de `cz` sigue no determinado.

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

Lo que IBM publica para cada clase de error de esos qubits (dos qubits, un qubit, SPAM y reposo), con el fichero y el campo exacto de cada cifra y λ por clase y circuito, está en [clases de error de la ejecución 7](noise-error-classes.md) ([#140](https://github.com/clevervi/Umbral/issues/140)).

## `ecdlp_toy`: ECDLP de juguete con etiquetas compactas

`ecdlp_toy` ([#91](https://github.com/clevervi/Umbral/issues/91), [ECDLP de juguete](ecdlp-toy.md#en-qpu-versión-mínima-con-etiquetas-91)) mide en un solo job el algoritmo de Shor para el ECDLP en curvas sobre F_5 con etiquetas compactas: 10 circuitos de 4 a 7 qubits, sin mitigación. El transpilador eligió los qubits 85 a 88, 97, 107 y 108 de `ibm_marrakesh` (layout inicial [86, 108, 85, 88, 87, 107, 97]). Las `cz` coinciden con las del Marrakesh falso: 56 en r = 2, 108 en r = 3, de 90 a 122 en r = 4 y de 520 a 555 en r = 5. Con las duraciones de la calibración, los circuitos de r = 2 a 4 duran de 5,4 a 13,2 µs antes de medir, y los de r = 5, de 56 a 59 µs.

| Familia | `cz` | P(éxito) predicha [IC 95 %] | Azar | Ideal | V predicha [IC 95 %] | Circuito más bajo (V) | Veredicto |
|---|---:|---|---:|---:|---|---|---|
| `r2_t1` | 56 | 0,427 [0,412, 0,443] | 0,250 | 0,500 | 0,71 [0,65, 0,77] | k = 1, 0,71 | No |
| `r3_t2` | 108 | 0,353 [0,342, 0,363] | 0,281 | 0,434 | 0,47 [0,40, 0,54] | k = 1, 0,39 | Sí |
| `r4_t2` | 90 a 122 | 0,375 [0,366, 0,383] | 0,125 | 0,500 | 0,67 [0,64, 0,69] | k = 3, 0,60 | Sí |
| `r5_t2` | 520 a 555 | 0,136 [0,131, 0,142] | 0,141 | 0,316 | −0,03 [−0,05, 0,01] | k = 2, −0,07 | No |

Todo es `simulated`, con 4096 shots por circuito; el azar y el ideal de cada familia son la media por disparo de sus circuitos. Los seis circuitos de r = 2, 3 y 4 pasan, y el veredicto del experimento, que solo usa r = 3 y 4, es **pass**. Los cuatro de r = 5 quedan `inconclusive`, indistinguibles del azar, como se esperaba con más de 500 `cz`; no cuentan para el veredicto. Sin mitigación, la predicción incluye el error de lectura, como las cuentas en bruto que decidirán el veredicto. Un ajuste de ln V frente a las `cz` de los seis circuitos de r = 2 a 4 da unos 0,47 % por `cz`, cerca del 0,42 % que predijo `qft_qpe`.

Lectura (`estimated`):

- Con las mismas `cz`, la calibración del día da menos visibilidad que el Marrakesh falso: de 0,39 a 0,79 en r = 3 y 4, frente a 0,62 a 0,88 ([estimación local](ecdlp-toy.md#estimación-local-simulated-no-es-una-predicción-publicada)). El qubit 86, que está en el layout de todos los circuitos, tiene T2 = 37,9 µs, entre 2 y 5 veces menor que el de los otros seis, y la lectura del 85 y del 88 falla un 1,9 % y un 2,7 % de las veces.
- El circuito con menos margen es r = 3 con k = 1. Acepta 5 de los 16 resultados, así que su azar es alto (u = 0,3125), y su ideal solo lo supera en 0,133: con 4096 shots necesita V > 0,11 para pasar. La predicción le da V = 0,39, 6,8 desviaciones típicas sobre el azar. Los otros cinco circuitos del veredicto dejarían de pasar solo si la pérdida de visibilidad, −ln V, fuera más de 4 veces la predicha.
- Para acotar el reposo, se repitió la simulación en local con la calibración del registro, añadiendo relajación térmica en los intervalos de reposo (programación ALAP y `RelaxationNoisePass` de Aer, como en `qft_qpe`). No forma parte del registro. La V de las familias baja a 0,65, 0,30 y 0,57 en r = 2, 3 y 4, y la de r = 3 con k = 1 a 0,20, que sigue pasando a 3,7 desviaciones típicas. Los de r = 5 bajan del azar (V de −0,17 a −0,12): la relajación hacia \|0⟩ concentra los disparos en `0000`, que no da un k̂ válido en esas instancias. Un `fail` en r = 5 indicaría ese sesgo del ruido, no que el algoritmo apunte a un k equivocado.
- En `qft_qpe`, el ε medido fue 2,1 veces el predicho (0,89 % frente a 0,42 % por `cz`). Si aquí la pérdida de visibilidad fuera 2,1 veces la predicha, r = 3 con k = 1 seguiría pasando, con V ≈ 0,13 y 2,4 desviaciones típicas; a partir de 2,35 veces quedaría `inconclusive`, y con él el experimento. Es el riesgo principal del envío. El criterio y las familias del veredicto quedaron fijados en el código antes de predecir, y el resultado se publicará tal como salga.
- Con eso, el [PR 128](https://github.com/clevervi/Umbral/pull/128) pasó `ecdlp_toy` de candidato a la lista de experimentos que se pueden enviar.

Coste estimado del envío (fórmula de IBM, `estimated`): 16,34 s con 4096 shots (40 960 ejecuciones) y 9,17 s con 2048, con 536 s de cuota restante según IBM. El experimento no admite M3. La predicción vale para `ibm_marrakesh` y la calibración que tenía al predecir: si IBM publica otra antes del envío, el transpilador puede elegir otros qubits.

### Resultado en la QPU

La [ejecución 8](hardware-runs.md#ejecución-8-ecdlp-de-juguete-con-etiquetas-compactas-en-ibm_marrakesh) (run [48866561554](https://github.com/clevervi/Umbral/actions/runs/48866561554)) envió `ecdlp_toy` a `ibm_marrakesh` con 4096 shots y sin mitigación. Entre la predicción y el envío, IBM publicó otra calibración (19:52:50) y el transpilador cambió los qubits 85, 86 y 88 por el 106, el 109 y el 110: los circuitos tienen las mismas `cz` y la misma profundidad, sobre otros qubits. Por eso la tabla añade el modelo de `predict` recalculado en local sobre los QASM del job (`estimated`, con la calibración del job completada con la de la predicción; detalle en la ejecución 8).

| Circuito | Predicha — `simulated` | Modelo en los qubits del job — `estimated` | Con reposo, qubits del job — `estimated` | Medida [IC 95 %] — `hardware_measured` | Veredicto medido |
|---|---:|---:|---:|---|---|
| r = 2, k = 1 | 0,71 | 0,80 | 0,76 | 0,66 [0,60, 0,72] | **pass** |
| r = 3, k = 1 | 0,39 | 0,45 | 0,32 | −0,03 [−0,14, 0,08] | **inconclusive** |
| r = 3, k = 2 | 0,53 | 0,56 | 0,44 | 0,32 [0,23, 0,40] | **pass** |
| r = 4, k = 1 | 0,60 | 0,64 | 0,53 | 0,30 [0,27, 0,34] | **pass** |
| r = 4, k = 2 | 0,79 | 0,81 | 0,77 | 0,66 [0,62, 0,70] | **pass** |
| r = 4, k = 3 | 0,60 | 0,61 | 0,50 | 0,43 [0,40, 0,47] | **pass** |
| r = 5 (4 circuitos) | −0,07 a 0,00 | −0,01 a 0,04 | −0,12 a −0,08 | −0,24 a −0,10 | **fail** en tres, **inconclusive** en uno |

Las cifras son visibilidades V. El veredicto del experimento es **inconclusive**, no el **pass** predicho: r = 3 con k = 1 quedó indistinguible del azar, el riesgo que señalaba la predicción. La pérdida de visibilidad, −ln V, fue de 1,2 a 2,4 veces la predicha en los otros cinco circuitos del veredicto y de 1,7 a 2,7 veces la del modelo en los qubits del job, el mismo orden que el ε de `qft_qpe` (2,1 veces). En r = 3, además, el hardware desequilibró dos picos que el modelo da iguales, la firma de un error que el modelo no incluye. r = 5 quedó bajo el azar, como anticipaba la estimación con reposo: la relajación hacia \|0⟩ concentra los disparos en resultados que no dan un k̂ válido.

## `reversible_pieces`: piezas de aritmética reversible

`reversible_pieces` ([#135](https://github.com/clevervi/Umbral/issues/135), [aritmética reversible en QPU](reversible-arithmetic.md#en-qpu-evaluación-parcial-135)) mide en un solo job 6 circuitos deterministas de 5 a 8 qubits, sin mitigación: la duplicación modular con p = 3, plegada por evaluación parcial, con x = 1 y 2 (veredicto) y x = 0 (control), y la suma entera de Cuccaro de 2 bits con tres entradas. El transpilador eligió los qubits 87, 97 y 104 a 109 de `ibm_marrakesh` (layout inicial [87, 108, 104, 109, 97, 107, 106, 105]). Las `cz` coinciden con las del Marrakesh falso: 120 en la duplicación y 65 en la suma, así que se cumple el tope de 120 que fijaba el Issue.

| Familia | `cz` | P(exacta) predicha [IC 99 %] | Azar | P(resultado) | P(ancillas a 0) | Circuito más bajo | Veredicto |
|---|---:|---|---:|---:|---:|---|---|
| `mod_double_p3` | 120 | 0,672 [0,659, 0,685] | 0,0039 | 0,750 | 0,730 | x = 1, 0,667 | Sí |
| `add_n2` | 65 | 0,802 [0,793, 0,811] | 0,031 | 0,849 | 0,896 | (1, 2), 0,796 | No |
| `mod_double_p3_zero` | 120 | 0,672 [0,653, 0,690] | 0,0039 | 0,758 | 0,716 | x = 0, 0,672 | No |

Todo es `simulated`, con 4096 shots por circuito. Los seis circuitos pasan y el veredicto del experimento, que solo usa la duplicación con x = 1 y 2, es **pass**. La nula más alta es la de «relajación» en x = 2 (0,026); la de «identidad», donde discrimina, no pasa de 0,016. Sin mitigación, la predicción incluye el error de lectura, como las cuentas en bruto que decidirán el veredicto.

Lectura (`estimated`):

- El circuito con menos margen es la duplicación con x = 1 (P = 0,667). Con 4096 shots y la nula de relajación en su valor predicho, dejaría de pasar si −ln P fuera más de 8,7 veces la predicha (P < 0,030); x = 2, a partir de 8,2 veces. En las ejecuciones anteriores la pérdida medida fue de 1,2 a 2,7 veces la del modelo. El factor es optimista si la relajación también hace crecer la nula de todo ceros.
- Para acotar el reposo, se repitió la simulación en local con la calibración del registro, añadiendo relajación térmica en los intervalos de reposo (programación ALAP y `RelaxationNoisePass` de Aer, como en `qft_qpe` y `ecdlp_toy`). No forma parte del registro. P(exacta) baja a 0,57 y 0,63 en la duplicación con x = 1 y 2, a 0,74–0,77 en la suma y a 0,57 en el control x = 0, y todos siguen pasando. La nula de relajación no supera 0,026.
- El modelo empírico P ≈ (1 − 0,0089)^cz, con el 0,89 % de la ejecución 7 como observación agregada (no el error físico de una `cz`), da 0,34 para 120 `cz` y 0,56 para 65.
- Con eso, el PR de aprobación pasó `reversible_pieces` de candidato a la lista de experimentos que se pueden enviar. El criterio, las nulas y las familias del veredicto quedaron fijados en el código antes de predecir, y el resultado se publicará tal como salga.

Coste estimado del envío (fórmula de IBM, `estimated`): 10,60 s con 4096 shots (24 576 ejecuciones), con 522 s de cuota restante según IBM. El experimento no admite M3. La predicción vale para `ibm_marrakesh` y la calibración que tenía al predecir: si IBM publica otra antes del envío, el transpilador puede elegir otros qubits.

### Resultado en la QPU

La [ejecución 9](hardware-runs.md#ejecución-9-piezas-de-aritmética-reversible-en-ibm_marrakesh) (run [48921644496](https://github.com/clevervi/Umbral/actions/runs/48921644496)) envió `reversible_pieces` a `ibm_marrakesh` con 4096 shots y sin mitigación. IBM había publicado otra calibración a las 02:19:24, con los mismos T1, T2, errores de lectura y errores de `cz` en los ocho qubits, y el transpilador produjo el mismo QASM y el mismo layout que en la predicción.

| Circuito | P(exacta) predicha — `simulated` | Con reposo — `estimated` | P(exacta) medida [IC 99 %] — `hardware_measured` | Pérdida medida / predicha | Veredicto medido |
|---|---:|---:|---|---:|---|
| `mod_double_p3_x1` | 0,667 | 0,57 | 0,310 [0,292, 0,329] | 2,89 | **pass** |
| `mod_double_p3_x2` | 0,677 | 0,63 | 0,505 [0,485, 0,525] | 1,75 | **pass** |
| `add_n2_a1_b2` | 0,796 | 0,74 a 0,77 | 0,557 [0,537, 0,577] | 2,56 | **pass** |
| `add_n2_a3_b1` | 0,798 | 0,74 a 0,77 | 0,552 [0,532, 0,572] | 2,64 | **pass** |
| `add_n2_a2_b3` | 0,812 | 0,74 a 0,77 | 0,626 [0,606, 0,645] | 2,25 | **pass** |
| `mod_double_p3_zero_x0` | 0,672 | 0,57 | 0,296 [0,278, 0,315] | 3,06 | **pass** |

El veredicto del experimento es **pass**, como el predicho. La pérdida, −ln P(exacta), fue de 1,75 a 3,06 veces la predicha, algo por encima del intervalo de 1,2 a 2,7 de las ejecuciones anteriores y muy lejos de las 8,2 a 8,7 veces a partir de las cuales el veredicto habría fallado. El modelo da casi la misma P(exacta) a las tres entradas de la duplicación y el hardware no (0,310, 0,505 y 0,296). La regla agregada (1 − 0,0089)^cz, que daba 0,34 y 0,56, queda más cerca que el modelo de puertas, sin que eso identifique el error físico de una `cz`.

## Limitaciones

- Una predicción no es un resultado de hardware: sus cifras nunca se citan como medidas.
- El modelo no incluye decoherencia en reposo entre puertas (solo en los `delay` explícitos), diafonía, fugas ni la deriva entre calibraciones. El contraste con la ejecución 4 cuantifica su optimismo solo para 2 a 5 qubits de esta cadena y esta calibración.
- La corrección de `ghz8` extrapola ese contraste de 5 a 8 qubits: es una estimación, no una medida. La de `ghz_parity` lo extrapola además de poblaciones a coherencias. La de `qft_qpe` lo extrapola a otros qubits y a circuitos de hasta 35 CZ. La de `ecdlp_toy` lo extrapola a circuitos de 56 a 122 `cz` y a un criterio frente al azar. La de `reversible_pieces`, a circuitos deterministas de 65 y 120 `cz`. Las de `error_sources_idle` y `error_sources_gates` miden el modelo con `delay` térmico y con las condiciones de sus lotes; no sustituyen a la caracterización en hardware.
- La calibración que usa es la que IBM publicaba al predecir. La del momento de enviar puede ser otra.
- Las estimaciones de `qft_qpe`, `ecdlp_toy` y `reversible_pieces` con relajación en reposo son cálculos locales: no se guardan en el registro ni las reproduce un test.
