#!/usr/bin/env python3
"""R06-S01 FN-11 回帰: audit_animation の実スキーマ(per_clip_stats / lowest_foot_y_vox_dense)を読むこと。

旧実装は存在しないキー per_clip / min_foot_y_vox_dense を参照し、欠損を無音で 0.0 にしていた。
"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

SCRIPTS_DIR = Path(__file__).resolve().parents[2] / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from validate import summarize_animation_audit


def _report(per_clip_stats, errors=0, warnings=0):
    return {
        "summary": {"errors": errors, "warnings": warnings, "infos": 0},
        "per_clip_stats": per_clip_stats,
    }


class AuditSummaryTests(unittest.TestCase):
    def test_reads_real_schema_keys(self):
        rep = _report({
            "Walk": {"lowest_foot_y_vox_dense": -0.4, "max_bone_length_drift_vox": 0.2},
            "Idle": {"lowest_foot_y_vox_dense": 0.1, "max_bone_length_drift_vox": 0.05},
        })
        s = summarize_animation_audit(rep)
        self.assertEqual(s["status"], "executed")
        self.assertAlmostEqual(s["min_foot_y_vox_dense"], -0.4)
        self.assertAlmostEqual(s["max_bone_length_drift_vox"], 0.2)
        self.assertTrue(s["pass"])

    def test_missing_metric_is_not_silently_zero(self):
        rep = _report({"Walk": {"frames": 24}})
        s = summarize_animation_audit(rep)
        self.assertIsNone(s["min_foot_y_vox_dense"])
        self.assertIsNone(s["max_bone_length_drift_vox"])
        self.assertIn("min_foot_y_vox_dense", s["missing_metrics"])

    def test_partial_clips_use_only_reported_values(self):
        rep = _report({
            "Idle": {"frames": 24},
            "Walk": {"lowest_foot_y_vox_dense": -2.0, "max_bone_length_drift_vox": 0.0},
        })
        s = summarize_animation_audit(rep)
        self.assertAlmostEqual(s["min_foot_y_vox_dense"], -2.0)
        self.assertAlmostEqual(s["max_bone_length_drift_vox"], 0.0)
        self.assertEqual(s["missing_metrics"], [])

    def test_errors_fail_pass_flag(self):
        s = summarize_animation_audit(_report({"Walk": {"lowest_foot_y_vox_dense": 0.0, "max_bone_length_drift_vox": 0.0}}, errors=1))
        self.assertFalse(s["pass"])


if __name__ == "__main__":
    unittest.main()
