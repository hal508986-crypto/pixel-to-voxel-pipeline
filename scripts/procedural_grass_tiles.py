"""草原タイル v2（24 vox/tile・数式）。初期の tile_grass_plain / tile_grass_flowers / tile_meadow_h1 の作り直し。

初期版（srpg_terrain_builder.py）は残したまま、新 ID `*_v2` を追加する。座標契約は同じ:
24×24 vox（1.0 m）、土台 12 vox（0.5 m）、歩行面は z=12 の面（GLB の Y=0.0、`top_z_vox=12`）。

初期版から変えた点（評価基準と比較結果は docs/research/grass-tiles-v2/README.md）:
- 模様はすべて 24 周期のノイズ（`periodic_noise`）。同じタイルを並べても継ぎ目が出ず、外周の暗い縁取りも作らない。
- 上面は 1 vox ごとの乱数ではなく、低〜中周波の明暗パッチ（5 階調）。
- 草の房を歩行面の上に 1〜2 vox（4〜8 cm）積む。中央の歩行帯（半径 WALK_RADIUS）は 1 vox までで疎にする。
  房の周囲の地面は 1 段暗くして接地の陰を焼き込む（ガイドライン §8-5 の局所 AO の考え方）。
- 側面は「草の垂れ（長さ不揃い）→ 根の層 → うねる土の 3 層 → 2×2 前後の小石の塊」。
- plain と flowers は外周 2 vox が完全一致（混ぜて並べても継ぎ目なし）。花は内側だけに咲かせる。
- 草の色は暗→明の順に並べた 5 階調。EnvFX の grass sidecar はこの順の配列を渡すと、風で隣の階調へずれる。

色は名前→パレット番号の辞書 `c` を引数で受ける（ガイドライン §4）。`make_palette()` が既定の辞書と RGB 表を返す。
共通の色名（grass_dk など）は SRPG_PALETTE と同じ RGB にして、既存の木・道タイルと色を揃えている。
"""
from __future__ import annotations

from typing import Callable, Dict, List, Sequence, Tuple

import numpy as np

T = 24            # 1 マス = 24 vox = 1.0 m
S = 12            # 土台の厚み（0.5 m）。歩行面は z = S の面
DECOR_MAX = 2     # 歩行面より上の飾り（房・花・石）の最大高さ
WALK_RADIUS = 5.0  # 中央の歩行帯（キャラクターの足元）

GRASS_V2_COLORS: Dict[str, Tuple[int, int, int]] = {
    # 低地の草（暗→明。grass_dk/mid/hi は SRPG_PALETTE と同値）
    "grass_deep": (40, 84, 62),
    "grass_dk": (54, 104, 72),
    "grass_mid": (78, 138, 86),
    "grass_hi": (114, 174, 102),
    "grass_sun": (156, 204, 112),
    # 高地の草（meadow_dk/mid/hi は SRPG_PALETTE と同値）
    "meadow_deep": (70, 110, 62),
    "meadow_dk": (92, 136, 72),
    "meadow_mid": (130, 172, 88),
    "meadow_hi": (170, 204, 114),
    "meadow_sun": (204, 226, 146),
    "straw_dk": (170, 150, 90),
    "straw_hi": (214, 198, 130),
    # 花（flower_yel/wht/pnk は SRPG_PALETTE と同値）
    "flower_yel": (246, 224, 116),
    "flower_yel_dk": (214, 170, 64),
    "flower_wht": (248, 246, 248),
    "flower_wht_sh": (204, 204, 224),
    "flower_pnk": (240, 142, 162),
    "flower_pnk_dk": (196, 96, 128),
    "flower_blu": (126, 152, 228),
    # 土・石（SRPG_PALETTE と同値）
    "dirt_deep": (74, 52, 44),
    "dirt_dk": (104, 74, 56),
    "dirt_mid": (138, 102, 74),
    "dirt_hi": (172, 134, 98),
    "stone_deep": (56, 62, 76),
    "stone_dk": (88, 96, 112),
    "stone_mid": (132, 140, 154),
    "stone_hi": (178, 184, 194),
}

