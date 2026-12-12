"""水辺タイル v2（湖・湖岸・川）のビルド（GLB・EnvFX 水面分割・初期版との比較画像・指標）。

    .\\.venv\\Scripts\\python.exe scripts\\build_srpg_water_v2.py               # GLB + 水面分割 GLB + sidecar + 比較（Windows・Froxel）
    python scripts/build_srpg_water_v2.py --preview-only                     # 比較画像と指標だけ（Froxel・pygltflib 不要）

- 生成: scripts/procedural_water_tiles.py
- 静的 GLB: srpg_terrain_builder.export_static_voxel_glb（Froxel → 正規化 → Khronos 検証）→ <out>/glb/
- EnvFX 用: 静的 GLB を solid_bank / water_surface の 2 primitive に分け（build_envfx_water_fixtures と同じ
  分け方。面の内側のボクセルが water_ / wat_ の色なら水面）、隣に <asset_id>.envfx.json を置く → <out>/envfx/
  湖岸の outer / saddle はシェーダーに形状が無いので静的のまま。
- 高台・崖・高台の川・滝・河口も同じ流れで書き出す。滝は solid_bank / water_surface / waterfall_surface の
  3 primitive と、しぶきの anchor（E4 の river_waterfall と同じ位置）。河口は湖の面だけ water_surface。
- 比較画像: scripts/voxel_iso_preview.py の簡易クォータービュー（実機の代用。最終確認は quarter_viewer.exe）
- マップ例: 草原 v2 の中に湖（マーチングスクエアの岸）と川（直線・曲がり・T 字・湧き口）を置いた 8x7 マス、
  高台の源流 → 滝 → 川 → 河口 → 湖 の 10x8 マス（highland_layout）
"""
from __future__ import annotations

import argparse
import json
import math
import sys
import types
from pathlib import Path
from typing import Dict, List, Sequence, Tuple

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _paths import PROJECT_ROOT
import procedural_water_tiles as W
from procedural_grass_tiles import TILE_BUILDERS as GRASS_BUILDERS, luminance
from voxel_iso_preview import hstack, label, render_iso, vstack

T, S = W.T, W.S
OLD_FOR_NEW = {
    "lake_water_deep_v2_r0": "lake_water_deep",
    "lake_water_lily_v2_r0": "lake_water_lily",
    "lake_water_reeds_v2_r0": "lake_water_reeds",
    **{f"lake_water_shore_{k}_v2_r0": f"lake_water_shore_{k}" for k in W.SHORE_SDF},
    **{f"river_{k}_v2_r0": f"river_{k}" for k in W.RIVER_EDGES},
}
OLD_RIVER_SEEDS = dict(zip(("straight", "corner", "t_junction", "cross", "end"), range(801, 806)))  # E4 fixtures と同じ
GAMEPLAY = {"walkable": False, "move_cost": 99, "cover": "none", "blocks_los": False}


def gameplay_of(aid: str) -> dict:
    """マニフェストのゲーム用の値（初期版 srpg_terrain_builder の書き方に合わせる）。"""
    if aid.startswith("tile_plateau_"):
        return {"walkable": True, "move_cost": 1, "cover": "none", "blocks_los": False, "height_level": 1}
    if aid.startswith("cliff_step_"):
        return {"walkable": True, "move_cost": 1, "cover": "none", "blocks_los": False, "height_level": "split",
                "step_climb": 0, "step_drop": 2}
    if aid.startswith("cliff_"):   # 高い側と低い側の両方を歩ける。崖そのものは登れない（登り降りは坂タイル）
        return {"walkable": True, "move_cost": 1, "cover": "none", "blocks_los": False, "height_level": "split",
                "step_climb": 0, "step_drop": 2 if aid.startswith("cliff_tall_") else 1}
    if aid.startswith("ramp_"):    # 南（yaw で回る）の低い段から北の 1 段上へ歩いて上がる
        up = {0: "N", 90: "W", 180: "S", 270: "E"}[int(aid.rsplit("_r", 1)[1])]
        return {"walkable": True, "move_cost": 1, "cover": "none", "blocks_los": False, "height_level": "ramp",
                "step_climb": 1, "ramp_up": up}
    if aid == W.FILL_ASSET:
        return {"walkable": False, "stack_only": True}
    if aid.startswith("river_waterfall_"):
        return {**GAMEPLAY, "open_edges": ["N_high", "S_low"], "step_drop": 1}
    for kind in W.CROSSINGS:       # 橋・浅瀬: 岸の 2 辺（yaw 0 で東西）を結んで歩いて渡れる
        if aid.startswith((f"river_{kind}_", f"river_h1_{kind}_")):
            r = int(aid.rsplit("_r", 1)[1])
            out = {"walkable": True, "move_cost": 1 if kind == "bridge" else 2, "cover": "none", "blocks_los": False,
                   "span_axis": "W-E" if r in (0, 180) else "N-S", "overlay_on_river": False}
            return {**out, "height_level": 1} if aid.startswith("river_h1_") else out
    if aid.startswith("river_h1_"):
        return {**GAMEPLAY, "height_level": 1}
    return GAMEPLAY
