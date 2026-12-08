"""48 vox/tile スケルトン・ナイト（骸骨剣士）の数式3D造形。

座標系（ボクセル空間 Z-up）:
  X: 0..63 (中心 32, +X = キャラ左 / 盾側, -X = キャラ右 / 剣側)
  Y: 0..63 (中心 32, -Y = 正面, +Y = 背面)
  Z: 0..75 (接地 Z=0, 全高 ~72 vox = 1.50 m @ 48 vox/tile)
"""

import numpy as np

if __package__:
    from .procedural_statues import _largest_component
else:
    from procedural_statues import _largest_component


TILE_VOX = 48
SHAPE = (64, 64, 76)

PALETTE = {
    "bone_s":    (106, 98, 92),
    "bone_d":    (148, 138, 126),
    "bone_m":    (196, 187, 170),
    "bone_l":    (228, 222, 208),
    "bone_h":    (246, 244, 236),
    "iron_d":    (44, 48, 62),
    "iron_m":    (76, 84, 102),
    "iron_l":    (120, 130, 150),
    "iron_h":    (170, 182, 200),
    "gold_d":    (116, 84, 34),
    "gold_m":    (174, 132, 54),
    "gold_l":    (226, 188, 92),
    "cloth_d":   (82, 22, 36),
    "cloth_m":   (138, 36, 56),
    "cloth_l":   (188, 60, 78),
    "leather_d": (58, 40, 32),
    "leather_m": (96, 66, 48),
    "eye_dark":  (22, 16, 28),
    "soul_d":    (112, 46, 192),
    "soul_m":    (178, 102, 255),
    "soul_l":    (238, 212, 255),
}
INDEX = {name: i for i, name in enumerate(PALETTE, 1)}

# 素材グループID（法線ベース階調ペイント用）
MAT_BONE = 1
MAT_IRON = 2
MAT_GOLD = 3
MAT_CLOTH = 4
MAT_LEATHER = 5
MAT_EYE_DARK = 6
MAT_SOUL_D = 7
MAT_SOUL_M = 8
MAT_SOUL_L = 9
MAT_BONE_S = 10
MAT_IRON_H = 11

PART_NAMES = (
    "Pelvis", "Spine", "Head", "Jaw",
    "UpperArm_L", "Forearm_L", "Shield_L",
    "UpperArm_R", "Forearm_R", "Weapon_R",
    "Thigh_L", "Shin_L", "Foot_L",
    "Thigh_R", "Shin_R", "Foot_R",
)
PART_ID = {name: i for i, name in enumerate(PART_NAMES, 1)}


def _grid_coords():
    xs = np.arange(SHAPE[0], dtype=np.float32) + 0.5
    ys = np.arange(SHAPE[1], dtype=np.float32) + 0.5
    zs = np.arange(SHAPE[2], dtype=np.float32) + 0.5
    return np.meshgrid(xs, ys, zs, indexing="ij")


