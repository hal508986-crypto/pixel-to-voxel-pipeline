"""R13-S01: 任意サイドカー(.destruct.json+.vgrid)の生成・読込・静的フォールバック。"""
import hashlib
import json
import tempfile
import unittest
from pathlib import Path

import numpy as np

from scripts.r13_destructible.materials import load_materials, resolve_asset_materials
from scripts.r13_destructible.sidecar import SidecarRejected, build_sidecar, find_sidecar, load_sidecar
from scripts.r13_destructible.vgrid import FLAG_ANCHOR
from scripts.srpg_harbor_town_art import COLORS, PALETTE
from tests.r13_fixtures import crate_grid, export_asset, froxel_available

PALETTE_NAMES = list(COLORS.keys())


def sha(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


class MaterialsTest(unittest.TestCase):
    def test_crate_is_wood_everywhere_and_beams_are_timber(self):
        g = crate_grid()
        vis, mat, flags = resolve_asset_materials("crate", g, PALETTE_NAMES)
        table = {m["id"]: m["name"] for m in load_materials()}
        used = {table[i] for i in np.unique(mat[g > 0])}
        self.assertEqual(used, {"wood_plank", "timber_frame"})
        self.assertTrue((mat[g == 0] == 0).all())

    def test_anchor_only_where_declared_and_never_by_default(self):
        g = crate_grid()
        _, _, flags = resolve_asset_materials("crate", g, PALETTE_NAMES)
        floor = (g[:, :, 0] > 0)
        self.assertTrue((flags[:, :, 0][floor] & FLAG_ANCHOR).all())
        self.assertFalse((flags[:, :, 1:] & FLAG_ANCHOR).any())
        _, _, flags2 = resolve_asset_materials("unknown_asset", g, PALETTE_NAMES)
        self.assertFalse((flags2 & FLAG_ANCHOR).any())

    def test_unknown_palette_name_uses_default_material_not_color_guess(self):
        g = np.zeros((2, 2, 2), np.uint8)
        g[0, 0, 0] = 1
        _, mat, _ = resolve_asset_materials("x", g, ["no_such_name"])
        self.assertEqual(int(mat[0, 0, 0]), 2)  # default_material=masonry_stone


@unittest.skipUnless(froxel_available(), "Froxel が無い環境では省略")
class SidecarTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.out = Path(cls.tmp.name)
        cls.grid = crate_grid()
        cls.glb, cls.vox = export_asset(cls.out, "crate", cls.grid)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_build_keeps_glb_bytes_and_loads_back_identical_occupancy(self):
        before = sha(self.glb)
        js = build_sidecar("crate", self.grid, PALETTE, PALETTE_NAMES, self.glb, self.vox, tile_vox=24, top_z_vox=0)
        self.assertEqual(sha(self.glb), before)
        self.assertEqual(js, find_sidecar(self.glb))
        sc = load_sidecar(js, self.glb)
        self.assertTrue(np.array_equal(sc.visual, self.grid))
        self.assertEqual(sc.meta["verification"]["status"], "exact")
        self.assertEqual(sc.meta["verification"]["missing"] + sc.meta["verification"]["extra"], 0)
        self.assertEqual(sc.meta["source"]["glb_sha256"], before)

    def test_tampered_glb_is_rejected_for_static_fallback(self):
        js = build_sidecar("crate", self.grid, PALETTE, PALETTE_NAMES, self.glb, self.vox, tile_vox=24, top_z_vox=0)
        other = self.out / "other.glb"
        other.write_bytes(self.glb.read_bytes() + b"\0")
        with self.assertRaises(SidecarRejected):
            load_sidecar(js, other)

    def test_corrupted_vgrid_is_rejected(self):
        js = build_sidecar("crate", self.grid, PALETTE, PALETTE_NAMES, self.glb, self.vox, tile_vox=24, top_z_vox=0)
        vg = js.with_suffix("").with_suffix(".vgrid")
        vg.write_bytes(vg.read_bytes()[:-3])
        with self.assertRaises(SidecarRejected):
            load_sidecar(js, self.glb)

    def test_occupancy_not_matching_glb_refuses_to_build(self):
        bad = self.grid.copy()
        bad[10, 10, 5] = 0 if bad[10, 10, 5] else 3
        with self.assertRaises(SidecarRejected):
            build_sidecar("crate_bad", bad, PALETTE, PALETTE_NAMES, self.glb, self.vox, tile_vox=24, top_z_vox=0)

    def test_missing_sidecar_means_static(self):
        self.assertIsNone(find_sidecar(self.out / "nothing.glb"))


if __name__ == "__main__":
    unittest.main()


@unittest.skipUnless(froxel_available(), "Froxel が無い環境では省略")
class SchemaTest(unittest.TestCase):
    def test_built_sidecar_conforms_to_schema(self):
        import jsonschema
        schema = json.loads((Path(__file__).resolve().parents[1] / "configs" / "destructible_schema_v1.json").read_text("utf-8"))
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            g = crate_grid()
            glb, vox = export_asset(out, "crate", g)
            js = build_sidecar("crate", g, PALETTE, PALETTE_NAMES, glb, vox, tile_vox=24, top_z_vox=0)
            jsonschema.validate(json.loads(js.read_text("utf-8")), schema)
