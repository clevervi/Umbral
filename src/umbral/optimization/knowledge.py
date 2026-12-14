"""Base de conocimiento de configuraciones exitosas con invalidación por versión (#52, M6).

Persiste ensayos y configuraciones verificadas indexadas por ``(experimento, motor, versión,
entorno)`` siguiendo el formato JSONL canónico de ``UMBRAL-0013`` (B52):

- Una configuración solo pasa a estado ``accepted`` tras superar corrección (``pass``),
  comparación A/B sin regresión (``improved``) y reproducibilidad en **>= 2 ejecuciones
  independientes** (``run_id`` distintos, ``METHODOLOGY.md`` §3.5).
- Cualquier fallo de corrección o regresión rechaza la configuración (``rejected``).
- Cuando cambia la versión de un motor, :meth:`KnowledgeBase.invalidate_for_engine_version`
  invalida automáticamente las entradas obsoletas y las consultas filtran por versión vigente.
"""

from __future__ import annotations

import hashlib
import json
import math
import os
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Final, Literal, cast

from umbral.benchmarking.compare import ComparisonVerdict
from umbral.core.contracts import Environment, JSONValue, VerdictStatus
from umbral.optimization.space import ParamValue, SearchSpace, validate_target_path

__all__ = [
    "KNOWLEDGE_SCHEMA_VERSION",
    "MIN_INDEPENDENT_RUNS",
    "EntryStatus",
    "EnvironmentKey",
    "EvidenceRun",
    "KnowledgeBase",
    "KnowledgeEntry",
    "KnowledgeQuery",
]

KNOWLEDGE_SCHEMA_VERSION: Final = 1
MIN_INDEPENDENT_RUNS: Final = 2
"""Mínimo de ejecuciones independientes exigidas por METHODOLOGY §3.5 y #52."""

EntryStatus = Literal["candidate", "accepted", "invalidated", "rejected"]


def _nested_str(mapping: Mapping[str, JSONValue], section: str, key: str) -> str:
    block = mapping.get(section)
    if isinstance(block, Mapping):
        val = block.get(key)
        return "" if val is None else str(val)
    return ""


def _utc_now_iso() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


@dataclass(frozen=True, slots=True)
class EnvironmentKey:
    """Clave canónica de contexto ``(experimento, motor, versión, CPU, imagen)``."""

    experiment_id: str
    engine_name: str
    engine_version: str
    cpu_model: str = ""
    runner_image: str = ""

    def __post_init__(self) -> None:
        if not self.experiment_id.strip():
            raise ValueError("experiment_id no puede estar vacío")
        if not self.engine_name.strip():
            raise ValueError("engine_name no puede estar vacío")
        if not self.engine_version.strip():
            raise ValueError("engine_version no puede estar vacío")

    @classmethod
    def from_environment(
        cls,
        experiment_id: str,
        engine_name: str,
        engine_version: str,
        env: Environment,
    ) -> EnvironmentKey:
        """Construye la clave desde un bloque ``environment.v1`` (o heredado)."""
        cpu = _nested_str(env, "cpu", "model")
        img_os = _nested_str(env, "ci", "ImageOS") or _nested_str(env, "runner", "image_os")
        img_ver = _nested_str(env, "ci", "ImageVersion") or _nested_str(
            env, "runner", "image_version"
        )
        runner = f"{img_os}:{img_ver}".strip(":")
        return cls(
            experiment_id=experiment_id,
            engine_name=engine_name,
            engine_version=engine_version,
            cpu_model=cpu,
            runner_image=runner,
        )

    def key_id(self) -> str:
        raw = json.dumps(self.to_dict(), sort_keys=True, separators=(",", ":"), ensure_ascii=False)
        return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]

    def to_dict(self) -> dict[str, JSONValue]:
        return {
            "experiment_id": self.experiment_id,
            "engine_name": self.engine_name,
            "engine_version": self.engine_version,
            "cpu_model": self.cpu_model,
            "runner_image": self.runner_image,
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, JSONValue]) -> EnvironmentKey:
        return cls(
            experiment_id=str(data["experiment_id"]),
            engine_name=str(data["engine_name"]),
            engine_version=str(data["engine_version"]),
            cpu_model=str(data.get("cpu_model", "")),
            runner_image=str(data.get("runner_image", "")),
        )


