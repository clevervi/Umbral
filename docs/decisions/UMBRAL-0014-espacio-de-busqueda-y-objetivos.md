# UMBRAL-0014 — Espacio de búsqueda declarativo, allowlist y objetivos con corrección obligatoria

- Estado: Aceptada
- Fecha: 2026-12-14
- Issue: [#48](https://github.com/clevervi/Umbral/issues/48)

## Contexto

Para implementar la búsqueda controlada de configuraciones ([UMBRAL-0007](UMBRAL-0007-autoevolucion-controlada.md), Milestone M6: `#49`–`#53`, `#57`), hace falta un contrato único que declare:

1. **Qué archivos puede modificar el optimizador (*allowlist*):** nunca código fuente Python, `.github/`, `pyproject.toml`, `uv.lock`, permisos ni configuración de QPU.
2. **Qué parámetros y dominios son explorables:** incorporando los `TUNABLE_PARAMETERS` ya declarados por los adaptadores (`qsim` en [#32](https://github.com/clevervi/Umbral/issues/32), `tn` en [#35](https://github.com/clevervi/Umbral/issues/35)).
3. **Cómo se evalúan objetivos y restricciones duras:** soportando tanto un objetivo escalar ponderado como un frente de Pareto multiobjetivo (tiempo, memoria, fidelidad), garantizando que **cualquier candidato que falle la validación matemática se descarta siempre**, independientemente de su rendimiento.

## Alternativas consideradas

1. **Espacios codificados en Python dentro de cada buscador:** duplica validaciones entre Random Search (`#49`), Optuna/Bayes (`#50`) y evolutivo (`#51`) y dificulta auditar la *allowlist*.
2. **Esquema declarativo TOML/JSON + tipos inmutables en `umbral.optimization.space`:** una única especificación versionada en `umbral.optimization.space` (solo stdlib + `umbral.core`), con validación estricta de *allowlist*, dominios tipados (`int`, `float`, `categorical`, `bool`), muestreo determinista por semilla y evaluación con puerta dura de corrección.

## Decisión

Se adopta la **opción 2**, implementada en [`src/umbral/optimization/space.py`](../../src/umbral/optimization/space.py):

### 1. Allowlist estricta de archivos destino (`validate_target_path`)

El optimizador únicamente puede declarar como `target_path` rutas relativas POSIX normalizadas dentro de:

- `src/umbral/engines/selection_rules.toml` (reglas declarativas de selección de backend, [#37](https://github.com/clevervi/Umbral/issues/37)).
- `experiments/*.toml` (parámetros de ejecución de experimentos).
- `benchmarks/tuning/*.toml` (perfiles curados de parámetros de motores como `qsim` y `tn`).

Cualquier ruta absoluta, recorrido `..`, archivo `.py`, `.github/`, `pyproject.toml`, `uv.lock` o fichero de seguridad/QPU se rechaza en el constructor de `SearchSpace`.

### 2. Dominios tipados y `TUNABLE_PARAMETERS`

Cada parámetro del espacio se declara con tipo y dominio cerrados:

- `int` (`IntParam`: `low <= x <= high`, paso `step >= 1`, `log_scale` opcional; rechaza `bool`).
- `float` (`FloatParam`: `low <= x <= high`, finitos, `log_scale` opcional).
- `categorical` (`CategoricalParam`: tupla no vacía de opciones únicas).
- `bool` (`BoolParam`).

`search_space_from_tunable_parameters` y `builtin_engine_spaces()` incorporan directamente los `TUNABLE_PARAMETERS` de los adaptadores registrados:

- `qsim` ([#32](https://github.com/clevervi/Umbral/issues/32)): `cpu_threads` ∈ `[1, 256]`, `max_fused_gate_size` ∈ `[1, 6]`.
- `tn` ([#35](https://github.com/clevervi/Umbral/issues/35)): `optimizer` ∈ `("auto", "greedy", "random-greedy", "hyper-greedy")`, `max_bond` ∈ `[1, 1024]`.

### 3. Objetivos y puerta dura de corrección

Un `ObjectiveSpec` declara uno o más `ObjectiveTerm` (`metric`, `direction` en `minimize`/`maximize`, `weight > 0`) y cero o más `HardConstraint` (`metric`, operador `<=`/`<`/`>=`/`>`, umbral finito).

Al evaluar un candidato con `evaluate_candidate`:

1. Se valida el candidato contra el dominio exacto de `SearchSpace`.
2. **Puerta obligatoria e inhabilitable de corrección:** si `verdict.status != "pass"`, el candidato queda marcado como `feasible = False`, `scalar_score = None` y `objective_vector = None`.
3. Se evalúan todas las `HardConstraint` y la presencia/finitud de todas las métricas objetivo; cualquier incumplimiento marca `feasible = False`.
4. `rank_evaluations` y `select_pareto_front` excluyen incondicionalmente todos los candidatos no factibles antes de ordenar o calcular la frontera no dominada.

## Justificación

Separa limpiamente la declaración del espacio de los algoritmos de búsqueda (`#49`–`#51`), impide por construcción proponer cambios fuera de la *allowlist* o aceptar configuraciones rápidas pero incorrectas, y mantiene `umbral.optimization` libre de dependencias de motores (`ARCHITECTURE.md` §2).

## Consecuencias

- Todo buscador futuro (`random_search`, Bayesian Optimization, búsqueda evolutiva) y `autotune.yml` (`#57`) consumen `SearchSpace` y `evaluate_candidate` como única fuente de verdad.
- Si un nuevo adaptador añade `TUNABLE_PARAMETERS`, un test verifica su sincronización con `builtin_engine_spaces()`.
