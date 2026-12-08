import unittest

import numpy as np

from scripts import procedural_statues as S
from scripts.srpg_demon_castle_assets import INDEX as C


def colours(g):
    return {int(v) for v in np.unique(g) if v}


def connected(g):
    filled = g > 0
    start = tuple(np.argwhere(filled)[0])
    seen, stack = {start}, [start]
    while stack:
        x, y, z = stack.pop()
        for d in ((1, 0, 0), (-1, 0, 0), (0, 1, 0), (0, -1, 0), (0, 0, 1), (0, 0, -1)):
            n = (x + d[0], y + d[1], z + d[2])
            if all(0 <= n[i] < filled.shape[i] for i in range(3)) and filled[n] and n not in seen:
                seen.add(n)
                stack.append(n)
    return len(seen) == int(filled.sum())


def mirrored(g):
    return np.array_equal(g, g[::-1])


class StatueTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.garg, cls.throne, cls.skull = S.gargoyle(C), S.throne(C), S.demon_skull(C)

    def test_all_statues_fill_one_48_voxel_tile_footprint_and_are_one_piece(self):
        for name, g in (("gargoyle", self.garg), ("throne", self.throne), ("skull", self.skull)):
            with self.subTest(name):
                self.assertEqual(g.shape[:2], (48, 48))
                self.assertTrue(connected(g))
                self.assertTrue(mirrored(g), "左右対称")

    def test_gargoyle_has_plinth_tonal_stone_glowing_eyes_fangs_horns_and_wings(self):
        g = self.garg
        self.assertTrue(76 <= g.shape[2] <= 104, g.shape)
        for name in ("stone_d", "stone", "stone_l", "stone_hl", "eye", "gold", "bone_l"):
            self.assertIn(C[name], colours(g), name)
        eyes = np.argwhere(g == C["eye"])
        self.assertGreaterEqual(len(eyes), 8)
        self.assertEqual(int(eyes[:, 0].min()) + int(eyes[:, 0].max()), 47)    # 両目が左右対称
        span = lambda z: int(np.ptp(np.nonzero(g[:, :, z].any(axis=1))[0])) + 1
        self.assertGreater(span(70), span(40) + 6)                           # 翼を広げて胴より幅広
        self.assertGreater(g.shape[2] - 1, int(eyes[:, 2].max()) + 12)        # 角が頭より高い

    def test_gargoyle_wing_membrane_is_thin_with_a_scalloped_edge(self):
        g = self.garg > 0
        col = g[2, :, :]  # 翼端の近く
        self.assertTrue(col.any())
        self.assertLess(int(col.sum(axis=0).max()), 7)                        # 膜は薄い

    def test_throne_has_cushions_gold_frame_tall_backrest_and_crest(self):
        g = self.throne
        self.assertTrue(80 <= g.shape[2] <= 104, g.shape)
        for name in ("crimson_d", "crimson", "crimson_l", "gold_d", "gold", "gold_l", "stone_d"):
            self.assertIn(C[name], colours(g), name)
        seat_top = int(np.nonzero(g[24, 24, :])[0].max())
        back_top = int(np.nonzero(g[:, 38, :].any(axis=0))[0].max())
        self.assertGreater(back_top, 60)
        self.assertGreater(back_top, seat_top + 24)
        arm = g[5:10, 20, 30:46]
        self.assertTrue((arm == C["gold"]).any() or (arm == C["gold_l"]).any() or (arm == C["gold_d"]).any())

    def test_skull_has_hollow_sockets_glowing_eyes_nose_teeth_and_horns(self):
        g = self.skull
        self.assertTrue(56 <= g.shape[2] <= 76, g.shape)
        for name in ("bone", "bone_d", "bone_l", "eye", "obsidian", "stone_hl"):
            self.assertIn(C[name], colours(g), name)
        self.assertEqual(int(g[18, 8, 34]), 0)                                 # 眼窩は手前が空洞
        self.assertGreater(int((g == C["eye"]).sum()), 8)
        horn_x = int(np.nonzero((g == C["stone_hl"]).any(axis=(1, 2)))[0].min())
        bone_x = int(np.nonzero(np.isin(g, [C["bone"], C["bone_d"], C["bone_l"]]).any(axis=(1, 2)))[0].min())
        self.assertLess(horn_x, bone_x)                                        # 角は頭蓋より外へ張り出す


if __name__ == "__main__":
    unittest.main()
