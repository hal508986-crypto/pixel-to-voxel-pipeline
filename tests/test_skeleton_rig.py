import unittest

import numpy as np

from scripts.procedural_skeleton import INDEX
from scripts.procedural_statues import _largest_component
from scripts.skeleton_rig import build_clips, build_parts, curse_vfx, load_skeleton


class SkeletonRigTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.bones = load_skeleton()
        cls.parts = build_parts(cls.bones)
        cls.clips = build_clips()

    def test_hierarchy_and_17_bones(self):
        parents = {b["name"]: b["parent"] for b in self.bones}
        self.assertEqual(len(parents), 17)
        self.assertIsNone(parents["Root"])
        for chain in (
            "Root Pelvis Spine Head Jaw",
            "Spine UpperArm_L Forearm_L Shield_L",
            "Spine UpperArm_R Forearm_R Weapon_R",
            "Pelvis Thigh_L Shin_L Foot_L",
            "Pelvis Thigh_R Shin_R Foot_R",
        ):
            for parent, child in zip(chain.split(), chain.split()[1:]):
                self.assertEqual(parents[child], parent)

    def test_parts_are_disjoint_connected_and_touch_parent(self):
        self.assertEqual(set(self.parts), {b["name"] for b in self.bones} - {"Root"})
        union = np.zeros_like(next(iter(self.parts.values())), dtype=bool)
        for bone in self.bones[1:]:
            name, parent = bone["name"], bone["parent"]
            mask = self.parts[name] > 0
            with self.subTest(part=name):
                self.assertGreater(mask.sum(), 20)
                self.assertFalse((mask & union).any(), "別パーツと重複しています")
                self.assertEqual(_largest_component(mask).sum(), mask.sum(), "パーツが分断しています")
                union |= mask
                if parent in self.parts:
                    pmask = self.parts[parent] > 0
                    contacts = 0
                    for axis in range(3):
                        a = np.moveaxis(mask, axis, 0)
                        b = np.moveaxis(pmask, axis, 0)
                        contacts += np.count_nonzero(a[1:] & b[:-1]) + np.count_nonzero(a[:-1] & b[1:])
                    self.assertGreater(contacts, 2, f"{name} が親 {parent} と面接触していません")
        self.assertEqual(_largest_component(union).sum(), union.sum())

    def test_five_clips_24fps_and_loop_ends(self):
        self.assertEqual(list(self.clips), ["Idle", "Walk", "Slash", "Guard", "Curse"])
        self.assertEqual({k for k, c in self.clips.items() if c["loop"]}, {"Idle", "Walk"})
        valid_bones = {b["name"] for b in self.bones}
        for name, clip in self.clips.items():
            self.assertTrue(clip["bones"].keys() <= valid_bones)
            for bone, keys in clip["bones"].items():
                with self.subTest(clip=name, bone=bone):
                    times = np.array([k["time"] for k in keys])
                    self.assertAlmostEqual(times[0], 0.0)
                    self.assertAlmostEqual(times[-1], clip["duration"])
                    np.testing.assert_allclose(np.diff(times), 1.0 / 24.0)
                    np.testing.assert_allclose(keys[0]["euler"], keys[-1]["euler"], atol=1e-8)
                    np.testing.assert_allclose(keys[0]["offset"], keys[-1]["offset"], atol=1e-8)

    def test_slash_swings_right_arm_and_curse_opens_jaw_with_vfx(self):
        slash = self.clips["Slash"]["bones"]
        arm_x = [k["euler"][0] for k in slash["UpperArm_R"]]
        # 振り上げ（-X）から振り下ろし（+X方向へ大きく戻る）がある
        self.assertLess(min(arm_x), -75.0)
        self.assertGreater(max(arm_x) - min(arm_x), 110.0)

        curse = self.clips["Curse"]["bones"]
        jaw_x = [k["euler"][0] for k in curse["Jaw"]]
        self.assertGreater(max(jaw_x), 24.0)

        vfx = curse_vfx()
        self.assertEqual(vfx["clip"], "Curse")
        self.assertEqual(vfx["preset"], "dark")
        self.assertEqual(vfx["bone"], "Head")
        self.assertLess(vfx["charge_end"], vfx["spray_end"])
        self.assertLess(vfx["spray_end"], self.clips["Curse"]["duration"])


if __name__ == "__main__":
    unittest.main()
