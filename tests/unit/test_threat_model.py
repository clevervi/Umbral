"""Invariantes del modelo de amenazas sobre todos los workflows de GitHub Actions (#64).

Comprueba sin dependencias externas (solo stdlib) que cada workflow en
``.github/workflows/*.yml`` está documentado en ``docs/architecture/threat-model.md``
y cumple las garantías de UMBRAL-0005, UMBRAL-0007, UMBRAL-0012 y #64.
"""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
WORKFLOWS_DIR = ROOT / ".github" / "workflows"
THREAT_MODEL = ROOT / "docs" / "architecture" / "threat-model.md"

# Únicos workflows auditados con permiso de escritura acotado a un job concreto.
# Añadir un workflow con `: write` exige actualizar threat-model.md y esta lista.
AUDITED_WRITE_WORKFLOWS = frozenset(
    {
        "autotune.yml",
        "nightly.yml",
        "release.yml",
        "report-regression.yml",
        "report.yml",
        "security.yml",
    }
)

# Único workflow autorizado a leer `secrets.*` (Environment protegido ibm-quantum-open).
AUDITED_SECRET_WORKFLOWS = frozenset({"qpu.yml"})

SHA_USES_RE = re.compile(r"uses:\s+[A-Za-z0-9_.-]+/[A-Za-z0-9_./-]+@[0-9a-f]{40}(\s+#.*)?$")
LOCAL_USES_RE = re.compile(r"uses:\s+\./\.github/workflows/[A-Za-z0-9_.-]+\.yml(\s+#.*)?$")


def _workflows() -> list[Path]:
    paths = sorted(WORKFLOWS_DIR.glob("*.yml"))
    assert paths, "No se encontraron workflows en .github/workflows/"
    return paths


def _strip_comments(text: str) -> str:
    return "\n".join(line for line in text.splitlines() if not line.lstrip().startswith("#"))


def _run_expressions(text: str) -> list[tuple[int, str]]:
    """Devuelve expresiones ``${{ ... }}`` dentro de bloques ``run:``."""
    findings: list[tuple[int, str]] = []
    in_run = False
    run_indent = 0
    for idx, line in enumerate(text.splitlines(), 1):
        stripped = line.lstrip()
        indent = len(line) - len(stripped)
        if re.match(r"^(-\s+)?run:\s*", stripped):
            if "${{" in stripped:
                findings.append((idx, stripped))
            in_run = stripped.endswith(("|", ">", "|-", ">-"))
            run_indent = indent
            continue
        if in_run:
            if stripped and indent <= run_indent and not stripped.startswith("#"):
                in_run = False
            elif "${{" in line:
                findings.append((idx, stripped))
    return findings


def test_every_workflow_is_documented_in_threat_model() -> None:
    doc = THREAT_MODEL.read_text(encoding="utf-8")
    for wf in _workflows():
        assert f"`{wf.name}`" in doc, f"Falta documentar {wf.name} en threat-model.md"


def test_no_dangerous_triggers_or_write_all_anywhere() -> None:
    for wf in _workflows():
        code = _strip_comments(wf.read_text(encoding="utf-8"))
        assert "pull_request_target" not in code, wf.name
        assert "workflow_run" not in code, wf.name
        assert "write-all" not in code, wf.name
        assert re.search(r"^permissions:\s*\{\}\s*$", code, flags=re.MULTILINE), (
            f"{wf.name} debe declarar `permissions: {{}}` a nivel superior"
        )


def test_all_third_party_actions_pinned_by_full_sha_and_no_persisted_creds() -> None:
    for wf in _workflows():
        text = wf.read_text(encoding="utf-8")
        lines = text.splitlines()
        uses_lines = [
            line.strip()
            for line in lines
            if re.match(r"^\s*(-\s+)?uses:\s+", line) and not line.lstrip().startswith("#")
        ]
        assert uses_lines, wf.name
        for line in uses_lines:
            is_pinned = bool(SHA_USES_RE.search(line))
            is_local = bool(LOCAL_USES_RE.search(line))
            assert is_pinned or is_local, f"{wf.name}: Action no fijada por SHA: {line}"

        checkout_count = sum("actions/checkout@" in line for line in uses_lines)
        code = _strip_comments(text)
        persist_false = code.count("persist-credentials: false")
        assert persist_false == checkout_count, (
            f"{wf.name}: checkout={checkout_count} vs persist-credentials: false={persist_false}"
        )


def test_no_template_injection_in_run_blocks() -> None:
    for wf in _workflows():
        findings = _run_expressions(wf.read_text(encoding="utf-8"))
        assert findings == [], f"{wf.name}: interpolación directa en run: {findings}"


def test_write_permissions_and_secrets_confined_to_audited_workflows() -> None:
    write_workflows: set[str] = set()
    secret_workflows: set[str] = set()
    for wf in _workflows():
        code = _strip_comments(wf.read_text(encoding="utf-8"))
        if re.search(r":\s*write\b", code):
            write_workflows.add(wf.name)
        if "secrets." in code:
            secret_workflows.add(wf.name)

    assert write_workflows == AUDITED_WRITE_WORKFLOWS
    assert secret_workflows == AUDITED_SECRET_WORKFLOWS


def test_cache_saving_restricted_to_ci_push_on_main() -> None:
    for wf in _workflows():
        code = _strip_comments(wf.read_text(encoding="utf-8"))
        if wf.name == "ci.yml":
            cache_enables = code.count("enable-cache: true")
            safe_saves = code.count("save-cache: ${{ github.event_name == 'push' }}")
            assert cache_enables >= 1
            assert safe_saves == cache_enables
        else:
            assert "enable-cache: true" not in code, f"{wf.name} no debe habilitar caché"


def test_zizmor_runs_in_pedantic_mode() -> None:
    for name in ("ci.yml", "security.yml"):
        text = (WORKFLOWS_DIR / name).read_text(encoding="utf-8")
        assert "--persona=pedantic" in text, f"{name} debe ejecutar zizmor en modo estricto"
        assert "--min-severity=low" in text, f"{name} debe fijar --min-severity=low"
