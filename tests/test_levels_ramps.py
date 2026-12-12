"""坂・段違いの高台（scripts/procedural_water_tiles.py, scripts/water_autotile.py）の契約。

- 坂: 南の辺が低い地面、北の辺が 1 段上の地面。外周の 4 辺は崖の直線とそっくり同じ（yaw ごと）。踏み分け道は
  1 vox ずつ上がり（段差 ≤ 1 vox）、下の地面 z = S-1 から上の地面 z = 2S-1 まで歩いてつながる
- 2 段の高い崖（cliff_tall_*）・段違いの崖（cliff_step_*、頂点の段 0〜2 を全部使う 36 種）: 浮いたボクセルがない、
  高さ HEIGHT+2S、三角形の目安 3,200（坂・下埋めは 2,600）。段違いの崖の辺の段は、その辺の両端の頂点だけで決まる
- 下埋め（terrain_fill_v2）: すき間のない S 段の岩
- 頂点の段から resolve すると、坂は差 1 の崖の直線にしか置けない、差 3 以上・湖と高台は止まる
- 段 0〜3 の見本マップ: 辺が全部合い、浮いたボクセルがなく、川の両岸それぞれで段 0〜3 が坂で歩いてつながる
- ランダムな多段の地形（段 0〜2、0〜3）: 辺が全部合い、継ぎ目指標が 1 未満、坂は歩ける段どうしをつなぐ
"""
import itertools
import unittest

import numpy as np

from scripts import procedural_water_tiles as W
from scripts import build_srpg_water_v2 as B
from scripts import water_autotile as A

from tests.test_procedural_water_tiles import connected_to_ground

T, S = W.T, W.S


