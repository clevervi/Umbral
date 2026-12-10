"""Prueba mínima de un motor de simulación: import y GHZ de 3 qubits (#12).

Se ejecuta con el Python del entorno aislado donde se instaló el motor. El orquestador es solo
stdlib; el motor se importa bajo demanda dentro de cada función. Escribe un JSON con el estado
(ok/fallo), el tiempo de import, las probabilidades obtenidas y las licencias declaradas por los
paquetes instalados.

Uso::

    python scripts/engine_smoke.py <motor> --output resultado.json
"""

# Los motores son extras opcionales sin stubs: no están instalados al pasar Pyright en CI.
# pyright: reportMissingImports=false, reportMissingModuleSource=false
# pyright: reportUnknownMemberType=false, reportUnknownVariableType=false
# pyright: reportUnknownArgumentType=false, reportAttributeAccessIssue=false
# pyright: reportUntypedFunctionDecorator=false
# Import diferido a propósito: cada celda solo tiene instalado su motor.
# ruff: noqa: PLC0415

from __future__ import annotations

import argparse
import importlib
import json
import platform
import sys
import time
import traceback
from collections.abc import Callable
from importlib import metadata
from pathlib import Path
from typing import Any

EXPECTED = {"000": 0.5, "111": 0.5}
# Tolerancia del issue para simuladores en doble precisión.
TOLERANCE = 1e-9
# qsim simula en complex64 y stim.TableauSimulator.state_vector() devuelve complex64:
# para ellos la tolerancia exigible es la de float32.
TOLERANCE_F32 = 1e-6

Probabilities = dict[str, float]


def _from_statevector(amplitudes: Any, n: int = 3) -> Probabilities:
    """Convierte un vector de estado (orden big-endian: q0 es el bit más significativo)."""
    return {format(i, f"0{n}b"): float(abs(a) ** 2) for i, a in enumerate(amplitudes) if abs(a) > 0}


def _cirq() -> Probabilities:
    import cirq
    import numpy as np

    q = cirq.LineQubit.range(3)
    circuit = cirq.Circuit(cirq.H(q[0]), cirq.CNOT(q[0], q[1]), cirq.CNOT(q[1], q[2]))
    state = cirq.Simulator(dtype=np.complex128).simulate(circuit).final_state_vector
    return _from_statevector(state)


def _qsimcirq() -> Probabilities:
    import cirq
    import qsimcirq

    q = cirq.LineQubit.range(3)
    circuit = cirq.Circuit(cirq.H(q[0]), cirq.CNOT(q[0], q[1]), cirq.CNOT(q[1], q[2]))
    state = qsimcirq.QSimSimulator().simulate(circuit).final_state_vector
    return _from_statevector(state)


def _qiskit_circuit() -> Any:
    from qiskit import QuantumCircuit

    qc = QuantumCircuit(3)
    qc.h(0)
    qc.cx(0, 1)
    qc.cx(1, 2)
    return qc


def _qiskit_probs(probs: dict[str, float]) -> Probabilities:
    # Qiskit es little-endian (q0 es el bit menos significativo): se invierte la cadena.
    return {k[::-1]: float(v) for k, v in probs.items() if v > 0}


def _qiskit() -> Probabilities:
    from qiskit.quantum_info import Statevector

    return _qiskit_probs(Statevector(_qiskit_circuit()).probabilities_dict())


def _qiskit_aer() -> Probabilities:
    from qiskit.quantum_info import Statevector
    from qiskit_aer import AerSimulator

    qc = _qiskit_circuit()
    qc.save_statevector()  # pyright: ignore[reportCallIssue]
    result = AerSimulator(method="statevector").run(qc).result()
    return _qiskit_probs(Statevector(result.get_statevector()).probabilities_dict())


def _stim() -> Probabilities:
    import stim

    sim = stim.TableauSimulator()
    sim.h(0)
    sim.cx(0, 1)
    sim.cx(1, 2)
    # state_vector(endian="big"): q0 es el bit más significativo, igual que _from_statevector.
    return _from_statevector(sim.state_vector(endian="big"))


def _quimb() -> Probabilities:
    import quimb.tensor as qtn

    circ = qtn.Circuit(3)
    circ.apply_gate("H", 0)
    circ.apply_gate("CNOT", 0, 1)
    circ.apply_gate("CNOT", 1, 2)
    return _from_statevector(circ.to_dense().ravel())


def _cotengra() -> Probabilities:
    import cotengra as ctg
    import numpy as np

    # GHZ como red tensorial: |+> sobre q0, dos CNOT, contraída con cotengra.
    plus = np.array([1, 1], dtype=complex) / np.sqrt(2)
    zero = np.array([1, 0], dtype=complex)
    cnot = np.zeros((2, 2, 2, 2), dtype=complex)
    for c in (0, 1):
        for t in (0, 1):
            cnot[c, t ^ c, c, t] = 1  # índices (c_out, t_out, c_in, t_in)
    eq = "a,b,c,dfab,egfc->deg"
    state = ctg.einsum(eq, plus, zero, zero, cnot, cnot)
    return _from_statevector(state.ravel())


