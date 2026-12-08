"""参考画像（Axe Warrior, 3 Heads）準拠の面取りブロック造形。

`humanoid_base3h`（athletic 体格）を土台に、
ツンツンワイルド茶髪＋深紅ハチマキ（Headband）・頬の傷・片肩出しクリームチュニック＆斜め革ハーネス・
雲紋様入りギザギザ深紅腰布・ロープ巻き茶ブーツ・背負い戦斧（Axe_Back）⇄右手戦斧（Weapon_R）切替を構築する。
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
    # Hair (Warm Wild Chestnut Brown)
    "hair_s":    (58, 34, 26),
    "hair_d":    (86, 52, 38),
    "hair_m":    (118, 72, 52),
    "hair_l":    (150, 98, 72),
    # Skin (Healthy Warm Tan-Peach)
    "skin_d":    (216, 166, 136),
    "skin_m":    (246, 208, 178),
    "skin_l":    (255, 228, 204),
    # Cloth (Tattered Warm Cream)
    "cream_d":   (198, 182, 160),
    "cream_m":   (236, 222, 200),
    "cream_l":   (250, 242, 226),
    # Cloth (Crimson Red — Headband / Sash / Axe Wrap)
    "red_d":     (116, 28, 30),
    "red_m":     (160, 44, 46),
    "red_l":     (196, 66, 66),
    # Leather / Boots / Harness (Dark Warm Brown)
    "brown_d":   (52, 34, 28),
    "brown_m":   (86, 56, 44),
    "brown_l":   (122, 82, 62),
    # Rope / Tan Trim / Buckle
    "tan_d":     (154, 114, 68),
    "tan_m":     (198, 152, 96),
    "tan_l":     (228, 186, 126),
    # Axe Metal (Steel Gray)
    "steel_d":   (112, 114, 124),
    "steel_m":   (162, 164, 176),
    "steel_l":   (214, 218, 228),
    # Eyes (Fierce Crimson-Brown)
    "eye_dark":  (46, 20, 20),
    "eye_red":   (120, 36, 36),
    "eye_white": (250, 248, 246),
}
INDEX = {name: i for i, name in enumerate(PALETTE, 1)}

M_HAIR, M_SKIN, M_CREAM, M_RED, M_BROWN, M_TAN, M_STEEL = 1, 2, 3, 4, 5, 6, 7

M_FIXED_BASE = 20
FIXED_NAMES = (
    "eye_dark", "eye_red", "eye_white", "skin_d", "red_d",
    "cream_l", "tan_l", "steel_l", "brown_d",
)
FIXED_ID = {name: M_FIXED_BASE + i for i, name in enumerate(FIXED_NAMES)}

RAMPS = {
    M_HAIR:  ((-0.34, -0.02, 0.42), ("hair_s", "hair_d", "hair_m", "hair_l")),
    M_SKIN:  ((-0.36, 0.42),        ("skin_d", "skin_m", "skin_l")),
    M_CREAM: ((-0.24, 0.34),        ("cream_d", "cream_m", "cream_l")),
    M_RED:   ((-0.24, 0.32),        ("red_d", "red_m", "red_l")),
    M_BROWN: ((-0.24, 0.30),        ("brown_d", "brown_m", "brown_l")),
    M_TAN:   ((-0.20, 0.30),        ("tan_d", "tan_m", "tan_l")),
    M_STEEL: ((-0.22, 0.30),        ("steel_d", "steel_m", "steel_l")),
}

PART_NAMES = BASE_PART_NAMES + ("Headband", "Axe_Back", "Weapon_R")


def _sculpt_legs(c: BlockCanvas):
    """ロープ X 編み上げ茶ブーツ＋素足＋暗茶ショートパンツ。"""
    for side, cx in (("R", 20), ("L", 28)):
        foot, shin, thigh = f"Foot_{side}", f"Shin_{side}", f"Thigh_{side}"
        c.block(cx - 2.5, 19.5, 0, cx + 2.5, 27.5, 1.5, foot, M_BROWN, bias=-0.32)
        c.block(cx - 2.0, 20.5, 1.5, cx + 2.0, 27.0, 4.5, foot, M_BROWN)
        c.block(cx - 2.0, 19.5, 1.5, cx + 2.0, 21.5, 2.5, foot, M_BROWN, bias=0.06)

        c.fine_box((cx - 2.0) * S, 21 * S, 9, (cx + 2.0) * S, 27 * S, 16, shin, M_BROWN)
        c.fine_box((cx - 2.5) * S, 20.5 * S, 13, (cx + 2.5) * S, 27 * S, 16, shin, M_BROWN, bias=-0.06, overwrite=False)
        # ブーツ前面のロープ X 結び（Rope Detail！）
        mx = cx * S
        for dx, dz in ((-2, 10), (2, 10), (-1, 11), (1, 11), (0, 12), (-1, 13), (1, 13)):
            c.paint_fine(mx + dx, 41, dz, mx + dx + 1, 43, dz + 1, shin, FIXED_ID["tan_l"])
        # たくましい素足
        c.fine_box((cx - 1.6) * S, 22 * S, 16, (cx + 1.6) * S, 26 * S, 23, shin, M_SKIN)

        c.fine_box((cx - 1.6) * S, 22 * S, 23, (cx + 1.6) * S, 26 * S, 28, thigh, M_SKIN)
        c.fine_box((cx - 2.0) * S, 21.5 * S, 27, (cx + 2.0) * S, 26.5 * S, 38, thigh, M_BROWN, bias=-0.10)


def _sculpt_pelvis_sash_and_pouch(c: BlockCanvas):
    """ギザギザ裾クリーム下布＋雲紋様深紅腰布（Sash Detail）＋革ベルト＆ポーチ。"""
    c.block(18, 21, 18, 30, 27, 23, "Pelvis", M_BROWN)

    # 1) ギザギザ裾のワイルドなクリーム下腰布 (z=24..42)
    for iz in range(24, 42):
        t = (42 - iz) / 18.0
        hw = 10.5 + 4.5 * t
        hd = 6.0 + 3.0 * t
        c.fine_box(48 - hw, 48 - hd, iz, 48 + hw, 48 + hd, iz + 1, "Pelvis", M_CREAM, overwrite=(iz >= 36))
    # 裾をギザギザに少し切り欠く
    for kx in (38, 44, 52, 57):
        c.carve_fine(kx, 37, 24, kx + 2, 59, 26, "Pelvis")

    # 2) 左前〜側面〜背面へ垂れる深紅の戦士腰布（裾がギザギザ＋クリーム雲紋様！）
    for iz in range(21, 42):
        t = (42 - iz) / 21.0
        hw = 11.2 + 5.5 * t
        hd = 6.4 + 3.8 * t
        x0, x1 = int(round(48 - hw)), int(round(48 + hw))
        y0, y1 = int(round(48 - hd)), int(round(48 + hd))
        # 前面左寄り (+X 側: x=48..x1)
        c.fine_box(48, y0, iz, x1, y0 + 3, iz + 1, "Pelvis", M_RED)
        # 左側面
        c.fine_box(x1 - 3, y0 + 2, iz, x1, y1, iz + 1, "Pelvis", M_RED)
        # 背面右寄りへ斜めに垂れる
        back_x0 = int(round(42 - 4.0 * t))
        c.fine_box(back_x0, y1 - 3, iz, x1, y1, iz + 1, "Pelvis", M_RED)
    # ギザギザ裾
    for kx in (50, 56, 61):
        c.carve_fine(kx, 36, 21, kx + 2, 60, 23, "Pelvis")
    # 雲紋様（Cloth Pattern Sash Detail: クリーム白の 1 vox 模様！）
    cloud = ["....XXX..", "...X...X.", ".XX..X.X.", "X..XX..XX"]
    for ri, row in enumerate(cloud):
        zz = 29 - ri
        for ci, ch in enumerate(row):
            if ch == "X":
                c.paint_fine(50 + ci, 36, zz, 51 + ci, 42, zz + 1, "Pelvis", FIXED_ID["cream_l"])
                c.paint_fine(50 + ci, 54, zz, 51 + ci, 61, zz + 1, "Pelvis", FIXED_ID["cream_l"])

    # 3) 太革ベルト＋赤巻き紐＋右腰（-X）の革ポーチ（Belt Pouch Detail）
    c.fine_box(37, 40, 41, 59, 55, 46, "Pelvis", M_BROWN, bias=-0.08)
    c.paint_fine(37, 40, 42, 59, 55, 44, "Pelvis", M_RED)
    c.fine_box(45, 38, 41, 50, 41, 46, "Pelvis", M_TAN, bias=0.16)
    c.fine_box(36, 37, 33, 44, 44, 41, "Pelvis", M_BROWN)
    c.fine_box(39, 36, 36, 41, 38, 38, "Pelvis", M_TAN, bias=0.18)


def _sculpt_spine_harness_arms_and_axes(c: BlockCanvas):
    """片肩出しクリームチュニック＋斜め革ハーネス＋腕輪＆リストラップ素肌腕＋背負い＆右手戦斧！"""
    # 1) athletic 胴体（右肩側をワイルドに肌見せする片肩出しチュニック！）
    c.fine_box(39, 43, 46, 57, 53, 52, "Spine", M_CREAM)
    c.fine_box(38, 41, 52, 58, 54, 63, "Spine", M_CREAM)
    for ex0, ex1 in ((38, 39), (57, 58)):
        c.carve_fine(ex0, 41, 52, ex1, 42, 63, "Spine")
        c.carve_fine(ex0, 53, 52, ex1, 54, 63, "Spine")
    # 右肩〜右胸（-X 側）を素肌にしてワイルドな片肩出し（参考画像 Front！）
    for iz in range(52, 63):
        t = (iz - 52) / 11.0
        cut_x = int(round(41 + 8.0 * t))
        c.paint_fine(38, 41, iz, cut_x, 54, iz + 1, "Spine", M_SKIN)
    # 胸＆背中を斜めに走る太革ハーネスストラップ＋金バックル（Harness Detail！）
    for iz in range(46, 62):
        t = (iz - 46) / 15.0
        sx = int(round(54 - 14.0 * t))
        c.fine_box(sx, 40, iz, sx + 4, 42, iz + 1, "Spine", M_BROWN)
        c.fine_box(sx, 53, iz, sx + 4, 55, iz + 1, "Spine", M_BROWN)
    c.fine_box(43, 39, 55, 48, 42, 60, "Spine", M_TAN, bias=0.18)  # 胸ハーネス金バックル
    c.fine_box(45, 39, 57, 46, 41, 58, "Spine", M_BROWN)
    # 首
    c.fine_box(45, 45, 62, 51, 51, 69, "Spine", M_SKIN)

    # 2) 20° A-pose 素肌腕＋上腕革ベルト＋リストラップ（Wrist Wrap Detail！）
    for side, sign in (("R", -1), ("L", 1)):
        up, fore, hand = f"UpperArm_{side}", f"Forearm_{side}", f"Hand_{side}"
        if sign < 0:
            c.fine_box(35, 44, 56, 41, 52, 63, "Spine", M_SKIN, overwrite=False)
        else:
            c.fine_box(55, 44, 56, 61, 52, 63, "Spine", M_CREAM, overwrite=False)

        for iz in range(48, 63):
            t = max(0.0, (56 - iz) / 8.0)
            cx = (33.5 - 5.5 * t) if sign < 0 else (62.5 + 5.5 * t)
            if iz >= 57:
                cx = (36.5 - (63 - iz) * 0.6) if sign < 0 else (59.5 + (63 - iz) * 0.6)
            mat = M_BROWN if iz in (51, 52) else M_SKIN  # 上腕革ストラップ
            c.fine_box(cx - 3.0, 44, iz, cx + 3.0, 52, iz + 1, up, mat)

        # Forearm: 上素肌＋太い焦げ茶リストラップ（z=40..45）＋細革紐
        for iz in range(40, 49):
            t = (49 - iz) / 9.0
            cx = (28.0 - 3.0 * t) if sign < 0 else (68.0 + 3.0 * t)
            mat = M_SKIN if iz >= 45 else M_BROWN
            c.fine_box(cx - 2.8, 44 if iz >= 45 else 43, iz, cx + 2.8, 51 if iz >= 45 else 52, iz + 1, fore, mat)
            if iz == 43:
                c.paint_fine(cx - 2.8, 43, iz, cx + 2.8, 52, iz + 1, fore, M_TAN, bias=0.10)

        # Hand: たくましい拳
        hx = 23.5 if sign < 0 else 72.5
        c.fine_box(hx - 2.4, 44, 34, hx + 2.4, 50, 40, hand, M_SKIN)
        tx0 = hx + 1.5 if sign < 0 else hx - 3.2
        c.fine_box(tx0, 43, 35, tx0 + 2, 46, 38, hand, M_SKIN)

    # 3) 背負い戦斧（Axe_Back: Spine の子、Idle/Walk で右肩後ろ -X へ銀刃が覗く！）
    c.fine_box(43, 53, 50, 51, 58, 56, "Axe_Back", M_BROWN, overwrite=False)
    c.fine_segment((53.0, 58.0, 44.0), (26.0, 58.0, 68.0), 1.85, "Axe_Back", M_BROWN, overwrite=False)
    c.fine_segment((34.0, 58.0, 60.8), (29.0, 58.0, 65.2), 2.15, "Axe_Back", M_RED, overwrite=False)
    # 背負い斧の大きな湾曲銀刃（右肩の後ろ x=18..31, z=56..70 へ大胆に覗く！）
    c.fine_box(24, 56, 62, 30, 60, 70, "Axe_Back", M_STEEL)
    c.fine_box(19, 57, 58, 25, 59, 68, "Axe_Back", M_STEEL, bias=0.12)
    c.paint_fine(19, 57, 58, 21, 59, 68, "Axe_Back", FIXED_ID["steel_l"])

    # 4) 右手戦斧（Weapon_R: Hand_R の子、AxeCleave/Whirlwind で瞬間抜斧！）
    hx, hy, hz = 23.5, 42.5, 37.5
    axis = np.array([0.0, -0.26, 0.966], dtype=np.float32)
    axis /= np.linalg.norm(axis)
    p_bot = np.array([hx, hy, hz]) - axis * 12.0
    p_top = np.array([hx, hy, hz]) + axis * 34.0
    c.fine_box(hx - 2, hy - 1, hz - 2, hx + 2, hy + 2, hz + 2, "Weapon_R", M_BROWN, overwrite=False)
    c.fine_segment(p_bot, p_top, 1.75, "Weapon_R", M_BROWN, overwrite=False)
    c.fine_segment(p_bot - axis * 1.5, p_bot + axis * 1.5, 2.2, "Weapon_R", M_TAN)
    # 斧頭の赤いグリップ巻き
    c.fine_segment(p_top - axis * 12.0, p_top - axis * 5.0, 2.1, "Weapon_R", M_RED)
    # 迫力の片刃バトルアックス銀刃（前方 -Y 側へ扇状に広がる！）
    blade_fwd = np.array([0.0, -0.966, -0.26], dtype=np.float32)
    head_c = p_top - axis * 4.0
    c.fine_segment(head_c - axis * 3.5, head_c + axis * 3.5, 2.8, "Weapon_R", M_STEEL)
    for k in range(1, 5):
        span = 3.5 + k * 1.8
        pt = head_c + blade_fwd * (k * 2.6)
        c.fine_segment(pt - axis * span, pt + axis * span, 1.7 if k < 4 else 1.25, "Weapon_R", FIXED_ID["steel_l"] if k == 4 else M_STEEL)


def _sculpt_head_wild_hair_scar_and_red_headband(c: BlockCanvas):
    """2-vox 面取り顔＋頬傷＋ツンツンワイルド茶髪＋深紅ハチマキ（Headband 独立ボーン）！"""
    sculpt_base_head(c, skin_mat=M_SKIN, skin_shadow_id=FIXED_ID["skin_d"])
    paint_chibi_eyes(c, dark_id=FIXED_ID["eye_dark"], iris_id=FIXED_ID["eye_red"], white_id=FIXED_ID["eye_white"])
    # 左頬（+X側）のワイルドな小さな傷マーク（参考画像 Front/Left！）
    c.paint_fine(55, 39, 69, 57, 40, 71, "Head", FIXED_ID["red_d"])
    c.paint_fine(57, 39, 70, 58, 40, 71, "Head", FIXED_ID["red_d"])

    # 額を巻く深紅ハチマキ（z=81..86、ツンツン茶髪の下からキリッと覗く！）
    c.fine_box(31, 36, 81, 65, 62, 86, "Head", M_RED)

    # ワイルドな大ツンツン茶髪（頭頂〜左右へ大きく放射状に跳ねる！）
    c.fine_box(29, 38, 85, 67, 63, 94, "Head", M_HAIR)
    c.chamfer_block(15.5, 19.5, 47, 32.5, 31, 49, "Head", M_HAIR, chamfer_xy=1, bias=0.10)
    # 放射状ワイルドスパイク房（参考画像 Front/Left/Back のダイナミックな髪型！）
    for x0, y0, z0, x1, y1, z1 in (
        (42, 41, 97, 54, 57, 105),  # 頭頂大スパイク
        (32, 42, 95, 42, 58, 103),  # 右上スパイク
        (54, 42, 95, 64, 58, 102),  # 左上スパイク
        (25, 42, 84, 31, 56, 94),   # 右横大跳ね
        (65, 42, 84, 71, 56, 94),   # 左横大跳ね
        (27, 45, 78, 32, 58, 86),   # 右下跳ね
        (64, 45, 78, 69, 58, 86),   # 左下跳ね
        (36, 62, 74, 60, 67, 94),   # 後頭部ボリューム
    ):
        c.fine_box(x0, y0, z0, x1, y1, z1, "Head", M_HAIR, bias=0.06)
    # 前髪房（ハチマキの上下からツンツン垂れる！）
    c.fine_box(45, 35, 75, 50, 39, 83, "Head", M_HAIR, bias=0.04)
    c.fine_box(36, 35, 78, 43, 39, 83, "Head", M_HAIR)
    c.fine_box(53, 35, 78, 60, 39, 83, "Head", M_HAIR)
    c.fine_box(32, 51, 70, 64, 63, 82, "Head", M_HAIR)
    for sx0, sx1 in ((30, 35), (61, 66)):
        c.fine_box(sx0, 41, 71, sx1, 45, 81, "Head", M_HAIR)

    # 後ろ結びの深紅ハチマキ帯（Headband 独立ボーン: 大きく2本なびく！）
    c.fine_box(36, 62, 79, 60, 67, 84, "Headband", M_RED, bias=0.08, overwrite=False)
    c.fine_box(44, 65, 78, 52, 70, 85, "Headband", M_RED, bias=0.14)
    c.fine_box(41, 67, 68, 46, 72, 79, "Headband", M_RED)
    c.fine_box(40, 70, 60, 45, 75, 69, "Headband", M_RED, bias=-0.08)
    c.fine_box(50, 67, 67, 55, 72, 79, "Headband", M_RED)
    c.fine_box(51, 70, 59, 56, 75, 68, "Headband", M_RED, bias=-0.08)


def build_axe_warrior_parts(palette_index: dict = INDEX) -> dict[str, np.ndarray]:
    c = BlockCanvas(part_names=PART_NAMES)
    _sculpt_legs(c)
    _sculpt_pelvis_sash_and_pouch(c)
    _sculpt_spine_harness_arms_and_axes(c)
    _sculpt_head_wild_hair_scar_and_red_headband(c)
    c.enforce_clean_components()
    colors = paint_shaded_colors(c, palette_index, RAMPS, FIXED_ID)
    return {name: np.where(c.owner == c.part_id[name], colors, 0) for name in PART_NAMES}


def build_axe_warrior(palette_index: dict = INDEX) -> np.ndarray:
    parts = build_axe_warrior_parts(palette_index)
    merged = np.zeros(SHAPE, dtype=np.uint8)
    for g in parts.values():
        m = g > 0
        merged[m] = g[m]
    return merged
