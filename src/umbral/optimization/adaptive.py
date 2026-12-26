"""Propuestas explicables de ajuste de ``selection_rules.toml`` basadas en evidencia (#53, M6).

Ajusta las reglas declarativas de selección de backend (#37) a partir de la evidencia
reproducible acumulada en :class:`~umbral.optimization.knowledge.KnowledgeBase` (#52):

- **Nunca aplica cambios en caliente:** genera un nuevo texto TOML validado, un diff
  unificado acotado estrictamente a ``src/umbral/engines/selection_rules.toml`` (UMBRAL-0007,
  UMBRAL-0014) y un informe Markdown listo para PR.
- **Solo usa evidencia ``accepted``** (corrección ``pass``, mejora A/B ``improved`` y
  ``>= 2`` ``run_id`` independientes) cuya versión de motor siga vigente.
- **Cada cambio propuesto referencia explícitamente** los ``entry_id``, ``run_id`` y commits
  que lo justifican, conservando la explicabilidad de cada regla.
"""

from __future__ import annotations

import difflib
import json
import math
import statistics
import tomllib
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Final, Literal, cast

from umbral.core.contracts import JSONValue
from umbral.optimization.knowledge import (
    MIN_INDEPENDENT_RUNS,
    EvidenceRun,
    KnowledgeBase,
    KnowledgeEntry,
)
from umbral.optimization.space import validate_target_path

__all__ = [
    "DEFAULT_MIN_RELATIVE_GAIN",
    "SELECTION_RULES_PATH",
    "RuleAdaptationProposal",
    "RuleChange",
    "RuleChangeKind",
    "propose_rule_updates",
    "render_adaptation_report",
    "render_selection_rules_toml",
]

SELECTION_RULES_PATH: Final = "src/umbral/engines/selection_rules.toml"
"""Ruta canónica allowlisted de la tabla de selección de backend (#37, UMBRAL-0014)."""

DEFAULT_MIN_RELATIVE_GAIN: Final = 0.05
"""Ganancia relativa mínima (5 %) exigida para proponer un cambio de prioridad entre reglas."""

RuleChangeKind = Literal["reorder", "update_threshold"]

_VALID_METHODS: Final[frozenset[str]] = frozenset(
    {"statevector", "density-matrix", "mps", "stabilizer", "tn-contract"}
)
_VALID_PRECISIONS: Final[frozenset[str]] = frozenset({"complex64", "complex128"})
_THRESHOLD_FIELDS: Final[frozenset[str]] = frozenset(
    {"min_qubits", "max_qubits", "min_depth", "max_depth"}
)
_RULE_KEY_ORDER: Final[tuple[str, ...]] = (
    "name",
    "clifford",
    "min_qubits",
    "max_qubits",
    "time_max_qubits",
    "min_depth",
    "max_depth",
    "require_shots",
    "engine",
    "method",
    "precision",
    "rationale",
)
_ALLOWED_RULE_KEYS: Final[frozenset[str]] = frozenset(_RULE_KEY_ORDER)

RuleTable = dict[str, JSONValue]


@dataclass(frozen=True, slots=True)
class RuleChange:
    """Un cambio individual propuesto sobre ``selection_rules.toml`` con evidencia trazable."""

    kind: RuleChangeKind
    rule_name: str
    summary: str
    before: str
    after: str
    supporting_entry_ids: tuple[str, ...]
    supporting_run_ids: tuple[str, ...]
    commit_shas: tuple[str, ...]
    observed_gain: float

    def __post_init__(self) -> None:
        if not self.rule_name.strip() or not self.summary.strip():
            raise ValueError("RuleChange requiere rule_name y summary no vacíos")
        if not self.supporting_entry_ids:
            raise ValueError("cada propuesta de regla debe citar al menos un entry_id")
        if len(set(self.supporting_run_ids)) < MIN_INDEPENDENT_RUNS:
            raise ValueError(
                f"cada propuesta de regla requiere >= {MIN_INDEPENDENT_RUNS} run_id independientes"
            )
        if not math.isfinite(self.observed_gain):
            raise ValueError("observed_gain debe ser finito")


