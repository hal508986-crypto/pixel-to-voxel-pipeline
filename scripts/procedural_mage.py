"""参考画像（Fantasy Mage, 3 Heads）準拠の面取りブロック造形。

`humanoid_base3h` の3頭身共通骨格・20°A-pose・2-vox面取り顔・3D局所AOを土台に、
星チャーム付き大つば紫とんがり魔導帽・波打つ若草グリーン髪＆大クリームリボン・
深紫フレア魔導コート＆金幾何学刺繍・腰ポーション・魔導書・エメラルド宝玉杖を構築する。
"""

from __future__ import annotations

import numpy as np

if __package__:
    from .humanoid_base3h import (
        BASE_PART_NAMES,
        BlockCanvas,
        S,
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
        TILE_VOX,
        paint_chibi_eyes,
        paint_shaded_colors,
        sculpt_base_head,
    )


SHAPE = (96, 96, 126)  # とんがり魔導帽の先端まで余裕を持って収める

PALETTE = {
    # Hair (Sage / Emerald Green)
    "hair_s":    (62, 92, 58),
    "hair_d":    (86, 124, 78),
    "hair_m":    (118, 162, 102),
    "hair_l":    (154, 194, 132),
    # Skin
    "skin_d":    (220, 174, 146),
    "skin_m":    (248, 214, 186),
    "skin_l":    (255, 232, 210),
    # Cloth (Cream)
    "cream_d":   (202, 186, 166),
    "cream_m":   (238, 224, 202),
    "cream_l":   (252, 244, 228),
    # Main Cloth (Royal Violet Purple)
    "purple_s":  (54, 34, 66),
    "purple_d":  (76, 48, 92),
    "purple_m":  (108, 72, 126),
    "purple_l":  (140, 100, 158),
    # Trim / Metal (Gold)
    "gold_d":    (170, 128, 60),
    "gold_m":    (222, 180, 96),
    "gold_l":    (248, 218, 140),
    # Leather / Book / Boot / Staff Wood (Warm Brown)
    "brown_d":   (58, 38, 32),
    "brown_m":   (94, 62, 48),
    "brown_l":   (132, 90, 68),
    # Gem / Magic Potion (Luminous Emerald Teal)
    "gem_d":     (34, 134, 106),
    "gem_m":     (58, 188, 148),
    "gem_l":     (138, 244, 204),
    # Eyes (Forest Emerald)
    "eye_dark":  (34, 48, 38),
    "eye_green": (62, 114, 82),
    "eye_white": (250, 248, 246),
}
INDEX = {name: i for i, name in enumerate(PALETTE, 1)}

M_HAIR, M_SKIN, M_CREAM, M_PURPLE, M_GOLD, M_BROWN, M_GEM = 1, 2, 3, 4, 5, 6, 7

M_FIXED_BASE = 20
FIXED_NAMES = (
    "eye_dark", "eye_green", "eye_white", "skin_d", "cream_d",
    "gold_m", "gold_l", "gem_m", "gem_l", "purple_s",
)
FIXED_ID = {name: M_FIXED_BASE + i for i, name in enumerate(FIXED_NAMES)}

RAMPS = {
    M_HAIR:   ((-0.34, -0.02, 0.42), ("hair_s", "hair_d", "hair_m", "hair_l")),
    M_SKIN:   ((-0.36, 0.42),        ("skin_d", "skin_m", "skin_l")),
    M_CREAM:  ((-0.24, 0.34),        ("cream_d", "cream_m", "cream_l")),
    M_PURPLE: ((-0.34, -0.04, 0.36), ("purple_s", "purple_d", "purple_m", "purple_l")),
    M_GOLD:   ((-0.20, 0.30),        ("gold_d", "gold_m", "gold_l")),
    M_BROWN:  ((-0.24, 0.30),        ("brown_d", "brown_m", "brown_l")),
    M_GEM:    ((-0.18, 0.25),        ("gem_d", "gem_m", "gem_l")),
}

PART_NAMES = BASE_PART_NAMES + ("HairBack", "Offhand_L", "Weapon_R")


