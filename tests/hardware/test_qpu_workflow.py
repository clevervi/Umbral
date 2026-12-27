"""Workflow manual ``qpu.yml`` y validación de sus inputs (#86).

Se analiza el YAML como texto (sin dependencia de PyYAML): las reglas que importan son
estructurales y se comprueban línea a línea. actionlint y zizmor lo auditan además en CI.
"""

from __future__ import annotations

import dataclasses
import io
import re
from pathlib import Path
from types import MappingProxyType

import pytest

from umbral.core.hardware import ExecutionLimits
from umbral.hardware import cli, experiments
from umbral.hardware.cli import ACTIONS, CONFIRMATION, main
from umbral.hardware.experiments import EXPERIMENTS, PREDICTABLE, HardwareExperiment
from umbral.hardware.limits import ALLOWED_SHOTS, SHOT_CHOICES, execution_limits
from umbral.hardware.readout import MITIGATION_CHOICES

WORKFLOW = Path(__file__).resolve().parents[2] / ".github" / "workflows" / "qpu.yml"
TEXT = WORKFLOW.read_text(encoding="utf-8")
LINES = TEXT.splitlines()
CODE = "\n".join(line for line in LINES if not line.lstrip().startswith("#"))


def _options(name: str) -> list[str]:
    match = re.search(r"options: \[(.*)\]", TEXT.split(f"      {name}:\n", 1)[1])
    assert match, name
    return [o.strip().strip('"') for o in match.group(1).split(",")]


def _job(name: str) -> str:
    return TEXT.split(f"\n  {name}:\n", 1)[1].split("\n  qpu:\n", 1)[0]


def test_only_manual_trigger() -> None:
    on_block = TEXT.split("\non:\n", 1)[1].split("\npermissions:", 1)[0]
    triggers = re.findall(r"^  (\w+):", on_block, flags=re.MULTILINE)
    assert triggers == ["workflow_dispatch"]
    for forbidden in ("pull_request", "schedule", "push:", "workflow_run", "repository_dispatch"):
        assert forbidden not in on_block


def test_inputs_are_closed_lists_from_the_code() -> None:
    assert _options("action") == list(ACTIONS)
    # Los candidatos de etapas sin aprobar figuran, pero check-request solo les admite predict.
    assert _options("experiment") == list(PREDICTABLE)
    # Solo los shots que admite algún experimento: 8192 y 16 384 exigen circuitos marcados.
    usable = [s for s in SHOT_CHOICES if any(e.max_shots >= s for e in EXPERIMENTS.values())]
    assert _options("shots") == [str(s) for s in usable]
    assert usable == list(ALLOWED_SHOTS)  # hoy ningún experimento está marcado
    assert CONFIRMATION in TEXT


def test_minimal_permissions_and_concurrency() -> None:
    assert "\npermissions: {}\n" in TEXT
    assert TEXT.count("      contents: read") == 2
    assert ": write" not in CODE
    assert "  group: qpu\n  cancel-in-progress: false" in TEXT
    assert "pull_request_target" not in CODE


def test_secrets_only_in_the_protected_job() -> None:
    prepare = _job("prepare")
    qpu = TEXT.split("\n  qpu:\n", 1)[1]
    assert "secrets." not in prepare
    assert "environment: ibm-quantum-open" in qpu
    secret_lines = [line.strip() for line in LINES if "secrets." in line]
    assert secret_lines
    assert {line.split(":")[0] for line in secret_lines} == {
        "IBM_QUANTUM_API_KEY",
        "IBM_QUANTUM_INSTANCE",
    }


def test_inputs_never_interpolated_in_run() -> None:
    """``${{ inputs.* }}`` solo en ``env:`` o en condiciones ``if:``, nunca en un script."""
    for line in LINES:
        if "${{ inputs." not in line and "${{ github.event.inputs" not in line:
            continue
        stripped = line.strip()
        assert stripped.startswith(("if:", "name:")) or re.match(r"^[A-Z_]+: \$\{\{", stripped), (
            line
        )


