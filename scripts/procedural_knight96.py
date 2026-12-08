"""96 vox/tile 3.0頭身ヒロイン聖騎士（金髪ポニーテール）の数式3D造形。

座標系（ボクセル空間 Z-up）:
  X: 0..111 (中心 56, +X = キャラ左 / 盾側, -X = キャラ右 / 剣側)
  Y: 0..111 (中心 56, -Y = 正面, +Y = 背面)
  Z: 0..155 (接地 Z=0, 全高 ~146 vox = 1.52 m @ 96 vox/tile)
"""

import numpy as np

if __package__:
    from .procedural_statues import _largest_component
else:
    from procedural_statues import _largest_component


TILE_VOX = 96
SHAPE = (112, 112, 156)

PALETTE = {
    # 肌（暖色クリア肌 3階調＋頬紅＋唇）
    "skin_d":    (222, 168, 138),
    "skin_m":    (246, 206, 178),
    "skin_l":    (255, 228, 206),
    "blush":     (248, 156, 156),
    "lip":       (224, 112, 120),
    # 金髪（鮮やかな4階調＋濃茶シャドウ）
    "hair_s":    (168, 108, 36),
    "hair_d":    (208, 146, 48),
    "hair_m":    (242, 192, 74),
    "hair_l":    (255, 226, 118),
    "hair_h":    (255, 246, 190),
    # 瞳（サファイアブルー 3階調＋白目＋まつげ）
    "lash":      (48, 32, 46),
    "eye_dark":  (28, 52, 128),
    "eye_blue":  (54, 128, 224),
    "eye_light": (128, 214, 255),
    "eye_white": (250, 252, 255),
    # 白銀の騎士鎧（4階調）
    "armor_d":   (112, 126, 152),
    "armor_m":   (166, 180, 204),
    "armor_l":   (216, 226, 242),
    "armor_h":   (246, 250, 255),
    # 聖金装飾（3階調）
    "gold_d":    (166, 116, 30),
    "gold_m":    (224, 174, 52),
    "gold_l":    (255, 224, 116),
    # 真紅のマント・チュニック・リボン（3階調）
    "crimson_d": (118, 22, 42),
    "crimson_m": (184, 38, 60),
    "crimson_l": (232, 76, 94),
    # 紺青のプリーツスカート・盾・タイツ（3階調）
    "navy_d":    (30, 38, 72),
    "navy_m":    (52, 68, 118),
    "navy_l":    (84, 106, 162),
    # 白布・レース・パフスリーブ（2階調）
    "white_d":   (208, 214, 228),
    "white_l":   (246, 248, 254),
    # 革ブーツ・ベルト・手袋（3階調）
    "leather_d": (68, 40, 30),
    "leather_m": (108, 64, 44),
    "leather_l": (148, 94, 62),
}
INDEX = {name: i for i, name in enumerate(PALETTE, 1)}

# 素材ID（法線シェーディンググループ）
M_SKIN = 1
M_HAIR = 2
M_ARMOR = 3
M_GOLD = 4
M_CRIMSON = 5
M_NAVY = 6
M_WHITE = 7
M_LEATHER = 8
# 固定色アクセント（顔・宝石・ハイライトなど）
M_FIXED_BASE = 20
FIXED_NAMES = (
    "blush", "lip", "lash", "eye_dark", "eye_blue", "eye_light", "eye_white",
    "hair_h", "armor_h", "gold_l", "white_l",
)
FIXED_ID = {name: M_FIXED_BASE + i for i, name in enumerate(FIXED_NAMES)}

PART_NAMES = (
    "Pelvis", "Spine", "Head", "Ponytail", "Cape",
    "UpperArm_L", "Forearm_L", "Hand_L", "Shield_L",
    "UpperArm_R", "Forearm_R", "Hand_R", "Weapon_R",
    "Thigh_L", "Shin_L", "Foot_L",
    "Thigh_R", "Shin_R", "Foot_R",
)
PART_ID = {name: i for i, name in enumerate(PART_NAMES, 1)}


