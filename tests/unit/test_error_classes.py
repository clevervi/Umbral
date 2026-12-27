"""Clases de error de la ejecución 7 con su procedencia (#140, P2a/P2b).

Cada cifra sale de un campo de los JSON publicados; las conversiones r → e y el reposo se
comprueban a mano; no hay repartos ni sumas entre clases; ningún módulo de ``umbral`` importa
``error_classes``; las tablas de docs/research/noise-error-classes.md se regeneran; y el
presupuesto P2b reproduce las variantes de #140 como escenarios condicionados."""

from __future__ import annotations

import ast
import copy
import json
import math
from pathlib import Path
from typing import Any

import pytest

from umbral.research import error_classes
from umbral.research.error_classes import (
    NBAR_SYNTHESIS_MIN,
    PREDICTION_FILE,
    RUN_FILE,
    GateOperation,
    IdleIntervals,
    budget_circuit_markdown,
    budget_markdown,
    budget_scenario_summary,
    budget_scenarios,
    channel_error,
    circuit_budget_rows,
    circuit_class_rows,
    circuit_markdown,
    class_markdown,
    count_operations,
    error_class_rows,
    idle_events,
    parse_qasm,
    resolve,
    schedule_operations,
    twirled_idle_error,
    twirled_idle_probabilities,
)

ROOT = Path(__file__).resolve().parents[2]
RESEARCH = ROOT / "docs" / "research"
DOC = RESEARCH / "noise-error-classes.md"


