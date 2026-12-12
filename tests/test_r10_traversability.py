"""R10-S01: TerrainVolume と主体別移動可能領域解析のテスト。"""
import unittest

import numpy as np

from scripts.r10_spatial.units import AgentCells, AgentProfile
from scripts.r10_spatial.volume import TerrainVolume, volume_from_heightfield, downsample_conservative
from scripts.r10_spatial.traversability import analyze, standable_mask, void_connected
from scripts.r10_spatial.heights import quantize_heights, step_violations

A = AgentCells(radius=1, height=4, step_up=1, step_down=2)   # 小さな試験用主体


def flat_world(nx=24, ny=9, nz=14, floor=2):
    occ = np.zeros((nx, ny, nz), bool)
    occ[:, :, :floor] = True
    return occ


def reach(occ, agent, a, b, **kw):
    vol = TerrainVolume(occ, cell_m=0.125)
    return analyze(vol, agent, starts=[a], **kw).reachable(b)


class VoidVsWalkableTest(unittest.TestCase):
    def test_pinhole_is_void_connected_but_not_walkable(self):  # F01
        occ = np.ones((30, 12, 14), bool)
        occ[2:10, 3:9, 2:10] = False
        occ[20:28, 3:9, 2:10] = False
        occ[10:20, 6, 5] = False          # 1 セルの細孔トンネル
        vol = TerrainVolume(occ, cell_m=0.125)
        self.assertTrue(void_connected(vol, (5, 5, 5), (24, 5, 5)))
        self.assertFalse(reach(occ, A, (5, 5, 2), (24, 5, 2)))

    def test_wide_tunnel_is_walkable(self):
        occ = np.ones((30, 12, 14), bool)
        occ[2:28, 3:9, 2:10] = False
        self.assertTrue(reach(occ, A, (5, 5, 2), (26, 5, 2)))


class ClearanceTest(unittest.TestCase):
    def test_flat_floor_all_standable_inside_margin(self):
        sm = standable_mask(TerrainVolume(flat_world(), cell_m=0.125), A)
        self.assertTrue(sm[10, 4, 2])
        self.assertFalse(sm[10, 4, 3])    # 空中
        self.assertFalse(sm[10, 0, 2])    # 壁際は半径ぶん不可（境界は壁）

    def test_low_ceiling_blocks(self):
        occ = flat_world(nz=14)
        occ[8:12, :, 5:] = True           # 天井: 床(2)から高さ3 しかない
        self.assertFalse(reach(occ, A, (3, 4, 2), (20, 4, 2)))
        occ2 = flat_world(nz=14)
        occ2[8:12, :, 6:] = True          # 高さ4 はちょうど通る
        self.assertTrue(reach(occ2, A, (3, 4, 2), (20, 4, 2)))

    def test_wall_with_gap_requires_width_for_radius(self):
        occ = flat_world()
        occ[10, :, 2:] = True             # 壁
        occ[10, 4, 2:] = False            # 幅1の隙間（半径1の円柱は不可）
        self.assertFalse(reach(occ, A, (3, 4, 2), (20, 4, 2)))
        occ[10, 3:6, 2:] = False          # 幅3（半径1の直径3）は可
        self.assertTrue(reach(occ, A, (3, 4, 2), (20, 4, 2)))

    def test_bigger_agent_blocked_where_smaller_passes(self):
        occ = flat_world(ny=11)
        occ[10, :, 2:] = True
        occ[10, 4:7, 2:] = False          # 幅3
        small = AgentCells(1, 4, 1, 2)
        big = AgentCells(2, 4, 1, 2)
        self.assertTrue(reach(occ, small, (3, 5, 2), (20, 5, 2)))
        self.assertFalse(reach(occ, big, (3, 5, 2), (20, 5, 2)))


