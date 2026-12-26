"""Base de adaptadores y registro de motores (#30, UMBRAL-0004).

:class:`BaseAdapter` implementa el Protocol ``EngineAdapter`` del Core con el flujo común a
todos los motores: comprobar disponibilidad, método, precisión y tamaño, estimar memoria
**antes** de ejecutar y normalizar la salida. Cada motor concreto solo implementa
:meth:`BaseAdapter._capability`, :meth:`BaseAdapter._execute` y, si su coste no es el de un
statevector, :meth:`BaseAdapter._memory_bytes`.

:class:`EngineRegistry` guarda adaptadores como rutas ``"modulo:Clase"`` y los importa de forma
perezosa: un extra no instalado se reporta como no disponible sin romper ningún import.
"""

from __future__ import annotations

import importlib
import importlib.util
import os
import sys
from abc import ABC, abstractmethod
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import ClassVar, cast

from umbral.core.contracts import (
    Capability,
    Circuit,
    EngineAdapter,
    EngineOptions,
    EngineOutput,
    Environment,
    Precision,
    ResourceEstimate,
)

__all__ = [
    "MEMORY_SAFETY_FRACTION",
    "BaseAdapter",
    "CapacityExceededError",
    "EngineError",
    "EngineRegistry",
    "EngineUnavailableError",
    "RegistryEntry",
    "UnsupportedCircuitError",
    "available_memory_bytes",
    "default_registry",
    "statevector_bytes",
]

MEMORY_SAFETY_FRACTION = 0.8
"""Fracción de la memoria disponible que un motor puede usar; el resto queda para el proceso."""

_ITEMSIZE: Mapping[Precision, int] = {"complex64": 8, "complex128": 16}


# --------------------------------------------------------------------------------------------
# Errores
# --------------------------------------------------------------------------------------------


class EngineError(RuntimeError):
    """Error de un motor. El mensaje identifica siempre al motor."""

    def __init__(self, engine: str, message: str) -> None:
        super().__init__(f"[{engine}] {message}")
        self.engine = engine


class EngineUnavailableError(EngineError):
    """El motor no está instalado o no se puede importar en este entorno."""


class UnsupportedCircuitError(EngineError):
    """El motor no admite el circuito o las opciones pedidas (método, precisión, puertas)."""


class CapacityExceededError(EngineError):
    """El circuito no cabe: lo decide :meth:`BaseAdapter.estimate` antes de ejecutar."""


# --------------------------------------------------------------------------------------------
# Memoria
# --------------------------------------------------------------------------------------------


def statevector_bytes(num_qubits: int, precision: Precision) -> int:
    """Bytes de un statevector de ``num_qubits`` qubits."""
    return (2**num_qubits) * _ITEMSIZE[precision]


def _meminfo_available(path: Path = Path("/proc/meminfo")) -> int | None:
    try:
        text = path.read_text(encoding="ascii")
    except OSError:
        return None
    for line in text.splitlines():
        if line.startswith("MemAvailable:"):
            return int(line.split()[1]) * 1024
    return None


def available_memory_bytes(env: Environment | None = None) -> int | None:
    """Memoria disponible en bytes, o ``None`` si no se puede saber.

    Orden: ``env["memory_available_bytes"]`` (entorno capturado, #26), ``MemAvailable`` de
    ``/proc/meminfo`` (Linux) y ``os.sysconf`` (otros Unix). El Core no depende de ``psutil``
    para esto.
    """
    if env is not None:
        value = env.get("memory_available_bytes")
        if isinstance(value, int) and not isinstance(value, bool) and value >= 0:
            return value
    if sys.platform == "linux":
        found = _meminfo_available()
        if found is not None:
            return found
    try:
        return os.sysconf("SC_AVPHYS_PAGES") * os.sysconf("SC_PAGE_SIZE")
    except (AttributeError, ValueError, OSError):
        return None


# --------------------------------------------------------------------------------------------
# Adaptador base
# --------------------------------------------------------------------------------------------


