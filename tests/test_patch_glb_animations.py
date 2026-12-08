"""anim-patch-loop v1: 疎パッチ・往復無劣化・監査オラクル照合・ローカルサーバー安全性のテスト。

実行: .\\.venv\\Scripts\\python.exe -m pytest tests/test_patch_glb_animations.py
実アセットは読み取りのみ。生成物はすべて pytest の tmp_path に出力する。
"""

from __future__ import annotations

import json
import math
import sys
from pathlib import Path

import numpy as np
import pytest
from pygltflib import (
    GLTF2,
    Accessor,
    Animation,
    AnimationChannel,
    AnimationChannelTarget,
    AnimationSampler,
    Asset,
    Attributes,
    Buffer,
    BufferView,
    Mesh,
    Node,
    Primitive,
    Scene,
    Skin,
)

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import audit_animation as audit  # noqa: E402
import gltf_rig_eval as rev  # noqa: E402
import inspect_rig  # noqa: E402
import patch_glb_animations as pga  # noqa: E402
from run_phase6_mesh_opt import _read_accessor_np  # noqa: E402

IBUKI = ROOT / "outputs" / "ibuki_v2" / "glb" / "ibuki_v2.glb"
AKANE = ROOT / "outputs" / "akane" / "glb" / "akane_swordswoman.glb"
SLIME = ROOT / "outputs" / "enemies" / "slime_v2" / "glb" / "slime_v2.glb"
DRAGON = ROOT / "outputs" / "bosses" / "blackflame_dragon" / "blackflame_dragon.glb"


def _need(p: Path):
    if not p.exists():
        pytest.skip(f"実アセットが見つかりません: {p}")


# ---------------------------------------------------------------------------
# GLB 比較ヘルパー
# ---------------------------------------------------------------------------
def _geometry_arrays(path: Path) -> dict:
    g = GLTF2().load(str(path))
    b = g.binary_blob()
    out = {}
    for mi, mesh in enumerate(g.meshes):
        for pi, prim in enumerate(mesh.primitives):
            for attr in ("POSITION", "NORMAL", "JOINTS_0", "WEIGHTS_0", "COLOR_0", "TEXCOORD_0"):
                ai = getattr(prim.attributes, attr, None)
                if ai is not None:
                    out[f"m{mi}p{pi}.{attr}"] = _read_accessor_np(g, b, ai)
            if prim.indices is not None:
                out[f"m{mi}p{pi}.indices"] = _read_accessor_np(g, b, prim.indices)
    if g.skins:
        out["ibm"] = _read_accessor_np(g, b, g.skins[0].inverseBindMatrices)
        out["joints"] = np.asarray(g.skins[0].joints)
    return out


def _channel_arrays(path: Path) -> dict:
    """(clip, node, path) → (times, values, interpolation)。"""
    g = GLTF2().load(str(path))
    b = g.binary_blob()
    out = {}
    for a in g.animations:
        for ch in a.channels:
            s = a.samplers[ch.sampler]
            out[(a.name, ch.target.node, ch.target.path)] = (
                _read_accessor_np(g, b, s.input), _read_accessor_np(g, b, s.output), s.interpolation)
    return out


def _clip_meta(path: Path) -> list:
    g = GLTF2().load(str(path))
    return [(a.name, (a.extras or {}).get("loop")) for a in g.animations]


def _assert_geometry_identical(a: Path, b: Path):
    ga, gb = _geometry_arrays(a), _geometry_arrays(b)
    assert ga.keys() == gb.keys()
    for k in ga:
        assert ga[k].dtype == gb[k].dtype, k
        assert np.array_equal(ga[k], gb[k]), k


def _max_sampled_error(orig: Path, new: Path) -> float:
    """元 GLB の全キー時刻で両者を glTF 準拠評価し、ローカル TRS の最大誤差を返す（q/-q 同一視）。"""
    ro, rn = rev.load_rig(orig), rev.load_rig(new)
    worst = 0.0
    for co in ro.clips:
        cn = rn.clip_by_name(co.name)
        assert cn is not None, co.name
        for t in co.key_times():
            To, Qo, So, _ = rev.local_pose(ro, co, float(t))
            Tn, Qn, Sn, _ = rev.local_pose(rn, cn, float(t))
            worst = max(worst, float(np.abs(To - Tn).max()), float(np.abs(So - Sn).max()))
            dq = np.minimum(np.abs(Qo - Qn).max(axis=1), np.abs(Qo + Qn).max(axis=1))
            worst = max(worst, float(dq.max()))
    return worst


def _khronos_ok(metrics: dict):
    assert metrics["khronos_errors"] == 0, metrics.get("khronos_sample_errors")
    assert metrics["khronos_warnings"] == 0, metrics.get("khronos_sample_warnings")


# ---------------------------------------------------------------------------
# 1. 実アセット往復（extract → 全差し替え）
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("asset", [IBUKI, AKANE, SLIME], ids=["ibuki_v2", "akane", "slime_v2"])
def test_roundtrip_real_assets_lossless(asset: Path, tmp_path: Path):
    _need(asset)
    doc = pga.extract_glb_animations(asset)
    out = tmp_path / "rt.glb"
    metrics = pga.patch_glb_animations(asset, doc, out)
    _khronos_ok(metrics)
    assert metrics["cross_bone_merged_triangles"] == 0
    assert metrics["non_rigid_vertices"] == 0
    _assert_geometry_identical(asset, out)
    assert _clip_meta(asset) == _clip_meta(out)
    ro, rn = rev.load_rig(asset), rev.load_rig(out)
    for co, cn in zip(ro.clips, rn.clips):
        assert abs(co.duration - cn.duration) < 1e-6
    assert _max_sampled_error(asset, out) <= 1e-6


def test_roundtrip_blackflame_dragon_non24fps_quantization(tmp_path: Path):
    """extract→全差し替え経路は 24fps 格子へ量子化する（Roar 2.67s → 64/24s）。キー数と各キー値は保たれる。"""
    _need(DRAGON)
    doc = pga.extract_glb_animations(DRAGON)
    out = tmp_path / "dragon_rt.glb"
    metrics = pga.patch_glb_animations(DRAGON, doc, out)
    _khronos_ok(metrics)
    ro, rn = rev.load_rig(DRAGON), rev.load_rig(out)
    roar_o, roar_n = ro.clip_by_name("Roar"), rn.clip_by_name("Roar")
    assert abs(roar_o.duration - 2.67) < 1e-5
    assert abs(roar_n.duration - 64 / 24) < 1e-6  # 量子化された長さ
    assert len(roar_o.key_times()) == len(roar_n.key_times()) == 65
    # キー index ごとの値は保持（時刻だけ 24fps 格子へ寄る）
    for cho in roar_o.channels:
        chn = next(c for c in roar_n.channels if c.node == cho.node and c.path == cho.path)
        if cho.path == "rotation":
            d = np.minimum(np.abs(cho.values - chn.values).max(), np.abs(cho.values + chn.values).max())
        else:
            d = np.abs(cho.values - chn.values).max()
        assert d <= 1e-6
    # 24fps のクリップは時刻も不変
    for name in ("Idle", "Breath", "Attack"):
        assert abs(ro.clip_by_name(name).duration - rn.clip_by_name(name).duration) < 1e-6


