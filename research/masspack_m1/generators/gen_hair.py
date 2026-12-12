"""髪型24種＋A/B候補のパラメトリック量産ジェネレータ。

正式素体 `voxel_base3h_ref` の Head 領域 (x=32..63, y=30..65, z=74..111) を基準に、
以下のモジュール合成で 24 種の明確なシルエット差をコード駆動で生成する:
  1. 頭頂ベースドーム (crown_boost, part_x, face_open_z, volume_tier)
  2. 前髪モジュール (bangs_style: straight / side_sweep_L / side_sweep_R / center_part / spiky / wispy / none / slick_back / hime)
  3. サイド・もみあげモジュール (side_style: short_crop / ear_tuck / bob_in / bob_angle / bob_flip / cheek_lock / long_side / hime_cut)
  4. 後ろ髪・束ねモジュール (back_style: short_taper / crop_nape / bob_round / medium_layer / long_straight / half_up / high_pony / low_pony / side_pony / top_bun / low_bun / twin_bun / single_braid / twin_braid / crown_braid / wavy_fluff / slick_nape)
  5. 頭頂アクセント (ahoge, hair_tie)
"""
from __future__ import annotations

from typing import Any, Dict, List, Tuple

import numpy as np

from common import (
    SparsePartBuilder,
    _dilate_3d_cross,
    add_tapered_strand,
    add_tube_chain,
    build_masspack_meta,
)
from core.asset_io import PartVoxelData
from core.base_ref import SPACE_BODY_WORLD
from core.palette import MAT_ACCENT, MAT_HAIR