LOW_GRASS = ("grass_deep", "grass_dk", "grass_mid", "grass_hi", "grass_sun")
HIGH_GRASS = ("meadow_deep", "meadow_dk", "meadow_mid", "meadow_hi", "meadow_sun")
ENVFX_GRASS_SHADES = {
    "tile_grass_plain_v2": LOW_GRASS,
    "tile_grass_plain_v2b": LOW_GRASS,
    "tile_grass_plain_v2c": LOW_GRASS,
    "tile_grass_flowers_v2": LOW_GRASS,
    "tile_meadow_h1_v2": HIGH_GRASS,
    **{f"tile_grass_{n}_v2": LOW_GRASS for n in ("clover", "pebbles", "bare", "dry")},
    "tile_grass_plain_v2d": LOW_GRASS, "tile_grass_plain_v2e": LOW_GRASS, "tile_grass_plain_v2f": LOW_GRASS,
    "tile_grass_flowers_v2b": LOW_GRASS,
}


def make_palette() -> Tuple[Dict[str, int], List[Tuple[int, int, int]]]:
    """(名前→パレット番号 1..N, 番号順の RGB 表)。"""
    names = list(GRASS_V2_COLORS)
    return {n: i + 1 for i, n in enumerate(names)}, [GRASS_V2_COLORS[n] for n in names]


def luminance(rgb: Sequence[int]) -> float:
    r, g, b = rgb
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def envfx_grass_palette(asset_id: str) -> List[List[int]]:
    """EnvFX grass sidecar の palette（暗→明の順。風で隣の階調へずれる）。"""
    return [list(GRASS_V2_COLORS[n]) for n in ENVFX_GRASS_SHADES[asset_id]]


# ---------------------------------------------------------------------------
# 24 周期のハッシュとノイズ（同じ seed なら同じ形。タイルの端で必ず繋がる）
# ---------------------------------------------------------------------------
def _hash(ix, iy, iz, seed: int) -> np.ndarray:
    v = (np.asarray(ix, dtype=np.int64) * 73856093) ^ (np.asarray(iy, dtype=np.int64) * 19349663) \
        ^ (np.asarray(iz, dtype=np.int64) * 83492791) ^ (seed * 2654435761)
    v = ((v ^ (v >> 13)) & 0xFFFFFFFF) * 1274126177   # 32bit に落としてから掛ける（int64 で溢れない）
    return ((v ^ (v >> 16)) & 0xFFFF) / 65536.0


def periodic_noise(X, Y, cell: int, seed: int, period: int = T, Z=None) -> np.ndarray:
    """格子 `cell` の値ノイズ（0..1）。`period` で割り切れる格子なので X, Y が period ごとに繰り返す。"""
    n = period // cell
    gx, gy = np.asarray(X, float) / cell, np.asarray(Y, float) / cell
    ix, iy = np.floor(gx).astype(np.int64), np.floor(gy).astype(np.int64)
    fx, fy = gx - ix, gy - iy
    fx, fy = fx * fx * (3 - 2 * fx), fy * fy * (3 - 2 * fy)
    iz = 0 if Z is None else np.asarray(Z)
    h = lambda a, b: _hash(a % n, b % n, iz, seed)
    top = h(ix, iy) + (h(ix + 1, iy) - h(ix, iy)) * fx
    bot = h(ix, iy + 1) + (h(ix + 1, iy + 1) - h(ix, iy + 1)) * fx
    return top + (bot - top) * fy


def _fbm(X, Y, seed: int) -> np.ndarray:
    return 0.5 * periodic_noise(X, Y, 12, seed) + 0.3 * periodic_noise(X, Y, 6, seed + 1) \
        + 0.2 * periodic_noise(X, Y, 3, seed + 2)


