"""R05 S02: 二次動作（Second-Order Dynamics / XPBD / コライダー / ループ閉じ）と既存クリップへの非破壊適用。

main の正式 GLB には髪・マント骨が存在しないため、E2E は「骨ノードを足した合成フィクスチャ GLB」で検証する
（フィクスチャはテスト専用で、正式素体の置換ではない）。
"""

from __future__ import annotations

import math
import sys
from pathlib import Path

import numpy as np
import pytest
from pygltflib import GLTF2, Accessor, BufferView, Node

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from motion import qmath, secondary  # noqa: E402
from motion.apply_secondary import SecondaryError, bake_secondary_clip  # noqa: E402
from motion.contract import SkeletonContract  # noqa: E402

import build_voxel_base3h_ref  # noqa: E402
import gltf_rig_eval  # noqa: E402
from motion import baker  # noqa: E402

HZ = 120.0


# ---------------------------------------------------------------- フィクスチャ
def _add_chain_bones(src: Path, dst: Path, chains: dict[str, tuple[str, list[float], int, float]]) -> None:
    """chains: {接頭辞: (親ボーン名, 親からの最初のオフセット[x,y,z], 節数, 節長)} の骨ノードを GLB に追加する。"""
    g = GLTF2().load(str(src))
    blob = bytearray(g.binary_blob())
    names = {n.name: i for i, n in enumerate(g.nodes)}
    joints = list(g.skins[0].joints)
    old_ibm = np.frombuffer(
        bytes(blob[g.bufferViews[g.accessors[g.skins[0].inverseBindMatrices].bufferView].byteOffset:][: len(joints) * 64]),
        dtype="<f4").reshape(-1, 16).copy()
    # 親ノードのレストワールド位置
    rig = gltf_rig_eval.load_rig(src)
    W = gltf_rig_eval.pose_world(rig, None, 0.0)
    new_ibm = []
    for prefix, (parent, offset, count, seg) in chains.items():
        parent_idx = names[parent]
        parent_world = W[parent_idx][:3, 3]
        world = parent_world + np.array(offset)
        prev = parent_idx
        local = np.array(offset, dtype=float)
        for k in range(count):
            g.nodes.append(Node(name=f"{prefix}_{k}", translation=[float(x) for x in local]))
            idx = len(g.nodes) - 1
            g.nodes[prev].children = list(g.nodes[prev].children or []) + [idx]
            joints.append(idx)
            m = np.eye(4)
            m[:3, 3] = -world
            new_ibm.append(m.T.astype("<f4").reshape(-1))
            prev = idx
            local = np.array([0.0, -seg, 0.0])
            world = world + local
    ibm = np.vstack([old_ibm] + new_ibm).astype("<f4")
    pad = (-len(blob)) % 4
    blob.extend(b"\x00" * pad)
    g.bufferViews.append(BufferView(buffer=0, byteOffset=len(blob), byteLength=ibm.nbytes))
    blob.extend(ibm.tobytes())
    g.accessors.append(Accessor(bufferView=len(g.bufferViews) - 1, componentType=5126, count=len(ibm), type="MAT4"))
    g.skins[0].inverseBindMatrices = len(g.accessors) - 1
    g.skins[0].joints = joints
    g.buffers[0].byteLength = len(blob)
    g.set_binary_blob(bytes(blob))
    g.save(str(dst))


@pytest.fixture(scope="session")
def fixture_glb(tmp_path_factory) -> Path:
    d = tmp_path_factory.mktemp("sec")
    build_voxel_base3h_ref.build_all(d / "base")
    out = d / "base3h_chains.glb"
    _add_chain_bones(d / "base" / "voxel_base3h_ref.glb", out, {
        "Cape": ("Spine", [0.0, 0.05, -0.14], 3, 0.12),
        "Ponytail": ("Head", [0.0, 0.05, -0.15], 3, 0.08),
    })
    return out


CAPE = secondary.ChainSpec(anchor="Spine", bones=["Cape_0", "Cape_1", "Cape_2"], tip_offset=(0.0, -0.12, 0.0),
                           collider_names=["torso"])
