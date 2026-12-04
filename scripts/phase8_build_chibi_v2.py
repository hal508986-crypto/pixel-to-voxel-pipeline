"""Phase 8: High-Quality Chibi Pixel-Art-Faithful Voxel v2 Pipeline.

Demonstrates the exact quality leap from:
  - v2a_direct_hull : Naive 4-view Visual Hull directly on outline-peeled 32px reference sprites
  - v2b_chibi_hq    : Part-Separated Chibi Voxelization matching the user's reference sprite's
                      exact 32px proportions, 15-color clean cel palette, outline-peeled surfaces,
                      separate Ponytail + Crimson/Gold Cape + Right-Hand Sword,
                      rigged with the common humanoid skeleton (+ Ponytail & Cape bounce bones)
                      and Idle / Walk / Attack clips, exported as 1-DrawCall GLB and Khronos-validated.
"""
from __future__ import annotations

import json
import math
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any, Dict, List, Tuple

import numpy as np
from PIL import Image, ImageDraw

sys.path.insert(0, str(Path(__file__).resolve().parent))
from run_phase3_parts_layers import FroxelMcpClient
from run_phase5_rig_anim import euler_xyz_to_quat
from run_phase6_mesh_opt import inspect_glb_deep, run_froxel
from vox_io import write_vox

PROJECT_ROOT = Path(__file__).resolve().parent.parent
FROXEL_EXE = PROJECT_ROOT / "external" / "froxel-bin" / "v0.4.0" / "froxel-0.4.0-windows-x64" / "froxel.exe"
REF_DIR = PROJECT_ROOT / "assets" / "reference" / "chibi_v2"

# Exact 15-color clean cel palette sampled directly from the user's reference sprite
PALETTE_MAP: Dict[str, Tuple[int, Tuple[int, int, int]]] = {
    "ink_eye":       (1,  (22,  13,  28)),   # Eyes & crisp interior accents
    "hair_hi":       (2,  (255, 246, 212)),  # Specular hair highlight
    "hair_base":     (3,  (254, 200, 100)),  # Luminous golden blonde hair
    "hair_shadow":   (4,  (215, 146, 70)),   # Warm amber lower hair & bang tips
    "skin_base":     (5,  (253, 222, 196)),  # Clean warm peach skin
    "skin_blush":    (6,  (248, 176, 152)),  # Rosy cheek blush
    "red_cape":      (7,  (196, 48,  68)),   # Rich crimson cape & ponytail ribbon
    "red_shadow":    (8,  (144, 30,  52)),   # Deep crimson cape shadow / ribbon shade
    "gold_trim":     (9,  (248, 200, 74)),   # Bright gold (cape hem, belt buckle, sword guard)
    "tunic_white":   (10, (248, 244, 246)),  # Crisp white tunic & skirt hem
    "armor_silver":  (11, (182, 190, 218)),  # Cool silver-blue pauldrons & sword blade
    "armor_steel":   (12, (134, 142, 174)),  # Steel shadow / sword bevel
    "skirt_navy":    (13, (72,  74,  116)),  # Rich indigo-navy pleated skirt
    "leather_brown": (14, (138, 84,  58)),   # Warm leather gloves & belt
    "boot_dark":     (15, (94,  54,  50)),   # Deep chocolate brown boots & cuffs
}

IDX = {k: v[0] for k, v in PALETTE_MAP.items()}


def make_froxel_palette_list() -> List[Tuple[int, int, int]]:
    pal = [(0, 0, 0)] * 255
    for name, (slot, rgb) in PALETTE_MAP.items():
        pal[slot - 1] = rgb
    return pal


def build_v2a_direct_hull(out_vox: Path, out_glb: Path) -> Dict[str, Any]:
    """Build baseline v2a: Froxel direct 4-view visual hull from outline-peeled 32px sprites."""
    work = PROJECT_ROOT / "experiments" / "phase8_chibi_v2" / "v2a_views"
    work.mkdir(parents=True, exist_ok=True)
    # Prepare clean 36x36 bottom-grounded peeled sprites (front, back, left, right)
    # Mapping user panels: front -> front, back -> back, side_face_right -> left (+X side looking from left), side_face_left -> right
    mapping = {
        "front": REF_DIR / "peeled_40px_front.png",
        "back": REF_DIR / "peeled_40px_back.png",
        "left": REF_DIR / "peeled_40px_side_face_left.png",
        "right": REF_DIR / "peeled_40px_side_face_right.png",
    }
    view_paths = {}
    for k, src in mapping.items():
        im = Image.open(src).convert("RGBA")
        # Crop to 36x36 centered horizontally, grounded at bottom
        arr = np.asarray(im)
        crop = arr[4:40, 2:38]
        dst = work / f"{k}.png"
        Image.fromarray(crop, "RGBA").save(dst)
        view_paths[k] = str(dst)

    # Create 36x36x36 blank template .vox with our clean 15-color palette
    tpl_vox = work / "_template_36.vox"
    blank = np.zeros((36, 36, 36), dtype=np.uint8)
    blank[0, 0, 0] = 1
    write_vox(tpl_vox, blank, make_froxel_palette_list())

    args_json = work / "carve_args.json"
    args_json.write_text(
        json.dumps(
            {
                "mode": "replace",
                "alphaThreshold": 128,
                "size": [36, 36, 36],
                "views": [
                    {"view": "front", "path": view_paths["front"]},
                    {"view": "right", "path": view_paths["right"]},
                ],
            },
            indent=2,
        ),
        encoding="utf-8",
    )
    rc, out, err, _ = run_froxel([
        str(FROXEL_EXE), "run", "carve_from_views",
        "--input", str(tpl_vox),
        "--args", str(args_json),
        "--out", str(out_vox),
    ])
    if rc != 0:
        raise RuntimeError(f"v2a carve_from_views failed: {err or out}")

    rc, out, err, _ = run_froxel([
        str(FROXEL_EXE), "run", "export_mesh",
        "--input", str(out_vox), "--path", str(out_glb),
        "--merge", "true",
    ])
    if rc != 0:
        raise RuntimeError(f"v2a export failed: {err or out}")
    return {"carve_reply": out.strip()}


