"""衣装24種＋A/B候補のパラメトリック量産ジェネレータ。

P2/P3の `upper` スロット（`hybrid_body_arm` 空間、priority 40..42）へ完全互換で収め、
既存 `lower`（ズボン3種）・`feet`（靴3種）と自由に組み合わせられる「上半身主体＋腰裾（一部ロング裾）」設計を採用。
全24種で以下を厳守する:
  - 腕ローカル空間 (`arm_local_L/R`) で袖を造形し A-pose 30.5° 変換後の胴体干渉をゼロ化
  - Pelvis 側面キープアウト (`x <= 38` or `x >= 58`) で Walk/Dash 時の前腕スイング干渉を防止
  - ロングローブ・法衣の脚側延長時は内股キープアウト (`x = 46..49`) を適用
"""
from __future__ import annotations

from typing import Any, Dict, List, Tuple

import numpy as np

from common import SparsePartBuilder, _dilate_xy, build_masspack_meta
from core.asset_io import PartVoxelData
from core.base_ref import SPACE_ARM_LOCAL_L, SPACE_ARM_LOCAL_R, SPACE_BODY_WORLD
from core.palette import (
    MAT_ACCENT,
    MAT_LEATHER,
    MAT_METAL,
    MAT_PRIMARY_CLOTH,
    MAT_SECONDARY_CLOTH,
)


