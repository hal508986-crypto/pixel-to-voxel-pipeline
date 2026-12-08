import unittest

import numpy as np

from scripts.build_srpg_harbor_town_v2 import (
    COLS, ROWS, PATH_COLS, build_layout, build_terrain, build_units, footprint_cells, level_of_row,
)
from scripts.srpg_harbor_town_art import PROPS

KNOWN = {i for s in PROPS.values() for i in s["ids"]}


class HarborV2TerrainTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.t = build_terrain()

    @staticmethod
    def top(t, col, row, dx=4, dy=4):
        column = t[col * 8 + dx, (ROWS - 1 - row) * 8 + dy]
        return int(np.nonzero(column)[0].max()) + 1

    def test_four_levels_sea_low_mid_back(self):
        sea, low = self.top(self.t, 5, 16), self.top(self.t, 5, 11)
        mid, back = self.top(self.t, 5, 6), self.top(self.t, 5, 1)
        self.assertLess(sea, low)
        self.assertEqual(mid - low, 4)   # 0.5m
        self.assertEqual(back - mid, 4)  # 0.5m

    def test_level_of_row_matches_terrain(self):
        self.assertEqual([level_of_row(r) for r in (0, 3, 4, 8, 9, 13, 14)],
                         ["back", "back", "mid", "mid", "low", "low", "sea"])

    def test_central_stairs_rise_monotonically_northwards_without_gaps(self):
        col = PATH_COLS[1]
        # 行9の南端(y小)から行8の北端(y大)へ。1段=4ボクセル、各段は4ボクセル奥行き
        ys = range((ROWS - 1 - 9) * 8, (ROWS - 1 - 8) * 8 + 8)
        tops = [self.top_at(col * 8 + 4, y) for y in ys]
        self.assertEqual(tops, sorted(tops))
        self.assertEqual(tops[-1] - tops[0], 3)  # 最初の段(+1)から最後の段(+4)
        self.assertEqual(len(set(tops)), 4)

    def top_at(self, x, y):
        return int(np.nonzero(self.t[x, y])[0].max()) + 1

    def test_back_stairs_reach_the_back_level(self):
        col = PATH_COLS[1]
        ys = range((ROWS - 1 - 4) * 8, (ROWS - 1 - 4) * 8 + 8)
        tops = [self.top_at(col * 8 + 4, y) for y in ys]
        self.assertEqual(tops, sorted(tops))
        self.assertEqual(tops[-1], self.top(self.t, 5, 1))

    def test_sea_has_no_stone_rim_in_front(self):
        self.assertLess(self.top(self.t, 0, 17), self.top(self.t, 0, 13))


class HarborV2LayoutTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.chunks, cls.props = build_layout()

    def test_assets_are_known(self):
        for p in self.props:
            self.assertIn(p.asset, KNOWN)

    def test_central_path_is_clear_from_the_quay_to_the_chapel(self):
        blocked = set()
        for p in self.props:
            blocked |= footprint_cells(p)
        for row in range(0, 14):
            for col in PATH_COLS:
                if row in (0, 1, 2, 3) and col in PATH_COLS:
                    continue  # 礼拝堂そのものの前（奥）は扉の前まで
                self.assertNotIn((col, row), blocked, (col, row))

    def test_at_least_thirty_percent_of_land_is_open(self):
        blocked = set()
        for p in self.props:
            if p.asset in ("boat_large", "pier"):
                continue
            blocked |= footprint_cells(p)
        land = {(c, r) for c in range(COLS) for r in range(14)}
        free = len(land - blocked) / len(land)
        self.assertGreaterEqual(free, 0.30)

    def test_buildings_do_not_overlap(self):
        names = ("cottage", "chapel", "warehouse", "lighthouse", "well", "stall")
        cells = {}
        for p in self.props:
            if p.asset.split("_")[0] in names:
                for c in footprint_cells(p):
                    self.assertNotIn(c, cells, (p.asset, cells.get(c)))
                    cells[c] = p.asset

    def test_everything_stays_on_land_or_water_as_intended(self):
        for p in self.props:
            rows = {r for _, r in footprint_cells(p)}
            if p.asset in ("boat_large",):
                self.assertTrue(rows <= set(range(14, 18)), (p.asset, rows))
            elif p.asset != "pier":
                self.assertTrue(max(rows) <= 13, (p.asset, rows))

    def test_building_count_is_sparse(self):
        houses = [p for p in self.props if p.asset.startswith(("cottage", "chapel", "warehouse", "lighthouse"))]
        self.assertLessEqual(len(houses), 6)


class HarborV2UnitTest(unittest.TestCase):
    def test_one_character_stands_on_a_free_walkable_cell_at_ground_height(self):
        units = build_units()
        self.assertEqual(len(units), 1)
        u = units[0]
        self.assertTrue(u.source.is_file(), u.source)
        cell = (round(u.x), round(u.z))
        _, props = build_layout()
        blocked = set()
        for p in props:
            blocked |= footprint_cells(p)
        self.assertNotIn(cell, blocked)
        self.assertEqual(level_of_row(cell[1]), "low")
        self.assertEqual(u.y, 0.0)
        self.assertEqual(u.clips[:3], ["Idle", "Walk", "Attack"])

    def test_character_is_chibi_sized_relative_to_the_one_metre_tile(self):
        u = build_units()[0]
        self.assertTrue(0.8 <= 1.48 * u.scale <= 1.3)


if __name__ == "__main__":
    unittest.main()
