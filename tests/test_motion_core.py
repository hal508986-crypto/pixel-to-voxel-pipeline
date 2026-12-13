"""R05 S01: scripts/motion の共通コア（四元数・SkeletonContract・IK・ベイカー・GLB クリップ追加）のテスト。

正式素体 voxel_base3h_ref はビルダーで一時ディレクトリへ生成して使う（正本 outputs/ は触らない）。
"""

from __future__ import annotations

import copy
import hashlib
import math
import sys
from pathlib import Path

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from motion import baker, ik, qmath  # noqa: E402
from motion.contract import ContractError, SkeletonContract  # noqa: E402

import build_voxel_base3h_ref  # noqa: E402
import gltf_rig_eval  # noqa: E402
import patch_glb_animations  # noqa: E402


@pytest.fixture(scope="session")
def base3h_glb(tmp_path_factory) -> Path:
    out = tmp_path_factory.mktemp("base3h")
    build_voxel_base3h_ref.build_all(out)
    return out / "voxel_base3h_ref.glb"


@pytest.fixture(scope="session")
def contract(base3h_glb) -> SkeletonContract:
    return SkeletonContract.from_glb(base3h_glb)


# ---------------------------------------------------------------- qmath
def test_quat_from_to_maps_vector_including_antiparallel():
    rng = np.random.default_rng(1)
    for _ in range(50):
        a = qmath.normalize(rng.normal(size=3))
        b = qmath.normalize(rng.normal(size=3))
        np.testing.assert_allclose(qmath.rotate(qmath.from_to(a, b), a), b, atol=1e-9)
    a = np.array([0.0, 1.0, 0.0])
    np.testing.assert_allclose(qmath.rotate(qmath.from_to(a, -a), a), -a, atol=1e-9)


def test_sign_continuity_removes_hemisphere_flips_without_changing_rotation():
    q = np.stack([qmath.from_axis_angle([1, 0, 0], math.radians(a)) for a in (10, 20, 30, 40)])
    q[1] *= -1
    q[3] *= -1
    fixed, flips = qmath.sign_continuity(q)
    assert flips == 2
    assert all(float(np.dot(fixed[i - 1], fixed[i])) >= 0 for i in range(1, 4))
    assert all(qmath.angle_deg(a, b) < 1e-9 for a, b in zip(q, fixed))


# ---------------------------------------------------------------- contract
def test_contract_reads_formal_base3h(contract):
    assert len(contract.names) == 16
    assert contract.parent_of("Shin_L") == "Thigh_L"
    assert contract.parent_of("Root") is None
    assert contract.rest_world("Foot_L")[1] == pytest.approx(0.1143, abs=2e-3)  # 8vox / 70
    assert contract.length("Thigh_L") == pytest.approx(
        np.linalg.norm(contract.rest_world("Shin_L") - contract.rest_world("Thigh_L")))


def test_contract_rejects_non_identity_rest_rotation(base3h_glb):
    rig = gltf_rig_eval.load_rig(base3h_glb)
    rig = copy.copy(rig)
    rig.rest_q = rig.rest_q.copy()
    rig.rest_q[rig.node_index("Shin_L")] = qmath.from_axis_angle([1, 0, 0], 0.3)
    with pytest.raises(ContractError, match="Shin_L"):
        SkeletonContract.from_rig(rig)


def test_fk_rest_pose_reproduces_rest_world(contract):
    pos, rot = contract.fk({}, {})
    for n in contract.names:
        np.testing.assert_allclose(pos[n], contract.rest_world(n), atol=1e-6)
        assert qmath.angle_deg(rot[n], qmath.IDENTITY) < 1e-6


# ---------------------------------------------------------------- IK
def _leg_case(contract, side="L"):
    return (contract.rest_world(f"Thigh_{side}"), contract.rest_world(f"Shin_{side}"),
            contract.rest_world(f"Foot_{side}"))


def test_two_bone_ik_reaches_targets_within_1mm(contract):
    root, mid, tip = _leg_case(contract)
    rng = np.random.default_rng(7)
    l1, l2 = np.linalg.norm(mid - root), np.linalg.norm(tip - mid)
    errs = []
    for _ in range(40):
        d = qmath.normalize(rng.normal(size=3))
        r = rng.uniform(abs(l1 - l2) + 0.05, (l1 + l2) * 0.93)
        sol = ik.solve_two_bone(root, mid, tip, root + d * r, pole=root + np.array([0, 0, 1.0]))
        errs.append(np.linalg.norm(sol.tip - (root + d * r)))
        assert abs(np.linalg.norm(sol.mid - root) - l1) < 1e-9
        assert abs(np.linalg.norm(sol.tip - sol.mid) - l2) < 1e-9
    assert max(errs) < 1e-3


