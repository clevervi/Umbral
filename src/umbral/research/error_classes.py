"""Clases de error de una ejecución en QPU, con la procedencia de cada cifra (#140, P2a).

Lee dos registros publicados, la predicción con ruido (``noise_prediction.v1``) y la ejecución
(``hardware_run``), y tabula por clase (dos qubits, un qubit, SPAM y reposo) las magnitudes que
IBM publica y sus conversiones, sin mezclarlas:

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

Límites deliberados: no hay reparto en porcentaje, ni suma de λ entre clases, ni cociente con la
pérdida observada, ni resta para aislar la ``cz`` sin la capa de un qubit, ni λ de reposo por
circuito (exigiría programar el circuito en el tiempo: es el presupuesto D2, que no se
implementa). Ningún otro módulo de ``umbral`` debe importar este. Solo usa la biblioteca
estándar; una cifra ausente es ``None`` («no disponible»), nunca 0.
"""

from __future__ import annotations

import math
import re
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Final, Literal, cast

__all__ = [
    "PREDICTION_FILE",
    "RUN_FILE",
    "CircuitClassRow",
    "ErrorClassRow",
    "channel_error",
    "circuit_class_rows",
    "circuit_markdown",
    "class_markdown",
    "count_operations",
    "error_class_rows",
    "resolve",
    "twirled_idle_error",
]

RUN_FILE: Final = "hardware-runs/hardware-run-01a263c6-5dd3-7470-b48e-7f4a01393b9a.json"
"""Ejecución 7 (``qft_qpe``, 24 circuitos, ``ibm_marrakesh``), relativa a ``docs/research``."""

PREDICTION_FILE: Final = (
    "noise-predictions/noise-prediction-01a263a9-6970-722b-a322-74f4b44626d9.json"
)
"""Predicción con ruido de la ejecución 7, relativa a ``docs/research``."""

ErrorClass = Literal["dos qubits", "un qubit", "SPAM", "reposo"]
Evidence = Literal["published", "estimated", "hardware_measured"]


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


def twirled_idle_error(t: float, t1: float, t2: float) -> float:
    """Error de proceso p_X + p_Y + p_Z del twirl de Pauli de un reposo de duración ``t`` con
    T1 y T2 (eco): p_X = p_Y = (1 - e^(-t/T1))/4, p_Z = (1 - e^(-t/T2))/2 - p_X."""
    if t < 0 or t1 <= 0 or t2 <= 0 or t2 > 2 * t1:
        raise ValueError("se necesita t ≥ 0, T1 > 0 y 0 < T2 ≤ 2·T1")
    p_xy = -math.expm1(-t / t1) / 4
    p_z = -math.expm1(-t / t2) / 2 - p_xy
    return 2 * p_xy + p_z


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


_OP: Final = re.compile(r"^\s*(?:\w+\[\d+\]\s*=\s*)?(\w+)(?:\([^)]*\))?\s+([^;]+);")


def count_operations(transpiled_qasm3: str) -> Counter[tuple[str, tuple[int, ...]]]:
    """Recuento de operaciones por nombre y qubits físicos de un QASM 3 transpilado
    (``cz $a, $b;``, ``sx $q;``, ``c[0] = measure $q;``)."""
    counts: Counter[tuple[str, tuple[int, ...]]] = Counter()
    for line in transpiled_qasm3.splitlines():
        match = _OP.match(line)
        if match is None or match.group(1) in {"OPENQASM", "include", "bit", "qubit"}:
            continue
        qubits = tuple(int(q) for q in re.findall(r"\$(\d+)", match.group(2)))
        if qubits:
            counts[match.group(1), qubits] += 1
    return counts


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
