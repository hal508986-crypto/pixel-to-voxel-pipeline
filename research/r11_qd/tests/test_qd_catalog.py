"""R11-S05: カタログ生成・選定→再出力・サムネイル。"""
import json
import tempfile
import unittest
from pathlib import Path

import numpy as np

from research.r11_qd.qd.catalog import build_catalog
from research.r11_qd.qd.compare import run_comparison, save_comparison
from research.r11_qd.qd.registry import build
from research.r11_qd.qd.render import render_iso

ROOT = Path(__file__).resolve().parents[3]
HAVE_TOOLS = (ROOT / "external" / "gltf-validator" / "node_modules" / "gltf-validator").exists()


class CatalogTest(unittest.TestCase):
    def test_thumbnail_is_deterministic_and_nonblank(self):
        a = build("env_barrel")[0]().generate(np.full(6, 0.5), 1)
        i1, i2 = render_iso(a, 96), render_iso(a, 96)
        self.assertEqual(i1.tobytes(), i2.tobytes())
        self.assertGreater(len(set(i1.getdata())), 5)

    def test_catalog_and_selection_roundtrip(self):
        gen, ext, ev = build("env_barrel")
        res = run_comparison(gen, ext, ev, ("random", "map_elites"), seeds=(42,), budget=40, batch_size=8)
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            save_comparison(res, d / "run", {"budget": 40, "seeds": [42], "bd": list(ext().bd_names())})
            html = build_catalog("env_barrel", d / "run", gen(), d / "c.html", seed=42)
            text = html.read_text(encoding="utf-8")
            self.assertIn("map_elites", text)
            self.assertIn("selection.json", text)
            arc = json.loads(next((d / "run").glob("archive_map_elites_s42.json")).read_text(encoding="utf-8"))
            e = arc["elites"][0]
            sel = d / "selection.json"
            sel.write_text(json.dumps({"category": "env_barrel",
                                       "selected": [{"asset_id": e["asset_id"], "recipe": e["recipe"]}]}), encoding="utf-8")
            if HAVE_TOOLS:
                from research.r11_qd.qd.export import export_selection
                m = export_selection(sel, gen(), d / "out")
                self.assertTrue(m["all_gates_passed"])
                self.assertEqual(m["assets"][0]["content_hash"], e["content_hash"])


if __name__ == "__main__":
    unittest.main()
