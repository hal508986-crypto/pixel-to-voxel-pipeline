import unittest

import numpy as np

from scripts.procedural_building import BuildingColors, BuildingSpec, build_gable_building

C = BuildingColors(plaster=1, plaster_d=2, timber=3, door=4, glass=5, lit=6, stone=7, stone_l=8, stone_d=9,
                   roof=10, roof_l=11, iron=12)
ROOF = {10, 11}
STONE = {7, 8, 9}


def spec(**kw):
    base = dict(width=72, depth=72, wall_h=36, pitch=0.9, overhang=3, plinth_h=4, door_w=9, door_h=17, door_x=36,
                windows=(("front", 14, 20), ("front", 58, 20), ("left", 36, 20)), lit=(1,), chimney=True,
                half_timber=True)
    base.update(kw)
    return BuildingSpec(**base)


class ProceduralBuildingTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.s = spec()
        cls.g = build_gable_building(cls.s, C, seed=3)

    def test_grid_matches_the_footprint_and_is_grounded_inside_the_walls(self):
        w, d, h = self.g.shape
        self.assertEqual((w, d), (72, 72))
        ov = self.s.overhang
        self.assertTrue((self.g[ov:w - ov, ov:d - ov, 0] > 0).all())
        self.assertFalse((self.g[:, :, 0][:ov - 1, :] > 0).any())  # 壁の外は設置しない（階段・窓枠の張り出し以外）

    def test_roof_rises_above_the_walls_and_is_roof_coloured_on_top(self):
        h = self.g.shape[2]
        self.assertGreater(h, self.s.wall_h + 20)
        tops = [int(self.g[x, y, :][self.g[x, y, :] > 0][-1]) for x in range(8, 64, 7) for y in range(2, 70, 5)
                if (self.g[x, y] > 0).any()]
        roof_share = sum(t in ROOF for t in tops) / len(tops)
        self.assertGreater(roof_share, 0.7)

    def test_eaves_overhang_the_walls(self):
        ov = self.s.overhang
        self.assertTrue((self.g[10:60, 0, self.s.wall_h - 1:self.s.wall_h + 2] > 0).any())
        self.assertFalse((self.g[10:60, 0, 6:self.s.wall_h - 4] > 0).any())
        self.assertGreater(ov, 0)

    def test_door_stands_on_the_ground_at_the_front_centre(self):
        face = self.g[:, self.s.overhang, :]
        door_cells = np.argwhere(face == C.door)
        self.assertGreater(len(door_cells), 40)
        self.assertEqual(int(door_cells[:, 1].min()), 0)
        self.assertLess(abs(int(door_cells[:, 0].mean()) - 36), 4)

    def test_windows_have_glass_and_the_lit_one_glows(self):
        self.assertGreater(int((self.g == C.glass).sum()), 60)
        self.assertGreater(int((self.g == C.lit).sum()), 30)

    def test_walls_have_two_plaster_tones_timber_frame_and_a_stone_plinth(self):
        vals = set(np.unique(self.g).tolist())
        self.assertTrue({1, 2, 3} <= vals)
        plinth = self.g[:, self.s.overhang, 0:self.s.plinth_h]
        self.assertTrue(np.isin(plinth, list(STONE)).sum() > 40)

    def test_chimney_rises_above_the_ridge_only_when_enabled(self):
        ridge_without = build_gable_building(spec(chimney=False), C, seed=3).shape[2]
        top_stone = np.argwhere(np.isin(self.g, list(STONE)) & (np.arange(self.g.shape[2])[None, None, :] > self.s.wall_h))
        self.assertGreater(len(top_stone), 20)
        self.assertGreaterEqual(int(top_stone[:, 2].max()) + 1, ridge_without)

    def test_low_pitch_roof_is_lower_than_steep_roof(self):
        low = build_gable_building(spec(pitch=0.5, chimney=False), C, seed=3).shape[2]
        high = build_gable_building(spec(pitch=1.0, chimney=False), C, seed=3).shape[2]
        self.assertLess(low, high)

    def test_single_connected_component_and_deterministic(self):
        filled = self.g > 0
        start = tuple(np.argwhere(filled[:, :, 0])[0]) + (0,)
        seen, stack = {start}, [start]
        while stack:
            x, y, z = stack.pop()
            for d in ((1, 0, 0), (-1, 0, 0), (0, 1, 0), (0, -1, 0), (0, 0, 1), (0, 0, -1)):
                n = (x + d[0], y + d[1], z + d[2])
                if all(0 <= n[i] < filled.shape[i] for i in range(3)) and filled[n] and n not in seen:
                    seen.add(n)
                    stack.append(n)
        self.assertEqual(len(seen), int(filled.sum()))
        self.assertTrue(np.array_equal(self.g, build_gable_building(self.s, C, seed=3)))

    def test_door_can_be_on_the_gable_end_face(self):
        g = build_gable_building(spec(door_face="left", door_x=36, windows=()), C, seed=3)
        face = g[self.s.overhang, :, :]
        door_cells = np.argwhere(face == C.door)
        self.assertGreater(len(door_cells), 40)
        self.assertEqual(int(door_cells[:, 1].min()), 0)
        self.assertLess(abs(int(door_cells[:, 0].mean()) - 36), 4)

    def test_window_size_can_be_given_per_window(self):
        tall = build_gable_building(spec(windows=(("front", 36, 22, 6, 18),), lit=(), door_x=10), C, seed=3)
        glass = np.argwhere(tall == C.glass)
        self.assertGreaterEqual(int(np.ptp(glass[:, 2])) + 1, 16)


if __name__ == "__main__":
    unittest.main()
