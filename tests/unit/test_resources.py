"""Brecha hasta secp256k1 (#92): recuento exacto de la aritmética de Beauregard, forma cerrada,
modelo de código de superficie y tablas publicadas en docs/research/secp256k1-gap.md."""

from __future__ import annotations

import math
import re
from pathlib import Path

import pytest

from umbral.engines.qasm import to_qasm2
from umbral.research import dlp, shor
from umbral.research.ecdlp_toy import arithmetic_estimate
from umbral.research.resources import (
    CALIBRATION_CZ_ERROR,
    COUNTERFACTUAL_P_HEADER,
    CZ_PER_GATE,
    MEASURED_CZ_LOSS,
    MEASURED_HALF_RETENTION_CZ,
    PUBLISHED_ECDLP_256,
    QEC_P_HEADER,
    QecRow,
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
from umbral.research.reversible_ecc import toffoli_point_addition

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
#
# p_L(d) = A·(p/p_th)^((d+1)/2) es por qubit lógico y CICLO de código (Fowler et al. 2012, ec. 11;
# Gidney y Ekerå 2021). Un paso no Clifford dura d ciclos, así que el algoritmo cumple el
# presupuesto si L·S·d·p_L(d) ≤ B (unión). Hasta #140 el modelo omitía el factor d (p_L por paso):
# esa convención sigue disponible como logical_error_unit="step" solo para las cifras históricas.

A, P_TH, BUDGET = 0.1, 0.01, 0.1
BABBUSH = (1450, 7e7)

# Las 16 distancias de referencia (p_L por ciclo, cota de la unión, A = 0,1, p_th = 1 %, B = 0,1),
# recalculadas de forma independiente en #140; el test comprueba además que son impares y mínimas.
REFERENCE_DISTANCES = {
    # p: (Babbush, Roetteler, UMBRAL Beauregard, UMBRAL ECDLP reversible)
    0.005: (85, 109, 115, 105),
    0.002: (35, 47, 49, 45),
    0.001: (25, 31, 33, 31),
    0.0001: (13, 15, 17, 15),
}
# Las mismas cargas con la convención histórica por paso: las cifras que publicaba la página.
HISTORICAL_STEP_DISTANCES = {
    0.0089: (435, 571, 603, 549),
    0.0021: (33, 43, 45, 41),
    0.001: (23, 29, 31, 27),
    0.0001: (11, 15, 15, 13),
}


def _cycle_union_failure(qubits: int, steps: float, p: float, d: int) -> float:
    """Oráculo independiente del criterio: L·S·d·A·(p/p_th)^((d+1)/2)."""
    return qubits * steps * d * A * (p / P_TH) ** ((d + 1) / 2)


def _loads() -> list[tuple[int, float]]:
    rows = qec_rows([1e-3])
    return [(r.logical_qubits, r.non_clifford_steps) for r in rows]


def test_workloads_are_the_declared_ones() -> None:
    assert [q for q, _ in _loads()] == [1450, 2330, 515, 3594]
    steps = [s for _, s in _loads()]
    assert steps[:2] == [7e7, 1.26e11]
    assert steps[2] == pytest.approx(3.4322732175e12, rel=1e-10)
    assert steps[3] == 2 * 257 * toffoli_point_addition(256)


@pytest.mark.parametrize("p", sorted(REFERENCE_DISTANCES))
def test_reference_distances_per_cycle(p: float) -> None:
    for (qubits, steps), expected in zip(_loads(), REFERENCE_DISTANCES[p], strict=True):
        estimate = surface_code_estimate(qubits, steps, p)
        d = estimate.distance
        assert d is not None
        assert d == expected
        assert d % 2 == 1
        assert _cycle_union_failure(qubits, steps, p, d) <= BUDGET
        assert d == 3 or _cycle_union_failure(qubits, steps, p, d - 2) > BUDGET


@pytest.mark.parametrize("p", sorted(HISTORICAL_STEP_DISTANCES))
def test_historical_step_convention_reproduces_the_old_figures(p: float) -> None:
    """Regresión: con p_L por paso salen exactamente las distancias publicadas antes de #140."""
    model = SurfaceCodeModel(logical_error_unit="step")
    for (qubits, steps), expected in zip(_loads(), HISTORICAL_STEP_DISTANCES[p], strict=True):
        assert surface_code_estimate(qubits, steps, p, model).distance == expected


def test_logical_error_is_per_cycle() -> None:
    model = SurfaceCodeModel()
    estimate = surface_code_estimate(*BABBUSH, 1e-3, model)
    d = estimate.distance
    assert d == 25
    assert estimate.logical_error_per_cycle == pytest.approx(A * (1e-3 / P_TH) ** ((d + 1) / 2))
    assert estimate.logical_error_per_cycle == pytest.approx(model.logical_error(1e-3, d))
    step = surface_code_estimate(*BABBUSH, 1e-3, SurfaceCodeModel(logical_error_unit="step"))
    assert step.logical_error_per_cycle is None


def test_step_failure_uses_exactly_d_cycles() -> None:
    """Fallo de un paso = d ciclos de p_L, una sola vez: ni se omite d ni se cuenta dos veces."""
    for p in REFERENCE_DISTANCES:
        for qubits, steps in _loads():
            e = surface_code_estimate(qubits, steps, p)
            assert e.distance is not None
            assert e.logical_error_per_cycle is not None
            d, p_l = e.distance, e.logical_error_per_cycle
            assert e.step_failure_bound == pytest.approx(d * p_l)
            assert e.step_failure_independent == pytest.approx(1 - (1 - p_l) ** d, rel=1e-6)
            assert e.code_cycles == pytest.approx(steps * d)
            assert e.algorithm_failure == pytest.approx(qubits * steps * d * p_l)
            assert e.algorithm_failure is not None
            assert e.algorithm_failure <= BUDGET


def test_union_bound_dominates_the_independent_probability() -> None:
    model = SurfaceCodeModel()
    for p in (0.009, 0.005, 0.001, 1e-4):
        for d in range(3, 400, 2):
            p_l = model.logical_error(p, d)
            exact = -math.expm1(d * math.log1p(-p_l))
            assert exact <= d * p_l * (1 + 1e-12)


@pytest.mark.parametrize("p", sorted(REFERENCE_DISTANCES))
def test_union_and_independent_select_the_same_distance(p: float) -> None:
    """En los 16 casos de referencia la probabilidad exacta con independencia elige la misma d."""
    independent = SurfaceCodeModel(failure_bound="independent")
    for qubits, steps in _loads():
        union = surface_code_estimate(qubits, steps, p)
        exact = surface_code_estimate(qubits, steps, p, independent)
        assert exact.distance == union.distance
        assert exact.algorithm_failure is not None
        assert union.algorithm_failure is not None
        assert exact.algorithm_failure <= union.algorithm_failure <= BUDGET


def test_independent_bound_never_needs_more_distance() -> None:
    independent = SurfaceCodeModel(failure_bound="independent")
    for p in (0.009, 0.0089, 0.007, 0.003, 0.0021, 0.0005):
        for qubits, steps in _loads():
            union = surface_code_estimate(qubits, steps, p).distance
            exact = surface_code_estimate(qubits, steps, p, independent).distance
            assert union is not None
            assert exact is not None
            assert exact <= union


def test_distance_decreases_with_physical_error() -> None:
    grid = (0.009, 0.007, 0.005, 0.003, 0.002, 0.001, 5e-4, 1e-4, 1e-5)
    for qubits, steps in _loads():
        distances = [surface_code_estimate(qubits, steps, p).distance or 0 for p in grid]
        assert all(d > 0 for d in distances)
        assert distances == sorted(distances, reverse=True)


def test_distance_grows_when_the_threshold_drops() -> None:
    thresholds = (0.02, 0.01, 0.0057, 0.003)
    distances = [
        surface_code_estimate(*BABBUSH, 1e-3, SurfaceCodeModel(threshold=t)).distance or 0
        for t in thresholds
    ]
    assert all(d > 0 for d in distances)
    assert distances == sorted(distances)
    assert distances[0] < distances[-1]


def test_distance_grows_with_prefactor_and_with_a_tighter_budget() -> None:
    by_prefactor = [
        surface_code_estimate(*BABBUSH, 0.005, SurfaceCodeModel(prefactor=a)).distance or 0
        for a in (0.03, 0.1, 0.3)
    ]
    by_budget = [
        surface_code_estimate(*BABBUSH, 0.005, SurfaceCodeModel(failure_budget=b)).distance or 0
        for b in (0.5, 0.1, 0.01)
    ]
    assert by_prefactor == sorted(by_prefactor)
    assert by_prefactor[0] < by_prefactor[-1]
    assert by_budget == sorted(by_budget)
    assert by_budget[0] < by_budget[-1]


@pytest.mark.parametrize("p", [0.01, 0.011, 0.5])
def test_no_solution_at_or_above_threshold(p: float) -> None:
    estimate = surface_code_estimate(*BABBUSH, p)
    assert not estimate.feasible
    assert estimate.physical_qubits is None
    assert estimate.runtime_seconds is None
    assert estimate.code_cycles is None


@pytest.mark.parametrize(
    ("kwargs", "message"),
    [
        ({"threshold": 0.0}, "threshold"),
        ({"threshold": 1.0}, "threshold"),
        ({"prefactor": 0.0}, "prefactor"),
        ({"cycle_seconds": 0.0}, "cycle_seconds"),
        ({"routing_overhead": 0.5}, "routing_overhead"),
        ({"failure_budget": 0.0}, "failure_budget"),
        ({"failure_budget": 1.0}, "failure_budget"),
        ({"max_distance": 1}, "max_distance"),
        ({"max_distance": 10}, "max_distance"),
        ({"logical_error_unit": "paso"}, "logical_error_unit"),
        ({"failure_bound": "exacta"}, "failure_bound"),
    ],
)
def test_incoherent_models_are_rejected(kwargs: dict[str, object], message: str) -> None:
    with pytest.raises(ValueError, match=message):
        SurfaceCodeModel(**kwargs)  # pyright: ignore[reportArgumentType]


def test_physical_qubits_and_runtime_follow_the_new_distance() -> None:
    model = SurfaceCodeModel()
    estimate = surface_code_estimate(*BABBUSH, 1e-3, model)
    assert estimate.distance == 25
    assert estimate.physical_qubits == pytest.approx(1.5 * 1450 * 2 * 26**2)
    assert estimate.runtime_seconds == pytest.approx(7e7 * 25 * 1e-6)
    assert estimate.code_cycles == pytest.approx(7e7 * 25)
    slow = surface_code_estimate(*BABBUSH, 1e-3, SurfaceCodeModel(cycle_seconds=2e-6))
    assert slow.runtime_seconds == pytest.approx(2 * (estimate.runtime_seconds or 0))
    # Antes de #140 (p_L por paso) la misma carga daba d = 23.
    step = surface_code_estimate(*BABBUSH, 1e-3, SurfaceCodeModel(logical_error_unit="step"))
    assert step.distance == 23
    assert step.physical_qubits == pytest.approx(1.5 * 1450 * 2 * 24**2)
    assert step.runtime_seconds == pytest.approx(7e7 * 23 * 1e-6)


def test_surface_code_distance_cap() -> None:
    model = SurfaceCodeModel(max_distance=5)
    assert not surface_code_estimate(*BABBUSH, 1e-3, model).feasible


def test_measured_magnitudes_are_not_physical_rates() -> None:
    """P1 (#140): las constantes conservan su valor y ninguna tabla las usa como p."""
    assert MEASURED_CZ_LOSS == 0.0089
    assert MEASURED_HALF_RETENTION_CZ == 81
    assert CALIBRATION_CZ_ERROR == 0.0021
    assert MEASURED_CZ_LOSS not in DOC_QEC_ERRORS
    assert CALIBRATION_CZ_ERROR not in DOC_QEC_ERRORS


# --- Tablas y cifras de la documentación ----------------------------------------------------

DOC_QEC_ERRORS = (0.005, 0.002, 1e-3, 1e-4)
"""Tasas físicas uniformes HIPOTÉTICAS de la tabla de §4 (0,1 % es el supuesto de Babbush)."""
COUNTERFACTUAL_ERRORS = (MEASURED_CZ_LOSS, CALIBRATION_CZ_ERROR)
REVERSIBLE_DOC = ROOT / "docs" / "research" / "reversible-arithmetic.md"


def _doc() -> str:
    return DOC.read_text(encoding="utf-8")


def _section(text: str, start: str, end: str) -> str:
    begin = text.index(start)
    return text[begin : text.index(end, begin)]


def _qec_cells(rows: list[QecRow], workload: str, p: float) -> list[str]:
    """Celdas de la fila de ``qec_markdown`` para una carga y una p."""
    for row in rows:
        if row.workload.startswith(workload) and row.estimate.physical_error == p:
            line = qec_markdown([row]).splitlines()[2]
            return [cell.strip() for cell in line.strip("|").split("|")]
    raise AssertionError(f"sin fila para {workload} con p = {p}")


def test_scaling_table_in_the_docs_is_reproducible() -> None:
    table = scaling_markdown(scaling_rows([2, 3, 4, 8, 16, 32, 64, 128, 256]))
    assert table in _doc()


def test_qec_table_in_the_docs_is_reproducible() -> None:
    table = qec_markdown(qec_rows(list(DOC_QEC_ERRORS)))
    main = _section(_doc(), "## 4.", "### Por qué no hay filas")
    assert table in main


def test_qec_table_has_no_measured_magnitude_as_p() -> None:
    main = _section(_doc(), "## 4.", "### Por qué no hay filas")
    rows = [line for line in main.splitlines() if line.startswith("| ") and "Toffoli" in line]
    rows += [line for line in main.splitlines() if line.startswith("| UMBRAL")]
    assert rows
    for line in rows:
        assert "| 0,89 % |" not in line
        assert "| 0,21 % |" not in line


def test_counterfactual_is_kept_and_labelled() -> None:
    """El contrafactual histórico: las cifras que publicaba la página (0,89 % y 0,21 % como p,
    p_L por paso), en su recuadro y regeneradas con la convención antigua."""
    box = _section(_doc(), "**Contrafactual del modelo anterior (no es una estimación).**", "## 5.")
    model = SurfaceCodeModel(logical_error_unit="step")
    table = qec_markdown(qec_rows(list(COUNTERFACTUAL_ERRORS), model), COUNTERFACTUAL_P_HEADER)
    assert table in box
    assert QEC_P_HEADER not in box
    assert "pérdida agregada observada" in box
    assert "magnitud de calibración publicada" in box
    assert "ninguna es una tasa física uniforme ni una tasa física por paso" in box
    per_cycle = surface_code_estimate(*BABBUSH, MEASURED_CZ_LOSS).distance
    assert per_cycle == 543
    assert f"daría d = {per_cycle} para la carga de Babbush et al. con 0,89 %" in box


def test_gap_table_in_the_docs_is_reproducible() -> None:
    assert gap_markdown(gap_rows()) in _doc()


def test_gap_rows_label_every_figure() -> None:
    rows = gap_rows()
    for row in rows:
        assert row.measured_class in {"hardware_measured", "published"}
        assert row.required_class in {"published", "estimated"}
        assert row.factor is None or row.factor > 1
    # Las magnitudes medidas no se dividen entre una tasa física supuesta.
    uncomparable = [row.dimension for row in rows if row.factor is None]
    assert uncomparable == [
        "Pérdida de señal por `cz` (observación agregada)",
        "Error de `cz` publicado por IBM (calibración)",
    ]


def test_gap_depth_row_uses_the_per_cycle_estimate() -> None:
    estimate = surface_code_estimate(*BABBUSH, 1e-3)
    depth = next(row for row in gap_rows() if row.dimension == "Profundidad")
    assert estimate.code_cycles is not None
    assert depth.factor == pytest.approx(estimate.code_cycles / 448)
    assert f"d = {estimate.distance}," in depth.required


def test_prose_figures_match_the_tables() -> None:
    """Las cifras que el texto de §4, §5 y «Qué haría falta» toma de las tablas."""
    doc = _doc()
    rows = qec_rows(list(DOC_QEC_ERRORS))
    babbush = _qec_cells(rows, "Babbush", 1e-3)
    assert f"da d = {babbush[4]}, {babbush[5]} qubits físicos y {babbush[6]}" in doc
    physical = surface_code_estimate(*BABBUSH, 1e-3).physical_qubits or 0
    assert f"unas {round(physical / 5e5)} veces los < 5·10⁵" in doc
    assert f"da unas {round(physical / 5e5)} veces más qubits que Babbush" in doc
    assert f"{babbush[5]} con este modelo" in doc
    near = _qec_cells(rows, "Babbush", 0.005)
    assert f"pide d = {near[4]} y {near[5]} qubits físicos" in doc
    assert f"(d = {near[4]} con una p uniforme de 0,5 % en §4)" in doc
    beauregard = _qec_cells(rows, "UMBRAL, Beauregard", 1e-4)
    assert f"incluso con p = 0,01 % ({beauregard[6]})" in doc
    ecdlp = _qec_cells(rows, "UMBRAL, aritmética reversible", 1e-3)
    assert f"baja a unos {ecdlp[6]} con p = 0,1 %, con {ecdlp[5]} qubits físicos" in doc
    estimate = surface_code_estimate(*BABBUSH, 1e-3)
    cycles = estimate.code_cycles or 0
    required = SurfaceCodeModel().failure_budget / (1450 * cycles)
    gap = gap_markdown(gap_rows())
    required_text = re.search(r"p_L ≤ (\S+) por qubit lógico y ciclo", gap)
    assert required_text is not None
    mantissa, power = required_text.group(1).split("·10")
    exponent = int(power.translate(str.maketrans("⁰¹²³⁴⁵⁶⁷⁸⁹⁻", "0123456789-")))
    assert float(mantissa.replace(",", ".")) * 10.0**exponent == pytest.approx(required, rel=3e-3)
    assert (
        f"p_L ≤ {required_text.group(1)} por qubit lógico y ciclo** "
        f"(distancia {estimate.distance}" in doc
    )
    cycles_text = re.search(r"\| (\S+) ciclos de corrección", gap)
    assert cycles_text is not None
    assert f"sin fallo ({cycles_text.group(1)})" in doc
    depth = next(row for row in gap_rows() if row.dimension == "Profundidad")
    assert depth.factor is not None
    lead, power = f"{depth.factor:.0e}".split("e+")
    superscript = str(int(power)).translate(str.maketrans("0123456789", "⁰¹²³⁴⁵⁶⁷⁸⁹"))
    assert f"unas {lead}·10{superscript} en profundidad" in doc


def test_exact_and_union_claim_in_the_docs_holds() -> None:
    """§4 afirma que la probabilidad exacta da la misma d en todas las filas de la tabla."""
    assert "sale la misma d en todas las filas de la tabla" in _doc()
    independent = SurfaceCodeModel(failure_bound="independent")
    for row in qec_rows(list(DOC_QEC_ERRORS)):
        exact = surface_code_estimate(
            row.logical_qubits, row.non_clifford_steps, row.estimate.physical_error, independent
        )
        assert exact.distance == row.estimate.distance


def test_reversible_arithmetic_quotes_the_current_estimate() -> None:
    """reversible-arithmetic.md cita la fila del ECDLP reversible con p = 0,1 %."""
    ecdlp = _qec_cells(qec_rows([1e-3]), "UMBRAL, aritmética reversible", 1e-3)
    text = REVERSIBLE_DOC.read_text(encoding="utf-8")
    assert f"unos {ecdlp[5]} qubits físicos durante unos {ecdlp[6]}" in text


@pytest.mark.parametrize(
    "stale",
    [
        "d = 23",
        "2,5·10⁶",
        "2,51·10⁶",
        "26,8 min",
        "27 minutos",
        "8,5·10⁶",
        "8,45·10⁶",
        "6,5 días",
        "9,85·10⁻¹³",
        "1,61·10⁹",
        "p_L ≤ 10⁻¹²",
        "d = 435",
        "p/p_th ≈ 0,9",
        "p/p_th de 0,89",
        "Con la pérdida medida (0,89 %)",
    ],
)
def test_stale_figures_are_gone(stale: str) -> None:
    """Cifras del modelo por paso (o del 0,89 % como p) que ya no deben aparecer fuera del
    contrafactual. La tabla de sensibilidad queda fuera de la búsqueda: con A = 0,03 y p = 0,1 %
    por ciclo da legítimamente d = 23, 2,51·10⁶ y 26,8 min (otra combinación de parámetros)."""
    doc = _doc()
    box = _section(doc, "**Contrafactual del modelo anterior (no es una estimación).**", "## 5.")
    sensitivity = _section(doc, "### Sensibilidad a A, p_th y B", "### Por qué no hay filas")
    assert stale not in doc.replace(box, "").replace(sensitivity, "")
    assert stale not in REVERSIBLE_DOC.read_text(encoding="utf-8")


def test_docs_make_no_attack_claims() -> None:
    text = DOC.read_text(encoding="utf-8").lower()
    assert "no usa claves, direcciones ni transacciones reales" in text
    assert "secp256k1" in text
