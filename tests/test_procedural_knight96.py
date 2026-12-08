import unittest

import numpy as np

from scripts.procedural_knight96 import INDEX, TILE_VOX, build_knight96, build_knight96_parts
from scripts.procedural_statues import _largest_component


class ProceduralKnight96Test(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.parts = build_knight96_parts(INDEX)
        cls.grid = build_knight96(INDEX)

    def test_96vox_3head_dimensions_grounded_and_connected(self):
        self.assertEqual(TILE_VOX, 96)
        self.assertEqual(self.grid.dtype, np.uint8)
        self.assertEqual(self.grid.shape[:2], (112, 112))
        occupied_z = np.flatnonzero(self.grid.any(axis=(0, 1)))
        self.assertEqual(int(occupied_z[0]), 0)
        height = int(occupied_z[-1]) + 1
        # 3.0頭身 @ 96 vox/m → 約 140〜154 vox (1.46〜1.60 m)
        self.assertGreaterEqual(height, 138)
        self.assertLessEqual(height, 156)
        # 両ブーツが z=0 にしっかり接地
        z0 = self.grid[:, :, 0] > 0
        self.assertGreater(np.count_nonzero(z0[:56, :]), 40)
        self.assertGreater(np.count_nonzero(z0[56:, :]), 40)
        # 全体で連結成分 1
        filled = self.grid > 0
        self.assertEqual(_largest_component(filled).sum(), filled.sum())

    def test_three_head_proportion_and_rich_palette(self):
        head_z = np.flatnonzero((self.parts["Head"] > 0).any(axis=(0, 1)))
        head_h = int(head_z[-1] - head_z[0] + 1)
        total_h = int(np.flatnonzero(self.grid.any(axis=(0, 1)))[-1]) + 1
        ratio = total_h / head_h
        # 2.7〜3.4 頭身レンジ（3.0頭身目標）
        self.assertGreaterEqual(ratio, 2.7)
        self.assertLessEqual(ratio, 3.4)

        used = set(np.unique(self.grid)) - {0}
        self.assertGreaterEqual(len(used), 22)
        for key in (
            "skin_d", "skin_m", "skin_l", "blush",
            "hair_d", "hair_m", "hair_l", "hair_h",
            "eye_dark", "eye_blue", "eye_light", "eye_white",
            "armor_d", "armor_m", "armor_l", "armor_h",
            "gold_d", "gold_m", "gold_l",
            "crimson_d", "crimson_m", "crimson_l",
            "navy_d", "navy_m", "navy_l",
        ):
            self.assertIn(INDEX[key], used, f"Missing palette key: {key}")

    def test_detailed_face_eyes_and_layered_hair(self):
        head = self.parts["Head"]
        for key in ("eye_white", "eye_blue", "eye_dark", "blush"):
            mask = head == INDEX[key]
            self.assertGreater(np.count_nonzero(mask[:56, :, :]), 2, f"Right side missing {key}")
            self.assertGreater(np.count_nonzero(mask[56:, :, :]), 2, f"Left side missing {key}")
        # ポニーテールとマントが独立パーツとして十分な体積を持つ
        self.assertGreater(np.count_nonzero(self.parts["Ponytail"]), 600)
        self.assertGreater(np.count_nonzero(self.parts["Cape"]), 1200)

    def test_sword_and_shield_on_correct_hands(self):
        weapon = self.parts["Weapon_R"] > 0
        shield = self.parts["Shield_L"] > 0
        self.assertGreater(weapon.sum(), 400)
        self.assertGreater(shield.sum(), 700)
        self.assertLess(np.nonzero(weapon)[0].mean(), 42.0)
        self.assertGreater(np.nonzero(shield)[0].mean(), 70.0)


if __name__ == "__main__":
    unittest.main()
