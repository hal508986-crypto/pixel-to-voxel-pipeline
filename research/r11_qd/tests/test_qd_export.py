"""R11-S03: Elite → 既存 GLB 経路 → Khronos 0/0。Froxel / gltf-validator 未導入の環境ではスキップする。"""
import tempfile
import unittest
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[3]
HAVE_TOOLS = (ROOT / "external" / "gltf-validator" / "node_modules" / "gltf-validator").exists() and \
    any((ROOT / "external" / "froxel-bin").glob("**/froxel.exe"))


@unittest.skipUnless(HAVE_TOOLS, "Froxel / Khronos validator が未導入")
class ExportTest(unittest.TestCase):
    def check(self, category, vec):
        from research.r11_qd.qd.export import export_asset
        from research.r11_qd.qd.registry import build
        gen = build(category)[0]()
        asset = gen.generate(vec, 7, asset_id=f"t_{category}")
        with tempfile.TemporaryDirectory() as d:
            info = export_asset(asset, Path(d), f"t_{category}")
            self.assertEqual(info["khronos_errors"], 0, info)
            self.assertEqual(info["khronos_warnings"], 0, info)
            self.assertTrue(info["normals_valid"], info)
            self.assertTrue(Path(info["glb"]).exists() and Path(info["vox"]).exists())
        return info

    def test_sword_keeps_grip_origin_route(self):
        info = self.check("sword1h", np.full(11, 0.5))
        self.assertTrue(info["grip_origin_preserved"])

    def test_tree_barrel_well(self):
        for cat, dim in (("env_tree", 8), ("env_barrel", 6), ("env_well", 6)):
            self.check(cat, np.full(dim, 0.5))


if __name__ == "__main__":
    unittest.main()
