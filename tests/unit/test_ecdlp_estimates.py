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
    ecdlp_exact_estimate,
    ecdlp_exact_markdown,
    ecdlp_exact_rows,
    ecdlp_markdown,
    ecdlp_rows,
    ecdlp_variants_markdown,
    literature_markdown,
    point_additions,
)
from umbral.research.ecdlp_toy import synthetic_curve
from umbral.research.reversible_arithmetic import (
    count_operation,
    largest_prime_below,
    toffoli_formula,
)
from umbral.research.reversible_ecc import (
    count_point_addition,
    count_point_addition_complete,
    point_addition_qubits,
)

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


@pytest.mark.parametrize("bits", [4, 8])
def test_exact_estimate_matches_generated_complete_point_addition(bits: int) -> None:
    p = largest_prime_below(bits)
    curve, generator = synthetic_curve(p, 0)
    count = count_point_addition_complete(
        p, curve.a, generator, division="fused", multiplication="direct"
    )
    flags = count.qubits - point_addition_qubits(bits, "fused") - 1
    estimate = ecdlp_exact_estimate(bits, division="fused", multiplication="direct", flags=flags)
    assert estimate.additions == point_additions(bits)
    assert estimate.logical_qubits == count.qubits
    assert estimate.toffoli == estimate.additions * count.toffoli
    assert estimate.exact
    assert estimate.flags == flags
    assert estimate.t_gates == 7 * estimate.toffoli


def test_exact_estimate_values_and_validation() -> None:
    estimate = ecdlp_exact_estimate(256)
    assert estimate.additions == 514
    assert estimate.logical_qubits == 3342
    expected_per_addition = 316 * 256 * 256 + 189 * 256 - 4 + 4 * (8 * 256 + 4)
    assert estimate.toffoli == 514 * expected_per_addition
    assert toffoli_formula("mod_mul", 256) == 16 * 256 * 256 + 4 * 256 - 4
    with pytest.raises(ValueError, match="n debe"):
        ecdlp_exact_estimate(1)
    with pytest.raises(ValueError, match="flags"):
        ecdlp_exact_estimate(8, flags=0)
    with pytest.raises(ValueError, match="flags"):
        ecdlp_exact_estimate(8, flags=5)


def test_published_tables_are_current() -> None:
    text = DOC.read_text(encoding="utf-8")
    assert ecdlp_markdown(ecdlp_rows()) in text
    assert ecdlp_exact_markdown(ecdlp_exact_rows()) in text
    assert ecdlp_variants_markdown() in text
    assert component_markdown(component_rows()) in text
    assert literature_markdown() in text
