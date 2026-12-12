"""草原 v2 の遮蔽物（木・林・背の高い草・茂み・岩）と、川を渡る橋・浅瀬のテスト。"""
import json
import sys
import unittest
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import build_srpg_cover_v2 as CB  # noqa: E402
import build_srpg_water_v2 as B  # noqa: E402
import procedural_cover_props as P  # noqa: E402
import procedural_water_tiles as W  # noqa: E402
import water_autotile as A  # noqa: E402
from procedural_grass_tiles import estimate_greedy_triangles  # noqa: E402

T, S = W.T, W.S


class PropsTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.props = {k: f() for k, f in P.PROP_BUILDERS.items()}

    def test_catalogue(self):
        self.assertEqual(set(P.PROP_BUILDERS), set(P.PROP_GAMEPLAY))
        self.assertEqual(len(P.PROP_BUILDERS), 19)
        fam = [p for ps in P.PROP_FAMILIES.values() for p in ps]
        self.assertEqual(sorted(fam), sorted(P.PROP_BUILDERS))                 # どの上物もどれか 1 つの種類に入る
        self.assertTrue(set(P.GRASS_ENVFX_PROPS) <= set(P.PROP_BUILDERS))

    def test_inside_the_cell_and_grounded(self):
        for k, g in self.props.items():
            occ = np.argwhere(g > 0)
            self.assertGreaterEqual(occ[:, :2].min(), P.RIM, k)            # 隣のマスにはみ出さない
            self.assertLess(occ[:, :2].max(), T - P.RIM, k)
            self.assertTrue((W._grounded(g) == g).all(), k)                 # 浮いたボクセルが無い
            self.assertTrue((g[:, :, 0] > 0).any(), k)

    def test_middle_is_clear_where_units_stand(self):
        X, Y = np.meshgrid(np.arange(T) + 0.5, np.arange(T) + 0.5, indexing="ij")
        mid = np.hypot(X - 12, Y - 12) < P.CLEAR_R
        for k in P.PROP_FAMILIES["forest"] + P.PROP_FAMILIES["bush"] + P.PROP_FAMILIES["rocks_small"]:
            self.assertFalse((self.props[k][mid] > 0).any(), k)
        feet = np.hypot(X - 12, Y - 12) < 4.0
        for k in P.GRASS_ENVFX_PROPS:   # 背の高い草はユニットが立つ真ん中を 0.33 m 以下に抑える
            col = (self.props[k] > 0)[feet]
            top = np.where(col.any(axis=1), col.shape[1] - np.argmax(col[:, ::-1], axis=1), 0)
            self.assertLessEqual(int(top.max()), 8, k)

    def test_tall_grass_uses_the_grass_wind_colours(self):
        grass = {W.C[n] for n in P.GRASS}
        for k in P.GRASS_ENVFX_PROPS:
            self.assertEqual(set(np.unique(self.props[k])) - {0}, grass, k)
            data = CB.grass_sidecar(k)
            self.assertEqual(data["parameters"]["grass"]["palette"], [list(W.WATER_V2_COLORS[n]) for n in P.GRASS])
            committed = ROOT / "configs" / "envfx" / f"{k}.envfx.json"
            self.assertEqual(json.loads(committed.read_text(encoding="utf-8")), data, k)

    def test_heights_and_budget(self):
        for k, g in self.props.items():
            h = (np.argwhere(g > 0)[:, 2].max() + 1) / T
            limit = 3600 if k in P.GRASS_ENVFX_PROPS else 3000
            self.assertLessEqual(estimate_greedy_triangles(g), limit, k)
            if k.startswith(("prop_forest_", "prop_bush", "prop_rocks_small", "prop_tallgrass")):
                self.assertLessEqual(h, 1.4, k)
            self.assertLessEqual(h, 2.2, k)

    def test_gameplay(self):
        self.assertFalse(P.PROP_GAMEPLAY["prop_tree_broad_v2"]["walkable"])
        self.assertTrue(P.PROP_GAMEPLAY["prop_forest_v2"]["walkable"])
        self.assertEqual(P.PROP_GAMEPLAY["prop_forest_v2"]["move_cost"], 2)
        self.assertEqual(P.PROP_GAMEPLAY["prop_rock_large_v2"]["cover"], "full")

    def test_variants_share_gameplay_and_look_different(self):
        for fam, ids in P.PROP_FAMILIES.items():
            if fam == "tree":
                self.assertTrue(all(P.PROP_GAMEPLAY[i] == P.BLOCK for i in ids))
            else:
                self.assertEqual(len({json.dumps(P.PROP_GAMEPLAY[i], sort_keys=True) for i in ids}), 1, fam)
            for i, a in enumerate(ids):
                for b in ids[i + 1:]:
                    pa, pb = self.props[a], self.props[b]
                    h = max(pa.shape[2], pb.shape[2])
                    pa = np.pad(pa, ((0, 0), (0, 0), (0, h - pa.shape[2])))
                    pb = np.pad(pb, ((0, 0), (0, 0), (0, h - pb.shape[2])))
                    union = (pa > 0) | (pb > 0)
                    self.assertGreater((pa != pb)[union].mean(), 0.55, (a, b))   # 形か色が半分以上違う

    def test_deterministic(self):
        for k, f in P.PROP_BUILDERS.items():
            self.assertTrue((f() == self.props[k]).all(), k)


class CrossingTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        b = W.tile_builders()
        cls.tiles = {k: f() for k, f in b.items() if k.startswith(tuple(f"river_{h}{c}_" for h in ("", "h1_")
                                                                         for c in W.CROSSINGS))}
        cls.straight = {r: b[f"river_straight_v2_r{r}"]() for r in W.ROTATIONS}
        cls.straight_h = {r: b[f"river_h1_straight_v2_r{r}"]() for r in W.ROTATIONS}

    def test_catalogue_and_envfx(self):
        self.assertEqual(len(self.tiles), 16)
        for k in self.tiles:
            self.assertEqual(W.water_shape_of(k), "river_straight", k)

    def test_outer_ring_is_the_straight_river(self):
        """外周 2 vox は川の直線とまったく同じ（辺の継ぎ目が変わらない）。"""
        ring = np.ones((T, T), bool)
        ring[2:-2, 2:-2] = False
        for k, g in self.tiles.items():
            r = int(k.rsplit("_r", 1)[1])
            ref = (self.straight_h if "_h1_" in k else self.straight)[r]
            self.assertEqual(g.shape, ref.shape, k)
            self.assertTrue((g[ring] == ref[ring]).all(), k)
            self.assertTrue((W._grounded(g) == g).all(), k)

    def test_bridge_deck_is_flush_with_the_walk_surface(self):
        for k, g in self.tiles.items():
            if "bridge" not in k:
                continue
            z0 = 2 * S - 1 if "_h1_" in k else S - 1
            deck = g[W.DECK_X[0] + 3:W.DECK_X[1] - 3, W.DECK_Y[0] + 1:W.DECK_Y[1] - 1, z0]
            woods = [W.C[n] for n in ("wood_dk", "wood_mid", "wood_hi")]
            self.assertTrue(np.isin(deck, woods).all(), k)
            self.assertFalse((g[W.DECK_X[0] + 3:W.DECK_X[1] - 3, W.DECK_Y[0] + 1:W.DECK_Y[1] - 1, z0 + 1:] > 0).any(), k)

    def test_ford_keeps_the_water_surface(self):
        for k, g in self.tiles.items():
            if "ford" not in k:
                continue
            wz = W.RIVER_Z + (S if "_h1_" in k else 0)
            band = g[6:18, W.FORD_Y[0]:W.FORD_Y[1], wz]
            stone = [W.C[n] for n in ("stone_dk", "stone_mid", "stone_hi")]
            self.assertTrue(np.isin(band, W.water_slots("wat_") + stone).all(), k)
            self.assertTrue(np.isin(band, stone).any(), k)

    def test_sides_and_gameplay(self):
        for lv in ("river", "riverh"):
            for c in W.CROSSINGS:
                for k in range(4):
                    self.assertEqual(A.sides(f"{lv}:{c}", k), A.sides(f"{lv}:straight", k))
        g = B.gameplay_of("river_bridge_v2_r90")
        self.assertTrue(g["walkable"])
        self.assertEqual(g["span_axis"], "N-S")
        self.assertEqual(B.gameplay_of("river_h1_ford_v2_r0")["move_cost"], 2)

    def test_resolve_and_walk(self):
        land = np.ones((4, 4), int)
        rivers = {(1, ty): {"N", "S"} for ty in range(3)}
        plain = A.resolve(land, rivers)
        self.assertEqual(len(set(A.walk_regions(plain).values())), 2)
        for c in W.CROSSINGS:
            lay = A.resolve(land, rivers, crossings={(1, 1): c})
            self.assertEqual(A.entry(lay[1][1])[0], f"river:{c}")
            self.assertEqual(len(set(A.walk_regions(lay).values())), 1)
        bent = {(1, 0): {"N", "S"}, (1, 1): {"S", "E"}, (2, 1): {"W"}}
        with self.assertRaises(A.EdgeMismatch):
            A.resolve(land, bent, crossings={(1, 1): "bridge"})
        with self.assertRaises(A.EdgeMismatch):
            A.resolve(land, rivers, crossings={(1, 1): "ferry"})

    def test_showcase_bridge_joins_both_banks(self):
        lay = B.levels_layout()
        self.assertEqual(A.entry(lay[4][6])[:2], ("riverh:bridge", 0))
        self.assertEqual(B.walk_summary(lay)["regions"], 1)


