"""西洋ファンタジー城下町用のボクセル形状。1マスは24ボクセル。"""

from dataclasses import dataclass

import numpy as np


TILE_VOX = 24
COLORS = {
    "stone": (137, 139, 143), "stone_light": (166, 163, 153),
    "stone_dark": (106, 109, 116), "mortar": (88, 91, 95),
    "plaster": (233, 207, 155), "plaster_green": (174, 194, 151),
    "timber": (100, 62, 45), "wood": (155, 102, 60),
    "dark": (48, 43, 51), "glass": (84, 144, 152), "light": (247, 184, 81),
    "tile": (166, 70, 52), "tile_light": (192, 89, 58),
    "slate": (66, 92, 145), "slate_light": (87, 117, 166),
    "iron": (77, 84, 96), "red": (180, 51, 60), "cloth": (243, 219, 161),
    "green": (61, 124, 93), "water": (64, 145, 178), "fruit": (225, 139, 55),
    "pave": (139, 122, 111), "pave_light": (164, 146, 129),
}
PALETTE = list(COLORS.values())
COLOR_INDEX = {name: i for i, name in enumerate(COLORS, 1)}


@dataclass
class Asset:
    id: str
    label: str
    footprint: tuple[int, int]
    voxels: np.ndarray
    blocked_cells: tuple[tuple[int, int], ...] = ((0, 0),)
    cover: str = "full"
    ground: bool = False


def grid(cols, rows, height):
    return np.zeros((cols * TILE_VOX, rows * TILE_VOX, height), dtype=np.uint8)


def box(v, x0, x1, y0, y1, z0, z1, color):
    v[x0:x1, y0:y1, z0:z1] = COLOR_INDEX[color]