_BAYER = np.array([[0.0, 0.5], [0.75, 0.25]]) - 0.375


def _xy():
    return np.meshgrid(np.arange(T), np.arange(T), indexing="ij")


# ---------------------------------------------------------------------------
# 上面・房・側面
# ---------------------------------------------------------------------------
def _edge_weight() -> np.ndarray:
    """外周 2 vox で 1、内側 4 vox 以上で 0。変種の内側だけを差し替えるための重み。"""
    X, Y = _xy()
    e = np.minimum(np.minimum(X, T - 1 - X), np.minimum(Y, T - 1 - Y))
    return np.clip((4 - e) / 3.0, 0.0, 1.0)


def _surface_bands(seed: int, cuts=(0.33, 0.44, 0.58, 0.69), variant_seed: int | None = None) -> np.ndarray:
    """上面の階調番号 0..4（明暗パッチ＋境界だけ 2×2 ディザ）。variant_seed は外周を保ったまま内側を変える。"""
    X, Y = _xy()
    v = _fbm(X, Y, seed)
    if variant_seed is not None:
        w = _edge_weight()
        alt = _fbm(X, Y, variant_seed)
        alt = alt - alt.mean() + v.mean()      # 明るさの総量は基準タイルに揃える（変種だけ明るい／暗いマスにしない）
        v = w * v + (1 - w) * alt
    v = v + 0.05 * _BAYER[X % 2, Y % 2]
    return np.digitize(v, cuts)


def _tufts(seed: int, density: float, tall: float,
           variant_seed: int | None = None) -> List[Tuple[int, int, int]]:
    """房の (x, y, 高さ) の列。6 vox セルごとに 1 候補（24 周期で回り込む）。
    variant_seed は内側 2×2 セル（外周に届かない房）だけを差し替える。"""
    shapes = (
        ((0, 0, 2), (1, 0, 1), (0, 1, 1)),
        ((0, 0, 2), (-1, 0, 1), (0, -1, 1), (1, 1, 1)),
        ((0, 0, 2), (1, 1, 1)),
        ((0, 0, 1), (1, 1, 1), (-1, -1, 1)),
        ((0, 0, 2), (1, 0, 2), (0, 1, 1), (-1, 0, 1)),
    )
    out = []
    base = seed
    for cx in range(4):
        for cy in range(4):
            seed = variant_seed if (variant_seed is not None and 1 <= cx <= 2 and 1 <= cy <= 2) else base
            r = _hash(cx, cy, 1, seed)
            x0 = cx * 6 + 1 + int(_hash(cx, cy, 2, seed) * 4)
            y0 = cy * 6 + 1 + int(_hash(cx, cy, 3, seed) * 4)
            inner = np.hypot(x0 + 0.5 - T / 2, y0 + 0.5 - T / 2) < WALK_RADIUS + 1.5
            if r > (0.25 if inner else density):
                continue
            shape = shapes[int(_hash(cx, cy, 4, seed) * len(shapes))]
            short = inner or _hash(cx, cy, 5, seed) > tall
            for dx, dy, h in shape:
                x, y = x0 + dx, y0 + dy
                if np.hypot(x % T + 0.5 - T / 2, y % T + 0.5 - T / 2) < WALK_RADIUS:
                    if inner and (dx, dy) == (0, 0):
                        out.append((x % T, y % T, 1))
                    continue
                out.append((x % T, y % T, 1 if short else h))
    return out


