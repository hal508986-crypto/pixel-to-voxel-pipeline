"""R06-S02: L3 静止バイアス（shadow）と統合ゲート。Idle・非校正種族・未実施層の扱いを固定する。"""
import pytest

from research.r06_qa import l3_motion as m
from research.r06_qa.profiles import load_profile

BANDS = load_profile("humanoid_3h")["motion_band_table"]
STILL = {"mi_omega_rad_s": 0.05, "mi_disp_h_s": 0.01}
LIVELY = {"mi_omega_rad_s": 3.0, "mi_disp_h_s": 0.8}


def test_classify_clip():
    assert [m.classify_clip(n) for n in ("Idle", "Walk", "Dash", "Sword_Slash_01", "Foo")] == ["idle", "walk", "dash", "attack", "other"]


def test_near_static_dash_is_shadow_finding():
    fs = m.band_findings("Dash", STILL, BANDS)
    assert [f.code for f in fs] == ["L3_STATIC_BIAS"] and fs[0].tier == "shadow"


def test_lively_dash_not_flagged():
    assert m.band_findings("Dash", LIVELY, BANDS) == []


def test_idle_never_flagged_even_if_still():
    assert m.band_findings("Idle", {"mi_omega_rad_s": 0.0, "mi_disp_h_s": 0.0}, BANDS) == []


def test_non_humanoid_profiles_have_no_motion_band():
    for name in ("monster_grounded", "monster_floating", "weapon_prop", "environment_prop"):
        assert load_profile(name)["motion_band_table"] is None


def test_all_profiles_start_with_no_promoted_codes():
    import json
    from research.r06_qa.profiles import load_profiles_doc
    for n, p in load_profiles_doc()["profiles"].items():
        assert p["promoted_codes"] == [], n
        assert p["required_layers"] == ["L0"], n


def test_unknown_profile_raises():
    with pytest.raises(KeyError):
        load_profile("nope")


@pytest.fixture(scope="module")
def ref_glb(tmp_path_factory):
    from scripts import build_voxel_base3h_ref as ref
    out = tmp_path_factory.mktemp("ref")
    ref.build_all(out)
    return out / "voxel_base3h_ref.glb"


def test_ref_without_khronos_is_unknown_not_pass(ref_glb):
    from research.r06_qa.gate import evaluate_asset
    r = evaluate_asset(ref_glb, "humanoid_3h", run_khronos=False)
    assert r["overall_pass"] is None and "L0" in r["missing_required_layers"]
    assert r["hard_failures"] == []


def test_ref_with_fake_clean_inspector_passes_and_keeps_idle_clean(ref_glb):
    from research.r06_qa.gate import evaluate_asset
    clean = {"khronos_errors": 0, "khronos_warnings": 0, "normals_valid": True, "normal_max_len_err": 0.0, "rig_compatible": True,
             "cross_bone_merged_triangles": 0, "non_rigid_vertices": 0, "triangles": 1, "vertices": 1, "glb_bytes": 1,
             "draw_calls": 1, "animations": []}
    r = evaluate_asset(ref_glb, "humanoid_3h", inspector=lambda p: clean)
    assert r["overall_pass"] is True
    assert r["shadow_findings"] == []          # 正式素体は新規指標でも誤検出しない
    assert r["layers"]["L1"]["metrics"]["mixel"]["mixel_ratio"] == 0.0
    assert r["layers"]["L3"]["metrics"]["clips"]["Idle"]["category"] == "idle"
    assert {s["layer"] for s in r["skipped"]} == {"L2", "L4"}


def test_khronos_failure_is_hard(ref_glb):
    from research.r06_qa.gate import evaluate_asset
    bad = {"khronos_errors": 1, "khronos_warnings": 0, "normals_valid": True, "normal_max_len_err": 0.0, "rig_compatible": False,
           "triangles": 1, "vertices": 1, "glb_bytes": 1, "draw_calls": 1, "animations": []}
    r = evaluate_asset(ref_glb, "humanoid_3h", inspector=lambda p: bad)
    assert r["overall_pass"] is False and r["hard_failures"][0]["code"] == "L0_KHRONOS"


def _fake_audit(report_errors):
    def run(glb, **kw):
        return {"summary": {"errors": len(report_errors), "warnings": 0}, "unverified": ["foot_slip: 未検証"],
                "findings": [{"severity": "error", "metric": m, "clip": "Walk", "observed": 2.0} for m in report_errors]}
    return run


def test_existing_audit_error_is_hard_for_humanoid_but_warn_for_non_humanoid(ref_glb):
    # 既存 audit は人型前提。非人型プロファイルでは種族契約が未確定のため warn に降格し、生の error コードは metrics に残す
    h = m.evaluate(ref_glb, load_profile("humanoid_3h"), audit=_fake_audit(["ground_penetration"]))
    assert [f.tier for f in h.findings if f.code.startswith("L3_AUDIT_")] == ["hard"]
    mon = m.evaluate(ref_glb, load_profile("monster_grounded"), audit=_fake_audit(["ground_penetration"]))
    assert [f.tier for f in mon.findings if f.code.startswith("L3_AUDIT_")] == ["warn"]
    assert mon.metrics["audit_error_codes"] == ["ground_penetration"]
    assert mon.metrics["audit_unverified"] == ["foot_slip: 未検証"]
    assert "audit_ms" in mon.metrics and "motion_ms" in mon.metrics


def test_vpm_override_changes_mixel_judgement(ref_glb):
    from research.r06_qa.gate import evaluate_asset
    r = evaluate_asset(ref_glb, "humanoid_3h", run_khronos=False, vox_per_meter=60.0)
    assert r["layers"]["L1"]["metrics"]["mixel"]["expected_vox_per_meter"] == 60.0
    assert r["vox_per_meter_used"] == 60.0


def test_estimate_vpm_never_returns_wrong_density_on_ref(ref_glb):
    from pygltflib import GLTF2
    from research.r06_qa import glb_io
    g = GLTF2().load(str(ref_glb))
    # 正式素体はメッシュローカル頂点が既定の整列判定に乗らず None（その場合はプロファイル既定値へフォールバック）。
    # 70 以外を誤って返さないことだけを固定する。
    assert glb_io.estimate_vox_per_meter(g, g.binary_blob()) in (None, 70.0)


def test_humanoid_combat_1h_allows_sword_dash_airborne():
    p = load_profile("humanoid_combat_1h")
    assert {"Dash", "Jump", "Sword_Dash"}.issubset(set(p["airborne_clips"]))
