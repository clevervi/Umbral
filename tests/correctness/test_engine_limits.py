"""Cada combinación de la medición de límites (#13) coincide con el motor de referencia.

Las combinaciones cuyo extra no está instalado se omiten.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from umbral.benchmarking.limits import (
    COMBOS,
    FAMILIES,
    Combo,
    Family,
    applies,
    build_circuit,
    combo_from_key,
)
from umbral.benchmarking.limits_probe import child_main, execute, validate
from umbral.engines.base import EngineUnavailableError, default_registry

CASES = [(c, f) for c in COMBOS for f in FAMILIES if applies(c, f)]


def _require(combo: Combo) -> None:
    try:
        default_registry().create(combo.engine)
    except EngineUnavailableError as exc:
        pytest.skip(str(exc))


@pytest.mark.parametrize(("combo", "family"), CASES, ids=[f"{c.key}-{f}" for c, f in CASES])
def test_combo_matches_reference(combo: Combo, family: Family) -> None:
    _require(combo)
    ok, metric = validate(combo, family, 4 if combo.sampled else 10, seed=13)
    assert ok, metric


@pytest.mark.parametrize("family", ["ghz", "qft", "layers8"])
@pytest.mark.parametrize("engine", ["aer", "tn"])
def test_native_mps_is_not_capped_by_the_library_target(engine: str, family: Family) -> None:
    """``transpile`` rechaza más de 63 qubits: es un tope de Qiskit, no del método."""
    combo = combo_from_key(f"{engine}-mps-complex128-native")
    _require(combo)
    value = execute(combo, build_circuit(family, 100, clifford=False), seed=13)
    assert isinstance(value, complex)
    if family == "ghz":
        assert abs(value) == pytest.approx(2**-0.5)


@pytest.mark.parametrize("combo", [c for c in COMBOS if c.output == "native"], ids=lambda c: c.key)
def test_native_translation_is_reported_before_simulating(combo: Combo) -> None:
    _require(combo)
    calls: list[str] = []
    circuit = build_circuit("ghz", 4, clifford=True)
    execute(combo, circuit, seed=13, on_translated=lambda: calls.append("x"))
    assert calls == ["x"]


def test_child_separates_translation_from_simulation(tmp_path: Path) -> None:
    combo = combo_from_key("stim-stabilizer-complex128-native")
    _require(combo)
    path = tmp_path / "r.json"
    payload = {"combo": combo.key, "family": "layersn", "n": 64, "seed": 13, "mode": "probe"}
    child_main(payload, path)
    data = json.loads(path.read_text(encoding="utf-8"))
    assert (data["cause"], data["phase"]) == ("ok", "run")
    assert data["translate_s"] > data["wall_s"]
