# Benchmarks PQC: ML-DSA (FIPS 204), SLH-DSA (FIPS 205) y referencia ECDSA secp256k1

- **Issue:** [#62](https://github.com/clevervi/Umbral/issues/62) (clave de plan `X91`, M9)
- **Decisión de bibliotecas:** [UMBRAL-0016](../decisions/UMBRAL-0016-biblioteca-pqc.md) (`#16`)
- **Código reproducible:** [`src/umbral/research/pqc.py`](../../src/umbral/research/pqc.py) · [`tests/correctness/test_pqc.py`](../../tests/correctness/test_pqc.py)
- **Evidencia verificada en GitHub Actions:** [`pqc-eval` #49460095118](https://github.com/clevervi/Umbral/actions/runs/49460095118) (artefacto `pqc-benchmark-results`, `2026-12-15T04:06:29+00:00`)

> **Alcance y exclusiones ([UMBRAL-0008](../decisions/UMBRAL-0008-alcance-cientifico-y-etica.md)):** UMBRAL **no** implementa primitivas criptográficas propias ni realiza afirmaciones de seguridad propias sobre estos estándares o bibliotecas. Las cifras de esta página son mediciones empíricas de rendimiento y tamaños de artefactos sobre implementaciones externas en un runner estándar de GitHub Actions (`simulated`/CPU benchmark, no ejecución QPU).

---

## 1. Entorno, versiones y protocolo de medición

- **Runner:** `ubuntu-latest` · CPU `AMD EPYC 9V74 80-Core Processor` (4 vCPU asignados, `x86_64`, AVX2/AVX-512)
- **Python:** `3.12.16`
- **Bibliotecas medidas (extra opcional `pqc`):**
  - `cryptography==51.0.1` (OpenSSL 3.5+ en C/ASM): `ECDSA-secp256k1` (SHA-256), `ML-DSA-44`, `ML-DSA-65`, `ML-DSA-87`.
  - `pqcrypto==1.0.0` (Rust PyO3): los 12 conjuntos `SLH-DSA` (`SHA2`/`SHAKE` × `128/192/256` × `s/f`).
- **Carga de prueba:** mensaje fijo de 256 bytes (`DEFAULT_MESSAGE`); en cada esquema se ejecuta primero `keygen → sign → verify` y se comprueba el rechazo explícito tanto de firma alterada en 1 bit como de mensaje alterado en 1 bit.
- **Verificación KAT oficial:** antes del benchmark se validan los **10/10 vectores oficiales `sigVer` de NIST ACVP** ([`tests/data/pqc_nist_kats.json`](../../tests/data/pqc_nist_kats.json), `usnistgov/ACVP-Server@c719d09`): 6/6 FIPS 204 en `cryptography` y 4/4 FIPS 205 en `pqcrypto`.
- **Calibración de lotes y estadística:** 2 iteraciones de calentamiento (`warmup=2`); calibración automática de `batch` para que cada muestra rápida supere `5 ms` (`max_batch=200`), reduciendo ruido de resolución del reloj; `n = 21` repeticiones por operación rápida (`n = 9` si una llamada aislada supera `50 ms`). Los intervalos de confianza al 95 % se calculan por remuestreo bootstrap determinista de la mediana (`1000` remuestreos, [`umbral.benchmarking.stats.summarize_samples`](../../src/umbral/benchmarking/stats.py)).

> **Advertencia de comparabilidad:** `ECDSA-secp256k1` y `ML-DSA` corren sobre OpenSSL (C/ASM) mientras que `SLH-DSA` corre sobre Rust (`pqcrypto`). Por tanto, las diferencias de tiempo reflejan **tanto el coste algorítmico como la implementación y la aceleración de hardware disponible** (por ejemplo, instrucciones SHA-NI en EPYC para `SLH-DSA-SHA2-*` frente a Keccak software para `SLH-DSA-SHAKE-*`). Además, la sonda del runner ([runner-probe.md](runner-probe.md)) demuestra que `ubuntu-latest` alterna entre AMD EPYC e Intel Xeon entre corridas; los tiempos absolutos corresponden únicamente a la máquina y fecha registradas arriba.

---

## 2. Tamaños medidos de clave y firma (bytes)

| Esquema | Estándar | Nivel NIST | Biblioteca | Clave pública (B) | Clave secreta (B) | Firma (B) | Ratio firma vs ECDSA |
|---|---|---:|---|---:|---:|---:|---:|
| `ECDSA-secp256k1` | SEC 2 / FIPS 186-5 | clásico | `cryptography` | 33 | 32 (`scalar`) | 71 (71–72 DER) | 1,0× |
| `ML-DSA-44` | FIPS 204 | 2 | `cryptography` | 1 312 (39,8×) | 32 (`seed`) | 2 420 | 34,1× |
| `ML-DSA-65` | FIPS 204 | 3 | `cryptography` | 1 952 (59,2×) | 32 (`seed`) | 3 309 | 46,6× |
| `ML-DSA-87` | FIPS 204 | 5 | `cryptography` | 2 592 (78,5×) | 32 (`seed`) | 4 627 | 65,2× |
| `SLH-DSA-SHA2-128s` | FIPS 205 | 1 | `pqcrypto` | 32 (1,0×) | 64 (`expanded`) | 7 856 | 110,6× |
| `SLH-DSA-SHA2-128f` | FIPS 205 | 1 | `pqcrypto` | 32 (1,0×) | 64 (`expanded`) | 17 088 | 240,7× |
| `SLH-DSA-SHA2-192s` | FIPS 205 | 3 | `pqcrypto` | 48 (1,5×) | 96 (`expanded`) | 16 224 | 228,5× |
| `SLH-DSA-SHA2-192f` | FIPS 205 | 3 | `pqcrypto` | 48 (1,5×) | 96 (`expanded`) | 35 664 | 502,3× |
| `SLH-DSA-SHA2-256s` | FIPS 205 | 5 | `pqcrypto` | 64 (1,9×) | 128 (`expanded`) | 29 792 | 419,6× |
| `SLH-DSA-SHA2-256f` | FIPS 205 | 5 | `pqcrypto` | 64 (1,9×) | 128 (`expanded`) | 49 856 | 702,2× |
| `SLH-DSA-SHAKE-128s` | FIPS 205 | 1 | `pqcrypto` | 32 (1,0×) | 64 (`expanded`) | 7 856 | 110,6× |
| `SLH-DSA-SHAKE-128f` | FIPS 205 | 1 | `pqcrypto` | 32 (1,0×) | 64 (`expanded`) | 17 088 | 240,7× |
| `SLH-DSA-SHAKE-192s` | FIPS 205 | 3 | `pqcrypto` | 48 (1,5×) | 96 (`expanded`) | 16 224 | 228,5× |
| `SLH-DSA-SHAKE-192f` | FIPS 205 | 3 | `pqcrypto` | 48 (1,5×) | 96 (`expanded`) | 35 664 | 502,3× |
| `SLH-DSA-SHAKE-256s` | FIPS 205 | 5 | `pqcrypto` | 64 (1,9×) | 128 (`expanded`) | 29 792 | 419,6× |
| `SLH-DSA-SHAKE-256f` | FIPS 205 | 5 | `pqcrypto` | 64 (1,9×) | 128 (`expanded`) | 49 856 | 702,2× |

*Nota sobre representaciones:* `ECDSA-secp256k1` usa punto SEC1 comprimido (33 B; sin comprimir son 65 B) y firma DER variable (70–72 B, mediana medida 71 B, rango observado 71–72 B; Schnorr BIP-340 usa 32 B de clave pública *x-only* y 64 B de firma fija). `cryptography` serializa la clave privada ML-DSA en su formato compacto de semilla de 32 B (`private_bytes_raw()`), mientras que la forma expandida según FIPS 204 Tabla 2 es de 2 560 / 4 032 / 4 896 B respectivamente.

---

## 3. Tiempos medidos por operación — mediana e IC bootstrap 95 % (ms)

Todas las cifras provienen directamente de [`pqc-eval` #49460095118](https://github.com/clevervi/Umbral/actions/runs/49460095118) (`AMD EPYC 9V74`, Python `3.12.16`):

| Esquema | Biblioteca | `keygen` ms [IC 95 %] | `sign` ms [IC 95 %] | `verify` ms [IC 95 %] | `n` (kg/s/v) | `batch` (kg/s/v) |
|---|---|---:|---:|---:|---|---|
| `ECDSA-secp256k1` | `cryptography` | 0,343 [0,335, 0,345] | 0,343 [0,342, 0,345] | 0,311 [0,311, 0,312] | 21/21/21 | 11/15/16 |
| `ML-DSA-44` | `cryptography` | 0,039 [0,039, 0,039] | 0,122 [0,106, 0,126] | 0,026 [0,026, 0,026] | 21/21/21 | 126/39/189 |
| `ML-DSA-65` | `cryptography` | 0,075 [0,075, 0,075] | 0,204 [0,186, 0,215] | 0,040 [0,040, 0,040] | 21/21/21 | 68/26/124 |
| `ML-DSA-87` | `cryptography` | 0,084 [0,084, 0,084] | 0,217 [0,204, 0,235] | 0,061 [0,061, 0,061] | 21/21/21 | 57/17/82 |
| `SLH-DSA-SHA2-128s` | `pqcrypto` | 30,11 [30,10, 30,14] | 229,8 [229,1, 232,2] | 0,228 [0,228, 0,228] | 21/9/21 | 1/1/23 |
| `SLH-DSA-SHA2-128f` | `pqcrypto` | 0,463 [0,463, 0,464] | 10,97 [10,96, 10,97] | 0,684 [0,683, 0,685] | 21/21/21 | 11/1/8 |
| `SLH-DSA-SHA2-192s` | `pqcrypto` | 48,28 [48,27, 48,31] | 550,3 [549,5, 556,6] | 0,496 [0,495, 0,496] | 21/9/21 | 1/1/11 |
| `SLH-DSA-SHA2-192f` | `pqcrypto` | 0,754 [0,753, 0,754] | 23,08 [23,06, 23,12] | 1,18 [1,18, 1,18] | 21/21/21 | 7/1/5 |
| `SLH-DSA-SHA2-256s` | `pqcrypto` | 30,74 [30,70, 30,76] | 505,3 [504,9, 505,5] | 0,662 [0,661, 0,663] | 21/9/21 | 1/1/8 |
| `SLH-DSA-SHA2-256f` | `pqcrypto` | 1,93 [1,93, 1,93] | 45,94 [45,90, 45,96] | 1,20 [1,20, 1,20] | 21/21/21 | 3/1/5 |
| `SLH-DSA-SHAKE-128s` | `pqcrypto` | 107,2 [107,1, 107,8] | 814,5 [813,9, 815,9] | 0,834 [0,833, 0,834] | 9/9/21 | 1/1/6 |
| `SLH-DSA-SHAKE-128f` | `pqcrypto` | 1,67 [1,66, 1,67] | 38,97 [38,95, 39,08] | 2,31 [2,31, 2,32] | 21/21/21 | 3/1/3 |
| `SLH-DSA-SHAKE-192s` | `pqcrypto` | 155,4 [155,4, 155,6] | 1 407,4 [1 406,1, 1 415,6] | 1,17 [1,17, 1,18] | 9/9/21 | 1/1/5 |
| `SLH-DSA-SHAKE-192f` | `pqcrypto` | 2,43 [2,43, 2,44] | 62,99 [62,86, 63,43] | 3,39 [3,38, 3,39] | 21/9/21 | 3/1/2 |
| `SLH-DSA-SHAKE-256s` | `pqcrypto` | 103,3 [103,0, 103,7] | 1 239,8 [1 238,8, 1 240,4] | 1,70 [1,70, 1,70] | 9/9/21 | 1/1/3 |
| `SLH-DSA-SHAKE-256f` | `pqcrypto` | 6,43 [6,43, 6,47] | 130,0 [129,8, 130,1] | 3,36 [3,36, 3,36] | 21/9/21 | 3/1/2 |

---

## 4. Observaciones empíricas principales

1. **ML-DSA frente a ECDSA `secp256k1` (ambos en OpenSSL vía `cryptography`):** en CPU x86-64, las tres variantes ML-DSA resultaron más rápidas que ECDSA `secp256k1` tanto en `keygen` (4,1×–8,8×), `sign` (1,6×–2,8×) como en `verify` (5,1×–12,0×). El cuello de botella práctico de ML-DSA no es la latencia de CPU, sino el **ancho de banda y almacenamiento**: claves públicas 39,8×–78,5× mayores y firmas 34,1×–65,2× mayores que ECDSA.
2. **Compromiso `-s` (firma compacta) frente a `-f` (firma rápida) en SLH-DSA:** las variantes `-s` reducen el tamaño de firma a ~45 %–60 % de las `-f` (por ejemplo, `7 856 B` vs `17 088 B` en nivel 1 y `29 792 B` vs `49 856 B` en nivel 5) y aceleran `verify` (~1,8×–3,0×), pero multiplican `sign` por ~9,5×–23,8× (`229,8 ms` vs `10,97 ms` en `SHA2-128`; `1 407,4 ms` vs `62,99 ms` en `SHAKE-192`).
3. **`SHA2` frente a `SHAKE` en `pqcrypto` sobre AMD EPYC 9V74:** a igual nivel NIST y tamaño de firma idéntico, `SLH-DSA-SHA2-*` es ~2,4×–3,7× más rápido que `SLH-DSA-SHAKE-*` en las tres operaciones, coherente con aceleración hardware SHA-2 en x86-64 frente a SHAKE256/Keccak sin extensión dedicada en el runner.
4. **Implicaciones para protocolos con espacio de testigo limitado (véase [bitcoin-quantum-threat.md](bitcoin-quantum-threat.md)):** incluso el esquema PQC de firma más compacto estandarizado (`ML-DSA-44`, `2 420 B`) multiplica por **~34×** una firma ECDSA DER (`71 B`), mientras que `SLH-DSA-SHA2-128s` (`7 856 B`, con clave pública mínima de `32 B`) la multiplica por **~111×** y `SLH-DSA-*-256f` (`49 856 B`) por **~702×**. Esto cuantifica localmente el coste en espacio de bloque/testigo discutido en el borrador BIP-360.

---

## 5. Reproducción local o en GitHub Actions

En GitHub Actions (sin instalar nada localmente):

- Lanzar el workflow manual [`.github/workflows/pqc-eval.yml`](../../.github/workflows/pqc-eval.yml) (`workflow_dispatch`), que ejecuta `tests/correctness/test_pqc.py` y `python -m umbral.research.pqc` con `uv sync --locked --extra pqc`.

En cualquier máquina con `uv` y Python ≥ 3.12:

```bash
uv sync --locked --extra pqc
uv run --locked pytest tests/correctness/test_pqc.py -ra
uv run --locked python -m umbral.research.pqc \
  --output-json results/pqc-benchmark.json \
  --output-md results/pqc-benchmark.md
```

## Referencias

- NIST FIPS 204 (*Module-Lattice-Based Digital Signature Standard*), agosto 2024 — `doi:10.6028/NIST.FIPS.204`
- NIST FIPS 205 (*Stateless Hash-Based Digital Signature Standard*), agosto 2024 — `doi:10.6028/NIST.FIPS.205`
- NIST ACVP-Server (`ML-DSA-sigVer-FIPS204` y `SLH-DSA-sigVer-FIPS205`), commit `c719d09ba78c58c8a2083f0967c23fafb2e088bc` — https://github.com/usnistgov/ACVP-Server
- [UMBRAL-0016](../decisions/UMBRAL-0016-biblioteca-pqc.md) — Selección de bibliotecas PQC (`#16`)
- [bitcoin-quantum-threat.md](bitcoin-quantum-threat.md) — Amenaza cuántica a Bitcoin y BIP-360 (`#63`)
