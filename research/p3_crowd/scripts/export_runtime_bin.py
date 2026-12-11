#!/usr/bin/env python3
"""P3 C++ランタイム向け独自バイナリ形式 (vxbin_v1.0) オフラインエクスポータ + Python合成ゴールデン出力。

フォーマット仕様（すべて Little-Endian、ヘッダ末尾にペイロードCRC32を格納）:
- .vxbase (magic="VXBS", ver=1.0): 正式素体 body_world + arm_local_L/R の疎ボクセル＋腕原点
- .vxpart (magic="VXPT", ver=1.0): PartVoxelData 全9配列（coords, mat_id, bias, fixed_pal, bone_id, space_id, hide_coords, hide_bone_id, hide_space_id）＋メタデータ
- .vxskel (magic="VXSK", ver=1.0): 16ボーン骨格（親インデックス、ピボット、A-pose角度、vox_per_meter、グリッド形状）
- .vxanim (magic="VXAN", ver=1.0): 正式4クリップ（Idle/Walk/Dash/Jump）のボーン別キーフレーム（translation + quaternion）
"""
from __future__ import annotations

import json
import struct
import sys
import zlib
from pathlib import Path

import numpy as np

SCRIPT_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = SCRIPT_DIR.parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from compose_character import compose_character
from core.asset_io import PARTS_DIR, discover_parts, load_all_part_metadata, load_part_asset
from core.base_ref import (
    SPACE_ARM_LOCAL_L,
    SPACE_ARM_LOCAL_R,
    SPACE_BODY_WORLD,
    get_bone_id_map,
    get_bone_names,
    load_base_ref,
)
from core.revision import BINARY_FORMAT_VERSION, compute_all_revisions
from export_glb import export_composed_character_glb

VER_MAJOR = 1
VER_MINOR = 0


def _wrap_container(magic: bytes, payload: bytes, rev_str: str) -> bytes:
    """共通コンテナヘッダ (32 bytes, 4-byte aligned):
    [0..4]   magic (4B ASCII)
    [4..6]   ver_major (u16)
    [6..8]   ver_minor (u16)
    [8..12]  payload_size (u32)
    [12..16] payload_crc32 (u32)
    [16..32] revision_ascii (16B zero-padded)
    """
    assert len(magic) == 4
    crc = zlib.crc32(payload) & 0xFFFFFFFF
    rev_b = rev_str.encode("ascii", errors="ignore")[:16].ljust(16, b"\x00")
    header = struct.pack("<4sHHII16s", magic, VER_MAJOR, VER_MINOR, len(payload), crc, rev_b)
    return header + payload


def export_vxbase(out_path: Path, base_rev: str) -> dict:
    from compose_character import _build_base_state
    ref = load_base_ref()
    bone_id_map = get_bone_id_map()
    spaces, arm_l_origin, arm_r_origin = _build_base_state(ref, bone_id_map, base_mode="skin")

    coords_list, mat_list, fpal_list, bone_list, space_list = [], [], [], [], []
    for sp_id in (SPACE_BODY_WORLD, SPACE_ARM_LOCAL_L, SPACE_ARM_LOCAL_R):
        st = spaces[sp_id]
        xs, ys, zs = np.nonzero(st["owner"] > 0)
        if len(xs) == 0:
            continue
        coords_list.append(np.stack([xs, ys, zs], axis=1).astype(np.int16))
        mat_list.append(st["mat"][xs, ys, zs].astype(np.uint8))
        fpal_list.append(st["fixed_pal"][xs, ys, zs].astype(np.uint8))
        bone_list.append(st["owner"][xs, ys, zs].astype(np.uint8))
        space_list.append(np.full(len(xs), sp_id, dtype=np.uint8))

    coords = np.concatenate(coords_list, axis=0)
    mats = np.concatenate(mat_list, axis=0)
    fpals = np.concatenate(fpal_list, axis=0)
    bones = np.concatenate(bone_list, axis=0)
    spaces_arr = np.concatenate(space_list, axis=0)
    n = len(coords)

    body_shape = spaces[SPACE_BODY_WORLD]["owner"].shape
    arm_shape = spaces[SPACE_ARM_LOCAL_L]["owner"].shape
    meta_hdr = struct.pack(
        "<I3i3i3f3ff",
        n,
        body_shape[0], body_shape[1], body_shape[2],
        arm_shape[0], arm_shape[1], arm_shape[2],
        float(arm_l_origin[0]), float(arm_l_origin[1]), float(arm_l_origin[2]),
        float(arm_r_origin[0]), float(arm_r_origin[1]), float(arm_r_origin[2]),
        float(getattr(ref, "A_POSE_DEG", 30.5)),
    )
    def pad4(b: bytes) -> bytes:
        rem = len(b) % 4
        return b if rem == 0 else b + b"\x00" * (4 - rem)

    payload = (
        meta_hdr
        + pad4(coords.astype("<i2").tobytes())
        + pad4(mats.astype("<u1").tobytes())
        + pad4(fpals.astype("<u1").tobytes())
        + pad4(bones.astype("<u1").tobytes())
        + pad4(spaces_arr.astype("<u1").tobytes())
    )
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_bytes(_wrap_container(b"VXBS", payload, base_rev))
    return {"voxels": n, "bytes": out_path.stat().st_size}