class _Canvas:
    """排他的なパーツ所有と素材種別を同時に記録する3D数式キャンバス。"""

    def __init__(self):
        self.x, self.y, self.z = _grid_coords()
        self.owner = np.zeros(SHAPE, dtype=np.uint8)
        self.mat = np.zeros(SHAPE, dtype=np.uint8)
        self.relief = np.zeros(SHAPE, dtype=np.float32)

    def _put(self, mask, part_name, mat, relief=0.0, overwrite=True):
        pid = PART_ID[part_name]
        if not overwrite:
            mask = mask & (self.owner == 0)
        if not np.any(mask):
            return
        self.owner[mask] = pid
        self.mat[mask] = mat
        if relief != 0.0:
            self.relief[mask] = relief

    def paint_only(self, mask, part_name, mat, relief=0.0):
        """指定パーツ内の既存ボクセルだけ素材を上書きする（ディテール刻み用）。"""
        m = mask & (self.owner == PART_ID[part_name])
        if not np.any(m):
            return
        self.mat[m] = mat
        if relief != 0.0:
            self.relief[m] = relief

    def carve(self, mask, part_name=None):
        """指定領域をくり抜く（眼窩・肋骨隙間など）。"""
        m = mask if part_name is None else (mask & (self.owner == PART_ID[part_name]))
        self.owner[m] = 0
        self.mat[m] = 0
        self.relief[m] = 0.0

    def ellipsoid(self, center, radii, part_name, mat, relief=0.0, overwrite=True):
        cx, cy, cz = center
        rx, ry, rz = radii
        d = ((self.x - cx) / rx) ** 2 + ((self.y - cy) / ry) ** 2 + ((self.z - cz) / rz) ** 2
        self._put(d <= 1.0, part_name, mat, relief, overwrite)

    def capsule(self, a, b, ra, rb, part_name, mat, scale=(1.0, 1.0, 1.0), relief=0.0, overwrite=True):
        a = np.asarray(a, dtype=np.float32)
        b = np.asarray(b, dtype=np.float32)
        ab = b - a
        denom = float(np.dot(ab, ab))
        if denom < 1e-6:
            self.ellipsoid(a, (ra * scale[0], ra * scale[1], ra * scale[2]), part_name, mat, relief, overwrite)
            return
        t = ((self.x - a[0]) * ab[0] + (self.y - a[1]) * ab[1] + (self.z - a[2]) * ab[2]) / denom
        t = np.clip(t, 0.0, 1.0)
        px = a[0] + t * ab[0]
        py = a[1] + t * ab[1]
        pz = a[2] + t * ab[2]
        r = ra + (rb - ra) * t
        d2 = ((self.x - px) / scale[0]) ** 2 + ((self.y - py) / scale[1]) ** 2 + ((self.z - pz) / scale[2]) ** 2
        self._put(d2 <= r * r, part_name, mat, relief, overwrite)

    def box(self, lo, hi, part_name, mat, relief=0.0, overwrite=True):
        m = (
            (self.x >= lo[0]) & (self.x <= hi[0]) &
            (self.y >= lo[1]) & (self.y <= hi[1]) &
            (self.z >= lo[2]) & (self.z <= hi[2])
        )
        self._put(m, part_name, mat, relief, overwrite)


def _sculpt_pelvis(c: _Canvas):
    # 腸骨・仙骨・腰椎下部
    c.ellipsoid((32.0, 32.0, 32.2), (8.2, 5.0, 3.8), "Pelvis", MAT_BONE)
    c.ellipsoid((26.5, 31.8, 31.5), (3.4, 3.8, 3.2), "Pelvis", MAT_BONE)
    c.ellipsoid((37.5, 31.8, 31.5), (3.4, 3.8, 3.2), "Pelvis", MAT_BONE)
    # 骨盤の窪み感（左右の暗影）
    c.ellipsoid((32.0, 32.5, 34.8), (3.2, 3.2, 2.5), "Pelvis", MAT_BONE)

    # 革ベルト（z=32.5..35.2）＋前面の古金バックル
    belt = (
        (((c.x - 32.0) / 8.8) ** 2 + ((c.y - 32.0) / 5.7) ** 2 <= 1.0) &
        (((c.x - 32.0) / 6.2) ** 2 + ((c.y - 32.0) / 3.2) ** 2 >= 0.72) &
        (c.z >= 32.6) & (c.z <= 35.4)
    )
    c._put(belt, "Pelvis", MAT_LEATHER)
    c.box((29.5, 25.6, 32.2), (34.5, 27.6, 35.6), "Pelvis", MAT_GOLD, relief=0.15)
    c.box((30.8, 25.4, 33.2), (33.2, 26.8, 34.6), "Pelvis", MAT_IRON, relief=-0.10)

    # 前面のボロボロに裂けた深紅の腰布（タパード）
    front_wave = 20.5 + 2.4 * np.sin((c.x - 32.0) * 0.95) + 1.6 * np.cos((c.x - 32.0) * 1.9)
    front_y = 26.6 - 0.08 * (33.0 - c.z)
    front_cloth = (
        (np.abs(c.x - 32.0) <= 4.8 + 0.10 * (33.0 - c.z)) &
        (c.z >= front_wave) & (c.z <= 33.2) &
        (np.abs(c.y - front_y) <= 1.25)
    )
    # 縦の裂け目
    slit_f = (np.abs(c.x - 34.4) < 0.75) & (c.z < 26.5)
    c._put(front_cloth & ~slit_f, "Pelvis", MAT_CLOTH, relief=0.05)
    # 縁の古金ライン
    gold_trim_f = front_cloth & ~slit_f & (np.abs(np.abs(c.x - 32.0) - (4.2 + 0.09 * (33.0 - c.z))) < 0.85) & (c.z > 24.5)
    c.paint_only(gold_trim_f, "Pelvis", MAT_GOLD)

    # 背面のボロ腰布（マント裾風）
    back_wave = 21.5 + 2.2 * np.cos((c.x - 32.0) * 0.85) + 1.4 * np.sin((c.x - 32.0) * 1.7)
    back_y = 37.2 + 0.14 * (33.0 - c.z)
    back_cloth = (
        (np.abs(c.x - 32.0) <= 6.2 + 0.12 * (33.0 - c.z)) &
        (c.z >= back_wave) & (c.z <= 33.5) &
        (np.abs(c.y - back_y) <= 1.25)
    )
    slit_b = (np.abs(c.x - 29.2) < 0.85) & (c.z < 27.0)
    c._put(back_cloth & ~slit_b, "Pelvis", MAT_CLOTH, relief=-0.04)


