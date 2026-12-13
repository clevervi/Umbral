"""Selección determinista de backend y layout por calibración (#99).

Prueba sin red ni Qiskit: fórmula de producto de fidelidades (T1, T2, lectura y puertas de dos
qubits), determinismo independiente de la cola y del orden de backends, descarte de calibraciones
incompletas sin inventar error 0, contrato de ``layout_selection`` en ``hardware_run.v2`` y
``noise_prediction.v1``, e informes Markdown.
"""

from __future__ import annotations

import copy
import itertools
import math
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from umbral.core.hardware import CompiledCircuit, ProviderError
from umbral.core.hardware_record import (
    HardwareRunValidationError,
    load_hardware_run_schema,
    validate_hardware_run_dict,
)
from umbral.core.prediction_record import (
    NoisePredictionValidationError,
    load_noise_prediction_schema,
    validate_noise_prediction_dict,
)
from umbral.engines.ir import CircuitBuilder
from umbral.hardware.calibration import noise_calibration
from umbral.hardware.experiments import EXPERIMENTS, get_experiment
from umbral.hardware.ibm import ADAPTER_VERSION, OPTIMIZATION_LEVEL, IBMQuantumProvider
from umbral.hardware.lifecycle import Session, submit
from umbral.hardware.prediction_report import render_prediction_report, render_prediction_summary
from umbral.hardware.report import render_report, render_summary
from umbral.hardware.selection import (
    SELECTION_METHOD,
    candidate_layouts,
    score_compiled_circuit,
    select_backend_and_layout,
)
from umbral.research.entanglement import ghz_circuit

type RecordFactory = Callable[..., dict[str, Any]]


def _set_qubit_param(props: dict[str, Any], qubit: int, name: str, value: float) -> None:
    for param in props["qubits"][qubit]:
        if param["name"] == name:
            param["value"] = value


def _set_gate_error(
    props: dict[str, Any], gate_name: str, qubits: list[int], value: float | None
) -> None:
    for gate in props["gates"]:
        if gate["gate"] == gate_name and gate["qubits"] == qubits:
            if value is None:
                gate["parameters"] = [p for p in gate["parameters"] if p["name"] != "gate_error"]
            else:
                for param in gate["parameters"]:
                    if param["name"] == "gate_error":
                        param["value"] = value


def _uniform_props(
    fake_props: Callable[[int], dict[str, Any]],
    num_qubits: int,
    *,
    t1_us: float = 150.0,
    t2_us: float = 120.0,
    readout: float = 0.015,
    cz_error: float = 0.003,
    cx_error: float = 0.003,
) -> dict[str, Any]:
    data = fake_props(num_qubits)
    for q in range(num_qubits):
        _set_qubit_param(data, q, "T1", t1_us)
        _set_qubit_param(data, q, "T2", t2_us)
        _set_qubit_param(data, q, "readout_error", readout)
        _set_qubit_param(data, q, "prob_meas1_prep0", readout)
        _set_qubit_param(data, q, "prob_meas0_prep1", readout)
    for a in range(num_qubits - 1):
        for pair in ([a, a + 1], [a + 1, a]):
            _set_gate_error(data, "cz", pair, cz_error)
            _set_gate_error(data, "cx", pair, cx_error)
    return data


def _provider(env: dict[str, str], sdk: Any) -> IBMQuantumProvider:
    provider = IBMQuantumProvider(environ=env, sdk=sdk, clock=lambda: "2026-12-10T12:00:02Z")
    provider.verify_account()
    return provider


def _session(env: dict[str, str], sdk: Any) -> Session:
    provider = IBMQuantumProvider(environ=env, sdk=sdk, clock=lambda: "2026-12-10T12:00:02Z")
    return Session(
        provider=provider,
        adapter_version=ADAPTER_VERSION,
        execution_options=provider.execution_options(),
        commit="abc1234",
        clock=lambda: "2026-12-10T12:00:03Z",
    )


# --- Selección determinista por calibración -----------------------------------------------------


