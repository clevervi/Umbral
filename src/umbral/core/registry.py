"""Catálogo declarativo de experimentos (#27).

Registra experimentos de tres formas, todas con comprobación del contrato
:class:`~umbral.core.contracts.Experiment` y sin importar motores ni módulos de investigación al
cargar el Core (UMBRAL-0004, ``tests/architecture/test_core_imports.py``):

- **Ruta perezosa** (``"modulo:Clase"``): se importa solo en :meth:`ExperimentRegistry.get`.
- **Instancia o factoría explícita**: útil para experimentos en memoria y pruebas.
- **Entry points** (grupo ``umbral.experiments`` vía :func:`importlib.metadata.entry_points`).
"""

from __future__ import annotations

import importlib
import importlib.metadata
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from typing import Final, cast

from umbral.core.contracts import Experiment

__all__ = [
    "BUILTIN_EXPERIMENTS",
    "ENTRY_POINT_GROUP",
    "ExperimentEntry",
    "ExperimentRegistry",
    "default_registry",
]

ENTRY_POINT_GROUP: Final = "umbral.experiments"
"""Grupo de ``importlib.metadata.entry_points`` para descubrir experimentos declarativamente."""

BUILTIN_EXPERIMENTS: Final[tuple[tuple[str, str], ...]] = (
    ("discrete_log.v1", "umbral.research.dlp:DiscreteLogExperiment"),
    ("ecdlp_toy.v1", "umbral.research.ecdlp_toy:EcdlpToyExperiment"),
    ("grover.v1", "umbral.research.grover:GroverExperiment"),
    ("shor_order.v1", "umbral.research.shor:ShorOrderExperiment"),
    ("tensor_networks.v1", "umbral.research.tensor_networks:TensorNetworksExperiment"),
)
"""Experimentos de investigación integrados en UMBRAL (import perezoso)."""


def _parse_target(target: str) -> tuple[str, str]:
    module, sep, attr = target.partition(":")
    if not sep or not module or not attr or ":" in attr:
        raise ValueError(
            f"destino de experimento inválido (se espera 'modulo:Atributo'): {target!r}"
        )
    return module, attr


def _validate_experiment(expected_id: str, obj: object) -> Experiment:
    if not isinstance(obj, Experiment):
        raise TypeError(
            f"el experimento {expected_id!r} no cumple el protocolo Experiment: "
            f"{type(obj).__name__}"
        )
    if obj.id != expected_id:
        raise ValueError(f"el experimento registrado como {expected_id!r} declara id={obj.id!r}")
    return obj


@dataclass(frozen=True, slots=True)
class ExperimentEntry:
    """Entrada del catálogo de experimentos.

    Debe especificar exactamente una fuente: ``target`` (``"modulo:Clase"``), ``experiment``
    (instancia ya construida) o ``factory`` (callable sin argumentos).
    """

    id: str
    target: str | None = None
    experiment: Experiment | None = None
    factory: Callable[[], Experiment] | None = None

    def __post_init__(self) -> None:
        if not self.id or not self.id.strip():
            raise ValueError("ExperimentEntry.id no puede estar vacío")
        sources = sum(item is not None for item in (self.target, self.experiment, self.factory))
        if sources != 1:
            raise ValueError(
                f"ExperimentEntry({self.id!r}) debe fijar exactamente uno de "
                "target, experiment o factory"
            )
        if self.target is not None:
            _parse_target(self.target)
        if self.experiment is not None:
            _validate_experiment(self.id, self.experiment)


