"""Selección determinista de backend y layout por calibración (#99).

Puntúa localmente layouts candidatos en los backends físicos operativos usando la calibración
publicada (T1, T2, error de lectura y errores/duraciones de puertas) y la transpilación con nivel
de optimización 3, sin enviar jobs ni gastar cuota de QPU.

Fórmula (``fidelity_product.v1``): para un circuito transpilado con operaciones sobre qubits
físicos y medidas finales, la puntuación es el producto de cuatro factores en ``[0, 1]``::

    score = F_2q * F_1q * F_ro * F_coh

- ``F_2q``: producto de ``1 - e_g`` sobre cada puerta de dos qubits del circuito transpilado.
- ``F_1q``: producto de ``1 - e_g`` sobre cada puerta de un qubit (``rz`` virtual tiene error 0).
- ``F_ro``: producto de ``1 - e_ro(q)`` sobre cada medida del circuito.
- ``F_coh``: producto sobre los qubits activos de la fidelidad media de relajación térmica
  ``1/2 + (1/6) exp(-T / T1) + (1/3) exp(-T / T2_eff)`` con ``T2_eff = min(T2, 2 T1)`` y ``T``
  la duración crítica (ASAP) del circuito transpilado.

Si falta algún dato de calibración necesario para un candidato, ese candidato se descarta con el
motivo explícito en lugar de inventar error nulo. Los empates se resuelven de forma determinista
por ``(-round(score, 12), two_qubit_gates, depth, backend, layout)``, sin usar la longitud de
cola. Solo stdlib y el IR de UMBRAL: no importa Qiskit ni el SDK de IBM.
"""

from __future__ import annotations

import math
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Final, cast

from umbral.core.contracts import JSONValue
from umbral.core.hardware import (
    BackendDescriptor,
    BackendSelectionError,
    CompiledCircuit,
    ProviderError,
    QPUProvider,
)
from umbral.engines.ir import Circuit

__all__ = [
    "MAX_CANDIDATES_PER_BACKEND",
    "SELECTION_METHOD",
    "FidelityFactors",
    "LayoutCandidate",
    "SelectionOutcome",
    "candidate_layouts",
    "parse_physical_qasm3",
    "score_compiled_circuit",
    "select_backend_and_layout",
    "subset_calibration",
]

SELECTION_METHOD: Final = "fidelity_product.v1"
MAX_CANDIDATES_PER_BACKEND: Final = 5
_SEED_COHERENCE_TIME_S: Final = 1e-6
_FALLBACK_1Q_LENGTH_S: Final = 36e-9
_FALLBACK_2Q_LENGTH_S: Final = 68e-9
_SYMMETRIC_2Q_GATES: Final = frozenset({"cz", "rzz"})
_PREFERRED_2Q_ORDER: Final = ("cz", "ecr", "cx")
_IGNORED_OPS: Final = frozenset({"barrier", "delay", "reset"})

_MEASURE_ASSIGN = re.compile(r"^\s*[A-Za-z_][A-Za-z0-9_]*\[\d+\]\s*=\s*measure\s+\$(\d+)\s*;\s*$")
_MEASURE_ARROW = re.compile(r"^\s*measure\s+\$(\d+)\s*->\s*[A-Za-z_][A-Za-z0-9_]*\[\d+\]\s*;\s*$")
_GATE_LINE = re.compile(
    r"^\s*([A-Za-z_][A-Za-z0-9_]*)\s*(?:\(.*\))?\s+(\$\d+(?:\s*,\s*\$\d+)*)\s*;\s*$"
)
_QUBIT_REF = re.compile(r"\$(\d+)")


@dataclass(frozen=True, slots=True)
class FidelityFactors:
    """Factores de fidelidad del producto ``fidelity_product.v1``."""

    two_qubit: float
    single_qubit: float
    readout: float
    coherence: float

    @property
    def score(self) -> float:
        return self.two_qubit * self.single_qubit * self.readout * self.coherence

    def to_dict(self) -> dict[str, JSONValue]:
        return {
            "two_qubit": self.two_qubit,
            "single_qubit": self.single_qubit,
            "readout": self.readout,
            "coherence": self.coherence,
        }