def export_vxpart(meta: dict, geom, out_path: Path, part_rev: str) -> dict:
    slot_map = {"face": 0, "hair": 1, "upper": 2, "lower": 3, "feet": 4, "headwear": 5, "back": 6}
    mode_map = {"paint": 0, "overlay": 1, "replace": 2, "attachment": 3}

    n = len(geom.coords)
    m = len(geom.hide_coords)
    aid_b = meta["asset_id"].encode("utf-8")[:64].ljust(64, b"\x00")
    slot_id = slot_map[meta["slot"]]
    mode_id = mode_map[meta["compose_mode"]]
    priority = int(meta["priority"])

    def pad4(b: bytes) -> bytes:
        rem = len(b) % 4
        return b if rem == 0 else b + b"\x00" * (4 - rem)

    hdr = struct.pack("<64sBBHII", aid_b, slot_id, mode_id, priority, n, m)
    payload = (
        hdr
        + pad4(geom.coords.astype("<i2").tobytes())
        + pad4(geom.mat_id.astype("<u1").tobytes())
        + pad4(geom.bias.astype("<f4").tobytes())
        + pad4(geom.fixed_pal.astype("<u1").tobytes())
        + pad4(geom.bone_id.astype("<u1").tobytes())
        + pad4(geom.space_id.astype("<u1").tobytes())
        + pad4(geom.hide_coords.astype("<i2").tobytes())
        + pad4(geom.hide_bone_id.astype("<u1").tobytes())
        + pad4(geom.hide_space_id.astype("<u1").tobytes())
    )
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_bytes(_wrap_container(b"VXPT", payload, part_rev))
    return {"voxels": n, "hide_voxels": m, "bytes": out_path.stat().st_size}


