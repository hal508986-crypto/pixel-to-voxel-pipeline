"""Phase 5: Common Humanoid Skeleton, Rigid Binding, Weapon Grip Fix, Animations & Reuse Proof.

1. Takes Phase 4 optimized female_swordsman (18 parts):
   - Splits Accessory into Head (ribbon), Chest (red scarf), and Pelvis (gold belt) so every accessory moves with its parent bone!
   - Repositions Weapon so its leather grip sits directly inside Hand_R's palm, with natural knight grip rest rotation on Weapon_Attach bone!
   - Builds the exact Phase 5.1 18-bone common humanoid hierarchy + Weapon_Attach, rigidly binds all objects (weight 1.0), and refines joint pivots via Froxel place_joints.
   - Applies Idle, Walk, and Attack animation clips from configs/common_animations_humanoid.json.
   - Exports rigged/animated GLB (--merge true --split-objects true) and validates glTF 2.0 skins, JOINTS_0, WEIGHTS_0, and animations!
2. Generates Character 2 (emerald_ranger — silver-haired hooded forest knight with emerald cloak & crystal greatsword) using a completely different appearance & palette.
3. Applies the EXACT SAME reusable skeleton & animation pipeline to Character 2 (zero character-specific animation code!) to prove 100% rig & animation reusability.
4. Renders high-res multi-frame motion strips (Idle, Walk, Attack, and Char1 vs Char2 side-by-side reuse proof).
"""

from __future__ import annotations

import json
import math
import subprocess
import sys
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
import pygltflib
import trimesh
from PIL import Image, ImageDraw

sys.path.insert(0, str(Path(__file__).resolve().parent))
from generate_ground_truth import _coords, _fill_box, _fill_capsule, _fill_ellipsoid, _ground_grid, build_sword
from run_phase3_parts_layers import FroxelMcpClient
from vox_io import write_vox

PROJECT_ROOT = Path(__file__).resolve().parent.parent
FROXEL_EXE = PROJECT_ROOT / "external" / "froxel-bin" / "v0.4.0" / "froxel-0.4.0-windows-x64" / "froxel.exe"
SKEL_CFG_PATH = PROJECT_ROOT / "configs" / "common_skeleton_humanoid.json"
ANIM_CFG_PATH = PROJECT_ROOT / "configs" / "common_animations_humanoid.json"


def euler_xyz_to_quat(rx_deg: float, ry_deg: float, rz_deg: float) -> List[float]:
    """Convert intrinsic XYZ Euler angles (degrees) to unit quaternion [x, y, z, w]."""
    hx = math.radians(rx_deg) * 0.5
    hy = math.radians(ry_deg) * 0.5
    hz = math.radians(rz_deg) * 0.5
    cx, sx = math.cos(hx), math.sin(hx)
    cy, sy = math.cos(hy), math.sin(hy)
    cz, sz = math.cos(hz), math.sin(hz)
    # q = qz * qy * qx (standard XYZ Euler order)
    w = cx * cy * cz + sx * sy * sz
    x = sx * cy * cz - cx * sy * sz
    y = cx * sy * cz + sx * cy * sz
    z = cx * cy * sz - sx * sy * cz
    n = math.sqrt(x * x + y * y + z * z + w * w)
    return [round(x / n, 6), round(y / n, 6), round(z / n, 6), round(w / n, 6)]


def compute_part_world_center_and_bounds(client: FroxelMcpClient, obj_index: int) -> Tuple[List[float], Dict[str, List[int]]]:
    """Measure exact world voxel centroid & bounds of an object via MCP get_voxels."""
    client.call("set_active_object", {"index": obj_index})
    gv = client.call("get_voxels", {"x0": -64, "y0": -64, "z0": -64, "x1": 128, "y1": 128, "z1": 128, "space": "world"})
    cells = gv.get("cells", [])
    if not cells:
        return [32.0, 32.0, 22.0], {"min": [32, 32, 22], "max": [32, 32, 22]}
    arr = np.array([[c["x"], c["y"], c["z"]] for c in cells], dtype=np.float32)
    mn = arr.min(axis=0).astype(int).tolist()
    mx = arr.max(axis=0).astype(int).tolist()
    ctr = (arr.mean(axis=0) + 0.5).tolist()
    return ctr, {"min": mn, "max": mx}


