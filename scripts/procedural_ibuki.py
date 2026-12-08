"""01_IBUKI | DEMON PRINCESS (ONI)（鬼姫イブキ＋大戦斧「紅月」）の3頭身面取りブロック造形。

`humanoid_base3h`（feminine 体格）を土台に、
・象牙ピンク→真紅の双鬼角＋尖り鬼耳＋ジト目（半目真紅瞳）
・漆黒の姫カット前髪＆内側に真紅インナーカラーが覗くロング黒髪（LongHair 独立ボーン）
・金菱紋＆チャイナ襟のノースリーブ真紅チュニック＋茶革肩ハーネス
・前腕＆脛の真紅鬼紋タトゥー＋スタッズ付き茶革リストカフ＋黒指抜きグローブ
・黒ショートパンツ＋金縁＆金刺繍の真紅前後エプロン＋太茶革ベルト＆左腰ポーチ
・編み上げ茶革ロングコンバットブーツ
・紅黒金の双刃大戦斧「紅月（BENITSUKI）」（真紅の三日月大刃＋金装飾ソケット＋真紅の穂先＆房飾り, Weapon_R）
を構築する。
"""

from __future__ import annotations

import numpy as np

if __package__:
    from .humanoid_base3h import (
        BASE_PART_NAMES,
        BlockCanvas,
        S,
        TILE_VOX,
        paint_shaded_colors,
        sculpt_base_head,
    )
else:
    from humanoid_base3h import (
        BASE_PART_NAMES,
        BlockCanvas,
        S,
        TILE_VOX,
        paint_shaded_colors,
        sculpt_base_head,
    )


SHAPE = (96, 96, 124)  # 高い双鬼角（z<=119）を余裕を持って収める

PALETTE = {
    # Jet Charcoal-Black (Hime-Cut Hair / Shorts / Gloves — #120A16 輪郭線とは別色)
    "black_s":     (26, 26, 34),
    "black_d":     (40, 42, 52),
    "black_m":     (58, 62, 76),
    "black_l":     (84, 90, 108),
    # Oni Crimson (Inner Hair / Horns / Tunic / Apron / Tattoos / Benitsuki Edge & Tassel)
    "crimson_s":   (102, 20, 34),
    "crimson_d":   (154, 30, 48),
    "crimson_m":   (208, 48, 66),
    "crimson_l":   (246, 94, 106),
    # Horn Base (Ivory-Peach Gradient Root)
    "horn_d":      (218, 170, 162),
    "horn_m":      (246, 206, 196),
    "horn_l":      (255, 228, 218),
    # Peach Skin + Cheek Blush
    "skin_d":      (222, 174, 150),
    "skin_m":      (250, 216, 192),
    "skin_l":      (255, 234, 216),
    "blush":       (244, 172, 168),
    # Sacred Oni Gold (Brooch / Collar / Apron Trim / Buckle / Benitsuki Ornate Socket)
    "gold_d":      (168, 128, 60),
    "gold_m":      (222, 182, 94),
    "gold_l":      (250, 222, 140),
    # Warm Leather Brown (Harness / Belt / Pouch / Wrist Cuffs / Lace-up Boots)
    "brown_s":     (54, 38, 32),
    "brown_d":     (82, 58, 48),
    "brown_m":     (118, 86, 70),
    "brown_l":     (154, 118, 96),
    # Dark Iron Steel (Benitsuki Blade Core & Counter-Blade)
    "steel_d":     (48, 52, 64),
    "steel_m":     (86, 92, 108),
    "steel_l":     (138, 146, 166),
    # Jitome Crimson Eyes
    "eye_dark":    (40, 18, 24),
    "eye_crimson": (196, 44, 62),
    "eye_bright":  (248, 128, 138),
    "eye_white":   (250, 246, 246),
}
INDEX = {name: i for i, name in enumerate(PALETTE, 1)}

M_BLACK, M_CRIMSON, M_HORN, M_SKIN, M_GOLD, M_BROWN, M_STEEL = 1, 2, 3, 4, 5, 6, 7