def world(g, deg):
    return np.rot90(g, deg // 90, axes=(0, 1))


def pad(g, h):
    out = np.zeros(g.shape[:2] + (h,), dtype=g.dtype)
    out[:, :, :g.shape[2]] = g
    return out


class LevelTilesTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        b = W.tile_builders()
        cls.tiles = {k: f() for k, f in b.items()
                     if k.startswith(("ramp_", "cliff_tall_", "cliff_step_")) or k == W.FILL_ASSET}

    def test_catalogue(self):
        self.assertEqual(sum(k.startswith("ramp_") for k in self.tiles), 4)
        self.assertEqual(sum(k.startswith("cliff_tall_") for k in self.tiles), 4 * 4)
        self.assertEqual(sum(k.startswith("cliff_step_") for k in self.tiles), 36)
        self.assertEqual(len(W.STEP_CODES), 36)
        self.assertTrue(all(set(c) == {"0", "1", "2"} for c in W.STEP_CODES))

    def test_nothing_floats_and_heights(self):
        for k, g in self.tiles.items():
            self.assertTrue((connected_to_ground(g) == (g > 0)).all(), k)
            want = W.HEIGHT_H if k.startswith("ramp_") else S if k == W.FILL_ASSET else W.HEIGHT + 2 * S
            self.assertEqual(g.shape, (T, T, want), k)

    def test_fill_is_solid_rock(self):
        g = self.tiles[W.FILL_ASSET]
        self.assertTrue((g > 0).all())
        greens = [W.C[n] for n in W.GRASS_V2_COLORS if n.startswith("grass_")]
        self.assertFalse(np.isin(g, greens).any())

    def test_ramp_edges_are_the_straight_cliff(self):
        cliffs = W.tile_builders()
        for r in W.ROTATIONS:
            ramp = world(self.tiles[f"ramp_grass_v2_r{r}"], r)
            cliff = world(cliffs[f"cliff_straight_v2_r{r}"](), r)
            h = max(ramp.shape[2], cliff.shape[2])
            ramp, cliff = pad(ramp, h), pad(cliff, h)
            self.assertTrue((ramp[0] == cliff[0]).all(), r)
            self.assertTrue((ramp[-1] == cliff[-1]).all(), r)
            self.assertTrue((ramp[:, 0] == cliff[:, 0]).all(), r)
            self.assertTrue((ramp[:, -1] == cliff[:, -1]).all(), r)

    def test_ramp_path_climbs_one_voxel_at_a_time(self):
        for r in W.ROTATIONS:
            g = world(self.tiles[f"ramp_grass_v2_r{r}"], r)     # ワールドで南が低く北が高い（yaw 0 の向き）
            g = np.rot90(g, -(r // 90), axes=(0, 1))              # yaw 0 の向きに戻す
            for x in (11, 12):
                tops = [int(np.nonzero(g[x, y])[0].max()) for y in range(T)]
                self.assertEqual(tops[0], S - 1, (r, x))
                self.assertEqual(tops[-1], 2 * S - 1, (r, x))
                self.assertTrue(all(0 <= b - a <= 1 for a, b in zip(tops, tops[1:])), (r, x, tops))

    def test_step_levels_depend_only_on_the_edge_corners(self):
        sides = {"N": (0, 1), "E": (1, 2), "S": (3, 2), "W": (0, 3)}      # 辺 → (始点, 終点) の頂点
        strip = {"N": lambda lv: lv[:, -1], "S": lambda lv: lv[:, 0], "E": lambda lv: lv[-1], "W": lambda lv: lv[0]}
        seen = {}
        for corners in itertools.product(range(3), repeat=4):
            lv = W.terrace_levels(corners)
            for s, (a, b) in sides.items():
                key = (s, corners[a], corners[b])
                got = strip[s](lv)
                if key in seen:
                    self.assertTrue((seen[key] == got).all(), (corners, s))
                else:
                    seen[key] = got

    def test_step_tile_heights_follow_terrace_levels(self):
        for code in W.STEP_CODES:
            g = self.tiles[f"cliff_step_{code}_v2"]
            lv = W.terrace_levels(tuple(int(c) for c in code))
            ring = W.edge_lock() > 0                                  # 外周（へりの崩れ・飾りを置かない所）
            top = np.array([[np.nonzero(g[x, y])[0].max() for y in range(T)] for x in range(T)])
            want = S - 1 + lv * S
            self.assertTrue((top[ring] >= want[ring]).all(), code)
            self.assertTrue((top[ring] <= want[ring] + 2).all(), code)    # 草の房まで

    def test_budget_and_deterministic(self):
        b = W.tile_builders()
        for k, g in self.tiles.items():
            self.assertTrue((b[k]() == g).all(), k)
            budget = 2600 if k.startswith("ramp_") or k == W.FILL_ASSET else 3200     # 2 段ぶんの崖の肌は 3,200 まで
            self.assertLessEqual(W.estimate_greedy_triangles(g, by_color=True), budget, k)

    def test_ramp_gameplay(self):
        ups = {r: B.gameplay_of(f"ramp_grass_v2_r{r}")["ramp_up"] for r in W.ROTATIONS}
        self.assertEqual(ups, {0: "N", 90: "W", 180: "S", 270: "E"})
        for r, up in ups.items():
            s = A.sides("ramp", r // 90)
            self.assertEqual(s[up], "H11")
            self.assertEqual(s[A.OPP[up]], "L11")
        self.assertEqual(B.gameplay_of("cliff_tall_straight_v2_r0")["step_drop"], 2)
        self.assertTrue(B.gameplay_of(W.FILL_ASSET)["stack_only"])


class LevelLayoutTest(unittest.TestCase):
    def test_cells_from_corner_levels(self):
        self.assertEqual(A.classify_land_cell((3, 3, 2, 2), ramp=True), ("ramp", 0, 1))
        self.assertEqual(A.classify_land_cell((4, 4, 2, 2))[0], "cliff2:straight")
        self.assertEqual(A.classify_land_cell((3, 4, 2, 2)), ("step:1200", 0, 1))
        for bad, ramp in (((3, 2, 2, 2), True), ((3, 3, 1, 1), True), ((4, 3, 2, 2), True),
                          ((4, 4, 1, 1), False), ((2, 2, 0, 0), False)):
            with self.assertRaises(A.EdgeMismatch):
                A.classify_land_cell(bad, ramp=ramp)

    def test_river_cannot_fall_two_steps(self):
        with self.assertRaises(A.EdgeMismatch):
            A.classify_river_cell((4, 4, 2, 2), {"N", "S"})

    def test_ramp_must_sit_on_a_straight_cliff(self):
        land = np.array([[2, 2, 2], [2, 2, 3], [2, 3, 3]]).T
        with self.assertRaises(A.EdgeMismatch):
            A.resolve(land, {}, ramps={(0, 0)})

    def test_showcase_levels_join_and_walk(self):
        layout = B.levels_layout()
        self.assertEqual(A.check(layout), [])
        keys = {A.entry(e)[0].split(":")[0] for row in layout for e in row}
        self.assertTrue({"ramp", "cliff", "cliff2", "plateau", "riverh", "waterfall", "mouth", "grass"} <= keys, keys)
        bases = {A.entry(e)[2] for row in layout for e in row}
        self.assertEqual(bases, {0, 1, 2})
        walk = B.walk_summary(layout)
        self.assertEqual(walk["regions"], 1)       # 段 1 の高台の川に架けた橋で東西がつながる
        for region in walk["levels_per_region"]:
            self.assertTrue({"0", "1", "2", "3"} <= set(region), region)
        field = B.assemble(layout, B._new_tile)
        self.assertTrue((connected_to_ground(field) == (field > 0)).all())
        self.assertLess(B.seam_all(field, B.NEW_PAL), 1.0)

    def test_random_levels_join(self):
        for levels, seed in ((2, 2), (3, 1), (3, 4)):
            land, rivers, ramps, layout = A.random_terrain_levels(9, 7, seed, levels=levels)
            self.assertEqual(A.check(layout), [], (levels, seed))
            comp = A.walk_regions(layout)
            for c in ramps:                     # 坂はそれぞれ下の段と上の段をつなぐ
                key, k, base = A.entry(layout[c[1]][c[0]])
                self.assertEqual(key, "ramp")
                up, = A.rot_edges(("N",), k)
                lo = (c[0] - A.STEP[up][0], c[1] - A.STEP[up][1])
                hi = (c[0] + A.STEP[up][0], c[1] + A.STEP[up][1])
                self.assertEqual(comp[lo], comp[c])
                self.assertEqual(comp[hi], comp[c])
            field = B.assemble(layout, B._new_tile)
            self.assertLess(B.seam_all(field, B.NEW_PAL), 1.0, (levels, seed))

    def test_random_levels_are_deterministic(self):
        a = A.random_terrain_levels(9, 7, 5, levels=3)
        b = A.random_terrain_levels(9, 7, 5, levels=3)
        self.assertTrue((a[0] == b[0]).all())
        self.assertEqual(a[3], b[3])


if __name__ == "__main__":
    unittest.main()
