# Fundamentos científicos

Fecha de consulta: **2026-12-10**. Cada afirmación se clasifica según la taxonomía de evidencia de [METHODOLOGY §2](../methodology/METHODOLOGY.md#2-clasificación-de-la-evidencia). En este documento todo es **publicado** (literatura) salvo que se indique otra cosa; UMBRAL aún no ha reproducido nada.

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

Clasificación: **publicado**. Las cifras son de los autores y dependen de sus supuestos (tasa de error física, tiempo de ciclo, arquitectura). No son comparables directamente entre sí sin normalizar supuestos. La revisión crítica continúa en [#15](https://github.com/clevervi/Umbral/issues/15).

| Problema | Trabajo | Qubits lógicos | Puertas | Físico / tiempo (supuestos de los autores) | Estado de revisión |
|---|---|---|---|---|---|
| ECDLP 256 bits | Roetteler, Naehrig, Svore, Lauter (2017), arXiv:1706.06752 | 2330 (9n + 2⌈log₂n⌉ + 10) | ~1,26·10¹¹ Toffoli | — | Revisado (ASIACRYPT) |
| ECDLP 256 bits | Litinski (2023), arXiv:2306.08585 | — | ~5·10⁷ Toffoli (título) | Ver artículo | Preprint ampliamente citado |
| ECDLP secp256k1 | Babbush et al. (2026), arXiv:2603.28846 / ePrint 2026/625 | < 1200 o < 1450 | < 9·10⁷ o < 7·10⁷ Toffoli | Los autores afirman < 5·10⁵ qubits físicos; validación con prueba de conocimiento cero sin publicar detalles del ataque | Fuentes secundarias indican aceptación en PRX Quantum; **verificar** |
| ECDLP secp256k1 | arXiv:2607.13816; arXiv:2609.05625 | — | — | — | **No revisado: no citar como establecido** |
| RSA-2048 | Gidney & Ekerå (2021), *Quantum* 5, 433 | — | — | 2·10⁷ qubits físicos, 8 h | Revisado |
| RSA-2048 | Gidney (2025), arXiv:2505.15917 | — | — | < 10⁶ qubits físicos (título) | Preprint |

Ningún ordenador cuántico criptográficamente relevante existe a la fecha de consulta. Los experimentos de UMBRAL (decenas de qubits simulados y circuitos de pocos qubits en QPU físicas) **no** constituyen evidencia de capacidad para romper criptografía real.

## 2.1 Hardware físico y progresión criptográfica de UMBRAL

Desde [UMBRAL-0012](../decisions/UMBRAL-0012-hardware-fisico-como-objetivo.md) la evidencia principal procede de QPU físicas (primer proveedor: IBM Quantum Open Plan). Hechos que limitan lo que se puede medir (clase **publicado**, consultado el 2026-12-10): el Open Plan da hasta 10 minutos de QPU por ventana móvil de 28 días, solo en `us-east` y sin sesiones ([IBM Quantum, planes](https://quantum.cloud.ibm.com/docs/en/ibm-quantum-platform/plans-overview)); cada procesador publica su calibración (T1, T2, errores de lectura y de puertas de dos qubits), y esos errores limitan la profundidad útil sin corrección de errores. UMBRAL toma esos valores de la calibración registrada en cada `hardware_run`, nunca de cifras genéricas.

Progresión prevista, cada paso con datos sintéticos verificables por un algoritmo clásico independiente ([UMBRAL-0008](../decisions/UMBRAL-0008-alcance-cientifico-y-etica.md)):

| Paso | Qué se mide en hardware | Clase esperada | Issue |
|---|---|---|---|
| 1. Entrelazamiento (Bell, GHZ 3–5) | Distancia a la distribución ideal, P(estados ideales) con IC de Wilson | `hardware_measured` vs `simulated` | [#87](https://github.com/clevervi/Umbral/issues/87), [#88](https://github.com/clevervi/Umbral/issues/88) |
| 2. Aritmética modular y campos finitos | Oráculos clásicos exactos (sin QPU) en [`umbral.research.arithmetic`](../../src/umbral/research/arithmetic.py): verifican los resultados de los pasos 3 a 5 | — | [#38](https://github.com/clevervi/Umbral/issues/38) |
| 3. QFT y QPE de 2–4 qubits | Degradación frente al ideal según profundidad | `hardware_measured` | [#39](https://github.com/clevervi/Umbral/issues/39), [#89](https://github.com/clevervi/Umbral/issues/89), [QFT y QPE](qft-phase-estimation.md) |
| 4. Logaritmo discreto sintético en (ℤ/pℤ)* | Probabilidad de recuperar x frente a la teórica | `simulated`; no cabe en QPU (1357 `cz` el caso más pequeño) | [#90](https://github.com/clevervi/Umbral/issues/90), [logaritmo discreto](discrete-log.md) |
| 5. ECDLP en curvas de juguete | Circuitos mínimos; probablemente ruido: se mide cuánto | `simulated` (suma de puntos por tabla, 550 `cz` el caso más pequeño con coordenadas; de 56 a 122 con etiquetas compactas, en el experimento de QPU `ecdlp_toy`); `hardware_measured` en la [ejecución 8](hardware-runs.md#ejecución-8-ecdlp-de-juguete-con-etiquetas-compactas-en-ibm_marrakesh): señal sobre el azar en cinco de los seis circuitos del veredicto, veredicto `inconclusive`, y bajo el azar con unas 530 `cz` | [#41](https://github.com/clevervi/Umbral/issues/41), [ECDLP de juguete](ecdlp-toy.md), [#91](https://github.com/clevervi/Umbral/issues/91) |
| 6. Comparación con estimaciones de secp256k1 (§2) | Brecha por dimensión (qubits lógicos y físicos, Toffoli, profundidad, tiempo) | `estimated` frente a `published` ([brecha hasta secp256k1](secp256k1-gap.md)) | [#47](https://github.com/clevervi/Umbral/issues/47), [#92](https://github.com/clevervi/Umbral/issues/92) |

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

Clasificación: **publicado** y **estimado por terceros**. Nota completa en [#63](https://github.com/clevervi/Umbral/issues/63).

- **Firmas:** ECDSA y Schnorr (BIP-340) sobre secp256k1 (SEC 2). Ambas se rompen si se resuelve el ECDLP de 256 bits; Shor lo haría en un ordenador cuántico tolerante a fallos suficientemente grande.
- **Exposición de la clave pública:** salidas P2PK, direcciones reutilizadas y salidas Taproot (BIP-341, la clave de *key-path* va en la salida) exponen la clave pública antes del gasto ("exposición larga"). P2PKH/P2WPKH sin reutilizar solo la exponen al gastar ("exposición corta", ventana de la mempool).
- **Migración:** BIP-360 (borrador, capa de consenso, soft fork). Nombre cambiado P2QRH → P2TSH (sept. 2025) → P2MR (feb. 2026) según fuentes secundarias; elimina el gasto por *key-path* vulnerable y no elige aún un esquema de firma post-cuántico. **Estado a verificar en <https://github.com/bitcoin/bips>**. Hay debate público sobre la urgencia y el enfoque (<https://delvingbitcoin.org/t/major-bip-360-update/2170>).
- Las cifras de bitcoins "expuestos" circulan en material de los proponentes; UMBRAL no las reproducirá sin datos y método verificables, y **no analizará direcciones concretas de terceros**.

## 5. Límites éticos

Ver [UMBRAL-0008](../decisions/UMBRAL-0008-alcance-cientifico-y-etica.md): curvas y números de juguete generados sintéticamente; nunca claves, direcciones, transacciones o fondos reales.
