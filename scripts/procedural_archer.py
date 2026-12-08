"""参考画像（East Asian Elf Archer, 3 Heads）準拠の面取りブロック造形。

`humanoid_base3h` の3頭身共通骨格・20°A-pose・2-vox面取り顔・3D局所AOを土台に、
エルフ耳・ブロンド縦ロール風ハイポニテ＆花髪飾り・深緑肩マント・雲紋様ラップスカート・
背負い矢筒・リカーブボウ＆矢を構築する。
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
    # Hair (Warm Honey Blonde)
    "hair_s":    (152, 108, 54),
    "hair_d":    (192, 146, 78),
    "hair_m":    (230, 188, 110),
    "hair_l":    (248, 222, 154),
    # Skin
    "skin_d":    (220, 174, 146),
    "skin_m":    (248, 214, 186),
    "skin_l":    (255, 232, 210),
    # Cloth (Cream)
    "cream_d":   (202, 188, 170),
    "cream_m":   (238, 228, 210),
    "cream_l":   (252, 246, 234),
    # Cloth (Forest Green)
    "green_d":   (48, 64, 44),
    "green_m":   (72, 94, 62),
    "green_l":   (102, 126, 86),
    # Accent (Leaf Green)
    "leaf_d":    (94, 110, 56),
    "leaf_m":    (136, 156, 82),
    "leaf_l":    (176, 192, 112),
    # Armor / Glove (Dark Charcoal)
    "armor_d":   (52, 48, 52),
    "armor_m":   (82, 76, 82),
    "armor_l":   (114, 108, 114),
    # Trim / Metal (Gold)
    "gold_d":    (168, 126, 58),
    "gold_m":    (218, 176, 94),
    "gold_l":    (244, 214, 136),
    # Leather / Boot (Brown)
    "brown_d":   (58, 38, 30),
    "brown_m":   (94, 64, 48),
    "brown_l":   (132, 92, 68),
    # Bow Wood (Chestnut)
    "wood_d":    (96, 60, 36),
    "wood_m":    (140, 92, 54),
    "wood_l":    (178, 124, 78),
    # Ivory Flower / Arrow Fletching / Bowstring
    "ivory_m":   (222, 216, 206),
    "ivory_l":   (250, 246, 238),
    # Eyes (Forest Olive)
    "eye_dark":  (40, 44, 32),
    "eye_green": (78, 108, 64),
    "eye_white": (250, 248, 246),
}
INDEX = {name: i for i, name in enumerate(PALETTE, 1)}

M_HAIR, M_SKIN, M_CREAM, M_GREEN, M_LEAF = 1, 2, 3, 4, 5
M_ARMOR, M_GOLD, M_BROWN, M_WOOD, M_IVORY = 6, 7, 8, 9, 10

M_FIXED_BASE = 20
FIXED_NAMES = (
    "eye_dark", "eye_green", "eye_white", "skin_d", "cream_d",
    "gold_m", "gold_l", "ivory_l", "leaf_l", "brown_d",
)
FIXED_ID = {name: M_FIXED_BASE + i for i, name in enumerate(FIXED_NAMES)}

RAMPS = {
    M_HAIR:  ((-0.34, -0.02, 0.42), ("hair_s", "hair_d", "hair_m", "hair_l")),
    M_SKIN:  ((-0.36, 0.42),        ("skin_d", "skin_m", "skin_l")),
    M_CREAM: ((-0.24, 0.34),        ("cream_d", "cream_m", "cream_l")),
    M_GREEN: ((-0.24, 0.32),        ("green_d", "green_m", "green_l")),
    M_LEAF:  ((-0.24, 0.32),        ("leaf_d", "leaf_m", "leaf_l")),
    M_ARMOR: ((-0.22, 0.30),        ("armor_d", "armor_m", "armor_l")),
    M_GOLD:  ((-0.20, 0.30),        ("gold_d", "gold_m", "gold_l")),
    M_BROWN: ((-0.24, 0.30),        ("brown_d", "brown_m", "brown_l")),
    M_WOOD:  ((-0.24, 0.30),        ("wood_d", "wood_m", "wood_l")),
    M_IVORY: ((0.10,),              ("ivory_m", "ivory_l")),
}

PART_NAMES = BASE_PART_NAMES + ("Ponytail", "Quiver", "Offhand_L", "Weapon_R")


def _sculpt_legs(c: BlockCanvas):
    """参考画像の編み上げ茶ブーツ（前面の金 X 紐！）＋素足＋右太ももの革ガーターベルト。"""
    for side, cx in (("R", 20), ("L", 28)):
        foot, shin, thigh = f"Foot_{side}", f"Shin_{side}", f"Thigh_{side}"
        c.block(cx - 2.5, 19.5, 0, cx + 2.5, 27.5, 1.5, foot, M_BROWN, bias=-0.32)
        c.block(cx - 2.0, 20.5, 1.5, cx + 2.0, 27.0, 4.5, foot, M_BROWN)
        c.block(cx - 2.0, 19.5, 1.5, cx + 2.0, 21.5, 2.5, foot, M_BROWN, bias=0.06)

        # Shin: 編み上げブーツ (z=9..16) + 素足 (z=16..23)
        c.fine_box((cx - 2.0) * S, 21 * S, 9, (cx + 2.0) * S, 27 * S, 16, shin, M_BROWN)
        c.fine_box((cx - 2.5) * S, 20.5 * S, 13, (cx + 2.5) * S, 27 * S, 16, shin, M_BROWN, bias=-0.08, overwrite=False)
        # ブーツ前面の象徴的な金 X 編み上げ紐（1 vox 繊細ディテール！）
        mx = cx * S
        for dx, dz in ((-1, 10), (1, 10), (0, 11), (-1, 12), (1, 12)):
            c.paint_fine(mx + dx, 41, dz, mx + dx + 1, 43, dz + 1, shin, FIXED_ID["gold_l"])
        # 素足
        c.fine_box((cx - 1.5) * S, 22 * S, 16, (cx + 1.5) * S, 26 * S, 23, shin, M_SKIN)

        # Thigh: 素足＋右太もも（-X）の焦げ茶革ガーターストラップ
        c.fine_box((cx - 1.5) * S, 22 * S, 23, (cx + 1.5) * S, 26 * S, 36, thigh, M_SKIN)
        if side == "R":
            c.fine_box((cx - 2.0) * S, 21.5 * S, 24, (cx + 2.0) * S, 26.5 * S, 26, thigh, M_BROWN, bias=-0.12)
        c.fine_box((cx - 2.0) * S, 22 * S, 34, (cx + 2.0) * S, 26 * S, 38, thigh, M_CREAM)


def _sculpt_pelvis_skirt_and_pouch(c: BlockCanvas):
    """参考画像のクリーム下スカート＋深緑オーバースカート（背面長め＆金雲紋様）＋革ベルト＆ポーチ。"""
    c.block(18, 21, 18, 30, 27, 23, "Pelvis", M_CREAM)

    # 1) クリーム白のプリーツ下スカート (z=22..42)
    for iz in range(22, 42):
        t = (42 - iz) / 20.0
        hw = 9.5 + 5.5 * t
        hd = 5.5 + 3.5 * t
        c.fine_box(48 - hw, 48 - hd, iz, 48 + hw, 48 + hd, iz + 1, "Pelvis", M_CREAM, overwrite=(iz >= 36))
    for px in (44, 51):
        c.paint_fine(px, 38, 22, px + 1, 43, 40, "Pelvis", FIXED_ID["cream_d"])

    # 2) 深緑のアーチャーオーバースカート（左右〜背面は長く z=18..43、前面は斜めに開いて白スカート＋雲紋！）
    for iz in range(18, 43):
        t = (43 - iz) / 25.0
        hw = 10.5 + 7.2 * t
        hd = 6.2 + 5.4 * t
        x0, x1 = int(round(48 - hw)), int(round(48 + hw))
        y0, y1 = int(round(48 - hd)), int(round(48 + hd))

        # 背面（裾が中央で軽くアーチ状に上がる可愛いカット）
        if iz >= 21:
            c.fine_box(x0, y1 - 3, iz, x1, y1, iz + 1, "Pelvis", M_GREEN)
        else:
            # 背面両端のテール (z=18..21)
            c.fine_box(x0, y1 - 3, iz, x0 + 8, y1, iz + 1, "Pelvis", M_GREEN)
            c.fine_box(x1 - 8, y1 - 3, iz, x1, y1, iz + 1, "Pelvis", M_GREEN)

        # 左右側面 (z=18..43)
        c.fine_box(x0, y0 + 2, iz, x0 + 3, y1, iz + 1, "Pelvis", M_GREEN)
        c.fine_box(x1 - 3, y0 + 2, iz, x1, y1, iz + 1, "Pelvis", M_GREEN)

        # 前面（左右が斜め下に開く前開きコート裾、iz>=22）
        if iz >= 22:
            open_w = int(round(2.5 + 9.5 * ((43 - iz) / 21.0)))
            if 48 - open_w > x0:
                c.fine_box(x0, y0, iz, 48 - open_w, y0 + 3, iz + 1, "Pelvis", M_GREEN)
            if 48 + open_w < x1:
                c.fine_box(48 + open_w, y0, iz, x1, y0 + 3, iz + 1, "Pelvis", M_GREEN)

        # 裾の金縁トリム
        if iz in (18, 19) or (iz in (21, 22)):
            c.paint_fine(x0, y0, iz, x1, y1, iz + 1, "Pelvis", M_GOLD, bias=0.14)

    # 3) 裾の金雲紋様（背面左右＆前面クリーム裾上にもワンポイント！）
    cloud = [
        "....XXX...",
        "...X...X..",
        ".XX..X.X..",
        "X..XX..XX.",
        ".XX..XX..X",
    ]
    for ri, row in enumerate(cloud):
        zz = 28 - ri
        for ci, ch in enumerate(row):
            if ch != "X":
                continue
            # 背面左右の深緑スカート上
            c.paint_fine(35 + ci, 54, zz, 36 + ci, 62, zz + 1, "Pelvis", FIXED_ID["gold_m"])
            c.paint_fine(60 - ci, 54, zz, 61 - ci, 62, zz + 1, "Pelvis", FIXED_ID["gold_m"])
            # 前面クリーム裾右寄りにも金雲刺繍（参考画像 Front 準拠！）
            c.paint_fine(47 + ci, 36, zz - 1, 48 + ci, 42, zz, "Pelvis", FIXED_ID["gold_m"])

    # 4) 腰革ベルト＋四角金バックル＋左腰の革ポーチ（Pouch Detail）＋葉緑タッセル
    c.fine_box(37, 41, 41, 59, 55, 46, "Pelvis", M_BROWN, bias=-0.08)
    # 中央金バックル
    c.fine_box(45, 39, 41, 51, 42, 46, "Pelvis", M_GOLD, bias=0.16)
    c.fine_box(47, 39, 42, 49, 41, 45, "Pelvis", M_BROWN)
    # 左腰前面（+X 側）の立体革ポーチ（参考画像右下 Pouch Detail！）
    c.fine_box(53, 38, 33, 61, 44, 41, "Pelvis", M_BROWN)
    c.paint_fine(53, 38, 38, 61, 44, 41, "Pelvis", M_BROWN, bias=0.12)  # 蓋フラップ
    c.fine_box(56, 37, 36, 58, 39, 39, "Pelvis", M_GOLD, bias=0.20)      # 金留め具
    # 右腰から斜め下へ垂れる革ストラップ＋葉緑タッセル
    c.fine_box(39, 39, 33, 42, 41, 41, "Pelvis", M_BROWN)
    c.fine_box(57, 39, 25, 60, 42, 32, "Pelvis", M_LEAF, bias=0.10)
    c.paint_fine(57, 39, 25, 60, 42, 27, "Pelvis", M_GOLD, bias=0.18)


def _sculpt_spine_cloaklet_arms_and_quiver(c: BlockCanvas):
    """クリームチュニック＋女性胸カーブ＋斜め革ベルト＋深緑花留め肩マント＋A-pose腕＋背負い矢筒。"""
    # 1) スリムなウエスト＆胸カーブ（feminine 標準）
    c.fine_box(40, 44, 46, 56, 52, 51, "Spine", M_CREAM)
    c.fine_box(39, 42, 51, 57, 53, 63, "Spine", M_CREAM)
    for ex0, ex1 in ((39, 40), (56, 57)):
        c.carve_fine(ex0, 42, 51, ex1, 43, 63, "Spine")
        c.carve_fine(ex0, 52, 51, ex1, 53, 63, "Spine")
    # 胸カーブ
    c.fine_box(41, 39, 52, 55, 43, 59, "Spine", M_CREAM, bias=0.08)
    c.carve_fine(41, 39, 52, 42, 40, 59, "Spine")
    c.carve_fine(54, 39, 52, 55, 40, 59, "Spine")
    c.fine_box(42, 38, 53, 54, 40, 57, "Spine", M_CREAM, bias=0.14)
    c.carve_fine(42, 38, 53, 43, 39, 57, "Spine")
    c.carve_fine(53, 38, 53, 54, 39, 57, "Spine")
    c.fine_box(41, 41, 50, 55, 44, 52, "Spine", M_CREAM, bias=-0.26)
    c.paint_fine(41, 40, 51, 55, 44, 53, "Spine", FIXED_ID["cream_d"])

    # 胸を斜めに横切る矢筒用革ストラップ（右腰 -> 左肩）
    spine_mask = c.owner == c.part_id["Spine"]
    for iz in range(46, 61):
        t = (iz - 46) / 14.0
        sx = int(round(43 + 9.0 * t))
        for ix in range(sx, sx + 3):
            col = spine_mask[ix, 37:45, iz]
            if np.any(col):
                iy = 37 + int(np.argmax(col))
                c.fine_box(ix, iy - 1, iz, ix + 1, iy + 1, iz + 1, "Spine", M_BROWN)

    # 2) 深緑の肩ケープ（Cloaklet: 首元〜胸上〜背中を覆う＋金縁＋アイボリー花留め！）
    c.fine_box(37, 41, 58, 59, 55, 64, "Spine", M_GREEN)
    c.fine_box(38, 52, 51, 58, 56, 59, "Spine", M_GREEN)  # 背中側マント裾
    c.paint_fine(37, 41, 58, 59, 56, 59, "Spine", M_GOLD, bias=0.15)
    c.paint_fine(38, 52, 51, 58, 56, 52, "Spine", M_GOLD, bias=0.15)
    # 前面右寄りのアイボリー花ブローチ（Cloaklet Detail）
    c.fine_box(50, 39, 59, 55, 42, 64, "Spine", M_IVORY, bias=0.15)
    c.carve_fine(50, 39, 59, 51, 40, 60, "Spine")
    c.carve_fine(54, 39, 59, 55, 40, 60, "Spine")
    c.carve_fine(50, 39, 63, 51, 40, 64, "Spine")
    c.carve_fine(54, 39, 63, 55, 40, 64, "Spine")
    c.fine_box(52, 39, 61, 53, 41, 62, "Spine", M_GOLD, bias=0.20)
    # 首
    c.fine_box(45, 45, 62, 51, 51, 69, "Spine", M_SKIN)

    # 3) 20° A-pose 両腕（深緑肩マント袖口＋クリーム半袖＋暗革弓籠手＋指先）
    for side, sign in (("R", -1), ("L", 1)):
        up, fore, hand = f"UpperArm_{side}", f"Forearm_{side}", f"Hand_{side}"
        if sign < 0:
            c.fine_box(36, 44, 56, 41, 52, 63, "Spine", M_GREEN, overwrite=False)
        else:
            c.fine_box(55, 44, 56, 60, 52, 63, "Spine", M_GREEN, overwrite=False)
        # 肩を覆う深緑ケープ袖（傾斜ステップ＋金トリム）
        for step, (z0, z1) in enumerate(((58, 63), (56, 61), (54, 59))):
            sx = (36 - step * 3) if sign < 0 else (57 + step * 3)
            c.fine_box(sx, 43, z0, sx + 3, 53, z1, up, M_GREEN)
            c.paint_fine(sx, 43, z0, sx + 3, 53, z0 + 1, up, M_GOLD, bias=0.15)
        # クリーム白半袖
        for iz in range(48, 55):
            t = (55 - iz) / 7.0
            cx = (31.5 - 3.5 * t) if sign < 0 else (64.5 + 3.5 * t)
            c.fine_box(cx - 3.3, 43, iz, cx + 3.3, 53, iz + 1, up, M_CREAM)
            if iz == 48:
                c.paint_fine(cx - 3.3, 43, iz, cx + 3.3, 53, iz + 1, up, FIXED_ID["cream_d"])
        # Forearm: 上素肌＋茶/暗革アーチャー籠手＋金縁
        for iz in range(40, 49):
            t = (49 - iz) / 9.0
            cx = (28.0 - 3.0 * t) if sign < 0 else (68.0 + 3.0 * t)
            mat = M_SKIN if iz >= 46 else M_BROWN
            c.fine_box(cx - 2.7, 44 if iz >= 46 else 43, iz, cx + 2.7, 51 if iz >= 46 else 52, iz + 1, fore, mat)
            if iz == 45:
                c.paint_fine(cx - 2.7, 43, iz, cx + 2.7, 52, iz + 1, fore, M_GOLD, bias=0.15)
        # Hand: 暗革グローブ＋指先
        for iz in range(36, 40):
            t = (40 - iz) / 4.0
            cx = (25.0 - 1.2 * t) if sign < 0 else (71.0 + 1.2 * t)
            c.fine_box(cx - 2.7, 44, iz, cx + 2.7, 50, iz + 1, hand, M_ARMOR)
        hx = 23.5 if sign < 0 else 72.5
        c.fine_box(hx - 2.2, 44, 34, hx + 2.2, 49, 37, hand, M_SKIN)
        tx0 = hx + 1.5 if sign < 0 else hx - 3.2
        c.fine_box(tx0, 43, 35, tx0 + 2, 46, 38, hand, M_SKIN)

    # 4) 背負い矢筒（Quiver: Spine の子、左肩後ろ +X 側へ斜めに突き出て 3 本の白羽根矢が見える！）
    c.fine_box(50, 53, 51, 58, 58, 57, "Quiver", M_BROWN, overwrite=False)  # 背中接続ベース
    c.fine_segment((50.0, 58.0, 46.5), (65.0, 59.0, 62.5), 3.1, "Quiver", M_BROWN, overwrite=False)
    # 矢筒の金バンド＆模様
    c.fine_segment((55.5, 58.3, 52.2), (58.0, 58.5, 54.8), 3.3, "Quiver", M_GOLD, overwrite=False)
    c.fine_segment((63.5, 58.9, 60.8), (65.2, 59.0, 62.6), 3.3, "Quiver", M_GOLD, overwrite=False)
    # 矢筒口から突き出る 3 本の矢＋白羽根（参考画像 Front/Left/Back の特徴！）
    for ox, oy, oz in ((-1.4, -0.8, 0.8), (0.2, 0.4, 0.0), (1.6, -0.4, -0.8)):
        base = np.array([64.5 + ox, 59.0 + oy, 62.0 + oz], dtype=np.float32)
        fletch_tip = base + np.array([5.8, 0.4, 6.2], dtype=np.float32)
        c.fine_segment(base, fletch_tip, 0.9, "Quiver", M_WOOD)
        c.fine_segment(base + np.array([2.2, 0.2, 2.4]), fletch_tip + np.array([1.2, 0.1, 1.3]), 1.45, "Quiver", M_IVORY)


def _sculpt_bow_and_arrow(c: BlockCanvas):
    """左手リカーブボウ（Offhand_L: 垂直構え）＋右手矢（Weapon_R: Idle/Walk では極小、射撃時に出現）。"""
    # 1) Offhand_L: 左手 (72.5, 46, 37) で握るリカーブ木弓（+Z/-Z 垂直に優雅な弓なりカーブ＋弦！）
    gx, gy, gz = 72.5, 45.5, 37.5
    # グリップ（左手と確実に面接触）
    c.fine_box(gx - 2, gy - 2, gz - 3, gx + 2, gy + 2, gz + 3, "Offhand_L", M_BROWN, overwrite=False)
    c.paint_fine(gx - 2, gy - 2, gz - 1, gx + 2, gy + 2, gz + 1, "Offhand_L", M_GOLD, bias=0.18)
    # 上下リカーブ弓幹（前 -Y へ張り出し、端で後方 +Y へ反り返る！）
    pts_up = [
        (gx, gy - 0.5, gz + 2.5),
        (gx, gy - 4.0, gz + 8.5),
        (gx, gy - 2.5, gz + 16.0),
        (gx, gy + 3.5, gz + 22.0),
        (gx, gy + 1.0, gz + 25.0),
    ]
    pts_dn = [
        (gx, gy - 0.5, gz - 2.5),
        (gx, gy - 4.0, gz - 8.5),
        (gx, gy - 2.5, gz - 16.0),
        (gx, gy + 3.5, gz - 22.0),
        (gx, gy + 1.0, gz - 25.0),
    ]
    for pts in (pts_up, pts_dn):
        for a, b in zip(pts, pts[1:]):
            c.fine_segment(a, b, 1.45, "Offhand_L", M_WOOD)
        # 弓弭の金装飾
        c.fine_segment(pts[-2], pts[-1], 1.75, "Offhand_L", M_GOLD)
        c.fine_segment(pts[1], pts[2], 1.60, "Offhand_L", M_GOLD, overwrite=False)
    # 細い弓弦（上端〜下端を結ぶ 1 vox ライン、本体と端点で連結）
    c.fine_segment((gx, gy + 2.5, gz + 23.0), (gx, gy + 2.5, gz - 23.0), 0.72, "Offhand_L", M_IVORY)

    # 2) Weapon_R: 右手掌前縁 (23.5, 43.0, 36.5) に持つ矢（前方 -Y 向き、Idle/Walk は scale=0.001）
    ax, ay, az = 23.5, 43.0, 36.5
    c.fine_box(ax - 2, ay - 1, az - 1, ax + 2, ay + 1, az + 2, "Weapon_R", M_WOOD, overwrite=False)
    c.fine_segment((ax, ay + 5.0, az), (ax, ay - 26.0, az), 1.05, "Weapon_R", M_WOOD, overwrite=False)
    # 白羽根（後端）
    c.fine_segment((ax, ay + 5.5, az), (ax, ay + 1.0, az), 1.8, "Weapon_R", M_IVORY, overwrite=False)
    # 鋭い金鏃（前端 -Y）
    c.fine_segment((ax, ay - 24.0, az), (ax, ay - 29.0, az), 1.6, "Weapon_R", M_GOLD)


def _sculpt_head_elf_ears_and_blonde_ponytail(c: BlockCanvas):
    """2-vox 面取り顔＋尖ったエルフ耳＋緑の瞳＋段差ブロンド髪＋花飾り＆縦ロール風ロングポニテ！"""
    sculpt_base_head(c, skin_mat=M_SKIN, skin_shadow_id=FIXED_ID["skin_d"])
    # 尖った可愛いエルフ耳（標準耳から斜め上外へ伸びる尖り耳！）
    c.fine_box(28, 46, 72, 34, 50, 76, "Head", M_SKIN)
    c.fine_box(26, 47, 74, 30, 50, 77, "Head", M_SKIN, bias=0.10)
    c.fine_box(62, 46, 72, 68, 50, 76, "Head", M_SKIN)
    c.fine_box(66, 47, 74, 70, 50, 77, "Head", M_SKIN, bias=0.10)

    paint_chibi_eyes(c, dark_id=FIXED_ID["eye_dark"], iris_id=FIXED_ID["eye_green"], white_id=FIXED_ID["eye_white"])

    # ブロンド髪頭殻（横に丸く可愛いステップドーム）
    c.fine_box(30, 38, 80, 66, 62, 92, "Head", M_HAIR)
    for cx0, cx1 in ((30, 32), (64, 66)):
        c.carve_fine(cx0, 38, 80, cx1, 40, 92, "Head")
        c.carve_fine(cx0, 60, 80, cx1, 62, 92, "Head")
    c.chamfer_block(16, 19.5, 46, 32, 30.5, 47, "Head", M_HAIR, chamfer_xy=1, bias=0.10)
    c.chamfer_block(17, 20.5, 47, 31, 29.5, 48, "Head", M_HAIR, chamfer_xy=1, bias=0.18)
    c.chamfer_block(19, 21.5, 48, 29, 28.5, 49, "Head", M_HAIR, chamfer_xy=1, bias=0.26)
    c.fine_box(32, 51, 70, 64, 62, 82, "Head", M_HAIR)
    c.fine_box(34, 55, 68, 62, 61, 72, "Head", M_HAIR, bias=-0.14)
    c.fine_box(36, 61, 73, 60, 64, 90, "Head", M_HAIR)
    c.fine_box(28, 41, 78, 31, 57, 89, "Head", M_HAIR)
    c.fine_box(65, 41, 78, 68, 57, 89, "Head", M_HAIR)

    # 立体 3 層ブロンド前髪（3/4 でもまつげクリア！）
    c.fine_box(32, 36, 82, 64, 39, 91, "Head", M_HAIR)
    c.fine_box(34, 37, 91, 62, 39, 93, "Head", M_HAIR, bias=0.16)
    c.fine_box(44, 35, 81, 51, 37, 90, "Head", M_HAIR, bias=0.08)
    c.fine_box(34, 35, 82, 41, 37, 89, "Head", M_HAIR, bias=0.04)
    c.fine_box(55, 35, 82, 62, 37, 89, "Head", M_HAIR, bias=0.04)
    c.fine_box(46, 35, 75, 50, 39, 82, "Head", M_HAIR, bias=0.04)
    c.fine_box(37, 36, 79, 43, 39, 83, "Head", M_HAIR, bias=0.03)
    c.fine_box(53, 36, 79, 59, 39, 83, "Head", M_HAIR, bias=0.03)
    c.fine_box(31, 36, 79, 36, 40, 84, "Head", M_HAIR)
    c.fine_box(60, 36, 79, 65, 40, 84, "Head", M_HAIR)
    # サイド毛束（エルフ耳の前 y=40..45 に細く垂らし、耳をくっきり見せる！）
    for sx0, sx1 in ((30, 35), (61, 66)):
        c.fine_box(sx0, 40, 72, sx1, 45, 82, "Head", M_HAIR)
        ix0 = sx0 + 1 if sx0 < 48 else sx0
        ix1 = sx1 if sx0 < 48 else sx1 - 1
        c.fine_box(ix0, 41, 65, ix1, 45, 73, "Head", M_HAIR, bias=-0.06)

    # ハイポニーテール＋花＆葉リボン髪飾り（Ponytail 独立ボーン！）
    ox = 2
    # 葉緑リボン結び＆花髪飾り（参考画像右下 Hair Ornament Detail！）
    c.fine_box(42 + ox, 60, 86, 58 + ox, 66, 95, "Ponytail", M_GREEN, bias=0.08, overwrite=False)
    for tx in (39 + ox, 58 + ox):
        c.fine_box(tx, 60, 76, tx + 3, 64, 88, "Ponytail", M_GREEN)
        c.fine_box(tx - 1, 59, 71, tx + 4, 65, 77, "Ponytail", M_LEAF, bias=0.16)
        # アイボリー花飾り（+X 外側＆後頭部に映える！）
        c.fine_box(tx - 1, 58, 86, tx + 4, 64, 92, "Ponytail", M_IVORY, bias=0.16)
        c.fine_box(tx + 1, 58, 88, tx + 2, 60, 90, "Ponytail", M_GOLD, bias=0.22)

    # ブロンドの波打つボリューム・ロングポニーテール（z=48..105、うねりのある段差カール！）
    c.fine_box(42 + ox, 61, 94, 59 + ox, 74, 102, "Ponytail", M_HAIR, bias=0.16, overwrite=False)
    c.fine_box(44 + ox, 63, 102, 57 + ox, 72, 105, "Ponytail", M_HAIR, bias=0.24)
    c.fine_box(40 + ox, 65, 74, 62 + ox, 80, 96, "Ponytail", M_HAIR)
    c.fine_box(43 + ox, 78, 70, 59 + ox, 84, 93, "Ponytail", M_HAIR, bias=0.08)
    # 正面右（+X）から波打って覗くブロンド外房
    c.fine_box(61 + ox, 64, 58, 67 + ox, 75, 90, "Ponytail", M_HAIR, bias=-0.02)
    c.fine_box(63 + ox, 66, 52, 67 + ox, 73, 60, "Ponytail", M_HAIR, bias=-0.08)
    # 波打ち段差テール（左右交互に 2 vox ずつくびれて可愛いカール感！）
    c.fine_box(45 + ox, 68, 62, 57 + ox, 81, 76, "Ponytail", M_HAIR, bias=-0.04)
    c.fine_box(47 + ox, 71, 54, 56 + ox, 82, 64, "Ponytail", M_HAIR, bias=-0.08)
    c.fine_box(48 + ox, 69, 48, 54 + ox, 78, 56, "Ponytail", M_HAIR, bias=-0.14)
    c.fine_box(41 + ox, 67, 58, 46 + ox, 77, 74, "Ponytail", M_HAIR, bias=-0.10)


def build_archer_parts(palette_index: dict = INDEX) -> dict[str, np.ndarray]:
    c = BlockCanvas(part_names=PART_NAMES)
    _sculpt_legs(c)
    _sculpt_pelvis_skirt_and_pouch(c)
    _sculpt_spine_cloaklet_arms_and_quiver(c)
    _sculpt_bow_and_arrow(c)
    _sculpt_head_elf_ears_and_blonde_ponytail(c)
    c.enforce_clean_components()
    colors = paint_shaded_colors(c, palette_index, RAMPS, FIXED_ID)
    return {name: np.where(c.owner == c.part_id[name], colors, 0) for name in PART_NAMES}


def build_archer(palette_index: dict = INDEX) -> np.ndarray:
    parts = build_archer_parts(palette_index)
    merged = np.zeros(SHAPE, dtype=np.uint8)
    for g in parts.values():
        m = g > 0
        merged[m] = g[m]
    return merged
