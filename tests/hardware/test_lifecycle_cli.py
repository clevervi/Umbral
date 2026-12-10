"""Ciclo de vida del job y CLI ``umbral qpu`` con un doble del SDK (#85).

Todo el flujo corre sin red: proveedor IBM real sobre el doble ``FakeSdk``, reloj y espera
simulados. Se comprueba la persistencia temprana del ID, los timeouts, la recuperación con solo
el ID, los códigos de salida y que ningún secreto llega a disco o a la salida.
"""

from __future__ import annotations

import io
import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from umbral.__main__ import main as umbral_main
from umbral.core.hardware import BackendSelectionError, ProviderError
from umbral.core.hardware_record import HardwareRunValidationError
from umbral.hardware import lifecycle
from umbral.hardware.cli import CONFIRMATION, main
from umbral.hardware.experiments import EXPERIMENTS, get_experiment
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
from umbral.research.entanglement import ideal_distribution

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
    assert loaded["reference"]["probabilities"] == pytest.approx(ideal_distribution(3))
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
        "execution": {"shots": 1024},
        "backend": {"name": "ibm_free"},
        "circuit": {"layout": [10, 11]},
    }
    tags = job_tags(record, get_experiment("bell"))
    assert parse_tags(tags) == {
        "run": "0193-abcd-7000",
        "exp": "bell",
        "shots": "1024",
        "backend": "ibm_free",
        "layout": "10.11",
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
    assert on_disk["backend"]["name"] == "ibm_small"  # el de menor cola
    assert on_disk["circuit"]["layout"] == [10, 11]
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
    assert record["result"]["counts"] == {"00": 500, "11": 480, "01": 30, "10": 14}
    assert record["validation"]["verdict"]["status"] == "pass"
    assert record["calibration"]["qubits"]["10"]["t1_s"] > 0
    assert record["job"]["qpu_seconds"] == 2.0
    assert clock.sleeps == [10, 10]
    assert load_record(path) == record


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
    assert record["result"] is None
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
        session, get_experiment("bell"), shots=256, out_dir=tmp_path, backend_name="ibm_busy"
    )
    assert record["backend"]["name"] == "ibm_busy"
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
    assert record["circuit"]["layout"] == [10, 11]
    assert record["circuit"]["transpiled_qasm3"] is None
    assert record["status"] == "done"
    assert record["evidence"]["class"] == "hardware_measured"
    assert load_record(new_path) == record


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
    fake_sdk.service_obj.backend_list = fake_sdk.service_obj.backend_list[:1]
    with pytest.raises(BackendSelectionError, match="reintenta"):
        recover(_session(factory, ibm_env), "job-001", out_dir=tmp_path, timeout_s=0)


# --- CLI --------------------------------------------------------------------------------------


def _submit_args(tmp_path: Path, *extra: str) -> list[str]:
    return [
        "submit",
        "--experiment",
        "bell",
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
    assert "job enviado: job-001 en ibm_small" in out
    values = dict(line.split("=", 1) for line in outputs.read_text().splitlines())
    assert values["job_id"] == "job-001"
    record_file = Path(values["record"])
    assert record_file.parent == runs
    assert "Job remoto enviado: `job-001`" in summary.read_text(encoding="utf-8")

    code, out = _cli(
        ["collect", "--record", str(record_file), "--wait-timeout", "300", "--poll-interval", "5"],
        env,
        factory,
    )
    assert code == 0
    assert "estado: done · evidencia: hardware_measured" in out
    report = record_file.with_suffix(".md").read_text(encoding="utf-8")
    assert "**Evidencia: `hardware_measured`**" in report

    target = tmp_path / "otro.md"
    code, _ = _cli(["report", "--record", str(record_file), "--output", str(target)], env, factory)
    assert code == 0
    assert target.read_text(encoding="utf-8") == report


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
        ["submit", "--experiment", "bell", "--shots", "2048", "--confirm", CONFIRMATION],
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
