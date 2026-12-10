# Metodología experimental, de benchmarks y de pruebas

Este documento es la única especificación del protocolo. Los parámetros marcados ⟨R07⟩ se fijarán con la evidencia de [#17](https://github.com/clevervi/Umbral/issues/17).

## 1. Protocolo común de experimento

Todo experimento registrado y todo resultado publicado contienen:

| Campo | Contenido | Origen |
|---|---|---|
| Identificador | `experiment_id` estable (`grover.v1`) + `run_id` único ordenable | Registro / Core |
| Pregunta de investigación | Una frase verificable | Definición del experimento |
| Hipótesis | Predicción falsable, con el criterio que la refutaría | Definición |
| Método | Algoritmo, motor, método de simulación, razón de selección | Definición + selector |
| Datos de entrada | Parámetros validados contra su JSON Schema; datos sintéticos generados por semilla | Config TOML / CLI |
| Semilla | Semilla raíz y árbol de semillas derivadas | `core.seeding` |
| Versión de software | Versión de UMBRAL y de cada dependencia relevante | `core.environment` |
| Commit ejecutado | SHA y si el árbol estaba sucio | `core.environment` |
| Hardware detectado | CPU, flags SIMD, núcleos, RAM, disco, imagen del runner | `core.environment` |
| Parámetros | Todos, incluidos los por defecto | Core |
| Repeticiones | Número, y número de warmups | Benchmark |
| Resultado | Métricas brutas por repetición + resumen | Benchmark |
| Incertidumbre | Mediana, IQR e IC 95 % bootstrap; para proporciones, IC de Wilson | Benchmark |
| Limitaciones | Texto obligatorio | Autor / informe |
| Conclusión | Veredicto respecto a la hipótesis | Autor / informe |

## 2. Clasificación de la evidencia

Cada afirmación en docs, informes y PRs lleva una de estas etiquetas (campo `evidence_class` del esquema):

| Clase | Significado |
|---|---|
| `published` | Afirmado en literatura revisada o preprint; UMBRAL no lo ha comprobado |
| `reproduced` | UMBRAL obtuvo el mismo resultado que una fuente publicada, con el protocolo aquí descrito |
| `simulated` | Resultado propio de una simulación clásica de circuitos cuánticos |
| `estimated` | Extrapolación o recuento teórico propio; debe declarar supuestos |
| `hypothesis` | Conjetura aún no comprobada |

Además, `result_kind` separa **simulated** / **theoretical** / **hardware**. Los resultados de hardware cuántico real (si alguna vez se usan fuentes públicas gratuitas) nunca se mezclan en la misma tabla que los simulados.

## 3. Benchmarks

1. **Mismo job, mismo runner.** Las comparaciones válidas se hacen dentro de un mismo job, intercalando baseline y candidato (ABAB…) para cancelar deriva. Resultados de runs distintos solo se comparan como tendencia y nunca como única evidencia.
2. **Warmup** descartado (≥ 1 ⟨R07⟩) y **repeticiones** ≥ ⟨R07⟩ (provisional: 10).
3. **Medición:** tiempo de pared con `perf_counter_ns`; memoria pico como RSS máximo del subproceso aislado; CPU de usuario/sistema; métricas del circuito (qubits, profundidad, número de puertas por tipo); precisión/fidelidad frente al motor de referencia cuando sea simulable.
4. **Estadística:** test no paramétrico (Mann–Whitney U) **y** tamaño de efecto mínimo ⟨R07⟩ (provisional: 5 % en mediana). Veredicto: `improved`, `regressed` o `inconclusive`.
5. **Una mejora se acepta** solo si: (a) pasa corrección, (b) es significativa con el tamaño de efecto mínimo, (c) se repite en ≥ 2 runs independientes, (d) no empeora otras métricas más allá de su tolerancia declarada.
6. **Entorno:** se registra siempre; si la imagen del runner o el modelo de CPU difieren entre baseline y candidato, el veredicto es `inconclusive` salvo A/B en el mismo job.

## 4. Semillas y reproducibilidad

- Jerarquía ([`umbral.core.seeding`](../../src/umbral/core/seeding.py), [#25](https://github.com/clevervi/Umbral/issues/25)): semilla raíz → experimento (id + huella SHA-256 de los parámetros en JSON canónico) → repetición *i* → componente (`"engine"`, `"data"`, …). Cada paso es BLAKE2b de la semilla padre y una etiqueta codificada sin ambigüedad, con prefijo de dominio `umbral.seed.v1`. Solo stdlib, porque el Core no depende de NumPy.
- Semillas de 64 bits en [0, 2⁶⁴). Un motor con NumPy usa `numpy.random.SeedSequence(semilla_de_componente)`; uno que solo acepta 32 bits recibe `to_uint32`.
- Garantías, cubiertas por property tests en `tests/property/test_seeding.py`: misma raíz + mismo experimento + mismos parámetros ⇒ mismo árbol (el orden de las claves no influye); repeticiones, componentes, raíces o parámetros distintos ⇒ semillas distintas (salvo colisión de 64 bits, ≈ 2⁻⁶⁴ por par). Hay valores de referencia fijados en los tests: cambiar el algoritmo exige una nueva versión del dominio y documentarlo.
- `run_id` es un UUIDv7 (RFC 9562): único y ordenable por tiempo, **no** reproducible a propósito. Identifica la ejecución; lo reproducible es el árbol de semillas (`Result.seeds`).
- Misma semilla raíz + mismo commit + mismas versiones ⇒ mismas entradas y mismas muestras en un mismo motor. No se garantiza igualdad bit a bit entre motores distintos ni entre CPUs con distinto conjunto SIMD; para eso se usan tolerancias.
- Instalación reproducible con `uv sync --locked`.

## 5. Pruebas y criterios de aceptación

| Nivel | Directorio | Qué prueba | Cuándo corre |
|---|---|---|---|
| Unitarias | `tests/unit` | Funciones y clases aisladas | Cada PR |
| Propiedades | `tests/property` | Invariantes con Hypothesis (inversos modulares, ley de grupo, round-trip de esquema, unitarios de la IR) | Cada PR (perfil rápido); perfil extenso en nightly |
| Corrección | `tests/correctness` | Resultados analíticos conocidos y conformidad de motores | Cada PR con motor de referencia; todos los motores en workflow manual/nightly |
| Integración | `tests/integration` | CLI, ciclo de vida, workflows de extremo a extremo con experimentos triviales | Cada PR |
| Regresión de rendimiento | `benchmark.yml` | Veredicto A/B | Manual / autotune |
| Arquitectura | `tests/unit` | El Core no importa motores; el optimizador solo escribe en allowlist | Cada PR |

**Definición de terminado** (aplica a todo Issue de implementación):

- [ ] Criterios de aceptación del Issue cumplidos.
- [ ] Unitarias + integración; propiedades cuando haya invariantes; validación matemática con casos conocidos cuando haya cálculo.
- [ ] Ruff y Pyright sin errores.
- [ ] Instalación con `uv sync --locked` en CI.
- [ ] Ejecución real en GitHub Actions enlazada en el PR.
- [ ] Documentación de una sola fuente actualizada.
- [ ] Revisión humana.

**Tolerancias numéricas por defecto:** `atol = 1e-10` (complex128), `atol = 1e-5` (complex64). Tests estadísticos con α = 1e-4 para mantener baja la tasa de fallos espurios en CI. La suite de conformidad de motores ([#31](https://github.com/clevervi/Umbral/issues/31)) los aplica desde [`umbral.engines.conformance`](../../src/umbral/engines/conformance.py) (`TOLERANCES`, `ALPHA`, test χ² de Pearson) sobre Bell, GHZ(n), QFT sobre estados base, QFT² (que comprueba las fases), Grover n=3 con iteración óptima y circuitos Clifford aleatorios; corre en cada PR con el motor de referencia y con todos los extras en el workflow manual `conformance.yml`.

## 6. Comparabilidad y prohibiciones

- No comparar resultados de máquinas distintas sin controlar el entorno.
- No declarar mejoras por una sola ejecución favorable.
- No mezclar simulación, cálculo teórico y hardware real en una misma tabla o gráfico sin distinguirlos.
- No presentar experimentos de pequeña escala como evidencia sobre criptografía de tamaño real.