@dataclass(frozen=True, slots=True)
class RuleAdaptationProposal:
    """Propuesta inmutable de actualización de ``selection_rules.toml`` para revisión en PR."""

    target_path: str
    changes: tuple[RuleChange, ...]
    original_toml: str
    proposed_toml: str
    diff_text: str
    report_markdown: str

    def __post_init__(self) -> None:
        normalized = validate_target_path(self.target_path)
        object.__setattr__(self, "target_path", normalized)

    @property
    def has_changes(self) -> bool:
        return bool(self.changes)


def _validate_rule_bounds(idx: int, raw: Mapping[str, JSONValue]) -> None:
    for ikey, minimum in (
        ("min_qubits", 1),
        ("max_qubits", 1),
        ("time_max_qubits", 1),
        ("min_depth", 0),
        ("max_depth", 0),
    ):
        ival = raw.get(ikey)
        if ival is not None and (
            isinstance(ival, bool) or not isinstance(ival, int) or ival < minimum
        ):
            raise ValueError(f"rule[{idx}]: {ikey} debe ser entero >= {minimum}")

    min_q = raw.get("min_qubits")
    max_q = raw.get("max_qubits")
    if isinstance(min_q, int) and isinstance(max_q, int) and min_q > max_q:
        raise ValueError(f"rule[{idx}]: min_qubits ({min_q}) > max_qubits ({max_q})")
    time_q = raw.get("time_max_qubits")
    if isinstance(min_q, int) and isinstance(time_q, int) and min_q > time_q:
        raise ValueError(f"rule[{idx}]: min_qubits ({min_q}) > time_max_qubits ({time_q})")

    min_d = raw.get("min_depth")
    max_d = raw.get("max_depth")
    if isinstance(min_d, int) and isinstance(max_d, int) and min_d > max_d:
        raise ValueError(f"rule[{idx}]: min_depth ({min_d}) > max_depth ({max_d})")


def _validate_rule_table(idx: int, raw: Mapping[str, JSONValue]) -> RuleTable:
    unknown = sorted(set(raw) - _ALLOWED_RULE_KEYS)
    if unknown:
        raise ValueError(f"rule[{idx}]: claves desconocidas {unknown}")
    for req in ("name", "engine", "method", "precision", "rationale"):
        val = raw.get(req)
        if not isinstance(val, str) or not val.strip():
            raise ValueError(f"rule[{idx}]: falta cadena no vacía {req!r}")
    if raw["method"] not in _VALID_METHODS:
        raise ValueError(f"rule[{idx}]: method inválido {raw['method']!r}")
    if raw["precision"] not in _VALID_PRECISIONS:
        raise ValueError(f"rule[{idx}]: precision inválida {raw['precision']!r}")

    for bkey in ("clifford", "require_shots"):
        bval = raw.get(bkey)
        if bval is not None and not isinstance(bval, bool):
            raise ValueError(f"rule[{idx}]: {bkey} debe ser booleano")

    _validate_rule_bounds(idx, raw)
    return dict(raw)


def _parse_rules_document(toml_text: str) -> tuple[int, list[RuleTable]]:
    parsed = cast("dict[str, JSONValue]", tomllib.loads(toml_text))
    selection_raw = parsed.get("selection")
    schema_version = 1
    if isinstance(selection_raw, dict):
        sv = selection_raw.get("schema_version", 1)
        if isinstance(sv, bool) or not isinstance(sv, int) or sv < 1:
            raise ValueError(f"selection.schema_version inválido: {sv!r}")
        schema_version = sv

    raw_rules = parsed.get("rule")
    if not isinstance(raw_rules, list) or not raw_rules:
        raise ValueError("la tabla de selección debe definir al menos una entrada [[rule]]")

    rules: list[RuleTable] = []
    seen_names: set[str] = set()
    for idx, item in enumerate(raw_rules):
        if not isinstance(item, dict):
            raise ValueError(f"rule[{idx}] debe ser una tabla TOML")
        table = _validate_rule_table(idx, cast("Mapping[str, JSONValue]", item))
        name = str(table["name"])
        if name in seen_names:
            raise ValueError(f"nombre de regla duplicado: {name!r}")
        seen_names.add(name)
        rules.append(table)
    return schema_version, rules


def _format_toml_scalar(value: JSONValue) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float):
        return repr(value)
    if isinstance(value, str):
        return json.dumps(value, ensure_ascii=False)
    raise ValueError(f"valor TOML no soportado en selection_rules: {value!r}")


