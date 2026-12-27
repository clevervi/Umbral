"""Predicción con ruido antes de enviar (#102): modelo de ruido, ``predict`` y CLI.

Necesita Qiskit, Qiskit Aer y ``qiskit_qasm3_import`` (extras ``ibm`` y ``aer``; el job
``hardware-sdk`` de CI los instala). Sin red: proveedor IBM real sobre el doble ``FakeSdk``,
que nunca crea un Sampler en estas pruebas.
"""

from __future__ import annotations

import io
import json
import math
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any

import pytest

pytest.importorskip("qiskit_aer")
pytest.importorskip("qiskit_qasm3_import")

from umbral.core.hardware import PlanNotAllowedError, ProviderError
from umbral.core.prediction_record import loads_noise_prediction
from umbral.hardware.calibration import noise_calibration
from umbral.hardware.cli import main
from umbral.hardware.experiments import (
    _ECDLP_FAMILIES,  # pyright: ignore[reportPrivateUsage]
    EXPERIMENTS,
    PREDICTABLE,
    HardwareExperiment,
    _ecdlp,  # pyright: ignore[reportPrivateUsage]
)
from umbral.hardware.ibm import ADAPTER_VERSION, IBMQuantumProvider, QiskitIBMSdk
from umbral.hardware.lifecycle import Session
from umbral.hardware.noise import (
    NoisePredictionError,
    active_qubits,
    expected_counts,
    noisy_distribution,
    versions,
)
from umbral.hardware.prediction import load_prediction, predict
from umbral.hardware.prediction_report import (
    render_prediction_report,
    render_prediction_summary,
)

type Props = Callable[[int], dict[str, Any]]

BELL = (
    'OPENQASM 3.0;\ninclude "stdgates.inc";\nbit[2] c;\n'
    "h $3;\ncx $3, $4;\nc[0] = measure $3;\nc[1] = measure $4;\n"
)


def _ideal_calibration(qubits: list[int], gates: list[tuple[str, list[int]]]) -> dict[str, Any]:
    """Calibración sin ruido: T1 = T2 infinitos en la práctica, errores y lectura nulos."""
    return {
        "source": "prueba",
        "last_update": None,
        "qubits": {
            str(q): {"t1_s": 1.0, "t2_s": 1.0, "prob_meas1_prep0": 0.0, "prob_meas0_prep1": 0.0}
            for q in qubits
        },
        "gates": [{"gate": g, "qubits": qs, "error": 0.0, "length_s": 0.0} for g, qs in gates],
    }


BELL_GATES = [("h", [3]), ("cx", [3, 4])]


# --- Modelo de ruido --------------------------------------------------------------------------


def test_without_noise_the_prediction_is_ideal() -> None:
    result = noisy_distribution(BELL, _ideal_calibration([3, 4], BELL_GATES), max_qubits=12)
    assert result.probabilities == pytest.approx({"00": 0.5, "11": 0.5})
    assert result.active_qubits == (3, 4)
    assert result.measured_qubits == (3, 4)
    assert result.notes == ()
    assert active_qubits(BELL) == (3, 4)


def test_delay_is_modeled_with_thermal_relaxation() -> None:
    qasm = (
        'OPENQASM 3.0;\ninclude "stdgates.inc";\nbit[1] c;\n'
        "h $3;\nbarrier $3;\ndelay[2.72e-06s] $3;\nc[0] = measure $3;\n"
    )
    calibration = _ideal_calibration([3], [("h", [3])])
    calibration["qubits"]["3"].update(t1_s=100e-6, t2_s=80e-6)
    distribution = noisy_distribution(qasm, calibration, max_qubits=12)
    assert active_qubits(qasm) == (3,)
    assert distribution.probabilities["0"] > 0.5
    assert distribution.probabilities["0"] < 1.0
    assert any("delay modelado" in note for note in distribution.notes)


