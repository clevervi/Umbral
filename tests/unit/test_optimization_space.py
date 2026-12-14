"""Pruebas del espacio de búsqueda declarativo, allowlist y corrección (#48, UMBRAL-0014)."""

from __future__ import annotations

import ast
import json
from pathlib import Path

import pytest

from umbral.core.contracts import Verdict
from umbral.engines import qsim as qsim_mod
from umbral.engines import tn as tn_mod
from umbral.optimization import (
    BoolParam,
    CategoricalParam,
    FloatParam,
    HardConstraint,
    IntParam,
    ObjectiveSpec,
    ObjectiveTerm,
    SearchSpace,
    builtin_engine_spaces,
    evaluate_candidate,
    loads_search_space_json,
    loads_search_space_toml,
    rank_evaluations,
    search_space_from_tunable_parameters,
    select_pareto_front,
    validate_target_path,
)

ROOT = Path(__file__).resolve().parents[2]


def test_builtin_spaces_match_adapter_tunable_parameters() -> None:
    """Requisito #48: incorpora los TUNABLE_PARAMETERS reales de qsim (#32) y tn (#35)."""
    spaces = builtin_engine_spaces()
    assert set(spaces) == {"qsim", "tn"}

    qsim_from_adapter = search_space_from_tunable_parameters(
        "qsim", "benchmarks/tuning/qsim.toml", qsim_mod.TUNABLE_PARAMETERS
    )
    assert spaces["qsim"].parameters == qsim_from_adapter.parameters

    tn_from_adapter = search_space_from_tunable_parameters(
        "tn", "benchmarks/tuning/tn.toml", tn_mod.TUNABLE_PARAMETERS
    )
    assert spaces["tn"].parameters == tn_from_adapter.parameters


def test_allowlist_accepts_config_and_rejects_code_or_workflows() -> None:
    assert (
        validate_target_path("src/umbral/engines/selection_rules.toml")
        == "src/umbral/engines/selection_rules.toml"
    )
    assert validate_target_path("experiments/grover.toml") == "experiments/grover.toml"
    assert validate_target_path("benchmarks/tuning/qsim.toml") == "benchmarks/tuning/qsim.toml"

    forbidden = [
        ".github/workflows/ci.yml",
        "pyproject.toml",
        "uv.lock",
        "src/umbral/engines/qsim.py",
        "src/umbral/hardware/ibm.py",
        "benchmarks/tuning/evil.py",
        "../experiments/grover.toml",
        "/etc/passwd",
        r"benchmarks\tuning\qsim.toml",
        "",
    ]
    for path in forbidden:
        with pytest.raises(ValueError, match=r"target_path"):
            validate_target_path(path)


def test_sampling_is_deterministic_and_always_within_domains() -> None:
    space = SearchSpace(
        name="mix",
        target_path="benchmarks/tuning/mix.toml",
        parameters=(
            IntParam("threads", 1, 64, log_scale=True),
            IntParam("even_step", 2, 20, step=2),
            FloatParam("cutoff", 1e-6, 1e-1, log_scale=True),
            CategoricalParam("opt", ("auto", "greedy")),
            BoolParam("twirl", default=False),
        ),
    )
    sample_a = space.sample_many(100, seed=48)
    sample_b = space.sample_many(100, seed=48)
    assert sample_a == sample_b
    for cand in sample_a:
        validated = space.validate_candidate(cand)
        assert validated == cand

    with pytest.raises(ValueError, match=r"se esperaba int"):
        space.validate_candidate({**space.default_candidate(), "threads": True})
    with pytest.raises(ValueError, match=r"no respeta step"):
        space.validate_candidate({**space.default_candidate(), "even_step": 3})
    with pytest.raises(ValueError, match=r"fuera del espacio"):
        space.validate_candidate({**space.default_candidate(), "extra": 1})
    with pytest.raises(ValueError, match=r"faltantes"):
        space.validate_candidate({"threads": 1})


