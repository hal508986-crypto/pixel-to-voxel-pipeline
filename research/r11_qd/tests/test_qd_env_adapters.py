"""R11-S03: 樹木・樽・井戸アダプタ（既存 procedural_* を任意引数で変形）の較正・決定論・再生成。"""
import unittest

import numpy as np

from scripts import procedural_props as pp
from scripts import procedural_tree as pt
from research.r11_qd.qd.adapters import env_props as E
from research.r11_qd.qd.algorithms import SearchConfig, run_search
from research.r11_qd.qd.features import GeometryFeatureExtractor, extract_features
from research.r11_qd.qd.interfaces import VoxelAsset
from research.r11_qd.qd.quality import LightweightQualityEvaluator
from research.r11_qd.qd.registry import build


def _default_assets():
    IND, PAL = E._palette()
    colors = pt.TreeColors(*(IND[n] for n in ("leaf_d", "leaf", "leaf_lt", "leaf_h", "trunk_d", "trunk", "trunk_lt")))
    return {
        "tree": (pt.build_broadleaf_tree(24, colors, 701), E.tree_profile(), PAL),
        "barrel": (pp.barrel(IND), E.barrel_profile(), PAL),
        "well": (pp.well(IND), E.well_profile(), PAL),
    }


class CalibrationTest(unittest.TestCase):
    def test_shipped_default_outputs_pass_gates_with_high_fitness(self):
        """評価器の較正: 既存ビルダーの既定出力が不合格・低評価になるプロファイルは採用しない。"""
        for name, (grid, prof, pal) in _default_assets().items():
            a = VoxelAsset("d", name, grid, pal, 24.0, 0, [], {}, "m", "1")
            rep = LightweightQualityEvaluator(prof).evaluate(a, extract_features(a))
            self.assertTrue(rep.passed_hard_gates, (name, rep.failure_reasons))
            self.assertGreater(rep.fitness, 0.85, name)


class AdapterTest(unittest.TestCase):
    def test_deterministic_and_seed_dependent_only_for_tree(self):
        v = np.random.default_rng(9).random(8)
        t = E.BroadleafTreeGenerator()
        self.assertEqual(t.generate(v, 5).content_hash(), t.generate(v, 5).content_hash())
        self.assertNotEqual(t.generate(v, 5).geometry_hash(), t.generate(v, 6).geometry_hash())
        for g in (E.BarrelGenerator(), E.WellGenerator()):
            w = np.random.default_rng(2).random(g.param_space().dim)
            self.assertEqual(g.generate(w, 1).content_hash(), g.generate(w, 99).content_hash())

    def test_parameters_change_geometry_not_colour(self):
        g = E.BarrelGenerator()
        a = g.generate([0.1] * 6, 1)
        b = g.generate([0.9] * 6, 1)
        self.assertNotEqual(a.geometry_hash(), b.geometry_hash())
        self.assertEqual(a.palette, b.palette)

    def test_slime_is_static_proxy_without_rig_claim(self):
        a = E.SlimeGenerator().generate([0.5] * 4, 1)
        self.assertIn("none", a.metadata["skeleton_contract"])
        self.assertLessEqual(max(a.grid.shape[:2]), 48)

    def test_infeasible_trees_are_rejected_not_archived(self):
        gen, ext, ev = build("env_tree")
        g, e, q = gen(), ext(), ev()
        v = np.array([0.5, 1.0, 0.5, 0.0, 1.0, 0.0, 0.5, 0.5])   # 樹冠が幹の上に浮く
        a = g.generate(v, 1)
        rep = q.evaluate(a, e.features(a))
        self.assertFalse(rep.passed_hard_gates)

    def test_search_and_regeneration_for_each_env_category(self):
        for cat in ("env_tree", "env_barrel", "env_well", "monster_slime_proxy"):
            gen, ext, ev = build(cat)
            r = run_search("map_elites", gen(), ext(), ev(), SearchConfig(budget=40, seed=3, batch_size=8))
            self.assertGreater(len(r.archive), 2, cat)
            e = next(iter(r.archive.elites().values()))
            rc = e.payload["recipe"]
            self.assertEqual(gen().generate(rc["genotype"], rc["seed"]).content_hash(), e.payload["content_hash"], cat)


if __name__ == "__main__":
    unittest.main()
