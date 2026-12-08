"""魔王城のドラゴンを数式で造形する。座標は [x, y, z]、正面は -y。"""

from itertools import pairwise

import numpy as np

if __package__:
    from .procedural_statues import _largest_component
else:
    from procedural_statues import _largest_component


TILE_VOX = 96
DRAGON_COLORS = {
    "scale_d": (22, 39, 46), "scale_m": (35, 67, 71), "scale_l": (58, 102, 99),
    "scale_h": (89, 140, 127), "scute_d": (32, 49, 55), "scute_m": (49, 81, 82),
    "scute_l": (78, 122, 112), "scute_h": (110, 157, 135),
    "belly_d": (109, 73, 56), "belly_m": (158, 115, 77), "belly_l": (210, 163, 104),
    "membrane_d": (75, 29, 48), "membrane_m": (128, 46, 64), "membrane_l": (181, 70, 78),
    "horn_d": (69, 48, 48), "horn_m": (132, 93, 64), "horn_l": (199, 149, 91),
    "mouth": (47, 15, 32), "tongue_d": (116, 31, 54), "tongue_l": (207, 79, 96),
}

AIR, SCALE, SCUTE, BELLY, MEMBRANE, HORN, BONE, MOUTH, TONGUE, EYE, DARK, GLINT = range(12)
TONES = {
    SCALE: ("scale_d", "scale_m", "scale_l", "scale_h"),
    SCUTE: ("scute_d", "scute_m", "scute_l", "scute_h"),
    BELLY: ("belly_d", "belly_m", "belly_l"),
    MEMBRANE: ("membrane_d", "membrane_m", "membrane_l"),
    HORN: ("horn_d", "horn_m", "horn_l"),
    BONE: ("bone_d", "bone", "bone_l"),
    MOUTH: ("mouth",), TONGUE: ("tongue_d", "tongue_l"),
    EYE: ("eye",), DARK: ("obsidian",), GLINT: ("lava_y",),
}


class _Sculpture:
    def __init__(self):
        size = 2 * TILE_VOX
        # y の手前は顎・牙・眼を保つ。胴から尾の奥行きだけ刻みを粗くする。
        fine = np.arange(0, size + 1, 2)
        depth = np.concatenate((np.arange(0, 66, 2), np.arange(66, size + 1, 3)))
        self.edges = (fine, depth, fine)
        self.centers = tuple((edge[:-1] + edge[1:]).astype(np.float32) * 0.5 for edge in self.edges)
        self.material = np.zeros(tuple(map(len, self.centers)), dtype=np.uint8)
        self.relief = np.zeros(self.material.shape, dtype=np.int8)

    def _region(self, low, high):
        bounds = tuple(slice(axis.searchsorted(lo), axis.searchsorted(hi, side="right"))
                       for axis, lo, hi in zip(self.centers, low, high))
        points = np.ix_(*(axis[bound] for axis, bound in zip(self.centers, bounds)))
        return bounds, points

    def _stamp(self, bounds, mask, material, relief=0):
        self.material[bounds][mask] = material
        self.relief[bounds][mask] = relief if np.isscalar(relief) else relief[mask]

    def ellipsoid(self, center, radii, material):
        center, radii = np.asarray(center), np.asarray(radii)
        bounds, points = self._region(center - radii, center + radii)
        distance = sum(((p - c) / r) ** 2 for p, c, r in zip(points, center, radii))
        self._stamp(bounds, distance <= 1, material)

    def capsule(self, start, end, r0, r1, material, stretch=(1, 1, 1)):
        start, end, stretch = (np.asarray(v, dtype=np.float32) for v in (start, end, stretch))
        padding = max(r0, r1) * stretch
        bounds, points = self._region(np.minimum(start, end) - padding, np.maximum(start, end) + padding)
        direction = (end - start) / stretch
        local = tuple((p - a) / s for p, a, s in zip(points, start, stretch))
        t = np.clip(sum(p * d for p, d in zip(local, direction)) / (direction @ direction), 0, 1)
        distance = sum((p - t * d) ** 2 for p, d in zip(local, direction))
        radius = r0 + (r1 - r0) * t
        self._stamp(bounds, distance <= radius ** 2, material)

    def sweep(self, knots, material, stretch=(1, 1, 1)):
        """Catmull–Rom 曲線に沿って半径可変のカプセルを重ねる。"""
        points = np.asarray(knots, dtype=np.float32)
        padded = np.vstack((points[0], points, points[-1]))
        samples = [points[0]]
        for i, (b, c) in enumerate(pairwise(points)):
            a, _, _, d = padded[i:i + 4]
            count = max(2, int(np.ceil(np.linalg.norm(c[:3] - b[:3]) / 7)))
            for t in np.linspace(0, 1, count + 1)[1:]:
                point = b + 0.5 * ((c - a) * t + (2*a - 5*b + 4*c - d) * t*t
                                   + (3*b - a - 3*c + d) * t*t*t)
                point[3] = max(0.6, point[3])
                samples.append(point)
        for a, b in pairwise(samples):
            self.capsule(a[:3], b[:3], a[3], b[3], material, stretch)

    def membrane(self, wrist, tip_a, tip_b, dip):
        """指の間に反りをつけ、自由縁を弧状に切り欠いた薄膜を張る。"""
        root, a, b = (np.asarray(v, dtype=np.float32) for v in (wrist, tip_a, tip_b))
        vertices = np.stack((root, a, b))
        bounds, points = self._region(vertices.min(axis=0) - 6, vertices.max(axis=0) + 6)
        edges = np.stack((a - root, b - root))
        basis = np.linalg.solve(edges @ edges.T, edges)
        normal = np.cross(*edges)
        normal /= np.linalg.norm(normal)
        normal *= 1 if normal[1] > 0 else -1
        offsets = tuple(p - q for p, q in zip(points, root))
        u, v = (sum(p * d for p, d in zip(offsets, axis)) for axis in basis)
        reach = u + v
        across = np.clip(v / np.maximum(reach, 0.01), 0, 1)
        arc = 4 * across * (1 - across)
        hem = 1 - dip * arc
        billow = 3.7 * arc * np.sin(np.pi * np.clip(reach, 0, 1) * 0.8)
        wrinkles = np.sin(np.pi * (4 * across + 0.65 * reach)) * arc
        depth = sum(p * d for p, d in zip(offsets, normal))
        inside = ((u >= -0.035) & (v >= -0.035) & (reach <= hem + 0.012)
                  & (np.abs(depth - billow) < 1.65))
        relief = np.where((hem - reach < 0.065) | (wrinkles < -0.51) | (reach < 0.23), -2,
                          np.where((wrinkles > 0.36) & (reach < 0.78), 2, 0))
        self._stamp(bounds, inside, MEMBRANE, relief)


