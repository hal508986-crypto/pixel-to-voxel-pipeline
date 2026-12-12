"""水辺タイル v2（湖・湖岸・川）。草原 v2 とつながる、24 vox/m の SRPG タイル。

方針（docs/research/water-tiles-v2/README.md の評価基準）:
- 水面の形と高さは初期版と同じ。湖面は z=7 の上面（Y = -4/24）、川面は z=8 の上面（Y = -0.125）。
  湖岸の水域は procedural_lakeside_tiles._build_sdf_shore と同じ距離場＋うねり、川の水路は
  srpg_terrain_builder._river_sdf_channel と同じ。EnvFX の水面シェーダー（voxel_lit.fs の lakeBank /
  riverField）が岸の泡線を同じ式で描くので、ここを変えると ON で岸と泡がずれる。
- 陸地は草原 v2（build_grass_plain_v2）そのもの。マップ上で yaw k×90° に置く前提で、草の柄を
  逆回転して焼いた回転違い（_r0/_r90/_r180/_r270）を作る。置いたあとの草はワールドの向きで
  草原 v2 と同じになり、隣の草原タイルと 1 vox 単位で連続する。水域・岸の形は回転違いでも同じ
  （ローカル座標の正本）なので、EnvFX の water_shape はそのまま使える。
- 岸の断面は、岸からの距離と 24 周期ノイズで決める（砂浜〜小石の段〜土の崖）。タイルの外周
  3 vox では断面を距離だけの決まった形に寄せるので、どの岸タイル同士でも縁で揃う。
- 水面の焼き込み色（EnvFX OFF のときに見える色）も 24 周期。湖は横長のさざ波とグリント、川は
  流れ方向に伸びた筋。開口の外周 3 vox は断面だけの決まった帯にそろえる。平均色は
  シェーダーの遠景平均（lakeMean / riverMean）へ寄せる。
- 飾り（葦・ガマ・睡蓮・岩・小石）はタイルの外周 2 vox に置かない。

座標: g[x, y, z]（x = 東、y = 北、z = 上）。パレット番号 0 は空。
"""
from __future__ import annotations

import math
import sys
from pathlib import Path
from typing import Callable, Dict, List, Sequence, Tuple

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
from procedural_grass_tiles import (GRASS_V2_COLORS, S, T, _hash, _xy, build_grass_plain_v2,
                                    estimate_greedy_triangles)

HEIGHT = S + 11         # 葦の穂先まで
LAKE_Z = 7              # 湖面のボクセル（上面 Y = -4/24 m）
RIVER_Z = 8             # 川面のボクセル（上面 Y = -0.125 m）
RIVER_BED = 4
EDGE_KEEP = 2           # 飾りを置かない外周
ROTATIONS = (0, 90, 180, 270)

# 水色は初期版と同じ RGB（EnvFX のシェーダーが同じ値をランプに持つ）。名前の接頭辞 water_ / wat_ が
# 水面プリミティブ分離の目印（build_envfx_water_fixtures._water_parts と同じ規約）。
WATER_V2_COLORS: Dict[str, Tuple[int, int, int]] = {
    **GRASS_V2_COLORS,
    # 湖（procedural_lakeside_tiles.LAKE_PALETTE と同値）
    "water_deep": (32, 106, 146),
    "water_mid": (44, 134, 168),
    "water_teal": (58, 158, 178),
    "water_shal": (88, 182, 188),
    "water_glint": (156, 222, 232),
    "water_foam": (206, 240, 246),
    # 川（srpg_terrain_builder.SRPG_PALETTE と同値）
    "wat_deep": (24, 72, 122),
    "wat_mid": (38, 114, 168),
    "wat_light": (74, 164, 212),
    "wat_foam": (194, 236, 248),
    # 岸
    "mud": (70, 60, 52),
    "sand_wet": (120, 104, 84),
    "sand_dk": (156, 136, 104),
    "sand_mid": (188, 168, 126),
    "sand_hi": (214, 198, 154),
    "pebble_warm": (150, 138, 118),
    "moss": (92, 126, 70),
    # 水草（LAKE_PALETTE と同値）
    "lily_dk": (54, 118, 58),
    "lily_mid": (82, 156, 74),
    "lily_hi": (124, 192, 96),
    "reed_dk": (64, 104, 52),
    "reed_mid": (98, 144, 68),
    "reed_tip": (158, 176, 92),
    "cattail": (118, 72, 46),
    # 遮蔽物（木・茂み・橋）。末尾に足すので既存の番号は変わらない
    "wood_deep": (62, 44, 34),
    "wood_dk": (96, 68, 46),
    "wood_mid": (138, 98, 64),
    "wood_hi": (178, 136, 90),
    "bark_dk": (56, 42, 36),
    "bark_mid": (86, 64, 48),
    "bark_hi": (118, 90, 64),
    "leaf_deep": (28, 60, 54),
    "leaf_dk": (40, 84, 64),
    "leaf_mid": (60, 112, 70),
    "leaf_hi": (96, 146, 80),
    "leaf_sun": (142, 178, 94),
    "pine_dk": (24, 54, 52),
    "pine_mid": (36, 76, 62),
    "pine_hi": (60, 104, 74),
}
LAKE_WATER = ("water_deep", "water_mid", "water_teal", "water_shal", "water_glint", "water_foam")
RIVER_WATER = ("wat_deep", "wat_mid", "wat_light", "wat_foam")
# voxel_lit.fs の遠景平均（OFF の面積比から出した値）
LAKE_MEAN = (56.0, 142.0, 168.0)
RIVER_MEAN = (44.2, 111.9, 162.2)


def make_water_palette() -> Tuple[Dict[str, int], List[Tuple[int, int, int]]]:
    names = list(WATER_V2_COLORS)
    return {n: i + 1 for i, n in enumerate(names)}, [WATER_V2_COLORS[n] for n in names]


C, PALETTE = make_water_palette()


# ---------------------------------------------------------------------------
# ノイズ
# ---------------------------------------------------------------------------
def pnoise(X, Y, cx: int, cy: int, seed: int) -> np.ndarray:
    """横 cx・縦 cy の格子の値ノイズ（0..1）。24 周期で回り込む。"""
    nx, ny = T // cx, T // cy
    gx, gy = np.asarray(X, float) / cx, np.asarray(Y, float) / cy
    ix, iy = np.floor(gx).astype(np.int64), np.floor(gy).astype(np.int64)
    fx, fy = gx - ix, gy - iy
    fx, fy = fx * fx * (3 - 2 * fx), fy * fy * (3 - 2 * fy)
    h = lambda a, b: _hash(a % nx, b % ny, 0, seed)
    top = h(ix, iy) + (h(ix + 1, iy) - h(ix, iy)) * fx
    bot = h(ix, iy + 1) + (h(ix + 1, iy + 1) - h(ix, iy + 1)) * fx
    return top + (bot - top) * fy


def edge_distance() -> np.ndarray:
    X, Y = _xy()
    return np.minimum(np.minimum(X, T - 1 - X), np.minimum(Y, T - 1 - Y))


def edge_lock() -> np.ndarray:
    """外周 2 vox で 1、5 vox 以上内側で 0。縁の断面を決まった形に寄せる重み。"""
    return np.clip((4.0 - edge_distance()) / 3.0, 0.0, 1.0)


def _quantile_bands(v: np.ndarray, shares: Sequence[float]) -> np.ndarray:
    """v の小さい順に shares の割合で 0,1,2,… の帯番号を振る（面積比をぴったり合わせる）。"""
    order = np.argsort(v, axis=None, kind="stable")
    out = np.empty(v.size, dtype=np.int64)
    cuts = np.round(np.cumsum(shares) * v.size).astype(int)
    start = 0
    for band, stop in enumerate(cuts):
        out[order[start:stop]] = band
        start = stop
    out[order[start:]] = len(shares) - 1
    return out.reshape(v.shape)


# ---------------------------------------------------------------------------
# 水域（初期版と同じ式）
# ---------------------------------------------------------------------------
SHORE_SDF: Dict[str, Callable] = {
    # 北が陸（y >= 12）、南が水
    "straight": lambda x, y: y - 12.0,
    # 南東の角 (24, 0) を中心に半径 12 の入り江
    "inner": lambda x, y: np.hypot(x - 24.0, y - 0.0) - 12.0,
    # 北西の角 (0, 24) を中心に半径 12 の岬
    "outer": lambda x, y: 12.0 - np.hypot(x - 0.0, y - 24.0),
    # 北西と南東の岬が向かい合う
    "saddle": lambda x, y: np.maximum(12.0 - np.hypot(x, y - 24.0), 12.0 - np.hypot(x - 24.0, y)),
}
SHORE_ORIGINAL = {k: f"lake_water_shore_{k}" for k in SHORE_SDF}
SHORE_ENVFX = {"straight": "lake_water_shore_straight", "inner": "lake_water_shore_inner"}  # outer/saddle は静的


