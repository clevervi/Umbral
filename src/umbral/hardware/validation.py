"""Validación de cuentas medidas en hardware frente a la referencia ideal (#87).

Métricas (todas sobre la distribución empírica ``p̂`` de las cuentas y la ideal ``q``):

- distancia de variación total ``TVD = ½ Σ |p̂ - q|``;
- fidelidad de Hellinger (clásica) ``F = (Σ √(p̂·q))²``;
- ``P(ideal)``: fracción de disparos en los resultados de probabilidad ideal no nula, con
  intervalo de Wilson al 95 % (Wilson, 1927, doi:10.1080/01621459.1927.10502953).

Criterio del veredicto GHZ (documentado en METHODOLOGY §2 y en el informe):

- ``pass`` si el límite inferior del intervalo de ``P(0…0 o 1…1)`` supera 0.5: más de la mitad
  de los disparos cae en los resultados ideales con 95 % de confianza. 0.5 es el valor de una
  distribución uniforme para n = 2 y está por encima de ella para n > 2 (2/2ⁿ);
- ``fail`` si el límite superior no llega a 0.5;
- ``inconclusive`` en otro caso (pocos disparos para decidir).

Un ``pass`` no certifica entrelazamiento: solo mide poblaciones, no coherencias.

Los circuitos de ``qft_qpe.v1`` (#89) se validan con la probabilidad de una estimación correcta
de la fase, con el mismo intervalo de Wilson y el mismo umbral de 0.5.

Los de ``ecdlp_toy.v1`` en QPU (#91) se validan frente al azar, no frente a 0.5: la fracción de
disparos cuyo posprocesado clásico da una solución verificada, contra la que daría una medida
uniforme. Es el criterio de señal de un algoritmo cuyo ideal ya está cerca del azar.

Los de ``reversible_pieces.v1`` (#135) son deterministas: una sola cadena correcta, que exige el
resultado bien calculado y las ancillas limpias. Se validan al 99 % frente al azar y frente a
las hipótesis nulas que discriminan: «identidad» (el circuito no hace nada) y «relajación»
(todo ceros).
"""

from __future__ import annotations

import math
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass
from fractions import Fraction
from types import MappingProxyType
from typing import Final

from umbral.core.contracts import JSONValue, Verdict, VerdictStatus
from umbral.research.ghz_parity import fidelity, fidelity_from_counts, parity
from umbral.research.phase_estimation import correct_outcomes

__all__ = [
    "GHZ_FIDELITY_CRITERION",
    "GHZ_THRESHOLD",
    "PARITY_CRITERION",
    "PHASE_CRITERION",
    "PHASE_FAMILIES_CRITERION",
    "REVERSIBLE_CRITERION",
    "REVERSIBLE_FAMILIES_CRITERION",
    "SIGNAL_CRITERION",
    "SIGNAL_FAMILIES_CRITERION",
    "Z_95",
    "Z_99",
    "HardwareValidation",
    "PhaseCase",
    "ReversibleCase",
    "ReversibleTarget",
    "SignalCase",
    "ghz_fidelity_metrics",
    "hellinger_fidelity",
    "total_variation",
    "validate_ghz",
    "validate_ghz_fidelity",
    "validate_parity",
    "validate_phase_estimate",
    "validate_phase_families",
    "validate_reversible",
    "validate_reversible_families",
    "validate_signal",
    "validate_signal_families",
    "wilson_interval",
]

Z_95: Final = 1.959963984540054
"""Cuantil 0.975 de la normal estándar."""
Z_99: Final = 2.5758293035489004
"""Cuantil 0.995 de la normal estándar."""

GHZ_THRESHOLD: Final = 0.5

GHZ_CRITERION: Final = (
    "P(0…0 o 1…1) con intervalo de Wilson al 95 %: pass si el límite inferior > 0.5, "
    "fail si el límite superior ≤ 0.5, inconclusive en otro caso. Solo poblaciones: no "
    "certifica entrelazamiento."
)

PARITY_CRITERION: Final = (
    "Paridad Σ (-1)^peso(x) p(x) con intervalo normal al 95 %: pass si el intervalo excluye 0 "
    "con el signo de la ideal, fail si lo excluye con el signo contrario, inconclusive si "
    "contiene 0. Comprueba la fase de la oscilación; el entrelazamiento lo decide el veredicto "
    "del experimento (F)."
)