def _load(name: str) -> dict[str, Any]:
    return json.loads((RESEARCH / name).read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def prediction() -> dict[str, Any]:
    return _load(PREDICTION_FILE)


@pytest.fixture(scope="module")
def run() -> dict[str, Any]:
    return _load(RUN_FILE)


def test_channel_error_by_hand() -> None:
    assert channel_error(0.004, 2) == pytest.approx(0.005)  # 5/4·r
    assert channel_error(2e-4, 1) == pytest.approx(3e-4)  # 3/2·r
    assert channel_error(0.0, 2) == 0.0
    with pytest.raises(ValueError, match="qubits"):
        channel_error(0.1, 0)
    with pytest.raises(ValueError, match="r ≤ 1"):
        channel_error(1.5, 1)


def test_twirl_identities() -> None:
    assert twirled_idle_error(0.0, 1e-4, 5e-5) == 0.0
    t, t1 = 3e-6, 1e-4
    # T2 = 2·T1 (sin desfase puro): p_Z no es 0 sino (1 - e^(-t/(2·T1)))²/4, de segundo orden
    # (el amortiguamiento de amplitud también tiene componente Z en la base de Pauli).
    p_xy = -math.expm1(-t / t1) / 4
    p_z = math.expm1(-t / (2 * t1)) ** 2 / 4
    assert twirled_idle_error(t, t1, 2 * t1) == pytest.approx(2 * p_xy + p_z, rel=1e-12)
    assert p_z < t / t1 * p_xy  # p_Z/p_X ≈ t/(4·T1)
    with pytest.raises(ValueError, match="T2 ≤ 2·T1"):
        twirled_idle_error(t, t1, 2.1 * t1)


@pytest.mark.parametrize(("t", "t1", "t2"), [(68e-9, 3.4e-4, 3.2e-4), (2.684e-6, 3.69e-5, 1.79e-5)])
def test_twirl_equals_process_infidelity_of_the_physical_channel(
    t: float, t1: float, t2: float
) -> None:
    """1 - F_proc del amortiguamiento de amplitud (probabilidad g) y desfase con coherencia
    e^(-t/T2): F_proc = (1 + (1 - g) + 2·e^(-t/T2))/4, igual al error del twirl."""
    gamma = -math.expm1(-t / t1)
    coherence = math.exp(-t / t2)
    process_fidelity = (1 + (1 - gamma) + 2 * coherence) / 4
    assert twirled_idle_error(t, t1, t2) == pytest.approx(1 - process_fidelity, rel=1e-12)


def test_every_row_points_to_existing_fields(
    prediction: dict[str, Any], run: dict[str, Any]
) -> None:
    records = {PREDICTION_FILE: prediction, RUN_FILE: run}
    rows = error_class_rows(prediction, run)
    assert {row.error_class for row in rows} == {"dos qubits", "un qubit", "SPAM", "reposo"}
    for row in rows:
        assert row.fields, row.magnitude
        values = [resolve(records[row.file], field) for field in row.fields]
        assert all(v is not None for v in values)
        assert row.source == records[row.file]["calibration"]["source"]
        assert row.last_update == records[row.file]["calibration"]["last_update"]
        if row.evidence == "published":  # el rango es exactamente el de los campos
            assert (row.low, row.high) == (min(values), max(values))


def test_conversions_and_ranges(prediction: dict[str, Any], run: dict[str, Any]) -> None:
    rows = error_class_rows(prediction, run)
    by = {(r.error_class, r.magnitude[:9], r.file): r for r in rows}
    r_run = by["dos qubits", "r: infide", RUN_FILE]
    e_run = by["dos qubits", "e = 5/4·r", RUN_FILE]
    assert e_run.low == pytest.approx(1.25 * r_run.low)  # type: ignore[operator]
    assert e_run.high == pytest.approx(1.25 * r_run.high)  # type: ignore[operator]
    assert e_run.evidence == "estimated"
    assert r_run.evidence == "published"
    # Las aristas usadas: 39-53, 52-53, 53-54 y 54-55, en las dos direcciones.
    assert len(r_run.fields) == 8
    reposo = [r for r in rows if r.error_class == "reposo"]
    assert len(reposo) == 2
    assert all("T2* no publicado" in r.note for r in reposo)


def test_missing_values_are_not_available_never_zero(
    prediction: dict[str, Any], run: dict[str, Any]
) -> None:
    pred = copy.deepcopy(prediction)
    for entry in pred["calibration"]["qubits"].values():
        entry.pop("prob_meas0_prep1", None)
    for gate in pred["calibration"]["gates"]:
        if gate["gate"] == "sx":
            gate["error"] = None
    rows = error_class_rows(pred, run)
    (p01,) = [r for r in rows if r.magnitude.startswith("P(0|1)")]
    assert (p01.low, p01.high, p01.fields) == (None, None, ())
    sx = [r for r in rows if "`sx`" in r.magnitude]
    assert all(r.low is None and r.high is None for r in sx)
    assert "no disponible" in class_markdown(rows)
    circuits = circuit_class_rows(pred, run)
    assert all(c.lambda_single is None and c.p_single is None for c in circuits)
    assert "no disponible" in circuit_markdown(circuits)


def test_operation_counts_match_the_record(run: dict[str, Any]) -> None:
    assert len(run["circuits"]) == 24
    for circuit in run["circuits"]:
        totals: dict[str, int] = {}
        for (name, _), n in count_operations(circuit["transpiled_qasm3"]).items():
            totals[name] = totals.get(name, 0) + n
        assert totals == circuit["ops"], circuit["name"]


def test_lambda_bounds_probability(prediction: dict[str, Any], run: dict[str, Any]) -> None:
    rows = circuit_class_rows(prediction, run)
    assert len(rows) == 24
    for row in rows:
        for lam, p in (
            (row.lambda_cz, row.p_cz),
            (row.lambda_single, row.p_single),
            (row.lambda_spam, row.p_spam),
        ):
            assert lam is not None
            assert p is not None
            assert 0 < p <= lam
        circuit = next(c for c in run["circuits"] if c["name"] == row.circuit)
        assert row.observed_loss == pytest.approx(1 - circuit["validation"]["metrics"]["retention"])
        assert row.cz == circuit["ops"]["cz"]


def test_single_operation_lambda_equals_probability(
    prediction: dict[str, Any], run: dict[str, Any]
) -> None:
    one = copy.deepcopy(run)
    one["circuits"] = [copy.deepcopy(run["circuits"][0])]
    one["circuits"][0]["transpiled_qasm3"] = (
        'OPENQASM 3.0;\ninclude "stdgates.inc";\nbit[1] c;\ncz $54, $55;\n'
    )
    (row,) = circuit_class_rows(prediction, one)
    expected = channel_error(run["calibration"]["two_qubit_gate_errors"]["cz_54_55"], 2)
    assert row.lambda_cz == pytest.approx(expected)
    assert row.p_cz == pytest.approx(expected)
    assert (row.lambda_single, row.lambda_spam) == (0.0, 0.0)


def test_no_shares_no_sums_across_classes(prediction: dict[str, Any], run: dict[str, Any]) -> None:
    header = circuit_markdown(circuit_class_rows(prediction, run)).splitlines()[0]
    for forbidden in ("%", "total", "Total", "reparto", "λ /", "/ λ"):
        assert forbidden not in header
    fields = set(error_classes.CircuitClassRow.__dataclass_fields__)
    assert not {f for f in fields if "total" in f or "share" in f or "ratio" in f}


def test_no_umbral_module_imports_error_classes() -> None:
    for path in (ROOT / "src" / "umbral").rglob("*.py"):
        if path.name == "error_classes.py":
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom):
                names = [node.module or ""] + [a.name for a in node.names]
            elif isinstance(node, ast.Import):
                names = [a.name for a in node.names]
            else:
                continue
            assert not any("error_classes" in n for n in names), path


