import unittest

import numpy as np

from scripts.build_srpg_demon_castle import SIZE_X, SIZE_Z, build_layout
from scripts.srpg_demon_castle_assets import PALETTE, TILE_VOX, build_pieces

FLOORS = {"demon_floor", "demon_floor_alt", "carpet_runner", "carpet_crest", "lava_pool", "lava_edge"}
EXPECTED = {
    "demon_floor": (24, 24, 12), "demon_floor_alt": (24, 24, 12),
    "carpet_runner": (24, 24, 12), "carpet_crest": (24, 24, 12),
    "lava_pool": (24, 24, 12), "lava_edge": (24, 24, 12),
    "carpet_stairs": (24, 24, 24),
    "wall_plain": (24, 24, 49), "wall_window": (24, 24, 49),
    "wall_arch_lava": (24, 24, 49), "wall_arch_open": (24, 24, 49),
    "wall_junction": (24, 24, 49), "pillar": (24, 24, 49),
}


class DemonCastleAssetsTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pieces = {p.id: p for p in build_pieces()}

    def test_expected_pieces_exist_with_planned_footprints(self):
        self.assertEqual(TILE_VOX, 24)
        for pid, shape in EXPECTED.items():
            self.assertEqual(self.pieces[pid].voxels.shape, shape, pid)
        for pid in ("brazier_pedestal", "crystal_cluster", "banner", "gargoyle", "throne",
                    "balustrade", "demon_skull", "wall_torch"):
            self.assertEqual(self.pieces[pid].voxels.shape[:2], (24, 24), pid)

    def test_every_piece_is_nonempty_and_uses_only_palette_indices(self):
        for pid, piece in self.pieces.items():
            self.assertGreater(int((piece.voxels > 0).sum()), 0, pid)
            self.assertLessEqual(int(piece.voxels.max()), len(PALETTE), pid)

    def test_floor_flags(self):
        for pid, piece in self.pieces.items():
            self.assertEqual(piece.floor, pid in FLOORS | {"carpet_stairs"}, pid)

    def test_floor_tiles_are_solid_slabs(self):
        for pid in FLOORS:
            v = self.pieces[pid].voxels
            self.assertTrue((v[:, :, :6] > 0).all(), f"{pid}: 下半分に穴")
            self.assertTrue((v[:, :, 11] > 0).all() or pid.startswith("lava"), f"{pid}: 天面に穴")

    def test_floor_tiles_share_a_seamless_edge_profile(self):
        # 同じ床どうしを並べても継ぎ目が出ないよう、向かい合う縁の高さが一致する
        for pid in FLOORS:
            v = self.pieces[pid].voxels > 0
            for axis in (0, 1):
                a = np.take(v, 0, axis=axis).sum(axis=0)
                b = np.take(v, 23, axis=axis).sum(axis=0)
                if pid != "lava_edge":
                    self.assertEqual(int(a.max()), int(b.max()), f"{pid} axis{axis}")

    def test_carpet_runner_tiles_along_depth(self):
        v = self.pieces["carpet_runner"].voxels
        np.testing.assert_array_equal(v[2:22, 0, :], v[2:22, 23, :])

    def test_walls_stay_inside_the_wall_thickness_band(self):
        for pid in ("wall_plain", "wall_window", "wall_arch_lava", "wall_arch_open"):
            ys = np.nonzero(self.pieces[pid].voxels.any(axis=(0, 2)))[0]
            self.assertGreaterEqual(int(ys.min()), 6, pid)
            self.assertLessEqual(int(ys.max()), 17, pid)

    def test_walls_are_modular_left_right_edges_match(self):
        for pid in ("wall_plain", "wall_window", "wall_arch_lava", "wall_arch_open"):
            v = self.pieces[pid].voxels > 0
            np.testing.assert_array_equal(v[0], v[23], pid)

    def test_arch_open_is_passable_at_ground_level(self):
        v = self.pieces["wall_arch_open"].voxels
        self.assertFalse(v[10:14, :, 3:20].any())

    def test_window_has_glass_voxels(self):
        v = self.pieces["wall_window"].voxels
        glass = [i for i, rgb in enumerate(PALETTE, 1) if rgb[2] > 200 and rgb[0] > 140]
        self.assertTrue(np.isin(v, glass).any())

    def test_stairs_rise_half_a_metre_monotonically(self):
        v = self.pieces["carpet_stairs"].voxels > 0
        tops = [int(np.nonzero(v[12, y, :])[0].max()) + 1 for y in range(24)]
        self.assertEqual(tops, sorted(tops))
        self.assertEqual(tops[-1] - 12, 12)  # 床面(=Y0)からちょうど 0.5m
        self.assertLessEqual(tops[0] - 12, 2)


class DemonCastleLayoutTest(unittest.TestCase):
    def test_floor_covers_every_cell_once(self):
        floor, _, _ = build_layout()
        cells = [(p.x, p.z) for p in floor if p.y == 0 or p.y == 0.5]
        self.assertEqual(len(set(cells)), len(cells))
        self.assertTrue({(x, z) for x in range(SIZE_X) for z in range(SIZE_Z)} <= set(cells))

    def test_all_assets_in_layout_exist(self):
        names = {p.id for p in build_pieces()}
        floor, structure, props = build_layout()
        for item in floor + structure + props:
            self.assertIn(item.asset, names)

    def test_carpet_reaches_the_throne(self):
        floor, _, props = build_layout()
        carpet_cells = {(p.x, p.z) for p in floor if p.asset.startswith("carpet")}
        throne = next(p for p in props if p.asset == "throne")
        self.assertIn(int(throne.x), {c[0] for c in carpet_cells})
        self.assertTrue(any(z > throne.z for _, z in carpet_cells))


if __name__ == "__main__":
    unittest.main()