@dataclass(frozen=True, slots=True)
class EvidenceRun:
    """Evidencia de una ejecución independiente (corrección + comparación A/B)."""

    run_id: str
    commit_sha: str
    verdict_status: VerdictStatus
    comparison_verdict: ComparisonVerdict
    p_value: float
    relative_change: float | None
    metrics: Mapping[str, float]
    recorded_at: str = ""

    def __post_init__(self) -> None:
        if not self.run_id.strip():
            raise ValueError("run_id no puede estar vacío")
        if self.verdict_status not in ("pass", "fail", "inconclusive"):
            raise ValueError(f"verdict_status inválido: {self.verdict_status!r}")
        if self.comparison_verdict not in ("improved", "regressed", "inconclusive"):
            raise ValueError(f"comparison_verdict inválido: {self.comparison_verdict!r}")
        if not math.isfinite(self.p_value) or not 0.0 <= self.p_value <= 1.0:
            raise ValueError(f"p_value fuera de [0, 1]: {self.p_value}")
        if self.relative_change is not None and not math.isfinite(self.relative_change):
            raise ValueError("relative_change debe ser finito o None")
        if not self.recorded_at:
            object.__setattr__(self, "recorded_at", _utc_now_iso())

    def qualifies_for_acceptance(self) -> bool:
        """True únicamente si superó corrección y obtuvo mejora A/B significativa."""
        return self.verdict_status == "pass" and self.comparison_verdict == "improved"

    def to_dict(self) -> dict[str, JSONValue]:
        metrics_map = cast("dict[str, JSONValue]", dict(sorted(self.metrics.items())))
        return {
            "run_id": self.run_id,
            "commit_sha": self.commit_sha,
            "verdict_status": self.verdict_status,
            "comparison_verdict": self.comparison_verdict,
            "p_value": self.p_value,
            "relative_change": self.relative_change,
            "metrics": metrics_map,
            "recorded_at": self.recorded_at,
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, JSONValue]) -> EvidenceRun:
        raw_metrics = data.get("metrics")
        metrics: dict[str, float] = {}
        if isinstance(raw_metrics, Mapping):
            for k, v in raw_metrics.items():
                if isinstance(v, (int, float)) and not isinstance(v, bool):
                    metrics[str(k)] = float(v)
        rel_raw = data.get("relative_change")
        rel = float(rel_raw) if isinstance(rel_raw, (int, float)) else None
        p_raw = data["p_value"]
        if not isinstance(p_raw, (int, float)) or isinstance(p_raw, bool):
            raise ValueError("p_value debe ser numérico")
        return cls(
            run_id=str(data["run_id"]),
            commit_sha=str(data.get("commit_sha", "")),
            verdict_status=cast("VerdictStatus", str(data["verdict_status"])),
            comparison_verdict=cast("ComparisonVerdict", str(data["comparison_verdict"])),
            p_value=float(p_raw),
            relative_change=rel,
            metrics=metrics,
            recorded_at=str(data.get("recorded_at", "")),
        )


def _compute_entry_id(
    env_key: EnvironmentKey,
    target_path: str,
    candidate: Mapping[str, ParamValue],
) -> str:
    canonical = json.dumps(
        {
            "env_key": env_key.key_id(),
            "target_path": target_path,
            "candidate": dict(sorted(candidate.items())),
        },
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:16]


def _classify_entry_status(
    runs: Sequence[EvidenceRun],
    *,
    min_independent_runs: int = MIN_INDEPENDENT_RUNS,
) -> EntryStatus:
    if any(r.verdict_status != "pass" or r.comparison_verdict == "regressed" for r in runs):
        return "rejected"
    qualifying_ids = {r.run_id for r in runs if r.qualifies_for_acceptance()}
    if len(qualifying_ids) >= min_independent_runs:
        return "accepted"
    return "candidate"


