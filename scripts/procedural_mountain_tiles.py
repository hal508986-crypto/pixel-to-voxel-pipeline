"""高低差のある山岳地帯バイオーム向け 24 vox/tile タイル・岩塊・建造物パック（新規20種）。

既存の `mountain_slicer.py` のような鋭角・円錐型（尖りすぎ）ではなく、
タクティクスオウガ／オクトパストラベラー風の「重厚な水平岩層（層状花崗岩）・平頂の台地・
丸みを帯びた広い尾根肩・深い渓谷・高所吊り橋・山岳狼煙台」を数式3Dボクセルで構築する。

全アセット 1タイル = 24 vox = 1.0m（段差 12 vox = 0.5m, 歩行面 Y=0.0）。
"""

from __future__ import annotations

import math
from typing import Callable, Dict, List, Tuple

import numpy as np

if __package__:
    from .procedural_field_tiles import FIELD_PALETTE
    from .srpg_terrain_builder import _add_foliage_cluster, _hash3
else:
    from procedural_field_tiles import FIELD_PALETTE
    from srpg_terrain_builder import _add_foliage_cluster, _hash3


T = 24
S = 12  # 1段 = 0.5m

# FIELD_PALETTE (1..68) に山岳専用カラー (69..82: 暖灰花崗岩・高山草原・黄金カラマツ・深い渓流・雪影) を追加
MTN_EXTRA_PALETTE: Dict[str, Tuple[int, Tuple[int, int, int]]] = {
    "granite_deep": (69, (58,   62,  72)),
    "granite_dk":   (70, (86,   90, 102)),
    "granite_mid":  (71, (118, 122, 132)),
    "granite_warm": (72, (144, 138, 130)),
    "granite_hi":   (73, (176, 174, 168)),
    "alpine_dk":    (74, (60,   92,  66)),
    "alpine_mid":   (75, (86,  124,  80)),
    "alpine_hi":    (76, (120, 156,  96)),
    "larch_deep":   (77, (132,  82,  28)),
    "larch_dk":     (78, (178, 118,  36)),
    "larch_mid":    (79, (224, 166,  52)),
    "larch_hi":     (80, (248, 214, 104)),
    "snow_deep":    (81, (168, 188, 212)),
    "rope_tan":     (82, (194, 164, 112)),
}

MTN_PALETTE = {**FIELD_PALETTE, **MTN_EXTRA_PALETTE}
C = {k: v[0] for k, v in MTN_PALETTE.items()}


def make_mountain_palette() -> List[Tuple[int, int, int]]:
    pal = [(0, 0, 0)] * 255
    for _, (slot, rgb) in MTN_PALETTE.items():
        pal[slot - 1] = rgb
    return pal


