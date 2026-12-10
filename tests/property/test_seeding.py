"""Property tests de semillas e identificadores de ejecución (#25)."""

from __future__ import annotations

import uuid

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from umbral.core.contracts import JSONValue
from umbral.core.seeding import (
    SEED_BITS,
    component_seed,
    derive_seed,
    experiment_seed,
    new_run_id,
    params_digest,
    repetition_seed,
    seed_tree,
    to_uint32,
)

seeds = st.integers(min_value=0, max_value=2**SEED_BITS - 1)
labels = st.text(max_size=12) | st.integers(min_value=0, max_value=2**40)
ids = st.text(min_size=1, max_size=20)
params = st.dictionaries(
    st.text(max_size=6),
    st.none() | st.booleans() | st.integers(-1000, 1000) | st.text(max_size=6),
    max_size=4,
)


# --- Determinismo ------------------------------------------------------------------------------


@given(seeds, st.lists(labels, max_size=4))
def test_derive_is_deterministic_and_in_range(parent: int, path: list[str | int]) -> None:
    a = derive_seed(parent, *path)
    assert a == derive_seed(parent, *path)
    assert 0 <= a < 2**SEED_BITS


@given(seeds, ids, params, st.integers(min_value=1, max_value=8))
def test_same_root_and_params_give_same_tree(
    root: int, experiment_id: str, p: dict[str, JSONValue], reps: int
) -> None:
    reordered = dict(reversed(list(p.items())))
    assert seed_tree(root, experiment_id, p, reps) == seed_tree(
        root, experiment_id, reordered, reps
    )


# --- Independencia -----------------------------------------------------------------------------


@given(seeds, ids, params, st.integers(min_value=2, max_value=50))
def test_distinct_repetitions_get_distinct_seeds(
    root: int, experiment_id: str, p: dict[str, JSONValue], reps: int
) -> None:
    tree = seed_tree(root, experiment_id, p, reps)
    assert len(set(tree.repetitions)) == reps


@given(seeds, st.lists(st.text(min_size=1, max_size=8), min_size=2, max_size=6, unique=True))
def test_distinct_components_get_distinct_seeds(rep: int, components: list[str]) -> None:
    derived = [component_seed(rep, c) for c in components]
    assert len(set(derived)) == len(components)


@given(seeds, seeds, ids, params)
def test_different_roots_give_different_experiment_seeds(
    a: int, b: int, experiment_id: str, p: dict[str, JSONValue]
) -> None:
    if a != b:
        assert experiment_seed(a, experiment_id, p) != experiment_seed(b, experiment_id, p)


@given(seeds, ids, params, params)
def test_different_params_give_different_experiment_seeds(
    root: int, experiment_id: str, p: dict[str, JSONValue], q: dict[str, JSONValue]
) -> None:
    if params_digest(p) != params_digest(q):
        assert experiment_seed(root, experiment_id, p) != experiment_seed(root, experiment_id, q)


def test_label_encoding_is_unambiguous() -> None:
    assert derive_seed(1, "ab") != derive_seed(1, "a", "b")
    assert derive_seed(1, "1") != derive_seed(1, 1)
    assert derive_seed(1) != derive_seed(1, "")


@settings(max_examples=50)
@given(seeds)
def test_levels_do_not_collide(root: int) -> None:
    exp = experiment_seed(root, "x.v1", {})
    rep = repetition_seed(exp, 0)
    assert len({root, exp, rep, component_seed(rep, "engine")}) == 4


def test_bit_balance_of_derived_seeds() -> None:
    """Independencia práctica: cada bit de las semillas de repetición vale 1 ~50 % de las veces."""
    n = 4000
    exp = experiment_seed(7, "balance.v1", {})
    values = [repetition_seed(exp, i) for i in range(n)]
    for bit in range(SEED_BITS):
        ones = sum(v >> bit & 1 for v in values)
        assert abs(ones / n - 0.5) < 0.04, (bit, ones)


# --- Valores de referencia (cambiarlos rompe la reproducibilidad: requiere nueva versión) -------


def test_reference_values_are_stable() -> None:
    tree = seed_tree(42, "ghz.v1", {"n": 3}, 3)
    assert tree.repetitions == (9083957392478684589, 12162642191560100423, 1607130405071194050)


# --- Errores -----------------------------------------------------------------------------------


@pytest.mark.parametrize("bad", [-1, 2**SEED_BITS, True])
def test_invalid_parent_seed(bad: int) -> None:
    with pytest.raises(ValueError, match="semilla"):
        derive_seed(bad, "x")


def test_invalid_inputs() -> None:
    with pytest.raises(ValueError, match="repetitions"):
        seed_tree(1, "x.v1", {}, 0)
    with pytest.raises(ValueError, match="experiment_id"):
        experiment_seed(1, "", {})
    with pytest.raises(ValueError, match="component"):
        component_seed(1, "")
    with pytest.raises(ValueError, match=">= 0"):
        derive_seed(1, -3)
    with pytest.raises(TypeError, match="bool"):
        derive_seed(1, True)
    with pytest.raises(ValueError, match=r"NaN|JSON"):
        params_digest({"x": float("nan")})


@given(seeds)
def test_to_uint32_range(seed: int) -> None:
    assert 0 <= to_uint32(seed) < 2**32


# --- run_id -------------------------------------------------------------------------------------


def test_run_id_is_uuid7() -> None:
    parsed = uuid.UUID(new_run_id())
    assert parsed.version == 7
    assert parsed.variant == uuid.RFC_4122


def test_run_ids_are_unique() -> None:
    ids_ = {new_run_id() for _ in range(2000)}
    assert len(ids_) == 2000


@given(
    st.integers(min_value=0, max_value=2**48 - 2),
    st.integers(min_value=1, max_value=10**6),
    st.binary(min_size=10, max_size=10),
    st.binary(min_size=10, max_size=10),
)
def test_run_ids_sort_by_time(ms: int, delta: int, r1: bytes, r2: bytes) -> None:
    later = min(ms + delta, 2**48 - 1)
    first = new_run_id(unix_ms=ms, random_bytes=r1)
    second = new_run_id(unix_ms=later, random_bytes=r2)
    assert first < second
    assert uuid.UUID(first).version == 7


def test_run_id_rejects_bad_inputs() -> None:
    with pytest.raises(ValueError, match="48 bits"):
        new_run_id(unix_ms=2**48)
    with pytest.raises(ValueError, match="10 bytes"):
        new_run_id(random_bytes=b"x")