def render_selection_rules_toml(
    rules: Sequence[Mapping[str, JSONValue]],
    *,
    schema_version: int = 1,
    header_comments: Sequence[str] = (),
) -> str:
    """Serializa una tabla de reglas de selección en TOML determinista y validable."""
    validated = [_validate_rule_table(idx, rule) for idx, rule in enumerate(rules)]
    lines: list[str] = []
    if header_comments:
        lines.extend(header_comments)
        lines.append("")
    else:
        lines.extend(
            (
                "# Reglas declarativas de selección de backend y método (#37, #53).",
                "# Propuesta generada desde evidencia acumulada; requiere revisión humana en PR.",
                "",
            )
        )
    lines.append("[selection]")
    lines.append(f"schema_version = {schema_version}")
    for rule in validated:
        lines.append("")
        lines.append("[[rule]]")
        for key in _RULE_KEY_ORDER:
            if key in rule and rule[key] is not None:
                lines.append(f"{key} = {_format_toml_scalar(rule[key])}")
    lines.append("")
    rendered = "\n".join(lines)
    # Garantiza round-trip sintáctico y semántico antes de devolver el texto.
    _parse_rules_document(rendered)
    return rendered


def _extract_leading_comments(toml_text: str) -> tuple[str, ...]:
    comments: list[str] = []
    for line in toml_text.splitlines():
        stripped = line.strip()
        if not stripped:
            if comments:
                break
            continue
        if stripped.startswith("#"):
            comments.append(line)
        else:
            break
    return tuple(comments)


def _regime_signature(rule: Mapping[str, JSONValue]) -> tuple[object, ...]:
    """Firma del dominio de circuito donde compiten dos reglas del mismo método."""
    return (
        rule.get("clifford"),
        rule.get("min_qubits"),
        rule.get("max_qubits"),
        rule.get("time_max_qubits"),
        rule.get("min_depth"),
        rule.get("max_depth"),
        rule.get("require_shots"),
        rule.get("method"),
    )


def _eligible_entries(
    kb: KnowledgeBase,
    *,
    experiment_id: str | None = None,
    current_engine_versions: Mapping[str, str] | None = None,
) -> list[KnowledgeEntry]:
    result: list[KnowledgeEntry] = []
    for entry in kb.entries():
        if entry.status != "accepted":
            continue
        if experiment_id is not None and entry.env_key.experiment_id != experiment_id:
            continue
        if current_engine_versions is not None:
            expected_ver = current_engine_versions.get(entry.env_key.engine_name)
            if expected_ver is not None and entry.env_key.engine_version != expected_ver:
                continue
        result.append(entry)
    return result


def _qualifying_runs(entries: Sequence[KnowledgeEntry]) -> list[EvidenceRun]:
    by_id: dict[str, EvidenceRun] = {}
    for entry in entries:
        for run in entry.evidence_runs:
            if run.qualifies_for_acceptance():
                by_id[run.run_id] = run
    return [by_id[rid] for rid in sorted(by_id)]


def _compare_engine_evidence(
    incumbent_entries: Sequence[KnowledgeEntry],
    challenger_entries: Sequence[KnowledgeEntry],
) -> tuple[float, tuple[str, ...], tuple[str, ...], tuple[str, ...]] | None:
    """Devuelve ``(gain, entry_ids, run_ids, commit_shas)`` si el aspirante supera al titular."""
    inc_runs = _qualifying_runs(incumbent_entries)
    chal_runs = _qualifying_runs(challenger_entries)
    if len(inc_runs) < MIN_INDEPENDENT_RUNS or len(chal_runs) < MIN_INDEPENDENT_RUNS:
        return None

    inc_walls = [
        r.metrics["wall_s"] for r in inc_runs if "wall_s" in r.metrics and r.metrics["wall_s"] > 0
    ]
    chal_walls = [
        r.metrics["wall_s"] for r in chal_runs if "wall_s" in r.metrics and r.metrics["wall_s"] > 0
    ]

    if len(inc_walls) >= MIN_INDEPENDENT_RUNS and len(chal_walls) >= MIN_INDEPENDENT_RUNS:
        inc_med = statistics.median(inc_walls)
        chal_med = statistics.median(chal_walls)
        gain = (inc_med - chal_med) / inc_med
    else:
        inc_rels = [r.relative_change for r in inc_runs if r.relative_change is not None]
        chal_rels = [r.relative_change for r in chal_runs if r.relative_change is not None]
        if len(inc_rels) < MIN_INDEPENDENT_RUNS or len(chal_rels) < MIN_INDEPENDENT_RUNS:
            return None
        # Cambio relativo más negativo significa mayor reducción de tiempo frente al baseline.
        gain = statistics.median(inc_rels) - statistics.median(chal_rels)

    entry_ids = tuple(sorted({e.entry_id for e in (*incumbent_entries, *challenger_entries)}))
    run_ids = tuple(sorted({r.run_id for r in (*inc_runs, *chal_runs)}))
    commits = tuple(sorted({r.commit_sha for r in (*inc_runs, *chal_runs) if r.commit_sha}))
    return gain, entry_ids, run_ids, commits