def _sculpt_spine(c: _Canvas):
    # 背骨（骨盤奥 z=33.2 へ差し込んで激しい腰捻りでも隙間を出さない）
    c.capsule((32.0, 34.0, 33.2), (32.0, 35.4, 51.5), 2.5, 2.2, "Spine", MAT_BONE, overwrite=False)
    c.capsule((32.0, 34.8, 35.2), (32.0, 35.4, 51.5), 2.3, 2.2, "Spine", MAT_BONE)
    # 首骨（頸椎、Head の底へ差し込み）
    c.capsule((32.0, 34.0, 51.0), (32.0, 32.4, 56.5), 2.2, 2.1, "Spine", MAT_BONE)
    # 背中の棘突起（椎骨のギザギザ突起）
    for vz in (37.5, 40.5, 43.5, 46.5, 49.5):
        c.ellipsoid((32.0, 37.8, vz), (1.3, 1.8, 1.1), "Spine", MAT_BONE, relief=0.12)

    # 胸奥の妖しい魂火（Soul Core: 肋骨の隙間から鮮やかに覗く！）
    c.ellipsoid((32.0, 30.6, 44.0), (4.4, 3.0, 4.8), "Spine", MAT_SOUL_D)
    c.ellipsoid((32.0, 29.8, 44.0), (3.3, 2.3, 3.7), "Spine", MAT_SOUL_M)
    c.ellipsoid((32.0, 29.0, 44.2), (1.9, 1.5, 2.2), "Spine", MAT_SOUL_L)
    # 背骨と魂火を内側から繋ぐ支持柱（連結保証）
    c.box((30.4, 31.2, 40.5), (33.6, 35.2, 47.4), "Spine", MAT_SOUL_D, overwrite=False)

    # 4段のシャープな立体肋骨（隙間をしっかり開けて胸奥の魂火を見せる！）
    rib_specs = [
        (38.6, 6.4, 4.1, 0.72),
        (42.0, 7.7, 4.9, 0.76),
        (45.5, 8.3, 5.3, 0.78),
        (49.0, 7.8, 4.9, 0.76),
    ]
    for rz, rx, ry, thick in rib_specs:
        # 楕円リング（前面やや下へ傾いたシャープな肋骨アーチ）
        z_local = c.z - (rz - 0.14 * (35.0 - c.y))
        ell = np.sqrt(((c.x - 32.0) / rx) ** 2 + ((c.y - 31.6) / ry) ** 2)
        ring = (np.abs(ell - 1.0) <= 0.18) & (np.abs(z_local) <= thick)
        # 最下段は前面中央が開く（浮遊肋骨風）
        if rz < 39.5:
            ring &= ~((c.y < 29.6) & (np.abs(c.x - 32.0) < 3.8))
        c._put(ring, "Spine", MAT_BONE, relief=0.10)

    # 前面中央の細い胸骨（Sternum: 魂火を隠しすぎないシャープ幅）
    c.capsule((32.0, 26.8, 42.0), (32.0, 26.6, 50.0), 1.15, 1.45, "Spine", MAT_BONE, scale=(1.05, 0.70, 1.0), relief=0.12)

    # 鎖骨（左右の肩ピボット x=21 / 43 へしっかり伸びて面接触！）
    for sign in (-1.0, 1.0):
        c.capsule((32.0, 28.5, 50.2), (32.0 + sign * 11.2, 31.8, 49.4), 1.6, 2.0, "Spine", MAT_BONE, relief=0.10)
        # 肩甲骨（背中側からも肩へ繋ぐ）
        c.capsule((32.0 + sign * 2.5, 35.8, 46.0), (32.0 + sign * 10.5, 33.2, 49.2), 1.8, 1.9, "Spine", MAT_BONE)


