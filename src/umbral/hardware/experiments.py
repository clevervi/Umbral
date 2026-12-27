"""Lista cerrada de experimentos que pueden ejecutarse en una QPU física (#87, UMBRAL-0012).

Es la única fuente de los valores que acepta ``qpu.yml``: el workflow ofrece estas claves como
opciones y la CLI rechaza cualquier otra. Ningún input puede aportar un circuito arbitrario.
Añadir una entrada exige un PR revisado con su criterio de validación.

Cada experimento es un **lote** de uno o más circuitos que viajan en un solo job, un PUB por
circuito (#96): comparten backend, layout inicial, opciones y coste fijo por job. Cada circuito
tiene su referencia ideal y su criterio de validación; un ``analyzer`` opcional combina las
cuentas de todo el lote en un veredicto de experimento.

Cada experimento declara su tope de qubits (#102). :data:`EXPERIMENTS` solo admite topes de
etapas aprobadas (:data:`umbral.hardware.limits.QUBIT_STAGES`); :data:`CANDIDATES` son
experimentos que aún no se pueden enviar, porque su etapa no está aprobada o porque se marcan
como ``candidate`` aunque lo esté: solo se pueden predecir con ruido (``umbral qpu predict``)
hasta que un PR los pase a :data:`EXPERIMENTS` con su predicción publicada, como ``ghz_parity``
(#104) con la del run 48702537154, ``qft_qpe`` (#89) con la del run 48723892632 y
``ecdlp_toy`` (#91) con la del run 48778395580, ``reversible_pieces`` (#135) con la del run
48915674143, ``error_sources_idle`` (#140/#214) con la del run 52104459901 y
``error_sources_gates`` (#140/#214) con la del run 52106281853, ``error_sources_followup``
(P7c de #140/#214) con la del run 52153058669, ``error_sources_rb`` (P7d de #140/#214:
1Q Clifford RB) con la del run 52161910304 y ``error_sources_ramsey`` (P7e de #140/#214:
Ramsey y eco para T2*) con la del run 52179075985. Hoy no hay candidatos.

Con mitigación de lectura (#101), un ``mitigated_analyzer`` opcional calcula las métricas del
experimento con las cuasiprobabilidades mitigadas de todo el lote, sin veredicto: el veredicto
usa siempre las cuentas en bruto. Un experimento puede rechazarla (``readout_mitigation=False``):
``qft_qpe`` (#89), ``ecdlp_toy`` (#91) y ``reversible_pieces`` (#135) miden la degradación sin
mitigar, como piden sus issues.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from fractions import Fraction
from functools import partial
from types import MappingProxyType
from typing import Final

from umbral.core.contracts import EngineOptions, JSONValue
from umbral.core.hardware import ExecutionLimits, JobOptions, PlanNotAllowedError
from umbral.engines.ir import Circuit
from umbral.engines.reference import REFERENCE_VERSION, ReferenceEngine
from umbral.hardware.limits import (
    ALLOWED_SHOTS,
    EXTENDED_SHOTS,
    MAX_CIRCUITS,
    MAX_QUBITS,
    PREDICT_MAX_QUBITS,
    QUBIT_STAGES,
    execution_limits,
)
from umbral.hardware.validation import (
    HardwareValidation,
    PhaseCase,
    ReversibleCase,
    ReversibleTarget,
    SignalCase,
    ghz_fidelity_metrics,
    validate_ghz,
    validate_ghz_fidelity,
    validate_parity,
    validate_phase_estimate,
    validate_phase_families,
    validate_reversible,
    validate_reversible_families,
    validate_signal,
    validate_signal_families,
)
from umbral.research.ecdlp_toy import EXPERIMENT_ID as ECDLP_ID
from umbral.research.ecdlp_toy import (
    EcdlpInstance,
    EllipticCurve,
    ecdlp_circuit,
    successful_outcomes,
)
from umbral.research.entanglement import EXPERIMENT_ID as GHZ_ID
from umbral.research.entanglement import ghz_circuit
from umbral.research.error_sources import (
    FOLLOWUP_EXPERIMENT_ID,
    GATES_EXPERIMENT_ID,
    IDLE_EXPERIMENT_ID,
    RAMSEY_EXPERIMENT_ID,
    RB_EXPERIMENT_ID,
    ErrorSourceCircuit,
    coherence_circuits,
    coherence_params,
    followup_circuits,
    followup_params,
    gate_circuits,
    gate_params,
    idle_circuits,
    idle_params,
    rb_circuits,
    rb_params,
)
from umbral.research.ghz_parity import EXPERIMENT_ID as GHZ_PARITY_ID
from umbral.research.ghz_parity import parity_circuit, phase_count
from umbral.research.phase_estimation import EXPERIMENT_ID as QFT_QPE_ID
from umbral.research.phase_estimation import format_phase, qft_circuit, qpe_circuit
from umbral.research.reversible_arithmetic import OperationName
from umbral.research.reversible_pieces import EXPERIMENT_ID as PIECES_ID
from umbral.research.reversible_pieces import (
    FoldedOperation,
    fold_operation,
    piece_circuit,
    piece_outcomes,
)

__all__ = [
    "CANDIDATES",
    "EXPERIMENTS",
    "PREDICTABLE",
    "REFERENCE_ENGINE",
    "REFERENCE_ENGINE_VERSION",
    "Analyzer",
    "BatchCircuit",
    "HardwareExperiment",
    "MitigatedAnalyzer",
    "Validator",
    "get_experiment",
    "get_predictable",
    "reference_probabilities",
    "submission_limits",
]

REFERENCE_ENGINE: Final = "reference"
_NEGLIGIBLE = 1e-12


type Validator = Callable[[Mapping[str, int], Mapping[str, float]], HardwareValidation]
"""Valida las cuentas de un circuito frente a su referencia ideal."""

type Analyzer = Callable[
    [Sequence[Mapping[str, int]], Sequence[Mapping[str, float]]], HardwareValidation
]
"""Combina las cuentas y referencias de todos los circuitos de un lote (en orden de envío)."""

type MitigatedAnalyzer = Callable[
    [Sequence[Mapping[str, float]], Sequence[Mapping[str, float]]], Mapping[str, float]
]
"""Métricas del experimento con las cuasiprobabilidades mitigadas de todo el lote (en orden de
envío) y sus referencias. Sin veredicto ni intervalo: no hay modelo binomial válido para ellas."""


@dataclass(frozen=True, slots=True)
class BatchCircuit:
    """Un circuito del lote (un PUB del job) con su criterio de validación.

    ``max_shots`` es el máximo de shots que admite el circuito: 4096 por defecto, y 8192 o
    16 384 solo si se marca aquí, en un PR revisado (#97).
    """

    build: Callable[[], Circuit]
    validator: Validator
    max_shots: int = ALLOWED_SHOTS[-1]

    def __post_init__(self) -> None:
        if self.max_shots not in (ALLOWED_SHOTS[-1], *EXTENDED_SHOTS):
            raise ValueError(f"max_shots={self.max_shots} no admitido")


@dataclass(frozen=True, slots=True)
class HardwareExperiment:
    """Experimento permitido en QPU: lote fijo de circuitos, referencias ideales y criterios
    de validación. El orden de ``batch`` es el orden de los PUB en el job y en el registro.

    ``max_qubits`` es el tope de qubits del experimento (#102): ningún circuito del lote puede
    superarlo, y solo se envía a la QPU si es una etapa aprobada. ``candidate`` impide enviarlo
    aunque lo sea, hasta que un PR publique su predicción y lo apruebe (#104).
    ``readout_mitigation`` en falso rechaza la mitigación de lectura al enviarlo (#89).
    """

    key: str
    experiment_id: str
    params: Mapping[str, JSONValue]
    description: str
    batch: tuple[BatchCircuit, ...]
    analyzer: Analyzer | None = None
    max_qubits: int = MAX_QUBITS
    mitigated_analyzer: MitigatedAnalyzer | None = None
    candidate: bool = False
    readout_mitigation: bool = True
    job_options: JobOptions = field(default_factory=JobOptions)
    layout_reference: int | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "params", MappingProxyType(dict(self.params)))
        object.__setattr__(self, "batch", tuple(self.batch))
        if not 1 <= len(self.batch) <= MAX_CIRCUITS:
            raise ValueError(f"{self.key}: el lote necesita entre 1 y {MAX_CIRCUITS} circuitos")
        if not 1 <= self.max_qubits <= PREDICT_MAX_QUBITS:
            raise ValueError(
                f"{self.key}: max_qubits={self.max_qubits} fuera de [1, {PREDICT_MAX_QUBITS}]"
            )
        if self.layout_reference is not None and not 0 <= self.layout_reference < len(self.batch):
            raise ValueError(
                f"{self.key}: layout_reference={self.layout_reference} fuera del lote de "
                f"{len(self.batch)} circuitos"
            )

    @property
    def max_shots(self) -> int:
        """Shots por circuito que admite el lote: el mínimo de sus circuitos (un job usa los
        mismos shots en todos sus PUB)."""
        return min(item.max_shots for item in self.batch)

    @property
    def approved(self) -> bool:
        """Si se puede enviar: su tope de qubits es una etapa aprobada y no es candidato."""
        return self.max_qubits in QUBIT_STAGES and not self.candidate

    def circuits(self) -> tuple[Circuit, ...]:
        """Circuitos del lote, en orden. Nombres únicos y como mucho ``max_qubits`` qubits.

        Raises:
            ValueError: un circuito supera el tope del experimento o hay nombres repetidos.
        """
        circuits = tuple(item.build() for item in self.batch)
        for circuit in circuits:
            if circuit.num_qubits > self.max_qubits:
                raise ValueError(
                    f"{self.key}: {circuit.num_qubits} qubits superan su tope de {self.max_qubits}"
                )
        names = [circuit.name for circuit in circuits]
        if len(set(names)) != len(names):
            raise ValueError(f"{self.key}: nombres de circuito repetidos en el lote: {names}")
        return circuits

    def references(self) -> tuple[dict[str, float], ...]:
        return tuple(reference_probabilities(circuit) for circuit in self.circuits())

    def validate(self, counts: Sequence[Mapping[str, int]]) -> tuple[HardwareValidation, ...]:
        """Valida las cuentas de cada circuito (en orden de envío) frente a su referencia.

        Raises:
            ValueError: no hay exactamente un juego de cuentas por circuito.
        """
        if len(counts) != len(self.batch):
            raise ValueError(
                f"{self.key}: {len(counts)} juegos de cuentas para {len(self.batch)} circuitos"
            )
        references = self.references()
        return tuple(
            item.validator(pub, reference)
            for item, pub, reference in zip(self.batch, counts, references, strict=True)
        )

    def analyze(self, counts: Sequence[Mapping[str, int]]) -> HardwareValidation | None:
        """Veredicto del experimento completo, o ``None`` si el lote no define ``analyzer``."""
        if self.analyzer is None:
            return None
        if len(counts) != len(self.batch):
            raise ValueError(
                f"{self.key}: {len(counts)} juegos de cuentas para {len(self.batch)} circuitos"
            )
        return self.analyzer(counts, self.references())

    def analyze_mitigated(self, quasi: Sequence[Mapping[str, float]]) -> Mapping[str, float] | None:
        """Métricas del experimento con cuasiprobabilidades mitigadas, o ``None`` si el lote no
        define ``mitigated_analyzer``."""
        if self.mitigated_analyzer is None:
            return None
        if len(quasi) != len(self.batch):
            raise ValueError(
                f"{self.key}: {len(quasi)} distribuciones para {len(self.batch)} circuitos"
            )
        return self.mitigated_analyzer(quasi, self.references())


def submission_limits(
    experiment: HardwareExperiment, shots: int, *, mitigation: str = "none"
) -> ExecutionLimits:
    """Límites para enviar ``experiment`` a la QPU con ``shots`` por circuito y la mitigación
    de lectura ``mitigation``.

    Raises:
        ValueError: ``shots`` no admitidos.
        PlanNotAllowedError: el experimento es candidato, rechaza la mitigación pedida, su tope
            de qubits no es una etapa aprobada o los shots superan su máximo (código de salida 4).
    """
    if experiment.candidate:
        raise PlanNotAllowedError(
            "umbral",
            f"{experiment.key} es candidato: solo admite 'predict' hasta que un PR publique su "
            "predicción y lo apruebe",
        )
    if mitigation != "none" and not experiment.readout_mitigation:
        raise PlanNotAllowedError(
            "umbral",
            f"{experiment.key} no admite mitigación de lectura ({mitigation}): mide la "
            "degradación con las cuentas en bruto",
        )
    return execution_limits(shots, max_shots=experiment.max_shots, max_qubits=experiment.max_qubits)


def reference_probabilities(circuit: Circuit) -> dict[str, float]:
    """Distribución ideal (clase ``simulated``) con el motor de referencia, exacta y sin
    shots. Se omiten resultados de probabilidad despreciable."""
    output = ReferenceEngine().run(circuit, EngineOptions("statevector", "complex128"), seed=0)
    if output.probabilities is None:  # pragma: no cover - sin shots siempre hay probabilidades
        raise RuntimeError("el motor de referencia no devolvió probabilidades")
    return {k: float(p) for k, p in sorted(output.probabilities.items()) if p > _NEGLIGIBLE}


def _ghz_item(n: int) -> BatchCircuit:
    return BatchCircuit(build=lambda: ghz_circuit(n), validator=validate_ghz)


def _ghz(key: str, n: int, description: str, max_qubits: int = MAX_QUBITS) -> HardwareExperiment:
    return HardwareExperiment(
        key=key,
        experiment_id=GHZ_ID,
        params={"n": n},
        description=description,
        batch=(_ghz_item(n),),
        max_qubits=max_qubits,
    )


def _parity_item(n: int, index: int) -> BatchCircuit:
    return BatchCircuit(build=lambda: parity_circuit(n, index), validator=validate_parity)


def _parity_batch(sizes: Sequence[int]) -> tuple[BatchCircuit, ...]:
    """Por cada tamaño, el GHZ medido tal cual y después sus circuitos de fase."""
    items: list[BatchCircuit] = []
    for n in sizes:
        items.append(_ghz_item(n))
        items += [_parity_item(n, j) for j in range(phase_count(n))]
    return tuple(items)


def _parity_groups[T](sizes: Sequence[int], items: Sequence[T]) -> list[tuple[T, Sequence[T]]]:
    """Parte los resultados del lote de :func:`_parity_batch` en ``(GHZ, fases)`` por tamaño."""
    groups: list[tuple[T, Sequence[T]]] = []
    start = 0
    for n in sizes:
        end = start + 1 + phase_count(n)
        groups.append((items[start], items[start + 1 : end]))
        start = end
    if start != len(items):
        raise ValueError(f"{len(items)} resultados para un lote de {start} circuitos")
    return groups


def _ghz_parity(key: str, sizes: Sequence[int], description: str) -> HardwareExperiment:
    def analyzer(
        counts: Sequence[Mapping[str, int]], _references: Sequence[Mapping[str, float]]
    ) -> HardwareValidation:
        return validate_ghz_fidelity(_parity_groups(sizes, counts))

    def mitigated(
        quasi: Sequence[Mapping[str, float]], _references: Sequence[Mapping[str, float]]
    ) -> Mapping[str, float]:
        return ghz_fidelity_metrics(_parity_groups(sizes, quasi))

    return HardwareExperiment(
        key=key,
        experiment_id=GHZ_PARITY_ID,
        params={"n": list(sizes), "phases": [phase_count(n) for n in sizes]},
        description=description,
        batch=_parity_batch(sizes),
        analyzer=analyzer,
        max_qubits=max(sizes),
        mitigated_analyzer=mitigated,
    )


type PhaseFamily = tuple[str, tuple[tuple[Callable[[], Circuit], Fraction], ...]]
"""Familia de ``qft_qpe``: etiqueta y, por circuito, su constructor y la fase que estima."""


def _phase_families(
    qft_inputs: Mapping[int, Sequence[int]], qpe_phases: Mapping[int, Sequence[Fraction]]
) -> tuple[PhaseFamily, ...]:
    """QFT inversa por número de qubits n (entradas x, fase x/2^n) y QPE por qubits de conteo
    t (fases φ), en ese orden."""
    families: list[PhaseFamily] = [
        (
            f"qft_n{n}",
            tuple((partial(qft_circuit, n, x), Fraction(x, 2**n)) for x in inputs),
        )
        for n, inputs in qft_inputs.items()
    ]
    families += [
        (f"qpe_t{t}", tuple((partial(qpe_circuit, t, phase), phase) for phase in phases))
        for t, phases in qpe_phases.items()
    ]
    return tuple(families)


def _qft_qpe(
    key: str,
    qft_inputs: Mapping[int, Sequence[int]],
    qpe_phases: Mapping[int, Sequence[Fraction]],
    description: str,
) -> HardwareExperiment:
    families = _phase_families(qft_inputs, qpe_phases)
    sizes = [len(cases) for _, cases in families]
    phases = [phase for _, cases in families for _, phase in cases]
    batch = tuple(
        BatchCircuit(build=build, validator=partial(validate_phase_estimate, phase=phase))
        for _, cases in families
        for build, phase in cases
    )

    def analyzer(
        counts: Sequence[Mapping[str, int]], references: Sequence[Mapping[str, float]]
    ) -> HardwareValidation:
        if len(counts) != len(phases):
            raise ValueError(f"{len(counts)} resultados para un lote de {len(phases)} circuitos")
        cases: list[PhaseCase] = list(zip(counts, references, phases, strict=True))
        groups: list[tuple[str, Sequence[PhaseCase]]] = []
        start = 0
        for (label, _), size in zip(families, sizes, strict=True):
            groups.append((label, cases[start : start + size]))
            start += size
        return validate_phase_families(groups)

    return HardwareExperiment(
        key=key,
        experiment_id=QFT_QPE_ID,
        params={
            "qft_qubits": list(qft_inputs),
            "qft_inputs": [list(inputs) for inputs in qft_inputs.values()],
            "qpe_counting_qubits": list(qpe_phases),
            "qpe_phases": [[format_phase(p) for p in values] for values in qpe_phases.values()],
        },
        description=description,
        batch=batch,
        analyzer=analyzer,
        max_qubits=MAX_QUBITS,
        readout_mitigation=False,
    )


@dataclass(frozen=True, slots=True)
class _EcdlpFamily:
    """Familia de ``ecdlp_toy``: una curva, un generador P y t, con Q = k·P para cada k de
    ``logarithms``; ``verdict`` si entra en el veredicto del experimento."""

    label: str
    curve: tuple[int, int, int]
    generator: tuple[int, int]
    exponent_qubits: int
    logarithms: tuple[int, ...]
    verdict: bool

    def instances(self) -> tuple[EcdlpInstance, ...]:
        """Una instancia por k, con etiquetas compactas. El circuito solo recibe P y Q."""
        curve = EllipticCurve(*self.curve)
        found: list[EcdlpInstance] = []
        for k in self.logarithms:
            target = curve.multiply(k, self.generator)
            if target is None:
                raise ValueError(f"{self.label}: k = {k} da el punto del infinito")
            found.append(
                EcdlpInstance(curve, self.generator, target, self.exponent_qubits, "labels")
            )
        return tuple(found)


def _ecdlp_params(families: Sequence[_EcdlpFamily]) -> dict[str, JSONValue]:
    """Parámetros públicos del lote, con la solución de cada instancia verificada por fuerza
    bruta y paso de bebé, paso de gigante (:attr:`EcdlpInstance.logarithm`)."""
    instances: list[JSONValue] = []
    for family in families:
        for instance in family.instances():
            instances.append(
                {
                    **instance.to_params(),
                    "family": family.label,
                    "order": instance.order,
                    "logarithm": instance.logarithm,
                }
            )
    return {
        "encoding": "labels",
        "families": [family.label for family in families],
        "verdict_families": [family.label for family in families if family.verdict],
        "instances": instances,
    }


def _ecdlp(key: str, families: Sequence[_EcdlpFamily], description: str) -> HardwareExperiment:
    instances = [(family.label, family.instances()) for family in families]
    batch = tuple(
        BatchCircuit(
            build=partial(ecdlp_circuit, instance),
            validator=partial(validate_signal, successes=successful_outcomes(instance)),
        )
        for _, group in instances
        for instance in group
    )
    accepted = [successful_outcomes(instance) for _, group in instances for instance in group]
    verdict = [family.label for family in families if family.verdict]

    def analyzer(
        counts: Sequence[Mapping[str, int]], references: Sequence[Mapping[str, float]]
    ) -> HardwareValidation:
        if len(counts) != len(accepted):
            raise ValueError(f"{len(counts)} resultados para un lote de {len(accepted)} circuitos")
        cases: list[SignalCase] = list(zip(counts, references, accepted, strict=True))
        groups: list[tuple[str, Sequence[SignalCase]]] = []
        start = 0
        for label, group in instances:
            groups.append((label, cases[start : start + len(group)]))
            start += len(group)
        return validate_signal_families(groups, verdict=verdict)

    return HardwareExperiment(
        key=key,
        experiment_id=ECDLP_ID,
        params=_ecdlp_params(families),
        description=description,
        batch=batch,
        analyzer=analyzer,
        max_qubits=QUBIT_STAGES[1],
        readout_mitigation=False,
    )


@dataclass(frozen=True, slots=True)
class _PieceFamily:
    """Familia de ``reversible_pieces``: una operación de la aritmética reversible módulo p,
    plegada, con varias entradas de la base; ``verdict`` si entra en el veredicto."""

    label: str
    operation: OperationName
    p: int
    inputs: tuple[Mapping[str, int], ...]
    verdict: bool

    def folded(self) -> FoldedOperation:
        return fold_operation(self.operation, self.p)

    def name(self, inputs: Mapping[str, int]) -> str:
        return self.label + "".join(f"_{key}{value}" for key, value in inputs.items())

    def target(self, folded: FoldedOperation, inputs: Mapping[str, int]) -> ReversibleTarget:
        outcomes = piece_outcomes(folded, inputs)
        return ReversibleTarget(
            outcomes.expected, outcomes.nulls, outcomes.result, outcomes.ancillas
        )


def _pieces_params(families: Sequence[_PieceFamily]) -> dict[str, JSONValue]:
    """Parámetros públicos del lote: por circuito, la operación, las entradas, la cadena
    correcta del oráculo clásico, las nulas y los recuentos literal y plegado."""
    circuits: list[JSONValue] = []
    for family in families:
        folded = family.folded()
        for inputs in family.inputs:
            target = family.target(folded, inputs)
            literal: dict[str, JSONValue] = dict(folded.literal_counts)
            compact: dict[str, JSONValue] = dict(folded.circuit.count_ops())
            entry: dict[str, JSONValue] = {
                "name": family.name(inputs),
                "family": family.label,
                "operation": family.operation,
                "p": family.p,
                "inputs": dict[str, JSONValue](inputs),
                "expected": target.expected,
                "nulls": dict[str, JSONValue](target.nulls),
                "literal_qubits": folded.literal_qubits,
                "literal_counts": literal,
                "folded_qubits": len(folded.qubits),
                "folded_counts": compact,
            }
            circuits.append(entry)
    return {
        "construction": "partial_evaluation",
        "families": [family.label for family in families],
        "verdict_families": [family.label for family in families if family.verdict],
        "circuits": circuits,
    }


def _pieces(key: str, families: Sequence[_PieceFamily], description: str) -> HardwareExperiment:
    folded = [family.folded() for family in families]
    targets = [
        [family.target(op, inputs) for inputs in family.inputs]
        for family, op in zip(families, folded, strict=True)
    ]
    batch = tuple(
        BatchCircuit(
            build=partial(piece_circuit, op, inputs, name=family.name(inputs)),
            validator=partial(validate_reversible, target=target),
        )
        for family, op, group in zip(families, folded, targets, strict=True)
        for inputs, target in zip(family.inputs, group, strict=True)
    )
    verdict = [family.label for family in families if family.verdict]

    def analyzer(
        counts: Sequence[Mapping[str, int]], references: Sequence[Mapping[str, float]]
    ) -> HardwareValidation:
        flat = [target for group in targets for target in group]
        if len(counts) != len(flat):
            raise ValueError(f"{len(counts)} resultados para un lote de {len(flat)} circuitos")
        cases: list[ReversibleCase] = list(zip(counts, references, flat, strict=True))
        groups: list[tuple[str, Sequence[ReversibleCase]]] = []
        start = 0
        for family in families:
            groups.append((family.label, cases[start : start + len(family.inputs)]))
            start += len(family.inputs)
        return validate_reversible_families(groups, verdict=verdict)

    return HardwareExperiment(
        key=key,
        experiment_id=PIECES_ID,
        params=_pieces_params(families),
        description=description,
        batch=batch,
        analyzer=analyzer,
        max_qubits=QUBIT_STAGES[1],
        readout_mitigation=False,
    )


def _error_sources(  # noqa: PLR0913 - lote, parámetros y referencia de layout explícitos
    key: str,
    experiment_id: str,
    description: str,
    items: tuple[ErrorSourceCircuit, ...],
    params: Mapping[str, JSONValue],
    *,
    layout_reference: int | None = None,
    candidate: bool = True,
) -> HardwareExperiment:
    """Experimento de P7 (#140): lote determinista de caracterización por fuente de error."""

    def build(item: ErrorSourceCircuit) -> Circuit:
        return item.circuit

    batch = tuple(
        BatchCircuit(
            build=partial(build, item),
            validator=partial(validate_signal, successes=item.successes or (item.ideal,)),
        )
        for item in items
    )
    return HardwareExperiment(
        key=key,
        experiment_id=experiment_id,
        params=params,
        description=description,
        batch=batch,
        max_qubits=MAX_QUBITS,
        candidate=candidate,
        readout_mitigation=False,
        layout_reference=layout_reference,
    )


def _registry(
    *, approved: bool, **experiments: HardwareExperiment
) -> Mapping[str, HardwareExperiment]:
    for key, experiment in experiments.items():
        if experiment.key != key or experiment.approved != approved:
            raise ValueError(f"{key}: clave o etapa de qubits incoherente con su lista")
    return MappingProxyType(experiments)


_GHZ_SIZES: Final = (2, 3, 5)
_PARITY_SIZES: Final = (2, 3, 5, 8)
_QFT_INPUTS: Final[Mapping[int, tuple[int, ...]]] = MappingProxyType(
    {2: (0, 1, 2, 3), 3: (0, 2, 5, 7), 4: (0, 5, 10, 15)}
)
"""Entradas x de la QFT inversa por número de qubits: con n = 2 todas; con n = 3 y 4, 0…0,
1…1 y las dos alternas (pares complementarios, que equilibran la asimetría de la lectura)."""
_QPE_PHASES: Final[Mapping[int, tuple[Fraction, ...]]] = MappingProxyType(
    {
        t: (
            Fraction(2 ** (t - 1) - 1, 2**t),
            Fraction(2 ** (t - 1) + 1, 2**t),
            Fraction(1, 3),
            Fraction(2, 3),
        )
        for t in (2, 3, 4)
    }
)
"""Fases de la QPE por qubits de conteo t: dos exactas, 1/2 ± 1/2^t (numerador impar, así
ninguna puerta controlada es la identidad), y dos que no lo son, 1/3 y 2/3."""
_ECDLP_FAMILIES: Final = (
    _EcdlpFamily("r2_t1", (5, 1, 2), (4, 0), 1, (1,), verdict=False),
    _EcdlpFamily("r3_t2", (5, 4, 2), (3, 1), 2, (1, 2), verdict=True),
    _EcdlpFamily("r4_t2", (5, 1, 2), (1, 2), 2, (1, 2, 3), verdict=True),
    _EcdlpFamily("r5_t2", (5, 3, 2), (1, 1), 2, (1, 2, 3, 4), verdict=False),
)
"""Familias de ``ecdlp_toy`` (#91), de menos a más profundas, todas con etiquetas compactas, t = 2
(t = 1 con r = 2) y todos los k no nulos de cada ⟨P⟩. El veredicto lo dan las instancias mínimas
no triviales, r = 3 y 4 (6 qubits); r = 2 (Q = P, 4 qubits) es el ancla corta de la curva de
degradación y r = 5 (7 qubits, el más ancho, que fija el layout compartido) la mide a unas cinco
veces más ``cz``. Los registros de exponente y el de punto ocupan las mismas posiciones en todos
los circuitos de t = 2, así que el prefijo del layout de r = 5 les sirve sin apenas SWAP."""

_PIECE_FAMILIES: Final = (
    _PieceFamily("mod_double_p3", "mod_double", 3, ({"x": 1}, {"x": 2}), verdict=True),
    _PieceFamily(
        "add_n2", "add", 3, ({"a": 1, "b": 2}, {"a": 3, "b": 1}, {"a": 2, "b": 3}), verdict=False
    ),
    _PieceFamily("mod_double_p3_zero", "mod_double", 3, ({"x": 0},), verdict=False),
)
"""Familias de ``reversible_pieces`` (#135). El veredicto lo da la duplicación modular con
p = 3 plegada (8 qubits, unas 120 ``cz``): x = 2 recorre la rama con reducción (2·2 = 4 → 1) y
x = 1 la rama sin ella (2·1 = 2), en la que el resultado es un reetiquetado de qubits y las
puertas deben dejar todos los bits como estaban (la nula «identidad» coincide con la correcta y
no cuenta). La suma entera de Cuccaro con n = 2 (5 qubits, sin cambios al plegar) es el ancla
corta de la curva de degradación, con acarreos que se propagan (3 + 1 = 0 mod 4). x = 0 es un
control sin veredicto: su salida es todo ceros, la que favorece la relajación."""

EXPERIMENTS: Final[Mapping[str, HardwareExperiment]] = _registry(
    approved=True,
    **{
        "bell": _ghz("bell", 2, "Estado de Bell (GHZ de 2 qubits)"),
        "ghz3": _ghz("ghz3", 3, "GHZ de 3 qubits"),
        "ghz5": _ghz("ghz5", 5, "GHZ de 5 qubits"),
        "ghz_sizes": HardwareExperiment(
            key="ghz_sizes",
            experiment_id=GHZ_ID,
            params={"n": list(_GHZ_SIZES)},
            description="GHZ de 2, 3 y 5 qubits en un solo job (3 circuitos, layout compartido)",
            batch=tuple(_ghz_item(n) for n in _GHZ_SIZES),
        ),
        "ghz8": _ghz("ghz8", 8, "GHZ de 8 qubits", max_qubits=8),
        "ghz_parity": _ghz_parity(
            "ghz_parity",
            _PARITY_SIZES,
            "Fidelidad GHZ por oscilaciones de paridad, n = 2, 3, 5 y 8 en un solo job "
            "(28 circuitos)",
        ),
        "qft_qpe": _qft_qpe(
            "qft_qpe",
            _QFT_INPUTS,
            _QPE_PHASES,
            "QFT inversa de 2, 3 y 4 qubits y estimación de fase con 2, 3 y 4 qubits de conteo "
            "en un solo job (24 circuitos, sin mitigación)",
        ),
        "ecdlp_toy": _ecdlp(
            "ecdlp_toy",
            _ECDLP_FAMILIES,
            "ECDLP de juguete con etiquetas compactas, r = 2, 3, 4 y 5 en p = 5, todos los k "
            "(10 circuitos de 4 a 7 qubits, sin mitigación)",
        ),
        "reversible_pieces": _pieces(
            "reversible_pieces",
            _PIECE_FAMILIES,
            "Piezas de la aritmética reversible por evaluación parcial: duplicación modular con "
            "p = 3 y suma entera de 2 bits (6 circuitos de 5 a 8 qubits, sin mitigación)",
        ),
        "error_sources_idle": _error_sources(
            "error_sources_idle",
            IDLE_EXPERIMENT_ID,
            "P7 de #140: SPAM/crosstalk, reposo (|0⟩, |1⟩, |+⟩, |+i⟩ por duraciones a/b/c) y eco "
            "de Hahn en 24 circuitos, sin mitigación",
            idle_circuits(),
            idle_params(),
            candidate=False,
        ),
        "error_sources_gates": _error_sources(
            "error_sources_gates",
            GATES_EXPERIMENT_ID,
            "P7 de #140: amplificación de sx y de cz por arista en 16 circuitos, sin mitigación",
            gate_circuits(),
            gate_params(),
            layout_reference=4,
            candidate=False,
        ),
        "error_sources_followup": _error_sources(
            "error_sources_followup",
            FOLLOWUP_EXPERIMENT_ID,
            "P7c de #140: coherencia (Ramsey X/Y y eco X a 0/10/20/40 µs) y fase de cz "
            "(4 aristas x 3 longitudes) en 25 circuitos, sin mitigación",
            followup_circuits(),
            followup_params(),
            layout_reference=12,
            candidate=False,
        ),
        "error_sources_rb": _error_sources(
            "error_sources_rb",
            RB_EXPERIMENT_ID,
            "P7d de #140: 1Q Clifford RB (longitudes 1/8/32/64 x 6 secuencias) en 5 qubits para "
            "medir el error medio por Clifford y des-embedder su capa en las secuencias de cz, "
            "en 24 circuitos, sin mitigación",
            rb_circuits(),
            rb_params(),
            candidate=False,
        ),
        "error_sources_ramsey": _error_sources(
            "error_sources_ramsey",
            RAMSEY_EXPERIMENT_ID,
            "P7e de #140: Ramsey X a 10 retrasos (0 a 40 µs) y eco de Hahn a 5 (0 a 60 µs) en "
            "dos grupos de qubits (012 y 34) para separar T2* de T2 de eco en 30 circuitos, "
            "sin mitigación",
            coherence_circuits(),
            coherence_params(),
            candidate=False,
        ),
    },
)
"""Experimentos que se pueden enviar a la QPU: claves de ``qpu.yml`` (input ``experiment``)."""

CANDIDATES: Final[Mapping[str, HardwareExperiment]] = _registry(approved=False)
"""Experimentos candidatos (solo ``predict`` hasta que un PR publique su predicción y los
apruebe): ninguno; ``error_sources_ramsey`` (P7e) se aprobó con la predicción del run
52179075985."""

PREDICTABLE: Final[Mapping[str, HardwareExperiment]] = MappingProxyType(
    {**EXPERIMENTS, **CANDIDATES}
)
"""Experimentos que admite ``umbral qpu predict``: los enviables y los candidatos."""

REFERENCE_ENGINE_VERSION: Final = REFERENCE_VERSION


def get_experiment(key: str) -> HardwareExperiment:
    """Experimento de la lista cerrada.

    Raises:
        ValueError: la clave no está en :data:`EXPERIMENTS`.
    """
    try:
        return EXPERIMENTS[key]
    except KeyError:
        allowed = ", ".join(EXPERIMENTS)
        raise ValueError(f"experimento {key!r} no permitido; opciones: {allowed}") from None


def get_predictable(key: str) -> HardwareExperiment:
    """Experimento enviable o candidato, para ``predict``.

    Raises:
        ValueError: la clave no está en :data:`PREDICTABLE`.
    """
    try:
        return PREDICTABLE[key]
    except KeyError:
        allowed = ", ".join(PREDICTABLE)
        raise ValueError(
            f"experimento {key!r} no admitido en predict; opciones: {allowed}"
        ) from None
