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
from umbral.hardware.experiments import PREDICTABLE
from umbral.hardware.ibm import (
    QiskitIBMSdk,
    _big_endian,  # pyright: ignore[reportPrivateUsage]
    _is_local,  # pyright: ignore[reportPrivateUsage]
    _is_simulator,  # pyright: ignore[reportPrivateUsage]
)
from umbral.research.entanglement import ghz_circuit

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


def test_initial_layout_is_reported_and_can_be_imposed() -> None:
    """El prefijo del layout inicial del circuito más ancho se impone al más estrecho (#96)."""
    sdk = QiskitIBMSdk()
    backend = _fake_backend()
    wide = sdk.transpile(ghz_circuit(3), backend)
    assert len(wide.initial_layout) == 3
    assert len(set(wide.initial_layout)) == 3
    narrow = sdk.transpile(ghz_circuit(2), backend, wide.initial_layout[:2])
    assert narrow.initial_layout == wide.initial_layout[:2]
    assert narrow.layout == wide.initial_layout[:2]  # GHZ en cadena: sin enrutado


def test_one_job_with_several_pubs_keeps_their_order() -> None:
    """Varios PUB en un ``run``: un resultado por PUB, en el orden de envío y big-endian."""
    sdk = QiskitIBMSdk()
    backend = _fake_backend()
    circuits = [
        CircuitBuilder(3, 3).x(0).measure(0, 0).measure(1, 1).measure(2, 2).build(),
        CircuitBuilder(2, 2).x(1).measure(0, 0).measure(1, 1).build(),
    ]
    payloads = [sdk.transpile(c, backend).payload for c in circuits]
    sampler = importlib.import_module("qiskit.primitives").StatevectorSampler(seed=7)
    result = sampler.run(payloads, shots=16).result()
    counts = [_big_endian(pub.join_data().get_counts()) for pub in result]
    assert counts == [{"100": 16}, {"01": 16}]


def test_sampler_accepts_the_options_submit_sets() -> None:
    sampler = QiskitIBMSdk().sampler(_fake_backend())
    options = sampler.options
    options.default_shots = 256
    options.max_execution_time = 30
    options.environment.job_tags = ["umbral-exp-bell"]
    options.twirling.enable_gates = False
    options.twirling.enable_measure = True
    options.dynamical_decoupling.enable = True
    options.dynamical_decoupling.sequence_type = "XpXm"
    options.execution.rep_delay = 0.00025
    assert options.default_shots == 256
    assert options.max_execution_time == 30
    assert options.twirling.enable_measure is True
    assert options.dynamical_decoupling.sequence_type == "XpXm"
    assert options.execution.rep_delay == 0.00025


def test_ecdlp_toy_transpiles_through_openqasm2_with_three_controls() -> None:
    """La pasarela transpila desde OpenQASM 2 (#91): el ``mcx`` de 3 controles de r = 5 viaja
    como ``c3x`` y el circuito ISA reproduce la distribución ideal (backend de 7 qubits)."""
    backend = importlib.import_module("qiskit_ibm_runtime.fake_provider").FakeLagosV2()
    experiment = PREDICTABLE["ecdlp_toy"]
    circuits = experiment.circuits()
    references = experiment.references()
    sampler = importlib.import_module("qiskit.primitives").StatevectorSampler(seed=91)
    for index, width in ((3, 3), (6, 4)):  # r = 4 (mcx de 2 controles) y r = 5 (de 3)
        circuit, reference = circuits[index], references[index]
        assert max(len(op.qubits) for op in circuit.operations if op.gate == "mcx") == width
        transpiled = QiskitIBMSdk().transpile(circuit, backend)
        assert "mcx" not in transpiled.ops
        assert "c3x" not in transpiled.ops
        result = sampler.run([transpiled.payload], shots=8192).result()
        counts = _big_endian(result[0].join_data().get_counts())
        validation = experiment.batch[index].validator(counts, reference)
        assert validation.verdict.status == "pass"
        assert validation.metrics["tvd"] < 0.05