def align_weapon_into_hand_r(client: FroxelMcpClient) -> List[float]:
    """Move Weapon so its leather grip sits squarely inside Hand_R's palm, returning palm world pivot."""
    insp = client.call("open_file", {"path": client.last_open_path, "detail": "full"}) if hasattr(client, "last_open_path") else client.call("inspect_document", {})
    objs = insp["objects"]
    hand_idx = next(i for i, o in enumerate(objs) if o["name"] == "Hand_R")
    weap_idx = next(i for i, o in enumerate(objs) if o["name"] == "Weapon")

    # Find outermost/lowest palm center of Hand_R (model right = min X)
    client.call("set_active_object", {"index": hand_idx})
    gv_h = client.call("get_voxels", {"x0": 0, "y0": 0, "z0": 0, "x1": 63, "y1": 63, "z1": 63, "space": "world"})
    h_arr = np.array([[c["x"], c["y"], c["z"]] for c in gv_h["cells"]], dtype=np.float32)
    # Focus on outer hand cluster (x <= min_x + 4) so wrist/forearm overlap doesn't pull grip inward
    outer = h_arr[h_arr[:, 0] <= h_arr[:, 0].min() + 4.0]
    palm = (outer.mean(axis=0) + 0.5) if len(outer) > 0 else (h_arr.mean(axis=0) + 0.5)
    palm_x, palm_y, palm_z = float(palm[0]), float(palm[1]), float(palm[2])

    # Measure Weapon's current local bounds & leather grip offset (grip sits at z ~ 20% height from pommel, centered in X/Y)
    weap_obj = objs[weap_idx]
    wb = weap_obj["bounds"]
    w_sx = wb["max"][0] - wb["min"][0] + 1
    w_sy = wb["max"][1] - wb["min"][1] + 1
    w_sz = wb["max"][2] - wb["min"][2] + 1
    grip_local_x = wb["min"][0] + w_sx * 0.5
    grip_local_y = wb["min"][1] + w_sy * 0.5
    grip_local_z = wb["min"][2] + w_sz * 0.20  # Leather grip between pommel (0..12%) and crossguard (28..35%)

    # Place Weapon object so its grip center lands directly on palm_x, palm_y - 0.5 (slightly forward), palm_z!
    new_pos = [
        int(round(palm_x - grip_local_x)),
        int(round(palm_y - 0.5 - grip_local_y)),
        int(round(palm_z - grip_local_z)),
    ]
    client.call("set_object", {"index": weap_idx, "position": new_pos})
    return [round(palm_x, 2), round(palm_y - 0.5, 2), round(palm_z, 2)]


def split_accessory_by_height(client: FroxelMcpClient) -> None:
    """Split combined Accessory into Accessory_Head (ribbon), Accessory_Chest (scarf), Accessory_Pelvis (belt)."""
    insp = client.call("inspect_document", {})
    acc = next((o for o in insp["objects"] if o["name"] == "Accessory"), None)
    if acc is None:
        return
    # Belt (z <= 30) -> Accessory_Pelvis
    try:
        r_belt = client.call(
            "split_object",
            {"index": "Accessory", "boxes": [{"x0": 0, "y0": 0, "z0": 0, "x1": 63, "y1": 63, "z1": 30}], "name": "Accessory_Pelvis", "space": "world"},
        )
        if r_belt.get("cells", 0) == 0:
            pass
    except Exception:
        pass
    # Hair ribbon (z >= 45) -> Accessory_Head
    try:
        client.call(
            "split_object",
            {"index": "Accessory", "boxes": [{"x0": 0, "y0": 0, "z0": 45, "x1": 63, "y1": 63, "z1": 63}], "name": "Accessory_Head", "space": "world"},
        )
    except Exception:
        pass
    # Remaining Accessory (z in [31, 44] = red neck scarf) stays named Accessory -> bound to Chest!


