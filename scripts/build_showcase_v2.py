"""Multi-Proportion (2.0h / 2.5h / 3.0h) & Weapon-Archetype Showcase Builder.

Self-contained procedural demo generator (zero external/private assets required) that proves:
  1. Proportion scalability: 2.0-head, 2.5-head, and 3.0-head humanoids generated from
     configs/proportion_profiles.json with automatic joint-pivot fitting.
  2. Weapon-archetype animations: sword_slash, sword_shield, spear_thrust, bow_shoot,
     and staff_cast from configs/weapon_animations.json with Offhand_Attach (Hand_L) +
     Weapon_Attach (Hand_R), all Khronos gltf-validator 0 errors / 0 warnings.
  3. C++ quarter-view visual verification via quarter_viewer.exe --lineup.
"""
from __future__ import annotations

import json
import math
import subprocess
import sys
from pathlib import Path
from typing import Any, Dict, List, Tuple

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _paths import PROJECT_ROOT
from rig_builder import export_rigged_humanoid, load_proportion_profile

VIEWER_EXE = PROJECT_ROOT / "viewer" / "build" / "quarter_viewer.exe"
OUT_DIR = PROJECT_ROOT / "outputs" / "showcase_v2"

PALETTES: Dict[str, Dict[str, Tuple[int, Tuple[int, int, int]]]] = {
    "knight": {
        "ink":       (1,  (22,  13,  28)),
        "hair_hi":   (2,  (255, 244, 206)),
        "hair_base": (3,  (248, 196, 94)),
        "hair_dk":   (4,  (204, 140, 64)),
        "skin":      (5,  (253, 222, 196)),
        "blush":     (6,  (246, 174, 152)),
        "accent":    (7,  (198, 52,  72)),
        "accent_dk": (8,  (138, 30,  52)),
        "gold":      (9,  (248, 202, 78)),
        "cloth":     (10, (244, 242, 246)),
        "metal_hi":  (11, (192, 204, 228)),
        "metal_dk":  (12, (124, 138, 172)),
        "pants":     (13, (66,  74,  114)),
        "leather":   (14, (138, 86,  58)),
        "boot":      (15, (86,  52,  48)),
    },
    "guardian": {
        "ink":       (1,  (20,  14,  26)),
        "hair_hi":   (2,  (174, 204, 240)),
        "hair_base": (3,  (92,  128, 186)),
        "hair_dk":   (4,  (56,  80,  132)),
        "skin":      (5,  (250, 220, 196)),
        "blush":     (6,  (236, 172, 152)),
        "accent":    (7,  (62,  98,  176)),
        "accent_dk": (8,  (36,  58,  118)),
        "gold":      (9,  (248, 206, 96)),
        "cloth":     (10, (216, 224, 238)),
        "metal_hi":  (11, (186, 198, 218)),
        "metal_dk":  (12, (96,  112, 144)),
        "pants":     (13, (46,  56,  82)),
        "leather":   (14, (122, 82,  64)),
        "boot":      (15, (54,  44,  58)),
    },
    "lancer": {
        "ink":       (1,  (20,  12,  26)),
        "hair_hi":   (2,  (164, 232, 226)),
        "hair_base": (3,  (76,  174, 182)),
        "hair_dk":   (4,  (40,  114, 134)),
        "skin":      (5,  (254, 222, 196)),
        "blush":     (6,  (244, 178, 154)),
        "accent":    (7,  (214, 72,  82)),
        "accent_dk": (8,  (138, 42,  54)),
        "gold":      (9,  (242, 198, 86)),
        "cloth":     (10, (238, 240, 244)),
        "metal_hi":  (11, (196, 206, 226)),
        "metal_dk":  (12, (112, 128, 158)),
        "pants":     (13, (48,  72,  94)),
        "leather":   (14, (164, 110, 72)),
        "boot":      (15, (72,  56,  64)),
    },
    "archer": {
        "ink":       (1,  (20,  12,  24)),
        "hair_hi":   (2,  (164, 212, 124)),
        "hair_base": (3,  (88,  156, 84)),
        "hair_dk":   (4,  (52,  104, 58)),
        "skin":      (5,  (254, 224, 198)),
        "blush":     (6,  (244, 178, 156)),
        "accent":    (7,  (68,  132, 74)),
        "accent_dk": (8,  (42,  84,  52)),
        "gold":      (9,  (242, 196, 86)),
        "cloth":     (10, (240, 234, 216)),
        "metal_hi":  (11, (196, 204, 218)),
        "metal_dk":  (12, (116, 126, 146)),
        "pants":     (13, (64,  78,  58)),
        "leather":   (14, (158, 104, 62)),
        "boot":      (15, (92,  60,  46)),
    },
    "mage": {
        "ink":       (1,  (22,  12,  30)),
        "hair_hi":   (2,  (232, 206, 255)),
        "hair_base": (3,  (156, 114, 218)),
        "hair_dk":   (4,  (98,  66,  156)),
        "skin":      (5,  (254, 224, 202)),
        "blush":     (6,  (246, 176, 162)),
        "accent":    (7,  (114, 72,  188)),
        "accent_dk": (8,  (68,  42,  126)),
        "gold":      (9,  (252, 212, 92)),
        "cloth":     (10, (244, 238, 252)),
        "metal_hi":  (11, (116, 234, 248)),  # glowing arcane crystal
        "metal_dk":  (12, (58,  166, 214)),
        "pants":     (13, (56,  42,  94)),
        "leather":   (14, (134, 88,  66)),
        "boot":      (15, (68,  46,  72)),
    },
}


