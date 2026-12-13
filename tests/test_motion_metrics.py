"""R05 S03: 動作生成特有の評価指標（R06 の共通品質ゲートとは独立。audit_animation.py は変更しない）。

研究で見つかった盲点を再現・固定する:
 F03 貫通 / F05 足滑り / F09 間引き過多 / F10 静止バイアス / 初期重なりによる誤判定 / 隣接剛体ギャップ / 地形基準の接地
"""

from __future__ import annotations

import math
import sys
from pathlib import Path

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from motion import baker, gait, metrics, qmath  # noqa: E402
from motion.contract import SkeletonContract  # noqa: E402

import build_voxel_base3h_ref  # noqa: E402
import gltf_rig_eval as gre  # noqa: E402


@pytest.fixture(scope="module")
def base3h(tmp_path_factory):
    d = tmp_path_factory.mktemp("m")
    build_voxel_base3h_ref.build_all(d)
    return d / "voxel_base3h_ref.glb"


# ---------------------------------------------------------------- 絶対 / 動的貫通の分離
def test_penetration_separates_bind_overlap_from_dynamic_increment():
    series = np.array([0.041, 0.041, 0.052, 0.060, 0.041])  # 初期アンカー重なり 41mm を含む
    rep = metrics.penetration_report(series, bind_value=0.041)
    assert rep["absolute_max_m"] == pytest.approx(0.060)
    assert rep["dynamic_max_m"] == pytest.approx(0.019)
    assert metrics.penetration_pass(rep, abs_limit=0.025, dynamic_limit=0.025) is True, "初期重なりだけで落とさない"
    assert metrics.penetration_pass(metrics.penetration_report(series + 0.02, 0.041), 0.025, 0.015) is False


# ---------------------------------------------------------------- 地形基準の接地
def test_terrain_contact_uses_local_height_not_flat_plane():
    h = lambda x, z: -0.12 if z > 0.0 else 0.0  # 前方が凹地
    feet_y = np.array([0.0, -0.12, -0.12])
    feet_z = np.array([-0.1, 0.1, 0.2])
    stance = np.array([True, True, True])
    flat = metrics.terrain_contact_report(feet_y, feet_z * 0, feet_z, stance, lambda x, z: 0.0)
    ter = metrics.terrain_contact_report(feet_y, feet_z * 0, feet_z, stance, h)
    assert flat["max_penetration_m"] == pytest.approx(0.12), "平面基準では正当な凹地接地を貫通と誤判定する"
    assert ter["max_penetration_m"] < 1e-9 and ter["max_hover_m"] < 1e-9


# ---------------------------------------------------------------- 静止バイアス（意図別）
def _clip_with_rotation(rig, bone, deg, n=25, trans_mm=0.0, fps=24.0):
    node = rig.node_index(bone)
    t = np.arange(n) / fps
    q = np.stack([qmath.from_axis_angle([1, 0, 0], math.radians(deg) * math.sin(2 * math.pi * x)) for x in t])
    ch = [gre.Channel(node, "rotation", t, q, "LINEAR", 0)]
    if trans_mm:
        base = rig.rest_t[node]
        tv = np.stack([base + [0, 1e-3 * trans_mm * math.sin(2 * math.pi * x), 0] for x in t])
        ch.append(gre.Channel(node, "translation", t, tv, "LINEAR", 1))
    return gre.Clip(0, "T", float(t[-1]), True, ch)


