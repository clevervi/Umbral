"""Tests de los circuitos candidatos de P7 de #140 y de Delay/Barrier en la IR."""

from __future__ import annotations

from collections import Counter
from dataclasses import replace

import pytest

from umbral.core.hardware import PlanNotAllowedError
from umbral.engines.ir import Barrier, CircuitBuilder, Delay
from umbral.engines.qasm import from_qasm, to_qasm3
from umbral.engines.stim import to_stim_circuit
from umbral.hardware.experiments import (
    CANDIDATES,
    EXPERIMENTS,
    PREDICTABLE,
    get_experiment,
    get_predictable,
    reference_probabilities,
    submission_limits,
)
from umbral.research.error_sources import (
    COHERENCE_DELAYS_S,
    COHERENCE_GROUPS,
    CZ_COUNTS,
    CZ_PHASE_COUNTS,
    DURATIONS_S,
    ECHO_DELAYS_S,
    EDGES,
    FOLLOWUP_EXPERIMENT_ID,
    GATES_EXPERIMENT_ID,
    IDLE_EXPERIMENT_ID,
    RAMSEY_DELAYS_S,
    RAMSEY_EXPERIMENT_ID,
    RB_EXPERIMENT_ID,
    RB_LENGTHS,
    RB_TRIALS,
    SX_LAYERS,
    coherence_circuits,
    coherence_params,
    followup_circuits,
    followup_params,
    gate_circuits,
    gate_params,
    idle_circuits,
    idle_params,
    rb_circuits,
    rb_params,
)


def test_idle_batch_has_24_circuits_and_expected_families() -> None:
    items = idle_circuits()
    assert len(items) == 24
    assert len({item.name for item in items}) == 24
    assert Counter(item.family for item in items) == {
        "spam": 7,
        "idle": 16,
        "echo": 1,
    }
    assert [item.name for item in items[:7]] == [
        "spam_all0",
        "spam_all1",
        "spam_x_q0",
        "spam_x_q1",
        "spam_x_q2",
        "spam_x_q3",
        "spam_x_q4",
    ]
    for item in items:
        assert item.circuit.num_qubits == 5
        assert item.circuit.num_clbits == 5
        assert reference_probabilities(item.circuit) == {item.ideal: 1.0}
        assert from_qasm(to_qasm3(item.circuit), name=item.name) == item.circuit

    delayed = [item for item in items if item.family == "idle" and item.detail["duration"] != "ref"]
    assert len(delayed) == 12
    for item in delayed:
        seconds = DURATIONS_S[str(item.detail["duration"])]
        delays = [ins for ins in item.circuit.instructions if isinstance(ins, Delay)]
        assert len(delays) == 5
        assert {delay.duration_s for delay in delays} == {seconds}
        assert any(isinstance(ins, Barrier) for ins in item.circuit.instructions)
    refs = [item for item in items if item.family == "idle" and item.detail["duration"] == "ref"]
    assert len(refs) == 4
    assert all(
        not any(isinstance(ins, Delay) for ins in item.circuit.instructions) for item in refs
    )

    echo = next(item for item in items if item.name == "echo_x_c")
    assert echo.ideal == "00000"
    echo_delays = [ins for ins in echo.circuit.instructions if isinstance(ins, Delay)]
    assert len(echo_delays) == 10
    assert {ins.duration_s for ins in echo_delays} == {DURATIONS_S["c"] / 2.0}
    assert sum(1 for op in echo.circuit.operations if op.gate == "x") == 5
    assert sum(1 for op in echo.circuit.operations if op.gate == "h") == 10


def test_gate_batch_has_16_circuits_and_amplification_counts() -> None:
    items = gate_circuits()
    assert len(items) == 16
    assert len({item.name for item in items}) == 16
    assert Counter(item.family for item in items) == {"single_qubit": 4, "two_qubit": 12}
    sx = [item for item in items if item.family == "single_qubit"]
    assert [item.detail["sx_layers"] for item in sx] == list(SX_LAYERS)
    for item in sx:
        layers = int(item.detail["sx_layers"])
        assert sum(1 for op in item.circuit.operations if op.gate == "sx") == 5 * layers
        assert reference_probabilities(item.circuit) == {"00000": 1.0}
    cz = [item for item in items if item.family == "two_qubit"]
    assert len(cz) == len(EDGES) * len(CZ_COUNTS)
    for item in cz:
        target = int(item.detail["edge"])
        count = int(item.detail["cz_count"])
        cz_edges = Counter(
            tuple(sorted(op.qubits)) for op in item.circuit.operations if op.gate == "cz"
        )
        assert cz_edges[tuple(sorted(EDGES[target]))] == count
        assert sum(cz_edges.values()) == count + 2 * (len(EDGES) - 1)
        assert reference_probabilities(item.circuit) == {"00000": 1.0}
        assert from_qasm(to_qasm3(item.circuit), name=item.name) == item.circuit
    params = gate_params()
    assert [entry["name"] for entry in params["circuits"]] == [item.name for item in items]  # type: ignore[index]
    assert [entry["name"] for entry in idle_params()["circuits"]] == [  # type: ignore[index]
        item.name for item in idle_circuits()
    ]