def test_actions_pinned_and_artifacts_bounded() -> None:
    uses = [line.strip() for line in LINES if line.strip().startswith(("- uses:", "uses:"))]
    assert uses
    for line in uses:
        assert re.search(r"@[0-9a-f]{40} # v\d", line), line
    assert TEXT.count("retention-days: 30") == 2
    assert "persist-credentials: false" in TEXT
    for line in LINES:
        if "timeout-minutes" in line:
            assert int(line.split(":")[1]) <= 60


def test_record_uploaded_before_waiting() -> None:
    upload = TEXT.index("name: Guardar registro enviado")
    wait = TEXT.index("name: Esperar y validar resultado")
    submit = TEXT.index("name: Enviar job")
    assert submit < upload < wait


# --- check-request ------------------------------------------------------------------------------


def _request(*argv: str) -> tuple[int, str]:
    out = io.StringIO()
    code = main(["check-request", *argv], environ={}, stdout=out)
    return code, out.getvalue()


BASE = ("--experiment", "bell", "--shots", "1024")
SIZES = ("--experiment", "ghz_sizes", "--shots", "1024")


def test_check_request_accepts_valid_requests() -> None:
    assert _request("--action", "check-account", *BASE)[0] == 0
    code, out = _request("--action", "submit", *BASE, "--confirm", CONFIRMATION, "--backend", "")
    assert code == 0
    assert "el físico operativo con mejor calibración" in out
    assert _request("--action", "recover", *BASE, "--job-id", "d1abc-23_x")[0] == 0
    backend = ("--backend", "ibm_fez")
    assert _request("--action", "submit", *BASE, "--confirm", CONFIRMATION, *backend)[0] == 0


def test_mitigation_input_matches_the_cli() -> None:
    assert _options("mitigation") == list(MITIGATION_CHOICES)
    assert TEXT.count("MITIGATION: ${{ inputs.mitigation }}") == 2
    assert '--mitigation "$MITIGATION"' in CODE


def test_check_request_counts_the_m3_calibration() -> None:
    code, out = _request(
        "--action", "submit", *SIZES, "--mitigation", "m3", "--confirm", CONFIRMATION
    )
    assert code == 0
    assert "Mitigación de lectura: M3, 8 circuitos de calibración en el mismo job" in out
    assert "Tiempo de QPU estimado: 5.94 s para 11264 ejecuciones" in out
    assert (
        "Mitigación de lectura: ninguna"
        in _request("--action", "submit", *BASE, "--confirm", CONFIRMATION)[1]
    )


def test_check_request_shows_the_estimate() -> None:
    code, out = _request(
        "--action", "check-account", "--experiment", "ghz_sizes", "--shots", "1024"
    )
    assert code == 0
    assert "Tiempo de QPU estimado: 3.08 s para 3072 ejecuciones" in out


def test_check_request_with_4096_shots() -> None:
    code, out = _request(
        "--action", "submit", "--experiment", "ghz_sizes", "--shots", "4096",
        "--mitigation", "m3", "--confirm", CONFIRMATION,
    )  # fmt: skip
    assert code == 0
    assert "Tiempo de QPU estimado: 17.77 s para 45056 ejecuciones" in out
    assert "≤ 4096 shots por circuito y ≤ 5 qubits en este experimento" in out
    assert "≤ 65536 ejecuciones y ≤ 30 s de QPU por job" in out


def test_check_request_predict_never_submits() -> None:
    for key in PREDICTABLE:
        code, out = _request("--action", "predict", "--experiment", key, "--shots", "4096")
        assert code == 0
        assert "no envía ningún job ni gasta cuota" in out
        assert "Tiempo de QPU estimado" not in out
    code, out = _request("--action", "predict", "--experiment", "ghz8", "--shots", "1024")
    assert "etapa aprobada de 8 qubits" in out
    assert "≤ 12 qubits activos por circuito" in out
    code, out = _request("--action", "predict", *BASE)
    assert "etapa aprobada de 5 qubits" in out


def test_check_request_predict_of_a_candidate(candidate: HardwareExperiment) -> None:
    code, out = _request("--action", "predict", "--experiment", candidate.key, "--shots", "1024")
    assert code == 0
    assert "candidato de 9 qubits, aún no aprobado para enviar (solo predict)" in out


