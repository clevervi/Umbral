# Corrección de errores cuánticos (QEC): código de repetición y surface code con Stim + PyMatching

- **Issue:** [#42](https://github.com/clevervi/Umbral/issues/42) (clave de plan `S45`, M4 — PR [#193](https://github.com/clevervi/Umbral/pull/193))
- **Código reproducible:** [`src/umbral/research/qec.py`](../../src/umbral/research/qec.py) · [`tests/correctness/test_qec.py`](../../tests/correctness/test_qec.py) · [`tests/unit/test_qec.py`](../../tests/unit/test_qec.py)
- **Evidencia verificada en GitHub Actions:** [`qec-eval` #50628515905](https://github.com/clevervi/Umbral/actions/runs/50628515905) (artefacto `qec-eval-results`, `2026-12-20T13:01:59+00:00`)

> **Clase de evidencia y exclusiones:** todos los datos de esta página son **`simulated`** (simulación Clifford en CPU con Stim y decodificación MWPM con PyMatching). **No** son mediciones físicas ni mezclan las clases de error de hardware de [#140](https://github.com/clevervi/Umbral/issues/140) (P2b, P2c y P7 continúan sin autorización).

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

## Referencias

- Gottesman, D. (1997). *Stabilizer Codes and Quantum Error Correction*. PhD thesis, Caltech — `arXiv:quant-ph/9705052`
- Fowler, A. G., Mariantoni, M., Martinis, J. M., Cleland, A. N. (2012). *Surface codes: Towards practical large-scale quantum computation*. Phys. Rev. A 86, 032324 — `arXiv:1208.0928`
- Stephens, A. M. (2014). *Fault-tolerant thresholds for quantum error correction with the surface code* — `arXiv:1311.5003`
- Gidney, C. (2021). *Stim: a fast stabilizer circuit simulator*. Quantum 5, 497 — `doi:10.22331/q-2021-07-06-497`
- Higgott, O., Gidney, C. (2023). *Sparse Blossom: correcting a million errors per core second with minimum-weight matching* — `arXiv:2303.15933`