def _body(s):
    s.ellipsoid((96, 99, 63), (26, 38, 29), SCALE)
    s.ellipsoid((101, 128, 54), (22, 25, 22), SCALE)
    s.ellipsoid((95, 83, 62), (26, 25, 29), SCALE)
    s.ellipsoid((96, 96, 48), (20, 34, 16), BELLY)
    s.sweep(((96, 92, 67, 21), (95, 78, 84, 19), (94, 66, 108, 16),
             (91, 54, 113, 14), (88, 44, 106, 14)), SCALE, (1.02, 0.87, 1))
    # 喉から胸へ重なる腹甲。上端を少しずつ細める。
    for x, y, z, width in ((95, 65, 48, 16), (95, 64, 56, 17), (95, 62, 64, 17),
                            (95, 59, 72, 16), (95, 55, 80, 14), (94, 50, 87, 12),
                            (92, 46, 94, 11), (90, 43, 101, 10)):
        s.ellipsoid((x, y, z), (width, 7.5, 5.0), BELLY)

    s.sweep(((103, 139, 56, 15), (119, 157, 45, 13), (144, 171, 30, 10),
             (166, 165, 21, 8), (176, 145, 19, 6), (170, 128, 23, 4.7),
             (158, 115, 32, 3.8), (161, 103, 41, 2.4)), SCALE)
    s.capsule((161, 105, 40), (168, 96, 55), 4.8, 0.8, HORN, (1.2, 1.2, 0.78))
    s.capsule((162, 102, 44), (169, 106, 51), 2.8, 0.7, HORN)


def _legs(s):
    paws = (
        ((75, 84, 63), (58, 84, 44), (61, 65, 19), (60, 43, 8), 13),
        ((116, 87, 62), (131, 71, 37), (135, 66, 19), (140, 57, 8), 12),
        ((84, 127, 52), (73, 108, 31), (65, 130, 17), (67, 128, 8), 14),
        ((116, 130, 52), (128, 116, 32), (137, 145, 17), (137, 143, 8), 15),
    )
    for shoulder, elbow, wrist, paw, muscle in paws:
        s.ellipsoid(shoulder, (muscle, 17, 18), SCALE)
        s.sweep(tuple((*p, r) for p, r in zip((shoulder, elbow, wrist, paw),
                                              (muscle, 10, 7, 7))), SCALE)
        x, y, z = paw
        s.ellipsoid(paw, (10.5, 12.5, 8.4), SCALE)
        for toe in (-1, 0, 1):
            tx, ty = x + toe * 7, y - 9 + abs(toe) * 2
            s.ellipsoid((tx, ty, 4.6), (4.6, 8, 4.8), SCUTE)
            s.capsule((tx, ty - 4, 4.8), (tx + toe * 2, ty - 13, 1.5), 3.5, 0.85, BONE)
        for dx in (-3, 4):
            s.capsule((wrist[0] + dx, wrist[1] - 3, wrist[2]),
                      (x + dx, y - 3, z + 3), 3.8, 2.4, SCUTE)


