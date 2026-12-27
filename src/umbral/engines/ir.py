"""IR mínima de circuitos de UMBRAL (#29, UMBRAL-0011).

Representación propia, inmutable e independiente de cualquier motor. Los experimentos
(``umbral.research``) construyen circuitos en esta IR y cada adaptador la traduce a su motor.
Para interoperar existe la exportación e importación OpenQASM 2/3 en :mod:`umbral.engines.qasm`.

Convenciones:

- Qubits y bits clásicos se numeran desde 0.
- En puertas controladas, los **controles van primero** y el objetivo al final (``cx c, t``;
  ``mcx c0, c1, …, t``), como en OpenQASM.
- Las matrices y los vectores de estado son **big-endian**: el qubit 0 es el bit más
  significativo del índice (igual que ``EngineOutput`` en ``umbral.core.contracts``).
- Los ángulos están en radianes. ``U(θ, φ, λ)`` y ``P(λ)`` siguen la definición de OpenQASM 3.

Este módulo solo usa stdlib; el cálculo de unitarios (NumPy) vive en
:mod:`umbral.engines.unitary`.
"""

from __future__ import annotations

import math
from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import Final

__all__ = [
    "GATES",
    "Barrier",
    "Circuit",
    "CircuitBuilder",
    "Delay",
    "GateSpec",
    "Measure",
    "Operation",
    "Reset",
]


@dataclass(frozen=True, slots=True)
class GateSpec:
    """Firma de una puerta: número de qubits (``None`` = variable, mínimo ``min_qubits``) y de
    parámetros, y si es de Clifford (útil para elegir motores de estabilizadores)."""

    name: str
    num_qubits: int | None
    num_params: int
    clifford: bool = False
    min_qubits: int = 1


def _spec(name: str, qubits: int | None, params: int = 0, *, clifford: bool = False) -> GateSpec:
    return GateSpec(name, qubits, params, clifford, min_qubits=2 if qubits is None else qubits)


GATES: Final[dict[str, GateSpec]] = {
    spec.name: spec
    for spec in (
        # 1 qubit
        _spec("id", 1, clifford=True),
        _spec("x", 1, clifford=True),
        _spec("y", 1, clifford=True),
        _spec("z", 1, clifford=True),
        _spec("h", 1, clifford=True),
        _spec("s", 1, clifford=True),
        _spec("sdg", 1, clifford=True),
        _spec("sx", 1, clifford=True),
        _spec("t", 1),
        _spec("tdg", 1),
        _spec("rx", 1, 1),
        _spec("ry", 1, 1),
        _spec("rz", 1, 1),
        _spec("p", 1, 1),
        _spec("u", 1, 3),
        # 2 qubits
        _spec("cx", 2, clifford=True),
        _spec("cy", 2, clifford=True),
        _spec("cz", 2, clifford=True),
        _spec("swap", 2, clifford=True),
        _spec("cp", 2, 1),
        _spec("rzz", 2, 1),
        # 3 qubits
        _spec("ccx", 3),
        _spec("cswap", 3),
        # n qubits: n-1 controles + objetivo
        _spec("mcx", None),
        _spec("mcz", None),
    )
}
"""Conjunto de puertas de la IR. Basta para los circuitos de M4: GHZ, QFT/QPE y Shor pequeño
(H, CP, SWAP, CCX, MCX), Grover (H, X, MCZ), códigos de repetición/superficie (Clifford +
medida + reset) y aritmética modular reversible (X, CX, CCX, MCX)."""


