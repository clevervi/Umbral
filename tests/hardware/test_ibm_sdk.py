"""Pasarela real ``QiskitIBMSdk`` sin red (#84). Requiere el extra ``ibm``; si no, se omite.

Usa los backends falsos que trae ``qiskit-ibm-runtime`` (copias locales de dispositivos reales,
sin conexión) para comprobar transpilación, layout y orden de bits, y que esos backends nunca
pasan por físicos.
"""

from __future__ import annotations

import copy
import importlib
from typing import Any

import pytest

from umbral.core.hardware import BackendDescriptor, CompiledCircuit
from umbral.engines.ir import CircuitBuilder
from umbral.engines.qasm import to_qasm3
from umbral.hardware.calibration import noise_calibration
from umbral.hardware.experiments import EXPERIMENTS, PREDICTABLE
from umbral.hardware.ibm import (
    OPTIMIZATION_LEVEL,
    QiskitIBMSdk,
    _big_endian,  # pyright: ignore[reportPrivateUsage]
    _is_local,  # pyright: ignore[reportPrivateUsage]
    _is_simulator,  # pyright: ignore[reportPrivateUsage]
)
from umbral.hardware.lifecycle import compile_batch
from umbral.hardware.selection import select_backend_and_layout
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


def test_transpile_supports_explicit_delay_through_qasm3() -> None:
    backend = importlib.import_module("qiskit_ibm_runtime.fake_provider").FakeMarrakesh()
    circuit = (
        CircuitBuilder(1, 1, name="delay").h(0).barrier(0).delay(0, 1.884e-6).measure(0, 0).build()
    )
    transpiled = QiskitIBMSdk().transpile(circuit, backend)
    assert len(transpiled.layout) == 1
    assert transpiled.ops.get("delay", 0) == 1
    assert "delay[1.884e-06s]" in transpiled.qasm3
    assert "dt]" not in transpiled.qasm3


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


def test_optimization_level_is_3() -> None:
    assert OPTIMIZATION_LEVEL == 3


def _degrade_properties(raw: dict[str, Any], *, factor: float) -> dict[str, Any]:
    """Empeora errores y tiempos de coherencia de un ``BackendProperties.to_dict()`` real."""
    data = copy.deepcopy(raw)
    for params in data["qubits"]:
        for param in params:
            name = param.get("name")
            if name in {"T1", "T2"}:
                param["value"] = float(param["value"]) / factor
            elif name in {"readout_error", "prob_meas1_prep0", "prob_meas0_prep1"}:
                param["value"] = min(0.45, float(param["value"]) * factor)
    for gate in data["gates"]:
        for param in gate.get("parameters", ()):
            if param.get("name") == "gate_error" and float(param["value"]) > 0:
                param["value"] = min(0.45, float(param["value"]) * factor)
    return data


class _SdkLocalProvider:
    """Adaptador local mínimo sobre backends falsos del SDK y ``QiskitIBMSdk`` real (#99)."""

    name = "ibm_quantum"

    def __init__(self, backends: dict[str, tuple[Any, dict[str, Any]]]) -> None:
        self._sdk = QiskitIBMSdk()
        self._backends = backends

    def compile(
        self, circuit: Any, backend: BackendDescriptor, initial_layout: Any = None
    ) -> CompiledCircuit:
        native, _ = self._backends[backend.name]
        transpiled = self._sdk.transpile(circuit, native, initial_layout)
        return CompiledCircuit(
            backend=backend.name,
            num_qubits=circuit.num_qubits,
            num_clbits=circuit.num_clbits,
            original_qasm3=to_qasm3(circuit),
            transpiled_qasm3=transpiled.qasm3,
            layout=transpiled.layout,
            depth=transpiled.depth,
            ops=transpiled.ops,
            initial_layout=transpiled.initial_layout,
            payload=transpiled.payload,
        )

    def noise_calibration(self, backend: BackendDescriptor, qubits: Any) -> dict[str, Any]:
        _, props = self._backends[backend.name]
        return noise_calibration(props, qubits, source="backend.properties()")


def test_calibration_selection_picks_best_sdk_fake_backend_and_layout() -> None:
    """#99: backends falsos del SDK con calibraciones distintas; gana la mejor puntuación."""
    fake_provider = importlib.import_module("qiskit_ibm_runtime.fake_provider")
    lagos_good = fake_provider.FakeLagosV2()
    lagos_noisy = fake_provider.FakeLagosV2()
    good_props = lagos_good.properties().to_dict()
    noisy_props = _degrade_properties(good_props, factor=3.0)

    descriptors = (
        BackendDescriptor("ibm_quantum", "ibm_noisy_fast", num_qubits=7, pending_jobs=0),
        BackendDescriptor("ibm_quantum", "ibm_clean_busy", num_qubits=7, pending_jobs=50),
    )
    provider = _SdkLocalProvider(
        {"ibm_noisy_fast": (lagos_noisy, noisy_props), "ibm_clean_busy": (lagos_good, good_props)}
    )
    circuits = EXPERIMENTS["ghz_sizes"].circuits()

    first = select_backend_and_layout(provider, descriptors, circuits)  # type: ignore[arg-type]
    second = select_backend_and_layout(
        provider,  # type: ignore[arg-type]
        tuple(reversed(descriptors)),
        circuits,
    )
    assert first.to_dict() == second.to_dict()
    assert first.backend.name == "ibm_clean_busy"
    assert first.chosen.score is not None
    assert 0.0 < first.chosen.score <= 1.0
    assert any(d.backend == "ibm_noisy_fast" for d in first.discarded)
    assert all(d.score is None or d.score <= first.chosen.score + 1e-12 for d in first.discarded)

    # Al intercambiar las calibraciones cambia el ganador de forma determinista.
    swapped = _SdkLocalProvider(
        {"ibm_noisy_fast": (lagos_good, good_props), "ibm_clean_busy": (lagos_noisy, noisy_props)}
    )
    flipped = select_backend_and_layout(swapped, descriptors, circuits)  # type: ignore[arg-type]
    assert flipped.backend.name == "ibm_noisy_fast"
    assert flipped.chosen.layout == first.chosen.layout


def test_calibration_selection_on_fake_marrakesh_shares_layout_across_batch() -> None:
    """Heron r2 (156 qubits, ``FakeMarrakesh``): level 3, determinista y layout compartido."""
    fake_provider = importlib.import_module("qiskit_ibm_runtime.fake_provider")
    marrakesh = fake_provider.FakeMarrakesh()
    props = marrakesh.properties().to_dict()
    descriptor = BackendDescriptor("ibm_quantum", "ibm_marrakesh", num_qubits=marrakesh.num_qubits)
    provider = _SdkLocalProvider({"ibm_marrakesh": (marrakesh, props)})
    circuits = EXPERIMENTS["ghz_sizes"].circuits()

    outcome = select_backend_and_layout(provider, (descriptor,), circuits)  # type: ignore[arg-type]
    assert outcome.optimization_level == 3
    assert outcome.chosen.layout is not None
    assert len(outcome.chosen.layout) == 5
    assert len(outcome.discarded) >= 1
    assert all(
        d.score is None or d.score <= (outcome.chosen.score or 0.0) + 1e-12
        for d in outcome.discarded
    )

    compiled, shared = compile_batch(
        provider,  # type: ignore[arg-type]
        circuits,
        outcome.backend,
        outcome.initial_layout,
        precompiled={outcome.reference_index: outcome.reference_compiled},
    )
    assert shared == outcome.chosen.layout
    assert [c.initial_layout for c in compiled] == [shared[:2], shared[:3], shared]
