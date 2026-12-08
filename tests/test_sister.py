import json
import unittest
from pathlib import Path

import numpy as np

from scripts.humanoid_rig3h import build_clips_from_config, evaluate_fk, quat_rotate, verify_rig_parts
from scripts.procedural_sister import INDEX, build_sister, build_sister_parts
from scripts.procedural_statues import _largest_component


CONFIG = Path(__file__).resolve().parents[1] / "configs"


class SisterTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        skel = json.loads((CONFIG / "sister_skeleton.json").read_text(encoding="utf-8"))
        anim = json.loads((CONFIG / "sister_animations.json").read_text(encoding="utf-8"))
        cls.bones = skel["bones"]
        cls.clips = build_clips_from_config(anim)
        cls.parts = build_sister_parts(INDEX)
        cls.grid = build_sister(INDEX)

    def test_sister_grounded_connected_and_rig_valid(self):
        verify_rig_parts(self.parts, self.bones)
        occ_z = np.flatnonzero(self.grid.any(axis=(0, 1)))
        self.assertEqual(int(occ_z[0]), 0)
        z0 = self.grid[:, :, 0] > 0
        self.assertGreater(np.count_nonzero(z0[:48, :]), 25)
        self.assertGreater(np.count_nonzero(z0[48:, :]), 25)

        body = np.zeros_like(self.grid, dtype=bool)
        for g in self.parts.values():
            body |= g > 0
        self.assertEqual(_largest_component(body).sum(), body.sum())

        valid_bones = {b["name"] for b in self.bones}
        for cname, clip in self.clips.items():
            self.assertTrue(clip["bones"].keys() <= valid_bones, cname)
            self.assertIn("Foot_L", clip["bones"])
            self.assertIn("Foot_R", clip["bones"])
            for bname, keys in clip["bones"].items():
                times = np.array([k["time"] for k in keys])
                np.testing.assert_allclose(np.diff(times), 1.0 / 24.0)
                np.testing.assert_allclose(keys[0]["euler"], keys[-1]["euler"], atol=1e-8)
                np.testing.assert_allclose(keys[0]["offset"], keys[-1]["offset"], atol=1e-8)
                np.testing.assert_allclose(keys[0]["scale"], keys[-1]["scale"], atol=1e-8)

    def test_sister_veil_staff_prayer_book_and_crosses(self):
        self.assertGreater((self.parts["Veil"] > 0).sum(), 600)
        self.assertGreater((self.parts["Weapon_R"] > 0).sum(), 250)
        self.assertGreater((self.parts["Offhand_L"] > 0).sum(), 200)
        # 聖杖の青い聖石と、修道服・祈祷書・ベールの金色十字架が入っていること
        gold_ids = [INDEX["gold_d"], INDEX["gold_m"], INDEX["gold_l"]]
        holy_ids = [INDEX["holy_d"], INDEX["holy_m"], INDEX["holy_l"]]
        self.assertGreater(np.isin(self.parts["Weapon_R"], holy_ids).sum(), 20)
        self.assertGreater(np.isin(self.parts["Pelvis"], gold_ids).sum(), 80)
        self.assertGreater(np.isin(self.parts["Offhand_L"], gold_ids).sum(), 30)

    def test_heal_cast_skyward_staff_raise_fk(self):
        # HealCast の発動ピーク (f26) で聖杖が天高く掲げられていること
        axis = np.array([0.0, 0.0, 1.0])
        _, wrot = evaluate_fk(self.bones, self.clips["HealCast"], 26)
        sdir = quat_rotate(wrot["Weapon_R"], axis)
        self.assertGreater(sdir[2], 0.65, f"聖杖が天へ掲げられていません: {sdir}")
        self.assertLess(sdir[1], 0.25, f"聖杖が後ろへ倒れすぎています: {sdir}")


if __name__ == "__main__":
    unittest.main()
