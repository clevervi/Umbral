"""Clases de error de una ejecución en QPU, con la procedencia de cada cifra (#140, P2a/P2b).

La parte P2a lee dos registros publicados, la predicción con ruido (``noise_prediction.v1``) y
la ejecución (``hardware_run``), y tabula por clase (dos qubits, un qubit, SPAM y reposo) las
magnitudes que IBM publica y sus conversiones, sin mezclarlas:

- **r**: infidelidad media de puerta del benchmarking aleatorio (RB) que publica IBM. En dos
  qubits incluye la capa de Cliffords de un qubit del RB; en ``sx``, es RB simultáneo
  (``published``).
- **e**: error de canal (infidelidad de proceso) de un canal despolarizante con esa r,
  e = (D + 1)/D·r: 5/4·r en dos qubits y 3/2·r en uno (``estimated``).
- **SPAM**: P(0|1), P(1|0) y ``readout_error`` (la media de las dos), agregados: preparación y
  medida no se separan (``published``).
- **Reposo**: error de proceso del twirl de Pauli del amortiguamiento de amplitud y fase durante
  un intervalo t, p_X + p_Y + p_Z con p_X = p_Y = (1 - e^(-t/T1))/4 y
  p_Z = (1 - e^(-t/T2))/2 - p_X. Es un escenario: T2 es de eco de Hahn y T2* no se publica
  (``estimated``).
- **λ**: número esperado de eventos de una clase en un circuito, Σe (puede pasar de 1).
- **P≥1**: probabilidad de al menos un evento de esa clase con independencia, 1 - Π(1 - e).
- **Pérdida observada**: 1 - P/P_ideal del circuito (``hardware_measured``).

La parte P2b (presupuesto D2) programan el QASM transpilado en el tiempo con las duraciones
registradas y añade el reposo a los eventos. Cada variante (``cz`` de capa o desnuda, reposo A/C,
espera inicial en los escenarios 1/2) es un escenario condicionado; sus repartos son de λ, no
una descomposición física de la pérdida observada. Ningún otro módulo de ``umbral`` importa este.
Solo usa la biblioteca estándar; una cifra ausente es ``None`` («no disponible»), nunca 0.
"""

from __future__ import annotations

import math
import re
import statistics
from collections import Counter
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Final, Literal, cast

__all__ = [
    "NBAR_SYNTHESIS_MIN",
    "PREDICTION_FILE",
    "RUN_FILE",
    "BudgetSummary",
    "CircuitBudgetRow",
    "CircuitClassRow",
    "ErrorClassRow",
    "GateOperation",
    "IdleIntervals",
    "Measurement",
    "budget_circuit_markdown",
    "budget_markdown",
    "budget_scenario_summary",
    "budget_scenarios",
    "channel_error",
    "circuit_budget_rows",
    "circuit_class_rows",
    "circuit_markdown",
    "class_markdown",
    "count_operations",
    "error_class_rows",
    "idle_events",
    "parse_qasm",
    "resolve",
    "schedule_operations",
    "twirled_idle_error",
    "twirled_idle_probabilities",
]

RUN_FILE: Final = "hardware-runs/hardware-run-01a263c6-5dd3-7470-b48e-7f4a01393b9a.json"
"""Ejecución 7 (``qft_qpe``, 24 circuitos, ``ibm_marrakesh``), relativa a ``docs/research``."""

PREDICTION_FILE: Final = (
    "noise-predictions/noise-prediction-01a263a9-6970-722b-a322-74f4b44626d9.json"
)
"""Predicción con ruido de la ejecución 7, relativa a ``docs/research``."""

ErrorClass = Literal["dos qubits", "un qubit", "SPAM", "reposo"]
Evidence = Literal["published", "estimated", "hardware_measured"]
CzMode = Literal["capa", "desnuda"]
IdleMode = Literal["A", "C"]
InitialScenario = Literal["fisico", "twirl"]

NBAR_SYNTHESIS_MIN: Final = 0.833
"""Pulsos ``sx`` medios por Clifford de un qubit de la síntesis mínima de #140: 5/6 ≈ 0,833.
Es el mínimo de una búsqueda exhaustiva (``clifford_sx.py``), no una medida ni el compilador
del RB 2Q de IBM; se usa solo en la variante ``desnuda``."""


@dataclass(frozen=True, slots=True)
class ErrorClassRow:
    error_class: ErrorClass
    magnitude: str
    unit: str
    low: float | None
    high: float | None
    """Rango [mín., máx.] sobre los qubits o aristas usados; ``None``: no disponible."""
    file: str
    fields: tuple[str, ...]
    """Rutas exactas de los campos de origen dentro de ``file`` (ver :func:`resolve`)."""
    source: str
    last_update: str | None
    evidence: Evidence
    note: str = ""


@dataclass(frozen=True, slots=True)
class CircuitClassRow:
    circuit: str
    cz: int
    single_qubit: int
    measurements: int
    lambda_cz: float | None
    p_cz: float | None
    lambda_single: float | None
    p_single: float | None
    lambda_spam: float | None
    p_spam: float | None
    observed_loss: float | None
    """1 - retention (``hardware_measured``), en su propia columna: no se compara con λ."""