def _sculpt_head_and_jaw(c: _Canvas):
    # 頭蓋骨（上顎・脳頭蓋: z=55.5..72.0）
    c.ellipsoid((32.0, 32.6, 65.2), (7.6, 8.2, 7.0), "Head", MAT_BONE)
    # 張り出した頬骨・眉弓
    c.ellipsoid((32.0, 25.8, 65.8), (6.9, 2.6, 1.9), "Head", MAT_BONE, relief=0.14)
    c.ellipsoid((26.8, 26.6, 60.4), (3.1, 2.8, 2.3), "Head", MAT_BONE, relief=0.12)
    c.ellipsoid((37.2, 26.6, 60.4), (3.1, 2.8, 2.3), "Head", MAT_BONE, relief=0.12)
    # 上顎ブロック（歯槽）
    c.ellipsoid((32.0, 25.8, 58.6), (5.0, 3.6, 2.6), "Head", MAT_BONE)
    c.box((27.8, 22.8, 56.2), (36.2, 28.0, 58.6), "Head", MAT_BONE)
    # 首受け（後頭底部で Spine としっかり面接触）
    c.ellipsoid((32.0, 32.4, 57.0), (3.4, 3.4, 2.4), "Head", MAT_BONE)

    # こめかみの彫り込み（立体感）
    for sign in (-1.0, 1.0):
        temple = (
            ((c.x - (32.0 + sign * 7.6)) / 1.8) ** 2 +
            ((c.y - 28.4) / 2.6) ** 2 +
            ((c.z - 63.0) / 3.0) ** 2
        ) <= 1.0
        c.carve(temple, "Head")

    # 深く窪んだ漆黒の眼窩＋妖しく光る紫の魔力瞳！
    for sign in (-1.0, 1.0):
        ex = 32.0 + sign * 3.6
        # 眼窩の縁を暗く深く彫る
        socket = (
            ((c.x - ex) / 2.5) ** 2 +
            ((c.z - 62.6) / 2.4) ** 2 <= 1.0
        ) & (c.y >= 22.0) & (c.y <= 26.6)
        c.paint_only(socket, "Head", MAT_EYE_DARK)
        # 眼窩の奥手前 1.5 vox を少し窪ませる
        shallow = (
            ((c.x - ex) / 1.9) ** 2 +
            ((c.z - 62.5) / 1.8) ** 2 <= 1.0
        ) & (c.y < 25.2)
        c.carve(shallow, "Head")
        # 眼窩奥の壁を漆黒にして、中心に光る紫瞳を置く
        back_wall = (
            ((c.x - ex) / 2.2) ** 2 +
            ((c.z - 62.5) / 2.1) ** 2 <= 1.0
        ) & (c.y >= 25.0) & (c.y <= 27.6)
        c._put(back_wall, "Head", MAT_EYE_DARK)
        pupil_glow = (
            (np.abs(c.x - ex) <= 1.1) &
            (np.abs(c.z - 62.4) <= 1.0) &
            (c.y >= 25.0) & (c.y <= 26.4)
        )
        c._put(pupil_glow, "Head", MAT_SOUL_M)
        pupil_core = (
            (np.abs(c.x - ex) <= 0.55) &
            (np.abs(c.z - 62.5) <= 0.55) &
            (c.y >= 24.8) & (c.y <= 25.8)
        )
        c._put(pupil_core, "Head", MAT_SOUL_L)

    # 鼻腔（逆三角の暗窩）
    nose = (
        (np.abs(c.x - 32.0) <= 0.6 + 0.55 * np.clip(61.0 - c.z, 0.0, 2.4)) &
        (c.z >= 58.8) & (c.z <= 61.2) &
        (c.y >= 22.0) & (c.y <= 25.4)
    )
    c.paint_only(nose, "Head", MAT_EYE_DARK)
    c.carve(nose & (c.y < 24.2), "Head")

    # 上歯列（歯と歯の間に暗い縦スリット）
    teeth_band = (c.z >= 56.0) & (c.z <= 57.6) & (c.y <= 24.6) & (np.abs(c.x - 32.0) <= 4.0)
    slits = teeth_band & ((np.floor(c.x).astype(int) % 2) == 0)
    c.paint_only(slits, "Head", MAT_BONE_S)

    # 額の古傷（斜めのヒビ割れ）
    crack = (
        (np.abs((c.x - 34.2) - 0.55 * (c.z - 66.5)) < 0.55) &
        (c.z >= 65.8) & (c.z <= 70.0) &
        (c.y <= 27.5)
    )
    c.paint_only(crack, "Head", MAT_BONE_S)

    # 古鉄の鋭いゴシック鉄冠（頭蓋骨にピタッとフィットし、浮き輪感を出さない）
    skull_r = np.sqrt(((c.x - 32.0) / 7.55) ** 2 + ((c.y - 32.6) / 8.15) ** 2)
    band_h = np.where(c.y < 30.0, 69.8, 69.0)
    circlet = (skull_r >= 0.85) & (skull_r <= 1.03) & (c.z >= 67.6) & (c.z <= band_h)
    # 右こめかみに戦傷の欠け
    notch = (c.x < 27.2) & (c.y < 30.0) & (c.z > 68.6)
    c._put(circlet & ~notch, "Head", MAT_IRON, relief=0.14)
    # 下縁に細い古金トリム
    c.paint_only(circlet & ~notch & (c.z <= 68.3) & (c.y < 32.0), "Head", MAT_GOLD, relief=0.16)
    # 前面中央の鋭いゴシック尖塔＋左右の小角（王冠シルエット）
    c.capsule((32.0, 24.8, 68.5), (32.0, 24.5, 74.2), 1.45, 0.45, "Head", MAT_IRON, relief=0.20)
    c.box((31.3, 24.1, 68.8), (32.7, 25.4, 71.2), "Head", MAT_GOLD, relief=0.22)
    c.capsule((36.6, 26.0, 68.4), (37.6, 25.8, 72.8), 1.15, 0.40, "Head", MAT_IRON, relief=0.16)
    c.capsule((27.4, 26.0, 68.4), (26.6, 25.8, 71.8), 1.10, 0.40, "Head", MAT_IRON, relief=0.16)

    # 下顎（Jaw: 独立パーツ、奥の顎関節で Head にしっかり面接触＆差し込み）
    # 左右の顎枝（顎関節 z=55..58.5 へ差し込み）
    for sign in (-1.0, 1.0):
        c.capsule((32.0 + sign * 4.6, 29.8, 58.2), (32.0 + sign * 4.0, 27.8, 53.0), 1.5, 1.45, "Jaw", MAT_BONE, overwrite=False)
        c.capsule((32.0 + sign * 4.0, 27.8, 53.0), (32.0 + sign * 2.4, 23.6, 52.8), 1.45, 1.55, "Jaw", MAT_BONE)
    # 顎先端＆下歯列
    c.capsule((29.2, 23.6, 52.8), (34.8, 23.6, 52.8), 1.55, 1.55, "Jaw", MAT_BONE, relief=0.08)
    c.box((28.6, 23.0, 53.6), (35.4, 25.2, 55.2), "Jaw", MAT_BONE)
    lower_slits = (c.z >= 53.8) & (c.z <= 55.2) & (c.y <= 24.6) & ((np.floor(c.x).astype(int) % 2) == 0)
    c.paint_only(lower_slits, "Jaw", MAT_BONE_S)
    # 暗い口腔内（Jaw 内側）
    c.box((29.2, 25.2, 53.2), (34.8, 29.2, 55.0), "Jaw", MAT_EYE_DARK)