def test_readout_matrices_follow_each_clbit() -> None:
    calibration = _ideal_calibration([3, 4], BELL_GATES)
    calibration["qubits"]["3"].update(prob_meas1_prep0=0.1, prob_meas0_prep1=0.2)
    calibration["qubits"]["4"].update(prob_meas1_prep0=0.05, prob_meas0_prep1=0.3)
    probs = noisy_distribution(BELL, calibration, max_qubits=12).probabilities
    # bit 0 (izquierda) = qubit 3, bit 1 = qubit 4
    expected = {
        "00": 0.5 * 0.9 * 0.95 + 0.5 * 0.2 * 0.3,
        "11": 0.5 * 0.1 * 0.05 + 0.5 * 0.8 * 0.7,
        "10": 0.5 * 0.1 * 0.95 + 0.5 * 0.8 * 0.3,
        "01": 0.5 * 0.9 * 0.05 + 0.5 * 0.2 * 0.7,
    }
    assert probs == pytest.approx(expected, abs=1e-12)


def test_symmetric_readout_fallback_is_noted() -> None:
    calibration = _ideal_calibration([3, 4], BELL_GATES)
    for q in ("3", "4"):
        del calibration["qubits"][q]["prob_meas1_prep0"]
        calibration["qubits"][q]["readout_error"] = 0.1
    result = noisy_distribution(BELL, calibration, max_qubits=12)
    assert result.probabilities["00"] == pytest.approx(0.5 * 0.81 + 0.5 * 0.01)
    assert len(result.notes) == 2
    assert "simétrico" in result.notes[0]


def test_matches_aer_standard_device_model_on_a_snapshot() -> None:
    """Mismo ruido de puertas que ``NoiseModel.from_backend`` de Aer sobre un backend falso del
    SDK (instantánea de calibración de ibm_marrakesh), para un GHZ de 5 transpilado."""
    qiskit = pytest.importorskip("qiskit")
    fake_provider = pytest.importorskip("qiskit_ibm_runtime.fake_provider")
    aer = pytest.importorskip("qiskit_aer")
    noise_mod = pytest.importorskip("qiskit_aer.noise")
    backend = fake_provider.FakeMarrakesh()
    circuit = qiskit.QuantumCircuit(5, 5)
    circuit.h(0)
    for i in range(4):
        circuit.cx(i, i + 1)
    circuit.measure(range(5), range(5))
    transpiled = qiskit.transpile(
        circuit, backend, initial_layout=[0, 1, 2, 3, 4], optimization_level=1, seed_transpiler=0
    )
    text = qiskit.qasm3.dumps(transpiled)
    calibration = noise_calibration(backend.properties().to_dict(), [0, 1, 2, 3, 4], source="s")
    for entry in calibration["qubits"].values():  # type: ignore[union-attr]
        entry.update(prob_meas1_prep0=0.0, prob_meas0_prep1=0.0)  # type: ignore[union-attr]
    ours = noisy_distribution(text, calibration, max_qubits=12).probabilities

    body = transpiled.remove_final_measurements(inplace=False)
    body.save_probabilities([0, 1, 2, 3, 4])
    model = noise_mod.NoiseModel.from_backend(backend, readout_error=False)
    raw = aer.AerSimulator(method="density_matrix", noise_model=model).run(body).result()
    reference = {
        "".join("1" if v >> j & 1 else "0" for j in range(5)): p
        for v, p in enumerate(raw.data(0)["probabilities"])
        if p > 1e-12
    }
    keys = set(ours) | set(reference)
    assert max(abs(ours.get(k, 0.0) - reference.get(k, 0.0)) for k in keys) < 1e-9
    assert 0.9 < ours["00000"] + ours["11111"] < 1.0


