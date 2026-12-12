"""Estimación del algoritmo de Shor para el ECDLP con la aritmética de UMBRAL (#47): recuento
frente al generador de circuitos, comparación con Roetteler et al. y tablas publicadas."""

from __future__ import annotations

from pathlib import Path

import pytest

from umbral.research.ecdlp_estimates import (
    RNSL_TABLE1,
    component_markdown,
    component_rows,
    ecdlp_estimate,
    ecdlp_markdown,
    ecdlp_rows,
    literature_markdown,
    point_additions,
)
from umbral.research.reversible_arithmetic import count_operation, largest_prime_below
from umbral.research.reversible_ecc import count_point_addition

ROOT = Path(__file__).resolve().parents[2]
DOC = ROOT / "docs" / "research" / "reversible-arithmetic.md"


@pytest.mark.parametrize("bits", [4, 8, 16])
def test_estimate_is_the_sum_of_generated_point_additions(bits: int) -> None:
    p = largest_prime_below(bits)
    addition = count_point_addition(p, (3, 5))
    estimate = ecdlp_estimate(bits)
    assert estimate.additions == point_additions(bits) == 2 * (bits + 1)
    assert estimate.toffoli == estimate.additions * addition.toffoli
    assert estimate.logical_qubits == addition.qubits
    assert estimate.t_gates == 7 * estimate.toffoli


def test_umbral_components_match_the_generator() -> None:
    p = largest_prime_below(16)
    by_op = {row.operation: row for row in component_rows(16)}
    for op in ("mod_mul", "mod_square", "mod_inv"):
        counts = count_operation(op, p)  # pyright: ignore[reportArgumentType]
        assert (by_op[op].umbral_toffoli, by_op[op].umbral_qubits) == (
            counts.toffoli,
            counts.qubits,
        )


def test_rnsl_formulas_reproduce_the_published_figures() -> None:
    toffoli, qubits = RNSL_TABLE1["point_addition"]
    # 2n sumas de puntos: (448·log₂ n + 4090)·n³ ≈ 1,29·10¹¹ a 256 bits (Tabla 2: 1,26·10¹¹).
    assert 2 * 256 * toffoli(256) == pytest.approx(1.29e11, rel=0.01)
    assert qubits(256) == 2330


def test_invalid_size() -> None:
    with pytest.raises(ValueError, match="≥ 2"):
        ecdlp_estimate(1)


def test_published_tables_are_current() -> None:
    text = DOC.read_text(encoding="utf-8")
    assert ecdlp_markdown(ecdlp_rows()) in text
    assert component_markdown(component_rows()) in text
    assert literature_markdown() in text
