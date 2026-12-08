import unittest

import numpy as np

from scripts.procedural_skeleton import INDEX, PALETTE, TILE_VOX, build_skeleton, build_skeleton_parts
from scripts.procedural_statues import _largest_component


class ProceduralSkeletonTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.parts = build_skeleton_parts(INDEX)
        cls.grid = build_skeleton(INDEX)

    def test_dimensions_grounded_and_single_connected_body(self):
        self.assertEqual(TILE_VOX, 48)
        self.assertEqual(self.grid.dtype, np.uint8)
        self.assertEqual(self.grid.shape[:2], (64, 64))
        self.assertGreaterEqual(self.grid.shape[2], 66)
        self.assertLessEqual(self.grid.shape[2], 78)
        # 両足が z=0 にしっかり接地している
        feet_z0 = self.grid[:, :, 0] > 0
        self.assertGreater(np.count_nonzero(feet_z0[:32, :]), 12)
        self.assertGreater(np.count_nonzero(feet_z0[32:, :]), 12)
        # 全体として1つの連結成分
        filled = self.grid > 0
        self.assertEqual(_largest_component(filled).sum(), filled.sum())

    def test_palette_shading_and_key_features(self):
        used = set(np.unique(self.grid)) - {0}
        self.assertGreaterEqual(len(used), 14)
        # 骨は 4 階調以上
        bone_slots = {INDEX[k] for k in ("bone_d", "bone_m", "bone_l", "bone_h")}
        self.assertTrue(bone_slots <= used)
        # 古鉄・深紅布・魂火/瞳の色が使われている
        for key in ("iron_d", "iron_m", "iron_l", "cloth_d", "cloth_m", "cloth_l", "soul_m", "soul_l", "eye_dark"):
            self.assertIn(INDEX[key], used, f"Missing palette key: {key}")

    def test_ribcage_has_hollow_gaps_and_soul_core(self):
        spine = self.parts["Spine"]
        soul = np.isin(spine, [INDEX["soul_d"], INDEX["soul_m"], INDEX["soul_l"]])
        self.assertGreater(soul.sum(), 10)
        # 胸郭の中段（z=39..47）には肋骨の隙間（空洞）があり、中実の箱ではない
        chest_slice = spine[25:39, 25:37, 39:47]
        fill_ratio = np.count_nonzero(chest_slice) / chest_slice.size
        self.assertGreater(fill_ratio, 0.20)
        self.assertLess(fill_ratio, 0.72)

    def test_skull_has_eye_sockets_and_glowing_eyes(self):
        head = self.parts["Head"]
        sockets = head == INDEX["eye_dark"]
        glow = np.isin(head, [INDEX["soul_m"], INDEX["soul_l"]])
        self.assertGreater(sockets.sum(), 20)
        self.assertGreaterEqual(glow.sum(), 4)
        # 左右対称に眼窩がある
        self.assertGreater(np.count_nonzero(sockets[:32, :, :]), 8)
        self.assertGreater(np.count_nonzero(sockets[32:, :, :]), 8)

    def test_weapon_and_shield_occupy_opposite_sides(self):
        weapon = self.parts["Weapon_R"] > 0
        shield = self.parts["Shield_L"] > 0
        self.assertGreater(weapon.sum(), 120)
        self.assertGreater(shield.sum(), 200)
        # 右手剣は x < 32 側、左手盾は x > 32 側
        wx = np.nonzero(weapon)[0].mean()
        sx = np.nonzero(shield)[0].mean()
        self.assertLess(wx, 24.0)
        self.assertGreater(sx, 40.0)


if __name__ == "__main__":
    unittest.main()
