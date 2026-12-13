"""R11-S03: 形状バリエーション用に追加した任意引数が、既定値で従来出力を 1 voxel も変えないことの固定。"""
import hashlib
import unittest

import numpy as np

from scripts import procedural_props as P
from scripts import procedural_tree as T
from scripts.srpg_harbor_town_art import INDEX


def sha(g):
    return hashlib.sha256(str(g.shape).encode() + np.ascontiguousarray(g).tobytes()).hexdigest()[:16]


# 引数追加前（研究基準 SHA 以降の main）の出力から取得した固定値
GOLDEN = {"tree": "bbf33ae37f26f175", "crate": "8debfdcdf884e135", "barrel": "e91941ea66748c12",
          "well": "a86081e323a09d6d", "lamp": "481749750bd4ce99", "slime": "3460dbe89ada74d8"}


class DefaultOutputUnchangedTest(unittest.TestCase):
    def test_tree_default(self):
        colors = T.TreeColors(*(INDEX[n] for n in ("leaf_d", "leaf", "leaf_lt", "leaf_h", "trunk_d", "trunk", "trunk_lt")))
        self.assertEqual(sha(T.build_broadleaf_tree(24, colors, 701)), GOLDEN["tree"])

    def test_props_default(self):
        for name in ("crate", "barrel", "well", "lamp"):
            self.assertEqual(sha(getattr(P, name)(INDEX)), GOLDEN[name], name)

    def test_slime_default(self):
        from scripts.procedural_slime import INDEX as SI, build_slime
        self.assertEqual(sha(build_slime(SI)), GOLDEN["slime"])
        self.assertNotEqual(sha(build_slime(SI, scale=(1.1, 0.9, 0.8), tip_shear=3.0)), GOLDEN["slime"])

    def test_params_actually_change_shape(self):
        colors = T.TreeColors(*(INDEX[n] for n in ("leaf_d", "leaf", "leaf_lt", "leaf_h", "trunk_d", "trunk", "trunk_lt")))
        self.assertNotEqual(sha(T.build_broadleaf_tree(24, colors, 701, trunk_height=0.7)), GOLDEN["tree"])
        self.assertNotEqual(sha(P.barrel(INDEX, bulge=3.0)), GOLDEN["barrel"])
        self.assertNotEqual(sha(P.well(INDEX, ring_outer=17)), GOLDEN["well"])


if __name__ == "__main__":
    unittest.main()
