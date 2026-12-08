r"""汎用3頭身モジュラー・キャラクリエイター用パーツ量産ビルダー。

共通28色固定パレット規約（C++ 側で 256x1 パレットテクスチャをリアルタイム書換可能）と
`humanoid_base3h` 共通16ボーン骨格に基づき、以下を一括生成・Khronos 0/0 検証する：
  - 6 種の職ベース素体（完全リグ＋5 アニメーションクリップ: Idle / Walk / Attack_Slash / Attack_Cast / Attack_Bow）
  - 7 種の髪型パーツ（Head ボーン基準ローカル原点）
  - 6 種の頭装飾パーツ（Head ボーン基準ローカル原点）
  - 5 種の背中・マント・翼パーツ（Spine ボーン基準ローカル原点）
  - 7 種の右手武器パーツ（Hand_R ボーン基準ローカル原点）
  - 5 種の左手装備パーツ（Hand_L ボーン基準ローカル原点）
  - カタログ JSON（outputs/char_creator/catalog.json）

実行例:
  .\.venv\Scripts\python.exe scripts\modular_char_builder.py --out outputs\char_creator
"""

from __future__ import annotations

import argparse
import json
import struct
import time
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np
import pygltflib

if __package__:
    from .humanoid_base3h import (
        BASE_PART_NAMES,
        BlockCanvas,
        S,
        SHAPE,
        TILE_VOX,
        compute_clean_shading,
        paint_chibi_eyes,
        paint_shaded_colors,
        sculpt_base_body,
        sculpt_base_head,
    )
    from .humanoid_rig3h import build_clips_from_config, export_rigged_humanoid_glb
    from .rig_builder import FROXEL_EXE, FroxelMcpClient
    from .run_phase6_mesh_opt import inspect_glb_deep, run_froxel, run_khronos_validator
else:
    from humanoid_base3h import (
        BASE_PART_NAMES,
        BlockCanvas,
        S,
        SHAPE,
        TILE_VOX,
        compute_clean_shading,
        paint_chibi_eyes,
        paint_shaded_colors,
        sculpt_base_body,
        sculpt_base_head,
    )
    from humanoid_rig3h import build_clips_from_config, export_rigged_humanoid_glb
    from rig_builder import FROXEL_EXE, FroxelMcpClient
    from run_phase6_mesh_opt import inspect_glb_deep, run_froxel, run_khronos_validator


ROOT = Path(__file__).resolve().parents[1]
VOX_PER_METER = 70.0

# ----------------------------------------------------------------------------
# 共通 28 色固定パレット規約（C++ 動的パレットスワップと 1:1 対応）
# Index 1..4  : HAIR     (shadow, dark, mid, light)
# Index 5..7  : SKIN     (dark, mid, light)
# Index 8..11 : PRIMARY  (shadow, dark, mid, light) -- 職衣装メイン・マント本体・帽子本体
# Index 12..14: SECONDARY(dark, mid, light)         -- インナー・パンツ・サブ布
# Index 15..17: ACCENT   (dark, mid, light)         -- ベルト・縁取り・リボン・宝石
# Index 18..20: METAL    (dark, mid, light)         -- 鎧金属・革ブーツ・柄
# Index 21..24: EYE      (dark, iris, bright, white)
# Index 25..28: BLADE    (dark, mid, light, glow)   -- 武器刃・魔石・発光エフェクト部
# ----------------------------------------------------------------------------
MODULAR_PALETTE = {
    # 1..4 Hair (Default: Warm Chestnut)
    "hair_s":    (62,  46,  42),
    "hair_d":    (96,  70,  62),
    "hair_m":    (138, 102, 88),
    "hair_l":    (178, 138, 118),
    # 5..7 Skin (Default: Fair Peach)
    "skin_d":    (220, 174, 148),
    "skin_m":    (248, 214, 188),
    "skin_l":    (255, 232, 212),
    # 8..11 Primary Cloth (Default: Royal Cobalt)
    "pri_s":     (34,  58,  106),
    "pri_d":     (52,  86,  148),
    "pri_m":     (76,  122, 198),
    "pri_l":     (118, 164, 232),
    # 12..14 Secondary / Underlayer (Default: Cool Slate)
    "sec_d":     (46,  52,  64),
    "sec_m":     (72,  80,  96),
    "sec_l":     (104, 114, 134),
    # 15..17 Accent / Trim / Gem (Default: Hero Gold)
    "acc_d":     (154, 112, 36),
    "acc_m":     (214, 166, 56),
    "acc_l":     (248, 214, 112),
    # 18..20 Metal / Leather (Default: Burnished Steel-Leather)
    "met_d":     (78,  84,  96),
    "met_m":     (126, 134, 148),
    "met_l":     (184, 192, 206),
    # 21..24 Eyes (Default: Azure)
    "eye_dark":  (28,  44,  68),
    "eye_iris":  (58,  156, 216),
    "eye_bright":(162, 234, 255),
    "eye_white": (250, 250, 252),
    # 25..28 Weapon Blade / Arcane Crystal (Default: Silver Steel)
    "wpn_d":     (126, 138, 156),
    "wpn_m":     (186, 198, 214),
    "wpn_l":     (232, 240, 250),
    "wpn_glow":  (112, 224, 255),
}
MODULAR_INDEX = {name: i for i, name in enumerate(MODULAR_PALETTE, 1)}

M_HAIR, M_SKIN, M_PRI, M_SEC, M_ACC, M_MET, M_WPN = 1, 2, 3, 4, 5, 6, 7
M_FIXED_BASE = 20
MODULAR_FIXED_NAMES = (
    "eye_dark", "eye_iris", "eye_bright", "eye_white",
    "skin_d", "pri_s", "pri_l", "sec_d", "acc_l", "met_l", "wpn_glow", "wpn_l",
)
MODULAR_FIXED_ID = {name: M_FIXED_BASE + i for i, name in enumerate(MODULAR_FIXED_NAMES)}

MODULAR_RAMPS = {
    M_HAIR: ((-0.34, -0.02, 0.42), ("hair_s", "hair_d", "hair_m", "hair_l")),
    M_SKIN: ((-0.36, 0.42),        ("skin_d", "skin_m", "skin_l")),
    M_PRI:  ((-0.34, -0.04, 0.36), ("pri_s",  "pri_d",  "pri_m",  "pri_l")),
    M_SEC:  ((-0.24, 0.30),        ("sec_d",  "sec_m",  "sec_l")),
    M_ACC:  ((-0.24, 0.30),        ("acc_d",  "acc_m",  "acc_l")),
    M_MET:  ((-0.26, 0.30),        ("met_d",  "met_m",  "met_l")),
    M_WPN:  ((-0.28, 0.24),        ("wpn_d",  "wpn_m",  "wpn_l")),
}

# 標準ボーンピボット（configs/humanoid_base3h_skeleton.json と完全一致）
BONE_PIVOTS = {
    "Head":   (48.0, 48.0, 66.0),
    "Spine":  (48.0, 48.0, 46.0),
    "Hand_R": (25.0, 47.0, 40.0),
    "Hand_L": (71.0, 47.0, 40.0),
}