def test_error_sources_are_approved_and_ramsey_is_prediction_only() -> None:
    assert list(CANDIDATES) == ["error_sources_ramsey"]
    idle = EXPERIMENTS["error_sources_idle"]
    gates = EXPERIMENTS["error_sources_gates"]
    followup = EXPERIMENTS["error_sources_followup"]
    rb = EXPERIMENTS["error_sources_rb"]
    ramsey = CANDIDATES["error_sources_ramsey"]
    assert PREDICTABLE["error_sources_idle"] is idle
    assert PREDICTABLE["error_sources_gates"] is gates
    assert PREDICTABLE["error_sources_followup"] is followup
    assert PREDICTABLE["error_sources_rb"] is rb
    assert PREDICTABLE["error_sources_ramsey"] is ramsey
    assert idle.experiment_id == IDLE_EXPERIMENT_ID
    assert gates.experiment_id == GATES_EXPERIMENT_ID
    assert followup.experiment_id == FOLLOWUP_EXPERIMENT_ID
    assert rb.experiment_id == RB_EXPERIMENT_ID
    assert ramsey.experiment_id == RAMSEY_EXPERIMENT_ID
    for experiment in (idle, gates, followup, rb, ramsey):
        assert not experiment.readout_mitigation
        assert experiment.max_qubits == 5
        assert experiment.max_shots == 4096
        assert get_predictable(experiment.key) is experiment
    for experiment in (idle, gates, followup, rb):
        assert experiment.approved
        assert get_experiment(experiment.key) is experiment
    assert not ramsey.approved
    with pytest.raises(ValueError, match="no permitido"):
        get_experiment("error_sources_ramsey")
    with pytest.raises(PlanNotAllowedError, match="es candidato"):
        submission_limits(ramsey, 2048)
    assert submission_limits(rb, 2048).shots == 2048
    with pytest.raises(PlanNotAllowedError, match="no admite mitigación"):
        submission_limits(rb, 2048, mitigation="m3")


def test_error_sources_reject_readout_mitigation_when_approved() -> None:
    for experiment in (
        EXPERIMENTS["error_sources_idle"],
        EXPERIMENTS["error_sources_gates"],
    ):
        assert experiment.approved
        assert submission_limits(experiment, 1024).shots == 1024
        with pytest.raises(PlanNotAllowedError, match="no admite mitigación"):
            submission_limits(experiment, 1024, mitigation="m3")
    experiment = EXPERIMENTS["error_sources_idle"]
    assert experiment.batch[0].validator({"00000": 10}, {"00000": 1.0}).verdict.status == "pass"


def test_gates_experiment_uses_full_chain_layout_reference() -> None:
    idle = EXPERIMENTS["error_sources_idle"]
    gates = EXPERIMENTS["error_sources_gates"]
    followup = EXPERIMENTS["error_sources_followup"]
    assert idle.layout_reference is None
    assert gates.layout_reference == 4
    reference = gates.circuits()[gates.layout_reference]
    edges = {tuple(sorted(op.qubits)) for op in reference.operations if op.gate == "cz"}
    assert edges == set(EDGES)
    assert followup.layout_reference == 12
    assert followup.circuits()[12].name == "layout_chain"
    with pytest.raises(ValueError, match="layout_reference"):
        replace(idle, layout_reference=24)