class PlacementTest(unittest.TestCase):
    def test_place_cover_rules(self):
        for lay in (CB.grassland_layout(), B.levels_layout()):
            clear = P._keep_clear(lay)
            want = len(set(A.walk_regions(lay).values()))
            for seed in range(4):
                props = P.place_cover(lay, seed=seed)
                self.assertEqual(props, P.place_cover(lay, seed=seed))
                self.assertTrue(props)
                for (tx, ty), pid in props.items():
                    self.assertIsNotNone(P.flat_level(*A.entry(lay[ty][tx])), (tx, ty, pid))
                    self.assertNotIn((tx, ty), clear)
                self.assertEqual(len(set(P.walk_regions_props(lay, props).values())), want, seed)

    def test_place_on_puts_props_on_the_walk_surface(self):
        lay = B.levels_layout()
        props = {(5, 4): "prop_rock_large_v2", (0, 4): "prop_tree_pine_v2"}   # 段 1 の高台、段 0 の草原
        field = P.place_on(B.assemble(lay, B._new_tile), lay, props)
        for (tx, ty), pid in props.items():
            z = P.surface_z(P.flat_level(*A.entry(lay[ty][tx])))
            p = P.PROP_BUILDERS[pid]()
            block = field[tx * T:(tx + 1) * T, ty * T:(ty + 1) * T, z:z + p.shape[2]]
            self.assertTrue((block[p > 0] == p[p > 0]).all(), pid)
            self.assertTrue((field[tx * T:(tx + 1) * T, ty * T:(ty + 1) * T, z - 1] > 0).any(), pid)
        self.assertEqual(P.surface_z(0), S)
        self.assertEqual(P.surface_z(1), 2 * S)


    def test_variants_avoid_the_same_look_next_to_each_other(self):
        lay = B.levels_layout()
        props = P.place_cover(lay, seed=1, forest=0.2, trees=0.1, tall=0.2, bush=0.1, rocks=0.1)
        same = sum(1 for (x, y), p in props.items() for d in ((1, 0), (0, 1), (1, 1), (1, -1))
                   if props.get((x + d[0], y + d[1])) == p)
        self.assertEqual(same, 0)
        self.assertGreaterEqual(len(set(props.values())), 10)

    def test_grass_variants_never_repeat_next_to_each_other(self):
        for seed in range(3):
            lay = A.resolve(np.ones((15, 12), int), seed=seed)
            subs = {(x, y): A.entry(c)[0] for y, row in enumerate(lay) for x, c in enumerate(row)}
            for (x, y), s in subs.items():
                for dx, dy in ((1, 0), (0, 1), (1, 1), (1, -1)):
                    self.assertNotEqual(subs.get((x + dx, y + dy)), s, (seed, x, y))
                for dx, dy in ((1, 0), (0, 1)):
                    t = subs.get((x + dx, y + dy))
                    self.assertFalse(t and s.split(":")[1] in A.FEATURED and t.split(":")[1] in A.FEATURED,
                                     (seed, x, y))
            self.assertEqual(len(set(subs.values())), len(A.GRASS_ASSET), seed)
        old = A.resolve(np.ones((15, 12), int), grass=("a", "b", "c", "a", "flowers", "c", "b"))
        self.assertEqual(A.entry(old[0][0])[0], "grass:a")                     # 旧い回し方も渡せば使える


class VisibilityTest(unittest.TestCase):
    def test_unit_is_the_reference_body_at_tile_scale(self):
        unit, pal = CB.unit_grid()
        occ = np.argwhere(unit > 0)
        self.assertIn(occ[:, 2].max() + 1, (38, 39))             # 1.6 m x 24 vox/m
        self.assertTrue((W._grounded(unit) == unit).all())
        self.assertEqual(len(pal), 8)

    def test_cover_keeps_the_unit_readable(self):
        unit, upal = CB.unit_grid()
        pal = {**B.NEW_PAL, **upal}
        f, _, z = CB.scene({}, "grass")
        ref = CB.measure(CB.put_unit(np.zeros_like(f), 1, 1, z, unit), pal, list(upal))["pixels"]
        want = {**{p: 0.75 for p in P.PROP_FAMILIES["tall"]}, **{p: 0.8 for p in P.PROP_FAMILIES["forest"]},
                **{p: 0.85 for p in P.PROP_FAMILIES["bush"]}, **{p: 0.95 for p in P.PROP_FAMILIES["rocks_small"]}}
        for pid, low in want.items():
            f, _, z = CB.scene({(1, 1): pid}, "grass")
            m = CB.measure(CB.put_unit(f, 1, 1, z, unit), pal, list(upal))
            self.assertGreaterEqual(m["pixels"] / ref, low, pid)
            self.assertGreater(m["delta_e"], 20, pid)               # グレーの素体は草・木と溶けない


if __name__ == "__main__":
    unittest.main()
