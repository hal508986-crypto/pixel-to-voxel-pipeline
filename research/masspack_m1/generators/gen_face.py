"""顔バリエーション量産ジェネレータ（12種＋A/B実験候補）。

内部的には「目(eye_style) / 眉(brow_style) / 口(mouth_style) / 頬・年齢ニュアンス(cheek_style)」の
4部品パラメータで宣言的に定義し、出力時にP2/P3互換の一体型Paint方式(.npz/.vxpart)へコンパイルする。
これにより「量産・編集時の分割効率」と「ランタイムのスロット数維持・64px視認性」を両立する。
"""
from __future__ import annotations

from typing import Any, Dict, List, Tuple

import numpy as np

from common import SparsePartBuilder, _front_surface_y, build_masspack_meta
from core.asset_io import PartVoxelData
from core.base_ref import SPACE_BODY_WORLD
from core.palette import (
    MAT_EYE,
    MAT_EYE_WHITE,
    MAT_FIXED,
    MAT_SKIN,
    PAL_BLUSH,
    PAL_BROW_D,
    PAL_EYE_BRIGHT,
    PAL_EYE_DARK,
    PAL_EYE_IRIS,
    PAL_EYE_IRIS_D,
    PAL_EYE_WHITE,
    PAL_MOUTH_D,
    PAL_MOUTH_M,
    PAL_SEAM_DARK,
)


