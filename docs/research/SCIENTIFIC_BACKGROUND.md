# Fundamentos científicos

Fecha de consulta bibliográfica: **2026-12-10**. Cada afirmación se clasifica según la taxonomía de evidencia de [METHODOLOGY §2](../methodology/METHODOLOGY.md#2-clasificación-de-la-evidencia). Este documento recoge únicamente la línea base **publicada** (literatura); los experimentos propios de UMBRAL (9 ejecuciones físicas `hardware_measured` y 5 familias en simulación) se documentan en [ejecuciones en QPU](hardware-runs.md) y en sus notas respectivas.

## 1. Algoritmos

| Tema | Idea clave | Uso en UMBRAL | Referencias primarias |
|---|---|---|---|
| Estimación de fase (QPE) | Estima autovalores e^{2πiφ} de un unitario con registro de conteo y QFT inversa | Núcleo de Shor; experimento propio | Kitaev 1995, arXiv:quant-ph/9511026 |
| Shor (factorización / log. discreto) | Reduce factorizar a hallar el orden de a mod N; post-procesado por fracciones continuas | [#39](https://github.com/clevervi/Umbral/issues/39), N pequeños, con circuitos aritméticos genéricos ([búsqueda de orden](shor-order-finding.md), `simulated`) | Shor 1997, SIAM J. Comput. 26(5), doi:10.1137/S0097539795293172; Beauregard 2003, arXiv:quant-ph/0205095 |
| Grover | Amplificación de amplitud; P(éxito) = sin²((2k+1)θ), sin²θ = M/N; óptimo ≈ (π/4)√(N/M) | [#40](https://github.com/clevervi/Umbral/issues/40), banco de pruebas de motores | Grover 1996, doi:10.1145/237814.237866; Boyer et al. 1998, arXiv:quant-ph/9605034 |
| Aritmética modular y campos finitos | Sumadores, multiplicadores y exponenciación modular reversibles; coste dominante de Shor | [#38](https://github.com/clevervi/Umbral/issues/38) (oráculos clásicos), [#47](https://github.com/clevervi/Umbral/issues/47) (recursos) | Beauregard 2003; Gidney & Ekerå 2021, doi:10.22331/q-2021-04-15-433 |
| Curvas elípticas y ECDLP | Shor adaptado al grupo de puntos; coste dominado por la suma de puntos reversible (inversión modular) | [#41](https://github.com/clevervi/Umbral/issues/41), solo curvas de juguete | Proos & Zalka 2003, arXiv:quant-ph/0301141; Roetteler et al. 2017, arXiv:1706.06752; Häner et al. 2020, arXiv:2001.09580 |
| Representación de estados | Statevector (exacto, 2ⁿ), MPS (polinómico si el entrelazamiento es acotado), tableau (Clifford, polinómico), redes tensoriales (coste según ruta de contracción) | Selección de backend [#37](https://github.com/clevervi/Umbral/issues/37) | Vidal 2003, arXiv:quant-ph/0301063; Aaronson & Gottesman 2004, arXiv:quant-ph/0406196; Markov & Shi 2008, arXiv:quant-ph/0511069 |
| Corrección de errores | Códigos estabilizadores; surface code con decodificación MWPM; tasa lógica cae exponencialmente con la distancia bajo el umbral | [#42](https://github.com/clevervi/Umbral/issues/42) | Gottesman 1997, arXiv:quant-ph/9705052; Fowler et al. 2012, arXiv:1208.0928; Gidney 2021 (Stim); Higgott & Gidney 2023, arXiv:2303.15933 |
| Redes tensoriales | El orden de contracción determina coste; búsqueda hiper-optimizada de rutas | [#43](https://github.com/clevervi/Umbral/issues/43) | Gray & Kourtis 2021, doi:10.22331/q-2021-03-15-410; Schollwöck 2011, arXiv:1008.3477 |
| Estimación de recursos | Recuento lógico (qubits, Toffoli/T, profundidad) + modelo de QEC → qubits físicos y tiempo | [#47](https://github.com/clevervi/Umbral/issues/47) | Beverland et al. 2022, arXiv:2211.07629; Harrigan et al. 2024 (Qualtran), arXiv:2409.04643 |

## 2. Estimaciones publicadas de recursos (no reproducidas)

Revisión crítica de [#15](https://github.com/clevervi/Umbral/issues/15). Fecha de consulta de todas las fuentes de esta sección: **2026-12-11**. Cada cifra lleva el lugar del trabajo de donde sale (sección, tabla o página de la versión citada). Clase de evidencia ([METHODOLOGY §2](../methodology/METHODOLOGY.md#2-clasificación-de-la-evidencia)): las cifras de los autores son **`published`**; las que UMBRAL calcula a partir de una fórmula publicada van marcadas **`estimated`**. Nada aquí es `reproduced`: UMBRAL no ha rehecho ninguna de estas estimaciones.

Estado de revisión: **revisado** = publicado en revista o congreso con revisión por pares (se da la referencia); **preprint** = solo en arXiv o ePrint a la fecha de consulta. Un preprint no se presenta como consenso.

### 2.1 Logaritmo discreto en curvas elípticas de 256 bits

| Trabajo | Qubits lógicos | Toffoli | Físico / tiempo | Supuestos de los autores | Origen de la cifra | Estado |
|---|---|---|---|---|---|---|
| Roetteler, Naehrig, Svore y Lauter (2017), arXiv:1706.06752v3 | 2330 | 1,26·10¹¹ (profundidad Toffoli 1,16·10¹¹) | — | Recuento lógico de la suma de puntos controlada (LIQUi\|⟩), P-256; sin QEC | §5, Tabla 2 (fila de 256 bits). Las cotas 9n + 2⌈log₂n⌉ + 10 y 448n³log₂n + 4090n³ (resumen) dan 2330 y 1,29·10¹¹ (`estimated`): la tabla es el recuento simulado, por debajo de la cota | Revisado (ASIACRYPT 2017) |
| Häner, Jaques, Naehrig, Roetteler y Soeken (2020), arXiv:2001.09580v1 | 2124 (variante de menos qubits) a 2871 (de menos profundidad) | No da Toffoli; T: 1,34·2³² ≈ 5,8·10⁹ en la variante de menos profundidad (profundidad T 1,12·2²⁴) | — | Compromisos qubits/T/profundidad; recuento con Q# | Tabla 1, bloque de 256 bits. La extracción de las otras celdas de esa tabla fue ambigua: solo se citan las anteriores | Revisado (PQCrypto 2020) |
| Litinski (2023), arXiv:2306.08585v1 | ≈ 6000 (2 × 3000 de memoria, sobrestimado por el autor) | **1,09·10⁸ por clave con una instancia**; (44 + 65/k)·10⁶ por clave con k instancias en paralelo: los 5·10⁷ del título exigen k ≥ 11 | Volumen activo: 6000 módulos × 1152 = 6,9·10⁶ físicos, ≈ 10 min por clave; 2D local: ≈ 9,4·10⁶ físicos, 38 h | Fotónica de volumen activo con conexiones no locales, error físico al 10 % del umbral, ciclo de 10 µs (también 1 µs y 1 ms), d = 24–28 | Resumen (p. 1); fig. 2 y §2–2.2 (pp. 2 y 10–11) | Preprint |
| Chevignard, Fouque y Schrottenloher (2026), IACR ePrint 2026/280 | 1193 (3,12n + o(n)) | 22 ejecuciones independientes de ≈ 2^38,98 ≈ 5,4·10¹¹ cada una | — | Menos qubits a cambio de muchas más puertas; usa medidas a mitad de circuito | Resumen de ePrint (revisión del 2026-06-04). Luo et al. citan 1098 qubits y 2^38,10: discrepancia sin resolver, se cita el resumen de los autores | Revisado (EUROCRYPT 2026, revisión menor) |
| Babbush, Zalcman, Gidney et al. (2026), arXiv:2603.28846v2 · ePrint 2026/625, secp256k1 | < 1200 o < 1450 | < 9·10⁷ o < 7·10⁷ | < 5·10⁵ físicos; ≈ 23 o 18 min por clave | Superconductores, error físico 10⁻³, conectividad plana de grado 4, ciclo de 1 µs, reacción de 10 µs, código de superficie con almacenamiento denso («yokes»), cultivo de estados mágicos | Resumen (p. 1); §II.B y fig. 2 (pp. 7–8); ciclo, p. 9 | Revisado: *PRX Quantum* 7, 031001 (2026), doi:10.1103/j3xf-bw18, publicado el 2026-08-21 |

### 2.2 Preprints recientes de ECDLP de 256 bits (no revisados: no citar como establecidos)

| Trabajo | Qubits lógicos | Toffoli | Físico / tiempo | Supuestos | Origen | Estado |
|---|---|---|---|---|---|---|
| Luo, Yang, Luo et al. (2026), arXiv:2607.13816v3 (sustituye a arXiv:2604.02311) | 835 (3n + 6⌊log₂n⌋ + 19) | 2^30,88 ≈ 2,0·10⁹ (≈ 1056n³/log₂n) | No da cifras físicas | Inversión modular por Euclides extendido con registros compartidos; medidas a mitad de circuito y corrección clásica | §1.2, Tabla 2; §6.1 | **Preprint, no revisado** |
| Häner, Tripier, Young et al. (2026), arXiv:2609.05625v1 · ePrint 2026/1916, secp256k1 | ≈ 1450 | ≈ 4·10⁷ | 19 397 físicos, ≈ 25,7 días, éxito estimado del 63 % | Iones atrapados (arquitectura «Walking Cat»), circuitos de Schrottenloher; las tasas de error físicas no están en el resumen | Resumen (no se pudo leer el texto completo en la consulta) | **Preprint, no revisado** |
| Schrottenloher (2026), arXiv:2606.02235v1 · ePrint 2026/1128 | ≈ 1,5 % más que Babbush et al. | 6,5–10 % menos que Babbush et al. | — | Variante genérica para cualquier cuerpo primo | Resumen (solo cifras relativas) | **Preprint, no revisado** |
| Jo y Lee (2026), IACR ePrint 2026/2014 | 5n/2 + o(n) | Õ(n²) (afirmación asintótica) | — | — | Resumen | **Preprint, no revisado**; una mejora asintótica de ese tamaño necesita verificación independiente antes de usarse |

### 2.3 Factorización de RSA-2048 (referencia)

| Trabajo | Qubits lógicos | Toffoli | Físico / tiempo | Supuestos | Origen | Estado |
|---|---|---|---|---|---|---|
| Gidney y Ekerå (2021), arXiv:1905.09749v3 | ≈ 6190 (3n + 0,002·n·lg n, `estimated` para n = 2048) | ≈ 2,6·10⁹ (0,3n³ + 0,0005n³lg n, `estimated`) | 2·10⁷ físicos, 8 h | Rejilla plana con vecinos próximos, error 10⁻³, ciclo de 1 µs, reacción de 10 µs | Título y resumen (fórmulas del modelo abstracto, sin destilación ni enrutado) | Revisado: *Quantum* 5, 433 (2021), doi:10.22331/q-2021-04-15-433 |
| Gidney (2025), arXiv:2505.15917v1 | 1399 (1537 con parches en reposo) | ≈ 6,5·10⁹ | 897 864 físicos (titular «menos de un millón»), 4,96 días (titular «menos de una semana») | Mismos supuestos que 2021; aritmética aproximada de residuos, códigos «yoked», cultivo de estados mágicos | Tabla 5 (p. 18); §3.2 (pp. 18–20) | Preprint |

### 2.4 Lectura crítica

- **No son comparables entre sí sin normalizar supuestos.** Cambian el modelo de error (10⁻³ frente a «10 % del umbral»), el ciclo (1 µs, 10 µs, iones atrapados), la conectividad, si se cuentan las fábricas de estados mágicos y si la cifra es por clave o amortizada entre varias. Varias filas son cotas («menos de»), no recuentos.
- **Litinski: el título no es la cifra por clave aislada.** Los 5·10⁷ Toffolis salen de amortizar el coste entre k ≳ 11 instancias en paralelo; una sola clave cuesta ≈ 1,09·10⁸ según la fórmula del propio trabajo. Babbush et al. (p. 7) describen la mejor cifra previa de Litinski como del orden de 2·10⁸ Toffolis; no se ha localizado de dónde sale esa diferencia con la fórmula del autor, y aquí se cita la del autor.
- **Babbush et al. no publican los circuitos.** Los validan con una prueba de conocimiento cero (zkVM SP1) que comprueba un circuito reversible clásico de suma de puntos sobre 9000 entradas aleatorias (§II.A, pp. 5–7). La v2 corrige un fallo de software que permitía romper la solidez de esa prueba (nota de la versión en ePrint 2026/625). Sus cifras no se pueden comprobar de forma independiente; los recuentos que Luo et al. (Tabla 2) les atribuyen, 1175 qubits con 2^26,27 Toffolis y 1425 con 2^25,94, son coherentes con las cotas publicadas.
- **Dos tendencias opuestas.** Unos trabajos bajan los qubits lógicos a cambio de muchas más puertas (Chevignard et al., Luo et al.); otros bajan los Toffolis manteniendo ~1200–1450 qubits (Babbush et al., Schrottenloher, Häner et al. 2026). El coste físico depende de los dos a la vez.
- **Ninguno afirma que exista hoy el hardware.** Todos son estimaciones para ordenadores tolerantes a fallos que no existen a la fecha de consulta. UMBRAL no extrapola fechas de «Q-day».

UMBRAL usa estas cifras en la [brecha hasta secp256k1](secp256k1-gap.md) (#92) y las expone en código como `umbral.research.resources.PUBLISHED_ECDLP_256`, con su estado de revisión. La comparación con recuentos propios es [#47](https://github.com/clevervi/Umbral/issues/47).

Ningún ordenador cuántico criptográficamente relevante existe a la fecha de consulta. Los experimentos de UMBRAL (decenas de qubits simulados y circuitos de pocos qubits en QPU físicas) **no** constituyen evidencia de capacidad para romper criptografía real.

## 2.5 Hardware físico y progresión criptográfica de UMBRAL

Desde [UMBRAL-0012](../decisions/UMBRAL-0012-hardware-fisico-como-objetivo.md) la evidencia principal procede de QPU físicas (primer proveedor: IBM Quantum Open Plan). Hechos que limitan lo que se puede medir (clase **publicado**, consultado el 2026-12-10): el Open Plan da hasta 10 minutos de QPU por ventana móvil de 28 días, solo en `us-east` y sin sesiones ([IBM Quantum, planes](https://quantum.cloud.ibm.com/docs/en/ibm-quantum-platform/plans-overview)); cada procesador publica su calibración (T1, T2, errores de lectura y de puertas de dos qubits), y esos errores limitan la profundidad útil sin corrección de errores. UMBRAL toma esos valores de la calibración registrada en cada `hardware_run`, nunca de cifras genéricas.

Progresión prevista, cada paso con datos sintéticos verificables por un algoritmo clásico independiente ([UMBRAL-0008](../decisions/UMBRAL-0008-alcance-cientifico-y-etica.md)):

| Paso | Qué se mide en hardware | Clase esperada | Issue |
|---|---|---|---|
| 1. Entrelazamiento (Bell, GHZ 3–5) | Distancia a la distribución ideal, P(estados ideales) con IC de Wilson | `hardware_measured` vs `simulated` | [#87](https://github.com/clevervi/Umbral/issues/87), [#88](https://github.com/clevervi/Umbral/issues/88) |
| 2. Aritmética modular y campos finitos | Oráculos clásicos exactos (sin QPU) en [`umbral.research.arithmetic`](../../src/umbral/research/arithmetic.py): verifican los resultados de los pasos 3 a 5. En hardware, una pieza reversible: la duplicación modular con p = 3 plegada (120 `cz`) y una suma de 2 bits, con la cadena exacta frente al azar y a nulas | — para los oráculos; `hardware_measured` en la [ejecución 9](hardware-runs.md#ejecución-9-piezas-de-aritmética-reversible-en-ibm_marrakesh): veredicto `pass` | [#38](https://github.com/clevervi/Umbral/issues/38), [#135](https://github.com/clevervi/Umbral/issues/135) |
| 3. QFT y QPE de 2–4 qubits | Degradación frente al ideal según profundidad | `hardware_measured` | [#39](https://github.com/clevervi/Umbral/issues/39), [#89](https://github.com/clevervi/Umbral/issues/89), [QFT y QPE](qft-phase-estimation.md) |
| 4. Logaritmo discreto sintético en (ℤ/pℤ)* | Probabilidad de recuperar x frente a la teórica | `simulated`; no cabe en QPU (1357 `cz` el caso más pequeño) | [#90](https://github.com/clevervi/Umbral/issues/90), [logaritmo discreto](discrete-log.md) |
| 5. ECDLP en curvas de juguete | Circuitos mínimos; probablemente ruido: se mide cuánto | `simulated` (suma de puntos por tabla, 550 `cz` el caso más pequeño con coordenadas; de 56 a 122 con etiquetas compactas, en el experimento de QPU `ecdlp_toy`); `hardware_measured` en la [ejecución 8](hardware-runs.md#ejecución-8-ecdlp-de-juguete-con-etiquetas-compactas-en-ibm_marrakesh): señal sobre el azar en cinco de los seis circuitos del veredicto, veredicto `inconclusive`, y bajo el azar con unas 530 `cz` | [#41](https://github.com/clevervi/Umbral/issues/41), [ECDLP de juguete](ecdlp-toy.md), [#91](https://github.com/clevervi/Umbral/issues/91) |
| 6. Comparación con estimaciones de secp256k1 (§2.1) | Brecha por dimensión (qubits lógicos y físicos, Toffoli, profundidad, tiempo) | `estimated` frente a `published` ([brecha hasta secp256k1](secp256k1-gap.md)) | [#47](https://github.com/clevervi/Umbral/issues/47), [#92](https://github.com/clevervi/Umbral/issues/92) |

Resolver una instancia de juguete (p. ej. una curva sobre F_p con p de pocos bits) **no** es un paso medible hacia el problema de 256 bits: la distancia está en los recursos de §2, no en la existencia del algoritmo.

## 3. Criptografía post-cuántica (NIST)

| Estándar | Algoritmo | Tipo | Base | Notas |
|---|---|---|---|---|
| FIPS 203 (ago. 2024) | ML-KEM | Encapsulación de clave | Retículos (Module-LWE) | Fuera del foco inicial |
| FIPS 204 (ago. 2024) | ML-DSA (44/65/87) | Firma | Retículos (Module-LWE/SIS) | Firmas y claves de pocos KB; rápido |
| FIPS 205 (ago. 2024) | SLH-DSA | Firma | Hash (sin estado, SPHINCS+) | Supuestos mínimos; firmas grandes y firma lenta (variantes `s`/`f`) |
| FIPS 206 (borrador) | FN-DSA (Falcon) | Firma | Retículos NTRU | Borrador según pqc-forum; no definitivo |
| — (selección 2025) | HQC | KEM | Códigos | Borrador anunciado; no definitivo |

UMBRAL medirá costes (no seguridad) en [#62](https://github.com/clevervi/Umbral/issues/62). DOIs: 10.6028/NIST.FIPS.203, .204, .205.

## 4. Bitcoin y amenaza cuántica

Clasificación: **publicado** (`published`), complementado con el contexto propio de UMBRAL en la fuente de verdad dedicada: [amenaza cuántica a Bitcoin](bitcoin-quantum-threat.md) ([#63](https://github.com/clevervi/Umbral/issues/63)).

- **Firmas:** ECDSA y Schnorr (BIP-340) sobre `secp256k1`. Ambas descansan en el ECDLP de 256 bits, soluble con Shor en un CRQC tolerante a fallos; el PoW SHA-256 es mucho más resistente frente a Grover.
- **Exposición de la clave pública:** `P2PK`, `P2MS`, direcciones reutilizadas y salidas Taproot `P2TR` (BIP-341, cuya clave *tweaked* va en el `scriptPubKey`) sufren exposición larga. `P2PKH`, `P2SH`, `P2WPKH` y `P2WSH` sin reutilizar solo exponen la clave al gastar (exposición corta en la mempool).
- **Migración (verificada en `bitcoin/bips` el 2026-12-13):** BIP-360 (`Pay-to-Merkle-Root`, `P2MR`, SegWit v2 `bc1z`) está en estado `Draft` (v0.13.0, commit `59520473c1`); elimina el gasto por *key-path* para mitigar la exposición larga en árboles de scripts con Tapscript, sin elegir aún firmas post-cuánticas ni resolver por sí solo la exposición corta.
- Conforme a [UMBRAL-0008](../decisions/UMBRAL-0008-alcance-cientifico-y-etica.md), UMBRAL no analiza direcciones ni fondos reales de terceros ni reproduce estimaciones de volumen de monedas expuestas sin método verificable.

## 5. Límites éticos

Ver [UMBRAL-0008](../decisions/UMBRAL-0008-alcance-cientifico-y-etica.md): curvas y números de juguete generados sintéticamente; nunca claves, direcciones, transacciones o fondos reales.
