"""Sensibilidad del modelo de superficie y escenario Willow (#140, P3): una sola fórmula
(``surface_code_estimate``), la unidad como columna explícita, Willow sin p ni p_th y las tablas
de docs/research/secp256k1-gap.md regeneradas desde las funciones."""

from __future__ import annotations

import inspect
import itertools
import math
import typing
from pathlib import Path

import pytest

from umbral.research import resources
from umbral.research.resources import (
    FOWLER_2012,
    WILLOW_EPS7,
    WILLOW_LAMBDA,
    SurfaceCodeModel,
    qec_sensitivity,
    sensitivity_derivative,
    sensitivity_markdown,
    surface_code_estimate,
    willow_markdown,
    willow_scenario,
)

ROOT = Path(__file__).resolve().parents[2]
DOC = ROOT / "docs" / "research" / "secp256k1-gap.md"
BABBUSH = (1450, 7e7)
DOC_ERRORS = [0.005, 0.002, 0.001, 0.0001]
"""Tasas uniformes HIPOTÉTICAS de la subsección de sensibilidad."""


def _section() -> str:
    text = DOC.read_text(encoding="utf-8")
    begin = text.index("### Sensibilidad a A, p_th y B")
    return text[begin : text.index("### Por qué no hay filas", begin)]


def test_step_regression_grid_of_the_audit() -> None:
    """Regresión del álgebra (v5): por paso, p = 0,89 % (contrafactual), p_th = 1 %,
    A ∈ {0,03; 0,1; 0,3} por B ∈ {0,1; 0,01}."""
    rows = qec_sensitivity(
        *BABBUSH,
        physical_errors=[0.0089],
        prefactors=[0.03, 0.1, 0.3],
        thresholds=[0.01],
        budgets=[0.1, 0.01],
        units=("step",),
    )
    assert [r.estimate.distance for r in rows] == [415, 453, 435, 475, 453, 493]


def test_reference_distances() -> None:
    def d(unit: str, **kw: float) -> int | None:
        (row,) = qec_sensitivity(
            *BABBUSH,
            physical_errors=[0.002],
            prefactors=[kw.get("a", 0.1)],
            thresholds=[kw.get("th", 0.01)],
            budgets=[0.1],
            units=(typing.cast("resources.LogicalErrorUnit", unit),),
        )
        return row.estimate.distance

    assert d("step") == 31
    assert d("cycle") == 35
    assert d("cycle", a=FOWLER_2012.prefactor, th=FOWLER_2012.threshold) == 53


def test_willow_reference_distances() -> None:
    assert [willow_scenario(*BABBUSH, lam=lam).distance for lam in (2.12, 2.14, 2.16)] == [
        75,
        75,
        73,
    ]
    row = willow_scenario(*BABBUSH)
    assert row.distance is not None
    assert row.logical_error_per_cycle == pytest.approx(
        WILLOW_EPS7 * WILLOW_LAMBDA ** (-(row.distance - 7) / 2)
    )
    # Mínima: con d - 2 no se cumple L·S·d·ε_d ≤ B.
    d = row.distance - 2
    assert BABBUSH[0] * BABBUSH[1] * d * WILLOW_EPS7 * WILLOW_LAMBDA ** (-(d - 7) / 2) > 0.1


def test_every_row_is_surface_code_estimate() -> None:
    rows = qec_sensitivity(
        *BABBUSH,
        physical_errors=DOC_ERRORS,
        prefactors=[0.03, 0.1, 0.3],
        thresholds=[0.01, 0.0057],
        budgets=[0.1, 0.01],
        units=("cycle", "step"),
    )
    assert len(rows) == 4 * 3 * 2 * 2 * 2
    for row in rows:
        model = SurfaceCodeModel(
            threshold=row.threshold,
            prefactor=row.prefactor,
            failure_budget=row.budget,
            logical_error_unit=row.unit,
        )
        assert row.estimate == surface_code_estimate(*BABBUSH, row.physical_error, model)


@pytest.mark.parametrize("unit", ["step", "cycle"])
@pytest.mark.parametrize("p", [0.005, 0.003, 0.002, 0.001])
def test_derivative_matches_finite_differences(unit: str, p: float) -> None:
    """La derivada analítica sobre la raíz continua frente a diferencias centradas en ln A y en
    ln B (error relativo < 1e-5)."""
    u = typing.cast("resources.LogicalErrorUnit", unit)
    h = 1e-4

    def root(a: float, b: float) -> float:
        (row,) = qec_sensitivity(
            *BABBUSH,
            physical_errors=[p],
            prefactors=[a],
            thresholds=[0.01],
            budgets=[b],
            units=(u,),
        )
        assert row.distance_continuous is not None
        return row.distance_continuous

    (row,) = qec_sensitivity(
        *BABBUSH,
        physical_errors=[p],
        prefactors=[0.1],
        thresholds=[0.01],
        budgets=[0.1],
        units=(u,),
    )
    assert row.derivative is not None
    by_a = (root(0.1 * math.exp(h), 0.1) - root(0.1 * math.exp(-h), 0.1)) / (2 * h)
    by_b = (root(0.1, 0.1 * math.exp(-h)) - root(0.1, 0.1 * math.exp(h))) / (2 * h)
    assert by_a == pytest.approx(row.derivative, rel=1e-5)
    assert by_b == pytest.approx(row.derivative, rel=1e-5)