def _sculpt_legs(c: BlockCanvas):
    """金バックル付き茶ショートブーツ＋素足。"""
    for side, cx in (("R", 20), ("L", 28)):
        foot, shin, thigh = f"Foot_{side}", f"Shin_{side}", f"Thigh_{side}"
        c.block(cx - 2.5, 19.5, 0, cx + 2.5, 27.5, 1.5, foot, M_BROWN, bias=-0.32)
        c.block(cx - 2.0, 20.5, 1.5, cx + 2.0, 27.0, 4.5, foot, M_BROWN)
        c.block(cx - 2.0, 19.5, 1.5, cx + 2.0, 21.5, 2.5, foot, M_BROWN, bias=0.06)

        c.fine_box((cx - 2.0) * S, 21 * S, 9, (cx + 2.0) * S, 27 * S, 15, shin, M_BROWN)
        c.fine_box((cx - 2.5) * S, 20.5 * S, 12, (cx + 2.5) * S, 27 * S, 15, shin, M_BROWN, bias=-0.08, overwrite=False)
        # ブーツ前面の金クロス留め具＋小さな緑宝玉
        mx = cx * S
        c.fine_box(mx - 2, 40, 10, mx + 2, 42, 14, shin, M_GOLD, bias=0.16)
        c.paint_fine(mx - 1, 40, 11, mx + 1, 41, 13, shin, FIXED_ID["gem_m"])
        # 素足
        c.fine_box((cx - 1.5) * S, 22 * S, 15, (cx + 1.5) * S, 26 * S, 23, shin, M_SKIN)

        c.fine_box((cx - 1.5) * S, 22 * S, 23, (cx + 1.5) * S, 26 * S, 36, thigh, M_SKIN)
        c.fine_box((cx - 2.0) * S, 22 * S, 34, (cx + 2.0) * S, 26 * S, 38, thigh, M_CREAM)


