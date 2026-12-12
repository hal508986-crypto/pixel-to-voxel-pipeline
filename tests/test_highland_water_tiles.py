"""高台（h1）・崖・高台の川（源流）・滝・河口（scripts/procedural_water_tiles.py）の契約。

- 高台の草原は草原 v2 をそのまま 1 段（S vox = 0.5 m）上げたもの。崖は低い側も高い側も草原 v2 のまま（yaw どおりに置くと）
- 高台の川は川 v2 を 1 段上げたもの（川面 z = 20）。end は高台の源流（湧き口の泡）
- 滝: 北は高台の川、南は低い川、崖線 y = 12 の南に幕（z = 9〜20）。EnvFX の 3 primitive（岸・水面・幕）に分けられる
- 河口: 北から来た川（z = 8）が南の湖（z = 7）へ 1 vox 降りる。段に泡。湖の側は湖岸の直線と同じ
- 2 段の高い崖・段違いの崖・坂・下埋めは tests/test_levels_ramps.py
- 浮いたボクセルがない、飾りは外周 2 vox に置かない、決定的、三角形の目安
"""
import unittest

import numpy as np

from scripts import procedural_water_tiles as W
from scripts.procedural_grass_tiles import TILE_BUILDERS as GRASS_BUILDERS

from tests.test_procedural_water_tiles import DECOR, HIGHLAND, connected_to_ground

T, S = W.T, W.S
LEVELS = ("cliff_tall_", "cliff_step_")
CROSS = tuple(f"river_{h}{c}_" for h in ("", "h1_") for c in W.CROSSINGS)   # 橋・浅瀬は tests/test_cover_props.py
IDX = {n: W.C[n] for n in W.GRASS_V2_COLORS}
GRASS = GRASS_BUILDERS["tile_grass_plain_v2"](IDX)
RIVER = W.water_slots("wat_")
LAKE = W.water_slots("water_")


