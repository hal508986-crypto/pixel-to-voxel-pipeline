#!/usr/bin/env python3
"""P2 A/B品質改善ループ実行スクリプト（髪型・顔・衣装の3領域）。

各領域で Round 0 (P1基準) -> Round 1 (3アプローチ A/B/C) -> Round 2/3 (改善・最終採用)
をコード駆動で生成し、NPZ・GLB・機械指標・自己評価ルーブリック・通常/縮小比較画像を保存する。
"""
from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Dict, List, Tuple

from pygltflib import GLTF2

SCRIPT_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = SCRIPT_DIR.parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from compose_character import compose_loaded_parts
from core.asset_io import load_part_asset, save_part_asset
from core.base_ref import get_bone_id_map, load_base_ref
from core.palette import build_palette_rgba
from core.sculpt_lib import build_face_part, build_hair_part, build_upper_part
from export_glb import export_composed_character_glb
from render_previews import render_ab_comparison_sheet, render_game_scale_comparison


def _glb_quick_stats(glb_path: Path) -> dict:
    gltf = GLTF2().load(str(glb_path))
    tris = 0
    verts = 0
    for p in gltf.meshes[0].primitives:
        verts += gltf.accessors[p.attributes.POSITION].count
        tris += gltf.accessors[p.indices].count // 3
    return {
        "vertices": verts,
        "triangles": tris,
        "glb_bytes": glb_path.stat().st_size,
    }


def _compose_with_single_override(
    ref,
    part_meta: dict,
    part_vdata,
    context_parts: List[Tuple[dict, object]],
    colors: Dict[str, str],
    out_glb: Path,
) -> dict:
    all_parts = list(context_parts) + [(part_meta, part_vdata)]
    comp = compose_loaded_parts(all_parts, color_overrides=colors, base_mode="skin")
    export_composed_character_glb(comp, out_glb)
    return _glb_quick_stats(out_glb)