class _Canvas:
    """BBox スライス最適化付きの高速3D数式キャンバス（112x112x156 でも <0.5s）。"""

    def __init__(self):
        self.owner = np.zeros(SHAPE, dtype=np.uint8)
        self.mat = np.zeros(SHAPE, dtype=np.uint8)
        self.relief = np.zeros(SHAPE, dtype=np.float32)
        self._xs = np.arange(SHAPE[0], dtype=np.float32) + 0.5
        self._ys = np.arange(SHAPE[1], dtype=np.float32) + 0.5
        self._zs = np.arange(SHAPE[2], dtype=np.float32) + 0.5

    def _slice_for(self, lo, hi):
        x0 = max(0, int(np.floor(lo[0])) - 1)
        x1 = min(SHAPE[0], int(np.ceil(hi[0])) + 1)
        y0 = max(0, int(np.floor(lo[1])) - 1)
        y1 = min(SHAPE[1], int(np.ceil(hi[1])) + 1)
        z0 = max(0, int(np.floor(lo[2])) - 1)
        z1 = min(SHAPE[2], int(np.ceil(hi[2])) + 1)
        if x0 >= x1 or y0 >= y1 or z0 >= z1:
            return None
        sl = (slice(x0, x1), slice(y0, y1), slice(z0, z1))
        gx = self._xs[x0:x1, None, None]
        gy = self._ys[None, y0:y1, None]
        gz = self._zs[None, None, z0:z1]
        return sl, gx, gy, gz

    def _apply(self, sl, mask, part_name, mat, relief=0.0, overwrite=True):
        pid = PART_ID[part_name]
        o_view = self.owner[sl]
        if not overwrite:
            mask = mask & (o_view == 0)
        if not np.any(mask):
            return
        o_view[mask] = pid
        self.mat[sl][mask] = mat
        if isinstance(relief, np.ndarray):
            self.relief[sl][mask] = np.broadcast_to(relief, mask.shape)[mask]
        elif relief != 0.0:
            self.relief[sl][mask] = relief

    def paint_slice(self, sl, mask, part_name, mat, relief=0.0):
        m = mask & (self.owner[sl] == PART_ID[part_name])
        if not np.any(m):
            return
        self.mat[sl][m] = mat
        if relief != 0.0:
            self.relief[sl][m] = relief

    def ellipsoid(self, center, radii, part_name, mat, relief=0.0, overwrite=True):
        cx, cy, cz = center
        rx, ry, rz = radii
        box = self._slice_for((cx - rx, cy - ry, cz - rz), (cx + rx, cy + ry, cz + rz))
        if box is None:
            return
        sl, gx, gy, gz = box
        d = ((gx - cx) / rx) ** 2 + ((gy - cy) / ry) ** 2 + ((gz - cz) / rz) ** 2
        self._apply(sl, d <= 1.0, part_name, mat, relief, overwrite)

    def capsule(self, a, b, ra, rb, part_name, mat, scale=(1.0, 1.0, 1.0), relief=0.0, overwrite=True):
        a = np.asarray(a, dtype=np.float32)
        b = np.asarray(b, dtype=np.float32)
        rmax = max(ra, rb)
        pad = np.array([rmax * scale[0], rmax * scale[1], rmax * scale[2]], dtype=np.float32)
        lo = np.minimum(a, b) - pad
        hi = np.maximum(a, b) + pad
        box = self._slice_for(lo, hi)
        if box is None:
            return
        sl, gx, gy, gz = box
        ab = b - a
        denom = float(np.dot(ab, ab))
        if denom < 1e-6:
            d2 = ((gx - a[0]) / scale[0]) ** 2 + ((gy - a[1]) / scale[1]) ** 2 + ((gz - a[2]) / scale[2]) ** 2
            self._apply(sl, d2 <= ra * ra, part_name, mat, relief, overwrite)
            return
        t = np.clip(((gx - a[0]) * ab[0] + (gy - a[1]) * ab[1] + (gz - a[2]) * ab[2]) / denom, 0.0, 1.0)
        px = a[0] + t * ab[0]
        py = a[1] + t * ab[1]
        pz = a[2] + t * ab[2]
        r = ra + (rb - ra) * t
        d2 = ((gx - px) / scale[0]) ** 2 + ((gy - py) / scale[1]) ** 2 + ((gz - pz) / scale[2]) ** 2
        self._apply(sl, d2 <= r * r, part_name, mat, relief, overwrite)

    def box(self, lo, hi, part_name, mat, relief=0.0, overwrite=True):
        b = self._slice_for(lo, hi)
        if b is None:
            return
        sl, gx, gy, gz = b
        m = (
            (gx >= lo[0]) & (gx <= hi[0]) &
            (gy >= lo[1]) & (gy <= hi[1]) &
            (gz >= lo[2]) & (gz <= hi[2])
        )
        self._apply(sl, m, part_name, mat, relief, overwrite)


def _sculpt_legs(c: _Canvas):
    for side, sign in (("L", 1.0), ("R", -1.0)):
        thigh = f"Thigh_{side}"
        shin = f"Shin_{side}"
        foot = f"Foot_{side}"
        hx = 56.0 + sign * 10.5
        kx = 56.0 + sign * 11.0
        ax = 56.0 + sign * 11.5

        # 紺青タイツのすらっとした太もも（股関節差し込みあり）
        c.ellipsoid((hx, 56.0, 55.5), (6.0, 5.8, 5.5), thigh, M_NAVY)
        c.capsule((hx, 56.0, 55.0), (kx, 56.0, 33.5), 6.2, 4.9, thigh, M_NAVY, scale=(1.0, 1.04, 1.0))

        # 膝関節ボール＋革の騎士ロングブーツ（折り返しカフス＋白銀ニーガード）
        c.ellipsoid((kx, 56.0, 33.0), (4.8, 4.8, 4.4), shin, M_NAVY)
        c.capsule((kx, 56.0, 31.0), (ax, 57.0, 10.2), 5.3, 4.3, shin, M_LEATHER)
        # ブーツ上端の折り返しカフス＆金縁
        c.capsule((kx, 55.6, 31.8), (kx, 55.8, 27.6), 5.8, 5.5, shin, M_LEATHER, relief=0.08)
        c.capsule((kx, 55.4, 32.0), (kx, 55.5, 30.8), 6.0, 5.9, shin, M_GOLD, relief=0.14)
        # 前面の白銀ニーガード（膝当て装甲）
        c.ellipsoid((kx, 51.4, 33.2), (4.4, 2.8, 4.8), shin, M_ARMOR, relief=0.14)
        c.ellipsoid((kx, 50.6, 33.4), (2.2, 1.6, 2.4), shin, M_GOLD, relief=0.18)

        # 騎士ブーツの足（z=0 にベタ接地！厚底ソール＋白銀つま先カバー＋金バックル）
        c.ellipsoid((ax, 57.0, 10.0), (4.3, 4.4, 3.8), foot, M_LEATHER)
        c.capsule((ax, 57.0, 8.0), (ax, 46.5, 4.4), 4.6, 3.9, foot, M_LEATHER)
        # 厚底ソール（z=0..3.4）
        b = c._slice_for((ax - 6, 42, 0), (ax + 6, 62, 5))
        if b is not None:
            sl, gx, gy, gz = b
            sole = (((gx - ax) / 4.9) ** 2 + ((gy - 52.0) / 9.8) ** 2 <= 1.0) & (gz >= 0.0) & (gz <= 3.6)
            c._apply(sl, sole, foot, M_LEATHER, relief=-0.16)
        # つま先の白銀アーマーキャップ
        c.ellipsoid((ax, 45.4, 4.8), (4.1, 4.0, 3.2), foot, M_ARMOR, relief=0.12)
        # 足首の金バックルバンド
        c.capsule((ax, 56.5, 9.6), (ax, 52.2, 8.2), 4.8, 4.5, foot, M_GOLD, relief=0.14)


