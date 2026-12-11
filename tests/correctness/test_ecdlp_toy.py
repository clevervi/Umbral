"""ECDLP de juguete en los motores (#41): corrección y conformidad.

Cada caso de ``experiments/ecdlp_toy.toml`` se ejecuta en cada motor de su lista que esté
instalado. La distribución exacta de los dos registros de exponente se compara con la teórica,
que usa el escalar k verificado por fuerza bruta y BSGS, y la tasa de recuperación de k con
shots se compara con la región de aceptación al 99 % de la probabilidad teórica. En CI solo está
el motor de referencia; el workflow manual ``conformance.yml`` añade Aer y qsim.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from umbral.core.contracts import EngineOptions, Precision
from umbral.engines.base import default_registry
from umbral.engines.conformance import TOLERANCES
from umbral.research.ecdlp_toy import (
    EcdlpToyExperiment,
    ExperimentCase,
    ecdlp_circuit,
    ideal_distribution,
    load_cases,
    success_probability,
    success_test,
)

ROOT = Path(__file__).resolve().parents[2]
CASES = load_cases((ROOT / "experiments" / "ecdlp_toy.toml").read_text(encoding="utf-8"))
REGISTRY = default_registry()
SEED = 41


def _params() -> list[tuple[ExperimentCase, str]]:
    return [(case, engine) for case in CASES for engine in case.engines]


def _id(value: object) -> str:
    if isinstance(value, ExperimentCase):
        return value.instance.name
    return str(value)


def _precision(engine: str) -> Precision:
    precisions = REGISTRY.create(engine).capabilities({}).precisions
    return "complex128" if "complex128" in precisions else "complex64"


def _require(engine: str) -> None:
    if engine not in REGISTRY.names():
        pytest.fail(f"motor desconocido en ecdlp_toy.toml: {engine}")
    if not REGISTRY.is_available(engine):
        pytest.skip(f"motor {engine} no instalado")


@pytest.mark.parametrize(("case", "engine"), _params(), ids=_id)
def test_exact_distribution_matches_theory(case: ExperimentCase, engine: str) -> None:
    _require(engine)
    precision = _precision(engine)
    circuit = ecdlp_circuit(case.instance)
    out = REGISTRY.create(engine).run(circuit, EngineOptions("statevector", precision), SEED)
    assert out.probabilities is not None
    ideal = ideal_distribution(case.instance)
    keys = set(ideal) | set(out.probabilities)
    error = max(abs(out.probabilities.get(k, 0.0) - ideal.get(k, 0.0)) for k in keys)
    assert error <= TOLERANCES[precision], f"{case.instance.name} en {engine}: error {error:.2e}"
    verdict = EcdlpToyExperiment().validate(case.instance.to_params(), out)
    if precision == "complex128":
        assert verdict.passed, verdict.detail


@pytest.mark.parametrize(("case", "engine"), _params(), ids=_id)
def test_scalar_is_recovered_at_the_theoretical_rate(case: ExperimentCase, engine: str) -> None:
    _require(engine)
    circuit = ecdlp_circuit(case.instance)
    options = EngineOptions("statevector", _precision(engine), case.shots)
    out = REGISTRY.create(engine).run(circuit, options, SEED)
    assert out.counts is not None
    test = success_test(case.instance, out.counts)
    assert test.successes > 0, "ningún disparo devolvió k"
    assert test.consistent, (
        f"{case.instance.name} en {engine}: {test.successes}/{test.shots} fuera de "
        f"[{test.region[0]}, {test.region[1]}] (teórica {test.theoretical:.4f})"
    )
    assert EcdlpToyExperiment().validate(case.instance.to_params(), out).passed


def test_every_case_can_recover_the_logarithm() -> None:
    """Un caso con probabilidad de éxito baja apenas comprobaría el posprocesado."""
    for case in CASES:
        assert success_probability(case.instance) > 0.15, case.instance.name
        assert case.instance.logarithm >= 1


def test_cases_cover_the_groups_of_the_issue() -> None:
    orders = {case.instance.order for case in CASES}
    assert {4, 16} <= orders  # r = Q
    assert any(r & (r - 1) for r in orders)  # r que no divide a Q
    cofactors = [case for case in CASES if case.instance.curve.cardinality() != case.instance.order]
    assert cofactors  # un subgrupo: la tabla recorre más puntos de los que visita el registro
    reference = [case for case in CASES if "reference" in case.engines]
    assert reference
    assert all(case.instance.num_qubits <= 16 for case in reference)
    assert all(len(set(case.engines)) >= 2 for case in CASES)  # conformidad entre motores
