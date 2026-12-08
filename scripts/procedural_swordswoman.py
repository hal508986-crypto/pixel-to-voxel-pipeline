"""参考画像（East Asian Swordswoman, 3 Heads）準拠の面取りブロック造形。

構造の核心:
  - グリッド (96, 96, 114), TILE_VOX = 64 (全高 ~104 vox ≒ 1.50 m)
  - 基本造形は「2 vox = 1 ブロック」の段差のある面取りブロック（Stepped Chamfered Box）で組み、
    参考画像の洗練された MagicaVoxel 風シルエットと立体感を再現する。
  - 裾の金雲紋様・帯結び目の花留め・凛とした瞳・刀の柄巻きのみ 1 vox 刻みで繊細に刻む。
  - 法線ライティングに加えて 3D 局所 AO（くぼみ陰影）を焼き込み、髪房や鎧の段差をクッキリ際立たせる。

座標系（ボクセル空間 Z-up）:
  X: 0..95 (中心 48, ブロック bx=0..47, 中心 24; +X=左/帯刀側, -X=右/抜刀手)
  Y: 0..95 (中心 48, ブロック by=0..47, 中心 24; -Y=正面, +Y=背面)
  Z: 0..113 (接地 Z=0, ブロック bz=0..56)
"""

import numpy as np

if __package__:
    from .procedural_statues import _largest_component
else:
    from procedural_statues import _largest_component


TILE_VOX = 64
SHAPE = (96, 96, 114)
S = 2  # 1 基本ブロック = 2x2x2 ボクセル

# 参考画像左下の Color Palette から忠実に抽出した落ち着いた和風パレット
PALETTE = {
    # Hair (Red) — 深みのある緋赤〜ワインレッド 4 階調（段差の陰影が綺麗に効く幅広コントラスト）
    "hair_s":    (94, 20, 26),
    "hair_d":    (128, 30, 36),
    "hair_m":    (166, 44, 48),
    "hair_l":    (194, 62, 62),
    # Skin — 柔らかくクリーンなピーチ肌 3 階調
    "skin_d":    (220, 174, 146),
    "skin_m":    (248, 214, 186),
    "skin_l":    (255, 232, 210),
    # Cloth (Cream) — 温かみのある生成り白 3 階調
    "cream_d":   (200, 184, 166),
    "cream_m":   (236, 224, 206),
    "cream_l":   (250, 244, 232),
    # Cloth (Red) — 着物襟・帯締め・ラップスカートの深紅 3 階調
    "red_d":     (112, 22, 28),
    "red_m":     (156, 36, 42),
    "red_l":     (190, 56, 58),
    # Armor (Dark) — チャコール墨鉄 3 階調
    "armor_d":   (50, 48, 54),
    "armor_m":   (82, 78, 86),
    "armor_l":   (114, 110, 118),
    # Trim / Metal (Gold) — 落ち着いたアンティークゴールド 3 階調
    "gold_d":    (166, 124, 58),
    "gold_m":    (216, 174, 92),
    "gold_l":    (242, 212, 134),
    # Belt / Leather / Boot (Brown) — 焦げ茶〜暗茶 3 階調
    "brown_d":   (54, 36, 30),
    "brown_m":   (88, 58, 46),
    "brown_l":   (122, 84, 66),
    # Blade (Silver) — 抜刀日本刀の銀刃 2 階調
    "blade_m":   (196, 204, 214),
    "blade_l":   (242, 246, 252),
    # Eyes — 参考画像の凛とした深紅の瞳
    "eye_dark":  (50, 16, 20),
    "eye_red":   (126, 28, 34),
    "eye_white": (250, 248, 246),
}
INDEX = {name: i for i, name in enumerate(PALETTE, 1)}

# 素材グループ（面向き＋局所 AO ベース階調用）
M_HAIR = 1
M_SKIN = 2
M_CREAM = 3
M_RED = 4
M_ARMOR = 5
M_GOLD = 6
M_BROWN = 7
M_BLADE = 8
# 固定色スロット
M_FIXED_BASE = 20
FIXED_NAMES = (
    "eye_dark", "eye_red", "eye_white", "red_l", "red_d",
    "hair_s", "hair_d", "hair_l", "gold_l", "gold_m", "gold_d",
    "brown_d", "armor_d", "cream_d", "skin_d", "blade_l",
)
FIXED_ID = {name: M_FIXED_BASE + i for i, name in enumerate(FIXED_NAMES)}

PART_NAMES = (
    "Pelvis", "Spine", "Head", "Ponytail",
    "Scabbard", "Hilt_Sheathed",
    "UpperArm_L", "Forearm_L", "Hand_L",
    "UpperArm_R", "Forearm_R", "Hand_R", "Weapon_R",
    "Thigh_L", "Shin_L", "Foot_L",
    "Thigh_R", "Shin_R", "Foot_R",
)
PART_ID = {name: i for i, name in enumerate(PART_NAMES, 1)}


