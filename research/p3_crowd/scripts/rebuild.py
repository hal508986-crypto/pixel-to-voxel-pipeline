#!/usr/bin/env python3
"""P2 全工程一括再ビルドスクリプト。

単一コマンド `python3 scripts/rebuild.py` で以下を順に実行し、
全アセット・A/B実験・NPC100体・GLB・サムネイル・カタログ・プレビュー・機械検証を再現する。
"""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = SCRIPT_DIR.parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from compose_character import compose_character
from core.asset_io import PARTS_DIR, discover_parts, load_all_part_metadata
from core.base_ref import BASE_REVISION, TARGET_BASE_ID
from export_glb import export_composed_character_glb, export_viewer_part_glb
from generate_npcs import generate_npc_population
from generate_parts import generate_all_parts
from render_previews import (
    render_ab_comparison_sheet,
    render_asset_thumbnail,
    render_four_view_sheet,
    render_game_scale_comparison,
    render_lineup,
    render_motion_strip_grid,
)
from run_ab_experiments import run_all_ab_experiments
from validate import run_all_validations


def build_all_glbs_and_catalog() -> dict:
    glb_dir = PROJECT_ROOT / "outputs" / "glb"
    vparts_dir = glb_dir / "viewer_parts"
    thumbs_dir = PROJECT_ROOT / "viewer" / "thumbnails"
    glb_dir.mkdir(parents=True, exist_ok=True)
    vparts_dir.mkdir(parents=True, exist_ok=True)
    thumbs_dir.mkdir(parents=True, exist_ok=True)

    # 1) Baseline clay & skin GLBs
    comp_clay = compose_character([], base_mode="clay", parts_dir=PARTS_DIR)
    m_clay = export_composed_character_glb(comp_clay, glb_dir / "baseline_ref.glb")

    comp_skin = compose_character([], base_mode="skin", parts_dir=PARTS_DIR)
    export_composed_character_glb(comp_skin, vparts_dir / "base_skin.glb")

    # 2) 6 Presets (3 P1-inherited + 3 new P2 jobs)
    preset_entries = []
    baked_glbs = [
        {
            "id": "baseline_ref",
            "label": "Baseline: voxel_base3h_ref (Clay)",
            "path": "../outputs/glb/baseline_ref.glb",
            "triangles": m_clay["total_triangles"],
        }
    ]
    for pfile in sorted((PROJECT_ROOT / "presets").glob("*.json")):
        pr = json.loads(pfile.read_text(encoding="utf-8"))
        pids = [v for v in pr["parts"].values() if v]
        comp = compose_character(pids, color_overrides=pr["colors"], base_mode="skin", parts_dir=PARTS_DIR)
        out_p = glb_dir / f"{pr['preset_id']}.glb"
        m = export_composed_character_glb(comp, out_p)
        preset_entries.append(pr)
        baked_glbs.append({
            "id": pr["preset_id"],
            "label": pr["display_name"],
            "path": f"../outputs/glb/{pr['preset_id']}.glb",
            "triangles": m["total_triangles"],
        })

    # 3) 24 P2 Viewer Part GLBs + 24 Thumbnails
    p2_metas = load_all_part_metadata(PARTS_DIR)
    p2_part_entries = []
    for aid in sorted(p2_metas.keys()):
        meta = p2_metas[aid]
        vp_glb = vparts_dir / f"{aid}.glb"
        m = export_viewer_part_glb(aid, vp_glb, parts_dir=PARTS_DIR)
        thumb_path = thumbs_dir / f"{aid}.png"
        render_asset_thumbnail(vp_glb, thumb_path, meta["slot"])
        p2_part_entries.append({
            "asset_id": aid,
            "display_name": meta["display_name"],
            "slot": meta["slot"],
            "compose_mode": meta["compose_mode"],
            "priority": meta["priority"],
            "bones": meta["bones"],
            "incompatible_assets": meta.get("conflicts", {}).get("incompatible_assets", []),
            "viewer_glb": f"../outputs/glb/viewer_parts/{aid}.glb",
            "thumbnail": f"./thumbnails/{aid}.png",
            "triangles": m["total_triangles"],
            "voxels": meta["stats"]["voxels"],
            "version": "p2",
        })

    # 4) Frozen P1 Viewer Part entries + P1 Thumbnails for P1/P2 comparison
    p1_parts_dir = PROJECT_ROOT / "baseline" / "p1_parts"
    p1_vparts_dir = PROJECT_ROOT / "baseline" / "p1_viewer_parts"
    p1_metas = load_all_part_metadata(p1_parts_dir)
    p1_part_entries = []
    for aid in sorted(p1_metas.keys()):
        meta = p1_metas[aid]
        vp_glb = p1_vparts_dir / f"{aid}.glb"
        thumb_path = thumbs_dir / f"p1_{aid}.png"
        if vp_glb.exists():
            render_asset_thumbnail(vp_glb, thumb_path, meta["slot"])
        p1_part_entries.append({
            "asset_id": aid,
            "display_name": meta["display_name"] + " [P1]",
            "slot": meta["slot"],
            "compose_mode": meta["compose_mode"],
            "priority": meta["priority"],
            "bones": meta["bones"],
            "incompatible_assets": meta.get("conflicts", {}).get("incompatible_assets", []),
            "viewer_glb": f"../baseline/p1_viewer_parts/{aid}.glb",
            "thumbnail": f"./thumbnails/p1_{aid}.png",
            "voxels": meta["stats"]["voxels"],
            "version": "p1",
        })

    # 5) A/B experiments summary for viewer
    ab_summary_path = PROJECT_ROOT / "experiments" / "ab_summary.json"
    ab_data = json.loads(ab_summary_path.read_text(encoding="utf-8")) if ab_summary_path.exists() else {}

    catalog = {
        "schema_version": "2.0.0",
        "target_base_id": TARGET_BASE_ID,
        "target_base_revision": BASE_REVISION,
        "base_clay_glb": "../outputs/glb/baseline_ref.glb",
        "base_skin_glb": "../outputs/glb/viewer_parts/base_skin.glb",
        "p1_base_skin_glb": "../baseline/p1_viewer_parts/base_skin.glb",
        "parts": p2_part_entries,
        "p1_parts": p1_part_entries,
        "baked_glbs": baked_glbs,
        "p1_baked_glbs": [
            {"id": "p1_preset_adventurer", "label": "P1 Adventurer (Frozen)", "path": "../baseline/p1_preset_adventurer.glb"},
            {"id": "p1_preset_knight", "label": "P1 Knight (Frozen)", "path": "../baseline/p1_preset_knight.glb"},
            {"id": "p1_preset_scout", "label": "P1 Scout (Frozen)", "path": "../baseline/p1_preset_scout.glb"},
        ],
        "presets": preset_entries,
        "ab_experiments": ab_data.get("domains", {}),
        "npcs_json": "../outputs/npcs/npcs_100.json",
        "npc_profiles_json": "../configs/npc_profiles.json",
        "color_harmonies_json": "../configs/color_harmonies.json",
        "palette_json": "../configs/palette.json",
    }
    cat_path = PROJECT_ROOT / "viewer" / "catalog.json"
    cat_path.write_text(json.dumps(catalog, ensure_ascii=False, indent=2), encoding="utf-8")
    return catalog


