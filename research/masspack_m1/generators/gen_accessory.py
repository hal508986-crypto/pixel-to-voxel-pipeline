"""小物系16種＋A/B候補のパラメトリック量産ジェネレータ。

P2/P3ランタイムの7固定スロットと完全互換を維持しつつ、小物16種を以下の2スロットへ整理して配置する:
  - `headwear` スロット (acc_001..008, priority=60, bone=Head):
      ヘアピン、リボン、広つば帽、フード、丸メガネ、額ゴーグル、飾りイヤリング、僧職の頭巾帽
  - `back` スロット (acc_009..016, priority=70, bone=Spine/Pelvis):
      簡易マント、ショール/マフラー、斜め掛けサッチェル、腰ポーチ、作業用ツールベルト、
      行商背負い籠、僧職の首飾り、衛兵の斜め帯具
"""
from __future__ import annotations

from typing import Any, Dict, List, Tuple

import numpy as np

from common import SparsePartBuilder, _dilate_xy, add_tube_chain, build_masspack_meta
from core.asset_io import PartVoxelData
from core.base_ref import SPACE_BODY_WORLD
from core.palette import (
    MAT_ACCENT,
    MAT_FIXED,
    MAT_LEATHER,
    MAT_METAL,
    MAT_PRIMARY_CLOTH,
    MAT_SECONDARY_CLOTH,
    PAL_GEM_CYAN,
    PAL_GEM_GOLD,
    PAL_GEM_RED,
)

# High-volume / tall hair IDs that conflict with tight hats/hoods
_HIGH_VOL_HAIR = ["hair_002", "hair_014", "hair_017", "hair_019", "hair_022", "hair_023", "hair_wavy_short"]
_LONG_BACK_HAIR = ["hair_011", "hair_012", "hair_013", "hair_020"]
_HOOD_CONFLICT_HAIR = sorted(set(_HIGH_VOL_HAIR + _LONG_BACK_HAIR + ["hair_015", "hair_016", "hair_018", "hair_021"]))