NEW_PAL = {i + 1: c for i, c in enumerate(W.PALETTE)}


# ---------------------------------------------------------------------------
# 初期版
# ---------------------------------------------------------------------------
def _import_old():
    try:
        import srpg_terrain_builder as tb
    except ImportError:
        sys.modules.setdefault("pygltflib", types.ModuleType("pygltflib"))
        stub = types.ModuleType("run_phase6_mesh_opt")
        stub.inspect_glb_deep = stub.run_froxel = None
        sys.modules.setdefault("run_phase6_mesh_opt", stub)
        import srpg_terrain_builder as tb
    import procedural_lakeside_tiles as lk
    return tb, lk


LAKE_OFFSET = 100   # 初期版の湖パレットを 1 枚に混ぜるときのずらし


def old_tiles() -> Tuple[Dict[str, np.ndarray], Dict[int, Tuple[int, int, int]]]:
    """初期版の配列（湖畔パックは LAKE_OFFSET ずらした番号）と、混ぜたパレット。"""
    tb, lk = _import_old()
    pal = {i + 1: c for i, c in enumerate(tb.make_srpg_palette())}
    pal.update({i + 1 + LAKE_OFFSET: c for i, c in enumerate(lk.make_lakeside_palette()) if i < 120})
    shift = lambda g: np.where(g > 0, g.astype(np.int32) + LAKE_OFFSET, 0).astype(np.uint8)
    grids = {
        "lake_water_deep": shift(lk.build_lake_water_deep()),
        "lake_water_lily": shift(lk.build_lake_water_lily()),
        "lake_water_reeds": shift(lk.build_lake_water_reeds()),
        **{f"lake_water_shore_{k}": shift(getattr(lk, f"build_lake_water_shore_{k}")()) for k in W.SHORE_SDF},
        **{f"river_{k}": tb.build_river_tile(T, S, W.RIVER_EDGES[k], OLD_RIVER_SEEDS[k]) for k in W.RIVER_EDGES},
        "tile_grass_plain": tb.build_grass_plain(T, S),
        "tile_grass_flowers": tb.build_grass_flowers(T, S),
        "lake_grass_plain": shift(lk.build_lake_grass_plain()),
    }
    return grids, pal


# ---------------------------------------------------------------------------
# マップ例（草原の中の湖と川）
# ---------------------------------------------------------------------------
MAP_W, MAP_H = 8, 7
# 辺の種類とタイル選び（rot_corners / pick_shore / pick_river / SHORE_BASE）は water_autotile にある
from water_autotile import (SHORE_BASE, asset_id, check, edge_table, entry, random_layout, random_terrain,
                            random_terrain_levels, walk_regions, pick_river,  # noqa: E402
                            pick_shore, resolve, rot_corners)


RIVER_PATH = {   # (tx, ty) → ワールドで開いている辺。北端から南へ、T 字で西の湧き口と合流、曲がって東端へ
    (6, 6): {"N", "S"}, (6, 5): {"N", "S"}, (6, 4): {"N", "S", "W"}, (5, 4): {"E"},
    (6, 3): {"N", "S"}, (6, 2): {"N", "E"}, (7, 2): {"W", "E"},
}


def lake_vertices() -> np.ndarray:
    """頂点 (MAP_W+1)x(MAP_H+1) の陸 1 / 水 0。"""
    v = np.ones((MAP_W + 1, MAP_H + 1), dtype=int)
    for vx in range(MAP_W + 1):
        for vy in range(MAP_H + 1):
            if ((vx - 2.0) / 1.7) ** 2 + ((vy - 3.4) / 2.3) ** 2 < 1.0:
                v[vx, vy] = 0
    v[1, 5] = 1   # 北西に小さな岬（saddle / outer を出す）
    return v


def map_layout() -> List[List[Tuple[str, int]]]:
    """layout[ty][tx] = (タイル種別キー, 回転 k)。キーは 'grass:a' / 'deep' / 'lily' / 'shore:straight' / 'river:corner' など。"""
    v = lake_vertices()
    grass_cycle = ["grass:a", "grass:b", "grass:c", "grass:a", "grass:flowers", "grass:c", "grass:b"]
    out = []
    for ty in range(MAP_H):
        row = []
        for tx in range(MAP_W):
            if (tx, ty) in RIVER_PATH:
                kind, k = pick_river(RIVER_PATH[(tx, ty)])
                row.append((f"river:{kind}", k))
                continue
            c = (v[tx, ty + 1], v[tx + 1, ty + 1], v[tx + 1, ty], v[tx, ty])
            if sum(c) == 4:
                row.append((grass_cycle[(tx * 3 + ty * 5) % len(grass_cycle)], 0))
            elif sum(c) == 0:
                row.append(("lily" if (tx, ty) == (2, 4) else "reeds" if (tx, ty) == (1, 2) else "deep", 0))
            else:
                kind, k = pick_shore(c)
                row.append((f"shore:{kind}", k))
        out.append(row)
    return out


