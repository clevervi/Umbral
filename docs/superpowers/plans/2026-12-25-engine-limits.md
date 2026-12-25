# Medición de límites por motor: plan de implementación

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** construir la herramienta que mide hasta cuántos qubits llega cada método y motor en `ubuntu-latest`, y qué falla después (#13).

**Architecture:** un proceso padre recorre tamaños crecientes y lanza cada ejecución en un subproceso vigilado. El hijo construye el circuito, lo ejecuta por la vía `exact`, `shots` o `native` y devuelve un JSON. Un agregador convierte los registros de los 26 jobs en umbrales, curvas e informe.

**Tech Stack:** Python 3.12, biblioteca estándar y NumPy; extras `aer`, `qsim`, `stim` y `tn`; pytest; GitHub Actions.

**Spec:** [`2026-12-25-engine-limits-design.md`](../specs/2026-12-25-engine-limits-design.md)

Este plan llega hasta la herramienta, sus pruebas y el workflow (entrega 1 de la spec). `smoke`, campaña e informe final van después; la campaña exige aprobación expresa.

## Global Constraints

- No se modifica nada en `src/umbral/engines/` ni en `selection_rules.toml`.
- Sin dependencias nuevas. `limits*.py` se importa sin extras instalados: las bibliotecas de motores se cargan dentro de las funciones.
- 90 s por ejecución; vigilancia cada 50 ms; corte si quedan menos de 1 GiB disponibles; `oom_score_adj = 1000` en el hijo; nunca `ulimit -v`.
- 3 repeticiones por umbral, en el mismo job. Tope de 4096 qubits. 1024 shots en `shots`; 100 muestras en `native` de stabilizer.
- Tolerancias: `1e-9` en `complex128`, `1e-6` en `complex64`, chi-cuadrado con `p > 1e-3`.
- `code_cap` y `estimate` se publican siempre como límites de UMBRAL, nunca del método.
- Workflow solo manual, `permissions: {}` y `contents: read` por job, acciones fijadas por SHA (las mismas que `runner-noise.yml`), artefactos ≤ 25 MiB y 14 días.
- Documentación y mensajes en español; `ruff`, `pyright` (estricto en `src` y `scripts`) y `pytest` limpios. Commits: Conventional Commits con `Refs #13`.

## Precisiones a la spec

Surgieron al planificar; el resto de la spec no cambia.

1. **Validación de muestras con 4 qubits, no con el tamaño mínimo del barrido.** Con 16 qubits hay 65 536 resultados y solo 1024 muestras: chi-cuadrado no es válido. `exact` y las amplitudes sí se validan en el tamaño mínimo. En validación, `native` de stabilizer usa 1024 muestras.
2. **La QFT parte del estado alternado `1010…`.** Desde `0…0` las fases controladas no actúan y el caso sería trivial.
3. **Generador de QFT propio.** El existente falla con `OverflowError` a 1100 qubits, al calcular `2 ** (k - j)`. Aquí se usa `math.ldexp(math.pi, -(k - j))`.
4. **Los 90 s cubren todo el subproceso**, incluida la construcción del circuito. Cada registro indica la fase (`import`, `build` o `run`), para no atribuir al motor un límite que es de Python.
5. **Tiempo máximo por job de 2880 s (48 min).** Lo que no dé tiempo a medir consta como `not_measured`.
6. **Cuatro módulos en vez de uno**, por tamaño y responsabilidad.

## Archivos

| Archivo | Responsabilidad |
|---|---|
| `src/umbral/benchmarking/limits.py` | Tipos, combinaciones, familias de circuito y búsqueda del límite |
| `src/umbral/benchmarking/limits_probe.py` | Lo que corre el hijo: ejecución por cada vía, validación y causa del error |
| `src/umbral/benchmarking/limits_watch.py` | Lanzar y vigilar el hijo |
| `src/umbral/benchmarking/limits_report.py` | Agregación, informe y curvas |
| `scripts/engine_limits.py` | CLI: `plan`, `probe`, `sweep`, `analyze` |
| `.github/workflows/engine-limits.yml` | Ejecución manual |
| `tests/unit/test_engine_limits.py` | Todo lo que no necesita extras, y el workflow |
| `tests/correctness/test_engine_limits.py` | Corrección por combinación; se omite sin el extra |

## Review Focus

1. **Amplitud que se redondea a cero** (QFT con miles de qubits): es un resultado correcto, no un fallo. `NaN` o infinito sí es `engine_error`. → Tarea 2
2. **El hijo muere sin escribir JSON, o la biblioteca escribe avisos en `stdout`**: se clasifica la causa y el barrido sigue. → Tarea 3
3. **El hijo deja procesos nietos al cortarlo**: muere el grupo entero, para que no ocupen memoria en la siguiente prueba. → Tarea 3
4. **Se agota el tiempo del job a mitad de una familia**: se conserva lo medido y no se publica un umbral a medias. → Tareas 1 y 4
5. **Falta el artefacto de un job en el informe**: aparece como ausente y `analyze` termina con código 1. → Tarea 5

---

### Task 1: Combinaciones, circuitos y búsqueda

**Files:**
- Create: `src/umbral/benchmarking/limits.py`
- Test: `tests/unit/test_engine_limits.py`

**Interfaces:**
- Consumes: `umbral.engines.ir.Circuit`, `CircuitBuilder`; `umbral.core.contracts.Method`, `Precision`.
- Produces:
  - `Output = Literal["exact", "shots", "native"]`; `Family = Literal["ghz", "qft", "layers8", "layersn"]`
  - `Cause = Literal["ok", "code_cap", "estimate", "memory", "timeout", "engine_error"]`
  - `Combo(engine: str, method: Method, precision: Precision, output: Output)`, dataclass congelada con `key: str`, por ejemplo `"aer-statevector-complex64-exact"`
  - `COMBOS: tuple[Combo, ...]`; `FAMILIES: tuple[Family, ...]`; `combo_from_key(key: str) -> Combo`
  - `applies(combo: Combo, family: Family) -> bool`
  - `build_circuit(family: Family, n: int, *, clifford: bool, seed: int = 13) -> Circuit`
  - `is_scalable(combo: Combo) -> bool`: `native` y método distinto de `statevector`
  - `ProbeResult(n: int, cause: Cause, phase: str, wall_s: float, peak_rss_bytes: int, detail: str = "")`
  - `LimitResult(status: Literal["threshold", "no_limit", "none_ok", "not_measured"], threshold: int | None, first_failure: int | None, cause: Cause | None, probes: tuple[ProbeResult, ...])`
  - `find_limit(probe: Callable[[int], ProbeResult], *, scalable: bool, expired: Callable[[], bool], reps: int = 3) -> LimitResult`
  - Constantes `DENSE_START = (16, 20, 22, 24)`, `MAX_N = 4096`, `REPS = 3`, `SHOTS = 1024`, `NATIVE_SAMPLES = 100`

- [ ] **Step 1: Escribir las pruebas que fallan**

`fake(limit)` devuelve una función que responde `ok` si `n <= limit` y `memory` si no; `never = lambda: False`.

```python
def test_combos_and_applicability():
    assert len(COMBOS) == 26 and len({c.key for c in COMBOS}) == 26
    assert all(combo_from_key(c.key) == c for c in COMBOS)
    assert not any(c.engine == "reference" and c.output == "native" for c in COMBOS)
    assert not applies(combo_from_key("stim-stabilizer-complex128-native"), "qft")

@pytest.mark.parametrize("family", ["ghz", "layers8", "layersn"])
def test_clifford_families(family):
    a = build_circuit(family, 12, clifford=True)
    assert a.is_clifford and a == build_circuit(family, 12, clifford=True)

def test_layer_depths_and_qft():
    # Cada capa: ry, rz en todos los qubits y cz en ladrillo.
    assert build_circuit("layers8", 12, clifford=False).count_ops()["ry"] == 8 * 12
    assert build_circuit("layersn", 12, clifford=False).count_ops()["ry"] == 12 * 12
    assert build_circuit("qft", 12, clifford=False).count_ops()["x"] == 6
    build_circuit("qft", 1100, clifford=False)  # no desborda

def test_dense_limit_repeats_last_ok_and_first_failure():
    r = find_limit(fake(27), scalable=False, expired=never)
    assert (r.status, r.threshold, r.first_failure, r.cause) == ("threshold", 27, 28, "memory")
    ns = [p.n for p in r.probes]
    assert ns.count(27) == 3 and ns.count(28) == 3 and max(ns) == 28

def test_scalable_limit_brackets_within_ten_percent():
    r = find_limit(fake(700), scalable=True, expired=never)
    assert r.threshold <= 700 < r.first_failure
    assert r.first_failure - r.threshold <= 0.1 * r.threshold

def test_scalable_without_failure_reports_no_limit():
    r = find_limit(fake(10**6), scalable=True, expired=never)
    assert (r.status, r.threshold, r.first_failure) == ("no_limit", None, None)
    assert [p.n for p in r.probes].count(4096) == 3

def test_failure_at_first_size():
    r = find_limit(fake(3), scalable=False, expired=never)
    assert (r.status, r.threshold, r.first_failure) == ("none_ok", None, 16)

def test_flaky_candidate_steps_down():
    # n=26 funciona la primera vez y falla después; el resto hasta 25 funciona.
    r = find_limit(flaky_at(26, limit=26), scalable=False, expired=never)
    assert (r.threshold, r.first_failure) == (25, 26)

def test_expired_budget_never_publishes_threshold():
    calls = itertools.count()
    r = find_limit(fake(27), scalable=False, expired=lambda: next(calls) >= 5)
    assert r.status == "not_measured" and r.threshold is None and len(r.probes) == 5
```

- [ ] **Step 2: Comprobar que fallan.** Run: `python3 -m uv run --locked --no-sync pytest tests/unit/test_engine_limits.py -q`. Expected: FAIL, no existe `umbral.benchmarking.limits`.

- [ ] **Step 3: Implementar `limits.py`**
  - Motores: Aer statevector `complex64` y `complex128`, qsim `complex64`, y en `complex128` Aer `mps` y `stabilizer`, `tn` `mps` y `tn-contract`, `stim` `stabilizer` y `reference` `statevector`.
  - Capas no Clifford: `ry` y `rz` con ángulos uniformes en `[0, 2π)` y `cz` en ladrillo. Clifford: dos puertas por qubit elegidas entre `h`, `s`, `sdg`, `x`, y el mismo `cz`. Generador: `random.Random` con la semilla de `derive_seed`.
  - QFT: `x` en los qubits pares, `h` y `cp` y los `swap` finales.
  - Búsqueda: `expired()` se consulta antes de **cada** ejecución. Densa: `DENSE_START` y después de uno en uno. Escalable: 16, 32… 4096, y bisección hasta `fallo - ok <= max(1, 0.1 * ok)`. Después completa 3 ejecuciones del candidato: si alguna falla, ese tamaño pasa a ser el primer fallo y el candidato baja al mayor `n` ya probado con éxito. Al final completa 3 del primer fallo. `cause` es la más frecuente entre los fallos de ese tamaño.
  - En `test_flaky_candidate_steps_down`, un éxito aislado en el primer fallo no lo invalida: el umbral exige 3 de 3.

- [ ] **Step 4: Comprobar que pasan.** Mismo comando. Expected: PASS.

- [ ] **Step 5: Commit.** `feat(benchmarking): búsqueda del límite de qubits por motor`

### Task 2: Ejecución de una prueba y validación

**Files:**
- Create: `src/umbral/benchmarking/limits_probe.py`
- Test: `tests/correctness/test_engine_limits.py`, `tests/unit/test_engine_limits.py`

**Interfaces:**
- Consumes: Tarea 1; `default_registry` de `umbral.engines.base`; `_to_qiskit`, `_to_cirq`, `_build_quimb_circuit`, `to_stim_circuit`, `decompose_to_2q`; `statevector` de `umbral.engines.reference`; `chi_square_pvalue`; `current_peak_rss_bytes`.
- Produces:
  - `ProbeValue = complex | Mapping[str, float] | Mapping[str, int]` (amplitud, probabilidades o cuentas)
  - `execute(combo: Combo, circuit: Circuit, *, seed: int, samples: int | None = None) -> ProbeValue`; `samples` sustituye a `SHOTS` o `NATIVE_SAMPLES`
  - `classify_error(exc: BaseException, combo: Combo, n: int) -> Cause`
  - `check_finite(value: ProbeValue) -> None`
  - `validate(combo: Combo, family: Family, n: int, *, seed: int) -> tuple[bool, float]`: resultado y error máximo o p-valor
  - `child_main(payload: Mapping[str, JSONValue], result_path: Path) -> None`: `payload` lleva `combo`, `family`, `n`, `seed` y `mode` (`"probe"` o `"validate"`)

- [ ] **Step 1: Escribir las pruebas que fallan**

```python
# tests/correctness: parametrizada por combinación y familia aplicable; pytest.skip si
# default_registry().create(combo.engine).available() es falso.
def test_combo_matches_reference(combo, family):
    sampled = combo.output == "shots" or (combo.output == "native" and combo.method == "stabilizer")
    ok, metric = validate(combo, family, 4 if sampled else 10, seed=13)
    assert ok, metric

# tests/unit, sin extras
def test_classify_error():
    aer = combo_from_key("aer-statevector-complex128-exact")
    stim = combo_from_key("stim-stabilizer-complex128-exact")
    capacity = CapacityExceededError("aer", "x")
    assert classify_error(capacity, aer, 31) == "code_cap"
    assert classify_error(capacity, aer, 29) == "estimate"
    assert classify_error(CapacityExceededError("stim", "x"), stim, 21) == "code_cap"
    assert classify_error(MemoryError(), aer, 28) == "memory"
    assert classify_error(RuntimeError("Insufficient memory to run circuit"), aer, 28) == "memory"
    assert classify_error(RuntimeError("std::bad_alloc"), aer, 28) == "memory"
    assert classify_error(ValueError("otro"), aer, 28) == "engine_error"

def test_zero_amplitude_is_valid_but_nan_is_not():
    check_finite(0j)
    with pytest.raises(ValueError):
        check_finite(complex("nan"))

def test_validate_rejects_wrong_output(monkeypatch):
    monkeypatch.setattr(limits_probe, "execute", lambda *a, **k: {"0000": 1.0})
    ok, _ = validate(combo_from_key("reference-statevector-complex128-exact"), "qft", 4, seed=13)
    assert not ok
```

- [ ] **Step 2: Comprobar que fallan.** Run: `python3 -m uv run --locked --no-sync pytest tests/unit/test_engine_limits.py tests/correctness/test_engine_limits.py -q`. Expected: FAIL, no existe `limits_probe`.

- [ ] **Step 3: Implementar `limits_probe.py`**
  - `exact` y `shots`: `engine.run(circuit, EngineOptions(method, precision, shots), seed)`.
  - `native` de Aer statevector y MPS: `save_amplitudes([0])`, con `transpile(optimization_level=0)`. Si `result.success` es falso, `RuntimeError(str(result.status))`.
  - `native` de qsim: `compute_amplitudes(program, [0], qubit_order=qubits)`, con `cpu_threads=os.cpu_count()` y `max_fused_gate_size=2`.
  - `native` de `tn` MPS: `qtn.CircuitMPS(n, max_bond=engine.max_bond, cutoff=engine.cutoff, dtype=...)`, con `apply_gate_raw` sobre `decompose_to_2q(circuit)` y `.amplitude("0" * n)`. `native` de `tn-contract`: `TnEngine.amplitude`.
  - `native` de stabilizer: Aer con `measure_all()` y Stim con `compile_sampler`. La cadena de bits es big-endian, como en el resto de UMBRAL.
  - `validate` compara con `statevector` de referencia: diferencia compleja en amplitudes, diferencia máxima en probabilidades y `chi_square_pvalue` en cuentas, siempre con 1024 muestras.
  - `code_cap` si `n` supera `engine.max_qubits`, o `STIM_EXACT_MAX_QUBITS` en Stim `exact`; cualquier otro `CapacityExceededError` es `estimate`.
  - `child_main` escribe `1000` en `/proc/self/oom_score_adj` y reescribe `result_path` al entrar en cada fase con `{"phase": ...}`. Al final añade `cause`, `detail` (máximo 500 caracteres), `wall_s` (solo la fase `run`), `build_s`, `peak_rss_bytes`, `gates` y `depth`.

- [ ] **Step 4: Comprobar que pasan** con los extras instalados en un entorno aparte: `python3 -m uv sync --locked --extra aer --extra qsim --extra stim --extra tn`. Expected: PASS y ninguna combinación omitida.

- [ ] **Step 5: Commit.** `feat(benchmarking): ejecución y validación de pruebas de límite`

### Task 3: Vigilante

**Files:**
- Create: `src/umbral/benchmarking/limits_watch.py`
- Test: `tests/unit/test_engine_limits.py`

**Interfaces:**
- Consumes: `ProbeResult`; `available_memory_bytes` de `umbral.engines.base`.
- Produces:
  - `WatchLimits(timeout_s: float = 90.0, min_available_bytes: int = 1 << 30, poll_s: float = 0.05)`
  - `run_watched(argv: Sequence[str], n: int, result_path: Path, limits: WatchLimits, *, available: Callable[[], int | None] = available_memory_bytes) -> tuple[ProbeResult, dict[str, JSONValue]]`: resultado y JSON del hijo, vacío si no hay

- [ ] **Step 1: Escribir las pruebas que fallan** (solo Linux; los hijos son `[sys.executable, "-c", ...]`)

```python
def test_watch_kills_on_low_memory(tmp_path):
    # El hijo reserva 200 MiB y duerme; `available` simulado baja de 1 GiB en la tercera consulta.
    assert result.cause == "memory" and result.wall_s < 5

def test_watch_timeout_kills_whole_group(tmp_path):
    # El hijo lanza un nieto `sleep 60`, guarda su PID y duerme; timeout_s=1.
    assert result.cause == "timeout" and not Path(f"/proc/{grandchild_pid}").exists()

def test_watch_reads_result_despite_noisy_stdout(tmp_path):
    assert result.cause == "ok" and result.phase == "run"

def test_child_killed_by_system_is_memory(tmp_path):
    # El hijo hace os.kill(os.getpid(), signal.SIGKILL) sin que el vigilante intervenga.
    assert result.cause == "memory" and "SIGKILL" in result.detail

def test_child_crash_without_result_is_engine_error(tmp_path):
    # El hijo termina con código 3 y escribe "fallo" en stderr.
    assert result.cause == "engine_error" and "fallo" in result.detail
```

- [ ] **Step 2: Comprobar que fallan.** Mismo comando de la Tarea 1. Expected: FAIL, no existe `limits_watch`.

- [ ] **Step 3: Implementar `run_watched`.** `Popen(..., start_new_session=True)`; `stdout` descartado y `stderr` a un archivo temporal, del que se guardan los últimos 500 caracteres. Al cortar, `os.killpg(SIGKILL)` y `wait()`. El pico de memoria es el mayor `VmRSS` observado, o el `peak_rss_bytes` del hijo si es mayor. La fase sale del último JSON escrito.

- [ ] **Step 4: Comprobar que pasan.** Expected: PASS, sin procesos restantes.

- [ ] **Step 5: Commit.** `feat(benchmarking): vigilante de memoria y tiempo por prueba`

### Task 4: CLI y barrido

**Files:**
- Create: `scripts/engine_limits.py`
- Test: `tests/unit/test_engine_limits.py`

**Interfaces:**
- Consumes: Tareas 1 a 3; `capture_environment` de `umbral.core.environment`; `atomic_write_text` de `umbral.benchmarking.noise`.
- Produces:
  - `plan --mode {smoke,campaign}`: imprime la lista JSON de claves. En `smoke`, `["all"]`.
  - `probe --payload JSON --result PATH`: el hijo
  - `sweep --combo KEY --mode MODE --out-dir DIR [--deadline-s 2880]`: escribe `DIR/<key>.jsonl` y `DIR/<key>.json`
  - `<key>.json` con `schema = "umbral.engine-limits.v1"`, `combo`, `mode`, `environment`, `git_sha`, `run_id` y `families: {family: {status, threshold, first_failure, cause, valid, validation_n, validation_metric}}`
  - Cada línea de `<key>.jsonl` lleva `family` y todos los campos de `ProbeResult`, más `build_s`, `gates` y `depth`

- [ ] **Step 1: Escribir las pruebas que fallan**

```python
def test_plan_modes(capsys):
    assert main(["plan", "--mode", "campaign"]) == 0
    assert len(json.loads(capsys.readouterr().out)) == 26

def test_smoke_sweep_reference(tmp_path):
    key = "reference-statevector-complex128-exact"
    assert main(["sweep", "--combo", key, "--mode", "smoke", "--out-dir", str(tmp_path)]) == 0
    data = json.loads((tmp_path / f"{key}.json").read_text())
    assert set(data["families"]) == {"ghz", "qft", "layers8", "layersn"}
    assert all(f["valid"] and f["status"] == "not_measured" for f in data["families"].values())

def test_expired_deadline_keeps_partial_records(tmp_path):
    # campaign con --deadline-s 0: código 0, familias not_measured y .json presente.

def test_invalid_validation_blocks_threshold(tmp_path, monkeypatch):
    # validación simulada como falsa: valid es False, threshold es None y no hay barrido.
```

- [ ] **Step 2: Comprobar que fallan.** Expected: FAIL, no existe `engine_limits`.

- [ ] **Step 3: Implementar la CLI**
  - Orden por familia: validación en un subproceso vigilado y, si es válida, `find_limit`. Cada línea de `.jsonl` se escribe y se vuelca a disco al terminar su prueba.
  - `smoke`: por familia, validación y una prueba con 12 qubits, sin búsqueda; el estado es `not_measured`. `all` recorre las 26 combinaciones y devuelve 1 si alguna validación o prueba falla.
  - Validación en `campaign`: 16 qubits para `exact` y amplitudes, 4 para muestras. En `smoke`: 12 y 4.
  - `Combo` desconocido: código 2 y mensaje con las claves válidas.

- [ ] **Step 4: Comprobar que pasan**, y ejecutar `sweep --combo all --mode smoke` con los extras. Expected: código 0 y 26 archivos `.json`.

- [ ] **Step 5: Commit.** `feat(scripts): CLI de medición de límites por motor`

### Task 5: Agregación e informe

**Files:**
- Create: `src/umbral/benchmarking/limits_report.py`
- Modify: `scripts/engine_limits.py` (subcomando `analyze INPUT_DIR --out-dir DIR`)
- Test: `tests/unit/test_engine_limits.py`

**Interfaces:**
- Consumes: archivos de la Tarea 4; `plot_scaling_svg`, `ChartSeries`, `ChartMeta`, `DataPoint` de `umbral.reporting.plots`.
- Produces:
  - `load_results(input_dir: Path) -> dict[str, dict[str, JSONValue]]`: por clave, en orden alfabético de clave
  - `analyze(results: Mapping[str, Mapping[str, JSONValue]]) -> dict[str, JSONValue]`: `limits`, `missing`, `incompatible` y `proposals`
  - `render_markdown(analysis: Mapping[str, JSONValue]) -> str`
  - `render_curves(input_dir: Path) -> dict[str, str]`: nombre de archivo y SVG, uno de tiempo y otro de memoria por familia y salida

- [ ] **Step 1: Escribir las pruebas que fallan** con resultados sintéticos

```python
def test_missing_job_is_reported_and_exit_code_is_one(tmp_path):
    assert missing_key in analysis["missing"] and exit_code == 1
    assert missing_key in (out / "report.md").read_text()

def test_umbral_limits_are_never_method_limits():
    # exact con cause="code_cap", umbral 24, y native sin límite
    row = next(l for l in render_markdown(analysis).splitlines() if "tn" in l and "GHZ" in l)
    assert "24 (tope de UMBRAL)" in row and "sin límite hasta 4096" in row

def test_mixed_commits_are_incompatible():
    assert analysis["incompatible"]

def test_proposal_uses_worst_family():
    # umbrales 28, 27, 27, 26 para aer-statevector-complex128-exact
    assert proposal["max_qubits"] == 26

def test_invalid_combo_publishes_no_threshold(): ...  # aparece como "inválido" y sin propuesta

def test_output_is_deterministic():
    assert analyze(a_then_b) == analyze(b_then_a)
```

- [ ] **Step 2: Comprobar que fallan.** Expected: FAIL, no existe `limits_report`.

- [ ] **Step 3: Implementar**
  - Tabla: motor y método, circuito, uso actual exacto, uso actual muestreado y límite del método; cada celda con umbral y causa. Textos de causa: `tope de UMBRAL`, `estimación de UMBRAL`, `memoria`, `tiempo`, `error del motor`.
  - Si el primer fallo ocurre en `build`, la celda añade `al construir el circuito`.
  - Propuestas: solo para `exact` y `shots`, con el menor umbral entre las familias válidas y completas. El informe indica que no se aplican automáticamente.
  - Varios `git_sha` o `run_id` distintos se marcan como incompatibles y dan código 1.
  - Incluye modelo de CPU y memoria total de cada job, y los límites conocidos de la spec.
  - Memoria en GiB y tiempo en segundos, ambos con eje logarítmico.

- [ ] **Step 4: Comprobar que pasan.** Expected: PASS.

- [ ] **Step 5: Commit.** `feat(benchmarking): informe de límites por motor`

### Task 6: Workflow y documentación

**Files:**
- Create: `.github/workflows/engine-limits.yml`
- Modify: `docs/architecture/threat-model.md` (fila junto a `runner-noise.yml`), `docs/research/TECHNOLOGY_MATRIX.md` (la nota sobre #13 enlaza a la herramienta, sin cifras nuevas)
- Test: `tests/unit/test_engine_limits.py`

**Interfaces:**
- Consumes: `plan`, `sweep` y `analyze`.
- Produces: artefactos `engine-limits-<key>` y `engine-limits-report-<run_id>`.

- [ ] **Step 1: Escribir la prueba que falla**, sobre el texto del YAML

```python
def test_workflow_is_manual_and_minimal():
    text = WORKFLOW.read_text(encoding="utf-8")
    assert "workflow_dispatch:" in text
    assert not re.search(r"^\s*(schedule|push|pull_request\w*):", text, re.M)
    assert re.search(r"^permissions: \{\}$", text, re.M) and "write" not in text
    uses = re.findall(r"uses: \S+@(\S+)", text)
    assert uses and all(re.fullmatch(r"[0-9a-f]{40}", ref) for ref in uses)
    assert "timeout-minutes: 60" in text and "fail-fast: false" in text
    assert not re.search(r"run:.*\$\{\{", text)
```

- [ ] **Step 2: Comprobar que falla.** Expected: FAIL, el archivo no existe.

- [ ] **Step 3: Escribir el workflow** a partir de `runner-noise.yml`: jobs `prepare`, `measure` (matriz de claves) y `analyze` con `if: ${{ !cancelled() }}`. Entrada única `mode`, `smoke` por defecto. Instalación: `uv sync --locked --no-dev --extra aer --extra qsim --extra stim --extra tn`. Los artefactos se suben con `if: ${{ always() }}`. En `smoke`, `analyze` se omite.

- [ ] **Step 4: Comprobaciones completas**

Run: `ruff check .`, `ruff format --check .`, `pyright`, `python scripts/check_links.py` y la batería completa de pytest, repartida en grupos paralelos. Expected: todo limpio.

- [ ] **Step 5: Comprobación real del vigilante** en el contenedor: `sweep --combo aer-mps-complex128-exact --mode campaign`. Expected: se registra al menos un corte por `memory`, la máquina sigue respondiendo y el `.jsonl` está completo.

- [ ] **Step 6: Commit.** `ci: workflow manual de límites por motor`
