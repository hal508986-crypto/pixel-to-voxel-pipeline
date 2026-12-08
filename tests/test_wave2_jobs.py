import json
import unittest
from pathlib import Path

import numpy as np

from scripts.humanoid_rig3h import build_clips_from_config, evaluate_fk, quat_rotate, verify_rig_parts
from scripts.procedural_axe_warrior import INDEX as AXE_INDEX, build_axe_warrior, build_axe_warrior_parts
from scripts.procedural_spearman import INDEX as SPEAR_INDEX, build_spearman, build_spearman_parts
from scripts.procedural_statues import _largest_component
from scripts.procedural_thief import INDEX as THIEF_INDEX, build_thief, build_thief_parts


CONFIG = Path(__file__).resolve().parents[1] / "configs"


def _load_job(prefix):
    skel = json.loads((CONFIG / f"{prefix}_skeleton.json").read_text(encoding="utf-8"))
    anim = json.loads((CONFIG / f"{prefix}_animations.json").read_text(encoding="utf-8"))
    return skel["bones"], build_clips_from_config(anim)


class Wave2JobsTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.jobs = {
            "spearman": (*_load_job("spearman"), build_spearman_parts(SPEAR_INDEX), build_spearman(SPEAR_INDEX), SPEAR_INDEX),
            "axe_warrior": (*_load_job("axe_warrior"), build_axe_warrior_parts(AXE_INDEX), build_axe_warrior(AXE_INDEX), AXE_INDEX),
            "thief": (*_load_job("thief"), build_thief_parts(THIEF_INDEX), build_thief(THIEF_INDEX), THIEF_INDEX),
        }

    def test_all_three_wave2_jobs_grounded_connected_and_rig_valid(self):
        hidden_in_idle = {
            "spearman": set(),
            "axe_warrior": {"Weapon_R"},
            "thief": {"Weapon_R", "Offhand_L"},
        }
        for name, (bones, clips, parts, grid, _) in self.jobs.items():
            with self.subTest(job=name):
                verify_rig_parts(parts, bones)
                occ_z = np.flatnonzero(grid.any(axis=(0, 1)))
                self.assertEqual(int(occ_z[0]), 0)
                z0 = grid[:, :, 0] > 0
                self.assertGreater(np.count_nonzero(z0[:48, :]), 25)
                self.assertGreater(np.count_nonzero(z0[48:, :]), 25)
                body = np.zeros_like(grid, dtype=bool)
                for pname, g in parts.items():
                    if pname not in hidden_in_idle[name]:
                        body |= g > 0
                self.assertEqual(_largest_component(body).sum(), body.sum())
                valid_bones = {b["name"] for b in bones}
                for cname, clip in clips.items():
                    self.assertTrue(clip["bones"].keys() <= valid_bones)
                    self.assertIn("Foot_L", clip["bones"])
                    self.assertIn("Foot_R", clip["bones"])
                    for bname, keys in clip["bones"].items():
                        times = np.array([k["time"] for k in keys])
                        np.testing.assert_allclose(np.diff(times), 1.0 / 24.0)
                        np.testing.assert_allclose(keys[0]["euler"], keys[-1]["euler"], atol=1e-8)
                        np.testing.assert_allclose(keys[0]["offset"], keys[-1]["offset"], atol=1e-8)
                        np.testing.assert_allclose(keys[0]["scale"], keys[-1]["scale"], atol=1e-8)

    def test_spearman_details_and_horizontal_thrust_fk(self):
        bones, clips, parts, _, _ = self.jobs["spearman"]
        self.assertGreater((parts["Headband"] > 0).sum(), 200)
        self.assertGreater((parts["Weapon_R"] > 0).sum(), 450)
        # SpearThrust ピークで槍先が前方水平 (-Y) へ真っ直ぐ突き出ている
        axis = np.array([0.0, -0.22, 0.975])
        axis /= np.linalg.norm(axis)
        _, wrot = evaluate_fk(bones, clips["SpearThrust"], 17)
        sdir = quat_rotate(wrot["Weapon_R"], axis)
        self.assertLess(sdir[1], -0.75, f"長槍の突きが前方水平になっていません: {sdir}")

    def test_axe_warrior_details_draw_switch_and_cleave_fk(self):
        bones, clips, parts, _, _ = self.jobs["axe_warrior"]
        self.assertGreater((parts["Axe_Back"] > 0).sum(), 400)
        self.assertGreater((parts["Weapon_R"] > 0).sum(), 500)
        # Idle は背負い斧、AxeCleave ピークで右手抜斧（瞬間切替）
        self.assertLess(clips["Idle"]["bones"]["Weapon_R"][0]["scale"][0], 0.01)
        self.assertGreater(clips["Idle"]["bones"]["Axe_Back"][0]["scale"][0], 0.99)
        self.assertGreater(clips["AxeCleave"]["bones"]["Weapon_R"][22]["scale"][0], 0.99)
        self.assertLess(clips["AxeCleave"]["bones"]["Axe_Back"][22]["scale"][0], 0.01)
        # AxeCleave ピークで戦斧が前方へ振り下ろされている
        axis = np.array([0.0, -0.26, 0.966])
        axis /= np.linalg.norm(axis)
        _, wrot = evaluate_fk(bones, clips["AxeCleave"], 22)
        adir = quat_rotate(wrot["Weapon_R"], axis)
        self.assertLess(adir[1], -0.50, f"戦斧の振り下ろしが前方を向いていません: {adir}")

    def test_thief_details_dual_dagger_switch_and_backstab_fk(self):
        bones, clips, parts, _, _ = self.jobs["thief"]
        self.assertGreater((parts["Cape"] > 0).sum(), 800)
        self.assertGreater((parts["Scabbard"] > 0).sum(), 120)
        self.assertGreater((parts["Weapon_R"] > 0).sum(), 140)
        self.assertGreater((parts["Offhand_L"] > 0).sum(), 140)
        # Idle は納刀、Backstab/TwinSlash で双短剣へ瞬間切替
        self.assertLess(clips["Idle"]["bones"]["Weapon_R"][0]["scale"][0], 0.01)
        self.assertLess(clips["Idle"]["bones"]["Offhand_L"][0]["scale"][0], 0.01)
        self.assertGreater(clips["Idle"]["bones"]["Hilt_Sheathed"][0]["scale"][0], 0.99)
        self.assertGreater(clips["Backstab"]["bones"]["Weapon_R"][16]["scale"][0], 0.99)
        self.assertGreater(clips["Backstab"]["bones"]["Offhand_L"][16]["scale"][0], 0.99)
        self.assertLess(clips["Backstab"]["bones"]["Hilt_Sheathed"][16]["scale"][0], 0.01)
        # Backstab ピークで左右双短剣が前方 (-Y) へ突き出ている
        _, wrot = evaluate_fk(bones, clips["Backstab"], 16)
        r_ax = np.array([0.0, -0.34, 0.94]); r_ax /= np.linalg.norm(r_ax)
        l_ax = np.array([0.0, -0.45, 0.89]); l_ax /= np.linalg.norm(l_ax)
        self.assertLess(quat_rotate(wrot["Weapon_R"], r_ax)[1], -0.60)
        self.assertLess(quat_rotate(wrot["Offhand_L"], l_ax)[1], -0.60)


if __name__ == "__main__":
    unittest.main()
