"""Clases de error de la ejecución 7 con su procedencia (#140, P2a).

Cada cifra sale de un campo de los JSON publicados; las conversiones r → e y el reposo se
comprueban a mano; no hay repartos ni sumas entre clases; ningún módulo de ``umbral`` importa
``error_classes``; y las tablas de docs/research/noise-error-classes.md se regeneran."""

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
    PREDICTION_FILE,
    RUN_FILE,
    channel_error,
    circuit_class_rows,
    circuit_markdown,
    class_markdown,
    count_operations,
    error_class_rows,
    resolve,
    twirled_idle_error,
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


def test_tables_in_the_docs_are_reproducible(
    prediction: dict[str, Any], run: dict[str, Any]
) -> None:
    text = DOC.read_text(encoding="utf-8")
    assert class_markdown(error_class_rows(prediction, run)) in text
    assert circuit_markdown(circuit_class_rows(prediction, run)) in text


def test_published_records_are_untouched(run: dict[str, Any]) -> None:
    """La página lee los registros; el de la ejecución conserva su calibración anterior."""
    assert "format" not in run["calibration"]
    assert run["run_id"] == "01a263c6-5dd3-7470-b48e-7f4a01393b9a"
