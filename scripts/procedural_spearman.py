"""参考画像（Light Spearman, 3 Heads）準拠の面取りブロック造形。

`humanoid_base3h`（athletic 体格）を土台に、
ツンツン青髪＋後ろ結びクリーム鉢巻き（Headband）・深青マフラー＆金菱形ブローチ・
左肩のみの非対称銀肩当て・軽銀胸当て＆斜め革帯・ユリ紋様入り青タバード・
腰ポーチ・長槍（Weapon_R）を構築する。
"""

from __future__ import annotations

import numpy as np

if __package__:
    from .humanoid_base3h import (
        BASE_PART_NAMES,
        BlockCanvas,
        S,
        SHAPE,
        TILE_VOX,
        paint_chibi_eyes,
        paint_shaded_colors,
        sculpt_base_head,
    )
else:
    from humanoid_base3h import (
        BASE_PART_NAMES,
        BlockCanvas,
        S,
        SHAPE,
        TILE_VOX,
        paint_chibi_eyes,
        paint_shaded_colors,
        sculpt_base_head,
    )


PALETTE = {
    # Hair (Cobalt Royal Blue)
    "hair_s":    (36, 52, 92),
    "hair_d":    (52, 74, 128),
    "hair_m":    (74, 102, 166),
    "hair_l":    (106, 136, 200),
    # Skin
    "skin_d":    (220, 174, 146),
    "skin_m":    (248, 214, 186),
    "skin_l":    (255, 232, 210),
    # Cloth (Warm Cream)
    "cream_d":   (200, 186, 166),
    "cream_m":   (238, 226, 206),
    "cream_l":   (252, 246, 232),
    # Cloth (Deep Navy Blue — Scarf & Tabard)
    "blue_d":    (38, 52, 86),
    "blue_m":    (56, 78, 122),
    "blue_l":    (82, 108, 158),
    # Light Metal Armor & Spearhead (Silver)
    "steel_d":   (126, 132, 146),
    "steel_m":   (174, 180, 196),
    "steel_l":   (222, 228, 242),
    # Trim / Buckle / Brooch (Gold)
    "gold_d":    (168, 126, 58),
    "gold_m":    (220, 178, 92),
    "gold_l":    (246, 216, 136),
    # Leather / Boots / Shaft (Brown)
    "brown_d":   (56, 38, 30),
    "brown_m":   (92, 62, 48),
    "brown_l":   (128, 88, 66),
    # Dark Trousers / Gloves
    "dark_d":    (46, 40, 42),
    "dark_m":    (72, 62, 66),
    "dark_l":    (100, 88, 92),
    # Eyes (Deep Indigo-Brown)
    "eye_dark":  (34, 34, 48),
    "eye_iris":  (68, 72, 104),
    "eye_white": (250, 248, 246),
}
INDEX = {name: i for i, name in enumerate(PALETTE, 1)}

M_HAIR, M_SKIN, M_CREAM, M_BLUE, M_STEEL, M_GOLD, M_BROWN, M_DARK = 1, 2, 3, 4, 5, 6, 7, 8

M_FIXED_BASE = 20
FIXED_NAMES = (
    "eye_dark", "eye_iris", "eye_white", "skin_d", "cream_l", "cream_d",
    "gold_m", "gold_l", "steel_l",
)
FIXED_ID = {name: M_FIXED_BASE + i for i, name in enumerate(FIXED_NAMES)}

RAMPS = {
    M_HAIR:  ((-0.34, -0.02, 0.42), ("hair_s", "hair_d", "hair_m", "hair_l")),
    M_SKIN:  ((-0.36, 0.42),        ("skin_d", "skin_m", "skin_l")),
    M_CREAM: ((-0.24, 0.34),        ("cream_d", "cream_m", "cream_l")),
    M_BLUE:  ((-0.24, 0.32),        ("blue_d", "blue_m", "blue_l")),
    M_STEEL: ((-0.22, 0.30),        ("steel_d", "steel_m", "steel_l")),
    M_GOLD:  ((-0.20, 0.30),        ("gold_d", "gold_m", "gold_l")),
    M_BROWN: ((-0.24, 0.30),        ("brown_d", "brown_m", "brown_l")),
    M_DARK:  ((-0.22, 0.30),        ("dark_d", "dark_m", "dark_l")),
}

PART_NAMES = BASE_PART_NAMES + ("Headband", "Weapon_R")