M_FIXED_BASE = 20
FIXED_NAMES = (
    "eye_dark", "eye_crimson", "eye_bright", "eye_white",
    "skin_d", "blush", "crimson_m", "crimson_l", "gold_m", "gold_l",
    "brown_s", "steel_l", "horn_m",
)
FIXED_ID = {name: M_FIXED_BASE + i for i, name in enumerate(FIXED_NAMES)}

RAMPS = {
    M_BLACK:   ((-0.34, -0.02, 0.42), ("black_s", "black_d", "black_m", "black_l")),
    M_CRIMSON: ((-0.34, -0.04, 0.36), ("crimson_s", "crimson_d", "crimson_m", "crimson_l")),
    M_HORN:    ((-0.24, 0.30),        ("horn_d", "horn_m", "horn_l")),
    M_SKIN:    ((-0.36, 0.42),        ("skin_d", "skin_m", "skin_l")),
    M_GOLD:    ((-0.22, 0.30),        ("gold_d", "gold_m", "gold_l")),
    M_BROWN:   ((-0.32, -0.04, 0.36), ("brown_s", "brown_d", "brown_m", "brown_l")),
    M_STEEL:   ((-0.24, 0.28),        ("steel_d", "steel_m", "steel_l")),
}

PART_NAMES = BASE_PART_NAMES + ("LongHair", "Weapon_R")


def _sculpt_legs(c: BlockCanvas):
    """編み上げ茶革ロングブーツ＋脛の真紅鬼紋タトゥー＋素足太もも＋黒ショートパンツ。"""
    for side, cx in (("R", 20), ("L", 28)):
        foot, shin, thigh = f"Foot_{side}", f"Shin_{side}", f"Thigh_{side}"
        sx = cx * S  # R=40, L=56
        # 厚底ダークソール＋編み上げ茶ブーツ下部（z=0..9）
        c.block(cx - 2.5, 19.5, 0, cx + 2.5, 27.5, 1.5, foot, M_BLACK, bias=-0.22)
        c.block(cx - 2.0, 20.5, 1.5, cx + 2.0, 27.0, 4.5, foot, M_BROWN)
        c.block(cx - 2.0, 19.5, 1.5, cx + 2.0, 21.5, 2.5, foot, M_BROWN, bias=0.06)
        # 前面の編み上げダークシューレース
        c.paint_fine(sx - 2, 41, 4, sx + 2, 42, 9, foot, FIXED_ID["brown_s"])

        # 脛ブーツ上部（z=9..18: 折り返しカフ＋金バックル＋編み上げ）
        c.fine_box(sx - 4, 42, 9, sx + 4, 54, 17, shin, M_BROWN)
        c.fine_box(sx - 5, 41, 14, sx + 5, 55, 18, shin, M_BROWN, bias=0.06, overwrite=False)
        for lz in (10, 12, 14, 16):
            c.paint_fine(sx - 2, 41, lz, sx + 2, 43, lz + 1, shin, FIXED_ID["brown_s"])
        # ブーツ外側の小さな金バックル
        bx = sx - 5 if side == "R" else sx + 4
        c.paint_fine(bx, 45, 15, bx + 1, 49, 17, shin, FIXED_ID["gold_m"])

        # 素肌脛（z=18..24）＋ブーツ直上に燃える真紅の鬼紋タトゥー！
        c.fine_box(sx - 3, 44, 18, sx + 3, 52, 24, shin, M_SKIN)
        c.paint_fine(sx - 3, 44, 18, sx + 3, 46, 20, shin, FIXED_ID["crimson_m"])
        tx = sx - 3 if side == "R" else sx + 1
        c.paint_fine(tx, 44, 20, tx + 2, 47, 22, shin, FIXED_ID["crimson_m"])

        # 素肌太もも（z=24..34）＋黒ホットパンツ（z=33..38）
        c.fine_box(sx - 3, 44, 24, sx + 3, 52, 34, thigh, M_SKIN)
        c.fine_box(sx - 4, 43, 33, sx + 4, 53, 38, thigh, M_BLACK)