def _apply_entry_thresholds(
    by_name: Mapping[str, RuleTable],
    entry: KnowledgeEntry,
    applied_keys: set[tuple[str, str]],
) -> list[RuleChange]:
    runs = _qualifying_runs((entry,))
    if len(runs) < MIN_INDEPENDENT_RUNS:
        return []
    run_ids = tuple(r.run_id for r in runs)
    commits = tuple(sorted({r.commit_sha for r in runs if r.commit_sha}))
    gain = max(0.0, -entry.mean_relative_change())

    changes: list[RuleChange] = []
    for param_key in sorted(entry.candidate):
        if "." not in param_key:
            continue
        rule_name, field = param_key.split(".", maxsplit=1)
        if rule_name not in by_name or field not in _THRESHOLD_FIELDS:
            continue
        if (rule_name, field) in applied_keys:
            continue
        raw_val = entry.candidate[param_key]
        if isinstance(raw_val, bool) or not isinstance(raw_val, int):
            raise ValueError(
                f"umbral {param_key!r} en entry {entry.entry_id} debe ser entero; "
                f"recibido {raw_val!r}"
            )
        rule = by_name[rule_name]
        old_val = rule.get(field)
        if old_val == raw_val:
            continue

        updated = dict(rule)
        updated[field] = raw_val
        _validate_rule_table(0, updated)
        rule[field] = raw_val
        applied_keys.add((rule_name, field))
        changes.append(
            RuleChange(
                kind="update_threshold",
                rule_name=rule_name,
                summary=(
                    f"Ajustar umbral {rule_name}.{field} de {old_val} a {raw_val} "
                    f"según entrada aceptada {entry.entry_id} ({entry.env_key.experiment_id})"
                ),
                before=f"{rule_name}.{field} = {old_val}",
                after=f"{rule_name}.{field} = {raw_val}",
                supporting_entry_ids=(entry.entry_id,),
                supporting_run_ids=run_ids,
                commit_shas=commits,
                observed_gain=gain,
            )
        )
    return changes


def _apply_threshold_updates(
    rules: list[RuleTable],
    entries: Sequence[KnowledgeEntry],
) -> list[RuleChange]:
    by_name = {str(r["name"]): r for r in rules}
    direct_entries = [e for e in entries if e.target_path == SELECTION_RULES_PATH]
    direct_entries.sort(key=lambda e: (e.mean_relative_change(), e.entry_id))

    changes: list[RuleChange] = []
    applied_keys: set[tuple[str, str]] = set()
    for entry in direct_entries:
        changes.extend(_apply_entry_thresholds(by_name, entry, applied_keys))
    return changes