class _BlockCanvas:
    """2 vox 基本ブロック単位の面取り造形＋1 vox 細部ペイント用キャンバス。"""

    def __init__(self):
        self.owner = np.zeros(SHAPE, dtype=np.uint8)
        self.mat = np.zeros(SHAPE, dtype=np.uint8)
        self.shade_bias = np.zeros(SHAPE, dtype=np.float32)

    def fine_box(self, x0, y0, z0, x1, y1, z1, part, mat, bias=0.0, overwrite=True):
        """1 vox 座標 [x0, x1) で直方体を置く。"""
        ix0, ix1 = max(0, int(round(x0))), min(SHAPE[0], int(round(x1)))
        iy0, iy1 = max(0, int(round(y0))), min(SHAPE[1], int(round(y1)))
        iz0, iz1 = max(0, int(round(z0))), min(SHAPE[2], int(round(z1)))
        if ix0 >= ix1 or iy0 >= iy1 or iz0 >= iz1:
            return
        sl = (slice(ix0, ix1), slice(iy0, iy1), slice(iz0, iz1))
        pid = PART_ID[part]
        if overwrite:
            self.owner[sl] = pid
            self.mat[sl] = mat
            if bias != 0.0:
                self.shade_bias[sl] = bias
        else:
            m = self.owner[sl] == 0
            if np.any(m):
                self.owner[sl][m] = pid
                self.mat[sl][m] = mat
                if bias != 0.0:
                    self.shade_bias[sl][m] = bias

    def paint_fine(self, x0, y0, z0, x1, y1, z1, part, mat, bias=0.0):
        """指定パーツ内の既存ボクセルのみ 1 vox 精度で上書き。"""
        ix0, ix1 = max(0, int(round(x0))), min(SHAPE[0], int(round(x1)))
        iy0, iy1 = max(0, int(round(y0))), min(SHAPE[1], int(round(y1)))
        iz0, iz1 = max(0, int(round(z0))), min(SHAPE[2], int(round(z1)))
        if ix0 >= ix1 or iy0 >= iy1 or iz0 >= iz1:
            return
        sl = (slice(ix0, ix1), slice(iy0, iy1), slice(iz0, iz1))
        m = self.owner[sl] == PART_ID[part]
        if np.any(m):
            self.mat[sl][m] = mat
            if bias != 0.0:
                self.shade_bias[sl][m] = bias

    def carve_fine(self, x0, y0, z0, x1, y1, z1, part=None):
        ix0, ix1 = max(0, int(round(x0))), min(SHAPE[0], int(round(x1)))
        iy0, iy1 = max(0, int(round(y0))), min(SHAPE[1], int(round(y1)))
        iz0, iz1 = max(0, int(round(z0))), min(SHAPE[2], int(round(z1)))
        if ix0 >= ix1 or iy0 >= iy1 or iz0 >= iz1:
            return
        sl = (slice(ix0, ix1), slice(iy0, iy1), slice(iz0, iz1))
        if part is None:
            self.owner[sl] = 0
            self.mat[sl] = 0
        else:
            m = self.owner[sl] == PART_ID[part]
            self.owner[sl][m] = 0
            self.mat[sl][m] = 0

    def block(self, bx0, by0, bz0, bx1, by1, bz1, part, mat, bias=0.0, overwrite=True):
        """基本ブロック単位（1ブロック = 2 vox）で直方体を置く。"""
        self.fine_box(bx0 * S, by0 * S, bz0 * S, bx1 * S, by1 * S, bz1 * S, part, mat, bias, overwrite)

    def paint_block(self, bx0, by0, bz0, bx1, by1, bz1, part, mat, bias=0.0):
        self.paint_fine(bx0 * S, by0 * S, bz0 * S, bx1 * S, by1 * S, bz1 * S, part, mat, bias)

    def chamfer_block(self, bx0, by0, bz0, bx1, by1, bz1, part, mat, chamfer_xy=1, chamfer_bottom=0, chamfer_top=0, bias=0.0, overwrite=True):
        """四隅をブロック単位で面取りした、洗練されたボクセル箱を作る。"""
        self.block(bx0, by0, bz0, bx1, by1, bz1, part, mat, bias, overwrite)
        if chamfer_xy > 0:
            c = chamfer_xy
            for cx0, cx1 in ((bx0, bx0 + c), (bx1 - c, bx1)):
                for cy0, cy1 in ((by0, by0 + c), (by1 - c, by1)):
                    self.carve_fine(cx0 * S, cy0 * S, bz0 * S, cx1 * S, cy1 * S, bz1 * S, part)
        if chamfer_bottom > 0:
            c = chamfer_bottom
            for x0, y0, x1, y1 in (
                (bx0, by0, bx0 + c, by1), (bx1 - c, by0, bx1, by1),
                (bx0, by0, bx1, by0 + c), (bx0, by1 - c, bx1, by1),
            ):
                self.carve_fine(x0 * S, y0 * S, bz0 * S, x1 * S, y1 * S, (bz0 + c) * S, part)
        if chamfer_top > 0:
            c = chamfer_top
            for x0, y0, x1, y1 in (
                (bx0, by0, bx0 + c, by1), (bx1 - c, by0, bx1, by1),
                (bx0, by0, bx1, by0 + c), (bx0, by1 - c, bx1, by1),
            ):
                self.carve_fine(x0 * S, y0 * S, (bz1 - c) * S, x1 * S, y1 * S, bz1 * S, part)

    def fine_segment(self, a, b, radius, part, mat, overwrite=True):
        """斜めの鞘・日本刀などを1 vox〜2 vox 精度で綺麗に配置する。"""
        a = np.asarray(a, dtype=np.float32)
        b = np.asarray(b, dtype=np.float32)
        lo = np.floor(np.minimum(a, b) - radius - 1).astype(int)
        hi = np.ceil(np.maximum(a, b) + radius + 1).astype(int)
        x0, x1 = max(0, lo[0]), min(SHAPE[0], hi[0])
        y0, y1 = max(0, lo[1]), min(SHAPE[1], hi[1])
        z0, z1 = max(0, lo[2]), min(SHAPE[2], hi[2])
        if x0 >= x1 or y0 >= y1 or z0 >= z1:
            return
        xs = np.arange(x0, x1, dtype=np.float32)[:, None, None] + 0.5
        ys = np.arange(y0, y1, dtype=np.float32)[None, :, None] + 0.5
        zs = np.arange(z0, z1, dtype=np.float32)[None, None, :] + 0.5
        ab = b - a
        denom = float(np.dot(ab, ab))
        t = np.clip(((xs - a[0]) * ab[0] + (ys - a[1]) * ab[1] + (zs - a[2]) * ab[2]) / max(denom, 1e-6), 0.0, 1.0)
        dx = np.abs(xs - (a[0] + t * ab[0]))
        dy = np.abs(ys - (a[1] + t * ab[1]))
        dz = np.abs(zs - (a[2] + t * ab[2]))
        d = 0.65 * np.sqrt(dx * dx + dy * dy + dz * dz) + 0.35 * np.maximum(np.maximum(dx, dy), dz)
        mask = d <= radius
        sl = (slice(x0, x1), slice(y0, y1), slice(z0, z1))
        if not overwrite:
            mask &= self.owner[sl] == 0
        self.owner[sl][mask] = PART_ID[part]
        self.mat[sl][mask] = mat