def channel_error(average_infidelity: float, qubits: int) -> float:
    """Error de canal e = (D + 1)/D·r de un canal despolarizante con infidelidad media r,
    D = 2^qubits: 3/2·r en un qubit y 5/4·r en dos."""
    if qubits < 1 or not 0 <= average_infidelity <= 1:
        raise ValueError("se necesita qubits ≥ 1 y 0 ≤ r ≤ 1")
    dimension = 2**qubits
    return (dimension + 1) / dimension * average_infidelity


def _validate_idle(t: float, t1: float, t2: float) -> None:
    if not all(math.isfinite(v) for v in (t, t1, t2)):
        raise ValueError("t, T1 y T2 deben ser finitos")
    if t < 0 or t1 <= 0 or t2 <= 0 or t2 > 2 * t1:
        raise ValueError("se necesita t ≥ 0, T1 > 0 y 0 < T2 ≤ 2·T1")


def twirled_idle_probabilities(t: float, t1: float, t2: float) -> tuple[float, float, float]:
    """Probabilidades ``(p_X, p_Y, p_Z)`` del twirl de Pauli de un reposo de duración ``t``:
    p_X = p_Y = (1 - e^(-t/T1))/4, p_Z = (1 - e^(-t/T2))/2 - p_X (T2 ya incluye T1)."""
    _validate_idle(t, t1, t2)
    p_xy = -math.expm1(-t / t1) / 4
    p_z = -math.expm1(-t / t2) / 2 - p_xy
    return p_xy, p_xy, p_z


def twirled_idle_error(t: float, t1: float, t2: float) -> float:
    """Error de proceso p_X + p_Y + p_Z del twirl de Pauli de un reposo de duración ``t`` con
    T1 y T2 (eco): p_X = p_Y = (1 - e^(-t/T1))/4, p_Z = (1 - e^(-t/T2))/2 - p_X."""
    p_x, p_y, p_z = twirled_idle_probabilities(t, t1, t2)
    return p_x + p_y + p_z


_PATH: Final = re.compile(r"([^.\[\]]+)|\[(\d+)\]")


def resolve(record: Mapping[str, Any], path: str) -> Any:
    """Valor de ``path`` (``calibration.gates[3].error``) en ``record``; ``KeyError`` o
    ``IndexError`` si no existe."""
    node: Any = record
    for name, index in _PATH.findall(path):
        node = node[int(index)] if index else node[name]
    return node


def _range(values: Sequence[float]) -> tuple[float | None, float | None]:
    return (min(values), max(values)) if values else (None, None)


def _used_qubits(run: Mapping[str, Any]) -> list[int]:
    qubits: set[int] = set()
    for circuit in run["circuits"]:
        for q in circuit.get("layout") or ():
            qubits.add(int(q))
    return sorted(qubits)


def _idle_rows(
    gates: Sequence[Mapping[str, Any]], qubits: Mapping[str, Mapping[str, Any]], used: list[int]
) -> list[tuple[str, list[float], list[str]]]:
    """Error del twirl en reposo durante una ``cz`` y durante una lectura, por qubit usado, con
    los campos de origen (duración, T1 y T2). Un qubit con T2 > 2·T1 se omite."""
    used_set = set(used)
    cz_lengths = [
        (f"calibration.gates[{i}].length_s", float(g["length_s"]))
        for i, g in enumerate(gates)
        if g["gate"] == "cz" and set(map(int, g["qubits"])) <= used_set and g["length_s"]
    ]
    intervals: dict[str, dict[int, tuple[str, float]]] = {
        "durante una `cz`": {},
        "durante una lectura": {},
    }
    for q in used:
        entry = qubits.get(str(q), {})
        if cz_lengths:
            intervals["durante una `cz`"][q] = cz_lengths[0]
        if "readout_length_s" in entry:
            intervals["durante una lectura"][q] = (
                f"calibration.qubits.{q}.readout_length_s",
                float(entry["readout_length_s"]),
            )
    out: list[tuple[str, list[float], list[str]]] = []
    for label, per_qubit in intervals.items():
        values: list[float] = []
        fields: list[str] = []
        for q, (field, length) in per_qubit.items():
            entry = qubits.get(str(q), {})
            if "t1_s" not in entry or "t2_s" not in entry:
                continue
            t1, t2 = float(entry["t1_s"]), float(entry["t2_s"])
            if t2 > 2 * t1:  # fuera del canal T1/T2: no se inventa
                continue
            values.append(twirled_idle_error(length, t1, t2))
            fields += [field, f"calibration.qubits.{q}.t1_s", f"calibration.qubits.{q}.t2_s"]
        out.append((label, values, list(dict.fromkeys(fields))))
    return out