# ---------------------------------------------------------------------------
# 見本マップ 2: 高台の源流 → 滝 → 川 → 河口 → 湖（10x8 マス）
# ---------------------------------------------------------------------------
HL_W, HL_H = 10, 8


def highland_vertices() -> np.ndarray:
    """頂点 (HL_W+1)x(HL_H+1): 0 = 湖, 1 = 低い陸, 2 = 高台。北東の奥が高台、南西の手前が湖。"""
    v = np.ones((HL_W + 1, HL_H + 1), dtype=int)
    v[2:, 6:] = 2                     # 北の高台
    v[6:9, 5] = 2                     # 高台の張り出し（滝の上）
    v[0:5, 0:3] = 0                   # 南西の湖
    v[0:2, 3] = 0
    v[5, 0:2] = 0
    v[6, 0] = 0
    return v


def _path(cells: Sequence[Tuple[int, int]], rivers: Dict[Tuple[int, int], set]) -> None:
    """隣り合うマスの列を川でつなぐ。"""
    for a, b in zip(cells, cells[1:]):
        d = {(1, 0): "E", (-1, 0): "W", (0, 1): "N", (0, -1): "S"}[(b[0] - a[0], b[1] - a[1])]
        rivers.setdefault(a, set()).add(d)
        rivers.setdefault(b, set()).add({"E": "W", "W": "E", "N": "S", "S": "N"}[d])


def highland_rivers() -> Dict[Tuple[int, int], set]:
    """源流 A: 高台の東端から湧いて西へ、張り出しの滝で降り、草原を西へ。
    源流 B: 高台の西で湧いて南へ、崖の滝で降りて A に合流（T 字）。合流した川は湖岸の河口で湖へ。"""
    rivers: Dict[Tuple[int, int], set] = {}
    _path([(8, 7), (7, 7), (7, 6), (7, 5), (7, 4), (7, 3), (6, 3), (5, 3), (4, 3), (3, 3), (3, 2)], rivers)
    _path([(4, 7), (4, 6), (4, 5), (4, 4), (4, 3)], rivers)
    return rivers


def highland_layout() -> List[List[Tuple[str, int]]]:
    return resolve(highland_vertices(), highland_rivers(), seed=7)


# ---------------------------------------------------------------------------
# 見本マップ 3: 段 0〜3 の高台を坂でつなぐ（12x10 マス）
# ---------------------------------------------------------------------------
LEVELS_ROWS = """
3 3 3 3 4 4 4 4 4 4 4 4 4
3 3 3 3 4 4 4 4 4 4 4 4 4
3 3 3 3 3 3 3 3 4 4 4 4 4
2 2 2 3 3 3 3 3 3 3 3 3 3
2 2 2 2 2 2 2 2 3 3 3 3 3
1 1 1 2 2 2 2 2 2 2 3 3 3
1 1 1 1 1 2 2 2 2 2 3 3 3
0 0 1 1 1 1 1 1 1 1 3 3 3
0 0 0 1 1 1 1 1 1 1 3 3 3
0 0 0 0 0 0 1 1 1 1 1 1 1
0 0 0 0 0 0 0 1 1 1 1 1 1
"""


def levels_vertices() -> np.ndarray:
    """頂点 13x11（上の表は北が上）: 0 = 湖, v>=1 は段 v-1。北西の奥が段 3、南西の手前が湖、東の手前に 2 段の高い崖。"""
    rows = [[int(t) for t in r.split()] for r in LEVELS_ROWS.strip().splitlines()]
    return np.array(rows)[::-1].T


def levels_rivers() -> Dict[Tuple[int, int], set]:
    """段 3 の東で湧いて西へ、段ごとの滝で 3 回降り、草原を曲がって河口から湖へ。"""
    rivers: Dict[Tuple[int, int], set] = {}
    _path([(9, 9), (8, 9), (7, 9), (6, 9), (6, 8), (6, 7), (6, 6), (6, 5), (6, 4), (6, 3), (6, 2), (5, 2), (4, 2),
           (4, 1)], rivers)
    return rivers


# place_ramps(levels_vertices(), levels_rivers(), default_rng(0)) の結果を固定（川の両岸それぞれで段 0〜3 を全部つなぐ）
LEVELS_RAMPS = ((1, 5), (1, 7), (3, 4), (3, 9), (4, 6), (5, 8), (8, 3), (8, 5), (8, 7))


LEVELS_CROSSINGS = {(6, 4): "bridge"}    # 段 1 の高台の川に橋を架けて、川の東西を 1 つの歩ける領域にする


def levels_layout() -> List[List[Tuple[str, int, int]]]:
    return resolve(levels_vertices(), levels_rivers(), seed=3, ramps=set(LEVELS_RAMPS), crossings=LEVELS_CROSSINGS)