class ExperimentRegistry:
    """Registro de experimentos con resolución perezosa y soporte para entry points."""

    def __init__(self, entries: Iterable[ExperimentEntry] = ()) -> None:
        self._entries: dict[str, ExperimentEntry] = {}
        self._cache: dict[str, Experiment] = {}
        for entry in entries:
            self.register_entry(entry)

    def __len__(self) -> int:
        return len(self._entries)

    def __contains__(self, experiment_id: object) -> bool:
        return isinstance(experiment_id, str) and experiment_id in self._entries

    def register_entry(self, entry: ExperimentEntry) -> None:
        """Añade una :class:`ExperimentEntry`. Rechaza duplicados con ``ValueError``."""
        if entry.id in self._entries:
            raise ValueError(f"experimento ya registrado: {entry.id}")
        self._entries[entry.id] = entry
        if entry.experiment is not None:
            self._cache[entry.id] = entry.experiment

    def register(self, experiment: Experiment) -> None:
        """Registra explícitamente una instancia que cumple :class:`Experiment`."""
        if not isinstance(experiment, Experiment):  # pyright: ignore[reportUnnecessaryIsInstance]
            raise TypeError(
                f"el objeto no cumple el protocolo Experiment: {type(experiment).__name__}"
            )
        self.register_entry(ExperimentEntry(id=experiment.id, experiment=experiment))

    def register_target(self, experiment_id: str, target: str) -> None:
        """Registra un experimento por ruta ``"modulo:Clase"`` sin importarlo todavía."""
        self.register_entry(ExperimentEntry(id=experiment_id, target=target))

    def register_factory(self, experiment_id: str, factory: Callable[[], Experiment]) -> None:
        """Registra una factoría sin argumentos que construye el experimento bajo demanda."""
        self.register_entry(ExperimentEntry(id=experiment_id, factory=factory))

    def load_entry_points(self, group: str = ENTRY_POINT_GROUP) -> tuple[str, ...]:
        """Descubre entry points del grupo ``group`` como entradas perezosas.

        Si un entry point repite exactamente la misma pareja ``(id, target)`` ya registrada se
        omite de forma idempotente; si apunta a otro destino lanza ``ValueError``.
        """
        loaded: list[str] = []
        for ep in importlib.metadata.entry_points(group=group):
            existing = self._entries.get(ep.name)
            if existing is not None:
                if existing.target == ep.value:
                    continue
                raise ValueError(
                    f"conflicto en entry point {ep.name!r}: ya registrado con "
                    f"{existing.target!r}, el entry point apunta a {ep.value!r}"
                )
            self.register_target(ep.name, ep.value)
            loaded.append(ep.name)
        return tuple(sorted(loaded))

    def ids(self) -> tuple[str, ...]:
        """Identificadores registrados en orden alfabético (no importa destinos perezosos)."""
        return tuple(sorted(self._entries))

    def entry(self, experiment_id: str) -> ExperimentEntry:
        """Metadatos de registro de ``experiment_id`` sin importarlo."""
        try:
            return self._entries[experiment_id]
        except KeyError:
            raise KeyError(f"experimento no registrado: {experiment_id}") from None

    def get(self, experiment_id: str) -> Experiment:
        """Resuelve y devuelve el experimento ``experiment_id``, verificando su protocolo."""
        cached = self._cache.get(experiment_id)
        if cached is not None:
            return cached
        entry = self.entry(experiment_id)
        resolved = self._resolve(entry)
        self._cache[experiment_id] = resolved
        return resolved

    def _resolve(self, entry: ExperimentEntry) -> Experiment:
        if entry.experiment is not None:
            return entry.experiment
        if entry.factory is not None:
            return _validate_experiment(entry.id, entry.factory())
        if entry.target is None:  # pragma: no cover - invariante de ExperimentEntry
            raise ValueError(f"entrada sin destino para {entry.id!r}")
        module_name, attr_path = _parse_target(entry.target)
        module = importlib.import_module(module_name)
        obj: object = module
        for part in attr_path.split("."):
            obj = getattr(obj, part)
        instance = cast("Callable[[], object]", obj)() if callable(obj) else obj
        return _validate_experiment(entry.id, instance)


def default_registry(*, include_entry_points: bool = True) -> ExperimentRegistry:
    """Catálogo con los experimentos integrados de UMBRAL y, opcionalmente, entry points."""
    registry = ExperimentRegistry(
        ExperimentEntry(id=exp_id, target=target) for exp_id, target in BUILTIN_EXPERIMENTS
    )
    if include_entry_points:
        registry.load_entry_points()
    return registry