def _soil(g: np.ndarray, c: Dict[str, int], shades: Sequence[str], seed: int, rocky: float) -> None:
    """側面（z < S-1）: 草の垂れ → 根 → うねる 3 層 → 小石の塊。"""
    X, Y = _xy()
    drip = 1 + np.clip((periodic_noise(X, Y, 3, seed + 10) * 3.4).astype(int), 0, 2)
    drip = np.where(periodic_noise(X, Y, 2, seed + 11) > 0.82, drip + 1, drip)        # ときどき長い垂れ
    b1 = 7 + np.round((periodic_noise(X, Y, 6, seed + 12) - 0.5) * 3).astype(int)    # dirt_mid / dirt_dk
    b2 = 3 + np.round((periodic_noise(X, Y, 8, seed + 13) - 0.5) * 3).astype(int)    # dirt_dk / dirt_deep
    for z in range(S - 1):
        speck = periodic_noise(X, Y, 3, seed + 20, Z=z) > 0.72
        layer = np.where(z >= b1, np.where(speck, c["dirt_hi"], c["dirt_mid"]),
                         np.where(z >= b2, np.where(speck, c["dirt_mid"], c["dirt_dk"]),
                                  np.where(speck & (z > 0), c["dirt_dk"], c["dirt_deep"])))
        root = (z == S - 2 - drip) | ((z == S - 3 - drip) & (periodic_noise(X, Y, 2, seed + 21) > 0.6))
        layer = np.where(root, c["dirt_hi"], layer)
        hang = z >= S - 1 - drip
        layer = np.where(hang, np.where(z == S - 1 - drip, c[shades[0]], c[shades[1]]), layer)
        g[:, :, z] = layer
    # 小石: 4×4×3 のセルに 1 個、2×2×(1〜2) の塊（上が明るく下が暗い）
    for cx in range(6):
        for cy in range(6):
            for cz in range(3):
                if _hash(cx, cy, cz, seed + 30) > rocky:
                    continue
                x0, y0 = cx * 4 + int(_hash(cx, cy, cz, seed + 31) * 2), cy * 4 + int(_hash(cx, cy, cz, seed + 32) * 2)
                z0 = 1 + cz * 3
                hgt = 1 + int(_hash(cx, cy, cz, seed + 33) * 2)
                for dz in range(hgt):
                    col = c["stone_hi"] if dz == hgt - 1 else c["stone_mid"]
                    g[x0:x0 + 2, y0:y0 + 2, z0 + dz] = col
                g[x0, y0, z0] = c["stone_dk"]


def _grass_tile(c: Dict[str, int], shades: Sequence[str], seed: int, density: float, tall: float,
                rocky: float, variant_seed: int | None = None, tuft_lo: int = 3) -> Tuple[np.ndarray, np.ndarray]:
    """(タイル配列, 上面の階調番号)。variant_seed を渡すと外周 2 vox と側面を保ったまま内側だけ変わる。"""
    g = np.zeros((T, T, S + DECOR_MAX), dtype=np.uint8)
    _soil(g, c, shades, seed, rocky)
    band = _surface_bands(seed, variant_seed=variant_seed)
    tufts = _tufts(seed, density, tall, variant_seed=variant_seed)
    shadow = np.zeros((T, T), bool)
    for x, y, _ in tufts:
        for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
            shadow[(x + dx) % T, (y + dy) % T] = True
    for x, y, _ in tufts:
        shadow[x, y] = False
    band = np.where(shadow, np.maximum(band - 1, 0), band)
    lut = np.array([c[n] for n in shades], dtype=np.uint8)
    g[:, :, S - 1] = lut[band]
    for x, y, h in tufts:
        if h == 2:
            g[x, y, S] = c[shades[tuft_lo]]
            g[x, y, S + 1] = c[shades[4]]
        else:
            g[x, y, S] = c[shades[4]] if _hash(x, y, 7, seed) > 0.55 else c[shades[tuft_lo]]
    return g, band


# ---------------------------------------------------------------------------
# 3 種のタイル
# ---------------------------------------------------------------------------
PLAIN_SEED = 4101
PLAIN_VARIANTS = {"a": None, "b": 4111, "c": 4121,   # 同じ外周・側面で内側の模様だけ違う（並べたときの繰り返し対策）
                  "d": 4171, "e": 4141, "f": 4191}


