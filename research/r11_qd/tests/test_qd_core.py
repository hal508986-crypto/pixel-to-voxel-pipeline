"""R11-S01: QD コア契約（ParamSpace / VoxelAsset / 特徴量 / 評価器 / Archive）の単体テスト。"""
import unittest

import numpy as np

from research.r11_qd.qd.archive import GridArchive
from research.r11_qd.qd.features import GeometryFeatureExtractor, silhouette_signature, silhouette_distance
from research.r11_qd.qd.interfaces import ParamSpace, ParamSpec, VoxelAsset
from research.r11_qd.qd.quality import LightweightQualityEvaluator, QualityProfile

PAL = [(200, 60, 60), (60, 200, 60), (60, 60, 200), (220, 220, 40)]


def make_asset(grid, palette=PAL, **kw):
    base = dict(asset_id="t", category="t", grid=grid, palette=list(palette), vox_per_meter=70.0, seed=1,
                genotype=[0.5], decoded_params={}, generator_id="test", generator_version="1")
    base.update(kw)
    return VoxelAsset(**base)


def solid_box(w=10, d=6, h=14, idx=1):
    g = np.zeros((w + 4, d + 4, h + 2), dtype=np.uint8)
    g[2:2 + w, 2:2 + d, 0:h] = idx
    return g


class ParamSpaceTest(unittest.TestCase):
    def setUp(self):
        self.space = ParamSpace((
            ParamSpec("len", "continuous", 10.0, 20.0),
            ParamSpec("n", "discrete", 1, 4),
            ParamSpec("cls", "categorical", 0, 2, ("a", "b", "c")),
        ))

    def test_decode_bounds_and_types(self):
        lo = self.space.decode([0.0, 0.0, 0.0])
        hi = self.space.decode([1.0, 1.0, 1.0])
        self.assertEqual((lo["len"], lo["n"], lo["cls"]), (10.0, 1, "a"))
        self.assertEqual((hi["len"], hi["n"], hi["cls"]), (20.0, 4, "c"))

    def test_decode_clamps_and_validates_shape(self):
        self.assertEqual(self.space.decode([-1, 2, 0.5])["len"], 10.0)
        with self.assertRaises(ValueError):
            self.space.decode([0.1, 0.2])

    def test_quantize_makes_decode_stable(self):
        q = self.space.quantize([0.1234567891, 0.5, 0.999999999])
        self.assertEqual(self.space.decode(q), self.space.decode(q))
        self.assertTrue(np.all((q >= 0) & (q <= 1)))


class HashTest(unittest.TestCase):
    def test_recolor_keeps_geometry_hash_but_changes_content_hash(self):
        a = make_asset(solid_box(idx=1))
        b = make_asset(solid_box(idx=2))
        self.assertEqual(a.geometry_hash(), b.geometry_hash())
        self.assertNotEqual(a.content_hash(), b.content_hash())

    def test_geometry_hash_is_translation_invariant_but_shape_sensitive(self):
        g = solid_box()
        shifted = np.roll(g, 1, axis=0)
        self.assertEqual(make_asset(g).geometry_hash(), make_asset(shifted).geometry_hash())
        taller = solid_box(h=15)
        self.assertNotEqual(make_asset(g).geometry_hash(), make_asset(taller).geometry_hash())


class FeatureTest(unittest.TestCase):
    def test_box_features(self):
        f = GeometryFeatureExtractor().features(make_asset(solid_box(10, 6, 14)))
        self.assertEqual(f["voxel_count"], 10 * 6 * 14)
        self.assertAlmostEqual(f["occupancy"], 1.0)
        self.assertAlmostEqual(f["largest_cc6_ratio"], 1.0)
        self.assertAlmostEqual(f["aspect_hw"], 14 / 10)
        self.assertAlmostEqual(f["symmetry_x"], 1.0)

    def test_bd_is_vector_within_declared_names(self):
        ex = GeometryFeatureExtractor(bd_names=("aspect_hw", "symmetry_x"))
        bd, feats = ex.extract(make_asset(solid_box()))
        self.assertEqual(bd.shape, (2,))
        self.assertEqual(len(ex.bd_bounds()), 2)
        self.assertIn("voxel_count", feats)

    def test_isolated_voxel_does_not_distort_robust_bbox_features(self):
        g = solid_box()
        g2 = g.copy()
        g2[0, 0, g2.shape[2] - 1] = 1
        ex = GeometryFeatureExtractor()
        f1, f2 = ex.features(make_asset(g)), ex.features(make_asset(g2))
        self.assertGreater(f2["cc6_count"], f1["cc6_count"])
        self.assertAlmostEqual(f1["robust_aspect_hw"], f2["robust_aspect_hw"], delta=0.15)

    def test_silhouette_distance_zero_for_identical_and_positive_for_different(self):
        a = silhouette_signature(make_asset(solid_box(10, 6, 14)))
        b = silhouette_signature(make_asset(solid_box(4, 4, 30)))
        self.assertAlmostEqual(silhouette_distance(a, a), 0.0)
        self.assertGreater(silhouette_distance(a, b), 0.05)

    def test_recolor_has_zero_silhouette_distance(self):
        a = silhouette_signature(make_asset(solid_box(idx=1)))
        b = silhouette_signature(make_asset(solid_box(idx=3)))
        self.assertAlmostEqual(silhouette_distance(a, b), 0.0)


