"""水辺タイル v2 を「今回のマップ以外の並べ方」で使っても破綻しないことの契約（scripts/water_autotile.py）。

- 辺の種類が同じなら、どのタイル・どの yaw の組み合わせでも（草原 v2 を含む全 52 種 × 隣り合わせ 2 方向）
  マス境界で水域が一致、上面の高さ差 ≤ 1、湖面はワールドの模様のまま、川面は両側で同じ色、陸は草原 v2 のまま
- ランダムな湖岸・川網を resolve で組んでも辺の種類が全部合い、継ぎ目指標が 1 未満
- 合わない並び（川が湖に出る、川の片側だけ開く）は EdgeMismatch で止まる
"""
import itertools
import unittest

import numpy as np

from scripts import procedural_water_tiles as W
from scripts import build_srpg_water_v2 as B
from scripts import water_autotile as A

T, S = W.T, W.S
PAL = {i + 1: c for i, c in enumerate(W.PALETTE)}
LAKE = W.water_slots("water_")
RIVER = W.water_slots("wat_")
OPP_STEP = {"E": "W", "N": "S"}


def boundary(g, side):
    """辺に接する 1 列（辺に沿って西→東 / 南→北）。"""
    return {"E": g[T - 1], "W": g[0], "N": g[:, T - 1], "S": g[:, 0]}[side]


def top(col):
    occ = col[:, :S] > 0
    z = S - 1 - np.argmax(occ[:, ::-1], axis=1)
    return z, col[np.arange(len(col)), z]


def world_lake_line(side_of_a, tx_a=0):
    """ワールドの湖面模様の、A（原点のマス）側の境界列と隣のマスの境界列。"""
    w = W.lake_surface_world()
    if side_of_a == "E":
        return w[T - 1], w[0]
    return w[:, T - 1], w[:, 0]


random_layout = A.random_layout


def seam_all(field):
    """上面の輝度の、マス境界をまたぐ差 ÷ マス内の差（水面も含む）。"""
    col, _ = B.top_surface(field[:, :, :S])
    lut = np.zeros(256)
    for i, c in PAL.items():
        lut[i] = 0.299 * c[0] + 0.587 * c[1] + 0.114 * c[2]
    lum = lut[col]
    r = []
    for ax in (0, 1):
        d = np.abs(np.diff(lum, axis=ax))
        m = np.zeros_like(d, bool)
        if ax == 0:
            m[T - 1::T, :] = True
        else:
            m[:, T - 1::T] = True
        r.append(d[m].mean() / d[~m].mean())
    return float(np.mean(r))


class EdgeContractTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.keys = A.all_keys()
        cls.placed = {k: np.rot90(B._new_tile(*k), k[1], axes=(0, 1)) for k in cls.keys}

    def test_every_asset_has_an_edge_entry(self):
        table = A.edge_table()
        water_ids = {k for k in table if not k.startswith("tile_grass")}
        self.assertEqual(water_ids, set(W.tile_builders()))
        self.assertEqual(len(table), 4 + 3 * 4 + 4 * 4 + 5 * 4)

    def test_sides_follow_the_tile_content(self):
        """辺の種類は、実際の境界列の水域と一致する（L00 は全部湖、L11 は水なし、R は川あり、半分は片側だけ）。"""
        for key in self.keys:
            g = self.placed[key]
            for side, kind in A.sides(*key).items():
                _, c = top(boundary(g, side))
                lake, river = np.isin(c, LAKE), np.isin(c, RIVER)
                if kind == "L00":
                    self.assertTrue(lake.all(), (key, side))
                elif kind == "L11":
                    self.assertFalse((lake | river).any(), (key, side))
                elif kind == "R":
                    self.assertTrue(river.any() and not lake.any(), (key, side))
                else:   # L01: 先頭（西 / 南）が水、L10: 末尾が水
                    self.assertTrue(lake.any() and not lake.all(), (key, side))
                    first_water = kind == "L01"
                    self.assertEqual(bool(lake[0]), first_water, (key, side))
                    self.assertEqual(bool(lake[-1]), not first_water, (key, side))

    def test_all_matching_pairs_join_without_seams(self):
        world_line = {s: world_lake_line(s) for s in ("E", "N")}
        pairs = 0
        for a, b in itertools.product(self.keys, self.keys):
            for sa, sb in OPP_STEP.items():
                kind = A.sides(*a)[sa]
                if kind != A.sides(*b)[sb]:
                    continue
                pairs += 1
                za, ca = top(boundary(self.placed[a], sa))
                zb, cb = top(boundary(self.placed[b], sb))
                msg = (a, b, sa, kind)
                la, lb = np.isin(ca, LAKE), np.isin(cb, LAKE)
                ra, rb = np.isin(ca, RIVER), np.isin(cb, RIVER)
                self.assertTrue((la == lb).all() and (ra == rb).all(), msg)
                self.assertLessEqual(int(np.abs(za - zb).max()), 1, msg)
                self.assertTrue((za[la] == W.LAKE_Z).all() and (za[ra] == W.RIVER_Z).all(), msg)
                # 川面: 境界の両側で同じ色（断面だけで決まる）
                self.assertTrue((ca[ra] == cb[rb]).all(), msg)
                # 湖面: 岸から離れた所はワールドの模様そのもの（深水・睡蓮・葦も yaw に関係なく）
                if kind == "L00":
                    wa, wb = world_line[sa]
                    self.assertTrue((ca == wa).all() and (cb == wb).all(), msg)
        self.assertGreater(pairs, 1000)

    def test_lake_fill_tiles_can_take_any_yaw(self):
        world = W.lake_surface_world()
        for name in A.LAKE_FILL:
            for k in range(4):
                g = self.placed[(name, k)]
                ring = W.edge_distance() < W.EDGE_KEEP
                self.assertTrue((g[:, :, W.LAKE_Z][ring] == world[ring]).all(), (name, k))
        # 睡蓮・葦は yaw ごとに飾りの向きが変わる（並べたときの変化になる）
        lily = [self.placed[("lily", k)][:, :, W.LAKE_Z + 1] for k in range(4)]
        self.assertFalse(any((lily[0] == x).all() for x in lily[1:]))

    def test_rotating_grass_is_refused(self):
        with self.assertRaises(ValueError):
            A.asset_id("grass:a", 1)


class RandomLayoutTest(unittest.TestCase):
    def test_random_lakes_and_rivers_join(self):
        kinds = set()
        for seed in range(8):
            layout = random_layout(8, 6, seed)
            self.assertEqual(A.check(layout), [], seed)
            field = B.assemble(layout, B._new_tile)
            self.assertLess(seam_all(field), 1.0, seed)
            kinds |= {key.split(":")[0] for row in layout for key, _ in row}
            kinds |= {key for row in layout for key, _ in row if key.startswith("shore:")}
        self.assertTrue({"grass", "deep", "lily", "reeds", "river", "shore:straight", "shore:inner",
                         "shore:outer", "shore:saddle"} <= kinds, kinds)

    def test_dense_river_networks_join(self):
        kinds = set()
        for seed in range(3):
            layout = random_layout(7, 5, 100 + seed, water=0.0, river_p=0.6)
            self.assertEqual(A.check(layout), [])
            self.assertLess(seam_all(B.assemble(layout, B._new_tile)), 1.0, seed)
            kinds |= {key for row in layout for key, _ in row if key.startswith("river:")}
        self.assertEqual(kinds, {f"river:{k}" for k in W.RIVER_EDGES})

    def test_map_layout_is_consistent(self):
        self.assertEqual(A.check(B.map_layout()), [])


class MismatchTest(unittest.TestCase):
    def test_river_into_lake_is_refused(self):
        land = np.ones((4, 3), int)
        land[2:, :] = 0                       # 東半分が湖
        with self.assertRaises(A.EdgeMismatch):
            A.resolve(land, {(1, 0): {"E", "W"}})

    def test_one_sided_river_is_refused(self):
        land = np.ones((4, 3), int)
        with self.assertRaises(A.EdgeMismatch):
            A.resolve(land, {(0, 0): {"E"}})

    def test_check_reports_bad_neighbours(self):
        layout = [[("river:straight", 1), ("deep", 0)]]
        self.assertTrue(A.check(layout))


if __name__ == "__main__":
    unittest.main()