TORSO = secondary.ColliderSpec(name="torso", bone="Spine", shape="capsule", p0=(0.0, -0.25, 0.0),
                               p1=(0.0, 0.2, 0.0), radius=0.125)


# ---------------------------------------------------------------- Second-Order Dynamics
def test_sod_step_response_converges_and_overshoots_when_underdamped():
    sod = secondary.SecondOrderDynamics(f=3.0, zeta=0.3, r=0.0, x0=np.zeros(3))
    ys = [sod.update(1 / HZ, np.array([1.0, 0, 0]))[0] for _ in range(int(3 * HZ))]
    assert max(ys) > 1.05, "ζ<1 ならオーバーシュートする"
    assert abs(ys[-1] - 1.0) < 0.02
    crit = secondary.SecondOrderDynamics(f=3.0, zeta=1.0, r=0.0, x0=np.zeros(3))
    assert max(crit.update(1 / HZ, np.array([1.0, 0, 0]))[0] for _ in range(int(3 * HZ))) < 1.001


def test_sod_stays_finite_for_stiff_parameters_and_large_dt():
    sod = secondary.SecondOrderDynamics(f=40.0, zeta=0.1, r=2.0, x0=np.zeros(3))
    for i in range(200):
        y = sod.update(1 / 24.0, np.array([math.sin(i), 0, 0]))
        assert np.all(np.isfinite(y)) and np.abs(y).max() < 50.0


# ---------------------------------------------------------------- 鎖シミュレーション（合成アンカー）
def _hang(n=240):
    """肩（アンカー）が静止しているとき、鎖は下へ垂れて静止する。"""
    pos = np.tile([0.0, 1.0, -0.17], (n, 1))
    rot = np.tile(qmath.IDENTITY, (n, 1))
    return pos, rot


REST_PTS = [np.array([0.0, 1.0 - 0.12 * i, -0.17]) for i in range(4)]  # 4 粒子 = 3 節


def _sim(anchor_pos, anchor_rot, params=None, colliders=None, loop=False):
    return secondary.simulate_chain(
        rest_points=REST_PTS, anchor_rest=np.array([0.0, 1.0, -0.17]), anchor_pos=anchor_pos, anchor_rot=anchor_rot,
        params=params or secondary.SecondaryParams(), dt=1 / HZ, loop=loop, colliders=colliders)


def test_chain_settles_to_rest_pose_and_keeps_bone_lengths():
    pos, rot = _hang()
    res = _sim(pos, rot)
    assert res.max_length_error_m < 1e-9
    last = res.particles[-1]
    assert max(np.linalg.norm(last[i] - REST_PTS[i]) for i in range(4)) < 0.003


def _shake(n=480):
    t = np.arange(n) / HZ
    pos = np.stack([np.zeros(n), np.full(n, 1.0), -0.21 + 0.08 * np.sin(2 * np.pi * 3.0 * t)], axis=1)  # アンカー自体は体幹の外側を保つ
    return pos, np.tile(qmath.IDENTITY, (n, 1))


def test_collider_prevents_penetration_that_occurs_without_it():
    """アンカーを前後に揺すると鎖が体幹カプセルへ潜る（F03）。コライダー有効なら潜らない。"""
    pos, rot = _shake()
    col = [[secondary.ResolvedCollider("capsule", np.array([0.0, 0.75, 0.0]), np.array([0.0, 1.2, 0.0]), 0.125)]
           for _ in range(len(pos))]
    off = _sim(pos, rot, secondary.SecondaryParams(enable_collision=False), colliders=col)
    on = _sim(pos, rot, secondary.SecondaryParams(enable_collision=True), colliders=col)
    pen_off = secondary.max_penetration(off.particles, col, skip_root=True)
    pen_on = secondary.max_penetration(on.particles, col, skip_root=True)
    assert pen_off > 0.02, "コライダー無しでは貫通する（前提の再現）"
    assert pen_on < 0.001
    assert on.max_length_error_m < 1e-9


