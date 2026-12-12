"""水辺タイル v2 を「今回のマップ以外の並べ方」で使っても破綻しないことの契約（scripts/water_autotile.py）。

- 辺の種類が同じなら、どのタイル・どの yaw の組み合わせでも（草原 v2・高台・崖・高台の川・滝・河口を含む
  全 100 種 × 隣り合わせ 2 方向）マス境界で水域が一致、上面の高さ差 ≤ 1、高台かどうかが一致、湖面はワールドの
  模様のまま、川面は両側で同じ色・同じ高さ（低い川 z=8 / 高台の川 z=20）
- ランダムな湖岸・川網、高さつきの地形（高台の源流 → 滝 → 川 → 河口 → 湖）を resolve で組んでも辺の種類が
  全部合い、継ぎ目指標が 1 未満
- 合わない並び（川が湖岸の角に出る、川の片側だけ開く、崖を横に流れる、湖と高台が同じマス）は EdgeMismatch で止まる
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
    """辺に沿った各列の地形の最上段（飾りの房は除く）。高台の列は 2S 未満、低い列は S 未満で見る。
    外周 2 vox には飾りを置かないので、境界の列の S+2 段より上にあるのは高台の地形だけ。"""
    high = (col[:, S + 2:2 * S] > 0).any(axis=1) if col.shape[1] > S + 2 else np.zeros(len(col), bool)
    cut = np.where(high, 2 * S, S)
    z = np.array([c - 1 - np.argmax((row[:c] > 0)[::-1]) for row, c in zip(col, cut)])
    return z, col[np.arange(len(col)), z]


def is_high(col):
    return (col[:, S + 2:2 * S] > 0).any(axis=1) if col.shape[1] > S + 2 else np.zeros(len(col), bool)


def world_lake_line(side_of_a, tx_a=0):
    """ワールドの湖面模様の、A（原点のマス）側の境界列と隣のマスの境界列。"""
    w = W.lake_surface_world()
    if side_of_a == "E":
        return w[T - 1], w[0]
    return w[:, T - 1], w[:, 0]


random_layout = A.random_layout


def seam_all(field):
    """上面の輝度の、マス境界をまたぐ差 ÷ マス内の差（水面・高台も含む）。"""
    return B.seam_all(field, PAL)


class EdgeContractTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.keys = A.all_keys()
        cls.placed = {k: np.rot90(B._new_tile(*k), k[1], axes=(0, 1)) for k in cls.keys}

    def test_every_asset_has_an_edge_entry(self):
        table = A.edge_table()
        water_ids = {k for k in table if not k.startswith("tile_grass")}
        self.assertEqual(water_ids, set(W.tile_builders()))
        self.assertEqual(len(table), 4 + 3 * 4 + 4 * 4 + 5 * 4 + 4 + 4 * 4 + 5 * 4 + 4 + 4)

    def test_sides_follow_the_tile_content(self):
        """辺の種類は、実際の境界列の水域と一致する（L00 は全部湖、L11 は水なし、R は川あり、半分は片側だけ）。"""
        for key in self.keys:
            g = self.placed[key]
            for side, kind in A.sides(*key).items():
                col = boundary(g, side)
                _, c = top(col)
                hi = is_high(col)
                lake, river = np.isin(c, LAKE), np.isin(c, RIVER)
                if kind in ("H11", "RH"):
                    self.assertTrue(hi.all(), (key, side))
                elif kind in ("C01", "C10"):   # C01: 先頭（西 / 南）が低い、末尾が高台
                    self.assertFalse((lake | river).any(), (key, side))
                    self.assertTrue(hi.any() and not hi.all(), (key, side))
                    self.assertEqual(bool(hi[-1]), kind == "C01", (key, side))
                    self.assertEqual(bool(hi[0]), kind == "C10", (key, side))
                    continue
                else:
                    self.assertFalse(hi.any(), (key, side))
                if kind == "L00":
                    self.assertTrue(lake.all(), (key, side))
                elif kind in ("L11", "H11"):
                    self.assertFalse((lake | river).any(), (key, side))
                elif kind in ("R", "RH"):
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
                self.assertTrue((is_high(boundary(self.placed[a], sa)) == is_high(boundary(self.placed[b], sb))).all(), msg)
                self.assertLessEqual(int(np.abs(za - zb).max()), 1, msg)
                river_z = W.RIVER_H_Z if kind == "RH" else W.RIVER_Z
                self.assertTrue((za[la] == W.LAKE_Z).all() and (za[ra] == river_z).all(), msg)
                # 川面: 境界の両側で同じ色（断面だけで決まる）
                self.assertTrue((ca[ra] == cb[rb]).all(), msg)
                # 湖面: 岸から離れた所はワールドの模様そのもの（深水・睡蓮・葦も yaw に関係なく）
                if kind == "L00":
                    wa, wb = world_line[sa]
                    self.assertTrue((ca == wa).all() and (cb == wb).all(), msg)
        self.assertGreater(pairs, 2500)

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
        with self.assertRaises(ValueError):
            A.asset_id("plateau:a", 2)

    def test_new_edge_kinds(self):
        self.assertEqual(A.sides("waterfall", 0), {"N": "RH", "S": "R", "E": "C01", "W": "C01"})
        self.assertEqual(A.sides("mouth", 0), {"N": "R", "S": "L00", "E": "L01", "W": "L01"})
        self.assertEqual(A.sides("cliff:straight", 0), {"N": "H11", "S": "L11", "E": "C01", "W": "C01"})
        # 回すと開いた辺も回る（yaw +90: 北 → 西）
        self.assertEqual(A.sides("waterfall", 1)["W"], "RH")
        self.assertEqual(A.sides("waterfall", 1)["E"], "R")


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
        self.assertEqual(A.check(B.highland_layout()), [])


class HighlandLayoutTest(unittest.TestCase):
    def test_showcase_runs_from_the_springs_to_the_lake(self):
        layout = B.highland_layout()
        keys = [key for row in layout for key, _ in row]
        self.assertEqual(keys.count("waterfall"), 2)
        self.assertEqual(keys.count("mouth"), 1)
        self.assertEqual(keys.count("riverh:end"), 2)
        self.assertIn("river:t_junction", keys)
        field = B.assemble(layout, B._new_tile)
        self.assertLess(seam_all(field), 1.0)

    def test_random_terrain_joins(self):
        kinds = set()
        for seed in range(10):
            land, rivers, layout = A.random_terrain(9, 7, seed, springs=4)
            self.assertEqual(A.check(layout), [], seed)
            # 湖と高台が同じマスに入らない
            for tx in range(9):
                for ty in range(7):
                    c = A.corners_of(land, tx, ty)
                    self.assertFalse(0 in c and 2 in c, (seed, tx, ty))
            self.assertLess(seam_all(B.assemble(layout, B._new_tile)), 1.0, seed)
            kinds |= {key.split(":")[0] for row in layout for key, _ in row}
        self.assertTrue({"plateau", "cliff", "riverh", "waterfall", "mouth", "river", "shore", "grass"} <= kinds, kinds)

    def test_any_river_level_and_kind_joins(self):
        """高台だけ・草原だけの密な川網も（高台の川の 5 種がそろう）。"""
        kinds = set()
        for seed in range(3):
            layout = random_layout(7, 5, 200 + seed, water=0.0, river_p=0.6)
            high = [[(key.replace("river:", "riverh:").replace("grass:", "plateau:"), k) for key, k in row]
                    for row in layout]
            self.assertEqual(A.check(high), [])
            self.assertLess(seam_all(B.assemble(high, B._new_tile)), 1.0, seed)
            kinds |= {key for row in high for key, _ in row if key.startswith("riverh:")}
        self.assertEqual(kinds, {f"riverh:{k}" for k in W.RIVER_EDGES})


class MismatchTest(unittest.TestCase):
    def test_river_into_lake_is_refused(self):
        land = np.ones((4, 3), int)
        land[2:, :] = 0                       # 東半分が湖（川が湖岸を横から突く）
        with self.assertRaises(A.EdgeMismatch):
            A.resolve(land, {(1, 0): {"E", "W"}})

    def test_one_sided_river_is_refused(self):
        land = np.ones((4, 3), int)
        with self.assertRaises(A.EdgeMismatch):
            A.resolve(land, {(0, 0): {"E"}})

    def test_river_mouth_needs_a_straight_shore(self):
        land = np.ones((3, 4), int)
        land[:, 0] = 0
        land[:, 1] = 0                        # 南 2 列が湖: マス (1,1) は湖岸の直線
        layout = A.resolve(land, {(1, 2): {"S"}, (1, 1): {"N"}})
        self.assertEqual(layout[1][1], ("mouth", 0))
        land[2, 2] = 0                        # 角を湖にすると直線でなくなる
        with self.assertRaises(A.EdgeMismatch):
            A.resolve(land, {(1, 2): {"S"}, (1, 1): {"N", "E"}})

    def test_waterfall_needs_a_straight_cliff_crossed_downhill(self):
        land = np.ones((3, 5), int)
        land[:, 3:] = 2                       # 北が高台: マス (1,2) は崖の直線
        self.assertEqual(A.resolve(land, {(1, 3): {"S"}, (1, 2): {"N", "S"}, (1, 1): {"N"}})[2][1], ("waterfall", 0))
        with self.assertRaises(A.EdgeMismatch):      # 崖に沿って横に流れる
            A.resolve(land, {(0, 2): {"E"}, (1, 2): {"W", "E"}, (2, 2): {"W"}})

    def test_lake_next_to_high_ground_is_refused(self):
        land = np.ones((3, 3), int)
        land[0, 0] = 0
        land[1, 1] = 2
        with self.assertRaises(A.EdgeMismatch):
            A.resolve(land)

    def test_check_reports_bad_neighbours(self):
        layout = [[("river:straight", 1), ("deep", 0)]]
        self.assertTrue(A.check(layout))


if __name__ == "__main__":
    unittest.main()
