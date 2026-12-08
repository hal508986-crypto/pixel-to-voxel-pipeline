"""「湖畔の森：タクティカルマップ」向け 24 vox/tile 専用アセットパック（新規18種）。

特徴:
- 四角いブロック水面ではなく、24×24 vox の解像度と連続距離場（SDF）を活かした
  「曲線・入り江・突き出し岬・草オーバーハング＋土崖岸壁」の有機的な湖岸オートタイル群。
- 澄んだターコイズブルーの湖面（睡蓮・葦・浅瀬岩）、S字の明るい砂土小道、
  3箇所の段丘土崖、豊かな黄緑〜深緑グラデの広葉樹・花咲き低木・紫ルピナスを数式3Dで構築。
- 全アセット 1タイル = 24 vox = 1.0m（段差 12 vox = 0.5m, 歩行面 Y=0.0）。
"""

from __future__ import annotations

import math
from typing import Callable, Dict, List, Tuple

import numpy as np

if __package__:
    from .srpg_terrain_builder import _hash3
else:
    from srpg_terrain_builder import _hash3


T = 24
S = 12  # 1段 = 0.5m

# 湖畔の森専用カラーパレット (1..52): 鮮やかな春夏の草緑・暖かな砂土道・澄んだターコイズ湖・睡蓮・広葉樹
LAKE_PALETTE: Dict[str, Tuple[int, Tuple[int, int, int]]] = {
    # Lush sunlit grass
    "grass_deep":   (1,  (72,  122,  52)),
    "grass_dk":     (2,  (96,  152,  62)),
    "grass_mid":    (3,  (124, 178,  74)),
    "grass_hi":     (4,  (156, 202,  88)),
    "grass_sun":    (5,  (184, 218, 108)),
    # Warm earthy cliff & soil banks
    "soil_deep":    (6,  (82,   58,  42)),
    "soil_dk":      (7,  (112,  80,  56)),
    "soil_mid":     (8,  (144, 106,  74)),
    "soil_hi":      (9,  (174, 134,  96)),
    "soil_wet":     (10, (74,   66,  54)),
    # Warm sandy dirt trail
    "path_edge":    (11, (162, 134,  92)),
    "path_dk":      (12, (186, 154, 106)),
    "path_mid":     (13, (212, 180, 128)),
    "path_hi":      (14, (232, 204, 152)),
    # Clear turquoise-cerulean forest lake
    "water_deep":   (15, (32,  106, 146)),
    "water_mid":    (16, (44,  134, 168)),
    "water_teal":   (17, (58,  158, 178)),
    "water_shal":   (18, (88,  182, 188)),
    "water_glint":  (19, (156, 222, 232)),
    "water_foam":   (20, (206, 240, 246)),
    # Lily pads, lotus blossoms, reeds
    "lily_dk":      (21, (54,  118,  58)),
    "lily_mid":     (22, (82,  156,  74)),
    "lily_hi":      (23, (124, 192,  96)),
    "reed_dk":      (24, (64,  104,  52)),
    "reed_mid":     (25, (98,  144,  68)),
    "reed_tip":     (26, (158, 176,  92)),
    "cattail":      (27, (118,  72,  46)),
    # Deciduous oak/forest trees (rich sunlit chartreuse -> deep shadow canopy)
    "bark_deep":    (28, (68,   46,  32)),
    "bark_mid":     (29, (102,  70,  46)),
    "bark_hi":      (30, (134,  96,  64)),
    "leaf_deep":    (31, (38,   82,  44)),
    "leaf_dk":      (32, (58,  118,  52)),
    "leaf_mid":     (33, (94,  158,  64)),
    "leaf_hi":      (34, (144, 198,  78)),
    "leaf_sun":     (35, (194, 226, 108)),
    # Mossy boulders & shoreline stones
    "rock_deep":    (36, (76,   82,  86)),
    "rock_dk":      (37, (108, 114, 118)),
    "rock_mid":     (38, (144, 148, 150)),
    "rock_hi":      (39, (182, 184, 182)),
    # Wildflowers (white lotus/daisies, yellow buttercups, pink blossoms, purple lupines)
    "flw_white":    (40, (248, 248, 238)),
    "flw_cream":    (41, (244, 234, 184)),
    "flw_yellow":   (42, (246, 210,  76)),
    "flw_pink_dk":  (43, (212, 112, 134)),
    "flw_pink_hi":  (44, (244, 164, 182)),
    "flw_purp_dk":  (45, (124,  76, 168)),
    "flw_purp_hi":  (46, (176, 126, 224)),
}