# ---------------------------------------------------------------------------
# 2. 部分パッチ（実アセット）
# ---------------------------------------------------------------------------
def _akane_patch(base_sha: str | None = None) -> dict:
    doc = {
        "schema": "pixel-to-voxel-pipeline/anim-patch-v1",
        "fps": 24,
        "patches": [
            {"clip": "Slash_Combo", "bone": "UpperArm_R", "mode": "merge_keys", "keys": [
                {"frame": 10, "anchor": "original"},
                {"frame": 2, "anchor": "original"},  # 意図的に昇順でない（ソート保証の確認）
                {"frame": 6, "euler_deg_add": [-20.0, 0.0, 0.0], "ease": "ease_out"},
            ]},
        ],
    }
    if base_sha:
        doc["base_sha256"] = base_sha
    return doc


def test_partial_patch_untouched_channels_bit_identical(tmp_path: Path):
    _need(AKANE)
    out = tmp_path / "patched.glb"
    res = pga.apply_anim_patch(AKANE, _akane_patch(rev.file_sha256(AKANE)), out)
    _khronos_ok(res["metrics"])
    assert res["metrics"]["cross_bone_merged_triangles"] == 0
    assert res["metrics"]["non_rigid_vertices"] == 0
    _assert_geometry_identical(AKANE, out)
    assert _clip_meta(AKANE) == _clip_meta(out)

    co, cn = _channel_arrays(AKANE), _channel_arrays(out)
    assert co.keys() == cn.keys()
    rig = rev.load_rig(AKANE)
    target = ("Slash_Combo", rig.node_index("UpperArm_R"), "rotation")
    for k in co:
        to, vo, io = co[k]
        tn, vn, inn = cn[k]
        assert np.array_equal(to, tn), k  # 入力時刻はすべて不変（クリップ長不変）
        if k == target:
            continue
        assert io == inn and vo.dtype == vn.dtype and np.array_equal(vo, vn), k
    # 対象チャンネル: 範囲外（f<2, f>10）は完全一致、範囲内は変化
    to, vo, _ = co[target]
    _, vn, _ = cn[target]
    frames = np.round(to * 24).astype(int)
    outside = (frames < 2) | (frames > 10)
    assert np.array_equal(vo[outside], vn[outside])
    assert np.abs(vo[frames == 6] - vn[frames == 6]).max() > 1e-3
    # アンカー端点は元値
    assert np.allclose(vo[frames == 2], vn[frames == 2], atol=1e-7)
    assert np.allclose(vo[frames == 10], vn[frames == 10], atol=1e-7)
    # 差分サマリー
    summ = res["summary"]
    assert len(summ) == 1 and summ[0]["clip"] == "Slash_Combo" and summ[0]["bone"] == "UpperArm_R"
    assert summ[0]["path"] == "rotation" and summ[0]["changed_samples"] > 0


def test_partial_patch_unknown_bone_or_clip_raises(tmp_path: Path):
    _need(AKANE)
    bad_bone = _akane_patch()
    bad_bone["patches"][0]["bone"] = "UpperArm_X"
    with pytest.raises(pga.AnimPatchError, match="UpperArm_X"):
        pga.apply_anim_patch(AKANE, bad_bone, tmp_path / "x.glb", validate=False)
    bad_clip = _akane_patch()
    bad_clip["patches"][0]["clip"] = "Slash_Kombo"
    with pytest.raises(pga.AnimPatchError, match="Slash_Kombo"):
        pga.apply_anim_patch(AKANE, bad_clip, tmp_path / "x.glb", validate=False)
    assert not (tmp_path / "x.glb").exists()


def test_partial_patch_base_sha_mismatch_raises(tmp_path: Path):
    _need(AKANE)
    with pytest.raises(pga.AnimPatchError, match="base_sha256"):
        pga.apply_anim_patch(AKANE, _akane_patch("0" * 64), tmp_path / "x.glb", validate=False)


def test_partial_patch_frame_out_of_range_and_bad_keys_raise(tmp_path: Path):
    _need(AKANE)
    doc = _akane_patch()
    doc["patches"][0]["keys"][0]["frame"] = 999
    with pytest.raises(pga.AnimPatchError, match="frame"):
        pga.apply_anim_patch(AKANE, doc, tmp_path / "x.glb", validate=False)
    doc = _akane_patch()
    doc["patches"][0]["keys"][2]["q"] = [0, 0, 0, 1]  # euler_deg_add と q の同時指定
    with pytest.raises(pga.AnimPatchError):
        pga.apply_anim_patch(AKANE, doc, tmp_path / "x.glb", validate=False)
    doc = _akane_patch()
    doc["patches"][0]["keys"][2]["typo_field"] = 1
    with pytest.raises(pga.AnimPatchError, match="typo_field"):
        pga.apply_anim_patch(AKANE, doc, tmp_path / "x.glb", validate=False)


def test_partial_patch_dry_run_is_non_destructive(tmp_path: Path):
    _need(AKANE)
    out = tmp_path / "sub" / "dry.glb"
    before = rev.file_sha256(AKANE)
    res = pga.apply_anim_patch(AKANE, _akane_patch(), out, dry_run=True)
    assert not out.exists() and not out.parent.exists()
    assert rev.file_sha256(AKANE) == before
    assert res["dry_run"] is True and res["summary"][0]["changed_samples"] > 0


def test_partial_patch_refuses_overwriting_input(tmp_path: Path):
    src = tmp_path / "s.glb"
    _make_synthetic_glb(src)
    with pytest.raises(pga.AnimPatchError, match="入力"):
        pga.apply_anim_patch(src, {"patches": [{"clip": "Swing", "bone": "Hip_L", "mode": "replace",
                                                "keys": [{"frame": 0, "euler_deg": [10, 0, 0]}]}]}, src, validate=False)


# ---------------------------------------------------------------------------
# 3. 合成 fixture
# ---------------------------------------------------------------------------
REST_Q_HIP_L = rev.euler_xyz_deg_to_q(0.0, 90.0, 0.0)  # レスト回転が恒等でないボーン


