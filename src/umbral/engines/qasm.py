"""Exportación e importación OpenQASM 2.0 y 3 del subconjunto que usa la IR (#29, UMBRAL-0011).

No es un parser general de OpenQASM: lee lo que :func:`to_qasm2` y :func:`to_qasm3` escriben y
programas equivalentes (un registro cuántico y uno clásico, puertas del conjunto de la IR,
``measure``, ``reset``, ``barrier`` y ``delay``; ``delay`` solo se exporta a OpenQASM 3 porque
OpenQASM 2 no lo tiene). Los ángulos se escriben con ``repr`` de
float para que la ida y vuelta sea exacta; al leer se aceptan expresiones con ``pi``.
"""

from __future__ import annotations

import ast
import math
import re
from collections.abc import Callable

from umbral.engines.ir import (
    GATES,
    Barrier,
    Circuit,
    Delay,
    Instruction,
    Measure,
    Operation,
    Reset,
)

__all__ = ["QasmError", "from_qasm", "to_qasm2", "to_qasm3"]


class QasmError(ValueError):
    """Programa OpenQASM fuera del subconjunto soportado o mal formado."""


# Nombre IR -> nombre en qelib1.inc (OpenQASM 2.0).
_QASM2_NAMES = {"p": "u1", "cp": "cu1", "u": "u3"}
# mcx por número de qubits en OpenQASM 2.0: c3x y c4x son del qelib1.inc de Qiskit
# (``qasm2.LEGACY_CUSTOM_INSTRUCTIONS``), no del de Cross et al. (2017).
_QASM2_MCX = {2: "cx", 3: "ccx", 4: "c3x", 5: "c4x"}
# Nombre IR -> nombre en stdgates.inc (OpenQASM 3); "u" es la puerta U nativa.
_QASM3_NAMES = {"u": "U"}
_RZZ3 = "gate rzz(theta) a, b { cx a, b; rz(theta) b; cx a, b; }"


def _fmt(x: float) -> str:
    return repr(float(x))


def _args(op: Operation) -> str:
    return "(" + ", ".join(_fmt(p) for p in op.params) + ")" if op.params else ""


def _qargs(qubits: tuple[int, ...]) -> str:
    return ", ".join(f"q[{q}]" for q in qubits)


def to_qasm2(circuit: Circuit) -> str:
    """OpenQASM 2.0 con ``qelib1.inc``. ``mcx`` solo hasta 4 controles (``cx``, ``ccx`` y
    ``c3x``/``c4x`` del qelib1.inc de Qiskit, que lee ``qasm2.LEGACY_CUSTOM_INSTRUCTIONS``) y
    ``mcz`` solo como ``cz``."""
    lines = ["OPENQASM 2.0;", 'include "qelib1.inc";', f"qreg q[{circuit.num_qubits}];"]
    if circuit.num_clbits:
        lines.append(f"creg c[{circuit.num_clbits}];")
    for ins in circuit.instructions:
        if isinstance(ins, Measure):
            lines.append(f"measure q[{ins.qubit}] -> c[{ins.clbit}];")
        elif isinstance(ins, Reset):
            lines.append(f"reset q[{ins.qubit}];")
        elif isinstance(ins, Barrier):
            lines.append(f"barrier {_qargs(ins.qubits)};")
        elif isinstance(ins, Delay):
            raise QasmError("OpenQASM 2.0 no tiene delay; usa OpenQASM 3")
        else:
            name = ins.gate
            n = len(ins.qubits)
            if name == "mcx":
                name = _QASM2_MCX.get(n, "")
            elif name == "mcz":
                name = "cz" if n == 2 else ""
            if not name:
                raise QasmError(f"OpenQASM 2.0 no tiene {ins.gate} con {n} qubits; usa OpenQASM 3")
            name = _QASM2_NAMES.get(name, name)
            lines.append(f"{name}{_args(ins)} {_qargs(ins.qubits)};")
    return "\n".join(lines) + "\n"


