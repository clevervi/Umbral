"""Pruebas y benchmarks con semilla para optimización bayesiana TPE (#50, UMBRAL-0015)."""

from __future__ import annotations

import io
import json
import math
from collections.abc import Mapping
from pathlib import Path

import pytest

from umbral.__main__ import build_parser
from umbral.cli import dispatch as cli_dispatch
from umbral.core.contracts import Verdict
from umbral.optimization.bayesian import (
    TPEOptions,
    compare_tpe_vs_random,
    tpe_search,
)
from umbral.optimization.harness import Budget, SearchOptions, load_trials_jsonl
from umbral.optimization.space import (
    BoolParam,
    CategoricalParam,
    FloatParam,
    HardConstraint,
    IntParam,
    ObjectiveSpec,
    ObjectiveTerm,
    ParamValue,
    SearchSpace,
)


def _synthetic_mixed_space() -> SearchSpace:
    """Espacio 4D mixto (continuo lineal, continuo log, entero y categórico)."""
    return SearchSpace(
        name="synthetic-mixed-4d",
        target_path="benchmarks/tuning/synthetic.toml",
        parameters=(
            FloatParam("x", low=-5.0, high=5.0, default=4.0),
            FloatParam("lr", low=1e-3, high=1.0, log_scale=True, default=0.5),
            IntParam("k", low=1, high=32, default=28),
            CategoricalParam("mode", choices=("slow", "medium", "fast", "legacy"), default="slow"),
        ),
        objective=ObjectiveSpec(terms=(ObjectiveTerm("loss", "minimize"),)),
    )


def _synthetic_mixed_eval(
    cand: Mapping[str, ParamValue], seed: int
) -> tuple[dict[str, float], Verdict]:
    del seed
    x = float(cand["x"])
    lr = float(cand["lr"])
    k = int(cand["k"])
    mode = str(cand["mode"])
    mode_penalty = {"fast": 0.0, "medium": 2.5, "slow": 5.0, "legacy": 8.0}[mode]
    # Mínimo global único en x=1.25, lr=0.02, k=6, mode="fast" (loss=0).
    loss = (
        (x - 1.25) ** 2
        + 2.0 * (math.log10(lr) - math.log10(0.02)) ** 2
        + ((k - 6) / 4.0) ** 2
        + mode_penalty
    )
    return {"loss": loss}, Verdict("pass", "ok")


def _engine_tuning_space() -> SearchSpace:
    """Caso realista de ajuste de parámetros de motor (qsim/tn) con restricción dura."""
    return SearchSpace(
        name="engine-config-tuning",
        target_path="benchmarks/tuning/qsim.toml",
        parameters=(
            IntParam("cpu_threads", low=1, high=16, default=1),
            IntParam("max_fused_gate_size", low=2, high=6, default=2),
            IntParam("max_bond", low=4, high=128, step=4, default=4),
            CategoricalParam(
                "optimizer",
                choices=("greedy", "auto-hq", "random-greedy", "kahypar"),
                default="greedy",
            ),
            BoolParam("compress", default=False),
        ),
        objective=ObjectiveSpec(
            terms=(ObjectiveTerm("wall_s", "minimize"),),
            constraints=(HardConstraint("memory_mb", "<=", 8000.0),),
        ),
    )


def _engine_tuning_eval(
    cand: Mapping[str, ParamValue], seed: int
) -> tuple[dict[str, float], Verdict]:
    del seed
    threads = int(cand["cpu_threads"])
    fused = int(cand["max_fused_gate_size"])
    bond = int(cand["max_bond"])
    opt = str(cand["optimizer"])
    compress = bool(cand["compress"])

    # Región no factible: bond muy alto junto con fusión alta excede 8 GB o falla precisión.
    memory_mb = 512.0 + float(bond) * (30.0 + 18.0 * float(fused))
    if bond < 16 and not compress:
        return {"wall_s": 9.9, "memory_mb": memory_mb}, Verdict("fail", "truncamiento excesivo")

    opt_factor = {"auto-hq": 0.72, "random-greedy": 0.95, "greedy": 1.35, "kahypar": 1.15}[opt]
    thread_term = abs(threads - 4) * 0.28
    fused_term = abs(fused - 4) * 0.45
    bond_term = abs(bond - 32) * 0.035
    comp_bonus = 0.0 if compress else 0.55
    wall_s = (0.40 + thread_term + fused_term + bond_term + comp_bonus) * opt_factor
    return {"wall_s": wall_s, "memory_mb": memory_mb}, Verdict("pass", "ok")


