# UMBRAL-0015 — Optimización bayesiana mediante TPE nativo (frente a Optuna y alternativas)

- Estado: Aceptada ([#50](https://github.com/clevervi/Umbral/issues/50))
- Fecha: 2026-12-14

## Contexto

El bucle de autooptimización ([UMBRAL-0007](UMBRAL-0007-autoevolucion-controlada.md), [UMBRAL-0014](UMBRAL-0014-espacio-de-busqueda-y-objetivos.md)) dispone de Random Search reproducible como línea base ([#49](https://github.com/clevervi/Umbral/issues/49)) sobre espacios declarativos acotados (2–10 parámetros tipados: `IntParam`, `FloatParam`, `CategoricalParam`, `BoolParam`), ejecutados en runners efímeros de CPU en GitHub Actions con presupuestos de 20–100 ensayos y persistencia en `trials.jsonl` ([UMBRAL-0013](UMBRAL-0013-almacenamiento-baselines-e-historial.md)).

El Issue [#50](https://github.com/clevervi/Umbral/issues/50) exige seleccionar e integrar un método bayesiano/TPE justificando dependencia, licencia y ganancia estadística frente a Random Search.

## Alternativas consideradas

| Alternativa | Licencia | Dependencias transitivas | Ajuste a UMBRAL |
|---|---|---|---|
| **Optuna** (Akiba et al., 2019, arXiv:1907.10902) | MIT | ~15 paquetes (`sqlalchemy`, `alembic`, `Mako`, `colorlog`, `pyyaml`, `tqdm`, `packaging`, `numpy`…) | Diseñado para estudios distribuidos con RDB; duplica `EvaluationHarness`, `SeedTree` y `trials.jsonl`, rompe la regla de `ARCHITECTURE §2` (`umbral.optimization` solo importa `core` y `benchmarking`) y amplía la superficie auditada por `pip-audit`. |
| **scikit-optimize (`skopt`)** | BSD-3-Clause | `scipy`, `scikit-learn`, `joblib`, `pyyaml` | Proyecto sin mantenimiento activo; soporte limitado para espacios mixtos discretos/categóricos con restricciones duras. |
| **BoTorch / Ax** | MIT | `torch`, `gpytorch`, `scipy` | Inviable en runners CPU-only sin GPU y con presupuesto ligero ([UMBRAL-0005](UMBRAL-0005-github-actions-y-permisos.md)). |
| **TPE independiente nativo** (`umbral.optimization.bayesian`, Bergstra et al., 2011) | MIT (propio) | **0 dependencias externas** (solo stdlib + `umbral.core` + `umbral.benchmarking`) | Reutiliza directamente `EvaluationHarness`, la puerta dura de corrección (`verdict.status == "pass"`), `SeedTree` y `trials.jsonl`; clasifica los ensayos no factibles en la densidad mala `g(x)` para esquivar regiones inválidas; funciona en Python 3.12–3.14 sin extras. |

## Decisión

Implementar **TPE independiente nativo** en [`umbral.optimization.bayesian`](../../src/umbral/optimization/bayesian.py) (`tpe_search`, expuesto también en `umbral tune --strategy tpe`) y reutilizar esta misma decisión sin dependencias externas para NSGA-II en [#51](https://github.com/clevervi/Umbral/issues/51).

No se añade el extra opcional `umbral[tune]` con Optuna mientras los espacios declarativos de UMBRAL permanezcan en baja dimensión (`<= 15` parámetros) y sin grafos condicionales complejos. Si futuras fases requieren TPE multivariado o procesos gaussianos en alta dimensión, Optuna (MIT) queda documentado como ruta de ampliación reversible en un extra opcional `umbral[tune]`.

## Evidencia empírica y criterios de comparación

La función [`compare_tpe_vs_random`](../../src/umbral/optimization/bayesian.py) compara `tpe_search` frente a `random_search` con las mismas semillas raíz, idéntico presupuesto y prueba bilateral de Mann-Whitney U (`umbral.benchmarking.compare.mann_whitney_u`):

1. **Función sintética mixta 4D (no convexa, continua lineal/log + entera + categórica)** — probada en `tests/unit/test_bayesian_tpe.py` con 12 semillas (`10..21`) y presupuesto de 45 ensayos (`startup_trials=8`): mediana Random Search = `3,338` frente a TPE = `0,244` (`p = 0,0011`, delta de Cliff = `-0,750`, TPE gana 9/12 semillas).
2. **Caso de ajuste de parámetros de motor con restricción dura** (espacio mixto estilo `qsim`/`tn` con `cpu_threads`, `max_fused_gate_size`, `max_bond`, `optimizer`, `compress` y región no factible por memoria/corrección) — probado con 12 semillas (`100..111`) y 40 ensayos (`startup_trials=8`): al enviar los ensayos inválidos a `g(x)`, mediana Random Search = `1,202 s` frente a TPE = `0,599 s` (`p = 0,0042`, delta de Cliff = `-0,694`, TPE gana 10/12 semillas).
3. **Limitación honesta:** en rejillas discretas diminutas (por ejemplo `<= 16` combinaciones totales como el espacio mínimo actual de `qsim`), Random Search ya cubre casi todo el dominio en 20 ensayos y TPE no aporta ganancia relevante frente a Random Search o enumeración.

## Consecuencias

- Cero nuevas dependencias en `pyproject.toml` y `uv.lock`; cero impacto en `pip-audit` y tiempos de instalación de CI.
- Reproducibilidad bit-a-bit por semilla en todas las plataformas soportadas.
- Menor complejidad que Optuna (TPE univariado por parámetro); la interacción fuerte entre variables en alta dimensión queda fuera de alcance hasta que un caso real demuestre necesidad de un extra `umbral[tune]`.

## Referencias

- Bergstra, J., Bardenet, R., Bengio, Y., & Kégl, B. (2011). *Algorithms for Hyper-Parameter Optimization*. NeurIPS 24.
- Akiba, T., Sano, S., Yanase, T., Ohta, T., & Koyama, M. (2019). *Optuna: A Next-generation Hyperparameter Optimization Framework*. KDD 2019. arXiv:1907.10902.