GHZ_FIDELITY_CRITERION: Final = (
    "F = (P + C)/2 por tamaño: P = P(0…0) + P(1…1) y C = 2|I_n|, la componente de frecuencia n "
    "de la paridad en N fases equiespaciadas (N impar > n), con intervalo normal al 95 % por "
    "propagación de errores. Cada tamaño pasa si el límite inferior > 0.5 (entrelazamiento "
    "genuino de n qubits) y falla si el superior ≤ 0.5. El experimento pasa si pasan todos, "
    "falla si alguno falla e inconclusive en otro caso."
)


PHASE_CRITERION: Final = (
    "P(estimación correcta): fracción de disparos con |y/2^t - φ| < 1/2^t (distancia circular), "
    "con intervalo de Wilson al 95 %: pass si el límite inferior > 0.5, fail si el superior "
    "≤ 0.5, inconclusive en otro caso. Con φ exacta (k/2^t) solo cuenta y = k; si no, las dos "
    "estimaciones más cercanas."
)

PHASE_FAMILIES_CRITERION: Final = (
    "Por familia (QFT inversa de n qubits, QPE con t qubits de conteo): P(estimación correcta) "
    "con los disparos de todos sus circuitos, intervalo de Wilson al 95 % y retención "
    "P/P_ideal. El experimento pasa si pasan todos los circuitos, falla si alguno falla e "
    "inconclusive en otro caso."
)

SIGNAL_CRITERION: Final = (
    "P(éxito): fracción de disparos cuyo posprocesado clásico da una solución verificada, con "
    "intervalo de Wilson al 95 %, frente a u, la de una medida uniforme (resultados aceptados / "
    "2^bits): pass si el límite inferior > u (señal sobre el azar), fail si el superior ≤ u, "
    "inconclusive si contiene u. Visibilidad V = (P - u)/(P_ideal - u): 1 en el ideal, 0 con "
    "ruido despolarizante total."
)

SIGNAL_FAMILIES_CRITERION: Final = (
    "Por familia: P(éxito) con los disparos de todos sus circuitos, intervalo de Wilson al 95 %, "
    "azar u y visibilidad V = (P - u)/(P_ideal - u), con u y P_ideal medias por disparo. El "
    "veredicto usa solo los circuitos de las familias declaradas de veredicto: pass si todos "
    "pasan (señal sobre el azar en cada instancia), fail si alguno falla e inconclusive en otro "
    "caso. Las demás familias miden la caída con la profundidad, sin veredicto."
)


def _status(low: float, high: float, threshold: float = GHZ_THRESHOLD) -> VerdictStatus:
    """Veredicto de un intervalo frente a un umbral (0.5 por defecto)."""
    if low > threshold:
        return "pass"
    if high <= threshold:
        return "fail"
    return "inconclusive"


def _empirical(counts: Mapping[str, int]) -> dict[str, float]:
    shots = sum(counts.values())
    if shots <= 0:
        raise ValueError("cuentas vacías: no hay disparos que validar")
    return {k: v / shots for k, v in counts.items()}


def _check_widths(counts: Mapping[str, int], reference: Mapping[str, float]) -> None:
    widths = {len(k) for k in (*counts, *reference)}
    if len(widths) != 1:
        raise ValueError("cuentas y referencia con cadenas de bits de distinto ancho")


def total_variation(counts: Mapping[str, int], reference: Mapping[str, float]) -> float:
    _check_widths(counts, reference)
    empirical = _empirical(counts)
    keys = set(empirical) | set(reference)
    return 0.5 * math.fsum(abs(empirical.get(k, 0.0) - reference.get(k, 0.0)) for k in keys)


def hellinger_fidelity(counts: Mapping[str, int], reference: Mapping[str, float]) -> float:
    _check_widths(counts, reference)
    empirical = _empirical(counts)
    overlap = math.fsum(math.sqrt(p * reference.get(k, 0.0)) for k, p in empirical.items())
    return min(overlap * overlap, 1.0)


REVERSIBLE_CRITERION: Final = (
    "P(exacta): fracción de disparos con la cadena correcta completa (resultado bien calculado, "
    "operandos intactos y ancillas a 0), con intervalo de Wilson al 99 %, frente a u = 1/2^bits "
    "(medida uniforme) y frente a cada hipótesis nula que no coincide con la correcta: "
    "«identidad» (las entradas tal cual) y «relajación» (todo ceros), cada una con su intervalo "
    "al 99 %. pass si el límite inferior de P(exacta) supera u y el límite superior de cada nula; "
    "fail si el límite superior no llega a u o queda por debajo del inferior de alguna nula; "
    "inconclusive en otro caso. Las marginales P(resultado), P(operandos) y P(ancillas a 0) "
    "separan el error aritmético de la suciedad de las ancillas. Solo poblaciones en la base Z: "
    "no prueba la coherencia."
)
REVERSIBLE_FAMILIES_CRITERION: Final = (
    "Por familia: P(exacta) con los disparos de todos sus circuitos, intervalo de Wilson al 99 %, "
    "azar u, visibilidad V = (P - u)/(P_ideal - u) y las marginales P(resultado) y P(ancillas a "
    "0). El veredicto usa solo los circuitos de las familias declaradas de veredicto: pass si "
    "todos pasan el criterio por circuito, fail si alguno falla e inconclusive en otro caso."
)