def load_modular_skeleton_and_clips():
    """標準16ボーン骨格＋5アクションクリップ（Idle / Walk / Attack_Slash / Attack_Cast / Attack_Bow）を構築する。"""
    skel = json.loads((ROOT / "configs" / "humanoid_base3h_skeleton.json").read_text(encoding="utf-8"))
    base_anim = json.loads((ROOT / "configs" / "humanoid_base3h_animations.json").read_text(encoding="utf-8"))

    # Base clips: Idle & Walk + 3 weapon-aware combat animations
    cfg = {
        "fps": 24,
        "clips": {
            "Idle": base_anim["clips"]["Idle"],
            "Walk": base_anim["clips"]["Walk"],
            "Attack_Slash": {
                "frames": 24,
                "loop": True,
                "peak": 11,
                "bones": {
                    "Pelvis": [
                        {"frame": 0,  "euler": [2.0,  0.0, -4.0], "offset": [0, 0, -0.2]},
                        {"frame": 6,  "euler": [-4.0, 0.0, -24.0], "offset": [0, 0, -0.9], "ease": "ease_out"},
                        {"frame": 11, "euler": [10.0, 0.0,  26.0], "offset": [0, -1.6, -1.2], "ease": "snap"},
                        {"frame": 16, "euler": [8.0,  0.0,  20.0], "offset": [0, -1.2, -0.9], "ease": "smooth"},
                        {"frame": 24, "euler": [2.0,  0.0, -4.0], "offset": [0, 0, -0.2], "ease": "smooth"},
                    ],
                    "Spine": [
                        {"frame": 0,  "euler": [0.0, 0.0, -3.0]},
                        {"frame": 6,  "euler": [-8.0, 0.0, -22.0], "ease": "ease_out"},
                        {"frame": 11, "euler": [14.0, 0.0,  28.0], "ease": "snap"},
                        {"frame": 16, "euler": [10.0, 0.0,  22.0], "ease": "smooth"},
                        {"frame": 24, "euler": [0.0, 0.0, -3.0], "ease": "smooth"},
                    ],
                    "Head": [
                        {"frame": 0,  "euler": [0.0, 0.0, 4.0]},
                        {"frame": 6,  "euler": [4.0, 0.0, 26.0], "ease": "ease_out"},
                        {"frame": 11, "euler": [-6.0, 0.0, -24.0], "ease": "snap"},
                        {"frame": 24, "euler": [0.0, 0.0, 4.0], "ease": "smooth"},
                    ],
                    "UpperArm_R": [
                        {"frame": 0,  "euler": [-18.0, 0.0, 0.0]},
                        {"frame": 6,  "euler": [-128.0, 18.0, -18.0], "ease": "ease_out"},
                        {"frame": 11, "euler": [-26.0, -24.0,  34.0], "ease": "snap"},
                        {"frame": 16, "euler": [-18.0, -18.0,  26.0], "ease": "smooth"},
                        {"frame": 24, "euler": [-18.0, 0.0, 0.0], "ease": "smooth"},
                    ],
                    "Forearm_R": [
                        {"frame": 0,  "euler": [-18.0, 0.0, 0.0]},
                        {"frame": 6,  "euler": [-42.0, 0.0, 0.0], "ease": "ease_out"},
                        {"frame": 11, "euler": [-12.0, 0.0, 0.0], "ease": "snap"},
                        {"frame": 24, "euler": [-18.0, 0.0, 0.0], "ease": "smooth"},
                    ],
                    "Hand_R": [
                        {"frame": 0,  "euler": [-10.0, 0.0, 0.0]},
                        {"frame": 6,  "euler": [-20.0, 0.0, 0.0]},
                        {"frame": 11, "euler": [18.0, 0.0, 0.0], "ease": "snap"},
                        {"frame": 24, "euler": [-10.0, 0.0, 0.0]},
                    ],
                    "UpperArm_L": [
                        {"frame": 0,  "euler": [-24.0, 0.0, 8.0]},
                        {"frame": 6,  "euler": [-48.0, 12.0, 16.0], "ease": "ease_out"},
                        {"frame": 11, "euler": [-18.0, -10.0, -14.0], "ease": "snap"},
                        {"frame": 24, "euler": [-24.0, 0.0, 8.0], "ease": "smooth"},
                    ],
                    "Forearm_L": [
                        {"frame": 0,  "euler": [-32.0, 0.0, 0.0]},
                        {"frame": 6,  "euler": [-55.0, 0.0, 0.0]},
                        {"frame": 11, "euler": [-36.0, 0.0, 0.0]},
                        {"frame": 24, "euler": [-32.0, 0.0, 0.0]},
                    ],
                    "Thigh_L": [
                        {"frame": 0,  "euler": [-6.0, 0.0, 0.0]},
                        {"frame": 11, "euler": [-24.0, 0.0, 0.0], "ease": "snap"},
                        {"frame": 24, "euler": [-6.0, 0.0, 0.0]},
                    ],
                    "Shin_L": [
                        {"frame": 0,  "euler": [10.0, 0.0, 0.0]},
                        {"frame": 11, "euler": [28.0, 0.0, 0.0], "ease": "snap"},
                        {"frame": 24, "euler": [10.0, 0.0, 0.0]},
                    ],
                    "Thigh_R": [
                        {"frame": 0,  "euler": [4.0, 0.0, 0.0]},
                        {"frame": 11, "euler": [20.0, 0.0, 0.0], "ease": "snap"},
                        {"frame": 24, "euler": [4.0, 0.0, 0.0]},
                    ],
                    "Shin_R": [
                        {"frame": 0,  "euler": [6.0, 0.0, 0.0]},
                        {"frame": 11, "euler": [16.0, 0.0, 0.0]},
                        {"frame": 24, "euler": [6.0, 0.0, 0.0]},
                    ],
                },
            },
            "Attack_Cast": {
                "frames": 30,
                "loop": True,
                "peak": 16,
                "bones": {
                    "Pelvis": [
                        {"frame": 0,  "euler": [1.0, 0.0, 0.0], "offset": [0, 0, -0.2]},
                        {"frame": 10, "euler": [-4.0, 0.0, 0.0], "offset": [0, 0, 0.8], "ease": "ease_out"},
                        {"frame": 17, "euler": [8.0, 0.0, 0.0], "offset": [0, -0.8, -0.5], "ease": "snap"},
                        {"frame": 30, "euler": [1.0, 0.0, 0.0], "offset": [0, 0, -0.2], "ease": "smooth"},
                    ],
                    "Spine": [
                        {"frame": 0,  "euler": [0.0, 0.0, 0.0]},
                        {"frame": 10, "euler": [-10.0, 0.0, 0.0], "ease": "ease_out"},
                        {"frame": 17, "euler": [12.0, 0.0, 0.0], "ease": "snap"},
                        {"frame": 30, "euler": [0.0, 0.0, 0.0], "ease": "smooth"},
                    ],
                    "Head": [
                        {"frame": 0,  "euler": [0.0, 0.0, 0.0]},
                        {"frame": 10, "euler": [-10.0, 0.0, 0.0]},
                        {"frame": 17, "euler": [4.0, 0.0, 0.0]},
                        {"frame": 30, "euler": [0.0, 0.0, 0.0]},
                    ],
                    "UpperArm_R": [
                        {"frame": 0,  "euler": [-20.0, 0.0, 0.0]},
                        {"frame": 10, "euler": [-135.0, -12.0, 0.0], "ease": "ease_out"},
                        {"frame": 17, "euler": [-78.0, -8.0, 12.0], "ease": "snap"},
                        {"frame": 30, "euler": [-20.0, 0.0, 0.0], "ease": "smooth"},
                    ],
                    "Forearm_R": [
                        {"frame": 0,  "euler": [-22.0, 0.0, 0.0]},
                        {"frame": 10, "euler": [-16.0, 0.0, 0.0]},
                        {"frame": 17, "euler": [-10.0, 0.0, 0.0]},
                        {"frame": 30, "euler": [-22.0, 0.0, 0.0]},
                    ],
                    "UpperArm_L": [
                        {"frame": 0,  "euler": [-22.0, 0.0, 0.0]},
                        {"frame": 10, "euler": [-68.0, 14.0, 18.0], "ease": "ease_out"},
                        {"frame": 17, "euler": [-84.0, 12.0, 14.0], "ease": "snap"},
                        {"frame": 30, "euler": [-22.0, 0.0, 0.0], "ease": "smooth"},
                    ],
                    "Forearm_L": [
                        {"frame": 0,  "euler": [-28.0, 0.0, 0.0]},
                        {"frame": 10, "euler": [-48.0, 0.0, 0.0]},
                        {"frame": 17, "euler": [-32.0, 0.0, 0.0]},
                        {"frame": 30, "euler": [-28.0, 0.0, 0.0]},
                    ],
                },
            },
            "Attack_Bow": {
                "frames": 28,
                "loop": True,
                "peak": 14,
                "bones": {
                    "Pelvis": [
                        {"frame": 0,  "euler": [1.0, 0.0, 0.0], "offset": [0, 0, -0.2]},
                        {"frame": 10, "euler": [3.0, 0.0, -34.0], "offset": [0, 0, -0.6], "ease": "ease_out"},
                        {"frame": 16, "euler": [3.0, 0.0, -38.0], "offset": [0, 0, -0.6]},
                        {"frame": 28, "euler": [1.0, 0.0, 0.0], "offset": [0, 0, -0.2], "ease": "smooth"},
                    ],
                    "Spine": [
                        {"frame": 0,  "euler": [0.0, 0.0, 0.0]},
                        {"frame": 10, "euler": [2.0, 0.0, -24.0], "ease": "ease_out"},
                        {"frame": 16, "euler": [2.0, 0.0, -24.0]},
                        {"frame": 28, "euler": [0.0, 0.0, 0.0], "ease": "smooth"},
                    ],
                    "Head": [
                        {"frame": 0,  "euler": [0.0, 0.0, 0.0]},
                        {"frame": 10, "euler": [0.0, 0.0, 56.0], "ease": "ease_out"},
                        {"frame": 16, "euler": [0.0, 0.0, 56.0]},
                        {"frame": 28, "euler": [0.0, 0.0, 0.0], "ease": "smooth"},
                    ],
                    "UpperArm_L": [
                        {"frame": 0,  "euler": [-14.0, 0.0, 0.0]},
                        {"frame": 10, "euler": [-86.0, -48.0, 0.0], "ease": "ease_out"},
                        {"frame": 16, "euler": [-88.0, -50.0, 0.0]},
                        {"frame": 28, "euler": [-14.0, 0.0, 0.0], "ease": "smooth"},
                    ],
                    "Forearm_L": [
                        {"frame": 0,  "euler": [-14.0, 0.0, 0.0]},
                        {"frame": 10, "euler": [-6.0, 0.0, 0.0]},
                        {"frame": 28, "euler": [-14.0, 0.0, 0.0]},
                    ],
                    "UpperArm_R": [
                        {"frame": 0,  "euler": [-14.0, 0.0, 0.0]},
                        {"frame": 10, "euler": [-84.0, 20.0, -18.0], "ease": "ease_out"},
                        {"frame": 16, "euler": [-78.0, 26.0, -26.0], "ease": "snap"},
                        {"frame": 28, "euler": [-14.0, 0.0, 0.0], "ease": "smooth"},
                    ],
                    "Forearm_R": [
                        {"frame": 0,  "euler": [-16.0, 0.0, 0.0]},
                        {"frame": 10, "euler": [-88.0, 0.0, 0.0], "ease": "ease_out"},
                        {"frame": 16, "euler": [-58.0, 0.0, 0.0], "ease": "snap"},
                        {"frame": 28, "euler": [-16.0, 0.0, 0.0], "ease": "smooth"},
                    ],
                },
            },
        },
    }
    return skel["bones"], build_clips_from_config(cfg)


def paint_modular_eyes(c: BlockCanvas):
    """共通パレット規約の瞳（eye_dark / eye_iris / eye_bright / eye_white）を描画する。"""
    paint_chibi_eyes(
        c,
        dark_id=MODULAR_FIXED_ID["eye_dark"],
        iris_id=MODULAR_FIXED_ID["eye_iris"],
        white_id=MODULAR_FIXED_ID["eye_white"],
    )
    # 瞳の下縁に明るいキャッチライト（eye_bright）を入れて表情を生き生きさせる
    for side, (x0, x1) in (("R", (37, 43)), ("L", (53, 59))):
        ix0, ix1 = (x0 + 2, x1) if side == "R" else (x0, x1 - 2)
        c.paint_fine(ix0, 39, 72, ix1, 41, 73, "Head", MODULAR_FIXED_ID["eye_bright"])