ACCESSORY_SPECS: List[Dict[str, Any]] = [
    # --- HEADWEAR SLOT (8: acc_001..008) ---
    {
        "asset_id": "acc_001", "category": "accessory", "slot": "headwear",
        "display_name": "サイドヘアピン / Side Hairpin", "display_name_en": "Side Hairpin",
        "compose_mode": "attachment", "priority": 60,
        "generator_module": "generators.gen_accessory", "generator_fn": "build_accessory_from_spec",
        "params": {"kind": "hairpin"},
        "style_tags": ["hair_acc", "subtle", "villager", "youth"],
        "silhouette_tags": ["side_accent_pin"],
        "interference_tags": ["hair_universal"],
        "compatible_with": ["all_hair", "all_outfit"],
        "incompatible_with": [],
        "recommended_jobs": ["villager", "merchant", "cleric"],
        "authoring_round": "Final", "status": "final",
        "ab_decision": {"round1_winner": "R1-C", "adopted_reason": "前髪左寄りに2-vox幅＋宝石アクセントで配置し、髪型を潰さず96/128pxで可愛らしい差分を付与。", "rejected_summary": "1-vox極細ピンは96pxでも視認不能だったため2-vox厚へ視認性改善。"},
    },
    {
        "asset_id": "acc_002", "category": "accessory", "slot": "headwear",
        "display_name": "サイドリボン / Side Hair Ribbon", "display_name_en": "Hair Ribbon",
        "compose_mode": "attachment", "priority": 60,
        "generator_module": "generators.gen_accessory", "generator_fn": "build_accessory_from_spec",
        "params": {"kind": "ribbon"},
        "style_tags": ["hair_acc", "ribbon", "villager", "youth"],
        "silhouette_tags": ["asymmetric_bow", "readable_64px"],
        "interference_tags": ["hair_wide_compat"],
        "compatible_with": ["all_hair", "all_outfit"],
        "incompatible_with": ["hair_019"],
        "recommended_jobs": ["villager", "merchant", "adventurer"],
        "authoring_round": "Final", "status": "final",
        "ab_decision": {"round1_winner": "R1-C", "adopted_reason": "頭頂右斜め配置の立体リボンで64px遠景でも確実に読める低コスト差別化を実現。", "rejected_summary": "ツインお団子(hair_019)と位置が重複するため非互換指定。"},
    },
    {
        "asset_id": "acc_003", "category": "accessory", "slot": "headwear",
        "display_name": "農民の広つば帽 / Wide-Brim Field Hat", "display_name_en": "Wide-Brim Hat",
        "compose_mode": "attachment", "priority": 60,
        "generator_module": "generators.gen_accessory", "generator_fn": "build_accessory_from_spec",
        "params": {"kind": "wide_hat"},
        "style_tags": ["hat", "farmer", "traveler", "silhouette_strong"],
        "silhouette_tags": ["wide_brim_disc", "strong_64px"],
        "interference_tags": ["hat_crown_cover"],
        "compatible_with": ["hat_friendly_hair", "all_outfit"],
        "incompatible_with": list(_HIGH_VOL_HAIR),
        "recommended_jobs": ["farmer", "traveler", "villager"],
        "authoring_round": "Final", "status": "final",
        "ab_decision": {"round1_winner": "R1-C", "adopted_reason": "クォータービュー64pxで最も視認性が高い広つば帽。高ボリューム髪型7種を明示非互換化。", "rejected_summary": "つば半径+8voxの巨大帽は肩幅を超え群衆で隣接キャラと重なったため+5voxに収束。"},
    },
    {
        "asset_id": "acc_004", "category": "accessory", "slot": "headwear",
        "display_name": "旅人の布フード / Traveler Cloth Hood", "display_name_en": "Traveler Hood",
        "compose_mode": "attachment", "priority": 60,
        "generator_module": "generators.gen_accessory", "generator_fn": "build_accessory_from_spec",
        "params": {"kind": "hood"},
        "style_tags": ["hood", "traveler", "cleric", "silhouette_strong"],
        "silhouette_tags": ["hooded_cowl", "pointed_back"],
        "interference_tags": ["hood_full_cover"],
        "compatible_with": ["short_hair", "bob_hair", "all_outfit"],
        "incompatible_with": list(_HOOD_CONFLICT_HAIR),
        "recommended_jobs": ["traveler", "cleric", "adventurer"],
        "authoring_round": "Final", "status": "final",
        "ab_decision": {"round1_winner": "R1-C", "adopted_reason": "顔を覆いすぎず後頭部に三角フード輪郭を作ることで旅人・巡礼僧の空気感を即確立。", "rejected_summary": "長髪・束ね髪との貫通を完全に防ぐため対象髪型を非互換リストへ登録。"},
    },
    {
        "asset_id": "acc_005", "category": "accessory", "slot": "headwear",
        "display_name": "丸メガネ / Round Spectacles", "display_name_en": "Round Glasses",
        "compose_mode": "attachment", "priority": 60,
        "generator_module": "generators.gen_accessory", "generator_fn": "build_accessory_from_spec",
        "params": {"kind": "glasses"},
        "style_tags": ["eyewear", "scholar", "merchant", "artisan", "unisex"],
        "silhouette_tags": ["front_glasses_frame"],
        "interference_tags": ["hair_universal"],
        "compatible_with": ["all_hair", "all_face", "all_outfit"],
        "incompatible_with": [],
        "recommended_jobs": ["merchant", "cleric", "artisan", "villager"],
        "authoring_round": "Final", "status": "final",
        "ab_decision": {"round1_winner": "R1-C", "adopted_reason": "目の周囲を1-vox金属フレームで囲み瞳を隠さずに知性・商人・学者属性を追加。", "rejected_summary": "レンズを不透明白塗りにした案は顔バリエーションを潰したためフレームのみ中抜き採用。"},
    },
    {
        "asset_id": "acc_006", "category": "accessory", "slot": "headwear",
        "display_name": "職人の額ゴーグル / Artisan Forehead Goggles", "display_name_en": "Artisan Goggles",
        "compose_mode": "attachment", "priority": 60,
        "generator_module": "generators.gen_accessory", "generator_fn": "build_accessory_from_spec",
        "params": {"kind": "goggles"},
        "style_tags": ["artisan", "traveler", "goggles", "unisex"],
        "silhouette_tags": ["twin_lens_forehead", "readable_64px"],
        "interference_tags": ["forehead_band"],
        "compatible_with": ["all_hair", "all_outfit"],
        "incompatible_with": ["hair_022"],
        "recommended_jobs": ["artisan", "adventurer", "traveler"],
        "authoring_round": "Final", "status": "final",
        "ab_decision": {"round1_winner": "R1-C", "adopted_reason": "額配置の革帯＋左右金属レンズ＋シアン反射で職人・冒険者の差別化に極めて有効。", "rejected_summary": "目上に装着する案は顔が見えなくなったため額載せ方式を採用。"},
    },
    {
        "asset_id": "acc_007", "category": "accessory", "slot": "headwear",
        "display_name": "飾りイヤリング / Drop Gem Earrings", "display_name_en": "Drop Earrings",
        "compose_mode": "attachment", "priority": 60,
        "generator_module": "generators.gen_accessory", "generator_fn": "build_accessory_from_spec",
        "params": {"kind": "earrings"},
        "style_tags": ["jewelry", "merchant", "villager", "subtle"],
        "silhouette_tags": ["side_ear_drops"],
        "interference_tags": ["hair_universal"],
        "compatible_with": ["all_hair", "all_outfit"],
        "incompatible_with": [],
        "recommended_jobs": ["merchant", "villager", "cleric"],
        "authoring_round": "Final", "status": "final",
        "ab_decision": {"round1_winner": "R1-C", "adopted_reason": "左右耳下に2x3voxの金＋宝石ドロップを配置し、髪型を邪魔せず華やかさを追加。", "rejected_summary": "1-vox点配置案は96pxでも消失したため2-vox幅のドロップ形状へ補強。"},
    },
    {
        "asset_id": "acc_008", "category": "accessory", "slot": "headwear",
        "display_name": "僧職の頭巾帽 / Cleric Coif Cap", "display_name_en": "Cleric Coif",
        "compose_mode": "attachment", "priority": 60,
        "generator_module": "generators.gen_accessory", "generator_fn": "build_accessory_from_spec",
        "params": {"kind": "cleric_coif"},
        "style_tags": ["cleric", "hat", "calm", "unisex"],
        "silhouette_tags": ["trimmed_cap", "gold_band"],
        "interference_tags": ["hat_crown_cover"],
        "compatible_with": ["hat_friendly_hair", "all_outfit"],
        "incompatible_with": list(_HIGH_VOL_HAIR),
        "recommended_jobs": ["cleric", "merchant"],
        "authoring_round": "Final", "status": "final",
        "ab_decision": {"round1_winner": "R1-C", "adopted_reason": "金縁取りの端正な頭巾帽で僧職・学者のシルエットを64pxで即識別可能。", "rejected_summary": "背の高い司教帽案は特定ボス感が強すぎたため汎用NPC向けの控えめ高さに設定。"},
    },
    # --- BACK / BODY ACCESSORY SLOT (8: acc_009..016) ---
    {
        "asset_id": "acc_009", "category": "accessory", "slot": "back",
        "display_name": "旅人の簡易マント / Short Traveler Cloak", "display_name_en": "Short Cloak",
        "compose_mode": "attachment", "priority": 70,
        "generator_module": "generators.gen_accessory", "generator_fn": "build_accessory_from_spec",
        "params": {"kind": "short_cloak"},
        "style_tags": ["cloak", "traveler", "adventurer", "silhouette_strong"],
        "silhouette_tags": ["back_cape_drape", "strong_64px"],
        "interference_tags": ["back_cape_socket"],
        "compatible_with": ["all_outfit", "short_medium_hair"],
        "incompatible_with": [],
        "recommended_jobs": ["traveler", "adventurer", "guard"],
        "authoring_round": "Final", "status": "final",
        "ab_decision": {"round1_winner": "R1-C", "adopted_reason": "Capeソケット基準の肩留め具＋背中短マント(z=42..65)で遠景シルエット変化が絶大。", "rejected_summary": "足首までの長マントは脚アニメーションと貫通したため腰丈(z>=42)の簡易マントに統一。"},
    },
    {
        "asset_id": "acc_010", "category": "accessory", "slot": "back",
        "display_name": "肩掛けショール・マフラー / Neck Shawl Scarf", "display_name_en": "Neck Shawl",
        "compose_mode": "overlay", "priority": 70,
        "generator_module": "generators.gen_accessory", "generator_fn": "build_accessory_from_spec",
        "params": {"kind": "shawl"},
        "style_tags": ["shawl", "winter", "traveler", "villager"],
        "silhouette_tags": ["neck_wrap", "front_scarf_tail"],
        "interference_tags": ["neck_overlay"],
        "compatible_with": ["all_hair", "all_outfit"],
        "incompatible_with": [],
        "recommended_jobs": ["villager", "traveler", "farmer", "merchant"],
        "authoring_round": "Final", "status": "final",
        "ab_decision": {"round1_winner": "R1-C", "adopted_reason": "首元のAccent色巻き＋前垂れ端でどの衣装にも重ねられ、季節感と視認性を両立。", "rejected_summary": "幅広ケープ化案はマントと重複したため首周り＋前垂れのショールへ差別化。"},
    },
    {
        "asset_id": "acc_011", "category": "accessory", "slot": "back",
        "display_name": "斜め掛けサッチェル鞄 / Crossbody Satchel", "display_name_en": "Crossbody Satchel",
        "compose_mode": "attachment", "priority": 70,
        "generator_module": "generators.gen_accessory", "generator_fn": "build_accessory_from_spec",
        "params": {"kind": "satchel"},
        "style_tags": ["bag", "traveler", "merchant", "adventurer"],
        "silhouette_tags": ["diagonal_strap", "side_bag"],
        "interference_tags": ["pelvis_back_right_safe"],
        "compatible_with": ["all_hair", "all_outfit"],
        "incompatible_with": [],
        "recommended_jobs": ["traveler", "merchant", "adventurer", "villager"],
        "authoring_round": "Final", "status": "final",
        "ab_decision": {"round1_winner": "R1-C", "adopted_reason": "胸の斜め革ベルト＋背面寄り腰鞄で腕スイングと干渉せず旅人・配達人らしさを演出。", "rejected_summary": "真横腰掛け案はWalk時の前腕と衝突したためy=54..61の背面寄り配置に修正。"},
    },
    {
        "asset_id": "acc_012", "category": "accessory", "slot": "back",
        "display_name": "腰ポーチ / Waist Utility Pouch", "display_name_en": "Waist Pouch",
        "compose_mode": "attachment", "priority": 70,
        "generator_module": "generators.gen_accessory", "generator_fn": "build_accessory_from_spec",
        "params": {"kind": "waist_pouch"},
        "style_tags": ["pouch", "villager", "merchant", "practical"],
        "silhouette_tags": ["hip_pouch_pair"],
        "interference_tags": ["pelvis_back_safe"],
        "compatible_with": ["all_hair", "all_outfit"],
        "incompatible_with": [],
        "recommended_jobs": ["villager", "merchant", "adventurer", "artisan"],
        "authoring_round": "Final", "status": "final",
        "ab_decision": {"round1_winner": "R1-C", "adopted_reason": "腰背面の左右革ポーチ＋金具留め具で衣装を潰さずに汎用的な実用感を付与。", "rejected_summary": "前面中央配置案はベルトバックルを隠したため背面左右の安全域へ配置。"},
    },
    {
        "asset_id": "acc_013", "category": "accessory", "slot": "back",
        "display_name": "職人の作業用ツールベルト / Artisan Tool Belt", "display_name_en": "Tool Belt",
        "compose_mode": "overlay", "priority": 70,
        "generator_module": "generators.gen_accessory", "generator_fn": "build_accessory_from_spec",
        "params": {"kind": "tool_belt"},
        "style_tags": ["artisan", "workwear", "belt", "practical"],
        "silhouette_tags": ["hanging_hammer_tools"],
        "interference_tags": ["pelvis_overlay"],
        "compatible_with": ["all_hair", "all_outfit"],
        "incompatible_with": [],
        "recommended_jobs": ["artisan", "farmer"],
        "authoring_round": "Final", "status": "final",
        "ab_decision": {"round1_winner": "R1-C", "adopted_reason": "腰背面に小型木槌・工具ホルダーを下げ、通常シャツに組み合わせるだけで職人化可能。", "rejected_summary": "長い鋸を垂らした案は脚と干渉したためz>=34のコンパクト工具に調整。"},
    },
    {
        "asset_id": "acc_014", "category": "accessory", "slot": "back",
        "display_name": "商人の行商背負い籠 / Merchant Peddler Crate", "display_name_en": "Peddler Pack",
        "compose_mode": "attachment", "priority": 70,
        "generator_module": "generators.gen_accessory", "generator_fn": "build_accessory_from_spec",
        "params": {"kind": "merchant_pack"},
        "style_tags": ["merchant", "pack", "silhouette_strong"],
        "silhouette_tags": ["boxy_peddler_pack", "strong_64px"],
        "interference_tags": ["back_cape_socket"],
        "compatible_with": ["short_medium_hair", "all_outfit"],
        "incompatible_with": list(_LONG_BACK_HAIR),
        "recommended_jobs": ["merchant", "traveler", "farmer"],
        "authoring_round": "Final", "status": "final",
        "ab_decision": {"round1_winner": "R1-C", "adopted_reason": "商品包みを積んだ行商背負い籠で、64pxの街中群衆でも行商人を一発識別可能。", "rejected_summary": "頭上まで積み上げた案は頭回転と干渉したためz<=65のCapeソケット安全高に抑制。"},
    },
    {
        "asset_id": "acc_015", "category": "accessory", "slot": "back",
        "display_name": "僧職の首飾り・ロザリオ / Cleric Medallion Necklace", "display_name_en": "Cleric Medallion",
        "compose_mode": "attachment", "priority": 70,
        "generator_module": "generators.gen_accessory", "generator_fn": "build_accessory_from_spec",
        "params": {"kind": "necklace"},
        "style_tags": ["cleric", "jewelry", "subtle", "noble"],
        "silhouette_tags": ["chest_medallion"],
        "interference_tags": ["front_chest_safe"],
        "compatible_with": ["all_hair", "all_outfit"],
        "incompatible_with": [],
        "recommended_jobs": ["cleric", "merchant", "villager"],
        "authoring_round": "Final", "status": "final",
        "ab_decision": {"round1_winner": "R1-C", "adopted_reason": "胸中央に金チェーン＋宝石メダリオンを配置し、衣装を邪魔せず僧職・上位住民感を付与。", "rejected_summary": "鎖を1-vox点線にした案は64pxで消失したためメダリオン本体を4x4voxで明瞭化。"},
    },
    {
        "asset_id": "acc_016", "category": "accessory", "slot": "back",
        "display_name": "衛兵の斜め帯具・肩当て / Guard Baldric & Shoulder Strap", "display_name_en": "Guard Baldric",
        "compose_mode": "attachment", "priority": 70,
        "generator_module": "generators.gen_accessory", "generator_fn": "build_accessory_from_spec",
        "params": {"kind": "guard_baldric"},
        "style_tags": ["guard", "adventurer", "martial", "strap"],
        "silhouette_tags": ["diagonal_baldric", "metal_clasp"],
        "interference_tags": ["torso_strap_safe"],
        "compatible_with": ["all_hair", "all_outfit"],
        "incompatible_with": [],
        "recommended_jobs": ["guard", "adventurer"],
        "authoring_round": "Final", "status": "final",
        "ab_decision": {"round1_winner": "R1-C", "adopted_reason": "前後を貫く幅広革帯具＋金属紋章留め具で、チュニック系衣装にも衛兵・士官感を付与可能。", "rejected_summary": "金属板を胸全面に貼った案は衣装を潰したため斜め帯＋紋章に留めた。"},
    },
]


