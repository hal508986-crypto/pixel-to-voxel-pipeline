#!/usr/bin/env python3
"""P1 モジュラーキャラクター GLB エクスポーター。

既存 `build_voxel_base3h_ref.py` の `greedy_mesh_part()`, `rotate_y_vox()`,
`build_animation_config()`, `sample_track()` を再利用し、共通 16 ボーンリグ＋
正式 4 クリップ (Idle / Walk / Dash / Jump)＋カスタム 256×1 パレット PNG を持つ
Khronos 0 errors / 0 warnings 準拠 GLB を出力する。
"""
from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path
from typing import Dict, List, Mapping, Tuple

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

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from compose_character import ComposedCharacter, compose_character
from core.asset_io import PARTS_DIR, discover_parts, load_part_asset
from core.base_ref import (
    SPACE_ARM_LOCAL_L,
    SPACE_ARM_LOCAL_R,
    SPACE_BODY_WORLD,
    get_bone_id_map,
    load_base_ref,
)
from core.palette import (
    build_palette_png_bytes,
    compute_modular_palette_grid,
    load_palette_spec,
)


def _mesh_composed_character(comp: ComposedCharacter, ref) -> Dict[str, Tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]]:
    """合成済みボクセルを既存 greedy_mesh_part + rotate_y_vox でボーン別メッシングする。"""
    part_meshes_vox: Dict[str, Tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]] = {}
    for name, grid in comp.body_bone_grids.items():
        if np.any(grid > 0):
            part_meshes_vox[name] = ref.greedy_mesh_part(grid)

    bone_pivot = {b["name"]: np.array(b["pivot"], dtype=np.float64) for b in ref.BONES}
    for side, sgn, arm_grids, l_origin in (
        ("L", +1, comp.arm_l_bone_grids, comp.arm_l_origin),
        ("R", -1, comp.arm_r_bone_grids, comp.arm_r_origin),
    ):
        sh_piv = bone_pivot[f"UpperArm_{side}"]
        ang = math.radians(-ref.ARM_ANGLE_DEG * sgn)
        for name, grid in arm_grids.items():
            if not np.any(grid > 0):
                continue
            pos, nrm, uv, idx = ref.greedy_mesh_part(grid)
            if len(pos) == 0:
                continue
            pos_rot = ref.rotate_y_vox(pos.astype(np.float64) - l_origin, ang) + sh_piv
            nrm_rot = ref.rotate_y_vox(nrm.astype(np.float64), ang)
            part_meshes_vox[name] = (pos_rot.astype(np.float32), nrm_rot.astype(np.float32), uv, idx)

    return part_meshes_vox


def _build_formal_clips(ref) -> dict:
    """正式アニメーション定義を読み込み、密トラックを再イージング・二重接地補正なしで構築する。"""
    anim_cfg = ref.build_animation_config()
    fps = anim_cfg["fps"]
    clips = {
        cname: {
            "frames": cdata["frames"],
            "duration": cdata["frames"] / float(fps),
            "loop": cdata["loop"],
            "peak": cdata["peak"],
            "ground_clamp": cdata["ground_clamp"],
            "skip_ground_compensate": cdata.get("skip_ground_compensate", False),
            "bones": {bn: ref.sample_track(keys, cdata["frames"], fps) for bn, keys in cdata["bones"].items()},
        }
        for cname, cdata in anim_cfg["clips"].items()
    }
    return clips


