"""Suite de conformidad de motores (#31), parametrizada por cada motor disponible.

En CI corre con el motor de referencia; el workflow manual ``conformance.yml`` la corre con
todos los extras instalados, de modo que cada adaptador nuevo (#32 a #36) entra solo al
registrarse en ``default_registry()``. Tolerancias en ``umbral.engines.conformance.TOLERANCES``
y tests χ² con alpha = ``ALPHA``.
"""

from __future__ import annotations

import math
from collections.abc import Mapping

import pytest

from umbral.core.contracts import EngineAdapter, EngineOptions, Precision
from umbral.engines.base import default_registry
from umbral.engines.conformance import (
    ALPHA,
    TOLERANCES,
    ConformanceCase,
    canonical_cases,
    chi_square_pvalue,
    ghz,
    random_clifford,
)
from umbral.engines.ir import CircuitBuilder
from umbral.engines.reference import ReferenceEngine

REGISTRY = default_registry()
ENGINES = REGISTRY.available()
CASES = canonical_cases()
SHOTS = 20_000


def _pairs() -> list[tuple[str, Precision]]:
    out: list[tuple[str, Precision]] = []
    for name in ENGINES:
        cap = REGISTRY.create(name).capabilities({})
        out.extend((name, p) for p in sorted(cap.precisions))
    return out


PAIRS = _pairs()


def _engine(name: str) -> EngineAdapter:
    return REGISTRY.create(name)


def _opts(engine: EngineAdapter, precision: Precision, shots: int | None = None) -> EngineOptions:
    method = sorted(engine.capabilities({}).methods)[0]
    return EngineOptions(method, precision, shots)


def _best_precision(engine: EngineAdapter) -> Precision:
    precisions = engine.capabilities({}).precisions
    return "complex128" if "complex128" in precisions else "complex64"


def _max_error(got: Mapping[str, float], expected: Mapping[str, float]) -> float:
    return max(abs(got.get(k, 0.0) - expected.get(k, 0.0)) for k in set(got) | set(expected))


def _supports(engine: EngineAdapter, case: ConformanceCase) -> bool:
    cap = engine.capabilities({})
    hint = cap.max_qubits_hint
    fits = hint is None or case.circuit.num_qubits <= hint
    return fits and (not cap.clifford_only or case.circuit.is_clifford)


def test_reference_engine_is_always_available() -> None:
    assert "reference" in ENGINES


@pytest.mark.parametrize("case", CASES, ids=lambda c: c.name)
@pytest.mark.parametrize(("engine_name", "precision"), PAIRS)
def test_exact_distribution(engine_name: str, precision: Precision, case: ConformanceCase) -> None:
    engine = _engine(engine_name)
    if not _supports(engine, case):
        pytest.skip(f"{engine_name} no admite {case.name}")
    out = engine.run(case.circuit, _opts(engine, precision), seed=0)
    assert out.probabilities is not None
    err = _max_error(out.probabilities, case.expected)
    assert err <= TOLERANCES[precision], f"{case.name}: error {err:.2e}"


@pytest.mark.parametrize("seed", range(8))
@pytest.mark.parametrize(("engine_name", "precision"), PAIRS)
def test_random_clifford_matches_reference(
    engine_name: str, precision: Precision, seed: int
) -> None:
    """Estados estabilizadores: probabilidades 0 o 1/2ᵏ e iguales a las del motor de referencia."""
    engine = _engine(engine_name)
    n = 2 + seed % 5
    circuit = random_clifford(n, depth=12 * n, seed=seed)
    got = engine.run(circuit, _opts(engine, precision), seed=0).probabilities
    ref = ReferenceEngine().run(circuit, EngineOptions("statevector"), seed=0).probabilities
    assert got is not None
    assert ref is not None
    tol = TOLERANCES[precision]
    assert _max_error(got, ref) <= tol
    support = [p for p in ref.values() if p > tol]
    k = round(math.log2(len(support)))
    assert len(support) == 2**k
    assert all(math.isclose(p, 2.0**-k, abs_tol=tol) for p in support)


def test_clifford_generator_is_clifford_and_reproducible() -> None:
    a = random_clifford(4, 30, seed=1)
    assert a.is_clifford
    assert a == random_clifford(4, 30, seed=1)
    assert a != random_clifford(4, 30, seed=2)


_SAMPLED = ("bell", "ghz-3", "qft-3-5", "grover-3-5")


@pytest.mark.parametrize("case", [c for c in CASES if c.name in _SAMPLED], ids=lambda c: c.name)
@pytest.mark.parametrize("engine_name", ENGINES)
def test_shots_follow_distribution(engine_name: str, case: ConformanceCase) -> None:
    engine = _engine(engine_name)
    if not _supports(engine, case):
        pytest.skip(f"{engine_name} no admite {case.name}")
    out = engine.run(case.circuit, _opts(engine, _best_precision(engine), SHOTS), seed=31)
    assert out.counts is not None
    assert sum(out.counts.values()) == SHOTS
    pvalue = chi_square_pvalue(out.counts, case.expected)
    assert pvalue > ALPHA, f"{case.name}: p = {pvalue:.2e}"


@pytest.mark.parametrize("engine_name", ENGINES)
def test_shots_are_reproducible_per_seed(engine_name: str) -> None:
    engine = _engine(engine_name)
    opts = _opts(engine, _best_precision(engine), 1000)
    circuit = ghz(3)
    assert engine.run(circuit, opts, seed=5).counts == engine.run(circuit, opts, seed=5).counts


@pytest.mark.parametrize("engine_name", ENGINES)
def test_measurements_select_and_order_clbits(engine_name: str) -> None:
    """GHZ(3) midiendo q2 -> c0 y q0 -> c1, más X en q1 que no se mide."""
    engine = _engine(engine_name)
    circuit = CircuitBuilder(3, 2).h(0).cx(0, 2).x(1).measure(2, 0).measure(0, 1).build()
    precision = _best_precision(engine)
    out = engine.run(circuit, _opts(engine, precision), seed=0)
    assert out.probabilities is not None
    assert _max_error(out.probabilities, {"00": 0.5, "11": 0.5}) <= TOLERANCES[precision]
