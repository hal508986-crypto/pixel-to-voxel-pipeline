"""城内の床・石壁・調度品の形状とパレット。"""

from dataclasses import dataclass

import numpy as np


TILE_VOX = 24
COLORS = {
    "base": (62, 67, 82), "joint": (81, 84, 96),
    "slab": (119, 125, 136), "slab_light": (139, 145, 153), "slab_dark": (103, 111, 123),
    "limestone": (171, 173, 173), "cut": (206, 201, 184),
    "ivory": (182, 173, 154), "ivory_light": (196, 184, 161),
    "blue": (70, 81, 108), "blue_light": (94, 108, 132),
    "timber": (85, 50, 38), "oak": (139, 90, 57), "oak_light": (164, 114, 73),
    "red": (137, 35, 55), "red_light": (174, 54, 67), "red_dark": (112, 31, 48),
    "gold": (224, 167, 71), "gold_light": (249, 206, 117),
    "linen": (227, 217, 181), "ink": (45, 43, 54), "iron": (76, 83, 96),
    "green": (71, 113, 90), "flame": (246, 119, 42), "ember": (255, 213, 101),
}
PALETTE = list(COLORS.values())
INDEX = {name: idx for idx, name in enumerate(COLORS, 1)}


@dataclass
class Piece:
    id: str
    label: str
    voxels: np.ndarray
    floor: bool = False


def grid(width, depth, height):
    return np.zeros((width, depth, height), dtype=np.uint8)


def box(v, x0, x1, y0, y1, z0, z1, color):
    v[x0:x1, y0:y1, z0:z1] = INDEX[color]


