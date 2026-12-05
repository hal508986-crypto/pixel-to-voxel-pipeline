"""Reusable Multi-Proportion & Weapon-Archetype Humanoid Voxel Rig Builder.

Unifies:
  - Proportion profiles (2.0h / 2.5h / 3.0h) from configs/proportion_profiles.json
  - Automatic joint-pivot fitting from actual part voxel bounding boxes
  - Weapon-archetype animations (sword_slash / sword_shield / spear_thrust / bow_shoot / staff_cast)
    from configs/weapon_animations.json with Offhand_Attach (Hand_L) + Weapon_Attach (Hand_R)
  - Froxel MCP rigging, 1-DrawCall greedy GLB export, exact-precision glTF 2.0 scale/grounding
    normalization, NEAREST sampler baking, and Khronos gltf-validator verification.
"""
from __future__ import annotations

import json
import struct
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
import pygltflib

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _paths import PROJECT_ROOT, get_froxel_exe
from run_phase3_parts_layers import FroxelMcpClient
from run_phase5_rig_anim import euler_xyz_to_quat
from run_phase6_mesh_opt import inspect_glb_deep, run_froxel

FROXEL_EXE = get_froxel_exe()

PROPORTIONS_PATH = PROJECT_ROOT / "configs" / "proportion_profiles.json"
WEAPON_ANIMS_PATH = PROJECT_ROOT / "configs" / "weapon_animations.json"


def load_proportion_profile(name: str) -> Dict[str, Any]:
    data = json.loads(PROPORTIONS_PATH.read_text(encoding="utf-8"))
    profiles = data["profiles"]
    if name not in profiles:
        raise ValueError(f"Unknown proportion profile '{name}'. Available: {list(profiles.keys())}")
    return profiles[name]


def load_weapon_style(name: str) -> Dict[str, Any]:
    data = json.loads(WEAPON_ANIMS_PATH.read_text(encoding="utf-8"))
    styles = data["weapon_styles"]
    if name not in styles:
        raise ValueError(f"Unknown weapon style '{name}'. Available: {list(styles.keys())}")
    return styles[name]


def _part_bounds(grid: Optional[np.ndarray]) -> Optional[Tuple[np.ndarray, np.ndarray, np.ndarray]]:
    if grid is None:
        return None
    pts = np.argwhere(grid > 0)
    if len(pts) == 0:
        return None
    mn = pts.min(axis=0).astype(np.float64)
    mx = pts.max(axis=0).astype(np.float64)
    mean = pts.mean(axis=0).astype(np.float64)
    return mn, mx, mean


