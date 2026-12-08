import unittest

import numpy as np

from scripts import procedural_props as P

NAMES = ["stone", "stone_l", "stone_d", "iron", "lit", "timber", "wood", "wood_l", "deep", "water", "roof_red",
         "roof_red_l", "orange", "green_p", "awn_red", "awn_white", "blue", "foam", "sail", "sail_w", "glass",
         "plaster", "plaster_d", "door", "gold"]
C = {n: i + 1 for i, n in enumerate(NAMES)}


def connected(g):
    filled = g > 0
    start = tuple(np.argwhere(filled[:, :, 0])[0]) + (0,)
    seen, stack = {start}, [start]
    while stack:
        x, y, z = stack.pop()
        for d in ((1, 0, 0), (-1, 0, 0), (0, 1, 0), (0, -1, 0), (0, 0, 1), (0, 0, -1)):
            n = (x + d[0], y + d[1], z + d[2])
            if all(0 <= n[i] < filled.shape[i] for i in range(3)) and filled[n] and n not in seen:
                seen.add(n)
                stack.append(n)
    return len(seen) == int(filled.sum())


def colours(g):
    return {int(v) for v in np.unique(g) if v}


# 名前 -> (関数, 期待する (x, y) タイル数, 高さの範囲, 必須の色, 使う色数の下限)
CASES = {
    "lamp": (P.lamp, (1, 1), (40, 60), ["iron", "lit", "stone"], 4),
    "crate": (P.crate, (1, 1), (10, 20), ["wood", "wood_l", "timber"], 3),
    "barrel": (P.barrel, (1, 1), (14, 22), ["wood", "wood_l", "iron"], 3),
    "well": (P.well, (2, 2), (44, 60), ["stone", "stone_d", "water", "roof_red", "timber"], 6),
    "stall": (P.stall, (3, 2), (48, 64), ["awn_red", "awn_white", "orange", "green_p", "timber"], 7),
    "pier": (P.pier, (2, 4), (24, 24), ["wood", "wood_l", "timber"], 3),
    "boat": (P.boat, (3, 4), (80, 96), ["wood", "sail", "sail_w", "blue", "foam"], 8),
    "lighthouse": (P.lighthouse, (3, 3), (150, 180), ["roof_red", "plaster", "lit", "iron", "gold", "stone"], 8),
}


class PropsTest(unittest.TestCase):
    def test_every_prop_has_the_tile_footprint_height_and_colours(self):
        for name, (fn, (cx, cy), (h0, h1), need, many) in CASES.items():
            with self.subTest(name):
                g = fn(C)
                self.assertEqual(g.shape[:2], (cx * 24, cy * 24))
                self.assertTrue(h0 <= g.shape[2] <= h1, g.shape)
                got = colours(g)
                for n in need:
                    self.assertIn(C[n], got, n)
                self.assertGreaterEqual(len(got), many)

    def test_every_prop_is_grounded_and_one_connected_piece(self):
        for name, (fn, *_rest) in CASES.items():
            with self.subTest(name):
                g = fn(C)
                self.assertGreater(int((g[:, :, 0] > 0).sum()), 0)
                self.assertTrue(connected(g))

    def test_every_prop_is_symmetric_enough_to_be_centred_on_its_tile(self):
        for name, (fn, *_rest) in CASES.items():
            with self.subTest(name):
                g = fn(C) > 0
                xs, ys, _ = np.nonzero(g)
                half_x, half_y = g.shape[0] / 2, g.shape[1] / 2
                self.assertLess(abs((xs.min() + xs.max() + 1) / 2 - half_x), g.shape[0] * 0.12)
                if name not in ("boat",):
                    self.assertLess(abs((ys.min() + ys.max() + 1) / 2 - half_y), g.shape[1] * 0.12)

    def test_boat_bow_is_narrower_than_amidships(self):
        g = P.boat(C) > 0
        width = lambda y: int(g[:, y, :].any(axis=1).sum())
        self.assertLess(width(2), width(40))

    def test_lighthouse_has_alternating_bands_and_a_lit_lantern_room(self):
        g = P.lighthouse(C)
        bands = {int(v) for v in np.unique(g[:, :, 10:115]) if v}
        self.assertTrue({C["roof_red"], C["roof_red_l"]} & bands)
        self.assertTrue({C["plaster"], C["plaster_d"]} & bands)
        self.assertGreater(int((g[:, :, 123:146] == C["lit"]).sum()), 200)

    def test_pier_deck_top_is_flat_at_the_full_height(self):
        g = P.pier(C) > 0
        self.assertTrue(g[:, :, 23].all())

    def test_stall_awning_slopes_down_towards_the_front(self):
        g = P.stall(C)
        awn = np.isin(g, [C["awn_red"], C["awn_white"]])
        top_at = lambda y: int(np.nonzero(awn[:, y, :].any(axis=0))[0].max())
        self.assertGreater(top_at(38), top_at(8))


if __name__ == "__main__":
    unittest.main()