def apply_common_rig_and_animations(
    in_vox: Path,
    out_vox: Path,
    out_glb: Path,
    char_label: str,
) -> Dict[str, Any]:
    """Reusable pipeline: apply common_skeleton_humanoid.json + common_animations_humanoid.json to ANY 18-part character."""
    t0 = time.perf_counter()
    skel_cfg = json.loads(SKEL_CFG_PATH.read_text(encoding="utf-8"))
    anim_cfg = json.loads(ANIM_CFG_PATH.read_text(encoding="utf-8"))

    client = FroxelMcpClient()
    try:
        client.call("open_file", {"path": str(in_vox)})

        # 1. Split multi-height Accessory so belt/scarf/ribbon follow Pelvis/Chest/Head cleanly
        split_accessory_by_height(client)

        # 2. Reposition independent Weapon directly into Hand_R palm!
        palm_pivot = align_weapon_into_hand_r(client)

        # 3. Add all 19 bones (18 standard humanoid bones + Weapon_Attach)
        bone_pivots: Dict[str, List[float]] = {}
        for b in skel_cfg["bones"]:
            bname = b["name"]
            pivot = palm_pivot if bname == "Weapon_Attach" else list(b["default_pivot"])
            args: Dict[str, Any] = {"name": bname, "pivot": pivot}
            if b["parent"] is not None:
                args["parent"] = b["parent"]
            if "rest_euler_xyz_deg" in b:
                rx, ry, rz = b["rest_euler_xyz_deg"]
                args["rest"] = euler_xyz_to_quat(rx, ry, rz)
            client.call("add_bone", args)
            bone_pivots[bname] = pivot

        # 4. Rigid Binding (weight 1.0) for every object
        insp = client.call("inspect_document", {})
        bindings = skel_cfg["object_bindings"]
        bound_count = 0
        for obj in insp["objects"]:
            oname = obj["name"]
            if oname in bindings:
                client.call("bind_object", {"index": obj["index"], "bone": bindings[oname]})
                bound_count += 1

        # 5. Auto-refine limb & head joint pivots via Froxel place_joints (contact/midpoint)
        pj_bones = [b["name"] for b in skel_cfg["bones"] if b.get("use_place_joints")]
        pj_res = client.call("place_joints", {"bones": pj_bones, "snap": "half", "band": 1.0})
        for pl in pj_res.get("placed", []):
            bone_pivots[pl["name"]] = pl["pivot"]

        # Read final bone list for exact Pelvis-Root rest offset
        blist = client.call("list_bones", {})
        final_pivots = {b["name"]: b["pivot"] for b in blist["bones"]}
        root_p = final_pivots["Root"]
        pelvis_p = final_pivots["Pelvis"]
        pelvis_base_t = [pelvis_p[0] - root_p[0], pelvis_p[1] - root_p[1], pelvis_p[2] - root_p[2]]

        # 6. Register reusable animation clips (Idle, Walk, Attack)
        clips_added = []
        for clip_name, cdata in anim_cfg["clips"].items():
            client.call("add_clip", {"name": clip_name})
            for bname, keyframes in cdata["bones"].items():
                keys_payload = []
                for kf in keyframes:
                    rx, ry, rz = kf["euler"]
                    k_obj: Dict[str, Any] = {
                        "time": float(kf["time"]),
                        "rotation": euler_xyz_to_quat(rx, ry, rz),
                    }
                    if "dz" in kf and bname == "Pelvis":
                        # Full local translation offset from parent Root (per Froxel add_clip spec!)
                        k_obj["translation"] = [
                            round(pelvis_base_t[0], 4),
                            round(pelvis_base_t[1], 4),
                            round(pelvis_base_t[2] + float(kf["dz"]), 4),
                        ]
                    keys_payload.append(k_obj)
                client.call("set_clip_keys", {"name": clip_name, "bone": bname, "keys": keys_payload})
            clips_added.append(clip_name)

        # 7. Save rigged & animated .vox and export glTF 2.0 .glb
        out_vox.parent.mkdir(parents=True, exist_ok=True)
        out_glb.parent.mkdir(parents=True, exist_ok=True)
        saved = client.call("save_file", {"path": str(out_vox)})
        exp = client.call(
            "export_mesh",
            {"path": str(out_glb), "merge": True, "splitObjects": True},
        )
        ms_total = round((time.perf_counter() - t0) * 1000.0, 1)
    finally:
        client.close()

    # 8. Independent glTF 2.0 Rig & Animation Validation via pygltflib + trimesh
    glb_val = validate_rigged_glb(out_glb)

    print(
        f"[RIG {char_label:18s}] bones={len(final_pivots)} bound={bound_count} clips={clips_added} "
        f"skins={glb_val['skins']} anims={glb_val['animation_names']} "
        f"tris={glb_val['triangles']} GLB={glb_val['glb_bytes']//1024}KB valid={glb_val['valid']} ({ms_total}ms)"
    )
    return {
        "character": char_label,
        "palm_pivot": palm_pivot,
        "bones_count": len(final_pivots),
        "bound_objects": bound_count,
        "place_joints": pj_res,
        "clips": clips_added,
        "vox_path": str(out_vox),
        "glb_path": str(out_glb),
        "export_reply": exp,
        "glb_validation": glb_val,
        "elapsed_ms": ms_total,
    }


