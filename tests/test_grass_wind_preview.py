"""草原タイル v2 の風（E5b-2 の明暗帯）: 数値参照がシェーダーと揃い、v2 の草色だけが動くこと。"""
import math
import unittest

import numpy as np

from scripts.grass_wind_preview import (
    VIEWER_DEFAULT_YAW, WIND_DIRECTIONS_8, WIND_THRESHOLD, apply_wind, grass_order, grass_wind_shift, wind_motion,
    wind_stats,
)
from scripts.procedural_grass_tiles import ENVFX_GRASS_SHADES, TILE_BUILDERS, envfx_grass_palette, make_palette
from scripts import capture_grass_v2_wind

PAL_INDEX, PAL_RGB = make_palette()
PAL = {i + 1: c for i, c in enumerate(PAL_RGB)}


class WindReference(unittest.TestCase):
    def test_motion_matches_envfx_wind_set(self):
        # envfx_wind.h: windTime = t * (0.8 + 0.4 * speed/8), motion = (cos, sin, speed/8, fmod(windTime, 3.8) * 2π/3.8)
        m = wind_motion(1.0, speed=8.0, yaw_deg=90.0)
        self.assertAlmostEqual(m[0], 0.0, places=6)
        self.assertAlmostEqual(m[1], 1.0, places=6)
        self.assertAlmostEqual(m[2], 1.0)
        self.assertAlmostEqual(m[3], 1.2 * 2 * math.pi / 3.8)
        self.assertAlmostEqual(wind_motion(5.0)[3], math.fmod(6.0, 3.8) * 2 * math.pi / 3.8)

    def test_shift_follows_shader_threshold(self):
        m = np.array([1.0, 0.0, 1.0, 0.0])
        x = np.array([math.pi / 2, 0.0, -math.pi / 2, math.asin(WIND_THRESHOLD) * 0.99]) / 2.4
        self.assertEqual(grass_wind_shift(x, np.zeros(4), m).tolist(), [1, 0, -1, 0])
        self.assertTrue(np.all(grass_wind_shift(x, np.zeros(4), [1, 0, 0.0, 0]) == 0))  # 無風は静止

    def test_apply_wind_clamps_and_skips_other_colors(self):
        grass = envfx_grass_palette("tile_grass_plain_v2")
        order = grass_order(PAL, grass)
        darkest = next(i for i in PAL if order[i] == 0)
        lightest = next(i for i in PAL if order[i] == len(grass) - 1)
        flower = PAL_INDEX["flower_yel"]
        cols = np.array([darkest, lightest, flower])
        down = apply_wind(cols, np.array([[-math.pi / 2 / 2.4, 0]] * 3), [1, 0, 1, 0], PAL, grass)
        up = apply_wind(cols, np.array([[math.pi / 2 / 2.4, 0]] * 3), [1, 0, 1, 0], PAL, grass)
        self.assertEqual(down.tolist()[0::2], [darkest, flower])
        self.assertEqual(up.tolist()[1:], [lightest, flower])
        self.assertEqual(int(order[up[0]]), 1)
        self.assertEqual(int(order[down[1]]), len(grass) - 2)


class WindDirections(unittest.TestCase):
    def test_eight_directions_45_degrees_apart(self):
        yaws = sorted(WIND_DIRECTIONS_8.values())
        self.assertEqual(yaws, [45.0 * i for i in range(8)])
        # +X = 東、+Z = 南（build_srpg_field_30x30.py の規約）
        for name, (x, z) in {"E": (1, 0), "S": (0, 1), "W": (-1, 0), "N": (0, -1)}.items():
            m = wind_motion(0.0, yaw_deg=WIND_DIRECTIONS_8[name])
            self.assertAlmostEqual(m[0], x, places=6)
            self.assertAlmostEqual(m[1], z, places=6)
        self.assertEqual(VIEWER_DEFAULT_YAW, 25.0)

    def test_bands_travel_toward_the_direction(self):
        rng = np.random.default_rng(3)
        p = rng.uniform(-3, 3, (200, 2))
        for name, yaw in WIND_DIRECTIONS_8.items():
            m0, m1 = wind_motion(0.5, yaw_deg=yaw), wind_motion(0.9, yaw_deg=yaw)
            d = np.array([m0[0], m0[1]]) * (m1[3] - m0[3]) / 2.4   # 位相の進み / 2.4 = 帯が進む距離
            with self.subTest(name):
                np.testing.assert_array_equal(grass_wind_shift(p[:, 0], p[:, 1], m0),
                                              grass_wind_shift(p[:, 0] + d[0], p[:, 1] + d[1], m1))
                # 向きと直角にずらしても帯は同じ（帯は向きに直交する縞）
                q = p + np.array([-m0[1], m0[0]]) * 0.7
                np.testing.assert_array_equal(grass_wind_shift(p[:, 0], p[:, 1], m0),
                                              grass_wind_shift(q[:, 0], q[:, 1], m0))


class V2TilesUnderWind(unittest.TestCase):
    def test_wind_moves_grass_and_is_visible(self):
        for aid, build in TILE_BUILDERS.items():
            stats = wind_stats(build(PAL_INDEX), PAL, envfx_grass_palette(aid), frames=12)
            with self.subTest(aid):
                self.assertGreater(stats["grass_top_share"], 0.9)
                self.assertGreater(stats["changed_top_share_mean"], 0.5)
                self.assertGreater(stats["mean_luminance_step"], 20.0)  # 1 段のずれが見えること

    def test_non_grass_colors_never_change(self):
        others = np.array([i for n, i in PAL_INDEX.items() if n.startswith(("flower", "straw", "dirt", "stone"))])
        for aid in ENVFX_GRASS_SHADES:
            for t in np.linspace(0, 3.8, 9):
                moved = apply_wind(others, np.random.default_rng(1).uniform(-2, 2, (len(others), 2)),
                                   wind_motion(t), PAL, envfx_grass_palette(aid))
                self.assertEqual(moved.tolist(), others.tolist())


class CaptureScene(unittest.TestCase):
    def test_v2_capture_uses_every_v2_tile(self):
        folder, names = capture_grass_v2_wind.SETS["v2"]
        self.assertEqual(set(names), set(TILE_BUILDERS))
        self.assertEqual(folder, "outputs/srpg_grass_v2/glb")

    def test_capture_directions_match_preview(self):
        self.assertEqual(capture_grass_v2_wind.WIND_DIRECTIONS_8, WIND_DIRECTIONS_8)


if __name__ == "__main__":
    unittest.main()