def _head(s):
    s.ellipsoid((88, 47, 108), (18, 17, 15), SCALE)
    s.capsule((88, 41, 105), (87, 16, 97), 14, 10.7, SCALE, (1.18, 1.0, 0.62))
    s.ellipsoid((87, 16, 98), (12.5, 9, 6.5), SCUTE)
    s.capsule((88, 48, 96), (87, 19, 73), 13, 10.5, SCALE, (1.05, 1, 0.56))
    s.capsule((88, 44, 91), (87, 19, 76), 10, 8.9, MOUTH, (1.08, 0.94, 0.43))
    s.capsule((88, 44, 100), (87, 19, 93), 10, 8.4, MOUTH, (1.03, 0.92, 0.30))
    s.capsule((88, 36, 85), (87, 17, 80), 5.1, 3.2, TONGUE, (1, 1, 0.44))
    s.ellipsoid((87, 14, 80), (3.7, 3.8, 1.5), TONGUE)
    for y, z in ((25, 104), (33, 108), (42, 117), (51, 121)):
        s.capsule((87, y - 4, z - 0.5), (87, y + 3, z + 1.3), 4.8, 2.0, SCUTE, (1.34, 1, 0.48))
    for side in (-1, 1):
        for y, z, size in ((17, 96, 9.8), (26, 98, 12.6), (34, 100, 7.9), (41, 101, 5.5)):
            x = 87 + side * (8.5 + (y - 17) * 0.14)
            s.capsule((x, y, z), (x - side * 1.9, y + 1.8, z - size), 2.8, 0.8, BONE)
        for y, z in ((20, 75), (28, 80), (35, 85)):
            x = 87 + side * (8.5 + (y - 20) * 0.10)
            s.capsule((x, y, z), (x - side, y - 1.2, z + 5.5), 1.9, 0.6, BONE)
        # 眼窩、発光色の虹彩、縦長の瞳孔、張り出す眉。
        s.ellipsoid((88 + side * 14, 38.5, 109), (5.0, 7.0, 5.0), DARK)
        s.ellipsoid((88 + side * 16.5, 36.6, 109), (3.3, 5.7, 3.5), EYE)
        s.ellipsoid((88 + side * 19, 35.6, 108.5), (1.15, 1.15, 2.8), DARK)
        s.ellipsoid((88 + side * 18.5, 34.8, 110), (1.35, 1.6, 1.25), GLINT)
        s.capsule((88 + side * 10.5, 29, 109), (88 + side * 18, 44, 116), 3.2, 5, SCUTE)
        s.ellipsoid((87 + side * 8.5, 11.5, 101), (2.5, 3.1, 1.8), DARK)
        s.capsule((88 + side * 12, 45, 99), (88 + side * 22, 55, 103), 5.6, 1.4, SCUTE)
        s.capsule((88 + side * 14, 49, 99), (88 + side * 23, 60, 96), 3.7, 0.65, HORN)
        s.sweep(((88 + side * 13, 52, 117, 6.3), (88 + side * 20, 58, 126, 4.9),
                 (88 + side * 24, 65, 137 + side * 3, 3.6),
                 (88 + side * 21, 73, 146 + side * 4, 2.0),
                 (88 + side * 17, 73, 149 + side * 4, 0.65)), HORN)


def _wings(s):
    wings = (
        ((79, 91, 76), (56, 103, 106), (46, 85, 131),
         ((9, 100, 154), (8, 121, 120), (25, 135, 85), (50, 135, 65), (76, 125, 65))),
        ((113, 94, 78), (136, 106, 111), (141, 86, 137),
         ((183, 105, 170), (186, 124, 135), (169, 136, 98), (145, 136, 75), (115, 126, 65))),
    )
    for root, elbow, wrist, tips in wings:
        for (a, b), dip in zip(pairwise((*tips, root)), (0.22, 0.31, 0.32, 0.29, 0.03)):
            s.membrane(wrist, a, b, dip)
        s.sweep(((*root, 10), (*elbow, 6), (*wrist, 4.8)), SCALE)
        hand = np.asarray(wrist)
        for i, tip in enumerate(tips):
            joint = hand * 0.54 + np.asarray(tip) * 0.46 + (0, 2.0 if i < 2 else 0, 2.0)
            s.capsule(wrist, joint, 4.2 - i * 0.44, 3.0 - i * 0.41, SCUTE)
            s.capsule(joint, tip, 3.1 - i * 0.41, 0.95, SCALE)
        side = 1 if wrist[0] > root[0] else -1
        x, y, z = wrist
        s.sweep(((x, y, z, 4), (x + side * 4, y - 5, z + 9, 2.7),
                 (x + side * 6, y - 9, z + 12, 0.8)), HORN)


