"""Pruebas de la base de conocimiento e invalidación por versión (#52, METHODOLOGY §3.5)."""

from __future__ import annotations

from pathlib import Path

import pytest

from umbral.core.environment import capture_environment
from umbral.optimization import (
    EnvironmentKey,
    EvidenceRun,
    KnowledgeBase,
    KnowledgeQuery,
    builtin_engine_spaces,
)


def _ev(
    run_id: str,
    *,
    verdict: str = "pass",
    comp: str = "improved",
    rel: float = -0.15,
    p_value: float = 0.004,
) -> EvidenceRun:
    return EvidenceRun(
        run_id=run_id,
        commit_sha="deadbeef1234",
        verdict_status=verdict,  # type: ignore[arg-type]
        comparison_verdict=comp,  # type: ignore[arg-type]
        p_value=p_value,
        relative_change=rel,
        metrics={"wall_s_median": 0.042, "peak_rss_bytes_median": 40_000_000.0},
        recorded_at="2026-12-14T10:00:00Z",
    )


def test_promotion_requires_correctness_improvement_and_two_independent_runs() -> None:
    space = builtin_engine_spaces()["qsim"]
    env_key = EnvironmentKey("grover.v1", "qsim", "0.22.1", "AMD EPYC", "ubuntu24:20260401")
    cand = {"cpu_threads": 4, "max_fused_gate_size": 3}
    kb = KnowledgeBase()

    # Una sola ejecución favorable nunca basta (METHODOLOGY §3.5, #52).
    e1 = kb.record_evidence(space, env_key, cand, _ev("run-001", rel=-0.12))
    assert e1.status == "candidate"
    assert kb.best_accepted(KnowledgeQuery("grover.v1", "qsim", engine_version="0.22.1")) is None

    # Repetir el mismo run_id se deduplica y sigue contando como 1 ejecución.
    e1_dup = kb.record_evidence(space, env_key, cand, _ev("run-001", rel=-0.12))
    assert e1_dup.status == "candidate"
    assert len(e1_dup.evidence_runs) == 1

    # Una segunda ejecución independiente con pass + improved promueve a accepted.
    e2 = kb.record_evidence(space, env_key, cand, _ev("run-002", rel=-0.14))
    assert e2.status == "accepted"
    assert len(e2.evidence_runs) == 2
    best = kb.best_accepted(KnowledgeQuery("grover.v1", "qsim", engine_version="0.22.1"))
    assert best is not None
    assert best.entry_id == e2.entry_id

    # Una configuración que falla corrección o regresa queda rejected.
    cand_bad = {"cpu_threads": 2, "max_fused_gate_size": 4}
    kb.record_evidence(space, env_key, cand_bad, _ev("run-003", verdict="pass", comp="improved"))
    rejected = kb.record_evidence(
        space, env_key, cand_bad, _ev("run-004", verdict="fail", comp="improved")
    )
    assert rejected.status == "rejected"

    cand_reg = {"cpu_threads": 8, "max_fused_gate_size": 2}
    regressed = kb.record_evidence(
        space, env_key, cand_reg, _ev("run-005", verdict="pass", comp="regressed", rel=0.18)
    )
    assert regressed.status == "rejected"

    # Dos ejecuciones inconclusive nunca promueven a accepted.
    cand_inc = {"cpu_threads": 1, "max_fused_gate_size": 1}
    kb.record_evidence(space, env_key, cand_inc, _ev("run-006", comp="inconclusive", rel=-0.01))
    still_cand = kb.record_evidence(
        space, env_key, cand_inc, _ev("run-007", comp="inconclusive", rel=-0.02)
    )
    assert still_cand.status == "candidate"


