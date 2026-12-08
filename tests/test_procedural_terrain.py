import unittest

import numpy as np

from scripts.procedural_terrain import (
    COLS, ROWS, T, ZBACK, ZBED, ZPLAZA, ZQ, ZSEA, PATH_COLS, build_harbor_terrain, level_of_row, terrain_chunks,
)

NAMES = ["stone", "stone_l", "stone_d", "grass", "grass_d", "leaf", "deep", "water", "water_l", "water_fx", "foam"]
C = {n: i + 1 for i, n in enumerate(NAMES)}


class TerrainTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.t = build_harbor_terrain(C)

    def top(self, x, y):
        return int(np.nonzero(self.t[x, y])[0].max()) + 1

    def top_of(self, col, row, dx=12, dy=12):
        return self.top(col * T + dx, (ROWS - 1 - row) * T + dy)

    def test_shape_and_scale(self):
        self.assertEqual(T, 24)
        self.assertEqual(self.t.shape, (COLS * T, ROWS * T, ZBACK + 1))
        self.assertEqual((ZPLAZA - ZQ, ZBACK - ZPLAZA), (12, 12))  # 段差は各 0.5m

    def test_levels_sea_low_mid_back(self):
        sea, low = self.top_of(5, 16), self.top_of(5, 11)
        mid, back = self.top_of(5, 6), self.top_of(5, 1)
        self.assertEqual((sea, low, mid, back), (ZSEA, ZQ, ZPLAZA, ZBACK))
        self.assertTrue(ZBED < ZSEA < ZQ)

    def test_level_of_row(self):
        self.assertEqual([level_of_row(r) for r in (0, 3, 4, 8, 9, 13, 14)],
                         ["back", "back", "mid", "mid", "low", "low", "sea"])

    def test_every_column_is_solid_from_the_bottom_to_its_surface(self):
        col = self.t[:, :, :]
        tops = (col > 0).sum(axis=2)
        highest = ((col > 0) * (np.arange(col.shape[2]) + 1)).max(axis=2)
        self.assertTrue((tops == highest).all())  # 空洞なし

    def test_central_stairs_rise_in_four_even_steps_to_the_plaza(self):
        col = PATH_COLS[1]
        ys = range((ROWS - 1 - 9) * T, (ROWS - 1 - 8) * T + T)
        tops = [self.top(col * T + 12, y) for y in ys]
        self.assertEqual(tops, sorted(tops))
        self.assertEqual(sorted(set(tops)), [ZQ + 3, ZQ + 6, ZQ + 9, ZQ + 12])
        self.assertEqual(tops.count(ZQ + 3), 12)

    def test_back_stairs_reach_the_back_level(self):
        col = PATH_COLS[1]
        ys = range((ROWS - 1 - 4) * T, (ROWS - 1 - 4) * T + T)
        tops = [self.top(col * T + 12, y) for y in ys]
        self.assertEqual(tops, sorted(tops))
        self.assertEqual(tops[-1], ZBACK)
        self.assertEqual(len(set(tops)), 4)

    def test_surface_has_several_tones_for_cobble_grass_and_water(self):
        def tones(col, row):
            x0, y0 = col * T, (ROWS - 1 - row) * T
            return {int(self.t[x, y, self.top(x, y) - 1]) for x in range(x0, x0 + T) for y in range(y0, y0 + T)}
        self.assertGreaterEqual(len(tones(5, 11)), 3)    # 石畳
        self.assertGreaterEqual(len(tones(0, 5)), 3)     # 芝
        self.assertGreaterEqual(len(tones(5, 16)), 3)    # 水

    def test_chunks_tile_the_terrain_without_gaps_and_stay_small(self):
        chunks = terrain_chunks()
        cells = {(c, r) for c0, c1, r0, r1 in chunks for c in range(c0, c1) for r in range(r0, r1)}
        self.assertEqual(len(cells), COLS * ROWS)
        self.assertTrue(all((c1 - c0) <= 3 and (r1 - r0) <= 3 for c0, c1, r0, r1 in chunks))


if __name__ == "__main__":
    unittest.main()