def build_grass_plain_v2(c: Dict[str, int], variant: str = "a") -> np.ndarray:
    g, _ = _grass_tile(c, LOW_GRASS, PLAIN_SEED, density=0.85, tall=0.75, rocky=0.10,
                       variant_seed=PLAIN_VARIANTS[variant])
    return g


def _flower(g, c, x, y, kind):
    """茎（z=S）＋花（z=S+1）。daisy は十字の花びら＋黄色い芯。"""
    g[x, y, S] = c["grass_dk"]
    if kind == "daisy":
        g[x, y, S + 1] = c["flower_yel"]
        for dx, dy, col in ((1, 0, "flower_wht"), (0, 1, "flower_wht"), (-1, 0, "flower_wht_sh"), (0, -1, "flower_wht_sh")):
            g[x + dx, y + dy, S + 1] = c[col]
    else:
        top = {"yellow": "flower_yel", "pink": "flower_pnk", "blue": "flower_blu"}[kind]
        g[x, y, S + 1] = c[top]
        low = {"yellow": "flower_yel_dk", "pink": "flower_pnk_dk", "blue": "grass_hi"}[kind]
        g[x + 1, y, S] = c[low]     # 花の下の葉・つぼみ


def build_grass_flowers_v2(c: Dict[str, int]) -> np.ndarray:
    """plain と同じ土台・外周＋内側に花の群生（種類ごとにまとまって咲く）。"""
    g = build_grass_plain_v2(c)   # 外周・側面・房は plain と同一
    clusters = ((5, 6, "daisy"), (17, 5, "yellow"), (6, 17, "pink"), (17, 17, "blue"), (12, 19, "yellow"))
    offsets = ((0, 0), (2, 1), (-1, 2), (1, -2), (3, 3), (-2, -1))
    for i, (cx, cy, kind) in enumerate(clusters):
        n = 3 + int(_hash(i, 0, 8, PLAIN_SEED) * 3)
        for dx, dy in offsets[:n]:
            x, y = cx + dx, cy + dy
            if not (3 <= x < T - 4 and 3 <= y < T - 4):
                continue
            if np.hypot(x + 0.5 - T / 2, y + 0.5 - T / 2) < WALK_RADIUS + 1:
                continue
            g[x - 1:x + 2, y - 1:y + 2, S:] = 0           # 房と重なる所は花を優先
            _flower(g, c, x, y, "daisy" if kind == "daisy" and (dx + dy) % 2 == 0 else
                    ("yellow" if kind == "daisy" else kind))
            g[x, y, S - 1] = c["grass_dk"]                 # 根元の陰
    return g


def build_meadow_h1_v2(c: Dict[str, int]) -> np.ndarray:
    """高地の草原: 明るい黄緑・低い房・枯れ草・クローバー・地面から覗く石。"""
    seed = 4319
    g, band = _grass_tile(c, HIGH_GRASS, seed, density=0.7, tall=0.8, rocky=0.22, tuft_lo=2)   # 明るい地面に埋もれないよう房の根元を 1 段暗く
    X, Y = _xy()
    # クローバーの群落（暗い葉のロゼット＋白い花）
    for k, (cx, cy) in enumerate(((5, 17), (18, 8))):
        d = np.hypot(X - cx, Y - cy)
        leaf = (d < 2.6) & (_hash(X, Y, k, seed) > 0.2)
        g[:, :, S - 1] = np.where(leaf & (g[:, :, S] == 0), c["meadow_dk"], g[:, :, S - 1])
        for dx, dy in ((0, 0), (2, 1), (-1, -2)):
            g[cx + dx, cy + dy, S:] = 0
            g[cx + dx, cy + dy, S] = c["flower_wht"]
    # 枯れ草の房（straw）
    for i, (x, y) in enumerate(((3, 4), (20, 15), (9, 21), (21, 21))):
        g[x - 1:x + 2, y - 1:y + 2, S:] = 0
        g[x, y, S] = c["straw_dk"]
        g[x, y, S + 1] = c["straw_hi"]
        g[x + 1, y + 1, S] = c["straw_hi"]   # 斜めに 1 本（箱に見えないように）
    # 地面から覗く石（3×2、1 vox 突出）
    for x0, y0 in ((15, 18), (4, 9)):
        g[x0:x0 + 3, y0:y0 + 2, S:] = 0
        g[x0:x0 + 3, y0:y0 + 2, S - 1] = c["stone_mid"]
        g[x0:x0 + 2, y0:y0 + 2, S] = c["stone_hi"]
        g[x0 + 2, y0, S] = c["stone_mid"]
        g[x0 - 1, y0:y0 + 2, S - 1] = c["meadow_deep"]
    return g


