"""R06-S03: 欠陥注入が決定論的で、評価器が（検出できるものは）検出すること。"""
import hashlib
import json

import pytest

from research.r06_qa import defects as d
from research.r06_qa.gate import evaluate_asset


@pytest.fixture(scope="module")
def ref_glb(tmp_path_factory):
    from scripts import build_voxel_base3h_ref as ref
    out = tmp_path_factory.mktemp("ref")
    ref.build_all(out)
    return out / "voxel_base3h_ref.glb"


def _codes(r):
    return {f["code"] for f in r["hard_failures"] + r["warnings"] + r["shadow_findings"]}


def _sha(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()


def test_injection_is_deterministic(ref_glb, tmp_path):
    d.scale_part(ref_glb, tmp_path / "a.glb", "Head")
    d.scale_part(ref_glb, tmp_path / "b.glb", "Head")
    assert _sha(tmp_path / "a.glb") == _sha(tmp_path / "b.glb") != _sha(ref_glb)


def test_mixel_detected_as_shadow(ref_glb, tmp_path):
    d.scale_part(ref_glb, tmp_path / "m.glb", "Head", 1.37)
    r = evaluate_asset(tmp_path / "m.glb", "humanoid_3h", run_khronos=False)
    assert "L1_MIXEL" in _codes(r)


def test_detached_part_detected(ref_glb, tmp_path):
    d.detach_part(ref_glb, tmp_path / "f.glb", "Head", 0.2)
    r = evaluate_asset(tmp_path / "f.glb", "humanoid_3h", run_khronos=False)
    assert "L1_FLOATING_COMPONENTS" in _codes(r)


def test_sunk_model_detected(ref_glb, tmp_path):
    d.sink_model(ref_glb, tmp_path / "s.glb", 0.1)
    r = evaluate_asset(tmp_path / "s.glb", "humanoid_3h", run_khronos=False)
    assert "L1_GROUNDING" in _codes(r)


def test_floating_profile_does_not_flag_floating_or_sunk(ref_glb, tmp_path):
    d.sink_model(ref_glb, tmp_path / "s.glb", 0.1)
    r = evaluate_asset(tmp_path / "s.glb", "monster_floating", run_khronos=False)
    assert "L1_GROUNDING" not in _codes(r)


def test_static_dash_detected_but_idle_untouched(ref_glb, tmp_path):
    d.damp_clip(ref_glb, tmp_path / "w.glb", "Dash", 0.02)
    r = evaluate_asset(tmp_path / "w.glb", "humanoid_3h", run_khronos=False)
    assert any(f["code"] == "L3_STATIC_BIAS" and "Dash" in f["message"] for f in r["shadow_findings"])
    assert not any("Idle" in f["message"] for f in r["shadow_findings"])


def test_desaturation_not_detected_yet_is_documented(ref_glb, tmp_path):
    """L2 未実装のため色彩破綻は未検出。これが skipped として見えていることを固定する（偽の安心を与えない）。"""
    d.desaturate_palette(ref_glb, tmp_path / "c.glb", 1.0)
    r = evaluate_asset(tmp_path / "c.glb", "humanoid_3h", run_khronos=False)
    assert "L2" in {s["layer"] for s in r["skipped"]}