def _find_best_challenger(
    rules: Sequence[RuleTable],
    incumbent_idx: int,
    by_engine: Mapping[str, Sequence[KnowledgeEntry]],
    min_relative_gain: float,
) -> tuple[int, tuple[float, tuple[str, ...], tuple[str, ...], tuple[str, ...]]] | None:
    incumbent = rules[incumbent_idx]
    sig = _regime_signature(incumbent)
    inc_engine = str(incumbent["engine"])
    inc_entries = by_engine.get(inc_engine, ())
    if not inc_entries:
        return None

    best_j: int | None = None
    best_cmp: tuple[float, tuple[str, ...], tuple[str, ...], tuple[str, ...]] | None = None
    for j in range(incumbent_idx + 1, len(rules)):
        challenger = rules[j]
        if _regime_signature(challenger) != sig:
            continue
        chal_engine = str(challenger["engine"])
        if chal_engine == inc_engine:
            continue
        chal_entries = by_engine.get(chal_engine, ())
        if not chal_entries:
            continue
        cmp_res = _compare_engine_evidence(inc_entries, chal_entries)
        if cmp_res is None or cmp_res[0] < min_relative_gain:
            continue
        if best_cmp is None or cmp_res[0] > best_cmp[0]:
            best_j = j
            best_cmp = cmp_res
    if best_j is None or best_cmp is None:
        return None
    return best_j, best_cmp


def _apply_priority_reorders(
    rules: list[RuleTable],
    entries: Sequence[KnowledgeEntry],
    *,
    min_relative_gain: float,
) -> list[RuleChange]:
    by_engine: dict[str, list[KnowledgeEntry]] = {}
    for entry in entries:
        by_engine.setdefault(entry.env_key.engine_name, []).append(entry)

    changes: list[RuleChange] = []
    idx = 0
    while idx < len(rules):
        match = _find_best_challenger(rules, idx, by_engine, min_relative_gain)
        if match is None:
            idx += 1
            continue
        best_j, (gain, entry_ids, run_ids, commits) = match
        incumbent = rules[idx]
        promoted = rules.pop(best_j)
        rules.insert(idx, promoted)
        inc_name = str(incumbent["name"])
        inc_engine = str(incumbent["engine"])
        chal_name = str(promoted["name"])
        chal_engine = str(promoted["engine"])
        changes.append(
            RuleChange(
                kind="reorder",
                rule_name=chal_name,
                summary=(
                    f"Promover regla '{chal_name}' ({chal_engine}) por delante de "
                    f"'{inc_name}' ({inc_engine}): mejora mediana observada de "
                    f"{gain * 100.0:.1f} % en {len(run_ids)} ejecuciones independientes"
                ),
                before=f"orden: {inc_name} -> {chal_name}",
                after=f"orden: {chal_name} -> {inc_name}",
                supporting_entry_ids=entry_ids,
                supporting_run_ids=run_ids,
                commit_shas=commits,
                observed_gain=gain,
            )
        )
        idx += 2
    return changes


def render_adaptation_report(
    changes: Sequence[RuleChange],
    *,
    entries_by_id: Mapping[str, KnowledgeEntry],
    target_path: str = SELECTION_RULES_PATH,
) -> str:
    """Genera el informe Markdown explicable para el PR de ajuste de reglas (#53)."""
    if not changes:
        return (
            "## Propuesta de selección adaptativa de backend (#53)\n\n"
            f"- **Archivo objetivo:** `{target_path}`\n"
            "- **Resultado:** sin cambios propuestos (la evidencia acumulada no supera el "
            "umbral mínimo o no alcanza `>= 2` ejecuciones independientes aceptadas).\n"
        )

    lines = [
        "## Propuesta de selección adaptativa de backend (#53)",
        "",
        f"- **Archivo objetivo:** `{target_path}` (allowlisted según UMBRAL-0007 / UMBRAL-0014)",
        "- **Aplicación en caliente:** deshabilitada; los cambios se proponen únicamente por PR.",
        f"- **Cambios propuestos:** {len(changes)}",
        "",
        "### Cambios propuestos",
        "",
        "| Tipo | Regla | Antes | Después | Ganancia | Ensayos (`run_id`) |",
        "|---|---|---|---|---:|---|",
    ]
    cited_entries: dict[str, KnowledgeEntry] = {}
    for ch in changes:
        run_list = ", ".join(f"`{rid}`" for rid in ch.supporting_run_ids)
        lines.append(
            f"| `{ch.kind}` | `{ch.rule_name}` | `{ch.before}` | `{ch.after}` | "
            f"{ch.observed_gain * 100.0:.1f} % | {run_list} |"
        )
        for eid in ch.supporting_entry_ids:
            if eid in entries_by_id:
                cited_entries[eid] = entries_by_id[eid]

    header_row = (
        "| `entry_id` | Experimento | Motor / versión | `run_id` | "
        "Commit | Veredicto | `p_value` | Cambio rel. |"
    )
    lines.extend(
        (
            "",
            "### Evidencia trazable de la base de conocimiento (#52)",
            "",
            header_row,
            "|---|---|---|---|---|---|---:|---:|",
        )
    )
    for eid in sorted(cited_entries):
        entry = cited_entries[eid]
        ek = entry.env_key
        for run in entry.evidence_runs:
            if not run.qualifies_for_acceptance():
                continue
            rel_txt = (
                "n/a" if run.relative_change is None else f"{run.relative_change * 100.0:+.2f} %"
            )
            commit_txt = f"`{run.commit_sha[:12]}`" if run.commit_sha else "n/a"
            verdict_txt = f"`{run.verdict_status}`/`{run.comparison_verdict}`"
            lines.append(
                f"| `{eid}` | `{ek.experiment_id}` | `{ek.engine_name}` `{ek.engine_version}` | "
                f"`{run.run_id}` | {commit_txt} | {verdict_txt} | "
                f"{run.p_value:.4g} | {rel_txt} |"
            )

    lines.extend(
        (
            "",
            "### Verificación requerida antes de fusionar",
            "- [ ] Revisión humana de la explicabilidad de cada regla modificada.",
            "- [ ] Re-ejecución de `ci.yml` y `security.yml` en verde (sin auto-merge).",
            "",
        )
    )
    return "\n".join(lines)


