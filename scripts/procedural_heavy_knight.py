"""参考画像（Heavy Knight, 3 Heads）準拠の面取りブロック造形。

`humanoid_base3h`（athletic 体格）の3頭身共通骨格・20°A-pose・2-vox面取り顔・3D局所AOを土台に、
縦スリット可動バイザー兜＆深紅羽根飾り（Plume）・銀プレート甲冑＆金十字胸当て・
市松チェインメイル・深紅金十字マント（Cape）・大盾（Offhand_L）・大剣（Weapon_R）を構築する。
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


SHAPE = (96, 96, 118)  # 兜の深紅羽根飾り（Plume）まで余裕を持って収める

PALETTE = {
    # Hair (Dark Chestnut Brown)
    "hair_s":    (48, 28, 22),
    "hair_d":    (74, 44, 34),
    "hair_m":    (104, 64, 48),
    "hair_l":    (134, 88, 66),
    # Skin
    "skin_d":    (220, 174, 146),
    "skin_m":    (248, 214, 186),
    "skin_l":    (255, 232, 210),
    # Plate Armor (Silver Steel — 4階調の明快な金属光沢)
    "steel_s":   (92, 96, 108),
    "steel_d":   (132, 136, 150),
    "steel_m":   (178, 182, 196),
    "steel_l":   (222, 226, 238),
    # Dark Steel / Visor Slits / Knuckles
    "dark_d":    (46, 44, 52),
    "dark_m":    (76, 74, 84),
    "dark_l":    (108, 106, 118),
    # Armor Trim / Cross Emblem (Gold)
    "gold_d":    (168, 126, 58),
    "gold_m":    (220, 178, 92),
    "gold_l":    (246, 216, 136),
    # Cloth (Royal Crimson — Plume / Tabard / Cape / Shield Face)
    "red_s":     (94, 20, 26),
    "red_d":     (128, 28, 34),
    "red_m":     (168, 42, 46),
    "red_l":     (200, 62, 62),
    # Cream Cloth Trim
    "cream_d":   (202, 190, 174),
    "cream_m":   (238, 228, 212),
    # Leather Belt (Brown)
    "brown_d":   (58, 38, 30),
    "brown_m":   (94, 62, 46),
    "brown_l":   (128, 88, 66),
    # Eyes (Warm Dark Brown)
    "eye_dark":  (42, 24, 20),
    "eye_brown": (94, 52, 38),
    "eye_white": (250, 248, 246),
}
INDEX = {name: i for i, name in enumerate(PALETTE, 1)}

M_HAIR, M_SKIN, M_STEEL, M_DARK, M_GOLD, M_RED, M_CREAM, M_BROWN = 1, 2, 3, 4, 5, 6, 7, 8

M_FIXED_BASE = 20
FIXED_NAMES = (
    "eye_dark", "eye_brown", "eye_white", "skin_d",
    "steel_l", "steel_s", "dark_d", "gold_m", "gold_l", "cream_m",
)
FIXED_ID = {name: M_FIXED_BASE + i for i, name in enumerate(FIXED_NAMES)}

RAMPS = {
    M_HAIR:  ((-0.34, -0.02, 0.42), ("hair_s", "hair_d", "hair_m", "hair_l")),
    M_SKIN:  ((-0.36, 0.42),        ("skin_d", "skin_m", "skin_l")),
    M_STEEL: ((-0.32, -0.04, 0.34), ("steel_s", "steel_d", "steel_m", "steel_l")),
    M_DARK:  ((-0.22, 0.30),        ("dark_d", "dark_m", "dark_l")),
    M_GOLD:  ((-0.20, 0.30),        ("gold_d", "gold_m", "gold_l")),
    M_RED:   ((-0.34, -0.04, 0.36), ("red_s", "red_d", "red_m", "red_l")),
    M_CREAM: ((0.05,),              ("cream_d", "cream_m")),
    M_BROWN: ((-0.24, 0.30),        ("brown_d", "brown_m", "brown_l")),
}

PART_NAMES = BASE_PART_NAMES + ("Plume", "Cape", "Offhand_L", "Weapon_R")


def _paint_chainmail(c: BlockCanvas, x0, y0, z0, x1, y1, z1, part):
    """参考画像の特徴である 1 vox 市松チェインメイル模様を既存パーツへ焼き込む。"""
    pid = c.part_id[part]
    ix0, ix1 = max(0, int(round(x0))), min(c.shape[0], int(round(x1)))
    iy0, iy1 = max(0, int(round(y0))), min(c.shape[1], int(round(y1)))
    iz0, iz1 = max(0, int(round(z0))), min(c.shape[2], int(round(z1)))
    sl = (slice(ix0, ix1), slice(iy0, iy1), slice(iz0, iz1))
    m = c.owner[sl] == pid
    if not np.any(m):
        return
    xs, ys, zs = np.ogrid[ix0:ix1, iy0:iy1, iz0:iz1]
    chk = ((xs + ys + zs) & 1) == 0
    c.mat[sl][m & chk] = FIXED_ID["steel_l"]
    c.mat[sl][m & ~chk] = FIXED_ID["dark_d"]


def _sculpt_greaves_and_legs(c: BlockCanvas):
    """フルプレート銀脛当て（Greave Detail: 金縁＆膝当て装甲）＋重装甲サバトン。"""
    for side, cx in (("R", 20), ("L", 28)):
        foot, shin, thigh = f"Foot_{side}", f"Shin_{side}", f"Thigh_{side}"

        # Foot: 重厚な銀鉄サバトン＋金トゥトリム＋暗鉄ソール
        c.block(cx - 2.5, 19.0, 0, cx + 2.5, 27.5, 1.5, foot, M_DARK, bias=-0.30)
        c.block(cx - 2.5, 20.0, 1.5, cx + 2.5, 27.5, 4.5, foot, M_STEEL)
        c.block(cx - 2.0, 19.0, 1.5, cx + 2.0, 21.0, 3.0, foot, M_STEEL, bias=0.10)
        c.paint_fine((cx - 2.5) * S, 19.0 * S, 5, (cx + 2.5) * S, 27.5 * S, 7, foot, M_GOLD, bias=0.16)

        # Shin: 銀プレート脛当て＋立体膝装甲（Poleyn）＋金縁
        c.fine_box((cx - 2.2) * S, 20.5 * S, 9, (cx + 2.2) * S, 27.5 * S, 23, shin, M_STEEL)
        c.fine_box((cx - 2.6) * S, 19.5 * S, 18, (cx + 2.6) * S, 24.5 * S, 23, shin, M_STEEL, bias=0.12)  # 膝当て
        c.paint_fine((cx - 2.6) * S, 19.5 * S, 18, (cx + 2.6) * S, 24.5 * S, 19, shin, M_GOLD, bias=0.16)
        c.paint_fine((cx - 2.6) * S, 19.5 * S, 22, (cx + 2.6) * S, 24.5 * S, 23, shin, M_GOLD, bias=0.16)

        # Thigh: チェインメイル太もも＋銀プレート装甲
        c.fine_box((cx - 2.2) * S, 21.0 * S, 23, (cx + 2.2) * S, 27.0 * S, 38, thigh, M_STEEL)
        _paint_chainmail(c, (cx - 2.2) * S, 21.0 * S, 23, (cx + 2.2) * S, 27.0 * S, 33, thigh)


def _sculpt_pelvis_tassets_and_tabard(c: BlockCanvas):
    """銀プレート腰甲（草摺）＋チェインメイル裾＋深紅金十字タバード＋茶革ベルト。"""
    c.block(18, 21, 18, 30, 27, 23, "Pelvis", M_DARK)

    # 1) チェインメイル腰下スカート（z=24..41）
    for iz in range(24, 41):
        t = (41 - iz) / 17.0
        hw = 11.0 + 4.8 * t
        hd = 6.5 + 3.2 * t
        c.fine_box(48 - hw, 48 - hd, iz, 48 + hw, 48 + hd, iz + 1, "Pelvis", M_STEEL, overwrite=(iz >= 35))
    _paint_chainmail(c, 32, 37, 24, 64, 59, 39, "Pelvis")

    # 2) 左右の重厚な銀プレート腰甲（2段＋金縁）
    for sign in (-1, 1):
        for tier, (z0, z1, off_x) in enumerate(((35, 41, 0), (28, 35, 2))):
            if sign < 0:
                x0, x1 = 33 - off_x, 42 - off_x // 2
            else:
                x0, x1 = 54 + off_x // 2, 63 + off_x
            c.fine_box(x0, 39 - tier, z0, x1, 56 + tier, z1, "Pelvis", M_STEEL, bias=0.06 - 0.04 * tier)
            c.paint_fine(x0, 39 - tier, z0, x1, 56 + tier, z0 + 1, "Pelvis", M_GOLD, bias=0.16)

    # 3) 前面中央の深紅タバード（白縁＋金十字紋様！）
    c.fine_box(43, 37, 23, 53, 41, 42, "Pelvis", M_RED)
    c.paint_fine(43, 37, 23, 44, 41, 42, "Pelvis", M_GOLD, bias=0.14)
    c.paint_fine(52, 37, 23, 53, 41, 42, "Pelvis", M_GOLD, bias=0.14)
    c.paint_fine(43, 37, 23, 53, 41, 25, "Pelvis", M_GOLD, bias=0.14)
    # タバード中央の金十字
    c.paint_fine(47, 37, 27, 49, 39, 37, "Pelvis", FIXED_ID["gold_l"])
    c.paint_fine(45, 37, 31, 51, 39, 33, "Pelvis", FIXED_ID["gold_l"])

    # 4) 太い焦げ茶革ベルト＋大金バックル
    c.fine_box(36, 39, 41, 60, 56, 46, "Pelvis", M_BROWN, bias=-0.08)
    c.fine_box(44, 37, 40, 52, 41, 47, "Pelvis", M_GOLD, bias=0.18)
    c.fine_box(46, 37, 42, 50, 40, 45, "Pelvis", M_BROWN)


def _sculpt_spine_plate_cape_and_arms(c: BlockCanvas):
    """athletic 体格の銀プレート胸当て（金十字紋様）＋深紅金十字マント＋3段重肩当て＆フルプレート籠手。"""
    # 1) 重装甲胸当て（athletic 直線的・厚め胸板！）
    c.fine_box(38, 41, 46, 58, 55, 64, "Spine", M_STEEL)
    for ex0, ex1 in ((38, 40), (56, 58)):
        c.carve_fine(ex0, 41, 46, ex1, 43, 64, "Spine")
        c.carve_fine(ex0, 53, 46, ex1, 55, 64, "Spine")
    # 胸前面の盛り上がりプレート＋金縁＋中央金十字（Torso Armor Detail！）
    c.fine_box(40, 38, 50, 56, 42, 62, "Spine", M_STEEL, bias=0.12)
    c.carve_fine(40, 38, 50, 41, 40, 62, "Spine")
    c.carve_fine(55, 38, 50, 56, 40, 62, "Spine")
    c.paint_fine(40, 38, 50, 56, 42, 51, "Spine", M_GOLD, bias=0.16)
    c.paint_fine(40, 38, 61, 56, 42, 62, "Spine", M_GOLD, bias=0.16)
    # 胸中央の立体金十字
    c.fine_box(47, 37, 52, 49, 39, 60, "Spine", M_GOLD, bias=0.22)
    c.fine_box(44, 37, 55, 52, 39, 57, "Spine", M_GOLD, bias=0.22)
    # 鉄の喉当て（ゴルジェット）＆首
    c.fine_box(43, 43, 62, 53, 53, 66, "Spine", M_STEEL)
    c.paint_fine(43, 43, 64, 53, 53, 66, "Spine", M_GOLD, bias=0.14)
    c.fine_box(45, 45, 64, 51, 51, 69, "Spine", M_SKIN)

    # 2) 深紅の重騎士マント（Cape 独立ボーン: Spine の子、背面の金縁＋大金十字紋様！）
    c.fine_box(38, 54, 56, 58, 58, 63, "Cape", M_RED, overwrite=False)  # 背中肩口で確実面接触
    for iz in range(19, 61):
        t = (61 - iz) / 42.0
        hw = 9.5 + 6.5 * t
        y0 = int(round(56.0 + 7.5 * t))
        c.fine_box(48 - hw, y0, iz, 48 + hw, y0 + 3, iz + 1, "Cape", M_RED)
        # マント両端＆裾の金ライン
        c.paint_fine(48 - hw, y0, iz, 48 - hw + 2, y0 + 3, iz + 1, "Cape", M_GOLD, bias=0.14)
        c.paint_fine(48 + hw - 2, y0, iz, 48 + hw, y0 + 3, iz + 1, "Cape", M_GOLD, bias=0.14)
        if iz in (19, 20):
            c.paint_fine(48 - hw, y0, iz, 48 + hw, y0 + 3, iz + 1, "Cape", M_GOLD, bias=0.16)
    # マント背面中央の大きな金十字紋様（参考画像 Back の見どころ！）
    for iz in range(30, 50):
        t = (61 - iz) / 42.0
        y0 = int(round(56.0 + 7.5 * t))
        c.paint_fine(47, y0, iz, 49, y0 + 3, iz + 1, "Cape", FIXED_ID["gold_l"])
        if 40 <= iz <= 42:
            c.paint_fine(43, y0, iz, 53, y0 + 3, iz + 1, "Cape", FIXED_ID["gold_l"])
        if iz in (31, 48):
            c.paint_fine(46, y0, iz, 50, y0 + 3, iz + 1, "Cape", FIXED_ID["gold_l"])

    # 3) 20° A-pose 重装両腕（3段大肩当て＋チェインメイル上腕＋銀プレート籠手＆手甲！）
    for side, sign in (("R", -1), ("L", 1)):
        up, fore, hand = f"UpperArm_{side}", f"Forearm_{side}", f"Hand_{side}"
        if sign < 0:
            c.fine_box(35, 44, 56, 41, 52, 63, "Spine", M_STEEL, overwrite=False)
        else:
            c.fine_box(55, 44, 56, 61, 52, 63, "Spine", M_STEEL, overwrite=False)

        # 迫力の 3 段銀大肩当て（金縁付き！）
        for step, (z0, z1) in enumerate(((60, 66), (57, 63), (54, 59))):
            sx = (35 - step * 3) if sign < 0 else (58 + step * 3)
            c.fine_box(sx - (1 if sign < 0 else 0), 41, z0, sx + 3 + (0 if sign < 0 else 1), 55, z1, up, M_STEEL, bias=0.10 - 0.04 * step)
            c.paint_fine(sx - (1 if sign < 0 else 0), 41, z0, sx + 3 + (0 if sign < 0 else 1), 55, z0 + 1, up, M_GOLD, bias=0.16)
        # 上腕（チェインメイル下地）
        for iz in range(48, 55):
            t = (55 - iz) / 7.0
            cx = (31.5 - 3.5 * t) if sign < 0 else (64.5 + 3.5 * t)
            c.fine_box(cx - 3.5, 43, iz, cx + 3.5, 53, iz + 1, up, M_STEEL)
        _paint_chainmail(c, 22 if sign < 0 else 60, 43, 48, 36 if sign < 0 else 74, 53, 55, up)

        # Forearm: フルプレート銀籠手＋肘金帯
        for iz in range(40, 49):
            t = (49 - iz) / 9.0
            cx = (28.0 - 3.0 * t) if sign < 0 else (68.0 + 3.0 * t)
            c.fine_box(cx - 3.4, 42, iz, cx + 3.4, 53, iz + 1, fore, M_STEEL)
            if iz in (41, 47):
                c.paint_fine(cx - 3.4, 42, iz, cx + 3.4, 53, iz + 1, fore, M_GOLD, bias=0.15)

        # Hand: 重装甲ガントレット（暗鉄指＋銀手甲＋金ナックル！）
        for iz in range(35, 40):
            t = (40 - iz) / 5.0
            cx = (25.0 - 1.2 * t) if sign < 0 else (71.0 + 1.2 * t)
            c.fine_box(cx - 3.0, 43, iz, cx + 3.0, 51, iz + 1, hand, M_STEEL if iz >= 37 else M_DARK)
        hx = 23.5 if sign < 0 else 72.5
        c.fine_box(hx - 2.5, 43, 34, hx + 2.5, 50, 37, hand, M_DARK)
        c.paint_fine(hx - 2.5, 43, 37, hx + 2.5, 50, 38, hand, M_GOLD, bias=0.16)


def _sculpt_shield_and_greatsword(c: BlockCanvas):
    """左手カイト大盾（Offhand_L: 銀枠＋金縁＋深紅地＋大金十字）＋右手大剣（Weapon_R）。"""
    # 1) Offhand_L: 左手 (72.5, 46, 38) に装備するカイト大盾（外側 +X を向いて腕側面へ構え、Guard で正面へ回す！）
    sx, sy, sz = 75.5, 45.5, 40.0
    # 左手と繋ぐ裏ハンドル（Hand_L と確実面接触）
    c.fine_box(71, 44, 36, 76, 48, 40, "Offhand_L", M_BROWN, overwrite=False)
    # 盾本体（X 厚 4 vox: 75..79, Y 幅 18 vox: 36..54, Z 高 26 vox: 25..51, 下がカイト型にテーパー！）
    for iz in range(25, 51):
        if iz >= 35:
            hy = 9
        else:
            hy = max(2, int(round(9.0 * (iz - 24) / 11.0)))
        c.fine_box(75, 45 - hy, iz, 79, 46 + hy, iz + 1, "Offhand_L", M_STEEL)
        # 盾前面（+X 外側面 x=77..79）を深紅＆金縁へ！
        if hy >= 4 and 28 <= iz <= 48:
            c.paint_fine(77, 45 - hy + 2, iz, 79, 46 + hy - 2, iz + 1, "Offhand_L", M_GOLD, bias=0.14)
        if hy >= 5 and 30 <= iz <= 46:
            c.paint_fine(78, 45 - hy + 3, iz, 79, 46 + hy - 3, iz + 1, "Offhand_L", M_RED)
    # 盾正面の立体金十字紋様（Heavy Shield Detail！）
    c.fine_box(78, 44, 31, 80, 47, 46, "Offhand_L", M_GOLD, bias=0.22)
    c.fine_box(78, 40, 39, 80, 51, 42, "Offhand_L", M_GOLD, bias=0.22)

    # 2) Weapon_R: 右手掌前縁 (23.5, 42.0, 37.5) の重厚なブロード大剣（Hand_R と完全面接触＋分断ゼロ！）
    hx, hy, hz = 23.5, 42.0, 37.5
    axis = np.array([0.0, -0.30, 0.954], dtype=np.float32)
    axis /= np.linalg.norm(axis)
    pommel = np.array([hx, hy, hz]) - axis * 9.0
    guard = np.array([hx, hy, hz]) + axis * 6.5
    tip = guard + axis * 40.0

    # 深紅革巻き柄＋銀金ポンメル
    c.fine_box(hx - 2, hy - 1, hz - 2, hx + 2, hy + 2, hz + 2, "Weapon_R", M_RED, overwrite=False)
    c.fine_segment(pommel, guard, 1.8, "Weapon_R", M_RED, overwrite=False)
    c.fine_segment(pommel - axis * 2.0, pommel + axis * 1.0, 2.6, "Weapon_R", M_STEEL)
    # 幅広の重厚金クロスガード（X 方向へしっかり広がる！）
    c.fine_segment(guard - np.array([6.5, 0, 0]), guard + np.array([6.5, 0, 0]), 2.1, "Weapon_R", M_GOLD)
    c.fine_segment(guard - axis * 1.0, guard + axis * 1.5, 2.6, "Weapon_R", M_GOLD)
    # 幅広銀大剣ブレード（中央が厚く先端で尖る 3 本構成でフラット幅広刃を再現！）
    c.fine_segment(guard + axis * 1.5, tip, 1.85, "Weapon_R", M_STEEL)
    c.fine_segment(guard + axis * 2.0 - np.array([1.8, 0, 0]), tip - axis * 7.0 - np.array([1.2, 0, 0]), 1.35, "Weapon_R", M_STEEL)
    c.fine_segment(guard + axis * 2.0 + np.array([1.8, 0, 0]), tip - axis * 7.0 + np.array([1.2, 0, 0]), 1.35, "Weapon_R", M_STEEL)
    # 刃中央の明るい銀ハイライト（フラー）
    c.fine_segment(guard + axis * 5.0, tip - axis * 2.0, 1.0, "Weapon_R", FIXED_ID["steel_l"])


def _sculpt_head_visor_helmet_and_plume(c: BlockCanvas):
    """2-vox 面取り顔＋茶髪前髪＋縦スリット銀アーメット兜＆金耳鋲＋深紅羽根飾り（Plume）！"""
    sculpt_base_head(c, skin_mat=M_SKIN, skin_shadow_id=FIXED_ID["skin_d"])
    paint_chibi_eyes(c, dark_id=FIXED_ID["eye_dark"], iris_id=FIXED_ID["eye_brown"], white_id=FIXED_ID["eye_white"])

    # 兜の下から覗く暗茶のギザギザ前髪＆もみあげ
    c.fine_box(32, 36, 79, 64, 41, 86, "Head", M_HAIR)
    c.fine_box(45, 35, 75, 50, 39, 82, "Head", M_HAIR, bias=0.04)
    c.fine_box(38, 36, 78, 43, 39, 82, "Head", M_HAIR)
    c.fine_box(53, 36, 78, 58, 39, 82, "Head", M_HAIR)
    c.fine_box(31, 39, 71, 36, 45, 81, "Head", M_HAIR, bias=-0.06)
    c.fine_box(60, 39, 71, 65, 45, 81, "Head", M_HAIR, bias=-0.06)

    # 1) 銀プレート兜本体（頭頂・側頭部・後頭部・頬当てを重厚に覆う！）
    c.fine_box(29, 40, 81, 67, 63, 94, "Head", M_STEEL)
    for cx0, cx1 in ((29, 31), (65, 67)):
        c.carve_fine(cx0, 40, 81, cx1, 42, 94, "Head")
        c.carve_fine(cx0, 61, 81, cx1, 63, 94, "Head")
    # 兜ドーム頂部（ステップ面取り）
    c.chamfer_block(15.5, 20, 47, 32.5, 31, 48.5, "Head", M_STEEL, chamfer_xy=1, bias=0.14)
    c.chamfer_block(17.5, 21, 48.5, 30.5, 30, 50, "Head", M_STEEL, chamfer_xy=1, bias=0.22)
    # 頬当て＆後頭部ネックガード
    c.fine_box(29, 46, 70, 34, 62, 82, "Head", M_STEEL)
    c.fine_box(62, 46, 70, 67, 62, 82, "Head", M_STEEL)
    c.fine_box(33, 55, 68, 63, 64, 83, "Head", M_STEEL)
    c.paint_fine(29, 46, 70, 67, 64, 72, "Head", M_GOLD, bias=0.14)

    # 2) 跳ね上げた角張った銀バイザー＋5 本の縦暗スリット（参考画像 Front/Left の顔！）
    c.fine_box(32, 33, 83, 64, 41, 91, "Head", M_STEEL, bias=0.10)
    c.fine_box(35, 31, 85, 61, 35, 93, "Head", M_STEEL, bias=0.18)
    c.fine_box(39, 32, 91, 57, 38, 96, "Head", M_STEEL, bias=0.22)
    # バイザー前面の 5 本の縦換気スリット（1 vox 精密ディテール！）
    for vx in (38, 43, 47, 52, 57):
        c.paint_fine(vx, 31, 85, vx + 1, 33, 92, "Head", FIXED_ID["dark_d"])
    # バイザー左右の四角い金ヒンジ（耳鋲、参考画像 Front/Left/Right の象徴！）
    for ex0 in (27, 64):
        c.fine_box(ex0, 44, 76, ex0 + 5, 51, 83, "Head", M_GOLD, bias=0.18)
        c.fine_box(ex0 + (0 if ex0 < 48 else 2), 46, 78, ex0 + (3 if ex0 < 48 else 5), 49, 81, "Head", M_STEEL)

    # 3) 兜頂部から後方へ豪快に流れる深紅の馬毛羽根飾り（Plume 独立ボーン: Head の子！）
    c.fine_box(43, 48, 97, 53, 62, 102, "Plume", M_RED, bias=0.14, overwrite=False)  # 兜頂部と確実面接触
    c.fine_box(42, 46, 101, 54, 65, 111, "Plume", M_RED, bias=0.18)
    c.fine_box(44, 48, 111, 52, 62, 115, "Plume", M_RED, bias=0.26)
    # 後方へ波打って垂れる羽根房 (z=70..108, y=62..78)
    c.fine_box(41, 62, 86, 55, 76, 108, "Plume", M_RED)
    c.fine_box(43, 66, 76, 53, 78, 90, "Plume", M_RED, bias=-0.06)
    c.fine_box(45, 68, 68, 51, 76, 78, "Plume", M_RED, bias=-0.14)
    # 羽根付け根の金クレスト留め
    c.fine_box(44, 46, 98, 52, 50, 102, "Plume", M_GOLD, bias=0.20)


def build_heavy_knight_parts(palette_index: dict = INDEX) -> dict[str, np.ndarray]:
    c = BlockCanvas(part_names=PART_NAMES, shape=SHAPE)
    _sculpt_greaves_and_legs(c)
    _sculpt_pelvis_tassets_and_tabard(c)
    _sculpt_spine_plate_cape_and_arms(c)
    _sculpt_shield_and_greatsword(c)
    _sculpt_head_visor_helmet_and_plume(c)
    c.enforce_clean_components()
    colors = paint_shaded_colors(c, palette_index, RAMPS, FIXED_ID)
    return {name: np.where(c.owner == c.part_id[name], colors, 0) for name in PART_NAMES}


def build_heavy_knight(palette_index: dict = INDEX) -> np.ndarray:
    parts = build_heavy_knight_parts(palette_index)
    merged = np.zeros(SHAPE, dtype=np.uint8)
    for g in parts.values():
        m = g > 0
        merged[m] = g[m]
    return merged
