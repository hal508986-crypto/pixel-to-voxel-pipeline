import unittest

import numpy as np

from scripts.procedural_statues import _largest_component
from scripts.procedural_swordswoman import INDEX, TILE_VOX, build_swordswoman, build_swordswoman_parts


class ProceduralSwordswomanTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.parts = build_swordswoman_parts(INDEX)
        cls.grid = build_swordswoman(INDEX)

    def test_three_head_proportions_grounded_and_connected(self):
        self.assertEqual(TILE_VOX, 64)
        self.assertEqual(self.grid.dtype, np.uint8)
        self.assertEqual(self.grid.shape[:2], (96, 96))
        occ_z = np.flatnonzero(self.grid.any(axis=(0, 1)))
        self.assertEqual(int(occ_z[0]), 0)
        total_h = int(occ_z[-1]) + 1
        # 全高 ~100〜110 vox（基本 2vox ブロック × 約 52 ブロック、1.5〜1.7m）
        self.assertGreaterEqual(total_h, 96)
        self.assertLessEqual(total_h, 114)
        # 両ブーツが z=0 にしっかり接地
        z0 = self.grid[:, :, 0] > 0
        self.assertGreater(np.count_nonzero(z0[:48, :]), 25)
        self.assertGreater(np.count_nonzero(z0[48:, :]), 25)
        # 抜刀用の隠し刀（Weapon_R）を除いた帯刀本体が1つの連結成分
        body = np.zeros_like(self.grid, dtype=bool)
        for name, g in self.parts.items():
            if name != "Weapon_R":
                body |= g > 0
        self.assertEqual(_largest_component(body).sum(), body.sum())

    def test_reference_palette_and_signature_details(self):
        used = set(np.unique(self.grid)) - {0}
        for key in (
            "hair_d", "hair_m", "hair_l",
            "skin_d", "skin_m", "skin_l",
            "cream_d", "cream_m", "cream_l",
            "red_d", "red_m", "red_l",
            "armor_d", "armor_m", "armor_l",
            "gold_d", "gold_m", "gold_l",
            "brown_d", "brown_m", "brown_l",
            "eye_dark", "eye_red", "eye_white",
        ):
            self.assertIn(INDEX[key], used, f"Missing palette key: {key}")

    def test_head_eyes_ears_and_high_ponytail_with_gold_tassels(self):
        head = self.parts["Head"]
        # 両目が左右対称に存在（暗まつげ・深紅瞳・白目）
        for key in ("eye_dark", "eye_red", "eye_white"):
            m = head == INDEX[key]
            self.assertGreater(np.count_nonzero(m[:48, :, :]), 2, f"Right eye missing {key}")
            self.assertGreater(np.count_nonzero(m[48:, :, :]), 2, f"Left eye missing {key}")
        # ポニーテールに赤髪と金髪飾りが両方含まれる
        pony = self.parts["Ponytail"]
        self.assertGreater(np.isin(pony, [INDEX["hair_d"], INDEX["hair_m"], INDEX["hair_l"]]).sum(), 800)
        self.assertGreater(np.isin(pony, [INDEX["gold_d"], INDEX["gold_m"], INDEX["gold_l"]]).sum(), 40)

    def test_sheathed_katana_on_left_hip_and_cloud_hem_pattern(self):
        scab = self.parts["Scabbard"] > 0
        self.assertGreater(scab.sum(), 180)
        # 左腰（+X 側）に斜め帯刀
        self.assertGreater(np.nonzero(scab)[0].mean(), 56.0)
        # スカート裾に金雲紋様（gold 色）が入っている
        pelvis = self.parts["Pelvis"]
        hem_gold = np.isin(pelvis[:, :, 16:36], [INDEX["gold_d"], INDEX["gold_m"], INDEX["gold_l"]])
        self.assertGreater(hem_gold.sum(), 60)


if __name__ == "__main__":
    unittest.main()