def _sculpt_pelvis_and_skirt(c: _Canvas):
    # 骨盤コア（太もも上面としっかり面接触）
    c.ellipsoid((56.0, 56.0, 58.0), (14.5, 10.5, 7.5), "Pelvis", M_NAVY)

    # ふんわり広がる 12 ヒダの紺青プリーツスカート（z=41..64）
    b = c._slice_for((32, 34, 40), (80, 78, 67))
    if b is not None:
        sl, gx, gy, gz = b
        dx = gx - 56.0
        dy = gy - 56.0
        ang = np.arctan2(dy, dx)
        t = np.clip((64.0 - gz) / 23.0, 0.0, 1.0)  # 0=ウエスト, 1=裾
        pleat = 1.65 * t * np.cos(12.0 * ang)
        rx = 13.0 + 9.2 * t + pleat
        ry = 9.8 + 8.6 * t + pleat * 0.9
        r_norm = np.sqrt((dx / rx) ** 2 + (dy / ry) ** 2)
        skirt = (gz >= 41.0 + 0.8 * np.sin(12.0 * ang)) & (gz <= 64.5) & (r_norm <= 1.0) & (r_norm >= 0.62)
        c._apply(sl, skirt, "Pelvis", M_NAVY, relief=0.05 * np.cos(12.0 * ang))
        # 裾の純白フリルレース（下 3.2 vox）
        hem = skirt & (gz <= 44.4 + 0.8 * np.sin(12.0 * ang))
        c.paint_slice(sl, hem, "Pelvis", M_WHITE, relief=0.12)
        # 裾少し上の細い金ライン
        gold_line = skirt & (gz >= 45.4) & (gz <= 47.0)
        c.paint_slice(sl, gold_line, "Pelvis", M_GOLD, relief=0.16)

    # ウエスト革ベルト＋中央の豪華な金バックル
    b2 = c._slice_for((39, 43, 61), (73, 69, 68))
    if b2 is not None:
        sl, gx, gy, gz = b2
        el = ((gx - 56.0) / 14.2) ** 2 + ((gy - 56.0) / 10.6) ** 2
        belt = (el <= 1.0) & (el >= 0.55) & (gz >= 61.5) & (gz <= 66.8)
        c._apply(sl, belt, "Pelvis", M_LEATHER, relief=0.06)
    c.box((51.5, 44.2, 61.2), (60.5, 47.2, 67.2), "Pelvis", M_GOLD, relief=0.18)
    c.box((53.6, 43.8, 62.8), (58.4, 46.2, 65.6), "Pelvis", FIXED_ID["eye_blue"], relief=0.15)

    # 腰両脇の小さな白銀タセット（騎士の腰装甲）
    for sign in (-1.0, 1.0):
        tx = 56.0 + sign * 15.8
        c.ellipsoid((tx, 55.5, 57.5), (3.4, 6.2, 6.5), "Pelvis", M_ARMOR, relief=0.12)
        c.ellipsoid((tx + sign * 0.6, 55.5, 52.2), (3.1, 5.6, 1.6), "Pelvis", M_GOLD, relief=0.16)