FACE_SPECS: List[Dict[str, Any]] = [
    {
        "asset_id": "face_001",
        "category": "face",
        "slot": "face",
        "display_name": "柔和な顔 / Gentle Warm Face",
        "display_name_en": "Gentle Warm",
        "compose_mode": "paint",
        "priority": 10,
        "generator_module": "generators.gen_face",
        "generator_fn": "build_face_from_spec",
        "params": {"eye_style": "droopy_round", "brow_style": "soft_drop", "mouth_style": "warm_smile", "cheek_style": "soft_blush"},
        "style_tags": ["gentle", "warm", "friendly", "everyday"],
        "silhouette_tags": ["round_eye", "soft_brow"],
        "interference_tags": ["paint_zero_clip"],
        "compatible_with": ["all_hair", "all_headwear", "all_outfit"],
        "incompatible_with": [],
        "recommended_jobs": ["villager", "farmer", "cleric"],
        "authoring_round": "Final",
        "status": "final",
        "ab_decision": {
            "round1_winner": "R1-C",
            "adopted_reason": "目尻1vox下がりの丸目＋大きめハイライトで64pxでも優しい印象が一目で判別可能。",
            "rejected_summary": "R1-Aの4x4小型目は64pxで表情が潰れ、R1-Bの二重まつげ＋鼻影はノイズ化したため不採用。",
        },
    },
    {
        "asset_id": "face_002",
        "category": "face",
        "slot": "face",
        "display_name": "真面目な顔 / Earnest Serious Face",
        "display_name_en": "Earnest Serious",
        "compose_mode": "paint",
        "priority": 10,
        "generator_module": "generators.gen_face",
        "generator_fn": "build_face_from_spec",
        "params": {"eye_style": "standard_clear", "brow_style": "firm_straight", "mouth_style": "firm_line", "cheek_style": "none"},
        "style_tags": ["serious", "earnest", "reliable", "everyday"],
        "silhouette_tags": ["clear_eye", "straight_brow"],
        "interference_tags": ["paint_zero_clip"],
        "compatible_with": ["all_hair", "all_headwear", "all_outfit"],
        "incompatible_with": [],
        "recommended_jobs": ["artisan", "guard", "merchant", "villager"],
        "authoring_round": "Final",
        "status": "final",
        "ab_decision": {
            "round1_winner": "R1-C",
            "adopted_reason": "水平の太め眉と一文字口で実直な職人・衛兵・町人の普段顔として汎用性が極めて高い。",
            "rejected_summary": "眉を2vox厚にした案は怒り顔に見えすぎたため1vox直線眉へ収束。",
        },
    },
    {
        "asset_id": "face_003",
        "category": "face",
        "slot": "face",
        "display_name": "活発な顔 / Lively Energetic Face",
        "display_name_en": "Lively Energetic",
        "compose_mode": "paint",
        "priority": 10,
        "generator_module": "generators.gen_face",
        "generator_fn": "build_face_from_spec",
        "params": {"eye_style": "bright_wide", "brow_style": "arched_high", "mouth_style": "open_grin", "cheek_style": "soft_blush"},
        "style_tags": ["active", "youthful", "bright", "everyday"],
        "silhouette_tags": ["large_eye", "open_smile"],
        "interference_tags": ["paint_zero_clip"],
        "compatible_with": ["all_hair", "all_headwear", "all_outfit"],
        "incompatible_with": [],
        "recommended_jobs": ["adventurer", "traveler", "villager"],
        "authoring_round": "Final",
        "status": "final",
        "ab_decision": {
            "round1_winner": "R1-C",
            "adopted_reason": "縦5voxの明るい瞳と2段開きの笑顔で若者・見習い冒険者の活発さを64pxでも維持。",
            "rejected_summary": "口を横に6vox広げた案は叫び顔に見えたため4vox幅の朗らかな口へ調整。",
        },
    },
    {
        "asset_id": "face_004",
        "category": "face",
        "slot": "face",
        "display_name": "クールな顔 / Cool Composed Face",
        "display_name_en": "Cool Composed",
        "compose_mode": "paint",
        "priority": 10,
        "generator_module": "generators.gen_face",
        "generator_fn": "build_face_from_spec",
        "params": {"eye_style": "narrow_cool", "brow_style": "flat_low", "mouth_style": "small_neutral", "cheek_style": "none"},
        "style_tags": ["cool", "composed", "calm", "everyday"],
        "silhouette_tags": ["narrow_eye", "low_brow"],
        "interference_tags": ["paint_zero_clip"],
        "compatible_with": ["all_hair", "all_headwear", "all_outfit"],
        "incompatible_with": [],
        "recommended_jobs": ["traveler", "merchant", "guard", "adventurer"],
        "authoring_round": "Final",
        "status": "final",
        "ab_decision": {
            "round1_winner": "R1-C",
            "adopted_reason": "3vox高の涼やかな細目と低め直線眉で落ち着いたクール印象を明確化。",
            "rejected_summary": "2vox高の極細目は64pxで閉眼に見えたため3vox高（虹彩2段+上まぶた）へ修正。",
        },
    },
    {
        "asset_id": "face_005",
        "category": "face",
        "slot": "face",
        "display_name": "眠たげな顔 / Sleepy Half-Lidded Face",
        "display_name_en": "Sleepy Half-Lidded",
        "compose_mode": "paint",
        "priority": 10,
        "generator_module": "generators.gen_face",
        "generator_fn": "build_face_from_spec",
        "params": {"eye_style": "half_lidded", "brow_style": "relaxed_drop", "mouth_style": "small_soft", "cheek_style": "none"},
        "style_tags": ["sleepy", "relaxed", "mellow", "everyday"],
        "silhouette_tags": ["heavy_lid", "small_mouth"],
        "interference_tags": ["paint_zero_clip"],
        "compatible_with": ["all_hair", "all_headwear", "all_outfit"],
        "incompatible_with": [],
        "recommended_jobs": ["villager", "farmer", "cleric", "artisan"],
        "authoring_round": "Final",
        "status": "final",
        "ab_decision": {
            "round1_winner": "R1-C",
            "adopted_reason": "厚め上まぶた＋下寄り虹彩＋緩やかな下がり眉で、クール顔と差別化された眠たげ感を表現。",
            "rejected_summary": "ハイライトを完全に消した案は生気が無さすぎたため1vox弱ハイライトを残した。",
        },
    },
    {
        "asset_id": "face_006",
        "category": "face",
        "slot": "face",
        "display_name": "勝気な顔 / Spirited Confident Face",
        "display_name_en": "Spirited Confident",
        "compose_mode": "paint",
        "priority": 10,
        "generator_module": "generators.gen_face",
        "generator_fn": "build_face_from_spec",
        "params": {"eye_style": "sharp_upturned", "brow_style": "angled_up", "mouth_style": "smirk_confident", "cheek_style": "none"},
        "style_tags": ["spirited", "confident", "sharp", "everyday"],
        "silhouette_tags": ["upturned_eye", "angled_brow"],
        "interference_tags": ["paint_zero_clip"],
        "compatible_with": ["all_hair", "all_headwear", "all_outfit"],
        "incompatible_with": [],
        "recommended_jobs": ["adventurer", "guard", "artisan", "merchant"],
        "authoring_round": "Final",
        "status": "final",
        "ab_decision": {
            "round1_winner": "R1-C",
            "adopted_reason": "つり目アーチと斜め上がり眉＋片側微上げの口角で頼もしい勝気さを表現。",
            "rejected_summary": "目尻を3vox上げた案は悪役感が強すぎたため2vox上昇に抑制。",
        },
    },
    {
        "asset_id": "face_007",
        "category": "face",
        "slot": "face",
        "display_name": "おっとりした顔 / Serene Mild Face",
        "display_name_en": "Serene Mild",
        "compose_mode": "paint",
        "priority": 10,
        "generator_module": "generators.gen_face",
        "generator_fn": "build_face_from_spec",
        "params": {"eye_style": "soft_oval", "brow_style": "high_gentle", "mouth_style": "tiny_smile", "cheek_style": "warm_blush"},
        "style_tags": ["serene", "mild", "polite", "everyday"],
        "silhouette_tags": ["oval_eye", "high_brow"],
        "interference_tags": ["paint_zero_clip"],
        "compatible_with": ["all_hair", "all_headwear", "all_outfit"],
        "incompatible_with": [],
        "recommended_jobs": ["villager", "cleric", "merchant"],
        "authoring_round": "Final",
        "status": "final",
        "ab_decision": {
            "round1_winner": "R1-C",
            "adopted_reason": "高めの細アーチ眉と控えめな小微笑みで、柔和顔より上品でおっとりした空気感を分離。",
            "rejected_summary": "チークを3vox幅にした案は赤面しすぎたため2vox控えめ配置へ調整。",
        },
    },
    {
        "asset_id": "face_008",
        "category": "face",
        "slot": "face",
        "display_name": "朴訥な顔 / Simple Honest Face",
        "display_name_en": "Simple Honest",
        "compose_mode": "paint",
        "priority": 10,
        "generator_module": "generators.gen_face",
        "generator_fn": "build_face_from_spec",
        "params": {"eye_style": "dot_sturdy", "brow_style": "thick_honest", "mouth_style": "plain_line", "cheek_style": "none"},
        "style_tags": ["rustic", "honest", "plain", "everyday"],
        "silhouette_tags": ["compact_eye", "thick_brow"],
        "interference_tags": ["paint_zero_clip"],
        "compatible_with": ["all_hair", "all_headwear", "all_outfit"],
        "incompatible_with": [],
        "recommended_jobs": ["farmer", "artisan", "villager"],
        "authoring_round": "Final",
        "status": "final",
        "ab_decision": {
            "round1_winner": "R1-C",
            "adopted_reason": "丸みのある素朴な瞳としっかり眉で農民・木工職人に馴染む朴訥さを実現。",
            "rejected_summary": "白目を完全省略したドット目案はパレット瞳色が活かされないため白目1列を保持。",
        },
    },
    {
        "asset_id": "face_009",
        "category": "face",
        "slot": "face",
        "display_name": "元気な顔 / Cheerful Bright Face",
        "display_name_en": "Cheerful Bright",
        "compose_mode": "paint",
        "priority": 10,
        "generator_module": "generators.gen_face",
        "generator_fn": "build_face_from_spec",
        "params": {"eye_style": "sparkle_round", "brow_style": "arched_medium", "mouth_style": "cheerful_smile", "cheek_style": "warm_blush"},
        "style_tags": ["cheerful", "youthful", "friendly", "everyday"],
        "silhouette_tags": ["sparkle_eye", "wide_smile"],
        "interference_tags": ["paint_zero_clip"],
        "compatible_with": ["all_hair", "all_headwear", "all_outfit"],
        "incompatible_with": [],
        "recommended_jobs": ["villager", "adventurer", "merchant"],
        "authoring_round": "Final",
        "status": "final",
        "ab_decision": {
            "round1_winner": "R1-C",
            "adopted_reason": "ダブルキャッチライトの丸目と口角上げ笑顔で若々しい元気な印象を64pxでも確保。",
            "rejected_summary": "下まつげ追加案は黒潰れしたため上まつげのみ明快に強調。",
        },
    },
    {
        "asset_id": "face_010",
        "category": "face",
        "slot": "face",
        "display_name": "聡明な顔 / Intelligent Calm Face",
        "display_name_en": "Intelligent Calm",
        "compose_mode": "paint",
        "priority": 10,
        "generator_module": "generators.gen_face",
        "generator_fn": "build_face_from_spec",
        "params": {"eye_style": "almond_sharp", "brow_style": "sleek_arch", "mouth_style": "polite_smile", "cheek_style": "none"},
        "style_tags": ["intelligent", "scholarly", "refined", "everyday"],
        "silhouette_tags": ["almond_eye", "sleek_brow"],
        "interference_tags": ["paint_zero_clip"],
        "compatible_with": ["all_hair", "all_headwear", "all_outfit"],
        "incompatible_with": [],
        "recommended_jobs": ["merchant", "cleric", "traveler"],
        "authoring_round": "Final",
        "status": "final",
        "ab_decision": {
            "round1_winner": "R1-C",
            "adopted_reason": "端正なアーモンド目と細アーチ眉で学者・商人・僧職向けの知的な普段顔を表現。",
            "rejected_summary": "目幅を狭めた案はクール顔と重複したため横幅6voxを維持し上まつげ形状で差別化。",
        },
    },
    {
        "asset_id": "face_011",
        "category": "face",
        "slot": "face",
        "display_name": "落ち着いた壮年顔 / Mature Seasoned Face",
        "display_name_en": "Mature Seasoned",
        "compose_mode": "paint",
        "priority": 10,
        "generator_module": "generators.gen_face",
        "generator_fn": "build_face_from_spec",
        "params": {"eye_style": "mature_steady", "brow_style": "thick_steady", "mouth_style": "firm_wide", "cheek_style": "mature_cheek"},
        "style_tags": ["mature", "adult", "steady", "everyday"],
        "silhouette_tags": ["steady_eye", "mature_brow"],
        "interference_tags": ["paint_zero_clip"],
        "compatible_with": ["all_hair", "all_headwear", "all_outfit"],
        "incompatible_with": [],
        "recommended_jobs": ["artisan", "merchant", "guard", "farmer"],
        "authoring_round": "Final",
        "status": "final",
        "ab_decision": {
            "round1_winner": "R1-C",
            "adopted_reason": "目尻の控えめな陰影と太めの安定眉で、3頭身デフォルメを崩さずに大人・壮年の年齢差を付与。",
            "rejected_summary": "頬に長い皺線を入れた案は汚れに見えたため目尻下1voxの抑制的陰影に変更。",
        },
    },
    {
        "asset_id": "face_012",
        "category": "face",
        "slot": "face",
        "display_name": "凛々しい衛兵顔 / Resolute Guard Face",
        "display_name_en": "Resolute Guard",
        "compose_mode": "paint",
        "priority": 10,
        "generator_module": "generators.gen_face",
        "generator_fn": "build_face_from_spec",
        "params": {"eye_style": "focused_sharp", "brow_style": "resolute_slope", "mouth_style": "stern_line", "cheek_style": "none"},
        "style_tags": ["resolute", "guard", "stern", "everyday"],
        "silhouette_tags": ["sharp_eye", "stern_brow"],
        "interference_tags": ["paint_zero_clip"],
        "compatible_with": ["all_hair", "all_headwear", "all_outfit"],
        "incompatible_with": [],
        "recommended_jobs": ["guard", "adventurer", "artisan"],
        "authoring_round": "Final",
        "status": "final",
        "ab_decision": {
            "round1_winner": "R1-C",
            "adopted_reason": "視線の強い切れ長瞳と凛々しい傾斜眉で衛兵・熟練冒険者の引き締まった印象を実現。",
            "rejected_summary": "眉間を完全に繋いだ案は不自然だったため1vox間隔を空けて緊張感を維持。",
        },
    },
]


