"""切妻屋根の建物を数式で3Dボクセルに直接積む（石の基礎・漆喰壁・木組み・扉・窓・瓦屋根・煙突）。

壁・屋根・窓のような直線的な形は、手打ち4面図より数式のほうが細密にでき、寸法も揃う。
座標: x=幅, y=奥行き（手前が y=0）, z=高さ。棟は x 方向。
"""
from dataclasses import dataclass
from typing import Tuple

import numpy as np


@dataclass(frozen=True)
class BuildingColors:
    """パレット番号（1始まり）。"""
    plaster: int
    plaster_d: int
    timber: int
    door: int
    glass: int
    lit: int
    stone: int
    stone_l: int
    stone_d: int
    roof: int
    roof_l: int
    iron: int


@dataclass(frozen=True)
class BuildingSpec:
    width: int                  # x 方向のボクセル数（屋根の張り出しを含む）
    depth: int                  # y 方向
    wall_h: int                 # 壁の高さ
    pitch: float = 0.9          # 屋根勾配（水平1あたりの上昇）
    overhang: int = 3           # 屋根が壁から張り出す量
    plinth_h: int = 4           # 石の基礎の高さ
    door_w: int = 9
    door_h: int = 17
    door_face: str = "front"    # front=長辺側 / left=妻面（棟の端）
    door_x: int = 0             # 扉の中心（面に沿った位置。0 なら中央）
    windows: Tuple = ()         # (面 front/back/left/right, 面に沿った中心位置, 中心z)
    lit: Tuple = ()             # 灯りの点いた窓の番号
    chimney: bool = False
    chimney_x: int = 0          # 0 なら幅の 68% 位置
    half_timber: bool = True
    roof_thickness: int = 3


def _h(x, y, z, seed=0):
    v = (x * 73856093) ^ (y * 19349663) ^ (z * 83492791) ^ (seed * 2654435761)
    return ((v ^ (v >> 13)) * 1274126177) & 0xFFFF


def build_gable_building(spec: BuildingSpec, c: BuildingColors, seed: int = 11) -> np.ndarray:
    W, D, ov = spec.width, spec.depth, spec.overhang
    wx0, wx1, wy0, wy1 = ov, W - ov, ov, D - ov
    cy = (D - 1) / 2
    t = spec.roof_thickness
    rise = lambda y: int(round(spec.pitch * (D / 2 - abs(y - cy))))
    ridge_rise = max(rise(y) for y in range(D))
    chim_x = spec.chimney_x or int(W * 0.68)
    chim_top = spec.wall_h + ridge_rise + 7
    H = max(spec.wall_h + ridge_rise + 1, chim_top + 1 if spec.chimney else 0)
    g = np.zeros((W, D, H), dtype=np.uint8)

    # --- 壁と妻壁（屋根の下まで中実）
    for x in range(wx0, wx1):
        for y in range(wy0, wy1):
            bottom = max(spec.wall_h, spec.wall_h + rise(y) - t + 1)
            g[x, y, :bottom] = c.plaster
            face = ("front" if y == wy0 else "back" if y == wy1 - 1 else "left" if x == wx0
                    else "right" if x == wx1 - 1 else None)
            if face:
                for z in range(bottom):
                    g[x, y, z] = _wall_color(spec, c, seed, face, x, y, z, bottom, wx0, wx1, wy0, wy1)

    # --- 屋根（厚み t の殻）。段ごとに明るい縁を付けて瓦の段を表現
    for x in range(W):
        for y in range(D):
            top = spec.wall_h + rise(y)
            r = int(abs(y - cy))
            for z in range(max(0, top - t + 1), top + 1):
                g[x, y, z] = c.roof
            lip = (r % 3 == 0) or _h(x, y, 7, seed) % 13 == 0
            ridge = abs(y - cy) < 1.5
            rim = x in (0, W - 1) or x in (1, W - 2) and r % 3 == 0
            g[x, y, top] = c.roof_l if (lip or ridge or rim) else c.roof

    # --- 扉。板目、枠、石の踏み段
    plane, out, axis = _plane(spec.door_face, wx0, wx1, wy0, wy1)
    mid = (W if axis == "x" else D) // 2
    dx = spec.door_x or mid
    u0, u1 = dx - spec.door_w // 2, dx - spec.door_w // 2 + spec.door_w

    def put(u, z, depth, color):
        p = plane + out * depth
        if axis == "x":
            g[u, p, z] = color
        else:
            g[p, u, z] = color

    for u in range(u0, u1):
        for z in range(spec.door_h):
            put(u, z, 0, c.timber if (u - u0) % 3 == 0 else c.door)
    for z in range(spec.door_h + 2):
        for u in (u0 - 2, u0 - 1, u1, u1 + 1):
            put(u, z, 1, c.timber)
    for u in range(u0 - 2, u1 + 2):
        for z in (spec.door_h, spec.door_h + 1):
            put(u, z, 1, c.timber)
    for u in range(u0 - 3, u1 + 3):
        for depth in (1, 2):
            for z in range(2):
                put(u, z, depth, c.stone_l if z == 1 else c.stone)

    # --- 窓
    for i, (face, uc, zc, *size) in enumerate(spec.windows):
        _window(g, c, face, uc, zc, i in spec.lit, wx0, wx1, wy0, wy1, *(size or (8, 10)))

    # --- 煙突（棟をまたぐ）
    if spec.chimney:
        for x in range(chim_x - 3, chim_x + 4):
            for y in range(int(cy) - 3, int(cy) + 4):
                for z in range(spec.wall_h, chim_top):
                    g[x, y, z] = c.stone_d if x > chim_x else c.stone
        for x in range(chim_x - 4, chim_x + 5):
            for y in range(int(cy) - 4, int(cy) + 5):
                g[x, y, chim_top] = c.stone_l
        g[chim_x - 1:chim_x + 2, int(cy) - 1:int(cy) + 2, chim_top] = c.iron
    return g


