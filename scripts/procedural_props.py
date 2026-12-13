"""港町のプロップ（街灯・木箱・樽・井戸・屋台・桟橋・帆船・灯台）を数式で3Dボクセルに直接積む。

すべて 1タイル=24ボクセル（T=24）前提で、配列の x,y 寸法は設置面のタイル数×24 に一致させる
（プロップの原点＝設置面の中心にするため）。色は名前→パレット番号の辞書 c で受け取る。
座標: x=幅, y=奥行き（手前が y=0）, z=高さ。
"""
import math

import numpy as np

T = 24


def _grid(w, d, h):
    return np.zeros((w, d, h), dtype=np.uint8)


def _mesh(g):
    return np.meshgrid(np.arange(g.shape[0]), np.arange(g.shape[1]), np.arange(g.shape[2]), indexing="ij")


def _h(x, y, z=0, seed=0):
    v = (x * 73856093) ^ (y * 19349663) ^ (z * 83492791) ^ (seed * 2654435761)
    return ((v ^ (v >> 13)) * 1274126177) & 0xFFFF


def lamp(c) -> np.ndarray:
    """街灯: 石の台座・鉄の支柱・灯りの点いたランタン・鉄の屋根。24x24x50"""
    g = _grid(T, T, 50)
    cx = cy = (T - 1) / 2
    X, Y, Z = _mesh(g)
    r = np.hypot(X - cx, Y - cy)
    g[(r <= 4.5) & (Z < 4)] = c["stone"]
    g[(r <= 4.5) & (Z == 3)] = c["stone_l"]
    g[(r <= 1.8) & (Z >= 4) & (Z < 36)] = c["iron"]
    g[(r <= 3.0) & (Z >= 34) & (Z < 37)] = c["iron"]           # 受け皿
    box = (np.abs(X - cx) <= 4) & (np.abs(Y - cy) <= 4) & (Z >= 37) & (Z < 47)
    g[box] = c["lit"]
    corner = box & (np.abs(X - cx) >= 3.5) & (np.abs(Y - cy) >= 3.5)
    g[corner] = c["iron"]
    for k in range(5):                                           # 屋根は四角錐
        half = 5 - k
        g[(np.abs(X - cx) <= half) & (np.abs(Y - cy) <= half) & (Z == 47 + k)] = c["iron"]
    return g