def test_static_bias_frozen_character_with_micro_translation_is_flagged_for_locomotion(base3h):
    """F10: 回転 0.26° + 微小並進が AND 条件をすり抜けた事例。移動系は回転強度で判定し、並進では救済しない。"""
    rig = gre.load_rig(base3h)
    frozen = _clip_with_rotation(rig, "Thigh_L", 0.26, trans_mm=12.0)
    inten = metrics.motion_intensity(rig, frozen)
    assert inten["rot_max_deg"] < 0.5
    assert metrics.static_bias_flag(inten, "locomotion")["flagged"] is True
    # 待機（呼吸）は小さな動きでも許容: 同じクリップを idle 意図なら通す
    assert metrics.static_bias_flag(inten, "idle")["flagged"] is False
    walking = _clip_with_rotation(rig, "Thigh_L", 25.0)
    assert metrics.static_bias_flag(metrics.motion_intensity(rig, walking), "locomotion")["flagged"] is False


def test_static_bias_floating_may_move_by_translation_only(base3h):
    rig = gre.load_rig(base3h)
    c = _clip_with_rotation(rig, "Pelvis", 0.0, trans_mm=40.0)
    assert metrics.static_bias_flag(metrics.motion_intensity(rig, c), "floating")["flagged"] is False
    assert metrics.static_bias_flag(metrics.motion_intensity(rig, c), "locomotion")["flagged"] is True


def test_unknown_intent_is_an_error():
    with pytest.raises(ValueError, match="intent"):
        metrics.static_bias_flag({"rot_max_deg": 1, "trans_max_m": 1}, "dance")


# ---------------------------------------------------------------- 足滑り（手動 Walk と手続き Walk の比較）
def test_stance_slide_manual_vs_procedural_walk(base3h, tmp_path):
    contract = SkeletonContract.from_glb(base3h)
    rig = gre.load_rig(base3h)
    dense, _ = gait.generate_biped_walk(contract, name="Walk_Proc")
    doc, _ = baker.bake_clip(dense, rig, out_fps=60.0, max_deg=0.25, max_m=0.001)
    out = tmp_path / "w.glb"
    baker.append_clips(base3h, [doc], out, fps=60.0)
    rig2 = gre.load_rig(out)
    proc = metrics.stance_slide(rig2, rig2.clip_by_name("Walk_Proc"), ["Foot_L", "Foot_R"], sample_hz=60.0)
    manual = metrics.stance_slide(rig2, rig2.clip_by_name("Walk"), ["Foot_L", "Foot_R"], sample_hz=60.0)
    assert proc["max_residual_m"] < 0.010, proc
    assert proc["contact_frames"] > 10 and manual["contact_frames"] > 5
    assert manual["max_residual_m"] >= 0.0  # 手動 Walk の実測値は報告に残す（合否に使わない）


# ---------------------------------------------------------------- 隣接剛体のギャップ
def test_adjacent_gap_detects_separation_that_bone_length_checks_miss(base3h):
    rig = gre.load_rig(base3h)
    bind = metrics.adjacent_gap(rig, None, 0.0, [("Thigh_L", "Shin_L")])["Thigh_L-Shin_L"]
    assert bind < 1e-6  # バインド姿勢では接している頂点が離れていない
    bent = _clip_with_rotation(rig, "Shin_L", 70.0, n=25)
    series = [metrics.adjacent_gap(rig, bent, t, [("Thigh_L", "Shin_L")])["Thigh_L-Shin_L"] for t in (0.0, 0.25, 0.75)]
    inc = metrics.gap_increase(series, bind)
    assert max(series) > bind + 0.02, "70° 屈曲でギャップ（関節の口開き）が検出される"
    assert inc > 0.02


def test_formal_walk_adjacent_gaps_are_reported_and_bounded(base3h):
    rig = gre.load_rig(base3h)
    pairs = [("Thigh_L", "Shin_L"), ("Shin_L", "Foot_L"), ("UpperArm_L", "Forearm_L"), ("Pelvis", "Spine")]
    rep = metrics.clip_gap_report(rig, rig.clip_by_name("Walk"), pairs, samples=6)
    assert set(rep["pairs"]) == {f"{a}-{b}" for a, b in pairs}
    assert all(v["max_increase_m"] >= 0 for v in rep["pairs"].values())


