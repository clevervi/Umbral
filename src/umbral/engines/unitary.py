"""Matrices de puertas y unitario de referencia de un circuito de la IR (NumPy, #29).

Orden big-endian: el qubit 0 es el bit más significativo del índice. Pensado para circuitos
pequeños (tests de equivalencia y oráculos); el coste es O(4ⁿ) en memoria.
"""

from __future__ import annotations

import cmath
import math
from collections.abc import Callable

import numpy as np
from numpy.typing import NDArray

from umbral.engines.ir import Circuit, Operation

__all__ = ["MAX_UNITARY_QUBITS", "gate_matrix", "unitary"]

MAX_UNITARY_QUBITS = 12
"""Límite de seguridad: 2¹² x 2¹² complex128 ocupa 256 MiB."""

type Matrix = NDArray[np.complex128]

_SQ2 = 1 / math.sqrt(2)


def _m(rows: list[list[complex]]) -> Matrix:
    return np.array(rows, dtype=np.complex128)


def _controlled(base: Matrix, controls: int) -> Matrix:
    """``base`` controlado por ``controls`` qubits (todos a 1), controles primero."""
    dim = 2 ** (controls + round(math.log2(base.shape[0])))
    out = np.eye(dim, dtype=np.complex128)
    k = base.shape[0]
    out[dim - k :, dim - k :] = base
    return out


_X = _m([[0, 1], [1, 0]])
_Y = _m([[0, -1j], [1j, 0]])
_Z = _m([[1, 0], [0, -1]])
_SWAP = _m([[1, 0, 0, 0], [0, 0, 1, 0], [0, 1, 0, 0], [0, 0, 0, 1]])

_FIXED: dict[str, Matrix] = {
    "id": np.eye(2, dtype=np.complex128),
    "x": _X,
    "y": _Y,
    "z": _Z,
    "h": _m([[_SQ2, _SQ2], [_SQ2, -_SQ2]]),
    "s": _m([[1, 0], [0, 1j]]),
    "sdg": _m([[1, 0], [0, -1j]]),
    "t": _m([[1, 0], [0, cmath.exp(1j * math.pi / 4)]]),
    "tdg": _m([[1, 0], [0, cmath.exp(-1j * math.pi / 4)]]),
    "sx": _m([[(1 + 1j) / 2, (1 - 1j) / 2], [(1 - 1j) / 2, (1 + 1j) / 2]]),
    "cx": _controlled(_X, 1),
    "cy": _controlled(_Y, 1),
    "cz": _controlled(_Z, 1),
    "swap": _SWAP,
    "ccx": _controlled(_X, 2),
    "cswap": _controlled(_SWAP, 1),
}


def _u(theta: float, phi: float, lam: float) -> Matrix:
    c, s = math.cos(theta / 2), math.sin(theta / 2)
    return _m(
        [
            [c, -cmath.exp(1j * lam) * s],
            [cmath.exp(1j * phi) * s, cmath.exp(1j * (phi + lam)) * c],
        ]
    )


def _rx(p: tuple[float, ...]) -> Matrix:
    c, s = math.cos(p[0] / 2), math.sin(p[0] / 2)
    return _m([[c, -1j * s], [-1j * s, c]])


def _ry(p: tuple[float, ...]) -> Matrix:
    c, s = math.cos(p[0] / 2), math.sin(p[0] / 2)
    return _m([[c, -s], [s, c]])


def _rzz(p: tuple[float, ...]) -> Matrix:
    a, b = cmath.exp(-0.5j * p[0]), cmath.exp(0.5j * p[0])
    return np.diag(np.array([a, b, b, a], dtype=np.complex128))


_PARAMETRIC: dict[str, Callable[[tuple[float, ...]], Matrix]] = {
    "rx": _rx,
    "ry": _ry,
    "rz": lambda p: _m([[cmath.exp(-0.5j * p[0]), 0], [0, cmath.exp(0.5j * p[0])]]),
    "p": lambda p: _m([[1, 0], [0, cmath.exp(1j * p[0])]]),
    "u": lambda p: _u(p[0], p[1], p[2]),
    "cp": lambda p: np.diag(np.array([1, 1, 1, cmath.exp(1j * p[0])], dtype=np.complex128)),
    "rzz": _rzz,
}


def gate_matrix(op: Operation) -> Matrix:
    """Matriz 2ᵏ x 2ᵏ de ``op`` en el orden de ``op.qubits`` (big-endian)."""
    if op.gate in _FIXED:
        return _FIXED[op.gate].copy()
    if op.gate in _PARAMETRIC:
        return _PARAMETRIC[op.gate](op.params)
    if op.gate in {"mcx", "mcz"}:
        return _controlled(_X if op.gate == "mcx" else _Z, len(op.qubits) - 1)
    raise ValueError(f"sin matriz para {op.gate!r}")  # pragma: no cover - lo comprueba un test


def unitary(circuit: Circuit) -> Matrix:
    """Unitario 2ⁿ x 2ⁿ del circuito (solo puertas; falla si hay medidas o resets)."""
    if not circuit.is_unitary:
        raise ValueError("el circuito tiene medidas o resets: no es unitario")
    n = circuit.num_qubits
    if n > MAX_UNITARY_QUBITS:
        raise ValueError(f"unitario de {n} qubits excede el límite de {MAX_UNITARY_QUBITS}")
    dim = 2**n
    # Tensor con n ejes de salida (2,)*n y un eje de columna.
    u = np.eye(dim, dtype=np.complex128).reshape((2,) * n + (dim,))
    for op in circuit.operations:
        k = len(op.qubits)
        g = gate_matrix(op).reshape((2,) * (2 * k))
        # Contrae las entradas de la puerta con los ejes de los qubits afectados.
        u = np.tensordot(g, u, axes=(list(range(k, 2 * k)), list(op.qubits)))
        # tensordot deja los k ejes de salida delante: se devuelven a su posición.
        u = np.moveaxis(u, list(range(k)), list(op.qubits))
    return u.reshape(dim, dim)
