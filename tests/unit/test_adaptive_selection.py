"""Pruebas de selección adaptativa de backend basada en evidencia acumulada (#53, M6)."""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path

import pytest

from umbral.automation.proposals import validate_diff_text
from umbral.core.contracts import (
    Capability,
    EngineInfo,
    EngineOptions,
    EngineOutput,
    Environment,
    ResourceEstimate,
)
from umbral.engines.base import EngineRegistry
from umbral.engines.ir import Circuit, Op
from umbral.engines.selection import (
    SelectionConstraints,
    loads_selection_rules,
    select_backend,
)
from umbral.optimization.adaptive import (
    SELECTION_RULES_PATH,
    propose_rule_updates,
)
from umbral.optimization.knowledge import EnvironmentKey, EvidenceRun, KnowledgeBase
from umbral.optimization.space import IntParam, ObjectiveSpec, ObjectiveTerm, SearchSpace

RULES_FILE = Path(__file__).resolve().parents[2] / SELECTION_RULES_PATH


class _StubAdapter:
    """Adaptador sintético en memoria para verificar el cambio real de selección."""

    def __init__(self, name: str, *, precision: str = "complex128") -> None:
        self.name = name
        self._precision = precision

    def available(self) -> bool:
        return True

    def capabilities(self, env: Environment) -> Capability:
        del env
        prec = ("complex64",) if self._precision == "complex64" else ("complex128", "complex64")
        return Capability(
            methods=("statevector", "mps"),
            precisions=prec,
            clifford_only=False,
            supports_noise=False,
            max_qubits_hint=28,
        )

    def estimate(self, circuit: Circuit, opts: EngineOptions) -> ResourceEstimate:
        del opts
        return ResourceEstimate(
            memory_bytes=16 * (1 << circuit.num_qubits),
            feasible=True,
            reason="estimación sintética",
        )

    def run(self, circuit: Circuit, opts: EngineOptions, seed: int) -> EngineOutput:
        del circuit, opts, seed
        return EngineOutput(
            engine=EngineInfo(name=self.name, version="1.0.0"),
            probabilities={"0": 1.0},
        )


def _dummy_space(engine: str) -> SearchSpace:
    return SearchSpace(
        name=f"{engine}-tuning",
        target_path=f"benchmarks/tuning/{engine}.toml",
        parameters=(IntParam("cpu_threads", low=1, high=8),),
        objective=ObjectiveSpec(terms=(ObjectiveTerm("wall_s", "minimize"),)),
    )


def _seed_accepted_engine_evidence(
    kb: KnowledgeBase,
    *,
    engine: str,
    version: str,
    wall_runs: tuple[tuple[str, float, float], ...],
    experiment_id: str = "shor_order.v1",
) -> str:
    space = _dummy_space(engine)
    ek = EnvironmentKey(
        experiment_id=experiment_id,
        engine_name=engine,
        engine_version=version,
        cpu_model="x86_64",
        runner_image="ubuntu24:20261201",
    )
    entry_id = ""
    for run_id, wall_s, rel_change in wall_runs:
        entry = kb.record_evidence(
            space,
            ek,
            {"cpu_threads": 4},
            EvidenceRun(
                run_id=run_id,
                commit_sha="a" * 40,
                verdict_status="pass",
                comparison_verdict="improved",
                p_value=0.002,
                relative_change=rel_change,
                metrics={"wall_s": wall_s},
            ),
        )
        entry_id = entry.entry_id
    return entry_id


