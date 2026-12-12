"""草原 v2 の遮蔽物（木・林・背の高い草・茂み・岩）。平らなマスの上に重ねて置く「上物」。

タイルの約束（procedural_water_tiles と同じ）: 1 マス = 24 vox = 1.0 m、x = 東、y = 北、z = 上。
上物の配列は 24 x 24 x 高さで、z = 0 が置くマスの歩行面のすぐ上（草原 v2 なら z = S、段 L の平地なら (L+1) S）。

- どの上物も外周 1 vox より内側に収まる（隣のマスにはみ出さないので、どこに並べても隣とぶつからない）。
- 陰影は焼き込み（光は南東の上から。procedural_tree と同じ向き）なので yaw は 0 で置く。向きの違いは a / b の変種で出す。
- 背の高い草だけは草原 v2 と同じ 5 色の帯で塗る。草原 v2 と同じ grass の sidecar を付けると、風の明暗帯が草原と
  つながって流れる（EnvFX の grass は色の帯をずらす方式なので、色が同じなら形を問わない）。
- 林・茂みは「奥（北・東）に背の高いもの、手前（南西）に低いもの」を置き、真ん中の歩く所（半径 5 vox）を空ける。
  クォータービュー（南西の上から）で中に立つユニットが隠れすぎないようにするため。

ゲーム用の値（PROP_GAMEPLAY）は初期版 srpg_terrain_builder の書き方に合わせる。
"""
from __future__ import annotations

import math
import sys
from pathlib import Path
from typing import Callable, Dict, Iterable, List, Mapping, Sequence, Set, Tuple

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import procedural_water_tiles as W
from procedural_tree import _blur, _hash_noise

T, S = W.T, W.S
C = W.C
RIM = 1                     # 外周の空ける幅
CLEAR_R = 5.0               # 林・茂み・小岩で空ける真ん中の半径（草原 v2 の WALK_RADIUS と同じ）
LIGHT = np.array([0.45, -0.40, 0.80]) / np.linalg.norm([0.45, -0.40, 0.80])

LEAF = ("leaf_deep", "leaf_dk", "leaf_mid", "leaf_hi", "leaf_sun")
PINE = ("leaf_deep", "pine_dk", "pine_mid", "pine_hi", "leaf_hi")
BARK = ("bark_dk", "bark_mid", "bark_hi")
STONE = ("stone_deep", "stone_dk", "stone_mid", "stone_hi")
GRASS = ("grass_deep", "grass_dk", "grass_mid", "grass_hi", "grass_sun")


# ---------------------------------------------------------------------------
# 共通: 占有から法線を出して階調に塗る
# ---------------------------------------------------------------------------
def _shade(filled: np.ndarray, blur: int = 1) -> Tuple[np.ndarray, np.ndarray]:
    """(光との内積, 法線の z)。占有を平滑化した勾配を法線とする。"""
    grad = np.gradient(_blur(filled.astype(float), blur))
    n = -np.stack(grad, axis=-1)
    ln = np.linalg.norm(n, axis=-1)
    n = n / np.maximum(ln, 1e-6)[..., None]
    return np.where(ln > 1e-6, n @ LIGHT, 0.3), n[..., 2]


def _bands(value: np.ndarray, cuts: Sequence[float], names: Sequence[str]) -> np.ndarray:
    idx = np.digitize(value, cuts)
    lut = np.array([C[n] for n in names], dtype=np.uint8)
    return lut[np.clip(idx, 0, len(names) - 1)]


def _inside() -> np.ndarray:
    X, Y = np.meshgrid(np.arange(T), np.arange(T), indexing="ij")
    return (X >= RIM) & (X < T - RIM) & (Y >= RIM) & (Y < T - RIM)


def _connected_to_ground(g: np.ndarray) -> np.ndarray:
    return W._grounded(g)