def export_vxskel_and_vxanim(out_dir: Path, skel_rev: str, anim_rev: str) -> dict:
    """baseline_ref.glb から厳密な16ボーン骨格と正式4クリップを抽出し .vxskel / .vxanim へ書き出す。"""
    from pygltflib import GLTF2
    from validate import _read_accessor

    ref = load_base_ref()
    glb_path = PROJECT_ROOT / "outputs" / "glb" / "baseline_ref.glb"
    gltf = GLTF2().load(str(glb_path))
    blob = gltf.binary_blob()
    skin = gltf.skins[0]
    joints = skin.joints
    ibms = _read_accessor(gltf, blob, skin.inverseBindMatrices).reshape(-1, 4, 4)  # column-major in glTF
    # Map glTF node index -> joint index (0..15)
    node_to_joint = {node_idx: j_idx for j_idx, node_idx in enumerate(joints)}
    parent_node = [-1] * len(gltf.nodes)
    for ni, node in enumerate(gltf.nodes):
        for ch in (node.children or []):
            parent_node[ch] = ni

    piv_map = {b["name"]: b["pivot"] for b in ref.BONES}

    # .vxskel payload: count(u32), vox_per_meter(f32), a_pose_deg(f32), then per-joint:
    # name(32B), parent_joint(i32), base_t(3f), base_r(4f), pivot_vox(3f), ibm_colmajor(16f)
    skel_chunks = [struct.pack("<Iff", len(joints), 70.0, float(getattr(ref, "A_POSE_DEG", 30.5)))]
    for j_idx, node_idx in enumerate(joints):
        node = gltf.nodes[node_idx]
        name_b = node.name.encode("ascii")[:32].ljust(32, b"\x00")
        p_node = parent_node[node_idx]
        p_joint = node_to_joint.get(p_node, -1)
        bt = node.translation or [0.0, 0.0, 0.0]
        br = node.rotation or [0.0, 0.0, 0.0, 1.0]
        pv = piv_map.get(node.name, [48.0, 48.0, 0.0])
        ibm_flat = ibms[j_idx].astype("<f4").reshape(16).tolist()
        skel_chunks.append(struct.pack("<32si3f4f3f16f", name_b, p_joint, *bt, *br, float(pv[0]), float(pv[1]), float(pv[2]), *ibm_flat))

    skel_path = out_dir / "voxel_base3h_ref.vxskel"
    skel_path.write_bytes(_wrap_container(b"VXSK", b"".join(skel_chunks), skel_rev))

    # .vxanim payload: clip_count(u32), then per-clip:
    # name(32B), duration(f32), channel_count(u32), then per-channel:
    # joint_idx(u32), path_type(u32: 0=translation, 1=rotation), key_count(u32), times(f32[K]), values(f32[K*(3 or 4)])
    anim_chunks = [struct.pack("<I", len(gltf.animations))]
    clip_names = []
    for anim in gltf.animations:
        clip_names.append(anim.name)
        ch_blobs = []
        duration = 0.0
        for ch in anim.channels:
            if ch.target.node not in node_to_joint:
                continue
            j_idx = node_to_joint[ch.target.node]
            ptype = 0 if ch.target.path == "translation" else 1
            smp = anim.samplers[ch.sampler]
            times = _read_accessor(gltf, blob, smp.input).astype("<f4").reshape(-1)
            vals = _read_accessor(gltf, blob, smp.output).astype("<f4")
            if len(times) > 0:
                duration = max(duration, float(times[-1]))
            ch_blobs.append(struct.pack("<III", j_idx, ptype, len(times)) + times.tobytes() + vals.tobytes())
        name_b = anim.name.encode("ascii")[:32].ljust(32, b"\x00")
        anim_chunks.append(struct.pack("<32sfI", name_b, duration, len(ch_blobs)) + b"".join(ch_blobs))

    anim_path = out_dir / "voxel_base3h_ref.vxanim"
    anim_path.write_bytes(_wrap_container(b"VXAN", b"".join(anim_chunks), anim_rev))
    return {
        "skel_bytes": skel_path.stat().st_size,
        "anim_bytes": anim_path.stat().st_size,
        "clips": clip_names,
    }