HAIR_SPECS: List[Dict[str, Any]] = [
    # --- SHORT (4) ---
    {
        "asset_id": "hair_001", "category": "hair", "slot": "hair",
        "display_name": "村人ナチュラルショート / Natural Villager Short", "display_name_en": "Natural Short",
        "compose_mode": "overlay", "priority": 50,
        "generator_module": "generators.gen_hair", "generator_fn": "build_hair_from_spec",
        "params": {"crown_boost": 1, "part_x": 45, "bangs_style": "side_sweep_R", "side_style": "short_crop", "back_style": "short_taper", "ahoge": False, "tie": False},
        "style_tags": ["short", "unisex", "natural", "villager", "bangs"],
        "silhouette_tags": ["compact_dome", "clean_nape"],
        "interference_tags": ["hat_friendly", "hood_friendly"],
        "compatible_with": ["all_hat", "all_hood", "all_face"],
        "incompatible_with": [],
        "recommended_jobs": ["villager", "farmer", "artisan", "traveler", "guard"],
        "authoring_round": "Final", "status": "final",
        "ab_decision": {"round1_winner": "R1-C", "adopted_reason": "2-vox毛束の段差と自然な分け目で男女問わず量産NPCの主力ショートとして機能。", "rejected_summary": "R1-Aの均一シェルはヘルメット感が強く不採用。"},
    },
    {
        "asset_id": "hair_002", "category": "hair", "slot": "hair",
        "display_name": "活発ツンツンベリーショート / Active Spiky Short", "display_name_en": "Spiky Short",
        "compose_mode": "overlay", "priority": 50,
        "generator_module": "generators.gen_hair", "generator_fn": "build_hair_from_spec",
        "params": {"crown_boost": 2, "part_x": None, "bangs_style": "spiky", "side_style": "short_crop", "back_style": "spiky_short", "ahoge": True, "tie": False},
        "style_tags": ["short", "active", "youth", "spiky", "bangs"],
        "silhouette_tags": ["spiky_crown", "dynamic_outline"],
        "interference_tags": ["hat_high_volume"],
        "compatible_with": ["hairpin", "glasses", "goggles"],
        "incompatible_with": ["acc_003", "acc_004", "headwear_cloth_cap"],
        "recommended_jobs": ["adventurer", "traveler", "villager"],
        "authoring_round": "Final", "status": "final",
        "ab_decision": {"round1_winner": "R1-C", "adopted_reason": "頭頂と襟足の2-voxスパイク束で64px遠景でも活発さが即識別可能。", "rejected_summary": "R1-Bの1-vox細トゲは64pxでノイズ化し折損見えしたため2-vox束へ太らせた。"},
    },
    {
        "asset_id": "hair_003", "category": "hair", "slot": "hair",
        "display_name": "職人刈り上げショート / Cropped Artisan Short", "display_name_en": "Cropped Short",
        "compose_mode": "overlay", "priority": 50,
        "generator_module": "generators.gen_hair", "generator_fn": "build_hair_from_spec",
        "params": {"crown_boost": 1, "part_x": 42, "bangs_style": "short_brow", "side_style": "cropped_tight", "back_style": "crop_nape", "ahoge": False, "tie": False},
        "style_tags": ["short", "artisan", "guard", "calm", "bangs"],
        "silhouette_tags": ["tight_sides", "clean_nape"],
        "interference_tags": ["hat_friendly", "hood_friendly"],
        "compatible_with": ["all_hat", "all_hood"],
        "incompatible_with": [],
        "recommended_jobs": ["artisan", "guard", "farmer", "merchant"],
        "authoring_round": "Final", "status": "final",
        "ab_decision": {"round1_winner": "R1-C", "adopted_reason": "側頭部をタイトに収め、作業帽・フード・ゴーグル全てと高親和性。", "rejected_summary": "側頭部を完全に肌露出させた案は頭部が小さく見えたため1-vox薄層を残した。"},
    },
    {
        "asset_id": "hair_004", "category": "hair", "slot": "hair",
        "display_name": "中性マッシュショート / Unisex Mash Short", "display_name_en": "Unisex Mash",
        "compose_mode": "overlay", "priority": 50,
        "generator_module": "generators.gen_hair", "generator_fn": "build_hair_from_spec",
        "params": {"crown_boost": 2, "part_x": None, "bangs_style": "heavy_straight", "side_style": "ear_cover_round", "back_style": "round_mash", "ahoge": False, "tie": False},
        "style_tags": ["short", "unisex", "soft", "youth", "bangs"],
        "silhouette_tags": ["rounded_mushroom", "soft_outline"],
        "interference_tags": ["hat_friendly", "hood_friendly"],
        "compatible_with": ["all_hat", "all_hood"],
        "incompatible_with": [],
        "recommended_jobs": ["villager", "cleric", "merchant", "traveler"],
        "authoring_round": "Final", "status": "final",
        "ab_decision": {"round1_winner": "R1-C", "adopted_reason": "丸いマッシュ輪郭で男女・若年〜中性キャラに幅広く転用可能。", "rejected_summary": "前髪をz=88まで下げた案は目を隠したためz=90止まりに調整。"},
    },
    # --- BOB (3) ---
    {
        "asset_id": "hair_005", "category": "hair", "slot": "hair",
        "display_name": "クラシックボブ / Classic Rounded Bob", "display_name_en": "Classic Bob",
        "compose_mode": "overlay", "priority": 50,
        "generator_module": "generators.gen_hair", "generator_fn": "build_hair_from_spec",
        "params": {"crown_boost": 2, "part_x": 48, "bangs_style": "straight", "side_style": "bob_in", "back_style": "bob_round", "ahoge": False, "tie": False},
        "style_tags": ["bob", "classic", "villager", "calm", "bangs"],
        "silhouette_tags": ["bell_bob", "jaw_length"],
        "interference_tags": ["hat_friendly", "hood_friendly"],
        "compatible_with": ["all_hat", "all_hood"],
        "incompatible_with": [],
        "recommended_jobs": ["villager", "merchant", "cleric", "farmer"],
        "authoring_round": "Final", "status": "final",
        "ab_decision": {"round1_winner": "R1-C", "adopted_reason": "顎ラインで内巻きに収束する王道ボブ。64pxでも丸い釣鐘シルエットが明瞭。", "rejected_summary": "外周を+3vox広げた案は頭が大きく見えすぎたため+2vox内巻きに調整。"},
    },
    {
        "asset_id": "hair_006", "category": "hair", "slot": "hair",
        "display_name": "前下がりボブ / Angled Chin Bob", "display_name_en": "Angled Bob",
        "compose_mode": "overlay", "priority": 50,
        "generator_module": "generators.gen_hair", "generator_fn": "build_hair_from_spec",
        "params": {"crown_boost": 1, "part_x": 43, "bangs_style": "side_sweep_L", "side_style": "bob_angle", "back_style": "crop_nape", "ahoge": False, "tie": False},
        "style_tags": ["bob", "smart", "adult", "unisex", "bangs"],
        "silhouette_tags": ["angled_front", "clean_nape"],
        "interference_tags": ["hat_friendly", "hood_friendly"],
        "compatible_with": ["all_hat", "all_hood"],
        "incompatible_with": [],
        "recommended_jobs": ["merchant", "cleric", "traveler", "villager"],
        "authoring_round": "Final", "status": "final",
        "ab_decision": {"round1_winner": "R1-C", "adopted_reason": "横ビューで前下がりの斜めラインが際立ち、知的・大人系NPCに好適。", "rejected_summary": "前側をz=70まで伸ばした案は襟と干渉したためz=74止めへ修正。"},
    },
    {
        "asset_id": "hair_007", "category": "hair", "slot": "hair",
        "display_name": "外ハネ活発ボブ / Flipped-Out Bob", "display_name_en": "Flipped Bob",
        "compose_mode": "overlay", "priority": 50,
        "generator_module": "generators.gen_hair", "generator_fn": "build_hair_from_spec",
        "params": {"crown_boost": 2, "part_x": 51, "bangs_style": "wispy", "side_style": "bob_flip", "back_style": "bob_flip", "ahoge": True, "tie": False},
        "style_tags": ["bob", "active", "youth", "bangs"],
        "silhouette_tags": ["flared_tips", "wide_jaw_silhouette"],
        "interference_tags": ["hat_friendly", "hood_friendly"],
        "compatible_with": ["all_hat", "all_hood"],
        "incompatible_with": [],
        "recommended_jobs": ["adventurer", "villager", "traveler", "merchant"],
        "authoring_round": "Final", "status": "final",
        "ab_decision": {"round1_winner": "R1-C", "adopted_reason": "毛先を外側2-vox跳ねさせることでクラシックボブと遠景シルエットを明確に分離。", "rejected_summary": "跳ね幅1-vox案は64pxでクラシックボブと判別不能だったため2-vox外ハネへ強化。"},
    },
    # --- MEDIUM (3) ---
    {
        "asset_id": "hair_008", "category": "hair", "slot": "hair",
        "display_name": "旅人レイヤーミディアム / Layered Traveler Medium", "display_name_en": "Layered Medium",
        "compose_mode": "overlay", "priority": 50,
        "generator_module": "generators.gen_hair", "generator_fn": "build_hair_from_spec",
        "params": {"crown_boost": 2, "part_x": 46, "bangs_style": "side_sweep_R", "side_style": "cheek_lock", "back_style": "medium_layer", "ahoge": False, "tie": False},
        "style_tags": ["medium", "unisex", "traveler", "layered", "bangs"],
        "silhouette_tags": ["layered_nape", "shoulder_clearance"],
        "interference_tags": ["hat_friendly", "hood_friendly"],
        "compatible_with": ["all_hat", "all_hood", "back_pack"],
        "incompatible_with": [],
        "recommended_jobs": ["traveler", "adventurer", "villager", "guard"],
        "authoring_round": "Final", "status": "final",
        "ab_decision": {"round1_winner": "R1-C", "adopted_reason": "襟足z>=67維持で背負い鞄と非干渉のまま旅人らしい段付きミディアムを実現。", "rejected_summary": "後ろ髪をz=63まで下げた案はback_packロールマットと干渉したためz=67に収束。"},
    },
    {
        "asset_id": "hair_009", "category": "hair", "slot": "hair",
        "display_name": "商人センターパート / Merchant Center-Part", "display_name_en": "Center-Part Medium",
        "compose_mode": "overlay", "priority": 50,
        "generator_module": "generators.gen_hair", "generator_fn": "build_hair_from_spec",
        "params": {"crown_boost": 2, "part_x": 48, "bangs_style": "center_part", "side_style": "cheek_lock", "back_style": "medium_neat", "ahoge": False, "tie": False},
        "style_tags": ["medium", "unisex", "merchant", "calm", "no_bangs"],
        "silhouette_tags": ["center_curtain", "open_forehead"],
        "interference_tags": ["hat_friendly", "hood_friendly"],
        "compatible_with": ["all_hat", "all_hood"],
        "incompatible_with": [],
        "recommended_jobs": ["merchant", "cleric", "traveler", "guard"],
        "authoring_round": "Final", "status": "final",
        "ab_decision": {"round1_winner": "R1-C", "adopted_reason": "額中央を開くカーテンバングで顔バリエーションが最も映える知的ミディアム。", "rejected_summary": "分け目幅2vox案は狭すぎて前髪ありに見えたため4vox開きへ調整。"},
    },
    {
        "asset_id": "hair_010", "category": "hair", "slot": "hair",
        "display_name": "落ち着きサイドパート / Calm Side-Part Adult", "display_name_en": "Calm Side-Part",
        "compose_mode": "overlay", "priority": 50,
        "generator_module": "generators.gen_hair", "generator_fn": "build_hair_from_spec",
        "params": {"crown_boost": 1, "part_x": 40, "bangs_style": "mature_part", "side_style": "ear_tuck", "back_style": "medium_neat", "ahoge": False, "tie": False},
        "style_tags": ["medium", "adult", "calm", "unisex", "no_bangs"],
        "silhouette_tags": ["asymmetric_part", "neat_outline"],
        "interference_tags": ["hat_friendly", "hood_friendly"],
        "compatible_with": ["all_hat", "all_hood"],
        "incompatible_with": [],
        "recommended_jobs": ["merchant", "artisan", "cleric", "guard"],
        "authoring_round": "Final", "status": "final",
        "ab_decision": {"round1_winner": "R1-C", "adopted_reason": "7:3分けの落ち着いた大人向けシルエット。顔・メガネ・帽子の全てと干渉ゼロ。", "rejected_summary": "片側を大きく垂らした案は視界を塞いだため耳掛け処理へ統一。"},
    },
    # --- LONG (3) ---
    {
        "asset_id": "hair_011", "category": "hair", "slot": "hair",
        "display_name": "ストレートロング / Straight Long Hair", "display_name_en": "Straight Long",
        "compose_mode": "overlay", "priority": 50,
        "generator_module": "generators.gen_hair", "generator_fn": "build_hair_from_spec",
        "params": {"crown_boost": 2, "part_x": 48, "bangs_style": "straight", "side_style": "long_side", "back_style": "long_straight", "ahoge": False, "tie": False},
        "style_tags": ["long", "classic", "calm", "bangs"],
        "silhouette_tags": ["long_drape", "wide_back_silhouette"],
        "interference_tags": ["back_drape_long", "hood_back_collision"],
        "compatible_with": ["hairpin", "ribbon", "circlet", "glasses"],
        "incompatible_with": ["acc_004", "acc_014", "back_pack"],
        "recommended_jobs": ["villager", "cleric", "merchant"],
        "authoring_round": "Final", "status": "final",
        "ab_decision": {"round1_winner": "R1-C", "adopted_reason": "背中z=56まで落ちる王道ストレートロング。背負い荷物との干渉を明示非互換化して破綻ゼロ。", "rejected_summary": "z=44まで伸ばした案は腰回転時に背中と大きく乖離したためz=56のHead追従安全域に設定。"},
    },
    {
        "asset_id": "hair_012", "category": "hair", "slot": "hair",
        "display_name": "ハーフアップロング / Half-Up Long Hair", "display_name_en": "Half-Up Long",
        "compose_mode": "overlay", "priority": 50,
        "generator_module": "generators.gen_hair", "generator_fn": "build_hair_from_spec",
        "params": {"crown_boost": 2, "part_x": 47, "bangs_style": "wispy", "side_style": "cheek_lock", "back_style": "half_up", "ahoge": False, "tie": True},
        "style_tags": ["long", "refined", "tied", "bangs"],
        "silhouette_tags": ["half_tie_accent", "long_drape"],
        "interference_tags": ["back_drape_long", "hood_back_collision"],
        "compatible_with": ["hairpin", "ribbon", "circlet", "glasses"],
        "incompatible_with": ["acc_004", "acc_014", "back_pack"],
        "recommended_jobs": ["cleric", "merchant", "adventurer", "villager"],
        "authoring_round": "Final", "status": "final",
        "ab_decision": {"round1_winner": "R1-C", "adopted_reason": "後頭部のアクセント結び目＋下ろしロングの2段構造で背面ビューの情報量を向上。", "rejected_summary": "結び目無しの案はストレートロングと背面差が小さかったためAccent留め具を追加。"},
    },
    {
        "asset_id": "hair_013", "category": "hair", "slot": "hair",
        "display_name": "おっとり姫カットロング / Gentle Hime-Cut Long", "display_name_en": "Hime-Cut Long",
        "compose_mode": "overlay", "priority": 50,
        "generator_module": "generators.gen_hair", "generator_fn": "build_hair_from_spec",
        "params": {"crown_boost": 2, "part_x": None, "bangs_style": "heavy_straight", "side_style": "hime_cut", "back_style": "long_straight", "ahoge": False, "tie": False},
        "style_tags": ["long", "gentle", "noble", "bangs"],
        "silhouette_tags": ["stepped_side_locks", "long_drape"],
        "interference_tags": ["back_drape_long", "hood_back_collision"],
        "compatible_with": ["hairpin", "ribbon", "circlet"],
        "incompatible_with": ["acc_004", "acc_014", "back_pack"],
        "recommended_jobs": ["cleric", "merchant", "villager"],
        "authoring_round": "Final", "status": "final",
        "ab_decision": {"round1_winner": "R1-C", "adopted_reason": "頬横の水平切り揃え毛束で正面64pxからでもストレートロングと即区別可能。", "rejected_summary": "頬毛束幅2vox案は細すぎたため3vox幅の明瞭な段差に調整。"},
    },
    # --- PONYTAIL (3) ---
    {
        "asset_id": "hair_014", "category": "hair", "slot": "hair",
        "display_name": "ハイポニーテール / High Ponytail", "display_name_en": "High Ponytail",
        "compose_mode": "overlay", "priority": 50,
        "generator_module": "generators.gen_hair", "generator_fn": "build_hair_from_spec",
        "params": {"crown_boost": 1, "part_x": None, "bangs_style": "side_sweep_R", "side_style": "ear_tuck", "back_style": "high_pony", "ahoge": False, "tie": True},
        "style_tags": ["ponytail", "active", "adventurer", "tied", "bangs"],
        "silhouette_tags": ["high_tail_arc", "strong_side_silhouette"],
        "interference_tags": ["hat_high_volume", "hood_back_collision"],
        "compatible_with": ["hairpin", "ribbon", "glasses", "back_pack"],
        "incompatible_with": ["acc_003", "acc_004", "acc_008", "headwear_cloth_cap"],
        "recommended_jobs": ["adventurer", "guard", "traveler", "villager"],
        "authoring_round": "Final", "status": "final",
        "ab_decision": {"round1_winner": "R1-C", "adopted_reason": "Ponytailソケット付近から跳ねる大きな孤シルエットで64pxクォータービュー視認性抜群。", "rejected_summary": "帽子の干渉を無視した低配置案はローポニーと被ったため高配置＋帽子非互換を採用。"},
    },
    {
        "asset_id": "hair_015", "category": "hair", "slot": "hair",
        "display_name": "ローポニーテール / Low Ponytail", "display_name_en": "Low Ponytail",
        "compose_mode": "overlay", "priority": 50,
        "generator_module": "generators.gen_hair", "generator_fn": "build_hair_from_spec",
        "params": {"crown_boost": 1, "part_x": 45, "bangs_style": "side_sweep_L", "side_style": "ear_tuck", "back_style": "low_pony", "ahoge": False, "tie": True},
        "style_tags": ["ponytail", "unisex", "calm", "artisan", "tied", "bangs"],
        "silhouette_tags": ["low_tail", "hat_compatible_crown"],
        "interference_tags": ["hat_friendly", "hood_back_collision"],
        "compatible_with": ["acc_003", "headwear_cloth_cap", "back_pack", "glasses"],
        "incompatible_with": ["acc_004"],
        "recommended_jobs": ["artisan", "traveler", "merchant", "guard", "farmer"],
        "authoring_round": "Final", "status": "final",
        "ab_decision": {"round1_winner": "R1-C", "adopted_reason": "頭頂を抑えつつ襟足結びを実現し、男女兼用の職人・旅人・衛兵で帽子とも両立。", "rejected_summary": "尾を長くしすぎた案は背負い鞄と干渉したためz>=67の短め尾に収束。"},
    },
    {
        "asset_id": "hair_016", "category": "hair", "slot": "hair",
        "display_name": "サイドポニーテール / Side Ponytail", "display_name_en": "Side Ponytail",
        "compose_mode": "overlay", "priority": 50,
        "generator_module": "generators.gen_hair", "generator_fn": "build_hair_from_spec",
        "params": {"crown_boost": 1, "part_x": 51, "bangs_style": "wispy", "side_style": "cheek_lock", "back_style": "side_pony", "ahoge": False, "tie": True},
        "style_tags": ["ponytail", "active", "asymmetric", "youth", "tied", "bangs"],
        "silhouette_tags": ["asymmetric_tail", "front_visible_tail"],
        "interference_tags": ["hood_back_collision"],
        "compatible_with": ["hairpin", "ribbon", "glasses", "back_pack"],
        "incompatible_with": ["acc_004"],
        "recommended_jobs": ["villager", "adventurer", "merchant", "traveler"],
        "authoring_round": "Final", "status": "final",
        "ab_decision": {"round1_winner": "R1-C", "adopted_reason": "正面からも片側シルエットが飛び出して見えるため、群衆内で強い個性差を生む。", "rejected_summary": "左右両方に出した案はツインテールと重複したため片側非対称に確定。"},
    },
    # --- BUN / ODANGO (3) ---
    {
        "asset_id": "hair_017", "category": "hair", "slot": "hair",
        "display_name": "トップお団子 / Top High Bun", "display_name_en": "Top Bun",
        "compose_mode": "overlay", "priority": 50,
        "generator_module": "generators.gen_hair", "generator_fn": "build_hair_from_spec",
        "params": {"crown_boost": 1, "part_x": None, "bangs_style": "straight", "side_style": "ear_tuck", "back_style": "top_bun", "ahoge": False, "tie": True},
        "style_tags": ["bun", "active", "artisan", "tied", "bangs"],
        "silhouette_tags": ["tall_crown_bun", "distinct_64px"],
        "interference_tags": ["hat_high_volume", "hood_back_collision"],
        "compatible_with": ["hairpin", "glasses", "back_pack"],
        "incompatible_with": ["acc_003", "acc_004", "acc_008", "headwear_cloth_cap"],
        "recommended_jobs": ["villager", "artisan", "farmer", "adventurer"],
        "authoring_round": "Final", "status": "final",
        "ab_decision": {"round1_winner": "R1-C", "adopted_reason": "頭頂の丸いお団子が全角度・64pxで即識別でき、作業系・住民系のシルエット幅を大きく広げる。", "rejected_summary": "半径3voxの小さい団子案は遠景で潰れたため半径4.2vox＋アクセント帯に調整。"},
    },
    {
        "asset_id": "hair_018", "category": "hair", "slot": "hair",
        "display_name": "落ち着いたローシニヨン / Low Chignon Bun", "display_name_en": "Low Chignon",
        "compose_mode": "overlay", "priority": 50,
        "generator_module": "generators.gen_hair", "generator_fn": "build_hair_from_spec",
        "params": {"crown_boost": 1, "part_x": 48, "bangs_style": "center_part", "side_style": "ear_tuck", "back_style": "low_bun", "ahoge": False, "tie": True},
        "style_tags": ["bun", "calm", "adult", "cleric", "tied", "no_bangs"],
        "silhouette_tags": ["low_back_bun", "refined_outline"],
        "interference_tags": ["hat_friendly", "hood_back_collision"],
        "compatible_with": ["acc_003", "hairpin", "glasses", "back_pack"],
        "incompatible_with": ["acc_004"],
        "recommended_jobs": ["cleric", "merchant", "villager", "farmer"],
        "authoring_round": "Final", "status": "final",
        "ab_decision": {"round1_winner": "R1-C", "adopted_reason": "後頭部下部の落ち着いたシニヨンで大人・僧職・宿屋女将系NPCに自然適合。", "rejected_summary": "頭頂ドームを高くした案は帽子と干渉したため低ドーム＋帽子互換を維持。"},
    },
    {
        "asset_id": "hair_019", "category": "hair", "slot": "hair",
        "display_name": "ツインお団子 / Twin Side Buns", "display_name_en": "Twin Buns",
        "compose_mode": "overlay", "priority": 50,
        "generator_module": "generators.gen_hair", "generator_fn": "build_hair_from_spec",
        "params": {"crown_boost": 1, "part_x": 48, "bangs_style": "wispy", "side_style": "cheek_lock", "back_style": "twin_bun", "ahoge": False, "tie": True},
        "style_tags": ["bun", "youth", "active", "tied", "bangs"],
        "silhouette_tags": ["twin_top_ears", "strong_front_silhouette"],
        "interference_tags": ["hat_high_volume", "hood_back_collision"],
        "compatible_with": ["glasses", "back_pack"],
        "incompatible_with": ["acc_003", "acc_004", "acc_008", "headwear_cloth_cap"],
        "recommended_jobs": ["villager", "merchant", "adventurer"],
        "authoring_round": "Final", "status": "final",
        "ab_decision": {"round1_winner": "R1-C", "adopted_reason": "左右対称のツイン団子が正面64pxでも抜群のシルエット差別化を発揮。", "rejected_summary": "団子を真横に付けた案は耳と紛らわしかったため斜め上(z=107)配置に改善。"},
    },
    # --- BRAID / MITSUAMI (3) ---
    {
        "asset_id": "hair_020", "category": "hair", "slot": "hair",
        "display_name": "後ろ一本三つ編み / Single Back Braid", "display_name_en": "Single Braid",
        "compose_mode": "overlay", "priority": 50,
        "generator_module": "generators.gen_hair", "generator_fn": "build_hair_from_spec",
        "params": {"crown_boost": 1, "part_x": 48, "bangs_style": "side_sweep_R", "side_style": "ear_tuck", "back_style": "single_braid", "ahoge": False, "tie": True},
        "style_tags": ["braid", "unisex", "traveler", "calm", "tied", "bangs"],
        "silhouette_tags": ["segmented_braid", "hat_compatible_crown"],
        "interference_tags": ["hat_friendly", "hood_back_collision"],
        "compatible_with": ["acc_003", "hairpin", "glasses"],
        "incompatible_with": ["acc_004", "back_pack", "acc_014"],
        "recommended_jobs": ["villager", "farmer", "cleric", "traveler"],
        "authoring_round": "Final", "status": "final",
        "ab_decision": {"round1_winner": "R1-C", "adopted_reason": "交互くびれの節構造で三つ編みらしさをボクセルでも表現。帽子互換あり。", "rejected_summary": "直線棒状にした案はポニーテールと区別がつかなかったため節バイアス差を追加。"},
    },
    {
        "asset_id": "hair_021", "category": "hair", "slot": "hair",
        "display_name": "お下げツイン三つ編み / Twin Braids", "display_name_en": "Twin Braids",
        "compose_mode": "overlay", "priority": 50,
        "generator_module": "generators.gen_hair", "generator_fn": "build_hair_from_spec",
        "params": {"crown_boost": 1, "part_x": 48, "bangs_style": "straight", "side_style": "ear_tuck", "back_style": "twin_braid", "ahoge": False, "tie": True},
        "style_tags": ["braid", "villager", "farmer", "youth", "tied", "bangs"],
        "silhouette_tags": ["twin_side_braids", "front_visible_braids"],
        "interference_tags": ["hat_friendly", "hood_back_collision"],
        "compatible_with": ["acc_003", "headwear_cloth_cap", "glasses", "back_pack"],
        "incompatible_with": ["acc_004"],
        "recommended_jobs": ["villager", "farmer", "cleric", "traveler"],
        "authoring_round": "Final", "status": "final",
        "ab_decision": {"round1_winner": "R1-C", "adopted_reason": "両肩手前に垂れるツイン三つ編み＋Accent結び目で農民・村娘に高い汎用性。麦わら帽と好相性。", "rejected_summary": "真後ろに垂らした案は正面から見えなかったため耳後ろ〜側面前寄りへ移動。"},
    },
    {
        "asset_id": "hair_022", "category": "hair", "slot": "hair",
        "display_name": "クラウン編み込み / Crown Braid Updo", "display_name_en": "Crown Braid",
        "compose_mode": "overlay", "priority": 50,
        "generator_module": "generators.gen_hair", "generator_fn": "build_hair_from_spec",
        "params": {"crown_boost": 1, "part_x": 48, "bangs_style": "center_part", "side_style": "ear_tuck", "back_style": "crown_braid", "ahoge": False, "tie": False},
        "style_tags": ["braid", "noble", "cleric", "calm", "no_bangs"],
        "silhouette_tags": ["halo_braid_ring", "clean_nape"],
        "interference_tags": ["hat_high_volume"],
        "compatible_with": ["glasses", "earrings", "back_pack"],
        "incompatible_with": ["acc_003", "acc_004", "headwear_cloth_cap"],
        "recommended_jobs": ["cleric", "merchant", "villager"],
        "authoring_round": "Final", "status": "final",
        "ab_decision": {"round1_winner": "R1-C", "adopted_reason": "頭周りを一周する編み込み輪郭で上位村人・僧職・商人の気品を演出。", "rejected_summary": "平らな帯にした案はヘアバンドに見えたため明暗交互の編み込み節で表現。"},
    },
    # --- WAVE & NO-BANGS MATURE (2) ---
    {
        "asset_id": "hair_023", "category": "hair", "slot": "hair",
        "display_name": "ふわふわウェーブショート / Fluffy Wavy Short", "display_name_en": "Wavy Short",
        "compose_mode": "overlay", "priority": 50,
        "generator_module": "generators.gen_hair", "generator_fn": "build_hair_from_spec",
        "params": {"crown_boost": 2, "part_x": None, "bangs_style": "wavy_fluff", "side_style": "wavy_puff", "back_style": "wavy_fluff", "ahoge": False, "tie": False},
        "style_tags": ["wave", "unisex", "soft", "fluffy", "bangs"],
        "silhouette_tags": ["cloud_wave_outline", "high_volume"],
        "interference_tags": ["hat_high_volume", "hood_back_collision"],
        "compatible_with": ["glasses", "earrings", "back_pack"],
        "incompatible_with": ["acc_003", "acc_004", "acc_008", "headwear_cloth_cap"],
        "recommended_jobs": ["villager", "farmer", "traveler", "artisan"],
        "authoring_round": "Final", "status": "final",
        "ab_decision": {"round1_winner": "R1-C", "adopted_reason": "楕円クラスターによる柔らかい波状輪郭で直毛系ショートと64pxでも明確に差別化。", "rejected_summary": "ランダム1-vox凹凸案はノイズ感が強かったため半径3.2〜4.0の丸いウェーブ塊で構成。"},
    },
    {
        "asset_id": "hair_024", "category": "hair", "slot": "hair",
        "display_name": "オールバック壮年 / Slicked-Back Mature", "display_name_en": "Slicked-Back",
        "compose_mode": "overlay", "priority": 50,
        "generator_module": "generators.gen_hair", "generator_fn": "build_hair_from_spec",
        "params": {"crown_boost": 1, "part_x": None, "bangs_style": "slick_back", "side_style": "cropped_tight", "back_style": "slick_nape", "ahoge": False, "tie": False},
        "style_tags": ["short", "no_bangs", "adult", "mature", "calm"],
        "silhouette_tags": ["open_forehead", "swept_crown"],
        "interference_tags": ["hat_friendly", "hood_friendly"],
        "compatible_with": ["all_hat", "all_hood", "glasses"],
        "incompatible_with": [],
        "recommended_jobs": ["guard", "merchant", "artisan", "cleric"],
        "authoring_round": "Final", "status": "final",
        "ab_decision": {"round1_winner": "R1-C", "adopted_reason": "前髪なし＋後方への流れ筋で衛兵隊長・熟練商人・壮年NPCの年齢層を明確化。", "rejected_summary": "額の生え際を直線にした案は不自然だったため中央を軽く後ろへ上げる自然な生え際に調整。"},
    },
]