def _paint_front(b: SparsePartBuilder, head_occ: np.ndarray, x: int, z: int, mat_id: int, fixed_pal: int) -> None:
    y0 = _front_surface_y(head_occ, x, z)
    if y0 is not None and head_occ[x, y0, z]:
        b.set_vox(SPACE_BODY_WORLD, x, y0, z, "Head", mat_id, bias=0.0, fixed_pal=fixed_pal)


def _draw_eye_and_brow(
    b: SparsePartBuilder,
    head_occ: np.ndarray,
    eye_style: str,
    brow_style: str,
    cheek_style: str,
) -> None:
    for side, x_start in (("R", 38), ("L", 52)):
        for dx in range(6):
            # dx=0: outer corner, dx=5: inner corner
            x = (x_start + dx) if side == "R" else (x_start + 5 - dx)

            # --- EYE ---
            if eye_style == "droopy_round":
                z_drop = -1 if dx <= 1 else 0
                _paint_front(b, head_occ, x, 87 + z_drop, MAT_EYE, PAL_EYE_DARK)
                if dx in (2, 3, 4):
                    _paint_front(b, head_occ, x, 88, MAT_EYE, PAL_EYE_DARK)
                if dx in (0, 1):
                    for z in range(82, 87 + z_drop):
                        _paint_front(b, head_occ, x, z, MAT_EYE_WHITE, PAL_EYE_WHITE)
                else:
                    for z, p in ((86, PAL_EYE_IRIS_D), (85, PAL_EYE_IRIS), (84, PAL_EYE_IRIS), (83, PAL_EYE_BRIGHT), (82, PAL_EYE_BRIGHT)):
                        _paint_front(b, head_occ, x, z, MAT_EYE, p)
                if dx == 4:
                    _paint_front(b, head_occ, x, 86, MAT_EYE_WHITE, PAL_EYE_WHITE)
                    _paint_front(b, head_occ, x, 85, MAT_EYE_WHITE, PAL_EYE_WHITE)

            elif eye_style == "standard_clear":
                lash_z = 88 if dx in (1, 2, 3, 4) else 87
                _paint_front(b, head_occ, x, lash_z, MAT_EYE, PAL_EYE_DARK)
                if dx <= 4:
                    _paint_front(b, head_occ, x, 87, MAT_EYE, PAL_EYE_DARK)
                if dx in (0, 1):
                    for z in range(83, 87):
                        _paint_front(b, head_occ, x, z, MAT_EYE_WHITE, PAL_EYE_WHITE)
                else:
                    for z, p in ((86, PAL_EYE_IRIS_D), (85, PAL_EYE_IRIS_D if dx in (3, 4) else PAL_EYE_IRIS), (84, PAL_EYE_IRIS), (83, PAL_EYE_BRIGHT)):
                        _paint_front(b, head_occ, x, z, MAT_EYE, p)
                if dx == 4:
                    _paint_front(b, head_occ, x, 86, MAT_EYE_WHITE, PAL_EYE_WHITE)

            elif eye_style == "bright_wide":
                lash_z = 89 if dx in (2, 3, 4) else 88
                _paint_front(b, head_occ, x, lash_z, MAT_EYE, PAL_EYE_DARK)
                if dx in (1, 2, 3, 4):
                    _paint_front(b, head_occ, x, 88, MAT_EYE, PAL_EYE_DARK)
                if dx in (0, 1):
                    for z in range(83, 88):
                        _paint_front(b, head_occ, x, z, MAT_EYE_WHITE, PAL_EYE_WHITE)
                else:
                    for z, p in ((87, PAL_EYE_IRIS_D), (86, PAL_EYE_IRIS), (85, PAL_EYE_IRIS), (84, PAL_EYE_BRIGHT), (83, PAL_EYE_BRIGHT)):
                        _paint_front(b, head_occ, x, z, MAT_EYE, p)
                if dx == 4:
                    _paint_front(b, head_occ, x, 87, MAT_EYE_WHITE, PAL_EYE_WHITE)
                    _paint_front(b, head_occ, x, 86, MAT_EYE_WHITE, PAL_EYE_WHITE)

            elif eye_style == "narrow_cool":
                _paint_front(b, head_occ, x, 86, MAT_EYE, PAL_EYE_DARK)
                if dx in (1, 2, 3, 4):
                    _paint_front(b, head_occ, x, 87, MAT_EYE, PAL_EYE_DARK)
                if dx in (0, 1):
                    _paint_front(b, head_occ, x, 85, MAT_EYE_WHITE, PAL_EYE_WHITE)
                    _paint_front(b, head_occ, x, 84, MAT_EYE_WHITE, PAL_EYE_WHITE)
                else:
                    _paint_front(b, head_occ, x, 85, MAT_EYE, PAL_EYE_IRIS_D)
                    _paint_front(b, head_occ, x, 84, MAT_EYE, PAL_EYE_IRIS)
                    if dx in (3, 4):
                        _paint_front(b, head_occ, x, 84, MAT_EYE, PAL_EYE_BRIGHT)
                if dx == 4:
                    _paint_front(b, head_occ, x, 85, MAT_EYE_WHITE, PAL_EYE_WHITE)

            elif eye_style == "half_lidded":
                # Heavy upper lid z=86..87, relaxed lower iris z=83..85
                _paint_front(b, head_occ, x, 86, MAT_EYE, PAL_EYE_DARK)
                if dx in (1, 2, 3, 4):
                    _paint_front(b, head_occ, x, 87, MAT_EYE, PAL_EYE_DARK)
                if dx in (0, 1):
                    for z in (83, 84, 85):
                        _paint_front(b, head_occ, x, z, MAT_EYE_WHITE, PAL_EYE_WHITE)
                else:
                    _paint_front(b, head_occ, x, 85, MAT_EYE, PAL_EYE_DARK)
                    _paint_front(b, head_occ, x, 84, MAT_EYE, PAL_EYE_IRIS)
                    _paint_front(b, head_occ, x, 83, MAT_EYE, PAL_EYE_BRIGHT)
                if dx == 3:
                    _paint_front(b, head_occ, x, 84, MAT_EYE_WHITE, PAL_EYE_WHITE)

            elif eye_style == "sharp_upturned":
                z_lift = 2 if dx == 0 else (1 if dx == 1 else 0)
                _paint_front(b, head_occ, x, 87 + z_lift, MAT_EYE, PAL_EYE_DARK)
                if dx <= 3:
                    _paint_front(b, head_occ, x, 86 + z_lift, MAT_EYE, PAL_EYE_DARK)
                if dx in (0, 1):
                    for z in range(84 + (1 if dx == 0 else 0), 86 + z_lift):
                        _paint_front(b, head_occ, x, z, MAT_EYE_WHITE, PAL_EYE_WHITE)
                else:
                    for z, p in ((86, PAL_EYE_DARK), (85, PAL_EYE_IRIS_D), (84, PAL_EYE_IRIS), (83, PAL_EYE_BRIGHT)):
                        _paint_front(b, head_occ, x, z, MAT_EYE, p)
                if dx == 4:
                    _paint_front(b, head_occ, x, 85, MAT_EYE_WHITE, PAL_EYE_WHITE)

            elif eye_style == "soft_oval":
                if dx in (1, 2, 3, 4):
                    _paint_front(b, head_occ, x, 88, MAT_EYE, PAL_EYE_DARK)
                if dx in (0, 5):
                    _paint_front(b, head_occ, x, 87, MAT_EYE, PAL_EYE_DARK)
                if dx == 0:
                    for z in (84, 85, 86):
                        _paint_front(b, head_occ, x, z, MAT_EYE_WHITE, PAL_EYE_WHITE)
                elif dx == 1:
                    for z in (83, 84, 85, 86, 87):
                        _paint_front(b, head_occ, x, z, MAT_EYE_WHITE, PAL_EYE_WHITE)
                else:
                    for z, p in ((87, PAL_EYE_IRIS_D), (86, PAL_EYE_IRIS), (85, PAL_EYE_IRIS), (84, PAL_EYE_BRIGHT), (83, PAL_EYE_BRIGHT)):
                        _paint_front(b, head_occ, x, z, MAT_EYE, p)
                if dx == 4:
                    _paint_front(b, head_occ, x, 87, MAT_EYE_WHITE, PAL_EYE_WHITE)

            elif eye_style == "dot_sturdy":
                # Honest compact sturdy eye (dx=1..4)
                if dx in (1, 2, 3, 4):
                    _paint_front(b, head_occ, x, 87, MAT_EYE, PAL_EYE_DARK)
                    if dx == 1:
                        for z in (84, 85, 86):
                            _paint_front(b, head_occ, x, z, MAT_EYE_WHITE, PAL_EYE_WHITE)
                    else:
                        _paint_front(b, head_occ, x, 86, MAT_EYE, PAL_EYE_DARK)
                        _paint_front(b, head_occ, x, 85, MAT_EYE, PAL_EYE_IRIS_D)
                        _paint_front(b, head_occ, x, 84, MAT_EYE, PAL_EYE_IRIS)
                    if dx == 3:
                        _paint_front(b, head_occ, x, 86, MAT_EYE_WHITE, PAL_EYE_WHITE)

            elif eye_style == "sparkle_round":
                lash_z = 88 if dx in (1, 2, 3, 4) else 87
                _paint_front(b, head_occ, x, lash_z, MAT_EYE, PAL_EYE_DARK)
                if dx in (0, 1):
                    for z in range(83, 87):
                        _paint_front(b, head_occ, x, z, MAT_EYE_WHITE, PAL_EYE_WHITE)
                else:
                    for z, p in ((87, PAL_EYE_IRIS_D), (86, PAL_EYE_IRIS), (85, PAL_EYE_IRIS), (84, PAL_EYE_BRIGHT), (83, PAL_EYE_BRIGHT)):
                        _paint_front(b, head_occ, x, z, MAT_EYE, p)
                if dx == 4:
                    _paint_front(b, head_occ, x, 87, MAT_EYE_WHITE, PAL_EYE_WHITE)
                if dx == 2:
                    _paint_front(b, head_occ, x, 84, MAT_EYE_WHITE, PAL_EYE_WHITE)

            elif eye_style == "almond_sharp":
                lash_z = 88 if dx in (1, 2, 3) else 87
                _paint_front(b, head_occ, x, lash_z, MAT_EYE, PAL_EYE_DARK)
                if dx in (0, 1):
                    for z in (84, 85, 86):
                        _paint_front(b, head_occ, x, z, MAT_EYE_WHITE, PAL_EYE_WHITE)
                else:
                    for z, p in ((87, PAL_EYE_DARK), (86, PAL_EYE_IRIS_D), (85, PAL_EYE_IRIS), (84, PAL_EYE_BRIGHT)):
                        _paint_front(b, head_occ, x, z, MAT_EYE, p)
                if dx == 4:
                    _paint_front(b, head_occ, x, 86, MAT_EYE_WHITE, PAL_EYE_WHITE)

            elif eye_style == "mature_steady":
                _paint_front(b, head_occ, x, 87, MAT_EYE, PAL_EYE_DARK)
                if dx in (0, 1):
                    for z in (84, 85, 86):
                        _paint_front(b, head_occ, x, z, MAT_EYE_WHITE, PAL_EYE_WHITE)
                else:
                    for z, p in ((86, PAL_EYE_DARK), (85, PAL_EYE_IRIS_D), (84, PAL_EYE_IRIS)):
                        _paint_front(b, head_occ, x, z, MAT_EYE, p)
                if dx == 4:
                    _paint_front(b, head_occ, x, 86, MAT_EYE_WHITE, PAL_EYE_WHITE)

            elif eye_style == "focused_sharp":
                z_lift = 1 if dx <= 1 else 0
                _paint_front(b, head_occ, x, 87 + z_lift, MAT_EYE, PAL_EYE_DARK)
                _paint_front(b, head_occ, x, 86 + z_lift, MAT_EYE, PAL_EYE_DARK)
                if dx in (0, 1):
                    for z in (84, 85):
                        _paint_front(b, head_occ, x, z, MAT_EYE_WHITE, PAL_EYE_WHITE)
                else:
                    for z, p in ((85, PAL_EYE_IRIS_D), (84, PAL_EYE_IRIS), (83, PAL_EYE_BRIGHT)):
                        _paint_front(b, head_occ, x, z, MAT_EYE, p)
                if dx == 4:
                    _paint_front(b, head_occ, x, 85, MAT_EYE_WHITE, PAL_EYE_WHITE)

            # --- BROW ---
            if brow_style == "soft_drop" and dx in (1, 2, 3, 4):
                bz = 89 if dx == 1 else (90 if dx <= 3 else 91)
                _paint_front(b, head_occ, x, bz, MAT_FIXED, PAL_BROW_D)
            elif brow_style == "firm_straight" and dx in (0, 1, 2, 3, 4):
                _paint_front(b, head_occ, x, 90, MAT_FIXED, PAL_BROW_D)
            elif brow_style == "arched_high" and dx in (1, 2, 3, 4):
                bz = 92 if dx in (2, 3) else 91
                _paint_front(b, head_occ, x, bz, MAT_FIXED, PAL_BROW_D)
            elif brow_style == "flat_low" and dx in (0, 1, 2, 3, 4):
                _paint_front(b, head_occ, x, 89, MAT_FIXED, PAL_BROW_D)
            elif brow_style == "relaxed_drop" and dx in (0, 1, 2, 3):
                bz = 89 if dx <= 1 else 90
                _paint_front(b, head_occ, x, bz, MAT_FIXED, PAL_BROW_D)
            elif brow_style == "angled_up" and dx in (0, 1, 2, 3, 4):
                bz = 91 if dx <= 1 else (90 if dx <= 3 else 89)
                _paint_front(b, head_occ, x, bz, MAT_FIXED, PAL_BROW_D)
            elif brow_style == "high_gentle" and dx in (1, 2, 3, 4):
                bz = 92 if dx in (2, 3) else 91
                _paint_front(b, head_occ, x, bz, MAT_FIXED, PAL_BROW_D)
            elif brow_style == "thick_honest" and dx in (0, 1, 2, 3, 4):
                _paint_front(b, head_occ, x, 90, MAT_FIXED, PAL_BROW_D)
                if dx in (1, 2, 3):
                    _paint_front(b, head_occ, x, 91, MAT_FIXED, PAL_BROW_D)
            elif brow_style == "arched_medium" and dx in (1, 2, 3, 4):
                bz = 91 if dx in (2, 3) else 90
                _paint_front(b, head_occ, x, bz, MAT_FIXED, PAL_BROW_D)
            elif brow_style == "sleek_arch" and dx in (0, 1, 2, 3, 4):
                bz = 91 if dx in (1, 2) else 90
                _paint_front(b, head_occ, x, bz, MAT_FIXED, PAL_BROW_D)
            elif brow_style == "thick_steady" and dx in (0, 1, 2, 3, 4):
                _paint_front(b, head_occ, x, 90, MAT_FIXED, PAL_BROW_D)
                if dx in (1, 2, 3, 4):
                    _paint_front(b, head_occ, x, 91, MAT_FIXED, PAL_BROW_D)
            elif brow_style == "resolute_slope" and dx in (0, 1, 2, 3, 4, 5):
                bz = 91 if dx <= 1 else (90 if dx <= 3 else 89)
                _paint_front(b, head_occ, x, bz, MAT_FIXED, PAL_BROW_D)

            # --- CHEEK / AGE NUANCE ---
            if cheek_style == "soft_blush" and dx in (0, 1):
                _paint_front(b, head_occ, x, 80, MAT_FIXED, PAL_BLUSH)
            elif cheek_style == "warm_blush" and dx in (0, 1):
                _paint_front(b, head_occ, x, 81, MAT_FIXED, PAL_BLUSH)
                if dx == 0:
                    _paint_front(b, head_occ, x, 80, MAT_FIXED, PAL_BLUSH)
            elif cheek_style == "mature_cheek" and dx == 0:
                # Subtle eye-corner maturity shadow (1-vox, clean at 64px)
                _paint_front(b, head_occ, x, 83, MAT_SKIN, 0)
                y0 = _front_surface_y(head_occ, x, 83)
                if y0 is not None:
                    b.set_vox(SPACE_BODY_WORLD, x, y0, 83, "Head", MAT_SKIN, bias=-0.18, fixed_pal=0)