def _sculpt_pelvis_shorts_apron_belt_and_pouch(c: BlockCanvas):
    """黒ショートパンツ＋金縁＆金紋の真紅前後エプロン＋太茶革スタッズベルト＋左腰革ポーチ。"""
    # 黒ホットパンツ腰部（z=34..45）
    c.fine_box(37, 42, 34, 59, 54, 45, "Pelvis", M_BLACK)
    for cx0, cx1 in ((37, 38), (58, 59)):
        c.carve_fine(cx0, 42, 34, cx1, 43, 45, "Pelvis")
        c.carve_fine(cx0, 53, 34, cx1, 54, 45, "Pelvis")
    # サイドのショートパンツ裾めくれ（z=32..36）
    c.fine_box(36, 43, 32, 40, 53, 36, "Pelvis", M_BLACK, overwrite=False)
    c.fine_box(56, 43, 32, 60, 53, 36, "Pelvis", M_BLACK, overwrite=False)

    # 真紅の前後タバーエプロン（前面＆背面 z=25..42: ワイドな金縁＋金菱・唐草模様！）
    for iz in range(25, 42):
        t = (42 - iz) / 17.0
        hw = int(round(6.2 + 2.4 * t))
        yf = int(round(41 - 2.2 * t))
        yb = int(round(55 + 2.0 * t))
        # 前面エプロン
        c.fine_box(48 - hw, yf, iz, 48 + hw, yf + 3, iz + 1, "Pelvis", M_CRIMSON)
        c.paint_fine(48 - hw, yf, iz, 48 - hw + 1, yf + 3, iz + 1, "Pelvis", M_GOLD, bias=0.14)
        c.paint_fine(48 + hw - 1, yf, iz, 48 + hw, yf + 3, iz + 1, "Pelvis", M_GOLD, bias=0.14)
        if iz in (25, 26):
            c.paint_fine(48 - hw, yf, iz, 48 + hw, yf + 3, iz + 1, "Pelvis", M_GOLD, bias=0.18)
        # 背面エプロン
        c.fine_box(48 - hw, yb - 3, iz, 48 + hw, yb, iz + 1, "Pelvis", M_CRIMSON)
        c.paint_fine(48 - hw, yb - 3, iz, 48 - hw + 1, yb, iz + 1, "Pelvis", M_GOLD, bias=0.14)
        c.paint_fine(48 + hw - 1, yb - 3, iz, 48 + hw, yb, iz + 1, "Pelvis", M_GOLD, bias=0.14)
        if iz in (25, 26):
            c.paint_fine(48 - hw, yb - 3, iz, 48 + hw, yb, iz + 1, "Pelvis", M_GOLD, bias=0.18)

    # 前面エプロン下部の金菱＆唐草刺繍（STANDING 再現！）
    c.paint_fine(47, 38, 28, 49, 41, 34, "Pelvis", FIXED_ID["gold_l"])
    c.paint_fine(45, 38, 30, 51, 41, 32, "Pelvis", FIXED_ID["gold_l"])
    c.paint_fine(42, 38, 27, 45, 41, 29, "Pelvis", FIXED_ID["gold_m"])
    c.paint_fine(51, 38, 27, 54, 41, 29, "Pelvis", FIXED_ID["gold_m"])
    # 背面金菱
    c.paint_fine(47, 55, 28, 49, 58, 34, "Pelvis", FIXED_ID["gold_l"])
    c.paint_fine(45, 55, 30, 51, 58, 32, "Pelvis", FIXED_ID["gold_l"])

    # 太めの茶革スタッズベルト（z=41..46）＋四角金バックル＋金鋲
    c.fine_box(36, 40, 41, 60, 56, 46, "Pelvis", M_BROWN, bias=-0.06)
    c.fine_box(45, 38, 41, 51, 41, 46, "Pelvis", M_GOLD, bias=0.16)
    c.fine_box(47, 38, 42, 49, 40, 45, "Pelvis", M_BROWN)
    for sx in (39, 42, 54, 57):
        c.paint_fine(sx, 40, 43, sx + 1, 41, 44, "Pelvis", FIXED_ID["gold_l"])
    # 左腰（+X 側）の茶革ベルトポーチ
    c.fine_box(57, 41, 31, 64, 51, 41, "Pelvis", M_BROWN)
    c.paint_fine(57, 41, 38, 64, 51, 41, "Pelvis", M_BROWN, bias=0.14)
    c.fine_box(63, 45, 35, 65, 47, 38, "Pelvis", M_GOLD, bias=0.18)


