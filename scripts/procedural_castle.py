"""魔王城の床・壁・柱・小物を数式で3Dボクセルに直接積む（24ボクセル/タイル）。

旧 `srpg_demon_castle_assets.py`（箱を並べる方式）の置き換え。石積みの凹凸（ブロックごとの出っ張り・欠け）、
面取りの明暗、アーチの縁飾り、窓の奥行き、柱の溝彫り、炎の揺らぎ、溶岩の地殻などを数式で入れる。
軸・寸法は旧版と同じ: v[x, y, z]、壁は y=8..15 の帯、手前の飾りは y<8、床タイルは天面 z=12 が Y=0。
色は名前→パレット番号の辞書 c で受け取る。
"""
import math

import numpy as np

T = 24
WALL_H = 49


def _grid(w, d, h):
    return np.zeros((w, d, h), dtype=np.uint8)


def _h(a, b, salt=0):
    return ((int(a) * 73856093) ^ (int(b) * 19349663) ^ (salt * 83492791)) & 0xFFFF


def _box(v, c, x0, x1, y0, y1, z0, z1, name):
    v[x0:x1, y0:y1, z0:z1] = c[name] if name else 0


def arch_half(z, spring, apex, half):
    """尖頭アーチの高さ z における半幅（spring まで一定、apex で 0）。"""
    if z < spring:
        return half
    if z >= apex:
        return 0
    t = (z - spring) / (apex - spring)
    return int(round(half * (1 - t ** 1.7)))


def _inside_arch(x, z, spring, apex, half, base=0, grow=0):
    """(x, z) が尖頭アーチ（中心 x=11.5）の内側か。grow で縁取り用に広げる。"""
    if z < base - grow or z >= apex + grow:
        return False
    return abs(x - 11.5) <= arch_half(min(z, apex - 1), spring, apex, half) + grow - 0.5