@dataclass(frozen=True, slots=True)
class LayoutCandidate:
    """Candidato evaluado (elegido o descartado) durante la selección por calibración."""

    backend: str
    layout: tuple[int, ...] | None
    final_layout: tuple[int, ...] | None
    score: float | None
    depth: int | None
    two_qubit_gates: int | None
    factors: FidelityFactors | None
    calibration_last_update: str | None
    reason: str | None = None

    def to_chosen_dict(self) -> dict[str, JSONValue]:
        if (
            self.layout is None
            or self.final_layout is None
            or self.score is None
            or self.depth is None
            or self.two_qubit_gates is None
            or self.factors is None
        ):
            raise ValueError("un candidato elegido debe tener layout, puntuación y factores")
        return {
            "backend": self.backend,
            "layout": list(self.layout),
            "final_layout": list(self.final_layout),
            "score": self.score,
            "depth": self.depth,
            "two_qubit_gates": self.two_qubit_gates,
            "factors": self.factors.to_dict(),
            "calibration_last_update": self.calibration_last_update,
        }

    def to_discarded_dict(self) -> dict[str, JSONValue]:
        return {
            "backend": self.backend,
            "layout": None if self.layout is None else list(self.layout),
            "final_layout": None if self.final_layout is None else list(self.final_layout),
            "score": self.score,
            "depth": self.depth,
            "two_qubit_gates": self.two_qubit_gates,
            "factors": None if self.factors is None else self.factors.to_dict(),
            "calibration_last_update": self.calibration_last_update,
            "reason": self.reason or "descartado",
        }


@dataclass(frozen=True, slots=True)
class SelectionOutcome:
    """Resultado completo de la selección de backend y layout para un lote de circuitos."""

    backend: BackendDescriptor
    initial_layout: tuple[int, ...]
    reference_index: int
    reference_circuit: str
    reference_compiled: CompiledCircuit
    calibration: Mapping[str, JSONValue]
    chosen: LayoutCandidate
    discarded: tuple[LayoutCandidate, ...]
    optimization_level: int

    def to_dict(self) -> dict[str, JSONValue]:
        return {
            "method": SELECTION_METHOD,
            "optimization_level": self.optimization_level,
            "reference_circuit": self.reference_circuit,
            "chosen": self.chosen.to_chosen_dict(),
            "discarded": [item.to_discarded_dict() for item in self.discarded],
        }


# --- Lectura de QASM 3 físico y puntuación ------------------------------------------------------


def parse_physical_qasm3(
    qasm3: str,
) -> tuple[tuple[tuple[str, tuple[int, ...]], ...], tuple[int, ...]]:
    """Extrae puertas ``(nombre, (q0, ...))`` y qubits medidos de un QASM 3 físico (``$n``)."""
    ops: list[tuple[str, tuple[int, ...]]] = []
    measured: list[int] = []
    for raw in qasm3.splitlines():
        line = raw.split("//", 1)[0].strip()
        if not line:
            continue
        match = _MEASURE_ASSIGN.match(line) or _MEASURE_ARROW.match(line)
        if match:
            measured.append(int(match.group(1)))
            continue
        gate_match = _GATE_LINE.match(line)
        if not gate_match:
            continue
        name = gate_match.group(1)
        if name in _IGNORED_OPS:
            continue
        qubits = tuple(int(q) for q in _QUBIT_REF.findall(gate_match.group(2)))
        ops.append((name, qubits))
    return tuple(ops), tuple(measured)


def _finite_float(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, int | float):
        return None
    number = float(value)
    return number if math.isfinite(number) else None


def _readout_error(entry: Mapping[str, Any]) -> float | None:
    symmetric = _finite_float(entry.get("readout_error"))
    if symmetric is not None:
        return symmetric
    p10 = _finite_float(entry.get("prob_meas1_prep0"))
    p01 = _finite_float(entry.get("prob_meas0_prep1"))
    if p10 is not None and p01 is not None:
        return 0.5 * (p10 + p01)
    return None