@pytest.mark.parametrize("p", [0.005, 0.002, 0.001])
def test_odd_distance_follows_the_derivative_within_two(p: float) -> None:
    def d(b: float) -> int:
        (row,) = qec_sensitivity(
            *BABBUSH, physical_errors=[p], prefactors=[0.1], thresholds=[0.01], budgets=[b]
        )
        assert row.estimate.distance is not None
        return row.estimate.distance

    (row,) = qec_sensitivity(
        *BABBUSH, physical_errors=[p], prefactors=[0.1], thresholds=[0.01], budgets=[0.1]
    )
    assert row.derivative is not None
    assert abs(d(0.1 / math.e) - d(0.1) - row.derivative) <= 2


def test_derivative_formulas_and_domain() -> None:
    assert sensitivity_derivative(0.001, 0.01, 23.0, "step") == pytest.approx(2 / math.log(10))
    assert sensitivity_derivative(0.001, 0.01, 23.76, "cycle") == pytest.approx(
        2 / (math.log(10) - 2 / 23.76)
    )
    with pytest.raises(ValueError, match="rama decreciente"):
        sensitivity_derivative(0.0099, 0.01, 50.0, "cycle")


def test_monotonicity_and_no_solution_above_threshold() -> None:
    def d(p: float, a: float = 0.1, th: float = 0.01, b: float = 0.1) -> int:
        (row,) = qec_sensitivity(
            *BABBUSH, physical_errors=[p], prefactors=[a], thresholds=[th], budgets=[b]
        )
        assert row.estimate.distance is not None
        return row.estimate.distance

    ps = [0.006, 0.005, 0.003, 0.002, 0.001, 0.0005, 0.0001]
    assert all(d(x) >= d(y) for x, y in itertools.pairwise(ps))
    assert d(0.002, th=0.005) >= d(0.002, th=0.01) >= d(0.002, th=0.02)
    assert d(0.002, a=0.3) >= d(0.002, a=0.1) >= d(0.002, a=0.03)
    assert d(0.002, b=0.01) >= d(0.002, b=0.1)
    (row,) = qec_sensitivity(
        *BABBUSH, physical_errors=[0.01], prefactors=[0.1], thresholds=[0.01], budgets=[0.1]
    )
    assert row.estimate.distance is None
    assert row.distance_continuous is None
    assert row.derivative is None


def test_willow_does_not_take_p_or_threshold() -> None:
    names = set(inspect.signature(willow_scenario).parameters)
    assert not names & {"p", "physical_error", "physical_errors", "threshold", "thresholds"}
    with pytest.raises(ValueError, match="Λ > 1"):
        willow_scenario(*BABBUSH, lam=1.0)


def test_no_distance_function_accepts_error_classes() -> None:
    """Los umbrales por clase de Fowler son referencia: combinarlos es P2c (#42)."""
    for function in (surface_code_estimate, qec_sensitivity, willow_scenario):
        for parameter in inspect.signature(function).parameters.values():
            assert "class" not in parameter.name
            assert "Mapping" not in str(parameter.annotation)
    assert FOWLER_2012.class_thresholds == {
        "datos (reposo)": 0.043,
        "medida": 0.12,
        "CNOT": 0.0125,
    }
    assert FOWLER_2012.scope == "solo error lógico X"
    assert FOWLER_2012.per == "ciclo"


def test_sensitivity_tables_in_the_docs_are_reproducible() -> None:
    section = _section()
    grid = qec_sensitivity(
        *BABBUSH,
        physical_errors=DOC_ERRORS,
        prefactors=[0.03, 0.1, 0.3],
        thresholds=[0.01],
        budgets=[0.1, 0.01],
    )
    fowler = qec_sensitivity(
        *BABBUSH,
        physical_errors=DOC_ERRORS,
        prefactors=[FOWLER_2012.prefactor],
        thresholds=[FOWLER_2012.threshold],
        budgets=[0.1],
    )
    willow = [willow_scenario(*BABBUSH, lam=lam) for lam in (2.12, 2.14, 2.16)]
    assert sensitivity_markdown(grid) in section
    assert sensitivity_markdown(fowler) in section
    assert willow_markdown(willow) in section
    assert all(row.unit == "cycle" for row in grid + fowler)


def test_sensitivity_section_uses_no_measured_magnitude() -> None:
    section = _section()
    assert "0,89 %" not in section
    assert "0,21 %" not in section
    assert "| paso |" not in section


def test_prose_figures_come_from_the_tables() -> None:
    section = _section()
    (low,) = qec_sensitivity(
        *BABBUSH, physical_errors=[0.001], prefactors=[0.1], thresholds=[0.01], budgets=[0.1]
    )
    (high,) = qec_sensitivity(
        *BABBUSH, physical_errors=[0.005], prefactors=[0.1], thresholds=[0.01], budgets=[0.1]
    )
    (near,) = qec_sensitivity(
        *BABBUSH,
        physical_errors=[0.005],
        prefactors=[FOWLER_2012.prefactor],
        thresholds=[FOWLER_2012.threshold],
        budgets=[0.1],
    )
    assert low.derivative is not None
    assert high.derivative is not None
    assert near.derivative is not None
    assert f"la derivada es {low.derivative:.2f}".replace(".", ",") in section
    assert f"la derivada es {high.derivative:.1f}".replace(".", ",") in section
    assert f"llega a {near.derivative:.1f}".replace(".", ",") in section
    link = "[sensibilidad](#sensibilidad-a-a-p_th-y-b-estimated)"
    assert link in DOC.read_text(encoding="utf-8")