def test_tpe_is_deterministic_and_persists_jsonl(tmp_path: Path) -> None:
    space = _synthetic_mixed_space()
    out1 = tmp_path / "run1.jsonl"
    out2 = tmp_path / "run2.jsonl"

    run1 = tpe_search(
        space,
        _synthetic_mixed_eval,
        options=TPEOptions(
            search=SearchOptions(
                budget=Budget(max_trials=20),
                seed=42,
                out_jsonl=out1,
                clock=lambda: 0.0,
            ),
            startup_trials=6,
        ),
    )
    run2 = tpe_search(
        space,
        _synthetic_mixed_eval,
        options=TPEOptions(
            search=SearchOptions(
                budget=Budget(max_trials=20),
                seed=42,
                out_jsonl=out2,
                clock=lambda: 0.0,
            ),
            startup_trials=6,
        ),
    )

    assert run1.strategy == "tpe"
    assert run1.stop_reason == "max_trials"
    assert len(run1.trials) == 20
    assert run1.best_trial is not None
    assert run2.best_trial is not None
    assert run1.best_trial.evaluation.candidate == run2.best_trial.evaluation.candidate
    assert run1.best_trial.evaluation.scalar_score == run2.best_trial.evaluation.scalar_score
    assert out1.read_text(encoding="utf-8") == out2.read_text(encoding="utf-8")
    assert len(load_trials_jsonl(out1)) == 20


def test_tpe_respects_correctness_gate_and_isolates_exceptions() -> None:
    space = _engine_tuning_space()

    def flaky_eval(cand: Mapping[str, ParamValue], seed: int) -> tuple[dict[str, float], Verdict]:
        if int(cand["cpu_threads"]) >= 12:
            raise RuntimeError("boom")
        return _engine_tuning_eval(cand, seed)

    run = tpe_search(
        space,
        flaky_eval,
        options=TPEOptions(
            search=SearchOptions(budget=Budget(max_trials=25), seed=7),
            startup_trials=6,
        ),
    )
    assert len(run.trials) == 25
    assert run.best_trial is not None
    assert run.best_trial.evaluation.feasible
    assert run.best_trial.evaluation.verdict.status == "pass"
    assert run.best_trial.evaluation.metrics["memory_mb"] <= 8000.0


def test_tpe_significantly_beats_random_on_synthetic_4d_benchmark() -> None:
    """Benchmark con semilla (#50): TPE supera a Random Search con p < 0,05 en 4D mixto."""
    cmp_res = compare_tpe_vs_random(
        _synthetic_mixed_space(),
        _synthetic_mixed_eval,
        seeds=range(10, 22),
        budget=Budget(max_trials=45),
        startup_trials=8,
    )
    assert cmp_res.tpe_median < cmp_res.random_median
    assert cmp_res.p_value < 0.05
    assert cmp_res.cliffs_delta < 0.0
    assert cmp_res.tpe_significantly_better
    assert cmp_res.to_dict()["tpe_significantly_better"] is True


def test_tpe_significantly_beats_random_on_engine_tuning_case() -> None:
    """Caso realista (#50): ajuste de parámetros de motor con restricción dura."""
    cmp_res = compare_tpe_vs_random(
        _engine_tuning_space(),
        _engine_tuning_eval,
        seeds=range(100, 112),
        budget=Budget(max_trials=40),
        startup_trials=8,
    )
    assert cmp_res.tpe_median < cmp_res.random_median
    assert cmp_res.p_value < 0.05
    assert cmp_res.tpe_significantly_better


def test_tpe_options_validation_and_cli_strategy_tpe(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="startup_trials"):
        TPEOptions(startup_trials=1)
    with pytest.raises(ValueError, match="gamma"):
        TPEOptions(gamma=0.9)
    with pytest.raises(ValueError, match="n_ei_candidates"):
        TPEOptions(n_ei_candidates=1)
    with pytest.raises(ValueError, match="prior_weight"):
        TPEOptions(prior_weight=0.0)

    out_buf = io.StringIO()
    err_buf = io.StringIO()
    out_dir = tmp_path / "tune-tpe"
    argv = [
        "tune",
        "qsim",
        "--engine",
        "reference",
        "--strategy",
        "tpe",
        "--trials",
        "6",
        "--seed",
        "3",
        "--out",
        str(out_dir),
    ]
    args = build_parser().parse_args(argv)
    rc = cli_dispatch(args, out=out_buf, err=err_buf)
    assert rc == 0, err_buf.getvalue()
    summary = json.loads(out_buf.getvalue())
    assert summary["strategy"] == "tpe"
    assert summary["evaluation_mode"] == "real_simulator"
    assert summary["trials_completed"] == 6
    assert (out_dir / "trials.jsonl").exists()
    assert (out_dir / "tuning-summary.json").exists()
