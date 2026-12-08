"""SRPG 30×30 広大フィールド＆鬼神社向け 24 vox/tile タイル・プロップ拡張量産パック（新規20種）。

`srpg_terrain_builder.py` の 24×12×24 (1.0m × 0.5m × 1.0m, 歩行面 Y=0.0) 規格および
`SRPG_PALETTE` と完全互換なパレット＆座標契約で、以下の20アセットを数式3Dボクセル生成する:
  - 舗装石畳道路4種（直線・角・T字・十字路）
  - 鬼神社石畳・崖壁・石段（歩行昇降 0.0 -> +0.5m）・蓮池・黄金麦畑・桜吹雪草原
  - 桜の大木・3マス鳥居（中央くぐり抜け可）・石灯籠・2×2鬼神社の祠・遺跡柱（完全/破損）
  - 苔岩・木柵・道標・焚き火
"""

from __future__ import annotations

import math
from typing import Callable, Dict, List, Tuple

import numpy as np

if __package__:
    from .srpg_terrain_builder import C as BASE_C, SRPG_PALETTE, _add_foliage_cluster, _fill_soil_body, _hash3
else:
    from srpg_terrain_builder import C as BASE_C, SRPG_PALETTE, _add_foliage_cluster, _fill_soil_body, _hash3


T = 24
S = 12  # 0.5 m / tier

# SRPG_PALETTE (1..52) をそのまま継承し、53..66 へ和風鬼神社・桜・麦・焚き火の拡張色を追加
EXTRA_PALETTE: Dict[str, Tuple[int, Tuple[int, int, int]]] = {
    "lacquer_dk":  (53, (124,  24,  34)),
    "lacquer_mid": (54, (176,  36,  48)),
    "lacquer_hi":  (55, (218,  66,  72)),
    "gold_dk":     (56, (170, 130,  58)),
    "gold_hi":     (57, (242, 208, 114)),
    "sakura_deep": (58, (186,  96, 128)),
    "sakura_dk":   (59, (224, 136, 166)),
    "sakura_mid":  (60, (246, 182, 202)),
    "sakura_hi":   (61, (255, 228, 236)),
    "wheat_dk":    (62, (182, 140,  58)),
    "wheat_mid":   (63, (222, 184,  84)),
    "wheat_hi":    (64, (248, 222, 128)),
    "ember_mid":   (65, (242, 124,  38)),
    "ember_hi":    (66, (255, 224, 108)),
    "slate_deep":  (67, (38,   42,  56)),
    "slate_mid":   (68, (64,   70,  88)),
}

FIELD_PALETTE = {**SRPG_PALETTE, **EXTRA_PALETTE}
C = {k: v[0] for k, v in FIELD_PALETTE.items()}


def make_field_palette() -> List[Tuple[int, int, int]]:
    pal = [(0, 0, 0)] * 255
    for _, (slot, rgb) in FIELD_PALETTE.items():
        pal[slot - 1] = rgb
    return pal


def _paint_cobble_pixel(g: np.ndarray, x: int, y: int, z: int, seed: int) -> None:
    """苔目地入りの石畳パターンを1ピクセル塗る。"""
    bx, by = x // 4, y // 4
    lx, ly = x % 4, y % 4
    shift = (by % 2) * 2
    lx2 = (x + shift) % 4
    if lx2 == 0 or ly == 0:
        h = _hash3(x, y, z, seed + 17)
        g[x, y, z] = C["grass_dk"] if (h % 5 == 0) else C["stone_deep"]
    else:
        h = _hash3(bx, by, z, seed)
        if h % 5 == 0:
            g[x, y, z] = C["stone_hi"]
        elif h % 3 == 0:
            g[x, y, z] = C["stone_warm"]
        else:
            g[x, y, z] = C["stone_mid"]