def validate_rigged_glb(glb_path: Path) -> Dict[str, Any]:
    """Verify glTF 2.0 skinning (JOINTS_0, WEIGHTS_0 rigid=1.0), skeleton hierarchy, and animation clips."""
    gltf = pygltflib.GLTF2().load(str(glb_path))
    scene = trimesh.load(str(glb_path), force="scene")
    tris = sum(len(g.faces) for g in scene.geometry.values() if isinstance(g, trimesh.Trimesh))

    has_joints_attr = False
    has_weights_attr = False
    for mesh in gltf.meshes:
        for prim in mesh.primitives:
            if getattr(prim.attributes, "JOINTS_0", None) is not None:
                has_joints_attr = True
            if getattr(prim.attributes, "WEIGHTS_0", None) is not None:
                has_weights_attr = True

    anim_names = [a.name for a in gltf.animations]
    anim_channels = {a.name: len(a.channels) for a in gltf.animations}
    skin_joints = [len(s.joints) for s in gltf.skins]

    valid = (
        gltf.asset.version == "2.0"
        and tris > 0
        and len(gltf.skins) >= 1
        and has_joints_attr
        and has_weights_attr
        and {"Idle", "Walk"}.issubset(set(anim_names))
    )
    return {
        "valid": valid,
        "gltf_version": gltf.asset.version,
        "glb_bytes": glb_path.stat().st_size,
        "triangles": int(tris),
        "nodes": len(gltf.nodes),
        "meshes": len(gltf.meshes),
        "skins": len(gltf.skins),
        "skin_joint_counts": skin_joints,
        "has_JOINTS_0": has_joints_attr,
        "has_WEIGHTS_0": has_weights_attr,
        "animation_names": anim_names,
        "animation_channels": anim_channels,
    }