def _sculpt_legs(c: BlockCanvas):
    """茶革ロングブーツ（金帯付き）＋暗茶ズボン。"""
    for side, cx in (("R", 20), ("L", 28)):
        foot, shin, thigh = f"Foot_{side}", f"Shin_{side}", f"Thigh_{side}"
        c.block(cx - 2.5, 19.5, 0, cx + 2.5, 27.5, 1.5, foot, M_BROWN, bias=-0.32)
        c.block(cx - 2.0, 20.5, 1.5, cx + 2.0, 27.0, 4.5, foot, M_BROWN)
        c.block(cx - 2.0, 19.5, 1.5, cx + 2.0, 21.5, 2.5, foot, M_BROWN, bias=0.08)
        c.paint_fine((cx - 2.0) * S, 20.5 * S, 6, (cx + 2.0) * S, 27.0 * S, 8, foot, M_GOLD, bias=0.14)

        c.fine_box((cx - 2.0) * S, 21 * S, 9, (cx + 2.0) * S, 27 * S, 16, shin, M_BROWN)
        c.fine_box((cx - 2.5) * S, 20.5 * S, 13, (cx + 2.5) * S, 27 * S, 16, shin, M_BROWN, bias=-0.06, overwrite=False)
        c.paint_fine((cx - 2.5) * S, 20.5 * S, 13, (cx + 2.5) * S, 27 * S, 14, shin, M_GOLD, bias=0.14)
        # 暗茶ズボン
        c.fine_box((cx - 1.8) * S, 21.5 * S, 16, (cx + 1.8) * S, 26.5 * S, 23, shin, M_DARK)
        c.fine_box((cx - 1.8) * S, 21.5 * S, 23, (cx + 1.8) * S, 26.5 * S, 38, thigh, M_DARK)


def _sculpt_pelvis_tabard_and_pouch(c: BlockCanvas):
    """クリーム下裾＋金縁＆ユリ紋様入り青タバード（前後）＋右腰ユーティリティポーチ。"""
    c.block(18, 21, 18, 30, 27, 23, "Pelvis", M_DARK)

    # 1) クリーム白のコート下裾 (z=22..42)
    for iz in range(22, 42):
        t = (42 - iz) / 20.0
        hw = 10.0 + 4.8 * t
        hd = 5.8 + 3.4 * t
        c.fine_box(48 - hw, 48 - hd, iz, 48 + hw, 48 + hd, iz + 1, "Pelvis", M_CREAM, overwrite=(iz >= 36))

    # 2) 青いコート両脇＆背面パネル（金縁付き）
    for iz in range(21, 43):
        t = (43 - iz) / 22.0
        hw = 10.8 + 5.6 * t
        hd = 6.2 + 4.2 * t
        x0, x1 = int(round(48 - hw)), int(round(48 + hw))
        y0, y1 = int(round(48 - hd)), int(round(48 + hd))
        # 背面中央は逆V尖りタバード（z=20..42）
        c.fine_box(x0, y1 - 3, iz, x1, y1, iz + 1, "Pelvis", M_BLUE)
        c.fine_box(x0, y0 + 2, iz, x0 + 3, y1, iz + 1, "Pelvis", M_BLUE)
        c.fine_box(x1 - 3, y0 + 2, iz, x1, y1, iz + 1, "Pelvis", M_BLUE)
        if iz in (21, 22):
            c.paint_fine(x0, y0 + 2, iz, x1, y1, iz + 1, "Pelvis", M_GOLD, bias=0.14)

    # 3) 前面右寄り（+X側）の象徴的な青タバード（金縁＋白ユリ紋様 Fleur-de-Lis！）
    for iz in range(20, 42):
        hw = 5 if iz >= 24 else max(1, iz - 19)
        cx = 52
        c.fine_box(cx - hw, 37, iz, cx + hw, 41, iz + 1, "Pelvis", M_BLUE)
        c.paint_fine(cx - hw, 37, iz, cx - hw + 1, 41, iz + 1, "Pelvis", M_GOLD, bias=0.14)
        c.paint_fine(cx + hw - 1, 37, iz, cx + hw, 41, iz + 1, "Pelvis", M_GOLD, bias=0.14)
        if iz <= 24:
            c.paint_fine(cx - hw, 37, iz, cx + hw, 41, iz + 1, "Pelvis", M_GOLD, bias=0.14)
    # ユリ紋様（前面タバード＆背面中央の両方！）
    fleur = ["..X..", ".XXX.", "X.X.X", "..X..", ".XXX."]
    for ri, row in enumerate(fleur):
        zz = 30 - ri
        for ci, ch in enumerate(row):
            if ch == "X":
                c.paint_fine(50 + ci, 37, zz, 51 + ci, 39, zz + 1, "Pelvis", FIXED_ID["cream_l"])
                c.paint_fine(46 + ci, 55, zz, 47 + ci, 62, zz + 1, "Pelvis", FIXED_ID["cream_l"])

    # 4) 茶革ベルト＋金バックル＋右腰（-X）のユーティリティポーチ（Pouch Detail）
    c.fine_box(37, 40, 41, 59, 55, 46, "Pelvis", M_BROWN, bias=-0.08)
    c.fine_box(45, 38, 41, 51, 41, 46, "Pelvis", M_GOLD, bias=0.16)
    c.fine_box(47, 38, 42, 49, 40, 45, "Pelvis", M_BROWN)
    # 右腰ポーチ
    c.fine_box(35, 37, 32, 43, 44, 41, "Pelvis", M_BROWN)
    c.paint_fine(35, 37, 38, 43, 44, 41, "Pelvis", M_BROWN, bias=0.12)
    c.fine_box(38, 36, 36, 40, 38, 38, "Pelvis", M_GOLD, bias=0.20)


