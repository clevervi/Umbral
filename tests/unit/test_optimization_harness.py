"""Pruebas del harness de evaluación y Random Search reproducible (#49, UMBRAL-0014)."""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path

import pytest

from umbral.core.contracts import Verdict
from umbral.optimization import (
    Budget,
    FloatParam,
    IntParam,
    ObjectiveSpec,
    ObjectiveTerm,
    ParamValue,
    SearchOptions,
    SearchSpace,
    load_trials_jsonl,
    random_search,
)


def _synthetic_space() -> SearchSpace:
    return SearchSpace(
        name="synthetic_bowl",
        target_path="benchmarks/tuning/synthetic.toml",
        parameters=(
            FloatParam("x", -5.0, 5.0, default=4.0),
            FloatParam("y", -5.0, 5.0, default=-4.0),
            IntParam("k", 1, 5, default=5),
        ),
        objective=ObjectiveSpec((ObjectiveTerm("loss", "minimize"),)),
    )


def test_random_search_finds_known_synthetic_optimum_and_ignores_invalid_trap() -> None:
    """Función objetivo sintética con óptimo conocido en (x=1.5, y=-0.5, k=2) y trampa inválida."""
    space = _synthetic_space()

    def _eval(cand: Mapping[str, ParamValue], seed: int) -> tuple[dict[str, float], Verdict]:
        del seed
        x = float(cand["x"])
        y = float(cand["y"])
        k = int(cand["k"])
        # Región trampa con pérdida -1000 pero corrección fallida: debe descartarse siempre.
        if x < -2.0:
            return {"loss": -1000.0}, Verdict("fail", "región inválida")
        loss = (x - 1.5) ** 2 + (y + 0.5) ** 2 + (k - 2) ** 2
        return {"loss": loss}, Verdict("pass", "ok")

    run = random_search(
        space,
        _eval,
        options=SearchOptions(budget=Budget(max_trials=250), seed=49),
    )
    assert len(run.trials) == 250
    assert run.stop_reason == "max_trials"
    assert run.best_trial is not None
    assert run.best_trial.evaluation.feasible is True
    assert run.best_trial.evaluation.scalar_score is not None
    # El mejor candidato factible se acerca al mínimo global 0 y nunca cae en la trampa -1000.
    assert 0.0 <= run.best_trial.evaluation.scalar_score < 0.35
    assert float(run.best_trial.evaluation.candidate["x"]) >= -2.0


def test_random_search_is_strictly_reproducible_by_seed_and_persists_jsonl(tmp_path: Path) -> None:
    space = _synthetic_space()

    def _eval(cand: Mapping[str, ParamValue], seed: int) -> tuple[dict[str, float], Verdict]:
        loss = float(cand["x"]) ** 2 + float(cand["y"]) ** 2 + (seed % 7) * 1e-4
        return {"loss": loss}, Verdict("pass", "ok")

    jsonl_a = tmp_path / "a.jsonl"
    jsonl_b = tmp_path / "b.jsonl"
    run_a = random_search(
        space,
        _eval,
        options=SearchOptions(budget=Budget(max_trials=15), seed=123, out_jsonl=jsonl_a),
    )
    run_b = random_search(
        space,
        _eval,
        options=SearchOptions(budget=Budget(max_trials=15), seed=123, out_jsonl=jsonl_b),
    )

    assert [t.evaluation.candidate for t in run_a.trials] == [
        t.evaluation.candidate for t in run_b.trials
    ]
    assert [t.evaluation.scalar_score for t in run_a.trials] == [
        t.evaluation.scalar_score for t in run_b.trials
    ]
    rows_a = load_trials_jsonl(jsonl_a)
    assert len(rows_a) == 15
    assert rows_a[0]["trial_index"] == 0
    assert rows_a[0]["candidate"] == space.default_candidate()


def test_random_search_respects_time_budget_within_five_percent() -> None:
    """Requisito #49: respeta max_wall_s con tolerancia <= 5 % usando reloj determinista."""
    space = _synthetic_space()
    now = 0.0

    def _clock() -> float:
        return now

    def _eval(cand: Mapping[str, ParamValue], seed: int) -> tuple[dict[str, float], Verdict]:
        nonlocal now
        del seed
        now += 0.5  # Cada ensayo consume 0.5 s virtuales.
        return {"loss": abs(float(cand["x"]))}, Verdict("pass", "ok")

    budget_s = 10.0
    run = random_search(
        space,
        _eval,
        options=SearchOptions(
            budget=Budget(max_trials=None, max_wall_s=budget_s),
            seed=7,
            clock=_clock,
        ),
    )
    assert run.stop_reason == "max_wall_s"
    assert len(run.trials) == 20
    assert abs(run.elapsed_s - budget_s) / budget_s <= 0.05


def test_harness_isolates_evaluator_exceptions() -> None:
    space = _synthetic_space()

    def _flaky_eval(cand: Mapping[str, ParamValue], seed: int) -> tuple[dict[str, float], Verdict]:
        del seed
        if int(cand["k"]) == 5:
            raise RuntimeError("boom controlado")
        return {"loss": abs(float(cand["x"]))}, Verdict("pass", "ok")

    run = random_search(
        space, _flaky_eval, options=SearchOptions(budget=Budget(max_trials=12), seed=3)
    )
    assert len(run.trials) == 12
    # El ensayo 0 usa default (k=5) y falla con excepción capturada sin abortar la búsqueda.
    assert run.trials[0].evaluation.feasible is False
    assert run.trials[0].error is not None
    assert "boom controlado" in run.trials[0].error
    assert run.best_trial is not None
    assert run.best_trial.evaluation.feasible is True


def test_budget_validation() -> None:
    with pytest.raises(ValueError, match=r"Budget requiere"):
        Budget(max_trials=None, max_wall_s=None)
    with pytest.raises(ValueError, match=r"max_trials"):
        Budget(max_trials=0)
    with pytest.raises(ValueError, match=r"max_wall_s"):
        Budget(max_trials=None, max_wall_s=-1.0)