def test_selection_prefers_better_calibration_over_shorter_queue(
    ibm_env: dict[str, str],
    fake_sdk: Any,
    fakes: Any,
    fake_props: Callable[[int], dict[str, Any]],
) -> None:
    good = _uniform_props(fake_props, 8, t1_us=220.0, t2_us=180.0, readout=0.008, cx_error=0.002)
    noisy = _uniform_props(fake_props, 8, t1_us=80.0, t2_us=40.0, readout=0.04, cx_error=0.015)
    fake_sdk.service_obj.backend_list = [
        fakes.FakeBackend("ibm_short_queue", num_qubits=8, pending=0, properties_data=noisy),
        fakes.FakeBackend("ibm_long_queue", num_qubits=8, pending=80, properties_data=good),
    ]
    provider = _provider(ibm_env, fake_sdk)
    backends = provider.list_backends(min_qubits=2)
    assert [b.name for b in backends] == ["ibm_short_queue", "ibm_long_queue"]

    circuits = EXPERIMENTS["ghz_sizes"].circuits()
    first = select_backend_and_layout(provider, backends, circuits)
    second = select_backend_and_layout(provider, tuple(reversed(backends)), circuits)

    assert first.to_dict() == second.to_dict()
    assert first.backend.name == "ibm_long_queue"
    assert first.optimization_level == OPTIMIZATION_LEVEL == 3
    assert first.chosen.score is not None
    assert 0.0 < first.chosen.score < 1.0
    assert any(c.backend == "ibm_short_queue" for c in first.discarded)
    assert all(c.score is None or c.score <= first.chosen.score + 1e-12 for c in first.discarded)
    assert fake_sdk.samplers == []  # cero coste de QPU


def test_selection_avoids_low_t2_qubit_like_run_1(
    ibm_env: dict[str, str],
    fake_sdk: Any,
    fakes: Any,
    fake_props: Callable[[int], dict[str, Any]],
) -> None:
    """Escenario de la ejecución 1 (#88/#99): [0, 1] con T2 = 30,6 µs frente a 169 µs en [2, 3]."""
    props = _uniform_props(fake_props, 6, t1_us=200.0, t2_us=169.0, readout=0.01, cx_error=0.003)
    _set_qubit_param(props, 0, "T2", 30.6)
    _set_qubit_param(props, 1, "T2", 30.6)
    fake_sdk.service_obj.backend_list = [
        fakes.FakeBackend("ibm_heron", num_qubits=6, pending=0, properties_data=props)
    ]
    provider = _provider(ibm_env, fake_sdk)
    backends = provider.list_backends(min_qubits=2)

    outcome = select_backend_and_layout(provider, backends, [ghz_circuit(2)])
    assert outcome.chosen.layout is not None
    assert 0 not in outcome.chosen.layout
    assert 1 not in outcome.chosen.layout
    assert outcome.chosen.factors is not None
    assert outcome.chosen.factors.coherence > 0.999


@pytest.mark.parametrize(
    ("metric", "apply_noise"),
    [
        ("readout", lambda p: _set_qubit_param(p, 0, "readout_error", 0.09)),
        (
            "cx",
            lambda p: (
                _set_gate_error(p, "cx", [0, 1], 0.05),
                _set_gate_error(p, "cx", [1, 0], 0.05),
            ),
        ),
        ("t1", lambda p: _set_qubit_param(p, 0, "T1", 10.0)),
        ("t2", lambda p: _set_qubit_param(p, 0, "T2", 8.0)),
    ],
)
def test_each_calibration_metric_flips_the_winner(
    ibm_env: dict[str, str],
    fake_sdk: Any,
    fakes: Any,
    metric: str,
    apply_noise: Callable[[dict[str, Any]], Any],
) -> None:
    """Empeorar T1, T2, lectura o error de 2 qubits en un backend hace ganar al otro."""
    props_a = _uniform_props(fakes.fake_properties, 2)
    props_b = _uniform_props(fakes.fake_properties, 2)
    apply_noise(props_a)
    fake_sdk.service_obj.backend_list = [
        fakes.FakeBackend("ibm_a", num_qubits=2, pending=0, properties_data=props_a),
        fakes.FakeBackend("ibm_b", num_qubits=2, pending=10, properties_data=props_b),
    ]
    provider = _provider(ibm_env, fake_sdk)
    outcome = select_backend_and_layout(
        provider, provider.list_backends(min_qubits=2), [ghz_circuit(2)]
    )
    assert outcome.backend.name == "ibm_b", metric
    discarded_a = [d for d in outcome.discarded if d.backend == "ibm_a" and d.score is not None]
    assert discarded_a
    assert discarded_a[0].score is not None
    assert outcome.chosen.score is not None
    assert discarded_a[0].score < outcome.chosen.score


