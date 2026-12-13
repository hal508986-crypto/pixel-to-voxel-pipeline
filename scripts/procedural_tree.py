"""広葉樹を数式で3Dボクセルに直接積む（葉塊の和集合＋低周波ノイズの凹凸＋法線ベースの4階調セル陰影）。

3面図の Visual Hull は凹凸を埋めてしまうため、有機的な形（樹冠）はこの方式で作る。
T = 1タイルあたりのボクセル数。T=24 で幅36×高さ48程度（約2m）。
"""
import math
from dataclasses import dataclass

import numpy as np


@dataclass(frozen=True)
class TreeColors:
    """パレット番号（1始まり）。"""
    leaf_dark: int
    leaf_mid: int
    leaf_light: int
    leaf_high: int
    bark_dark: int
    bark_mid: int
    bark_light: int


# 葉塊: (中心x, 中心y, 中心z, 半径x, 半径y, 半径z) を T 倍して使う（中心xyは樹冠中央からのずれ）。
# 低く広い手前左・中くらいの手前右・やや高い奥右・背の高い奥左中央・頂部。
LUMPS = (
    (-0.28, -0.18, 0.95, 0.40, 0.36, 0.30),
    (0.30, -0.14, 1.05, 0.34, 0.32, 0.28),
    (0.26, 0.24, 1.25, 0.32, 0.30, 0.30),
    (-0.12, 0.14, 1.40, 0.38, 0.36, 0.38),
    (0.00, 0.00, 1.62, 0.26, 0.26, 0.24),
)


def _even(v: float) -> int:
    n = int(round(v))
    return n + (n % 2)


def _hash_noise(shape, cell: float, seed: int) -> np.ndarray:
    """格子ノイズ（0..1）。cell ボクセルごとの乱数を三線形補間する。"""
    rng = np.random.default_rng(seed)
    n = [int(math.ceil(s / cell)) + 2 for s in shape]
    lattice = rng.random(n)
    axes = [np.arange(s) / cell for s in shape]
    i0 = [a.astype(int) for a in axes]
    f = [a - i for a, i in zip(axes, i0)]
    f = [t * t * (3 - 2 * t) for t in f]
    out = 0.0
    for dx in (0, 1):
        for dy in (0, 1):
            for dz in (0, 1):
                w = (((f[0] if dx else 1 - f[0])[:, None, None])
                     * ((f[1] if dy else 1 - f[1])[None, :, None])
                     * ((f[2] if dz else 1 - f[2])[None, None, :]))
                out = out + w * lattice[np.ix_(i0[0] + dx, i0[1] + dy, i0[2] + dz)]
    return out


def _blur(a: np.ndarray, times: int) -> np.ndarray:
    k = np.ones(3) / 3
    for _ in range(times):
        for ax in range(3):
            a = np.apply_along_axis(lambda v: np.convolve(v, k, mode="same"), ax, a)
    return a


def _keep_ground_component(filled: np.ndarray) -> np.ndarray:
    """地面の幹とつながっているボクセルだけを残す（切り離された葉の粒を消す）。"""
    seen = np.zeros_like(filled)
    stack = [tuple(p) + (0,) for p in np.argwhere(filled[:, :, 0])]
    for p in stack:
        seen[p] = True
    while stack:
        x, y, z = stack.pop()
        for dx, dy, dz in ((1, 0, 0), (-1, 0, 0), (0, 1, 0), (0, -1, 0), (0, 0, 1), (0, 0, -1)):
            n = (x + dx, y + dy, z + dz)
            if 0 <= n[0] < filled.shape[0] and 0 <= n[1] < filled.shape[1] and 0 <= n[2] < filled.shape[2] \
                    and filled[n] and not seen[n]:
                seen[n] = True
                stack.append(n)
    return seen