def _sculpt_pelvis_coat_and_potion(c: BlockCanvas):
    """プリーツ白アンダードレス＋深紫フレア魔導コート（金十字＆裾刺繍）＋腰ポーション瓶。"""
    c.block(18, 21, 18, 30, 27, 23, "Pelvis", M_CREAM)

    # 1) クリーム白のふんわりプリーツアンダードレス (z=20..42)
    for iz in range(20, 42):
        t = (42 - iz) / 22.0
        hw = 9.5 + 6.5 * t
        hd = 5.5 + 4.2 * t
        c.fine_box(48 - hw, 48 - hd, iz, 48 + hw, 48 + hd, iz + 1, "Pelvis", M_CREAM, overwrite=(iz >= 36))
    for px in (43, 47, 52):
        c.paint_fine(px, 37, 20, px + 1, 43, 40, "Pelvis", FIXED_ID["cream_d"])

    # 2) 深紫のワイドフレア魔導コート裾 (z=18..43、前面は大きく V 字に開いて白プリーツを見せる！)
    for iz in range(18, 43):
        t = (43 - iz) / 25.0
        hw = 10.5 + 8.5 * t
        hd = 6.2 + 6.2 * t
        x0, x1 = int(round(48 - hw)), int(round(48 + hw))
        y0, y1 = int(round(48 - hd)), int(round(48 + hd))

        # 背面（z=19..43）
        if iz >= 19:
            c.fine_box(x0, y1 - 3, iz, x1, y1, iz + 1, "Pelvis", M_PURPLE)
        # 左右側面
        c.fine_box(x0, y0 + 2, iz, x0 + 3, y1, iz + 1, "Pelvis", M_PURPLE)
        c.fine_box(x1 - 3, y0 + 2, iz, x1, y1, iz + 1, "Pelvis", M_PURPLE)
        # 前面左右の広がり羽織（下へ行くほど中央が開く）
        open_w = int(round(2.5 + 8.5 * t))
        if 48 - open_w > x0:
            c.fine_box(x0, y0, iz, 48 - open_w, y0 + 3, iz + 1, "Pelvis", M_PURPLE)
        if 48 + open_w < x1:
            c.fine_box(48 + open_w, y0, iz, x1, y0 + 3, iz + 1, "Pelvis", M_PURPLE)
        # 裾の金縁トリム
        if iz in (18, 19, 20):
            c.paint_fine(x0, y0, iz, x1, y1, iz + 1, "Pelvis", M_GOLD, bias=0.14)

    # 3) 魔導コートの金十字・幾何学刺繍（参考画像 Back/Side の象徴的ディテール！）
    # 背面中央の大きな金十字紋様
    c.paint_fine(47, 54, 22, 49, 63, 35, "Pelvis", FIXED_ID["gold_m"])
    c.paint_fine(44, 54, 28, 52, 63, 30, "Pelvis", FIXED_ID["gold_m"])
    c.paint_fine(45, 54, 23, 51, 63, 25, "Pelvis", FIXED_ID["gold_m"])
    # 左右裾の金十字装飾
    for sx in (31, 63):
        c.paint_fine(sx, 40, 22, sx + 2, 54, 28, "Pelvis", FIXED_ID["gold_m"])
        c.paint_fine(sx - 1, 43, 25, sx + 3, 51, 27, "Pelvis", FIXED_ID["gold_m"])

    # 4) 二重革ベルト＋金バックル＋右腰（-X）の輝く緑ポーション瓶（Potion Detail！）
    c.fine_box(37, 41, 41, 59, 55, 46, "Pelvis", M_BROWN, bias=-0.08)
    c.fine_box(45, 39, 41, 51, 42, 46, "Pelvis", M_GOLD, bias=0.16)
    c.fine_box(47, 39, 42, 49, 41, 45, "Pelvis", M_BROWN)
    # 緑の魔法ポーション瓶（右腰前面 x=35..41, y=36..41, z=30..39）
    c.fine_box(36, 37, 30, 41, 41, 35, "Pelvis", M_GEM, bias=0.18)       # 輝く緑液体
    c.paint_fine(37, 37, 33, 40, 38, 35, "Pelvis", FIXED_ID["gem_l"])     # ハイライト
    c.fine_box(37, 38, 35, 40, 40, 38, "Pelvis", M_CREAM, bias=0.10)      # ガラス瓶首
    c.fine_box(37, 38, 38, 40, 40, 40, "Pelvis", M_GOLD, bias=0.14)       # 金栓＆吊り環


