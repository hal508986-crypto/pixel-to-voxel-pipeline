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
# 揺れる房を作る追加パーツと、その房の本数
SWAY_EXTRAS = {"ponytail": 1, "side_tail": 1, "braid": 1, "twintails": 2, "twin_braids": 2, "drills": 2}
BASE_CLIPS = ["Idle", "Walk", "Dash", "Jump"]


def quat_angle_deg(q):
    return np.degrees(2.0 * np.arccos(np.clip(np.abs(q[..., 3]), 0.0, 1.0)))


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
    dtype = {5126: np.float32, 5121: np.uint8, 5123: np.uint16, 5125: np.uint32}[acc["componentType"]]
    ncomp = {"SCALAR": 1, "VEC2": 2, "VEC3": 3, "VEC4": 4, "MAT4": 16}[acc["type"]]
    off = bv.get("byteOffset", 0) + acc.get("byteOffset", 0)
    arr = np.frombuffer(blob, dtype=dtype, count=acc["count"] * ncomp, offset=off)
    return arr.reshape(acc["count"], ncomp) if ncomp > 1 else arr


def sway_chain_count(preset) -> int:
    return sum(SWAY_EXTRAS.get(ex["type"], 0) for ex in preset.get("extras", []))


SWAY_STYLES = {p["id"] for p in hb.load_presets()["presets"] if sway_chain_count(p)}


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
                if h["id"] in SWAY_STYLES:
                    self.assertEqual(node["name"], "Hair_Root")
                    self.assertIn("skins", gltf)
                else:
                    self.assertNotIn("skins", gltf)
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

    def test_sway_styles_have_rigid_sway_bones(self):
        found = {h["id"] for h in self.catalog["hairs"] if h["sway_joints"]}
        self.assertEqual(found, SWAY_STYLES)
        for hid in sorted(SWAY_STYLES):
            with self.subTest(hair=hid):
                gltf, blob = read_glb(self.out / "glb" / f"{hid}.glb")
                skin = gltf["skins"][0]
                names = [gltf["nodes"][j]["name"] for j in skin["joints"]]
                self.assertEqual(names[0], "Hair_Root")
                preset = next(p for p in self.cfg["presets"] if p["id"] == hid)
                self.assertEqual(len(names), 1 + hb.SWAY_SEGMENTS * sway_chain_count(preset))
                prim = gltf["meshes"][0]["primitives"][0]
                jnt = accessor_array(gltf, blob, prim["attributes"]["JOINTS_0"])
                wgt = accessor_array(gltf, blob, prim["attributes"]["WEIGHTS_0"])
                idx = accessor_array(gltf, blob, prim["indices"]).reshape(-1, 3)
                # 剛体のみ（non_rigid_vertices == 0）・ボーン境界をまたぐ三角形なし（cross_bone_merged_triangles == 0）
                self.assertTrue(np.all(wgt == np.array([1, 0, 0, 0], dtype=np.float32)))
                self.assertTrue(np.all(jnt[:, 1:] == 0))
                tri_j = jnt[idx, 0]
                self.assertEqual(int(np.count_nonzero((tri_j != tri_j[:, :1]).any(axis=1))), 0)
                # 根元（Hair_Root）にも揺れる側にも頂点がある
                used = set(np.unique(jnt[:, 0]).tolist())
                self.assertIn(0, used)
                self.assertEqual(used, set(range(len(names))))
                ibm = accessor_array(gltf, blob, skin["inverseBindMatrices"])
                self.assertEqual(ibm.shape, (len(names), 16))

    def test_sway_clips_follow_base_clips(self):
        anim = json.loads((ROOT / "configs" / "voxel_base3h_ref_animations.json").read_text(encoding="utf-8"))
        for hid in sorted(SWAY_STYLES):
            gltf, blob = read_glb(self.out / "glb" / f"{hid}.glb")
            self.assertEqual([a["name"] for a in gltf["animations"]], BASE_CLIPS)
            for a in gltf["animations"]:
                with self.subTest(hair=hid, clip=a["name"]):
                    clip = anim["clips"][a["name"]]
                    self.assertEqual(a["extras"]["loop"], bool(clip["loop"]))
                    peak_motion = 0.0
                    for ch in a["channels"]:
                        smp = a["samplers"][ch["sampler"]]
                        self.assertEqual(ch["target"]["path"], "rotation")
                        self.assertEqual(smp["interpolation"], "LINEAR")
                        times = accessor_array(gltf, blob, smp["input"])
                        q = accessor_array(gltf, blob, smp["output"])
                        self.assertEqual(len(times), clip["frames"] + 1)
                        self.assertAlmostEqual(float(times[-1]), clip["frames"] / anim["fps"], places=5)
                        self.assertLess(float(np.max(np.abs(np.linalg.norm(q, axis=1) - 1.0))), 1e-4)
                        self.assertLessEqual(float(quat_angle_deg(q).max()), hb.SWAY_MAX_DEG + 0.5)
                        # 隣り合うキーで裏回りしない
                        self.assertTrue(np.all(np.sum(q[1:] * q[:-1], axis=1) > 0.0))
                        if clip["loop"]:
                            self.assertLess(float(np.max(np.abs(q[-1] - q[0]))), 1e-5)
                        else:  # 単発クリップは静止姿勢で始まり静止姿勢で終わる
                            self.assertLess(float(quat_angle_deg(q[0])), 0.5)
                            self.assertLess(float(quat_angle_deg(q[-1])), 0.5)
                        peak_motion = max(peak_motion, float(quat_angle_deg(q).max()))
                    if a["name"] in ("Walk", "Dash", "Jump"):
                        self.assertGreater(peak_motion, 2.0)

    def test_long_back_hair_falls_without_a_gap(self):
        # 肩より長い後ろ髪は、頭の後ろから毛先近くまで中央の列が途切れない（頭の下の丸みで段差を作らない）
        for p in self.cfg["presets"]:
            bb = float(p.get("back", {}).get("bottom", 99))
            if bb >= hb.FALL_BACK_BELOW:
                continue
            with self.subTest(hair=p["id"]):
                # 頭に固定された髪だけを見る（ハーフアップの小さな房など、揺れる房は外形に数えない）
                grid, tag, _ = hb.build_hair_layout(p, self.cfg.get("defaults", {}), self.masks[0], self.masks[1])
                blk = np.where(tag == 0, grid, 0)
                for z in range(int(np.ceil(bb)) + 3, 47):
                    self.assertTrue(bool(np.any(blk[hb.CB, hb.CB:, z] > 0)), f"no back hair at bz={z}")
                # 頭の下側の丸み（bz 37〜44）で、後ろ髪の外形が頭の後ろの張りから内側へ入らない
                top = int(np.nonzero(blk[hb.CB, :, 46] > 0)[0].max())
                for z in range(max(int(np.ceil(bb)), hb.HEAD_BOTTOM_BZ), 46):
                    outer = int(np.nonzero(blk[hb.CB, :, z] > 0)[0].max())
                    self.assertGreaterEqual(outer, top, f"back hair tucks in at bz={z}")


if __name__ == "__main__":
    unittest.main()
