import unittest

import numpy as np

from scripts.procedural_tree import TreeColors, build_broadleaf_tree

COLORS = TreeColors(leaf_dark=1, leaf_mid=2, leaf_light=3, leaf_high=4, bark_dark=5, bark_mid=6, bark_light=7)
LEAF = {1, 2, 3, 4}
BARK = {5, 6, 7}


def tones(grid):
    return {int(v) for v in np.unique(grid) if v}


class ProceduralTreeTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.t24 = build_broadleaf_tree(24, COLORS, seed=7)

    def test_dimensions_follow_the_tile_scale(self):
        w, d, h = self.t24.shape
        self.assertEqual(w, d)
        self.assertTrue(24 <= w <= 40)
        self.assertTrue(36 <= h <= 56)

    def test_trunk_touches_the_ground_and_is_flared_at_the_foot(self):
        g = self.t24
        self.assertGreater(int((g[:, :, 0] > 0).sum()), 0)
        self.assertGreater(int((g[:, :, 0] > 0).sum()), int((g[:, :, 8] > 0).sum()))

    def test_uses_four_leaf_tones_and_three_bark_tones(self):
        self.assertEqual(tones(self.t24) & LEAF, LEAF)
        self.assertEqual(tones(self.t24) & BARK, BARK)

    def test_crown_silhouette_is_lumpy_not_a_blob(self):
        g = self.t24 > 0
        front = g.any(axis=1)  # [x, z]
        h = g.shape[2]
        rows = range(h // 2, h)
        left_edges = {int(np.nonzero(front[:, z])[0].min()) for z in rows if front[:, z].any()}
        self.assertGreaterEqual(len(left_edges), 8)
        fill = front[:, h // 2:].sum() / (np.ptp(np.nonzero(front[:, h // 2:])[0]) + 1) / (h - h // 2)
        self.assertLess(fill, 0.85)  # 外接矩形を埋めきらない（隙間・切れ込みがある）

    def test_same_seed_is_identical_and_different_seed_differs(self):
        again = build_broadleaf_tree(24, COLORS, seed=7)
        self.assertTrue(np.array_equal(self.t24, again))
        self.assertFalse(np.array_equal(self.t24, build_broadleaf_tree(24, COLORS, seed=8)))

    def test_works_at_other_resolutions(self):
        small = build_broadleaf_tree(8, COLORS, seed=7)
        self.assertLess(int((small > 0).sum()), int((self.t24 > 0).sum()) // 10)
        self.assertGreater(int((small > 0).sum()), 50)

    def test_no_floating_leaf_voxels_cut_off_from_the_tree(self):
        filled = self.t24 > 0
        start = tuple(np.argwhere(filled[:, :, 0])[0]) + (0,)
        seen, stack = {start}, [start]
        while stack:
            x, y, z = stack.pop()
            for dx, dy, dz in ((1, 0, 0), (-1, 0, 0), (0, 1, 0), (0, -1, 0), (0, 0, 1), (0, 0, -1)):
                n = (x + dx, y + dy, z + dz)
                if all(0 <= n[i] < filled.shape[i] for i in range(3)) and filled[n] and n not in seen:
                    seen.add(n)
                    stack.append(n)
        self.assertEqual(len(seen), int(filled.sum()))


if __name__ == "__main__":
    unittest.main()