# ---------------------------------------------------------------------------
# 木
# ---------------------------------------------------------------------------
def _broadleaf(shape: Tuple[int, int, int], cx: float, cy: float, height: float, crown_r: float, seed: int,
               trunk_r: float = 1.6, crown_h: float | None = None) -> Tuple[np.ndarray, np.ndarray, float]:
    """(葉の占有, 幹の占有, 樹冠の中心の高さ)。樹冠は葉塊（楕円体）の和にノイズで凹凸を付ける（横の半径 crown_r、
    縦の長さ crown_h）。外周 RIM は空ける。"""
    X, Y, Z = np.meshgrid(*[np.arange(n) + 0.5 for n in shape], indexing="ij")
    rng = np.random.default_rng(seed)
    crown_h = crown_h or crown_r * 2.6
    hz = crown_h / 2
    cz = height - hz
    lumps = [(0.0, 0.0, 0.05, 1.0, 1.0, 0.82)]
    for i in range(5):
        a = 2 * math.pi * (i / 5 + rng.random() * 0.12)
        lumps.append((math.cos(a) * 0.46, math.sin(a) * 0.46, -0.42 + rng.random() * 0.5,
                      0.56 + rng.random() * 0.12, 0.56 + rng.random() * 0.12, 0.42 + rng.random() * 0.1))
    lumps.append((0.05, -0.05, 0.55, 0.55, 0.55, 0.40))
    field = np.full(shape, -9.0)
    for ox, oy, oz, rx, ry, rz in lumps:
        d = np.sqrt(((X - cx - ox * crown_r) / (rx * crown_r)) ** 2 + ((Y - cy - oy * crown_r) / (ry * crown_r)) ** 2
                    + ((Z - cz - oz * hz) / (rz * hz)) ** 2)
        field = np.maximum(field, 1.0 - d)
    bump = _hash_noise(shape, max(2.0, crown_r / 2.4), seed + 1)
    crown = (field + (bump - 0.5) * 0.36) > 0
    trunk = np.zeros(shape, bool)
    top = int(cz)
    for z in range(min(top, shape[2])):
        t = z / max(1, top)
        r = trunk_r * (1.05 - 0.35 * t) + 1.2 * max(0.0, 1 - z / 3.0) ** 2
        trunk[:, :, z] = np.hypot(X[:, :, z] - cx, Y[:, :, z] - cy) <= r
    # 幹から 2 本の太枝（樹冠の下から見える）
    for a in (0.6 + rng.random(), 3.6 + rng.random()):
        for s_ in np.linspace(0, 1, 24):
            px, py = cx + math.cos(a) * crown_r * 0.5 * s_, cy + math.sin(a) * crown_r * 0.5 * s_
            pz = cz - hz * 0.75 + s_ * hz * 0.5
            trunk |= (np.abs(X - px) < 0.9) & (np.abs(Y - py) < 0.9) & (np.abs(Z - pz) < 0.9)
    keep = _inside()[:, :, None]
    return crown & keep & ~trunk, trunk & keep, cz


def _paint_tree(g: np.ndarray, crown: np.ndarray, trunk: np.ndarray, leaves: Sequence[str], seed: int,
                cz: float) -> None:
    filled = crown | trunk
    shade, nz = _shade(filled, blur=2)
    Z = np.arange(g.shape[2])[None, None, :]
    under = np.clip(1.0 - (Z - (cz - 4)) / 8.0, 0.0, 1.0)          # 樹冠の下側ほど暗い
    fleck = (_hash_noise(g.shape, 2.0, seed + 5) - 0.5) * 0.32
    s = shade - 0.55 * under + fleck
    sun = (nz > 0.7) & (_hash_noise(g.shape, 3.0, seed + 9) > 0.55) & (s > 0.55)
    leaf = _bands(s, (-0.15, 0.12, 0.42), leaves[:4])
    leaf = np.where(sun, C[leaves[4]], leaf)
    g[crown] = leaf[crown]
    X = np.arange(g.shape[0])[:, None, None]
    Y = np.arange(g.shape[1])[None, :, None]
    side = (X - Y) * 1.0 + 0 * Z
    bark = _bands(shade + 0.04 * side, (-0.05, 0.35), BARK)
    g[trunk] = bark[trunk]


def build_tree_broad(variant: str = "a") -> np.ndarray:
    """単木（広葉樹）。高さ約 1.9 m、樹冠は直径 0.85 m・縦 1.2 m 前後でマスに収まる（幹は 0.6〜0.7 m 見える）。"""
    seed, h, r, ch, cx, cy = {"a": (9301, 46, 10.2, 30, 12.0, 12.4), "b": (9311, 42, 9.6, 27, 11.6, 12.0),
                              "c": (9321, 37, 10.0, 22, 12.2, 11.8)}[variant]   # c: 低く横に広い丸い木
    g = np.zeros((T, T, 48), np.uint8)
    crown, trunk, cz = _broadleaf(g.shape, cx, cy, h, r, seed, crown_h=ch)
    _paint_tree(g, crown, trunk, LEAF, seed, cz - ch / 4)
    return _connected_to_ground(g)


