import tempfile
import unittest
from pathlib import Path

import numpy as np

from scripts.build_srpg_harbor_town import (
    COLS, ROWS, build_layout, build_terrain, chunk_ranges,
)
from scripts.srpg_harbor_town_art import (
    ART_DIR, LEGEND, PALETTE, PROPS, TILE_VOX, build_prop_pieces, load_art,
)


class HarborArtTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.pieces = {p.id: p for p in build_prop_pieces(Path(cls.tmp.name))}

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_scale_is_eight_voxels_per_tile(self):
        self.assertEqual(TILE_VOX, 8)

    def test_every_art_file_exists_and_matches_declared_size(self):
        for art_id, spec in PROPS.items():
            self.assertTrue((ART_DIR / f"{art_id}.txt").is_file(), art_id)
            cols, rows, height = spec["size"]
            for piece in self.pieces.values():
                if piece.id.startswith(art_id) and piece.id in spec["ids"]:
                    self.assertEqual(piece.voxels.shape, (cols * 8, rows * 8, height), piece.id)

    def test_all_declared_ids_are_built_and_nonempty(self):
        declared = {i for s in PROPS.values() for i in s["ids"]}
        self.assertEqual(declared, set(self.pieces))
        for pid, piece in self.pieces.items():
            self.assertGreater(int((piece.voxels > 0).sum()), 20, pid)
            self.assertLessEqual(int(piece.voxels.max()), len(PALETTE), pid)

    def test_houses_have_a_roof_above_the_walls_and_a_door_at_ground(self):
        v = self.pieces["house_red"].voxels
        h = v.shape[2]
        top_colors = {int(c) for c in np.unique(v[:, :, h - 14:h - 6]) if c}
        roof = {LEGEND["r"], LEGEND["R"]}
        self.assertTrue(top_colors & roof)
        door = LEGEND["T"]
        self.assertTrue((v[:, 0, 2:6] == door).any())

    def test_teal_variant_swaps_only_roof_colours(self):
        red, teal = self.pieces["house_red"].voxels, self.pieces["house_teal"].voxels
        self.assertTrue(((red > 0) == (teal > 0)).all())
        self.assertFalse(np.isin(teal, [LEGEND["r"], LEGEND["R"]]).any())
        self.assertTrue(np.isin(teal, [LEGEND["a"], LEGEND["A"]]).any())

    def test_boats_are_narrower_at_the_bow_than_amidships(self):
        for pid in ("boat_large", "boat_small"):
            v = self.pieces[pid].voxels > 0
            width = lambda y: int(v[:, y, :].any(axis=1).sum())
            self.assertLess(width(0), width(v.shape[1] // 2), pid)

    def test_lighthouse_is_the_tallest_prop(self):
        heights = {pid: p.voxels.shape[2] for pid, p in self.pieces.items()}
        self.assertEqual(max(heights, key=heights.get), "lighthouse")


class HarborTerrainTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.terrain = build_terrain()

    def test_terrain_covers_the_full_23_by_18_tile_footprint(self):
        self.assertEqual((COLS, ROWS), (23, 18))
        self.assertEqual(self.terrain.shape[:2], (23 * 8, 18 * 8))
        self.assertTrue((self.terrain[:, :, 0] > 0).all())

    def test_sea_is_lower_than_quay_which_is_lower_than_plaza(self):
        def top(col, row):
            column = self.terrain[col * 8 + 4, (ROWS - 1 - row) * 8 + 4]  # 行0=北=y大
            return int(np.nonzero(column)[0].max()) + 1
        self.assertLess(top(11, 16), top(11, 11))
        self.assertLess(top(11, 11), top(11, 6))
        self.assertLessEqual(top(11, 6), top(11, 1))

    def test_chunks_tile_the_terrain_without_gaps(self):
        spans = chunk_ranges(COLS, 6)
        self.assertEqual(spans[0][0], 0)
        self.assertEqual(spans[-1][1], COLS)
        for (a0, a1), (b0, b1) in zip(spans, spans[1:]):
            self.assertEqual(a1, b0)


class HarborLayoutTest(unittest.TestCase):
    def test_all_placements_use_known_assets_and_stay_inside_the_island(self):
        _, props = build_layout()
        known = {i for s in PROPS.values() for i in s["ids"]}
        for p in props:
            self.assertIn(p.asset, known)
            self.assertTrue(-0.5 <= p.x <= COLS - 0.5 and -0.5 <= p.z <= ROWS - 0.5, p)

    def test_big_buildings_do_not_overlap(self):
        _, props = build_layout()
        big = [p for p in props if PROPS[next(k for k, s in PROPS.items() if p.asset in s["ids"])]["size"][0] >= 4
               and p.asset.split("_")[0] in ("house", "tavern", "guildhall", "warehouse")]
        rects = []
        for p in big:
            cols, rows, _ = PROPS[next(k for k, s in PROPS.items() if p.asset in s["ids"])]["size"]
            rects.append((p.x - cols / 2, p.x + cols / 2, p.z - rows / 2, p.z + rows / 2, p.asset))
        for i, a in enumerate(rects):
            for b in rects[i + 1:]:
                overlap = a[0] < b[1] - 1e-6 and b[0] < a[1] - 1e-6 and a[2] < b[3] - 1e-6 and b[2] < a[3] - 1e-6
                self.assertFalse(overlap, (a, b))


if __name__ == "__main__":
    unittest.main()