def auto_fit_bones(
    parts: Dict[str, np.ndarray],
    profile: Dict[str, Any],
    overrides: Optional[Dict[str, List[float]]] = None,
) -> List[Dict[str, Any]]:
    """Compute humanoid skeleton bone pivots automatically from part voxel geometry,
    falling back cleanly to proportion_profiles.json normalized body ratios.
    """
    sample_grid = next(iter(parts.values()))
    S = int(sample_grid.shape[0])
    center = (S - 1) * 0.5

    # Measure overall standing body bounds (excluding Weapon/Offhand/Ponytail/Cape so center stays on body)
    body_keys = [
        "Head", "Torso", "Pelvis",
        "Thigh_L", "Shin_L", "Foot_L",
        "Thigh_R", "Shin_R", "Foot_R",
    ]
    body_pts = [np.argwhere(parts[k] > 0) for k in body_keys if k in parts and np.any(parts[k] > 0)]
    if body_pts:
        all_b = np.vstack(body_pts)
        cx = float(0.5 * (all_b[:, 0].min() + all_b[:, 0].max()))
        cy = float(0.5 * (all_b[:, 1].min() + all_b[:, 1].max()))
        head_b = _part_bounds(parts.get("Head"))
        body_h = float(head_b[1][2] + 1.0) if head_b else float(all_b[:, 2].max() + 1.0)
    else:
        cx, cy = center, center
        body_h = float(profile["standing_height_vox"])

    ratios = profile["body_ratios"]

    def _p(name: str) -> Optional[Tuple[np.ndarray, np.ndarray, np.ndarray]]:
        return _part_bounds(parts.get(name))

    pel = _p("Pelvis")
    tor = _p("Torso")
    head = _p("Head")
    pony = _p("Ponytail")
    cape = _p("Cape")

    pelvis_z = float(pel[0][2] + 0.65 * (pel[1][2] - pel[0][2])) if pel else body_h * ratios["pelvis_pivot"]
    chest_z = float(tor[0][2] + 0.30 * (tor[1][2] - tor[0][2])) if tor else body_h * ratios["chest_pivot"]
    spine_z = 0.5 * (pelvis_z + chest_z)
    neck_z = float(tor[1][2] + 0.5) if tor else body_h * ratios["neck"]
    head_z = float(head[0][2] + 0.6) if head else body_h * ratios["head_pivot"]

    # Arm pivots derived directly from shoulder / elbow / wrist part geometry
    arm_pivots: Dict[str, List[float]] = {}
    for side, sign in [("L", 1.0), ("R", -1.0)]:
        ua = _p(f"UpperArm_{side}")
        fa = _p(f"Forearm_{side}")
        ha = _p(f"Hand_{side}")
        sh_x = (float(ua[0][0]) if sign > 0 else float(ua[1][0])) if ua else (cx + sign * 4.5)
        sh_y = float(ua[2][1]) if ua else cy
        sh_z = float(ua[1][2] - 0.3) if ua else body_h * ratios["shoulder"]

        el_x = float(fa[2][0]) if fa else (sh_x + sign * 0.8)
        el_y = float(fa[2][1]) if fa else cy
        el_z = float(fa[1][2] + 0.2) if fa else (sh_z - body_h * 0.08)

        wr_x = float(ha[2][0]) if ha else (el_x + sign * 0.4)
        wr_y = float(ha[2][1]) if ha else cy
        wr_z = float(ha[1][2] + 0.2) if ha else (el_z - body_h * 0.07)

        att_x = float(ha[2][0]) if ha else wr_x
        att_y = float(ha[0][1]) if ha else (cy - 0.5)
        att_z = float(ha[2][2]) if ha else (wr_z - 0.5)

        arm_pivots[f"UpperArm_{side}"] = [sh_x, sh_y, sh_z]
        arm_pivots[f"Forearm_{side}"] = [el_x, el_y, el_z]
        arm_pivots[f"Hand_{side}"] = [wr_x, wr_y, wr_z]
        attach_name = "Offhand_Attach" if side == "L" else "Weapon_Attach"
        arm_pivots[attach_name] = [att_x, att_y, att_z]

    # Leg pivots derived directly from thigh / shin / foot geometry
    leg_pivots: Dict[str, List[float]] = {}
    for side, sign in [("L", 1.0), ("R", -1.0)]:
        th = _p(f"Thigh_{side}")
        sh = _p(f"Shin_{side}")
        ft = _p(f"Foot_{side}")
        lx = float(th[2][0]) if th else (cx + sign * 2.5)
        ly = float(th[2][1]) if th else cy
        hip_z = float(th[1][2] + 0.2) if th else body_h * ratios["hip"]
        knee_z = float(sh[1][2] + 0.2) if sh else body_h * ratios["knee"]
        ankle_z = float(ft[1][2] + 0.1) if ft else body_h * ratios["foot_top"]
        leg_pivots[f"Thigh_{side}"] = [lx, ly, hip_z]
        leg_pivots[f"Shin_{side}"] = [lx, ly, knee_z]
        leg_pivots[f"Foot_{side}"] = [lx, ly, ankle_z]

    # Secondary motion pivots (Ponytail / Plume & Cape)
    if pony is not None:
        # Anchor at the voxel closest to head center (natural root of ponytail/plume)
        pony_pts = np.argwhere(parts["Ponytail"] > 0).astype(np.float64)
        head_center = head[2] if head else np.array([cx, cy, head_z + 4.0])
        dists = np.linalg.norm(pony_pts - head_center, axis=1)
        nearest = pony_pts[np.argsort(dists)[: min(6, len(dists))]]
        pony_piv = [float(nearest[:, 0].mean()), float(nearest[:, 1].mean()), float(nearest[:, 2].mean())]
    else:
        pony_piv = [cx, cy + 3.0, body_h * 0.96]

    if cape is not None:
        cape_pts = np.argwhere(parts["Cape"] > 0).astype(np.float64)
        top_z = cape_pts[:, 2].max()
        top_pts = cape_pts[cape_pts[:, 2] >= top_z - 1.0]
        cape_piv = [float(top_pts[:, 0].mean()), float(top_pts[:, 1].min()), float(top_z)]
    else:
        cape_piv = [cx, cy + 3.0, neck_z - 0.5]

    bones: List[Dict[str, Any]] = [
        {"name": "Root",           "parent": None,         "pivot": [cx, cy, 0.0]},
        {"name": "Pelvis",         "parent": "Root",       "pivot": [cx, cy, pelvis_z]},
        {"name": "Spine",          "parent": "Pelvis",     "pivot": [cx, cy, spine_z]},
        {"name": "Chest",          "parent": "Spine",      "pivot": [cx, cy, chest_z]},
        {"name": "Cape",           "parent": "Chest",      "pivot": cape_piv},
        {"name": "Neck",           "parent": "Chest",      "pivot": [cx, cy, neck_z]},
        {"name": "Head",           "parent": "Neck",       "pivot": [cx, cy, head_z]},
        {"name": "Ponytail",       "parent": "Head",       "pivot": pony_piv},
        {"name": "UpperArm_L",     "parent": "Chest",      "pivot": arm_pivots["UpperArm_L"]},
        {"name": "Forearm_L",      "parent": "UpperArm_L", "pivot": arm_pivots["Forearm_L"]},
        {"name": "Hand_L",         "parent": "Forearm_L",  "pivot": arm_pivots["Hand_L"]},
        {"name": "Offhand_Attach", "parent": "Hand_L",     "pivot": arm_pivots["Offhand_Attach"]},
        {"name": "UpperArm_R",     "parent": "Chest",      "pivot": arm_pivots["UpperArm_R"]},
        {"name": "Forearm_R",      "parent": "UpperArm_R", "pivot": arm_pivots["Forearm_R"]},
        {"name": "Hand_R",         "parent": "Forearm_R",  "pivot": arm_pivots["Hand_R"]},
        {"name": "Weapon_Attach",  "parent": "Hand_R",     "pivot": arm_pivots["Weapon_Attach"]},
        {"name": "Thigh_L",        "parent": "Pelvis",     "pivot": leg_pivots["Thigh_L"]},
        {"name": "Shin_L",         "parent": "Thigh_L",    "pivot": leg_pivots["Shin_L"]},
        {"name": "Foot_L",         "parent": "Shin_L",     "pivot": leg_pivots["Foot_L"]},
        {"name": "Thigh_R",        "parent": "Pelvis",     "pivot": leg_pivots["Thigh_R"]},
        {"name": "Shin_R",         "parent": "Thigh_R",    "pivot": leg_pivots["Shin_R"]},
        {"name": "Foot_R",         "parent": "Shin_R",     "pivot": leg_pivots["Foot_R"]},
    ]

    if overrides:
        for b in bones:
            if b["name"] in overrides:
                b["pivot"] = [float(v) for v in overrides[b["name"]]]

    for b in bones:
        b["pivot"] = [round(float(v), 3) for v in b["pivot"]]
    return bones