def _sculpt_spine_capelet_and_bell_sleeves(c: BlockCanvas):
    """深紫魔導ジャケット＋クリーム縁ケープレット＋エメラルド胸ブローチ＋ベル袖 A-pose 腕。"""
    # ウエスト＆女性胸カーブ
    c.fine_box(40, 44, 46, 56, 52, 51, "Spine", M_PURPLE)
    c.fine_box(39, 42, 51, 57, 53, 63, "Spine", M_PURPLE)
    for ex0, ex1 in ((39, 40), (56, 57)):
        c.carve_fine(ex0, 42, 51, ex1, 43, 63, "Spine")
        c.carve_fine(ex0, 52, 51, ex1, 53, 63, "Spine")
    c.fine_box(41, 39, 52, 55, 43, 59, "Spine", M_PURPLE, bias=0.08)
    c.carve_fine(41, 39, 52, 42, 40, 59, "Spine")
    c.carve_fine(54, 39, 52, 55, 40, 59, "Spine")
    c.fine_box(42, 38, 53, 54, 40, 57, "Spine", M_PURPLE, bias=0.14)
    c.carve_fine(42, 38, 53, 43, 39, 57, "Spine")
    c.carve_fine(53, 38, 53, 54, 39, 57, "Spine")
    # 胸中央の縦金ボタンライン
    c.paint_fine(47, 38, 46, 49, 41, 59, "Spine", FIXED_ID["gold_m"])

    # 肩ケープレット（クリーム縁＋胸元エメラルド菱形ブローチ！）
    c.fine_box(37, 41, 58, 59, 55, 64, "Spine", M_PURPLE)
    c.paint_fine(37, 41, 58, 59, 55, 59, "Spine", M_CREAM, bias=0.10)
    c.fine_box(45, 38, 58, 51, 41, 64, "Spine", M_GOLD, bias=0.18)
    c.fine_box(47, 38, 60, 49, 40, 62, "Spine", FIXED_ID["gem_l"])
    # 首
    c.fine_box(45, 45, 62, 51, 51, 69, "Spine", M_SKIN)

    # 20° A-pose ワイドベル袖（紫コート袖＋幅広クリーム＆金トリム袖口＋可愛い指先）
    for side, sign in (("R", -1), ("L", 1)):
        up, fore, hand = f"UpperArm_{side}", f"Forearm_{side}", f"Hand_{side}"
        if sign < 0:
            c.fine_box(36, 44, 56, 41, 52, 63, "Spine", M_PURPLE, overwrite=False)
        else:
            c.fine_box(55, 44, 56, 60, 52, 63, "Spine", M_PURPLE, overwrite=False)
        for step, (z0, z1) in enumerate(((58, 63), (56, 61), (54, 59))):
            sx = (36 - step * 3) if sign < 0 else (57 + step * 3)
            c.fine_box(sx, 43, z0, sx + 3, 53, z1, up, M_PURPLE)
            c.paint_fine(sx, 43, z0, sx + 3, 53, z0 + 1, up, M_CREAM, bias=0.08)
        for iz in range(48, 55):
            t = (55 - iz) / 7.0
            cx = (31.5 - 3.5 * t) if sign < 0 else (64.5 + 3.5 * t)
            c.fine_box(cx - 3.6, 43, iz, cx + 3.6, 53, iz + 1, up, M_PURPLE)
        # Forearm: ふんわりベル袖（手首に向かってわずかに広がり、クリーム＋金帯！）
        for iz in range(40, 49):
            t = (49 - iz) / 9.0
            cx = (28.0 - 3.0 * t) if sign < 0 else (68.0 + 3.0 * t)
            hw = 3.2 + 0.9 * t
            mat = M_CREAM if iz <= 42 else M_PURPLE
            c.fine_box(cx - hw, 42, iz, cx + hw, 53, iz + 1, fore, mat)
            if iz == 43:
                c.paint_fine(cx - hw, 42, iz, cx + hw, 53, iz + 1, fore, M_GOLD, bias=0.16)
        # Hand: ベル袖口からちょこんと覗く可愛い手
        hx = 23.5 if sign < 0 else 72.5
        c.fine_box(hx - 2.4, 44, 36, hx + 2.4, 50, 40, hand, M_SKIN)
        c.fine_box(hx - 2.0, 44, 34, hx + 2.0, 49, 37, hand, M_SKIN)
        tx0 = hx + 1.4 if sign < 0 else hx - 3.0
        c.fine_box(tx0, 43, 35, tx0 + 2, 46, 38, hand, M_SKIN)