def _sculpt_spine_and_cape(c: _Canvas):
    # 真紅の騎士チュニック胴体（くびれのある3.0頭身シルエット、首元は白襟へすっきり移行）
    c.capsule((56.0, 56.0, 65.5), (56.0, 56.0, 88.2), 12.2, 13.8, "Spine", M_CRIMSON, scale=(1.0, 0.72, 1.0))

    # 白銀ブレストプレート（前面の曲線的胸当て＋立体曲面＋金縁＋中央紋章）
    b = c._slice_for((39, 42, 68), (73, 64, 93))
    if b is not None:
        sl, gx, gy, gz = b
        dx = gx - 56.0
        dy = gy - 55.0
        t = np.clip((gz - 69.0) / 21.0, 0.0, 1.0)
        rx = 11.4 + 3.0 * t
        ry = 8.4 + 2.4 * np.sin(t * np.pi)
        el = (dx / rx) ** 2 + (dy / ry) ** 2
        v_top = 88.5 + 0.14 * np.abs(dx)
        plate = (el <= 1.0) & (el >= 0.70) & (gz >= 69.5) & (gz <= v_top) & (gy <= 59.0)
        c._apply(sl, plate, "Spine", M_ARMOR, relief=0.12)
        trim = plate & ((gz <= 71.4) | (gz >= v_top - 1.8))
        c.paint_slice(sl, trim, "Spine", M_GOLD, relief=0.18)
    # 胸の立体的な膨らみ（先に造形してから紋章を描く！）
    c.ellipsoid((51.5, 47.4, 80.8), (5.0, 3.8, 4.4), "Spine", M_ARMOR, relief=0.14)
    c.ellipsoid((60.5, 47.4, 80.8), (5.0, 3.8, 4.4), "Spine", M_ARMOR, relief=0.14)
    # 中央の聖騎士クロス紋章（立体胸当ての上へクッキリ刻む）
    b_cr = c._slice_for((49, 42, 73), (63, 52, 87))
    if b_cr is not None:
        sl, gx, gy, gz = b_cr
        dx = gx - 56.0
        crest = (gy <= 49.0) & (
            ((np.abs(dx) <= 1.45) & (gz >= 74.0) & (gz <= 85.8)) |
            ((np.abs(gz - 81.2) <= 1.45) & (np.abs(dx) <= 5.4))
        )
        c.paint_slice(sl, crest, "Spine", M_GOLD, relief=0.24)

    # すっきりした白い立ち襟＋小さな真紅リボン＋金ブローチ＋繊細な首（Head 底へ差し込み）
    c.capsule((56.0, 56.0, 88.2), (56.0, 56.0, 93.2), 8.0, 6.8, "Spine", M_WHITE, relief=0.12)
    c.capsule((56.0, 56.0, 89.2), (56.0, 56.0, 90.4), 8.2, 8.0, "Spine", M_GOLD, relief=0.18)
    c.ellipsoid((56.0, 47.8, 88.6), (3.8, 2.0, 2.2), "Spine", M_CRIMSON, relief=0.14)
    c.ellipsoid((56.0, 47.0, 88.6), (1.7, 1.5, 1.7), "Spine", M_GOLD, relief=0.22)
    c.capsule((56.0, 56.0, 91.5), (56.0, 56.0, 100.5), 4.4, 4.3, "Spine", M_SKIN)

    # 両肩付け根（UpperArm_L/R への接続ジョイント）
    for sign in (-1.0, 1.0):
        c.ellipsoid((56.0 + sign * 16.5, 56.0, 88.0), (4.6, 4.8, 4.6), "Spine", M_WHITE)
        # マント留め金の金ブローチ（肩前）
        c.ellipsoid((56.0 + sign * 11.5, 50.5, 91.0), (2.4, 2.2, 2.2), "Spine", M_GOLD, relief=0.20)

    # 翻る真紅の騎士マント（Cape: 独立ボーン、肩後ろで Spine としっかり面接触！）
    # マント上部の肩掛けカラー（Spine 背中と面接触）
    c.capsule((44.0, 64.5, 90.5), (68.0, 64.5, 90.5), 3.4, 3.4, "Cape", M_CRIMSON, overwrite=False)
    b_cape = c._slice_for((32, 62, 30), (80, 88, 93))
    if b_cape is not None:
        sl, gx, gy, gz = b_cape
        t = np.clip((91.0 - gz) / 60.0, 0.0, 1.0)
        half_w = 13.5 + 8.5 * t
        dx = gx - 56.0
        # 5本の立体ドレープうねり＋後ろへふわりと流れるS字カーブ
        drape = 2.1 * t * np.cos(dx * 0.48)
        y_center = 65.5 + 11.5 * (t ** 1.15) + drape
        cape = (
            (gz >= 31.0 + 1.5 * np.cos(dx * 0.45)) & (gz <= 91.5) &
            (np.abs(dx) <= half_w) &
            (np.abs(gy - y_center) <= 1.85)
        )
        c._apply(sl, cape, "Cape", M_CRIMSON, relief=0.06 * np.cos(dx * 0.48), overwrite=False)
        # マント裾と両縁の金トリム
        cape_trim = cape & ((gz <= 34.5 + 1.5 * np.cos(dx * 0.45)) | (np.abs(dx) >= half_w - 1.8))
        c.paint_slice(sl, cape_trim, "Cape", M_GOLD, relief=0.16)