def _sculpt_arms(c: _Canvas):
    for side, sign in (("L", 1.0), ("R", -1.0)):
        up = f"UpperArm_{side}"
        fore = f"Forearm_{side}"
        sx = 32.0 + sign * 11.2
        ex = 32.0 + sign * 13.5
        hx = 32.0 + sign * 13.5

        # 上腕骨（肩→肘）
        c.ellipsoid((sx, 32.0, 49.0), (2.4, 2.4, 2.4), up, MAT_BONE)
        c.capsule((sx, 32.0, 48.5), (ex, 31.0, 39.2), 1.7, 1.6, up, MAT_BONE)

        # 古鉄のスパイク付き肩当て（パウルドロン: UpperArm 所属で腕に自然追従）
        px = 32.0 + sign * 12.2
        pauldron = (
            (((c.x - px) / 4.4) ** 2 + ((c.y - 32.0) / 4.6) ** 2 + ((c.z - 49.4) / 4.2) ** 2 <= 1.0) &
            (c.z >= 46.8) &
            ((sign * (c.x - (32.0 + sign * 9.5))) >= 0.0)
        )
        c._put(pauldron, up, MAT_IRON, relief=0.14)
        # 肩当て下段の重なりプレート＆古金縁
        rim = pauldron & (c.z <= 48.0)
        c.paint_only(rim, up, MAT_GOLD, relief=0.18)
        # 外上向きの短い鉄スパイク
        c.capsule(
            (32.0 + sign * 14.5, 32.0, 51.0),
            (32.0 + sign * 17.8, 32.0, 53.8),
            1.4, 0.45, up, MAT_IRON, relief=0.18,
        )

        # 前腕（肘ボール→前腕骨→鉄籠手→握り骨手）
        c.ellipsoid((ex, 31.0, 39.0), (2.2, 2.2, 2.2), fore, MAT_BONE)
        c.capsule((ex, 31.0, 38.8), (hx, 26.2, 32.0), 1.55, 1.5, fore, MAT_BONE)
        # 手首の古鉄籠手（バンブレイス）
        c.capsule((hx, 28.2, 34.8), (hx, 26.2, 32.2), 2.15, 2.05, fore, MAT_IRON, relief=0.10)
        # 握り込んだ骨の拳（武器・盾と確実に面接触）
        c.ellipsoid((hx, 25.0, 31.0), (2.3, 2.3, 2.2), fore, MAT_BONE, relief=0.06)


