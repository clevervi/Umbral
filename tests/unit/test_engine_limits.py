"""Medición de límites por motor (#13): búsqueda, vigilante, CLI, informe y workflow."""

from __future__ import annotations

import fnmatch
import itertools
import json
import re
import sys
import time
from collections.abc import Callable, Mapping
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast

import pytest

from umbral.benchmarking import limits_probe
from umbral.benchmarking.limits import (
    COMBOS,
    FAMILIES,
    Cause,
    ProbeResult,
    applies,
    build_circuit,
    combo_from_key,
    find_limit,
    is_scalable,
)
from umbral.benchmarking.limits_probe import (
    check_finite,
    child_main,
    classify_error,
    tolerance,
    validate,
)
from umbral.benchmarking.limits_report import analyze, load_results, render_markdown
from umbral.benchmarking.limits_watch import WatchLimits, run_watched
from umbral.engines.base import CapacityExceededError

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))

import engine_limits  # noqa: E402


def _result(n: int, cause: Cause) -> ProbeResult:
    return ProbeResult(n=n, cause=cause, phase="run", wall_s=0.1, peak_rss_bytes=1)


def fake(limit: int) -> Callable[[int], ProbeResult]:
    return lambda n: _result(n, "ok" if n <= limit else "memory")


def flaky_at(size: int, limit: int) -> Callable[[int], ProbeResult]:
    """Como ``fake``, pero ``size`` solo funciona la primera vez."""
    seen = itertools.count()

    def probe(n: int) -> ProbeResult:
        if n == size and next(seen) > 0:
            return _result(n, "timeout")
        return fake(limit)(n)

    return probe


def never() -> bool:
    return False


# --- Combinaciones y circuitos -----------------------------------------------------------------


def test_combos_and_applicability() -> None:
    assert len(COMBOS) == 26
    assert len({c.key for c in COMBOS}) == 26
    assert all(combo_from_key(c.key) == c for c in COMBOS)
    assert not any(c.engine == "reference" and c.output == "native" for c in COMBOS)
    assert not applies(combo_from_key("stim-stabilizer-complex128-native"), "qft")
    assert applies(combo_from_key("aer-mps-complex128-native"), "qft")
    with pytest.raises(ValueError, match="aer-mps-complex128-native"):
        combo_from_key("nada")


def test_scalable_combos() -> None:
    scalable = {c.key for c in COMBOS if is_scalable(c)}
    assert scalable == {
        "aer-mps-complex128-native",
        "tn-mps-complex128-native",
        "tn-tn-contract-complex128-native",
        "aer-stabilizer-complex128-native",
        "stim-stabilizer-complex128-native",
        # Stim muestrea sin materializar 2^n: tampoco tiene un límite denso.
        "stim-stabilizer-complex128-shots",
    }


@pytest.mark.parametrize("family", ["ghz", "layers8", "layersn"])
def test_clifford_families(family: str) -> None:
    a = build_circuit(family, 12, clifford=True)  # pyright: ignore[reportArgumentType]
    assert a.is_clifford
    assert a == build_circuit(family, 12, clifford=True)  # pyright: ignore[reportArgumentType]


def test_layer_depths_and_qft() -> None:
    assert build_circuit("layers8", 12, clifford=False).count_ops()["ry"] == 8 * 12
    assert build_circuit("layersn", 12, clifford=False).count_ops()["ry"] == 12 * 12
    assert build_circuit("qft", 12, clifford=False).count_ops()["x"] == 6
    build_circuit("qft", 1100, clifford=False)  # 2 ** 1099 no cabe en un float


# --- Búsqueda ----------------------------------------------------------------------------------


def test_dense_limit_repeats_last_ok_and_first_failure() -> None:
    r = find_limit(fake(27), scalable=False, expired=never)
    assert (r.status, r.threshold, r.first_failure, r.cause) == ("threshold", 27, 28, "memory")
    ns = [p.n for p in r.probes]
    assert ns.count(27) == 3
    assert ns.count(28) == 3
    assert max(ns) == 28


@pytest.mark.parametrize("limit", [17, 20, 21, 23])
def test_dense_limit_fills_the_gaps_of_the_first_sizes(limit: int) -> None:
    r = find_limit(fake(limit), scalable=False, expired=never)
    assert (r.threshold, r.first_failure) == (limit, limit + 1)