def wilson_interval(successes: int, trials: int, z: float = Z_95) -> tuple[float, float]:
    """Intervalo de Wilson para una proporción binomial."""
    if trials <= 0 or not 0 <= successes <= trials:
        raise ValueError("wilson_interval necesita 0 <= successes <= trials y trials > 0")
    p = successes / trials
    denom = 1 + z * z / trials
    centre = (p + z * z / (2 * trials)) / denom
    half = z * math.sqrt(p * (1 - p) / trials + z * z / (4 * trials * trials)) / denom
    low = 0.0 if successes == 0 else max(0.0, centre - half)
    high = 1.0 if successes == trials else min(1.0, centre + half)
    return low, high


@dataclass(frozen=True, slots=True)
class HardwareValidation:
    """Resultado de validar cuentas de hardware. Se serializa en ``hardware_run.validation``."""

    criterion: str
    metrics: Mapping[str, float]
    verdict: Verdict

    def __post_init__(self) -> None:
        object.__setattr__(self, "metrics", MappingProxyType(dict(self.metrics)))

    def to_dict(self) -> dict[str, JSONValue]:
        return {
            "criterion": self.criterion,
            "metrics": {k: float(v) for k, v in sorted(self.metrics.items())},
            "verdict": {
                "status": self.verdict.status,
                "detail": self.verdict.detail,
                "max_error": self.verdict.max_error,
            },
        }


def validate_ghz(counts: Mapping[str, int], reference: Mapping[str, float]) -> HardwareValidation:
    """Valida cuentas de un GHZ de n qubits (n = ancho de las claves) frente a su referencia."""
    _check_widths(counts, reference)
    n = len(next(iter(reference)))
    ideal = {"0" * n, "1" * n}
    if {k for k, v in reference.items() if v > 0} != ideal:
        raise ValueError("la referencia no es la de un GHZ: se esperaba soporte {0…0, 1…1}")
    shots = sum(counts.values())
    hits = sum(v for k, v in counts.items() if k in ideal)
    low, high = wilson_interval(hits, shots)
    tvd = total_variation(counts, reference)
    metrics = {
        "shots": float(shots),
        "p_ideal": hits / shots,
        "p_ideal_ci95_low": low,
        "p_ideal_ci95_high": high,
        "uniform_baseline": 2 / 2**n,
        "tvd": tvd,
        "hellinger_fidelity": hellinger_fidelity(counts, reference),
    }
    summary = f"P(ideal) = {hits / shots:.3f}, IC95 [{low:.3f}, {high:.3f}]"
    status: VerdictStatus
    if low > GHZ_THRESHOLD:
        status, detail = "pass", f"{summary} > 0.5"
    elif high <= GHZ_THRESHOLD:
        status, detail = "fail", f"{summary} ≤ 0.5"
    else:
        status, detail = "inconclusive", f"{summary} contiene 0.5"
    return HardwareValidation(GHZ_CRITERION, metrics, Verdict(status, detail, tvd))


def validate_parity(
    counts: Mapping[str, int], reference: Mapping[str, float]
) -> HardwareValidation:
    """Valida un circuito de fase de ``ghz_parity.v1``: el signo de la paridad medida frente al de
    la ideal (la de la referencia). Una fase ideal con paridad 0 no admite ``pass`` ni ``fail``."""
    _check_widths(counts, reference)
    shots = sum(counts.values())
    if shots <= 0:
        raise ValueError("cuentas vacías: no hay disparos que validar")
    measured = parity(counts)
    ideal = parity(reference)
    half = Z_95 * math.sqrt(max(1.0 - measured * measured, 0.0) / shots)
    low, high = max(-1.0, measured - half), min(1.0, measured + half)
    metrics = {
        "shots": float(shots),
        "parity": measured,
        "parity_ci95_low": low,
        "parity_ci95_high": high,
        "parity_ideal": ideal,
        "tvd": total_variation(counts, reference),
        "hellinger_fidelity": hellinger_fidelity(counts, reference),
    }
    summary = f"paridad = {measured:.3f}, IC95 [{low:.3f}, {high:.3f}], ideal {ideal:.3f}"
    status: VerdictStatus
    if (low > 0 and ideal > 0) or (high < 0 and ideal < 0):
        status, detail = "pass", f"{summary}: mismo signo"
    elif (low > 0 and ideal < 0) or (high < 0 and ideal > 0):
        status, detail = "fail", f"{summary}: signo contrario"
    else:
        status, detail = "inconclusive", f"{summary}: el intervalo contiene 0"
    return HardwareValidation(
        PARITY_CRITERION, metrics, Verdict(status, detail, abs(measured - ideal))
    )


