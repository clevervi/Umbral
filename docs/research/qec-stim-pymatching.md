# Corrección de errores cuánticos (QEC): código de repetición y surface code con Stim + PyMatching

- **Issue:** [#42](https://github.com/clevervi/Umbral/issues/42) (clave de plan `S45`, M4 — PR [#193](https://github.com/clevervi/Umbral/pull/193)) · [#140](https://github.com/clevervi/Umbral/issues/140) (P2c)
- **Código reproducible:** [`src/umbral/research/qec.py`](../../src/umbral/research/qec.py) · [`tests/correctness/test_qec.py`](../../tests/correctness/test_qec.py) · [`tests/unit/test_qec.py`](../../tests/unit/test_qec.py)
- **Evidencia verificada en GitHub Actions:** [`qec-eval` #50628515905](https://github.com/clevervi/Umbral/actions/runs/50628515905) (barrido uniforme de §2–§5; artefacto `qec-eval-results`, `2026-12-20T13:01:59+00:00`)

> **Clase de evidencia y exclusiones:** todos los datos de esta página son **`simulated`** (simulación Clifford en CPU con Stim y decodificación MWPM con PyMatching). **No** son mediciones físicas. La sección 7 incorpora la combinación de clases de error calibradas de [#140](https://github.com/clevervi/Umbral/issues/140) en escenarios condicionados, también `simulated`; no usa 0,89 %/0,21 % como `p` uniforme ni modifica registros históricos. El presupuesto P2b está en [Clases de error de la ejecución 7](noise-error-classes.md).

---

## 1. Modelo de ruido exacto y entorno

- **Runner:** `ubuntu-latest` · CPU `AMD EPYC 9V45 96-Core Processor` (4 vCPU, `x86_64`, Python `3.12.16`)
- **Bibliotecas (extra opcional `qec`):** `stim==1.16.0`, `pymatching==2.4.0`
- **Modelo de ruido de circuito depolarizante uniforme** (parámetro físico único `p`):
  - `after_clifford_depolarization = p`
  - `after_reset_flip_probability = p`
  - `before_measure_flip_probability = p`
  - `before_round_data_depolarization = p`
- **Circuitos:**
  - `d = 1`: circuito base de memoria sin codificación (1 qubit: `R`, `X_ERROR(p)`, `rounds` rondas con `DEPOLARIZE1(p)`, `X_ERROR(p)`, `M`, `OBSERVABLE_INCLUDE`), omitiendo todas las instrucciones de error cuando `p = 0`.
  - `d in {3, 5, 7}`: generados por `stim.Circuit.generated` con tareas `repetition_code:memory` y `surface_code:rotated_memory_z`, usando `rounds = d`.
- **Muestreo y decodificación:** muestreo reproducible mediante [`umbral.engines.stim.sample_detectors`](../../src/umbral/engines/stim.py) (`#34`), modelo de error de detectores con `decompose_errors=True` y decodificación por lotes MWPM (`pymatching.Matching.from_detector_error_model(dem).decode_batch(...)`).
- **Incertidumbre:** intervalos de confianza de Wilson al 95 % (`z = 1,95996398...`) sobre la proporción binomial `errores_logicos / shots`. La tasa por ronda se reporta de forma auxiliar como `epsilon_L = 0,5 * (1 - (1 - 2 * p_L)^(1 / rounds))` para `p_L < 0,5`, **bajo los supuestos** de errores lógicos estacionarios e i.i.d. por ronda, sin efectos de borde temporal ni correlaciones entre rondas (supuestos que se desvían ligeramente cuando `rounds = d` es pequeño).

---

## 2. Verificación con ruido cero (`p = 0`)

| Código | `d` | Rondas | `p` | Errores / shots | `p_L` [IC Wilson 95 %] | Semilla |
|---|---:|---:|---:|---:|---:|---:|
| `repetition_memory` | 1 | 1 | 0,0000 | 0 / 10 000 | 0,00000 [0,00000, 0,00038] | 42 |
| `repetition_memory` | 3 | 3 | 0,0000 | 0 / 10 000 | 0,00000 [0,00000, 0,00038] | 139 |
| `surface_rotated_memory_z` | 1 | 1 | 0,0000 | 0 / 10 000 | 0,00000 [0,00000, 0,00038] | 236 |
| `surface_rotated_memory_z` | 3 | 3 | 0,0000 | 0 / 10 000 | 0,00000 [0,00000, 0,00038] | 333 |

En ambos códigos, las distancias 1 y 3 sin ruido producen exactamente `0` errores lógicos (y `0` eventos de síndrome).

---

## 3. Código de repetición (`repetition_memory`)

![Curva p_L vs p del código de repetición (Stim + PyMatching)](plots/qec-repetition-curve.svg)

| `d` | Rondas | `p` | Errores / shots | `p_L` [IC Wilson 95 %] | `epsilon_L`/ronda [IC 95 %] | Semilla |
|---:|---:|---:|---:|---:|---:|---:|
| 3 | 3 | 0,0050 | 85 / 50 000 | 0,00170 [0,00138, 0,00210] | 0,00057 [0,00046, 0,00070] | 10042 |
| 3 | 3 | 0,0100 | 376 / 50 000 | 0,00752 [0,00680, 0,00832] | 0,00252 [0,00228, 0,00279] | 11051 |
| 3 | 3 | 0,0200 | 1 407 / 50 000 | 0,02814 [0,02673, 0,02963] | 0,00956 [0,00907, 0,01008] | 12060 |
| 3 | 3 | 0,0400 | 4 335 / 50 000 | 0,08670 [0,08427, 0,08920] | 0,03075 [0,02983, 0,03170] | 13069 |
| 3 | 3 | 0,0500 | 6 145 / 50 000 | 0,12290 [0,12005, 0,12581] | 0,04487 [0,04373, 0,04605] | 14078 |
| 3 | 3 | 0,0600 | 8 196 / 50 000 | 0,16392 [0,16070, 0,16719] | 0,06201 [0,06062, 0,06344] | 15087 |
| 3 | 3 | 0,0800 | 11 755 / 50 000 | 0,23510 [0,23140, 0,23884] | 0,09542 [0,09354, 0,09733] | 16096 |
| 3 | 3 | 0,1000 | 14 978 / 50 000 | 0,29956 [0,29556, 0,30359] | 0,13133 [0,12889, 0,13381] | 17105 |
| 3 | 3 | 0,1200 | 17 496 / 50 000 | 0,34992 [0,34575, 0,35411] | 0,16522 [0,16215, 0,16837] | 18114 |
| 3 | 3 | 0,1500 | 20 448 / 50 000 | 0,40896 [0,40466, 0,41328] | 0,21661 [0,21221, 0,22116] | 19123 |
| 5 | 5 | 0,0050 | 10 / 50 000 | 0,00020 [0,00011, 0,00037] | 0,00004 [0,00002, 0,00007] | 20132 |
| 5 | 5 | 0,0100 | 74 / 50 000 | 0,00148 [0,00118, 0,00186] | 0,00030 [0,00024, 0,00037] | 21141 |
| 5 | 5 | 0,0200 | 541 / 50 000 | 0,01082 [0,00995, 0,01177] | 0,00218 [0,00201, 0,00238] | 22150 |
| 5 | 5 | 0,0400 | 3 543 / 50 000 | 0,07086 [0,06864, 0,07314] | 0,01505 [0,01455, 0,01557] | 23159 |
| 5 | 5 | 0,0500 | 5 845 / 50 000 | 0,11690 [0,11411, 0,11975] | 0,02593 [0,02525, 0,02664] | 24168 |
| 5 | 5 | 0,0600 | 8 268 / 50 000 | 0,16536 [0,16213, 0,16864] | 0,03859 [0,03770, 0,03949] | 25177 |
| 5 | 5 | 0,0800 | 13 534 / 50 000 | 0,27068 [0,26680, 0,27459] | 0,07218 [0,07074, 0,07365] | 26186 |
| 5 | 5 | 0,1000 | 17 385 / 50 000 | 0,34770 [0,34354, 0,35189] | 0,10580 [0,10367, 0,10799] | 27195 |
| 5 | 5 | 0,1200 | 20 592 / 50 000 | 0,41184 [0,40753, 0,41616] | 0,14663 [0,14324, 0,15016] | 28204 |
| 5 | 5 | 0,1500 | 22 766 / 50 000 | 0,45532 [0,45096, 0,45969] | 0,19154 [0,18574, 0,19782] | 29213 |
| 7 | 7 | 0,0050 | 3 / 50 000 | 0,00006 [0,00002, 0,00018] | 0,00001 [0,00000, 0,00003] | 30222 |
| 7 | 7 | 0,0100 | 10 / 50 000 | 0,00020 [0,00011, 0,00037] | 0,00003 [0,00002, 0,00005] | 31231 |
| 7 | 7 | 0,0200 | 245 / 50 000 | 0,00490 [0,00432, 0,00555] | 0,00070 [0,00062, 0,00080] | 32240 |
| 7 | 7 | 0,0400 | 2 800 / 50 000 | 0,05600 [0,05402, 0,05805] | 0,00841 [0,00810, 0,00874] | 33249 |
| 7 | 7 | 0,0500 | 5 509 / 50 000 | 0,11018 [0,10747, 0,11295] | 0,01747 [0,01699, 0,01796] | 34258 |
| 7 | 7 | 0,0600 | 8 694 / 50 000 | 0,17388 [0,17058, 0,17723] | 0,02961 [0,02893, 0,03030] | 35267 |
| 7 | 7 | 0,0800 | 14 940 / 50 000 | 0,29880 [0,29480, 0,30283] | 0,06097 [0,05974, 0,06224] | 36276 |
| 7 | 7 | 0,1000 | 19 459 / 50 000 | 0,38918 [0,38492, 0,39346] | 0,09683 [0,09465, 0,09909] | 37285 |
| 7 | 7 | 0,1200 | 22 333 / 50 000 | 0,44666 [0,44231, 0,45102] | 0,13682 [0,13272, 0,14122] | 38294 |
| 7 | 7 | 0,1500 | 24 049 / 50 000 | 0,48098 [0,47660, 0,48536] | 0,18657 [0,17715, 0,19807] | 39303 |

**Intervalos empíricos de cruce (`p_L`):**
- `d = 3` vs `d = 5`: `p ∈ [0,0500, 0,0600]` (IC 95 % disjuntos en `p = 0,0500`; solapados en `p = 0,0600`).
- `d = 5` vs `d = 7`: `p ∈ [0,0500, 0,0600]` (IC 95 % disjuntos en ambos extremos).

---

## 4. Surface code rotado Z (`surface_rotated_memory_z`)

![Curva p_L vs p del surface code rotado Z (Stim + PyMatching)](plots/qec-surface-curve.svg)

| `d` | Rondas | `p` | Errores / shots | `p_L` [IC Wilson 95 %] | `epsilon_L`/ronda [IC 95 %] | Semilla |
|---:|---:|---:|---:|---:|---:|---:|
| 3 | 3 | 0,0020 | 138 / 50 000 | 0,00276 [0,00234, 0,00326] | 0,00092 [0,00078, 0,00109] | 50042 |
| 3 | 3 | 0,0040 | 589 / 50 000 | 0,01178 [0,01087, 0,01276] | 0,00396 [0,00365, 0,00429] | 51051 |
| 3 | 3 | 0,0060 | 1 240 / 50 000 | 0,02480 [0,02347, 0,02620] | 0,00841 [0,00795, 0,00889] | 52060 |
| 3 | 3 | 0,0080 | 2 024 / 50 000 | 0,04048 [0,03879, 0,04224] | 0,01387 [0,01328, 0,01450] | 53069 |
| 3 | 3 | 0,0100 | 3 020 / 50 000 | 0,06040 [0,05835, 0,06252] | 0,02100 [0,02026, 0,02178] | 54078 |
| 3 | 3 | 0,0120 | 4 018 / 50 000 | 0,08036 [0,07801, 0,08278] | 0,02837 [0,02749, 0,02927] | 55087 |
| 3 | 3 | 0,0150 | 5 677 / 50 000 | 0,11354 [0,11079, 0,11635] | 0,04114 [0,04005, 0,04225] | 56096 |
| 5 | 5 | 0,0020 | 64 / 50 000 | 0,00128 [0,00100, 0,00163] | 0,00026 [0,00020, 0,00033] | 57105 |
| 5 | 5 | 0,0040 | 372 / 50 000 | 0,00744 [0,00672, 0,00823] | 0,00150 [0,00135, 0,00166] | 58114 |
| 5 | 5 | 0,0060 | 1 154 / 50 000 | 0,02308 [0,02180, 0,02443] | 0,00470 [0,00444, 0,00499] | 59123 |
| 5 | 5 | 0,0080 | 2 517 / 50 000 | 0,05034 [0,04846, 0,05229] | 0,01050 [0,01009, 0,01093] | 60132 |
| 5 | 5 | 0,0100 | 4 261 / 50 000 | 0,08522 [0,08280, 0,08770] | 0,01834 [0,01778, 0,01892] | 61141 |
| 5 | 5 | 0,0120 | 6 385 / 50 000 | 0,12770 [0,12480, 0,13065] | 0,02864 [0,02791, 0,02939] | 62150 |
| 5 | 5 | 0,0150 | 9 518 / 50 000 | 0,19036 [0,18694, 0,19382] | 0,04570 [0,04470, 0,04672] | 63159 |
| 7 | 7 | 0,0020 | 14 / 50 000 | 0,00028 [0,00017, 0,00047] | 0,00004 [0,00002, 0,00007] | 64168 |
| 7 | 7 | 0,0040 | 210 / 50 000 | 0,00420 [0,00367, 0,00481] | 0,00060 [0,00053, 0,00069] | 65177 |
| 7 | 7 | 0,0060 | 992 / 50 000 | 0,01984 [0,01865, 0,02110] | 0,00288 [0,00271, 0,00307] | 66186 |
| 7 | 7 | 0,0080 | 2 659 / 50 000 | 0,05318 [0,05125, 0,05518] | 0,00797 [0,00766, 0,00828] | 67195 |
| 7 | 7 | 0,0100 | 5 299 / 50 000 | 0,10598 [0,10331, 0,10871] | 0,01673 [0,01626, 0,01721] | 68204 |
| 7 | 7 | 0,0120 | 8 402 / 50 000 | 0,16804 [0,16479, 0,17134] | 0,02842 [0,02776, 0,02909] | 69213 |
| 7 | 7 | 0,0150 | 13 414 / 50 000 | 0,26828 [0,26441, 0,27218] | 0,05202 [0,05096, 0,05311] | 70222 |

**Intervalos empíricos de cruce (`p_L`):**
- `d = 3` vs `d = 5`: `p ∈ [0,0060, 0,0080]` (IC 95 % solapados en `p = 0,0060`; disjuntos en `p = 0,0080`).
- `d = 5` vs `d = 7`: `p ∈ [0,0060, 0,0080]` (IC 95 % disjuntos en `p = 0,0060`: `[0,02180, 0,02443]` vs `[0,01865, 0,02110]`; solapados en `p = 0,0080`: `[0,04846, 0,05229]` vs `[0,05125, 0,05518]`).

---

## 5. Comparación con la literatura y limitaciones

### Umbral publicado para el mismo modelo de ruido

El [tutorial oficial de Stim v1.16.0](https://github.com/quantumlib/Stim/blob/v1.16.0/doc/getting_started.ipynb) (§9) usa el mismo circuito (`surface_code:rotated_memory_z`), los mismos cuatro parámetros de ruido iguales a `p`, las mismas distancias y PyMatching. Da un umbral de *"roughly 1%"*, medido como error lógico **por ronda** con `rounds = 3d`. Para varios circuitos de medida de síndrome y modelos de ruido, Stephens (2014) obtiene umbrales entre 0,502 % y 1,140 % por puerta.

| Medida | Cruce `d = 3` / `5` | Cruce `d = 5` / `7` |
|---|---|---|
| `p_L` total, `rounds = d` (§4) | 0,6–0,8 % | 0,6–0,8 % |
| `epsilon_L` por ronda, `rounds = d` (§4) | 1,0–1,2 % | 1,2–1,5 % |
| `epsilon_L` por ronda, `rounds = 3d` (comprobación local) | 1,0–1,1 % | 1,0–1,1 % |

Con la misma medida que el tutorial, el cruce coincide con el ~1 % publicado. El cruce de `p_L` total sale más bajo porque la distancia mayor acumula más rondas.

La última fila se obtuvo en local el 2026-12-25 con 100 000 shots por punto, semilla 42, `stim==1.16.0` y `pymatching==2.4.0`; no procede de GitHub Actions. Los extremos son los puntos del barrido entre los que cambia el orden de las estimaciones centrales; en un extremo de cada cruce los IC 95 % se solapan. Valores de `epsilon_L`:

| `d` | `p = 0,008` | `p = 0,009` | `p = 0,010` | `p = 0,011` | `p = 0,012` |
|---:|---:|---:|---:|---:|---:|
| 3 | 0,01303 | 0,01611 | 0,01929 | 0,02311 | 0,02713 |
| 5 | 0,01073 | 0,01474 | 0,01911 | 0,02413 | 0,02944 |
| 7 | 0,00868 | 0,01313 | 0,01812 | 0,02448 | 0,03170 |

Para el código de repetición no se encontró un umbral publicado con este mismo ruido, así que su cruce (5–6 %) queda sin contrastar.

### Lectura y limitaciones


- **Coherencia cualitativa con la literatura:** los cruces empíricos de `p_L` observados para `surface_code:rotated_memory_z` (`p ∈ [0,0060, 0,0080]`, `d ∈ {3, 5, 7}`) son consistentes cualitativamente con el régimen de circuito depolarizante uniforme decodificado por MWPM, teniendo en cuenta diferencias exactas de familia de código y modelo de ruido frente a Fowler et al. (2012, *surface code* no rotado bajo ruido de circuito estándar) y benchmarks modernos de Stim/PyMatching (Gidney 2021; Higgott y Gidney 2023, que también evalúan modelos tipo SI1000). Bajo umbral (`p = 0,0020`), pasar de `d = 3` a `d = 7` reduce `p_L` de `0,00276` a `0,00028` (~10×). En el código de repetición (que corrige errores de *bit-flip* `X` —y, bajo el canal depolarizante empleado, la componente `X` de los errores `Y`—, sin proteger frente a errores de fase `Z`), `p_L` cae de `0,00170` a `0,00006` en `p = 0,0050` y el cruce de `p_L` ocurre en `p ∈ [0,0500, 0,0600]`.
- **No confundir cruces empíricos con umbrales asintóticos:** en un barrido con `rounds = d`, la distancia mayor acumula más rondas de error en la probabilidad total `p_L`, desplazando su cruce hacia valores de `p` más bajos que el umbral asintótico por ronda. A la inversa, los efectos de borde temporal desplazan el cruce de `epsilon_L` (por ejemplo, en la tabla del *surface code* de §4, `epsilon_L` cruza entre `p = 0,0100` y `p = 0,0150`: `d=3` vs `5` en `[0,0100, 0,0120]` y `d=5` vs `7` en `[0,0120, 0,0150]`).
- **Reproducibilidad cruzada verificada:** dos ejecuciones independientes en GitHub Actions ([`#50628515905`](https://github.com/clevervi/Umbral/actions/runs/50628515905) y [`#50629830643`](https://github.com/clevervi/Umbral/actions/runs/50629830643)) produjeron conteos de errores lógicos e intervalos de cruce bit a bit idénticos.
- **Limitaciones explícitas:**
  1. **Tamaño finito:** solo se barren distancias `d ∈ {3, 5, 7}` con `rounds = d`; para acotar un umbral asintótico cuantitativo se requerirían distancias mayores (`d ≥ 9–17`), más rondas (para suprimir bordes temporales), más shots y un ajuste de *finite-size scaling*.
  2. **Solapamiento estadístico:** con `50 000` shots por punto, los IC Wilson 95 % se solapan en uno de los extremos en tres de los cuatro cruces registrados.
  3. **Ruido idealizado:** el modelo depolarizante uniforme no captura *leakage*, *crosstalk* correlacionado, asimetría T1/T2 ni deriva temporal de un procesador físico.

---

## 6. Reproducción

En GitHub Actions: ejecutar el workflow manual [`.github/workflows/qec-eval.yml`](../../.github/workflows/qec-eval.yml).

En cualquier entorno con `uv` y Python ≥ 3.12:

```bash
uv sync --locked --extra qec
uv run --locked pytest tests/correctness/test_qec.py -ra
uv run --locked python -m umbral.research.qec \
  --shots 50000 \
  --zero-noise-shots 10000 \
  --seed 42 \
  --output-json results/qec-sweep.json \
  --output-md results/qec-sweep.md \
  --output-dir results
```

---

## 7. Combinación de clases de error (P2c de #140)

Issue: [#140](https://github.com/clevervi/Umbral/issues/140) (P2c). **Clase de evidencia: `simulated`** (Stim + PyMatching en CPU, sin QPU ni cuota). Las tasas de entrada son errores de canal `estimated` de la ejecución 7 descritos en [Clases de error de la ejecución 7](noise-error-classes.md); aquí no se usan 0,89 % ni 0,21 % como `p` uniforme, no se suma un `p` único entre clases y no se estima ningún umbral nuevo. Cada fila es un escenario condicionado. Los registros históricos y resultados experimentales no cambian. Las tablas las generan `error_class_scenarios_markdown` y `error_class_results_markdown`: `tests/unit/test_qec.py` comprueba literalmente la de escenarios y `tests/correctness/test_qec.py` comprueba literalmente las de resultados en Linux (donde corre `qec-eval`, Python 3.12 y Stim 1.16.0) y su compatibilidad estadística en otras plataformas, porque Stim no garantiza muestras idénticas entre anchuras SIMD o compiladores.

### Modelo de circuito

Circuito `surface_code:rotated_memory_z` aplanado de Stim (`d ∈ {3, 5, 7}`, `rounds = d`), muestreado con `umbral.engines.stim.sample_detectors`, DEM con `decompose_errors=True` y decodificación MWPM por lotes con PyMatching. 50 000 shots por punto, semilla `1000 + d`, IC Wilson 95 % sobre `p_L`. `ε`/ciclo es `0,5·(1 − (1 − 2·p_L)^(1/rounds))` para `p_L < 0,5`, con el supuesto i.i.d. por ronda ya declarado en §1; no es una tasa asintótica ni un umbral.

Inyección por clase (las clases inactivas quedan a cero):

- **Reposo (clase 0):** `PAULI_CHANNEL_1(p_X, p_Y, p_Z)` sesgado sobre los qubits de datos tras cada `MR`, con `p_X = p_Y = (1 − e^(−t/T1))/4` y `p_Z = (1 − e^(−t/T2))/2 − p_X` del twirl de T1/T2 (`estimated`); no se usa `DEPOLARIZE1` con el error total.
- **SPAM + H (clase 1):** `X_ERROR(readout_error)` antes de cada `M`/`MR` (SPAM agregado, sin separar preparación y medida) y `DEPOLARIZE1(3/2·r_sx)` tras cada `H`.
- **Dos qubits (clase 2):** `DEPOLARIZE2(5/4·r_cz)` tras cada `CX` (la capa de Clifford del RB ya va dentro de `r_cz`).
- **Combinado:** las tres clases anteriores a la vez.

Escenarios `estimated` de #140 (esquinas mínima/máxima por clase sobre los cinco qubits y cuatro aristas; no son un solo qubit físico):

| Escenario | Esquina | Duración | `t` (µs) | Qubit | `p_X=p_Y` | `p_Z` | SPAM | H (1Q) | CZ (2Q) |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|
| `low_a` | baja | a | 1,884 | 53 | 0,138 % | 0,153 % | 0,427 % | 0,023 % | 0,161 % |
| `high_a` | alta | a | 1,884 | 54 | 1,244 % | 3,740 % | 2,820 % | 0,132 % | 0,532 % |
| `low_b` | baja | b | 2,720 | 53 | 0,199 % | 0,221 % | 0,427 % | 0,023 % | 0,161 % |
| `high_b` | alta | b | 2,720 | 54 | 1,776 % | 5,257 % | 2,820 % | 0,132 % | 0,532 % |
| `low_c` | baja | c | 4,604 | 53 | 0,335 % | 0,373 % | 0,427 % | 0,023 % | 0,161 % |
| `high_c` | alta | c | 4,604 | 54 | 2,932 % | 8,384 % | 2,820 % | 0,132 % | 0,532 % |

- `low_*` toma el mínimo de cada clase (reposo en q53) y `high_*` el máximo (reposo en q54), por separado: es una envolvente, no un qubit real que tenga todas las tasas extremas a la vez. SPAM es `readout_error`; H es `3/2·r_sx`; CZ es `5/4·r_cz` (capa, no desnuda).
- La duración `t` es la espera larga de los datos durante la medida/reset: (a) `measure_2` = 1,884 µs (**inferior o incompleto**: no hay evidencia de que incluya el reset ni de que se solape); (b) `measure_reset` = 2,720 µs; (c) `readout_length_s + reset_2` = 4,604 µs. Las esperas cortas de las capas de puertas (<0,05 %) se omiten, así que `t` no es la duración total del ciclo de D4. La semántica de `measure_2`, `measure_reset` y `reset_2` no está documentada en la calibración.
- Procedencia (`estimated`): el código toma T1, T2, SPAM y CZ del [registro de la ejecución](hardware-runs/hardware-run-01a263c6-5dd3-7470-b48e-7f4a01393b9a.json) (`calibration.qubits.{q}.t1_s`, `t2_s`, `readout_error` y `calibration.two_qubit_gate_errors.cz_{a}_{b}`; `job.properties()`, `last_update` 2026-12-11 05:37:53 UTC), y H y duraciones del [registro de la predicción](noise-predictions/noise-prediction-01a263a9-6970-722b-a322-74f4b44626d9.json) (`calibration.gates[i].error` de `sx`, `calibration.gates[i].length_s` y `calibration.qubits.{q}.readout_length_s`; `backend.properties()`, `last_update` 2026-12-11 04:09:54 UTC). En los campos comunes (T1, T2, `readout_error`) ambos registros coinciden. Las dos horas son distintas: que la calibración de las 04:09:54 siguiera vigente a la hora del job (06:24) está **no determinado**.

### Secuencia D4 examinada (solo para la comparación con Fowler)

Código de superficie rotado con CNOT compiladas a CZ + H (`CNOT(d→a) = H_a·CZ·H_a` para estabilizadores Z; `CNOT(a→d) = H_d·CZ·H_d` para X), con conectividad de grado 4 que `ibm_marrakesh` (heavy-hex, grado ≤ 3) no tiene. Duraciones de la calibración de 04:09:54: CZ 68 ns, `sx` 36 ns, `rz` virtual. No es un ciclo medido ni el circuito de la simulación P2c, que usa `rotated_memory_z` con CX nativas y solo la espera larga.

| Capa | Duración | Qubit de medida Z | Qubit de medida X | Dato interior | Dato de borde |
|---|---|---|---|---|---|
| R: reset | 0 (a), incluido en `measure_reset` (b), `reset_2` 1,92 µs (c) | reset | reset | espera | espera |
| H₁ | 36 ns | H | H | H si su primera CZ es con un qubit X; si no, espera | ídem |
| CZ₁–CZ₄ | 4 × 68 ns | 4 CZ | 4 CZ | 4 CZ (2 con Z, 2 con X) | 2–3 CZ y 1–2 capas de espera |
| H intermedias | 0–2 × 36 ns | espera | espera | H al entrar y salir de sus CZ con qubits X (2 en total si son consecutivas, 4 si no) | ídem |
| H₂ | 36 ns | H | H | H final si su última CZ es con un qubit X | ídem |
| M: medida | `measure_2` 1,884 µs (a), `measure_reset` 2,72 µs (b), `readout_length_s` 2,684 µs (c) | medida | medida | espera | espera |

- Capas en serie; dentro de cada capa, todo en paralelo. Sin desacoplamiento dinámico, sin eliminación de fugas ni solapamiento de la medida con puertas. Puertas: 4·68 + (2 a 4)·36 = 344–416 ns.
- Duración total estimada: (a) 2,23–2,30 µs (**inferior o incompleto**: `measure_2` con reset de duración 0); (b) 3,06–3,14 µs (`measure_reset`); (c) 4,95–5,02 µs (`readout_length_s` + `reset_2`).
- No incluye: sobrecoste de conectividad heavy-hex (SWAP o código heavy-hex/heavy-square con qubits bandera, con más CZ, qubits y medidas; **no determinado**), latencia del decodificador, reacción del control clásico (Gidney y Ekerå suponen 10 µs) ni las esperas de las capas de puertas en la simulación P2c (<0,05 %). La semántica de `measure_2`, `measure_reset` y `reset_2` no está documentada; `measure_2` tiene además otro error en el registro (0,62 % frente al 1,21 % de `readout_error` en q53) y no está documentado cuál corresponde a una medida a mitad de circuito.

### Clases aisladas (duración b)

Cada clase por separado en `low_b` y `high_b`; las otras dos quedan a cero:

| Escenario | Clase | `d` | Rondas | Errores / shots | `p_L` [IC Wilson 95 %] | `ε`/ciclo [IC 95 %] | Semilla |
|---|---|---:|---:|---:|---:|---:|---:|
| `low_b` | Reposo (clase 0) | 3 | 3 | 43 / 50 000 | 0,00086 [0,00064, 0,00116] | 0,00029 [0,00021, 0,00039] | 1003 |
| `low_b` | Reposo (clase 0) | 5 | 5 | 3 / 50 000 | 0,00006 [0,00002, 0,00018] | 0,00001 [0,00000, 0,00004] | 1005 |
| `low_b` | Reposo (clase 0) | 7 | 7 | 0 / 50 000 | 0,00000 [0,00000, 0,00008] | 0,00000 [0,00000, 0,00001] | 1007 |
| `low_b` | SPAM + H (clase 1) | 3 | 3 | 16 / 50 000 | 0,00032 [0,00020, 0,00052] | 0,00011 [0,00007, 0,00017] | 1003 |
| `low_b` | SPAM + H (clase 1) | 5 | 5 | 1 / 50 000 | 0,00002 [0,00000, 0,00011] | 0,00000 [0,00000, 0,00002] | 1005 |
| `low_b` | SPAM + H (clase 1) | 7 | 7 | 0 / 50 000 | 0,00000 [0,00000, 0,00008] | 0,00000 [0,00000, 0,00001] | 1007 |
| `low_b` | CZ (clase 2) | 3 | 3 | 31 / 50 000 | 0,00062 [0,00044, 0,00088] | 0,00021 [0,00015, 0,00029] | 1003 |
| `low_b` | CZ (clase 2) | 5 | 5 | 4 / 50 000 | 0,00008 [0,00003, 0,00021] | 0,00002 [0,00001, 0,00004] | 1005 |
| `low_b` | CZ (clase 2) | 7 | 7 | 1 / 50 000 | 0,00002 [0,00000, 0,00011] | 0,00000 [0,00000, 0,00002] | 1007 |
| `high_b` | Reposo (clase 0) | 3 | 3 | 2886 / 50 000 | 0,05772 [0,05571, 0,05980] | 0,02003 [0,01931, 0,02078] | 1003 |
| `high_b` | Reposo (clase 0) | 5 | 5 | 2404 / 50 000 | 0,04808 [0,04624, 0,04999] | 0,01001 [0,00961, 0,01042] | 1005 |
| `high_b` | Reposo (clase 0) | 7 | 7 | 1679 / 50 000 | 0,03358 [0,03204, 0,03520] | 0,00494 [0,00471, 0,00519] | 1007 |
| `high_b` | SPAM + H (clase 1) | 3 | 3 | 636 / 50 000 | 0,01272 [0,01177, 0,01374] | 0,00428 [0,00396, 0,00462] | 1003 |
| `high_b` | SPAM + H (clase 1) | 5 | 5 | 265 / 50 000 | 0,00530 [0,00470, 0,00598] | 0,00106 [0,00094, 0,00120] | 1005 |
| `high_b` | SPAM + H (clase 1) | 7 | 7 | 95 / 50 000 | 0,00190 [0,00155, 0,00232] | 0,00027 [0,00022, 0,00033] | 1007 |
| `high_b` | CZ (clase 2) | 3 | 3 | 285 / 50 000 | 0,00570 [0,00508, 0,00640] | 0,00191 [0,00170, 0,00214] | 1003 |
| `high_b` | CZ (clase 2) | 5 | 5 | 217 / 50 000 | 0,00434 [0,00380, 0,00496] | 0,00087 [0,00076, 0,00100] | 1005 |
| `high_b` | CZ (clase 2) | 7 | 7 | 127 / 50 000 | 0,00254 [0,00214, 0,00302] | 0,00036 [0,00031, 0,00043] | 1007 |

### Combinado en los seis escenarios

Las tres clases a la vez (0+1+2):

| Escenario | Clase | `d` | Rondas | Errores / shots | `p_L` [IC Wilson 95 %] | `ε`/ciclo [IC 95 %] | Semilla |
|---|---|---:|---:|---:|---:|---:|---:|
| `low_a` | Combinado (0+1+2) | 3 | 3 | 188 / 50 000 | 0,00376 [0,00326, 0,00434] | 0,00126 [0,00109, 0,00145] | 1003 |
| `low_a` | Combinado (0+1+2) | 5 | 5 | 76 / 50 000 | 0,00152 [0,00121, 0,00190] | 0,00030 [0,00024, 0,00038] | 1005 |
| `low_a` | Combinado (0+1+2) | 7 | 7 | 22 / 50 000 | 0,00044 [0,00029, 0,00067] | 0,00006 [0,00004, 0,00010] | 1007 |
| `high_a` | Combinado (0+1+2) | 3 | 3 | 6020 / 50 000 | 0,12040 [0,11758, 0,12328] | 0,04387 [0,04274, 0,04503] | 1003 |
| `high_a` | Combinado (0+1+2) | 5 | 5 | 8101 / 50 000 | 0,16202 [0,15882, 0,16528] | 0,03767 [0,03679, 0,03856] | 1005 |
| `high_a` | Combinado (0+1+2) | 7 | 7 | 10067 / 50 000 | 0,20134 [0,19785, 0,20488] | 0,03549 [0,03471, 0,03628] | 1007 |
| `low_b` | Combinado (0+1+2) | 3 | 3 | 262 / 50 000 | 0,00524 [0,00464, 0,00591] | 0,00175 [0,00155, 0,00198] | 1003 |
| `low_b` | Combinado (0+1+2) | 5 | 5 | 120 / 50 000 | 0,00240 [0,00201, 0,00287] | 0,00048 [0,00040, 0,00058] | 1005 |
| `low_b` | Combinado (0+1+2) | 7 | 7 | 30 / 50 000 | 0,00060 [0,00042, 0,00086] | 0,00009 [0,00006, 0,00012] | 1007 |
| `high_b` | Combinado (0+1+2) | 3 | 3 | 7922 / 50 000 | 0,15844 [0,15527, 0,16167] | 0,05965 [0,05829, 0,06104] | 1003 |
| `high_b` | Combinado (0+1+2) | 5 | 5 | 11554 / 50 000 | 0,23108 [0,22741, 0,23480] | 0,05833 [0,05713, 0,05955] | 1005 |
| `high_b` | Combinado (0+1+2) | 7 | 7 | 14797 / 50 000 | 0,29594 [0,29195, 0,29996] | 0,06009 [0,05887, 0,06133] | 1007 |
| `low_c` | Combinado (0+1+2) | 3 | 3 | 465 / 50 000 | 0,00930 [0,00850, 0,01018] | 0,00312 [0,00285, 0,00342] | 1003 |
| `low_c` | Combinado (0+1+2) | 5 | 5 | 226 / 50 000 | 0,00452 [0,00397, 0,00515] | 0,00091 [0,00080, 0,00103] | 1005 |
| `low_c` | Combinado (0+1+2) | 7 | 7 | 110 / 50 000 | 0,00220 [0,00183, 0,00265] | 0,00031 [0,00026, 0,00038] | 1007 |
| `high_c` | Combinado (0+1+2) | 3 | 3 | 11957 / 50 000 | 0,23914 [0,23542, 0,24290] | 0,09748 [0,09558, 0,09943] | 1003 |
| `high_c` | Combinado (0+1+2) | 5 | 5 | 17920 / 50 000 | 0,35840 [0,35421, 0,36261] | 0,11150 [0,10923, 0,11384] | 1005 |
| `high_c` | Combinado (0+1+2) | 7 | 7 | 21909 / 50 000 | 0,43818 [0,43384, 0,44253] | 0,12908 [0,12547, 0,13293] | 1007 |

### Lectura

- **Clases aisladas:** en `low_b` y `high_b`, cada una de las tres clases reduce `p_L` y `ε` al pasar de `d = 3` a `d = 7`, con IC Wilson 95 % disjuntos. Es consistente con que cada clase aislada esté por debajo de su umbral en este circuito y rango de distancias; no da un valor de umbral.
- **Combinado `low_*`:** se suprime en los tres escenarios (a, b y c): `p_L` y `ε` bajan con `d` y los IC de `d = 3` y `d = 7` no se solapan.
- **Combinado `high_a`:** `p_L` crece con `d` porque `rounds = d` acumula más rondas, pero `ε` por ciclo baja con `d` (IC disjuntos); no se puede leer como un umbral a partir de `p_L` total.
- **Combinado `high_b`:** cada clase aislada se suprime, pero el combinado no: `p_L` crece con `d` (IC disjuntos) y `ε` queda casi plano en torno a 0,06 por ciclo (IC solapados entre `d = 3` y `d = 7`). Por tanto, el comportamiento del combinado no se deduce de los umbrales de las clases por separado.
- **Combinado `high_c`:** `p_L` y `ε` crecen con `d` (IC disjuntos); tampoco se deduce de las clases aisladas.
- **Sin umbral nuevo:** con `d ≤ 7`, `rounds = d` y escenarios condicionados no se hace *finite-size scaling* ni se afirma un umbral asintótico. Las cifras son errores lógicos simulados, no mediciones del dispositivo.

### Comparación con Fowler (por paso y por ciclo)

Fowler et al. (2012, §VII B) define umbrales **por clase** y **con las otras clases a cero**; cada clase tiene su número de oportunidades por ciclo, y el umbral por ciclo no es linealmente igual al umbral por paso:

| Clase (Fowler) | Operaciones | Oportunidades por ciclo | Umbral por paso | Umbral por ciclo |
|---|---|---:|---:|---:|
| 0: reposo de datos | reposo | 4 pasos | 4,3 % | 15,5 % (no es 4× exacto: los errores pueden cancelarse) |
| 1: medida Z | preparación y medida | 2 | 25 % | 50 % |
| 1: medida X | preparación, 2 H y medida | 4 | 12,5 % | 50 % |
| 2: CNOT | 4 CNOT por qubit interior | 4 | 1,25 % | ≈ 5 % |

- **Clase 2:** en la secuencia de D4 hay 4 CZ por qubit interior, con `e_cz` de capa 0,16–0,53 % (λ hasta 2,1 % por ciclo). La comparación con Fowler solo es indicativa **por ciclo** y con esas 4 oportunidades: CZ + H no es un CNOT y la H de datos no tiene clase equivalente en Fowler. La simulación P2c usa CX nativas, no la compilación CZ + H, así que no se convierte en un umbral de CZ.
- **Clase 1:** D4 tiene 1 preparación + 1 medida (SPAM agregado que no se puede repartir) y 2 H; D3 da 0,5–3,1 % por ciclo (`estimated`). Solo cabe comparación **por ciclo** (50 % de Fowler con 2 o 4 oportunidades), y es indicativa.
- **Reposo (clase 0): no determinado.** Fowler reparte el reposo en 4 pasos iguales con errores despolarizantes que pueden cancelarse; aquí es una sola espera larga con un canal sesgado (en la envolvente de a/b/c, `p_Z` de 0,15 % a 8,38 % frente a `p_X + p_Y` de 0,28 % a 5,93 %) y con T2 de eco, que subestima el desfase de un reposo libre (T2* no publicado). Comparar 0,4–14,3 % por ciclo (λ de la espera larga) con 4,3 % por paso no es válido, y hacerlo con 15,5 % por ciclo tampoco identifica un umbral porque el umbral por ciclo depende del reparto temporal y del sesgo del canal.
- **Combinación:** Fowler no da regla para combinar clases; P2c muestra que en `high_b` el combinado no se suprime aunque cada clase aislada sí, y en `high_c` empeora con `d`. Eso es un resultado `simulated` de un escenario condicionado, no un umbral del dispositivo.

### Limitaciones

- **Circuito y conectividad:** se simula `surface_code:rotated_memory_z` estándar (grado 4, CX nativas) en vez de la secuencia D4 con CNOT compiladas a CZ + H; no se modela heavy-hex (grado ≤ 3; sus ≈ 0,45 % publicados solo valen para errores X y no se usan como `p_th`), ni SWAP/códigos con qubits bandera ni latencia del decodificador. Heavy-square solo sería ilustrativo y SI1000 no se usa porque las fuentes publicadas se contradicen.
- **Ruido:** SPAM agregado como `X_ERROR` con `readout_error` medio (no se separa preparación/lectura ni la asimetría P(0|1)/P(1|0)); reposo solo en la espera larga con T2 de eco; H y CX con canales despolarizantes; sin fugas, diafonía, errores coherentes, correlaciones entre rondas ni deriva temporal. Las esperas cortas (<0,05 %) se omiten.
- **Escenarios y estadística:** las esquinas son envolventes de mínimos/máximos por clase, no un qubit físico; (a) es una duración inferior o incompleta; `50 000` shots y `d ≤ 7` dejan IC amplios en tasas bajas y no permiten *finite-size scaling*. `ε` supone errores i.i.d. por ronda. Todo es `simulated`; no se mezcla con la retención `hardware_measured` ni con el presupuesto P2b.

## Referencias

- Gottesman, D. (1997). *Stabilizer Codes and Quantum Error Correction*. PhD thesis, Caltech — `arXiv:quant-ph/9705052`
- Fowler, A. G., Mariantoni, M., Martinis, J. M., Cleland, A. N. (2012). *Surface codes: Towards practical large-scale quantum computation*. Phys. Rev. A 86, 032324 — `arXiv:1208.0928`
- Stephens, A. M. (2014). *Fault-tolerant thresholds for quantum error correction with the surface code* — `arXiv:1311.5003`
- Gidney, C. (2021). *Stim: a fast stabilizer circuit simulator*. Quantum 5, 497 — `doi:10.22331/q-2021-07-06-497`
- Higgott, O., Gidney, C. (2023). *Sparse Blossom: correcting a million errors per core second with minimum-weight matching* — `arXiv:2303.15933`
