# Aritmética modular reversible

Issues: [#132](https://github.com/clevervi/Umbral/issues/132) (aritmética), [#133](https://github.com/clevervi/Umbral/issues/133) (inversión), [#134](https://github.com/clevervi/Umbral/issues/134) (suma de puntos), M4, y [#47](https://github.com/clevervi/Umbral/issues/47) (estimaciones), M5. Estado: **implementado y verificado** contra la aritmética clásica con un simulador de bits (hasta 256 bits) y con el motor de vectores de estado de referencia (primos de 2 y 3 bits). Incluye la inversión modular ([#133](https://github.com/clevervi/Umbral/issues/133)) y la [suma de puntos controlada](#suma-de-puntos-controlada) ([#134](https://github.com/clevervi/Umbral/issues/134)) del algoritmo de Shor en curvas elípticas. Con ella se estima el [algoritmo de Shor completo hasta 256 bits](#el-algoritmo-de-shor-completo-hasta-256-bits) ([#47](https://github.com/clevervi/Umbral/issues/47)). Una pieza pequeña se medirá en QPU en [#135](https://github.com/clevervi/Umbral/issues/135). La [inversión optimizada](#inversión-optimizada-corrección-plegada-y-división-fusionada) ([#142](https://github.com/clevervi/Umbral/issues/142), M5) reduce la suma de puntos a 0,57 veces sus Toffoli, con la versión anterior conservada como línea base.

El módulo [`umbral.research.reversible_arithmetic`](../../src/umbral/research/reversible_arithmetic.py) construye suma, resta, duplicación, multiplicación, cuadrado e inversión módulo un primo p solo con `x`, `cx` y `ccx` (Toffoli). Declara `CONSTRUCTION = "arithmetic"`, frente a la suma de puntos por tabla del [ECDLP de juguete](ecdlp-toy.md#suma-de-puntos-por-tabla-no-aritmética), que recorre todos los puntos de la curva y crece de forma exponencial con n = log₂ p. Aquí ningún circuito depende del valor de los registros: solo entran p y, en las operaciones con constante, la constante. El número de puertas crece como n o n².

**Sin curvas ni claves reales** ([UMBRAL-0008](../decisions/UMBRAL-0008-alcance-cientifico-y-etica.md)). Los primos de 256 bits (el del cuerpo de secp256k1, el de P-256, 2²⁵⁵ − 19 y 2²⁵⁶ − 189) se usan solo como módulos para comprobar la aritmética y contar recursos.

## Un generador, tres destinos

Cada operación emite sus puertas a un destino intercambiable:

| Destino | Uso |
|---|---|
| `BuilderSink` | Construye un `Circuit` de la IR, que se simula con cualquier motor |
| `GateCounter` | Solo cuenta: los recursos a 256 bits salen del mismo código que construye los circuitos, no de una fórmula aparte |
| `BitSimulator` | Aplica las puertas a un estado de la base guardado como entero de Python |
| `BatchSimulator` | Aplica las puertas a muchos estados de la base a la vez: cada qubit es un entero cuyo bit k es su valor en el carril k ([#142](https://github.com/clevervi/Umbral/issues/142)) |
| `DepthCounter` | Mide la profundidad Toffoli por orden ASAP ([#142](https://github.com/clevervi/Umbral/issues/142)) |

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
| `mod_inv_folded` | z ← (z + x⁻¹) mod p (0 si x = 0) | `mod_inv` con la corrección plegada en el valor inicial de s y `mod_add` en vez de `mod_mul_constant` ([#142](#inversión-optimizada-corrección-plegada-y-división-fusionada)) | 112n² + 54n + 4 | 12n + 6 |
| `mod_div` | z ← y·x⁻¹ mod p (0 si x = 0) | Una pasada de Kaliski con la corrección plegada, `mod_mul` con r y la pasada inversa ([#142](#inversión-optimizada-corrección-plegada-y-división-fusionada)) | 128n² + 48n − 4 | 13n + 6 |

Todas son reversibles: la inversa recorre los pasos al revés con cada paso invertido. La inversa de `mod_add` es `mod_sub`, la de `mod_double` divide entre 2 y la de `mod_mul` borra el producto, que es lo que necesitará la suma de puntos para descomputar. Toffoli y qubits solo dependen de n. Las `x` y `cx` dependen además de los bits de p y de la constante.

No son las construcciones más baratas publicadas. Roetteler, Naehrig, Svore y Lauter (ASIACRYPT 2017, arXiv:1706.06752) usan sumadores con menos ancillas, y Häner, Jaques, Naehrig, Roetteler y Soeken (PQCrypto 2020, arXiv:2001.09580) y Litinski (arXiv:2306.08585) reducen más el coste. Son las más fáciles de validar paso a paso. La comparación con la literatura está en [El algoritmo de Shor completo hasta 256 bits](#el-algoritmo-de-shor-completo-hasta-256-bits).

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

## Inversión optimizada: corrección plegada y división fusionada

[#142](https://github.com/clevervi/Umbral/issues/142) parte del perfil de `mod_inv`. Una iteración de Kaliski cuesta 28n + 11 Toffoli: 16n + 8 de la aritmética módulo p sobre r y s (`controlled_mod_add` y `mod_double`), 4n + 2 del comparador, 4n de los dos intercambios controlados, 4n de la resta controlada y 1 de la paridad. Una pasada son 2n iteraciones, y `mod_inv` hace dos más la multiplicación de corrección. En la suma de puntos, cada división hacía cuatro pasadas: `mod_inv` (calcular, copiar, descomputar), `mod_mul` y la inversa de `mod_inv`.

Dos cambios, cada uno con su prueba de equivalencia. `mod_inv` sigue disponible sin cambios como línea base, y sus recuentos y tablas no cambian.

**C1, corrección plegada (`mod_inv_folded`).** *Lema [demostrado, condicionado a la corrección de los componentes]:* en una pasada de Kaliski con (u, v, r, s) = (p, x, 0, s₀), el r final vale s₀ · r₁ mod p, con r₁ el valor final cuando s₀ = 1. *Prueba:* las ramas (h, sw) y la historia solo dependen de (u, v), que evolucionan sin mirar r ni s. Fijadas las ramas, cada paso sobre (r, s) es lineal y homogéneo en F_p: el intercambio controlado, r ← r + s, s ← 2s y el intercambio de vuelta. La composición es una matriz A(x) sobre F_p, y (r, s) final = A(x)·(0, s₀)ᵀ es lineal en s₀. ∎ Como r₁ = −x⁻¹·2²ⁿ ([Inversión modular](#inversión-modular)), con s₀ = −2⁻²ⁿ mod p el r final ya es x⁻¹. Basta sumarlo a z con `mod_add` (10n + 4 Toffoli) en vez de `mod_mul_constant` (10n² + 4n). Con x = 0, r se queda en 0 con cualquier s₀. La historia y las ramas son las mismas, así que la descomputación deja las ancillas a 0 igual que antes. La condición es que `mod_add`, `controlled_mod_add` y `mod_double` calculen exactamente su función para entradas en [0, p). Eso está probado de forma exhaustiva hasta 31 y por muestras a 256 bits, pero no demostrado para todo n (laguna L4 de [#141](https://github.com/clevervi/Umbral/issues/141)).

**C2, división fusionada (`mod_div` y `division="fused"`).** `mod_div` hace una pasada K de Kaliski con la corrección plegada, `mod_mul(y, r → z)` y K⁻¹. *Lema [demostrado, con la misma condición]:* para todo x, y ∈ [0, p), `mod_div` lleva |x, y, 0⟩ a |x, y, y·x⁻¹ mod p⟩ con las ancillas a 0. *Prueba:* K solo escribe en su espacio de trabajo y deja r = x⁻¹ ∈ [0, p). `mod_mul` solo lee y y r, solo escribe en z y en sus ancillas, y estas vuelven a 0. Así K⁻¹ encuentra el estado exacto que dejó K y lo devuelve a 0. ∎

*Equivalencia en la suma de puntos [demostrado, con la misma condición]:* las dos divisiones son la misma función de los valores de los registros para cualquier λ ∈ [0, p), no solo para λ = 0. La línea base y la fusionada llaman a `mod_mul` con los mismos operandos en el mismo orden (y, y un registro que vale x⁻¹), y con la inversa de `mod_mul` como función de λ cuando la división se deshace en el paso 6. En las dos, la inversión vuelve a 0 sin depender de λ. Por eso la suma de puntos completa da el mismo x, el mismo y y el mismo λ final para toda entrada en [0, p)², también en los [casos excepcionales](#casos-excepcionales): sale el mismo resultado incorrecto y queda la misma basura en λ. La división fusionada no necesita el registro t de la inversa, así que la suma usa 13n + 9 qubits en vez de 14n + 10, y 352n² + 227n + 8 Toffoli en vez de 616n² + 331n + 8. La inversión pasa del 79 % al 64 % de los Toffoli de la suma.

Recuento y profundidad Toffoli medidos módulo el mayor primo de n bits (`inversion_markdown(inversion_rows())`, regenerada por un test). La profundidad se mide por orden ASAP: cada `ccx` va una capa después de la última que tocó alguno de sus qubits, y `x` y `cx` no añaden capas pero respetan el orden. Se mide el circuito tal como se genera, con las ancillas reutilizadas del `QubitPool`, que crean dependencias que otro reparto evitaría.

| n | Variante | Qubits | Toffoli | Profundidad Toffoli | Profundidad / Toffoli |
|---:|---|---:|---:|---:|---:|
| 8 | `mod_inv` | 102 | 8 192 | 6 188 | 0,76 |
| 8 | `mod_inv_folded` | 102 | 7 604 | 5 594 | 0,74 |
| 8 | `mod_div` | 110 | 8 572 | 6 450 | 0,75 |
| 16 | `mod_inv` | 198 | 32 000 | 23 889 | 0,75 |
| 16 | `mod_inv_folded` | 198 | 29 540 | 21 418 | 0,73 |
| 16 | `mod_div` | 214 | 33 532 | 24 930 | 0,74 |
| 32 | `mod_inv` | 390 | 126 464 | 93 860 | 0,74 |
| 32 | `mod_inv_folded` | 390 | 116 420 | 83 786 | 0,72 |
| 32 | `mod_div` | 422 | 132 604 | 97 986 | 0,74 |

A 256 bits, por las formas cerradas, que los tests comparan con el contador hasta 64 bits y con un primo de 256 bits: `mod_inv` 8,01·10⁶ Toffoli, `mod_inv_folded` 7,35·10⁶ y `mod_div` 8,40·10⁶ con 3334 qubits. `mod_div` hace una división entera, mientras que una sola `mod_inv` solo da la inversa, y la división de la línea base costaba 2·8,01·10⁶ + 1,05·10⁶ = 1,71·10⁷. La profundidad es unas tres cuartas partes del número de Toffoli: el circuito es casi secuencial, por los sumadores de acarreo en serie y las ancillas compartidas. Ninguna de las dos optimizaciones cambia eso. Reducir la profundidad (ancillas propias por iteración o sumadores de acarreo anticipado) es una propuesta aparte en [#142](https://github.com/clevervi/Umbral/issues/142).

**Evidencia, por clase:**

- *Demostrado:* los dos lemas y la equivalencia en la suma de puntos, condicionados a la corrección de los componentes.
- *Exhaustivo* ([`tests/unit/test_inversion_variants.py`](../../tests/unit/test_inversion_variants.py), con `BatchSimulator`): todos los x de todos los primos menores que 2⁸ para `mod_inv_folded` y `mod_div`; todos los pares (x, z) y (x, y) para los primos menores que 2⁶, frente al oráculo clásico, con las ancillas a 0. La suma de puntos fusionada frente a la de Bennett, en todas las entradas (c, x₁, y₁) ∈ {0, 1} × [0, p)² de los primos menores que 2⁷, con dos puntos P por primo, uno de ellos con x₂ = 0: misma salida y misma limpieza en cada entrada, con casos excepcionales en todos los primos.
- *Muestreado:* `mod_div` con un caso módulo el primo de secp256k1, y la suma de puntos fusionada con un caso módulo 2²⁵⁶ − 189. Solo módulos: ni puntos ni curvas reales.
- *Contado:* formas cerradas de Toffoli y qubits frente al contador hasta 64 bits (y un primo de 256 bits en las operaciones). Profundidad medida hasta 32 bits.
- *Sin demostrar:* la corrección de los componentes para todo n, como en el resto del módulo.

Lo que queda fuera de este cambio, con su estado, está en [#142](https://github.com/clevervi/Umbral/issues/142): el Kaliski entero de Roetteler et al. con un bit de historia por iteración (estimado), compartir comparador y resta (estimado) y la reducción de profundidad (estimado). El primer paso del comparador compartido se entrega como variante optativa en [#239](#comparador-de-kaliski-compartido-239); las tablas históricas de esta sección no cambian.

## Comparador de Kaliski compartido (#239, #248, #250, #254, #259)

[#239](https://github.com/clevervi/Umbral/issues/239) añade la variante optativa `kaliski="shared"` a `mod_inv`, `mod_inv_folded`, `mod_div`, a las operaciones de `reversible_arithmetic` (`count_operation`, `build_operation`, `evaluate_operation`, `toffoli_depth`, `toffoli_formula`) y a la suma de puntos de `reversible_ecc` (`division`/`multiplication` se combinan con `kaliski`). El valor por defecto sigue siendo `kaliski="restoring"` (línea base): sus circuitos, formas cerradas y tablas publicadas **no cambian**. La variante nueva calcula el mismo bit `sw` de cada iteración de Kaliski con comparadores de media cadena y, desde [#248](https://github.com/clevervi/Umbral/issues/248), usa una suma modular compacta en la acumulación; [#250](https://github.com/clevervi/Umbral/issues/250) propaga `compact=True` a la multiplicación, los productos controlados y la suma de puntos; [#254](https://github.com/clevervi/Umbral/issues/254) compacta la duplicación modular con COMP-N-SUB; [#259](https://github.com/clevervi/Umbral/issues/259) compacta la propia suma modular con COMP-N-SUB.

**Idea reversible.** En una iteración, `sw` necesita el préstamo `[v < u]` cuando `u` y `v` son impares. La línea base lo obtiene con dos sumadores completos de n bits: resta `u` de `v` (2n Toffoli), copia el préstamo a `sw` y vuelve a sumar `u` a `v` para restaurarlo (otros 2n), 4n + 2 en total con el bit de paridad. La variante `"shared"` usa el truco del complemento a uno: el acarreo de `u + ¬v` es exactamente `[u > v]`, así que basta la fase MAJ de un sumador de Cuccaro (n Toffoli) para tener el préstamo en el bit alto de `u`; se copia a `sw` y se deshace la fase MAJ (otros n) para restaurar `u` y `v`. Son **2n + 2 Toffoli** en vez de 4n + 2, con una sola ancilla `c0` para la cadena de acarreos y los mismos qubits lógicos.

**Suma modular compacta (#248).** El mismo comparador de media cadena sustituye a los dos sumadores completos (4n Toffoli) que `mod_add` usaba al final para comprobar `resultado ≥ a` y limpiar la bandera: `_comparator_gates` obtiene `[a > resultado]` con n Toffoli de ida y n de vuelta, y un CNOT toglea la bandera. `mod_add(..., compact=True)` baja de 10n + 4 a **8n + 4 Toffoli** (mismos qubits, en `p = 251` 84 → 68 Toffoli, 187 → 153 `cx`, 8 → 24 `x`), `mod_add_constant` lo hereda y `controlled_mod_add(..., compact=True)` baja de 12n + 4 a **10n + 4**. En la acumulación de Kaliski con `kaliski="shared"` se activa esa suma compacta: cada iteración baja de 28n + 11 a **24n + 11 Toffoli** (2n por el comparador de `sw` y 2n por la acumulación), con los mismos qubits. Las variantes que hacen dos pasadas ahorran **16n²** (`mod_inv`, `mod_inv_folded`, `mod_div`).

**Propagación compacta (#250, #254, #259).** `compact=True` se propaga a `mod_mul` (16n² + 4n − 4 → **12n² + n − 2**), `mod_square` (16n² + 2n − 4 → **12n² − n − 2**) y `mod_mul_constant` (10n² + 4n → **7n² + 2n**) a través de `controlled_mod_add`, `mod_double` y `mod_add_constant`; `mod_add`, `mod_sub` y `mod_add_constant` bajan a **7n + 2**, `controlled_mod_add` a **9n + 2** y `mod_double` a **3n + 2**. `mod_double` sustituye los dos sumadores de constantes sobre n + 1 bits por un COMP-N-SUB de Mukhopadhyay, Gheorghiu y Krovi (arXiv:2603.18110, §3.1): una sola resta condicional de 3(n + 1) − 1 = 3n + 2 Toffoli con el registro constante p, el signo en Z y Z limpio por el bit 0 del resultado (p impar). Ahorra n + 2 Toffoli y un qubit en la operación aislada (515 frente a 516 a 256 bits), aunque en las variantes de Kaliski el máximo de qubits lo fija otro paso y no baja. `mod_add` (#259) suma con el sumador de 2n, reduce con un COMP-N-SUB (p, suma) de 3n + 2 y limpia el signo con el comparador de media cadena de 2n: **7n + 2** Toffoli (antes 8n + 4), con los mismos qubits. Con `kaliski="shared"` se activa de forma coherente en las inversiones, los productos controlados (estándar y directo), las sumas de constante y la negación controlada de la suma de puntos.

Formas cerradas nuevas frente a la línea base: `mod_inv` 122n² + 48n → **95n² + 30n**; `mod_inv_folded` 112n² + 54n + 4 → **88n² + 35n + 2**; `mod_div` 128n² + 48n − 4 → **100n² + 29n − 2**. En la suma de puntos, `toffoli_point_addition` pasa de 616n² + 331n + 8 a **476n² + 205n + 4** con Bennett y producto estándar, de 580n² + 293n − 4 a **449n² + 182n − 2** con producto directo y Bennett, de 352n² + 227n + 8 a **272n² + 141n + 4** con producto estándar y fusión, y de 316n² + 189n − 4 a **245n² + 118n − 2** con producto directo y fusión.

**Coste declarado.** Los qubits de Kaliski y de la suma de puntos no cambian; `mod_double` aislado ahorra un qubit. Bajan los Toffoli, los `cx` y la profundidad medida. Suben las puertas `x` de Clifford (se complementan y descomplementan los bits de los operandos en cada comparación): a 256 bits, `mod_div` pasa de 55 034 a 5 114 126 `x` y `mod_inv_folded` de 46 874 a 4 202 246 `x`; los `cx` bajan de 15 732 480 a 9 437 952 en `mod_div`. En la multiplicación a 256 bits, `mod_mul` compacto pasa de 1 049 596 a 786 686 Toffoli, con 913 924 `x` frente a 8 176; `mod_add` compacto pasa de 2 564 a 1 794 Toffoli, 5 635 → 3 073 `cx` y 16 → 2 044 `x`. Son puertas Clifford y no se presentan como un ahorro de T; la tabla las cuenta de forma explícita.

Recuento exacto de qubits, Toffoli, `cx`, `x` y profundidad medida módulo el mayor primo de n bits (`kaliski_comparison_markdown(kaliski_comparison_rows())`, regenerada por un test):

| n | Variante | Kaliski | Qubits | Toffoli | CX | X | Profundidad Toffoli |
|---:|---|---|---:|---:|---:|---:|---:|
| 8 | `mod_inv` | `restoring` | 102 | 8 192 | 15 534 | 1 008 | 6 188 |
| 8 | `mod_inv` | `shared` | 102 | 6 320 | 9 054 | 5 328 | 4 380 |
| 8 | `mod_inv_folded` | `restoring` | 102 | 7 604 | 14 187 | 954 | 5 594 |
| 8 | `mod_inv_folded` | `shared` | 102 | 5 914 | 8 337 | 4 854 | 3 968 |
| 8 | `mod_div` | `restoring` | 110 | 8 572 | 16 112 | 1 066 | 6 450 |
| 8 | `mod_div` | `shared` | 110 | 6 630 | 9 240 | 5 694 | 4 579 |
| 16 | `mod_inv` | `restoring` | 198 | 32 000 | 60 106 | 2 588 | 23 889 |
| 16 | `mod_inv` | `shared` | 198 | 24 800 | 36 202 | 19 292 | 16 817 |
| 16 | `mod_inv_folded` | `restoring` | 198 | 29 540 | 54 471 | 2 424 | 21 418 |
| 16 | `mod_inv_folded` | `shared` | 198 | 23 090 | 33 057 | 17 388 | 15 096 |
| 16 | `mod_div` | `restoring` | 214 | 33 532 | 62 316 | 2 784 | 24 930 |
| 16 | `mod_div` | `shared` | 214 | 26 062 | 36 912 | 20 748 | 17 603 |
| 32 | `mod_inv` | `restoring` | 390 | 126 464 | 239 562 | 4 032 | 93 860 |
| 32 | `mod_inv` | `shared` | 390 | 98 240 | 144 522 | 76 608 | 65 892 |
| 32 | `mod_inv_folded` | `restoring` | 390 | 116 420 | 216 459 | 3 810 | 83 786 |
| 32 | `mod_inv_folded` | `shared` | 390 | 91 234 | 131 649 | 68 574 | 58 856 |
| 32 | `mod_div` | `restoring` | 422 | 132 604 | 248 792 | 4 306 | 97 986 |
| 32 | `mod_div` | `shared` | 422 | 103 326 | 147 552 | 82 710 | 68 995 |

Efecto en la estimación lógica exacta de 256 bits de [#237](https://github.com/clevervi/Umbral/issues/237) (`ecdlp_exact_estimate(256, kaliski="shared")` frente a la línea base, con 4 banderas, suma exacta, producto directo y división fusionada):

| Variante | Kaliski | Qubits lógicos | Toffoli | T (7 por Toffoli) | Toffoli / base #237 |
|---|---|---:|---:|---:|---:|
| Exacta + producto directo #237 | `restoring` | 3342 | 1,07·10¹⁰ | 7,47·10¹⁰ | 1 |
| Exacta + producto directo + Kaliski compartido #239/#248/#250/#254/#259 | `shared` | 3342 | 8,27·10⁹ | 5,79·10¹⁰ | 0,775 |

El ahorro exacto es 2 401 012 220 Toffoli (514 sumas × (71n² + 71n − 2)), el 22,49 % del total de #237, con los mismos 3342 qubits lógicos. Queda pendiente para otra entrega reutilizar la diferencia `u−v`/`v−u` también en la resta controlada y explorar el Kaliski con un bit de historia y corrección por `k` (C3 de [#239](https://github.com/clevervi/Umbral/issues/239)).

**Evidencia, por clase:**

- *Exhaustivo* ([`tests/unit/test_kaliski_shared.py`](../../tests/unit/test_kaliski_shared.py), con `BatchSimulator`): todos los `x` de todos los primos menores que 2⁸ para `mod_inv_folded` y `mod_div` con `kaliski="shared"`; todos los pares `(x, z)` y `(x, y)` para los primos menores que 2⁶; `mod_add` compacto (COMP-N-SUB) y su inversa para todos los pares de primos menores que 2⁶; `controlled_mod_add` compacto para todos los `(control, a, b)` de primos menores que 2⁶; `mod_mul`, `mod_square`, `mod_mul_constant` y `mod_double` compactos sobre los primos pequeños (la duplicación con su inversa en todos los `x < 2⁸`); la suma de puntos exacta completa sobre curvas sintéticas de 5, 7 y 13 con producto directo y división fusionada frente a `restoring`, incluidas las ancillas limpias y los casos excepcionales.
- *Muestreado:* `mod_div` y `mod_double` con casos módulo el primo de secp256k1 con `kaliski="shared"`/`compact=True`, frente al oráculo clásico; la muestra atraviesa `mod_mul` compacto, `mod_double` COMP-N-SUB y la pasada de Kaliski compacta; solo como módulo, sin claves ni curvas reales.
- *Contado:* formas cerradas de Toffoli y qubits frente al contador en primos pequeños y a 256 bits en la suma exacta completa y en la estimación lógica; operaciones compactas frente al baseline y profundidad medida hasta 32 bits; tablas regeneradas por tests.
- *Sin demostrar:* como en la línea base, la corrección de los componentes para todo n y la cota de 2n iteraciones de Kaliski no tienen prueba formal; la equivalencia de los comparadores se apoya en la identidad del complemento a uno y en la validación exhaustiva y muestreada.

## Suma de puntos controlada

[`umbral.research.reversible_ecc`](../../src/umbral/research/reversible_ecc.py) ([#134](https://github.com/clevervi/Umbral/issues/134)) suma un punto clásico P = (x₂, y₂) a un punto cuántico R = (x₁, y₁), en el sitio y controlada por un qubit c: (x, y) ← R + c·P. Es la operación que el algoritmo de Shor para curvas repite con P = 2ʲ·G y 2ʲ·Q (Proos y Zalka, arXiv:quant-ph/0301141). Sigue el algoritmo 1 de Roetteler et al. (2017) sobre la aritmética anterior:

1. x ← x − c·x₂ e y ← y − c·y₂;
2. λ ← y/x, con una inversión, una multiplicación y la descomputación de la inversa;
3. y ← y − c·λ·x, que deja y = 0;
4. x ← x + c·(3x₂ − λ²), que deja x = x₂ − x₃;
5. y ← y + c·λ·x, que deja y = y₃ + y₂;
6. λ ← λ − y/x, que borra λ porque P, R y −(R + P) están en la misma recta;
7. y ← y − c·y₂ y x ← x₂ − x si c = 1 (negación controlada con un registro auxiliar y un intercambio controlado).

Solo se controlan los pasos que cambian x e y. Con c = 0, el paso 2 calcula y₁/x₁ y el paso 6 lo borra, así que el resultado es la identidad para cualquier punto afín. Por cada suma hay cuatro inversiones (dos por división) y ocho multiplicaciones o cuadrados: 616n² + 331n + 8 Toffoli y 14n + 10 qubits. La inversión pone el 79 % de los Toffoli.

| n | Qubits | Toffoli |
|---:|---:|---:|
| 4 | 66 | 11 188 |
| 8 | 122 | 42 080 |
| 16 | 234 | 163 000 |
| 32 | 458 | 641 384 |
| 64 | 906 | 2 544 328 |
| 128 | 1802 | 10 134 920 |
| 256 | 3594 | 40 454 920 |

Toffoli y qubits no dependen de p ni del punto, solo de n. La tabla sale de las formas cerradas, que los tests comparan con el recuento del generador hasta 64 bits (clase `simulated`). A 256 bits, `count_point_addition` da lo mismo en unos 16 s: una suma controlada son 4,0·10⁷ Toffoli, 7,7·10⁷ `cx` y 3594 qubits.

Con la [división fusionada](#inversión-optimizada-corrección-plegada-y-división-fusionada) (`division="fused"`, [#142](https://github.com/clevervi/Umbral/issues/142)), la tabla anterior se queda como línea base y esta va al lado, también por formas cerradas comprobadas hasta 64 bits:

| n | Qubits (Bennett) | Toffoli (Bennett) | Qubits (fusionada) | Toffoli (fusionada) | Cociente de Toffoli |
|---:|---:|---:|---:|---:|---:|
| 4 | 66 | 11 188 | 61 | 6 548 | 0,585 |
| 8 | 122 | 42 080 | 113 | 24 352 | 0,579 |
| 16 | 234 | 163 000 | 217 | 93 752 | 0,575 |
| 32 | 458 | 641 384 | 425 | 367 720 | 0,573 |
| 64 | 906 | 2 544 328 | 841 | 1 456 328 | 0,572 |
| 128 | 1802 | 10 134 920 | 1673 | 5 796 232 | 0,572 |
| 256 | 3594 | 40 454 920 | 3337 | 23 126 792 | 0,572 |

Profundidad Toffoli medida de la suma completa (`division_depth_markdown()`):

| n | Profundidad (Bennett) | Profundidad (fusionada) | Cociente |
|---:|---:|---:|---:|
| 8 | 33 068 | 19 348 | 0,585 |
| 16 | 126 504 | 73 484 | 0,581 |
| 32 | 494 660 | 286 204 | 0,579 |

### Validación

[`tests/unit/test_reversible_ecc.py`](../../tests/unit/test_reversible_ecc.py) compara la suma con la ley de grupo de [`EllipticCurve`](ecdlp-toy.md#curvas-sintéticas-y-ley-de-grupo):

- **Exhaustiva** en curvas sintéticas sobre F_5, F_11, F_13 y F_17: todo par de puntos afines, con c = 0 (identidad) y con c = 1 en los pares no excepcionales.
- **Por muestras**: 12 pares no excepcionales en curvas sintéticas sobre F_p con p = 17, 31, 61, 127 y 251.
- **256 bits**: una curva sintética que pasa por dos puntos al azar (a y b se despejan de ellos), módulo 2²⁵⁶ − 189. El resultado coincide con la regla de la cuerda y está en la curva. No es secp256k1 ni ninguna curva real. La suma de 256 bits tarda unos 25 s en el simulador de bits.
- **Recuento**: el contador coincide con `count_ops` del circuito para p = 5, 13 y 31, y con las formas cerradas hasta 64 bits.
- **División fusionada**: la comparación exhaustiva con la línea base está en [Inversión optimizada](#inversión-optimizada-corrección-plegada-y-división-fusionada).

### Casos excepcionales

La regla de la cuerda no vale si x₁ = x₂ (R = ±P), si x₃ = x₂ (R = −2P) ni con el punto del infinito, que no tiene coordenadas afines. Roetteler et al. los descartan porque en una curva de 256 bits su probabilidad es despreciable. En curvas diminutas no lo es. Esta sección dice qué hace la suma en cada caso, demuestra cotas de su fracción ([#141](https://github.com/clevervi/Umbral/issues/141)) y separa lo demostrado de lo probado y de lo muestreado. Cada afirmación lleva su clase: **demostrado**, **exhaustivo** (todas las entradas de un tamaño), **muestreado** o **sin demostrar**.

La primera tabla, que se conserva tal como se publicó en [#134](https://github.com/clevervi/Umbral/issues/134), mide con la ley de grupo clásica qué fracción de los caminos (a, b) del algoritmo de Shor tiene alguna suma activa excepcional. El registro empieza en un múltiplo s·G y Q = k·G, con s y k sacados de la semilla 41, y t = n + 1 qubits por exponente (`exceptional_rows`). Desde n = 6 es una **muestra** de 4096 caminos:

| n | p | r | t | Caminos | Excepcionales | Fracción |
|---:|---:|---:|---:|---|---:|---:|
| 4 | 13 | 17 | 5 | 1024 (todos) | 574 | 0,5605 |
| 5 | 31 | 37 | 6 | 4096 (todos) | 1232 | 0,3008 |
| 6 | 61 | 61 | 7 | 4096 (muestra) | 905 | 0,2209 |
| 7 | 127 | 137 | 8 | 4096 (muestra) | 481 | 0,1174 |
| 8 | 251 | 281 | 9 | 4096 (muestra) | 244 | 0,0596 |
| 9 | 509 | 479 | 10 | 4096 (muestra) | 161 | 0,0393 |
| 10 | 1021 | 1013 | 11 | 4096 (muestra) | 116 | 0,0283 |
| 11 | 2039 | 2063 | 12 | 4096 (muestra) | 39 | 0,0095 |
| 12 | 4093 | 4013 | 13 | 4096 (muestra) | 28 | 0,0068 |
| 13 | 8191 | 8221 | 14 | 4096 (muestra) | 8 | 0,0020 |
| 14 | 16381 | 16217 | 15 | 4096 (muestra) | 5 | 0,0012 |
| 15 | 32749 | 32401 | 16 | 4096 (muestra) | 3 | 0,0007 |
| 16 | 65521 | 65699 | 17 | 4096 (muestra) | 1 | 0,0002 |

La fracción cae de 0,56 con n = 4 a 0,0002 con n = 16. Las últimas filas tienen muy pocas cuentas (una sola con n = 16), así que no sirven para extrapolar. La fracción exacta y las cotas de abajo las sustituyen como resultado; la tabla se deja como registro de lo que se midió.

#### Modelo

G tiene orden primo r y Q = k·G con k ∈ [1, r). Las 2t sumas añaden wᵢ·G con wᵢ = 2ⁱ (bit i de a) y luego wₜ₊ᵢ = k·2ⁱ (bit i de b), todos ≢ 0 mod r. En el camino (a, b), antes de la suma i el registro ideal vale σᵢ·G con σᵢ = s + (suma de cⱼ·wⱼ para j < i) mod r. Como dos puntos afines tienen la misma x solo si son iguales u opuestos, la suma activa i es excepcional **si y solo si σᵢ ∈ Xᵢ = {0, wᵢ, −wᵢ, −2wᵢ}** (infinito, R = P, R = −P y R = −2P) (**demostrado**).

#### Qué hace la suma en cada caso excepcional

Con c = 1, siguiendo los siete pasos del algoritmo (**demostrado** algebraicamente, y **exhaustivo** en el simulador de bits para todos los puntos P de una curva sintética por primo, p de 5 a 31: 130 casos R = P, 130 R = −P y 128 R = −2P):

| Caso | Salida (x, y) | Ancillas | Resultado correcto |
|---|---|---|---|
| R = P | (−2x₂, −y₂) | limpias | 2P: la salida es incorrecta |
| R = −P | (−2x₂, −3y₂) | λ sucio salvo si x₂ = 0 | el infinito, que no se puede representar |
| R = −2P | (x₂, −y₂) = −P | λ sucio salvo si λ = 0 | −P: la salida es correcta, pero deja basura |
| R = O | — | — | inalcanzable (lema A) |

Con R = −2P, el paso 6 debería borrar λ con y/x, pero en ese momento x = y = 0, y la inversa de 0 vale 0 por convención. El valor exacto que queda en λ es una biyección de la pendiente debida al reetiquetado de `mod_double`, no siempre ±λ, y no se ha caracterizado (**sin demostrar**, sin efecto en las cotas). Con c = 0 la suma es la identidad para todo punto afín, porque λ = y/x se calcula y se borra con la misma convención (**exhaustivo** para p ≤ 17, en la validación de arriba).

#### Demostración de las cotas

**Lema A (estados alcanzables).** Si s ≢ 0, σ solo puede valer 0 justo después de una suma con σ = −wᵢ, que ya es excepcional. El infinito nunca aparece en un camino bueno, y por eso el registro afín no necesita representarlo. Empezar en el infinito (s = 0) haría excepcional la primera suma en la mitad de los caminos. Empezar en s·G no cambia el resultado de Shor: el estado final es Σ |a, b⟩ |(s + a + kb)·G⟩, y s solo reetiqueta la base del registro de punto (**demostrado**).

**Lema B (reversibilidad).** El circuito solo usa `x`, `cx` y `ccx`, así que es una permutación de la base para cualquier entrada, incluidas las excepcionales y las ancillas sucias. Las excepciones nunca rompen la unitariedad: rompen la promesa de ancillas a 0 y salida R + P (**demostrado**).

**Lema C (aislamiento).** Cada camino (a, b) es un estado de la base que evoluciona por separado. Un camino malo ensucia sus propias ancillas, y las sumas siguientes las reutilizan como si valieran 0, pero no toca los caminos buenos. Hasta su primera suma excepcional, el registro real coincide con el ideal. Por tanto un camino es malo si y solo si existe una suma i con cᵢ = 1 y σᵢ ∈ Xᵢ (**demostrado**).

**Lema D (fidelidad).** Sea ε la fracción de caminos malos. El registro de control no cambia, y en un camino bueno el estado final, con las ancillas, es el ideal. Así ⟨ψ_ideal|ψ_real⟩ ≥ 1 − ε, con igualdad salvo que algún camino malo acabe por casualidad en el estado ideal. La distancia de traza es como mucho √(1 − (1 − ε)²) ≤ √(2ε), y esa es la mayor diferencia posible en la probabilidad de éxito de Shor o de cualquier otra medida. Con la QFT semiclásica vale lo mismo por el principio de medida diferida (**demostrado**).

**Cota por suma.** La suma i es excepcional con probabilidad ½·P[σᵢ ∈ Xᵢ]:

- *Fase de a.* σᵢ = s + A con A uniforme en [0, 2ⁱ). La probabilidad es Nᵢ(s)/2ⁱ, con Nᵢ(s) el número de A del intervalo con s + A ∈ Xᵢ, que es ≤ 4⌈2ⁱ/r⌉. Solo puede ser no nula si s ∈ (−3·2ⁱ, 2ⁱ] mod r. En las primeras sumas puede valer ½ o ¼ si s es pequeño: con s = 1, ε ≥ ½, y con s = 2, ε ≥ ¼, que explica el 0,24 que se observa empezando en 2·G (**demostrado**).
- *Fase de b.* a ya es uniforme en [0, 2ᵗ), así que cada residuo de σ tiene probabilidad ≤ ⌈2ᵗ/r⌉/2ᵗ, y la suma aporta ≤ 2⌈2ᵗ/r⌉/2ᵗ para cualquier s (**demostrado**).

**Cota acumulada con s fijo.** Por la cota de la unión, ε(s) ≤ B(s) = (suma de Nᵢ(s)/2ⁱ⁺¹ para i de 0 a t − 1) + 2t·⌈2ᵗ/r⌉/2ᵗ. `exceptional_bound` la calcula exactamente en O(t) si se conoce r, así que sirve para **certificar** un s concreto (**demostrado**).

**Cota acumulada con s aleatorio.** Si s es uniforme en [1, r), cada σᵢ, condicionado a los bits anteriores, es uniforme en r − 1 residuos, así que cada una de las 2t sumas es excepcional con probabilidad ≤ ½·4/(r − 1) y

**E_s[ε] ≤ 4t/(r − 1)** (**demostrado**; `average_exceptional_bound`).

Por Markov, la probabilidad de sacar un s con ε(s) > δ es ≤ 4t/((r − 1)·δ). No hay cota uniforme en s: en todos los s, con n de 4 a 9, el peor deja más de la mitad de los caminos excepcionales (**exhaustivo**). Por eso la cota exige un s aleatorio o certificado con B(s).

**A 256 bits.** Si G genera una curva de orden primo sobre el mayor primo de 256 bits, por Hasse r ≥ (⌊√p⌋ − 1)², y E_s[ε] ≤ 4·257/(r − 1) < 2⁻²⁴⁵ (`average_exceptional_bound_bits`). Por el lema D y la desigualdad de Jensen, la pérdida media de probabilidad de éxito es menor que 2⁻¹²². Es una cota con sus hipótesis escritas, no una extrapolación de la muestra. Lo que queda **sin demostrar** es que una curva sintética concreta de 256 bits tenga orden primo: aquí no se pueden contar sus puntos, porque `cardinality` cuesta O(p).

La cota es del mismo orden que la pérdida de fidelidad de unos 4n/p que estiman Proos y Zalka (arXiv:quant-ph/0301141), y que Roetteler et al. (2017, §4.2) también usan con un punto inicial aleatorio no nulo. Su argumento para R = −P es por analogía, y R = −2P no aparece en él. Aquí los cuatro casos están demostrados.

#### Fracción exacta

`exceptional_fraction_exact` calcula ε exactamente, como fracción, con programación dinámica sobre σ mod r: en cada suma, la mitad de la masa se queda (c = 0) y la otra mitad avanza wᵢ, salvo la que está en Xᵢ, que se cuenta como mala. Equivale a recorrer los 4^t caminos, pero cuesta O(t·r). Los tests comprueban que coincide con `exceptional_paths` recorriendo todos los caminos para todo s con n = 4 y 5, y que ε(s) ≤ B(s) para todo s y la media ≤ 4t/(r − 1) con n de 4 a 9 (**exhaustivo**). Para las mismas instancias de la tabla de arriba (`exact_exceptional_markdown(exact_exceptional_rows(range(4, 17)))`; la cota media es para s aleatorio, no para el s de la fila, y las cotas mayores que 1 se muestran como 1):

| n | r | t | s | Fracción exacta | Cota B(s) | Cota media 4t/(r - 1) |
|---:|---:|---:|---:|---:|---:|---:|
| 4 | 17 | 5 | 11 | 0,560547 | 1,000000 | 1,000000 |
| 5 | 37 | 6 | 24 | 0,300781 | 0,531250 | 0,666667 |
| 6 | 61 | 7 | 17 | 0,223572 | 0,421875 | 0,466667 |
| 7 | 137 | 8 | 112 | 0,122177 | 0,203125 | 0,235294 |
| 8 | 281 | 9 | 182 | 0,056507 | 0,093750 | 0,128571 |
| 9 | 479 | 10 | 137 | 0,035863 | 0,070312 | 0,083682 |
| 10 | 1013 | 11 | 885 | 0,027768 | 0,049805 | 0,043478 |
| 11 | 2063 | 12 | 964 | 0,009828 | 0,014648 | 0,023278 |
| 12 | 4013 | 13 | 467 | 0,005549 | 0,011963 | 0,012961 |
| 13 | 8221 | 14 | 5761 | 0,003199 | 0,004639 | 0,006813 |
| 14 | 16217 | 15 | 10103 | 0,001695 | 0,003357 | 0,003700 |
| 15 | 32401 | 16 | 22758 | 0,000884 | 0,001770 | 0,001975 |
| 16 | 65699 | 17 | 8835 | 0,000385 | 0,000610 | 0,001035 |

Con n = 16 la fracción exacta es 0,000385, casi el doble del 0,0002 de la muestra. ε·r crece con t, aproximadamente como 1,5t a 1,7t, como prevé la cota. No es 1/r con una constante fija.

#### Exacta frente a aproximada

La suma es exacta en las entradas no excepcionales. La construcción de [`point_add_constant`](../../src/umbral/research/reversible_ecc.py) es **aproximada con error acotado**: fidelidad ≥ 1 − ε, con E_s[ε] ≤ 4t/(r − 1) si el registro empieza en un múltiplo aleatorio de G. Una construcción exacta trata las excepciones dentro del circuito; la sección [Suma exacta con ancillas limpias](#suma-exacta-con-ancillas-limpias-223) da la elegida en [#223](https://github.com/clevervi/Umbral/issues/223), que no cambia las tablas de recursos anteriores.

### Suma exacta con ancillas limpias (#223)

[`umbral.research.reversible_ecc`](../../src/umbral/research/reversible_ecc.py) añade `point_add_complete` y sus envoltorios `build_point_addition_complete`, `count_point_addition_complete`, `evaluate_point_addition_complete(_batch)` y `point_addition_complete_depth`. Implementa exactamente

$$|c\rangle|R\rangle|0\rangle \longrightarrow |c\rangle|R + c\,P\rangle|0\rangle$$

para todos los puntos válidos de la curva, incluido el infinito, y ambos valores de `c`. La representación es `(infinity, x, y)`: el infinito es `infinity = 1, x = y = 0`; un punto afín es `infinity = 0` con `(x, y)` en la curva. El punto `P = (x_P, y_P)` es clásico, como en las sumas `2^j G` y `2^j Q` de Shor.

**Arquitectura elegida y comparación.** Se evaluaron dos alternativas. (1) Fórmulas proyectivas completas (Renes, Costello y Batina, EUROCRYPT 2016): evitan las excepciones y la inversión, pero cambian la representación a coordenadas proyectivas no canónicas; para seguir usando la representación afín del registro de Shor haría falta normalizar (`Z = 1`) o aceptar un espacio de estados no canónico, y además cada suma incorpora varias multiplicaciones que en la aritmética actual cuestan ~16n² Toffoli cada una. (2) Detección reversible de excepciones sobre la suma afín existente: como `P` es clásico, las excepciones válidas son solo los puntos fijos `P`, `−P`, `−2P` y el infinito. Se comparan las coordenadas con esos puntos usando banderas reversibles, se ejecuta una sola vez la suma genérica, se aplican correcciones controladas por las banderas para la salida y para el λ que queda sucio (incluido el factor `2^{-(n-1)}` que introduce la inversa de `mod_mul`), y se descomputan las banderas comprobando el punto de salida, porque la traslación por `P` es una biyección. El coste añadido es **lineal**: `k` banderas (`k ≤ 4`, las que realmente necesitan corrección más la del infinito), `8n + 4` Toffoli por bandera y un qubit `infinity` adicional; es la opción elegida para la suma de punto clásico en Shor. La alternativa proyectiva queda sin implementar y sin recuento propio en este issue.

**Casos cubiertos** (todos exactos, con ancillas limpias): `c = 0` deja cualquier punto válido igual; `c = 1` hace `O → P`, `P → 2P`, `−P → O`, `−2P → −P` y la cuerda/tangente para el resto. El cociente `y/x` con denominador nulo se define como 0 como antes, pero su efecto residual se corrige exactamente. No se usa la probabilidad de que aparezcan excepciones: el circuito es correcto aunque ocurran, y se prueba así en campos pequeños.

**Recursos.** El recuento exacto de `count_point_addition_complete` para un punto y un primo dados es

- Toffoli: `T_base(n, división) + k·(8n + 4)`;
- qubits: `Q_base(n, división) + 1 + k`;

con `T_base`/`Q_base` de la tabla anterior (`616n² + 331n + 8` / `14n + 10` con Bennett, `352n² + 227n + 8` / `13n + 9` con la división fusionada) y `k ≤ 4`. A 256 bits, con `k = 4`, el límite superior es **40 463 128 Toffoli y 3599 qubits** con Bennett y **23 135 000 Toffoli y 3342 qubits** con la división fusionada; el sobrecoste sobre la suma aproximada es de 8208 Toffoli y 5 qubits, frente a las multiplicaciones extra de las fórmulas proyectivas. Son recuentos `simulated` del generador de circuitos; la profundidad medida hasta 31 bits y el T-count/T-depth a 256 bits no se han calculado todavía (el T-count con 7 T por Toffoli es una estimación, no una síntesis).

**Evidencia.** *Exhaustiva* en todas las curvas no singulares sobre F_5 y F_7 (todo par `(a, b)`, todo punto `P` y todo estado `R`, incluido el infinito, con `c = 0` y `c = 1`), y en curvas sintéticas de 7, 11, 13 y 17 bits con todos sus puntos y ambas divisiones; *muestreada* a 8 bits (p = 251); inversa restauradora comprobada en todos los estados válidos de p = 11 y 13. El oráculo es la ley de grupo clásica de `EllipticCurve`, independiente del circuito. La limpieza de ancillas y la correspondencia circuito/contador se comprueban en `tests/unit/test_reversible_ecc_complete.py`. La unidad de todo el espacio de bits (incluidos estados fuera de la curva) es la de una permutación de puertas `x`/`cx`/`ccx`; la garantía de ancillas limpias se enuncia para el subespacio de estados válidos de la curva. La integración de esta suma exacta en el circuito de Shor y en las tablas de recursos de 256 bits es trabajo posterior.

#### Lo que queda sin demostrar

- **Corrección a nivel de puertas para todo n.** La secuencia de siete pasos está demostrada algebraicamente, pero que el circuito implemente cada operación modular para todo n solo está probado exhaustivamente para p ≤ 31 (aritmética) y p ≤ 17 (suma de puntos), y muestreado hasta 256 bits. La cota de 2n iteraciones de Kaliski es un teorema conocido, pero su implementación concreta no tiene prueba formal. Todas las cotas de esta sección suponen que esa corrección vale.
- **Orden de una curva de 256 bits.** Las cotas se enuncian en función de r = ord(G); aquí no se instancia ninguna curva de 256 bits de orden conocido.
- **Valor sucio de λ** en los casos R = −P y R = −2P de `point_add_constant` (ver arriba); `point_add_complete` lo limpia en el subespacio válido.

### Producto controlado directo (#233)

`_controlled_product` calculaba el producto `a·b` (o `a²`) en un registro temporal, lo sumaba al destino controlado por `c`, y descomputaba el producto: dos multiplicaciones modulares por cada producto controlado. La variante `multiplication="direct"` (base `multiplication="standard"`, sin cambios) evita ese doble cálculo:

1. copia `c·a` en un temporal de `n + 1` qubits con `n` Toffoli;
2. para cada bit `b_i` (o `a_i` si es un cuadrado), suma `b_i·2^i·(c·a)` al destino con `controlled_mod_add` y duplica el temporal con `mod_double`, de LSB a MSB;
3. deshace los `n - 1` dobles con `mod_double(inverse=True)` y borra la copia controlada.

El resultado es exactamente `target ← target ± c·a·b mod p` (también `a²`), con el temporal limpio; para la inversa se aplica el signo contrario. Los tres productos controlados de la suma de puntos (`lam·x`, `lam²`, `lam·x`) pasan de `32n² + 20n - 4` / `32n² + 16n - 4` Toffoli cada uno a `20n² + 6n - 8`. La suma exacta completa pasa de `616n² + 331n + 8` (Bennett) / `352n² + 227n + 8` (fusionada) a `580n² + 293n - 4` / `316n² + 189n - 4`, más el sobrecoste de las banderas de #223 (`k(8n+4)` Toffoli y `1+k` qubits). Los qubits no cambian: el temporal del producto directo también tiene `n+1` qubits.

| Variante | Qubits | Toffoli estándar | Toffoli directo | Ahorro | Profundidad estándar → directa (p = 31) |
|---|---:|---:|---:|---:|---:|
| Completa, Bennett, k=4, n=256 | 3599 | 40 463 128 | **38 094 092** | 5,9 % | — |
| Completa, fusionada, k=4, n=256 | 3342 | 23 135 000 | **20 765 964** | 10,2 % | — |
| Completa, Bennett, p = 13 | 71 | 11 332 | 10 592 | 6,5 % | 9139 → 8463 |
| Completa, fusionada, p = 13 | 66 | 6692 | 5952 | 11,1 % | 5479 → 4809 |
| Completa, Bennett, p = 31 | 85 | 17 239 | 16 137 | 6,4 % | 13 776 → 12 785 |
| Completa, fusionada, p = 31 | 79 | 10 119 | 9017 | 10,9 % | 8198 → 7213 |

**Evidencia.** *Demostrado* algebraicamente: la rutina directa implementa la suma de los términos `b_i·2^i·(c·a)` y restaura el temporal. *Exhaustivo*: todas las curvas no singulares sobre F_5 y F_7 y curvas sintéticas de 7, 11 y 13 bits con todos los puntos, `P`, `c = 0, 1` y la inversa, comparado con la ley de grupo clásica y con la línea base; *muestreado*: un caso de 256 bits con `BatchSimulator` y el contador exacto. El ahorro de Toffoli es `36n² + 38n + 12`; los qubits de la suma completa no cambian. La profundidad baja también en los tamaños medidos (hasta 31 bits); a 256 bits no se ha medido la profundidad. El método aplica a cualquier primo de `n` bits, incluido `secp256k1`; la validación específica sobre los puntos de `secp256k1` está en #231. Tests: [`tests/unit/test_direct_controlled_product.py`](../../tests/unit/test_direct_controlled_product.py).

### Estimación lógica con suma exacta y producto directo (#237)

`ecdlp_exact_estimate` usa la suma exacta de #223 (`+1` qubit de infinito y `k ≤ 4` banderas; por defecto la cota superior 4) y el producto elegido de #233. Mantiene la convención de #47: `2(n + 1)` sumas controladas, QFT semiclásica de un solo qubit de control (supuesta, no construida todavía en la IR) y `7` T por Toffoli. Las tablas anteriores de #47/#142/#225 se conservan sin cambios; esta es una versión nueva.

| n | Sumas de puntos | Qubits lógicos | Toffoli | T (7 por Toffoli) |
|---:|---:|---:|---:|---:|
| 8 | 18 | 118 | 3,96·10⁵ | 2,77·10⁶ |
| 16 | 34 | 222 | 2,87·10⁶ | 2,01·10⁷ |
| 32 | 66 | 430 | 2,18·10⁷ | 1,53·10⁸ |
| 64 | 130 | 846 | 1,70·10⁸ | 1,19·10⁹ |
| 128 | 258 | 1678 | 1,34·10⁹ | 9,40·10⁹ |
| 192 | 386 | 2510 | 4,51·10⁹ | 3,16·10¹⁰ |
| 256 | 514 | 3342 | 1,07·10¹⁰ | 7,47·10¹⁰ |

A 256 bits, frente a la línea base y a las variantes exactas:

| Variante | División | Producto | Banderas | Qubits lógicos | Toffoli | T | Toffoli / fusionada #142 |
|---|---|---|---:|---:|---:|---:|---:|
| Línea base #47 | `bennett` | `standard` | — | 3594 | 2,08·10¹⁰ | 1,46·10¹¹ | 1,75 |
| Fusionada #142 | `fused` | `standard` | — | 3337 | 1,19·10¹⁰ | 8,32·10¹⁰ | 1 |
| Exacta + producto directo #223/#233 | `fused` | `direct` | 4 | 3342 | 1,07·10¹⁰ | 7,47·10¹⁰ | 0,90 |
| Exacta, producto estándar, fusionada | `fused` | `standard` | 4 | 3342 | 1,19·10¹⁰ | 8,32·10¹⁰ | 1,00 |
| Exacta + producto directo, Bennett | `bennett` | `direct` | 4 | 3599 | 1,96·10¹⁰ | 1,37·10¹¹ | 1,65 |

La estimación exacta fusionada con producto directo reduce el Toffoli lógico de la línea base en un factor ~1,95 y el de la suma fusionada aproximada en ~10 %, y sigue siendo `simulated` (fórmulas exactas contrastadas con el generador de la suma completa; no es un circuito Shor de 256 bits simulado). El supuesto de QFT semiclásica, la ausencia de QEC/fábricas y la corrección exacta de los caminos excepcionales en el algoritmo completo siguen siendo límites separados.

## Validación de la aritmética

[`tests/unit/test_reversible_arithmetic.py`](../../tests/unit/test_reversible_arithmetic.py) compara cada operación con el resultado clásico:

- **Exhaustiva**: todas las entradas en [0, p) (y el control a 0 y a 1) para los primos de 3 a 31, de 2 a 5 bits. Las variantes de [#142](https://github.com/clevervi/Umbral/issues/142) tienen su propia prueba exhaustiva, más amplia, con el simulador por lotes.
- **Por muestras**: 40 entradas, con 0 y p − 1 incluidos, para p = 61, 127 y 251 (6, 7 y 8 bits), y 4 para cada uno de los cuatro primos de 256 bits (cada variante de la inversión, que tarda unos 5 s, solo con el primo de secp256k1 y una entrada).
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

Una multiplicación modular de 256 bits cuesta 1,05·10⁶ Toffoli y 1284 qubits con esta construcción. La inversión modular cuesta unas 7,6 multiplicaciones y domina el coste de la [suma de puntos](#suma-de-puntos-controlada), como en Roetteler et al. (2017). El algoritmo de Shor hace unas 2n sumas de puntos. El total, y su comparación con las estimaciones publicadas, está en [El algoritmo de Shor completo hasta 256 bits](#el-algoritmo-de-shor-completo-hasta-256-bits).

## El algoritmo de Shor completo hasta 256 bits

[`umbral.research.ecdlp_estimates`](../../src/umbral/research/ecdlp_estimates.py) ([#47](https://github.com/clevervi/Umbral/issues/47)) junta la suma de puntos en el algoritmo de Shor para el ECDLP. Supuestos, todos declarados:

- **2(n + 1) sumas de puntos controladas**, con t = n + 1 qubits por exponente, porque por la cota de Hasse el orden del grupo es menor que 2ⁿ⁺¹. Roetteler et al. cuentan 2n.
- **QFT semiclásica** (Griffiths y Niu, *PRL* 76, 3228, 1996): un solo qubit de control que se mide y se reutiliza, así que los qubits lógicos son los de una suma de puntos, 14n + 10. Las rotaciones de la QFT semiclásica son de un qubit y no añaden Toffoli.
- **Sin casos excepcionales en los recuentos.** El registro empieza en un múltiplo s·G con s aleatorio, y entonces la fracción media de caminos con alguna suma excepcional es como mucho 4t/(r − 1), menos de 2⁻²⁴⁵ a 256 bits si el orden de G es primo. La pérdida de probabilidad de éxito es como mucho √(2ε) ([Demostración de las cotas](#demostración-de-las-cotas)).
- **7 T por Toffoli** (Amy, Maslov, Mosca y Roetteler, *IEEE TCAD* 32(6), 2013); con medidas y corrección clásica bastan 4 (Jones, *PRA* 87, 022328, 2013).

Los recuentos son exactos para esta construcción (`simulated`): salen de la forma cerrada de la suma de puntos, que los tests comparan con el generador de circuitos.

| n | Sumas de puntos | Qubits lógicos | Toffoli | T (7 por Toffoli) |
|---:|---:|---:|---:|---:|
| 8 | 18 | 122 | 7,57·10⁵ | 5,30·10⁶ |
| 16 | 34 | 234 | 5,54·10⁶ | 3,88·10⁷ |
| 32 | 66 | 458 | 4,23·10⁷ | 2,96·10⁸ |
| 64 | 130 | 906 | 3,31·10⁸ | 2,32·10⁹ |
| 128 | 258 | 1802 | 2,61·10⁹ | 1,83·10¹⁰ |
| 192 | 386 | 2698 | 8,79·10⁹ | 6,15·10¹⁰ |
| 256 | 514 | 3594 | 2,08·10¹⁰ | 1,46·10¹¹ |

Con la [división fusionada](#inversión-optimizada-corrección-plegada-y-división-fusionada) ([#142](https://github.com/clevervi/Umbral/issues/142)), con los mismos supuestos y 13n + 9 qubits lógicos (`ecdlp_rows(division="fused")`):

| n | Sumas de puntos | Qubits lógicos | Toffoli | T (7 por Toffoli) |
|---:|---:|---:|---:|---:|
| 8 | 18 | 113 | 4,38·10⁵ | 3,07·10⁶ |
| 16 | 34 | 217 | 3,19·10⁶ | 2,23·10⁷ |
| 32 | 66 | 425 | 2,43·10⁷ | 1,70·10⁸ |
| 64 | 130 | 841 | 1,89·10⁸ | 1,33·10⁹ |
| 128 | 258 | 1673 | 1,50·10⁹ | 1,05·10¹⁰ |
| 192 | 386 | 2505 | 5,03·10⁹ | 3,52·10¹⁰ |
| 256 | 514 | 3337 | 1,19·10¹⁰ | 8,32·10¹⁰ |

### Por componente, frente a Roetteler et al. (2017)

A 256 bits, con las fórmulas de la tabla 1 y del §5 de Roetteler, Naehrig, Svore y Lauter (arXiv:1706.06752, `published`):

| Operación | Toffoli UMBRAL | Toffoli RNSL | Cociente | Qubits UMBRAL | Qubits RNSL |
|---|---:|---:|---:|---:|---:|
| Multiplicación modular | 1,05·10⁶ | 6,67·10⁶ | 6,4 | 1284 | 1284 |
| Cuadrado modular | 1,05·10⁶ | 6,67·10⁶ | 6,4 | 1028 | 1029 |
| Inversión modular | 8,01·10⁶ | 1,68·10⁷ | 2,1 | 3078 | 1817 |
| Suma de puntos controlada | 4,05·10⁷ | 2,51·10⁸ | 6,2 | 3594 | 2330 |

Con los mismos qubits en la multiplicación (5n + 4), UMBRAL usa unas seis veces menos Toffoli. La diferencia está en los sumadores de constantes: los de Roetteler et al. no usan ancillas y cuestan O(n log n) Toffoli, y los de UMBRAL cargan la constante en n ancillas y cuestan 2n. En la inversión, UMBRAL gasta el doble de Toffoli por el esquema de Bennett y 1,7 veces más qubits por los 4n bits de historia, que Roetteler et al. reducen. En la suma de puntos completa queda en 6,2 veces menos Toffoli y 1,5 veces más qubits.

### Frente a las estimaciones publicadas

| Trabajo | Estado | Qubits lógicos | Toffoli | Toffoli de UMBRAL / publicado |
|---|---|---:|---:|---:|
| UMBRAL, aritmética reversible (este trabajo) | `simulated` | 3594 | 2,08·10¹⁰ | 1 |
| UMBRAL, con la división fusionada (#142) | `simulated` | 3337 | 1,19·10¹⁰ | — |
| Roetteler, Naehrig, Svore y Lauter (2017), arXiv:1706.06752 | revisado | 2330 | 1,26·10¹¹ | 0,17 |
| Litinski (2023), arXiv:2306.08585 | preprint | 6000 | 1,09·10⁸ | 191 |
| Babbush et al. (2026), arXiv:2603.28846; PRX Quantum 7, 031001 | revisado | 1450 | 7,00·10⁷ | 297 |
| Babbush et al. (2026), arXiv:2603.28846; PRX Quantum 7, 031001 | revisado | 1200 | 9,00·10⁷ | 231 |
| Chevignard, Fouque y Schrottenloher (2026), IACR ePrint 2026/280 | revisado | 1193 | 1,19·10¹³ | 0,0017 |
| Luo et al. (2026), arXiv:2607.13816 | preprint | 835 | 1,98·10⁹ | 11 |
| Häner et al. (2026), arXiv:2609.05625 | preprint | 1450 | 4,00·10⁷ | 520 |

La última columna compara siempre la línea base. La división fusionada multiplica los Toffoli de UMBRAL por 0,57 y los qubits por 0,93, y no cambia el orden de magnitud de ninguna comparación: sigue unas 110 veces por encima de Litinski (2023) y unas 300 por encima de Häner et al. (2026). UMBRAL queda seis veces por debajo de Roetteler et al. en Toffoli y entre 190 y 520 veces por encima de Litinski (2023), Babbush et al. (2026) y Häner et al. (2026), que usan ventanas, aritmética mucho más optimizada y, en el caso de Babbush et al., circuitos no publicados. Luo et al. (2026) queda 11 veces por debajo con solo 835 qubits. Chevignard, Fouque y Schrottenloher (2026) apuestan por el extremo contrario: menos qubits a costa de muchos más Toffoli. Los qubits lógicos de UMBRAL (3594) son los más altos de la tabla salvo los 6000 de Litinski.

**Lo que esto significa.** Es la primera estimación de UMBRAL para el ECDLP de 256 bits que sale de circuitos construidos y validados, y no de fórmulas ajenas: la misma función que cuenta las puertas construye el circuito que se compara con la ley de grupo clásica. No acerca ningún ataque a una curva real. Con el [modelo de código de superficie](secp256k1-gap.md#4-de-qubits-lógicos-a-físicos-modelo-de-código-de-superficie-estimated) (p_L por ciclo) y una tasa de error física uniforme supuesta de 10⁻³, esta carga pediría unos 1,10·10⁷ qubits físicos durante unos 7,5 días (`estimated`), frente a los 156 qubits de `ibm_marrakesh` y las unas 120 `cz` con señal medidas en QPU.

## En QPU: evaluación parcial ([#135](https://github.com/clevervi/Umbral/issues/135))

Ningún sumador modular de esta biblioteca cabe tal cual en el límite práctico de la QPU. Con todos los qubits medidos, el adaptador de IBM (OpenQASM 2, optimización 1, semilla 0) y el `FakeMarrakesh` del SDK (clase `simulated`):

| Operación | p (n) | Qubits | Toffoli | CX | `cz` tras transpilar |
|---|---|---:|---:|---:|---:|
| `add` (entera) | n = 2 | 5 | 4 | 8 | 53 |
| `mod_double` | 3 (2) | 8 | 12 | 30 | 195 |
| `mod_add` | 3 (2) | 10 | 24 | 57 | 396 |
| `mod_add_constant` | 3 (2) | 10 | 24 | 57 | 411 |
| `controlled_mod_add` | 3 (2) | 13 | 28 | 57 | 492 |
| `mod_add` | 5 (3) | 13 | 34 | 77 | ~590 |

`mod_add` son 10n + 4 Toffoli: con n = 2 ya son al menos 144 CNOT antes de rutar, y 10 qubits superan la etapa de 8. La ejecución 8 ([#91](https://github.com/clevervi/Umbral/issues/91)) perdió la señal en un circuito de 108 `cz`.

**Evaluación parcial.** [`umbral.research.reversible_pieces`](../../src/umbral/research/reversible_pieces.py) obtiene versiones más cortas **del mismo circuito**: propaga por las puertas los valores clásicos conocidos (ancillas a 0, bit alto de los registros de n + 1 qubits a 0 por contrato, constantes cargadas con `x`). Un control conocido a 0 elimina la puerta, uno conocido a 1 se quita y una puerta sin controles desconocidos se resuelve en clásico. El lema de la documentación del módulo, demostrado por inducción sobre las puertas, dice que el circuito plegado aplica la misma permutación de la base que el literal en el subespacio en que esos qubits valen lo que deben. Es una identidad exacta, no una aproximación. Los tests lo comprueban además de forma exhaustiva para las diez operaciones con p = 3, 5 y 7, sobre todas las entradas de los qubits de datos (clase **exhaustiva**).

| Operación plegada | Qubits | Toffoli | CX | `cz` |
|---|---:|---:|---:|---:|
| `mod_double` p = 3 | 8 | 6 | 26 | **120** (antes 195) |
| `mod_double` p = 7 | 10 | 8 | 34 | 182 |
| `mod_add` p = 3 | 10 | 24 | 53 | 386 |

En la suma modular casi no ayuda: el primer MAJ de Cuccaro mezcla en seguida la constante con los datos. La única pieza modular que llega al límite es la **duplicación modular con p = 3**: resta p, decide con el bit alto, vuelve a sumar p de forma condicional y borra la bandera con la paridad. Es una duplicación, no una suma modular.

**Experimento `reversible_pieces`** (etapa de 8 qubits, sin mitigación de lectura). Entró como candidato y se aprobó con su [predicción con ruido](noise-predictions.md#reversible_pieces-piezas-de-aritmética-reversible) en `ibm_marrakesh` (run 48915674143, `simulated`): 120 y 65 `cz` reales, P(exacta) 0,672 en la duplicación y 0,802 en la suma, veredicto `pass`. Son 6 circuitos con todos los qubits medidos:

- `mod_double_p3` (veredicto): x = 2, la rama con reducción (2·2 = 4 → 1), y x = 1, la rama sin reducción (2·1 = 2). En x = 1 el resultado es un reetiquetado de qubits: las puertas deben dejar todos los bits como estaban, así que la nula «identidad» coincide con la salida correcta y solo cuentan el azar y la «relajación».
- `add_n2` (sin veredicto): la suma entera de Cuccaro con n = 2, que el plegado no cambia, con (a, b) = (1, 2), (3, 1) y (2, 3). Es el ancla corta de la curva de degradación (65 `cz` con el layout compartido).
- `mod_double_p3_zero` (sin veredicto): x = 0, cuya salida es todo ceros, la que favorece la relajación.

**Criterio.** Cada circuito es determinista: una sola cadena correcta, que exige el resultado bien calculado, los operandos intactos y las ancillas a 0. Pasa si el límite inferior del intervalo de Wilson al 99 % de P(exacta) supera el azar u = 1/2^bits y el límite superior de cada nula que discrimina («identidad»: las entradas tal cual; «relajación»: todo ceros). Falla si no supera u o si una nula queda por encima, y es `inconclusive` en otro caso. Las marginales P(resultado), P(operandos) y P(ancillas a 0) separan el error aritmético de la suciedad de las ancillas. El experimento pasa si pasan los dos circuitos de `mod_double_p3`.

**Estimación local previa** (clase `simulated`, con el `FakeMarrakesh`; la predicción publicada está arriba): con el ruido de puertas y lectura del `FakeMarrakesh`, P(exacta) ≈ 0,70–0,73 en `mod_double_p3` y 0,80–0,81 en `add_n2`, con todas las nulas por debajo de 0,03. El modelo empírico P ≈ (1 − 0,0089)^cz, con el 0,89 % medido en la ejecución 7 como observación agregada (lectura, reposo y SWAP incluidos, no el error físico de una `cz`), da 0,34 y 0,56. En las ejecuciones anteriores la QPU dio entre 1,2 y 2,7 veces el error del modelo de solo puertas. Coste: 10,60 s estimados a 4096 shots.

**Resultado en la QPU** ([ejecución 9](hardware-runs.md#ejecución-9-piezas-de-aritmética-reversible-en-ibm_marrakesh), `hardware_measured`, run 48921644496). Los 6 circuitos pasan y el veredicto es **pass**. La duplicación plegada, con 120 `cz`, da la cadena exacta en el 31 % (x = 1) y el 51 % (x = 2) de los disparos, frente a un azar del 0,39 % y nulas de como mucho el 3,8 %; el control x = 0, el 30 %; la suma de 2 bits, del 55 al 63 %. La pérdida fue de 1,75 a 3,06 veces la predicha, con el mismo QASM, layout y calibración publicada, y el hardware pierde distinto según la entrada, algo que el modelo no reproduce.

**Lo que mide y lo que no.** Mide la tabla de verdad en la base Z de tres entradas de la duplicación y la limpieza de sus ancillas en hardware. No prueba la coherencia entre ramas: medir en la base Z no distingue una superposición de una mezcla. Tampoco dice nada de 256 bits: solo que una primitiva de la construcción funciona a esta escala.

## Límites

- **Solo la base computacional.** El simulador de bits no ve fases, pero los circuitos solo usan `x`, `cx` y `ccx`, que no las introducen. El test de vectores de estado lo confirma en los tamaños pequeños.
- **Sin descomposición en Clifford + T.** Los recuentos son de Toffoli lógicos. La tabla del algoritmo completo pasa a puertas T con 7 por Toffoli, y el paso a qubits físicos usa el [modelo de código de superficie](secp256k1-gap.md#4-de-qubits-lógicos-a-físicos-modelo-de-código-de-superficie-estimated).
- **No cabe en QPU como multiplicación.** Con p = 5, `mod_add` ya usa 13 qubits y 34 Toffoli. En QPU solo cabe la duplicación modular con p = 3 plegada ([arriba](#en-qpu-evaluación-parcial-135)), medida en la ejecución 9 con predicción con ruido previa y autorización explícita.
- **El circuito de Shor completo con esta suma no se simula.** Con n = 4 y t = 5, el algoritmo necesitaría 2t + 14n + 10 = 76 qubits, fuera del alcance de cualquier simulador de vectores de estado, y más de la mitad de sus caminos serían excepcionales. Lo que sí se comprueba es cada suma por separado, que es lo que determina el circuito porque es una permutación de la base.