type ParityGroup = tuple[Mapping[str, int], Sequence[Mapping[str, int]]]
"""Cuentas de un tamaño: las del GHZ medido tal cual y las de sus circuitos de fase."""


def validate_ghz_fidelity(groups: Sequence[ParityGroup]) -> HardwareValidation:
    """Veredicto de ``ghz_parity.v1``: ``F`` con su intervalo para cada tamaño, en orden.

    Raises:
        ValueError: no hay ningún tamaño o sus cuentas no encajan (ver
            :func:`umbral.research.ghz_parity.fidelity_from_counts`).
    """
    if not groups:
        raise ValueError("ghz_parity necesita al menos un tamaño")
    metrics: dict[str, float] = {}
    statuses: list[VerdictStatus] = []
    parts: list[str] = []
    for population, phases in groups:
        estimate = fidelity_from_counts(population, phases)
        low, high = estimate.interval(Z_95)
        key = f"n{estimate.n}_"
        if key + "fidelity" in metrics:
            raise ValueError(f"tamaño n = {estimate.n} repetido")
        metrics.update(
            {
                key + "fidelity": estimate.value,
                key + "fidelity_ci95_low": low,
                key + "fidelity_ci95_high": high,
                key + "populations": estimate.populations,
                key + "coherence": estimate.coherence.value,
                key + "coherence_sigma": estimate.coherence.sigma,
                key + "phase": estimate.coherence.phase,
            }
        )
        if low > GHZ_THRESHOLD:
            statuses.append("pass")
        elif high <= GHZ_THRESHOLD:
            statuses.append("fail")
        else:
            statuses.append("inconclusive")
        parts.append(f"n = {estimate.n}: F = {estimate.value:.3f}, IC95 [{low:.3f}, {high:.3f}]")
    status: VerdictStatus = (
        "fail" if "fail" in statuses else "inconclusive" if "inconclusive" in statuses else "pass"
    )
    # F estimada puede pasar de 1 por el ruido estadístico: el error no baja de 0.
    lowest = min(metrics[k] for k in metrics if k.endswith("_fidelity"))
    return HardwareValidation(
        GHZ_FIDELITY_CRITERION, metrics, Verdict(status, "; ".join(parts), max(0.0, 1.0 - lowest))
    )


def ghz_fidelity_metrics(
    groups: Sequence[tuple[Mapping[str, float], Sequence[Mapping[str, float]]]],
) -> dict[str, float]:
    """``P``, ``C``, fase y ``F`` por tamaño desde cuasiprobabilidades mitigadas, sin intervalo:
    no hay modelo binomial válido para ellas."""
    metrics: dict[str, float] = {}
    for population, phases in groups:
        estimate = fidelity(population, phases)
        key = f"n{estimate.n}_"
        metrics.update(
            {
                key + "fidelity": estimate.value,
                key + "populations": estimate.populations,
                key + "coherence": estimate.coherence.value,
                key + "phase": estimate.coherence.phase,
            }
        )
    return metrics


def _phase_hits(
    counts: Mapping[str, int], reference: Mapping[str, float], phase: Fraction
) -> tuple[int, int, float, int]:
    """Disparos, aciertos, probabilidad ideal de acertar y número de estimaciones correctas."""
    _check_widths(counts, reference)
    shots = sum(counts.values())
    if shots <= 0:
        raise ValueError("cuentas vacías: no hay disparos que validar")
    correct = correct_outcomes(len(next(iter(reference))), phase)
    hits = sum(v for k, v in counts.items() if k in correct)
    ideal = math.fsum(p for k, p in reference.items() if k in correct)
    return shots, hits, ideal, len(correct)