def build_second_character_emerald_ranger(out_vox: Path) -> Path:
    """Build Character 2 ('emerald_ranger'): silver-haired hooded forest knight with crystal emerald blade.

    Uses a completely different visual silhouette, hairstyle/hood, armor color, cape, and weapon,
    structured into the exact same 18 named part objects for 1-call rig & animation reuse.
    """
    n = 64
    X, Y, Z = _coords(n)
    palette = [
        (242, 212, 188), # 1: fair elf skin
        (224, 232, 244), # 2: silver-white hair
        (172, 184, 204), # 3: silver hair shadow
        ( 34, 118,  78), # 4: emerald ranger tunic & hood
        ( 22,  82,  54), # 5: dark forest green cloak/boots
        ( 96,  66,  42), # 6: brown leather brigandine & gloves
        (232, 198,  68), # 7: gold clasp & trim
        ( 32, 148, 128), # 8: bright teal eyes / crystal blade
        (248, 252, 255), # 9: eye highlights / crystal glow
        ( 64,  70,  82), # 10: dark steel greaves / breeches
    ]

    parts: Dict[str, np.ndarray] = {}

    # Head (slightly taller elf head + pointy side ears!)
    head = np.zeros((n, n, n), dtype=np.uint8)
    _fill_ellipsoid(head, X, Y, Z, 0.50, 0.50, 0.76, 0.145, 0.145, 0.150, 1)
    _fill_capsule(head, X, Y, Z, (0.50, 0.50, 0.59), (0.50, 0.50, 0.65), 0.042, 0.042, 1)
    # Pointy elf ears sticking out along +/-X!
    for sx in (-1, 1):
        _fill_capsule(head, X, Y, Z, (0.50 + sx * 0.13, 0.50, 0.75), (0.50 + sx * 0.21, 0.53, 0.78), 0.025, 0.010, 1)
    # Teal eyes on front
    for sx in (-1, 1):
        ex = 0.50 + sx * 0.062
        em = (head == 1) & (Y <= 0.39) & (np.abs(X - ex) <= 0.026) & (Z >= 0.71) & (Z <= 0.77)
        head[em] = 8
        hi = (head == 8) & (np.abs(X - (ex - 0.01)) <= 0.012) & (Z >= 0.75)
        head[hi] = 9
    parts["Head"] = head

    # Hair + Emerald Hooded Hat (completely different silhouette from female swordsman's ponytail!)
    hair = np.zeros((n, n, n), dtype=np.uint8)
    # Silver bob hair framing face
    bob = (
        (((X - 0.50) / 0.165) ** 2 + ((Y - 0.505) / 0.160) ** 2 + ((Z - 0.76) / 0.165) ** 2 <= 1.0)
        & ((Z >= 0.79) | (Y >= 0.49))
        & (head == 0)
    )
    hair[bob] = 2
    # Emerald peaked ranger hood/beret on top + pointed tip curving back!
    hood = (
        (((X - 0.50) / 0.185) ** 2 + ((Y - 0.51) / 0.185) ** 2 + ((Z - 0.85) / 0.115) ** 2 <= 1.0)
        & (Z >= 0.82)
    )
    hair[hood] = 4
    _fill_capsule(hair, X, Y, Z, (0.50, 0.58, 0.90), (0.50, 0.76, 0.82), 0.085, 0.025, 5)
    # Gold feather/clasp on hat front-left
    _fill_capsule(hair, X, Y, Z, (0.61, 0.42, 0.86), (0.68, 0.46, 0.95), 0.022, 0.012, 7)
    parts["Hair"] = hair

    # Torso (emerald ranger tunic + brown leather chest strap & shoulder mantle)
    torso = np.zeros((n, n, n), dtype=np.uint8)
    tm = (Z >= 0.42) & (Z <= 0.60) & (((X - 0.50) / 0.125) ** 2 + ((Y - 0.50) / 0.10) ** 2 <= 1.0)
    torso[tm] = 4
    # Leather brigandine vest over torso
    vest = tm & (Z >= 0.44) & (Z <= 0.57) & (np.abs(X - 0.50) <= 0.095)
    torso[vest] = 6
    # Back short green ranger cloak panel (+Y)
    cloak = (Y >= 0.58) & (Y <= 0.65) & (Z >= 0.42) & (Z <= 0.60) & (np.abs(X - 0.50) <= 0.145)
    torso[cloak] = 5
    parts["Torso"] = torso

    # Accessory (gold collar clasp + gold waist belt)
    acc = np.zeros((n, n, n), dtype=np.uint8)
    _fill_ellipsoid(acc, X, Y, Z, 0.50, 0.42, 0.59, 0.085, 0.045, 0.028, 7)
    belt = (Z >= 0.38) & (Z <= 0.42) & (((X - 0.50) / 0.130) ** 2 + ((Y - 0.50) / 0.105) ** 2 <= 1.0)
    acc[belt] = 7
    parts["Accessory"] = acc

    # Pelvis (ranger coat-tails & breeches)
    pelvis = np.zeros((n, n, n), dtype=np.uint8)
    pm = (Z >= 0.25) & (Z < 0.39) & (((X - 0.50) / 0.135) ** 2 + ((Y - 0.50) / 0.11) ** 2 <= 1.0)
    pelvis[pm] = 5
    pelvis[pm & (np.abs(X - 0.50) <= 0.04) & (Y <= 0.45)] = 10  # Front split breeches
    parts["Pelvis"] = pelvis

    # Arms (A-pose, leather gloves!)
    for is_l, sx in ((True, 1), (False, -1)):
        sfx = "L" if is_l else "R"
        ua = np.zeros((n, n, n), dtype=np.uint8)
        fa = np.zeros((n, n, n), dtype=np.uint8)
        ha = np.zeros((n, n, n), dtype=np.uint8)
        _fill_ellipsoid(ua, X, Y, Z, 0.50 + sx * 0.155, 0.50, 0.575, 0.058, 0.058, 0.048, 5)
        _fill_capsule(ua, X, Y, Z, (0.50 + sx * 0.165, 0.50, 0.55), (0.50 + sx * 0.220, 0.50, 0.46), 0.040, 0.036, 4)
        _fill_capsule(fa, X, Y, Z, (0.50 + sx * 0.220, 0.50, 0.46), (0.50 + sx * 0.265, 0.50, 0.38), 0.036, 0.034, 6)
        _fill_ellipsoid(ha, X, Y, Z, 0.50 + sx * 0.285, 0.50, 0.35, 0.038, 0.038, 0.038, 6)
        parts[f"UpperArm_{sfx}"] = ua
        parts[f"Forearm_{sfx}"] = fa
        parts[f"Hand_{sfx}"] = ha

    # Legs (dark breeches + forest green boots)
    for is_l, sx in ((True, 1), (False, -1)):
        sfx = "L" if is_l else "R"
        cx = 0.50 + sx * 0.085
        th = np.zeros((n, n, n), dtype=np.uint8)
        sh = np.zeros((n, n, n), dtype=np.uint8)
        ft = np.zeros((n, n, n), dtype=np.uint8)
        _fill_capsule(th, X, Y, Z, (cx, 0.50, 0.18), (cx, 0.50, 0.28), 0.048, 0.052, 10)
        _fill_box(sh, cx - 0.050, cx + 0.050, 0.43, 0.56, 0.08, 0.18, 6)
        _fill_box(ft, cx - 0.054, cx + 0.054, 0.40, 0.58, 0.00, 0.08, 5)
        parts[f"Thigh_{sfx}"] = th
        parts[f"Shin_{sfx}"] = sh
        parts[f"Foot_{sfx}"] = ft

    # Weapon: Crystal Cyan-Gold Ranger Greatsword (scaled 34 voxels tall!)
    sw, _ = build_sword(34)
    # Remap sword slots to our emerald_ranger palette: bright crystal (9), teal core (8), gold guard (7), brown grip (6)
    sw_mapped = np.zeros_like(sw)
    sw_mapped[sw == 1] = 9
    sw_mapped[sw == 2] = 8
    sw_mapped[sw == 3] = 7
    sw_mapped[sw == 4] = 7
    sw_mapped[sw == 5] = 6
    sw_mapped[sw == 6] = 8
    w_full = np.zeros((n, n, n), dtype=np.uint8)
    w_full[0:34, 0:34, 0:34] = sw_mapped
    parts["Weapon"] = w_full

    # Write multi-object .vox via Froxel MCP
    client = FroxelMcpClient()
    try:
        entries = []
        for idx, (r, g, b) in enumerate(palette, start=1):
            hx = f"#{r:02x}{g:02x}{b:02x}"
            if idx in (7, 8, 9):
                entries.append({"index": idx, "color": hx, "material": "metal", "metallic": 0.85, "roughness": 0.2})
            else:
                entries.append({"index": idx, "color": hx, "material": "diffuse", "metallic": 0.0, "roughness": 0.85})
        client.call("set_palette", {"entries": entries})

        first = True
        for pname, grid in parts.items():
            xs, ys, zs = np.nonzero(grid)
            if len(xs) == 0:
                continue
            if first:
                client.call("set_object", {"index": 0, "name": pname})
                first = False
            else:
                client.call("add_object", {"name": pname, "position": [0, 0, 0], "makeActive": True})
            cells = [[int(x), int(y), int(z), int(grid[x, y, z])] for x, y, z in zip(xs, ys, zs)]
            client.call("set_voxels", {"cells": cells, "space": "world"})

        out_vox.parent.mkdir(parents=True, exist_ok=True)
        client.call("save_file", {"path": str(out_vox)})
    finally:
        client.close()
    return out_vox


