import unittest

from scripts.build_srpg_harbor_town_v2 import build_layout as v2_layout, _art_size
from scripts.build_srpg_harbor_town_v3 import TILE, build_assets, build_layout


class HarborV3Test(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.assets = build_assets()

    def test_layout_reuses_the_v2_composition_with_finer_terrain_chunks(self):
        chunks, props = build_layout()
        self.assertEqual([(p.asset, p.x, p.z, p.yaw, p.y) for p in props],
                         [(p.asset, p.x, p.z, p.yaw, p.y) for p in v2_layout()[1]])
        self.assertTrue(all(c.asset.startswith("terrain_") for c in chunks))
        self.assertGreater(len(chunks), len(v2_layout()[0]))

    def test_every_placed_asset_exists_with_the_exact_tile_footprint(self):
        _, props = build_layout()
        for asset in {p.asset for p in props}:
            with self.subTest(asset):
                self.assertIn(asset, self.assets)
                cols, rows, _ = _art_size(asset)
                voxels = self.assets[asset][0]
                if asset == "tree":  # 樹冠は設置面(1マス)からはみ出してよい（中心は合わせる）
                    self.assertEqual(voxels.shape[0] % 2, 0)
                else:
                    self.assertEqual(voxels.shape[:2], (cols * TILE, rows * TILE))

    def test_every_terrain_chunk_is_exported_and_small_enough_for_u16_indices(self):
        chunks, _ = build_layout()
        for c in chunks:
            self.assertIn(c.asset, self.assets)
            x, y, _ = self.assets[c.asset][0].shape
            self.assertLessEqual(x * y, 72 * 72)

    def test_pier_deck_top_is_the_origin_height(self):
        voxels, top_z, _ = self.assets["pier"]
        self.assertEqual(top_z, voxels.shape[2])


if __name__ == "__main__":
    unittest.main()