# ---------------------------------------------------------------------------
# 飾りの変種（どれも平地の変種の上に内側だけ足す。外周 2 vox・側面・風の 5 色は平地と同じ）
# ---------------------------------------------------------------------------
INNER = (3, T - 3)   # 飾りを置いてよい範囲（外周 3 vox は平地のまま）


def _inner_mask() -> np.ndarray:
    X, Y = _xy()
    return (X >= INNER[0]) & (X < INNER[1]) & (Y >= INNER[0]) & (Y < INNER[1])


def _clear_above(g: np.ndarray, x: int, y: int, r: int = 0) -> None:
    g[x - r:x + r + 1, y - r:y + r + 1, S:] = 0


def _off_walk(x: float, y: float, extra: float = 1.0) -> bool:
    return np.hypot(x + 0.5 - T / 2, y + 0.5 - T / 2) >= WALK_RADIUS + extra


def build_grass_clover_v2(c: Dict[str, int]) -> np.ndarray:
    """クローバーの群落: 暗い 3 つ葉のロゼットが 3 か所に低く広がり、白い花がぽつぽつ。"""
    seed = 4211
    g = build_grass_plain_v2(c, "e")
    X, Y = _xy()
    inner = _inner_mask()
    for k, (cx, cy, r) in enumerate(((6.5, 16.5, 3.2), (17.0, 7.0, 2.8), (16.5, 17.5, 2.4))):
        d = np.hypot(X + 0.5 - cx, Y + 0.5 - cy) + 0.9 * (periodic_noise(X, Y, 3, seed + k) - 0.5)
        leaf = inner & (d < r)
        g[:, :, S - 1] = np.where(leaf, np.where((X + Y + k) % 3 == 0, c["grass_mid"], c["grass_dk"]), g[:, :, S - 1])
        g[:, :, S:] = np.where(leaf[:, :, None], 0, g[:, :, S:])
        bump = leaf & (_hash(X, Y, 40 + k, seed) > 0.62) & (d < r - 0.6)       # 葉が 1 段持ち上がる所
        g[:, :, S] = np.where(bump, c["grass_deep"], g[:, :, S])
        for j in range(3):                                                     # 白い花（芯は黄）
            fx = int(cx + (_hash(k, j, 50, seed) - 0.5) * r * 1.4)
            fy = int(cy + (_hash(k, j, 51, seed) - 0.5) * r * 1.4)
            if inner[fx, fy] and _off_walk(fx, fy):
                g[fx, fy, S] = c["grass_dk"]
                g[fx, fy, S + 1] = c["flower_wht"] if j else c["flower_yel"]
    return g