def _sculpt_spine_tunic_harness_and_arms(c: BlockCanvas):
    """ノースリーブ真紅チャイナチュニック＋金菱胸飾＋茶革肩ハーネス＋鬼紋素肌腕＋スタッズカフ＋黒指抜き手袋。"""
    # スリムな feminine 真紅ノースリーブ胴体（z=45..63）
    c.fine_box(40, 44, 45, 56, 52, 51, "Spine", M_CRIMSON)
    c.fine_box(39, 42, 51, 57, 53, 63, "Spine", M_CRIMSON)
    for ex0, ex1 in ((39, 40), (56, 57)):
        c.carve_fine(ex0, 42, 51, ex1, 43, 63, "Spine")
        c.carve_fine(ex0, 52, 51, ex1, 53, 63, "Spine")
    # 控えめで綺麗な胸カーブ
    c.fine_box(41, 39, 52, 55, 43, 59, "Spine", M_CRIMSON, bias=0.06)
    c.carve_fine(41, 39, 52, 42, 40, 59, "Spine")
    c.carve_fine(54, 39, 52, 55, 40, 59, "Spine")
    c.fine_box(42, 38, 53, 54, 40, 57, "Spine", M_CRIMSON, bias=0.10)

    # 黒＆金縁チャイナハイカラー（z=61..66）
    c.fine_box(43, 42, 62, 53, 53, 66, "Spine", M_BLACK)
    c.paint_fine(43, 42, 62, 53, 53, 63, "Spine", M_GOLD, bias=0.16)
    c.paint_fine(43, 42, 65, 53, 53, 66, "Spine", M_GOLD, bias=0.18)
    # 胸元の象徴的な金菱ブローチ＆V字金ライン（STANDING 再現！）
    c.fine_box(47, 37, 57, 49, 40, 62, "Spine", M_GOLD, bias=0.22)
    c.fine_box(45, 37, 58, 51, 40, 61, "Spine", M_GOLD, bias=0.22)
    c.paint_fine(42, 38, 58, 46, 41, 60, "Spine", FIXED_ID["gold_l"])
    c.paint_fine(50, 38, 58, 54, 41, 60, "Spine", FIXED_ID["gold_l"])
    c.paint_fine(47, 38, 55, 49, 40, 57, "Spine", FIXED_ID["gold_l"])
    # 左右の茶革肩ハーネスストラップ（前後＋肩上面！）
    for hx in (40, 54):
        c.fine_box(hx, 40, 57, hx + 2, 42, 63, "Spine", M_BROWN)
        c.fine_box(hx, 41, 62, hx + 2, 55, 64, "Spine", M_BROWN)
        c.fine_box(hx, 52, 55, hx + 2, 55, 63, "Spine", M_BROWN)
        c.paint_fine(hx, 40, 59, hx + 2, 41, 60, "Spine", FIXED_ID["gold_m"])
    # 首
    c.fine_box(45, 45, 65, 51, 51, 70, "Spine", M_SKIN)

    # 20° A-pose 素肌腕＋真紅鬼紋タトゥー＋スタッズ付き茶革リストカフ＋黒指抜きグローブ！
    for side, sign in (("R", -1), ("L", 1)):
        up, fore, hand = f"UpperArm_{side}", f"Forearm_{side}", f"Hand_{side}"
        if sign < 0:
            c.fine_box(36, 44, 56, 41, 52, 62, "Spine", M_SKIN, overwrite=False)
        else:
            c.fine_box(55, 44, 56, 60, 52, 62, "Spine", M_SKIN, overwrite=False)
        # 素肌の上腕（ノースリーブ！）
        for iz in range(48, 62):
            t = max(0.0, (56 - iz) / 8.0)
            cx = (33.5 - 5.5 * t) if sign < 0 else (62.5 + 5.5 * t)
            if iz >= 57:
                cx = (36.5 - (62 - iz) * 0.6) if sign < 0 else (59.5 + (62 - iz) * 0.6)
            c.fine_box(cx - 2.6, 44, iz, cx + 2.6, 51, iz + 1, up, M_SKIN)
        # 前腕: 上部は素肌＋真紅の炎状鬼紋タトゥー、手首は太いスタッズ付き茶革リストカフ！
        for iz in range(40, 49):
            t = (49 - iz) / 9.0
            cx = (28.0 - 3.0 * t) if sign < 0 else (68.0 + 3.0 * t)
            if iz >= 45:
                c.fine_box(cx - 2.4, 44, iz, cx + 2.4, 50, iz + 1, fore, M_SKIN)
                # 燃える真紅の鬼紋タトゥー（前面＆外側！）
                if iz in (45, 46, 47):
                    c.paint_fine(cx - 2.4, 44, iz, cx + 2.4, 46, iz + 1, fore, FIXED_ID["crimson_m"])
            else:
                # スタッズ付き茶革リストカフ（z=40..44）
                c.fine_box(cx - 3.1, 43, iz, cx + 3.1, 51, iz + 1, fore, M_BROWN)
                if iz == 42:
                    c.paint_fine(cx - 3.1, 43, iz, cx - 2.0, 45, iz + 1, fore, FIXED_ID["gold_l"])
                    c.paint_fine(cx + 2.0, 43, iz, cx + 3.1, 45, iz + 1, fore, FIXED_ID["gold_l"])
                    c.paint_fine(cx - 0.5, 43, iz, cx + 1.0, 44, iz + 1, fore, FIXED_ID["gold_l"])
        # 手: 黒指抜きグローブ＋肌色の指先！
        hx = 23.5 if sign < 0 else 72.5
        c.fine_box(hx - 2.4, 44, 36, hx + 2.4, 50, 40, hand, M_BLACK)
        c.fine_box(hx - 2.0, 44, 34, hx + 2.0, 49, 37, hand, M_SKIN)
        tx0 = hx + 1.4 if sign < 0 else hx - 3.0
        c.fine_box(tx0, 43, 35, tx0 + 2, 46, 38, hand, M_SKIN)