def error_class_rows(
    prediction: Mapping[str, Any],
    run: Mapping[str, Any],
    *,
    prediction_file: str = PREDICTION_FILE,
    run_file: str = RUN_FILE,
) -> list[ErrorClassRow]:
    """Una fila por clase, magnitud y fuente, sobre los qubits físicos usados por la ejecución
    y las aristas entre ellos. Cada valor sale de un campo del JSON con su ruta exacta."""
    used = _used_qubits(run)
    used_set = set(used)
    pc = cast("Mapping[str, Any]", prediction["calibration"])
    rc = cast("Mapping[str, Any] | None", run.get("calibration")) or {}
    p_meta = (str(pc.get("source")), cast("str | None", pc.get("last_update")))
    r_meta = (str(rc.get("source", "no disponible")), cast("str | None", rc.get("last_update")))
    rows: list[ErrorClassRow] = []

    def add(  # noqa: PLR0913, PLR0917 - una fila con su procedencia
        error_class: ErrorClass,
        magnitude: str,
        unit: str,
        values: Sequence[float],
        file: str,
        fields: Sequence[str],
        meta: tuple[str, str | None],
        evidence: Evidence,
        note: str = "",
    ) -> None:
        low, high = _range(values)
        rows.append(
            ErrorClassRow(
                error_class, magnitude, unit, low, high, file, tuple(fields), *meta, evidence, note
            )
        )

    # Dos qubits: r de la ejecución (job.properties()) y de la predicción, y e = 5/4·r.
    run_cz = {
        k: float(v)
        for k, v in cast("Mapping[str, Any]", rc.get("two_qubit_gate_errors") or {}).items()
        if k.startswith("cz_") and {int(q) for q in k.split("_")[1:]} <= used_set
    }
    run_fields = [f"calibration.two_qubit_gate_errors.{k}" for k in run_cz]
    gates = cast("Sequence[Mapping[str, Any]]", pc.get("gates") or [])

    def gate_entries(name: str, width: int) -> list[tuple[str, float]]:
        out: list[tuple[str, float]] = []
        for i, gate in enumerate(gates):
            qubits = [int(q) for q in gate["qubits"]]
            selected = gate["gate"] == name and len(qubits) == width and set(qubits) <= used_set
            if selected and gate["error"] is not None:
                out.append((f"calibration.gates[{i}].error", float(gate["error"])))
        return out

    rb2 = "r: infidelidad media de RB de `cz` (incluye la capa de Cliffords de un qubit)"
    add(
        "dos qubits",
        rb2,
        "por puerta",
        list(run_cz.values()),
        run_file,
        run_fields,
        r_meta,
        "published",
    )
    cz_pred = gate_entries("cz", 2)
    add(
        "dos qubits",
        rb2,
        "por puerta",
        [v for _, v in cz_pred],
        prediction_file,
        [f for f, _ in cz_pred],
        p_meta,
        "published",
    )
    add(
        "dos qubits",
        "e = 5/4·r: error de canal de `cz` (conversión despolarizante)",
        "por puerta",
        [channel_error(v, 2) for v in run_cz.values()],
        run_file,
        run_fields,
        r_meta,
        "estimated",
    )

    # Un qubit: sx y x de la predicción (la ejecución no los registra).
    for name in ("sx", "x"):
        entries = gate_entries(name, 1)
        fields = [f for f, _ in entries]
        add(
            "un qubit",
            f"r: infidelidad media de RB de `{name}` (RB simultáneo)",
            "por puerta",
            [v for _, v in entries],
            prediction_file,
            fields,
            p_meta,
            "published",
        )
        add(
            "un qubit",
            f"e = 3/2·r: error de canal de `{name}` (conversión despolarizante)",
            "por puerta",
            [channel_error(v, 1) for _, v in entries],
            prediction_file,
            fields,
            p_meta,
            "estimated",
        )

    # SPAM, por qubit.
    p_qubits = cast("Mapping[str, Mapping[str, Any]]", pc.get("qubits") or {})
    r_qubits = cast("Mapping[str, Mapping[str, Any]]", rc.get("qubits") or {})
    for key, label in (
        ("prob_meas0_prep1", "P(0|1): leer 0 tras preparar 1 (SPAM agregado)"),
        ("prob_meas1_prep0", "P(1|0): leer 1 tras preparar 0 (SPAM agregado)"),
        ("readout_error", "`readout_error`: media de P(0|1) y P(1|0)"),
    ):
        present = [q for q in used if key in p_qubits.get(str(q), {})]
        add(
            "SPAM",
            label,
            "por medida",
            [float(p_qubits[str(q)][key]) for q in present],
            prediction_file,
            [f"calibration.qubits.{q}.{key}" for q in present],
            p_meta,
            "published",
        )
    present = [q for q in used if "readout_error" in r_qubits.get(str(q), {})]
    add(
        "SPAM",
        "`readout_error`: media de P(0|1) y P(1|0)",
        "por medida",
        [float(r_qubits[str(q)]["readout_error"]) for q in present],
        run_file,
        [f"calibration.qubits.{q}.readout_error" for q in present],
        r_meta,
        "published",
    )

    # Reposo: dos intervalos declarados de los propios datos (una cz y una lectura).
    for label, values, fields in _idle_rows(gates, p_qubits, used):
        add(
            "reposo",
            f"Error de proceso del twirl {label}",
            "por intervalo",
            values,
            prediction_file,
            fields,
            p_meta,
            "estimated",
            "escenario; T2 de eco, T2* no publicado",
        )
    return rows


@dataclass(frozen=True, slots=True)
class GateOperation:
    """Operación física de un QASM 3 transpilado (``rz`` virtual excluida)."""

    name: str
    qubits: tuple[int, ...]


@dataclass(frozen=True, slots=True)
class Measurement:
    """``c[bit] = measure $qubit`` en el orden en que aparece."""

    bit: int
    qubit: int


