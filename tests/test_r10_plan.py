"""R10-S02: 粗解像度の空間計画・部屋/ポータルグラフ・計画層の局所修復。"""
import unittest

import numpy as np

from scripts.r10_spatial.units import AGENT_PRESETS
from scripts.r10_spatial import plan as P
from scripts.r10_spatial import plan_eval as E
from scripts.r10_spatial import repair as R
from scripts.r10_spatial.report import build_report

HUMAN = AGENT_PRESETS["humanoid_base3h"]
BOSS = AGENT_PRESETS["boss_large"]


def slope_ok(plan):
    f, t = plan.grid.floor, plan.grid.tier.astype(int)
    for ax in (0, 1):
        a = [slice(None)] * 2
        b = [slice(None)] * 2
        a[ax], b[ax] = slice(0, -1), slice(1, None)
        both = f[tuple(a)] & f[tuple(b)]
        if (np.abs(t[tuple(a)] - t[tuple(b)])[both] > 1).any():
            return False
    return True


class GeneratorTest(unittest.TestCase):
    def test_deterministic_and_seed_sensitive(self):
        for gen in (P.generate_bsp, P.generate_graph_guided):
            a, b, c = gen(40, 40, seed=5), gen(40, 40, seed=5), gen(40, 40, seed=6)
            self.assertTrue(np.array_equal(a.grid.floor, b.grid.floor), gen.__name__)
            self.assertTrue(np.array_equal(a.grid.tier, b.grid.tier))
            self.assertFalse(np.array_equal(a.grid.floor, c.grid.floor), gen.__name__)

    def test_graph_is_connected_and_portals_reference_rooms(self):
        for gen in (P.generate_bsp, P.generate_graph_guided):
            for seed in range(8):
                plan = gen(48, 48, seed=seed)
                ids = {r.id for r in plan.rooms}
                self.assertGreaterEqual(len(ids), 4)
                self.assertTrue(plan.is_connected(), (gen.__name__, seed))
                for pt in plan.portals:
                    self.assertIn(pt.a, ids)
                    self.assertIn(pt.b, ids)
                    self.assertNotEqual(pt.a, pt.b)
                self.assertIn(plan.entrance, ids)
                self.assertIn(plan.exit, ids)
                self.assertNotEqual(plan.entrance, plan.exit)

    def test_slopes_are_walkable_steps(self):
        for seed in range(6):
            self.assertTrue(slope_ok(P.generate_graph_guided(48, 48, seed=seed)))
            self.assertTrue(slope_ok(P.generate_bsp(48, 48, seed=seed)))

    def test_loops_and_dead_ends_controlled(self):
        tree = P.generate_graph_guided(60, 60, seed=3, loop_ratio=0.0)
        loopy = P.generate_graph_guided(60, 60, seed=3, loop_ratio=0.6)
        self.assertEqual(tree.loop_count(), 0)
        self.assertGreater(loopy.loop_count(), 0)
        self.assertGreaterEqual(tree.dead_end_count(), 2)

    def test_floor_stays_inside_border(self):
        plan = P.generate_graph_guided(40, 40, seed=1)
        f = plan.grid.floor
        self.assertFalse(f[0].any() or f[-1].any() or f[:, 0].any() or f[:, -1].any())


class PlanEvalTest(unittest.TestCase):
    def test_required_width_by_agent(self):
        self.assertEqual(E.required_width_cells(HUMAN), 1)
        self.assertEqual(E.required_width_cells(BOSS), 2)

    def test_narrow_corridor_blocks_boss_not_human(self):
        plan = P.generate_bsp(48, 48, seed=2, corridor_width=1)
        self.assertTrue(E.predict_reach(plan, HUMAN).entrance_to_exit)
        self.assertFalse(E.predict_reach(plan, BOSS).entrance_to_exit)
        wide = P.generate_bsp(48, 48, seed=2, corridor_width=3)
        self.assertTrue(E.predict_reach(wide, BOSS).entrance_to_exit)

    def test_step_height_limits_prediction(self):
        plan = P.generate_graph_guided(40, 40, seed=4)
        plan.grid.tier[plan.grid.floor] *= 3          # 急な段差に変形
        # 段差 1.5m は人型 step_up(0.5m) を超える箇所があれば到達が減る（増えない）
        base = E.predict_reach(P.generate_graph_guided(40, 40, seed=4), HUMAN).reached_cells
        steep = E.predict_reach(plan, HUMAN).reached_cells
        self.assertLessEqual(steep, base)

    def test_metrics(self):
        plan = P.generate_graph_guided(48, 48, seed=7, loop_ratio=0.3)
        m = E.plan_metrics(plan, HUMAN)
        for k in ("reached_ratio", "path_len_tiles", "detour", "rooms_reached", "plazas", "min_portal_width"):
            self.assertIn(k, m)
        self.assertGreaterEqual(m["detour"], 1.0)


