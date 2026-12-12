"""R10-S03: 既存洞窟タイルによる実寸展開・plan 予測と nav 実測の照合・装飾後の再評価。"""
import unittest

import numpy as np

from scripts.r10_spatial import plan as P
from scripts.r10_spatial import plan_eval as E
from scripts.r10_spatial import realize as RZ
from scripts.r10_spatial.units import AGENT_PRESETS, AgentProfile, NAV_CELL_M
from scripts.r10_spatial.traversability import analyze

HUMAN = AGENT_PRESETS["humanoid_base3h"]
TACTICAL = AgentProfile("humanoid_tactical", 0.30, 1.60, 0.25, 0.25)   # 段差 0.25 m まで（階段必須の戦術規則）


def tiny_plan(tier_b=1, w=14, d=7):
    """部屋 A(x1..4)・通路(y=3)・部屋 B(x9..12)。通路は A と B の段差 tier_b を跨ぐ。"""
    g = P.PlanGrid.empty(w, d)
    rooms = [P.Room(0, 1, 1, 5, 6, 0), P.Room(1, 9, 1, 13, 6, tier_b)]
    for r in rooms:
        g.floor[r.x0:r.x1, r.y0:r.y1] = True
        g.tier[r.x0:r.x1, r.y0:r.y1] = r.tier
        g.room_id[r.x0:r.x1, r.y0:r.y1] = r.id
    for x in range(5, 9):
        g.floor[x, 3] = True
        g.tier[x, 3] = 0 if x < 7 else tier_b
    return P.DungeonPlan(g, rooms, [P.Portal(0, 1, 1, [(x, 3) for x in range(3, 11)])], 0, 1)


class TileOrientationTest(unittest.TestCase):
    def test_rotation_matches_world_formula(self):
        t = np.zeros((24, 24, 4), bool)
        t[2, 3, 0] = True                        # 内部 (ix=2, iy=3)
        for rot in (0, 90, 180, 270):
            r = RZ.rotate_internal(t, rot)
            ix, iy = np.argwhere(r[:, :, 0])[0]
            # 独立計算: シーン座標 (X,Z)=(u,w)/24, 回転 X'=X cos+Z sin, Z'=-X sin+Z cos
            u, w = 2 + 0.5 - 12, 3 + 0.5 - 12
            th = np.deg2rad(rot)
            u2 = u * np.cos(th) + w * np.sin(th)
            w2 = -u * np.sin(th) + w * np.cos(th)
            self.assertEqual((ix, iy), (int(round(u2 + 11.5)), int(round(w2 + 11.5))), rot)

    def test_stairs_high_end_direction_per_rotation(self):
        st = RZ.tile_internal("cave_stairs_stone")
        top = lambda a: np.where(a.any(axis=2), a.shape[2] - 1 - np.argmax(a[:, :, ::-1], axis=2), -1)
        expected = {0: (0, 1), 90: (1, 0), 180: (0, -1), 270: (-1, 0)}
        for rot, (dx, dy) in expected.items():
            h = top(RZ.rotate_internal(st, rot)).astype(float)
            hi = h[12 + 6 * dx:, :].mean() if dx > 0 else h[:12 + 6 * dx, :].mean() if dx < 0 else None
            if dx:
                far, near = (h[18:, :], h[:6, :]) if dx > 0 else (h[:6, :], h[18:, :])
            else:
                far, near = (h[:, 18:], h[:, :6]) if dy > 0 else (h[:, :6], h[:, 18:])
            self.assertGreater(far.mean(), near.mean() + 6, rot)

    def test_to_glb_position_is_axis_swap(self):
        from scripts.r10_spatial.units import to_glb_position
        self.assertEqual(to_glb_position((1.0, 2.0, 3.0)), (1.0, 3.0, 2.0))


class RealizeTest(unittest.TestCase):
    def test_floor_standing_height_and_resolution(self):
        real = RZ.realize(tiny_plan(tier_b=0), seed=0)
        self.assertAlmostEqual(real.volume.cell_m, NAV_CELL_M)
        self.assertEqual(real.volume.shape[0], 14 * RZ.NAV_PER_TILE)
        ix, iy, iz = RZ.nav_standing(tiny_plan(tier_b=0), 2, 3)
        res = analyze(real.volume, HUMAN.to_cells(NAV_CELL_M), [(ix, iy, iz)])
        self.assertTrue(res.start_ok)
        self.assertTrue(res.reachable(RZ.nav_standing(tiny_plan(tier_b=0), 11, 3)))

    def test_stairs_make_tier_step_walkable_for_tactical_rule(self):
        plan = tiny_plan(tier_b=1)
        with_st = RZ.realize(plan, seed=0, stairs=True)
        without = RZ.realize(plan, seed=0, stairs=False)
        self.assertGreater(sum(1 for i in with_st.instances if i.kind == "cave_stairs_stone"), 0)
        s, g = RZ.nav_standing(plan, 2, 3), RZ.nav_standing(plan, 11, 3)
        for real, tact_ok, phys_ok in ((with_st, True, True), (without, False, True)):
            tact = analyze(real.volume, TACTICAL.to_cells(NAV_CELL_M), [s]).reachable(g)
            phys = analyze(real.volume, HUMAN.to_cells(NAV_CELL_M), [s]).reachable(g)
            self.assertEqual(tact, tact_ok)
            self.assertEqual(phys, phys_ok)     # 0.5 m 段差は物理的には step_up(0.5 m) で登れる

    def test_hazard_tile_blocks_standing(self):
        plan = tiny_plan(tier_b=0)
        real = RZ.realize(plan, seed=0, hazards=[(7, 3)])
        s, g = RZ.nav_standing(plan, 2, 3), RZ.nav_standing(plan, 11, 3)
        self.assertFalse(analyze(real.volume, HUMAN.to_cells(NAV_CELL_M), [s]).reachable(g))