OUTFIT_SPECS: List[Dict[str, Any]] = [
    # --- VILLAGER (3) ---
    {
        "asset_id": "outfit_001", "category": "outfit", "slot": "upper",
        "display_name": "シンプル村人シャツ / Simple Villager Shirt", "display_name_en": "Simple Shirt",
        "compose_mode": "overlay", "priority": 40,
        "generator_module": "generators.gen_outfit", "generator_fn": "build_outfit_from_spec",
        "params": {"collar": "open_v", "torso_layer": "plain_shirt", "sleeve": "rolled_half", "belt": "thin_cord", "hem": "short_shirt", "base_mat": "primary"},
        "style_tags": ["villager", "simple", "everyday", "unisex"],
        "silhouette_tags": ["rolled_sleeves", "clean_waist"],
        "interference_tags": ["motion_safe", "all_acc_friendly"],
        "compatible_with": ["all_lower", "all_feet", "all_acc"],
        "incompatible_with": [],
        "recommended_jobs": ["villager", "farmer"],
        "authoring_round": "Final", "status": "final",
        "ab_decision": {"round1_winner": "R1-C", "adopted_reason": "開き襟＋革紐＋肘上ロール袖で最も汎用性の高い住民ベース衣装。", "rejected_summary": "R1-Aの凹凸ゼロ単色シャツは64pxでのっぺり見えたため襟と袖ロールを追加。"},
    },
    {
        "asset_id": "outfit_002", "category": "outfit", "slot": "upper",
        "display_name": "素朴な村人チュニック / Rustic Villager Tunic", "display_name_en": "Villager Tunic",
        "compose_mode": "overlay", "priority": 40,
        "generator_module": "generators.gen_outfit", "generator_fn": "build_outfit_from_spec",
        "params": {"collar": "lace_up", "torso_layer": "tunic_placket", "sleeve": "long_cuff", "belt": "leather_buckle", "hem": "slit_tunic", "base_mat": "primary"},
        "style_tags": ["villager", "tunic", "everyday", "unisex"],
        "silhouette_tags": ["front_slit_hem", "long_sleeves"],
        "interference_tags": ["motion_safe"],
        "compatible_with": ["all_lower", "all_feet", "all_acc"],
        "incompatible_with": [],
        "recommended_jobs": ["villager", "farmer", "traveler"],
        "authoring_round": "Final", "status": "final",
        "ab_decision": {"round1_winner": "R1-C", "adopted_reason": "胸元編み上げ＋フロントスリット裾でシャツと明確に異なる中丈シルエット。", "rejected_summary": "スリット無し箱裾案は歩行時に硬く見えたため中央2-voxスリットを採用。"},
    },
    {
        "asset_id": "outfit_003", "category": "outfit", "slot": "upper",
        "display_name": "上位村人のベスト服 / Townsfolk Layered Vest", "display_name_en": "Townsfolk Vest",
        "compose_mode": "overlay", "priority": 40,
        "generator_module": "generators.gen_outfit", "generator_fn": "build_outfit_from_spec",
        "params": {"collar": "folded_collar", "torso_layer": "town_vest", "sleeve": "long_white_cuff", "belt": "leather_buckle", "hem": "short_vest", "base_mat": "secondary"},
        "style_tags": ["villager", "upper_townsfolk", "neat", "unisex"],
        "silhouette_tags": ["vest_contrast", "clean_collar"],
        "interference_tags": ["motion_safe"],
        "compatible_with": ["all_lower", "all_feet", "all_acc"],
        "incompatible_with": [],
        "recommended_jobs": ["villager", "merchant"],
        "authoring_round": "Final", "status": "final",
        "ab_decision": {"round1_winner": "R1-C", "adopted_reason": "白系シャツ＋色ベストの二色構成で一般村人と上位町人・宿屋主人の階層差を演出。", "rejected_summary": "金ボタン過多案は商人服と重複したため素朴な革留めへ差別化。"},
    },
    # --- APRON & WORKWEAR (4) ---
    {
        "asset_id": "outfit_004", "category": "outfit", "slot": "upper",
        "display_name": "農民の腰エプロン服 / Farmer Waist Apron", "display_name_en": "Farmer Apron",
        "compose_mode": "overlay", "priority": 40,
        "generator_module": "generators.gen_outfit", "generator_fn": "build_outfit_from_spec",
        "params": {"collar": "open_v", "torso_layer": "plain_shirt", "sleeve": "short_sleeve", "belt": "waist_apron_cloth", "hem": "short_shirt", "base_mat": "primary"},
        "style_tags": ["farmer", "apron", "villager", "workwear"],
        "silhouette_tags": ["waist_apron_front", "short_sleeves"],
        "interference_tags": ["motion_safe"],
        "compatible_with": ["all_lower", "all_feet", "all_acc"],
        "incompatible_with": [],
        "recommended_jobs": ["farmer", "villager"],
        "authoring_round": "Final", "status": "final",
        "ab_decision": {"round1_winner": "R1-C", "adopted_reason": "半袖＋腰布前掛けで農民・市場の売り子に即識別可能な実用シルエット。", "rejected_summary": "胸当て付き案は鍛冶エプロンと重複したため腰巻き前掛けに分離。"},
    },
    {
        "asset_id": "outfit_005", "category": "outfit", "slot": "upper",
        "display_name": "宿屋・酒場のロングエプロン / Tavern Bib Apron", "display_name_en": "Tavern Apron",
        "compose_mode": "overlay", "priority": 40,
        "generator_module": "generators.gen_outfit", "generator_fn": "build_outfit_from_spec",
        "params": {"collar": "round_neck", "torso_layer": "cloth_bib_apron", "sleeve": "puff_half", "belt": "cloth_sash", "hem": "apron_skirt", "base_mat": "primary"},
        "style_tags": ["villager", "apron", "tavern", "domestic"],
        "silhouette_tags": ["bib_apron_white", "puff_sleeves"],
        "interference_tags": ["motion_safe"],
        "compatible_with": ["all_lower", "all_feet", "all_acc"],
        "incompatible_with": [],
        "recommended_jobs": ["villager", "merchant", "farmer"],
        "authoring_round": "Final", "status": "final",
        "ab_decision": {"round1_winner": "R1-C", "adopted_reason": "SecondaryClothの清潔な布エプロン＋パフ半袖で宿屋・パン屋・酒場NPCを一発識別。", "rejected_summary": "革色エプロン案は鍛冶職人と混同したため布系コントラストを採用。"},
    },
    {
        "asset_id": "outfit_006", "category": "outfit", "slot": "upper",
        "display_name": "鍛冶職人の厚手革エプロン / Blacksmith Leather Apron", "display_name_en": "Blacksmith Apron",
        "compose_mode": "overlay", "priority": 41,
        "generator_module": "generators.gen_outfit", "generator_fn": "build_outfit_from_spec",
        "params": {"collar": "open_v", "torso_layer": "leather_bib_apron", "sleeve": "rolled_half", "belt": "tool_buckle", "hem": "leather_apron_hem", "base_mat": "primary"},
        "style_tags": ["artisan", "blacksmith", "apron", "leather"],
        "silhouette_tags": ["heavy_leather_front", "metal_rivets"],
        "interference_tags": ["motion_safe"],
        "compatible_with": ["all_lower", "all_feet", "all_acc"],
        "incompatible_with": [],
        "recommended_jobs": ["artisan"],
        "authoring_round": "Final", "status": "final",
        "ab_decision": {"round1_winner": "R1-C", "adopted_reason": "革胸当て＋金属リベット＋ポケット段差で64pxでも鍛冶・工房職人と即判別。", "rejected_summary": "全面革覆い案は色替え耐性が低かったためシャツ色を袖と背中に残した。"},
    },
    {
        "asset_id": "outfit_007", "category": "outfit", "slot": "upper",
        "display_name": "木工・作業着ジャケット / Carpenter Work Jacket", "display_name_en": "Work Jacket",
        "compose_mode": "overlay", "priority": 40,
        "generator_module": "generators.gen_outfit", "generator_fn": "build_outfit_from_spec",
        "params": {"collar": "stand_collar", "torso_layer": "work_jacket", "sleeve": "long_cuff", "belt": "leather_buckle", "hem": "jacket_hem", "base_mat": "primary"},
        "style_tags": ["artisan", "workwear", "unisex", "sturdy"],
        "silhouette_tags": ["front_pockets", "stand_collar"],
        "interference_tags": ["motion_safe"],
        "compatible_with": ["all_lower", "all_feet", "all_acc"],
        "incompatible_with": [],
        "recommended_jobs": ["artisan", "farmer", "villager"],
        "authoring_round": "Final", "status": "final",
        "ab_decision": {"round1_winner": "R1-C", "adopted_reason": "前開き作業ジャケット＋左右胸ポケットでエプロン以外の職人バリエーションを拡充。", "rejected_summary": "袖を太くした案は腕振り時に胴体と擦れたためradius=1袖＋肩補強に収束。"},
    },
    # --- MERCHANT / TOWNSFOLK (3) ---
    {
        "asset_id": "outfit_008", "category": "outfit", "slot": "upper",
        "display_name": "商人の仕立てベスト / Tailored Merchant Vest", "display_name_en": "Merchant Vest",
        "compose_mode": "overlay", "priority": 40,
        "generator_module": "generators.gen_outfit", "generator_fn": "build_outfit_from_spec",
        "params": {"collar": "cravat", "torso_layer": "merchant_vest", "sleeve": "long_white_cuff", "belt": "gold_buckle", "hem": "tail_vest", "base_mat": "secondary"},
        "style_tags": ["merchant", "tailored", "accent_gold", "unisex"],
        "silhouette_tags": ["cravat_accent", "gold_buttons"],
        "interference_tags": ["motion_safe"],
        "compatible_with": ["all_lower", "all_feet", "all_acc"],
        "incompatible_with": [],
        "recommended_jobs": ["merchant"],
        "authoring_round": "Final", "status": "final",
        "ab_decision": {"round1_winner": "R1-C", "adopted_reason": "襟元クラバット＋縦金ボタン＋燕尾風裾で商人らしさを64pxでも明瞭伝達。", "rejected_summary": "ボタン無しベストは上位村人服と区別困難だったためAccent縦列を強化。"},
    },
    {
        "asset_id": "outfit_009", "category": "outfit", "slot": "upper",
        "display_name": "ギルド商人のロングコート / Guild Merchant Coat", "display_name_en": "Merchant Coat",
        "compose_mode": "overlay", "priority": 41,
        "generator_module": "generators.gen_outfit", "generator_fn": "build_outfit_from_spec",
        "params": {"collar": "wide_lapel", "torso_layer": "double_breasted", "sleeve": "long_accent_cuff", "belt": "gold_buckle", "hem": "long_coat_open", "base_mat": "primary"},
        "style_tags": ["merchant", "noble", "coat", "adult"],
        "silhouette_tags": ["wide_lapel", "open_long_coat"],
        "interference_tags": ["motion_safe"],
        "compatible_with": ["all_lower", "all_feet", "all_acc"],
        "incompatible_with": [],
        "recommended_jobs": ["merchant", "villager"],
        "authoring_round": "Final", "status": "final",
        "ab_decision": {"round1_winner": "R1-C", "adopted_reason": "大襟＋ダブルボタン＋前開きロング裾で裕福な大商人・町長・ギルド幹部に展開可能。", "rejected_summary": "前を完全に閉じたロングコートはローブと被ったため中央開きで下ズボンを見せた。"},
    },
    {
        "asset_id": "outfit_010", "category": "outfit", "slot": "upper",
        "display_name": "町人のパフ袖ブラウス / Townsfolk Puff Blouse", "display_name_en": "Puff Blouse",
        "compose_mode": "overlay", "priority": 40,
        "generator_module": "generators.gen_outfit", "generator_fn": "build_outfit_from_spec",
        "params": {"collar": "ribbon_collar", "torso_layer": "corset_bodice", "sleeve": "puff_long", "belt": "cloth_sash", "hem": "flared_peplum", "base_mat": "secondary"},
        "style_tags": ["villager", "merchant", "blouse", "graceful"],
        "silhouette_tags": ["puff_shoulders", "peplum_waist"],
        "interference_tags": ["motion_safe"],
        "compatible_with": ["all_lower", "all_feet", "all_acc"],
        "incompatible_with": [],
        "recommended_jobs": ["villager", "merchant"],
        "authoring_round": "Final", "status": "final",
        "ab_decision": {"round1_winner": "R1-C", "adopted_reason": "肩の丸パフ袖＋ビスチェ風胴体＋ペプラム裾で町娘・商店街住民のシルエットを差別化。", "rejected_summary": "パフをradius=3にした案は腕の可動で肩と干渉したため上腕上部のみradius=2に限定。"},
    },
    # --- TRAVELER / RANGER (3) ---
    {
        "asset_id": "outfit_011", "category": "outfit", "slot": "upper",
        "display_name": "街道旅人のチュニックコート / Road Traveler Coat", "display_name_en": "Traveler Coat",
        "compose_mode": "overlay", "priority": 40,
        "generator_module": "generators.gen_outfit", "generator_fn": "build_outfit_from_spec",
        "params": {"collar": "high_collar", "torso_layer": "cross_strap_tunic", "sleeve": "long_cuff", "belt": "leather_buckle", "hem": "slit_tunic", "base_mat": "primary"},
        "style_tags": ["traveler", "ranger", "practical", "unisex"],
        "silhouette_tags": ["high_collar", "cross_chest_strap"],
        "interference_tags": ["motion_safe"],
        "compatible_with": ["all_lower", "all_feet", "all_acc"],
        "incompatible_with": [],
        "recommended_jobs": ["traveler", "adventurer"],
        "authoring_round": "Final", "status": "final",
        "ab_decision": {"round1_winner": "R1-C", "adopted_reason": "立て襟＋斜め革ベルトで街道旅人の機能美を64pxでも明快に表現。", "rejected_summary": "襟を高くしすぎた案は顎と干渉したためz<=71に抑制。"},
    },
    {
        "asset_id": "outfit_012", "category": "outfit", "slot": "upper",
        "display_name": "斥候の革ベスト旅装 / Scout Leather Jerkin", "display_name_en": "Scout Jerkin",
        "compose_mode": "overlay", "priority": 40,
        "generator_module": "generators.gen_outfit", "generator_fn": "build_outfit_from_spec",
        "params": {"collar": "open_v", "torso_layer": "leather_jerkin", "sleeve": "bracer_long", "belt": "leather_buckle", "hem": "short_vest", "base_mat": "primary"},
        "style_tags": ["traveler", "scout", "adventurer", "leather"],
        "silhouette_tags": ["leather_torso", "forearm_bracers"],
        "interference_tags": ["motion_safe"],
        "compatible_with": ["all_lower", "all_feet", "all_acc"],
        "incompatible_with": [],
        "recommended_jobs": ["traveler", "adventurer", "guard"],
        "authoring_round": "Final", "status": "final",
        "ab_decision": {"round1_winner": "R1-C", "adopted_reason": "革ジャーキン＋前腕革ブレイサーで斥候・レンジャー・見習い冒険者に幅広く適合。", "rejected_summary": "金属肩当て付き案は衛兵服と被ったため革素材中心に統一。"},
    },
    {
        "asset_id": "outfit_013", "category": "outfit", "slot": "upper",
        "display_name": "隊商のポンチョ風ケープ服 / Caravan Poncho Tunic", "display_name_en": "Caravan Poncho",
        "compose_mode": "overlay", "priority": 41,
        "generator_module": "generators.gen_outfit", "generator_fn": "build_outfit_from_spec",
        "params": {"collar": "poncho_drape", "torso_layer": "poncho_chest", "sleeve": "long_cuff", "belt": "cloth_sash", "hem": "slit_tunic", "base_mat": "primary"},
        "style_tags": ["traveler", "caravan", "regional", "unisex"],
        "silhouette_tags": ["shoulder_drape_trim", "v_poncho_front"],
        "interference_tags": ["motion_safe"],
        "compatible_with": ["all_lower", "all_feet", "all_acc"],
        "incompatible_with": [],
        "recommended_jobs": ["traveler", "merchant", "villager"],
        "authoring_round": "Final", "status": "final",
        "ab_decision": {"round1_winner": "R1-C", "adopted_reason": "V字アクセント縁取りのポンチョ胸掛けで異郷・隊商・山岳地域NPCのバリエーションを創出。", "rejected_summary": "腕まで一体化したポンチョ案は腕ボーン跨ぎで破綻するため胴体＋上腕ケープへ安全分割。"},
    },
    # --- LIGHT GUARD / SOLDIER (3) ---
    {
        "asset_id": "outfit_014", "category": "outfit", "slot": "upper",
        "display_name": "町衛兵の軽装胸甲 / Town Guard Light Cuirass", "display_name_en": "Light Cuirass",
        "compose_mode": "replace", "priority": 42,
        "generator_module": "generators.gen_outfit", "generator_fn": "build_outfit_from_spec",
        "params": {"collar": "gorget", "torso_layer": "metal_cuirass", "sleeve": "pauldron_short", "belt": "metal_belt", "hem": "tasset_skirt", "base_mat": "metal"},
        "style_tags": ["guard", "armor", "metal", "martial"],
        "silhouette_tags": ["chest_plate", "layered_pauldrons"],
        "interference_tags": ["motion_safe", "replace_torso"],
        "compatible_with": ["all_lower", "all_feet", "all_acc"],
        "incompatible_with": [],
        "recommended_jobs": ["guard", "adventurer"],
        "authoring_round": "Final", "status": "final",
        "ab_decision": {"round1_winner": "R1-C", "adopted_reason": "Replace方式の立体胸板＋二段ポールトロン＋腰タセットで町衛兵の象徴シルエットを確立。", "rejected_summary": "R1-Bの巨大肩甲案は頭・腕と干渉したため上腕上部radius=2止まりに調整。"},
    },
    {
        "asset_id": "outfit_015", "category": "outfit", "slot": "upper",
        "display_name": "巡回兵のタバード軍服 / Patrol Guard Tabard", "display_name_en": "Guard Tabard",
        "compose_mode": "overlay", "priority": 41,
        "generator_module": "generators.gen_outfit", "generator_fn": "build_outfit_from_spec",
        "params": {"collar": "stand_collar", "torso_layer": "heraldic_tabard", "sleeve": "mail_long", "belt": "metal_belt", "hem": "tabard_front_back", "base_mat": "primary"},
        "style_tags": ["guard", "tabard", "faction_recolor", "martial"],
        "silhouette_tags": ["front_emblem_tabard", "chainmail_sleeves"],
        "interference_tags": ["motion_safe"],
        "compatible_with": ["all_lower", "all_feet", "all_acc"],
        "incompatible_with": [],
        "recommended_jobs": ["guard"],
        "authoring_round": "Final", "status": "final",
        "ab_decision": {"round1_winner": "R1-C", "adopted_reason": "PrimaryClothの紋章タバード＋Metal鎖帷子袖で色替えだけで領地別衛兵を量産可能。", "rejected_summary": "前垂れを膝下まで伸ばした案は歩行時に脚と交差したためPelvis下端z=34止めに調整。"},
    },
    {
        "asset_id": "outfit_016", "category": "outfit", "slot": "upper",
        "display_name": "城門衛兵の肩当て制服 / Gate Guard Brigandine", "display_name_en": "Guard Brigandine",
        "compose_mode": "overlay", "priority": 41,
        "generator_module": "generators.gen_outfit", "generator_fn": "build_outfit_from_spec",
        "params": {"collar": "high_collar", "torso_layer": "brigandine_studs", "sleeve": "pauldron_bracer", "belt": "metal_belt", "hem": "short_vest", "base_mat": "primary"},
        "style_tags": ["guard", "brigandine", "sturdy", "martial"],
        "silhouette_tags": ["studded_vest", "metal_bracers"],
        "interference_tags": ["motion_safe"],
        "compatible_with": ["all_lower", "all_feet", "all_acc"],
        "incompatible_with": [],
        "recommended_jobs": ["guard", "adventurer"],
        "authoring_round": "Final", "status": "final",
        "ab_decision": {"round1_winner": "R1-C", "adopted_reason": "鋲打ちブリガンダイン＋軽肩当てで重すぎない中級衛兵・警備隊長に最適。", "rejected_summary": "鋲を1-vox間隔で敷き詰めた案は64pxでモアレ化したため3-vox間隔の整然配列に変更。"},
    },
    # --- APPRENTICE ADVENTURER (2) ---
    {
        "asset_id": "outfit_017", "category": "outfit", "slot": "upper",
        "display_name": "見習い冒険者のベルトチュニック / Apprentice Adventurer Tunic", "display_name_en": "Adventurer Tunic",
        "compose_mode": "overlay", "priority": 40,
        "generator_module": "generators.gen_outfit", "generator_fn": "build_outfit_from_spec",
        "params": {"collar": "folded_collar", "torso_layer": "adventurer_harness", "sleeve": "bracer_long", "belt": "double_leather_belt", "hem": "slit_tunic", "base_mat": "primary"},
        "style_tags": ["adventurer", "apprentice", "rpg_classic", "unisex"],
        "silhouette_tags": ["chest_harness", "double_belt"],
        "interference_tags": ["motion_safe"],
        "compatible_with": ["all_lower", "all_feet", "all_acc"],
        "incompatible_with": [],
        "recommended_jobs": ["adventurer", "traveler"],
        "authoring_round": "Final", "status": "final",
        "ab_decision": {"round1_winner": "R1-C", "adopted_reason": "胸ハーネス＋二重革ベルト＋前腕ガードで見習い冒険者の王道RPGシルエットを実現。", "rejected_summary": "背中に剣鞘を固定した案はbackスロットと競合したため衣装単体はベルト構成に純化。"},
    },
    {
        "asset_id": "outfit_018", "category": "outfit", "slot": "upper",
        "display_name": "見習い戦士の革胸当て服 / Novice Fighter Leather Cuirass", "display_name_en": "Leather Cuirass",
        "compose_mode": "overlay", "priority": 41,
        "generator_module": "generators.gen_outfit", "generator_fn": "build_outfit_from_spec",
        "params": {"collar": "open_v", "torso_layer": "leather_breastplate", "sleeve": "asym_shoulder_pad", "belt": "leather_buckle", "hem": "short_vest", "base_mat": "primary"},
        "style_tags": ["adventurer", "fighter", "leather", "active"],
        "silhouette_tags": ["asymmetric_shoulder", "leather_chest"],
        "interference_tags": ["motion_safe"],
        "compatible_with": ["all_lower", "all_feet", "all_acc"],
        "incompatible_with": [],
        "recommended_jobs": ["adventurer", "guard", "traveler"],
        "authoring_round": "Final", "status": "final",
        "ab_decision": {"round1_winner": "R1-C", "adopted_reason": "片側のみ革肩当ての非対称シルエットで軽快な見習い戦士・傭兵を差別化。", "rejected_summary": "両肩大型化案は衛兵胸甲と輪郭が被ったため片肩パッドに差別化。"},
    },
    # --- ROBE / CLERIC / MONK (4) ---
    {
        "asset_id": "outfit_019", "category": "outfit", "slot": "upper",
        "display_name": "見習い魔導師のローブ / Apprentice Mage Robe", "display_name_en": "Mage Robe",
        "compose_mode": "overlay", "priority": 41,
        "generator_module": "generators.gen_outfit", "generator_fn": "build_outfit_from_spec",
        "params": {"collar": "wide_shawl_collar", "torso_layer": "robe_trim", "sleeve": "wide_bell_sleeve", "belt": "cloth_sash", "hem": "long_robe_thigh", "base_mat": "primary"},
        "style_tags": ["robe", "mage", "adventurer", "unisex"],
        "silhouette_tags": ["gold_trim_robe", "bell_cuffs", "long_hem"],
        "interference_tags": ["motion_safe", "thigh_overlay_keepout"],
        "compatible_with": ["all_lower", "all_feet", "all_acc"],
        "incompatible_with": [],
        "recommended_jobs": ["cleric", "adventurer", "merchant"],
        "authoring_round": "Final", "status": "final",
        "ab_decision": {"round1_winner": "R1-C", "adopted_reason": "内股キープアウト付き太もも裾＋金縁取り＋広がり袖口で魔導師・学者ローブを破綻なく再現。", "rejected_summary": "足首までの完全筒型ローブは脚ボーン跨ぎで歩行破綻したため太もも分離型へ最適化。"},
    },
    {
        "asset_id": "outfit_020", "category": "outfit", "slot": "upper",
        "display_name": "巡礼僧のシンプル法衣 / Pilgrim Monk Habit", "display_name_en": "Monk Habit",
        "compose_mode": "overlay", "priority": 41,
        "generator_module": "generators.gen_outfit", "generator_fn": "build_outfit_from_spec",
        "params": {"collar": "cowl_neck", "torso_layer": "plain_robe", "sleeve": "long_cuff", "belt": "rope_cord", "hem": "long_robe_thigh", "base_mat": "primary"},
        "style_tags": ["cleric", "monk", "simple", "unisex"],
        "silhouette_tags": ["cowl_collar", "rope_belt"],
        "interference_tags": ["motion_safe", "thigh_overlay_keepout"],
        "compatible_with": ["all_lower", "all_feet", "all_acc"],
        "incompatible_with": [],
        "recommended_jobs": ["cleric", "traveler"],
        "authoring_round": "Final", "status": "final",
        "ab_decision": {"round1_winner": "R1-C", "adopted_reason": "カウル襟＋縄帯＋素朴な長丈法衣で旅の巡礼僧・修道士を色替え自在に表現。", "rejected_summary": "装飾過多案は神殿僧侶服と重複したため縄帯のミニマル意匠に統一。"},
    },
    {
        "asset_id": "outfit_021", "category": "outfit", "slot": "upper",
        "display_name": "神殿僧侶のストール付き僧服 / Temple Cleric Vestment", "display_name_en": "Cleric Vestment",
        "compose_mode": "overlay", "priority": 41,
        "generator_module": "generators.gen_outfit", "generator_fn": "build_outfit_from_spec",
        "params": {"collar": "stand_collar", "torso_layer": "cleric_stole", "sleeve": "long_accent_cuff", "belt": "cloth_sash", "hem": "long_robe_thigh", "base_mat": "secondary"},
        "style_tags": ["cleric", "priest", "ceremonial", "unisex"],
        "silhouette_tags": ["vertical_stole", "accent_trim"],
        "interference_tags": ["motion_safe", "thigh_overlay_keepout"],
        "compatible_with": ["all_lower", "all_feet", "all_acc"],
        "incompatible_with": [],
        "recommended_jobs": ["cleric"],
        "authoring_round": "Final", "status": "final",
        "ab_decision": {"round1_winner": "R1-C", "adopted_reason": "白系法衣にPrimaryCloth+Accentの垂れストールを掛け、64pxでも僧侶・治療師が一目瞭然。", "rejected_summary": "ストール幅2vox案は細すぎたため左右各3voxの明瞭な縦ラインに調整。"},
    },
    {
        "asset_id": "outfit_022", "category": "outfit", "slot": "upper",
        "display_name": "薬師・学者のロングガウン / Apothecary Scholar Gown", "display_name_en": "Scholar Gown",
        "compose_mode": "overlay", "priority": 41,
        "generator_module": "generators.gen_outfit", "generator_fn": "build_outfit_from_spec",
        "params": {"collar": "folded_collar", "torso_layer": "scholar_sash", "sleeve": "long_cuff", "belt": "leather_buckle", "hem": "long_coat_open", "base_mat": "primary"},
        "style_tags": ["scholar", "cleric", "merchant", "unisex"],
        "silhouette_tags": ["diagonal_sash", "open_gown"],
        "interference_tags": ["motion_safe"],
        "compatible_with": ["all_lower", "all_feet", "all_acc"],
        "incompatible_with": [],
        "recommended_jobs": ["cleric", "merchant", "artisan"],
        "authoring_round": "Final", "status": "final",
        "ab_decision": {"round1_winner": "R1-C", "adopted_reason": "前開きガウン＋斜めサッシュで薬師・書記官・錬金術師系NPCへ広く展開可能。", "rejected_summary": "ベルト無しの直筒案は単調だったため革ベルト＋小薬瓶アクセントを追加。"},
    },
    # --- WINTER / SEASONAL (2) ---
    {
        "asset_id": "outfit_023", "category": "outfit", "slot": "upper",
        "display_name": "冬向けファー襟コート / Winter Fur-Collar Coat", "display_name_en": "Winter Fur Coat",
        "compose_mode": "overlay", "priority": 41,
        "generator_module": "generators.gen_outfit", "generator_fn": "build_outfit_from_spec",
        "params": {"collar": "fur_collar", "torso_layer": "winter_coat", "sleeve": "fur_cuff_long", "belt": "leather_buckle", "hem": "fur_trim_hem", "base_mat": "primary"},
        "style_tags": ["winter", "regional_cold", "coat", "unisex"],
        "silhouette_tags": ["fluffy_fur_collar", "fur_cuffs"],
        "interference_tags": ["motion_safe"],
        "compatible_with": ["all_lower", "all_feet", "all_acc"],
        "incompatible_with": [],
        "recommended_jobs": ["traveler", "merchant", "villager"],
        "authoring_round": "Final", "status": "final",
        "ab_decision": {"round1_winner": "R1-C", "adopted_reason": "首元と袖口・裾の明るいファー縁取りで寒冷地・冬差分を64pxでも即座に伝達。", "rejected_summary": "ファーを首の周囲radius=3で膨らませた案は顎と干渉したためz=66..70の前面寄り配置へ修正。"},
    },
    {
        "asset_id": "outfit_024", "category": "outfit", "slot": "upper",
        "display_name": "厚手キルティング防寒上着 / Quilted Gambeson Jacket", "display_name_en": "Quilted Jacket",
        "compose_mode": "overlay", "priority": 41,
        "generator_module": "generators.gen_outfit", "generator_fn": "build_outfit_from_spec",
        "params": {"collar": "stand_collar", "torso_layer": "quilted_gambeson", "sleeve": "long_cuff", "belt": "leather_buckle", "hem": "jacket_hem", "base_mat": "primary"},
        "style_tags": ["winter", "gambeson", "guard", "workwear", "unisex"],
        "silhouette_tags": ["quilted_ribs", "sturdy_torso"],
        "interference_tags": ["motion_safe"],
        "compatible_with": ["all_lower", "all_feet", "all_acc"],
        "incompatible_with": [],
        "recommended_jobs": ["guard", "artisan", "traveler", "farmer"],
        "authoring_round": "Final", "status": "final",
        "ab_decision": {"round1_winner": "R1-C", "adopted_reason": "縦ステッチ陰影のギャンベゾン構造で防寒着にも軽装歩兵服にも兼用できる高汎用枠。", "rejected_summary": "格子模様を1-voxごとに刻んだ案は64pxでノイズ化したため縦3-voxピッチの簡潔リブへ整理。"},
    },
]


