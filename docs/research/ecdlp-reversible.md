# Shor-ECDLP extremo a extremo con suma reversible exacta

Issues: [#223](https://github.com/clevervi/Umbral/issues/223), [#226](https://github.com/clevervi/Umbral/issues/226), R2. Estado: **circuito completo construido y validado por simulación exacta en curvas sintéticas pequeñas**; sin QPU, sin `secp256k1` real y sin estimación física.

El módulo [`umbral.research.ecdlp_reversible`](../../src/umbral/research/ecdlp_reversible.py) conecta por primera vez las piezas del programa:

```
ECDLP sintético → suma de puntos reversible exacta → multiplicación escalar controlada
→ QFT inversa → medidas → postprocesado verificado
```

No es una tabla de la curva ni una estimación: el circuito llama a `point_add_complete` para cada suma controlada y se simula el circuito real, puerta a puerta, sobre su soporte disperso.

## Circuito

Registros (índices de qubit):

- `exponent_a`: `t` qubits, bits de `a` (controlan `2^j·G`).
- `exponent_b`: `t` qubits, bits de `b` (controlan `2^j·Q`).
- `infinity`, `x`, `y`: registro de punto en la representación exacta de #223; empieza en el infinito (`infinity=1, x=y=0`).
- Ancillas prestadas por `QubitPool` para cada `point_add_complete`; quedan todas a 0 al final en el subespacio válido.
- Bits clásicos `0..2t-1`: medidas de `exponent_a` y `exponent_b`.

Secuencia:

1. `h` en los `2t` qubits de exponente y `x` en el bit de infinito.
2. Para cada `j = 0..t-1`, suma controlada de `2^j·G` (control `exponent_a[j]`) y de `2^j·Q` (control `exponent_b[j]`) con `point_add_complete`. Si `2^j·G = O` se omite esa suma (identidad).
3. QFT inversa estándar de cada registro de exponente y medida terminal en los bits clásicos.
4. Postprocesado clásico: `s = round(c·r/Q)`, `m = round(d·r/Q)`; si `mcd(s, r)=1`, candidato `k' = m·s⁻¹ mod r`, aceptado solo si `k'·G = Q`.

La multiplicación escalar controlada es, por tanto, una secuencia de sumas exactas de puntos clásicos; no hay tabla de la curva ni conocimiento de `k` dentro del circuito. El único dato clásico que depende de la instancia son los puntos `2^j·G` y `2^j·Q`, calculables por duplicación.

**Clase de evidencia:** `simulated` para circuitos, distribuciones y recuentos; `exhaustive` para la validación de la suma exacta en las curvas enumeradas; `estimated` solo para T-count con la convención de 7 T por Toffoli.

## Validación extremo a extremo

El circuito completo ocupa decenas de qubits (55–62 en los casos de juguete), por encima del límite de un vector de estado denso. Sin embargo, su soporte es pequeño: antes de la QFT, las puertas del oráculo son permutaciones sobre `4^t` caminos de exponente, y después de la QFT cada término se agrupa por el registro de punto. `sparse_measurement_probabilities` aplica las mismas puertas de la IR (`x`, `cx`, `ccx`, `mcx`, `h`, `p`, `cp`) a un diccionario disperso, sin aproximar; falla si el soporte supera `max_terms` en vez de truncar. Además exige que las ancillas estén a 0 en todo el soporte final.

- **Validez del simulador disperso:** se compara con el motor de referencia en el circuito de tabla de `ecdlp_toy` (10 qubits) del primer caso de `experiments/ecdlp_toy.toml`; las probabilidades coinciden a `≤ 1e-12` y también con la distribución teórica.
- **Distribución del circuito exacto:** en instancias sobre `p = 5` y `p = 7` con órdenes `r = 3, 5, 7` y `t = 2, 3`, la distribución de los `2t` bits medidos coincide con `logarithm_distribution(r, k, t)` a `≤ 1e-10`.
- **Recuperación del escalar:** se aplica `recover_logarithm` a cada resultado con probabilidad positiva; la masa que devuelve `k` coincide con la probabilidad teórica y es `0,42–0,61` en los casos probados. Con 4096 muestras sembradas, `success_test` acepta la tasa observada dentro de la región binomial al 99 %.
- **Ancillas limpias:** `require_zero` comprueba que todos los qubits de ancilla valen 0 en el soporte final de la superposición completa.
- **Contador vs circuito:** `count_ecdlp_reversible` coincide con `Circuit.count_ops()` y `num_qubits` del circuito construido para ambas divisiones.

Casos de la tabla (semillas reproducibles; `q` incluye ancillas, `T` es `7 × Toffoli` como estimación lógica):

| p | semilla curva | semilla instancia | r | k | t | división | q | sumas | Toffoli | T | P(k) |
|---:|---:|---:|---:|---:|---:|---|---:|---:|---:|---:|---:|
| 5 | 0 | 2 | 3 | 2 | 2 | Bennett | 59 | 4 | 26 516 | 185 612 | 0,421875 |
| 5 | 0 | 2 | 3 | 2 | 2 | fusionada | 55 | 4 | 15 764 | 110 348 | 0,421875 |
| 5 | 1 | 1 | 7 | 3 | 3 | Bennett | 62 | 6 | 39 830 | 278 810 | 0,536027 |
| 5 | 1 | 1 | 7 | 3 | 3 | fusionada | 58 | 6 | 23 702 | 165 914 | 0,536027 |
| 7 | 0 | 0 | 7 | 4 | 3 | Bennett | 62 | 6 | 39 942 | 279 594 | 0,536027 |
| 7 | 0 | 0 | 7 | 4 | 3 | fusionada | 58 | 6 | 23 814 | 166 698 | 0,536027 |
| 7 | 1 | 1 | 5 | 3 | 3 | Bennett | 62 | 6 | 39 942 | 279 594 | 0,608482 |
| 7 | 1 | 1 | 5 | 3 | 3 | fusionada | 58 | 6 | 23 814 | 166 698 | 0,608482 |

Los números dependen del punto `2^j·G`/`2^j·Q` porque el número de banderas de excepción puede variar; los recuentos exactos los da el generador. En todos los casos, las puertas QFT estándar son `h = 4t` y `cp = t(t-1)` (las `h` incluyen las iniciales y las dos QFT inversas), más `2t` medidas.

## Reproducción

```text
uv run pytest tests/unit/test_ecdlp_reversible.py -q
```

Los tests están en [`tests/unit/test_ecdlp_reversible.py`](../../tests/unit/test_ecdlp_reversible.py). Todo es CPU, con semillas fijas, y no requiere QPU ni cuota.

## Límites y lo que no se ha demostrado

- **QFT estándar, no semiclásica.** La IR no tiene medidas intermedias con control clásico condicional; implementar la QFT semiclásica y el feed-forward exige ampliar la IR/adaptadores. Por eso el circuito actual usa dos registros de exponente completos y la QFT estándar.
- **Solo curvas sintéticas pequeñas (`p ≤ 61`).** No hay `secp256k1` real ni validación de sus constantes en este módulo. El circuito de 256 bits no se simula ni se presenta como simulado.
- **Simulación dispersa de validación, no un motor general.** Solo admite las puertas de estos circuitos y falla por encima de `max_terms`; no sustituye a `reference`, `aer`, `qsim` ni a una estimación de recursos físicos.
- **T-count y profundidad.** `T = 7 × Toffoli` es la convención lógica; no hay síntesis Clifford+T ni T-depth del circuito completo.
- **Ancillas:** la garantía de limpieza es para el subespacio de puntos válidos de la curva; la simulación dispersa verifica además que las ancillas están a 0 en el soporte final de los casos probados.
- **Sin QEC ni fábricas de estados mágicos.** Es un resultado lógico de juguete; la arquitectura física sigue siendo trabajo posterior.

## Siguiente cuello de botella

1. Extender la IR/adaptadores para medidas intermedias y corrección clásica condicional, e implementar la QFT semiclásica con un solo qubit de control reutilizado.
2. Crear el módulo científico de `secp256k1` real (constantes validadas, `a=0`, pertenencia de puntos, orden, cofactor) y especializar la aritmética cuando sea ventajoso.
3. Solo después, medir el coste lógico del circuito completo de 256 bits y alimentar las fases de optimización y QEC.