def _sculpt_legs(c: _BlockCanvas):
    """参考画像の可愛い厚底ショートブーツ（前スリットカフス＋赤バンド＋金つま先）＋スラっとした素足。"""
    for side, cx in (("R", 20), ("L", 28)):
        foot, shin, thigh = f"Foot_{side}", f"Shin_{side}", f"Thigh_{side}"

        # Foot (bz=0..4.5, z=0..9): どっしり厚底ソール＋つま先金トリム＋足首深紅バンド
        c.block(cx - 2.5, 19.5, 0, cx + 2.5, 27.5, 1.5, foot, M_BROWN, bias=-0.34)   # 厚底ソール (z=0 接地)
        c.block(cx - 2.0, 20.5, 1.5, cx + 2.0, 27.0, 4.5, foot, M_BROWN)              # ブーツ下部
        c.block(cx - 2.0, 19.5, 1.5, cx + 2.0, 21.5, 2.5, foot, M_BROWN, bias=0.06)   # つま先甲
        # つま先の幅広金飾り（参考画像 Front/Side の象徴的な金トゥキャップ）
        c.fine_box((cx - 1.5) * S, 19.5 * S, 2 * S, (cx + 1.5) * S, 21 * S, 3 * S, foot, M_GOLD, bias=0.16)
        # 足首の深紅バンド
        c.paint_fine((cx - 2.0) * S, 20.5 * S, 6, (cx + 2.0) * S, 27.0 * S, 8, foot, M_RED, bias=0.04)

        # Shin (bz=4.5..11.5, z=9..23): 折り返しブーツカフス (z=9..15) ＋ 素足 (z=15..23)
        c.fine_box((cx - 2.0) * S, 21 * S, 9, (cx + 2.0) * S, 27 * S, 15, shin, M_BROWN)
        # 少し外に張った厚め折り返しカフス (z=11..15)＋参考画像 Front の中央 V スリット
        c.fine_box((cx - 2.5) * S, 20.5 * S, 11, (cx + 2.5) * S, 27 * S, 15, shin, M_BROWN, bias=-0.06, overwrite=False)
        c.paint_fine((cx - 2.5) * S, 20.5 * S, 14, (cx + 2.5) * S, 27 * S, 15, shin, M_BROWN, bias=-0.20)
        # ブーツ前面中央の暗い縦スリット（参考画像の可愛いディテール！）
        c.paint_fine(cx * S - 1, 20.5 * S, 11, cx * S + 1, 21.5 * S, 15, shin, FIXED_ID["brown_d"])
        # カフス外側の赤いワンポイント
        outer_x = (cx - 2.5) * S if side == "R" else (cx + 2.0) * S
        c.fine_box(outer_x, 23 * S, 11, outer_x + 1, 25 * S, 13, shin, M_RED)
        # 素足（ブーツ上端 z=15 からスカート裾 z=22 までの可愛い膝周り！）
        c.fine_box((cx - 1.5) * S, 22 * S, 15, (cx + 1.5) * S, 26 * S, 23, shin, M_SKIN)

        # Thigh (z=23..38): 素足上部→スカート内部（Pelvis へ差し込み）
        c.fine_box((cx - 1.5) * S, 22 * S, 23, (cx + 1.5) * S, 26 * S, 36, thigh, M_SKIN)
        c.fine_box((cx - 2.0) * S, 22 * S, 34, (cx + 2.0) * S, 26 * S, 38, thigh, M_CREAM)


