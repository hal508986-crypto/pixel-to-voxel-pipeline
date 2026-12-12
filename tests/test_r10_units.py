"""R10-S00: 単位・解像度契約とスケール監査のテスト。"""
import json
import math
import unittest
from pathlib import Path

from scripts.r10_spatial import units as U

ROOT = Path(__file__).resolve().parents[1]


class TileContractTest(unittest.TestCase):
    def test_constants_match_srpg_tile_schema(self):
        schema = json.loads((ROOT / "configs" / "srpg_tile_schema.json").read_text(encoding="utf-8"))
        gc = schema["grid_contract"]
        self.assertEqual(U.TILE_VOX, gc["default_tile_vox"])
        self.assertEqual(U.STEP_VOX, gc["default_step_vox"])
        self.assertAlmostEqual(U.TILE_M, gc["tile_size_m"])
        self.assertAlmostEqual(U.STEP_M, gc["step_height_m"])
        self.assertAlmostEqual(U.VOX_PER_M, 24.0)


class ProxyScaleAuditTest(unittest.TestCase):
    def test_research_proxy_humanoid_is_tiny_in_physical_units(self):
        p = U.proxy_humanoid_physical()
        self.assertAlmostEqual(p.height_m, 0.25)
        self.assertAlmostEqual(p.radius_m * 2, 0.15)
        self.assertAlmostEqual(p.max_step_up_m, 2 / 24)

    def test_formal_humanoid_is_much_larger_than_proxy(self):
        formal = U.AGENT_PRESETS["humanoid_base3h"]
        proxy = U.proxy_humanoid_physical()
        self.assertAlmostEqual(formal.height_m, 1.6)
        self.assertGreater(formal.height_m / proxy.height_m, 6.0)

    def test_collision_radius_is_not_visual_width(self):
        formal = U.AGENT_PRESETS["humanoid_base3h"]
        self.assertLess(formal.radius_m * 2, U.VISUAL_WIDTH_M["humanoid_base3h"])

    def test_proxy_64x64x48_volume_extent(self):
        self.assertEqual(U.vox_extent_m((64, 64, 48), 24.0), (64 / 24, 64 / 24, 2.0))


class ToCellsTest(unittest.TestCase):
    def test_conservative_rounding(self):
        a = U.AgentProfile("t", radius_m=0.30, height_m=1.6, max_step_up_m=0.45, max_step_down_m=0.55)
        c = a.to_cells(0.125)
        self.assertEqual(c.radius, 3)      # ceil(2.4)
        self.assertEqual(c.height, 13)     # ceil(12.8)
        self.assertEqual(c.step_up, 3)     # floor(3.6)
        self.assertEqual(c.step_down, 4)   # floor(4.4)

    def test_exact_multiples_do_not_drift(self):
        a = U.AgentProfile("t", radius_m=0.25, height_m=1.5, max_step_up_m=0.5, max_step_down_m=0.5)
        c = a.to_cells(0.25)
        self.assertEqual((c.radius, c.height, c.step_up), (1, 6, 2))


class LayerConversionTest(unittest.TestCase):
    def test_plan_nav_render_ratio(self):
        self.assertEqual(U.cells_per_tile(U.NAV_CELL_M), 8)
        self.assertEqual(U.cells_per_tile(1 / 24), 24)

    def test_world_cell_roundtrip(self):
        spec = U.GridSpec(cell_m=0.125, origin_m=(2.0, -1.0, 0.0))
        idx = spec.world_to_cell((3.01, -0.49, 0.3))
        self.assertEqual(idx, (8, 4, 2))
        c = spec.cell_center(idx)
        self.assertTrue(all(abs(a - b) <= 0.0625 + 1e-9 for a, b in zip(c, (3.01, -0.49, 0.3))))

    def test_nonintegral_ratio_rejected(self):
        with self.assertRaises(ValueError):
            U.cells_per_tile(0.3)


if __name__ == "__main__":
    unittest.main()
