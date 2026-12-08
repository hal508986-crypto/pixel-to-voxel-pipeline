import unittest

import numpy as np

from scripts.srpg_town_assets import TILE_VOX, build_town_assets


class TownAssetsTest(unittest.TestCase):
    def test_assets_fit_their_declared_footprints(self):
        assets = {asset.id: asset for asset in build_town_assets()}
        self.assertEqual(set(assets), {
            "wall", "tower", "gate", "keep", "house", "inn", "smithy",
            "stall", "well", "crates", "cobblestone",
        })
        for asset in assets.values():
            with self.subTest(asset=asset.id):
                self.assertEqual(asset.voxels.shape[:2], tuple(n * TILE_VOX for n in asset.footprint))
                self.assertEqual(asset.voxels.dtype, np.uint8)
                self.assertTrue(asset.voxels[:, :, 0].any())

    def test_gate_connects_to_wall_and_has_a_through_passage(self):
        assets = {asset.id: asset for asset in build_town_assets()}
        wall, gate = assets["wall"], assets["gate"]
        wall_height = 22
        np.testing.assert_array_equal(gate.voxels[0, :, :wall_height] != 0, wall.voxels[-1, :, :wall_height] != 0)
        np.testing.assert_array_equal(gate.voxels[-1, :, :wall_height] != 0, wall.voxels[0, :, :wall_height] != 0)
        self.assertFalse(gate.voxels[28:44, :, :26].any())
        self.assertTrue(gate.voxels[36, TILE_VOX // 2, 26:].any())
        self.assertEqual(gate.blocked_cells, ((0, 0), (2, 0)))

    def test_tower_corner_accepts_walls_on_all_four_sides(self):
        assets = {asset.id: asset for asset in build_town_assets()}
        wall, tower = (assets[name].voxels for name in ("wall", "tower"))
        cross_section = wall[0, :, :22] != 0
        for edge in (tower[0], tower[-1], tower[:, 0], tower[:, -1]):
            self.assertTrue(np.all(edge[:, :22][cross_section] != 0))


if __name__ == "__main__":
    unittest.main()