def _fill_box(grid: np.ndarray, x0: int, x1: int, y0: int, y1: int, z0: int, z1: int, col: int) -> None:
    S = grid.shape[0]
    x0, x1 = max(0, x0), min(S, x1)
    y0, y1 = max(0, y0), min(S, y1)
    z0, z1 = max(0, z0), min(S, z1)
    if x0 < x1 and y0 < y1 and z0 < z1:
        grid[x0:x1, y0:y1, z0:z1] = col


def _fill_ellipsoid(
    grid: np.ndarray, cx: float, cy: float, cz: float,
    rx: float, ry: float, rz: float, col: int, overwrite: bool = True
) -> None:
    S = grid.shape[0]
    x0, x1 = max(0, int(math.floor(cx - rx - 1))), min(S, int(math.ceil(cx + rx + 2)))
    y0, y1 = max(0, int(math.floor(cy - ry - 1))), min(S, int(math.ceil(cy + ry + 2)))
    z0, z1 = max(0, int(math.floor(cz - rz - 1))), min(S, int(math.ceil(cz + rz + 2)))
    xs, ys, zs = np.meshgrid(
        np.arange(x0, x1, dtype=np.float32),
        np.arange(y0, y1, dtype=np.float32),
        np.arange(z0, z1, dtype=np.float32),
        indexing="ij",
    )
    m = ((xs - cx) / max(0.5, rx)) ** 2 + ((ys - cy) / max(0.5, ry)) ** 2 + ((zs - cz) / max(0.5, rz)) ** 2 <= 1.0
    sub = grid[x0:x1, y0:y1, z0:z1]
    if overwrite:
        sub[m] = col
    else:
        sub[m & (sub == 0)] = col