def _sculpt_head_and_ponytail(c: _Canvas):
    # 1) 顔のベース（3.0頭身アニメ・JRPG 調の丸みのある頬＋キュッとした顎）
    # z=98.5..136.0、中心 y=54.5
    b_face = c._slice_for((38, 37, 97), (74, 72, 139))
    if b_face is not None:
        sl, gx, gy, gz = b_face
        # 顎（z=98..112）にかけて幅・奥行が優しくすぼむ逆卵型
        t_chin = np.clip((116.0 - gz) / 18.0, 0.0, 1.0)
        rx = 15.2 * (1.0 - 0.34 * (t_chin ** 1.65))
        ry = 14.4 * (1.0 - 0.24 * (t_chin ** 1.55))
        # 前面（顔側）はわずかに平らめにして大きな瞳が美しく乗るようにする
        dy = gy - 54.5
        ry_eff = np.where(dy < 0, ry * 0.94, ry)
        el = ((gx - 56.0) / rx) ** 2 + (dy / ry_eff) ** 2 + ((gz - 118.0) / 19.2) ** 2
        c._apply(sl, el <= 1.0, "Head", M_SKIN)

    # 可愛い小さな鼻のふくらみ（1.5 vox だけ立体突出）
    c.ellipsoid((56.0, 41.0, 111.8), (1.4, 1.4, 1.5), "Head", M_SKIN, relief=0.10)

    # 耳（左右）
    for sign in (-1.0, 1.0):
        c.ellipsoid((56.0 + sign * 15.2, 55.2, 115.5), (2.2, 2.4, 3.6), "Head", M_SKIN)

    # 2) 顔面の高精細ペイント（表面レイヤーのみに瞳・まつげ・眉・頬紅・唇を描く）
    # 顔前面の露出サーフェスを検出（y が最小の Head 肌ボクセル）
    head_mask = c.owner == PART_ID["Head"]
    # 顔前面範囲 x=42..70, z=100..130 で各 (x,z) の最前面 y を取得
    for ix in range(42, 70):
        for iz in range(100, 130):
            col = head_mask[ix, 37:54, iz]
            if not np.any(col):
                continue
            iy = 37 + int(np.argmax(col))
            x = ix + 0.5
            z = iz + 0.5
            adx = abs(x - 56.0)

            # 唇（微笑む小さな口 z=105.0..106.5）
            mouth_z = 105.4 + 0.08 * (adx ** 2)
            if adx <= 3.0 and abs(z - mouth_z) <= 0.72:
                c.mat[ix, iy, iz] = FIXED_ID["lip"]
                continue

            # 頬紅（ふんわり楕円 z=109.5, adx=8.5）
            if ((adx - 8.6) / 2.7) ** 2 + ((z - 109.2) / 1.5) ** 2 <= 1.0:
                c.mat[ix, iy, iz] = FIXED_ID["blush"]
                continue

            # 大きなサファイア瞳（左右中心 adx=6.8, z=117.2, 幅 6.6 x 高 8.6 vox）
            ex = adx - 6.8
            ez = z - 117.2
            eye_el = (ex / 3.3) ** 2 + (ez / 4.2) ** 2
            if eye_el <= 1.0:
                # 上まつげ（上部アーチ＋目尻跳ね上げ）
                lash_line = 2.6 - 0.16 * (ex ** 2) + (0.35 if ex > 1.5 else 0.0)
                if ez >= lash_line:
                    c.mat[ix, iy, iz] = FIXED_ID["lash"]
                else:
                    # 虹彩（中央少し寄り、幅 2.5 x 高 3.5）
                    iris_el = ((ex + 0.25) / 2.45) ** 2 + ((ez + 0.25) / 3.4) ** 2
                    if iris_el <= 1.0:
                        # キャッチライト（左上 2x2、右下 1x1）
                        if (x - (56.0 + (6.8 if x >= 56.0 else -6.8)) + 1.0) ** 2 + (ez - 1.1) ** 2 <= 1.25:
                            c.mat[ix, iy, iz] = FIXED_ID["eye_white"]
                        elif (x - (56.0 + (6.8 if x >= 56.0 else -6.8)) - 1.1) ** 2 + (ez + 1.8) ** 2 <= 0.65:
                            c.mat[ix, iy, iz] = FIXED_ID["eye_white"]
                        elif ez >= 0.45:
                            c.mat[ix, iy, iz] = FIXED_ID["eye_dark"]
                        elif ez >= -1.45:
                            c.mat[ix, iy, iz] = FIXED_ID["eye_blue"]
                        else:
                            c.mat[ix, iy, iz] = FIXED_ID["eye_light"]
                    else:
                        c.mat[ix, iy, iz] = FIXED_ID["eye_white"]
                continue

            # 目尻のまつげハネ
            if 9.8 <= adx <= 10.9 and 119.2 <= z <= 120.8:
                c.mat[ix, iy, iz] = FIXED_ID["lash"]
                continue

            # 凛々しい眉（金茶のアーチ z=123.5..124.8）
            brow_z = 123.8 + 0.25 * (6.8 - abs(adx - 6.8)) * 0.22
            if 3.6 <= adx <= 9.8 and abs(z - brow_z) <= 0.72:
                c.mat[ix, iy, iz] = FIXED_ID["lash"]

    # 3) 立体多層金髪（Head 所属）
    # 頭頂〜後頭部を包むふんわりボリュームベース（顔前面を空ける）
    b_hair = c._slice_for((36, 36, 102), (76, 76, 149))
    if b_hair is not None:
        sl, gx, gy, gz = b_hair
        el_out = ((gx - 56.0) / 17.6) ** 2 + ((gy - 56.2) / 17.4) ** 2 + ((gz - 122.0) / 23.2) ** 2
        el_in = ((gx - 56.0) / 14.6) ** 2 + ((gy - 54.5) / 13.8) ** 2 + ((gz - 118.0) / 18.6) ** 2
        # 顔前面（y < 51 & z < 126）は空けて、側頭部・頭頂・後頭部を美しく包む
        face_open = (gy < 52.5) & (gz < 127.0) & (np.abs(gx - 56.0) < 13.5)
        hair_shell = (el_out <= 1.0) & (el_in >= 0.92) & (gz >= 106.0) & ~face_open
        # わずかな毛流れの波
        flow = 0.06 * np.sin((gx - 56.0) * 0.75 + (gz - 122.0) * 0.25)
        c._apply(sl, hair_shell, "Head", M_HAIR, relief=flow)
        # 頭頂のエンジェルリング（天使の輪ハイライト帯）
        ring = hair_shell & (gz >= 134.5) & (gz <= 138.2) & (gy <= 58.0) & (np.abs(gx - 56.0) <= 12.5)
        c.paint_slice(sl, ring, "Head", FIXED_ID["hair_h"], relief=0.20)

    # 5本の立体カーブ前髪房（額から少し浮いて眉〜目の上へ立体的に落ちる）
    bangs = [
        # (top_xyz, mid_xyz, tip_xyz, r_top, r_tip)
        ((56.0, 41.2, 134.0), (55.5, 38.6, 127.2), (55.0, 39.2, 120.5), 3.4, 1.3),
        ((50.5, 42.2, 133.2), (49.5, 39.4, 126.8), (49.2, 40.2, 121.2), 3.1, 1.2),
        ((61.5, 42.2, 133.2), (62.5, 39.4, 126.8), (62.8, 40.2, 121.2), 3.1, 1.2),
        ((45.5, 44.8, 131.5), (44.0, 41.6, 124.5), (43.6, 42.4, 118.0), 2.9, 1.2),
        ((66.5, 44.8, 131.5), (68.0, 41.6, 124.5), (68.4, 42.4, 118.0), 2.9, 1.2),
    ]
    for p0, p1, p2, r0, r2 in bangs:
        c.capsule(p0, p1, r0, (r0 + r2) * 0.58, "Head", M_HAIR, relief=0.10)
        c.capsule(p1, p2, (r0 + r2) * 0.58, r2, "Head", M_HAIR, relief=0.06)

    # 耳横をふんわり包んで顎下まで流れる長いサイド毛束（左右対称）
    for sign in (-1.0, 1.0):
        c.capsule((56.0 + sign * 15.0, 47.5, 126.0), (56.0 + sign * 16.4, 45.2, 111.0), 3.5, 3.0, "Head", M_HAIR, relief=0.08)
        c.capsule((56.0 + sign * 16.4, 45.2, 111.0), (56.0 + sign * 13.8, 45.8, 95.5), 3.0, 1.5, "Head", M_HAIR, relief=0.04)

    # 頭上の繊細な白銀＆金ティアラ（騎士のサークレット）
    b_tiara = c._slice_for((40, 36, 129), (72, 54, 146))
    if b_tiara is not None:
        sl, gx, gy, gz = b_tiara
        dx = gx - 56.0
        arch_z = 136.5 - 0.025 * (dx ** 2)
        arch_y = 40.2 + 0.045 * (dx ** 2)
        band = (np.abs(dx) <= 13.0) & (np.abs(gz - arch_z) <= 1.4) & (np.abs(gy - arch_y) <= 1.35)
        c._apply(sl, band, "Head", M_GOLD, relief=0.20)
    # ティアラ中央の尖塔＆蒼宝石
    c.capsule((56.0, 39.8, 136.5), (56.0, 39.4, 143.5), 2.4, 0.7, "Head", M_ARMOR, relief=0.22)
    c.ellipsoid((56.0, 38.8, 138.6), (1.7, 1.3, 2.0), "Head", FIXED_ID["eye_light"], relief=0.22)

    # 結び目の真紅リボン（Head 後頭部、Ponytail としっかり面接触！）
    c.ellipsoid((56.0, 71.5, 126.0), (4.5, 3.6, 4.2), "Head", M_CRIMSON, relief=0.12)
    for sign in (-1.0, 1.0):
        c.ellipsoid((56.0 + sign * 6.2, 72.2, 126.5), (4.2, 2.6, 3.4), "Head", M_CRIMSON, relief=0.14)
    c.ellipsoid((56.0, 72.8, 126.0), (2.0, 1.8, 2.0), "Head", M_GOLD, relief=0.20)

    # 4) 独立可動するボリューム金髪ポニーテール（Ponytail ボーン）
    # 結び目から跳ね上がってS字に落ちる3本の立体毛束
    c.capsule((56.0, 72.2, 126.0), (56.0, 81.5, 130.0), 4.6, 6.2, "Ponytail", M_HAIR, relief=0.10, overwrite=False)
    c.capsule((56.0, 81.5, 130.0), (56.0, 87.5, 114.0), 6.4, 5.4, "Ponytail", M_HAIR, relief=0.06)
    c.capsule((56.0, 87.5, 114.0), (56.0, 85.0, 96.0), 5.4, 2.2, "Ponytail", M_HAIR, relief=0.02)
    # 左右のサブ毛束（動きと立体感）
    for sign in (-1.0, 1.0):
        c.capsule((56.0 + sign * 2.5, 79.0, 127.0), (56.0 + sign * 6.4, 86.0, 112.0), 4.2, 3.6, "Ponytail", M_HAIR, relief=0.08)
        c.capsule((56.0 + sign * 6.4, 86.0, 112.0), (56.0 + sign * 5.0, 84.5, 98.5), 3.6, 1.4, "Ponytail", M_HAIR, relief=0.04)