def _make_synthetic_glb(path: Path, *, seam_break: bool = False, sign_flip: bool = False) -> Path:
    """Root → Hip_L/Hip_R → Knee_L/Knee_R の 5 ジョイント・各ジョイントに 1 立方体（剛体）を持つ最小 GLB。"""
    names = ["voxels", "Root", "Hip_L", "Knee_L", "Hip_R", "Knee_R"]
    rest_t = {1: [0, 0, 0], 2: [0.1, 0.5, 0], 3: [0, -0.25, 0], 4: [-0.1, 0.5, 0], 5: [0, -0.25, 0]}
    rest_q = {2: REST_Q_HIP_L.tolist()}
    nodes = [Node(name="voxels", mesh=0, skin=0)]
    for i in range(1, 6):
        nodes.append(Node(name=names[i], translation=list(map(float, rest_t[i])), rotation=rest_q.get(i, [0, 0, 0, 1])))
    nodes[1].children = [2, 4]
    nodes[2].children = [3]
    nodes[4].children = [5]
    joints = [1, 2, 3, 4, 5]
    parents = {1: -1, 2: 1, 3: 2, 4: 1, 5: 4}
    world = {}
    for n in joints:
        local = rev.trs_matrix(rest_t[n], rest_q.get(n, [0, 0, 0, 1]), [1, 1, 1])
        world[n] = local if parents[n] < 0 else world[parents[n]] @ local
    cube = np.array([[x, y, z] for x in (-1, 1) for y in (-1, 1) for z in (-1, 1)], dtype=np.float64) * 0.025
    faces = np.array([[0, 2, 1], [1, 2, 3], [4, 5, 6], [5, 7, 6], [0, 1, 4], [1, 5, 4],
                      [2, 6, 3], [3, 6, 7], [0, 4, 2], [2, 4, 6], [1, 3, 5], [3, 7, 5]])
    pos, jnt, idx = [], [], []
    for j, n in enumerate(joints):
        pos.append(cube + world[n][:3, 3] + np.array([0, -0.05, 0]))
        jnt.append(np.full((8, 4), 0, dtype=np.uint8))
        jnt[-1][:, 0] = j
        idx.append(faces + 8 * j)
    pos = np.concatenate(pos).astype("<f4")
    jnt = np.concatenate(jnt)
    wts = np.zeros((len(pos), 4), dtype="<f4")
    wts[:, 0] = 1.0
    idx = np.concatenate(idx).astype("<u2").reshape(-1)
    ibm = np.stack([np.linalg.inv(world[n]).T for n in joints]).astype("<f4")

    blob = bytearray()
    gltf = GLTF2(asset=Asset(version="2.0"), scene=0, scenes=[Scene(nodes=[0, 1])], nodes=nodes)
    gltf.bufferViews, gltf.accessors = [], []

    def add(arr: np.ndarray, comp: int, typ: str, bounds: bool = False, target=None):
        while len(blob) % 4:
            blob.append(0)
        gltf.bufferViews.append(BufferView(buffer=0, byteOffset=len(blob), byteLength=arr.nbytes, target=target))
        blob.extend(arr.tobytes())
        kw = {}
        if bounds:
            a2 = arr.reshape(len(arr), -1)
            kw = {"min": [float(v) for v in a2.min(0)], "max": [float(v) for v in a2.max(0)]}
        gltf.accessors.append(Accessor(bufferView=len(gltf.bufferViews) - 1, componentType=comp,
                                       count=int(arr.shape[0]), type=typ, **kw))
        return len(gltf.accessors) - 1

    a_pos = add(pos, 5126, "VEC3", True, 34962)
    a_j = add(jnt, 5121, "VEC4", False, 34962)
    a_w = add(wts, 5126, "VEC4", False, 34962)
    a_i = add(idx, 5123, "SCALAR", False, 34963)
    a_ibm = add(ibm, 5126, "MAT4")
    gltf.meshes = [Mesh(primitives=[Primitive(attributes=Attributes(POSITION=a_pos, JOINTS_0=a_j, WEIGHTS_0=a_w), indices=a_i)])]
    gltf.skins = [Skin(joints=joints, inverseBindMatrices=a_ibm, skeleton=1)]

    frames = 8
    times = (np.arange(frames + 1, dtype=np.float32) / np.float32(24)).astype("<f4")
    a_t = add(times, 5126, "SCALAR", True)
    # Swing: Hip_L をレスト相対 X 軸 ±30° でスイング（ループ閉）、Hip_R は逆位相
    ang = 30.0 * np.sin(2 * np.pi * np.arange(frames + 1) / frames)
    if seam_break:
        ang[-1] = 70.0  # 終端だけ大きくずらしてループ継ぎ目を壊す
    ql = np.stack([rev.q_mul(REST_Q_HIP_L, rev.euler_xyz_deg_to_q(a, 0, 0)) for a in ang])
    qr = np.stack([rev.euler_xyz_deg_to_q(-a, 0, 0) for a in ang])
    if sign_flip:
        qr[1::2] *= -1.0  # q と -q を交互に格納（同一姿勢）
    a_ql = add(ql.astype("<f4"), 5126, "VEC4")
    a_qr = add(qr.astype("<f4"), 5126, "VEC4")
    tr = np.tile(np.array([0, 0, 0], dtype="<f4"), (frames + 1, 1))
    tr[:, 1] = 0.01 * np.sin(2 * np.pi * np.arange(frames + 1) / frames)
    a_tr = add(tr.astype("<f4"), 5126, "VEC3")
    swing = Animation(name="Swing", extras={"loop": True}, samplers=[
        AnimationSampler(input=a_t, output=a_ql), AnimationSampler(input=a_t, output=a_qr),
        AnimationSampler(input=a_t, output=a_tr)], channels=[
        AnimationChannel(sampler=0, target=AnimationChannelTarget(node=2, path="rotation")),
        AnimationChannel(sampler=1, target=AnimationChannelTarget(node=4, path="rotation")),
        AnimationChannel(sampler=2, target=AnimationChannelTarget(node=1, path="translation"))])
    qk = np.tile(np.array([0, 0, 0, 1], dtype="<f4"), (frames + 1, 1))
    a_qk = add(qk, 5126, "VEC4")
    hold = Animation(name="Hold", extras={"loop": False}, samplers=[AnimationSampler(input=a_t, output=a_qk)],
                     channels=[AnimationChannel(sampler=0, target=AnimationChannelTarget(node=3, path="rotation"))])
    gltf.animations = [swing, hold]
    while len(blob) % 4:
        blob.append(0)
    gltf.buffers = [Buffer(byteLength=len(blob))]
    gltf.set_binary_blob(bytes(blob))
    gltf.save(str(path))
    return path


def test_synthetic_rest_relative_euler_single_axis(tmp_path: Path):
    src = _make_synthetic_glb(tmp_path / "s.glb")
    out = tmp_path / "p.glb"
    pga.apply_anim_patch(src, {"patches": [{"clip": "Swing", "bone": "Hip_L", "mode": "replace",
                                            "keys": [{"frame": 0, "euler_deg": [40.0, 0.0, 0.0]}]}]}, out, validate=False)
    rig = rev.load_rig(out)
    clip = rig.clip_by_name("Swing")
    expected = rev.q_mul(REST_Q_HIP_L, rev.euler_xyz_deg_to_q(40.0, 0.0, 0.0))  # q = rest_q ⊗ q_delta
    for t in clip.key_times():
        _, Q, _, _ = rev.local_pose(rig, clip, float(t))
        assert rev.q_angle_deg(Q[2], expected) < 1e-4
    # Hip_R / Root translation は不変
    co, cn = _channel_arrays(src), _channel_arrays(out)
    assert np.array_equal(co[("Swing", 4, "rotation")][1], cn[("Swing", 4, "rotation")][1])
    assert np.array_equal(co[("Swing", 1, "translation")][1], cn[("Swing", 1, "translation")][1])


def test_synthetic_parent_child_hierarchy_fk(tmp_path: Path):
    """親（Hip_L）だけを回すと子（Knee_L）のワールド位置が親回転で正しく運ばれる。"""
    src = _make_synthetic_glb(tmp_path / "s.glb")
    out = tmp_path / "p.glb"
    pga.apply_anim_patch(src, {"patches": [{"clip": "Hold", "bone": "Hip_L", "mode": "replace",
                                            "keys": [{"frame": 0, "euler_deg": [90.0, 0.0, 0.0]}]}]}, out, validate=False)
    rig = rev.load_rig(out)
    W = rev.pose_world(rig, rig.clip_by_name("Hold"), 0.0)
    hip, knee = W[2, :3, 3], W[3, :3, 3]
    q_hip = rev.q_mul(REST_Q_HIP_L, rev.euler_xyz_deg_to_q(90.0, 0, 0))
    expected = hip + rev.q_to_mat3(q_hip) @ np.array([0.0, -0.25, 0.0])
    assert np.allclose(knee, expected, atol=1e-6)
    assert abs(np.linalg.norm(knee - hip) - 0.25) < 1e-6