_MEASURE: Final = re.compile(r"^c\[(\d+)\]\s*=\s*measure\s+\$(\d+)$")
_GATE: Final = re.compile(r"^([A-Za-z_]\w*)(?:\([^)]*\))?\s+(\$.*)$")
_COUNT_OP: Final = re.compile(r"^\s*(?:\w+\[\d+\]\s*=\s*)?(\w+)(?:\([^)]*\))?\s+([^;]+);")


def parse_qasm(transpiled_qasm3: str) -> tuple[tuple[GateOperation, ...], tuple[Measurement, ...]]:
    """Devuelve operaciones (sin ``rz``) y medidas de un QASM 3 transpilado, en orden."""
    operations: list[GateOperation] = []
    measurements: list[Measurement] = []
    for raw_line in transpiled_qasm3.splitlines():
        line = raw_line.strip().rstrip(";").strip()
        measure = _MEASURE.match(line)
        if measure is not None:
            measurements.append(Measurement(int(measure.group(1)), int(measure.group(2))))
            continue
        gate = _GATE.match(line)
        if gate is None or gate.group(1) in {"OPENQASM", "include", "bit", "qubit", "rz"}:
            continue
        qubits = tuple(int(q) for q in re.findall(r"\$(\d+)", gate.group(2)))
        if qubits:
            operations.append(GateOperation(gate.group(1), qubits))
    return tuple(operations), tuple(measurements)


def count_operations(transpiled_qasm3: str) -> Counter[tuple[str, tuple[int, ...]]]:
    """Recuento de operaciones por nombre y qubits físicos de un QASM 3 transpilado
    (``cz $a, $b;``, ``sx $q;``, ``c[0] = measure $q;``); incluye ``rz`` como el registro."""
    counts: Counter[tuple[str, tuple[int, ...]]] = Counter()
    for line in transpiled_qasm3.splitlines():
        match = _COUNT_OP.match(line)
        if match is None or match.group(1) in {"OPENQASM", "include", "bit", "qubit"}:
            continue
        qubits = tuple(int(q) for q in re.findall(r"\$(\d+)", match.group(2)))
        if qubits:
            counts[match.group(1), qubits] += 1
    return counts


@dataclass(frozen=True, slots=True)
class IdleIntervals:
    """Intervalos de reposo de un qubit en la programación ASAP: espera inicial, huecos y cola."""

    initial: float
    gaps: tuple[float, ...]
    tail: float


def schedule_operations(
    operations: Sequence[GateOperation],
    duration: Callable[[str, tuple[int, ...]], float],
) -> tuple[dict[int, IdleIntervals], float]:
    """Programa ``operations`` en ASAP con la duración de cada puerta.

    Devuelve los intervalos por qubit (en orden de primera aparición) y la duración total: desde
    t = 0 hasta el final de la última puerta. La espera inicial va de t = 0 a la primera puerta
    del qubit, los huecos entre operaciones y la cola hasta el final del circuito.
    """
    end: dict[int, float] = {}
    first: dict[int, float] = {}
    gaps: dict[int, list[float]] = {}
    for operation in operations:
        length = float(duration(operation.name, operation.qubits))
        if not math.isfinite(length) or length < 0:
            raise ValueError(f"duración no válida para {operation.name}: {length!r}")
        start = max((end.get(q, 0.0) for q in operation.qubits), default=0.0)
        for qubit in operation.qubits:
            if qubit in end and start > end[qubit]:
                gaps.setdefault(qubit, []).append(start - end[qubit])
            first.setdefault(qubit, start)
            end[qubit] = start + length
    total = max(end.values(), default=0.0)
    return (
        {
            qubit: IdleIntervals(first[qubit], tuple(gaps.get(qubit, ())), total - end[qubit])
            for qubit in end
        },
        total,
    )


def _idle_tail_error(tail: float, t1: float, t2: float, idle_mode: IdleMode) -> float:
    if idle_mode == "A":
        return twirled_idle_error(tail, t1, t2)
    if idle_mode == "C":
        # Una Z justo antes de medir en Z no cambia el resultado: solo p_X + p_Y.
        return -math.expm1(-tail / t1) / 2
    raise ValueError(f"idle_mode debe ser 'A' o 'C'; recibido {idle_mode!r}")


def idle_events(
    intervals: Mapping[int, IdleIntervals],
    lifetimes: Mapping[int, tuple[float, float]],
    idle_mode: IdleMode = "A",
    initial: InitialScenario = "fisico",
) -> list[float]:
    """Errores de proceso del twirl en reposo, por qubit y por intervalo.

    ``initial='fisico'`` (escenario 2, por defecto) excluye la espera inicial: el qubit está en
    ``|0>`` y el canal físico T1/T2 lo deja fijo. ``initial='twirl'`` (escenario 1) le aplica el
    mismo ``pauli_idle`` que a los huecos. Huecos siempre con canal completo; cola completa en
    ``idle_mode='A'`` y solo X+Y en ``idle_mode='C'``.
    """
    if idle_mode not in {"A", "C"}:
        raise ValueError(f"idle_mode debe ser 'A' o 'C'; recibido {idle_mode!r}")
    if initial not in {"fisico", "twirl"}:
        raise ValueError(f"initial debe ser 'fisico' o 'twirl'; recibido {initial!r}")
    events: list[float] = []
    for qubit, interval in intervals.items():
        t1, t2 = lifetimes[qubit]
        if initial == "twirl" and interval.initial > 0:
            events.append(twirled_idle_error(interval.initial, t1, t2))
        for gap in interval.gaps:
            events.append(twirled_idle_error(gap, t1, t2))
        events.append(_idle_tail_error(interval.tail, t1, t2, idle_mode))
    return events