@pytest.mark.parametrize(
    ("qasm", "calibration", "message"),
    [
        ("OPENQASM 3.0;\nesto no es qasm\n", None, "no se pudo leer"),
        (BELL.replace("c[1] = measure $4;\n", "c[1] = measure $4;\nx $3;\n"), None, "después"),
        (BELL.replace("c[1] = measure $4;", "c[0] = measure $4;"), None, "dos veces"),
        (BELL.replace("c[1] = measure $4;\n", ""), None, "exactamente una vez"),
        (BELL, {"qubits": {"3": {"t1_s": 1.0, "t2_s": 1.0}}}, "calibración del qubit 4"),
        (BELL, {"qubits": {"3": {}, "4": {}}}, "falta T1 o T2 del qubit 3"),
    ],
)
def test_rejects_unsupported_circuits_and_missing_data(
    qasm: str, calibration: dict[str, Any] | None, message: str
) -> None:
    data = calibration if calibration is not None else _ideal_calibration([3, 4], BELL_GATES)
    with pytest.raises(NoisePredictionError, match=message):
        noisy_distribution(qasm, data, max_qubits=12)


def test_rejects_missing_gate_calibration_and_errors() -> None:
    with pytest.raises(NoisePredictionError, match=r"falta la calibración de: cx \[3, 4\]"):
        noisy_distribution(BELL, _ideal_calibration([3, 4], [("h", [3])]), max_qubits=12)
    calibration = _ideal_calibration([3, 4], BELL_GATES)
    calibration["gates"][1]["error"] = None
    with pytest.raises(NoisePredictionError, match=r"falta el error de cx en \[3, 4\]"):
        noisy_distribution(BELL, calibration, max_qubits=12)
    calibration = _ideal_calibration([3, 4], BELL_GATES)
    for q in ("3", "4"):
        del calibration["qubits"][q]["prob_meas1_prep0"]
    with pytest.raises(NoisePredictionError, match="falta el error de lectura del qubit 3"):
        noisy_distribution(BELL, calibration, max_qubits=12)


def test_rejects_too_many_active_qubits() -> None:
    with pytest.raises(NoisePredictionError, match="2 qubits activos superan el máximo de 1"):
        noisy_distribution(BELL, _ideal_calibration([3, 4], BELL_GATES), max_qubits=1)


def test_expected_counts_use_largest_remainder() -> None:
    assert expected_counts({"00": 0.5, "11": 0.5}, 1024) == {"00": 512, "11": 512}
    counts = expected_counts({"a": 1 / 3, "b": 1 / 3, "c": 1 / 3}, 100)
    assert sum(counts.values()) == 100
    assert counts == {"a": 34, "b": 33, "c": 33}
    assert expected_counts({"a": 1e-6, "b": 1 - 1e-6}, 10) == {"b": 10}
    with pytest.raises(ValueError, match="shots"):
        expected_counts({"a": 1.0}, 0)


def test_versions_name_the_simulation_libraries() -> None:
    found = versions()
    assert set(found) == {"qiskit", "qiskit-aer", "qiskit_qasm3_import"}
    assert all(found.values())


# --- predict: compila y simula, nunca envía ---------------------------------------------------


@pytest.fixture
def session(ibm_env: dict[str, str], fake_sdk: Any) -> Session:
    provider = IBMQuantumProvider(
        environ=ibm_env, sdk=fake_sdk, clock=lambda: "2026-12-10T12:00:02Z"
    )
    return Session(
        provider=provider,
        adapter_version=ADAPTER_VERSION,
        execution_options=provider.execution_options(),
        commit="abc1234",
        clock=lambda: "2026-12-10T12:00:03Z",
    )