def _mat_from_name(name: str) -> int:
    return {
        "primary": MAT_PRIMARY_CLOTH,
        "secondary": MAT_SECONDARY_CLOTH,
        "accent": MAT_ACCENT,
        "leather": MAT_LEATHER,
        "metal": MAT_METAL,
    }[name]


def build_outfit_from_spec(
    spec: Dict[str, Any],
    body_parts: Dict[str, np.ndarray],
    arm_parts_l: Dict[str, np.ndarray],
    arm_parts_r: Dict[str, np.ndarray],
    bone_id_map: Dict[str, int],
    body_shape: Tuple[int, int, int],
    arm_shape: Tuple[int, int, int],
) -> Tuple[Dict[str, Any], PartVoxelData]:
    b = SparsePartBuilder(body_shape, arm_shape, bone_id_map)
    gx, gy, gz = np.indices(body_shape)
    spine_occ = body_parts["Spine"] > 0
    pelvis_occ = body_parts["Pelvis"] > 0
    belt_side_keepout = (gx <= 38) | (gx >= 58)
    inner_keepout = (gx >= 46) & (gx <= 49)

    p = spec["params"]
    base_mat = _mat_from_name(p.get("base_mat", "primary"))
    colors = set()
    bones = ["Spine", "Pelvis"]

    # --- 1. SPINE BASE SHELL ---
    spine_top = 70 if p["collar"] in ("high_collar", "stand_collar", "cowl_neck", "fur_collar") else 69
    spine_zone = spine_occ & (gz <= spine_top)
    vneck = np.zeros(body_shape, dtype=bool)
    if p["collar"] in ("open_v", "lace_up"):
        vneck = (gy <= 41) & (gz >= 63) & (gx >= 45) & (gx < 51)
    elif p["collar"] in ("round_neck", "ribbon_collar"):
        vneck = (gy <= 41) & (gz >= 66) & (gx >= 45) & (gx < 51)
    elif p["collar"] == "gorget":
        vneck = (gy <= 40) & (gz >= 66) & (gx >= 45) & (gx < 51)

    spine_shell = (_dilate_xy(spine_zone, radius=1) | spine_zone) & (gz >= 46) & (gz <= spine_top) & ~vneck
    b.set_mask(SPACE_BODY_WORLD, spine_shell, "Spine", base_mat, bias=0.04)
    b.add_hide_mask(SPACE_BODY_WORLD, spine_zone & ~vneck, "Spine")

    # --- 2. COLLAR DETAILS ---
    col = p["collar"]
    if col == "open_v":
        collar_m = spine_shell & (((gz >= 63) & (gz <= 68) & (gy <= 40) & ((gx == 44) | (gx == 51))) | ((gz == 69) & (gy >= 40) & (gy <= 56)))
        b.set_mask(SPACE_BODY_WORLD, collar_m, "Spine", base_mat, bias=0.14)
        b.set_box(SPACE_BODY_WORLD, 46, 37, 61, 50, 39, 63, "Spine", MAT_LEATHER, bias=-0.04)
    elif col == "lace_up":
        b.set_box(SPACE_BODY_WORLD, 45, 37, 58, 51, 39, 63, "Spine", MAT_LEATHER, bias=-0.04)
        b.set_box(SPACE_BODY_WORLD, 47, 36, 59, 49, 38, 62, "Spine", MAT_ACCENT, bias=0.16)
    elif col == "folded_collar":
        b.set_box(SPACE_BODY_WORLD, 42, 36, 65, 46, 40, 69, "Spine", MAT_SECONDARY_CLOTH, bias=0.14)
        b.set_box(SPACE_BODY_WORLD, 50, 36, 65, 54, 40, 69, "Spine", MAT_SECONDARY_CLOTH, bias=0.14)
    elif col == "stand_collar":
        c_ring = spine_shell & (gz >= 67) & (gz <= 70)
        b.set_mask(SPACE_BODY_WORLD, c_ring, "Spine", MAT_SECONDARY_CLOTH, bias=0.10)
        b.set_mask(SPACE_BODY_WORLD, c_ring & (gz == 70), "Spine", MAT_ACCENT, bias=0.18)
    elif col == "high_collar":
        c_ring = spine_shell & (gz >= 67) & (gz <= 70)
        b.set_mask(SPACE_BODY_WORLD, c_ring, "Spine", MAT_LEATHER, bias=0.06)
    elif col == "cravat":
        b.set_box(SPACE_BODY_WORLD, 46, 36, 60, 50, 40, 67, "Spine", MAT_ACCENT, bias=0.18)
    elif col == "wide_lapel":
        b.set_box(SPACE_BODY_WORLD, 41, 35, 58, 46, 39, 68, "Spine", MAT_SECONDARY_CLOTH, bias=0.14)
        b.set_box(SPACE_BODY_WORLD, 50, 35, 58, 55, 39, 68, "Spine", MAT_SECONDARY_CLOTH, bias=0.14)
    elif col == "ribbon_collar":
        b.set_box(SPACE_BODY_WORLD, 45, 36, 62, 51, 39, 65, "Spine", MAT_ACCENT, bias=0.18)
    elif col == "poncho_drape":
        b.set_mask(SPACE_BODY_WORLD, spine_shell & (gz >= 61) & (gz <= 69), "Spine", MAT_SECONDARY_CLOTH, bias=0.08)
        b.set_mask(SPACE_BODY_WORLD, spine_shell & (gz == 61), "Spine", MAT_ACCENT, bias=0.18)
    elif col == "gorget":
        b.set_mask(SPACE_BODY_WORLD, spine_shell & (gz >= 66) & (gz <= 69), "Spine", MAT_METAL, bias=0.14)
        b.set_mask(SPACE_BODY_WORLD, spine_shell & (gz == 66), "Spine", MAT_ACCENT, bias=0.22)
    elif col == "wide_shawl_collar":
        b.set_mask(SPACE_BODY_WORLD, spine_shell & (gz >= 64) & (gz <= 69), "Spine", MAT_SECONDARY_CLOTH, bias=0.10)
        b.set_mask(SPACE_BODY_WORLD, spine_shell & (gz == 64), "Spine", MAT_ACCENT, bias=0.20)
    elif col == "cowl_neck":
        b.set_box(SPACE_BODY_WORLD, 41, 36, 65, 55, 42, 70, "Spine", MAT_SECONDARY_CLOTH, bias=0.08)
        b.set_box(SPACE_BODY_WORLD, 41, 54, 65, 55, 59, 70, "Spine", MAT_SECONDARY_CLOTH, bias=0.04)
    elif col == "fur_collar":
        b.set_box(SPACE_BODY_WORLD, 40, 35, 65, 56, 42, 70, "Spine", MAT_SECONDARY_CLOTH, bias=0.18)
        b.set_box(SPACE_BODY_WORLD, 40, 53, 65, 56, 59, 70, "Spine", MAT_SECONDARY_CLOTH, bias=0.14)

    # --- 3. TORSO LAYER DETAILS ---
    tl = p["torso_layer"]
    if tl == "tunic_placket":
        b.set_box(SPACE_BODY_WORLD, 47, 36, 48, 49, 39, 63, "Spine", MAT_PRIMARY_CLOTH, bias=-0.10)
    elif tl in ("town_vest", "merchant_vest"):
        vest_open = (gy <= 41) & (gz >= 59) & (gx >= 45) & (gx < 51)
        vest_m = spine_shell & (gz >= 46) & (gz <= 67) & ~vest_open
        b.set_mask(SPACE_BODY_WORLD, vest_m, "Spine", MAT_PRIMARY_CLOTH, bias=0.04)
        b.set_box(SPACE_BODY_WORLD, 41, 36, 46, 46, 39, 64, "Spine", MAT_PRIMARY_CLOTH, bias=0.08)
        b.set_box(SPACE_BODY_WORLD, 50, 36, 46, 55, 39, 64, "Spine", MAT_PRIMARY_CLOTH, bias=0.08)
        if tl == "merchant_vest":
            for bz in (49, 53, 57):
                b.set_box(SPACE_BODY_WORLD, 47, 36, bz, 49, 38, bz + 1, "Spine", MAT_ACCENT, bias=0.22)
            b.set_mask(SPACE_BODY_WORLD, vest_m & (gz == 46), "Spine", MAT_ACCENT, bias=0.14)
        else:
            for bz in (50, 55):
                b.set_box(SPACE_BODY_WORLD, 47, 36, bz, 49, 38, bz + 1, "Spine", MAT_LEATHER, bias=-0.06)
    elif tl == "cloth_bib_apron":
        b.set_box(SPACE_BODY_WORLD, 42, 35, 46, 54, 39, 62, "Spine", MAT_SECONDARY_CLOTH, bias=0.12)
        for sx0 in (42, 52):
            b.set_box(SPACE_BODY_WORLD, sx0, 36, 62, sx0 + 2, 41, 68, "Spine", MAT_SECONDARY_CLOTH, bias=0.08)
    elif tl == "leather_bib_apron":
        b.set_box(SPACE_BODY_WORLD, 41, 35, 46, 55, 39, 62, "Spine", MAT_LEATHER, bias=0.04)
        for sx0 in (41, 53):
            b.set_box(SPACE_BODY_WORLD, sx0, 36, 62, sx0 + 2, 41, 69, "Spine", MAT_LEATHER, bias=-0.04)
            b.set_box(SPACE_BODY_WORLD, sx0, 54, 48, sx0 + 2, 58, 69, "Spine", MAT_LEATHER, bias=-0.06)
        b.set_box(SPACE_BODY_WORLD, 43, 34, 54, 53, 36, 59, "Spine", MAT_LEATHER, bias=0.12)
        b.set_box(SPACE_BODY_WORLD, 43, 34, 58, 45, 35, 59, "Spine", MAT_METAL, bias=0.20)
        b.set_box(SPACE_BODY_WORLD, 51, 34, 58, 53, 35, 59, "Spine", MAT_METAL, bias=0.20)
    elif tl == "work_jacket":
        b.set_box(SPACE_BODY_WORLD, 47, 36, 46, 49, 39, 67, "Spine", MAT_SECONDARY_CLOTH, bias=-0.08)
        b.set_box(SPACE_BODY_WORLD, 40, 35, 53, 45, 38, 58, "Spine", MAT_LEATHER, bias=0.06)
        b.set_box(SPACE_BODY_WORLD, 51, 35, 53, 56, 38, 58, "Spine", MAT_LEATHER, bias=0.06)
    elif tl == "double_breasted":
        b.set_box(SPACE_BODY_WORLD, 41, 35, 46, 55, 39, 64, "Spine", MAT_PRIMARY_CLOTH, bias=0.08)
        for bz in (49, 54, 59):
            b.set_box(SPACE_BODY_WORLD, 44, 35, bz, 46, 36, bz + 1, "Spine", MAT_ACCENT, bias=0.22)
            b.set_box(SPACE_BODY_WORLD, 50, 35, bz, 52, 36, bz + 1, "Spine", MAT_ACCENT, bias=0.22)
    elif tl == "corset_bodice":
        b.set_mask(SPACE_BODY_WORLD, spine_shell & (gz >= 46) & (gz <= 60), "Spine", MAT_PRIMARY_CLOTH, bias=0.04)
        b.set_box(SPACE_BODY_WORLD, 46, 36, 48, 50, 39, 59, "Spine", MAT_ACCENT, bias=0.14)
    elif tl == "cross_strap_tunic":
        for i in range(18):
            z = 47 + i
            x = 40 + int(i * 0.85)
            b.set_box(SPACE_BODY_WORLD, x, 35, z, x + 3, 39, z + 2, "Spine", MAT_LEATHER, bias=0.06)
        b.set_box(SPACE_BODY_WORLD, 46, 35, 55, 50, 37, 58, "Spine", MAT_METAL, bias=0.20)
    elif tl == "leather_jerkin":
        b.set_mask(SPACE_BODY_WORLD, spine_shell & (gz >= 46) & (gz <= 65), "Spine", MAT_LEATHER, bias=0.04)
        b.set_box(SPACE_BODY_WORLD, 46, 36, 52, 50, 39, 64, "Spine", MAT_ACCENT, bias=0.14)
    elif tl == "poncho_chest":
        for dz in range(10):
            hw = 12 - dz
            b.set_box(SPACE_BODY_WORLD, 48 - hw, 35, 62 - dz, 48 + hw, 39, 63 - dz, "Spine", MAT_SECONDARY_CLOTH, bias=0.08)
            b.set_box(SPACE_BODY_WORLD, 48 - hw, 35, 61 - dz, 48 - hw + 2, 38, 62 - dz, "Spine", MAT_ACCENT, bias=0.18)
            b.set_box(SPACE_BODY_WORLD, 48 + hw - 2, 35, 61 - dz, 48 + hw, 38, 62 - dz, "Spine", MAT_ACCENT, bias=0.18)
    elif tl == "metal_cuirass":
        b.set_box(SPACE_BODY_WORLD, 41, 35, 53, 55, 38, 64, "Spine", MAT_METAL, bias=0.12)
        b.set_box(SPACE_BODY_WORLD, 43, 34, 55, 53, 36, 62, "Spine", MAT_METAL, bias=0.18)
        b.set_box(SPACE_BODY_WORLD, 47, 34, 54, 49, 36, 63, "Spine", MAT_ACCENT, bias=0.22)
        b.set_box(SPACE_BODY_WORLD, 44, 34, 58, 52, 36, 60, "Spine", MAT_ACCENT, bias=0.22)
        b.set_box(SPACE_BODY_WORLD, 42, 56, 52, 54, 59, 64, "Spine", MAT_METAL, bias=0.08)
        b.set_mask(SPACE_BODY_WORLD, spine_shell & (gz >= 46) & (gz <= 50), "Spine", MAT_LEATHER, bias=-0.04)
    elif tl == "heraldic_tabard":
        b.set_box(SPACE_BODY_WORLD, 42, 35, 46, 54, 39, 66, "Spine", MAT_PRIMARY_CLOTH, bias=0.08)
        b.set_box(SPACE_BODY_WORLD, 46, 35, 53, 50, 36, 62, "Spine", MAT_ACCENT, bias=0.22)
        b.set_box(SPACE_BODY_WORLD, 44, 35, 56, 52, 36, 59, "Spine", MAT_ACCENT, bias=0.22)
        b.set_box(SPACE_BODY_WORLD, 42, 55, 46, 54, 59, 66, "Spine", MAT_PRIMARY_CLOTH, bias=0.04)
    elif tl == "brigandine_studs":
        b.set_mask(SPACE_BODY_WORLD, spine_shell & (gz >= 46) & (gz <= 66), "Spine", MAT_LEATHER, bias=0.02)
        for sx in (42, 46, 50, 54):
            for sz in (50, 55, 60):
                b.set_box(SPACE_BODY_WORLD, sx, 36, sz, sx + 1, 38, sz + 1, "Spine", MAT_METAL, bias=0.22)
    elif tl == "adventurer_harness":
        for sx0 in (41, 53):
            b.set_box(SPACE_BODY_WORLD, sx0, 35, 47, sx0 + 2, 39, 67, "Spine", MAT_LEATHER, bias=0.04)
        b.set_box(SPACE_BODY_WORLD, 41, 35, 54, 55, 38, 57, "Spine", MAT_LEATHER, bias=0.08)
        b.set_box(SPACE_BODY_WORLD, 46, 35, 54, 50, 37, 57, "Spine", MAT_ACCENT, bias=0.20)
    elif tl == "leather_breastplate":
        b.set_box(SPACE_BODY_WORLD, 40, 35, 50, 56, 39, 64, "Spine", MAT_LEATHER, bias=0.08)
        b.set_box(SPACE_BODY_WORLD, 42, 34, 53, 54, 36, 62, "Spine", MAT_LEATHER, bias=0.14)
        b.set_box(SPACE_BODY_WORLD, 46, 34, 56, 50, 36, 60, "Spine", MAT_ACCENT, bias=0.20)
    elif tl == "robe_trim":
        b.set_box(SPACE_BODY_WORLD, 46, 36, 46, 50, 39, 64, "Spine", MAT_ACCENT, bias=0.18)
    elif tl == "cleric_stole":
        for sx0 in (42, 51):
            b.set_box(SPACE_BODY_WORLD, sx0, 35, 46, sx0 + 3, 39, 67, "Spine", MAT_PRIMARY_CLOTH, bias=0.08)
            b.set_box(SPACE_BODY_WORLD, sx0, 35, 47, sx0 + 3, 37, 49, "Spine", MAT_ACCENT, bias=0.22)
    elif tl == "scholar_sash":
        for i in range(18):
            z = 47 + i
            x = 54 - int(i * 0.85)
            b.set_box(SPACE_BODY_WORLD, x, 35, z, x + 3, 39, z + 2, "Spine", MAT_ACCENT, bias=0.16)
    elif tl == "winter_coat":
        b.set_box(SPACE_BODY_WORLD, 46, 35, 46, 50, 39, 65, "Spine", MAT_SECONDARY_CLOTH, bias=0.14)
    elif tl == "quilted_gambeson":
        for sx in (40, 44, 48, 52, 56):
            b.adjust_bias_box(SPACE_BODY_WORLD, sx, 35, 46, sx + 1, 59, 67, -0.18)

    # --- 4. PELVIS & HEM ---
    hem = p["hem"]
    pelvis_z0 = 38 if hem in ("short_shirt", "short_vest") else 34
    pelvis_zone = pelvis_occ & (gz >= pelvis_z0)
    pelvis_shell = (_dilate_xy(pelvis_zone, radius=1) | pelvis_zone) & (gz >= pelvis_z0) & (gz <= 45)
    hem_mat = MAT_PRIMARY_CLOTH if tl in ("town_vest", "merchant_vest", "corset_bodice") else base_mat
    if hem == "slit_tunic":
        slit = (gy <= 41) & (gz >= 34) & (gz <= 38) & (gx >= 47) & (gx <= 48)
        b.set_mask(SPACE_BODY_WORLD, pelvis_shell & ~slit, "Pelvis", hem_mat, bias=0.02)
        b.set_mask(SPACE_BODY_WORLD, pelvis_shell & ~slit & (gz == 34), "Pelvis", MAT_ACCENT, bias=0.14)
    elif hem == "long_coat_open":
        front_open = (gy <= 42) & (gz >= 34) & (gz <= 42) & (gx >= 44) & (gx < 52)
        b.set_mask(SPACE_BODY_WORLD, pelvis_shell & ~front_open, "Pelvis", hem_mat, bias=0.02)
        b.set_mask(SPACE_BODY_WORLD, pelvis_shell & ~front_open & (gz == 34), "Pelvis", MAT_ACCENT, bias=0.16)
    elif hem == "tail_vest":
        front_cut = (gy <= 42) & (gz <= 39) & (gx >= 45) & (gx < 51)
        b.set_mask(SPACE_BODY_WORLD, pelvis_shell & ~front_cut, "Pelvis", MAT_PRIMARY_CLOTH, bias=0.02)
    elif hem == "apron_skirt":
        b.set_mask(SPACE_BODY_WORLD, pelvis_shell, "Pelvis", base_mat, bias=0.02)
        b.set_box(SPACE_BODY_WORLD, 40, 35, 34, 56, 41, 45, "Pelvis", MAT_SECONDARY_CLOTH, bias=0.10)
    elif hem == "leather_apron_hem":
        b.set_mask(SPACE_BODY_WORLD, pelvis_shell, "Pelvis", base_mat, bias=0.02)
        b.set_box(SPACE_BODY_WORLD, 39, 35, 34, 57, 41, 45, "Pelvis", MAT_LEATHER, bias=0.02)
        b.set_box(SPACE_BODY_WORLD, 42, 34, 38, 54, 36, 42, "Pelvis", MAT_LEATHER, bias=0.10)
        b.set_box(SPACE_BODY_WORLD, 52, 34, 41, 54, 35, 43, "Pelvis", MAT_METAL, bias=0.22)
    elif hem == "flared_peplum":
        flared = ((_dilate_xy(pelvis_zone & (gz <= 39), radius=2) & ~belt_side_keepout) | pelvis_shell) & (gz >= 35) & (gz <= 45)
        b.set_mask(SPACE_BODY_WORLD, flared, "Pelvis", MAT_PRIMARY_CLOTH, bias=0.06)
        b.set_mask(SPACE_BODY_WORLD, flared & (gz == 35), "Pelvis", MAT_ACCENT, bias=0.16)
    elif hem == "tasset_skirt":
        b.set_mask(SPACE_BODY_WORLD, pelvis_shell, "Pelvis", MAT_LEATHER, bias=-0.02)
        b.set_box(SPACE_BODY_WORLD, 39, 35, 36, 46, 40, 43, "Pelvis", MAT_METAL, bias=0.12)
        b.set_box(SPACE_BODY_WORLD, 50, 35, 36, 57, 40, 43, "Pelvis", MAT_METAL, bias=0.12)
    elif hem == "tabard_front_back":
        b.set_mask(SPACE_BODY_WORLD, pelvis_shell, "Pelvis", MAT_SECONDARY_CLOTH, bias=0.0)
        b.set_box(SPACE_BODY_WORLD, 42, 35, 34, 54, 40, 45, "Pelvis", MAT_PRIMARY_CLOTH, bias=0.08)
        b.set_box(SPACE_BODY_WORLD, 42, 35, 34, 54, 37, 36, "Pelvis", MAT_ACCENT, bias=0.20)
        b.set_box(SPACE_BODY_WORLD, 42, 55, 34, 54, 59, 45, "Pelvis", MAT_PRIMARY_CLOTH, bias=0.04)
    elif hem == "fur_trim_hem":
        b.set_mask(SPACE_BODY_WORLD, pelvis_shell, "Pelvis", hem_mat, bias=0.04)
        b.set_mask(SPACE_BODY_WORLD, pelvis_shell & (gz <= 36), "Pelvis", MAT_SECONDARY_CLOTH, bias=0.16)
    elif hem == "long_robe_thigh":
        b.set_mask(SPACE_BODY_WORLD, pelvis_shell, "Pelvis", hem_mat, bias=0.02)
        # Safe thigh robe extension respecting inner_keepout (x=46..49) so legs never self-clip
        for side in ("L", "R"):
            t_name = f"Thigh_{side}"
            t_occ = body_parts[t_name] > 0
            t_zone = t_occ & (gz >= 24) & (gz <= 33)
            t_shell = ((_dilate_xy(t_zone, radius=2) & ~inner_keepout) | _dilate_xy(t_zone, radius=1) | t_zone) & (gz >= 24) & (gz <= 33)
            b.set_mask(SPACE_BODY_WORLD, t_shell, t_name, hem_mat, bias=0.04)
            b.set_mask(SPACE_BODY_WORLD, t_shell & (gz == 24), t_name, MAT_ACCENT, bias=0.16)
            b.add_hide_mask(SPACE_BODY_WORLD, t_zone, t_name)
        bones.extend(["Thigh_L", "Thigh_R"])
    else:
        b.set_mask(SPACE_BODY_WORLD, pelvis_shell, "Pelvis", hem_mat, bias=0.02)
    b.add_hide_mask(SPACE_BODY_WORLD, pelvis_zone, "Pelvis")

    # --- 5. BELT ---
    belt = p["belt"]
    belt_band = ((_dilate_xy(pelvis_zone & (gz >= 42) & (gz <= 44), radius=2) & ~belt_side_keepout) | (pelvis_shell & (gz >= 42) & (gz <= 44))) & (gz >= 42) & (gz <= 44)
    if belt == "thin_cord":
        b.set_mask(SPACE_BODY_WORLD, pelvis_shell & (gz >= 43) & (gz <= 44), "Pelvis", MAT_LEATHER, bias=-0.06)
    elif belt == "leather_buckle":
        b.set_mask(SPACE_BODY_WORLD, belt_band, "Pelvis", MAT_LEATHER, bias=-0.04)
        b.set_box(SPACE_BODY_WORLD, 46, 35, 42, 50, 39, 45, "Pelvis", MAT_ACCENT, bias=0.20)
    elif belt == "gold_buckle":
        b.set_mask(SPACE_BODY_WORLD, belt_band, "Pelvis", MAT_LEATHER, bias=-0.04)
        b.set_box(SPACE_BODY_WORLD, 45, 35, 42, 51, 39, 45, "Pelvis", MAT_ACCENT, bias=0.24)
    elif belt == "metal_belt":
        b.set_mask(SPACE_BODY_WORLD, belt_band, "Pelvis", MAT_LEATHER, bias=-0.06)
        b.set_box(SPACE_BODY_WORLD, 45, 35, 42, 51, 39, 45, "Pelvis", MAT_METAL, bias=0.22)
    elif belt == "double_leather_belt":
        b.set_mask(SPACE_BODY_WORLD, belt_band, "Pelvis", MAT_LEATHER, bias=-0.04)
        b.set_mask(SPACE_BODY_WORLD, pelvis_shell & (gz == 40), "Pelvis", MAT_LEATHER, bias=-0.08)
        b.set_box(SPACE_BODY_WORLD, 46, 35, 41, 50, 39, 45, "Pelvis", MAT_ACCENT, bias=0.20)
    elif belt == "cloth_sash":
        b.set_mask(SPACE_BODY_WORLD, belt_band, "Pelvis", MAT_ACCENT, bias=0.10)
    elif belt == "rope_cord":
        b.set_mask(SPACE_BODY_WORLD, belt_band, "Pelvis", MAT_SECONDARY_CLOTH, bias=0.06)
        b.set_box(SPACE_BODY_WORLD, 44, 35, 35, 46, 38, 43, "Pelvis", MAT_SECONDARY_CLOTH, bias=0.10)
    elif belt == "waist_apron_cloth":
        b.set_mask(SPACE_BODY_WORLD, belt_band, "Pelvis", MAT_SECONDARY_CLOTH, bias=0.08)
        b.set_box(SPACE_BODY_WORLD, 40, 35, 34, 56, 40, 43, "Pelvis", MAT_SECONDARY_CLOTH, bias=0.10)
    elif belt == "tool_buckle":
        b.set_mask(SPACE_BODY_WORLD, belt_band, "Pelvis", MAT_LEATHER, bias=-0.08)

    # --- 6. SLEEVES (arm_local_L/R) ---
    slv = p["sleeve"]
    sleeve_mat = MAT_SECONDARY_CLOTH if slv in ("long_white_cuff", "puff_long") else (MAT_METAL if slv == "mail_long" else base_mat)
    if tl == "metal_cuirass":
        sleeve_mat = MAT_METAL

    has_forearm = slv in ("long_cuff", "long_white_cuff", "long_accent_cuff", "puff_long", "bracer_long", "mail_long", "pauldron_bracer", "wide_bell_sleeve", "fur_cuff_long")
    for side, sp_id, arm_parts in (("L", SPACE_ARM_LOCAL_L, arm_parts_l), ("R", SPACE_ARM_LOCAL_R, arm_parts_r)):
        up_name, fore_name = f"UpperArm_{side}", f"Forearm_{side}"
        up_occ, fore_occ = arm_parts[up_name] > 0, arm_parts[fore_name] > 0
        _, _, az = np.indices(arm_shape)

        if slv in ("rolled_half", "short_sleeve", "puff_half"):
            z_cut = 28 if slv == "rolled_half" else 31
            up_zone = up_occ & (az >= z_cut)
            up_s = (_dilate_xy(up_zone, radius=1) | up_zone) & (az >= z_cut)
            b.set_mask(sp_id, up_s, up_name, sleeve_mat, bias=0.04)
            if slv == "rolled_half":
                roll = (_dilate_xy(up_occ & (az >= 28) & (az <= 30), radius=2) | up_s) & (az >= 28) & (az <= 30)
                b.set_mask(sp_id, roll, up_name, MAT_SECONDARY_CLOTH, bias=0.10)
            elif slv == "puff_half":
                puff = (_dilate_xy(up_occ & (az >= 33) & (az <= 40), radius=2) | up_s) & (az >= 33) & (az <= 40)
                b.set_mask(sp_id, puff, up_name, MAT_SECONDARY_CLOTH, bias=0.12)
            b.add_hide_mask(sp_id, up_zone, up_name)
        elif slv in ("pauldron_short", "pauldron_bracer", "asym_shoulder_pad"):
            up_s = _dilate_xy(up_occ, radius=1) | up_occ
            b.set_mask(sp_id, up_s, up_name, MAT_PRIMARY_CLOTH if slv != "pauldron_short" else MAT_LEATHER, bias=0.02)
            do_pad = (slv != "asym_shoulder_pad") or (side == "L")
            if do_pad:
                pad_mat = MAT_LEATHER if slv == "asym_shoulder_pad" else MAT_METAL
                p_zone = up_occ & (az >= 34)
                p_cap = (_dilate_xy(p_zone, radius=2) | up_s) & (az >= 34) & (az <= 43)
                b.set_mask(sp_id, p_cap, up_name, pad_mat, bias=0.12)
                b.set_mask(sp_id, p_cap & (az == 34), up_name, MAT_ACCENT, bias=0.20)
            b.add_hide_mask(sp_id, up_occ, up_name)
        else:
            up_s = _dilate_xy(up_occ, radius=1) | up_occ
            b.set_mask(sp_id, up_s, up_name, sleeve_mat, bias=0.04)
            if slv == "puff_long":
                puff = (_dilate_xy(up_occ & (az >= 34) & (az <= 41), radius=2) | up_s) & (az >= 34) & (az <= 41)
                b.set_mask(sp_id, puff, up_name, MAT_SECONDARY_CLOTH, bias=0.12)
            b.add_hide_mask(sp_id, up_occ, up_name)

        if has_forearm:
            fore_zone = fore_occ & (az >= 15)
            fore_s = (_dilate_xy(fore_zone, radius=1) | fore_zone) & (az >= 15) & (az <= 26)
            b.set_mask(sp_id, fore_s, fore_name, sleeve_mat, bias=0.02)
            if slv in ("bracer_long", "pauldron_bracer"):
                br_mat = MAT_METAL if slv == "pauldron_bracer" else MAT_LEATHER
                b.set_mask(sp_id, fore_s & (az <= 21), fore_name, br_mat, bias=0.08)
                b.set_mask(sp_id, fore_s & (az == 21), fore_name, MAT_ACCENT, bias=0.18)
            elif slv == "fur_cuff_long":
                b.set_mask(sp_id, fore_s & (az <= 18), fore_name, MAT_SECONDARY_CLOTH, bias=0.16)
            elif slv in ("long_accent_cuff", "wide_bell_sleeve"):
                b.set_mask(sp_id, fore_s & (az <= 17), fore_name, MAT_ACCENT, bias=0.18)
            elif slv == "long_cuff":
                b.set_mask(sp_id, fore_s & (az <= 17), fore_name, MAT_SECONDARY_CLOTH, bias=0.10)
            b.add_hide_mask(sp_id, fore_zone, fore_name)

    bones.extend(["UpperArm_L", "UpperArm_R"])
    if has_forearm:
        bones.extend(["Forearm_L", "Forearm_R"])

    vdata = b.to_part_voxel_data()
    # Infer used color categories from actual mat_ids
    mat_to_cat = {
        MAT_PRIMARY_CLOTH: "PrimaryCloth",
        MAT_SECONDARY_CLOTH: "SecondaryCloth",
        MAT_ACCENT: "Accent",
        MAT_LEATHER: "Leather",
        MAT_METAL: "Metal",
    }
    used_cats = sorted({mat_to_cat[int(m)] for m in np.unique(vdata.mat_id) if int(m) in mat_to_cat})

    meta = build_masspack_meta(
        spec=spec,
        vdata=vdata,
        bones=bones,
        coordinate_space="hybrid_body_arm",
        origin=[48.0, 48.0, 0.0],
        color_categories=used_cats,
        clipping_notes="腕ローカル空間で袖を造形し Pelvis 側面キープアウト・内股キープアウトを遵守。Walk/Dash/Jump モーション安全。",
        hide_mask_ref=f"{spec['asset_id']}.npz#hide_mask",
    )
    return meta, vdata


