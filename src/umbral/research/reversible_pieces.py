"""Piezas pequeñas de la aritmética reversible para la QPU (#135), por evaluación parcial.

Los circuitos de :mod:`umbral.research.reversible_arithmetic` valen para cualquier entrada, pero
ni el sumador modular más pequeño cabe en el límite práctico de la QPU: ``mod_add`` con p = 3
son 10 qubits y unas 400 ``cz`` tras transpilar para ``ibm_marrakesh``, y la ejecución 8 ya
perdió la señal en un circuito de 108 ``cz`` (#91). Este módulo obtiene versiones más cortas
**del mismo circuito**, sin otra construcción, quitando las puertas cuyo efecto se conoce de
antemano.

**Evaluación parcial.** Varios qubits del circuito tienen un valor clásico conocido al empezar:
las ancillas valen 0, el bit alto de un registro de n + 1 qubits vale 0 por contrato y las
constantes se cargan con ``x`` sobre ancillas. :func:`partial_evaluate` recorre las puertas
``x``/``cx``/``ccx`` llevando el conjunto K de qubits de valor conocido y su valor:

- un control conocido a 0 elimina la puerta; un control conocido a 1 se quita de la puerta
  (``ccx`` → ``cx`` → ``x``);
- si no queda ningún control desconocido, la puerta se resuelve en clásico: un objetivo
  conocido cambia de valor y uno desconocido recibe una ``x``;
- si queda algún control desconocido y el objetivo era conocido, el objetivo sale de K; si
  valía 1, se emite antes una ``x`` sobre él para que el qubit real lo valga.

**Lema.** Sea U el circuito literal y U' el plegado, con K₀ los qubits conocidos al empezar y
v₀ sus valores, y K_f, v_f los del final. Para todo estado de la base |s⟩ con s|K₀ = v₀,
U|s⟩ = U'|s⟩ en los qubits que U' conserva, y U|s⟩ restringido a K_f vale v_f.
*Demostración* (inducción sobre las puertas): el invariante es que, tras procesar las primeras
i puertas, el estado de U es el de U' en los qubits fuera de K y vale v en los de K. Las
puertas son permutaciones de la base, así que basta seguir un estado de la base. Cada regla
conserva el invariante: un control conocido a 0 hace de la puerta la identidad; uno conocido a
1 hace que la puerta actúe como la misma sin ese control; si no queda ninguno desconocido, la
puerta es una ``x`` incondicional, que actúa sobre v o se emite; si queda alguno y el objetivo
era conocido, el U' real del objetivo ya vale v (por la ``x`` emitida si valía 1) y desde ese
momento se sigue como qubit desconocido. Por linealidad, la igualdad en la base da la de los
dos circuitos en el subespacio s|K₀ = v₀. ∎

Es por tanto **la misma permutación**, no una aproximación, en el subespacio en que las ancillas
están a 0 y los bits de contrato valen lo que deben. Fuera de él (ancillas sucias) no dice nada,
igual que el circuito literal. Los tests comprueban además la igualdad de forma exhaustiva, con
:class:`~umbral.research.reversible_arithmetic.BitSimulator`, para todas las operaciones y todas
las entradas de los registros de datos con p = 3, 5 y 7.

Resultado (``FakeMarrakesh``, optimización 1, semilla 0): la duplicación modular con p = 3 baja
de 12 Toffoli y 195 ``cz`` a 6 Toffoli y 120 ``cz``, en 8 qubits. La suma modular casi no
mejora (396 → 386 ``cz``): el primer MAJ del sumador de Cuccaro mezcla en seguida la constante
cargada con los datos.

Las cadenas de bits siguen la convención de la IR: el carácter i es el bit clásico i, que mide
el qubit i del circuito plegado.

Python puro. **No es criptografía**: solo primos diminutos (UMBRAL-0008).
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from types import MappingProxyType
from typing import Final

from umbral.engines.ir import Circuit, CircuitBuilder
from umbral.research.reversible_arithmetic import (
    BuilderSink,
    OperationName,
    _apply,  # pyright: ignore[reportPrivateUsage] - mismo paquete: el generador de puertas
    expected_output,
    operation_registers,
)

__all__ = [
    "EXPERIMENT_ID",
    "FoldedOperation",
    "Gate",
    "PieceOutcomes",
    "fold_operation",
    "partial_evaluate",
    "piece_circuit",
    "piece_outcomes",
]

EXPERIMENT_ID: Final = "reversible_pieces.v1"

type Gate = tuple[str, tuple[int, ...]]
"""Puerta ``x``, ``cx`` o ``ccx`` con sus qubits (controles primero, objetivo al final)."""

_ARITY: Final = {"x": 1, "cx": 2, "ccx": 3}


def partial_evaluate(
    gates: Sequence[Gate], num_qubits: int, unknown: Sequence[int] | set[int] | frozenset[int]
) -> tuple[tuple[Gate, ...], dict[int, int]]:
    """Pliega las puertas con los valores conocidos: todo qubit fuera de ``unknown`` empieza
    conocido a 0. Devuelve las puertas que quedan y los qubits que siguen conocidos al final con
    su valor. Las reglas y el lema de equivalencia están en la documentación del módulo.

    Raises:
        ValueError: una puerta no es ``x``/``cx``/``ccx``, tiene qubits repetidos o fuera de
            rango, o ``unknown`` nombra qubits fuera de rango.
    """
    if any(not 0 <= q < num_qubits for q in unknown):
        raise ValueError(f"qubits desconocidos fuera de [0, {num_qubits})")
    known = {q: 0 for q in range(num_qubits) if q not in unknown}
    out: list[Gate] = []
    for name, qubits in gates:
        if _ARITY.get(name) != len(qubits) or len(set(qubits)) != len(qubits):
            raise ValueError(f"puerta no admitida: {name}{qubits}")
        if any(not 0 <= q < num_qubits for q in qubits):
            raise ValueError(f"puerta {name}{qubits} fuera de [0, {num_qubits})")
        *controls, target = qubits
        if any(known.get(c) == 0 for c in controls):
            continue  # un control conocido a 0: la puerta es la identidad
        live = [c for c in controls if c not in known]  # los conocidos valen 1: se quitan
        if not live:
            if target in known:
                known[target] ^= 1
            else:
                out.append(("x", (target,)))
            continue
        if target in known and known.pop(target):
            out.append(("x", (target,)))
        out.append(("cx" if len(live) == 1 else "ccx", (*live, target)))
    return tuple(out), known


@dataclass(frozen=True, slots=True)
class FoldedOperation:
    """Operación de :mod:`~umbral.research.reversible_arithmetic` plegada.

    ``circuit`` actúa sobre los qubits que conserva, renumerados: el qubit i del circuito es el
    ``qubits[i]`` del literal. ``initial`` y ``final`` son los registros de datos (en índices
    del literal) antes y después de la operación (``mod_double`` reetiqueta el suyo).
    ``known`` son los qubits del literal que siguen conocidos al final, con su valor, y
    ``literal_counts`` el recuento de puertas del circuito sin plegar.
    """

    name: OperationName
    p: int
    constant: int
    circuit: Circuit
    qubits: tuple[int, ...]
    initial: Mapping[str, tuple[int, ...]]
    final: Mapping[str, tuple[int, ...]]
    known: Mapping[int, int]
    literal_qubits: int
    literal_counts: Mapping[str, int]

    def __post_init__(self) -> None:
        for field in ("initial", "final", "known", "literal_counts"):
            object.__setattr__(self, field, MappingProxyType(dict(getattr(self, field))))

    def position(self, qubit: int) -> int:
        """Posición en el circuito plegado (y en sus cadenas medidas) de un qubit del literal.

        Raises:
            ValueError: el plegado no conserva ese qubit.
        """
        try:
            return self.qubits.index(qubit)
        except ValueError:
            raise ValueError(f"el plegado no conserva el qubit {qubit} del literal") from None


def _data_qubits(name: OperationName, n: int) -> tuple[dict[str, list[int]], set[int]]:
    """Registros de datos iniciales, reservados en orden como en el generador, y los qubits de
    valor desconocido: todos los de datos salvo el bit alto de los de n + 1 qubits."""
    registers: dict[str, list[int]] = {}
    start = 0
    for key, size in operation_registers(name, n).items():
        registers[key] = list(range(start, start + size))
        start += size
    unknown = {
        q
        for register in registers.values()
        for q in (register[:n] if len(register) == n + 1 else register)
    }
    return registers, unknown


def fold_operation(name: OperationName, p: int, constant: int = 0) -> FoldedOperation:
    """Monta la operación módulo p con el generador de la biblioteca y la pliega. Conserva los
    qubits de datos aunque ninguna puerta los toque, para medirlos todos."""
    sink = BuilderSink()
    result = _apply(name, p, constant, sink)
    initial, unknown = _data_qubits(name, p.bit_length())
    gates, known = partial_evaluate(sink.gates, result.num_qubits, unknown)
    data = {q for register in initial.values() for q in register if q in unknown}
    qubits = tuple(sorted(data | {q for _, qs in gates for q in qs}))
    index = {q: i for i, q in enumerate(qubits)}
    builder = CircuitBuilder(len(qubits), name=f"{name}_p{p}_folded")
    for gate, qs in gates:
        builder.gate(gate, *(index[q] for q in qs))
    literal_counts: dict[str, int] = {}
    for gate, _ in sink.gates:
        literal_counts[gate] = literal_counts.get(gate, 0) + 1
    return FoldedOperation(
        name,
        p,
        constant,
        builder.build(),
        qubits,
        {k: tuple(v) for k, v in initial.items()},
        dict(result.registers),
        known,
        result.num_qubits,
        literal_counts,
    )


@dataclass(frozen=True, slots=True)
class PieceOutcomes:
    """Cadenas de referencia de un circuito de pieza con unas entradas de la base.

    ``expected`` es la salida correcta con las ancillas a 0; ``identity``, la que daría un
    circuito que no hace nada (las entradas tal cual) y ``relaxation``, todo ceros, la que
    favorece la relajación T1. ``result`` son las posiciones del registro de resultado y
    ``ancillas``, las de los qubits que no son de datos; el resto son operandos que la
    operación debe dejar intactos.
    """

    expected: str
    identity: str
    relaxation: str
    result: tuple[int, ...]
    ancillas: tuple[int, ...]

    @property
    def nulls(self) -> dict[str, str]:
        """Hipótesis nulas que discriminan: las que no coinciden con la salida correcta."""
        candidates = {"identity": self.identity, "relaxation": self.relaxation}
        return {k: v for k, v in candidates.items() if v != self.expected}


_RESULT_REGISTER: Final[Mapping[str, str]] = MappingProxyType(
    {
        "add": "b",
        "mod_add": "b",
        "mod_sub": "b",
        "controlled_mod_add": "b",
        "mod_add_constant": "b",
        "mod_double": "x",
        "mod_mul": "z",
        "mod_square": "z",
        "mod_mul_constant": "z",
        "mod_inv": "z",
    }
)


def _bits(
    folded: FoldedOperation, registers: Mapping[str, Sequence[int]], values: Mapping[str, int]
) -> str:
    bits = ["0"] * len(folded.qubits)
    for key, value in values.items():
        for i, q in enumerate(registers[key]):
            bit = (value >> i) & 1
            if q in folded.qubits:
                bits[folded.position(q)] = str(bit)
            elif bit != folded.known.get(q, 0):
                raise AssertionError(f"el qubit {q}, no conservado, debería valer {bit}")
    return "".join(bits)


def piece_outcomes(folded: FoldedOperation, inputs: Mapping[str, int]) -> PieceOutcomes:
    """Cadenas de referencia con las entradas ``inputs`` (registros ausentes a 0), con la salida
    correcta tomada del oráculo clásico :func:`expected_output`.

    Raises:
        ValueError: registros desconocidos o valores que no caben.
    """
    unknown = set(inputs) - set(folded.initial)
    if unknown:
        raise ValueError(f"registros desconocidos para {folded.name}: {sorted(unknown)}")
    n = folded.p.bit_length()
    values = {key: inputs.get(key, 0) for key in folded.initial}
    for key, value in values.items():
        limit = n if len(folded.initial[key]) == n + 1 else len(folded.initial[key])
        if not 0 <= value < 1 << limit:
            raise ValueError(f"{key} = {value} no cabe en {limit} bits")
    output = expected_output(folded.name, folded.p, values, folded.constant)
    data = {q for register in folded.final.values() for q in register}
    result_register = folded.final[_RESULT_REGISTER[folded.name]]
    return PieceOutcomes(
        expected=_bits(folded, folded.final, output),
        identity=_bits(folded, folded.initial, values),
        relaxation="0" * len(folded.qubits),
        result=tuple(folded.position(q) for q in result_register if q in folded.qubits),
        ancillas=tuple(i for i, q in enumerate(folded.qubits) if q not in data),
    )


def piece_circuit(folded: FoldedOperation, inputs: Mapping[str, int], *, name: str) -> Circuit:
    """Circuito de QPU: prepara ``inputs`` con ``x``, aplica la operación plegada y mide todos
    sus qubits (el qubit i en el bit i)."""
    piece_outcomes(folded, inputs)  # valida las entradas
    width = len(folded.qubits)
    builder = CircuitBuilder(width, width, name=name)
    for key, value in inputs.items():
        for i, q in enumerate(folded.initial[key]):
            if (value >> i) & 1:
                builder.x(folded.position(q))
    builder.extend(folded.circuit)
    for q in range(width):
        builder.measure(q, q)
    return builder.build()