# ============================================================================
# A. 6 種の職ベース素体ビルダー（髪無し・全髪型と100%互換）
# ============================================================================
def build_body_parts(job_id: str) -> dict[str, np.ndarray]:
    c = BlockCanvas(part_names=BASE_PART_NAMES)
    profile = "athletic" if job_id in ("adventurer_m", "knight_plate") else "feminine"
    sculpt_base_body(
        c,
        profile=profile,
        skin_mat=M_SKIN,
        tunic_mat=M_PRI,
        under_mat=M_SEC,
        accent_mat=M_ACC,
        boot_mat=M_MET,
        tunic_shadow_id=MODULAR_FIXED_ID["pri_s"],
        skin_shadow_id=MODULAR_FIXED_ID["skin_d"],
        include_base_hair=False,
        hair_mat=M_HAIR,
    )
    paint_modular_eyes(c)

    if job_id == "adventurer_f":
        # 冒険者チュニック（女性）：軽やかなプリーツ裾＆胸元リボン
        for iz in range(32, 37):
            t = (37 - iz) / 5.0
            hw = 11.5 + 2.2 * t
            hd = 6.5 + 1.2 * t
            c.fine_box(48 - hw, 48 - hd, iz, 48 + hw, 48 + hd, iz + 1, "Pelvis", M_PRI)
        c.paint_fine(35, 40, 32, 61, 56, 34, "Pelvis", M_ACC, bias=0.14)
        c.fine_box(46, 39, 59, 50, 42, 62, "Spine", M_ACC, bias=0.18)

    elif job_id == "adventurer_m":
        # 冒険者チュニック（男性寄り）：斜め革ストラップ＆長めリストガード
        c.fine_box(41, 39, 52, 44, 42, 62, "Spine", M_MET, bias=-0.06)
        c.fine_box(44, 39, 48, 48, 42, 55, "Spine", M_MET, bias=-0.06)
        c.fine_box(48, 39, 46, 52, 42, 51, "Spine", M_MET, bias=-0.06)
        c.fine_box(46, 40, 41, 50, 42, 45, "Pelvis", M_ACC, bias=0.22)

    elif job_id == "knight_plate":
        # 重装騎士プレートメイル：金属胸甲＋肩ポールトロン＋腰タセット＋鉄グリーヴ
        c.fine_box(37, 40, 50, 59, 55, 63, "Spine", M_MET, bias=0.06)
        for cx0, cx1 in ((37, 39), (57, 59)):
            c.carve_fine(cx0, 40, 50, cx1, 42, 63, "Spine")
            c.carve_fine(cx0, 53, 50, cx1, 55, 63, "Spine")
        # 胸の紋章＆金縁トリム
        c.paint_fine(44, 40, 53, 52, 42, 60, "Spine", M_PRI, bias=0.08)
        c.paint_fine(47, 40, 52, 49, 42, 61, "Spine", M_ACC, bias=0.20)
        c.paint_fine(43, 40, 56, 53, 42, 58, "Spine", M_ACC, bias=0.20)
        c.fine_box(42, 41, 61, 54, 54, 64, "Spine", M_MET, bias=0.14)
        # 肩ポールトロン（左右装甲）
        for side, sign in (("R", -1), ("L", 1)):
            up = f"UpperArm_{side}"
            px0, px1 = (27, 37) if sign < 0 else (59, 69)
            c.fine_box(px0, 42, 55, px1, 54, 65, up, M_MET, bias=0.12)
            c.paint_fine(px0, 42, 63, px1, 54, 65, up, M_ACC, bias=0.22)
            c.paint_fine(px0, 42, 55, px1, 54, 57, up, M_ACC, bias=0.16)
            # 鉄ガントレット
            fore = f"Forearm_{side}"
            fx0, fx1 = (22, 31) if sign < 0 else (65, 74)
            c.paint_fine(fx0, 42, 40, fx1, 53, 48, fore, M_MET, bias=0.08)
        # 腰タセット（装甲前垂れ）
        c.fine_box(36, 40, 34, 60, 56, 46, "Pelvis", M_MET)
        c.paint_fine(44, 40, 33, 52, 43, 43, "Pelvis", M_PRI, bias=0.06)
        c.paint_fine(36, 40, 42, 60, 56, 44, "Pelvis", M_ACC, bias=0.18)
        # 鉄グリーヴ（脛装甲＋膝当て）
        for side, cx in (("R", 20), ("L", 28)):
            shin, thigh = f"Shin_{side}", f"Thigh_{side}"
            c.fine_box((cx - 2.3) * S, 41, 10, (cx + 2.3) * S, 54, 24, shin, M_MET, bias=0.06)
            c.fine_box((cx - 1.5) * S, 40, 20, (cx + 1.5) * S, 43, 24, shin, M_ACC, bias=0.20)
            c.fine_box((cx - 2.0) * S, 42, 24, (cx + 2.0) * S, 54, 37, thigh, M_SEC)

    elif job_id == "mage_robe":
        # 魔導士ロングローブ：広がるローブ裾＋中央金縁ストール＋広袖
        for iz in range(18, 43):
            t = (43 - iz) / 25.0
            hw = 10.5 + 3.6 * t
            hd = 6.0 + 2.4 * t
            # 脚の動きに干渉しすぎないよう Pelvis は z=28..45、太ももをローブ色で包む
            if iz >= 28:
                c.fine_box(48 - hw, 48 - hd, iz, 48 + hw, 48 + hd, iz + 1, "Pelvis", M_PRI)
        c.paint_fine(45, 39, 28, 51, 43, 45, "Pelvis", M_ACC, bias=0.16)
        c.paint_fine(34, 39, 28, 62, 57, 30, "Pelvis", M_ACC, bias=0.18)
        # 胸元ストール＋金ブローチ
        c.fine_box(43, 38, 46, 53, 42, 63, "Spine", M_PRI, bias=0.06)
        c.paint_fine(45, 38, 46, 51, 41, 63, "Spine", M_ACC, bias=0.18)
        c.fine_box(46, 37, 58, 50, 40, 62, "Spine", M_WPN, bias=0.26)
        # 広がる魔導袖（Forearm）
        for side, sign in (("R", -1), ("L", 1)):
            fore = f"Forearm_{side}"
            for iz in range(40, 49):
                t = (49 - iz) / 9.0
                cx = (28.0 - 3.0 * t) if sign < 0 else (68.0 + 3.0 * t)
                w = 2.8 + 1.1 * t
                c.fine_box(cx - w, 42, iz, cx + w, 53, iz + 1, fore, M_PRI)
                if iz <= 41:
                    c.paint_fine(cx - w, 42, iz, cx + w, 53, iz + 1, fore, M_ACC, bias=0.20)
        # ローブ下タイツ
        for side, cx in (("R", 20), ("L", 28)):
            c.fine_box((cx - 1.8) * S, 43, 15, (cx + 1.8) * S, 53, 24, f"Shin_{side}", M_SEC)
            c.fine_box((cx - 2.0) * S, 43, 23, (cx + 2.0) * S, 53, 37, f"Thigh_{side}", M_SEC)

    elif job_id == "ranger_coat":
        # 狩人レザーコート：深い前開きコート裾＋胸ベルト＋両腰ポーチ＋ロングブーツ
        for iz in range(28, 42):
            t = (42 - iz) / 14.0
            hw = 10.8 + 2.4 * t
            hd = 6.2 + 1.4 * t
            c.fine_box(48 - hw, 48 - hd, iz, 48 + hw, 48 + hd, iz + 1, "Pelvis", M_PRI)
            # 前中央スリット（動きやすい狩人コート）
            if iz <= 38:
                c.carve_fine(46, 38, iz, 50, 44, iz + 1, "Pelvis")
        # 両腰の革ポーチ
        c.fine_box(33, 44, 37, 38, 52, 43, "Pelvis", M_MET, bias=-0.04)
        c.fine_box(58, 44, 37, 63, 52, 43, "Pelvis", M_MET, bias=-0.04)
        c.paint_fine(33, 44, 41, 38, 52, 43, "Pelvis", M_ACC, bias=0.14)
        c.paint_fine(58, 44, 41, 63, 52, 43, "Pelvis", M_ACC, bias=0.14)
        # 胸革ハーネス＋襟
        c.fine_box(40, 38, 59, 56, 44, 63, "Spine", M_MET, bias=0.06)
        c.paint_fine(46, 38, 59, 50, 41, 62, "Spine", M_ACC, bias=0.22)
        for side, cx in (("R", 20), ("L", 28)):
            c.fine_box((cx - 2.0) * S, 42, 10, (cx + 2.0) * S, 54, 21, f"Shin_{side}", M_MET)
            c.fine_box((cx - 1.8) * S, 43, 21, (cx + 1.8) * S, 53, 37, f"Thigh_{side}", M_SEC)

    elif job_id == "rogue_vest":
        # 盗賊スカーフベスト：首元ボリュームマフラー＋軽装ベスト＋濃いスリム脚
        c.fine_box(39, 39, 59, 57, 56, 65, "Spine", M_ACC, bias=0.08)
        for ex0, ex1 in ((39, 41), (55, 57)):
            c.carve_fine(ex0, 39, 59, ex1, 41, 65, "Spine")
            c.carve_fine(ex0, 54, 59, ex1, 56, 65, "Spine")
        # 背中側に垂れるスカーフ端
        c.fine_box(44, 54, 48, 52, 58, 62, "Spine", M_ACC, bias=-0.06)
        # ダークフィットパンツ＋軽装アームガード
        for side, cx in (("R", 20), ("L", 28)):
            c.fine_box((cx - 1.8) * S, 43, 14, (cx + 1.8) * S, 53, 24, f"Shin_{side}", M_SEC)
            c.fine_box((cx - 1.9) * S, 43, 23, (cx + 1.9) * S, 53, 37, f"Thigh_{side}", M_SEC)
        for side, sign in (("R", -1), ("L", 1)):
            fore = f"Forearm_{side}"
            fx0, fx1 = (23, 31) if sign < 0 else (65, 73)
            c.paint_fine(fx0, 43, 40, fx1, 52, 46, fore, M_MET, bias=0.08)

    c.enforce_clean_components()
    colors = paint_shaded_colors(c, MODULAR_INDEX, MODULAR_RAMPS, MODULAR_FIXED_ID)
    return {name: np.where(c.owner == c.part_id[name], colors, 0) for name in BASE_PART_NAMES}