def normalize_rigged_glb(glb_path: Path, target_height: float = 1.25) -> Dict[str, Any]:
    """Scale and ground a rigged glTF 2.0 GLB (Y=0 grounded, XZ centered, exact target_height)
    consistently across POSITION, joint node translations, inverseBindMatrices, and animation
    translation tracks, and bake NEAREST + CLAMP_TO_EDGE samplers.
    """
    gltf = pygltflib.GLTF2().load(str(glb_path))
    bin_data = bytearray(gltf.binary_blob())

    all_mins, all_maxs = [], []
    for mesh in gltf.meshes:
        for prim in mesh.primitives:
            acc = gltf.accessors[prim.attributes.POSITION]
            all_mins.append(acc.min)
            all_maxs.append(acc.max)
    raw_min = np.min(np.array(all_mins, dtype=np.float64), axis=0)
    raw_max = np.max(np.array(all_maxs, dtype=np.float64), axis=0)

    cx = 0.5 * (raw_min[0] + raw_max[0])
    cz = 0.5 * (raw_min[2] + raw_max[2])
    min_y = raw_min[1]
    raw_h = max(1e-4, raw_max[1] - raw_min[1])
    s = target_height / raw_h
    shift = np.array([-cx, -min_y, -cz], dtype=np.float64)

    touched_pos = set()
    world_min = np.array([1e9, 1e9, 1e9], dtype=np.float64)
    world_max = np.array([-1e9, -1e9, -1e9], dtype=np.float64)
    for mesh in gltf.meshes:
        for prim in mesh.primitives:
            ai = prim.attributes.POSITION
            if ai in touched_pos:
                continue
            touched_pos.add(ai)
            acc = gltf.accessors[ai]
            bv = gltf.bufferViews[acc.bufferView]
            boff = (bv.byteOffset or 0) + (acc.byteOffset or 0)
            stride = bv.byteStride or 12
            mn = np.array([1e9, 1e9, 1e9], dtype=np.float32)
            mx = np.array([-1e9, -1e9, -1e9], dtype=np.float32)
            for i in range(acc.count):
                off = boff + i * stride
                x, y, z = struct.unpack_from("<fff", bin_data, off)
                nx = float((x + shift[0]) * s)
                ny = float((y + shift[1]) * s)
                nz = float((z + shift[2]) * s)
                struct.pack_into("<fff", bin_data, off, nx, ny, nz)
                v = np.array([nx, ny, nz], dtype=np.float32)
                mn = np.minimum(mn, v)
                mx = np.maximum(mx, v)
            acc.min = [float(v) for v in mn]
            acc.max = [float(v) for v in mx]
            world_min = np.minimum(world_min, mn)
            world_max = np.maximum(world_max, mx)

    child_nodes = set()
    for n in gltf.nodes:
        for ch in (n.children or []):
            child_nodes.add(ch)

    for idx, n in enumerate(gltf.nodes):
        if n.translation is not None:
            tx, ty, tz = n.translation
            if idx not in child_nodes:
                n.translation = [
                    round(float((tx + shift[0]) * s), 6),
                    round(float((ty + shift[1]) * s), 6),
                    round(float((tz + shift[2]) * s), 6),
                ]
            else:
                n.translation = [
                    round(float(tx * s), 6),
                    round(float(ty * s), 6),
                    round(float(tz * s), 6),
                ]

    touched_ibm = set()
    for skin in (gltf.skins or []):
        if skin.inverseBindMatrices is None or skin.inverseBindMatrices in touched_ibm:
            continue
        touched_ibm.add(skin.inverseBindMatrices)
        acc = gltf.accessors[skin.inverseBindMatrices]
        bv = gltf.bufferViews[acc.bufferView]
        boff = (bv.byteOffset or 0) + (acc.byteOffset or 0)
        for i in range(acc.count):
            off = boff + i * 64
            mat_col = np.array(struct.unpack_from("<16f", bin_data, off), dtype=np.float64).reshape(4, 4, order="F")
            rt = mat_col[:3, :3]
            old_t = mat_col[:3, 3]
            mat_col[:3, 3] = s * (old_t - rt @ shift)
            flat = mat_col.reshape(16, order="F").astype(np.float32)
            struct.pack_into("<16f", bin_data, off, *flat)

    touched_anim_out = set()
    for anim in (gltf.animations or []):
        for ch in (anim.channels or []):
            if ch.target.path != "translation":
                continue
            samp = anim.samplers[ch.sampler]
            ai = samp.output
            if ai in touched_anim_out:
                continue
            touched_anim_out.add(ai)
            acc = gltf.accessors[ai]
            bv = gltf.bufferViews[acc.bufferView]
            boff = (bv.byteOffset or 0) + (acc.byteOffset or 0)
            is_root_target = ch.target.node not in child_nodes
            mn = np.array([1e9, 1e9, 1e9], dtype=np.float32)
            mx = np.array([-1e9, -1e9, -1e9], dtype=np.float32)
            for i in range(acc.count):
                off = boff + i * 12
                tx, ty, tz = struct.unpack_from("<fff", bin_data, off)
                if is_root_target:
                    nx, ny, nz = float((tx + shift[0]) * s), float((ty + shift[1]) * s), float((tz + shift[2]) * s)
                else:
                    nx, ny, nz = float(tx * s), float(ty * s), float(tz * s)
                struct.pack_into("<fff", bin_data, off, nx, ny, nz)
                v = np.array([nx, ny, nz], dtype=np.float32)
                mn = np.minimum(mn, v)
                mx = np.maximum(mx, v)
            if acc.min is not None:
                acc.min = [float(v) for v in mn]
            if acc.max is not None:
                acc.max = [float(v) for v in mx]

    if gltf.samplers:
        for samp in gltf.samplers:
            samp.magFilter = 9728
            samp.minFilter = 9728
            samp.wrapS = 33071
            samp.wrapT = 33071
    elif gltf.textures:
        gltf.samplers = [pygltflib.Sampler(magFilter=9728, minFilter=9728, wrapS=33071, wrapT=33071)]
        for tex in gltf.textures:
            tex.sampler = 0

    gltf.set_binary_blob(bytes(bin_data))
    gltf.save(str(glb_path))
    return {
        "world_min": [round(float(v), 4) for v in world_min],
        "world_max": [round(float(v), 4) for v in world_max],
        "scale_baked": round(float(s), 6),
    }


