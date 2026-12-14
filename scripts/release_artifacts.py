"""Generación reproducible de SBOM CycloneDX, sumas SHA-256 y notas de release (#65).

Utilidad autónoma (solo biblioteca estándar) invocada por ``.github/workflows/release.yml``:

- Valida que la versión declarada en ``pyproject.toml`` cumple SemVer y coincide con el tag
  ``v<version>`` cuando se dispara por tag.
- Extrae las notas exactas de ``CHANGELOG.md`` para ``<version>`` (falla si falta la sección).
- Genera un SBOM CycloneDX 1.5 JSON (``umbral-<version>-sbom.cdx.json``) desde ``uv.lock`` y
  ``pyproject.toml`` sin dependencias ni red.
- Escribe ``SHA256SUMS.txt`` sobre wheel, sdist y SBOM para verificación previa a publicar.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
import tomllib
from collections.abc import Sequence
from pathlib import Path
from typing import Final, cast

SEMVER_RE: Final = re.compile(
    r"^(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)"
    r"(?:-([0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*))?"
    r"(?:\+([0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*))?$"
)


def read_project_version(pyproject_path: Path) -> str:
    """Lee ``project.version`` de ``pyproject.toml`` y valida que cumple SemVer."""
    data = cast("dict[str, object]", tomllib.loads(pyproject_path.read_text(encoding="utf-8")))
    project_raw = data.get("project")
    if not isinstance(project_raw, dict):
        raise ValueError("pyproject.toml no define [project].version")
    project = cast("dict[str, object]", project_raw)
    ver_raw = project.get("version")
    if not isinstance(ver_raw, str):
        raise ValueError("pyproject.toml no define [project].version")
    version = ver_raw.strip()
    if not SEMVER_RE.match(version):
        raise ValueError(f"versión no cumple SemVer 2.0.0: {version!r}")
    return version


def validate_tag_matches_version(tag: str, version: str) -> None:
    """Comprueba que el tag ``v<version>`` coincide exactamente con ``pyproject.toml``."""
    expected = f"v{version}"
    if tag != expected:
        raise ValueError(f"el tag {tag!r} no coincide con pyproject.toml ({expected!r})")


def extract_changelog_section(changelog_text: str, version: str) -> str:
    """Extrae la sección ``## [<version>]`` de ``CHANGELOG.md`` (Keep a Changelog)."""
    header_re = re.compile(rf"^## \[{re.escape(version)}\](?:\s*-\s*\S+)?\s*$")
    lines = changelog_text.splitlines()
    start: int | None = None
    for idx, line in enumerate(lines):
        if header_re.match(line.strip()):
            start = idx
            break
    if start is None:
        raise ValueError(f"CHANGELOG.md no contiene una sección para [{version}]")

    end = len(lines)
    for idx in range(start + 1, len(lines)):
        if lines[idx].startswith("## ["):
            end = idx
            break

    section = "\n".join(lines[start:end]).strip()
    if not section:
        raise ValueError(f"la sección de CHANGELOG.md para [{version}] está vacía")
    return section + "\n"


def generate_cyclonedx_sbom(
    pyproject_path: Path,
    uv_lock_path: Path,
    *,
    commit_sha: str = "",
) -> dict[str, object]:
    """Construye un SBOM CycloneDX 1.5 determinista desde ``pyproject.toml`` y ``uv.lock``."""
    version = read_project_version(pyproject_path)
    lock = cast("dict[str, object]", tomllib.loads(uv_lock_path.read_text(encoding="utf-8")))
    raw_packages = lock.get("package", [])
    if not isinstance(raw_packages, list):
        raise ValueError("uv.lock no contiene una lista [[package]] válida")

    components: list[dict[str, object]] = []
    seen: set[tuple[str, str]] = set()
    for item in cast("list[object]", raw_packages):
        if not isinstance(item, dict):
            continue
        pkg = cast("dict[str, object]", item)
        name = pkg.get("name")
        pkg_ver = pkg.get("version")
        if not isinstance(name, str) or not isinstance(pkg_ver, str):
            continue
        if name == "umbral":
            continue
        key = (name, pkg_ver)
        if key in seen:
            continue
        seen.add(key)
        components.append(
            {
                "type": "library",
                "name": name,
                "version": pkg_ver,
                "purl": f"pkg:pypi/{name}@{pkg_ver}",
            }
        )
    components.sort(key=lambda c: (str(c["name"]).lower(), str(c["version"])))

    metadata_comp: dict[str, object] = {
        "type": "application",
        "name": "umbral",
        "version": version,
        "licenses": [{"license": {"id": "Apache-2.0"}}],
        "purl": f"pkg:pypi/umbral@{version}",
    }
    if commit_sha:
        metadata_comp["properties"] = [{"name": "umbral:git_commit", "value": commit_sha}]

    return {
        "bomFormat": "CycloneDX",
        "specVersion": "1.5",
        "version": 1,
        "metadata": {
            "component": metadata_comp,
        },
        "components": components,
    }


def write_sha256sums(dist_dir: Path, artifact_paths: Sequence[Path]) -> Path:
    """Genera ``SHA256SUMS.txt`` compatible con ``sha256sum -c`` (rutas relativas a ``dist``)."""
    entries: list[str] = []
    for path in sorted(artifact_paths, key=lambda p: p.name):
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        entries.append(f"{digest}  {path.name}")
    out_path = dist_dir / "SHA256SUMS.txt"
    out_path.write_text("\n".join(entries) + "\n", encoding="utf-8")
    return out_path


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Genera SBOM CycloneDX, notas de release y SHA256SUMS.txt (#65)."
    )
    parser.add_argument("--repo-root", type=Path, default=Path("."))
    parser.add_argument("--dist-dir", type=Path, default=Path("dist"))
    parser.add_argument("--tag", default="")
    parser.add_argument("--commit-sha", default="")
    args = parser.parse_args(argv)

    repo_root: Path = args.repo_root
    dist_dir: Path = args.dist_dir
    version = read_project_version(repo_root / "pyproject.toml")
    if args.tag:
        validate_tag_matches_version(args.tag, version)

    changelog_text = (repo_root / "CHANGELOG.md").read_text(encoding="utf-8")
    notes = extract_changelog_section(changelog_text, version)
    dist_dir.mkdir(parents=True, exist_ok=True)
    notes_path = dist_dir / "release-notes.md"
    notes_path.write_text(notes, encoding="utf-8")

    sbom = generate_cyclonedx_sbom(
        repo_root / "pyproject.toml",
        repo_root / "uv.lock",
        commit_sha=str(args.commit_sha),
    )
    sbom_path = dist_dir / f"umbral-{version}-sbom.cdx.json"
    sbom_path.write_text(
        json.dumps(sbom, indent=2, sort_keys=True, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )

    artifacts = [
        *sorted(dist_dir.glob("*.whl")),
        *sorted(dist_dir.glob("*.tar.gz")),
        sbom_path,
    ]
    if not any(p.suffix == ".whl" for p in artifacts):
        raise ValueError(f"no se encontró ningún wheel (.whl) en {dist_dir}")
    if not any(p.name.endswith(".tar.gz") for p in artifacts):
        raise ValueError(f"no se encontró ningún sdist (.tar.gz) en {dist_dir}")

    sums_path = write_sha256sums(dist_dir, artifacts)
    print(f"Release {version}: {len(artifacts)} artefactos verificados -> {sums_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