def _sculpt_spine_scarf_pauldron_and_arms(c: BlockCanvas):
    """athletic 体格＋軽銀胸当て＋斜め革帯＋深青マフラー＆金ブローチ＋左肩のみ銀肩当て！"""
    # 胴体ベース（athletic 直線的シルエット）
    c.fine_box(39, 43, 46, 57, 53, 52, "Spine", M_CREAM)
    c.fine_box(38, 41, 52, 58, 54, 63, "Spine", M_STEEL)
    for ex0, ex1 in ((38, 39), (57, 58)):
        c.carve_fine(ex0, 41, 52, ex1, 42, 63, "Spine")
        c.carve_fine(ex0, 53, 52, ex1, 54, 63, "Spine")
    c.paint_fine(38, 41, 52, 58, 54, 53, "Spine", M_GOLD, bias=0.14)
    # 胸の斜め革ストラップ（右腰 -> 左肩）
    for iz in range(46, 61):
        t = (iz - 46) / 14.0
        sx = int(round(42 + 12.0 * t))
        c.fine_box(sx, 40, iz, sx + 3, 42, iz + 1, "Spine", M_BROWN)

    # 深青マフラー（首元を厚めに巻き、正面左寄りに金菱形ブローチ！）
    c.fine_box(38, 40, 59, 58, 56, 65, "Spine", M_BLUE)
    c.fine_box(40, 53, 55, 56, 58, 61, "Spine", M_BLUE, bias=-0.06)
    c.fine_box(49, 38, 58, 54, 41, 63, "Spine", M_GOLD, bias=0.20)
    c.fine_box(51, 38, 60, 52, 40, 61, "Spine", M_BLUE)
    # 首
    c.fine_box(45, 45, 63, 51, 51, 69, "Spine", M_SKIN)

    # 20° A-pose 両腕（左肩のみ銀2段軽肩当て、右肩は青マフラー裾＋軽快なクリーム袖！）
    for side, sign in (("R", -1), ("L", 1)):
        up, fore, hand = f"UpperArm_{side}", f"Forearm_{side}", f"Hand_{side}"
        if sign < 0:
            c.fine_box(35, 44, 56, 41, 52, 63, "Spine", M_BLUE, overwrite=False)
            # 右肩：軽快な青マフラー端＋クリーム袖
            c.fine_box(32, 43, 58, 38, 53, 63, up, M_BLUE)
            c.fine_box(29, 43, 55, 36, 53, 59, up, M_CREAM)
        else:
            c.fine_box(55, 44, 56, 61, 52, 63, "Spine", M_STEEL, overwrite=False)
            # 左肩：参考画像の象徴である非対称の銀2段肩当て（Shoulder Armor Light！）
            for step, (z0, z1) in enumerate(((59, 65), (56, 61))):
                sx = 57 + step * 3
                c.fine_box(sx, 42, z0, sx + 5, 54, z1, up, M_STEEL, bias=0.12 - 0.05 * step)
                c.paint_fine(sx, 42, z0, sx + 5, 54, z0 + 1, up, M_GOLD, bias=0.14)

        for iz in range(48, 56):
            t = (56 - iz) / 8.0
            cx = (31.5 - 3.5 * t) if sign < 0 else (64.5 + 3.5 * t)
            c.fine_box(cx - 3.3, 43, iz, cx + 3.3, 53, iz + 1, up, M_CREAM)
            if iz == 48:
                c.paint_fine(cx - 3.3, 43, iz, cx + 3.3, 53, iz + 1, up, FIXED_ID["cream_d"])

        # Forearm: 上素肌＋暗茶革籠手＋金縁
        for iz in range(40, 49):
            t = (49 - iz) / 9.0
            cx = (28.0 - 3.0 * t) if sign < 0 else (68.0 + 3.0 * t)
            mat = M_SKIN if iz >= 45 else M_BROWN
            c.fine_box(cx - 2.7, 44 if iz >= 45 else 43, iz, cx + 2.7, 51 if iz >= 45 else 52, iz + 1, fore, mat)
            if iz == 44:
                c.paint_fine(cx - 2.7, 43, iz, cx + 2.7, 52, iz + 1, fore, M_GOLD, bias=0.14)

        # Hand: 暗革指抜きグローブ＋素肌指先
        for iz in range(36, 40):
            t = (40 - iz) / 4.0
            cx = (25.0 - 1.2 * t) if sign < 0 else (71.0 + 1.2 * t)
            c.fine_box(cx - 2.7, 44, iz, cx + 2.7, 50, iz + 1, hand, M_DARK)
        hx = 23.5 if sign < 0 else 72.5
        c.fine_box(hx - 2.2, 44, 34, hx + 2.2, 49, 37, hand, M_SKIN)
        tx0 = hx + 1.5 if sign < 0 else hx - 3.2
        c.fine_box(tx0, 43, 35, tx0 + 2, 46, 38, hand, M_SKIN)