# ---------------------------------------------------------------- 間引き忠実度（F09）
def test_bake_fidelity_flags_over_reduction(base3h):
    contract = SkeletonContract.from_glb(base3h)
    rig = gre.load_rig(base3h)
    dense, _ = gait.generate_biped_walk(contract)
    good, _ = baker.bake_clip(dense, rig, out_fps=60.0, max_deg=0.35)
    bad, _ = baker.bake_clip(dense, rig, out_fps=60.0, max_deg=12.0, max_m=0.2)
    fg = metrics.bake_fidelity(dense, good, out_fps=60.0)
    fb = metrics.bake_fidelity(dense, bad, out_fps=60.0)
    assert fg["max_rot_err_deg"] < 0.5
    assert fb["max_rot_err_deg"] > 3.0 and fb["max_rot_err_deg"] > 8 * fg["max_rot_err_deg"]


# ---------------------------------------------------------------- 関節可動域（F11）
def test_rotation_limit_violations_counts_frames_over_limit(base3h):
    rig = gre.load_rig(base3h)
    c = _clip_with_rotation(rig, "Shin_L", 95.0)
    rep = metrics.rotation_limit_violations(rig, c, {"Shin_L": 80.0}, sample_hz=24.0)
    assert rep["violations"] > 0 and rep["max_excess_deg"] == pytest.approx(15.0, abs=1.0)
    assert metrics.rotation_limit_violations(rig, c, {"Shin_L": 120.0}, sample_hz=24.0)["violations"] == 0


# ---------------------------------------------------------------- F01: 陽的オイラーの発散 / 半陰的 SOD の安定
def test_explicit_euler_spring_diverges_where_sod_stays_finite():
    from motion import secondary
    k, dt = (2 * math.pi * 40.0) ** 2, 1 / 24.0
    x, v = 0.0, 0.0
    for _ in range(100):  # 陽的オイラー（失敗例の再現）
        a = k * (1.0 - x) - 2 * 0.1 * 2 * math.pi * 40.0 * v
        x, v = x + dt * v, v + dt * a
    assert not np.isfinite(x) or abs(x) > 1e6
    sod = secondary.SecondOrderDynamics(f=40.0, zeta=0.1, r=0.0, x0=np.zeros(1))
    assert all(abs(sod.update(dt, np.array([1.0]))[0]) < 10 for _ in range(100))


def test_motion_eval_cli_reports_per_clip_without_modifying_glb(base3h, tmp_path):
    import hashlib
    import motion_eval
    sha = hashlib.sha256(base3h.read_bytes()).hexdigest()
    out = tmp_path / "r.json"
    assert motion_eval.main(["--glb", str(base3h), "--clips", "Idle", "Walk", "--intent", "Idle=idle", "--out", str(out)]) == 0
    import json
    rep = json.loads(out.read_text(encoding="utf-8"))
    assert set(rep["clips"]) == {"Idle", "Walk"}
    assert rep["clips"]["Idle"]["static_bias"]["intent"] == "idle"
    assert "Thigh_L-Shin_L" in rep["clips"]["Walk"]["joint_opening_max_m"]
    assert hashlib.sha256(base3h.read_bytes()).hexdigest() == sha


def test_failure_case_records_are_wellformed_and_reference_existing_tests():
    import json
    path = ROOT / "configs" / "motion" / "failure_cases_r05.jsonl"
    rows = [json.loads(l) for l in path.read_text(encoding="utf-8").splitlines() if l.strip()]
    assert [r["id"] for r in rows] == [f"R05-F{i:02d}" for i in range(1, 12)]
    for r in rows:
        assert {"id", "mode", "metric", "research_reported", "countermeasure", "reproduced_by", "status"} <= set(r)
        if r["reproduced_by"]:
            f, name = r["reproduced_by"].split("::")
            assert (ROOT / f).is_file() and f"def {name}(" in (ROOT / f).read_text(encoding="utf-8")