def test_mirror_pair_rules_and_inspect(tmp_path: Path):
    assert rev.mirror_name("Thigh_L") == "Thigh_R"
    assert rev.mirror_name("UpperArm_R") == "UpperArm_L"
    assert rev.mirror_name("Wing_L_Upper") == "Wing_R_Upper"
    assert rev.mirror_name("Leg_FL") == "Leg_FR"
    assert rev.mirror_name("LeftHand") is None or rev.mirror_name("LeftHand") == "RightHand"
    assert rev.mirror_name("Hand.l") == "Hand.r"
    assert rev.mirror_name("Spine") is None and rev.mirror_name("Pelvis") is None
    assert rev.side_of("Foot_L") == "L" and rev.side_of("Foot_R") == "R" and rev.side_of("Head") is None
    info = inspect_rig.inspect_rig(rev.load_rig(_make_synthetic_glb(tmp_path / "s.glb")), 70.0)
    pairs = {b["name"]: b["mirror_pair"] for b in info["bones"]}
    assert pairs["Hip_L"] == "Hip_R" and pairs["Knee_R"] == "Knee_L" and pairs["Root"] is None
    assert {b["name"]: b["rigid_vertex_count"] for b in info["bones"]}["Knee_L"] == 8
    assert {c["name"]: c["loop"] for c in info["clips"]} == {"Swing": True, "Hold": False}


def test_quaternion_sign_continuity_and_spike_is_sign_agnostic(tmp_path: Path):
    src = _make_synthetic_glb(tmp_path / "s.glb", sign_flip=True)
    # 監査: q/-q 交互格納でも回転スパイクとして扱わない（符号非依存角度）
    rep = audit.audit_glb(src, vox_per_meter=70.0)
    spikes = [f for f in rep["findings"] if f["metric"] == "rotation_spike" and f["bone_or_pair"] == "Hip_R"]
    assert not spikes
    assert rep["per_clip_stats"]["Swing"]["max_world_rot_deg_per_frame"] < 30.0
    flips = [f for f in rep["findings"] if f["metric"] == "quat_sign_flip" and f["bone_or_pair"] == "Hip_R"]
    assert flips  # 生キーの符号反転は情報として報告する
    # パッチ: 符号反転したキーを与えても出力は隣接 dot >= 0 に揃う
    out = tmp_path / "p.glb"
    q = rev.euler_xyz_deg_to_q(-20.0, 0, 0)
    pga.apply_anim_patch(src, {"patches": [{"clip": "Swing", "bone": "Hip_R", "mode": "replace", "keys": [
        {"frame": 0, "q": q.tolist()}, {"frame": 4, "q": (-q).tolist()}, {"frame": 8, "q": q.tolist()}]}]}, out, validate=False)
    vals = _channel_arrays(out)[("Swing", 4, "rotation")][1]
    assert (np.einsum("ij,ij->i", vals[1:], vals[:-1]) >= 0).all()


def test_loop_seam_detection(tmp_path: Path):
    ok = audit.audit_glb(_make_synthetic_glb(tmp_path / "ok.glb"), vox_per_meter=70.0)
    assert not [f for f in ok["findings"] if f["metric"] == "loop_seam"]
    bad = audit.audit_glb(_make_synthetic_glb(tmp_path / "bad.glb", seam_break=True), vox_per_meter=70.0)
    seam = [f for f in bad["findings"] if f["metric"] == "loop_seam" and f["clip"] == "Swing"]
    assert seam and seam[0]["severity"] in ("warning", "error")


def test_patch_keys_sorted_and_scale_default_ease_matches_editor():
    # 昇順でないキーでも展開結果は昇順キーと同一
    keys = [{"frame": 8, "q": [0, 0, 0, 1]}, {"frame": 0, "q": rev.euler_xyz_deg_to_q(30, 0, 0).tolist()}]
    a = pga._sample_bone_keys(keys, 8, np.zeros(3), np.array([0, 0, 0, 1.0]), np.ones(3))
    b = pga._sample_bone_keys(sorted(keys, key=lambda k: k["frame"]), 8, np.zeros(3), np.array([0, 0, 0, 1.0]), np.ones(3))
    for x, y in zip(a, b):
        assert np.array_equal(x, y)
    # ease 未指定のスケールは linear（anim_editor.html / humanoid_rig3h と同一規約）
    _, _, s = pga._sample_bone_keys([{"frame": 0, "s": [1, 1, 1]}, {"frame": 4, "s": [1.4, 1.4, 1.4]}],
                                    4, np.zeros(3), np.array([0, 0, 0, 1.0]), np.ones(3))
    assert abs(float(s[2, 0]) - 1.2) < 1e-6
    # 0.5 超のジャンプは step
    _, _, s = pga._sample_bone_keys([{"frame": 0, "s": [0, 0, 0]}, {"frame": 4, "s": [1, 1, 1]}],
                                    4, np.zeros(3), np.array([0, 0, 0, 1.0]), np.ones(3))
    assert float(s[3, 0]) == 0.0 and float(s[4, 0]) == 1.0


# ---------------------------------------------------------------------------
# 4. オラクル照合（ibuki_v2: build_ibuki_v2.run_pose_gates vs audit_animation）
# ---------------------------------------------------------------------------
@pytest.fixture(scope="module")
def ibuki_oracle():
    _need(IBUKI)
    import build_ibuki_v2 as bi

    parts = bi.build_ibuki_v2_parts(bi.INDEX, {})
    bi.WPTS = np.argwhere(parts["Weapon_R"] > 0).astype(float) + 0.5  # main() と同じ前提
    clips = bi.build_clips_from_config(bi.build_animation_config())
    return bi.run_pose_gates(parts, clips)


@pytest.fixture(scope="module")
def ibuki_audit():
    _need(IBUKI)
    return audit.audit_glb(IBUKI, vox_per_meter=70.0)


@pytest.mark.parametrize("clip", ["Idle", "Walk", "Combo1_Slash", "Combo2_Reverse", "Combo3_Benitsuki", "Iai_Flash", "Spear_Summon"])
def test_oracle_ibuki_pose_gates_match_audit(clip, ibuki_oracle, ibuki_audit):
    o = ibuki_oracle[clip]
    a = ibuki_audit["per_clip_stats"][clip]
    assert abs(a["lowest_foot_y_vox"] - o["lowest_foot_z"]) <= 0.5
    assert abs(a["max_lowest_foot_y_vox"] - o["max_lowest_foot_z"]) <= 0.5
    assert abs(a["max_world_rot_deg_per_frame"] - o["max_world_rot_per_frame_deg"]) <= 1.0
    assert abs(a["max_weapon_body_overlap_cells"] - o["max_weapon_body_overlap"]) <= 3
    assert ibuki_audit["voxel_method"] == "grid_solid"