def build_broadleaf_tree(T: int, colors: TreeColors, seed: int = 701, *, lumps=None, trunk_height: float = 0.95,
                         trunk_radius: float = 0.115, bump_amp: float = 0.34) -> np.ndarray:
    """接地(z=0)した広葉樹。戻り値は [x, y, z] のパレット番号配列（0=空）。

    lumps / trunk_height / trunk_radius / bump_amp は形状バリエーション用の任意引数（R11）。
    既定値は従来の出力と完全に同一（tests/test_procedural_tree_params.py で SHA 固定）。
    """
    W = _even(1.5 * T)
    H = int(round(2.0 * T))
    cx = cy = (W - 1) / 2
    xs, ys, zs = np.meshgrid(np.arange(W), np.arange(W), np.arange(H), indexing="ij")

    # --- 樹冠: 葉塊ごとの「1 - 正規化距離」の最大値に低周波ノイズで凹凸を足し、正なら葉
    bump = _hash_noise((W, W, H), max(2.0, T / 5), seed)
    field = np.full((W, W, H), -9.0)
    for ox, oy, oz, rx, ry, rz in (LUMPS if lumps is None else lumps):
        d = np.sqrt(((xs - (cx + ox * T)) / (rx * T)) ** 2 + ((ys - (cy + oy * T)) / (ry * T)) ** 2
                    + ((zs + 0.5 - oz * T) / (rz * T)) ** 2)
        field = np.maximum(field, 1.0 - d)
    crown = (field + (bump - 0.5) * bump_amp) > 0

    # --- 幹: 根元で広がり上で細る。樹冠の下端より少し上まで通す
    trunk = np.zeros((W, W, H), dtype=bool)
    trunk_h = int(round(trunk_height * T))
    for z in range(trunk_h):
        t = z / max(1.0, trunk_h - 1)
        flare = 0.10 * T * max(0.0, 1.0 - t / 0.28) ** 2
        r = trunk_radius * T * (1.1 - 0.35 * t) + flare
        ang = np.arctan2(ys[:, :, z] - cy, xs[:, :, z] - cx)
        rib = 0.07 * T * np.abs(np.cos(2 * ang)) * (1.0 if t < 0.3 else 0.0)
        dist = np.hypot(xs[:, :, z] - cx, ys[:, :, z] - cy)
        trunk[:, :, z] = dist <= r + rib

    filled = _keep_ground_component(crown | trunk)
    trunk &= filled
    crown = filled & ~trunk

    # --- 陰影: 占有を平滑化した勾配を法線とし、光との内積を4階調に量子化
    grad = np.gradient(_blur(filled.astype(float), max(1, int(round(T / 10)))))
    normal = -np.stack(grad, axis=-1)
    length = np.linalg.norm(normal, axis=-1)
    normal = normal / np.maximum(length, 1e-6)[..., None]
    light = np.array([0.45, -0.40, 0.80])
    light /= np.linalg.norm(light)
    shade = np.where(length > 1e-6, normal @ light, 0.3)
    under = np.clip(1.0 - (zs - 0.62 * T) / (0.35 * T), 0.0, 1.0)  # 樹冠の下側ほど暗く
    fleck = (_hash_noise((W, W, H), max(1.5, T / 10), seed + 5) - 0.5) * 0.30
    s = shade - 0.55 * under + fleck
    top_facing = normal[..., 2] > 0.72
    clump = _hash_noise((W, W, H), max(2.0, T / 4), seed + 9) > 0.56

    grid = np.zeros((W, W, H), dtype=np.uint8)
    leaf = np.where(s < 0.0, colors.leaf_dark,
                    np.where(s < 0.42, colors.leaf_mid,
                             np.where(top_facing & clump & (s > 0.5), colors.leaf_high, colors.leaf_light)))
    grid[crown] = leaf[crown]
    side = (xs - cx) * 0.55 - (ys - cy) * 0.45
    bark = np.where(side > 0.35 * T * 0.12, colors.bark_light,
                    np.where(side > -0.30 * T * 0.12, colors.bark_mid, colors.bark_dark))
    base_dark = (zs < max(2, T // 12)) & (shade < 0.2)
    bark = np.where(base_dark, colors.bark_dark, bark)
    grid[trunk] = bark[trunk]
    return grid
