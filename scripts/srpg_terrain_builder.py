"""SRPG Modular Voxel Terrain, Cover Props, Auto-Tile Rivers & Bridges Builder.

Generates a cohesive, game-ready modular SRPG terrain pack (default 24x12x24 voxels/tile,
1.0m x 0.5m x 1.0m, walking top surface at exact Y = 0.000):
  - Base ground & elevation ramp tiles (grass, flowers, meadow, dirt road, stone plaza, ramp)
  - Tactical cover props separated from ground (oak tree, pine tree, autumn tree, bush+rock cover)
  - 4-way seamless auto-tile rivers (straight, corner, T-junction, cross, spring end, waterfall)
  - Modular bridges overlaying rivers (single wood, multi-tile wood end/mid, stone arch)

Every asset is exported via Froxel Cross-Palette Greedy Meshing + ColorAtlas
(--merge true --color-atlas true), normalized to exact grid coordinates with NEAREST +
CLAMP_TO_EDGE samplers baked into the GLB, and verified with official Khronos gltf-validator
(0 errors, 0 warnings).
"""
from __future__ import annotations

import argparse
import json
import math
import struct
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
import pygltflib
from PIL import Image, ImageDraw

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _paths import PROJECT_ROOT, get_froxel_exe
from run_phase6_mesh_opt import inspect_glb_deep, run_froxel
from vox_io import write_vox

FROXEL_EXE = get_froxel_exe()

# Cohesive SRPG Voxel Terrain & Foliage Palette (harmonized with Cel shading & 2.5h characters)
SRPG_PALETTE: Dict[str, Tuple[int, Tuple[int, int, int]]] = {
    # Grass & Meadow
    "grass_dk":    (1,  (54,  104, 72)),
    "grass_mid":   (2,  (78,  138, 86)),
    "grass_hi":    (3,  (114, 174, 102)),
    "meadow_dk":   (4,  (92,  136, 72)),
    "meadow_mid":  (5,  (130, 172, 88)),
    "meadow_hi":   (6,  (170, 204, 114)),
    "flower_yel":  (7,  (246, 224, 116)),
    "flower_wht":  (8,  (248, 246, 248)),
    "flower_pnk":  (9,  (240, 142, 162)),

    # Dirt, Earth Cliff, Gravel Road
    "dirt_deep":   (10, (74,  52,  44)),
    "dirt_dk":     (11, (104, 74,  56)),
    "dirt_mid":    (12, (138, 102, 74)),
    "dirt_hi":     (13, (172, 134, 98)),
    "road_mid":    (14, (186, 154, 114)),
    "road_hi":     (15, (212, 184, 142)),

    # Stone, Bridge Masonry & Rock
    "stone_deep":  (16, (56,  62,  76)),
    "stone_dk":    (17, (88,  96,  112)),
    "stone_mid":   (18, (132, 140, 154)),
    "stone_hi":    (19, (178, 184, 194)),
    "stone_warm":  (20, (196, 182, 146)),
    "stone_lt":    (21, (226, 218, 194)),

    # Timber, Bark & Bridge Planks
    "bark_deep":   (22, (62,  42,  34)),
    "bark_dk":     (23, (88,  58,  42)),
    "bark_mid":    (24, (118, 80,  54)),
    "wood_dk":     (25, (124, 82,  50)),
    "wood_mid":    (26, (162, 112, 68)),
    "wood_hi":     (27, (198, 148, 96)),
    "iron_dk":     (28, (54,  60,  72)),

    # Foliage: Oak, Pine, Autumn
    "oak_deep":    (29, (34,  82,  56)),
    "oak_dk":      (30, (52,  116, 68)),
    "oak_mid":     (31, (82,  156, 82)),
    "oak_hi":      (32, (132, 196, 102)),
    "pine_deep":   (33, (26,  62,  58)),
    "pine_dk":     (34, (38,  88,  74)),
    "pine_mid":    (35, (58,  120, 92)),
    "pine_hi":     (36, (94,  154, 118)),
    "aut_deep":    (37, (128, 34,  38)),
    "aut_dk":      (38, (178, 56,  42)),
    "aut_mid":     (39, (224, 104, 48)),
    "aut_hi":      (40, (248, 174, 72)),

    # Water, Shallows, Foam & Waterfall
    "wat_deep":    (41, (24,  72,  122)),
    "wat_mid":     (42, (38,  114, 168)),
    "wat_light":   (43, (74,  164, 212)),
    "wat_foam":    (44, (194, 236, 248)),
    "wat_white":   (45, (238, 250, 255)),

    # Alpine Mountain Strata & Snow (shared with mountain_slicer.py!)
    "mtn_deep":    (46, (52,  56,  68)),
    "mtn_dk":      (47, (78,  84,  98)),
    "mtn_mid":     (48, (112, 118, 132)),
    "mtn_hi":      (49, (152, 158, 170)),
    "mtn_moss":    (50, (74,  114, 78)),
    "snow_sh":     (51, (198, 214, 232)),
    "snow_hi":     (52, (242, 248, 254)),
}

C = {k: v[0] for k, v in SRPG_PALETTE.items()}


def make_srpg_palette() -> List[Tuple[int, int, int]]:
    pal = [(0, 0, 0)] * 255
    for _, (slot, rgb) in SRPG_PALETTE.items():
        pal[slot - 1] = rgb
    return pal


def _hash3(x: int, y: int, z: int, seed: int = 0) -> int:
    v = (x * 73856093) ^ (y * 19349663) ^ (z * 83492791) ^ (seed * 2654435761)
    return ((v ^ (v >> 13)) * 1274126177) & 0xFFFF