# ---------------------------------------------------------------------------
# 5. ローカルサーバーの安全性
# ---------------------------------------------------------------------------
def test_server_source_path_validation():
    assert pga.resolve_repo_file("outputs/akane/glb/akane_swordswoman.glb") is not None or not AKANE.exists()
    assert pga.resolve_repo_file("../outside.glb") is None
    assert pga.resolve_repo_file("..\\..\\Windows\\win.ini") is None
    assert pga.resolve_repo_file(str(Path("C:/Windows/win.ini"))) is None
    assert pga.resolve_repo_file("") is None


def test_server_output_path_restricted_to_outputs_glb():
    assert pga.resolve_output_glb("outputs/_experimental/x/edited.glb") == (ROOT / "outputs/_experimental/x/edited.glb").resolve()
    assert pga.resolve_output_glb("scripts/evil.glb") is None
    assert pga.resolve_output_glb("outputs/x/evil.py") is None
    assert pga.resolve_output_glb("outputs/../scripts/evil.glb") is None
    assert pga.resolve_output_glb("outputsX/evil.glb") is None
    assert pga.resolve_output_glb(str(Path("C:/temp/evil.glb"))) is None


@pytest.mark.parametrize("origin,ok", [
    ("http://127.0.0.1:8765", True),
    ("http://localhost:8765", True),
    ("http://localhost", True),
    (None, False),
    ("", False),
    ("null", False),
    ("http://evil.example", False),
    ("http://127.0.0.1.evil.example:8765", False),
    ("https://localhost.evil:8765", False),
    ("file://", False),
])
def test_server_origin_validation(origin, ok):
    assert pga.is_allowed_origin(origin) is ok


# ---------------------------------------------------------------------------
# 6. contact sheet: クリップ名→番号解決とモデル高（全 primitive の合併 bbox）
# ---------------------------------------------------------------------------
def test_contact_sheet_clip_resolution_and_model_height(tmp_path: Path):
    import render_contact_sheet as rcs

    _need(AKANE)
    names, durs, height = rcs.clip_table(AKANE)
    assert names == ["Idle", "Walk", "Slash_Combo", "Crimson_Iai", "Guard_Parry"]
    assert abs(height - 1.557143) < 1e-4  # primitive 単体の高さではなくモデル全体
    assert rcs.resolve_clip_index([AKANE, AKANE], "Slash_Combo") == 2
    with pytest.raises(ValueError, match="Slash_Kombo"):
        rcs.resolve_clip_index([AKANE], "Slash_Kombo")
    syn = _make_synthetic_glb(tmp_path / "s.glb")
    with pytest.raises(ValueError):
        rcs.resolve_clip_index([AKANE, syn], "Idle")  # 片方に存在しない


def test_audit_explicit_contacts_foot_slip_and_holds(tmp_path: Path):
    """--contacts 指定時の foot_slip（ワールド水平変位）と明示ホールドのドリフトが実行・記録される。"""
    src = _make_synthetic_glb(tmp_path / "s.glb")
    contacts = {"feet": ["Knee_L", "Knee_R"],
                "clips": {"Swing": [{"bone": "Knee_L", "start_frame": 0, "end_frame": 8}]},
                "holds": {"Hold": [[0, 8]]}}
    rep = audit.audit_glb(src, vox_per_meter=70.0, contacts=contacts)
    slip = rep["per_clip_stats"]["Swing"]["foot_slip"]
    assert slip and slip[0]["bone"] == "Knee_L" and slip[0]["max_disp_vox"] > 0.0  # スイングで膝は水平移動する
    holds = [h for h in rep["per_clip_stats"]["Hold"]["holds"] if h["explicit"]]
    assert holds and holds[0]["max_drift_deg"] < 1e-3
    assert not [u for u in rep["unverified"] if u.startswith("foot_slip")]
    assert rep["bone_roles"]["feet"] == {"L": ["Knee_L"], "R": ["Knee_R"]}
    with pytest.raises(ValueError):
        audit.audit_glb(src, contacts={"clips": {"Swing": [{"bone": "Nope", "start_frame": 0, "end_frame": 2}]}})


# ===========================================================================
# V1.5: 役割別干渉しきい値・四足ラベル・接地雛形・L/R ミラーパッチ・疎キー抽出・--frame-time 実機撮影
# ===========================================================================
MAGMA_RAW = ROOT / "outputs" / "bosses" / "magma_tiger" / "raw_pre_brushup_magma_tiger.glb"


def _mirror_q(q):
    q = np.asarray(q, dtype=np.float64)
    return np.array([q[0], -q[1], -q[2], q[3]])


def _qdiff(a, b) -> float:
    return rev.q_angle_deg(a, b)


# --- 1. 役割別 self_collision しきい値 -------------------------------------------
@pytest.mark.parametrize("name,role", [
    ("LongHair", "accessory"), ("Ponytail", "accessory"), ("Cape", "accessory"), ("Scabbard", "accessory"),
    ("Ribbon_L", "accessory"), ("Tail_Base", "accessory"), ("Tail_Tip", "accessory"),
    ("Head", "core"), ("Forearm_L", "core"), ("Chest", "core"), ("Jaw", "core"), ("Wing_L_Outer", "core"),
    ("Weapon_R", "core"), ("Paw_FL", "core"),
])
def test_collision_role_classification(name, role):
    assert audit.collision_role(name) == role


def test_role_thresholds_ibuki_accessory_pair_downgraded(ibuki_audit):
    """LongHair|Forearm_L（133 cells）は accessory しきい値（warn 40 / error 160）で warning に。core ペアは従来どおり。"""
    thr = ibuki_audit["thresholds"]
    assert thr["self_collision_cells"] == {"warning": 8, "error": 40}
    assert thr["self_collision_cells_accessory"] == {"warning": 40, "error": 160}
    f = [x for x in ibuki_audit["findings"] if x["metric"] == "self_collision" and x["bone_or_pair"] == "LongHair|Forearm_L"
         and x["clip"] == "Combo1_Slash"]
    assert len(f) == 1 and f[0]["severity"] == "warning" and f[0]["observed"] == 133
    assert f[0]["collision_role"] == "accessory" and f[0]["threshold_key"] == "self_collision_cells_accessory"
    core = [x for x in ibuki_audit["findings"] if x["metric"] == "self_collision" and x["bone_or_pair"] == "Head|Forearm_R"]
    assert core and all(x["collision_role"] == "core" and x["threshold_key"] == "self_collision_cells" for x in core)
    # self_collision_pairs の形（"A|B": cells）は互換維持
    assert ibuki_audit["per_clip_stats"]["Combo1_Slash"]["self_collision_pairs"]["LongHair|Forearm_L"] == 133
    assert "LongHair" in ibuki_audit["bone_roles"]["collision_accessory"]
    # weapon_core（オラクル定義: 髪は core 側）は不変
    assert "LongHair" in ibuki_audit["bone_roles"]["weapon_core"]


def test_role_thresholds_akane_scabbard_finding_cleared_and_override():
    _need(AKANE)
    rep = audit.audit_glb(AKANE, clips=["Slash_Combo"], vox_per_meter=70.0)
    assert rep["per_clip_stats"]["Slash_Combo"]["self_collision_pairs"]["Scabbard|Forearm_L"] == 24
    assert not [f for f in rep["findings"] if f["bone_or_pair"] == "Scabbard|Forearm_L"]
    over = audit.parse_threshold_overrides(["self_collision_cells_accessory=10:20"])
    assert over == {"self_collision_cells_accessory": {"warning": 10.0, "error": 20.0}}
    rep2 = audit.audit_glb(AKANE, clips=["Slash_Combo"], vox_per_meter=70.0, thresholds=over)
    f = [x for x in rep2["findings"] if x["bone_or_pair"] == "Scabbard|Forearm_L"]
    assert f and f[0]["severity"] == "error"
    with pytest.raises(ValueError):
        audit.parse_threshold_overrides(["no_such_key=1:2"])


