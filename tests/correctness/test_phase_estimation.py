"""QFT inversa y estimación de fase en los motores (#89): corrección y conformidad.

Se ejecutan los 24 circuitos del experimento de QPU ``qft_qpe`` y otros más anchos (hasta 8
qubits de conteo) en cada motor instalado de :data:`ENGINES`. La distribución exacta se compara
con la forma cerrada y la fracción de estimaciones correctas con shots, con la región de
aceptación binomial al 99 % de la probabilidad teórica. En CI solo está el motor de referencia;
el workflow manual ``conformance.yml`` añade Aer y qsim.
"""

from __future__ import annotations

from fractions import Fraction
from typing import cast

import pytest

from umbral.core.contracts import EngineOptions, Precision
from umbral.engines.base import default_registry
from umbral.engines.conformance import TOLERANCES
from umbral.engines.ir import Circuit
from umbral.hardware.experiments import EXPERIMENTS
from umbral.research.phase_estimation import (
    correct_outcomes,
    ideal_distribution,
    parse_phase,
    qft_circuit,
    qpe_circuit,
    success_probability,
)
from umbral.research.shor import acceptance_region

ENGINES = ("reference", "aer", "qsim")
REGISTRY = default_registry()
SEED = 89
SHOTS = 4096


def _qpu_cases() -> list[tuple[Circuit, int, Fraction]]:
    """Los circuitos del experimento de QPU, reconstruidos desde sus parámetros."""
    params = EXPERIMENTS["qft_qpe"].params
    qft = zip(
        cast("list[int]", params["qft_qubits"]),
        cast("list[list[int]]", params["qft_inputs"]),
        strict=True,
    )
    qpe = zip(
        cast("list[int]", params["qpe_counting_qubits"]),
        cast("list[list[str]]", params["qpe_phases"]),
        strict=True,
    )
    cases = [(qft_circuit(n, x), n, Fraction(x, 2**n)) for n, inputs in qft for x in inputs]
    for t, texts in qpe:
        cases += [(qpe_circuit(t, parse_phase(p)), t, parse_phase(p)) for p in texts]
    return cases


def _wide_cases() -> list[tuple[Circuit, int, Fraction]]:
    phases = (Fraction(1, 3), Fraction(5, 7), Fraction(37, 64))
    cases = [(qft_circuit(n, 2**n - 3), n, Fraction(2**n - 3, 2**n)) for n in (6, 8)]
    cases += [(qpe_circuit(t, phase), t, phase) for t in (6, 8) for phase in phases]
    return cases


CASES = _qpu_cases() + _wide_cases()


def _params() -> list[tuple[tuple[Circuit, int, Fraction], str]]:
    return [(case, engine) for case in CASES for engine in ENGINES]


def _id(value: object) -> str:
    if isinstance(value, tuple):
        return cast("tuple[Circuit, int, Fraction]", value)[0].name
    return str(value)


def _precision(engine: str) -> Precision:
    precisions = REGISTRY.create(engine).capabilities({}).precisions
    return "complex128" if "complex128" in precisions else "complex64"


def _require(engine: str) -> None:
    if not REGISTRY.is_available(engine):
        pytest.skip(f"motor {engine} no instalado")


def test_the_engines_exist() -> None:
    assert set(ENGINES) <= set(REGISTRY.names())


@pytest.mark.parametrize(("case", "engine"), _params(), ids=_id)
def test_exact_distribution_matches_the_closed_form(
    case: tuple[Circuit, int, Fraction], engine: str
) -> None:
    _require(engine)
    circuit, t, phase = case
    precision = _precision(engine)
    out = REGISTRY.create(engine).run(circuit, EngineOptions("statevector", precision), SEED)
    assert out.probabilities is not None
    ideal = ideal_distribution(t, phase)
    keys = set(ideal) | set(out.probabilities)
    error = max(abs(out.probabilities.get(k, 0.0) - ideal.get(k, 0.0)) for k in keys)
    assert error <= TOLERANCES[precision], f"{circuit.name} en {engine}: error {error:.2e}"


@pytest.mark.parametrize(("case", "engine"), _params(), ids=_id)
def test_correct_estimates_at_the_theoretical_rate(
    case: tuple[Circuit, int, Fraction], engine: str
) -> None:
    _require(engine)
    circuit, t, phase = case
    options = EngineOptions("statevector", _precision(engine), SHOTS)
    out = REGISTRY.create(engine).run(circuit, options, SEED)
    assert out.counts is not None
    correct = correct_outcomes(t, phase)
    hits = sum(v for k, v in out.counts.items() if k in correct)
    lo, hi = acceptance_region(SHOTS, success_probability(t, phase))
    assert lo <= hits <= hi, f"{circuit.name} en {engine}: {hits}/{SHOTS} fuera de [{lo}, {hi}]"


def test_the_qpu_cases_are_the_experiment() -> None:
    assert tuple(c for c, _, _ in _qpu_cases()) == EXPERIMENTS["qft_qpe"].circuits()