def build_accessory_from_spec(
    spec: Dict[str, Any],
    body_parts: Dict[str, np.ndarray],
    bone_id_map: Dict[str, int],
    socket_map: Dict[str, dict],
    body_shape: Tuple[int, int, int],
    arm_shape: Tuple[int, int, int],
) -> Tuple[Dict[str, Any], PartVoxelData]:
    b = SparsePartBuilder(body_shape, arm_shape, bone_id_map)
    head_occ = body_parts["Head"] > 0
    spine_occ = body_parts["Spine"] > 0
    pelvis_occ = body_parts["Pelvis"] > 0
    gx, gy, gz = np.indices(body_shape)
    kind = spec["params"]["kind"]

    bones = ["Head"]
    socket = None
    origin = [48.0, 48.0, 74.0]

    if kind == "hairpin":
        # Left forehead side pin (outside hair shell y=26..29, x=54..60, z=96..99)
        b.set_box(SPACE_BODY_WORLD, 54, 26, 96, 60, 29, 98, "Head", MAT_ACCENT, bias=0.20)
        b.set_box(SPACE_BODY_WORLD, 56, 25, 96, 58, 27, 98, "Head", MAT_FIXED, bias=0.0, fixed_pal=PAL_GEM_RED)
    elif kind == "ribbon":
        # Top-right angled bow (x=57..66, y=38..48, z=104..111)
        b.set_box(SPACE_BODY_WORLD, 58, 41, 105, 62, 45, 109, "Head", MAT_ACCENT, bias=0.22)
        b.set_ellipsoid(SPACE_BODY_WORLD, 56.0, 43.0, 108.5, 3.2, 2.4, 2.6, "Head", MAT_ACCENT, bias=0.14)
        b.set_ellipsoid(SPACE_BODY_WORLD, 64.0, 43.0, 106.0, 3.2, 2.4, 2.6, "Head", MAT_ACCENT, bias=0.14)
        b.set_box(SPACE_BODY_WORLD, 61, 42, 101, 64, 44, 106, "Head", MAT_ACCENT, bias=0.04)
    elif kind == "wide_hat":
        # Wide-brim straw/cloth field hat (z=102..114)
        b.set_ellipsoid(SPACE_BODY_WORLD, 47.5, 48.0, 103.5, 22.0, 22.5, 1.8, "Head", MAT_ACCENT, bias=0.08)
        b.set_ellipsoid(SPACE_BODY_WORLD, 47.5, 48.0, 106.0, 16.5, 17.5, 2.2, "Head", MAT_PRIMARY_CLOTH, bias=0.04)
        b.set_ellipsoid(SPACE_BODY_WORLD, 47.5, 48.0, 109.5, 14.5, 15.5, 4.5, "Head", MAT_ACCENT, bias=0.12)
        # Keep head interior clean
        for k in list(b.voxels.keys()):
            sp, x, y, z = k
            if sp == SPACE_BODY_WORLD and (head_occ[x, y, z] or z < 102):
                del b.voxels[k]
    elif kind == "hood":
        # Traveler cloth hood wrapping crown + sides + pointed back (z=74..114, open front face y<=33, z<99)
        dil3 = _dilate_xy(head_occ, radius=3)
        dil2 = _dilate_xy(head_occ, radius=2)
        hood_ring = (dil3 & ~dil2) & (gz >= 76) & (gz <= 112)
        face_cut = (gy <= 36) & (gz < 99)
        b.set_mask(SPACE_BODY_WORLD, hood_ring & ~face_cut, "Head", MAT_PRIMARY_CLOTH, bias=0.04)
        b.set_ellipsoid(SPACE_BODY_WORLD, 47.5, 49.0, 111.0, 16.5, 17.5, 3.4, "Head", MAT_PRIMARY_CLOTH, bias=0.10)
        # Pointed back hood tail
        b.set_ellipsoid(SPACE_BODY_WORLD, 47.5, 67.5, 96.0, 9.0, 5.5, 8.5, "Head", MAT_PRIMARY_CLOTH, bias=0.02)
        b.set_ellipsoid(SPACE_BODY_WORLD, 47.5, 71.0, 91.0, 5.5, 4.0, 5.5, "Head", MAT_PRIMARY_CLOTH, bias=-0.04)
        # Front hood trim
        front_edge = (hood_ring & ~face_cut) & (gy >= 35) & (gy <= 38)
        b.set_mask(SPACE_BODY_WORLD, front_edge, "Head", MAT_ACCENT, bias=0.14)
        for k in list(b.voxels.keys()):
            sp, x, y, z = k
            if sp == SPACE_BODY_WORLD and head_occ[x, y, z]:
                del b.voxels[k]
    elif kind == "glasses":
        # Hollow round spectacles hovering 1-vox in front of face (y=28..29)
        for x0 in (37, 51):
            x1 = x0 + 7
            b.set_box(SPACE_BODY_WORLD, x0, 28, 88, x1, 30, 89, "Head", MAT_METAL, bias=0.16)
            b.set_box(SPACE_BODY_WORLD, x0, 28, 82, x1, 30, 83, "Head", MAT_METAL, bias=0.16)
            b.set_box(SPACE_BODY_WORLD, x0, 28, 83, x0 + 1, 30, 88, "Head", MAT_METAL, bias=0.16)
            b.set_box(SPACE_BODY_WORLD, x1 - 1, 28, 83, x1, 30, 88, "Head", MAT_METAL, bias=0.16)
        # Nose bridge + temple arms
        b.set_box(SPACE_BODY_WORLD, 44, 28, 86, 51, 30, 87, "Head", MAT_METAL, bias=0.20)
        b.set_box(SPACE_BODY_WORLD, 31, 30, 87, 33, 46, 88, "Head", MAT_METAL, bias=0.10)
        b.set_box(SPACE_BODY_WORLD, 63, 30, 87, 65, 46, 88, "Head", MAT_METAL, bias=0.10)
    elif kind == "goggles":
        # Forehead goggles band (z=96..101)
        dil3 = _dilate_xy(head_occ, radius=3)
        dil2 = _dilate_xy(head_occ, radius=2)
        band = (dil3 & ~dil2) & (gz >= 97) & (gz <= 100)
        b.set_mask(SPACE_BODY_WORLD, band, "Head", MAT_LEATHER, bias=-0.04)
        for cx in (42, 53):
            b.set_box(SPACE_BODY_WORLD, cx - 3, 25, 96, cx + 4, 29, 102, "Head", MAT_METAL, bias=0.16)
            b.set_box(SPACE_BODY_WORLD, cx - 2, 24, 97, cx + 3, 26, 101, "Head", MAT_FIXED, bias=0.0, fixed_pal=PAL_GEM_CYAN)
    elif kind == "earrings":
        for ex in (29, 65):
            b.set_box(SPACE_BODY_WORLD, ex, 45, 80, ex + 2, 48, 84, "Head", MAT_ACCENT, bias=0.22)
            b.set_box(SPACE_BODY_WORLD, ex, 45, 78, ex + 2, 48, 80, "Head", MAT_FIXED, bias=0.0, fixed_pal=PAL_GEM_GOLD)
    elif kind == "cleric_coif":
        dil3 = _dilate_xy(head_occ, radius=3)
        dil2 = _dilate_xy(head_occ, radius=2)
        band = (dil3 & ~dil2) & (gz >= 98) & (gz <= 102)
        b.set_mask(SPACE_BODY_WORLD, band, "Head", MAT_SECONDARY_CLOTH, bias=0.10)
        b.set_mask(SPACE_BODY_WORLD, band & (gz == 99), "Head", MAT_ACCENT, bias=0.22)
        b.set_ellipsoid(SPACE_BODY_WORLD, 47.5, 48.5, 108.0, 16.5, 17.5, 5.5, "Head", MAT_SECONDARY_CLOTH, bias=0.12)
        b.set_box(SPACE_BODY_WORLD, 45, 26, 98, 51, 29, 103, "Head", MAT_ACCENT, bias=0.24)
        for k in list(b.voxels.keys()):
            sp, x, y, z = k
            if sp == SPACE_BODY_WORLD and (head_occ[x, y, z] or z < 98):
                del b.voxels[k]

    # --- BACK / BODY ACCESSORIES ---
    elif kind == "short_cloak":
        bones = ["Spine"]
        socket = "Cape"
        origin = [float(v) for v in socket_map["Cape"]["pivot"]]
        # Shoulder clasp front + back cloak drape z=42..65
        b.set_box(SPACE_BODY_WORLD, 41, 35, 65, 55, 38, 68, "Spine", MAT_PRIMARY_CLOTH, bias=0.08)
        b.set_box(SPACE_BODY_WORLD, 46, 34, 65, 50, 37, 68, "Spine", MAT_ACCENT, bias=0.22)
        for z in range(42, 66):
            spread = int((66 - z) * 0.16)
            y_back = 58 + int((66 - z) * 0.18)
            b.set_box(SPACE_BODY_WORLD, 36 - spread, y_back, z, 60 + spread, y_back + 3, z + 1, "Spine", MAT_PRIMARY_CLOTH, bias=0.04)
        b.set_box(SPACE_BODY_WORLD, 33, 62, 42, 63, 65, 44, "Spine", MAT_ACCENT, bias=0.18)
    elif kind == "shawl":
        bones = ["Spine"]
        origin = [48.0, 48.0, 66.0]
        dil2 = _dilate_xy(spine_occ & (gz >= 63) & (gz <= 70), radius=2)
        dil1 = _dilate_xy(spine_occ & (gz >= 63) & (gz <= 70), radius=1)
        wrap = (dil2 & ~dil1) & (gz >= 64) & (gz <= 70)
        b.set_mask(SPACE_BODY_WORLD, wrap, "Spine", MAT_ACCENT, bias=0.10)
        # Hanging front scarf tail
        b.set_box(SPACE_BODY_WORLD, 49, 34, 53, 54, 38, 66, "Spine", MAT_ACCENT, bias=0.14)
        b.set_box(SPACE_BODY_WORLD, 49, 34, 52, 54, 38, 54, "Spine", MAT_SECONDARY_CLOTH, bias=0.18)
    elif kind == "satchel":
        bones = ["Spine", "Pelvis"]
        origin = [48.0, 48.0, 52.0]
        # Diagonal crossbody strap across Spine (front & back)
        for i in range(20):
            z = 46 + i
            x = 39 + int(i * 0.8)
            b.set_box(SPACE_BODY_WORLD, x, 35, z, x + 3, 38, z + 2, "Spine", MAT_LEATHER, bias=0.06)
            b.set_box(SPACE_BODY_WORLD, x, 57, z, x + 3, 60, z + 2, "Spine", MAT_LEATHER, bias=-0.04)
        # Back-right satchel bag on Pelvis (safe from arm swing)
        b.set_box(SPACE_BODY_WORLD, 50, 55, 35, 59, 62, 44, "Pelvis", MAT_LEATHER, bias=0.08)
        b.set_box(SPACE_BODY_WORLD, 50, 56, 40, 59, 63, 44, "Pelvis", MAT_LEATHER, bias=0.14)
        b.set_box(SPACE_BODY_WORLD, 53, 62, 39, 56, 64, 42, "Pelvis", MAT_ACCENT, bias=0.22)
    elif kind == "waist_pouch":
        bones = ["Pelvis"]
        origin = [48.0, 56.0, 40.0]
        for px0 in (39, 51):
            b.set_box(SPACE_BODY_WORLD, px0, 56, 37, px0 + 6, 62, 43, "Pelvis", MAT_LEATHER, bias=0.08)
            b.set_box(SPACE_BODY_WORLD, px0 + 2, 61, 39, px0 + 4, 63, 41, "Pelvis", MAT_ACCENT, bias=0.22)
    elif kind == "tool_belt":
        bones = ["Pelvis"]
        origin = [48.0, 48.0, 42.0]
        belt_side_keepout = (gx <= 38) | (gx >= 58)
        p_band = (_dilate_xy(pelvis_occ & (gz >= 41) & (gz <= 44), radius=2) & ~belt_side_keepout) & (gz >= 41) & (gz <= 44)
        b.set_mask(SPACE_BODY_WORLD, p_band, "Pelvis", MAT_LEATHER, bias=-0.04)
        b.set_box(SPACE_BODY_WORLD, 46, 34, 41, 50, 38, 44, "Pelvis", MAT_METAL, bias=0.22)
        # Back hanging hammer + leather tool loops
        b.set_box(SPACE_BODY_WORLD, 41, 57, 34, 43, 61, 42, "Pelvis", MAT_LEATHER, bias=0.06)
        b.set_box(SPACE_BODY_WORLD, 39, 58, 39, 45, 62, 42, "Pelvis", MAT_METAL, bias=0.18)
        b.set_box(SPACE_BODY_WORLD, 52, 57, 36, 56, 62, 42, "Pelvis", MAT_LEATHER, bias=0.08)
    elif kind == "merchant_pack":
        bones = ["Spine"]
        socket = "Cape"
        origin = [float(v) for v in socket_map["Cape"]["pivot"]]
        # Sturdy merchant peddler wooden/leather crate pack (z=46..65, y=58..69)
        b.set_box(SPACE_BODY_WORLD, 38, 58, 46, 58, 69, 62, "Spine", MAT_LEATHER, bias=0.02)
        b.set_box(SPACE_BODY_WORLD, 39, 59, 62, 57, 68, 65, "Spine", MAT_PRIMARY_CLOTH, bias=0.12)
        b.set_box(SPACE_BODY_WORLD, 42, 58, 46, 44, 70, 65, "Spine", MAT_ACCENT, bias=0.18)
        b.set_box(SPACE_BODY_WORLD, 52, 58, 46, 54, 70, 65, "Spine", MAT_ACCENT, bias=0.18)
        b.set_box(SPACE_BODY_WORLD, 46, 68, 52, 50, 70, 56, "Spine", MAT_METAL, bias=0.22)
    elif kind == "necklace":
        bones = ["Spine"]
        origin = [48.0, 36.0, 60.0]
        # Gold chain + chest medallion
        for x, z in ((43, 66), (44, 65), (45, 63), (46, 62), (49, 62), (50, 63), (51, 65), (52, 66)):
            b.set_box(SPACE_BODY_WORLD, x, 35, z, x + 2, 38, z + 2, "Spine", MAT_ACCENT, bias=0.20)
        b.set_box(SPACE_BODY_WORLD, 46, 34, 57, 50, 37, 62, "Spine", MAT_ACCENT, bias=0.24)
        b.set_box(SPACE_BODY_WORLD, 47, 33, 58, 49, 35, 61, "Spine", MAT_FIXED, bias=0.0, fixed_pal=PAL_GEM_CYAN)
    elif kind == "guard_baldric":
        bones = ["Spine"]
        origin = [48.0, 48.0, 56.0]
        for i in range(20):
            z = 47 + i
            x = 55 - int(i * 0.85)
            b.set_box(SPACE_BODY_WORLD, x, 34, z, x + 4, 38, z + 2, "Spine", MAT_LEATHER, bias=0.04)
            b.set_box(SPACE_BODY_WORLD, x, 57, z, x + 4, 60, z + 2, "Spine", MAT_LEATHER, bias=-0.04)
        # Metal insignia clasp on chest
        b.set_box(SPACE_BODY_WORLD, 45, 33, 55, 51, 36, 60, "Spine", MAT_METAL, bias=0.22)
        b.set_box(SPACE_BODY_WORLD, 47, 33, 56, 49, 35, 59, "Spine", MAT_ACCENT, bias=0.24)

    b.remove_isolated_voxels(SPACE_BODY_WORLD, min_size=2)
    vdata = b.to_part_voxel_data()

    mat_to_cat = {
        MAT_PRIMARY_CLOTH: "PrimaryCloth",
        MAT_SECONDARY_CLOTH: "SecondaryCloth",
        MAT_ACCENT: "Accent",
        MAT_LEATHER: "Leather",
        MAT_METAL: "Metal",
        MAT_FIXED: "FixedColor",
    }
    used_cats = sorted({mat_to_cat[int(m)] for m in np.unique(vdata.mat_id) if int(m) in mat_to_cat})
    incompat = spec.get("incompatible_with", [])
    note = (
        f"{spec['compose_mode']}方式。非互換アセット: {', '.join(incompat)}。" if incompat
        else f"{spec['compose_mode']}方式。全髪型・全衣装と干渉しないクリアランス配置。"
    )
    meta = build_masspack_meta(
        spec=spec,
        vdata=vdata,
        bones=bones,
        coordinate_space="body_world",
        origin=origin,
        color_categories=used_cats,
        clipping_notes=note,
        socket=socket,
    )
    return meta, vdata


