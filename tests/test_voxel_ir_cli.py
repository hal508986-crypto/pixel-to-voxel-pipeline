"""Voxel IR CLI（inspect / build）のテスト。"""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SAMPLE = ROOT / "assets_ir" / "samples" / "tower_sample.ir.json"


def _run(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, "-m", "voxel_ir", *args], cwd=ROOT,
                          capture_output=True, text=True)


def test_inspect_lists_params_for_explorers():
    r = _run("inspect", str(SAMPLE), "--json")
    assert r.returncode == 0, r.stderr
    info = json.loads(r.stdout)
    assert info["asset_id"] == "sample_tower"
    assert info["params"]["h"]["min"] == 4 and info["params"]["h"]["explorable"] is True
    assert info["sockets"] == ["top"]
    assert info["palette"] == ["stone", "orb"]


def test_build_writes_summary_with_sha(tmp_path):
    r = _run("build", str(SAMPLE), "--param", "h=20", "--out-dir", str(tmp_path), "--backend", "numpy")
    assert r.returncode == 0, r.stderr
    summary = json.loads((tmp_path / "sample_tower.summary.json").read_text(encoding="utf-8"))
    assert summary["backend"] == "numpy"
    assert summary["params"]["h"] == 20.0
    assert len(summary["sha256"]) == 64 and summary["voxels"] > 0


def test_build_rejects_out_of_range_param(tmp_path):
    r = _run("build", str(SAMPLE), "--param", "h=999", "--out-dir", str(tmp_path))
    assert r.returncode != 0
    assert "above max" in r.stderr


def test_build_glb_flag_runs_quality_gate(tmp_path):
    import pytest
    sys.path.insert(0, str(ROOT))
    from voxel_ir.export import froxel_available
    if not froxel_available():
        pytest.skip("Froxel 未整備")
    r = _run("build", str(SAMPLE), "--out-dir", str(tmp_path), "--glb")
    assert r.returncode == 0, r.stderr
    s = json.loads((tmp_path / "sample_tower.summary.json").read_text(encoding="utf-8"))
    assert s["quality"]["khronos_errors"] == 0 and Path(s["glb"]).exists()


def test_build_auto_reports_backend_and_matches_numpy(tmp_path):
    a = _run("build", str(SAMPLE), "--out-dir", str(tmp_path / "a"), "--backend", "auto")
    n = _run("build", str(SAMPLE), "--out-dir", str(tmp_path / "n"), "--backend", "numpy")
    assert a.returncode == 0 and n.returncode == 0, a.stderr + n.stderr
    sa, sn = json.loads(a.stdout), json.loads(n.stdout)
    assert sa["backend"] in ("cpp", "numpy") and sa["sha256"] == sn["sha256"]
