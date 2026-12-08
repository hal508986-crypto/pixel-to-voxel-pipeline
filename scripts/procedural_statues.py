"""魔王城の彫像（ガーゴイル・玉座・角付き髑髏）を 48 ボクセル/タイル（1マス=1.0m）で数式から作る。

顔・翼・爪・歯のような細部は 24 では足りないため、この 3 点だけ 2 倍の解像度。左右対称（x は中心からの距離 px で定義）。
作り方: 球・楕円体・カプセル・箱・円錐のブール和でグループ（石・金・布・骨…）ごとの占有を作り、
占有を平滑化した勾配を法線にして、グループごとの階調（3〜4段）で塗る。色は名前→パレット番号の辞書 c。
"""
import math

import numpy as np

try:
    from procedural_tree import _hash_noise
except ImportError:  # unittest が scripts.* パッケージとして読み込む場合
    from scripts.procedural_tree import _hash_noise

T = 48
CX = 24.0   # 中心面（ボクセル境界）


class _Space:
    def __init__(self, h, seed):
        self.h = h
        xi, yi, zi = np.meshgrid(np.arange(T), np.arange(T), np.arange(h), indexing="ij")
        self.px = np.abs(xi + 0.5 - CX)
        self.y, self.z = yi + 0.5, zi + 0.5
        self.xi, self.yi, self.zi = xi, yi, zi
        mirror = np.minimum(np.arange(T), T - 1 - np.arange(T))
        self.noise = (_hash_noise((T, T, h), 4.0, seed)[mirror] - 0.5) * 1.4   # 左右対称のうねり

    def _d2(self, c):
        return (self.px - c[0]) ** 2 + (self.y - c[1]) ** 2 + (self.z - c[2]) ** 2

    def sph(self, c, r, bump=0.8):
        return np.sqrt(self._d2(c)) - self.noise * bump <= r

    def ell(self, c, radii, bump=0.6):
        q = np.sqrt(((self.px - c[0]) / radii[0]) ** 2 + ((self.y - c[1]) / radii[1]) ** 2
                    + ((self.z - c[2]) / radii[2]) ** 2)
        return q - self.noise * bump / min(radii) * 2 <= 1.0

    def cap(self, a, b, r, bump=0.5):
        a, b = np.array(a, float), np.array(b, float)
        ab = b - a
        t = ((self.px - a[0]) * ab[0] + (self.y - a[1]) * ab[1] + (self.z - a[2]) * ab[2]) / float(ab @ ab)
        t = np.clip(t, 0, 1)
        d = np.sqrt((self.px - (a[0] + t * ab[0])) ** 2 + (self.y - (a[1] + t * ab[1])) ** 2
                    + (self.z - (a[2] + t * ab[2])) ** 2)
        return d - self.noise * bump <= r

    def box(self, c, half, bump=0.4):
        return ((np.abs(self.px - c[0]) <= half[0] + self.noise * bump)
                & (np.abs(self.y - c[1]) <= half[1] + self.noise * bump)
                & (np.abs(self.z - c[2]) <= half[2] + self.noise * bump))

    def rbox(self, c, half, rad):
        q = np.stack([np.abs(self.px - c[0]) - (half[0] - rad), np.abs(self.y - c[1]) - (half[1] - rad),
                      np.abs(self.z - c[2]) - (half[2] - rad)])
        outside = np.sqrt(np.sum(np.maximum(q, 0) ** 2, axis=0))
        inside = np.minimum(np.max(q, axis=0), 0)
        return outside + inside <= rad

    def cone(self, base, h, r0):
        t = (self.z - base[2]) / h
        r = r0 * (1 - t)
        d = np.hypot(self.px - base[0], self.y - base[1])
        return (t >= 0) & (t <= 1) & (d <= r)

    def polygon(self, pts, y0, y1):
        """(px, z) の多角形を y0..y1 に押し出した薄板（翼の膜）。"""
        inside = np.zeros(self.px.shape, dtype=bool)
        n = len(pts)
        for i in range(n):
            (x1, z1), (x2, z2) = pts[i], pts[(i + 1) % n]
            cond = (z1 > self.z) != (z2 > self.z)
            xin = (x2 - x1) * (self.z - z1) / (z2 - z1 + 1e-9) + x1
            inside ^= cond & (self.px < xin)
        return inside & (self.y >= y0) & (self.y <= y1)


def _blur(a, times=1):
    k = np.ones(3) / 3
    for _ in range(times):
        for ax in range(3):
            a = np.apply_along_axis(lambda v: np.convolve(v, k, mode="same"), ax, a)
    return a