def _secondary_motion_for_style(weapon_style: str) -> Dict[str, Dict[str, List[Dict[str, Any]]]]:
    """Gentle Ponytail/Plume & Cape bounce matched to weapon clip durations."""
    attack_dur = load_weapon_style(weapon_style)["clips"]["Attack"]["duration"]
    t_wind = round(attack_dur * 0.25, 3)
    t_peak = round(attack_dur * 0.52, 3)
    return {
        "Idle": {
            "Ponytail": [
                {"time": 0.0, "euler": [0.0, 0.0, 0.0]},
                {"time": 0.8, "euler": [-5.0, 2.5, 0.0]},
                {"time": 1.6, "euler": [0.0, 0.0, 0.0]},
            ],
            "Cape": [
                {"time": 0.0, "euler": [2.0, 0.0, 0.0]},
                {"time": 0.8, "euler": [6.5, 0.0, 0.0]},
                {"time": 1.6, "euler": [2.0, 0.0, 0.0]},
            ],
        },
        "Walk": {
            "Ponytail": [
                {"time": 0.00, "euler": [5.0, 0.0, 6.0]},
                {"time": 0.25, "euler": [-8.0, 0.0, 0.0]},
                {"time": 0.50, "euler": [5.0, 0.0, -6.0]},
                {"time": 0.75, "euler": [-8.0, 0.0, 0.0]},
                {"time": 1.00, "euler": [5.0, 0.0, 6.0]},
            ],
            "Cape": [
                {"time": 0.00, "euler": [8.0, 0.0, 4.0]},
                {"time": 0.25, "euler": [14.0, 0.0, 0.0]},
                {"time": 0.50, "euler": [8.0, 0.0, -4.0]},
                {"time": 0.75, "euler": [14.0, 0.0, 0.0]},
                {"time": 1.00, "euler": [8.0, 0.0, 4.0]},
            ],
        },
        "Attack": {
            "Ponytail": [
                {"time": 0.0, "euler": [0.0, 0.0, 0.0]},
                {"time": t_wind, "euler": [-12.0, 0.0, -14.0]},
                {"time": t_peak, "euler": [10.0, 0.0, 16.0]},
                {"time": attack_dur, "euler": [0.0, 0.0, 0.0]},
            ],
            "Cape": [
                {"time": 0.0, "euler": [4.0, 0.0, 0.0]},
                {"time": t_wind, "euler": [16.0, 0.0, -12.0]},
                {"time": t_peak, "euler": [22.0, 0.0, 16.0]},
                {"time": attack_dur, "euler": [4.0, 0.0, 0.0]},
            ],
        },
    }


