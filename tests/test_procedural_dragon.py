import unittest

import numpy as np

from scripts.procedural_dragon import DRAGON_COLORS, build_dragon
from scripts.srpg_demon_castle_assets import COLORS


class DragonTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.colors = {name: i for i, name in enumerate(COLORS | DRAGON_COLORS, 1)}
        cls.grid = build_dragon(cls.colors)

    def mask(self, *names):
        return np.isin(self.grid, [self.colors[name] for name in names])

    def test_fits_two_tiles_and_stands_on_four_paws(self):
        self.assertEqual(self.grid.shape[:2], (192, 192))
        self.assertTrue(140 <= self.grid.shape[2] <= 192)
        self.assertEqual(self.grid.dtype, np.uint8)
        for x in (slice(32, 96), slice(96, 160)):
            for y in (slice(22, 85), slice(100, 167)):
                self.assertGreater(np.count_nonzero(self.grid[x, y, 0]), 30)

    def test_all_occupied_voxels_are_connected_to_one_paw(self):
        filled = self.grid != 0
        start = tuple(np.argwhere(filled[:, :, 0])[0]) + (0,)
        seen = np.zeros_like(filled)
        seen[start] = True
        stack = [start]
        neighbors = ((1, 0, 0), (-1, 0, 0), (0, 1, 0), (0, -1, 0), (0, 0, 1), (0, 0, -1))
        while stack:
            x, y, z = stack.pop()
            for dx, dy, dz in neighbors:
                nx, ny, nz = x + dx, y + dy, z + dz
                if (0 <= nx < 192 and 0 <= ny < 192 and 0 <= nz < filled.shape[2]
                        and filled[nx, ny, nz] and not seen[nx, ny, nz]):
                    seen[nx, ny, nz] = True
                    stack.append((nx, ny, nz))
        self.assertEqual(seen.sum(), filled.sum())

    def test_each_surface_material_has_its_own_tones(self):
        used = set(np.unique(self.grid))
        for name in ("scale", "belly", "membrane"):
            with self.subTest(material=name):
                self.assertTrue({self.colors[f"{name}_{tone}"] for tone in ("d", "m", "l")} <= used)
        self.assertTrue({self.colors[name] for name in ("eye", "mouth", "tongue_l")} <= used)
        ivory = self.mask("bone_d", "bone", "bone_l")
        self.assertGreater(ivory[:, :50, 65:105].sum(), 20)  # 牙
        self.assertGreater(ivory[:, :, :8].sum(), 20)  # 爪

    def test_wings_extend_on_both_sides_and_head_leads_the_chest(self):
        wing = np.argwhere(self.mask("membrane_d", "membrane_m", "membrane_l"))
        self.assertLess(int(wing[:, 0].min()), 25)
        self.assertGreater(int(wing[:, 0].max()), 165)
        eyes = np.argwhere(self.mask("eye"))
        self.assertGreaterEqual(len(eyes), 16)
        self.assertLess(int(eyes[:, 1].max()), 55)
        self.assertGreater(int(eyes[:, 2].min()), 85)
        self.assertTrue(self.grid[75:105, :25, 82:107].any())  # 鼻先


if __name__ == "__main__":
    unittest.main()