@dataclass(frozen=True, slots=True)
class CircuitBudgetRow:
    """λ y P≥1 por fuente de un circuito en una variante condicionada de P2b.

    ``readout`` es la lectura: P(0|1) o P(1|0) según el bit ideal si el circuito tiene un único
    resultado, y ``readout_error`` si no. No hay columna de suma entre fuentes.
    """

    circuit: str
    cz: int
    single_qubit: int
    measurements: int
    lambda_cz: float | None
    p_cz: float | None
    lambda_single: float | None
    p_single: float | None
    lambda_readout: float | None
    p_readout: float | None
    lambda_idle: float | None
    p_idle: float | None
    observed_loss: float | None


@dataclass(frozen=True, slots=True)
class BudgetSummary:
    """Presupuesto de λ por fuente agregado sobre los 24 circuitos de la ejecución 7."""

    cz_mode: CzMode
    nbar: float
    idle_mode: IdleMode
    initial: InitialScenario
    circuits: int
    lambda_cz: float | None
    lambda_single: float | None
    lambda_readout: float | None
    lambda_idle: float | None
    lambda_total: float | None
    median_loss_over_p_any: float | None
    min_loss_over_p_any: float | None
    max_loss_over_p_any: float | None
    median_loss_over_lambda: float | None


def _gate_calibration(
    prediction: Mapping[str, Any],
) -> dict[tuple[str, tuple[int, ...]], tuple[float | None, float | None]]:
    out: dict[tuple[str, tuple[int, ...]], tuple[float | None, float | None]] = {}
    for gate in prediction["calibration"]["gates"]:
        key = (str(gate["gate"]), tuple(int(q) for q in gate["qubits"]))
        error = None if gate.get("error") is None else float(gate["error"])
        length = None if gate.get("length_s") is None else float(gate["length_s"])
        out[key] = (error, length)
    return out


def _duration_callback(
    gates: Mapping[tuple[str, tuple[int, ...]], tuple[float | None, float | None]],
) -> Callable[[str, tuple[int, ...]], float]:
    def duration(name: str, qubits: tuple[int, ...]) -> float:
        entry = gates.get((name, qubits))
        if entry is None or entry[1] is None:
            raise ValueError(f"duración no disponible para {name} {list(qubits)}")
        return entry[1]

    return duration


def _cz_error(
    two_qubit: Mapping[str, Any],
    gates: Mapping[tuple[str, tuple[int, ...]], tuple[float | None, float | None]],
    qubits: tuple[int, ...],
    cz_mode: CzMode,
    nbar: float,
) -> float | None:
    if len(qubits) != 2:
        return None
    r = two_qubit.get(f"cz_{qubits[0]}_{qubits[1]}")
    if r is None:
        return None
    base = channel_error(float(r), 2)
    if cz_mode == "capa":
        return base
    deduction = 0.0
    for qubit in qubits:
        sx = gates.get(("sx", (qubit,)))
        if sx is None or sx[0] is None:
            return None
        deduction += channel_error(sx[0], 1)
    return max(base - nbar * deduction, 0.0)


def _readout_error(
    circuit: Mapping[str, Any],
    prediction_qubits: Mapping[str, Mapping[str, Any]],
    run_qubits: Mapping[str, Mapping[str, Any]],
    measurement: Measurement,
) -> float | None:
    probabilities = cast("Mapping[str, Any]", circuit["reference"]["probabilities"])
    if len(probabilities) == 1:
        ideal = str(next(iter(probabilities)))
        index = len(ideal) - 1 - measurement.bit
        if not 0 <= index < len(ideal):
            return None
        key = "prob_meas0_prep1" if ideal[index] == "1" else "prob_meas1_prep0"
        entry = prediction_qubits.get(str(measurement.qubit), {})
        value = entry.get(key)
    else:
        entry = run_qubits.get(str(measurement.qubit), {})
        value = entry.get("readout_error")
    return None if value is None else float(value)