def normalize_grid_glb_in_place(
    glb_path: Path,
    tile_vox: int,
    top_z_vox: float,
    center_vox_xy: Optional[Tuple[float, float]] = None,
) -> Dict[str, Any]:
    """Scale and align a static Froxel GLB to exact SRPG world grid coordinates:
      - Reads actual exported glTF bounds (since Froxel v0.4.0 may pre-center .vox exports)
      - Centers XZ strictly at (0, 0) so full-footprint tiles sit in exact [-0.5, +0.5]^2
      - Aligns Y = 0.000 to (raw_min_y + top_z_vox)
      - Uniform scale = 1.0 / tile_vox (so tile_vox voxels == exact 1.0m!)
      - Writes exact float32 accessor min/max and bakes NEAREST + CLAMP_TO_EDGE sampler.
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

    s = 1.0 / float(tile_vox)
    shift_x = -0.5 * (raw_min[0] + raw_max[0])
    shift_y = -(raw_min[1] + float(top_z_vox))
    shift_z = -0.5 * (raw_min[2] + raw_max[2])

    touched = set()
    world_min = np.array([1e9, 1e9, 1e9], dtype=np.float64)
    world_max = np.array([-1e9, -1e9, -1e9], dtype=np.float64)

    for mesh in gltf.meshes:
        for prim in mesh.primitives:
            ai = prim.attributes.POSITION
            if ai in touched:
                continue
            touched.add(ai)
            acc = gltf.accessors[ai]
            bv = gltf.bufferViews[acc.bufferView]
            boff = (bv.byteOffset or 0) + (acc.byteOffset or 0)
            stride = bv.byteStride or 12
            mn = np.array([1e9, 1e9, 1e9], dtype=np.float32)
            mx = np.array([-1e9, -1e9, -1e9], dtype=np.float32)
            for i in range(acc.count):
                off = boff + i * stride
                x, y, z = struct.unpack_from("<fff", bin_data, off)
                nx = float((x + shift_x) * s)
                ny = float((y + shift_y) * s)
                nz = float((z + shift_z) * s)
                struct.pack_into("<fff", bin_data, off, nx, ny, nz)
                v = np.array([nx, ny, nz], dtype=np.float32)
                mn = np.minimum(mn, v)
                mx = np.maximum(mx, v)
            acc.min = [float(v) for v in mn]
            acc.max = [float(v) for v in mx]
            world_min = np.minimum(world_min, mn)
            world_max = np.maximum(world_max, mx)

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
    }


def export_static_voxel_glb(
    grid: np.ndarray,
    palette: List[Tuple[int, int, int]],
    vox_path: Path,
    glb_path: Path,
    tile_vox: int,
    top_z_vox: float,
    center_vox_xy: Optional[Tuple[float, float]] = None,
    ao_strength: float = 0.0,
) -> Dict[str, Any]:
    """Write .vox -> Froxel ColorAtlas export -> grid-exact normalization -> Khronos validation."""
    vox_path = vox_path.resolve()
    glb_path = glb_path.resolve()
    vox_path.parent.mkdir(parents=True, exist_ok=True)
    glb_path.parent.mkdir(parents=True, exist_ok=True)

    write_vox(vox_path, grid, palette)
    cmd = [
        str(FROXEL_EXE), "run", "export_mesh",
        "--input", str(vox_path),
        "--path", str(glb_path),
        "--merge", "true",
        "--color-atlas", "true",
    ]
    if ao_strength > 0.0:
        cmd += ["--ao-strength", f"{ao_strength:.2f}", "--ao-radius", "2"]
    rc, out, err, _ = run_froxel(cmd)
    if rc != 0:
        raise RuntimeError(f"Froxel export_mesh failed for {vox_path.name}: {err or out}")

    bounds = normalize_grid_glb_in_place(
        glb_path,
        tile_vox=tile_vox,
        top_z_vox=top_z_vox,
        center_vox_xy=center_vox_xy,
    )
    deep = inspect_glb_deep(glb_path)
    if deep["khronos_errors"] != 0 or deep["khronos_warnings"] != 0:
        raise RuntimeError(f"Khronos validation failed for {glb_path.name}: {deep}")
    deep["world_min"] = bounds["world_min"]
    deep["world_max"] = bounds["world_max"]
    return deep


# ==============================================================================
# SHARED SOIL / GRASS BASE HELPERS
# ==============================================================================
def _fill_soil_body(
    g: np.ndarray,
    step_z: int,
    grass_dk: int,
    grass_mid: int,
    grass_hi: int,
    seed: int = 1,
) -> None:
    T = g.shape[0]
    for x in range(T):
        for y in range(T):
            for z in range(step_z - 1):
                h = _hash3(x, y, z, seed)
                if z < step_z // 4:
                    g[x, y, z] = C["dirt_deep"] if (h % 3 != 0) else C["dirt_dk"]
                elif z < (step_z * 2) // 3:
                    g[x, y, z] = C["dirt_dk"] if (h % 4 != 0) else (C["stone_mid"] if h % 19 == 0 else C["dirt_mid"])
                else:
                    g[x, y, z] = C["dirt_mid"] if (h % 3 != 0) else C["dirt_hi"]
            # Top grass crust + overhanging lip on side edges
            h2 = _hash3(x, y, step_z, seed + 17)
            is_edge = (x == 0 or x == T - 1 or y == 0 or y == T - 1)
            if is_edge:
                g[x, y, step_z - 1] = grass_dk if (h2 % 3 != 0) else grass_mid
                if step_z >= 3:
                    g[x, y, step_z - 2] = grass_mid if (h2 % 3 == 0) else grass_dk
                if step_z >= 4 and (h2 % 5 == 0):
                    g[x, y, step_z - 3] = grass_dk
            else:
                g[x, y, step_z - 1] = grass_hi if (h2 % 6 == 0) else (grass_dk if h2 % 7 == 0 else grass_mid)


# ==============================================================================
# 1. BASE GROUND & RAMP TILES
# ==============================================================================
def build_grass_plain(T: int, S: int) -> np.ndarray:
    g = np.zeros((T, T, S), dtype=np.uint8)
    _fill_soil_body(g, S, C["grass_dk"], C["grass_mid"], C["grass_hi"], seed=101)
    return g


def build_grass_flowers(T: int, S: int) -> np.ndarray:
    g = np.zeros((T, T, S + 1), dtype=np.uint8)
    g[:, :, :S] = build_grass_plain(T, S)
    # Flowers & tiny grass blades tucked around edges (center kept flat for character soles!)
    for fx, fy, col in [
        (0.18, 0.22, C["flower_yel"]), (0.22, 0.20, C["grass_hi"]),
        (0.78, 0.18, C["flower_wht"]), (0.82, 0.22, C["flower_yel"]),
        (0.20, 0.78, C["flower_pnk"]), (0.24, 0.75, C["grass_hi"]),
        (0.76, 0.80, C["flower_wht"]), (0.80, 0.76, C["flower_pnk"]),
    ]:
        x, y = int(fx * T), int(fy * T)
        g[x, y, S - 1] = col
    for tx, ty, col in [(0.16, 0.78, C["grass_hi"]), (0.82, 0.20, C["flower_yel"]), (0.80, 0.82, C["grass_hi"])]:
        g[int(tx * T), int(ty * T), S] = col
    return g


def build_meadow_h1(T: int, S: int) -> np.ndarray:
    g = np.zeros((T, T, S), dtype=np.uint8)
    _fill_soil_body(g, S, C["meadow_dk"], C["meadow_mid"], C["meadow_hi"], seed=202)
    return g


def build_dirt_road(T: int, S: int) -> np.ndarray:
    g = build_grass_plain(T, S)
    c0, c1 = int(round(T * 0.20)), int(round(T * 0.80))
    for x in range(T):
        for y in range(T):
            # Subtle organic wobble along road edge (keeps exact edge match at y=0 and y=T-1!)
            edge_fade = math.sin(math.pi * y / max(1, T - 1))
            wobble = int(round(edge_fade * 1.1 * math.sin(y * 0.6)))
            if c0 + wobble <= x < c1 + wobble:
                h = _hash3(x, y, 7, 303)
                if x == c0 + wobble or x == c1 + wobble - 1:
                    g[x, y, S - 1] = C["dirt_mid"]
                else:
                    g[x, y, S - 1] = C["road_hi"] if (h % 5 == 0) else (C["dirt_hi"] if h % 7 == 0 else C["road_mid"])
    return g


def build_stone_plaza(T: int, S: int) -> np.ndarray:
    g = np.zeros((T, T, S), dtype=np.uint8)
    block = max(4, T // 3)
    for x in range(T):
        for y in range(T):
            for z in range(S - 1):
                course = z // max(3, S // 3)
                shift = (course % 2) * (block // 2)
                is_seam = (z % max(3, S // 3) == 0) or ((x + shift) % block == 0 and y in (0, T - 1)) or ((y + shift) % block == 0 and x in (0, T - 1))
                if is_seam:
                    g[x, y, z] = C["stone_deep"]
                else:
                    h = _hash3(x // 3, y // 3, z, 404)
                    g[x, y, z] = C["stone_dk"] if (z < S // 3 or h % 3 == 0) else C["stone_mid"]
            # Top flagstone pattern
            if x in (0, T - 1) or y in (0, T - 1) or x % block == 0 or y % block == 0:
                g[x, y, S - 1] = C["stone_dk"]
            elif x % block == 1 or y % block == 1:
                g[x, y, S - 1] = C["stone_lt"]
            else:
                h = _hash3(x, y, 9, 409)
                g[x, y, S - 1] = C["stone_hi"] if (h % 5 == 0) else C["stone_warm"]
    return g


def build_ramp_dirt(T: int, S: int) -> np.ndarray:
    """Walkable stepped earthen ramp climbing from S (y=0, h0) to N (y=T-1, h1)."""
    g = np.zeros((T, T, S * 2), dtype=np.uint8)
    # Base skirt (0..S-1)
    _fill_soil_body(g[:, :, :S], S, C["grass_dk"], C["grass_mid"], C["grass_hi"], seed=505)
    # 4 crisp ascending stone-edged steps from y=0 (z=S) up to y=T-1 (z=2*S-1)
    n_steps = 4
    for x in range(T):
        for y in range(T):
            step_idx = min(n_steps - 1, (y * n_steps) // T)
            top_z = S + int(round((step_idx + 1) * (S / float(n_steps))))
            is_side_curb = (x < max(2, T // 8)) or (x >= T - max(2, T // 8))
            is_step_lip = (y == (step_idx * T) // n_steps)
            for z in range(S, top_z):
                if is_side_curb:
                    g[x, y, z] = C["stone_mid"] if z == top_z - 1 else C["stone_dk"]
                elif z == top_z - 1:
                    h = _hash3(x, y, z, 511)
                    if is_step_lip:
                        g[x, y, z] = C["stone_hi"]
                    else:
                        g[x, y, z] = C["road_hi"] if (h % 5 == 0) else C["road_mid"]
                else:
                    g[x, y, z] = C["dirt_dk"] if (z % 2 == 0) else C["dirt_mid"]
    return g


# ==============================================================================
# 2. TACTICAL COVER PROPS (TREES & FOLIAGE — SEPARATED FROM GROUND!)
# ==============================================================================
def _add_foliage_cluster(
    g: np.ndarray,
    cx: float, cy: float, cz: float,
    rx: float, ry: float, rz: float,
    cols: Tuple[int, int, int, int],  # (deep, dk, mid, hi)
    seed: int = 1,
) -> None:
    X, Y, Z = g.shape
    x0, x1 = max(0, int(math.floor(cx - rx - 1))), min(X, int(math.ceil(cx + rx + 2)))
    y0, y1 = max(0, int(math.floor(cy - ry - 1))), min(Y, int(math.ceil(cy + ry + 2)))
    z0, z1 = max(0, int(math.floor(cz - rz - 1))), min(Z, int(math.ceil(cz + rz + 2)))
    for x in range(x0, x1):
        for y in range(y0, y1):
            for z in range(z0, z1):
                dx = (x - cx) / max(0.5, rx)
                dy = (y - cy) / max(0.5, ry)
                dz = (z - cz) / max(0.5, rz)
                d2 = dx * dx + dy * dy + dz * dz
                # Subtle leafy silhouette modulation
                h = _hash3(x, y, z, seed)
                thresh = 1.0 + (0.14 if (h % 5 == 0) else (-0.12 if h % 7 == 0 else 0.0))
                if d2 <= thresh:
                    # Directional cel foliage shading: bright top-front-right, deep underside
                    shade = dz * 0.72 + dx * 0.25 - dy * 0.20 + ((h % 9) - 4) * 0.04
                    if shade > 0.35:
                        col = cols[3]
                    elif shade > -0.05:
                        col = cols[2]
                    elif shade > -0.42:
                        col = cols[1]
                    else:
                        col = cols[0]
                    g[x, y, z] = col


def build_prop_tree_oak(T: int, palette_cols: Tuple[int, int, int, int], seed: int = 701) -> np.ndarray:
    """Rich multi-lobe broadleaf oak/autumn tree cover prop (grounded at z=0, height ~1.9m)."""
    H = int(round(T * 1.95))
    W = int(round(T * 1.35))  # canopy slightly overhangs 1x1m cell naturally!
    if W % 2 != 0:
        W += 1
    g = np.zeros((W, W, H), dtype=np.uint8)
    cx = (W - 1) * 0.5
    cy = (W - 1) * 0.5

    trunk_h = int(round(T * 0.92))
    trunk_r = max(2.2, T * 0.13)

    # 1. Buttress roots + slightly curved tapered trunk
    for z in range(trunk_h):
        t = z / max(1.0, float(trunk_h - 1))
        flare = 1.85 * ((1.0 - t) ** 3.2) if t < 0.35 else 0.0
        r = trunk_r * (1.05 - 0.22 * t) + flare
        ox = 0.6 * math.sin(t * math.pi)
        oy = 0.4 * math.cos(t * math.pi * 0.8)
        for x in range(W):
            for y in range(W):
                dx, dy = x - (cx + ox), y - (cy + oy)
                dist = math.hypot(dx, dy)
                # 4 root buttress ribs near z=0..3
                rib = 0.55 * abs(math.cos(2.0 * math.atan2(dy, dx))) if z < max(4, T // 5) else 0.0
                if dist <= r + rib:
                    h = _hash3(x, y, z, seed)
                    if dx + dy > 0.3 * r:
                        g[x, y, z] = C["bark_mid"] if (h % 3 != 0) else C["bark_dk"]
                    else:
                        g[x, y, z] = C["bark_deep"] if (h % 3 == 0) else C["bark_dk"]

    # 2. Short forks entering canopy
    for bdx, bdy in [(1.0, 0.5), (-1.0, -0.4), (0.2, -1.0)]:
        for step in range(max(3, T // 6)):
            bx = int(round(cx + bdx * step * 0.9))
            by = int(round(cy + bdy * step * 0.9))
            bz = trunk_h - 2 + step
            if 1 <= bx < W - 1 and 1 <= by < W - 1 and 0 <= bz < H:
                g[bx - 1 : bx + 2, by - 1 : by + 2, bz] = C["bark_dk"]

    # 3. Layered lush foliage lobes (forms iconic RPG tree silhouette!)
    cz_base = trunk_h + T * 0.34
    lobes = [
        (0.0,   0.0,   cz_base + T * 0.22, T * 0.46, T * 0.46, T * 0.36),  # top crown
        (-0.26, -0.18, cz_base - T * 0.02, T * 0.34, T * 0.32, T * 0.28),  # front-right lobe
        (0.26,  -0.16, cz_base + T * 0.02, T * 0.33, T * 0.33, T * 0.27),  # front-left lobe
        (-0.18,  0.24, cz_base + T * 0.04, T * 0.34, T * 0.34, T * 0.28),  # back-right lobe
        (0.22,   0.22, cz_base - T * 0.04, T * 0.32, T * 0.32, T * 0.26),  # back-left lobe
    ]
    for i, (ox, oy, cz, rx, ry, rz) in enumerate(lobes):
        _add_foliage_cluster(g, cx + ox * T, cy + oy * T, cz, rx, ry, rz, palette_cols, seed=seed + i * 31)

    return g


def build_prop_tree_pine(T: int, seed: int = 755) -> np.ndarray:
    """Tiered alpine conifer / pine tree cover prop (grounded at z=0, height ~2.1m)."""
    H = int(round(T * 2.15))
    W = int(round(T * 1.25))
    if W % 2 != 0:
        W += 1
    g = np.zeros((W, W, H), dtype=np.uint8)
    cx = (W - 1) * 0.5
    cy = (W - 1) * 0.5

    # Sturdy straight conifer trunk
    trunk_r = max(1.8, T * 0.10)
    trunk_h = int(round(T * 1.55))
    for z in range(trunk_h):
        r = trunk_r * (1.25 - 0.55 * (z / max(1, trunk_h)))
        for x in range(W):
            for y in range(W):
                if math.hypot(x - cx, y - cy) <= r:
                    g[x, y, z] = C["bark_dk"] if (x < cx) else C["bark_deep"]

    # 4 crisp tiered conical needle boughs (classic alpine SRPG conifer!)
    cols = (C["pine_deep"], C["pine_dk"], C["pine_mid"], C["pine_hi"])
    tiers = [
        (int(T * 0.42), int(T * 0.96), T * 0.50),
        (int(T * 0.80), int(T * 1.34), T * 0.41),
        (int(T * 1.18), int(T * 1.68), T * 0.31),
        (int(T * 1.54), int(T * 2.08), T * 0.20),
    ]
    for tidx, (z0, z1, r_base) in enumerate(tiers):
        for z in range(z0, min(H, z1)):
            t = (z - z0) / max(1.0, float(z1 - z0 - 1))
            r_cur = max(0.6, r_base * (1.0 - 0.92 * t))
            for x in range(W):
                for y in range(W):
                    dx, dy = x - cx, y - cy
                    dist = math.hypot(dx, dy)
                    ang = math.atan2(dy, dx)
                    # Bough star-like branch flutes!
                    flute = 0.14 * r_base * math.cos(6.0 * ang + tidx * 0.9) * (1.0 - t)
                    if dist <= r_cur + flute:
                        h = _hash3(x, y, z, seed + tidx * 13)
                        shade = t * 0.65 + (dx / max(1.0, r_base)) * 0.30 - (dy / max(1.0, r_base)) * 0.20
                        if shade > 0.48 or (t > 0.72 and h % 3 == 0):
                            col = cols[3]
                        elif shade > 0.15:
                            col = cols[2]
                        elif shade > -0.15:
                            col = cols[1]
                        else:
                            col = cols[0]
                        g[x, y, z] = col
    return g


def build_prop_cover_bush_rock(T: int, seed: int = 790) -> np.ndarray:
    """Half-cover tactical forest prop: mossy boulder + leafy bush + cut tree stump (height ~0.65m)."""
    H = int(round(T * 0.72))
    g = np.zeros((T, T, H), dtype=np.uint8)
    cx, cy = (T - 1) * 0.5, (T - 1) * 0.5

    # Mossy boulder on back-right
    for x in range(T):
        for y in range(T):
            for z in range(H):
                d = ((x - (cx - T * 0.14)) / (T * 0.28)) ** 2 + ((y - (cy + T * 0.12)) / (T * 0.25)) ** 2 + ((z - T * 0.18) / (T * 0.26)) ** 2
                if d <= 1.0:
                    h = _hash3(x, y, z, seed)
                    if z >= T * 0.34 and (h % 3 != 0):
                        g[x, y, z] = C["oak_dk"]
                    else:
                        g[x, y, z] = C["stone_hi"] if (z > T * 0.22 and x > cx - T * 0.18) else (C["stone_dk"] if h % 3 == 0 else C["stone_mid"])

    # Lush low bush cluster on left-front
    _add_foliage_cluster(
        g, cx + T * 0.16, cy - T * 0.08, T * 0.24,
        T * 0.28, T * 0.26, T * 0.24,
        (C["oak_deep"], C["oak_dk"], C["oak_mid"], C["oak_hi"]),
        seed=seed + 5,
    )
    _add_foliage_cluster(
        g, cx - T * 0.04, cy - T * 0.18, T * 0.16,
        T * 0.22, T * 0.20, T * 0.18,
        (C["oak_deep"], C["oak_dk"], C["oak_mid"], C["oak_hi"]),
        seed=seed + 19,
    )
    # Tiny berry/flower accents on bush
    for bx, by, bz in [(0.62, 0.38, 0.42), (0.72, 0.48, 0.34), (0.45, 0.30, 0.30)]:
        ix, iy, iz = int(bx * T), int(by * T), int(bz * T)
        if 0 <= ix < T and 0 <= iy < T and 0 <= iz < H and g[ix, iy, iz] > 0:
            g[ix, iy, iz] = C["flower_pnk"]
    return g


# ==============================================================================
# 3. MODULAR AUTO-TILE RIVERS (EXACT SEAMLESS N/E/S/W EDGE CONTRACT!)
# ==============================================================================
def _river_sdf_channel(
    u: float, v: float, open_edges: Tuple[str, ...], half_w: float
) -> float:
    """Signed distance to water channel centerlines in normalized [-1, +1]^2 tile coordinates:
      u in [-1, +1]: W (-1) -> E (+1)  (maps to vx)
      v in [-1, +1]: S (-1) -> N (+1)  (maps to vy; recall vy=T-1 is glTF -Z = North!)
    Returns negative inside water channel, positive on bank.
    Guarantees EXACT identical channel cross-section [-half_w, +half_w] at every open edge!
    """
    dists: List[float] = []
    edges = set(open_edges)

    # Special smooth curved arc for 90-degree corner (N-E)
    if edges == {"N", "E"}:
        # Quarter-circle centered at (+1, +1) with radius 1.0 -> exact tangent to N (u=0,v=1) & E (u=1,v=0)!
        r = math.hypot(u - 1.0, v - 1.0)
        return abs(r - 1.0) - half_w

    # Center basin for T, Cross, Straight, End
    if "N" in edges and "S" in edges and len(edges) == 2:
        return abs(u) - half_w

    if "N" in edges:
        dists.append(math.hypot(u, max(0.0, -v)) - half_w)
    if "S" in edges:
        dists.append(math.hypot(u, max(0.0, v)) - half_w)
    if "E" in edges:
        dists.append(math.hypot(max(0.0, -u), v) - half_w)
    if "W" in edges:
        dists.append(math.hypot(max(0.0, u), v) - half_w)

    return min(dists) if dists else 1.0


def build_river_tile(T: int, S: int, open_edges: Tuple[str, ...], seed: int = 800) -> np.ndarray:
    """Build a seamless modular river tile matching exact edge cross-section on open_edges."""
    g = build_grass_plain(T, S)
    water_z = S - max(3, S // 4)  # Y = -0.125m for T=24, S=12 -> water surface at z = 9 (indices 0..8)
    bed_z = max(3, S // 3)
    half_w = 0.50  # exact 50% tile width (12 voxels centered at T=24)

    for x in range(T):
        u = ((x + 0.5) / T) * 2.0 - 1.0
        for y in range(T):
            v = ((y + 0.5) / T) * 2.0 - 1.0
            sd = _river_sdf_channel(u, v, open_edges, half_w)
            h = _hash3(x, y, 3, seed)
            if sd < 0.0:
                # Carve water channel cleanly above water_z!
                g[x, y, water_z:] = 0
                # Paint water volume & surface
                depth = -sd / half_w  # 0 at bank edge -> 1 at deepest center
                for z in range(bed_z, water_z):
                    if z == water_z - 1:
                        # Crisp pixel-art river surface: foam near banks, flow streaks in midstream!
                        if depth < 0.16:
                            g[x, y, z] = C["wat_foam"] if ((x + y) % 3 == 0) else C["wat_light"]
                        elif depth < 0.45:
                            g[x, y, z] = C["wat_light"] if (h % 5 == 0) else C["wat_mid"]
                        else:
                            # Subtle flow lines along channel
                            streak = ((x + 2 * y) % 7 == 0) if ("N" in open_edges or "S" in open_edges) else ((2 * x + y) % 7 == 0)
                            g[x, y, z] = C["wat_light"] if (streak and h % 2 == 0) else (C["wat_deep"] if depth > 0.72 and h % 3 != 0 else C["wat_mid"])
                    else:
                        g[x, y, z] = C["wat_deep"]
            elif sd < 0.11:
                # Damp earthy riverbank rim (1-2 voxels wide along water edge)
                for z in range(water_z, S - 1):
                    g[x, y, z] = C["dirt_dk"] if (h % 3 == 0) else C["dirt_mid"]
                if sd < 0.07:
                    g[x, y, S - 1] = C["grass_dk"]

    # For river_end (spring / cove), add decorative mossy boulders around closed North head!
    if open_edges == ("S",):
        for rx, ry, rr, rz in [(0.50, 0.78, 0.14, 0.16), (0.34, 0.70, 0.10, 0.12), (0.68, 0.72, 0.11, 0.13)]:
            rcx, rcy, rad = rx * T, ry * T, rr * T
            for x in range(T):
                for y in range(T):
                    for z in range(S, min(S + max(3, int(rz * T)), g.shape[2])):
                        pass
            # Paint flat riverside pebbles along spring head
            for x in range(max(0, int(rcx - rad)), min(T, int(rcx + rad) + 1)):
                for y in range(max(0, int(rcy - rad)), min(T, int(rcy + rad) + 1)):
                    if math.hypot(x - rcx, y - rcy) <= rad:
                        g[x, y, S - 1] = C["stone_mid"] if (x + y) % 2 == 0 else C["stone_hi"]

    return g


def build_river_waterfall(T: int, S: int, seed: int = 860) -> np.ndarray:
    """1-step elevation drop waterfall tile: N edge matches h1 river (top=2*S), S edge matches h0 river (top=S)."""
    g = np.zeros((T, T, S * 2), dtype=np.uint8)
    water_low = S - max(3, S // 4)
    water_high = 2 * S - max(3, S // 4)
    half_w = 0.50
    cliff_y = int(round(T * 0.56))  # cliff face sits just north of center

    for x in range(T):
        u = ((x + 0.5) / T) * 2.0 - 1.0
        in_chan = abs(u) < half_w
        depth = max(0.0, 1.0 - abs(u) / half_w)
        for y in range(T):
            h = _hash3(x, y, 5, seed)
            if y >= cliff_y:
                # Upper h1 ledge (matches meadow_h1 / grass banks + h1 river channel at North edge y=T-1!)
                if not in_chan:
                    for z in range(2 * S):
                        if z == 2 * S - 1:
                            g[x, y, z] = C["grass_hi"] if (h % 5 == 0) else C["grass_mid"]
                        elif z >= 2 * S - 2:
                            g[x, y, z] = C["grass_dk"]
                        else:
                            g[x, y, z] = C["stone_dk"] if ((z + x) % 4 == 0) else C["stone_mid"]
                else:
                    # Solid rock behind upper river channel
                    for z in range(water_high):
                        g[x, y, z] = C["wat_mid"] if z == water_high - 1 else (C["stone_dk"] if z < water_high - 2 else C["wat_deep"])
                    if y <= cliff_y + 1:
                        g[x, y, water_high - 1] = C["wat_white"] if (x % 2 == 0) else C["wat_foam"]
            else:
                # Lower h0 pool & flanking grassy banks (matches h0 river at South edge y=0!)
                if not in_chan:
                    for z in range(S):
                        if z == S - 1:
                            g[x, y, z] = C["grass_hi"] if (h % 6 == 0) else C["grass_mid"]
                        elif z == S - 2:
                            g[x, y, z] = C["grass_dk"]
                        else:
                            g[x, y, z] = C["dirt_dk"] if (z < S // 2) else C["dirt_mid"]
                else:
                    for z in range(water_low):
                        if z == water_low - 1:
                            # Splash foam near cliff base, calm stream toward South edge!
                            if y >= cliff_y - 4:
                                g[x, y, z] = C["wat_white"] if ((x + y) % 2 == 0) else C["wat_foam"]
                            elif depth < 0.18:
                                g[x, y, z] = C["wat_foam"] if (h % 3 == 0) else C["wat_light"]
                            else:
                                g[x, y, z] = C["wat_light"] if (h % 4 == 0) else C["wat_mid"]
                        else:
                            g[x, y, z] = C["wat_deep"]

            # Vertical falling water curtain hugging cliff_y - 1 .. cliff_y - 2!
            if in_chan and y in (cliff_y - 1, cliff_y - 2):
                for z in range(water_low, water_high):
                    if y == cliff_y - 2 and ((x + z) % 3 == 0):
                        continue  # textured frothy front ripples!
                    if z <= water_low + 1 or z >= water_high - 2 or ((x * 3 + z) % 5 == 0):
                        g[x, y, z] = C["wat_white"]
                    elif (x + z) % 2 == 0:
                        g[x, y, z] = C["wat_foam"]
                    else:
                        g[x, y, z] = C["wat_light"]
    return g


# ==============================================================================
# 4. MODULAR BRIDGES (OVERLAY DIRECTLY ON RIVERS; SINGLE & MULTI-TILE!)
# ==============================================================================
def build_bridge_wood(T: int, S: int, mode: str = "single") -> np.ndarray:
    """Modular wooden bridge spanning W-E (x=0..T-1) over a N-S river tile.
      - mode='single': ramps & end posts at both W and E ends (standalone 1-tile bridge)
      - mode='end':    ramp & end posts on W end (x=0), seamless open deck on E end (x=T-1)
      - mode='mid':    seamless open deck & continuous railings on both W and E ends
    Deck sits at z = S (Y = +1/T m) so units walk smoothly across; piers descend to z = 0!
    """
    H = S + max(7, T // 3)
    g = np.zeros((T, T, H), dtype=np.uint8)
    y0, y1 = int(round(T * 0.16)), int(round(T * 0.84))  # wide walkable 68% bridge width
    deck_z = S  # 1 voxel above Y=0 ground surface!
    rail_h = max(5, T // 4)

    # 1. Underwater support piers (at left/right riverbanks or mid-span)
    pier_xs = [int(T * 0.18), int(T * 0.82)] if mode == "single" else ([int(T * 0.18), int(T * 0.78)] if mode == "end" else [int(T * 0.25), int(T * 0.75)])
    for px in pier_xs:
        for py in (y0 + 1, y1 - 2):
            g[px - 1 : px + 1, py : py + 2, 0:deck_z] = C["bark_deep"]
            g[px, py, 0:deck_z] = C["bark_dk"]

    # 2. Horizontal support beams beneath planks
    g[0:T, y0 + 1 : y0 + 3, deck_z - 1] = C["bark_dk"]
    g[0:T, y1 - 3 : y1 - 1, deck_z - 1] = C["bark_dk"]

    # 3. Cross-planks deck (with subtle gaps/grain & optional gentle approach steps at closed ends)
    for x in range(T):
        plank_idx = x // 2
        is_seam = (x % 3 == 2)
        # Gentle ramp down 1 voxel at closed ends so deck meets Y=0 ground cleanly
        z_cur = deck_z
        if mode in ("single", "end") and x < 2:
            z_cur = deck_z - 1
        if mode == "single" and x >= T - 2:
            z_cur = deck_z - 1
        for y in range(y0, y1):
            h = _hash3(x, y, z_cur, 910)
            if is_seam:
                col = C["wood_dk"]
            elif y in (y0, y1 - 1):
                col = C["bark_dk"]
            else:
                col = C["wood_hi"] if ((plank_idx + h) % 4 == 0) else C["wood_mid"]
            g[x, y, z_cur] = col

    # 4. Timber Side Railings & Corner Posts
    post_xs: List[int] = []
    if mode == "single":
        post_xs = [2, T // 2, T - 3]
    elif mode == "end":
        post_xs = [2, T // 2, T - 1]
    else:
        post_xs = [0, T // 2, T - 1]

    rail_x0 = 2 if mode in ("single", "end") else 0
    rail_x1 = (T - 2) if mode == "single" else T
    for ry in (y0, y1 - 1):
        # Top handrail + mid rail
        g[rail_x0:rail_x1, ry, deck_z + rail_h - 1] = C["wood_hi"]
        g[rail_x0:rail_x1, ry, deck_z + rail_h - 2] = C["wood_dk"]
        g[rail_x0:rail_x1, ry, deck_z + rail_h // 2] = C["wood_mid"]
        # Vertical posts with dark iron caps
        for px in post_xs:
            xa, xb = max(0, px), min(T, px + 2)
            g[xa:xb, ry, deck_z : deck_z + rail_h] = C["bark_dk"]
            g[xa:xb, ry, deck_z + rail_h] = C["iron_dk"]

    return g


def build_bridge_stone_arch(T: int, S: int) -> np.ndarray:
    """Arched stone bridge spanning W-E over a N-S river tile with stone parapets."""
    H = S + max(7, T // 3)
    g = np.zeros((T, T, H), dtype=np.uint8)
    y0, y1 = int(round(T * 0.12)), int(round(T * 0.88))
    deck_z = S
    parapet_h = max(4, T // 5)

    for x in range(T):
        u = ((x + 0.5) / T) * 2.0 - 1.0  # -1..+1
        # Gentle masonry arch rise (+1 voxel at center) and arched underside cutout!
        arch_top = deck_z + (1 if abs(u) < 0.55 else 0)
        arch_under = int(round(S * 0.35 + (S * 0.52) * max(0.0, 1.0 - (u / 0.72) ** 2)))
        for y in range(y0, y1):
            is_parapet = (y <= y0 + 1) or (y >= y1 - 2)
            # Arch masonry body below deck
            for z in range(arch_under, arch_top + 1):
                if z == arch_top:
                    if is_parapet:
                        g[x, y, z] = C["stone_hi"]
                    else:
                        # Flagstone road surface
                        g[x, y, z] = C["stone_dk"] if (x % 4 == 0 or y % 4 == 0) else (C["stone_lt"] if (x + y) % 5 == 0 else C["stone_warm"])
                else:
                    is_voussoir = (z == arch_under) and (y in (y0, y1 - 1))
                    g[x, y, z] = C["stone_hi"] if is_voussoir else (C["stone_deep"] if (x + z) % 4 == 0 else C["stone_mid"])

            # Low crenellated stone parapets on N/S sides
            if is_parapet:
                ph = parapet_h + (1 if (x in (0, 1, T // 2 - 1, T // 2, T - 2, T - 1)) else 0)
                for z in range(arch_top + 1, arch_top + ph):
                    g[x, y, z] = C["stone_lt"] if z == arch_top + ph - 1 else (C["stone_dk"] if (x % 4 == 0) else C["stone_mid"])

            # Solid abutments plunging into banks (inset 1 voxel from tile X edge to prevent Z-fighting with river bank!)
            if (1 <= x < 3) or (T - 3 <= x < T - 1):
                g[x, y, 0:arch_under] = C["stone_dk"]
    return g


# ==============================================================================
# MAIN PACK GENERATOR
# ==============================================================================
def build_srpg_terrain_pack(out_root: Path, tile_vox: int = 24, render_catalog: bool = True) -> Dict[str, Any]:
    step_vox = tile_vox // 2
    vox_dir = out_root / "vox"
    glb_dir = out_root / "glb"
    prev_dir = out_root / "previews"
    for d in (vox_dir, glb_dir, prev_dir):
        d.mkdir(parents=True, exist_ok=True)

    pal = make_srpg_palette()
    oak_cols = (C["oak_deep"], C["oak_dk"], C["oak_mid"], C["oak_hi"])
    aut_cols = (C["aut_deep"], C["aut_dk"], C["aut_mid"], C["aut_hi"])

    # (id, category, label, grid, top_z_vox, center_xy, gameplay_meta)
    specs: List[Tuple[str, str, str, np.ndarray, float, Optional[Tuple[float, float]], Dict[str, Any]]] = [
        # Ground & Ramp
        ("tile_grass_plain",   "ground", "Grass Plain",     build_grass_plain(tile_vox, step_vox),   float(step_vox), None, {"walkable": True,  "move_cost": 1, "cover": "none", "blocks_los": False}),
        ("tile_grass_flowers", "ground", "Grass Wildflower",build_grass_flowers(tile_vox, step_vox), float(step_vox), None, {"walkable": True,  "move_cost": 1, "cover": "none", "blocks_los": False}),
        ("tile_meadow_h1",     "ground", "Highland Meadow", build_meadow_h1(tile_vox, step_vox),     float(step_vox), None, {"walkable": True,  "move_cost": 1, "cover": "none", "blocks_los": False}),
        ("tile_dirt_road",     "ground", "Dirt Road",       build_dirt_road(tile_vox, step_vox),     float(step_vox), None, {"walkable": True,  "move_cost": 1, "cover": "none", "blocks_los": False}),
        ("tile_stone_plaza",   "ground", "Stone Plaza",     build_stone_plaza(tile_vox, step_vox),   float(step_vox), None, {"walkable": True,  "move_cost": 1, "cover": "none", "blocks_los": False}),
        ("tile_ramp_dirt",     "ground", "Step Ramp h0->h1",build_ramp_dirt(tile_vox, step_vox),     float(step_vox), None, {"walkable": True,  "move_cost": 1, "cover": "none", "blocks_los": False, "step_climb": 1}),

        # Cover Props (grounded at z=0.0 so they stack cleanly onto any ground tile at Y=0.0!)
        ("prop_tree_oak",        "cover_prop", "Oak Tree (Full Cover)",     build_prop_tree_oak(tile_vox, oak_cols, 701), 0.0, None, {"walkable": False, "cover": "full", "blocks_los": True}),
        ("prop_tree_pine",       "cover_prop", "Alpine Pine (Full Cover)",  build_prop_tree_pine(tile_vox, 755),          0.0, None, {"walkable": False, "cover": "full", "blocks_los": True}),
        ("prop_tree_autumn",     "cover_prop", "Autumn Maple (Full Cover)", build_prop_tree_oak(tile_vox, aut_cols, 733), 0.0, None, {"walkable": False, "cover": "full", "blocks_los": True}),
        ("prop_cover_bush_rock", "cover_prop", "Forest Bush & Rock (Half)", build_prop_cover_bush_rock(tile_vox, 790),    0.0, None, {"walkable": True,  "move_cost": 2, "cover": "half", "blocks_los": False}),

        # Modular Auto-Tile Rivers
        ("river_straight",   "river", "River Straight (N-S)",     build_river_tile(tile_vox, step_vox, ("N", "S"), 801),           float(step_vox), None, {"walkable": False, "open_edges": ["N", "S"], "mask": 5}),
        ("river_corner",     "river", "River Corner (N-E)",       build_river_tile(tile_vox, step_vox, ("N", "E"), 802),           float(step_vox), None, {"walkable": False, "open_edges": ["N", "E"], "mask": 3}),
        ("river_t_junction", "river", "River T-Junction (N-E-W)", build_river_tile(tile_vox, step_vox, ("N", "E", "W"), 803),      float(step_vox), None, {"walkable": False, "open_edges": ["N", "E", "W"], "mask": 11}),
        ("river_cross",      "river", "River Cross (N-E-S-W)",    build_river_tile(tile_vox, step_vox, ("N", "E", "S", "W"), 804), float(step_vox), None, {"walkable": False, "open_edges": ["N", "E", "S", "W"], "mask": 15}),
        ("river_end",        "river", "River Spring / End (S)",   build_river_tile(tile_vox, step_vox, ("S",), 805),               float(step_vox), None, {"walkable": False, "open_edges": ["S"], "mask": 4}),
        ("river_waterfall",  "river", "River Waterfall (h1->h0)", build_river_waterfall(tile_vox, step_vox, 860),                  float(step_vox), None, {"walkable": False, "open_edges": ["N_high", "S_low"], "step_drop": 1}),

        # Modular Bridges (overlay directly on rivers at same cell!)
        ("bridge_wood_single", "bridge", "Wood Bridge (1-Tile)",    build_bridge_wood(tile_vox, step_vox, "single"), float(step_vox), None, {"walkable": True, "move_cost": 1, "span_axis": "W-E", "overlay_on_river": True}),
        ("bridge_wood_end",    "bridge", "Wood Bridge (Multi End)", build_bridge_wood(tile_vox, step_vox, "end"),    float(step_vox), None, {"walkable": True, "move_cost": 1, "span_axis": "W-E", "overlay_on_river": True}),
        ("bridge_wood_mid",    "bridge", "Wood Bridge (Multi Mid)", build_bridge_wood(tile_vox, step_vox, "mid"),    float(step_vox), None, {"walkable": True, "move_cost": 1, "span_axis": "W-E", "overlay_on_river": True}),
        ("bridge_stone_arch",  "bridge", "Stone Arch Bridge",       build_bridge_stone_arch(tile_vox, step_vox),     float(step_vox), None, {"walkable": True, "move_cost": 1, "span_axis": "W-E", "overlay_on_river": True}),
    ]

    manifest_items: List[Dict[str, Any]] = []
    preview_rows: List[Tuple[Dict[str, Any], Path]] = []

    print(f"=== Building SRPG Modular Terrain Pack ({len(specs)} assets @ {tile_vox}x{step_vox}x{tile_vox} vox/tile) ===")
    for aid, cat, label, grid, top_z, cxy, gmeta in specs:
        center_xy = cxy if cxy is not None else (0.5 * grid.shape[0], 0.5 * grid.shape[1])
        vox_p = vox_dir / f"{aid}.vox"
        glb_p = glb_dir / f"{aid}.glb"
        deep = export_static_voxel_glb(
            grid, pal, vox_p, glb_p, tile_vox=tile_vox, top_z_vox=top_z, center_vox_xy=center_xy
        )
        print(
            f"  {aid:22s} | {cat:10s} | tris={deep['triangles']:4d} | GLB={deep['glb_bytes']/1024:5.1f}KB "
            f"| Y=[{deep['world_min'][1]:+.2f}..{deep['world_max'][1]:+.2f}] | Khronos={deep['khronos_errors']}e/{deep['khronos_warnings']}w"
        )
        item = {
            "id": aid,
            "category": cat,
            "label": label,
            "glb": f"glb/{aid}.glb",
            "vox": f"vox/{aid}.vox",
            "triangles": deep["triangles"],
            "vertices": deep["vertices"],
            "draw_calls": deep["draw_calls"],
            "glb_bytes": deep["glb_bytes"],
            "world_min": deep["world_min"],
            "world_max": deep["world_max"],
            "khronos_errors": deep["khronos_errors"],
            "khronos_warnings": deep["khronos_warnings"],
            **gmeta,
        }
        manifest_items.append(item)

        if render_catalog:
            prev_p = prev_dir / f"{aid}.png"
            rc, _, err, _ = run_froxel([
                str(FROXEL_EXE), "run", "preview",
                "--glb", str(glb_p), "--path", str(prev_p),
                "--yaw", "-45", "--pitch", "35.264",
                "--orthographic", "true",
                "--width", "240", "--height", "240",
                "--background", "#222938", "--antialias", "false",
            ])
            if rc == 0:
                preview_rows.append((item, prev_p))

    manifest = {
        "schema_version": "1.0",
        "pack_name": "srpg_modular_terrain_pack",
        "tile_vox": tile_vox,
        "step_vox": step_vox,
        "tile_size_m": 1.0,
        "step_height_m": 0.5,
        "asset_count": len(manifest_items),
        "assets": manifest_items,
    }
    (out_root / "srpg_terrain_manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")

    if render_catalog and preview_rows:
        cols = 5
        rows = math.ceil(len(preview_rows) / cols)
        cell = 200
        pad = 10
        sheet = Image.new("RGB", (cols * (cell + pad) + pad, rows * (cell + 38) + pad + 34), (20, 24, 34))
        draw = ImageDraw.Draw(sheet)
        draw.text(
            (pad, 8),
            f"SRPG Modular Voxel Pack ({len(preview_rows)} Assets @ {tile_vox}vox/tile | Trees, Auto-Tile Rivers, Bridges | All Khronos 0 err)",
            fill=(238, 244, 255),
        )
        for idx, (item, pp) in enumerate(preview_rows):
            r, c = divmod(idx, cols)
            x = pad + c * (cell + pad)
            y = 34 + pad + r * (cell + 38)
            im = Image.open(pp).convert("RGB").resize((cell, cell), Image.Resampling.LANCZOS)
            sheet.paste(im, (x, y + 30))
            draw.text((x + 2, y), item["id"], fill=(255, 232, 165))
            draw.text((x + 2, y + 14), f"{item['triangles']}t {item['glb_bytes']/1024:.1f}KB", fill=(165, 225, 195))
        cat_path = out_root / "srpg_terrain_catalog.png"
        sheet.save(cat_path)
        print("Saved catalog contact sheet:", cat_path)

    return manifest


def main() -> None:
    ap = argparse.ArgumentParser(description="Build SRPG modular voxel terrain, cover trees, auto-tile rivers & bridges.")
    ap.add_argument("--out", type=Path, default=PROJECT_ROOT / "outputs" / "srpg_terrain", help="Output directory")
    ap.add_argument("--tile-vox", type=int, default=24, choices=[16, 24, 32], help="Voxels per 1.0m tile (default 24)")
    ap.add_argument("--no-catalog", action="store_true", help="Skip individual Froxel contact sheet previews")
    args = ap.parse_args()
    build_srpg_terrain_pack(args.out.resolve(), tile_vox=args.tile_vox, render_catalog=not args.no_catalog)


if __name__ == "__main__":
    main()