def build_grass_pebbles_v2(c: Dict[str, int]) -> np.ndarray:
    """地面から小石が覗く草地: 2〜4 vox の平たい石が 5 個、日の当たる側が明るく、根元に土の陰。"""
    seed = 4221
    g = build_grass_plain_v2(c, "f")
    stones = ((5, 6, 3, 2), (16, 4, 2, 2), (18, 15, 3, 3), (7, 17, 2, 2), (12, 19, 2, 1))
    for i, (x0, y0, w, h) in enumerate(stones):
        g[x0 - 1:x0 + w + 1, y0 - 1:y0 + h + 1, S:] = 0
        g[x0 - 1, y0:y0 + h, S - 1] = c["dirt_dk"]                      # 西の陰
        g[x0:x0 + w, y0 - 1, S - 1] = c["grass_deep"]                   # 南の陰
        g[x0:x0 + w, y0:y0 + h, S - 1] = c["stone_dk"]
        raised = (w * h >= 4) and _off_walk(x0 + w / 2, y0 + h / 2, 0.0)
        if raised:
            g[x0:x0 + w, y0:y0 + h, S] = c["stone_mid"]
            g[x0 + w - 1, y0 + h - 1, S] = c["stone_hi"]                # 北東の角が光る
            if _hash(i, 0, 60, seed) > 0.5:
                g[x0, y0 + h - 1, S] = c["grass_hi"]                    # 石の上に草がかかる
        else:
            g[x0:x0 + w, y0:y0 + h, S - 1] = c["stone_mid"]
            g[x0 + w - 1, y0 + h - 1, S - 1] = c["stone_hi"]
    return g


def build_grass_bare_v2(c: Dict[str, int]) -> np.ndarray:
    """踏み跡の草地: 小さな土の露出（上面の 1 割未満）とその縁の短い草、小石 2 つ。"""
    seed = 4231
    g = build_grass_plain_v2(c, "b")
    X, Y = _xy()
    d = np.hypot((X + 0.5 - 14.5) / 1.25, Y + 0.5 - 10.0) + 1.6 * (periodic_noise(X, Y, 3, seed) - 0.5)
    soil = _inner_mask() & (d < 3.1)
    rim = _inner_mask() & (d >= 3.1) & (d < 4.2)
    dither = (X + 2 * Y) % 3 == 0
    g[:, :, S - 1] = np.where(soil, np.where(dither, c["dirt_hi"], c["dirt_mid"]), g[:, :, S - 1])
    g[:, :, S - 1] = np.where(rim, c["grass_deep"], g[:, :, S - 1])
    g[:, :, S:] = np.where((soil | rim)[:, :, None], 0, g[:, :, S:])
    for x, y in ((13, 9), (16, 11)):
        if soil[x, y]:
            g[x, y, S - 1] = c["stone_mid"]
    for x, y in np.argwhere(rim & (_hash(X, Y, 70, seed) > 0.72)):     # 縁に短い草
        if _off_walk(x, y, 0.0):
            g[x, y, S] = c["grass_hi"]
    return g


def build_grass_dry_v2(c: Dict[str, int]) -> np.ndarray:
    """枯れ草まじり: 黄みの枯れ草の房 6 つと、その足元の色あせた地面。"""
    seed = 4241
    g = build_grass_plain_v2(c, "c")
    X, Y = _xy()
    spots = ((5, 5), (18, 5), (4, 13), (19, 13), (8, 19), (16, 19))
    for i, (x, y) in enumerate(spots):
        d = np.hypot(X - x, Y - y)
        faded = _inner_mask() & (d < 1.8) & (_hash(X, Y, 80 + i, seed) > 0.35)
        g[:, :, S - 1] = np.where(faded, c["grass_hi"], g[:, :, S - 1])
        _clear_above(g, x, y, 1)
        g[x, y, S] = c["straw_dk"]
        g[x, y, S + 1] = c["straw_hi"]
        dx, dy = ((1, 0), (0, 1), (-1, 0), (0, -1))[int(_hash(i, 0, 81, seed) * 4)]
        g[x + dx, y + dy, S] = c["straw_hi"]                       # 1 本倒れる（箱に見えないように）
    return g


