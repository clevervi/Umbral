"""Pasarela real ``QiskitIBMSdk`` sin red (#84). Requiere el extra ``ibm``; si no, se omite.

Usa los backends falsos que trae ``qiskit-ibm-runtime`` (copias locales de dispositivos reales,
sin conexión) para comprobar transpilación, layout y orden de bits, y que esos backends nunca
pasan por físicos.
"""

from __future__ import annotations

import importlib
from typing import Any

import pytest

from umbral.engines.ir import CircuitBuilder
from umbral.hardware.ibm import (
    QiskitIBMSdk,
    _big_endian,  # pyright: ignore[reportPrivateUsage]
    _is_local,  # pyright: ignore[reportPrivateUsage]
    _is_simulator,  # pyright: ignore[reportPrivateUsage]
)

pytest.importorskip("qiskit_ibm_runtime")


def _fake_backend() -> Any:
    return importlib.import_module("qiskit_ibm_runtime.fake_provider").FakeManilaV2()


def test_sdk_is_available_and_versioned() -> None:
    sdk = QiskitIBMSdk()
    assert sdk.available()
    versions = sdk.versions()
    major, minor, *_ = (int(x) for x in versions["qiskit-ibm-runtime"].split(".")[:2])
    assert (major, minor) >= (0, 52)


def test_sdk_fake_backends_are_never_physical() -> None:
    backend = _fake_backend()
    assert _is_local(backend)
    assert not _is_simulator(backend)  # por eso no basta con mirar configuration().simulator


@pytest.mark.parametrize(
    ("builder", "expected"),
    [
        (CircuitBuilder(3, 3).x(0).measure(0, 0).measure(1, 1).measure(2, 2), "100"),
        (CircuitBuilder(3, 2).x(2).measure(2, 0).measure(0, 1), "10"),
        (CircuitBuilder(2, 2).x(1).measure(0, 0).measure(1, 1), "01"),
    ],
)
def test_transpiled_counts_are_big_endian(builder: CircuitBuilder, expected: str) -> None:
    """Transpila con el pipeline real y muestrea el circuito ISA con un simulador exacto de
    Qiskit: tras ``_big_endian`` el carácter 0 es el bit clásico 0."""
    circuit = builder.build()
    transpiled = QiskitIBMSdk().transpile(circuit, _fake_backend())
    assert len(transpiled.layout) == circuit.num_qubits
    assert transpiled.qasm3.startswith("OPENQASM 3.0;")
    sampler = importlib.import_module("qiskit.primitives").StatevectorSampler(seed=7)
    counts = sampler.run([transpiled.payload], shots=32).result()[0].join_data().get_counts()
    assert _big_endian(counts) == {expected: 32}


def test_sampler_accepts_the_options_submit_sets() -> None:
    sampler = QiskitIBMSdk().sampler(_fake_backend())
    options = sampler.options
    options.default_shots = 256
    options.max_execution_time = 30
    options.environment.job_tags = ["umbral-exp-bell"]
    options.twirling.enable_gates = False
    options.twirling.enable_measure = False
    options.dynamical_decoupling.enable = False
    assert options.default_shots == 256
    assert options.max_execution_time == 30
