# Diseño: estimación de memoria según lo medido (#204)

Estado: **pendiente de aprobación**. Issue: [#204](https://github.com/clevervi/Umbral/issues/204).

## Para qué

Antes de elegir o ejecutar un motor, UMBRAL estima su memoria y lo rechaza si no cabe en el 80 % de la disponible. La [campaña de #13](../../research/engine-limits.md) mostró que en modo exacto (`shots=None`) la estimación se queda unas 6 veces corta. Por eso acepta circuitos que agotan la memoria o el tiempo del runner.

## Causa

En modo exacto se construye un diccionario con una cadena de bits por resultado, y `EngineOutput` lo copia al validarlo. Medido de forma aislada con 22–24 qubits, ese paso ocupa entre 173 y 189 bytes por resultado. Ninguna estimación lo cuenta.

Además, la de MPS en Aer olvida el propio método: con muestreo estima 16 bytes por estado y se midieron hasta 226.

## Enfoques

- **A. Corregir solo la memoria. Elegido.** Los límites salen de la memoria de cada máquina y también protegen a quien elige el motor a mano. No garantiza los 90 segundos.
- **B. Corregir la memoria y fijar máximos en las reglas.** Garantiza los 90 segundos en el runner, pero impone ese límite a cualquier máquina y a circuitos que llegan más lejos.
- **C. Fijar solo los máximos.** Descartado: las reglas de respaldo los anularían y la estimación seguiría mal.

## Qué cambia

La estimación pasa a ser, para `n` qubits:

- **Con muestreo:** `base × 2ⁿ`.
- **Exacto:** `base × 2ⁿ + 176 × 2^m` (salvo donde se indica), donde `m` es el ancho de la salida: los bits clásicos si hay medidas, los qubits si no. No puede haber más de `2ⁿ` resultados, así que se usa el menor de `m` y `n`.

| Motor y método | Base (bytes por estado) | Hoy | Máximo medido con muestreo |
|---|---:|---:|---:|
| Aer, vector de estado | 32 | 32 (`complex128`), 24 (`complex64`) | 32 |
| Aer, estabilizadores | 32 | 16 | 32 |
| Aer, MPS | 304 (también en exacto) | 16 | 226 |
| qsim | 40 | 24 | 40 |
| Referencia | 52 | 40 | 50 |
| quimb, MPS | 112 | 32 | 98 |
| quimb, contracción | 304 (también en exacto) | 32 | 298 |
| Stim, exacto | 48 | 16 | no aplica |

Los valores medidos descuentan la memoria del proceso al empezar (el pico con 16 qubits), que no crece con el circuito.

**Decisiones**
- La base es la misma en `complex64` y `complex128`. En Aer se midió igual; en referencia y quimb solo se midió `complex128`, y la salida se convierte a esa precisión en ambos casos.
- En Aer MPS y en contracción el pico está en la simulación, no en la salida: en modo exacto se midieron como máximo 299 y 296 bytes. Se usa 304 en los dos modos, sin sumar los 176, que rechazarían 25 qubits exactos en Aer MPS, un tamaño que funcionó.
- quimb MPS con `max_bond` usa la misma base: es un máximo, y truncar solo reduce la memoria.
- Stim con muestreo no cambia: no construye los `2ⁿ` estados.
- `selection_rules.toml` no cambia. Tampoco los topes del código (24 qubits en quimb y referencia, 20 en Stim exacto).

## Qué se verá

Selección simulada en un runner con 14,2 GiB disponibles:

| Modo y circuito | Hoy acepta hasta | Después | Medido en la campaña |
|---|---:|---:|---:|
| Exacto, QFT y capas | 29 | 25 | 25 |
| Con muestreo, QFT y profundidad 8 | 29 | 28 | 28 |
| Con muestreo, profundidad n | 29 | 28 | 26 (por los 90 segundos) |
| Exacto, GHZ | 29 | 25 | 29 |

Por encima de esos valores, el error dice cuánta memoria hace falta y cuánta hay.

## Límites aceptados

- **Se rechazan circuitos que sí caben** cuando tienen pocos resultados, como un GHZ exacto de 26 a 29 qubits: no se sabe cuántos saldrán antes de ejecutar. Se pueden forzar desde Python con `memory_limit_bytes`, o usar muestreo.
- Con muestreo y profundidad n se siguen aceptando 27 y 28 qubits, que tardan más de 90 segundos en el runner.
- La memoria de la contracción depende del circuito. La base cubre lo medido, hasta 24 qubits.

## Fuera de alcance

- Reducir la memoria del modo exacto cambiando cómo se devuelven los resultados.
- Estimar el tiempo de ejecución.
- Volver a lanzar la campaña.

## Comprobaciones

- Para cada registro correcto de la campaña con 20 qubits o más, a través de UMBRAL, la estimación no queda por debajo del pico medido menos el del mismo circuito con 16 qubits. Se admite un 1 % de diferencia.
- La selección con 14,2 GiB acepta y rechaza lo que dice la tabla, en el límite y justo por encima, en ambos modos.
- Un circuito que solo mide algunos qubits cuenta solo esos resultados.
- Pasan las pruebas existentes. Las que usaban las cifras anteriores se actualizan, sin relajar lo que comprueban.
- Se actualizan `CHANGELOG.md`, `ARCHITECTURE.md` y `engine-limits.md`. En este último, los umbrales propuestos quedan resueltos con el motivo de no fijarlos en las reglas.
