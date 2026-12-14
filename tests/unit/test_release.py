"""Pruebas del proceso de release, SBOM CycloneDX y workflow ``release.yml`` (#65)."""

from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT / "scripts"))

import release_artifacts as ra  # noqa: E402

RELEASE_WORKFLOW = REPO_ROOT / ".github" / "workflows" / "release.yml"


def test_pyproject_version_is_valid_semver_and_in_changelog() -> None:
    version = ra.read_project_version(REPO_ROOT / "pyproject.toml")
    assert version == "0.1.0"
    ra.validate_tag_matches_version("v0.1.0", version)
    with pytest.raises(ValueError, match="no coincide"):
        ra.validate_tag_matches_version("v0.2.0", version)

    changelog = (REPO_ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
    notes = ra.extract_changelog_section(changelog, version)
    assert f"## [{version}]" in notes
    assert "### Añadido" in notes
    with pytest.raises(ValueError, match="no contiene"):
        ra.extract_changelog_section(changelog, "9.9.9")


def test_cyclonedx_sbom_and_cli_artifacts_generation(tmp_path: Path) -> None:
    sbom = ra.generate_cyclonedx_sbom(
        REPO_ROOT / "pyproject.toml",
        REPO_ROOT / "uv.lock",
        commit_sha="a" * 40,
    )
    assert sbom["bomFormat"] == "CycloneDX"
    assert sbom["specVersion"] == "1.5"
    components = sbom["components"]
    assert isinstance(components, list)
    names = {c["name"] for c in components if isinstance(c, dict)}
    assert "jsonschema" in names
    assert "numpy" in names
    assert "umbral" not in names

    dist = tmp_path / "dist"
    dist.mkdir()
    whl = dist / "umbral-0.1.0-py3-none-any.whl"
    sdist = dist / "umbral-0.1.0.tar.gz"
    whl.write_bytes(b"fake-wheel-bytes")
    sdist.write_bytes(b"fake-sdist-bytes")

    rc = ra.main(
        [
            "--repo-root",
            str(REPO_ROOT),
            "--dist-dir",
            str(dist),
            "--tag",
            "v0.1.0",
            "--commit-sha",
            "b" * 40,
        ]
    )
    assert rc == 0
    notes_path = dist / "release-notes.md"
    sbom_path = dist / "umbral-0.1.0-sbom.cdx.json"
    sums_path = dist / "SHA256SUMS.txt"
    assert notes_path.exists()
    assert sbom_path.exists()
    assert sums_path.exists()

    loaded_sbom = json.loads(sbom_path.read_text(encoding="utf-8"))
    assert loaded_sbom["bomFormat"] == "CycloneDX"

    # Comprobar cada suma SHA-256 generada.
    lines = sums_path.read_text(encoding="utf-8").strip().splitlines()
    assert len(lines) == 3
    for line in lines:
        expected_hex, filename = line.split("  ", maxsplit=1)
        actual_hex = hashlib.sha256((dist / filename).read_bytes()).hexdigest()
        assert actual_hex == expected_hex


def test_release_workflow_security_and_clean_wheel_verification() -> None:
    text = RELEASE_WORKFLOW.read_text(encoding="utf-8")
    code = "\n".join(line for line in text.splitlines() if not line.lstrip().startswith("#"))
    assert "permissions: {}" in code
    assert "secrets." not in code
    assert "pypi" not in code.lower()
    assert "test_conformance.py" in code
    assert "sha256sum -c SHA256SUMS.txt" in code
    assert "--verify-tag" in code

    build_part, publish_part = code.split("\n  publish:\n", 1)
    assert "contents: write" not in build_part
    assert "contents: write" in publish_part
    assert "startsWith(github.ref, 'refs/tags/v')" in publish_part