def test_predict_ghz8_without_submitting(session: Session, fake_sdk: Any, tmp_path: Path) -> None:
    record, path = predict(session, EXPERIMENTS["ghz8"], shots=4096, out_dir=tmp_path)
    assert fake_sdk.samplers == []  # ningún job: ni Sampler ni cuota
    assert path.name == f"noise-prediction-{record['run_id']}.json"
    assert load_prediction(path) == record
    assert record["evidence"] == {"class": "simulated"}
    assert record["execution"]["stage_approved"] is True
    assert record["execution"]["max_qubits"] == 8
    assert record["backend"]["name"] == "ibm_busy"
    assert record["layout_selection"]["chosen"]["backend"] == "ibm_busy"
    assert record["provider"]["plan"] == "open"
    assert "CRN" not in json.dumps(record)
    assert sorted(record["calibration"]["qubits"], key=int) == [str(q) for q in range(119, 127)]
    assert {"qiskit-aer", "qiskit_qasm3_import"} <= set(record["software"]["sdk"])
    (circuit,) = record["circuits"]
    assert circuit["layout"] == list(range(126, 118, -1))
    assert circuit["active_qubits"] == list(range(119, 127))
    predicted = circuit["predicted"]
    assert sum(predicted["expected_counts"].values()) == 4096
    assert math.isclose(sum(predicted["probabilities"].values()), 1.0, abs_tol=1e-9)
    p_ideal = predicted["validation"]["metrics"]["p_ideal"]
    assert 0.5 < p_ideal < 1.0
    assert predicted["validation"]["verdict"]["status"] == "pass"


def test_predict_a_batch_shares_the_layout(session: Session, tmp_path: Path) -> None:
    record, _ = predict(
        session, EXPERIMENTS["ghz_sizes"], shots=1024, out_dir=tmp_path, backend_name="ibm_free"
    )
    assert record["execution"]["stage_approved"] is True
    assert record["execution"]["initial_layout"] == [126, 125, 124, 123, 122]
    assert [c["layout"] for c in record["circuits"]] == [
        [126, 125],
        [126, 125, 124],
        [126, 125, 124, 123, 122],
    ]
    values = [c["predicted"]["validation"]["metrics"]["p_ideal"] for c in record["circuits"]]
    assert values == sorted(values, reverse=True)  # más qubits, más ruido


def test_predict_ghz_parity_gives_the_fidelity_verdict(
    session: Session, fake_sdk: Any, tmp_path: Path
) -> None:
    experiment = EXPERIMENTS["ghz_parity"]
    record, path = predict(
        session, experiment, shots=2048, out_dir=tmp_path, backend_name="ibm_free"
    )
    assert fake_sdk.samplers == []
    assert load_prediction(path) == record  # el esquema admite ``analysis``
    assert record["execution"]["stage_approved"] is True
    assert len(record["circuits"]) == 28
    initial = record["execution"]["initial_layout"]
    assert initial == list(range(126, 118, -1))
    assert all(c["layout"] == initial[: c["num_qubits"]] for c in record["circuits"])
    analysis = record["analysis"]
    assert analysis["verdict"]["status"] == "pass"
    metrics = analysis["metrics"]
    fidelities = [metrics[f"n{n}_fidelity"] for n in (2, 3, 5, 8)]
    assert all(0.5 < f < 1.0 for f in fidelities)
    assert fidelities == sorted(fidelities, reverse=True)  # más qubits, más ruido
    assert all(abs(metrics[f"n{n}_phase"]) < 0.05 for n in (2, 3, 5, 8))  # sin errores coherentes
    summary = render_prediction_summary(record)
    assert "Veredicto predicho del experimento: `pass` — n = 2: F = " in summary
    report = render_prediction_report(record)
    assert "## Veredicto predicho del experimento" in report
    assert "| `n8_coherence` |" in report
    assert "etapa aprobada de 8 qubits (se puede enviar)" in report


def test_predict_without_analyzer_has_no_analysis(session: Session, tmp_path: Path) -> None:
    record, _ = predict(
        session, EXPERIMENTS["ghz_sizes"], shots=256, out_dir=tmp_path, backend_name="ibm_free"
    )
    assert "analysis" not in record
    assert "Veredicto predicho del experimento" not in render_prediction_report(record)


