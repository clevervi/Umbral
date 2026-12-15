# UMBRAL-0016 — Selección de bibliotecas PQC para ML-DSA (FIPS 204) y SLH-DSA (FIPS 205)

- Estado: Aceptada
- Fecha: 2026-12-15
- Issue: [#16](https://github.com/clevervi/Umbral/issues/16) (clave de plan `R06`; desbloquea [#62](https://github.com/clevervi/Umbral/issues/62))

## Contexto

[#62](https://github.com/clevervi/Umbral/issues/62) requiere medir costes computacionales (`keygen`, firma, verificación) y tamaños de clave/firma de los estándares post-cuánticos de firma del NIST — **ML-DSA** ([FIPS 204](https://doi.org/10.6028/NIST.FIPS.204), agosto 2024) y **SLH-DSA** ([FIPS 205](https://doi.org/10.6028/NIST.FIPS.205), agosto 2024) — en el runner gratuito de GitHub Actions (`ubuntu-latest`, Python 3.12–3.14), junto con una referencia clásica **ECDSA secp256k1**, sin implementar primitivas criptográficas propias ni depender de compilaciones opacas o credenciales.

Para tomar la decisión sobre evidencia empírica directa y no sobre documentación de terceros, se construyó el evaluador reproducible [`scripts/pqc_eval.py`](../../scripts/pqc_eval.py) junto con un subconjunto curado de 10 vectores oficiales `sigVer` (interfaz externa, modo puro, casos válidos e inválidos) extraídos de `usnistgov/ACVP-Server` (`c719d09ba78c58c8a2083f0967c23fafb2e088bc`) en [`tests/data/pqc_nist_kats.json`](../../tests/data/pqc_nist_kats.json), ejecutado en `ubuntu-latest` (Python 3.12 y 3.14) en el run [pqc-eval #49440507016](https://github.com/clevervi/Umbral/actions/runs/49440507016).

## Evidencia empírica comparativa (run [#49440507016](https://github.com/clevervi/Umbral/actions/runs/49440507016), 2026-12-15)

| Candidata (versión PyPI) | Licencia | Install `uv` (3.12 / 3.14) | Import / compilación | Tamaño venv | ML-DSA (FIPS 204) | SLH-DSA (FIPS 205) | ECDSA secp256k1 | KATs NIST ACVP | Observación verificada |
|---|---|---|---|---|---|---|---|---|---|
| **`cryptography` 51.0.1** (OpenSSL 3.5+ en wheels `abi3`) | Apache-2.0 OR BSD-3-Clause | 0,60 s / 0,32 s | 0,014 s / 0,014 s | 15,7 MiB | 3/3 (`44/65/87`) | **0/12** (ausente) | Sí | **6/6** (FIPS 204) | Pasa `ML-DSA-44 tc_id=3` (`ctx=255 B`); biblioteca madura y auditada; sin SLH-DSA en 51.0.1. |
| **`pqcrypto` 1.0.0** (Rust PyO3/maturin, wheels `abi3`) | Apache-2.0 | 0,41 s / 0,19 s | 0,008 s / 0,007 s | 2,7 MiB | 3/3 (`44/65/87`) | **12/12** (`SHA2`/`SHAKE` × `128/192/256` × `s/f`) | No | **9/10** (**4/4** FIPS 205, 5/6 FIPS 204) | Pasa 15/15 round-trip + rechazo de alteración e interoperabilidad 6/6 con `cryptography`; **bug upstream confirmado** en `backbone-ml-dsa 0.2.0` (`src/sign.rs` rechaza `prefix.len() > 255` tras añadir 2 bytes de cabecera, fallando contextos legales FIPS 204 de 254–255 B). |
| **`liboqs-python` 0.17.0** (wrapper `ctypes` de `liboqs` C) | MIT | 0,47 s / 0,17 s (solo wrapper) | **467,7 s (~7,8 min)** compilación C al importar | 0,1 MiB en venv + instalación fuera de venv en `~/_oqs` | No verificado (Doc: sí, requiere build) | No verificado (el primer `sign()` lanzó `RuntimeError: Can not sign message`) | No | No ejecutados (el sondeo abortó tras 467,7 s) | En el primer `import oqs` ejecuta `git clone --branch=0.17.0` desde GitHub (tag mutable fuera de `uv.lock`) y compila `liboqs` con `cmake --build --parallel 4`, violando reproducibilidad sin red y el modelo de cadena de suministro ([threat-model T4](../architecture/threat-model.md)). |

**Prueba cruzada de interoperabilidad ML-DSA (`pqcrypto 1.0.0` ↔ `cryptography 51.0.1`):** 6/6 verificaciones bidireccionales en verde tanto en Python 3.12 como en 3.14 (`ML-DSA-44`, `ML-DSA-65`, `ML-DSA-87`, con `context=b""` y `context=b"umbral-r06-ctx"`, más rechazo de firma alterada en 1 bit).

## Alternativas consideradas

1. **Solo `liboqs-python`:** descartada como dependencia de CI/benchmarks por el coste de ~7,8 min por compilación en frío en cada runner, la descarga implícita vía `git clone` de un tag mutable al importar (incompatible con `uv.lock` y T4) y la dependencia de toolchain C externa (`git`, `cmake`, `gcc`) escribiendo fuera de `.venv`.
2. **Solo `pyca/cryptography`:** descartada como única biblioteca porque no implementa SLH-DSA (FIPS 205) en 51.0.1, incumpliendo el criterio de aceptación de `#16`.
3. **Solo `pqcrypto`:** descartada como única biblioteca por dos razones demostradas: (a) carece de referencia clásica ECDSA `secp256k1` para `#62`, y (b) `backbone-ml-dsa 0.2.0` presenta el defecto confirmado de longitud máxima de contexto en FIPS 204 (`|ctx| ∈ {254, 255}`) y los crates `backbone-*` declaran no haber pasado auditoría formal de seguridad.
4. **Combinación complementaria `cryptography` (FIPS 204 + secp256k1) + `pqcrypto` (FIPS 205 SLH-DSA), aislada en un extra opcional `pqc` al implementar `#62` (elegida).**

## Decisión

Se adopta la **opción 4** para los experimentos y benchmarks PQC de UMBRAL (`#62`):

- **`cryptography >= 51.0.1`** (`Apache-2.0 OR BSD-3-Clause`, OpenSSL 3.5+) para **ML-DSA (FIPS 204: `ML-DSA-44`, `ML-DSA-65`, `ML-DSA-87`)**, **ML-KEM (FIPS 203)** cuando se mida, y la referencia clásica **ECDSA `secp256k1`**.
- **`pqcrypto >= 1.0.0`** (`Apache-2.0`, Rust PyO3) para los **12 conjuntos de parámetros SLH-DSA (FIPS 205)** y como oráculo secundario de interoperabilidad en pruebas (nunca para criptografía en producción).
- Ambas bibliotecas se incorporarán como un extra opcional dedicado (`pqc`) en `pyproject.toml` y `uv.lock` dentro del alcance de [#62](https://github.com/clevervi/Umbral/issues/62), manteniendo el núcleo (`umbral.core`) libre de dependencias adicionales ([UMBRAL-0004](UMBRAL-0004-motores-como-adaptadores-opcionales.md), [UMBRAL-0010](UMBRAL-0010-version-de-python-y-extras.md)).

### Conjuntos de parámetros cubiertos y tamaños verificados

| Estándar | Conjunto de parámetros | Biblioteca asignada | Clave pública (B) | Clave secreta (B) | Firma (B) | Verificación en CI |
|---|---|---|---:|---:|---:|---|
| FIPS 204 | `ML-DSA-44` | `cryptography` | 1 312 | 32 (semilla) | 2 420 | Round-trip + tamper + KAT ACVP (`tc_id=3,12`) + interop |
| FIPS 204 | `ML-DSA-65` | `cryptography` | 1 952 | 32 (semilla) | 3 309 | Round-trip + tamper + KAT ACVP (`tc_id=32,33`) + interop |
| FIPS 204 | `ML-DSA-87` | `cryptography` | 2 592 | 32 (semilla) | 4 627 | Round-trip + tamper + KAT ACVP (`tc_id=63,66`) + interop |
| FIPS 205 | `SLH-DSA-SHA2-128s` | `pqcrypto` | 32 | 64 | 7 856 | Round-trip + tamper + KAT ACVP (`tc_id=256,258`) |
| FIPS 205 | `SLH-DSA-SHA2-128f` | `pqcrypto` | 32 | 64 | 17 088 | Round-trip + tamper |
| FIPS 205 | `SLH-DSA-SHA2-192s` | `pqcrypto` | 48 | 96 | 16 224 | Round-trip + tamper |
| FIPS 205 | `SLH-DSA-SHA2-192f` | `pqcrypto` | 48 | 96 | 35 664 | Round-trip + tamper |
| FIPS 205 | `SLH-DSA-SHA2-256s` | `pqcrypto` | 64 | 128 | 29 792 | Round-trip + tamper |
| FIPS 205 | `SLH-DSA-SHA2-256f` | `pqcrypto` | 64 | 128 | 49 856 | Round-trip + tamper |
| FIPS 205 | `SLH-DSA-SHAKE-128s` | `pqcrypto` | 32 | 64 | 7 856 | Round-trip + tamper |
| FIPS 205 | `SLH-DSA-SHAKE-128f` | `pqcrypto` | 32 | 64 | 17 088 | Round-trip + tamper + KAT ACVP (`tc_id=94,98`) |
| FIPS 205 | `SLH-DSA-SHAKE-192s` | `pqcrypto` | 48 | 96 | 16 224 | Round-trip + tamper |
| FIPS 205 | `SLH-DSA-SHAKE-192f` | `pqcrypto` | 48 | 96 | 35 664 | Round-trip + tamper |
| FIPS 205 | `SLH-DSA-SHAKE-256s` | `pqcrypto` | 64 | 128 | 29 792 | Round-trip + tamper |
| FIPS 205 | `SLH-DSA-SHAKE-256f` | `pqcrypto` | 64 | 128 | 49 856 | Round-trip + tamper |
| Clásico (ref.) | `ECDSA secp256k1` (SHA-256) | `cryptography` | — | — | — | Round-trip + tamper (tamaños se medirán en #62) |

*Nota sobre FN-DSA (FIPS 206):* sigue sin versión final publicada por NIST y `pqcrypto 1.0.0` retiró su módulo experimental; queda fuera de alcance hasta su estandarización definitiva.

## Justificación

- **100 % de conformidad KAT sobre el reparto elegido:** 6/6 vectores oficiales NIST ACVP FIPS 204 en verde con `cryptography` + 4/4 vectores oficiales NIST ACVP FIPS 205 en verde con `pqcrypto` = **10/10 KATs verificados**, evitando el bug `|ctx| ≥ 254` de `backbone-ml-dsa 0.2.0`.
- **Reproducibilidad y cadena de suministro:** ambos paquetes distribuyen wheels `abi3` precompilados en PyPI (Linux x86-64/aarch64, macOS, Windows), se instalan juntos en `< 0,5 s` sin compilador C/Rust, y quedan fijados por hash en `uv.lock` sin descargas en tiempo de importación.
- **Licencias compatibles:** `Apache-2.0` (`pqcrypto`) y `Apache-2.0 OR BSD-3-Clause` (`cryptography`), totalmente compatibles con la licencia Apache-2.0 de UMBRAL ([UMBRAL-0009](UMBRAL-0009-licencia.md)).
- **Rigurosidad comparativa en `#62`:** los tiempos de `ML-DSA` (OpenSSL C/ASM vía `cryptography`) y `SLH-DSA` (Rust vía `pqcrypto`) provienen de dos implementaciones distintas; por tanto, los informes de `#62` registrarán explícitamente biblioteca, versión y compilación de cada fila y nunca atribuirán diferencias de velocidad únicamente al algoritmo sin separar el factor de implementación.

## Consecuencias

- [#62](https://github.com/clevervi/Umbral/issues/62) queda desbloqueado en cuanto a decisión de biblioteca y podrá definir el extra `pqc` en `pyproject.toml` / `uv.lock`.
- El workflow [`.github/workflows/pqc-eval.yml`](../../.github/workflows/pqc-eval.yml) mantiene la verificación automatizada del stack elegido (10/10 KATs, 15 esquemas, interoperabilidad) y permite re-evaluar las 3 candidatas bajo demanda (`include_all_candidates=true`).
- **Disparadores de revisión futura:**
  1. Si `pyca/cryptography` incorpora soporte nativo de **SLH-DSA (FIPS 205)**, se abrirá una nueva decisión para unificar ML-DSA y SLH-DSA sobre `cryptography` y retirar `pqcrypto`.
  2. Si `liboqs-python` publica wheels `manylinux` autocontenidos con `liboqs.so` precompilado (sin `git clone` en `import`), podrá re-evaluarse como referencia adicional de rendimiento C/AVX2.
  3. No se utilizará `pqcrypto` para fines de seguridad productiva; su uso se limita estrictamente a experimentación y benchmarking en UMBRAL ([UMBRAL-0008](UMBRAL-0008-alcance-cientifico-y-etica.md)).

## Referencias

- NIST FIPS 203 (ML-KEM), agosto 2024 — `doi:10.6028/NIST.FIPS.203`
- NIST FIPS 204 (ML-DSA), agosto 2024 — `doi:10.6028/NIST.FIPS.204`
- NIST FIPS 205 (SLH-DSA), agosto 2024 — `doi:10.6028/NIST.FIPS.205`
- NIST ACVP-Server (`ML-DSA-sigVer-FIPS204` y `SLH-DSA-sigVer-FIPS205`), commit `c719d09ba78c58c8a2083f0967c23fafb2e088bc` — https://github.com/usnistgov/ACVP-Server (consultado 2026-12-15)
- `pyca/cryptography` 51.0.1 — https://pypi.org/project/cryptography/ (consultado 2026-12-15)
- `backbone-hq/pqcrypto` 1.0.0 y `backbone-hq/pqcrypto-rust` (`backbone-ml-dsa 0.2.0`) — https://pypi.org/project/pqcrypto/ (consultado 2026-12-15)
- Open Quantum Safe `liboqs-python` 0.17.0 / `liboqs` 0.17.0 — https://pypi.org/project/liboqs-python/ (consultado 2026-12-15)