def _sculpt_pelvis_skirt_and_belt(c: _BlockCanvas):
    """参考画像の A ライン和風ラップスカート＋草摺（右腰に2段露出）＋花留め帯結び目＋1vox金雲紋様。"""
    # 骨盤インナーコア（Thigh_L/R と確実面接触）
    c.block(18, 21, 18, 30, 27, 23, "Pelvis", M_CREAM)

    # 1) クリーム白の和風下袴（z=21..42、裾に向かって綺麗に広がる A ライン）
    for iz in range(21, 42):
        t = (42 - iz) / 21.0
        hw = 9.5 + 5.8 * t
        hd = 5.5 + 3.8 * t
        c.fine_box(
            48 - hw, 48 - hd, iz,
            48 + hw, 48 + hd, iz + 1,
            "Pelvis", M_CREAM, overwrite=(iz >= 36),
        )
    # 下袴の控えめな縦プリーツ影（2本）
    for px in (44, 49):
        c.paint_fine(px, 38, 21, px + 1, 43, 40, "Pelvis", FIXED_ID["cream_d"])

    # 2) 深紅の和風ラップスカート（z=21..43、参考画像通りの広い A ラインフレア！）
    for iz in range(21, 43):
        t = (43 - iz) / 22.0
        hw = 10.5 + 7.0 * t  # 裾半幅 17.5 (全幅 35 vox の可愛いフレア！)
        hd = 6.2 + 5.2 * t   # 裾半奥行 11.4 (Left/Right で綺麗な台形シルエット！)
        x0, x1 = int(round(48 - hw)), int(round(48 + hw))
        y0, y1 = int(round(48 - hd)), int(round(48 + hd))

        # 背面（中央にシャープな三角スリット: x=46..50, iz<36 で白下袴が覗く！）
        slit = 2 if iz < 34 else 1
        c.fine_box(x0, y1 - 3, iz, 48 - slit, y1, iz + 1, "Pelvis", M_RED)
        c.fine_box(48 + slit, y1 - 3, iz, x1, y1, iz + 1, "Pelvis", M_RED)
        if iz >= 36:
            c.fine_box(48 - slit, y1 - 3, iz, 48 + slit, y1, iz + 1, "Pelvis", M_RED)

        # 左右側面
        c.fine_box(x0, y0 + 2, iz, x0 + 3, y1, iz + 1, "Pelvis", M_RED)
        c.fine_box(x1 - 3, y0 + 2, iz, x1, y1, iz + 1, "Pelvis", M_RED)

        # 前面（参考画像 Front 準拠: +X 側の赤羽織が中央〜右へ斜めに大きく被さり、-X 側は開いて白下袴＆草摺！）
        front_left_x0 = int(round(49.5 - 1.5 * t))
        c.fine_box(front_left_x0, y0, iz, x1, y0 + 3, iz + 1, "Pelvis", M_RED)
        # -X 側の赤い外縁（裾で斜めにチラ見え）
        front_right_x1 = int(round(41 - 4.0 * t))
        if front_right_x1 > x0:
            c.fine_box(x0, y0, iz, front_right_x1, y0 + 3, iz + 1, "Pelvis", M_RED)

        # 裾の金色トリム（下 2 vox）
        if iz in (21, 22):
            c.paint_fine(x0, y0, iz, x1, y1, iz + 1, "Pelvis", M_GOLD, bias=0.14)

    # 3) 裾の東洋雲紋様（Cloth Pattern: 参考画像右下そのままの 1 vox 繊細金模様！）
    cloud_pattern = [
        "....XXX...",
        "...X...X..",
        ".XX..X.X..",
        "X..XX..XX.",
        ".XX..XX..X",
        ".........X",
    ]
    for row_i, row in enumerate(cloud_pattern):
        zz = 29 - row_i
        for col_i, ch in enumerate(row):
            if ch != "X":
                continue
            # 前面左スカート（+X 側、フレア面に確実に届く y=36..43）
            c.paint_fine(52 + col_i, 35, zz, 53 + col_i, 43, zz + 1, "Pelvis", FIXED_ID["gold_m"])
            # 背面右パネル
            c.paint_fine(34 + col_i, 54, zz, 35 + col_i, 61, zz + 1, "Pelvis", FIXED_ID["gold_m"])
            # 背面左パネル（鏡映）
            c.paint_fine(61 - col_i, 54, zz, 62 - col_i, 61, zz + 1, "Pelvis", FIXED_ID["gold_m"])

    # 4) 腰甲（草摺）: 参考画像 Front 左腰（-X）に 2〜3 段の暗鉄＋金縁プレートが斜めにクッキリ見える！
    # -X 側（画面左、鞘がないため大きくハッキリ見せる！）
    for tier, (z0, z1, x0, x1) in enumerate(((37, 42, 34, 41), (32, 37, 32, 39), (27, 32, 30, 37))):
        c.fine_box(x0, 39 - tier, z0, x1, 53, z1, "Pelvis", M_ARMOR, bias=-0.04 * tier)
        c.paint_fine(x0, 39 - tier, z0, x1, 53, z0 + 1, "Pelvis", M_GOLD, bias=0.16)
    # +X 側（鞘 x=62.5 の内側にコンパクトな 2 段草摺を収めて干渉ゼロ）
    c.fine_box(56, 41, 37, 61, 54, 42, "Pelvis", M_ARMOR)
    c.paint_fine(56, 41, 37, 61, 54, 38, "Pelvis", M_GOLD, bias=0.14)
    c.fine_box(57, 42, 32, 62, 53, 37, "Pelvis", M_ARMOR, bias=-0.05)
    c.paint_fine(57, 42, 32, 62, 53, 33, "Pelvis", M_GOLD, bias=0.14)

    # 5) 帯（細いウエストに巻く焦げ茶太帯＋深紅帯締め）＋中央の金花結び目（Belt Knot Detail）＋垂れ紐2本
    c.fine_box(37, 41, 41, 59, 55, 46, "Pelvis", M_BROWN, bias=-0.12)
    c.paint_fine(37, 41, 42, 59, 55, 45, "Pelvis", M_RED, bias=0.04)
    # 前面中央の金花留め（6x6 の1voxディテール）
    c.fine_box(45, 39, 41, 51, 42, 46, "Pelvis", M_GOLD, bias=0.15)
    c.carve_fine(45, 39, 41, 46, 41, 42, "Pelvis")
    c.carve_fine(50, 39, 41, 51, 41, 42, "Pelvis")
    c.carve_fine(45, 39, 45, 46, 41, 46, "Pelvis")
    c.carve_fine(50, 39, 45, 51, 41, 46, "Pelvis")
    c.fine_box(47, 39, 42, 49, 41, 45, "Pelvis", M_RED, bias=0.10)  # 中央赤玉
    # 結び目から右寄りへ斜めに垂れる 2 本の深紅＋金菱模様の帯紐
    for dz in range(11):
        zz = 40 - dz
        dx = dz // 4
        c.fine_box(48 + dx, 38 - dz // 6, zz, 51 + dx, 41 - dz // 6, zz + 1, "Pelvis", M_RED, bias=0.06)
        if dz < 9:
            c.fine_box(51 + dx, 38 - dz // 6, zz, 53 + dx, 41 - dz // 6, zz + 1, "Pelvis", M_RED, bias=0.0)
    c.paint_fine(50, 36, 32, 52, 41, 34, "Pelvis", FIXED_ID["gold_l"])
    c.paint_fine(49, 36, 36, 51, 41, 38, "Pelvis", FIXED_ID["gold_l"])
    c.paint_fine(52, 36, 34, 54, 41, 36, "Pelvis", FIXED_ID["gold_l"])


def _sculpt_sheathed_katana(c: _BlockCanvas):
    """左腰（+X 側、x=62.5 ライン: 繊細な金鍔＋黒赤柄巻き＋斜め45°鞘で胸シルエットを遮らない配置）。"""
    # 帯と繋ぐ下げ緒ベース（Pelvis と確実面接触）
    c.fine_box(59, 44, 39, 64, 51, 44, "Scabbard", M_BROWN, overwrite=False)
    # 鞘本体（斜め 45°: 左腰から後方下へ綺麗に伸び、Front で先端の金鐺が裾脇から覗く！）
    c.fine_segment((62.8, 41.0, 44.5), (64.2, 62.5, 21.5), 1.9, "Scabbard", M_BROWN, overwrite=False)
    # 赤い下げ緒巻き
    c.fine_segment((63.1, 44.2, 41.1), (63.4, 47.6, 37.5), 2.15, "Scabbard", M_RED, overwrite=False)
    # 鞘尻の金鐺（Kojiri）
    c.fine_segment((64.1, 60.8, 23.3), (64.4, 63.4, 20.5), 2.05, "Scabbard", M_GOLD, overwrite=False)

    # 鞘口から前上へ突き出るシャープな鍔＆柄（Hilt_Sheathed: 胸の膨らみより下に収めて横顔でも胸が綺麗に見える！）
    c.fine_segment((62.8, 40.9, 44.6), (62.6, 39.6, 46.0), 2.75, "Hilt_Sheathed", M_GOLD, overwrite=False)
    c.fine_segment((62.6, 39.2, 46.4), (62.0, 31.8, 54.0), 1.65, "Hilt_Sheathed", M_ARMOR, overwrite=False)
    for t in (0.25, 0.52, 0.78):
        px = 62.6 + (62.0 - 62.6) * t
        py = 39.2 + (31.8 - 39.2) * t
        pz = 46.4 + (54.0 - 46.4) * t
        c.paint_fine(px - 2, py - 1, pz - 1, px + 2, py + 1, pz + 1, "Hilt_Sheathed", FIXED_ID["gold_m"])
    # 柄頭（Kashira）
    c.fine_segment((62.0, 31.4, 54.4), (61.8, 30.2, 55.6), 1.85, "Hilt_Sheathed", M_GOLD, overwrite=False)


def _sculpt_spine_and_arms(c: _BlockCanvas):
    """参考画像の引き締まったウエスト＋愛らしい胸カーブ＋詰まった左前着物襟＋傾斜肩当て＆優雅な A-pose 腕！"""
    # 1) スリムなウエスト（z=46..51, y=44..52 = 8 vox の細い腰！）
    c.fine_box(40, 44, 46, 56, 52, 51, "Spine", M_CREAM)
    # 上部胴体・背中（z=51..63, y=42..53）
    c.fine_box(39, 42, 51, 57, 53, 63, "Spine", M_CREAM)
    c.carve_fine(39, 42, 51, 40, 43, 63, "Spine")
    c.carve_fine(56, 42, 51, 57, 43, 63, "Spine")
    c.carve_fine(39, 52, 51, 40, 53, 63, "Spine")
    c.carve_fine(56, 52, 51, 57, 53, 63, "Spine")

    # 2) 胸の立体カーブ（Left/Right 横顔で参考画像そのままの S 字シルエット！）
    # メインのふくらみ (z=52..59, y=39..43 へ 3 vox せり出し、両端面取り)
    c.fine_box(41, 39, 52, 55, 43, 59, "Spine", M_CREAM, bias=0.08)
    c.carve_fine(41, 39, 52, 42, 40, 59, "Spine")
    c.carve_fine(54, 39, 52, 55, 40, 59, "Spine")
    # 胸頂部の柔らかな丸み (z=53..57, y=38..40)
    c.fine_box(42, 38, 53, 54, 40, 57, "Spine", M_CREAM, bias=0.14)
    c.carve_fine(42, 38, 53, 43, 39, 57, "Spine")
    c.carve_fine(53, 38, 53, 54, 39, 57, "Spine")
    # 胸下のくびれ移行＆優しい陰影 (z=50..52)
    c.fine_box(41, 41, 50, 55, 44, 52, "Spine", M_CREAM, bias=-0.28)
    c.paint_fine(41, 40, 51, 55, 44, 53, "Spine", FIXED_ID["cream_d"])
    # 鎖骨上（胸から首元 z=59..62 は滑らかに戻る）
    c.fine_box(41, 41, 59, 55, 43, 62, "Spine", M_CREAM, bias=0.04)

    # 3) 着物の詰まった右前合わせ深紅 Y 字襟（右襟が左襟の上へ斜めに交差し、鎖骨上のみ小さな V 開き！）
    spine_mask = c.owner == PART_ID["Spine"]
    for iz in range(46, 64):
        t = (iz - 46) / 17.0
        # 右襟（画面左の首元 x=42 -> 中央やや右 x=49.5 へ斜め下、前面に重なる）
        rx0 = int(round(49.5 - 7.2 * t))
        # 左襟（画面右の首元 x=53 -> 中央 x=47.5 へ斜め下、iz>=53 で右襟の下へ入る）
        lx0 = int(round(45.5 + 7.2 * t))
        for ix in range(39, 57):
            col = spine_mask[ix, 37:45, iz]
            if not np.any(col):
                continue
            iy = 37 + int(np.argmax(col))
            if rx0 <= ix < rx0 + 2:
                c.fine_box(ix, iy, iz, ix + 1, iy + 2, iz + 1, "Spine", M_RED, bias=0.08)
            elif iz >= 53 and lx0 <= ix < lx0 + 2 and ix >= rx0 + 2:
                c.fine_box(ix, iy, iz, ix + 1, iy + 2, iz + 1, "Spine", M_RED, bias=0.04)
            # 鎖骨上の小さな上品 V ネック（iz >= 59 のみ！）
            elif iz >= 59 and rx0 + 2 <= ix < lx0:
                c.fine_box(ix, iy, iz, ix + 1, iy + 2, iz + 1, "Spine", M_SKIN)

    # 細く可愛い首（z=62..69 で Head 内部へ差し込み）
    c.fine_box(45, 45, 62, 51, 51, 69, "Spine", M_SKIN)

    # 4) 左右の腕（参考画像 Front の象徴：肩に沿う傾斜肩当て＋斜め 20° に開く優雅な A-pose 腕！）
    for side, sign in (("R", -1), ("L", 1)):
        up, fore, hand = f"UpperArm_{side}", f"Forearm_{side}", f"Hand_{side}"

        # Spine 側の肩接続コア（面接触保証）
        if sign < 0:
            c.fine_box(36, 44, 56, 41, 52, 63, "Spine", M_CREAM, overwrite=False)
        else:
            c.fine_box(55, 44, 56, 60, 52, 63, "Spine", M_CREAM, overwrite=False)

        # UpperArm: 肩にピタッと沿って斜めに下がる 2 段暗鉄肩当て（金縁）＋斜めに広がる白半袖！
        # 上段肩当て（内側が高くて外側が少し下がる自然なカーブ！）
        for step, (z0, z1) in enumerate(((59, 64), (58, 63), (57, 62))):
            sx = (36 - step * 3) if sign < 0 else (57 + step * 3)
            c.fine_box(sx, 43, z0, sx + 3, 53, z1, up, M_ARMOR)
            c.paint_fine(sx, 43, z0, sx + 3, 53, z0 + 1, up, M_GOLD, bias=0.16)
        # 下段肩当て（少し外へステップダウン）
        if sign < 0:
            c.fine_box(28, 43, 55, 36, 53, 58, up, M_ARMOR, bias=-0.06)
            c.paint_fine(28, 43, 55, 36, 53, 56, up, M_GOLD, bias=0.16)
        else:
            c.fine_box(60, 43, 55, 68, 53, 58, up, M_ARMOR, bias=-0.06)
            c.paint_fine(60, 43, 55, 68, 53, 56, up, M_GOLD, bias=0.16)

        # クリーム白のふんわり半袖（斜め外向き A-pose、下に向かって外へ 3 vox ステップ）
        for iz in range(48, 55):
            t = (55 - iz) / 7.0  # 0=肩下, 1=肘
            cx = (31.5 - 3.5 * t) if sign < 0 else (64.5 + 3.5 * t)
            c.fine_box(cx - 3.5, 43, iz, cx + 3.5, 53, iz + 1, up, M_CREAM)
            if iz == 48:
                c.paint_fine(cx - 3.5, 43, iz, cx + 3.5, 53, iz + 1, up, FIXED_ID["cream_d"])

        # Forearm: 斜め外向き A-pose（肘 x=28/68 -> 手首 x=25/71、鞘 x=63 とも完全に離れて美しい抜け！）
        for iz in range(40, 49):
            t = (49 - iz) / 9.0
            cx = (28.0 - 3.0 * t) if sign < 0 else (68.0 + 3.0 * t)
            mat = M_SKIN if iz >= 46 else M_ARMOR
            c.fine_box(cx - 2.8, 44 if iz >= 46 else 43, iz, cx + 2.8, 51 if iz >= 46 else 52, iz + 1, fore, mat)
            if iz == 45:
                c.paint_fine(cx - 2.8, 43, iz, cx + 2.8, 52, iz + 1, fore, M_GOLD, bias=0.15)
            elif iz in (42, 43):
                c.paint_fine(cx - 2.8, 43, iz, cx + 2.8, 45, iz + 1, fore, M_RED)

        # Hand: 斜め外向きの暗鉄手甲＋可愛い肌色指先＆親指（スカート外側に綺麗に収まる！）
        for iz in range(36, 40):
            t = (40 - iz) / 4.0
            cx = (25.0 - 1.2 * t) if sign < 0 else (71.0 + 1.2 * t)
            c.fine_box(cx - 2.8, 44, iz, cx + 2.8, 50, iz + 1, hand, M_ARMOR)
        hx = 23.5 if sign < 0 else 72.5
        c.fine_box(hx - 2.2, 44, 34, hx + 2.2, 49, 37, hand, M_SKIN)
        tx0 = hx + 1.5 if sign < 0 else hx - 3.2
        c.fine_box(tx0, 43, 35, tx0 + 2, 46, 38, hand, M_SKIN)


def _sculpt_drawn_katana(c: _BlockCanvas):
    """抜刀用の日本刀（Weapon_R: Hand_R の子。Idle/Walk では scale=0.001 で不可視）。"""
    hx, hy, hz = 24.0, 47.0, 38.0
    axis = np.array([0.0, -0.34, 0.94], dtype=np.float32)
    axis /= np.linalg.norm(axis)

    pommel = np.array([hx, hy, hz]) - axis * 8.0
    guard = np.array([hx, hy, hz]) + axis * 5.5
    tip = guard + axis * 36.0

    c.fine_segment(pommel, guard, 1.5, "Weapon_R", M_ARMOR, overwrite=False)
    c.fine_segment(pommel - axis * 1.2, pommel, 1.8, "Weapon_R", M_GOLD)
    c.fine_segment(guard - axis * 0.8, guard + axis * 0.8, 2.8, "Weapon_R", M_GOLD)
    c.fine_segment(guard + axis * 1.0, tip, 1.35, "Weapon_R", M_BLADE)
    c.fine_segment(guard + axis * 26.0, tip + axis * 1.5, 1.05, "Weapon_R", FIXED_ID["blade_l"])


def _sculpt_head_and_ponytail(c: _BlockCanvas):
    """参考画像の象徴：クリーンな 2-vox 面取りチビ顔＋凛とした深紅の瞳＋段差彫刻赤髪＋アーチ型ハイポニテ！"""
    # 1) 顔のクリーンな 2-vox 面取りブロック（参考画像準拠: 広めで愛らしい横長スクワークル、余計な1vox突起なし！）
    # 本体 x=34..62 (幅28=14ブロック), y=39..57 (奥行18=9ブロック), z=67..88 (高21)
    c.fine_box(34, 39, 67, 62, 57, 88, "Head", M_SKIN)
    # 左右前面・背面の 2-vox 面取り（3/4 ビューで洗練された丸みが出る！）
    for cx0, cx1 in ((34, 36), (60, 62)):
        c.carve_fine(cx0, 39, 67, cx1, 41, 88, "Head")
        c.carve_fine(cx0, 55, 67, cx1, 57, 88, "Head")
    # 顎下のクリーンな 2-vox ステップバック＆顎角面取り（横顔 Side で可愛いチビ顎！）
    c.carve_fine(34, 39, 67, 62, 41, 69, "Head")   # 前下 1 ブロック引き込み
    c.carve_fine(34, 39, 67, 38, 57, 69, "Head")   # 右顎下丸め
    c.carve_fine(58, 39, 67, 62, 57, 69, "Head")   # 左顎下丸め
    c.carve_fine(34, 39, 69, 36, 43, 71, "Head")   # 頬下端の控えめな面取り
    c.carve_fine(60, 39, 69, 62, 43, 71, "Head")
    # 顎裏の優しい肌影（首との境界をクッキリ）
    c.paint_fine(38, 41, 67, 58, 47, 68, "Head", FIXED_ID["skin_d"])

    # 左右の可愛い耳（Side ビューで頬横毛束のすぐ後ろからちょこんと覗く！）
    c.fine_box(32, 46, 70, 35, 51, 76, "Head", M_SKIN)
    c.fine_box(61, 46, 70, 64, 51, 76, "Head", M_SKIN)

    # 2) 参考画像そのままの凛とした少し離れ気味の深紅の瞳（y=39 面, z=72..78: 顎下に 5 vox の可愛い余白！）
    # 右目 x=37..43 (幅6), 左目 x=53..59 (幅6), 目の間 10 vox（クール＆キュートな黄金比！）
    for side, (x0, x1) in (("R", (37, 43)), ("L", (53, 59))):
        # シャープな直線気味の上まつげ（幅6 × 高2 vox = ジト目寄りの凛とした目元！）
        c.paint_fine(x0, 39, 76, x1, 41, 78, "Head", FIXED_ID["eye_dark"])
        # 目尻を 1 vox 外側へキリッと伸ばす（横顔 Side でも目尻がチラ見え！）
        edge_x = x0 - 1 if side == "R" else x1
        c.paint_fine(edge_x, 39, 76, edge_x + 1, 42, 78, "Head", FIXED_ID["eye_dark"])
        if side == "R":
            ix0, ix1 = x0 + 2, x1      # 内側 4 vox = 深紅の瞳
            wx0, wx1 = x0, x0 + 2      # 外側 2 vox = クリーンな白目
        else:
            ix0, ix1 = x0, x1 - 2
            wx0, wx1 = x1 - 2, x1
        c.paint_fine(ix0, 39, 75, ix1, 41, 76, "Head", FIXED_ID["eye_dark"])
        c.paint_fine(ix0, 39, 72, ix1, 41, 75, "Head", FIXED_ID["eye_red"])
        # 白目（外側面へも 1 vox だけ回り込ませて Side ビューで目がハッキリ読める！）
        c.paint_fine(wx0, 39, 72, wx1, 41, 76, "Head", FIXED_ID["eye_white"])
        side_x = x0 - 1 if side == "R" else x1
        c.paint_fine(side_x, 40, 72, side_x + 1, 42, 76, "Head", FIXED_ID["eye_white"])

    # 3) 頭頂〜後頭部の段差彫刻赤髪（参考画像通り、横に広くて頭頂が丸く低いステップドーム！）
    # メイン頭殻（x=30..66, y=38..62, z=80..92）
    c.fine_box(30, 38, 80, 66, 62, 92, "Head", M_HAIR)
    # 四隅の 2-vox 面取り
    for cx0, cx1 in ((30, 32), (64, 66)):
        c.carve_fine(cx0, 38, 80, cx1, 40, 92, "Head")
        c.carve_fine(cx0, 60, 80, cx1, 62, 92, "Head")
    # 頭頂の段差テラス（z=92..94 -> 94..96 -> 96..98: 横長で可愛く収まった頭頂！）
    c.chamfer_block(16, 19.5, 46, 32, 30.5, 47, "Head", M_HAIR, chamfer_xy=1, bias=0.10)
    c.chamfer_block(17, 20.5, 47, 31, 29.5, 48, "Head", M_HAIR, chamfer_xy=1, bias=0.18)
    c.chamfer_block(19, 21.5, 48, 29, 28.5, 49, "Head", M_HAIR, chamfer_xy=1, bias=0.26)
    # 後頭部〜襟足の段差ボリューム
    c.fine_box(32, 50, 70, 64, 62, 82, "Head", M_HAIR)
    c.fine_box(34, 54, 67, 62, 61, 72, "Head", M_HAIR, bias=-0.16)
    # 側頭部の厚みプレート（左右の丸いボリューム＋縦の毛束溝！）
    c.fine_box(28, 41, 78, 31, 57, 89, "Head", M_HAIR)
    c.fine_box(65, 41, 78, 68, 57, 89, "Head", M_HAIR)
    c.fine_box(29, 44, 75, 32, 59, 86, "Head", M_HAIR, bias=-0.04)
    c.fine_box(64, 44, 75, 67, 59, 86, "Head", M_HAIR, bias=-0.04)
    # 側面・後頭部の段差彫刻（MagicaVoxel 風のブロック層感を強調！）
    for gy in (44, 50, 56):
        c.carve_fine(28, gy, 79, 29, gy + 1, 88, "Head")
        c.carve_fine(67, gy, 79, 68, gy + 1, 88, "Head")
    c.fine_box(36, 61, 73, 60, 64, 90, "Head", M_HAIR)
    for gx in (40, 48, 56):
        c.carve_fine(gx, 63, 74, gx + 1, 64, 89, "Head")

    # 4) 参考画像そのままの立体レイヤー前髪（自然な段差プレート＋目の上まつげが 3/4 でもクッキリ！）
    # 額の前髪ベース（z=82..91, y=36..39: ベース面を y=36 にして、立体毛束プレートを y=35 へ重ねる！）
    c.fine_box(32, 36, 82, 64, 39, 91, "Head", M_HAIR)
    c.fine_box(34, 37, 91, 62, 39, 93, "Head", M_HAIR, bias=0.16)
    # 立体的に 1 vox 前に重なる 3 つの有機的な前髪レイヤー（規則的な縦溝ではなく自然な毛束段差！）
    c.fine_box(44, 35, 81, 51, 37, 90, "Head", M_HAIR, bias=0.08)   # 中央ボリューム房
    c.fine_box(34, 35, 82, 41, 37, 89, "Head", M_HAIR, bias=0.04)   # 右眉上レイヤー
    c.fine_box(55, 35, 82, 62, 37, 89, "Head", M_HAIR, bias=0.04)   # 左眉上レイヤー
    # 独立した前髪毛先（上まつげ z=78 が斜め上 3/4 からもパッチリ見える高さ＋中央房だけ目の間へスッと落とす！）
    # 中央メイン房（目の間に落ちる象徴的な房）
    c.fine_box(45, 35, 76, 50, 39, 82, "Head", M_HAIR, bias=0.05)
    c.fine_box(46, 35, 74, 49, 39, 76, "Head", M_HAIR, bias=0.0)
    # 右目上の段差房（外側 z=79 でまつげ解放、内側端に 1 房アクセント）
    c.fine_box(37, 36, 79, 43, 39, 83, "Head", M_HAIR, bias=0.04)
    c.fine_box(41, 35, 78, 43, 39, 81, "Head", M_HAIR, bias=-0.02)
    # 左目上の段差房（外側 z=79 でまつげ解放、内側に小さな非対称ウィスプ）
    c.fine_box(53, 36, 79, 59, 39, 83, "Head", M_HAIR, bias=0.04)
    c.fine_box(53, 35, 78, 55, 39, 81, "Head", M_HAIR, bias=-0.02)
    # 額の端〜こめかみ上部（目の外側から頬横へ繋ぐ）
    c.fine_box(31, 36, 79, 36, 40, 84, "Head", M_HAIR)
    c.fine_box(60, 36, 79, 65, 40, 84, "Head", M_HAIR)

    # 左右のサイド毛束（耳前 y=41..46 に落として、Side ビューで目・頬・顎＆耳が完璧に見える！）
    for side in ("R", "L"):
        if side == "R":
            # 頬横の主サイド房（前上はこめかみへ繋ぎ、下は顎横 z=64 へ細くテーパー）
            c.fine_box(29, 41, 72, 35, 46, 82, "Head", M_HAIR)
            c.fine_box(30, 41, 68, 35, 45, 73, "Head", M_HAIR, bias=-0.04)
            c.fine_box(31, 42, 64, 34, 45, 68, "Head", M_HAIR, bias=-0.10)
            # 耳後ろのサブ毛束（耳 y=46..51 を綺麗に挟み込む！）
            c.fine_box(30, 51, 68, 35, 56, 79, "Head", M_HAIR, bias=-0.08)
        else:
            c.fine_box(61, 41, 72, 67, 46, 82, "Head", M_HAIR)
            c.fine_box(61, 41, 68, 66, 45, 73, "Head", M_HAIR, bias=-0.04)
            c.fine_box(62, 42, 64, 65, 45, 68, "Head", M_HAIR, bias=-0.10)
            c.fine_box(61, 51, 68, 66, 56, 79, "Head", M_HAIR, bias=-0.08)

    # 5) 参考画像の象徴：Back ではほぼ中央に収まりつつ、Front では右頬後ろへ優雅に覗くハイポニーテール＆金飾り！
    ox = 2  # Back のバランスを保ちつつ、Front 右側にも可愛く覗く黄金オフセット (+2 vox)
    # 結び目の斜め金バンド（Left/Right で頭の後ろから斜め上に巻かれる綺麗な金リボン！）
    c.fine_box(42 + ox, 60, 86, 58 + ox, 66, 95, "Ponytail", M_GOLD, bias=0.14, overwrite=False)
    # 左右の垂れ金紐＋立体四角金タッセル（+X 側は外へ 1 vox 張り出して Front でも金飾りがキラッと覗く！）
    for tx in (39 + ox, 58 + ox):
        c.fine_box(tx, 60, 77, tx + 3, 64, 88, "Ponytail", M_GOLD, bias=0.12)
        c.fine_box(tx - 1, 59, 72, tx + 4, 65, 78, "Ponytail", M_GOLD, bias=0.22)

    # ポニーテール上部アーチ（頭頂 z=98 より少し高い z=104 までふんわり丸くアーチ！）
    c.fine_box(42 + ox, 61, 94, 59 + ox, 74, 102, "Ponytail", M_HAIR, bias=0.16, overwrite=False)
    c.carve_fine(42 + ox, 61, 94, 44 + ox, 63, 102, "Ponytail")
    c.carve_fine(57 + ox, 61, 94, 59 + ox, 63, 102, "Ponytail")
    c.carve_fine(42 + ox, 72, 94, 44 + ox, 74, 102, "Ponytail")
    c.carve_fine(57 + ox, 72, 94, 59 + ox, 74, 102, "Ponytail")
    c.fine_box(44 + ox, 63, 102, 57 + ox, 72, 105, "Ponytail", M_HAIR, bias=0.24)

    # ポニーテール本体の緩やかな後方カーブ＆3本段差房（z=54..98、中背まで豊かに流れる！）
    c.fine_box(40 + ox, 65, 74, 62 + ox, 80, 96, "Ponytail", M_HAIR)
    c.carve_fine(40 + ox, 78, 74, 42 + ox, 80, 96, "Ponytail")
    c.carve_fine(60 + ox, 78, 74, 62 + ox, 80, 96, "Ponytail")
    # 背面外側の膨らみアーチ層（Left/Right の豪華なカーブ！）
    c.fine_box(43 + ox, 78, 70, 59 + ox, 83, 93, "Ponytail", M_HAIR, bias=0.06)
    c.fine_box(46 + ox, 82, 74, 56 + ox, 85, 89, "Ponytail", M_HAIR, bias=0.12)
    # 正面（Front）で右耳・右肩の後ろからチラ見えする優雅な外房（+X 端 x=64..69）
    c.fine_box(61 + ox, 64, 64, 66 + ox, 75, 90, "Ponytail", M_HAIR, bias=-0.04)
    c.fine_box(62 + ox, 66, 59, 65 + ox, 73, 65, "Ponytail", M_HAIR, bias=-0.10)
    # 下段テーパー 3 本の尖り房（中央が一番長く z=54 まで、左右が z=61/63 まで段差で尖る！）
    c.fine_box(46 + ox, 68, 59, 56 + ox, 79, 75, "Ponytail", M_HAIR, bias=-0.06)
    c.fine_box(48 + ox, 70, 54, 54 + ox, 77, 60, "Ponytail", M_HAIR, bias=-0.14)
    c.fine_box(41 + ox, 67, 63, 46 + ox, 77, 75, "Ponytail", M_HAIR, bias=-0.10)
    c.fine_box(56 + ox, 67, 61, 61 + ox, 77, 75, "Ponytail", M_HAIR, bias=-0.08)
    # 背面の立体毛束段差（Back ビューで自然なうねり感）
    c.fine_box(47 + ox, 81, 63, 55 + ox, 84, 92, "Ponytail", M_HAIR, bias=0.08)


def _enforce_clean_components(c: _BlockCanvas):
    for name in PART_NAMES:
        pid = PART_ID[name]
        mask = c.owner == pid
        if not np.any(mask):
            continue
        keep = _largest_component(mask)
        drop = mask & ~keep
        if np.any(drop):
            c.owner[drop] = 0
            c.mat[drop] = 0
            c.shade_bias[drop] = 0.0


def _box_blur_3d(arr: np.ndarray, passes: int = 1) -> np.ndarray:
    """軽量な 3x3x3 分離ボックス平滑（3D AO・法線抽出用）。"""
    out = arr
    for _ in range(passes):
        p = np.pad(out, 1, mode="constant")
        out = (p[:-2, 1:-1, 1:-1] + p[1:-1, 1:-1, 1:-1] * 2.0 + p[2:, 1:-1, 1:-1]) * 0.25
        p = np.pad(out, 1, mode="constant")
        out = (p[1:-1, :-2, 1:-1] + p[1:-1, 1:-1, 1:-1] * 2.0 + p[1:-1, 2:, 1:-1]) * 0.25
        p = np.pad(out, 1, mode="constant")
        out = (p[1:-1, 1:-1, :-2] + p[1:-1, 1:-1, 1:-1] * 2.0 + p[1:-1, 1:-1, 2:]) * 0.25
    return out


def _compute_clean_shading(filled: np.ndarray):
    """面向きライティング＋3D 局所 AO（くぼみ陰影）で MagicaVoxel 風の豊かな立体階調を焼き込む。"""
    f = filled.astype(np.float32)
    s1 = _box_blur_3d(f, passes=1)
    s3 = _box_blur_3d(s1, passes=2)

    gx, gy, gz = np.gradient(s1)
    nx, ny, nz = -gx, -gy, -gz
    norm = np.sqrt(nx * nx + ny * ny + nz * nz) + 1e-6
    nx /= norm
    ny /= norm
    nz /= norm

    # 斜め前上からの柔らかいスタジオキーライト
    ld = np.array([-0.28, -0.46, 0.84], dtype=np.float32)
    ld /= np.linalg.norm(ld)
    ndotl = nx * ld[0] + ny * ld[1] + nz * ld[2]

    # 局所 AO: 周囲密度 s3 が高い（前髪下・顎下・胸下・髪の溝・肩当て下）ほど自然に暗く落とす！
    ao = np.clip((s3 - 0.38) * 1.15, 0.0, 0.55)
    return ndotl - ao


def _paint_colors(c: _BlockCanvas, palette_index):
    filled = c.owner > 0
    s = _compute_clean_shading(filled) + c.shade_bias
    out = np.zeros(SHAPE, dtype=np.uint8)

    def ramp(mat_id, thresholds, names):
        m = c.mat == mat_id
        if not np.any(m):
            return
        vals = s[m]
        res = np.full(vals.shape, palette_index[names[0]], dtype=np.uint8)
        for thr, name in zip(thresholds, names[1:]):
            res[vals >= thr] = palette_index[name]
        out[m] = res

    # 参考画像風のくっきりした段差階調（髪は溝・下側がしっかり暗紅へ落ちる！）
    ramp(M_HAIR,  (-0.34, -0.02, 0.42), ("hair_s", "hair_d", "hair_m", "hair_l"))
    ramp(M_SKIN,  (-0.36, 0.42),        ("skin_d", "skin_m", "skin_l"))
    ramp(M_CREAM, (-0.24, 0.34),        ("cream_d", "cream_m", "cream_l"))
    ramp(M_RED,   (-0.24, 0.32),        ("red_d", "red_m", "red_l"))
    ramp(M_ARMOR, (-0.22, 0.30),        ("armor_d", "armor_m", "armor_l"))
    ramp(M_GOLD,  (-0.20, 0.30),        ("gold_d", "gold_m", "gold_l"))
    ramp(M_BROWN, (-0.24, 0.30),        ("brown_d", "brown_m", "brown_l"))
    ramp(M_BLADE, (0.20,),              ("blade_m", "blade_l"))

    for name, fid in FIXED_ID.items():
        out[c.mat == fid] = palette_index[name]
    return out


def build_swordswoman_parts(palette_index=INDEX):
    c = _BlockCanvas()
    _sculpt_legs(c)
    _sculpt_pelvis_skirt_and_belt(c)
    _sculpt_spine_and_arms(c)
    _sculpt_sheathed_katana(c)
    _sculpt_drawn_katana(c)
    _sculpt_head_and_ponytail(c)
    _enforce_clean_components(c)
    colors = _paint_colors(c, palette_index)
    return {name: np.where(c.owner == PART_ID[name], colors, 0) for name in PART_NAMES}


def build_swordswoman(palette_index=INDEX):
    parts = build_swordswoman_parts(palette_index)
    merged = np.zeros(SHAPE, dtype=np.uint8)
    for g in parts.values():
        m = g > 0
        merged[m] = g[m]
    return merged
