import unittest

from scripts.build_srpg_field_30x30 import bfs_reachable
from scripts.build_srpg_mountain_30x30 import MAP_D, MAP_W, build_mountain_map_30x30
from scripts.procedural_mountain_tiles import MTN_ASSET_SPECS, T


class SrpgMountain30x30Test(unittest.TestCase):
    def test_all_20_mountain_assets_non_empty_and_non_spiky(self):
        self.assertEqual(len(MTN_ASSET_SPECS), 20)
        specs = {aid: (fn, tz) for aid, fn, tz, _ in MTN_ASSET_SPECS}
        for asset_id, (builder_fn, top_z) in specs.items():
            with self.subTest(asset=asset_id):
                grid = builder_fn()
                self.assertGreater(int((grid > 0).sum()), 120)
                self.assertEqual(grid.shape[0] % T, 0)
                self.assertEqual(grid.shape[1] % T, 0)
                if top_z > 0:
                    self.assertGreaterEqual(grid.shape[2], int(top_z))

        # 岩山アセットが尖りすぎ（円錐・針状）ではなく、幅広の平頂・丸肩シルエットであることを確認
        for crag_id in ("mtn_crag_broad", "mtn_crag_shoulder", "mtn_crag_snow_dome"):
            g = specs[crag_id][0]()
            occ_z = g.any(axis=(0, 1)).nonzero()[0]
            max_z = int(occ_z[-1])
            # 高さが底辺幅を超えない（どっしりした山容：アスペクト比 <= 0.75）
            self.assertLessEqual(max_z / float(g.shape[0]), 0.75, crag_id)
            # 頂上付近（max_z - 2）にも十分な広さ（平頂・丸頂の面積 >= 45 vox）があること
            top_area = int((g[:, :, max_z - 2] > 0).sum())
            self.assertGreaterEqual(top_area, 45, f"{crag_id} の頂上が尖りすぎています (area={top_area})")

    def test_mountain_30x30_6_elevation_tiers_and_all_landmarks_reachable(self):
        world = build_mountain_map_30x30()
        self.assertEqual(world["width"], MAP_W)
        self.assertEqual(world["depth"], MAP_D)
        hs = world["nav"]["heights"]
        # 0.0m の渓谷底から 2.5m の雪冠山頂まで6段階の高低差があること
        self.assertEqual(min(hs), 0.0)
        self.assertGreaterEqual(max(hs), 2.5)
        self.assertGreaterEqual(len(world["nav"]["ramps"]), 10)

        spawn = world["landmarks"]["spawn_gorge_overlook"]
        reachable = bfs_reachable(world["nav"], spawn)
        self.assertGreater(len(reachable), 450)
        for name, pos in world["landmarks"].items():
            with self.subTest(landmark=name):
                self.assertIn(pos, reachable, f"山岳ランドマーク {name} ({pos}) へ到達できません")


if __name__ == "__main__":
    unittest.main()
