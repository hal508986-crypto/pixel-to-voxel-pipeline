import tempfile
import unittest
from pathlib import Path

import numpy as np

from scripts.glb_pivot import pivot_shift_m, restore_tile_pivot
from scripts.srpg_demon_castle_assets import PALETTE, TILE_VOX
from scripts.srpg_terrain_builder import export_static_voxel_glb


class PivotShiftTest(unittest.TestCase):
    def test_full_footprint_needs_no_shift(self):
        v = np.ones((24, 24, 3), dtype=np.uint8)
        self.assertEqual(pivot_shift_m(v, 24), (0.0, 0.0))

    def test_shift_is_bbox_centre_minus_tile_centre_with_north_as_minus_z(self):
        v = np.zeros((24, 24, 3), dtype=np.uint8)
        v[2:6, 18:22, :] = 1  # 左(x小)・奥(y大) の隅
        dx, dz = pivot_shift_m(v, 24)
        self.assertAlmostEqual(dx, (4 - 12) / 24)
        self.assertAlmostEqual(dz, -(20 - 12) / 24)  # y が大きい = 北 = -Z


class RestorePivotTest(unittest.TestCase):
    def test_exported_glb_keeps_the_voxel_position_inside_the_tile(self):
        v = np.zeros((24, 24, 10), dtype=np.uint8)
        v[2:6, 18:22, :] = 1
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            export_static_voxel_glb(v, PALETTE, tmp / "a.vox", tmp / "a.glb", TILE_VOX, top_z_vox=0)
            bounds = restore_tile_pivot(tmp / "a.glb", v, TILE_VOX)
        np.testing.assert_allclose(bounds["world_min"][0], (2 - 12) / 24, atol=1e-4)
        np.testing.assert_allclose(bounds["world_max"][0], (6 - 12) / 24, atol=1e-4)
        np.testing.assert_allclose(bounds["world_min"][2], -(22 - 12) / 24, atol=1e-4)
        np.testing.assert_allclose(bounds["world_max"][2], -(18 - 12) / 24, atol=1e-4)


if __name__ == "__main__":
    unittest.main()