def validate_phase_estimate(
    counts: Mapping[str, int], reference: Mapping[str, float], *, phase: Fraction
) -> HardwareValidation:
    """Valida un circuito de ``qft_qpe.v1`` que estima la fase ``phase`` con t bits (t = ancho
    de las claves): fracción de disparos con una estimación correcta frente a 0.5."""
    shots, hits, ideal, size = _phase_hits(counts, reference, phase)
    t = len(next(iter(reference)))
    low, high = wilson_interval(hits, shots)
    tvd = total_variation(counts, reference)
    mode = min(counts, key=lambda k: (-counts[k], k))
    metrics = {
        "shots": float(shots),
        "p_correct": hits / shots,
        "p_correct_ci95_low": low,
        "p_correct_ci95_high": high,
        "p_correct_ideal": ideal,
        "retention": hits / shots / ideal,
        "uniform_baseline": size / 2**t,
        "mode": float(int(mode, 2)),
        "tvd": tvd,
        "hellinger_fidelity": hellinger_fidelity(counts, reference),
    }
    summary = (
        f"P(estimación correcta) = {hits / shots:.3f}, IC95 [{low:.3f}, {high:.3f}], "
        f"ideal {ideal:.3f}"
    )
    status = _status(low, high)
    detail = {"pass": f"{summary} > 0.5", "fail": f"{summary} ≤ 0.5"}.get(
        status, f"{summary} contiene 0.5"
    )
    return HardwareValidation(PHASE_CRITERION, metrics, Verdict(status, detail, tvd))


type PhaseCase = tuple[Mapping[str, int], Mapping[str, float], Fraction]
"""Cuentas, referencia y fase de un circuito de ``qft_qpe.v1``."""


def validate_phase_families(
    families: Sequence[tuple[str, Sequence[PhaseCase]]],
) -> HardwareValidation:
    """Veredicto de ``qft_qpe.v1``: P(estimación correcta) y retención por familia, en orden, y
    veredicto combinado de todos los circuitos.

    Raises:
        ValueError: no hay familias, alguna está vacía o repetida, o sus cuentas no encajan.
    """
    if not families:
        raise ValueError("qft_qpe necesita al menos una familia de circuitos")
    metrics: dict[str, float] = {}
    statuses: list[VerdictStatus] = []
    parts: list[str] = []
    worst = 0.0
    for label, cases in families:
        if not cases:
            raise ValueError(f"familia {label} sin circuitos")
        if label + "_p_correct" in metrics:
            raise ValueError(f"familia {label} repetida")
        shots = hits = 0
        ideal = 0.0
        for counts, reference, phase in cases:
            validation = validate_phase_estimate(counts, reference, phase=phase)
            statuses.append(validation.verdict.status)
            worst = max(worst, validation.verdict.max_error or 0.0)
            case_shots, case_hits, case_ideal, _ = _phase_hits(counts, reference, phase)
            shots += case_shots
            hits += case_hits
            ideal += case_ideal * case_shots
        low, high = wilson_interval(hits, shots)
        ideal /= shots
        metrics.update(
            {
                label + "_p_correct": hits / shots,
                label + "_p_correct_ci95_low": low,
                label + "_p_correct_ci95_high": high,
                label + "_p_correct_ideal": ideal,
                label + "_retention": hits / shots / ideal,
                label + "_circuits": float(len(cases)),
            }
        )
        parts.append(f"{label}: P = {hits / shots:.3f} (ideal {ideal:.3f})")
    status: VerdictStatus = (
        "fail" if "fail" in statuses else "inconclusive" if "inconclusive" in statuses else "pass"
    )
    return HardwareValidation(
        PHASE_FAMILIES_CRITERION, metrics, Verdict(status, "; ".join(parts), worst)
    )


def _signal_hits(
    counts: Mapping[str, int], reference: Mapping[str, float], successes: Collection[str]
) -> tuple[int, int, float, float]:
    """Disparos, aciertos, probabilidad ideal de acertar y la de una medida uniforme."""
    _check_widths(counts, reference)
    width = len(next(iter(reference)))
    if any(len(outcome) != width for outcome in successes):
        raise ValueError("resultados aceptados con un ancho distinto del de las cuentas")
    shots = sum(counts.values())
    if shots <= 0:
        raise ValueError("cuentas vacías: no hay disparos que validar")
    accepted = frozenset(successes)
    hits = sum(v for k, v in counts.items() if k in accepted)
    ideal = math.fsum(p for k, p in reference.items() if k in accepted)
    uniform = len(accepted) / 2**width
    if ideal <= uniform:
        raise ValueError(
            f"P_ideal = {ideal:.4f} no supera el azar u = {uniform:.4f}: no hay señal que medir"
        )
    return shots, hits, ideal, uniform