def build_parametric_humanoid(
    proportion_profile: str,
    weapon_style: str,
    palette_name: str,
) -> Tuple[Dict[str, np.ndarray], Dict[str, Tuple[int, Tuple[int, int, int]]]]:
    """Build a clean, crisp, outline-peeled voxel humanoid for any proportion profile (2.0h/2.5h/3.0h)
    and any weapon style (sword_slash/sword_shield/spear_thrust/bow_shoot/staff_cast).
    """
    prof = load_proportion_profile(proportion_profile)
    p = prof["proportions_vox"]
    S = int(prof["grid_size"])
    cx = (S - 1) * 0.5
    cy = (S - 1) * 0.5

    pal = PALETTES[palette_name]
    C = {k: v[0] for k, v in pal.items()}

    part_names = [
        "Head", "Hair", "Ponytail",
        "Torso", "Cape", "Pelvis",
        "UpperArm_L", "Forearm_L", "Hand_L",
        "UpperArm_R", "Forearm_R", "Hand_R",
        "Thigh_L", "Shin_L", "Foot_L",
        "Thigh_R", "Shin_R", "Foot_R",
        "Weapon", "Shield", "Arrow", "Quiver",
    ]
    parts = {n: np.zeros((S, S, S), dtype=np.uint8) for n in part_names}

    foot_z0, foot_z1 = p["foot_z"]
    shin_z0, shin_z1 = p["shin_z"]
    thigh_z0, thigh_z1 = p["thigh_z"]
    pel_z0, pel_z1 = p["pelvis_z"]
    tor_z0, tor_z1 = p["torso_z"]
    head_z0, head_z1 = p["head_z"]

    # 1. LEGS & BOOTS
    leg_w = int(p["leg_width"])
    sep = float(p["leg_half_sep"])
    yc = int(round(cy))
    for side, sign in [("L", 1.0), ("R", -1.0)]:
        lx0 = int(round(cx + sign * sep - leg_w * 0.5))
        lx1 = lx0 + leg_w
        _fill_box(parts[f"Foot_{side}"], lx0, lx1, yc - 2, yc + 2, foot_z0, foot_z1, C["boot"])
        _fill_box(parts[f"Foot_{side}"], lx0, lx1, yc - 2, yc - 1, foot_z1 - 1, foot_z1, C["leather"])
        _fill_box(parts[f"Shin_{side}"], lx0, lx1, yc - 1, yc + 2, shin_z0, shin_z1, C["pants"])
        _fill_box(parts[f"Thigh_{side}"], lx0, lx1, yc - 1, yc + 2, thigh_z0, thigh_z1, C["pants"])

    # 2. PELVIS / SKIRT-TUNIC + BELT + GOLD BUCKLE
    pel = parts["Pelvis"]
    belt_z = pel_z1 - 2
    for z in range(pel_z0, pel_z1):
        t = (z - pel_z0) / max(1.0, pel_z1 - pel_z0 - 1)
        rx = p["pelvis_rx"] * (1.06 - 0.14 * t)
        ry = p["pelvis_ry"] * (1.06 - 0.14 * t)
        for x in range(int(cx - rx - 1), int(cx + rx + 2)):
            for y in range(int(cy - ry - 1), int(cy + ry + 2)):
                if 0 <= x < S and 0 <= y < S:
                    if ((x - cx) / rx) ** 2 + ((y - cy) / ry) ** 2 <= 1.0:
                        if z >= belt_z:
                            pel[x, y, z] = C["leather"] if z == belt_z + 1 else C["boot"]
                        elif z == pel_z0:
                            pel[x, y, z] = C["cloth"]
                        else:
                            pel[x, y, z] = C["pants"]
    buck_y = int(round(cy - p["pelvis_ry"]))
    _fill_box(pel, int(cx - 1.5), int(cx + 2.5), buck_y, buck_y + 1, belt_z, belt_z + 2, C["gold"])

    # 3. TORSO / TUNIC + CHEST TRIM
    tor = parts["Torso"]
    for z in range(tor_z0, tor_z1):
        t = (z - tor_z0) / max(1.0, tor_z1 - tor_z0 - 1)
        rx = p["torso_rx"] * (0.94 + 0.10 * math.sin(t * math.pi))
        ry = p["torso_ry"] * (0.95 + 0.08 * math.sin(t * math.pi))
        for x in range(int(cx - rx - 1), int(cx + rx + 2)):
            for y in range(int(cy - ry - 1), int(cy + ry + 2)):
                if 0 <= x < S and 0 <= y < S:
                    if ((x - cx) / rx) ** 2 + ((y - cy) / ry) ** 2 <= 1.0:
                        tor[x, y, z] = C["cloth"] if abs(x - cx) < 2.2 else C["accent"]
    # Collar accent
    _fill_box(tor, int(cx - 2), int(cx + 3), int(cy - p["torso_ry"]), int(cy - p["torso_ry"]) + 1, tor_z1 - 2, tor_z1, C["gold"])

    # 4. CAPE (Back +Y)
    cape = parts["Cape"]
    cape_top = tor_z1 - 1
    cape_bot = max(foot_z1 + 1, pel_z0 - 1)
    for z in range(cape_bot, cape_top + 1):
        t = (cape_top - z) / max(1.0, cape_top - cape_bot)
        hw = p["torso_rx"] * (0.85 + 0.55 * t)
        yb = cy + p["torso_ry"] + 0.8 + 2.4 * t
        for x in range(int(cx - hw - 1), int(cx + hw + 2)):
            dx = abs(x - cx)
            if 0 <= x < S and dx <= hw:
                cy_local = yb - 0.9 * ((dx / max(1.0, hw)) ** 2)
                for y in range(int(cy_local - 1.5), int(cy_local + 1.0)):
                    if 0 <= y < S and pel[x, y, z] == 0 and tor[x, y, z] == 0:
                        cape[x, y, z] = C["gold"] if z == cape_bot else (C["accent_dk"] if int(dx) % 3 == 2 else C["accent"])

    # 5. ARMS (Shoulder Pauldrons + Forearms + Leather Gloves)
    arm_w = int(p["arm_width"])
    arm_sep = float(p["shoulder_half_sep"])
    top_z = int(p["arm_top_z"])
    elb_z = int(p["arm_elbow_z"])
    hnd_z = int(p["arm_hand_z"])
    hand_centers: Dict[str, Tuple[int, int, int]] = {}
    for side, sign in [("L", 1.0), ("R", -1.0)]:
        ax0 = int(round(cx + sign * arm_sep - arm_w * 0.5))
        ax1 = ax0 + arm_w
        # Pauldron / UpperArm
        _fill_ellipsoid(
            parts[f"UpperArm_{side}"],
            cx + sign * (arm_sep - 0.3), cy, top_z - 0.5,
            arm_w * 0.85, 2.0, 1.8, C["metal_hi"],
        )
        _fill_box(parts[f"UpperArm_{side}"], ax0, ax1, yc - 1, yc + 2, elb_z, top_z - 1, C["cloth"])
        _fill_box(parts[f"Forearm_{side}"], ax0, ax1, yc - 1, yc + 2, hnd_z + 1, elb_z, C["metal_dk"])
        _fill_box(parts[f"Hand_{side}"], ax0, ax1, yc - 2, yc + 1, hnd_z - 1, hnd_z + 1, C["leather"])
        hand_centers[side] = (int(round(0.5 * (ax0 + ax1 - 1))), yc - 1, hnd_z)

    # 6. HEAD + FACE (Flat pixel-art front plane for crisp readable eyes!) + HAIR + PONYTAIL
    head = parts["Head"]
    head_cz = 0.5 * (head_z0 + head_z1)
    hrx, hry, hrz = float(p["head_rx"]), float(p["head_ry"]), float(p["head_rz"])
    _fill_ellipsoid(head, cx, cy, head_cz, hrx, hry, hrz, C["skin"])
    face_y = int(round(cy - hry + 0.8))
    head[:, :face_y, :] = 0
    for x in range(int(cx - hrx), int(cx + hrx + 2)):
        for z in range(head_z0 + 1, head_z1 - 1):
            if 0 <= x < S and 0 <= z < S:
                if ((x - cx) / (hrx * 0.92)) ** 2 + ((z - head_cz) / (hrz * 0.90)) ** 2 <= 1.0:
                    head[x, face_y, z] = C["skin"]

    # Crisp 2x3 pixel eyes + rosy blush
    eye_z0 = int(round(head_cz - 1.8))
    eye_z1 = eye_z0 + 3
    ex_l = int(round(cx + 2.0))
    ex_r = int(round(cx - 3.5))
    _fill_box(head, ex_l, ex_l + 2, face_y, face_y + 1, eye_z0, eye_z1, C["ink"])
    _fill_box(head, ex_r, ex_r + 2, face_y, face_y + 1, eye_z0, eye_z1, C["ink"])
    _fill_box(head, ex_l + 2, ex_l + 3, face_y, face_y + 1, eye_z0 - 1, eye_z0, C["blush"])
    _fill_box(head, ex_r - 1, ex_r, face_y, face_y + 1, eye_z0 - 1, eye_z0, C["blush"])

    # Layered Hair helmet + bangs + specular highlight
    hair = parts["Hair"]
    _fill_ellipsoid(hair, cx, cy + 0.4, head_cz + 0.8, hrx + 0.9, hry + 0.8, hrz + 0.8, C["hair_base"])
    # Carve face window cleanly
    _fill_box(
        hair,
        int(round(cx - hrx * 0.68)), int(round(cx + hrx * 0.68)) + 1,
        0, face_y + 2,
        head_z0, eye_z1 + 1,
        0,
    )
    # Natural layered bangs sitting cleanly in front of forehead (face_y - 1)
    bang_z = eye_z1 + 1
    _fill_box(hair, int(round(cx - hrx * 0.78)), int(round(cx + hrx * 0.78)) + 1, face_y - 1, face_y + 1, bang_z, bang_z + 2, C["hair_base"])
    for bx in (int(round(cx - 4)), int(round(cx - 1)), int(round(cx + 2))):
        _fill_box(hair, bx, bx + 2, face_y - 1, face_y, bang_z - 1, bang_z + 1, C["hair_base"])
    # Subtle side hair locks framing the cheeks
    _fill_box(hair, int(round(cx - hrx * 0.80)), int(round(cx - hrx * 0.58)) + 1, face_y - 1, face_y + 2, head_z0 + 1, bang_z, C["hair_dk"])
    _fill_box(hair, int(round(cx + hrx * 0.58)), int(round(cx + hrx * 0.80)) + 1, face_y - 1, face_y + 2, head_z0 + 1, bang_z, C["hair_dk"])
    # Subtle two-spot anime highlight on top-front hair
    _fill_box(hair, int(round(cx - 3)), int(round(cx - 1)), face_y + 1, face_y + 3, int(head_z1) - 1, int(head_z1), C["hair_hi"])
    _fill_box(hair, int(round(cx + 2)), int(round(cx + 4)), face_y + 1, face_y + 3, int(head_z1) - 1, int(head_z1), C["hair_hi"])
    hair[head > 0] = 0

    # Side-back ponytail / crest (bound to Ponytail bone)
    pony = parts["Ponytail"]
    px_base = cx + hrx * 0.65
    py_base = cy + hry * 0.55
    pz_base = head_z1 - 2.0
    _fill_ellipsoid(pony, px_base, py_base, pz_base, 1.8, 1.8, 1.8, C["accent"])
    _fill_ellipsoid(pony, px_base + 1.8, py_base + 1.8, pz_base + 0.6, 2.3, 2.5, 2.4, C["hair_base"], overwrite=False)
    _fill_ellipsoid(pony, px_base + 2.4, py_base + 2.8, pz_base - 1.6, 2.0, 2.2, 2.5, C["hair_dk"], overwrite=False)
    pony[(head > 0) | (hair > 0)] = 0

    # 7. WEAPON & OFFHAND GEOMETRY (Tailored to weapon_style!)
    wlen = int(p["weapon_len"])
    gx_r, gy_r, gz_r = hand_centers["R"]
    gx_l, gy_l, gz_l = hand_centers["L"]

    if weapon_style == "sword_slash":
        wpn = parts["Weapon"]
        wpn[gx_r, gy_r, gz_r] = C["leather"]
        for ox, oy, oz in [(0, 0, 0), (-1, 1, 0), (1, -1, 0), (0, 0, 1), (-1, 1, 1), (1, -1, 1)]:
            _fill_box(wpn, gx_r - 1 + ox, gx_r + ox, gy_r - 1 + oy, gy_r + oy, gz_r + oz, gz_r + oz + 1, C["gold"])
        for step in range(1, wlen + 1):
            bx = gx_r - 1 - int(step * 0.85)
            by = gy_r - 1 - step
            bz = gz_r - (step // 3)
            _fill_box(wpn, bx, bx + 1, by, by + 1, bz, bz + 1, C["cloth"])
            _fill_box(wpn, bx, bx + 1, by, by + 1, bz - 1, bz, C["metal_hi"])
            if step < wlen:
                _fill_box(wpn, bx + 1, bx + 2, by, by + 1, bz - 1, bz, C["metal_dk"])

    elif weapon_style == "sword_shield":
        # Warhammer in Right Hand (Weapon -> Weapon_Attach)
        wpn = parts["Weapon"]
        for step in range(0, max(5, wlen - 2)):
            wx = gx_r - int(step * 0.7)
            wy = gy_r - step
            wz = gz_r - (step // 4)
            _fill_box(wpn, wx, wx + 1, wy, wy + 1, wz, wz + 2, C["leather"])
        hx = gx_r - int((wlen - 2) * 0.7)
        hy = gy_r - (wlen - 2)
        hz = gz_r - ((wlen - 2) // 4)
        _fill_box(wpn, hx - 2, hx + 2, hy - 2, hy + 2, hz - 2, hz + 3, C["metal_dk"])
        _fill_box(wpn, hx - 2, hx + 2, hy - 2, hy + 2, hz + 2, hz + 3, C["metal_hi"])
        _fill_box(wpn, hx - 2, hx - 1, hy - 2, hy + 1, hz - 1, hz + 2, C["gold"])

        # Heater Shield in Left Hand (Shield -> Offhand_Attach)
        sh = parts["Shield"]
        sh_h = max(8, int(wlen * 1.0))
        z_bot = max(2, gz_l - sh_h // 3)
        z_top = z_bot + sh_h
        for x in range(gx_l + 1, gx_l + 4):
            for y in range(gy_l - 3, gy_l + 3):
                for z in range(z_bot, z_top):
                    if z == z_bot and (y == gy_l - 3 or y == gy_l + 2):
                        continue
                    is_rim = (y in (gy_l - 3, gy_l + 2) or z in (z_bot, z_top - 1))
                    if is_rim:
                        _fill_box(sh, x, x + 1, y, y + 1, z, z + 1, C["metal_hi"])
                    elif x == gx_l + 3 and y in (gy_l - 1, gy_l) and z in range(z_bot + sh_h // 3, z_bot + 2 * sh_h // 3):
                        _fill_box(sh, x, x + 1, y, y + 1, z, z + 1, C["gold"])
                    else:
                        _fill_box(sh, x, x + 1, y, y + 1, z, z + 1, C["accent"])

    elif weapon_style == "spear_thrust":
        # Long horizontal-forward spear in Right Hand (-Y forward, +Y shaft tail)
        # Designed so horizontal thrust drives the gleaming spearhead straight into -Y!
        wpn = parts["Weapon"]
        shaft_back = max(4, wlen // 2)
        shaft_fwd = max(8, int(wlen * 1.15))
        for dy in range(-shaft_fwd, shaft_back + 1):
            sy = gy_r + dy
            sz = gz_r
            if 1 <= sy < S - 1:
                if dy <= -shaft_fwd + 3:
                    # Gleaming steel spearhead pointing straight forward (-Y)!
                    _fill_box(wpn, gx_r, gx_r + 1, sy, sy + 1, sz, sz + 1, C["cloth"])
                    if dy > -shaft_fwd:
                        _fill_box(wpn, gx_r - 1, gx_r + 2, sy, sy + 1, sz, sz + 1, C["metal_hi"])
                        _fill_box(wpn, gx_r, gx_r + 1, sy, sy + 1, sz - 1, sz + 2, C["metal_dk"])
                elif dy == -shaft_fwd + 4:
                    _fill_box(wpn, gx_r - 1, gx_r + 2, sy, sy + 1, sz - 1, sz + 2, C["accent"])  # tassel collar
                else:
                    _fill_box(wpn, gx_r, gx_r + 1, sy, sy + 1, sz, sz + 1, C["leather"])

    elif weapon_style == "bow_shoot":
        # Curved Recurve Bow in Left Hand (Weapon -> Offhand_Attach), vertical (±Z), convex toward -Y!
        # Works naturally in Idle/Walk AND aligns vertically toward target (-Y) during Attack full-draw!
        wpn = parts["Weapon"]
        bow_half = max(5, int(wlen * 0.65))
        bx = gx_l + 1
        for dz in range(-bow_half, bow_half + 1):
            frac = abs(dz) / max(1.0, float(bow_half))
            # Curve sweeps back (+Y) at the tips, convex forward (-Y) at the grip
            by_limb = gy_l - 2 + int(round(3.2 * (frac ** 1.7)))
            bz = gz_l + dz
            if 1 <= bz < S - 1 and 1 <= by_limb < S - 1:
                col = C["gold"] if abs(dz) <= 1 else (C["leather"] if frac < 0.82 else C["cloth"])
                _fill_box(wpn, bx, bx + 1, by_limb, by_limb + 2, bz, bz + 1, col)
            # Crisp bowstring connecting tips along +Y back edge
            by_str = gy_l + 1
            if abs(dz) < bow_half and 1 <= bz < S - 1 and 1 <= by_str < S - 1:
                _fill_box(wpn, bx, bx + 1, by_str, by_str + 1, bz, bz + 1, C["cloth"])

        # Drawn Arrow gripped in Right Hand (Arrow -> Weapon_Attach), pointing straight forward (-Y)!
        arr = parts["Arrow"]
        arr_len = max(7, int(wlen * 0.85))
        for step in range(-1, arr_len):
            ay = gy_r - step
            if 1 <= ay < S - 1:
                if step == arr_len - 1:
                    _fill_box(arr, gx_r, gx_r + 1, ay, ay + 1, gz_r, gz_r + 1, C["metal_hi"])  # arrowhead
                elif step <= 0:
                    _fill_box(arr, gx_r, gx_r + 1, ay, ay + 1, gz_r, gz_r + 2, C["gold"])  # fletching
                else:
                    _fill_box(arr, gx_r, gx_r + 1, ay, ay + 1, gz_r, gz_r + 1, C["leather"])

        # Back Quiver strapped to Torso/Chest (Quiver -> Chest)
        qv = parts["Quiver"]
        qy = int(round(cy + p["torso_ry"] + 1.0))
        _fill_box(qv, int(cx) - 2, int(cx) + 1, qy, qy + 2, tor_z0, tor_z1, C["leather"])
        _fill_box(qv, int(cx) - 2, int(cx) + 1, qy, qy + 2, tor_z1, tor_z1 + 2, C["gold"])

    elif weapon_style == "staff_cast":
        # Tall Arcane Staff angling forward-upward (-Y, +Z) so glowing crystal rises clearly in front of shoulder!
        wpn = parts["Weapon"]
        sx = max(3, gx_r - 2)
        for step in range(-3, max(12, int(wlen * 1.35))):
            sy = max(3, min(S - 3, gy_r - 2 - (step // 2)))
            sz = max(1, min(S - 5, gz_r + step))
            _fill_box(wpn, sx, sx + 1, sy, sy + 1, sz, sz + 1, C["leather"])
        tip_step = max(12, int(wlen * 1.35))
        ty = max(4, min(S - 4, gy_r - 2 - (tip_step // 2)))
        tz = max(4, min(S - 5, gz_r + tip_step))
        # Ornate golden crescent & luminous cyan arcane crystal orb at staff head!
        _fill_box(wpn, sx - 1, sx + 2, ty - 1, ty + 2, tz - 1, tz, C["gold"])
        _fill_box(wpn, sx - 1, sx + 2, ty - 1, ty + 2, tz, tz + 3, C["metal_hi"])
        _fill_box(wpn, sx, sx + 1, ty, ty + 1, tz + 1, tz + 2, C["cloth"])
        _fill_box(wpn, sx - 2, sx - 1, ty, ty + 1, tz, tz + 2, C["gold"])
        _fill_box(wpn, sx + 2, sx + 3, ty, ty + 1, tz, tz + 2, C["gold"])

    return parts, pal


def run_lineup_capture(
    glbs: List[Path],
    out_png: Path,
    title: str,
    subtitle: str,
    clip: int = 0,
    anim_frac: float = 0.0,
    cam_yaw: float = 35.0,
    cam_pitch: float = 28.0,
    model_yaw: float = 0.0,
    spacing: float = 2.0,
    ortho: float = 0.0,
    preserve_scale: bool = False,
) -> None:
    cmd = [
        str(VIEWER_EXE),
        "--root", str(PROJECT_ROOT),
        "--lineup", ",".join(str(p) for p in glbs),
        "--out", str(out_png),
        "--title", title,
        "--subtitle", subtitle,
        "--clip", str(clip),
        "--anim-frac", f"{anim_frac:.3f}",
        "--cam-yaw", f"{cam_yaw:.1f}",
        "--cam-pitch", f"{cam_pitch:.1f}",
        "--model-yaw", f"{model_yaw:.1f}",
        "--spacing", f"{spacing:.2f}",
    ]
    if ortho > 0.0:
        cmd += ["--ortho", f"{ortho:.2f}"]
    if preserve_scale:
        cmd.append("--preserve-scale")
    res = subprocess.run(cmd, capture_output=True, text=True)
    if res.returncode != 0:
        raise RuntimeError(f"quarter_viewer failed:\n{res.stdout}\n{res.stderr}")
    print(res.stdout.strip())


def main() -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    vox_dir = OUT_DIR / "vox"
    glb_dir = OUT_DIR / "glb"
    ren_dir = OUT_DIR / "renders"
    for d in (vox_dir, glb_dir, ren_dir):
        d.mkdir(parents=True, exist_ok=True)

    summary: List[Dict[str, Any]] = []

    # 1. Multi-Proportion Trio: 2.0h vs 2.5h vs 3.0h (same knight design, same rig system!)
    prop_specs = [
        ("knight_2_0h", "2.0h", "sword_slash", "knight", 1.25),
        ("knight_2_5h", "2.5h", "sword_slash", "knight", 1.48),
        ("knight_3_0h", "3.0h", "sword_slash", "knight", 1.72),
    ]
    prop_glbs: List[Path] = []
    for uid, prof, wstyle, pal_name, h_m in prop_specs:
        parts, pal = build_parametric_humanoid(prof, wstyle, pal_name)
        vox_p = vox_dir / f"{uid}.vox"
        glb_p = glb_dir / f"{uid}.glb"
        m = export_rigged_humanoid(uid, parts, pal, prof, wstyle, vox_p, glb_p, target_height=h_m)
        summary.append(m)
        prop_glbs.append(glb_p)
        print(
            f"[PROP] {uid}: {prof} | tris={m['triangles']} | bones={len(m['bone_pivots'])} | "
            f"DC={m['draw_calls']} | khronos={m['khronos_errors']}e/{m['khronos_warnings']}w"
        )

    # 2. Five Weapon Archetypes (all on crisp 2.5h proportions!)
    weapon_specs = [
        ("w_sword",  "2.5h", "sword_slash",  "knight"),
        ("w_shield", "2.5h", "sword_shield", "guardian"),
        ("w_spear",  "2.5h", "spear_thrust", "lancer"),
        ("w_bow",    "2.5h", "bow_shoot",    "archer"),
        ("w_staff",  "2.5h", "staff_cast",   "mage"),
    ]
    weapon_glbs: List[Path] = []
    for uid, prof, wstyle, pal_name in weapon_specs:
        parts, pal = build_parametric_humanoid(prof, wstyle, pal_name)
        vox_p = vox_dir / f"{uid}.vox"
        glb_p = glb_dir / f"{uid}.glb"
        m = export_rigged_humanoid(uid, parts, pal, prof, wstyle, vox_p, glb_p, target_height=1.48)
        summary.append(m)
        weapon_glbs.append(glb_p)
        print(
            f"[WPN ] {uid}: {wstyle} | tris={m['triangles']} | bones={len(m['bone_pivots'])} | "
            f"DC={m['draw_calls']} | khronos={m['khronos_errors']}e/{m['khronos_warnings']}w"
        )

    # Verify zero Khronos errors across all 8 models
    for m in summary:
        if m["khronos_errors"] != 0 or m["khronos_warnings"] != 0:
            raise RuntimeError(f"Khronos validation failed for {m['unit_id']}: {m}")

    # 3. C++ Quarter-View Captures!
    run_lineup_capture(
        prop_glbs,
        ren_dir / "01_proportions_2h_25h_3h_idle.png",
        title="Multi-Proportion Pipeline: 2.0-Head | 2.5-Head | 3.0-Head",
        subtitle="Auto-fitted 22-bone skeleton | Relative real height (1.25m / 1.48m / 1.72m) | Idle",
        clip=0, anim_frac=0.0, cam_yaw=32.0, cam_pitch=24.0, spacing=1.65, ortho=3.2, preserve_scale=True,
    )
    run_lineup_capture(
        prop_glbs,
        ren_dir / "02_proportions_2h_25h_3h_walk.png",
        title="Multi-Proportion Shared Walk Cycle: 2.0h | 2.5h | 3.0h",
        subtitle="Same humanoid clips + auto-scaled Pelvis bounce | Zero rig drift",
        clip=1, anim_frac=0.25, cam_yaw=38.0, cam_pitch=24.0, spacing=1.65, ortho=3.2, preserve_scale=True,
    )
    run_lineup_capture(
        weapon_glbs,
        ren_dir / "03_weapons_5styles_idle.png",
        title="5 Weapon Archetypes (2.5-Head): Idle Stances",
        subtitle="Sword | Shield+Hammer | Spear | Bow+Arrow+Quiver | Staff (22 bones, 1 DrawCall each)",
        clip=0, anim_frac=0.0, cam_yaw=32.0, cam_pitch=25.0, spacing=1.75, ortho=4.8, preserve_scale=True,
    )
    run_lineup_capture(
        weapon_glbs,
        ren_dir / "04_weapons_5styles_attack_peak.png",
        title="5 Weapon Archetypes (2.5-Head): Attack Peak Poses",
        subtitle="Slash | Guard+Smash | Forward Thrust | Bow Full-Draw Aim | Arcane Cast",
        clip=2, anim_frac=0.50, cam_yaw=34.0, cam_pitch=25.0, spacing=1.75, ortho=4.8, preserve_scale=True,
    )
    # Close-up of Bow & Spear Attack Peak from an angled quarter view to inspect orientation rigorously!
    run_lineup_capture(
        [weapon_glbs[2], weapon_glbs[3]],
        ren_dir / "05_spear_thrust_and_bow_draw_closeup.png",
        title="Close-Up Inspection: Spear Forward Thrust & Bow Full-Draw",
        subtitle="Clip 2 (Attack @ 50%) | Verifying spear axis, bow verticality, draw hand & arrow alignment",
        clip=2, anim_frac=0.50, cam_yaw=42.0, cam_pitch=22.0, spacing=2.1, ortho=2.6, preserve_scale=True,
    )

    (OUT_DIR / "showcase_v2_summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    print(f"\n[DONE] Generated & verified {len(summary)} GLBs -> {OUT_DIR}")


if __name__ == "__main__":
    main()
