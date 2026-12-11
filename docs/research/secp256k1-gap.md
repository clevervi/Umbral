# Brecha hasta secp256k1: recursos de Shor frente a lo medido en hardware

Issue: [#92](https://github.com/clevervi/Umbral/issues/92) (Q11), M10. Módulo: [`umbral.research.resources`](../../src/umbral/research/resources.py). Tests: [`tests/unit/test_resources.py`](../../tests/unit/test_resources.py), que regeneran las tres tablas de esta página y comprueban que coinciden con las publicadas.

**Qué es y qué no es.** Esta página cuantifica, con números reproducibles, la distancia entre lo que UMBRAL ha medido en una QPU física y lo que exigiría el algoritmo de Shor para el logaritmo discreto en una curva elíptica de 256 bits, como secp256k1. Es análisis: no envía nada a la QPU, no usa claves, direcciones ni transacciones reales, y no dice nada sobre fechas ([UMBRAL-0008](../decisions/UMBRAL-0008-alcance-cientifico-y-etica.md)). Ninguna cifra de esta página es una capacidad de ataque: la conclusión es la contraria.

Cada cifra lleva su clase ([METHODOLOGY §2](../methodology/METHODOLOGY.md#2-clasificación-de-la-evidencia)): `hardware_measured` (medido por UMBRAL en `ibm_marrakesh`), `simulated` (recuento de un circuito construido por UMBRAL), `estimated` (extrapolación o modelo propio, con supuestos declarados) y `published` (cifra de un trabajo publicado que UMBRAL no ha reproducido).

## Resumen

- **Lo medido** (`hardware_measured`): entrelazamiento genuino de hasta 8 qubits (GHZ, F = 0,797, [ejecución 6](hardware-runs.md)); circuitos de QFT y QPE con señal hasta 35 `cz`, con una pérdida de 0,89 % ± 0,12 % por `cz`, que deja la mitad de la señal hacia las 81 `cz` ([límite práctico de profundidad](hardware-runs.md#límite-práctico-de-profundidad)); y el algoritmo de Shor para curvas de juguete sobre F_5 con etiquetas compactas, con señal sobre el azar en cinco de los seis circuitos del veredicto hasta 122 `cz` y profundidad 448, veredicto `inconclusive` y nada de señal con unas 530 `cz` ([ejecución 8](hardware-runs.md#ejecución-8-ecdlp-de-juguete-con-etiquetas-compactas-en-ibm_marrakesh)). Esa versión enumera la curva entera para escribir las etiquetas: es la mínima ejecutable, no un paso hacia 256 bits.
- **Lo necesario** (`published`): la estimación más baja publicada para el ECDLP de 256 bits pide menos de 1450 qubits lógicos y 7·10⁷ Toffolis, o menos de 1200 y 9·10⁷, y menos de 5·10⁵ qubits físicos con un error físico de 10⁻³ (Babbush et al. 2026).
- **La brecha**: unas 180 veces en qubits entrelazados, unas 3200 en qubits físicos, del orden de 10⁶ en operaciones de dos qubits con señal y unas 4·10⁶ en profundidad. Sin corrección de errores no hay camino: para conservar la mitad de la señal en los circuitos de 256 bits haría falta un error por `cz` del orden de 10⁻¹¹, nueve órdenes de magnitud por debajo del medido. Con corrección de errores, la pérdida agregada medida (0,89 %) queda tan cerca del umbral del código de superficie (≈ 1 %) que el modelo pide distancias de cientos y del orden de 10⁹ qubits físicos. La generación de hardware que haría falta se describe en [Qué haría falta](#qué-haría-falta).

## 1. La aritmética genérica de UMBRAL: recuento exacto (`simulated`)

Los circuitos de UMBRAL que escalan de forma polinómica con los bits del problema son la [suma de puntos aritmética](reversible-arithmetic.md#suma-de-puntos-controlada) del ECDLP ([#134](https://github.com/clevervi/Umbral/issues/134)), cuya estimación completa está en [El algoritmo de Shor completo hasta 256 bits](reversible-arithmetic.md#el-algoritmo-de-shor-completo-hasta-256-bits) ([#47](https://github.com/clevervi/Umbral/issues/47)), y los de la aritmética modular de Beauregard (*QIC* 3(2), 2003, arXiv:quant-ph/0205095): la [búsqueda de orden](shor-order-finding.md) (`shor_order.v1`) y el [logaritmo discreto](discrete-log.md) en (ℤ/pℤ)* (`discrete_log.v1`). La suma de puntos por tabla del [ECDLP de juguete](ecdlp-toy.md) es exponencial en n y no sirve para extrapolar.

`shor_counts` cuenta las puertas de esos circuitos sin construirlos: reproduce su estructura (multiplicación controlada = 2 CMULT + n `cswap`; cada CMULT, 2 QFT y n sumas modulares; cada suma modular, 4 QFT de n + 1 qubits, 3 sumas de Draper con dos controles y 2 con el módulo), incluida la omisión de las rotaciones de ángulo nulo, que dependen de las constantes. Los tests comprueban que coincide puerta a puerta con el circuito construido en los 7 casos de [`experiments/discrete_log.toml`](../../experiments/discrete_log.toml) y en los de [`experiments/shor_order.toml`](../../experiments/shor_order.toml). Con Qiskit instalado, otro test transpila los dos casos más pequeños del logaritmo discreto a la base `cz`, `rz`, `sx`, `x` sin conectividad (`optimization_level=0`) y obtiene exactamente las `cz` que da la descomposición de `CZ_PER_GATE` (816 con p = 3 y 3604 con p = 5).

`beauregard_dense` es la misma cuenta con todas las rotaciones presentes, en forma cerrada. Es una cota superior del recuento exacto (con p = 7 da 5988 `cz` frente a 5220) y solo depende de n, t y el número de registros R. Con m = n + 1, el término dominante son 4·R·t·n·m² puertas `cp`, de las QFT de cada suma modular. Para el logaritmo discreto (R = 2, t = n) eso es O(n⁴), unas 16·n⁴ `cz`.

## 2. Curva de escalado hasta 256 bits (`estimated`)

Logaritmo discreto de Shor con la aritmética de UMBRAL, dos registros de exponente de t = n qubits, frente a la cota de Roetteler, Naehrig, Svore y Lauter (RNSL, ASIACRYPT 2017, arXiv:1706.06752) para el ECDLP sobre un primo de n bits. Columnas:

- **Qubits**: R·t + 2n + 2 con registros completos, como los circuitos de UMBRAL, y 2n + 3 con la QFT semiclásica de un solo qubit de control reciclado (Beauregard 2003), que es lo que supone RNSL.
- **`cz` equivalentes**: `cp` = 2, `cx` = 1, `cswap` = 8 (`CZ_PER_GATE`), sin el enrutado de un acoplamiento real, que en heavy-hex añadió de un 70 % a un 110 % en los casos medidos ([logaritmo discreto](discrete-log.md#por-qué-no-se-ejecuta-en-qpu-estimated), [ECDLP de juguete](ecdlp-toy.md#la-versión-con-coordenadas-no-cabe-estimated)). Es, por tanto, optimista.
- **Rotaciones**: rotaciones z de ángulo arbitrario, tres por `cp` y una por `p`. Es lo que cuesta caro con corrección de errores.
- **Retención con ε medido**: (1 − 0,0089)^`cz`, el modelo de pérdida ajustado en [#89](https://github.com/clevervi/Umbral/issues/89), solo como orden de magnitud.
- **ε máx. para retener 0,5**: el error por `cz` con el que, sin corrección de errores, quedaría la mitad de la señal.
- **RNSL**: 9n + 2⌈log₂ n⌉ + 10 qubits y 448·n³·log₂ n + 4090·n³ Toffolis. Son cotas del artículo para su aritmética escalable de curvas elípticas; su recuento del circuito para n = 256 es 1,26·10¹¹ Toffolis (`published`).

| n | Qubits (registros completos) | Qubits (semiclásica) | `cz` equivalentes | Rotaciones | `cswap` | Retención con ε medido | ε máx. para retener 0,5 | RNSL: qubits | RNSL: Toffolis |
|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 2 | 10 | 7 | 1828 | 2214 | 8 | 10⁻⁸ | 3,79·10⁻⁴ | 30 | 3,63·10⁴ |
| 3 | 14 | 9 | 5988 | 7506 | 18 | 10⁻²⁴ | 1,16·10⁻⁴ | 41 | 1,30·10⁵ |
| 4 | 18 | 11 | 1,45·10⁴ | 1,86·10⁴ | 32 | 10⁻⁵⁷ | 4,78·10⁻⁵ | 50 | 3,19·10⁵ |
| 8 | 34 | 19 | 1,40·10⁵ | 1,89·10⁵ | 128 | 10⁻⁵⁴⁴ | 4,96·10⁻⁶ | 88 | 2,78·10⁶ |
| 16 | 66 | 35 | 1,61·10⁶ | 2,26·10⁶ | 512 | 10⁻⁶²⁴⁴ | 4,31·10⁻⁷ | 162 | 2,41·10⁷ |
| 32 | 130 | 67 | 2,11·10⁷ | 3,06·10⁷ | 2048 | 10⁻⁸¹⁹⁷¹ | 3,28·10⁻⁸ | 308 | 2,07·10⁸ |
| 64 | 258 | 131 | 3,03·10⁸ | 4,45·10⁸ | 8192 | 10⁻¹¹⁷⁴⁶⁷⁸ | 2,29·10⁻⁹ | 598 | 1,78·10⁹ |
| 128 | 514 | 259 | 4,57·10⁹ | 6,78·10⁹ | 3,28·10⁴ | 10⁻¹⁷⁷²⁶²⁹⁸ | 1,52·10⁻¹⁰ | 1176 | 1,52·10¹⁰ |
| 256 | 1026 | 515 | 7,09·10¹⁰ | 1,06·10¹¹ | 1,31·10⁵ | 10⁻²⁷⁵¹⁷⁷⁷⁷⁷ | 9,78·10⁻¹² | 2330 | 1,29·10¹¹ |

Lectura:

- **Ya el caso más pequeño queda fuera del hardware medido.** Con n = 2 (p = 3) el circuito necesita 1828 `cz` en la cota (816 en el recuento exacto), 22 veces el límite de 81. Por eso el logaritmo discreto no se ejecutó en QPU.
- **Escalado.** Las `cz` de la aritmética de UMBRAL crecen como n⁴ (de n = 128 a 256 se multiplican por 15,5, cerca de 2⁴), y la cota de RNSL como n³·log n. En n = 256 las dos rondan 10¹¹ operaciones de dos o tres qubits, pero no son comparables uno a uno: un Toffoli cuesta unas 6 `cz` sin corrección de errores, y una rotación arbitraria, decenas de puertas T con ella. La construcción de UMBRAL usa además QFT exactas; con una QFT aproximada (Coppersmith, arXiv:quant-ph/0201067) el término n⁴ bajaría a n³·log n.
- **Qubits.** Con QFT semiclásica, la aritmética de UMBRAL necesita 515 qubits lógicos en n = 256, menos que RNSL (2330), porque Beauregard paga en puertas lo que ahorra en qubits; RNSL necesita además la inversión modular de la suma de puntos, que la multiplicación de (ℤ/pℤ)* no tiene.
- **Sin corrección de errores** la retención en n = 256 es 10 elevado a −2,75·10⁸ y el error por `cz` necesario, del orden de 10⁻¹¹. Ningún hardware sin corrección de errores se acerca a eso; es la razón cuantitativa de que la meta exija qubits lógicos.

## 3. Estimaciones publicadas para 256 bits (`published`)

Las cifras publicadas, con la sección o tabla de origen, los supuestos de cada trabajo y su estado de revisión, están en un único sitio: [fundamentos §2](SCIENTIFIC_BACKGROUND.md#2-estimaciones-publicadas-de-recursos-no-reproducidas) (revisión crítica de [#15](https://github.com/clevervi/Umbral/issues/15)), y en código en `PUBLISHED_ECDLP_256`. Este informe usa dos de ellas como cargas de trabajo:

- **Roetteler, Naehrig, Svore y Lauter (2017)**: 2330 qubits lógicos y 1,26·10¹¹ Toffolis, revisado.
- **Babbush et al. (2026)**, variante de menos Toffolis: < 1450 qubits lógicos y < 7·10⁷ Toffolis, < 5·10⁵ físicos con error 10⁻³, revisado (*PRX Quantum* 7, 031001). Sus circuitos no son públicos: se validan con una prueba de conocimiento cero.

Las cifras no se pueden comparar directamente sin normalizar supuestos; por ejemplo, los 5·10⁷ Toffolis del título de Litinski (2023) son por clave amortizados entre muchas instancias, y una clave aislada cuesta ≈ 1,09·10⁸.

## 4. De qubits lógicos a físicos: modelo de código de superficie (`estimated`)

Supuestos (`SurfaceCodeModel`), todos declarados y ninguno medido salvo la tasa de error física de las dos primeras filas de cada carga:

- Error lógico por qubit y paso: p_L(d) = 0,1·(p/p_th)^((d+1)/2) con p_th = 1 % (Fowler et al., *PRA* 86, 032324, 2012; Gidney y Ekerå, *Quantum* 5, 433, 2021).
- Se elige la menor distancia impar d con qubits lógicos × pasos × p_L(d) ≤ 0,1 (probabilidad de fallo del algoritmo, cota de la unión).
- Un paso lógico son d ciclos de 1 µs; las operaciones no Clifford van de una en una y las fábricas de estados mágicos nunca frenan. Cada qubit lógico ocupa 2·(d+1)² qubits físicos, por 1,5 de enrutado; las fábricas no se cuentan.
- Carga de UMBRAL para el ECDLP ([#47](https://github.com/clevervi/Umbral/issues/47)): 2(n + 1) = 514 sumas de puntos con la aritmética reversible y QFT semiclásica, 3594 qubits lógicos y 2,08·10¹⁰ Toffoli, un paso no Clifford cada uno.
- Carga de UMBRAL para el logaritmo discreto: logaritmo discreto de n = 256 con QFT semiclásica (515 qubits lógicos), cada rotación aproximada con 3·log₂(1/δ) puertas T (Ross y Selinger, *QIC* 16, 901, 2016, arXiv:1403.2975) con δ = 0,01 / rotaciones, y 4 T por paso no Clifford, el coste de un Toffoli (Jones, *PRA* 87, 022328, 2013).

Tasas de error físico: 0,89 % es la pérdida agregada por `cz` medida en #89 (`hardware_measured`; junta lectura, puertas de un qubit y decoherencia, así que no es un error de puerta y está casi en el umbral, donde la fórmula deja de ser fiable); 0,21 % es la media de los errores de `cz` que IBM publicó en la calibración de esas aristas, registrada con la ejecución; 0,1 % es el supuesto de Babbush et al. y de Gidney y Ekerå; 0,01 % es una generación futura hipotética.

| Carga | Qubits lógicos | Pasos no Clifford | p físico | d | Qubits físicos | Tiempo |
|---|---:|---:|---:|---:|---:|---|
| Babbush et al. 2026 (1450 q, 7·10⁷ Toffoli) | 1450 | 7,00·10⁷ | 0,89 % | 435 | 8,27·10⁸ | 8,5 h |
| Babbush et al. 2026 (1450 q, 7·10⁷ Toffoli) | 1450 | 7,00·10⁷ | 0,21 % | 33 | 5,03·10⁶ | 38,5 min |
| Babbush et al. 2026 (1450 q, 7·10⁷ Toffoli) | 1450 | 7,00·10⁷ | 0,10 % | 23 | 2,51·10⁶ | 26,8 min |
| Babbush et al. 2026 (1450 q, 7·10⁷ Toffoli) | 1450 | 7,00·10⁷ | 0,01 % | 11 | 6,26·10⁵ | 12,8 min |
| Roetteler et al. 2017 (2330 q, 1,26·10¹¹ Toffoli) | 2330 | 1,26·10¹¹ | 0,89 % | 571 | 2,29·10⁹ | 2,3 años |
| Roetteler et al. 2017 (2330 q, 1,26·10¹¹ Toffoli) | 2330 | 1,26·10¹¹ | 0,21 % | 43 | 1,35·10⁷ | 62,7 días |
| Roetteler et al. 2017 (2330 q, 1,26·10¹¹ Toffoli) | 2330 | 1,26·10¹¹ | 0,10 % | 29 | 6,29·10⁶ | 42,3 días |
| Roetteler et al. 2017 (2330 q, 1,26·10¹¹ Toffoli) | 2330 | 1,26·10¹¹ | 0,01 % | 15 | 1,79·10⁶ | 21,9 días |
| UMBRAL, Beauregard, logaritmo discreto n = 256 | 515 | 3,43·10¹² | 0,89 % | 603 | 5,64·10⁸ | 65,6 años |
| UMBRAL, Beauregard, logaritmo discreto n = 256 | 515 | 3,43·10¹² | 0,21 % | 45 | 3,27·10⁶ | 4,9 años |
| UMBRAL, Beauregard, logaritmo discreto n = 256 | 515 | 3,43·10¹² | 0,10 % | 31 | 1,58·10⁶ | 3,4 años |
| UMBRAL, Beauregard, logaritmo discreto n = 256 | 515 | 3,43·10¹² | 0,01 % | 15 | 3,96·10⁵ | 1,6 años |
| UMBRAL, aritmética reversible, ECDLP n = 256 (3594 q, 2,08·10¹⁰ Toffoli) | 3594 | 2,08·10¹⁰ | 0,89 % | 549 | 3,26·10⁹ | 132,1 días |
| UMBRAL, aritmética reversible, ECDLP n = 256 (3594 q, 2,08·10¹⁰ Toffoli) | 3594 | 2,08·10¹⁰ | 0,21 % | 41 | 1,90·10⁷ | 9,9 días |
| UMBRAL, aritmética reversible, ECDLP n = 256 (3594 q, 2,08·10¹⁰ Toffoli) | 3594 | 2,08·10¹⁰ | 0,10 % | 27 | 8,45·10⁶ | 6,5 días |
| UMBRAL, aritmética reversible, ECDLP n = 256 (3594 q, 2,08·10¹⁰ Toffoli) | 3594 | 2,08·10¹⁰ | 0,01 % | 13 | 2,11·10⁶ | 3,1 días |

Lectura:

- **El modelo es conservador frente a la literatura.** Para la carga de Babbush et al. con p = 0,1 % da d = 23, 2,5·10⁶ qubits físicos y unos 27 minutos: el tiempo coincide en orden de magnitud con los ≈ 18 minutos publicados para esa variante, y los qubits físicos son unas 5 veces los < 5·10⁵ del artículo, que usa una disposición y unas técnicas que este modelo no incluye. Sirve para ordenar escenarios, no para sustituir sus cifras.
- **Con la pérdida medida (0,89 %)**, la carga más barata pide d = 435 y del orden de 10⁹ qubits físicos. En la práctica, con un cociente p/p_th de 0,89 no hay margen para que la corrección de errores funcione.
- **Con los errores de `cz` publicados por IBM (0,21 %)**, la misma carga pide d = 33 y unos 5·10⁶ qubits físicos: por debajo del umbral, pero lejos del régimen de 10⁻³ y con mil veces más qubits de los que hay en el procesador.
- **La construcción de Beauregard de UMBRAL** costaría años incluso con p = 0,01 %. **La suma de puntos aritmética** ([#47](https://github.com/clevervi/Umbral/issues/47)) baja a unos 6,5 días con p = 0,1 %, con 8,5·10⁶ qubits físicos: seis veces menos Toffoli que Roetteler et al. y 1,5 veces más qubits lógicos, pero todavía unas 300 veces los Toffoli de Babbush et al. La distancia restante está en el algoritmo: ventanas, aritmética de Montgomery con menos ancillas y las técnicas de Litinski y de Babbush et al.

## 5. Brecha por dimensión

Lo medido por UMBRAL frente a lo que exige el ECDLP de 256 bits según la estimación publicada más baja (Babbush et al. 2026, variante de 1450 qubits lógicos). El factor es el cociente entre las dos columnas; en la fila de puertas compara Toffolis lógicos con `cz` físicas, así que es una cota inferior de la brecha real.

| Dimensión | Medido o disponible | Clase | Necesario (256 bits) | Clase | Factor |
|---|---|---|---|---|---:|
| Qubits entrelazados (GHZ con F > 0,5) | 8 | `hardware_measured` | 1450 lógicos | `published` | 181 |
| Qubits físicos | 156 en ibm_marrakesh (8 usados a la vez) | `published` | < 5·10⁵ | `published` | 3205 |
| Puertas de dos qubits con señal útil | 122 con señal (ECDLP de juguete, #91); m½ ≈ 81 | `hardware_measured` | 7·10⁷ Toffolis lógicos | `published` | 8,64·10⁵ |
| Error por operación | 0,89 % por cz (agregado) | `hardware_measured` | 10⁻³ físico con QEC; p_L ≤ 9,85·10⁻¹³ lógico | `estimated` | 8,9 |
| Profundidad | 448 capas con señal (ECDLP de juguete, #91) | `hardware_measured` | 1,61·10⁹ ciclos de corrección (d = 23, 26,8 min a 1 µs por ciclo) | `estimated` | 3,59·10⁶ |

## Qué haría falta

Con los supuestos de §4 y la estimación de Babbush et al. como carga (`estimated` sobre `published`), un ECDLP de 256 bits necesita a la vez:

- **Error físico de dos qubits de 10⁻³ o menor, sostenido en todo el chip**, incluidas lectura y reposo. Es 9 veces menos que la pérdida agregada medida en `ibm_marrakesh` y la mitad de la media de errores de `cz` publicada para esas aristas.
- **Del orden de 10⁵ a 10⁶ qubits físicos** con conectividad plana (< 5·10⁵ según los autores, 2,5·10⁶ con este modelo), frente a 156 en el procesador usado: tres o cuatro órdenes de magnitud.
- **Unos 1200–1450 qubits lógicos con p_L ≤ 10⁻¹²** por paso (distancia ≈ 23 con p = 10⁻³), y decodificación en tiempo real a un ciclo de ≈ 1 µs.
- **Del orden de 10⁹ ciclos de corrección** sin fallo, frente a circuitos de 448 capas con señal hoy.
- **Fábricas de estados mágicos** que sirvan unos 7·10⁷ Toffolis en minutos (no incluidas en el recuento de qubits de este modelo).

Hasta que el hardware cruce el umbral con margen, añadir qubits no acerca la meta: con p/p_th ≈ 0,9, la distancia necesaria crece a cientos. La [ejecución 8](hardware-runs.md#ejecución-8-ecdlp-de-juguete-con-etiquetas-compactas-en-ibm_marrakesh) ([#91](https://github.com/clevervi/Umbral/issues/91)) confirma la escala de §2 desde el propio problema: el ECDLP más pequeño que cabe en la QPU, sobre F_5 y con una tabla de toda la curva, ya está en el borde de la señal con unas 110 `cz`, y su ajuste da 1,1 % ± 0,5 % por `cz`, compatible con el 0,89 % de #89. El siguiente paso medible en UMBRAL es estimar la tasa lógica de un código pequeño (repetición y superficie) con la calibración real ([#42](https://github.com/clevervi/Umbral/issues/42)).

## Limitaciones

- La curva de §2 es de la aritmética de (ℤ/pℤ)*, no de la suma de puntos de una curva elíptica: UMBRAL no ha construido aún una suma de puntos escalable. Para el ECDLP se usan las cotas publicadas de RNSL. La suma de puntos usa la misma multiplicación modular más una inversión, así que la curva de UMBRAL es una referencia de orden de magnitud, no un recuento del ECDLP.
- El recuento exacto se verifica hasta los tamaños simulables (p ≤ 17); de ahí a n = 256 es extrapolación de una forma cerrada que es cota superior. Las `cz` no incluyen enrutado, así que en un chip real serían más.
- La pérdida ε = 0,89 % por `cz` es un ajuste a 24 circuitos de hasta 35 `cz` en cinco qubits y una calibración (la ejecución 8 da 1,1 % ± 0,5 % con circuitos de 56 a 122 `cz`, un ajuste poco fiable); extrapolarla a miles de `cz` es un orden de magnitud, no una predicción.
- El modelo de código de superficie es una heurística de una línea sin fábricas, sin decodificador y sin conectividad real. No reproduce las cifras físicas de los trabajos publicados (da unas 5 veces más qubits que Babbush et al.).
- Las cifras `published` son de los autores. UMBRAL no las ha reproducido ([#15](https://github.com/clevervi/Umbral/issues/15)).