def world(g, deg):
    return np.rot90(g, deg // 90, axes=(0, 1))


class HighlandTilesTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.builders = {k: f for k, f in W.tile_builders().items()
                        if k.startswith(HIGHLAND) and not k.startswith(LEVELS + CROSS)}
        cls.tiles = {k: f() for k, f in cls.builders.items()}

    def test_catalogue(self):
        self.assertEqual(len(self.tiles), 12 + 4 * 4 + 5 * 4 + 4 + 4)
        self.assertEqual(len(W.tile_builders()), 96 + 8 + 16 + 4 + 36 + 1 + 16)   # 高台の草原の変種 +8   # 坂・高い崖・段違いの崖・下埋めは test_levels_ramps、
        # 橋・浅瀬（平地・高台 x 4 yaw）は test_cover_props

    def test_nothing_floats_and_heights(self):
        for k, g in self.tiles.items():
            self.assertTrue((connected_to_ground(g) == (g > 0)).all(), k)
            self.assertEqual(g.shape[2], W.HEIGHT if k.startswith("river_mouth") else W.HEIGHT_H, k)

    def test_plateau_is_grass_v2_one_step_up(self):
        for v, aid in W.PLATEAU_ASSET.items():
            g = self.tiles[aid]
            grass = GRASS_BUILDERS[W.GRASS_VARIANTS[v]](IDX)
            self.assertTrue((g[:, :, S:S + grass.shape[2]] == grass).all(), aid)
            self.assertTrue((g[:, :, :S] > 0).all(), aid)
            greens = [W.C[n] for n in W.GRASS_V2_COLORS if n.startswith("grass_")]
            self.assertFalse(np.isin(g[:, :, :S], greens).any(), aid)    # 下は土だけ

    def test_cliff_sides_are_grass_v2_low_and_high(self):
        h = GRASS.shape[2]
        for kind in W.CLIFF_KINDS:
            d = W.cliff_distance(kind)
            for r in W.ROTATIONS:
                g = world(self.tiles[f"cliff_{kind}_v2_r{r}"], r)
                dw = world(d, r)
                low, high = dw < -3.5, dw > 3.5
                self.assertTrue((g[low][:, :h] == GRASS[low]).all(), (kind, r))
                self.assertFalse(g[low][:, h:].any(), (kind, r))
                self.assertTrue((g[high][:, S:S + h] == GRASS[high]).all(), (kind, r))
                # 崖の肌に岩が出ている
                rock = [W.C[n] for n in ("stone_dk", "stone_mid", "stone_deep")]
                self.assertTrue(np.isin(g[:, :, S:2 * S - 3], rock).sum() > 20, (kind, r))

    def test_high_rivers_are_rivers_one_step_up(self):
        for kind in W.RIVER_EDGES:
            for r in W.ROTATIONS:
                g, base = self.tiles[f"river_h1_{kind}_v2_r{r}"], W.build_river_v2(kind, r)
                mask = W.river_mask(kind)
                self.assertTrue(np.isin(g[:, :, W.RIVER_H_Z][mask], RIVER).all(), (kind, r))
                self.assertFalse(g[:, :, W.RIVER_H_Z + 1][mask & (W.edge_distance() < 2)].any(), (kind, r))
                if kind != "end":
                    self.assertTrue((g[:, :, S:S + base.shape[2] - S] == base[:, :, :base.shape[2] - S]).all(), (kind, r))
        spring = self.tiles["river_h1_end_v2_r0"][:, :, W.RIVER_H_Z]
        self.assertGreaterEqual(int((spring == W.C["wat_foam"]).sum()), 6)    # 湧き口の泡

    def test_waterfall_shape(self):
        g = self.tiles["river_waterfall_v2_r0"]
        channel = W.river_mask("straight")
        X, Y = W._xy()
        up, down = channel & (Y >= 14), channel & (Y <= 8)
        self.assertTrue(np.isin(g[:, :, W.RIVER_H_Z][up], RIVER).all())
        self.assertFalse(g[:, :, W.RIVER_H_Z + 1][up & (Y >= 21)].any())
        self.assertTrue(np.isin(g[:, :, W.RIVER_Z][down], RIVER).all())
        # 幕: 崖線のすぐ南の 2 列、低い川面の上から高い川面まで水
        for y in W.CURTAIN_Y:
            col = g[:, y, W.RIVER_Z + 1:W.RIVER_H_Z + 1][channel[:, y]]
            self.assertTrue(np.isin(col, RIVER).all(), y)
        # 東西の辺の外周は崖の直線と同じ
        cliff = self.tiles["cliff_straight_v2_r0"]
        ring = (X <= 1) | (X >= T - 2)
        self.assertTrue((g[ring][:, :2 * S] == cliff[ring][:, :2 * S]).all())

    def test_waterfall_faces_split_into_three_primitives(self):
        g = self.tiles["river_waterfall_v2_r0"]
        # 上流の水面、下流の水面、幕の前面（南向き）、崖の草
        centers = np.array([[12.5, 18.5, 21.0], [12.5, 4.5, 9.0], [12.5, 10.0, 15.5], [1.5, 20.5, 24.0]])
        normals = np.array([[0, 0, 1], [0, 0, 1], [0, -1, 0], [0, 0, 1]], float)
        parts = W.classify_water_faces(g, centers, normals, lake=False, waterfall=True)
        self.assertEqual(parts.tolist(), [1, 1, 2, 0])
        self.assertEqual(W.water_shape_of("river_waterfall_v2_r90"), "river_waterfall")
        self.assertEqual(W.water_shape_of("river_h1_corner_v2_r180"), "river_corner")
        self.assertEqual(W.water_shape_of("river_mouth_v2_r0"), "lake_water_shore_straight")
        self.assertIsNone(W.water_shape_of("cliff_inner_v2_r0"))
        self.assertIsNone(W.water_shape_of("tile_plateau_grass_v2"))

    def test_mouth_steps_from_river_to_lake(self):
        g = self.tiles["river_mouth_v2_r0"]
        X, Y = W._xy()
        lake = W.shore_mask("straight")
        self.assertTrue(np.isin(g[:, :, W.LAKE_Z][lake], LAKE).all())
        north = W.river_mask("straight") & (Y >= T - 3)
        self.assertTrue(np.isin(g[:, :, W.RIVER_Z][north], RIVER).all())
        river = np.isin(g[:, :, W.RIVER_Z], RIVER) & ~lake
        p = np.pad(lake, 1)
        step = river & (p[2:, 1:-1] | p[:-2, 1:-1] | p[1:-1, 2:] | p[1:-1, :-2])
        self.assertGreaterEqual(int(step.sum()), 6)
        self.assertTrue((g[:, :, W.RIVER_Z][step] == W.C["wat_foam"]).all())
        # 湖の側の外周（南・東・西の 2 列）は湖岸の直線と同じ
        shore = W.build_lake_shore_v2("straight", 0)
        ring = ((X <= 1) | (X >= T - 2) | (Y <= 1)) & (Y < 16)
        self.assertTrue((g[ring][:, :S] == shore[ring][:, :S]).all())
        # 湖に明るい扇（泡と浅い水）
        fan = lake & (np.hypot(X + 0.5 - 12, Y + 0.5 - 12) < 6)
        self.assertGreater(np.isin(g[:, :, W.LAKE_Z][fan], [W.C["water_foam"], W.C["water_shal"]]).mean(), 0.5)

    def test_decor_stays_off_the_tile_ring(self):
        ring = W.edge_distance() < W.EDGE_KEEP
        decor = [W.C[n] for n in DECOR]
        for k, g in self.tiles.items():
            self.assertFalse(np.isin(g[ring], decor).any(), k)

    def test_deterministic_and_budget(self):
        for k, fn in self.builders.items():
            self.assertTrue((fn() == self.tiles[k]).all(), k)
            self.assertLessEqual(W.estimate_greedy_triangles(self.tiles[k], by_color=True), 2600, k)


if __name__ == "__main__":
    unittest.main()