# ============================================================================
# 静的モジュラーパーツ共通ヘルパー（ボーンピボット原点出力＋Khronos 0/0）
# ============================================================================
def _make_part_canvas(shape=(96, 96, 128)) -> BlockCanvas:
    return BlockCanvas(part_names=("Part",), shape=shape)


def _sculpt_hair_dome(c: BlockCanvas, nape_z0: int = 68, bangs_z: int = 79):
    """全髪型共通の頭蓋ベースシェル（顔・目・耳と干渉しない精密内腔くり抜き付き）。"""
    c.fine_box(30, 38, 80, 66, 62, 92, "Part", M_HAIR)
    for cx0, cx1 in ((30, 32), (64, 66)):
        c.carve_fine(cx0, 38, 80, cx1, 40, 92, "Part")
        c.carve_fine(cx0, 60, 80, cx1, 62, 92, "Part")
    c.chamfer_block(16, 19.5, 46, 32, 30.5, 47, "Part", M_HAIR, chamfer_xy=1, bias=0.10)
    c.chamfer_block(17, 20.5, 47, 31, 29.5, 48, "Part", M_HAIR, chamfer_xy=1, bias=0.18)
    c.chamfer_block(19, 21.5, 48, 29, 28.5, 49, "Part", M_HAIR, chamfer_xy=1, bias=0.26)
    # 側頭部の厚み
    c.fine_box(28, 42, 78, 31, 57, 89, "Part", M_HAIR)
    c.fine_box(65, 42, 78, 68, 57, 89, "Part", M_HAIR)
    # 後頭部
    c.fine_box(32, 54, nape_z0, 64, 62, 82, "Part", M_HAIR)
    c.fine_box(36, 61, nape_z0 + 3, 60, 64, 90, "Part", M_HAIR)
    # 立体前髪（まつげ z=78 が綺麗に見える高さ）
    c.fine_box(32, 36, 82, 64, 39, 91, "Part", M_HAIR)
    c.fine_box(34, 37, 91, 62, 39, 93, "Part", M_HAIR, bias=0.16)
    c.fine_box(44, 35, 81, 51, 37, 90, "Part", M_HAIR, bias=0.08)
    c.fine_box(34, 35, 82, 41, 37, 89, "Part", M_HAIR, bias=0.04)
    c.fine_box(55, 35, 82, 62, 37, 89, "Part", M_HAIR, bias=0.04)
    c.fine_box(46, 35, bangs_z - 3, 50, 39, 82, "Part", M_HAIR, bias=0.04)
    c.fine_box(37, 36, bangs_z, 43, 39, 83, "Part", M_HAIR, bias=0.02)
    c.fine_box(53, 36, bangs_z, 59, 39, 83, "Part", M_HAIR, bias=0.02)
    c.fine_box(31, 36, bangs_z, 36, 40, 84, "Part", M_HAIR)
    c.fine_box(60, 36, bangs_z, 65, 40, 84, "Part", M_HAIR)
    # 頭・顔が収まる内側をくり抜いて Z-fighting を構造的にゼロ化
    c.carve_fine(35, 40, 67, 61, 56, 87, "Part")


def build_hair_part(hair_id: str) -> np.ndarray:
    c = _make_part_canvas()
    if hair_id == "hair_bob":
        _sculpt_hair_dome(c, nape_z0=67, bangs_z=79)
        c.fine_box(34, 56, 65, 62, 61, 70, "Part", M_HAIR, bias=-0.14)
        for sx0, sx1 in ((29, 35), (61, 67)):
            c.fine_box(sx0, 41, 73, sx1, 46, 82, "Part", M_HAIR)
            ix0 = sx0 + 1 if sx0 < 48 else sx0
            ix1 = sx1 if sx0 < 48 else sx1 - 1
            c.fine_box(ix0, 42, 65, ix1, 45, 74, "Part", M_HAIR, bias=-0.08)
            c.fine_box(ix0, 51, 67, ix1, 56, 79, "Part", M_HAIR, bias=-0.08)
        # 頭頂アホ毛
        c.fine_box(47, 46, 98, 50, 49, 102, "Part", M_HAIR, bias=0.22)
        c.fine_box(49, 46, 101, 53, 49, 103, "Part", M_HAIR, bias=0.26)

    elif hair_id == "hair_short":
        _sculpt_hair_dome(c, nape_z0=72, bangs_z=80)
        for sx0, sx1 in ((29, 34), (62, 67)):
            c.fine_box(sx0, 41, 73, sx1, 46, 82, "Part", M_HAIR)
        # 軽やかなツン跳ねトップ
        c.fine_box(36, 42, 95, 42, 50, 100, "Part", M_HAIR, bias=0.20)
        c.fine_box(46, 40, 96, 54, 49, 101, "Part", M_HAIR, bias=0.24)
        c.fine_box(55, 44, 94, 61, 52, 99, "Part", M_HAIR, bias=0.18)

    elif hair_id == "hair_long":
        _sculpt_hair_dome(c, nape_z0=64, bangs_z=79)
        # 背中腰下まで流れる優雅なロング後ろ髪
        for iz in range(40, 68):
            t = (68 - iz) / 28.0
            hw = 15.0 + 3.2 * t
            y0 = 56 + int(round(4.5 * t))
            y1 = 63 + int(round(5.5 * t))
            c.fine_box(48 - hw, y0, iz, 48 + hw, y1, iz + 1, "Part", M_HAIR, bias=-0.10 * t)
        # 優雅な長めサイド毛束
        for sx0, sx1 in ((28, 34), (62, 68)):
            c.fine_box(sx0, 41, 56, sx1, 46, 82, "Part", M_HAIR)
            ix0 = sx0 + 1 if sx0 < 48 else sx0
            ix1 = sx1 if sx0 < 48 else sx1 - 1
            c.fine_box(ix0, 42, 50, ix1, 46, 58, "Part", M_HAIR, bias=-0.10)

    elif hair_id == "hair_ponytail":
        _sculpt_hair_dome(c, nape_z0=70, bangs_z=79)
        for sx0, sx1 in ((29, 35), (61, 67)):
            c.fine_box(sx0, 41, 69, sx1, 46, 82, "Part", M_HAIR)
        # リボン結び目
        c.fine_box(44, 61, 86, 52, 66, 92, "Part", M_ACC, bias=0.18)
        c.fine_box(40, 63, 87, 45, 66, 91, "Part", M_ACC, bias=0.22)
        c.fine_box(51, 63, 87, 56, 66, 91, "Part", M_ACC, bias=0.22)
        # 高位置アーチ型ポニーテール
        for step in range(26):
            t = step / 25.0
            z = 90.0 + 4.0 * np.sin(t * np.pi * 0.7) - 34.0 * (t ** 1.45)
            y = 65.0 + 13.0 * (t ** 0.72)
            rad = 4.6 * (1.0 - 0.55 * t)
            c.fine_box(48 - rad, y - rad * 0.85, z - 1.5, 48 + rad, y + rad * 0.85, z + 1.5, "Part", M_HAIR, bias=0.12 - 0.22 * t)

    elif hair_id == "hair_twintails":
        _sculpt_hair_dome(c, nape_z0=70, bangs_z=79)
        for sx0, sx1 in ((29, 34), (62, 67)):
            c.fine_box(sx0, 41, 70, sx1, 46, 82, "Part", M_HAIR)
        for sign in (-1, 1):
            bx = 48 + sign * 19
            # 結びリボン
            c.fine_box(bx - 3, 52, 84, bx + 3, 58, 90, "Part", M_ACC, bias=0.20)
            # ふわっと外広がりツインテール
            for step in range(26):
                t = step / 25.0
                x = bx + sign * (7.5 * (t ** 0.75))
                y = 55.0 + 6.0 * t
                z = 87.0 - 38.0 * (t ** 1.15)
                rad = 4.3 * (1.0 - 0.45 * t)
                c.fine_box(x - rad, y - rad, z - 1.5, x + rad, y + rad, z + 1.5, "Part", M_HAIR, bias=0.10 - 0.18 * t)

    elif hair_id == "hair_spiky":
        _sculpt_hair_dome(c, nape_z0=72, bangs_z=80)
        # 勇者・戦士系の大胆な多方向スパイク毛束
        spikes = [
            ((48, 48, 94), (48, 44, 108), 3.6),
            ((40, 46, 92), (31, 42, 104), 3.2),
            ((56, 46, 92), (65, 42, 104), 3.2),
            ((35, 52, 88), (22, 54, 96),  3.0),
            ((61, 52, 88), (74, 54, 96),  3.0),
            ((42, 58, 88), (36, 70, 98),  3.2),
            ((54, 58, 88), (60, 70, 98),  3.2),
            ((48, 60, 84), (48, 72, 88),  3.4),
            ((32, 46, 80), (24, 46, 76),  2.6),
            ((64, 46, 80), (72, 46, 76),  2.6),
        ]
        for a, b, r in spikes:
            c.fine_segment(a, b, r, "Part", M_HAIR)

    elif hair_id == "hair_hime":
        _sculpt_hair_dome(c, nape_z0=64, bangs_z=79)
        # 綺麗な一直線ぱっつん前髪
        c.fine_box(33, 35, 79, 63, 39, 89, "Part", M_HAIR, bias=0.06)
        # 顎下まで真っ直ぐ落ちる姫カット横髪
        for sx0, sx1 in ((28, 35), (61, 68)):
            c.fine_box(sx0, 39, 62, sx1, 46, 84, "Part", M_HAIR, bias=0.02)
        # 長いストレート後ろ髪＋髪飾り
        for iz in range(44, 68):
            t = (68 - iz) / 24.0
            hw = 15.5 + 2.5 * t
            c.fine_box(48 - hw, 56 + int(3 * t), iz, 48 + hw, 63 + int(4 * t), iz + 1, "Part", M_HAIR, bias=-0.08 * t)
        c.fine_box(60, 39, 84, 65, 43, 88, "Part", M_ACC, bias=0.22)

    colors = paint_shaded_colors(c, MODULAR_INDEX, MODULAR_RAMPS, MODULAR_FIXED_ID)
    return colors


