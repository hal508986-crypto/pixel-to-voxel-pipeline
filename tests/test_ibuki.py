import json
import unittest
from pathlib import Path

import numpy as np

from scripts.humanoid_rig3h import build_clips_from_config, evaluate_fk, quat_rotate, verify_rig_parts
from scripts.procedural_ibuki import INDEX, build_ibuki, build_ibuki_parts
from scripts.procedural_statues import _largest_component


CONFIG = Path(__file__).resolve().parents[1] / "configs"


class IbukiTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        skel = json.loads((CONFIG / "ibuki_skeleton.json").read_text(encoding="utf-8"))
        anim = json.loads((CONFIG / "ibuki_animations.json").read_text(encoding="utf-8"))
        cls.bones = skel["bones"]
        cls.clips = build_clips_from_config(anim)
        cls.parts = build_ibuki_parts(INDEX)
        cls.grid = build_ibuki(INDEX)

    def test_ibuki_grounded_connected_and_rig_valid(self):
        verify_rig_parts(self.parts, self.bones)
        occ_z = np.flatnonzero(self.grid.any(axis=(0, 1)))
        self.assertEqual(int(occ_z[0]), 0)
        # 双鬼角が z >= 112 まで届いていること
        self.assertGreaterEqual(int(occ_z[-1]), 112)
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

    def test_ibuki_horns_inner_crimson_hair_and_benitsuki_axe(self):
        crimson_ids = [INDEX["crimson_s"], INDEX["crimson_d"], INDEX["crimson_m"], INDEX["crimson_l"]]
        gold_ids = [INDEX["gold_d"], INDEX["gold_m"], INDEX["gold_l"]]
        # 漆黒＆真紅インナーロング髪（LongHair）
        self.assertGreater((self.parts["LongHair"] > 0).sum(), 1500)
        self.assertGreater(np.isin(self.parts["LongHair"], crimson_ids).sum(), 300)
        # 巨大な双刃大戦斧「紅月」（Weapon_R）に真紅の刃縁＆金装飾がしっかり入っていること
        self.assertGreater((self.parts["Weapon_R"] > 0).sum(), 1400)
        self.assertGreater(np.isin(self.parts["Weapon_R"], crimson_ids).sum(), 250)
        self.assertGreater(np.isin(self.parts["Weapon_R"], gold_ids).sum(), 150)

    def test_benitsuki_slash_forward_cleave_fk(self):
        # BenitsukiSlash の振り下ろしピーク (f25) で紅月が前方 (-Y) へ斬り抜けていること
        axis = np.array([0.0, -0.22, 0.975])
        axis /= np.linalg.norm(axis)
        _, wrot = evaluate_fk(self.bones, self.clips["BenitsukiSlash"], 25)
        adir = quat_rotate(wrot["Weapon_R"], axis)
        self.assertLess(adir[1], -0.45, f"紅月の振り下ろしが前方 (-Y) を向いていません: {adir}")


if __name__ == "__main__":
    unittest.main()