def _build_cobble_road(dirs: Tuple[str, ...], seed: int) -> np.ndarray:
    """指定方向（N=+Y, S=-Y, E=+X, W=-X）へ接続する石畳道路タイル（24x24x12）。"""
    g = np.zeros((T, T, S), dtype=np.uint8)
    _fill_soil_body(g, S, C["grass_dk"], C["grass_mid"], C["grass_hi"], seed=seed)
    lo, hi = 5, 19  # 道路幅 14 vox（左右5 voxの草縁＋縁石）
    for x in range(T):
        for y in range(T):
            in_center = (lo <= x < hi) and (lo <= y < hi)
            on_n = ("N" in dirs) and (lo <= x < hi) and (y >= lo)
            on_s = ("S" in dirs) and (lo <= x < hi) and (y < hi)
            on_e = ("E" in dirs) and (lo <= y < hi) and (x >= lo)
            on_w = ("W" in dirs) and (lo <= y < hi) and (x < hi)
            in_road = in_center or on_n or on_s or on_e or on_w
            if not in_road:
                continue
            # 縁石判定（隣接1マスが草なら縁石）
            is_curb = False
            for dx, dy in ((-1, 0), (1, 0), (0, -1), (0, 1)):
                nx, ny = x + dx, y + dy
                if 0 <= nx < T and 0 <= ny < T:
                    nc = (lo <= nx < hi) and (lo <= ny < hi)
                    nn = ("N" in dirs) and (lo <= nx < hi) and (ny >= lo)
                    ns = ("S" in dirs) and (lo <= nx < hi) and (ny < hi)
                    ne = ("E" in dirs) and (lo <= ny < hi) and (nx >= lo)
                    nw = ("W" in dirs) and (lo <= ny < hi) and (nx < hi)
                    if not (nc or nn or ns or ne or nw):
                        is_curb = True
                        break
            g[x, y, S - 2] = C["stone_dk"]
            if is_curb:
                g[x, y, S - 1] = C["stone_hi"] if ((x + y) % 3 != 0) else C["stone_dk"]
            else:
                _paint_cobble_pixel(g, x, y, S - 1, seed)
    if len(dirs) == 4:
        # 十字路中央の暖色ダイヤ紋章
        for x in range(9, 15):
            for y in range(9, 15):
                d = abs(x - 11.5) + abs(y - 11.5)
                if d <= 2.6:
                    g[x, y, S - 1] = C["stone_lt"] if d <= 1.4 else C["gold_dk"]
    return g


def build_tile_cobble_straight() -> np.ndarray:
    return _build_cobble_road(("N", "S"), seed=1101)


def build_tile_cobble_corner() -> np.ndarray:
    return _build_cobble_road(("N", "E"), seed=1102)


def build_tile_cobble_t() -> np.ndarray:
    return _build_cobble_road(("N", "E", "W"), seed=1103)


def build_tile_cobble_cross() -> np.ndarray:
    return _build_cobble_road(("N", "S", "E", "W"), seed=1104)