def _paint(space, groups, c, seed):
    """groups: [(色名リスト(暗→明), 占有)] を後勝ちで塗り、平滑化した占有の勾配で階調を決める。"""
    owner = np.full(space.px.shape, -1, dtype=int)
    for i, (_, mask) in enumerate(groups):
        owner[mask] = i
    filled = owner >= 0
    gx, gy, gz = np.gradient(_blur(filled.astype(float), 1))
    n = -np.stack([gx, gy, gz], axis=-1)
    ln = np.maximum(np.linalg.norm(n, axis=-1), 1e-6)
    n = n / ln[..., None]
    shade = -0.45 * n[..., 1] + 0.80 * n[..., 2] + 0.18 * np.abs(n[..., 0])
    fleck = ((space.xi * 73856093 ^ space.yi * 19349663 ^ space.zi * 83492791 ^ seed) & 0xFF) / 255.0
    mirror_fleck = fleck[np.minimum(np.arange(T), T - 1 - np.arange(T))]
    shade = shade + (mirror_fleck - 0.5) * 0.16
    out = np.zeros(space.px.shape, dtype=np.uint8)
    for i, (names, _) in enumerate(groups):
        cuts = np.linspace(-0.05, 0.62, len(names) - 1) if len(names) > 1 else []
        tone = np.digitize(shade, cuts)
        sel = owner == i
        for t, name in enumerate(names):
            out[sel & (tone == t)] = c[name]
    return out


def _largest_component(filled):
    """6近傍で最大の連結成分だけを残す（ノイズで切れた小片を除く）。"""
    seen = np.zeros(filled.shape, dtype=bool)
    best = []
    for start in map(tuple, np.argwhere(filled)):
        if seen[start]:
            continue
        comp, stack = [start], [start]
        seen[start] = True
        while stack:
            x, y, z = stack.pop()
            for d in ((1, 0, 0), (-1, 0, 0), (0, 1, 0), (0, -1, 0), (0, 0, 1), (0, 0, -1)):
                n = (x + d[0], y + d[1], z + d[2])
                if 0 <= n[0] < filled.shape[0] and 0 <= n[1] < filled.shape[1] and 0 <= n[2] < filled.shape[2]                         and filled[n] and not seen[n]:
                    seen[n] = True
                    comp.append(n)
                    stack.append(n)
        if len(comp) > len(best):
            best = comp
    keep = np.zeros(filled.shape, dtype=bool)
    keep[tuple(np.array(best).T)] = True
    return keep


def _crop(g):
    g = np.where(_largest_component(g > 0), g, 0).astype(np.uint8)
    top = int(np.nonzero(g.any(axis=(0, 1)))[0].max()) + 1
    return g[:, :, :top].copy()


STONE = ("stone_d", "stone", "stone_l", "stone_hl")
GOLD = ("gold_d", "gold", "gold_l")
CRIMSON = ("crimson_d", "crimson", "crimson_l")
BONE = ("bone_d", "bone", "bone_l")


def gargoyle(c) -> np.ndarray:
    s = _Space(100, 5)
    plinth = s.box((0, 24, 11), (17, 17, 11)) | s.box((0, 24, 23), (15, 15, 1.5))
    body = (s.ell((0, 28, 44), (8, 9, 13)) | s.sph((0, 22, 50), 9) | s.sph((8, 31, 34), 7)
            | s.cap((8, 31, 36), (8, 26, 28), 4.5) | s.cap((7, 21, 48), (7, 14, 28), 3.6)
            | s.ell((7, 12, 27), (4, 5, 2.5)) | s.ell((8, 26, 27.5), (4.5, 7, 2.5))
            | s.cap((0, 35, 30), (0, 43, 28), 2.4) | s.cap((0, 43, 28), (0, 46, 37), 1.8)
            | s.cap((0, 24, 54), (0, 18, 58), 5.5) | s.ell((0, 16, 60), (8, 8, 7.5)) | s.ell((0, 10, 57), (4.5, 5, 3.5))
            | s.ell((0, 12, 53.5), (5.5, 6, 3)) | s.cap((0, 10, 63.5), (7.5, 12, 63.5), 2.2)
            | s.cap((6, 18, 66), (9, 19, 76), 2.3) | s.cap((9, 19, 76), (6, 20, 87), 1.1))
    wing_pts = [(6, 52), (15, 68), (22, 84), (20, 72), (23, 66), (21, 61), (22, 55), (19, 51), (16, 47), (10, 45)]
    wing = s.polygon(wing_pts, 30.4, 32.8)
    bones = (s.cap((6, 31.6, 52), (15, 31.6, 68), 2.0) | s.cap((15, 31.6, 68), (22, 31.6, 84), 1.5)
             | s.cap((15, 31.6, 68), (23, 31.6, 66), 1.2) | s.cap((15, 31.6, 68), (22, 31.6, 55), 1.2)
             | s.cap((15, 31.6, 68), (16, 31.6, 47), 1.2) | s.cap((6, 31.6, 52), (6, 30.0, 46), 3.0))
    inlay = s.box((0, 24, 25), (13.5, 13.5, 0.6), bump=0)
    claws = (s.cap((4.5, 9.2, 26.4), (4.5, 6.6, 26.0), 0.9, 0) | s.cap((7, 8.6, 26.4), (7, 6.0, 26.0), 0.9, 0)
             | s.cap((9.5, 9.2, 26.4), (9.5, 6.6, 26.0), 0.9, 0))
    fangs = s.cap((2.4, 8.6, 52.5), (2.4, 8.3, 49.2), 0.95, 0)
    socket = s.sph((3.6, 8.4, 61.5), 2.3, 0)
    eye = s.sph((3.6, 9.6, 61.5), 1.7, 0)
    stone = (plinth | body | wing | bones) & ~socket
    groups = [(STONE, stone), (GOLD, inlay & ~body), (BONE, claws | fangs), (("eye",), eye)]
    return _crop(_paint(s, groups, c, 11))