def _sculpt_legs(c: _Canvas):
    for side, sign in (("L", 1.0), ("R", -1.0)):
        thigh = f"Thigh_{side}"
        shin = f"Shin_{side}"
        foot = f"Foot_{side}"
        gx = 32.0 + sign * 5.5
        kx = 32.0 + sign * 6.5

        # 大腿骨（股関節ボール→膝上）
        c.ellipsoid((gx, 32.0, 30.0), (2.5, 2.5, 2.4), thigh, MAT_BONE)
        c.capsule((gx, 32.0, 29.6), (kx, 32.0, 18.6), 1.85, 1.75, thigh, MAT_BONE)

        # 脛骨＆膝蓋骨＆錆びた鉄グリーブ（すね当て）
        c.ellipsoid((kx, 31.2, 18.2), (2.4, 2.4, 2.3), shin, MAT_BONE, relief=0.10)
        c.capsule((kx, 32.0, 18.0), (kx, 32.5, 5.4), 1.65, 1.55, shin, MAT_BONE)
        # 前面鉄グリーブ（すね当て装甲）
        greave = (
            (np.abs(c.x - kx) <= 2.35) &
            (c.y >= 28.8) & (c.y <= 32.2) &
            (c.z >= 6.4) & (c.z <= 17.4) &
            ((((c.x - kx) / 2.4) ** 2 + ((c.y - 31.8) / 3.0) ** 2) <= 1.0)
        )
        c._put(greave, shin, MAT_IRON, relief=0.10)
        # グリーブ上縁の古金ライン
        c.paint_only(greave & (c.z >= 16.0), shin, MAT_GOLD)

        # 足（z=0 にベタ接地！骨の踵＋鉄の甲当て付きつま先）
        c.ellipsoid((kx, 32.4, 4.8), (2.1, 2.2, 2.0), foot, MAT_BONE)
        c.box((kx - 2.3, 25.5, 0.0), (kx + 2.3, 35.2, 3.4), foot, MAT_IRON, relief=0.06)
        c.box((kx - 1.9, 24.4, 0.0), (kx + 1.9, 27.5, 2.5), foot, MAT_IRON, relief=0.10)
        # 足首〜甲の骨の筋
        c.capsule((kx, 32.2, 4.5), (kx, 26.8, 2.6), 1.5, 1.3, foot, MAT_BONE)