def test_failed_correctness_is_always_discarded_regardless_of_speed() -> None:
    """Requisito #48: un candidato que falla corrección se descarta siempre."""
    tn_space = builtin_engine_spaces()["tn"]
    c_fast_wrong = {"optimizer": "greedy", "max_bond": 4}
    c_inconc = {"optimizer": "auto", "max_bond": 8}
    c_low_fid = {"optimizer": "greedy", "max_bond": 16}
    c_good_fast = {"optimizer": "random-greedy", "max_bond": 64}
    c_good_low_mem = {"optimizer": "hyper-greedy", "max_bond": 32}
    c_good_dominated = {"optimizer": "auto", "max_bond": 128}

    ev_wrong = evaluate_candidate(
        tn_space,
        c_fast_wrong,
        {"wall_s_median": 1e-9, "peak_rss_bytes_median": 1.0, "fidelity_median": 1.0},
        Verdict("fail", "amplitud incorrecta"),
    )
    assert ev_wrong.feasible is False
    assert ev_wrong.scalar_score is None
    assert ev_wrong.objective_vector is None
    assert any("corrección fallida" in r for r in ev_wrong.discard_reasons)

    ev_inconc = evaluate_candidate(
        tn_space,
        c_inconc,
        {"wall_s_median": 1e-9, "peak_rss_bytes_median": 1.0, "fidelity_median": 1.0},
        Verdict("inconclusive", "sin evidencia"),
    )
    assert ev_inconc.feasible is False

    ev_low_fid = evaluate_candidate(
        tn_space,
        c_low_fid,
        {"wall_s_median": 0.001, "peak_rss_bytes_median": 10.0, "fidelity_median": 0.90},
        Verdict("pass", "ok"),
    )
    assert ev_low_fid.feasible is False
    assert any("restricción incumplida" in r for r in ev_low_fid.discard_reasons)

    ev_fast = evaluate_candidate(
        tn_space,
        c_good_fast,
        {"wall_s_median": 0.05, "peak_rss_bytes_median": 200.0, "fidelity_median": 0.999},
        Verdict("pass", "ok"),
    )
    ev_mem = evaluate_candidate(
        tn_space,
        c_good_low_mem,
        {"wall_s_median": 0.12, "peak_rss_bytes_median": 100.0, "fidelity_median": 0.995},
        Verdict("pass", "ok"),
    )
    ev_dom = evaluate_candidate(
        tn_space,
        c_good_dominated,
        {"wall_s_median": 0.20, "peak_rss_bytes_median": 300.0, "fidelity_median": 0.991},
        Verdict("pass", "ok"),
    )

    all_evals = [ev_wrong, ev_inconc, ev_low_fid, ev_fast, ev_mem, ev_dom]
    ranked = rank_evaluations(all_evals)
    assert all(ev.feasible for ev in ranked)
    assert len(ranked) == 3

    front = select_pareto_front(all_evals)
    assert all(ev.feasible for ev in front)
    assert {ev.candidate["optimizer"] for ev in front} == {"random-greedy", "hyper-greedy"}


def test_toml_and_json_declarative_roundtrip() -> None:
    toml_doc = """
schema_version = 1
name = "qsim_custom"
target_path = "benchmarks/tuning/qsim.toml"
description = "Espacio TOML de prueba"

[[parameters]]
name = "cpu_threads"
type = "int"
low = 1
high = 16
default = 4

[[parameters]]
name = "max_fused_gate_size"
type = "int"
low = 1
high = 6
default = 2

[objective]
[[objective.terms]]
metric = "wall_s_median"
direction = "minimize"
weight = 1.0

[[objective.constraints]]
metric = "peak_rss_bytes_median"
op = "<="
threshold = 8000000000.0
"""
    from_toml = loads_search_space_toml(toml_doc)
    encoded = json.dumps(from_toml.to_dict(), sort_keys=True)
    from_json = loads_search_space_json(encoded)
    assert from_json == from_toml
    assert from_toml.default_candidate() == {"cpu_threads": 4, "max_fused_gate_size": 2}
    assert from_toml.objective == ObjectiveSpec(
        terms=(ObjectiveTerm("wall_s_median", "minimize", 1.0),),
        constraints=(HardConstraint("peak_rss_bytes_median", "<=", 8e9),),
    )


def test_optimization_module_respects_architecture_import_boundary() -> None:
    """ARCHITECTURE §2: umbral.optimization solo importa core y benchmarking (nunca engines/qpu)."""
    forbidden = ("umbral.engines", "umbral.hardware", "umbral.research")
    for py_file in (ROOT / "src" / "umbral" / "optimization").glob("*.py"):
        tree = ast.parse(py_file.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom) and node.module:
                assert not node.module.startswith(forbidden), f"{py_file}: {node.module}"
            if isinstance(node, ast.Import):
                for alias in node.names:
                    assert not alias.name.startswith(forbidden), f"{py_file}: {alias.name}"