def _conifer(shape, cx: float, cy: float, height: float, base_r: float, seed: int) -> Tuple[np.ndarray, np.ndarray]:
    X, Y, Z = np.meshgrid(*[np.arange(n) + 0.5 for n in shape], indexing="ij")
    rho = np.hypot(X - cx, Y - cy)
    tiers = 4
    bottom = height * 0.18
    crown = np.zeros(shape, bool)
    noise = _hash_noise(shape, 2.0, seed)
    for i in range(tiers):
        z0 = bottom + i * (height - bottom) * 0.21
        z1 = min(height, z0 + (height - bottom) * 0.42)
        r0 = base_r * (1.0 - 0.2 * i)
        t = (Z - z0) / (z1 - z0)
        crown |= (t >= 0) & (t <= 1) & (rho <= r0 * np.clip(1 - t, 0, 1) ** 0.9 + (noise - 0.5) * 1.4)
    trunk = (rho <= 1.3 + np.maximum(0, 1 - Z / 2.5)) & (Z < height * 0.6)
    keep = _inside()[:, :, None]
    return crown & keep & ~trunk, trunk & keep


def build_tree_pine() -> np.ndarray:
    """針葉樹。高さ約 2.1 m、裾の半径 0.42 m。"""
    seed = 9321
    g = np.zeros((T, T, 52), np.uint8)
    crown, trunk = _conifer(g.shape, 12.0, 12.0, 51, 10.0, seed)
    _paint_tree(g, crown, trunk, PINE, seed, 51 * 0.25)
    return _connected_to_ground(g)


# ---------------------------------------------------------------------------
# 林（1 マスに小さな木を数本。真ん中を空けて、南西の手前は低く）
# ---------------------------------------------------------------------------
FOREST = {
    # (x, y, 高さ, 樹冠半径, 樹冠の縦, 種類)。北東が奥、南西が手前。どれも 1.35 m 以下にして、
    # 北東どなりのマスに立つユニット（クォータービューでは真後ろ）の腰より上を隠さない
    "a": [(17.4, 17.4, 32, 6.0, 18, "broad"), (5.8, 17.6, 30, 4.8, 0, "pine"), (17.8, 5.8, 26, 4.8, 15, "broad")],
    "b": [(17.0, 17.6, 32, 5.4, 0, "pine"), (6.0, 17.2, 28, 5.2, 16, "broad"), (18.0, 6.2, 30, 4.6, 0, "pine")],
}


def _bush_blob(shape, cx, cy, rx, ry, h, seed) -> np.ndarray:
    X, Y, Z = np.meshgrid(*[np.arange(n) + 0.5 for n in shape], indexing="ij")
    d = np.sqrt(((X - cx) / rx) ** 2 + ((Y - cy) / ry) ** 2 + (Z / h) ** 2)
    bump = _hash_noise(shape, 1.8, seed)
    return (d + (bump - 0.5) * 0.45 < 1.0) & _inside()[:, :, None]


def build_forest(variant: str = "a") -> np.ndarray:
    seed = {"a": 9401, "b": 9411}[variant]
    g = np.zeros((T, T, 34), np.uint8)
    X, Y = np.meshgrid(np.arange(T) + 0.5, np.arange(T) + 0.5, indexing="ij")
    clear = (np.hypot(X - 12, Y - 12) < CLEAR_R)[:, :, None]
    for i, (x, y, h, r, ch, kind) in enumerate(FOREST[variant]):
        sub = np.zeros_like(g)
        if kind == "pine":
            crown, trunk = _conifer(g.shape, x, y, h, r, seed + i)
            names, cz = PINE, h * 0.25
        else:
            crown, trunk, cz = _broadleaf(g.shape, x, y, h, r, seed + i, trunk_r=1.2, crown_h=ch)
            names, cz = LEAF, cz - ch / 4
        crown &= ~(clear & (np.arange(g.shape[2]) < 40)[None, None, :])
        trunk &= ~clear
        _paint_tree(sub, crown, trunk, names, seed + i, cz)
        g = np.where((sub > 0) & (g == 0), sub, g)
    # 手前（南西）の低い下草
    blob = _bush_blob(g.shape, 5.5, 5.5, 3.6, 3.6, 6.0, seed + 7) & ~clear
    sub = np.zeros_like(g)
    _paint_tree(sub, blob, np.zeros_like(blob), LEAF, seed + 7, 0)
    g = np.where((sub > 0) & (g == 0), sub, g)
    return _connected_to_ground(g)