def _sculpt_crown_dome(
    b: SparsePartBuilder,
    head_occ: np.ndarray,
    body_shape: Tuple[int, int, int],
    crown_boost: int,
    part_x: int | None,
    face_open_z: int = 94,
) -> None:
    gx, gy, gz = np.indices(body_shape)
    dil2 = _dilate_3d_cross(head_occ, radius=2)
    shell = dil2 & ~head_occ
    face_open = (gy <= 36) & (gz < face_open_z)
    chin_open = (gz < 80) & (gy < 54)
    hair_cap = shell & ~face_open & ~chin_open & (gz >= 78)
    b.set_mask(SPACE_BODY_WORLD, hair_cap, "Head", MAT_HAIR, bias=0.02)

    if crown_boost >= 2:
        b.set_ellipsoid(SPACE_BODY_WORLD, 47.5, 48.5, 108.5, 15.5, 16.5, 5.2, "Head", MAT_HAIR, bias=0.10)
        b.set_ellipsoid(SPACE_BODY_WORLD, 47.5, 48.5, 110.5, 11.5, 12.5, 3.2, "Head", MAT_HAIR, bias=0.16)
    elif crown_boost == 1:
        b.set_ellipsoid(SPACE_BODY_WORLD, 47.5, 48.5, 108.0, 15.0, 16.0, 4.0, "Head", MAT_HAIR, bias=0.08)

    if part_x is not None:
        b.adjust_bias_box(SPACE_BODY_WORLD, part_x, 32, 106, part_x + 1, 58, 114, -0.24)
        b.adjust_bias_box(SPACE_BODY_WORLD, part_x - 1, 34, 108, part_x + 2, 56, 114, -0.10)