def test_schedule_operations_hand_case() -> None:
    durations = {("sx", (0,)): 36e-9, ("sx", (1,)): 36e-9, ("cz", (0, 1)): 68e-9}
    operations = (
        GateOperation("sx", (0,)),
        GateOperation("cz", (0, 1)),
        GateOperation("sx", (1,)),
    )
    intervals, total = schedule_operations(operations, lambda name, qubits: durations[name, qubits])
    assert total == pytest.approx(140e-9)
    assert intervals[0].initial == 0.0
    assert intervals[0].gaps == ()
    assert intervals[0].tail == pytest.approx(36e-9)
    assert intervals[1].initial == pytest.approx(36e-9)
    assert intervals[1].gaps == ()
    assert intervals[1].tail == 0.0
    with pytest.raises(ValueError, match="duración no válida"):
        schedule_operations(operations, lambda *_: -1.0)


def test_initial_wait_is_zero_as_state_but_an_event_as_gap() -> None:
    lifetimes = {0: (1e-4, 5e-5)}
    only_initial = {0: IdleIntervals(initial=3e-6, gaps=(), tail=0.0)}
    gap_instead = {0: IdleIntervals(initial=0.0, gaps=(3e-6,), tail=0.0)}
    expected = twirled_idle_error(3e-6, 1e-4, 5e-5)
    assert expected > 0
    assert idle_events(only_initial, lifetimes, initial="fisico") == [0.0]
    assert idle_events(only_initial, lifetimes, initial="twirl") == [expected, 0.0]
    assert idle_events(gap_instead, lifetimes, initial="fisico") == [expected, 0.0]
    # La cola C solo conserva p_X + p_Y: una Z antes de medir en Z no cambia el resultado.
    tail = {0: IdleIntervals(initial=0.0, gaps=(), tail=3e-6)}
    p_x, p_y, _ = twirled_idle_probabilities(3e-6, 1e-4, 5e-5)
    assert idle_events(tail, lifetimes, idle_mode="C") == [pytest.approx(p_x + p_y)]
    assert idle_events(tail, lifetimes, idle_mode="A") == [pytest.approx(expected)]
    with pytest.raises(ValueError, match="idle_mode"):
        idle_events(tail, lifetimes, idle_mode="B")  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="initial"):
        idle_events(tail, lifetimes, initial="otro")  # type: ignore[arg-type]