def propose_rule_updates(
    current_rules_toml: str,
    knowledge_base: KnowledgeBase,
    *,
    experiment_id: str | None = None,
    current_engine_versions: Mapping[str, str] | None = None,
    min_relative_gain: float = DEFAULT_MIN_RELATIVE_GAIN,
) -> RuleAdaptationProposal:
    """Propone cambios en ``selection_rules.toml`` desde evidencia ``accepted`` (#53).

    Nunca modifica archivos en disco: devuelve el nuevo TOML, un diff unificado allowlisted
    y un informe Markdown donde cada propuesta referencia explícitamente los ensayos que la
    justifican.
    """
    normalized_target = validate_target_path(SELECTION_RULES_PATH)
    if not math.isfinite(min_relative_gain) or min_relative_gain < 0.0:
        raise ValueError(f"min_relative_gain debe ser finito >= 0; recibido {min_relative_gain!r}")

    schema_version, rules = _parse_rules_document(current_rules_toml)
    header = _extract_leading_comments(current_rules_toml)
    eligible = _eligible_entries(
        knowledge_base,
        experiment_id=experiment_id,
        current_engine_versions=current_engine_versions,
    )
    entries_by_id = {e.entry_id: e for e in eligible}

    updated_rules = [dict(r) for r in rules]
    changes: list[RuleChange] = []
    changes.extend(_apply_threshold_updates(updated_rules, eligible))
    changes.extend(
        _apply_priority_reorders(
            updated_rules,
            eligible,
            min_relative_gain=min_relative_gain,
        )
    )

    if not changes:
        report = render_adaptation_report(
            (),
            entries_by_id=entries_by_id,
            target_path=normalized_target,
        )
        return RuleAdaptationProposal(
            target_path=normalized_target,
            changes=(),
            original_toml=current_rules_toml,
            proposed_toml=current_rules_toml,
            diff_text="",
            report_markdown=report,
        )

    proposed_toml = render_selection_rules_toml(
        updated_rules,
        schema_version=schema_version,
        header_comments=header,
    )
    diff_lines = list(
        difflib.unified_diff(
            current_rules_toml.splitlines(keepends=True),
            proposed_toml.splitlines(keepends=True),
            fromfile=f"a/{normalized_target}",
            tofile=f"b/{normalized_target}",
        )
    )
    diff_text = f"diff --git a/{normalized_target} b/{normalized_target}\n" + "".join(diff_lines)
    report = render_adaptation_report(
        changes,
        entries_by_id=entries_by_id,
        target_path=normalized_target,
    )
    return RuleAdaptationProposal(
        target_path=normalized_target,
        changes=tuple(changes),
        original_toml=current_rules_toml,
        proposed_toml=proposed_toml,
        diff_text=diff_text,
        report_markdown=report,
    )