def _sculpt_bangs(b: SparsePartBuilder, style: str) -> None:
    if style == "side_sweep_R":
        for x0, x1, zb, bias in ((34, 38, 90, 0.04), (38, 42, 91, 0.08), (42, 47, 92, 0.12), (47, 52, 93, 0.08), (52, 57, 92, 0.06), (57, 62, 90, 0.04)):
            add_tapered_strand(b, x0, x1, 27, 32, zb, 101, "Head", MAT_HAIR, bias=bias)
    elif style == "side_sweep_L":
        for x0, x1, zb, bias in ((34, 39, 90, 0.04), (39, 44, 92, 0.06), (44, 49, 93, 0.08), (49, 54, 92, 0.12), (54, 58, 91, 0.08), (58, 62, 90, 0.04)):
            add_tapered_strand(b, x0, x1, 27, 32, zb, 101, "Head", MAT_HAIR, bias=bias)
    elif style == "spiky":
        for x0, x1, zb, zt, bias in ((34, 38, 91, 102, 0.06), (39, 43, 89, 103, 0.14), (44, 48, 92, 104, 0.16), (48, 52, 90, 103, 0.12), (53, 57, 89, 103, 0.14), (58, 62, 91, 102, 0.06)):
            add_tapered_strand(b, x0, x1, 26, 32, zb, zt, "Head", MAT_HAIR, bias=bias)
    elif style == "short_brow":
        for x0, x1, zb in ((35, 40, 94), (40, 46, 95), (46, 52, 95), (52, 56, 95), (56, 61, 94)):
            add_tapered_strand(b, x0, x1, 28, 32, zb, 102, "Head", MAT_HAIR, bias=0.06)
    elif style == "straight":
        for x0, x1, zb, bias in ((35, 39, 91, 0.04), (39, 44, 92, 0.08), (44, 48, 92, 0.10), (48, 52, 92, 0.10), (52, 57, 92, 0.08), (57, 61, 91, 0.04)):
            add_tapered_strand(b, x0, x1, 27, 32, zb, 101, "Head", MAT_HAIR, bias=bias, taper_bottom=False)
    elif style == "heavy_straight":
        b.set_box(SPACE_BODY_WORLD, 35, 27, 91, 61, 32, 102, "Head", MAT_HAIR, bias=0.08)
        for sx in (41, 47, 53):
            b.adjust_bias_box(SPACE_BODY_WORLD, sx, 27, 91, sx + 1, 30, 98, -0.16)
    elif style == "wispy":
        for x0, x1, zb, bias in ((35, 39, 90, 0.06), (40, 44, 92, 0.10), (46, 50, 91, 0.12), (52, 56, 92, 0.10), (57, 61, 90, 0.06)):
            add_tapered_strand(b, x0, x1, 27, 32, zb, 101, "Head", MAT_HAIR, bias=bias)
    elif style == "center_part":
        # Open forehead x=46..50
        for x0, x1, zb, bias in ((33, 38, 88, 0.06), (38, 43, 91, 0.10), (43, 46, 95, 0.12), (50, 53, 95, 0.12), (53, 58, 91, 0.10), (58, 63, 88, 0.06)):
            add_tapered_strand(b, x0, x1, 27, 33, zb, 102, "Head", MAT_HAIR, bias=bias)
    elif style == "mature_part":
        for x0, x1, zb, bias in ((34, 39, 92, 0.06), (39, 43, 96, 0.10), (44, 50, 95, 0.12), (50, 56, 93, 0.10), (56, 62, 91, 0.06)):
            add_tapered_strand(b, x0, x1, 28, 32, zb, 102, "Head", MAT_HAIR, bias=bias)
    elif style == "wavy_fluff":
        for cx, cz, rx in ((37.0, 95.5, 3.6), (43.0, 96.5, 3.8), (49.5, 96.5, 3.8), (55.5, 95.5, 3.8), (60.0, 94.5, 3.2)):
            b.set_ellipsoid(SPACE_BODY_WORLD, cx, 29.5, cz, rx, 3.2, 4.0, "Head", MAT_HAIR, bias=0.10)
    elif style == "slick_back":
        b.set_box(SPACE_BODY_WORLD, 35, 29, 97, 61, 34, 105, "Head", MAT_HAIR, bias=0.10)
        b.set_ellipsoid(SPACE_BODY_WORLD, 47.5, 34.0, 104.5, 13.5, 5.5, 4.5, "Head", MAT_HAIR, bias=0.14)
        for sx in (40, 44, 48, 52, 56):
            b.adjust_bias_box(SPACE_BODY_WORLD, sx, 30, 98, sx + 1, 60, 113, -0.14)


