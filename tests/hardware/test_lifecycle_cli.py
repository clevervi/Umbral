"""Ciclo de vida del job y CLI ``umbral qpu`` con un doble del SDK (#85, #96).

Todo el flujo corre sin red: proveedor IBM real sobre el doble ``FakeSdk``, reloj y espera
simulados. Se comprueba la persistencia temprana del ID, los timeouts, la recuperación con solo
el ID, los lotes de varios circuitos en un job, los códigos de salida y que ningún secreto llega
a disco o a la salida.
"""

from __future__ import annotations

import copy
import dataclasses
import io
import itertools
import json
import math
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from umbral.__main__ import main as umbral_main
from umbral.core.hardware import (
    BackendSelectionError,
    PlanNotAllowedError,
    ProviderError,
    QuotaError,
)
from umbral.core.hardware_record import HardwareRunValidationError, dumps_hardware_run
from umbral.engines.ir import CircuitBuilder
from umbral.hardware import lifecycle
from umbral.hardware.cli import CONFIRMATION, main
from umbral.hardware.cost import estimate_job
from umbral.hardware.experiments import (
    EXPERIMENTS,
    PREDICTABLE,
    BatchCircuit,
    HardwareExperiment,
    get_experiment,
    reference_probabilities,
)
from umbral.hardware.ibm import ADAPTER_VERSION, IBMQuantumProvider
from umbral.hardware.lifecycle import (
    Session,
    collect,
    experiment_for,
    job_tags,
    load_record,
    new_record,
    parse_tags,
    recover,
    save_record,
    submit,
)
from umbral.hardware.limits import MAX_CIRCUITS, MAX_EXECUTIONS_PER_JOB, MAX_JOB_TAGS
from umbral.hardware.readout import (
    MITIGATION_CHOICES,
    AssignmentMatrix,
    balanced_preparations,
)
from umbral.hardware.report import render_report, render_summary
from umbral.hardware.validation import validate_ghz
from umbral.research.entanglement import ghz_circuit, ideal_distribution

API_KEY = "fake-api-key-0123456789abcdef"
CRN = "crn:v1:bluemix:public:quantum-computing:us-east:a/acc0123:inst-4567-89ab::"


class Clock:
    """Reloj y espera simulados: ``sleep`` avanza ``monotonic``."""

    def __init__(self) -> None:
        self.now = 0.0
        self.sleeps: list[float] = []

    def stamp(self) -> str:
        return f"2026-12-10T12:{int(self.now) // 60 % 60:02d}:{int(self.now) % 60:02d}Z"

    def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.now += seconds

    def monotonic(self) -> float:
        return self.now


@pytest.fixture
def clock() -> Clock:
    return Clock()


@pytest.fixture
def factory(fake_sdk: Any, clock: Clock) -> Callable[[Any], Session]:
    def build(environ: Any) -> Session:
        provider = IBMQuantumProvider(environ=environ, sdk=fake_sdk, clock=clock.stamp)
        return Session(
            provider=provider,
            adapter_version=ADAPTER_VERSION,
            execution_options=provider.execution_options(),
            commit="abc1234",
            clock=clock.stamp,
            sleep=clock.sleep,
            monotonic=clock.monotonic,
        )

    return build


def _session(factory: Callable[[Any], Session], env: dict[str, str]) -> Session:
    return factory(env)


def _cli(
    argv: list[str], env: dict[str, str], factory: Callable[[Any], Session]
) -> tuple[int, str]:
    out = io.StringIO()
    code = main(argv, environ=env, factory=factory, stdout=out)
    return code, out.getvalue()


# --- Registro y etiquetas ---------------------------------------------------------------------


def test_new_record_is_prepared_and_offline(
    factory: Callable[[Any], Session], ibm_env: dict[str, str], fake_sdk: Any, tmp_path: Path
) -> None:
    session = _session(factory, ibm_env)
    record = new_record(get_experiment("ghz3"), shots=512, session=session)
    path = save_record(record, tmp_path / "r.json")
    loaded = load_record(path)
    assert loaded["status"] == "prepared"
    assert loaded["schema_version"] == "2"
    (circuit,) = loaded["circuits"]
    assert circuit["name"] == "ghz3"
    assert circuit["reference"]["probabilities"] == pytest.approx(ideal_distribution(3))
    assert circuit["result"] is None
    assert loaded["execution"]["max_circuits"] == MAX_CIRCUITS == 48
    assert loaded["execution"]["initial_layout"] is None
    assert loaded["analysis"] is None
    assert loaded["cost_estimate"] == estimate_job(1, 512).to_dict()
    assert loaded["software"]["adapter"] == ADAPTER_VERSION
    assert loaded["software"]["commit"] == "abc1234"
    assert loaded["execution"]["options"]["twirling"] is False
    assert fake_sdk.service_calls == []


def test_save_record_is_atomic(
    factory: Callable[[Any], Session], ibm_env: dict[str, str], tmp_path: Path
) -> None:
    record = new_record(get_experiment("bell"), shots=256, session=_session(factory, ibm_env))
    path = save_record(record, tmp_path / "r.json")
    before = path.read_text(encoding="utf-8")
    record["backend"] = {"name": "x", "num_qubits": 5, "version": None,
                         "processor_type": None, "simulator": True}  # fmt: skip
    with pytest.raises(HardwareRunValidationError):
        save_record(record, path)
    assert path.read_text(encoding="utf-8") == before
    assert [p.name for p in tmp_path.iterdir()] == ["r.json"]


def test_tags_round_trip() -> None:
    record = {
        "run_id": "0193-abcd-7000",
        "execution": {"shots": 1024, "initial_layout": [12, 11, 10]},
        "backend": {"name": "ibm_free"},
        "circuits": [{"layout": [12, 11]}, {"layout": [13, 11, 10]}],
        "job": None,
    }
    tags = job_tags(record, get_experiment("ghz_sizes"))
    assert parse_tags(tags) == {  # [13, 11, 10] no es prefijo de init: sin la opción prefix
        "run": "0193-abcd-7000",
        "exp": "ghz_sizes",
        "shots": "1024",
        "backend": "ibm_free",
        "init": "12.11.10",
        "qubits": "10.11.12.13",
    }
    assert parse_tags(["otro-run-x", "umbral", "umbral-", "umbral-run"]) == {}


def test_experiment_for_rejects_unknown_params(
    factory: Callable[[Any], Session], ibm_env: dict[str, str]
) -> None:
    record = new_record(get_experiment("bell"), shots=256, session=_session(factory, ibm_env))
    assert experiment_for(record) is EXPERIMENTS["bell"]
    record["params"] = {"n": 4}
    with pytest.raises(ValueError, match="lista cerrada"):
        experiment_for(record)
    record["params"] = {"n": 2}
    record["circuits"][0]["name"] = "otro"
    with pytest.raises(ValueError, match="define"):
        experiment_for(record)


# --- Envío y espera ---------------------------------------------------------------------------


def test_job_id_is_persisted_before_any_poll(
    factory: Callable[[Any], Session], ibm_env: dict[str, str], fake_sdk: Any, tmp_path: Path
) -> None:
    seen: list[str] = []
    record, path = submit(
        _session(factory, ibm_env),
        get_experiment("bell"),
        shots=1024,
        out_dir=tmp_path,
        on_submitted=lambda handle: seen.append(handle.job_id),
    )
    on_disk = load_record(path)
    assert seen == ["job-001"]
    assert on_disk["status"] == "submitted"
    assert on_disk["job"]["id"] == "job-001"
    assert on_disk["backend"]["name"] == "ibm_busy"  # mejor calibración (no cola)
    assert on_disk["circuits"][0]["layout"] == [126, 125]
    assert on_disk["execution"]["initial_layout"] == [126, 125]
    assert on_disk["layout_selection"]["chosen"]["backend"] == "ibm_busy"
    assert on_disk["layout_selection"]["chosen"]["layout"] == [126, 125]
    assert len(on_disk["layout_selection"]["discarded"]) >= 1
    assert on_disk["provider"]["plan"] == "open"
    assert "umbral-exp-bell" in on_disk["job"]["tags"]
    assert fake_sdk.service_obj.jobs["job-001"].status_calls == 0
    assert record == on_disk