def _visibility(p: float, ideal: float, uniform: float) -> float:
    return (p - uniform) / (ideal - uniform)


def validate_signal(
    counts: Mapping[str, int], reference: Mapping[str, float], *, successes: Collection[str]
) -> HardwareValidation:
    """Valida un circuito frente al azar: ``successes`` son las cadenas que la verificación
    clásica acepta (para ``ecdlp_toy.v1``, las que dan un k̂ con k̂·P = Q).

    Raises:
        ValueError: anchos incoherentes, cuentas vacías o un ideal que no supera el azar.
    """
    shots, hits, ideal, uniform = _signal_hits(counts, reference, successes)
    p = hits / shots
    low, high = wilson_interval(hits, shots)
    tvd = total_variation(counts, reference)
    metrics = {
        "shots": float(shots),
        "p_success": p,
        "p_success_ci95_low": low,
        "p_success_ci95_high": high,
        "p_success_ideal": ideal,
        "uniform_baseline": uniform,
        "visibility": _visibility(p, ideal, uniform),
        "visibility_ci95_low": _visibility(low, ideal, uniform),
        "visibility_ci95_high": _visibility(high, ideal, uniform),
        "tvd": tvd,
        "hellinger_fidelity": hellinger_fidelity(counts, reference),
    }
    summary = (
        f"P(éxito) = {p:.3f}, IC95 [{low:.3f}, {high:.3f}], azar {uniform:.3f}, ideal {ideal:.3f}"
    )
    status = _status(low, high, uniform)
    detail = {"pass": f"{summary}: señal sobre el azar", "fail": f"{summary}: bajo el azar"}.get(
        status, f"{summary}: indistinguible del azar"
    )
    return HardwareValidation(SIGNAL_CRITERION, metrics, Verdict(status, detail, tvd))


type SignalCase = tuple[Mapping[str, int], Mapping[str, float], Collection[str]]
"""Cuentas, referencia y resultados aceptados de un circuito."""


def validate_signal_families(
    families: Sequence[tuple[str, Sequence[SignalCase]]], *, verdict: Collection[str]
) -> HardwareValidation:
    """Señal frente al azar por familia, en orden, y veredicto con los circuitos de las
    familias ``verdict``; las demás solo dan métricas (``<familia>_in_verdict`` = 0).

    Raises:
        ValueError: no hay familias, alguna está vacía o repetida, ``verdict`` nombra una que no
            existe o ninguna, o sus cuentas no encajan.
    """
    labels = [label for label, _ in families]
    if not families:
        raise ValueError("el experimento necesita al menos una familia de circuitos")
    if len(set(labels)) != len(labels):
        raise ValueError(f"familias repetidas: {labels}")
    chosen = frozenset(verdict)
    if not chosen or not chosen <= set(labels):
        raise ValueError(f"familias de veredicto {sorted(chosen)} fuera de {labels}")
    metrics: dict[str, float] = {}
    statuses: list[VerdictStatus] = []
    parts: list[str] = []
    worst = 0.0
    for label, cases in families:
        if not cases:
            raise ValueError(f"familia {label} sin circuitos")
        shots = hits = 0
        ideal = uniform = 0.0
        for counts, reference, successes in cases:
            if label in chosen:
                validation = validate_signal(counts, reference, successes=successes)
                statuses.append(validation.verdict.status)
                worst = max(worst, validation.verdict.max_error or 0.0)
            case_shots, case_hits, case_ideal, case_uniform = _signal_hits(
                counts, reference, successes
            )
            shots += case_shots
            hits += case_hits
            ideal += case_ideal * case_shots
            uniform += case_uniform * case_shots
        ideal /= shots
        uniform /= shots
        p = hits / shots
        low, high = wilson_interval(hits, shots)
        metrics.update(
            {
                label + "_p_success": p,
                label + "_p_success_ci95_low": low,
                label + "_p_success_ci95_high": high,
                label + "_p_success_ideal": ideal,
                label + "_uniform_baseline": uniform,
                label + "_visibility": _visibility(p, ideal, uniform),
                label + "_visibility_ci95_low": _visibility(low, ideal, uniform),
                label + "_visibility_ci95_high": _visibility(high, ideal, uniform),
                label + "_circuits": float(len(cases)),
                label + "_in_verdict": float(label in chosen),
            }
        )
        mark = "" if label in chosen else ", sin veredicto"
        parts.append(
            f"{label}: P = {p:.3f} (azar {uniform:.3f}, ideal {ideal:.3f}, "
            f"V = {_visibility(p, ideal, uniform):.2f}{mark})"
        )
    status: VerdictStatus = (
        "fail" if "fail" in statuses else "inconclusive" if "inconclusive" in statuses else "pass"
    )
    return HardwareValidation(
        SIGNAL_FAMILIES_CRITERION, metrics, Verdict(status, "; ".join(parts), worst)
    )