def test_initial_scenarios_differ_only_in_the_seven_initial_intervals(
    prediction: dict[str, Any], run: dict[str, Any]
) -> None:
    physical = circuit_budget_rows(prediction, run, initial="fisico")
    twirled = circuit_budget_rows(prediction, run, initial="twirl")
    assert len(physical) == len(twirled) == 24
    changed = []
    for left, right in zip(physical, twirled, strict=True):
        assert left.circuit == right.circuit
        assert (left.cz, left.single_qubit, left.measurements) == (
            right.cz,
            right.single_qubit,
            right.measurements,
        )
        for field in (
            "lambda_cz",
            "p_cz",
            "lambda_single",
            "p_single",
            "lambda_readout",
            "p_readout",
            "observed_loss",
        ):
            assert getattr(left, field) == getattr(right, field)
        if left.lambda_idle != right.lambda_idle:
            assert left.lambda_idle is not None
            assert right.lambda_idle is not None
            changed.append((left.circuit, right.lambda_idle - left.lambda_idle))
    assert [name for name, _ in changed] == [
        "qft_n2_x0",
        "qft_n2_x1",
        "qft_n2_x2",
        "qft_n3_x2",
        "qft_n4_x0",
        "qft_n4_x10",
    ]
    expected = {
        ("qft_n2_x0", 53): 0.0793983507977723,
        ("qft_n2_x1", 55): 0.043491989772062575,
        ("qft_n2_x2", 53): 0.0793983507977723,
        ("qft_n3_x2", 52): 0.026859994113610747,
        ("qft_n3_x2", 55): 0.043491989772062575,
        ("qft_n4_x0", 52): 0.23246717947462991,
        ("qft_n4_x10", 53): 0.008217525593231224,
    }
    gates = error_classes._gate_calibration(prediction)
    duration = error_classes._duration_callback(gates)
    lifetimes = {
        int(q): (float(v["t1_s"]), float(v["t2_s"]))
        for q, v in run["calibration"]["qubits"].items()
    }
    found: dict[tuple[str, int], float] = {}
    for circuit in run["circuits"]:
        operations, _ = parse_qasm(circuit["transpiled_qasm3"])
        intervals, _ = schedule_operations(operations, duration)
        for qubit, interval in intervals.items():
            if interval.initial > 0:
                t1, t2 = lifetimes[qubit]
                found[circuit["name"], qubit] = 100 * twirled_idle_error(interval.initial, t1, t2)
    assert found == pytest.approx(expected, rel=1e-12)
    assert len(found) == 7
    delta = sum(expected.values()) / 100
    assert delta == pytest.approx(0.0051332538032114235, rel=1e-12)
    base = budget_scenario_summary(prediction, run, initial="fisico")
    with_twirl = budget_scenario_summary(prediction, run, initial="twirl")
    assert base.lambda_total is not None
    assert with_twirl.lambda_total is not None
    assert with_twirl.lambda_total - base.lambda_total == pytest.approx(delta, rel=1e-12)
    assert base.median_loss_over_p_any == with_twirl.median_loss_over_p_any
    assert base.median_loss_over_lambda == with_twirl.median_loss_over_lambda
    table = budget_markdown(budget_scenarios(prediction, run))
    assert "escenario 2" in table
    assert "escenario 1" in table