C = {k: v[0] for k, v in LAKE_PALETTE.items()}


def make_lakeside_palette() -> List[Tuple[int, int, int]]:
    pal = [(0, 0, 0)] * 255
    for _, (slot, rgb) in LAKE_PALETTE.items():
        pal[slot - 1] = rgb
    return pal


def _soil_col(x: int, y: int, z: int, seed: int = 7101) -> int:
    """土＋小石の自然な地層色。"""
    band = z // 3
    h = _hash3(x // 2, y // 2, band, seed)
    if z < 3:
        return C["soil_deep"] if h % 2 == 0 else C["soil_dk"]
    if (x + band * 5) % 9 == 0 and h % 3 == 0:
        return C["soil_deep"]
    if h % 7 == 0 and 2 <= z <= 7:
        return C["rock_dk"] if (h % 2 == 0) else C["soil_hi"]
    return C["soil_mid"] if (h % 3 != 0) else (C["soil_hi"] if band >= 2 else C["soil_dk"])


def _grass_top_col(x: int, y: int, seed: int = 7201) -> int:
    """日当たりの良い鮮やかな芝生の色ムラ。"""
    n = math.sin(x * 0.28 + 0.4) * math.cos(y * 0.26 - 0.2)
    h = _hash3(x, y, 3, seed)
    h2 = _hash3(x // 2, y // 2, 1, seed + 13)
    if n > 0.42 and h % 3 == 0:
        return C["grass_sun"]
    if n > 0.12 or h2 % 4 == 0:
        return C["grass_hi"] if (h % 3 != 0) else C["grass_mid"]
    if n < -0.42 and h % 2 == 0:
        return C["grass_deep"]
    return C["grass_mid"] if (h % 3 != 0) else C["grass_dk"]


def _fill_grass_block(g: np.ndarray, seed: int = 7201) -> None:
    """土台 (z=0..8) + 草オーバーハング層 (z=9..11) を塗る。"""
    for x in range(T):
        for y in range(T):
            for z in range(S - 3):
                g[x, y, z] = _soil_col(x, y, z, seed)
            # Thick lush turf top with organic hanging fringe on sides
            edge = (x in (0, T - 1) or y in (0, T - 1))
            hang = (_hash3(x, y, 9, seed) % 3 == 0)
            g[x, y, S - 3] = C["grass_deep"] if (edge and hang) else _soil_col(x, y, S - 3, seed)
            g[x, y, S - 2] = C["grass_dk"] if (edge or _hash3(x, y, 10, seed) % 2 == 0) else C["grass_mid"]
            g[x, y, S - 1] = _grass_top_col(x, y, seed)


def _fill_water_column(g: np.ndarray, x: int, y: int, shore_dist: float, seed: int = 7301) -> None:
    """澄んだターコイズブルーの湖柱 (z=0..7, 岸に近いほど浅瀬ターコイズ＆さざ波)。"""
    for z in range(4):
        g[x, y, z] = C["soil_wet"] if shore_dist < 4.5 else C["water_deep"]
    for z in range(4, 7):
        g[x, y, z] = C["water_mid"] if shore_dist < 7.0 else C["water_deep"]
    # Water surface at z=7
    wave = math.sin(x * 0.36 + y * 0.22) + math.cos(y * 0.42 - x * 0.16)
    h = _hash3(x, y, 7, seed)
    if shore_dist < 1.8:
        g[x, y, 7] = C["water_foam"] if (h % 3 != 0) else C["water_glint"]
    elif shore_dist < 4.5:
        g[x, y, 7] = C["water_glint"] if (wave > 0.85) else C["water_shal"]
    elif shore_dist < 8.5:
        g[x, y, 7] = C["water_shal"] if (wave > 0.7) else C["water_teal"]
    else:
        if wave > 1.32 and h % 2 == 0:
            g[x, y, 7] = C["water_glint"]
        elif wave > 0.55:
            g[x, y, 7] = C["water_teal"]
        elif wave < -0.75:
            g[x, y, 7] = C["water_deep"]
        else:
            g[x, y, 7] = C["water_mid"]


def _build_sdf_shore(sdf_fn: Callable[[float, float], float], seed: int = 7350) -> np.ndarray:
    """連続距離場 sdf(x, y) (>0 が陸・草地、<=0 が湖面) から有機的な曲線湖岸タイルを構築する。"""
    g = np.zeros((T, T, S), dtype=np.uint8)
    for x in range(T):
        for y in range(T):
            # Add tiny gentle organic ripple only inside interior so tile boundaries align seamlessly!
            edge_fade = min(x, T - 1 - x, y, T - 1 - y) / 4.0
            fade = max(0.0, min(1.0, edge_fade))
            wiggle = fade * (0.95 * math.sin(x * 0.42 + y * 0.29) + 0.65 * math.cos(y * 0.37 - x * 0.21))
            d = sdf_fn(x + 0.5, y + 0.5) + wiggle
            if d > 0.0:
                # Land side: soil bank + lush overhanging grass lip (grass extends 1.2 vox further over bank!)
                for z in range(S - 2):
                    if d > 0.7 or z < 7:
                        g[x, y, z] = _soil_col(x, y, z, seed) if z >= 4 else C["soil_wet"]
                g[x, y, S - 2] = C["grass_deep"] if d < 2.2 else C["grass_dk"]
                g[x, y, S - 1] = C["grass_hi"] if (d < 2.6 and _hash3(x, y, 1, seed) % 2 == 0) else _grass_top_col(x, y, seed)
            else:
                _fill_water_column(g, x, y, -d, seed=seed)
                # Subtle grassy overhang lip right above water edge
                if d > -1.05 and _hash3(x, y, 11, seed) % 3 != 0:
                    g[x, y, S - 1] = C["grass_dk"]
    return g


# ==============================================================================
# 1. 曲線湖岸オートタイル＆湖面タイル (9種, すべて名前に "water" を含め非歩行化)
# ==============================================================================

def build_lake_water_deep() -> np.ndarray:
    """湖の中央水面タイル（澄んだターコイズ〜青のグラデと穏やかな波）。"""
    g = np.zeros((T, T, S), dtype=np.uint8)
    for x in range(T):
        for y in range(T):
            _fill_water_column(g, x, y, 12.0, seed=7301)
    return g


def build_lake_water_lily() -> np.ndarray:
    """睡蓮の葉と白い蓮の花が浮かぶ湖面タイル。"""
    g = build_lake_water_deep()
    pads = [
        (8.5,  9.0,  4.4, True,  0.4),
        (16.5, 14.5, 3.6, False, 2.1),
        (11.0, 18.0, 2.7, False, 4.5),
    ]
    for cx, cy, rad, has_flower, notch_ang in pads:
        for x in range(T):
            for y in range(T):
                dx, dy = x + 0.5 - cx, y + 0.5 - cy
                d = math.hypot(dx, dy)
                ang = math.atan2(dy, dx)
                # Classic V-notch in lily pad
                diff = abs((ang - notch_ang + math.pi) % (2 * math.pi) - math.pi)
                if d <= rad and not (diff < 0.34 and d > 0.9):
                    g[x, y, 8] = C["lily_hi"] if d > rad - 1.1 else (C["lily_mid"] if d > 1.4 else C["lily_dk"])
        if has_flower:
            ix, iy = int(round(cx)), int(round(cy))
            for ox, oy in ((0, 0), (1, 0), (-1, 0), (0, 1), (0, -1)):
                if 0 <= ix + ox < T and 0 <= iy + oy < T:
                    g[ix + ox, iy + oy, 9] = C["flw_white"]
            g[ix, iy, 10] = C["flw_yellow"]
    return g


def build_lake_water_reeds() -> np.ndarray:
    """水辺に揺れる葦（ガマ）クラスター（ベース水面は lake_water_deep と完全シームレス！）。"""
    g = np.zeros((T, T, S + 14), dtype=np.uint8)
    for x in range(T):
        for y in range(T):
            _fill_water_column(g, x, y, 12.0, seed=7301)
    # Tall slender green reed blades + brown cattail spikes + subtle ripples around stems
    stalks = [
        (7.5,  9.5,  14, 0.14,  0.06, True),
        (10.0, 8.0,  16, 0.08, -0.10, False),
        (12.5, 11.0, 15, -0.12, 0.08, True),
        (9.0,  13.5, 12, -0.10, 0.14, False),
        (15.0, 10.0, 13, 0.15,  0.04, False),
        (11.5, 15.0, 11, 0.04,  0.16, False),
    ]
    for sx, sy, sh, lx, ly, has_cattail in stalks:
        ix, iy = int(round(sx)), int(round(sy))
        for ox in (-1, 0, 1):
            for oy in (-1, 0, 1):
                if abs(ox) + abs(oy) == 1 and 0 <= ix + ox < T and 0 <= iy + oy < T:
                    g[ix + ox, iy + oy, 7] = C["water_shal"]
        for dz in range(sh):
            z = 7 + dz
            if z >= g.shape[2]:
                break
            px = int(round(sx + lx * dz))
            py = int(round(sy + ly * dz))
            if 0 <= px < T and 0 <= py < T:
                if has_cattail and sh - 5 <= dz <= sh - 2:
                    g[px, py, z] = C["cattail"]
                else:
                    g[px, py, z] = C["reed_dk"] if dz < 4 else (C["reed_mid"] if dz < sh - 3 else C["reed_tip"])
    return g


def build_lake_water_rocks() -> np.ndarray:
    """湖岸の浅瀬に顔を出す丸い水辺岩（ベース水面は lake_water_deep と完全シームレス、岩際のみ白波リング！）。"""
    g = np.zeros((T, T, S + 6), dtype=np.uint8)
    for x in range(T):
        for y in range(T):
            _fill_water_column(g, x, y, 12.0, seed=7301)
    stones = [
        (10.5, 11.0, 5.4, 4.6, 15),
        (16.5, 15.0, 3.5, 3.2, 12),
        (6.0,  15.5, 2.6, 2.4, 10),
    ]
    for cx, cy, rx, ry, z_top in stones:
        # Soft turquoise & foam ring immediately hugging stone waterline
        for x in range(T):
            for y in range(T):
                d_ring = math.hypot((x + 0.5 - cx) / (rx + 1.4), (y + 0.5 - cy) / (ry + 1.4))
                if 0.85 < d_ring <= 1.05:
                    g[x, y, 7] = C["water_glint"] if (x + y) % 2 == 0 else C["water_shal"]
        for z in range(4, z_top):
            t = (z - 4) / max(1.0, float(z_top - 5))
            s = math.sqrt(max(0.0, 1.0 - t * t * 0.85))
            for x in range(T):
                for y in range(T):
                    dx = (x + 0.5 - cx) / max(0.5, rx * s)
                    dy = (y + 0.5 - cy) / max(0.5, ry * s)
                    if dx * dx + dy * dy <= 1.0:
                        if z <= 7:
                            g[x, y, z] = C["soil_wet"]
                        elif z >= z_top - 2:
                            g[x, y, z] = C["rock_hi"] if (x + y) % 3 != 0 else C["rock_mid"]
                        else:
                            g[x, y, z] = C["rock_mid"] if (x + y + z) % 2 == 0 else C["rock_dk"]
    return g


def build_lake_water_shore_straight() -> np.ndarray:
    """マーチングスクエア (NW,NE=陸 / SW,SE=水): y >= 12 が陸(北)、y < 12 が湖(南)。境界は (0,12)-(24,12) で厳密接続！"""
    return _build_sdf_shore(lambda x, y: y - 12.0, seed=7351)


def build_lake_water_shore_inner() -> np.ndarray:
    """マーチングスクエア (NW,NE,SW=陸 / SE=水): 南東角(24,0)から半径12の丸い入り江！境界 (12,0) & (24,12) 厳密接続！"""
    return _build_sdf_shore(lambda x, y: math.hypot(x - 24.0, y - 0.0) - 12.0, seed=7361)


def build_lake_water_shore_outer() -> np.ndarray:
    """マーチングスクエア (NW=陸 / NE,SE,SW=水): 北西角(0,24)から半径12の丸い草岬！境界 (0,12) & (12,24) 厳密接続！"""
    return _build_sdf_shore(lambda x, y: 12.0 - math.hypot(x - 0.0, y - 24.0), seed=7371)


def build_lake_water_shore_saddle() -> np.ndarray:
    """マーチングスクエア対角 (NW,SE=陸 / NE,SW=水): 2つの岬が向かい合う海峡タイル！"""
    return _build_sdf_shore(
        lambda x, y: max(12.0 - math.hypot(x - 0.0, y - 24.0), 12.0 - math.hypot(x - 24.0, y - 0.0)),
        seed=7381,
    )


def build_lake_cliff_skirt() -> np.ndarray:
    """段丘 (+0.5m) とマップ外周を飾る暖色土＆岩の崖ブロック（草のオーバーハング縁付き）。"""
    g = np.zeros((T, T, S), dtype=np.uint8)
    for x in range(T):
        for y in range(T):
            for z in range(S):
                g[x, y, z] = _soil_col(x, y, z, seed=7395)
    return g


# ==============================================================================
# 2. 草原・野花・ルピナス・曲線砂土小道・段丘崖 (5種)
# ==============================================================================

def build_lake_grass_plain() -> np.ndarray:
    """太陽を浴びた瑞々しい湖畔の草原タイル。"""
    g = np.zeros((T, T, S), dtype=np.uint8)
    _fill_grass_block(g, seed=7401)
    return g


def build_lake_grass_flowers() -> np.ndarray:
    """白い小花と黄色い野花が点在する草原タイル。"""
    g = np.zeros((T, T, S + 2), dtype=np.uint8)
    _fill_grass_block(g[:, :, :S], seed=7411)
    clusters = [(6, 7, "flw_white"), (8, 6, "flw_yellow"), (17, 15, "flw_white"), (15, 17, "flw_yellow"), (12, 11, "flw_cream")]
    for fx, fy, fk in clusters:
        g[fx, fy, S] = C[fk]
        if fx + 1 < T and fy + 1 < T:
            g[fx + 1, fy, S - 1] = C["grass_deep"]
    return g


def build_lake_grass_lupine() -> np.ndarray:
    """参考画像で丘の上や森際に咲く紫のルピナス花穂＋小花タイル（歩行可能）。"""
    g = np.zeros((T, T, S + 9), dtype=np.uint8)
    _fill_grass_block(g[:, :, :S], seed=7421)
    # 3 tall purple lupine flower spikes (height 5..8 vox above grass)
    spikes = [(8, 9, 8), (11, 12, 7), (15, 8, 6)]
    for sx, sy, sh in spikes:
        for ox in (-1, 0, 1):
            for oy in (-1, 0, 1):
                if abs(ox) + abs(oy) <= 1:
                    g[sx + ox, sy + oy, S] = C["grass_deep"]
        for dz in range(1, sh):
            col = C["flw_purp_hi"] if dz >= sh - 3 else C["flw_purp_dk"]
            g[sx, sy, S + dz] = col
            if 2 <= dz <= sh - 3:
                g[sx + (1 if dz % 2 == 0 else -1), sy, S + dz] = C["flw_purp_hi"] if dz % 2 else C["flw_purp_dk"]
    # Little white & yellow blossoms beside lupines
    g[16, 16, S] = C["flw_white"]
    g[18, 14, S] = C["flw_yellow"]
    return g


def build_lake_path_straight() -> np.ndarray:
    """柔らかな草縁と小石が混じる砂土の小道（南北 N-S 方向）。"""
    g = np.zeros((T, T, S), dtype=np.uint8)
    _fill_grass_block(g, seed=7431)
    for y in range(T):
        # Gentle sinusoidal meander that returns to center at tile borders y=0 and y=23
        cx = 12.0 + 1.4 * math.sin(y * math.pi / float(T - 1))
        for x in range(T):
            d = abs(x + 0.5 - cx)
            h = _hash3(x, y, 4, 7439)
            w = 5.4 + ((h % 3) - 1) * 0.55
            if d <= w:
                if d > w - 1.3:
                    g[x, y, S - 1] = C["path_edge"]
                elif h % 7 == 0:
                    g[x, y, S - 1] = C["path_hi"]
                elif h % 5 == 0:
                    g[x, y, S - 1] = C["path_dk"]
                else:
                    g[x, y, S - 1] = C["path_mid"]
                g[x, y, S - 2] = C["path_dk"]
    return g


def build_lake_path_curve() -> np.ndarray:
    """滑らかに湾曲する 90° カーブ小道（北 y=24 と東 x=24 を結ぶ円弧トレイル, {"N","E"}）。"""
    g = np.zeros((T, T, S), dtype=np.uint8)
    _fill_grass_block(g, seed=7451)
    # Arc centered at NE corner (24, 24) with radius 12 -> meets (12, 24) [North] and (24, 12) [East] seamlessly!
    for x in range(T):
        for y in range(T):
            r = math.hypot(x + 0.5 - 24.0, y + 0.5 - 24.0)
            d = abs(r - 12.0)
            h = _hash3(x, y, 5, 7457)
            w = 5.4 + ((h % 3) - 1) * 0.55
            if d <= w:
                if d > w - 1.3:
                    g[x, y, S - 1] = C["path_edge"]
                elif h % 7 == 0:
                    g[x, y, S - 1] = C["path_hi"]
                elif h % 5 == 0:
                    g[x, y, S - 1] = C["path_dk"]
                else:
                    g[x, y, S - 1] = C["path_mid"]
                g[x, y, S - 2] = C["path_dk"]
    return g


# ==============================================================================
# 3. 遮蔽広葉樹（大・中）・花咲き低木・苔岩 (4種)
#    ※ ファイル名に "tree" または "boulder" を含め SceneWalkGrid 障害物と自動同期！
# ==============================================================================

def _build_deciduous_tree(width: int, height: int, trunk_h: int, crown_lobes: List[Tuple[float, float, float, float]], seed: int) -> np.ndarray:
    """参考画像のような黄緑〜深緑の豊かな塊感を持つ広葉樹（根張り付き幹＋ボリューム満点の多葉樹冠）。"""
    g = np.zeros((width, width, height), dtype=np.uint8)
    cx, cy = (width - 1) * 0.5, (width - 1) * 0.5
    # Flared roots + sturdy organic bark trunk
    for z in range(trunk_h + 7):
        t = z / max(1.0, float(trunk_h))
        r = 4.2 - 1.5 * min(1.0, t * 2.1) if z < 7 else 2.6
        for x in range(width):
            for y in range(width):
                dx, dy = x + 0.5 - cx, y + 0.5 - cy
                ang = math.atan2(dy, dx)
                root_flare = (1.6 * max(0.0, math.cos(ang * 4.0 + seed))) if z < 6 else 0.0
                if math.hypot(dx, dy) <= r + root_flare:
                    h = _hash3(x, y, z // 2, seed)
                    g[x, y, z] = C["bark_hi"] if (dx + dy > 0.6 and h % 2 == 0) else (C["bark_mid"] if h % 3 != 0 else C["bark_deep"])
    # Rich multi-lobe sunlit foliage canopy overhanging gently beyond 1 tile
    for lx, ly, lz, lrad in crown_lobes:
        ri = int(math.ceil(lrad)) + 1
        for x in range(max(0, int(lx) - ri), min(width, int(lx) + ri + 1)):
            for y in range(max(0, int(ly) - ri), min(width, int(ly) + ri + 1)):
                for z in range(max(trunk_h - 4, int(lz) - ri), min(height, int(lz) + ri + 1)):
                    dx = (x + 0.5 - lx) / lrad
                    dy = (y + 0.5 - ly) / lrad
                    dz = (z + 0.5 - lz) / (lrad * 0.80)
                    d = math.sqrt(dx * dx + dy * dy + dz * dz)
                    n = (_hash3(x // 2, y // 2, z // 2, seed + 77) % 10) * 0.022
                    if d <= 1.0 - n:
                        sun = dz * 0.65 + dx * 0.25 + dy * 0.20 + (z - trunk_h) / max(1.0, float(height - trunk_h)) * 0.45
                        h = _hash3(x, y, z, seed + 19)
                        if sun > 0.76:
                            col = C["leaf_sun"] if (h % 3 != 0) else C["leaf_hi"]
                        elif sun > 0.40:
                            col = C["leaf_hi"] if (h % 4 != 0) else C["leaf_mid"]
                        elif sun > 0.06:
                            col = C["leaf_mid"] if (h % 3 != 0) else C["leaf_dk"]
                        elif sun > -0.25:
                            col = C["leaf_dk"]
                        else:
                            col = C["leaf_deep"]
                        g[x, y, z] = col
    return g


def build_lake_tree_oak_lg() -> np.ndarray:
    """大型の湖畔広葉樹（34×34×50 vox = 幅1.42m・高さ2.08m, 豊かな樹冠が心地よい木陰を落とす！）。"""
    lobes = [
        (16.5, 16.5, 32.0, 12.6),
        (10.0, 13.0, 27.0, 9.2),
        (23.0, 14.0, 27.5, 9.2),
        (15.5, 23.0, 27.0, 9.2),
        (16.5, 10.0, 28.0, 8.8),
        (13.0, 14.0, 38.0, 8.4),
        (20.5, 19.0, 37.5, 8.2),
        (16.5, 16.5, 42.0, 7.6),
    ]
    return _build_deciduous_tree(34, 50, 16, lobes, seed=7501)


def build_lake_tree_oak_md() -> np.ndarray:
    """中型の湖畔広葉樹（28×28×42 vox = 幅1.17m・高さ1.75m, まだら配置のバリエーション用）。"""
    lobes = [
        (13.5, 13.5, 26.5, 10.2),
        (8.5,  16.5, 22.5, 7.4),
        (18.5, 11.5, 23.0, 7.4),
        (13.5, 9.0,  23.5, 7.0),
        (14.0, 13.5, 33.5, 7.2),
    ]
    return _build_deciduous_tree(28, 42, 14, lobes, seed=7531)


def build_lake_tree_bush_bloom() -> np.ndarray:
    """白＆ピンクの花が咲く丸い森の低木茂み（高さ 18 vox = 0.75m, 遮蔽アクセント）。"""
    H = 18
    g = np.zeros((T, T, H), dtype=np.uint8)
    blobs = [
        (11.5, 11.5, 7.5, 7.4),
        (7.5,  13.5, 6.0, 5.0),
        (15.5, 10.0, 6.2, 5.2),
        (12.0, 11.0, 11.5, 4.8),
    ]
    for lx, ly, lz, rad in blobs:
        for x in range(T):
            for y in range(T):
                for z in range(H):
                    dx = (x + 0.5 - lx) / rad
                    dy = (y + 0.5 - ly) / rad
                    dz = (z + 0.5 - lz) / (rad * 0.78)
                    d = math.sqrt(dx * dx + dy * dy + dz * dz)
                    if d <= 0.96:
                        h = _hash3(x, y, z, 7561)
                        # Scattered pink & white blossom tufts on sunlit outer shell
                        if d > 0.76 and z >= 6 and h % 13 == 0:
                            g[x, y, z] = C["flw_pink_hi"] if (h % 2 == 0) else C["flw_white"]
                        elif d > 0.76 and z >= 5 and h % 19 == 0:
                            g[x, y, z] = C["flw_pink_dk"]
                        elif z >= 11:
                            g[x, y, z] = C["leaf_sun"] if (h % 3 == 0) else C["leaf_hi"]
                        elif z >= 6:
                            g[x, y, z] = C["leaf_hi"] if (h % 3 == 0) else C["leaf_mid"]
                        else:
                            g[x, y, z] = C["leaf_dk"] if (h % 2 == 0) else C["leaf_deep"]
    return g


def build_lake_boulder_moss() -> np.ndarray:
    """道端・湖畔に点在する丸みのある苔岩クラスタ（高さ 14 vox = 0.58m）。"""
    H = 14
    g = np.zeros((T, T, H), dtype=np.uint8)
    rocks = [
        (10.5, 11.5, 6.4, 5.6, 12),
        (16.8, 14.5, 4.0, 3.6, 8),
    ]
    for cx, cy, rx, ry, zh in rocks:
        for z in range(zh):
            t = z / max(1.0, float(zh - 1))
            s = math.sqrt(max(0.0, 1.0 - t * t * 0.82))
            for x in range(T):
                for y in range(T):
                    dx = (x + 0.5 - cx) / max(0.5, rx * s)
                    dy = (y + 0.5 - cy) / max(0.5, ry * s)
                    if dx * dx + dy * dy <= 1.0:
                        h = _hash3(x, y, z, 7591)
                        if z <= 2 and h % 3 == 0:
                            g[x, y, z] = C["grass_deep"]  # mossy base
                        elif z >= zh - 2:
                            g[x, y, z] = C["rock_hi"] if (h % 3 != 0) else C["rock_mid"]
                        else:
                            g[x, y, z] = C["rock_mid"] if (h % 2 == 0) else C["rock_dk"]
    return g


LAKESIDE_ASSET_SPECS: List[Tuple[str, Callable[[], np.ndarray], bool]] = [
    # (name, builder_fn, is_floor_tile)
    ("lake_water_deep",            build_lake_water_deep,            True),
    ("lake_water_lily",            build_lake_water_lily,            True),
    ("lake_water_reeds",           build_lake_water_reeds,           True),
    ("lake_water_rocks",           build_lake_water_rocks,           True),
    ("lake_water_shore_straight",  build_lake_water_shore_straight,  True),
    ("lake_water_shore_inner",     build_lake_water_shore_inner,     True),
    ("lake_water_shore_outer",     build_lake_water_shore_outer,     True),
    ("lake_water_shore_saddle",    build_lake_water_shore_saddle,    True),
    ("lake_cliff_skirt",           build_lake_cliff_skirt,           True),
    ("lake_grass_plain",           build_lake_grass_plain,           True),
    ("lake_grass_flowers",         build_lake_grass_flowers,         True),
    ("lake_grass_lupine",          build_lake_grass_lupine,          True),
    ("lake_path_straight",         build_lake_path_straight,         True),
    ("lake_path_curve",            build_lake_path_curve,            True),
    ("lake_tree_oak_lg",           build_lake_tree_oak_lg,           False),
    ("lake_tree_oak_md",           build_lake_tree_oak_md,           False),
    ("lake_tree_bush_bloom",       build_lake_tree_bush_bloom,       False),
    ("lake_boulder_moss",          build_lake_boulder_moss,          False),
]