def _cudaq() -> Probabilities:
    import cudaq

    cudaq.set_target("qpp-cpu")

    @cudaq.kernel
    def ghz() -> None:
        q = cudaq.qvector(3)
        h(q[0])  # noqa: F821  # pyright: ignore[reportUndefinedVariable]
        x.ctrl(q[0], q[1])  # noqa: F821  # pyright: ignore[reportUndefinedVariable]
        x.ctrl(q[1], q[2])  # noqa: F821  # pyright: ignore[reportUndefinedVariable]

    state = cudaq.get_state(ghz)
    # CUDA-Q es little-endian (q0 es el bit menos significativo).
    probs = _from_statevector([state[i] for i in range(8)])
    return {k[::-1]: v for k, v in probs.items()}


# motor -> (módulo a importar, función GHZ, tolerancia, distribuciones principales)
ENGINES: dict[str, tuple[str, Callable[[], Probabilities], float, tuple[str, ...]]] = {
    "cirq": ("cirq", _cirq, TOLERANCE, ("cirq-core",)),
    "qsimcirq": ("qsimcirq", _qsimcirq, TOLERANCE_F32, ("qsimcirq", "cirq-core")),
    "qiskit": ("qiskit", _qiskit, TOLERANCE, ("qiskit",)),
    "qiskit-aer": ("qiskit_aer", _qiskit_aer, TOLERANCE, ("qiskit-aer", "qiskit")),
    "stim": ("stim", _stim, TOLERANCE_F32, ("stim",)),
    "quimb": ("quimb", _quimb, TOLERANCE, ("quimb",)),
    "cotengra": ("cotengra", _cotengra, TOLERANCE, ("cotengra",)),
    "cudaq": ("cudaq", _cudaq, TOLERANCE, ("cudaq",)),
}


def max_error(probs: Probabilities, expected: Probabilities = EXPECTED) -> float:
    keys = set(probs) | set(expected)
    return max(abs(probs.get(k, 0.0) - expected.get(k, 0.0)) for k in keys)


def _license(dist: metadata.Distribution) -> str | None:
    meta = dist.metadata
    expr = meta.get("License-Expression")
    if expr:
        return expr
    classifiers = [
        c.split("::")[-1].strip()
        for c in meta.get_all("Classifier") or []
        if c.startswith("License ::")
    ]
    if classifiers:
        return "; ".join(classifiers)
    raw = meta.get("License")
    return raw.splitlines()[0][:120] if raw else None


def installed_distributions() -> list[dict[str, str | None]]:
    """Paquetes del entorno con versión y licencia declarada (para conflictos y licencias)."""
    out: dict[str, dict[str, str | None]] = {}
    for dist in metadata.distributions():
        name = dist.metadata.get("Name")
        if name:
            key = name.lower()
            out[key] = {"name": name, "version": dist.version, "license": _license(dist)}
    return [out[k] for k in sorted(out)]


def run(engine: str) -> dict[str, Any]:
    module, ghz, tolerance, dists = ENGINES[engine]
    result: dict[str, Any] = {
        "engine": engine,
        "python": platform.python_version(),
        "machine": platform.machine(),
        "status": "fail",
        "stage": "import",
        "tolerance": tolerance,
        "versions": {},
    }
    try:
        start = time.perf_counter()
        importlib.import_module(module)
        result["import_s"] = time.perf_counter() - start
        result["versions"] = {d: metadata.version(d) for d in dists}
        result["stage"] = "ghz"
        probs = ghz()
        result["probabilities"] = probs
        result["max_error"] = max_error(probs)
        if result["max_error"] <= tolerance:
            result["status"] = "ok"
            result["stage"] = "done"
        else:
            result["error"] = f"error máximo {result['max_error']:.3g} > tolerancia {tolerance:g}"
    except Exception as exc:
        result["error"] = f"{type(exc).__name__}: {exc}"
        result["traceback"] = traceback.format_exc(limit=5)
    result["distributions"] = installed_distributions()
    return result


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Import y GHZ de 3 qubits en un motor.")
    parser.add_argument("engine", choices=sorted(ENGINES))
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args(argv)
    result = run(args.engine)
    args.output.write_text(json.dumps(result, indent=2, ensure_ascii=False) + "\n", "utf-8")
    summary = {k: result.get(k) for k in ("engine", "status", "stage", "max_error", "error")}
    print(json.dumps(summary, ensure_ascii=False))
    return 0 if result["status"] == "ok" else 1


if __name__ == "__main__":
    sys.exit(main())