def _coherence_fidelity(duration_s: float, t1_s: float, t2_s: float) -> float:
    """Fidelidad media de estado bajo relajación térmica (T1, T2) durante ``duration_s``."""
    if duration_s <= 0.0:
        return 1.0
    t2_eff = min(t2_s, 2.0 * t1_s)
    return (
        0.5
        + (1.0 / 6.0) * math.exp(-duration_s / t1_s)
        + (1.0 / 3.0) * math.exp(-duration_s / t2_eff)
    )


def _gate_table(
    calibration: Mapping[str, Any],
) -> dict[tuple[str, tuple[int, ...]], Mapping[str, Any]]:
    table: dict[tuple[str, tuple[int, ...]], Mapping[str, Any]] = {}
    for raw in cast("list[Any]", calibration.get("gates") or []):
        if not isinstance(raw, Mapping):
            continue
        gate = cast("Mapping[str, Any]", raw)
        qubits = tuple(int(q) for q in cast("list[int]", gate["qubits"]))
        table[(str(gate["gate"]), qubits)] = gate
    return table


def _lookup_gate(
    table: Mapping[tuple[str, tuple[int, ...]], Mapping[str, Any]],
    name: str,
    qubits: tuple[int, ...],
) -> tuple[float, float]:
    entry = table.get((name, qubits))
    if entry is None and len(qubits) == 2 and name in _SYMMETRIC_2Q_GATES:
        entry = table.get((name, (qubits[1], qubits[0])))
    if entry is None:
        if name == "rz" and len(qubits) == 1:
            return 0.0, 0.0
        raise ValueError(f"falta la calibración de {name} en {list(qubits)}")
    raw_error = entry.get("error")
    error = _finite_float(raw_error)
    if error is None:
        if raw_error is None and name == "rz" and len(qubits) == 1:
            error = 0.0
        else:
            raise ValueError(f"falta el error de {name} en {list(qubits)}")
    if not 0.0 <= error <= 1.0:
        raise ValueError(f"falta el error de {name} en {list(qubits)}")
    length = _finite_float(entry.get("length_s"))
    if length is not None and length >= 0.0:
        duration_s = length
    elif name == "rz":
        duration_s = 0.0
    else:
        duration_s = _FALLBACK_2Q_LENGTH_S if len(qubits) >= 2 else _FALLBACK_1Q_LENGTH_S
    return error, duration_s


def _qubit_coherence_params(
    qubit_table: Mapping[str, Any], active: Sequence[int]
) -> dict[int, tuple[float, float]]:
    params: dict[int, tuple[float, float]] = {}
    for q in active:
        raw_entry = qubit_table.get(str(q))
        if not isinstance(raw_entry, Mapping):
            raise ValueError(f"falta la calibración del qubit {q}")
        entry = cast("Mapping[str, Any]", raw_entry)
        t1, t2 = _finite_float(entry.get("t1_s")), _finite_float(entry.get("t2_s"))
        if t1 is None or t2 is None or t1 <= 0.0 or t2 <= 0.0:
            raise ValueError(f"falta T1 o T2 positivos del qubit {q}")
        params[q] = (t1, t2)
    return params


def score_compiled_circuit(
    compiled: CompiledCircuit, calibration: Mapping[str, Any]
) -> tuple[FidelityFactors, int]:
    """Puntúa un circuito compilado por producto de fidelidades con ``calibration``.

    Returns:
        ``(factors, two_qubit_gates)``.

    Raises:
        ValueError: si el circuito no tiene medidas ni puertas o falta calibración de un qubit o
            de una puerta usada.
    """
    ops, measured = parse_physical_qasm3(compiled.transpiled_qasm3)
    active = sorted({q for _, qs in ops for q in qs} | set(measured))
    if not active:
        raise ValueError("el circuito transpilado no usa qubits físicos")
    qubit_table = cast("Mapping[str, Any]", calibration.get("qubits") or {})
    coherence_params = _qubit_coherence_params(qubit_table, active)

    readout = 1.0
    for q in measured:
        entry = cast("Mapping[str, Any]", qubit_table[str(q)])
        err = _readout_error(entry)
        if err is None or not 0.0 <= err <= 1.0:
            raise ValueError(f"falta el error de lectura del qubit {q}")
        readout *= 1.0 - err

    gates = _gate_table(calibration)
    two_qubit = 1.0
    single_qubit = 1.0
    two_qubit_count = 0
    timeline: dict[int, float] = dict.fromkeys(active, 0.0)
    for name, qubits in ops:
        error, length_s = _lookup_gate(gates, name, qubits)
        if len(qubits) >= 2:
            two_qubit *= 1.0 - error
            two_qubit_count += 1
        else:
            single_qubit *= 1.0 - error
        end = max(timeline[q] for q in qubits) + length_s
        for q in qubits:
            timeline[q] = end

    duration_s = max(timeline.values(), default=0.0)
    coherence = 1.0
    for q in active:
        t1_s, t2_s = coherence_params[q]
        coherence *= _coherence_fidelity(duration_s, t1_s, t2_s)

    return FidelityFactors(two_qubit, single_qubit, readout, coherence), two_qubit_count


