# Predicciones con ruido

Issue: [#102](https://github.com/clevervi/Umbral/issues/102) (Q18), M10. Estado: **2 predicciones publicadas** (2026-12-10). La de `ghz8` aprobó la etapa de 8 qubits, y la [ejecución 5](hardware-runs.md#ejecución-5-ghz-de-8-qubits-con-m3-en-ibm_marrakesh) la midió después en la QPU.

Una predicción con ruido (`umbral qpu predict`, `action = predict` en [`qpu.yml`](../../.github/workflows/qpu.yml)) pasa la misma barrera económica que un envío, compila el experimento como lo haría `submit`, lee la calibración que el backend publica en ese momento y simula el circuito transpilado con Qiskit Aer (matriz densidad). No envía ningún job ni gasta cuota. Todo lo que produce es clase `simulated` ([METHODOLOGY §2](../methodology/METHODOLOGY.md#2-clasificación-de-la-evidencia)): sirve para decidir si un experimento dará señal antes de gastar cuota, nunca como resultado de hardware. Cómo lanzarla: [activación de QPU](../operations/qpu-activation.md#predecir-con-ruido-antes-de-enviar).

Cada etapa de qubits por encima de 5 (`QUBIT_STAGES` en [`umbral.hardware.limits`](../../src/umbral/hardware/limits.py)) se aprueba en su propio PR con la predicción del experimento que la usa. El registro `noise_prediction` se guarda en [`noise-predictions/`](noise-predictions/) porque los artefactos de Actions caducan a los 30 días.

[`tests/hardware/test_published_predictions.py`](../../tests/hardware/test_published_predictions.py) comprueba en CI que cada registro publicado es válido y canónico, que no contiene el CRN de la instancia, que es `simulated` sobre un backend físico del plan Open, que la referencia ideal, las cuentas esperadas y el veredicto de cada circuito se recalculan igual, que este documento lo cita y que cada etapa aprobada por encima de 5, y cada experimento que la usa, tiene una predicción publicada en la que pasan todos sus circuitos. En el job de hardware del CI, que instala Aer, también reproduce cada distribución predicha desde la calibración y el QASM transpilado guardados.

## Registro de predicciones

| Fecha (UTC) | Run | Experimento | Backend y calibración | Etapa | Shots | P(ideal) predicha [IC 95 %] | Evidencia | Registro |
|---|---|---|---|---|---:|---|---|---|
| 2026-12-10 21:13 | [48648764998](https://github.com/clevervi/Umbral/actions/runs/48648764998) | `ghz8` (`ghz.v1`, n = 8) | `ibm_marrakesh`, calibración del 2026-12-10 18:20:11 | 8 (candidato al predecir) | 4096 | 0,874 [0,863, 0,884] | `simulated` | [JSON](noise-predictions/noise-prediction-01a261ce-4956-7187-9e2a-772751945fe6.json) |
| 2026-12-10 21:15 | [48648883698](https://github.com/clevervi/Umbral/actions/runs/48648883698) | `ghz_sizes` (`ghz.v1`, n = 2, 3 y 5) | `ibm_marrakesh`, calibración del 2026-12-10 18:20:11 | 5 (aprobada) | 4096 por circuito | 0,967 / 0,960 / 0,916 | `simulated` | [JSON](noise-predictions/noise-prediction-01a261cf-a95d-72c2-bfab-afa3c2f56ab8.json) |

Las dos salen de main en `d5305e2`, con `run_id` `01a261ce-4956-7187-9e2a-772751945fe6` y `01a261cf-a95d-72c2-bfab-afa3c2f56ab8`. Usan los qubits físicos 0 a 7 y 0 a 4 de `ibm_marrakesh` (Heron r2), con nivel de optimización 1 y sin twirling ni desacoplamiento dinámico. El modelo incluye relajación térmica, un canal despolarizante que completa el error publicado de cada puerta y la matriz de lectura asimétrica de cada qubit. IBM informaba de 576 s de cuota restante al predecir; una predicción no la consume.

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

## Limitaciones

- Una predicción no es un resultado de hardware: sus cifras nunca se citan como medidas.
- El modelo no incluye decoherencia en reposo entre puertas, diafonía, fugas ni la deriva entre calibraciones. El contraste con la ejecución 4 cuantifica su optimismo solo para 2 a 5 qubits de esta cadena y esta calibración.
- La corrección de `ghz8` extrapola ese contraste de 5 a 8 qubits: es una estimación, no una medida.
- La calibración que usa es la que IBM publicaba al predecir. La del momento de enviar puede ser otra.