def floor(style):
    v = grid(24, 24, 12)
    box(v, 0, 24, 0, 24, 0, 11, "base")
    box(v, 0, 24, 0, 24, 11, 12, "joint")
    if style in ("marble", "slate"):
        main, accent = ("ivory", "ivory_light") if style == "marble" else ("blue", "blue_light")
        box(v, 0, 24, 0, 24, 11, 12, main)
        for x, y, length in ((3, 14, 3), (8, 15, 4), (17, 6, 3)):
            box(v, x, x + length, y, y + 1, 11, 12, accent)
    elif style == "wood":
        for y in range(24):
            for x in range(24):
                if y % 6 and (x + (y // 6 % 2) * 6) % 12:
                    color = ("oak", "oak_light", "oak", "oak")[(y // 6 + x // 12) % 4]
                    box(v, x, x + 1, y, y + 1, 11, 12, color)
    else:
        for y in range(24):
            for x in range(24):
                col, offset = divmod((x + (y // 6 % 2) * 6) % 24, 12)
                if y % 6 and offset:
                    color = ("slab", "slab_light", "slab_dark")[(col + y // 6) % 3]
                    box(v, x, x + 1, y, y + 1, 11, 12, color)
    return v


def stonewall(tall=False, window=False):
    height = 49 if tall else 15
    v = grid(24, 24, height)
    box(v, 0, 24, 8, 16, 0, height, "slab")
    for z in range(4, height - 2, 6):
        for x in range(24):
            block, offset = divmod((x + (z // 6 % 2) * 4) % 24, 8)
            color = "joint" if not offset else ("slab_light", "slab", "slab_dark")[(block + z // 6) % 3]
            for y in (8, 15):
                box(v, x, x + 1, y, y + 1, z, z + 5, color)
    box(v, 0, 24, 7, 17, 0, 3, "limestone")
    box(v, 0, 24, 7, 17, height - 3, height, "limestone")
    if window:
        for z in range(20, 43):
            span = min(6, (44 - z) // 2 + 1)
            box(v, 12 - span - 2, 12 + span + 2, 7, 17, z, z + 1, "cut")
            v[12 - span:12 + span, :, z] = 0
        box(v, 4, 20, 6, 18, 18, 20, "limestone")
        box(v, 11, 13, 11, 13, 20, 43, "limestone")
    return v


def junction(tall=False):
    v = stonewall(tall=tall)
    return np.maximum(v, v.transpose(1, 0, 2))


def pillar(height):
    v = grid(24, 24, height)
    box(v, 5, 19, 5, 19, 0, 4, "limestone")
    box(v, 7, 17, 7, 17, 4, height - 4, "slab_light")
    box(v, 8, 16, 8, 16, 4, height - 4, "limestone")
    box(v, 5, 19, 5, 19, height - 4, height, "limestone")
    return v


def rug():
    v = grid(48, 240, 1)
    box(v, 0, 48, 0, 240, 0, 1, "red_dark")
    box(v, 2, 46, 2, 238, 0, 1, "gold")
    box(v, 3, 45, 3, 237, 0, 1, "red")
    box(v, 7, 41, 6, 234, 0, 1, "red_light")
    for y in (24, 72, 120, 168, 216):
        for dx in range(-8, 9):
            span = 8 - abs(dx)
            x = 24 + dx
            box(v, x, x + 1, y - span, y + span + 1, 0, 1, "gold")
            if span > 2:
                box(v, x, x + 1, y - span + 2, y + span - 1, 0, 1, "red")
    return v


def dais():
    v = grid(96, 48, 10)
    box(v, 0, 96, 0, 48, 0, 3, "slab_light")
    box(v, 2, 94, 4, 44, 3, 6, "limestone")
    box(v, 4, 92, 8, 40, 6, 10, "cut")
    box(v, 24, 72, 10, 38, 9, 10, "red")
    return v


def throne():
    v = grid(24, 24, 35)
    box(v, 3, 21, 3, 21, 0, 4, "timber")
    box(v, 4, 20, 4, 21, 4, 10, "oak")
    box(v, 4, 20, 5, 20, 10, 13, "red_light")
    box(v, 4, 20, 17, 22, 10, 32, "oak")
    box(v, 6, 18, 16, 20, 13, 29, "red")
    for x in (3, 18):
        box(v, x, x + 3, 17, 22, 8, 34, "gold")
        box(v, x, x + 3, 5, 20, 15, 18, "oak_light")
        box(v, x, x + 3, 5, 8, 10, 16, "timber")
    box(v, 4, 20, 17, 22, 29, 32, "gold")
    box(v, 9, 15, 17, 22, 31, 35, "gold_light")
    box(v, 10, 14, 15, 17, 21, 25, "gold_light")
    return v


def standard():
    v = grid(24, 24, 44)
    box(v, 8, 16, 8, 16, 0, 3, "slab_dark")
    box(v, 11, 13, 11, 13, 3, 44, "oak")
    box(v, 3, 21, 10, 14, 38, 40, "gold")
    box(v, 5, 19, 10, 12, 18, 38, "red")
    box(v, 8, 16, 10, 12, 15, 18, "red_dark")
    box(v, 10, 14, 9, 10, 23, 33, "gold_light")
    box(v, 8, 16, 9, 10, 26, 30, "gold_light")
    return v


def brazier():
    v = grid(24, 24, 26)
    box(v, 6, 18, 6, 18, 0, 3, "slab_dark")
    box(v, 10, 14, 10, 14, 3, 13, "iron")
    box(v, 7, 17, 7, 17, 13, 15, "iron")
    box(v, 5, 19, 5, 19, 15, 17, "gold")
    box(v, 7, 17, 7, 17, 17, 20, "flame")
    box(v, 9, 15, 9, 15, 20, 23, "ember")
    box(v, 11, 14, 11, 14, 23, 26, "gold_light")
    return v


def banquet_table():
    v = grid(96, 48, 20)
    box(v, 2, 94, 14, 34, 13, 16, "oak_light")
    for x in (6, 46, 86):
        for y in (17, 28):
            box(v, x, x + 4, y, y + 4, 0, 14, "timber")
    box(v, 5, 91, 22, 26, 16, 17, "red")
    for x in (7, 21, 35, 49, 63, 77):
        for y in (1, 37):
            box(v, x, x + 7, y, y + 9, 0, 6, "timber")
            box(v, x - 1, x + 8, y, y + 10, 6, 8, "oak")
        for y in (17, 27):
            box(v, x, x + 5, y, y + 4, 16, 17, "linen")
        box(v, x + 1, x + 4, 22, 25, 17, 20, "gold")
    return v


def hearth():
    v = grid(48, 24, 46)
    box(v, 2, 46, 3, 21, 0, 3, "slab_dark")
    box(v, 4, 44, 4, 20, 3, 24, "slab")
    box(v, 1, 47, 3, 21, 22, 26, "limestone")
    box(v, 11, 37, 7, 17, 26, 46, "slab_dark")
    for z in range(3, 21):
        span = 13 - max(0, z - 14)
        box(v, 24 - span, 24 + span, 4, 17, z, z + 1, "ink")
        v[24 - span:24 + span, :15, z] = 0
    box(v, 12, 36, 8, 15, 3, 5, "timber")
    for x, height in ((15, 9), (20, 13), (25, 16), (29, 11)):
        box(v, x, x + 4, 9, 14, 5, height, "flame")
        box(v, x + 1, x + 3, 10, 13, height - 4, height + 1, "ember")
    return v


def workbench():
    v = grid(48, 24, 20)
    for x in (4, 40):
        for y in (4, 16):
            box(v, x, x + 4, y, y + 4, 0, 14, "timber")
    box(v, 0, 48, 2, 22, 12, 15, "oak")
    box(v, 3, 16, 4, 12, 15, 17, "oak_light")
    box(v, 7, 12, 5, 10, 17, 19, "linen")
    box(v, 30, 42, 9, 18, 15, 20, "iron")
    box(v, 32, 40, 11, 16, 19, 20, "ink")
    return v


def bookshelf():
    v = grid(48, 24, 32)
    box(v, 0, 48, 14, 17, 0, 32, "timber")
    for x in (0, 22, 45):
        box(v, x, x + 3, 7, 17, 0, 32, "oak")
    for level in (0, 10, 20, 30):
        box(v, 0, 48, 7, 17, level, level + 2, "oak_light")
        if level < 30:
            for x in (4, 7, 10, 13, 17, 25, 29, 31, 36, 40):
                color = ("red", "green", "blue_light", "linen")[((x + level) * 7) % 4]
                box(v, x, x + 2, 9, 14, level + 2, level + 7 + x % 3, color)
    return v


def reading_desk():
    v = grid(48, 24, 19)
    for x in (3, 41):
        for y in (10, 18):
            box(v, x, x + 4, y, y + 4, 0, 14, "timber")
    box(v, 0, 48, 8, 24, 12, 15, "oak_light")
    box(v, 16, 32, 12, 21, 15, 16, "timber")
    box(v, 17, 31, 12, 21, 16, 17, "linen")
    box(v, 23, 25, 12, 21, 16, 17, "oak")
    box(v, 35, 38, 16, 19, 15, 19, "gold")
    box(v, 18, 30, 0, 6, 0, 7, "timber")
    box(v, 16, 32, 0, 7, 7, 9, "oak")
    return v


def cot():
    v = grid(24, 48, 15)
    for x in (2, 18):
        for y in (1, 41):
            box(v, x, x + 4, y, y + 5, 0, 8, "timber")
    box(v, 2, 22, 1, 47, 4, 8, "oak")
    box(v, 3, 21, 2, 46, 8, 11, "linen")
    box(v, 3, 21, 2, 31, 10, 12, "blue")
    box(v, 3, 21, 27, 31, 11, 12, "blue_light")
    box(v, 5, 19, 36, 43, 10, 13, "ivory_light")
    box(v, 2, 22, 44, 47, 5, 15, "oak_light")
    return v


def supply_crates():
    v = grid(24, 24, 17)
    box(v, 3, 21, 3, 21, 0, 9, "oak")
    box(v, 7, 17, 7, 17, 9, 17, "oak_light")
    for y in (3, 18):
        box(v, 3, 21, y, y + 3, 0, 2, "timber")
        box(v, 3, 21, y, y + 3, 7, 9, "timber")
    return v


def barrel():
    v = grid(24, 24, 19)
    for z in range(19):
        radius = 8 if 3 <= z < 16 else 7
        for x in range(4, 20):
            for y in range(4, 20):
                if (x - 11.5) ** 2 + (y - 11.5) ** 2 < radius ** 2:
                    color = "iron" if z in (3, 4, 14, 15) else ("oak", "oak_light")[x // 3 % 2]
                    if z == 18 and x in (8, 15):
                        color = "timber"
                    box(v, x, x + 1, y, y + 1, z, z + 1, color)
    return v


def build_pieces():
    return [
        Piece("stone_floor", "石敷き", floor("stone"), floor=True),
        Piece("marble_floor", "明色の大理石", floor("marble"), floor=True),
        Piece("slate_floor", "暗色の石板", floor("slate"), floor=True),
        Piece("wood_floor", "板張り", floor("wood"), floor=True),
        Piece("low_wall", "断面表示用の低壁", stonewall()),
        Piece("high_wall", "石積みの城壁", stonewall(tall=True)),
        Piece("window_wall", "アーチ窓の城壁", stonewall(tall=True, window=True)),
        Piece("pier", "石柱", pillar(38)),
        Piece("junction_low", "低壁の接続部", junction()),
        Piece("junction_high", "城壁の接続部", junction(tall=True)),
        Piece("runner", "玉座へ続く赤絨毯", rug()),
        Piece("dais", "石の玉座壇", dais()),
        Piece("throne", "玉座", throne()),
        Piece("standard", "王家の旗", standard()),
        Piece("brazier", "かがり火台", brazier()),
        Piece("banquet_table", "食器と椅子のある長卓", banquet_table()),
        Piece("hearth", "厨房の暖炉", hearth()),
        Piece("workbench", "厨房の作業台", workbench()),
        Piece("bookshelf", "書庫の本棚", bookshelf()),
        Piece("reading_desk", "閲覧机", reading_desk()),
        Piece("cot", "詰所の寝台", cot()),
        Piece("supply_crates", "備品箱", supply_crates()),
        Piece("barrel", "木樽", barrel()),
    ]