def _sculpt_arms(c: _Canvas):
    for side, sign in (("L", 1.0), ("R", -1.0)):
        up = f"UpperArm_{side}"
        fore = f"Forearm_{side}"
        hand = f"Hand_{side}"

        sx = 56.0 + sign * 18.5
        ex = 56.0 + sign * 23.5
        hx = 56.0 + sign * 25.0

        # 上腕: 白パフスリーブ袖＋白銀2段パウルドロン（金縁付き）
        c.ellipsoid((sx, 56.0, 88.0), (4.8, 5.0, 4.8), up, M_WHITE)
        c.capsule((sx, 56.0, 86.5), (ex, 54.5, 73.5), 5.2, 3.8, up, M_WHITE, relief=0.05)
        # 肩当てアーマー（上腕上部を包む優雅な曲面）
        b_sh = c._slice_for((sx - 9, 47, 81), (sx + 9, 65, 97))
        if b_sh is not None:
            sl, gx, gy, gz = b_sh
            el = ((gx - (sx + sign * 1.6)) / 7.2) ** 2 + ((gy - 56.0) / 7.4) ** 2 + ((gz - 88.5) / 6.8) ** 2
            pauldron = (el <= 1.0) & (gz >= 83.8) & ((sign * (gx - (sx - sign * 2.5))) >= 0.0)
            c._apply(sl, pauldron, up, M_ARMOR, relief=0.14)
            c.paint_slice(sl, pauldron & (gz <= 85.6), up, M_GOLD, relief=0.18)

        # 前腕: 肘ボール＋細身白銀ガントレット（金カフス）
        c.ellipsoid((ex, 54.5, 73.0), (3.8, 3.8, 3.8), fore, M_WHITE)
        c.capsule((ex, 54.5, 72.5), (hx, 49.0, 61.5), 3.9, 3.5, fore, M_ARMOR, relief=0.10)
        c.capsule((ex + sign * 0.4, 53.6, 71.0), (ex + sign * 0.8, 52.8, 68.5), 4.4, 4.2, fore, M_GOLD, relief=0.16)

        # 手: 革グローブ＋白銀甲当て（武器・盾と確実に面接触！）
        c.ellipsoid((hx, 48.0, 60.0), (3.9, 4.1, 3.9), hand, M_LEATHER)
        c.ellipsoid((hx + sign * 1.4, 47.6, 60.4), (2.4, 3.2, 3.0), hand, M_ARMOR, relief=0.14)


