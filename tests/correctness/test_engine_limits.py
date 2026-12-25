"""Cada combinación de la medición de límites (#13) coincide con el motor de referencia.

Las combinaciones cuyo extra no está instalado se omiten.
"""

from __future__ import annotations

import pytest

from umbral.benchmarking.limits import COMBOS, FAMILIES, Combo, Family, applies
from umbral.benchmarking.limits_probe import validate
from umbral.engines.base import EngineUnavailableError, default_registry

CASES = [(c, f) for c in COMBOS for f in FAMILIES if applies(c, f)]


@pytest.mark.parametrize(("combo", "family"), CASES, ids=[f"{c.key}-{f}" for c, f in CASES])
def test_combo_matches_reference(combo: Combo, family: Family) -> None:
    try:
        default_registry().create(combo.engine)
    except EngineUnavailableError as exc:
        pytest.skip(str(exc))
    ok, metric = validate(combo, family, 4 if combo.sampled else 10, seed=13)
    assert ok, metric
