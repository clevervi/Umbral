"""Tests de la sonda del runner (#11).

No requieren el paquete ``umbral``: ``uv run --no-project --with pytest pytest tests/scripts``.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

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
