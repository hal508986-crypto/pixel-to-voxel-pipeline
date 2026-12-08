import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np

from scripts.procedural_slime import INDEX, build_slime
from scripts.procedural_statues import _largest_component
from scripts.slime_rig import build_clips, build_parts, load_skeleton, spit_vfx


class SlimeRigTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.bones = load_skeleton()
        cls.parts = build_parts(cls.bones)
        cls.clips = build_clips()

    def test_every_voxel_has_one_owner_and_each_layer_contacts_its_parent(self):
        self.assertEqual(list(self.parts), ["Base", "MidBody", "Head", "TopDrop"])
        self.assertEqual(self.bones[0]["name"], "Root")
        self.assertIsNone(self.bones[0]["parent"])
        self.assertTrue((np.count_nonzero(list(self.parts.values()), axis=0) <= 1).all())
        np.testing.assert_array_equal(np.maximum.reduce(list(self.parts.values())), build_slime(INDEX))
        for bone in self.bones[1:]:
            part = self.parts[bone["name"]] != 0
            with self.subTest(bone=bone["name"]):
                self.assertGreater(part.sum(), 20)
                np.testing.assert_array_equal(_largest_component(part), part)
                if bone["parent"] == "Root":
                    self.assertTrue(part[:, :, 0].any())
                    continue
                parent = self.parts[bone["parent"]] != 0
                contact = 0
                for axis in range(3):
                    a, b = [np.moveaxis(grid, axis, 0) for grid in (part, parent)]
                    contact += np.count_nonzero(a[:-1] & b[1:]) + np.count_nonzero(b[:-1] & a[1:])
                self.assertGreater(contact, 20)
                self.assertLess(np.argwhere(part)[:, 2].min() + 1, np.argwhere(parent)[:, 2].max())

    def test_face_voxels_move_together(self):
        for color in ("eye_white", "eye_pupil", "eye_glint", "mouth", "tongue"):
            self.assertIn(INDEX[color], self.parts["Head"])
            self.assertTrue(all(INDEX[color] not in part for name, part in self.parts.items()
                                if name != "Head"))

    def test_clips_are_sampled_at_24_fps_with_matching_ends(self):
        self.assertEqual(list(self.clips), ["Idle", "Hop", "Tackle", "Spit"])
        self.assertEqual({name for name, clip in self.clips.items() if clip["loop"]}, {"Idle", "Hop"})
        for name, clip in self.clips.items():
            for bone, keys in clip["bones"].items():
                with self.subTest(clip=name, bone=bone):
                    np.testing.assert_allclose([key["time"] for key in keys],
                                               np.arange(len(keys)) / 24, atol=1e-9)
                    self.assertEqual(keys[-1]["time"], clip["duration"])
                    for channel in ("euler", "offset", "scale"):
                        np.testing.assert_allclose(keys[0][channel], keys[-1][channel], atol=1e-9)

    def test_idle_hop_and_tackle_have_distinct_motion(self):
        idle, hop, tackle = (self.clips[name]["bones"] for name in ("Idle", "Hop", "Tackle"))
        self.assertGreater(np.ptp([k["euler"][1] for k in idle["TopDrop"]]), 10)
        jump = [k["offset"][2] for k in hop["Root"]]
        apex = np.argmax(jump)
        self.assertGreater(jump[apex], 15)
        squeeze = [k["scale"][2] for k in hop["Base"]]
        self.assertLess(min(squeeze[:apex]), 0.8)
        self.assertLess(min(squeeze[apex:]), 0.8)
        self.assertGreater(squeeze[apex], 1.05)
        travel = [k["offset"][1] for k in tackle["Root"]]
        self.assertLess(np.argmax(travel), np.argmin(travel))
        self.assertGreater(max(travel), 3)
        self.assertLess(min(travel), -14)

    def test_spit_vfx_brackets_the_forward_motion(self):
        vfx = spit_vfx()
        clip = self.clips[vfx["clip"]]
        self.assertIn(vfx["bone"], clip["bones"])
        self.assertGreaterEqual(clip["duration"], 2.75)
        self.assertLessEqual(clip["duration"], 3.25)
        self.assertLess(0, vfx["charge_end"])
        self.assertLess(vfx["charge_end"], vfx["spray_end"])
        self.assertLess(vfx["spray_end"], clip["duration"])
        self.assertGreater(vfx["aim"][2], vfx["origin"][2])
        charge, spray = [round(vfx[key] * 24) for key in ("charge_end", "spray_end")]
        push = [key["offset"][1] for key in clip["bones"][vfx["bone"]]]
        self.assertGreater(max(push[:charge]), 1)
        self.assertLess(min(push[charge:spray]), -3)
        self.assertEqual(push[-1], 0)

    def test_scene_binds_vfx_and_tracks_the_non_looping_clips(self):
        from scripts.build_slime import build_scene

        with TemporaryDirectory() as work:
            out = Path(work)
            glb = out / "glb" / "slime.glb"
            glb.parent.mkdir()
            glb.write_bytes(b"glTF-demo")
            scene = out / "scene"
            build_scene(scene, self.clips)
            unit, = json.loads((scene / "layout.json").read_text(encoding="utf-8"))["units"]
            self.assertEqual((scene / unit["glb"]).resolve(), glb)
            self.assertEqual(unit["vfx"], spit_vfx())
            self.assertEqual(unit["play_once"], ["Tackle", "Spit"])
            html = (scene / "viewer.html").read_text(encoding="utf-8")
            self.assertIn("r.playOnce.has(r.activeName)", html)
            self.assertIn("Math.min(dur, r.clipTime + dt)", html)
            self.assertIn("runner.playOnce = new Set(u.play_once)", html)