# --- Generación determinista de layouts candidatos ----------------------------------------------


def _calibrated_graph(
    calibration: Mapping[str, Any],
) -> tuple[dict[int, float], dict[int, dict[int, float]]]:
    """Calidad por qubit y grafo no dirigido de puertas de dos qubits calibradas."""
    qubit_table = cast("Mapping[str, Any]", calibration.get("qubits") or {})
    qubit_quality: dict[int, float] = {}
    for key, raw in qubit_table.items():
        if not isinstance(raw, Mapping):
            continue
        entry = cast("Mapping[str, Any]", raw)
        t1, t2 = _finite_float(entry.get("t1_s")), _finite_float(entry.get("t2_s"))
        ro = _readout_error(entry)
        if t1 is None or t2 is None or ro is None or t1 <= 0.0 or t2 <= 0.0 or not 0.0 <= ro < 1.0:
            continue
        q = int(key)
        qubit_quality[q] = (1.0 - ro) * _coherence_fidelity(_SEED_COHERENCE_TIME_S, t1, t2)

    edge_by_gate: dict[tuple[int, int], dict[str, list[float]]] = {}
    for raw in cast("list[Any]", calibration.get("gates") or []):
        if not isinstance(raw, Mapping):
            continue
        gate = cast("Mapping[str, Any]", raw)
        qubits = cast("list[int]", gate.get("qubits") or [])
        err = _finite_float(gate.get("error"))
        if len(qubits) != 2 or err is None or not 0.0 <= err < 1.0:
            continue
        u, v = int(qubits[0]), int(qubits[1])
        if u not in qubit_quality or v not in qubit_quality or u == v:
            continue
        edge = (u, v) if u < v else (v, u)
        edge_by_gate.setdefault(edge, {}).setdefault(str(gate["gate"]), []).append(err)

    adj: dict[int, dict[int, float]] = {q: {} for q in qubit_quality}
    for (u, v), by_name in edge_by_gate.items():
        chosen_name = next((g for g in _PREFERRED_2Q_ORDER if g in by_name), sorted(by_name)[0])
        fidelity = 1.0 - max(by_name[chosen_name])
        adj[u][v] = fidelity
        adj[v][u] = fidelity
    return qubit_quality, adj


def _logical_order(circuit: Circuit) -> tuple[list[int], dict[int, set[int]]]:
    """Orden BFS de qubits lógicos según sus interacciones de dos o más qubits."""
    n = circuit.num_qubits
    logical_adj: dict[int, set[int]] = {q: set() for q in range(n)}
    for op in circuit.operations:
        if len(op.qubits) >= 2:
            for i, a in enumerate(op.qubits):
                for b in op.qubits[i + 1 :]:
                    logical_adj[a].add(b)
                    logical_adj[b].add(a)
    max_deg = max((len(nbs) for nbs in logical_adj.values()), default=0)
    order: list[int] = []
    seen: set[int] = set()
    while len(order) < n:
        remaining = [q for q in range(n) if q not in seen]
        if max_deg <= 2:
            start = min(remaining, key=lambda q: (len(logical_adj[q]), q))
        else:
            start = max(remaining, key=lambda q: (len(logical_adj[q]), -q))
        queue = [start]
        seen.add(start)
        while queue:
            cur = queue.pop(0)
            order.append(cur)
            for nxt in sorted(logical_adj[cur]):
                if nxt not in seen:
                    seen.add(nxt)
                    queue.append(nxt)
    return order, logical_adj


