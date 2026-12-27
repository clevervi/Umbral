"""Topes de qubits por experimento y por etapas, y calibración de ruido de un backend (#102).

Sin red ni Qiskit Aer: la simulación con ruido se prueba en ``test_noise_prediction.py``.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from umbral.core.hardware import BackendSelectionError, PlanNotAllowedError, ProviderError
from umbral.hardware import experiments
from umbral.hardware.calibration import noise_calibration
from umbral.hardware.experiments import (
    CANDIDATES,
    EXPERIMENTS,
    PREDICTABLE,
    BatchCircuit,
    HardwareExperiment,
    get_experiment,
    get_predictable,
)
from umbral.hardware.ibm import ADAPTER_VERSION, IBMQuantumProvider
from umbral.hardware.lifecycle import Session, new_record, submit
from umbral.hardware.limits import (
    MAX_QUBITS,
    PREDICT_MAX_QUBITS,
    QUBIT_STAGES,
    check_shots,
    execution_limits,
)
from umbral.hardware.validation import validate_ghz
from umbral.research.entanglement import ghz_circuit


def _param(name: str, value: Any, unit: str = "") -> dict[str, Any]:
    return {"name": name, "value": value, "unit": unit}


# --- Etapas y topes por experimento -----------------------------------------------------------


def test_stages_and_prediction_ceiling() -> None:
    assert MAX_QUBITS == 5
    assert QUBIT_STAGES == (5, 8)
    assert list(QUBIT_STAGES) == sorted(set(QUBIT_STAGES))
    assert PREDICT_MAX_QUBITS == 12
    assert all(stage <= PREDICT_MAX_QUBITS for stage in QUBIT_STAGES)


def test_execution_limits_only_accept_approved_stages() -> None:
    assert execution_limits(1024).max_qubits == MAX_QUBITS
    assert execution_limits(1024, max_qubits=5).max_qubits == 5
    assert execution_limits(4096, max_qubits=8).max_qubits == 8
    for cap in (6, 9):
        with pytest.raises(
            PlanNotAllowedError, match=rf"{cap} qubits no es una etapa aprobada \(5, 8\)"
        ):
            execution_limits(1024, max_qubits=cap)


def test_check_shots_without_stage() -> None:
    check_shots(4096)
    with pytest.raises(PlanNotAllowedError, match="8192 shots superan"):
        check_shots(8192)
    with pytest.raises(ValueError, match="no permitido"):
        check_shots(1000)


def test_lists_are_split_by_stage() -> None:
    assert all(e.approved for e in EXPERIMENTS.values())
    assert not any(e.approved for e in CANDIDATES.values())
    assert set(PREDICTABLE) == set(EXPERIMENTS) | set(CANDIDATES)
    assert not set(EXPERIMENTS) & set(CANDIDATES)
    assert {e.max_qubits for e in EXPERIMENTS.values()} == {5, 8}
    # ghz8, ghz_parity, qft_qpe, ecdlp_toy, reversible_pieces, error_sources_idle,
    # error_sources_gates, error_sources_followup y error_sources_rb se aprobaron con predicción.
    assert set(CANDIDATES) == {"error_sources_ramsey"}
    assert not any(e.approved for e in CANDIDATES.values())
    assert not any(e.candidate for e in EXPERIMENTS.values())


def test_ghz8_is_approved_in_the_eight_qubit_stage() -> None:
    ghz8 = EXPERIMENTS["ghz8"]
    assert ghz8.approved
    assert ghz8.max_qubits == 8
    assert [c.num_qubits for c in ghz8.circuits()] == [8]
    assert get_experiment("ghz8") is ghz8
    assert get_predictable("ghz8") is ghz8
    assert execution_limits(4096, max_qubits=ghz8.max_qubits).max_qubits == 8


def test_a_candidate_is_prediction_only(candidate: HardwareExperiment) -> None:
    assert not candidate.approved
    assert list(experiments.CANDIDATES) == ["error_sources_ramsey", "ghz9"]
    assert experiments.CANDIDATES["ghz9"] is candidate
    assert get_predictable("ghz9") is candidate
    with pytest.raises(ValueError, match="no permitido"):
        get_experiment("ghz9")
    with pytest.raises(ValueError, match="no admitido en predict"):
        get_predictable("shor")


def test_each_experiment_respects_its_own_cap() -> None:
    for experiment in PREDICTABLE.values():
        assert max(c.num_qubits for c in experiment.circuits()) <= experiment.max_qubits


def test_circuit_over_the_experiment_cap_is_rejected() -> None:
    wide = HardwareExperiment(
        key="wide",
        experiment_id="ghz.v1",
        params={"n": 6},
        description="GHZ de 6 con tope 5",
        batch=(BatchCircuit(build=lambda: ghz_circuit(6), validator=validate_ghz),),
    )
    with pytest.raises(ValueError, match="6 qubits superan su tope de 5"):
        wide.circuits()


@pytest.mark.parametrize("cap", [0, PREDICT_MAX_QUBITS + 1])
def test_experiment_cap_must_be_predictable(cap: int) -> None:
    with pytest.raises(ValueError, match="max_qubits"):
        HardwareExperiment(
            key="x",
            experiment_id="ghz.v1",
            params={},
            description="x",
            batch=(BatchCircuit(build=lambda: ghz_circuit(2), validator=validate_ghz),),
            max_qubits=cap,
        )


def test_registry_rejects_an_experiment_in_the_wrong_list(candidate: HardwareExperiment) -> None:
    registry = experiments._registry  # pyright: ignore[reportPrivateUsage]
    with pytest.raises(ValueError, match="incoherente"):
        registry(approved=True, ghz9=candidate)
    with pytest.raises(ValueError, match="incoherente"):
        registry(approved=False, bell=EXPERIMENTS["bell"])
    with pytest.raises(ValueError, match="incoherente"):
        registry(approved=True, otro=EXPERIMENTS["bell"])


def _session(env: dict[str, str], sdk: Any) -> Session:
    provider = IBMQuantumProvider(environ=env, sdk=sdk, clock=lambda: "2026-12-10T12:00:02Z")
    return Session(provider=provider, adapter_version=ADAPTER_VERSION, commit="abc1234")


def test_a_candidate_is_never_submitted(
    ibm_env: dict[str, str], fake_sdk: Any, tmp_path: Path, candidate: HardwareExperiment
) -> None:
    session = _session(ibm_env, fake_sdk)
    with pytest.raises(PlanNotAllowedError, match="9 qubits no es una etapa aprobada"):
        new_record(candidate, shots=1024, session=session)
    with pytest.raises(PlanNotAllowedError, match="9 qubits no es una etapa aprobada"):
        submit(session, candidate, shots=1024, out_dir=tmp_path)
    assert list(tmp_path.iterdir()) == []
    assert fake_sdk.samplers == []
    assert fake_sdk.service_calls == []


def test_record_keeps_the_experiment_cap(ibm_env: dict[str, str], fake_sdk: Any) -> None:
    record = new_record(EXPERIMENTS["bell"], shots=256, session=_session(ibm_env, fake_sdk))
    assert record["execution"]["max_qubits"] == 5


def test_ghz8_is_submitted_in_its_stage(
    ibm_env: dict[str, str], fake_sdk: Any, tmp_path: Path
) -> None:
    session = _session(ibm_env, fake_sdk)
    record, _ = submit(session, EXPERIMENTS["ghz8"], shots=4096, out_dir=tmp_path)
    assert record["execution"]["max_qubits"] == 8
    assert record["status"] == "submitted"
    (circuit,) = record["circuits"]
    assert len(circuit["layout"]) == 8
    assert len(fake_sdk.samplers) == 1


# --- Calibración de ruido (formato BackendProperties.to_dict) ---------------------------------


type Props = Callable[[int], dict[str, Any]]


def test_noise_calibration_converts_units_and_selects_qubits(fake_props: Props) -> None:
    data = noise_calibration(fake_props(6), [3, 2], source="prueba")
    assert data["source"] == "prueba"
    assert data["last_update"] == "2026-12-10T11:00:00Z"
    assert data["qubits"] == {
        "2": {
            "prob_meas0_prep1": 0.03,
            "prob_meas1_prep0": 0.01,
            "readout_error": 0.02,
            "readout_length_s": pytest.approx(1.2e-6),
            "t1_s": pytest.approx(102e-6),
            "t2_s": pytest.approx(80e-6),
        },
        "3": {
            "prob_meas0_prep1": 0.03,
            "prob_meas1_prep0": 0.01,
            "readout_error": 0.02,
            "readout_length_s": pytest.approx(1.2e-6),
            "t1_s": pytest.approx(103e-6),
            "t2_s": pytest.approx(80e-6),
        },
    }
    gates = data["gates"]
    assert isinstance(gates, list)
    names = [(g["gate"], g["qubits"]) for g in gates]  # type: ignore[index]
    assert names[:4] == [("h", [2]), ("h", [3]), ("rz", [2]), ("rz", [3])]
    assert ("cz", [2, 3]) in names
    assert ("cz", [3, 2]) in names
    assert ("cz", [1, 2]) not in names  # el qubit 1 no está seleccionado
    assert all(g["gate"] != "reset" for g in gates)  # type: ignore[index]
    cz = next(g for g in gates if g["gate"] == "cz")  # type: ignore[index]
    assert cz["error"] == 4e-3  # type: ignore[index]
    assert cz["length_s"] == pytest.approx(68e-9)  # type: ignore[index]


def test_noise_calibration_never_invents_values() -> None:
    props = {
        "qubits": [
            [
                _param("T1", 50, "ks"),  # unidad desconocida
                _param("T2", -1.0, "us"),  # negativo
                _param("readout_error", 1.5),  # no es una probabilidad
                _param("prob_meas1_prep0", True),  # booleano
                _param("prob_meas0_prep1", float("nan")),
                _param("frequency", 5.0, "GHz"),  # no se usa
                "no es un parámetro",
            ],
            "no es una lista",
        ],
        "gates": [
            {"gate": "sx", "qubits": [0], "parameters": [_param("gate_error", "x")]},
            {"gate": "sx", "qubits": [True], "parameters": []},
            {"gate": "", "qubits": [0], "parameters": []},
            {"gate": "x", "qubits": [], "parameters": []},
            {"gate": "measure", "qubits": [0], "parameters": []},
            {"gate": "cz", "qubits": [0, 7], "parameters": []},
            {"gate": "rz", "qubits": [1], "parameters": "nada"},
            "no es una puerta",
        ],
    }
    data = noise_calibration(props, [0, 1], source="s")
    assert data["last_update"] is None
    assert data["qubits"] == {"0": {}, "1": {}}
    assert data["gates"] == [
        {"gate": "rz", "qubits": [1], "error": None, "length_s": None},
        {"gate": "sx", "qubits": [0], "error": None, "length_s": None},
    ]


@pytest.mark.parametrize("qubits", [[], [1, 1], [-1]])
def test_noise_calibration_rejects_bad_qubit_lists(qubits: list[int], fake_props: Props) -> None:
    with pytest.raises(ValueError, match="no válidos"):
        noise_calibration(fake_props(3), qubits, source="s")


def test_noise_calibration_rejects_unknown_qubits(fake_props: Props) -> None:
    with pytest.raises(ValueError, match=r"no incluyen los qubits \[5\]"):
        noise_calibration(fake_props(3), [0, 5], source="s")
    with pytest.raises(ValueError, match="no incluyen"):
        noise_calibration({"qubits": "x"}, [0], source="s")


# --- Adaptador IBM: calibración sin enviar nada -----------------------------------------------


def _listed(env: dict[str, str], sdk: Any) -> tuple[IBMQuantumProvider, Any]:
    provider = IBMQuantumProvider(environ=env, sdk=sdk, clock=lambda: "2026-12-10T12:00:02Z")
    provider.verify_account()
    backend = provider.list_backends(min_qubits=6)[0]  # ibm_free: layouts 10, 11, …
    return provider, backend


def test_ibm_noise_calibration_reads_fresh_properties(
    ibm_env: dict[str, str], fake_sdk: Any
) -> None:
    provider, backend = _listed(ibm_env, fake_sdk)
    data = provider.noise_calibration(backend, [10, 11])
    assert data["source"] == "backend.properties()"
    assert sorted(data["qubits"]) == ["10", "11"]  # type: ignore[arg-type]
    native = next(b for b in fake_sdk.service_obj.backend_list if b.name == backend.name)
    assert native.properties_calls == [True]
    assert fake_sdk.samplers == []


@pytest.mark.parametrize(
    ("props", "message"), [("error", "sin propiedades"), ("none", "no publica")]
)
def test_ibm_noise_calibration_failures(
    ibm_env: dict[str, str], fake_sdk: Any, props: str, message: str
) -> None:
    provider, backend = _listed(ibm_env, fake_sdk)
    native = next(b for b in fake_sdk.service_obj.backend_list if b.name == backend.name)
    native.props = props
    with pytest.raises(ProviderError, match=message):
        provider.noise_calibration(backend, [10])


def test_ibm_noise_calibration_rejects_unknown_backends_and_qubits(
    ibm_env: dict[str, str], fake_sdk: Any
) -> None:
    provider, backend = _listed(ibm_env, fake_sdk)
    with pytest.raises(ProviderError, match="no incluyen"):
        provider.noise_calibration(backend, [backend.num_qubits + 1])
    other = type(backend)(provider="ibm_quantum", name="ibm_otro", num_qubits=127)
    with pytest.raises(BackendSelectionError, match="no salió de list_backends"):
        provider.noise_calibration(other, [0])
