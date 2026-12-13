"""雫型のブルースライムを 48 vox/tile で造形する。正面は -Y、上は +Z。"""

import numpy as np


TILE_VOX = 48
PALETTE = {
    "gel_deep": (18, 49, 106),
    "gel_shadow": (20, 79, 155),
    "gel_blue": (23, 115, 204),
    "gel_clear": (34, 155, 223),
    "gel_cyan": (68, 196, 237),
    "gel_light": (127, 226, 248),
    "gel_glint": (222, 254, 255),
    "core_deep": (27, 137, 196),
    "core_light": (89, 220, 231),
    "core_spark": (165, 250, 241),
    "bubble_dark": (38, 148, 212),
    "bubble_rim": (126, 233, 248),
    "eye_socket": (23, 70, 131),
    "eye_shade": (130, 197, 218),
    "eye_white": (231, 252, 255),
    "eye_iris": (43, 117, 153),
    "eye_pupil": (19, 29, 63),
    "eye_glint": (250, 255, 243),
    "lip": (36, 128, 192),
    "mouth": (27, 29, 70),
    "mouth_inner": (62, 53, 111),
    "tongue": (174, 103, 168),
}
INDEX = {name: i for i, name in enumerate(PALETTE, 1)}


def voxel_centers():
    return np.ogrid[0.5:TILE_VOX:1, 0.5:TILE_VOX:1, 0.5:TILE_VOX:1]


def _ellipsoid(points, center, radii):
    return sum(((point - middle) / radius) ** 2
               for point, middle, radius in zip(points, center, radii))


def _silhouette(points):
    x, y, z = points
    heights = (0, 3, 7, 12, 18, 24, 28, 31, 33, 35, 37, 39, 41.3)
    radii = (16.8, 19.6, 19.1, 18.2, 16.9, 15.0, 12.7, 9.1, 5.7, 4.4, 4.7, 3.7, 0.0)
    radius = np.interp(z, heights, radii)
    cx = np.interp(z, (0, 12, 24, 33, 36, 41.3), (23.7, 23.7, 24.0, 25.0, 26.8, 31.8))
    cy = np.interp(z, (0, 20, 32, 41.3), (24.1, 24.3, 25.7, 24.7))
    dx, dy = x - cx, (y - cy) / 0.89
    angle = np.arctan2(dy, dx)
    # 地面に近い層だけ、半径を角度方向へ波打たせる。
    lobes = (1.5 * np.cos(5 * angle + 0.7) + 0.7 * np.sin(3 * angle - 0.4))
    rim = radius + np.exp(-((z - 3.0) / 8.0) ** 2) * lobes
    distance = np.hypot(dx, dy)
    shape = (distance <= rim) & (z < heights[-1])
    for center, size in (
        ((10.8, 14.0, 2.8), (7.1, 5.8, 4.5)),
        ((35.5, 13.2, 2.2), (6.4, 6.0, 4.0)),
        ((37.0, 30.4, 3.1), (6.8, 6.3, 5.2)),
        ((17.4, 35.5, 2.7), (7.6, 6.0, 4.2)),
    ):
        shape |= _ellipsoid(points, center, size) <= 1
    return shape, dx, dy, radius


def _paint_gel(grid, points, shape, dx, dy, radius, colors):
    x, y, z = points
    distance = np.maximum(np.hypot(dx, dy), 1)
    diffuse = (-0.43 * dx - 0.36 * dy) / distance + 0.58 * z / 41
    # 裾の濃い溜まりと、内部を回り込む明るい色の帯。
    bounce = 0.37 * np.exp(-((z - 11.5 - 2.7 * dx / 19) / 4.0) ** 2)
    shadow = 0.40 * np.exp(-z / 5.0)
    band = np.digitize(diffuse + bounce - shadow, (-0.48, -0.08, 0.25, 0.58, 0.89))
    tones = ("gel_deep", "gel_shadow", "gel_blue", "gel_clear", "gel_cyan", "gel_light")
    grid[shape] = np.array([colors[tone] for tone in tones], dtype=np.uint8)[band[shape]]

    # 反射を輪郭に沿う弧で描き、白を面の中央の細い部分に留める。
    arc_height = 31.8 - 0.105 * (x - 22.0) ** 2
    shine = _ellipsoid((x, z - arc_height, y), (20.0, 0.0, 18.0), (7.0, 1.9, 9.5))
    near_skin = distance > radius - 3.3
    grid[shape & near_skin & (shine < 1)] = colors["gel_light"]
    grid[shape & near_skin & (shine < 0.47)] = colors["gel_glint"]
    tip_shine = _ellipsoid(points, (28.6, 23.3, 38.9), (2.8, 4.0, 1.7))
    grid[shape & (tip_shine < 1)] = colors["gel_light"]
    rim_spot = _ellipsoid(points, (32.4, 34.3, 23), (4.2, 2.8, 3.0))
    grid[shape & (rim_spot < 1)] = colors["gel_light"]
    grid[shape & (rim_spot < 0.30)] = colors["gel_glint"]