def _sculpt_spear(c: BlockCanvas):
    """右手の長槍（Weapon_R: 茶木柄＋金鍔カラー＆石突＋幅広銀菱形穂先！）。"""
    hx, hy, hz = 23.5, 42.5, 37.5
    axis = np.array([0.0, -0.22, 0.975], dtype=np.float32)
    axis /= np.linalg.norm(axis)
    p_bot = np.array([hx, hy, hz]) - axis * 28.0
    p_col = np.array([hx, hy, hz]) + axis * 42.0
    p_tip = p_col + axis * 20.0

    # 掌前縁の確実面接触コア
    c.fine_box(hx - 2, hy - 1, hz - 2, hx + 2, hy + 2, hz + 2, "Weapon_R", M_BROWN, overwrite=False)
    c.fine_segment(p_bot, p_col, 1.35, "Weapon_R", M_BROWN, overwrite=False)
    # 石突＆穂元金カラー
    c.fine_segment(p_bot - axis * 2.5, p_bot + axis * 2.0, 1.7, "Weapon_R", M_GOLD)
    c.fine_segment(p_col - axis * 3.0, p_col + axis * 1.5, 2.35, "Weapon_R", M_GOLD)
    c.fine_segment(p_col - np.array([3.2, 0, 0]), p_col + np.array([3.2, 0, 0]), 1.65, "Weapon_R", M_GOLD)
    # 菱形の鋭い銀槍穂先（根元が広く先端へ尖る！）
    c.fine_segment(p_col + axis * 1.5, p_tip, 1.45, "Weapon_R", M_STEEL)
    c.fine_segment(p_col + axis * 3.5 - np.array([1.7, 0, 0]), p_col + axis * 12.0 - np.array([0.7, 0, 0]), 1.15, "Weapon_R", M_STEEL)
    c.fine_segment(p_col + axis * 3.5 + np.array([1.7, 0, 0]), p_col + axis * 12.0 + np.array([0.7, 0, 0]), 1.15, "Weapon_R", M_STEEL)
    c.fine_segment(p_col + axis * 5.0, p_tip + axis * 1.0, 0.95, "Weapon_R", FIXED_ID["steel_l"])