def test_followup_batch_has_coherence_and_phase_circuits() -> None:
    items = followup_circuits()
    assert len(items) == 25
    assert len({item.name for item in items}) == 25
    coherence = [item for item in items if item.family == "coherence"]
    assert len(coherence) == 12
    assert [item.name for item in coherence[:4]] == [
        f"ramsey_x_{delay * 1e6:g}us" for delay in COHERENCE_DELAYS_S
    ]
    assert [item.name for item in coherence[8:]] == [
        f"echo_x_{delay * 1e6:g}us" for delay in COHERENCE_DELAYS_S
    ]
    phase = [item for item in items if item.family == "cz_phase"]
    assert len(phase) == len(EDGES) * len(CZ_PHASE_COUNTS)
    for item in phase:
        edge = int(item.detail["edge"])
        count = int(item.detail["cz_count"])
        assert count % 2 == 0
        assert count in CZ_PHASE_COUNTS
        assert sum(1 for op in item.circuit.operations if op.gate == "cz") == count
        assert tuple(
            sorted(next(op.qubits for op in item.circuit.operations if op.gate == "cz"))
        ) == tuple(sorted(EDGES[edge]))
        assert reference_probabilities(item.circuit) == {item.ideal: 1.0}
    for item in items:
        assert reference_probabilities(item.circuit) == {item.ideal: 1.0}
        assert from_qasm(to_qasm3(item.circuit), name=item.name) == item.circuit
    assert [entry["name"] for entry in followup_params()["circuits"]] == [  # type: ignore[index]
        item.name for item in items
    ]


def test_rb_batch_has_24_identity_sequences() -> None:
    items = rb_circuits()
    assert len(items) == 24
    assert len({item.name for item in items}) == 24
    assert Counter(item.family for item in items) == {"rb_1q": 24}
    assert [item.detail["length"] for item in items] == [
        length for length in RB_LENGTHS for _ in range(RB_TRIALS)
    ]
    for item in items:
        length = int(item.detail["length"])
        assert item.name == f"rb_len{length}_t{item.detail['trial']}"
        assert item.ideal == "00000"
        assert reference_probabilities(item.circuit) == {"00000": 1.0}
        assert from_qasm(to_qasm3(item.circuit), name=item.name) == item.circuit
        assert sum(1 for ins in item.circuit.instructions if isinstance(ins, Barrier)) == length + 1
    assert [entry["name"] for entry in rb_params()["circuits"]] == [  # type: ignore[index]
        item.name for item in items
    ]


def test_coherence_batch_has_ramsey_and_echo_for_two_groups() -> None:
    items = coherence_circuits()
    assert len(items) == 30
    assert len({item.name for item in items}) == 30
    assert Counter(item.family for item in items) == {"coherence": 30}
    assert [item.name for item in items[:4]] == [
        "ramsey_012_0us",
        "ramsey_34_0us",
        "ramsey_012_2us",
        "ramsey_34_2us",
    ]
    assert [item.name for item in items[-4:]] == [
        "echo_012_40us",
        "echo_34_40us",
        "echo_012_60us",
        "echo_34_60us",
    ]
    assert len(RAMSEY_DELAYS_S) == 10
    assert len(ECHO_DELAYS_S) == 5
    assert COHERENCE_GROUPS == ((0, 1, 2), (3, 4))
    for item in items:
        group = str(item.detail["group"])
        assert item.ideal == "00000"
        assert reference_probabilities(item.circuit) == {"00000": 1.0}
        assert from_qasm(to_qasm3(item.circuit), name=item.name) == item.circuit
        assert len(item.successes) == (8 if group == "012" else 4)
        inactive = (3, 4) if group == "012" else (0, 1, 2)
        assert all(outcome[q] == "0" for outcome in item.successes for q in inactive)
    assert [entry["name"] for entry in coherence_params()["circuits"]] == [  # type: ignore[index]
        item.name for item in items
    ]
    ramsey = CANDIDATES["error_sources_ramsey"]
    assert (
        ramsey.batch[0].validator({"00000": 500, "11100": 500}, {"00000": 1.0}).verdict.status
        == "pass"
    )
    assert (
        ramsey.batch[1].validator({"00000": 500, "00011": 500}, {"00000": 1.0}).verdict.status
        == "pass"
    )


def test_reference_and_stim_ignore_delay_and_barrier() -> None:
    pytest.importorskip("stim")
    circuit = (
        CircuitBuilder(2, 2, name="espera")
        .h(0)
        .barrier(0, 1)
        .delay(0, 1.5e-6)
        .measure(0, 0)
        .measure(1, 1)
        .build()
    )
    stim_circuit, records = to_stim_circuit(circuit)
    assert records == {0: 0, 1: 1}
    assert "DELAY" not in str(stim_circuit)
    assert reference_probabilities(circuit) == {"00": 0.5, "10": 0.5}
