"""参考画像（Thief, 3 Heads）準拠の面取りブロック造形。

`humanoid_base3h`（athletic 体格）を土台に、
アホ毛付き無造作ダークチャコール髪・下げフード付き深紅ワインマント＆金ユリ刺繍（Cape）・
X字革ストラップ付き暗灰ローグ服・大小2種の腰ポーチ・金バックル茶ブーツ・
左腰ダガー鞘＆柄（Scabbard/Hilt_Sheathed）⇄双短剣（Weapon_R/Offhand_L）切替を構築する。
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
    # Hair (Dark Charcoal Black — 黒縁 #120A16 と分離する温かみのある墨黒 4階調)
    "hair_s":    (36, 28, 30),
    "hair_d":    (54, 42, 44),
    "hair_m":    (76, 60, 62),
    "hair_l":    (104, 84, 86),
    # Skin
    "skin_d":    (220, 174, 146),
    "skin_m":    (248, 214, 186),
    "skin_l":    (255, 232, 210),
    # Cloth (Burgundy Hooded Cloak)
    "wine_s":    (74, 22, 30),
    "wine_d":    (102, 32, 42),
    "wine_m":    (138, 44, 54),
    "wine_l":    (172, 64, 72),
    # Cloth (Dark Rogue Gray)
    "gray_d":    (46, 44, 50),
    "gray_m":    (74, 70, 78),
    "gray_l":    (106, 102, 112),
    # Cream Under Sash
    "cream_d":   (194, 182, 168),
    "cream_m":   (232, 220, 204),
    # Leather / Pouches / Boots (Warm Brown)
    "brown_d":   (56, 38, 30),
    "brown_m":   (94, 64, 48),
    "brown_l":   (132, 92, 68),
    # Trim / Buckles / Clasp (Gold)
    "gold_d":    (168, 126, 58),
    "gold_m":    (220, 178, 92),
    "gold_l":    (246, 216, 136),
    # Dagger Silver Blade
    "blade_m":   (186, 194, 208),
    "blade_l":   (238, 242, 250),
    # Eyes (Sharp Crimson-Brown)
    "eye_dark":  (44, 18, 20),
    "eye_red":   (114, 34, 38),
    "eye_white": (250, 248, 246),
}
INDEX = {name: i for i, name in enumerate(PALETTE, 1)}

M_HAIR, M_SKIN, M_WINE, M_GRAY, M_CREAM, M_BROWN, M_GOLD, M_BLADE = 1, 2, 3, 4, 5, 6, 7, 8

M_FIXED_BASE = 20
FIXED_NAMES = (
    "eye_dark", "eye_red", "eye_white", "skin_d",
    "gold_m", "gold_l", "blade_l", "gray_d",
)
FIXED_ID = {name: M_FIXED_BASE + i for i, name in enumerate(FIXED_NAMES)}

RAMPS = {
    M_HAIR:  ((-0.34, -0.02, 0.42), ("hair_s", "hair_d", "hair_m", "hair_l")),
    M_SKIN:  ((-0.36, 0.42),        ("skin_d", "skin_m", "skin_l")),
    M_WINE:  ((-0.34, -0.04, 0.36), ("wine_s", "wine_d", "wine_m", "wine_l")),
    M_GRAY:  ((-0.24, 0.32),        ("gray_d", "gray_m", "gray_l")),
    M_CREAM: ((0.05,),              ("cream_d", "cream_m")),
    M_BROWN: ((-0.24, 0.30),        ("brown_d", "brown_m", "brown_l")),
    M_GOLD:  ((-0.20, 0.30),        ("gold_d", "gold_m", "gold_l")),
    M_BLADE: ((0.18,),              ("blade_m", "blade_l")),
}

PART_NAMES = BASE_PART_NAMES + ("Cape", "Scabbard", "Hilt_Sheathed", "Weapon_R", "Offhand_L")


def _sculpt_legs(c: BlockCanvas):
    """金バックルストラップ付きローグ茶ブーツ＋暗灰パンツ。"""
    for side, cx in (("R", 20), ("L", 28)):
        foot, shin, thigh = f"Foot_{side}", f"Shin_{side}", f"Thigh_{side}"
        c.block(cx - 2.5, 19.5, 0, cx + 2.5, 27.5, 1.5, foot, M_BROWN, bias=-0.32)
        c.block(cx - 2.0, 20.5, 1.5, cx + 2.0, 27.0, 4.5, foot, M_BROWN)
        c.block(cx - 2.0, 19.5, 1.5, cx + 2.0, 21.5, 2.5, foot, M_BROWN, bias=0.06)

        c.fine_box((cx - 2.0) * S, 21 * S, 9, (cx + 2.0) * S, 27 * S, 16, shin, M_BROWN)
        c.fine_box((cx - 2.5) * S, 20.5 * S, 13, (cx + 2.5) * S, 27 * S, 16, shin, M_BROWN, bias=-0.08, overwrite=False)
        # ブーツ前面の2段革ストラップ＆金バックル（参考画像 Front！）
        mx = cx * S
        c.fine_box(mx - 2, 40, 10, mx + 2, 42, 13, shin, M_GOLD, bias=0.16)
        c.fine_box(mx - 1, 40, 11, mx + 1, 41, 12, shin, M_BROWN)
        # 暗灰ローグパンツ
        c.fine_box((cx - 1.8) * S, 21.5 * S, 16, (cx + 1.8) * S, 26.5 * S, 23, shin, M_GRAY, bias=-0.10)
        c.fine_box((cx - 1.8) * S, 21.5 * S, 23, (cx + 1.8) * S, 26.5 * S, 38, thigh, M_GRAY, bias=-0.10)


def _sculpt_pelvis_coat_and_dual_pouches(c: BlockCanvas):
    """暗灰ローグ前開き裾＋クリーム下布＋大小2種の革腰ポーチ（Small/Large Pouch Detail）！"""
    c.block(18, 21, 18, 30, 27, 23, "Pelvis", M_GRAY)

    # クリーム下布（前面中央スリットからチラ見え）
    c.fine_box(43, 39, 25, 53, 55, 42, "Pelvis", M_CREAM)

    # 暗灰ローグコート裾（前中央が開き、左右と背面にシャープに広がる）
    for iz in range(24, 42):
        t = (42 - iz) / 18.0
        hw = 10.5 + 5.0 * t
        hd = 6.0 + 3.2 * t
        x0, x1 = int(round(48 - hw)), int(round(48 + hw))
        y0, y1 = int(round(48 - hd)), int(round(48 + hd))
        c.fine_box(x0, y1 - 3, iz, x1, y1, iz + 1, "Pelvis", M_GRAY)
        c.fine_box(x0, y0 + 2, iz, x0 + 3, y1, iz + 1, "Pelvis", M_GRAY)
        c.fine_box(x1 - 3, y0 + 2, iz, x1, y1, iz + 1, "Pelvis", M_GRAY)
        c.fine_box(x0, y0, iz, 45, y0 + 3, iz + 1, "Pelvis", M_GRAY)
        c.fine_box(51, y0, iz, x1, y0 + 3, iz + 1, "Pelvis", M_GRAY)

    # ダブル革ベルト＋金バックル
    c.fine_box(37, 40, 41, 59, 55, 46, "Pelvis", M_BROWN, bias=-0.08)
    c.fine_box(45, 38, 41, 51, 41, 46, "Pelvis", M_GOLD, bias=0.16)
    c.fine_box(47, 38, 42, 49, 40, 45, "Pelvis", M_BROWN)

    # 右腰小ポーチ（Small Pouch: -X 前面）＆左腰大ポーチ（Large Pouch: +X 前面、鞘と干渉しない x<=61！）
    c.fine_box(35, 37, 32, 42, 43, 40, "Pelvis", M_BROWN)
    c.fine_box(37, 36, 35, 40, 38, 38, "Pelvis", M_GOLD, bias=0.18)
    c.fine_box(53, 37, 33, 61, 43, 41, "Pelvis", M_BROWN, bias=0.06)
    c.fine_box(56, 36, 36, 58, 38, 39, "Pelvis", M_GOLD, bias=0.18)


def _sculpt_spine_hooded_cloak_and_arms(c: BlockCanvas):
    """X字革ストラップ付き暗灰ローグ服＋下げフード付き深紅ワインマント（Cape）＋軽快A-pose腕。"""
    # 暗灰ローグジャケット
    c.fine_box(39, 43, 46, 57, 53, 52, "Spine", M_GRAY)
    c.fine_box(38, 41, 52, 58, 54, 63, "Spine", M_GRAY)
    for ex0, ex1 in ((38, 39), (57, 58)):
        c.carve_fine(ex0, 41, 52, ex1, 42, 63, "Spine")
        c.carve_fine(ex0, 53, 52, ex1, 54, 63, "Spine")
    # 胸の X 字交差革ストラップ
    for iz in range(46, 61):
        t = (iz - 46) / 14.0
        rx = int(round(41 + 12.0 * t))
        lx = int(round(53 - 12.0 * t))
        c.fine_box(rx, 40, iz, rx + 2, 42, iz + 1, "Spine", M_BROWN)
        c.fine_box(lx, 40, iz, lx + 2, 42, iz + 1, "Spine", M_BROWN)

    # マントの首留めカラー＆金クラスプ（Cloak Clasp Detail！）
    c.fine_box(37, 40, 59, 59, 56, 65, "Spine", M_WINE)
    c.fine_box(44, 38, 60, 52, 41, 64, "Spine", M_BROWN)
    c.fine_box(46, 37, 60, 50, 40, 64, "Spine", M_GOLD, bias=0.18)
    c.fine_box(47, 37, 61, 49, 39, 63, "Spine", M_BROWN)
    # 首
    c.fine_box(45, 45, 63, 51, 51, 69, "Spine", M_SKIN)

    # 下げフード付き深紅ワインマント（Cape 独立ボーン: 背中にたわむフード＋金ユリ紋様裾！）
    c.fine_box(37, 54, 57, 59, 62, 66, "Cape", M_WINE, bias=0.06, overwrite=False)  # 下げフードの厚み！
    c.fine_box(39, 58, 55, 57, 65, 63, "Cape", M_WINE, bias=0.10)                   # フードの折り返し丸み
    for iz in range(18, 60):
        t = (60 - iz) / 42.0
        hw = 10.5 + 8.0 * t
        y0 = int(round(56.0 + 7.5 * t))
        # 裾が中央で尖るローグマントカット
        if iz >= 23:
            c.fine_box(48 - hw, y0, iz, 48 + hw, y0 + 3, iz + 1, "Cape", M_WINE)
            if iz in (23, 24):
                c.paint_fine(48 - hw, y0, iz, 48 + hw, y0 + 3, iz + 1, "Cape", M_GOLD, bias=0.14)
        else:
            tip_w = max(2, int(round(hw * (iz - 17) / 6.0)))
            c.fine_box(48 - tip_w, y0, iz, 48 + tip_w, y0 + 3, iz + 1, "Cape", M_WINE)
            c.paint_fine(48 - tip_w, y0, iz, 48 + tip_w, y0 + 3, iz + 1, "Cape", M_GOLD, bias=0.14)
    # マント背面中央下の金ユリ紋様（Mantle Detail！）
    fleur = ["..X..", ".XXX.", "X.X.X", "..X..", ".XXX."]
    for ri, row in enumerate(fleur):
        iz = 30 - ri
        t = (60 - iz) / 42.0
        y0 = int(round(56.0 + 7.5 * t))
        for ci, ch in enumerate(row):
            if ch == "X":
                c.paint_fine(46 + ci, y0, iz, 47 + ci, y0 + 3, iz + 1, "Cape", FIXED_ID["gold_l"])

    # 20° A-pose 軽快ローグ両腕（ワイン肩マント端＋暗灰半袖＋素肌肘＋茶革リストラップ＋暗手袋）
    for side, sign in (("R", -1), ("L", 1)):
        up, fore, hand = f"UpperArm_{side}", f"Forearm_{side}", f"Hand_{side}"
        if sign < 0:
            c.fine_box(35, 44, 56, 41, 52, 63, "Spine", M_WINE, overwrite=False)
        else:
            c.fine_box(55, 44, 56, 61, 52, 63, "Spine", M_WINE, overwrite=False)
        # 肩のワインマント覆い＋暗灰半袖（淡灰折り返し）
        for step, (z0, z1) in enumerate(((59, 64), (56, 61))):
            sx = (35 - step * 3) if sign < 0 else (58 + step * 3)
            c.fine_box(sx, 43, z0, sx + 4, 53, z1, up, M_WINE)
        for iz in range(48, 57):
            t = (57 - iz) / 9.0
            cx = (32.0 - 4.0 * t) if sign < 0 else (64.0 + 4.0 * t)
            mat = M_GRAY if iz >= 50 else M_GRAY
            bias = 0.22 if iz <= 50 else 0.0
            c.fine_box(cx - 3.2, 43, iz, cx + 3.2, 53, iz + 1, up, mat, bias=bias)
        # Forearm: 上素肌＋茶革籠手＋金留め
        for iz in range(40, 49):
            t = (49 - iz) / 9.0
            cx = (28.0 - 3.0 * t) if sign < 0 else (68.0 + 3.0 * t)
            mat = M_SKIN if iz >= 45 else M_BROWN
            c.fine_box(cx - 2.7, 44 if iz >= 45 else 43, iz, cx + 2.7, 51 if iz >= 45 else 52, iz + 1, fore, mat)
            if iz == 43:
                c.paint_fine(cx - 2.7, 43, iz, cx + 2.7, 52, iz + 1, fore, M_GOLD, bias=0.14)
        # Hand: 暗灰指抜きグローブ＋素肌指先
        for iz in range(36, 40):
            t = (40 - iz) / 4.0
            cx = (25.0 - 1.2 * t) if sign < 0 else (71.0 + 1.2 * t)
            c.fine_box(cx - 2.7, 44, iz, cx + 2.7, 50, iz + 1, hand, M_GRAY, bias=-0.12)
        hx = 23.5 if sign < 0 else 72.5
        c.fine_box(hx - 2.2, 44, 34, hx + 2.2, 49, 37, hand, M_SKIN)
        tx0 = hx + 1.5 if sign < 0 else hx - 3.2
        c.fine_box(tx0, 43, 35, tx0 + 2, 46, 38, hand, M_SKIN)


def _sculpt_sheathed_and_dual_daggers(c: BlockCanvas):
    """左腰ダガー鞘＆柄（Idle/Walk）＋瞬間抜刀する左右の双銀短剣（Weapon_R / Offhand_L）！"""
    # 1) 左腰ダガー鞘（Scabbard: x=62.5 ラインで左腕と完全分離！）
    c.fine_box(59, 44, 38, 64, 50, 43, "Scabbard", M_BROWN, overwrite=False)
    c.fine_segment((62.6, 41.5, 43.0), (63.4, 55.5, 29.0), 1.85, "Scabbard", M_BROWN, overwrite=False)
    c.fine_segment((63.3, 54.0, 30.5), (63.6, 56.2, 28.2), 2.0, "Scabbard", M_GOLD, overwrite=False)
    # 鞘から覗くダガー柄＆金鍔（Hilt_Sheathed）
    c.fine_segment((62.6, 41.4, 43.1), (62.5, 40.2, 44.3), 2.6, "Hilt_Sheathed", M_GOLD, overwrite=False)
    c.fine_segment((62.4, 39.8, 44.7), (62.0, 35.2, 49.5), 1.55, "Hilt_Sheathed", M_BROWN, overwrite=False)
    c.fine_segment((62.0, 34.8, 49.9), (61.8, 33.8, 51.0), 1.85, "Hilt_Sheathed", M_GOLD, overwrite=False)

    # 2) 右手銀短剣（Weapon_R: 順手・前方上向き）＆左手銀短剣（Offhand_L: 逆手風・鋭い短刃！）
    for part, hx, axis in (
        ("Weapon_R", 23.5, np.array([0.0, -0.34, 0.94], dtype=np.float32)),
        ("Offhand_L", 72.5, np.array([0.0, -0.45, 0.89], dtype=np.float32)),
    ):
        axis = axis / np.linalg.norm(axis)
        hy, hz = 42.5, 37.5
        pom = np.array([hx, hy, hz]) - axis * 5.5
        grd = np.array([hx, hy, hz]) + axis * 4.5
        tip = grd + axis * 20.0
        c.fine_box(hx - 2, hy - 1, hz - 2, hx + 2, hy + 2, hz + 2, part, M_BROWN, overwrite=False)
        c.fine_segment(pom, grd, 1.4, part, M_BROWN, overwrite=False)
        c.fine_segment(pom - axis * 1.2, pom + axis * 0.8, 1.75, part, M_GOLD)
        c.fine_segment(grd - np.array([3.6, 0, 0]), grd + np.array([3.6, 0, 0]), 1.65, part, M_GOLD)
        c.fine_segment(grd + axis * 1.0, tip, 1.45, part, M_BLADE)
        c.fine_segment(grd + axis * 8.0, tip + axis * 1.5, 1.0, part, FIXED_ID["blade_l"])


def _sculpt_head_tousled_black_hair_and_ahoge(c: BlockCanvas):
    """2-vox 面取り顔＋紅茶の鋭い瞳＋無造作くしゃくしゃ黒髪＆可愛いアホ毛！"""
    sculpt_base_head(c, skin_mat=M_SKIN, skin_shadow_id=FIXED_ID["skin_d"])
    paint_chibi_eyes(c, dark_id=FIXED_ID["eye_dark"], iris_id=FIXED_ID["eye_red"], white_id=FIXED_ID["eye_white"])

    # くしゃくしゃダークチャコール髪（参考画像 Front/Left/Back のふわふわボリューム！）
    c.fine_box(29, 38, 80, 67, 63, 93, "Head", M_HAIR)
    for cx0, cx1 in ((29, 31), (65, 67)):
        c.carve_fine(cx0, 38, 80, cx1, 40, 93, "Head")
        c.carve_fine(cx0, 61, 80, cx1, 63, 93, "Head")
    c.chamfer_block(15.5, 19.5, 46.5, 32.5, 31, 48.5, "Head", M_HAIR, chamfer_xy=1, bias=0.10)
    c.chamfer_block(17.5, 20.5, 48.5, 30.5, 30, 50, "Head", M_HAIR, chamfer_xy=1, bias=0.18)
    # 頭頂の可愛いカーブアホ毛（参考画像のチャームポイント！）
    c.fine_box(46, 46, 99, 50, 50, 103, "Head", M_HAIR, bias=0.18)
    c.fine_box(48, 46, 102, 55, 50, 105, "Head", M_HAIR, bias=0.24)
    # 左右の無造作跳ね毛束
    for x0, y0, z0, x1, y1, z1 in (
        (26, 42, 82, 30, 56, 91),
        (66, 42, 82, 70, 56, 91),
        (32, 51, 70, 64, 65, 83),
        (36, 62, 74, 60, 67, 92),
    ):
        c.fine_box(x0, y0, z0, x1, y1, z1, "Head", M_HAIR)
    # 立体無造作前髪（目元をクールに見せる！）
    c.fine_box(32, 36, 82, 64, 39, 91, "Head", M_HAIR)
    c.fine_box(44, 35, 81, 51, 37, 90, "Head", M_HAIR, bias=0.08)
    c.fine_box(34, 35, 82, 41, 37, 89, "Head", M_HAIR, bias=0.04)
    c.fine_box(55, 35, 82, 62, 37, 89, "Head", M_HAIR, bias=0.04)
    c.fine_box(46, 35, 74, 50, 39, 82, "Head", M_HAIR, bias=0.04)
    c.fine_box(37, 36, 79, 43, 39, 83, "Head", M_HAIR)
    c.fine_box(53, 36, 79, 59, 39, 83, "Head", M_HAIR)
    for sx0, sx1 in ((30, 35), (61, 66)):
        c.fine_box(sx0, 41, 70, sx1, 45, 82, "Head", M_HAIR)


def build_thief_parts(palette_index: dict = INDEX) -> dict[str, np.ndarray]:
    c = BlockCanvas(part_names=PART_NAMES)
    _sculpt_legs(c)
    _sculpt_pelvis_coat_and_dual_pouches(c)
    _sculpt_spine_hooded_cloak_and_arms(c)
    _sculpt_sheathed_and_dual_daggers(c)
    _sculpt_head_tousled_black_hair_and_ahoge(c)
    c.enforce_clean_components()
    colors = paint_shaded_colors(c, palette_index, RAMPS, FIXED_ID)
    return {name: np.where(c.owner == c.part_id[name], colors, 0) for name in PART_NAMES}


def build_thief(palette_index: dict = INDEX) -> np.ndarray:
    parts = build_thief_parts(palette_index)
    merged = np.zeros(SHAPE, dtype=np.uint8)
    for g in parts.values():
        m = g > 0
        merged[m] = g[m]
    return merged
