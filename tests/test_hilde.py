import json
import unittest
from pathlib import Path

import numpy as np

from scripts.humanoid_rig3h import build_clips_from_config, evaluate_fk, quat_rotate, verify_rig_parts
from scripts.procedural_hilde import INDEX, build_hilde, build_hilde_parts
from scripts.procedural_statues import _largest_component


CONFIG = Path(__file__).resolve().parents[1] / "configs"


class HildeTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        skel = json.loads((CONFIG / "hilde_skeleton.json").read_text(encoding="utf-8"))
        anim = json.loads((CONFIG / "hilde_animations.json").read_text(encoding="utf-8"))
        cls.bones = skel["bones"]
        cls.clips = build_clips_from_config(anim)
        cls.parts = build_hilde_parts(INDEX)
        cls.grid = build_hilde(INDEX)

    def test_hilde_grounded_connected_and_rig_valid(self):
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

    def test_hilde_cloak_azure_streak_and_broadsword_details(self):
        azure_ids = [INDEX["azure_d"], INDEX["azure_m"], INDEX["azure_l"]]
        silver_ids = [INDEX["silver_s"], INDEX["silver_d"], INDEX["silver_m"], INDEX["silver_l"]]
        # 旅マント（Cloak）と銀ブロードソード（Weapon_R）
        self.assertGreater((self.parts["Cloak"] > 0).sum(), 2000)
        self.assertGreater((self.parts["Weapon_R"] > 0).sum(), 600)
        self.assertGreater(np.isin(self.parts["Weapon_R"], silver_ids).sum(), 250)
        self.assertGreater(np.isin(self.parts["Weapon_R"], azure_ids).sum(), 20)
        # 銀髪ボブの水色インナーメッシュ＆喉元の蒼宝玉ブローチ
        self.assertGreater(np.isin(self.parts["Head"], azure_ids).sum(), 40)
        self.assertGreater(np.isin(self.parts["Spine"], azure_ids).sum(), 15)

    def test_blade_cleave_forward_slash_fk(self):
        # BladeCleave の斬り抜きピーク (f25) でブロードソードが前方 (-Y) へ斬り抜けていること
        axis = np.array([0.0, -0.24, 0.971])
        axis /= np.linalg.norm(axis)
        _, wrot = evaluate_fk(self.bones, self.clips["BladeCleave"], 25)
        bdir = quat_rotate(wrot["Weapon_R"], axis)
        self.assertLess(bdir[1], -0.45, f"ブロードソードの斬り抜きが前方 (-Y) を向いていません: {bdir}")


if __name__ == "__main__":
    unittest.main()