class BaseAdapter(ABC):
    """Base de los adaptadores: valida, estima y delega en :meth:`_execute`.

    Atributos de clase que fija cada motor:

    - ``name``: nombre estable del motor (p. ej. ``"reference"``).
    - ``requires``: módulos que deben poder importarse; se comprueban con
      ``importlib.util.find_spec`` sin importarlos.
    - ``max_qubits``: límite duro del motor, si lo tiene.

    ``memory_limit_bytes`` fija el presupuesto de memoria; por defecto, una fracción
    (:data:`MEMORY_SAFETY_FRACTION`) de la memoria disponible al estimar.
    """

    name: ClassVar[str]
    requires: ClassVar[tuple[str, ...]] = ()
    max_qubits: ClassVar[int | None] = None

    def __init__(self, *, memory_limit_bytes: int | None = None) -> None:
        if memory_limit_bytes is not None and memory_limit_bytes < 0:
            raise ValueError("memory_limit_bytes no puede ser negativo")
        self._memory_limit = memory_limit_bytes

    # --- Protocol EngineAdapter ----------------------------------------------------------------

    def available(self) -> bool:
        """``True`` si todos los módulos de ``requires`` se pueden importar. Nunca lanza."""
        for module in self.requires:
            try:
                if importlib.util.find_spec(module) is None:
                    return False
            except (ImportError, ValueError):
                return False
        return True

    def capabilities(self, env: Environment) -> Capability:
        return self._capability(env)

    def estimate(self, circuit: Circuit, opts: EngineOptions) -> ResourceEstimate:
        """Memoria prevista y si cabe; no ejecuta nada.

        Raises:
            UnsupportedCircuitError: el motor no tiene el método o la precisión pedidos.
        """
        self._check_options(opts)
        memory = self._memory_bytes(circuit.num_qubits, opts)
        if self.max_qubits is not None and circuit.num_qubits > self.max_qubits:
            return ResourceEstimate(
                memory,
                feasible=False,
                reason=f"{circuit.num_qubits} qubits excede el límite de {self.max_qubits}",
            )
        budget = self._budget()
        if budget is not None and memory > budget:
            return ResourceEstimate(
                memory,
                feasible=False,
                reason=f"necesita {memory} bytes y el presupuesto es {budget}",
            )
        return ResourceEstimate(memory, feasible=True)

    def run(self, circuit: Circuit, opts: EngineOptions, seed: int) -> EngineOutput:
        """Comprueba disponibilidad, opciones y memoria; después ejecuta."""
        if not self.available():
            missing = ", ".join(self.requires)
            raise EngineUnavailableError(self.name, f"no disponible: falta alguno de {missing}")
        estimate = self.estimate(circuit, opts)
        if not estimate.feasible:
            raise CapacityExceededError(self.name, estimate.reason or "no cabe")
        return self._execute(circuit, opts, seed)

    def _check_options(self, opts: EngineOptions) -> None:
        cap = self._capability({})
        if opts.method not in cap.methods:
            raise UnsupportedCircuitError(self.name, f"método no soportado: {opts.method}")
        if opts.precision not in cap.precisions:
            raise UnsupportedCircuitError(self.name, f"precisión no soportada: {opts.precision}")

    # --- A implementar por cada motor ----------------------------------------------------------

    @abstractmethod
    def _capability(self, env: Environment) -> Capability:
        """Capacidades del motor en ``env``."""

    @abstractmethod
    def _execute(self, circuit: Circuit, opts: EngineOptions, seed: int) -> EngineOutput:
        """Ejecuta un circuito ya validado y devuelve la salida big-endian."""

    def _memory_bytes(self, num_qubits: int, opts: EngineOptions) -> int:
        """Memoria prevista. Por defecto, la de un statevector."""
        return statevector_bytes(num_qubits, opts.precision)

    def _budget(self) -> int | None:
        if self._memory_limit is not None:
            return self._memory_limit
        available = available_memory_bytes()
        return None if available is None else int(available * MEMORY_SAFETY_FRACTION)


# --------------------------------------------------------------------------------------------
# Registro
# --------------------------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class RegistryEntry:
    """Adaptador registrado: ``target`` es ``"modulo:Clase"``; ``requires`` son los módulos del
    motor que deben existir (se comprueban sin importar el adaptador)."""

    name: str
    target: str
    requires: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        module, sep, attr = self.target.partition(":")
        if not self.name or not sep or not module or not attr:
            raise ValueError(f"entrada de registro inválida: {self.name!r} -> {self.target!r}")


class EngineRegistry:
    """Registro de adaptadores con import perezoso."""

    def __init__(self, entries: Iterable[RegistryEntry] = ()) -> None:
        self._entries: dict[str, RegistryEntry] = {}
        for entry in entries:
            self.register(entry)

    def register(self, entry: RegistryEntry) -> None:
        if entry.name in self._entries:
            raise ValueError(f"motor ya registrado: {entry.name}")
        self._entries[entry.name] = entry

    def names(self) -> tuple[str, ...]:
        """Motores registrados, instalados o no, en orden alfabético."""
        return tuple(sorted(self._entries))

    def is_available(self, name: str) -> bool:
        """``True`` si el motor está instalado. No importa el adaptador ni el motor."""
        entry = self._entry(name)
        for module in entry.requires:
            try:
                if importlib.util.find_spec(module) is None:
                    return False
            except (ImportError, ValueError):
                return False
        return True

    def available(self) -> tuple[str, ...]:
        """Motores registrados que se pueden usar en este entorno."""
        return tuple(name for name in self.names() if self.is_available(name))

    def status(self) -> dict[str, bool]:
        """Disponibilidad de cada motor registrado."""
        return {name: self.is_available(name) for name in self.names()}

    def create(self, name: str, **kwargs: int | None) -> EngineAdapter:
        """Importa y construye el adaptador ``name``.

        Raises:
            EngineUnavailableError: el motor no está instalado o su import falla.
        """
        entry = self._entry(name)
        if not self.is_available(name):
            raise EngineUnavailableError(
                name, f"no instalado: requiere {', '.join(entry.requires)}"
            )
        module_name, _, attr = entry.target.partition(":")
        try:
            module = importlib.import_module(module_name)
        except ImportError as exc:
            raise EngineUnavailableError(name, f"falla el import de {module_name}: {exc}") from exc
        factory = cast("type[EngineAdapter]", getattr(module, attr))
        return factory(**kwargs)

    def _entry(self, name: str) -> RegistryEntry:
        try:
            return self._entries[name]
        except KeyError:
            raise KeyError(f"motor no registrado: {name}") from None


def default_registry() -> EngineRegistry:
    """Registro con los motores de UMBRAL. Los adaptadores de #32 a #36 se añaden aquí."""
    return EngineRegistry(
        [
            RegistryEntry("reference", "umbral.engines.reference:ReferenceEngine"),
            RegistryEntry("aer", "umbral.engines.aer:AerEngine", requires=("qiskit", "qiskit_aer")),
            RegistryEntry("qsim", "umbral.engines.qsim:QsimEngine", requires=("cirq", "qsimcirq")),
            RegistryEntry("stim", "umbral.engines.stim:StimEngine", requires=("stim",)),
            RegistryEntry(
                "tn", "umbral.engines.tn:TensorNetworkEngine", requires=("quimb", "cotengra")
            ),
        ]
    )