def _sculpt_tome_and_staff(c: BlockCanvas):
    """左手の魔導書（Offhand_L: 金枠＋緑宝玉）＋右手のエメラルド魔導杖（Weapon_R）。"""
    # 1) Offhand_L: 左手 (72.5, 46, 37) に抱える魔導書（Spellbook Detail！）
    bx, by, bz = 71.0, 43.0, 38.0
    c.fine_box(bx - 3, by - 4, bz - 6, bx + 4, by + 4, bz + 6, "Offhand_L", M_BROWN, overwrite=False)
    # クリーム色のページ小口（側面）
    c.fine_box(bx - 2, by - 3, bz - 5, bx + 3, by + 3, bz + 5, "Offhand_L", M_CREAM, overwrite=False)
    # 紫の表紙パネル＋金コーナー金具＋中央エメラルド菱形宝玉！
    c.paint_fine(bx + 3, by - 4, bz - 6, bx + 4, by + 4, bz + 6, "Offhand_L", M_PURPLE)
    c.paint_fine(bx - 3, by - 4, bz - 6, bx + 4, by - 3, bz + 6, "Offhand_L", M_PURPLE)
    for dy in (-4, 2):
        for dz in (-6, 4):
            c.paint_fine(bx + 2, by + dy, bz + dz, bx + 4, by + dy + 2, bz + dz + 2, "Offhand_L", M_GOLD, bias=0.18)
    c.fine_box(bx + 3, by - 2, bz - 2, bx + 5, by + 2, bz + 2, "Offhand_L", M_GOLD, bias=0.18)
    c.fine_box(bx + 4, by - 1, bz - 1, bx + 6, by + 1, bz + 1, "Offhand_L", FIXED_ID["gem_l"])

    # 2) Weapon_R: 右手掌前縁 (23.5, 42.5, 37.5) に握るエメラルド宝玉魔導杖（Hand_R と完全面接触＋分断ゼロ！）
    hx, hy, hz = 23.5, 42.5, 37.5
    axis = np.array([0.0, -0.22, 0.975], dtype=np.float32)
    axis /= np.linalg.norm(axis)
    p0 = np.array([hx, hy, hz]) - axis * 24.0
    p1 = np.array([hx, hy, hz]) + axis * 32.0
    # 木柄＋金石突＋金カラー
    c.fine_box(hx - 2, hy - 1, hz - 2, hx + 2, hy + 2, hz + 2, "Weapon_R", M_BROWN, overwrite=False)
    c.fine_segment(p0, p1, 1.45, "Weapon_R", M_BROWN, overwrite=False)
    c.fine_segment(p0 - axis * 2.0, p0 + axis * 2.0, 1.75, "Weapon_R", M_GOLD)
    c.fine_segment(p1 - axis * 3.0, p1 + axis * 1.0, 2.3, "Weapon_R", M_GOLD)
    # 杖頭：金三日月オーブ枠＋中央に浮かぶ輝くエメラルド結晶！
    center = p1 + axis * 7.5
    # 枠の左右カーブ（8点リング）
    for deg in range(-140, 145, 35):
        rad = np.deg2rad(deg)
        pt = center + np.array([np.sin(rad) * 5.8, -0.22 * np.cos(rad) * 5.8, 0.975 * np.cos(rad) * 5.8], dtype=np.float32)
        c.fine_segment(pt - np.array([0, 0, 0.4]), pt + np.array([0, 0, 0.4]), 1.45, "Weapon_R", M_GOLD)
    # 下支柱でリングと柄を確実に連結
    c.fine_segment(p1, center - axis * 4.5, 1.6, "Weapon_R", M_GOLD)
    # 中央エメラルド結晶（リング下支えで連結）
    c.fine_segment(center - axis * 4.5, center + axis * 4.2, 2.5, "Weapon_R", M_GEM)
    c.fine_segment(center - axis * 1.5, center + axis * 2.5, 1.8, "Weapon_R", FIXED_ID["gem_l"])