def build_tile_shrine_flagstone() -> np.ndarray:
    """鬼神社境内の黒御影石＋真紅＆金縁ライン舗装タイル（24x24x12）。"""
    g = np.zeros((T, T, S), dtype=np.uint8)
    for x in range(T):
        for y in range(T):
            for z in range(S - 1):
                g[x, y, z] = C["slate_deep"] if (z % 4 == 0 or _hash3(x, y, z, 1201) % 3 == 0) else C["slate_mid"]
            # 上面：大きな6x6黒御影石＋縁に控えめな朱・金アクセント
            if x % 6 == 0 or y % 6 == 0:
                g[x, y, S - 1] = C["slate_deep"]
            elif x in (1, T - 2) and y in (1, T - 2):
                g[x, y, S - 1] = C["gold_dk"]
            elif (x in (11, 12) and y in (11, 12)):
                g[x, y, S - 1] = C["lacquer_mid"]
            else:
                h = _hash3(x // 6, y // 6, 3, 1209)
                g[x, y, S - 1] = C["stone_dk"] if (h % 3 == 0) else C["slate_mid"]
    return g


def build_tile_cliff_wall() -> np.ndarray:
    """高台・段差の側面用 岩盤崖ブロック（24x24x12, 上縁に草オーバーハング）。"""
    g = np.zeros((T, T, S), dtype=np.uint8)
    for x in range(T):
        for y in range(T):
            for z in range(S):
                h = _hash3(x // 2, y // 2, z // 2, 1301)
                if z >= S - 2:
                    g[x, y, z] = C["grass_hi"] if (z == S - 1 and h % 3 == 0) else (C["grass_mid"] if z == S - 1 else C["grass_dk"])
                elif z == S - 3 and _hash3(x, y, z, 1307) % 3 == 0:
                    g[x, y, z] = C["mtn_moss"]
                else:
                    # 岩層の段差と割れ目
                    if z % 4 == 0 and h % 2 == 0:
                        g[x, y, z] = C["mtn_deep"]
                    elif h % 4 == 0:
                        g[x, y, z] = C["mtn_hi"]
                    elif h % 2 == 0:
                        g[x, y, z] = C["mtn_mid"]
                    else:
                        g[x, y, z] = C["mtn_dk"]
    return g


def build_tile_stone_stairs() -> np.ndarray:
    """歩行昇降できる4段花崗岩の石段（24x24x24, y=0 が Y=0.0 -> y=23 が Y=+0.5）。"""
    g = np.zeros((T, T, S * 2), dtype=np.uint8)
    # 下層土台
    for x in range(T):
        for y in range(T):
            for z in range(S):
                g[x, y, z] = C["stone_deep"] if (z % 4 == 0) else C["stone_dk"]
    n_steps = 4
    for x in range(T):
        for y in range(T):
            step_idx = min(n_steps - 1, (y * n_steps) // T)
            top_z = S + int(round((step_idx + 1) * (S / float(n_steps))))
            is_curb = (x < 3) or (x >= T - 3)
            curb_top = min(S * 2, top_z + 2) if is_curb else top_z
            is_lip = (y == (step_idx * T) // n_steps)
            for z in range(S, curb_top):
                h = _hash3(x, y, z, 1409)
                if is_curb:
                    if z == curb_top - 1:
                        g[x, y, z] = C["mtn_moss"] if (h % 5 == 0) else C["stone_hi"]
                    else:
                        g[x, y, z] = C["stone_mid"] if (z % 2 == 0) else C["stone_dk"]
                elif z == top_z - 1:
                    g[x, y, z] = C["stone_lt"] if is_lip else (C["stone_hi"] if h % 4 == 0 else C["stone_warm"])
                else:
                    g[x, y, z] = C["stone_dk"] if (h % 3 == 0) else C["stone_mid"]
    return g


def build_tile_water_lily() -> np.ndarray:
    """蓮の葉と睡蓮の花が浮かぶ穏やかな水辺タイル（24x24x12）。"""
    g = np.zeros((T, T, S), dtype=np.uint8)
    for x in range(T):
        for y in range(T):
            for z in range(S - 2):
                g[x, y, z] = C["wat_deep"] if z < S - 4 else C["wat_mid"]
            h = _hash3(x, y, 5, 1501)
            g[x, y, S - 2] = C["wat_light"] if ((x + y) % 7 == 0 or h % 9 == 0) else C["wat_mid"]
    # 2枚の睡蓮の葉（z = S-1 の水面浮き）
    for cx, cy, rad in ((8.0, 9.0, 4.3), (17.0, 16.0, 3.6)):
        for x in range(T):
            for y in range(T):
                dx, dy = x - cx, y - cy
                if dx * dx + dy * dy <= rad * rad:
                    # 蓮の切れ込み
                    if not (dx > 0 and abs(dy) < 1.1):
                        g[x, y, S - 1] = C["oak_hi"] if (dx * dx + dy * dy < (rad - 1.4) ** 2) else C["oak_mid"]
    # ピンクの睡蓮花（1輪）
    for dx in (-1, 0, 1):
        for dy in (-1, 0, 1):
            if abs(dx) + abs(dy) <= 1:
                g[8 + dx, 9 + dy, S - 1] = C["flower_yel"] if (dx == 0 and dy == 0) else C["sakura_mid"]
    return g


def build_tile_wheat_field() -> np.ndarray:
    """黄金色の麦穂が実る畑タイル（24x24x20, 歩行面 Y=0.0）。"""
    g = np.zeros((T, T, S + 8), dtype=np.uint8)
    for x in range(T):
        for y in range(T):
            for z in range(S):
                ridge = 1 if (y % 4 in (1, 2)) else 0
                if z == S - 1:
                    g[x, y, z] = C["dirt_hi"] if ridge else C["dirt_dk"]
                else:
                    g[x, y, z] = C["dirt_deep"] if z < S // 3 else C["dirt_mid"]
    # 畝に沿って実る黄金麦穂（z = S..S+7）
    for x in range(1, T - 1, 2):
        for y in range(1, T - 1, 3):
            h = _hash3(x, y, 7, 1601)
            stalk_h = 5 + (h % 3)
            for dz in range(stalk_h):
                z = S + dz
                ox = 1 if (dz >= stalk_h - 2 and h % 2 == 0 and x + 1 < T) else 0
                col = C["wheat_hi"] if dz >= stalk_h - 2 else (C["wheat_mid"] if dz >= 2 else C["wheat_dk"])
                g[x + ox, y, z] = col
    return g


def build_tile_sakura_grass() -> np.ndarray:
    """桜の花びらが舞い散る草原タイル（24x24x12）。"""
    g = np.zeros((T, T, S), dtype=np.uint8)
    _fill_soil_body(g, S, C["grass_dk"], C["grass_mid"], C["grass_hi"], seed=1701)
    for x in range(T):
        for y in range(T):
            h = _hash3(x, y, 11, 1709)
            if h % 11 == 0:
                g[x, y, S - 1] = C["sakura_hi"] if (h % 22 == 0) else C["sakura_mid"]
            elif h % 19 == 0:
                g[x, y, S - 1] = C["sakura_dk"]
    return g


def build_prop_tree_sakura() -> np.ndarray:
    """満開の桜の大木（24x24x46, 接地 z=0）。"""
    H = 46
    g = np.zeros((T, T, H), dtype=np.uint8)
    cx = cy = (T - 1) / 2.0
    # 趣のあるやや曲がった濃茶の桜幹と根張り
    for z in range(24):
        bend_x = math.sin(z * 0.14) * 1.4
        bend_y = math.cos(z * 0.12) * 0.8
        rad = 3.2 - z * 0.06 if z > 4 else 4.2 - z * 0.35
        for x in range(T):
            for y in range(T):
                if math.hypot(x - (cx + bend_x), y - (cy + bend_y)) <= rad:
                    h = _hash3(x, y, z, 1801)
                    g[x, y, z] = C["bark_deep"] if (x < cx or h % 3 == 0) else C["bark_dk"]
    sakura_cols = (C["sakura_deep"], C["sakura_dk"], C["sakura_mid"], C["sakura_hi"])
    for lx, ly, lz, rx, ry, rz, sd in (
        (cx,       cy,       33.0, 9.8, 9.8, 7.2, 1811),
        (cx - 5.2, cy - 3.6, 28.5, 6.8, 6.5, 5.4, 1812),
        (cx + 5.4, cy + 3.2, 29.5, 6.8, 6.5, 5.4, 1813),
        (cx + 4.0, cy - 4.8, 30.5, 6.2, 6.0, 5.0, 1814),
        (cx - 3.8, cy + 4.8, 31.0, 6.2, 6.0, 5.0, 1815),
        (cx,       cy,       39.0, 7.0, 7.0, 5.2, 1816),
    ):
        _add_foliage_cluster(g, lx, ly, lz, rx, ry, rz, sakura_cols, seed=sd)
    return g


def build_prop_torii_gate() -> np.ndarray:
    """鬼神社への象徴・3マス幅の大鳥居（72x24x64, 中央マスは歩行通過可能！）。"""
    W, D, H = 3 * T, T, 64
    g = np.zeros((W, D, H), dtype=np.uint8)
    cy = D // 2
    # 左右の太い朱塗り柱（x=14 と x=57 -> 中央x=24..47が完全開放！）
    for px in (15, W - 16):
        for z in range(52):
            rad = 4.4 if z < 6 else 3.1
            for x in range(px - 5, px + 6):
                for y in range(cy - 5, cy + 6):
                    if math.hypot(x - px, y - cy) <= rad:
                        if z < 6:
                            g[x, y, z] = C["slate_deep"] if z < 2 else C["slate_mid"]
                        else:
                            g[x, y, z] = C["lacquer_hi"] if (y < cy) else (C["lacquer_dk"] if y > cy + 1 else C["lacquer_mid"])
    # 下貫（ぬき: z=41..45, 左右へ突き出す）
    for x in range(5, W - 5):
        for y in range(cy - 2, cy + 3):
            for z in range(41, 45):
                g[x, y, z] = C["gold_hi"] if (x in (5, 6, W - 6, W - 7)) else C["lacquer_mid"]
    # 額束（中央扁額: 金枠＋黒漆＋金紋）
    for x in range(W // 2 - 4, W // 2 + 5):
        for y in range(cy - 3, cy + 4):
            for z in range(45, 54):
                is_border = x in (W // 2 - 4, W // 2 + 4) or z in (45, 53)
                g[x, y, z] = C["gold_hi"] if is_border else (C["gold_dk"] if (abs(x - W // 2) <= 1 and 48 <= z <= 50) else C["slate_deep"])
    # 笠木＆島木（反り上がる上梁＋黒瓦屋根: z=53..62）
    for x in range(1, W - 1):
        u = abs(x - (W - 1) / 2.0) / ((W - 1) / 2.0)
        lift = int(round((u ** 2.4) * 5.0))
        for y in range(cy - 4, cy + 5):
            for z in range(53 + lift, 57 + lift):
                if z < H:
                    g[x, y, z] = C["lacquer_hi"] if z == 56 + lift else C["lacquer_mid"]
        for y in range(cy - 5, cy + 6):
            for z in range(57 + lift, min(H, 60 + lift)):
                g[x, y, z] = C["slate_mid"] if z == 59 + lift else C["slate_deep"]
    return g


def build_prop_stone_lantern() -> np.ndarray:
    """神社参道の石灯籠（24x24x34, 暖色の灯火入り）。"""
    H = 34
    g = np.zeros((T, T, H), dtype=np.uint8)
    cx = cy = (T - 1) / 2.0
    for x in range(T):
        for y in range(T):
            dx, dy = abs(x - cx), abs(y - cy)
            r = math.hypot(dx, dy)
            # 基礎台座 (z=0..4)
            if r <= 6.2:
                for z in range(4):
                    g[x, y, z] = C["stone_dk"] if z < 2 else C["stone_mid"]
            # 竿柱 (z=4..16)
            if r <= 2.6:
                for z in range(4, 16):
                    g[x, y, z] = C["stone_mid"] if (z % 3 != 0) else C["stone_dk"]
            # 中台 (z=16..19)
            if max(dx, dy) <= 5.2:
                for z in range(16, 19):
                    g[x, y, z] = C["stone_hi"] if z == 18 else C["stone_mid"]
            # 火袋 (z=19..25: 4隅に石柱、内部は暖かい灯火！)
            if max(dx, dy) <= 3.8:
                for z in range(19, 25):
                    if dx >= 2.3 and dy >= 2.3:
                        g[x, y, z] = C["stone_dk"]
                    elif max(dx, dy) <= 2.4 and 20 <= z <= 23:
                        g[x, y, z] = C["ember_hi"] if (z in (21, 22)) else C["ember_mid"]
            # 笠屋根 (z=25..31)
            for z in range(25, 31):
                half = 7.0 - (z - 25) * 1.15
                if max(dx, dy) <= half:
                    g[x, y, z] = C["mtn_moss"] if (z == 27 and _hash3(x, y, z, 1901) % 5 == 0) else (C["stone_hi"] if z >= 29 else C["stone_mid"])
            # 宝珠 (z=31..34)
            if r <= 1.8:
                for z in range(31, 34):
                    g[x, y, z] = C["stone_lt"]
    return g


def build_prop_shrine_altar() -> np.ndarray:
    """高台鬼神社の中心ランドマーク・2×2社殿＆紅結晶祭壇（48x48x42）。"""
    W, D, H = 2 * T, 2 * T, 42
    g = np.zeros((W, D, H), dtype=np.uint8)
    cx = cy = (W - 1) / 2.0
    # 1) 2段石基壇 (z=0..8)
    for x in range(4, W - 4):
        for y in range(4, D - 4):
            for z in range(4):
                g[x, y, z] = C["slate_mid"] if z == 3 else C["slate_deep"]
    for x in range(8, W - 8):
        for y in range(8, D - 8):
            for z in range(4, 8):
                g[x, y, z] = C["stone_hi"] if z == 7 else C["stone_dk"]
    # 正面石階段（南側 y=4..8）
    for x in range(18, 30):
        for y in range(4, 9):
            g[x, y, 4] = C["stone_warm"]
            if y >= 6:
                g[x, y, 5] = C["stone_hi"]
                g[x, y, 6] = C["stone_hi"]
    # 2) 四隅の朱塗り社柱 (z=8..27)
    for px in (12, W - 13):
        for py in (12, D - 13):
            for x in range(px - 2, px + 3):
                for y in range(py - 2, py + 3):
                    for z in range(8, 27):
                        g[x, y, z] = C["gold_hi"] if z in (8, 9, 25, 26) else C["lacquer_mid"]
    # 3) 中央の鬼神祭壇＆浮遊する真紅宝玉
    for x in range(19, 29):
        for y in range(19, 29):
            for z in range(8, 15):
                g[x, y, z] = C["gold_hi"] if z == 14 else C["lacquer_dk"]
    for x in range(21, 27):
        for y in range(21, 27):
            for z in range(16, 23):
                if abs(x - cx) + abs(y - cy) + abs(z - 19.0) <= 3.6:
                    g[x, y, z] = C["ember_hi"] if (abs(x - cx) <= 1.0 and abs(y - cy) <= 1.0 and z == 19) else C["lacquer_hi"]
    # 4) 重厚な入母屋風の黒瓦反り屋根＋金鯱棟飾り (z=26..41)
    for k in range(12):
        z = 26 + k
        half = 21 - k * 1.35
        for x in range(W):
            for y in range(D):
                dx, dy = abs(x - cx), abs(y - cy)
                if dx <= half and dy <= half:
                    is_ridge = (k >= 10) or (abs(dx - half) < 1.2 and abs(dy - half) < 1.2)
                    g[x, y, z] = C["gold_hi"] if is_ridge else (C["slate_mid"] if (x + y) % 3 == 0 else C["slate_deep"])
    # 棟頂の金飾り
    for x in range(18, 30):
        g[x, 23:25, 38:40] = C["gold_hi"]
    g[17:19, 23:25, 39:42] = C["gold_hi"]
    g[29:31, 23:25, 39:42] = C["gold_hi"]
    return g


def build_prop_ruin_pillar() -> np.ndarray:
    """苔むした古代石柱（24x24x42）。"""
    H = 42
    g = np.zeros((T, T, H), dtype=np.uint8)
    cx = cy = (T - 1) / 2.0
    for x in range(T):
        for y in range(T):
            dx, dy = abs(x - cx), abs(y - cy)
            r = math.hypot(dx, dy)
            if max(dx, dy) <= 6.5:
                for z in range(5):
                    g[x, y, z] = C["stone_dk"] if z < 2 else C["stone_mid"]
            if r <= 4.4:
                for z in range(5, 36):
                    h = _hash3(x, y, z, 2001)
                    if z % 8 == 0:
                        g[x, y, z] = C["stone_deep"]
                    elif z < 16 and h % 5 == 0 and x < cx:
                        g[x, y, z] = C["mtn_moss"]
                    else:
                        g[x, y, z] = C["stone_hi"] if (h % 4 == 0) else C["stone_mid"]
            if max(dx, dy) <= 6.5:
                for z in range(36, 41):
                    g[x, y, z] = C["mtn_moss"] if (z == 40 and _hash3(x, y, z, 2009) % 3 == 0) else C["stone_hi"]
    return g


def build_prop_ruin_pillar_broken() -> np.ndarray:
    """折れた古代石柱と周囲の瓦礫（24x24x24）。"""
    H = 24
    g = np.zeros((T, T, H), dtype=np.uint8)
    cx = cy = (T - 1) / 2.0
    for x in range(T):
        for y in range(T):
            dx, dy = abs(x - cx), abs(y - cy)
            r = math.hypot(dx, dy)
            if max(dx, dy) <= 6.5:
                for z in range(5):
                    g[x, y, z] = C["stone_dk"] if z < 2 else C["stone_mid"]
            max_z = int(15 + (x - cx) * 0.9 - (y - cy) * 0.5)
            if r <= 4.4:
                for z in range(5, min(H, max(6, max_z))):
                    h = _hash3(x, y, z, 2101)
                    g[x, y, z] = C["mtn_moss"] if (z >= max_z - 2 and h % 3 == 0) else (C["stone_hi"] if h % 4 == 0 else C["stone_mid"])
    # 周囲に転がる石瓦礫
    for rx, ry, rz in ((4, 17, 4), (18, 6, 3), (17, 17, 5)):
        g[rx - 2:rx + 2, ry - 2:ry + 2, 0:rz] = C["stone_dk"]
        g[rx - 1:rx + 1, ry - 1:ry + 1, rz - 1:rz] = C["stone_hi"]
    return g


def build_prop_mossy_boulder() -> np.ndarray:
    """苔むした渓谷岩塊クラスター（24x24x22）。"""
    H = 22
    g = np.zeros((T, T, H), dtype=np.uint8)
    for bx, by, bz, rx, ry, rz, sd in (
        (11.0, 12.0, 7.5, 7.6, 7.0, 8.2, 2201),
        (16.5,  8.5, 4.5, 5.2, 5.0, 5.2, 2202),
        ( 6.5, 16.0, 4.0, 4.8, 4.8, 4.6, 2203),
    ):
        for x in range(T):
            for y in range(T):
                for z in range(H):
                    d = ((x - bx) / rx) ** 2 + ((y - by) / ry) ** 2 + ((z - bz) / rz) ** 2
                    h = _hash3(x, y, z, sd)
                    if d <= 1.0 + ((h % 7) - 3) * 0.05:
                        if z > bz + rz * 0.38 and h % 3 != 0:
                            g[x, y, z] = C["mtn_moss"] if (h % 2 == 0) else C["grass_mid"]
                        elif z < 4:
                            g[x, y, z] = C["mtn_deep"]
                        else:
                            g[x, y, z] = C["mtn_hi"] if (z > bz and h % 3 == 0) else C["mtn_mid"]
    return g


def build_prop_wood_fence() -> np.ndarray:
    """街道・牧草地沿いの木製柵（24x24x14, X軸中央に連続連結）。"""
    H = 14
    g = np.zeros((T, T, H), dtype=np.uint8)
    # 左右の柱（x=2..5, x=18..21）
    for px0 in (2, 18):
        g[px0:px0 + 4, 10:14, 0:13] = C["bark_dk"]
        g[px0:px0 + 4, 10:14, 12:14] = C["wood_hi"]
    # 2段横木レール（x=0..23 全幅貫通で隣タイルとシームレス接続！）
    for z0 in (4, 9):
        g[0:T, 11:13, z0:z0 + 2] = C["wood_mid"]
        g[0:T, 11:13, z0 + 1:z0 + 2] = C["wood_hi"]
    return g


def build_prop_signpost() -> np.ndarray:
    """街道分岐の道標（24x24x30）。"""
    H = 30
    g = np.zeros((T, T, H), dtype=np.uint8)
    # 石囲い根元＋木柱
    g[9:15, 9:15, 0:3] = C["stone_mid"]
    g[10:14, 10:14, 2:28] = C["bark_dk"]
    g[10:14, 10:14, 28:30] = C["wood_hi"]
    # 右向き案内板（z=20..25）
    g[10:22, 11:13, 20:25] = C["wood_mid"]
    g[22:24, 11:13, 21:24] = C["wood_hi"]
    g[13:20, 10:11, 22:23] = C["bark_deep"]  # 文字ライン
    # 左向き案内板（z=14..18）
    g[2:14, 11:13, 14:18] = C["wood_hi"]
    g[0:2, 11:13, 15:17] = C["wood_mid"]
    g[4:11, 10:11, 16:17] = C["bark_deep"]
    return g


def build_prop_campfire() -> np.ndarray:
    """野営地の焚き火（石囲い＋組んだ薪＋燃え上がる炎, 24x24x18）。"""
    H = 18
    g = np.zeros((T, T, H), dtype=np.uint8)
    cx = cy = (T - 1) / 2.0
    # 1) 石囲いリング
    for deg in range(0, 360, 36):
        rad = math.radians(deg)
        sx, sy = int(round(cx + math.cos(rad) * 7.2)), int(round(cy + math.sin(rad) * 7.2))
        g[max(0, sx - 2):min(T, sx + 2), max(0, sy - 2):min(T, sy + 2), 0:4] = C["stone_dk"]
        g[max(0, sx - 1):min(T, sx + 1), max(0, sy - 1):min(T, sy + 1), 3:5] = C["stone_hi"]
    # 2) 焦げた灰＋交差する薪
    for x in range(6, 18):
        for y in range(6, 18):
            if math.hypot(x - cx, y - cy) <= 5.5:
                g[x, y, 0:2] = C["slate_deep"]
    for i in range(-5, 6):
        g[11 + i:13 + i, 11 + i:13 + i, 1:4] = C["bark_mid"]
        g[11 + i:13 + i, 11 - i:13 - i, 2:5] = C["bark_dk"]
    # 3) 炎のコア（黄白→橙→赤の先細りボクセル炎）
    for z in range(3, 16):
        rad = max(0.8, 4.2 - (z - 3) * 0.28)
        for x in range(7, 17):
            for y in range(7, 17):
                d = math.hypot(x - cx, y - cy)
                if d <= rad + ((_hash3(x, y, z, 2301) % 3) - 1) * 0.45:
                    if d < rad * 0.48 and z < 11:
                        g[x, y, z] = C["ember_hi"]
                    elif z < 13:
                        g[x, y, z] = C["ember_mid"]
                    else:
                        g[x, y, z] = C["aut_dk"]
    return g


# (asset_id, builder_fn, top_z_vox, ao_strength)
FIELD_ASSET_SPECS: Tuple[Tuple[str, Callable[[], np.ndarray], float, float], ...] = (
    ("tile_cobble_straight",   build_tile_cobble_straight,   float(S), 0.20),
    ("tile_cobble_corner",     build_tile_cobble_corner,     float(S), 0.20),
    ("tile_cobble_t",          build_tile_cobble_t,          float(S), 0.20),
    ("tile_cobble_cross",      build_tile_cobble_cross,      float(S), 0.20),
    ("tile_shrine_flagstone",  build_tile_shrine_flagstone,  float(S), 0.20),
    ("tile_cliff_wall",        build_tile_cliff_wall,        float(S), 0.28),
    ("tile_stone_stairs",      build_tile_stone_stairs,      float(S), 0.28),
    ("tile_water_lily",        build_tile_water_lily,        float(S), 0.15),
    ("tile_wheat_field",       build_tile_wheat_field,       float(S), 0.22),
    ("tile_sakura_grass",      build_tile_sakura_grass,      float(S), 0.18),
    ("prop_tree_sakura",       build_prop_tree_sakura,       0.0,      0.35),
    ("prop_torii_gate",        build_prop_torii_gate,        0.0,      0.32),
    ("prop_stone_lantern",     build_prop_stone_lantern,     0.0,      0.30),
    ("prop_shrine_altar",      build_prop_shrine_altar,      0.0,      0.35),
    ("prop_ruin_pillar",       build_prop_ruin_pillar,       0.0,      0.32),
    ("prop_ruin_pillar_broken", build_prop_ruin_pillar_broken, 0.0,    0.32),
    ("prop_mossy_boulder",     build_prop_mossy_boulder,     0.0,      0.32),
    ("prop_wood_fence",        build_prop_wood_fence,        0.0,      0.24),
    ("prop_signpost",          build_prop_signpost,          0.0,      0.24),
    ("prop_campfire",          build_prop_campfire,          0.0,      0.28),
)
