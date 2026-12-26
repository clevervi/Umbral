"""Pruebas de ``scripts/cudaq_eval.py`` (#36) sin CUDA-Q: un doble registra el kernel."""

from __future__ import annotations

import json
import math
import sys
from pathlib import Path
from typing import Any

import numpy as np
import pytest

from umbral.benchmarking.limits import build_circuit
from umbral.engines.ir import CircuitBuilder
from umbral.engines.reference import statevector

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))

import cudaq_eval  # noqa: E402


class _Kernel:
    """Doble de ``cudaq.make_kernel()``: guarda cada puerta como ``(nombre, argumentos)``."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, tuple[Any, ...]]] = []

    def qalloc(self, n: int) -> list[int]:
        return list(range(n))

    def __getattr__(self, name: str) -> Any:
        def record(*args: Any) -> None:
            self.calls.append((name, args))

        return record


class _FakeCudaq:
    """Doble de CUDA-Q cuyo estado es el de la referencia en little-endian."""

    def __init__(self, circuit_state: np.ndarray[Any, Any] | None = None) -> None:
        self.kernels: list[_Kernel] = []
        self.state = circuit_state

    def make_kernel(self) -> _Kernel:
        kernel = _Kernel()
        self.kernels.append(kernel)
        return kernel

    def get_state(self, kernel: _Kernel) -> np.ndarray[Any, Any]:
        assert self.state is not None
        return self.state


def test_translation_covers_every_gate_of_the_campaign_circuits() -> None:
    fake = _FakeCudaq()
    for family in ("ghz", "qft", "layers8", "layersn"):
        circuit = build_circuit(family, 6, clifford=False)
        kernel = cudaq_eval.to_kernel(fake, circuit)
        assert len(kernel.calls) == len(circuit.operations)


def test_translation_maps_names_parameters_and_controls() -> None:
    circuit = (
        CircuitBuilder(3)
        .h(0)
        .gate("p", 1, params=(0.5,))
        .cp(0.25, 0, 2)
        .gate("ccx", 0, 1, 2)
        .gate("id", 2)
        .build()
    )
    kernel = cudaq_eval.to_kernel(_FakeCudaq(), circuit)
    assert kernel.calls == [
        ("h", (0,)),
        ("r1", (0.5, 1)),
        ("cr1", (0.25, 0, 2)),
        ("cx", ([0, 1], 2)),
    ]


def test_untranslated_gate_is_rejected() -> None:
    circuit = CircuitBuilder(2).gate("rzz", 0, 1, params=(0.1,)).build()
    with pytest.raises(ValueError, match="sin traducción"):
        cudaq_eval.to_kernel(_FakeCudaq(), circuit)


def test_statevector_is_returned_in_big_endian() -> None:
    circuit = build_circuit("layers8", 4, clifford=False)
    big = statevector(circuit)
    little = big.reshape((2,) * 4).transpose(3, 2, 1, 0).reshape(-1)
    result = cudaq_eval.cudaq_statevector(_FakeCudaq(little), circuit)
    assert np.allclose(result, big, atol=0.0)


def test_basis_state_lands_on_the_big_endian_index() -> None:
    circuit = CircuitBuilder(3).x(0).build()  # |100⟩ en big-endian: índice 4
    little = np.zeros(8, dtype=np.complex128)
    little[1] = 1.0  # CUDA-Q: el qubit 0 es el bit menos significativo
    result = cudaq_eval.cudaq_statevector(_FakeCudaq(little), circuit)
    assert int(np.argmax(np.abs(result))) == 4


def test_annotations_are_escaped_and_split() -> None:
    result: dict[str, Any] = {"detail": "50%\nfin", "values": list(range(2000))}
    lines = cudaq_eval.annotation_lines(result, "ceiling-qft")
    assert len(lines) == math.ceil(
        len(json.dumps(result, separators=(",", ":"))) / cudaq_eval.ANNOTATION_CHARS
    )
    assert all(line.startswith("::notice title=cudaq-eval ceiling-qft ") for line in lines)
    joined = "".join(line.split("::", 2)[2] for line in lines)
    assert "\n" not in joined
    assert "50%25" in joined  # json.dumps ya escapa el salto de línea como \\n
    decoded = joined.replace("%0A", "\n").replace("%0D", "\r").replace("%25", "%")
    assert json.loads(decoded) == result