@dataclass(frozen=True, slots=True)
class Operation:
    """Aplicación de una puerta unitaria a qubits concretos."""

    gate: str
    qubits: tuple[int, ...]
    params: tuple[float, ...] = ()

    def __post_init__(self) -> None:
        spec = GATES.get(self.gate)
        if spec is None:
            raise ValueError(f"puerta desconocida: {self.gate!r}")
        n = len(self.qubits)
        if spec.num_qubits is not None and n != spec.num_qubits:
            raise ValueError(f"{self.gate} actúa sobre {spec.num_qubits} qubits, no {n}")
        if n < spec.min_qubits:
            raise ValueError(f"{self.gate} necesita al menos {spec.min_qubits} qubits")
        if len(set(self.qubits)) != n:
            raise ValueError(f"{self.gate}: qubits repetidos {self.qubits}")
        if any(q < 0 for q in self.qubits):
            raise ValueError(f"{self.gate}: índices de qubit negativos")
        if len(self.params) != spec.num_params:
            raise ValueError(
                f"{self.gate} lleva {spec.num_params} parámetros, no {len(self.params)}"
            )
        object.__setattr__(self, "params", tuple(float(p) for p in self.params))
        if any(not math.isfinite(p) for p in self.params):
            raise ValueError(f"{self.gate}: parámetros no finitos")


@dataclass(frozen=True, slots=True)
class Measure:
    """Medida en la base computacional de ``qubit`` hacia el bit clásico ``clbit``."""

    qubit: int
    clbit: int

    def __post_init__(self) -> None:
        if self.qubit < 0 or self.clbit < 0:
            raise ValueError("Measure: índices negativos")


@dataclass(frozen=True, slots=True)
class Reset:
    """Reinicia ``qubit`` a ``|0⟩`` (no unitario)."""

    qubit: int

    def __post_init__(self) -> None:
        if self.qubit < 0:
            raise ValueError("Reset: índice negativo")


@dataclass(frozen=True, slots=True)
class Barrier:
    """Barrera lógica sobre uno o más qubits: impide optimizaciones entre sus lados."""

    qubits: tuple[int, ...]

    def __post_init__(self) -> None:
        object.__setattr__(self, "qubits", tuple(self.qubits))
        if not self.qubits:
            raise ValueError("Barrier necesita al menos un qubit")
        if len(set(self.qubits)) != len(self.qubits):
            raise ValueError(f"Barrier: qubits repetidos {self.qubits}")
        if any(q < 0 for q in self.qubits):
            raise ValueError(f"Barrier: índices de qubit negativos {self.qubits}")


@dataclass(frozen=True, slots=True)
class Delay:
    """Espera explícita de ``duration_s`` segundos sobre un qubit (sin puerta)."""

    qubit: int
    duration_s: float

    def __post_init__(self) -> None:
        if self.qubit < 0:
            raise ValueError("Delay: índice negativo")
        if isinstance(self.duration_s, bool) or not math.isfinite(self.duration_s):
            raise ValueError(f"Delay: duración no finita {self.duration_s!r}")
        if self.duration_s <= 0.0:
            raise ValueError("Delay: duration_s debe ser > 0")
        object.__setattr__(self, "duration_s", float(self.duration_s))


type Instruction = Operation | Measure | Reset | Barrier | Delay


def _instruction_qubits(ins: Instruction) -> tuple[int, ...]:
    if isinstance(ins, Operation | Barrier):
        return ins.qubits
    return (ins.qubit,)