def build_head_acc_part(acc_id: str) -> np.ndarray:
    c = _make_part_canvas()
    if acc_id == "acc_oni_horns":
        # イブキ風の反り上がった双鬼角（付け根アクセント＋先端発光紅蓮）
        for sign in (-1, 1):
            pts = [
                (48 + sign * 9.0, 44.0, 94.0, 3.0, M_ACC),
                (48 + sign * 11.5, 42.0, 99.0, 2.5, M_WPN),
                (48 + sign * 13.0, 41.0, 105.0, 2.0, M_WPN),
                (48 + sign * 12.0, 43.0, 111.0, 1.4, MODULAR_FIXED_ID["wpn_glow"]),
            ]
            for (x0, y0, z0, r0, m0), (x1, y1, z1, r1, m1) in zip(pts, pts[1:]):
                c.fine_segment((x0, y0, z0), (x1, y1, z1), 0.5 * (r0 + r1), "Part", m1)

    elif acc_id == "acc_witch_hat":
        # 大きな魔導士とんがり三角帽（髪の上にすっぽり乗る）
        # 広いつば（八角面取り円盤）
        c.chamfer_block(12, 14, 47, 36, 35, 48.5, "Part", M_PRI, chamfer_xy=3, bias=0.06)
        # 帯＆正面金バックル
        c.chamfer_block(17, 19, 48.5, 31, 30, 50.5, "Part", M_ACC, chamfer_xy=2, bias=0.16)
        c.fine_box(45, 36, 97, 51, 39, 101, "Part", M_MET, bias=0.22)
        c.fine_box(47, 35, 98, 49, 37, 100, "Part", MODULAR_FIXED_ID["wpn_glow"])
        # 先端がやや後ろへ曲がる円錐とんがり帽
        for step in range(18):
            t = step / 17.0
            z = 100.0 + step * 1.45
            y = 48.0 + 9.0 * (t ** 1.7)
            x = 48.0 + 3.0 * (t ** 2.0)
            rad = 11.0 * (1.0 - 0.85 * t)
            c.fine_box(x - rad, y - rad, z, x + rad, y + rad, z + 2.0, "Part", M_PRI, bias=0.12 * t)

    elif acc_id == "acc_knight_helm":
        # 顔と瞳を隠さない凛々しい騎士オープンヘルム＋羽根クレスト
        c.fine_box(29, 36, 86, 67, 63, 97, "Part", M_MET, bias=0.10)
        c.chamfer_block(16, 19, 48, 32, 31, 50, "Part", M_MET, chamfer_xy=2, bias=0.18)
        # 顔面・内部くり抜き
        c.carve_fine(33, 35, 67, 63, 58, 92, "Part")
        # 眉庇（ひさし）＆頬ガード
        c.fine_box(32, 34, 85, 64, 38, 88, "Part", M_ACC, bias=0.22)
        c.fine_box(47, 34, 81, 49, 37, 87, "Part", M_ACC, bias=0.22)
        c.fine_box(29, 40, 72, 33, 52, 87, "Part", M_MET)
        c.fine_box(63, 40, 72, 67, 52, 87, "Part", M_MET)
        # 頭頂の真っ赤/アクセント羽根クレスト
        c.fine_box(46, 40, 99, 50, 62, 105, "Part", M_PRI, bias=0.14)
        c.fine_box(46, 52, 103, 50, 69, 108, "Part", M_PRI, bias=0.20)
        c.fine_box(46, 62, 95, 50, 71, 104, "Part", M_ACC, bias=0.12)

    elif acc_id == "acc_circlet":
        # 額に輝く宝石付き黄金サークレット／ティアラ
        c.fine_box(31, 35, 84, 65, 38, 87, "Part", M_ACC, bias=0.20)
        c.fine_box(31, 37, 84, 34, 59, 87, "Part", M_ACC, bias=0.14)
        c.fine_box(62, 37, 84, 65, 59, 87, "Part", M_ACC, bias=0.14)
        # ティアラ冠装飾＋中央魔石
        c.fine_box(42, 34, 86, 54, 37, 90, "Part", M_ACC, bias=0.24)
        c.fine_box(45, 34, 89, 51, 37, 93, "Part", M_ACC, bias=0.28)
        c.fine_box(46, 33, 85, 50, 36, 90, "Part", MODULAR_FIXED_ID["wpn_glow"])

    elif acc_id == "acc_cat_ears":
        # ぴょこんと可愛いケモ耳（外側＝髪色連動、内側＝アクセント）
        for sign in (-1, 1):
            ex = 48 + sign * 12
            c.fine_box(ex - 5, 43, 94, ex + 5, 51, 100, "Part", M_HAIR, bias=0.10)
            c.fine_box(ex - 4, 44, 100, ex + 4, 50, 105, "Part", M_HAIR, bias=0.16)
            c.fine_box(ex - 2, 45, 105, ex + 2, 49, 109, "Part", M_HAIR, bias=0.22)
            # 内耳（正面）
            c.fine_box(ex - 2, 42, 96, ex + 2, 45, 103, "Part", M_ACC, bias=0.20)
            # 小さな耳リボン
            if sign > 0:
                c.fine_box(ex + 3, 43, 95, ex + 7, 47, 99, "Part", M_PRI, bias=0.16)

    elif acc_id == "acc_halo_crown":
        # 王族・聖騎士風の黄金王冠＋背後に浮かぶ光輪ヘイロー
        c.fine_box(36, 39, 96, 60, 57, 101, "Part", M_ACC, bias=0.22)
        c.carve_fine(39, 42, 96, 57, 54, 101, "Part")
        for px, py in ((37, 40), (48, 39), (58, 40), (37, 55), (58, 55), (48, 56)):
            c.fine_box(px - 1, py - 1, 101, px + 2, py + 2, 106, "Part", M_ACC, bias=0.26)
        c.fine_box(46, 38, 98, 50, 40, 102, "Part", MODULAR_FIXED_ID["wpn_glow"])
        # 頭上に浮く発光リング（ヘイロー）
        for deg in range(0, 360, 15):
            rad = np.deg2rad(deg)
            hx = 48.0 + 13.0 * np.cos(rad)
            hy = 52.0 + 11.0 * np.sin(rad)
            c.fine_box(hx - 1.2, hy - 1.2, 111, hx + 1.2, hy + 1.2, 113, "Part", MODULAR_FIXED_ID["wpn_glow"])

    return paint_shaded_colors(c, MODULAR_INDEX, MODULAR_RAMPS, MODULAR_FIXED_ID)


