"""Tests de la base de adaptadores y del registro de motores (#30)."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

from umbral.core.contracts import (
    Capability,
    EngineAdapter,
    EngineOptions,
    EngineOutput,
    Environment,
)
from umbral.core.contracts import Circuit as CircuitProtocol
from umbral.engines import base
from umbral.engines.base import (
    BaseAdapter,
    CapacityExceededError,
    EngineRegistry,
    EngineUnavailableError,
    RegistryEntry,
    UnsupportedCircuitError,
    available_memory_bytes,
    default_registry,
    statevector_bytes,
)
from umbral.engines.ir import CircuitBuilder

MISSING = "umbral_modulo_que_no_existe"
SV = EngineOptions("statevector")


class _Fake(BaseAdapter):
    name = "fake"

    def _capability(self, env: Environment) -> Capability:
        return Capability(frozenset({"statevector"}), frozenset({"complex128"}))

    def _execute(self, circuit: CircuitProtocol, opts: EngineOptions, seed: int) -> EngineOutput:
        return EngineOutput(probabilities={"0" * circuit.num_qubits: 1.0})


class _Missing(_Fake):
    name = "missing"
    requires = (MISSING,)


class _Small(_Fake):
    name = "small"
    max_qubits = 3


# --- Memoria -----------------------------------------------------------------------------------


def test_statevector_bytes() -> None:
    assert statevector_bytes(10, "complex128") == 16 * 1024
    assert statevector_bytes(10, "complex64") == 8 * 1024


def test_available_memory_prefers_environment() -> None:
    assert available_memory_bytes({"memory_available_bytes": 1234}) == 1234
    detected = available_memory_bytes({"memory_available_bytes": True})
    assert detected is None or detected > 0


def test_meminfo_parsing(tmp_path: Path) -> None:
    meminfo = tmp_path / "meminfo"
    meminfo.write_text("MemTotal: 100 kB\nMemAvailable:   2048 kB\n", encoding="ascii")
    assert base._meminfo_available(meminfo) == 2048 * 1024  # pyright: ignore[reportPrivateUsage]
    assert base._meminfo_available(tmp_path / "no") is None  # pyright: ignore[reportPrivateUsage]


# --- Adaptador base ----------------------------------------------------------------------------


def test_fake_satisfies_protocol() -> None:
    assert isinstance(_Fake(), EngineAdapter)


def test_missing_extra_is_unavailable_and_run_fails_cleanly() -> None:
    engine = _Missing()
    assert not engine.available()
    with pytest.raises(EngineUnavailableError, match=r"\[missing\]"):
        engine.run(CircuitBuilder(1).build(), SV, seed=0)


def test_memory_is_checked_before_running() -> None:
    engine = _Fake(memory_limit_bytes=statevector_bytes(4, "complex128"))
    assert engine.estimate(CircuitBuilder(4).build(), SV).feasible
    estimate = engine.estimate(CircuitBuilder(5).build(), SV)
    assert not estimate.feasible
    assert estimate.reason is not None
    with pytest.raises(CapacityExceededError, match="presupuesto"):
        engine.run(CircuitBuilder(5).build(), SV, seed=0)


def test_hard_qubit_limit() -> None:
    estimate = _Small().estimate(CircuitBuilder(4).build(), SV)
    assert not estimate.feasible
    assert estimate.reason is not None
    assert "límite de 3" in estimate.reason


def test_unsupported_options() -> None:
    with pytest.raises(UnsupportedCircuitError, match="método"):
        _Fake().run(CircuitBuilder(1).build(), EngineOptions("mps"), seed=0)
    with pytest.raises(UnsupportedCircuitError, match="precisión"):
        _Fake().run(CircuitBuilder(1).build(), EngineOptions("statevector", "complex64"), seed=0)


def test_negative_memory_limit() -> None:
    with pytest.raises(ValueError, match="negativo"):
        _Fake(memory_limit_bytes=-1)


# --- Registro ----------------------------------------------------------------------------------


def test_registry_reports_missing_extra_without_importing() -> None:
    registry = EngineRegistry(
        [
            RegistryEntry("reference", "umbral.engines.reference:ReferenceEngine"),
            RegistryEntry("ghost", f"{MISSING}.adapter:Ghost", requires=(MISSING,)),
        ]
    )
    assert registry.names() == ("ghost", "reference")
    assert registry.status() == {"ghost": False, "reference": True}
    assert registry.available() == ("reference",)
    with pytest.raises(EngineUnavailableError, match="no instalado"):
        registry.create("ghost")


def test_registry_import_failure_is_unavailable() -> None:
    registry = EngineRegistry([RegistryEntry("broken", f"{MISSING}:X")])
    with pytest.raises(EngineUnavailableError, match="falla el import"):
        registry.create("broken")


def test_registry_rejects_duplicates_and_unknown() -> None:
    entry = RegistryEntry("a", "m:A")
    registry = EngineRegistry([entry])
    with pytest.raises(ValueError, match="ya registrado"):
        registry.register(entry)
    with pytest.raises(KeyError, match="no registrado"):
        registry.is_available("b")


@pytest.mark.parametrize("target", ["sin_dos_puntos", ":Clase", "modulo:"])
def test_registry_entry_validation(target: str) -> None:
    with pytest.raises(ValueError, match="inválida"):
        RegistryEntry("x", target)


def test_default_registry_creates_reference() -> None:
    registry = default_registry()
    assert "reference" in registry.available()
    engine = registry.create("reference", memory_limit_bytes=10**9)
    assert isinstance(engine, EngineAdapter)
    assert engine.name == "reference"


def test_registry_does_not_import_engines() -> None:
    """Consultar el registro no importa ningún motor (import perezoso)."""
    code = (
        "import json, sys\n"
        "from umbral.engines.base import default_registry\n"
        "default_registry().status()\n"
        "print(json.dumps(sorted(sys.modules)))\n"
    )
    out = subprocess.run(
        [sys.executable, "-c", code], capture_output=True, text=True, check=True
    ).stdout
    loaded = {name.split(".")[0] for name in json.loads(out)}
    engines = {"cirq", "qsimcirq", "qiskit", "qiskit_aer", "stim", "quimb", "cotengra", "cudaq"}
    assert not loaded & engines
    assert "umbral.engines.reference" not in json.loads(out)