def test_two_bone_ik_unreachable_clamps_without_nan(contract):
    root, mid, tip = _leg_case(contract)
    sol = ik.solve_two_bone(root, mid, tip, root + np.array([0, -5.0, 0]), pole=root + np.array([0, 0, 1.0]))
    assert np.all(np.isfinite(sol.mid)) and np.all(np.isfinite(sol.tip))
    assert not sol.reached
    assert sol.error > 1.0
    assert sol.tip[1] < root[1]  # 目標方向へ伸びる


def test_two_bone_ik_collinear_pole_falls_back_to_previous_normal(contract):
    root, mid, tip = _leg_case(contract)
    target = root + np.array([0.0, -0.3, 0.0])
    sol = ik.solve_two_bone(root, mid, tip, target, pole=root + np.array([0.0, -2.0, 0.0]),
                            prev_normal=np.array([1.0, 0.0, 0.0]))
    assert np.all(np.isfinite(sol.mid))
    assert abs(sol.normal[0]) > 0.99  # 直前の曲げ面を維持


def test_leg_ik_local_rotations_flex_knee_plus_x_and_reach_target(contract):
    """足首を前上へ持ち上げ、ポールを前へ置く → 膝は +X に曲がり、腿は -X に振り上がる（AGENTS.md の符号規約）。"""
    root, mid, tip = _leg_case(contract)
    target = tip + np.array([0.0, 0.18, 0.22])
    sol = ik.solve_two_bone(root, mid, tip, target, pole=mid + np.array([0.0, 0.0, 1.0]))
    q_up, q_lo = ik.two_bone_local_rotations(sol, root, mid, tip, parent_world_q=qmath.IDENTITY)
    ex_up = qmath.to_euler_xyz_deg(q_up)
    ex_lo = qmath.to_euler_xyz_deg(q_lo)
    assert ex_lo[0] > 20.0, "膝は +X 屈曲"
    assert ex_up[0] < -20.0, "腿は -X 振り上げ"
    assert abs(ex_lo[1]) < 1e-6 and abs(ex_lo[2]) < 1e-6, "膝はヒンジ(X)のみ。他軸のねじれを入れない"
    pos, _ = contract.fk({"Thigh_L": q_up, "Shin_L": q_lo}, {})
    assert np.linalg.norm(pos["Foot_L"] - target) < 1e-3


def test_leg_ik_respects_rotated_parent(contract):
    """親（Pelvis）が回転していても、ワールド目標へ足が届く。"""
    root, mid, tip = _leg_case(contract)
    q_pelvis = qmath.from_axis_angle([0, 1, 0], math.radians(25))
    pos0, _ = contract.fk({"Pelvis": q_pelvis}, {})
    rootw = pos0["Thigh_L"]
    target = rootw + np.array([0.05, -0.30, 0.10])
    sol = ik.solve_two_bone(rootw, pos0["Shin_L"], pos0["Foot_L"], target, pole=rootw + np.array([0, 0, 1.0]))
    q_up, q_lo = ik.two_bone_local_rotations(sol, root, mid, tip, parent_world_q=q_pelvis)
    pos, _ = contract.fk({"Pelvis": q_pelvis, "Thigh_L": q_up, "Shin_L": q_lo}, {})
    assert np.linalg.norm(pos["Foot_L"] - target) < 1e-3


def test_ccd_and_fabrik_converge_on_reachable_chain():
    pts = [np.array([0.0, 1.0 - 0.2 * i, 0.0]) for i in range(5)]
    target = np.array([0.25, 0.45, 0.15])
    for solver in (ik.solve_ccd, ik.solve_fabrik):
        out, err, _ = solver(pts, target, max_iters=60)
        assert err < 2e-3
        for a, b in zip(range(4), range(1, 5)):
            assert np.linalg.norm(out[b] - out[a]) == pytest.approx(0.2, abs=1e-6)


