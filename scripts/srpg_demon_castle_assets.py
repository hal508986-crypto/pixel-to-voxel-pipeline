"""魔王城の玉座の間用タイル＆プロップ（24ボクセル=1.0m）の形状とパレット。

軸: v[x, y, z]。z=高さ、y=奥行き（y が大きいほど奥＝北）。壁は y=8..15 の帯、手前の飾りは y<8 に出す。
床タイルは天面(z=12)がワールド Y=0。
"""

from dataclasses import dataclass

import numpy as np

TILE_VOX = 24
COLORS = {
    "obsidian": (30, 24, 40), "mortar": (42, 34, 52),
    "stone_d": (58, 48, 68), "stone": (82, 70, 94), "stone_l": (110, 96, 122), "stone_hl": (140, 124, 150),
    "amethyst_d": (96, 40, 150), "amethyst": (168, 72, 230), "amethyst_l": (214, 140, 255),
    "glass": (150, 60, 220),
    "crimson_d": (92, 18, 38), "crimson": (140, 26, 48), "crimson_l": (182, 42, 64),
    "gold_d": (160, 106, 50), "gold": (226, 160, 70), "gold_l": (255, 208, 120),
    "lava_d": (150, 36, 20), "lava": (240, 90, 20), "lava_l": (255, 160, 40), "lava_y": (255, 225, 120),
    "flame": (246, 119, 42), "ember": (255, 213, 101),
    "iron": (66, 62, 78), "bone": (214, 206, 190), "eye": (255, 60, 50),
    "bone_d": (166, 156, 142), "bone_l": (238, 232, 216),
}
PALETTE = list(COLORS.values())
INDEX = {name: idx for idx, name in enumerate(COLORS, 1)}


@dataclass
class Piece:
    id: str
    label: str
    voxels: np.ndarray
    floor: bool = False


def grid(w, d, h):
    return np.zeros((w, d, h), dtype=np.uint8)


def box(v, x0, x1, y0, y1, z0, z1, color):
    v[x0:x1, y0:y1, z0:z1] = INDEX[color] if color else 0


def mirror_x(v):
    """左右対称に写す（片側だけ描いた飾りを両側に出す）。"""
    return np.maximum(v, v[::-1])


def _hash(x, y, salt=0):
    return ((x * 73856093) ^ (y * 19349663) ^ (salt * 83492791)) & 0xFFFF


def arch_span(z, spring, apex, half):
    """尖頭アーチの高さ z における半幅（spring まで一定、apex で 0）。"""
    if z < spring:
        return half
    if z >= apex:
        return 0
    t = (z - spring) / (apex - spring)
    return int(round(half * (1 - t ** 1.7)))