def test_check_request_rejects_a_submit_of_a_candidate(candidate: HardwareExperiment) -> None:
    code, out = _request(
        "--action", "submit", "--experiment", candidate.key, "--shots", "1024",
        "--confirm", CONFIRMATION,
    )  # fmt: skip
    assert code == 4
    assert "9 qubits no es una etapa aprobada (5, 8); hasta aprobarla, el experimento" in out


def test_check_request_submits_ghz8_in_its_stage() -> None:
    code, out = _request(
        "--action", "submit", "--experiment", "ghz8", "--shots", "4096", "--confirm", CONFIRMATION
    )
    assert code == 0
    assert "Tiempo de QPU estimado: 3.43 s para 4096 ejecuciones" in out
    assert "≤ 4096 shots por circuito y ≤ 8 qubits en este experimento" in out
    # M3 sobre 8 qubits añade 16 circuitos de calibración: 17 · 4096 supera el tope por job.
    code, out = _request(
        "--action", "submit", "--experiment", "ghz8", "--shots", "4096",
        "--mitigation", "m3", "--confirm", CONFIRMATION,
    )  # fmt: skip
    assert code == 4
    assert "69632 ejecuciones (17 circuitos · 4096 shots) y supera el tope de 65536" in out
    code, out = _request(
        "--action", "submit", "--experiment", "ghz8", "--shots", "2048",
        "--mitigation", "m3", "--confirm", CONFIRMATION,
    )  # fmt: skip
    assert code == 0
    assert "M3, 16 circuitos de calibración en el mismo job" in out
    assert "Tiempo de QPU estimado: 14.19 s para 34816 ejecuciones" in out


