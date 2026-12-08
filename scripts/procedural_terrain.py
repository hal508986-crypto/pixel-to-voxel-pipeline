"""港町の地形を 24 ボクセル/タイルで数式から作る（海・埠頭・広場・奥の段丘・石段）。

1タイル=24ボクセル=1.0m。行0=北(奥)=y 大。段差は 12 ボクセル(0.5m)。Y=0 は低段（埠頭）の天面。
石畳は 6 ボクセルの石をずらして積み、芝は房、水は波と泡で模様を付ける（色は名前→パレット番号の辞書）。
"""
import numpy as np

T = 24
COLS, ROWS = 23, 18
CHUNK = 3
ZQ = int(1.5 * T)            # 低段（埠頭）の天面
ZSEA = ZQ - 6                # 水面
ZBED = 12                    # 海底
ZPLAZA = ZQ + 12
ZBACK = ZQ + 24
PATH_COLS = (11, 12, 13)
STAIR_RISE = 3


def level_of_row(row):
    return "back" if row <= 3 else "mid" if row <= 8 else "low" if row <= 13 else "sea"


def terrain_chunks():
    spans = lambda total: [(a, min(a + CHUNK, total)) for a in range(0, total, CHUNK)]
    return [(c0, c1, r0, r1) for r0, r1 in spans(ROWS) for c0, c1 in spans(COLS)]


def _hn(x, y, salt):
    v = (np.asarray(x, dtype=np.int64) * 73856093) ^ (np.asarray(y, dtype=np.int64) * 19349663) ^ (salt * 83492791)
    return v & 0xFFFF


def _is_cobble(col, row):
    if row <= 3:
        return col in PATH_COLS
    if row <= 8:
        return col in PATH_COLS or (row == 7 and 2 <= col <= 20)
    grass = ((col <= 1 or col >= 20) and row <= 11) or (15 <= col <= 19 and row in (11, 12))
    return not grass


def _cobble(X, Y, c):
    row = Y // 6
    shifted = X + (row % 2) * 3
    cell = shifted // 6
    joint = (Y % 6 == 0) | (shifted % 6 == 0)
    tone = _hn(cell, row, 3) % 5
    colour = np.where(tone == 0, c["stone_l"], np.where(tone == 4, c["stone_d"], c["stone"]))
    return np.where(joint, c["stone_d"], colour)


def _grass(X, Y, c):
    colour = np.full(X.shape, c["grass"])
    colour = np.where(_hn(X // 2, Y // 2, 5) % 6 == 0, c["grass_d"], colour)
    colour = np.where((_hn(X, Y, 9) % 11 == 0), c["leaf"], colour)
    tuft = (_hn(X // 3, Y // 3, 2) % 9 == 0) & ((X + Y) % 3 == 0)
    return np.where(tuft, c["grass_d"], colour)


def _water(X, Y, c):
    h = _hn(X // 3, Y // 3, 11) % 40
    colour = np.where(h == 0, c["foam"], np.where(h < 3, c["water_fx"], np.where(h < 9, c["water_l"], c["water"])))
    wave = ((X + Y * 2) // 5) % 7 == 0
    return np.where(wave & (h >= 3), c["water_l"], colour)


def _wall(X, Y, z, c):
    course = z // 4
    shifted = X + Y + (course % 2) * 3
    mortar = (z % 4 == 0) | (shifted % 6 == 0)
    tone = _hn(shifted // 6, course, 7) % 4
    colour = np.where(tone == 0, c["stone_l"], c["stone"])
    return np.where(mortar, c["stone_d"], colour)


def build_harbor_terrain(c) -> np.ndarray:
    """(x, y, z) のパレット番号。"""
    W, D = COLS * T, ROWS * T
    X, Y = np.meshgrid(np.arange(W), np.arange(D), indexing="ij")
    col, row = X // T, ROWS - 1 - Y // T
    top = np.zeros((W, D), dtype=int)
    surface = np.zeros((W, D), dtype=int)
    cobble, grass, water = _cobble(X, Y, c), _grass(X, Y, c), _water(X, Y, c)
    for r in range(ROWS):
        level = level_of_row(r)
        for cc in range(COLS):
            m = (col == cc) & (row == r)
            if level == "sea":
                top[m], surface[m] = ZSEA, water[m]
            else:
                top[m] = {"back": ZBACK, "mid": ZPLAZA, "low": ZQ}[level]
                surface[m] = (cobble if _is_cobble(cc, r) else grass)[m]
    # 石段（北へ上る）。中段へ: 行9..8（48 ボクセル, 12段差を4段）／最奥へ: 行4（24 ボクセル）
    for cc in PATH_COLS:
        for r_start, length, base, step_depth in ((9, 2 * T, ZQ, 12), (4, T, ZPLAZA, 6)):
            y0 = (ROWS - 1 - r_start) * T
            for k in range(length):
                level = base + STAIR_RISE * (1 + k // step_depth)
                sl = (slice(cc * T, (cc + 1) * T), y0 + k)
                top[sl] = level
                surface[sl] = np.where(k % step_depth == 0, c["stone_l"], c["stone"])
    v = np.zeros((W, D, ZBACK + 1), dtype=np.uint8)
    for z in range(ZBACK + 1):
        body = z < top - 1
        sea = (top == ZSEA)
        colour = np.where(sea & (z >= ZBED), c["deep"], _wall(X, Y, z, c))
        v[:, :, z] = np.where(body, colour, 0)
        v[:, :, z] = np.where(z == top - 1, surface, v[:, :, z])
    return v