def _new_tile(key: str, k: int) -> np.ndarray:
    kind, _, sub = key.partition(":")
    if kind == "grass":
        idx = {n: W.C[n] for n in W.GRASS_V2_COLORS}
        name = {"a": "tile_grass_plain_v2", "b": "tile_grass_plain_v2b", "c": "tile_grass_plain_v2c",
                "flowers": "tile_grass_flowers_v2"}[sub]
        return GRASS_BUILDERS[name](idx)
    if kind == "deep":
        return W.build_lake_deep_v2(k * 90)
    if kind == "lily":
        return W.build_lake_lily_v2(k * 90)
    if kind == "reeds":
        return W.build_lake_reeds_v2(k * 90)
    if kind == "shore":
        return W.build_lake_shore_v2(sub, k * 90)
    if kind == "plateau":
        return W.build_plateau_v2(sub)
    if kind == "cliff":
        return W.build_cliff_v2(sub, k * 90)
    if kind == "cliff2":
        return W.build_cliff_v2(sub, k * 90, drop=2)
    if kind == "ramp":
        return W.build_ramp_v2(k * 90)
    if kind == "step":
        return W.build_step_v2(sub)
    if sub in W.CROSSINGS:
        return W.build_river_crossing_v2(sub, k * 90, high=kind == "riverh")
    if kind == "riverh":
        return W.build_river_h1_v2(sub, k * 90)
    if kind == "waterfall":
        return W.build_waterfall_v2(k * 90)
    if kind == "mouth":
        return W.build_mouth_v2(k * 90)
    return W.build_river_v2(sub, k * 90)


def _old_tile(key: str, old: Dict[str, np.ndarray]) -> np.ndarray:
    kind, _, sub = key.partition(":")
    if kind == "grass":
        return old["tile_grass_flowers" if sub == "flowers" else "tile_grass_plain"]
    if kind in ("deep", "lily", "reeds"):
        return old[f"lake_water_{kind}"]
    if kind == "shore":
        return old[f"lake_water_shore_{sub}"]
    return old[f"river_{sub}"]


def assemble(layout, tile_of, fill: bool = True) -> np.ndarray:
    """layout[ty][tx] の各マスを回転して置いた 1 枚の配列（ワールドの向き）。マスは (キー, k) か (キー, k, base)。
    base 段のマスは base × S vox 持ち上げ、fill なら下を埋め土（terrain_fill_v2）で段 0 まで埋める。"""
    tiles = {}
    mw, mh = len(layout[0]), len(layout)
    for ty, row in enumerate(layout):
        for tx, e in enumerate(row):
            key, k, base = entry(e)
            tiles[(tx, ty)] = (np.rot90(tile_of(key, k), k, axes=(0, 1)), base)
    zmax = max(t.shape[2] + base * S for t, base in tiles.values())
    out = np.zeros((mw * T, mh * T, zmax), dtype=np.uint8)
    rock = W.build_fill_v2() if fill else None
    for (tx, ty), (t, base) in tiles.items():
        xs, ys = slice(tx * T, (tx + 1) * T), slice(ty * T, (ty + 1) * T)
        if fill:
            for b in range(base):
                out[xs, ys, b * S:(b + 1) * S] = rock
        out[xs, ys, base * S:base * S + t.shape[2]] = np.where(t > 0, t, out[xs, ys, base * S:base * S + t.shape[2]])
    return out


def assemble_rows(rows) -> np.ndarray:
    """v2 タイルだけの小さな配置（近景・テスト用）。"""
    return assemble(rows, _new_tile)


def top_surface(g: np.ndarray) -> Tuple[np.ndarray, np.ndarray]:
    """(最上面の色番号, 最上面の z)。飾りより下の地形だけを見たいときは g を切ってから渡す。"""
    occ = g > 0
    z = np.where(occ.any(axis=2), g.shape[2] - 1 - np.argmax(occ[:, :, ::-1], axis=2), -1)
    col = np.take_along_axis(g, np.clip(z, 0, None)[..., None], axis=2)[..., 0]
    return np.where(z >= 0, col, 0), z


def seam_ratio(field: np.ndarray, pal: Dict[int, Tuple[int, int, int]]) -> float:
    """地面の最上面（z <= S-1）の輝度の、マス境界をまたぐ差の平均 ÷ マス内の隣接差の平均。1 に近いほど継ぎ目が見えない。"""
    ground = field[:, :, :S].copy()
    col, z = top_surface(ground)
    lut = np.zeros(256)
    for i, c in pal.items():
        lut[i] = luminance(c)
    lum = lut[col] + 0.0 * z
    land = z == S - 1
    dx = np.abs(np.diff(lum, axis=0))
    ok = land[1:, :] & land[:-1, :]
    seam = np.zeros_like(dx, bool)
    seam[T - 1::T, :] = True
    across = dx[seam & ok].mean()
    inside = dx[~seam & ok].mean()
    dy = np.abs(np.diff(lum, axis=1))
    oky = land[:, 1:] & land[:, :-1]
    seamy = np.zeros_like(dy, bool)
    seamy[:, T - 1::T] = True
    across = (across + dy[seamy & oky].mean()) / 2
    inside = (inside + dy[~seamy & oky].mean()) / 2
    return float(across / inside)