def _grow_layout(
    seed: int,
    order: Sequence[int],
    logical_adj: Mapping[int, set[int]],
    qubit_quality: Mapping[int, float],
    adj: Mapping[int, Mapping[int, float]],
) -> tuple[int, ...] | None:
    """Construye un layout físico conectado desde ``seed`` siguiendo el grafo del circuito."""
    mapping: dict[int, int] = {order[0]: seed}
    used: set[int] = {seed}
    for logical in order[1:]:
        placed_neighbors = [mapping[nb] for nb in logical_adj[logical] if nb in mapping]
        frontier = {u for p in used for u in adj[p] if u not in used}
        if not frontier:
            return None

        def _rank(phys: int, targets: list[int] = placed_neighbors) -> tuple[int, float, int]:
            direct = [adj[phys][t] for t in targets if t in adj[phys]]
            edge_score = (
                math.prod(direct) if direct else max(adj[phys][p] for p in used if p in adj[phys])
            )
            return (len(direct), qubit_quality[phys] * edge_score, -phys)

        best = max(frontier, key=_rank)
        mapping[logical] = best
        used.add(best)
    return tuple(mapping[i] for i in range(len(order)))


def _pick_diverse(grown: Sequence[tuple[int, ...]], limit: int) -> tuple[tuple[int, ...], ...]:
    """Prioriza regiones disjuntas, luego conjuntos distintos y por último orientaciones."""
    chosen: list[tuple[int, ...]] = []
    occupied: set[int] = set()
    used_sets: set[frozenset[int]] = set()
    for layout in grown:
        if len(chosen) < limit and occupied.isdisjoint(layout):
            chosen.append(layout)
            occupied.update(layout)
            used_sets.add(frozenset(layout))
    for layout in grown:
        qset = frozenset(layout)
        if len(chosen) < limit and qset not in used_sets:
            chosen.append(layout)
            used_sets.add(qset)
    for layout in grown:
        if len(chosen) < limit and layout not in chosen:
            chosen.append(layout)
    return tuple(chosen)


def candidate_layouts(
    circuit: Circuit,
    calibration: Mapping[str, Any],
    *,
    limit: int = MAX_CANDIDATES_PER_BACKEND,
) -> tuple[tuple[int, ...], ...]:
    """Hasta ``limit`` layouts físicos conectados ordenados por calidad local de calibración.

    Prioriza regiones disjuntas del procesador para explorar distintas zonas del chip y completa
    hasta ``limit`` con subconjuntos u orientaciones distintas si hacen falta. Determinista dada la
    calibración.
    """
    if limit < 1:
        return ()
    qubit_quality, adj = _calibrated_graph(calibration)
    width = circuit.num_qubits
    if len(qubit_quality) < width:
        return ()
    order, logical_adj = _logical_order(circuit)

    needed_deg = len(logical_adj[order[0]])
    max_phys_deg = max((len(nbs) for nbs in adj.values()), default=0)
    target_deg = min(needed_deg, max_phys_deg)

    def _seed_score(q: int) -> tuple[int, float, int]:
        edge_best = 1.0 if needed_deg == 0 else max(adj[q].values(), default=0.0)
        return (1 if len(adj[q]) >= target_deg else 0, qubit_quality[q] * edge_best, -q)

    seeds = sorted(
        (q for q in qubit_quality if width == 1 or adj[q]),
        key=_seed_score,
        reverse=True,
    )
    grown: list[tuple[int, ...]] = []
    seen_layouts: set[tuple[int, ...]] = set()
    for seed in seeds:
        layout = _grow_layout(seed, order, logical_adj, qubit_quality, adj)
        if layout is None or layout in seen_layouts:
            continue
        seen_layouts.add(layout)
        grown.append(layout)
    return _pick_diverse(grown, limit)


