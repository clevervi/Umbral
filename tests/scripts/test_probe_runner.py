"""Tests de la sonda del runner (#11).

No requieren el paquete ``umbral``: ``uv run --no-project --with pytest pytest tests/scripts``.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parents[2]
FIXTURES = Path(__file__).resolve().parent / "fixtures"
sys.path.insert(0, str(ROOT / "scripts"))

import probe_runner  # noqa: E402


def _fixture(name: str) -> str:
    return (FIXTURES / name).read_text(encoding="utf-8")


def test_cpuinfo_x86_with_avx512() -> None:
    info = probe_runner.parse_cpuinfo(_fixture("cpuinfo_x86_avx512.txt"))
    assert info["logical_cpus"] == 2
    assert info["model"] == "Intel(R) Xeon(R) Platinum 8370C CPU @ 2.80GHz"
    assert info["avx2"] is True
    assert info["avx512"] is True
    assert info["avx512_flags"] == ["avx512bw", "avx512cd", "avx512dq", "avx512f", "avx512vl"]
    assert info["neon"] is False


def test_cpuinfo_x86_avx2_without_avx512() -> None:
    info = probe_runner.parse_cpuinfo(_fixture("cpuinfo_x86_avx2.txt"))
    assert info["logical_cpus"] == 4
    assert info["model"] == "AMD EPYC 7763 64-Core Processor"
    assert info["avx2"] is True
    assert info["fma"] is True
    assert info["avx512"] is False
    assert info["avx512_flags"] == []


def test_cpuinfo_arm64_infers_model_from_part() -> None:
    info = probe_runner.parse_cpuinfo(_fixture("cpuinfo_arm64.txt"))
    assert info["logical_cpus"] == 2
    assert info["model"] == "Neoverse-N1"
    assert info["neon"] is True
    assert info["sve"] is False
    assert info["avx2"] is False


def test_cpuinfo_unknown_arm_part_is_reported_raw() -> None:
    text = "processor\t: 0\nCPU implementer\t: 0x61\nCPU part\t: 0x022\n"
    assert probe_runner.parse_cpuinfo(text)["model"] == "implementer 0x61 part 0x022"


def test_cpuinfo_empty_input() -> None:
    info = probe_runner.parse_cpuinfo("")
    assert info["logical_cpus"] is None
    assert info["model"] is None
    assert info["avx2"] is False


def test_meminfo_converts_kb_to_bytes() -> None:
    mem = probe_runner.parse_meminfo(_fixture("meminfo.txt"))
    assert mem == {
        "total_bytes": 16379220 * 1024,
        "available_bytes": 15022136 * 1024,
        "swap_total_bytes": 4194300 * 1024,
    }


def test_meminfo_missing_fields_are_none() -> None:
    mem = probe_runner.parse_meminfo("MemTotal: 1024 kB\nGarbage line\nMemAvailable: x kB\n")
    assert mem == {"total_bytes": 1024 * 1024, "available_bytes": None, "swap_total_bytes": None}


def test_os_release() -> None:
    rel = probe_runner.parse_os_release(_fixture("os-release.txt"))
    assert rel["PRETTY_NAME"] == "Ubuntu 24.04.3 LTS"
    assert rel["VERSION_ID"] == "24.04"
    assert rel["ID"] == "ubuntu"


def test_timing_variability_shape() -> None:
    timing = probe_runner.timing_variability(repeats=3, iterations=1000)
    assert timing["repeats"] == 3
    assert len(timing["samples_s"]) == 3
    assert timing["min_s"] <= timing["median_s"] <= timing["max_s"]
    assert timing["cv"] is not None
    assert timing["cv"] >= 0


def test_main_writes_json_and_summary(tmp_path: Path) -> None:
    out = tmp_path / "probe.json"
    summary = tmp_path / "summary.md"
    argv = ["--output", str(out), "--summary", str(summary), "--repeats", "2"]
    assert probe_runner.main([*argv, "--iterations", "100"]) == 0
    data = json.loads(out.read_text(encoding="utf-8"))
    assert data["schema_version"] == probe_runner.SCHEMA_VERSION
    for key in ("cpu", "memory", "disk", "os", "python", "runner", "timing"):
        assert key in data
    assert summary.read_text(encoding="utf-8").startswith("## Sonda del runner")


def test_main_rejects_single_repeat() -> None:
    with pytest.raises(SystemExit):
        probe_runner.main(["--repeats", "1"])


def test_main_annotation_is_single_line_parseable_notice(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    out = tmp_path / "probe.json"
    argv = ["--output", str(out), "--annotation", "--repeats", "2", "--iterations", "100"]
    assert probe_runner.main(argv) == 0
    lines = capsys.readouterr().out.splitlines()
    assert len(lines) == 1
    prefix = "::notice title=runner-probe::"
    assert lines[0].startswith(prefix)
    record = json.loads(_unescape(lines[0].removeprefix(prefix)))
    data = json.loads(out.read_text(encoding="utf-8"))
    assert record == probe_runner.compact_record(data)
    # El artefacto guarda el informe completo, sin la anotación ni el registro compacto.
    assert not out.read_text(encoding="utf-8").startswith("::")
    assert "samples_s" in data["timing"]


def test_compact_record_keys_and_missing_values() -> None:
    record = probe_runner.compact_record(_minimal_probe(model="x"))
    assert list(record) == [
        "schema_version",
        "collected_at",
        "run_id",
        "run_attempt",
        "sha",
        "image_os",
        "image_version",
        "arch",
        "cpu",
        "vcpu",
        "avx2",
        "avx512",
        "ram_total_bytes",
        "ram_available_bytes",
        "disk_free_root_bytes",
        "os",
        "kernel",
        "python",
        "cv",
    ]
    assert record["collected_at"] == "2026-12-01T10:00:00+00:00"
    assert record["image_os"] == "ubuntu24"

    bare = _minimal_probe(model=None)
    bare["runner"] = {}
    bare["disk"] = []
    bare["memory"] = {"total_bytes": None, "available_bytes": None}
    record = probe_runner.compact_record(bare)
    for key in ("run_id", "run_attempt", "sha", "image_os", "image_version", "cpu"):
        assert record[key] is None
    assert record["disk_free_root_bytes"] is None
    assert record["ram_total_bytes"] is None


def test_annotation_escapes_workflow_command_characters() -> None:
    data = _minimal_probe(model="50%\r\nCPU\n::error::inyectado")
    line = probe_runner.annotation_line(data)
    body = line.split("::", 2)[2]
    assert "\n" not in line
    assert "\r" not in line
    assert "%25" in body
    assert "50%" not in body.replace("%25", "")
    assert json.loads(_unescape(body))["cpu"] == "50%\r\nCPU\n::error::inyectado"


def test_annotation_escapes_raw_newlines_if_json_contained_them(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # json.dumps ya codifica los saltos como \n; el escapado protege igualmente la línea.
    monkeypatch.setattr(probe_runner.json, "dumps", lambda *a, **k: '{"a":"x\r\ny%"}')
    line = probe_runner.annotation_line(_minimal_probe(model="x"))
    assert line == '::notice title=runner-probe::{"a":"x%0D%0Ay%25"}'


def test_annotation_requires_output() -> None:
    with pytest.raises(SystemExit):
        probe_runner.main(["--annotation"])


def _unescape(body: str) -> str:
    return body.replace("%0D", "\r").replace("%0A", "\n").replace("%25", "%")


def _minimal_probe(model: str | None) -> dict[str, Any]:
    return {
        "schema_version": 1,
        "collected_at": "2026-12-01T10:00:00+00:00",
        "cpu": {
            "model": model,
            "machine": "x86_64",
            "logical_cpus": 4,
            "avx2": True,
            "avx512": False,
        },
        "memory": {"total_bytes": 16 * 2**30, "available_bytes": 15 * 2**30},
        "disk": [{"path": "/", "free_bytes": 10 * 2**30}],
        "os": {"pretty_name": "Ubuntu 24.04.3 LTS", "kernel": "6.8.0"},
        "python": {"version": "3.12.3"},
        "timing": {"cv": 0.01},
        "runner": {"ImageOS": "ubuntu24", "ImageVersion": "20261201.1", "GITHUB_RUN_ID": "1"},
    }