def build_back_part(back_id: str) -> np.ndarray:
    c = _make_part_canvas()
    if back_id == "back_hero_cape":
        # 勇者の堂々たるロングマント（肩留め＋流れる裾＋金縁）
        c.fine_box(36, 48, 60, 60, 56, 64, "Part", M_PRI, bias=0.08)
        c.fine_box(37, 42, 60, 41, 49, 64, "Part", M_ACC, bias=0.22)
        c.fine_box(55, 42, 60, 59, 49, 64, "Part", M_ACC, bias=0.22)
        for iz in range(14, 62):
            t = (62 - iz) / 48.0
            hw = 11.0 + 8.5 * t
            y0 = 54 + int(round(10.5 * (t ** 1.15)))
            y1 = y0 + 3
            c.fine_box(48 - hw, y0, iz, 48 + hw, y1, iz + 1, "Part", M_PRI, bias=-0.08 * t)
            if iz <= 18:
                c.paint_fine(48 - hw, y0, iz, 48 + hw, y1, iz + 1, "Part", M_ACC, bias=0.18)

    elif back_id == "back_shoulder_cloak":
        # 旅人のアシンメトリー肩掛けケープ＋喉元ブローチ
        c.fine_box(36, 41, 58, 60, 56, 64, "Part", M_PRI, bias=0.06)
        c.carve_fine(41, 41, 58, 55, 53, 64, "Part")
        c.fine_box(46, 39, 59, 50, 42, 63, "Part", M_ACC, bias=0.22)
        c.fine_box(47, 38, 60, 49, 40, 62, "Part", MODULAR_FIXED_ID["wpn_glow"])
        for iz in range(30, 60):
            t = (60 - iz) / 30.0
            x0 = 33 - int(round(4.0 * t))
            x1 = 56 + int(round(3.0 * t))
            y0 = 53 + int(round(7.0 * t))
            c.fine_box(x0, y0, iz, x1, y0 + 3, iz + 1, "Part", M_PRI)
            if iz <= 32:
                c.paint_fine(x0, y0, iz, x1, y0 + 3, iz + 1, "Part", M_ACC, bias=0.16)

    elif back_id == "back_angel_wings":
        # 純白／発光羽根の多層天使の翼（左右対称で大きく展開）
        for sign in (-1, 1):
            # 主翼の骨格アーチ
            pts = [
                (48 + sign * 4, 55, 56),
                (48 + sign * 14, 60, 66),
                (48 + sign * 26, 64, 72),
                (48 + sign * 34, 67, 68),
            ]
            for a, b in zip(pts, pts[1:]):
                c.fine_segment(a, b, 2.4, "Part", MODULAR_FIXED_ID["wpn_l"])
            # 羽根列（外から内へ 7 枚の長羽根）
            for k in range(7):
                u = k / 6.0
                sx = 48 + sign * (9 + 23 * u)
                sy = 57 + 9 * u
                sz = 61 + 10 * np.sin(u * np.pi * 0.85)
                ex = sx + sign * (5 + 6 * u)
                ey = sy + 4 + 3 * u
                ez = sz - (18 + 14 * u)
                mat = MODULAR_FIXED_ID["wpn_glow"] if k >= 5 else MODULAR_FIXED_ID["wpn_l"]
                c.fine_segment((sx, sy, sz), (ex, ey, ez), 2.1 - 0.4 * u, "Part", mat)

    elif back_id == "back_demon_wings":
        # 鋭利な骨組み＆翼膜の悪魔・竜翼
        for sign in (-1, 1):
            root = (48 + sign * 4, 55, 56)
            elbow = (48 + sign * 18, 62, 70)
            tip1 = (48 + sign * 34, 68, 74)
            tip2 = (48 + sign * 30, 68, 56)
            tip3 = (48 + sign * 20, 64, 42)
            # 骨組み＆爪棘
            for a, b, r in ((root, elbow, 2.2), (elbow, tip1, 1.9), (elbow, tip2, 1.6), (elbow, tip3, 1.5)):
                c.fine_segment(a, b, r, "Part", M_SEC)
            c.fine_segment(elbow, (48 + sign * 18, 60, 77), 1.6, "Part", M_ACC)
            # 翼膜（PRI＋縁 ACCENT）
            for u in np.linspace(0.15, 0.95, 11):
                p_top = (1 - u) * np.array(elbow) + u * np.array(tip1)
                p_bot = (1 - u) * np.array(tip3) + u * np.array(tip2)
                c.fine_segment(p_top, p_bot, 1.5, "Part", M_PRI)
                c.fine_segment(root, p_bot, 1.4, "Part", M_PRI)

    elif back_id == "back_quiver":
        # 狩人の背負い革矢筒＋羽根矢 5 本
        c.fine_segment((56, 56, 62), (42, 57, 40), 3.6, "Part", M_MET)
        c.fine_segment((55, 55, 60), (52, 56, 55), 4.0, "Part", M_ACC)
        # 飛び出す羽根矢
        for ox, oy in ((-2, -1), (0, 0), (2, -1), (-1, 2), (1, 2)):
            c.fine_segment((56 + ox, 56 + oy, 62), (61 + ox, 57 + oy, 72), 0.9, "Part", M_SEC)
            c.fine_box(59 + ox, 56 + oy, 69, 63 + ox, 59 + oy, 73, "Part", M_ACC, bias=0.20)

    return paint_shaded_colors(c, MODULAR_INDEX, MODULAR_RAMPS, MODULAR_FIXED_ID)


def build_weapon_r_part(wpn_id: str) -> np.ndarray:
    """Hand_R グリップ (25, 47, 40) を基準に前方・上向きへ伸びる右手武器。"""
    c = _make_part_canvas(shape=(96, 112, 128))
    gx, gy, gz = 25, 47, 40

    if wpn_id == "wpn_broadsword":
        # 王道ブロードソード（前方斜め上へ凛々しく構える）
        c.fine_segment((gx, gy + 5, gz - 3), (gx, gy - 4, gz + 3), 1.6, "Part", M_MET)
        c.fine_box(gx - 2, gy + 4, gz - 5, gx + 2, gy + 8, gz - 1, "Part", M_ACC, bias=0.20)  # 柄頭
        c.fine_box(gx - 6, gy - 6, gz + 1, gx + 6, gy - 2, gz + 5, "Part", M_ACC, bias=0.22)  # 十字鍔
        c.fine_box(gx - 1, gy - 7, gz + 2, gx + 2, gy - 4, gz + 4, "Part", MODULAR_FIXED_ID["wpn_glow"])
        # 刀身（長さ ~44 vox）
        c.fine_segment((gx, gy - 5, gz + 4), (gx, gy - 32, gz + 26), 2.3, "Part", M_WPN)
        c.fine_segment((gx, gy - 32, gz + 26), (gx, gy - 40, gz + 33), 1.3, "Part", MODULAR_FIXED_ID["wpn_l"])

    elif wpn_id == "wpn_greatsword":
        # 豪快な大剣（バスタード／クレイモア級！）
        c.fine_segment((gx, gy + 8, gz - 6), (gx, gy - 4, gz + 3), 1.9, "Part", M_MET)
        c.fine_box(gx - 3, gy + 7, gz - 8, gx + 3, gy + 11, gz - 3, "Part", M_ACC, bias=0.20)
        c.fine_box(gx - 9, gy - 7, gz + 1, gx + 9, gy - 2, gz + 6, "Part", M_ACC, bias=0.22)
        c.fine_segment((gx, gy - 5, gz + 4), (gx, gy - 38, gz + 34), 3.6, "Part", M_WPN)
        # 中央の輝く魔力溝（フラー）
        c.fine_segment((gx, gy - 7, gz + 6), (gx, gy - 32, gz + 28), 1.4, "Part", MODULAR_FIXED_ID["wpn_glow"])
        c.fine_segment((gx, gy - 38, gz + 34), (gx, gy - 48, gz + 43), 1.8, "Part", MODULAR_FIXED_ID["wpn_l"])

    elif wpn_id == "wpn_katana":
        # 反りのある長太刀（細身・優美な曲線刃）
        c.fine_segment((gx, gy + 9, gz - 6), (gx, gy - 3, gz + 2), 1.4, "Part", M_PRI)
        c.fine_box(gx - 4, gy - 5, gz + 1, gx + 4, gy - 2, gz + 5, "Part", M_ACC, bias=0.24)  # 円鍔
        pts = [
            (gx, gy - 4, gz + 3),
            (gx, gy - 16, gz + 12),
            (gx, gy - 30, gz + 23),
            (gx, gy - 42, gz + 36),
            (gx, gy - 48, gz + 45),
        ]
        for a, b in zip(pts[:-1], pts[1:]):
            c.fine_segment(a, b, 1.5, "Part", M_WPN)
        # 刃紋ハイライト
        c.fine_segment((gx, gy - 18, gz + 14), (gx, gy - 46, gz + 43), 0.9, "Part", MODULAR_FIXED_ID["wpn_glow"])

    elif wpn_id == "wpn_spear":
        # 長槍・ハルバード（石突〜長柄〜飾り房〜鋭利な大穂先）
        c.fine_segment((gx, gy + 26, gz - 18), (gx, gy - 34, gz + 28), 1.4, "Part", M_MET)
        c.fine_box(gx - 2, gy + 25, gz - 20, gx + 2, gy + 29, gz - 16, "Part", M_ACC, bias=0.20)
        # 穂先付け根の赤い房飾り
        c.fine_box(gx - 3, gy - 33, gz + 24, gx + 3, gy - 28, gz + 29, "Part", M_ACC, bias=0.18)
        # 槍穂先＋ハルバード小刃
        c.fine_segment((gx, gy - 34, gz + 28), (gx, gy - 44, gz + 36), 2.8, "Part", M_WPN)
        c.fine_segment((gx, gy - 44, gz + 36), (gx, gy - 54, gz + 45), 1.3, "Part", MODULAR_FIXED_ID["wpn_glow"])
        c.fine_box(gx - 2, gy - 39, gz + 26, gx + 2, gy - 32, gz + 36, "Part", M_WPN)

    elif wpn_id == "wpn_battleaxe":
        # 両刃バトルアックス（重厚な柄＋左右へ張り出す三日月刃）
        c.fine_segment((gx, gy + 14, gz - 10), (gx, gy - 28, gz + 24), 1.7, "Part", M_MET)
        c.fine_box(gx - 3, gy - 27, gz + 20, gx + 3, gy - 21, gz + 26, "Part", M_ACC, bias=0.20)
        # 両刃（上下に広がる斧頭）
        for dz in (-1, 1):
            c.fine_segment((gx, gy - 24, gz + 22), (gx, gy - 30, gz + 22 + dz * 11), 3.4, "Part", M_WPN)
            c.fine_segment((gx, gy - 28, gz + 22 + dz * 6), (gx, gy - 34, gz + 22 + dz * 12), 2.0, "Part", MODULAR_FIXED_ID["wpn_l"])
        # 先端スパイク
        c.fine_segment((gx, gy - 28, gz + 24), (gx, gy - 36, gz + 31), 1.6, "Part", MODULAR_FIXED_ID["wpn_glow"])

    elif wpn_id == "wpn_magic_staff":
        # 大魔導杖（長柄＋三日月黄金ヘッド＋中央に浮かぶ発光魔石）
        c.fine_segment((gx, gy + 24, gz - 18), (gx, gy - 26, gz + 22), 1.5, "Part", M_MET)
        # 黄金三日月ヘッド
        hc = (gx, gy - 31, gz + 27)
        for deg in range(-120, 150, 20):
            rad = np.deg2rad(deg)
            px = hc[0]
            py = hc[1] - 7.0 * np.cos(rad)
            pz = hc[2] + 7.0 * np.sin(rad)
            c.fine_box(px - 1.8, py - 1.8, pz - 1.8, px + 1.8, py + 1.8, pz + 1.8, "Part", M_ACC, bias=0.22)
        # 中央に輝く大魔石クリスタル
        c.fine_box(hc[0] - 3, hc[1] - 3, hc[2] - 3, hc[0] + 3, hc[1] + 3, hc[2] + 3, "Part", MODULAR_FIXED_ID["wpn_glow"])
        c.fine_box(hc[0] - 2, hc[1] - 2, hc[2] - 5, hc[0] + 2, hc[1] + 2, hc[2] + 5, "Part", MODULAR_FIXED_ID["wpn_glow"])

    elif wpn_id == "wpn_dagger":
        # 盗賊の鋭い短剣・ダガー
        c.fine_segment((gx, gy + 4, gz - 2), (gx, gy - 3, gz + 2), 1.4, "Part", M_MET)
        c.fine_box(gx - 4, gy - 5, gz + 1, gx + 4, gy - 2, gz + 4, "Part", M_ACC, bias=0.20)
        c.fine_segment((gx, gy - 4, gz + 3), (gx, gy - 18, gz + 12), 2.1, "Part", M_WPN)
        c.fine_segment((gx, gy - 18, gz + 12), (gx, gy - 24, gz + 16), 1.1, "Part", MODULAR_FIXED_ID["wpn_glow"])

    return paint_shaded_colors(c, MODULAR_INDEX, MODULAR_RAMPS, MODULAR_FIXED_ID)