# ---------------------------------------------------------------- baker
def _dense_swing(contract, n=121, hz=120.0):
    """Thigh_L を 1 秒周期で前後に振る密クリップ（ループ）。"""
    t = np.arange(n) / hz
    q = np.stack([qmath.from_axis_angle([1, 0, 0], math.radians(25) * math.sin(2 * math.pi * x)) for x in t])
    return baker.DenseClip(name="Swing", hz=hz, loop=True, rotations={"Thigh_L": q}, translations={})


def test_baker_resample_and_reduce_keeps_error_bound(base3h_glb, contract):
    dense = _dense_swing(contract)
    rig = gltf_rig_eval.load_rig(base3h_glb)
    clip_doc, report = baker.bake_clip(dense, rig, out_fps=60.0, max_deg=0.5, max_m=0.002)
    keys = clip_doc["tracks"]["Thigh_L"]
    assert clip_doc["frames"] == 60
    assert len(keys) < 61, "キー削減されている"
    assert report["bones"]["Thigh_L"]["max_err_deg"] <= 0.5 + 1e-6
    assert clip_doc["loop"] is True


def test_baker_is_deterministic(base3h_glb, contract):
    rig = gltf_rig_eval.load_rig(base3h_glb)
    a = baker.bake_clip(_dense_swing(contract), rig, out_fps=60.0)[0]
    b = baker.bake_clip(_dense_swing(contract), rig, out_fps=60.0)[0]
    assert repr(a) == repr(b)


def test_append_clips_keeps_existing_bytes_and_validates(base3h_glb, contract, tmp_path):
    rig = gltf_rig_eval.load_rig(base3h_glb)
    doc, _ = baker.bake_clip(_dense_swing(contract), rig, out_fps=60.0)
    out = tmp_path / "with_swing.glb"
    metrics = baker.append_clips(base3h_glb, [doc], out, fps=60.0)
    assert metrics["khronos_errors"] == 0 and metrics["khronos_warnings"] == 0

    before = gltf_rig_eval.load_rig(base3h_glb)
    after = gltf_rig_eval.load_rig(out)
    assert [c.name for c in after.clips] == [c.name for c in before.clips] + ["Swing"]
    # 既存クリップ（Idle/Walk/Dash/Jump）は全チャンネルの値がビット一致
    for cb, ca in zip(before.clips, after.clips):
        assert len(cb.channels) == len(ca.channels)
        for chb, cha in zip(cb.channels, ca.channels):
            np.testing.assert_array_equal(chb.values, cha.values)
            np.testing.assert_array_equal(chb.times, cha.times)
    # メッシュ・スキンは不変
    np.testing.assert_array_equal(before.positions, after.positions)
    np.testing.assert_array_equal(before.ibm, after.ibm)
    # 追加クリップはスキン全体の姿勢として評価できる（Thigh_L が実際に振れる）
    swing = after.clip_by_name("Swing")
    q_peak = gltf_rig_eval.sample_channel(
        next(c for c in swing.channels if after.names[c.node] == "Thigh_L" and c.path == "rotation"), 0.25)
    assert qmath.angle_deg(q_peak, qmath.IDENTITY) == pytest.approx(25.0, abs=0.6)


def test_append_clips_refuses_to_overwrite_input_and_duplicate_names(base3h_glb, contract, tmp_path):
    rig = gltf_rig_eval.load_rig(base3h_glb)
    doc, _ = baker.bake_clip(_dense_swing(contract), rig, out_fps=60.0)
    with pytest.raises(ValueError):
        baker.append_clips(base3h_glb, [doc], base3h_glb, fps=60.0)
    doc_dup = dict(doc, name="Idle")
    with pytest.raises(ValueError, match="Idle"):
        baker.append_clips(base3h_glb, [doc_dup], tmp_path / "x.glb", fps=60.0)


def test_formal_source_glb_is_not_modified(base3h_glb, contract, tmp_path):
    sha = hashlib.sha256(base3h_glb.read_bytes()).hexdigest()
    rig = gltf_rig_eval.load_rig(base3h_glb)
    doc, _ = baker.bake_clip(_dense_swing(contract), rig, out_fps=60.0)
    baker.append_clips(base3h_glb, [doc], tmp_path / "o.glb", fps=60.0)
    assert hashlib.sha256(base3h_glb.read_bytes()).hexdigest() == sha


