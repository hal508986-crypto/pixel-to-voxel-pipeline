"""DRPG / ハクスラ向け「壁なし・箱庭地下洞窟」専用 24 vox/tile アセットパック（新規18種）。

方針:
- 通路の左右に視界を塞ぐ壁を並べず、暗黒の奈落・地底湖に浮かぶ立体的な岩盤通路＆石畳ネットワークを作る。
- 行き止まり・部屋の奥・分岐の突き当たりを「背の高い層状鍾乳石柱 / 崩落大岩 / 巨大発光クリスタル塊 / 石筍クラスター」
  （高さ 2.1m〜2.6m）でドッシリ塞ぐことで、クォータービューで視認性抜群の洞窟迷宮を成立させる。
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

# 洞窟専用パレット (1..48): 藍灰玄武岩・古代石畳・苔・地底湖・発光水晶・溶岩・篝火
CAVE_PALETTE: Dict[str, Tuple[int, Tuple[int, int, int]]] = {
    # Basalt / cavern rock (cool dark slate-blue, readable in dim lighting)
    "rock_abyss":   (1,  (24,  28,  40)),
    "rock_deep":    (2,  (36,  42,  58)),
    "rock_dk":      (3,  (52,  60,  78)),
    "rock_mid":     (4,  (72,  82, 102)),
    "rock_hi":      (5,  (98, 110, 132)),
    "rock_warm":    (6,  (88,  84,  96)),
    # Flagstone dungeon path (warmer carved stone so navigable corridors pop!)
    "flag_grout":   (7,  (44,  46,  58)),
    "flag_dk":      (8,  (76,  78,  92)),
    "flag_mid":     (9,  (102, 104, 118)),
    "flag_hi":      (10, (132, 132, 144)),
    "flag_warm":    (11, (118, 112, 108)),
    # Damp cavern moss & fungi
    "moss_dk":      (12, (36,  72,  64)),
    "moss_mid":     (13, (54, 104,  86)),
    "moss_hi":      (14, (84, 146, 112)),
    "shroom_dk":    (15, (28, 148, 124)),
    "shroom_mid":   (16, (56, 214, 174)),
    "shroom_hi":    (17, (162, 255, 224)),
    "shroom_stem":  (18, (186, 198, 192)),
    # Underground water
    "water_deep":   (19, (18,  48,  78)),
    "water_mid":    (20, (28,  82, 122)),
    "water_hi":     (21, (54, 132, 176)),
    "water_foam":   (22, (136, 214, 240)),
    # Glowing cyan crystals
    "crys_deep":    (23, (22,  96, 142)),
    "crys_mid":     (24, (44, 198, 242)),
    "crys_hi":      (25, (158, 246, 255)),
    "crys_core":    (26, (232, 255, 255)),
    # Glowing amethyst crystals
    "ame_deep":     (27, (84,  38, 132)),
    "ame_mid":      (28, (156,  78, 226)),
    "ame_hi":       (29, (224, 172, 255)),
    # Lava / geothermal fissure
    "lava_crust":   (30, (42,  26,  32)),
    "lava_deep":    (31, (184,  38,  20)),
    "lava_mid":     (32, (244, 112,  28)),
    "lava_hi":      (33, (255, 214,  88)),
    # Iron / wood / flame (braziers, torches, crates, ruins)
    "iron_dk":      (34, (42,  44,  52)),
    "iron_mid":     (35, (76,  80,  92)),
    "iron_hi":      (36, (118, 124, 138)),
    "wood_dk":      (37, (74,  48,  32)),
    "wood_mid":     (38, (112,  74,  46)),
    "wood_hi":      (39, (148, 102,  66)),
    "fire_deep":    (40, (218,  66,  22)),
    "fire_mid":     (41, (255, 148,  36)),
    "fire_hi":      (42, (255, 232, 128)),
    "fire_core":    (43, (255, 252, 214)),
    # Ancient ruin trim & gold accents
    "ruin_dk":      (44, (68,  72,  86)),
    "ruin_mid":     (45, (108, 112, 126)),
    "ruin_hi":      (46, (148, 150, 160)),
    "gold_dk":      (47, (176, 132,  44)),
    "gold_hi":      (48, (242, 206,  92)),
}

C = {k: v[0] for k, v in CAVE_PALETTE.items()}


def make_cave_palette() -> List[Tuple[int, int, int]]:
    pal = [(0, 0, 0)] * 255
    for _, (slot, rgb) in CAVE_PALETTE.items():
        pal[slot - 1] = rgb
    return pal


def _fill_basalt_strata(g: np.ndarray, z_top: int, seed: int = 5101) -> None:
    """暗い藍灰の玄武岩層（0..z_top-1）を充填する。"""
    W, D = g.shape[0], g.shape[1]
    for x in range(W):
        for y in range(D):
            for z in range(z_top):
                band = z // 3
                h = _hash3(x // 2, y // 2, band, seed)
                fissure = ((x + band * 5) % 8 == 0 and y in (0, D - 1)) or ((y + band * 7) % 8 == 0 and x in (0, W - 1))
                if fissure and z < z_top - 1:
                    g[x, y, z] = C["rock_abyss"]
                elif z % 3 == 0 and h % 3 == 0:
                    g[x, y, z] = C["rock_deep"]
                elif band % 3 == 0:
                    g[x, y, z] = C["rock_dk"] if (h % 2 == 0) else C["rock_mid"]
                elif band % 3 == 1:
                    g[x, y, z] = C["rock_warm"] if (h % 4 == 0) else C["rock_dk"]
                else:
                    g[x, y, z] = C["rock_mid"] if (h % 3 != 0) else C["rock_hi"]


def _add_crystal_prism(
    g: np.ndarray,
    cx: float,
    cy: float,
    z0: int,
    height: int,
    radius: float,
    lean_x: float,
    lean_y: float,
    amethyst: bool = False,
) -> None:
    """斜めに伸びる多面体風クリスタル柱をボクセルグリッドへ描く。"""
    W, D, H = g.shape
    c_deep = C["ame_deep"] if amethyst else C["crys_deep"]
    c_mid = C["ame_mid"] if amethyst else C["crys_mid"]
    c_hi = C["ame_hi"] if amethyst else C["crys_hi"]
    c_core = C["ame_hi"] if amethyst else C["crys_core"]
    for dz in range(height):
        z = z0 + dz
        if not (0 <= z < H):
            continue
        t = dz / max(1.0, height - 1.0)
        # Base full width -> gentle taper near tip (non-spiky crystal prism)
        r = radius * (1.0 - 0.15 * t) if t < 0.72 else radius * max(0.28, 1.0 - (t - 0.72) / 0.28 * 0.72)
        px = cx + lean_x * dz
        py = cy + lean_y * dz
        ri = int(math.ceil(r)) + 1
        for x in range(max(0, int(px) - ri), min(W, int(px) + ri + 1)):
            for y in range(max(0, int(py) - ri), min(D, int(py) + ri + 1)):
                # Octagonal prism distance
                dx = abs(x + 0.5 - px)
                dy = abs(y + 0.5 - py)
                oct_d = max(dx, dy, (dx + dy) * 0.72)
                if oct_d <= r:
                    if t > 0.78:
                        g[x, y, z] = c_core
                    elif t > 0.48 or dx + dy < r * 0.65:
                        g[x, y, z] = c_hi
                    elif t > 0.18:
                        g[x, y, z] = c_mid
                    else:
                        g[x, y, z] = c_deep


# ==============================================================================
# 1. 洞窟の床・通路・崖・段差・水・橋・溶岩 (8種)
# ==============================================================================

def build_cave_floor_rock() -> np.ndarray:
    """基本の洞窟岩盤床（12 vox = 0.5m, 上面は自然な起伏と細かい石目）。"""
    g = np.zeros((T, T, S), dtype=np.uint8)
    _fill_basalt_strata(g, S - 1, seed=5102)
    for x in range(T):
        for y in range(T):
            h = _hash3(x, y, 7, 5109)
            h2 = _hash3(x // 2, y // 2, 3, 5113)
            if h % 11 == 0:
                g[x, y, S - 1] = C["rock_deep"]
            elif h2 % 4 == 0:
                g[x, y, S - 1] = C["rock_hi"] if (h % 3 == 0) else C["rock_mid"]
            elif h % 5 == 0:
                g[x, y, S - 1] = C["rock_warm"]
            else:
                g[x, y, S - 1] = C["rock_dk"] if (h % 2 == 0) else C["rock_mid"]
    return g


def build_cave_floor_flagged() -> np.ndarray:
    """DRPG 通路＆広場用の古代切石タイル（踏破できる道が一目でわかる暖灰石畳！）。"""
    g = np.zeros((T, T, S), dtype=np.uint8)
    _fill_basalt_strata(g, S - 2, seed=5120)
    # 2 vox thick carved flagstones on top
    for x in range(T):
        for y in range(T):
            row = y // 6
            sx = (x + (row % 2) * 4) % 8
            sy = y % 6
            is_grout = (sx == 0 or sy == 0)
            tile_h = _hash3((x + (row % 2) * 4) // 8, row, 1, 5129)
            if is_grout:
                g[x, y, S - 2] = C["rock_deep"]
                g[x, y, S - 1] = C["flag_grout"]
            else:
                # Crisp bevel highlight along top-left edge of each flagstone
                bevel = (sx == 1 or sy == 1)
                if bevel and tile_h % 3 != 0:
                    col = C["flag_hi"]
                elif tile_h % 4 == 0:
                    col = C["flag_warm"]
                elif tile_h % 3 == 0:
                    col = C["flag_dk"]
                else:
                    col = C["flag_mid"]
                if _hash3(x, y, 2, 5137) % 19 == 0:
                    col = C["flag_grout"]  # subtle worn crack
                g[x, y, S - 2] = C["flag_dk"]
                g[x, y, S - 1] = col
    return g


def build_cave_floor_moss() -> np.ndarray:
    """湿った苔＆小石が混じる地下川沿いの洞窟床。"""
    g = build_cave_floor_rock()
    for x in range(T):
        for y in range(T):
            n = math.sin(x * 0.34 + 0.5) * math.cos(y * 0.31 - 0.3) + (_hash3(x, y, 1, 5143) % 10) * 0.06
            if n > 0.32:
                h = _hash3(x, y, 5, 5147)
                g[x, y, S - 1] = C["moss_hi"] if (h % 4 == 0) else (C["moss_mid"] if (h % 2 == 0) else C["moss_dk"])
    return g


def build_cave_cliff_skirt() -> np.ndarray:
    """通路の縁を奈落・地底湖へ落とす暗い玄武岩崖スカート（12 vox = 0.5m）。"""
    g = np.zeros((T, T, S), dtype=np.uint8)
    _fill_basalt_strata(g, S, seed=5155)
    # Darken lower half slightly for deep chasm depth cue
    for x in range(T):
        for y in range(T):
            for z in range(4):
                if g[x, y, z] in (C["rock_mid"], C["rock_hi"]):
                    g[x, y, z] = C["rock_dk"]
                elif _hash3(x, y, z, 5161) % 3 == 0:
                    g[x, y, z] = C["rock_abyss"]
    return g


def build_cave_stairs_stone() -> np.ndarray:
    """洞窟の4段削り出し石段（0.0 -> 0.5m 昇降用, +Y -> -Y 方向へ昇る）。"""
    g = np.zeros((T, T, S), dtype=np.uint8)
    for step in range(4):
        y0 = step * 6
        y1 = y0 + 6
        z_top = (4 - step) * 3
        for x in range(T):
            for y in range(y0, y1):
                for z in range(z_top):
                    if z == z_top - 1:
                        # Stone tread with warm-grey bevel
                        edge = (y == y1 - 1)
                        h = _hash3(x // 2, step, 1, 5171)
                        if x in (0, 1, T - 2, T - 1):
                            g[x, y, z] = C["rock_dk"]
                        elif edge:
                            g[x, y, z] = C["flag_hi"]
                        else:
                            g[x, y, z] = C["flag_mid"] if (h % 2 == 0) else C["flag_warm"]
                    else:
                        g[x, y, z] = C["rock_deep"] if (z % 3 == 0) else C["rock_dk"]
    return g


def build_cave_water_pool() -> np.ndarray:
    """暗い地底湖・地下渓流タイル（水面 z=7, ほのかな青い波紋と底石）。"""
    g = np.zeros((T, T, S), dtype=np.uint8)
    # Dark submerged rock bed (z=0..4)
    for x in range(T):
        for y in range(T):
            for z in range(5):
                g[x, y, z] = C["rock_abyss"] if z < 3 else C["rock_deep"]
    # Water volume (z=5..8)
    for x in range(T):
        for y in range(T):
            for z in range(5, 8):
                g[x, y, z] = C["water_deep"] if z < 7 else C["water_mid"]
            # Subtle subterranean current ripples on top
            wave = math.sin(x * 0.45 + y * 0.25) + math.cos(y * 0.52 - x * 0.18)
            h = _hash3(x, y, 8, 5189)
            if wave > 1.38 and h % 2 == 0:
                g[x, y, 7] = C["water_foam"]
            elif wave > 0.72:
                g[x, y, 7] = C["water_hi"]
            elif wave < -0.75:
                g[x, y, 7] = C["water_deep"]
    return g


def build_cave_bridge_stone() -> np.ndarray:
    """地下川・奈落を渡る古代石橋（歩行面 z=11, 視界を遮らない低い縁石付き）。"""
    g = np.zeros((T, T, S + 6), dtype=np.uint8)
    # Arch underside along X (bridge runs along X: x=0..23, width along Y: y=2..21)
    for x in range(T):
        u = (x - 11.5) / 11.5
        arch_bot = int(round(4.0 + 4.0 * (1.0 - u * u)))
        for y in range(2, T - 2):
            for z in range(arch_bot, S):
                if z == S - 1:
                    is_curb = (y in (2, 3, T - 4, T - 3))
                    grout = (x % 6 == 0 or y % 5 == 0)
                    if is_curb:
                        g[x, y, z] = C["ruin_hi"] if (x % 4 != 0) else C["ruin_dk"]
                    elif grout:
                        g[x, y, z] = C["flag_grout"]
                    else:
                        g[x, y, z] = C["flag_mid"] if ((x // 6 + y // 5) % 2 == 0) else C["flag_hi"]
                else:
                    g[x, y, z] = C["ruin_dk"] if (z % 2 == 0) else C["rock_mid"]
            # Low stone curb + short corner bollards (does not block quarter-view camera!)
            if y in (2, 3, T - 4, T - 3):
                g[x, y, S] = C["ruin_mid"] if (x % 4 != 0) else C["ruin_dk"]
                g[x, y, S + 1] = C["ruin_hi"] if (x % 4 != 0) else C["ruin_mid"]
                if x in (1, 2, T - 3, T - 2):
                    g[x, y, S + 2] = C["ruin_mid"]
                    g[x, y, S + 3] = C["ruin_hi"]
    return g


def build_cave_lava_chasm() -> np.ndarray:
    """東エリアの地熱・溶岩の裂け目（暗い玄武岩の縁から灼熱の溶岩が覗く）。"""
    g = np.zeros((T, T, S), dtype=np.uint8)
    for x in range(T):
        for y in range(T):
            for z in range(6):
                g[x, y, z] = C["lava_crust"]
            # Glowing molten magma surface at z=6..7
            v = math.sin(x * 0.38 + 0.4) * math.cos(y * 0.34) + math.sin((x + y) * 0.28) * 0.55
            h = _hash3(x, y, 7, 5201)
            if v > 0.72:
                g[x, y, 6] = C["lava_hi"]
                g[x, y, 7] = C["lava_hi"] if (h % 3 != 0) else C["fire_core"]
            elif v > 0.05:
                g[x, y, 6] = C["lava_mid"]
                g[x, y, 7] = C["lava_mid"]
            elif v > -0.62:
                g[x, y, 6] = C["lava_deep"]
                g[x, y, 7] = C["lava_deep"]
            else:
                g[x, y, 6] = C["lava_crust"]
                g[x, y, 7] = C["lava_crust"]
                if h % 3 == 0:
                    g[x, y, 8] = C["rock_abyss"]
    return g


# ==============================================================================
# 2. 行き止まりを塞ぐ背の高いブロック＆洞窟ランドマーク (5種)
# ==============================================================================

def build_cave_blocker_pillar() -> np.ndarray:
    """行き止まりを塞ぐ重厚な層状鍾乳石柱（高さ 60 vox = 2.5m, 尖らずドッシリ）。"""
    H = 60
    g = np.zeros((T, T, H), dtype=np.uint8)
    cx, cy = 11.5, 11.5
    for z in range(H):
        t = z / float(H - 1)
        # Wide terraced base -> stout fluted column -> flat-stepped upper capital
        if t < 0.20:
            r_base = 10.6 - t * 8.0
        elif t < 0.80:
            r_base = 8.4 - 1.1 * math.sin((t - 0.20) * math.pi / 0.60)
        else:
            r_base = 7.6 + (t - 0.80) * 6.0  # slight stalactite-like crown flare
        step_r = math.floor(r_base * 2.0) / 2.0
        for x in range(T):
            for y in range(T):
                dx = x + 0.5 - cx
                dy = y + 0.5 - cy
                ang = math.atan2(dy, dx)
                flute = 0.75 * math.cos(ang * 5.0 + (z // 6) * 0.4)
                dist = math.hypot(dx, dy)
                if dist <= step_r + flute:
                    band = z // 5
                    h = _hash3(x // 2, y // 2, band, 5301)
                    if z >= H - 2:
                        g[x, y, z] = C["rock_hi"] if (h % 2 == 0) else C["rock_mid"]
                    elif z % 5 == 0 and h % 3 == 0:
                        g[x, y, z] = C["rock_deep"]
                    elif band % 3 == 0:
                        g[x, y, z] = C["rock_dk"] if (h % 2 == 0) else C["rock_mid"]
                    elif band % 3 == 1:
                        g[x, y, z] = C["rock_warm"] if (h % 4 == 0) else C["rock_dk"]
                    else:
                        g[x, y, z] = C["rock_mid"] if (h % 3 != 0) else C["rock_hi"]
    # Subtle glowing crystal veins embedded on two sides of the pillar
    _add_crystal_prism(g, 5.5, 6.0, 14, 15, 2.2, -0.10, -0.08, amethyst=False)
    _add_crystal_prism(g, 18.0, 17.5, 24, 14, 2.0, 0.08, 0.10, amethyst=False)
    return g


def build_cave_blocker_rubble() -> np.ndarray:
    """崩落した巨岩が通路の行き止まりを塞ぐロックウォール（高さ 50 vox = 2.08m）。"""
    H = 50
    g = np.zeros((T, T, H), dtype=np.uint8)
    # Stacked flat-topped boulders forming an impassable cave-in mound
    boulders = [
        (11.5, 11.5, 0,  26, 10.6, 10.2),
        (7.5,  8.5,  16, 42, 7.2,  6.8),
        (15.8, 13.5, 14, 46, 7.6,  7.0),
        (11.0, 14.5, 26, 50, 6.4,  5.8),
        (17.5, 6.5,  0,  22, 5.6,  5.6),
    ]
    for bi, (bx, by, z0, z1, rx, ry) in enumerate(boulders):
        for z in range(z0, z1):
            tz = (z - z0) / max(1.0, float(z1 - z0 - 1))
            # Broad shoulder / terraced profile (no sharp cones)
            s = 1.0 if tz < 0.60 else max(0.52, 1.0 - (tz - 0.60) / 0.40 * 0.48)
            for x in range(T):
                for y in range(T):
                    dx = (x + 0.5 - bx) / (rx * s)
                    dy = (y + 0.5 - by) / (ry * s)
                    d = max(abs(dx), abs(dy), math.hypot(dx, dy) * 0.92)
                    if d <= 1.0:
                        h = _hash3(x // 2, y // 2, z // 3, 5320 + bi * 17)
                        if z >= z1 - 2:
                            g[x, y, z] = C["rock_hi"] if (h % 3 != 0) else C["rock_mid"]
                        elif bi % 2 == 0:
                            g[x, y, z] = C["rock_dk"] if (h % 2 == 0) else C["rock_mid"]
                        else:
                            g[x, y, z] = C["rock_warm"] if (h % 3 == 0) else C["rock_deep"]
    return g


def build_cave_blocker_crystal_wall() -> np.ndarray:
    """巨大発光クリスタル群が岩盤から突き出して行き止まりを塞ぐ水晶壁（高さ 58 vox = 2.42m）。"""
    H = 58
    g = np.zeros((T, T, H), dtype=np.uint8)
    # Heavy basalt base mound (z=0..20)
    for z in range(22):
        r = 10.6 - z * 0.14
        for x in range(T):
            for y in range(T):
                if math.hypot(x + 0.5 - 11.5, y + 0.5 - 11.5) <= r:
                    h = _hash3(x // 2, y // 2, z // 3, 5341)
                    g[x, y, z] = C["rock_deep"] if (z < 6) else (C["rock_dk"] if h % 2 == 0 else C["rock_mid"])
    # Towering cyan & amethyst crystal cluster blocking the dead-end!
    _add_crystal_prism(g, 11.5, 11.5, 10, 46, 4.4, 0.02, -0.04, amethyst=False)
    _add_crystal_prism(g, 7.0,  14.0, 8,  36, 3.4, -0.14, 0.08, amethyst=False)
    _add_crystal_prism(g, 16.5, 9.5,  8,  38, 3.5, 0.14, -0.08, amethyst=True)
    _add_crystal_prism(g, 15.0, 16.5, 6,  28, 3.0, 0.10, 0.14, amethyst=False)
    _add_crystal_prism(g, 7.5,  7.0,  6,  26, 2.8, -0.12, -0.10, amethyst=True)
    return g


def build_cave_blocker_stalagmite() -> np.ndarray:
    """3連の段状石筍クラスター（高さ 54 vox = 2.25m, 分岐の角・外周の背の高い仕切り）。"""
    H = 54
    g = np.zeros((T, T, H), dtype=np.uint8)
    spires = [
        (11.0, 10.5, 52, 6.2),
        (17.0, 15.0, 38, 4.8),
        (6.5,  15.5, 32, 4.6),
    ]
    for si, (cx, cy, sh, r0) in enumerate(spires):
        for z in range(sh):
            t = z / float(sh - 1)
            # Stepped limestone terraces, flat top (radius >= 2.2 at top so not needle-spiky!)
            tier_t = math.floor(t * 7.0) / 7.0
            r = max(2.2, r0 * (1.0 - tier_t * 0.58))
            for x in range(T):
                for y in range(T):
                    if math.hypot(x + 0.5 - cx, y + 0.5 - cy) <= r:
                        h = _hash3(x // 2, y // 2, z // 4, 5361 + si * 19)
                        if z >= sh - 2:
                            g[x, y, z] = C["rock_hi"]
                        elif z % 6 == 0:
                            g[x, y, z] = C["rock_deep"]
                        else:
                            g[x, y, z] = C["rock_mid"] if (h % 2 == 0) else C["rock_dk"]
    return g


def build_cave_ruin_arch() -> np.ndarray:
    """古代ダンジョンの双柱アーチ門（高さ 56 vox = 2.33m, 中央が空いて奥が抜ける！）。"""
    H = 56
    g = np.zeros((T, T, H), dtype=np.uint8)
    # Two stout side pillars (x=1..6 and x=17..22, y=8..15) + lintel beam at z=44..54
    for px0 in (1, 17):
        for x in range(px0, px0 + 6):
            for y in range(8, 16):
                for z in range(46):
                    cap = (z < 6 or z >= 40)
                    if not cap and (x in (px0, px0 + 5) and y in (8, 15)):
                        continue
                    h = _hash3(x, y, z // 4, 5381)
                    if cap:
                        g[x, y, z] = C["ruin_hi"] if (z in (5, 45)) else C["ruin_mid"]
                    else:
                        g[x, y, z] = C["ruin_dk"] if (z % 6 == 0) else (C["ruin_mid"] if h % 2 == 0 else C["ruin_hi"])
    # Carved lintel beam across top (with weathered break on one side)
    for x in range(1, T - 1):
        for y in range(7, 17):
            for z in range(44, 54):
                if z >= 51 and (x < 3 or x > T - 4):
                    continue
                if z == 53 and 14 <= x <= 17:
                    continue  # weathered notch
                h = _hash3(x // 2, y // 2, z, 5389)
                if z == 48 and y in (7, 16) and x % 3 == 0:
                    g[x, y, z] = C["gold_dk"]
                else:
                    g[x, y, z] = C["ruin_hi"] if (z >= 52) else (C["ruin_mid"] if h % 2 == 0 else C["ruin_dk"])
    return g


# ==============================================================================
# 3. 探索プロップ・照明・環境小物 (5種)
# ==============================================================================

def build_cave_brazier() -> np.ndarray:
    """分岐点・中央広場を照らす鉄の篝火台（高さ 34 vox = 1.42m）。"""
    H = 34
    g = np.zeros((T, T, H), dtype=np.uint8)
    cx, cy = 11.5, 11.5
    # Stone pedestal (z=0..12)
    for z in range(12):
        r = 7.0 if z < 4 else 5.2
        for x in range(T):
            for y in range(T):
                if max(abs(x + 0.5 - cx), abs(y + 0.5 - cy)) <= r:
                    g[x, y, z] = C["ruin_hi"] if z in (3, 11) else (C["ruin_mid"] if (x + y + z) % 3 else C["ruin_dk"])
    # Iron fire bowl (z=12..21)
    for z in range(12, 21):
        r = 5.0 + (z - 12) * 0.45
        for x in range(T):
            for y in range(T):
                d = math.hypot(x + 0.5 - cx, y + 0.5 - cy)
                if d <= r and (z < 16 or d >= r - 2.0):
                    g[x, y, z] = C["iron_hi"] if (z == 20) else (C["iron_mid"] if (z % 2 == 0) else C["iron_dk"])
    # Glowing voxel coals & roaring flame (z=16..33)
    for z in range(16, H):
        t = (z - 16) / float(H - 17)
        r = max(1.3, 5.2 * (1.0 - t * 0.80))
        for x in range(T):
            for y in range(T):
                dx = x + 0.5 - cx - math.sin(z * 0.5) * 0.7
                dy = y + 0.5 - cy - math.cos(z * 0.4) * 0.7
                d = math.hypot(dx, dy)
                if d <= r:
                    if t < 0.22:
                        g[x, y, z] = C["fire_core"] if d < r * 0.5 else C["fire_hi"]
                    elif t < 0.55:
                        g[x, y, z] = C["fire_hi"] if d < r * 0.5 else C["fire_mid"]
                    else:
                        g[x, y, z] = C["fire_mid"] if d < r * 0.4 else C["fire_deep"]
    return g


def build_cave_torch_stand() -> np.ndarray:
    """通路沿いの鉄製松明スタンド（高さ 36 vox = 1.50m, 視界を邪魔しない細身）。"""
    H = 36
    g = np.zeros((T, T, H), dtype=np.uint8)
    cx, cy = 11.5, 11.5
    # Base plinth
    for z in range(4):
        r = 4.2 - z * 0.6
        for x in range(T):
            for y in range(T):
                if max(abs(x + 0.5 - cx), abs(y + 0.5 - cy)) <= r:
                    g[x, y, z] = C["iron_mid"] if z == 3 else C["iron_dk"]
    # Slender shaft
    for z in range(4, 24):
        for x in range(10, 14):
            for y in range(10, 14):
                if x in (10, 13) and y in (10, 13):
                    continue
                g[x, y, z] = C["iron_hi"] if (z in (12, 22)) else C["iron_dk"]
    # Iron torch cage + flame
    for z in range(23, 28):
        for x in range(9, 15):
            for y in range(9, 15):
                if z == 23 or x in (9, 14) or y in (9, 14):
                    if not (x in (9, 14) and y in (9, 14)):
                        g[x, y, z] = C["iron_mid"] if z % 2 == 0 else C["iron_hi"]
    for z in range(25, H):
        t = (z - 25) / float(H - 26)
        r = max(1.0, 2.8 * (1.0 - t * 0.75))
        for x in range(T):
            for y in range(T):
                if math.hypot(x + 0.5 - cx, y + 0.5 - cy) <= r:
                    g[x, y, z] = C["fire_core"] if t < 0.28 else (C["fire_hi"] if t < 0.62 else C["fire_mid"])
    return g


def build_cave_crystal_small() -> np.ndarray:
    """通路脇の小型発光クリスタル群（シアン＆アメジスト混在, 高さ 28 vox = 1.17m）。"""
    H = 28
    g = np.zeros((T, T, H), dtype=np.uint8)
    for z in range(5):
        r = 5.5 - z * 0.5
        for x in range(T):
            for y in range(T):
                if math.hypot(x + 0.5 - 11.5, y + 0.5 - 11.5) <= r:
                    g[x, y, z] = C["rock_dk"] if (x + y) % 2 == 0 else C["rock_deep"]
    _add_crystal_prism(g, 11.5, 11.5, 3, 23, 2.7, 0.05, -0.04, amethyst=False)
    _add_crystal_prism(g, 8.2,  13.5, 2, 16, 2.1, -0.14, 0.10, amethyst=True)
    _add_crystal_prism(g, 14.5, 10.0, 2, 14, 2.0, 0.14, -0.08, amethyst=False)
    return g


def build_cave_mushrooms() -> np.ndarray:
    """地下川沿いの発光キノコ群生（エメラルドシアンに光る 3 本のキノコ）。"""
    H = 24
    g = np.zeros((T, T, H), dtype=np.uint8)
    shrooms = [
        (11.0, 11.0, 15, 5.2, 1.8),
        (16.5, 14.5, 10, 3.8, 1.4),
        (7.0,  14.5, 8,  3.4, 1.3),
    ]
    for cx, cy, stem_h, cap_r, stem_r in shrooms:
        for z in range(stem_h):
            for x in range(T):
                for y in range(T):
                    if math.hypot(x + 0.5 - cx, y + 0.5 - cy) <= stem_r:
                        g[x, y, z] = C["shroom_stem"] if z > 1 else C["moss_dk"]
        cap_h = int(round(cap_r * 1.15))
        for dz in range(cap_h):
            z = stem_h - 1 + dz
            if z >= H:
                break
            t = dz / max(1.0, float(cap_h - 1))
            r = cap_r * math.sqrt(max(0.0, 1.0 - t * t * 0.85))
            for x in range(T):
                for y in range(T):
                    d = math.hypot(x + 0.5 - cx, y + 0.5 - cy)
                    if d <= r:
                        if dz == 0:
                            g[x, y, z] = C["shroom_hi"]  # glowing gills underneath!
                        elif _hash3(x // 2, y // 2, dz, 5411) % 5 == 0 and t > 0.3:
                            g[x, y, z] = C["shroom_hi"]  # luminous spots
                        else:
                            g[x, y, z] = C["shroom_mid"] if t > 0.25 else C["shroom_dk"]
    return g


def build_cave_supply_stash() -> np.ndarray:
    """探索感を出すダンジョン補給物資（木箱＋小樽＋石片, ハクスラ破壊オブジェクト風）。"""
    H = 22
    g = np.zeros((T, T, H), dtype=np.uint8)
    # Wooden crate (x=3..14, y=4..15, z=0..12)
    for x in range(3, 15):
        for y in range(4, 16):
            for z in range(12):
                frame = (x in (3, 4, 13, 14) or y in (4, 5, 14, 15) or z in (0, 1, 10, 11))
                iron = ((x in (3, 14) and y in (4, 15)) or (z in (0, 11) and (x in (3, 14) or y in (4, 15))))
                if iron:
                    g[x, y, z] = C["iron_mid"]
                elif frame:
                    g[x, y, z] = C["wood_hi"] if z >= 10 else C["wood_mid"]
                else:
                    g[x, y, z] = C["wood_dk"] if ((x + y) % 3 == 0) else C["wood_mid"]
    # Small barrel beside crate (cx=17.5, cy=14.5, z=0..14)
    for z in range(14):
        bulge = 1.0 + 0.14 * math.sin((z / 13.0) * math.pi)
        r = 3.8 * bulge
        for x in range(12, 23):
            for y in range(9, 20):
                if math.hypot(x + 0.5 - 17.5, y + 0.5 - 14.5) <= r:
                    if z in (3, 10):
                        g[x, y, z] = C["iron_hi"]
                    else:
                        g[x, y, z] = C["wood_mid"] if ((x + y) % 2 == 0) else C["wood_dk"]
    return g


CAVE_ASSET_SPECS: List[Tuple[str, Callable[[], np.ndarray], bool]] = [
    # (name, builder_fn, is_floor_tile)
    ("cave_floor_rock",            build_cave_floor_rock,            True),
    ("cave_floor_flagged",         build_cave_floor_flagged,         True),
    ("cave_floor_moss",            build_cave_floor_moss,            True),
    ("cave_cliff_skirt",           build_cave_cliff_skirt,           True),
    ("cave_stairs_stone",          build_cave_stairs_stone,          True),
    ("cave_water_pool",            build_cave_water_pool,            True),
    ("cave_bridge_stone",          build_cave_bridge_stone,          True),
    ("cave_lava_chasm",            build_cave_lava_chasm,            True),
    ("cave_blocker_pillar",        build_cave_blocker_pillar,        False),
    ("cave_blocker_rubble",        build_cave_blocker_rubble,        False),
    ("cave_blocker_crystal_wall",  build_cave_blocker_crystal_wall,  False),
    ("cave_blocker_stalagmite",    build_cave_blocker_stalagmite,    False),
    ("cave_ruin_arch",             build_cave_ruin_arch,             False),
    ("cave_brazier",               build_cave_brazier,               False),
    ("cave_torch_stand",           build_cave_torch_stand,           False),
    ("cave_crystal_small",         build_cave_crystal_small,         False),
    ("cave_mushrooms",             build_cave_mushrooms,             False),
    ("cave_supply_stash",          build_cave_supply_stash,          False),
]