def _draw_mouth(b: SparsePartBuilder, head_occ: np.ndarray, mouth_style: str) -> None:
    if mouth_style == "warm_smile":
        _paint_front(b, head_occ, 45, 79, MAT_FIXED, PAL_MOUTH_M)
        _paint_front(b, head_occ, 50, 79, MAT_FIXED, PAL_MOUTH_M)
        for x in (46, 47, 48, 49):
            _paint_front(b, head_occ, x, 78, MAT_FIXED, PAL_MOUTH_M)
        for x in (47, 48):
            _paint_front(b, head_occ, x, 77, MAT_FIXED, PAL_MOUTH_D)
    elif mouth_style == "firm_line":
        for x in (46, 47, 48, 49):
            _paint_front(b, head_occ, x, 78, MAT_FIXED, PAL_MOUTH_D)
    elif mouth_style == "open_grin":
        for x in (46, 47, 48, 49):
            _paint_front(b, head_occ, x, 79, MAT_FIXED, PAL_MOUTH_M)
            _paint_front(b, head_occ, x, 78, MAT_FIXED, PAL_MOUTH_D)
        for x in (47, 48):
            _paint_front(b, head_occ, x, 77, MAT_FIXED, PAL_MOUTH_M)
    elif mouth_style == "small_neutral":
        for x in (47, 48):
            _paint_front(b, head_occ, x, 78, MAT_FIXED, PAL_MOUTH_D)
    elif mouth_style == "small_soft":
        for x in (47, 48):
            _paint_front(b, head_occ, x, 78, MAT_FIXED, PAL_MOUTH_M)
    elif mouth_style == "smirk_confident":
        for x in (46, 47, 48, 49):
            _paint_front(b, head_occ, x, 78, MAT_FIXED, PAL_MOUTH_D)
        _paint_front(b, head_occ, 50, 79, MAT_FIXED, PAL_MOUTH_M)
    elif mouth_style == "tiny_smile":
        for x in (47, 48):
            _paint_front(b, head_occ, x, 78, MAT_FIXED, PAL_MOUTH_M)
        _paint_front(b, head_occ, 46, 79, MAT_FIXED, PAL_MOUTH_M)
        _paint_front(b, head_occ, 49, 79, MAT_FIXED, PAL_MOUTH_M)
    elif mouth_style == "plain_line":
        for x in (46, 47, 48, 49):
            _paint_front(b, head_occ, x, 78, MAT_FIXED, PAL_MOUTH_M)
    elif mouth_style == "cheerful_smile":
        _paint_front(b, head_occ, 45, 79, MAT_FIXED, PAL_MOUTH_D)
        _paint_front(b, head_occ, 50, 79, MAT_FIXED, PAL_MOUTH_D)
        for x in (46, 47, 48, 49):
            _paint_front(b, head_occ, x, 78, MAT_FIXED, PAL_MOUTH_D)
        for x in (47, 48):
            _paint_front(b, head_occ, x, 77, MAT_FIXED, PAL_MOUTH_M)
    elif mouth_style == "polite_smile":
        for x in (46, 47, 48, 49):
            _paint_front(b, head_occ, x, 78, MAT_FIXED, PAL_MOUTH_M)
    elif mouth_style == "firm_wide":
        for x in (45, 46, 47, 48, 49, 50):
            _paint_front(b, head_occ, x, 78, MAT_FIXED, PAL_MOUTH_D)
    elif mouth_style == "stern_line":
        for x in (46, 47, 48, 49):
            _paint_front(b, head_occ, x, 78, MAT_FIXED, PAL_MOUTH_D)
        _paint_front(b, head_occ, 45, 77, MAT_FIXED, PAL_MOUTH_D)
        _paint_front(b, head_occ, 50, 77, MAT_FIXED, PAL_MOUTH_D)