def circuit_budget_rows(  # noqa: PLR0913, PLR0912 - variantes y fuentes explícitas
    prediction: Mapping[str, Any],
    run: Mapping[str, Any],
    *,
    cz_mode: CzMode = "capa",
    nbar: float = NBAR_SYNTHESIS_MIN,
    idle_mode: IdleMode = "A",
    initial: InitialScenario = "fisico",
) -> list[CircuitBudgetRow]:
    """λ y P≥1 por fuente y circuito de la ejecución 7 en una variante condicionada.

    Cada variante es un escenario: ``cz_mode='capa'`` usa e = 5/4·r (la capa de Cliffords del RB
    se cuenta también en las ``sx`` reales); ``'desnuda'`` resta n̄·3/2·(r_sx,a + r_sx,b) con cota
    en 0. ``idle_mode`` A/C y ``initial`` fisico/twirl se aplican con :func:`idle_events`.
    Una duración o un error ausente da ``None``, nunca 0.
    """
    if cz_mode not in {"capa", "desnuda"}:
        raise ValueError(f"cz_mode debe ser 'capa' o 'desnuda'; recibido {cz_mode!r}")
    if idle_mode not in {"A", "C"}:
        raise ValueError(f"idle_mode debe ser 'A' o 'C'; recibido {idle_mode!r}")
    if initial not in {"fisico", "twirl"}:
        raise ValueError(f"initial debe ser 'fisico' o 'twirl'; recibido {initial!r}")
    if not math.isfinite(nbar) or nbar < 0:
        raise ValueError(f"nbar debe ser finito y >= 0; recibido {nbar!r}")

    rc = cast("Mapping[str, Any]", run.get("calibration") or {})
    pc = cast("Mapping[str, Any]", prediction.get("calibration") or {})
    two_qubit = cast("Mapping[str, Any]", rc.get("two_qubit_gate_errors") or {})
    run_qubits = cast("Mapping[str, Mapping[str, Any]]", rc.get("qubits") or {})
    prediction_qubits = cast("Mapping[str, Mapping[str, Any]]", pc.get("qubits") or {})
    gates = _gate_calibration(prediction)
    duration = _duration_callback(gates)
    lifetimes: dict[int, tuple[float, float]] = {}
    for key, entry in run_qubits.items():
        if entry.get("t1_s") is not None and entry.get("t2_s") is not None:
            lifetimes[int(key)] = (float(entry["t1_s"]), float(entry["t2_s"]))

    rows: list[CircuitBudgetRow] = []
    for circuit in run["circuits"]:
        operations, measurements = parse_qasm(str(circuit["transpiled_qasm3"]))
        cz: list[float | None] = []
        single: list[float | None] = []
        readout: list[float | None] = []
        for operation in operations:
            if operation.name == "cz":
                cz.append(_cz_error(two_qubit, gates, operation.qubits, cz_mode, nbar))
            else:
                entry = gates.get((operation.name, operation.qubits))
                r = None if entry is None else entry[0]
                single.append(None if r is None else channel_error(r, 1))
        for measurement in measurements:
            readout.append(_readout_error(circuit, prediction_qubits, run_qubits, measurement))
        idle: list[float] | None
        try:
            intervals, _ = schedule_operations(operations, duration)
            if all(q in lifetimes for q in intervals):
                idle = idle_events(intervals, lifetimes, idle_mode, initial)
            else:
                idle = None
        except (KeyError, ValueError):
            idle = None
        validation = cast("Mapping[str, Any]", circuit.get("validation") or {})
        metrics = cast("Mapping[str, Any]", validation.get("metrics") or {})
        retention = cast("float | None", metrics.get("retention"))
        rows.append(
            CircuitBudgetRow(
                str(circuit["name"]),
                len(cz),
                len(single),
                len(readout),
                *_accumulate(cz),
                *_accumulate(single),
                *_accumulate(readout),
                *_accumulate(idle) if idle is not None else (None, None),
                None if retention is None else 1 - float(retention),
            )
        )
    return rows


def _source_total(rows: Sequence[CircuitBudgetRow], field: str) -> float | None:
    values = [cast("float | None", getattr(row, field)) for row in rows]
    if any(value is None for value in values):
        return None
    return math.fsum(cast("list[float]", values))


def _row_total_lambda(row: CircuitBudgetRow) -> float | None:
    values = (row.lambda_cz, row.lambda_single, row.lambda_readout, row.lambda_idle)
    if any(value is None for value in values):
        return None
    return math.fsum(cast("tuple[float, ...]", values))


def _row_p_any(row: CircuitBudgetRow) -> float | None:
    values = (row.p_cz, row.p_single, row.p_readout, row.p_idle)
    if any(value is None for value in values):
        return None
    return 1.0 - math.prod(1.0 - value for value in cast("tuple[float, ...]", values))


def budget_scenario_summary(  # noqa: PLR0913 - variantes explícitas
    prediction: Mapping[str, Any],
    run: Mapping[str, Any],
    *,
    cz_mode: CzMode = "capa",
    nbar: float = NBAR_SYNTHESIS_MIN,
    idle_mode: IdleMode = "A",
    initial: InitialScenario = "fisico",
) -> BudgetSummary:
    """Agrega :func:`circuit_budget_rows` y calcula los cocientes por circuito."""
    rows = circuit_budget_rows(
        prediction, run, cz_mode=cz_mode, nbar=nbar, idle_mode=idle_mode, initial=initial
    )
    lambda_cz = _source_total(rows, "lambda_cz")
    lambda_single = _source_total(rows, "lambda_single")
    lambda_readout = _source_total(rows, "lambda_readout")
    lambda_idle = _source_total(rows, "lambda_idle")
    parts = (lambda_cz, lambda_single, lambda_readout, lambda_idle)
    lambda_total = (
        None if any(part is None for part in parts) else math.fsum(cast("tuple[float, ...]", parts))
    )

    ratios_p: list[float] = []
    ratios_l: list[float] = []
    for row in rows:
        loss = row.observed_loss
        p_any = _row_p_any(row)
        total = _row_total_lambda(row)
        if loss is None or p_any is None or total is None or p_any <= 0 or total <= 0:
            ratios_p, ratios_l = [], []
            break
        ratios_p.append(loss / p_any)
        ratios_l.append(loss / total)
    full = len(rows) > 0 and len(ratios_p) == len(rows) and len(ratios_l) == len(rows)
    return BudgetSummary(
        cz_mode=cz_mode,
        nbar=nbar if cz_mode == "desnuda" else 0.0,
        idle_mode=idle_mode,
        initial=initial,
        circuits=len(rows),
        lambda_cz=lambda_cz,
        lambda_single=lambda_single,
        lambda_readout=lambda_readout,
        lambda_idle=lambda_idle,
        lambda_total=lambda_total,
        median_loss_over_p_any=statistics.median(ratios_p) if full else None,
        min_loss_over_p_any=min(ratios_p) if full else None,
        max_loss_over_p_any=max(ratios_p) if full else None,
        median_loss_over_lambda=statistics.median(ratios_l) if full else None,
    )


