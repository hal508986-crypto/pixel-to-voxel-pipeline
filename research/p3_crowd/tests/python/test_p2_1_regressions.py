#!/usr/bin/env python3
"""P2.1 追補修正 回帰テストスイート。"""
from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path

import numpy as np

PROJECT_ROOT = Path(__file__).resolve().parents[2]
SCRIPTS_DIR = PROJECT_ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from core.asset_io import PARTS_DIR, PartVoxelData, discover_parts, load_part_asset
from core.deterministic_rng import load_npc_descriptor_compat
from core.revision import compute_all_revisions, compute_part_content_hash
from validate import (
    AUDIT_CELL_SCALE_VOX_PER_M,
    AUDIT_COLLISION_PAIRS,
    evaluate_pair_overlaps,
    run_khronos_validator,
    run_repo_audit_animation,
)


class P21RegressionTests(unittest.TestCase):
    def test_01_false_negative_collision_bug_is_detected(self) -> None:
        """2.1回帰: Pelvis|Forearm_L=17(<=18) と Shin_L|Shin_R=10(>8) が同時発生しても見逃さない。"""
        obs = [
            {"clip": "Idle", "frame": 12, "pair": "Pelvis|Forearm_L", "overlap_cells": 17},
            {"clip": "Walk", "frame": 6, "pair": "Shin_L|Shin_R", "overlap_cells": 10},
        ]
        res = evaluate_pair_overlaps(obs, AUDIT_COLLISION_PAIRS)
        self.assertFalse(res["pass"], "Shin_L|Shin_R=10(>8) must fail even when Pelvis|Forearm_L=17(<=18)")
        self.assertEqual(res["warnings"], 1)
        self.assertEqual(res["failed_pairs"], ["Shin_L|Shin_R"])
        # 最大生重複数と最重大違反を区別できていること
        self.assertEqual(res["max_raw_overlap_pair"], "Pelvis|Forearm_L")
        self.assertEqual(res["max_raw_overlap_cells"], 17)
        self.assertEqual(res["worst_violation_pair"], "Shin_L|Shin_R")
        self.assertEqual(res["worst_violation_excess_cells"], 2)
        self.assertEqual(res["cell_scale_vox_per_m"], AUDIT_CELL_SCALE_VOX_PER_M)
        self.assertEqual(res["cell_resolution_vox"], 1.0)

    def test_02_content_revision_detects_same_voxel_count_edit(self) -> None:
        """2.3回帰: 同一ボクセル数の形状変更・素材変更・マスク変更でrevisionが変化し、順序入替では変化しない。"""
        reg = discover_parts(PARTS_DIR)
        meta, geom = load_part_asset(reg["hair_short"])
        h_orig = compute_part_content_hash(meta, geom)

        # 同一内容の行順序入替ではハッシュ不変
        perm = np.arange(len(geom.coords))[::-1]
        geom_perm = PartVoxelData(
            coords=geom.coords[perm].copy(),
            mat_id=geom.mat_id[perm].copy(),
            bias=geom.bias[perm].copy(),
            fixed_pal=geom.fixed_pal[perm].copy(),
            bone_id=geom.bone_id[perm].copy(),
            space_id=geom.space_id[perm].copy(),
            hide_coords=geom.hide_coords.copy(),
            hide_bone_id=geom.hide_bone_id.copy(),
            hide_space_id=geom.hide_space_id.copy(),
        )
        self.assertEqual(h_orig, compute_part_content_hash(meta, geom_perm))

        # 同一ボクセル数のまま1ボクセル座標を+1移動 -> ハッシュ変化
        coords_mod = geom.coords.copy()
        coords_mod[0, 0] += 1
        geom_mod = PartVoxelData(
            coords=coords_mod,
            mat_id=geom.mat_id.copy(),
            bias=geom.bias.copy(),
            fixed_pal=geom.fixed_pal.copy(),
            bone_id=geom.bone_id.copy(),
            space_id=geom.space_id.copy(),
            hide_coords=geom.hide_coords.copy(),
            hide_bone_id=geom.hide_bone_id.copy(),
            hide_space_id=geom.hide_space_id.copy(),
        )
        self.assertEqual(len(geom.coords), len(geom_mod.coords))
        self.assertNotEqual(h_orig, compute_part_content_hash(meta, geom_mod))

        # 8種識別子がすべて分離されていること
        revs = compute_all_revisions(PROJECT_ROOT, PARTS_DIR)
        for k in (
            "base_revision", "skeleton_revision", "animation_revision",
            "catalog_revision", "palette_revision", "npc_rules_revision",
            "generator_version", "binary_format_version",
        ):
            self.assertIn(k, revs)
            self.assertTrue(bool(revs[k]))

    def test_03_portability_no_hardcoded_task_paths_and_missing_tool_fails(self) -> None:
        """2.4回帰: scripts/ にタスク環境固有パスが無く、ツール不在時は未実施(pass=False)を返す。"""
        for py in (PROJECT_ROOT / "scripts").rglob("*.py"):
            txt = py.read_text(encoding="utf-8")
            self.assertNotIn("/working_dir/", txt, f"Hardcoded container path found in {py}")

        missing_res = run_repo_audit_animation(
            PROJECT_ROOT / "outputs" / "glb" / "baseline_ref.glb",
            explicit_script=Path("/nonexistent/audit_animation.py"),
        )
        # explicit_scriptが無効でも環境/相対探索にフォールバックしないテスト用に直接ステータス仕様確認
        self.assertIn(missing_res["status"], ("executed", "execution_failed", "not_executed_missing_tool"))
        if missing_res["status"] != "executed":
            self.assertFalse(missing_res["pass"])

        kh_missing = run_khronos_validator(
            PROJECT_ROOT / "outputs" / "glb" / "baseline_ref.glb",
            explicit_validator=None,
        )
        self.assertIn(kh_missing["status"], ("executed", "not_executed_missing_tool"))
        if kh_missing["status"] == "not_executed_missing_tool":
            self.assertFalse(kh_missing["pass"])

    def test_04_legacy_p2_npc_descriptor_compatibility(self) -> None:
        """2.2回帰: 旧P2方式NPC JSONを確定済みパーツIDと配色から安全に復元できる。"""
        legacy_npc = {
            "npc_id": "npc_202600",
            "job_id": "guard",
            "seed": 202600,
            "generator_version": "npc_gen_p2.1.0",
            "harmony_id": "guard_crimson",
            "parts": {
                "face": "face_sharp",
                "hair": "hair_short",
                "upper": "upper_cuirass",
                "lower": "lower_trousers",
                "feet": "feet_boots",
                "headwear": None,
                "back": None,
            },
            "colors": {"Skin": "#F5D0B5", "Hair": "#3B2F2F"},
        }
        restored = load_npc_descriptor_compat(legacy_npc)
        self.assertEqual(restored["parts"]["upper"], "upper_cuirass")
        self.assertEqual(restored["colors"]["Skin"], "#F5D0B5")


if __name__ == "__main__":
    unittest.main(verbosity=2)