def test_budget_scenarios_reference_values(prediction: dict[str, Any], run: dict[str, Any]) -> None:
    assert NBAR_SYNTHESIS_MIN == 0.833
    assert abs(NBAR_SYNTHESIS_MIN - 20 / 24) <= 4e-4
    summaries = budget_scenarios(prediction, run)
    assert len(summaries) == 8
    expected = [
        ("capa", "A", "fisico", 4.146587930719871, 0.7329482016262994, 0.6666177845798092),
        ("capa", "A", "twirl", 4.151721184523083, 0.7329482016262994, 0.6666177845798092),
        ("capa", "C", "fisico", 3.816285985893414, 0.7894940591698002, 0.7233996325974974),
        ("capa", "C", "twirl", 3.821419239696626, 0.7894940591698002, 0.7233996325974974),
        ("desnuda", "A", "fisico", 3.72859697044076, 0.8256734502473964, 0.7604033802684775),
        ("desnuda", "A", "twirl", 3.733730224243972, 0.8256734502473964, 0.7604033802684775),
        ("desnuda", "C", "fisico", 3.398295025614303, 0.9004120059260698, 0.8354497941598382),
        ("desnuda", "C", "twirl", 3.4034282794175144, 0.9004120059260698, 0.8354497941598382),
    ]
    for summary, (cz_mode, idle_mode, initial, lam, ratio_p, ratio_l) in zip(
        summaries, expected, strict=True
    ):
        assert (summary.cz_mode, summary.idle_mode, summary.initial) == (
            cz_mode,
            idle_mode,
            initial,
        )
        assert summary.circuits == 24
        assert summary.nbar == (0.0 if cz_mode == "capa" else NBAR_SYNTHESIS_MIN)
        assert summary.lambda_total == pytest.approx(lam, rel=1e-12)
        assert summary.median_loss_over_p_any == pytest.approx(ratio_p, rel=1e-12)
        assert summary.median_loss_over_lambda == pytest.approx(ratio_l, rel=1e-12)
        assert summary.min_loss_over_p_any is not None
        assert summary.max_loss_over_p_any is not None
        assert summary.min_loss_over_p_any < summary.max_loss_over_p_any
        parts = (
            summary.lambda_cz,
            summary.lambda_single,
            summary.lambda_readout,
            summary.lambda_idle,
        )
        assert summary.lambda_total is not None
        assert all(part is not None for part in parts)
        shares = [100 * float(part) / summary.lambda_total for part in parts if part is not None]
        assert max(shares) <= 44.0
        assert min(shares) >= 12.0
    # Referencias exactas de la primera fila (capa, A, escenario 2).
    first = summaries[0]
    assert first.lambda_cz == pytest.approx(1.2127988791738797)
    assert first.lambda_single == pytest.approx(0.5019291511503021)
    assert first.lambda_readout == pytest.approx(0.807373046875)
    assert first.lambda_idle == pytest.approx(1.6244868535206893)
    assert first.median_loss_over_p_any == pytest.approx(0.7329482016262994)
    assert first.min_loss_over_p_any == pytest.approx(0.20496118313032588)
    assert first.max_loss_over_p_any == pytest.approx(1.4307274667986776)
    # La desnuda con n̄ = 2 anula las aristas 52-53 y 53-54, y no es fiable.
    n2 = budget_scenario_summary(prediction, run, cz_mode="desnuda", nbar=2.0)
    assert n2.lambda_cz is not None
    assert n2.nbar == 2.0


def test_budget_circuit_rows_match_the_record(
    prediction: dict[str, Any], run: dict[str, Any]
) -> None:
    rows = circuit_budget_rows(prediction, run)
    assert len(rows) == 24
    for row, circuit in zip(rows, run["circuits"], strict=True):
        assert row.circuit == circuit["name"]
        ops = circuit["ops"]
        assert row.cz == ops["cz"]
        assert row.single_qubit == ops.get("sx", 0) + ops.get("x", 0)
        assert row.measurements == ops["measure"]
        assert row.observed_loss == pytest.approx(1 - circuit["validation"]["metrics"]["retention"])
        for lam, prob in (
            (row.lambda_cz, row.p_cz),
            (row.lambda_single, row.p_single),
            (row.lambda_readout, row.p_readout),
            (row.lambda_idle, row.p_idle),
        ):
            assert lam is not None
            assert prob is not None
            assert 0 <= prob <= lam
        # Las tres fuentes con varias operaciones no triviales tienen P≥1 < λ.
        assert row.p_cz is not None
        assert row.lambda_cz is not None
        assert row.p_cz < row.lambda_cz
    header = budget_circuit_markdown(rows).splitlines()[0]
    for forbidden in ("total", "Total", "reparto", "%", "/ λ"):
        assert forbidden not in header
    fields = set(error_classes.CircuitBudgetRow.__dataclass_fields__)
    assert not {f for f in fields if "total" in f or "share" in f or "ratio" in f}
    assert "no disponible" not in budget_circuit_markdown(rows)


