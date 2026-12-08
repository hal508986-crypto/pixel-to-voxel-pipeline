import unittest

from scripts.build_srpg_castle_interior import SIZE, build_layout


class CastleInteriorLayoutTest(unittest.TestCase):
    def test_floor_covers_twenty_by_twenty_cells_once(self):
        floor, structure, _ = build_layout()
        self.assertEqual(SIZE, 20)
        self.assertEqual(len(floor), SIZE ** 2)
        self.assertEqual({(p.x, p.z) for p in floor}, {(x, z) for x in range(20) for z in range(20)})
        self.assertEqual(len(structure), len({(p.x, p.z) for p in structure}))

    def test_entry_reaches_the_hall_and_all_four_rooms(self):
        _, structure, _ = build_layout()
        blocked = {(p.x, p.z) for p in structure}
        reached = {(9, 19)}
        self.assertNotIn((9, 19), blocked)
        frontier = list(reached)
        while frontier:
            x, z = frontier.pop()
            for nx, nz in ((x-1, z), (x+1, z), (x, z-1), (x, z+1)):
                cell = (nx, nz)
                if 0 <= nx < SIZE and 0 <= nz < SIZE and cell not in blocked | reached:
                    reached.add(cell)
                    frontier.append(cell)
        for doorway in ((9, 8), (3, 5), (16, 5), (3, 13), (16, 13)):
            self.assertIn(doorway, reached)


if __name__ == "__main__":
    unittest.main()