# ---------------------------------------------------------------------------
# 茂み
# ---------------------------------------------------------------------------
BUSHES = [(17.0, 17.0, 5.2, 4.8, 13.0), (6.0, 18.0, 4.2, 3.8, 10.0), (18.4, 6.0, 4.0, 3.8, 9.0), (6.0, 6.2, 3.0, 2.8, 6.0)]
# 変種: (seed, 塊, 葉の 5 色, 花・実の色, 花・実の割合)
BUSH_VARIANTS = {
    "a": (9501, BUSHES, LEAF, "flower_pnk_dk", 0.9),                                        # 赤い実
    "b": (9511, [(17.4, 17.6, 4.8, 4.6, 12.0), (5.8, 17.2, 3.4, 3.8, 9.0), (17.6, 6.0, 3.0, 2.8, 7.0)],
          LEAF, "flower_wht", 0.8),                                                              # 白い花の丸い茂み 3 つ
    "c": (9521, [(5.4, 17.5, 3.6, 4.4, 6.0), (11.0, 19.6, 4.0, 2.6, 5.0), (18.0, 17.0, 4.4, 4.6, 7.0),
                 (19.2, 9.0, 3.2, 4.4, 6.0), (17.5, 4.0, 3.0, 2.4, 4.0)], PINE, "flower_yel_dk", 0.93),  # 低く這う常緑の低木
}


def build_bush(variant: str = "a") -> np.ndarray:
    """茂み（奥ほど高い。真ん中は空ける）。a: 4 つ・高さ 0.25〜0.55 m・赤い実、b: 白い花の丸い茂み 3 つ、
    c: 低く這う常緑の低木 5 つ（0.35 m 以下）・黄色い実。"""
    seed, bushes, leaves, fruit, cut = BUSH_VARIANTS[variant]
    g = np.zeros((T, T, 16), np.uint8)
    X, Y = np.meshgrid(np.arange(T) + 0.5, np.arange(T) + 0.5, indexing="ij")
    clear = (np.hypot(X - 12, Y - 12) < CLEAR_R)[:, :, None]
    blob = np.zeros(g.shape, bool)
    for i, (x, y, rx, ry, h) in enumerate(bushes):
        blob |= _bush_blob(g.shape, x, y, rx, ry, h, seed + i)
    blob &= ~clear
    _paint_tree(g, blob, np.zeros_like(blob), leaves, seed, 0)
    shade, nz = _shade(blob, 1)
    berry = blob & (nz > 0.2) & (_hash_noise(g.shape, 1.0, seed + 3) > cut)
    g[berry] = C[fruit]
    return _connected_to_ground(g)


# ---------------------------------------------------------------------------
# 背の高い草（草原 v2 の 5 色。grass の sidecar で風が流れる）
# ---------------------------------------------------------------------------
TALL_CLUMPS = 22
# 変種: (seed, 株の数, 外の株の高さ (最小, 幅), 株の半径 (最小, 幅), 株を置く範囲の条件)
TALL_VARIANTS = {
    "a": (9601, 22, (9, 5), (1.6, 1.2), None),
    "b": (9611, 22, (9, 5), (1.6, 1.2), None),
    "c": (9621, 13, (11, 4), (1.3, 0.9), None),                                   # まばらで背の高い穂
    "d": (9631, 18, (8, 5), (1.8, 1.2), lambda x, y: (x - 12) + (y - 12) > -5.0),   # 奥（北東）に寄った茂り、手前は低い草だけ
}