def _fill_granite_strata(g: np.ndarray, z_top: int, seed: int = 3101) -> None:
    """水平な岩層と縦の節理が美しい花崗岩の崖ベース（0..z_top-1）を塗る。"""
    W, D = g.shape[0], g.shape[1]
    for x in range(W):
        for y in range(D):
            for z in range(z_top):
                band = (z // 3)
                # 層ごとにわずかに色味・明暗を変えて立体的な地層を表現
                h = _hash3(x // 2, y // 2, band, seed)
                fissure = ((x + band * 5) % 9 == 0 and y in (0, D - 1)) or ((y + band * 7) % 9 == 0 and x in (0, W - 1))
                if z % 3 == 0 and h % 3 == 0:
                    g[x, y, z] = C["granite_deep"]
                elif fissure and z < z_top - 2:
                    g[x, y, z] = C["granite_deep"]
                elif band % 3 == 0:
                    g[x, y, z] = C["granite_dk"] if (h % 2 == 0) else C["granite_mid"]
                elif band % 3 == 1:
                    g[x, y, z] = C["granite_warm"] if (h % 3 == 0) else C["granite_mid"]
                else:
                    g[x, y, z] = C["granite_hi"] if (h % 4 == 0) else C["granite_dk"]


# ==============================================================================
# 1. 山岳地形・崖・山道・石段・渓流タイル (10種)
# ==============================================================================
def build_mtn_cliff_strata() -> np.ndarray:
    """多段積み上げ用の層状花崗岩崖ブロック（24x24x12, 上縁に控えめな苔）。"""
    g = np.zeros((T, T, S), dtype=np.uint8)
    _fill_granite_strata(g, S, seed=3101)
    for x in range(T):
        for y in range(T):
            h = _hash3(x, y, S - 1, 3107)
            if h % 4 == 0:
                g[x, y, S - 1] = C["granite_hi"]
            elif h % 7 == 0:
                g[x, y, S - 1] = C["alpine_dk"]
            else:
                g[x, y, S - 1] = C["granite_warm"] if (h % 3 == 0) else C["granite_mid"]
    return g


def build_mtn_cliff_snow() -> np.ndarray:
    """高標高の雪庇付き層状岩盤崖（24x24x12）。"""
    g = np.zeros((T, T, S), dtype=np.uint8)
    _fill_granite_strata(g, S - 2, seed=3121)
    for x in range(T):
        for y in range(T):
            h = _hash3(x, y, 5, 3127)
            g[x, y, S - 2] = C["snow_deep"] if (h % 3 == 0) else C["snow_sh"]
            g[x, y, S - 1] = C["snow_hi"] if (h % 4 != 0) else C["snow_sh"]
            # 雪庇の垂れ下がり（外周1マスだけ z=S-3 にちらほら）
            if (x in (0, T - 1) or y in (0, T - 1)) and h % 3 == 0:
                g[x, y, S - 3] = C["snow_sh"]
    return g


def build_mtn_alpine_grass() -> np.ndarray:
    """高山草原タイル（24x24x12: 層状岩盤ベース＋落ち着いたオリーブ緑の高山草＋小石）。"""
    g = np.zeros((T, T, S), dtype=np.uint8)
    _fill_granite_strata(g, S - 2, seed=3141)
    for x in range(T):
        for y in range(T):
            h = _hash3(x, y, 3, 3149)
            g[x, y, S - 2] = C["alpine_dk"] if (h % 3 != 0) else C["granite_dk"]
            if h % 17 == 0:
                g[x, y, S - 1] = C["granite_hi"]
            elif h % 13 == 0:
                g[x, y, S - 1] = C["flower_wht"] if (h % 26 == 0) else C["flower_yel"]
            elif h % 4 == 0:
                g[x, y, S - 1] = C["alpine_hi"]
            elif h % 5 == 0:
                g[x, y, S - 1] = C["alpine_dk"]
            else:
                g[x, y, S - 1] = C["alpine_mid"]
    return g


def build_mtn_rock_floor() -> np.ndarray:
    """高台の露岩フラット床（24x24x12: 尾根・見晴らし台向けの風化花崗岩）。"""
    g = np.zeros((T, T, S), dtype=np.uint8)
    _fill_granite_strata(g, S - 1, seed=3161)
    for x in range(T):
        for y in range(T):
            bx, by = x // 6, y // 6
            h = _hash3(bx, by, 7, 3167)
            h2 = _hash3(x, y, 9, 3169)
            if x % 6 == 0 or y % 6 == 0:
                g[x, y, S - 1] = C["alpine_dk"] if (h2 % 4 == 0) else C["granite_deep"]
            elif h % 3 == 0:
                g[x, y, S - 1] = C["granite_hi"] if (h2 % 4 == 0) else C["granite_warm"]
            else:
                g[x, y, S - 1] = C["granite_mid"] if (h2 % 5 != 0) else C["granite_dk"]
    return g


def build_mtn_snow_floor() -> np.ndarray:
    """山頂の雪原＆風蝕岩肌タイル（24x24x12）。"""
    g = np.zeros((T, T, S), dtype=np.uint8)
    _fill_granite_strata(g, S - 2, seed=3181)
    for x in range(T):
        for y in range(T):
            h = _hash3(x // 2, y // 2, 11, 3187)
            h2 = _hash3(x, y, 13, 3191)
            g[x, y, S - 2] = C["snow_deep"]
            # 風で雪が飛ばされた岩肌が少し覗く自然な山頂表現
            if h % 11 == 0 and h2 % 2 == 0:
                g[x, y, S - 1] = C["granite_mid"]
            elif (x + y) % 9 == 0 and h2 % 3 == 0:
                g[x, y, S - 1] = C["snow_sh"]
            else:
                g[x, y, S - 1] = C["snow_hi"] if (h2 % 5 != 0) else C["snow_sh"]
    return g


def _build_mtn_trail(dirs: Tuple[str, ...], seed: int) -> np.ndarray:
    """砂利と踏み石で組まれた山岳街道タイル（24x24x12）。"""
    g = build_mtn_alpine_grass()
    lo, hi = 5, 19
    for x in range(T):
        for y in range(T):
            in_c = (lo <= x < hi) and (lo <= y < hi)
            on_n = ("N" in dirs) and (lo <= x < hi) and (y >= lo)
            on_s = ("S" in dirs) and (lo <= x < hi) and (y < hi)
            on_e = ("E" in dirs) and (lo <= y < hi) and (x >= lo)
            on_w = ("W" in dirs) and (lo <= y < hi) and (x < hi)
            if not (in_c or on_n or on_s or on_e or on_w):
                continue
            h = _hash3(x, y, 5, seed)
            # 縁には小石の土留め
            is_edge = False
            for dx, dy in ((-1, 0), (1, 0), (0, -1), (0, 1)):
                nx, ny = x + dx, y + dy
                if 0 <= nx < T and 0 <= ny < T:
                    nc = (lo <= nx < hi) and (lo <= ny < hi)
                    nn = ("N" in dirs) and (lo <= nx < hi) and (ny >= lo)
                    ns = ("S" in dirs) and (lo <= nx < hi) and (ny < hi)
                    ne = ("E" in dirs) and (lo <= ny < hi) and (nx >= lo)
                    nw = ("W" in dirs) and (lo <= ny < hi) and (nx < hi)
                    if not (nc or nn or ns or ne or nw):
                        is_edge = True
                        break
            if is_edge:
                g[x, y, S - 1] = C["granite_dk"] if (h % 2 == 0) else C["granite_mid"]
            else:
                # 踏み石＋山砂利
                if ((x // 4 + y // 4) % 2 == 0) and (x % 4 in (1, 2)) and (y % 4 in (1, 2)):
                    g[x, y, S - 1] = C["granite_hi"] if (h % 3 == 0) else C["granite_warm"]
                else:
                    g[x, y, S - 1] = C["dirt_hi"] if (h % 4 == 0) else (C["dirt_mid"] if h % 3 != 0 else C["road_mid"])
    return g


def build_mtn_trail_straight() -> np.ndarray:
    return _build_mtn_trail(("N", "S"), seed=3201)


def build_mtn_trail_corner() -> np.ndarray:
    return _build_mtn_trail(("N", "E"), seed=3202)


def build_mtn_trail_t() -> np.ndarray:
    return _build_mtn_trail(("N", "E", "W"), seed=3203)


def build_mtn_stairs_rock() -> np.ndarray:
    """山道用の丸太縁＆切り出し花崗岩4段階段（24x24x24, y=0 が Y=0.0 -> y=23 が Y=+0.5）。"""
    g = np.zeros((T, T, S * 2), dtype=np.uint8)
    _fill_granite_strata(g[:, :, :S], S, seed=3251)
    n_steps = 4
    for x in range(T):
        for y in range(T):
            step_idx = min(n_steps - 1, (y * n_steps) // T)
            top_z = S + int(round((step_idx + 1) * (S / float(n_steps))))
            is_side_rock = (x < 3) or (x >= T - 3)
            curb_top = min(S * 2, top_z + 2) if is_side_rock else top_z
            is_log_lip = (y == (step_idx * T) // n_steps) or (y == (step_idx * T) // n_steps + 1)
            for z in range(S, curb_top):
                h = _hash3(x, y, z, 3259)
                if is_side_rock:
                    g[x, y, z] = C["alpine_dk"] if (z == curb_top - 1 and h % 4 == 0) else (C["granite_hi"] if z == curb_top - 1 else C["granite_dk"])
                elif z == top_z - 1:
                    if is_log_lip:
                        g[x, y, z] = C["bark_mid"] if (h % 3 != 0) else C["bark_dk"]
                    else:
                        g[x, y, z] = C["granite_warm"] if (h % 3 == 0) else C["dirt_hi"]
                else:
                    g[x, y, z] = C["granite_dk"] if (z % 2 == 0) else C["granite_mid"]
    return g


def build_mtn_gorge_water() -> np.ndarray:
    """白波の立つ渓谷の急流タイル（24x24x12, 歩行面より低い水面＋河床の岩）。"""
    g = np.zeros((T, T, S), dtype=np.uint8)
    water_z = S - 3
    for x in range(T):
        for y in range(T):
            h = _hash3(x, y, 5, 3301)
            for z in range(water_z):
                if z < 3:
                    g[x, y, z] = C["granite_deep"]
                elif z == water_z - 1:
                    # 急流の白波と深いエメラルドブルー
                    streak = ((x + y * 2) % 7 == 0) or (x in (1, 2, T - 2, T - 3) and h % 2 == 0)
                    if streak and h % 3 == 0:
                        g[x, y, z] = C["wat_white"]
                    elif streak:
                        g[x, y, z] = C["wat_foam"]
                    elif h % 4 == 0:
                        g[x, y, z] = C["wat_light"]
                    else:
                        g[x, y, z] = C["wat_mid"] if (h % 3 != 0) else C["wat_deep"]
                else:
                    g[x, y, z] = C["wat_deep"]
    # 渓流から頭を出す濡れた岩（1個）
    for x in range(6, 11):
        for y in range(13, 18):
            if math.hypot(x - 8.0, y - 15.0) <= 2.3:
                g[x, y, water_z - 1:water_z + 2] = C["granite_dk"]
                g[x, y, water_z + 1] = C["granite_mid"]
    return g


# ==============================================================================
# 2. 尖らない広肩の岩山・渓谷吊り橋・大滝・高山植物・狼煙台 (10種)
# ==============================================================================
def build_mtn_crag_broad() -> np.ndarray:
    """尖らない平頂・段丘型の2×2岩山アウトクロップ（48x48x30: 幅2.0m×高1.25mの重厚な台地岩）。"""
    W, D, H = 2 * T, 2 * T, 30
    g = np.zeros((W, D, H), dtype=np.uint8)
    cx, cy = (W - 1) / 2.0, (D - 1) / 2.0
    # 3段の広いテラス岩盤（下段 z=0..11, 中段 z=11..21, 上段平頂テーブル z=21..28）
    # 各段は楕円＋緩やかなノイズで「丸みのある平らな肩」を作り、絶対に尖らせない！
    for x in range(W):
        for y in range(D):
            nx = (x - cx) / 22.0
            ny = (y - cy) / 22.0
            # 低周波の自然な輪郭ゆらぎ
            ang = math.atan2(ny, nx)
            wob = 0.08 * math.sin(ang * 3.0 + 0.5) + 0.06 * math.cos(ang * 2.0 - 0.8)
            r = math.hypot(nx, ny) + wob
            # 平頂プロファイル（r <= 0.58 までフラットな高原テーブル、そこから3段テラスで降りる！）
            if r <= 0.46:
                top_z = 28
            elif r <= 0.64:
                top_z = 22 + int(round((0.64 - r) / 0.18 * 5))
            elif r <= 0.84:
                top_z = 13 + int(round((0.84 - r) / 0.20 * 7))
            elif r <= 1.00:
                top_z = 5 + int(round((1.00 - r) / 0.16 * 7))
            else:
                continue
            top_z = min(H - 1, top_z)
            for z in range(top_z):
                band = z // 4
                h = _hash3(x // 2, y // 2, band, 3401)
                if z >= top_z - 2 and top_z in (28, 22, 13):
                    # テラス上面に高山草と苔が乗る！
                    g[x, y, z] = C["alpine_hi"] if (z == top_z - 1 and h % 3 == 0) else (C["alpine_mid"] if z == top_z - 1 else C["alpine_dk"])
                elif z == top_z - 1:
                    g[x, y, z] = C["granite_hi"] if (h % 2 == 0) else C["granite_warm"]
                elif z % 4 == 0 and h % 3 == 0:
                    g[x, y, z] = C["granite_deep"]
                elif band % 2 == 0:
                    g[x, y, z] = C["granite_dk"] if (h % 2 == 0) else C["granite_mid"]
                else:
                    g[x, y, z] = C["granite_warm"] if (h % 3 == 0) else C["granite_mid"]
    return g


def build_mtn_crag_shoulder() -> np.ndarray:
    """尾根沿いに連なる2×1の丸肩岩稜ブロック（48x24x26: 緩やかな鞍部と平頂テラス）。"""
    W, D, H = 2 * T, T, 26
    g = np.zeros((W, D, H), dtype=np.uint8)
    for x in range(W):
        for y in range(D):
            u = (x - (W - 1) / 2.0) / 22.0
            v = (y - (D - 1) / 2.0) / 10.5
            # 2つの広い丸肩が緩やかに連なる尾根断面（鞍部あり、尖りゼロ！）
            h_profile = 0.85 * math.exp(-((u + 0.35) ** 2) * 1.8) + 0.72 * math.exp(-((u - 0.42) ** 2) * 2.2)
            cross = max(0.0, 1.0 - (v ** 2) * 0.92)
            raw_h = min(0.88, h_profile) * (cross ** 0.55)
            # 4 vox ごとに軽い段差テラスへ量子化して自然な層状岩盤に！
            top_z = int(round(raw_h * 24.0))
            if top_z < 3:
                continue
            top_z = min(H - 1, top_z)
            for z in range(top_z):
                band = z // 4
                h = _hash3(x // 2, y // 2, band, 3451)
                if z == top_z - 1 and abs(v) < 0.55 and h % 3 != 0:
                    g[x, y, z] = C["alpine_mid"] if (h % 2 == 0) else C["alpine_hi"]
                elif z == top_z - 1:
                    g[x, y, z] = C["granite_hi"]
                elif z % 4 == 0 and h % 3 == 0:
                    g[x, y, z] = C["granite_deep"]
                else:
                    g[x, y, z] = C["granite_warm"] if (band % 2 == 1 and h % 3 == 0) else (C["granite_mid"] if h % 2 == 0 else C["granite_dk"])
    return g


def build_mtn_crag_snow_dome() -> np.ndarray:
    """高標高の広大な雪冠ドーム岩塊（48x48x34: 尖らない雄大な丸尾根＋厚い雪帽）。"""
    W, D, H = 2 * T, 2 * T, 34
    g = np.zeros((W, D, H), dtype=np.uint8)
    cx, cy = (W - 1) / 2.0, (D - 1) / 2.0
    for x in range(W):
        for y in range(D):
            nx = (x - cx) / 22.5
            ny = (y - cy) / 22.5
            ang = math.atan2(ny, nx)
            wob = 0.07 * math.cos(ang * 3.0 - 0.4) + 0.05 * math.sin(ang * 2.0 + 1.1)
            r = math.hypot(nx, ny) + wob
            if r > 1.0:
                continue
            # 雄大で丸みのあるドーム曲線（(1 - r^2)^0.45 → 頂上が広く平らで堂々とした山容！）
            dome = math.pow(max(0.0, 1.0 - r * r), 0.48)
            top_z = min(H - 1, int(round(4 + dome * 28.0)))
            for z in range(top_z):
                band = z // 4
                h = _hash3(x // 2, y // 2, band, 3501)
                snow_line = 20 + int(2.5 * math.sin(ang * 2.0))
                if z >= top_z - 3 and top_z >= snow_line:
                    g[x, y, z] = C["snow_hi"] if (z == top_z - 1 and h % 4 != 0) else (C["snow_sh"] if z >= top_z - 2 else C["snow_deep"])
                elif z % 4 == 0 and h % 3 == 0:
                    g[x, y, z] = C["granite_deep"]
                else:
                    g[x, y, z] = C["granite_hi"] if (z == top_z - 1) else (C["granite_mid"] if h % 2 == 0 else C["granite_dk"])
    return g


def build_mtn_waterfall_cliff() -> np.ndarray:
    """2段分（1.0m）の落差を一気に落ちる渓谷の大滝（24x24x36, top_z=12 -> Y=-0.5..+1.0）。"""
    H = S * 3  # 36 vox = 1.5m (bottom -0.5m -> top +1.0m!)
    g = np.zeros((T, T, H), dtype=np.uint8)
    cliff_y = 14
    half_w = 6
    cx = T // 2
    for x in range(T):
        in_chan = abs(x - (cx - 0.5)) <= half_w
        for y in range(T):
            h = _hash3(x, y, 7, 3601)
            if y >= cliff_y:
                # 上段岩壁（z=0..35）＋中央の滝落ち口（z=0..32 水流）
                if not in_chan:
                    for z in range(H):
                        if z == H - 1:
                            g[x, y, z] = C["alpine_mid"] if (h % 3 != 0) else C["granite_hi"]
                        else:
                            g[x, y, z] = C["granite_deep"] if (z % 4 == 0 and h % 2 == 0) else (C["granite_dk"] if h % 2 == 0 else C["granite_mid"])
                else:
                    for z in range(H - 3):
                        if z == H - 4:
                            g[x, y, z] = C["wat_white"] if (y <= cliff_y + 2 or h % 3 == 0) else C["wat_light"]
                        else:
                            g[x, y, z] = C["granite_dk"] if z < H - 6 else C["wat_mid"]
            else:
                # 下段滝壺（z=0..8 水面）＋両岸岩盤（z=0..11）
                if not in_chan:
                    for z in range(S):
                        g[x, y, z] = C["granite_mid"] if (z == S - 1) else (C["granite_deep"] if z % 4 == 0 else C["granite_dk"])
                else:
                    for z in range(S - 3):
                        if z == S - 4:
                            if y >= cliff_y - 5:
                                g[x, y, z] = C["wat_white"] if ((x + y) % 2 == 0) else C["wat_foam"]
                            else:
                                g[x, y, z] = C["wat_light"] if (h % 3 == 0) else C["wat_mid"]
                        else:
                            g[x, y, z] = C["wat_deep"]
            # 垂直に落ちる白い大滝カーテン（y = cliff_y-2 .. cliff_y-1, z = S-3 .. H-4）
            if in_chan and y in (cliff_y - 2, cliff_y - 1):
                for z in range(S - 3, H - 3):
                    if y == cliff_y - 2 and ((x + z) % 3 == 0):
                        continue
                    if z <= S or z >= H - 6 or ((x * 3 + z) % 5 == 0):
                        g[x, y, z] = C["wat_white"]
                    elif (x + z) % 2 == 0:
                        g[x, y, z] = C["wat_foam"]
                    else:
                        g[x, y, z] = C["wat_light"]
    return g


def build_mtn_bridge_gorge() -> np.ndarray:
    """渓谷の上空を架ける高所木製トラス吊り橋（24x24x20, top_z=12 -> 床面 Y=0.0, 下にトラス梁！）。"""
    H = S + 10
    g = np.zeros((T, T, H), dtype=np.uint8)
    y0, y1 = 4, 20
    deck_z = S - 1  # Y = 0.0 にフラット接続！
    # 下部木製トラス構造梁（空中を跨ぐ重厚な橋桁）
    g[0:T, y0 + 1:y0 + 3, deck_z - 3:deck_z] = C["bark_deep"]
    g[0:T, y1 - 3:y1 - 1, deck_z - 3:deck_z] = C["bark_deep"]
    for tx in (3, 11, 19):
        g[tx:tx + 2, y0 + 1:y1 - 1, deck_z - 3:deck_z] = C["bark_dk"]
    # 斜めトラス筋交い
    for i in range(6):
        g[3 + i:5 + i, y0 + 1:y0 + 2, deck_z - 3 - (i // 2):deck_z - 1 - (i // 2)] = C["bark_dk"]
        g[19 - i:21 - i, y0 + 1:y0 + 2, deck_z - 3 - (i // 2):deck_z - 1 - (i // 2)] = C["bark_dk"]
        g[3 + i:5 + i, y1 - 2:y1 - 1, deck_z - 3 - (i // 2):deck_z - 1 - (i // 2)] = C["bark_dk"]
        g[19 - i:21 - i, y1 - 2:y1 - 1, deck_z - 3 - (i // 2):deck_z - 1 - (i // 2)] = C["bark_dk"]
    # 踏み板（W-E X方向連続接続）
    for x in range(T):
        seam = (x % 3 == 2)
        for y in range(y0, y1):
            h = _hash3(x, y, deck_z, 3701)
            if seam:
                g[x, y, deck_z] = C["wood_dk"]
            elif y in (y0, y1 - 1):
                g[x, y, deck_z] = C["bark_dk"]
            else:
                g[x, y, deck_z] = C["wood_hi"] if (h % 4 == 0) else C["wood_mid"]
    # 欄干柱＋太いロープ＆手すり（z = deck_z+1 .. deck_z+9）
    for ry in (y0, y1 - 1):
        for px in (2, 11, 20):
            g[px:px + 2, ry:ry + 1, deck_z + 1:deck_z + 9] = C["bark_dk"]
            g[px:px + 2, ry:ry + 1, deck_z + 8:deck_z + 10] = C["wood_hi"]
        # 上段手すり＋中段ロープ
        g[0:T, ry:ry + 1, deck_z + 7:deck_z + 8] = C["wood_mid"]
        g[0:T, ry:ry + 1, deck_z + 4:deck_z + 5] = C["rope_tan"]
    return g


def build_mtn_pine_snow() -> np.ndarray:
    """高標高の雪化粧モミ・針葉樹（24x24x48, 接地 z=0）。"""
    H = 48
    g = np.zeros((T, T, H), dtype=np.uint8)
    cx = cy = (T - 1) / 2.0
    # 幹
    for z in range(16):
        rad = 2.6 if z > 3 else 3.5 - z * 0.25
        for x in range(T):
            for y in range(T):
                if math.hypot(x - cx, y - cy) <= rad:
                    g[x, y, z] = C["bark_deep"] if (x < cx) else C["bark_dk"]
    # 4段の層状針葉＋上面の積雪
    tiers = (
        (11, 22, 9.6),
        (19, 30, 8.0),
        (27, 38, 6.2),
        (35, 46, 4.0),
    )
    for z0, z1, rmax in tiers:
        for z in range(z0, z1):
            frac = (z - z0) / float(z1 - z0)
            rad = rmax * (1.0 - 0.72 * frac)
            for x in range(T):
                for y in range(T):
                    d = math.hypot(x - cx, y - cy)
                    h = _hash3(x, y, z, 3801)
                    if d <= rad + ((h % 5) - 2) * 0.35:
                        if frac > 0.62 and (z >= 24 or h % 2 == 0):
                            g[x, y, z] = C["snow_hi"] if (h % 3 != 0) else C["snow_sh"]
                        elif frac > 0.35:
                            g[x, y, z] = C["pine_hi"] if (h % 3 == 0) else C["pine_mid"]
                        else:
                            g[x, y, z] = C["pine_dk"] if (h % 2 == 0) else C["pine_deep"]
    g[11:13, 11:13, 45:48] = C["snow_hi"]
    return g


def build_mtn_larch_gold() -> np.ndarray:
    """黄金色に黄葉した高山カラマツ（24x24x44, 接地 z=0）。"""
    H = 44
    g = np.zeros((T, T, H), dtype=np.uint8)
    cx = cy = (T - 1) / 2.0
    for z in range(22):
        rad = 2.8 - z * 0.06 if z > 3 else 3.8 - z * 0.3
        for x in range(T):
            for y in range(T):
                if math.hypot(x - cx, y - cy) <= rad:
                    g[x, y, z] = C["bark_deep"] if (x < cx) else C["bark_mid"]
    larch_cols = (C["larch_deep"], C["larch_dk"], C["larch_mid"], C["larch_hi"])
    for lx, ly, lz, rx, ry, rz, sd in (
        (cx,       cy,       24.0, 9.2, 9.2, 6.0, 3851),
        (cx - 4.0, cy + 3.0, 29.0, 6.8, 6.6, 5.2, 3852),
        (cx + 4.2, cy - 2.6, 30.0, 6.8, 6.6, 5.2, 3853),
        (cx,       cy,       36.5, 6.2, 6.2, 5.6, 3854),
    ):
        _add_foliage_cluster(g, lx, ly, lz, rx, ry, rz, larch_cols, seed=sd)
    return g


def build_mtn_watchtower() -> np.ndarray:
    """山頂のランドマーク・2×2 山岳見張り櫓＆燃える狼煙台（48x48x68, 接地 z=0）。"""
    W, D, H = 2 * T, 2 * T, 68
    g = np.zeros((W, D, H), dtype=np.uint8)
    cx = cy = (W - 1) / 2.0
    # 1) 重厚な石積み基礎 (z=0..14)
    for x in range(7, W - 7):
        for y in range(7, D - 7):
            for z in range(14):
                h = _hash3(x // 3, y // 3, z // 3, 3901)
                if z % 3 == 0:
                    g[x, y, z] = C["granite_deep"]
                else:
                    g[x, y, z] = C["granite_hi"] if (z == 13 or h % 4 == 0) else (C["granite_warm"] if h % 3 == 0 else C["granite_mid"])
    # 2) 四隅の太い木柱＆筋交い (z=14..46)
    posts = (11, W - 12)
    for px in posts:
        for py in posts:
            g[px - 2:px + 3, py - 2:py + 3, 14:47] = C["bark_dk"]
            g[px - 1:px + 2, py - 1:py + 2, 14:47] = C["bark_mid"]
    # 斜め筋交い（前面・側面）
    for i in range(20):
        z = 16 + i
        u = int(round(12 + i * 1.15))
        if u + 2 < W - 11:
            g[u:u + 2, 10:12, z:z + 2] = C["wood_dk"]
            g[W - 1 - u:W + 1 - u, 10:12, z:z + 2] = C["wood_dk"]
            g[10:12, u:u + 2, z:z + 2] = C["wood_dk"]
            g[W - 12:W - 10, u:u + 2, z:z + 2] = C["wood_dk"]
    # 3) 見張りデッキ床 (z=34..37)＋腰壁欄干 (z=37..43)
    g[6:W - 6, 6:D - 6, 34:37] = C["wood_mid"]
    g[6:W - 6, 6:D - 6, 36:37] = C["wood_hi"]
    for z in range(37, 43):
        g[6:W - 6, 6:8, z] = C["wood_dk"] if z != 42 else C["wood_hi"]
        g[6:W - 6, D - 8:D - 6, z] = C["wood_dk"] if z != 42 else C["wood_hi"]
        g[6:8, 6:D - 6, z] = C["wood_dk"] if z != 42 else C["wood_hi"]
        g[W - 8:W - 6, 6:D - 6, z] = C["wood_dk"] if z != 42 else C["wood_hi"]
    # 4) 切妻の黒スレート屋根＋積雪アクセント (z=46..58)
    for k in range(12):
        z = 46 + k
        half = 20 - k * 1.4
        for x in range(W):
            for y in range(D):
                if abs(x - cx) <= half and abs(y - cy) <= half:
                    is_edge = abs(abs(x - cx) - half) < 1.2 or abs(abs(y - cy) - half) < 1.2
                    g[x, y, z] = C["snow_hi"] if (k >= 5 and (x + y) % 5 == 0) else (C["slate_mid"] if is_edge else C["slate_deep"])
    # 5) 屋根頂上の鉄製狼煙（のろし）篝火台＋燃え上がる炎！(z=57..67)
    g[20:28, 20:28, 57:60] = C["iron_dk"]
    for z in range(60, 68):
        rad = max(1.0, 3.6 - (z - 60) * 0.42)
        for x in range(19, 29):
            for y in range(19, 29):
                d = math.hypot(x - cx, y - cy)
                if d <= rad:
                    g[x, y, z] = C["ember_hi"] if (d < rad * 0.5 and z < 65) else (C["ember_mid"] if z < 66 else C["lacquer_hi"])
    return g


def build_mtn_cliff_rail() -> np.ndarray:
    """高所崖縁の丸太＆ロープ安全柵（24x24x14, X軸シームレス連結）。"""
    H = 14
    g = np.zeros((T, T, H), dtype=np.uint8)
    for px0 in (2, 18):
        g[px0:px0 + 4, 10:14, 0:13] = C["bark_deep"]
        g[px0 + 1:px0 + 3, 10:14, 0:13] = C["bark_mid"]
        g[px0:px0 + 4, 10:14, 12:14] = C["wood_hi"]
    g[0:T, 11:13, 9:11] = C["rope_tan"]
    g[0:T, 11:13, 4:6] = C["wood_dk"]
    return g


def build_mtn_stone_cairn() -> np.ndarray:
    """峠の石積みケルン＆赤い道標布（24x24x26, 接地 z=0）。"""
    H = 26
    g = np.zeros((T, T, H), dtype=np.uint8)
    cx = cy = (T - 1) / 2.0
    # 5段の積み石（下ほど広く上ほど丸くすぼまる）
    layers = (
        (0, 6, 7.2, C["granite_dk"]),
        (6, 11, 5.6, C["granite_mid"]),
        (11, 15, 4.4, C["granite_warm"]),
        (15, 19, 3.3, C["granite_hi"]),
        (19, 22, 2.2, C["granite_mid"]),
    )
    for z0, z1, rad, col in layers:
        for z in range(z0, z1):
            for x in range(T):
                for y in range(T):
                    if math.hypot(x - cx, y - cy) <= rad:
                        h = _hash3(x, y, z, 3951)
                        g[x, y, z] = C["granite_deep"] if (z == z0 and h % 3 == 0) else col
    # 頂上に立てた木の棒＆風にはためく朱色の山岳道標布
    g[11:13, 11:13, 20:26] = C["bark_dk"]
    g[13:20, 11:13, 22:25] = C["lacquer_mid"]
    g[15:21, 12:13, 21:24] = C["lacquer_hi"]
    return g


MTN_ASSET_SPECS: Tuple[Tuple[str, Callable[[], np.ndarray], float, float], ...] = (
    ("mtn_cliff_strata",    build_mtn_cliff_strata,    float(S), 0.28),
    ("mtn_cliff_snow",      build_mtn_cliff_snow,      float(S), 0.24),
    ("mtn_alpine_grass",    build_mtn_alpine_grass,    float(S), 0.20),
    ("mtn_rock_floor",      build_mtn_rock_floor,      float(S), 0.22),
    ("mtn_snow_floor",      build_mtn_snow_floor,      float(S), 0.16),
    ("mtn_trail_straight",  build_mtn_trail_straight,  float(S), 0.20),
    ("mtn_trail_corner",    build_mtn_trail_corner,    float(S), 0.20),
    ("mtn_trail_t",         build_mtn_trail_t,         float(S), 0.20),
    ("mtn_stairs_rock",     build_mtn_stairs_rock,     float(S), 0.28),
    ("mtn_gorge_water",     build_mtn_gorge_water,     float(S), 0.16),
    ("mtn_crag_broad",      build_mtn_crag_broad,      0.0,      0.34),
    ("mtn_crag_shoulder",   build_mtn_crag_shoulder,   0.0,      0.32),
    ("mtn_crag_snow_dome",  build_mtn_crag_snow_dome,  0.0,      0.28),
    ("mtn_waterfall_cliff", build_mtn_waterfall_cliff, float(S), 0.24),
    ("mtn_bridge_gorge",    build_mtn_bridge_gorge,    float(S), 0.28),
    ("mtn_pine_snow",       build_mtn_pine_snow,       0.0,      0.34),
    ("mtn_larch_gold",      build_mtn_larch_gold,      0.0,      0.34),
    ("mtn_watchtower",      build_mtn_watchtower,      0.0,      0.36),
    ("mtn_cliff_rail",      build_mtn_cliff_rail,      0.0,      0.24),
    ("mtn_stone_cairn",     build_mtn_stone_cairn,     0.0,      0.28),
)
