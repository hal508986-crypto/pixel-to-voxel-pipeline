import json
import unittest
from pathlib import Path

import numpy as np

from scripts.humanoid_base3h import (
    BASE_INDEX,
    BASE_PART_NAMES,
    TILE_VOX,
    build_humanoid_base,
    build_humanoid_base_parts,
)
from scripts.humanoid_rig3h import (
    build_clips_from_config,
    evaluate_fk,
    merge_base_and_job_clips,
    verify_rig_parts,
)
from scripts.procedural_statues import _largest_component


CONFIG = Path(__file__).resolve().parents[1] / "configs"


class HumanoidBase3hTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.skel_cfg = json.loads((CONFIG / "humanoid_base3h_skeleton.json").read_text(encoding="utf-8"))
        cls.anim_cfg = json.loads((CONFIG / "humanoid_base3h_animations.json").read_text(encoding="utf-8"))
        cls.bones = cls.skel_cfg["bones"]
        cls.clips = build_clips_from_config(cls.anim_cfg)
        cls.parts_fem = build_humanoid_base_parts("feminine", BASE_INDEX)
        cls.parts_ath = build_humanoid_base_parts("athletic", BASE_INDEX)

    def test_skeleton_16_bones_and_optional_sockets(self):
        self.assertEqual(len(self.bones), 16)
        self.assertEqual({b["name"] for b in self.bones[1:]}, set(BASE_PART_NAMES))
        sockets = {s["name"] for s in self.skel_cfg["optional_sockets"]}
        self.assertTrue({"Ponytail", "Cape", "Scabbard", "Weapon_R", "Offhand_L"} <= sockets)

    def test_both_profiles_grounded_connected_and_rig_valid(self):
        for profile, parts in (("feminine", self.parts_fem), ("athletic", self.parts_ath)):
            with self.subTest(profile=profile):
                verify_rig_parts(parts, self.bones)
                grid = build_humanoid_base(profile, BASE_INDEX)
                self.assertEqual(TILE_VOX, 64)
                self.assertEqual(grid.shape[:2], (96, 96))
                occ_z = np.flatnonzero(grid.any(axis=(0, 1)))
                self.assertEqual(int(occ_z[0]), 0)
                total_h = int(occ_z[-1]) + 1
                self.assertGreaterEqual(total_h, 94)
                self.assertLessEqual(total_h, 106)
                # 両足が z=0 に接地
                z0 = grid[:, :, 0] > 0
                self.assertGreater(np.count_nonzero(z0[:48, :]), 25)
                self.assertGreater(np.count_nonzero(z0[48:, :]), 25)
                # 全体が単一連結成分
                occ = grid > 0
                self.assertEqual(_largest_component(occ).sum(), occ.sum())
                # 両目が左右対称に存在
                head = parts["Head"]
                for key in ("eye_dark", "eye_iris", "eye_white"):
                    m = head == BASE_INDEX[key]
                    self.assertEqual(np.count_nonzero(m[:48, :, :]), np.count_nonzero(m[48:, :, :]))
                    self.assertGreater(np.count_nonzero(m[:48, :, :]), 2)

    def test_feminine_and_athletic_torso_profiles_differ(self):
        fem_spine = self.parts_fem["Spine"] > 0
        ath_spine = self.parts_ath["Spine"] > 0
        # feminine は胸の前面突出がより前（y 小）へ出ている
        fem_bust_min_y = int(np.nonzero(fem_spine[:, :, 53:57])[1].min())
        ath_bust_min_y = int(np.nonzero(ath_spine[:, :, 53:57])[1].min())
        self.assertLess(fem_bust_min_y, ath_bust_min_y)
        # feminine はウエスト（z=47..50）がより細い
        self.assertLess(fem_spine[:, :, 47:50].sum(), ath_spine[:, :, 47:50].sum())

    def test_universal_clips_24fps_grounded_and_mergeable(self):
        self.assertEqual(list(self.clips), ["Idle", "Walk", "Run", "Jump"])
        self.assertEqual({k for k, c in self.clips.items() if c["loop"]}, {"Idle", "Walk", "Run"})
        valid_bones = {b["name"] for b in self.bones}
        for name, clip in self.clips.items():
            self.assertTrue(clip["bones"].keys() <= valid_bones)
            self.assertIn("Foot_L", clip["bones"])
            self.assertIn("Foot_R", clip["bones"])
            for bone, keys in clip["bones"].items():
                times = np.array([k["time"] for k in keys])
                np.testing.assert_allclose(np.diff(times), 1.0 / 24.0)
                np.testing.assert_allclose(keys[0]["euler"], keys[-1]["euler"], atol=1e-8)
                np.testing.assert_allclose(keys[0]["offset"], keys[-1]["offset"], atol=1e-8)
        # Jump ピークで体がしっかり浮き上がり、Walk で足が床下へ大きく沈まない
        wp_jump, _ = evaluate_fk(self.bones, self.clips["Jump"], 14)
        self.assertGreater(wp_jump["Pelvis"][2], 50.0)
        for f in (0, 3, 6, 12, 15, 18):
            wp, _ = evaluate_fk(self.bones, self.clips["Walk"], f)
            self.assertGreater(min(wp["Foot_L"][2], wp["Foot_R"][2]) - 10.0, -1.5)

        # ジョブ拡張マージ確認
        merged = merge_base_and_job_clips(self.anim_cfg, {"clips": {"CustomSkill": self.anim_cfg["clips"]["Jump"]}})
        self.assertIn("Idle", merged["clips"])
        self.assertIn("CustomSkill", merged["clips"])


if __name__ == "__main__":
    unittest.main()