def _sculpt_head_green_hair_and_wizard_hat(c: BlockCanvas):
    """2-vox 面取り顔＋緑の瞳＋波打つ若草グリーン髪＆クリームリボン＋大つば星付き紫魔導帽！"""
    sculpt_base_head(c, skin_mat=M_SKIN, skin_shadow_id=FIXED_ID["skin_d"])
    paint_chibi_eyes(c, dark_id=FIXED_ID["eye_dark"], iris_id=FIXED_ID["eye_green"], white_id=FIXED_ID["eye_white"])

    # 1) 若草グリーンの前髪＆両サイドのボリューム縦ウェーブ房（Head）
    c.fine_box(30, 38, 80, 66, 61, 90, "Head", M_HAIR)
    c.fine_box(32, 36, 82, 64, 39, 90, "Head", M_HAIR)
    c.fine_box(44, 35, 81, 51, 37, 89, "Head", M_HAIR, bias=0.08)
    c.fine_box(34, 35, 82, 41, 37, 88, "Head", M_HAIR, bias=0.04)
    c.fine_box(55, 35, 82, 62, 37, 88, "Head", M_HAIR, bias=0.04)
    c.fine_box(46, 35, 76, 50, 39, 82, "Head", M_HAIR, bias=0.04)
    c.fine_box(37, 36, 79, 43, 39, 83, "Head", M_HAIR, bias=0.02)
    c.fine_box(53, 36, 79, 59, 39, 83, "Head", M_HAIR, bias=0.02)
    c.fine_box(31, 36, 79, 36, 40, 84, "Head", M_HAIR)
    c.fine_box(60, 36, 79, 65, 40, 84, "Head", M_HAIR)
    # 胸横まで波打って落ちる左右のグリーンサイドウェーブ（参考画像 Front の愛らしい丸カール！）
    for sx0, sx1 in ((28, 35), (61, 68)):
        c.fine_box(sx0, 41, 70, sx1, 47, 83, "Head", M_HAIR)
        c.fine_box(sx0 - 1 if sx0 < 48 else sx0 + 1, 42, 60, sx1 - 1 if sx0 < 48 else sx1 + 1, 48, 72, "Head", M_HAIR, bias=-0.04)
        c.fine_box(sx0 + 1 if sx0 < 48 else sx0, 43, 53, sx1 if sx0 < 48 else sx1 - 1, 48, 62, "Head", M_HAIR, bias=-0.10)

    # 2) 後頭部の波打ちグリーンロング髪＆大きなクリームリボン（HairBack 独立ボーン！）
    c.fine_box(32, 54, 62, 64, 65, 84, "HairBack", M_HAIR, overwrite=False)
    c.fine_box(34, 57, 52, 62, 67, 65, "HairBack", M_HAIR, bias=-0.06)
    c.fine_box(37, 59, 46, 59, 66, 54, "HairBack", M_HAIR, bias=-0.12)
    # 大きなクリーム色バックリボン＋緑宝玉（参考画像 Back/Side の象徴！）
    c.fine_box(37, 64, 67, 59, 70, 74, "HairBack", M_CREAM, bias=0.10)
    c.carve_fine(46, 64, 67, 50, 70, 69, "HairBack")
    c.carve_fine(46, 64, 72, 50, 70, 74, "HairBack")
    c.fine_box(46, 66, 69, 50, 71, 72, "HairBack", FIXED_ID["gem_l"])
    # 垂れる 2 本のリボン帯
    c.fine_box(41, 65, 58, 45, 69, 68, "HairBack", M_CREAM, bias=0.04)
    c.fine_box(51, 65, 58, 55, 69, 68, "HairBack", M_CREAM, bias=0.04)

    # 3) 圧巻の大つば紫とんがり魔導帽＋星チャーム＋エメラルド帽章（Head ボーン、z=86..124！）
    # つば（Wide Upturned Brim: 中心から楕円状に広がり、外縁が上へ反る！）
    xs = np.arange(16, 80, dtype=np.float32)[:, None] + 0.5
    ys = np.arange(18, 78, dtype=np.float32)[None, :] + 0.5
    r = np.sqrt(((xs - 48.0) / 29.0) ** 2 + ((ys - 48.0) / 26.0) ** 2)
    brim_mask = r <= 1.0
    for ix_i, ix in enumerate(range(16, 80)):
        for iy_i, iy in enumerate(range(18, 78)):
            if not brim_mask[ix_i, iy_i]:
                continue
            rr = float(r[ix_i, iy_i])
            # 頭周りは z=88、外縁は少し下がりつつ端でキュッと反る 2-vox 段差
            z_base = 88 if rr < 0.72 else (86 if rr < 0.90 else 87)
            mat = M_GOLD if rr > 0.91 else M_PURPLE
            c.fine_box(ix, iy, z_base, ix + 1, iy + 1, z_base + 3, "Head", mat)
    # つばの上面に金十字・星ドット刺繍（参考画像準拠！）
    for sx, sy in ((30, 34), (66, 34), (26, 48), (70, 48), (34, 64), (62, 64)):
        c.paint_fine(sx - 1, sy - 1, 86, sx + 2, sy + 2, 92, "Head", FIXED_ID["gold_l"])
        c.paint_fine(sx - 2, sy, 86, sx + 3, sy + 1, 92, "Head", FIXED_ID["gold_m"])
        c.paint_fine(sx, sy - 2, 86, sx + 1, sy + 3, 92, "Head", FIXED_ID["gold_m"])

    # とんがり帽子本体（z=90..118 で徐々に細くなり、上部で +X 側へ可愛く折れ曲がる！）
    for iz in range(90, 121):
        t = (iz - 90) / 30.0
        # 曲がりオフセット（z>106 から +X 側へ大きく曲がる）
        bend_x = 0.0 if t < 0.45 else ((t - 0.45) / 0.55) ** 1.4 * 18.0
        bend_y = 0.0 if t < 0.45 else ((t - 0.45) / 0.55) * 3.0
        rad = 15.5 * (1.0 - 0.80 * t)
        cx, cy = 48.0 + bend_x, 48.0 + bend_y
        # 2 vox 刻みの面取りボックス近似でクリーンなボクセル感！
        x0, x1 = int(round(cx - rad)), int(round(cx + rad))
        y0, y1 = int(round(cy - rad * 0.92)), int(round(cy + rad * 0.92))
        mat = M_CREAM if 93 <= iz <= 96 else M_PURPLE
        c.fine_box(x0, y0, iz, x1, y1, iz + 1, "Head", mat)
        if rad >= 5.0:
            c.carve_fine(x0, y0, iz, x0 + 2, y0 + 2, iz + 1, "Head")
            c.carve_fine(x1 - 2, y0, iz, x1, y0 + 2, iz + 1, "Head")
            c.carve_fine(x0, y1 - 2, iz, x0 + 2, y1, iz + 1, "Head")
            c.carve_fine(x1 - 2, y1 - 2, iz, x1, y1, iz + 1, "Head")

    # 帽子前面のエメラルド菱形帽章（Hat Ornament Detail！）
    c.fine_box(43, 31, 93, 53, 36, 102, "Head", M_GOLD, bias=0.18)
    c.carve_fine(43, 31, 93, 45, 34, 95, "Head")
    c.carve_fine(51, 31, 93, 53, 34, 95, "Head")
    c.carve_fine(43, 31, 100, 45, 34, 102, "Head")
    c.carve_fine(51, 31, 100, 53, 34, 102, "Head")
    c.fine_box(46, 30, 96, 50, 34, 99, "Head", FIXED_ID["gem_l"])

    # 折れ曲がった帽子先端（x≈66, y≈51, z=118）からぶら下がる金星チャーム！
    c.fine_box(65, 49, 109, 68, 52, 120, "Head", M_PURPLE)          # 折れ下がり先端
    c.fine_box(66, 50, 105, 68, 52, 110, "Head", M_GOLD, bias=0.16) # 金紐
    c.fine_box(64, 48, 99, 70, 54, 105, "Head", M_GOLD, bias=0.22)  # 立体金星チャーム
    c.fine_box(66, 47, 101, 68, 55, 103, "Head", FIXED_ID["gold_l"])
    c.fine_box(63, 50, 101, 71, 52, 103, "Head", FIXED_ID["gold_l"])
    c.fine_box(66, 50, 97, 68, 52, 106, "Head", FIXED_ID["gold_l"])


def build_mage_parts(palette_index: dict = INDEX) -> dict[str, np.ndarray]:
    c = BlockCanvas(part_names=PART_NAMES, shape=SHAPE)
    _sculpt_legs(c)
    _sculpt_pelvis_coat_and_potion(c)
    _sculpt_spine_capelet_and_bell_sleeves(c)
    _sculpt_tome_and_staff(c)
    _sculpt_head_green_hair_and_wizard_hat(c)
    c.enforce_clean_components()
    colors = paint_shaded_colors(c, palette_index, RAMPS, FIXED_ID)
    return {name: np.where(c.owner == c.part_id[name], colors, 0) for name in PART_NAMES}


def build_mage(palette_index: dict = INDEX) -> np.ndarray:
    parts = build_mage_parts(palette_index)
    merged = np.zeros(SHAPE, dtype=np.uint8)
    for g in parts.values():
        m = g > 0
        merged[m] = g[m]
    return merged