def subset_calibration(
    full_calibration: Mapping[str, Any], qubits: Sequence[int]
) -> dict[str, JSONValue]:
    """Recorta una calibración completa a ``qubits`` y a las puertas entre ellos."""
    selected = sorted({int(q) for q in qubits})
    selected_set = set(selected)
    raw_qubits = cast("Mapping[str, Any]", full_calibration.get("qubits") or {})
    missing = [q for q in selected if str(q) not in raw_qubits]
    if missing:
        raise ValueError(f"la calibración no incluye los qubits {missing}")
    gates = [
        cast("JSONValue", gate)
        for gate in cast("list[Any]", full_calibration.get("gates") or [])
        if isinstance(gate, Mapping)
        and set(cast("list[int]", cast("Mapping[str, Any]", gate)["qubits"])) <= selected_set
    ]
    return {
        "source": cast("JSONValue", full_calibration["source"]),
        "last_update": cast("JSONValue", full_calibration.get("last_update")),
        "qubits": {str(q): cast("JSONValue", dict(raw_qubits[str(q)])) for q in selected},
        "gates": gates,
    }


# --- Orquestación de la selección ---------------------------------------------------------------


def _reference_index(circuits: Sequence[Circuit]) -> int:
    return sorted(
        range(len(circuits)),
        key=lambda i: (-circuits[i].num_qubits, -len(circuits[i].operations), i),
    )[0]


def _target_backends(
    provider: QPUProvider,
    backends: Sequence[BackendDescriptor],
    backend_name: str | None,
    widest: int,
) -> list[BackendDescriptor]:
    if not backends:
        raise BackendSelectionError(
            provider.name, f"no hay backends físicos operativos con al menos {widest} qubits"
        )
    if backend_name is None:
        return sorted(backends, key=lambda b: b.name)
    for backend in backends:
        if backend.name == backend_name:
            return [backend]
    available = ", ".join(b.name for b in backends)
    raise BackendSelectionError(
        provider.name, f"{backend_name} no es un backend físico operativo; disponibles: {available}"
    )


@dataclass(frozen=True, slots=True)
class _Evaluated:
    backend: BackendDescriptor
    compiled: CompiledCircuit
    calibration: Mapping[str, JSONValue]
    candidate: LayoutCandidate


def _evaluate_backend(
    provider: QPUProvider,
    backend: BackendDescriptor,
    circuit: Circuit,
    *,
    require_initial: bool,
    max_candidates: int,
) -> tuple[list[_Evaluated], list[LayoutCandidate]]:
    scored: list[_Evaluated] = []
    rejected: list[LayoutCandidate] = []
    try:
        calibration = provider.noise_calibration(backend, range(backend.num_qubits))
    except ProviderError as exc:
        rejected.append(
            LayoutCandidate(
                backend=backend.name,
                layout=None,
                final_layout=None,
                score=None,
                depth=None,
                two_qubit_gates=None,
                factors=None,
                calibration_last_update=None,
                reason=str(exc),
            )
        )
        return scored, rejected

    last_update = cast("str | None", calibration.get("last_update"))
    plans: list[tuple[int, ...] | None] = [
        *candidate_layouts(circuit, calibration, limit=max_candidates),
        None,
    ]
    seen_layouts: set[tuple[int, ...]] = set()
    for requested in plans:
        try:
            compiled = provider.compile(circuit, backend, requested)
        except (ProviderError, BackendSelectionError) as exc:
            rejected.append(
                LayoutCandidate(
                    backend=backend.name,
                    layout=requested,
                    final_layout=None,
                    score=None,
                    depth=None,
                    two_qubit_gates=None,
                    factors=None,
                    calibration_last_update=last_update,
                    reason=f"falló la transpilación: {exc}",
                )
            )
            continue
        if require_initial and not compiled.initial_layout:
            raise ProviderError(
                provider.name, "el proveedor no informa el layout inicial: no se puede compartir"
            )
        effective = compiled.initial_layout or compiled.layout
        if effective in seen_layouts:
            continue
        seen_layouts.add(effective)
        try:
            factors, two_qubit_gates = score_compiled_circuit(compiled, calibration)
        except ValueError as exc:
            rejected.append(
                LayoutCandidate(
                    backend=backend.name,
                    layout=effective,
                    final_layout=compiled.layout,
                    score=None,
                    depth=compiled.depth,
                    two_qubit_gates=None,
                    factors=None,
                    calibration_last_update=last_update,
                    reason=f"calibración incompleta: {exc}",
                )
            )
            continue
        scored.append(
            _Evaluated(
                backend=backend,
                compiled=compiled,
                calibration=calibration,
                candidate=LayoutCandidate(
                    backend=backend.name,
                    layout=effective,
                    final_layout=compiled.layout,
                    score=factors.score,
                    depth=compiled.depth,
                    two_qubit_gates=two_qubit_gates,
                    factors=factors,
                    calibration_last_update=last_update,
                ),
            )
        )
    return scored, rejected