def test_missing_calibration_is_discarded_never_treated_as_zero_error(
    ibm_env: dict[str, str],
    fake_sdk: Any,
    fakes: Any,
    fake_props: Callable[[int], dict[str, Any]],
) -> None:
    incomplete = _uniform_props(fake_props, 2)
    _set_gate_error(incomplete, "cx", [0, 1], None)
    _set_gate_error(incomplete, "cx", [1, 0], None)
    complete = _uniform_props(fake_props, 2, cx_error=0.02)
    fake_sdk.service_obj.backend_list = [
        fakes.FakeBackend("ibm_missing", num_qubits=2, pending=0, properties_data=incomplete),
        fakes.FakeBackend("ibm_none", num_qubits=2, pending=0, props="none"),
        fakes.FakeBackend("ibm_valid", num_qubits=2, pending=5, properties_data=complete),
    ]
    provider = _provider(ibm_env, fake_sdk)
    outcome = select_backend_and_layout(
        provider, provider.list_backends(min_qubits=2), [ghz_circuit(2)]
    )
    assert outcome.backend.name == "ibm_valid"
    by_backend = {d.backend: d for d in outcome.discarded}
    assert by_backend["ibm_none"].score is None
    assert "no publica calibración" in (by_backend["ibm_none"].reason or "")
    assert by_backend["ibm_missing"].score is None
    assert "calibración incompleta" in (by_backend["ibm_missing"].reason or "")


def test_all_backends_without_calibration_fails_closed(
    ibm_env: dict[str, str], fake_sdk: Any, fakes: Any
) -> None:
    fake_sdk.service_obj.backend_list = [
        fakes.FakeBackend("ibm_a", num_qubits=5, props="none"),
        fakes.FakeBackend("ibm_b", num_qubits=5, props="error"),
    ]
    provider = _provider(ibm_env, fake_sdk)
    with pytest.raises(ProviderError, match="no publica calibración"):
        select_backend_and_layout(provider, provider.list_backends(min_qubits=2), [ghz_circuit(2)])


def test_candidate_layouts_are_disjoint_and_connected(
    fake_props: Callable[[int], dict[str, Any]],
) -> None:
    cal = noise_calibration(fake_props(20), range(20), source="s")
    layouts = candidate_layouts(ghz_circuit(3), cal, limit=4)
    assert len(layouts) == 4
    # En una cadena de 20 qubits caben 4 regiones de 3 qubits totalmente disjuntas.
    union = [q for layout in layouts for q in layout]
    assert len(union) == len(set(union)) == 12
    for layout in layouts:
        assert all(abs(a - b) == 1 for a, b in itertools.pairwise(layout))


# --- Contrato JSON Schema, invariantes e informes -----------------------------------------------


def _sample_selection(
    backend: str = "ibm_fake_heron",
    layout: list[int] | None = None,
    *,
    reference: str = "ghz2",
) -> dict[str, Any]:
    chosen_layout = [5, 6] if layout is None else layout
    factors = {"two_qubit": 0.996, "single_qubit": 0.9997, "readout": 0.9604, "coherence": 0.999}
    score = 0.996 * 0.9997 * 0.9604 * 0.999
    alt_factors = {"two_qubit": 0.98, "single_qubit": 0.999, "readout": 0.94, "coherence": 0.995}
    alt_score = 0.98 * 0.999 * 0.94 * 0.995
    return {
        "method": SELECTION_METHOD,
        "optimization_level": 3,
        "reference_circuit": reference,
        "chosen": {
            "backend": backend,
            "layout": chosen_layout,
            "final_layout": chosen_layout,
            "score": score,
            "depth": 4,
            "two_qubit_gates": 1,
            "factors": factors,
            "calibration_last_update": "2026-12-10T11:00:00Z",
        },
        "discarded": [
            {
                "backend": "ibm_other",
                "layout": [0, 1],
                "final_layout": [0, 1],
                "score": alt_score,
                "depth": 4,
                "two_qubit_gates": 1,
                "factors": alt_factors,
                "calibration_last_update": "2026-12-10T11:00:00Z",
                "reason": "menor puntuación",
            },
            {
                "backend": "ibm_offline_props",
                "layout": None,
                "final_layout": None,
                "score": None,
                "depth": None,
                "two_qubit_gates": None,
                "factors": None,
                "calibration_last_update": None,
                "reason": "no publica calibración",
            },
        ],
    }