def crate(c) -> np.ndarray:
    """木箱: 横板と角柱と斜め筋交い。24x24x15（15角の箱を中央に）"""
    g = _grid(T, T, 15)
    o = (T - 15) // 2
    for x in range(15):
        for y in range(15):
            for z in range(15):
                edge = sum(v in (0, 1, 13, 14) for v in (x, y, z)) >= 2
                if edge:
                    col = c["timber"]
                else:
                    on_x, on_y = x in (0, 14), y in (0, 14)
                    if on_x or on_y or z in (0, 14):
                        u = y if on_x else x
                        brace = abs(u - (z if z != 0 and z != 14 else u)) <= 0 and not (z in (0, 14))
                        col = c["timber"] if brace else (c["wood_l"] if (z // 3) % 2 else c["wood"])
                    else:
                        col = c["wood"]
                g[o + x, o + y, z] = col
    return g


def barrel(c, *, height: int = 18, base_radius: float = 6.0, bulge: float = 1.8, bands=(3, 14),
           staves: int = 12) -> np.ndarray:
    """樽: 中央がふくらむ輪郭・鉄の箍・縦の板目。24x24x18（引数は R11 の形状バリエーション用、既定は従来出力）"""
    H = height
    g = _grid(T, T, H)
    cx = cy = (T - 1) / 2
    X, Y, Z = _mesh(g)
    radius = base_radius + bulge * np.sin(np.pi * (Z + 0.5) / H)
    r = np.hypot(X - cx, Y - cy)
    body = r <= radius
    ang = np.arctan2(Y - cy, X - cx)
    stave = (np.floor((ang + np.pi) / (2 * np.pi) * staves).astype(int) % 2) == 0
    g[body] = np.where(stave, c["wood"], c["wood_l"])[body]
    band = body & (r >= radius - 1.2) & np.any([np.abs(Z - b) < 1 for b in bands], axis=0)
    g[band] = c["iron"]
    g[body & (Z == H - 1)] = c["wood_l"]
    return g


def well(c, *, ring_inner: float = 10, ring_outer: float = 15, wall_h: int = 14, post_x: float = 13,
         post_top: int = 40, roof_half: float = 14, roof_step: float = 1.4) -> np.ndarray:
    """石の井戸: 石積みの輪・水面・木の支柱と小さな切妻屋根・桶。48x48x54

    キーワード引数は R11 の形状バリエーション用（既定は従来出力と同一。高さは post_top+14）。
    """
    g = _grid(2 * T, 2 * T, post_top + 14)
    cx = cy = (2 * T - 1) / 2
    X, Y, Z = _mesh(g)
    r = np.hypot(X - cx, Y - cy)
    ang = np.arctan2(Y - cy, X - cx)
    ring = (r <= ring_outer) & (r >= ring_inner) & (Z < wall_h)
    block = np.floor((ang + np.pi) / (2 * np.pi) * 20).astype(int) + (Z // 3) % 2
    tone = np.vectorize(lambda a, z: (c["stone"], c["stone_l"], c["stone_d"])[_h(a, z // 3, 1) % 3])(block, Z)
    mortar = (Z % 3 == 0)
    g[ring] = np.where(mortar, c["stone_d"], tone)[ring]
    g[ring & (Z >= wall_h - 1)] = c["stone_l"]
    g[(r < ring_inner) & (Z <= 3)] = c["stone_d"]
    g[(r < ring_inner) & (Z == 9)] = c["deep"]
    g[(r < ring_inner) & (Z == 10)] = c["water"]
    for px in (cx - post_x, cx + post_x):                                # 支柱
        g[(np.abs(X - px) <= 1.5) & (np.abs(Y - cy) <= 1.5) & (Z >= wall_h - 1) & (Z < post_top)] = c["timber"]
    g[(np.abs(Y - cy) <= 1.5) & (np.abs(X - cx) <= post_x + 2) & (Z >= post_top - 2) & (Z < post_top + 1)] = c["timber"]  # 横木
    for k in range(10):                                           # 切妻屋根（棟はx方向）
        half = roof_half - k * roof_step
        layer = (np.abs(Y - cy) <= half) & (np.abs(X - cx) <= post_x + 4) & (Z == post_top + 1 + k)
        g[layer] = c["roof_red_l"] if k % 3 == 0 else c["roof_red"]
    g[(np.abs(X - cx) <= 0.6) & (np.abs(Y - cy) <= 0.6) & (Z >= 22) & (Z < 38)] = c["wood_l"]  # 縄
    g[(np.abs(X - cx) <= 2.5) & (np.abs(Y - cy) <= 2.5) & (Z >= 19) & (Z < 24)] = c["wood"]    # 桶
    return g


def stall(c) -> np.ndarray:
    """市場の屋台: 4本の柱・カウンター・縞の日よけ（前に傾く）・商品。72x48x56"""
    g = _grid(3 * T, 2 * T, 56)
    X, Y, Z = _mesh(g)
    for px in (6, 65):
        for py, ph in ((8, 42), (39, 52)):
            g[(np.abs(X - px) <= 1.5) & (np.abs(Y - py) <= 1.5) & (Z < ph)] = c["timber"]
    counter = (X >= 8) & (X <= 63) & (Y >= 22) & (Y <= 38)
    g[counter & (Z < 20)] = np.where(((X // 4) % 2 == 0), c["wood"], c["wood_l"])[counter & (Z < 20)]
    g[counter & (Z >= 18) & (Z < 20)] = c["wood_l"]
    for i, x0 in enumerate(range(12, 58, 9)):                     # 商品（橙と緑の山）
        col = c["orange"] if i % 2 == 0 else c["green_p"]
        g[x0:x0 + 6, 24:30, 20:25] = col
        g[x0 + 1:x0 + 5, 25:29, 25:27] = col
    for y in range(2, 44):                                        # 日よけ: 奥(y大)が高く手前(y小)へ下る
        z = int(round(40 + (y - 4) * (52 - 40) / (38 - 4)))
        z = min(z, 52)
        for x in range(0, 72):
            col = c["awn_red"] if (x // 6) % 2 == 0 else c["awn_white"]
            g[x, y, z:z + 2] = col
    for x in range(0, 72):                                        # 手前の縁の波形の垂れ
        col = c["awn_red"] if (x // 6) % 2 == 0 else c["awn_white"]
        drop = 4 if (x % 6) in (1, 2, 3, 4) else 2
        g[x, 2:4, max(0, 40 - drop):41] = col
    return g


def pier(c) -> np.ndarray:
    """木の桟橋: 板張りの甲板（天面=z24）・根太・杭。48x96x24。top_z=24 で出力すると甲板が Y=0。"""
    g = _grid(2 * T, 4 * T, 24)
    X, Y, Z = _mesh(g)
    deck = Z >= 21
    plank = (X // 6) % 2
    g[deck] = np.where(plank == 0, c["wood"], c["wood_l"])[deck]
    g[deck & (X % 6 == 0) & (Z == 23)] = c["wood"]
    g[deck & (_h_arr(Y // 8, X // 6) % 5 == 0) & (Z == 23)] = c["timber"]   # 板の継ぎ目
    for y0 in range(0, 96, 24):                                   # 根太
        g[:, y0 + 2:y0 + 4, 18:21] = c["timber"]
    for py in (4, 28, 52, 76):
        for px in (4, 43):
            g[px - 1:px + 2, py - 1:py + 2, 0:18] = c["timber"]
    return g


def _h_arr(a, b):
    return np.vectorize(lambda p, q: _h(int(p), int(q), 5))(a, b)


def boat(c) -> np.ndarray:
    """小型帆船（舳先が y=0、帆は正面を向く）。72x96x88。底が z=0（喫水）、船体上端 z=24。"""
    W, D, H = 3 * T, 4 * T, 88
    g = _grid(W, D, H)
    cx = (W - 1) / 2
    X, Y, Z = _mesh(g)
    u = Y / (D - 1)
    bow = np.minimum(1.0, (u + 0.05) / 0.32) ** 0.6
    stern = 1.0 - 0.45 * np.clip((u - 0.86) / 0.14, 0, 1)
    hw = 26.0 * bow * stern
    dx = np.abs(X - cx)
    rel = np.clip(dx / np.maximum(hw, 1e-6), 0, 1)
    bottom = 15.0 * rel ** 2.2
    hull = (dx <= hw) & (Z + 0.5 >= bottom) & (Z < 24)
    g[hull] = c["wood"]
    side = hull & (dx >= hw - 1.6)
    g[side & (Z % 4 == 0)] = c["timber"]
    g[side & (Z >= 19) & (Z < 21)] = c["blue"]                   # 舷側の塗り帯
    edge = hw * np.clip(Z / 15.0, 0, 1) ** (1 / 2.2)             # 喫水線（z=7）での船体の外縁
    g[hull & (Z >= 7) & (Z < 9) & (dx >= edge - 1.8)] = c["foam"]   # 喫水線の泡
    deck = hull & (Z >= 22)
    g[deck] = np.where((X // 4) % 2 == 0, c["wood_l"], c["wood"])[deck]
    rim = (dx <= hw) & (dx >= hw - 2.4) & (Z >= 24) & (Z < 28) & (Y > 10)
    g[rim] = c["wood"]
    ym = int(0.42 * D)
    g[(np.hypot(X - cx, Y - ym) <= 2.2) & (Z >= 24) & (Z < 80)] = c["wood"]   # マスト
    g[(np.abs(Z - 73) <= 1) & (dx <= 27) & (np.abs(Y - ym) <= 2)] = c["timber"]  # 帆桁
    for z in range(30, 72):                                       # 帆（手前へふくらむ）
        for x in range(W):
            d = abs(x - cx)
            if d > 24:
                continue
            bulge = 5 * (1 - (d / 24) ** 2) * math.sin(math.pi * (z - 30) / 42)
            y0 = int(round(ym - 2 - bulge))
            col = c["sail_w"] if (z // 7) % 2 == 0 else c["sail"]
            g[x, y0:y0 + 2, z] = col
    g[(np.abs(X - cx) <= 4) & (np.abs(Y - ym) <= 1) & (Z >= 80) & (Z < 84)] = c["blue"]
    g[int(cx):int(cx) + 9, ym - 1:ym + 1, 82:86] = c["blue"]       # 旗
    cabin = (np.abs(X - cx) <= 14) & (Y >= D - 32) & (Y < D - 12) & (Z >= 24) & (Z < 38)
    g[cabin] = c["timber"]
    g[cabin & (Z >= 36)] = c["wood_l"]
    g[(np.abs(X - cx) <= 3) & (Y == D - 33) & (Z >= 28) & (Z < 33)] = c["glass"]
    return g


def lighthouse(c) -> np.ndarray:
    """灯台: 石の基礎・赤白の縞の塔（細くなる）・回廊と柵・灯りの点いた灯室・赤い円錐屋根。72x72x168"""
    g = _grid(3 * T, 3 * T, 168)
    cx = cy = (3 * T - 1) / 2
    X, Y, Z = _mesh(g)
    r = np.hypot(X - cx, Y - cy)
    ang = np.arctan2(Y - cy, X - cx)
    g[(r <= 34) & (Z < 5)] = c["stone"]
    g[(r <= 34) & (r >= 31) & (Z < 5)] = c["stone_l"]
    g[(r <= 33) & (Z == 4)] = c["stone_l"]
    tower_r = 15.0 - 5.0 * np.clip((Z - 5) / 115.0, 0, 1)
    tower = (r <= tower_r) & (Z >= 5) & (Z < 120)
    band = (Z // 20) % 2 == 0
    lit_side = np.cos(ang - 0.7) > 0.1
    white = np.where(lit_side, c["plaster"], c["plaster_d"])
    red = np.where(lit_side, c["roof_red_l"], c["roof_red"])
    g[tower] = np.where(band, red, white)[tower]
    door = (np.abs(X - cx) <= 4) & (Y < cy) & (np.abs(Y - (cy - tower_r)) <= 2.5) & (Z >= 5) & (Z < 21)
    g[door & tower] = c["door"]
    for zc in (52, 88):                                           # 小窓
        win = (np.abs(X - cx) <= 2.5) & (Y < cy) & (np.abs(Y - (cy - tower_r)) <= 2.5) & (np.abs(Z - zc) <= 4)
        g[win & tower] = c["glass"]
    g[(r <= 18) & (Z >= 120) & (Z < 123)] = c["stone_l"]          # 回廊
    for k in range(18):
        a = 2 * math.pi * k / 18
        px, py = cx + 17 * math.cos(a), cy + 17 * math.sin(a)
        g[(np.abs(X - px) <= 0.9) & (np.abs(Y - py) <= 0.9) & (Z >= 123) & (Z < 131)] = c["iron"]
    g[(r <= 17.6) & (r >= 16.2) & (Z >= 129) & (Z < 131)] = c["iron"]
    room = (r <= 8.5) & (Z >= 123) & (Z < 146)
    g[room] = c["lit"]
    for k in range(8):                                            # 灯室の鉄の縦枠
        a = 2 * math.pi * k / 8
        px, py = cx + 8 * math.cos(a), cy + 8 * math.sin(a)
        g[(np.abs(X - px) <= 1.2) & (np.abs(Y - py) <= 1.2) & (Z >= 123) & (Z < 146)] = c["iron"]
    g[(r <= 10) & (Z >= 146) & (Z < 148)] = c["iron"]
    for k in range(13):                                           # 円錐屋根
        g[(r <= 10 - k * 0.72) & (Z == 148 + k)] = np.where(
            (k % 3 == 0) & True, c["roof_red_l"], c["roof_red"])
    g[(r <= 1) & (Z >= 161) & (Z < 168)] = c["gold"]
    return g
