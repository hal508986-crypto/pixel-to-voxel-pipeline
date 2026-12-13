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
    assert {"Dash", "Jump", "Sword_Dash", "*Jump*"}.issubset(set(p["airborne_clips"]))


def test_pack_contrast_metrics_and_shadow_finding():
    from research.r06_qa import l3_penetration as l3p
    clips = {
        "Axe_Overhead": {"swing_kind": "swing", "action_kind": "swing", "swing_peak_deg_s": 1600.0},
        "Axe_Heavy": {"swing_kind": "heavy", "action_kind": "heavy", "swing_peak_deg_s": 1200.0},
        "Archer_Shot": {"swing_kind": "none", "action_kind": "shot", "draw_dz_max_vox": 37.5, "torso_yaw_max_deg": 62.0},
        "Archer_PowerShot": {"swing_kind": "none", "action_kind": "shot", "draw_dz_max_vox": 38.0, "torso_yaw_max_deg": 63.0},
    }
    contrast, fs = l3p.evaluate_pack_contrast(clips, {"heavy_to_swing_speed_ratio_min": 1.0, "archer_power_draw_delta_min_vox": 2.0})
    assert contrast["melee_heavy_to_swing_speed_ratio"] == 0.75
    assert contrast["archer_draw_dz_delta_vox"] == 0.5
    assert [f.code for f in fs] == ["L3_WEAK_HEAVY_CONTRAST", "L3_WEAK_HEAVY_CONTRAST"]


def test_humanoid_combat_2h_profile_and_thresholds():
    p = load_profile("humanoid_combat_2h")
    assert p["max_components"] == 2
    assert p["promoted_codes"] == []
    assert p["combat_threshold_table"]["arm_spine_max_vox"] == 300
    assert p["combat_threshold_table"]["wpn_spine_max_vox"] == 150
    assert p["combat_threshold_table"]["heavy_peak_omega_min_deg_s"] == 600.0
    assert {"Dash", "Jump", "Spear_Dash", "Greatsword_Dash"}.issubset(set(p["airborne_clips"]))


def test_exact_voxel_occupancy_closed_cubes_and_orientations():
    import numpy as np
    from research.r06_qa import l3_penetration as l3p

    def _cube(n_vox: int, flip_diag: bool = False, rot90: bool = False, reverse_order: bool = False):
        s = n_vox / 70.0
        V = np.array([
            [0, 0, 0], [s, 0, 0], [s, s, 0], [0, s, 0],
            [0, 0, s], [s, 0, s], [s, s, s], [0, s, s],
        ], dtype=np.float64)
        if rot90:
            R = np.array([[0, -1, 0], [1, 0, 0], [0, 0, 1]], dtype=np.float64)
            V = V @ R.T
        quads = [(0, 3, 2, 1), (4, 5, 6, 7), (0, 1, 5, 4), (3, 7, 6, 2), (0, 4, 7, 3), (1, 2, 6, 5)]
        tris = []
        for a, b, c, d in quads:
            tris.extend([(a, b, d), (b, c, d)] if flip_diag else [(a, b, c), (a, c, d)])
        if reverse_order:
            tris = list(reversed(tris))
        return V, np.zeros(len(V), dtype=np.int64), np.array(tris, dtype=np.int64)

    for n in (1, 2, 4, 10):
        for flip in (False, True):
            V, J, I = _cube(n, flip_diag=flip)
            pts = l3p.voxel_occupancy_for_joint(V, J, I, 0, 70.0)
            assert len(pts) == n ** 3, f"n={n} flip={flip}"
    V, J, I = _cube(4, flip_diag=True, rot90=True, reverse_order=True)
    assert len(l3p.voxel_occupancy_for_joint(V, J, I, 0, 70.0)) == 64


