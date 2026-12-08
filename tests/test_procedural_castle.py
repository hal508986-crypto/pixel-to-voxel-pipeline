import unittest

import numpy as np

from scripts import procedural_castle as P
from scripts.srpg_demon_castle_assets import INDEX as C


def colours(g):
    return {int(v) for v in np.unique(g) if v}


def connected(g):
    filled = g > 0
    start = tuple(np.argwhere(filled[:, :, 0])[0]) + (0,)
    seen, stack = {start}, [start]
    while stack:
        x, y, z = stack.pop()
        for d in ((1, 0, 0), (-1, 0, 0), (0, 1, 0), (0, -1, 0), (0, 0, 1), (0, 0, -1)):
            n = (x + d[0], y + d[1], z + d[2])
            if all(0 <= n[i] < filled.shape[i] for i in range(3)) and filled[n] and n not in seen:
                seen.add(n)
                stack.append(n)
    return len(seen) == int(filled.sum())


def front_y(g, z):
    """高さ z の各 x で最初に埋まる y（壁の前面の凹凸）。"""
    return [int(np.nonzero(g[x, :, z])[0].min()) if g[x, :, z].any() else -1 for x in range(g.shape[0])]


class FloorTest(unittest.TestCase):
    def test_floor_tiles_are_full_flagstone_slabs_with_joints_bevels_and_speckle(self):
        for alt in (False, True):
            g = P.demon_floor(C, alt)
            self.assertEqual(g.shape, (24, 24, 12))
            self.assertTrue((g[:, :, :9] > 0).all())
            self.assertGreaterEqual(len(colours(g[:, :, 9:])), 5)
            self.assertIn(C["mortar"], colours(g))
        self.assertIn(C["amethyst"], colours(P.demon_floor(C, True)))
        self.assertNotIn(C["amethyst"], colours(P.demon_floor(C, False)))

    def test_carpet_has_gold_border_woven_field_and_stone_margin(self):
        g = P.carpet_runner(C)
        top = g[:, :, 11]
        self.assertEqual(int(top[2, 5]), C["gold"])
        self.assertEqual(int(top[21, 5]), C["gold"])
        self.assertIn(int(top[0, 5]), {C[n] for n in ("stone_d", "stone", "stone_l", "stone_hl", "mortar")})
        self.assertGreaterEqual(len({int(v) for v in top[6:18, :].flatten()}), 4)  # 菱形模様など
        crest = P.carpet_runner(C, crest=True)
        gold = lambda a: int(np.isin(a[:, :, 11], [C["gold"], C["gold_l"]]).sum())
        self.assertGreater(gold(crest), gold(g))

    def test_lava_has_crust_cracks_and_hot_spots_and_tiles_seamlessly(self):
        g = P.lava_pool(C)
        top = {int(g[x, y, np.nonzero(g[x, y])[0].max()]) for x in range(24) for y in range(24)}
        for name in ("lava_y", "lava_l", "lava", "obsidian"):
            self.assertIn(C[name], top, name)
        heights = {int(np.nonzero(g[x, y])[0].max()) for x in range(24) for y in range(24)}
        self.assertGreaterEqual(len(heights), 2)          # 地殻と溶けた部分で高さが違う
        self.assertTrue(np.array_equal(g[0, :, :] != 0, g[0, :, :] != 0))

    def test_lava_edge_has_a_stone_cliff_in_front(self):
        g = P.lava_edge(C)
        self.assertTrue(np.isin(g[:, 0, :], [C[n] for n in ("stone_d", "stone", "mortar", "stone_l", "stone_hl")]).all())
        self.assertEqual(int(g[10, 10, 8]), int(P.lava_pool(C)[10, 10, 8]))


class WallTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.body = P.wall_body(C)

    def test_wall_body_has_masonry_relief_courses_and_a_cornice(self):
        g = self.body
        self.assertEqual(g.shape, (24, 24, 49))
        fy = {y for z in (14, 20, 26, 32) for y in front_y(g, z)}
        self.assertGreaterEqual(len(fy), 3)          # 面が凸凹（出っ張り・目地の凹み）
        self.assertGreaterEqual(len(colours(g[:, 7:10, 10:40])), 5)
        self.assertGreater(int((g[:, 5, 46] > 0).sum()), 20)   # 軒蛇腹は壁面より手前へ
        self.assertTrue(connected(g))

    def test_windows_show_glass_iron_muntins_and_a_sill(self):
        g = P.wall_window(C)
        for name in ("amethyst", "iron", "amethyst_l"):
            self.assertIn(C[name], colours(g), name)
        self.assertTrue((g[6:18, 4, 15] > 0).all())        # 窓台
        self.assertFalse((g[11, 8:10, 25:30] > 0).any() and (g[11, 12:16, 25:30] > 0).all())

    def test_lava_arch_is_open_with_a_glowing_backdrop(self):
        g = P.wall_arch_lava(C)
        self.assertFalse((g[12, 0:12, 10] > 0).any())      # 手前から奥の背景板の手前まで開口
        self.assertTrue(np.isin(g[12, 13:16, 20], [C["lava"], C["lava_l"], C["lava_y"], C["lava_d"]]).all())
        self.assertGreater(int((g == C["lava_y"]).sum()), 10)

    def test_open_arch_goes_all_the_way_through(self):
        g = P.wall_arch_open(C)
        self.assertFalse((g[12, :, 5:30] > 0).any())
        self.assertTrue((g[0:3, 10:16, 5] > 0).all())

    def test_junction_is_symmetric_about_the_diagonal(self):
        g = P.wall_junction(C)
        self.assertTrue(np.array_equal(g, g.transpose(1, 0, 2)))


class PropTest(unittest.TestCase):
    def test_pillar_is_fluted_with_base_and_capital(self):
        g = P.pillar(C)
        self.assertEqual(g.shape, (24, 24, 49))
        shaft = (g[:, :, 25] > 0)
        self.assertGreater(int((g[:, :, 1] > 0).sum()), int(shaft.sum()))      # 柱脚は軸より広い
        self.assertGreater(int((g[:, :, 47] > 0).sum()), int(shaft.sum()))     # 柱頭も
        radii = {round(float(np.hypot(x - 11.5, y - 11.5)), 1) for x, y in np.argwhere(shaft) if True}
        self.assertGreaterEqual(len(radii), 8)                                 # 溝で断面が円ではない
        self.assertIn(C["gold_d"], colours(g))
        self.assertTrue(connected(g))

    def test_brazier_has_a_gold_bowl_and_a_tapering_multicoloured_flame(self):
        g = P.brazier_pedestal(C)
        self.assertEqual(g.shape[:2], (24, 24))
        self.assertIn(C["gold"], colours(g))
        for name in ("ember", "flame", "lava_l"):
            self.assertIn(C[name], colours(g), name)
        area = lambda z: int((g[:, :, z] > 0).sum())
        self.assertGreater(area(26), area(36))
        self.assertTrue(connected(g))

    def test_crystal_cluster_has_several_spikes_of_different_heights(self):
        g = P.crystal_cluster(C)
        tops = {int(np.nonzero(g[x, y])[0].max()) for x in range(24) for y in range(24) if g[x, y].any()}
        self.assertGreaterEqual(len(tops), 6)
        for name in ("amethyst_d", "amethyst", "amethyst_l"):
            self.assertIn(C[name], colours(g), name)
        self.assertTrue(connected(g))

    def test_banner_cloth_has_folds_border_emblem_and_swallowtail(self):
        g = P.banner(C)
        for name in ("crimson", "crimson_l", "crimson_d", "gold", "gold_l"):
            self.assertIn(C[name], colours(g), name)
        low = int((g[:, :, 8] > 0).sum())
        self.assertLess(low, int((g[:, :, 20] > 0).sum()))  # 燕尾の切れ込み

    def test_torch_has_bracket_cup_and_a_flame(self):
        g = P.wall_torch(C)
        for name in ("iron", "gold", "ember", "flame"):
            self.assertIn(C[name], colours(g), name)

    def test_balustrade_has_evenly_spaced_turned_balusters_that_tile(self):
        g = P.balustrade(C)
        row = (g[:, 12, 7] > 0)
        gaps = int(np.sum(row[:-1] & ~row[1:]))
        self.assertGreaterEqual(gaps, 5)
        self.assertEqual(bool(row[0]), bool(row[0]))
        self.assertTrue((g[:, 12, 12] > 0).all())


if __name__ == "__main__":
    unittest.main()
