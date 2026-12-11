# Búsqueda de orden de Shor en simulación

Issue: [#39](https://github.com/clevervi/Umbral/issues/39) (S42), M4. Estado: **implementada y verificada en simulación** con el motor de referencia, Qiskit Aer y qsim. No hay ejecución en QPU: la estimación de fase en hardware es [#89](https://github.com/clevervi/Umbral/issues/89).

El experimento `shor_order.v1` ([`umbral.research.shor`](../../src/umbral/research/shor.py)) busca el orden r de a módulo N con estimación de fase (QPE) y exponenciación modular construida como circuito. Sus cifras son `simulated` (simulación statevector sin ruido), y la teoría con la que se comparan es `published`: Shor (*SIAM J. Comput.* 26(5), 1997) y Beauregard (*QIC* 3(2), 2003). Son instancias de juguete: no dicen nada sobre factorizar números de tamaño criptográfico ([UMBRAL-0008](../decisions/UMBRAL-0008-alcance-cientifico-y-etica.md)).

## Circuito

Con t qubits de conteo y n = bits de N, el circuito usa t + 2n + 2 qubits:

| Registro | Qubits | Estado inicial | Papel |
|---|---:|---|---|
| Conteo | t | \|0⟩, luego H | El qubit j controla U^(2^j), con U\|x⟩ = \|a·x mod N⟩. Tras la QFT inversa se mide y se lee como el entero y |
| Trabajo x | n | \|1⟩ | Acaba en \|a^k mod N⟩ |
| Acumulador b | n + 1 | \|0⟩ | Suma en el espacio de Fourier; el bit extra detecta el desbordamiento |
| Ancilla | 1 | \|0⟩ | Vuelve a \|0⟩ tras cada suma modular |

Cada U^(2^j) controlado es CMULT(a^(2^j)), n puertas `cswap` controladas y CMULT(a^(−2^j))†, como en Beauregard. Cada CMULT hace n sumas modulares con dos controles, y cada suma usa el sumador de Draper (arXiv:quant-ph/0008033) y cuatro QFT de n + 1 qubits. Las fases con dos controles se descomponen en tres `cp` y dos `cx`, así que el circuito solo usa las puertas `h`, `x`, `p`, `cp`, `cx` y `cswap` de la IR.

### Genérico, no compilado

El módulo declara `CONSTRUCTION = "generic"`. El circuito implementa la multiplicación modular para cualquier x < N del registro de trabajo, y los únicos datos clásicos que entran en él son N, las potencias a^(2^j) mod N y sus inversos módulo N. Un compilador los calcula en tiempo polinómico, sin conocer r. No se eliminan las multiplicaciones que resultan ser la identidad ni se restringe el registro a la órbita de 1: son los atajos que, según Smolin, Smith y Vargo (*Nature* 499, 163, 2013), convierten una factorización en una demostración que ya conoce la respuesta. Solo se omiten las rotaciones de ángulo nulo, que son la identidad para cualquier entrada.

[`tests/unit/test_shor.py`](../../tests/unit/test_shor.py) lo comprueba sobre estados base: para N = 9, 15 y 21 y todo x < N, la multiplicación controlada deja \|c⟩\|m^c·x mod N⟩ y el acumulador y el ancilla a cero.

## Teoría y criterio

Con Q = 2^t, el estado antes de la QFT inversa es Σ_k \|k⟩\|a^k mod N⟩/√Q, y la probabilidad de medir y es

P(y) = Q⁻² Σ_{k₀<r} \|Σ_{j<m(k₀)} e^(2πi·j·r·y/Q)\|²,

donde m(k₀) es el número de k < Q congruentes con k₀ módulo r. Cada suma geométrica tiene forma cerrada, y r sale del oráculo clásico de [#38](https://github.com/clevervi/Umbral/issues/38) (`multiplicative_order`).

El posprocesado clásico toma el menor denominador d de los convergentes de y/Q con d < N y a^d ≡ 1 (mod N). Un disparo es un éxito si d = r. La probabilidad teórica de éxito es la suma de P(y) sobre esos y. Cuando r divide a Q vale φ(r)/r, porque fallan las fracciones s/r con mcd(s, r) > 1, y tiende a ese valor al crecer t.

Criterios de [`tests/correctness/test_shor.py`](../../tests/correctness/test_shor.py):

- **Distribución exacta**: cada probabilidad del registro de conteo coincide con P(y) con la tolerancia de la suite de conformidad: 1e-10 en complex128 y 1e-5 en complex64 ([METHODOLOGY §5](../methodology/METHODOLOGY.md)). `ShorOrderExperiment.validate` usa 1e-6.
- **Tasa de éxito con shots**: con 4096 disparos, el número de éxitos cae en la región de aceptación binomial exacta al 99 % de la probabilidad teórica. Es el criterio de aceptación de #39.

## Casos y recursos

Los casos están en [`experiments/shor_order.toml`](../../experiments/shor_order.toml). El CI de cada PR corre con el motor de referencia los tres casos de hasta 15 qubits. El workflow manual [`conformance.yml`](../../.github/workflows/conformance.yml) corre los siete con Aer y qsim. Los recuentos son los del circuito de la IR (clase `simulated`).

| N | a | r | t | Qubits | Puertas | `cp` + `cx` | `cswap` | Profundidad | P(éxito) teórica | Factores de r | Motores |
|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|---|
| 15 | 7 | 4 | 3 | 13 | 3388 | 2661 | 12 | 2218 | 0,500 | 3 · 5 | referencia, Aer, qsim |
| 15 | 11 | 2 | 3 | 13 | 3388 | 2661 | 12 | 2222 | 0,500 | 3 · 5 | referencia, Aer, qsim |
| 21 | 4 | 3 | 3 | 15 | 5257 | 4203 | 15 | 3138 | 0,471 | — (r impar) | referencia, Aer, qsim |
| 15 | 7 | 4 | 8 | 18 | 8803 | 6866 | 32 | 5694 | 0,500 | 3 · 5 | Aer, qsim |
| 21 | 2 | 6 | 10 | 22 | 17 556 | 14 045 | 50 | 10 477 | 0,331 | 3 · 7 | Aer, qsim |
| 33 | 4 | 5 | 6 | 20 | 16 306 | 13 425 | 36 | 9342 | 0,739 | — (r impar) | Aer, qsim |
| 35 | 2 | 12 | 8 | 22 | 21 674 | 17 833 | 48 | 12 388 | 0,292 | 5 · 7 | Aer, qsim |

«Factores de r» es el paso clásico final de Shor (`factors_from_order`): si r es par y a^(r/2) ≢ −1 (mod N), mcd(a^(r/2) ± 1, N) da un factor. Con t = 2n, el registro de conteo del análisis de Shor, el caso de N = 21 necesita 22 qubits. Los casos de N = 33 y N = 35 usan t < 2n porque con t = 2n necesitarían 26 qubits, más de lo que conviene simular en cada ejecución del workflow.

## Lo que supone para la QPU (`estimated`)

El caso más pequeño, N = 15 con t = 3, tiene 2661 puertas `cp` y `cx` y profundidad 2218 en la IR. Al compilarlo para un Heron r2, cada `cp` necesita al menos dos `cz`, así que son más de 4700 puertas de dos qubits. Con el error de `cz` de unos 0,25 % que publica IBM para los qubits usados en las [ejecuciones](hardware-runs.md), la probabilidad de no sufrir ningún error de dos qubits sería del orden de 10⁻⁵. Por eso [#89](https://github.com/clevervi/Umbral/issues/89) midió en QPU la QFT y la estimación de fase de pocos qubits ([QFT inversa y QPE](qft-phase-estimation.md)), no este circuito completo. Su [ejecución](hardware-runs.md#límite-práctico-de-profundidad) llegó a 35 `cz` y midió una pérdida de 0,89 % por `cz` en esos qubits, cuatro veces el error de `cz` publicado: con ella, la probabilidad sería aún mucho menor.

## Limitaciones

- Simulación statevector ideal, sin ruido: verifica el circuito y el posprocesado, no el comportamiento en hardware.
- Los recuentos son los de esta construcción (Beauregard sin optimizar). Construcciones posteriores usan menos qubits o puertas, así que no son una cota inferior.
- El posprocesado usa una sola medida y no prueba múltiplos de d ni combina medidas. La probabilidad de éxito se refiere a esa regla.
- El formato de `experiments/shor_order.toml` es provisional hasta el catálogo de experimentos ([#27](https://github.com/clevervi/Umbral/issues/27)).
