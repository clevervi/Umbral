# QFT inversa y estimación de fase en QPU (`qft_qpe.v1`)

Issue: [#89](https://github.com/clevervi/Umbral/issues/89) (Q08), M10. Estado: **medido en QPU**. El experimento está implementado y verificado en simulación con el motor de referencia, Qiskit Aer y qsim. Entró como candidato y se aprobó con su predicción con ruido en `ibm_marrakesh` (run [48723892632](https://github.com/clevervi/Umbral/actions/runs/48723892632), `simulated`), como se hizo con `ghz_parity` ([METHODOLOGY §2](../methodology/METHODOLOGY.md#2-clasificación-de-la-evidencia), [predicciones con ruido](noise-predictions.md#qft_qpe-qft-inversa-y-estimación-de-fase)). La [ejecución 7](hardware-runs.md#ejecución-7-qft-inversa-y-estimación-de-fase-en-ibm_marrakesh) (run [48727997367](https://github.com/clevervi/Umbral/actions/runs/48727997367), `hardware_measured`) dio **pass** en los 24 circuitos con las cuentas en bruto: P(estimación correcta) = 0,979, 0,910 y 0,797 en la QFT inversa de 2, 3 y 4 qubits y 0,896, 0,783 y 0,707 en la QPE con 2, 3 y 4 qubits de conteo. El límite práctico medido en esos qubits es de unas 80 `cz`.

Código: [`umbral.research.phase_estimation`](../../src/umbral/research/phase_estimation.py) (circuitos y teoría), [`umbral.hardware.validation`](../../src/umbral/hardware/validation.py) (criterio) y [`umbral.hardware.experiments`](../../src/umbral/hardware/experiments.py) (lote `qft_qpe`).

## Pregunta

¿Cuánto se degradan en un procesador concreto la QFT inversa y la estimación de fase (QPE) cuando crecen los qubits y las puertas de dos qubits? ¿Hasta qué profundidad siguen dando la fase correcta? Es el paso 3 de la progresión de [SCIENTIFIC_BACKGROUND](SCIENTIFIC_BACKGROUND.md). La [búsqueda de orden de Shor](shor-order-finding.md) completa necesita miles de puertas de dos qubits y no cabe en el hardware actual, así que su núcleo se mide por separado.

## Circuitos

Las dos familias siguen la convención de `shor_order.v1`. El qubit j del registro de conteo acaba con la fase 2πφ·2^j. Tras la QFT inversa (sin intercambios), guarda el bit t−1−j de la estimación y, así que la cadena medida se lee directamente como y en binario (bit clásico j = qubit j).

- **QFT inversa** de n qubits sobre el estado de Fourier de un entero x. Se aplica H y una fase 2π·x·2^j/2^n a cada qubit j, que da un estado producto sin puertas de dos qubits, y después la QFT inversa, que lo devuelve a |x⟩. Es una QPE con un retroceso de fase perfecto: mide solo la QFT inversa y la lectura. Sus n(n−1)/2 puertas `cp` no dependen de x.
- **QPE** de U = p(2πφ) sobre su autoestado |1⟩, con t qubits de conteo y un objetivo (el qubit t, que no se mide). Se aplica H al conteo y X al objetivo, U^(2^j) controlado por el qubit j y la QFT inversa del conteo. Elevar una fase a una potencia no necesita exponenciación modular, así que U^(2^j) es `cp(2πφ·2^j)`. La exponenciación modular es lo que mide `shor_order.v1`. Frente a la familia anterior, la QPE añade t puertas controladas y el retroceso de fase real a través del objetivo.

Los ángulos se calculan con fracciones exactas y se reducen a (−π, π]. Se omiten las rotaciones de ángulo nulo, que son la identidad para cualquier entrada. Las fases exactas del lote tienen numerador impar, así que ninguna de las t puertas controladas de cada QPE es la identidad (lo comprueba un test).

## Lote de QPU

Son 24 circuitos en un solo job, con el layout inicial compartido del más ancho (5 qubits). El tope es la etapa aprobada de 5 qubits.

| Familia | Circuitos | Qubits | Entradas o fases | P(estimación correcta) ideal |
|---|---:|---:|---|---|
| `qft_n2` | 4 | 2 | x = 0, 1, 2, 3 | 1 |
| `qft_n3` | 4 | 3 | x = 0, 2, 5, 7 | 1 |
| `qft_n4` | 4 | 4 | x = 0, 5, 10, 15 | 1 |
| `qpe_t2` | 4 | 3 | φ = 1/4, 3/4, 1/3, 2/3 | 1, 1, 0,887, 0,887 |
| `qpe_t3` | 4 | 4 | φ = 3/8, 5/8, 1/3, 2/3 | 1, 1, 0,863, 0,863 |
| `qpe_t4` | 4 | 5 | φ = 7/16, 9/16, 1/3, 2/3 | 1, 1, 0,857, 0,857 |

Las entradas de la QFT con n = 3 y 4 son 0…0, 1…1 y las dos alternas: pares complementarios que equilibran la asimetría de la lectura. Las fases exactas de la QPE son 1/2 ± 1/2^t, y 1/3 y 2/3 no son exactas con ningún t.

## Teoría y criterio

Con Q = 2^t y δ = φ − y/Q, P(y) = sin²(πQδ)/(Q²·sin²(πδ)), y P(y) = 1 cuando φ = y/Q es exacta (Cleve, Ekert, Macchiavello y Mosca, *Proc. R. Soc. Lond. A* 454, 339, 1998; Nielsen y Chuang, §5.2). Una estimación es **correcta** si está a distancia circular menor que 1/Q de φ. Con φ exacta solo cuenta y = Qφ; si no, cuentan las dos estimaciones más cercanas, que suman al menos 8/π² ≈ 0,81 (un test lo comprueba con Hypothesis). La referencia de cada circuito sale del motor de referencia y coincide con la forma cerrada a 1e-9.

- **Por circuito**: P(estimación correcta) con intervalo de Wilson al 95 %. Es `pass` si el límite inferior supera 0,5, `fail` si el superior no llega a 0,5 e `inconclusive` en otro caso. Es el mismo umbral que el veredicto GHZ. Las métricas incluyen la probabilidad ideal, la **retención** P/P_ideal, la línea base uniforme (|correctas|/2^t), la moda, la distancia de variación total y la fidelidad de Hellinger frente a la distribución ideal completa.
- **Experimento** (`analysis`): P(estimación correcta) con los disparos de todos los circuitos de cada familia, con su intervalo de Wilson, la probabilidad ideal media y la retención. El experimento pasa si pasan todos los circuitos, falla si alguno falla y es `inconclusive` en otro caso.

Las cifras medidas (`hardware_measured`) y la referencia ideal (`simulated`) van siempre en columnas separadas del informe ([METHODOLOGY §2](../methodology/METHODOLOGY.md#2-clasificación-de-la-evidencia)).

## Sin mitigación

El issue excluye la mitigación de errores en esta fase: se mide la degradación en bruto. El experimento declara `readout_mitigation=False`, y `check-request`, `prepare` y `submit` rechazan `--mitigation m3` con código 4 antes de tocar la red.

## Recursos y coste (`estimated`)

Con el Marrakesh falso de `qiskit-ibm-runtime` 0.52.1 (calibración de 2025-02-26, no la actual) y la transpilación de `submit` (nivel 1, layout compartido), los circuitos tienen 5, 12 y 24 CZ en la QFT inversa de 2, 3 y 4 qubits, y 15, 24 y 35 CZ en la QPE con 2, 3 y 4 qubits de conteo. Allí la QFT de 2 qubits paga un SWAP, porque sus qubits son los dos primeros del layout de la QPE más ancha y no son vecinos. Con el modelo de ruido de `predict`, la estimación es correcta en el 98 % de los disparos para `qft_n2` y en el 80 % para la QPE de 1/3 con t = 4. Todos los circuitos pasan.

Con la calibración de `ibm_marrakesh` del 2026-12-11 04:09:54, la [predicción publicada](noise-predictions.md#qft_qpe-qft-inversa-y-estimación-de-fase) da las mismas CZ y una P(estimación correcta) de 0,970, 0,946 y 0,861 en la QFT inversa de 2, 3 y 4 qubits, y de 0,899, 0,821 y 0,812 en la QPE con 2, 3 y 4 qubits de conteo (`simulated`). Todos los circuitos pasan.

Los 24 circuitos con 1024 shots son 24 576 ejecuciones: la fórmula de IBM ([`umbral.hardware.cost`](../../src/umbral/hardware/cost.py)) da 10,60 s. Con 2048 shots son 49 152 ejecuciones y 19,20 s. Con 4096 shots se superaría el tope de 65 536 ejecuciones por job, y se rechaza. Las tres [ejecuciones publicadas](hardware-runs.md) de más de 10 s estimados facturaron entre el 77 y el 79 % de la estimación.

## Límite práctico de profundidad

Se ajusta la retención P/P_ideal frente al número de CZ transpiladas, P = P₀·(1 − ε)^m, y la profundidad a la que P(estimación correcta) cae a 0,5 es m½ = ln(0,5/P₀)/ln(1 − ε). Todas las cifras son `estimated`:

| Fuente | ε por CZ | m½ |
|---|---:|---:|
| Marrakesh falso (calibración de 2025) | 0,27 % | ≈ 260 CZ |
| Predicción con la calibración del día | 0,42 % | ≈ 160 CZ |
| Solo los errores de CZ publicados en el job (media de 0,21 %) | 0,21 % | ≈ 330 CZ |
| **Medida en la ejecución 7** | **0,89 % ± 0,12 %** | **≈ 81 CZ** |

La pérdida medida por CZ es cuatro veces el error de CZ publicado, porque en este lote cada CZ de más llega con más bits leídos, más puertas de un qubit, más tiempo en reposo y más SWAP. El análisis completo, con el contraste con la calibración y el diagnóstico por qubit, está en la [ejecución 7](hardware-runs.md#límite-práctico-de-profundidad). La búsqueda de orden de N = 15 necesita más de 4700 CZ ([búsqueda de orden](shor-order-finding.md#lo-que-supone-para-la-qpu-estimated)): con la pérdida medida no daría ninguna señal.

## Cómo se ejecuta

1. Hecho: `qpu.yml` con `action = predict`, `experiment = qft_qpe` y `shots = 2048` (run [48723892632](https://github.com/clevervi/Umbral/actions/runs/48723892632)). No envía ningún job ni gasta cuota.
2. Hecho: el [PR 123](https://github.com/clevervi/Umbral/pull/123) publicó la predicción en [predicciones con ruido](noise-predictions.md) y pasó `qft_qpe` a la lista de experimentos que se pueden enviar.
3. Hecho: `qpu.yml` con `action = submit`, `experiment = qft_qpe`, `shots = 2048` y `mitigation = none` (run [48727997367](https://github.com/clevervi/Umbral/actions/runs/48727997367), 15 s facturados).
4. Hecho: el PR que publica el registro en [ejecuciones en QPU](hardware-runs.md#ejecución-7-qft-inversa-y-estimación-de-fase-en-ibm_marrakesh), con la comparación con la predicción y el límite de profundidad, cierra #89.

## Limitaciones

- Todos los circuitos comparten job, calibración y layout: sus resultados no son independientes, y los pequeños pagan el enrutado del layout de la QPE más ancha.
- U es una fase de un qubit, no una multiplicación modular: la QPE mide el retroceso de fase y la QFT inversa, no la aritmética de Shor.
- La QFT con x = 0 y las estimaciones con más ceros se benefician de la relajación hacia |0⟩; los pares complementarios lo compensan en el promedio de la familia, no circuito a circuito.
- Transpilación de nivel 1, sin desacoplamiento dinámico ni twirling ([#99](https://github.com/clevervi/Umbral/issues/99), [#100](https://github.com/clevervi/Umbral/issues/100)).
- Las primeras cifras de recursos y de predicción de esta página salen de un backend falso con una calibración antigua: orientaron el diseño. La predicción con la calibración del día está en [predicciones con ruido](noise-predictions.md#qft_qpe-qft-inversa-y-estimación-de-fase), y ninguna sustituye a la medida.