def build_tall_grass(variant: str = "a") -> np.ndarray:
    """株ごとに穂を束ねた草むら。株の真ん中が高く外へ低くなる。高さ 0.25〜0.55 m。ユニットが立つ真ん中
    （半径 4 vox）は 0.33 m 以下に抑えて、腰から上が見えるようにする。根元が暗く先が明るい草原 v2 の 5 帯。"""
    seed, clumps, (h0, hw), (r0, rw), where = TALL_VARIANTS[variant]
    rng = np.random.default_rng(seed)
    g = np.zeros((T, T, 15), np.uint8)
    pts = []
    tries = 0
    while len(pts) < clumps and tries < 5000:
        tries += 1
        x, y = rng.uniform(RIM + 1.5, T - RIM - 1.5, 2)
        if where is not None and not where(x, y):
            continue
        if all(math.hypot(x - a, y - b) > 3.2 for a, b in pts):
            pts.append((x, y))
    for i, (cx, cy) in enumerate(pts):
        inner = math.hypot(cx - 12, cy - 12) < CLEAR_R + 1
        top = (5 + 3 * rng.random()) if inner else (h0 + hw * rng.random())
        rad = r0 + rw * rng.random()
        for x in range(int(cx - rad) - 1, int(cx + rad) + 2):
            for y in range(int(cy - rad) - 1, int(cy + rad) + 2):
                if not (RIM <= x < T - RIM and RIM <= y < T - RIM):
                    continue
                d = math.hypot(x + 0.5 - cx, y + 0.5 - cy) / rad
                if d > 1.0 or W._hash(x, y, 7 + i, seed) > 0.62:      # 穂の間をあけて奥が透けるように
                    continue
                h = int(round(top * (1.0 - 0.55 * d * d) * (0.8 + 0.3 * W._hash(x, y, 2, seed))))
                h = max(2, min(g.shape[2] - 1, h))
                tip = W._hash(x, y, 3, seed) > 0.55
                for z in range(h):
                    band = min(3, z // 3)        # 段の高さで帯を揃える（隣の穂と面がまとまり、三角形が減る）
                    if z == h - 1 and tip:
                        band = 4
                    if g[x, y, z] < C[GRASS[band]]:
                        g[x, y, z] = C[GRASS[band]]
                # 穂先を株の外へ 1 vox 倒す
                if d > 0.45 and h > 5:
                    dx = int(np.sign(x + 0.5 - cx)) if abs(x + 0.5 - cx) > abs(y + 0.5 - cy) else 0
                    dy = 0 if dx else int(np.sign(y + 0.5 - cy))
                    xx, yy = x + dx, y + dy
                    if RIM <= xx < T - RIM and RIM <= yy < T - RIM and g[xx, yy, h - 1] == 0:
                        g[xx, yy, h - 1] = C[GRASS[4]]
    return _connected_to_ground(g)


# ---------------------------------------------------------------------------
# 岩
# ---------------------------------------------------------------------------
def _rock_mass(shape, rocks: Iterable[Tuple[float, float, float, float, float]], seed: int) -> np.ndarray:
    """(x, y, rx, ry, 高さ) の丸みのある岩の和。角ばった面は粗いノイズで出す（崖 v2 の石と同じ灰色 4 段）。"""
    X, Y, Z = np.meshgrid(*[np.arange(n) + 0.5 for n in shape], indexing="ij")
    m = np.zeros(shape, bool)
    for i, (cx, cy, rx, ry, h) in enumerate(rocks):
        d = np.sqrt(((X - cx) / rx) ** 2 + ((Y - cy) / ry) ** 2 + (Z / h) ** 2.2)
        facet = _hash_noise(shape, max(1.5, min(rx, ry) / 1.6), seed + i)
        m |= d + (facet - 0.5) * 0.5 < 1.0
    return m & _inside()[:, :, None]


def _paint_rock(g: np.ndarray, mass: np.ndarray, seed: int, moss_cut: float = 0.58) -> None:
    shade, nz = _shade(mass, 1)
    s = shade + (_hash_noise(g.shape, 1.5, seed + 3) - 0.5) * 0.25
    rock = _bands(s, (-0.1, 0.25, 0.55), STONE)
    top = np.zeros_like(mass)
    top[:, :, :-1] = mass[:, :, :-1] & ~mass[:, :, 1:]
    moss = top & (nz > 0.55) & (_hash_noise(g.shape, 2.5, seed + 7) > moss_cut)
    rock = np.where(moss, C["moss"], rock)
    g[mass] = rock[mass]


ROCKS_SMALL = {   # (seed, 岩 (x, y, rx, ry, 高さ) の列, 苔の多さ)
    "a": (9701, [(17.0, 16.5, 4.6, 3.8, 8.0), (7.0, 17.8, 3.2, 2.8, 5.0), (17.6, 7.0, 2.8, 2.6, 4.0),
                 (13.0, 19.6, 2.0, 1.8, 3.0)], 0.58),
    "b": (9721, [(6.0, 16.0, 4.4, 3.2, 3.2), (17.5, 17.5, 3.8, 4.2, 3.6), (18.6, 9.0, 3.0, 3.6, 2.6),
                 (10.0, 20.0, 2.6, 1.8, 2.2), (5.0, 7.0, 2.6, 2.2, 2.4)], 0.42),      # 苔むした平たい石の並び
    "c": (9731, [(16.5, 16.0, 4.0, 4.0, 7.0), (6.5, 6.0, 1.6, 1.4, 2.0), (4.8, 11.5, 1.4, 1.2, 1.6),
                 (11.5, 4.2, 1.4, 1.4, 1.8), (19.8, 9.5, 1.5, 1.3, 2.0), (8.0, 19.5, 1.3, 1.3, 1.6),
                 (13.5, 20.0, 1.2, 1.2, 1.4)], 0.66),                                 # 中くらいの岩 1 つと小石
}
ROCK_LARGE = {
    "a": (9711, [(12.5, 13.0, 9.2, 8.4, 20.0), (7.0, 7.5, 4.6, 4.2, 9.0), (18.0, 17.5, 4.4, 4.6, 13.0)], 0.58),
    "b": (9741, [(9.5, 13.0, 6.0, 8.2, 22.0), (16.5, 11.5, 5.4, 7.6, 18.0), (12.0, 5.5, 4.0, 3.0, 6.0)], 0.62),  # 縦に割れた 2 つの岩
    "c": (9751, [(12.0, 12.5, 10.0, 9.6, 12.0), (18.5, 6.5, 3.6, 3.2, 7.0), (5.5, 18.0, 3.4, 3.6, 6.0)], 0.40),  # 平たい苔の大岩
}


def build_rocks_small(variant: str = "a") -> np.ndarray:
    """小岩の群れ（腰より低い 0.1〜0.35 m。真ん中は空けて歩ける）。"""
    seed, rocks, moss = ROCKS_SMALL[variant]
    g = np.zeros((T, T, 10), np.uint8)
    X, Y = np.meshgrid(np.arange(T) + 0.5, np.arange(T) + 0.5, indexing="ij")
    mass = _rock_mass(g.shape, rocks, seed)
    mass &= ~(np.hypot(X - 12, Y - 12) < CLEAR_R)[:, :, None]
    _paint_rock(g, mass, seed, moss)
    return _connected_to_ground(g)


def build_rock_large(variant: str = "a") -> np.ndarray:
    """大岩（1 マスをふさぐ。高さ 0.5〜0.9 m）。"""
    seed, rocks, moss = ROCK_LARGE[variant]
    g = np.zeros((T, T, 24), np.uint8)
    mass = _rock_mass(g.shape, rocks, seed)
    _paint_rock(g, mass, seed, moss)
    return _connected_to_ground(g)


# ---------------------------------------------------------------------------
# 一覧・ゲーム用の値
# ---------------------------------------------------------------------------
PROP_BUILDERS: Dict[str, Callable[[], np.ndarray]] = {
    "prop_tree_broad_v2": lambda: build_tree_broad("a"),
    "prop_tree_broad_v2b": lambda: build_tree_broad("b"),
    "prop_tree_pine_v2": build_tree_pine,
    "prop_forest_v2": lambda: build_forest("a"),
    "prop_forest_v2b": lambda: build_forest("b"),
    "prop_tallgrass_v2": lambda: build_tall_grass("a"),
    "prop_tallgrass_v2b": lambda: build_tall_grass("b"),
    "prop_bush_v2": build_bush,
    "prop_rocks_small_v2": build_rocks_small,
    "prop_rock_large_v2": build_rock_large,
    # 増やした変種（ランダムに散らしたときの繰り返し対策）
    "prop_tree_broad_v2c": lambda: build_tree_broad("c"),
    "prop_tallgrass_v2c": lambda: build_tall_grass("c"),
    "prop_tallgrass_v2d": lambda: build_tall_grass("d"),
    "prop_bush_v2b": lambda: build_bush("b"),
    "prop_bush_v2c": lambda: build_bush("c"),
    "prop_rocks_small_v2b": lambda: build_rocks_small("b"),
    "prop_rocks_small_v2c": lambda: build_rocks_small("c"),
    "prop_rock_large_v2b": lambda: build_rock_large("b"),
    "prop_rock_large_v2c": lambda: build_rock_large("c"),
}
BLOCK = {"walkable": False, "move_cost": 99, "cover": "full", "blocks_los": True}
PROP_GAMEPLAY: Dict[str, dict] = {
    "prop_tree_broad_v2": BLOCK, "prop_tree_broad_v2b": BLOCK, "prop_tree_pine_v2": BLOCK,
    "prop_rock_large_v2": BLOCK,
    "prop_forest_v2": {"walkable": True, "move_cost": 2, "cover": "half", "blocks_los": False},
    "prop_forest_v2b": {"walkable": True, "move_cost": 2, "cover": "half", "blocks_los": False},
    "prop_tallgrass_v2": {"walkable": True, "move_cost": 1, "cover": "half", "blocks_los": False},
    "prop_tallgrass_v2b": {"walkable": True, "move_cost": 1, "cover": "half", "blocks_los": False},
    "prop_bush_v2": {"walkable": True, "move_cost": 2, "cover": "half", "blocks_los": False},
    "prop_rocks_small_v2": {"walkable": True, "move_cost": 2, "cover": "half", "blocks_los": False},
}
for _v in ("b", "c"):   # 変種は同じ種類と同じ値（見た目だけ違う）
    PROP_GAMEPLAY[f"prop_bush_v2{_v}"] = PROP_GAMEPLAY["prop_bush_v2"]
    PROP_GAMEPLAY[f"prop_rocks_small_v2{_v}"] = PROP_GAMEPLAY["prop_rocks_small_v2"]
    PROP_GAMEPLAY[f"prop_rock_large_v2{_v}"] = PROP_GAMEPLAY["prop_rock_large_v2"]
for _v in ("c", "d"):
    PROP_GAMEPLAY[f"prop_tallgrass_v2{_v}"] = PROP_GAMEPLAY["prop_tallgrass_v2"]
PROP_GAMEPLAY["prop_tree_broad_v2c"] = BLOCK
GRASS_ENVFX_PROPS = ("prop_tallgrass_v2", "prop_tallgrass_v2b", "prop_tallgrass_v2c",
                     "prop_tallgrass_v2d")    # 草原 v2 と同じ grass sidecar を付ける
# 種類ごとの変種（place_cover が隣と同じ見た目を避けて選ぶ）
PROP_FAMILIES = {
    "forest": ("prop_forest_v2", "prop_forest_v2b"),
    "tree": ("prop_tree_broad_v2", "prop_tree_broad_v2b", "prop_tree_broad_v2c", "prop_tree_pine_v2"),
    "tall": ("prop_tallgrass_v2", "prop_tallgrass_v2b", "prop_tallgrass_v2c", "prop_tallgrass_v2d"),
    "bush": ("prop_bush_v2", "prop_bush_v2b", "prop_bush_v2c"),
    "rocks_small": ("prop_rocks_small_v2", "prop_rocks_small_v2b", "prop_rocks_small_v2c"),
    "rock_large": ("prop_rock_large_v2", "prop_rock_large_v2b", "prop_rock_large_v2c"),
}


def blocks(prop: str | None) -> bool:
    return bool(prop) and not PROP_GAMEPLAY[prop]["walkable"]


# ---------------------------------------------------------------------------
# 置き方
# ---------------------------------------------------------------------------
def flat_level(key: str, k: int, base: int) -> int | None:
    """上物を置ける平らなマスなら歩行面の段（0 = 草原 v2）。置けないマスは None。"""
    from water_autotile import world_sides
    kind = key.split(":")[0]
    if kind not in ("grass", "plateau"):
        return None
    side = world_sides(key, k, base)["N"]
    return side[1]


def surface_z(level: int) -> int:
    """段 level の平らなマスの、上物を置く z（組み上げた配列の絶対の高さ）。"""
    return (level + 1) * S


def _keep_clear(layout) -> Set[Tuple[int, int]]:
    """坂・橋・浅瀬の出入り口（渡る向きの隣のマス）。ここには何も置かない。"""
    from water_autotile import STEP, entry
    out = set()
    mh, mw = len(layout), len(layout[0])
    for ty in range(mh):
        for tx in range(mw):
            key, k, _ = entry(layout[ty][tx])
            sub = key.partition(":")[2]
            if key == "ramp":
                dirs = (("N", "S"), ("W", "E"))[k % 2]
            elif sub in W.CROSSINGS:
                dirs = (("W", "E"), ("N", "S"))[k % 2]
            else:
                continue
            for d in dirs:
                out.add((tx + STEP[d][0], ty + STEP[d][1]))
    return out


def walk_regions_props(layout, props: Mapping[Tuple[int, int], str]) -> Dict[Tuple[int, int], int]:
    """walk_regions から、通れない上物（木・大岩）のマスを抜いたつながり。"""
    from water_autotile import OPP, SIDES, STEP, entry, walk_regions, world_sides
    base = walk_regions(layout)
    cells = {c for c in base if not blocks(props.get(c))}
    sides = {c: world_sides(*entry(layout[c[1]][c[0]])) for c in cells}
    comp: Dict[Tuple[int, int], int] = {}
    n = 0
    for c in sorted(cells):
        if c in comp:
            continue
        comp[c] = n
        stack = [c]
        while stack:
            a = stack.pop()
            for d in SIDES:
                b = (a[0] + STEP[d][0], a[1] + STEP[d][1])
                if b not in cells or b in comp:
                    continue
                e = sides[a][d]
                if e[0] == "G" and e[1] == e[2] and e == sides[b][OPP[d]]:
                    comp[b] = n
                    stack.append(b)
        n += 1
    return comp


def pick_variant(family: str, cell: Tuple[int, int], seed: int, props: Mapping[Tuple[int, int], str]) -> str:
    """種類の中の変種を選ぶ。seed とマスで決まる順に並べ、まわり 8 マスにもう置いた変種は避ける（全部埋まっていれば先頭）。"""
    tx, ty = cell
    near = {props.get((tx + dx, ty + dy)) for dx in (-1, 0, 1) for dy in (-1, 0, 1) if dx or dy}
    names = PROP_FAMILIES[family]
    order = sorted(names, key=lambda n: W._hash(tx, ty, 140 + names.index(n), seed))
    for n in order:
        if n not in near:
            return n
    return order[0]


def place_cover(layout, seed: int = 0, forest: float = 0.12, trees: float = 0.06, tall: float = 0.12,
                bush: float = 0.04, rocks: float = 0.04) -> Dict[Tuple[int, int], str]:
    """平らなマス（草原・高台）に遮蔽物を散らす。マス → 上物 ID。引数は置けるマスのうちの割合の目安。

    - 林と背の高い草は低周波のノイズの順位で選ぶので、ばらばらに散らずにまとまる。単木は林のふち（順位が林のすぐ下）。
    - 種類の中の変種は pick_variant で選ぶ（まわり 8 マスと同じ変種を避ける）。
    - 岩は崖・高い崖・段の変わる崖のとなりに 4 倍寄りやすい。
    - 坂・橋・浅瀬の出入り口のマスには置かない。
    - 通れない上物（木・大岩）は、置くと歩けるつながりが分かれるなら置かない（つながりの数を増やさない）。
    """
    from water_autotile import STEP, entry
    mh, mw = len(layout), len(layout[0])
    clear = _keep_clear(layout)
    noise_f = _hash_noise((mw + 2, mh + 2, 1), 2.6, seed + 11)[:, :, 0]
    noise_g = _hash_noise((mw + 2, mh + 2, 1), 2.2, seed + 23)[:, :, 0]
    cliffy = set()
    for ty in range(mh):
        for tx in range(mw):
            if entry(layout[ty][tx])[0].split(":")[0] in ("cliff", "cliff2", "step"):
                for d in STEP.values():
                    cliffy.add((tx + d[0], ty + d[1]))
    cells = [(tx, ty) for ty in range(mh) for tx in range(mw)
             if (tx, ty) not in clear and flat_level(*entry(layout[ty][tx])) is not None]
    if not cells:
        return {}

    def rank(noise):
        v = np.array([noise[c] for c in cells])
        order = np.argsort(np.argsort(v, kind="stable"), kind="stable")
        return {c: (o + 0.5) / len(cells) for c, o in zip(cells, order)}

    rf, rg = rank(noise_f), rank(noise_g)
    props: Dict[Tuple[int, int], str] = {}
    want_regions = len(set(walk_regions_props(layout, {}).values()))
    for tx, ty in cells:
        c = (tx, ty)
        h = W._hash(tx, ty, 101, seed)
        family = None
        if rf[c] >= 1 - forest:
            family = "forest"
        elif rf[c] >= 1 - forest - trees * 1.6 and h < 0.62:
            family = "tree"
        elif rg[c] >= 1 - tall:
            family = "tall"
        elif h < rocks * (4 if c in cliffy else 1):
            family = "rocks_small" if W._hash(tx, ty, 104, seed) < 0.7 else "rock_large"
        elif h > 1 - bush:
            family = "bush"
        if family is None:
            continue
        pick = pick_variant(family, c, seed, props)
        props[c] = pick
        if blocks(pick) and len(set(walk_regions_props(layout, props).values())) > want_regions:
            del props[c]
    return props


def place_on(field: np.ndarray, layout, props: Mapping[Tuple[int, int], str],
             cache: Dict[str, np.ndarray] | None = None) -> np.ndarray:
    """組み上げた地形（build_srpg_water_v2.assemble の結果）に上物を重ねた配列。"""
    from water_autotile import entry
    cache = {} if cache is None else cache
    tops = []
    for (tx, ty), pid in props.items():
        lv = flat_level(*entry(layout[ty][tx]))
        if lv is None:
            raise ValueError(f"prop {pid} on a cell that is not flat ({tx},{ty})")
        if pid not in cache:
            cache[pid] = PROP_BUILDERS[pid]()
        tops.append(surface_z(lv) + cache[pid].shape[2])
    out = field
    if tops and max(tops) > field.shape[2]:
        out = np.zeros(field.shape[:2] + (max(tops),), field.dtype)
        out[:, :, :field.shape[2]] = field
    else:
        out = field.copy()
    for (tx, ty), pid in props.items():
        p = cache[pid]
        z = surface_z(flat_level(*entry(layout[ty][tx])))
        sl = (slice(tx * T, (tx + 1) * T), slice(ty * T, (ty + 1) * T), slice(z, z + p.shape[2]))
        out[sl] = np.where(p > 0, p, out[sl])
    return out


__all__ = [n for n in dir() if not n.startswith("__")]