# ---------------------------------------------------------------- 歩容（解析 2 ボーン IK + 接地ロック）
from motion import gait  # noqa: E402


def test_biped_walk_plants_feet_and_flexes_knees_forward(contract):
    dense, rep = gait.generate_biped_walk(contract)
    assert dense.loop and dense.n == 55  # 0.9s * 60Hz + 1
    assert rep["max_target_error_m"] < 1e-3, "全フレームで足首が接地目標へ届く"
    assert rep["min_knee_flex_deg"] > -0.5, "膝が逆関節にならない（+X 屈曲のみ）"
    assert rep["stance_slide_m"] < 0.010, "接地中の足は床に対し 10mm 以内（トレッドミル速度との差）"
    for b in ("Thigh_L", "Thigh_R", "Shin_L", "Shin_R"):
        np.testing.assert_allclose(dense.rotations[b][0], dense.rotations[b][-1], atol=1e-9)  # ループ閉じ


def test_biped_walk_scales_with_stride_param(contract):
    _, a = gait.generate_biped_walk(contract, stride=0.15)
    _, b = gait.generate_biped_walk(contract, stride=0.22)
    assert b["thigh_range_deg"] > a["thigh_range_deg"] + 3.0
    assert a["max_target_error_m"] < 1e-3 and b["max_target_error_m"] < 1e-3


def test_procedural_walk_appends_beside_manual_walk(base3h_glb, contract, tmp_path):
    rig = gltf_rig_eval.load_rig(base3h_glb)
    dense, _ = gait.generate_biped_walk(contract, name="Walk_Proc")
    doc, _ = baker.bake_clip(dense, rig, out_fps=60.0)
    out = tmp_path / "walk.glb"
    m = baker.append_clips(base3h_glb, [doc], out, fps=60.0)
    assert m["khronos_errors"] == 0 and m["khronos_warnings"] == 0
    names = [c.name for c in gltf_rig_eval.load_rig(out).clips]
    assert "Walk" in names and "Walk_Proc" in names, "既存の手動 Walk を維持して並置する"


def test_arm_ik_bent_rest_elbow_is_hinge_only_and_reaches(contract):
    """A ポーズの腕（レストで曲がった肢）でも肘はヒンジのみ・目標へ届く（肘屈曲 = −X 側）。"""
    root, mid, tip = (contract.rest_world(n) for n in ("UpperArm_L", "Forearm_L", "Hand_L"))
    target = root + np.array([0.02, -0.17, 0.12])
    sol = ik.solve_two_bone(root, mid, tip, target, pole=mid + np.array([0.0, 0.0, -1.0]))
    q_up, q_lo = ik.two_bone_local_rotations(sol, root, mid, tip, parent_world_q=qmath.IDENTITY,
                                             flex_axis=(-1.0, 0.0, 0.0))
    assert abs(abs(q_lo[0]) - np.linalg.norm(q_lo[:3])) < 1e-9 and q_lo[0] < 0, "肘は X 軸のみ・−X 屈曲"
    pos, _ = contract.fk({"UpperArm_L": q_up, "Forearm_L": q_lo}, {})
    assert np.linalg.norm(pos["Hand_L"] - target) < 1e-3


def test_two_bone_rotations_for_rest_bent_limb_use_rest_plane_hinge():
    """レストで 30° 以上曲がった肢: ヒンジはレスト曲げ面の法線（flex_axis 側）。他軸のねじれ無しで目標へ届く。"""
    root, mid, tip = np.array([0, 1.0, 0]), np.array([0, 0.8, 0.0]), np.array([0.1, 0.7, 0.0])
    target = root + np.array([0.06, -0.2, 0.08])
    sol = ik.solve_two_bone(root, mid, tip, target, pole=mid + np.array([0, 0, 1.0]))
    q_up, q_lo = ik.two_bone_local_rotations(sol, root, mid, tip, parent_world_q=qmath.IDENTITY,
                                             flex_axis=(0.0, 0.0, 1.0))
    hinge = qmath.normalize(np.cross(mid - root, tip - mid))
    assert abs(abs(float(np.dot(qmath.normalize(q_lo[:3]), hinge))) - 1.0) < 1e-9
    tip_w = root + qmath.rotate(q_up, (mid - root) + qmath.rotate(q_lo, tip - mid))
    assert np.linalg.norm(tip_w - target) < 1e-3