@dataclass(frozen=True, slots=True)
class Circuit:
    """Circuito inmutable. Satisface el Protocol ``umbral.core.contracts.Circuit``."""

    num_qubits: int
    instructions: tuple[Instruction, ...] = ()
    num_clbits: int = 0
    name: str = field(default="circuit")

    def __post_init__(self) -> None:
        if self.num_qubits < 1:
            raise ValueError("Circuit.num_qubits debe ser >= 1")
        if self.num_clbits < 0:
            raise ValueError("Circuit.num_clbits no puede ser negativo")
        object.__setattr__(self, "instructions", tuple(self.instructions))
        for ins in self.instructions:
            qubits = _instruction_qubits(ins)
            if any(q >= self.num_qubits for q in qubits):
                raise ValueError(f"{ins}: qubit fuera de rango (num_qubits={self.num_qubits})")
            if isinstance(ins, Measure) and ins.clbit >= self.num_clbits:
                raise ValueError(
                    f"{ins}: bit clásico fuera de rango (num_clbits={self.num_clbits})"
                )

    @property
    def operations(self) -> tuple[Operation, ...]:
        """Solo las puertas unitarias, en orden."""
        return tuple(i for i in self.instructions if isinstance(i, Operation))

    @property
    def is_unitary(self) -> bool:
        """``True`` si no hay medidas ni resets (barreras y esperas son identidad ideal)."""
        return all(isinstance(i, Operation | Barrier | Delay) for i in self.instructions)

    @property
    def is_clifford(self) -> bool:
        """``True`` si todas las puertas son de Clifford (simulable con estabilizadores)."""
        return all(GATES[op.gate].clifford for op in self.operations)

    def depth(self) -> int:
        """Profundidad contando cada instrucción como una capa sobre sus qubits."""
        level = [0] * self.num_qubits
        for ins in self.instructions:
            qubits = _instruction_qubits(ins)
            layer = max(level[q] for q in qubits) + 1
            for q in qubits:
                level[q] = layer
        return max(level)

    def count_ops(self) -> dict[str, int]:
        counts: dict[str, int] = {}
        for ins in self.instructions:
            key = ins.gate if isinstance(ins, Operation) else type(ins).__name__.lower()
            counts[key] = counts.get(key, 0) + 1
        return counts


class CircuitBuilder:
    """Constructor mutable y encadenable; :meth:`build` devuelve un :class:`Circuit` inmutable.

    Ejemplo::

        ghz = CircuitBuilder(3, name="ghz").h(0).cx(0, 1).cx(1, 2).build()
    """

    def __init__(self, num_qubits: int, num_clbits: int = 0, *, name: str = "circuit") -> None:
        self.num_qubits = num_qubits
        self.num_clbits = num_clbits
        self.name = name
        self._instructions: list[Instruction] = []

    def gate(self, name: str, *qubits: int, params: Iterable[float] = ()) -> CircuitBuilder:
        self._instructions.append(Operation(name, tuple(qubits), tuple(params)))
        return self

    def h(self, q: int) -> CircuitBuilder:
        return self.gate("h", q)

    def x(self, q: int) -> CircuitBuilder:
        return self.gate("x", q)

    def z(self, q: int) -> CircuitBuilder:
        return self.gate("z", q)

    def cx(self, control: int, target: int) -> CircuitBuilder:
        return self.gate("cx", control, target)

    def cp(self, theta: float, control: int, target: int) -> CircuitBuilder:
        return self.gate("cp", control, target, params=(theta,))

    def swap(self, a: int, b: int) -> CircuitBuilder:
        return self.gate("swap", a, b)

    def mcx(self, controls: Iterable[int], target: int) -> CircuitBuilder:
        return self.gate("mcx", *controls, target)

    def mcz(self, qubits: Iterable[int]) -> CircuitBuilder:
        return self.gate("mcz", *qubits)

    def measure(self, qubit: int, clbit: int) -> CircuitBuilder:
        self._instructions.append(Measure(qubit, clbit))
        return self

    def reset(self, qubit: int) -> CircuitBuilder:
        self._instructions.append(Reset(qubit))
        return self

    def barrier(self, *qubits: int) -> CircuitBuilder:
        self._instructions.append(Barrier(tuple(qubits)))
        return self

    def delay(self, qubit: int, duration_s: float) -> CircuitBuilder:
        self._instructions.append(Delay(qubit, duration_s))
        return self

    def extend(self, circuit: Circuit) -> CircuitBuilder:
        """Añade las instrucciones de otro circuito con el mismo número de qubits o menos."""
        self._instructions.extend(circuit.instructions)
        return self

    def build(self) -> Circuit:
        return Circuit(self.num_qubits, tuple(self._instructions), self.num_clbits, self.name)