def masonry(v, x0, x1, y0, y1, height):
    box(v, x0, x1, y0, y1, 0, height, "stone")
    for z in range(2, height, 4):
        for x in range(x0 + (z // 4 % 2) * 3, x1, 6):
            color = "stone_light" if (x + z) % 4 else "stone_dark"
            end = min(x + 4, x1)
            box(v, x, end, y0, y0 + 1, z, z + 2, color)
            box(v, x, end, y1 - 1, y1, z, z + 2, color)
        for y in range(y0 + (z // 4 % 2) * 3, y1, 6):
            color = "stone_light" if (y + z) % 4 else "stone_dark"
            end = min(y + 4, y1)
            box(v, x0, x0 + 1, y, end, z, z + 2, color)
            box(v, x1 - 1, x1, y, end, z, z + 2, color)


def crenellations(v, x0, x1, y0, y1, top, sides=False):
    box(v, x0, x1, y0, y1, top - 3, top, "stone_light")
    for x in range(x0, x1, 6):
        for y in (y0, y1 - 2):
            box(v, x, min(x + 3, x1), y, y + 2, top, top + 4, "stone")
    if sides:
        for y in range(y0 + 6, y1 - 2, 6):
            for x in (x0, x1 - 2):
                box(v, x, x + 2, y, min(y + 3, y1), top, top + 4, "stone")


def banner(v, x, y, top, color):
    box(v, x - 5, x + 5, y, y + 2, top - 2, top, "iron")
    box(v, x - 4, x + 4, y, y + 1, top - 14, top - 2, color)
    box(v, x - 2, x + 2, y, y + 1, top - 16, top - 14, color)
    box(v, x - 1, x + 1, y, y + 1, top - 11, top - 5, "light")
    box(v, x - 2, x + 2, y, y + 1, top - 9, top - 7, "light")


def fortifications():
    wall = grid(1, 1, 26)
    masonry(wall, 0, 24, 8, 16, 22)
    crenellations(wall, 0, 24, 7, 17, 22)

    tower = grid(1, 1, 40)
    masonry(tower, 0, 24, 0, 24, 36)
    # 四方の平らな側面に城壁をつなげられる。
    tower[:3, :3] = tower[:3, -3:] = tower[-3:, :3] = tower[-3:, -3:] = 0
    crenellations(tower, 0, 24, 0, 24, 36, sides=True)
    for x in (6, 17):
        box(tower, x, x + 2, 0, 1, 20, 29, "dark")
    box(tower, 10, 14, 0, 1, 11, 16, "dark")

    gate = grid(3, 1, 45)
    masonry(gate, 0, 72, 8, 16, 39)
    box(gate, 0, 72, 7, 17, 19, 22, "stone_light")
    crenellations(gate, 0, 72, 7, 17, 39)
    # 1マスの通路に石アーチをかける。出入口は前後とも開放。
    for z in range(33):
        half_width = 10 if z < 26 else 10 - (z - 25)
        box(gate, 34 - half_width, 38 + half_width, 6, 8, z, z + 1, "stone_light")
        gate[36 - half_width:36 + half_width, :, z] = 0
    crenellations(gate, 0, 24, 7, 17, 41)
    crenellations(gate, 48, 72, 7, 17, 41)
    for x in (12, 60):
        banner(gate, x, 7, 32, "red")
    return wall, tower, gate


def gable(v, x0, x1, y0, y1, base, rise, roof):
    span = x1 - x0
    for x in range(x0, x1):
        slope = min(x - x0, x1 - 1 - x)
        height = base + slope * rise // (span // 2 - 1)
        if x0 + 2 <= x < x1 - 2:
            box(v, x, x + 1, y0 + 2, y1 - 2, base, height, "plaster")
        for y in range(y0, y1):
            shade = roof + "_light" if (y + (x % 2) * 2) % 6 == 0 else roof
            box(v, x, x + 1, y, y + 1, height, height + 2, shade)


def window(v, x, y, z, lit=False):
    box(v, x - 3, x + 3, y, y + 1, z, z + 7, "timber")
    box(v, x - 2, x + 2, y, y + 1, z + 1, z + 6, "light" if lit else "glass")
    box(v, x, x + 1, y, y + 1, z + 1, z + 6, "timber")


def timber_house(cols, high, roof, plaster):
    v = grid(cols, 1, high + 16)
    w = v.shape[0]
    masonry(v, 3, w - 3, 4, 20, 5)
    box(v, 4, w - 4, 4, 20, 5, high, plaster)
    for z in (5, 16, high - 2):
        box(v, 3, w - 3, 3, 21, z, z + 2, "timber")
    for x in (4, w // 2, w - 6):
        box(v, x, x + 2, 3, 21, 5, high, "timber")
    for y in (4, 18):
        box(v, 3, w - 3, y, y + 2, 5, high, "timber")
        box(v, 4, w - 4, y, y + 2, 7, 16, plaster)
        box(v, 4, w - 4, y, y + 2, 18, high - 2, plaster)
    gable(v, 1, w - 1, 1, 23, high, 11, roof)
    box(v, w - 12, w - 8, 14, 18, high - 1, high + 14, "stone_dark")
    box(v, w - 13, w - 7, 13, 19, high + 12, high + 14, "stone_light")
    return v


def houses():
    house = timber_house(1, 28, "tile", "plaster")
    box(house, 9, 15, 3, 5, 0, 13, "timber")
    box(house, 10, 14, 3, 4, 1, 11, "wood")
    for x in (8, 16):
        window(house, x, 3, 20)

    inn = timber_house(2, 33, "slate", "plaster_green")
    for x in (11, 24, 37):
        window(inn, x, 3, 23, lit=True)
    for x in (11, 37):
        window(inn, x, 3, 8, lit=True)
    box(inn, 20, 28, 2, 5, 0, 14, "timber")
    box(inn, 22, 26, 2, 3, 1, 12, "wood")
    box(inn, 15, 33, 1, 5, 15, 17, "green")
    banner(inn, 35, 1, 24, "green")

    smith = timber_house(2, 23, "tile", "plaster")
    smith[14:34, :13, 2:16] = 0
    box(smith, 15, 33, 3, 12, 0, 2, "stone_dark")
    box(smith, 27, 33, 6, 12, 2, 10, "stone_dark")
    box(smith, 28, 32, 5, 7, 4, 8, "light")
    box(smith, 16, 23, 5, 7, 2, 5, "iron")
    box(smith, 15, 24, 4, 8, 5, 7, "iron")
    box(smith, 26, 34, 13, 20, 22, 40, "stone_dark")
    box(smith, 25, 35, 12, 21, 38, 40, "stone_light")
    return house, inn, smith


def castle_keep():
    v = grid(3, 2, 76)
    masonry(v, 8, 64, 8, 42, 41)
    crenellations(v, 8, 64, 7, 43, 41, sides=True)
    masonry(v, 22, 50, 15, 40, 55)
    gable(v, 20, 52, 12, 43, 55, 13, "slate")
    for x in (17, 55):
        masonry(v, x - 9, x + 9, 4, 22, 45)
        box(v, x - 10, x + 10, 3, 23, 43, 46, "stone_light")
        for i in range(9):
            color = "slate" if i % 2 else "slate_light"
            box(v, x - 10 + i, x + 10 - i, 3 + i, 23 - i, 46 + 2*i, 48 + 2*i, color)
        for z in (17, 33):
            box(v, x - 2, x + 2, 4, 5, z, z + 8, "dark")
        banner(v, x, 3, 33, "red")
    box(v, 29, 43, 7, 9, 0, 19, "stone_light")
    box(v, 31, 41, 7, 8, 0, 16, "timber")
    box(v, 35, 37, 7, 8, 2, 15, "dark")
    for x in (30, 42):
        window(v, x, 15, 47)
    box(v, 35, 37, 26, 28, 67, 76, "iron")
    box(v, 37, 47, 26, 28, 71, 76, "red")
    box(v, 38, 42, 26, 28, 72, 74, "light")
    return v


def street_props():
    stall = grid(1, 1, 22)
    for x in (3, 19):
        for y in (4, 18):
            box(stall, x, x + 2, y, y + 2, 0, 18 + y // 4, "timber")
    box(stall, 3, 21, 6, 11, 4, 8, "timber")
    box(stall, 2, 22, 5, 12, 8, 9, "wood")
    for x, color in ((5, "fruit"), (10, "red"), (15, "green")):
        box(stall, x, x + 4, 6, 10, 9, 11, color)
    for x in range(1, 23):
        for y in range(2, 22):
            z = 16 + y // 4
            color = "red" if (x - 1) // 3 % 2 == 0 else "cloth"
            box(stall, x, x + 1, y, y + 1, z, z + 2, color)
            if y == 2:
                box(stall, x, x + 1, y, y + 1, z - 2, z, color)

    well = grid(1, 1, 22)
    for x in range(3, 21):
        for y in range(3, 21):
            r2 = (x - 11.5) ** 2 + (y - 11.5) ** 2
            if r2 < 81:
                box(well, x, x + 1, y, y + 1, 0, 2, "water")
                if r2 >= 40:
                    color = "stone_light" if (x // 3 + y // 3) % 2 else "stone"
                    box(well, x, x + 1, y, y + 1, 0, 8, color)
    for x in (4, 18):
        box(well, x, x + 2, 11, 13, 6, 21, "timber")
    box(well, 4, 20, 10, 14, 19, 22, "wood")
    box(well, 11, 12, 11, 12, 9, 19, "cloth")
    box(well, 9, 14, 9, 14, 7, 11, "wood")

    crates = grid(1, 1, 13)
    for x, y, size, height in ((3, 4, 9, 8), (12, 8, 8, 7), (5, 5, 6, 5)):
        z = 8 if size == 6 else 0
        box(crates, x, x + size, y, y + size, z, z + height, "wood")
        for row in (y, y + size - 1):
            for h in (z, z + height - 1):
                box(crates, x, x + size, row, row + 1, h, h + 1, "timber")
            for col in (x, x + size - 1):
                box(crates, col, col + 1, row, row + 1, z, z + height, "timber")
    return stall, well, crates


def cobblestone():
    v = grid(1, 1, 12)
    box(v, 0, 24, 0, 24, 0, 12, "mortar")
    for x in range(24):
        for y in range(24):
            row = y // 4
            col, off = divmod((x + 3 * (row % 2)) % 24, 6)
            if y % 4 and off:
                color = ("pave", "pave_light", "stone_dark")[(col + row * 2) % 3]
                box(v, x, x + 1, y, y + 1, 11, 12, color)
    return v


def build_town_assets():
    wall, tower, gate = fortifications()
    house, inn, smith = houses()
    stall, well, crates = street_props()
    return [
        Asset("wall", "城壁", (1, 1), wall),
        Asset("tower", "城壁塔・角用", (1, 1), tower),
        Asset("gate", "開放城門", (3, 1), gate, ((0, 0), (2, 0))),
        Asset("keep", "城館", (3, 2), castle_keep(), tuple((x, z) for z in range(2) for x in range(3))),
        Asset("house", "木骨民家", (1, 1), house),
        Asset("inn", "宿屋", (2, 1), inn, ((0, 0), (1, 0))),
        Asset("smithy", "鍛冶屋", (2, 1), smith, ((0, 0), (1, 0))),
        Asset("stall", "市場の露店", (1, 1), stall, cover="half"),
        Asset("well", "井戸", (1, 1), well, cover="half"),
        Asset("crates", "木箱の荷物", (1, 1), crates, cover="half"),
        Asset("cobblestone", "石畳", (1, 1), cobblestone(), (), "none", ground=True),
    ]
