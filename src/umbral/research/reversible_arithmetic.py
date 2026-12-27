"""Aritmética modular reversible escalable, sin tablas (#132, #133).

Primer bloque de la suma de puntos de Shor para el ECDLP (Roetteler, Naehrig, Svore y Lauter,
ASIACRYPT 2017, arXiv:1706.06752): suma, resta, duplicación, multiplicación, cuadrado e
inversión módulo un primo p, construidos solo con ``x``, ``cx`` y ``ccx`` (Toffoli). Al
contrario que la suma de puntos por tabla de :mod:`umbral.research.ecdlp_toy`
(``CONSTRUCTION = "table"``), el número de puertas crece de forma polinómica con n = bits de
p y ningún circuito depende de los valores de los registros: solo entran p y, en las
operaciones con constante, la constante.

**Un generador, tres destinos.** Cada operación emite sus puertas a un :class:`GateSink`:

- :class:`BuilderSink` las guarda para construir un :class:`~umbral.engines.ir.Circuit` de la
  IR, que se simula con cualquier motor;
- :class:`GateCounter` solo las cuenta, así que los recursos a 256 bits salen del mismo código
  que construye los circuitos y no de una fórmula aparte;
- :class:`BitSimulator` las aplica a un estado de la base guardado como entero de Python. Como
  todas las puertas son permutaciones de la base, esto basta para validar la aritmética contra
  el oráculo clásico (:mod:`umbral.research.arithmetic`) también a 256 bits.
- :class:`BatchSimulator` las aplica a muchos estados de la base a la vez (un carril por bit) y
  :class:`DepthCounter` mide la profundidad Toffoli (#142).

Los registros son listas de índices de qubit en orden **little-endian**: el qubit ``reg[i]``
tiene peso 2^i. Los operandos de las operaciones modulares guardan valores en ``[0, p)``; el
registro que acumula el resultado tiene n + 1 qubits y el bit alto a 0 antes y después. Las
ancillas se piden a un :class:`QubitPool`, que devuelve qubits a |0⟩ y comprueba (con el
simulador de bits) que vuelvan limpios; el total de qubits es el máximo que llega a usar.

Construcciones (todas reversibles; la inversa recorre los pasos al revés):

- **Suma de enteros**: sumador de acarreo de Cuccaro, Draper, Kutin y Moulton
  (arXiv:quant-ph/0410184), 2n Toffoli y una ancilla, con acarreo de salida opcional.
- **Suma de una constante**: la constante se carga en un registro auxiliar con ``x`` (o con
  ``cx`` desde un control) y se suma con el sumador anterior.
- **Suma modular** b ← (a + b) mod p: suma, resta de p, el bit alto decide si se vuelve a
  sumar p, y la bandera se descomputa comparando el resultado con a (Vedral, Barenco y Ekert,
  arXiv:quant-ph/9511018; Roetteler et al. 2017). 10n + 4 Toffoli.
- **Suma modular controlada**: copia c·a a un registro auxiliar con n Toffoli, suma modular y
  borra la copia. 12n + 4 Toffoli.
- **Duplicación modular** x ← 2x mod p: desplazamiento por reetiquetado (sin puertas), resta
  de p y suma controlada de p; la bandera se descomputa con la paridad, porque p es impar
  (Roetteler et al. 2017). 4n + 4 Toffoli.
- **Multiplicación modular** z ← x·y mod p, fuera de sitio, por duplicar y sumar (Horner):
  n sumas modulares controladas y n - 1 duplicaciones. 16n² + 4n - 4 Toffoli. El **cuadrado**
  es la misma construcción con y = x.
- **Multiplicación por una constante** z ← z + k·x mod p: n sumas modulares de constantes
  controladas por los bits de x. 10n² + 4n Toffoli.
- **Inversión modular** z ← z + x⁻¹ mod p: Euclides binario de Kaliski con 2n iteraciones fijas,
  r y s reducidos módulo p, y Bennett (calcular, copiar, descomputar). 122n² + 48n Toffoli.
  Es la línea base; #142 añade :func:`mod_inv_folded` (corrección plegada en el valor inicial
  de s, 112n² + 54n + 4) y :func:`mod_div` (división fusionada z ← y·x⁻¹ con dos pasadas de
  Kaliski en vez de cuatro, 128n² + 48n - 4). La opción ``kaliski="shared"`` de
  #239/#248/#250/#254/#259 usa comparadores de media cadena y la aritmética modular compacta
  en toda la pasada y en la multiplicación, y baja a 95n² + 30n, 88n² + 35n + 2 y
  100n² + 29n - 2, respectivamente.

No son las construcciones más baratas publicadas (Roetteler et al. usan sumadores sin ancillas
de Takahashi et al.; Häner et al. 2020 y Litinski 2023 reducen más): son las más simples de
validar, y su coste se compara con la literatura en #47.

Python puro y sin dependencias fuera de la IR. **No es criptografía**: nada aquí opera con
claves ni curvas reales (UMBRAL-0008); los primos de 256 bits solo sirven de módulo para
comprobar la aritmética y contar recursos.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Final, Literal, Protocol

from umbral.engines.ir import Circuit, CircuitBuilder
from umbral.research.arithmetic import is_prime, mod_inverse

__all__ = [
    "CONSTRUCTION",
    "INVERSION_DEPTH_BITS",
    "INVERSION_VARIANTS",
    "KALISKI_METHODS",
    "OPERATIONS",
    "SCALING_BITS",
    "SCALING_OPERATIONS",
    "BatchSimulator",
    "BitSimulator",
    "BuilderSink",
    "DepthCounter",
    "GateCounter",
    "GateSink",
    "InversionRow",
    "KaliskiComparisonRow",
    "KaliskiMethod",
    "Machine",
    "OperationName",
    "OperationResult",
    "QubitPool",
    "ResourceCount",
    "add",
    "add_constant",
    "build_operation",
    "controlled_mod_add",
    "count_operation",
    "evaluate_operation",
    "expected_output",
    "inversion_markdown",
    "inversion_rows",
    "kaliski_comparison_markdown",
    "kaliski_comparison_rows",
    "largest_prime_below",
    "mod_add",
    "mod_add_constant",
    "mod_div",
    "mod_double",
    "mod_inv",
    "mod_inv_folded",
    "mod_mul",
    "mod_mul_constant",
    "mod_square",
    "operation_registers",
    "scaling_markdown",
    "scaling_rows",
    "toffoli_depth",
    "toffoli_formula",
]

CONSTRUCTION: Final[Literal["arithmetic"]] = "arithmetic"
"""Frente a ``"table"`` de :mod:`umbral.research.ecdlp_toy`: circuitos de aritmética reversible
que valen para cualquier entrada y crecen de forma polinómica con los bits de p."""

KaliskiMethod = Literal["restoring", "shared"]
"""Variante de Kaliski: ``"restoring"`` (línea base: comparador de dos sumadores y aritmética
modular estándar) o ``"shared"`` (#239/#248/#250: comparadores de media cadena con complemento a
uno y aritmética modular compacta en la acumulación, la multiplicación y la suma de puntos)."""

KALISKI_METHODS: Final[tuple[KaliskiMethod, ...]] = ("restoring", "shared")

OperationName = Literal[
    "add",
    "mod_add",
    "mod_sub",
    "controlled_mod_add",
    "mod_add_constant",
    "mod_double",
    "mod_mul",
    "mod_square",
    "mod_mul_constant",
    "mod_inv",
    "mod_inv_folded",
    "mod_div",
]

OPERATIONS: Final[tuple[OperationName, ...]] = (
    "add",
    "mod_add",
    "mod_sub",
    "controlled_mod_add",
    "mod_add_constant",
    "mod_double",
    "mod_mul",
    "mod_square",
    "mod_mul_constant",
    "mod_inv",
    "mod_inv_folded",
    "mod_div",
)
"""Operaciones que :func:`build_operation`, :func:`count_operation` y
:func:`evaluate_operation` saben montar con sus registros."""


# --- Destinos de las puertas -----------------------------------------------------------------


class GateSink(Protocol):
    """Recibe las puertas de las operaciones, en orden. ``release`` avisa de que unos qubits
    vuelven al conjunto de ancillas y deben estar a |0⟩."""

    def x(self, target: int) -> None: ...

    def cx(self, control: int, target: int) -> None: ...

    def ccx(self, control1: int, control2: int, target: int) -> None: ...

    def release(self, qubits: Sequence[int]) -> None: ...


class GateCounter:
    """Cuenta las puertas por tipo sin guardarlas."""

    __slots__ = ("ccx_count", "cx_count", "x_count")

    def __init__(self) -> None:
        self.x_count = 0
        self.cx_count = 0
        self.ccx_count = 0

    def x(self, target: int) -> None:
        self.x_count += 1

    def cx(self, control: int, target: int) -> None:
        self.cx_count += 1

    def ccx(self, control1: int, control2: int, target: int) -> None:
        self.ccx_count += 1

    def release(self, qubits: Sequence[int]) -> None:
        pass

    def counts(self) -> dict[str, int]:
        """Recuento en el formato de :meth:`Circuit.count_ops`, sin las puertas ausentes."""
        raw = {"x": self.x_count, "cx": self.cx_count, "ccx": self.ccx_count}
        return {name: value for name, value in raw.items() if value}


class BuilderSink:
    """Guarda las puertas para construir un :class:`Circuit` cuando se conoce el número total
    de qubits."""

    __slots__ = ("gates",)

    def __init__(self) -> None:
        self.gates: list[tuple[str, tuple[int, ...]]] = []

    def x(self, target: int) -> None:
        self.gates.append(("x", (target,)))

    def cx(self, control: int, target: int) -> None:
        self.gates.append(("cx", (control, target)))

    def ccx(self, control1: int, control2: int, target: int) -> None:
        self.gates.append(("ccx", (control1, control2, target)))

    def release(self, qubits: Sequence[int]) -> None:
        pass

    def circuit(self, num_qubits: int, *, name: str) -> Circuit:
        builder = CircuitBuilder(num_qubits, name=name)
        for gate, qubits in self.gates:
            builder.gate(gate, *qubits)
        return builder.build()


class BitSimulator:
    """Aplica las puertas a un estado de la base: el bit q del entero ``state`` es el qubit q.

    Al liberar ancillas comprueba que estén a 0, así que una descomputación incorrecta falla en
    el punto exacto en que deja basura.
    """

    __slots__ = ("state",)

    def __init__(self, state: int = 0) -> None:
        self.state = state

    def x(self, target: int) -> None:
        self.state ^= 1 << target

    def cx(self, control: int, target: int) -> None:
        if (self.state >> control) & 1:
            self.state ^= 1 << target

    def ccx(self, control1: int, control2: int, target: int) -> None:
        if (self.state >> control1) & (self.state >> control2) & 1:
            self.state ^= 1 << target

    def release(self, qubits: Sequence[int]) -> None:
        dirty = [q for q in qubits if (self.state >> q) & 1]
        if dirty:
            raise AssertionError(f"ancillas sucias al liberarlas: {dirty}")

    def read(self, register: Sequence[int]) -> int:
        """Valor del registro (little-endian)."""
        return sum(((self.state >> q) & 1) << i for i, q in enumerate(register))

    def write(self, register: Sequence[int], value: int) -> None:
        """Escribe ``value`` en el registro, que debe estar a 0."""
        if value < 0 or value >> len(register):
            raise ValueError(f"{value} no cabe en {len(register)} qubits")
        if self.read(register):
            raise ValueError("el registro no está a 0")
        for i, q in enumerate(register):
            if (value >> i) & 1:
                self.state |= 1 << q


class BatchSimulator:
    """Aplica las puertas a muchos estados de la base a la vez (#142): el qubit q es un entero
    de Python cuyo bit k es el valor de q en el carril k. ``x``, ``cx`` y ``ccx`` son
    operaciones de bits sobre los carriles, así que una sola pasada por las puertas recorre
    todas las entradas de un primo pequeño.

    Al liberar ancillas no falla: acumula en ``dirty`` los carriles en que alguna estaba a 1.
    En esos carriles el resultado posterior no vale, porque el reparto reutiliza la ancilla
    como si estuviera a |0⟩.
    """

    __slots__ = ("dirty", "lanes", "qubits")

    def __init__(self, lanes: int) -> None:
        if lanes < 1:
            raise ValueError(f"hace falta al menos un carril; recibido {lanes}")
        self.lanes = lanes
        self.qubits: dict[int, int] = {}
        self.dirty = 0

    def x(self, target: int) -> None:
        self.qubits[target] = self.qubits.get(target, 0) ^ ((1 << self.lanes) - 1)

    def cx(self, control: int, target: int) -> None:
        self.qubits[target] = self.qubits.get(target, 0) ^ self.qubits.get(control, 0)

    def ccx(self, control1: int, control2: int, target: int) -> None:
        both = self.qubits.get(control1, 0) & self.qubits.get(control2, 0)
        self.qubits[target] = self.qubits.get(target, 0) ^ both

    def release(self, qubits: Sequence[int]) -> None:
        for q in qubits:
            self.dirty |= self.qubits.get(q, 0)

    def write(self, register: Sequence[int], values: Sequence[int]) -> None:
        """Escribe ``values[k]`` en el registro en el carril k; el registro debe estar a 0."""
        if len(values) != self.lanes:
            raise ValueError(f"hacen falta {self.lanes} valores; recibidos {len(values)}")
        if any(self.qubits.get(q, 0) for q in register):
            raise ValueError("el registro no está a 0")
        for k, value in enumerate(values):
            if value < 0 or value >> len(register):
                raise ValueError(f"{value} no cabe en {len(register)} qubits")
            for i, q in enumerate(register):
                if (value >> i) & 1:
                    self.qubits[q] = self.qubits.get(q, 0) | (1 << k)

    def read(self, register: Sequence[int]) -> list[int]:
        """Valor del registro (little-endian) en cada carril."""
        masks = [self.qubits.get(q, 0) for q in register]
        return [
            sum(((mask >> k) & 1) << i for i, mask in enumerate(masks)) for k in range(self.lanes)
        ]

    def nonzero(self, qubits: Sequence[int]) -> int:
        """Carriles en que alguno de los qubits vale 1."""
        out = 0
        for q in qubits:
            out |= self.qubits.get(q, 0)
        return out


class DepthCounter:
    """Profundidad Toffoli por orden ASAP (#142): cada ``ccx`` va una capa después de la última
    que tocó a alguno de sus tres qubits. ``x`` y ``cx`` no añaden capas pero respetan el orden:
    un ``cx`` deja sus dos qubits en la capa del más tardío. Mide el circuito tal como se genera,
    con las ancillas que reparte :class:`QubitPool`, que al reutilizarse crean dependencias que
    otro reparto evitaría."""

    __slots__ = ("depth", "layers", "toffoli")

    def __init__(self) -> None:
        self.layers: dict[int, int] = {}
        self.depth = 0
        self.toffoli = 0

    def x(self, target: int) -> None:
        pass

    def cx(self, control: int, target: int) -> None:
        layer = max(self.layers.get(control, 0), self.layers.get(target, 0))
        self.layers[control] = self.layers[target] = layer

    def ccx(self, control1: int, control2: int, target: int) -> None:
        get = self.layers.get
        layer = max(get(control1, 0), get(control2, 0), get(target, 0)) + 1
        self.layers[control1] = self.layers[control2] = self.layers[target] = layer
        self.depth = max(self.depth, layer)
        self.toffoli += 1

    def release(self, qubits: Sequence[int]) -> None:
        pass


class QubitPool:
    """Reparte qubits: primero los de datos, en orden, y luego ancillas que se reutilizan al
    liberarlas. ``num_qubits`` es el máximo usado a la vez, el ancho del circuito."""

    __slots__ = ("_free", "num_qubits")

    def __init__(self) -> None:
        self.num_qubits = 0
        self._free: list[int] = []

    def register(self, size: int) -> list[int]:
        """Qubits nuevos, nunca reutilizados: para los registros de datos."""
        start = self.num_qubits
        self.num_qubits += size
        return list(range(start, start + size))

    def borrow(self, size: int) -> list[int]:
        qubits: list[int] = []
        while self._free and len(qubits) < size:
            qubits.append(self._free.pop())
        if len(qubits) < size:
            qubits.extend(self.register(size - len(qubits)))
        return qubits

    def give_back(self, qubits: Sequence[int]) -> None:
        self._free.extend(reversed(qubits))


@dataclass(slots=True)
class Machine:
    """Un destino de puertas y un reparto de qubits: el contexto de todas las operaciones."""

    sink: GateSink
    pool: QubitPool

    def borrow(self, size: int) -> list[int]:
        return self.pool.borrow(size)

    def give_back(self, qubits: Sequence[int]) -> None:
        self.sink.release(qubits)
        self.pool.give_back(qubits)

    def gates(self, gates: Sequence[tuple[int, ...]], inverse: bool) -> None:
        """Emite una lista de puertas (1, 2 o 3 qubits: x, cx o ccx), al revés si ``inverse``:
        todas son autoinversas."""
        for gate in reversed(gates) if inverse else gates:
            if len(gate) == 1:
                self.sink.x(gate[0])
            elif len(gate) == 2:
                self.sink.cx(gate[0], gate[1])
            else:
                self.sink.ccx(gate[0], gate[1], gate[2])


Step = Callable[[bool], None]


def _run(steps: Sequence[Step], inverse: bool) -> None:
    """Ejecuta los pasos, o sus inversos en orden contrario."""
    for step in reversed(steps) if inverse else steps:
        step(inverse)


def _check_distinct(*registers: Sequence[int]) -> None:
    qubits = [q for register in registers for q in register]
    if len(set(qubits)) != len(qubits):
        raise ValueError("los registros comparten qubits")


def _prime(p: object) -> int:
    if isinstance(p, bool) or not isinstance(p, int):
        raise TypeError(f"p debe ser int; recibido {type(p).__name__}")
    if p < 3 or p % 2 == 0:
        raise ValueError(f"p debe ser un primo impar ≥ 3; recibido {p}")
    return p


def _kaliski_check(kaliski: object) -> KaliskiMethod:
    if kaliski not in KALISKI_METHODS:
        raise ValueError(f"Kaliski desconocido: {kaliski!r}; opciones: {KALISKI_METHODS}")
    return kaliski


# --- Enteros -------------------------------------------------------------------------------


def add(
    m: Machine,
    a: Sequence[int],
    b: Sequence[int],
    carry: int | None = None,
    *,
    inverse: bool = False,
) -> None:
    """b ← a + b mod 2ⁿ y, si se da ``carry``, carry ← carry ⊕ acarreo de salida.

    Sumador de Cuccaro et al. (MAJ/UMA, versión de dos CNOT por UMA): 2n Toffoli, 4n CNOT más
    uno por el acarreo, y una ancilla. Con ``inverse`` resta: b ← b - a mod 2ⁿ y el acarreo
    recibe el préstamo.
    """
    n = len(a)
    if n < 1 or len(b) != n:
        raise ValueError(f"add necesita dos registros del mismo tamaño ≥ 1: {n} y {len(b)}")
    _check_distinct(a, b, [] if carry is None else [carry])
    (c0,) = m.borrow(1)
    gates: list[tuple[int, ...]] = []
    chain = [c0, *a]  # chain[i] lleva el acarreo hacia el bit i
    for i in range(n):  # MAJ(c, b_i, a_i)
        c, bi, ai = chain[i], b[i], a[i]
        gates += [(ai, bi), (ai, c), (c, bi, ai)]
    if carry is not None:
        gates.append((a[n - 1], carry))
    for i in reversed(range(n)):  # UMA(c, b_i, a_i)
        c, bi, ai = chain[i], b[i], a[i]
        gates += [(c, bi, ai), (ai, c), (c, bi)]
    m.gates(gates, inverse)
    m.give_back([c0])


def add_constant(  # noqa: PLR0913 - registros, módulo y opciones keyword-only
    m: Machine,
    constant: int,
    b: Sequence[int],
    *,
    control: int | None = None,
    carry: int | None = None,
    inverse: bool = False,
) -> None:
    """b ← b + c·constant mod 2ⁿ, con c el qubit ``control`` (1 si no hay control).

    Carga la constante en n ancillas (``x``, o ``cx`` desde el control), suma con :func:`add`
    y la descarga. 2n Toffoli, sea cual sea la constante.
    """
    n = len(b)
    k = constant % (1 << n)
    tmp = m.borrow(n)
    load: list[tuple[int, ...]] = [
        (q,) if control is None else (control, q) for i, q in enumerate(tmp) if (k >> i) & 1
    ]
    m.gates(load, False)
    add(m, tmp, b, carry, inverse=inverse)
    m.gates(load, True)
    m.give_back(tmp)


# --- Modulares -----------------------------------------------------------------------------


def _comparator_gates(
    u: Sequence[int],
    v: Sequence[int],
    c0: int,
    middle: Sequence[tuple[int, ...]],
) -> list[tuple[int, ...]]:
    """Puertas de un comparador reversible de media cadena.

    Complementa ``v``, ejecuta la fase MAJ de un sumador de Cuccaro con ``u`` como cadena
    (dejando el acarreo de ``u + ¬v`` = ``[u > v]`` en ``u[-1]``), inserta ``middle`` y
    deshace la fase MAJ y el complemento. ``u`` y ``v`` se restauran y ``c0`` (la ancilla de
    la cadena) vuelve a 0. ``middle`` puede leer o togglear con ``u[-1]`` sin modificarlo de
    forma permanente. 2n Toffoli, n de ida y n de vuelta.
    """
    flip = [(q,) for q in v]
    maj: list[tuple[int, ...]] = []
    chain = [c0, *u]
    for i in range(len(u)):
        c, bi, ai = chain[i], v[i], u[i]
        maj += [(ai, bi), (ai, c), (c, bi, ai)]
    return [*flip, *maj, *middle, *reversed(maj), *flip]


def _comp_sub_gates(A: Sequence[int], B: Sequence[int], Z: int, k: int) -> list[tuple[int, ...]]:  # noqa: N803
    """COMP-N-SUB circuit-I de Mukhopadhyay, Gheorghiu y Krovi (arXiv:2603.18110, §3.1).

    Mapea |a>|b>|0> → |a>|b-a>|Z> si b ≥ a y |a>|b>|Z> si b < a, con 3k - 1 Toffoli y una
    ancilla Z; el bit de signo queda en Z (lo limpia quien llama). Los registros A y B se
    restauran/modifican en sitio; ``k = len(A) = len(B)``. Las puertas Toffoli con control
    negado ¬Z se escriben como X(Z) · ccx · X(Z).
    """
    gates: list[tuple[int, ...]] = []

    def add(*items: tuple[int, ...]) -> None:
        gates.extend(items)

    for i in range(k):
        add((B[i],))
    for i in range(1, k):
        add((A[i], B[i]))
    add((A[k - 1], Z))
    for i in range(k - 2, 0, -1):
        add((A[i], A[i + 1]))
    for i in range(k - 1):
        add((B[i], A[i], A[i + 1]))
    add((B[k - 1], A[k - 1], Z))
    add((Z,), (Z, A[k - 1], B[k - 1]), (Z,))
    for i in range(k - 2, -1, -1):
        add((B[i], A[i], A[i + 1]))
        add((Z,), (Z, A[i], B[i]), (Z,))
    for i in range(1, k - 1):
        add((A[i], A[i + 1]))
    for i in range(1, k):
        add((A[i], B[i]))
    for i in range(k):
        add((B[i],))
    return gates


def _mod_add_steps(m: Machine, a: Sequence[int], b: Sequence[int], p: int, flag: int) -> list[Step]:
    n = len(a)
    low, top = b[:n], b[n]
    wrap = (1 << (n + 1)) - p

    def flip_flag_if_top_clear(inv: bool) -> None:
        m.gates([(top,), (top, flag), (top,)], inv)

    return [
        lambda inv: add(m, a, low, top, inverse=inv),  # b = a + b (n + 1 bits)
        lambda inv: add_constant(m, wrap, b, inverse=inv),  # b -= p; top = [a + b < p]
        lambda inv: m.gates([(top, flag)], inv),
        lambda inv: add_constant(m, p, b, control=flag, inverse=inv),  # vuelve a sumar p
        lambda inv: add(m, a, low, top, inverse=not inv),  # top = [resultado < a]
        flip_flag_if_top_clear,  # la bandera valía [resultado ≥ a]: queda a 0
        lambda inv: add(m, a, low, top, inverse=inv),
    ]


def mod_add(  # noqa: PLR0913 - registros, módulo y opciones keyword-only
    m: Machine,
    a: Sequence[int],
    b: Sequence[int],
    p: int,
    *,
    inverse: bool = False,
    compact: bool = False,
) -> None:
    """b ← (a + b) mod p, con a (n qubits) y b (n + 1 qubits, bit alto a 0) en [0, p).

    Con ``inverse`` es la resta modular b ← (b - a) mod p. 10n + 4 Toffoli; con ``compact``
    (#248/#259) suma a con un sumador de 2n, reduce con COMP-N-SUB (3n + 2) y limpia el signo
    con el comparador de media cadena (2n): 7n + 2 Toffoli, mismos qubits y más ``x``.
    """
    _prime(p)
    n = len(a)
    if len(b) != n + 1 or p >> n:
        raise ValueError(f"mod_add necesita p < 2ⁿ, a de n qubits y b de n + 1 (n = {n})")
    _check_distinct(a, b)
    if compact:
        k = n + 1
        low = b[:n]
        const = m.borrow(k)
        (sign,) = m.borrow(1)
        load = [(q,) for i, q in enumerate(const) if (p >> i) & 1]

        def compare_toggle(inv: bool) -> None:
            (c0,) = m.borrow(1)
            gates = _comparator_gates(a, low, c0, [(a[-1],), (a[-1], sign), (a[-1],)])
            m.gates(gates, inv)
            m.give_back([c0])

        steps: list[Step] = [
            lambda inv: m.gates(load, inv),
            lambda inv: add(m, a, low, b[n], inverse=inv),
            lambda inv: m.gates(_comp_sub_gates(const, b[:k], sign, k), inv),
            compare_toggle,
            lambda inv: m.gates(load, not inv),
        ]
        _run(steps, inverse)
        m.give_back(const)
        m.give_back([sign])
        return
    (flag,) = m.borrow(1)
    _run(_mod_add_steps(m, a, b, p, flag), inverse)
    m.give_back([flag])


def mod_add_constant(  # noqa: PLR0913 - registros, módulo y opciones keyword-only
    m: Machine,
    constant: int,
    b: Sequence[int],
    p: int,
    *,
    control: int | None = None,
    inverse: bool = False,
    compact: bool = False,
) -> None:
    """b ← (b + c·constant) mod p, con c el qubit ``control`` (1 si no hay control).

    La constante, reducida módulo p, se carga en n ancillas y se usa :func:`mod_add`.
    """
    _prime(p)
    n = len(b) - 1
    k = constant % p
    tmp = m.borrow(n)
    load: list[tuple[int, ...]] = [
        (q,) if control is None else (control, q) for i, q in enumerate(tmp) if (k >> i) & 1
    ]
    m.gates(load, False)
    mod_add(m, tmp, b, p, inverse=inverse, compact=compact)
    m.gates(load, True)
    m.give_back(tmp)


def controlled_mod_add(  # noqa: PLR0913 - registros, módulo y opciones keyword-only
    m: Machine,
    control: int,
    a: Sequence[int],
    b: Sequence[int],
    p: int,
    *,
    inverse: bool = False,
    compact: bool = False,
) -> None:
    """b ← (b + c·a) mod p, con c el qubit ``control``, que puede ser uno de los de a.

    Copia c·a a n ancillas con ``ccx`` (``cx`` en el qubit que coincide con el control), suma
    modular y borra la copia. 12n + 4 Toffoli (uno menos por cada qubit compartido); con
    ``compact`` (#248), 10n + 4.
    """
    _check_distinct([control], b)
    tmp = m.borrow(len(a))
    copy: list[tuple[int, ...]] = [
        (control, t) if q == control else (control, q, t) for q, t in zip(a, tmp, strict=True)
    ]
    m.gates(copy, False)
    mod_add(m, tmp, b, p, inverse=inverse, compact=compact)
    m.gates(copy, True)
    m.give_back(tmp)


def mod_double(
    m: Machine,
    x: list[int],
    p: int,
    *,
    inverse: bool = False,
    compact: bool = False,
) -> None:
    """x ← 2x mod p en el sitio, con x de n + 1 qubits (bit alto a 0) en [0, p).

    El producto por 2 es un reetiquetado: **la lista ``x`` se rota en el sitio** (el qubit alto,
    a 0, pasa a ser el bit 0) y el que llama debe seguir usando la misma lista. Luego se resta p,
    el bit alto decide si se suma de nuevo y la bandera, que vale 1 si no hubo reducción, se
    borra con el bit 0, que vale 0 exactamente en ese caso porque p es impar. Con ``inverse``,
    x ← x/2 mod p. 4n + 4 Toffoli; con ``compact`` (#254), una resta condicional COMP-N-SUB de
    3n + 2 Toffoli con los mismos qubits y el bit de signo limpio por el bit 0 del resultado.
    """
    _prime(p)
    n = len(x) - 1
    if n < 1 or p >> n:
        raise ValueError(f"mod_double necesita p < 2ⁿ y x de n + 1 qubits (n = {n})")
    _check_distinct(x)

    def shift(inv: bool) -> None:
        x[:] = x[1:] + x[:1] if inv else x[-1:] + x[:-1]

    if compact:
        k = n + 1
        const = m.borrow(k)
        (sign,) = m.borrow(1)
        load = [(q,) for i, q in enumerate(const) if (p >> i) & 1]
        steps: list[Step] = [
            shift,
            lambda inv: m.gates(load, inv),
            lambda inv: m.gates(_comp_sub_gates(const, x[:k], sign, k), inv),
            lambda inv: m.gates([(x[0],), (x[0], sign), (x[0],)], inv),
            lambda inv: m.gates(load, not inv),
        ]
        _run(steps, inverse)
        m.give_back(const)
        m.give_back([sign])
        return

    (flag,) = m.borrow(1)
    wrap = (1 << (n + 1)) - p
    steps = [
        shift,
        lambda inv: add_constant(m, wrap, x, inverse=inv),  # x -= p; alto = [2x < p]
        lambda inv: m.gates([(x[n], flag)], inv),
        lambda inv: add_constant(m, p, x, control=flag, inverse=inv),
        lambda inv: m.gates([(x[0],), (x[0], flag), (x[0],)], inv),
    ]
    _run(steps, inverse)
    m.give_back([flag])


def mod_mul(  # noqa: PLR0913 - registros, módulo y opciones keyword-only
    m: Machine,
    x: Sequence[int],
    y: Sequence[int],
    z: list[int],
    p: int,
    *,
    inverse: bool = False,
    compact: bool = False,
) -> None:
    """z ← x·y mod p fuera de sitio, con x e y de n qubits en [0, p) y z de n + 1 a 0.

    Horner de bit alto a bit bajo: z ← 2z mod p y z ← z + y_i·x mod p. La primera duplicación
    se omite (z vale 0). Con ``inverse`` borra el producto (z ← 0). Si x e y son el mismo
    registro, es el cuadrado (:func:`mod_square`). 16n² + 4n - 4 Toffoli; con ``compact``
    (#250), 14n² + 4n - 4 y los mismos qubits.
    """
    n = len(x)
    if len(y) != n or len(z) != n + 1:
        raise ValueError(f"mod_mul necesita x, y de n qubits y z de n + 1 (n = {n})")
    _check_distinct(x, z)
    _check_distinct(y, z)
    steps: list[Step] = []
    for i in reversed(range(n)):
        if i != n - 1:
            steps.append(lambda inv: mod_double(m, z, p, inverse=inv, compact=compact))
        steps.append(
            lambda inv, c=y[i]: controlled_mod_add(m, c, x, z, p, inverse=inv, compact=compact)
        )
    _run(steps, inverse)


def mod_square(  # noqa: PLR0913 - registros, módulo y opciones keyword-only
    m: Machine,
    x: Sequence[int],
    z: list[int],
    p: int,
    *,
    inverse: bool = False,
    compact: bool = False,
) -> None:
    """z ← x² mod p fuera de sitio: :func:`mod_mul` con y = x."""
    mod_mul(m, x, x, z, p, inverse=inverse, compact=compact)


def mod_mul_constant(  # noqa: PLR0913 - registros, módulo y opciones keyword-only
    m: Machine,
    constant: int,
    x: Sequence[int],
    z: Sequence[int],
    p: int,
    *,
    inverse: bool = False,
    compact: bool = False,
) -> None:
    """z ← (z + constant·x) mod p, con x de n qubits y z de n + 1, ambos en [0, p).

    Una suma modular de la constante k·2^i mod p controlada por cada bit x_i: z puede valer
    cualquier cosa en [0, p). Con ``inverse`` resta. 10n² + 4n Toffoli; con ``compact``
    (#250), 8n² + 4n.
    """
    _prime(p)
    _check_distinct(x, z)
    k = constant % p
    terms = [(q, k * pow(2, i, p) % p) for i, q in enumerate(x)]
    steps: list[Step] = [
        lambda inv, c=q, v=v: mod_add_constant(m, v, z, p, control=c, inverse=inv, compact=compact)
        for q, v in terms
    ]
    _run(steps, inverse)


# --- Inversión modular (#133) --------------------------------------------------------------


def _cswap_gates(control: int, a: Sequence[int], b: Sequence[int]) -> list[tuple[int, ...]]:
    """Intercambio controlado de dos registros: un Toffoli y dos ``cx`` por qubit (Fredkin)."""
    gates: list[tuple[int, ...]] = []
    for qa, qb in zip(a, b, strict=True):
        gates += [(qb, qa), (control, qa, qb), (qb, qa)]
    return gates


def _kaliski_iteration(  # noqa: PLR0913, PLR0917 - cuatro registros, historia, p y variante
    m: Machine,
    u: list[int],
    v: list[int],
    r: list[int],
    s: list[int],
    history: tuple[int, int],
    p: int,
    *,
    kaliski: KaliskiMethod = "restoring",
) -> list[Step]:
    """Una iteración del Euclides binario de Kaliski, con aritmética módulo p en r y s.

    Casos (u y v nunca son pares a la vez porque mcd(u, v) = 1):

    - u par: u ← u/2, s ← 2s;
    - u impar, v par: v ← v/2, r ← 2r;
    - u, v impares, u > v: u ← (u - v)/2, r ← r + s, s ← 2s;
    - u, v impares, u ≤ v: v ← (v - u)/2, s ← s + r, r ← 2r.

    Los dos últimos de cada par son el primero con (u, s) y (v, r) intercambiados, así que se
    guardan dos bits: h = ¬(u₀ ∧ v₀) (algún par) y sw = «hay que intercambiar» (u impar y, o
    bien v par, o bien u ≤ v). Con el intercambio hecho, la iteración es siempre: si ¬h,
    u ← u - v y r ← r + s; después s ← 2s y u ← u/2 (un reetiquetado: u es par). Cuando v ya
    vale 0, u = 1 y la iteración solo duplica r, así que el número de iteraciones es fijo.
    """
    h, sw = history
    n = len(u)

    def parity(inv: bool) -> None:
        m.gates([(u[0], v[0], h), (h,)], inv)

    def swap_flag(inv: bool) -> None:
        def odd_even(inv2: bool) -> None:
            m.gates([(v[0],), (u[0], v[0], sw), (v[0],)], inv2)

        if kaliski == "shared":

            def compare(inv2: bool) -> None:
                # [u > v] por complemento a uno de v, en la fase MAJ de un solo sumador;
                # la cadena de acarreos usa una sola ancilla c0.
                (c0,) = m.borrow(1)
                gates = _comparator_gates(
                    u, v, c0, [(h,), (u[-1],), (h, u[-1], sw), (u[-1],), (h,)]
                )
                m.gates(gates, inv2)
                m.give_back([c0])

            _run([odd_even, compare], inv)
            return

        (borrow,) = m.borrow(1)
        restoring_steps: list[Step] = [
            odd_even,
            lambda inv2: add(m, u, v, borrow, inverse=not inv2),  # borrow = [v < u]
            lambda inv2: m.gates([(h,), (borrow,), (h, borrow, sw), (borrow,), (h,)], inv2),
            lambda inv2: add(m, u, v, borrow, inverse=inv2),
        ]
        _run(restoring_steps, inv)
        m.give_back([borrow])

    def swap(inv: bool) -> None:
        m.gates(_cswap_gates(sw, u, v) + _cswap_gates(sw, r[:n], s[:n]), inv)

    def subtract(inv: bool) -> None:
        tmp = m.borrow(n)
        copy = [(h,), *[(h, q, t) for q, t in zip(v, tmp, strict=True)], (h,)]
        m.gates(copy, False)
        add(m, tmp, u, inverse=not inv)
        m.gates(copy, True)
        m.give_back(tmp)

    def accumulate(inv: bool) -> None:
        m.gates([(h,)], False)
        controlled_mod_add(m, h, s[:n], r, p, inverse=inv, compact=kaliski == "shared")
        m.gates([(h,)], True)

    def halve(inv: bool) -> None:
        u[:] = u[-1:] + u[:-1] if inv else u[1:] + u[:1]

    return [
        parity,
        swap_flag,
        swap,
        subtract,
        accumulate,
        lambda inv: mod_double(m, s, p, inverse=inv, compact=kaliski == "shared"),
        halve,
        swap,
    ]


def _kaliski(
    m: Machine,
    x: Sequence[int],
    p: int,
    start: int,
    *,
    kaliski: KaliskiMethod = "restoring",
) -> tuple[list[list[int]], list[Step], list[int]]:
    """Reserva u, v, r, s y la historia, y devuelve los registros, los pasos de una pasada de
    Kaliski (carga incluida) y el registro r, que al final de la pasada vale
    -x⁻¹·2²ⁿ·start mod p (0 si x = 0).

    r y s empiezan en (0, ``start``). Las ramas solo dependen de u y v, y cada actualización de
    (r, s) es lineal módulo p (r ← r + s, s ← 2s y el intercambio), así que r es lineal en
    ``start`` (#142).
    """
    kaliski = _kaliski_check(kaliski)
    n = len(x)
    u, v = m.borrow(n), m.borrow(n)
    r, s = m.borrow(n + 1), m.borrow(n + 1)
    history = m.borrow(4 * n)
    load: list[tuple[int, ...]] = [
        *[(q,) for i, q in enumerate(u) if (p >> i) & 1],
        *[(q,) for i, q in enumerate(s[:n]) if (start >> i) & 1],
        *[(a, b) for a, b in zip(x, v, strict=True)],
    ]
    steps: list[Step] = [lambda inv: m.gates(load, inv)]
    for i in range(2 * n):
        steps += _kaliski_iteration(
            m, u, v, r, s, (history[2 * i], history[2 * i + 1]), p, kaliski=kaliski
        )
    return [history, s, r, v, u], steps, r


def _give_back_all(m: Machine, registers: Sequence[Sequence[int]]) -> None:
    for reg in registers:
        m.give_back(reg)


def _check_inv_registers(name: str, x: Sequence[int], z: Sequence[int], p: int) -> int:
    _prime(p)
    n = len(x)
    if len(z) != n + 1 or p >> n:
        raise ValueError(f"{name} necesita p < 2ⁿ, x de n qubits y z de n + 1 (n = {n})")
    _check_distinct(x, z)
    return n


def mod_inv(  # noqa: PLR0913 - registros, módulo y opciones keyword-only
    m: Machine,
    x: Sequence[int],
    z: Sequence[int],
    p: int,
    *,
    inverse: bool = False,
    kaliski: KaliskiMethod = "restoring",
) -> None:
    """z ← z + x⁻¹ mod p fuera de sitio (0 si x = 0), con x de n qubits y z de n + 1, en [0, p).

    Euclides binario de Kaliski (*IEEE Trans. Computers* 44(8), 1995), como en Roetteler et al.
    (2017) pero con r y s reducidos módulo p en cada paso: tras exactamente 2n
    iteraciones, r ≡ -x⁻¹·2²ⁿ (mod p) y la corrección es una multiplicación por la constante
    -2⁻²ⁿ mod p. Cada iteración deja dos bits de historia (4n qubits en total), así que se usa
    el esquema de Bennett: calcular, copiar el resultado a z y descomputar, y todos los
    registros auxiliares vuelven a |0⟩. Con ``inverse`` resta x⁻¹ de z.

    Es la línea base de #133; :func:`mod_inv_folded` hace lo mismo sin la multiplicación de
    corrección. :data:`KaliskiMethod` elige el comparador de cada iteración (122n² + 48n con
    ``"restoring"``; 95n² + 30n con ``"shared"``, #239/#248/#250/#254/#259).
    """
    n = _check_inv_registers("mod_inv", x, z, p)
    request = _kaliski_check(kaliski)
    compact = request == "shared"
    registers, kaliski_steps, r = _kaliski(m, x, p, 1, kaliski=request)
    correction = (-pow(2, -2 * n, p)) % p
    steps: list[Step] = [
        lambda inv: _run(kaliski_steps, inv),
        lambda inv: mod_mul_constant(m, correction, r[:n], z, p, inverse=inv, compact=compact),
        lambda inv: _run(kaliski_steps, not inv),
    ]
    _run(steps, inverse)
    _give_back_all(m, registers)


def mod_inv_folded(  # noqa: PLR0913 - registros, módulo y opciones keyword-only
    m: Machine,
    x: Sequence[int],
    z: Sequence[int],
    p: int,
    *,
    inverse: bool = False,
    kaliski: KaliskiMethod = "restoring",
) -> None:
    """z ← z + x⁻¹ mod p como :func:`mod_inv`, con la corrección plegada en el valor inicial
    de s (#142).

    Como r es lineal en el valor inicial de s, empezar con s = -2⁻²ⁿ mod p en vez de 1 deja
    r = x⁻¹ al final de la pasada, y la multiplicación por la constante se sustituye por una
    suma modular z ← z + r. 112n² + 54n + 4 Toffoli, 12n + 6 qubits; con
    ``kaliski="shared"`` (#239/#248/#250/#254/#259), 88n² + 35n + 2 y los mismos qubits.
    """
    n = _check_inv_registers("mod_inv_folded", x, z, p)
    request = _kaliski_check(kaliski)
    compact = request == "shared"
    registers, kaliski_steps, r = _kaliski(m, x, p, (-pow(2, -2 * n, p)) % p, kaliski=request)
    steps: list[Step] = [
        lambda inv: _run(kaliski_steps, inv),
        lambda inv: mod_add(m, r[:n], z, p, inverse=inv, compact=compact),
        lambda inv: _run(kaliski_steps, not inv),
    ]
    _run(steps, inverse)
    _give_back_all(m, registers)


def mod_div(  # noqa: PLR0913 - registros, módulo y opciones keyword-only
    m: Machine,
    x: Sequence[int],
    y: Sequence[int],
    z: list[int],
    p: int,
    *,
    inverse: bool = False,
    kaliski: KaliskiMethod = "restoring",
) -> None:
    """z ← y·x⁻¹ mod p fuera de sitio (0 si x = 0), con x e y de n qubits en [0, p) y z de
    n + 1 a 0: división fusionada (#142).

    Una pasada de Kaliski con la corrección plegada deja r = x⁻¹, :func:`mod_mul` escribe y·r
    en z y la pasada inversa borra r y la historia. Ahorra la copia de Bennett y la segunda
    inversión de «invertir, multiplicar, desinvertir»: dos pasadas en vez de cuatro.
    Con ``inverse`` borra z si vale y/x. 128n² + 48n - 4 Toffoli; con ``kaliski="shared"``
    (#239/#248/#250/#254/#259), 100n² + 29n - 2 y los mismos qubits.
    """
    n = len(x)
    if len(y) != n:
        raise ValueError(f"mod_div necesita x e y de n qubits (n = {n})")
    _check_inv_registers("mod_div", x, z, p)
    _check_distinct(y, z)
    request = _kaliski_check(kaliski)
    compact = request == "shared"
    registers, kaliski_steps, r = _kaliski(m, x, p, (-pow(2, -2 * n, p)) % p, kaliski=request)
    steps: list[Step] = [
        lambda inv: _run(kaliski_steps, inv),
        lambda inv: mod_mul(m, y, r[:n], z, p, inverse=inv, compact=compact),
        lambda inv: _run(kaliski_steps, not inv),
    ]
    _run(steps, inverse)
    _give_back_all(m, registers)


# --- Operaciones completas: registros, circuito, recuento y evaluación ----------------------


@dataclass(frozen=True, slots=True)
class OperationResult:
    """Registros de una operación tras montarla, en su orden final (``mod_double`` reetiqueta
    el suyo), y número total de qubits con ancillas."""

    registers: Mapping[str, tuple[int, ...]]
    num_qubits: int


@dataclass(frozen=True, slots=True)
class ResourceCount:
    """Recuento exacto de una operación módulo p: qubits (datos + máximo de ancillas a la vez)
    y puertas por tipo. Toffoli y qubits solo dependen de n; ``x`` y ``cx`` también de los bits
    de p y de la constante."""

    operation: str
    field_bits: int
    qubits: int
    toffoli: int
    cx: int
    x: int


def operation_registers(name: OperationName, n: int) -> dict[str, int]:  # noqa: PLR0911
    """Tamaño de cada registro de datos de la operación, en el orden en que se reservan."""
    match name:
        case "add":
            return {"a": n, "b": n}
        case "mod_add" | "mod_sub":
            return {"a": n, "b": n + 1}
        case "mod_add_constant":
            return {"b": n + 1}
        case "controlled_mod_add":
            return {"control": 1, "a": n, "b": n + 1}
        case "mod_double":
            return {"x": n + 1}
        case "mod_mul":
            return {"x": n, "y": n, "z": n + 1}
        case "mod_square":
            return {"x": n, "z": n + 1}
        case "mod_mul_constant" | "mod_inv" | "mod_inv_folded":
            return {"x": n, "z": n + 1}
        case "mod_div":
            return {"x": n, "y": n, "z": n + 1}
    raise ValueError(f"operación desconocida: {name!r}")


def _apply(  # noqa: PLR0912, PLR0913, PLR0917 - operación, opciones explícitas
    name: OperationName,
    p: int,
    constant: int,
    sink: GateSink,
    kaliski: KaliskiMethod = "restoring",
    compact: bool = False,
) -> OperationResult:
    _prime(p)
    _kaliski_check(kaliski)
    if name not in OPERATIONS:
        raise ValueError(f"operación desconocida: {name!r}; opciones: {OPERATIONS}")
    inversions = ("mod_inv", "mod_inv_folded", "mod_div")
    if compact and name in inversions:
        raise ValueError("compact no se combina con variantes de inversión; usa kaliski='shared'")
    n = p.bit_length()
    m = Machine(sink, QubitPool())
    regs = {key: m.pool.register(size) for key, size in operation_registers(name, n).items()}
    match name:
        case "add":
            add(m, regs["a"], regs["b"])
        case "mod_add":
            mod_add(m, regs["a"], regs["b"], p, compact=compact)
        case "mod_sub":
            mod_add(m, regs["a"], regs["b"], p, inverse=True, compact=compact)
        case "controlled_mod_add":
            controlled_mod_add(m, regs["control"][0], regs["a"], regs["b"], p, compact=compact)
        case "mod_add_constant":
            mod_add_constant(m, constant, regs["b"], p, compact=compact)
        case "mod_double":
            mod_double(m, regs["x"], p, compact=compact)
        case "mod_mul":
            mod_mul(m, regs["x"], regs["y"], regs["z"], p, compact=compact)
        case "mod_square":
            mod_square(m, regs["x"], regs["z"], p, compact=compact)
        case "mod_mul_constant":
            mod_mul_constant(m, constant, regs["x"], regs["z"], p, compact=compact)
        case "mod_inv":
            mod_inv(m, regs["x"], regs["z"], p, kaliski=kaliski)
        case "mod_inv_folded":
            mod_inv_folded(m, regs["x"], regs["z"], p, kaliski=kaliski)
        case "mod_div":
            mod_div(m, regs["x"], regs["y"], regs["z"], p, kaliski=kaliski)
    return OperationResult({k: tuple(v) for k, v in regs.items()}, m.pool.num_qubits)


def build_operation(
    name: OperationName,
    p: int,
    constant: int = 0,
    *,
    kaliski: KaliskiMethod = "restoring",
    compact: bool = False,
) -> tuple[Circuit, OperationResult]:
    """Circuito de la IR de la operación módulo p y sus registros (sin medidas)."""
    sink = BuilderSink()
    result = _apply(name, p, constant, sink, kaliski, compact)
    return sink.circuit(result.num_qubits, name=f"{name}_p{p}"), result


def count_operation(
    name: OperationName,
    p: int,
    constant: int = 0,
    *,
    kaliski: KaliskiMethod = "restoring",
    compact: bool = False,
) -> ResourceCount:
    """Recuento exacto de la operación módulo p, del mismo generador que construye el circuito
    pero sin guardar las puertas: vale para p de 256 bits."""
    counter = GateCounter()
    result = _apply(name, p, constant, counter, kaliski, compact)
    return ResourceCount(
        name,
        p.bit_length(),
        result.num_qubits,
        counter.ccx_count,
        counter.cx_count,
        counter.x_count,
    )


def toffoli_depth(
    name: OperationName,
    p: int,
    constant: int = 0,
    *,
    kaliski: KaliskiMethod = "restoring",
    compact: bool = False,
) -> int:
    """Profundidad Toffoli de la operación módulo p con :class:`DepthCounter` (#142)."""
    counter = DepthCounter()
    _apply(name, p, constant, counter, kaliski, compact)
    return counter.depth


def toffoli_formula(
    name: OperationName,
    n: int,
    kaliski: KaliskiMethod = "restoring",
    compact: bool = False,
) -> int:
    """Toffoli de la operación en función de n = bits de p, en forma cerrada. Los tests la
    comparan con :func:`count_operation`."""
    _kaliski_check(kaliski)
    if compact and name in ("mod_inv", "mod_inv_folded", "mod_div"):
        raise ValueError("compact no se combina con variantes de inversión; usa kaliski='shared'")
    formulas: dict[str, int] = {
        "add": 2 * n,
        "mod_add": 10 * n + 4,
        "mod_sub": 10 * n + 4,
        "mod_add_constant": 10 * n + 4,
        "controlled_mod_add": 12 * n + 4,
        "mod_double": 4 * n + 4,
        "mod_mul": 16 * n * n + 4 * n - 4,
        "mod_square": 16 * n * n + 2 * n - 4,
        "mod_mul_constant": 10 * n * n + 4 * n,
        "mod_inv": 122 * n * n + 48 * n,
        "mod_inv_folded": 112 * n * n + 54 * n + 4,
        "mod_div": 128 * n * n + 48 * n - 4,
    }
    if compact:
        formulas.update(
            {
                "mod_add": 7 * n + 2,
                "mod_sub": 7 * n + 2,
                "mod_add_constant": 7 * n + 2,
                "controlled_mod_add": 9 * n + 2,
                "mod_double": 3 * n + 2,
                "mod_mul": 12 * n * n + n - 2,
                "mod_square": 12 * n * n - n - 2,
                "mod_mul_constant": 7 * n * n + 2 * n,
            }
        )
    if kaliski == "shared":
        formulas.update(
            {
                "mod_inv": 95 * n * n + 30 * n,
                "mod_inv_folded": 88 * n * n + 35 * n + 2,
                "mod_div": 100 * n * n + 29 * n - 2,
            }
        )
    if name not in formulas:
        raise ValueError(f"operación desconocida: {name!r}")
    return formulas[name]


def expected_output(
    name: OperationName, p: int, inputs: Mapping[str, int], constant: int = 0
) -> dict[str, int]:
    """Valores finales de los registros según el oráculo clásico."""
    n = p.bit_length()
    out = dict(inputs)
    match name:
        case "add":
            out["b"] = (inputs["a"] + inputs["b"]) % (1 << n)
        case "mod_add":
            out["b"] = (inputs["a"] + inputs["b"]) % p
        case "mod_sub":
            out["b"] = (inputs["b"] - inputs["a"]) % p
        case "controlled_mod_add":
            out["b"] = (inputs["b"] + inputs["control"] * inputs["a"]) % p
        case "mod_add_constant":
            out["b"] = (inputs["b"] + constant) % p
        case "mod_double":
            out["x"] = 2 * inputs["x"] % p
        case "mod_mul":
            out["z"] = inputs["x"] * inputs["y"] % p
        case "mod_square":
            out["z"] = inputs["x"] * inputs["x"] % p
        case "mod_mul_constant":
            out["z"] = (inputs["z"] + constant * inputs["x"]) % p
        case "mod_inv" | "mod_inv_folded":
            inv = mod_inverse(inputs["x"], p) if inputs["x"] % p else 0
            out["z"] = (inputs.get("z", 0) + inv) % p
        case "mod_div":
            inv = mod_inverse(inputs["x"], p) if inputs["x"] % p else 0
            out["z"] = inputs["y"] * inv % p
    return out


def evaluate_operation(  # noqa: PLR0913 - operación, opciones explícitas
    name: OperationName,
    p: int,
    inputs: Mapping[str, int],
    constant: int = 0,
    *,
    kaliski: KaliskiMethod = "restoring",
    compact: bool = False,
) -> dict[str, int]:
    """Aplica la operación a un estado de la base con :class:`BitSimulator` y devuelve los
    valores finales de los registros de datos.

    Los registros que no aparecen en ``inputs`` empiezan a 0. Falla con ``AssertionError`` si
    alguna ancilla queda sucia.
    """
    # Primero se monta para conocer los registros y luego se simula sobre el estado inicial.
    sizes = operation_registers(name, p.bit_length())
    unknown = set(inputs) - set(sizes)
    if unknown:
        raise ValueError(f"registros desconocidos para {name}: {sorted(unknown)}")
    pool = QubitPool()
    initial = {key: pool.register(size) for key, size in sizes.items()}
    sim = BitSimulator()
    for key, value in inputs.items():
        sim.write(initial[key], value)
    result = _apply(name, p, constant, sim, kaliski, compact)
    total = result.num_qubits
    data = {q for reg in result.registers.values() for q in reg}
    leftover = [q for q in range(total) if q not in data and (sim.state >> q) & 1]
    if leftover:
        raise AssertionError(f"ancillas sucias al final: {leftover}")
    return {key: sim.read(reg) for key, reg in result.registers.items()}


# --- Escalado hasta 256 bits ---------------------------------------------------------------

SCALING_BITS: Final = (4, 8, 16, 32, 64, 128, 256)
"""Tamaños de la tabla de escalado de ``docs/research/reversible-arithmetic.md``."""

SCALING_OPERATIONS: Final[tuple[OperationName, ...]] = (
    "mod_add",
    "controlled_mod_add",
    "mod_double",
    "mod_mul",
    "mod_square",
    "mod_mul_constant",
    "mod_inv",
)

_LARGE_PRIME_OFFSETS: Final = {128: 159, 256: 189}
"""2^n - δ es el mayor primo menor que 2^n para n = 128 y 256 (tabla «Primes just less than a
power of two» de The Prime Pages; los tests lo comprueban con Miller-Rabin)."""


def largest_prime_below(bits: int) -> int:
    """Mayor primo menor que 2^bits: el módulo de cada fila de la tabla de escalado. Exacto
    hasta 81 bits con :func:`umbral.research.arithmetic.is_prime`; para 128 y 256 bits usa los
    valores publicados."""
    if bits in _LARGE_PRIME_OFFSETS:
        return (1 << bits) - _LARGE_PRIME_OFFSETS[bits]
    if not 2 <= bits <= 81:
        raise ValueError(f"largest_prime_below admite 2 ≤ bits ≤ 81, 128 o 256; recibido {bits}")
    candidate = (1 << bits) - 1
    while not is_prime(candidate):
        candidate -= 2
    return candidate


def scaling_rows(
    bits: Sequence[int] = SCALING_BITS,
    operations: Sequence[OperationName] = SCALING_OPERATIONS,
) -> list[ResourceCount]:
    """Recuentos exactos de cada operación módulo el mayor primo de cada tamaño (clase
    ``simulated``: salen del generador de los circuitos, no de una fórmula). Las constantes de
    ``mod_mul_constant`` son p - 2 (todos los bits a 1 salvo uno)."""
    rows: list[ResourceCount] = []
    for n in bits:
        p = largest_prime_below(n)
        rows.extend(count_operation(op, p, constant=p - 2) for op in operations)
    return rows


def scaling_markdown(rows: Sequence[ResourceCount]) -> str:
    """Tabla Markdown de qubits y Toffoli por operación y tamaño."""
    operations = list(dict.fromkeys(row.operation for row in rows))
    by_key = {(row.field_bits, row.operation): row for row in rows}
    sizes = sorted({row.field_bits for row in rows})
    header = "| n | " + " | ".join(f"`{op}`" for op in operations) + " |"
    lines = [header, "|---:|" + "---:|" * len(operations)]
    for n in sizes:
        cells = [
            f"{by_key[n, op].qubits} q · {by_key[n, op].toffoli:,} T".replace(",", " ")
            for op in operations
        ]
        lines.append(f"| {n} | " + " | ".join(cells) + " |")
    return "\n".join(lines)


# --- Variantes de la inversión (#142) --------------------------------------------------------

INVERSION_VARIANTS: Final[tuple[OperationName, ...]] = ("mod_inv", "mod_inv_folded", "mod_div")
"""Línea base (#133), corrección plegada y división fusionada."""

INVERSION_DEPTH_BITS: Final = (8, 16, 32)
"""Tamaños de la tabla de variantes, con la profundidad medida (a 64 bits ya tarda segundos)."""


@dataclass(frozen=True, slots=True)
class InversionRow:
    """Recuento y profundidad Toffoli de una variante de la inversión módulo el mayor primo de
    n bits."""

    operation: str
    field_bits: int
    qubits: int
    toffoli: int
    toffoli_depth: int


def inversion_rows(bits: Sequence[int] = INVERSION_DEPTH_BITS) -> list[InversionRow]:
    rows: list[InversionRow] = []
    for n in bits:
        p = largest_prime_below(n)
        for op in INVERSION_VARIANTS:
            count = count_operation(op, p)
            rows.append(InversionRow(op, n, count.qubits, count.toffoli, toffoli_depth(op, p)))
    return rows


def inversion_markdown(rows: Sequence[InversionRow]) -> str:
    lines = [
        "| n | Variante | Qubits | Toffoli | Profundidad Toffoli | Profundidad / Toffoli |",
        "|---:|---|---:|---:|---:|---:|",
    ]
    for r in rows:
        ratio = f"{r.toffoli_depth / r.toffoli:.2f}".replace(".", ",")
        toffoli, depth = (f"{v:,}".replace(",", " ") for v in (r.toffoli, r.toffoli_depth))
        lines.append(
            f"| {r.field_bits} | `{r.operation}` | {r.qubits} | {toffoli} | {depth} | {ratio} |"
        )
    return "\n".join(lines)


# --- Comparador de Kaliski compartido (#239) -------------------------------------------------

KALISKI_COMPARISON_BITS: Final = (8, 16, 32)
"""Tamaños de la comparación entre el comparador de línea base y el compartido."""


@dataclass(frozen=True, slots=True)
class KaliskiComparisonRow:
    """Recuentos exactos de una variante de inversión con uno de los dos comparadores de Kaliski."""

    operation: str
    field_bits: int
    kaliski: KaliskiMethod
    qubits: int
    toffoli: int
    cx: int
    x: int
    toffoli_depth: int


def kaliski_comparison_rows(
    bits: Sequence[int] = KALISKI_COMPARISON_BITS,
) -> list[KaliskiComparisonRow]:
    """Filas comparativas de #239: mismas variantes y primos que la tabla de variantes."""
    rows: list[KaliskiComparisonRow] = []
    for n in bits:
        p = largest_prime_below(n)
        for op in INVERSION_VARIANTS:
            for method in KALISKI_METHODS:
                count = count_operation(op, p, kaliski=method)
                rows.append(
                    KaliskiComparisonRow(
                        op,
                        n,
                        method,
                        count.qubits,
                        count.toffoli,
                        count.cx,
                        count.x,
                        toffoli_depth(op, p, kaliski=method),
                    )
                )
    return rows


def kaliski_comparison_markdown(rows: Sequence[KaliskiComparisonRow]) -> str:
    lines = [
        "| n | Variante | Kaliski | Qubits | Toffoli | CX | X | Profundidad Toffoli |",
        "|---:|---|---|---:|---:|---:|---:|---:|",
    ]
    for r in rows:
        counts = (f"{v:,}".replace(",", " ") for v in (r.toffoli, r.cx, r.x, r.toffoli_depth))
        toffoli, cx, x, depth = counts
        lines.append(
            f"| {r.field_bits} | `{r.operation}` | `{r.kaliski}` | {r.qubits} | "
            f"{toffoli} | {cx} | {x} | {depth} |"
        )
    return "\n".join(lines)
