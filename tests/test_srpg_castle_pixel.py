import tempfile
import unittest
from pathlib import Path

from scripts.srpg_castle_interior_assets import INDEX, build_pieces
from scripts.srpg_castle_pixel_art import ART_IDS, build_pixel_pieces

EXPECTED_SHAPES = {
    "throne": (24, 24, 35),
    "standard": (24, 24, 44),
    "brazier": (24, 24, 26),
    "barrel": (24, 24, 19),
    "bookshelf": (48, 24, 32),
    "stone_floor": (24, 24, 12),
    "marble_floor": (24, 24, 12),
    "slate_floor": (24, 24, 12),
    "wood_floor": (24, 24, 12),
}


class CastlePixelArtTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.pieces = {p.id: p for p in build_pixel_pieces(Path(cls.tmp.name))}

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_every_hand_drawn_prop_is_built_with_the_planned_size(self):
        self.assertEqual(set(ART_IDS), set(EXPECTED_SHAPES))
        for art_id, shape in EXPECTED_SHAPES.items():
            self.assertEqual(self.pieces[art_id].voxels.shape, shape, art_id)
            self.assertGreater(int((self.pieces[art_id].voxels > 0).sum()), 0, art_id)

    def test_pieces_are_drop_in_replacements_for_the_procedural_ones(self):
        procedural = {p.id: p for p in build_pieces()}
        for art_id in ART_IDS:
            self.assertIn(art_id, procedural)
            self.assertEqual(self.pieces[art_id].floor, procedural[art_id].floor, art_id)

    def test_source_pngs_are_written_for_each_view(self):
        for art_id in ART_IDS:
            self.assertTrue((Path(self.tmp.name) / f"{art_id}_front.png").is_file(), art_id)
            self.assertTrue((Path(self.tmp.name) / f"{art_id}_side.png").is_file(), art_id)

    def test_floor_surface_shows_the_hand_drawn_top_view(self):
        for art_id in ("stone_floor", "marble_floor", "slate_floor", "wood_floor"):
            top_layer = self.pieces[art_id].voxels[:, :, 11]
            self.assertTrue((top_layer > 0).all(), art_id)
            self.assertGreater(len(set(top_layer.flatten().tolist())), 2, art_id)

    def test_bookshelf_is_hollow_behind_books_but_has_a_back_plate(self):
        v = self.pieces["bookshelf"].voxels
        # 最上段の本の隙間（x=5, z=9）は背板だけ。本（x=3）は手前に出ている。
        self.assertEqual(v[5, 15, 9], INDEX["timber"])
        self.assertEqual(int(v[5, :14, 9].sum()), 0)
        self.assertEqual(v[3, 9, 9], INDEX["red"])
        self.assertEqual(v[3, 8, 9], 0)


if __name__ == "__main__":
    unittest.main()
