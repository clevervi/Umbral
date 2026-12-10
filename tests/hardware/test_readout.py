"""Mitigación de lectura M3 (#101): calibración balanceada, matrices y sistema reducido.

Las cuentas sintéticas salen de un error de lectura conocido: probabilidades diádicas y disparos
potencia de 2, así que las cuentas esperadas son enteras y la corrección exacta es comprobable.
"""

from __future__ import annotations

import itertools
import math
from collections.abc import Mapping, Sequence

import numpy as np
import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from umbral.engines.ir import Measure, Operation
from umbral.hardware.experiments import reference_probabilities
from umbral.hardware.readout import (
    CALIBRATION_PREFIX,
    AssignmentMatrix,
    assignment_matrices,
    balanced_preparations,
    calibration_circuits,
    calibration_size,
    mitigate,
    mitigated_metrics,
)

NOISY = (
    AssignmentMatrix(31 / 32, 15 / 16),
    AssignmentMatrix(15 / 16, 7 / 8),
    AssignmentMatrix(1.0, 3 / 4),
)


def noisy_distribution(
    ideal: Mapping[str, float], matrices: Sequence[AssignmentMatrix]
) -> dict[str, float]:
    """Distribución medida exacta: cada bit se lee con su matriz de asignación."""
    out: dict[str, float] = {}
    width = len(matrices)
    for measured in ("".join(b) for b in itertools.product("01", repeat=width)):
        total = 0.0
        for true, p in ideal.items():
            factor = p
            for k, m in enumerate(matrices):
                factor *= m.matrix()[int(measured[k]), int(true[k])]
            total += factor
        if total > 0:
            out[measured] = total
    return out


def exact_counts(distribution: Mapping[str, float], shots: int) -> dict[str, int]:
    counts = {k: round(p * shots) for k, p in distribution.items()}
    assert all(
        math.isclose(c, p * shots)
        for c, p in zip(counts.values(), distribution.values(), strict=True)
    )
    return {k: c for k, c in counts.items() if c}


# --- Calibración balanceada -------------------------------------------------------------------


@pytest.mark.parametrize(("n", "size"), [(1, 2), (2, 4), (3, 4), (4, 8), (5, 8), (7, 8), (8, 16)])
def test_calibration_size_grows_with_log_n(n: int, size: int) -> None:
    assert calibration_size(n) == size
    assert len(balanced_preparations(n)) == size


def test_calibration_needs_a_qubit() -> None:
    with pytest.raises(ValueError, match="al menos un qubit"):
        calibration_size(0)


@pytest.mark.parametrize("n", range(1, 9))
def test_preparations_are_balanced_per_qubit_and_per_pair(n: int) -> None:
    preparations = balanced_preparations(n)
    size = len(preparations)
    for k in range(n):
        assert sum(p[k] == "1" for p in preparations) == size // 2
    for a, b in itertools.combinations(range(n), 2):
        pairs = [p[a] + p[b] for p in preparations]
        assert {pair: pairs.count(pair) for pair in set(pairs)} == dict.fromkeys(
            ("00", "01", "10", "11"), size // 4
        )


def test_calibration_circuits_prepare_each_string() -> None:
    circuits = calibration_circuits(5)
    assert [c.name for c in circuits] == [f"{CALIBRATION_PREFIX}{i}" for i in range(8)]
    for circuit, prepared in zip(circuits, balanced_preparations(5), strict=True):
        assert reference_probabilities(circuit) == {prepared: pytest.approx(1.0)}
        gates = [i for i in circuit.instructions if isinstance(i, Operation)]
        assert {g.gate for g in gates} <= {"x"}
        assert [m.clbit for m in circuit.instructions if isinstance(m, Measure)] == list(range(5))


# --- Matrices de asignación -------------------------------------------------------------------


def _calibration_counts(matrices: Sequence[AssignmentMatrix], shots: int) -> list[dict[str, int]]:
    return [
        exact_counts(noisy_distribution({p: 1.0}, matrices), shots)
        for p in balanced_preparations(len(matrices))
    ]


def test_assignment_matrices_recover_the_readout_error() -> None:
    counts = _calibration_counts(NOISY, 1024)
    assert assignment_matrices(balanced_preparations(3), counts) == NOISY


@pytest.mark.parametrize(
    ("preparations", "counts", "message"),
    [
        ((), (), "un juego de cuentas"),
        (("01",), ({"01": 1}, {"01": 1}), "un juego de cuentas"),
        (("01", "2"), ({"01": 1}, {"01": 1}), "preparación no válida"),
        (("01", "10"), ({"01": 1}, {}), "no tiene disparos"),
        (("01", "10"), ({"011": 1}, {"10": 1}), "ancho distinto"),
        (("00", "01"), ({"00": 1}, {"01": 1}), "en 0 y en 1"),
    ],
)
def test_assignment_matrices_reject(
    preparations: tuple[str, ...], counts: tuple[dict[str, int], ...], message: str
) -> None:
    with pytest.raises(ValueError, match=message):
        assignment_matrices(preparations, counts)


def test_assignment_matrix_bounds_and_faulty() -> None:
    with pytest.raises(ValueError, match=r"\[0, 1\]"):
        AssignmentMatrix(1.2, 0.9)
    assert not AssignmentMatrix(0.9, 0.8).faulty
    assert AssignmentMatrix(0.5, 0.5).faulty
    np.testing.assert_allclose(AssignmentMatrix(0.9, 0.8).matrix().sum(axis=0), [1.0, 1.0])