def build_face_from_spec(
    spec: Dict[str, Any],
    body_parts: Dict[str, np.ndarray],
    bone_id_map: Dict[str, int],
    body_shape: Tuple[int, int, int],
    arm_shape: Tuple[int, int, int],
) -> Tuple[Dict[str, Any], PartVoxelData]:
    b = SparsePartBuilder(body_shape, arm_shape, bone_id_map)
    head_occ = body_parts["Head"] > 0
    p = spec["params"]
    _draw_eye_and_brow(b, head_occ, p["eye_style"], p["brow_style"], p.get("cheek_style", "none"))
    _draw_mouth(b, head_occ, p["mouth_style"])

    # Optional A/B overdetail artifact (used only for rejected R1-B candidate)
    if p.get("overdetail_noise", False):
        for z in (81, 82, 83):
            _paint_front(b, head_occ, 47, z, MAT_FIXED, PAL_SEAM_DARK)
            _paint_front(b, head_occ, 48, z, MAT_FIXED, PAL_SEAM_DARK)

    vdata = b.to_part_voxel_data()
    meta = build_masspack_meta(
        spec=spec,
        vdata=vdata,
        bones=["Head"],
        coordinate_space="body_world",
        origin=[48.0, 48.0, 0.0],
        color_categories=["Eye", "EyeWhite", "FixedColor"],
        clipping_notes="Paint方式のため素体形状を変更せず、全髪型・頭装備と競合なし。",
    )
    return meta, vdata


