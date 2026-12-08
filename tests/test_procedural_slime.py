import unittest

import numpy as np

from scripts.procedural_slime import INDEX, TILE_VOX, build_slime
from scripts.procedural_statues import _largest_component


class ProceduralSlimeTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.grid = build_slime(INDEX)
        cls.filled = cls.grid != 0

    def test_tile_fit_height_and_ground_contact(self):
        self.assertEqual(TILE_VOX, 48)
        self.assertEqual(self.grid.shape[:2], (48, 48))
        self.assertEqual(self.grid.dtype, np.uint8)
        occupied = np.argwhere(self.filled)
        width, depth, height = np.ptp(occupied, axis=0) + 1
        self.assertIn(width, range(39, 44))
        self.assertLessEqual(depth, TILE_VOX)
        self.assertIn(height, range(39, 44))
        self.assertEqual(occupied[:, 2].min(), 0)
        np.testing.assert_array_equal(_largest_component(self.filled), self.filled)

    def test_skirt_has_lobes_and_tip_narrows_to_a_drop(self):
        # 裾が上部より張り出し、頂部へ向けて細くなる。
        areas = self.filled.sum(axis=(0, 1))
        self.assertGreater(areas[:8].max(), 3 * areas[31])
        self.assertGreater(areas[31], 5 * areas[-1])
        skirt = self.filled[:, :, 2]
        x, y = np.indices(skirt.shape)
        theta = np.arctan2(y - 24, x - 24)
        radii = np.hypot(x - 24, y - 24)
        spans = [radii[skirt & (abs(np.angle(np.exp(1j * (theta - angle)))) < 0.2)].max()
                 for angle in np.linspace(-np.pi, np.pi, 24, endpoint=False)]
        self.assertGreater(np.ptp(spans), 4)

    def test_front_features_and_gel_colors_appear_on_the_surface(self):
        # 正面から各列の一番手前にあるボクセルを観測する。
        front_y = self.filled.argmax(axis=1)
        front = np.take_along_axis(self.grid, front_y[:, None, :], axis=1)[:, 0, :]
        for color in ("eye_white", "eye_pupil", "eye_glint", "mouth", "tongue", "core_light"):
            self.assertIn(INDEX[color], front)
        gel = {INDEX[name] for name in INDEX if name.startswith("gel_")}
        self.assertGreaterEqual(len(gel & set(np.unique(self.grid))), 5)
        self.assertIn(INDEX["bubble_rim"], self.grid)

    def test_palette_indices_are_supplied_by_the_caller(self):
        alternate = {name: value + 100 for name, value in INDEX.items()}
        np.testing.assert_array_equal(build_slime(alternate),
                                      np.where(self.filled, self.grid + 100, 0))