# ---------------------------------------------------------------------------
# 指標
# ---------------------------------------------------------------------------
def _lab(rgb) -> np.ndarray:
    c = np.asarray(rgb, float) / 255.0
    c = np.where(c > 0.04045, ((c + 0.055) / 1.055) ** 2.4, c / 12.92)
    m = np.array([[0.4124, 0.3576, 0.1805], [0.2126, 0.7152, 0.0722], [0.0193, 0.1192, 0.9505]])
    xyz = (m @ c) / np.array([0.95047, 1.0, 1.08883])
    f = np.where(xyz > 0.008856, np.cbrt(xyz), 7.787 * xyz + 16 / 116)
    return np.array([116 * f[1] - 16, 500 * (f[0] - f[1]), 200 * (f[1] - f[2])])


def delta_e(a, b) -> float:
    return float(np.linalg.norm(_lab(a) - _lab(b)))


def water_top(g: np.ndarray, pal, lake: bool):
    """水面（湖 z=7 / 川 z=8 の水色ボクセルで、上が空いているもの）の色番号の配列。"""
    z = W.LAKE_Z if lake else W.RIVER_Z
    names = W.LAKE_WATER if lake else W.RIVER_WATER
    rgbs = {tuple(W.WATER_V2_COLORS[n]) for n in names}
    layer, above = g[:, :, z], g[:, :, z + 1]
    is_water = np.vectorize(lambda v: v > 0 and tuple(pal[int(v)]) in rgbs)(layer)
    return layer[is_water & (above == 0)]


def tile_metrics(g: np.ndarray, pal, lake: bool) -> dict:
    surf = water_top(g, pal, lake)
    mean = np.mean([pal[int(v)] for v in surf], axis=0) if len(surf) else np.zeros(3)
    target = W.LAKE_MEAN if lake else W.RIVER_MEAN
    occ = g > 0
    return {
        "water_cells": int(len(surf)),
        "water_colors": int(len(np.unique(surf))),
        "water_mean_rgb": [round(float(v), 1) for v in mean],
        "water_mean_dE_to_shader_mean": round(delta_e(mean, target), 2) if len(surf) else None,
        "colors_total": int(len(np.unique(g[occ]))),
        "voxels_above_ground": int((g[:, :, S:] > 0).sum()),
        "tris_est_color_greedy": W.estimate_greedy_triangles(g, by_color=True),
    }