def test_check_request_rejects_a_candidate_in_an_approved_stage(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    candidate = dataclasses.replace(EXPERIMENTS["ghz_parity"], candidate=True)
    predictable = MappingProxyType({**PREDICTABLE, "ghz_parity": candidate})
    monkeypatch.setattr(experiments, "PREDICTABLE", predictable)
    monkeypatch.setattr(cli, "PREDICTABLE", predictable)
    code, out = _request("--action", "predict", "--experiment", "ghz_parity", "--shots", "2048")
    assert code == 0
    assert "28 circuitos, 2048 shots por circuito" in out
    assert "candidato de 8 qubits, aún no aprobado para enviar (solo predict)" in out
    code, out = _request(
        "--action", "submit", "--experiment", "ghz_parity", "--shots", "1024",
        "--confirm", CONFIRMATION,
    )  # fmt: skip
    assert code == 4
    assert "ghz_parity es candidato: solo admite 'predict'" in out


def test_check_request_costs_of_ghz_parity() -> None:
    code, out = _request("--action", "predict", "--experiment", "ghz_parity", "--shots", "1024")
    assert code == 0
    assert "etapa aprobada de 8 qubits" in out
    submit = ("--action", "submit", "--experiment", "ghz_parity", "--confirm", CONFIRMATION)
    code, out = _request(*submit, "--shots", "2048")
    assert code == 0
    assert "Tiempo de QPU estimado: 22.07 s para 57344 ejecuciones" in out
    assert "≤ 48 circuitos" in out
    code, out = _request(*submit, "--shots", "1024", "--mitigation", "m3")
    assert code == 0
    assert "M3, 16 circuitos de calibración en el mismo job" in out
    assert "Tiempo de QPU estimado: 17.77 s para 45056 ejecuciones" in out
    code, out = _request(*submit, "--shots", "2048", "--mitigation", "m3")
    assert code == 4
    assert "90112 ejecuciones (44 circuitos · 2048 shots) y supera el tope de 65536" in out
    code, out = _request(*submit, "--shots", "4096")
    assert code == 4
    assert "114688 ejecuciones (28 circuitos · 4096 shots)" in out


def test_check_request_of_qft_qpe(monkeypatch: pytest.MonkeyPatch) -> None:
    code, out = _request("--action", "predict", "--experiment", "qft_qpe", "--shots", "2048")
    assert code == 0
    assert "24 circuitos, 2048 shots por circuito" in out
    assert "etapa aprobada de 5 qubits" in out
    code, out = _request(
        "--action", "check-account", "--experiment", "qft_qpe", "--shots", "2048"
    )  # fmt: skip
    assert code == 0
    assert "Tiempo de QPU estimado: 19.20 s para 49152 ejecuciones" in out
    # Rechaza M3 y los 4096 shots, y admite 1024 y 2048 sin mitigación.
    submit = ("--action", "submit", "--experiment", "qft_qpe", "--confirm", CONFIRMATION)
    code, out = _request(*submit, "--shots", "2048")
    assert code == 0
    assert "Mitigación de lectura: ninguna (cuentas en bruto)" in out
    assert "≤ 4096 shots por circuito y ≤ 5 qubits en este experimento" in out
    code, out = _request(*submit, "--shots", "1024")
    assert code == 0
    assert "Tiempo de QPU estimado: 10.60 s para 24576 ejecuciones" in out
    code, out = _request(*submit, "--shots", "4096")
    assert code == 4
    assert "98304 ejecuciones (24 circuitos · 4096 shots) y supera el tope de 65536" in out
    code, out = _request(*submit, "--shots", "1024", "--mitigation", "m3")
    assert code == 4
    assert "qft_qpe no admite mitigación de lectura (m3)" in out
    # Como candidato, solo admite predict.
    candidate = dataclasses.replace(EXPERIMENTS["qft_qpe"], candidate=True)
    predictable = MappingProxyType({**PREDICTABLE, "qft_qpe": candidate})
    monkeypatch.setattr(experiments, "PREDICTABLE", predictable)
    monkeypatch.setattr(cli, "PREDICTABLE", predictable)
    code, out = _request("--action", "predict", "--experiment", "qft_qpe", "--shots", "2048")
    assert code == 0
    assert "candidato de 5 qubits, aún no aprobado para enviar (solo predict)" in out
    code, out = _request(*submit, "--shots", "2048")
    assert code == 4
    assert "qft_qpe es candidato: solo admite 'predict'" in out


def test_check_request_of_ecdlp_toy(monkeypatch: pytest.MonkeyPatch) -> None:
    code, out = _request("--action", "predict", "--experiment", "ecdlp_toy", "--shots", "4096")
    assert code == 0
    assert "10 circuitos, 4096 shots por circuito" in out
    assert "etapa aprobada de 8 qubits" in out
    # Admite 4096 shots sin mitigación (40 960 ejecuciones) y rechaza M3.
    submit = ("--action", "submit", "--experiment", "ecdlp_toy", "--confirm", CONFIRMATION)
    code, out = _request(*submit, "--shots", "4096")
    assert code == 0
    assert "Tiempo de QPU estimado: 16.34 s para 40960 ejecuciones" in out
    assert "Mitigación de lectura: ninguna (cuentas en bruto)" in out
    assert "≤ 4096 shots por circuito y ≤ 8 qubits en este experimento" in out
    code, out = _request(*submit, "--shots", "2048")
    assert code == 0
    assert "Tiempo de QPU estimado: 9.17 s para 20480 ejecuciones" in out
    code, out = _request(*submit, "--shots", "4096", "--mitigation", "m3")
    assert code == 4
    assert "ecdlp_toy no admite mitigación de lectura (m3)" in out
    # Como candidato, solo admite predict.
    candidate = dataclasses.replace(EXPERIMENTS["ecdlp_toy"], candidate=True)
    predictable = MappingProxyType({**PREDICTABLE, "ecdlp_toy": candidate})
    monkeypatch.setattr(experiments, "PREDICTABLE", predictable)
    monkeypatch.setattr(cli, "PREDICTABLE", predictable)
    code, out = _request("--action", "predict", "--experiment", "ecdlp_toy", "--shots", "4096")
    assert code == 0
    assert "candidato de 8 qubits, aún no aprobado para enviar (solo predict)" in out
    code, out = _request(*submit, "--shots", "4096")
    assert code == 4
    assert "ecdlp_toy es candidato: solo admite 'predict'" in out


def _status() -> str:
    out = io.StringIO()
    assert main(["status"], environ={}, stdout=out) == 0
    return out.getvalue()


def test_status_shows_the_approved_stages() -> None:
    out = _status()
    assert (
        "experimentos permitidos: bell, ghz3, ghz5, ghz_sizes, ghz8, ghz_parity, qft_qpe, "
        "ecdlp_toy, reversible_pieces, error_sources_idle, error_sources_gates, "
        "error_sources_followup, error_sources_rb" in out
    )
    assert "etapas de qubits aprobadas (5, 8)" in out
    assert "candidatos (solo predict): error_sources_ramsey\n" in out


def test_status_lists_candidates(candidate: HardwareExperiment) -> None:
    assert f"candidatos (solo predict): error_sources_ramsey, {candidate.key}\n" in _status()


def test_check_request_rejects_extended_shots_in_predict() -> None:
    code, out = _request("--action", "predict", "--experiment", "ghz8", "--shots", "8192")
    assert code == 4
    assert "8192 shots superan el máximo de este experimento" in out


def test_predict_step_reads_calibration_without_submitting() -> None:
    step = TEXT.split("      - name: Predecir con ruido", 1)[1].split("\n      - ", 1)[0]
    assert "if: inputs.action == 'predict'" in step
    assert "--summary predict" in step
    assert "submit" not in step
    assert "CONFIRM" not in step
    assert "uv sync --locked --extra ibm --extra aer" in TEXT
    assert TEXT.count("--extra aer") == 1  # solo predict instala Aer


@pytest.mark.parametrize("shots", ["8192", "16384"])
def test_check_request_rejects_extended_shots_on_unmarked_experiments(shots: str) -> None:
    code, out = _request(
        "--action", "submit", "--experiment", "bell", "--shots", shots, "--confirm", CONFIRMATION
    )
    assert code == 4
    assert f"rechazada: [umbral] {shots} shots superan el máximo de este experimento" in out


def test_check_request_rejects_a_submit_over_the_execution_cap(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def tight(shots: int, **kwargs: int) -> ExecutionLimits:
        return dataclasses.replace(execution_limits(shots, **kwargs), max_executions=3071)

    monkeypatch.setattr(experiments, "execution_limits", tight)
    code, out = _request("--action", "submit", *SIZES, "--confirm", CONFIRMATION)
    assert code == 4
    assert "3072 ejecuciones (3 circuitos · 1024 shots) y supera el tope de 3071" in out


def test_check_request_rejects_a_submit_over_the_job_cap(monkeypatch: pytest.MonkeyPatch) -> None:
    def tight(shots: int, **kwargs: int) -> ExecutionLimits:
        return dataclasses.replace(execution_limits(shots, **kwargs), max_execution_time_s=2)

    monkeypatch.setattr(experiments, "execution_limits", tight)
    code, out = _request("--action", "submit", *BASE, "--confirm", CONFIRMATION)
    assert code == 4
    assert "petición rechazada: [umbral] el job estimado (2.36 s para 1024 ejecuciones)" in out
    assert "supera el tope de 2 s" in out
    # Solo submit gasta cuota: las demás acciones no se rechazan por la estimación.
    assert _request("--action", "check-account", *BASE)[0] == 0


@pytest.mark.parametrize(
    ("argv", "problem"),
    [
        (("--action", "submit", *BASE), "confirm"),
        (("--action", "submit", *BASE, "--confirm", "si"), "confirm"),
        (("--action", "recover", *BASE), "job_id"),
        (("--action", "recover", *BASE, "--job-id", "a b"), "job_id"),
        (("--action", "check-account", *BASE, "--backend", "IBM-Fez"), "backend"),
        (("--action", "check-account", *BASE, "--backend", "x$(id)"), "backend"),
    ],
)
def test_check_request_rejects(argv: tuple[str, ...], problem: str) -> None:
    code, out = _request(*argv)
    assert code == 2
    assert f"petición rechazada: {problem}" in out


@pytest.mark.parametrize(
    "argv",
    [
        ("--action", "deploy", *BASE),
        ("--action", "submit", "--experiment", "shor", "--shots", "1024"),
        ("--action", "submit", "--experiment", "bell", "--shots", "100000"),
    ],
)
def test_check_request_rejects_values_outside_closed_lists(argv: tuple[str, ...]) -> None:
    with pytest.raises(SystemExit) as info:
        _request(*argv)
    assert info.value.code == 2