# --- Corrección -------------------------------------------------------------------------------


def test_full_distance_recovers_the_ideal_distribution_exactly() -> None:
    ideal = {"000": 0.5, "111": 0.5}
    counts = exact_counts(noisy_distribution(ideal, NOISY), 4096)
    raw = mitigated_metrics({k: v / 4096 for k, v in counts.items()}, ideal)
    result = mitigate(counts, NOISY, distance=3)
    assert result.distance == 3
    for key, value in result.quasi_probabilities.items():
        assert value == pytest.approx(ideal.get(key, 0.0), abs=1e-9)
    metrics = mitigated_metrics(result.quasi_probabilities, ideal)
    assert metrics["p_ideal"] == pytest.approx(1.0)
    assert metrics["tvd"] == pytest.approx(0.0, abs=1e-9)
    assert raw["p_ideal"] < 0.85
    assert result.mitigation_overhead > 1


def test_default_distance_is_min_n_3() -> None:
    counts = {"00000": 900, "11111": 100, "10000": 24}
    matrices = (AssignmentMatrix(0.98, 0.95),) * 5
    assert mitigate(counts, matrices).distance == 3
    assert mitigate({"01": 10}, matrices[:2]).distance == 2


def test_no_readout_error_leaves_frequencies_unchanged() -> None:
    counts = {"00": 500, "11": 480, "01": 44}
    result = mitigate(counts, (AssignmentMatrix(1.0, 1.0),) * 2)
    assert dict(result.quasi_probabilities) == pytest.approx(
        {k: v / 1024 for k, v in counts.items()}
    )
    assert result.mitigation_overhead == pytest.approx(1.0)


def test_distance_zero_is_the_identity() -> None:
    counts = {"00": 3, "11": 1}
    result = mitigate(counts, NOISY[:2], distance=0)
    assert dict(result.quasi_probabilities) == pytest.approx({"00": 0.75, "11": 0.25})


@pytest.mark.parametrize(
    ("counts", "matrices", "distance", "message"),
    [
        ({"0": 1}, (), None, "una matriz"),
        ({"0": 1}, (AssignmentMatrix(0.4, 0.5),), None, "defectuosa"),
        ({"0": 1}, (AssignmentMatrix(0.9, 0.9),), 2, "fuera de"),
        ({"0": 0}, (AssignmentMatrix(0.9, 0.9),), None, "vacías"),
        ({"01": 1}, (AssignmentMatrix(0.9, 0.9),), None, "1 bits"),
    ],
)
def test_mitigate_rejects(
    counts: dict[str, int],
    matrices: tuple[AssignmentMatrix, ...],
    distance: int | None,
    message: str,
) -> None:
    with pytest.raises(ValueError, match=message):
        mitigate(counts, matrices, distance=distance)


_PROB = st.floats(min_value=0.8, max_value=1.0)


@settings(max_examples=100, deadline=None)
@given(
    data=st.data(),
    width=st.integers(min_value=1, max_value=4),
)
def test_quasi_probabilities_always_sum_to_one(data: st.DataObject, width: int) -> None:
    matrices = [AssignmentMatrix(data.draw(_PROB), data.draw(_PROB)) for _ in range(width)]
    keys = data.draw(
        st.lists(st.text(alphabet="01", min_size=width, max_size=width), min_size=1, unique=True)
    )
    counts = {k: data.draw(st.integers(min_value=1, max_value=1000)) for k in keys}
    result = mitigate(counts, matrices, distance=data.draw(st.integers(0, width)))
    assert math.fsum(result.quasi_probabilities.values()) == pytest.approx(1.0)
    assert set(result.quasi_probabilities) == set(counts)
    assert result.mitigation_overhead >= 1 - 1e-9


# --- Contraste con qiskit-addon-mthree (solo si está instalado) -------------------------------


def test_matches_mthree_when_installed() -> None:
    mthree = pytest.importorskip("mthree")
    generators = pytest.importorskip("mthree.generators")

    for n in range(1, 7):
        theirs = [
            "".join(str(int(b)) for b in array[::-1]) for array in generators.HadamardGenerator(n)
        ]
        assert theirs == list(balanced_preparations(n))
    rng = np.random.default_rng(7)
    for _ in range(20):
        n = int(rng.integers(1, 6))
        matrices = [
            AssignmentMatrix(float(rng.uniform(0.85, 0.999)), float(rng.uniform(0.8, 0.999)))
            for _ in range(n)
        ]
        keys = [format(i, f"0{n}b") for i in range(2**n) if rng.random() < 0.8] or ["0" * n]
        counts = {k: int(rng.integers(1, 400)) for k in keys}
        distance = int(rng.integers(0, n + 1))
        mitigator = mthree.M3Mitigation()
        mitigator.cals_from_matrices([m.matrix().astype(np.float32) for m in matrices])
        quasi = mitigator.apply_correction(
            {k[::-1]: v for k, v in counts.items()}, list(range(n)), distance=distance
        )
        ours = mitigate(counts, matrices, distance=distance).quasi_probabilities
        assert {k[::-1]: v for k, v in quasi.items()} == pytest.approx(dict(ours), abs=1e-4)
