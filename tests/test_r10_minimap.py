import json
import unittest

import numpy as np

from scripts.r10_spatial import plan as P
from scripts.r10_spatial import minimap as M
from scripts.r10_spatial.units import AGENT_PRESETS
from scripts.r10_spatial.plan_eval import predict_reach


class MinimapTest(unittest.TestCase):
    def setUp(self):
        self.plan = P.generate_graph_guided(40, 40, seed=3)

    def test_image_size_and_markers(self):
        img = M.render_minimap(self.plan, scale=6)
        self.assertEqual(img.size, (40 * 6, 40 * 6))
        ex, ey = self.plan.room(self.plan.entrance).center
        self.assertEqual(img.getpixel((ex * 6 + 3, ey * 6 + 3))[:3], M.COLOR_ENTRANCE)
        self.assertEqual(img.getpixel((0, 0))[:3], M.COLOR_VOID)

    def test_unexplored_rooms_are_dimmed(self):
        full = M.render_minimap(self.plan, scale=6)
        r = next(r for r in self.plan.rooms if r.id not in (self.plan.entrance, self.plan.exit))
        part = M.render_minimap(self.plan, scale=6, explored={self.plan.entrance})
        px = (r.x0 * 6 + 2, r.y0 * 6 + 2)
        self.assertLess(sum(part.getpixel(px)[:3]), sum(full.getpixel(px)[:3]))

    def test_reach_overlay_changes_pixels(self):
        reach = predict_reach(self.plan, AGENT_PRESETS["boss_large"]).mask
        a = M.render_minimap(self.plan, scale=4)
        b = M.render_minimap(self.plan, scale=4, reach=reach)
        self.assertNotEqual(a.tobytes(), b.tobytes())

    def test_plan_to_dict_roundtrips_json_and_keeps_levels_separate(self):
        d = M.plan_to_dict(self.plan)
        s = json.loads(json.dumps(d))
        self.assertEqual(len(s["rooms"]), len(self.plan.rooms))
        self.assertEqual(len(s["portals"]), len(self.plan.portals))
        self.assertEqual(s["entrance"], self.plan.entrance)
        self.assertEqual(s["levels"], 1)
        self.assertEqual(np.array(s["floor"]).shape, self.plan.grid.floor.shape)


if __name__ == "__main__":
    unittest.main()