def _wall_color(spec, c, seed, face, x, y, z, bottom, wx0, wx1, wy0, wy1):
    u = x if face in ("front", "back") else y
    u_start, u_end = (wx0, wx1) if face in ("front", "back") else (wy0, wy1)
    rel, length = u - u_start, u_end - u_start
    if z < spec.plinth_h:  # 石の基礎: 段ごとにずらした石積み
        course = z // 2
        shifted = rel + (course % 2) * 3
        if shifted % 6 == 0:
            return c.stone_d
        return (c.stone, c.stone_l, c.stone_d)[_h(shifted // 6, course, ord(face[0]), seed) % 3]
    if spec.half_timber:
        posts = rel < 3 or rel >= length - 3
        n = max(1, int(round(length / 24)))
        posts |= any(abs(rel - k * length / n) < 1.5 for k in range(1, n))
        floor = spec.wall_h // 2
        beams = (spec.plinth_h <= z < spec.plinth_h + 3) or (floor - 1 <= z < floor + 2) or (spec.wall_h - 3 <= z < spec.wall_h)
        if posts or (beams and z < spec.wall_h) or (beams and z < bottom and face in ("front", "back")):
            return c.timber
    if z >= bottom - 3 or z < spec.plinth_h + 3 or _h(x, y, z, seed) % 11 == 0:
        return c.plaster_d  # 軒下の影・地面際の汚れ・漆喰のむら
    return c.plaster


def _plane(face, wx0, wx1, wy0, wy1):
    """面名 -> (外壁面の座標, 外向き符号, 面に沿った軸)。"""
    if face == "front":
        return wy0, -1, "x"
    if face == "back":
        return wy1 - 1, 1, "x"
    if face == "left":
        return wx0, -1, "y"
    return wx1 - 1, 1, "y"


def _window(g, c, face, uc, zc, lit, wx0, wx1, wy0, wy1, w=8, h=10):
    plane, out, axis = _plane(face, wx0, wx1, wy0, wy1)
    u0, u1, z0, z1 = uc - w // 2, uc - w // 2 + w, zc - h // 2, zc - h // 2 + h

    def put(u, z, depth, color):
        p = plane + out * depth
        if axis == "x":
            g[u, p, z] = color
        else:
            g[p, u, z] = color

    for u in range(u0, u1):
        for z in range(z0, z1):
            put(u, z, 0, c.timber if (u == uc or z == zc) else (c.lit if lit else c.glass))
    for u in range(u0, u1):
        for z in range(z0, z1):
            if u in (u0, u1 - 1) or z in (z0, z1 - 1):
                put(u, z, 1, c.timber)
    for u in range(u0 - 1, u1 + 1):
        put(u, z0 - 1, 1, c.stone_l)