def to_qasm3(circuit: Circuit) -> str:
    """OpenQASM 3 con ``stdgates.inc``; ``mcx``/``mcz`` como ``ctrl(k) @ x|z``."""
    lines = ["OPENQASM 3.0;", 'include "stdgates.inc";']
    if any(op.gate == "rzz" for op in circuit.operations):
        lines.append(_RZZ3)
    lines.append(f"qubit[{circuit.num_qubits}] q;")
    if circuit.num_clbits:
        lines.append(f"bit[{circuit.num_clbits}] c;")
    for ins in circuit.instructions:
        if isinstance(ins, Measure):
            lines.append(f"c[{ins.clbit}] = measure q[{ins.qubit}];")
        elif isinstance(ins, Reset):
            lines.append(f"reset q[{ins.qubit}];")
        elif isinstance(ins, Barrier):
            lines.append(f"barrier {_qargs(ins.qubits)};")
        elif isinstance(ins, Delay):
            lines.append(f"delay[{_fmt(ins.duration_s)}s] q[{ins.qubit}];")
        elif ins.gate in {"mcx", "mcz"}:
            base = ins.gate[-1]
            lines.append(f"ctrl({len(ins.qubits) - 1}) @ {base} {_qargs(ins.qubits)};")
        else:
            name = _QASM3_NAMES.get(ins.gate, ins.gate)
            lines.append(f"{name}{_args(ins)} {_qargs(ins.qubits)};")
    return "\n".join(lines) + "\n"


# --- Lectura --------------------------------------------------------------------------------

_BINOPS: dict[type[ast.operator], Callable[[float, float], float]] = {
    ast.Add: lambda a, b: a + b,
    ast.Sub: lambda a, b: a - b,
    ast.Mult: lambda a, b: a * b,
    ast.Div: lambda a, b: a / b,
}


def _eval(node: ast.expr) -> float:
    if isinstance(node, ast.Constant) and isinstance(node.value, int | float):
        return float(node.value)
    if isinstance(node, ast.Name) and node.id in {"pi", "π"}:
        return math.pi
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub | ast.UAdd):
        value = _eval(node.operand)
        return -value if isinstance(node.op, ast.USub) else value
    if isinstance(node, ast.BinOp) and type(node.op) in _BINOPS:
        return _BINOPS[type(node.op)](_eval(node.left), _eval(node.right))
    raise QasmError(f"expresión no soportada: {ast.unparse(node)}")


def _param(text: str) -> float:
    try:
        return _eval(ast.parse(text.strip().replace("π", "pi"), mode="eval").body)
    except SyntaxError as exc:
        raise QasmError(f"parámetro inválido: {text!r}") from exc


_FROM_QASM = {
    "u1": "p",
    "cu1": "cp",
    "u3": "u",
    "U": "u",
    "cphase": "cp",
    "phase": "p",
    "c3x": "mcx",
    "c4x": "mcx",
}
_DECL2 = re.compile(r"^(qreg|creg)\s+(\w+)\s*\[\s*(\d+)\s*\]$")
_DECL3 = re.compile(r"^(qubit|bit)\s*\[\s*(\d+)\s*\]\s+(\w+)$")
_MEAS2 = re.compile(r"^measure\s+(\w+)\[(\d+)\]\s*->\s*(\w+)\[(\d+)\]$")
_MEAS3 = re.compile(r"^(\w+)\[(\d+)\]\s*=\s*measure\s+(\w+)\[(\d+)\]$")
_RESET = re.compile(r"^reset\s+(\w+)\[(\d+)\]$")
_BARRIER = re.compile(r"^barrier\s+(.+)$")
_DELAY = re.compile(r"^delay\s*\[\s*(.+?)\s*\]\s+(.+)$")
_DURATION = re.compile(r"^(.+?)(ns|us|µs|ms|s)$")
_UNIT_SECONDS: dict[str, float] = {"s": 1.0, "ms": 1e-3, "us": 1e-6, "µs": 1e-6, "ns": 1e-9}
_GATE = re.compile(r"^(?:ctrl\s*\(\s*(\d+)\s*\)\s*@\s*)?(\w+)\s*(?:\((.*)\))?\s+(.+)$")
_QARG = re.compile(r"^(\w+)\[(\d+)\]$")


def _strip_comments(text: str) -> str:
    text = re.sub(r"/\*.*?\*/", "", text, flags=re.DOTALL)
    return re.sub(r"//[^\n]*", "", text)


def _statements(text: str) -> list[str]:
    """Separa por ``;`` y descarta definiciones ``gate … { … }`` (solo se admiten las de la IR)."""
    out: list[str] = []
    text = _strip_comments(text)
    while text.strip():
        stripped = text.lstrip()
        if stripped.startswith("gate "):
            end = stripped.find("}")
            if end < 0:
                raise QasmError("definición de puerta sin cerrar")
            name = stripped[5:].split("(")[0].split()[0]
            if name not in GATES:
                raise QasmError(f"definición de puerta no soportada: {name}")
            text = stripped[end + 1 :]
            continue
        head, sep, text = stripped.partition(";")
        if not sep:
            raise QasmError(f"falta ';' tras {head.strip()!r}")
        out.append(" ".join(head.split()))
    return out


