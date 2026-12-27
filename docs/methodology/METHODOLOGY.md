# Metodología experimental, de benchmarks y de pruebas

Este documento es la única especificación del protocolo. Los parámetros de benchmark (§3) se fijaron con la campaña R07 de [#17](https://github.com/clevervi/Umbral/issues/17) ([evidencia](../research/runner-noise.md#6-campaña-r07-20-jobs)).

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

Cada afirmación en docs, informes y PRs lleva una de estas etiquetas (campo `evidence_class` de `result.v1`, o `evidence.class` de `hardware_run`):

| Clase | Significado |
|---|---|
| `hardware_measured` | Medido por UMBRAL en una QPU física, con la procedencia demostrada por el proveedor (ver abajo) |
| `hardware_mitigated` | Cifra de una medida `hardware_measured` corregida con la mitigación de lectura M3 calibrada en el mismo job; va siempre junto a la cifra en bruto (ver abajo) |
| `published` | Afirmado en literatura revisada o preprint; UMBRAL no lo ha comprobado |
| `reproduced` | UMBRAL obtuvo el mismo resultado que una fuente publicada, con el protocolo aquí descrito |
| `simulated` | Resultado propio de una simulación clásica de circuitos cuánticos |
| `estimated` | Extrapolación o recuento teórico propio; debe declarar supuestos |
| `hypothesis` | Conjetura aún no comprobada |

### Resultados de hardware físico ([UMBRAL-0012](../decisions/UMBRAL-0012-hardware-fisico-como-objetivo.md))

- Una ejecución en QPU se registra en [`hardware_run.v2`](../../src/umbral/core/schemas/hardware_run.v2.schema.json) (no en `result.v1`, que rechaza `result_kind="hardware"`; los registros [`hardware_run.v1`](../../src/umbral/core/schemas/hardware_run.v1.schema.json) ya publicados siguen siendo válidos). Un job puede llevar varios circuitos, un PUB por circuito ([#96](https://github.com/clevervi/Umbral/issues/96)). Son comunes al job el proveedor, plan y región verificados, el backend físico, el ID remoto, las fechas, los shots por circuito, las opciones de ejecución, el layout inicial compartido, la calibración de los qubits usados, las versiones de UMBRAL, adaptador y SDK, el estado final y la evidencia. Cada circuito guarda su versión original y transpilada (OpenQASM 3), su layout, su referencia ideal, sus cuentas y su validación.
- `hardware_measured` exige las 7 comprobaciones de `umbral.core.hardware.EVIDENCE_CHECKS`, todas verdaderas: `plan_verified` (la barrera económica pasó), `instance_matches` (el job pertenece a la instancia verificada), `job_done`, `backend_matches` (el backend del job es el pedido), `backend_physical` (ni simulador, ni mock, ni backend falso del SDK), `executed_timestamp` (el proveedor registró el inicio de ejecución) y `qpu_usage_positive` (el proveedor cobró tiempo de QPU, aunque sea dentro del plan gratuito). Si falta una, el registro es `unverified` y no puede citarse como medida de hardware. El esquema lo comprueba.
- Cada circuito del registro incluye su **referencia ideal** (clase `simulated`, motor de referencia de UMBRAL) y su **validación**: distancia de variación total, fidelidad de Hellinger y P(estados ideales) con intervalo de Wilson al 95 %. Si el experimento combina varios circuitos (p. ej. una curva), su veredicto conjunto va en `analysis`. Cada criterio está en su módulo (`umbral.hardware.validation`). Los circuitos de un mismo job comparten calibración y ventana de ejecución: sus resultados no son independientes.
- **Medir en la base computacional da poblaciones, no entrelazamiento.** Un `pass` de `ghz.v1` dice que más de la mitad de los disparos cae en 0…0 o 1…1, nada más. Para certificar entrelazamiento genuino de n qubits, `ghz_parity.v1` ([#104](https://github.com/clevervi/Umbral/issues/104), [`umbral.research.ghz_parity`](../../src/umbral/research/ghz_parity.py)) estima la fidelidad con el GHZ, F = (P + C)/2. P son las poblaciones del GHZ medido tal cual. C = 2|ρ(0…0, 1…1)| es la coherencia, y sale de las oscilaciones de paridad: tras preparar el GHZ se aplica rz(−φ) y h a cada qubit y se mide, y la paridad Π(φ) = Σ (−1)^peso(x) p(x) vale C cos(nφ + θ) más términos de frecuencias menores (Leibfried et al., *Nature* 438, 639, 2005; Monz et al., *PRL* 106, 130506, 2011). Con N fases equiespaciadas, N el menor impar mayor que n, la componente de Fourier de frecuencia n de Π es exactamente C e^{iθ}/2, sin mezcla de las demás. F > 0,5 es el umbral del testigo de fidelidad GHZ: el veredicto pasa si el límite inferior del intervalo al 95 % de F supera 0,5 en cada tamaño, y falla si el superior no llega en alguno. El intervalo es normal, con las varianzas binomiales de P y de cada paridad propagadas por el método delta; C está sesgada hacia arriba en ~σ²/C, despreciable con C ≫ σ. La fidelidad es con el GHZ de fase θ óptima (equivalente al de fase 0 por rotaciones locales), y θ se registra. Cada circuito de fase lleva además su propia validación: el signo de su paridad frente al de la ideal.
- **Estimación de fase** ([#89](https://github.com/clevervi/Umbral/issues/89), [QFT inversa y QPE](../research/qft-phase-estimation.md)). Cada circuito de `qft_qpe.v1` se valida con la fracción de disparos que da una estimación correcta de la fase: a distancia circular menor que 1/2^t, que con una fase exacta es solo y = 2^t·φ y con una inexacta las dos estimaciones más cercanas (al menos 8/π² en el ideal). El veredicto usa el intervalo de Wilson al 95 % y el umbral de 0,5 del veredicto GHZ, y el del experimento junta los disparos por familia y da la retención P/P_ideal. Mide la degradación sin mitigar: el experimento rechaza `--mitigation m3`.
- **Señal sobre el azar** ([#91](https://github.com/clevervi/Umbral/issues/91), [ECDLP de juguete en QPU](../research/ecdlp-toy.md#en-qpu-versión-mínima-con-etiquetas-91)). Cuando el ideal de un circuito ya está cerca del azar, como en el algoritmo de Shor para curvas con r pequeño, el umbral no es 0,5 sino u, la tasa de acierto de una medida uniforme (resultados aceptados / 2^bits). Un disparo acierta si su posprocesado clásico da una solución verificada, k̂·P = Q, sin usar k. El circuito pasa si el límite inferior del intervalo de Wilson al 95 % supera u, falla si el superior no llega y es `inconclusive` si contiene u: indistinguible del azar. La visibilidad V = (P − u)/(P_ideal − u) es la fracción de señal que queda (1 en el ideal, 0 con ruido despolarizante total). El experimento declara qué familias dan el veredicto (en `ecdlp_toy`, las instancias mínimas no triviales); las demás miden la caída con la profundidad y solo dan métricas. Esa elección se fija en el código antes de predecir y de ejecutar.
- **Circuitos deterministas frente a nulas** ([#135](https://github.com/clevervi/Umbral/issues/135), [Aritmética reversible en QPU](../research/reversible-arithmetic.md#en-qpu-evaluación-parcial-135)). Un circuito de aritmética reversible tiene una sola salida correcta, que incluye las ancillas a 0. Superar el azar (1/2^bits) es poco con 8 qubits, así que además se compara con las hipótesis nulas que discriminan: «identidad» (el circuito no hace nada) y «relajación» (todo ceros). Pasa si el límite inferior del intervalo de Wilson al 99 % de P(exacta) supera u y el superior de cada nula; una nula que coincide con la salida correcta no discrimina y no cuenta. Las marginales del resultado, los operandos y las ancillas se publican por separado.
- **Mitigación de lectura M3** ([#101](https://github.com/clevervi/Umbral/issues/101)), opcional (`--mitigation m3`). Los circuitos de calibración viajan en el **mismo job** que el experimento, así que comparten calibración del backend, ventana de ejecución y shots. Son 2^(⌊log₂ n⌋ + 1) preparaciones balanceadas (Bravyi et al., *PRA* 103, 042605, 2021) sobre los qubits físicos medidos, y cada una paga su PUB en el coste del job. De ellas salen una matriz de asignación 2×2 por qubit, que se guardan en `readout_mitigation`. Cada circuito se corrige con M3 (Nation et al., *PRX Quantum* 2, 040326, 2021): se resuelve el sistema reducido a las cadenas observadas a distancia de Hamming ≤ d (por defecto min(n, 3)). El resultado son cuasiprobabilidades, que pueden ser negativas, y se guarda en `circuits[i].mitigated` con la sobrecarga ‖W⁻¹‖₁² calculada de forma exacta. La implementación es propia, en NumPy (`umbral.hardware.readout`), y en los tests coincide con `mthree` 3.0.0. Las cuentas en bruto no se tocan: la validación, el veredicto y la clase del registro siempre salen de ellas. Si un qubit tiene una lectura defectuosa (P(1|1) ≤ 1 − P(0|0)) o falta el layout final de un circuito, ese circuito no se mitiga y el motivo queda en `readout_mitigation.notes`. Si el registro es `unverified`, sus cifras mitigadas tampoco cuentan como hardware. Si se mitigan todos los circuitos y el experimento lo define (`ghz_parity`), las métricas del experimento recalculadas con las cuasiprobabilidades van en `analysis_mitigated`, sin intervalo ni veredicto.
- **Predicción con ruido antes de enviar** ([#102](https://github.com/clevervi/Umbral/issues/102)). `umbral qpu predict` compila el experimento para el backend como lo haría `submit`, lee la calibración que el proveedor publica para esos qubits y simula el circuito transpilado con un modelo de ruido construido con ella: relajación térmica y un canal despolarizante por puerta (el modelo estándar de Qiskit Aer) y la matriz de asignación de cada qubit medido. La simulación es exacta, con matriz densidad, y no envía ningún job. Su registro, [`noise_prediction.v1`](../../src/umbral/core/schemas/noise_prediction.v1.schema.json), es siempre `simulated`: nunca se cita como resultado de hardware ni comparte columna con uno. El modelo no incluye decoherencia en reposo, diafonía, fugas ni la deriva entre calibraciones, así que tiende a ser optimista.
- **Tope de qubits por etapas** ([#102](https://github.com/clevervi/Umbral/issues/102)). Cada experimento de la lista cerrada declara su tope de qubits, y solo se envía a la QPU si ese tope es una etapa aprobada (`QUBIT_STAGES`). Un experimento de una etapa nueva entra primero como candidato, que solo admite `predict`. Pasa a la lista de experimentos enviables en un PR propio que añade la etapa y publica su predicción en [predicciones con ruido](../research/noise-predictions.md), donde un test la exige. Hoy hay dos etapas, 5 y 8 qubits (`ghz8`). Un experimento nuevo en una etapa aprobada también entra como candidato (`candidate`) y se aprueba del mismo modo, como `ghz_parity` y `ecdlp_toy` en la etapa de 8 y `qft_qpe` en la de 5; hoy no hay ninguno. Si el experimento tiene veredicto de conjunto, la predicción lo incluye (`analysis`) y es ese el que debe pasar.
- Las ejecuciones físicas no son reproducibles por semilla: cambian con la calibración y la cola. Se compara siempre con la calibración registrada en el momento de la ejecución.

`result_kind` separa **simulated** / **theoretical** en `result.v1`. Hardware y simulación nunca comparten columna: un informe que los compare los muestra en columnas etiquetadas con su clase.

## 3. Benchmarks

1. **Mismo job, mismo runner (obligatorio).** Todo veredicto que acepte o rechace un cambio procede de un A/B intercalado (ABAB…, ABBA… o aleatorizado) dentro de un mismo job. `ubuntu-latest` reparte los jobs entre modelos de CPU cuya mediana difiere hasta 3,8 veces en la misma carga. Resultados de runs distintos solo se comparan como tendencia y nunca como única evidencia.
2. **Warmup:** ≥ 2 pares descartados. **Repeticiones:** ≥ 10 pares medidos.
3. **Medición:** tiempo de pared con `perf_counter_ns`; memoria pico como RSS máximo del subproceso aislado; CPU de usuario/sistema; métricas del circuito (qubits, profundidad, número de puertas por tipo); precisión/fidelidad frente al motor de referencia cuando sea simulable.
4. **Estadística:** test no paramétrico (permutación pareada por cambio de signo en el A/B intercalado; Mann–Whitney U entre muestras independientes) **y** tamaño de efecto mínimo del 5 % en mediana. Con 10 pares, el efecto detectable con potencia ≥ 80 % es del 8 %: un cambio real del 5 % se acepta solo en torno a la mitad de las veces, así que `inconclusive` no demuestra ausencia de efecto. Ese 8 % es la media entre jobs: en la carga limitada por memoria de R07, 2 de 20 jobs con más ruido no lo alcanzan ([R07-b](../research/runner-noise.md#7-dependencia-y-heterogeneidad-entre-jobs-r07-b)), una razón más para la repetición del punto 5. Veredicto: `improved`, `regressed` o `inconclusive`.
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
| Arquitectura | `tests/architecture` | El Core no importa motores ni SDK de QPU; el optimizador solo escribe en allowlist | Cada PR |
| Hardware (sin red) | `tests/unit`, `tests/hardware` | Barrera económica, selección de backends, ciclo de vida del job, evidencia y registro con dobles del SDK; nunca contactan con IBM | Cada PR |
| Hardware físico | `qpu.yml` | Ejecución real en QPU, solo manual y autorizada por el propietario | Nunca en CI |

**Definición de terminado** (aplica a todo Issue de implementación):

- [ ] Criterios de aceptación del Issue cumplidos.
- [ ] Unitarias + integración; propiedades cuando haya invariantes; validación matemática con casos conocidos cuando haya cálculo.
- [ ] Ruff y Pyright sin errores.
- [ ] Cobertura de ramas cuando el Issue la exija: `ci.yml` mide la del paquete con `coverage` y aplica el umbral del módulo con `--include` (p. ej. ≥ 95 % en `umbral.research.arithmetic`, [#38](https://github.com/clevervi/Umbral/issues/38)).
- [ ] Instalación con `uv sync --locked` en CI.
- [ ] Ejecución real en GitHub Actions enlazada en el PR.
- [ ] Documentación de una sola fuente actualizada.
- [ ] Revisión humana.

**Tolerancias numéricas por defecto:** `atol = 1e-10` (complex128), `atol = 1e-5` (complex64). Tests estadísticos con α = 1e-4 para mantener baja la tasa de fallos espurios en CI. La suite de conformidad de motores ([#31](https://github.com/clevervi/Umbral/issues/31)) los aplica desde [`umbral.engines.conformance`](../../src/umbral/engines/conformance.py) (`TOLERANCES`, `ALPHA`, test χ² de Pearson) sobre Bell, GHZ(n), QFT sobre estados base, QFT² (que comprueba las fases), Grover n=3 con iteración óptima y circuitos Clifford aleatorios; corre en cada PR con el motor de referencia y con todos los extras en el workflow manual `conformance.yml`.

## 6. Comparabilidad y prohibiciones

- No comparar resultados de máquinas distintas sin controlar el entorno.
- No declarar mejoras por una sola ejecución favorable.
- No mezclar simulación, cálculo teórico y hardware real en una misma tabla o gráfico sin distinguirlos.
- No etiquetar como `hardware_measured` nada sin las 7 comprobaciones de procedencia; una ejecución en simulador o en un backend falso del SDK nunca es hardware.
- No publicar una cifra `hardware_mitigated` sin la cifra en bruto al lado, ni sustituir una por otra. La mitigación de lectura no corrige los errores de puerta.
- No ejecutar en QPU desde el CI ordinario, de forma programada ni desde el optimizador.
- No presentar experimentos de pequeña escala como evidencia sobre criptografía de tamaño real.