def export_rigged_humanoid(
    unit_id: str,
    parts: Dict[str, np.ndarray],
    palette_map: Dict[str, Tuple[int, Tuple[int, int, int]]],
    proportion_profile: str,
    weapon_style: str,
    vox_out: Path,
    glb_out: Path,
    target_height: float = 1.25,
    pivot_overrides: Optional[Dict[str, List[float]]] = None,
    extra_bindings: Optional[Dict[str, str]] = None,
) -> Dict[str, Any]:
    """Assemble parts -> auto-fit skeleton -> apply weapon-style animations -> export 1-DC GLB ->
    normalize scale & NEAREST samplers -> run Khronos gltf-validator.
    """
    vox_out.parent.mkdir(parents=True, exist_ok=True)
    glb_out.parent.mkdir(parents=True, exist_ok=True)

    profile = load_proportion_profile(proportion_profile)
    weapon_cfg = load_weapon_style(weapon_style)
    bones = auto_fit_bones(parts, profile, overrides=pivot_overrides)
    # Scale pelvis bounce proportionally when voxel resolution differs from profile baseline (e.g. 64px / 128px)
    head_b = _part_bounds(parts.get("Head"))
    actual_h = float(head_b[1][2] + 1.0) if head_b else float(profile["standing_height_vox"])
    res_scale = actual_h / max(1.0, float(profile["standing_height_vox"]))
    bounce_scale = float(profile.get("pelvis_bounce_scale", 0.5)) * res_scale

    bindings: Dict[str, str] = {
        "Head": "Head",
        "Hair": "Head",
        "Accessory_Head": "Head",
        "Ponytail": "Ponytail",
        "Torso": "Chest",
        "Accessory_Chest": "Chest",
        "Quiver": "Chest",
        "Cape": "Cape",
        "Pelvis": "Pelvis",
        "Accessory_Pelvis": "Pelvis",
        "UpperArm_L": "UpperArm_L",
        "Forearm_L": "Forearm_L",
        "Hand_L": "Hand_L",
        "UpperArm_R": "UpperArm_R",
        "Forearm_R": "Forearm_R",
        "Hand_R": "Hand_R",
        "Thigh_L": "Thigh_L",
        "Shin_L": "Shin_L",
        "Foot_L": "Foot_L",
        "Thigh_R": "Thigh_R",
        "Shin_R": "Shin_R",
        "Foot_R": "Foot_R",
        "Weapon": weapon_cfg["primary_bone"],
        "Offhand": weapon_cfg["offhand_bone"],
        "Shield": "Offhand_Attach",
        "Arrow": "Weapon_Attach",
    }
    if extra_bindings:
        bindings.update(extra_bindings)

    client = FroxelMcpClient()
    try:
        entries = [
            {"index": slot, "color": f"#{rgb[0]:02x}{rgb[1]:02x}{rgb[2]:02x}"}
            for _, (slot, rgb) in palette_map.items()
        ]
        client.call("set_palette", {"entries": entries})

        first = True
        total_voxels = 0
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
            for i in range(0, len(cells), 5000):
                client.call("set_voxels", {"cells": cells[i : i + 5000], "space": "world"})
            total_voxels += len(cells)

        for b in bones:
            args: Dict[str, Any] = {"name": b["name"], "pivot": b["pivot"]}
            if b["parent"] is not None:
                args["parent"] = b["parent"]
            client.call("add_bone", args)

        insp = client.call("inspect_document", {})
        for obj in insp["objects"]:
            oname = obj["name"]
            if oname in bindings:
                client.call("bind_object", {"index": obj["index"], "bone": bindings[oname]})

        blist = client.call("list_bones", {})
        fp = {b["name"]: b["pivot"] for b in blist["bones"]}
        rp, pp = fp["Root"], fp["Pelvis"]
        pelvis_base_t = [pp[0] - rp[0], pp[1] - rp[1], pp[2] - rp[2]]

        secondary = _secondary_motion_for_style(weapon_style)
        for clip_name, cdata in weapon_cfg["clips"].items():
            client.call("add_clip", {"name": clip_name})
            bone_tracks = dict(cdata["bones"])
            bone_tracks.update(secondary.get(clip_name, {}))
            for bname, kfs in bone_tracks.items():
                payload = []
                for kf in kfs:
                    rx, ry, rz = kf["euler"]
                    k_obj: Dict[str, Any] = {
                        "time": float(kf["time"]),
                        "rotation": euler_xyz_to_quat(rx, ry, rz),
                    }
                    if bname == "Pelvis" and "dz" in kf:
                        k_obj["translation"] = [
                            pelvis_base_t[0],
                            pelvis_base_t[1],
                            pelvis_base_t[2] + float(kf["dz"]) * bounce_scale,
                        ]
                    payload.append(k_obj)
                client.call("set_clip_keys", {"name": clip_name, "bone": bname, "keys": payload})

        client.call("save_file", {"path": str(vox_out)})
    finally:
        client.close()

    rc, out, err, _ = run_froxel([
        str(FROXEL_EXE), "run", "export_mesh",
        "--input", str(vox_out),
        "--path", str(glb_out),
        "--merge", "true",
        "--split-objects", "false",
    ])
    if rc != 0:
        raise RuntimeError(f"export_mesh failed for {unit_id}: {err or out}")

    # Auto-guard against 16-bit index overflow (>65,535 vertices in a single primitive breaks
    # engines with u16 index buffers such as raylib 5.5). Fall back to --split-objects true!
    auto_split_triggered = False
    _check_gltf = pygltflib.GLTF2().load(str(glb_out))
    _max_prim_verts = max(
        (_check_gltf.accessors[prim.attributes.POSITION].count for m in _check_gltf.meshes for prim in m.primitives),
        default=0,
    )
    if _max_prim_verts > 65535:
        auto_split_triggered = True
        rc, out, err, _ = run_froxel([
            str(FROXEL_EXE), "run", "export_mesh",
            "--input", str(vox_out),
            "--path", str(glb_out),
            "--merge", "true",
            "--split-objects", "true",
        ])
        if rc != 0:
            raise RuntimeError(f"export_mesh (--split-objects true) failed for {unit_id}: {err or out}")

    norm_info = normalize_rigged_glb(glb_out, target_height=target_height)
    metrics = inspect_glb_deep(glb_out)
    metrics["unit_id"] = unit_id
    metrics["proportion_profile"] = proportion_profile
    metrics["weapon_style"] = weapon_style
    metrics["total_voxels"] = total_voxels
    metrics["u16_safe_auto_split"] = auto_split_triggered
    metrics["norm"] = norm_info
    metrics["bone_pivots"] = {b["name"]: b["pivot"] for b in bones}
    return metrics
