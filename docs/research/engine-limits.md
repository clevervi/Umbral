# Techo de qubits por método y motor (R03, #13)

Issue: [#13](https://github.com/clevervi/Umbral/issues/13) (`M0`, `R03`). Clase de evidencia: `simulated`.

Campaña de 26 jobs del 2026-12-25 en runners estándar `ubuntu-latest` (4 vCPU, 15,3–15,6 GiB de memoria): [run #51825216979](https://github.com/clevervi/Umbral/actions/runs/51825216979), `main` en `5eaacd13f51442cd10220323dd62cb50bb37cf83`. El protocolo está en el [diseño](../superpowers/specs/2026-12-25-engine-limits-design.md).

## Qué se midió

Cada job busca el mayor número de qubits con 3 de 3 ejecuciones correctas, cada una en su propio proceso y con 90 segundos como máximo. Se mide de tres formas:

- **UMBRAL, exacto:** el motor devuelve las 2ⁿ probabilidades, a través de UMBRAL.
- **UMBRAL, con muestreo:** el motor devuelve muestras, a través de UMBRAL.
- **Método en sí:** la biblioteca se usa directamente, sin las 2ⁿ probabilidades.

Los circuitos son GHZ, QFT y capas aleatorias de profundidad 8 y de profundidad n. Los métodos de estabilizadores no admiten QFT.

## Resultados

Rango entre los circuitos medidos. La [tabla completa](engine-limits-campaign/report.md), con la causa de cada límite, está en el informe.

| Método | UMBRAL, exacto | UMBRAL, con muestreo | Método en sí |
|---|---|---|---|
| Vector de estado (Aer) | 25–28 | 26–28 | 26–29 |
| Vector de estado (qsim) | 25–28 | 28 | 29–30 |
| MPS (Aer) | 23–26 | 23–26 | 22 a más de 4096 |
| MPS (quimb) | 24 (tope del código) | 24 (tope del código) | 26 a más de 4096 |
| Contracción (quimb) | 24 (tope del código) | 24 (tope del código) | 40 a más de 4096 |
| Estabilizadores (Aer) | 24–29 | 25–28 | 1408–3840 |
| Estabilizadores (Stim) | 20 (tope del código) | 1216 a más de 4096 | 1280 a más de 4096 |
| Referencia (NumPy) | 23–24 | 23–24 | no aplica |

- **Las 2ⁿ probabilidades fijan el límite de UMBRAL en modo exacto.** MPS, contracción y estabilizadores superan los mil qubits en algún circuito, pero ninguno pasa de 29 cuando hay que devolverlas.
- **MPS depende del entrelazamiento.** Con profundidad 8 llega a 4096 qubits; con profundidad n se queda en 22 (Aer) y 26 (quimb), como el vector de estado o menos.
- **En modo exacto el límite suele ser el tiempo.** Con QFT y capas, el vector de estado resuelve 25 qubits y agota los 90 segundos con 26. Un plazo mayor lo subiría hasta que faltara memoria.

### Memoria en modo exacto

UMBRAL estima menos memoria de la que usa. Pico medido con QFT de 25 qubits, por estado (2ⁿ):

| Motor | Medido | Estimado por UMBRAL |
|---|---:|---:|
| Aer, vector de estado `complex128` | 199 bytes | 32 bytes |
| qsim, vector de estado `complex64` | 210 bytes | 24 bytes |

La diferencia no aparece con GHZ, que solo tiene dos resultados con probabilidad distinta de cero. A 199 bytes por estado, 27 qubits necesitarían unos 25 GiB: ese circuito no cabe en el runner aunque la estimación lo acepte.

**Corregido en [#204](https://github.com/clevervi/Umbral/issues/204).** [`umbral.engines.memory`](../../src/umbral/engines/memory.py) estima con lo medido aquí, por motor, método y modo: los bytes por estado son el máximo de `(pico - base del job) / 2ⁿ` desde 22 qubits (20 en Stim exacto), y se suma el import de la biblioteca del motor. La base del job es el intérprete con la biblioteca ya importada. El intérprete (63 MiB, la base del motor de referencia) ya está ocupado cuando se estima. El import no: los adaptadores cargan la biblioteca al ejecutar, y cuesta 83 MiB en Aer, 146 en qsim, 136 en quimb y menos de 1 en Stim. Con QFT de 25 qubits quedan 198 bytes por estado en Aer y 206 en qsim, frente a 195 y 203 medidos sin la base.

## Umbrales propuestos

Menor umbral entre los circuitos medidos, a través de UMBRAL. [#204](https://github.com/clevervi/Umbral/issues/204) los aplica en `selection_rules.toml`; la columna «Regla actual» es la de antes de ese cambio.

| Combinación | Exacto | Con muestreo | Regla actual |
|---|---:|---:|---:|
| Aer, vector de estado `complex128` | 25 | 26 | 28 |
| qsim, vector de estado `complex64` | 25 | 28 | 28 |
| Aer, MPS | 23 | 23 | sin máximo |
| quimb, MPS | 24 | 24 | sin máximo |
| quimb, contracción | 24 | 24 | sin máximo |
| Aer, estabilizadores | 24 | 25 | 30 |
| Stim, estabilizadores | 20 | 1216 | 20 exacto; sin máximo con muestreo |
| Referencia NumPy, vector de estado `complex128` | 23 | 23 | 20 en la regla de circuitos pequeños; sin máximo en el respaldo |

Antes de [#204](https://github.com/clevervi/Umbral/issues/204), las reglas tenían además respaldos sin máximo para el vector de estado. Ahora todas tienen máximo y, por encima, la selección no propone motor. Los valores de quimb y el exacto de Stim son topes del código de UMBRAL: el método en sí llega más lejos.

Estos techos son de **tiempo** (90 segundos en un runner estándar), no de memoria. Por eso `selection_rules.toml` los guarda en una clave aparte, `time_max_qubits`, y deja `max_qubits` para el dominio de cada regla y los topes del código. En una máquina más rápida o sin límite de tiempo, `SelectionConstraints(apply_time_ceilings=False)` o `umbral run --engine auto --no-time-ceilings` los ignoran. Lo único que sigue limitando entonces es el presupuesto de memoria y el tope duro de cada motor (24 qubits en la referencia NumPy).

## Límites de la medición

- Una sola ventana temporal. Cada job recibió la CPU que le tocó, y los umbrales por tiempo dependen de ella.
- Los umbrales de cientos o miles de qubits tienen un margen del 10 %. «Más de 4096» significa que no se probó más allá.
- En tres casos, el primer número de qubits rechazado llegó a funcionar en alguna de sus 3 ejecuciones: Aer MPS con QFT (2048), referencia con profundidad 8 (24) y contracción con profundidad n (44).
- En Stim, uso directo y profundidad n, el tiempo se agotó al traducir el circuito en Python, no al simularlo: Stim podría llegar más lejos.
- El job de Aer con estabilizadores y muestreo se repitió (segundo intento del mismo run). En el primero, la prueba siguiente a un corte por memoria empezó antes de que el sistema la recuperara y se cortó sin ejecutarse: faltaron dos circuitos. El límite que ambos intentos midieron, GHZ, coincide (28). El primero se conserva en [`first-attempt/`](engine-limits-campaign/first-attempt/) y la herramienta espera ahora a recuperar la memoria.

## Datos y reproducción

[`engine-limits-campaign/`](engine-limits-campaign/) guarda los registros originales de los 26 jobs (`jobs/`), el primer intento del job repetido (`first-attempt/`), el [informe](engine-limits-campaign/report.md), el análisis, las curvas y `SHA256SUMS.txt`. Para comprobarlos y rehacer el informe:

```bash
(cd docs/research/engine-limits-campaign && sha256sum -c SHA256SUMS.txt)
uv run --locked python scripts/engine_limits.py analyze docs/research/engine-limits-campaign/jobs --out-dir out/engine-limits
```