def test_unsaved_submission_still_reports_job_id(
    factory: Callable[[Any], Session],
    ibm_env: dict[str, str],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls = {"n": 0}
    original = lifecycle.save_record

    def flaky(record: Any, path: Path) -> Path:
        calls["n"] += 1
        if calls["n"] == 4:  # el guardado posterior al envío
            raise OSError("disco lleno")
        return original(record, path)

    monkeypatch.setattr(lifecycle, "save_record", flaky)
    with pytest.raises(ProviderError, match="recover --job-id job-001"):
        submit(_session(factory, ibm_env), get_experiment("bell"), shots=256, out_dir=tmp_path)


def test_full_flow_is_hardware_measured(
    factory: Callable[[Any], Session], ibm_env: dict[str, str], clock: Clock, tmp_path: Path
) -> None:
    session = _session(factory, ibm_env)
    _, path = submit(session, get_experiment("bell"), shots=1024, out_dir=tmp_path)
    record = collect(session, path, timeout_s=600, poll_interval_s=10)
    assert record["status"] == "done"
    assert record["evidence"]["class"] == "hardware_measured"
    assert all(record["evidence"]["checks"].values())
    (circuit,) = record["circuits"]
    assert circuit["result"]["counts"] == {"00": 500, "11": 480, "01": 30, "10": 14}
    assert circuit["validation"]["verdict"]["status"] == "pass"
    assert record["analysis"] is None
    assert record["calibration"]["qubits"]["126"]["t1_s"] > 0
    assert record["job"]["qpu_seconds"] == 2.0
    assert record["cost_estimate"]["seconds"] == 2.3584  # estimado antes; facturado: 2 s
    assert clock.sleeps == [10, 10]
    assert load_record(path) == record


def test_full_flow_records_the_complete_job_calibration(
    factory: Callable[[Any], Session],
    ibm_env: dict[str, str],
    fake_sdk: Any,
    fakes: Any,
    tmp_path: Path,
) -> None:
    """#140: el registro guarda la calibración del job con el contrato de las predicciones."""
    fake_sdk.job_kwargs = {"properties": fakes.full_properties(127)}
    session = _session(factory, ibm_env)
    _, path = submit(session, get_experiment("bell"), shots=1024, out_dir=tmp_path)
    record = collect(session, path, timeout_s=600, poll_interval_s=10)
    calibration = record["calibration"]
    assert calibration["format"] == "noise_calibration.v1"
    assert calibration["backend"] == record["backend"]["name"]
    assert set(calibration["qubits"]) == {"125", "126"}
    assert calibration["qubits"]["125"]["prob_meas0_prep1"] == 0.03
    assert calibration["two_qubit_gate_errors"]["cz_125_126"] == 4e-3
    assert load_record(path) == record


def test_submit_checks_the_estimate_before_listing_backends(
    factory: Callable[[Any], Session], ibm_env: dict[str, str], fake_sdk: Any, tmp_path: Path
) -> None:
    fake_sdk.service_obj.usage_data["usage_remaining_seconds"] = 62  # 2 s sobre la reserva
    session = _session(factory, ibm_env)
    with pytest.raises(QuotaError, match="no cabe en la cuota restante") as info:
        submit(session, get_experiment("ghz_sizes"), shots=1024, out_dir=tmp_path)
    assert info.value.exit_code == 4
    assert fake_sdk.samplers == []
    assert fake_sdk.service_obj.backends_calls == []
    (path,) = tmp_path.glob("*.json")
    record = load_record(path)
    assert record["status"] == "prepared"
    assert record["provider"]["usage_remaining_seconds"] == 62
    assert record["cost_estimate"] == estimate_job(3, 1024).to_dict()


def test_wait_timeout_leaves_job_pending(
    factory: Callable[[Any], Session],
    ibm_env: dict[str, str],
    fake_sdk: Any,
    clock: Clock,
    tmp_path: Path,
) -> None:
    fake_sdk.job_kwargs = {"statuses": ["QUEUED"], "usage": {}, "timestamps": {"created": "t"}}
    session = _session(factory, ibm_env)
    _, path = submit(session, get_experiment("ghz3"), shots=256, out_dir=tmp_path)
    record = collect(session, path, timeout_s=25, poll_interval_s=10)
    assert record["status"] == "queued"
    assert record["circuits"][0]["result"] is None
    assert record["evidence"] == {"class": "unverified", "checks": None}
    assert clock.sleeps == [10, 10, 5]
    assert load_record(path)["status"] == "queued"


def test_unknown_provider_state_is_an_explicit_error(
    factory: Callable[[Any], Session], ibm_env: dict[str, str], fake_sdk: Any, tmp_path: Path
) -> None:
    fake_sdk.job_kwargs = {"statuses": ["PAUSED"]}
    session = _session(factory, ibm_env)
    _, path = submit(session, get_experiment("bell"), shots=256, out_dir=tmp_path)
    with pytest.raises(ProviderError, match="PAUSED"):
        collect(session, path, timeout_s=60)
    assert load_record(path)["status"] == "submitted"


def test_backend_choice(
    factory: Callable[[Any], Session], ibm_env: dict[str, str], tmp_path: Path
) -> None:
    session = _session(factory, ibm_env)
    record, _ = submit(
        session, get_experiment("bell"), shots=256, out_dir=tmp_path, backend_name="ibm_small"
    )
    assert record["backend"]["name"] == "ibm_small"
    assert record["layout_selection"]["chosen"]["backend"] == "ibm_small"
    with pytest.raises(BackendSelectionError, match="ibm_free"):
        submit(session, get_experiment("bell"), shots=256, out_dir=tmp_path, backend_name="x")


def test_no_backend_with_enough_qubits(
    factory: Callable[[Any], Session], ibm_env: dict[str, str], fake_sdk: Any, tmp_path: Path
) -> None:
    fake_sdk.service_obj.backend_list = []
    with pytest.raises(BackendSelectionError, match="no hay backends"):
        submit(_session(factory, ibm_env), get_experiment("ghz5"), shots=256, out_dir=tmp_path)
    assert fake_sdk.samplers == []


# --- Recuperación -----------------------------------------------------------------------------


def test_recover_with_only_the_job_id(
    factory: Callable[[Any], Session], ibm_env: dict[str, str], fake_sdk: Any, tmp_path: Path
) -> None:
    fake_sdk.counts_le = {"00": 256, "11": 256}
    session = _session(factory, ibm_env)
    submitted, path = submit(session, get_experiment("bell"), shots=512, out_dir=tmp_path)
    path.unlink()  # se perdió el artefacto
    record, new_path = recover(
        _session(factory, ibm_env), "job-001", out_dir=tmp_path / "rec", timeout_s=600
    )
    assert record["run_id"] == submitted["run_id"]
    assert record["execution"]["shots"] == 512
    assert record["execution"]["initial_layout"] == [126, 125]
    assert record["circuits"][0]["layout"] == [126, 125]  # opción prefix: sin enrutado
    assert record["circuits"][0]["transpiled_qasm3"] is None
    assert record["calibration"]["qubits"].keys() == {"125", "126"}  # qubits de las etiquetas
    assert record["status"] == "done"
    assert record["evidence"]["class"] == "hardware_measured"
    assert load_record(new_path) == record


def test_recover_job_sent_with_v1_tags(
    factory: Callable[[Any], Session],
    ibm_env: dict[str, str],
    fake_sdk: Any,
    fakes: Any,
    tmp_path: Path,
) -> None:
    """Un job enviado antes del registro v2 solo lleva ``layout`` (el del único circuito)."""
    backend = fake_sdk.service_obj.backend_list[2]
    tags = ["umbral", "umbral-run-r1", "umbral-exp-bell", "umbral-shots-1024",
            f"umbral-backend-{backend.name}", "umbral-layout-3.4"]  # fmt: skip
    fake_sdk.service_obj.jobs["old"] = fakes.FakeJob(
        "old", backend, tags=tags, statuses=["DONE"], counts_le=[{"00": 600, "11": 424}]
    )
    record, _ = recover(_session(factory, ibm_env), "old", out_dir=tmp_path, timeout_s=0)
    assert record["schema_version"] == "2"
    assert record["circuits"][0]["layout"] == [3, 4]
    assert record["execution"]["initial_layout"] is None
    assert record["calibration"]["qubits"].keys() == {"3", "4"}
    assert record["evidence"]["class"] == "hardware_measured"


# --- Lotes de varios circuitos (#96) ----------------------------------------------------------

_FREE: dict[str, Any] = {"backend_name": "ibm_free"}  # 127 qubits: cabe el layout 10…14
_SIZES_COUNTS_LE = [
    {"00": 500, "11": 480, "01": 30, "10": 14},
    {"000": 470, "111": 460, "100": 94},
    {"00000": 400, "11111": 380, "10000": 244},
]


def test_batch_is_one_job_with_a_shared_layout(
    factory: Callable[[Any], Session], ibm_env: dict[str, str], fake_sdk: Any, tmp_path: Path
) -> None:
    record, path = submit(
        _session(factory, ibm_env),
        get_experiment("ghz_sizes"),
        shots=1024,
        out_dir=tmp_path,
        backend_name="ibm_free",
    )
    # El más ancho evalúa candidatos por calibración; el ganador se impone a los demás.
    chosen = (126, 125, 124, 123, 122)
    assert fake_sdk.transpile_calls[-2:] == [
        {"circuit": "bell", "initial_layout": chosen[:2]},
        {"circuit": "ghz3", "initial_layout": chosen[:3]},
    ]
    (sampler,) = fake_sdk.samplers
    assert [pub.name for pub in sampler.runs[0]["pubs"]] == ["bell", "ghz3", "ghz5"]
    assert sampler.runs[0]["shots"] == 1024
    assert sampler.options.max_execution_time == 30  # tope del job completo
    assert record["execution"]["initial_layout"] == list(chosen)
    assert record["layout_selection"]["chosen"]["layout"] == list(chosen)
    assert [c["layout"] for c in record["circuits"]] == [
        list(chosen[:2]),
        list(chosen[:3]),
        list(chosen),
    ]
    tags = parse_tags(record["job"]["tags"])
    assert tags["exp"] == "ghz_sizes"
    assert tags["init"] == "126.125.124.123.122"
    assert tags["qubits"] == "122.123.124.125.126"
    assert tags["opt"] == "prefix"  # sin m3
    assert len(record["job"]["tags"]) == 8
    assert record["readout_mitigation"] is None
    assert len(fake_sdk.service_obj.jobs) == 1
    assert load_record(path) == record


def test_batch_needs_the_initial_layout_to_share_it(
    factory: Callable[[Any], Session],
    ibm_env: dict[str, str],
    fake_sdk: Any,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Sin layout inicial del proveedor no se puede compartir: se aborta antes de enviar."""
    original = fake_sdk.transpile

    def without_initial(circuit: Any, backend: Any, initial_layout: Any = None) -> Any:
        return dataclasses.replace(original(circuit, backend, initial_layout), initial_layout=())

    monkeypatch.setattr(fake_sdk, "transpile", without_initial)
    session = _session(factory, ibm_env)
    with pytest.raises(ProviderError, match="layout inicial"):
        submit(session, get_experiment("ghz_sizes"), shots=256, out_dir=tmp_path, **_FREE)
    assert fake_sdk.samplers == []
    record, _ = submit(session, get_experiment("bell"), shots=256, out_dir=tmp_path)
    assert record["execution"]["initial_layout"] is None  # un solo circuito: no hace falta


def test_batch_with_n_pubs_gives_n_validated_results(
    factory: Callable[[Any], Session], ibm_env: dict[str, str], fake_sdk: Any, tmp_path: Path
) -> None:
    fake_sdk.counts_le = _SIZES_COUNTS_LE
    session = _session(factory, ibm_env)
    _, path = submit(session, get_experiment("ghz_sizes"), shots=1024, out_dir=tmp_path, **_FREE)
    record = collect(session, path, timeout_s=600, poll_interval_s=10)
    assert record["evidence"]["class"] == "hardware_measured"
    counts = [c["result"]["counts"] for c in record["circuits"]]
    assert counts == [
        {"00": 500, "11": 480, "10": 30, "01": 14},
        {"000": 470, "111": 460, "001": 94},
        {"00000": 400, "11111": 380, "00001": 244},
    ]
    statuses = [c["validation"]["verdict"]["status"] for c in record["circuits"]]
    assert statuses == ["pass", "pass", "pass"]
    assert record["calibration"]["qubits"].keys() == {"122", "123", "124", "125", "126"}
    assert load_record(path) == record


def test_batch_result_count_mismatch_is_an_error(
    factory: Callable[[Any], Session], ibm_env: dict[str, str], fake_sdk: Any, tmp_path: Path
) -> None:
    fake_sdk.counts_le = _SIZES_COUNTS_LE[:2]
    session = _session(factory, ibm_env)
    _, path = submit(session, get_experiment("ghz_sizes"), shots=1024, out_dir=tmp_path, **_FREE)
    with pytest.raises(ProviderError, match="2 resultados para 3 circuitos"):
        collect(session, path, timeout_s=600)
    stored = load_record(path)
    assert all(c["result"] is None for c in stored["circuits"])
    assert stored["evidence"]["class"] == "unverified"


def test_batch_recover_rebuilds_every_circuit(
    factory: Callable[[Any], Session], ibm_env: dict[str, str], fake_sdk: Any, tmp_path: Path
) -> None:
    fake_sdk.counts_le = _SIZES_COUNTS_LE
    session = _session(factory, ibm_env)
    submitted, path = submit(
        session, get_experiment("ghz_sizes"), shots=1024, out_dir=tmp_path, **_FREE
    )
    path.unlink()  # se perdió el artefacto
    record, _ = recover(
        _session(factory, ibm_env), "job-001", out_dir=tmp_path / "rec", timeout_s=600
    )
    assert record["run_id"] == submitted["run_id"]
    assert [c["name"] for c in record["circuits"]] == ["bell", "ghz3", "ghz5"]
    assert record["execution"]["initial_layout"] == [126, 125, 124, 123, 122]
    assert [c["layout"] for c in record["circuits"]] == [
        [126, 125],
        [126, 125, 124],
        [126, 125, 124, 123, 122],
    ]
    assert all(c["validation"] is not None for c in record["circuits"])
    assert record["evidence"]["class"] == "hardware_measured"


# --- Mitigación de lectura M3 en el mismo job (#101) -------------------------------------------

# Error de lectura conocido por qubit físico (la selección por calibración elige 126, 125, …).
_READOUT = {
    126: AssignmentMatrix(31 / 32, 15 / 16),
    125: AssignmentMatrix(15 / 16, 7 / 8),
    124: AssignmentMatrix(1.0, 3 / 4),
    123: AssignmentMatrix(63 / 64, 31 / 32),
    122: AssignmentMatrix(15 / 16, 15 / 16),
    121: AssignmentMatrix(31 / 32, 7 / 8),
    120: AssignmentMatrix(63 / 64, 15 / 16),
    119: AssignmentMatrix(15 / 16, 31 / 32),
}
_M3: dict[str, Any] = {"backend_name": "ibm_free", "mitigation": "m3"}


def _noisy_counts(
    readout: dict[int, AssignmentMatrix],
) -> Callable[[Any, int | None], dict[str, int]]:
    """Cuentas (little-endian, como el SDK) de cada PUB con el error de lectura dado."""

    def counts(circuit: Any, shots: int | None) -> dict[str, int]:
        total = shots or 1024
        measured: dict[str, float] = {
            "".join(bits): 0.0 for bits in itertools.product("01", repeat=circuit.num_clbits)
        }
        measured |= reference_probabilities(circuit)
        # m3_cal_* mide los qubits físicos ordenados de menor a mayor; el experimento, 126 - k.
        if circuit.name.startswith("m3_cal_"):
            qubits = [126 - circuit.num_clbits + 1 + k for k in range(circuit.num_clbits)]
        else:
            qubits = [126 - k for k in range(circuit.num_clbits)]
        for k, phys in enumerate(qubits):  # error de lectura del bit k, qubit a qubit
            m = readout[phys].matrix()
            measured = {
                key: sum(
                    m[int(key[k]), b] * measured[key[:k] + str(b) + key[k + 1 :]] for b in (0, 1)
                )
                for key in measured
            }
        floors = {k: math.floor(p * total) for k, p in measured.items()}
        rest = total - sum(floors.values())
        for key in sorted(measured, key=lambda k: floors[k] - measured[k] * total)[:rest]:
            floors[key] += 1
        return {k[::-1]: v for k, v in floors.items() if v}

    return counts


def _m3_submit(
    factory: Callable[[Any], Session], ibm_env: dict[str, str], tmp_path: Path
) -> tuple[Session, dict[str, Any], Path]:
    session = _session(factory, ibm_env)
    record, path = submit(session, get_experiment("ghz_sizes"), shots=1024, out_dir=tmp_path, **_M3)
    return session, record, path


def test_m3_calibration_travels_in_the_same_job(
    factory: Callable[[Any], Session], ibm_env: dict[str, str], fake_sdk: Any, tmp_path: Path
) -> None:
    _, record, path = _m3_submit(factory, ibm_env, tmp_path)
    (sampler,) = fake_sdk.samplers
    names = [pub.name for pub in sampler.runs[0]["pubs"]]
    assert names == ["bell", "ghz3", "ghz5", *(f"m3_cal_{i}" for i in range(8))]
    calibration_calls = [c for c in fake_sdk.transpile_calls if c["circuit"].startswith("m3_")]
    assert {tuple(c["initial_layout"]) for c in calibration_calls} == {(122, 123, 124, 125, 126)}
    readout = record["readout_mitigation"]
    assert readout["qubits"] == [122, 123, 124, 125, 126]
    assert [c["prepared"] for c in readout["circuits"]] == list(balanced_preparations(5))
    assert record["cost_estimate"] == estimate_job(11, 1024).to_dict()
    tags = parse_tags(record["job"]["tags"])
    assert tags["opt"] == "prefix.m3"
    assert len(record["job"]["tags"]) == 8  # el máximo de IBM (run 48614930718)
    assert len(fake_sdk.service_obj.jobs) == 1  # la calibración no añade jobs
    assert load_record(path) == record


def test_m3_mitigates_each_circuit_next_to_the_raw_counts(
    factory: Callable[[Any], Session], ibm_env: dict[str, str], fake_sdk: Any, tmp_path: Path
) -> None:
    fake_sdk.counts_fn = _noisy_counts(_READOUT)
    session, _, path = _m3_submit(factory, ibm_env, tmp_path)
    record = collect(session, path, timeout_s=600, poll_interval_s=10)
    assert record["evidence"]["class"] == "hardware_measured"
    readout = record["readout_mitigation"]
    assert readout["notes"] == []
    for item in readout["assignment"]:
        expected = _READOUT[item["qubit"]]
        assert item["p0_given_0"] == pytest.approx(expected.p0_given_0, abs=2e-3)
        assert item["p1_given_1"] == pytest.approx(expected.p1_given_1, abs=2e-3)
    for circuit in record["circuits"]:
        mitigated = circuit["mitigated"]
        raw = circuit["validation"]["metrics"]
        assert mitigated["evidence_class"] == "hardware_mitigated"
        assert raw["p_ideal"] < 0.9  # la validación sigue usando las cuentas en bruto
        assert mitigated["metrics"]["p_ideal"] == pytest.approx(1.0, abs=0.02)
        assert mitigated["metrics"]["tvd"] < raw["tvd"]
        assert sum(mitigated["quasi_probabilities"].values()) == pytest.approx(1.0)
    assert load_record(path) == record


def test_m3_recover_rebuilds_the_calibration(
    factory: Callable[[Any], Session], ibm_env: dict[str, str], fake_sdk: Any, tmp_path: Path
) -> None:
    fake_sdk.counts_fn = _noisy_counts(_READOUT)
    _, submitted, path = _m3_submit(factory, ibm_env, tmp_path)
    path.unlink()
    record, _ = recover(
        _session(factory, ibm_env), "job-001", out_dir=tmp_path / "rec", timeout_s=600
    )
    assert record["readout_mitigation"]["qubits"] == [122, 123, 124, 125, 126]
    assert record["cost_estimate"] == submitted["cost_estimate"]
    assert all(c["mitigated"] is not None for c in record["circuits"])


def test_m3_without_final_layouts_keeps_raw_counts_only(
    factory: Callable[[Any], Session], ibm_env: dict[str, str], fake_sdk: Any, tmp_path: Path
) -> None:
    fake_sdk.counts_fn = _noisy_counts(_READOUT)
    _m3_submit(factory, ibm_env, tmp_path)
    tags = fake_sdk.service_obj.jobs["job-001"].tags
    tags[tags.index("umbral-opt-prefix.m3")] = "umbral-opt-m3"
    record, path = recover(
        _session(factory, ibm_env), "job-001", out_dir=tmp_path / "rec", timeout_s=600
    )
    assert all(c["layout"] is None and c["mitigated"] is None for c in record["circuits"])
    assert record["readout_mitigation"]["assignment"] is not None
    assert all("sin layout final" in note for note in record["readout_mitigation"]["notes"])
    assert record["evidence"]["class"] == "hardware_measured"
    assert load_record(path) == record


def test_m3_faulty_readout_is_noted_not_mitigated(
    factory: Callable[[Any], Session], ibm_env: dict[str, str], fake_sdk: Any, tmp_path: Path
) -> None:
    fake_sdk.counts_fn = _noisy_counts({**_READOUT, 125: AssignmentMatrix(3 / 8, 1 / 2)})
    session, _, path = _m3_submit(factory, ibm_env, tmp_path)
    record = collect(session, path, timeout_s=600, poll_interval_s=10)
    assert all(c["mitigated"] is None for c in record["circuits"])
    assert all("defectuosa" in note for note in record["readout_mitigation"]["notes"])


def test_m3_unusable_calibration_is_noted(
    factory: Callable[[Any], Session],
    ibm_env: dict[str, str],
    fake_sdk: Any,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def unusable(*_: Any) -> Any:
        raise ValueError("sin disparos")

    monkeypatch.setattr(lifecycle, "assignment_matrices", unusable)
    fake_sdk.counts_fn = _noisy_counts(_READOUT)
    session, _, path = _m3_submit(factory, ibm_env, tmp_path)
    record = collect(session, path, timeout_s=600, poll_interval_s=10)
    readout = record["readout_mitigation"]
    assert readout["assignment"] is None
    assert readout["notes"] == ["calibración no utilizable: sin disparos"]
    assert all(c["counts"] is not None for c in readout["circuits"])
    assert all(c["mitigated"] is None for c in record["circuits"])
    assert record["evidence"]["class"] == "hardware_measured"


def test_m3_defensive_cases_are_noted(
    factory: Callable[[Any], Session], ibm_env: dict[str, str], fake_sdk: Any, tmp_path: Path
) -> None:
    fake_sdk.counts_fn = _noisy_counts(_READOUT)
    session, _, path = _m3_submit(factory, ibm_env, tmp_path)
    collected = collect(session, path, timeout_s=600, poll_interval_s=10)
    experiment = get_experiment("ghz_sizes")
    calibration = [c["counts"] for c in collected["readout_mitigation"]["circuits"]]

    unknown = copy.deepcopy(collected)
    unknown["readout_mitigation"]["qubits"] = None
    lifecycle._apply_readout(unknown, experiment, calibration)  # pyright: ignore[reportPrivateUsage]
    assert unknown["readout_mitigation"]["notes"] == [
        "calibración no utilizable: no se saben los qubits físicos calibrados"
    ]

    moved = copy.deepcopy(collected)
    moved["circuits"][0]["layout"] = [20, 21]
    lifecycle._apply_readout(moved, experiment, calibration)  # pyright: ignore[reportPrivateUsage]
    (note,) = moved["readout_mitigation"]["notes"]
    assert note == "bell: no se mitiga: qubits [20, 21] sin calibrar"

    half = CircuitBuilder(2, 2, name="half").h(0).measure(0, 0).build()
    with pytest.raises(ValueError, match="no todos los bits clásicos se miden"):
        lifecycle._clbit_qubits(half)  # pyright: ignore[reportPrivateUsage]


def test_m3_result_count_includes_the_calibration(
    factory: Callable[[Any], Session], ibm_env: dict[str, str], fake_sdk: Any, tmp_path: Path
) -> None:
    fake_sdk.counts_le = _SIZES_COUNTS_LE
    session, _, path = _m3_submit(factory, ibm_env, tmp_path)
    with pytest.raises(ProviderError, match="3 resultados para 11 circuitos"):
        collect(session, path, timeout_s=600)


def test_m3_calibration_must_measure_the_calibrated_qubits(
    factory: Callable[[Any], Session],
    ibm_env: dict[str, str],
    fake_sdk: Any,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    original = fake_sdk.transpile

    def rerouted(circuit: Any, backend: Any, initial_layout: Any = None) -> Any:
        compiled = original(circuit, backend, initial_layout)
        if circuit.name.startswith("m3_cal_"):
            return dataclasses.replace(compiled, layout=tuple(reversed(compiled.layout)))
        return compiled

    monkeypatch.setattr(fake_sdk, "transpile", rerouted)
    with pytest.raises(ProviderError, match="mide"):
        _m3_submit(factory, ibm_env, tmp_path)
    assert fake_sdk.samplers == []


def test_m3_options_are_validated(
    factory: Callable[[Any], Session], ibm_env: dict[str, str], fake_sdk: Any, tmp_path: Path
) -> None:
    with pytest.raises(ValueError, match="no admitida"):
        new_record(
            get_experiment("bell"), shots=1024, session=_session(factory, ibm_env), mitigation="zne"
        )
    _m3_submit(factory, ibm_env, tmp_path)
    job = fake_sdk.service_obj.jobs["job-001"]
    job.tags[job.tags.index("umbral-opt-prefix.m3")] = "umbral-opt-prefix.zne"
    with pytest.raises(ProviderError, match=r"opciones desconocidas: \['zne'\]"):
        recover(_session(factory, ibm_env), "job-001", out_dir=tmp_path / "rec", timeout_s=0)
    job.tags.remove("umbral-opt-prefix.zne")
    job.tags = [t for t in job.tags if not t.startswith("umbral-qubits-")] + ["umbral-opt-m3"]
    with pytest.raises(ProviderError, match="no sus qubits"):
        recover(_session(factory, ibm_env), "job-001", out_dir=tmp_path / "rec", timeout_s=0)


@pytest.mark.parametrize("mitigation", MITIGATION_CHOICES)
@pytest.mark.parametrize("key", sorted(PREDICTABLE))
def test_job_tags_fit_the_ibm_maximum(key: str, mitigation: str) -> None:
    experiment = PREDICTABLE[key]
    widest = max(c.num_qubits for c in experiment.circuits())
    initial = list(range(100, 100 + widest))
    record = {
        "run_id": "01a26131-90b5-7f3a-93e2-63093e1562a6",
        "execution": {"shots": 1024, "initial_layout": initial},
        "backend": {"name": "ibm_marrakesh"},
        "circuits": [{"layout": initial[: c.num_qubits]} for c in experiment.circuits()],
        "readout_mitigation": {"method": "m3"} if mitigation == "m3" else None,
        "job": None,
    }
    tags = job_tags(record, experiment)
    assert len(tags) == MAX_JOB_TAGS  # todas las opciones caben en una etiqueta
    options = parse_tags(tags)["opt"].split(".")
    assert options == (["prefix", "m3"] if mitigation == "m3" else ["prefix"])


# --- ghz_parity (#104): 28 circuitos y M3 en un job -------------------------------------------


@pytest.fixture
def approved_parity() -> HardwareExperiment:
    """``ghz_parity``, aprobado con la predicción del run 48702537154."""
    return EXPERIMENTS["ghz_parity"]


def test_a_candidate_cannot_be_submitted(
    factory: Callable[[Any], Session], ibm_env: dict[str, str], fake_sdk: Any, tmp_path: Path
) -> None:
    """Un experimento marcado ``candidate`` no se envía aunque su etapa esté aprobada."""
    candidate = dataclasses.replace(EXPERIMENTS["ghz_parity"], candidate=True)
    assert not candidate.approved
    session = _session(factory, ibm_env)
    with pytest.raises(PlanNotAllowedError, match="ghz_parity es candidato") as info:
        submit(session, candidate, shots=1024, out_dir=tmp_path)
    assert info.value.exit_code == 4
    assert fake_sdk.service_calls == []  # antes de cualquier red
    assert list(tmp_path.iterdir()) == []
    with pytest.raises(PlanNotAllowedError, match="es candidato"):
        new_record(candidate, shots=1024, session=session)


def test_ghz_parity_with_m3_gives_raw_verdict_and_mitigated_fidelity(
    factory: Callable[[Any], Session],
    ibm_env: dict[str, str],
    fake_sdk: Any,
    tmp_path: Path,
    approved_parity: HardwareExperiment,
) -> None:
    fake_sdk.counts_fn = _noisy_counts(_READOUT)
    session = _session(factory, ibm_env)
    submitted, path = submit(session, approved_parity, shots=1024, out_dir=tmp_path, **_M3)
    (sampler,) = fake_sdk.samplers
    assert len(sampler.runs[0]["pubs"]) == 28 + 16  # 16 de calibración para 8 qubits
    assert submitted["cost_estimate"] == estimate_job(44, 1024).to_dict()
    assert submitted["execution"]["initial_layout"] == list(range(126, 118, -1))
    assert parse_tags(submitted["job"]["tags"])["exp"] == "ghz_parity"
    record = collect(session, path, timeout_s=600, poll_interval_s=10)
    assert load_record(path) == record
    assert record["readout_mitigation"]["notes"] == []
    analysis = record["analysis"]
    mitigated = record["analysis_mitigated"]
    assert mitigated["evidence_class"] == "hardware_mitigated"
    for n in (2, 3, 5, 8):
        raw = analysis["metrics"][f"n{n}_fidelity"]
        fixed = mitigated["metrics"][f"n{n}_fidelity"]
        assert raw < fixed  # el error de lectura baja F; M3 lo recupera
        assert fixed == pytest.approx(1.0, abs=0.02)
    # Con este error de lectura (hasta 1/8 por qubit), F bruta de 8 qubits queda bajo 0.5 con
    # todo su intervalo: el veredicto usa las cuentas en bruto y falla aunque M3 dé ~0.99.
    assert analysis["verdict"]["status"] == "fail"
    assert analysis["metrics"]["n8_fidelity_ci95_high"] <= 0.5
    assert analysis["metrics"]["n2_fidelity_ci95_low"] > 0.5
    assert set(mitigated["metrics"]) == {
        f"n{n}_{name}"
        for n in (2, 3, 5, 8)
        for name in ("fidelity", "populations", "coherence", "phase")
    }
    phase = next(c for c in record["circuits"] if c["name"] == "ghz8_phi1")
    assert set(phase["validation"]["metrics"]) >= {"parity", "parity_ideal"}
    report = render_report(record)
    assert "## Análisis mitigado del experimento (M3) — `hardware_mitigated`" in report
    assert "| `parity` |" in report
    assert "(paridad) |" in report
    assert "F > 0.5 certifica entrelazamiento genuino" in report
    assert "resultados más (" in report  # 256 resultados posibles; la tabla muestra 32
    summary = render_summary(record)
    assert "`ghz8_phi1`: paridad bruta " in summary
    assert "Análisis mitigado del experimento (`hardware_mitigated`, sin veredicto)" in summary


def test_a_failing_mitigated_analysis_is_noted_not_fatal(
    factory: Callable[[Any], Session],
    ibm_env: dict[str, str],
    fake_sdk: Any,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def broken(*_args: Any) -> dict[str, float]:
        raise ValueError("prueba")

    experiment = dataclasses.replace(EXPERIMENTS["ghz_parity"], mitigated_analyzer=broken)
    monkeypatch.setattr(lifecycle, "EXPERIMENTS", {"ghz_parity": experiment})
    fake_sdk.counts_fn = _noisy_counts(_READOUT)
    session = _session(factory, ibm_env)
    _, path = submit(session, experiment, shots=1024, out_dir=tmp_path, **_M3)
    record = collect(session, path, timeout_s=600, poll_interval_s=10)
    assert record["status"] == "done"
    assert "analysis_mitigated" not in record
    assert record["readout_mitigation"]["notes"] == ["análisis mitigado no calculable: prueba"]
    assert load_record(path) == record


def test_ghz_parity_without_m3_has_no_mitigated_analysis(
    factory: Callable[[Any], Session],
    ibm_env: dict[str, str],
    fake_sdk: Any,
    tmp_path: Path,
    approved_parity: HardwareExperiment,
) -> None:
    fake_sdk.counts_fn = _noisy_counts({q: AssignmentMatrix(1.0, 1.0) for q in range(119, 127)})
    session = _session(factory, ibm_env)
    _, path = submit(
        session, approved_parity, shots=2048, out_dir=tmp_path, backend_name="ibm_free"
    )
    record = collect(session, path, timeout_s=600, poll_interval_s=10)
    assert record["cost_estimate"] == estimate_job(28, 2048).to_dict()
    assert record["cost_estimate"]["executions"] == 57344
    assert record["analysis"]["verdict"]["status"] == "pass"
    assert "analysis_mitigated" not in record
    assert "Análisis mitigado" not in render_report(record)


def test_ghz_parity_over_the_execution_cap_with_m3(
    factory: Callable[[Any], Session],
    ibm_env: dict[str, str],
    fake_sdk: Any,
    tmp_path: Path,
    approved_parity: HardwareExperiment,
) -> None:
    session = _session(factory, ibm_env)
    with pytest.raises(PlanNotAllowedError, match="90112 ejecuciones"):
        submit(session, approved_parity, shots=2048, out_dir=tmp_path, **_M3)
    assert fake_sdk.samplers == []


def _marked_experiment() -> HardwareExperiment:
    """Lote de prueba con 4 circuitos marcados para 16 384 shots: 65 536 ejecuciones, el tope."""
    return HardwareExperiment(
        key="ghz_marked",
        experiment_id="ghz.v1",
        params={"n": [2, 3, 4, 5]},
        description="GHZ de 2 a 5 qubits marcados para 16 384 shots",
        batch=tuple(
            BatchCircuit(lambda n=n: ghz_circuit(n), validate_ghz, max_shots=16384)
            for n in (2, 3, 4, 5)
        ),
    )


def test_submit_allows_exactly_the_execution_cap(
    factory: Callable[[Any], Session], ibm_env: dict[str, str], fake_sdk: Any, tmp_path: Path
) -> None:
    experiment = _marked_experiment()
    session = _session(factory, ibm_env)
    record, _ = submit(session, experiment, shots=16384, out_dir=tmp_path, backend_name="ibm_free")
    assert record["cost_estimate"]["executions"] == MAX_EXECUTIONS_PER_JOB
    assert record["execution"]["max_executions"] == MAX_EXECUTIONS_PER_JOB
    (sampler,) = fake_sdk.samplers
    assert sampler.runs[0]["shots"] == 16384


def test_submit_over_the_execution_cap_aborts_before_listing_backends(
    factory: Callable[[Any], Session], ibm_env: dict[str, str], fake_sdk: Any, tmp_path: Path
) -> None:
    session = _session(factory, ibm_env)
    with pytest.raises(PlanNotAllowedError, match="supera el tope de 65536 por job") as info:
        submit(session, _marked_experiment(), shots=16384, out_dir=tmp_path, mitigation="m3")
    assert info.value.exit_code == 4
    assert fake_sdk.samplers == []
    assert fake_sdk.transpile_calls == []  # ni siquiera se compiló
    assert list(tmp_path.iterdir()) == []  # ni se guardó un registro
    with pytest.raises(PlanNotAllowedError, match="solo para circuitos marcados"):
        submit(session, get_experiment("ghz_sizes"), shots=8192, out_dir=tmp_path)


def test_cli_submit_with_m3(
    factory: Callable[[Any], Session], ibm_env: dict[str, str], fake_sdk: Any, tmp_path: Path
) -> None:
    fake_sdk.counts_fn = _noisy_counts(_READOUT)
    summary = tmp_path / "summary.md"
    env = ibm_env | {"GITHUB_STEP_SUMMARY": str(summary)}
    code, _ = _cli(
        [
            "--summary",
            *_submit_args(tmp_path / "runs", "--mitigation", "m3", "--backend", "ibm_free"),
        ],
        env,
        factory,
    )
    assert code == 0
    (sampler,) = fake_sdk.samplers
    assert len(sampler.runs[0]["pubs"]) == 1 + 4  # Bell + 4 circuitos de calibración
    (record_file,) = (tmp_path / "runs").glob("*.json")
    code, _out = _cli(
        ["--summary", "collect", "--record", str(record_file), "--wait-timeout", "60"],
        env,
        factory,
    )
    assert code == 0
    text = summary.read_text(encoding="utf-8")
    assert "Mitigación de lectura: M3, 4 circuitos de calibración en el mismo job" in text
    assert (
        "  - `bell`: P(ideal) bruta 0.8691 (`hardware_measured`) · mitigada 1 "
        "(`hardware_mitigated`)"
    ) in text


def test_collect_upgrades_a_v1_record(
    factory: Callable[[Any], Session],
    ibm_env: dict[str, str],
    make_record_v1: Callable[..., dict[str, Any]],
    tmp_path: Path,
) -> None:
    """Un registro v1 pendiente (enviado antes de este cambio) se recoge y se guarda como v2."""
    session = _session(factory, ibm_env)
    submit(session, get_experiment("bell"), shots=1024, out_dir=tmp_path / "new")
    pending = make_record_v1(
        status="submitted",
        calibration=None,
        result=None,
        validation=None,
        **{
            "circuit.name": "bell",
            "job.id": "job-001",
            "job.provider_status": "SUBMITTED",
            "backend.name": "ibm_busy",
            "evidence.class": "unverified",
            "evidence.checks": None,
        },
    )
    path = tmp_path / "old.json"
    path.write_text(dumps_hardware_run(pending), encoding="utf-8")
    record = collect(session, path, timeout_s=600)
    assert record["schema_version"] == "2"
    assert record["circuits"][0]["validation"]["verdict"]["status"] == "pass"
    assert record["evidence"]["class"] == "hardware_measured"
    assert json.loads(path.read_text(encoding="utf-8"))["schema_version"] == "2"


def test_recover_rejects_jobs_without_umbral_tags(
    factory: Callable[[Any], Session],
    ibm_env: dict[str, str],
    fake_sdk: Any,
    fakes: Any,
    tmp_path: Path,
) -> None:
    backend = fake_sdk.service_obj.backend_list[0]
    fake_sdk.service_obj.jobs["foreign"] = fakes.FakeJob("foreign", backend, tags=["otro"])
    with pytest.raises(ProviderError, match="etiquetas"):
        recover(_session(factory, ibm_env), "foreign", out_dir=tmp_path, timeout_s=0)


def test_recover_when_backend_is_offline(
    factory: Callable[[Any], Session], ibm_env: dict[str, str], fake_sdk: Any, tmp_path: Path
) -> None:
    session = _session(factory, ibm_env)
    submit(session, get_experiment("bell"), shots=256, out_dir=tmp_path)
    fake_sdk.service_obj.backend_list = fake_sdk.service_obj.backend_list[1:]
    with pytest.raises(BackendSelectionError, match="reintenta"):
        recover(_session(factory, ibm_env), "job-001", out_dir=tmp_path, timeout_s=0)


# --- CLI --------------------------------------------------------------------------------------


def _submit_args(tmp_path: Path, *extra: str, experiment: str = "bell") -> list[str]:
    return [
        "submit",
        "--experiment",
        experiment,
        "--shots",
        "1024",
        "--out",
        str(tmp_path),
        "--confirm",
        CONFIRMATION,
        *extra,
    ]


def test_cli_status_without_credentials(factory: Callable[[Any], Session], tmp_path: Path) -> None:
    code, out = _cli(["status"], {}, factory)
    assert code == 0
    assert "estado: not_configured" in out
    assert "ejecución física está pendiente" in out


def test_cli_without_credentials_exits_3_and_sends_nothing(
    factory: Callable[[Any], Session], fake_sdk: Any, tmp_path: Path
) -> None:
    for argv in (["check-account"], _submit_args(tmp_path)):
        code, out = _cli(argv, {}, factory)
        assert code == 3
        assert "not_configured" in out
    assert fake_sdk.service_calls == []
    assert fake_sdk.samplers == []
    (record_file,) = tmp_path.glob("*.json")  # solo el registro 'prepared'
    assert load_record(record_file)["status"] == "prepared"


def test_cli_wrong_confirmation(
    factory: Callable[[Any], Session], ibm_env: dict[str, str], fake_sdk: Any, tmp_path: Path
) -> None:
    argv = _submit_args(tmp_path)
    argv[-1] = "ejecutar en qpu"
    code, out = _cli(argv, ibm_env, factory)
    assert code == 2
    assert "confirmación incorrecta" in out
    assert fake_sdk.service_calls == []


def test_cli_economic_barrier_exits_4(
    factory: Callable[[Any], Session], ibm_env: dict[str, str], fake_sdk: Any, tmp_path: Path
) -> None:
    fake_sdk.service_obj.instance_list[0]["pricing_type"] = "paygo"
    code, out = _cli(_submit_args(tmp_path), ibm_env, factory)
    assert code == 4
    assert "solo Open Plan gratuito" in out
    assert fake_sdk.samplers == []


def test_cli_estimate_over_the_quota_exits_4(
    factory: Callable[[Any], Session], ibm_env: dict[str, str], fake_sdk: Any, tmp_path: Path
) -> None:
    fake_sdk.service_obj.usage_data["usage_remaining_seconds"] = 62
    code, out = _cli(_submit_args(tmp_path), ibm_env, factory)
    assert code == 4
    assert "no cabe en la cuota restante (62 s) menos la reserva de 60 s" in out
    assert fake_sdk.samplers == []


def test_cli_check_account(
    factory: Callable[[Any], Session], ibm_env: dict[str, str], fake_sdk: Any, tmp_path: Path
) -> None:
    summary = tmp_path / "summary.md"
    env = ibm_env | {"GITHUB_STEP_SUMMARY": str(summary)}
    code, out = _cli(["--summary", "check-account"], env, factory)
    assert code == 0
    assert "plan open (free), región us-east" in out
    assert "backend: ibm_small" in out
    assert "| `ibm_free` | 127 | Eagle r3 | 2 |" in summary.read_text(encoding="utf-8")
    assert fake_sdk.samplers == []


def test_cli_submit_collect_report(
    factory: Callable[[Any], Session], ibm_env: dict[str, str], tmp_path: Path
) -> None:
    summary, outputs = tmp_path / "summary.md", tmp_path / "outputs.txt"
    env = ibm_env | {"GITHUB_STEP_SUMMARY": str(summary), "GITHUB_OUTPUT": str(outputs)}
    runs = tmp_path / "runs"
    code, out = _cli(["--summary", *_submit_args(runs)], env, factory)
    assert code == 0
    assert "job enviado: job-001 en ibm_busy" in out
    values = dict(line.split("=", 1) for line in outputs.read_text().splitlines())
    assert values["job_id"] == "job-001"
    record_file = Path(values["record"])
    assert record_file.parent == runs
    text = summary.read_text(encoding="utf-8")
    assert "Job remoto enviado: `job-001`" in text
    assert "estimado 2.358 s antes del envío (1024 ejecuciones" in text
    assert "facturado — (sin facturar todavía)" in text

    code, out = _cli(
        ["collect", "--record", str(record_file), "--wait-timeout", "300", "--poll-interval", "5"],
        env,
        factory,
    )
    assert code == 0
    assert "estado: done · evidencia: hardware_measured" in out
    report = record_file.with_suffix(".md").read_text(encoding="utf-8")
    assert "**Evidencia: `hardware_measured`**" in report
    assert "estimado 2.358 s antes del envío (1024 ejecuciones; `estimated`) · facturado 2 s" in (
        report
    )

    target = tmp_path / "otro.md"
    code, _ = _cli(["report", "--record", str(record_file), "--output", str(target)], env, factory)
    assert code == 0
    assert target.read_text(encoding="utf-8") == report


def test_cli_batch_report_has_one_section_per_circuit(
    factory: Callable[[Any], Session], ibm_env: dict[str, str], fake_sdk: Any, tmp_path: Path
) -> None:
    fake_sdk.counts_le = _SIZES_COUNTS_LE
    summary = tmp_path / "summary.md"
    env = ibm_env | {"GITHUB_STEP_SUMMARY": str(summary)}
    runs = tmp_path / "runs"
    argv = ["--summary", *_submit_args(runs, "--backend", "ibm_free", experiment="ghz_sizes")]
    code, _ = _cli(argv, env, factory)
    assert code == 0
    (record_file,) = runs.glob("*.json")
    argv = ["--summary", "collect", "--record", str(record_file), "--wait-timeout", "300"]
    code, out = _cli(argv, env, factory)
    assert code == 0
    assert "evidencia: hardware_measured" in out
    report = record_file.with_suffix(".md").read_text(encoding="utf-8")
    assert "# Ejecución en QPU: lote de 3 circuitos (ghz.v1)" in report
    for index, name in enumerate(("bell", "ghz3", "ghz5")):
        assert f"### {index} · `{name}`" in report
    assert "- `ghz5`: `pass`" in summary.read_text(encoding="utf-8")


def test_cli_pending_job_exits_0_with_recovery_hint(
    factory: Callable[[Any], Session], ibm_env: dict[str, str], fake_sdk: Any, tmp_path: Path
) -> None:
    fake_sdk.job_kwargs = {"statuses": ["RUNNING"], "usage": {}, "timestamps": {"created": "t"}}
    _cli(_submit_args(tmp_path), ibm_env, factory)
    (record_file,) = tmp_path.glob("*.json")
    argv = ["collect", "--record", str(record_file), "--wait-timeout", "20"]
    code, out = _cli(argv, ibm_env, factory)
    assert code == 0
    assert "estado: running" in out
    assert "umbral qpu recover --job-id job-001" in out


@pytest.mark.parametrize("status", ["ERROR", "CANCELLED"])
def test_cli_failed_job_exits_6(
    factory: Callable[[Any], Session],
    ibm_env: dict[str, str],
    fake_sdk: Any,
    tmp_path: Path,
    status: str,
) -> None:
    fake_sdk.job_kwargs = {"statuses": [status], "error": "fallo", "usage": {}}
    _cli(_submit_args(tmp_path), ibm_env, factory)
    (record_file,) = tmp_path.glob("*.json")
    exit_code, _ = _cli(["collect", "--record", str(record_file)], ibm_env, factory)
    assert exit_code == 6
    record = load_record(record_file)
    assert record["status"] == status.lower()
    assert record["evidence"]["class"] == "unverified"


def test_cli_unverified_evidence_exits_7(
    factory: Callable[[Any], Session], ibm_env: dict[str, str], fake_sdk: Any, tmp_path: Path
) -> None:
    fake_sdk.job_kwargs = {"statuses": ["DONE"], "usage": {"quantum_seconds": 0}}
    _cli(_submit_args(tmp_path), ibm_env, factory)
    (record_file,) = tmp_path.glob("*.json")
    code, out = _cli(["collect", "--record", str(record_file)], ibm_env, factory)
    assert code == 7
    assert "evidencia: unverified" in out
    record = load_record(record_file)
    assert record["evidence"]["checks"]["qpu_usage_positive"] is False
    assert "`unverified` (no citar como hardware)" in record_file.with_suffix(".md").read_text()


def test_cli_recover(
    factory: Callable[[Any], Session], ibm_env: dict[str, str], tmp_path: Path
) -> None:
    _cli(_submit_args(tmp_path / "a"), ibm_env, factory)
    code, out = _cli(
        ["recover", "--job-id", "job-001", "--out", str(tmp_path / "b"), "--wait-timeout", "60"],
        ibm_env,
        factory,
    )
    assert code == 0
    assert "evidencia: hardware_measured" in out


@pytest.mark.parametrize(
    "argv",
    [
        ["submit", "--experiment", "grover", "--confirm", CONFIRMATION],
        ["submit", "--experiment", "bell", "--shots", "3000", "--confirm", CONFIRMATION],
        ["submit", "--experiment", "bell", "--backend", "IBM; rm", "--confirm", CONFIRMATION],
        ["submit", "--experiment", "bell"],
        ["recover", "--job-id", "$(whoami)"],
        ["collect", "--record", "x.json", "--wait-timeout", "-1"],
        ["deploy"],
    ],
)
def test_cli_rejects_invalid_inputs(
    argv: list[str], factory: Callable[[Any], Session], fake_sdk: Any
) -> None:
    with pytest.raises(SystemExit) as info:
        main(argv, environ={}, factory=factory, stdout=io.StringIO())
    assert info.value.code == 2
    assert fake_sdk.service_calls == []


def test_cli_missing_record_is_usage_error(
    factory: Callable[[Any], Session], tmp_path: Path
) -> None:
    code, out = _cli(["report", "--record", str(tmp_path / "no.json")], {}, factory)
    assert code == 2
    assert "error" in out


def test_secrets_never_reach_disk_or_output(
    factory: Callable[[Any], Session], ibm_env: dict[str, str], fake_sdk: Any, tmp_path: Path
) -> None:
    fake_sdk.job_kwargs = {"statuses": ["ERROR"], "error": f"token {API_KEY} instancia {CRN}"}
    summary, outputs = tmp_path / "summary.md", tmp_path / "outputs.txt"
    env = ibm_env | {"GITHUB_STEP_SUMMARY": str(summary), "GITHUB_OUTPUT": str(outputs)}
    runs = tmp_path / "runs"
    texts = [_cli(["--summary", *_submit_args(runs)], env, factory)[1]]
    (record_file,) = runs.glob("*.json")
    texts.append(_cli(["--summary", "collect", "--record", str(record_file)], env, factory)[1])
    fake_sdk.service_error = RuntimeError(f"401 {API_KEY}")
    texts.append(_cli(["--summary", "check-account"], env, factory)[1])
    texts += [p.read_text(encoding="utf-8") for p in tmp_path.rglob("*") if p.is_file()]
    for text in texts:
        assert API_KEY not in text
        assert CRN not in text
    record = json.loads(record_file.read_text(encoding="utf-8"))
    assert record["job"]["error"] is not None
    assert "***" in record["job"]["error"]


def test_umbral_entry_point_dispatches_qpu(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.delenv("IBM_QUANTUM_API_KEY", raising=False)
    monkeypatch.delenv("IBM_QUANTUM_INSTANCE", raising=False)
    assert umbral_main(["qpu", "status"]) == 0
    assert "not_configured" in capsys.readouterr().out


# --- qft_qpe (#89): 24 circuitos, sin mitigación ------------------------------------------------


@pytest.fixture
def approved_qft_qpe() -> HardwareExperiment:
    """``qft_qpe``, aprobado con la predicción del run 48723892632."""
    return EXPERIMENTS["qft_qpe"]


def test_qft_qpe_runs_end_to_end_with_raw_counts(
    factory: Callable[[Any], Session],
    ibm_env: dict[str, str],
    fake_sdk: Any,
    tmp_path: Path,
    approved_qft_qpe: HardwareExperiment,
) -> None:
    fake_sdk.counts_fn = _noisy_counts(_READOUT)
    session = _session(factory, ibm_env)
    experiment = approved_qft_qpe
    submitted, path = submit(session, experiment, shots=2048, out_dir=tmp_path, **_FREE)
    (sampler,) = fake_sdk.samplers
    assert len(sampler.runs[0]["pubs"]) == 24  # sin circuitos de calibración
    assert submitted["readout_mitigation"] is None
    assert submitted["cost_estimate"] == estimate_job(24, 2048).to_dict()
    initial = submitted["execution"]["initial_layout"]
    assert set(initial) == {122, 123, 124, 125, 126}
    assert parse_tags(submitted["job"]["tags"])["exp"] == "qft_qpe"
    record = collect(session, path, timeout_s=600, poll_interval_s=10)
    assert load_record(path) == record
    assert record["status"] == "done"
    assert record["experiment_id"] == "qft_qpe.v1"
    assert record["params"] == dict(experiment.params)
    qpe = next(c for c in record["circuits"] if c["name"] == "qpe_t4_phi1_3")
    assert (qpe["num_qubits"], qpe["num_clbits"]) == (5, 4)
    assert qpe["layout"] == initial
    assert set(qpe["validation"]["metrics"]) >= {"p_correct", "p_correct_ideal", "retention"}
    qft = next(c for c in record["circuits"] if c["name"] == "qft_n2_x3")
    assert qft["layout"] == initial[:2]
    # Con hasta un 25 % de error de lectura en el qubit 12, todo sigue por encima de 0.5.
    assert {c["validation"]["verdict"]["status"] for c in record["circuits"]} == {"pass"}
    analysis = record["analysis"]
    assert analysis["verdict"]["status"] == "pass"
    for family in ("qft_n2", "qft_n3", "qft_n4", "qpe_t2", "qpe_t3", "qpe_t4"):
        assert 0.5 < analysis["metrics"][f"{family}_retention"] < 1.0
    # El qubit 12 (bit 2) solo lo leen las familias de 3 o más bits: retienen menos.
    assert analysis["metrics"]["qft_n2_retention"] > analysis["metrics"]["qft_n3_retention"]
    assert record["evidence"]["class"] == "hardware_measured"
    report = render_report(record)
    assert "## Veredicto del experimento" in report
    assert "qft_n2: P = " in report
    assert "`qpe_t4_phi1_3`" in report
    assert "Veredicto del experimento: " in render_summary(record)
    path.unlink()  # se perdió el artefacto: se rehace con el ID del job
    recovered, _ = recover(
        _session(factory, ibm_env), "job-001", out_dir=tmp_path / "rec", timeout_s=600
    )
    assert recovered["analysis"] == analysis
    assert [c["layout"] for c in recovered["circuits"]] == [c["layout"] for c in record["circuits"]]


def test_qft_qpe_rejects_m3_before_any_network(
    factory: Callable[[Any], Session],
    ibm_env: dict[str, str],
    fake_sdk: Any,
    tmp_path: Path,
    approved_qft_qpe: HardwareExperiment,
) -> None:
    session = _session(factory, ibm_env)
    with pytest.raises(PlanNotAllowedError, match="qft_qpe no admite mitigación") as info:
        submit(session, approved_qft_qpe, shots=1024, out_dir=tmp_path, **_M3)
    assert info.value.exit_code == 4
    assert fake_sdk.service_calls == []
    assert list(tmp_path.iterdir()) == []
    with pytest.raises(PlanNotAllowedError, match="no admite mitigación de lectura"):
        new_record(approved_qft_qpe, shots=1024, session=session, mitigation="m3")


# --- ecdlp_toy (#91): 10 circuitos, sin mitigación -------------------------------------------


def test_ecdlp_toy_rejects_m3_and_the_candidate_mark_before_any_network(
    factory: Callable[[Any], Session], ibm_env: dict[str, str], fake_sdk: Any, tmp_path: Path
) -> None:
    session = _session(factory, ibm_env)
    experiment = EXPERIMENTS["ecdlp_toy"]
    with pytest.raises(PlanNotAllowedError, match="ecdlp_toy no admite mitigación") as info:
        submit(session, experiment, shots=4096, out_dir=tmp_path, **_M3)
    assert info.value.exit_code == 4
    candidate = dataclasses.replace(experiment, candidate=True)
    with pytest.raises(PlanNotAllowedError, match="ecdlp_toy es candidato") as info:
        submit(session, candidate, shots=4096, out_dir=tmp_path)
    assert info.value.exit_code == 4
    assert fake_sdk.service_calls == []
    assert list(tmp_path.iterdir()) == []


def test_ecdlp_toy_runs_end_to_end(
    factory: Callable[[Any], Session], ibm_env: dict[str, str], fake_sdk: Any, tmp_path: Path
) -> None:
    """Un job de 10 PUB sin calibración de lectura, verificación clásica de cada disparo y
    veredicto de r = 3 y 4."""
    experiment = EXPERIMENTS["ecdlp_toy"]
    fake_sdk.counts_fn = _noisy_counts(_READOUT)
    session = _session(factory, ibm_env)
    submitted, path = submit(session, experiment, shots=4096, out_dir=tmp_path, **_FREE)
    (sampler,) = fake_sdk.samplers
    assert len(sampler.runs[0]["pubs"]) == 10
    assert submitted["readout_mitigation"] is None
    assert submitted["cost_estimate"] == estimate_job(10, 4096).to_dict()
    initial = submitted["execution"]["initial_layout"]
    assert len(initial) == 7
    assert set(initial) == set(range(120, 127))
    assert parse_tags(submitted["job"]["tags"])["exp"] == "ecdlp_toy"
    record = collect(session, path, timeout_s=600, poll_interval_s=10)
    assert record["status"] == "done"
    assert record["experiment_id"] == "ecdlp_toy.v1"
    assert record["params"] == dict(experiment.params)
    assert [c["num_qubits"] for c in record["circuits"]] == [4, 6, 6, 6, 6, 6, 7, 7, 7, 7]
    r5 = record["circuits"][6]
    assert r5["name"] == "ecdlp_p5_a3_b2_P1_1_Q1_1_t2_labels"
    assert r5["layout"] == initial
    metrics = r5["validation"]["metrics"]
    assert set(metrics) >= {"p_success", "uniform_baseline", "visibility"}
    # Solo error de lectura (hasta un 25 % en el qubit 12): todo sigue sobre el azar.
    assert {c["validation"]["verdict"]["status"] for c in record["circuits"]} == {"pass"}
    analysis = record["analysis"]
    assert analysis["verdict"]["status"] == "pass"
    visibility = [analysis["metrics"][f"{f}_visibility"] for f in ("r2_t1", "r3_t2", "r4_t2")]
    assert all(0.3 < v < 1.0 for v in visibility)
    # r = 2 solo mide 2 bits: no lee el qubit 12 y retiene más que los de 4 bits.
    assert visibility[0] == max(visibility)
    assert record["evidence"]["class"] == "hardware_measured"
    report = render_report(record)
    assert "## Veredicto del experimento" in report
    assert "r5_t2: P = " in report
    assert "sin veredicto" in report
