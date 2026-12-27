# Fábricas de estados mágicos y coste fault-tolerant

- **Issue:** [#241](https://github.com/clevervi/Umbral/issues/241) · depende de [#237](https://github.com/clevervi/Umbral/issues/237) y del modelo de superficie de [#92](https://github.com/clevervi/Umbral/issues/92)/[#140](https://github.com/clevervi/Umbral/issues/140)
- **Código:** [`src/umbral/research/fault_tolerant.py`](../../src/umbral/research/fault_tolerant.py) · [`tests/unit/test_fault_tolerant.py`](../../tests/unit/test_fault_tolerant.py)
- **Clase de evidencia:** **`estimated`** (modelo de contabilidad de escenarios). **No** es una simulación de fábrica, ni una estimación física validada, ni una medición de QPU. Sin claves reales ([UMBRAL-0008](../decisions/UMBRAL-0008-alcance-cientifico-y-etica.md)).

> **Aviso sobre los parámetros:** los tres escenarios de la tabla son **hipótesis didácticas** (`provenance="hypothesis"`) elegidas para probar el modelo y su sensibilidad. No son tasas publicadas ni cifras medidas por UMBRAL. Cualquier escenario real debe sustituir estos valores por parámetros con procedencia verificable.

## 1. Modelo

El módulo extiende la estimación lógica de [#237](https://github.com/clevervi/Umbral/issues/237) con el coste de suministrar estados mágicos:

- El cómputo usa [`surface_code_estimate`](../../src/umbral/research/resources.py): distancia impar `d` mínima que cumple el presupuesto de fallo, `ciclos_cómputo = pasos_no_Clifford · d` y `qubits_físicos_cómputo = routing_overhead · L · 2·(d+1)²`.
- Cada fábrica (`MagicStateFactoryModel`) declara `output_error` (error por estado), `code_cycles_per_state` (ciclos de código por estado), `logical_qubits` (parches lógicos que ocupa) y `provenance`. `factory_count` fábricas trabajan en paralelo.
- `ciclos_fábrica = ceil(t_states / factory_count) · code_cycles_per_state`.
- `ciclos_totales = max(ciclos_cómputo, ciclos_fábrica) + classical_latency_cycles`; las fábricas y el cómputo se solapan, y `factory_bottleneck` indica si la fábrica marca el ritmo.
- Los qubits físicos de las fábricas usan la misma `d` y `routing_overhead` que el cómputo: `factory_count · logical_qubits · routing_overhead · 2·(d+1)²`. No se modela una distancia propia de fábrica.
- Fallo por estados mágicos `≤ min(1, t_states · output_error)` (cota de la unión). Fallo total `≤ min(1, fallo_cómputo + fallo_mágico)` (cota de la unión).
- El presupuesto total es `SurfaceCodeModel.failure_budget`. Por defecto la superficie consume todo el presupuesto y la cota total puede superarlo; `compute_failure_budget` reserva explícitamente una parte para el cómputo. La tabla reparte `0,05` para el cómputo y exige que la cota total no supere `0,1`.
- Convención desde `EcdlpEstimate`: `non_clifford_steps = toffoli` y `t_states = t_gates` (7 T por Toffoli), con la estimación exacta de 256 bits de [#237](https://github.com/clevervi/Umbral/issues/237): **3342 qubits lógicos, 10 673 705 496 Toffoli y 7,47·10¹⁰ T**.

## 2. Escenarios de sensibilidad (hipótesis)

Entrada: estimación exacta a 256 bits; tasa física uniforme supuesta `p = 10⁻³`; presupuesto total `B = 0,1`; `compute_failure_budget = 0,05`.

| Escenario | Fábricas | Ciclos cómputo | Ciclos fábrica | Ciclos totales | Tiempo | Qubits físicos cómputo | Qubits físicos fábricas | Qubits físicos total | Cuello | Fallo cómputo | Fallo mágico | Fallo total |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---|---:|---:|---:|
| optimista (hipótesis) | 500 | 3,31·10¹¹ | 8,97·10⁹ | 3,31·10¹¹ | 3,31·10⁵ s | 1,03·10⁷ | 1,84·10⁷ | 2,87·10⁷ | cómputo | 0,01 | 7,47·10⁻⁴ | 0,01 |
| central (hipótesis) | 100 | 3,31·10¹¹ | 1,87·10¹¹ | 3,31·10¹¹ | 3,31·10⁵ s | 1,03·10⁷ | 6,14·10⁶ | 1,64·10⁷ | cómputo | 0,01 | 7,47·10⁻³ | 0,02 |
| conservador (hipótesis) | 20 | 3,31·10¹¹ | 4,48·10¹² | 4,48·10¹² | 4,48·10⁶ s | 1,03·10⁷ | 1,97·10⁶ | 1,22·10⁷ | fábrica | 0,01 | 0,75 | 0,76 |

Lectura de los escenarios:

- En el central y el optimista el **cómputo** marca el tiempo (`≈ 3,31·10¹¹` ciclos, `≈ 3,31·10⁵ s` con `cycle_seconds = 10⁻⁶`); en el conservador la **fábrica** de estados mágicos pasa a ser el cuello (`≈ 4,48·10¹²` ciclos).
- Aumentar `factory_count` reduce los ciclos de fábrica y puede eliminar el cuello de suministro, pero multiplica linealmente los qubits físicos de las fábricas.
- Con `output_error = 10⁻¹¹`, 7,47·10¹⁰ estados implican una cota de fallo mágico de `0,75` que agota el presupuesto: el escenario conservador **no** cumple `within_failure_budget`. Mejorar el error por estado (o reducir `t_states`) es indispensable antes de que el problema sea solo de tiempo.
- El fallo de cómputo (`0,01`) es la cota de superficie con presupuesto `0,05`, no el presupuesto completo; la cota total suma ambas contribuciones.

## 3. Límites

- Modelo de contabilidad determinista: no simula decodificación, destilación ni correlaciones entre estados mágicos.
- El fallo total es una cota de la unión; no supone independencia ni reparte el presupuesto automáticamente.
- Todos los parámetros de fábrica y la `p` uniforme son supuestos declarados; los números de la tabla no deben citarse como publicados.
- No se ejecutó QPU ni se consumió cuota IBM; no se usan claves, direcciones ni fondos reales.