def _sculpt_benitsuki_axe(c: BlockCanvas):
    """鬼姫の象徴・双刃大戦斧「紅月（BENITSUKI）」（Weapon_R）！

    ・黒鉄＆茶革巻きの長柄＋金リング＋柄尻に揺れる真紅の房飾り（Tassel）
    ・豪華な金枠＆真紅象嵌の中央ソケットブロック
    ・前方（-Y）に巨大な黒鉄コア＋鮮烈な真紅の三日月大刃！
    ・後方（+Y）に鋭利な黒鉄＆真紅象嵌のカウンター三日月刃！
    ・頂点に突き立つ真紅の槍状フィニアル穂先！
    """
    hx, hy, hz = 23.5, 42.5, 37.5
    axis = np.array([0.0, -0.22, 0.975], dtype=np.float32)
    axis /= np.linalg.norm(axis)
    blade_fwd = np.array([0.0, -0.975, -0.22], dtype=np.float32)
    blade_fwd /= np.linalg.norm(blade_fwd)

    p_bot = np.array([hx, hy, hz]) - axis * 24.0
    p_top = np.array([hx, hy, hz]) + axis * 30.0
    # 1) 手のひら前面アンカー（Hand_R で分断されない確実面接触！）
    c.fine_box(hx - 2, hy - 1, hz - 2, hx + 2, hy + 2, hz + 2, "Weapon_R", M_BROWN, overwrite=False)
    # 2) 黒鉄＆茶革巻き長柄＋金飾り輪
    c.fine_segment(p_bot, p_top, 1.55, "Weapon_R", M_STEEL, overwrite=False)
    c.fine_segment(np.array([hx, hy, hz]) - axis * 12.0, np.array([hx, hy, hz]) + axis * 6.0, 1.75, "Weapon_R", M_BROWN, overwrite=False)
    for dist in (-23.0, -12.5, 6.5, 19.0):
        rp = np.array([hx, hy, hz]) + axis * dist
        c.fine_segment(rp - axis * 1.2, rp + axis * 1.2, 2.25, "Weapon_R", M_GOLD)

    # 3) 柄尻の金リング＆真紅の房飾り（Crimson Silk Tassel！）
    t_top = p_bot - axis * 2.0
    c.fine_segment(t_top, t_top - axis * 3.0, 2.2, "Weapon_R", M_GOLD)
    c.fine_segment(t_top - axis * 3.0, t_top - axis * 9.5, 2.35, "Weapon_R", M_CRIMSON)
    c.fine_segment(t_top - axis * 9.5, t_top - axis * 12.0, 1.45, "Weapon_R", FIXED_ID["crimson_l"])

    # 4) 豪華な金枠＆真紅象嵌の中央ソケットブロック
    head_c = p_top - axis * 3.5
    for dz in range(-6, 7):
        for dy in range(-4, 5):
            pt = head_c + axis * dz + blade_fwd * dy
            is_frame = abs(dz) >= 5 or abs(dy) >= 3 or (abs(dz) <= 1 and abs(dy) <= 1)
            mat = M_GOLD if is_frame else M_CRIMSON
            c.fine_box(pt[0] - 2.6, pt[1] - 0.9, pt[2] - 0.9, pt[0] + 2.6, pt[1] + 0.9, pt[2] + 0.9, "Weapon_R", mat)

    # 5) 前方（+blade_fwd）の巨大三日月メイン刃（黒鉄コア＋鮮烈な真紅の刃縁！）
    for k in range(3, 14):
        span = 4.0 + (k - 2) * 1.15
        if k >= 12:
            span -= (k - 11) * 1.4
        pt_mid = head_c + blade_fwd * k
        # 刃厚は刃先へ向かってシャープに薄く
        thick = 2.0 if k < 8 else (1.4 if k < 11 else 0.95)
        for s_off in np.linspace(-span, span, int(span * 2.4) + 1):
            # 三日月カーブ（外端ほど少し前に張り出す）
            curve = 0.06 * (s_off * s_off) / max(1.0, span)
            pt = pt_mid + axis * s_off - blade_fwd * curve
            is_edge = (k >= 11) or (abs(s_off) > span - 1.7 and k >= 8)
            is_gold_trim = (k in (4, 5) and abs(s_off) < span * 0.72)
            mat = M_CRIMSON if is_edge else (M_GOLD if is_gold_trim else M_BLACK)
            bias = 0.22 if is_edge else (0.14 if is_gold_trim else -0.04)
            c.fine_box(pt[0] - thick, pt[1] - 0.85, pt[2] - 0.85, pt[0] + thick, pt[1] + 0.85, pt[2] + 0.85, "Weapon_R", mat, bias=bias)

    # 6) 後方（-blade_fwd）の黒鉄＆真紅象嵌カウンター三日月刃（双刃バランス！）
    for k in range(3, 12):
        span = 3.6 + (k - 2) * 1.0
        if k >= 10:
            span -= (k - 9) * 1.3
        pt_mid = head_c - blade_fwd * k
        thick = 1.85 if k < 7 else (1.3 if k < 10 else 0.9)
        for s_off in np.linspace(-span, span, int(span * 2.4) + 1):
            curve = 0.05 * (s_off * s_off) / max(1.0, span)
            pt = pt_mid + axis * s_off + blade_fwd * curve
            is_edge = (k >= 10) or (abs(s_off) > span - 1.5 and k >= 7)
            is_inlay = (5 <= k <= 8 and abs(s_off) < span * 0.58)
            mat = M_STEEL if is_edge else (M_CRIMSON if is_inlay else M_BLACK)
            bias = 0.22 if is_edge else (0.08 if is_inlay else -0.06)
            c.fine_box(pt[0] - thick, pt[1] - 0.85, pt[2] - 0.85, pt[0] + thick, pt[1] + 0.85, pt[2] + 0.85, "Weapon_R", mat, bias=bias)

    # 7) 頂点の真紅＆金の槍状フィニアル穂先（Benitsuki Top Spike!）
    sp0 = head_c + axis * 6.5
    sp1 = head_c + axis * 15.5
    c.fine_segment(sp0, sp0 + axis * 2.5, 2.3, "Weapon_R", M_GOLD)
    c.fine_segment(sp0 + axis * 2.0, sp1 - axis * 3.0, 2.0, "Weapon_R", M_CRIMSON)
    c.fine_segment(sp1 - axis * 3.5, sp1, 1.05, "Weapon_R", FIXED_ID["crimson_l"])