def build_offhand_l_part(off_id: str) -> np.ndarray:
    """Hand_L グリップ (71, 47, 40) を基準にした左手装備（盾・魔導書・弓・左手短剣）。"""
    c = _make_part_canvas(shape=(112, 112, 128))
    gx, gy, gz = 71, 47, 40

    if off_id == "off_kite_shield":
        # 騎士の紋章入り大型カイトシールド（左腕外側＋正面防御）
        sx = gx + 5
        for iz in range(gz - 14, gz + 16):
            t = (iz - (gz - 14)) / 30.0  # 0=下端尖り, 1=上端広い
            half_w = 2.0 + 9.0 * (t ** 0.55)
            c.fine_box(sx - 2, gy - half_w, iz, sx + 2, gy + half_w, iz + 1, "Part", M_PRI)
            # 金属縁取り
            c.paint_fine(sx - 2, gy - half_w, iz, sx + 2, gy - half_w + 2, iz + 1, "Part", M_MET, bias=0.14)
            c.paint_fine(sx - 2, gy + half_w - 2, iz, sx + 2, gy + half_w, iz + 1, "Part", M_MET, bias=0.14)
            if iz >= gz + 14:
                c.paint_fine(sx - 2, gy - half_w, iz, sx + 2, gy + half_w, iz + 1, "Part", M_MET, bias=0.18)
        # 中央の黄金十字紋章
        c.fine_box(sx + 1, gy - 2, gz - 8, sx + 3, gy + 2, gz + 11, "Part", M_ACC, bias=0.22)
        c.fine_box(sx + 1, gy - 7, gz + 1, sx + 3, gy + 7, gz + 5, "Part", M_ACC, bias=0.22)
        c.fine_box(sx + 2, gy - 1, gz + 2, sx + 4, gy + 1, gz + 4, "Part", MODULAR_FIXED_ID["wpn_glow"])

    elif off_id == "off_round_shield":
        # 戦士のラウンドシールド（丸盾＋中央金属ボス）
        sx = gx + 5
        rad = 11.5
        for dy in range(-12, 13):
            for dz in range(-12, 13):
                d = np.hypot(dy, dz)
                if d <= rad:
                    mat = M_MET if d >= rad - 2.3 else M_PRI
                    c.fine_box(sx - 2, gy + dy, gz + dz, sx + 2, gy + dy + 1, gz + dz + 1, "Part", mat)
        c.fine_box(sx + 1, gy - 3, gz - 3, sx + 4, gy + 3, gz + 3, "Part", M_ACC, bias=0.24)

    elif off_id == "off_grimoire":
        # 魔導士の開いた魔導書グリモワール（表紙＋輝く魔法陣ページ）
        bx, by, bz = gx + 1, gy - 6, gz + 4
        # 左ページ＆右ページ（V字に開く）
        c.fine_segment((bx, by, bz), (bx - 8, by - 2, bz + 3), 1.6, "Part", M_PRI)
        c.fine_segment((bx, by, bz), (bx + 8, by - 2, bz + 3), 1.6, "Part", M_PRI)
        for dy in range(-5, 6):
            c.fine_segment((bx, by + dy, bz), (bx - 7, by + dy, bz + 3), 1.2, "Part", M_PRI)
            c.fine_segment((bx, by + dy, bz), (bx + 7, by + dy, bz + 3), 1.2, "Part", M_PRI)
            c.fine_segment((bx, by + dy, bz + 1.5), (bx - 6, by + dy, bz + 4), 0.9, "Part", MODULAR_FIXED_ID["wpn_l"])
            c.fine_segment((bx, by + dy, bz + 1.5), (bx + 6, by + dy, bz + 4), 0.9, "Part", MODULAR_FIXED_ID["wpn_l"])
        # ページ中央から浮かぶ魔法光球
        c.fine_box(bx - 2, by - 2, bz + 5, bx + 2, by + 2, bz + 9, "Part", MODULAR_FIXED_ID["wpn_glow"])
        # 背表紙の金金具
        c.fine_box(bx - 1, by - 6, bz - 2, bx + 2, by + 6, bz + 1, "Part", M_ACC, bias=0.22)

    elif off_id == "off_longbow":
        # 狩人の左手垂直構えロングボウ（優雅な反り弓＋ピンと張った弓弦）
        pts = [
            (gx, gy - 1, gz - 24),
            (gx, gy - 7, gz - 14),
            (gx, gy - 9, gz),
            (gx, gy - 7, gz + 14),
            (gx, gy - 1, gz + 24),
        ]
        for a, b in zip(pts[:-1], pts[1:]):
            c.fine_segment(a, b, 1.7, "Part", M_MET)
        # グリップ巻き＆先端の金飾
        c.fine_box(gx - 2, gy - 11, gz - 3, gx + 2, gy - 7, gz + 3, "Part", M_ACC, bias=0.20)
        c.fine_box(gx - 2, gy - 3, gz + 22, gx + 2, gy + 1, gz + 26, "Part", M_ACC, bias=0.22)
        c.fine_box(gx - 2, gy - 3, gz - 26, gx + 2, gy + 1, gz - 22, "Part", M_ACC, bias=0.22)
        # 弓弦（細く発光する白銀弦）
        c.fine_segment((gx, gy - 1, gz - 23), (gx, gy - 1, gz + 23), 0.65, "Part", MODULAR_FIXED_ID["wpn_l"])

    elif off_id == "off_parry_dagger":
        # 二刀流用の左手ダガー／ショートソード
        c.fine_segment((gx, gy + 4, gz - 2), (gx, gy - 4, gz + 2), 1.4, "Part", M_MET)
        c.fine_box(gx - 5, gy - 6, gz + 1, gx + 5, gy - 2, gz + 4, "Part", M_ACC, bias=0.20)
        c.fine_segment((gx, gy - 4, gz + 3), (gx, gy - 22, gz + 15), 2.1, "Part", M_WPN)
        c.fine_segment((gx, gy - 22, gz + 15), (gx, gy - 29, gz + 20), 1.1, "Part", MODULAR_FIXED_ID["wpn_glow"])

    return paint_shaded_colors(c, MODULAR_INDEX, MODULAR_RAMPS, MODULAR_FIXED_ID)


# ============================================================================
# 静的パーツ GLB 出力（ボーンピボット厳密原点基準＋パレット方式＋Khronos 0/0）
# ============================================================================
def normalize_part_glb_to_pivot(glb_path: Path, pivot_vox: tuple[float, float, float], vox_per_meter: float = VOX_PER_METER):
    """Froxel の raw 静的 GLB をボーンピボット原点基準 & 1/vox_per_meter スケールへ厳密変換する。"""
    px, py, pz = pivot_vox
    # Froxel raw 座標は (raw_x, raw_y, raw_z) = (vox_x, vox_z, -vox_y)
    ox, oy, oz = px, pz, -py
    s = 1.0 / float(vox_per_meter)

    gltf = pygltflib.GLTF2().load(str(glb_path))
    bin_data = bytearray(gltf.binary_blob())
    touched = set()

    for mesh in gltf.meshes:
        for prim in mesh.primitives:
            ai = prim.attributes.POSITION
            if ai in touched:
                continue
            touched.add(ai)
            acc = gltf.accessors[ai]
            bv = gltf.bufferViews[acc.bufferView]
            boff = (bv.byteOffset or 0) + (acc.byteOffset or 0)
            stride = bv.byteStride or 12
            mn = np.array([1e9, 1e9, 1e9], dtype=np.float32)
            mx = np.array([-1e9, -1e9, -1e9], dtype=np.float32)
            for i in range(acc.count):
                off = boff + i * stride
                x, y, z = struct.unpack_from("<fff", bin_data, off)
                nx = float((x - ox) * s)
                ny = float((y - oy) * s)
                nz = float((z - oz) * s)
                struct.pack_into("<fff", bin_data, off, nx, ny, nz)
                v = np.array([nx, ny, nz], dtype=np.float32)
                mn = np.minimum(mn, v)
                mx = np.maximum(mx, v)
            acc.min = [float(v) for v in mn]
            acc.max = [float(v) for v in mx]

    # NEAREST + CLAMP_TO_EDGE サンプラーを焼き込み
    if not gltf.samplers:
        gltf.samplers = [pygltflib.Sampler(magFilter=9728, minFilter=9728, wrapS=33071, wrapT=33071)]
    else:
        for smp in gltf.samplers:
            smp.magFilter = 9728
            smp.minFilter = 9728
            smp.wrapS = 33071
            smp.wrapT = 33071
    for tex in (gltf.textures or []):
        tex.sampler = 0

    gltf.set_binary_blob(bytes(bin_data))
    gltf.save(str(glb_path))


