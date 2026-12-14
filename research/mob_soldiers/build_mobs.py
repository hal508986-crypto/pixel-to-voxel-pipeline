"""Static GLB builder & CLI for the faceless 3-head-tall mob soldiers starter set."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import numpy as np
from pygltflib import (
    Accessor,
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
    Texture,
    TextureInfo,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from research.mob_soldiers.palettes import FACTION_PRESETS, SKIN_PRESETS, build_palette_png, swap_glb_faction
from research.mob_soldiers.parts import (
    ALL_CLASSES,
    CAVALRY_CLASSES,
    INFANTRY_CLASSES,
    INFANTRY_PHASE1,
    TIERS,
    VOX_PER_METER,
    assemble_soldier_meshes,
)


def _split_mesh_uint16(
    pos: np.ndarray,
    nrm: np.ndarray,
    uv: np.ndarray,
    idx: np.ndarray,
    max_verts: int = 65535,
) -> List[Tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]]:
    """Split a mesh into uint16-safe primitives without crossing triangle boundaries."""
    if len(pos) <= max_verts:
        return [(pos, nrm, uv, idx.astype(np.uint16))]

    tris = idx.reshape(-1, 3)
    chunks: List[Tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]] = []
    start = 0
    # Greedy triangle grouping: keep adding triangles while unique vertex count <= max_verts
    while start < len(tris):
        used_map: Dict[int, int] = {}
        chunk_tris: List[Tuple[int, int, int]] = []
        end = start
        while end < len(tris):
            t = tris[end]
            needed = sum(1 for v in t if int(v) not in used_map)
            if len(used_map) + needed > max_verts:
                break
            remapped = []
            for v in t:
                vi = int(v)
                if vi not in used_map:
                    used_map[vi] = len(used_map)
                remapped.append(used_map[vi])
            chunk_tris.append((remapped[0], remapped[1], remapped[2]))
            end += 1

        inv_order = [0] * len(used_map)
        for old_i, new_i in used_map.items():
            inv_order[new_i] = old_i
        sel = np.asarray(inv_order, dtype=np.int64)
        c_idx = np.asarray(chunk_tris, dtype=np.uint16).reshape(-1)
        chunks.append((pos[sel], nrm[sel], uv[sel], c_idx))
        start = end
    return chunks


def export_static_glb(
    out_path: Path,
    model_name: str,
    part_meshes_vox: Dict[str, Tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]],
    origin_xy: Tuple[float, float],
    faction: str,
    vox_per_meter: float = VOX_PER_METER,
    skin: str = "clay",
) -> dict:
    """Export separated voxel part meshes as a static glTF 2.0 GLB (0 animations, uint16)."""
    scale = 1.0 / vox_per_meter
    ox, oy = origin_xy

    def to_gltf_pos(v: np.ndarray) -> np.ndarray:
        out = np.empty_like(v, dtype=np.float32)
        out[:, 0] = (v[:, 0] - ox) * scale
        out[:, 1] = v[:, 2] * scale
        out[:, 2] = -(v[:, 1] - oy) * scale
        return out

    def to_gltf_nrm(n: np.ndarray) -> np.ndarray:
        out = np.empty_like(n, dtype=np.float32)
        out[:, 0] = n[:, 0]
        out[:, 1] = n[:, 2]
        out[:, 2] = -n[:, 1]
        ln = np.linalg.norm(out, axis=1, keepdims=True)
        out /= np.maximum(ln, 1e-8)
        return out

    converted: List[Tuple[str, np.ndarray, np.ndarray, np.ndarray, np.ndarray]] = []
    min_y = float("inf")
    for pname, (pos_v, nrm_v, uv_v, idx_v) in part_meshes_vox.items():
        if len(pos_v) == 0:
            continue
        pos_g = to_gltf_pos(pos_v)
        nrm_g = to_gltf_nrm(nrm_v)
        min_y = min(min_y, float(pos_g[:, 1].min()))
        converted.append((pname, pos_g, nrm_g, uv_v.astype(np.float32), idx_v))

    if not converted:
        raise RuntimeError(f"No geometry generated for {model_name}")

    # Enforce strict Y_min == 0.0 grounding
    y_shift = -min_y if abs(min_y) > 1e-7 else 0.0

    blob = bytearray()
    buffer_views: List[BufferView] = []
    accessors: List[Accessor] = []

    def add_bv(data: bytes, target: Optional[int] = None) -> int:
        pad = (-len(blob)) % 4
        if pad:
            blob.extend(b"\x00" * pad)
        off = len(blob)
        blob.extend(data)
        buffer_views.append(BufferView(buffer=0, byteOffset=off, byteLength=len(data), target=target))
        return len(buffer_views) - 1

    def add_acc(bv_idx: int, comp_type: int, count: int, acc_type: str,
                mn: Optional[list] = None, mx: Optional[list] = None) -> int:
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

    img_bv = add_bv(build_palette_png(faction, skin=skin))

    primitives: List[Primitive] = []
    total_verts = 0
    total_tris = 0
    global_min = np.array([float("inf")] * 3, dtype=np.float32)
    global_max = np.array([float("-inf")] * 3, dtype=np.float32)

    for pname, pos_g, nrm_g, uv_g, idx_v in converted:
        if y_shift != 0.0:
            pos_g = pos_g.copy()
            pos_g[:, 1] += np.float32(y_shift)
        for c_pos, c_nrm, c_uv, c_idx in _split_mesh_uint16(pos_g, nrm_g, uv_g, idx_v):
            global_min = np.minimum(global_min, c_pos.min(axis=0))
            global_max = np.maximum(global_max, c_pos.max(axis=0))
            total_verts += len(c_pos)
            total_tris += len(c_idx) // 3

            pos_bv = add_bv(c_pos.tobytes(), target=34962)
            nrm_bv = add_bv(c_nrm.tobytes(), target=34962)
            uv_bv = add_bv(c_uv.tobytes(), target=34962)
            idx_bv = add_bv(c_idx.tobytes(), target=34963)

            pos_acc = add_acc(pos_bv, 5126, len(c_pos), "VEC3",
                              [float(x) for x in c_pos.min(axis=0)],
                              [float(x) for x in c_pos.max(axis=0)])
            nrm_acc = add_acc(nrm_bv, 5126, len(c_nrm), "VEC3")
            uv_acc = add_acc(uv_bv, 5126, len(c_uv), "VEC2")
            idx_acc = add_acc(idx_bv, 5123, len(c_idx), "SCALAR")

            primitives.append(Primitive(
                attributes={"POSITION": pos_acc, "NORMAL": nrm_acc, "TEXCOORD_0": uv_acc},
                indices=idx_acc,
                material=0,
                extras={"part": pname},
            ))

    pad = (-len(blob)) % 4
    if pad:
        blob.extend(b"\x00" * pad)

    gltf = GLTF2(
        asset=Asset(version="2.0", generator="pixel-to-voxel-pipeline/research/mob_soldiers"),
        scene=0,
        scenes=[Scene(nodes=[0])],
        nodes=[Node(name=model_name, mesh=0)],
        meshes=[Mesh(name=model_name, primitives=primitives)],
        materials=[
            Material(
                name=f"MobPalette_{faction}",
                pbrMetallicRoughness=PbrMetallicRoughness(
                    baseColorTexture=TextureInfo(index=0),
                    metallicFactor=0.0,
                    roughnessFactor=0.88,
                ),
            )
        ],
        textures=[Texture(sampler=0, source=0)],
        samplers=[Sampler(magFilter=9728, minFilter=9728, wrapS=33071, wrapT=33071)],
        images=[GLTFImage(bufferView=img_bv, mimeType="image/png")],
        accessors=accessors,
        bufferViews=buffer_views,
        buffers=[Buffer(byteLength=len(blob))],
    )
    gltf.set_binary_blob(bytes(blob))
    out_path.parent.mkdir(parents=True, exist_ok=True)
    gltf.save_binary(str(out_path))

    return {
        "name": model_name,
        "path": str(out_path),
        "faction": faction,
        "vox_per_meter": vox_per_meter,
        "vertices": total_verts,
        "triangles": total_tris,
        "primitives": len(primitives),
        "parts": [p[0] for p in converted],
        "bbox_min_m": [round(float(x), 4) for x in global_min],
        "bbox_max_m": [round(float(x), 4) for x in global_max],
        "size_m": [round(float(global_max[i] - global_min[i]), 4) for i in range(3)],
        "glb_bytes": out_path.stat().st_size,
    }


def build_mob_glb(
    soldier_class: str,
    out_path: Path,
    faction: str = "empire",
    tier: str = "standard",
    skin: str = "clay",
) -> dict:
    """Build a single static GLB for the specified soldier class, tier, and faction."""
    effective_tier = "standard" if soldier_class in CAVALRY_CLASSES else tier
    part_meshes, origin_xy = assemble_soldier_meshes(soldier_class, tier=effective_tier)
    model_name = f"mob_{soldier_class}_{effective_tier}_{faction}"
    info = export_static_glb(out_path, model_name, part_meshes, origin_xy, faction=faction, skin=skin)
    info["class"] = soldier_class
    info["tier"] = effective_tier
    info["skin"] = skin
    return info


def build_starter_set(out_dir: Path, skin: str = "clay") -> dict:
    """Build the complete starter showcase set under out_dir."""
    out_dir.mkdir(parents=True, exist_ok=True)
    results: List[dict] = []

    # 1. All 11 classes (empire, standard)
    std_dir = out_dir / "all_classes_empire"
    for cls in ALL_CLASSES:
        p = std_dir / f"{cls}_standard_empire.glb"
        results.append(build_mob_glb(cls, p, faction="empire", tier="standard", skin=skin))

    # 2. Light tier comparison (Phase 1 6 infantry classes)
    light_dir = out_dir / "light_tier_empire"
    for cls in INFANTRY_PHASE1:
        p = light_dir / f"{cls}_light_empire.glb"
        results.append(build_mob_glb(cls, p, faction="empire", tier="light", skin=skin))

    # 3. Faction color swap showcase (swordsman, flagbearer, lancer_cavalry x 4 factions)
    fac_dir = out_dir / "faction_variants"
    for cls in ("swordsman", "flagbearer", "lancer_cavalry"):
        base_glb = std_dir / f"{cls}_standard_empire.glb"
        for fac in FACTION_PRESETS:
            dst = fac_dir / f"{cls}_{fac}.glb"
            if fac == "empire":
                results.append(build_mob_glb(cls, dst, faction="empire", tier="standard", skin=skin))
            else:
                swap_glb_faction(base_glb, dst, fac, skin=skin)
                results.append({
                    "name": f"mob_{cls}_standard_{fac}",
                    "class": cls,
                    "tier": "standard",
                    "faction": fac,
                    "path": str(dst),
                    "swapped_from": str(base_glb),
                    "glb_bytes": dst.stat().st_size,
                })

    summary = {"count": len(results), "assets": results}
    (out_dir / "manifest.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    return summary


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(description="Build faceless 3h mob soldiers static GLBs")
    ap.add_argument("--out-dir", type=Path, default=REPO_ROOT / "outputs" / "mob_soldiers_starter")
    ap.add_argument("--class", dest="soldier_class", default="all",
                    help="Class name, 'all', 'phase1', or 'infantry'")
    ap.add_argument("--tier", choices=(*TIERS, "both"), default="standard")
    ap.add_argument("--faction", choices=(*FACTION_PRESETS.keys(), "all"), default="empire")
    ap.add_argument("--skin", choices=tuple(SKIN_PRESETS.keys()), default="clay",
                    help="C0 base skin preset ('clay' default for crisp silhouette contrast, 'peach' for warm skin)")
    ap.add_argument("--starter-set", action="store_true",
                    help="Build the full 11-class + light-tier + 4-faction showcase set")
    ap.add_argument("--swap-glb", type=Path, default=None,
                    help="Existing GLB path for 1-command faction palette replacement")
    ap.add_argument("--out", type=Path, default=None,
                    help="Destination path when using --swap-glb")
    args = ap.parse_args(argv)

    if args.swap_glb is not None:
        if args.faction == "all":
            raise SystemExit("--swap-glb requires a single --faction")
        dst = args.out or args.swap_glb.with_name(f"{args.swap_glb.stem}_{args.faction}.glb")
        swap_glb_faction(args.swap_glb, dst, args.faction, skin=args.skin)
        print(json.dumps({"swapped": str(dst), "faction": args.faction, "skin": args.skin}, indent=2))
        return 0

    if args.starter_set:
        summary = build_starter_set(args.out_dir, skin=args.skin)
        print(json.dumps({"built": summary["count"], "out_dir": str(args.out_dir), "skin": args.skin}, indent=2))
        return 0

    if args.soldier_class == "all":
        classes = list(ALL_CLASSES)
    elif args.soldier_class == "phase1":
        classes = list(INFANTRY_PHASE1)
    elif args.soldier_class == "infantry":
        classes = list(INFANTRY_CLASSES)
    else:
        classes = [args.soldier_class]

    tiers = list(TIERS) if args.tier == "both" else [args.tier]
    factions = list(FACTION_PRESETS.keys()) if args.faction == "all" else [args.faction]

    built = []
    for cls in classes:
        cls_tiers = ["standard"] if cls in CAVALRY_CLASSES else tiers
        for t in cls_tiers:
            for fac in factions:
                out_p = args.out_dir / f"{cls}_{t}_{fac}.glb"
                built.append(build_mob_glb(cls, out_p, faction=fac, tier=t, skin=args.skin))
    print(json.dumps({"built": len(built), "assets": built}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