@dataclass(frozen=True, slots=True)
class ReversibleTarget:
    """Lo que se espera de un circuito determinista de aritmética reversible: la cadena correcta,
    las hipótesis nulas que discriminan (nombre → cadena, distintas de la correcta) y las
    posiciones del resultado y de las ancillas; las demás son operandos que deben quedar
    intactos."""

    expected: str
    nulls: Mapping[str, str]
    result: tuple[int, ...]
    ancillas: tuple[int, ...]

    def __post_init__(self) -> None:
        object.__setattr__(self, "nulls", MappingProxyType(dict(self.nulls)))
        width = len(self.expected)
        if width < 1 or set(self.expected) - {"0", "1"}:
            raise ValueError(f"cadena correcta no válida: {self.expected!r}")
        for name, outcome in self.nulls.items():
            if len(outcome) != width or set(outcome) - {"0", "1"}:
                raise ValueError(f"nula {name} con un ancho o caracteres no válidos")
            if outcome == self.expected:
                raise ValueError(f"la nula {name} coincide con la salida correcta: no discrimina")
        positions = (*self.result, *self.ancillas)
        if not self.result or len(set(positions)) != len(positions):
            raise ValueError("posiciones de resultado vacías o repetidas")
        if any(not 0 <= i < width for i in positions):
            raise ValueError(f"posiciones fuera de [0, {width})")

    def operands(self) -> tuple[int, ...]:
        """Posiciones que no son ni resultado ni ancillas."""
        used = {*self.result, *self.ancillas}
        return tuple(i for i in range(len(self.expected)) if i not in used)


def _marginal(counts: Mapping[str, int], expected: str, positions: Sequence[int]) -> float:
    """Fracción de disparos que coinciden con ``expected`` en ``positions`` (1 si no hay)."""
    shots = sum(counts.values())
    hits = sum(v for k, v in counts.items() if all(k[i] == expected[i] for i in positions))
    return hits / shots


def _reversible_hits(
    counts: Mapping[str, int], reference: Mapping[str, float], target: ReversibleTarget
) -> tuple[int, int, float, float]:
    """Disparos, aciertos exactos, probabilidad ideal de la cadena correcta y la del azar."""
    _check_widths(counts, reference)
    width = len(next(iter(reference)))
    if len(target.expected) != width:
        raise ValueError(f"cadena correcta de {len(target.expected)} bits para cuentas de {width}")
    shots = sum(counts.values())
    if shots <= 0:
        raise ValueError("cuentas vacías: no hay disparos que validar")
    ideal = reference.get(target.expected, 0.0)
    uniform = 1 / 2**width
    if ideal <= uniform:
        raise ValueError(f"P_ideal = {ideal:.4f} no supera el azar u = {uniform:.4g}")
    return shots, counts.get(target.expected, 0), ideal, uniform


def validate_reversible(
    counts: Mapping[str, int], reference: Mapping[str, float], *, target: ReversibleTarget
) -> HardwareValidation:
    """Valida un circuito determinista de aritmética reversible (#135) con
    :data:`REVERSIBLE_CRITERION`.

    Raises:
        ValueError: anchos incoherentes, cuentas vacías o un ideal que no supera el azar.
    """
    shots, hits, ideal, uniform = _reversible_hits(counts, reference, target)
    p = hits / shots
    low, high = wilson_interval(hits, shots, Z_99)
    tvd = total_variation(counts, reference)
    metrics: dict[str, float] = {
        "shots": float(shots),
        "p_exact": p,
        "p_exact_ci99_low": low,
        "p_exact_ci99_high": high,
        "p_exact_ideal": ideal,
        "uniform_baseline": uniform,
        "visibility": _visibility(p, ideal, uniform),
        "p_result": _marginal(counts, target.expected, target.result),
        "p_operands": _marginal(counts, target.expected, target.operands()),
        "p_ancillas_clean": _marginal(counts, target.expected, target.ancillas),
        "nulls": float(len(target.nulls)),
        "tvd": tvd,
        "hellinger_fidelity": hellinger_fidelity(counts, reference),
    }
    null_low = null_high = 0.0
    names: list[str] = []
    for name, outcome in sorted(target.nulls.items()):
        n_low, n_high = wilson_interval(counts.get(outcome, 0), shots, Z_99)
        metrics |= {
            f"p_null_{name}": counts.get(outcome, 0) / shots,
            f"p_null_{name}_ci99_low": n_low,
            f"p_null_{name}_ci99_high": n_high,
        }
        null_low, null_high = max(null_low, n_low), max(null_high, n_high)
        names.append(name)
    status: VerdictStatus
    if low > uniform and low > null_high:
        status = "pass"
    elif high <= uniform or high < null_low:
        status = "fail"
    else:
        status = "inconclusive"
    against = f"azar {uniform:.4f}" + (f", nulas {', '.join(names)}" if names else "")
    summary = f"P(exacta) = {p:.3f}, IC99 [{low:.3f}, {high:.3f}] frente a {against}"
    detail = {
        "pass": f"{summary}: por encima de todas",
        "fail": f"{summary}: no supera el azar o una nula la supera",
    }.get(status, f"{summary}: no se distingue de alguna")
    return HardwareValidation(REVERSIBLE_CRITERION, metrics, Verdict(status, detail, tvd))