def test_layout_selection_schema_is_identical_in_run_and_prediction() -> None:
    run_defs = load_hardware_run_schema()["$defs"]
    pred_defs = load_noise_prediction_schema()["$defs"]
    for key in ("layoutSelection", "selectedCandidate", "discardedCandidate", "selectionFactors"):
        assert run_defs[key] == pred_defs[key], key


def test_layout_selection_is_optional_and_validates_in_hardware_run(
    make_record: RecordFactory,
) -> None:
    validate_hardware_run_dict(make_record())
    validate_hardware_run_dict(make_record(layout_selection=None))
    validate_hardware_run_dict(make_record(layout_selection=_sample_selection()))


@pytest.mark.parametrize(
    ("mutate", "message"),
    [
        (lambda s: s["chosen"].update(backend="ibm_otro"), "chosen/backend no coincide"),
        (lambda s: s["chosen"].update(layout=[7, 8]), "chosen/layout no coincide"),
        (lambda s: s["chosen"].update(score=0.5), "chosen/score no coincide"),
        (lambda s: s["discarded"][0].update(score=0.9999), "supera a chosen/score"),
        (lambda s: s["discarded"][0].update(factors=None), "score y factors deben ir juntos"),
        (lambda s: s["discarded"][0].update(score=0.5), "discarded/0/score no coincide"),
    ],
)
def test_layout_selection_invariants_reject_inconsistencies(
    make_record: RecordFactory,
    mutate: Callable[[dict[str, Any]], Any],
    message: str,
) -> None:
    selection = _sample_selection()
    mutate(selection)
    with pytest.raises(HardwareRunValidationError, match=message):
        validate_hardware_run_dict(make_record(layout_selection=selection))


def _prediction_record() -> dict[str, Any]:
    qasm = 'OPENQASM 3.0;\ninclude "stdgates.inc";\nbit[2] c;\nh $3;\ncx $3, $4;\n'
    return {
        "schema_version": "1",
        "record_type": "noise_prediction",
        "run_id": "01a26200-0000-7000-8000-000000000000",
        "experiment": "bell",
        "experiment_id": "ghz.v1",
        "params": {"n": 2},
        "timestamps": {
            "prepared": "2026-12-10T12:00:00Z",
            "account_checked": "2026-12-10T12:00:01Z",
            "calibrated": "2026-12-10T12:00:02Z",
            "predicted": "2026-12-10T12:00:03Z",
        },
        "software": {
            "umbral": "0.1.0",
            "adapter": "ibm.v2",
            "python": "3.12",
            "commit": None,
            "sdk": {"qiskit-aer": "0.18.4"},
        },
        "provider": {
            "name": "ibm_quantum",
            "plan": "open",
            "pricing_type": "free",
            "region": "us-east",
            "instance_fingerprint": "0123456789abcdef",
            "usage_remaining_seconds": 576.0,
            "usage_limit_seconds": 600.0,
        },
        "backend": {
            "name": "ibm_x",
            "num_qubits": 156,
            "version": None,
            "processor_type": None,
            "simulator": False,
        },
        "execution": {
            "shots": 100,
            "max_qubits": 5,
            "stage_approved": True,
            "initial_layout": [3, 4],
            "options": {},
        },
        "model": {
            "simulator": "qiskit-aer",
            "method": "density_matrix",
            "components": ["thermal_relaxation", "depolarizing", "readout"],
            "notes": [],
        },
        "calibration": {
            "source": "backend.properties()",
            "last_update": None,
            "qubits": {"3": {"t1_s": 1e-4, "t2_s": 1e-4}, "4": {"readout_error": 0.02}},
            "gates": [{"gate": "cx", "qubits": [3, 4], "error": 0.005, "length_s": 6.8e-8}],
        },
        "circuits": [
            {
                "name": "bell",
                "num_qubits": 2,
                "num_clbits": 2,
                "original_qasm3": qasm,
                "transpiled_qasm3": qasm,
                "layout": [3, 4],
                "active_qubits": [3, 4],
                "depth": 2,
                "ops": {"cx": 1, "h": 1},
                "reference": {
                    "evidence_class": "simulated",
                    "engine": "reference",
                    "engine_version": "1",
                    "probabilities": {"00": 0.5, "11": 0.5},
                },
                "predicted": {
                    "evidence_class": "simulated",
                    "probabilities": {"00": 0.48, "01": 0.02, "10": 0.03, "11": 0.47},
                    "expected_counts": {"00": 48, "01": 2, "10": 3, "11": 47},
                    "validation": {
                        "criterion": "prueba",
                        "metrics": {"p_ideal": 0.95},
                        "verdict": {"status": "pass", "detail": "ok", "max_error": None},
                    },
                },
            }
        ],
        "evidence": {"class": "simulated"},
    }