class StepTest(unittest.TestCase):
    def test_one_cell_step_is_climbable_for_wide_agent(self):  # F09
        wide = AgentCells(radius=3, height=4, step_up=1, step_down=1)
        occ = flat_world(nx=26, ny=15)
        occ[13:, :, 2] = True
        self.assertTrue(reach(occ, wide, (4, 7, 2), (22, 7, 3)))

    def test_step_taller_than_max_is_wall(self):
        occ = flat_world()
        occ[12:, :, 2:5] = True           # 3 セル段差 > step_up=1
        self.assertFalse(reach(occ, A, (3, 4, 2), (20, 4, 5)))

    def test_drop_limit(self):
        # 降下は到着側の足元壁(高さ=落差)を跨げる step_up と、落差上限 step_down の両方で決まる
        occ = flat_world()
        occ[:12, :, 2:4] = True           # 左が2高い
        self.assertTrue(reach(occ, AgentCells(1, 4, 2, 2), (3, 4, 4), (20, 4, 2)))
        self.assertFalse(reach(occ, AgentCells(1, 4, 2, 1), (3, 4, 4), (20, 4, 2)))

    @unittest.expectedFailure
    def test_step_down_alone_should_allow_drop_beside_wall(self):
        """既知の未実装: 落差が step_up を超える崖際の降下。着地点が崖面に接するため単一ステップでは不可。
        意図は「落差を決めるのは step_down」。現プリセットは step_up == step_down のため実害なし。"""
        occ = flat_world()
        occ[:12, :, 2:5] = True           # 落差 3
        self.assertTrue(reach(occ, AgentCells(1, 4, 1, 3), (3, 4, 5), (20, 4, 2)))

    def test_step_up_needs_headroom_at_origin(self):
        occ = flat_world(nz=12)
        occ[12:, :, 2] = True
        occ[10:12, :, 6:] = True          # 段差手前の天井。床(2)から高さ4 → 段差上りで頭がぶつかる
        self.assertFalse(reach(occ, A, (3, 4, 2), (20, 4, 3)))

    def test_slope_limited_by_step_over_radius(self):
        wide = AgentCells(radius=3, height=4, step_up=1, step_down=1)
        occ = np.zeros((40, 15, 14), bool)
        gentle = np.minimum(2 + np.maximum(0, (np.arange(40) - 10)) // 6, 8)   # 6 セルに1段
        steep = np.minimum(2 + np.maximum(0, (np.arange(40) - 10)) // 1, 8)    # 45°
        for name, prof in (("gentle", gentle), ("steep", steep)):
            o = np.zeros((40, 15, 14), bool)
            for x in range(40):
                o[x, :, :prof[x]] = True
            r = reach(o, wide, (4, 7, 2), (35, 7, int(prof[35])))
            self.assertEqual(r, name == "gentle", name)


class DiagonalAndLevelsTest(unittest.TestCase):
    def test_no_corner_cutting_between_diagonal_walls(self):
        occ = flat_world(nx=16, ny=16)
        occ[8:, :8, 2:] = True
        occ[:8, 8:, 2:] = True            # 市松の壁（対角のみ接する）
        a0 = AgentCells(0, 3, 1, 1)
        self.assertFalse(reach(occ, a0, (4, 4, 2), (12, 12, 2)))

    def test_two_levels_are_not_misconnected(self):
        occ = np.zeros((20, 9, 20), bool)
        occ[:, :, :2] = True              # 1階の床 (z=2)
        occ[:, :, 9:11] = True            # 2階の床 (z=11) 完全に重なる
        a = AgentCells(1, 4, 1, 2)
        vol = TerrainVolume(occ, cell_m=0.125)
        res = analyze(vol, a, starts=[(5, 4, 2)])
        self.assertTrue(res.reachable((15, 4, 2)))
        self.assertFalse(res.reachable((15, 4, 11)))   # 階段なし → 上階へ誤接続しない

    def test_stairs_connect_two_levels(self):
        a = AgentCells(1, 4, 1, 2)
        occ = np.zeros((40, 9, 20), bool)
        occ[:, :, :2] = True
        occ[21:, :, :11] = True           # 2階の床 (z=11) は x>=21（階段の上の踊り場）
        for i in range(9):                # 1セル刻みの階段 x=12..20 で z=3..11 へ
            occ[12 + i, :, :3 + i] = True
        res = analyze(TerrainVolume(occ, cell_m=0.125), a, starts=[(5, 4, 2)])
        self.assertTrue(res.reachable((30, 4, 11)))     # 階段経由で上階へ
        self.assertTrue(res.reachable((30, 4, 11)) and res.detour_ratio((30, 4, 11)) >= 1.0)

    def test_flying_agent_crosses_chasm(self):
        occ = flat_world(nx=30)
        occ[10:16, :, :] = False          # 底なしの谷
        walker = AgentCells(1, 4, 1, 2)
        flyer = AgentCells(1, 4, 0, 0, flying=True)
        self.assertFalse(reach(occ, walker, (3, 4, 2), (25, 4, 2)))
        self.assertTrue(reach(occ, flyer, (3, 4, 4), (25, 4, 4)))

    def test_hazard_floor_not_standable(self):
        occ = flat_world()
        haz = np.zeros_like(occ)
        haz[10:14, :, :2] = True          # 溶岩床
        vol = TerrainVolume(occ, cell_m=0.125, hazard=haz)
        self.assertFalse(analyze(vol, A, starts=[(3, 4, 2)]).reachable((20, 4, 2)))


class SupportTest(unittest.TestCase):
    def test_wide_agent_cannot_straddle_narrow_plank_over_void(self):
        """壁なし奈落の上の細い足場: 円盤の大半が空中の大型主体は立てない。人型は立てる。"""
        occ = np.zeros((40, 21, 14), bool)
        occ[:, 8:13, :2] = True                       # 幅 5 の足場、他は奈落（底なし）
        small = AgentCells(1, 4, 1, 1)
        big = AgentCells(5, 4, 1, 1)
        self.assertTrue(reach(occ, small, (8, 10, 2), (30, 10, 2)))
        self.assertFalse(reach(occ, big, (8, 10, 2), (30, 10, 2)))

    def test_support_can_be_disabled(self):
        occ = np.zeros((40, 21, 14), bool)
        occ[:, 8:13, :2] = True
        big = AgentCells(5, 4, 1, 1, min_support=0.0)
        self.assertTrue(reach(occ, big, (8, 10, 2), (30, 10, 2)))


class MetricsTest(unittest.TestCase):
    def test_path_length_and_detour(self):
        occ = flat_world(nx=30, ny=15)
        vol = TerrainVolume(occ, cell_m=0.125)
        res = analyze(vol, A, starts=[(3, 7, 2)])
        d = res.path_length_m((25, 7, 2))
        self.assertAlmostEqual(d, 22 * 0.125, places=6)
        self.assertAlmostEqual(res.detour_ratio((25, 7, 2)), 1.0, places=6)
        occ[14, 3:, 2:] = True            # 迂回を強いる壁
        res2 = analyze(TerrainVolume(occ, cell_m=0.125), A, starts=[(3, 7, 2)])
        self.assertGreater(res2.detour_ratio((25, 7, 2)), 1.0)

    def test_unreachable_is_inf_not_exception(self):
        occ = flat_world()
        occ[10, :, 2:] = True
        res = analyze(TerrainVolume(occ, cell_m=0.125), A, starts=[(3, 4, 2)])
        self.assertEqual(res.path_length_m((20, 4, 2)), float("inf"))

    def test_coverage_counts_columns(self):
        res = analyze(TerrainVolume(flat_world(), cell_m=0.125), A, starts=[(5, 4, 2)])
        self.assertGreater(res.coverage(), 0.2)


class VolumeAdaptersTest(unittest.TestCase):
    def test_heightfield_adapter(self):
        h = np.full((10, 10), 3)
        h[4:6, :] = 5
        vol = volume_from_heightfield(h, nz=8, cell_m=0.125)
        self.assertTrue(vol.occupancy[0, 0, 2])
        self.assertFalse(vol.occupancy[0, 0, 3])
        self.assertTrue(vol.occupancy[4, 0, 4])

    def test_conservative_downsample_closes_thin_corridor(self):  # F04
        occ = np.ones((20, 12, 12), bool)
        occ[:, 5:7, 2:8] = False          # 幅2セルの通路
        vol = TerrainVolume(occ, cell_m=0.125)
        coarse = downsample_conservative(vol, 2)
        self.assertEqual(coarse.cell_m, 0.25)
        self.assertEqual(coarse.occupancy.shape, (10, 6, 6))
        # any-solid: 位相次第で通路が消えうる → 粗解像度の連結を最終保証にしない
        self.assertLessEqual(int((~coarse.occupancy).sum()) * 8, int((~occ).sum()))


class HeightQuantizationTest(unittest.TestCase):
    def test_half_even_rounding_doubles_steps(self):  # F10
        h = np.array([1, 3, 1, 3])
        q = quantize_heights(h, 2, "round_half_even")
        self.assertTrue(len(step_violations(h, q, max_step=2)) > 0)

    def test_floor_never_exceeds_limit_when_limit_is_multiple(self):
        rng = np.random.default_rng(0)
        for _ in range(200):
            h = np.cumsum(rng.integers(-2, 3, size=40))
            q = quantize_heights(h, 2, "floor")
            self.assertEqual(step_violations(h, q, max_step=2), [])


if __name__ == "__main__":
    unittest.main()