def _armor(s):
    # 背びれと尾の棘は位置ごとに寸法と傾斜を変える。
    spines = ((89, 48, 120, 13, 6), (91, 58, 125, 14, 6), (94, 69, 117, 12, 6),
              (96, 79, 107, 12, 5), (96, 90, 93, 16, 7), (97, 101, 87, 16, 7),
              (99, 112, 85, 15, 6), (101, 123, 75, 12, 6), (106, 136, 70, 11, 5),
              (116, 153, 57, 10, 5), (134, 168, 43, 9, 4), (150, 172, 36, 8, 4),
              (167, 163, 28, 8, 3.5), (174, 149, 24, 7, 3.2), (172, 136, 26, 6, 2.8))
    for x, y, z, h, r in spines:
        s.capsule((x, y, z - 3), (x, y + 5, z + h), r, 0.85, HORN, (0.67, 1.30, 1))

    for side in (-1, 1):
        for x, y, z, r in ((91, 54, 117, 3.7), (93, 62, 112, 4.1), (94, 71, 101, 4.6)):
            s.capsule((x + side * 10, y - 2, z), (x + side * 18, y + 8, z + 4),
                      r, 0.8, SCUTE, (0.86, 1, 0.75))

    # 背のうろこは楕円体の表面に千鳥配置し、後ろに流れる縁を作る。
    for row, y in enumerate(range(90, 145, 9)):
        for angle in np.arange(-1.18, 1.2, 0.39) + (row % 2) * 0.18:
            cx, cy, cz, rx, ry, rz = (96, 100, 63, 26, 38, 29) if y < 121 else (101, 128, 54, 22, 25, 22)
            ring = np.sqrt(1 - ((y - cy) / ry) ** 2)
            x = cx + rx * ring * np.sin(angle)
            z = cz + rz * ring * np.cos(angle)
            s.capsule((x, y - 3, z - 1.5), (x, y + 4, z + 1.1), 3.5, 1.4, SCUTE, (1.15, 1, 0.62))


def _paint(s, colors):
    keep = _largest_component(s.material != AIR)
    material = np.where(keep, s.material, AIR)
    density = keep.astype(np.float32)
    for axis in range(3):
        lower, middle, upper = [slice(None)] * 3, [slice(None)] * 3, [slice(None)] * 3
        lower[axis], middle[axis], upper[axis] = slice(None, -2), slice(1, -1), slice(2, None)
        density[tuple(middle)] = (density[tuple(lower)] + 2 * density[tuple(middle)]
                                  + density[tuple(upper)]) * 0.25
    gx, gy, gz = np.gradient(density, *s.centers)
    length = np.sqrt(gx * gx + gy * gy + gz * gz)
    shade = (0.18 * gx + 0.50 * gy - 0.82 * gz) / np.maximum(length, 0.0001)
    x, y, z = np.ix_(*s.centers)
    scale_edge = (z + ((y // 10) % 2) * 5 + np.abs(x % 10 - 5) // 2) % 10 < 2
    shade -= 0.36 * ((material == SCALE) & scale_edge)
    horn_ring = (z + np.floor(y / 2)) % 11 < 2.5
    shade -= 0.21 * ((material == HORN) & horn_ring)
    membrane = material == MEMBRANE
    shade[membrane] = s.relief[membrane] * 0.30
    grid = np.zeros_like(material)
    for group, names in TONES.items():
        selected = material == group
        cuts = np.linspace(-0.40, 0.67, len(names) + 1)[1:-1]
        indices = np.digitize(shade[selected], cuts)
        grid[selected] = np.array([colors[name] for name in names], dtype=np.uint8)[indices]
    top = np.nonzero(grid.any(axis=(0, 1)))[0][-1] + 1
    return grid[:, :, :top].copy()


def build_dragon(colors) -> np.ndarray:
    """名前→パレット番号を受け取り、2×2 マスのほかは高さに合わせて切り詰める。"""
    sculpture = _Sculpture()
    _wings(sculpture)
    _body(sculpture)
    _legs(sculpture)
    _armor(sculpture)
    _head(sculpture)
    grid = _paint(sculpture, colors)
    for axis, edges in enumerate(sculpture.edges):
        grid = grid.repeat(np.diff(edges)[:grid.shape[axis]], axis=axis)
    return grid