def test_layout_selection_validates_and_rejects_in_noise_prediction() -> None:
    record = _prediction_record()
    record["layout_selection"] = _sample_selection(backend="ibm_x", layout=[3, 4], reference="bell")
    validate_noise_prediction_dict(record)

    bad = copy.deepcopy(record)
    bad["layout_selection"]["chosen"]["backend"] = "ibm_otro"
    with pytest.raises(NoisePredictionValidationError, match="chosen/backend no coincide"):
        validate_noise_prediction_dict(bad)


def test_reports_render_layout_selection_when_present(make_record: RecordFactory) -> None:
    selection = _sample_selection()
    selection["discarded"][1]["reason"] = "error | detalle\nlínea 2"
    run = make_record(layout_selection=selection)
    run_report = render_report(run)
    run_summary = render_summary(run)
    assert "## Selección de backend y layout" in run_report
    assert "| `ibm_other` | [0, 1] |" in run_report
    assert "| `ibm_offline_props` | — | — | — | — | error / detalle línea 2 |" in run_report
    assert "Selección de layout (`fidelity_product.v1`, optimización 3)" in run_summary
    assert "Selección de backend y layout" not in render_report(make_record())

    pred = _prediction_record()
    pred["layout_selection"] = _sample_selection(backend="ibm_x", layout=[3, 4], reference="bell")
    pred_report = render_prediction_report(pred)
    pred_summary = render_prediction_summary(pred)
    assert "## Selección de backend y layout" in pred_report
    assert "| `ibm_other` | [0, 1] |" in pred_report
    assert "Selección de layout (`fidelity_product.v1`, optimización 3)" in pred_summary
    assert "Selección de backend y layout" not in render_prediction_report(_prediction_record())


def test_submit_records_chosen_and_discarded_candidates(
    ibm_env: dict[str, str],
    fake_sdk: Any,
    fakes: Any,
    fake_props: Callable[[int], dict[str, Any]],
    tmp_path: Path,
) -> None:
    best = _uniform_props(fake_props, 8, t1_us=250.0, t2_us=200.0, readout=0.005, cx_error=0.002)
    worst = _uniform_props(fake_props, 8, t1_us=90.0, t2_us=50.0, readout=0.05, cx_error=0.02)
    fake_sdk.service_obj.backend_list = [
        fakes.FakeBackend("ibm_fast_noisy", num_qubits=8, pending=0, properties_data=worst),
        fakes.FakeBackend("ibm_slow_clean", num_qubits=8, pending=25, properties_data=best),
    ]
    record, _ = submit(
        _session(ibm_env, fake_sdk),
        get_experiment("ghz_sizes"),
        shots=1024,
        out_dir=tmp_path,
    )
    assert record["backend"]["name"] == "ibm_slow_clean"
    assert record["execution"]["options"]["optimization_level"] == 3
    selection = record["layout_selection"]
    assert selection["method"] == SELECTION_METHOD
    assert selection["optimization_level"] == 3
    assert selection["chosen"]["backend"] == "ibm_slow_clean"
    assert selection["chosen"]["layout"] == record["execution"]["initial_layout"]
    assert [c["layout"] for c in record["circuits"]] == [
        selection["chosen"]["layout"][:2],
        selection["chosen"]["layout"][:3],
        selection["chosen"]["layout"],
    ]
    assert any(d["backend"] == "ibm_fast_noisy" for d in selection["discarded"])


# --- Fórmula analítica, casos límite y desempates -----------------------------------------------