def budget_scenarios(prediction: Mapping[str, Any], run: Mapping[str, Any]) -> list[BudgetSummary]:
    """Las ocho variantes de #140: capa/desnuda (n̄ = 0,833), reposo A/C y escenario 1/2."""
    summaries: list[BudgetSummary] = []
    for cz_mode in ("capa", "desnuda"):
        nbar = 0.0 if cz_mode == "capa" else NBAR_SYNTHESIS_MIN
        for idle_mode in ("A", "C"):
            for initial in ("fisico", "twirl"):
                summaries.append(
                    budget_scenario_summary(
                        prediction,
                        run,
                        cz_mode=cz_mode,
                        nbar=nbar,
                        idle_mode=idle_mode,
                        initial=initial,
                    )
                )
    return summaries


def _fixed(value: float | None, digits: int) -> str:
    if value is None:
        return "no disponible"
    return f"{value:.{digits}f}".replace(".", ",")


def _share(part: float | None, total: float | None) -> str:
    if part is None or total is None or total == 0:
        return "no disponible"
    return _fixed(100 * part / total, 2) + " %"


def budget_markdown(summaries: Sequence[BudgetSummary]) -> str:
    """Tabla Markdown de :func:`budget_scenarios`: reparto de λ por fuente por escenario."""
    lines = [
        "| Variante | `cz` | Un qubit | Lectura | Reposo | Pérdida / P≥1 | Pérdida / λ |",
        "|---|---:|---:|---:|---:|---|---|",
    ]
    for summary in summaries:
        cz_label = "Capa" if summary.cz_mode == "capa" else f"Desnuda n̄ = {_num(summary.nbar)}"
        scenario = "escenario 2" if summary.initial == "fisico" else "escenario 1"
        label = (
            f"{cz_label}, reposo {summary.idle_mode}, {scenario} "
            f"(λ = {_fixed(summary.lambda_total, 4)})"
        )
        if (
            summary.median_loss_over_p_any is None
            or summary.min_loss_over_p_any is None
            or summary.max_loss_over_p_any is None
        ):
            ratio_p = "no disponible"
        else:
            ratio_p = (
                f"{_fixed(summary.median_loss_over_p_any, 3)} "
                f"[{_fixed(summary.min_loss_over_p_any, 3)}, "
                f"{_fixed(summary.max_loss_over_p_any, 3)}]"
            )
        cells = (
            label,
            _share(summary.lambda_cz, summary.lambda_total),
            _share(summary.lambda_single, summary.lambda_total),
            _share(summary.lambda_readout, summary.lambda_total),
            _share(summary.lambda_idle, summary.lambda_total),
            ratio_p,
            _fixed(summary.median_loss_over_lambda, 3),
        )
        lines.append("| " + " | ".join(cells) + " |")
    return "\n".join(lines) + "\n"


