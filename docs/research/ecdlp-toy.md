# ECDLP de juguete

Issue: [#41](https://github.com/clevervi/Umbral/issues/41) (S44), M4. Estado: **implementado y verificado en simulación** con el motor de referencia, Qiskit Aer y qsim. **No se ejecuta en QPU** en este paso: eso lo pide [#91](https://github.com/clevervi/Umbral/issues/91), y el caso más pequeño necesita 550 `cz` en heavy-hex.

El experimento `ecdlp_toy.v1` ([`umbral.research.ecdlp_toy`](../../src/umbral/research/ecdlp_toy.py)) resuelve Q = k·P en curvas elípticas sintéticas con el algoritmo de Shor para curvas (Proos y Zalka, arXiv:quant-ph/0301141, 2003). Es el paso 5 de la [progresión hacia el ECDLP](SCIENTIFIC_BACKGROUND.md): el mismo esquema que el [logaritmo discreto](discrete-log.md) en (ℤ/pℤ)*, con la ley de grupo de la curva en lugar de la multiplicación modular. Las cifras de los circuitos y de los algoritmos clásicos son `simulated`; las de la aritmética escalable son `estimate`, de las fórmulas publicadas por Roetteler, Naehrig, Svore y Lauter (ASIACRYPT 2017, arXiv:1706.06752).

**Solo curvas de juguete** ([UMBRAL-0008](../decisions/UMBRAL-0008-alcance-cientifico-y-etica.md)): p ≤ 2¹⁶ en la parte clásica y p ≤ 61 en los circuitos. Nada aquí opera con claves, direcciones ni curvas reales como secp256k1, y resolver estas instancias no acerca el problema de 256 bits: la distancia está en los recursos del [escalado](#escalado-frente-a-log₂-p).

## Curvas sintéticas y ley de grupo

`EllipticCurve(p, a, b)` es la curva y² = x³ + a·x + b sobre F_p, con p primo entre 5 y 65 521 (el mayor primo menor que 2¹⁶) y 4a³ + 27b² ≢ 0. Los puntos son pares (x, y) y el punto del infinito, que el módulo representa con `None`. La suma usa la regla de la cuerda y la tangente con todos los casos excepcionales (infinito, P = −Q y P = Q). #E se cuenta con el símbolo de Legendre en O(p), y el orden de un punto se obtiene quitando a #E sus factores primos mientras k·P siga siendo el infinito.

`synthetic_curve(p, seed)` deriva a y b ≠ 0 de la semilla con BLAKE2b (`umbral.core.seeding.derive_seed`) y se queda con la primera curva de orden primo r = #E ≥ 3. Con orden primo, todo punto afín genera el grupo, y el generador P es el primero cuya x, desde una derivada de la semilla, da un cuadrado no nulo.

La ley de grupo se comprueba con valores publicados (los 19 múltiplos de P = (5, 1) en y² = x³ + 2x + 2 sobre F_17, ejemplo 9.5 de Paar y Pelzl, *Understanding Cryptography*, Springer, 2010) y con Hypothesis sobre curvas con p < 400 en [`tests/property/test_ecdlp_properties.py`](../../tests/property/test_ecdlp_properties.py): cierre, identidad, inverso, conmutatividad, asociatividad, (j + k)·P = j·P + k·P, (j·k)·P = j·(k·P), #E·P = O, que el orden sea mínimo y divida a #E, y la cota de Hasse |#E − (p + 1)| ≤ 2√p.

## Baselines clásicos

| Algoritmo | Coste | Notas |
|---|---|---|
| Fuerza bruta | O(r) sumas | Recorre 0·P, 1·P, 2·P… hasta Q o hasta volver al infinito |
| Paso de bebé, paso de gigante (Shanks) | O(√r) sumas y memoria | Tabla de j·P para j < ⌈√r⌉ y pasos Q − i·⌈√r⌉·P |
| Rho de Pollard con Floyd | O(√r) esperado, memoria constante | Paseo de tres conjuntos (suma Q, duplica o suma P) y detección de ciclos de Floyd |

Una colisión del paseo de rho, a₁P + b₁Q = a₂P + b₂Q, da (b₁ − b₂)·k ≡ a₂ − a₁ (mod r). Se prueban sus mcd(b₁ − b₂, r) soluciones, y si ninguna cumple k·P = Q, o si b₁ ≡ b₂, el paseo vuelve a empezar desde otro punto (hasta 64 veces). Los conjuntos salen de un hash con sal de cada intento, no de x mod 3 como en el artículo de Pollard (*Math. Comp.* 32, 1978): en grupos diminutos x mod 3 degenera. En el subgrupo de orden 7 de y² = x³ + x + 1 sobre F_11 todas las x son múltiplos de 3, así que el paseo solo suma Q y nunca da una colisión útil.

Hypothesis compara los tres con la fuerza bruta en curvas con p < 200 y puntos P y Q al azar, también con Q fuera de ⟨P⟩, donde los tres deben devolver `None`.

Una instancia es (curva, P, Q, t), con t qubits por registro de exponente. `synthetic_instance(curve, P, t, seed)` deriva k ∈ [1, r) de la semilla y calcula Q = k·P. El circuito solo recibe la curva, P y Q, y k se verifica con fuerza bruta y con paso de bebé, paso de gigante.

## Circuito

Con t qubits por exponente y n = bits de p, el circuito usa 2t + 2n qubits:

| Registro | Qubits | Estado inicial | Papel |
|---|---:|---|---|
| Exponente a | t | \|0⟩, luego H | El qubit j controla la suma de 2ʲ·P |
| Exponente b | t | \|0⟩, luego H | El qubit t + j controla la suma de 2ʲ·Q |
| Punto | 2n | \|0⟩ = infinito | Acaba en \|a·P + b·Q⟩ = \|(a + k·b)·P⟩ |

El registro de punto guarda el entero x + 2ⁿ·y, con el bit i en su qubit i. El infinito es (0, 0), que no está en la curva porque se exige b ≠ 0, así que el registro empieza en \|0⟩ sin ninguna puerta. Tras las sumas controladas se aplica la QFT inversa a cada registro de exponente y se miden los dos: los t primeros bits de la cadena son c y los t últimos d.

### Suma de puntos por tabla, no aritmética

El módulo declara `CONSTRUCTION = "table"`. La suma de un punto fijo A, R ↦ R + A, es una permutación de los puntos de E(F_p). El módulo la descompone en ciclos y cada ciclo (c₀ c₁ … c_{L−1}) en las transposiciones (c_{L−2} c_{L−1}), …, (c₀ c₁) de estados base. Cada transposición de dos estados u y v se hace con:

1. `cx` desde un bit en que difieren (el pivote) hacia los demás bits distintos, que deja los dos estados iguales salvo en el pivote;
2. `x` en los bits que valen 0 en ese estado común;
3. un `mcx` controlado por el qubit de exponente y por los otros 2n − 1 bits del registro, con el pivote como objetivo;
4. las mismas `x` y `cx` para deshacer la conjugación.

Se cancelan las puertas autoinversas idénticas y consecutivas. La suma vale para cualquier punto del registro, deja fijas las codificaciones que no son puntos y no usa k: solo entran la curva y los puntos públicos 2ʲ·P y 2ʲ·Q. [`tests/unit/test_ecdlp_toy.py`](../../tests/unit/test_ecdlp_toy.py) lo comprueba con un simulador de puertas clásicas sobre las 2²ⁿ codificaciones, con el control a 0 y a 1, y comprueba que las sumas llevan cada \|a⟩\|b⟩\|O⟩ a \|a⟩\|b⟩\|a·P + b·Q⟩. Hypothesis repite la primera comprobación en curvas con p ≤ 13.

El precio es que la tabla recorre los #E ≈ p puntos. Sintetizarla cuesta O(p) operaciones clásicas, tantas como la fuerza bruta, y el circuito tiene #E − #E/ord(A) `mcx` por suma: crece de forma exponencial con n. Sirve para simular y medir instancias diminutas, no como algoritmo. La construcción escalable, con inversión modular reversible (Roetteler et al. 2017; Häner, Jaques, Naehrig, Roetteler y Soeken, PQCrypto 2020, arXiv:2001.09580), no se construye aquí: su coste solo se estima con las fórmulas publicadas.

## Teoría, posprocesado y criterio

Antes de la QFT inversa el estado es Q⁻¹ Σ_{a,b} \|a⟩\|b⟩\|(a + k·b)·P⟩, con los puntos (a + k·b)·P ortogonales entre sí. Es la misma forma que en el logaritmo discreto, así que P(c, d) depende solo de r, k y t y la calcula `logarithm_distribution` de [`umbral.research.dlp`](../../src/umbral/research/dlp.py), que ahora comparten los dos experimentos. El posprocesado también es el mismo (`candidate_logarithm`): s = round(c·r/Q), m = round(d·r/Q) y, si mcd(s, r) = 1, k̂ = m·s⁻¹ mod r, que se acepta solo si k̂·P = Q.

Criterios de [`tests/correctness/test_ecdlp_toy.py`](../../tests/correctness/test_ecdlp_toy.py), los mismos que en el logaritmo discreto:

- **Distribución exacta**: cada probabilidad de los dos registros coincide con P(c, d) con la tolerancia de la suite de conformidad: 1e-10 en complex128 y 1e-5 en complex64 ([METHODOLOGY §5](../methodology/METHODOLOGY.md)). `EcdlpToyExperiment.validate` usa 1e-6.
- **Tasa de recuperación con shots**: con 4096 disparos, el número de disparos que devuelven k cae en la región de aceptación binomial exacta al 99 % de la probabilidad teórica.

## Casos y recursos

Los casos están en [`experiments/ecdlp_toy.toml`](../../experiments/ecdlp_toy.toml). El CI de cada PR corre con el motor de referencia los cinco de hasta 16 qubits. El workflow manual [`conformance.yml`](../../.github/workflows/conformance.yml) corre los siete con Aer y qsim, así que cada caso se compara en al menos dos motores. Los recuentos son los del circuito de la IR (clase `simulated`); «Puertas» no cuenta las medidas.

| p | a, b | P | #E | r | k | t | Qubits | Puertas | `mcx` (controles) | `cx` + `cp` | Profundidad | P(éxito) teórica | Motores |
|---:|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|
| 5 | 1, 2 | (1, 2) | 4 | 4 | 2 | 2 | 10 | 85 | 7 (6) | 12 | 31 | 0,500 | referencia, Aer, qsim |
| 5 | 3, 2 | (1, 1) | 5 | 5 | 2 | 3 | 12 | 282 | 24 (6) | 78 | 113 | 0,608 | referencia, Aer, qsim |
| 7 | 0, 3 | (1, 2) | 13 | 13 | 11 | 4 | 14 | 1030 | 96 (6) | 438 | 566 | 0,645 | referencia, Aer, qsim |
| 11 | 1, 1 | (0, 1) | 14 | 7 (subgrupo) | 2 | 3 | 14 | 1154 | 72 (8) | 398 | 477 | 0,536 | referencia, Aer, qsim |
| 13 | 4, 3 | (0, 4) | 16 | 16 | 13 | 4 | 16 | 1548 | 98 (8) | 576 | 727 | 0,500 | referencia, Aer, qsim |
| 17 | 2, 2 | (0, 6) | 19 | 19 | 5 | 5 | 20 | 3538 | 180 (10) | 1278 | 1491 | 0,757 | Aer, qsim |
| 31 | 1, 19 | (0, 9) | 37 | 37 | 3 | 5 | 20 | 6672 | 360 (10) | 2952 | 3204 | 0,506 | Aer, qsim |

Con r = Q (#E = 4 y 16) la probabilidad de éxito es exactamente φ(r)/r = 1/2. En el caso de p = 11, P genera un subgrupo de orden 7 y la tabla recorre los 14 puntos de la curva, aunque el registro solo visite siete.

## Escalado frente a log₂ p

Para cada n de 3 a 16, `resource_scaling(range(3, 17), seed=41)` toma el mayor primo p < 2ⁿ, una curva sintética de orden primo r y un k derivado de la semilla, y calcula:

- **BSGS**: sumas de puntos de una ejecución (`simulated`).
- **rho (media)**: sumas de puntos de rho, media de 16 ejecuciones con semillas distintas, tres por iteración de Floyd (`simulated`).
- **Tabla**: qubits (2t + 2n con t = n + 1, más los 2n − 2 ancillas que necesita descomponer el `mcx` más ancho), `mcx` y Toffolis de las sumas por tabla, con 2k − 3 Toffolis por `mcx` de k controles en cadena en V (Barenco et al., *Phys. Rev. A* 52, 3457, 1995). Recuento exacto de la construcción, sin la QFT (`simulated`).
- **RNSL**: cotas de Roetteler et al. (2017) para el algoritmo completo con aritmética escalable, 9n + 2⌈log₂ n⌉ + 10 qubits y 448·n³·log₂ n + 4090·n³ Toffolis (`estimate`).

[`tests/unit/test_ecdlp_toy.py`](../../tests/unit/test_ecdlp_toy.py) regenera esta tabla y comprueba que coincide con la publicada:

| n | p | r = #E | BSGS | rho (media) | √r | Tabla: qubits + ancillas | Tabla: `mcx` | Tabla: Toffolis | RNSL: qubits | RNSL: Toffolis |
|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 3 | 7 | 13 | 5 | 13,5 | 3,6 | 14 + 4 | 96 | 8,64·10² | 41 | 1,30·10⁵ |
| 4 | 13 | 17 | 8 | 12,9 | 4,1 | 18 + 6 | 160 | 2,08·10³ | 50 | 3,19·10⁵ |
| 5 | 31 | 37 | 10 | 24,9 | 6,1 | 22 + 8 | 432 | 7,34·10³ | 61 | 6,41·10⁵ |
| 6 | 61 | 61 | 12 | 32,4 | 7,8 | 26 + 10 | 840 | 1,76·10⁴ | 70 | 1,13·10⁶ |
| 7 | 127 | 137 | 13 | 51,0 | 11,7 | 30 + 12 | 2176 | 5,44·10⁴ | 79 | 1,83·10⁶ |
| 8 | 251 | 281 | 23 | 64,1 | 16,8 | 34 + 14 | 5040 | 1,46·10⁵ | 88 | 2,78·10⁶ |
| 9 | 509 | 479 | 40 | 95,8 | 21,9 | 38 + 16 | 9560 | 3,15·10⁵ | 99 | 4,02·10⁶ |
| 10 | 1021 | 1013 | 33 | 129,9 | 31,8 | 42 + 18 | 22 264 | 8,24·10⁵ | 108 | 5,58·10⁶ |
| 11 | 2039 | 2063 | 50 | 191,6 | 45,4 | 46 + 20 | 49 488 | 2,03·10⁶ | 117 | 7,51·10⁶ |
| 12 | 4093 | 4013 | 68 | 231,9 | 63,3 | 50 + 22 | 104 312 | 4,69·10⁶ | 126 | 9,84·10⁶ |
| 13 | 8191 | 8221 | 102 | 377,2 | 90,7 | 54 + 24 | 230 160 | 1,13·10⁷ | 135 | 1,26·10⁷ |
| 14 | 16 381 | 16 217 | 203 | 489,4 | 127,3 | 58 + 26 | 486 480 | 2,58·10⁷ | 144 | 1,59·10⁷ |
| 15 | 32 749 | 32 401 | 296 | 854,4 | 180,0 | 62 + 28 | 1 036 800 | 5,91·10⁷ | 153 | 1,97·10⁷ |
| 16 | 65 521 | 65 699 | 294 | 791,1 | 256,3 | 66 + 30 | 2 233 732 | 1,36·10⁸ | 162 | 2,41·10⁷ |
Lectura:

- **Clásico.** BSGS y rho crecen como √r: la pendiente de log(sumas de rho) frente a log r es 0,50, y el número de iteraciones de Floyd queda entre 0,8 y 1,3 veces √(π·r/2), lo esperable de un paseo aleatorio. Con p < 2¹⁶ ninguna instancia pasa de unas mil sumas.
- **Tabla.** Con curvas de orden primo hay 2(n + 1)·(r − 1) `mcx` de 2n controles, y cada bit más de p duplica r: los Toffolis crecen como n²·2ⁿ. Es la construcción que se simula, no una que escale.
- **Aritmética escalable.** La cota de RNSL crece como n³·log n. Hasta n = 13 la tabla necesita menos Toffolis que esa cota (en n = 13 las dos rondan 10⁷); desde n = 14 la tabla es mayor, y la diferencia casi se duplica con cada bit. Para n = 256 la tabla necesitaría del orden de 2²⁵⁶ transposiciones, mientras que la fórmula da 2330 qubits y 1,29·10¹¹ Toffolis como cota. Las estimaciones posteriores bajan esas cifras ([estimaciones publicadas](SCIENTIFIC_BACKGROUND.md#2-estimaciones-publicadas-de-recursos-no-reproducidas)).

La comparación es solo de orden de magnitud. La fórmula de RNSL es una cota pensada para n grande y usa una QFT semiclásica con un solo qubit de control, mientras que el circuito por tabla usa los dos registros completos. Los recuentos de la tabla no incluyen las rotaciones de la QFT. La estimación detallada de recursos lógicos es [#47](https://github.com/clevervi/Umbral/issues/47).

## Por qué no se ejecuta en QPU aquí (`estimated`)

El caso más pequeño (p = 5, t = 2, 10 qubits) compilado con Qiskit 2.6.3 (`optimization_level=3`, base `cz`, `rz`, `sx`, `x`, semilla 41) necesita 262 puertas `cz` sin restricciones de conectividad y 550 sobre un acoplamiento heavy-hex, con profundidad 1551. El de 12 qubits sube a 2397 `cz` y el de 14 a 10 018. Con la pérdida de 0,89 % por `cz` que se midió en [#89](https://github.com/clevervi/Umbral/issues/89) ([límite de profundidad](hardware-runs.md#límite-práctico-de-profundidad)), 550 `cz` dejarían una fracción de la señal de 0,9911⁵⁵⁰ ≈ 0,007, indistinguible del ruido. Medir esa degradación, y buscar una versión más corta, es el objeto de [#91](https://github.com/clevervi/Umbral/issues/91).

## Limitaciones

- Simulación statevector ideal, sin ruido: verifica el circuito y el posprocesado, no el comportamiento en hardware.
- La construcción por tabla es exponencial en n y sus recuentos no son una cota inferior ni superior de la aritmética escalable.
- El posprocesado usa una sola medida y supone r conocido. La probabilidad de éxito se refiere a esa regla.
- Las curvas son aleatorias de orden primo (salvo los casos elegidos a mano), sin estructura especial. Ninguna conclusión se extiende a curvas de tamaño criptográfico.
- El formato de `experiments/ecdlp_toy.toml` es provisional hasta el catálogo de experimentos ([#27](https://github.com/clevervi/Umbral/issues/27)).