def test_budget_hand_calculated_case(prediction: dict[str, Any], run: dict[str, Any]) -> None:
    one = copy.deepcopy(run)
    circuit = copy.deepcopy(run["circuits"][0])
    circuit["name"] = "hand_case"
    circuit["transpiled_qasm3"] = (
        'OPENQASM 3.0;\ninclude "stdgates.inc";\nbit[1] c;\n'
        "sx $54;\ncz $54, $55;\nsx $55;\nc[0] = measure $55;\n"
    )
    circuit["reference"]["probabilities"] = {"0": 1.0}
    circuit["validation"] = {"metrics": {"retention": 0.9}}
    one["circuits"] = [circuit]
    (row,) = circuit_budget_rows(prediction, one)
    gates = prediction["calibration"]["gates"]
    r_sx = {
        int(g["qubits"][0]): float(g["error"])
        for g in gates
        if g["gate"] == "sx" and len(g["qubits"]) == 1
    }
    r_cz = float(run["calibration"]["two_qubit_gate_errors"]["cz_54_55"])
    t1_54 = float(run["calibration"]["qubits"]["54"]["t1_s"])
    t2_54 = float(run["calibration"]["qubits"]["54"]["t2_s"])
    t1_55 = float(run["calibration"]["qubits"]["55"]["t1_s"])
    t2_55 = float(run["calibration"]["qubits"]["55"]["t2_s"])
    measure_55 = float(prediction["calibration"]["qubits"]["55"]["prob_meas1_prep0"])
    e_single = 1.5 * (r_sx[54] + r_sx[55])
    e_cz = 1.25 * r_cz
    e_tail_54 = -math.expm1(-36e-9 / t1_54) / 4 - math.expm1(-36e-9 / t2_54) / 2
    e_initial_55 = -math.expm1(-36e-9 / t1_55) / 4 - math.expm1(-36e-9 / t2_55) / 2
    assert (row.cz, row.single_qubit, row.measurements) == (1, 2, 1)
    assert row.lambda_cz == pytest.approx(e_cz)
    assert row.p_cz == pytest.approx(e_cz)
    assert row.lambda_single == pytest.approx(e_single)
    assert row.p_single == pytest.approx(1 - (1 - 1.5 * r_sx[54]) * (1 - 1.5 * r_sx[55]))
    assert row.lambda_readout == pytest.approx(measure_55)
    assert row.p_readout == pytest.approx(measure_55)
    assert row.lambda_idle == pytest.approx(e_tail_54)
    assert row.p_idle == pytest.approx(e_tail_54)
    assert row.observed_loss == pytest.approx(0.1)
    # Escenario 1 añade la espera inicial de q55 (36 ns) como evento twirled.
    (twirled,) = circuit_budget_rows(prediction, one, initial="twirl")
    assert twirled.lambda_idle == pytest.approx(e_tail_54 + e_initial_55)


