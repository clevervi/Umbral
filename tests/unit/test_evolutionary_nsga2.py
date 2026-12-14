"""Pruebas de búsqueda evolutiva multiobjetivo NSGA-II y benchmark ZDT1 (#51, M6)."""

from __future__ import annotations

import io
import json
import math
from collections.abc import Mapping
from pathlib import Path
from xml.etree import ElementTree

import pytest

from umbral.__main__ import build_parser
from umbral.cli import dispatch as cli_dispatch
from umbral.core.contracts import Verdict
from umbral.optimization.evolutionary import (
    NSGA2Options,
    crowding_distance,
    fast_non_dominated_sort,
    load_pareto_front_json,
    nsga2_search,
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
from umbral.reporting.plots import ChartMeta, ParetoPoint, plot_pareto_svg


def _zdt1_space(n_vars: int = 8) -> SearchSpace:
    """Problema estándar ZDT1 (Deb et al., 2002): frente exacto f2 = 1 - sqrt(f1)."""
    params = tuple(FloatParam(f"x{i}", low=0.0, high=1.0, default=0.5) for i in range(n_vars))
    return SearchSpace(
        name="zdt1",
        target_path="benchmarks/tuning/zdt1.toml",
        parameters=params,
        objective=ObjectiveSpec(
            terms=(
                ObjectiveTerm("f1", "minimize"),
                ObjectiveTerm("f2", "minimize"),
            )
        ),
    )


def _zdt1_eval(cand: Mapping[str, ParamValue], seed: int) -> tuple[dict[str, float], Verdict]:
    del seed
    xs = [float(cand[f"x{i}"]) for i in range(len(cand))]
    f1 = xs[0]
    g = 1.0 + (9.0 / float(len(xs) - 1)) * math.fsum(xs[1:])
    f2 = g * (1.0 - math.sqrt(f1 / g))
    return {"f1": f1, "f2": f2}, Verdict("pass", "ok")


def test_fast_non_dominated_sort_and_crowding_distance() -> None:
    vectors = [
        (1.0, 4.0),  # F0 extremo
        (2.0, 2.0),  # F0 interior
        (4.0, 1.0),  # F0 extremo
        (3.0, 3.0),  # F1 dominado por (2, 2)
        (5.0, 5.0),  # F2 dominado por todos
    ]
    fronts = fast_non_dominated_sort(vectors)
    assert [set(f) for f in fronts] == [{0, 1, 2}, {3}, {4}]

    dists = crowding_distance(vectors, fronts[0])
    assert math.isinf(dists[0])
    assert math.isinf(dists[2])
    assert math.isfinite(dists[1])
    assert dists[1] > 0.0


def test_nsga2_converges_on_zdt1_persists_reproducibly_and_plots_svg(tmp_path: Path) -> None:
    """Prueba requerida (#51): convergencia en ZDT1, persistencia reproducible y SVG."""
    space = _zdt1_space(n_vars=8)
    pareto1 = tmp_path / "pareto1.json"
    pareto2 = tmp_path / "pareto2.json"
    trials1 = tmp_path / "trials1.jsonl"
    trials2 = tmp_path / "trials2.jsonl"

    run1 = nsga2_search(
        space,
        _zdt1_eval,
        options=NSGA2Options(
            search=SearchOptions(
                budget=Budget(max_trials=1200),
                seed=7,
                include_default=False,
                out_jsonl=trials1,
                clock=lambda: 0.0,
            ),
            population_size=24,
            pareto_out_json=pareto1,
        ),
    )
    run2 = nsga2_search(
        space,
        _zdt1_eval,
        options=NSGA2Options(
            search=SearchOptions(
                budget=Budget(max_trials=1200),
                seed=7,
                include_default=False,
                out_jsonl=trials2,
                clock=lambda: 0.0,
            ),
            population_size=24,
            pareto_out_json=pareto2,
        ),
    )

    assert run1.strategy == "nsga2"
    assert run1.stop_reason == "max_trials"
    assert len(run1.trials) == 1200
    assert len(run2.pareto_trials) == len(run1.pareto_trials)
    assert pareto1.read_text(encoding="utf-8") == pareto2.read_text(encoding="utf-8")
    assert trials1.read_text(encoding="utf-8") == trials2.read_text(encoding="utf-8")
    assert len(load_trials_jsonl(trials1)) == 1200

    persisted = load_pareto_front_json(pareto1)
    assert persisted["pareto_count"] == len(run1.pareto_trials)
    assert len(run1.pareto_trials) >= 10

    # Convergencia al frente analítico verdadero f2 = 1 - sqrt(f1) y cobertura de [0, 1].
    f1_vals: list[float] = []
    errors: list[float] = []
    points: list[ParetoPoint] = []
    for rec in run1.pareto_trials:
        f1 = rec.evaluation.metrics["f1"]
        f2 = rec.evaluation.metrics["f2"]
        f1_vals.append(f1)
        errors.append(abs(f2 - (1.0 - math.sqrt(f1))))
        points.append(
            ParetoPoint(
                x=f1,
                x_low=f1,
                x_high=f1,
                y=f2,
                y_low=f2,
                y_high=f2,
                label=f"t{rec.trial_index}",
                run_id=f"zdt1-trial-{rec.trial_index}",
            )
        )

    mean_err = math.fsum(errors) / float(len(errors))
    spread = max(f1_vals) - min(f1_vals)
    assert mean_err < 0.08, f"error medio al frente ZDT1 demasiado alto: {mean_err:.4f}"
    assert spread >= 0.65, f"cobertura del frente ZDT1 insuficiente: {spread:.4f}"

    # Visualización del frente de Pareto en SVG vía umbral.reporting.plots.
    svg = plot_pareto_svg(
        points,
        ChartMeta(
            title="Frente de Pareto NSGA-II en ZDT1",
            x_label="f1",
            y_label="f2",
            result_kind="simulated",
            evidence_class="simulated",
            uncertainty_label="evaluación determinista (banda 0)",
            run_ids=("nsga2-zdt1-seed7",),
        ),
        x_direction="min",
        y_direction="min",
    )
    assert "pareto-frontier" in svg
    root = ElementTree.fromstring(svg)  # noqa: S314 - SVG generado localmente por plot_pareto_svg
    assert root.tag.endswith("svg")


def test_nsga2_multiobjective_tradeoff_respects_correctness_gate() -> None:
    """Explora compromiso tiempo/memoria/fidelidad respetando la puerta de corrección."""
    space = SearchSpace(
        name="tn-pareto",
        target_path="benchmarks/tuning/tn.toml",
        parameters=(
            IntParam("max_bond", low=4, high=64, step=4, default=16),
            CategoricalParam("optimizer", choices=("greedy", "auto-hq"), default="greedy"),
            BoolParam("compress", default=True),
        ),
        objective=ObjectiveSpec(
            terms=(
                ObjectiveTerm("wall_s", "minimize"),
                ObjectiveTerm("memory_mb", "minimize"),
                ObjectiveTerm("fidelity", "maximize"),
            ),
            constraints=(HardConstraint("memory_mb", "<=", 600.0),),
        ),
    )

    def eval_tn(cand: Mapping[str, ParamValue], seed: int) -> tuple[dict[str, float], Verdict]:
        del seed
        bond = int(cand["max_bond"])
        opt = str(cand["optimizer"])
        comp = bool(cand["compress"])
        if bond == 64 and not comp:
            raise RuntimeError("oom")
        if bond < 8:
            return {"wall_s": 0.1, "memory_mb": 20.0, "fidelity": 0.4}, Verdict("fail", "baja")
        factor = 0.8 if opt == "auto-hq" else 1.0
        wall_s = (0.05 + 0.02 * bond) * factor
        memory_mb = 12.0 * bond * (0.85 if comp else 1.15)
        fidelity = 1.0 - 0.5 / float(bond)
        metrics = {"wall_s": wall_s, "memory_mb": memory_mb, "fidelity": fidelity}
        return metrics, Verdict("pass", "ok")

    run = nsga2_search(
        space,
        eval_tn,
        options=NSGA2Options(
            search=SearchOptions(budget=Budget(max_trials=48), seed=11),
            population_size=12,
        ),
    )
    assert len(run.trials) == 48
    assert len(run.pareto_trials) >= 3
    for rec in run.pareto_trials:
        assert rec.evaluation.feasible
        assert rec.evaluation.verdict.status == "pass"
        assert rec.evaluation.metrics["memory_mb"] <= 600.0


def test_nsga2_options_validation_and_cli_strategy(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="population_size"):
        NSGA2Options(population_size=2)
    with pytest.raises(ValueError, match="crossover_prob"):
        NSGA2Options(crossover_prob=1.5)
    with pytest.raises(ValueError, match="mutation_prob"):
        NSGA2Options(mutation_prob=-0.1)
    with pytest.raises(ValueError, match="eta_crossover"):
        NSGA2Options(eta_crossover=0.0)
    with pytest.raises(ValueError, match="eta_mutation"):
        NSGA2Options(eta_mutation=-1.0)

    out_dir = tmp_path / "tune-nsga2"
    out_buf = io.StringIO()
    err_buf = io.StringIO()
    argv = [
        "tune",
        "tn",
        "--engine",
        "reference",
        "--strategy",
        "nsga2",
        "--trials",
        "8",
        "--seed",
        "5",
        "--out",
        str(out_dir),
    ]
    rc = cli_dispatch(build_parser().parse_args(argv), out=out_buf, err=err_buf)
    assert rc == 0, err_buf.getvalue()
    summary = json.loads(out_buf.getvalue())
    assert summary["strategy"] == "nsga2"
    assert summary["evaluation_mode"] == "real_simulator"
    assert summary["trials_completed"] == 8
    assert (out_dir / "trials.jsonl").exists()
    assert (out_dir / "pareto-front.json").exists()