def _sculpt_weapon_r(c: _Canvas):
    # 右手拳 [18.5, 25.0, 31.0] を貫通・面接触する古剣（斜め前上向き）
    hx, hy, hz = 18.5, 25.0, 31.0
    # 刃の軸ベクトル: わずかに前傾（-Y）しながら上（+Z）へ
    axis = np.array([0.0, -0.34, 0.94], dtype=np.float32)
    axis /= np.linalg.norm(axis)
    fwd = np.array([0.0, -axis[2], axis[1]], dtype=np.float32)  # 刃の幅方向（前後）

    # 柄頭（Pommel）と革グリップ
    pommel_pos = np.array([hx, hy, hz]) - axis * 6.2
    guard_pos = np.array([hx, hy, hz]) + axis * 4.4
    c.capsule(pommel_pos, guard_pos, 1.25, 1.35, "Weapon_R", MAT_LEATHER, overwrite=False)
    c.ellipsoid(pommel_pos, (2.0, 2.0, 2.0), "Weapon_R", MAT_GOLD, relief=0.15)

    # 無骨な鉄のクロスガード（わずかに刃先側へ反らせた中世騎士鍔）
    p0 = guard_pos - fwd * 5.8 + axis * 0.9
    p1 = guard_pos + fwd * 5.8 + axis * 0.9
    c.capsule(guard_pos, p0, 1.55, 1.35, "Weapon_R", MAT_IRON, scale=(1.1, 1.0, 1.0), relief=0.14)
    c.capsule(guard_pos, p1, 1.55, 1.35, "Weapon_R", MAT_IRON, scale=(1.1, 1.0, 1.0), relief=0.14)
    c.ellipsoid(guard_pos, (2.1, 2.4, 1.9), "Weapon_R", MAT_GOLD, relief=0.18)

    # 刃（長さ 32 vox、幅 5.0→0.5 vox の堂々たる両刃ブロードソード）
    dx = c.x - guard_pos[0]
    dy = c.y - guard_pos[1]
    dz = c.z - guard_pos[2]
    along = dx * axis[0] + dy * axis[1] + dz * axis[2]
    across = dx * fwd[0] + dy * fwd[1] + dz * fwd[2]
    side = np.abs(dx)

    blade_len = 32.0
    taper = np.where(along < 25.0, 2.6 - 0.024 * along, 2.0 * np.clip((blade_len - along) / 7.0, 0.0, 1.0))
    thick = np.where(np.abs(across) < taper * 0.45, 1.2, 0.74)
    blade = (along >= 0.8) & (along <= blade_len) & (np.abs(across) <= taper) & (side <= thick)

    # リアルな刃こぼれ（欠け 1 箇所）
    chip = (along >= 14.5) & (along <= 16.8) & (across < -1.1)
    blade &= ~chip

    c._put(blade, "Weapon_R", MAT_IRON, relief=0.05)
    # 刃の明るいエッジハイライト
    edge = blade & (np.abs(across) >= taper - 0.95)
    c.paint_only(edge, "Weapon_R", MAT_IRON_H, relief=0.22)
    # 中央の暗い樋（フラー）
    fuller = blade & (np.abs(across) <= 0.7) & (along <= 22.0)
    c.paint_only(fuller, "Weapon_R", MAT_IRON, relief=-0.26)


def _sculpt_shield_l(c: _Canvas):
    # 左手拳 [45.5, 25.0, 31.0] の外側に面接触する鉄縁カイトシールド
    sx, sy, sz = 49.0, 24.8, 31.5
    # 盾の持ち手バー（左拳と確実に面接触！）
    c.capsule((45.5, 25.0, 31.0), (sx, sy, sz - 0.5), 1.6, 1.6, "Shield_L", MAT_LEATHER, overwrite=False)

    # 盾の面はわずかに斜め前外向き（法線 ≈ (+0.92, -0.39, 0)）
    nx, ny = 0.92, -0.39
    tx, ty = 0.39, 0.92  # 盾の横方向
    dx = c.x - sx
    dy = c.y - sy
    dz = c.z - sz
    depth = dx * nx + dy * ny
    u = dx * tx + dy * ty  # 横 (-7.5..+7.5)
    v = dz                 # 縦 (-12.5..+10.5)

    # カイトシールド輪郭: 上部は丸みのある幅広、下部は尖る
    half_w = np.where(
        v >= 2.0,
        7.2 * np.sqrt(np.clip(1.0 - ((v - 2.0) / 9.2) ** 2, 0.0, 1.0)),
        7.2 * np.clip((v + 12.8) / 14.8, 0.0, 1.0) ** 0.78,
    )
    # 少し曲面カーブ（外側へ膨らむ）
    curve = 1.15 * (1.0 - (u / 8.0) ** 2)
    shield_body = (
        (v >= -12.6) & (v <= 10.6) &
        (np.abs(u) <= half_w) &
        (depth >= curve - 1.5) & (depth <= curve + 1.45)
    )
    # 斜めの戦傷ノッチ（右肩縁に小さな欠け）
    notch = (v >= 5.5) & (v <= 7.8) & (u >= half_w - 1.6) & (u > 0)
    shield_body &= ~notch

    # ベースは深紅の塗装板
    c._put(shield_body, "Shield_L", MAT_CLOTH, relief=0.05)

    # 鉄の外枠リム
    is_rim = shield_body & ((np.abs(u) >= half_w - 1.55) | (v >= 8.8) | (v <= -10.8))
    c.paint_only(is_rim, "Shield_L", MAT_IRON, relief=0.14)

    # 盾の前面（外側）に古金の十字紋章＋中央ボス
    outer_face = shield_body & (depth >= curve + 0.35)
    cross = outer_face & ~is_rim & (
        ((np.abs(u) <= 1.25) & (v >= -8.5) & (v <= 7.2)) |
        ((np.abs(v - 1.5) <= 1.25) & (np.abs(u) <= 5.2))
    )
    c.paint_only(cross, "Shield_L", MAT_GOLD, relief=0.18)
    boss = (u ** 2 + (v - 1.5) ** 2 <= 2.3 ** 2) & (depth >= curve + 0.5) & (depth <= curve + 2.3)
    c._put(boss, "Shield_L", MAT_IRON_H, relief=0.22)


