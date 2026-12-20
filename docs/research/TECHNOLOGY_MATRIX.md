# Matriz tecnológica

Fecha de consulta de todas las fuentes: **2026-12-10**. Versiones obtenidas de PyPI (`pip index versions`) ese día.
Leyenda de estado: **Doc** = afirmado por documentación oficial, no verificado aquí · **Verif.** = verificado empíricamente en GitHub Actions (pendiente: [#11](https://github.com/clevervi/Umbral/issues/11), [#12](https://github.com/clevervi/Umbral/issues/12), [#13](https://github.com/clevervi/Umbral/issues/13)).

> Ninguna celda de rendimiento contiene cifras: no se publicarán hasta medirlas con el protocolo de [METHODOLOGY](../methodology/METHODOLOGY.md). No se asume que un motor sea superior en general.

## 1. Motores de simulación

| Motor (paquete, versión) | Licencia | Métodos relevantes | Cuándo conviene (hipótesis a verificar) | Limitaciones | CPU / runner estándar | Decisión |
|---|---|---|---|---|---|---|
| **Cirq** (`cirq-core` 1.7.0) + **qsim** (`qsimcirq` 0.22.1) | Apache-2.0 | Statevector (qsim, C++ con SIMD y fusión de puertas, f32 por defecto) | Circuitos generales densos hasta el techo de memoria; muchas puertas | Memoria exponencial; qsim publica poco (0.22.x desde 2025) → riesgo de mantenimiento | Doc: wheels x86-64 para Python 3.10–3.13 | **Adoptado**: adaptador `qsim` ([#32](https://github.com/clevervi/Umbral/issues/32)) |
| **Qiskit** 2.6.3 + **Aer** 0.18.4 | Apache-2.0 | Statevector, density matrix, MPS, stabilizer, ruido | Comparar métodos dentro de un mismo motor; ruido; MPS para baja entrelazamiento | Qiskit 2.x requiere Python ≥ 3.10; API cambia entre versiones mayores | Doc: wheels Linux x86-64 | **Adoptado**: adaptador `aer` ([#33](https://github.com/clevervi/Umbral/issues/33)) |
| **Stim** 1.16.0 | Apache-2.0 | Tableau/estabilizadores, muestreo de detectores | Circuitos Clifford y QEC a gran escala (polinómico) | Solo Clifford (+ ruido de Pauli) | Doc: wheels Linux | **Adoptar** para QEC ([#34](https://github.com/clevervi/Umbral/issues/34)) |
| **quimb** 1.16.0 + **cotengra** 0.8.4 | Apache-2.0 | MPS, contracción de redes tensoriales, optimización de rutas | Amplitudes individuales, circuitos poco profundos/anchos, baja entrelazamiento | Coste muy dependiente de la ruta; MPS con truncamiento = aproximado | Doc: Python puro + NumPy | **Adoptar** ([#35](https://github.com/clevervi/Umbral/issues/35)) |
| **NVIDIA CUDA-Q** (`cudaq` 0.17.0) | Apache-2.0 (código); dependencias binarias a verificar | `qpp-cpu` (statevector CPU, OpenMP); resto de targets orientados a GPU | Solo si en CPU aporta algo frente a qsim/Aer | Doc: no requiere GPU, pero CPU >28 qubits "lleva mucho tiempo"; su ventaja es GPU, ausente en runners estándar | Doc: `pip install cudaq` en Linux | **Evaluar**, no adoptar aún ([#36](https://github.com/clevervi/Umbral/issues/36)) |
| **Motor de referencia propio** (NumPy) | Apache-2.0 | Statevector f64 sin optimizar | Oráculo de corrección; Core sin extras | Lento; ≤ ~20 qubits | Siempre disponible | **Implementar** ([#30](https://github.com/clevervi/Umbral/issues/30)) |
| PyMatching 2.4.0 | Apache-2.0 | Decodificador MWPM (sparse blossom) | Decodificación de QEC con Stim | Solo decodificación por matching | **Verif.** ([`qec-eval` #50628515905](https://github.com/clevervi/Umbral/actions/runs/50628515905)) | **Adoptado** en extra `qec` con Stim ([#42](https://github.com/clevervi/Umbral/issues/42)) |
| Qualtran | Apache-2.0 | Estimación de recursos (Toffoli/T, qubits) | Recuento de recursos de aritmética y ECDLP | Dependencia grande | Doc | **Evaluar** en [#47](https://github.com/clevervi/Umbral/issues/47) |

### Techo teórico de memoria (statevector)

Memoria = 2ⁿ × bytes por amplitud: complex128 = 16 B, complex64 = 8 B. n = 28 → 4 GiB (f64); n = 29 → 8 GiB (f64); n = 30 → 16 GiB (f64) / 8 GiB (f32). Con 16 GB nominales y memoria del sistema ocupada, el límite práctico esperado está en torno a 29 qubits (f64) o 30 (f32). **Hipótesis** a confirmar en [#13](https://github.com/clevervi/Umbral/issues/13).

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

Esta sección se rellenará con resultados enlazados a runs reales por [#11](https://github.com/clevervi/Umbral/issues/11), [#12](https://github.com/clevervi/Umbral/issues/12) y [#13](https://github.com/clevervi/Umbral/issues/13). Hasta entonces, todas las celdas "Doc" deben leerse como no verificadas.

### 5.1 Matriz de instalación de motores ([#12](https://github.com/clevervi/Umbral/issues/12))

Workflow manual [`install-matrix.yml`](../../.github/workflows/install-matrix.yml): matriz {motor} x {Python 3.12, 3.13, 3.14} en `ubuntu-latest`. Cada celda crea un entorno aislado con `uv`, instala el motor con las versiones de la §1 ([`install_matrix.py`](../../scripts/install_matrix.py)), mide tiempo de instalación, tamaño del entorno y tiempo de import, y ejecuta un GHZ de 3 qubits ([`engine_smoke.py`](../../scripts/engine_smoke.py)) que debe dar {000: 0.5, 111: 0.5}. El job final publica la tabla en el resumen del run; cada celda guarda su JSON (con versión y licencia declarada de todas las dependencias) y su log de instalación como artefacto durante 14 días.

Tolerancia del GHZ: 1e-9 en doble precisión. qsim (`QSimSimulator`) y `stim.TableauSimulator.state_vector()` trabajan en complex64, así que para ellos se exige 1e-6 (precisión de float32).

| Motor | 3.12 | 3.13 | 3.14 | Run |
|---|---|---|---|---|
| cirq-core 1.7.0 | ok | ok | ok | [run 48537576461](https://github.com/clevervi/Umbral/actions/runs/48537576461) |
| qsimcirq 0.22.1 | ok | ok | ok | [run 48537576461](https://github.com/clevervi/Umbral/actions/runs/48537576461) |
| qiskit 2.6.3 | ok | ok | ok | [run 48537576461](https://github.com/clevervi/Umbral/actions/runs/48537576461) |
| qiskit-aer 0.18.4 | ok | ok | ok | [run 48537576461](https://github.com/clevervi/Umbral/actions/runs/48537576461) |
| stim 1.16.0 | ok | ok | ok | [run 48537576461](https://github.com/clevervi/Umbral/actions/runs/48537576461) |
| quimb 1.16.0 | ok | ok | ok | [run 48537576461](https://github.com/clevervi/Umbral/actions/runs/48537576461) |
| cotengra 0.8.4 | ok | ok | ok | [run 48537576461](https://github.com/clevervi/Umbral/actions/runs/48537576461) |
| cudaq 0.17.0 | ok | ok | ok | [run 48537576461](https://github.com/clevervi/Umbral/actions/runs/48537576461) |

«ok» = la celda instaló el motor y el GHZ cumplió la tolerancia (job en verde, 2026-12-10). Tiempos, tamaños y licencias por celda están en el resumen y los artefactos del run (14 días). Conclusiones aplicadas en [UMBRAL-0010](../decisions/UMBRAL-0010-version-de-python-y-extras.md).

**Observación preliminar (fuera de GitHub Actions, pendiente de confirmar en el run):** `cudaq` 0.17.0 instala en Linux x86-64 `cupy-cuda13x` y paquetes `nvidia-*` (cuBLAS, cuSOLVER, cuSPARSE, cuRAND, NVRTC, runtime CUDA) que declaran `LicenseRef-NVIDIA-Proprietary`, aunque el código de CUDA-Q sea Apache-2.0. El informe del workflow lista estas licencias no OSI por motor. Es un dato a considerar en [#36](https://github.com/clevervi/Umbral/issues/36) y [#14](https://github.com/clevervi/Umbral/issues/14).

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
