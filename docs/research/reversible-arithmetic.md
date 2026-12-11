# Aritmética modular reversible

Issues: [#132](https://github.com/clevervi/Umbral/issues/132) (aritmética) y [#133](https://github.com/clevervi/Umbral/issues/133) (inversión), M4. Estado: **implementado y verificado** contra la aritmética clásica con un simulador de bits (hasta 256 bits) y con el motor de vectores de estado de referencia (primos de 2 y 3 bits). Es el primer bloque de la suma de puntos escalable para el algoritmo de Shor en curvas elípticas. Incluye la inversión modular ([#133](https://github.com/clevervi/Umbral/issues/133)). Le siguen la suma de puntos controlada ([#134](https://github.com/clevervi/Umbral/issues/134)) y las estimaciones a 256 bits ([#47](https://github.com/clevervi/Umbral/issues/47)). Una pieza pequeña se medirá en QPU en [#135](https://github.com/clevervi/Umbral/issues/135).

El módulo [`umbral.research.reversible_arithmetic`](../../src/umbral/research/reversible_arithmetic.py) construye suma, resta, duplicación, multiplicación, cuadrado e inversión módulo un primo p solo con `x`, `cx` y `ccx` (Toffoli). Declara `CONSTRUCTION = "arithmetic"`, frente a la suma de puntos por tabla del [ECDLP de juguete](ecdlp-toy.md#suma-de-puntos-por-tabla-no-aritmética), que recorre todos los puntos de la curva y crece de forma exponencial con n = log₂ p. Aquí ningún circuito depende del valor de los registros: solo entran p y, en las operaciones con constante, la constante. El número de puertas crece como n o n².

**Sin curvas ni claves reales** ([UMBRAL-0008](../decisions/UMBRAL-0008-alcance-cientifico-y-etica.md)). Los primos de 256 bits (el del cuerpo de secp256k1, el de P-256, 2²⁵⁵ − 19 y 2²⁵⁶ − 189) se usan solo como módulos para comprobar la aritmética y contar recursos.

## Un generador, tres destinos

Cada operación emite sus puertas a un destino intercambiable:

| Destino | Uso |
|---|---|
| `BuilderSink` | Construye un `Circuit` de la IR, que se simula con cualquier motor |
| `GateCounter` | Solo cuenta: los recursos a 256 bits salen del mismo código que construye los circuitos, no de una fórmula aparte |
| `BitSimulator` | Aplica las puertas a un estado de la base guardado como entero de Python |

Como todas las puertas son permutaciones de la base, el simulador de bits basta para validar la aritmética, también a 256 bits: una multiplicación modular de 256 bits (un millón de Toffoli) se simula en menos de un segundo. Las ancillas se piden a un `QubitPool` que las reutiliza al liberarlas, y el simulador comprueba en ese momento que vuelvan a 0, así que una descomputación incorrecta falla en el punto exacto en que deja basura. El ancho del circuito es el máximo de qubits en uso a la vez.

Los registros son little-endian (el qubit `reg[i]` pesa 2ⁱ). Los operandos guardan valores en [0, p), y el registro que recibe el resultado tiene n + 1 qubits con el bit alto a 0 antes y después.

## Construcciones

| Operación | Efecto | Construcción | Toffoli | Qubits |
|---|---|---|---:|---:|
| `add` | b ← a + b mod 2ⁿ | Sumador de acarreo de Cuccaro, Draper, Kutin y Moulton (arXiv:quant-ph/0410184), con acarreo de salida opcional | 2n | 2n + 1 |
| `mod_add` / `mod_sub` | b ← (b ± a) mod p | Suma, resta de p, el bit alto decide si se vuelve a sumar p y la bandera se borra comparando el resultado con a (Vedral, Barenco y Ekert, arXiv:quant-ph/9511018) | 10n + 4 | 3n + 4 |
| `mod_add_constant` | b ← (b + k) mod p | La constante se carga en n ancillas con `x` (o `cx` desde un control) y se usa `mod_add` | 10n + 4 | 3n + 4 |
| `controlled_mod_add` | b ← (b + c·a) mod p | Copia c·a con n Toffoli, `mod_add` y borra la copia | 12n + 4 | 4n + 5 |
| `mod_double` | x ← 2x mod p | Desplazamiento por reetiquetado, sin puertas; resta de p y suma controlada de p. La bandera se borra con el bit 0, porque p es impar (Roetteler et al. 2017) | 4n + 4 | 2n + 4 |
| `mod_mul` | z ← x·y mod p | Horner de bit alto a bit bajo: n sumas modulares controladas por y_i y n − 1 duplicaciones | 16n² + 4n − 4 | 5n + 4 |
| `mod_square` | z ← x² mod p | `mod_mul` con y = x; la copia del bit que es a la vez control usa `cx` | 16n² + 2n − 4 | 4n + 4 |
| `mod_mul_constant` | z ← (z + k·x) mod p | Una suma modular de k·2ⁱ mod p controlada por cada bit x_i | 10n² + 4n | 4n + 4 |
| `mod_inv` | z ← (z + x⁻¹) mod p (0 si x = 0) | Euclides binario de Kaliski con 2n iteraciones fijas y Bennett: calcular, copiar y descomputar ([Inversión modular](#inversión-modular)) | 122n² + 48n | 12n + 6 |

Todas son reversibles: la inversa recorre los pasos al revés con cada paso invertido. La inversa de `mod_add` es `mod_sub`, la de `mod_double` divide entre 2 y la de `mod_mul` borra el producto, que es lo que necesitará la suma de puntos para descomputar. Toffoli y qubits solo dependen de n. Las `x` y `cx` dependen además de los bits de p y de la constante.

No son las construcciones más baratas publicadas. Roetteler, Naehrig, Svore y Lauter (ASIACRYPT 2017, arXiv:1706.06752) usan sumadores con menos ancillas, y Häner, Jaques, Naehrig, Roetteler y Soeken (PQCrypto 2020, arXiv:2001.09580) y Litinski (arXiv:2306.08585) reducen más el coste. Son las más fáciles de validar paso a paso. La comparación con la literatura se hará en [#47](https://github.com/clevervi/Umbral/issues/47), cuando exista la suma de puntos completa.

## Inversión modular

`mod_inv` usa el algoritmo binario de Euclides de Kaliski (*IEEE Trans. Computers* 44(8), 1995), el mismo que Roetteler et al. (2017), con una diferencia: los registros r y s se reducen módulo p en cada paso con `mod_add` y `mod_double`, en lugar de crecer hasta 2p. Así ningún registro se desborda y el número de iteraciones es fijo, 2n, para cualquier entrada.

Con u = p, v = x, r = 0 y s = 1, cada iteración aplica uno de cuatro casos (u y v nunca son pares a la vez porque mcd(u, v) = 1):

| Caso | u | v | r | s |
|---|---|---|---|---|
| u par | u/2 | v | r | 2s |
| u impar, v par | u | v/2 | 2r | s |
| u, v impares, u > v | (u − v)/2 | v | r + s | 2s |
| u, v impares, u ≤ v | u | (v − u)/2 | 2r | s + r |

Los casos segundo y cuarto son el primero y el tercero con (u, s) y (v, r) intercambiados. Por eso cada iteración guarda dos bits: h = ¬(u₀ ∧ v₀) (alguno es par) y sw (hay que intercambiar), calculado con un comparador de 4n Toffoli. Con el intercambio controlado hecho, la iteración siempre es: si ¬h, u ← u − v y r ← r + s mod p; después, s ← 2s mod p y u ← u/2, que es un reetiquetado porque u es par. Luego se deshace el intercambio. Cada iteración real reduce u·v a menos de la mitad, así que v llega a 0 en 2n iteraciones como mucho. A partir de ahí u = 1 y la iteración solo duplica r. Se mantiene x·r ≡ −u·2ᵏ (mod p), así que al final r ≡ −x⁻¹·2²ⁿ y la corrección es una multiplicación por la constante −2⁻²ⁿ mod p.

Los 4n bits de historia son basura, así que se usa el esquema de Bennett: calcular las 2n iteraciones, sumar el resultado corregido a z con `mod_mul_constant` y descomputar las iteraciones. Todo vuelve a |0⟩ salvo x y z. Cuesta el doble de Toffoli que una sola pasada y 12n + 6 qubits. Una inversión de 256 bits son 8,0·10⁶ Toffoli y 3078 qubits, y el simulador de bits la comprueba en unos 5 segundos.

## Validación

[`tests/unit/test_reversible_arithmetic.py`](../../tests/unit/test_reversible_arithmetic.py) compara cada operación con el resultado clásico:

- **Exhaustiva**: todas las entradas en [0, p) (y el control a 0 y a 1) para los primos de 3 a 31, de 2 a 5 bits.
- **Por muestras**: 40 entradas, con 0 y p − 1 incluidos, para p = 61, 127 y 251 (6, 7 y 8 bits), y 4 para cada uno de los cuatro primos de 256 bits (la inversión, que tarda unos 5 s, solo con el primo de secp256k1 y una entrada).
- **Ancillas e inversas**: toda ancilla vuelve a 0, las entradas se conservan, y `mod_mul`, `mod_inv`, `mod_double` y `mod_add` seguidas de su inversa devuelven el estado inicial, a 256 bits.
- **Recuento**: el contador da exactamente las mismas `x`, `cx`, `ccx` y qubits que `count_ops` del circuito construido para p de 3 a 251, y los Toffoli coinciden con la forma cerrada de la tabla para todos los primos probados, también los de 256 bits.

[`tests/correctness/test_reversible_arithmetic.py`](../../tests/correctness/test_reversible_arithmetic.py) simula los circuitos de p = 3 y p = 5 que caben en 20 qubits (todos salvo la inversión, que necesita 30) con el motor de vectores de estado de referencia, con los registros de entrada en superposición uniforme. El estado final debe tener amplitud 2^(−k/2), sin fase, exactamente en la imagen de cada entrada según el simulador de bits, y la imagen de cada entrada válida debe ser la clásica con las ancillas a 0. Así se comprueban entre sí el motor de vectores de estado, el simulador de bits y la aritmética clásica.

## Escalado hasta 256 bits

Recuento exacto (clase `simulated`: sale del generador de los circuitos) de cada operación módulo el mayor primo menor que 2ⁿ, con la constante p − 2 en `mod_mul_constant`. «q» son qubits, con ancillas, y «T» son Toffoli. La tabla la genera `scaling_markdown(scaling_rows())` y un test comprueba que esté al día.

| n | `mod_add` | `controlled_mod_add` | `mod_double` | `mod_mul` | `mod_square` | `mod_mul_constant` | `mod_inv` |
|---:|---:|---:|---:|---:|---:|---:|---:|
| 4 | 16 q · 44 T | 21 q · 52 T | 12 q · 20 T | 24 q · 268 T | 20 q · 260 T | 20 q · 176 T | 54 q · 2 144 T |
| 8 | 28 q · 84 T | 37 q · 100 T | 20 q · 36 T | 44 q · 1 052 T | 36 q · 1 036 T | 36 q · 672 T | 102 q · 8 192 T |
| 16 | 52 q · 164 T | 69 q · 196 T | 36 q · 68 T | 84 q · 4 156 T | 68 q · 4 124 T | 68 q · 2 624 T | 198 q · 32 000 T |
| 32 | 100 q · 324 T | 133 q · 388 T | 68 q · 132 T | 164 q · 16 508 T | 132 q · 16 444 T | 132 q · 10 368 T | 390 q · 126 464 T |
| 64 | 196 q · 644 T | 261 q · 772 T | 132 q · 260 T | 324 q · 65 788 T | 260 q · 65 660 T | 260 q · 41 216 T | 774 q · 502 784 T |
| 128 | 388 q · 1 284 T | 517 q · 1 540 T | 260 q · 516 T | 644 q · 262 652 T | 516 q · 262 396 T | 516 q · 164 352 T | 1542 q · 2 004 992 T |
| 256 | 772 q · 2 564 T | 1029 q · 3 076 T | 516 q · 1 028 T | 1284 q · 1 049 596 T | 1028 q · 1 049 084 T | 1028 q · 656 384 T | 3078 q · 8 007 680 T |

Una multiplicación modular de 256 bits cuesta 1,05·10⁶ Toffoli y 1284 qubits con esta construcción. La inversión modular cuesta unas 7,6 multiplicaciones, y domina el coste de la suma de puntos, como en Roetteler et al. (2017). El algoritmo de Shor hace unas 2n sumas de puntos. El total, y su comparación con las estimaciones publicadas, se calculará con estos mismos generadores en [#47](https://github.com/clevervi/Umbral/issues/47).

## Límites

- **Solo la base computacional.** El simulador de bits no ve fases, pero los circuitos solo usan `x`, `cx` y `ccx`, que no las introducen. El test de vectores de estado lo confirma en los tamaños pequeños.
- **Sin descomposición en Clifford + T.** Los recuentos son de Toffoli lógicos. Pasar a puertas T (7 por Toffoli, o 4 con medidas) y a qubits físicos es trabajo de #47 y del [modelo de código de superficie](secp256k1-gap.md).
- **No cabe en QPU como multiplicación.** Con p = 5, `mod_add` ya usa 13 qubits y 34 Toffoli. Para [#135](https://github.com/clevervi/Umbral/issues/135) solo es candidata una pieza de 2 o 3 bits, siempre con predicción con ruido previa y autorización explícita.