def _sculpt_sides(b: SparsePartBuilder, style: str) -> None:
    if style == "short_crop":
        for x0, x1 in ((30, 33), (63, 66)):
            add_tapered_strand(b, x0, x1, 35, 42, 82, 96, "Head", MAT_HAIR, bias=0.04)
    elif style == "cropped_tight":
        for x0, x1 in ((31, 33), (63, 65)):
            b.set_box(SPACE_BODY_WORLD, x0, 37, 86, x1, 44, 96, "Head", MAT_HAIR, bias=0.02)
    elif style == "ear_tuck":
        for x0, x1 in ((30, 33), (63, 66)):
            add_tapered_strand(b, x0, x1, 37, 46, 84, 97, "Head", MAT_HAIR, bias=0.04)
    elif style == "ear_cover_round":
        for cx in (32.0, 63.0):
            b.set_ellipsoid(SPACE_BODY_WORLD, cx, 46.0, 91.0, 3.4, 11.5, 9.0, "Head", MAT_HAIR, bias=0.06)
    elif style == "bob_in":
        for x0, x1 in ((29, 34), (62, 67)):
            b.set_box(SPACE_BODY_WORLD, x0, 34, 77, x1, 56, 98, "Head", MAT_HAIR, bias=0.06)
        # Inward curve at chin
        for x0, x1 in ((31, 35), (61, 65)):
            b.set_box(SPACE_BODY_WORLD, x0, 35, 74, x1, 54, 78, "Head", MAT_HAIR, bias=-0.02)
    elif style == "bob_angle":
        for x0, x1 in ((29, 34), (62, 67)):
            b.set_box(SPACE_BODY_WORLD, x0, 33, 75, x1, 44, 98, "Head", MAT_HAIR, bias=0.08)
            b.set_box(SPACE_BODY_WORLD, x0, 44, 79, x1, 54, 98, "Head", MAT_HAIR, bias=0.04)
            b.set_box(SPACE_BODY_WORLD, x0, 54, 83, x1, 62, 98, "Head", MAT_HAIR, bias=0.02)
    elif style == "bob_flip":
        for x0, x1 in ((29, 34), (62, 67)):
            b.set_box(SPACE_BODY_WORLD, x0, 35, 78, x1, 56, 98, "Head", MAT_HAIR, bias=0.06)
        # Outward 2-vox flip at tips (z=74..79)
        b.set_box(SPACE_BODY_WORLD, 26, 36, 75, 32, 54, 79, "Head", MAT_HAIR, bias=0.14)
        b.set_box(SPACE_BODY_WORLD, 64, 36, 75, 70, 54, 79, "Head", MAT_HAIR, bias=0.14)
    elif style == "cheek_lock":
        for x0, x1 in ((29, 33), (63, 67)):
            add_tapered_strand(b, x0, x1, 33, 41, 74, 98, "Head", MAT_HAIR, bias=0.08)
            add_tapered_strand(b, x0, x1, 41, 50, 77, 98, "Head", MAT_HAIR, bias=0.04)
    elif style == "long_side":
        for x0, x1 in ((29, 34), (62, 67)):
            add_tapered_strand(b, x0, x1, 35, 45, 68, 98, "Head", MAT_HAIR, bias=0.06)
    elif style == "hime_cut":
        # Distinct blunt horizontal step at z=76 on front cheek locks
        for x0, x1 in ((29, 34), (62, 67)):
            b.set_box(SPACE_BODY_WORLD, x0, 31, 76, x1, 39, 98, "Head", MAT_HAIR, bias=0.10)
            b.set_box(SPACE_BODY_WORLD, x0, 39, 68, x1, 52, 98, "Head", MAT_HAIR, bias=0.04)
    elif style == "wavy_puff":
        for cx in (30.5, 64.5):
            for cy, cz in ((40.0, 92.0), (48.0, 89.0), (56.0, 91.0)):
                b.set_ellipsoid(SPACE_BODY_WORLD, cx, cy, cz, 3.6, 4.2, 4.4, "Head", MAT_HAIR, bias=0.08)