def test_role_thresholds_core_pair_unchanged_and_quadruped_feet_label():
    _need(MAGMA_RAW)
    rep = audit.audit_glb(MAGMA_RAW, clips=["ClawSwipe"], vox_per_meter=70.0)
    cj = [f for f in rep["findings"] if f["bone_or_pair"] == "Chest|Jaw"]
    assert cj and cj[0]["severity"] == "error" and cj[0]["observed"] == 43 and cj[0]["collision_role"] == "core"
    air = [f for f in rep["findings"] if f["metric"] == "both_feet_airborne"]
    assert air and air[0]["bone_or_pair"] == "Paws_4(Paw_FL+Paw_FR+Paw_BL+Paw_BR)"
    assert abs(air[0]["observed"] - 4.2458) < 1e-3  # 数値は V1 と同一（ラベルのみ変更）
    assert {"Tail_Base", "Tail_Mid", "Tail_Tip"} <= set(rep["bone_roles"]["collision_accessory"])


def test_feet_label_biped_compat():
    assert audit.feet_label(["Foot_L", "Foot_R"]) == "Foot_L+Foot_R"
    assert audit.feet_label(["Paw_FL", "Paw_FR", "Paw_BL", "Paw_BR"]) == "Paws_4(Paw_FL+Paw_FR+Paw_BL+Paw_BR)"
    assert audit.feet_label(["Hoof_FL", "Hoof_FR", "Hoof_BL", "Hoof_BR"]).startswith("Hooves_4(")
    assert audit.feet_label(["Foot_L", "Foot_R", "Claw_ML", "Claw_MR"]).startswith("Feet_4(")


# --- 2. --suggest-contacts ---------------------------------------------------------
def test_contact_ranges_pure_helper():
    h = np.array([0.0, 0.1, 0.2, 2.0, 3.0, 0.3, 0.4, 0.2, 0.1])
    v = np.array([0.0, 0.1, 0.1, 0.5, 0.5, 0.1, 0.1, 5.0, 0.1])
    # 高さ <= 0.5 かつ 速度 <= 1.0 の連続区間（最小 2 フレーム）
    assert audit.contact_ranges(h, v, height_vox=0.5, max_speed_vox_per_frame=1.0, min_frames=2) == [(0, 2), (5, 6)]
    assert audit.contact_ranges(h, None, height_vox=0.5, max_speed_vox_per_frame=None, min_frames=2) == [(0, 2), (5, 8)]