# ------------------------------------------------------------------ 床
def _flagstone_top(v, c, salt, alt):
    """12x12 の敷石。目地・面取り・欠け・ひび・斑。天面 z=11。"""
    _box(v, c, 0, 24, 0, 24, 0, 11, "stone_d")
    _box(v, c, 0, 24, 0, 24, 0, 2, "obsidian")
    _box(v, c, 0, 24, 0, 24, 5, 6, "mortar")
    crack = set()
    for slab in range(4):  # ひび: 各石板の上をランダムウォーク
        if alt or _h(slab, salt, 13) % 3 == 0:
            x, y = (slab % 2) * 12 + 3 + _h(slab, salt, 1) % 6, (slab // 2) * 12 + 3 + _h(slab, salt, 2) % 6
            for step in range(9):
                crack.add((x, y))
                r = _h(x * 7 + step, y, salt) % 4
                x, y = x + (1 if r == 0 else -1 if r == 1 else 0), y + (1 if r == 2 else -1 if r == 3 else 0)
                x, y = min(max(x, 1), 22), min(max(y, 1), 22)
    for y in range(24):
        for x in range(24):
            u, w = x % 12, y % 12
            slab = (x // 12, y // 12)
            tone = (c["stone_d"], c["stone"], c["stone"], c["stone_l"])[_h(*slab, salt) % 4]
            if u == 0 or w == 0:
                col = c["mortar"]
            elif u == 1 or w == 11:   # 北西側の面取りは明るく
                col = c["stone_l"] if tone != c["stone_l"] else c["stone_hl"]
            elif u == 11 or w == 1:   # 南東側は影
                col = c["stone_d"] if tone != c["stone_d"] else c["mortar"]
            else:
                col = tone
                if _h(x, y, salt + 3) % 23 == 0:
                    col = c["stone_l"]
                if _h(x, y, salt + 5) % 31 == 0:
                    col = c["stone_d"]
            chip = (u in (1, 10) and w in (2, 9)) and _h(x, y, salt + 9) % 5 == 0   # 角の欠け
            if (x, y) in crack:
                col = c["amethyst"] if alt else c["mortar"]
                if alt and _h(x, y, salt + 17) % 3 == 0:
                    col = c["amethyst_l"]
                chip = chip or not alt                         # 通常床のひびは窪ませる
            if chip:
                v[x, y, 11] = 0
                v[x, y, 10] = c["mortar"] if not alt else c["amethyst_d"]
            else:
                v[x, y, 11] = col


def demon_floor(c, alt=False):
    v = _grid(24, 24, 12)
    _flagstone_top(v, c, 3 if alt else 1, alt)
    return v


def _carpet_name(x, y):
    """絨毯の x 方向の縞。0..1 を繰り返す菱形模様（y 方向 12 周期）。"""
    if x < 2 or x >= 22:
        return None
    if x in (2, 21):
        return "gold"
    if x in (3, 20):
        return "crimson_d"
    if x in (5, 18):
        return "gold_d" if (y % 4) < 3 else "crimson_d"   # 金の連珠
    if x in (4, 19):
        return "crimson"
    d = abs(x - 11.5) + abs((y % 12) - 5.5) * 1.2
    if 4.2 <= d < 5.4:
        return "gold_d"
    if d < 2.4:
        return "crimson_l"
    return "crimson_d" if (x + y) % 6 == 0 else "crimson"


def carpet_runner(c, crest=False):
    v = _grid(24, 24, 12)
    _flagstone_top(v, c, 1, False)
    for y in range(24):
        for x in range(24):
            name = _carpet_name(x, y)
            if name:
                v[x, y, 11] = c[name]
    if crest:
        half = ("g.......", "gg...g..", "ggg..ggg", ".ggg.ggg", "..gggg.g",
                "...ggggg", "....gggg", "....gg..", ".....ggg", "......gg", ".......g")
        for r, row in enumerate(half):
            for col, ch in enumerate(row):
                if ch == "g":
                    for x in (4 + col, 19 - col):
                        v[x, 6 + r, 11] = c["gold_l"] if col > 5 else c["gold"]
    return v


# ------------------------------------------------------------------ 溶岩
def _crust_field(salt=7):
    """周期的な Voronoi（3x3 セル、タイル24で繋がる）。戻り値は各画素の (最近距離, 次点距離との差)。"""
    pts = []
    for cy in range(3):
        for cx in range(3):
            pts.append((cx * 8 + 1 + _h(cx, cy, salt) % 6, cy * 8 + 1 + _h(cx, cy, salt + 1) % 6))
    gap = np.zeros((24, 24))
    nearest = np.zeros((24, 24))
    for y in range(24):
        for x in range(24):
            ds = sorted(math.hypot(min(abs(x - px), 24 - abs(x - px)), min(abs(y - py), 24 - abs(y - py)))
                        for px, py in pts)
            nearest[x, y], gap[x, y] = ds[0], ds[1] - ds[0]
    return nearest, gap


def lava_pool(c):
    v = _grid(24, 24, 12)
    _box(v, c, 0, 24, 0, 24, 0, 6, "obsidian")
    nearest, gap = _crust_field()
    for y in range(24):
        for x in range(24):
            h = _h(x // 2, y // 2, 7) % 11
            crack = gap[x, y] < 2.2
            if crack:
                col = c["lava_y"] if (gap[x, y] < 0.9 and h < 5) else c["lava_l"] if gap[x, y] < 1.5 else c["lava"]
                top = 9
            else:
                col = c["obsidian"] if h < 6 else c["mortar"] if h < 9 else c["iron"]
                if gap[x, y] < 3.2:
                    col = c["lava_d"]               # 地殻の縁は暗い赤
                top = 10                            # 地殻は溶けた部分より1段高い
            v[x, y, 6:top - 1] = c["lava_d"] if h > 5 else c["lava"]
            v[x, y, top - 1] = col
    return v


def lava_edge(c):
    """手前(y小)が石の崖、その奥が溶岩。"""
    v = lava_pool(c)
    for y in range(4):
        for x in range(24):
            for z in range(12):
                course, u = z // 4, (x + (z // 4 % 2) * 4) % 8
                col = c["mortar"] if (u == 0 or z % 4 == 0) else (c["stone_d"], c["stone"])[_h(x // 8, z // 4, 4) % 2]
                v[x, y, z] = col
    v[:, 0:3, 11] = c["stone_l"]
    v[:, 0:2, 11] = c["stone_hl"]
    v[:, 3, 8:11] = c["lava_l"]
    return v


# ------------------------------------------------------------------ 壁
def _course_block(x, z, salt=0):
    """石積みのブロック: 幅8・高6、段ごとに4ずらす。(目地か, 出っ張るか, 色名の候補, ブロック内の位置 u,w)"""
    course = z // 6
    shifted = x + (course % 2) * 4
    u, w = shifted % 8, z % 6
    block = (shifted // 8, course)
    hv = _h(block[0], block[1], salt + 21)
    return (u == 0 or w == 0), hv % 3 == 0, hv, u, w


def wall_body(c):
    v = _grid(24, 24, WALL_H)
    for z in range(WALL_H):
        for x in range(24):
            mortar, prot, hv, u, w = _course_block(x, z)
            tone = (c["stone"], c["stone_d"], c["stone"], c["stone_l"])[hv % 4]
            if w == 5 and not mortar:
                tone = c["stone_l"] if tone != c["stone_l"] else c["stone_hl"]
            elif w == 1:
                tone = c["stone_d"] if tone != c["stone_d"] else c["mortar"]
            if u == 7 and not mortar:
                tone = c["stone_d"]
            if _h(x, z, 31) % 17 == 0 and not mortar:
                tone = c["stone_d"]                      # 風化の斑
            y_face = 9 if mortar else (7 if prot else 8)
            v[x, y_face:16, z] = c["stone_d"]
            v[x, y_face, z] = c["mortar"] if mortar else tone
            if y_face < 8 and not mortar:
                v[x, y_face + 1:9, z] = tone
            v[x, 15, z] = tone if not mortar else c["mortar"]
    # 基礎（張り出し）と軒蛇腹
    for x in range(24):
        for z in range(4):
            col = c["stone_hl"] if z == 3 else c["mortar"] if (x % 8 == 0 or z == 0) else c["stone_l"]
            v[x, 6:16, z] = c["stone_l"]
            v[x, 6, z] = col
    for x in range(24):
        v[x, 6:16, 44] = c["stone_d"]                    # 蛇腹の下の影
        for z in range(45, WALL_H):
            col = c["stone_hl"] if z >= WALL_H - 1 else c["mortar"] if x % 8 == 0 else c["stone_l"]
            v[x, 5:17, z] = c["stone_l"]
            v[x, 5, z] = col
    return v


def _trim_ring(v, c, spring, apex, half, base, y0, y1, color, width=2):
    """アーチの縁（幅 width のリング）を y0..y1 の厚みで手前へ張り出す。"""
    for z in range(base, apex + width):
        for x in range(24):
            outer = _inside_arch(x, z, spring, apex, half, base, grow=width)
            inner = _inside_arch(x, z, spring, apex, half, base)
            if outer and not inner:
                v[x, y0:y1, z] = c[color]


def _carve(v, spring, apex, half, base):
    for z in range(base, apex):
        for x in range(24):
            if _inside_arch(x, z, spring, apex, half, base):
                v[x, :, z] = 0


def _keystone(v, c, spring, apex, half):
    for dz in range(5):
        for dx in range(-2, 3):
            if abs(dx) <= 2 - dz // 3:
                v[12 + dx - (1 if dx >= 0 else 0), 5:8, apex + dz - 1] = c["gold_d"] if dz == 2 else c["stone_hl"]


def wall_plain(c):
    v = wall_body(c)
    spring, apex, half, base = 30, 42, 8, 8
    for z in range(base, apex):          # 盲アーチの内側は一段奥まった羽目板
        for x in range(24):
            if _inside_arch(x, z, spring, apex, half, base):
                v[x, 7:10, z] = 0
                v[x, 10, z] = c["stone_d"] if (x + z) % 7 else c["mortar"]
    _trim_ring(v, c, spring, apex, half, base, 6, 8, "stone_hl", width=2)
    for z in range(base, spring):         # 羽目板の縦の目地
        v[11:13, 9:11, z] = c["mortar"]
    return v


def wall_window(c):
    v = wall_body(c)
    spring, apex, half, base = 26, 42, 5, 17
    _carve(v, spring, apex, half, base)
    for z in range(base, apex):
        for x in range(24):
            if _inside_arch(x, z, spring, apex, half, base):
                tone = (c["amethyst"], c["glass"], c["amethyst_d"], c["amethyst"])[_h(x // 2, z // 2, 3) % 4]
                if (x + z) % 9 == 0:
                    tone = c["amethyst_l"]
                if x in (11, 12) or (z - base) % 8 == 0:
                    tone = c["iron"]                      # 鉄の桟
                v[x, 10:12, z] = c[("iron" if tone == c["iron"] else "amethyst_d")] if False else tone
                v[x, 8:10, z] = c["stone_hl"] if abs(x - 11.5) > arch_half(min(z, apex - 1), spring, apex, half) - 1.5 else 0
    for z in range(34, 40):               # 上部の円窓（トレサリー）
        for x in range(24):
            if math.hypot(x - 11.5, z - 37) <= 2.4 and _inside_arch(x, z, spring, apex, half, base):
                v[x, 10:12, z] = c["iron"] if math.hypot(x - 11.5, z - 37) > 1.4 else c["amethyst_l"]
    _trim_ring(v, c, spring, apex, half, base - 1, 6, 8, "stone_hl", width=2)
    _keystone(v, c, spring, apex, half)
    v[4:20, 4:8, 14:16] = c["stone_hl"]                   # 窓台
    v[5:19, 4:8, 12:14] = c["stone_l"]                    # 窓台の下の受け
    v[4:20, 4, 15] = c["stone_l"]
    return v


def wall_arch_lava(c):
    v = wall_body(c)
    spring, apex, half, base = 22, 38, 7, 3
    _carve(v, spring, apex, half, base)
    for z in range(base, apex):           # 奥の溶岩の景色
        for x in range(24):
            if _inside_arch(x, z, spring, apex, half, base):
                hv = _h(x, z, 5) % 9
                glow = "lava_y" if (z < 9 and hv < 4) else "lava_l" if z < 15 else "lava" if z < 25 else "lava_d"
                if z > 28 and hv % 3:
                    glow = "lava_d"
                v[x, 13:16, z] = c[glow]
    for cx, hgt in ((7, 11), (14, 13), (18, 8)):          # 溶岩の向こうの岩山の影（ぎざぎざ）
        for k in range(hgt):
            w = max(0, (hgt - k) // 3) + (1 if _h(cx, k, 2) % 3 == 0 else 0)
            for x in range(cx - w, cx + w + 1):
                if 0 <= x < 24 and _inside_arch(x, 3 + k, spring, apex, half, base):
                    v[x, 12:14, 3 + k] = c["obsidian"]
    _trim_ring(v, c, spring, apex, half, 0, 6, 8, "stone_hl", width=2)
    _keystone(v, c, spring, apex, half)
    v[4:20, 5:8, 0:3] = c["stone_hl"]                     # 敷居
    v[6:18, 8:13, 0:2] = c["stone_l"]
    return v


def wall_arch_open(c):
    v = wall_body(c)
    spring, apex, half = 20, 36, 6
    _carve(v, spring, apex, half, 0)
    _trim_ring(v, c, spring, apex, half, 0, 6, 8, "stone_hl", width=2)
    _keystone(v, c, spring, apex, half)
    return v


def wall_junction(c):
    v = wall_body(c)
    return np.maximum(v, v.transpose(1, 0, 2))


# ------------------------------------------------------------------ 柱
def pillar(c):
    v = _grid(24, 24, WALL_H)
    cx = cy = 11.5
    for z in range(WALL_H):
        for x in range(24):
            for y in range(24):
                dx, dy = x - cx, y - cy
                r, a = math.hypot(dx, dy), math.atan2(dy, dx)
                if z < 4:
                    inside = max(abs(dx), abs(dy)) <= 8.5
                    col = c["stone_hl"] if z == 3 else c["stone_l"]
                elif z < 7:
                    inside = max(abs(dx), abs(dy)) <= 7 - (z - 4) * 0.5
                    col = c["stone_hl"] if z == 6 else c["stone_l"]
                elif z < 40:
                    radius = 6.2 + 0.9 * math.cos(8 * a)           # 8 本の溝
                    inside = r <= radius
                    lit = math.cos(a - 0.8)
                    col = c["stone_l"] if lit > 0.45 else c["stone"] if lit > -0.35 else c["stone_d"]
                    if abs(math.cos(8 * a) - 1) < 0.18:
                        col = c["stone_hl"] if lit > 0 else c["stone_l"]    # 稜線
                    if z in (7, 8) or z in (38, 39):
                        inside = r <= radius + 0.8
                        col = c["gold_d"] if z in (8, 38) else c["stone_hl"]
                elif z < 45:
                    inside = max(abs(dx), abs(dy)) <= 6.5 + (z - 39) * 0.55
                    col = c["stone_hl"] if (z - 39) % 2 == 0 else c["stone_l"]
                    if (z - 39) == 5:
                        col = c["gold"]
                else:
                    inside = max(abs(dx), abs(dy)) <= 9.5
                    col = c["stone_hl"] if z == WALL_H - 1 else c["gold_d"] if z == 46 else c["stone_l"]
                if inside:
                    v[x, y, z] = col
    return v


# ------------------------------------------------------------------ 炎・燭台・水晶・旗・松明
def _flame(v, c, cx, cy, z0, r, h, sway=1.0):
    """揺らぐ炎。中心ほど明るい（ember→flame→lava_l）。"""
    for k in range(h):
        t = k / max(1, h - 1)
        radius = r * math.sqrt(max(0.0, 1 - t ** 1.6))
        ox, oy = sway * math.sin(k * 0.8) * t, sway * math.cos(k * 0.6) * t * 0.7
        for x in range(int(cx - r - 2), int(cx + r + 3)):
            for y in range(int(cy - r - 2), int(cy + r + 3)):
                d = math.hypot(x - cx - ox, y - cy - oy)
                if d <= radius + 0.3 and 0 <= x < v.shape[0] and 0 <= y < v.shape[1] and z0 + k < v.shape[2]:
                    rel = d / max(radius, 0.1)
                    v[x, y, z0 + k] = (c["lava_l"] if k < 3 else c["ember"] if (t > 0.7 or rel < 0.3) else c["flame"])


def brazier_pedestal(c):
    v = _grid(24, 24, 40)
    cx = cy = 11.5
    for z in range(23):
        for x in range(24):
            for y in range(24):
                dx, dy = x - cx, y - cy
                if z < 3:
                    ok, col = max(abs(dx), abs(dy)) <= 7.5, c["stone_l"] if z == 2 else c["stone_d"]
                elif z < 15:
                    half = 5.5 - (z - 3) * 0.08
                    ok = max(abs(dx), abs(dy)) <= half
                    col = c["stone_d"] if abs(dx) > abs(dy) else c["stone"]
                    if z in (8, 9):
                        col = c["gold_d"]
                    if abs(abs(dx) - abs(dy)) < 0.7:
                        col = c["stone_l"]
                elif z < 17:
                    ok, col = math.hypot(dx, dy) <= 7.5, c["gold"]
                else:
                    radius = 6.0 + 2.0 * math.sin(math.pi * (z - 17) / 12.0)
                    r = math.hypot(dx, dy)
                    ok = r <= radius and not (z >= 21 and r < radius - 1.8)
                    col = c["iron"]
                    if z >= 21:
                        col = c["gold"] if z == 22 else c["gold_d"]
                if ok:
                    v[x, y, z] = col
    for x in range(24):                                   # 熾火
        for y in range(24):
            if math.hypot(x - cx, y - cy) < 5.6:
                v[x, y, 21] = c["lava"] if _h(x, y, 2) % 3 else c["lava_l"]
    _flame(v, c, cx, cy, 22, 5.0, 17)
    return v


def _crystal(v, c, cx, cy, r, h, z0, lean=(0.0, 0.0), sides=6):
    for k in range(h):
        t = k / h
        radius = r if t < 0.62 else max(0.0, r * (1 - (t - 0.62) / 0.38))
        ox, oy = lean[0] * k, lean[1] * k
        for x in range(int(cx - r - 2), int(cx + r + 3)):
            for y in range(int(cy - r - 2), int(cy + r + 3)):
                dx, dy = x - cx - ox, y - cy - oy
                a = math.atan2(dy, dx)
                poly = math.hypot(dx, dy) * math.cos((a % (2 * math.pi / sides)) - math.pi / sides) <= radius * 0.92
                if poly and 0 <= x < v.shape[0] and 0 <= y < v.shape[1] and z0 + k < v.shape[2]:
                    facet = int((a % (2 * math.pi)) / (2 * math.pi / sides))
                    shade = ("amethyst_l", "amethyst", "amethyst_d", "amethyst_d", "amethyst", "amethyst_l")[facet]
                    v[x, y, z0 + k] = c["amethyst_l"] if t > 0.88 else c[shade]


def crystal_cluster(c):
    v = _grid(24, 24, 32)
    for x in range(24):
        for y in range(24):
            d = math.hypot(x - 11.5, y - 11.5) + (_h(x, y, 3) % 3) * 0.6
            if d < 8.5:
                v[x, y, 0:3 + int(max(0, 8.5 - d) / 3)] = c["stone_d"] if _h(x, y, 1) % 3 else c["stone"]
    for cx, cy, r, h, lean in ((12, 12, 3, 24, (0, 0)), (7.5, 10, 2, 16, (-0.12, 0.0)), (16, 11, 2, 18, (0.1, 0.03)),
                               (11, 16, 2, 13, (0.0, 0.1)), (14.5, 7.5, 2, 11, (0.05, -0.1)), (9, 14.5, 1, 9, (-0.1, 0.1))):
        _crystal(v, c, cx, cy, r, h, 3, lean)
    return v


def banner(c):
    v = _grid(24, 24, 44)
    v[3:21, 5:9, 40:42] = c["gold"]                       # 横棒
    for x in (2, 21):
        v[x, 5:9, 38:44] = c["gold_l"]
    for z in range(8, 40):
        for x in range(5, 19):
            tail = abs(x - 11.5)
            if z < 8 + int(7 - tail * 1.1) and tail < 6.5:
                continue                                   # 燕尾の切れ込み
            fold = math.sin(x * 0.95) * 0.7
            y0 = 6 + (1 if fold > 0.2 else 0)
            border = x in (5, 18) or z >= 38 or (z < 11 and x in (6, 17))
            col = c["gold"] if border else (c["crimson_l"] if fold > 0.4 else c["crimson_d"] if fold < -0.4 else c["crimson"])
            v[x, y0:y0 + 2, z] = col
    emblem = ("g..gg..g", "gg.gg.gg", ".gggggg.", "..gggg..", "..g..g..", "...gg...")
    for r, row in enumerate(emblem):
        for col, ch in enumerate(row):
            if ch == "g":
                v[8 + col, 5, 24 + (5 - r) * 2:26 + (5 - r) * 2] = c["gold_l"]
    for x in (7, 11, 16):                                  # 房飾り
        v[x, 6:8, 6:8] = c["gold_d"]
    return v


def wall_torch(c):
    v = _grid(24, 24, 36)
    v[10:14, 7, 4:19] = c["iron"]                          # 壁に付く支え
    v[11:13, 4:8, 11:13] = c["gold_d"]
    for k in range(5):                                      # 渦巻きの腕
        v[10:14, 3 + (k % 2), 4 + k * 2] = c["iron"]
    for z in range(13, 18):
        radius = 3.5 + (z - 13) * 0.5
        for x in range(24):
            for y in range(24):
                d = math.hypot(x - 11.5, y - 5.5)
                if d <= radius and not (z >= 16 and d < radius - 1.5):
                    v[x, y, z] = c["gold"] if z == 17 else c["iron"]
    for x in range(24):
        for y in range(24):
            if math.hypot(x - 11.5, y - 5.5) < 4:
                v[x, y, 16] = c["lava"]
    _flame(v, c, 11.5, 5.5, 17, 3.6, 15, sway=0.8)
    return v


def balustrade(c):
    v = _grid(24, 24, 14)
    for x in range(24):
        for z in range(3):                                  # 台座
            v[x, 9:15, z] = c["stone_l"] if z else c["stone_d"]
        v[x, 8:16, 3] = c["stone_hl"] if x % 8 else c["stone_l"]
        for z in range(11, 14):                             # 手すり（面取り）
            v[x, 9:15, z] = c["stone_l"]
        v[x, 8:16, 13] = c["stone_hl"]
        v[x, 8, 12] = c["stone_hl"]
    for x0 in range(2, 24, 4):                              # 旋盤で挽いた親柱の壺形
        for z in range(4, 11):
            t = (z - 4) / 6.0
            radius = 0.6 + 0.8 * math.sin(math.pi * t) ** 0.8
            for x in range(x0 - 3, x0 + 4):
                for y in range(24):
                    if 0 <= x < 24 and math.hypot(x - x0 + 0.5, y - 11.5) <= radius:
                        v[x, y, z] = c["stone_hl"] if (z in (7, 8) and x < x0) else c["stone"]
    return v
