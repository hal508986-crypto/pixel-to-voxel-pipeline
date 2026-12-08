import unittest

from scripts.build_srpg_field_30x30 import MAP_D, MAP_W, bfs_reachable, build_map_30x30
from scripts.procedural_field_tiles import FIELD_ASSET_SPECS, T


class SrpgField30x30Test(unittest.TestCase):
    def test_all_20_new_field_assets_non_empty_and_grid_aligned(self):
        self.assertEqual(len(FIELD_ASSET_SPECS), 20)
        for asset_id, builder_fn, top_z, _ in FIELD_ASSET_SPECS:
            with self.subTest(asset=asset_id):
                grid = builder_fn()
                self.assertGreater(int((grid > 0).sum()), 120)
                self.assertEqual(grid.shape[0] % T, 0)
                self.assertEqual(grid.shape[1] % T, 0)
                if top_z > 0:
                    self.assertGreaterEqual(grid.shape[2], int(top_z))

    def test_torii_gate_has_open_walkable_center_arch(self):
        torii_fn = dict((aid, fn) for aid, fn, *_ in FIELD_ASSET_SPECS)["prop_torii_gate"]
        g = torii_fn()
        self.assertEqual(g.shape[0], 3 * T)
        # 中央タイル (x=24..47) の下層 (z=0..38) が完全に空洞でイブキがくぐり抜けられること
        self.assertEqual(int((g[T:2 * T, :, 0:38] > 0).sum()), 0)

    def test_map_30x30_dimensions_and_all_landmarks_reachable(self):
        world = build_map_30x30()
        self.assertEqual(world["width"], MAP_W)
        self.assertEqual(world["depth"], MAP_D)
        self.assertEqual(len(world["nav"]["walkable"]), MAP_W * MAP_D)
        self.assertEqual(len(world["nav"]["heights"]), MAP_W * MAP_D)
        self.assertEqual(len(world["nav"]["minimap"]), MAP_W * MAP_D)
        self.assertGreater(len(world["placements"]), 1000)

        reachable = bfs_reachable(world["nav"], world["landmarks"]["spawn"])
        # 30x30 全体の大半（500マス以上）を自由に探索できること
        self.assertGreater(len(reachable), 500)
        for name, pos in world["landmarks"].items():
            with self.subTest(landmark=name):
                self.assertIn(pos, reachable, f"ランドマーク {name} ({pos}) へスポーンから到達できません")


if __name__ == "__main__":
    unittest.main()