def build_previews() -> None:
    glb_dir = PROJECT_ROOT / "outputs" / "glb"
    prev_dir = PROJECT_ROOT / "previews"

    presets = [
        ("Adventurer (P2)", glb_dir / "preset_adventurer.glb"),
        ("Knight (P2)", glb_dir / "preset_knight.glb"),
        ("Scout (P2)", glb_dir / "preset_scout.glb"),
        ("Villager (New)", glb_dir / "preset_villager.glb"),
        ("Merchant (New)", glb_dir / "preset_merchant.glb"),
        ("Artisan (New)", glb_dir / "preset_artisan.glb"),
    ]
    render_lineup(presets, prev_dir / "presets_p2_lineup.png", "P2 Character Presets Lineup (6 Jobs)", cols_per_row=3)
    render_game_scale_comparison(presets, prev_dir / "presets_p2_scales_64_96_128.png", "P2 Presets Game-Scale Visibility")
    render_motion_strip_grid(presets[:4], prev_dir / "motion_strip_p2.png", "P2 4-Clip Animation Verification")
    for lbl, gp in presets:
        render_four_view_sheet(gp, prev_dir / f"{gp.stem}_4view.png", f"{lbl} — 4-View Sheet")

    # P1 vs P2 direct comparison sheet (Adventurer, Knight, Scout)
    p1_vs_p2 = [
        ("P1 Adventurer", PROJECT_ROOT / "baseline" / "p1_preset_adventurer.glb"),
        ("P2 Adventurer", glb_dir / "preset_adventurer.glb"),
        ("P1 Knight", PROJECT_ROOT / "baseline" / "p1_preset_knight.glb"),
        ("P2 Knight", glb_dir / "preset_knight.glb"),
    ]
    render_ab_comparison_sheet(p1_vs_p2, prev_dir / "p1_vs_p2_comparison.png", "P1 Frozen Baseline vs P2 Improved Comparison")

    # Sample 6 NPCs from npcs_100.json -> temporary GLBs -> crowd preview grid
    npcs = json.loads((PROJECT_ROOT / "outputs" / "npcs" / "npcs_100.json").read_text(encoding="utf-8"))["npcs"]
    # Pick first representative of 6 distinct jobs
    seen_jobs = set()
    sample_items = []
    npc_glb_tmp = PROJECT_ROOT / "outputs" / "npcs" / "sample_glbs"
    npc_glb_tmp.mkdir(parents=True, exist_ok=True)
    for npc in npcs:
        if npc["job_id"] in seen_jobs:
            continue
        seen_jobs.add(npc["job_id"])
        pids = [v for v in npc["parts"].values() if v]
        comp = compose_character(pids, color_overrides=npc["colors"], base_mode="skin", parts_dir=PARTS_DIR)
        gp = npc_glb_tmp / f"{npc['npc_id']}_{npc['job_id']}.glb"
        export_composed_character_glb(comp, gp)
        sample_items.append((f"{npc['job_id']} ({npc['npc_id']})", gp))
        if len(sample_items) >= 7:
            break
    render_lineup(sample_items, prev_dir / "npc_7jobs_sample.png", "Generated NPCs — 7 Jobs Deterministic Sample", cols_per_row=4)


def main() -> None:
    t0 = time.time()
    print("[1/6] Generating 24 P2 modular parts...")
    generate_all_parts(PARTS_DIR)

    print("[2/6] Running A/B quality improvement experiments (Hair / Face / Clothing)...")
    run_all_ab_experiments()

    print("[3/6] Generating 100 deterministic NPCs & diversity report...")
    generate_npc_population(
        100, 202600,
        PROJECT_ROOT / "outputs" / "npcs" / "npcs_100.json",
        PROJECT_ROOT / "reports" / "npc_diversity_report.json",
    )

    print("[4/6] Building all GLBs, viewer parts, thumbnails & catalog.json...")
    build_all_glbs_and_catalog()

    print("[5/6] Rendering previews, P1-vs-P2 comparison, 64/96/128px scales & NPC sample...")
    build_previews()

    print("[6/6] Running full validation (P1 972 audit + P2 compatibility + Khronos)...")
    rep = run_all_validations()
    elapsed = time.time() - t0
    print(f"Rebuild finished in {elapsed:.1f}s | overall_pass={rep['overall_pass']}")
    if not rep["overall_pass"]:
        sys.exit(1)


if __name__ == "__main__":
    main()