def test_invalidation_when_engine_version_changes() -> None:
    """Requisito #52: invalidación automática cuando cambia la versión del motor."""
    spaces = builtin_engine_spaces()
    qsim_key_old = EnvironmentKey("grover.v1", "qsim", "0.22.1", "EPYC", "ubuntu24:1")
    qsim_key_new = EnvironmentKey("grover.v1", "qsim", "0.23.0", "EPYC", "ubuntu24:1")
    tn_key = EnvironmentKey("grover.v1", "tn", "1.16.0", "EPYC", "ubuntu24:1")

    kb = KnowledgeBase()
    qsim_cand = {"cpu_threads": 4, "max_fused_gate_size": 4}
    tn_cand = {"optimizer": "greedy", "max_bond": 64}

    kb.record_evidence(spaces["qsim"], qsim_key_old, qsim_cand, _ev("q-1", rel=-0.20))
    kb.record_evidence(spaces["qsim"], qsim_key_old, qsim_cand, _ev("q-2", rel=-0.18))
    kb.record_evidence(spaces["tn"], tn_key, tn_cand, _ev("t-1", rel=-0.15))
    kb.record_evidence(spaces["tn"], tn_key, tn_cand, _ev("t-2", rel=-0.17))

    assert (
        kb.best_accepted(KnowledgeQuery("grover.v1", "qsim", engine_version="0.22.1")) is not None
    )

    # Cambia la versión de qsim a 0.23.0 -> invalida qsim 0.22.1 pero deja tn intacto.
    invalidated = kb.invalidate_for_engine_version("qsim", "0.23.0")
    assert len(invalidated) == 1
    assert invalidated[0].status == "invalidated"
    assert invalidated[0].invalidation_reason is not None
    assert "0.22.1 -> 0.23.0" in invalidated[0].invalidation_reason

    assert kb.best_accepted(KnowledgeQuery("grover.v1", "qsim")) is None
    assert kb.best_accepted(KnowledgeQuery("grover.v1", "qsim", engine_version="0.23.0")) is None
    assert kb.best_accepted(KnowledgeQuery("grover.v1", "tn", engine_version="1.16.0")) is not None

    # Nueva evidencia para qsim 0.23.0 se registra independientemente y puede aceptarse.
    kb.record_evidence(spaces["qsim"], qsim_key_new, qsim_cand, _ev("q-3", rel=-0.10))
    kb.record_evidence(spaces["qsim"], qsim_key_new, qsim_cand, _ev("q-4", rel=-0.11))
    fresh = kb.best_accepted(KnowledgeQuery("grover.v1", "qsim", engine_version="0.23.0"))
    assert fresh is not None
    assert fresh.env_key.engine_version == "0.23.0"


def test_environment_key_from_environment_v1_ranking_and_jsonl_roundtrip(tmp_path: Path) -> None:
    env = capture_environment(
        environ={
            "GITHUB_ACTIONS": "true",
            "ImageOS": "ubuntu24",
            "ImageVersion": "20260401.1",
        }
    )
    ek = EnvironmentKey.from_environment("shor_order.v1", "qsim", "0.22.1", env)
    assert ek.runner_image == "ubuntu24:20260401.1"

    space = builtin_engine_spaces()["qsim"]
    kb = KnowledgeBase()
    c_modest = {"cpu_threads": 2, "max_fused_gate_size": 2}
    c_better = {"cpu_threads": 4, "max_fused_gate_size": 5}

    kb.record_evidence(space, ek, c_modest, _ev("m-1", rel=-0.08))
    kb.record_evidence(space, ek, c_modest, _ev("m-2", rel=-0.10))
    kb.record_evidence(space, ek, c_better, _ev("b-1", rel=-0.25))
    kb.record_evidence(space, ek, c_better, _ev("b-2", rel=-0.27))

    path = tmp_path / "knowledge.jsonl"
    assert kb.save_jsonl(path) == 2
    reloaded = KnowledgeBase.load_jsonl(path)
    assert len(reloaded) == 2

    best = reloaded.best_accepted(
        KnowledgeQuery(
            "shor_order.v1",
            "qsim",
            engine_version="0.22.1",
            runner_image="ubuntu24:20260401.1",
        )
    )
    assert best is not None
    assert best.candidate == c_better

    # Consulta con imagen distinta no mezcla entornos incompatibles.
    other = reloaded.best_accepted(
        KnowledgeQuery(
            "shor_order.v1",
            "qsim",
            engine_version="0.22.1",
            runner_image="ubuntu22:20250101.1",
        )
    )
    assert other is None

    with pytest.raises(ValueError, match=r"min_independent_runs"):
        reloaded.record_evidence(space, ek, c_better, _ev("x-1"), min_independent_runs=1)