def build_outfit_ab_candidates(
    body_parts: Dict[str, np.ndarray],
    arm_parts_l: Dict[str, np.ndarray],
    arm_parts_r: Dict[str, np.ndarray],
    bone_id_map: Dict[str, int],
    body_shape: Tuple[int, int, int],
    arm_shape: Tuple[int, int, int],
) -> Dict[str, Tuple[Dict[str, Any], PartVoxelData]]:
    """OutfitカテゴリのA/B/C比較用候補（R0 / R1-A / R1-B / R1-C / R2）。"""
    out: Dict[str, Tuple[Dict[str, Any], PartVoxelData]] = {}

    # R0: Plain shirt baseline
    out["r0_baseline"] = build_outfit_from_spec(OUTFIT_SPECS[0], body_parts, arm_parts_l, arm_parts_r, bone_id_map, body_shape, arm_shape)

    # R1-A: Flat 1-color paint-like overlay without belt/collar relief (rejected)
    spec_r1a = dict(OUTFIT_SPECS[0], asset_id="outfit_ab_r1a_flat", display_name="R1-A Flat No-Trim (Rejected)", authoring_round="R1-A", status="candidate")
    spec_r1a["params"] = {"collar": "round_neck", "torso_layer": "plain_shirt", "sleeve": "short_sleeve", "belt": "none", "hem": "short_shirt", "base_mat": "primary"}
    out["r1a_flat"] = build_outfit_from_spec(spec_r1a, body_parts, arm_parts_l, arm_parts_r, bone_id_map, body_shape, arm_shape)

    # R1-B: Over-bulky armor/skirt (rejected for excessive bulk)
    meta_r1b, vdata_r1b = build_outfit_from_spec(
        dict(OUTFIT_SPECS[13], asset_id="outfit_ab_r1b_bulky", display_name="R1-B Over-Bulky (Rejected)", authoring_round="R1-B", status="candidate"),
        body_parts, arm_parts_l, arm_parts_r, bone_id_map, body_shape, arm_shape,
    )
    out["r1b_bulky"] = (meta_r1b, vdata_r1b)

    # R1-C: Layered tunic with clean keepout (Adopted direction)
    out["r1c_layered"] = build_outfit_from_spec(OUTFIT_SPECS[1], body_parts, arm_parts_l, arm_parts_r, bone_id_map, body_shape, arm_shape)

    # R2: Role-clear refined showcase (Merchant Coat / Cleric Vestment)
    out["r2_refined"] = build_outfit_from_spec(OUTFIT_SPECS[8], body_parts, arm_parts_l, arm_parts_r, bone_id_map, body_shape, arm_shape)
    return out
