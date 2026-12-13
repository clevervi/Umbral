"""Property tests de Grover sobre n ≤ 10 y elementos marcados aleatorios (#40).

Verifica el criterio de aceptación de #40:
``|P_sim - P_teo| < 1e-9`` en ``statevector`` ``complex128`` para ``n ≤ 10``, uno o varios
elementos marcados aleatorios y distintos números de iteraciones ``k``.
"""

from __future__ import annotations

import random

from hypothesis import given, settings
from hypothesis import strategies as st

from umbral.core.contracts import EngineOptions
from umbral.engines.reference import ReferenceEngine
from umbral.research.grover import (
    PROBABILITY_TOLERANCE,
    GroverExperiment,
    GroverInstance,
    grover_circuit,
    measured_success_probability,
    optimal_iterations,
)

REF = ReferenceEngine()
EXP = GroverExperiment()
SV_F64 = EngineOptions("statevector", "complex128")


@st.composite
def _grover_instances(draw: st.DrawFn) -> GroverInstance:
    n = draw(st.integers(min_value=1, max_value=10))
    space = 1 << n
    max_marked = min(6, space - 1)
    m = draw(st.integers(min_value=1, max_value=max_marked))
    marked = draw(
        st.lists(
            st.integers(min_value=0, max_value=space - 1),
            min_size=m,
            max_size=m,
            unique=True,
        )
    )
    k_opt = optimal_iterations(n, m)
    k = draw(st.integers(min_value=0, max_value=min(k_opt + 2, 6)))
    return GroverInstance(n, tuple(marked), k)


@settings(max_examples=35, deadline=None)
@given(instance=_grover_instances())
def test_grover_success_probability_matches_theory_for_random_marked_up_to_10_qubits(
    instance: GroverInstance,
) -> None:
    circuit = grover_circuit(instance)
    out = REF.run(circuit, SV_F64, seed=0)
    p_sim = measured_success_probability(instance, out)
    p_teo = instance.theoretical_success_probability
    assert abs(p_sim - p_teo) < PROBABILITY_TOLERANCE
    verdict = EXP.validate(instance.to_params(), out)
    assert verdict.passed, verdict.detail


def test_grover_10_qubits_random_multi_target_explicit() -> None:
    """Garantiza cobertura determinista en el límite superior n = 10 con marcados aleatorios."""
    rng = random.Random(40)  # noqa: S311 - semilla fija de prueba reproducible
    for count in (1, 3, 7):
        marked = tuple(sorted(rng.sample(range(1 << 10), count)))
        k = min(optimal_iterations(10, count), 5)
        instance = GroverInstance(10, marked, k)
        out = REF.run(grover_circuit(instance), SV_F64, seed=0)
        p_sim = measured_success_probability(instance, out)
        assert abs(p_sim - instance.theoretical_success_probability) < PROBABILITY_TOLERANCE
