import unittest

import numpy as np

from scripts.dragon_rig import INDEX, build_parts, build_clips, load_skeleton
from scripts.procedural_statues import _largest_component


class DragonRigTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.bones = load_skeleton()
        cls.parts, cls.tile_vox = build_parts(cls.bones)
        cls.clips = build_clips(cls.bones)

    def test_hierarchy_includes_each_articulation(self):
        parents = {bone["name"]: bone["parent"] for bone in self.bones}
        self.assertEqual(len(parents), 30)
        self.assertIsNone(parents["Root"])
        for chain in (
            "Root Pelvis Spine Neck_1 Neck_2 Neck_3 Head Jaw",
            "Pelvis Tail_1 Tail_2 Tail_3 Tail_4",
            "Spine WingArm_L WingForearm_L WingFingers_L",
            "Spine WingArm_R WingForearm_R WingFingers_R",
            "Spine UpperArm_L Forearm_L Hand_L",
            "Spine UpperArm_R Forearm_R Hand_R",
            "Pelvis Thigh_L Shin_L Foot_L",
            "Pelvis Thigh_R Shin_R Foot_R",
        ):
            for parent, child in zip(chain.split(), chain.split()[1:]):
                self.assertEqual(parents[child], parent)

    def test_geometry_is_connected_disjoint_and_joined_at_parent_seams(self):
        self.assertEqual(set(self.parts), {bone["name"] for bone in self.bones} - {"Root"})
        union = np.zeros_like(self.parts["Pelvis"], dtype=bool)
        self.assertEqual(union.shape[:2], (self.tile_vox * 2,) * 2)
        for bone in self.bones[1:]:
            name, parent = bone["name"], bone["parent"]
            with self.subTest(part=name):
                mask = self.parts[name] > 0
                self.assertGreater(mask.sum(), 8)
                self.assertFalse((mask & union).any())
                self.assertEqual(_largest_component(mask).sum(), mask.sum())
                union |= mask
                if parent in self.parts:
                    parent_mask = self.parts[parent] > 0
                    contacts = 0
                    for axis in range(3):
                        a = np.moveaxis(mask, axis, 0)
                        b = np.moveaxis(parent_mask, axis, 0)
                        contacts += np.count_nonzero(a[1:] & b[:-1]) + np.count_nonzero(a[:-1] & b[1:])
                    self.assertGreater(contacts, 2)
        for paw in ("Hand_L", "Hand_R", "Foot_L", "Foot_R"):
            self.assertGreater(np.count_nonzero(self.parts[paw][:, :, 0]), 2)
        self.assertEqual(_largest_component(union).sum(), union.sum())

    def test_clips_have_ordered_24fps_keys_and_return_to_the_start(self):
        self.assertEqual(list(self.clips)[:5], ["Idle", "Walk", "Bite", "WingFlap", "TailSwing"])
        names = {bone["name"] for bone in self.bones}
        for name, clip in self.clips.items():
            self.assertEqual(clip["loop"], name in ("Idle", "Walk", "WingFlap"))
            self.assertTrue(clip["bones"].keys() <= names)
            for bone, keys in clip["bones"].items():
                with self.subTest(clip=name, bone=bone):
                    times = np.array([key["time"] for key in keys])
                    self.assertAlmostEqual(times[0], 0)
                    self.assertAlmostEqual(times[-1], clip["duration"])
                    np.testing.assert_allclose(np.diff(times), 1 / 24)
                    for key in keys:
                        self.assertTrue(np.isfinite(key["euler"]).all())
                    np.testing.assert_allclose(keys[0]["euler"], keys[-1]["euler"], atol=1e-8)
                    np.testing.assert_allclose(keys[0].get("offset", [0, 0, 0]),
                                               keys[-1].get("offset", [0, 0, 0]), atol=1e-8)

    def test_attack_articulates_the_jaw_and_tail_in_sequence(self):
        jaw = self.clips["Bite"]["bones"]["Jaw"]
        self.assertGreater(max(key["euler"][0] for key in jaw), 20)
        tail = self.clips["TailSwing"]["bones"]
        peaks = [np.argmax([abs(key["euler"][2]) for key in tail[f"Tail_{i}"]])
                 for i in range(1, 5)]
        self.assertEqual(peaks, sorted(set(peaks)))
        bite = self.clips["Bite"]
        nose = np.array([87, 9, 98]) - self.pivot("Head")
        wait, strike = [self.pose(bite, fraction)["Head"] for fraction in (0.20, 0.40)]
        self.assertGreater((wait[0] + wait[1] @ nose)[1] - (strike[0] + strike[1] @ nose)[1], 20)

    def test_tongue_moves_with_the_lower_jaw_only(self):
        tongue = [INDEX["tongue_d"], INDEX["tongue_l"]]
        self.assertGreater(np.isin(self.parts["Jaw"], tongue).sum(), 5)
        for name, part in self.parts.items():
            if name != "Jaw":
                self.assertFalse(np.isin(part, tongue).any(), name)

    def test_walk_lifts_diagonals_and_tail_strike_extends_outward(self):
        walk = self.clips["Walk"]
        for fraction, lifted, grounded in (
            (0.25, ("Hand_L", "Foot_R"), ("Hand_R", "Foot_L")),
            (0.75, ("Hand_R", "Foot_L"), ("Hand_L", "Foot_R")),
        ):
            active = self.pose(walk, fraction)
            for name in lifted:
                self.assertGreater(active[name][0][2], self.pivot(name)[2] + 8)
            for name in grounded:
                self.assertAlmostEqual(active[name][0][2], self.pivot(name)[2], delta=1)
        point, rotation = self.pose(self.clips["TailSwing"], 0.55)["Tail_4"]
        tip = point + rotation @ (np.array([160, 106, 40]) - self.pivot("Tail_4"))
        self.assertGreater(tip[0], 189)

    def pivot(self, name):
        return np.array(next(b["pivot"] for b in self.bones if b["name"] == name))

    def pose(self, clip, fraction):
        pose = {}
        ix = round(clip["duration"] * fraction * 24)
        for bone in self.bones:
            name, parent = bone["name"], bone["parent"]
            keys = clip["bones"].get(name)
            key = keys[ix] if keys else {}
            cx, cy, cz = np.cos(angle := np.radians(key.get("euler", [0, 0, 0])))
            sx, sy, sz = np.sin(angle)
            rx = np.array([[1, 0, 0], [0, cx, -sx], [0, sx, cx]])
            ry = np.array([[cy, 0, sy], [0, 1, 0], [-sy, 0, cy]])
            rz = np.array([[cz, -sz, 0], [sz, cz, 0], [0, 0, 1]])
            rotation = rz @ ry @ rx
            loc = np.array(bone["pivot"]) + key.get("offset", [0, 0, 0])
            if parent:
                p, r = pose[parent]
                loc, rotation = p + r @ (loc - self.pivot(parent)), r @ rotation
            pose[name] = loc, rotation
        return pose


if __name__ == "__main__":
    unittest.main()