def test_scalable_limit_brackets_within_ten_percent() -> None:
    r = find_limit(fake(700), scalable=True, expired=never)
    assert r.threshold is not None
    assert r.first_failure is not None
    assert r.threshold <= 700 < r.first_failure
    assert r.first_failure - r.threshold <= 0.1 * r.threshold


def test_scalable_without_failure_reports_no_limit() -> None:
    r = find_limit(fake(10**6), scalable=True, expired=never)
    assert (r.status, r.threshold, r.first_failure) == ("no_limit", None, None)
    assert [p.n for p in r.probes].count(4096) == 3


def test_failure_at_first_size() -> None:
    r = find_limit(fake(3), scalable=False, expired=never)
    assert (r.status, r.threshold, r.first_failure) == ("none_ok", None, 16)


def test_flaky_candidate_steps_down() -> None:
    r = find_limit(flaky_at(26, limit=26), scalable=False, expired=never)
    assert (r.threshold, r.first_failure, r.cause) == (25, 26, "timeout")


def test_expired_budget_never_publishes_threshold() -> None:
    calls = itertools.count()
    r = find_limit(fake(27), scalable=False, expired=lambda: next(calls) >= 5)
    assert r.status == "not_measured"
    assert r.threshold is None
    assert len(r.probes) == 5


# --- Ejecución de una prueba -------------------------------------------------------------------

REFERENCE = "reference-statevector-complex128-exact"


def test_classify_error() -> None:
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


def test_qsim_without_memory_for_the_state_is_memory(monkeypatch: pytest.MonkeyPatch) -> None:
    # qsim no lanza ningún error: devuelve una lista vacía de amplitudes.
    simulator = SimpleNamespace(compute_amplitudes=lambda *_a, **_k: [])
    qsimcirq = SimpleNamespace(QSimOptions=lambda **_k: None, QSimSimulator=lambda **_k: simulator)
    modules = {"cirq": SimpleNamespace(), "qsimcirq": qsimcirq}
    monkeypatch.setattr("importlib.import_module", modules.__getitem__)
    monkeypatch.setattr(limits_probe, "_to_cirq", lambda *_a: (None, []))
    combo = combo_from_key("qsim-statevector-complex64-native")
    with pytest.raises(MemoryError):
        limits_probe.execute(combo, build_circuit("ghz", 4, clifford=False), seed=13)


def test_zero_amplitude_is_valid_but_nan_is_not() -> None:
    check_finite(0j)
    check_finite({"00": 1.0})
    with pytest.raises(ValueError, match="no finita"):
        check_finite(complex("nan"))
    # Con NaN los adaptadores devuelven un diccionario vacío: ninguna entrada supera el corte.
    with pytest.raises(ValueError, match="vacía"):
        check_finite({})