def budget_circuit_markdown(rows: Sequence[CircuitBudgetRow]) -> str:
    """Tabla Markdown de :func:`circuit_budget_rows`: λ y P≥1 por fuente, sin sumar clases."""
    lines = [
        "| Circuito | `cz` | λ `cz` | P≥1 `cz` | 1 qubit | λ 1 qubit | P≥1 1 qubit | Medidas "
        "| λ lectura | P≥1 lectura | λ reposo | P≥1 reposo | Pérdida observada |",
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for row in rows:
        cells = (
            f"`{row.circuit}`",
            str(row.cz),
            _num(row.lambda_cz),
            _num(row.p_cz),
            str(row.single_qubit),
            _num(row.lambda_single),
            _num(row.p_single),
            str(row.measurements),
            _num(row.lambda_readout),
            _num(row.p_readout),
            _num(row.lambda_idle),
            _num(row.p_idle),
            _num(row.observed_loss),
        )
        lines.append("| " + " | ".join(cells) + " |")
    return "\n".join(lines) + "\n"


def _accumulate(errors: Sequence[float | None]) -> tuple[float | None, float | None]:
    if any(e is None for e in errors):
        return None, None
    values = cast("list[float]", list(errors))
    return math.fsum(values), -math.expm1(math.fsum(math.log1p(-e) for e in values))


def circuit_class_rows(
    prediction: Mapping[str, Any], run: Mapping[str, Any]
) -> list[CircuitClassRow]:
    """λ y P≥1 por clase y por separado para cada circuito: ``cz`` con la e de su arista
    (ejecución), un qubit con la e de ``sx`` y ``x`` (predicción) y SPAM con el
    ``readout_error`` de cada qubit medido (ejecución). ``rz`` es virtual y no cuenta."""
    rc = cast("Mapping[str, Any]", run.get("calibration") or {})
    cz_errors = cast("Mapping[str, float]", rc.get("two_qubit_gate_errors") or {})
    r_qubits = cast("Mapping[str, Mapping[str, Any]]", rc.get("qubits") or {})
    single: dict[tuple[str, int], float] = {}
    for gate in prediction["calibration"]["gates"]:
        if gate["gate"] in {"sx", "x"} and len(gate["qubits"]) == 1 and gate["error"] is not None:
            single[gate["gate"], int(gate["qubits"][0])] = float(gate["error"])
    rows: list[CircuitClassRow] = []
    for circuit in run["circuits"]:
        counts = count_operations(circuit["transpiled_qasm3"])
        cz: list[float | None] = []
        one: list[float | None] = []
        spam: list[float | None] = []
        for (name, qubits), n in counts.items():
            if name == "cz":
                r = cz_errors.get(f"cz_{qubits[0]}_{qubits[1]}")
                cz += [None if r is None else channel_error(r, 2)] * n
            elif name in {"sx", "x"}:
                r = single.get((name, qubits[0]))
                one += [None if r is None else channel_error(r, 1)] * n
            elif name == "measure":
                r = r_qubits.get(str(qubits[0]), {}).get("readout_error")
                spam += [None if r is None else float(r)] * n
        validation = cast("Mapping[str, Any]", circuit.get("validation") or {})
        metrics = cast("Mapping[str, Any]", validation.get("metrics") or {})
        retention = cast("float | None", metrics.get("retention"))
        rows.append(
            CircuitClassRow(
                str(circuit["name"]),
                len(cz),
                len(one),
                len(spam),
                *_accumulate(cz),
                *_accumulate(one),
                *_accumulate(spam),
                None if retention is None else 1 - float(retention),
            )
        )
    return rows


_SUPERSCRIPT: Final = str.maketrans("0123456789-", "⁰¹²³⁴⁵⁶⁷⁸⁹⁻")


def _num(value: float | None) -> str:
    """Tres cifras significativas con coma decimal; por debajo de 10⁻³, 1,23·10⁻⁴."""
    if value is None:
        return "no disponible"
    if value == 0 or abs(value) >= 1e-3:
        return f"{value:.3g}".replace(".", ",")
    exponent = math.floor(math.log10(abs(value)))
    mantissa = f"{value / 10**exponent:.2f}".replace(".", ",")
    return f"{mantissa}·10" + str(exponent).translate(_SUPERSCRIPT)


def _span(low: float | None, high: float | None) -> str:
    if low is None or high is None:
        return "no disponible"
    return _num(low) if low == high else f"{_num(low)} a {_num(high)}"


def class_markdown(rows: Sequence[ErrorClassRow]) -> str:
    """Tabla Markdown de :func:`error_class_rows`."""
    lines = [
        "| Clase | Magnitud | Unidad | Valor o rango | Fichero | Campos | `source` "
        "| `last_update` | Evidencia |",
        "|---|---|---|---|---|---|---|---|---|",
    ]
    for row in rows:
        fields = sorted({re.sub(r"\[\d+\]|\.\d+\.|_\d+_\d+$", _mask, f) for f in row.fields})
        magnitude = (row.magnitude + (f" ({row.note})" if row.note else "")).replace("|", "\\|")
        cells = (
            row.error_class,
            magnitude,
            row.unit,
            _span(row.low, row.high),
            f"`{row.file.split('/')[0]}`",
            "<br>".join(f"`{f}`" for f in fields) or "no disponible",
            f"`{row.source}`",
            row.last_update or "no disponible",
            f"`{row.evidence}`",
        )
        lines.append("| " + " | ".join(cells) + " |")
    return "\n".join(lines) + "\n"


def _mask(match: re.Match[str]) -> str:
    text = match.group(0)
    if text.startswith("["):
        return "[i]"
    if text.startswith("."):
        return ".{q}."
    return "_{a}_{b}"


def circuit_markdown(rows: Sequence[CircuitClassRow]) -> str:
    """Tabla Markdown de :func:`circuit_class_rows`: cada clase por separado, sin sumas."""
    lines = [
        "| Circuito | `cz` | λ `cz` | P≥1 `cz` | 1 qubit | λ 1 qubit | P≥1 1 qubit | Medidas "
        "| λ SPAM | P≥1 SPAM | Pérdida observada (`hardware_measured`) |",
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for row in rows:
        cells = (
            f"`{row.circuit}`",
            str(row.cz),
            _num(row.lambda_cz),
            _num(row.p_cz),
            str(row.single_qubit),
            _num(row.lambda_single),
            _num(row.p_single),
            str(row.measurements),
            _num(row.lambda_spam),
            _num(row.p_spam),
            _num(row.observed_loss),
        )
        lines.append("| " + " | ".join(cells) + " |")
    return "\n".join(lines) + "\n"
