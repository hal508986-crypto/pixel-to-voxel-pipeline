import unittest

import numpy as np

from scripts.dragon_rig import INDEX, build_clips, load_skeleton
from scripts.dragon_rig96 import build_parts96, rigid_batches
from scripts.procedural_dragon import build_dragon
from scripts.procedural_statues import _largest_component


class DragonRig96Test(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.bones = load_skeleton()
        cls.colors, cls.owners = build_parts96(cls.bones)

    def test_exactly_preserves_the_static_shape_and_palette_at_96_vox_per_tile(self):
        self.assertEqual(self.colors.shape[:2], (192, 192))
        self.assertEqual(self.colors.dtype, np.uint8)
        np.testing.assert_array_equal(self.colors, build_dragon(INDEX))
        np.testing.assert_array_equal(self.owners != 0, self.colors != 0)

    def test_every_bone_part_is_connected_and_near_its_parent(self):
        names = {b["name"]: i for i, b in enumerate(self.bones)}
        for i, bone in enumerate(self.bones[1:], 1):
            part = self.owners == i
            with self.subTest(bone=bone["name"]):
                self.assertGreater(part.sum(), 8)
                self.assertEqual(_largest_component(part).sum(), part.sum())
                if bone["parent"] != "Root":
                    parent = self.owners == names[bone["parent"]]
                    for axis in range(3):
                        a, b = [np.moveaxis(v, axis, 0) for v in (part, parent)]
                        if (a[:-1] & b[1:]).any() or (a[1:] & b[:-1]).any():
                            break
                    else:
                        self.fail("親パーツに面で接していません")
        tongue = np.isin(self.colors, [INDEX["tongue_d"], INDEX["tongue_l"]])
        self.assertTrue(tongue.any())
        self.assertTrue((self.owners[tongue] == names["Jaw"]).all())

    def test_front_lower_lip_moves_with_the_jaw(self):
        scales = [INDEX[f"scale_{tone}"] for tone in ("d", "m", "l", "h")]
        lip = np.isin(self.colors[:, 18:25, 81:86], scales)
        self.assertGreater(lip.sum(), 40)
        jaw = next(i for i, bone in enumerate(self.bones) if bone["name"] == "Jaw")
        self.assertTrue((self.owners[:, 18:25, 81:86][lip] == jaw).all())

    def test_large_bone_is_split_into_u16_batches_without_losing_triangles(self):
        tris = np.arange(72000, dtype=np.uint32).reshape(-1, 3)
        joint = np.ones(72000, dtype=np.uint16)
        joint[:600] = 2
        chunks = list(rigid_batches(tris, joint))
        self.assertGreater(len(chunks), 2)
        np.testing.assert_array_equal(np.sort(np.concatenate([v[i].ravel() for v, i in chunks])),
                                      np.arange(72000))
        for vertices, indices in chunks:
            self.assertLessEqual(len(vertices), 65535)
            self.assertEqual(indices.dtype, np.uint16)
            self.assertEqual(len(np.unique(joint[vertices])), 1)

    def test_refuses_a_triangle_across_two_bones(self):
        with self.assertRaises(ValueError):
            list(rigid_batches(np.array([[0, 1, 2]]), np.array([1, 2, 1])))

    def test_reused_clips_and_loop_ends(self):
        clips = build_clips(self.bones)
        self.assertEqual(list(clips), ["Idle", "Walk", "Bite", "WingFlap", "TailSwing", "Roar", "Breath"])
        self.assertEqual({name for name, clip in clips.items() if clip["loop"]},
                         {"Idle", "Walk", "WingFlap"})
        for clip in clips.values():
            for keys in clip["bones"].values():
                with self.subTest(duration=clip["duration"]):
                    self.assertEqual(keys[0]["time"], 0)
                    self.assertEqual(keys[-1]["time"], clip["duration"])
                    np.testing.assert_allclose(keys[0]["euler"], keys[-1]["euler"], atol=1e-8)
                    np.testing.assert_allclose(keys[0].get("offset", [0, 0, 0]),
                                               keys[-1].get("offset", [0, 0, 0]), atol=1e-8)

    def test_breath_clip_charges_opens_jaw_and_sweeps_head(self):
        breath = build_clips(self.bones)["Breath"]
        self.assertAlmostEqual(breath["duration"], 3.75)
        self.assertFalse(breath["loop"])
        jaw = [k["euler"][0] for k in breath["bones"]["Jaw"]]
        neck_yaw = [k["euler"][2] for k in breath["bones"]["Neck_1"]]
        head_pitch = [k["euler"][0] for k in breath["bones"]["Head"]]
        self.assertLess(min(head_pitch[:22]), -8.0)    # チャージで後ろ上へ引く
        self.assertGreater(max(jaw[23:66]), 32.0)      # 放射中は大きく開口
        self.assertLess(min(neck_yaw[25:50]), -10.0)   # 左薙ぎ払い
        self.assertGreater(max(neck_yaw[45:65]), 10.0) # 右薙ぎ払い


if __name__ == "__main__":
    unittest.main()