def test_budget_bare_cz_hits_zero_and_never_goes_negative(
    prediction: dict[str, Any], run: dict[str, Any]
) -> None:
    one = copy.deepcopy(run)
    circuit = copy.deepcopy(run["circuits"][0])
    circuit["name"] = "edges"
    circuit["transpiled_qasm3"] = (
        'OPENQASM 3.0;\ninclude "stdgates.inc";\nbit[1] c;\n'
        "cz $52, $53;\ncz $53, $54;\ncz $54, $55;\nc[0] = measure $54;\n"
    )
    circuit["reference"]["probabilities"] = {"0": 1.0}
    circuit["validation"] = {"metrics": {"retention": 1.0}}
    one["circuits"] = [circuit]
    (capped,) = circuit_budget_rows(prediction, one, cz_mode="desnuda", nbar=2.0)
    errors = run["calibration"]["two_qubit_gate_errors"]
    r_sx = {
        int(g["qubits"][0]): float(g["error"])
        for g in prediction["calibration"]["gates"]
        if g["gate"] == "sx" and len(g["qubits"]) == 1
    }
    expected = {
        edge: max(
            1.25 * errors[edge] - 2.0 * 1.5 * (r_sx[a] + r_sx[b]),
            0.0,
        )
        for edge, a, b in (("cz_52_53", 52, 53), ("cz_53_54", 53, 54), ("cz_54_55", 54, 55))
    }
    assert expected["cz_52_53"] == 0.0
    assert expected["cz_53_54"] == 0.0
    assert expected["cz_54_55"] == pytest.approx(0.00024405338086147706)
    assert capped.lambda_cz is not None
    assert capped.lambda_cz == pytest.approx(sum(expected.values()))
    (normal,) = circuit_budget_rows(prediction, one, cz_mode="desnuda")
    assert normal.lambda_cz is not None
    assert normal.lambda_cz > capped.lambda_cz
    (layered,) = circuit_budget_rows(prediction, one, cz_mode="capa")
    assert layered.lambda_cz is not None
    assert layered.lambda_cz > normal.lambda_cz


def test_budget_missing_values_are_not_available_never_zero(
    prediction: dict[str, Any], run: dict[str, Any]
) -> None:
    pred = copy.deepcopy(prediction)
    rec = copy.deepcopy(run)
    rec["calibration"]["two_qubit_gate_errors"].pop("cz_54_55")
    rec["calibration"]["qubits"]["53"].pop("t1_s")
    for entry in pred["calibration"]["qubits"].values():
        entry.pop("prob_meas0_prep1", None)
        entry.pop("prob_meas1_prep0", None)
    rows = circuit_budget_rows(pred, rec)
    by_name = {row.circuit: row for row in rows}
    assert by_name["qft_n2_x0"].lambda_cz is None
    assert by_name["qft_n2_x0"].p_cz is None
    # qft_n2_x0 usa q53; sin T1 no se programa el reposo.
    assert by_name["qft_n2_x0"].lambda_idle is None
    assert by_name["qft_n2_x0"].p_idle is None
    # qft_n2_x0 tiene resultado único "00" y necesita P(1|0)/P(0|1) de la predicción.
    assert by_name["qft_n2_x0"].lambda_readout is None
    assert by_name["qft_n2_x0"].p_readout is None
    text = budget_circuit_markdown(rows)
    assert "no disponible" in text
    summary = budget_scenario_summary(pred, rec)
    assert summary.lambda_cz is None
    assert summary.lambda_idle is None
    assert summary.lambda_readout is None
    assert summary.lambda_total is None
    assert summary.median_loss_over_p_any is None
    # Falta la duración de una puerta: el circuito queda sin reposo, no con cero.
    pred2 = copy.deepcopy(prediction)
    for gate in pred2["calibration"]["gates"]:
        if gate["gate"] == "sx" and gate["qubits"] == [54]:
            gate["length_s"] = None
    rows2 = circuit_budget_rows(pred2, run)
    assert any(row.lambda_idle is None for row in rows2)
    assert "no disponible" in budget_circuit_markdown(rows2)


def test_tables_in_the_docs_are_reproducible(
    prediction: dict[str, Any], run: dict[str, Any]
) -> None:
    text = DOC.read_text(encoding="utf-8")
    assert class_markdown(error_class_rows(prediction, run)) in text
    assert circuit_markdown(circuit_class_rows(prediction, run)) in text
    assert budget_markdown(budget_scenarios(prediction, run)) in text
    assert budget_circuit_markdown(circuit_budget_rows(prediction, run)) in text


def test_published_records_are_untouched(run: dict[str, Any]) -> None:
    """La página lee los registros; el de la ejecución conserva su calibración anterior."""
    assert "format" not in run["calibration"]
    assert run["run_id"] == "01a263c6-5dd3-7470-b48e-7f4a01393b9a"
