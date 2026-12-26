"""La memoria estimada cubre la medida en la campaña del techo de qubits (#13, #204)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import cast

import pytest

from umbral.core.contracts import EngineOptions, Method, Precision
from umbral.engines.aer import AerEngine
from umbral.engines.base import MEMORY_SAFETY_FRACTION, BaseAdapter
from umbral.engines.ir import CircuitBuilder
from umbral.engines.memory import BYTES_PER_STATE, measured_dense_bytes
from umbral.engines.qsim import QsimEngine
from umbral.engines.reference import ReferenceEngine
from umbral.engines.selection import default_selection_rules
from umbral.engines.stim import StimEngine
from umbral.engines.tn import TensorNetworkEngine

CAMPAIGN = Path(__file__).resolve().parents[2] / "docs/research/engine-limits-campaign/jobs"
"""Registros originales de la campaña (run 51825216979)."""

RUNNER_AVAILABLE_BYTES = 15_146_024_960
"""``MemAvailable`` del runner estándar en la campaña (``aer-statevector-complex128-exact``)."""

ADAPTERS: dict[str, type[BaseAdapter]] = {
    "aer": AerEngine,
    "qsim": QsimEngine,
    "reference": ReferenceEngine,
    "stim": StimEngine,
    "tn": TensorNetworkEngine,
}


def _estimate(engine: str, method: str, precision: str, n: int, shots: int | None) -> int:
    opts = EngineOptions(
        method=cast("Method", method), precision=cast("Precision", precision), shots=shots
    )
    return ADAPTERS[engine]().estimate(CircuitBuilder(n).build(), opts).memory_bytes


def _measurements() -> list[tuple[str, str, int, int]]:
    """``(combinación, circuito, n, memoria del circuito)`` de cada ejecución correcta."""
    rows: list[tuple[str, str, int, int]] = []
    for path in sorted(CAMPAIGN.glob("*.jsonl")):
        combo = path.stem
        if combo.endswith("-native") or combo == "stim-stabilizer-complex128-shots":
            continue  # uso directo de la biblioteca, o muestreo polinómico de Stim
        records = [json.loads(line) for line in path.read_text("utf-8").splitlines()]
        base = min(r["peak_rss_bytes"] for r in records if r["peak_rss_bytes"])
        lowest = 20 if combo.startswith("stim-") else 22
        rows.extend(
            (combo, r["family"], r["n"], r["peak_rss_bytes"] - base)
            for r in records
            if r["cause"] == "ok" and r["peak_rss_bytes"] and lowest <= r["n"] <= 40
        )
    return rows


MEASUREMENTS = _measurements()


def test_campaign_records_are_present() -> None:
    combos = {combo for combo, *_ in MEASUREMENTS}
    assert len(combos) == 17
    assert {family for _, family, *_ in MEASUREMENTS} == {"ghz", "qft", "layers8", "layersn"}


@pytest.mark.parametrize(
    ("combo", "family", "n", "measured"),
    MEASUREMENTS,
    ids=[f"{c}-{f}-{n}" for c, f, n, _ in MEASUREMENTS],
)
def test_estimate_covers_every_measurement(combo: str, family: str, n: int, measured: int) -> None:
    engine, rest = combo.split("-", 1)
    method, precision, mode = rest.rsplit("-", 2)
    shots = None if mode == "exact" else 1024
    assert _estimate(engine, method, precision, n, shots) >= measured


@pytest.mark.parametrize(
    ("combo", "precision"),
    [
        ("aer-statevector-complex128-exact", "complex128"),
        ("qsim-statevector-complex64-exact", "complex64"),
    ],
)
def test_exact_estimate_covers_the_25_qubit_qft_cited_in_the_issue(
    combo: str, precision: str
) -> None:
    """#204 cita QFT exacta de 25 qubits: 199 y 210 bytes por estado con el intérprete incluido."""
    measured = max(m for c, f, n, m in MEASUREMENTS if (c, f, n) == (combo, "qft", 25))
    estimate = _estimate(combo.split("-", maxsplit=1)[0], "statevector", precision, 25, None)
    assert estimate >= measured
    assert estimate > 6 * 32 * 2**25  # más de seis veces la estimación anterior de Aer


@pytest.mark.parametrize(("engine", "method"), sorted({(e, m) for e, m, _ in BYTES_PER_STATE}))
def test_exact_mode_costs_at_least_sampling(engine: str, method: str) -> None:
    exact = BYTES_PER_STATE[(engine, method, True)]
    sampling = BYTES_PER_STATE.get((engine, method, False))
    if sampling is not None and method != "tn-contract":
        assert exact > sampling


def test_unknown_combination_is_rejected() -> None:
    with pytest.raises(ValueError, match="sin medición"):
        measured_dense_bytes("qsim", 4, EngineOptions(method="mps"))


def test_stim_sampling_stays_polynomial() -> None:
    assert _estimate("stim", "stabilizer", "complex128", 1216, 1024) < 10**7


def test_tn_max_bond_adds_the_truncated_mps() -> None:
    opts = EngineOptions(method="mps")
    circuit = CircuitBuilder(10).build()
    unbounded = TensorNetworkEngine().estimate(circuit, opts).memory_bytes
    bounded = TensorNetworkEngine(max_bond=8).estimate(circuit, opts).memory_bytes
    assert unbounded == measured_dense_bytes("tn", 10, opts)
    assert bounded == unbounded + 10 * 2 * 8**2 * 16


def test_every_default_rule_maximum_fits_the_standard_runner() -> None:
    """Los máximos de las reglas caben en el presupuesto del runner con la nueva estimación."""
    budget = int(RUNNER_AVAILABLE_BYTES * MEMORY_SAFETY_FRACTION)
    for rule in default_selection_rules():
        assert rule.max_qubits is not None, rule.name
        modes = (
            [None, 1024]
            if rule.require_shots is None
            else [None if not rule.require_shots else 1024]
        )
        for shots in modes:
            if rule.engine == "stim" and shots is None:
                continue  # tope de 20 qubits en exacto, comprobado por StimEngine
            memory = _estimate(rule.engine, rule.method, rule.precision, rule.max_qubits, shots)
            assert memory <= budget, (rule.name, shots, memory, budget)