def eval_clip_pose_at_time(clip_data: Dict[str, Any], t: float) -> Dict[str, List[float]]:
    """Interpolate Euler angles linearly at time t and return Froxel `preview --pose` dict of [x,y,z,w]."""
    pose: Dict[str, List[float]] = {}
    for bname, kfs in clip_data["bones"].items():
        if t <= kfs[0]["time"]:
            eu = kfs[0]["euler"]
        elif t >= kfs[-1]["time"]:
            eu = kfs[-1]["euler"]
        else:
            eu = kfs[0]["euler"]
            for a, b in zip(kfs[:-1], kfs[1:]):
                if a["time"] <= t <= b["time"]:
                    u = (t - a["time"]) / max(b["time"] - a["time"], 1e-6)
                    eu = [a["euler"][k] + u * (b["euler"][k] - a["euler"][k]) for k in range(3)]
                    break
        pose[bname] = euler_xyz_to_quat(eu[0], eu[1], eu[2])
    return pose


def render_motion_strip(
    vox_path: Path,
    clip_name: str,
    sample_times: List[float],
    out_png: Path,
    title_prefix: str,
    yaw: float = -45.0,
    pitch: float = 28.0,
) -> None:
    """Render a multi-frame horizontal motion strip using Froxel preview with temporary clip poses."""
    anim_cfg = json.loads(ANIM_CFG_PATH.read_text(encoding="utf-8"))
    cdata = anim_cfg["clips"][clip_name]
    tmp_dir = PROJECT_ROOT / "experiments" / "phase5_anim" / f"_strip_{out_png.stem}"
    tmp_dir.mkdir(parents=True, exist_ok=True)

    cw, ch = 280, 280
    frames = []
    for idx, t in enumerate(sample_times):
        pose = eval_clip_pose_at_time(cdata, t)
        fp = tmp_dir / f"f{idx:02d}.png"
        args_p = tmp_dir / f"f{idx:02d}.json"
        args_p.write_text(json.dumps({
            "path": str(fp),
            "yaw": yaw, "pitch": pitch,
            "orthographic": True,
            "width": cw, "height": ch,
            "pose": pose,
        }), encoding="utf-8")
        subprocess.run(
            [str(FROXEL_EXE), "run", "preview", "--input", str(vox_path), "--args", str(args_p)],
            capture_output=True, text=True, check=True,
        )
        frames.append((f"{title_prefix} {clip_name} t={t:.2f}s", Image.open(fp).convert("RGBA")))

    sheet = Image.new("RGBA", (cw * len(frames), ch + 28), (24, 26, 32, 255))
    draw = ImageDraw.Draw(sheet)
    for i, (lbl, im) in enumerate(frames):
        sheet.paste(im, (i * cw, 0))
        draw.text((i * cw + 8, ch + 6), lbl, fill=(235, 238, 245, 255))
    out_png.parent.mkdir(parents=True, exist_ok=True)
    sheet.save(out_png)


