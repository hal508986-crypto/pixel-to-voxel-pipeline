"""R13-S01: 生成時占有(.vox)と静的GLBの外観(単位面集合: 位置・向き・色)が一致することの検証。"""
import tempfile
import unittest
from pathlib import Path

import numpy as np

from scripts.r13_destructible.faces import (GridMapping, compare_face_sets, glb_face_set, occupancy_face_set)
from tests.r13_fixtures import barrel_grid, crate_grid, export_asset, froxel_available
from scripts.srpg_harbor_town_art import PALETTE


class OccupancyFacesTest(unittest.TestCase):
    def test_single_voxel_has_six_faces(self):
        g = np.zeros((3, 3, 3), dtype=np.uint8)
        g[1, 1, 1] = 2
        fs = occupancy_face_set(g, PALETTE)
        self.assertEqual(len(fs), 6)

    def test_touching_voxels_hide_shared_faces(self):
        g = np.zeros((3, 3, 3), dtype=np.uint8)
        g[0, 0, 0] = 1
        g[1, 0, 0] = 1
        self.assertEqual(len(occupancy_face_set(g, PALETTE)), 10)


@unittest.skipUnless(froxel_available(), "Froxel が無い環境では実パイプライン検証を省略")
class GlbMatchesOccupancyTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.out = Path(cls.tmp.name)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def _check(self, name, grid):
        glb, _ = export_asset(self.out, name, grid)
        mapping = GridMapping.for_grid(grid, tile_vox=24, top_z_vox=0)
        diff = compare_face_sets(occupancy_face_set(grid, PALETTE), glb_face_set(glb, mapping))
        self.assertEqual(diff["missing"], 0, diff)
        self.assertEqual(diff["extra"], 0, diff)
        self.assertEqual(diff["color_mismatch"], 0, diff)
        self.assertGreater(diff["matched"], 100)

    def test_crate_glb_faces_equal_occupancy_faces(self):
        self._check("crate", crate_grid())

    def test_barrel_glb_faces_equal_occupancy_faces(self):
        self._check("barrel", barrel_grid())

    def test_wrong_mapping_is_detected(self):
        grid = crate_grid()
        glb, _ = export_asset(self.out, "crate_w", grid)
        bad = GridMapping.for_grid(grid, tile_vox=24, top_z_vox=0)
        bad = GridMapping(bad.dims, bad.tile_vox, bad.z_origin + 1)
        diff = compare_face_sets(occupancy_face_set(grid, PALETTE), glb_face_set(glb, bad))
        self.assertGreater(diff["missing"] + diff["extra"], 0)


if __name__ == "__main__":
    unittest.main()