@dataclass(frozen=True, slots=True)
class KnowledgeEntry:
    """Configuración optimizada junto a su contexto, estado y evidencia acumulada."""

    entry_id: str
    space_name: str
    target_path: str
    env_key: EnvironmentKey
    candidate: Mapping[str, ParamValue]
    status: EntryStatus
    evidence_runs: tuple[EvidenceRun, ...]
    invalidation_reason: str | None = None

    def __post_init__(self) -> None:
        normalized = validate_target_path(self.target_path)
        object.__setattr__(self, "target_path", normalized)

    def mean_relative_change(self) -> float:
        vals = [r.relative_change for r in self.evidence_runs if r.relative_change is not None]
        if not vals:
            return 0.0
        return math.fsum(vals) / len(vals)

    def to_dict(self) -> dict[str, JSONValue]:
        cand_map = cast("dict[str, JSONValue]", dict(sorted(self.candidate.items())))
        runs_list: list[JSONValue] = [r.to_dict() for r in self.evidence_runs]
        return {
            "schema_version": KNOWLEDGE_SCHEMA_VERSION,
            "entry_id": self.entry_id,
            "space_name": self.space_name,
            "target_path": self.target_path,
            "env_key": self.env_key.to_dict(),
            "candidate": cand_map,
            "status": self.status,
            "evidence_runs": runs_list,
            "invalidation_reason": self.invalidation_reason,
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, JSONValue]) -> KnowledgeEntry:
        ver = data.get("schema_version", KNOWLEDGE_SCHEMA_VERSION)
        if ver != KNOWLEDGE_SCHEMA_VERSION:
            raise ValueError(f"schema_version no soportada en KnowledgeEntry: {ver!r}")
        env_raw = data.get("env_key")
        if not isinstance(env_raw, Mapping):
            raise ValueError("KnowledgeEntry sin env_key válido")
        cand_raw = data.get("candidate")
        if not isinstance(cand_raw, Mapping):
            raise ValueError("KnowledgeEntry sin candidate válido")
        cand: dict[str, ParamValue] = {}
        for k, v in cand_raw.items():
            if not isinstance(v, (bool, int, float, str)):
                raise ValueError(f"valor de parámetro inválido para {k!r}: {v!r}")
            cand[str(k)] = v
        runs_raw = data.get("evidence_runs")
        if not isinstance(runs_raw, list):
            raise ValueError("KnowledgeEntry sin evidence_runs válido")
        runs = tuple(
            EvidenceRun.from_dict(cast("Mapping[str, JSONValue]", item))
            for item in runs_raw
            if isinstance(item, Mapping)
        )
        reason_raw = data.get("invalidation_reason")
        return cls(
            entry_id=str(data["entry_id"]),
            space_name=str(data["space_name"]),
            target_path=str(data["target_path"]),
            env_key=EnvironmentKey.from_dict(cast("Mapping[str, JSONValue]", env_raw)),
            candidate=cand,
            status=cast("EntryStatus", str(data["status"])),
            evidence_runs=runs,
            invalidation_reason=None if reason_raw is None else str(reason_raw),
        )


@dataclass(frozen=True, slots=True)
class KnowledgeQuery:
    """Filtros de consulta sobre :class:`KnowledgeBase`."""

    experiment_id: str
    engine_name: str
    engine_version: str | None = None
    cpu_model: str | None = None
    runner_image: str | None = None
    accepted_only: bool = True