def shore_distance(kind: str) -> np.ndarray:
    """陸を正とする岸までの距離（vox）。_build_sdf_shore と同じうねり付き。<= 0 が水。"""
    X, Y = _xy()
    fade = np.clip(edge_distance() / 4.0, 0.0, 1.0)
    wiggle = fade * (0.95 * np.sin(X * 0.42 + Y * 0.29) + 0.65 * np.cos(Y * 0.37 - X * 0.21))
    return SHORE_SDF[kind](X + 0.5, Y + 0.5) + wiggle


RIVER_EDGES: Dict[str, Tuple[str, ...]] = {
    "straight": ("N", "S"),
    "corner": ("N", "E"),
    "t_junction": ("N", "E", "W"),
    "cross": ("N", "E", "S", "W"),
    "end": ("S",),
}


def river_sd(edges: Sequence[str], half_w: float = 0.5) -> np.ndarray:
    """srpg_terrain_builder._river_sdf_channel を配列で（u, v は [-1, 1]、負が水）。"""
    X, Y = _xy()
    u, v = (X + 0.5) / T * 2 - 1, (Y + 0.5) / T * 2 - 1
    e = set(edges)
    if e == {"N", "E"}:
        return np.abs(np.hypot(u - 1.0, v - 1.0) - 1.0) - half_w
    if e == {"N", "S"}:
        return np.abs(u) - half_w
    d = []
    if "N" in e:
        d.append(np.hypot(u, np.maximum(0.0, -v)) - half_w)
    if "S" in e:
        d.append(np.hypot(u, np.maximum(0.0, v)) - half_w)
    if "E" in e:
        d.append(np.hypot(np.maximum(0.0, -u), v) - half_w)
    if "W" in e:
        d.append(np.hypot(np.maximum(0.0, u), v) - half_w)
    return np.minimum.reduce(d) if d else np.ones_like(u)


def river_mask(kind: str) -> np.ndarray:
    return river_sd(RIVER_EDGES[kind]) < 0.0


def shore_mask(kind: str) -> np.ndarray:
    return shore_distance(kind) <= 0.0


# ---------------------------------------------------------------------------
# 水面の焼き込み色（EnvFX OFF）
# ---------------------------------------------------------------------------
LAKE_SEED = 5301
LAKE_SHARES = (0.30, 0.33, 0.21, 0.09, 0.07)   # deep / mid / teal / shal / glint（平均が LAKE_MEAN 付近）


def lake_surface_world() -> np.ndarray:
    """ワールドの向きの湖面（色番号）。横長のさざ波と短いグリント。24 周期。"""
    X, Y = _xy()
    v = (0.55 * pnoise(X, Y, 12, 6, LAKE_SEED) + 0.30 * pnoise(X, Y, 8, 3, LAKE_SEED + 1)
         + 0.15 * pnoise(X, Y, 4, 2, LAKE_SEED + 2))
    band = _quantile_bands(v, LAKE_SHARES)
    lut = np.array([C[n] for n in LAKE_WATER[:5]], dtype=np.uint8)
    return lut[band]