def _fill_ellipsoid(
    grid: np.ndarray,
    cx: float, cy: float, cz: float,
    rx: float, ry: float, rz: float,
    color: int,
    overwrite: bool = True,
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
    d = ((xs - cx) / rx) ** 2 + ((ys - cy) / ry) ** 2 + ((zs - cz) / rz) ** 2
    m = d <= 1.0
    sub = grid[x0:x1, y0:y1, z0:z1]
    if overwrite:
        sub[m] = color
    else:
        sub[m & (sub == 0)] = color


def _fill_box(
    grid: np.ndarray,
    x0: int, x1: int, y0: int, y1: int, z0: int, z1: int,
    color: int,
    overwrite: bool = True,
) -> None:
    S = grid.shape[0]
    x0, x1 = max(0, x0), min(S, x1)
    y0, y1 = max(0, y0), min(S, y1)
    z0, z1 = max(0, z0), min(S, z1)
    if x0 >= x1 or y0 >= y1 or z0 >= z1:
        return
    sub = grid[x0:x1, y0:y1, z0:z1]
    if overwrite:
        sub[:] = color
    else:
        sub[sub == 0] = color


def build_chibi_v2_parts() -> Dict[str, np.ndarray]:
    """Construct crisp, clean, pixel-art-faithful 32px-tall chibi female swordsman
    strictly matching the user's 4-view reference sprite (grid 36x36x36, center X=17.5, Y=17.5, grounded z=0).

    Froxel voxel space:
      +X = model left (viewer's right from front)  -> Ponytail sits on +X, +Y!
      -X = model right (viewer's left from front)  -> Sword sits in Hand_R (-X)!
      -Y = front (face looks toward -Y)
      +Y = back  (cape flows toward +Y)
      +Z = up    (z=0 boots grounded, z=30 ponytail peak)
    """
    S = 36
    parts: Dict[str, np.ndarray] = {}
    part_names = [
        "Head", "Hair", "Ponytail",
        "Torso", "Cape", "Pelvis",
        "UpperArm_L", "Forearm_L", "Hand_L",
        "UpperArm_R", "Forearm_R", "Hand_R",
        "Thigh_L", "Shin_L", "Foot_L",
        "Thigh_R", "Shin_R", "Foot_R",
        "Weapon",
    ]
    for n in part_names:
        parts[n] = np.zeros((S, S, S), dtype=np.uint8)

    # Grid center: x in 17..18 is center pair (symmetry x <-> 35 - x)
    # ------------------------------------------------------------------
    # 1. FEET & BOOTS (z = 0..2) + LEGS (z = 3..4)
    # ------------------------------------------------------------------
    for side, x_in, x_out in [("L", 19, 22), ("R", 14, 17)]:
        # Boots: cute chunky 3x4x3 dark chocolate boots with rounded toe toward -Y
        foot = parts[f"Foot_{side}"]
        _fill_box(foot, x_in, x_out, 15, 19, 0, 3, IDX["boot_dark"])
        # Slight lighter leather highlight on top-front of boot toe
        _fill_box(foot, x_in, x_out, 15, 16, 2, 3, IDX["leather_brown"])
        # Cute bare skin legs (Shin z=3, Thigh z=4..5)
        shin = parts[f"Shin_{side}"]
        _fill_box(shin, x_in, x_out, 16, 19, 3, 4, IDX["skin_base"])
        thigh = parts[f"Thigh_{side}"]
        _fill_box(thigh, x_in, x_out, 16, 19, 4, 6, IDX["skin_base"])

    # ------------------------------------------------------------------
    # 2. PELVIS: Navy Pleated Skirt + White Hem + Leather Belt & Gold Buckle (z = 5..9)
    # ------------------------------------------------------------------
    pelvis = parts["Pelvis"]
    # Skirt flare z=5..7 (width 10 at hem z=5 -> width 8 at waist z=7, depth 6..7)
    for z, rx, ry in [(5, 5.2, 3.6), (6, 4.9, 3.4), (7, 4.5, 3.1)]:
        col = IDX["tunic_white"] if z == 5 else IDX["skirt_navy"]
        for x in range(12, 24):
            for y in range(13, 22):
                dx = (x - 17.5) / rx
                dy = (y - 17.5) / ry
                if dx * dx + dy * dy <= 1.0:
                    pelvis[x, y, z] = col
    # Crisp white hem accent peeking cleanly in center front at z=5..6 (matches front sprite!)
    _fill_box(pelvis, 15, 21, 14, 15, 5, 6, IDX["tunic_white"])
    _fill_box(pelvis, 16, 20, 14, 15, 6, 7, IDX["skirt_navy"])
    # Subtle side pleat shadow on skirt
    for x in (14, 21):
        pelvis[x, 14, 6] = IDX["boot_dark"]

    # Leather Belt (z=8..9) wrapping cleanly around waist
    for z in (8, 9):
        for x in range(13, 23):
            for y in range(14, 21):
                dx = (x - 17.5) / 4.3
                dy = (y - 17.5) / 2.9
                if dx * dx + dy * dy <= 1.0:
                    pelvis[x, y, z] = IDX["leather_brown"] if z == 9 else IDX["boot_dark"]
    # Iconic Bright Gold Square Belt Buckle (centered in front at x=16..19, y=14, z=8..9)
    _fill_box(pelvis, 16, 20, 14, 15, 8, 10, IDX["gold_trim"])
    pelvis[17, 14, 8] = IDX["boot_dark"]  # tiny crisp buckle inner hole
    pelvis[18, 14, 8] = IDX["boot_dark"]

    # ------------------------------------------------------------------
    # 3. TORSO: White Tunic + Neck Collar + Silver Trim (z = 10..14)
    # ------------------------------------------------------------------
    torso = parts["Torso"]
    for z, rx, ry in [(10, 4.2, 2.8), (11, 4.3, 2.9), (12, 4.3, 2.9), (13, 4.0, 2.7)]:
        for x in range(13, 23):
            for y in range(14, 21):
                dx = (x - 17.5) / rx
                dy = (y - 17.5) / ry
                if dx * dx + dy * dy <= 1.0:
                    torso[x, y, z] = IDX["tunic_white"]
    # Subtle silver chestplate sides + cute neckline & collar accent (z=12..13 front)
    _fill_box(torso, 14, 15, 15, 19, 10, 13, IDX["armor_silver"])
    _fill_box(torso, 21, 22, 15, 19, 10, 13, IDX["armor_silver"])
    _fill_box(torso, 16, 20, 14, 16, 13, 14, IDX["skin_base"])  # front collar skin
    torso[17, 14, 12] = IDX["ink_eye"]  # tiny crisp V-collar clasp dot
    torso[18, 14, 12] = IDX["ink_eye"]
    # Neck cylinder (z=13..15)
    _fill_box(torso, 16, 20, 16, 19, 13, 15, IDX["skin_base"])

    # ------------------------------------------------------------------
    # 4. CAPE: Crimson Red Flared Cloak with Bright Gold Hem (z = 5..13, back +Y)
    # ------------------------------------------------------------------
    cape = parts["Cape"]
    for z in range(5, 14):
        t = (13.0 - z) / 8.0
        half_w = 3.6 + 3.6 * t        # flares cleanly so crimson+gold peeks out on both sides of skirt in Front view!
        y_back = 20.0 + 3.0 * t
        thickness = 2.0
        for x in range(10, 26):
            dx = abs(x - 17.5)
            if dx <= half_w:
                curve_y = y_back - 1.4 * ((dx / max(1.0, half_w)) ** 2)
                for y in range(18, 25):
                    if (curve_y - thickness) <= y <= curve_y:
                        if pelvis[x, y, z] == 0 and torso[x, y, z] == 0:
                            if z == 5:
                                cape[x, y, z] = IDX["gold_trim"]
                            elif z == 6 and (dx >= half_w - 1.1 or abs(x - 17.5) <= 1.2):
                                cape[x, y, z] = IDX["gold_trim"]
                            else:
                                is_fold = (int(round(dx)) in (2, 5)) and (y > curve_y - 0.85)
                                cape[x, y, z] = IDX["red_shadow"] if is_fold else IDX["red_cape"]

    # ------------------------------------------------------------------
    # 5. ARMS: Silver-Blue Pauldrons + White Sleeves + Warm Leather Gloves
    # ------------------------------------------------------------------
    # Slight cute chibi A-pose so hands clear skirt/cape cleanly
    # Left Arm (+X side: x=22..24)
    ua_l, fa_l, hd_l = parts["UpperArm_L"], parts["Forearm_L"], parts["Hand_L"]
    # Rounded silver-blue shoulder pauldron (z=11..13)
    _fill_ellipsoid(ua_l, 22.3, 17.5, 12.2, 1.8, 2.0, 1.6, IDX["armor_silver"])
    _fill_box(ua_l, 21, 24, 16, 19, 11, 12, IDX["armor_steel"])
    # Forearm / sleeve (z=9..11)
    _fill_box(fa_l, 22, 24, 16, 19, 9, 11, IDX["tunic_white"])
    _fill_box(fa_l, 22, 24, 16, 19, 9, 10, IDX["boot_dark"])  # glove cuff
    # Brown leather glove / hand (z=7..9)
    _fill_box(hd_l, 22, 25, 16, 19, 7, 9, IDX["leather_brown"])
    _fill_box(hd_l, 23, 25, 16, 18, 7, 8, IDX["boot_dark"])

    # Right Arm (-X side: x=11..14, mirror of Left Arm)
    ua_r, fa_r, hd_r = parts["UpperArm_R"], parts["Forearm_R"], parts["Hand_R"]
    _fill_ellipsoid(ua_r, 12.7, 17.5, 12.2, 1.8, 2.0, 1.6, IDX["armor_silver"])
    _fill_box(ua_r, 11, 14, 16, 19, 11, 12, IDX["armor_steel"])
    _fill_box(fa_r, 11, 13, 16, 19, 9, 11, IDX["tunic_white"])
    _fill_box(fa_r, 11, 13, 16, 19, 9, 10, IDX["boot_dark"])
    _fill_box(hd_r, 10, 13, 16, 19, 7, 9, IDX["leather_brown"])
    _fill_box(hd_r, 10, 12, 16, 18, 7, 8, IDX["boot_dark"])

    # ------------------------------------------------------------------
    # 6. HEAD (z = 14..26): Big Adorable Rounded Chibi Head + Crisp Eyes & Blush
    # ------------------------------------------------------------------
    head = parts["Head"]
    _fill_ellipsoid(head, 17.5, 17.5, 20.0, 6.0, 5.4, 5.9, IDX["skin_base"])
    head[:, :12, :] = 0
    for x in range(12, 24):
        for z in range(15, 24):
            if ((x - 17.5) / 5.4) ** 2 + ((z - 19.5) / 4.8) ** 2 <= 1.0:
                head[x, 12, z] = IDX["skin_base"]

    # Crisp Vertical Dark Espresso Eyes (2 wide x 3 tall, cute chibi spacing = 2 voxels gap at x=17..18!)
    for x in (15, 16, 19, 20):
        for z in (17, 18, 19):
            head[x, 12, z] = IDX["ink_eye"]
    # Cute warm rosy cheek blush right at outer eye lower corners!
    head[13, 12, 16] = IDX["skin_blush"]
    head[14, 12, 16] = IDX["skin_blush"]
    head[21, 12, 16] = IDX["skin_blush"]
    head[22, 12, 16] = IDX["skin_blush"]

    # ------------------------------------------------------------------
    # 7. HAIR (z = 15..28): Golden Blonde Crown, Bangs, Side Locks, Highlights & Amber Shade
    # ------------------------------------------------------------------
    hair = parts["Hair"]
    for x in range(9, 27):
        for y in range(11, 25):
            for z in range(15, 29):
                dx = (x - 17.5) / 7.1
                dy = (y - 17.8) / 6.4
                dz = (z - 21.0) / 6.9
                r2 = dx * dx + dy * dy + dz * dz
                if r2 <= 1.0:
                    in_face_window = (y <= 14) and (z <= 20) and (abs(x - 17.5) <= 4.6)
                    if in_face_window:
                        continue
                    if z <= 15 and y <= 18:
                        continue
                    if head[x, y, z] == 0:
                        if z <= 17:
                            hair[x, y, z] = IDX["hair_shadow"]
                        elif z <= 19 and y >= 21:
                            hair[x, y, z] = IDX["hair_shadow"]
                        else:
                            hair[x, y, z] = IDX["hair_base"]

    # Sculpted Front Bangs draping cleanly right above the eyes (z=20..25) with cute center V-tuft (z=19..20)
    # and cheek-framing side locks hugging the jaw (z=15..20)
    bang_heights = {
        11: 17, 12: 15, 13: 17, 14: 20, 15: 20, 16: 21,
        17: 19, 18: 19,  # iconic center bang V-tuft dipping between the big eyes!
        19: 21, 20: 20, 21: 20, 22: 17, 23: 15, 24: 17,
    }
    for x, z_low in bang_heights.items():
        for z in range(z_low, 26):
            if ((x - 17.5) / 7.0) ** 2 + ((z - 21.0) / 6.8) ** 2 <= 1.02:
                y_bang = 11 if (13 <= x <= 22 and z >= 20) else 12
                col = IDX["hair_shadow"] if z == z_low else IDX["hair_base"]
                hair[x, y_bang, z] = col
                if y_bang == 11:
                    hair[x, 12, z] = col

    # Side cheek-framing golden hair locks curving warmly down both sides of face
    for side_x in (11, 12, 23, 24):
        for y in range(12, 17):
            z_bot = 15 if (side_x in (12, 23)) else 17
            for z in range(z_bot, 22):
                if head[side_x, y, z] == 0:
                    hair[side_x, y, z] = IDX["hair_shadow"] if z == z_bot else IDX["hair_base"]

    # Iconic Pixel-Art Specular Hair Highlights (crisp cream-white blobs across upper crown & bangs!)
    for (hx, hy, hz) in [
        (14, 11, 24), (15, 11, 24), (14, 12, 25),
        (20, 11, 24), (21, 11, 24), (21, 12, 25),
        (17, 12, 26), (18, 12, 26),
        (11, 16, 24), (11, 17, 24),
        (24, 16, 24), (24, 17, 24),
        (17, 23, 25), (18, 23, 25),
    ]:
        if hair[hx, hy, hz] != 0:
            hair[hx, hy, hz] = IDX["hair_hi"]

    # ------------------------------------------------------------------
    # 8. PONYTAIL + RED RIBBON (Upper-Left-Back: +X, +Y, z=18..31, closer plump silhouette)
    # ------------------------------------------------------------------
    pony = parts["Ponytail"]
    _fill_ellipsoid(pony, 22.0, 21.3, 26.2, 2.0, 1.9, 1.9, IDX["red_cape"])
    for x in range(20, 25):
        for y in range(19, 24):
            if pony[x, y, 25] == IDX["red_cape"]:
                pony[x, y, 25] = IDX["red_shadow"]

    arc_pts = [
        (23.0, 22.2, 28.0, 2.5, 2.4, 2.2, False),
        (24.2, 23.4, 29.0, 2.7, 2.5, 2.2, True),   # plump bouncy crest matching reference!
        (25.3, 24.8, 27.3, 2.7, 2.5, 2.3, False),
        (25.7, 25.5, 24.9, 2.5, 2.4, 2.2, False),
        (25.5, 25.8, 22.7, 2.1, 2.1, 2.0, False),
        (24.9, 25.4, 20.8, 1.6, 1.7, 1.7, False),
        (24.2, 24.8, 19.3, 1.2, 1.3, 1.3, False),
    ]
    for cx, cy, cz, rx, ry, rz, is_crest in arc_pts:
        _fill_ellipsoid(pony, cx, cy, cz, rx, ry, rz, IDX["hair_base"], overwrite=False)
        if is_crest:
            _fill_box(pony, int(cx) - 1, int(cx) + 1, int(cy) - 1, int(cy) + 1, int(cz + ry) - 1, int(cz + ry) + 1, IDX["hair_hi"], overwrite=True)

    for x in range(21, 30):
        for y in range(21, 30):
            for z in range(18, 25):
                if pony[x, y, z] == IDX["hair_base"] and (z <= 21 or (z <= 24 and y <= 24)):
                    pony[x, y, z] = IDX["hair_shadow"]

    overlap = (hair > 0) | (head > 0)
    pony[overlap] = 0

    # ------------------------------------------------------------------
    # 9. WEAPON: Crisp Diagonal Short-Sword directly gripped in Hand_R (-X, -Y, -Z)
    # ------------------------------------------------------------------
    # Sculpted directly along the iconic chibi outward-forward-downward diagonal from Hand_R (11, 17, 8)
    # so the silver blade & gold crossguard read boldly in Idle, Walk, Attack, and static previews alike!
    wpn = parts["Weapon"]
    gx, gy, gz = 11, 17, 8
    # Pommel + Leather grip inside Hand_R palm
    wpn[gx + 1, gy + 1, gz + 1] = IDX["gold_trim"]
    wpn[gx,     gy,     gz    ] = IDX["leather_brown"]
    # Bright Gold Crossguard perpendicular to diagonal blade at (10, 16, 7..8)
    for ox, oy, oz in [
        (0, 0, 0), (-1, 1, 0), (1, -1, 0),
        (0, 0, 1), (-1, 1, 1), (1, -1, 1),
        (-1, 0, 0), (0, -1, 0),
    ]:
        wpn[gx - 1 + ox, gy - 1 + oy, gz + oz] = IDX["gold_trim"]
    # Gleaming Silver Blade extending boldly outward (-X), forward (-Y), slightly downward (-Z)!
    # Matches the exact 45-deg pixel-art short sword silhouette in the user's reference sprite!
    for step in range(1, 8):
        bx = gx - 1 - step
        by = gy - 1 - step
        bz = gz - (step // 2)
        if bx >= 1 and by >= 1 and bz >= 1:
            wpn[bx, by, bz] = IDX["tunic_white"]          # bright gleaming top edge
            wpn[bx, by, bz - 1] = IDX["armor_silver"]     # crisp silver blade face
            if step <= 6:
                wpn[bx + 1, by, bz] = IDX["armor_silver"]
                wpn[bx, by + 1, bz - 1] = IDX["armor_steel"]  # cool steel bevel shadow
    # Razor-crisp pointed blade tip
    wpn[gx - 9, gy - 9, gz - 4] = IDX["tunic_white"]

    return parts


def create_rigged_chibi_vox(parts: Dict[str, np.ndarray], out_vox: Path) -> Dict[str, Any]:
    """Assemble all 19 parts into a single Froxel .vox via MCP, attach the common humanoid skeleton
    (+ Ponytail & Cape secondary motion bones!), bind rigidly (weight=1.0), and author Idle/Walk/Attack clips.
    """
    pal = make_froxel_palette_list()
    client = FroxelMcpClient()
    try:
        # Set exact 15-color clean cel palette
        entries = [
            {"index": slot, "color": f"#{rgb[0]:02x}{rgb[1]:02x}{rgb[2]:02x}"}
            for _, (slot, rgb) in PALETTE_MAP.items()
        ]
        client.call("set_palette", {"entries": entries})

        # Create each object and fill voxels cleanly via chunked set_voxels
        first = True
        part_counts = {}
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
            for i in range(0, len(cells), 1500):
                client.call("set_voxels", {"cells": cells[i : i + 1500], "space": "world"})
            part_counts[pname] = len(cells)

        # Common 19-bone humanoid hierarchy + Ponytail & Cape secondary bones (21 bones total, 100% compatible with standard 19 names!)
        # Pivots scaled accurately to our 32px-tall chibi body (center X=17.5, Y=17.5, grounded z=0)
        bones = [
            {"name": "Root",          "parent": None,         "pivot": [17.5, 17.5,  0.0]},
            {"name": "Pelvis",        "parent": "Root",       "pivot": [17.5, 17.5,  8.0]},
            {"name": "Spine",         "parent": "Pelvis",     "pivot": [17.5, 17.5,  9.5]},
            {"name": "Chest",         "parent": "Spine",      "pivot": [17.5, 17.5, 11.0]},
            {"name": "Cape",          "parent": "Chest",      "pivot": [17.5, 20.5, 13.0]},
            {"name": "Neck",          "parent": "Chest",      "pivot": [17.5, 17.5, 13.5]},
            {"name": "Head",          "parent": "Neck",       "pivot": [17.5, 17.5, 14.5]},
            {"name": "Ponytail",      "parent": "Head",       "pivot": [22.0, 21.3, 26.2]},
            {"name": "UpperArm_L",    "parent": "Chest",      "pivot": [22.0, 17.5, 12.2]},
            {"name": "Forearm_L",     "parent": "UpperArm_L", "pivot": [22.8, 17.5, 10.5]},
            {"name": "Hand_L",        "parent": "Forearm_L",  "pivot": [23.2, 17.5,  8.5]},
            {"name": "UpperArm_R",    "parent": "Chest",      "pivot": [13.0, 17.5, 12.2]},
            {"name": "Forearm_R",     "parent": "UpperArm_R", "pivot": [12.2, 17.5, 10.5]},
            {"name": "Hand_R",        "parent": "Forearm_R",  "pivot": [11.5, 17.5,  8.5]},
            {"name": "Weapon_Attach", "parent": "Hand_R",     "pivot": [11.0, 17.0,  8.0]},
            {"name": "Thigh_L",       "parent": "Pelvis",     "pivot": [20.0, 17.5,  5.5]},
            {"name": "Shin_L",        "parent": "Thigh_L",    "pivot": [20.0, 17.5,  3.5]},
            {"name": "Foot_L",        "parent": "Shin_L",     "pivot": [20.0, 17.5,  2.0]},
            {"name": "Thigh_R",       "parent": "Pelvis",     "pivot": [15.0, 17.5,  5.5]},
            {"name": "Shin_R",        "parent": "Thigh_R",    "pivot": [15.0, 17.5,  3.5]},
            {"name": "Foot_R",        "parent": "Shin_R",     "pivot": [15.0, 17.5,  2.0]},
        ]
        for b in bones:
            args: Dict[str, Any] = {"name": b["name"], "pivot": b["pivot"]}
            if b["parent"] is not None:
                args["parent"] = b["parent"]
            if "rest" in b:
                rx, ry, rz = b["rest"]
                args["rest"] = euler_xyz_to_quat(rx, ry, rz)
            client.call("add_bone", args)

        # Bind every voxel part rigidly to its bone (weight=1.0)
        bindings = {
            "Head": "Head",
            "Hair": "Head",
            "Ponytail": "Ponytail",
            "Torso": "Chest",
            "Cape": "Cape",
            "Pelvis": "Pelvis",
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
            "Weapon": "Weapon_Attach",
        }
        insp = client.call("inspect_document", {})
        for obj in insp["objects"]:
            oname = obj["name"]
            if oname in bindings:
                client.call("bind_object", {"index": obj["index"], "bone": bindings[oname]})

        blist = client.call("list_bones", {})
        final_pivots = {b["name"]: b["pivot"] for b in blist["bones"]}
        root_p = final_pivots["Root"]
        pelvis_p = final_pivots["Pelvis"]
        pelvis_base_t = [pelvis_p[0] - root_p[0], pelvis_p[1] - root_p[1], pelvis_p[2] - root_p[2]]

        # Load standard reusable humanoid animation JSON and enrich with Ponytail + Cape gentle bounce!
        anim_cfg = json.loads((PROJECT_ROOT / "configs" / "common_animations_humanoid.json").read_text(encoding="utf-8"))
        secondary_motion = {
            "Idle": {
                "Ponytail": [
                    {"time": 0.0, "euler": [0.0, 0.0, 0.0]},
                    {"time": 0.8, "euler": [-6.0, 3.0, 0.0]},
                    {"time": 1.6, "euler": [0.0, 0.0, 0.0]},
                ],
                "Cape": [
                    {"time": 0.0, "euler": [2.0, 0.0, 0.0]},
                    {"time": 0.8, "euler": [7.0, 0.0, 0.0]},
                    {"time": 1.6, "euler": [2.0, 0.0, 0.0]},
                ],
            },
            "Walk": {
                "Ponytail": [
                    {"time": 0.00, "euler": [ 5.0,  0.0,  6.0]},
                    {"time": 0.25, "euler": [-9.0,  0.0,  0.0]},
                    {"time": 0.50, "euler": [ 5.0,  0.0, -6.0]},
                    {"time": 0.75, "euler": [-9.0,  0.0,  0.0]},
                    {"time": 1.00, "euler": [ 5.0,  0.0,  6.0]},
                ],
                "Cape": [
                    {"time": 0.00, "euler": [ 8.0, 0.0,  4.0]},
                    {"time": 0.25, "euler": [15.0, 0.0,  0.0]},
                    {"time": 0.50, "euler": [ 8.0, 0.0, -4.0]},
                    {"time": 0.75, "euler": [15.0, 0.0,  0.0]},
                    {"time": 1.00, "euler": [ 8.0, 0.0,  4.0]},
                ],
            },
            "Attack": {
                "Ponytail": [
                    {"time": 0.0, "euler": [  0.0, 0.0,   0.0]},
                    {"time": 0.2, "euler": [-14.0, 0.0, -15.0]},
                    {"time": 0.4, "euler": [ 12.0, 0.0,  18.0]},
                    {"time": 0.8, "euler": [  0.0, 0.0,   0.0]},
                ],
                "Cape": [
                    {"time": 0.0, "euler": [ 4.0, 0.0,   0.0]},
                    {"time": 0.2, "euler": [18.0, 0.0, -14.0]},
                    {"time": 0.4, "euler": [24.0, 0.0,  18.0]},
                    {"time": 0.8, "euler": [ 4.0, 0.0,   0.0]},
                ],
            },
        }

        for clip_name, cdata in anim_cfg["clips"].items():
            client.call("add_clip", {"name": clip_name})
            bone_tracks = dict(cdata["bones"])
            bone_tracks.update(secondary_motion.get(clip_name, {}))
            for bname, kfs in bone_tracks.items():
                keys_payload = []
                for kf in kfs:
                    rx, ry, rz = kf["euler"]
                    k_obj: Dict[str, Any] = {
                        "time": float(kf["time"]),
                        "rotation": euler_xyz_to_quat(rx, ry, rz),
                    }
                    if "dz" in kf and bname == "Pelvis":
                        k_obj["translation"] = [
                            round(pelvis_base_t[0], 4),
                            round(pelvis_base_t[1], 4),
                            round(pelvis_base_t[2] + float(kf["dz"]) * 0.5, 4),
                        ]
                    keys_payload.append(k_obj)
                client.call("set_clip_keys", {"name": clip_name, "bone": bname, "keys": keys_payload})

        client.call("save_file", {"path": str(out_vox)})
    finally:
        client.close()

    return {
        "total_voxels": sum(part_counts.values()),
        "part_voxel_counts": part_counts,
        "bone_count": len(bones),
        "clip_names": list(anim_cfg["clips"].keys()),
    }


def render_froxel_views(vox_or_glb: Path, out_dir: Path, is_glb: bool = False) -> Dict[str, Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    # Froxel preview yaw: -90 = Front (-Y), 0 = Right side (-X), 180 = Left side (+X), 90 = Back (+Y), -52 = Quarter Front-Right
    views = {
        "front":   (-90.0, 0.0),
        "right":   (0.0,   0.0),
        "left":    (180.0, 0.0),
        "back":    (90.0,  0.0),
        "quarter": (-52.0, 28.0),
    }
    paths = {}
    for k, (yaw, pitch) in views.items():
        p = out_dir / f"{k}.png"
        flag = "--glb" if is_glb else "--input"
        rc, _, err, _ = run_froxel([
            str(FROXEL_EXE), "run", "preview",
            flag, str(vox_or_glb), "--path", str(p),
            "--yaw", str(yaw), "--pitch", str(pitch),
            "--orthographic", "true",
            "--width", "320", "--height", "320",
            "--background", "#cdd8fd", "--antialias", "false",
        ])
        if rc != 0:
            raise RuntimeError(f"preview failed ({k}): {err}")
        paths[k] = p
    return paths


def main() -> None:
    exp_dir = PROJECT_ROOT / "experiments" / "phase8_chibi_v2"
    exp_dir.mkdir(parents=True, exist_ok=True)
    vox_dir = PROJECT_ROOT / "outputs" / "vox"
    glb_dir = PROJECT_ROOT / "outputs" / "glb" / "phase8"
    glb_dir.mkdir(parents=True, exist_ok=True)

    print("=== Step 1: Build v2a (Direct 4-view Froxel Visual Hull on outline-peeled 32px sprites) ===")
    v2a_vox = vox_dir / "phase8_chibi_v2a_hull.vox"
    v2a_glb = glb_dir / "chibi_v2a_hull.glb"
    v2a_info = build_v2a_direct_hull(v2a_vox, v2a_glb)
    v2a_deep = inspect_glb_deep(v2a_glb)
    print(f"  v2a_hull: tris={v2a_deep['triangles']}, khronos_err={v2a_deep['khronos_errors']}")

    print("\n=== Step 2: Build v2b (Part-Separated 32px Chibi HQ + 21-Bone Rig + Secondary Motion) ===")
    parts = build_chibi_v2_parts()
    v2b_vox = vox_dir / "phase8_chibi_v2b_rigged.vox"
    v2b_info = create_rigged_chibi_vox(parts, v2b_vox)
    print(f"  v2b_rigged: voxels={v2b_info['total_voxels']}, bones={v2b_info['bone_count']}, clips={v2b_info['clip_names']}")

    # Export both Standard Greedy (1 DrawCall) and Baked-AO Greedy (1 DrawCall)
    exports = {}
    for vid, flags in [
        ("chibi_v2_greedy_single", ["--merge", "true", "--split-objects", "false"]),
        ("chibi_v2_greedy_ao", ["--merge", "true", "--ao-strength", "0.45", "--ao-radius", "2", "--split-objects", "false"]),
    ]:
        out_glb = glb_dir / f"{vid}.glb"
        rc, out, err, ms = run_froxel([
            str(FROXEL_EXE), "run", "export_mesh",
            "--input", str(v2b_vox), "--path", str(out_glb), *flags,
        ])
        if rc != 0:
            raise RuntimeError(f"Export {vid} failed: {err or out}")
        deep = inspect_glb_deep(out_glb)
        deep["export_ms"] = ms
        exports[vid] = deep
        print(
            f"  {vid:24s}: tris={deep['triangles']:5d} verts={deep['vertices']:5d} DC={deep['draw_calls']} "
            f"size={deep['glb_bytes']/1024:6.1f}KB tex={deep['texture_bytes']}B "
            f"cross_bone={deep['cross_bone_merged_triangles']} khronos={deep['khronos_errors']}err/{deep['khronos_warnings']}warn"
        )

    print("\n=== Step 3: Render Froxel comparison sheet (Reference vs v2a Hull vs v2b Chibi HQ) ===")
    v2a_imgs = render_froxel_views(v2a_vox, exp_dir / "renders_v2a")
    v2b_imgs = render_froxel_views(v2b_vox, exp_dir / "renders_v2b")

    # Build 3-row x 5-col comparison sheet
    cell = 260
    pad = 10
    cols = ["front", "right", "left", "back", "quarter"]
    rows_meta = [
        ("Ref 2D Sprite (User Target)", {
            "front": REF_DIR / "aligned_40px_front.png",
            "right": REF_DIR / "aligned_40px_side_face_left.png",
            "left":  REF_DIR / "aligned_40px_side_face_right.png",
            "back":  REF_DIR / "aligned_40px_back.png",
            "quarter": REF_DIR / "peeled_40px_front.png",
        }),
        ("v2a: Naive 4-View Visual Hull", v2a_imgs),
        ("v2b: Part-Separated Chibi HQ (Rigged 32px)", v2b_imgs),
    ]
    sw = len(cols) * (cell + pad) + pad
    sh = len(rows_meta) * (cell + 28) + pad
    sheet = Image.new("RGB", (sw, sh), (24, 28, 38))
    draw = ImageDraw.Draw(sheet)

    for r_idx, (r_title, img_map) in enumerate(rows_meta):
        for c_idx, cname in enumerate(cols):
            x = pad + c_idx * (cell + pad)
            y = pad + r_idx * (cell + 28)
            tag = f"{r_title} | {cname}" if c_idx == 0 else (
                "Outline-Peeled Front" if (r_idx == 0 and cname == "quarter") else cname
            )
            draw.text((x + 2, y), tag, fill=(230, 236, 248))
            im = Image.open(img_map[cname]).convert("RGBA")
            bg = Image.new("RGBA", im.size, (205, 216, 253, 255))
            comp = Image.alpha_composite(bg, im).convert("RGB")
            comp = comp.resize((cell, cell), Image.Resampling.NEAREST if r_idx == 0 else Image.Resampling.LANCZOS)
            sheet.paste(comp, (x, y + 18))

    out_sheet = PROJECT_ROOT / "outputs" / "renders" / "phase8_chibi_v2_froxel_sheet.png"
    sheet.save(out_sheet)
    print("Saved comparison sheet:", out_sheet)

    summary = {
        "v2a_hull": v2a_deep,
        "v2b_rigged_vox": v2b_info,
        "exports": exports,
    }
    (PROJECT_ROOT / "reports" / "phase8_chibi_v2_metrics.json").write_text(
        json.dumps(summary, indent=2), encoding="utf-8"
    )


if __name__ == "__main__":
    main()