def build_face_ab_candidates(
    body_parts: Dict[str, np.ndarray],
    bone_id_map: Dict[str, int],
    body_shape: Tuple[int, int, int],
    arm_shape: Tuple[int, int, int],
) -> Dict[str, Tuple[Dict[str, Any], PartVoxelData]]:
    """FaceカテゴリのA/B/C比較用候補（R0 / R1-A / R1-B / R1-C / R2）。"""
    cands = [
        ("r0_baseline", "R0 Baseline", {"eye_style": "standard_clear", "brow_style": "arched_medium", "mouth_style": "polite_smile", "cheek_style": "none"}),
        ("r1a_compact", "R1-A Compact (4x4)", {"eye_style": "dot_sturdy", "brow_style": "flat_low", "mouth_style": "small_neutral", "cheek_style": "none"}),
        ("r1b_overdetail", "R1-B Overdetail (Noise)", {"eye_style": "bright_wide", "brow_style": "thick_steady", "mouth_style": "open_grin", "cheek_style": "warm_blush", "overdetail_noise": True}),
        ("r1c_highcontrast", "R1-C High-Contrast (Adopted)", {"eye_style": "droopy_round", "brow_style": "soft_drop", "mouth_style": "warm_smile", "cheek_style": "soft_blush"}),
        ("r2_refined", "R2 Refined Everyday", {"eye_style": "sparkle_round", "brow_style": "arched_medium", "mouth_style": "cheerful_smile", "cheek_style": "warm_blush"}),
    ]
    out: Dict[str, Tuple[Dict[str, Any], PartVoxelData]] = {}
    for cid, label, params in cands:
        spec = {
            "asset_id": f"face_ab_{cid}",
            "category": "face",
            "slot": "face",
            "display_name": label,
            "compose_mode": "paint",
            "priority": 10,
            "generator_module": "generators.gen_face",
            "generator_fn": "build_face_from_spec",
            "params": params,
            "style_tags": ["ab_experiment"],
            "silhouette_tags": [],
            "interference_tags": [],
            "recommended_jobs": ["villager"],
            "authoring_round": cid,
            "status": "candidate",
        }
        out[cid] = build_face_from_spec(spec, body_parts, bone_id_map, body_shape, arm_shape)
    return out