def test_validate_rejects_wrong_output(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(limits_probe, "execute", lambda *_a, **_k: {"0000": 1.0})
    ok, _ = validate(combo_from_key(REFERENCE), "qft", 4, seed=13)
    assert not ok


def test_tolerance_follows_the_mps_cutoff() -> None:
    assert tolerance(combo_from_key("tn-mps-complex128-native")) == pytest.approx(1e-6)
    assert tolerance(combo_from_key("aer-mps-complex128-native")) == 1e-9
    assert tolerance(combo_from_key("qsim-statevector-complex64-exact")) == 1e-6


def _payload(mode: str, n: int) -> dict[str, object]:
    return {"combo": REFERENCE, "family": "qft", "n": n, "seed": 13, "mode": mode}


def test_child_main_records_phase_metrics_and_cause(tmp_path: Path) -> None:
    path = tmp_path / "r.json"
    child_main(_payload("probe", 6), path)
    data = json.loads(path.read_text(encoding="utf-8"))
    assert (data["cause"], data["phase"]) == ("ok", "run")
    assert data["gates"] == len(build_circuit("qft", 6, clifford=False).instructions)
    assert data["wall_s"] >= 0
    assert data["build_s"] >= 0
    assert data["translate_s"] is None  # en el uso actual va incluida en wall_s
    assert data["peak_rss_bytes"] > 0

    child_main(_payload("probe", 25), path)
    data = json.loads(path.read_text(encoding="utf-8"))
    assert (data["cause"], data["phase"]) == ("code_cap", "run")
    assert "25" in data["detail"]

    child_main(_payload("validate", 6), path)
    data = json.loads(path.read_text(encoding="utf-8"))
    assert data["cause"] == "ok"
    assert data["valid"] is True


# --- Vigilante ---------------------------------------------------------------------------------

linux_only = pytest.mark.skipif(sys.platform != "linux", reason="el vigilante usa /proc")


def _child(code: str, *args: str) -> list[str]:
    return [sys.executable, "-c", code, *args]


def _gone(pid: int) -> bool:
    """``True`` si el proceso terminó; un zombi sin recoger ya no ocupa memoria."""
    try:
        stat = Path(f"/proc/{pid}/stat").read_text(encoding="ascii", errors="replace")
    except OSError:
        return True
    return stat.rpartition(")")[2].split()[0] in {"Z", "X"}


@linux_only
def test_watch_kills_on_low_memory(tmp_path: Path) -> None:
    readings = itertools.chain([4 << 30, 4 << 30], itertools.repeat(1 << 29))
    code = "import time; b = bytearray(200 << 20); time.sleep(60)"
    started = time.monotonic()
    result, data = run_watched(
        _child(code),
        20,
        tmp_path / "r.json",
        WatchLimits(settle_s=0),
        available=lambda: next(readings),
    )
    assert result.cause == "memory"
    assert result.n == 20
    assert time.monotonic() - started < 5
    assert data == {}


@linux_only
def test_watch_waits_for_the_memory_of_a_killed_child(tmp_path: Path) -> None:
    """En la campaña, la prueba siguiente a un corte se cortó sin llegar a ejecutarse."""
    freed = time.monotonic() + 1.0
    used = itertools.count()

    def available() -> int:
        # 8 GiB libres al empezar; la prueba los gasta y tardan 1 s en volver.
        return 8 << 30 if next(used) == 0 or time.monotonic() > freed else 1 << 29

    path = tmp_path / "r.json"
    first, _ = run_watched(
        _child("import time; time.sleep(60)"), 29, path, WatchLimits(), available=available
    )
    assert first.cause == "memory"
    assert first.wall_s < 0.9  # la espera no cuenta como tiempo de la prueba
    ok = 'import sys; open(sys.argv[1], \'w\').write(\'{"cause": "ok", "phase": "run"}\')'
    second, _ = run_watched(_child(ok, str(path)), 4, path, WatchLimits(), available=available)
    assert second.cause == "ok"


@linux_only
def test_watch_stops_waiting_if_memory_never_returns(tmp_path: Path) -> None:
    readings = itertools.chain([8 << 30], itertools.repeat(1 << 29))
    started = time.monotonic()
    result, _ = run_watched(
        _child("import time; time.sleep(60)"),
        29,
        tmp_path / "r.json",
        WatchLimits(settle_s=0.5),
        available=lambda: next(readings),
    )
    assert result.cause == "memory"
    assert 0.5 <= time.monotonic() - started < 3


@linux_only
def test_watch_records_observed_memory_of_a_killed_child(tmp_path: Path) -> None:
    code = "import time; b = bytearray(b'x') * (200 << 20); time.sleep(60)"
    result, _ = run_watched(_child(code), 20, tmp_path / "r.json", WatchLimits(timeout_s=2))
    assert result.cause == "timeout"
    assert result.peak_rss_bytes > 200 << 20


@linux_only
def test_watch_timeout_kills_whole_group(tmp_path: Path) -> None:
    pid_file = tmp_path / "pid"
    code = (
        "import subprocess, sys, time;"
        "p = subprocess.Popen(['sleep', '60']);"
        "open(sys.argv[1], 'w').write(str(p.pid)); time.sleep(60)"
    )
    result, _ = run_watched(
        _child(code, str(pid_file)), 20, tmp_path / "r.json", WatchLimits(timeout_s=1)
    )
    assert result.cause == "timeout"
    deadline = time.monotonic() + 5
    grandchild = int(pid_file.read_text())
    while not _gone(grandchild) and time.monotonic() < deadline:
        time.sleep(0.05)
    assert _gone(grandchild)


@linux_only
def test_watch_kills_orphans_of_a_finished_child(tmp_path: Path) -> None:
    pid_file = tmp_path / "pid"
    code = (
        "import subprocess, sys;"
        "p = subprocess.Popen(['sleep', '60']);"
        "open(sys.argv[1], 'w').write(str(p.pid))"
    )
    run_watched(_child(code, str(pid_file)), 20, tmp_path / "r.json", WatchLimits())
    deadline = time.monotonic() + 5
    grandchild = int(pid_file.read_text())
    while not _gone(grandchild) and time.monotonic() < deadline:
        time.sleep(0.05)
    assert _gone(grandchild)


@linux_only
def test_watch_reads_result_despite_noisy_stdout(tmp_path: Path) -> None:
    path = tmp_path / "r.json"
    record = {"phase": "run", "cause": "ok", "wall_s": 1.5, "peak_rss_bytes": 1 << 40}
    code = "import sys; print('aviso' * 100000); open(sys.argv[1], 'w').write(sys.argv[2])"
    result, data = run_watched(_child(code, str(path), json.dumps(record)), 20, path, WatchLimits())
    assert (result.cause, result.phase, result.wall_s) == ("ok", "run", 1.5)
    assert result.peak_rss_bytes == 1 << 40
    assert data["cause"] == "ok"


@linux_only
def test_child_killed_by_system_is_memory(tmp_path: Path) -> None:
    code = "import os, signal; os.kill(os.getpid(), signal.SIGKILL)"
    result, _ = run_watched(_child(code), 20, tmp_path / "r.json", WatchLimits())
    assert result.cause == "memory"
    assert "SIGKILL" in result.detail


@linux_only
def test_child_crash_without_result_is_engine_error(tmp_path: Path) -> None:
    path = tmp_path / "r.json"
    path.write_text('{"cause": "ok", "phase": "run"}')  # resto de una prueba anterior
    code = "import sys; print('fallo', file=sys.stderr); sys.exit(3)"
    result, _ = run_watched(_child(code), 20, path, WatchLimits())
    assert result.cause == "engine_error"
    assert "fallo" in result.detail


@linux_only
def test_child_crash_after_reporting_success_is_not_ok(tmp_path: Path) -> None:
    path = tmp_path / "r.json"
    code = (
        "import os, signal, sys;"
        'open(sys.argv[1], \'w\').write(\'{"cause": "ok", "phase": "run"}\');'
        "os.kill(os.getpid(), signal.SIGSEGV)"
    )
    result, _ = run_watched(_child(code, str(path)), 20, path, WatchLimits())
    assert result.cause == "engine_error"
    assert "SIGSEGV" in result.detail


@linux_only
def test_library_abort_for_lack_of_memory_is_memory(tmp_path: Path) -> None:
    code = (
        "import os, sys;"
        "print(\"terminate called after throwing 'std::bad_alloc'\", file=sys.stderr, flush=True);"
        "os.abort()"
    )
    result, _ = run_watched(_child(code), 20, tmp_path / "r.json", WatchLimits())
    assert result.cause == "memory"
    assert "bad_alloc" in result.detail


# --- CLI ---------------------------------------------------------------------------------------


def _sweep(out: Path, *extra: str, key: str = REFERENCE, mode: str = "campaign") -> int:
    return engine_limits.main(
        ["sweep", "--combo", key, "--mode", mode, "--out-dir", str(out), *extra]
    )


def _summary(out: Path, key: str = REFERENCE) -> dict[str, Any]:
    return json.loads((out / f"{key}.json").read_text(encoding="utf-8"))


def _records(out: Path, key: str = REFERENCE) -> list[dict[str, Any]]:
    lines = (out / f"{key}.jsonl").read_text(encoding="utf-8").splitlines()
    return [json.loads(line) for line in lines]


def _fake_child(
    limit: int, *, valid: bool = True
) -> Callable[..., tuple[ProbeResult, dict[str, Any]]]:
    def run(payload: dict[str, Any], _path: Path) -> tuple[ProbeResult, dict[str, Any]]:
        if payload["mode"] == "validate":
            return _result(payload["n"], "ok"), {"valid": valid, "metric": 0.5}
        return fake(limit)(payload["n"]), {"build_s": 0.1, "gates": 3, "depth": 2}

    return run


def test_plan_modes(capsys: pytest.CaptureFixture[str]) -> None:
    assert engine_limits.main(["plan", "--mode", "campaign"]) == 0
    assert len(json.loads(capsys.readouterr().out)) == 26
    assert engine_limits.main(["plan", "--mode", "smoke"]) == 0
    assert json.loads(capsys.readouterr().out) == ["all"]


@linux_only
def test_smoke_sweep_reference(tmp_path: Path) -> None:
    assert _sweep(tmp_path, mode="smoke") == 0
    data = _summary(tmp_path)
    assert data["schema"] == "umbral.engine-limits.v1"
    assert set(data["families"]) == {"ghz", "qft", "layers8", "layersn"}
    for family in data["families"].values():
        assert family["valid"] is True
        assert family["status"] == "not_measured"
    records = _records(tmp_path)
    assert [r["n"] for r in records] == [12] * 4
    assert all(r["cause"] == "ok" and r["gates"] > 0 for r in records)


def test_campaign_sweep_writes_thresholds_and_records(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(engine_limits, "run_child", _fake_child(18))
    monkeypatch.setenv("GITHUB_SHA", "abc")
    monkeypatch.setenv("GITHUB_RUN_ID", "77")
    assert _sweep(tmp_path) == 0
    data = _summary(tmp_path)
    assert (data["git_sha"], data["run_id"]) == ("abc", "77")
    ghz = data["families"]["ghz"]
    assert (ghz["status"], ghz["threshold"], ghz["first_failure"]) == ("threshold", 18, 19)
    assert (ghz["cause"], ghz["failure_phase"], ghz["validation_n"]) == ("memory", "run", 16)
    assert {r["family"] for r in _records(tmp_path)} == {"ghz", "qft", "layers8", "layersn"}


def test_expired_deadline_keeps_partial_records(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(engine_limits, "run_child", _fake_child(18))
    assert _sweep(tmp_path, "--deadline-s", "0") == 0
    families = _summary(tmp_path)["families"]
    assert len(families) == 4
    assert all(f["status"] == "not_measured" and f["valid"] is None for f in families.values())


def test_invalid_validation_blocks_threshold(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(engine_limits, "run_child", _fake_child(18, valid=False))
    assert _sweep(tmp_path) == 0
    families = _summary(tmp_path)["families"]
    assert all(f["valid"] is False and f["threshold"] is None for f in families.values())
    assert _records(tmp_path) == []
    assert _sweep(tmp_path, mode="smoke") == 1


def test_stabilizer_sweep_skips_qft_and_validates_with_four_qubits(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    key = "stim-stabilizer-complex128-native"
    monkeypatch.setattr(engine_limits, "run_child", _fake_child(100))
    assert _sweep(tmp_path, key=key) == 0
    families = _summary(tmp_path, key)["families"]
    assert set(families) == {"ghz", "layers8", "layersn"}
    assert families["ghz"]["validation_n"] == 4


def test_unknown_combo_is_a_usage_error(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert _sweep(tmp_path, key="nada") == 2
    assert REFERENCE in capsys.readouterr().err


# --- Informe -----------------------------------------------------------------------------------


def _family(status: str = "threshold", **fields: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "status": status,
        "threshold": None,
        "first_failure": None,
        "cause": None,
        "failure_phase": None,
        "failure_detail": None,
        "valid": True,
        "validation_n": 16,
        "validation_metric": 0.0,
        "validation_detail": None,
    }
    if status == "threshold":
        base |= {"threshold": 24, "first_failure": 25, "cause": "memory", "failure_phase": "run"}
    return base | fields


def _job(key: str, **header: Any) -> dict[str, Any]:
    combo = combo_from_key(key)
    return {
        "schema": "umbral.engine-limits.v1",
        "combo": key,
        "mode": "campaign",
        "git_sha": "abc",
        "run_id": "77",
        "environment": {"cpu": {"model": "CPU X"}, "memory": {"total_bytes": 16 << 30}},
        "families": {f: _family() for f in FAMILIES if applies(combo, f)},
        **header,
    }


def _campaign() -> dict[str, dict[str, Any]]:
    return {c.key: _job(c.key) for c in COMBOS}


def _write_campaign(directory: Path, jobs: dict[str, dict[str, Any]]) -> None:
    for key, job in jobs.items():
        folder = directory / f"engine-limits-job-{key}"
        folder.mkdir(parents=True)
        (folder / f"{key}.json").write_text(json.dumps(job), encoding="utf-8")
        runs = ((16, "ok", 0.0), (20, "ok", 1.0), (20, "ok", 3.0), (22, "memory", 9.0))
        lines = [
            {"family": "ghz", "n": n, "cause": cause, "wall_s": wall, "peak_rss_bytes": n << 20}
            for n, cause, wall in runs
        ]
        text = "".join(json.dumps(line) + "\n" for line in lines)
        (folder / f"{key}.jsonl").write_text(text, encoding="utf-8")


def _row(report: str, *parts: str) -> str:
    return next(
        line
        for line in report.splitlines()
        if line.startswith("|") and all(p in line for p in parts)
    )


def test_complete_campaign_report(tmp_path: Path) -> None:
    _write_campaign(tmp_path / "in", _campaign())
    out = tmp_path / "out"
    assert engine_limits.main(["analyze", str(tmp_path / "in"), "--out-dir", str(out)]) == 0
    report = (out / "report.md").read_text(encoding="utf-8")
    assert _row(report, "aer · statevector · complex64", "GHZ").count("24 (memoria)") == 3
    assert "CPU X" in report
    assert "16.00 GiB" in report
    assert "no aplica" in _row(report, "stim · stabilizer", "QFT")
    analysis = json.loads((out / "analysis.json").read_text(encoding="utf-8"))
    assert analysis["missing"] == []
    svgs = sorted(p.name for p in (out / "curves").glob("*.svg"))
    # Los tamaños de miles de qubits van en su propio gráfico.
    assert "ghz-native-scalable-time.svg" in svgs
    assert "ghz-exact-dense-memory.svg" in svgs


def test_missing_job_is_reported_and_exit_code_is_one(tmp_path: Path) -> None:
    jobs = _campaign()
    missing = "qsim-statevector-complex64-shots"
    del jobs[missing]
    _write_campaign(tmp_path / "in", jobs)
    out = tmp_path / "out"
    assert engine_limits.main(["analyze", str(tmp_path / "in"), "--out-dir", str(out)]) == 1
    assert json.loads((out / "analysis.json").read_text(encoding="utf-8"))["missing"] == [missing]
    report = (out / "report.md").read_text(encoding="utf-8")
    assert missing in report
    assert "falta el job" in _row(report, "qsim", "GHZ")


def test_empty_campaign_still_writes_a_report(tmp_path: Path) -> None:
    (tmp_path / "in").mkdir()
    out = tmp_path / "out"
    assert engine_limits.main(["analyze", str(tmp_path / "in"), "--out-dir", str(out)]) == 1
    assert (out / "report.md").exists()


def test_umbral_limits_are_never_method_limits() -> None:
    jobs = _campaign()
    jobs["tn-mps-complex128-exact"]["families"]["ghz"]["cause"] = "code_cap"
    jobs["tn-mps-complex128-shots"]["families"]["ghz"]["cause"] = "estimate"
    jobs["tn-mps-complex128-native"]["families"]["ghz"] = _family("no_limit")
    row = _row(render_markdown(analyze(jobs)), "tn · mps", "GHZ")
    assert "24 (tope de UMBRAL)" in row
    assert "24 (estimación de UMBRAL)" in row
    assert "sin límite hasta 4096" in row


@pytest.mark.parametrize(
    ("phase", "text"),
    [("build", "al construir el circuito"), ("translate", "al traducir el circuito")],
)
def test_failure_before_simulating_is_not_blamed_on_the_engine(phase: str, text: str) -> None:
    jobs = _campaign()
    family = jobs["tn-mps-complex128-native"]["families"]["layersn"]
    family |= {"cause": "timeout", "failure_phase": phase}
    row = _row(render_markdown(analyze(jobs)), "tn · mps", "profundidad n")
    assert f"24 (tiempo, {text})" in row


def test_incomplete_states_have_their_own_text() -> None:
    jobs = _campaign()
    jobs["tn-mps-complex128-exact"]["families"]["ghz"] = _family("not_measured")
    jobs["tn-mps-complex128-shots"]["families"]["ghz"] = _family("none_ok", cause="timeout")
    row = _row(render_markdown(analyze(jobs)), "tn · mps", "GHZ")
    assert "no medido" in row
    assert "menos de 16 (tiempo)" in row


@pytest.mark.parametrize("field", ["git_sha", "run_id"])
def test_mixed_provenance_is_incompatible(field: str) -> None:
    jobs = _campaign()
    jobs["tn-mps-complex128-exact"][field] = "otro"
    assert any(field in str(item) for item in cast("list[str]", analyze(jobs)["incompatible"]))


def test_smoke_results_are_incompatible() -> None:
    jobs = _campaign()
    jobs["tn-mps-complex128-exact"]["mode"] = "smoke"
    assert analyze(jobs)["incompatible"]


def _proposal(analysis: Mapping[str, Any], key: str) -> dict[str, Any] | None:
    return next((p for p in analysis["proposals"] if p["combo"] == key), None)


def test_proposal_uses_worst_family() -> None:
    key = "aer-statevector-complex128-exact"
    jobs = _campaign()
    for family, limit in zip(FAMILIES, (28, 27, 27, 26), strict=True):
        jobs[key]["families"][family]["threshold"] = limit
    analysis = analyze(jobs)
    proposal = _proposal(analysis, key)
    assert proposal is not None
    assert proposal["max_qubits"] == 26
    assert _proposal(analysis, "aer-statevector-complex128-native") is None
    assert "no se aplican automáticamente" in render_markdown(analysis)


@pytest.mark.parametrize("entry", [_family(valid=False), _family("not_measured")])
def test_incomplete_or_invalid_combo_publishes_no_proposal(entry: dict[str, Any]) -> None:
    key = "aer-statevector-complex128-exact"
    jobs = _campaign()
    jobs[key]["families"]["qft"] = entry
    analysis = analyze(jobs)
    assert _proposal(analysis, key) is None
    if not entry["valid"]:
        assert "inválido" in _row(
            render_markdown(analysis), "aer · statevector · complex128", "QFT"
        )


def test_unfinished_validation_is_not_called_invalid() -> None:
    jobs = _campaign()
    entry = _family("not_measured", valid=False, validation_detail="cortado con 1 bytes")
    jobs["tn-mps-complex128-shots"]["families"]["ghz"] = entry
    row = _row(render_markdown(analyze(jobs)), "tn · mps", "GHZ")
    assert "validación no completada" in row
    assert "inválido" not in row


def test_output_is_deterministic() -> None:
    jobs = _campaign()
    backwards = dict(reversed(jobs.items()))
    assert json.dumps(analyze(jobs)) == json.dumps(analyze(backwards))


def test_load_results_rejects_duplicates(tmp_path: Path) -> None:
    key = "aer-statevector-complex128-exact"
    for name in ("a", "b"):
        (tmp_path / name).mkdir()
        (tmp_path / name / f"{key}.json").write_text(json.dumps(_job(key)), encoding="utf-8")
    with pytest.raises(ValueError, match="repetida"):
        load_results(tmp_path)


# --- Workflow ----------------------------------------------------------------------------------


def test_workflow_is_manual_and_minimal() -> None:
    text = (ROOT / ".github" / "workflows" / "engine-limits.yml").read_text(encoding="utf-8")
    assert "workflow_dispatch:" in text
    assert not re.search(r"^\s*(schedule|push|pull_request\w*):", text, re.M)
    assert re.search(r"^permissions: \{\}$", text, re.M)
    assert "write" not in text
    uses = re.findall(r"uses: \S+@(\S+)", text)
    assert uses
    assert all(re.fullmatch(r"[0-9a-f]{40}", ref) for ref in uses)
    assert "timeout-minutes: 60" in text
    assert "fail-fast: false" in text
    assert "enable-cache: true" not in text
    assert not re.search(r"run:.*\$\{\{", text)


def test_report_artifact_is_not_downloaded_as_a_job_result() -> None:
    """Al repetir los jobs fallidos, el informe anterior sigue entre los artefactos."""
    text = (ROOT / ".github" / "workflows" / "engine-limits.yml").read_text(encoding="utf-8")
    names = re.findall(r"^\s+name: (engine-limits-\S.*)$", text, re.M)
    found = re.search(r"pattern: (\S+)", text)
    assert found
    matched = [name for name in names if fnmatch.fnmatch(name, found.group(1))]
    assert len(names) == 2
    assert matched == ["engine-limits-job-${{ matrix.combo }}"]