def _sculpt_weapon_r(c: _Canvas):
    # 右手 [31.0, 48.0, 60.0] が握る聖騎士の細身ロングソード（斜め前上向き）
    hx, hy, hz = 31.0, 48.0, 60.0
    axis = np.array([0.0, -0.32, 0.947], dtype=np.float32)
    axis /= np.linalg.norm(axis)
    fwd = np.array([0.0, -axis[2], axis[1]], dtype=np.float32)

    pommel = np.array([hx, hy, hz]) - axis * 12.0
    guard = np.array([hx, hy, hz]) + axis * 8.5
    # 革グリップ＋八角金柄頭
    c.capsule(pommel, guard, 2.2, 2.3, "Weapon_R", M_LEATHER, overwrite=False)
    c.ellipsoid(pommel, (3.6, 3.6, 3.6), "Weapon_R", M_GOLD, relief=0.18)

    # 翼状に反り上がった金のウィング・クロスガード＋中央の蒼宝玉
    w0 = guard - fwd * 11.5 + axis * 2.8
    w1 = guard + fwd * 11.5 + axis * 2.8
    c.capsule(guard, w0, 2.6, 1.4, "Weapon_R", M_GOLD, scale=(1.1, 1.0, 1.0), relief=0.18)
    c.capsule(guard, w1, 2.6, 1.4, "Weapon_R", M_GOLD, scale=(1.1, 1.0, 1.0), relief=0.18)
    c.ellipsoid(guard, (3.4, 4.0, 3.2), "Weapon_R", M_GOLD, relief=0.20)
    c.ellipsoid(guard + np.array([-2.2, 0.0, 0.0]), (1.6, 2.2, 2.2), "Weapon_R", FIXED_ID["eye_light"], relief=0.22)
    c.ellipsoid(guard + np.array([+2.2, 0.0, 0.0]), (1.6, 2.2, 2.2), "Weapon_R", FIXED_ID["eye_light"], relief=0.22)

    # 長さ 56 vox の優美でシャープな白銀ブレード（エッジ純白＋中央の蒼銀ライン）
    tip = guard + axis * 56.0
    lo = np.minimum(guard, tip) - np.array([5.0, 10.0, 10.0])
    hi = np.maximum(guard, tip) + np.array([5.0, 10.0, 10.0])
    b = c._slice_for(lo, hi)
    if b is not None:
        sl, gx, gy, gz = b
        dx = gx - guard[0]
        dy = gy - guard[1]
        dz = gz - guard[2]
        along = dx * axis[0] + dy * axis[1] + dz * axis[2]
        across = dx * fwd[0] + dy * fwd[1] + dz * fwd[2]
        side = np.abs(dx)
        blade_len = 58.0
        taper = np.where(along < 42.0, 4.2 - 0.025 * along, 3.15 * np.clip((blade_len - along) / 16.0, 0.0, 1.0) ** 1.15)
        thick = np.where(np.abs(across) < taper * 0.42, 1.85, 0.98)
        blade = (along >= 1.5) & (along <= blade_len) & (np.abs(across) <= taper) & (side <= thick)
        c._apply(sl, blade, "Weapon_R", M_ARMOR, relief=0.12)
        edge = blade & (np.abs(across) >= taper - 1.3)
        c.paint_slice(sl, edge, "Weapon_R", FIXED_ID["armor_h"], relief=0.24)
        ridge = blade & (np.abs(across) <= 0.9) & (along <= 38.0)
        c.paint_slice(sl, ridge, "Weapon_R", FIXED_ID["eye_light"], relief=0.10)