def build_accessory_ab_candidates(
    body_parts: Dict[str, np.ndarray],
    bone_id_map: Dict[str, int],
    socket_map: Dict[str, dict],
    body_shape: Tuple[int, int, int],
    arm_shape: Tuple[int, int, int],
) -> Dict[str, Tuple[Dict[str, Any], PartVoxelData]]:
    """AccessoryカテゴリのA/B/C比較用候補（R0 / R1-A / R1-B / R1-C / R2）。"""
    out: Dict[str, Tuple[Dict[str, Any], PartVoxelData]] = {}
    # R0: Minimal hairpin baseline
    out["r0_baseline"] = build_accessory_from_spec(ACCESSORY_SPECS[0], body_parts, bone_id_map, socket_map, body_shape, arm_shape)
    # R1-A: Undersized 1-vox pin (rejected - invisible at 64px)
    b_a = SparsePartBuilder(body_shape, arm_shape, bone_id_map)
    b_a.set_box(SPACE_BODY_WORLD, 56, 26, 97, 58, 27, 98, "Head", MAT_ACCENT, bias=0.20)
    vd_a = b_a.to_part_voxel_data()
    sp_a = dict(ACCESSORY_SPECS[0], asset_id="acc_ab_r1a_tiny", display_name="R1-A 1-vox Tiny (Rejected)", authoring_round="R1-A", status="candidate")
    out["r1a_tiny"] = (build_masspack_meta(sp_a, vd_a, ["Head"], "body_world", [48, 48, 74], ["Accent"], "Rejected 1-vox tiny test"), vd_a)
    # R1-B: Oversized wide hat (rejected - swallows silhouette / crowd overlap)
    b_b = SparsePartBuilder(body_shape, arm_shape, bone_id_map)
    b_b.set_ellipsoid(SPACE_BODY_WORLD, 47.5, 48.0, 104.0, 29.0, 29.0, 2.0, "Head", MAT_ACCENT, bias=0.08)
    b_b.set_ellipsoid(SPACE_BODY_WORLD, 47.5, 48.0, 109.0, 16.0, 16.0, 5.0, "Head", MAT_ACCENT, bias=0.12)
    vd_b = b_b.to_part_voxel_data()
    sp_b = dict(ACCESSORY_SPECS[2], asset_id="acc_ab_r1b_oversized", display_name="R1-B Oversized Hat (Rejected)", authoring_round="R1-B", status="candidate")
    out["r1b_oversized"] = (build_masspack_meta(sp_b, vd_b, ["Head"], "body_world", [48, 48, 74], ["Accent"], "Rejected oversized test"), vd_b)
    # R1-C: Balanced wide-brim hat (Adopted)
    out["r1c_balanced_hat"] = build_accessory_from_spec(ACCESSORY_SPECS[2], body_parts, bone_id_map, socket_map, body_shape, arm_shape)
    # R2: Refined cloak/shawl showcase
    out["r2_refined_cloak"] = build_accessory_from_spec(ACCESSORY_SPECS[8], body_parts, bone_id_map, socket_map, body_shape, arm_shape)
    return out
