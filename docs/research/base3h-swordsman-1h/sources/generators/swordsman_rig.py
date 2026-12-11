#!/usr/bin/env python3
"""3頭身ボクセル片手剣士リグ・GLBビルダー。

正式素体 `voxel_base3h_ref` の基本16ボーン・造形・バインド姿勢・基本4モーション（Idle/Walk/Dash/Jump）を
一切改変せずに継承し、`optional_sockets` の `Weapon_R`（親: Hand_R）へ独立片手剣アセットを剛体マウントする。
さらに計測点ノード（Grip / Blade_Base / Blade_Tip）を Weapon_R の子ノードとして配置し、
Khronos glTF Validator 0 errors / 0 warnings および audit_animation.py 完全互換を保証する。
"""
from __future__ import annotations

import copy
import json
import math
import sys
from pathlib import Path
from typing import Dict, List, Tuple

import numpy as np
from pygltflib import (
    Accessor,
    Animation,
    AnimationChannel,
    AnimationChannelTarget,
    AnimationSampler,
    Asset,
    Buffer,
    BufferView,
    GLTF2,
    Image as GLTFImage,
    Material,
    Mesh,
    Node,
    PbrMetallicRoughness,
    Primitive,
    Sampler,
    Scene,
    Skin,
    Texture,
    TextureInfo,
)

from weapon_sword_1h import (
    STANDARD_SWORD_1H,
    WEAPON_PRESETS,
    WeaponSpec,
    build_combined_palette_png,
    build_sword_voxels,
)


def load_base_ref(repo_root: Path):
    scripts_dir = str((repo_root / "scripts").resolve())
    if scripts_dir not in sys.path:
        sys.path.insert(0, scripts_dir)
    import build_voxel_base3h_ref as ref
    return ref


def get_swordsman_bones(ref) -> List[dict]:
    """正式16ボーン（index 0..15 不変）＋ Weapon_R ソケット（index 16, Hand_R 子）を返す。"""
    bones = copy.deepcopy(ref.BONES)
    weapon_socket = next(s for s in ref.OPTIONAL_SOCKETS if s["name"] == "Weapon_R")
    bones.append(copy.deepcopy(weapon_socket))
    return bones


def build_swordsman_meshes_vox(ref, weapon_spec: WeaponSpec = STANDARD_SWORD_1H) -> Tuple[Dict[str, Tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]], dict]:
    """正式素体15パーツ（無変更）＋ Weapon_R 独立片手剣メッシュをボクセル空間で構築する。"""
    body_parts, _ = ref.build_body_voxels()
    part_meshes_vox: Dict[str, Tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]] = {
        name: ref.greedy_mesh_part(grid) for name, grid in body_parts.items()
    }

    bone_pivot = {b["name"]: np.array(b["pivot"], dtype=np.float64) for b in ref.BONES}
    for side, sgn in (("L", +1), ("R", -1)):
        arm_parts, l_origin = ref.build_arm_local_voxels(side)
        sh_piv = bone_pivot[f"UpperArm_{side}"]
        ang = math.radians(-ref.ARM_ANGLE_DEG * sgn)
        for name, grid in arm_parts.items():
            pos, nrm, uv, idx = ref.greedy_mesh_part(grid)
            pos_rot = ref.rotate_y_vox(pos.astype(np.float64) - l_origin, ang) + sh_piv
            nrm_rot = ref.rotate_y_vox(nrm.astype(np.float64), ang)
            part_meshes_vox[name] = (pos_rot.astype(np.float32), nrm_rot.astype(np.float32), uv, idx)

    # 独立片手剣メッシュを Weapon_R ソケットピボットへ配置
    weapon_socket = next(s for s in ref.OPTIONAL_SOCKETS if s["name"] == "Weapon_R")
    w_piv = np.array(weapon_socket["pivot"], dtype=np.float64)
    w_grid, w_origin, contract = build_sword_voxels(weapon_spec)
    w_pos, w_nrm, w_uv, w_idx = ref.greedy_mesh_part(w_grid)
    w_pos_world = (w_pos.astype(np.float64) - w_origin[None, :]) + w_piv[None, :]
    part_meshes_vox["Weapon_R"] = (w_pos_world.astype(np.float32), w_nrm.astype(np.float32), w_uv, w_idx)

    return part_meshes_vox, contract