# ---------------------------------------------------------------- 床
def _stone_top(v, salt, speckle):
    box(v, 0, 24, 0, 24, 0, 11, "stone_d")
    box(v, 0, 24, 0, 24, 0, 2, "obsidian")
    box(v, 0, 24, 0, 24, 5, 6, "mortar")  # 側面（壇の崖）に石積みの段を出す
    for y in range(24):
        for x in range(24):
            if x % 6 == 0 or y % 6 == 0:
                color = "mortar"
            else:
                color = ("stone_d", "stone", "stone_d", "stone_l")[_hash(x // 6, y // 6, salt) % 4]
                if speckle and _hash(x, y, salt) % 29 == 0:
                    color = "amethyst_d"
            box(v, x, x + 1, y, y + 1, 11, 12, color)


def demon_floor(alt=False):
    v = grid(24, 24, 12)
    _stone_top(v, 3 if alt else 1, speckle=alt)
    if alt:  # 紫に光る亀裂
        for i in range(10):
            box(v, 5 + i, 6 + i, 12 + i // 2, 13 + i // 2, 11, 12, "amethyst")
    return v


def _carpet_columns():
    """絨毯 x 方向の縞（マージン・金線・縁取り・地）。"""
    cols = {}
    for x in range(24):
        if x < 2 or x >= 22:
            cols[x] = None
        elif x in (2, 21):
            cols[x] = "gold"
        elif x in (3, 20):
            cols[x] = "crimson_d"
        elif x in (5, 18):
            cols[x] = "gold_d"
        else:
            cols[x] = "crimson_l" if x in (11, 12) else "crimson"
    return cols


def carpet_runner(crest=False):
    v = grid(24, 24, 12)
    _stone_top(v, 1, speckle=False)
    for x, color in _carpet_columns().items():
        if color:
            box(v, x, x + 1, 0, 24, 11, 12, color)
    if crest:
        half = ("g.......", "gg...g..", "ggg..ggg", ".ggg.ggg", "..gggg.g",
                "...ggggg", "....gggg", "....gg..", ".....ggg", "......gg", ".......g")
        for r, row in enumerate(half):
            for c, ch in enumerate(row):
                if ch == "g":
                    for x in (4 + c, 19 - c):
                        box(v, x, x + 1, 6 + r, 7 + r, 11, 12, "gold_l" if c > 5 else "gold")
    return v


def carpet_stairs():
    v = grid(24, 24, 24)
    for y in range(24):
        tread = 12 + 2 * (y // 4 + 1)
        box(v, 0, 24, y, y + 1, 0, tread, "stone_d")
        top = tread - 1
        for x in range(24):
            color = "stone_l" if y % 4 else "stone_hl"
            if 3 <= x < 21:
                color = "gold" if x in (3, 20) else "crimson"
            box(v, x, x + 1, y, y + 1, top, tread, color)
        if y % 4 == 0 and y:  # 蹴込みの影
            box(v, 3, 21, y, y + 1, top - 1, top, "crimson_d")
    return v


def lava_pool():
    v = grid(24, 24, 12)
    box(v, 0, 24, 0, 24, 0, 6, "obsidian")
    for y in range(24):
        for x in range(24):
            h = _hash(x // 2, y // 2, 7) % 11
            color = "lava_y" if h == 0 else "lava_l" if h < 3 else "lava" if h < 8 else "lava_d"
            box(v, x, x + 1, y, y + 1, 6, 9, "lava_d" if h > 5 else "lava")
            box(v, x, x + 1, y, y + 1, 9, 10, color)
    return v


def lava_edge():
    v = lava_pool()
    box(v, 0, 24, 0, 4, 0, 12, "stone_d")
    box(v, 0, 24, 0, 3, 11, 12, "stone_l")
    box(v, 0, 24, 3, 4, 8, 11, "lava_l")  # 縁の光る継ぎ目
    return v


# ---------------------------------------------------------------- 壁
WALL_H = 49


def _wall_body():
    v = grid(24, 24, WALL_H)
    box(v, 0, 24, 8, 16, 0, WALL_H, "stone_d")
    for z in range(4, WALL_H - 3, 6):
        for x in range(24):
            blk, off = divmod((x + (z // 6 % 2) * 4) % 24, 8)
            color = "mortar" if not off else ("stone", "stone_d", "stone_l")[(blk + z // 6) % 3]
            for y in (8, 15):
                box(v, x, x + 1, y, y + 1, z, z + 5, color)
    box(v, 0, 24, 7, 17, 0, 3, "stone_l")
    box(v, 0, 24, 6, 18, WALL_H - 3, WALL_H, "stone_l")
    box(v, 0, 24, 6, 18, WALL_H - 3, WALL_H - 2, "stone_hl")
    return v


def _arch_trim(v, spring, apex, half, y0=7, y1=8, base=3, color="stone_hl", depth_through=False):
    """尖頭アーチの縁取り（手前に1ボクセル）。"""
    for z in range(base, apex + 1):
        span = arch_span(z, spring, apex, half)
        for x in (12 - span - 1, 12 + span):
            box(v, x, x + 1, y0, y1, z, z + 1, color)
    for z in range(spring, apex + 1):
        span = arch_span(z, spring, apex, half)
        nxt = arch_span(z + 1, spring, apex, half)
        for x in range(12 - span - 1, 12 - nxt):
            box(v, x, x + 1, y0, y1, z, z + 1, color)
            box(v, 23 - x, 24 - x, y0, y1, z, z + 1, color)


def wall_plain():
    v = _wall_body()
    _arch_trim(v, 30, 40, 8, base=8)  # 盲アーチの浮き彫り
    return v


def wall_window():
    v = _wall_body()
    spring, apex, half = 26, 42, 5
    for z in range(17, apex):
        span = arch_span(z, spring, apex, half)
        for x in range(12 - span, 12 + span):
            color = "amethyst_l" if (x in (11, 12) or z % 8 == 0) else ("amethyst" if (x + z) % 5 else "glass")
            if x in (11, 12) or z % 8 == 0:
                color = "iron"
            v[x, 8:16, z] = 0
            v[x, 10:16, z] = INDEX[color]  # 手前2ボクセルは窓枠の凹み
    _arch_trim(v, spring, apex, half, base=16)
    box(v, 4, 20, 6, 8, 14, 16, "stone_hl")  # 窓台
    return v


def _carve_arch(v, spring, apex, half, base):
    for z in range(base, apex):
        span = arch_span(z, spring, apex, half)
        v[12 - span:12 + span, :, z] = 0


def wall_arch_lava():
    v = _wall_body()
    spring, apex, half, base = 22, 38, 7, 3
    _carve_arch(v, spring, apex, half, base)
    for z in range(base, apex):  # 奥に溶岩の背景板
        span = arch_span(z, spring, apex, half)
        for x in range(12 - span, 12 + span):
            h = _hash(x, z, 5) % 9
            glow = "lava_y" if z < 8 and h < 4 else "lava_l" if z < 14 else "lava" if z < 24 else "lava_d"
            if z > 28 and h % 3:
                glow = "lava_d"
            v[x, 14:16, z] = INDEX[glow]
    for cx, hgt in ((7, 9), (14, 12), (18, 7)):  # 溶岩の向こうの岩の影
        for k in range(hgt):
            w = max(0, (hgt - k) // 3)
            box(v, cx - w, cx + w + 1, 13, 15, 3 + k, 4 + k, "obsidian")
    _arch_trim(v, spring, apex, half, base=0)
    box(v, 4, 20, 6, 8, 0, 3, "stone_hl")
    return v


def wall_arch_open():
    v = _wall_body()
    spring, apex, half = 20, 36, 6
    _carve_arch(v, spring, apex, half, 0)
    _arch_trim(v, spring, apex, half, base=0)
    return v


def wall_junction():
    v = _wall_body()
    return np.maximum(v, v.transpose(1, 0, 2))


def pillar():
    v = grid(24, 24, WALL_H)
    box(v, 4, 20, 4, 20, 0, 4, "stone_l")
    box(v, 5, 19, 5, 19, 4, 7, "stone_hl")
    box(v, 7, 17, 7, 17, 7, WALL_H - 8, "stone")
    for a, b in ((7, 9), (15, 17)):  # 束ね柱の溝
        box(v, a, b, 7, 17, 7, WALL_H - 8, "stone_l")
        box(v, 7, 17, a, b, 7, WALL_H - 8, "stone_l")
    box(v, 6, 18, 6, 18, WALL_H - 10, WALL_H - 8, "gold")
    box(v, 5, 19, 5, 19, WALL_H - 8, WALL_H - 5, "stone_hl")
    box(v, 4, 20, 4, 20, WALL_H - 5, WALL_H, "stone_l")
    box(v, 4, 20, 4, 20, WALL_H - 3, WALL_H - 2, "gold_d")
    return v


# ---------------------------------------------------------------- プロップ
def _flame(v, cx, cy, z0, r=3, h=9):
    for k in range(h):
        w = max(0, r - (k * r) // h)
        color = "ember" if k > h - 3 else "flame" if k > 2 else "lava_l"
        box(v, cx - w, cx + w + 1, cy - w, cy + w + 1, z0 + k, z0 + k + 1, color)
    box(v, cx, cx + 1, cy, cy + 1, z0 + h - 1, z0 + h + 2, "lava_y")


def brazier_pedestal():
    v = grid(24, 24, 32)
    box(v, 5, 19, 5, 19, 0, 3, "stone_l")
    box(v, 7, 17, 7, 17, 3, 15, "stone_d")
    box(v, 8, 16, 8, 16, 3, 15, "stone")
    box(v, 6, 18, 6, 18, 14, 16, "gold")
    box(v, 5, 19, 5, 19, 16, 19, "iron")
    box(v, 6, 18, 6, 18, 19, 20, "gold_d")
    box(v, 7, 17, 7, 17, 18, 20, "lava")
    _flame(v, 12, 12, 19, r=4, h=12)
    return v


def _crystal(v, cx, cy, r, h, z0=2):
    for k in range(h):
        w = r if k < h * 0.55 else max(0, r - 1 - (k - int(h * 0.55)) * r // max(1, h - int(h * 0.55)))
        color = "amethyst_d" if k < h * 0.3 else "amethyst" if k < h * 0.8 else "amethyst_l"
        box(v, cx - w, cx + w + 1, cy - w, cy + w + 1, z0 + k, z0 + k + 1, color)
    box(v, cx, cx + 1, cy, cy + 1, z0 + h, z0 + h + 1, "amethyst_l")


def crystal_cluster():
    v = grid(24, 24, 28)
    box(v, 5, 19, 5, 19, 0, 3, "stone_d")
    box(v, 7, 17, 7, 17, 3, 4, "stone")
    for cx, cy, r, h in ((12, 12, 2, 20), (8, 10, 1, 13), (16, 11, 1, 15), (11, 16, 1, 11), (14, 8, 1, 9)):
        _crystal(v, cx, cy, r, h)
    return v


def banner():
    v = grid(24, 24, 44)
    box(v, 3, 21, 5, 9, 40, 42, "gold")
    for x in (2, 21):
        box(v, x, x + 1, 5, 9, 39, 43, "gold_l")
    for z in range(8, 40):
        notch = max(0, 3 - (z - 8)) if z < 11 else 0
        inset = notch
        box(v, 5 + inset, 19 - inset, 6, 8, z, z + 1, "crimson")
        box(v, 5, 6, 6, 8, z, z + 1, "gold")
        box(v, 18, 19, 6, 8, z, z + 1, "gold")
    box(v, 6, 18, 6, 8, 8, 9, "gold")
    for x in range(6, 18):  # 燕尾
        cut = abs(x - 11.5)
        box(v, x, x + 1, 6, 8, 8, 8 + int(7 - cut * 1.1) if cut < 6 else 8, None)
    emblem = ("g..gg..g", "gg.gg.gg", ".gggggg.", "..gggg..", "..g..g..", "...gg...")
    for r, row in enumerate(emblem):
        for c, ch in enumerate(row):
            if ch == "g":
                box(v, 8 + c, 9 + c, 5, 7, 24 + (5 - r) * 2, 26 + (5 - r) * 2, "gold_l")
    return v


def wall_torch():
    v = grid(24, 24, 30)
    box(v, 10, 14, 7, 8, 4, 18, "iron")
    box(v, 11, 13, 4, 8, 10, 12, "gold_d")
    box(v, 9, 15, 3, 9, 12, 15, "iron")
    box(v, 8, 16, 2, 10, 15, 16, "gold")
    _flame(v, 12, 6, 16, r=3, h=10)
    return v


def gargoyle():
    v = grid(24, 24, 38)
    box(v, 3, 21, 3, 21, 0, 10, "stone_d")
    box(v, 3, 21, 3, 21, 10, 12, "stone_l")
    box(v, 4, 20, 4, 20, 11, 12, "gold")
    box(v, 8, 16, 8, 17, 12, 24, "stone_l")      # 胴
    box(v, 7, 17, 6, 8, 12, 15, "stone")         # 前脚
    box(v, 9, 15, 5, 12, 21, 29, "stone_hl")      # 頭
    box(v, 10, 11, 5, 6, 25, 27, "eye")
    box(v, 13, 14, 5, 6, 25, 27, "eye")
    box(v, 11, 13, 5, 6, 22, 23, "bone")
    wing = grid(24, 24, 38)
    for k in range(10):                           # 左の翼（広げた蝙蝠翼）
        top = 28 + k if k < 6 else 34 - (k - 5) * 2
        box(wing, 7 - k, 8 - k, 11, 15, 18 + k // 2, top, "stone" if k % 3 else "stone_l")
        box(wing, 7 - k, 8 - k, 11, 15, top - 1, top, "stone_hl")
    box(wing, 7, 8, 11, 15, 18, 30, "stone_l")
    box(wing, 8, 9, 6, 8, 29, 34, "stone_l")      # 角
    v = np.maximum(v, mirror_x(wing))
    return v


def throne():
    v = grid(24, 24, 38)
    box(v, 3, 21, 3, 21, 0, 4, "stone_d")
    box(v, 4, 20, 4, 21, 4, 11, "crimson_d")
    box(v, 5, 19, 5, 20, 11, 14, "crimson_l")
    box(v, 4, 20, 17, 22, 11, 30, "gold_d")
    box(v, 6, 18, 16, 20, 14, 28, "crimson")
    for x in (3, 18):
        box(v, x, x + 3, 6, 22, 14, 17, "gold")
        box(v, x, x + 3, 17, 22, 8, 30, "gold")
        box(v, x, x + 3, 6, 9, 8, 15, "gold_d")
    for i, x in enumerate(range(4, 20, 3)):  # 背もたれの尖り飾り
        h = 3 + int(4 * (1 - abs(i - 2.5) / 2.5))
        for k in range(h + 3):
            w = max(0, 1 - k // 3)
            box(v, x - w, x + 2 + w, 18, 21, 27 + k, 28 + k, "gold_l" if k > 3 else "gold")
    box(v, 9, 15, 15, 17, 20, 25, "gold_l")
    return v


def balustrade():
    v = grid(24, 24, 14)
    box(v, 0, 24, 9, 15, 0, 3, "stone_l")
    box(v, 0, 24, 9, 15, 11, 14, "stone_l")
    box(v, 0, 24, 8, 16, 13, 14, "stone_hl")
    for x in range(1, 24, 4):
        box(v, x, x + 2, 10, 14, 3, 11, "stone")
        box(v, x, x + 2, 11, 13, 5, 8, "stone_hl")
    return v


def demon_skull():
    v = grid(24, 24, 32)
    box(v, 8, 16, 6, 9, 8, 19, "bone")
    box(v, 9, 15, 6, 9, 19, 21, "bone")
    box(v, 9, 15, 6, 9, 5, 8, "bone")
    for x in (9, 13):
        box(v, x, x + 2, 5, 9, 12, 16, "obsidian")
        box(v, x, x + 2, 5, 6, 13, 15, "eye")
    box(v, 11, 13, 5, 9, 9, 12, "obsidian")
    for x in range(9, 15, 2):
        box(v, x, x + 1, 5, 7, 5, 8, "bone")
        box(v, x + 1, x + 2, 5, 7, 5, 8, "stone_d")
    horn = grid(24, 24, 32)
    for x, z, w in ((7, 17, 2), (5, 19, 2), (4, 21, 2), (3, 23, 2), (3, 25, 2), (4, 27, 2), (5, 28, 2)):
        box(horn, x, x + w, 6, 9, z, z + 2, "stone_hl")
    return np.maximum(v, mirror_x(horn))


def build_pieces():
    return [
        Piece("demon_floor", "魔王城の石床", demon_floor(), floor=True),
        Piece("demon_floor_alt", "紫の亀裂入り石床", demon_floor(alt=True), floor=True),
        Piece("carpet_runner", "玉座へ続く緋絨毯", carpet_runner(), floor=True),
        Piece("carpet_crest", "魔王紋の緋絨毯", carpet_runner(crest=True), floor=True),
        Piece("lava_pool", "溶岩", lava_pool(), floor=True),
        Piece("lava_edge", "溶岩の縁（手前側が石の崖）", lava_edge(), floor=True),
        Piece("carpet_stairs", "玉座壇への絨毯階段(+0.5m)", carpet_stairs(), floor=True),
        Piece("wall_plain", "尖頭アーチ浮き彫りの城壁", wall_plain()),
        Piece("wall_window", "紫ステンドグラスの窓壁", wall_window()),
        Piece("wall_arch_lava", "溶岩を望むアーチ壁", wall_arch_lava()),
        Piece("wall_arch_open", "通路アーチ壁", wall_arch_open()),
        Piece("wall_junction", "城壁の接続部", wall_junction()),
        Piece("pillar", "束ね柱", pillar()),
        Piece("brazier_pedestal", "炎の燭台", brazier_pedestal()),
        Piece("crystal_cluster", "紫水晶の燭台", crystal_cluster()),
        Piece("banner", "魔王紋の旗", banner()),
        Piece("wall_torch", "壁掛けたいまつ", wall_torch()),
        Piece("gargoyle", "ガーゴイル像", gargoyle()),
        Piece("throne", "魔王の玉座", throne()),
        Piece("balustrade", "石の欄干", balustrade()),
        Piece("demon_skull", "角付き魔王の髑髏", demon_skull()),
    ]
