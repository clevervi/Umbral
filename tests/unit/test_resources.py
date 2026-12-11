"""Brecha hasta secp256k1 (#92): recuento exacto de la aritmética de Beauregard, forma cerrada,
modelo de código de superficie y tablas publicadas en docs/research/secp256k1-gap.md."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from umbral.engines.qasm import to_qasm2
from umbral.research import dlp, shor
from umbral.research.ecdlp_toy import arithmetic_estimate
from umbral.research.resources import (
    CZ_PER_GATE,
    MEASURED_CZ_LOSS,
    PUBLISHED_ECDLP_256,
    SurfaceCodeModel,
    beauregard_dense,
    gap_markdown,
    gap_rows,
    max_error_for_retention,
    qec_markdown,
    qec_rows,
    retention,
    rotation_t_count,
    scaling_markdown,
    scaling_rows,
    shor_counts,
    surface_code_estimate,
)

ROOT = Path(__file__).resolve().parents[2]
DOC = ROOT / "docs" / "research" / "secp256k1-gap.md"

DLP_CASES = dlp.load_cases((ROOT / "experiments" / "discrete_log.toml").read_text(encoding="utf-8"))
SHOR_CASES = shor.load_cases((ROOT / "experiments" / "shor_order.toml").read_text(encoding="utf-8"))


def _cz(counts: dict[str, int]) -> int:
    return sum(CZ_PER_GATE.get(gate, 0) * count for gate, count in counts.items())


# --- Recuento exacto frente al circuito construido -----------------------------------------


@pytest.mark.parametrize("case", DLP_CASES, ids=lambda c: c.instance.name)
def test_exact_counts_match_discrete_log_circuit(case: dlp.ExperimentCase) -> None:
    i = case.instance
    circuit = dlp.discrete_log_circuit(i)
    counts = shor_counts(i.prime, (i.generator, i.target), i.exponent_qubits)
    assert counts == dict(circuit.count_ops())


@pytest.mark.parametrize("case", SHOR_CASES, ids=lambda c: c.instance.name)
def test_exact_counts_match_order_finding_circuit(case: shor.ExperimentCase) -> None:
    i = case.instance
    circuit = shor.order_finding_circuit(i)
    assert shor_counts(i.modulus, (i.base,), i.counting_qubits) == dict(circuit.count_ops())


@pytest.mark.parametrize("case", DLP_CASES, ids=lambda c: c.instance.name)
def test_dense_form_is_an_upper_bound(case: dlp.ExperimentCase) -> None:
    i = case.instance
    exact = shor_counts(i.prime, (i.generator, i.target), i.exponent_qubits)
    dense = beauregard_dense(i.work_bits, i.exponent_qubits, 2)
    assert dense.qubits == i.num_qubits
    for gate, count in exact.items():
        assert count <= dense.gate_counts.get(gate, 0), gate
    # Las puertas que no dependen de las constantes coinciden exactamente.
    for gate in ("cswap", "h", "measure"):
        assert exact[gate] == dense.gate_counts[gate]


def test_leading_term_is_quartic_for_the_discrete_log() -> None:
    for n in (64, 128, 256):
        cp = beauregard_dense(n, n, 2).gate_counts["cp"]
        assert cp / (8 * n * n * (n + 1) ** 2) == pytest.approx(1, abs=0.08)
    ratio = (
        beauregard_dense(256, 256, 2).cz_equivalent / beauregard_dense(128, 128, 2).cz_equivalent
    )
    assert 15 < ratio < 16.5


def test_semiclassical_qubits() -> None:
    assert beauregard_dense(256, 256, 2).semiclassical_qubits == 515
    assert beauregard_dense(256, 256, 2).qubits == 1026


def test_invalid_arguments() -> None:
    with pytest.raises(ValueError, match="N ≥ 3"):
        shor_counts(2, (1,), 1)
    with pytest.raises(ValueError, match="al menos una base"):
        shor_counts(15, (), 1)
    with pytest.raises(ValueError, match="n ≥ 2"):
        beauregard_dense(1, 1)
    with pytest.raises(ValueError, match="qubits lógicos"):
        surface_code_estimate(0, 1, 1e-3)
    with pytest.raises(ValueError, match="0 < p < 1"):
        surface_code_estimate(1, 1, 1.5)


def test_cz_equivalent_matches_qiskit_transpilation() -> None:
    """Las ``cz`` de :data:`CZ_PER_GATE` son las que da Qiskit sin conectividad ni optimización."""
    qiskit = pytest.importorskip("qiskit")
    qasm2 = pytest.importorskip("qiskit.qasm2")
    for p, g, h, t, expected in ((3, 2, 2, 1, 816), (5, 2, 3, 2, 3604)):
        circuit = dlp.discrete_log_circuit(dlp.DiscreteLogInstance(p, g, h, t))
        assert _cz(shor_counts(p, (g, h), t)) == expected
        qc = qasm2.loads(to_qasm2(circuit), custom_instructions=qasm2.LEGACY_CUSTOM_INSTRUCTIONS)
        compiled = qiskit.transpile(
            qc, basis_gates=["cz", "rz", "sx", "x"], optimization_level=0, seed_transpiler=41
        )
        assert compiled.count_ops()["cz"] == expected


# --- Retención y rotaciones ----------------------------------------------------------------


def test_retention_model() -> None:
    assert retention(0) == 1
    assert retention(81) == pytest.approx(0.485, abs=0.005)
    for cz in (81, 10**6, 7 * 10**10):
        assert retention(cz, max_error_for_retention(cz)) == pytest.approx(0.5)
    assert max_error_for_retention(1) == pytest.approx(0.5)
    assert MEASURED_CZ_LOSS == 0.0089


def test_rotation_t_count() -> None:
    assert rotation_t_count(2**-10) == pytest.approx(30)


# --- Estimaciones publicadas ----------------------------------------------------------------


def test_rnsl_formula_and_published_count() -> None:
    estimate = arithmetic_estimate(256)
    assert estimate.qubits == 2330
    assert estimate.toffoli == pytest.approx(1.287e11, rel=1e-3)
    rnsl = PUBLISHED_ECDLP_256[0]
    assert rnsl.logical_qubits == estimate.qubits
    assert rnsl.toffoli is not None
    assert rnsl.toffoli <= estimate.toffoli


def test_published_entries() -> None:
    keys = [e.key for e in PUBLISHED_ECDLP_256]
    assert len(keys) == len(set(keys))
    litinski = next(e for e in PUBLISHED_ECDLP_256 if e.key == "litinski2023")
    assert litinski.physical_qubits == 6000 * 1152
    # Una sola instancia: (44k + 65)·10⁶ con k = 1, no los 5·10⁷ amortizados del título.
    assert litinski.toffoli == pytest.approx((44 * 1 + 65) * 1e6)
    for estimate in PUBLISHED_ECDLP_256:
        assert estimate.source
        assert estimate.status in {"peer_reviewed", "preprint"}


def test_published_entries_are_in_scientific_background() -> None:
    """Cada estimación del código figura en la revisión crítica (#15) con su estado."""
    doc = (ROOT / "docs" / "research" / "SCIENTIFIC_BACKGROUND.md").read_text(encoding="utf-8")
    start = doc.index("## 2. Estimaciones publicadas")
    section = doc[start : doc.index("## 2.5", start)]
    preprints = section[section.index("### 2.2") : section.index("### 2.3")]
    for estimate in PUBLISHED_ECDLP_256:
        identifier = re.search(r"arXiv:\S+|ePrint \S+", estimate.reference)
        assert identifier is not None, estimate.key
        identifier = identifier.group(0).rstrip(";")
        assert identifier in section, estimate.key
        if estimate.key in {"luo2026", "haner2026"}:
            assert estimate.status == "preprint"
            assert identifier in preprints, estimate.key


# --- Modelo de código de superficie ---------------------------------------------------------


def test_surface_code_above_threshold_has_no_solution() -> None:
    estimate = surface_code_estimate(1450, 7e7, 0.011)
    assert not estimate.feasible
    assert estimate.physical_qubits is None


def test_surface_code_distance_is_minimal() -> None:
    model = SurfaceCodeModel()
    estimate = surface_code_estimate(1450, 7e7, 1e-3, model)
    assert estimate.distance == 23
    d = estimate.distance

    def failure(distance: int) -> float:
        return 1450 * 7e7 * model.prefactor * (1e-3 / model.threshold) ** ((distance + 1) / 2)

    assert failure(d) <= model.failure_budget < failure(d - 2)
    assert estimate.physical_qubits == pytest.approx(1.5 * 1450 * 2 * 24**2)
    assert estimate.runtime_seconds == pytest.approx(7e7 * 23 * 1e-6)


def test_surface_code_distance_decreases_with_error() -> None:
    distances = [surface_code_estimate(1450, 7e7, p).distance for p in (0.0089, 2.1e-3, 1e-3, 1e-4)]
    assert all(d is not None for d in distances)
    assert distances == sorted(distances, key=lambda d: -(d or 0))


def test_surface_code_distance_cap() -> None:
    model = SurfaceCodeModel(max_distance=5)
    assert not surface_code_estimate(1450, 7e7, 1e-3, model).feasible


# --- Tablas de la documentación -------------------------------------------------------------


def test_scaling_table_in_the_docs_is_reproducible() -> None:
    table = scaling_markdown(scaling_rows([2, 3, 4, 8, 16, 32, 64, 128, 256]))
    assert table in DOC.read_text(encoding="utf-8")


def test_qec_table_in_the_docs_is_reproducible() -> None:
    table = qec_markdown(qec_rows([0.0089, 0.0021, 1e-3, 1e-4]))
    assert table in DOC.read_text(encoding="utf-8")


def test_gap_table_in_the_docs_is_reproducible() -> None:
    assert gap_markdown(gap_rows()) in DOC.read_text(encoding="utf-8")


def test_gap_rows_label_every_figure() -> None:
    for row in gap_rows():
        assert row.measured_class in {"hardware_measured", "published"}
        assert row.required_class in {"published", "estimated"}
        assert row.factor > 1


def test_docs_make_no_attack_claims() -> None:
    text = DOC.read_text(encoding="utf-8").lower()
    assert "no usa claves, direcciones ni transacciones reales" in text
    assert "secp256k1" in text
