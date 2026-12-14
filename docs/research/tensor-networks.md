# Redes tensoriales: coste de contracción y compromisos fidelidad / *bond dimension*

Estado: **implementado y verificado** ([#43](https://github.com/clevervi/Umbral/issues/43), Milestone M4).
Código fuente: [`umbral.research.tensor_networks`](../../src/umbral/research/tensor_networks.py), [`umbral.engines.tn`](../../src/umbral/engines/tn.py) ([#35](https://github.com/clevervi/Umbral/issues/35)), catálogo [`experiments/tensor_networks.toml`](../../experiments/tensor_networks.toml).

> **Clasificación de evidencia:** todos los resultados de este módulo corresponden a clases **`simulated`** (simulación clásica exacta o truncada en CPU) y **`estimated`** (cotas estructurales de coste de contracción o árboles de `cotengra`). **No** constituyen evidencia `hardware_measured` ni formulan ninguna afirmación de «ventaja cuántica».

---

## 1. Pregunta científica y familias de circuitos

Evaluamos cómo el optimizador de ruta de contracción (`cotengra`) y la dimensión de enlace máxima (`max_bond` en MPS) gobiernan el tiempo de ejecución, la memoria y la fidelidad en dos familias canónicas de circuitos en la IR de UMBRAL:

1. **Circuitos aleatorios por capas 1D (*brickwork*, `layered_random_circuit`):**
   - Cada capa aplica rotaciones de 1 qubit (`ry`, `rz`) con ángulos deterministas derivados mediante `umbral.core.seeding.derive_seed`, seguidas de puertas de entrelazamiento de 2 qubits (`cz` o `cx`) en pares alternos `(0, 1), (2, 3), …` y `(1, 2), (3, 4), …`.
   - A profundidad baja, el entrelazamiento sigue una ley de área y el MPS converge con `max_bond` pequeño; al crecer la profundidad hacia `n`, el rango de Schmidt satura hacia `2^(n/2)` y el truncamiento degrada la fidelidad de forma cuantificable (Schollwöck, 2011).
2. **Transformada Cuántica de Fourier (`qft_benchmark_circuit`):**
   - Reutiliza `umbral.research.phase_estimation.qft_operations` sobre `|input_state⟩`.
   - Sobre un estado computacional `|x⟩`, el estado resultante es un producto exacto con distribución uniforme `P(b) = 1 / 2^n` para toda cadena `b`, lo que proporciona un oráculo analítico exacto (`|P_sim - 1/2^n| <= 1e-9`) y un contraste estructural frente a circuitos altamente entrelazados.

---

## 2. Estimación de coste de contracción y correlación con tiempo real

### Dos niveles complementarios de estimación
1. **Estimador estructural independiente de motor (`estimate_circuit_contraction_cost`):** calcula directamente desde la IR el máximo número de puertas de 2 qubits que cruzan cualquier bipartición `1D`, la cota efectiva de *treewidth* `w = max_c min(cruces(c), min(c+1, n-c-1))` (Markov y Shi, 2008), la cota de `max_bond <= 2^w`, `log2_max_tensor_size` y el proxy constructivo de FLOPs (`log10_flops`).
2. **Árbol real de contracción de `cotengra` (`TensorNetworkEngine.contraction_cost`):** cuando el extra `umbral[tn]` está instalado (`quimb` + `cotengra`), invoca `amplitude_rehearse` con el optimizador elegido (`auto`, `greedy`, `random-greedy`, `hyper-greedy`, Gray y Kourtis, 2021) para extraer directamente `log10(FLOPs)` y `log2(max_tensor_size)` sin materializar el vector denso.

### Correlación con intervalo de confianza (`correlate_cost_vs_time`)
Para evitar confundir tendencias aparentes con ruido del runner, `correlate_cost_vs_time` calcula simultáneamente:
- **Correlación de Pearson `r`** (en escala `log10(coste)` frente a `log10(tiempo)` por defecto) y
- **Correlación de rangos de Spearman `rho`**,
junto con sus **intervalos de confianza bootstrap al 95 %** reproducibles por semilla (`n_bootstrap >= 1000`).

---

## 3. Compromisos fidelidad / *bond dimension*

En el método `mps` de `TensorNetworkEngine` ([#35](https://github.com/clevervi/Umbral/issues/35)), las puertas de 2 qubits se aplican con `renorm=False` (Vidal, 2003), de modo que `‖ψ‖²` aproxima la fidelidad acumulada y `1 - ‖ψ‖²` el error de truncamiento (`MPSTruncationReport`).

`summarize_bond_tradeoff` consolida el barrido en `max_bond` y reporta:
- Monotonicidad de la fidelidad estimada al aumentar `max_bond`.
- Dimensión de enlace mínima observada para alcanzar fidelidad `>= 0,95` y `>= 0,99`.
- Error L2 exacto frente al vector de estado de referencia (`umbral.engines.reference.statevector`) en `n <= 20`.

---

## 4. Verificación y contraste con statevector (`n <= 20`)

- `tests/unit/test_tensor_networks_research.py` (ejecutado en todos los PRs en `ci.yml`):
  - Valida ambas familias (`layered_random` y `qft`) y el registro `tensor_networks.v1` + `experiments/tensor_networks.toml`.
  - Contrasta amplitudes y probabilidades exactas frente a `ReferenceEngine` y comprueba la correlación positiva significativa (`correlate_cost_vs_time` con IC 95 %) entre coste estimado y tiempo real medido en una escalera creciente de `(n, profundidad)`.
- `tests/correctness/test_tn.py` (ejecutado con el extra `tn` instalado en `conformance.yml`):
  - Contrasta amplitudes individuales de `tn-contract` y vectores completos de `mps` frente al `statevector` de referencia sobre circuitos `layered_random` y `qft` (`n <= 20`).
  - Verifica `TensorNetworkEngine.contraction_cost` sobre `cotengra` y la curva monótona de fidelidad frente a `max_bond`.

---

## 5. Referencias

- Gray, J., & Kourtis, S. (2021). *Hyper-optimized tensor network contraction*. Quantum 5, 410. doi:10.22331/q-2021-03-15-410.
- Markov, I. L., & Shi, Y. (2008). *Simulating quantum computation by contracting tensor networks*. SIAM J. Comput. 38(3), 963–981. arXiv:quant-ph/0511069.
- Schollwöck, U. (2011). *The density-matrix renormalization group in the age of matrix product states*. Annals of Physics 326(1), 96–192. arXiv:1008.3477.
- Vidal, G. (2003). *Efficient classical simulation of slightly entangled quantum computations*. Phys. Rev. Lett. 91, 147902.
