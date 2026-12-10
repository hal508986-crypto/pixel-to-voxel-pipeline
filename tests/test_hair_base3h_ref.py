"""voxel_base3h_ref 用の付け替え髪型パーツ（scripts/build_hair_base3h_ref.py）のテスト。

ビルドは一時ディレクトリへ出力する。GLB は pygltflib を使わず JSON/BIN チャンクを直接読んで確かめる。
Khronos gltf-validator は Windows 環境で別途回す（AGENTS.md Step 5）。
"""
import json
import struct
import tempfile
import unittest
from pathlib import Path

import numpy as np

from scripts import build_hair_base3h_ref as hb

ROOT = Path(__file__).resolve().parents[1]


def read_glb(path: Path):
    data = path.read_bytes()
    magic, version, total = struct.unpack_from("<4sII", data, 0)
    assert magic == b"glTF" and version == 2 and total == len(data)
    jlen, jtype = struct.unpack_from("<I4s", data, 12)
    assert jtype == b"JSON"
    gltf = json.loads(data[20:20 + jlen])
    blen, btype = struct.unpack_from("<I4s", data, 20 + jlen)
    assert btype == b"BIN\x00"
    blob = data[28 + jlen:28 + jlen + blen]
    return gltf, blob


def accessor_array(gltf, blob, idx):
    acc = gltf["accessors"][idx]
    bv = gltf["bufferViews"][acc["bufferView"]]
    dtype = {5126: np.float32, 5123: np.uint16, 5125: np.uint32}[acc["componentType"]]
    ncomp = {"SCALAR": 1, "VEC2": 2, "VEC3": 3}[acc["type"]]
    off = bv.get("byteOffset", 0) + acc.get("byteOffset", 0)
    arr = np.frombuffer(blob, dtype=dtype, count=acc["count"] * ncomp, offset=off)
    return arr.reshape(acc["count"], ncomp) if ncomp > 1 else arr


class HairBase3hRefTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._tmp = tempfile.TemporaryDirectory()
        cls.out = Path(cls._tmp.name)
        cls.catalog = hb.build_all(cls.out)
        cls.cfg = hb.load_presets()
        cls.masks = hb.load_base_masks()
        cls.blocks = {
            p["id"]: hb.build_hair_blocks(p, cls.cfg.get("defaults", {}), cls.masks[0], cls.masks[1])
            for p in cls.cfg["presets"]
        }

    @classmethod
    def tearDownClass(cls):
        cls._tmp.cleanup()

    def test_catalog_matches_presets(self):
        ids = [p["id"] for p in self.cfg["presets"]]
        self.assertEqual(len(ids), len(set(ids)))
        self.assertEqual([h["id"] for h in self.catalog["hairs"]], ids)
        self.assertGreaterEqual(len(ids), 12)
        saved = json.loads((self.out / "catalog.json").read_text(encoding="utf-8"))
        self.assertEqual(saved["attach_bone"], "Head")
        self.assertEqual(saved["pivot_vox"], [48.0, 48.0, 74.0])
        self.assertEqual(saved["palette_slots"], {"hair": [1, 2, 3, 4], "accent": [5, 6, 7]})

    def test_head_pivot_matches_skeleton(self):
        skel = json.loads((ROOT / "configs" / "voxel_base3h_ref_skeleton.json").read_text(encoding="utf-8"))
        head = next(b for b in skel["bones"] if b["name"] == "Head")
        self.assertEqual(tuple(head["pivot"]), hb.HEAD_PIVOT_VOX)

    def test_hair_never_overlaps_head_or_body(self):
        head, body, _ = self.masks
        for hid, blk in self.blocks.items():
            with self.subTest(hair=hid):
                self.assertGreater(int(np.count_nonzero(blk)), 0)
                self.assertEqual(int(np.count_nonzero((blk > 0) & (head | body))), 0)

    def test_every_hair_touches_the_scalp(self):
        head = self.masks[0]
        touch = hb.dilate18(head) & ~head
        for hid, blk in self.blocks.items():
            with self.subTest(hair=hid):
                self.assertGreater(int(np.count_nonzero((blk > 0) & touch)), 200)

    def test_face_stays_clear_below_brow(self):
        # 正面（±40°）で前髪の下端（bz 45）より下には髪を置かない
        _, _, _, dx, dy, theta = hb._block_coords()
        iz = np.indices(hb.HAIR_SHAPE_BLK)[2]
        face = (theta < 40.0) & (iz < 45) & (iz >= 37) & (dy < 0)
        for hid, blk in self.blocks.items():
            with self.subTest(hair=hid):
                self.assertEqual(int(np.count_nonzero((blk > 0) & face)), 0)

    def test_symmetric_styles_are_mirror_symmetric(self):
        asym = {p["id"] for p in self.cfg["presets"] if p.get("asymmetric")}
        for hid, blk in self.blocks.items():
            if hid in asym:
                continue
            with self.subTest(hair=hid):
                occ = blk > 0
                self.assertTrue(np.array_equal(occ, occ[::-1, :, :]))

    def test_glb_structure_and_quality(self):
        for h in self.catalog["hairs"]:
            with self.subTest(hair=h["id"]):
                gltf, blob = read_glb(self.out / h["path"])
                node = gltf["nodes"][0]
                self.assertEqual(node["extras"]["attach_bone"], "Head")
                self.assertNotIn("skin", node)
                prim = gltf["meshes"][0]["primitives"][0]
                pos = accessor_array(gltf, blob, prim["attributes"]["POSITION"])
                nrm = accessor_array(gltf, blob, prim["attributes"]["NORMAL"])
                idx = accessor_array(gltf, blob, prim["indices"])
                acc = gltf["accessors"][prim["attributes"]["POSITION"]]
                self.assertEqual(acc["min"], [float(v) for v in pos.min(axis=0)])
                self.assertEqual(acc["max"], [float(v) for v in pos.max(axis=0)])
                self.assertTrue(np.all(np.isfinite(pos)))
                self.assertLess(float(np.max(np.abs(np.linalg.norm(nrm, axis=1) - 1.0))), 1e-3)
                self.assertLess(int(idx.max()), len(pos))
                self.assertEqual(len(idx) % 3, 0)
                smp = gltf["samplers"][0]
                self.assertEqual((smp["magFilter"], smp["minFilter"], smp["wrapS"], smp["wrapT"]),
                                 (9728, 9728, 33071, 33071))
                # 頭頂より 0.3 m 以上・ピボットより 0.6 m 以上下へはみ出さない
                self.assertLess(float(pos[:, 1].max()), (112 - 74) / 70.0 + 0.3)
                self.assertGreater(float(pos[:, 1].min()), -0.6)
                for view in gltf["bufferViews"]:
                    self.assertEqual(view["byteOffset"] % 4, 0)


if __name__ == "__main__":
    unittest.main()
