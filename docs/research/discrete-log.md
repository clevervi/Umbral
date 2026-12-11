# Logaritmo discreto sintético en (ℤ/pℤ)*

Issue: [#90](https://github.com/clevervi/Umbral/issues/90) (Q09), M10. Estado: **implementado y verificado en simulación** con el motor de referencia, Qiskit Aer y qsim. **No se ejecuta en QPU**: la profundidad transpilada del caso más pequeño no lo permite.

El experimento `discrete_log.v1` ([`umbral.research.dlp`](../../src/umbral/research/dlp.py)) resuelve h = gˣ (mod p) con el algoritmo de Shor para el logaritmo discreto. Es el paso 4 de la [progresión hacia el ECDLP](SCIENTIFIC_BACKGROUND.md): mismo esquema que el [ECDLP de juguete](ecdlp-toy.md) ([#41](https://github.com/clevervi/Umbral/issues/41)), con dos registros de exponente, QFT y posprocesado, sobre un grupo más simple, para separar los errores del algoritmo de los de la aritmética de curvas. Sus cifras son `simulated`, y la teoría es `published`: Shor (*SIAM J. Comput.* 26(5), 1997, doi:10.1137/S0097539795293172) y Proos y Zalka (arXiv:quant-ph/0301141, 2003). Son instancias de juguete, con p ≤ 61: no dicen nada sobre logaritmos de tamaño criptográfico ([UMBRAL-0008](../decisions/UMBRAL-0008-alcance-cientifico-y-etica.md)).

## Instancias sintéticas y verificación clásica

Una instancia es (p, g, h, t): p primo, g de orden r ≥ 2 en (ℤ/pℤ)* (el generador de todo el grupo o de un subgrupo), h = gˣ y t qubits por registro de exponente. `synthetic_instance(p, g, t, seed)` deriva x ∈ [1, r) de la semilla con BLAKE2b (`umbral.core.seeding.derive_seed`) y calcula h. El circuito solo recibe p, g y h.

Cada instancia se verifica con dos algoritmos clásicos independientes que deben coincidir: fuerza bruta (O(r) multiplicaciones) y paso de bebé, paso de gigante de Shanks (O(√r)). Hypothesis los compara sobre todos los primos menores que 600 en [`tests/property/test_dlp_properties.py`](../../tests/property/test_dlp_properties.py).

## Circuito

Con t qubits por exponente y n = bits de p, el circuito usa 2t + 2n + 2 qubits:

| Registro | Qubits | Estado inicial | Papel |
|---|---:|---|---|
| Exponente a | t | \|0⟩, luego H | El qubit j controla U_g^(2^j), con U_g\|y⟩ = \|g·y mod p⟩ |
| Exponente b | t | \|0⟩, luego H | El qubit t + j controla U_h^(2^j) |
| Trabajo | n | \|1⟩ | Acaba en \|g^a·h^b mod p⟩ = \|g^(a + x·b) mod p⟩ |
| Acumulador | n + 1 | \|0⟩ | Suma en el espacio de Fourier, como en la [búsqueda de orden](shor-order-finding.md) |
| Ancilla | 1 | \|0⟩ | Vuelve a \|0⟩ tras cada suma modular |

Cada multiplicación controlada es el bloque de Beauregard de [`umbral.research.shor`](../../src/umbral/research/shor.py) (`controlled_multiplication`). Tras ellas se aplica la QFT inversa a cada registro de exponente y se miden los dos: los t primeros bits de la cadena son c y los t últimos d.

### Genérico, no compilado

El módulo declara `CONSTRUCTION = "generic"`. La multiplicación modular vale para cualquier entrada del registro de trabajo, y los únicos datos clásicos que entran en el circuito son p, las potencias g^(2^j) y h^(2^j) módulo p y sus inversos, que se calculan sin conocer x. No se eliminan las multiplicaciones que resultan ser la identidad ni se restringe el registro a la órbita de 1. [`tests/unit/test_dlp.py`](../../tests/unit/test_dlp.py) comprueba que, antes de la QFT inversa, cada \|a⟩\|b⟩ va con \|g^a·h^b mod p⟩ y el acumulador y el ancilla a cero.

## Teoría, posprocesado y criterio

Con Q = 2^t y ω = e^(2πi/Q), el estado antes de la QFT inversa es Q⁻¹ Σ_{a,b} \|a⟩\|b⟩\|g^(a + x·b)⟩, y

P(c, d) = Q⁻⁴ Σ_{k<r} \|Σ_{a,b : a + x·b ≡ k (mod r)} ω^(a·c + b·d)\|².

`ideal_distribution` lo calcula agrupando a y b por su residuo módulo r, con sumas geométricas en forma cerrada. Usa x, verificado por los dos algoritmos clásicos, solo para comparar.

El posprocesado usa una sola medida y el orden r conocido (hallar el orden del grupo es la [búsqueda de orden](shor-order-finding.md)): s = round(c·r/Q) mod r y m = round(d·r/Q) mod r. Si mcd(s, r) = 1, el candidato es x̂ = m·s⁻¹ mod r, que se acepta solo si g^x̂ ≡ h. Con mcd(s, r) > 1 la medida se descarta: probar todas las soluciones de s·x ≡ m acabaría siendo una búsqueda clásica. Cuando r = Q, solo salen los pares (c, x·c mod r), cada uno con probabilidad 1/r, y la probabilidad de éxito es φ(r)/r.

Criterios de [`tests/correctness/test_dlp.py`](../../tests/correctness/test_dlp.py):

- **Distribución exacta**: cada probabilidad de los dos registros coincide con P(c, d) con la tolerancia de la suite de conformidad: 1e-10 en complex128 y 1e-5 en complex64 ([METHODOLOGY §5](../methodology/METHODOLOGY.md)). `DiscreteLogExperiment.validate` usa 1e-6.
- **Tasa de recuperación con shots**: con 4096 disparos, el número de disparos que devuelven x cae en la región de aceptación binomial exacta al 99 % de la probabilidad teórica. Es el criterio de aceptación de #90.

## Casos y recursos

Los casos están en [`experiments/discrete_log.toml`](../../experiments/discrete_log.toml). El CI de cada PR corre con el motor de referencia los tres de hasta 14 qubits. El workflow manual [`conformance.yml`](../../.github/workflows/conformance.yml) corre los siete con Aer y qsim, así que cada caso se compara en al menos dos motores. Los recuentos son los del circuito de la IR (clase `simulated`).

| p | g | r | x | t | Qubits | Puertas | `cp` + `cx` | `cswap` | Profundidad | P(éxito) teórica | Motores |
|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|
| 3 | 2 | 2 | 1 | 1 | 8 | 629 | 460 | 4 | 488 | 0,500 | referencia, Aer, qsim |
| 5 | 2 | 4 | 3 | 2 | 12 | 2631 | 2018 | 12 | 1878 | 0,500 | referencia, Aer, qsim |
| 7 | 3 | 6 | 4 | 3 | 14 | 3829 | 2910 | 18 | 2705 | 0,209 | referencia, Aer, qsim |
| 11 | 3 | 5 (subgrupo) | 4 | 3 | 16 | 7015 | 5562 | 24 | 4660 | 0,611 | Aer, qsim |
| 11 | 2 | 10 | 6 | 4 | 18 | 9357 | 7420 | 32 | 6214 | 0,303 | Aer, qsim |
| 13 | 2 | 12 | 4 | 4 | 18 | 9462 | 7525 | 32 | 6318 | 0,207 | Aer, qsim |
| 17 | 3 | 16 | 7 | 4 | 20 | 14 681 | 11 872 | 40 | 9008 | 0,500 | Aer, qsim |

Con r = Q (p = 3, 5 y 17) la probabilidad de éxito es exactamente φ(r)/r = 1/2. Con r que no divide a Q los picos se ensanchan, y con t = 3 o 4 la probabilidad queda entre 0,2 y 0,6. El caso de p = 11 y g = 3 usa un subgrupo de orden 5, no todo el grupo.

## Por qué no se ejecuta en QPU (`estimated`)

El issue pide ejecutar en QPU solo si la profundidad transpilada lo permite. El caso más pequeño (p = 3, t = 1, 8 qubits) compilado con Qiskit 2.6.3 (`optimization_level=3`, base `cz`, `rz`, `sx`, `x`) necesita 788 puertas `cz` sin restricciones de conectividad y 1357 sobre un acoplamiento heavy-hex, con profundidad 3591. El de p = 5 (12 qubits) sube a 6708 `cz`. Con un error de `cz` de unos 0,25 %, como el que publica IBM para los qubits de las [ejecuciones](hardware-runs.md), la probabilidad de no sufrir ningún error de dos qubits en el caso de p = 3 es 0,9975^1357 ≈ 0,03, y la salida sería casi uniforme. La degradación frente al ideal de la QFT y la QPE de pocos qubits se midió en [#89](https://github.com/clevervi/Umbral/issues/89) ([QFT y QPE](qft-phase-estimation.md)): llegó a 35 `cz` y profundidad 138, con una pérdida de 0,89 % por `cz`, y con ella 1357 `cz` dejarían una probabilidad del orden de 10⁻⁵ ([límite de profundidad](hardware-runs.md#límite-práctico-de-profundidad)). Por eso no se gasta la cuota de QPU en este experimento.

## Limitaciones

- Simulación statevector ideal, sin ruido: verifica el circuito y el posprocesado, no el comportamiento en hardware.
- Los recuentos son los de esta construcción (Beauregard sin optimizar, con registros de exponente completos). Construcciones posteriores usan menos qubits o puertas, así que no son una cota inferior.
- El posprocesado usa una sola medida y supone r conocido. La probabilidad de éxito se refiere a esa regla.
- El formato de `experiments/discrete_log.toml` es provisional hasta el catálogo de experimentos ([#27](https://github.com/clevervi/Umbral/issues/27)).