def _sculpt_back(b: SparsePartBuilder, style: str, tie: bool) -> None:
    if style == "short_taper":
        for x0, x1, zb in ((34, 40, 75), (40, 48, 74), (48, 56, 74), (56, 62, 75)):
            add_tapered_strand(b, x0, x1, 63, 68, zb, 94, "Head", MAT_HAIR, bias=0.02)
    elif style == "spiky_short":
        for x0, x1, zb in ((33, 39, 75), (39, 46, 73), (46, 53, 73), (53, 62, 75)):
            add_tapered_strand(b, x0, x1, 64, 69, zb, 96, "Head", MAT_HAIR, bias=0.08)
        # Crown spikes (2-vox thick)
        for cx, cy, cz in ((42, 46, 111), (48, 49, 112), (54, 47, 111), (47, 57, 109), (38, 52, 108), (57, 52, 108)):
            b.set_box(SPACE_BODY_WORLD, cx - 1, cy - 1, cz - 2, cx + 2, cy + 2, cz + 2, "Head", MAT_HAIR, bias=0.16)
    elif style == "crop_nape":
        b.set_box(SPACE_BODY_WORLD, 35, 63, 79, 61, 67, 96, "Head", MAT_HAIR, bias=0.00)
    elif style == "round_mash":
        b.set_ellipsoid(SPACE_BODY_WORLD, 47.5, 58.0, 91.0, 16.5, 10.5, 13.0, "Head", MAT_HAIR, bias=0.04)
    elif style == "bob_round":
        b.set_box(SPACE_BODY_WORLD, 31, 56, 76, 65, 68, 96, "Head", MAT_HAIR, bias=0.04)
        b.set_box(SPACE_BODY_WORLD, 33, 56, 74, 63, 66, 77, "Head", MAT_HAIR, bias=-0.04)
    elif style == "bob_flip":
        b.set_box(SPACE_BODY_WORLD, 31, 56, 78, 65, 68, 96, "Head", MAT_HAIR, bias=0.04)
        b.set_box(SPACE_BODY_WORLD, 32, 64, 75, 64, 71, 79, "Head", MAT_HAIR, bias=0.12)
    elif style == "medium_layer":
        for x0, x1, zb, bias in ((32, 38, 70, 0.04), (38, 45, 68, 0.08), (45, 51, 67, 0.10), (51, 58, 68, 0.08), (58, 64, 70, 0.04)):
            add_tapered_strand(b, x0, x1, 62, 69, zb, 95, "Head", MAT_HAIR, bias=bias)
    elif style == "medium_neat":
        for x0, x1, zb in ((33, 40, 72), (40, 48, 70), (48, 56, 70), (56, 63, 72)):
            add_tapered_strand(b, x0, x1, 63, 68, zb, 95, "Head", MAT_HAIR, bias=0.04)
    elif style == "long_straight":
        # Safe head-tracked drape z=56..96 behind Spine (y=60..69)
        for x0, x1, zb, bias in ((32, 38, 60, 0.04), (38, 44, 57, 0.08), (44, 52, 56, 0.10), (52, 58, 57, 0.08), (58, 64, 60, 0.04)):
            add_tapered_strand(b, x0, x1, 61, 69, zb, 96, "Head", MAT_HAIR, bias=bias)
    elif style == "half_up":
        for x0, x1, zb, bias in ((32, 38, 61, 0.04), (38, 44, 58, 0.08), (44, 52, 57, 0.10), (52, 58, 58, 0.08), (58, 64, 61, 0.04)):
            add_tapered_strand(b, x0, x1, 61, 69, zb, 96, "Head", MAT_HAIR, bias=bias)
        # Half-up top knot + accent ribbon bar at y=67..72, z=91..96
        b.set_ellipsoid(SPACE_BODY_WORLD, 47.5, 68.5, 93.0, 5.2, 3.2, 3.8, "Head", MAT_HAIR, bias=0.12)
        if tie:
            b.set_box(SPACE_BODY_WORLD, 43, 69, 92, 53, 72, 95, "Head", MAT_ACCENT, bias=0.18)
    elif style == "high_pony":
        b.set_box(SPACE_BODY_WORLD, 35, 63, 78, 61, 67, 96, "Head", MAT_HAIR, bias=0.02)
        # High ponytail arching up & back from Ponytail socket (48, 66, 98)
        if tie:
            b.set_ellipsoid(SPACE_BODY_WORLD, 47.5, 68.0, 99.0, 3.6, 2.8, 3.2, "Head", MAT_ACCENT, bias=0.20)
        add_tube_chain(
            b,
            [(47.5, 69.0, 100.0, 3.6), (47.5, 74.0, 102.0, 4.4), (47.5, 78.0, 95.0, 4.6), (47.5, 79.0, 84.0, 4.0), (47.5, 78.0, 74.0, 2.8)],
            "Head", MAT_HAIR, bias=0.10,
        )
    elif style == "low_pony":
        b.set_box(SPACE_BODY_WORLD, 35, 63, 77, 61, 67, 96, "Head", MAT_HAIR, bias=0.02)
        if tie:
            b.set_ellipsoid(SPACE_BODY_WORLD, 47.5, 68.0, 81.0, 3.2, 2.6, 2.6, "Head", MAT_ACCENT, bias=0.20)
        add_tube_chain(
            b,
            [(47.5, 69.0, 80.0, 3.4), (47.5, 72.5, 75.0, 4.0), (47.5, 73.0, 69.0, 3.0)],
            "Head", MAT_HAIR, bias=0.08,
        )
    elif style == "side_pony":
        b.set_box(SPACE_BODY_WORLD, 35, 63, 78, 61, 67, 96, "Head", MAT_HAIR, bias=0.02)
        if tie:
            b.set_ellipsoid(SPACE_BODY_WORLD, 63.5, 58.0, 93.0, 3.0, 3.0, 3.0, "Head", MAT_ACCENT, bias=0.20)
        add_tube_chain(
            b,
            [(64.5, 58.0, 93.0, 3.4), (69.0, 57.0, 88.0, 4.2), (71.0, 56.0, 79.0, 3.8), (70.5, 55.0, 70.0, 2.6)],
            "Head", MAT_HAIR, bias=0.10,
        )
    elif style == "top_bun":
        b.set_box(SPACE_BODY_WORLD, 35, 63, 79, 61, 67, 96, "Head", MAT_HAIR, bias=0.02)
        if tie:
            b.set_ellipsoid(SPACE_BODY_WORLD, 47.5, 51.0, 110.0, 5.4, 5.4, 1.8, "Head", MAT_ACCENT, bias=0.20)
        b.set_ellipsoid(SPACE_BODY_WORLD, 47.5, 51.0, 112.0, 5.8, 5.8, 4.2, "Head", MAT_HAIR, bias=0.14)
    elif style == "low_bun":
        b.set_box(SPACE_BODY_WORLD, 35, 63, 78, 61, 67, 96, "Head", MAT_HAIR, bias=0.02)
        if tie:
            b.set_ellipsoid(SPACE_BODY_WORLD, 47.5, 67.5, 83.0, 4.6, 2.2, 4.6, "Head", MAT_ACCENT, bias=0.18)
        b.set_ellipsoid(SPACE_BODY_WORLD, 47.5, 70.5, 83.0, 5.6, 4.6, 5.2, "Head", MAT_HAIR, bias=0.10)
    elif style == "twin_bun":
        b.set_box(SPACE_BODY_WORLD, 35, 63, 79, 61, 67, 96, "Head", MAT_HAIR, bias=0.02)
        for cx in (32.0, 63.0):
            if tie:
                b.set_ellipsoid(SPACE_BODY_WORLD, cx, 50.0, 105.0, 4.4, 4.4, 2.0, "Head", MAT_ACCENT, bias=0.20)
            b.set_ellipsoid(SPACE_BODY_WORLD, cx + (-2.5 if cx < 48 else 2.5), 50.0, 107.5, 4.8, 4.8, 4.6, "Head", MAT_HAIR, bias=0.14)
    elif style == "single_braid":
        b.set_box(SPACE_BODY_WORLD, 35, 63, 78, 61, 67, 96, "Head", MAT_HAIR, bias=0.02)
        # Segmented braid beads down center back
        for i, z in enumerate((84, 80, 76, 72, 68, 64, 60)):
            r = 3.4 - i * 0.18
            b.set_ellipsoid(SPACE_BODY_WORLD, 47.5 + (0.6 if i % 2 == 0 else -0.6), 68.5 + i * 0.2, float(z), r, 2.8, 2.6, "Head", MAT_HAIR, bias=0.12 if i % 2 == 0 else -0.06)
        if tie:
            b.set_ellipsoid(SPACE_BODY_WORLD, 47.5, 70.0, 59.0, 2.6, 2.4, 2.0, "Head", MAT_ACCENT, bias=0.20)
    elif style == "twin_braid":
        b.set_box(SPACE_BODY_WORLD, 35, 63, 78, 61, 67, 96, "Head", MAT_HAIR, bias=0.02)
        for side_x in (31.5, 63.5):
            for i, z in enumerate((84, 80, 76, 72, 68)):
                r = 2.9 - i * 0.14
                b.set_ellipsoid(SPACE_BODY_WORLD, side_x, 48.0 - i * 1.4, float(z), r, 2.6, 2.4, "Head", MAT_HAIR, bias=0.12 if i % 2 == 0 else -0.06)
            if tie:
                b.set_ellipsoid(SPACE_BODY_WORLD, side_x, 42.0, 67.0, 2.4, 2.4, 1.8, "Head", MAT_ACCENT, bias=0.20)
    elif style == "crown_braid":
        b.set_box(SPACE_BODY_WORLD, 35, 63, 79, 61, 67, 96, "Head", MAT_HAIR, bias=0.02)
        # Halo braid ring around upper crown (z=103..107)
        for ang_deg in range(0, 360, 20):
            rad = np.deg2rad(ang_deg)
            cx = 47.5 + 15.5 * np.cos(rad)
            cy = 48.0 + 16.5 * np.sin(rad)
            b.set_ellipsoid(SPACE_BODY_WORLD, cx, cy, 105.0, 2.8, 2.8, 2.6, "Head", MAT_HAIR, bias=0.14 if (ang_deg // 20) % 2 == 0 else -0.06)
    elif style == "wavy_fluff":
        for cx in (36.0, 43.0, 51.0, 58.0):
            for cz in (82.0, 90.0, 98.0, 106.0):
                b.set_ellipsoid(SPACE_BODY_WORLD, cx, 64.5, cz, 4.2, 4.2, 4.2, "Head", MAT_HAIR, bias=0.08)
        for cx, cy in ((41.0, 45.0), (54.0, 45.0), (47.5, 53.0)):
            b.set_ellipsoid(SPACE_BODY_WORLD, cx, cy, 110.5, 5.5, 5.5, 3.6, "Head", MAT_HAIR, bias=0.14)
    elif style == "slick_nape":
        b.set_box(SPACE_BODY_WORLD, 35, 63, 78, 61, 67, 97, "Head", MAT_HAIR, bias=0.02)
        for sx in (39, 44, 48, 52, 56):
            b.adjust_bias_box(SPACE_BODY_WORLD, sx, 63, 78, sx + 1, 67, 97, -0.14)


def build_hair_from_spec(
    spec: Dict[str, Any],
    body_parts: Dict[str, np.ndarray],
    bone_id_map: Dict[str, int],
    body_shape: Tuple[int, int, int],
    arm_shape: Tuple[int, int, int],
) -> Tuple[Dict[str, Any], PartVoxelData]:
    b = SparsePartBuilder(body_shape, arm_shape, bone_id_map)
    head_occ = body_parts["Head"] > 0
    p = spec["params"]

    face_open_z = 97 if p["bangs_style"] in ("slick_back", "center_part", "mature_part") else 94
    _sculpt_crown_dome(b, head_occ, body_shape, p["crown_boost"], p.get("part_x"), face_open_z=face_open_z)
    _sculpt_bangs(b, p["bangs_style"])
    _sculpt_sides(b, p["side_style"])
    _sculpt_back(b, p["back_style"], p.get("tie", False))

    if p.get("ahoge", False):
        b.set_box(SPACE_BODY_WORLD, 46, 44, 111, 50, 48, 114, "Head", MAT_HAIR, bias=0.18)

    # Remove any interior overlap with Head core and clean tiny isolated specks
    for k in list(b.voxels.keys()):
        sp, x, y, z = k
        if sp == SPACE_BODY_WORLD and head_occ[x, y, z]:
            del b.voxels[k]
    b.remove_isolated_voxels(SPACE_BODY_WORLD, min_size=4)

    vdata = b.to_part_voxel_data()
    colors = ["Hair", "Accent"] if p.get("tie", False) else ["Hair"]
    incompat = spec.get("incompatible_with", [])
    note = (
        f"非互換アセット: {', '.join(incompat)}。" if incompat
        else "低〜中ボリューム頭頂設計・襟足クリアランス確保により帽子・フード・背負い装備と広範互換。"
    )
    meta = build_masspack_meta(
        spec=spec,
        vdata=vdata,
        bones=["Head"],
        coordinate_space="body_world",
        origin=[48.0, 48.0, 0.0],
        color_categories=colors,
        clipping_notes=note,
    )
    return meta, vdata


def build_hair_ab_candidates(
    body_parts: Dict[str, np.ndarray],
    bone_id_map: Dict[str, int],
    body_shape: Tuple[int, int, int],
    arm_shape: Tuple[int, int, int],
) -> Dict[str, Tuple[Dict[str, Any], PartVoxelData]]:
    """HairカテゴリのA/B/C比較用候補（R0 / R1-A / R1-B / R1-C / R2）。"""
    out: Dict[str, Tuple[Dict[str, Any], PartVoxelData]] = {}
    head_occ = body_parts["Head"] > 0

    # R0: Flat shell dome only (no bangs/strands)
    def make_cand(cid: str, label: str, builder_fn) -> Tuple[Dict[str, Any], PartVoxelData]:
        b = SparsePartBuilder(body_shape, arm_shape, bone_id_map)
        builder_fn(b)
        for k in list(b.voxels.keys()):
            sp, x, y, z = k
            if sp == SPACE_BODY_WORLD and head_occ[x, y, z]:
                del b.voxels[k]
        b.remove_isolated_voxels(SPACE_BODY_WORLD, min_size=3)
        vdata = b.to_part_voxel_data()
        spec = {
            "asset_id": f"hair_ab_{cid}",
            "category": "hair",
            "slot": "hair",
            "display_name": label,
            "compose_mode": "overlay",
            "priority": 50,
            "generator_module": "generators.gen_hair",
            "generator_fn": "build_hair_ab_candidates",
            "params": {"cand": cid},
            "style_tags": ["ab_experiment"],
            "silhouette_tags": [],
            "interference_tags": [],
            "recommended_jobs": ["villager"],
            "authoring_round": cid,
            "status": "candidate",
        }
        return build_masspack_meta(spec, vdata, ["Head"], "body_world", [48, 48, 0], ["Hair"], "A/B experiment candidate"), vdata

    # R0: Bare shell
    out["r0_baseline"] = make_cand("r0_baseline", "R0 Bare Shell", lambda b: _sculpt_crown_dome(b, head_occ, body_shape, 1, None))
    # R1-A: Flat helmet-like uniform cap (rejected)
    def r1a(b):
        _sculpt_crown_dome(b, head_occ, body_shape, 1, None)
        b.set_box(SPACE_BODY_WORLD, 34, 29, 93, 62, 32, 100, "Head", MAT_HAIR, bias=0.0)
    out["r1a_helmet"] = make_cand("r1a_helmet", "R1-A Helmet Cap (Rejected)", r1a)
    # R1-B: Over-fragmented 1-vox spikes (rejected - noisy at 64px)
    def r1b(b):
        _sculpt_crown_dome(b, head_occ, body_shape, 2, None)
        for x in range(34, 62, 2):
            b.set_box(SPACE_BODY_WORLD, x, 26, 88 + (x % 3), x + 1, 32, 102, "Head", MAT_HAIR, bias=0.14)
        for x in range(36, 60, 3):
            b.set_box(SPACE_BODY_WORLD, x, 44, 111, x + 1, 46, 114, "Head", MAT_HAIR, bias=0.18)
    out["r1b_noisy1vox"] = make_cand("r1b_noisy1vox", "R1-B 1-vox Spikes (Rejected)", r1b)
    # R1-C: 2-vox chamfered strands (Adopted direction)
    out["r1c_2vox_strands"] = build_hair_from_spec(HAIR_SPECS[0], body_parts, bone_id_map, body_shape, arm_shape)
    # R2: Refined silhouette punch (High Ponytail showcase)
    out["r2_refined"] = build_hair_from_spec(HAIR_SPECS[13], body_parts, bone_id_map, body_shape, arm_shape)
    return out