def test_predict_single_circuit_without_shared_layout(session: Session, tmp_path: Path) -> None:
    record, _ = predict(
        session, EXPERIMENTS["bell"], shots=256, out_dir=tmp_path, backend_name="ibm_free"
    )
    assert record["execution"]["initial_layout"] == [126, 125]


def test_predict_rejects_extended_shots_before_any_network(
    session: Session, fake_sdk: Any, tmp_path: Path
) -> None:
    with pytest.raises(PlanNotAllowedError, match="8192 shots"):
        predict(session, EXPERIMENTS["ghz8"], shots=8192, out_dir=tmp_path)
    assert fake_sdk.service_calls == []
    assert list(tmp_path.iterdir()) == []


def test_predict_fails_without_calibration(session: Session, fake_sdk: Any, tmp_path: Path) -> None:
    for backend in fake_sdk.service_obj.backend_list:
        backend.props = "none"
    with pytest.raises(ProviderError, match="no publica calibración"):
        predict(session, EXPERIMENTS["ghz8"], shots=1024, out_dir=tmp_path)
    assert list(tmp_path.iterdir()) == []


# --- CLI e informe ----------------------------------------------------------------------------


def _cli(argv: list[str], env: dict[str, str], session: Session) -> tuple[int, str]:
    out = io.StringIO()
    code = main(argv, environ=env, factory=lambda _env: session, stdout=out)
    return code, out.getvalue()


def test_cli_predict_writes_record_report_and_summary(
    session: Session, ibm_env: dict[str, str], tmp_path: Path, candidate: HardwareExperiment
) -> None:
    summary = tmp_path / "summary.md"
    outputs = tmp_path / "outputs.txt"
    env = {**ibm_env, "GITHUB_STEP_SUMMARY": str(summary), "GITHUB_OUTPUT": str(outputs)}
    argv = ["--summary", "predict", "--experiment", candidate.key, "--shots", "1024"]
    code, out = _cli([*argv, "--out", str(tmp_path / "runs")], env, session)
    assert code == 0
    (path,) = (tmp_path / "runs").glob("noise-prediction-*.json")
    assert path.with_suffix(".md").exists()
    assert "ghz9: pass — P(ideal) = " in out
    assert "(simulated)" in out
    assert ibm_env["IBM_QUANTUM_API_KEY"] not in out + path.read_text(encoding="utf-8")
    assert load_prediction(path)["execution"]["stage_approved"] is False
    text = summary.read_text(encoding="utf-8")
    assert "predicción con ruido · `ghz9`" in text
    assert "no se envió ningún job" in text
    assert "candidato de 9 qubits, aún no aprobado para enviar (solo predict)" in text
    assert f"record={path}" in outputs.read_text(encoding="utf-8")


def test_cli_predict_rejects_backend_names(
    session: Session, ibm_env: dict[str, str], tmp_path: Path
) -> None:
    with pytest.raises(SystemExit):
        _cli(["predict", "--experiment", "ghz8", "--backend", "x$(id)"], ibm_env, session)


def test_report_marks_everything_as_simulated(session: Session, tmp_path: Path) -> None:
    record, path = predict(session, EXPERIMENTS["ghz8"], shots=4096, out_dir=tmp_path)
    report = render_prediction_report(loads_noise_prediction(path.read_text(encoding="utf-8")))
    assert report.startswith("# Predicción con ruido: `ghz8` (ghz.v1)")
    assert "no una medida en hardware" in report
    assert "No se envió ningún job ni se gastó cuota" in report
    assert "Veredicto predicho: **pass**" in report
    assert "resultados más, todos en el registro JSON" in report  # 256 resultados, 16 visibles
    assert "| `cz` | [119, 120] |" in report
    assert "## Selección de backend y layout" in report
    assert "tiende a ser optimista" in report
    assert "etapa aprobada de 8 qubits (se puede enviar)" in report
    summary = render_prediction_summary(record)
    assert "`ghz8` (8 qubits): `pass`" in summary