def throne(c) -> np.ndarray:
    s = _Space(110, 7)
    base = s.box((0, 24, 4), (19, 19, 4)) | s.box((0, 24, 10), (16.5, 17, 2))
    band = s.box((0, 24, 8.3), (19.4, 19.4, 0.5), bump=0)
    seat = s.rbox((0, 26, 21), (12, 11.5, 9), 2)
    cushion = s.rbox((0, 26, 32), (11, 10.5, 3), 1.6)
    arms = (s.rbox((15.2, 25, 34), (3.4, 11, 9), 1.5) | s.sph((15.2, 13.5, 44), 5.2) | s.cap((15.2, 14, 24), (15.2, 14, 40), 2.4)
            | s.cap((15.2, 13.5, 44), (15.2, 37, 44), 4.0))
    frame = (s.rbox((0, 36.5, 52), (12.5, 5, 20), 1.5) & ~s.box((0, 32.2, 52), (9.5, 2.2, 17), 0)) | s.box((0, 37, 73.5), (13.5, 4, 1.5))
    panel = s.rbox((0, 36, 52), (9.5, 2.5, 17), 1.2)
    feet = s.sph((13.5, 16.5, 13), 3.4) | s.sph((13.5, 34, 13), 3.4)
    apron = s.box((0, 15.7, 18), (12.5, 1.2, 3), bump=0.2)
    crest = None
    for dx, h in ((0, 18), (5, 14), (9.5, 11), (13.5, 7)):
        spike = s.cone((dx, 37, 72), h, 2.4)
        crest = spike if crest is None else crest | spike
    finial = s.sph((0, 37, 91), 2.4, 0)
    emblem = (s.ell((0, 33.4, 56), (4, 1.2, 4.5), 0) | s.cap((3.5, 33.4, 58), (7, 33.4, 64), 0.9, 0)
              | s.cap((0, 33.4, 49), (2.5, 33.4, 46), 0.9, 0))
    gold = frame | arms | feet | apron | crest | finial | band
    cloth_dark = seat
    groups = [(STONE, base), (CRIMSON, seat | cushion | panel), (GOLD, gold), (("gold_l",), emblem)]
    g = _paint(s, groups, c, 13)
    top = int(np.nonzero(cushion.any(axis=(0, 1)))[0].max())
    for x in range(T):                                                      # クッションの縫い目の窪み
        for y in range(T):
            if (min(x, T - 1 - x) % 6 == 3) and (y % 6 == 2) and g[x, y, top]:
                g[x, y, top] = c["crimson_d"]
    return _crop(g)


def demon_skull(c) -> np.ndarray:
    s = _Space(84, 9)
    cranium = (s.ell((0, 16, 40), (11.5, 8.5, 12.5)) | s.cap((0, 9.5, 45), (9.5, 10.5, 45), 2.3)
               | s.sph((9.2, 12, 29), 3.4) | s.ell((0, 13.5, 24.5), (7.4, 5.8, 5)) | s.ell((0, 13.5, 15.5), (6.6, 5.3, 3.6))
               | s.sph((8, 14, 20), 4.0))
    sockets = s.sph((5.8, 10, 36), 3.8, 0) | s.ell((0, 10, 29), (1.8, 3, 3), 0)
    eyes = s.sph((5.8, 13.6, 36), 1.9, 0)
    teeth_up, teeth_lo = None, None
    for i, dx in enumerate((0.75, 2.25, 3.75, 5.25)):
        up = s.box((dx, 10.5, 22), (0.72, 1.9, 2.1), 0)
        lo = s.box((dx, 11, 19.8), (0.72, 1.8, 1.7), 0)
        teeth_up = up if teeth_up is None else teeth_up | up
        teeth_lo = lo if teeth_lo is None else teeth_lo | lo
    horn = (s.cap((9.5, 16, 47), (15, 16, 52), 3.2) | s.cap((15, 16, 52), (20.5, 16, 58), 2.4)
            | s.cap((20.5, 16, 58), (22.5, 16, 68), 1.6) | s.cap((22.5, 16, 68), (21.5, 16, 74), 1.0))
    bone = (cranium & ~sockets)
    groups = [(BONE, bone), (("obsidian",), s.sph((5.8, 11, 36), 4.8, 0) & cranium & ~sockets & ~eyes), (("bone_l", "bone_d"), teeth_up | teeth_lo),
              (("stone", "stone_l", "stone_hl"), horn), (("eye",), eyes)]
    g = _paint(s, groups, c, 17)
    return _crop(g)
