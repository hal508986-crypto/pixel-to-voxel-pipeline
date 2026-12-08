import tempfile
import unittest
from pathlib import Path

import numpy as np

from scripts.pixel_prop_voxelizer import (
    parse_prop_text, read_png_indices, rows_to_indices, voxelize_views, write_png_indices,
)

LEGEND = {"a": 1, "b": 2, "c": 3}


def idx(rows):
    return rows_to_indices(rows, LEGEND)


class VoxelizeViewsTest(unittest.TestCase):
    def test_two_view_hull_is_the_intersection_of_silhouettes(self):
        # 正面 2x2 の四角 × 側面 2x2 の四角 = 2x2x2 の立方体
        grid = voxelize_views(idx(["aa", "aa"]), idx(["bb", "bb"]))
        self.assertEqual(grid.shape, (2, 2, 2))
        self.assertTrue((grid > 0).all())

    def test_axes_are_x_front_width_y_depth_z_height_with_row0_at_top(self):
        # 正面: 上段は左だけ、下段は2列。側面: 奥行き1
        grid = voxelize_views(idx(["a.", "aa"]), idx(["b", "b"]))
        self.assertEqual(grid.shape, (2, 1, 2))
        self.assertTrue(grid[0, 0, 1] > 0 and grid[0, 0, 0] > 0 and grid[1, 0, 0] > 0)
        self.assertEqual(grid[1, 0, 1], 0)  # 右上は空

    def test_side_view_left_is_front_and_top_view_row0_is_back(self):
        # 側面は左端が手前(y=0)。上面は最上段が奥(y=D-1)。
        side = idx(["b.", "bb"])  # 奥(y=1)は下段だけ
        grid = voxelize_views(idx(["aa", "aa"]), side)
        self.assertEqual(grid[0, 1, 1], 0)
        self.assertTrue(grid[0, 1, 0] > 0 and grid[0, 0, 1] > 0)
        top = idx(["a", "a"])  # 1列 x 2行
        grid2 = voxelize_views(idx(["a", "a"]), idx(["bb", "bb"]), top)
        self.assertTrue((grid2 > 0).all())

    def test_front_color_wins_on_front_face_and_top_color_on_top_face(self):
        grid = voxelize_views(idx(["a"] * 1), idx(["b"]), idx(["c"]))
        self.assertEqual(grid[0, 0, 0], 1)  # 前面 > 上面 > 側面
        front, side, top = idx(["aa", "aa"]), idx(["bb", "bb"]), idx(["cc", "cc"])
        grid = voxelize_views(front, side, top)
        self.assertEqual(grid[0, 0, 1], 1)  # 手前かつ最上段: 正面色が勝つ
        self.assertEqual(grid[0, 1, 1], 3)  # 奥の最上段: 上面色
        self.assertEqual(grid[1, 1, 0], 2)  # 右側面(x最大)の奥の下段: 側面色
        self.assertEqual(grid[0, 1, 0], 1)  # 内部: 正面色で埋める

    def test_inconsistent_views_raise_with_view_name(self):
        with self.assertRaisesRegex(ValueError, "side"):
            voxelize_views(idx(["aa", ".."]), idx(["bb", "bb"]))
        with self.assertRaisesRegex(ValueError, "front"):
            voxelize_views(idx(["aa", "aa"]), idx(["b.", ".."]))

    def test_depth_relief_limits_pixels_to_a_depth_range(self):
        # 背板(b)は奥 y=2..2、本(a)は y=0..1 のみ。側面は全面を許す。
        grid = voxelize_views(idx(["ab"]), idx(["bbb"]), depth={1: (0, 1), 2: (2, 2)})
        self.assertEqual(grid.shape, (2, 3, 1))
        self.assertEqual(list(grid[0, :, 0] > 0), [True, True, False])
        self.assertEqual(list(grid[1, :, 0] > 0), [False, False, True])

    def test_png_round_trip_preserves_indices(self):
        palette = [(10, 20, 30), (200, 100, 50), (1, 2, 3)]
        indices = idx(["a.", "bc"])
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "view.png"
            write_png_indices(indices, palette, path)
            self.assertTrue(np.array_equal(read_png_indices(path, palette), indices))

    def test_parse_prop_text_sections_and_ragged_rows(self):
        text = "# 説明\n[front]\naa\n..\n\n[side]\nb\nb\n[depth]\na = 0-1\n"
        parsed = parse_prop_text(text)
        self.assertEqual(parsed["front"], ["aa", ".."])
        self.assertEqual(parsed["side"], ["b", "b"])
        self.assertEqual(parsed["depth"], {"a": (0, 1)})
        with self.assertRaisesRegex(ValueError, "front"):
            parse_prop_text("[front]\naa\na\n")

    def test_row_repeat_suffix_expands_in_view_sections(self):
        parsed = parse_prop_text("[front]\naab *3\n.b.\n[side]\nab *2\n")
        self.assertEqual(parsed["front"], ["aab"] * 3 + [".b."])
        self.assertEqual(parsed["side"], ["ab"] * 2)

    def test_row_repeat_rejects_zero(self):
        with self.assertRaises(ValueError):
            parse_prop_text("[front]\naab *0\n")


if __name__ == "__main__":
    unittest.main()