def test_report_of_an_approved_stage(session: Session, tmp_path: Path) -> None:
    record, _ = predict(
        session, EXPERIMENTS["bell"], shots=256, out_dir=tmp_path, backend_name="ibm_free"
    )
    record["model"]["notes"] = ["nota de prueba"]
    record["calibration"]["gates"] = []
    report = render_prediction_report(record)
    assert "etapa aprobada de 5 qubits (se puede enviar)" in report
    assert "Nota del modelo: nota de prueba" in report
    assert "| Puerta |" not in report


def test_props_fixture_is_ibm_shaped(fake_props: Props) -> None:
    data: Mapping[str, Any] = fake_props(2)
    assert {"qubits", "gates", "last_update_date"} <= set(data)


def test_predict_ecdlp_toy_with_the_real_transpiler(
    session: Session, fake_sdk: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Las familias del veredicto de ``ecdlp_toy`` (#91) se predicen sin enviar nada. Sus
    ``mcx`` no tienen calibración, así que aquí se transpilan de verdad, con la pasarela real, a
    ``cz``, ``sx``, ``x`` y ``rz`` sobre la cadena que calibra :func:`fake_properties`. Sin
    r = 2 ni r = 5 (unas 550 ``cz``, ~10 s de simulación con ruido por circuito)."""
    providers = pytest.importorskip("qiskit.providers.fake_provider")
    transpiler = pytest.importorskip("qiskit.transpiler")
    chain = providers.GenericBackendV2(
        num_qubits=127,
        basis_gates=["cz", "sx", "x", "rz"],
        coupling_map=transpiler.CouplingMap.from_line(127),
        seed=0,
    )
    sdk = QiskitIBMSdk()
    layouts: list[tuple[int, ...] | None] = []

    def transpile(circuit: Any, _backend: Any, initial_layout: Any = None) -> Any:
        layouts.append(None if initial_layout is None else tuple(initial_layout))
        return sdk.transpile(circuit, chain, initial_layout)

    monkeypatch.setattr(fake_sdk, "transpile", transpile)
    families = [f for f in _ECDLP_FAMILIES if f.verdict]
    experiment = _ecdlp("ecdlp_toy", families, PREDICTABLE["ecdlp_toy"].description)
    assert [f.label for f in families] == ["r3_t2", "r4_t2"]
    record, path = predict(
        session, experiment, shots=4096, out_dir=tmp_path, backend_name="ibm_free"
    )
    assert fake_sdk.samplers == []
    assert load_prediction(path) == record
    assert record["execution"]["stage_approved"] is True
    assert record["execution"]["max_qubits"] == 8
    assert record["experiment_id"] == "ecdlp_toy.v1"
    assert [c["num_qubits"] for c in record["circuits"]] == [6] * 5
    initial = record["execution"]["initial_layout"]
    assert layouts[-4:] == [tuple(initial)] * 4  # el elegido se impone a los demás circuitos
    assert record["layout_selection"]["chosen"]["layout"] == initial
    assert all(set(c["ops"]) <= {"cz", "sx", "x", "rz", "measure"} for c in record["circuits"])
    for circuit in record["circuits"]:
        assert circuit["predicted"]["validation"]["verdict"]["status"] == "pass"
    analysis = record["analysis"]
    assert analysis["verdict"]["status"] == "pass"
    metrics = analysis["metrics"]
    for family in ("r3_t2", "r4_t2"):
        assert 0.3 < metrics[f"{family}_visibility"] < 1.0
        assert metrics[f"{family}_in_verdict"] == 1.0
    summary = render_prediction_summary(record)
    assert "Veredicto predicho del experimento: `pass` — r3_t2: P = " in summary
    assert "etapa aprobada de 8 qubits (se puede enviar)" in render_prediction_report(record)