class RepairTest(unittest.TestCase):
    def _broken(self, seed=11):
        plan = P.generate_graph_guided(48, 48, seed=seed, loop_ratio=0.0)
        # 入口から出口への唯一の経路上のポータルを切る（壁で潰す）
        pt = max(plan.portals, key=lambda q: len(q.cells))
        cells = np.array(pt.cells)
        mid = cells[len(cells) // 2]
        before = plan.grid.floor.copy()
        plan.grid.floor[mid[0] - 3:mid[0] + 4, mid[1] - 3:mid[1] + 4] &= (plan.grid.room_id[mid[0] - 3:mid[0] + 4, mid[1] - 3:mid[1] + 4] >= 0)
        return plan, before

    def test_repair_restores_reachability_within_budget(self):
        plan, _ = self._broken()
        self.assertFalse(E.predict_reach(plan, HUMAN).all_rooms_connected)
        rep = R.repair_plan(plan, HUMAN, budget_cells=300)
        self.assertTrue(rep.success, rep.reason)
        self.assertTrue(E.predict_reach(plan, HUMAN).all_rooms_connected)
        self.assertGreater(rep.changed_cells, 0)
        self.assertLessEqual(rep.changed_cells, 300)
        self.assertTrue(slope_ok(plan))

    def test_repair_is_noop_when_already_ok(self):
        plan = P.generate_graph_guided(48, 48, seed=3)
        floor0 = plan.grid.floor.copy()
        rep = R.repair_plan(plan, HUMAN, budget_cells=300)
        self.assertTrue(rep.success)
        self.assertEqual(rep.changed_cells, 0)
        self.assertTrue(np.array_equal(plan.grid.floor, floor0))

    def test_protected_cells_never_change(self):
        plan, _ = self._broken()
        prot = np.zeros_like(plan.grid.floor)
        prot[:, :] = True                              # 全域保護 → 何も変えられない
        floor0 = plan.grid.floor.copy()
        rep = R.repair_plan(plan, HUMAN, budget_cells=300, protected=prot)
        self.assertFalse(rep.success)
        self.assertEqual(rep.reason, "protected_blocks_path")
        self.assertTrue(np.array_equal(plan.grid.floor, floor0))

    def test_budget_exceeded_is_reported_and_rolled_back(self):
        plan, _ = self._broken()
        floor0 = plan.grid.floor.copy()
        rep = R.repair_plan(plan, HUMAN, budget_cells=2)
        self.assertFalse(rep.success)
        self.assertEqual(rep.reason, "budget_exceeded")
        self.assertTrue(np.array_equal(plan.grid.floor, floor0))

    def test_widening_for_large_agent(self):
        plan = P.generate_bsp(48, 48, seed=2, corridor_width=1)
        self.assertFalse(E.predict_reach(plan, BOSS).entrance_to_exit)
        rep = R.repair_plan(plan, BOSS, budget_cells=800)
        self.assertTrue(rep.success, rep.reason)
        self.assertTrue(E.predict_reach(plan, BOSS).entrance_to_exit)


class CalibrationSplitTest(unittest.TestCase):
    def test_seed_sets_are_disjoint(self):
        self.assertFalse(set(E.CALIBRATION_SEEDS) & set(E.EVAL_SEEDS))

    def test_harness_reports_before_after_separately(self):
        out = E.evaluate_generator(P.generate_graph_guided, {"loop_ratio": 0.2}, seeds=range(1000, 1006),
                                   agent=HUMAN, w=48, d=48)
        for k in ("n", "reach_raw", "reach_repaired", "mean_changed_ratio", "failures"):
            self.assertIn(k, out)
        self.assertEqual(out["n"], 6)
        self.assertGreaterEqual(out["reach_repaired"], out["reach_raw"])


class ReportTest(unittest.TestCase):
    def test_report_is_json_serializable_and_lists_unverified(self):
        import json
        plan = P.generate_graph_guided(40, 40, seed=9)
        rep = build_report(plan, [HUMAN, BOSS], repair=None)
        s = json.dumps(rep)
        self.assertIn("humanoid_base3h", s)
        self.assertIn("unverified", rep)
        self.assertEqual(rep["resolution"]["plan_cell_m"], 1.0)


if __name__ == "__main__":
    unittest.main()