def _sculpt_shield_l(c: _Canvas):
    # 左手 [81.0, 48.0, 60.0] に装着する聖騎士の紋章盾（白銀縁＋紺青＋金太陽十字＋宝石）
    sx, sy, sz = 86.5, 47.5, 60.0
    c.capsule((81.0, 48.0, 60.0), (sx, sy, sz), 2.8, 2.8, "Shield_L", M_LEATHER, overwrite=False)

    nx, ny = 0.92, -0.39
    tx, ty = 0.39, 0.92
    b = c._slice_for((sx - 12, sy - 18, sz - 26), (sx + 14, sy + 18, sz + 22))
    if b is not None:
        sl, gx, gy, gz = b
        dx = gx - sx
        dy = gy - sy
        dz = gz - sz
        depth = dx * nx + dy * ny
        u = dx * tx + dy * ty
        v = dz
        half_w = np.where(
            v >= 4.0,
            13.5 * np.sqrt(np.clip(1.0 - ((v - 4.0) / 17.5) ** 2, 0.0, 1.0)),
            13.5 * np.clip((v + 24.5) / 28.5, 0.0, 1.0) ** 0.78,
        )
        curve = 2.2 * (1.0 - (u / 15.0) ** 2)
        body = (v >= -24.0) & (v <= 20.5) & (np.abs(u) <= half_w) & (depth >= curve - 2.4) & (depth <= curve + 2.3)
        c._apply(sl, body, "Shield_L", M_NAVY, relief=0.04)

        rim = body & ((np.abs(u) >= half_w - 2.6) | (v >= 17.5) | (v <= -20.5))
        c.paint_slice(sl, rim, "Shield_L", M_ARMOR, relief=0.16)
        inner_gold = body & ~rim & ((np.abs(u) >= half_w - 4.0) | (v >= 16.0))
        c.paint_slice(sl, inner_gold, "Shield_L", M_GOLD, relief=0.18)

        outer = body & (depth >= curve + 0.6) & ~rim
        cross = outer & (
            ((np.abs(u) <= 2.1) & (v >= -15.5) & (v <= 13.5)) |
            ((np.abs(v - 2.5) <= 2.1) & (np.abs(u) <= 9.2))
        )
        c.paint_slice(sl, cross, "Shield_L", M_GOLD, relief=0.22)
        gem = (u ** 2 + (v - 2.5) ** 2 <= 3.6 ** 2) & (depth >= curve + 1.0) & (depth <= curve + 3.8)
        c._apply(sl, gem, "Shield_L", FIXED_ID["eye_light"], relief=0.25)


def _enforce_clean_components(c: _Canvas):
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
            c.relief[drop] = 0.0


def _smooth_normals(filled: np.ndarray):
    f = filled.astype(np.float32)
    for _ in range(2):
        p = np.pad(f, 1, mode="constant")
        f = (p[:-2, 1:-1, 1:-1] + p[1:-1, 1:-1, 1:-1] * 2.0 + p[2:, 1:-1, 1:-1]) * 0.25
        p = np.pad(f, 1, mode="constant")
        f = (p[1:-1, :-2, 1:-1] + p[1:-1, 1:-1, 1:-1] * 2.0 + p[1:-1, 2:, 1:-1]) * 0.25
        p = np.pad(f, 1, mode="constant")
        f = (p[1:-1, 1:-1, :-2] + p[1:-1, 1:-1, 1:-1] * 2.0 + p[1:-1, 1:-1, 2:]) * 0.25
    gx, gy, gz = np.gradient(f)
    nx, ny, nz = -gx, -gy, -gz
    norm = np.sqrt(nx * nx + ny * ny + nz * nz) + 1e-6
    return nx / norm, ny / norm, nz / norm


def _paint_colors(c: _Canvas, palette_index):
    filled = c.owner > 0
    nx, ny, nz = _smooth_normals(filled)
    ld = np.array([-0.38, -0.60, 0.70], dtype=np.float32)
    ld /= np.linalg.norm(ld)
    s = nx * ld[0] + ny * ld[1] + nz * ld[2] + c.relief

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

    # 肌は柔らかく滑らかに（影が出すぎないように明るめ基準）
    ramp(M_SKIN,    (-0.28, 0.28),              ("skin_d", "skin_m", "skin_l"))
    ramp(M_HAIR,    (-0.34, -0.06, 0.28, 0.62), ("hair_s", "hair_d", "hair_m", "hair_l", "hair_h"))
    ramp(M_ARMOR,   (-0.20, 0.16, 0.50),        ("armor_d", "armor_m", "armor_l", "armor_h"))
    ramp(M_GOLD,    (-0.10, 0.30),              ("gold_d", "gold_m", "gold_l"))
    ramp(M_CRIMSON, (-0.16, 0.24),              ("crimson_d", "crimson_m", "crimson_l"))
    ramp(M_NAVY,    (-0.16, 0.24),              ("navy_d", "navy_m", "navy_l"))
    ramp(M_WHITE,   (0.05,),                    ("white_d", "white_l"))
    ramp(M_LEATHER, (-0.12, 0.28),              ("leather_d", "leather_m", "leather_l"))

    for name, fid in FIXED_ID.items():
        out[c.mat == fid] = palette_index[name]
    return out


def build_knight96_parts(palette_index=INDEX):
    """ボーン名ごとの排他的な 96 vox/tile 3D ボクセル配列辞書を返す。"""
    c = _Canvas()
    _sculpt_legs(c)
    _sculpt_pelvis_and_skirt(c)
    _sculpt_spine_and_cape(c)
    _sculpt_head_and_ponytail(c)
    _sculpt_arms(c)
    _sculpt_weapon_r(c)
    _sculpt_shield_l(c)
    _enforce_clean_components(c)
    colors = _paint_colors(c, palette_index)
    return {name: np.where(c.owner == PART_ID[name], colors, 0) for name in PART_NAMES}


def build_knight96(palette_index=INDEX):
    """全パーツを合成した 3D ボクセル配列を返す。"""
    parts = build_knight96_parts(palette_index)
    merged = np.zeros(SHAPE, dtype=np.uint8)
    for grid in parts.values():
        m = grid > 0
        merged[m] = grid[m]
    return merged
