"""Suma de puntos reversible exacta sobre secp256k1 real (#231).

Usa solo puntos públicos sintéticos (``G`` y múltiplos pequeños); no hay claves privadas,
wallets ni fondos reales. La simulación a 256 bits se hace por lotes con el simulador de bits.
"""

from __future__ import annotations

import pytest

from umbral.research.reversible_arithmetic import GateCounter, Machine, QubitPool
from umbral.research.reversible_ecc import (
    point_addition_qubits,
    toffoli_point_addition,
)
from umbral.research.secp256k1 import (
    A,
    G,
    P,
    add,
    multiply,
    negate,
)
from umbral.research.secp256k1_reversible import (
    build_point_addition_secp256k1,
    count_point_addition_secp256k1,
    evaluate_point_addition_secp256k1_batch,
    point_add_secp256k1,
)

N = 256


def _synthetic_states() -> list[tuple[str, tuple[int, int] | None]]:
    two = multiply(2, G)
    three = multiply(3, G)
    seven = multiply(7, G)
    assert two is not None
    assert three is not None
    assert seven is not None
    return [
        ("O", None),
        ("G", G),
        ("-G", negate(G)),
        ("2G", two),
        ("-2G", negate(two)),
        ("3G", three),
        ("7G", seven),
    ]


def _batch_inputs() -> tuple[list[tuple[int, int, int, int]], list[tuple[int, int, int, int]]]:
    inputs: list[tuple[int, int, int, int]] = []
    expected: list[tuple[int, int, int, int]] = []
    for control in (0, 1):
        for _, point in _synthetic_states():
            if point is None:
                inputs.append((control, 1, 0, 0))
                result = None if control == 0 else G
            else:
                inputs.append((control, 0, point[0], point[1]))
                result = point if control == 0 else add(point, G)
            expected.append(
                (control, 1, 0, 0) if result is None else (control, 0, result[0], result[1])
            )
    return inputs, expected


def test_exact_secp256k1_point_addition_and_inverse() -> None:
    inputs, expected = _batch_inputs()
    forward = evaluate_point_addition_secp256k1_batch(G, inputs, division="fused")
    for result, want in zip(forward, expected, strict=True):
        assert result[4], result
        assert result[:4] == want, (result, want)
    after = [(c, inf, x, y) for c, inf, x, y, clean in forward if clean]
    assert len(after) == len(inputs)
    back = evaluate_point_addition_secp256k1_batch(G, after, division="fused", inverse=True)
    for result, original in zip(back, inputs, strict=True):
        assert result[4]
        assert result[:4] == original


def test_secp256k1_resources_and_formula() -> None:
    resources = count_point_addition_secp256k1(G, division="fused")
    assert resources.field_bits == N
    assert resources.qubits == 3342
    assert resources.toffoli == 23_135_000
    assert resources.toffoli == toffoli_point_addition(N, "fused") + 4 * (8 * N + 4)
    assert resources.qubits == point_addition_qubits(N, "fused") + 5
    assert resources.cx == 44_080_945
    assert resources.x == 180_724
    # Bennett: el mismo sobrecoste lineal de las 4 banderas, sin simular sus 40M de puertas.
    assert toffoli_point_addition(N, "bennett") + 4 * (8 * N + 4) == 40_463_128
    assert point_addition_qubits(N, "bennett") + 5 == 3599
    assert (P, A) == (2**256 - 2**32 - 977, 0)


def test_secp256k1_rejects_non_curve_points_and_identity_wrapper() -> None:
    with pytest.raises(ValueError, match="no pertenece"):
        count_point_addition_secp256k1((0, 0))
    with pytest.raises(ValueError, match="punto afín"):
        build_point_addition_secp256k1(None)
    counter = GateCounter()
    m = Machine(counter, QubitPool())
    control = m.pool.register(1)[0]
    infinity = m.pool.register(1)[0]
    x = m.pool.register(4)
    y = m.pool.register(4)
    point_add_secp256k1(m, control, infinity, x, y, None)
    assert counter.ccx_count == 0
    with pytest.raises(ValueError, match="división desconocida"):
        point_add_secp256k1(
            m,
            control,
            infinity,
            x,
            y,
            G,
            division="magic",  # type: ignore[arg-type]
        )
