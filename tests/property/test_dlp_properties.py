"""Propiedades del logaritmo discreto sintético (#90) sobre instancias generadas con Hypothesis:
los dos algoritmos clásicos coinciden, las instancias sintéticas son coherentes, la distribución
teórica está normalizada y el posprocesado nunca acepta un x falso."""

from __future__ import annotations

import math

from hypothesis import given, settings
from hypothesis import strategies as st

from umbral.research.arithmetic import mod_pow, multiplicative_order
from umbral.research.dlp import (
    MAX_PRIME,
    discrete_log_brute_force,
    discrete_log_bsgs,
    ideal_distribution,
    recover_logarithm,
    split_outcome,
    synthetic_instance,
)

PRIMES = [p for p in range(3, 600) if all(p % d for d in range(2, math.isqrt(p) + 1))]
TOY_PRIMES = [p for p in PRIMES if p <= 13]
_seeds = st.integers(min_value=0, max_value=2**64 - 1)


@st.composite
def _group_element(draw: st.DrawFn, primes: list[int]) -> tuple[int, int, int]:
    p = draw(st.sampled_from(primes))
    g = draw(st.integers(min_value=2, max_value=p - 1))
    h = draw(st.integers(min_value=1, max_value=p - 1))
    return p, g, h


@given(_group_element(primes=PRIMES))
def test_bsgs_agrees_with_brute_force(case: tuple[int, int, int]) -> None:
    p, g, h = case
    brute = discrete_log_brute_force(g, h, p)
    assert discrete_log_bsgs(g, h, p) == brute
    if brute is not None:
        assert mod_pow(g, brute, p) == h
        assert 0 <= brute < multiplicative_order(g, p)


@given(st.sampled_from([p for p in PRIMES if p <= MAX_PRIME]), st.data(), _seeds)
def test_synthetic_instances_are_consistent(p: int, data: st.DataObject, seed: int) -> None:
    g = data.draw(st.integers(min_value=2, max_value=p - 1))
    inst = synthetic_instance(p, g, 2, seed)
    x = inst.logarithm
    assert 1 <= x < inst.order or inst.order == 2
    assert mod_pow(g, x, p) == inst.target
    assert discrete_log_bsgs(g, inst.target, p) == x


@settings(max_examples=25, deadline=None)
@given(st.sampled_from(TOY_PRIMES), st.data(), _seeds, st.integers(min_value=1, max_value=3))
def test_ideal_distribution_is_normalized_and_recovery_is_sound(
    p: int, data: st.DataObject, seed: int, t: int
) -> None:
    g = data.draw(st.integers(min_value=2, max_value=p - 1))
    inst = synthetic_instance(p, g, t, seed)
    ideal = ideal_distribution(inst)
    assert math.isclose(math.fsum(ideal.values()), 1.0, abs_tol=1e-12)
    for outcome in ideal:
        c, d = split_outcome(outcome, t)
        found = recover_logarithm(inst, c, d)
        assert found is None or found == inst.logarithm
