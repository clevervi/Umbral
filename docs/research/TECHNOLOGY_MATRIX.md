# Matriz tecnológica

Fecha de consulta de todas las fuentes: **2026-12-10**. Versiones obtenidas de PyPI (`pip index versions`) ese día.
Leyenda de estado: **Doc** = afirmado por documentación oficial, no verificado aquí · **Verif.** = verificado empíricamente en GitHub Actions (instalación y GHZ de 3 qubits en [#12](https://github.com/clevervi/Umbral/issues/12); límites de qubits en [engine-limits.md](engine-limits.md), [#13](https://github.com/clevervi/Umbral/issues/13)).

> Ninguna celda de rendimiento contiene cifras: no se publicarán hasta medirlas con el protocolo de [METHODOLOGY](../methodology/METHODOLOGY.md). No se asume que un motor sea superior en general.

## 1. Motores de simulación

| Motor (paquete, versión) | Licencia | Métodos relevantes | Cuándo conviene (hipótesis a verificar) | Limitaciones | CPU / runner estándar | Decisión |
|---|---|---|---|---|---|---|
| **Cirq** (`cirq-core` 1.7.0) + **qsim** (`qsimcirq` 0.22.1) | Apache-2.0 | Statevector (qsim, C++ con SIMD y fusión de puertas, f32 por defecto) | Circuitos generales densos hasta el techo de memoria; muchas puertas | Memoria exponencial; qsim publica poco (0.22.x desde 2025) → riesgo de mantenimiento | **Verif.** ([§5.1](#51-matriz-de-instalación-de-motores-12)): Python 3.12–3.14; en 3.14 compila `contourpy` desde fuente | **Adoptado**: adaptador `qsim` ([#32](https://github.com/clevervi/Umbral/issues/32)) |
| **Qiskit** 2.6.3 + **Aer** 0.18.4 | Apache-2.0 | Statevector, density matrix, MPS, stabilizer, ruido | Comparar métodos dentro de un mismo motor; ruido; MPS para baja entrelazamiento | Qiskit 2.x requiere Python ≥ 3.10; API cambia entre versiones mayores | **Verif.** ([§5.1](#51-matriz-de-instalación-de-motores-12)): Python 3.12–3.14 | **Adoptado**: adaptador `aer` ([#33](https://github.com/clevervi/Umbral/issues/33)) |
| **Stim** 1.16.0 | Apache-2.0 | Tableau/estabilizadores, muestreo de detectores | Circuitos Clifford y QEC a gran escala (polinómico) | Solo Clifford (+ ruido de Pauli) | **Verif.** ([§5.1](#51-matriz-de-instalación-de-motores-12)): Python 3.12–3.14 | **Adoptar** para QEC ([#34](https://github.com/clevervi/Umbral/issues/34)) |
| **quimb** 1.16.0 + **cotengra** 0.8.4 | Apache-2.0 | MPS, contracción de redes tensoriales, optimización de rutas | Amplitudes individuales, circuitos poco profundos/anchos, baja entrelazamiento | Coste muy dependiente de la ruta; MPS con truncamiento = aproximado | **Verif.** ([§5.1](#51-matriz-de-instalación-de-motores-12)): Python 3.12–3.14 | **Adoptar** ([#35](https://github.com/clevervi/Umbral/issues/35)) |
| **NVIDIA CUDA-Q** (`cudaq` 0.17.0) | Apache-2.0 (código); 12 dependencias binarias propietarias de NVIDIA (§5.1) | `qpp-cpu` (statevector CPU, OpenMP); resto de targets orientados a GPU | Solo si en CPU aporta algo frente a qsim/Aer | Doc: no requiere GPU, pero CPU >28 qubits "lleva mucho tiempo"; su ventaja es GPU, ausente en runners estándar | **Verif.** ([§5.1](#51-matriz-de-instalación-de-motores-12)): instala y ejecuta GHZ en `qpp-cpu`, Python 3.12–3.14 | **No adoptar `qpp-cpu`** ([UMBRAL-0017](../decisions/UMBRAL-0017-cuda-q-en-cpu.md)): más lento que qsim y Aer en todo lo medido ([informe](cudaq-cpu.md)) |
| **Motor de referencia propio** (NumPy) | Apache-2.0 | Statevector f64 sin optimizar | Oráculo de corrección; Core sin extras | Lento; ≤ ~20 qubits | Siempre disponible | **Implementar** ([#30](https://github.com/clevervi/Umbral/issues/30)) |
| PyMatching 2.4.0 | Apache-2.0 | Decodificador MWPM (sparse blossom) | Decodificación de QEC con Stim | Solo decodificación por matching | **Verif.** ([`qec-eval` #50628515905](https://github.com/clevervi/Umbral/actions/runs/50628515905)) | **Adoptado** en extra `qec` con Stim ([#42](https://github.com/clevervi/Umbral/issues/42)) |
| Qualtran | Apache-2.0 | Estimación de recursos (Toffoli/T, qubits) | Recuento de recursos de aritmética y ECDLP | Dependencia grande | Doc | **Evaluar** en [#47](https://github.com/clevervi/Umbral/issues/47) |

### Techo teórico de memoria (statevector)

Memoria = 2ⁿ × bytes por amplitud: complex128 = 16 B, complex64 = 8 B. n = 28 → 4 GiB (f64); n = 29 → 8 GiB (f64); n = 30 → 16 GiB (f64) / 8 GiB (f32). Con 16 GB nominales y memoria del sistema ocupada, el límite práctico esperado está en torno a 29 qubits (f64) o 30 (f32). **Medido** en [#13](https://github.com/clevervi/Umbral/issues/13), con 90 segundos por ejecución y sin devolver las 2ⁿ probabilidades: 29 qubits (Aer, f64) y 30 (qsim, f32) en el mejor circuito. A través de UMBRAL, 25 en modo exacto con cualquier circuito medido ([engine-limits.md](engine-limits.md)).

## 2. Herramientas de ingeniería

| Herramienta (versión) | Licencia | Función | Alternativa considerada | Decisión |
|---|---|---|---|---|
| Python (3.12/3.13 candidatos) | PSF | Orquestación | — | Versión final en [#14](https://github.com/clevervi/Umbral/issues/14) |
| uv 0.13.13 | MIT / Apache-2.0 | Entornos, lockfile, extras, caché en CI | pip-tools, Poetry, PDM | **Adoptar** ([UMBRAL-0003](../decisions/UMBRAL-0003-toolchain-python.md)) |
| Ruff 0.17.6 | MIT | Lint + formato | Black + Flake8 + isort | **Adoptar** |
| Pyright 1.1.414 | MIT | Tipos (strict en `src/`) | mypy 2.4.1 | **Adoptar Pyright** (inferencia más estricta, sin plugins necesarios); mypy descartado para no duplicar |
| pytest 9.2.0 + Hypothesis 6.170.x | MIT / MPL-2.0 | Tests unitarios y de propiedades | unittest | **Adoptar** |
| jsonschema 4.26.0 | MIT | Validación de contratos (Draft 2020-12) | pydantic | **Adoptar** (formato de intercambio independiente de Python) |
| psutil 7.2.2 | BSD-3 | CPU/memoria/RSS | `/proc` manual | **Adoptar** en Core; la sonda de M0 usa solo stdlib |
| pyperf 2.11.0 | MIT | Metodología de benchmarks (calibración, workers) | timeit, pytest-benchmark | **Inspiración metodológica**; implementación propia acotada en [#44](https://github.com/clevervi/Umbral/issues/44) para medir motores en subprocesos con memoria pico |
| Optuna 5.1.0 | MIT | TPE (bayesiano) y NSGA-II | scikit-optimize, implementación propia | **Evaluar** en [#50](https://github.com/clevervi/Umbral/issues/50) frente a Random Search |
| zizmor 1.33.1, actionlint 1.7.12 | MIT | Auditoría estática de workflows | — | **Adoptar** (ya en `ci.yml`) |
| C++ | — | Kernels de rendimiento | — | **No adoptar** hasta que un benchmark demuestre un cuello de botella en código propio; los motores ya son nativos |

## 3. Criptografía post-cuántica

| Biblioteca (versión verificada) | Licencia | ML-DSA (FIPS 204) | SLH-DSA (FIPS 205) | Notas (Verif. en [run 49440507016](https://github.com/clevervi/Umbral/actions/runs/49440507016)) | Decisión |
|---|---|---|---|---|---|
| `pyca/cryptography` 51.0.1 | Apache-2.0 OR BSD-3-Clause | **Sí (Verif.)** — 3/3 + 6/6 KATs NIST ACVP | **No (Verif.)** — ausente en 51.0.1 | Wheels `abi3` (0,3–0,6 s), OpenSSL 3.5+ y ECDSA `secp256k1` clásico | **Adoptada** para ML-DSA, ML-KEM y secp256k1 ([UMBRAL-0016](../decisions/UMBRAL-0016-biblioteca-pqc.md)) |
| `pqcrypto` 1.0.0 | Apache-2.0 | Sí (Verif., con bug upstream en `\|ctx\| ≥ 254` en `backbone-ml-dsa 0.2.0`) | **Sí (Verif.)** — 12/12 + 4/4 KATs NIST ACVP | Wheels `abi3` Rust PyO3 (0,2–0,4 s, 2,7 MiB); 6/6 interop ML-DSA con `cryptography`; no auditada para producción | **Adoptada** para SLH-DSA en benchmarks ([#62](https://github.com/clevervi/Umbral/issues/62), [UMBRAL-0016](../decisions/UMBRAL-0016-biblioteca-pqc.md)) |
| `liboqs-python` 0.17.0 | MIT | Sí (requiere build C) | Sí (requiere build C) | Compila `liboqs` desde GitHub en `import oqs` (`git clone --branch=0.17.0`, **467,7 s** en runner) fuera de `.venv` y `uv.lock` | **Descartada** en CI ([UMBRAL-0016](../decisions/UMBRAL-0016-biblioteca-pqc.md)) |

Decisión cerrada en [#16](https://github.com/clevervi/Umbral/issues/16) ([UMBRAL-0016](../decisions/UMBRAL-0016-biblioteca-pqc.md), 2026-12-15). FN-DSA (FIPS 206) sigue sin versión final publicada por NIST y queda fuera de alcance hasta su estandarización definitiva.

## 4. Infraestructura gratuita (GitHub Actions)

| Aspecto | Dato (fuente oficial) | Implicación para UMBRAL |
|---|---|---|
| Runner `ubuntu-latest` en repos públicos | 4 vCPU, 16 GB RAM, 14 GB SSD ([GitHub Docs](https://docs.github.com/en/actions/reference/runners/github-hosted-runners)) | Diseño para ≤ 16 GB pero **detección en tiempo de ejecución** ([#11](https://github.com/clevervi/Umbral/issues/11), datos en [runner-probe](runner-probe.md)) |
| Coste | Uso de runners estándar en repos públicos gratuito; confirmado tras el cambio de precios del 2026-01-01 ([changelog](https://github.blog/changelog/2026-01-01-reduced-pricing-for-github-hosted-runners-usage/)) | Coste cero mientras el repo sea público y se usen runners estándar. **Larger runners son de pago: prohibidos** |
| GPU | Los runners estándar no incluyen GPU NVIDIA; los runners con GPU son *larger runners* de pago | Ningún workflow exige GPU |
| Tiempo máximo de job | 6 h en runners alojados ([límites](https://docs.github.com/en/actions/reference/limits)) | `timeout-minutes` muy por debajo (≤ 180) |
| Cron | Desactivado tras 60 días sin actividad en repos públicos | `workflow_dispatch` en todos los programados |
| `GITHUB_TOKEN` | Sus eventos no disparan workflows salvo `workflow_dispatch`/`repository_dispatch` ([docs](https://docs.github.com/en/actions/how-tos/write-workflows/choose-when-workflows-run/trigger-a-workflow)) | Orquestación descrita en [ARCHITECTURE §7](../architecture/ARCHITECTURE.md#7-automatización-github-actions-y-permisos) |
| Creación de PRs por Actions | Controlada por el ajuste "Allow GitHub Actions to create and approve pull requests" ([changelog 2022](https://github.blog/changelog/2022-05-03-github-actions-prevent-github-actions-from-creating-and-approving-pull-requests/)) | Activar solo al implementar [#57](https://github.com/clevervi/Umbral/issues/57) ([#20](https://github.com/clevervi/Umbral/issues/20)) |
| Artefactos | Retención configurable por artefacto (máx. 90 días en repos públicos) | `retention-days` explícito y bajo |
| Runners autoalojados | GitHub anunció y luego pospuso un cargo por minuto (dic. 2025) | Excluidos: además violan "no depender de infraestructura privada" |

## 5. Verificación empírica

La §5.1 recoge la instalación de motores ([#12](https://github.com/clevervi/Umbral/issues/12)); el entorno del runner está en [runner-probe.md](runner-probe.md) ([#11](https://github.com/clevervi/Umbral/issues/11)). Los límites de qubits ([#13](https://github.com/clevervi/Umbral/issues/13)), medidos con [`engine-limits.yml`](../../.github/workflows/engine-limits.yml), están en [engine-limits.md](engine-limits.md). Las celdas "Doc" siguen sin verificar.

### 5.1 Matriz de instalación de motores ([#12](https://github.com/clevervi/Umbral/issues/12))

Workflow manual [`install-matrix.yml`](../../.github/workflows/install-matrix.yml): matriz `{motor} × {Python 3.12, 3.13, 3.14}` en `ubuntu-latest` (runners estándar gratuitos, sin GPU ni QPU). Cada celda crea un entorno aislado con `uv`, instala el motor con las versiones fijadas de la §1 ([`install_matrix.py`](../../scripts/install_matrix.py)), mide tiempo de instalación, tamaño del entorno en disco y tiempo de import, y ejecuta un GHZ de 3 qubits ([`engine_smoke.py`](../../scripts/engine_smoke.py)) que debe dar `{000: 0.5, 111: 0.5}`. Desde `UMBRAL-0010` incluye además el job `extras`, que instala cada extra declarado en `pyproject.toml` desde `uv.lock` en Python 3.12 y 3.14.

**Tolerancias numéricas diferenciadas (aclaración del criterio de #12, aprobada por el responsable del proyecto el 2026-12-24):**
- El criterio original de [#12](https://github.com/clevervi/Umbral/issues/12) fijaba `1e-9` sin distinguir precisión interna. La aclaración aprobada mantiene `1e-9` para los motores en `complex128` y exige `1e-6` a los que devuelven `complex64`; el criterio del issue se actualizó el mismo día para reflejarla.
- **`complex128` (`1e-9`):** `cirq`, `cotengra`, `cudaq`, `qiskit`, `qiskit-aer` (`1,1e-16` medido) y `quimb` (`7,2e-16` medido).
- **`complex64` (`1e-6`, precisión de `float32`):** `qsimcirq` (`QSimSimulator`) y `stim` (`TableauSimulator.state_vector()`), ambos con error máximo medido **`3,0e-08`**.
  - En `quantumlib/qsim` `v0.22.1` ([`qsimcirq/qsim_simulator.py`](https://github.com/quantumlib/qsim/blob/v0.22.1/qsimcirq/qsim_simulator.py#L467-L500)), `QSimSimulator` exige estrictamente `np.complex64`/`np.float32` (`raise TypeError(f"initial_state vector must have dtype np.complex64.")`, también en L656–658 y L787–789) y no ofrece modo `complex128` de vector de estado.
  - En `Stim` `v1.16.0` ([`glue/python/src/stim/__init__.pyi`](https://github.com/quantumlib/Stim/blob/v1.16.0/glue/python/src/stim/__init__.pyi#L13543-L13547)), `TableauSimulator.state_vector()` declara retorno `np.ndarray[np.complex64]` sin parámetro `dtype`.
  - Convertir el resultado `complex64 → complex128` tras simular no mejora la precisión (`|1/√2|² − 0,5 ≈ −3,0e-08` es inherente a `float32`). Ni `qsimcirq` ni `stim` pueden cumplir `1e-9` sobre las probabilidades calculadas directamente de su vector de estado.
  - **Alternativa existente para `stim`, no usada en esta prueba:** el adaptador del repositorio ([`_exact_stabilizer_probabilities`](../../src/umbral/engines/stim.py)) proyecta esas probabilidades a los valores exactos de un estado estabilizador (`0` o `1/2^k`); en el GHZ de 3 qubits el error pasa de `3,0e-08` a `0`. Se mantiene `1e-6` porque, tras la proyección, el GHZ solo comprobaría qué estados aparecen (el soporte) y no la precisión numérica de las amplitudes que devuelve el motor. La proyección no es aplicable a `qsimcirq`, que simula circuitos no Clifford.

#### Evidencia histórica (`2026-12-10`)
- [Run #48537576461](https://github.com/clevervi/Umbral/actions/runs/48537576461) (SHA `437a972`, `workflow_dispatch`, antes de incorporar el job `extras`): **24/24 celdas `ok`** (3.12, 3.13 y 3.14). Sus artefactos permanecen disponibles hasta `2026-12-24T11:39:42Z`.

#### Auditoría completa actualizada (`2026-12-20`)
- [Run #50639054118](https://github.com/clevervi/Umbral/actions/runs/50639054118) (SHA `b3d3801600505ef2569500a0dcd6db9394f9fd88`, `workflow_dispatch`, `2026-12-20T14:43:02Z` → `14:52:58Z`): **33/33 jobs `success`** (**24/24** celdas de motor + **8/8** jobs `extras` desde `uv.lock` + `report`). Cero celdas fallidas.

| Motor (versión fijada) | Python | Estado | Inst. (s) | Entorno (MiB) | Import (s) | Tol. | Error máx. GHZ | NumPy |
|---|---|---|---:|---:|---:|---:|---:|---|
| `cirq` (`cirq-core 1.7.0`) | 3.12.16 / 3.13.18 / 3.14.4 | ok / ok / ok | 1,4 / 1,2 / 0,9 | 316 / 316 / 318 | 6,74 / 4,92 / 6,50 | `1e-9` | `1,1e-16` | `2.5.5` |
| `qsimcirq` (`0.22.1` + `cirq-core 1.7.0`) | 3.12.16 / 3.13.18 / 3.14.4 | ok / ok / ok | 1,2 / 1,2 / 33,3 | 326 / 326 / 329 | 4,16 / 6,74 / 5,64 | `1e-6` | `3,0e-08` | `2.5.5` |
| `qiskit` (`2.6.3`) | 3.12.16 / 3.13.18 / 3.14.4 | ok / ok / ok | 1,0 / 0,7 / 0,6 | 193 / 193 / 193 | 1,15 / 1,27 / 1,14 | `1e-9` | `1,1e-16` | `2.5.5` |
| `qiskit-aer` (`0.18.4` + `qiskit 2.6.3`) | 3.12.16 / 3.13.18 / 3.14.4 | ok / ok / ok | 0,8 / 0,8 / 0,4 | 249 / 249 / 249 | 1,15 / 1,00 / 0,90 | `1e-9` | `1,1e-16` | `2.5.5` |
| `stim` (`1.16.0`) | 3.12.16 / 3.13.18 / 3.14.4 | ok / ok / ok | 0,4 / 0,4 / 0,4 | 65 / 65 / 65 | 0,01 / 0,01 / 0,01 | `1e-6` | `3,0e-08` | `2.5.5` |
| `quimb` (`1.16.0` + `cotengra 0.8.4`) | 3.12.16 / 3.13.18 / 3.14.4 | ok / ok / ok | 0,8 / 0,9 / 1,3 | 366 / 366 / 366 | 1,61 / 1,83 / 1,76 | `1e-9` | `7,2e-16` | `2.5.5` |
| `cotengra` (`0.8.4` + `numpy`) | 3.12.16 / 3.13.18 / 3.14.4 | ok / ok / ok | 0,4 / 0,3 / 0,2 | 53 / 53 / 53 | 0,15 / 0,19 / 0,14 | `1e-9` | `1,1e-16` | `2.5.5` |
| `cudaq` (`0.17.0`, target `qpp-cpu`) | 3.12.16 / 3.13.18 / 3.14.4 | ok / ok / ok | 6,7 / 5,0 / 6,7 | 2369 / 2368 / 2517 | 1,11 / 1,07 / 1,09 | `1e-9` | `1,1e-16` | `2.5.5` |

- **Extras desde `uv.lock` (`#50639054118`):** `qsim`, `aer`, `stim` y `tn` pasaron instalación limpia + GHZ en **Python 3.12 y 3.14** (**8/8 `success`**). Conclusiones de selección de Python y extras aplicadas en [UMBRAL-0010](../decisions/UMBRAL-0010-version-de-python-y-extras.md).

#### Dependencias compartidas y NumPy en entornos aislados
- Cada celda de la matriz instala su motor en un entorno virtual **independiente**. Por ello conviene distinguir tres situaciones:
  - **Versión compartida entre entornos aislados:** las 24 celdas resolvieron exactamente `numpy==2.5.5` (`BSD-3-Clause AND 0BSD AND MIT AND Zlib AND CC0-1.0`).
  - **Versiones diferentes entre entornos aislados:** si llegaran a aparecer, **no** demuestran un conflicto de dependencias (solo diferencias de resolución independiente).
  - **Conflicto real:** incompatibilidad dentro de un mismo entorno o restricciones incompatibles del resolvedor. Para los extras adoptados (`qsim`, `aer`, `stim`, `tn`), la coexistencia conjunta se comprueba en `uv.lock` y su instalación limpia por extra en el job `extras` (`8/8 success`).
- **Otras dependencias compartidas consistentes entre entornos aislados:** `scipy==1.18.1` (`cirq`, `qsimcirq`, `qiskit`, `qiskit-aer`, `quimb`, `cudaq`), `sympy==1.14.0` (`cirq`, `qsimcirq`), `autoray==0.11.0` (`cotengra`, `quimb`), `rustworkx==0.18.1` (`qiskit`, `qiskit-aer`).
- **Hallazgo real en `qsimcirq` / Python 3.14:** la instalación tardó **33,3 s** (frente a `1,2 s` en 3.12/3.13; `31,3 s` en `#48537576461`) porque el log `install-qsimcirq-3.14.log` confirma compilación desde fuente de la dependencia transitiva `contourpy==1.3.2`.
- **Diferencia de `cudaq` entre Python `< 3.14` y `≥ 3.14`:** `cuda-quantum-cu13==0.17.0` pide `cupy-cuda13x~=13.6.0` en 3.12/3.13 (resolviendo `13.6.0` + `fastrlock==0.8.4`) y `cupy-cuda13x>=14.0.0` en 3.14 (resolviendo `14.3.0` + `cuda-bindings==13.5.1`, `cuda-core==1.3.1`, `cuda-pathfinder==1.10.1` y `nvmath-python==1.1.0`, todos `Apache-2.0`, elevando el entorno de `2369` a `2517 MiB`).

#### Auditoría de licencias de CUDA-Q y dependencias (7 categorías)
Evidencia consultada el `2026-12-20` sin re-descargar los `1 230,5 MiB` de wheels binarios NVIDIA: artefactos `cell-cudaq-*.json` e `install-cudaq-3.12.log` de `#50639054118`, *sdist* `cudaq-0.17.0.tar.gz` (`36 KiB`), cabeceras PEP 658 `.metadata` en PyPI, `LICENSE`/`NOTICE`/`LICENSES/README.md` de [`NVIDIA/cuda-quantum`](https://github.com/NVIDIA/cuda-quantum) y verificación `HTTP 200` de acuerdos oficiales en `docs.nvidia.com`.

1. **Código fuente CUDA-Q (`Apache-2.0`):** el repositorio [`NVIDIA/cuda-quantum`](https://github.com/NVIDIA/cuda-quantum) publica `LICENSE` (`Apache-2.0`) y `NOTICE` (con avisos de terceros como LLVM bajo `Apache-2.0` con excepciones LLVM y Eigen bajo `MPL2`/`BSD`). El *sdist* `cudaq-0.17.0.tar.gz` incluye `LICENSE`, `NOTICE`, `LICENSES/*` y `pyproject.toml` con `license-files`, pero **omite** `License`/`License-Expression` en `PKG-INFO`/`METADATA` (`license=None`) y declara `Requires-Dist` dinámicamente vía `hatch_build.py`.
2. **Distribución binaria `cuda-quantum-cu13==0.17.0` (y `cudaq-core==0.17.0`, `cudaq-logical==0.2.0`, `cudaq-edem==0.1.0`):** sus cabeceras PEP 658 `METADATA` declaran `License-Expression: Apache-2.0` y empaquetan `LICENSE`, `NOTICE` y los textos de terceros documentados en `LICENSES/README.md`: `LICENSE.LGPLv3` + `LICENSE.GPLv3` (`libgmp`/`libmpfr`, enlazadas dinámicamente por `cudaq-synth`), `LICENSE.nanobind` (`BSD-3-Clause`), `LICENSE.robin-map` (`MIT`), `LICENSE.reflect-cpp` (`MIT`), `LICENSE.yaml-cpp` (`MIT`), `LICENSE.ctre` (`Apache-2.0` con excepciones LLVM) y `LICENSE.enchantum` (`MIT`). En Linux (`sys_platform != "darwin"`), `cuda-quantum-cu13` arrastra además 10 dependencias propietarias directas.
3. **Componentes `cuQuantum` y `cuTENSOR` (5 paquetes):** `METADATA` PEP 658 declara `License: NVIDIA Proprietary Software` (sin `License-Expression` ni `License-File`). Acuerdos oficiales enlazados (`HTTP 200`): [cuQuantum Software License Agreement](https://docs.nvidia.com/cuda/cuquantum/latest/license.html) y [cuTENSOR Software License Agreement](https://docs.nvidia.com/cuda/cutensor/latest/license.html).
4. **Dependencias binarias NVIDIA CUDA Toolkit (7 paquetes):** `METADATA` PEP 658 declara `License-Expression: LicenseRef-NVIDIA-Proprietary` y `License-File: LICENSE`. Acuerdo oficial enlazado (`HTTP 200`): [CUDA Toolkit EULA](https://docs.nvidia.com/cuda/eula/index.html).

| Paquete | Versión | Categoría / licencia declarada en `METADATA` | Vínculo desde `cuda-quantum-cu13==0.17.0` |
|---|---|---|---|
| `cudensitymat-cu13` | `0.7.1` | cuQuantum · `NVIDIA Proprietary Software` | Directa (`~=0.7.0`) |
| `custabilizer-cu13` | `0.5.0` | cuQuantum · `NVIDIA Proprietary Software` | Directa (`~=0.5.0`) |
| `custatevec-cu13` | `1.15.1` | cuQuantum · `NVIDIA Proprietary Software` | Directa (`~=1.15.0`) |
| `cutensornet-cu13` | `2.14.0` | cuQuantum · `NVIDIA Proprietary Software` | Directa (`~=2.14.0`) |
| `cutensor-cu13` | `2.9.0` | cuTENSOR · `NVIDIA Proprietary Software` | Transitiva (`cudensitymat-cu13`, `cutensornet-cu13`) |
| `nvidia-cublas` | `13.11.0.59` | CUDA Toolkit · `LicenseRef-NVIDIA-Proprietary` | Directa (`~=13.0`) |
| `nvidia-cuda-nvrtc` | `13.5.79` | CUDA Toolkit · `LicenseRef-NVIDIA-Proprietary` | Directa (`~=13.0`; también `nvidia-cublas`) |
| `nvidia-cuda-runtime` | `13.5.76` | CUDA Toolkit · `LicenseRef-NVIDIA-Proprietary` | Directa (`~=13.0`; también `nvidia-curand`) |
| `nvidia-curand` | `10.4.5.76` | CUDA Toolkit · `LicenseRef-NVIDIA-Proprietary` | Directa (`~=10.4`) |
| `nvidia-cusolver` | `12.4.2.4` | CUDA Toolkit · `LicenseRef-NVIDIA-Proprietary` | Directa (`~=12.0`) |
| `nvidia-cusparse` | `12.9.8.2` | CUDA Toolkit · `LicenseRef-NVIDIA-Proprietary` | Directa (`~=12.6`; también `nvidia-cusolver`) |
| `nvidia-nvjitlink` | `13.5.79` | CUDA Toolkit · `LicenseRef-NVIDIA-Proprietary` | Transitiva (`nvidia-cusolver`, `nvidia-cusparse`) |

5. **Dependencias de terceros con licencia abierta (de `cell-cudaq-*.json` en `#50639054118`):** `astpretty==3.0.0` (`MIT`), `certifi==2026.11.20` (`MPL-2.0`), `charset-normalizer==3.5.3` (`MIT`), `cupy-cuda13x` (`13.6.0` en 3.12/3.13 y `14.3.0` en 3.14; `MIT`), `fastrlock==0.8.4` (`MIT`, solo 3.12/3.13), `idna==3.22` (`BSD-3-Clause`), `numpy==2.5.5` (`BSD-3-Clause AND 0BSD AND MIT AND Zlib AND CC0-1.0`), `requests==2.34.2` (`Apache-2.0`), `scipy==1.18.1` (`BSD`), `urllib3==2.8.0` (`MIT`); y en Python 3.14: `cuda-bindings==13.5.1`, `cuda-core==1.3.1`, `cuda-pathfinder==1.10.1` y `nvmath-python==1.1.0` (todos `Apache-2.0`).
6. **Textos de licencia incluidos en los wheels propietarios (leídos el `2026-12-25`):** se extrajo solo el fichero `LICENSE` de los 12 wheels `x86_64` de PyPI, con peticiones HTTP parciales y sin descargar los binarios. Hay tres textos distintos:

| Paquetes | Texto incluido (SHA-256) | Uso | Distribución |
|---|---|---|---|
| `cudensitymat-cu13`, `custabilizer-cu13`, `custatevec-cu13`, `cutensornet-cu13` | NVIDIA Software License, versión del 18 de agosto de 2021 (`82096cf495cfff8a…`) | Instalar y usar; no contiene una condición de GPU NVIDIA | Permitida con condiciones coherentes con la licencia (§2) |
| `cutensor-cu13` | License Agreement for NVIDIA SDKs y suplemento de cuTENSOR (`ee654c9a6b33ebd3…`) | *"only for use in systems with NVIDIA GPUs"* | Solo los `.so` y `.h` de runtime, como parte de una aplicación |
| `nvidia-cublas`, `nvidia-cuda-nvrtc`, `nvidia-cuda-runtime`, `nvidia-curand`, `nvidia-cusolver`, `nvidia-cusparse`, `nvidia-nvjitlink` | CUDA Toolkit EULA, actualizado el 26 de enero de 2026 (`b305b6a840383728…`) | *"only for use in systems with NVIDIA GPUs"* (§2.1) | Solo los ficheros del *Attachment A* (§2.6) |

7. **Elementos `no determinado` (sin conclusiones jurídicas no verificadas):**
   - Las condiciones jurídicas completas de redistribución (incluido *Attachment A* del CUDA Toolkit, cláusulas exactas aplicables a cuQuantum/cuTENSOR) y las obligaciones de cumplimiento `LGPLv3`/`GPLv3` (`libgmp`/`libmpfr`) ante una eventual redistribución binaria permanecen como **`no determinado`** sin revisión legal.
   - **Cláusula de uso con GPU NVIDIA (cuTENSOR y los 7 paquetes de CUDA Toolkit):** los textos incluidos en los wheels, igual que el acuerdo público de [cuTENSOR](https://docs.nvidia.com/cuda/cutensor/latest/license.html), licencian el SDK para desarrollar aplicaciones destinadas únicamente a sistemas con GPU NVIDIA (*"The SDK is licensed for you to develop applications only for use in systems with NVIDIA GPUs."*). Aunque CUDA-Q con target `qpp-cpu` superó las pruebas técnicas de instalación y GHZ (`#50639054118`), la aplicabilidad de esa condición a estos paquetes, instalados como dependencias en un entorno que solo ejecuta `qpp-cpu`, queda como **`no determinado`** (no se concluye que el uso en CPU sea legal ni ilegal) y deberá evaluarse expresamente en [#36](https://github.com/clevervi/Umbral/issues/36).
   - **Implicación operativa:** ejecutar CUDA-Q en CPU no implica que sus binarios sean libres ni libremente redistribuibles; UMBRAL mantiene `cudaq` fuera de `uv.lock` y de los extras: la evaluación de [#36](https://github.com/clevervi/Umbral/issues/36) concluyó que con el target `qpp-cpu` no aporta valor ([UMBRAL-0017](../decisions/UMBRAL-0017-cuda-q-en-cpu.md)).

## Fuentes

- qsim: <https://github.com/quantumlib/qsim>, <https://quantumai.google/qsim/install_qsimcirq>
- Qiskit: Javadi-Abhari et al., *Quantum computing with Qiskit*, arXiv:2405.08810; notas de versión <https://quantum.cloud.ibm.com/docs/api/qiskit/release-notes>
- Stim: Gidney, *Quantum* 5, 497 (2021), doi:10.22331/q-2021-07-06-497
- quimb: Gray, *JOSS* 3(29), 819 (2018), doi:10.21105/joss.00819 · cotengra: Gray & Kourtis, *Quantum* 5, 410 (2021), doi:10.22331/q-2021-03-15-410
- CUDA-Q: <https://nvidia.github.io/cuda-quantum/latest/using/quick_start.html>
- PyMatching: Higgott & Gidney, arXiv:2303.15933 · Qualtran: Harrigan et al., arXiv:2409.04643
- liboqs-python: <https://pypi.org/project/liboqs-python/> · Trail of Bits (2026-06-30): <https://blog.trailofbits.com/2026/06/30/shipping-post-quantum-cryptography-to-python/>
- NIST FIPS 203/204/205 (2024): doi:10.6028/NIST.FIPS.203 · .204 · .205 · FIPS 206 status: <https://groups.google.com/a/list.nist.gov/g/pqc-forum/c/1HXzjlMUU6Y>
- GitHub Actions: enlaces en la tabla §4 · pricing: <https://resources.github.com/actions/2026-pricing-changes-for-github-actions/>
