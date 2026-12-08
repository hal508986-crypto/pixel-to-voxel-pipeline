import unittest

import numpy as np

from scripts.pixel_prop_voxelizer import voxelize_views
from scripts.trace_voxel_ref import make_consistent


class MakeConsistentTest(unittest.TestCase):
    def test_result_is_accepted_by_the_visual_hull_even_for_asymmetric_masks(self):
        rng = np.random.default_rng(3)
        h, w, d = 12, 10, 8
        front = rng.random((h, w)) > 0.3   # [z行, x]
        side = rng.random((h, d)) > 0.3    # [z行, y]
        top = rng.random((d, w)) > 0.3     # [行(0=奥), x]
        f, s, t = make_consistent(front, side, top)
        idx = lambda m: m.astype(np.uint8)
        voxelize_views(idx(f), idx(s), idx(t))  # 矛盾があれば ValueError

    def test_already_consistent_masks_are_unchanged(self):
        m = np.ones((4, 4), dtype=bool)
        f, s, t = make_consistent(m, m, m)
        self.assertTrue(f.all() and s.all() and t.all())


if __name__ == "__main__":
    unittest.main()