def _rank_key(item: _Evaluated) -> tuple[float, int, int, str, tuple[int, ...]]:
    c = item.candidate
    if c.score is None or c.two_qubit_gates is None or c.depth is None or c.layout is None:
        raise ValueError("candidato sin puntuación completa")
    return (-round(c.score, 12), c.two_qubit_gates, c.depth, c.backend, c.layout)


def select_backend_and_layout(  # noqa: PLR0913 - parámetros explícitos y keyword-only
    provider: QPUProvider,
    backends: Sequence[BackendDescriptor],
    circuits: Sequence[Circuit],
    *,
    backend_name: str | None = None,
    optimization_level: int = 3,
    max_candidates: int = MAX_CANDIDATES_PER_BACKEND,
    reference_index: int | None = None,
) -> SelectionOutcome:
    """Elige backend y layout inicial compartido maximizando el producto de fidelidades.

    Evalúa hasta ``max_candidates`` layouts candidatos guiados por calibración más el layout por
    defecto del transpilador en cada backend operativo (o solo en ``backend_name`` si se pide),
    sin enviar jobs ni gastar cuota. Si ``reference_index`` no es ``None``, ese circuito del lote
    fija el layout; si no, se elige el más ancho y con más operaciones.
    """
    if reference_index is not None and not 0 <= reference_index < len(circuits):
        raise ValueError(
            f"reference_index={reference_index} fuera del lote de {len(circuits)} circuitos"
        )
    ref_index = _reference_index(circuits) if reference_index is None else reference_index
    ref_circuit = circuits[ref_index]
    targets = _target_backends(provider, backends, backend_name, ref_circuit.num_qubits)
    scored: list[_Evaluated] = []
    rejected: list[LayoutCandidate] = []
    for backend in targets:
        ok, bad = _evaluate_backend(
            provider,
            backend,
            ref_circuit,
            require_initial=len(circuits) > 1,
            max_candidates=max_candidates,
        )
        scored.extend(ok)
        rejected.extend(bad)

    if not scored:
        reasons = "; ".join(dict.fromkeys(r.reason or "sin datos" for r in rejected))
        raise ProviderError(
            provider.name,
            f"ningún backend operativo publica calibración utilizable ({reasons})",
        )

    ranked = sorted(scored, key=_rank_key)
    winner = ranked[0]
    best_rounded = round(winner.candidate.score or 0.0, 12)
    discarded_scored = [
        LayoutCandidate(
            backend=item.candidate.backend,
            layout=item.candidate.layout,
            final_layout=item.candidate.final_layout,
            score=item.candidate.score,
            depth=item.candidate.depth,
            two_qubit_gates=item.candidate.two_qubit_gates,
            factors=item.candidate.factors,
            calibration_last_update=item.candidate.calibration_last_update,
            reason=(
                "menor puntuación"
                if round(item.candidate.score or 0.0, 12) < best_rounded
                else "desempate"
            ),
        )
        for item in ranked[1:]
    ]
    discarded_rejected = sorted(rejected, key=lambda c: (c.backend, c.layout or ()))
    return SelectionOutcome(
        backend=winner.backend,
        initial_layout=winner.compiled.initial_layout,
        reference_index=ref_index,
        reference_circuit=ref_circuit.name,
        reference_compiled=winner.compiled,
        calibration=winner.calibration,
        chosen=winner.candidate,
        discarded=(*discarded_scored, *discarded_rejected),
        optimization_level=optimization_level,
    )