def test_synthetic_scenario_promotes_faster_engine_and_switches_selection() -> None:
    """Escenario sintético (#53): qsim supera a aer en >=2 runs -> propone reordenar reglas."""
    original_toml = RULES_FILE.read_text(encoding="utf-8")
    kb = KnowledgeBase()
    aer_eid = _seed_accepted_engine_evidence(
        kb,
        engine="aer",
        version="0.17.0",
        wall_runs=(("run-aer-1", 1.00, -0.05), ("run-aer-2", 1.02, -0.04)),
    )
    qsim_eid = _seed_accepted_engine_evidence(
        kb,
        engine="qsim",
        version="0.22.0",
        wall_runs=(("run-qsim-1", 0.62, -0.38), ("run-qsim-2", 0.64, -0.36)),
    )

    proposal = propose_rule_updates(
        original_toml,
        kb,
        experiment_id="shor_order.v1",
        current_engine_versions={"aer": "0.17.0", "qsim": "0.22.0"},
    )

    assert proposal.has_changes
    assert proposal.target_path == SELECTION_RULES_PATH
    assert validate_diff_text(proposal.diff_text) == (SELECTION_RULES_PATH,)

    promoted_names = [ch.rule_name for ch in proposal.changes if ch.kind == "reorder"]
    assert "statevector_qsim" in promoted_names
    for ch in proposal.changes:
        assert aer_eid in ch.supporting_entry_ids
        assert qsim_eid in ch.supporting_entry_ids
        for rid in ("run-aer-1", "run-aer-2", "run-qsim-1", "run-qsim-2"):
            assert rid in ch.supporting_run_ids
            assert rid in proposal.report_markdown
        assert ch.observed_gain > 0.30

    # Verifica que el archivo en disco nunca se modifica en caliente.
    assert RULES_FILE.read_text(encoding="utf-8") == original_toml

    # Comprueba que las reglas propuestas cambian realmente el backend elegido con explicabilidad.
    old_rules = loads_selection_rules(original_toml)
    new_rules = loads_selection_rules(proposal.proposed_toml)
    circuit_16q = Circuit(num_qubits=16, operations=(Op("t", (0,)), Op("cx", (0, 1))))

    reg = EngineRegistry()
    reg.register_factory("aer", lambda memory_limit_bytes=None: _StubAdapter("aer"))
    reg.register_factory(
        "qsim", lambda memory_limit_bytes=None: _StubAdapter("qsim", precision="complex64")
    )
    env: Mapping[str, object] = {"memory": {"available_bytes": 16 * 1024**3}}

    before_sel = select_backend(
        circuit_16q,
        registry=reg,
        env=env,  # type: ignore[arg-type]
        rules=old_rules,
        constraints=SelectionConstraints(),
    )
    after_sel = select_backend(
        circuit_16q,
        registry=reg,
        env=env,  # type: ignore[arg-type]
        rules=new_rules,
        constraints=SelectionConstraints(),
    )

    assert before_sel.engine_name == "aer"
    assert before_sel.rule_name == "statevector_aer"
    assert after_sel.engine_name == "qsim"
    assert after_sel.rule_name == "statevector_qsim"
    assert "statevector_qsim" in after_sel.selection_reason


def test_threshold_update_on_selection_rules_cites_evidence_and_validates_toml() -> None:
    original_toml = RULES_FILE.read_text(encoding="utf-8")
    rules_space = SearchSpace(
        name="selection-thresholds",
        target_path=SELECTION_RULES_PATH,
        parameters=(IntParam("shallow_large_tn.max_depth", low=10, high=40),),
        objective=ObjectiveSpec(terms=(ObjectiveTerm("wall_s", "minimize"),)),
    )
    ek = EnvironmentKey("grover.v1", "tn", "1.10.0")
    kb = KnowledgeBase()
    for rid in ("run-tn-1", "run-tn-2"):
        entry = kb.record_evidence(
            rules_space,
            ek,
            {"shallow_large_tn.max_depth": 26},
            EvidenceRun(
                run_id=rid,
                commit_sha="b" * 40,
                verdict_status="pass",
                comparison_verdict="improved",
                p_value=0.004,
                relative_change=-0.18,
                metrics={"wall_s": 0.41},
            ),
        )

    proposal = propose_rule_updates(original_toml, kb)
    assert proposal.has_changes
    assert len(proposal.changes) == 1
    change = proposal.changes[0]
    assert change.kind == "update_threshold"
    assert change.rule_name == "shallow_large_tn"
    assert change.before == "shallow_large_tn.max_depth = 20"
    assert change.after == "shallow_large_tn.max_depth = 26"
    assert change.supporting_entry_ids == (entry.entry_id,)
    assert set(change.supporting_run_ids) == {"run-tn-1", "run-tn-2"}
    assert validate_diff_text(proposal.diff_text) == (SELECTION_RULES_PATH,)

    parsed = loads_selection_rules(proposal.proposed_toml)
    tn_rule = next(r for r in parsed if r.name == "shallow_large_tn")
    assert tn_rule.max_depth == 26


