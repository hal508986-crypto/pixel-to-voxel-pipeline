"""参考画像（Sister, 3 Heads）準拠の面取りブロック造形。

`humanoid_base3h`（feminine 体格）を土台に、
金十字入り紺バンド＆多段白ベール（Veil）・アッシュブラウン波打ち髪・
白襟＆紺金十字マント・2段フレア純白修道服＆紺金十字エプロン・
ロザリオ十字架・左腰革ポーチ・聖青宝玉の癒やしの杖（Weapon_R）・祈祷書（Offhand_L）を構築する。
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
    # Hair (Soft Ash Brown)
    "hair_s":    (74, 56, 48),
    "hair_d":    (106, 82, 70),
    "hair_m":    (140, 112, 96),
    "hair_l":    (174, 146, 128),
    # Skin
    "skin_d":    (220, 174, 146),
    "skin_m":    (248, 214, 186),
    "skin_l":    (255, 232, 210),
    # Cloth (Pure Holy White — Veil & Upper Habit)
    "white_d":   (210, 206, 202),
    "white_m":   (238, 235, 230),
    "white_l":   (254, 252, 248),
    # Cloth (Warm Cream — Inner Skirt Tier & Sleeves)
    "cream_d":   (202, 188, 168),
    "cream_m":   (236, 224, 202),
    "cream_l":   (250, 242, 226),
    # Cloth (Sacred Navy Blue — Mantle / Headband / Stole / Prayer Book)
    "blue_s":    (36, 46, 76),
    "blue_d":    (52, 66, 104),
    "blue_m":    (74, 92, 138),
    "blue_l":    (102, 124, 172),
    # Trim / Metal (Sacred Gold)
    "gold_d":    (170, 130, 62),
    "gold_m":    (222, 182, 96),
    "gold_l":    (248, 220, 142),
    # Leather / Belt / Pouch / Boots (Warm Brown)
    "brown_d":   (58, 40, 32),
    "brown_m":   (96, 66, 50),
    "brown_l":   (132, 94, 70),
    # Accent (Luminous Holy Sky Blue — Staff Crystal)
    "holy_d":    (104, 152, 204),
    "holy_m":    (156, 202, 244),
    "holy_l":    (220, 242, 255),
    # Eyes (Gentle Warm Brown)
    "eye_dark":  (46, 26, 26),
    "eye_iris":  (108, 54, 48),
    "eye_white": (250, 248, 246),
}
INDEX = {name: i for i, name in enumerate(PALETTE, 1)}

M_HAIR, M_SKIN, M_WHITE, M_CREAM, M_BLUE, M_GOLD, M_BROWN, M_HOLY = 1, 2, 3, 4, 5, 6, 7, 8

M_FIXED_BASE = 20
FIXED_NAMES = (
    "eye_dark", "eye_iris", "eye_white", "skin_d", "white_d", "cream_d",
    "gold_m", "gold_l", "holy_l", "white_l",
)
FIXED_ID = {name: M_FIXED_BASE + i for i, name in enumerate(FIXED_NAMES)}

RAMPS = {
    M_HAIR:  ((-0.34, -0.02, 0.42), ("hair_s", "hair_d", "hair_m", "hair_l")),
    M_SKIN:  ((-0.36, 0.42),        ("skin_d", "skin_m", "skin_l")),
    M_WHITE: ((-0.26, 0.30),        ("white_d", "white_m", "white_l")),
    M_CREAM: ((-0.24, 0.34),        ("cream_d", "cream_m", "cream_l")),
    M_BLUE:  ((-0.34, -0.04, 0.36), ("blue_s", "blue_d", "blue_m", "blue_l")),
    M_GOLD:  ((-0.20, 0.30),        ("gold_d", "gold_m", "gold_l")),
    M_BROWN: ((-0.24, 0.30),        ("brown_d", "brown_m", "brown_l")),
    M_HOLY:  ((-0.18, 0.24),        ("holy_d", "holy_m", "holy_l")),
}

PART_NAMES = BASE_PART_NAMES + ("Veil", "Offhand_L", "Weapon_R")


def _sculpt_legs(c: BlockCanvas):
    """落ち着いた茶革ショートブーツ（金バンド付き）＋修道服内の脚。"""
    for side, cx in (("R", 20), ("L", 28)):
        foot, shin, thigh = f"Foot_{side}", f"Shin_{side}", f"Thigh_{side}"
        c.block(cx - 2.5, 19.5, 0, cx + 2.5, 27.5, 1.5, foot, M_BROWN, bias=-0.32)
        c.block(cx - 2.0, 20.5, 1.5, cx + 2.0, 27.0, 4.5, foot, M_BROWN)
        c.block(cx - 2.0, 19.5, 1.5, cx + 2.0, 21.5, 2.5, foot, M_BROWN, bias=0.06)
        c.paint_fine((cx - 2.0) * S, 20.5 * S, 6, (cx + 2.0) * S, 27.0 * S, 8, foot, M_GOLD, bias=0.14)

        c.fine_box((cx - 2.0) * S, 21 * S, 9, (cx + 2.0) * S, 27 * S, 14, shin, M_BROWN)
        c.fine_box((cx - 1.5) * S, 22 * S, 14, (cx + 1.5) * S, 26 * S, 23, shin, M_WHITE)

        c.fine_box((cx - 1.5) * S, 22 * S, 23, (cx + 1.5) * S, 26 * S, 38, thigh, M_WHITE)


def _sculpt_pelvis_habit_stole_rosary_and_pouch(c: BlockCanvas):
    """2段フレア純白＆クリーム修道服ロングスカート＋前後紺金十字ストール＋ロザリオ＋左腰ポーチ！"""
    c.block(18, 21, 18, 30, 27, 23, "Pelvis", M_WHITE)

    # 1) 下段フリルロングスカート（z=10..24: クリーム白の控えめなプリーツ裾、足首ブーツが可愛く覗く！）
    for iz in range(10, 24):
        t = (24 - iz) / 14.0
        hw = 13.0 + 4.8 * t
        hd = 8.2 + 3.4 * t
        c.fine_box(48 - hw, 48 - hd, iz, 48 + hw, 48 + hd, iz + 1, "Pelvis", M_CREAM, overwrite=False)
    for px in (39, 44, 52, 57):
        c.paint_fine(px, 36, 10, px + 1, 42, 22, "Pelvis", FIXED_ID["cream_d"])

    # 2) 上段フレア純白オーバースカート（z=16..42: クリーム下段の上に重なる金縁ティア！）
    for iz in range(16, 42):
        t = (42 - iz) / 26.0
        hw = 10.0 + 8.0 * t
        hd = 5.8 + 5.6 * t
        x0, x1 = int(round(48 - hw)), int(round(48 + hw))
        y0, y1 = int(round(48 - hd)), int(round(48 + hd))
        c.fine_box(x0, y0, iz, x1, y1, iz + 1, "Pelvis", M_WHITE, overwrite=(iz >= 35))
        # 外周オーバーレイ壁（足に被りつつ綺麗に広がる）
        c.fine_box(x0, y0, iz, x1, y0 + 3, iz + 1, "Pelvis", M_WHITE)
        c.fine_box(x0, y1 - 3, iz, x1, y1, iz + 1, "Pelvis", M_WHITE)
        c.fine_box(x0, y0, iz, x0 + 3, y1, iz + 1, "Pelvis", M_WHITE)
        c.fine_box(x1 - 3, y0, iz, x1, y1, iz + 1, "Pelvis", M_WHITE)
        if iz in (16, 17):
            c.paint_fine(x0, y0, iz, x1, y1, iz + 1, "Pelvis", M_GOLD, bias=0.14)

    # 3) 左右サイド＆前後中央の聖紺＋金縁ストール（前面・背面ともに大きな金十字！）
    for iz in range(14, 42):
        t = (42 - iz) / 28.0
        y_front = int(round(42 - 5.8 * t))
        y_back = int(round(54 + 5.8 * t))
        # 前面中央の聖紺エプロン（幅 10..12 vox、裾が金縁！）
        hw = 5 if iz >= 24 else 6
        c.fine_box(48 - hw, y_front - 1, iz, 48 + hw, y_front + 2, iz + 1, "Pelvis", M_BLUE)
        c.paint_fine(48 - hw, y_front - 1, iz, 48 - hw + 1, y_front + 2, iz + 1, "Pelvis", M_GOLD, bias=0.14)
        c.paint_fine(48 + hw - 1, y_front - 1, iz, 48 + hw, y_front + 2, iz + 1, "Pelvis", M_GOLD, bias=0.14)
        if iz in (14, 15):
            c.paint_fine(48 - hw, y_front - 1, iz, 48 + hw, y_front + 2, iz + 1, "Pelvis", M_GOLD, bias=0.16)
        # 背面中央の聖紺パネル（参考画像 Back！）
        if iz >= 16:
            c.fine_box(48 - hw, y_back - 2, iz, 48 + hw, y_back + 1, iz + 1, "Pelvis", M_BLUE)
            c.paint_fine(48 - hw, y_back - 2, iz, 48 - hw + 1, y_back + 1, iz + 1, "Pelvis", M_GOLD, bias=0.14)
            c.paint_fine(48 + hw - 1, y_back - 2, iz, 48 + hw, y_back + 1, iz + 1, "Pelvis", M_GOLD, bias=0.14)
            if iz in (16, 17):
                c.paint_fine(48 - hw, y_back - 2, iz, 48 + hw, y_back + 1, iz + 1, "Pelvis", M_GOLD, bias=0.16)
        # 左右サイドの聖紺マント裾（z=22..40）
        if iz >= 22:
            sx_hw = int(round(10.5 + 7.5 * t))
            c.fine_box(48 - sx_hw, 45, iz, 48 - sx_hw + 3, 52, iz + 1, "Pelvis", M_BLUE)
            c.fine_box(48 + sx_hw - 3, 45, iz, 48 + sx_hw, 52, iz + 1, "Pelvis", M_BLUE)
            if iz in (22, 23):
                c.paint_fine(48 - sx_hw, 45, iz, 48 - sx_hw + 3, 52, iz + 1, "Pelvis", M_GOLD, bias=0.14)
                c.paint_fine(48 + sx_hw - 3, 45, iz, 48 + sx_hw, 52, iz + 1, "Pelvis", M_GOLD, bias=0.14)

    # 前面＆背面の大きな金十字（1 vox 精密刺繍！）
    for iz in range(18, 30):
        t = (42 - iz) / 28.0
        yf = int(round(42 - 5.8 * t))
        yb = int(round(54 + 5.8 * t))
        c.paint_fine(47, yf - 1, iz, 49, yf + 1, iz + 1, "Pelvis", FIXED_ID["gold_l"])
        c.paint_fine(47, yb - 1, iz, 49, yb + 1, iz + 1, "Pelvis", FIXED_ID["gold_l"])
        if 24 <= iz <= 25:
            c.paint_fine(44, yf - 1, iz, 52, yf + 1, iz + 1, "Pelvis", FIXED_ID["gold_l"])
            c.paint_fine(44, yb - 1, iz, 52, yb + 1, iz + 1, "Pelvis", FIXED_ID["gold_l"])

    # 4) 茶革ベルト＋金バックル＋白いロザリオ＆金十字架（Rosary Detail）＋左腰革ポーチ（Belt Pouch）
    c.fine_box(37, 40, 41, 59, 55, 46, "Pelvis", M_BROWN, bias=-0.08)
    c.fine_box(45, 38, 41, 51, 41, 46, "Pelvis", M_GOLD, bias=0.16)
    c.fine_box(47, 38, 42, 49, 40, 45, "Pelvis", M_BROWN)
    # 垂れるロザリオ（白玉数珠＋金十字架！）
    for dz in range(0, 7, 2):
        c.fine_box(50, 38, 39 - dz, 52, 40, 41 - dz, "Pelvis", FIXED_ID["white_l"])
    c.fine_box(50, 37, 30, 52, 39, 36, "Pelvis", M_GOLD, bias=0.20)
    c.fine_box(49, 37, 33, 53, 39, 35, "Pelvis", M_GOLD, bias=0.20)
    # 左腰革ポーチ（+X 側、x=53..61）
    c.fine_box(53, 37, 32, 61, 43, 41, "Pelvis", M_BROWN)
    c.paint_fine(53, 37, 38, 61, 43, 41, "Pelvis", M_BROWN, bias=0.12)
    c.fine_box(56, 36, 35, 58, 38, 38, "Pelvis", M_GOLD, bias=0.18)


def _sculpt_spine_mantle_and_habit_sleeves(c: BlockCanvas):
    """feminine 純白修道服胴体＋聖紺金十字肩マント＋胸金十字＋ワイドベル白袖！"""
    # スリムなウエスト＆優しい胸カーブ
    c.fine_box(40, 44, 46, 56, 52, 51, "Spine", M_WHITE)
    c.fine_box(39, 42, 51, 57, 53, 63, "Spine", M_WHITE)
    for ex0, ex1 in ((39, 40), (56, 57)):
        c.carve_fine(ex0, 42, 51, ex1, 43, 63, "Spine")
        c.carve_fine(ex0, 52, 51, ex1, 53, 63, "Spine")
    c.fine_box(41, 39, 52, 55, 43, 59, "Spine", M_WHITE, bias=0.06)
    c.carve_fine(41, 39, 52, 42, 40, 59, "Spine")
    c.carve_fine(54, 39, 52, 55, 40, 59, "Spine")
    c.fine_box(42, 38, 53, 54, 40, 57, "Spine", M_WHITE, bias=0.10)

    # 聖紺の肩マント（前面左右に金小十字、背面三角垂れに金十字！）＋首元白カラー＆胸金十字
    c.fine_box(37, 41, 56, 59, 56, 64, "Spine", M_BLUE)
    c.paint_fine(37, 41, 56, 59, 56, 57, "Spine", M_GOLD, bias=0.15)
    # 背面三角垂れマント（z=50..57）＋金十字（参考画像 Back！）
    for iz in range(50, 57):
        hw = 3 + int(round((iz - 50) * 1.1))
        c.fine_box(48 - hw, 54, iz, 48 + hw, 57, iz + 1, "Spine", M_BLUE)
        if iz in (50, 51):
            c.paint_fine(48 - hw, 54, iz, 48 + hw, 57, iz + 1, "Spine", M_GOLD, bias=0.15)
    c.paint_fine(47, 55, 52, 49, 58, 59, "Spine", FIXED_ID["gold_l"])
    c.paint_fine(45, 55, 55, 51, 58, 57, "Spine", FIXED_ID["gold_l"])
    # 前面中央の白カラー（胸のV開きを清純に覆う）＋立体金十字架！
    c.fine_box(43, 39, 55, 53, 42, 64, "Spine", M_WHITE, bias=0.06)
    c.fine_box(47, 37, 56, 49, 40, 63, "Spine", M_GOLD, bias=0.22)
    c.fine_box(45, 37, 59, 51, 40, 61, "Spine", M_GOLD, bias=0.22)
    # 前面左右マントの小さな金十字ワンポイント
    for cx in (40, 55):
        c.paint_fine(cx, 40, 57, cx + 1, 42, 60, "Spine", FIXED_ID["gold_l"])
        c.paint_fine(cx - 1, 40, 58, cx + 2, 42, 59, "Spine", FIXED_ID["gold_l"])
    # 首
    c.fine_box(45, 45, 62, 51, 51, 69, "Spine", M_SKIN)

    # 20° A-pose ふんわりベル袖（聖紺肩マント端＋クリーム＆白ワイド袖＋金縁袖口＋可愛い手）
    for side, sign in (("R", -1), ("L", 1)):
        up, fore, hand = f"UpperArm_{side}", f"Forearm_{side}", f"Hand_{side}"
        if sign < 0:
            c.fine_box(36, 44, 56, 41, 52, 63, "Spine", M_BLUE, overwrite=False)
        else:
            c.fine_box(55, 44, 56, 60, 52, 63, "Spine", M_BLUE, overwrite=False)
        for step, (z0, z1) in enumerate(((58, 63), (56, 61), (54, 59))):
            sx = (36 - step * 3) if sign < 0 else (57 + step * 3)
            c.fine_box(sx, 43, z0, sx + 3, 53, z1, up, M_BLUE)
            c.paint_fine(sx, 43, z0, sx + 3, 53, z0 + 1, up, M_GOLD, bias=0.15)
        for iz in range(48, 55):
            t = (55 - iz) / 7.0
            cx = (31.5 - 3.5 * t) if sign < 0 else (64.5 + 3.5 * t)
            c.fine_box(cx - 3.6, 43, iz, cx + 3.6, 53, iz + 1, up, M_CREAM)
        for iz in range(40, 49):
            t = (49 - iz) / 9.0
            cx = (28.0 - 3.0 * t) if sign < 0 else (68.0 + 3.0 * t)
            hw = 3.3 + 0.8 * t
            mat = M_WHITE if iz <= 42 else M_CREAM
            c.fine_box(cx - hw, 42, iz, cx + hw, 53, iz + 1, fore, mat)
            if iz == 42:
                c.paint_fine(cx - hw, 42, iz, cx + hw, 53, iz + 1, fore, M_GOLD, bias=0.14)
        hx = 23.5 if sign < 0 else 72.5
        c.fine_box(hx - 2.4, 44, 36, hx + 2.4, 50, 40, hand, M_SKIN)
        c.fine_box(hx - 2.0, 44, 34, hx + 2.0, 49, 37, hand, M_SKIN)
        tx0 = hx + 1.4 if sign < 0 else hx - 3.0
        c.fine_box(tx0, 43, 35, tx0 + 2, 46, 38, hand, M_SKIN)


def _sculpt_prayer_book_and_healing_staff(c: BlockCanvas):
    """左手の聖青祈祷書（Offhand_L: 金十字＋金金具）＋右手の癒やしの聖杖（Weapon_R: 金十字輪＋聖青宝玉）！"""
    # 1) Offhand_L: 聖青祈祷書（Prayer Book Detail！）
    bx, by, bz = 71.0, 43.0, 38.0
    c.fine_box(bx - 3, by - 4, bz - 6, bx + 4, by + 4, bz + 6, "Offhand_L", M_BLUE, overwrite=False)
    c.fine_box(bx - 2, by - 3, bz - 5, bx + 3, by + 3, bz + 5, "Offhand_L", M_CREAM, overwrite=False)
    c.paint_fine(bx + 3, by - 4, bz - 6, bx + 4, by + 4, bz + 6, "Offhand_L", M_BLUE)
    for dy in (-4, 2):
        for dz in (-6, 4):
            c.paint_fine(bx + 2, by + dy, bz + dz, bx + 4, by + dy + 2, bz + dz + 2, "Offhand_L", M_GOLD, bias=0.18)
    # 祈祷書表紙の立体金十字
    c.fine_box(bx + 3, by - 1, bz - 3, bx + 5, by + 1, bz + 4, "Offhand_L", M_GOLD, bias=0.22)
    c.fine_box(bx + 3, by - 3, bz, bx + 5, by + 3, bz + 2, "Offhand_L", M_GOLD, bias=0.22)

    # 2) Weapon_R: 癒やしの聖杖（Healing Staff Detail: 白銀柄＋紺グリップ＋金十字オーブ＋聖青宝玉！）
    hx, hy, hz = 23.5, 42.5, 37.5
    axis = np.array([0.0, -0.22, 0.975], dtype=np.float32)
    axis /= np.linalg.norm(axis)
    p0 = np.array([hx, hy, hz]) - axis * 24.0
    p1 = np.array([hx, hy, hz]) + axis * 32.0
    c.fine_box(hx - 2, hy - 1, hz - 2, hx + 2, hy + 2, hz + 2, "Weapon_R", M_BLUE, overwrite=False)
    c.fine_segment(p0, p1, 1.4, "Weapon_R", M_WHITE, overwrite=False)
    c.fine_segment(np.array([hx, hy, hz]) - axis * 5.0, np.array([hx, hy, hz]) + axis * 5.0, 1.55, "Weapon_R", M_BLUE, overwrite=False)
    c.fine_segment(p0 - axis * 2.0, p0 + axis * 2.0, 1.75, "Weapon_R", M_GOLD)
    c.fine_segment(p1 - axis * 3.0, p1 + axis * 1.5, 2.3, "Weapon_R", M_GOLD)

    # 杖頭：金十字オーブ枠＋中央に輝く聖青宝玉（Holy Blue Crystal！）
    center = p1 + axis * 7.5
    c.fine_segment(p1, center + axis * 7.2, 1.6, "Weapon_R", M_GOLD)                        # 縦金十字軸
    c.fine_segment(center - np.array([7.0, 0, 0]), center + np.array([7.0, 0, 0]), 1.6, "Weapon_R", M_GOLD)  # 横金十字翼
    for deg in range(0, 360, 45):
        rad = np.deg2rad(deg)
        pt = center + np.array([np.sin(rad) * 4.5, -0.22 * np.cos(rad) * 4.5, 0.975 * np.cos(rad) * 4.5], dtype=np.float32)
        c.fine_segment(pt - np.array([0, 0, 0.3]), pt + np.array([0, 0, 0.3]), 1.35, "Weapon_R", M_GOLD)
    c.fine_segment(center - axis * 2.5, center + axis * 2.5, 2.6, "Weapon_R", M_HOLY)
    c.fine_segment(center - axis * 1.2, center + axis * 1.2, 2.0, "Weapon_R", FIXED_ID["holy_l"])


def _sculpt_head_hair_and_nun_veil(c: BlockCanvas):
    """2-vox 面取り顔＋アッシュブラウン波打ち髪＋金十字紺バンド＆3段フレア白ベール（Veil 独立ボーン）！"""
    sculpt_base_head(c, skin_mat=M_SKIN, skin_shadow_id=FIXED_ID["skin_d"])
    paint_chibi_eyes(c, dark_id=FIXED_ID["eye_dark"], iris_id=FIXED_ID["eye_iris"], white_id=FIXED_ID["eye_white"])

    # 1) アッシュブラウンの柔らかな前髪＆肩下まで波打つサイドロング髪（Head）
    c.fine_box(31, 37, 80, 65, 58, 90, "Head", M_HAIR)
    c.fine_box(33, 36, 82, 63, 39, 90, "Head", M_HAIR)
    c.fine_box(44, 35, 81, 51, 37, 89, "Head", M_HAIR, bias=0.06)
    c.fine_box(46, 35, 75, 50, 39, 82, "Head", M_HAIR, bias=0.04)
    c.fine_box(37, 36, 79, 43, 39, 83, "Head", M_HAIR)
    c.fine_box(53, 36, 79, 59, 39, 83, "Head", M_HAIR)
    c.fine_box(31, 36, 79, 36, 40, 84, "Head", M_HAIR)
    c.fine_box(60, 36, 79, 65, 40, 84, "Head", M_HAIR)
    # 頬横〜肩へ柔らかく波打つアッシュブラウンサイド髪
    for sx0, sx1 in ((29, 35), (61, 67)):
        c.fine_box(sx0, 40, 68, sx1, 46, 83, "Head", M_HAIR)
        c.fine_box(sx0 - 1 if sx0 < 48 else sx0 + 1, 41, 60, sx1 - 1 if sx0 < 48 else sx1 + 1, 47, 70, "Head", M_HAIR, bias=-0.06)
        c.fine_box(sx0 + 1 if sx0 < 48 else sx0, 42, 55, sx1 if sx0 < 48 else sx1 - 1, 47, 62, "Head", M_HAIR, bias=-0.10)

    # 2) シスターの頭冠（紺アーチバンド＋金縁＋正面中央の金十字＋白頭頂カバー: Head ボーン）
    # 紺バンド＋金縁（額上 z=87..94）
    c.fine_box(31, 36, 88, 65, 46, 94, "Head", M_BLUE)
    c.fine_box(34, 36, 94, 62, 46, 97, "Head", M_BLUE, bias=0.10)
    c.paint_fine(31, 36, 88, 65, 46, 89, "Head", M_GOLD, bias=0.16)
    c.paint_fine(34, 36, 96, 62, 46, 97, "Head", M_GOLD, bias=0.16)
    # 額中央の立体金十字（Veil Headdress Detail！）
    c.fine_box(47, 34, 89, 49, 38, 97, "Head", M_GOLD, bias=0.22)
    c.fine_box(44, 34, 92, 52, 38, 94, "Head", M_GOLD, bias=0.22)
    # 頭頂の白ベールベース（z=90..101、Veil との確実面接触！）
    c.fine_box(30, 42, 90, 66, 64, 97, "Head", M_WHITE)
    c.chamfer_block(16, 20, 48.5, 32, 31.5, 50, "Head", M_WHITE, chamfer_xy=1, bias=0.12)
    c.chamfer_block(18, 21.5, 50, 30, 30.5, 51, "Head", M_WHITE, chamfer_xy=1, bias=0.20)

    # 3) 3段の優美な白＆クリーム修道ベール（Veil 独立ボーン: 頭頂から左右＆背面へ 3 層で広がる！）
    # 頭頂後部へ差し込むアンカー（Head と確実に面接触）
    c.fine_box(34, 58, 86, 62, 66, 97, "Veil", M_WHITE, overwrite=False)
    # 3 層の段差ベール（外層 z=70..96, 中層 z=62..88, 内層 z=55..80 — 参考画像 Left/Back/Right の象徴的シルエット！）
    tiers = (
        (55, 84, 18.5, 24.0, 61.0, 70.0, 52, M_CREAM),
        (64, 92, 16.0, 21.5, 62.5, 72.5, 49, M_WHITE),
        (74, 96, 12.5, 17.5, 64.5, 74.5, 56, M_WHITE),
    )
    for z0, z1, hw0, hw1, y0_top, y1_bot, side_y0, mat in tiers:
        for iz in range(z0, z1):
            t = (z1 - iz) / float(z1 - z0)
            hw = hw0 + (hw1 - hw0) * t
            yb = int(round(y0_top + (y1_bot - y0_top) * t))
            x0, x1 = int(round(48 - hw)), int(round(48 + hw))
            # 背面ベール
            c.fine_box(x0, yb - 3, iz, x1, yb, iz + 1, "Veil", mat)
            # 側面を包み込むベール（顔や耳を塞がずに横顔 Left/Right で美しく重なる！）
            if side_y0 < yb - 2:
                c.fine_box(x0, side_y0, iz, x0 + 3, yb, iz + 1, "Veil", mat)
                c.fine_box(x1 - 3, side_y0, iz, x1, yb, iz + 1, "Veil", mat)
            # 各層下端の繊細な金縁トリム！
            if iz in (z0, z0 + 1):
                c.paint_fine(x0, min(side_y0, yb - 3), iz, x1, yb, iz + 1, "Veil", M_GOLD, bias=0.16)


def build_sister_parts(palette_index: dict = INDEX) -> dict[str, np.ndarray]:
    c = BlockCanvas(part_names=PART_NAMES)
    _sculpt_legs(c)
    _sculpt_pelvis_habit_stole_rosary_and_pouch(c)
    _sculpt_spine_mantle_and_habit_sleeves(c)
    _sculpt_prayer_book_and_healing_staff(c)
    _sculpt_head_hair_and_nun_veil(c)
    c.enforce_clean_components()
    colors = paint_shaded_colors(c, palette_index, RAMPS, FIXED_ID)
    return {name: np.where(c.owner == c.part_id[name], colors, 0) for name in PART_NAMES}


def build_sister(palette_index: dict = INDEX) -> np.ndarray:
    parts = build_sister_parts(palette_index)
    merged = np.zeros(SHAPE, dtype=np.uint8)
    for g in parts.values():
        m = g > 0
        merged[m] = g[m]
    return merged
