# CUDA-Q en CPU (`qpp-cpu`) frente a qsim y Aer (#36)

Issue: [#36](https://github.com/clevervi/Umbral/issues/36) (`M3`, `N37`). Clase de evidencia: `simulated`. Decisión: [UMBRAL-0017](../decisions/UMBRAL-0017-cuda-q-en-cpu.md).

Campaña de 11 jobs del 2026-12-26 en runners estándar `ubuntu-latest` (4 vCPU): [run #51977734344](https://github.com/clevervi/Umbral/actions/runs/51977734344), con CUDA-Q `0.17.0` (target `qpp-cpu`), `qsimcirq` `0.22.1` y `qiskit-aer` `0.18.4`. La instalación y las licencias (R02) están en [`TECHNOLOGY_MATRIX.md` §5.1](TECHNOLOGY_MATRIX.md#51-matriz-de-instalación-de-motores-12).

## Resumen

**Con el target `qpp-cpu`, CUDA-Q `0.17.0` es más lento que qsim y Aer en todos los casos medidos, y llega a menos qubits.** Con 20 qubits tarda entre 104 y 849 veces más. En 90 segundos resuelve entre 19 y 24 qubits; Aer y qsim, entre 26 y 30. En estos circuitos no aporta nada que UMBRAL no tenga ya, así que no se integra (ver [UMBRAL-0017](../decisions/UMBRAL-0017-cuda-q-en-cpu.md)). La campaña no mide los targets de GPU ni otras versiones de CUDA-Q.

## Qué se midió

Con [`scripts/cudaq_eval.py`](../../scripts/cudaq_eval.py) y el workflow [`cudaq-eval.yml`](../../.github/workflows/cudaq-eval.yml). Los circuitos son los de la campaña del techo de qubits ([#13](https://github.com/clevervi/Umbral/issues/13)): GHZ, QFT y capas aleatorias de profundidad 8 y de profundidad n. El script traduce la IR de UMBRAL a un kernel de CUDA-Q.

- **Validación.** Con 10 qubits, el vector de estado de CUDA-Q coincide con el del motor de referencia en los cuatro circuitos: el error máximo de amplitud es de 1e-16 (tolerancia: 1e-9).
- **Techo.** El mismo protocolo y vigilante que #13: el mayor número de qubits con 3 de 3 ejecuciones correctas, cada una en su propio proceso y con 90 segundos como máximo. Como el «método en sí» de #13, cada ejecución pide la amplitud de `|0…0⟩` y no las 2ⁿ probabilidades.
- **Comparación A/B.** Intercalada en el mismo proceso ([METHODOLOGY §3](../methodology/METHODOLOGY.md): 2 ejecuciones de calentamiento y 10 pares). CUDA-Q se compara por separado con qsim y con Aer. Cada brazo traduce el circuito, simula y devuelve las 2ⁿ probabilidades. Antes de medir, se comprueba que las probabilidades coinciden: diferencia máxima de 2e-17 con Aer (`complex128`) y de 1e-8 con qsim (`complex64`).

## Techo de qubits

Mayor número de qubits con 3 de 3 ejecuciones correctas en 90 segundos. Entre paréntesis, la causa del primer fallo.

| Circuito | CUDA-Q `qpp-cpu` | Aer, vector de estado `complex128` (#13) | qsim `complex64` (#13) |
|---|---|---|---|
| GHZ | 24 (tiempo; 56 s con 24) | 29 (memoria) | 30 (memoria) |
| QFT | 22 (tiempo; 88 s con 22) | 27 (tiempo) | 29 (tiempo) |
| Capas, profundidad 8 | 20 (tiempo; 46 s con 20) | 28 (tiempo) | 30 (memoria) |
| Capas, profundidad n | 19 (tiempo; 38 s con 19) | 26 (tiempo) | 29 (tiempo) |

El límite de CUDA-Q es siempre el tiempo, no la memoria: con 24 qubits su pico fue de 1006 MiB. Queda por debajo incluso del modo exacto de UMBRAL con Aer y qsim (25 qubits), que además construye un diccionario con las 2ⁿ probabilidades.

## Comparación A/B

Mediana de 10 ejecuciones por brazo. En las 12 comparaciones el veredicto es **regresión** de CUDA-Q (p = 0,002, salvo QFT de 12 qubits frente a Aer: p = 0,004). La columna «CUDA-Q» es su mediana en la comparación con Aer; en la comparación con qsim es parecida.

| Circuito | Qubits | Puertas | qsim | Aer | CUDA-Q | CUDA-Q / qsim | CUDA-Q / Aer |
|---|---:|---:|---:|---:|---:|---:|---:|
| QFT | 12 | 90 | 0,003 s | 0,055 s | 0,081 s | 25,5 | 1,5 |
| QFT | 16 | 152 | 0,013 s | 0,054 s | 0,879 s | 68,4 | 16,4 |
| QFT | 20 | 230 | 0,057 s | 0,228 s | 23,750 s | 417,5 | 104,4 |
| Capas, profundidad 8 | 12 | 236 | 0,013 s | 0,057 s | 0,166 s | 13,5 | 2,9 |
| Capas, profundidad 8 | 16 | 316 | 0,014 s | 0,052 s | 1,497 s | 107,5 | 28,6 |
| Capas, profundidad 8 | 20 | 396 | 0,054 s | 0,302 s | 45,969 s | 848,8 | 152,3 |

La diferencia crece con el tamaño: de 12 a 20 qubits, el tiempo de qsim y Aer se multiplica por entre 4 y 18, y el de CUDA-Q, por entre 276 y 293.

## Límites de la medición

- **Una sola versión y un solo target.** CUDA-Q `0.17.0` y `qpp-cpu`. No se evaluaron sus otros targets de CPU: `density-matrix-cpu` simula matrices de densidad y no compite con el vector de estado, y para Clifford UMBRAL ya usa Stim.
- **No se investiga la causa** de la lentitud de `qpp-cpu`. CUDA-Q usó los hilos de OpenMP por defecto (`OMP_NUM_THREADS` sin fijar, 4 vCPU).
- **Cada job tocó una CPU distinta** (AMD EPYC 7763, 9V45 y 9V74; Intel Xeon 8573C, 6973P-C y 6975P-C, según el job). En cada comparación A/B los brazos comparten job y CPU; los techos se comparan con los de #13, medidos en otros runners. Las diferencias son de uno o más órdenes de magnitud, mayores que la variación entre runners medida en [R07](runner-noise.md#6-campaña-r07-20-jobs).
- **Precisión.** CUDA-Q `qpp-cpu` y Aer usan `complex128`; qsim, `complex64`. Frente a Aer, con la misma precisión, la conclusión es la misma.
- **El brazo de CUDA-Q incluye construir el kernel.** Es la vía que usaría un adaptador. En las pruebas de techo, traducir costó entre 0,003 y 0,03 s, despreciable al lado de la simulación.
- En capas de profundidad n, con 20 qubits, una de las tres ejecuciones terminó en 88 s; las otras dos superaron los 90 s.

## Datos y reproducción

[`cudaq-cpu-campaign/results.json`](cudaq-cpu-campaign/results.json) guarda el resultado de cada job tal como lo publicó en su anotación `cudaq-eval`. Incluye las 10 mediciones de cada brazo, la CPU y las versiones. Para comprobar la integridad y repetir la campaña:

```bash
(cd docs/research/cudaq-cpu-campaign && sha256sum -c SHA256SUMS.txt)
```

La campaña se repite lanzando `cudaq-eval.yml` a mano desde Actions. En un PR que cambie el script o el workflow solo corre la validación contra el motor de referencia, para no repetir los 10 jobs de medición (techos de hasta 45 minutos y A/B) en cada push. Para evaluar otra versión de CUDA-Q, basta con cambiar `CUDAQ_VERSION` en el workflow.