def write_rigged_glb(
    out_path: Path,
    part_meshes_vox: Dict[str, Tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]],
    ref,
    clips: dict,
    palette_png: bytes,
    material_name: str = "ModularCharPalette",
    mesh_name: str = "ModularVoxelChar",
) -> dict:
    """既存 export_glb() と完全互換の glTF 2.0 バイナリをカスタムパレット PNG で出力する。"""
    bones = ref.BONES
    vox_per_meter = ref.VOX_PER_METER
    scale = 1.0 / vox_per_meter
    cx, cy = ref.CX, ref.CY

    def to_gltf_pos(v: np.ndarray) -> np.ndarray:
        out = np.empty_like(v, dtype=np.float32)
        out[:, 0] = (v[:, 0] - cx) * scale
        out[:, 1] = v[:, 2] * scale
        out[:, 2] = -(v[:, 1] - cy) * scale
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
            float(np.float32((p[0] - cx) * scale)),
            float(np.float32(p[2] * scale)),
            float(np.float32(-(p[1] - cy) * scale)),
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

    def add_acc(bv_idx: int, comp_type: int, count: int, acc_type: str,
                mn: list | None = None, mx: list | None = None) -> int:
        accessors.append(Accessor(
            bufferView=bv_idx,
            byteOffset=0,
            componentType=comp_type,
            count=count,
            type=acc_type,
            min=mn,
            max=mx,
        ))
        return len(accessors) - 1

    img_bv = add_bv(palette_png)

    bone_index = {b["name"]: i for i, b in enumerate(bones)}
    non_empty_counts = [len(m[0]) for m in part_meshes_vox.values() if len(m[0]) > 0]
    if not non_empty_counts:
        raise RuntimeError("出力対象のメッシュが空です。")
    max_verts = max(non_empty_counts)
    if max_verts > 65535:
        raise RuntimeError(f"単一ボーン頂点数が uint16 上限を超過しました: {max_verts}")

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

        pmin = [float(v) for v in pos_g.min(axis=0)]
        pmax = [float(v) for v in pos_g.max(axis=0)]
        nmin = [float(v) for v in nrm_g.min(axis=0)]
        nmax = [float(v) for v in nrm_g.max(axis=0)]

        pos_acc = add_acc(pos_bv, 5126, len(pos_g), "VEC3", mn=pmin, mx=pmax)
        nrm_acc = add_acc(nrm_bv, 5126, len(nrm_g), "VEC3", mn=nmin, mx=nmax)
        uv_acc = add_acc(uv_bv, 5126, len(uv_g), "VEC2")
        jnt_acc = add_acc(jnt_bv, 5121, len(joints), "VEC4")
        wgt_acc = add_acc(weights_bv, 5126, len(pos_g), "VEC4")
        idx_acc = add_acc(idx_bv, 5123, len(idx_u16), "SCALAR")

        primitives.append(
            Primitive(
                attributes={
                    "POSITION": pos_acc,
                    "NORMAL": nrm_acc,
                    "TEXCOORD_0": uv_acc,
                    "JOINTS_0": jnt_acc,
                    "WEIGHTS_0": wgt_acc,
                },
                indices=idx_acc,
                material=0,
            )
        )

    pivots_g = {b["name"]: np.array(to_gltf_pt(b["pivot"]), dtype=np.float32) for b in bones}
    children_map: Dict[str, List[int]] = {b["name"]: [] for b in bones}
    for i, b in enumerate(bones):
        if b["parent"] is not None:
            children_map[b["parent"]].append(i)

    nodes: List[Node] = []
    for i, b in enumerate(bones):
        p = b["parent"]
        t = pivots_g[b["name"]] if p is None else (pivots_g[b["name"]] - pivots_g[p])
        node_kwargs = {"name": b["name"], "translation": [float(t[0]), float(t[1]), float(t[2])]}
        if children_map[b["name"]]:
            node_kwargs["children"] = children_map[b["name"]]
        nodes.append(Node(**node_kwargs))

    mesh_node_idx = len(nodes)
    nodes.append(Node(name=f"{mesh_name}_Mesh", mesh=0, skin=0))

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
        times = np.array([f / 24.0 for f in range(frames + 1)], dtype=np.float32)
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
        asset=Asset(version="2.0", generator="pixel-to-voxel-pipeline/character_creator_p1"),
        scene=0,
        scenes=[Scene(nodes=[0, mesh_node_idx])],
        nodes=nodes,
        meshes=[Mesh(name=mesh_name, primitives=primitives)],
        skins=[Skin(name=f"{mesh_name}_Skin", inverseBindMatrices=ibm_acc, joints=list(range(len(bones))), skeleton=0)],
        materials=[
            Material(
                name=material_name,
                pbrMetallicRoughness=PbrMetallicRoughness(
                    baseColorTexture=TextureInfo(index=0),
                    metallicFactor=0.0,
                    roughnessFactor=0.88,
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
        "vox_per_meter": vox_per_meter,
        "total_vertices": total_verts,
        "total_triangles": total_tris,
        "primitives": len(primitives),
        "max_primitive_vertices": max_verts,
        "bones": len(bones),
        "animations": list(clips.keys()),
        "bounds_m": {
            "min": [round(float(x), 4) for x in global_min],
            "max": [round(float(x), 4) for x in global_max],
            "size": [round(float(global_max[i] - global_min[i]), 4) for i in range(3)],
        },
    }


def export_composed_character_glb(
    comp: ComposedCharacter,
    out_path: Path,
    repo_root: Path | None = None,
) -> dict:
    """合成済みキャラクターを GLB としてエクスポートする。"""
    ref = load_base_ref(repo_root)
    part_meshes_vox = _mesh_composed_character(comp, ref)
    clips = _build_formal_clips(ref)
    if comp.base_mode == "clay" and len(comp.applied_parts) == 0:
        pal_png = ref.build_palette_png()
        mat_name = "NeutralClayPalette"
    else:
        pal_png = build_palette_png_bytes(color_overrides=comp.color_overrides)
        mat_name = "ModularCharPalette"
    metrics = write_rigged_glb(
        out_path=out_path,
        part_meshes_vox=part_meshes_vox,
        ref=ref,
        clips=clips,
        palette_png=pal_png,
        material_name=mat_name,
    )
    metrics["applied_parts"] = [m["asset_id"] for m in comp.applied_parts]
    metrics["overlap_stats"] = comp.overlap_stats
    return metrics


def export_viewer_part_glb(
    asset_id: str,
    out_path: Path,
    parts_dir: Path = PARTS_DIR,
    repo_root: Path | None = None,
) -> dict:
    """ビューワーでのリアルタイム着脱用：単体パーツを共通16ボーン＋4クリップ付き GLB として出力する。

    - Paint パーツ (Face): 素体 Head 前面から 0.08 vox だけ前方へオフセットしたデカール層ではなく、
      素体 Head に Paint 合成した Head 単体メッシュとして出力することで Z-fighting をゼロにする。
    - Overlay / Replace / Attachment パーツ: 該当パーツのみのボクセルを共通骨格でスキニング出力する。
    """
    ref = load_base_ref(repo_root)
    registry = discover_parts(parts_dir)
    meta, vdata = load_part_asset(registry[asset_id])
    bone_id_map = get_bone_id_map(repo_root)
    pal_spec = load_palette_spec()
    clips = _build_formal_clips(ref)

    if meta["compose_mode"] == "paint":
        # Paintパーツは素体Headに焼き込んだHeadプリミティブとして出力（Z-fighting完全回避）
        comp = compose_character([asset_id], parts_dir=parts_dir, base_mode="skin", repo_root=repo_root)
        head_only = {"Head": ref.greedy_mesh_part(comp.body_bone_grids["Head"])}
        pal_png = build_palette_png_bytes()
        return write_rigged_glb(out_path, head_only, ref, clips, pal_png, mesh_name=f"Part_{asset_id}")

    arm_l_parts, arm_l_origin = ref.build_arm_local_voxels("L")
    arm_r_parts, arm_r_origin = ref.build_arm_local_voxels("R")
    arm_shape = next(iter(arm_l_parts.values())).shape

    shapes = {
        SPACE_BODY_WORLD: ref.SHAPE,
        SPACE_ARM_LOCAL_L: arm_shape,
        SPACE_ARM_LOCAL_R: arm_shape,
    }
    bone_meshes: Dict[str, Tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]] = {}
    bone_pivot = {b["name"]: np.array(b["pivot"], dtype=np.float64) for b in ref.BONES}

    for sp_id, shape in shapes.items():
        m = vdata.space_id == sp_id
        if not np.any(m):
            continue
        owner = np.zeros(shape, dtype=np.uint8)
        mat = np.zeros(shape, dtype=np.uint8)
        bias = np.zeros(shape, dtype=np.float32)
        fpal = np.zeros(shape, dtype=np.uint8)
        c = vdata.coords[m]
        xs, ys, zs = c[:, 0], c[:, 1], c[:, 2]
        owner[xs, ys, zs] = vdata.bone_id[m]
        mat[xs, ys, zs] = vdata.mat_id[m]
        bias[xs, ys, zs] = vdata.bias[m]
        fpal[xs, ys, zs] = vdata.fixed_pal[m]

        pgrid = compute_modular_palette_grid(mat, bias, fpal, spec=pal_spec)
        for bname, bid in bone_id_map.items():
            bgrid = np.where(owner == bid, pgrid, 0).astype(np.uint8)
            if not np.any(bgrid > 0):
                continue
            pos, nrm, uv, idx = ref.greedy_mesh_part(bgrid)
            if len(pos) == 0:
                continue
            if sp_id in (SPACE_ARM_LOCAL_L, SPACE_ARM_LOCAL_R):
                side = "L" if sp_id == SPACE_ARM_LOCAL_L else "R"
                sgn = +1 if side == "L" else -1
                l_origin = arm_l_origin if side == "L" else arm_r_origin
                sh_piv = bone_pivot[f"UpperArm_{side}"]
                ang = math.radians(-ref.ARM_ANGLE_DEG * sgn)
                pos = (ref.rotate_y_vox(pos.astype(np.float64) - l_origin, ang) + sh_piv).astype(np.float32)
                nrm = ref.rotate_y_vox(nrm.astype(np.float64), ang).astype(np.float32)
            bone_meshes[bname] = (pos, nrm, uv, idx)

    pal_png = build_palette_png_bytes()
    return write_rigged_glb(out_path, bone_meshes, ref, clips, pal_png, mesh_name=f"Part_{asset_id}")


def main() -> None:
    parser = argparse.ArgumentParser(description="プリセットまたはパーツ指定からキャラクターGLBを出力する。")
    parser.add_argument("--preset", type=Path, default=None, help="プリセットJSONパス")
    parser.add_argument("--parts", nargs="*", default=[], help="パーツIDリスト")
    parser.add_argument("--out", type=Path, required=True, help="出力GLBパス")
    parser.add_argument("--base-mode", choices=["skin", "clay"], default="skin")
    args = parser.parse_args()

    part_ids: List[str] = list(args.parts)
    colors: Dict[str, str] = {}
    if args.preset is not None:
        preset = json.loads(args.preset.read_text(encoding="utf-8"))
        part_ids = [v for v in preset.get("parts", {}).values() if v]
        colors = preset.get("colors", {})

    comp = compose_character(part_ids, color_overrides=colors, base_mode=args.base_mode)
    metrics = export_composed_character_glb(comp, args.out)
    print(json.dumps(metrics, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
