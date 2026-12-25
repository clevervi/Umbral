# Diseño: techo de qubits por método y motor (R03, #13)

Estado: **aprobado el 2026-12-25**, con las [precisiones del plan](../plans/2026-12-25-engine-limits.md#precisiones-a-la-spec). Issue: [#13](https://github.com/clevervi/Umbral/issues/13).

## Para qué

La selección automática de motor (`selection_rules.toml`) usa límites puestos a mano. Este trabajo mide hasta cuántos qubits llega cada combinación de método, motor y familia de circuito en `ubuntu-latest`, y qué falla justo después. Con esos datos se propondrán umbrales nuevos.

## Alcance

**Objetivos**
- Medir por separado el límite del **uso actual** de UMBRAL y el del **método**.
- Registrar el fallo observado al superar cada límite.
- Publicar curvas de tiempo y memoria, y una tabla de umbrales con su evidencia.

**Fuera de alcance**
- Cambiar los motores, sus estimaciones de memoria o las reglas de selección. El informe solo propone cambios.
- Declarar un motor ganador, medir GPU o ARM64, o incluir CUDA-Q (#36).

**Sería un fracaso**
- Tumbar el runner y perder los datos.
- Dar un tope del código como si fuera un límite del método.

## Lo que ya sabemos

Medidas locales del 2026-12-25 (una ejecución por caso, 20–25 qubits salvo la contracción, a 18). Son `hypothesis` hasta repetirlas en GitHub Actions. Memoria en bytes por cada uno de los 2ⁿ estados:

| Motor y salida | Circuito | Estimado por UMBRAL | Medido |
|---|---|---:|---:|
| Aer statevector, exacta | QFT | 32 | 180 |
| Aer statevector, 1024 shots | QFT | 32 | 32 |
| qsim, exacta | QFT | 24 | 188 |
| qsim, 1024 shots | QFT | 24 | 40 |
| Aer MPS, exacta | GHZ | 16 | 184 |
| Aer MPS, exacta | 8 capas | 16 | 243 |
| quimb, contracción, exacta | 8 capas | 32 | 238 |

- La salida exacta es un diccionario de Python con una entrada por estado no nulo. Cuando casi todos son no nulos, el diccionario domina la memoria.
- Aer MPS gasta mucho incluso con GHZ, que solo tiene dos estados no nulos: ese coste es de Aer al guardar las probabilidades.
- **Consecuencia:** a partir de unos 27 qubits, UMBRAL puede aceptar un circuito que no cabe y agotar la memoria. La herramienta tiene que vigilar el proceso; no puede fiarse de la estimación.
- Con salida mínima, Aer MPS y quimb resolvieron 100 qubits con 8 MiB y 69 MiB o menos, en un circuito de 4 capas.

## Enfoques

1. **Herramienta aparte (elegido por el responsable del proyecto el 2026-12-25).** No toca los motores ni el contrato. A cambio, UMBRAL no gana todavía la salida mínima.
2. **Ampliar los motores** con esa salida. La mejora sería reutilizable, pero cambia el contrato central antes de saber si compensa.
3. **Reutilizar `umbral bench`.** Descartado: solo cubre experimentos registrados y rechaza antes de ejecutar lo que cree que no cabe.

## Qué se mide

**Motores y métodos (9):** Aer statevector `complex64` y `complex128`, qsim, Aer MPS, quimb MPS, quimb contracción, Aer stabilizer, Stim y el motor de referencia.

**Salidas (3)**

| Salida | Qué mide | Cómo |
|---|---|---|
| `exact` | Uso actual, por defecto | `engine.run` sin shots |
| `shots` | Uso actual, muestreado | `engine.run` con 1024 shots |
| `native` | Límite del método | Biblioteca directa: amplitud de `0…0` (Aer statevector y MPS, qsim, quimb) o 100 muestras (Aer stabilizer, Stim) |

El motor de referencia no tiene `native`: su única salida es el vector completo. Son 26 combinaciones.

**Familias de circuito (4)**

| Familia | Por qué |
|---|---|
| GHZ | Entrelazamiento mínimo, pocas puertas |
| QFT sobre un estado base | Muchas puertas; el estado final no está entrelazado, así que es fácil para MPS |
| Capas aleatorias 1D, profundidad 8 | Entrelazamiento limitado |
| Capas aleatorias 1D, profundidad `n` | Caso difícil para MPS y contracción |

En los métodos stabilizer, la QFT consta como `no aplica` y las capas usan puertas Clifford. El generador de capas es propio de la herramienta porque el actual admite como máximo 20 qubits.

## Cómo se busca el límite

1. Sube `n` con una ejecución por tamaño. `exact`, `shots` y los vectores de estado: 16, 20, 22, 24 y después de uno en uno. El resto de `native`: duplica desde 16 hasta 4096 y luego acota por bisección hasta un margen del 10 %.
2. En el primer fallo, ejecuta 3 veces el último tamaño correcto y 3 veces el que falla, en total.
3. El **umbral** es el mayor `n` con 3 de 3 correctas. Si el candidato falla alguna, baja al siguiente tamaño y repite.
4. Si nunca falla, se publica «sin límite hasta 4096», no un umbral.

**Causas de fallo**

| Causa | Significado |
|---|---|
| `code_cap` | UMBRAL lo rechaza por un tope fijo de qubits |
| `estimate` | UMBRAL lo rechaza por su estimación de memoria |
| `memory` | El vigilante lo corta, o la biblioteca informa de falta de memoria |
| `timeout` | Supera 90 segundos |
| `engine_error` | Otro error, con su mensaje |

`code_cap` y `estimate` son límites de UMBRAL. El informe los marca como tales y nunca los presenta como límites del método.

## Seguridad del runner

- Cada ejecución va en un subproceso nuevo, así el pico de memoria es suyo.
- El proceso padre consulta cada 50 ms la memoria del hijo y la disponible en la máquina, y mata el grupo de procesos si queda menos de 1 GiB.
- El hijo lleva `oom_score_adj = 1000`: si el vigilante llega tarde, el sistema mata al hijo y no al runner. También se anota como `memory`.
- No se usa `ulimit -v`: limita direcciones reservadas, no memoria usada, y puede provocar fallos falsos en bibliotecas con varios hilos.
- El resultado se guarda tras cada ejecución, para conservar lo medido si el job muere.

## Corrección

En el tamaño más pequeño de cada combinación y familia, el resultado se compara con el motor de referencia:
- `exact` y amplitudes: error máximo de `1e-9` en `complex128` y `1e-6` en `complex64`.
- `shots` y muestras: prueba chi-cuadrado ya existente, con `p > 1e-3`.

Si no coincide, esa combinación se marca como inválida y no publica umbral.

## Piezas

| Pieza | Función |
|---|---|
| `src/umbral/benchmarking/limits.py` | Familias, búsqueda, vigilante, clasificación de fallos y agregación |
| `scripts/engine_limits.py` | `probe` (un subproceso), `sweep` (un job) y `analyze` (informe) |
| `.github/workflows/engine-limits.yml` | Solo manual, `contents: read`, modos `smoke` y `campaign` |
| `docs/research/engine-limits.md` | Informe, con los datos originales y sus SHA-256 |

- `campaign` lanza 26 jobs, uno por motor-método y salida. En el peor caso, 12 minutos por familia y 48 por job; límite de 60.
- `smoke` recorre todas las combinaciones en un job, con 12 qubits como máximo.
- Cada registro incluye `n`, puertas, profundidad, tiempo, memoria pico, causa, versiones, modelo de CPU, memoria total, commit y run.

## Pruebas

- La búsqueda, con un ejecutor simulado: límite normal, sin límite, fallo intermitente y fallo en el primer tamaño.
- El vigilante, con un hijo que reserva memoria ante un umbral bajo, otro que no termina y otro que falla.
- La clasificación de cada causa y la agregación con jobs ausentes.
- Corrección de cada combinación con pocos qubits; se omite si falta el extra.
- El modo `smoke`, antes de cualquier campaña.

## Entregas

1. PR con la herramienta, las pruebas y el workflow.
2. `smoke` en `main`.
3. Campaña, **solo con aprobación expresa**.
4. PR con el informe, los datos y la propuesta de umbrales.

## Límites conocidos

- La campaña cubre una sola ventana temporal, y cada job puede recibir una CPU distinta. Los umbrales por `timeout` dependen de la CPU; los de memoria, mucho menos.
- La memoria total varía entre runners (15,33 y 15,61 GiB observados).
- El límite de 90 segundos es una elección: con más tiempo, algunos umbrales subirían.

## Decisiones propias, por confirmar

- 90 segundos por ejecución en lugar de 2 minutos, para que cada job quepa en 60 minutos.
- 26 jobs en lugar de unos 9, por separar las tres salidas.
- Dos profundidades en los circuitos por capas.
- Tope de 4096 qubits.

## A criterio de quien implemente

Formato exacto de los registros, reutilización de los convertidores de circuitos de los motores y estilo de las gráficas.

## Cambios durante la implementación

- **Tolerancia de quimb MPS: `1e-6`.** UMBRAL lo configura con `cutoff = 1e-12`, que en amplitud equivale a un error de hasta `1e-6`. Con `cutoff = 0` coincide con la referencia hasta `1e-16`.
- **`native` de Aer sin `transpile`.** Qiskit rechaza más de 63 qubits en MPS y calcula el tope del vector de estado sin mirar la precisión: son límites suyos, no del método.
- **Fase `translate`.** En `native`, la conversión al formato de la biblioteca se mide aparte. Un fallo ahí no se atribuye al método.
- **Stim con shots se busca como los métodos escalables**, con margen del 10 %: su memoria no crece como 2ⁿ.
- **Huecos entre 16, 20, 22 y 24 qubits:** se rellenan, para que el umbral sea exacto.