def test_score_compiled_circuit_exact_formula_and_edge_cases() -> None:
    qasm = (
        'OPENQASM 3.0;\ninclude "stdgates.inc";\nbit[2] c;\n'
        "rz(-(pi/2)) $0;\nsx $0;\ncz $1, $0;\nc[0] = measure $0;\nc[1] = measure $1;\n"
    )
    compiled = CompiledCircuit(
        backend="ibm_x",
        num_qubits=2,
        num_clbits=2,
        original_qasm3=qasm,
        transpiled_qasm3=qasm,
        layout=(0, 1),
        depth=3,
        ops={"cz": 1, "measure": 2, "rz": 1, "sx": 1},
        initial_layout=(0, 1),
    )
    # T2 > 2*T1 en el qubit 0 -> se acota a 2*T1; cz solo publicada como [0, 1] (simétrica);
    # rz con error=None se trata como puerta virtual; lectura del qubit 1 solo asimétrica.
    calibration: dict[str, Any] = {
        "qubits": {
            "0": {"t1_s": 50e-6, "t2_s": 500e-6, "readout_error": 0.01},
            "1": {
                "t1_s": 100e-6,
                "t2_s": 80e-6,
                "prob_meas1_prep0": 0.01,
                "prob_meas0_prep1": 0.03,
            },
        },
        "gates": [
            {"gate": "rz", "qubits": [0], "error": None, "length_s": 0.0},
            {"gate": "sx", "qubits": [0], "error": 0.001, "length_s": 40e-9},
            {"gate": "cz", "qubits": [0, 1], "error": 0.005, "length_s": 60e-9},
        ],
    }
    factors, two_q = score_compiled_circuit(compiled, calibration)
    duration = 100e-9
    coh_0 = 0.5 + (1 / 6) * math.exp(-duration / 50e-6) + (1 / 3) * math.exp(-duration / 100e-6)
    coh_1 = 0.5 + (1 / 6) * math.exp(-duration / 100e-6) + (1 / 3) * math.exp(-duration / 80e-6)
    assert two_q == 1
    assert factors.two_qubit == pytest.approx(0.995)
    assert factors.single_qubit == pytest.approx(0.999)
    assert factors.readout == pytest.approx(0.99 * 0.98)
    assert factors.coherence == pytest.approx(coh_0 * coh_1)
    assert factors.score == pytest.approx(0.995 * 0.999 * 0.99 * 0.98 * coh_0 * coh_1)

    bad = copy.deepcopy(calibration)
    bad["qubits"]["0"]["t1_s"] = float("nan")
    with pytest.raises(ValueError, match="T1 o T2"):
        score_compiled_circuit(compiled, bad)


def test_candidate_layouts_handles_single_qubit_and_small_backends(
    fake_props: Callable[[int], dict[str, Any]],
) -> None:
    # 1 qubit: debe ignorar aristas de dos qubits y preferir el de mejor lectura/coherencia.
    props = _uniform_props(fake_props, 3, readout=0.03)
    _set_qubit_param(props, 1, "readout_error", 0.005)
    _set_gate_error(props, "cz", [0, 1], 0.99)
    _set_gate_error(props, "cz", [1, 0], 0.99)
    cal = noise_calibration(props, range(3), source="s")
    one_q = CircuitBuilder(1, 1, name="q1").h(0).measure(0, 0).build()
    assert candidate_layouts(one_q, cal, limit=3)[0] == (1,)

    # Backend justo del ancho del circuito: explora varias orientaciones distintas.
    small_cal = noise_calibration(_uniform_props(fake_props, 3), range(3), source="s")
    orientations = candidate_layouts(ghz_circuit(3), small_cal, limit=3)
    assert len(orientations) == 3
    assert set(orientations) == {(0, 1, 2), (1, 0, 2), (2, 1, 0)}


def test_equal_scores_break_ties_deterministically_with_desempate(
    ibm_env: dict[str, str],
    fake_sdk: Any,
    fakes: Any,
    fake_props: Callable[[int], dict[str, Any]],
) -> None:
    same = _uniform_props(fake_props, 2)
    fake_sdk.service_obj.backend_list = [
        fakes.FakeBackend("ibm_zeta", num_qubits=2, pending=0, properties_data=same),
        fakes.FakeBackend("ibm_alfa", num_qubits=2, pending=99, properties_data=same),
    ]
    provider = _provider(ibm_env, fake_sdk)
    outcome = select_backend_and_layout(
        provider, provider.list_backends(min_qubits=2), [ghz_circuit(2)]
    )
    assert outcome.backend.name == "ibm_alfa"
    assert outcome.chosen.layout == (0, 1)
    assert any(d.backend == "ibm_zeta" and d.reason == "desempate" for d in outcome.discarded)