def _enforce_clean_components(c: _Canvas):
    """各パーツを最大連結成分のみに揃え、浮き小片をゼロにする。"""
    for name in PART_NAMES:
        pid = PART_ID[name]
        mask = c.owner == pid
        if not np.any(mask):
            continue
        keep = _largest_component(mask)
        drop = mask & ~keep
        c.owner[drop] = 0
        c.mat[drop] = 0
        c.relief[drop] = 0.0


def _smooth_normals(filled: np.ndarray):
    """占有ボクセルの局所勾配から疑似法線を計算（3D平滑化で立体陰影を作る）。"""
    f = filled.astype(np.float32)
    # 3軸の簡易3点ボックス平滑（2回）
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
    # 主光: 左上前方（-X, -Y, +Z）から当ててクォータービューで立体感を強調
    ld = np.array([-0.42, -0.58, 0.70], dtype=np.float32)
    ld /= np.linalg.norm(ld)
    shade = nx * ld[0] + ny * ld[1] + nz * ld[2] + c.relief

    # 座標ハッシュによる微細な経年テクスチャ斑（左右対称性を保ちつつフラット防止）
    ix = np.arange(SHAPE[0])[:, None, None]
    iy = np.arange(SHAPE[1])[None, :, None]
    iz = np.arange(SHAPE[2])[None, None, :]
    sx = np.minimum(ix, SHAPE[0] - 1 - ix)
    h = ((sx * 73856093) ^ (iy * 19349663) ^ (iz * 83492791)) & 255
    grain = (h.astype(np.float32) / 255.0 - 0.5) * 0.14
    s = shade + grain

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

    ramp(MAT_BONE,    (-0.34, -0.06, 0.26, 0.58), ("bone_s", "bone_d", "bone_m", "bone_l", "bone_h"))
    ramp(MAT_IRON,    (-0.15, 0.22, 0.54),        ("iron_d", "iron_m", "iron_l", "iron_h"))
    ramp(MAT_GOLD,    (-0.08, 0.30),              ("gold_d", "gold_m", "gold_l"))
    ramp(MAT_CLOTH,   (-0.14, 0.22),              ("cloth_d", "cloth_m", "cloth_l"))
    ramp(MAT_LEATHER, (0.08,),                    ("leather_d", "leather_m"))

    out[c.mat == MAT_EYE_DARK] = palette_index["eye_dark"]
    out[c.mat == MAT_SOUL_D] = palette_index["soul_d"]
    out[c.mat == MAT_SOUL_M] = palette_index["soul_m"]
    out[c.mat == MAT_SOUL_L] = palette_index["soul_l"]
    out[c.mat == MAT_BONE_S] = palette_index["bone_s"]
    out[c.mat == MAT_IRON_H] = palette_index["iron_h"]
    return out


def build_skeleton_parts(palette_index=INDEX):
    """ボーン名ごとの排他的な 3D ボクセル配列辞書を返す。"""
    c = _Canvas()
    _sculpt_pelvis(c)
    _sculpt_spine(c)
    _sculpt_head_and_jaw(c)
    _sculpt_arms(c)
    _sculpt_legs(c)
    _sculpt_weapon_r(c)
    _sculpt_shield_l(c)
    _enforce_clean_components(c)
    colors = _paint_colors(c, palette_index)
    return {name: np.where(c.owner == PART_ID[name], colors, 0) for name in PART_NAMES}


def build_skeleton(palette_index=INDEX):
    """全パーツを合成した 3D ボクセル配列を返す。"""
    parts = build_skeleton_parts(palette_index)
    merged = np.zeros(SHAPE, dtype=np.uint8)
    for grid in parts.values():
        mask = grid > 0
        merged[mask] = grid[mask]
    return merged
