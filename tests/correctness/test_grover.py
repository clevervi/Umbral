"""Conformidad del experimento ``grover.v1`` en los motores instalados (#40).

Ejecuta los casos de ``experiments/grover.toml`` en cada motor de ``case.engines`` disponible:
en CI corre ``reference``; en ``conformance.yml`` entran también ``aer`` y ``qsim``. Comprueba
``|P_sim - P_teo| < 1e-9`` en ``complex128`` y la región binomial al 99 % con ``shots``.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from umbral.core.contracts import EngineOptions, Precision
from umbral.engines.base import default_registry
from umbral.engines.conformance import TOLERANCES
from umbral.research.grover import (
    PROBABILITY_TOLERANCE,
    GroverCase,
    GroverExperiment,
    grover_circuit,
    ideal_distribution,
    load_cases,
    measured_success_probability,
    success_test,
)

ROOT = Path(__file__).resolve().parents[2]
CASES = load_cases((ROOT / "experiments" / "grover.toml").read_text(encoding="utf-8"))
REGISTRY = default_registry()
SEED = 40


def _params() -> list[tuple[GroverCase, str]]:
    return [(case, engine) for case in CASES for engine in case.engines]


def _id(value: object) -> str:
    if isinstance(value, GroverCase):
        return value.name or value.instance.name
    return str(value)


def _precision(engine: str) -> Precision:
    precisions = REGISTRY.create(engine).capabilities({}).precisions
    return "complex128" if "complex128" in precisions else "complex64"


def _require(engine: str) -> None:
    if engine not in REGISTRY.names():
        pytest.fail(f"motor desconocido en grover.toml: {engine}")
    if not REGISTRY.is_available(engine):
        pytest.skip(f"motor {engine} no instalado")


@pytest.mark.parametrize(("case", "engine"), _params(), ids=_id)
def test_exact_grover_distribution_and_success_probability(case: GroverCase, engine: str) -> None:
    _require(engine)
    precision = _precision(engine)
    circuit = grover_circuit(case.instance)
    out = REGISTRY.create(engine).run(circuit, EngineOptions("statevector", precision), SEED)
    assert out.probabilities is not None

    p_sim = measured_success_probability(case.instance, out)
    p_teo = case.instance.theoretical_success_probability
    p_tol = PROBABILITY_TOLERANCE if precision == "complex128" else TOLERANCES[precision]
    assert abs(p_sim - p_teo) < p_tol

    ideal = ideal_distribution(case.instance)
    keys = set(ideal) | set(out.probabilities)
    max_err = max(abs(out.probabilities.get(k, 0.0) - ideal.get(k, 0.0)) for k in keys)
    assert max_err <= TOLERANCES[precision]

    if precision == "complex128":
        verdict = GroverExperiment().validate(case.instance.to_params(), out)
        assert verdict.passed, verdict.detail


@pytest.mark.parametrize(("case", "engine"), _params(), ids=_id)
def test_sampled_grover_matches_binomial_region(case: GroverCase, engine: str) -> None:
    _require(engine)
    circuit = grover_circuit(case.instance)
    opts = EngineOptions("statevector", _precision(engine), case.shots)
    out = REGISTRY.create(engine).run(circuit, opts, SEED)
    assert out.counts is not None
    test = success_test(case.instance, out.counts)
    assert test.consistent, (
        f"{case.instance.name} en {engine}: {test.successes}/{test.shots} fuera de {test.region}"
    )
