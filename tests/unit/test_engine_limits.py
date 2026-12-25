"""Medición de límites por motor (#13): búsqueda, vigilante, CLI, informe y workflow."""

from __future__ import annotations

import itertools
import json
import sys
import time
from collections.abc import Callable
from pathlib import Path

import pytest

from umbral.benchmarking import limits_probe
from umbral.benchmarking.limits import (
    COMBOS,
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
from umbral.benchmarking.limits_watch import WatchLimits, run_watched
from umbral.engines.base import CapacityExceededError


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
        _child(code), 20, tmp_path / "r.json", WatchLimits(), available=lambda: next(readings)
    )
    assert result.cause == "memory"
    assert result.n == 20
    assert time.monotonic() - started < 5
    assert data == {}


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
