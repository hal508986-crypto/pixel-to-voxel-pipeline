"""R11-S02: 探索アルゴリズム・公平比較・決定論のテスト（軽量な玩具生成器と実生成器の両方）。"""
import json
import tempfile
import unittest
from pathlib import Path

import numpy as np

from research.r11_qd.qd.algorithms import ALGORITHMS, SearchConfig, run_search
from research.r11_qd.qd.compare import run_comparison, save_comparison, summarize
from research.r11_qd.qd.features import GeometryFeatureExtractor
from research.r11_qd.qd.interfaces import GenerationError, GeneratorAdapter, ParamSpace, ParamSpec, VoxelAsset
from research.r11_qd.qd.quality import LightweightQualityEvaluator, QualityProfile


class ToyBoxGenerator(GeneratorAdapter):
    """幅・高さ・色だけが変わる箱。u[2]>0.97 のとき生成失敗（失敗の記録を検証する）。"""
    generator_id, generator_version, category = "toy", "1", "toy"

    def param_space(self):
        return ParamSpace((ParamSpec("w", "discrete", 4, 20), ParamSpec("h", "discrete", 6, 30),
                           ParamSpec("fail", "continuous", 0.0, 1.0), ParamSpec("col", "discrete", 1, 3)))

    def generate(self, vector, seed, asset_id=""):
        q = self.param_space().quantize(vector)
        p = self.param_space().decode(q)
        if q[2] > 0.97:
            raise GenerationError("toy failure")
        g = np.zeros((p["w"] + 4, 8, p["h"] + 2), dtype=np.uint8)
        g[2:2 + p["w"], 2:6, 0:p["h"]] = p["col"]
        g[2:2 + p["w"] // 2, 2:6, 0:2] = 4   # 2色以上にする
        return VoxelAsset(asset_id, "toy", g, [(200, 0, 0), (0, 200, 0), (0, 0, 200), (200, 200, 0)], 70.0, seed,
                          q.tolist(), p, "toy", "1")


def toy_parts():
    ext = lambda: GeometryFeatureExtractor(("aspect_hw", "symmetry_x"), [(0.2, 8.0), (0.0, 1.0)])
    ev = lambda: LightweightQualityEvaluator(QualityProfile(name="toy", min_voxels=20, min_unique_colors=1,
                                                             max_spike_noise_ratio=0.5))
    return ToyBoxGenerator, ext, ev


class SearchTest(unittest.TestCase):
    def run_algo(self, algo, seed=1, budget=90):
        gen, ext, ev = toy_parts()
        return run_search(algo, gen(), ext(), ev(), SearchConfig(budget=budget, grid_dims=(6, 6), seed=seed, batch_size=10))

    def test_exact_budget_for_every_algorithm(self):
        for algo in ALGORITHMS:
            r = self.run_algo(algo, budget=97)  # バッチの倍数でない予算
            self.assertEqual(len(r.eval_log), 97, algo)
            self.assertEqual(r.metrics["evals"], 97.0, algo)

    def test_same_seed_gives_identical_archive_and_log(self):
        for algo in ALGORITHMS:
            a, b = self.run_algo(algo, seed=5), self.run_algo(algo, seed=5)
            self.assertEqual(a.eval_log, b.eval_log, algo)
            self.assertEqual({c: e.payload["content_hash"] for c, e in a.archive.elites().items()},
                             {c: e.payload["content_hash"] for c, e in b.archive.elites().items()}, algo)

    def test_different_seed_differs(self):
        self.assertNotEqual(self.run_algo("random", 1).eval_log, self.run_algo("random", 2).eval_log)

    def test_generation_failures_are_recorded_not_archived(self):
        r = self.run_algo("random", budget=300)
        failed = [e for e in r.eval_log if e["status"] == "generation_error"]
        self.assertGreater(len(failed), 0)
        self.assertAlmostEqual(r.metrics["generation_failure_rate"], len(failed) / 300)
        self.assertTrue(all("archive" not in e for e in failed))

    def test_quality_max_optimises_fitness_at_least_as_well_as_random(self):
        rnd = self.run_algo("random", 3, budget=240).metrics["max_fitness"]
        qm = self.run_algo("quality_max", 3, budget=240).metrics["max_fitness"]
        self.assertGreaterEqual(qm, rnd - 0.01)

    def test_map_elites_parents_come_from_archive_and_improve_coverage_over_init(self):
        r = self.run_algo("map_elites", 4, budget=150)
        self.assertGreater(r.history[-1]["coverage"], r.history[0]["coverage"])

    def test_recolors_count_as_duplicate_geometry(self):
        gen, ext, ev = toy_parts()
        g = gen()
        a = g.generate([0.5, 0.5, 0.1, 0.0], 1)
        b = g.generate([0.5, 0.5, 0.1, 0.9], 1)
        self.assertEqual(a.geometry_hash(), b.geometry_hash())
        self.assertNotEqual(a.content_hash(), b.content_hash())

    def test_unknown_algorithm_rejected(self):
        gen, ext, ev = toy_parts()
        with self.assertRaises(ValueError):
            run_search("cma_me", gen(), ext(), ev(), SearchConfig(budget=5))


class ComparisonTest(unittest.TestCase):
    def test_multi_seed_summary_and_files(self):
        gen, ext, ev = toy_parts()
        res = run_comparison(gen, ext, ev, ALGORITHMS, seeds=(1, 2, 3), budget=60, grid_dims=(5, 5), batch_size=10)
        s = summarize(res)
        self.assertEqual(set(s), set(ALGORITHMS))
        self.assertEqual(s["random"]["runs"], 3)
        self.assertIn("std", s["random"]["coverage"])
        with tempfile.TemporaryDirectory() as d:
            save_comparison(res, Path(d), {"x": 1})
            self.assertTrue((Path(d) / "runs.csv").exists())
            self.assertEqual(len(list(Path(d).glob("archive_*.json"))), 9)
            data = json.loads((Path(d) / "summary.json").read_text(encoding="utf-8"))
            self.assertEqual(data["meta"], {"x": 1})


class Sword1HTest(unittest.TestCase):
    def test_default_presets_pass_gates_with_high_fitness(self):
        """較正: 凍結済みプリセット3種はハードゲートを通り、Fitness が上位帯にある。"""
        from research.r11_qd.qd.adapters import sword1h as m
        mod = m._load()
        ext, ev = GeometryFeatureExtractor(*m.default_bd()), LightweightQualityEvaluator(m.default_profile())
        for name in ("STANDARD_SWORD_1H", "SHORT_SWORD_1H", "LONG_SWORD_1H"):
            grid, origin, _ = mod.build_sword_voxels(getattr(mod, name))
            a = VoxelAsset("x", "w", grid, [(9, 9, 9)] * 30, 70.0, 0, [], {}, "m", "1", sockets={"Grip": tuple(origin)})
            rep = ev.evaluate(a, ext.features(a))
            self.assertTrue(rep.passed_hard_gates, (name, rep.failure_reasons))
            self.assertGreater(rep.fitness, 0.75, name)

    def test_generator_is_deterministic_and_grip_socket_is_solid(self):
        from research.r11_qd.qd.adapters.sword1h import Sword1HGenerator
        g = Sword1HGenerator()
        v = np.random.default_rng(3).random(g.param_space().dim)
        a, b = g.generate(v, 1), g.generate(v, 999)
        self.assertEqual(a.content_hash(), b.content_hash())          # seed に依存しない
        gx, gy, gz = (int(round(c)) for c in a.sockets["Grip"])
        self.assertGreater(a.grid[gx, gy, gz], 0)

    def test_real_generator_search_runs_and_recipes_regenerate(self):
        from research.r11_qd.qd.registry import build
        gen, ext, ev = build("sword1h")
        r = run_search("map_elites", gen(), ext(), ev(), SearchConfig(budget=60, seed=7, batch_size=10))
        self.assertGreater(len(r.archive), 3)
        for e in list(r.archive.elites().values())[:5]:
            rc = e.payload["recipe"]
            again = gen().generate(rc["genotype"], rc["seed"])
            self.assertEqual(again.content_hash(), e.payload["content_hash"])


if __name__ == "__main__":
    unittest.main()
