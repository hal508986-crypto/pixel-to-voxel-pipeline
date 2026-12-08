"""02_HILDE | FORMER HERO / SWORDSMAN (v3-A)（元勇者・女剣士ヒルデ）の3頭身面取りブロック造形。

`humanoid_base3h`（feminine 体格）を土台に、
・プラチナ銀髪ボブ＋頭頂アホ毛＋鮮やかな水色インナーメッシュ＋低め後れ毛テール
・澄んだ蒼瞳（アズールブルー）の落ち着いた凛々しい表情
・ティール色のフィット長袖ハイカラーチュニック＋喉元の銀枠アズール宝玉ブローチ
・温かみのあるトープ色のフード付き長旅マント（独立 Cloak ボーン）
・太茶革ベルト＋左右両腰の茶革ユーティリティポーチ＋茶革グローブ＆編み上げブーツ＋濃灰パンツ
・蒼宝玉ガード＆ティール房飾り付きの長身銀ブロードソード（Weapon_R）
を構築する。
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
    # Silver Hair & Polished Blade (Platinum Cool Silver)
    "silver_s":    (128, 138, 152),
    "silver_d":    (168, 178, 192),
    "silver_m":    (210, 218, 228),
    "silver_l":    (242, 246, 252),
    # Azure Accent (Inner Hair Streak / Hero Gem / Tassel / Eyes)
    "azure_d":     (34,  122, 168),
    "azure_m":     (68,  186, 226),
    "azure_l":     (148, 232, 250),
    # Taupe Cloak (Warm Stone-Beige Hooded Traveler's Cape)
    "taupe_s":     (118, 110,  96),
    "taupe_d":     (156, 148, 132),
    "taupe_m":     (198, 190, 172),
    "taupe_l":     (228, 222, 206),
    # Teal Tunic & Tassel (Deep Hero Teal)
    "teal_s":      (24,   74,  78),
    "teal_d":      (36,  108, 112),
    "teal_m":      (58,  150, 152),
    "teal_l":      (96,  192, 190),
    # Leather (Belt / Twin Pouches / Gloves / Lace-up Boots / Hilt Wrap)
    "brown_s":     (54,   38,  30),
    "brown_d":     (84,   58,  44),
    "brown_m":     (122,  86,  64),
    "brown_l":     (158, 116,  86),
    # Charcoal-Slate Fitted Trousers & Dark Boot Soles
    "slate_d":     (44,   48,  58),
    "slate_m":     (68,   74,  86),
    "slate_l":     (98,  106, 120),
    # Subtle Antique Brass / Silver-Gold Guard & Clasp
    "brass_d":     (142, 124,  84),
    "brass_m":     (188, 168, 118),
    "brass_l":     (228, 212, 162),
    # Fair Peach Skin
    "skin_d":      (222, 176, 152),
    "skin_m":      (250, 218, 196),
    "skin_l":      (255, 236, 218),
    # Calm Hero Azure Eyes
    "eye_dark":    (28,   48,  72),
    "eye_azure":   (56,  166, 218),
    "eye_bright":  (164, 238, 255),
    "eye_white":   (250, 250, 252),
}
INDEX = {name: i for i, name in enumerate(PALETTE, 1)}

M_SILVER, M_AZURE, M_TAUPE, M_TEAL, M_BROWN, M_SLATE, M_BRASS, M_SKIN = 1, 2, 3, 4, 5, 6, 7, 8

M_FIXED_BASE = 20
FIXED_NAMES = (
    "eye_dark", "eye_azure", "eye_bright", "eye_white",
    "skin_d", "brown_s", "azure_m", "azure_l",
    "silver_l", "silver_s", "brass_l", "teal_l",
)
FIXED_ID = {name: M_FIXED_BASE + i for i, name in enumerate(FIXED_NAMES)}

RAMPS = {
    M_SILVER: ((-0.34, -0.02, 0.42), ("silver_s", "silver_d", "silver_m", "silver_l")),
    M_AZURE:  ((-0.24, 0.30),        ("azure_d",  "azure_m",  "azure_l")),
    M_TAUPE:  ((-0.34, -0.04, 0.36), ("taupe_s",  "taupe_d",  "taupe_m",  "taupe_l")),
    M_TEAL:   ((-0.34, -0.04, 0.36), ("teal_s",   "teal_d",   "teal_m",   "teal_l")),
    M_BROWN:  ((-0.32, -0.04, 0.36), ("brown_s",  "brown_d",  "brown_m",  "brown_l")),
    M_SLATE:  ((-0.24, 0.32),        ("slate_d",  "slate_m",  "slate_l")),
    M_BRASS:  ((-0.24, 0.30),        ("brass_d",  "brass_m",  "brass_l")),
    M_SKIN:   ((-0.36, 0.42),        ("skin_d",   "skin_m",   "skin_l")),
}

PART_NAMES = BASE_PART_NAMES + ("Cloak", "Weapon_R")


def _sculpt_legs(c: BlockCanvas):
    """編み上げ茶革ロングブーツ＋スリムな濃灰パンツ（STANDING v3-A 再現）。"""
    for side, cx in (("R", 20), ("L", 28)):
        foot, shin, thigh = f"Foot_{side}", f"Shin_{side}", f"Thigh_{side}"
        sx = cx * S
        # 厚底ダークソール＋茶革ブーツ下部（z=0..9）
        c.block(cx - 2.5, 19.5, 0, cx + 2.5, 27.5, 1.5, foot, M_SLATE, bias=-0.26)
        c.block(cx - 2.0, 20.5, 1.5, cx + 2.0, 27.0, 4.5, foot, M_BROWN)
        c.block(cx - 2.0, 19.5, 1.5, cx + 2.0, 21.5, 2.5, foot, M_BROWN, bias=0.06)
        c.paint_fine(sx - 2, 41, 4, sx + 2, 42, 9, foot, FIXED_ID["brown_s"])

        # ブーツ上部（z=9..18: 編み上げ紐＋折り返しトップ）＋濃灰トラウザーズ（z=18..24）
        c.fine_box(sx - 4, 42, 9, sx + 4, 54, 17, shin, M_BROWN)
        c.fine_box(sx - 5, 41, 15, sx + 5, 55, 18, shin, M_BROWN, bias=0.06, overwrite=False)
        for lz in (10, 12, 14, 16):
            c.paint_fine(sx - 2, 41, lz, sx + 2, 43, lz + 1, shin, FIXED_ID["brown_s"])
        c.fine_box(sx - 3, 44, 18, sx + 3, 52, 24, shin, M_SLATE)

        # 太もも濃灰フィットパンツ（z=24..38）
        c.fine_box(sx - 3.5, 43, 24, sx + 3.5, 53, 38, thigh, M_SLATE)


def _sculpt_pelvis_trousers_belt_and_twin_pouches(c: BlockCanvas):
    """濃灰フィットパンツ腰部＋太茶革ベルト＆銀バックル＋左右両腰の茶革ポーチ！"""
    # 濃灰パンツ腰（z=34..43）＋ティールチュニック裾のタックイン縁（z=43..46）
    c.fine_box(37, 42, 34, 59, 54, 44, "Pelvis", M_SLATE)
    for cx0, cx1 in ((37, 38), (58, 59)):
        c.carve_fine(cx0, 42, 34, cx1, 43, 44, "Pelvis")
        c.carve_fine(cx0, 53, 34, cx1, 54, 44, "Pelvis")
    c.fine_box(38, 42, 43, 58, 54, 46, "Pelvis", M_TEAL)

    # 太めの茶革ベルト（z=40..45）＋銀四角バックル＋ベルト通し
    c.fine_box(36, 40, 40, 60, 56, 45, "Pelvis", M_BROWN, bias=-0.06)
    c.fine_box(45, 38, 40, 51, 41, 45, "Pelvis", M_SILVER, bias=0.14)
    c.fine_box(47, 38, 41, 49, 40, 44, "Pelvis", M_BROWN)
    # 左右両腰の茶革ユーティリティポーチ（STANDING 再現！右腰 x=33..39、左腰 x=57..63）
    c.fine_box(33, 41, 31, 39, 50, 41, "Pelvis", M_BROWN)
    c.paint_fine(33, 41, 38, 39, 50, 41, "Pelvis", M_BROWN, bias=0.12)
    c.fine_box(32, 44, 35, 34, 46, 38, "Pelvis", M_BRASS, bias=0.18)

    c.fine_box(57, 41, 31, 63, 50, 41, "Pelvis", M_BROWN)
    c.paint_fine(57, 41, 38, 63, 50, 41, "Pelvis", M_BROWN, bias=0.12)
    c.fine_box(62, 44, 35, 64, 46, 38, "Pelvis", M_BRASS, bias=0.18)


def _sculpt_spine_tunic_mantle_cloak_and_arms(c: BlockCanvas):
    """ティール色フィット長袖チュニック＋トープ色フードマント＆蒼宝玉留め具＋独立 Cloak＋茶革グローブ！"""
    # 1) スリムな feminine ティール色チュニック胴体（z=45..63）
    c.fine_box(40, 44, 45, 56, 52, 51, "Spine", M_TEAL)
    c.fine_box(39, 42, 51, 57, 53, 63, "Spine", M_TEAL)
    for ex0, ex1 in ((39, 40), (56, 57)):
        c.carve_fine(ex0, 42, 51, ex1, 43, 63, "Spine")
        c.carve_fine(ex0, 52, 51, ex1, 53, 63, "Spine")
    # 胸の柔らかい立体カーブ＋胸下陰影
    c.fine_box(41, 39, 52, 55, 43, 59, "Spine", M_TEAL, bias=0.06)
    c.carve_fine(41, 39, 52, 42, 40, 59, "Spine")
    c.carve_fine(54, 39, 52, 55, 40, 59, "Spine")
    c.fine_box(42, 38, 53, 54, 40, 57, "Spine", M_TEAL, bias=0.10)
    c.paint_fine(42, 39, 51, 54, 41, 52, "Spine", M_TEAL, bias=-0.26)

    # ハイカラー首元（ティール襟）＋肩を覆うトープ色フードマント襟（z=58..66）
    c.fine_box(44, 43, 62, 52, 52, 66, "Spine", M_TEAL)
    # 後ろに垂れるフードの折り重なり＆肩マント
    c.fine_box(36, 42, 59, 60, 58, 65, "Spine", M_TAUPE)
    c.fine_box(39, 54, 57, 57, 62, 66, "Spine", M_TAUPE, bias=-0.08)  # 後ろフードのふくらみ！
    # 前面胸元へ斜めに掛かるマント襟＋中央の象徴的な銀枠＆アズール宝玉ブローチ（STATUS PORTRAIT 再現！）
    c.fine_box(40, 39, 58, 56, 43, 63, "Spine", M_TAUPE, bias=0.08)
    c.fine_box(45, 37, 58, 51, 40, 63, "Spine", M_SILVER, bias=0.16)
    c.fine_box(46, 36, 59, 50, 39, 62, "Spine", M_AZURE, bias=0.18)
    c.paint_fine(47, 36, 60, 49, 38, 62, "Spine", FIXED_ID["azure_l"])
    # 首
    c.fine_box(45, 45, 65, 51, 51, 70, "Spine", M_SKIN)

    # 2) 独立ボーン Cloak（風になびく長いトープ色旅マント: z=13..63, 裾へ向かって優雅に広がる！）
    # Spine 背面フードへ確実に面接触するアンカー
    c.fine_box(38, 55, 56, 58, 63, 64, "Cloak", M_TAUPE, overwrite=False)
    for iz in range(13, 61):
        t = (61 - iz) / 48.0
        hw = 12.0 + 10.5 * (t ** 0.85)
        y_back = int(round(58 + 9.5 * t))
        x0, x1 = int(round(48 - hw)), int(round(48 + hw))
        # 背面マント（表：トープ、裏：少し暗いトープ影で厚みと立体感！）
        c.fine_box(x0, y_back - 3, iz, x1, y_back, iz + 1, "Cloak", M_TAUPE)
        c.paint_fine(x0 + 1, y_back - 3, iz, x1 - 1, y_back - 2, iz + 1, "Cloak", M_TAUPE, bias=-0.28)
        # 側面へ優雅に回り込むマント縁（肩〜腕の後方を包む。腕と干渉しないよう y>=53）
        side_y0 = int(round(53 + 2.5 * t))
        if side_y0 < y_back - 2:
            c.fine_box(x0, side_y0, iz, x0 + 3, y_back, iz + 1, "Cloak", M_TAUPE)
            c.fine_box(x1 - 3, side_y0, iz, x1, y_back, iz + 1, "Cloak", M_TAUPE)
        # 裾の繊細な切り欠き（旅マントらしい動き）
        if iz < 17:
            c.carve_fine(46, y_back - 4, 13, 50, y_back + 1, 16, "Cloak")

    # 3) 20° A-pose 腕（トープ肩マント端＋ティール長袖＋フィット茶革グローブ＆カフ！）
    for side, sign in (("R", -1), ("L", 1)):
        up, fore, hand = f"UpperArm_{side}", f"Forearm_{side}", f"Hand_{side}"
        if sign < 0:
            c.fine_box(35, 44, 57, 41, 52, 63, "Spine", M_TAUPE, overwrite=False)
        else:
            c.fine_box(55, 44, 57, 61, 52, 63, "Spine", M_TAUPE, overwrite=False)
        # 上腕（肩付近はトープマントが被り、下はティール長袖！）
        for iz in range(48, 63):
            t = max(0.0, (56 - iz) / 8.0)
            cx = (33.5 - 5.5 * t) if sign < 0 else (62.5 + 5.5 * t)
            if iz >= 57:
                cx = (36.5 - (63 - iz) * 0.6) if sign < 0 else (59.5 + (63 - iz) * 0.6)
            mat = M_TAUPE if iz >= 58 else M_TEAL
            c.fine_box(cx - 2.9, 44, iz, cx + 2.9, 52, iz + 1, up, mat)
        # 前腕（上はティール袖、下 z=40..45 は折り返し付き茶革グローブカフ！）
        for iz in range(40, 49):
            t = (49 - iz) / 9.0
            cx = (28.0 - 3.0 * t) if sign < 0 else (68.0 + 3.0 * t)
            if iz >= 45:
                c.fine_box(cx - 2.6, 44, iz, cx + 2.6, 51, iz + 1, fore, M_TEAL)
            else:
                c.fine_box(cx - 3.0, 43, iz, cx + 3.0, 51, iz + 1, fore, M_BROWN)
                if iz == 44:
                    c.paint_fine(cx - 3.0, 43, iz, cx + 3.0, 51, iz + 1, fore, M_BROWN, bias=0.14)
        # 手（全面フィットの茶革グローブ！）
        hx = 23.5 if sign < 0 else 72.5
        c.fine_box(hx - 2.4, 44, 34, hx + 2.4, 50, 40, hand, M_BROWN)
        tx0 = hx + 1.4 if sign < 0 else hx - 3.0
        c.fine_box(tx0, 43, 35, tx0 + 2, 46, 38, hand, M_BROWN, bias=0.08)


def _sculpt_hero_broadsword(c: BlockCanvas):
    """元勇者の象徴・蒼宝玉＆ティール房飾り付き銀ブロードソード（Weapon_R）！

    ・手のひら前面アンカー（y=42.5）による確実面接触（§8規約）
    ・茶革巻きグリップ＋彫刻入り銀金ポメル
    ・中央に蒼宝玉が輝く銀金クロスガード＋右翼端から垂れるティール〜アズール色の房飾り！
    ・中央に深い樋（フラー）が通る凛々しい長身の両刃銀ブレード！
    """
    hx, hy, hz = 23.5, 42.5, 37.5
    axis = np.array([0.0, -0.24, 0.971], dtype=np.float32)
    axis /= np.linalg.norm(axis)
    edge_dir = np.array([0.0, -0.971, -0.24], dtype=np.float32)
    edge_dir /= np.linalg.norm(edge_dir)

    p_pommel = np.array([hx, hy, hz]) - axis * 12.0
    p_guard = np.array([hx, hy, hz]) + axis * 8.0
    p_tip = p_guard + axis * 44.0

    # 1) 手のひら前面アンカー（Hand_R に分断されない！）
    c.fine_box(hx - 2, hy - 1, hz - 2, hx + 2, hy + 2, hz + 2, "Weapon_R", M_BROWN, overwrite=False)
    # 2) 茶革巻きグリップ＋銀金ポメル
    c.fine_segment(p_pommel + axis * 2.5, p_guard, 1.5, "Weapon_R", M_BROWN, overwrite=False)
    c.fine_segment(p_pommel - axis * 1.5, p_pommel + axis * 2.5, 2.35, "Weapon_R", M_BRASS)
    c.fine_segment(p_pommel, p_pommel + axis * 1.2, 2.0, "Weapon_R", M_SILVER)

    # 3) 銀金のクロスガード（edge_dir 方向へ左右に鋭く伸び、中央に蒼宝玉！）
    c.fine_segment(p_guard - edge_dir * 7.8, p_guard + edge_dir * 7.8, 1.65, "Weapon_R", M_BRASS)
    c.fine_segment(p_guard - edge_dir * 3.5, p_guard + edge_dir * 3.5, 2.1, "Weapon_R", M_SILVER)
    # ガード中央の蒼宝玉（BATTLE / CUT-IN 再現！）
    c.fine_box(p_guard[0] - 2.3, p_guard[1] - 1.5, p_guard[2] - 1.5,
               p_guard[0] + 2.3, p_guard[1] + 1.5, p_guard[2] + 1.5, "Weapon_R", M_AZURE, bias=0.22)
    c.paint_fine(p_guard[0] - 2.3, p_guard[1] - 0.8, p_guard[2] - 0.8,
                 p_guard[0] + 2.3, p_guard[1] + 0.8, p_guard[2] + 0.8, "Weapon_R", FIXED_ID["azure_l"])

    # ガード後ろ側（-edge_dir）から垂れるティール〜アズール色の房飾り（BROADSWORD 再現！）
    t0 = p_guard - edge_dir * 6.5 - axis * 1.0
    c.fine_segment(t0, t0 - axis * 5.0, 1.0, "Weapon_R", M_BRASS)
    c.fine_segment(t0 - axis * 5.0, t0 - axis * 12.5, 1.9, "Weapon_R", M_TEAL)
    c.fine_segment(t0 - axis * 10.0, t0 - axis * 13.5, 1.35, "Weapon_R", FIXED_ID["azure_m"])

    # 4) 長身の両刃銀ブロードソード刃（幅広の直刃＋中央フラー＋鋭利な剣先！）
    steps = 44
    for i in range(1, steps + 1):
        f = i / float(steps)
        pt = p_guard + axis * i
        # 刃幅：根元 3.2 -> 中盤 2.8 -> 剣先 15% で鋭く菱形テーパー
        half_w = 3.1 * (1.0 - 0.14 * f) if f < 0.82 else 2.65 * (1.0 - (f - 0.82) / 0.19)
        half_w = max(0.7, half_w)
        # 刃の厚み（X方向）はエッジへ向かって薄く
        for s_off in np.linspace(-half_w, half_w, int(half_w * 3) + 1):
            bp = pt + edge_dir * s_off
            is_fuller = (abs(s_off) < 0.75 and 0.08 < f < 0.74)
            is_edge = abs(s_off) > half_w - 0.95
            thick = 1.15 if abs(s_off) < half_w * 0.45 else 0.75
            if is_fuller:
                mat, bias = M_SILVER, -0.30
            elif is_edge:
                mat, bias = FIXED_ID["silver_l"], 0.0
            else:
                mat, bias = M_SILVER, 0.12
            c.fine_box(bp[0] - thick, bp[1] - 0.75, bp[2] - 0.75,
                       bp[0] + thick, bp[1] + 0.75, bp[2] + 0.75, "Weapon_R", mat, bias=bias)


def _sculpt_head_silver_bob_azure_streak_and_ahoge(c: BlockCanvas):
    """2-vox 面取り顔＋澄んだ蒼瞳＋銀髪ボブ＋アホ毛＋鮮やかな水色インナーメッシュ＋低め後れ毛テール！"""
    sculpt_base_head(c, skin_mat=M_SKIN, skin_shadow_id=FIXED_ID["skin_d"])
    # 1) 澄んだアズールブルーの英雄の瞳（6x6 標準比＋下部シアンハイライト！）
    paint_chibi_eyes(c, dark_id=FIXED_ID["eye_dark"], iris_id=FIXED_ID["eye_azure"], white_id=FIXED_ID["eye_white"])
    c.paint_fine(39, 39, 72, 41, 41, 73, "Head", FIXED_ID["eye_bright"])
    c.paint_fine(55, 39, 72, 57, 41, 73, "Head", FIXED_ID["eye_bright"])

    # 2) プラチナ銀髪ボブの頭殻（2-vox 面取りドーム）
    c.fine_box(30, 38, 80, 66, 62, 92, "Head", M_SILVER)
    for cx0, cx1 in ((30, 32), (64, 66)):
        c.carve_fine(cx0, 38, 80, cx1, 40, 92, "Head")
        c.carve_fine(cx0, 60, 80, cx1, 62, 92, "Head")
    c.chamfer_block(16, 19.5, 46, 32, 30.5, 47, "Head", M_SILVER, chamfer_xy=1, bias=0.10)
    c.chamfer_block(17, 20.5, 47, 31, 29.5, 48, "Head", M_SILVER, chamfer_xy=1, bias=0.18)
    c.chamfer_block(19, 21.5, 48, 29, 28.5, 49, "Head", M_SILVER, chamfer_xy=1, bias=0.24)
    # 頭頂の可愛い銀色アホ毛（STANDING / PORTRAIT / MAP CHIBI 全カット共通の象徴！）
    c.fine_box(47, 46, 98, 49, 49, 102, "Head", M_SILVER, bias=0.24)
    c.fine_box(49, 46, 101, 52, 49, 103, "Head", FIXED_ID["silver_l"])
    c.fine_box(51, 47, 100, 53, 49, 102, "Head", M_SILVER, bias=0.18)

    # 3) 軽やかな銀髪ボブ前髪（z=79..92、繊細な抜け感で凛とした表情を見せる）
    c.fine_box(32, 36, 81, 64, 39, 91, "Head", M_SILVER)
    c.fine_box(34, 37, 91, 62, 39, 93, "Head", M_SILVER, bias=0.16)
    c.fine_box(45, 35, 76, 50, 39, 83, "Head", M_SILVER, bias=0.06)
    c.fine_box(37, 36, 79, 43, 39, 83, "Head", M_SILVER)
    c.fine_box(53, 36, 79, 59, 39, 83, "Head", M_SILVER)
    c.fine_box(31, 36, 79, 36, 40, 84, "Head", M_SILVER)
    c.fine_box(60, 36, 79, 65, 40, 84, "Head", M_SILVER)
    # 側頭部の丸い銀ボブ＆後頭部ボブ
    c.fine_box(28, 42, 74, 31, 58, 89, "Head", M_SILVER)
    c.fine_box(65, 42, 74, 68, 58, 89, "Head", M_SILVER)
    c.fine_box(32, 51, 68, 64, 62, 82, "Head", M_SILVER)
    c.fine_box(36, 61, 71, 60, 64, 90, "Head", M_SILVER)

    # 4) 頬横ボブサイド毛束＋象徴的な「鮮やかなアズール水色インナーメッシュ」（STANDING / PORTRAIT 再現！）
    for side, sx0, sx1 in (("R", 29, 34), ("L", 62, 67)):
        c.fine_box(sx0, 40, 67, sx1, 46, 82, "Head", M_SILVER)
        # 頬下へすっと細くなるボブ毛先
        tx0 = sx0 + 1 if side == "R" else sx0
        tx1 = sx1 if side == "R" else sx1 - 1
        c.fine_box(tx0, 41, 62, tx1, 45, 69, "Head", M_SILVER, bias=-0.06)
        # 内側を彩るアズール水色のインナーカラー（特に左頬側 +X を少し長めに際立たせる！）
        ix0 = sx1 - 2 if side == "R" else sx0
        ix1 = sx1 if side == "R" else sx0 + 2
        z_low = 61 if side == "L" else 64
        c.fine_box(ix0, 41, z_low, ix1, 45, 73, "Head", M_AZURE, bias=0.14)
        c.paint_fine(ix0, 41, z_low, ix1, 43, z_low + 4, "Head", FIXED_ID["azure_l"])

    # 5) 低めに束ねた小さな銀色ハーフテール（襟足右後ろ -X/+Y へちょこんと跳ねる！STANDING / MAP CHIBI 再現！）
    c.fine_box(33, 56, 65, 39, 63, 72, "Head", M_SILVER)
    c.fine_box(28, 58, 63, 35, 65, 70, "Head", M_SILVER, bias=0.06)
    c.fine_box(25, 60, 62, 30, 65, 67, "Head", M_SILVER, bias=0.14)
    c.paint_fine(30, 58, 63, 35, 62, 66, "Head", M_AZURE, bias=0.12)  # 結び目下のチラ見え水色！


def build_hilde_parts(palette_index: dict = INDEX) -> dict[str, np.ndarray]:
    c = BlockCanvas(part_names=PART_NAMES, shape=SHAPE)
    _sculpt_legs(c)
    _sculpt_pelvis_trousers_belt_and_twin_pouches(c)
    _sculpt_spine_tunic_mantle_cloak_and_arms(c)
    _sculpt_hero_broadsword(c)
    _sculpt_head_silver_bob_azure_streak_and_ahoge(c)
    c.enforce_clean_components()
    colors = paint_shaded_colors(c, palette_index, RAMPS, FIXED_ID)
    return {name: np.where(c.owner == c.part_id[name], colors, 0) for name in PART_NAMES}


def build_hilde(palette_index: dict = INDEX) -> np.ndarray:
    parts = build_hilde_parts(palette_index)
    merged = np.zeros(SHAPE, dtype=np.uint8)
    for g in parts.values():
        m = g > 0
        merged[m] = g[m]
    return merged