# ---------------------------------------------------------------------------
# 比較画像
# ---------------------------------------------------------------------------
def comparison(out_dir: Path) -> dict:
    out_dir.mkdir(parents=True, exist_ok=True)
    old, old_pal = old_tiles()
    builders = W.tile_builders()
    new = {k: builders[k]() for k in OLD_FOR_NEW}

    def pair(ok, nk):
        return hstack([label(render_iso(old[ok], old_pal, 7), f"{ok} (initial)"),
                       label(render_iso(new[nk], NEW_PAL, 7), f"{nk.replace('_r0', '')} (new)")])

    lake_keys = [k for k in OLD_FOR_NEW if k.startswith("lake_")]
    river_keys = [k for k in OLD_FOR_NEW if k.startswith("river_")]
    vstack([pair(OLD_FOR_NEW[k], k) for k in lake_keys[:4]]).save(out_dir / "compare_lake_tiles_1.png")
    vstack([pair(OLD_FOR_NEW[k], k) for k in lake_keys[4:]]).save(out_dir / "compare_lake_tiles_2.png")
    vstack([pair(OLD_FOR_NEW[k], k) for k in river_keys]).save(out_dir / "compare_river_tiles.png")

    layout = map_layout()
    new_map = assemble(layout, _new_tile)
    old_map = assemble(layout, lambda key, k: _old_tile(key, old))
    old_img = render_iso(old_map, old_pal, 3.2)
    new_img = render_iso(new_map, NEW_PAL, 3.2)
    vstack([label(old_img, "initial: grass + lakeside shore + river (same layout)"),
            label(new_img, "new: grass v2 + water v2 (rotation variants keep grass aligned)")]).save(out_dir / "compare_map.png")
    new_img.save(out_dir / "map_v2.png")
    for k in ("lake_water_shore_inner_v2_r0", "lake_water_lily_v2_r0", "river_corner_v2_r0", "river_end_v2_r0",
              "lake_water_shore_straight_v2_r0", "river_t_junction_v2_r0"):
        render_iso(new[k] if k in new else builders[k](), NEW_PAL, 14).save(out_dir / f"{k.replace('_r0', '')}_closeup.png")
    # 回転違い（同じ岸の形・違う草）
    hstack([label(render_iso(builders[f"lake_water_shore_inner_v2_r{r}"](), NEW_PAL, 6), f"inner r{r}")
            for r in W.ROTATIONS]).save(out_dir / "shore_inner_rotation_variants.png")

    report = {
        "initial": {k: tile_metrics(old[OLD_FOR_NEW[k]], old_pal, k.startswith("lake_")) for k in OLD_FOR_NEW},
        "new": {k: tile_metrics(new[k], NEW_PAL, k.startswith("lake_")) for k in OLD_FOR_NEW},
        "map_seam_ratio": {"initial": round(seam_ratio(old_map, old_pal), 3),
                           "new": round(seam_ratio(new_map, NEW_PAL), 3)},
        "deep_tile_self_seam": {"initial": round(_self_seam(old["lake_water_deep"], old_pal, W.LAKE_Z), 3),
                                "new": round(_self_seam(new["lake_water_deep_v2_r0"], NEW_PAL, W.LAKE_Z), 3)},
    }
    report["reuse"] = reuse_previews(out_dir)
    report["highland"] = highland_previews(out_dir)
    report["levels"] = levels_previews(out_dir)
    (out_dir / "metrics.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    (out_dir / "water_v2_edges.json").write_text(json.dumps(edge_table(), indent=2, ensure_ascii=False), encoding="utf-8")
    return report


DECOR_TALL = ("reed_dk", "reed_mid", "reed_tip", "cattail")


def terrain_top(field: np.ndarray) -> Tuple[np.ndarray, np.ndarray]:
    """(地形の最上面の色番号, z)。列の段 L は「L*S+2 段より上、(L+1)*S 未満に葦以外の地形がある最大の L」で決め、
    z < (L+1)*S で最上面を見る（草の房・花・葦などの飾りは数えない）。"""
    tall = np.isin(field, [W.C[n] for n in DECOR_TALL])
    solid = (field > 0) & ~tall
    level = np.zeros(field.shape[:2], dtype=int)
    for lv in range(1, field.shape[2] // S + 1):
        band = solid[:, :, lv * S + 2:(lv + 1) * S]
        if band.shape[2]:
            level = np.where(band.any(axis=2), lv, level)
    col = np.zeros(field.shape[:2], dtype=field.dtype)
    z = np.zeros(field.shape[:2], dtype=int)
    for lv in np.unique(level):
        c, zz = top_surface(field[:, :, :(lv + 1) * S])
        m = level == lv
        col[m], z[m] = c[m], zz[m]
    return col, z


def seam_all(field: np.ndarray, pal) -> float:
    """seam_ratio の水面込み版: 上面の輝度の、マス境界をまたぐ差 ÷ マス内の差（高台は高台の地面で見る）。"""
    col, _ = terrain_top(field)
    lut = np.zeros(256)
    for i, c in pal.items():
        lut[i] = luminance(c)
    lum = lut[col]
    r = []
    for ax in (0, 1):
        d = np.abs(np.diff(lum, axis=ax))
        m = np.zeros_like(d, bool)
        if ax == 0:
            m[T - 1::T, :] = True
        else:
            m[:, T - 1::T] = True
        r.append(d[m].mean() / d[~m].mean())
    return float(np.mean(r))


def reuse_previews(out_dir: Path) -> dict:
    """今回の配置以外で使ったとき: ランダムな湖岸・川網、湖の内側の yaw を散らした並び。"""
    imgs, seams = [], {}
    for seed, water, river_p in ((0, 0.45, 0.45), (2, 0.35, 0.5), (101, 0.0, 0.6)):
        layout = random_layout(8, 6, seed, water, river_p)
        assert not check(layout)
        field = assemble(layout, _new_tile)
        seams[f"seed{seed}"] = round(seam_all(field, NEW_PAL), 3)
        imgs.append(label(render_iso(field, NEW_PAL, 2.6),
                          f"random layout seed {seed} (water {water}, river {river_p}): seam {seams[f'seed{seed}']}"))
    vstack(imgs).save(out_dir / "reuse_random_layouts.png")
    # 湖の内側を yaw バラバラに置く: 旧（yaw 0 用の 1 枚を回す）と、yaw ごとの版を選ぶ（_r<yaw>）
    yaws = [[0, 1, 0, 3], [2, 3, 1, 0], [1, 0, 2, 2]]
    kinds = [["deep", "deep", "lily", "deep"], ["reeds", "deep", "deep", "lily"], ["deep", "lily", "deep", "reeds"]]
    rotated = assemble([[(kinds[y][x], 0) for x in range(4)] for y in range(3)], _new_tile)
    rotated_bad = np.zeros_like(rotated)
    for y in range(3):
        for x in range(4):
            tile = rotated[x * T:(x + 1) * T, y * T:(y + 1) * T]
            rotated_bad[x * T:(x + 1) * T, y * T:(y + 1) * T] = np.rot90(tile, yaws[y][x], axes=(0, 1))
    variants = assemble([[(kinds[y][x], yaws[y][x]) for x in range(4)] for y in range(3)], _new_tile)
    seams["lake_fill_rotated_r0_tile"] = round(seam_all(rotated_bad, NEW_PAL), 3)
    seams["lake_fill_yaw_variants"] = round(seam_all(variants, NEW_PAL), 3)
    hstack([label(render_iso(rotated_bad, NEW_PAL, 4), f"yaw 0 tile rotated: seam {seams['lake_fill_rotated_r0_tile']}"),
            label(render_iso(variants, NEW_PAL, 4), f"_r<yaw> variants: seam {seams['lake_fill_yaw_variants']}")]
           ).save(out_dir / "reuse_lake_fill_yaw.png")
    return seams


def highland_previews(out_dir: Path) -> dict:
    """高台・崖・滝・河口: 見本マップ、タイル一覧、近景、ランダムな地形（高さつき）。"""
    out: dict = {}
    layout = highland_layout()
    field = assemble(layout, _new_tile)
    out["map_seam_all"] = round(seam_all(field, NEW_PAL), 3)
    render_iso(field, NEW_PAL, 3.0).save(out_dir / "highland_map.png")
    builders = W.tile_builders()
    row = lambda ids, sc: hstack([label(render_iso(builders[i](), NEW_PAL, sc), i.replace("_r0", "")) for i in ids])
    vstack([row([f"cliff_{k}_v2_r0" for k in W.CLIFF_KINDS], 6),
            row(["tile_plateau_grass_v2", "river_h1_end_v2_r0", "river_h1_straight_v2_r0", "river_h1_corner_v2_r0"], 6),
            row(["river_waterfall_v2_r0", "river_mouth_v2_r0", "river_end_v2_r0"], 6)]).save(out_dir / "highland_tiles.png")
    for i in ("river_waterfall_v2_r0", "river_mouth_v2_r0", "river_h1_end_v2_r0", "cliff_straight_v2_r0"):
        render_iso(builders[i](), NEW_PAL, 14).save(out_dir / f"{i.replace('_r0', '')}_closeup.png")
    imgs = []
    for seed in (1, 3, 8):
        _, _, lay = random_terrain(9, 7, seed, springs=4)
        assert not check(lay)
        f = assemble(lay, _new_tile)
        out[f"random_seed{seed}_seam_all"] = round(seam_all(f, NEW_PAL), 3)
        imgs.append(label(render_iso(f, NEW_PAL, 2.4), f"random terrain seed {seed}: seam {out[f'random_seed{seed}_seam_all']}"))
    vstack(imgs).save(out_dir / "highland_random_terrain.png")
    return out


def walk_summary(layout) -> dict:
    """歩けるつながり（walk_regions）ごとの、含む段（坂は r<base>）。"""
    comp = walk_regions(layout)
    out: Dict[int, set] = {}
    for (tx, ty), i in comp.items():
        key, _, base = entry(layout[ty][tx])
        lv = f"r{base}" if key == "ramp" else str(base + (1 if key.startswith(("plateau", "riverh")) else 0))
        out.setdefault(i, set()).add(lv)
    return {"regions": len(out), "levels_per_region": sorted(sorted(v) for v in out.values())}


def levels_previews(out_dir: Path) -> dict:
    """坂・段違い: 見本マップ（段 0〜3）、タイル一覧、近景、ランダムな多段地形。"""
    out: dict = {}
    layout = levels_layout()
    assert not check(layout)
    field = assemble(layout, _new_tile)
    out["map_seam_all"] = round(seam_all(field, NEW_PAL), 3)
    out["map_walk"] = walk_summary(layout)
    render_iso(field, NEW_PAL, 2.8).save(out_dir / "levels_map.png")
    builders = W.tile_builders()
    row = lambda ids, sc: hstack([label(render_iso(builders[i](), NEW_PAL, sc), i.replace("_r0", "")) for i in ids])
    steps = ["cliff_step_" + c + "_v2" for c in ("1220", "0012", "1201", "0122", "2101", "0210")]
    vstack([row([f"ramp_grass_v2_r{r}" for r in W.ROTATIONS], 5),
            row([f"cliff_tall_{k}_v2_r0" for k in W.CLIFF_KINDS], 5),
            row(steps[:3], 5), row(steps[3:], 5)]).save(out_dir / "levels_tiles.png")
    for i in ("ramp_grass_v2_r0", "cliff_tall_straight_v2_r0", "cliff_step_1220_v2"):
        render_iso(builders[i](), NEW_PAL, 12).save(out_dir / f"{i.replace('_r0', '')}_closeup.png")
    imgs = []
    for lv, seed, smooth, high in ((3, 1, 7, 0.6), (3, 4, 7, 0.6), (2, 2, 9, 0.5)):
        _, _, _, lay = random_terrain_levels(11, 9, seed, levels=lv, smooth=smooth, high=high)
        assert not check(lay)
        f = assemble(lay, _new_tile)
        name = f"random_levels{lv}_seed{seed}"
        out[name + "_seam_all"] = round(seam_all(f, NEW_PAL), 3)
        out[name + "_walk"] = walk_summary(lay)
        imgs.append(label(render_iso(f, NEW_PAL, 2.2), f"random terrain, {lv + 1} levels, seed {seed}: "
                                                       f"seam {out[name + '_seam_all']}"))
    vstack(imgs).save(out_dir / "levels_random_terrain.png")
    return out


def _self_seam(g: np.ndarray, pal, z: int) -> float:
    """同じタイルを 2x2 に並べたときの、境界をまたぐ色違いの割合 ÷ タイル内の隣接色違いの割合。"""
    top = np.tile(g[:, :, z], (2, 2))
    diff_x = top[1:, :] != top[:-1, :]
    seam = diff_x[T - 1, :].mean()
    inside = np.delete(diff_x, T - 1, axis=0).mean()
    return float(seam / max(inside, 1e-9))


# ---------------------------------------------------------------------------
# GLB（Windows・Froxel）
# ---------------------------------------------------------------------------
def build_glbs(out_dir: Path) -> list:
    from srpg_terrain_builder import export_static_voxel_glb
    pal = list(W.PALETTE) + [(0, 0, 0)] * (255 - len(W.PALETTE))
    items = []
    edges = edge_table()
    for aid, fn in W.tile_builders().items():
        g = fn()
        deep = export_static_voxel_glb(g, pal, out_dir / "vox" / f"{aid}.vox", out_dir / "glb" / f"{aid}.glb",
                                       tile_vox=T, top_z_vox=float(S), center_vox_xy=(T / 2, T / 2), ao_strength=0.24)
        shape = W.water_shape_of(aid)
        item = {"id": aid, "category": "water", "glb": f"glb/{aid}.glb", "water_shape": shape,
                "replaces": OLD_FOR_NEW.get(aid), **edges[aid], **gameplay_of(aid),
                **{k: deep[k] for k in ("triangles", "vertices", "glb_bytes", "khronos_errors", "khronos_warnings")}}
        if shape:
            item["envfx_glb"] = f"envfx/{aid}.glb"
            item["envfx_sidecar"] = f"envfx/{aid}.envfx.json"
            split_water_glb(out_dir / "glb" / f"{aid}.glb", g, out_dir / "envfx" / f"{aid}.glb", shape)
        items.append(item)
        print(f"  {aid:36s} tris={deep['triangles']:5d} Khronos={deep['khronos_errors']}e/{deep['khronos_warnings']}w"
              f" envfx={shape}")
    (out_dir / "water_v2_manifest.json").write_text(
        json.dumps({"tile_vox": T, "step_vox": S, "rotation_note": "_r{deg} は yaw deg で置く前提。sides が同じ種類の辺どうしを隣り合わせる（water_autotile.py）",
                    "assets": items},
                   indent=2), encoding="utf-8")
    return items


def split_water_glb(src: Path, grid: np.ndarray, dst: Path, shape: str) -> None:
    """静的 GLB を solid_bank / water_surface に分けて書き、sidecar を添える（build_envfx_water_fixtures と同じ形式）。"""
    from pygltflib import GLTF2
    from build_envfx_fixtures import write_palette_glb
    from build_envfx_water_fixtures import _write_sidecar
    from envfx_schema import validate_envfx_sidecar  # noqa: F401  (_write_sidecar が検証する)
    from run_phase6_mesh_opt import _read_accessor_np

    glb = GLTF2().load(str(src))
    primitive, = glb.meshes[0].primitives
    blob = glb.binary_blob()
    position, normal, uv = [_read_accessor_np(glb, blob, a) for a in
                            (primitive.attributes.POSITION, primitive.attributes.NORMAL, primitive.attributes.TEXCOORD_0)]
    tris = _read_accessor_np(glb, blob, primitive.indices).reshape(-1, 3)
    # glTF (X, Y, Z) m → 格子 (x, y, z) vox: x = X*24 + 12, y = 12 - Z*24（北が -Z）, z = Y*24 + S
    centers = position[tris].mean(axis=1)
    n = normal[tris[:, 0]]
    cv = np.stack([centers[:, 0] * T + T / 2, T / 2 - centers[:, 2] * T, centers[:, 1] * T + S], axis=1)
    nv = np.stack([n[:, 0], -n[:, 2], n[:, 1]], axis=1)
    waterfall = shape == "river_waterfall"
    parts = W.classify_water_faces(grid, cv, nv, lake=shape.startswith("lake_"), waterfall=waterfall)
    buffers = []
    for part in ((0, 1, 2) if waterfall else (0, 1)):
        verts, idx = np.unique(tris[parts == part], return_inverse=True)
        buffers.append((position[verts], normal[verts], uv[verts], idx.ravel().tolist()))
    image = glb.images[glb.textures[glb.materials[primitive.material].pbrMetallicRoughness.baseColorTexture.index].source]
    view = glb.bufferViews[image.bufferView]
    dst.parent.mkdir(parents=True, exist_ok=True)
    semantics = ("solid_bank", "water_surface") + (("waterfall_surface",) if waterfall else ())
    write_palette_glb(dst, buffers, semantics, blob[view.byteOffset:view.byteOffset + view.byteLength])
    _write_sidecar(dst, shape, semantics)    # 滝は waterfall_base / waterfall_lip のしぶきも付く（E4 と同じ位置）
    if shape.startswith("river_") and not waterfall:
        _write_sidecar(dst, shape, semantics, reverse=True)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--out", type=Path, default=PROJECT_ROOT / "outputs" / "srpg_water_v2")
    ap.add_argument("--preview-only", action="store_true", help="GLB を作らず比較画像と指標だけ出す")
    args = ap.parse_args()
    if not args.preview_only:
        build_glbs(args.out)
    report = comparison(args.out / "previews")
    for side in ("initial", "new"):
        for k, m in report[side].items():
            print(f"{side:8s} {k:34s} {m}")
    print("map seam ratio", report["map_seam_ratio"], "deep self seam", report["deep_tile_self_seam"])


if __name__ == "__main__":
    main()