def build_grass_flowers_v2b(c: Dict[str, int]) -> np.ndarray:
    """花の散る草地: 群生ではなく白・青・桃の小花が 1 本ずつ散る（flowers_v2 と並べても同じ模様にならない）。"""
    seed = 4251
    g = build_grass_plain_v2(c, "d")
    kinds = ("daisy_s", "blue", "pink", "daisy_s", "blue", "yellow", "daisy_s", "pink", "blue")
    n = 0
    for cx in range(4):
        for cy in range(4):
            if n >= len(kinds) or _hash(cx, cy, 90, seed) > 0.85:
                continue
            x = INNER[0] + 1 + cx * 4 + int(_hash(cx, cy, 91, seed) * 3)
            y = INNER[0] + 1 + cy * 4 + int(_hash(cx, cy, 92, seed) * 3)
            if not (INNER[0] + 1 <= x < INNER[1] - 1 and INNER[0] + 1 <= y < INNER[1] - 1) or not _off_walk(x, y):
                continue
            kind = kinds[n]
            n += 1
            _clear_above(g, x, y, 1)
            if kind == "daisy_s":
                g[x, y, S] = c["grass_dk"]
                g[x, y, S + 1] = c["flower_wht"]
                g[x + 1, y, S] = c["flower_wht_sh"]
            else:
                _flower(g, c, x, y, kind)
            g[x, y, S - 1] = c["grass_dk"]
    return g


TILE_BUILDERS: Dict[str, Callable[[Dict[str, int]], np.ndarray]] = {
    "tile_grass_plain_v2": build_grass_plain_v2,
    "tile_grass_plain_v2b": lambda c: build_grass_plain_v2(c, "b"),
    "tile_grass_plain_v2c": lambda c: build_grass_plain_v2(c, "c"),
    "tile_grass_flowers_v2": build_grass_flowers_v2,
    "tile_meadow_h1_v2": build_meadow_h1_v2,
    "tile_grass_plain_v2d": lambda c: build_grass_plain_v2(c, "d"),
    "tile_grass_plain_v2e": lambda c: build_grass_plain_v2(c, "e"),
    "tile_grass_plain_v2f": lambda c: build_grass_plain_v2(c, "f"),
    "tile_grass_clover_v2": build_grass_clover_v2,
    "tile_grass_pebbles_v2": build_grass_pebbles_v2,
    "tile_grass_bare_v2": build_grass_bare_v2,
    "tile_grass_dry_v2": build_grass_dry_v2,
    "tile_grass_flowers_v2b": build_grass_flowers_v2b,
}


# ---------------------------------------------------------------------------
# 三角形数の見積もり（Froxel の Greedy Meshing の目安。by_color=False は ColorAtlas で色をまたいで結合する場合）
# ---------------------------------------------------------------------------
def _greedy_rects(mask: np.ndarray, key: np.ndarray) -> int:
    used = np.zeros_like(mask)
    count = 0
    h, w = mask.shape
    for i in range(h):
        for j in range(w):
            if not mask[i, j] or used[i, j]:
                continue
            k = key[i, j]
            jj = j
            while jj + 1 < w and mask[i, jj + 1] and not used[i, jj + 1] and key[i, jj + 1] == k:
                jj += 1
            ii = i
            while ii + 1 < h and all(mask[ii + 1, t] and not used[ii + 1, t] and key[ii + 1, t] == k for t in range(j, jj + 1)):
                ii += 1
            used[i:ii + 1, j:jj + 1] = True
            count += 1
    return count


def estimate_greedy_triangles(g: np.ndarray, by_color: bool = True) -> int:
    occ = g > 0
    quads = 0
    for axis in range(3):
        for d in (1, -1):
            nb = np.roll(occ, -d, axis=axis)
            sl = [slice(None)] * 3
            sl[axis] = -1 if d == 1 else 0
            nb[tuple(sl)] = False
            face = occ & ~nb
            for i in range(g.shape[axis]):
                m = np.take(face, i, axis=axis)
                if m.any():
                    key = np.take(g, i, axis=axis) if by_color else np.zeros(m.shape, np.uint8)
                    quads += _greedy_rects(m, key)
    return 2 * quads