def _paint_suspended_details(grid, points, shape, colors):
    x, y, z = points
    # 不透明パレットでも奥に見えるよう、コアの外側ほど地色へ寄せる。
    u, v = x - 24.8, z - 10.8
    core = np.abs(u + 0.29 * v) / 6.9 + np.abs(v - 0.17 * u) / 5.1
    front = shape & (y < 18)
    grid[front & (core < 1.25)] = colors["core_deep"]
    grid[front & (core < 0.80)] = colors["core_light"]
    grid[front & (core < 0.37) & (u + v > 0)] = colors["core_spark"]
    for center, size in (
        ((13.3, 9.7, 13.0), (2.7, 4.7, 2.7)),
        ((33.8, 11.9, 15.9), (2.6, 4.4, 2.8)),
        ((37.4, 16.7, 11.3), (2.0, 3.5, 2.0)),
        ((38.3, 26.9, 15.0), (3.4, 2.7, 2.6)),
        ((12.4, 34.0, 17.8), (4.2, 3.8, 3.3)),
        ((23.8, 37.0, 13.0), (2.9, 5.1, 2.4)),
    ):
        bubble = _ellipsoid(points, center, size)
        grid[shape & (bubble < 1)] = colors["bubble_dark"]
        grid[shape & (bubble < 1) & (bubble > 0.40) & (z >= center[2])] = colors["bubble_rim"]


def _sculpt_face(grid, points, colors):
    x, y, z = points
    # 浅い眼窩に白目と瞳を重ねる。ツヤは眼球表面の色だけを変える。
    for side in (-1, 1):
        xx = 24 + side * 6.35
        depth = 14.1 + 0.1 * side
        socket = _ellipsoid(points, (xx, depth + 1.1, 25.4), (4.2, 3.3, 4.6))
        white = _ellipsoid(points, (xx, depth, 25.5), (3.7, 3.0, 4.1))
        iris = _ellipsoid(points, (xx - 0.28, depth - 1.55, 25.35), (2.7, 1.95, 3.3))
        pupil = _ellipsoid(points, (xx - 0.44, depth - 2.02, 25.45), (2.05, 1.75, 2.65))
        glint = ((x - xx + 1.10) / 1.14) ** 2 + ((z - 26.4) / 1.05) ** 2 < 1
        grid[socket <= 1] = colors["gel_blue"]
        grid[(socket <= 1) & (z < 24)] = colors["eye_socket"]
        grid[white <= 1] = colors["eye_shade"]
        grid[(white <= 1) & (z > 23.1)] = colors["eye_white"]
        grid[iris <= 1] = colors["eye_iris"]
        grid[pupil <= 1] = colors["eye_pupil"]
        grid[glint & (pupil <= 1) & (y < depth - 2)] = colors["eye_glint"]

    # 口を手前から掘り、奥の内壁と下側の舌を別色で描く。
    smile_z = 19.2 + 0.044 * (x - 24.0) ** 2
    muzzle = _ellipsoid((x, y, z - smile_z), (24.0, 11.6, 0), (7.4, 4.3, 3.4))
    cavity = _ellipsoid((x, y, z - smile_z), (24.0, 7.5, 0), (6.1, 5.8, 2.45))
    grid[muzzle <= 1] = colors["lip"]
    grid[(muzzle <= 0.8) & (y < 12)] = colors["mouth_inner"]
    grid[(cavity > 1) & (cavity < 1.8) & (muzzle < 0.9) & (y >= 10)] = colors["mouth"]
    grid[cavity <= 1] = 0
    tongue = _ellipsoid(points, (24.2, 11.1, 17.7), (3.2, 2.6, 1.3))
    grid[(tongue <= 1) & (muzzle <= 1)] = colors["tongue"]


def build_slime(colors, *, scale=(1.0, 1.0, 1.0), tip_shear: float = 0.0) -> np.ndarray:
    """パレット番号辞書から、1 タイルに収まる着色済みボクセル配列を作る。

    scale=(幅, 奥行き, 高さ) と tip_shear（頂部の横ずれ, vox）は R11 の形状バリエーション用。
    既定値は従来の出力と完全に同一（SHA 固定テストあり）。座標を逆写像して全ての造形・着色を追従させる。
    """
    points = voxel_centers()
    if tuple(scale) != (1.0, 1.0, 1.0) or tip_shear:
        x, y, z = points
        zz = z / scale[2]
        points = ((x - 24.0) / scale[0] + 24.0 - tip_shear * (zz / 41.3) ** 2,
                  (y - 24.0) / scale[1] + 24.0, zz)
    shape, dx, dy, radius = _silhouette(points)
    grid = np.zeros(shape.shape, dtype=np.uint8)
    _paint_gel(grid, points, shape, dx, dy, radius, colors)
    _paint_suspended_details(grid, points, shape, colors)
    _sculpt_face(grid, points, colors)
    top = np.flatnonzero(grid.any(axis=(0, 1)))[-1] + 1
    return grid[:, :, :top].copy()