def _rot(a: np.ndarray, deg: int) -> np.ndarray:
    """ローカル → ワールド（yaw +90 で北が西へ: np.rot90 k=1）。"""
    return np.rot90(a, (deg // 90) % 4, axes=(0, 1))


def _unrot(a: np.ndarray, deg: int) -> np.ndarray:
    return np.rot90(a, -(deg // 90) % 4, axes=(0, 1))


def lake_surface(depth: np.ndarray | None, rotation: int, seed: int) -> np.ndarray:
    """湖面の色番号。depth は水際からの距離（vox、水側が正）。None は岸なし。"""
    base = _unrot(lake_surface_world(), rotation)
    if depth is None:
        return base
    X, Y = _xy()
    lock = edge_lock()
    fleck = np.where(lock > 0.5, 0.5, _hash(X, Y, 3, seed))
    out = base.copy()
    out = np.where(depth < 4.5, np.where(base == C["water_deep"], C["water_teal"], out), out)
    out = np.where(depth < 2.0, np.where(fleck > 0.85, C["water_glint"], C["water_shal"]), out)
    # 岸の 1 vox はシェーダーの泡線（bank < 1/24）と同じ範囲
    return np.where(depth < 1.0, C["water_foam"], out).astype(np.uint8)


RIVER_SEED = 6201


def river_frame(kind: str) -> Tuple[np.ndarray, np.ndarray]:
    """(流れ方向の座標 s, 横断方向の座標 t)（vox）。筋の向きにだけ使う。"""
    X, Y = _xy()
    xc, yc = X + 0.5 - 12, Y + 0.5 - 12
    if kind == "corner":
        r = np.hypot(xc - 12, yc - 12)
        return 12 * np.arctan2(12 - yc, 12 - xc), r - 12
    if kind in ("t_junction", "cross"):
        ns = np.abs(yc) >= np.abs(xc)
        return np.where(ns, -yc, xc), np.where(ns, xc, yc)
    return -yc, xc


def river_surface(kind: str, seed: int = RIVER_SEED) -> np.ndarray:
    """川面の色番号。岸の泡、明るい縁、流れ方向に伸びた筋、深い芯。開口の外周 3 vox は断面だけで決める。"""
    sd = river_sd(RIVER_EDGES[kind])
    depth = -sd * 12.0                 # 岸からの距離（vox）
    s, t = river_frame(kind)
    lock = edge_lock()
    X, Y = _xy()
    # 筋: 流れ方向に 6 vox、横に 1.5 vox 程度の斑。s, t は 24 周期でないので外周では lock で消す。
    gs, gt = s / 6.0, t / 1.6
    streak = np.sin(gs * 1.9 + np.sin(gt * 1.3) * 1.4) * 0.5 + 0.5
    streak = 0.6 * streak + 0.4 * _hash(np.floor(gs).astype(int), np.floor(gt).astype(int), 5, seed)
    pool = 0.5 + 0.5 * np.sin(s / 3.4 + t * 0.6)
    canon = np.where(depth < 2.0, C["wat_mid"], np.where(depth < 3.4, C["wat_mid"], C["wat_deep"]))
    h = _hash(X, Y, 6, seed)
    free = np.where(depth < 2.0, np.where(streak > 0.62, C["wat_light"], C["wat_mid"]),
                    np.where(depth < 3.4, np.where(streak > 0.80, C["wat_light"], C["wat_mid"]),
                             np.where(pool > 0.30, C["wat_deep"],
                                      np.where(streak > 0.88, C["wat_light"], C["wat_mid"]))))
    out = np.where(lock > 0.5, canon, free)
    # 岸の 1 vox（シェーダーの泡線 bank < 1/24 と同じ範囲）。焼き込みでは泡と明るい水を交互にして平均色を保つ。
    foam_line = np.where(lock > 0.5, True, h > 0.5)
    out = np.where(depth < 1.0, np.where(foam_line, C["wat_foam"], C["wat_light"]), out)
    return out.astype(np.uint8)


# ---------------------------------------------------------------------------
# 岸
# ---------------------------------------------------------------------------
def _bank_width(seed: int, lo: float, hi: float, edge_value: float) -> np.ndarray:
    """岸の断面の幅（vox）。大きいほどなだらか（砂浜）、小さいほど崖。外周では edge_value。"""
    X, Y = _xy()
    n = 0.65 * pnoise(X, Y, 12, 12, seed) + 0.35 * pnoise(X, Y, 6, 6, seed + 1)
    w = lo + (hi - lo) * np.clip((n - 0.25) / 0.5, 0.0, 1.0)
    lock = edge_lock()
    return lock * edge_value + (1 - lock) * w


def _carve_bank(g: np.ndarray, dist: np.ndarray, width: np.ndarray, base_z: int, steps: int,
                seed: int, beach: bool, only_lower: bool = False) -> np.ndarray:
    """陸側（dist > 0）の岸を段々に削る。base_z は水面のすぐ上の段。戻り値は各列の最上段 z。
    only_lower: すでにもっと低く削られている列（別の岸で削った所）は触らない。"""
    X, Y = _xy()
    lock = edge_lock()
    top = np.full((T, T), S - 1, dtype=int)
    slope = (dist > 0) & (dist < width)
    lvl = np.clip(np.floor((steps + 1) * dist / np.maximum(width, 1e-3)), 0, steps).astype(int)
    top = np.where(slope, base_z + lvl, top)
    speck = np.where(lock > 0.5, 0.5, _hash(X, Y, 11, seed))
    for x in range(T):
        for y in range(T):
            if dist[x, y] <= 0 or top[x, y] >= S - 1:
                continue
            z0 = top[x, y]
            if only_lower and g[x, y, z0] == 0:
                continue
            g[x, y, z0 + 1:] = 0
            h = speck[x, y]
            if z0 == base_z:          # 水際の段: 濡れた砂・泥・小石
                if beach:
                    col = C["sand_wet"] if h < 0.62 else (C["pebble_warm"] if h < 0.86 else C["stone_mid"])
                else:
                    col = C["mud"] if h < 0.45 else (C["stone_mid"] if h < 0.80 else C["stone_hi"])
            elif z0 == S - 2:         # 草の手前の段
                col = C["grass_dk"] if h < 0.55 else (C["grass_mid"] if beach else C["dirt_mid"])
            else:
                if beach:
                    col = C["sand_mid"] if h < 0.55 else (C["sand_hi"] if h < 0.82 else C["pebble_warm"])
                else:
                    col = C["dirt_mid"] if h < 0.5 else (C["stone_dk"] if h < 0.75 else C["dirt_dk"])
            g[x, y, z0] = col
            side = C["sand_dk"] if beach else C["dirt_dk"]
            for z in range(base_z, z0):
                g[x, y, z] = side
    # 崖の水際（最初の 1 列）は濡れた泥の帯
    cliff = (dist > 0) & (dist < 1.2) & (top >= S - 1)
    g[cliff, base_z] = C["mud"]
    return top


def _reed(g: np.ndarray, x: int, y: int, z0: int, h: int, lean: Tuple[float, float], cattail: bool) -> None:
    qx, qy = x, y
    for dz in range(h):
        px = int(round(x + lean[0] * dz))
        py = int(round(y + lean[1] * dz))
        z = z0 + dz
        if not (EDGE_KEEP <= px < T - EDGE_KEEP and EDGE_KEEP <= py < T - EDGE_KEEP and z < g.shape[2]):
            break
        col = C["reed_dk"] if dz < 2 else (C["reed_mid"] if dz < h - 2 else C["reed_tip"])
        if (px, py) != (qx, qy):
            # 傾いた茎を面でつなぐ段差（1 段下で横へずらしてから上へ）
            if px != qx and g[px, qy, z - 1] == 0:
                g[px, qy, z - 1] = col
            if g[px, py, z - 1] == 0:
                g[px, py, z - 1] = col
        if cattail and h - 4 <= dz <= h - 2:
            g[px, py, z] = C["cattail"]
        else:
            g[px, py, z] = col
        qx, qy = px, py


def _reed_clump(g, x, y, ground, seed, size=4):
    """間隔をあけた 3〜5 本の葦（ときどきガマ）。ground は列ごとの地面（水面）の最上段 z。"""
    offs = ((0, 0), (2, 1), (-1, 2), (1, -2), (-2, -1))
    for i, (dx, dy) in enumerate(offs[:size]):
        px, py = x + dx, y + dy
        if not (EDGE_KEEP <= px < T - EDGE_KEEP and EDGE_KEEP <= py < T - EDGE_KEEP):
            continue
        h = 6 + int(_hash(px, py, 21, seed) * 5)
        lean = ((_hash(x, y, 22 + i, seed) - 0.5) * 0.35, (_hash(x, y, 30 + i, seed) - 0.5) * 0.35)
        z0 = int(ground[px, py]) + 1
        _reed(g, px, py, z0, h, lean, cattail=(i in (0, 2) and _hash(x, y, 23 + i, seed) > 0.35))
        # 根元の葉（茎の横に 1 枚、面でつながる 2 段）
        if _hash(px, py, 24, seed) > 0.4:
            lx = px + (1 if lean[0] >= 0 else -1)
            if EDGE_KEEP <= lx < T - EDGE_KEEP and g[lx, py, z0 + 1] == 0:
                g[lx, py, z0 + 1] = C["reed_mid"]
                if z0 + 2 < g.shape[2] and g[lx, py, z0 + 2] == 0:
                    g[lx, py, z0 + 2] = C["reed_tip"]


def _grounded(g: np.ndarray) -> np.ndarray:
    """z = 0 から 6 近傍でたどれないボクセル（へりを崩した所に残った崩れ石のかけら）を消す。"""
    occ = g > 0
    seen = np.zeros_like(occ)
    seen[:, :, 0] = occ[:, :, 0]
    while True:
        grow = seen.copy()
        grow[1:] |= seen[:-1]
        grow[:-1] |= seen[1:]
        grow[:, 1:] |= seen[:, :-1]
        grow[:, :-1] |= seen[:, 1:]
        grow[:, :, 1:] |= seen[:, :, :-1]
        grow[:, :, :-1] |= seen[:, :, 1:]
        grow &= occ
        if (grow == seen).all():
            break
        seen = grow
    return np.where(seen, g, 0).astype(g.dtype)


def _boulder(g, cx, cy, ground, rx, ry, h, seed):
    """苔の乗った丸石。上が明るく下が暗い。ground は列ごとの地面（水面）の最上段 z。"""
    for x in range(max(0, int(cx - rx - 1)), min(T, int(cx + rx + 2))):
        for y in range(max(0, int(cy - ry - 1)), min(T, int(cy + ry + 2))):
            r = math.hypot((x + 0.5 - cx) / rx, (y + 0.5 - cy) / ry)
            if r > 1.0:
                continue
            hh = max(1, int(round(h * math.sqrt(max(0.0, 1 - r * r * 0.7)))))
            z0 = int(ground[x, y]) + 1
            for dz in range(hh):
                z = z0 + dz
                if z >= g.shape[2]:
                    break
                if dz == hh - 1:
                    col = C["moss"] if _hash(x, y, 41, seed) > 0.55 else C["stone_hi"]
                elif dz == 0:
                    col = C["stone_dk"]
                else:
                    col = C["stone_mid"]
                g[x, y, z] = col


def _lake_column(g: np.ndarray, x: int, y: int, depth: float) -> None:
    for z in range(4):
        g[x, y, z] = C["mud"] if depth < 4.5 else C["water_deep"]
    for z in range(4, LAKE_Z):
        g[x, y, z] = C["water_mid"] if depth < 7.0 else C["water_deep"]
    g[x, y, LAKE_Z + 1:] = 0


def _land_base(rotation: int) -> np.ndarray:
    """ローカル座標の陸（回転して置くと草原 v2 そのものになる）。"""
    grass = build_grass_plain_v2({n: C[n] for n in GRASS_V2_COLORS})
    g = np.zeros((T, T, HEIGHT), dtype=np.uint8)
    g[:, :, :grass.shape[2]] = _unrot(grass, rotation)
    return g


# ---------------------------------------------------------------------------
# タイル
# ---------------------------------------------------------------------------
SHORE_SEEDS = {"straight": 7451, "inner": 7461, "outer": 7471, "saddle": 7481}


def build_lake_shore_v2(kind: str, rotation: int = 0) -> np.ndarray:
    seed = SHORE_SEEDS[kind]
    g = _land_base(rotation)
    dist = shore_distance(kind)
    water = dist <= 0
    surface = lake_surface(np.where(water, -dist, 99.0), rotation, seed)
    for x, y in zip(*np.nonzero(water)):
        _lake_column(g, x, y, -dist[x, y])
        g[x, y, LAKE_Z] = surface[x, y]
    width = _bank_width(seed, 0.8, 6.5, edge_value=3.0)
    top = _carve_bank(g, dist, width, LAKE_Z + 1, 3, seed, beach=True)
    ground = np.where(water, LAKE_Z, top)
    # 飾り: 水際の丸石、砂浜の葦。外周 2 vox には置かない。
    e = edge_distance()
    for cx in range(4):
        for cy in range(4):
            x = cx * 6 + 1 + int(_hash(cx, cy, 51, seed) * 4)
            y = cy * 6 + 1 + int(_hash(cx, cy, 52, seed) * 4)
            if e[x, y] < EDGE_KEEP + 1 or water[x, y]:
                continue
            d, r = dist[x, y], _hash(cx, cy, 53, seed)
            if d < 1.6 and r < 0.55:
                _boulder(g, x + 0.5, y + 0.5, ground, 1.6, 1.3, 2, seed + cx * 7 + cy)
            elif 1.0 < d < 4.5 and r < 0.85:
                _reed_clump(g, x, y, ground, seed + cx * 5 + cy, size=3 + int(r * 3))
    return g


def build_lake_deep_v2(rotation: int = 0) -> np.ndarray:
    """深水。湖面はワールドの向きの模様なので、rotation の yaw で置いたときに隣と模様がつながる。"""
    g = np.zeros((T, T, HEIGHT), dtype=np.uint8)
    surface = lake_surface(None, rotation, LAKE_SEED)
    for x in range(T):
        for y in range(T):
            _lake_column(g, x, y, 12.0)
            g[x, y, LAKE_Z] = surface[x, y]
    return g


def _lily(g, cx, cy, rad, notch, flower: str | None, seed):
    z = LAKE_Z + 1
    for x in range(max(EDGE_KEEP, int(cx - rad - 1)), min(T - EDGE_KEEP, int(cx + rad + 2))):
        for y in range(max(EDGE_KEEP, int(cy - rad - 1)), min(T - EDGE_KEEP, int(cy + rad + 2))):
            dx, dy = x + 0.5 - cx, y + 0.5 - cy
            d = math.hypot(dx, dy)
            diff = abs((math.atan2(dy, dx) - notch + math.pi) % (2 * math.pi) - math.pi)
            if d <= rad and not (diff < 0.36 and d > 0.8):
                vein = abs(math.sin(math.atan2(dy, dx) * 3 + seed)) < 0.18 and d > 1.0
                g[x, y, z] = C["lily_hi"] if d > rad - 0.9 else (C["lily_dk"] if vein else C["lily_mid"])
    if flower:
        ix, iy = int(cx), int(cy)
        petal, center = (C["flower_pnk"], C["flower_yel"]) if flower == "pink" else (C["flower_wht"], C["flower_yel"])
        for ox, oy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
            g[ix + ox, iy + oy, z + 1] = petal
        g[ix, iy, z + 1] = center
        g[ix, iy, z + 2] = C["flower_pnk_dk"] if flower == "pink" else C["flower_wht_sh"]


def build_lake_lily_v2(rotation: int = 0) -> np.ndarray:
    """睡蓮。飾りはローカル座標（yaw ごとに向きが変わる＝並べたときの変化）、湖面はワールドの向き。"""
    g = build_lake_deep_v2(rotation)
    pads = ((7.5, 8.0, 3.6, 0.5, "white"), (15.5, 14.5, 3.0, 2.3, None), (10.0, 17.5, 2.2, 4.4, "pink"),
            (17.5, 6.5, 2.0, 1.2, None), (5.0, 15.0, 1.4, 3.0, None), (13.0, 9.5, 1.2, 5.5, None))
    for i, (cx, cy, rad, notch, fl) in enumerate(pads):
        _lily(g, cx, cy, rad, notch, fl, seed=i)
    # 開きかけの蕾
    g[19, 17, LAKE_Z + 1] = C["lily_dk"]
    g[19, 17, LAKE_Z + 2] = C["flower_pnk_dk"]
    return g


def build_lake_reeds_v2(rotation: int = 0) -> np.ndarray:
    g = build_lake_deep_v2(rotation)
    seed = 7491
    ground = np.full((T, T), LAKE_Z)
    for i, (x, y) in enumerate(((7, 8), (12, 6), (13, 12), (8, 14), (17, 9))):
        _reed_clump(g, x, y, ground, seed + i, size=3 + i % 3)
    # 茎のまわりの浅いさざ波（焼き込みのみ）
    stem = g[:, :, LAKE_Z + 1] > 0
    ring = np.zeros_like(stem)
    for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
        ring |= np.roll(np.roll(stem, dx, 0), dy, 1)
    ring &= ~stem & (edge_distance() >= EDGE_KEEP)
    g[ring, LAKE_Z] = C["water_shal"]
    _lily(g, 17.5, 17.5, 2.4, 3.6, "white", seed=7)
    _lily(g, 5.5, 18.0, 1.6, 0.8, None, seed=8)
    return g


RIVER_SEEDS = {"straight": 6211, "corner": 6221, "t_junction": 6231, "cross": 6241, "end": 6251}


def build_river_v2(kind: str, rotation: int = 0) -> np.ndarray:
    seed = RIVER_SEEDS[kind]
    g = _land_base(rotation)
    sd = river_sd(RIVER_EDGES[kind])
    water = sd < 0
    surface = river_surface(kind, seed)
    for x, y in zip(*np.nonzero(water)):
        g[x, y, RIVER_BED:RIVER_Z] = C["wat_deep"]
        g[x, y, RIVER_Z] = surface[x, y]
        g[x, y, RIVER_Z + 1:] = 0
    width = _bank_width(seed, 0.6, 4.2, edge_value=2.4)
    top = _carve_bank(g, sd * 12.0, width, RIVER_Z + 1, 2, seed, beach=False)
    ground = np.where(water, RIVER_Z, top)
    e = edge_distance()
    # 川の中の岩（水面の形は変えない。水面ボクセルの上に乗る）
    rocks = {"straight": [(10.5, 15.5, 1.5, 1.2)], "end": [(13.5, 9.5, 1.3, 1.1)],
             "cross": [], "corner": [], "t_junction": []}[kind]
    for cx, cy, rx, ry in rocks:
        _boulder(g, cx, cy, ground, rx, ry, 2, seed)
        for x in range(T):
            for y in range(T):
                r = math.hypot((x + 0.5 - cx) / (rx + 1.2), (y + 0.5 - cy) / (ry + 1.2))
                if water[x, y] and r <= 1.0 and g[x, y, RIVER_Z + 1] == 0:
                    g[x, y, RIVER_Z] = C["wat_foam"] if (x + y) % 2 == 0 else C["wat_light"]
    # 岸の葦と小石（外周 2 vox には置かない）
    for cx in range(4):
        for cy in range(4):
            x = cx * 6 + 1 + int(_hash(cx, cy, 61, seed) * 4)
            y = cy * 6 + 1 + int(_hash(cx, cy, 62, seed) * 4)
            if e[x, y] < EDGE_KEEP + 1 or water[x, y]:
                continue
            d, r = sd[x, y] * 12.0, _hash(cx, cy, 63, seed)
            if 0.5 < d < 3.5 and r < 0.5:
                _reed_clump(g, x, y, ground, seed + cx * 5 + cy, size=3)
            elif 0.0 < d < 2.0 and r < 0.8:
                _boulder(g, x + 0.5, y + 0.5, ground, 1.2, 1.0, 1, seed + cx)
    if kind == "end":   # 湧き口の石組み
        for cx, cy, rx in ((12.0, 19.5, 2.0), (8.0, 17.5, 1.4), (16.5, 17.8, 1.5)):
            x, y = int(cx), int(cy)
            if not water[x, y]:
                _boulder(g, cx, cy, ground, rx, rx * 0.8, 2, seed + x)
    return g


# ---------------------------------------------------------------------------
# 高台（h1）・崖・高台の川（源流）・滝・河口
# ---------------------------------------------------------------------------
# 高さの約束は srpg_terrain_builder と同じ: 1 段 = S vox（0.5 m）。高台の歩行面は z = 2S の面、
# 高台の川面は z = RIVER_Z + S（上面 Y = +0.375 m）。高台ものの配列は HEIGHT_H の高さ。
HIGH_Z = 2 * S - 1          # 高台の地面の最上段
RIVER_H_Z = RIVER_Z + S     # 高台の川面のボクセル（z = 20）
HEIGHT_H = HEIGHT + S
CLIFF_KINDS = tuple(SHORE_SDF)          # 角の 1 = 高台。形は湖岸と同じ 4 種（直線・入隅・出隅・鞍）
GRASS_VARIANTS = {"a": "tile_grass_plain_v2", "b": "tile_grass_plain_v2b", "c": "tile_grass_plain_v2c",
                  "flowers": "tile_grass_flowers_v2",
                  # 増やした変種（外周 2 vox・側面は a と同じなので、どれを隣に置いても継ぎ目は変わらない）
                  "d": "tile_grass_plain_v2d", "e": "tile_grass_plain_v2e", "f": "tile_grass_plain_v2f",
                  "clover": "tile_grass_clover_v2", "pebbles": "tile_grass_pebbles_v2", "bare": "tile_grass_bare_v2",
                  "dry": "tile_grass_dry_v2", "flowers2": "tile_grass_flowers_v2b"}
ROCK_SEED = 8101


def _pad(g: np.ndarray, h: int = HEIGHT_H) -> np.ndarray:
    out = np.zeros((T, T, h), dtype=np.uint8)
    out[:, :, :min(h, g.shape[2])] = g[:, :, :h]
    return out


def _grass_world(variant: str = "a") -> np.ndarray:
    from procedural_grass_tiles import TILE_BUILDERS as GB
    return GB[GRASS_VARIANTS[variant]]({n: C[n] for n in GRASS_V2_COLORS})


def _soil_block(rotation: int) -> np.ndarray:
    """高台の下に敷く土（草原 v2 の土の層。上の草の段は土に置き換える）。高さ S。"""
    g = _unrot(_grass_world(), rotation)[:, :, :S].copy()
    greens = [C[n] for n in GRASS_V2_COLORS if n.startswith(("grass_", "meadow_"))]
    return np.where(np.isin(g, greens), C["dirt_mid"], g).astype(np.uint8)


def _raise(tile: np.ndarray, rotation: int, steps: int = 1) -> np.ndarray:
    """h0 のタイルを steps 段（S vox ずつ）持ち上げ、下に土を敷く。上の模様はそのまま（ワールドの向き）。"""
    height = HEIGHT + steps * S
    out = np.zeros((T, T, height), dtype=np.uint8)
    soil = _soil_block(rotation)
    for i in range(steps):
        out[:, :, i * S:(i + 1) * S] = soil
    h = min(tile.shape[2], height - steps * S)
    out[:, :, steps * S:steps * S + h] = tile[:, :, :h]
    return out


def build_plateau_v2(variant: str = "a") -> np.ndarray:
    """高台の草原。草原 v2 をそのまま 1 段上げたもの（yaw 0 で置く。隣の高台と草の模様がつながる）。"""
    return _raise(_grass_world(variant), 0)


def rock_face_world(height: int = HEIGHT_H) -> np.ndarray:
    """崖の岩肌（ワールドの向き、24 周期）。z ごとの地層＋うねり＋斑。"""
    X, Y = _xy()
    out = np.zeros((T, T, height), dtype=np.uint8)
    warp = 2.4 * (pnoise(X, Y, 6, 6, ROCK_SEED) - 0.5) + 1.2 * (pnoise(X, Y, 3, 3, ROCK_SEED + 1) - 0.5)
    strata = ("stone_dk", "stone_mid", "stone_dk", "dirt_dk", "stone_mid", "stone_deep")
    for z in range(height):
        band = np.floor((z + warp) / 2.5).astype(int) % len(strata)
        lut = np.array([C[n] for n in strata], dtype=np.uint8)
        layer = lut[band]
        speck = _hash(X, Y, 200 + z, ROCK_SEED)
        layer = np.where(speck > 0.86, C["stone_hi"], np.where(speck < 0.08, C["stone_deep"], layer))
        out[:, :, z] = layer
    return out


def cliff_distance(kind: str) -> np.ndarray:
    """高台側を正とする崖線までの距離（vox）。湖岸と同じ形・同じうねり（外周では決まった形）。"""
    return shore_distance(kind)


def _face_rock(g: np.ndarray, high: np.ndarray, rotation: int, depth: int = 2, top: int = HIGH_Z) -> None:
    """高い列のうち、低い側に面した崖の肌（最上段の草と垂れ草の下）を岩肌にする。high は bool（1 段）か段の配列。"""
    lv = high.astype(int) * (1 if high.dtype == bool and top == HIGH_Z else max(1, (top - (S - 1)) // S)) \
        if high.dtype == bool else high.astype(int)
    _face_rock_levels(g, lv, rotation, depth)


def _face_rock_levels(g: np.ndarray, lv: np.ndarray, rotation: int, depth: int = 2) -> None:
    """列の段 lv（0, 1, 2…）から、まわり depth vox の一番低い段より上の崖の肌を岩肌にする
    （z = S-1 + 低い段×S から、上の草と垂れ草の 2 段の手前まで）。"""
    low = lv.copy()
    for _ in range(depth):
        p = np.pad(low, 1, mode="edge")
        low = np.minimum.reduce([low, p[2:, 1:-1], p[:-2, 1:-1], p[1:-1, 2:], p[1:-1, :-2]])
    rock = _unrot(rock_face_world(g.shape[2]), rotation)
    z = np.arange(g.shape[2])[None, None, :]
    zlo = (S - 1 + low * S)[..., None]
    zhi = (S - 1 + lv * S - 2)[..., None]
    face = (z >= zlo) & (z < zhi) & (g > 0) & (lv > low)[..., None]
    g[face] = rock[face]


def build_cliff_v2(kind: str, rotation: int = 0, drop: int = 1) -> np.ndarray:
    """崖。角の 1 が高い側（湖岸と同じマーチングスクエア）。高い側も低い側も草原 v2 のまま。
    drop = 1 は 1 段（0.5 m）、drop = 2 は 2 段（1 m）の高い崖（cliff_tall_*）。"""
    seed = {"straight": 8201, "inner": 8211, "outer": 8221, "saddle": 8231}[kind] + (drop - 1) * 1000
    top = S - 1 + drop * S
    d = cliff_distance(kind)
    high = d > 0
    g = _pad(_land_base(rotation), HEIGHT + drop * S)
    up = _raise(_unrot(_grass_world(), rotation), rotation, drop)
    g[high] = up[high]
    _face_rock_levels(g, high.astype(int) * drop, rotation)
    lock = edge_lock()
    X, Y = _xy()
    free = lock == 0
    # 崖のへりの崩れ（内側だけ）: 1〜2 段欠けて苔の段
    h = _hash(X, Y, 81, seed)
    notch = free & high & (d < 1.5) & (pnoise(X, Y, 4, 4, seed) > 0.62)
    for x, y in zip(*np.nonzero(notch)):
        dz = 1 + int(h[x, y] > 0.6)
        g[x, y, top - dz + 1:] = 0
        g[x, y, top - dz] = C["moss"] if h[x, y] > 0.3 else C["stone_mid"]
    # 崖の肌の苔の筋
    moss = free & high & (d < 2.0) & (pnoise(X, Y, 3, 6, seed + 3) > 0.7)
    for x, y in zip(*np.nonzero(moss)):
        for z in range(S + 2, top - 2):
            if g[x, y, z] and _hash(x, y, z, seed + 4) > 0.45:
                g[x, y, z] = C["moss"]
    if drop >= 2:
        # 高い崖: 崖の肩を 1 列下げた中ほどの岩棚（上に苔）と、縦の割れ目
        p = np.pad(high, 1, constant_values=True)
        rim = high & ~(p[2:, 1:-1] & p[:-2, 1:-1] & p[1:-1, 2:] & p[1:-1, :-2])
        ledge = free & rim & (pnoise(X, Y, 4, 2, seed + 5) > 0.45) & (edge_distance() > EDGE_KEEP + 1)
        zl = S - 1 + S
        for x, y in zip(*np.nonzero(ledge)):
            g[x, y, zl + 1:] = 0
            g[x, y, zl] = C["moss"] if _hash(x, y, 85, seed) > 0.35 else C["stone_mid"]
        crack = free & high & ~ledge & (d < 1.2) & (pnoise(X, Y, 6, 2, seed + 6) > 0.72)
        for x, y in zip(*np.nonzero(crack)):
            seg = g[x, y, S + 1:top - 3]
            g[x, y, S + 1:top - 3] = np.where(seg > 0, C["stone_deep"], 0)
    # 崖下の崩れ石（内側だけ、低い側の 2 vox）
    ground = np.where(high, top, S - 1)
    for cx in range(4):
        for cy in range(4):
            x = cx * 6 + 1 + int(_hash(cx, cy, 82, seed) * 4)
            y = cy * 6 + 1 + int(_hash(cx, cy, 83, seed) * 4)
            if not free[x, y] or high[x, y] or d[x, y] < -2.5 or _hash(cx, cy, 84, seed) > 0.75:
                continue
            g[x, y, S:S + 3] = 0
            _boulder(g, x + 0.5, y + 0.5, ground, 1.5 + 0.4 * (drop - 1), 1.2, 1 + drop, seed + cx * 3 + cy)
    return _grounded(g)


def build_river_h1_v2(kind: str, rotation: int = 0) -> np.ndarray:
    """高台の川（川 v2 を 1 段上げたもの）。end は高台の源流（湧き口）。"""
    g = _raise(build_river_v2(kind, rotation), rotation)
    if kind == "end":
        # 源流: 湧き口のまわりの泡と、苔むした石組み
        sd = river_sd(RIVER_EDGES[kind])
        X, Y = _xy()
        r = np.hypot(X + 0.5 - 12, Y + 0.5 - 12)
        spring = (sd < 0) & (r < 4.0) & (g[:, :, RIVER_H_Z + 1] == 0)
        bub = _hash(X, Y, 71, 6299)
        g[:, :, RIVER_H_Z] = np.where(spring & (bub > 0.55), C["wat_foam"],
                                      np.where(spring & (bub > 0.3), C["wat_light"], g[:, :, RIVER_H_Z]))
        for x, y in zip(*np.nonzero((sd > 0) & (sd * 12 < 2.5) & (Y > 12) & (edge_distance() > EDGE_KEEP + 1))):
            top_z = int(np.nonzero(g[x, y])[0].max())
            if top_z < HIGH_Z + 2 and _hash(x, y, 72, 6299) > 0.72:
                g[x, y, top_z] = C["moss"]
    return g


# ---------------------------------------------------------------------------
# 川を渡る所（橋・浅瀬）: 川の直線と同じ辺（N / S が川、E / W が陸）。yaw 0 で東西に渡る。
# ---------------------------------------------------------------------------
CROSSINGS = ("bridge", "ford")
DECK_Y = (6, 18)            # 橋の幅（y = 6 と 17 は欄干の列）。0.5 m
DECK_X = (2, 22)            # 外周 2 vox は川の直線と同じ草のまま（隣のマスとの継ぎ目を変えない）
FORD_Y = (5, 19)


def _bridge(g: np.ndarray, rotation: int, z0: int) -> None:
    """東西に渡る板橋（タイルのローカルの向き。川 v2 は置く yaw によらずローカルでは南北に流れる）。
    z0 は歩行面の最上段（平地 S-1、高台 2S-1）。
    板は歩行面と同じ高さ（草原から段差なしで渡れる）、欄干は 0.25 m の低い柵、川の中に橋脚 2 対。"""
    w = g
    y0, y1 = DECK_Y
    x0, x1 = DECK_X
    w[x0:x1, y0:y1, z0 + 1:] = 0                     # 板の上の草・葦・川の岩をどける
    for x in range(x0, x1):
        for y in range(y0, y1):
            plank = (x - x0) // 2
            tone = ("wood_hi", "wood_mid", "wood_mid", "wood_dk")[int(_hash(plank, 0, 81, 9101) * 4)]
            if (x - x0) % 2 == 1 and _hash(plank, y // 4, 82, 9101) > 0.7:
                tone = "wood_dk"                     # 板の継ぎ目
            w[x, y, z0] = C[tone]
            if y in (y0, y0 + 1, y1 - 2, y1 - 1):    # 板の下の桁（2 本）
                w[x, y, z0 - 1] = C["wood_deep"]
    # 岸の石の台（板の両端の下）
    for xs in (range(x0, x0 + 3), range(x1 - 3, x1)):
        for x in xs:
            for y in range(y0 - 1, y1 + 1):
                for z in range(max(0, z0 - 3), z0):
                    if w[x, y, z] == 0 or z == z0 - 1:
                        w[x, y, z] = C["stone_mid"] if (x + y + z) % 3 else C["stone_dk"]
    # 欄干: 柱 4 対と手すり（板の端から 2 vox 内側まで）
    for y in (y0, y1 - 1):
        for x in (x0 + 1, x0 + 7, x1 - 8, x1 - 2):
            w[x, y, z0 + 1:z0 + 6] = C["wood_dk"]
        w[x0 + 1:x1 - 1, y, z0 + 5] = C["wood_mid"]
        w[x0 + 1:x1 - 1, y, z0 + 6] = C["wood_hi"]
        w[x0 + 1, y, z0 + 6] = w[x1 - 2, y, z0 + 6] = C["wood_dk"]
    # 橋脚（川の中）
    wz = z0 - (S - 1) + RIVER_Z
    for x in (8, 15):
        for y in (y0 + 1, y1 - 2):
            w[x:x + 2, y, z0 - (S - 1) + RIVER_BED:z0] = C["wood_deep"]
            for dx, dy in ((-1, 0), (2, 0), (0, -1), (1, -1), (0, 1), (1, 1)):
                xx, yy = x + dx, y + dy
                if np.isin(w[xx, yy, wz], water_slots("wat_")) and w[xx, yy, wz + 1] == 0:
                    w[xx, yy, wz] = C["wat_foam"]


def _ford(g: np.ndarray, rotation: int, z0: int) -> None:
    """東西に渡る浅瀬: 川底を水面のすぐ下まで上げ、平たい飛び石を水面から 1 vox 出す。
    水面の形・高さは川の直線と同じ（N / S の辺の継ぎ目は変わらない）。"""
    w = g
    lift = z0 - (S - 1)
    wz = lift + RIVER_Z
    y0, y1 = FORD_Y
    water = np.isin(w[:, :, wz], water_slots("wat_")) & (w[:, :, wz + 1] == 0)
    X, Y = _xy()
    band = (Y >= y0) & (Y < y1)
    # 飛び石（2 列を互い違いに、歩幅 0.13 m）
    stones = [(6.0, 11.0, 1.4), (9.0, 13.5, 1.5), (12.0, 10.5, 1.5), (15.0, 13.0, 1.4), (17.5, 10.8, 1.1)]
    reeds = np.isin(w, [C[n] for n in ("reed_dk", "reed_mid", "reed_tip", "cattail")])
    w[band[..., None] & reeds] = 0                       # 渡る帯の岸の葦はどける
    for x in range(T):
        for y in range(T):
            if not (band[x, y] and water[x, y]):
                continue
            w[x, y, lift + RIVER_BED:wz - 1] = C["sand_wet"]      # 浅い砂利の床
            w[x, y, wz - 1] = C["pebble_warm"] if _hash(x, y, 86, 9201) > 0.6 else C["sand_wet"]
            edge = min(y - y0, y1 - 1 - y)
            ripple = _hash(x, y // 2, 88, 9201)
            w[x, y, wz] = (C["wat_foam"] if (edge == 0 and (x + y) % 2) or ripple > 0.86
                           else C["wat_light"] if ripple > 0.3 else C["wat_mid"])
    for sx, sy, r in stones:
        for x in range(int(sx - r) - 1, int(sx + r) + 2):
            for y in range(int(sy - r) - 1, int(sy + r) + 2):
                d = math.hypot(x + 0.5 - sx, (y + 0.5 - sy) * 1.15)
                if not (0 <= x < T and 0 <= y < T) or not water[x, y] or d > r + 0.6:
                    continue
                if d > r - 0.4:                          # 石のまわりの白い波
                    w[x, y, wz] = C["wat_foam"]
                    continue
                w[x, y, wz] = C["stone_dk"]
                w[x, y, wz + 1] = C["stone_hi"] if _hash(x, y, 87, 9201) > 0.5 else C["stone_mid"]


def build_river_crossing_v2(kind: str, rotation: int = 0, high: bool = False) -> np.ndarray:
    """川の直線の上に橋（bridge）か浅瀬（ford）を足したタイル。high なら高台の川（1 段上）。
    辺は川の直線とまったく同じ（外周 2 vox は手を付けない）ので、川・高台の川の直線と同じ置き方で入れ替えられる。"""
    if kind not in CROSSINGS:
        raise KeyError(kind)
    g = build_river_h1_v2("straight", rotation) if high else build_river_v2("straight", rotation)
    z0 = (2 * S - 1) if high else (S - 1)
    (_bridge if kind == "bridge" else _ford)(g, rotation, z0)
    return g


WATERFALL_SEED = 8601
CURTAIN_Y = (10, 11)        # 滝の幕（崖線 y = 12 のすぐ南の 2 列）


def build_waterfall_v2(rotation: int = 0) -> np.ndarray:
    """滝: 北の辺が高台の川、南の辺が低い川。崖線は y = 12（東西の辺は崖の直線と同じ）。

    EnvFX の waterfall_surface（幕）は「川の水色で、水面（z = 8 / 20）以外」の面。カーテンの色は
    voxel_lit.fs の waterfallColor と同じ考え方（縦の筋、上下 1 vox が白）。"""
    X, Y = _xy()
    d = Y + 0.5 - 12.0           # 滝のタイルは崖線をまっすぐにする（外周では崖の直線と同じ）
    high = d > 0
    up = _raise(build_river_v2("straight", rotation), rotation)
    low = _pad(build_river_v2("straight", rotation))
    g = np.where(high[..., None], up, low)
    _face_rock(g, high, rotation)
    channel = river_sd(RIVER_EDGES["straight"]) < 0
    # 幕
    hx = _hash(X, Y * 0, 91, WATERFALL_SEED)
    for x, y in zip(*np.nonzero(channel & np.isin(Y, CURTAIN_Y))):
        front = y == CURTAIN_Y[0]
        for z in range(RIVER_Z + 1, RIVER_H_Z + 1):
            if z == RIVER_H_Z or z == RIVER_Z + 1:
                col = C["wat_foam"]
            else:
                streak = (hx[x, 0] + 0.07 * z) % 1.0
                col = C["wat_light"] if streak > (0.55 if front else 0.4) else C["wat_mid"]
            g[x, y, z] = col
    # 滝の口（高台の川の最後の 2 列）は白く砕ける
    lip = channel & (Y >= 12) & (Y <= 13)
    g[:, :, RIVER_H_Z] = np.where(lip, np.where(_hash(X, Y, 92, WATERFALL_SEED) > 0.35, C["wat_foam"], C["wat_light"]),
                                  g[:, :, RIVER_H_Z])
    # 滝壺: 泡の輪と明るい水
    r = np.hypot((X + 0.5 - 12) / 1.25, Y + 0.5 - 9.5)
    pool = channel & (Y < CURTAIN_Y[0]) & (r < 6.5) & (edge_lock() == 0)
    fh = _hash(X, Y, 93, WATERFALL_SEED)
    g[:, :, RIVER_Z] = np.where(pool & (r < 3.5) & (fh > 0.25), C["wat_foam"],
                                np.where(pool & (fh > 0.5), C["wat_light"], g[:, :, RIVER_Z]))
    # 滝の両脇の岩（崖のへり、内側だけ）
    ground = np.full((T, T), HIGH_Z)
    for cx in (5.5, 18.5):
        _boulder(g, cx, 12.8, ground, 1.4, 1.1, 2, WATERFALL_SEED + int(cx))
    return g


MOUTH_SEED = 8701


def mouth_sd() -> np.ndarray:
    """河口の水路（負が水）。北の辺は川 v2 と同じ幅で、湖に近づくと少し広がる。単位は [-1, 1]。"""
    X, Y = _xy()
    u, v = (X + 0.5) / T * 2 - 1, (Y + 0.5) / T * 2 - 1
    hw = 0.5 + 0.12 * np.clip((0.4 - v) / 0.6, 0.0, 1.0)
    return np.maximum(np.abs(u) - hw, -(v + 0.6))


def build_mouth_v2(rotation: int = 0) -> np.ndarray:
    """河口: 北の辺から来た川が南の湖へ注ぐ。湖側の辺は湖岸の直線と同じ（東西 L01・南 L00）。
    川面 z = 8 と湖面 z = 7 の 1 vox の段に泡を置き、湖へ明るい水の扇が広がる。"""
    seed = MOUTH_SEED
    g = _land_base(rotation)
    X, Y = _xy()
    dist = shore_distance("straight")
    lake = dist <= 0
    rs = mouth_sd()
    river = (rs < 0) & ~lake
    lock = edge_lock()
    # 湖
    surface = lake_surface(np.where(lake, -dist, 99.0), rotation, seed)
    plume_r = np.hypot((X + 0.5 - 12) / 1.6, Y + 0.5 - 12)
    plume = lake & (plume_r < 8.0) & (lock == 0)
    ph = _hash(X, Y, 94, seed)
    swirl = 0.5 + 0.5 * np.sin((X - 12) * 0.9 + (Y - 12) * 0.35)
    surface = np.where(plume & (plume_r < 4.5), np.where(swirl > 0.55, C["water_foam"], C["water_shal"]),
                       np.where(plume & (ph > 0.55), np.where(swirl > 0.7, C["water_glint"], C["water_shal"]), surface))
    for x, y in zip(*np.nonzero(lake)):
        _lake_column(g, x, y, -dist[x, y])
        g[x, y, LAKE_Z] = surface[x, y]
    # 川
    rsurf = river_surface("straight", seed)
    p = np.pad(lake, 1)
    near_lake = p[2:, 1:-1] | p[:-2, 1:-1] | p[1:-1, 2:] | p[1:-1, :-2]     # 回り込まない 4 近傍
    for x, y in zip(*np.nonzero(river)):
        g[x, y, RIVER_BED:RIVER_Z] = C["wat_deep"]
        g[x, y, RIVER_Z] = C["wat_foam"] if near_lake[x, y] else rsurf[x, y]
        g[x, y, RIVER_Z + 1:] = 0
    # 岸: 先に川の土手、次に湖の砂浜（低く削れている所はそのまま）
    rdist = np.where(river | lake, -1.0, rs * 12.0)
    _carve_bank(g, rdist, _bank_width(RIVER_SEEDS["straight"], 0.6, 4.2, edge_value=2.4), RIVER_Z + 1, 2, seed, beach=False)
    ldist = np.where(river, -1.0, dist)
    top = _carve_bank(g, ldist, _bank_width(seed, 0.8, 6.5, edge_value=3.0), LAKE_Z + 1, 3, seed, beach=True,
                      only_lower=True)
    occ = g[:, :, :S] > 0
    ground = np.where(occ.any(axis=2), S - 1 - np.argmax(occ[:, :, ::-1], axis=2), 0)
    # 中州の葦と、川口の小石（内側だけ）
    e = edge_distance()
    for cx, cy, kind in ((6, 12, "reed"), (18, 13, "reed"), (8, 15, "stone"), (16, 16, "stone")):
        x, y = cx + int(_hash(cx, cy, 95, seed) * 2), cy
        if e[x, y] <= EDGE_KEEP + 1 or lake[x, y] or river[x, y]:
            continue
        if kind == "reed":
            _reed_clump(g, x, y, ground, seed + cx, size=4)
        else:
            _boulder(g, x + 0.5, y + 0.5, ground, 1.2, 1.0, 1, seed + cy)
    return g


# ---------------------------------------------------------------------------
# 段の変わる崖（1 マスに 3 つの段）: 段ごとのマーチングスクエアを重ねる
# ---------------------------------------------------------------------------
PATTERN_BASE = {"straight": (1, 1, 0, 0), "inner": (1, 1, 0, 1), "outer": (1, 0, 0, 0), "saddle": (1, 0, 1, 0)}


def _rot_corners(c, k: int):
    nw, ne, se, sw = c
    for _ in range(k % 4):
        nw, ne, se, sw = ne, se, sw, nw
    return (nw, ne, se, sw)


def pattern_distance(bits) -> np.ndarray:
    """ワールドの向きの 4 頂点 (NW, NE, SE, SW) の 0/1 から、1 の側を正とする距離（湖岸・崖と同じ形とうねり）。"""
    bits = tuple(int(b) for b in bits)
    if sum(bits) == 4:
        return np.full((T, T), 99.0)
    if sum(bits) == 0:
        return np.full((T, T), -99.0)
    for kind, base in PATTERN_BASE.items():
        for k in range(4):
            if _rot_corners(base, k) == bits:
                return np.rot90(shore_distance(kind), k, axes=(0, 1))
    raise ValueError(bits)


def terrace_levels(corners) -> np.ndarray:
    """頂点の段（NW, NE, SE, SW、0〜2）→ 列ごとの段。段 t の領域は「頂点 >= t」の形で、上の段は下の段の内側。
    辺の上の段は両端の頂点だけで決まる（外周は湖岸・崖と同じ決まった形）ので、隣のマスと必ずそろう。"""
    lv = np.zeros((T, T), dtype=int)
    inside = np.ones((T, T), dtype=bool)
    for t in range(1, max(corners) + 1):
        inside &= pattern_distance([c >= t for c in corners]) > 0
        lv += inside
    return lv


STEP_CODES = tuple(f"{a}{b}{c}{d}" for a in range(3) for b in range(3) for c in range(3) for d in range(3)
                   if {a, b, c, d} == {0, 1, 2})


def build_step_v2(code: str) -> np.ndarray:
    """段の変わる崖（yaw 0、ワールドの向き）。code はの頂点の段 NW NE SE SW（例 "2100": 西半分が 2 段の高い崖、
    東半分が 1 段の崖、上で 1 段の崖が北へ分かれる）。崖の肌・へりの崩れ・苔・崩れ石は cliff と同じ作り方。"""
    corners = tuple(int(c) for c in code)
    seed = 8301 + int(code, 3)
    lv = terrace_levels(corners)
    g = _pad(_land_base(0), HEIGHT + 2 * S)
    for level in (1, 2):
        up = _pad(_raise(_grass_world(), 0, level), g.shape[2])
        g[lv == level] = up[lv == level]
    _face_rock_levels(g, lv, 0)
    X, Y = _xy()
    free = edge_lock() == 0
    p = np.pad(lv, 1, mode="edge")
    nmin = np.minimum.reduce([p[2:, 1:-1], p[:-2, 1:-1], p[1:-1, 2:], p[1:-1, :-2]])
    rim = lv > nmin
    h = _hash(X, Y, 81, seed)
    notch = free & rim & (pnoise(X, Y, 4, 4, seed) > 0.6)
    for x, y in zip(*np.nonzero(notch)):
        top = S - 1 + lv[x, y] * S
        dz = 1 + int(h[x, y] > 0.6)
        g[x, y, top - dz + 1:] = 0
        g[x, y, top - dz] = C["moss"] if h[x, y] > 0.3 else C["stone_mid"]
    moss = free & rim & (pnoise(X, Y, 3, 6, seed + 3) > 0.68)
    for x, y in zip(*np.nonzero(moss)):
        for z in range(S + 2, S - 1 + lv[x, y] * S - 2):
            if g[x, y, z] and _hash(x, y, z, seed + 4) > 0.45:
                g[x, y, z] = C["moss"]
    # 崖下の崩れ石（内側の、1 段以上低い所）
    ground = S - 1 + lv * S
    near = np.zeros_like(lv)
    q = np.pad(lv, 2, mode="edge")
    for dx in range(-2, 3):
        for dy in range(-2, 3):
            near = np.maximum(near, q[2 + dx:T + 2 + dx, 2 + dy:T + 2 + dy])
    for cx in range(4):
        for cy in range(4):
            x = cx * 6 + 1 + int(_hash(cx, cy, 82, seed) * 4)
            y = cy * 6 + 1 + int(_hash(cx, cy, 83, seed) * 4)
            if not free[x, y] or near[x, y] <= lv[x, y] or _hash(cx, cy, 84, seed) > 0.75:
                continue
            g[x, y, ground[x, y] + 1:ground[x, y] + 4] = 0
            _boulder(g, x + 0.5, y + 0.5, ground, 1.5, 1.2, 2, seed + cx * 3 + cy)
    return _grounded(g)


# ---------------------------------------------------------------------------
# 坂（1 段を歩いて上がる）と、段の下に積む埋め土
# ---------------------------------------------------------------------------
RAMP_SEED = 8801
RAMP_X = (6, 17)            # 坂の幅（x = 6 と 17 は石積みの縁）
RAMP_Y = (3, 21)            # y < 3 は下の地面、y >= 21 は上の地面と同じ高さ


def ramp_rise() -> np.ndarray:
    """坂の上面の上がり（vox、y ごと）。y = 3〜20 で 0 → S。"""
    y = np.arange(T) + 0.5
    return np.clip(np.round((y - RAMP_Y[0]) / (RAMP_Y[1] - RAMP_Y[0]) * S), 0, S).astype(int)


def build_ramp_v2(rotation: int = 0) -> np.ndarray:
    """草原の坂: 南の辺が低い地面、北の辺が 1 段上の地面。崖の直線に切り込んだ坂道で、東西の辺は崖の直線と同じ。
    坂の上は草原 v2 の地面の色に踏み分け道（土と小石、段の鼻は石）。低い側に出た坂の脇は石積み、高い側は岩肌。"""
    seed = RAMP_SEED
    X, Y = _xy()
    d = cliff_distance("straight")
    band = (X >= RAMP_X[0]) & (X <= RAMP_X[1])
    high = (d > 0) & ~(band & (Y < RAMP_Y[1]))     # 坂の上端（y >= 21）は上の地面: 岩肌を外周に出さない
    g = _pad(_land_base(rotation))
    up = _raise(_unrot(_grass_world(), rotation), rotation)
    g[high] = up[high]
    _face_rock(g, high, rotation)
    rise = ramp_rise()
    gtop = _unrot(_grass_world(), rotation)[:, :, S - 1]
    soil = _soil_block(rotation)
    wob = pnoise(X, Y, 4, 3, seed) - 0.5
    path = band & (np.abs(X + 0.5 - 12 + 1.2 * wob) < 3.0) & (Y >= RAMP_Y[0] + 1) & (Y < RAMP_Y[1] - 1)
    h = _hash(X, Y, 86, seed)
    wall = band & ((X == RAMP_X[0]) | (X == RAMP_X[1]))
    for x, y in zip(*np.nonzero(band)):
        r = int(rise[y])
        if y >= RAMP_Y[1]:
            g[x, y] = up[x, y]
        elif r > 0:
            col = np.zeros(g.shape[2], dtype=np.uint8)
            col[:S] = soil[x, y]
            for z in range(S, S - 1 + r):
                col[z] = C["dirt_dk"] if (z + x) % 3 else C["dirt_mid"]
            col[S - 1 + r] = gtop[x, y]
            g[x, y] = col
        top = S - 1 + r
        if path[x, y]:
            step = y > 0 and rise[y] > rise[y - 1]
            g[x, y, top + 1:] = 0
            g[x, y, top] = (C["stone_mid"] if step and h[x, y] > 0.2 else C["pebble_warm"] if h[x, y] > 0.82
                            else C["dirt_hi"] if h[x, y] > 0.55 else C["dirt_mid"])
        elif wall[x, y] and y < RAMP_Y[1] - 1:
            outside_low = d[x, y] <= 0
            if outside_low and r >= 2:          # 低い地面に出た坂の脇: 石積みと縁石
                for z in range(S - 1, top + 1):
                    hz = _hash(x, y, z, seed + 1)
                    g[x, y, z] = C["moss"] if hz > 0.88 else C["stone_dk"] if (z + y // 2) % 2 else C["stone_mid"]
                g[x, y, top + 1:] = 0
                g[x, y, top] = C["stone_hi"]
                if r >= 4:
                    g[x, y, top + 1] = C["stone_mid"]
        elif r > 0 and y < RAMP_Y[1] - 1 and edge_distance()[x, y] > EDGE_KEEP and h[x, y] > 0.86:
            g[x, y, top + 1] = C["grass_hi"] if h[x, y] > 0.93 else C["grass_mid"]     # 坂の草
    return g


def build_fill_v2() -> np.ndarray:
    """段の下に積む埋め土（地図の端で高い段の下が見えるとき用、yaw 0）。地層の岩、高さ S。"""
    return rock_face_world(S)


def tile_builders() -> Dict[str, Callable[[], np.ndarray]]:
    """書き出す全タイル（アセット ID → 生成関数）。"""
    # どのタイルも「置く yaw」ごとに 1 つ（_r<yaw>）。yaw どおりに置くと、陸の草と湖面の模様がワールドで揃う。
    out: Dict[str, Callable[[], np.ndarray]] = {}
    for name, fn in (("deep", build_lake_deep_v2), ("lily", build_lake_lily_v2), ("reeds", build_lake_reeds_v2)):
        for r in ROTATIONS:
            out[f"lake_water_{name}_v2_r{r}"] = (lambda f=fn, rr=r: f(rr))
    for kind in SHORE_SDF:
        for r in ROTATIONS:
            out[f"lake_water_shore_{kind}_v2_r{r}"] = (lambda k=kind, rr=r: build_lake_shore_v2(k, rr))
    for kind in RIVER_EDGES:
        for r in ROTATIONS:
            out[f"river_{kind}_v2_r{r}"] = (lambda k=kind, rr=r: build_river_v2(k, rr))
    # 高台・崖・高台の川・滝・河口
    for v in GRASS_VARIANTS:
        out[PLATEAU_ASSET[v]] = (lambda vv=v: build_plateau_v2(vv))
    for kind in CLIFF_KINDS:
        for r in ROTATIONS:
            out[f"cliff_{kind}_v2_r{r}"] = (lambda k=kind, rr=r: build_cliff_v2(k, rr))
    for kind in RIVER_EDGES:
        for r in ROTATIONS:
            out[f"river_h1_{kind}_v2_r{r}"] = (lambda k=kind, rr=r: build_river_h1_v2(k, rr))
    for r in ROTATIONS:
        out[f"river_waterfall_v2_r{r}"] = (lambda rr=r: build_waterfall_v2(rr))
        out[f"river_mouth_v2_r{r}"] = (lambda rr=r: build_mouth_v2(rr))
    # 高い崖（2 段）・坂・埋め土
    for kind in CLIFF_KINDS:
        for r in ROTATIONS:
            out[f"cliff_tall_{kind}_v2_r{r}"] = (lambda k=kind, rr=r: build_cliff_v2(k, rr, drop=2))
    for r in ROTATIONS:
        out[f"ramp_grass_v2_r{r}"] = (lambda rr=r: build_ramp_v2(rr))
    for code in STEP_CODES:
        out[f"cliff_step_{code}_v2"] = (lambda c=code: build_step_v2(c))
    for kind in CROSSINGS:
        for r in ROTATIONS:
            out[f"river_{kind}_v2_r{r}"] = (lambda k=kind, rr=r: build_river_crossing_v2(k, rr))
            out[f"river_h1_{kind}_v2_r{r}"] = (lambda k=kind, rr=r: build_river_crossing_v2(k, rr, high=True))
    out[FILL_ASSET] = build_fill_v2
    return out


FILL_ASSET = "terrain_fill_v2"


PLATEAU_ASSET = {"a": "tile_plateau_grass_v2", "b": "tile_plateau_grass_v2b", "c": "tile_plateau_grass_v2c",
                 "flowers": "tile_plateau_flowers_v2",
                 "d": "tile_plateau_grass_v2d", "e": "tile_plateau_grass_v2e", "f": "tile_plateau_grass_v2f",
                 "clover": "tile_plateau_clover_v2", "pebbles": "tile_plateau_pebbles_v2",
                 "bare": "tile_plateau_bare_v2", "dry": "tile_plateau_dry_v2", "flowers2": "tile_plateau_flowers_v2b"}


def water_shape_of(asset_id: str) -> str | None:
    """EnvFX の water_shape（None は静的のまま）。"""
    if asset_id.startswith(("lake_water_deep", "lake_water_lily", "lake_water_reeds")):
        return "lake_water_deep"
    for kind, shape in SHORE_ENVFX.items():
        if asset_id.startswith(f"lake_water_shore_{kind}_"):
            return shape
    if asset_id.startswith("river_waterfall_"):
        return "river_waterfall"
    if asset_id.startswith("river_mouth_"):
        return "lake_water_shore_straight"     # 湖の面だけ動かす（川の短い区間は焼き込み色のまま）
    for kind in CROSSINGS:          # 橋・浅瀬は川の直線の形（板・飛び石は水色でないので岸の primitive に入る）
        if asset_id.startswith((f"river_{kind}_", f"river_h1_{kind}_")):
            return "river_straight"
    for kind in RIVER_EDGES:
        if asset_id.startswith((f"river_{kind}_", f"river_h1_{kind}_")):
            return f"river_{kind}"
    return None


def water_slots(prefix: str) -> List[int]:
    return [C[n] for n in WATER_V2_COLORS if n.startswith(prefix)]


def classify_water_faces(grid: np.ndarray, centers_vox: np.ndarray, normals: np.ndarray, lake: bool,
                         waterfall: bool = False) -> np.ndarray:
    """面ごとの primitive 番号（0 = solid_bank、1 = water_surface、2 = waterfall_surface）。
    centers_vox は面の中心を vox 単位・格子の原点基準で、normals は (x, y, z)=格子軸の法線。
    面の内側のボクセルの色で判定する（build_envfx_water_fixtures._water_parts と同じ考え方）。"""
    inside = np.floor(centers_vox - normals * 0.5).astype(int)
    slots = grid[inside[:, 0], inside[:, 1], inside[:, 2]]
    water = np.isin(slots, water_slots("water_" if lake else "wat_"))
    surface = water & (normals[:, 2] > 0)
    if not waterfall:
        return np.where(surface, 1, 0)
    # 滝: 水平な上下流の水面（z = 8 / 20）と、それ以外の水の面（幕・段）を分ける（_water_parts と同じ）
    z = inside[:, 2]
    surface &= (z == RIVER_Z) | (z == RIVER_H_Z)
    curtain = water & ~surface & (z > RIVER_Z)
    return np.select((surface, curtain), (1, 2), default=0)


__all__ = [n for n in dir() if not n.startswith("__")]