def test_suggest_contacts_template_roundtrip_and_audit_stays_unverified(tmp_path: Path):
    _need(AKANE)
    sug = audit.suggest_contacts(AKANE, clips=["Walk"], vox_per_meter=70.0)
    assert sug["schema"] == "pixel-to-voxel-pipeline/contacts-suggestion-v1"
    assert sug["status"] == "unverified_suggestion"
    assert sug["feet"] == ["Foot_L", "Foot_R"]
    ranges = sug["clips"]["Walk"]
    assert ranges and {r["bone"] for r in ranges} <= {"Foot_L", "Foot_R"}
    for r in ranges:
        assert isinstance(r["start_frame"], int) and isinstance(r["end_frame"], int)
        assert 0 <= r["start_frame"] <= r["end_frame"] <= 23
        assert r["max_height_vox"] <= 0.5
    # 雛形はそのまま --contacts に戻せる（往復性）
    rep = audit.audit_glb(AKANE, clips=["Walk"], vox_per_meter=70.0, contacts=sug)
    assert rep["per_clip_stats"]["Walk"]["foot_slip"]
    # CLI: --suggest-contacts だけでは監査は foot_slip を検査しない（unverified のまま）
    import subprocess
    out_c, out_j = tmp_path / "sug.json", tmp_path / "audit.json"
    subprocess.run([sys.executable, str(ROOT / "scripts" / "audit_animation.py"), "--glb", str(AKANE), "--clips", "Walk",
                    "--suggest-contacts", str(out_c), "--out-json", str(out_j)], check=True, cwd=ROOT,
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    cli_sug = json.loads(out_c.read_text(encoding="utf-8"))
    cli_rep = json.loads(out_j.read_text(encoding="utf-8"))
    assert cli_sug["clips"]["Walk"] == ranges
    assert "foot_slip" not in cli_rep["per_clip_stats"]["Walk"]
    assert [u for u in cli_rep["unverified"] if u.startswith("foot_slip")]
    assert not [f for f in cli_rep["findings"] if f["metric"] == "foot_slip"]


def test_suggest_contacts_quadruped_per_paw():
    _need(MAGMA_RAW)
    sug = audit.suggest_contacts(MAGMA_RAW, clips=["Walk"], vox_per_meter=70.0)
    assert sug["feet"] == ["Paw_FL", "Paw_FR", "Paw_BL", "Paw_BR"]
    # raw の Walk は後脚が一度も 0.5 vox 以内に接地しない（最低 1.08 vox の実欠陥）→ 前脚だけが雛形に載る
    assert {r["bone"] for r in sug["clips"]["Walk"]} == {"Paw_FL", "Paw_FR"}
    fl = [r for r in sug["clips"]["Walk"] if r["bone"] == "Paw_FL"]
    assert any(r["start_frame"] <= 14 and r["end_frame"] >= 19 for r in fl)


# --- 3. L/R ミラーパッチ -------------------------------------------------------------
def _delta_series(rig_o, rig_n, clip, bone):
    """各キー時刻の q_orig^-1 ⊗ q_new（元姿勢に対する差分回転）。"""
    co, cn = rig_o.clip_by_name(clip), rig_n.clip_by_name(clip)
    node = rig_o.node_index(bone)
    out = []
    for t in co.key_times():
        _, Qo, _, _ = rev.local_pose(rig_o, co, float(t))
        _, Qn, _, _ = rev.local_pose(rig_n, cn, float(t))
        out.append(rev.q_mul(rev.q_conj(Qo[node]), Qn[node]))
    return out


@pytest.mark.parametrize("spec", [{"mirror_to": "UpperArm_R"}, {"mirror": True}], ids=["mirror_to", "mirror_auto"])
def test_mirror_patch_left_right_symmetry_akane(spec, tmp_path: Path):
    _need(AKANE)
    entry = {"clip": "Slash_Combo", "bone": "UpperArm_L", "mode": "merge_keys", "keys": [
        {"frame": 2, "anchor": "original"},
        {"frame": 6, "euler_deg_add": [-20.0, 12.0, 7.0], "ease": "ease_out"},
        {"frame": 10, "anchor": "original"}], **spec}
    out = tmp_path / "m.glb"
    res = pga.apply_anim_patch(AKANE, {"patches": [entry]}, out, validate=False)
    bones = [(s["bone"], s.get("mirrored_from")) for s in res["summary"]]
    assert ("UpperArm_L", None) in bones and ("UpperArm_R", "UpperArm_L") in bones
    ro, rn = rev.load_rig(AKANE), rev.load_rig(out)
    frames = np.round(ro.clip_by_name("Slash_Combo").key_times() * 24).astype(int)
    dl = _delta_series(ro, rn, "Slash_Combo", "UpperArm_L")
    dr = _delta_series(ro, rn, "Slash_Combo", "UpperArm_R")
    # キーフレーム上で「右腕の差分 = 左腕の差分の X 鏡像」（区間内は各側の元モーションに沿って補間される）
    for f in (2, 6, 10):
        i = int(np.flatnonzero(frames == f)[0])
        assert _qdiff(_mirror_q(dl[i]), dr[i]) < 1e-3, f
    assert _qdiff(np.array([0, 0, 0, 1.0]), dl[int(np.flatnonzero(frames == 6)[0])]) > 20.0  # 実際に変化している


def test_mirror_patch_replace_whole_channel_is_mirror_image(tmp_path: Path):
    """レスト相対 euler の replace は全フレームで new_R(t) = mirrorX(new_L(t))。"""
    _need(AKANE)
    entry = {"clip": "Guard_Parry", "bone": "UpperArm_L", "mode": "replace", "mirror": True, "keys": [
        {"frame": 0, "euler_deg": [0.0, 0.0, 10.0]},
        {"frame": 8, "euler_deg": [-60.0, 25.0, 15.0], "ease": "ease_in"},
        {"frame": 20, "euler_deg": [-30.0, -10.0, 35.0], "ease": "smooth"}]}
    out = tmp_path / "m.glb"
    pga.apply_anim_patch(AKANE, {"patches": [entry]}, out, validate=False)
    rn = rev.load_rig(out)
    clip = rn.clip_by_name("Guard_Parry")
    nl, nr = rn.node_index("UpperArm_L"), rn.node_index("UpperArm_R")
    for t in clip.key_times():
        _, Q, _, _ = rev.local_pose(rn, clip, float(t))
        assert _qdiff(_mirror_q(Q[nl]), Q[nr]) < 1e-3


def test_mirror_patch_rest_relative_euler_q_and_translation():
    _need(MAGMA_RAW)
    rig = rev.load_rig(MAGMA_RAW)
    q_abs = rev.q_normalize([0.1, 0.2, -0.3, 0.9])
    entries = [
        {"clip": "ClawSwipe", "bone": "UpperLeg_FL", "mode": "replace", "mirror": True,
         "keys": [{"frame": 0, "euler_deg": [10.0, 20.0, 30.0], "t_add": [0.01, 0.02, 0.03]}]},
        {"clip": "RoarBreath", "bone": "ForeLeg_FL", "mode": "replace", "mirror_to": "ForeLeg_FR",
         "keys": [{"frame": 0, "q": q_abs.tolist()}]},
    ]
    fps, plan = pga._validate_patch_doc({"patches": entries}, rig, rev.file_sha256(MAGMA_RAW))
    by = {(p["clip"], p["bone"]): p for p in plan}
    kr = by[("ClawSwipe", "UpperLeg_FR")]["keys"][0]
    assert kr["euler_deg"] == [10.0, -20.0, -30.0] and kr["t_add"] == [-0.01, 0.02, 0.03]
    assert by[("ClawSwipe", "UpperLeg_FR")]["mirrored_from"] == "UpperLeg_FL"
    # q は「対側レスト ⊗ 鏡像(自レスト⁻¹ ⊗ q)」。レストが鏡像対称なら mirror(q) と一致
    qr = by[("RoarBreath", "ForeLeg_FR")]["keys"][0]["q"]
    assert _qdiff(qr, _mirror_q(q_abs)) < 1e-4
    rest_fl = rig.rest_q[rig.node_index("UpperLeg_FL")]
    rest_fr = rig.rest_q[rig.node_index("UpperLeg_FR")]
    ql = rev.q_mul(rest_fl, rev.euler_xyz_deg_to_q(10, 20, 30))
    qrr = rev.q_mul(rest_fr, rev.euler_xyz_deg_to_q(10, -20, -30))
    assert _qdiff(_mirror_q(ql), qrr) < 1e-4  # euler [x,-y,-z] は X 面鏡映と厳密に一致


def test_mirror_patch_errors(tmp_path: Path):
    _need(AKANE)
    base = {"clip": "Slash_Combo", "bone": "UpperArm_L", "mode": "merge_keys",
            "keys": [{"frame": 2, "anchor": "original"}, {"frame": 6, "euler_deg_add": [-10, 0, 0]}]}
    with pytest.raises(pga.AnimPatchError, match="UpperArm_X"):
        pga.apply_anim_patch(AKANE, {"patches": [{**base, "mirror_to": "UpperArm_X"}]}, tmp_path / "x.glb", validate=False)
    with pytest.raises(pga.AnimPatchError, match="mirror"):
        pga.apply_anim_patch(AKANE, {"patches": [{**base, "bone": "Spine", "mirror": True}]}, tmp_path / "x.glb", validate=False)
    with pytest.raises(pga.AnimPatchError, match="重複"):
        pga.apply_anim_patch(AKANE, {"patches": [{**base, "mirror": True}, {**base, "bone": "UpperArm_R"}]},
                             tmp_path / "x.glb", validate=False)
    with pytest.raises(pga.AnimPatchError, match="mirror"):
        pga.apply_anim_patch(AKANE, {"patches": [{**base, "mirror_to": "UpperArm_L"}]}, tmp_path / "x.glb", validate=False)
    # レストが鏡像でない（合成 fixture: Hip_L は Y90°、Hip_R は恒等）→ 黙って誤回転を出さず拒否
    src = _make_synthetic_glb(tmp_path / "s.glb")
    with pytest.raises(pga.AnimPatchError, match="鏡像"):
        pga.apply_anim_patch(src, {"patches": [{"clip": "Swing", "bone": "Hip_L", "mode": "replace", "mirror": True,
                                                "keys": [{"frame": 0, "euler_deg": [10, 0, 0]}]}]}, tmp_path / "y.glb", validate=False)
    assert not (tmp_path / "x.glb").exists() and not (tmp_path / "y.glb").exists()


# --- 4. 誤差上限付き疎キー抽出 -------------------------------------------------------
def _dense_local(rig, clip, node, fps=24):
    n = max(1, int(round(clip.duration * fps)))
    T, Q, S = [], [], []
    for f in range(n + 1):
        t, q, s, _ = rev.local_pose(rig, clip, min(f / fps, clip.duration))
        T.append(t[node]); Q.append(q[node]); S.append(s[node])
    return np.array(T), np.array(Q), np.array(S)


def test_simplify_error_bound_and_compression_akane(tmp_path: Path):
    import anim_simplify as asimp

    _need(AKANE)
    doc = asimp.simplify_glb_animations(AKANE, max_deg=2.5, max_m=0.008)
    assert doc["schema"] == "pixel-to-voxel-pipeline/anim-edit-v1"
    rig = rev.load_rig(AKANE)
    total_dense = total_sparse = 0
    for c in doc["clips"]:
        clip = rig.clip_by_name(c["name"])
        rep = c["simplify"]
        frames = c["frames"]
        for bone, keys in c["tracks"].items():
            node = rig.node_index(bone)
            info = rep["bones"][bone]
            fr = [k["frame"] for k in keys]
            assert fr[0] == 0 and fr[-1] == frames  # 端点保持
            assert rep["peak_frame"] in fr or info["dense_keys"] == len(fr)  # 攻撃ピーク保持
            paths = {p for k in keys for p in ("t", "q", "s") if p in k}
            assert all(all(p in k for p in paths) for k in keys)  # ボーン単位で全パスを持つ（rest 巻き戻り防止）
            T, Q, S = pga._sample_bone_keys(keys, frames, rig.rest_t[node], rig.rest_q[node], rig.rest_s[node])
            dT, dQ, dS = _dense_local(rig, clip, node)
            if "q" in paths:
                err = max(_qdiff(a, b) for a, b in zip(dQ, Q))
                assert err <= info["tol_deg"] + 1e-3, (c["name"], bone, err, info)
                assert abs(err - info["max_err_deg"]) < 1e-2
                assert info["tol_deg"] <= 2.5 + 1e-9
            if "t" in paths:
                assert float(np.abs(dT - T).max()) <= 0.008 + 1e-6
            total_dense += info["dense_keys"]
            total_sparse += len(fr)
    assert total_sparse < 0.6 * total_dense  # 間引けている


def test_simplify_keeps_extrema_and_endpoints_synthetic(tmp_path: Path):
    import anim_simplify as asimp

    src = _make_synthetic_glb(tmp_path / "s.glb")
    doc = asimp.simplify_glb_animations(src, max_deg=90.0, max_m=1.0)
    swing = next(c for c in doc["clips"] if c["name"] == "Swing")
    fr = [k["frame"] for k in swing["tracks"]["Hip_L"]]
    assert {0, 2, 6, 8} <= set(fr)  # sin 波の極値（f2=+30°, f6=-30°）と端点
    assert all("t" in k and "q" not in k for k in swing["tracks"]["Root"])  # 元に無いパスは足さない


def test_simplify_doc_applies_with_khronos_and_bound(tmp_path: Path):
    import anim_simplify as asimp

    _need(AKANE)
    doc = asimp.simplify_glb_animations(AKANE, max_deg=2.5, max_m=0.008)
    out = tmp_path / "simplified.glb"
    metrics = pga.patch_glb_animations(AKANE, doc, out)
    _khronos_ok(metrics)
    ro, rn = rev.load_rig(AKANE), rev.load_rig(out)
    for c in doc["clips"]:
        co, cn = ro.clip_by_name(c["name"]), rn.clip_by_name(c["name"])
        for f in range(c["frames"] + 1):
            _, Qo, _, _ = rev.local_pose(ro, co, min(f / 24, co.duration))
            _, Qn, _, _ = rev.local_pose(rn, cn, min(f / 24, cn.duration))
            for bone, info in c["simplify"]["bones"].items():
                n = ro.node_index(bone)
                assert _qdiff(Qo[n], Qn[n]) <= info["tol_deg"] + 2e-3


# --- 5. C++ ビューワー --frame-time 実機撮影 -----------------------------------------
def test_parse_frame_time_lines_and_legacy_viewer_detection():
    import render_contact_sheet as rcs

    txt = "noise\n[frame-time] model=0 clip=2 req_t=0.250000 fc=86 bake_dt=0.017000 f0=14 f1=15 alpha=0.705881 t_eff=0.250000\n"
    rows = rcs.parse_frame_time_lines(txt)
    assert rows == [{"model": 0, "clip": 2, "req_t": 0.25, "fc": 86, "bake_dt": 0.017, "f0": 14, "f1": 15,
                     "alpha": 0.705881, "t_eff": 0.25}]
    assert rcs.expected_bake_frames(1.4583333) == 86
    rcs.verify_frame_time(rows, n_models=1, frame=6, fps=24, durations=[1.4583333])
    with pytest.raises(RuntimeError, match="再ビルド"):
        rcs.verify_frame_time([], n_models=1, frame=6, fps=24, durations=[1.4583333])
    with pytest.raises(RuntimeError, match="ずれ"):
        rcs.verify_frame_time([{**rows[0], "t_eff": 0.30}], n_models=1, frame=6, fps=24, durations=[1.4583333])


def test_viewer_frame_time_exact_capture_real(tmp_path: Path):
    """実機: --frame-time は監査フレーム時刻ちょうどで姿勢化し、ベイク格子上では旧 --anim-frac と同一画素になる。"""
    import render_contact_sheet as rcs
    from PIL import Image, ImageChops

    _need(AKANE)
    if not rcs.VIEWER.exists():
        pytest.skip("quarter_viewer.exe が未ビルド")
    view = rcs.VIEWS[0]
    common = dict(ortho=2.4, target_y=0.87, spacing=1.0, title="t", subtitle="s")
    rows = rcs.capture([AKANE], 2, None, view, out=tmp_path / "t6.png", time_s=6 / 24, **common)
    rcs.verify_frame_time(rows, n_models=1, frame=6, fps=24, durations=[rcs.clip_table(AKANE)[1]["Slash_Combo"]])
    assert abs(rows[0]["t_eff"] - 0.25) < 1e-5 and rows[0]["fc"] == 86 and rows[0]["f0"] == 14
    # ベイク格子点（15 × 17ms）では補間経路と旧経路が画素一致
    rcs.capture([AKANE], 2, None, view, out=tmp_path / "grid_ft.png", time_s=15 * 0.017, **common)
    rcs.capture([AKANE], 2, 15 / 85, view, out=tmp_path / "grid_frac.png", **common)
    a, b = Image.open(tmp_path / "grid_ft.png").convert("RGB"), Image.open(tmp_path / "grid_frac.png").convert("RGB")
    assert ImageChops.difference(a, b).getbbox() is None
    # 格子外の 0.25s は f14 / f15 のどちらとも異なる（実際に補間している）
    rcs.capture([AKANE], 2, 14 / 85, view, out=tmp_path / "f14.png", **common)
    c = Image.open(tmp_path / "t6.png").convert("RGB")
    assert ImageChops.difference(c, b).getbbox() is not None
    assert ImageChops.difference(c, Image.open(tmp_path / "f14.png").convert("RGB")).getbbox() is not None
    # 終端フレーム（35）は末尾ベイクへ clamp されるが最寄り 24fps フレームは一致
    rows = rcs.capture([AKANE], 2, None, view, out=tmp_path / "t35.png", time_s=35 / 24, **common)
    rcs.verify_frame_time(rows, n_models=1, frame=35, fps=24, durations=[rcs.clip_table(AKANE)[1]["Slash_Combo"]])


def test_contact_sheet_auto_layout_fits_lineup():
    import render_contact_sheet as rcs

    lay = rcs.view_layout(n=3, extents={"x": 0.71, "z": 1.94, "h": 1.39}, view=("side", 0.0, 6.0, -90.0), user_spacing=1.0)
    assert lay["spacing"] >= 1.94 * 1.1
    assert lay["ortho"] * rcs.ASPECT >= 3 * lay["spacing"]
    lay2 = rcs.view_layout(n=2, extents={"x": 0.6, "z": 0.5, "h": 1.56}, view=("front", 0.0, 6.0, 0.0), user_spacing=1.0)
    assert lay2["spacing"] == 1.0 and lay2["ortho"] >= 1.56 * 1.55 - 1e-9