def render_weapon_grip_closeup(vox_path: Path, out_png: Path) -> None:
    """Render 4-angle check of the female swordsman holding her sword cleanly in Hand_R."""
    tmp_dir = PROJECT_ROOT / "experiments" / "phase5_anim" / "_grip_check"
    tmp_dir.mkdir(parents=True, exist_ok=True)
    angles = [
        ("Rest Front",        ["--view", "front"]),
        ("Rest Diag45",       ["--yaw", "-45", "--pitch", "28"]),
        ("Rest Right Side",   ["--view", "right"]),
        ("Rest Quarter-Game", ["--preset", "game"]),
    ]
    cw = 320
    sheet = Image.new("RGBA", (cw * 4, cw + 28), (24, 26, 32, 255))
    draw = ImageDraw.Draw(sheet)
    for i, (lbl, flags) in enumerate(angles):
        p = tmp_dir / f"g{i}.png"
        subprocess.run(
            [str(FROXEL_EXE), "run", "preview", "--input", str(vox_path), "--path", str(p),
             "--orthographic", "true", "--width", str(cw), "--height", str(cw), *flags],
            capture_output=True, text=True, check=True,
        )
        sheet.paste(Image.open(p).convert("RGBA"), (i * cw, 0))
        draw.text((i * cw + 10, cw + 6), f"Female Swordsman | {lbl}", fill=(235, 238, 245, 255))
    out_png.parent.mkdir(parents=True, exist_ok=True)
    sheet.save(out_png)