def export_swordsman_glb(
    ref,
    out_path: Path,
    anim_cfg: dict,
    weapon_spec: WeaponSpec = STANDARD_SWORD_1H,
) -> dict:
    """片手剣士GLB（基本16ボーン + Weapon_R ソケット + 計測点ノード + 全クリップ）を出力する。"""
    bones = get_swordsman_bones(ref)
    part_meshes_vox, contract = build_swordsman_meshes_vox(ref, weapon_spec)

    fps = anim_cfg["fps"]
    clips = {}
    for cname, cdata in anim_cfg["clips"].items():
        clips[cname] = {
            "frames": cdata["frames"],
            "duration": cdata["frames"] / float(fps),
            "loop": cdata["loop"],
            "peak": cdata.get("peak", cdata["frames"] // 2),
            "ground_clamp": cdata.get("ground_clamp", False),
            "skip_ground_compensate": cdata.get("skip_ground_compensate", True),
            "bones": {bn: ref.sample_track(keys, cdata["frames"], fps) for bn, keys in cdata["bones"].items()},
        }

    # skip_ground_compensate=False のクリップのみ接地補正（正式4クリップおよびIKベイク済みクリップは二重適用しない）
    foot_corners = {}
    for fname in ("Foot_L", "Foot_R"):
        vp = part_meshes_vox[fname][0].astype(np.float64)
        mn, mx = vp.min(axis=0), vp.max(axis=0)
        foot_corners[fname] = np.array(
            [[x, y, z] for x in (mn[0], mx[0]) for y in (mn[1], mx[1]) for z in (mn[2], mx[2])],
            dtype=np.float64,
        )
    compensate = {name: clip for name, clip in clips.items() if not clip["skip_ground_compensate"]}
    if compensate:
        ref.ground_compensate_clips(compensate, bones, foot_corners)

    scale = 1.0 / ref.VOX_PER_METER

    def to_gltf_pos(v: np.ndarray) -> np.ndarray:
        out = np.empty_like(v, dtype=np.float32)
        out[:, 0] = (v[:, 0] - ref.CX) * scale
        out[:, 1] = v[:, 2] * scale
        out[:, 2] = -(v[:, 1] - ref.CY) * scale
        return out

    def to_gltf_nrm(n: np.ndarray) -> np.ndarray:
        out = np.empty_like(n, dtype=np.float32)
        out[:, 0] = n[:, 0]
        out[:, 1] = n[:, 2]
        out[:, 2] = -n[:, 1]
        ln = np.linalg.norm(out, axis=1, keepdims=True)
        out /= np.maximum(ln, 1e-8)
        return out

    def to_gltf_pt(p: List[float]) -> List[float]:
        return [
            float(np.float32((p[0] - ref.CX) * scale)),
            float(np.float32(p[2] * scale)),
            float(np.float32(-(p[1] - ref.CY) * scale)),
        ]

    blob = bytearray()
    buffer_views: List[BufferView] = []
    accessors: List[Accessor] = []

    def add_bv(data: bytes, target: int | None = None, byte_stride: int | None = None) -> int:
        pad = (-len(blob)) % 4
        if pad:
            blob.extend(b"\x00" * pad)
        offset = len(blob)
        blob.extend(data)
        buffer_views.append(BufferView(buffer=0, byteOffset=offset, byteLength=len(data), target=target, byteStride=byte_stride))
        return len(buffer_views) - 1

    def add_acc(bv_idx: int, comp_type: int, count: int, acc_type: str, mn=None, mx=None) -> int:
        accessors.append(Accessor(bufferView=bv_idx, byteOffset=0, componentType=comp_type, count=count, type=acc_type, min=mn, max=mx))
        return len(accessors) - 1

    img_bv = add_bv(build_combined_palette_png(ref.CLAY_PALETTE, ref.PALETTE_INDEX))

    bone_index = {b["name"]: i for i, b in enumerate(bones)}
    max_verts = max(len(m[0]) for m in part_meshes_vox.values())
    if max_verts > 65535:
        raise RuntimeError(f"単一ボーン頂点数が uint16 上限超過: {max_verts}")

    shared_weights = np.zeros((max_verts, 4), dtype=np.float32)
    shared_weights[:, 0] = 1.0
    weights_bv = add_bv(shared_weights.tobytes(), target=34962, byte_stride=16)

    primitives: List[Primitive] = []
    total_verts = 0
    total_tris = 0
    global_min = np.array([float("inf")] * 3, dtype=np.float32)
    global_max = np.array([float("-inf")] * 3, dtype=np.float32)

    for b in bones:
        bname = b["name"]
        if bname not in part_meshes_vox:
            continue
        pos_v, nrm_v, uv_v, idx_v = part_meshes_vox[bname]
        if len(pos_v) == 0:
            continue

        pos_g = to_gltf_pos(pos_v)
        nrm_g = to_gltf_nrm(nrm_v)
        uv_g = uv_v.astype(np.float32)
        idx_u16 = idx_v.astype(np.uint16)
        joints = np.zeros((len(pos_g), 4), dtype=np.uint8)
        joints[:, 0] = bone_index[bname]

        global_min = np.minimum(global_min, pos_g.min(axis=0))
        global_max = np.maximum(global_max, pos_g.max(axis=0))
        total_verts += len(pos_g)
        total_tris += len(idx_u16) // 3

        pos_bv = add_bv(pos_g.tobytes(), target=34962)
        nrm_bv = add_bv(nrm_g.tobytes(), target=34962)
        uv_bv = add_bv(uv_g.tobytes(), target=34962)
        jnt_bv = add_bv(joints.tobytes(), target=34962)
        idx_bv = add_bv(idx_u16.tobytes(), target=34963)

        pos_acc = add_acc(pos_bv, 5126, len(pos_g), "VEC3", mn=[float(v) for v in pos_g.min(axis=0)], mx=[float(v) for v in pos_g.max(axis=0)])
        nrm_acc = add_acc(nrm_bv, 5126, len(nrm_g), "VEC3", mn=[float(v) for v in nrm_g.min(axis=0)], mx=[float(v) for v in nrm_g.max(axis=0)])
        uv_acc = add_acc(uv_bv, 5126, len(uv_g), "VEC2")
        jnt_acc = add_acc(jnt_bv, 5121, len(joints), "VEC4")
        wgt_acc = add_acc(weights_bv, 5126, len(pos_g), "VEC4")
        idx_acc = add_acc(idx_bv, 5123, len(idx_u16), "SCALAR")

        primitives.append(Primitive(
            attributes={
                "POSITION": pos_acc,
                "NORMAL": nrm_acc,
                "TEXCOORD_0": uv_acc,
                "JOINTS_0": jnt_acc,
                "WEIGHTS_0": wgt_acc,
            },
            indices=idx_acc,
            material=0,
            extras={"bone": bname, "is_weapon": bname == "Weapon_R"},
        ))

    pivots_g = {b["name"]: np.array(to_gltf_pt(b["pivot"]), dtype=np.float32) for b in bones}
    children_map: Dict[str, List[int]] = {b["name"]: [] for b in bones}
    for i, b in enumerate(bones):
        if b["parent"] is not None:
            children_map[b["parent"]].append(i)

    # 非変形計測点ノード（Weapon_R の子として Grip / Blade_Base / Blade_Tip を追加）
    lm_start_idx = len(bones)
    children_map["Weapon_R"].extend([lm_start_idx, lm_start_idx + 1, lm_start_idx + 2])

    nodes: List[Node] = []
    for i, b in enumerate(bones):
        p = b["parent"]
        t = pivots_g[b["name"]] if p is None else (pivots_g[b["name"]] - pivots_g[p])
        node_kwargs = {"name": b["name"], "translation": [float(t[0]), float(t[1]), float(t[2])]}
        if children_map[b["name"]]:
            node_kwargs["children"] = children_map[b["name"]]
        if b["name"] == "Weapon_R":
            node_kwargs["extras"] = {"socket": "Weapon_R", "weapon_contract": contract}
        nodes.append(Node(**node_kwargs))

    lm = contract["landmarks_gltf_local_m"]
    nodes.append(Node(name="Grip", translation=lm["Grip"]))
    nodes.append(Node(name="Blade_Base", translation=lm["Blade_Base"]))
    nodes.append(Node(name="Blade_Tip", translation=lm["Blade_Tip"]))

    mesh_node_idx = len(nodes)
    nodes.append(Node(name="VoxelBase3H_Swordsman_Mesh", mesh=0, skin=0))

    ibms = []
    for b in bones:
        m = np.eye(4, dtype=np.float32)
        m[:3, 3] = -pivots_g[b["name"]]
        ibms.append(m.reshape(16, order="F"))
    ibm_bv = add_bv(np.vstack(ibms).astype(np.float32).tobytes())
    ibm_acc = add_acc(ibm_bv, 5126, len(bones), "MAT4")

    gltf_anims: List[Animation] = []
    for clip_name, clip in clips.items():
        frames = clip["frames"]
        times = np.array([f / float(fps) for f in range(frames + 1)], dtype=np.float32)
        t_bv = add_bv(times.tobytes())
        t_acc = add_acc(t_bv, 5126, len(times), "SCALAR", mn=[float(times[0])], mx=[float(times[-1])])

        channels: List[AnimationChannel] = []
        samplers: List[AnimationSampler] = []

        for bname, track in clip["bones"].items():
            if bname not in bone_index:
                continue
            b_idx = bone_index[bname]
            parent_name = bones[b_idx]["parent"]
            rest_t = pivots_g[bname] if parent_name is None else (pivots_g[bname] - pivots_g[parent_name])

            quats = np.zeros((frames + 1, 4), dtype=np.float32)
            prev_q = None
            for f, k in enumerate(track):
                qg = ref.vox_quat_to_gltf_quat(ref.euler_xyz_to_quat_vox(*k["euler"]))
                qg /= max(float(np.linalg.norm(qg)), 1e-8)
                if prev_q is not None and float(np.dot(prev_q, qg)) < 0.0:
                    qg = -qg
                prev_q = qg
                quats[f] = qg.astype(np.float32)

            q_bv = add_bv(quats.tobytes())
            q_acc = add_acc(q_bv, 5126, len(quats), "VEC4")
            s_idx = len(samplers)
            samplers.append(AnimationSampler(input=t_acc, output=q_acc, interpolation="LINEAR"))
            channels.append(AnimationChannel(sampler=s_idx, target=AnimationChannelTarget(node=b_idx, path="rotation")))

            if any(any(abs(v) > 1e-6 for v in k["offset"]) for k in track):
                trans = np.zeros((frames + 1, 3), dtype=np.float32)
                for f, k in enumerate(track):
                    ox, oy, oz = k["offset"]
                    trans[f] = rest_t + np.array([ox * scale, oz * scale, -oy * scale], dtype=np.float32)
                tr_bv = add_bv(trans.tobytes())
                tr_acc = add_acc(tr_bv, 5126, len(trans), "VEC3")
                s_idx2 = len(samplers)
                samplers.append(AnimationSampler(input=t_acc, output=tr_acc, interpolation="LINEAR"))
                channels.append(AnimationChannel(sampler=s_idx2, target=AnimationChannelTarget(node=b_idx, path="translation")))

        gltf_anims.append(Animation(name=clip_name, channels=channels, samplers=samplers, extras={"loop": bool(clip["loop"])}))

    pad = (-len(blob)) % 4
    if pad:
        blob.extend(b"\x00" * pad)

    gltf = GLTF2(
        asset=Asset(version="2.0", generator="pixel-to-voxel-pipeline/voxel_base3h_swordsman_1h"),
        scene=0,
        scenes=[Scene(nodes=[0, mesh_node_idx])],
        nodes=nodes,
        meshes=[Mesh(name="VoxelBase3H_Swordsman_1H", primitives=primitives)],
        skins=[Skin(name="VoxelBase3H_Swordsman_Skin", inverseBindMatrices=ibm_acc, joints=list(range(len(bones))), skeleton=0)],
        materials=[
            Material(
                name="SwordsmanClayWeaponPalette",
                pbrMetallicRoughness=PbrMetallicRoughness(
                    baseColorTexture=TextureInfo(index=0),
                    metallicFactor=0.0,
                    roughnessFactor=0.85,
                ),
            )
        ],
        textures=[Texture(sampler=0, source=0)],
        images=[GLTFImage(bufferView=img_bv, mimeType="image/png")],
        samplers=[Sampler(magFilter=9728, minFilter=9728, wrapS=33071, wrapT=33071)],
        animations=gltf_anims,
        accessors=accessors,
        bufferViews=buffer_views,
        buffers=[Buffer(byteLength=len(blob))],
    )
    gltf.set_binary_blob(bytes(blob))
    out_path.parent.mkdir(parents=True, exist_ok=True)
    gltf.save_binary(str(out_path))

    return {
        "file": str(out_path),
        "file_size_bytes": out_path.stat().st_size,
        "vox_per_meter": ref.VOX_PER_METER,
        "total_vertices": total_verts,
        "total_triangles": total_tris,
        "primitives": len(primitives),
        "base_bones": 16,
        "weapon_sockets": 1,
        "total_joints": len(bones),
        "weapon_id": weapon_spec.weapon_id,
        "animations": list(clips.keys()),
        "bounds_m": {
            "min": [round(float(x), 4) for x in global_min],
            "max": [round(float(x), 4) for x in global_max],
            "size": [round(float(global_max[i] - global_min[i]), 4) for i in range(3)],
        },
        "weapon_contract": contract,
    }