def _sculpt_head_spiky_blue_hair_and_headband(c: BlockCanvas):
    """2-vox 面取り顔＋爽やかなツンツン青髪＋後ろ結びクリーム鉢巻き（Headband 独立ボーン）！"""
    sculpt_base_head(c, skin_mat=M_SKIN, skin_shadow_id=FIXED_ID["skin_d"])
    paint_chibi_eyes(c, dark_id=FIXED_ID["eye_dark"], iris_id=FIXED_ID["eye_iris"], white_id=FIXED_ID["eye_white"])

    # 頭殻ベース＋立体ツンツン青髪スパイク（参考画像 Front/Left/Back の立体ボリューム！）
    c.fine_box(30, 38, 80, 66, 62, 92, "Head", M_HAIR)
    for cx0, cx1 in ((30, 32), (64, 66)):
        c.carve_fine(cx0, 38, 80, cx1, 40, 92, "Head")
        c.carve_fine(cx0, 60, 80, cx1, 62, 92, "Head")
    c.chamfer_block(16, 19.5, 46, 32, 30.5, 47.5, "Head", M_HAIR, chamfer_xy=1, bias=0.10)
    c.chamfer_block(17.5, 20.5, 47.5, 30.5, 29.5, 49, "Head", M_HAIR, chamfer_xy=1, bias=0.18)
    # 頭頂＆側面の元気なツンツン毛束（2-vox 段差ブロック！）
    for bx0, by0, bz0, bx1, by1, bz1 in (
        (21, 22, 49, 27, 27, 51),    # 頭頂メイン跳ね
        (14, 21, 41, 16, 28, 46),    # 右横スパイク
        (32, 21, 41, 34, 28, 46),    # 左横スパイク
        (15, 20, 38, 17, 25, 42),    # 右下跳ね
        (31, 20, 38, 33, 25, 42),    # 左下跳ね
    ):
        c.block(bx0, by0, bz0, bx1, by1, bz1, "Head", M_HAIR, bias=0.06)
    c.fine_box(32, 51, 70, 64, 63, 82, "Head", M_HAIR)
    c.fine_box(35, 61, 73, 61, 65, 91, "Head", M_HAIR)

    # 立体ツンツン前髪
    c.fine_box(32, 36, 82, 64, 39, 91, "Head", M_HAIR)
    c.fine_box(44, 35, 81, 51, 37, 90, "Head", M_HAIR, bias=0.08)
    c.fine_box(35, 35, 82, 41, 37, 89, "Head", M_HAIR, bias=0.04)
    c.fine_box(55, 35, 82, 61, 37, 89, "Head", M_HAIR, bias=0.04)
    c.fine_box(46, 35, 75, 50, 39, 82, "Head", M_HAIR, bias=0.04)
    c.fine_box(37, 36, 79, 43, 39, 83, "Head", M_HAIR, bias=0.02)
    c.fine_box(53, 36, 79, 59, 39, 83, "Head", M_HAIR, bias=0.02)
    for sx0, sx1 in ((30, 35), (61, 66)):
        c.fine_box(sx0, 41, 71, sx1, 45, 82, "Head", M_HAIR)

    # 後頭部のクリーム色鉢巻きバンド＋なびく2本結び帯（Headband 独立ボーン！）
    c.fine_box(34, 62, 76, 62, 66, 80, "Headband", M_CREAM, bias=0.08, overwrite=False)
    c.fine_box(44, 64, 75, 52, 69, 81, "Headband", M_CREAM, bias=0.14)  # 結び目
    # 左右へ揺れる2本のクリーム帯テール（Left/Back/Right のアイコン！）
    c.fine_box(42, 66, 66, 46, 70, 76, "Headband", M_CREAM, bias=0.04)
    c.fine_box(41, 68, 61, 45, 72, 67, "Headband", M_CREAM, bias=-0.04)
    c.fine_box(50, 66, 65, 54, 70, 76, "Headband", M_CREAM, bias=0.04)
    c.fine_box(51, 68, 60, 55, 72, 66, "Headband", M_CREAM, bias=-0.04)


def build_spearman_parts(palette_index: dict = INDEX) -> dict[str, np.ndarray]:
    c = BlockCanvas(part_names=PART_NAMES)
    _sculpt_legs(c)
    _sculpt_pelvis_tabard_and_pouch(c)
    _sculpt_spine_scarf_pauldron_and_arms(c)
    _sculpt_spear(c)
    _sculpt_head_spiky_blue_hair_and_headband(c)
    c.enforce_clean_components()
    colors = paint_shaded_colors(c, palette_index, RAMPS, FIXED_ID)
    return {name: np.where(c.owner == c.part_id[name], colors, 0) for name in PART_NAMES}


def build_spearman(palette_index: dict = INDEX) -> np.ndarray:
    parts = build_spearman_parts(palette_index)
    merged = np.zeros(SHAPE, dtype=np.uint8)
    for g in parts.values():
        m = g > 0
        merged[m] = g[m]
    return merged