class QualityTest(unittest.TestCase):
    def setUp(self):
        self.ex = GeometryFeatureExtractor()
        self.profile = QualityProfile(name="test", ground_mode="z0", min_voxels=50, min_unique_colors=1)
        self.ev = LightweightQualityEvaluator(self.profile)

    def evaluate(self, grid, profile=None):
        ev = LightweightQualityEvaluator(profile) if profile else self.ev
        asset = make_asset(grid)
        return ev.evaluate(asset, self.ex.features(asset))

    def test_clean_box_passes_hard_gates(self):
        r = self.evaluate(solid_box())
        self.assertTrue(r.passed_hard_gates, r.failure_reasons)
        self.assertGreater(r.fitness, 0.3)

    def test_empty_and_tiny_fail(self):
        r = self.evaluate(np.zeros((8, 8, 8), dtype=np.uint8))
        self.assertFalse(r.passed_hard_gates)
        self.assertIn("voxel_count_bounds", [k for k, v in r.gate_results.items() if not v])

    def test_disconnected_debris_fails_connectivity(self):
        g = solid_box(10, 6, 14)
        g[0, 0, 0] = 1
        g[-1, -1, 0] = 1
        g[0, -1, 5] = 1
        g[-1, 0, 5] = 1
        prof = QualityProfile(name="strict", ground_mode="z0", min_voxels=50, min_unique_colors=1,
                              min_largest_cc6_ratio=0.999)
        r = self.evaluate(g, prof)
        self.assertFalse(r.gate_results["connectivity_cc6"])

    def test_ground_mode_socket_does_not_require_z0(self):
        g = np.zeros((20, 20, 20), dtype=np.uint8)
        g[8:12, 8:12, 5:15] = 1
        z0 = QualityProfile(name="z0", ground_mode="z0", min_voxels=50, min_unique_colors=1)
        sock = QualityProfile(name="sock", ground_mode="socket", min_voxels=50, min_unique_colors=1)
        asset = make_asset(g, sockets={"Grip": (10.0, 10.0, 10.0)})
        f = self.ex.features(asset)
        self.assertFalse(LightweightQualityEvaluator(z0).evaluate(asset, f).gate_results["grounding"])
        self.assertTrue(LightweightQualityEvaluator(sock).evaluate(asset, f).gate_results["grounding"])
        empty_sock = make_asset(g, sockets={"Grip": (1.0, 1.0, 1.0)})
        self.assertFalse(LightweightQualityEvaluator(sock).evaluate(empty_sock, f).gate_results["grounding"])

    def test_failed_asset_never_scores_above_passing_asset(self):
        ok = self.evaluate(solid_box())
        bad = self.evaluate(np.zeros((8, 8, 8), dtype=np.uint8))
        self.assertLess(bad.fitness, ok.fitness)
        self.assertLessEqual(bad.fitness, 0.15)


class ArchiveTest(unittest.TestCase):
    def make(self):
        return GridArchive(dims=(4, 4), bounds=[(0.0, 1.0), (0.0, 1.0)])

    def test_cell_index_and_clamp(self):
        a = self.make()
        self.assertEqual(a.cell_of([0.0, 0.0]), (0, 0))
        self.assertEqual(a.cell_of([1.0, 1.0]), (3, 3))
        self.assertIsNone(a.cell_of([1.5, 0.5]))  # 範囲外は黙って丸めずに None（記録して数える）
        self.assertEqual(a.cell_of([0.5, 0.26]), (2, 1))

    def test_insert_rule_keeps_best_and_counts(self):
        a = self.make()
        self.assertEqual(a.add({"id": 1}, 0.5, [0.1, 0.1]), "new")
        self.assertEqual(a.add({"id": 2}, 0.4, [0.1, 0.1]), "rejected")
        self.assertEqual(a.add({"id": 3}, 0.9, [0.1, 0.1]), "improved")
        self.assertEqual(a.add({"id": 4}, 0.9, [9.0, 0.1]), "out_of_range")
        self.assertEqual(len(a), 1)
        self.assertEqual(a.elites()[(0, 0)].payload["id"], 3)
        self.assertEqual(a.counters["out_of_range"], 1)

    def test_metrics_use_total_cells_denominator(self):
        a = self.make()
        a.add({}, 0.5, [0.1, 0.1])
        a.add({}, 0.7, [0.9, 0.9])
        m = a.metrics()
        self.assertAlmostEqual(m["coverage"], 2 / 16)
        self.assertAlmostEqual(m["qd_score"], 1.2)
        self.assertAlmostEqual(m["mean_elite_fitness"], 0.6)
        self.assertEqual(m["total_cells"], 16)


if __name__ == "__main__":
    unittest.main()