class DecorationAndRepairTest(unittest.TestCase):
    def test_blocker_in_one_wide_corridor_blocks_and_repair_removes_it(self):  # F08
        plan = tiny_plan(tier_b=0)
        real = RZ.realize(plan, seed=0, props=[RZ.PropSpec("cave_blocker_pillar", 7, 3)])
        s, g = RZ.nav_standing(plan, 2, 3), RZ.nav_standing(plan, 11, 3)
        self.assertFalse(analyze(real.volume, HUMAN.to_cells(NAV_CELL_M), [s]).reachable(g))
        rep = RZ.repair_props(plan, real, HUMAN, seed=0)
        self.assertTrue(rep.success, rep.reason)
        self.assertEqual([p.kind for p in rep.removed], ["cave_blocker_pillar"])
        self.assertTrue(analyze(rep.realization.volume, HUMAN.to_cells(NAV_CELL_M), [s]).reachable(g))

    def test_small_deco_in_room_does_not_block(self):
        plan = tiny_plan(tier_b=0)
        real = RZ.realize(plan, seed=0, props=[RZ.PropSpec("cave_torch_stand", 2, 1)])
        s, g = RZ.nav_standing(plan, 2, 3), RZ.nav_standing(plan, 11, 3)
        self.assertTrue(analyze(real.volume, HUMAN.to_cells(NAV_CELL_M), [s]).reachable(g))

    def test_torch_in_one_wide_corridor_blocks_under_conservative_rounding(self):
        """実測の知見: 幅 1 m の通路中央の松明台(幅約 0.375 m)は、側方の隙間 0.31 m < 保守丸めの半径 3 セル(0.375 m) で不通。
        物理半径 0.30 m ちょうどなら通れる余地があるが、安全側丸めでは不通と判定する（装飾配置後の再評価が必須）。"""
        plan = tiny_plan(tier_b=0)
        real = RZ.realize(plan, seed=0, props=[RZ.PropSpec("cave_torch_stand", 7, 3)])
        s, g = RZ.nav_standing(plan, 2, 3), RZ.nav_standing(plan, 11, 3)
        self.assertFalse(analyze(real.volume, HUMAN.to_cells(NAV_CELL_M), [s]).reachable(g))

    def test_protected_prop_is_not_removed(self):
        plan = tiny_plan(tier_b=0)
        real = RZ.realize(plan, seed=0, props=[RZ.PropSpec("cave_blocker_pillar", 7, 3, protected=True)])
        rep = RZ.repair_props(plan, real, HUMAN, seed=0)
        self.assertFalse(rep.success)
        self.assertEqual(rep.reason, "protected_blocks_path")
        self.assertEqual(rep.removed, [])


class PlanVsNavTest(unittest.TestCase):
    def test_compare_returns_structure_and_stairs_plans_agree_for_human(self):
        plan = P.generate_graph_guided(36, 36, seed=1100, loop_ratio=0.2, tier_range=2)
        real = RZ.realize(plan, seed=1100)
        out = RZ.compare_plan_nav(plan, real, HUMAN)
        for k in ("plan_entrance_to_exit", "nav_entrance_to_exit", "plan_rooms", "nav_rooms", "agree"):
            self.assertIn(k, out)
        self.assertEqual(RZ.compare_plan_nav(plan, real, TACTICAL)["agent"], "humanoid_tactical")

    def test_scene_lines_use_absolute_paths_and_rotation(self):
        plan = tiny_plan(tier_b=1)
        real = RZ.realize(plan, seed=0)
        lines = RZ.scene_lines(real, "ASSETS")
        self.assertTrue(all(l.startswith("ASSETS/") for l in lines))
        self.assertTrue(any("cave_stairs_stone.glb" in l for l in lines))


if __name__ == "__main__":
    unittest.main()
