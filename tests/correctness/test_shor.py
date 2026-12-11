"""Búsqueda de orden de Shor en los motores (#39): corrección y conformidad.

Cada caso de ``experiments/shor_order.toml`` se ejecuta en cada motor de su lista que esté
instalado. La distribución exacta del registro de conteo se compara con la teórica, que sale del
orden calculado por el oráculo clásico de #38, y la tasa de éxito con shots se compara con la
región de aceptación al 99 % de la probabilidad teórica. En CI solo está el motor de referencia;
el workflow manual ``conformance.yml`` añade Aer y qsim.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from umbral.core.contracts import EngineOptions, Precision
from umbral.engines.base import default_registry
from umbral.engines.conformance import TOLERANCES
from umbral.research.shor import (
    ExperimentCase,
    ShorOrderExperiment,
    ideal_distribution,
    load_cases,
    order_finding_circuit,
    success_probability,
    success_test,
)

ROOT = Path(__file__).resolve().parents[2]
CASES = load_cases((ROOT / "experiments" / "shor_order.toml").read_text(encoding="utf-8"))
REGISTRY = default_registry()
SEED = 39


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
        pytest.fail(f"motor desconocido en shor_order.toml: {engine}")
    if not REGISTRY.is_available(engine):
        pytest.skip(f"motor {engine} no instalado")


@pytest.mark.parametrize(("case", "engine"), _params(), ids=_id)
def test_exact_distribution_matches_theory(case: ExperimentCase, engine: str) -> None:
    _require(engine)
    precision = _precision(engine)
    circuit = order_finding_circuit(case.instance)
    out = REGISTRY.create(engine).run(circuit, EngineOptions("statevector", precision), SEED)
    assert out.probabilities is not None
    ideal = ideal_distribution(case.instance)
    keys = set(ideal) | set(out.probabilities)
    error = max(abs(out.probabilities.get(k, 0.0) - ideal.get(k, 0.0)) for k in keys)
    assert error <= TOLERANCES[precision], f"{case.instance.name} en {engine}: error {error:.2e}"
    verdict = ShorOrderExperiment().validate(case.instance.to_params(), out)
    if precision == "complex128":
        assert verdict.passed, verdict.detail


@pytest.mark.parametrize(("case", "engine"), _params(), ids=_id)
def test_order_is_recovered_at_the_theoretical_rate(case: ExperimentCase, engine: str) -> None:
    _require(engine)
    circuit = order_finding_circuit(case.instance)
    options = EngineOptions("statevector", _precision(engine), case.shots)
    out = REGISTRY.create(engine).run(circuit, options, SEED)
    assert out.counts is not None
    test = success_test(case.instance, out.counts)
    assert test.successes > 0, "ningún disparo devolvió el orden"
    assert test.consistent, (
        f"{case.instance.name} en {engine}: {test.successes}/{test.shots} fuera de "
        f"[{test.region[0]}, {test.region[1]}] (teórica {test.theoretical:.4f})"
    )
    assert ShorOrderExperiment().validate(case.instance.to_params(), out).passed


def test_every_case_can_recover_the_order() -> None:
    """Un caso con probabilidad de éxito nula no comprobaría la búsqueda de orden."""
    for case in CASES:
        assert success_probability(case.instance) > 0.1, case.instance.name


def test_cases_cover_the_moduli_of_the_issue() -> None:
    moduli = {case.instance.modulus for case in CASES}
    assert {15, 21, 35} <= moduli
    assert any("reference" in case.engines for case in CASES)
    assert any(case.instance.counting_qubits == 2 * case.instance.work_bits for case in CASES)