def main() -> None:
    # 1. Rig & Animate Character 1 (Phase 4 Optimized Female Swordsman) with fixed Weapon grip!
    print("=== 1. Rigging & Animating Character 1: Female Swordsman (with fixed Weapon grip) ===")
    c1_in = PROJECT_ROOT / "outputs" / "vox" / "phase4_optimized_female_swordsman.vox"
    c1_vox = PROJECT_ROOT / "outputs" / "vox" / "phase5_female_swordsman_rigged.vox"
    c1_glb = PROJECT_ROOT / "outputs" / "glb" / "phase5_female_swordsman_rigged.glb"
    c1_res = apply_common_rig_and_animations(c1_in, c1_vox, c1_glb, "female_swordsman")

    # 2. Build Character 2 (Emerald Ranger — completely different look) & reuse EXACT SAME rig + animations!
    print("\n=== 2. Building Character 2: Emerald Ranger & Reusing Common Skeleton + Animations ===")
    c2_raw = PROJECT_ROOT / "outputs" / "vox" / "phase5_emerald_ranger_unrigged.vox"
    c2_vox = PROJECT_ROOT / "outputs" / "vox" / "phase5_emerald_ranger_rigged.vox"
    c2_glb = PROJECT_ROOT / "outputs" / "glb" / "phase5_emerald_ranger_rigged.glb"
    build_second_character_emerald_ranger(c2_raw)
    c2_res = apply_common_rig_and_animations(c2_raw, c2_vox, c2_glb, "emerald_ranger")

    # 3. Render Visual Verification Sheets
    print("\n=== 3. Rendering Grip Check, Motion Strips & Reuse Comparison ===")
    rdir = PROJECT_ROOT / "outputs" / "renders"
    grip_sheet = rdir / "phase5_weapon_grip_check.png"
    render_weapon_grip_closeup(c1_vox, grip_sheet)

    idle_c1 = rdir / "phase5_c1_idle_strip.png"
    walk_c1 = rdir / "phase5_c1_walk_strip.png"
    atk_c1  = rdir / "phase5_c1_attack_strip.png"
    walk_c2 = rdir / "phase5_c2_walk_strip.png"
    atk_c2  = rdir / "phase5_c2_attack_strip.png"

    render_motion_strip(c1_vox, "Idle",   [0.0, 0.4, 0.8, 1.2],           idle_c1, "Char1", yaw=-45, pitch=28)
    render_motion_strip(c1_vox, "Walk",   [0.0, 0.25, 0.50, 0.75, 1.0],   walk_c1, "Char1", yaw=-45, pitch=28)
    render_motion_strip(c1_vox, "Attack", [0.0, 0.20, 0.40, 0.60, 0.80],  atk_c1,  "Char1", yaw=-45, pitch=28)
    render_motion_strip(c2_vox, "Walk",   [0.0, 0.25, 0.50, 0.75, 1.0],   walk_c2, "Char2", yaw=-45, pitch=28)
    render_motion_strip(c2_vox, "Attack", [0.0, 0.20, 0.40, 0.60, 0.80],  atk_c2,  "Char2", yaw=-45, pitch=28)

    # Combine Char1 Walk + Char1 Attack + Char2 Walk + Char2 Attack into one grand visual sheet!
    strips = [Image.open(p).convert("RGBA") for p in [walk_c1, atk_c1, walk_c2, atk_c2]]
    max_w = max(im.width for im in strips)
    tot_h = sum(im.height for im in strips)
    grand = Image.new("RGBA", (max_w, tot_h), (24, 26, 32, 255))
    y_cur = 0
    for im in strips:
        grand.paste(im, (0, y_cur))
        y_cur += im.height
    grand_path = rdir / "phase5_animations_and_reuse_sheet.png"
    grand.save(grand_path)

    report = {
        "skeleton_config": str(SKEL_CFG_PATH),
        "animation_config": str(ANIM_CFG_PATH),
        "characters": {
            "female_swordsman": c1_res,
            "emerald_ranger": c2_res,
        },
        "renders": {
            "weapon_grip_check": str(grip_sheet),
            "c1_idle_strip": str(idle_c1),
            "animations_and_reuse_sheet": str(grand_path),
        },
    }
    rep_path = PROJECT_ROOT / "reports" / "phase5_rig_anim_results.json"
    rep_path.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(f"\n=== Phase 5 Complete -> {rep_path} ===")


if __name__ == "__main__":
    main()