def export_composition_golden_json(out_path: Path) -> dict:
    """Python vs C++ 合成互換性検証用のゴールデン期待値を出力する（全24単体 + 6プリセット + 代表NPC 5体）。"""
    metas = load_all_part_metadata(PARTS_DIR)
    cases = []

    def summarize_comp(label: str, part_ids: list[str]) -> dict:
        comp = compose_character(part_ids, base_mode="skin", parts_dir=PARTS_DIR)
        per_bone_voxels = {}
        per_bone_pal_sum = {}
        total_voxels = 0
        for bname, grid in sorted(comp.body_bone_grids.items()):
            cnt = int(np.count_nonzero(grid > 0))
            if cnt > 0:
                per_bone_voxels[bname] = cnt
                per_bone_pal_sum[bname] = int(grid[grid > 0].sum())
                total_voxels += cnt
        for bname, grid in sorted(comp.arm_l_bone_grids.items()):
            cnt = int(np.count_nonzero(grid > 0))
            if cnt > 0:
                per_bone_voxels[bname] = cnt
                per_bone_pal_sum[bname] = int(grid[grid > 0].sum())
                total_voxels += cnt
        for bname, grid in sorted(comp.arm_r_bone_grids.items()):
            cnt = int(np.count_nonzero(grid > 0))
            if cnt > 0:
                per_bone_voxels[bname] = cnt
                per_bone_pal_sum[bname] = int(grid[grid > 0].sum())
                total_voxels += cnt
        return {
            "label": label,
            "part_ids": part_ids,
            "total_voxels": total_voxels,
            "per_bone_voxels": per_bone_voxels,
            "per_bone_pal_sum": per_bone_pal_sum,
        }

    cases.append(summarize_comp("base_only", []))
    for aid in sorted(metas.keys()):
        cases.append(summarize_comp(f"single_{aid}", [aid]))
    for pfile in sorted((PROJECT_ROOT / "presets").glob("*.json")):
        pr = json.loads(pfile.read_text(encoding="utf-8"))
        pids = [v for v in pr["parts"].values() if v]
        cases.append(summarize_comp(pr["preset_id"], pids))
    npc_json = PROJECT_ROOT / "outputs" / "npcs" / "npcs_100.json"
    if npc_json.exists():
        npcs = json.loads(npc_json.read_text(encoding="utf-8"))["npcs"]
        for n in npcs[:5]:
            pids = [v for v in n["parts"].values() if v]
            cases.append(summarize_comp(n["npc_id"], pids))

    doc = {"schema_version": "1.0.0", "total_cases": len(cases), "cases": cases}
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(doc, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return {"total_cases": len(cases)}


def main() -> None:
    out_dir = PROJECT_ROOT / "outputs" / "bin"
    parts_out = out_dir / "parts"
    revs = compute_all_revisions(PROJECT_ROOT, PARTS_DIR)

    base_info = export_vxbase(out_dir / "voxel_base3h_ref.vxbase", revs["base_revision"])
    sk_an_info = export_vxskel_and_vxanim(out_dir, revs["skeleton_revision"], revs["animation_revision"])

    registry = discover_parts(PARTS_DIR)
    part_infos = {}
    for aid, mpath in sorted(registry.items()):
        meta, geom = load_part_asset(mpath)
        part_infos[aid] = export_vxpart(meta, geom, parts_out / f"{aid}.vxpart", revs["per_part_revisions"][aid])

    # Write runtime catalog index JSON (for C++ AssetRegistry)
    index_doc = {
        "binary_format_version": BINARY_FORMAT_VERSION,
        "revisions": {k: v for k, v in revs.items() if k != "per_part_revisions"},
        "base_bin": "voxel_base3h_ref.vxbase",
        "skeleton_bin": "voxel_base3h_ref.vxskel",
        "animation_bin": "voxel_base3h_ref.vxanim",
        "parts": [
            {
                "asset_id": aid,
                "bin": f"parts/{aid}.vxpart",
                "revision": revs["per_part_revisions"][aid],
                "incompatible_assets": load_all_part_metadata(PARTS_DIR)[aid].get("conflicts", {}).get("incompatible_assets", []),
            }
            for aid in sorted(registry.keys())
        ],
    }
    (out_dir / "runtime_manifest.json").write_text(json.dumps(index_doc, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    gold_info = export_composition_golden_json(PROJECT_ROOT / "tests" / "golden_vectors" / "composition_golden.json")
    print(json.dumps({
        "base": base_info,
        "skel_anim": sk_an_info,
        "parts_exported": len(part_infos),
        "total_part_bin_kb": round(sum(v["bytes"] for v in part_infos.values()) / 1024.0, 1),
        "composition_golden": gold_info,
    }, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
