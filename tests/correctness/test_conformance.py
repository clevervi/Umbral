"""Suite de conformidad de motores (#31), parametrizada por motor, método y precisión.

En CI corre con el motor de referencia; el workflow manual ``conformance.yml`` la corre con
todos los extras instalados, de modo que cada adaptador nuevo (#32 a #36) entra solo al
registrarse en ``default_registry()``. Cada método que declara un motor se prueba por separado
(#33: statevector, MPS y stabilizer de Aer); el método ``stabilizer`` solo recibe circuitos
Clifford. Tolerancias en ``umbral.engines.conformance.TOLERANCES`` y tests χ² con
alpha = ``ALPHA``.
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from typing import NamedTuple

import pytest

from umbral.core.contracts import EngineOptions, EngineOutput, Method, Precision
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
from umbral.engines.ir import Circuit, CircuitBuilder
from umbral.engines.reference import ReferenceEngine

REGISTRY = default_registry()
ENGINES = REGISTRY.available()
CASES = canonical_cases()
SHOTS = 20_000


class Config(NamedTuple):
    engine: str
    method: Method
    precision: Precision

    def __str__(self) -> str:
        return f"{self.engine}-{self.method}-{self.precision}"


def _configs(*, all_precisions: bool) -> list[Config]:
    """Combinaciones motor x método x precisión. Sin ``all_precisions``, solo la mejor
    precisión de cada motor (para los tests que no dependen de ella)."""
    out: list[Config] = []
    for name in ENGINES:
        cap = REGISTRY.create(name).capabilities({})
        best: Precision = "complex128" if "complex128" in cap.precisions else "complex64"
        precisions: list[Precision] = sorted(cap.precisions) if all_precisions else [best]
        for method in sorted(cap.methods):
            # El método stabilizer es exacto: la precisión no cambia nada.
            chosen: list[Precision] = [best] if method == "stabilizer" else precisions
            out.extend(Config(name, method, precision) for precision in chosen)
    return out


ALL = _configs(all_precisions=True)
BEST = _configs(all_precisions=False)


def _execute(
    config: Config, circuit: Circuit, shots: int | None = None, seed: int = 0
) -> EngineOutput:
    engine = REGISTRY.create(config.engine)
    return engine.run(circuit, EngineOptions(config.method, config.precision, shots), seed)


def _max_error(got: Mapping[str, float], expected: Mapping[str, float]) -> float:
    return max(abs(got.get(k, 0.0) - expected.get(k, 0.0)) for k in set(got) | set(expected))


def _skip_unless_supported(config: Config, circuit: Circuit) -> None:
    cap = REGISTRY.create(config.engine).capabilities({})
    if cap.max_qubits_hint is not None and circuit.num_qubits > cap.max_qubits_hint:
        pytest.skip(f"{config} admite hasta {cap.max_qubits_hint} qubits")
    if (cap.clifford_only or config.method == "stabilizer") and not circuit.is_clifford:
        pytest.skip(f"{config} solo admite circuitos Clifford")


def test_reference_engine_is_always_available() -> None:
    assert "reference" in ENGINES


@pytest.mark.parametrize("case", CASES, ids=lambda c: c.name)
@pytest.mark.parametrize("config", ALL, ids=str)
def test_exact_distribution(config: Config, case: ConformanceCase) -> None:
    _skip_unless_supported(config, case.circuit)
    out = _execute(config, case.circuit)
    assert out.probabilities is not None
    err = _max_error(out.probabilities, case.expected)
    assert err <= TOLERANCES[config.precision], f"{case.name}: error {err:.2e}"


@pytest.mark.parametrize("seed", range(8))
@pytest.mark.parametrize("config", ALL, ids=str)
def test_random_clifford_matches_reference(config: Config, seed: int) -> None:
    """Estados estabilizadores: probabilidades 0 o 1/2ᵏ e iguales a las del motor de referencia."""
    n = 2 + seed % 5
    circuit = random_clifford(n, depth=12 * n, seed=seed)
    got = _execute(config, circuit).probabilities
    ref = ReferenceEngine().run(circuit, EngineOptions("statevector"), seed=0).probabilities
    assert got is not None
    assert ref is not None
    tol = TOLERANCES[config.precision]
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
@pytest.mark.parametrize("config", BEST, ids=str)
def test_shots_follow_distribution(config: Config, case: ConformanceCase) -> None:
    _skip_unless_supported(config, case.circuit)
    out = _execute(config, case.circuit, shots=SHOTS, seed=31)
    assert out.counts is not None
    assert sum(out.counts.values()) == SHOTS
    pvalue = chi_square_pvalue(out.counts, case.expected)
    assert pvalue > ALPHA, f"{case.name}: p = {pvalue:.2e}"


@pytest.mark.parametrize("config", BEST, ids=str)
def test_shots_are_reproducible_per_seed(config: Config) -> None:
    circuit = ghz(3)
    a = _execute(config, circuit, shots=1000, seed=5)
    b = _execute(config, circuit, shots=1000, seed=5)
    assert a.counts == b.counts


@pytest.mark.parametrize("config", BEST, ids=str)
def test_measurements_select_and_order_clbits(config: Config) -> None:
    """GHZ(3) midiendo q2 -> c0 y q0 -> c1, más X en q1 que no se mide."""
    circuit = CircuitBuilder(3, 2).h(0).cx(0, 2).x(1).measure(2, 0).measure(0, 1).build()
    out = _execute(config, circuit)
    assert out.probabilities is not None
    expected = {"00": 0.5, "11": 0.5}
    assert _max_error(out.probabilities, expected) <= TOLERANCES[config.precision]