def _atomic_write_bytes(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.tmp.{os.getpid()}")
    tmp.write_bytes(data)
    os.replace(tmp, path)


class KnowledgeBase:
    """Repositorio local/versionado de configuraciones verificadas (#52, UMBRAL-0013)."""

    def __init__(self, entries: Sequence[KnowledgeEntry] = ()) -> None:
        self._entries: dict[str, KnowledgeEntry] = {e.entry_id: e for e in entries}

    def __len__(self) -> int:
        return len(self._entries)

    def entries(self) -> tuple[KnowledgeEntry, ...]:
        return tuple(self._entries[k] for k in sorted(self._entries))

    def record_evidence(
        self,
        space: SearchSpace,
        env_key: EnvironmentKey,
        candidate: Mapping[str, object],
        evidence: EvidenceRun,
        *,
        min_independent_runs: int = MIN_INDEPENDENT_RUNS,
    ) -> KnowledgeEntry:
        """Registra una ejecución independiente y promueve a ``accepted`` solo si cumple #52."""
        if isinstance(min_independent_runs, bool) or min_independent_runs < MIN_INDEPENDENT_RUNS:
            raise ValueError(f"min_independent_runs debe ser >= {MIN_INDEPENDENT_RUNS}")
        validated = space.validate_candidate(candidate)
        entry_id = _compute_entry_id(env_key, space.target_path, validated)
        existing = self._entries.get(entry_id)

        by_run: dict[str, EvidenceRun] = {}
        if existing is not None:
            for prev in existing.evidence_runs:
                by_run[prev.run_id] = prev
        by_run[evidence.run_id] = evidence
        merged_runs = tuple(by_run[rid] for rid in sorted(by_run))

        if existing is not None and existing.status == "invalidated":
            status: EntryStatus = "invalidated"
            reason = existing.invalidation_reason
        else:
            status = _classify_entry_status(merged_runs, min_independent_runs=min_independent_runs)
            reason = None

        entry = KnowledgeEntry(
            entry_id=entry_id,
            space_name=space.name,
            target_path=space.target_path,
            env_key=env_key,
            candidate=validated,
            status=status,
            evidence_runs=merged_runs,
            invalidation_reason=reason,
        )
        self._entries[entry_id] = entry
        return entry

    def invalidate_for_engine_version(
        self,
        engine_name: str,
        current_version: str,
    ) -> list[KnowledgeEntry]:
        """Invalida entradas cuya versión del motor difiera de ``current_version`` (#52)."""
        if not current_version.strip():
            raise ValueError("current_version no puede estar vacía")
        invalidated: list[KnowledgeEntry] = []
        for eid, entry in list(self._entries.items()):
            if entry.env_key.engine_name != engine_name:
                continue
            if entry.env_key.engine_version == current_version:
                continue
            if entry.status == "invalidated":
                continue
            updated = replace(
                entry,
                status="invalidated",
                invalidation_reason=(
                    f"versión de {engine_name} cambió: "
                    f"{entry.env_key.engine_version} -> {current_version}"
                ),
            )
            self._entries[eid] = updated
            invalidated.append(updated)
        return invalidated

    def query(self, spec: KnowledgeQuery) -> list[KnowledgeEntry]:
        """Consulta entradas compatibles con ``spec`` ordenadas por mayor mejora media."""
        matches: list[KnowledgeEntry] = []
        for entry in self._entries.values():
            ek = entry.env_key
            if ek.experiment_id != spec.experiment_id or ek.engine_name != spec.engine_name:
                continue
            if spec.engine_version is not None and ek.engine_version != spec.engine_version:
                continue
            if spec.cpu_model is not None and ek.cpu_model != spec.cpu_model:
                continue
            if spec.runner_image is not None and ek.runner_image != spec.runner_image:
                continue
            if spec.accepted_only and entry.status != "accepted":
                continue
            matches.append(entry)
        matches.sort(key=lambda e: (e.mean_relative_change(), e.entry_id))
        return matches

    def best_accepted(self, spec: KnowledgeQuery) -> KnowledgeEntry | None:
        """Devuelve la mejor configuración ``accepted`` para ``spec`` (o ``None``)."""
        strict_spec = replace(spec, accepted_only=True)
        found = self.query(strict_spec)
        return found[0] if found else None

    def save_jsonl(self, path: Path) -> int:
        """Persiste la base de conocimiento en JSON Lines canónico de forma atómica."""
        lines = [
            json.dumps(
                entry.to_dict(),
                sort_keys=True,
                separators=(",", ":"),
                ensure_ascii=False,
                allow_nan=False,
            )
            + "\n"
            for entry in self.entries()
        ]
        _atomic_write_bytes(path, "".join(lines).encode("utf-8"))
        return len(self._entries)

    @classmethod
    def load_jsonl(cls, path: Path) -> KnowledgeBase:
        """Carga una :class:`KnowledgeBase` desde JSON Lines (vacía si no existe)."""
        if not path.exists():
            return cls()
        loaded: list[KnowledgeEntry] = []
        for lineno, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
            stripped = line.strip()
            if not stripped:
                continue
            parsed = json.loads(stripped)
            if not isinstance(parsed, dict):
                raise ValueError(f"{path}:{lineno}: cada línea JSONL debe ser un objeto JSON")
            loaded.append(KnowledgeEntry.from_dict(cast("Mapping[str, JSONValue]", parsed)))
        return cls(loaded)
