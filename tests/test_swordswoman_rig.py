import unittest

import numpy as np

from scripts.procedural_statues import _largest_component
from scripts.swordswoman_rig import build_clips, build_parts, iai_vfx, load_skeleton


class SwordswomanRigTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.bones = load_skeleton()
        cls.parts = build_parts(cls.bones)
        cls.clips = build_clips()

    def test_20_bone_hierarchy(self):
        parents = {b["name"]: b["parent"] for b in self.bones}
        self.assertEqual(len(parents), 20)
        self.assertIsNone(parents["Root"])
        for chain in (
            "Root Pelvis Spine Head Ponytail",
            "Pelvis Scabbard Hilt_Sheathed",
            "Spine UpperArm_L Forearm_L Hand_L",
            "Spine UpperArm_R Forearm_R Hand_R Weapon_R",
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
                self.assertGreater(mask.sum(), 30)
                self.assertFalse((mask & union).any(), "他パーツと重複")
                self.assertEqual(_largest_component(mask).sum(), mask.sum(), "パーツ分断")
                union |= mask
                if parent in self.parts:
                    pmask = self.parts[parent] > 0
                    contacts = 0
                    for axis in range(3):
                        a = np.moveaxis(mask, axis, 0)
                        b = np.moveaxis(pmask, axis, 0)
                        contacts += np.count_nonzero(a[1:] & b[:-1]) + np.count_nonzero(a[:-1] & b[1:])
                    self.assertGreater(contacts, 4, f"{name} が親 {parent} と面接触していません")

    def test_clips_24fps_loop_ends_and_sheath_draw_switch(self):
        self.assertEqual(list(self.clips), ["Idle", "Walk", "IaiSlash", "Ready", "FlameSlash"])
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
                    np.testing.assert_allclose(keys[0]["scale"], keys[-1]["scale"], atol=1e-8)
        # Idle は帯刀（Weapon_R 極小、Hilt_Sheathed=1）
        idle_w = self.clips["Idle"]["bones"]["Weapon_R"][0]["scale"]
        self.assertLess(idle_w[0], 0.01)
        # IaiSlash ピーク時は抜刀（Weapon_R=1、Hilt_Sheathed 極小）
        iai = self.clips["IaiSlash"]["bones"]
        peak_i = len(iai["Weapon_R"]) // 2
        self.assertGreater(iai["Weapon_R"][peak_i]["scale"][0], 0.99)
        self.assertLess(iai["Hilt_Sheathed"][peak_i]["scale"][0], 0.01)

        vfx = iai_vfx()
        self.assertEqual(vfx["clip"], "FlameSlash")
        self.assertEqual(vfx["bone"], "Weapon_R")

    def test_easing_step_switch_and_forward_blade_orientation(self):
        from scripts.run_phase5_rig_anim import euler_xyz_to_quat

        def qmul(a, b):
            ax, ay, az, aw = a
            bx, by, bz, bw = b
            return np.array([
                aw * bx + ax * bw + ay * bz - az * by,
                aw * by - ax * bz + ay * bw + az * bx,
                aw * bz + ax * by - ay * bx + az * bw,
                aw * bw - ax * bx - ay * by - az * bz,
            ])

        def qrot(q, v):
            return qmul(qmul(q, np.array([v[0], v[1], v[2], 0.0])), np.array([-q[0], -q[1], -q[2], q[3]]))[:3]

        # IaiSlash の抜刀切替は中間スケールを経ず 1 フレームで瞬間切替
        iai_w = [k["scale"][0] for k in self.clips["IaiSlash"]["bones"]["Weapon_R"]]
        self.assertTrue(all(s < 0.01 or s > 0.99 for s in iai_w))
        # 全クリップで足首（Foot_L/R）がアニメ化されている
        for clip_name in ("Idle", "Walk", "Ready", "IaiSlash", "FlameSlash"):
            self.assertIn("Foot_L", self.clips[clip_name]["bones"])
            self.assertIn("Foot_R", self.clips[clip_name]["bones"])
        # Ready ピーク・IaiSlash 斬撃中・FlameSlash 放射中は刀身が前方 (-Y) を向いており頭部貫通しない
        blade_axis = np.array([0.0, -0.34, 0.94])
        blade_axis /= np.linalg.norm(blade_axis)
        parents = {b["name"]: b["parent"] for b in self.bones}
        for clip_name, frame in (("Ready", 18), ("IaiSlash", 14), ("FlameSlash", 24), ("FlameSlash", 38)):
            c = self.clips[clip_name]["bones"]
            wrot = {}
            for b in self.bones:
                n, p = b["name"], parents[b["name"]]
                q = np.array(euler_xyz_to_quat(*(c[n][frame]["euler"] if n in c else (0, 0, 0))))
                wrot[n] = q if p is None else qmul(wrot[p], q)
            bdir = qrot(wrot["Weapon_R"], blade_axis)
            self.assertLess(bdir[1], -0.45, f"{clip_name} f{frame} の刀身が前方を向いていません: {bdir}")


if __name__ == "__main__":
    unittest.main()