def export_static_modular_part_glb(
    out_path: Path,
    grid: np.ndarray,
    pivot_vox: tuple[float, float, float],
) -> dict:
    """単体モジュラーパーツをパレット方式 GLB として出力し、Khronos 0/0 を検証する。"""
    out_path.parent.mkdir(parents=True, exist_ok=True)
    entries = [
        {"index": MODULAR_INDEX[name], "color": "#{:02x}{:02x}{:02x}".format(*rgb)}
        for name, rgb in MODULAR_PALETTE.items()
    ]
    with TemporaryDirectory(prefix="modpart_", dir=out_path.parent) as work:
        vox_path = Path(work) / "part.vox"
        client = FroxelMcpClient()
        try:
            client.call("set_palette", {"entries": entries})
            client.call("set_object", {"index": 0, "name": out_path.stem})
            voxels = np.column_stack((*np.nonzero(grid), grid[grid != 0])).tolist()
            assert len(voxels) > 0, f"Empty voxel grid for {out_path.name}"
            for start in range(0, len(voxels), 5000):
                client.call("set_voxels", {"cells": voxels[start:start + 5000], "space": "world"})
            client.call("save_file", {"path": str(vox_path)})
        finally:
            client.close()
        run_froxel([
            str(FROXEL_EXE), "run", "export_mesh",
            "--input", str(vox_path),
            "--path", str(out_path),
            "--merge", "true",
            "--split-objects", "false",
        ])
    normalize_part_glb_to_pivot(out_path, pivot_vox)
    metrics = inspect_glb_deep(out_path.resolve())
    if metrics["khronos_errors"] or metrics["khronos_warnings"] or not metrics["normals_valid"]:
        sample = run_khronos_validator(out_path.resolve()).get("sampleErrors", [])
        raise RuntimeError(f"Part GLB validation failed for {out_path.name}: {metrics} | {sample}")
    return {
        "voxels": int(np.count_nonzero(grid)),
        "triangles": metrics["triangles"],
        "khronos_errors": metrics["khronos_errors"],
        "khronos_warnings": metrics["khronos_warnings"],
    }


def build_all(out_dir: Path):
    t0 = time.perf_counter()
    glb_dir = out_dir / "glb"
    glb_dir.mkdir(parents=True, exist_ok=True)

    bones, clips = load_modular_skeleton_and_clips()

    body_specs = [
        ("adventurer_f", "Adventurer (F)"),
        ("adventurer_m", "Adventurer (M)"),
        ("knight_plate", "Heavy Knight"),
        ("mage_robe",    "Archmage Robe"),
        ("ranger_coat",  "Forest Ranger"),
        ("rogue_vest",   "Shadow Rogue"),
    ]
    hair_specs = [
        ("hair_bob",       "Bob Cut"),
        ("hair_short",     "Short Crop"),
        ("hair_long",      "Long Straight"),
        ("hair_ponytail",  "High Ponytail"),
        ("hair_twintails", "Twintails"),
        ("hair_spiky",     "Hero Spiky"),
        ("hair_hime",      "Hime Cut"),
    ]
    head_acc_specs = [
        ("acc_oni_horns",   "Oni Horns"),
        ("acc_witch_hat",   "Witch Hat"),
        ("acc_knight_helm", "Knight Helm"),
        ("acc_circlet",     "Royal Circlet"),
        ("acc_cat_ears",    "Cat Ears"),
        ("acc_halo_crown",  "Crown & Halo"),
    ]
    back_specs = [
        ("back_hero_cape",      "Hero Long Cape"),
        ("back_shoulder_cloak", "Traveler Cloak"),
        ("back_angel_wings",    "Angel Wings"),
        ("back_demon_wings",    "Demon Wings"),
        ("back_quiver",         "Hunter Quiver"),
    ]
    weapon_r_specs = [
        ("wpn_broadsword",  "Broadsword",   2),
        ("wpn_greatsword",  "Greatsword",   2),
        ("wpn_katana",      "Crimson Katana", 2),
        ("wpn_spear",       "War Halberd",  2),
        ("wpn_battleaxe",   "Battle Axe",   2),
        ("wpn_magic_staff", "Arcane Staff", 3),
        ("wpn_dagger",      "Rogue Dagger", 2),
    ]
    offhand_l_specs = [
        ("off_kite_shield",  "Kite Shield",  -1),
        ("off_round_shield", "Round Shield", -1),
        ("off_grimoire",     "Grimoire",      3),
        ("off_longbow",      "Hunter Longbow", 4),
        ("off_parry_dagger", "Parry Dagger", -1),
    ]

    catalog = {
        "schema_version": "1.0",
        "vox_per_meter": VOX_PER_METER,
        "bodies": [],
        "hairs": [],
        "head_accs": [{"id": "none", "label": "None", "path": ""}],
        "backs": [{"id": "none", "label": "None", "path": ""}],
        "weapons_r": [{"id": "none", "label": "Unarmed", "path": "", "anim_clip": 2}],
        "offhands_l": [{"id": "none", "label": "None", "path": "", "anim_clip": -1}],
    }

    print(f"=== Building {len(body_specs)} Modular Rigged Job Bodies (5 clips each) ===")
    for bid, label in body_specs:
        parts = build_body_parts(bid)
        p = glb_dir / f"body_{bid}.glb"
        m = export_rigged_humanoid_glb(
            p, parts, MODULAR_PALETTE, MODULAR_INDEX, bones, clips,
            vox_per_meter=VOX_PER_METER, tile_vox=TILE_VOX,
        )
        rel = p.relative_to(ROOT).as_posix()
        catalog["bodies"].append({"id": bid, "label": label, "path": rel, "triangles": m["triangles"]})
        print(f"  [OK] body_{bid}.glb ({m['triangles']} tris, Khronos 0/0)")

    print(f"=== Building {len(hair_specs)} Hair Parts (Head bone pivot) ===")
    for hid, label in hair_specs:
        p = glb_dir / f"{hid}.glb"
        m = export_static_modular_part_glb(p, build_hair_part(hid), BONE_PIVOTS["Head"])
        catalog["hairs"].append({"id": hid, "label": label, "path": p.relative_to(ROOT).as_posix(), **m})
        print(f"  [OK] {p.name} ({m['triangles']} tris, Khronos 0/0)")

    print(f"=== Building {len(head_acc_specs)} Head Accessory Parts (Head bone pivot) ===")
    for aid, label in head_acc_specs:
        p = glb_dir / f"{aid}.glb"
        m = export_static_modular_part_glb(p, build_head_acc_part(aid), BONE_PIVOTS["Head"])
        catalog["head_accs"].append({"id": aid, "label": label, "path": p.relative_to(ROOT).as_posix(), **m})
        print(f"  [OK] {p.name} ({m['triangles']} tris, Khronos 0/0)")

    print(f"=== Building {len(back_specs)} Back / Cape / Wing Parts (Spine bone pivot) ===")
    for bkid, label in back_specs:
        p = glb_dir / f"{bkid}.glb"
        m = export_static_modular_part_glb(p, build_back_part(bkid), BONE_PIVOTS["Spine"])
        catalog["backs"].append({"id": bkid, "label": label, "path": p.relative_to(ROOT).as_posix(), **m})
        print(f"  [OK] {p.name} ({m['triangles']} tris, Khronos 0/0)")

    print(f"=== Building {len(weapon_r_specs)} Right-Hand Weapons (Hand_R bone pivot) ===")
    for wid, label, clip_idx in weapon_r_specs:
        p = glb_dir / f"{wid}.glb"
        m = export_static_modular_part_glb(p, build_weapon_r_part(wid), BONE_PIVOTS["Hand_R"])
        catalog["weapons_r"].append({"id": wid, "label": label, "path": p.relative_to(ROOT).as_posix(), "anim_clip": clip_idx, **m})
        print(f"  [OK] {p.name} ({m['triangles']} tris, Khronos 0/0)")

    print(f"=== Building {len(offhand_l_specs)} Left-Hand Offhands (Hand_L bone pivot) ===")
    for oid, label, clip_idx in offhand_l_specs:
        p = glb_dir / f"{oid}.glb"
        m = export_static_modular_part_glb(p, build_offhand_l_part(oid), BONE_PIVOTS["Hand_L"])
        catalog["offhands_l"].append({"id": oid, "label": label, "path": p.relative_to(ROOT).as_posix(), "anim_clip": clip_idx, **m})
        print(f"  [OK] {p.name} ({m['triangles']} tris, Khronos 0/0)")

    cat_path = out_dir / "catalog.json"
    cat_path.write_text(json.dumps(catalog, indent=2, ensure_ascii=False), encoding="utf-8")
    elapsed = time.perf_counter() - t0
    total_glbs = len(body_specs) + len(hair_specs) + len(head_acc_specs) + len(back_specs) + len(weapon_r_specs) + len(offhand_l_specs)
    print(f"=== DONE: {total_glbs} modular GLBs built & Khronos-validated in {elapsed:.1f}s -> {cat_path} ===")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="outputs/char_creator")
    args = ap.parse_args()
    build_all(ROOT / args.out)