def _sculpt_head_jitome_horns_and_hime_hair(c: BlockCanvas):
    """2-vox 面取り顔＋ジト目真紅瞳＋尖り鬼耳＋象牙→真紅の双鬼角＋黒×真紅インナー姫カットロング！"""
    sculpt_base_head(c, skin_mat=M_SKIN, skin_shadow_id=FIXED_ID["skin_d"])

    # 1) イブキ象徴の半目ジト目（真紅瞳＋フラットな上瞼＋ほんのり頬チーク！）
    for side, (x0, x1) in (("R", (37, 43)), ("L", (53, 59))):
        # ジト目のクールなフラット上まつ毛（z=75..77 — 通常より1 vox 低く涼しげ！）
        c.paint_fine(x0, 39, 75, x1, 41, 77, "Head", FIXED_ID["eye_dark"])
        edge_x = x0 - 1 if side == "R" else x1
        c.paint_fine(edge_x, 39, 75, edge_x + 1, 42, 77, "Head", FIXED_ID["eye_dark"])
        if side == "R":
            ix0, ix1, wx0, wx1, hlx = x0 + 2, x1, x0, x0 + 2, x0 + 2
        else:
            ix0, ix1, wx0, wx1, hlx = x0, x1 - 2, x1 - 2, x1, x1 - 3
        # 真紅の瞳孔＆下部ハイライト＋白目
        c.paint_fine(ix0, 39, 74, ix1, 41, 75, "Head", FIXED_ID["eye_dark"])
        c.paint_fine(ix0, 39, 72, ix1, 41, 74, "Head", FIXED_ID["eye_crimson"])
        c.paint_fine(hlx, 39, 72, hlx + 1, 41, 73, "Head", FIXED_ID["eye_bright"])
        c.paint_fine(wx0, 39, 72, wx1, 41, 75, "Head", FIXED_ID["eye_white"])
        side_x = x0 - 1 if side == "R" else x1
        c.paint_fine(side_x, 40, 72, side_x + 1, 42, 75, "Head", FIXED_ID["eye_white"])
        # ほんのり桃色頬チーク
        bx0 = x0 - 1 if side == "R" else x1 - 1
        c.paint_fine(bx0, 39, 70, bx0 + 2, 41, 71, "Head", FIXED_ID["blush"])

    # 2) 鋭く尖った鬼耳（Pointed Oni Ears — 横に凛々しく突き出る！）
    for sign in (-1, 1):
        base_x = 32 if sign < 0 else 64
        for step, (dz0, dz1) in enumerate(((71, 76), (72, 76), (73, 76), (74, 76), (75, 76))):
            ex = base_x + sign * step
            c.fine_box(ex, 46, dz0, ex + 1, 50, dz1, "Head", M_SKIN, bias=0.04 * step)

    # 3) 漆黒の姫カット頭殻＆ぱっつんストレート前髪（Head）
    c.fine_box(30, 38, 80, 66, 62, 92, "Head", M_BLACK)
    for cx0, cx1 in ((30, 32), (64, 66)):
        c.carve_fine(cx0, 38, 80, cx1, 40, 92, "Head")
        c.carve_fine(cx0, 60, 80, cx1, 62, 92, "Head")
    c.chamfer_block(16, 19.5, 46, 32, 30.5, 47, "Head", M_BLACK, chamfer_xy=1, bias=0.08)
    c.chamfer_block(17, 20.5, 47, 31, 29.5, 48, "Head", M_BLACK, chamfer_xy=1, bias=0.14)
    c.chamfer_block(19, 21.5, 48, 29, 28.5, 49, "Head", M_BLACK, chamfer_xy=1, bias=0.20)
    # ぱっつん一直線の姫カット前髪（z=78..92, 繊細な 1 vox 隙間2本で抜け感！）
    c.fine_box(32, 35, 78, 64, 39, 92, "Head", M_BLACK)
    c.carve_fine(44, 35, 78, 45, 38, 82, "Head")
    c.carve_fine(52, 35, 78, 53, 38, 82, "Head")
    # 頬をまっすぐ包む姫カットサイドロック（黒の外層＋内側に真紅のインナーカラーがチラリ！）
    for side, sx0, sx1 in (("R", 29, 34), ("L", 62, 67)):
        c.fine_box(sx0, 39, 64, sx1, 46, 84, "Head", M_BLACK)
        # サイドロック内側の真紅インナーライン（正面＆3/4から紅く光る！）
        ix = sx1 - 1 if side == "R" else sx0
        c.fine_box(ix, 43, 62, ix + 1, 46, 74, "Head", M_CRIMSON, bias=0.12)
        c.fine_box(sx0 + (1 if side == "R" else 0), 40, 56, sx1 - (0 if side == "R" else 1), 45, 65, "Head", M_BLACK, bias=-0.08)

    # 4) 象徴的な双鬼角（Twin Curved Oni Horns: 根元は肉厚な象牙ピンク→鮮やかな真紅→凛々しい先端, z=89..115！）
    for sign in (-1, 1):
        for iz in range(89, 116):
            t = (iz - 89) / 26.0  # 0.0 (根元) -> 1.0 (尖端)
            # 額上から外へ優雅に広がり、先端はすっと立ち上がる鬼姫カーブ
            hx = 48.0 + sign * (7.8 + 4.2 * np.sin(t * np.pi * 0.62))
            hy = 41.5 + 1.4 * t
            rad = 3.15 * (1.0 - 0.66 * (t ** 1.15))
            if t < 0.28:
                mat, bias = M_HORN, 0.14
            elif t < 0.72:
                mat, bias = M_CRIMSON, 0.20 * (1.0 - t)
            else:
                mat, bias = M_CRIMSON, -0.16
            c.fine_box(hx - rad, hy - rad, iz, hx + rad, hy + rad, iz + 1, "Head", mat, bias=bias)

    # 5) 漆黒＆真紅インナーカラーのスーパーロング後ろ髪（LongHair 独立ボーン: z=36..89！）
    # 後頭部への確実アンカー（Head と面接触）
    c.fine_box(33, 56, 74, 63, 64, 90, "LongHair", M_BLACK, overwrite=False)
    for iz in range(36, 89):
        t = (89 - iz) / 53.0
        hw = 15.2 + 2.6 * (t ** 0.9)
        y_outer = int(round(62 + 5.2 * t))
        x0, x1 = int(round(48 - hw)), int(round(48 + hw))
        # 外側＆左右外縁：ツヤのある漆黒ストレートロング（正面から見ても左右輪郭が漆黒に締まる！）
        c.fine_box(x0, y_outer - 3, iz, x1, y_outer, iz + 1, "LongHair", M_BLACK)
        c.fine_box(x0, y_outer - 5, iz, x0 + 4, y_outer - 2, iz + 1, "LongHair", M_BLACK)
        c.fine_box(x1 - 4, y_outer - 5, iz, x1, y_outer - 2, iz + 1, "LongHair", M_BLACK)
        # 内側中央（漆黒の外縁の内側）：燃える真紅インナーカラーが首〜腰横から上品にチラリ！
        if iz <= 75:
            c.fine_box(x0 + 4, y_outer - 5, iz, x1 - 4, y_outer - 3, iz + 1, "LongHair", M_CRIMSON, bias=0.12)
        # 毛先の繊細なシャギー段差
        if iz < 41:
            for gx in range(x0 + 3, x1 - 3, 6):
                c.carve_fine(gx, y_outer - 5, 36, gx + 2, y_outer + 1, 36 + (gx % 4) + 1, "LongHair")


def build_ibuki_parts(palette_index: dict = INDEX) -> dict[str, np.ndarray]:
    c = BlockCanvas(part_names=PART_NAMES, shape=SHAPE)
    _sculpt_legs(c)
    _sculpt_pelvis_shorts_apron_belt_and_pouch(c)
    _sculpt_spine_tunic_harness_and_arms(c)
    _sculpt_benitsuki_axe(c)
    _sculpt_head_jitome_horns_and_hime_hair(c)
    c.enforce_clean_components()
    colors = paint_shaded_colors(c, palette_index, RAMPS, FIXED_ID)
    return {name: np.where(c.owner == c.part_id[name], colors, 0) for name in PART_NAMES}


def build_ibuki(palette_index: dict = INDEX) -> np.ndarray:
    parts = build_ibuki_parts(palette_index)
    merged = np.zeros(SHAPE, dtype=np.uint8)
    for g in parts.values():
        m = g > 0
        merged[m] = g[m]
    return merged