type ReversibleCase = tuple[Mapping[str, int], Mapping[str, float], ReversibleTarget]
"""Cuentas, referencia y objetivo de un circuito de ``reversible_pieces.v1``."""


def validate_reversible_families(
    families: Sequence[tuple[str, Sequence[ReversibleCase]]], *, verdict: Collection[str]
) -> HardwareValidation:
    """Métricas por familia, en orden, y veredicto con los circuitos de las familias ``verdict``
    (:data:`REVERSIBLE_FAMILIES_CRITERION`); las demás solo dan métricas.

    Raises:
        ValueError: no hay familias, alguna está vacía o repetida, ``verdict`` nombra una que no
            existe o ninguna, o sus cuentas no encajan.
    """
    labels = [label for label, _ in families]
    if not families:
        raise ValueError("el experimento necesita al menos una familia de circuitos")
    if len(set(labels)) != len(labels):
        raise ValueError(f"familias repetidas: {labels}")
    chosen = frozenset(verdict)
    if not chosen or not chosen <= set(labels):
        raise ValueError(f"familias de veredicto {sorted(chosen)} fuera de {labels}")
    metrics: dict[str, float] = {}
    statuses: list[VerdictStatus] = []
    parts: list[str] = []
    worst = 0.0
    for label, cases in families:
        if not cases:
            raise ValueError(f"familia {label} sin circuitos")
        shots = hits = 0
        ideal = uniform = result = clean = 0.0
        for counts, reference, target in cases:
            if label in chosen:
                validation = validate_reversible(counts, reference, target=target)
                statuses.append(validation.verdict.status)
                worst = max(worst, validation.verdict.max_error or 0.0)
            case_shots, case_hits, case_ideal, case_uniform = _reversible_hits(
                counts, reference, target
            )
            shots += case_shots
            hits += case_hits
            ideal += case_ideal * case_shots
            uniform += case_uniform * case_shots
            result += _marginal(counts, target.expected, target.result) * case_shots
            clean += _marginal(counts, target.expected, target.ancillas) * case_shots
        ideal, uniform, result, clean = (v / shots for v in (ideal, uniform, result, clean))
        p = hits / shots
        low, high = wilson_interval(hits, shots, Z_99)
        visibility = _visibility(p, ideal, uniform)
        metrics.update(
            {
                label + "_p_exact": p,
                label + "_p_exact_ci99_low": low,
                label + "_p_exact_ci99_high": high,
                label + "_p_exact_ideal": ideal,
                label + "_uniform_baseline": uniform,
                label + "_visibility": visibility,
                label + "_p_result": result,
                label + "_p_ancillas_clean": clean,
                label + "_circuits": float(len(cases)),
                label + "_in_verdict": float(label in chosen),
            }
        )
        mark = "" if label in chosen else ", sin veredicto"
        parts.append(
            f"{label}: P(exacta) = {p:.3f} (V = {visibility:.2f}, resultado {result:.3f}, "
            f"ancillas {clean:.3f}{mark})"
        )
    status: VerdictStatus = (
        "fail" if "fail" in statuses else "inconclusive" if "inconclusive" in statuses else "pass"
    )
    return HardwareValidation(
        REVERSIBLE_FAMILIES_CRITERION, metrics, Verdict(status, "; ".join(parts), worst)
    )