class _Parser:
    """Estado de lectura: un registro cuántico, uno clásico y la lista de instrucciones."""

    def __init__(self) -> None:
        self.qreg: tuple[str, int] | None = None
        self.creg: tuple[str, int] | None = None
        self.instructions: list[Instruction] = []

    def qubit(self, reg: str, idx: str) -> int:
        if self.qreg is None or reg != self.qreg[0]:
            raise QasmError(f"registro cuántico desconocido: {reg}")
        return int(idx)

    def clbit(self, reg: str, idx: str) -> int:
        if self.creg is None or reg != self.creg[0]:
            raise QasmError(f"registro clásico desconocido: {reg}")
        return int(idx)

    def declare(self, stmt: str) -> bool:
        if m := _DECL2.match(stmt):
            kind, reg, size = m.groups()
        elif m := _DECL3.match(stmt):
            kind3, size, reg = m.groups()
            kind = "qreg" if kind3 == "qubit" else "creg"
        else:
            return False
        if kind == "qreg":
            if self.qreg is not None:
                raise QasmError("solo se admite un registro cuántico")
            self.qreg = (reg, int(size))
        else:
            if self.creg is not None:
                raise QasmError("solo se admite un registro clásico")
            self.creg = (reg, int(size))
        return True

    def measure_or_reset(self, stmt: str) -> bool:
        if m := _MEAS2.match(stmt):
            qr, qi, cr, ci = m.groups()
        elif m := _MEAS3.match(stmt):
            cr, ci, qr, qi = m.groups()
        elif m := _RESET.match(stmt):
            self.instructions.append(Reset(self.qubit(*m.groups())))
            return True
        else:
            return False
        self.instructions.append(Measure(self.qubit(qr, qi), self.clbit(cr, ci)))
        return True

    def _qargs(self, text: str) -> list[int]:
        qubits: list[int] = []
        for arg in text.split(","):
            qm = _QARG.match(arg.strip())
            if qm is None:
                raise QasmError(f"argumento de qubit no soportado: {arg.strip()!r}")
            qubits.append(self.qubit(*qm.groups()))
        return qubits

    def barrier(self, stmt: str) -> bool:
        m = _BARRIER.match(stmt)
        if m is None:
            return False
        try:
            self.instructions.append(Barrier(tuple(self._qargs(m.group(1)))))
        except ValueError as exc:
            raise QasmError(f"{stmt!r}: {exc}") from exc
        return True

    def delay(self, stmt: str) -> bool:
        m = _DELAY.match(stmt)
        if m is None:
            return False
        raw, qargs = m.groups()
        dm = _DURATION.match(raw.replace(" ", ""))
        if dm is None:
            raise QasmError(f"duración de delay no soportada: {raw!r}")
        value = _param(dm.group(1))
        seconds = value * _UNIT_SECONDS[dm.group(2)]
        if seconds <= 0.0:
            raise QasmError(f"duración de delay debe ser > 0: {raw!r}")
        qubits = self._qargs(qargs)
        for qubit in qubits:
            self.instructions.append(Delay(qubit, seconds))
        return True

    def gate(self, stmt: str) -> bool:
        m = _GATE.match(stmt)
        if m is None:
            return False
        ctrl, gname, params, qargs = m.groups()
        qubits = self._qargs(qargs)
        values = tuple(_param(p) for p in params.split(",")) if params else ()
        if ctrl is not None:
            if gname not in {"x", "z"} or values:
                raise QasmError(f"solo se admite ctrl(k) @ x|z, no {gname}")
            gate = "mcx" if gname == "x" else "mcz"
        else:
            gate = _FROM_QASM.get(gname, gname)
        try:
            self.instructions.append(Operation(gate, tuple(qubits), values))
        except ValueError as exc:
            raise QasmError(f"{stmt!r}: {exc}") from exc
        return True

    def feed(self, stmt: str) -> None:
        if stmt.startswith(("OPENQASM", "include")):
            return
        if not (
            self.declare(stmt)
            or self.measure_or_reset(stmt)
            or self.barrier(stmt)
            or self.delay(stmt)
            or self.gate(stmt)
        ):
            raise QasmError(f"instrucción no soportada: {stmt!r}")


def from_qasm(text: str, *, name: str = "circuit") -> Circuit:
    """Lee OpenQASM 2.0 o 3 (subconjunto) y devuelve un :class:`Circuit`."""
    parser = _Parser()
    for stmt in _statements(text):
        parser.feed(stmt)
    if parser.qreg is None:
        raise QasmError("el programa no declara qubits")
    num_clbits = parser.creg[1] if parser.creg else 0
    try:
        return Circuit(parser.qreg[1], tuple(parser.instructions), num_clbits, name)
    except ValueError as exc:
        raise QasmError(str(exc)) from exc