def test_swing_kind_and_penetration_shadow_findings():
    from research.r06_qa import l3_penetration as l3p
    assert m.classify_clip("Swordsman_DashSlash") == "attack"
    assert m.classify_clip("Greatsword_DashSlash") == "attack"
    assert m.classify_clip("Martial_Uppercut") == "attack"
    assert l3p.classify_swing_kind("Sword_Slash_01") == "swing"
    assert l3p.classify_swing_kind("Swordsman_DashSlash") == "swing"
    assert l3p.classify_swing_kind("Sword_Combo") == "swing"
    assert l3p.classify_swing_kind("Greatsword_Heavy") == "heavy"
    assert l3p.classify_swing_kind("Spear_Thrust") == "none"
    assert l3p.classify_swing_kind("Spear_Lunge") == "none"
    assert l3p.classify_swing_kind("Greatsword_Guard") == "none"

    th = load_profile("humanoid_combat_2h")["combat_threshold_table"]
    clean = {
        "arm_spine_max_vox": 286, "arm_spine_worst_frame": 5,
        "arm_head_max_vox": 0, "arm_head_worst_frame": 0,
        "wpn_spine_max_vox": 147, "wpn_spine_worst_frame": 3,
        "wpn_head_max_vox": 0, "wpn_head_worst_frame": 0,
        "swing_kind": "heavy", "swing_arc_span_deg": 156.0, "swing_arc_cum_deg": 390.0,
        "swing_peak_deg_s": 780.0,
    }
    assert l3p.penetration_and_arc_findings("Greatsword_Heavy", clean, th) == []

    bad = {
        "arm_spine_max_vox": 1281, "arm_spine_worst_frame": 12,
        "arm_head_max_vox": 5, "arm_head_worst_frame": 8,
        "wpn_spine_max_vox": 331, "wpn_spine_worst_frame": 10,
        "wpn_head_max_vox": 22, "wpn_head_worst_frame": 11,
        "swing_kind": "heavy", "swing_arc_span_deg": 65.0, "swing_arc_cum_deg": 140.0,
        "swing_peak_deg_s": 547.1,
    }
    findings = l3p.penetration_and_arc_findings("Greatsword_Heavy", bad, th)
    codes = [f.code for f in findings]
    assert codes == [
        "L3_ARM_TORSO_PENETRATION",
        "L3_ARM_HEAD_PENETRATION",
        "L3_WEAPON_TORSO_PENETRATION",
        "L3_WEAPON_HEAD_PENETRATION",
        "L3_SHALLOW_SWING_ARC",
        "L3_LOW_SWING_PEAK_SPEED",
    ]
    assert all(f.tier == "shadow" for f in findings)


def test_humanoid_combat_archer_profile_and_shot_findings():
    from research.r06_qa import l3_penetration as l3p
    p = load_profile("humanoid_combat_archer")
    assert p["max_components"] == 4
    assert p["promoted_codes"] == []
    assert "Archer_JumpShot" in p["airborne_clips"]
    assert l3p.classify_action_kind("Archer_Shot") == "shot"
    assert l3p.classify_action_kind("Archer_PowerShot") == "shot"
    assert m.classify_clip("Archer_Shot") == "attack"

    th = p["combat_threshold_table"]
    shallow = {
        "arm_spine_max_vox": 50, "arm_spine_worst_frame": 5,
        "arm_head_max_vox": 0, "arm_head_worst_frame": 0,
        "wpn_spine_max_vox": 0, "wpn_spine_worst_frame": 0,
        "wpn_head_max_vox": 0, "wpn_head_worst_frame": 0,
        "bow_spine_max_vox": 0, "bow_spine_worst_frame": 0,
        "bow_head_max_vox": 0, "bow_head_worst_frame": 0,
        "action_kind": "shot", "swing_kind": "none",
        "swing_arc_span_deg": 40.0, "swing_peak_deg_s": 500.0,
        "torso_yaw_max_deg": 20.0, "draw_dist_max_vox": 22.0, "draw_dz_max_vox": 19.0,
    }
    codes = [f.code for f in l3p.penetration_and_arc_findings("Archer_Shot", shallow, th)]
    assert codes == ["L3_SHALLOW_ARCHER_STANCE", "L3_SHALLOW_BOW_DRAW"]


def test_ref_glb_populates_penetration_metrics_with_zero_shadow_findings(ref_glb):
    from research.r06_qa.gate import evaluate_asset
    r = evaluate_asset(ref_glb, "humanoid_3h", run_khronos=False)
    assert r["shadow_findings"] == []
    walk = r["layers"]["L3"]["metrics"]["clips"]["Walk"]
    assert "arm_spine_max_vox" in walk and walk["arm_spine_max_vox"] <= 10
    assert walk["arm_head_max_vox"] == 0
    assert "swing_arc_span_deg" in walk