def test_unaccepted_invalidated_or_below_threshold_evidence_produces_no_change() -> None:
    original_toml = RULES_FILE.read_text(encoding="utf-8")
    kb = KnowledgeBase()
    _seed_accepted_engine_evidence(
        kb,
        engine="aer",
        version="0.17.0",
        wall_runs=(("run-aer-1", 1.00, -0.05), ("run-aer-2", 1.00, -0.05)),
    )
    # Solo 1 ejecución para qsim -> estado "candidate", no "accepted".
    space_qsim = _dummy_space("qsim")
    kb.record_evidence(
        space_qsim,
        EnvironmentKey("shor_order.v1", "qsim", "0.22.0"),
        {"cpu_threads": 4},
        EvidenceRun(
            run_id="run-qsim-only-1",
            commit_sha="c" * 40,
            verdict_status="pass",
            comparison_verdict="improved",
            p_value=0.001,
            relative_change=-0.50,
            metrics={"wall_s": 0.40},
        ),
    )

    no_change_candidate = propose_rule_updates(original_toml, kb)
    assert not no_change_candidate.has_changes
    assert no_change_candidate.diff_text == ""

    # Añadimos segunda ejecución pero invalidamos por cambio de versión del motor.
    kb.record_evidence(
        space_qsim,
        EnvironmentKey("shor_order.v1", "qsim", "0.22.0"),
        {"cpu_threads": 4},
        EvidenceRun(
            run_id="run-qsim-2",
            commit_sha="c" * 40,
            verdict_status="pass",
            comparison_verdict="improved",
            p_value=0.001,
            relative_change=-0.50,
            metrics={"wall_s": 0.40},
        ),
    )
    stale_version = propose_rule_updates(
        original_toml,
        kb,
        current_engine_versions={"aer": "0.17.0", "qsim": "0.23.0"},
    )
    assert not stale_version.has_changes

    kb.invalidate_for_engine_version("qsim", "0.23.0")
    after_invalidation = propose_rule_updates(original_toml, kb)
    assert not after_invalidation.has_changes


def test_rejects_negative_min_relative_gain_and_invalid_threshold_bounds() -> None:
    original_toml = RULES_FILE.read_text(encoding="utf-8")
    kb = KnowledgeBase()
    with pytest.raises(ValueError, match="min_relative_gain"):
        propose_rule_updates(original_toml, kb, min_relative_gain=-0.1)

    bad_space = SearchSpace(
        name="bad-bounds",
        target_path=SELECTION_RULES_PATH,
        parameters=(IntParam("statevector_aer.min_qubits", low=1, high=40),),
        objective=ObjectiveSpec(terms=(ObjectiveTerm("wall_s", "minimize"),)),
    )
    ek = EnvironmentKey("shor_order.v1", "aer", "0.17.0")
    for rid in ("bad-1", "bad-2"):
        kb.record_evidence(
            bad_space,
            ek,
            {"statevector_aer.min_qubits": 35},
            EvidenceRun(
                run_id=rid,
                commit_sha="d" * 40,
                verdict_status="pass",
                comparison_verdict="improved",
                p_value=0.005,
                relative_change=-0.10,
                metrics={"wall_s": 0.9},
            ),
        )
    with pytest.raises(ValueError, match="min_qubits"):
        propose_rule_updates(original_toml, kb)