def test_simulation_is_deterministic():
    pos, rot = _shake(240)
    a = _sim(pos, rot).particles
    b = _sim(pos, rot).particles
    np.testing.assert_array_equal(a, b)


def test_loop_blend_closes_the_loop_and_raw_does_not():
    n = 121  # 1 秒周期、最終フレーム = 先頭フレーム
    t = np.arange(n) / HZ
    pos = np.stack([np.zeros(n), np.full(n, 1.0), -0.17 + 0.1 * np.sin(2 * np.pi * t)], axis=1)
    rot = np.tile(qmath.IDENTITY, (n, 1))
    raw = _sim(pos, rot, secondary.SecondaryParams(loop_warmup_cycles=0, loop_blend_fraction=0.0), loop=True)
    fixed = _sim(pos, rot, secondary.SecondaryParams(loop_warmup_cycles=2, loop_blend_fraction=0.12), loop=True)
    gap = lambda r: max(qmath.angle_deg(r.local_rotations[i][0], r.local_rotations[i][-1]) for i in range(3))
    assert gap(fixed) < 0.5
    assert gap(raw) > 2.0


def test_max_angle_clamps_segment_rotation():
    pos, rot = _shake()
    res = _sim(pos, rot, secondary.SecondaryParams(max_angle_deg=20.0))
    for q in res.local_rotations:
        assert max(qmath.angle_deg(x, qmath.IDENTITY) for x in q) <= 20.0 + 1e-6


# ---------------------------------------------------------------- GLB への非破壊適用（フィクスチャ）
def test_bake_secondary_adds_clip_and_keeps_existing(fixture_glb, tmp_path):
    out = tmp_path / "sec.glb"
    info = bake_secondary_clip(fixture_glb, out, source_clip="Dash", new_name="Dash_Sec", chains=[CAPE],
                               colliders=[TORSO], params=secondary.SecondaryParams())
    assert info["metrics"]["khronos_errors"] == 0 and info["metrics"]["khronos_warnings"] == 0
    before = gltf_rig_eval.load_rig(fixture_glb)
    after = gltf_rig_eval.load_rig(out)
    assert [c.name for c in after.clips] == [c.name for c in before.clips] + ["Dash_Sec"]
    for cb, ca in zip(before.clips, after.clips):
        for chb, cha in zip(cb.channels, ca.channels):
            np.testing.assert_array_equal(chb.values, cha.values)
    new = after.clip_by_name("Dash_Sec")
    assert new.loop == before.clip_by_name("Dash").loop
    cape_nodes = {after.node_index(n) for n in CAPE.bones}
    assert cape_nodes <= {c.node for c in new.channels if c.path == "rotation"}, "マント各節に回転が出る"
    assert info["report"]["max_chain_angle_deg"] > 3.0, "二次動作が実際に出ている"
    assert info["report"]["max_collider_penetration_m"] < 0.001
    assert info["report"]["body_max_err_deg"] <= 0.55, "胴体チャンネルは元クリップから 0.5° 以内"


def test_bake_secondary_rejects_missing_bones_and_source(fixture_glb, tmp_path):
    bad = secondary.ChainSpec(anchor="Spine", bones=["Tail_0"], tip_offset=(0, -0.1, 0))
    with pytest.raises(SecondaryError, match="Tail_0"):
        bake_secondary_clip(fixture_glb, tmp_path / "a.glb", source_clip="Dash", new_name="X", chains=[bad])
    with pytest.raises(SecondaryError, match="Nope"):
        bake_secondary_clip(fixture_glb, tmp_path / "b.glb", source_clip="Nope", new_name="X", chains=[CAPE])


def test_formal_glb_without_chain_bones_gives_explicit_error(tmp_path):
    build_voxel_base3h_ref.build_all(tmp_path / "base")
    with pytest.raises(SecondaryError, match="Cape_0"):
        bake_secondary_clip(tmp_path / "base" / "voxel_base3h_ref.glb", tmp_path / "o.glb", source_clip="Dash",
                            new_name="Dash_Sec", chains=[CAPE])
