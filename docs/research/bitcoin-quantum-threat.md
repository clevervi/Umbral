# Amenaza cuántica a Bitcoin: exposición, migración y estimaciones

Issue: [#63](https://github.com/clevervi/Umbral/issues/63) (`X92`), M9. Fecha de verificación de fuentes primarias: **2026-12-13**.

**Qué es y qué no es.** Esta nota sintetiza qué primitivas y tipos de salida de Bitcoin quedan expuestos frente a un ordenador cuántico criptográficamente relevante (CRQC, por sus siglas en inglés), el estado verificado de la propuesta de migración [BIP-360](https://github.com/bitcoin/bips/blob/master/bip-0360.mediawiki), las estimaciones publicadas de recursos cuánticos para `secp256k1` y cómo se sitúan frente a la evidencia propia de UMBRAL ([#47](https://github.com/clevervi/Umbral/issues/47), [#91](https://github.com/clevervi/Umbral/issues/91), [#92](https://github.com/clevervi/Umbral/issues/92)). Conforme a [UMBRAL-0008](../decisions/UMBRAL-0008-alcance-cientifico-y-etica.md):

- Es documentación de investigación; **no** implementa herramientas ni optimizaciones de ataque.
- **No** analiza direcciones, claves, UTXOs ni fondos reales de terceros.
- **No** pronostica fechas de «Q-day» ni presenta estimaciones de recursos como consenso científico.
- **No** afirma que Bitcoin pueda romperse con los resultados actuales de UMBRAL; la evidencia medida muestra una brecha de varios órdenes de magnitud respecto al régimen tolerante a fallos exigido.

Cada afirmación lleva su clase de evidencia según [METHODOLOGY §2](../methodology/METHODOLOGY.md#2-clasificación-de-la-evidencia): `hardware_measured` (medido por UMBRAL en QPU física de IBM con las 7 comprobaciones de procedencia), `published` (literatura o especificación publicada, no reproducida por UMBRAL), `reproduced` (reproducido por UMBRAL con el mismo protocolo), `simulated` (recuento o simulación clásica propia), `estimated` (modelo o extrapolación propia con supuestos declarados) y `hypothesis` (conjetura o escenario abierto no demostrado).

## Resumen

- **Superficie criptográfica (`published`):** la vulnerabilidad principal de Bitcoin frente a un CRQC no está en el *Proof-of-Work* basado en SHA-256 (donde Grover ofrece a lo sumo aceleración cuadrática y choca con la velocidad de reloj frente a ASICs clásicos; Aggarwal et al., 2018), sino en las firmas digitales ECDSA y Schnorr ([BIP-340](https://github.com/bitcoin/bips/blob/master/bip-0340.mediawiki)) sobre `secp256k1`, cuya seguridad descansa en el problema del logaritmo discreto en curva elíptica (ECDLP) de 256 bits, soluble en tiempo polinómico con el algoritmo de Shor en un ordenador cuántico tolerante a fallos.
- **Exposición larga vs. corta (`published`):** las salidas `P2PK`, `P2MS`, cualquier dirección reutilizada tras un gasto previo y las salidas Taproot `P2TR` ([BIP-341](https://github.com/bitcoin/bips/blob/master/bip-0341.mediawiki), cuya clave pública *tweaked* va en el `scriptPubKey`) sufren **exposición larga** (la clave pública es visible en cadena antes del gasto). `P2PKH`, `P2SH` ([BIP-16](https://github.com/bitcoin/bips/blob/master/bip-0016.mediawiki)), `P2WPKH` y `P2WSH` ([BIP-141](https://github.com/bitcoin/bips/blob/master/bip-0141.mediawiki)) sin reutilizar solo revelan la clave al gastar (**exposición corta**, ventana de confirmación en la mempool).
- **Migración — BIP-360 (`published`, verificado en `bitcoin/bips` el 2026-12-13):** permanece en estado **`Draft`** (versión `0.13.0`, commit `59520473c1` del 2026-12-05). Propone el tipo de salida **Pay-to-Merkle-Root (`P2MR`)**, SegWit v2 (`bc1z`), que elimina el gasto por *key-path* de Taproot conservando Tapscript ([BIP-342](https://github.com/bitcoin/bips/blob/master/bip-0342.mediawiki)). Mitiga la exposición larga en árboles de scripts, pero **no** elimina por sí solo la exposición corta ni selecciona todavía firmas post-cuánticas.
- **Evidencia propia de UMBRAL (`hardware_measured`, `simulated`, `estimated`):** la brecha estimada (`estimated`) entre lo medido o disponible en `ibm_marrakesh` ([#104](https://github.com/clevervi/Umbral/issues/104), [#89](https://github.com/clevervi/Umbral/issues/89), [#91](https://github.com/clevervi/Umbral/issues/91); 156 qubits físicos `published`, 8 usados a la vez) y la estimación publicada más baja para 256 bits (Babbush et al., 2026) es de ~181× en qubits entrelazados, ~3205× en qubits físicos respecto al procesador usado, ~$8{,}6\cdot 10^5\times$ como cota inferior entre Toffoli lógicos y $m_{1/2} \approx 81$ `cz` físicas, y ~$3{,}9\cdot 10^6\times$ en profundidad ([brecha hasta secp256k1](secp256k1-gap.md), [#92](https://github.com/clevervi/Umbral/issues/92)). UMBRAL **no ha reproducido** (`reproduced`: ninguna) las estimaciones físicas publicadas de 256 bits.

## 1. Exposición de claves públicas y condiciones relevantes (`published`)

En Bitcoin, la recuperación cuántica de una clave privada mediante Shor requiere conocer la **clave pública** correspondiente en `secp256k1` (un punto $Q = k \cdot G$). Mientras un compromiso solo publique un hash criptográfico de la clave o del script (HASH160 = RIPEMD-160(SHA-256) o SHA-256 de 256 bits), un atacante no dispone directamente de $Q$ para lanzar Shor; invertir el hash con Grover requeriría orden $2^{80}$ (para 160 bits) o $2^{128}$ (para 256 bits) evaluaciones cuánticas secuenciales del circuito del hash, sin que exista ventaja exponencial conocida ([BIP-360 §Security](https://github.com/bitcoin/bips/blob/master/bip-0360.mediawiki); Aggarwal et al., 2018).

La literatura y [BIP-360](https://github.com/bitcoin/bips/blob/master/bip-0360.mediawiki) (§Long Exposure vs Short Exposure Attacks y §Glossary) distinguen dos regímenes de exposición:

- **Exposición larga (*long exposure*):** la clave pública está visible en la cadena de bloques (o filtrada fuera de cadena) de forma persistente antes de que se gasten los fondos. Un eventual CRQC no estaría acotado por el tiempo de confirmación de un bloque, sino que dispondría de horas, días o años mientras los fondos permanezcan en esa salida.
- **Exposición corta (*short exposure* o ataque *on-spend*):** la clave pública permanece oculta tras un hash hasta que el propietario difunde una transacción de gasto; en ese instante entra en la mempool pública (y queda en la cadena tras confirmarse). Para robar fondos antes de la confirmación, el atacante necesitaría recuperar la clave privada y lograr que una transacción competidora se confirme antes, dentro de una ventana típica del orden del intervalo medio entre bloques (~10 minutos en Bitcoin, variable según congestión y comisiones; Babbush et al., 2026, §I y resumen).

| Tipo de salida | Estándar (`bitcoin/bips`) | Prefijo mainnet | ¿Expone clave pública antes del gasto? | Vulnerable a exposición larga | Vulnerable a exposición corta (mempool) | Condiciones relevantes |
|---|---|---|---|---|---|---|
| `P2PK` | Consenso original | — (script crudo) | Sí (`<pubkey> OP_CHECKSIG`) | Sí | Sí | Clave pública literal en el `scriptPubKey` desde la creación |
| `P2MS` | Consenso original (multisig desnudo) | — (script crudo) | Sí (todas las claves en el script) | Sí | Sí | Claves públicas literales en el `scriptPubKey` |
| `P2PKH` | Consenso original | `1…` | No (HASH160 de la clave) | No salvo reutilización o fuga externa | Sí (al gastar) | Pasa a exposición larga si la dirección se reutiliza tras un gasto |
| `P2SH` | [BIP-16](https://github.com/bitcoin/bips/blob/master/bip-0016.mediawiki) (Deployed) | `3…` | No (HASH160 del `redeemScript`) | No salvo reutilización o fuga externa | Sí (al gastar) | Pasa a exposición larga si el script/dirección se reutiliza o se revela antes |
| `P2WPKH` | [BIP-141](https://github.com/bitcoin/bips/blob/master/bip-0141.mediawiki) (Deployed) | `bc1q…` (v0, 20 B) | No (HASH160 de la clave) | No salvo reutilización o fuga externa | Sí (al gastar) | Misma condición que `P2PKH` con testigo segregado |
| `P2WSH` | [BIP-141](https://github.com/bitcoin/bips/blob/master/bip-0141.mediawiki) (Deployed) | `bc1q…` (v0, 32 B) | No (SHA-256 del `witnessScript`) | No salvo reutilización o fuga externa | Sí (al gastar) | 256 bits de compromiso; no admite Tapscript |
| `P2TR` | [BIP-341](https://github.com/bitcoin/bips/blob/master/bip-0341.mediawiki) (Deployed) | `bc1p…` (v1, 32 B) | **Sí** (clave pública *tweaked* $Q$) | **Sí** | Sí | Clave $Q$ visible desde la creación incluso sin gastar ni reutilizar |
| `P2MR` *(propuesta)* | [BIP-360](https://github.com/bitcoin/bips/blob/master/bip-0360.mediawiki) (**Draft** v0.13.0) | `bc1z…` (v2, 32 B) | No (raíz Merkle SHA-256 de 32 B) | No salvo reutilización o fuga externa | Sí (si usa firmas ECC en el script) | Elimina *key-path*; admite Tapscript y futuros opcodes PQ |

**Condiciones adicionales fuera de cadena (`published`):** incluso en salidas basadas en hash sin reutilización en cadena, la filtración o compartición de claves públicas extendidas (`xpubs`) o descriptores de monedero revela claves públicas derivadas y expone dichas salidas a ataques de exposición larga ([BIP-360 §Long Exposure vs Short Exposure Attacks](https://github.com/bitcoin/bips/blob/master/bip-0360.mediawiki)).

**Nota sobre volúmenes de fondos expuestos:** existen estimaciones de terceros sobre la fracción de suministro de Bitcoin en salidas con claves expuestas, que varían según la metodología empleada para contar direcciones reutilizadas y salidas `P2TR`. Conforme a [UMBRAL-0008](../decisions/UMBRAL-0008-alcance-cientifico-y-etica.md), UMBRAL no inspecciona UTXOs, direcciones ni saldos reales de terceros y no reproduce cifras de exposición agregada sin datos y método auditables.

## 2. Reutilización de direcciones y Taproot *key-path* (`published`)

### Reutilización de direcciones

En `P2PKH`, `P2SH`, `P2WPKH`, `P2WSH` (y en una eventual salida `P2MR` con firmas ECC), la protección frente a exposición larga depende estrictamente de que la clave pública (o el script que la contiene) nunca haya sido revelada antes del gasto definitivo:

- Al gastar por primera vez un UTXO asociado a una dirección basada en hash, la transacción incluye la clave pública en el `scriptSig` o en el `witness`.
- Si se envían nuevos fondos a esa misma dirección —por mala higiene del monedero, pagos recurrentes a una dirección fija o direcciones de depósito reutilizadas—, la clave pública ya figura en bloques confirmados previos. Esos nuevos fondos quedan en **exposición larga** de forma permanente hasta que se muevan a una salida cuya clave no haya sido revelada.

### Gasto *key-path* en Taproot (BIP-341)

[BIP-341](https://github.com/bitcoin/bips/blob/master/bip-0341.mediawiki) define las salidas Taproot (`P2TR`, SegWit versión 1) mediante un programa testigo de 32 bytes que codifica directamente la coordenada $x$ de una clave pública *tweaked* $Q$ en `secp256k1` (§Script validation rules, líneas 48–79):

$$Q = P + \operatorname{int}\!\big(\operatorname{hash}_{\text{TapTweak}}(P \parallel m)\big)\,G$$

donde $P$ es la clave pública interna y $m$ es la raíz Merkle del árbol de scripts (o vacía si no hay scripts). Esta construcción tiene una consecuencia directa bajo el modelo de amenaza cuántica ([BIP-360 §Motivation y §Design](https://github.com/bitcoin/bips/blob/master/bip-0360.mediawiki)):

1. **Exposición desde la creación:** $Q$ se publica en el `scriptPubKey` al crear la salida, no al gastarla. Por ello toda salida `P2TR` está en exposición larga desde el primer instante, aunque la dirección nunca se reutilice.
2. **El camino *key-path* siempre es gastable si se conoce el logaritmo discreto de $Q$:** una firma Schnorr ([BIP-340](https://github.com/bitcoin/bips/blob/master/bip-0340.mediawiki)) válida para $Q$ satisface el gasto por *key-path* sin ejecutar ningún script del árbol.
3. **Las claves internas «no gastables» (NUMS) no protegen frente a Shor:** en la criptografía clásica, elegir $P$ como un punto *Nothing-Up-My-Sleeve* (sin clave privada conocida) desactiva de facto el *key-path* para obligar a usar el *script-path* ([BIP-341 §Constructing and spending Taproot outputs](https://github.com/bitcoin/bips/blob/master/bip-0341.mediawiki)). Sin embargo, $Q$ sigue siendo un punto público de `secp256k1` con un logaritmo discreto $q$ tal que $Q = q \cdot G$; un CRQC que resolviera el ECDLP directamente sobre $Q$ recuperaría $q$ sin necesidad de conocer el secreto de $P$ ni de satisfacer las condiciones del árbol de scripts.

Esto explica por qué `P2WSH` resiste la exposición larga mientras `P2TR` no: `P2WSH` compromete un hash SHA-256 de 32 bytes sin camino de clave, pero no soporta Tapscript ([BIP-342](https://github.com/bitcoin/bips/blob/master/bip-0342.mediawiki)) ni el mecanismo de actualización `OP_SUCCESSx`.

## 3. Estado y propuesta de migración: BIP-360 (`published`)

Verificado directamente en el repositorio oficial [`bitcoin/bips`](https://github.com/bitcoin/bips/blob/master/bip-0360.mediawiki) el **2026-12-13**:

| Campo | Valor verificado en `bitcoin/bips` |
|---|---|
| Identificador y archivo | `BIP 360` · `bip-0360.mediawiki` |
| Commit más reciente en `master` | `59520473c1` (`2026-12-05T21:21:29Z`: *clarify tree roots and depth-zero rationale*) |
| Título | Pay-to-Merkle-Root (`P2MR`) |
| Capa / Tipo / Estado | `Consensus (soft fork)` · `Specification` · **`Draft`** |
| Versión / Fecha asignación | `0.13.0` (`2026-12-04`) · asignado `2024-12-18` |
| Autores | Hunter Beast, Ethan Heilman, Isabel Foxen Duke |
| Requiere | [BIP-340](https://github.com/bitcoin/bips/blob/master/bip-0340.mediawiki), [BIP-341](https://github.com/bitcoin/bips/blob/master/bip-0341.mediawiki), [BIP-342](https://github.com/bitcoin/bips/blob/master/bip-0342.mediawiki) |

### Evolución verificada de la propuesta

Según el propio `Changelog` de `bip-0360.mediawiki`, el alcance se redujo deliberadamente para actuar como primer paso de bajo riesgo antes de estandarizar firmas post-cuánticas:

- **2024-09-27 (`0.1.0`) – 2024-12-18 (`0.5.1`):** borrador inicial bajo el nombre **P2QRH** (*Pay-to-Quantum-Resistant-Hash*), con tabla de esquemas PQC y asignación del número BIP-360.
- **2025-07-07 (`0.8.0`) – 2025-07-20 (`0.9.0`):** pasa a estructurarse como `P2TR` sin gasto por *key-path* y cambia de versión testigo 3 a **versión testigo 2**.
- **2025-09-17 (`0.10.0`):** reescritura y cambio de nombre de `P2QRH` a **P2TSH** (*Pay-to-Tapscript-Hash*).
- **2026-02-10 (`0.11.0`):** cambio de nombre a **P2MR** (*Pay-to-Merkle-Root*), reflejando que la salida compromete la raíz Merkle del árbol de scripts.
- **2026-06-18 (`0.12.0`) → 2026-12-04 (`0.13.0`):** la v0.12.0 convirtió los árboles de profundidad cero en *anyone-can-spend* tras críticas en la lista `bitcoindev` sobre incentivos de privacidad; la v0.13.0 restauró la ejecución normal de scripts de profundidad cero, trasladando cualquier desincentivo a política de monedero o relay en lugar de consenso. El debate técnico continúa abierto (p. ej. [Delving Bitcoin #2170](https://delvingbitcoin.org/t/major-bip-360-update/2170), iniciado el 2025-12-19, 22 entradas al 2026-12-13).

### Diseño técnico y compromisos de `P2MR`

- **Estructura de salida y dirección:** `OP_2 OP_PUSHBYTES_32 <hash>` (SegWit v2, direcciones Bech32m con prefijo `bc1z` según [BIP-350](https://github.com/bitcoin/bips/blob/master/bip-0350.mediawiki)), donde `<hash>` es directamente la raíz Merkle de 32 bytes calculada con `TapLeaf`/`TapBranch` de BIP-341, sin clave interna ni *tap tweak*.
- **Validación y testigo:** el gasto solo ocurre por *script-path* con reglas de [BIP-342](https://github.com/bitcoin/bips/blob/master/bip-0342.mediawiki) (mismo cálculo de *common signature message*). El bloque de control mide `1 + 32·m` bytes (donde $m \in [0, 128]$ es la profundidad del árbol y el bit de paridad del byte de control se fija a `1`), frente a `33 + 32·m` bytes en `P2TR` *script-path*.
- **Tamaño y comisiones (BIP-360 §Transaction Size and Fees):**
  - Salida del mismo tamaño que `P2TR`.
  - Frente a `P2TR` *key-path* (66 bytes de testigo con firma Schnorr de 64 bytes), un testigo `P2MR` firmado con una hoja `OP_CHECKSIG` a profundidad $m = 0$ ocupa **103 bytes** (+37 bytes; `103 + 32·m` para $m \le 7$, y `105 + 32·m` para $m \ge 8$ por el tamaño CompactSize).
  - Frente a `P2TR` *script-path* equivalente, ahorra **32 bytes** (34 bytes en $m = 7$) al omitir la clave pública interna del bloque de control.
- **Privacidad:** todo gasto `P2MR` revela en cadena que utiliza un árbol de scripts (pierde la indistinguibilidad cooperativa del *key-path* de `P2TR`), aunque conserva la ocultación de las ramas no ejecutadas (superior a `P2SH`).
- **Seguridad y límites de migración:**
  - Ofrece 128 bits frente a colisiones y 256 bits frente a preimagen clásica (como `P2WSH`), protegiendo frente a **exposición larga** siempre que no se reutilicen claves o scripts.
  - **No protege por sí solo frente a exposición corta (mempool)** mientras las hojas sigan verificando firmas `secp256k1`.
  - **No introduce ni elige ningún esquema de firma post-cuántica.** Su objetivo de migración es habilitar salidas con Tapscript libres de *key-path* sobre las que, en propuestas futuras separadas, puedan añadirse opcodes de firma post-cuántica vía `OP_SUCCESSx` o nuevas versiones de hoja (p. ej. evaluando estándares NIST como ML-DSA / FIPS 204 o SLH-DSA / FIPS 205; [SCIENTIFIC_BACKGROUND §3](SCIENTIFIC_BACKGROUND.md#3-criptografía-post-cuántica-nist)).
- **Otras líneas en debate (fuera del alcance de BIP-360, `published` / `hypothesis`):** firmas de un solo uso (Lamport/WOTS) construidas con `OP_CAT` (BIP-347, con riesgo operativo grave si se reutiliza una clave en RBF/CPFP), esquemas *commit-reveal* (variantes de Fawkescoin / «Lifeboat») y propuestas sobre el tratamiento de monedas vulnerables o inactivas (como QBIP o Hourglass). Ninguna está activada ni goza de consenso.

## 4. Estimaciones publicadas de recursos cuánticos y ventana de ataque (`published`)

La tabla detallada con todos los trabajos de 2017–2026 (revisados y preprints), sus cotas y su lectura crítica se mantiene en una única fuente de verdad en [SCIENTIFIC_BACKGROUND §2](SCIENTIFIC_BACKGROUND.md#2-estimaciones-publicadas-de-recursos-no-reproducidas) (revisión de [#15](https://github.com/clevervi/Umbral/issues/15)), reconfirmada el **2026-12-13** en arXiv, IACR ePrint y Crossref sin cambios de estado editorial respecto al 2026-12-11. Aquí se resume únicamente lo pertinente para el modelo de amenaza de Bitcoin:

### 4.1 Trabajos revisados por pares (`published`)

| Trabajo e identificador | Estado editorial (2026-12-13) | Recursos para ECDLP 256 bits / hallazgo clave | Supuestos principales y origen | Lectura frente a Bitcoin |
|---|---|---|---|---|
| Roetteler, Naehrig, Svore y Lauter (2017) · ASIACRYPT 2017 · `doi:10.1007/978-3-319-70697-9_9` · `arXiv:1706.06752v3` | Revisado por pares | 2330 qubits lógicos, $1{,}26\cdot 10^{11}$ Toffoli (profundidad $1{,}16\cdot 10^{11}$) | Recuento lógico (P-256, LIQUi\|⟩), sin QEC ni estimación de tiempo físico (§5, Tabla 2) | Referencia clásica de aritmética escalable reversible |
| Aggarwal, Brennen, Lee, Santha y Tomamichel (2018) · *Ledger* 3 · `doi:10.5195/ledger.2018.127` · `arXiv:1710.10377v1` | Revisado por pares | PoW SHA-256 relativamente resistente frente a ASICs; ECDSA vulnerable a Shor con CRQC | Comparación de velocidades de reloj cuánticas frente a ASICs para Grover y proyecciones para Shor (resumen y secciones de PoW/firmas) | Separa el riesgo bajo/moderado en minería (Grover) del riesgo estructural en firmas (Shor); sus escenarios temporales de 2017 eran proyecciones optimistas/pesimistas, no consenso |
| Häner, Jaques, Naehrig, Roetteler y Soeken (2020) · PQCrypto 2020 · `doi:10.1007/978-3-030-44223-1_23` · `arXiv:2001.09580v1` | Revisado por pares | 2124 qubits lógicos (mín. qubits) a 2871 (mín. profundidad, $1{,}34\cdot 2^{32} \approx 5{,}8\cdot 10^9$ puertas T) | Recuento lógico en Q#, sin QEC (Tabla 1, bloque de 256 bits) | Muestra el compromiso espacio-profundidad en el nivel lógico |
| Chevignard, Fouque y Schrottenloher (2026) · EUROCRYPT 2026 · `ePrint 2026/280` (rev. 2026-06-04) | Revisado por pares (revisión menor) | 1193 qubits lógicos ($3{,}12n + o(n)$), 22 ejecuciones de $\approx 2^{38{,}98} \approx 5{,}4\cdot 10^{11}$ Toffoli | Reducción de qubits con medidas a mitad de circuito a costa de muchas más puertas; sin QEC (resumen ePrint) | Reduce el ancho lógico, pero el coste en puertas alarga el tiempo de ejecución |
| Babbush, Zalcman, Gidney et al. (2026) · *PRX Quantum* 7, 031001 · `doi:10.1103/j3xf-bw18` · `arXiv:2603.28846v2` · `ePrint 2026/625` | Revisado por pares (pub. 2026-08-21) | $< 1200$ lógicos y $< 9\cdot 10^7$ Toffoli ($\approx 23\text{ min}$) o $< 1450$ y $< 7\cdot 10^7$ ($\approx 18\text{ min}$); $< 5\cdot 10^5$ físicos (`secp256k1`) | Superconductores, error físico uniforme $10^{-3}$, conectividad plana grado 4, ciclo $1\ \mu\text{s}$, reacción $10\ \mu\text{s}$, almacenamiento denso («yokes») y cultivo de estados mágicos; circuitos no públicos validados por zkVM SP1 (resumen, §II.B, fig. 2, pp. 1, 7–9) | Estimación publicada más baja hasta la fecha; introduce la distinción *fast-clock* vs. *slow-clock* y señala que un CRQC *fast-clock* con esos supuestos entraría en el orden de minutos, relevante para ataques *on-spend* en mempool |

### 4.2 Preprints no revisados por pares (`published`, no son consenso)

Al **2026-12-13**, los siguientes trabajos figuran como **preprints sin revisión por pares** en arXiv/ePrint y no deben citarse como resultados establecidos:

- **Litinski (2023)**, `arXiv:2306.08585v1` (resumen, fig. 2, §2–2.2): $\approx 6000$ qubits lógicos y $1{,}09\cdot 10^8$ Toffoli por clave aislada (los $5\cdot 10^7$ del título exigen amortizar $k \ge 11$ claves en paralelo); $\approx 6{,}9\cdot 10^6$ físicos y $\approx 10\text{ min}$ en fotónica de volumen activo con conexiones no locales (o $\approx 9{,}4\cdot 10^6$ y $38\text{ h}$ en 2D local), suponiendo error físico al 10 % del umbral y ciclo de $10\ \mu\text{s}$.
- **Schrottenloher (2026)**, `arXiv:2606.02235v1` · `ePrint 2026/1128` (resumen): reporta $\approx 1{,}5\,\%$ más qubits lógicos y $6{,}5\text{–}10\,\%$ menos Toffoli que Babbush et al. para cuerpos primos genéricos (solo cifras relativas en resumen).
- **Luo, Yang, Luo et al. (2026)**, `arXiv:2607.13816v3` (§1.2 Tabla 2, §6.1): 835 qubits lógicos y $2^{30{,}88} \approx 2{,}0\cdot 10^9$ Toffoli mediante inversión de Euclides extendido con registros compartidos y medidas a mitad de circuito; sin recuento físico.
- **Häner, Tripier, Young et al. (2026)**, `arXiv:2609.05625v1` · `ePrint 2026/1916` (resumen): $\approx 1450$ lógicos, $\approx 4\cdot 10^7$ Toffoli, $19\,397$ físicos y $\approx 25{,}7\text{ días}$ (63 % de éxito estimado) en iones atrapados («Walking Cat»). Ilustra el régimen *slow-clock*: relevante para exposición larga, no para la ventana de minutos de la mempool.
- **Jo y Lee (2026)**, `ePrint 2026/2014` (resumen): afirmación asintótica de $5n/2 + o(n)$ qubits y $\tilde{O}(n^2)$ Toffoli; requiere verificación independiente antes de usarse.

### 4.3 Por qué estas cifras no son consenso ni fechas de «Q-day»

- **Dependencia de supuestos no demostrados a escala:** las cifras físicas asumen tasas de error uniformes de $10^{-3}$ en todas las operaciones del ciclo, ausencia de errores correlacionados o suelos de error en cientos de miles de qubits, decodificación en tiempo real a $1\ \mu\text{s}$ y fábricas de estados mágicos sin cuellos de botella.
- **Circuitos no auditables públicamente en la cota más baja:** Babbush et al. (2026) validan su suma de puntos mediante una prueba de conocimiento cero (zkVM SP1 sobre 9000 entradas aleatorias; la v2 corrigió un fallo de solidez en esa prueba), por lo que sus circuitos concretos no han sido inspeccionados de forma independiente ([SCIENTIFIC_BACKGROUND §2.4](SCIENTIFIC_BACKGROUND.md#24-lectura-crítica)).
- **Diferencia entre arquitecturas *fast-clock* y *slow-clock*:** un sistema capaz de ejecutar Shor en días amenazaría claves en **exposición larga** (`P2PK`, reutilizadas, `P2TR`), mientras que atacar la **exposición corta** (mempool, ventana típica de ~10 min) exige tiempos de ejecución del orden de minutos y márgenes aún más exigentes en tiempo de ciclo y decodificación.
- **Sin extrapolación temporal:** pasar de recursos estimados a un año calendario («Q-day») requiere hipótesis no verificables sobre evolución de ingeniería, rendimiento industrial, refrigeración y corrección de errores. UMBRAL excluye por diseño ese tipo de pronósticos.

## 5. Contexto desde la evidencia de UMBRAL (#47, #91 y #92)

Los resultados de UMBRAL se separan estrictamente por clase de evidencia ([METHODOLOGY §2](../methodology/METHODOLOGY.md#2-clasificación-de-la-evidencia)) y **no** constituyen ninguna capacidad para atacar Bitcoin ni `secp256k1`:

| Clase de evidencia | Qué ha obtenido UMBRAL | Cifras verificadas y documento de origen | Qué NO implica |
|---|---|---|---|
| `hardware_measured` | Ejecuciones físicas en `ibm_marrakesh` (Heron r2; 156 qubits `published`, 8 usados a la vez) con las 7 comprobaciones de procedencia | Entrelazamiento GHZ certificado hasta 8 qubits ($F = 0{,}797$ en bruto, [ejecución 6](hardware-runs.md)); QFT/QPE con pérdida observada de $0{,}89\,\% \pm 0{,}12\,\%$ por `cz` ($m_{1/2} \approx 81$ `cz`, [ejecución 7](hardware-runs.md)); ECDLP de juguete con etiquetas compactas sobre $\mathbb{F}_5$ ([#91](https://github.com/clevervi/Umbral/issues/91), [ejecución 8](hardware-runs.md#ejecución-8-ecdlp-de-juguete-con-etiquetas-compactas-en-ibm_marrakesh)): señal sobre el azar en 5 de 6 circuitos del veredicto hasta 122 `cz` y profundidad 448, veredicto `inconclusive`, y sin señal o bajo el azar con $\approx 530$ `cz`; piezas reversibles plegadas hasta 120 `cz`, veredicto `pass` ([ejecución 9](hardware-runs.md#ejecución-9-piezas-de-aritmética-reversible-en-ibm_marrakesh)) | El circuito de #91 usa una tabla que enumera la curva entera sobre $\mathbb{F}_5$; no escala a 256 bits ni mide una tasa física uniforme $p$ para QEC |
| `simulated` | Recuentos exactos de la aritmética modular reversible de UMBRAL para Shor sobre curvas elípticas hasta $n = 256$ bits (sin tabla, con QFT semiclásica) | Línea base ([#47](https://github.com/clevervi/Umbral/issues/47)): **3594 qubits lógicos** y **$2{,}08\cdot 10^{10}$ Toffoli**; con división fusionada ([#142](https://github.com/clevervi/Umbral/issues/142)): **3337 qubits lógicos** y **$1{,}19\cdot 10^{10}$ Toffoli** ([aritmética reversible](reversible-arithmetic.md#el-algoritmo-de-shor-completo-hasta-256-bits)). Validado en simulador de bits con módulos de 256 bits, sin curvas ni claves reales | Son recuentos lógicos ideales sin QEC y siguen estando ~170–300× por encima de la variante de $7\cdot 10^7$ Toffoli de Babbush et al. (2026) |
| `estimated` | Modelo heurístico propio de código de superficie por ciclo y tabla de brecha frente a lo medido o disponible en QPU ([#92](https://github.com/clevervi/Umbral/issues/92)) | Con tasa física uniforme **supuesta** $p = 0{,}1\,\%$ ($p_{\text{th}} = 1\,\%$, ciclo $1\ \mu\text{s}$, sin fábricas ni decodificador real): para la carga de Babbush et al. (1450 lógicos, $7\cdot 10^7$ pasos) da $d = 25$, **$2{,}94\cdot 10^6$ físicos** y **$29{,}2\text{ min}$**; para el ECDLP base de UMBRAL da $d = 31$, **$1{,}10\cdot 10^7$ físicos** y **$7{,}5\text{ días}$**. Brecha frente a lo medido o disponible: ~181× en qubits entrelazados, ~3205× en qubits físicos frente a los 156 del chip (`published`), ~$8{,}64\cdot 10^5\times$ como cota inferior ($7\cdot 10^7$ Toffoli lógicos frente a $m_{1/2} \approx 81$ `cz` físicas) y ~$3{,}91\cdot 10^6\times$ en profundidad ([brecha hasta secp256k1](secp256k1-gap.md#5-brecha-por-dimensión)) | Ninguna fila del modelo usa una magnitud medida por UMBRAL como tasa física $p$ ([#140](https://github.com/clevervi/Umbral/issues/140)); el modelo es heurístico y conservador (~6× más qubits físicos que Babbush et al.) |
| `published` | Especificaciones de Bitcoin (BIPs), estimaciones de recursos de 2017–2026 y estándares NIST PQC | Secciones 1–4 de esta nota y [SCIENTIFIC_BACKGROUND §2–3](SCIENTIFIC_BACKGROUND.md#2-estimaciones-publicadas-de-recursos-no-reproducidas) | No reproducidas por UMBRAL; los preprints no tienen revisión por pares |
| `reproduced` | Ninguna estimación publicada de recursos de 256 bits ni simulación de ataque a Bitcoin | — | UMBRAL no afirma haber reproducido recuentos de terceros para 256 bits |
| `hypothesis` | Escenarios abiertos sobre ingeniería cuántica futura, adopción de consenso en Bitcoin y calendarios de migración | Viabilidad de mantener $p \le 10^{-3}$ uniforme con decodificación a $1\ \mu\text{s}$ en $10^5\text{–}10^6$ qubits sin suelos de error correlacionado; activación efectiva de BIP-360 (`Draft`) y eventuales soft forks de firmas post-cuánticas | Son hipótesis abiertas, no hechos ni predicciones de fecha |

Sin corrección de errores (`estimated`), extrapolar la pérdida agregada observada en #89 ($0{,}89\,\%$ por `cz`) sobre el circuito de logaritmo discreto de Beauregard de UMBRAL ($7{,}09\cdot 10^{10}$ `cz` en $n = 256$) da una retención de $10^{-2{,}75\cdot 10^8}$, y conservar la mitad de la señal en ese circuito exigiría un error por `cz` de $\varepsilon_{\max} = 9{,}78\cdot 10^{-12} \sim 10^{-11}$ ([brecha hasta secp256k1 §2](secp256k1-gap.md#2-curva-de-escalado-hasta-256-bits-estimated)). Incluso bajo el escenario ilustrativo extrapolado (`published` + `estimated`) desde el código de distancia 7 de Willow (Google Quantum AI, *Nature* 638, 920, 2025; hardware distinto, con cinco supuestos no demostrados), la carga de Babbush et al. requeriría $d = 75$, $2{,}51\cdot 10^7$ qubits físicos y $1{,}6\text{ h}$ ([brecha hasta secp256k1 §4](secp256k1-gap.md#sensibilidad-a-a-p_th-y-b-estimated)).

## 6. Limitaciones y fuentes primarias verificadas

### Limitaciones de esta nota

- **Estado cambiante de BIP-360 y del ecosistema:** BIP-360 está en `Draft` (v0.13.0) y su especificación ha cambiado en varias ocasiones entre 2024 y diciembre de 2026; cualquier cambio posterior en `bitcoin/bips` requerirá revalidar esta sección.
- **Preprints sin revisión por pares:** varias de las cotas más agresivas de 2023 y 2026 (Litinski 2023, Schrottenloher 2026, Luo et al. 2026, Häner et al. 2026, Jo y Lee 2026) son preprints a fecha **2026-12-13** y pueden revisarse o corregirse.
- **Sin análisis de cadena ni de costes PQC medidos aún:** conforme a UMBRAL-0008 no se miden UTXOs reales; los benchmarks propios de firmas post-cuánticas (ML-DSA y SLH-DSA) pertenecen a [#62](https://github.com/clevervi/Umbral/issues/62), todavía abierto.
- **Sin simulación QEC con decodificador en UMBRAL:** combinar clases de error reales en una tasa lógica requiere [#34](https://github.com/clevervi/Umbral/issues/34) y [#42](https://github.com/clevervi/Umbral/issues/42).

### Registro de fuentes primarias (fecha de consulta: 2026-12-13)

| Fuente | Identificador / versión verificada | Estado |
|---|---|---|
| BIP-16 (*Pay to Script Hash*) | `bitcoin/bips` `bip-0016.mediawiki` (asignado 2012-01-03) | Deployed |
| BIP-141 (*Segregated Witness*) | `bitcoin/bips` `bip-0141.mediawiki` (asignado 2015-12-21) | Deployed |
| BIP-340 (*Schnorr Signatures for secp256k1*) | `bitcoin/bips` `bip-0340.mediawiki` (asignado 2020-01-19) | Deployed |
| BIP-341 (*Taproot: SegWit version 1 spending rules*) | `bitcoin/bips` `bip-0341.mediawiki` (asignado 2020-01-19) | Deployed |
| BIP-342 (*Validation of Taproot Scripts*) | `bitcoin/bips` `bip-0342.mediawiki` (asignado 2020-01-19) | Deployed |
| BIP-350 (*Bech32m format for v1+ witness addresses*) | `bitcoin/bips` `bip-0350.mediawiki` (asignado 2020-12-16) | Deployed |
| BIP-360 (*Pay-to-Merkle-Root, P2MR*) | `bitcoin/bips` `bip-0360.mediawiki`, v0.13.0, commit `59520473c1` (2026-12-05) | **Draft** |
| Debate público BIP-360 | [Delving Bitcoin #2170](https://delvingbitcoin.org/t/major-bip-360-update/2170) (creado 2025-12-19, 22 entradas) | Discusión abierta |
| Roetteler, Naehrig, Svore, Lauter (2017) | ASIACRYPT 2017, pp. 241–270 · `doi:10.1007/978-3-319-70697-9_9` · `arXiv:1706.06752v3` | Revisado por pares |
| Aggarwal, Brennen, Lee, Santha, Tomamichel (2018) | *Ledger* 3 (2018) · `doi:10.5195/ledger.2018.127` · `arXiv:1710.10377v1` | Revisado por pares |
| Häner, Jaques, Naehrig, Roetteler, Soeken (2020) | PQCrypto 2020, pp. 425–444 · `doi:10.1007/978-3-030-44223-1_23` · `arXiv:2001.09580v1` | Revisado por pares |
| Litinski (2023) | `arXiv:2306.08585v1` (2023-06-14) | **Preprint (no revisado)** |
| NIST FIPS 204 (ML-DSA) y FIPS 205 (SLH-DSA) | `doi:10.6028/NIST.FIPS.204`, `doi:10.6028/NIST.FIPS.205` (2024-08-13) | Estándar publicado |
| Chevignard, Fouque, Schrottenloher (2026) | EUROCRYPT 2026 · `ePrint 2026/280` (rev. 2026-06-04) | Revisado por pares |
| Babbush, Zalcman, Gidney et al. (2026) | *PRX Quantum* 7, 031001 (2026-08-21) · `doi:10.1103/j3xf-bw18` · `arXiv:2603.28846v2` · `ePrint 2026/625` | Revisado por pares |
| Schrottenloher (2026) | `arXiv:2606.02235v1` · `ePrint 2026/1128` (2026-06-01) | **Preprint (no revisado)** |
| Luo, Yang, Luo et al. (2026) | `arXiv:2607.13816v3` (rev. 2026-09-05) | **Preprint (no revisado)** |
| Häner, Tripier, Young et al. (2026) | `arXiv:2609.05625v1` · `ePrint 2026/1916` (2026-09-04) | **Preprint (no revisado)** |
| Jo y Lee (2026) | `ePrint 2026/2014` (2026-09-14) | **Preprint (no revisado)** |