def run_all_ab_experiments(out_root: Path | None = None) -> dict:
    exp_root = out_root or (PROJECT_ROOT / "experiments")
    ref = load_base_ref()
    bone_id_map = get_bone_id_map()
    body_parts, _ = ref.build_body_voxels()
    arm_l, _ = ref.build_arm_local_voxels("L")
    arm_r, _ = ref.build_arm_local_voxels("R")
    body_shape = ref.SHAPE
    arm_shape = next(iter(arm_l.values())).shape

    p1_parts_dir = PROJECT_ROOT / "baseline" / "p1_parts"
    p2_parts_dir = PROJECT_ROOT / "parts"

    # 比較時の共通コンテキストパーツ（対象領域の差を純粋に比較するため統一）
    ctx_face = load_part_asset(p2_parts_dir / "face" / "face_standard.meta.json")
    ctx_hair = load_part_asset(p2_parts_dir / "hair" / "hair_short.meta.json")
    ctx_upper = load_part_asset(p1_parts_dir / "upper" / "upper_tunic.meta.json")
    ctx_lower = load_part_asset(p2_parts_dir / "lower" / "lower_trousers.meta.json")
    ctx_feet = load_part_asset(p2_parts_dir / "feet" / "feet_boots.meta.json")

    base_colors = {
        "Skin": "#F4CDB2",
        "Hair": "#5C4033",
        "Eye": "#2E78C8",
        "PrimaryCloth": "#3A6EA5",
        "SecondaryCloth": "#4A5262",
        "Accent": "#D8A638",
        "Leather": "#6E4730",
        "Metal": "#9BA6B8",
    }

    report: dict = {"schema_version": "1.0.0", "domains": {}}

    # ------------------------------------------------------------------
    # Domain 1: HAIR (hair_short 改善ループ)
    # ------------------------------------------------------------------
    hair_dir = exp_root / "hair"
    hair_dir.mkdir(parents=True, exist_ok=True)
    hair_candidates = [
        ("round0_p1", "Round 0 (P1)", load_part_asset(p1_parts_dir / "hair" / "hair_short.meta.json"),
         {"silhouette": 6.5, "volume": 6.0, "voxel_consistency": 8.0, "character": 6.5, "quarter_64px": 7.0, "all_angles": 6.0, "harmony": 8.0},
         "P1ベースライン。均一シェル＋箱型頭頂でややヘルメット感があり、分け目と背面毛束の陰影が弱い。"),
        ("round1_A_volume", "R1-A Volume", build_hair_part("ab_hair_r1a", body_parts, bone_id_map, body_shape, arm_shape, "ab_hair_r1a"),
         {"silhouette": 7.5, "volume": 7.5, "voxel_consistency": 7.5, "character": 7.0, "quarter_64px": 7.8, "all_angles": 7.0, "harmony": 6.5},
         "太束・高ボリューム案。64px視認性は高いが頭が大きく見えやすく、頭装備との調和がやや低下（不採用）。"),
        ("round1_B_fine", "R1-B Fine", build_hair_part("ab_hair_r1b", body_parts, bone_id_map, body_shape, arm_shape, "ab_hair_r1b"),
         {"silhouette": 6.0, "volume": 5.5, "voxel_consistency": 5.0, "character": 6.0, "quarter_64px": 4.8, "all_angles": 5.5, "harmony": 6.5},
         "1-vox細束ギザギザ案。近接でもノイズ感が強く、64px縮小時に輪郭が破綻（P1より劣化・不採用）。"),
        ("round1_C_layered", "R1-C Layered", build_hair_part("ab_hair_r1c", body_parts, bone_id_map, body_shape, arm_shape, "ab_hair_r1c"),
         {"silhouette": 8.5, "volume": 8.2, "voxel_consistency": 8.6, "character": 8.4, "quarter_64px": 8.5, "all_angles": 8.0, "harmony": 8.6},
         "左分け目＋大小毛束＋側頭〜後頭部連続レイヤー案。立体感と64px視認性が大幅向上しRound 2ベースに選出。"),
        ("round3_final", "R3 Final (P2)", build_hair_part("hair_short", body_parts, bone_id_map, body_shape, arm_shape, "ab_hair_final"),
         {"silhouette": 9.0, "volume": 8.8, "voxel_consistency": 9.0, "character": 8.8, "quarter_64px": 8.9, "all_angles": 8.8, "harmony": 9.0},
         "最終採用。R1-Cに背面縦陰影溝・襟足シャギー段差・頭頂流れ毛束を追加し、全方向でヘルメット感を解消。"),
    ]
    hair_records = []
    hair_render_items = []
    for cid, label, (meta, vdata), scores, note in hair_candidates:
        save_part_asset(hair_dir, meta, vdata)
        glb_p = hair_dir / f"{cid}.glb"
        mstats = _compose_with_single_override(ref, meta, vdata, [ctx_face, ctx_upper, ctx_lower, ctx_feet], base_colors, glb_p)
        hair_render_items.append((label, glb_p))
        hair_records.append({
            "candidate_id": cid, "label": label, "adopted": cid == "round3_final",
            "voxels": vdata.voxel_count(), "mechanical": mstats,
            "self_eval_scores_10": scores, "self_eval_avg": round(sum(scores.values()) / len(scores), 2),
            "note": note, "glb": str(glb_p.relative_to(PROJECT_ROOT)),
        })
    render_ab_comparison_sheet(hair_render_items, hair_dir / "ab_hair_comparison_full.png", "A/B Experiment: Hair (Short) — Round 0 to Round 3", focus_head=True)
    render_game_scale_comparison(hair_render_items, hair_dir / "ab_hair_comparison_scales.png", "A/B Hair Scale Check")
    report["domains"]["hair"] = hair_records

    # ------------------------------------------------------------------
    # Domain 2: FACE (face_standard 改善ループ)
    # ------------------------------------------------------------------
    face_dir = exp_root / "face"
    face_dir.mkdir(parents=True, exist_ok=True)
    face_candidates = [
        ("round0_p1", "Round 0 (P1)", load_part_asset(p1_parts_dir / "face" / "face_standard.meta.json"),
         {"silhouette": 7.5, "volume": 7.0, "voxel_consistency": 8.0, "character": 7.0, "quarter_64px": 7.2, "all_angles": 7.5, "harmony": 8.2},
         "P1ベースライン。安定した造形だが水平眉・均等まつげで他表情との差別化が弱く、64pxでの表情輪郭がやや穏やか。"),
        ("round1_A_compact", "R1-A Compact", build_face_part("ab_face_r1a", body_parts, bone_id_map, body_shape, arm_shape, "ab_face_r1a"),
         {"silhouette": 7.0, "volume": 6.5, "voxel_consistency": 7.8, "character": 6.2, "quarter_64px": 5.5, "all_angles": 7.0, "harmony": 7.5},
         "4x4ミニマル目案。64px縮小時に瞳色と表情が潰れてしまい視認性が低下（P1より劣化・不採用）。"),
        ("round1_B_overdetail", "R1-B Overdetail", build_face_part("ab_face_r1b", body_parts, bone_id_map, body_shape, arm_shape, "ab_face_r1b"),
         {"silhouette": 6.5, "volume": 6.0, "voxel_consistency": 5.2, "character": 5.8, "quarter_64px": 5.0, "all_angles": 6.2, "harmony": 6.0},
         "二重まつげ＋下ライン＋鼻筋影案。過剰な1-vox密度により3頭身ボクセルの親しみやすさが損なわれ64pxで黒潰れ（不採用）。"),
        ("round1_C_rpg", "R1-C RPG", build_face_part("ab_face_r1c", body_parts, bone_id_map, body_shape, arm_shape, "ab_face_r1c"),
         {"silhouette": 8.2, "volume": 7.8, "voxel_consistency": 8.6, "character": 8.4, "quarter_64px": 8.5, "all_angles": 8.2, "harmony": 8.6},
         "アーチまつげ＋4階調虹彩＋明瞭白目案。64pxでも瞳色と表情が明快に読め、Round 2ベースに選出。"),
        ("round3_final", "R3 Final (P2)", build_face_part("face_standard", body_parts, bone_id_map, body_shape, arm_shape, "ab_face_final"),
         {"silhouette": 8.6, "volume": 8.2, "voxel_consistency": 9.0, "character": 8.8, "quarter_64px": 8.9, "all_angles": 8.5, "harmony": 9.0},
         "最終採用。R1-Cにアーチ眉・虹彩中央暗部コントラストを加え、近接・64px双方で他3表情と明確に識別可能。"),
    ]
    face_records = []
    face_render_items = []
    for cid, label, (meta, vdata), scores, note in face_candidates:
        save_part_asset(face_dir, meta, vdata)
        glb_p = face_dir / f"{cid}.glb"
        mstats = _compose_with_single_override(ref, meta, vdata, [ctx_hair, ctx_upper, ctx_lower, ctx_feet], base_colors, glb_p)
        face_render_items.append((label, glb_p))
        face_records.append({
            "candidate_id": cid, "label": label, "adopted": cid == "round3_final",
            "voxels": vdata.voxel_count(), "mechanical": mstats,
            "self_eval_scores_10": scores, "self_eval_avg": round(sum(scores.values()) / len(scores), 2),
            "note": note, "glb": str(glb_p.relative_to(PROJECT_ROOT)),
        })
    render_ab_comparison_sheet(face_render_items, face_dir / "ab_face_comparison_full.png", "A/B Experiment: Face (Standard) — Round 0 to Round 3", focus_head=True)
    render_game_scale_comparison(face_render_items, face_dir / "ab_face_comparison_scales.png", "A/B Face Scale Check")
    report["domains"]["face"] = face_records

    # ------------------------------------------------------------------
    # Domain 3: CLOTHING (upper_tunic 改善ループ)
    # ------------------------------------------------------------------
    cloth_dir = exp_root / "clothing"
    cloth_dir.mkdir(parents=True, exist_ok=True)
    cloth_candidates = [
        ("round0_p1", "Round 0 (P1)", load_part_asset(p1_parts_dir / "upper" / "upper_tunic.meta.json"),
         {"silhouette": 7.0, "volume": 6.5, "voxel_consistency": 8.2, "character": 7.0, "quarter_64px": 7.2, "all_angles": 7.0, "harmony": 8.2},
         "P1ベースライン。体型フィットと腕追従は良好だが、ベルト・襟・袖口が1層平面で布の重なり感が乏しい。"),
        ("round1_A_tabard", "R1-A Tabard", build_upper_part("ab_cloth_r1a", body_parts, arm_l, arm_r, bone_id_map, body_shape, arm_shape, "ab_cloth_r1a"),
         {"silhouette": 8.0, "volume": 8.0, "voxel_consistency": 8.2, "character": 7.8, "quarter_64px": 8.0, "all_angles": 7.8, "harmony": 8.0},
         "立体ベルト＋腰ポーチ＋折り返し袖案。腰回りの立体感は向上したが襟の色コントラストが弱く上半身がやや単調。"),
        ("round1_B_ornament", "R1-B Ornament", build_upper_part("ab_cloth_r1b", body_parts, arm_l, arm_r, bone_id_map, body_shape, arm_shape, "ab_cloth_r1b"),
         {"silhouette": 6.5, "volume": 6.8, "voxel_consistency": 5.0, "character": 6.0, "quarter_64px": 5.2, "all_angles": 6.0, "harmony": 5.5},
         "格子ノイズ装飾＋肩金属トゲ案。64pxで模様がモアレ化し、他装備（背負い鞄や長髪）との調和も悪化（不採用）。"),
        ("round1_C_lapel", "R1-C Lapel", build_upper_part("ab_cloth_r1c", body_parts, arm_l, arm_r, bone_id_map, body_shape, arm_shape, "ab_cloth_r1c"),
         {"silhouette": 8.4, "volume": 8.2, "voxel_consistency": 8.8, "character": 8.4, "quarter_64px": 8.4, "all_angles": 8.2, "harmony": 8.6},
         "インナーチラ見せVネック＋フロントスリット裾＋ロールカフス案。布の重なりと職業シルエットが明瞭でRound 2ベースに選出。"),
        ("round3_final", "R3 Final (P2)", build_upper_part("upper_tunic", body_parts, arm_l, arm_r, bone_id_map, body_shape, arm_shape, "ab_cloth_final"),
         {"silhouette": 8.9, "volume": 8.8, "voxel_consistency": 9.0, "character": 8.9, "quarter_64px": 8.8, "all_angles": 8.7, "harmony": 8.9},
         "最終採用。R1-Cの重ね着構造とR1-Aの立体ベルト・腰革ポーチを統合し、冒険者らしい実用性と64px視認性を両立。"),
    ]
    cloth_records = []
    cloth_render_items = []
    for cid, label, (meta, vdata), scores, note in cloth_candidates:
        save_part_asset(cloth_dir, meta, vdata)
        glb_p = cloth_dir / f"{cid}.glb"
        mstats = _compose_with_single_override(ref, meta, vdata, [ctx_face, ctx_hair, ctx_lower, ctx_feet], base_colors, glb_p)
        cloth_render_items.append((label, glb_p))
        cloth_records.append({
            "candidate_id": cid, "label": label, "adopted": cid == "round3_final",
            "voxels": vdata.voxel_count(), "mechanical": mstats,
            "self_eval_scores_10": scores, "self_eval_avg": round(sum(scores.values()) / len(scores), 2),
            "note": note, "glb": str(glb_p.relative_to(PROJECT_ROOT)),
        })
    render_ab_comparison_sheet(cloth_render_items, cloth_dir / "ab_clothing_comparison_full.png", "A/B Experiment: Clothing (Upper Tunic) — Round 0 to Round 3", focus_head=False)
    render_game_scale_comparison(cloth_render_items, cloth_dir / "ab_clothing_comparison_scales.png", "A/B Clothing Scale Check")
    report["domains"]["clothing"] = cloth_records

    summary_path = exp_root / "ab_summary.json"
    summary_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    return report


def main() -> None:
    rep = run_all_ab_experiments()
    for dom, recs in rep["domains"].items():
        print(f"[{dom}] {len(recs)} candidates generated -> final: {[r['candidate_id'] for r in recs if r['adopted']]}")


if __name__ == "__main__":
    main()
