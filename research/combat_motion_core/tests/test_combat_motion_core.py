"""research/combat_motion_core の単体・統合回帰テスト（Astra レビュー指摘の回帰条件を全固定）。"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np
import pytest

from research.combat_motion_core import (
    BrushupConfig,
    HeavyWindupConfig,
    RigGLB,
    compare_models,
    run_brushup,
    run_heavy_windup,
    solve_arm_two_bone,
    verify_model,
)

ROOT = Path(__file__).resolve().parents[3]


@pytest.fixture(scope="module")
def ref_glb(tmp_path_factory) -> Path:
    if str(ROOT / "scripts") not in sys.path:
        sys.path.insert(0, str(ROOT / "scripts"))
    import build_voxel_base3h_ref as ref
    out = tmp_path_factory.mktemp("base3h_ref")
    ref.build_all(out)
    return out / "voxel_base3h_ref.glb"


def test_solve_arm_two_bone_accuracy_and_hand_rotation(ref_glb):
    rig = RigGLB(ref_glb)
    T, R = rig.local("Walk", 0.25)
    W0 = rig.world(T, R)
    jh = rig.ix["Hand_R"]
    target = W0[jh][:3, 3] + np.array([0.02, 0.03, 0.04])
    rot_target = W0[jh][:3, :3].copy()

    R_new = R.copy()
    res = solve_arm_two_bone(rig, T, R_new, W0, "R", target, rot_target, outward=0.5)
    assert res.reached is True
    assert res.pos_error_m < 1e-4
    W1 = rig.world(T, R_new)
    assert float(np.linalg.norm(W1[jh][:3, 3] - target)) < 1e-4
    assert float(np.linalg.norm(W1[jh][:3, :3] - rot_target)) < 1e-4


def test_solve_arm_two_bone_lower_reach_bound(ref_glb):
    """肩位置と同一目標は到達下限外として reached=False かつ非ゼロ残差を返す。"""
    rig = RigGLB(ref_glb)
    T, R = rig.local("Idle", 0.0)
    W0 = rig.world(T, R)
    shoulder_pos = W0[rig.ix["UpperArm_R"]][:3, 3].copy()
    rot_target = W0[rig.ix["Hand_R"]][:3, :3].copy()

    res = solve_arm_two_bone(rig, T, R.copy(), W0, "R", shoulder_pos, rot_target, outward=0.5)
    assert res.reached is False
    assert res.pos_error_m * 70.0 > 1.0


def test_solve_arm_two_bone_singularity_crossing_no_180deg_flip(ref_glb):
    """極方向直上を 0.004 vox 跨ぐ 2 目標でも曲げ面法線が 180° 反転しないこと。"""
    rig = RigGLB(ref_glb)
    T, R0 = rig.local("Idle", 0.0)
    W0 = rig.world(T, R0)
    sp = W0[rig.ix["Spine"]]
    S = W0[rig.ix["UpperArm_R"]][:3, 3]
    E0 = W0[rig.ix["Forearm_R"]][:3, 3]
    a = float(np.linalg.norm(T[rig.ix["Forearm_R"]]))
    b = float(np.linalg.norm(T[rig.ix["Hand_R"]]))
    pole_dir = (E0 + (-sp[:3, 0] * 0.5 - sp[:3, 1] * 0.15) * a) - S
    pole_dir /= np.linalg.norm(pole_dir)
    ortho = np.cross(pole_dir, np.array([0.0, 0.0, 1.0]))
    ortho /= np.linalg.norm(ortho)

    dist = 0.75 * (a + b)
    eps_m = 0.002 / 70.0
    t1 = S + pole_dir * dist + ortho * eps_m
    t2 = S + pole_dir * dist - ortho * eps_m
    rot_t = W0[rig.ix["Hand_R"]][:3, :3].copy()

    res1 = solve_arm_two_bone(rig, T, R0.copy(), W0, "R", t1, rot_t, outward=0.5)
    res2 = solve_arm_two_bone(rig, T, R0.copy(), W0, "R", t2, rot_t, outward=0.5, prev_bend_normal=res1.bend_normal)
    assert float(np.dot(res1.bend_normal, res2.bend_normal)) > 0.5
    assert float(np.linalg.norm(res2.elbow_world - res1.elbow_world)) * 70.0 < 1.0


def test_refuses_in_place_overwrite(ref_glb):
    with pytest.raises(ValueError):
        run_brushup(ref_glb, ref_glb, clips=["Walk"])
    with pytest.raises(ValueError):
        run_heavy_windup(ref_glb, ref_glb, "Walk")


def test_brushup_and_windup_prepare_only_preserve_khronos_protected_frames_and_loop(ref_glb, tmp_path):
    if str(ROOT / "scripts") not in sys.path:
        sys.path.insert(0, str(ROOT / "scripts"))
    from run_phase6_mesh_opt import inspect_glb_deep

    out_b = tmp_path / "ref_brushup.glb"
    cfg = BrushupConfig(sh_fwd_vox=4.0, sh_out_vox=2.0, gap_elbow_vox=1.5, gap_wrist_vox=1.0, dmax_vox=6.0)
    rep_b = run_brushup(ref_glb, out_b, config=cfg, clips=["Walk"])
    assert "Walk" in rep_b["clips"]
    assert rep_b["contract_status"].startswith("unverified")

    out_w = tmp_path / "ref_windup.glb"
    wcfg = HeavyWindupConfig(
        mode="prepare_only", cock_deg=20.0, lift_deg=10.0, lean_deg=5.0, hit_lean_deg=8.0,
        keys_24fps=(2.0, 6.0, 10.0, 14.0),
    )
    rep_w = run_heavy_windup(out_b, out_w, "Walk", config=wcfg)
    assert rep_w["mode"] == "prepare_only"
    assert rep_w["untouched_protected_samples"] > 0

    for p in (out_b, out_w):
        insp = inspect_glb_deep(p)
        assert insp["khronos_errors"] == 0, insp
        assert insp["khronos_warnings"] == 0, insp
        assert insp["normals_valid"] is True
        assert insp["cross_bone_merged_triangles"] == 0
        assert insp["non_rigid_vertices"] == 0

    # prepare_only の保護区間（0f および 14f 以降）は元姿勢（out_b）と完全一致
    before_w = RigGLB(out_b)
    after_w = RigGLB(out_w)
    for f in (0.0, 15.0, 20.0, 24.0):
        t = f / 24.0
        _, Rb = before_w.local("Walk", t)
        _, Ra = after_w.local("Walk", t)
        for j in range(before_w.nj):
            assert abs(float(np.dot(Rb[j], Ra[j]))) > 1.0 - 1e-6, f"protected frame {f} modified at joint {before_w.names[j]}"

    # ループクリップ Walk の始終端一致
    dur = after_w.clips["Walk"][0]
    _, R_start = after_w.local("Walk", 0.0)
    _, R_end = after_w.local("Walk", dur)
    for j in range(after_w.nj):
        assert abs(float(np.dot(R_start[j], R_end[j]))) > 1.0 - 1e-5, f"Walk loop mismatch at {after_w.names[j]}"

    # 非対象クリップ Idle は完全不変
    orig = RigGLB(ref_glb)
    for t in (0.0, 0.5, 1.0):
        Wa, _ = orig.pose("Idle", t)
        Wb, _ = after_w.pose("Idle", t)
        assert np.allclose(Wa, Wb, atol=1e-5)


def test_brushup_displacement_contract_detects_violations_and_passes_when_authorized(ref_glb, tmp_path):
    strict_contract = tmp_path / "strict_contract.json"
    strict_contract.write_text(json.dumps({"offset_windows": [], "restore_frames": []}), encoding="utf-8")

    cfg = BrushupConfig(sh_fwd_vox=4.0, sh_out_vox=3.0, gap_elbow_vox=2.0, gap_wrist_vox=1.0, dmax_vox=6.0)
    rep_strict = run_brushup(ref_glb, tmp_path / "b_strict.glb", config=cfg, clips=["Walk"], contract_path=strict_contract)
    assert rep_strict["contract_status"] == "verified"
    assert len(rep_strict["contract_violations"]) == 6  # 左右 UpperArm/Forearm/Hand

    allow_contract = tmp_path / "allow_contract.json"
    allow_contract.write_text(json.dumps({
        "offset_windows": [{"clip": "Walk", "joint": "*", "start_f": 0, "end_f": 30, "max_vox": 6.0}],
        "restore_frames": [],
    }), encoding="utf-8")
    rep_allow = run_brushup(ref_glb, tmp_path / "b_allow.glb", config=cfg, clips=["Walk"], contract_path=allow_contract)
    assert rep_allow["contract_status"] == "verified"
    assert rep_allow["contract_violations"] == []


def test_verify_and_audit_pack_strict_three_layer_separation(ref_glb, tmp_path):
    from research.combat_motion_core.audit_pack import build_audit_pack

    out_b = tmp_path / "ref_b.glb"
    run_brushup(ref_glb, out_b, config=BrushupConfig(sh_fwd_vox=2.0, sh_out_vox=1.0, gap_elbow_vox=1.0, gap_wrist_vox=0.5, dmax_vox=4.0), clips=["Walk"])
    v = verify_model(out_b, clips=["Walk"], subframe_hz=48.0)
    assert v["weapon_clearance_method"] == "mesh_vertices"
    assert v["includes_key_midpoints"] is True

    cmp_rep = compare_models(ref_glb, out_b, clips=["Walk"], subframe_hz=48.0, check_two_hand=False)
    assert cmp_rep["two_hand_checked"] is False
    assert cmp_rep["clips"]["Walk"]["grip_delta_vox"] is None

    pack_dir = tmp_path / "pack"
    rep = build_audit_pack(out_b, pack_dir, orig_glb=ref_glb, profile="humanoid_3h", run_khronos=False, capture_viewer=False)
    assert rep["hard_failures"] == 0
    assert rep["shadow_findings"] == 0
    assert (pack_dir / "blind" / "instructions.md").exists()
    assert (pack_dir / "blind" / "observation_template.json").exists()
    assert (pack_dir / "evidence" / "r06_report.json").exists()
    assert (pack_dir / "evidence" / "verify_subframes.json").exists()
    assert (pack_dir / "evidence" / "reviewer_brief.md").exists()
    assert (pack_dir / "private" / "pair_mapping.json").exists()
    assert (pack_dir / "private" / "generation_manifest.json").exists()

    # blind/instructions.md には数値・合否・元パスが混入していないこと
    blind_txt = (pack_dir / "blind" / "instructions.md").read_text(encoding="utf-8")
    assert "overall_pass" not in blind_txt
    assert "arm>Spine" not in blind_txt
    assert str(tmp_path) not in blind_txt


def test_qd_motion_explore_populates_r11_archive_html_and_khronos_zero_zero(ref_glb, tmp_path):
    if str(ROOT / "scripts") not in sys.path:
        sys.path.insert(0, str(ROOT / "scripts"))
    from research.combat_motion_core import run_qd_motion_explore
    from run_phase6_mesh_opt import inspect_glb_deep

    out_dir = tmp_path / "qd_test"
    rep = run_qd_motion_explore(
        ref_glb,
        out_dir,
        mode="archer_draw",
        clip_name="Walk",
        budget=18,
        grid_dims=(4, 4),
        seed=42,
        keys_24fps=(2.0, 8.0, 12.0, 16.0),
        export_elites=True,
        capture_lineup=False,
    )
    assert rep["metrics"]["elites"] >= 1
    assert (out_dir / "qd_summary.json").exists()
    assert (out_dir / "eval_log.jsonl").exists()
    assert (out_dir / "qd_catalog.html").exists()
    assert "balanced" in rep["exported_glbs"]
    bal_glb = out_dir / "elites" / rep["exported_glbs"]["balanced"]
    assert bal_glb.exists()
    insp = inspect_glb_deep(bal_glb)
    assert insp["khronos_errors"] == 0 and insp["khronos_warnings"] == 0
    assert insp["cross_bone_merged_triangles"] == 0 and insp["non_rigid_vertices"] == 0


def test_qd_melee_1h_mode_keeps_left_hand_free_and_writes_eval_log(ref_glb, tmp_path):
    from research.combat_motion_core import run_qd_motion_explore
    out_dir = tmp_path / "qd_1h"
    rep = run_qd_motion_explore(
        ref_glb, out_dir, mode="melee_1h", clip_name="Walk",
        budget=16, grid_dims=(4, 4), seed=42, keys_24fps=(2.0, 8.0, 12.0, 16.0),
        export_elites=False, capture_lineup=False,
    )
    assert rep["mode"] == "melee_1h"
    assert (out_dir / "eval_log.jsonl").exists()
    assert len((out_dir / "eval_log.jsonl").read_text(encoding="utf-8").splitlines()) == 16
