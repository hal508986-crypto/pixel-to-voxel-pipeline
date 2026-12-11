"""voxel_base3h_ref 用の武器パーツ（scripts/build_weapons_base3h_ref.py）のテスト。

ビルドは一時ディレクトリへ出力する。GLB は pygltflib を使わず JSON/BIN チャンクを直接読んで確かめる。
Khronos gltf-validator は Windows 環境で別途回す（AGENTS.md Step 5）。
"""
import json
import struct
import tempfile
import unittest
from pathlib import Path

import numpy as np

from scripts import build_voxel_base3h_ref as base
from scripts import build_weapons_base3h_ref as wb

ROOT = Path(__file__).resolve().parents[1]
REQUIRED_KINDS = {"sword", "spear", "axe", "bow", "arrow", "staff", "tome", "dagger",
                  "katana", "shotel", "rapier", "shichishito"}
REQUIRED_MARKERS = {
    "sword": {"Tip"},
    "dagger": {"Tip"},
    "spear": {"Tip", "Grip_Sub"},
    "axe": {"Tip", "Edge", "Grip_Sub"},
    "bow": {"String_Nock", "Arrow_Rest", "Limb_Top", "Limb_Bottom"},
    "arrow": {"Tip", "Nock"},
    "staff": {"Tip", "Cast_Point", "Grip_Sub"},
    "tome": {"Cast_Point"},
    "katana": {"Tip", "Edge", "Grip_Sub"},
    "shotel": {"Tip", "Edge", "Hook"},
    "rapier": {"Tip"},
    "shichishito": {"Tip"},
}
EXTRAS_KEYS = {"id", "name_ja", "kind", "attach_socket", "attach_bone", "socket_offset_m", "vox_per_meter",
               "grip_axis", "up_axis", "hands", "weapon_style", "length_m", "markers", "palette_slots"}


def read_glb(path: Path):
    data = path.read_bytes()
    magic, version, total = struct.unpack_from("<4sII", data, 0)
    assert magic == b"glTF" and version == 2 and total == len(data)
    jlen, jtype = struct.unpack_from("<I4s", data, 12)
    assert jtype == b"JSON"
    gltf = json.loads(data[20:20 + jlen])
    blen, btype = struct.unpack_from("<I4s", data, 20 + jlen)
    assert btype == b"BIN\x00"
    return gltf, data[28 + jlen:28 + jlen + blen]


def accessor_array(gltf, blob, idx):
    acc = gltf["accessors"][idx]
    bv = gltf["bufferViews"][acc["bufferView"]]
    dtype = {5126: np.float32, 5121: np.uint8, 5123: np.uint16, 5125: np.uint32}[acc["componentType"]]
    ncomp = {"SCALAR": 1, "VEC2": 2, "VEC3": 3, "VEC4": 4}[acc["type"]]
    off = bv.get("byteOffset", 0) + acc.get("byteOffset", 0)
    arr = np.frombuffer(blob, dtype=dtype, count=acc["count"] * ncomp, offset=off)
    return arr.reshape(acc["count"], ncomp) if ncomp > 1 else arr


def voxel_centers(mat):
    """占有ボクセルの中心（設計座標 = glTF 軸、vox）。"""
    nz = np.argwhere(mat > 0).astype(np.float64)
    return nz - np.asarray(wb.GRID_OFFSET, dtype=np.float64) + 0.5


class WeaponsBase3hRefTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._tmp = tempfile.TemporaryDirectory()
        cls.out = Path(cls._tmp.name)
        cls.catalog = wb.build_all(cls.out)
        cls.cfg = wb.load_config()
        cls.built = {e["id"]: (e, *wb.build_weapon(e)) for e in cls.cfg["weapons"]}

    @classmethod
    def tearDownClass(cls):
        cls._tmp.cleanup()

    def test_all_kinds_present(self):
        kinds = {e["kind"] for e in self.cfg["weapons"]}
        self.assertTrue(REQUIRED_KINDS <= kinds, REQUIRED_KINDS - kinds)
        ids = [e["id"] for e in self.cfg["weapons"]]
        self.assertEqual(len(ids), len(set(ids)))
        self.assertEqual(len(self.catalog["weapons"]), len(ids))

    def test_glb_structure_and_extras(self):
        for e in self.cfg["weapons"]:
            gltf, blob = read_glb(self.out / "glb" / f"{e['id']}.glb")
            node = gltf["nodes"][0]
            self.assertEqual(node["mesh"], 0)
            self.assertTrue(EXTRAS_KEYS <= set(node["extras"]), e["id"])
            ex = node["extras"]
            self.assertEqual(ex["attach_socket"], e["socket"])
            self.assertEqual(ex["attach_bone"], wb.SOCKET_PARENT[e["socket"]])
            self.assertNotIn("skins", gltf)
            # 目印ノード = extras.markers と一致
            kids = [gltf["nodes"][i] for i in node.get("children", [])]
            self.assertEqual({k["name"] for k in kids}, set(ex["markers"]))
            for k in kids:
                self.assertNotIn("mesh", k)
                np.testing.assert_allclose(k["translation"], ex["markers"][k["name"]], atol=1e-6)
            prim = gltf["meshes"][0]["primitives"][0]
            pos = accessor_array(gltf, blob, prim["attributes"]["POSITION"])
            nrm = accessor_array(gltf, blob, prim["attributes"]["NORMAL"])
            idx = accessor_array(gltf, blob, prim["indices"])
            self.assertTrue(np.isfinite(pos).all())
            np.testing.assert_allclose(np.linalg.norm(nrm, axis=1), 1.0, atol=1e-6)
            self.assertLess(int(idx.max()), len(pos))
            self.assertEqual(len(idx) % 3, 0)
            acc = gltf["accessors"][prim["attributes"]["POSITION"]]
            np.testing.assert_allclose(acc["min"], pos.min(axis=0), atol=1e-6)
            np.testing.assert_allclose(acc["max"], pos.max(axis=0), atol=1e-6)
            self.assertEqual(gltf["samplers"][0]["magFilter"], 9728)

    def test_socket_offset_matches_skeleton(self):
        skel = json.loads((ROOT / "configs" / "voxel_base3h_ref_skeleton.json").read_text(encoding="utf-8"))
        bones = {b["name"]: b for b in skel["bones"]}
        socks = {s["name"]: s for s in skel["optional_sockets"]}
        for sock, parent in wb.SOCKET_PARENT.items():
            self.assertEqual(socks[sock]["parent"], parent)
            d = np.array(socks[sock]["pivot"]) - np.array(bones[parent]["pivot"])
            want = np.array([d[0], d[2], -d[1]]) / skel["vox_per_meter"]
            np.testing.assert_allclose(wb.socket_offset_m(sock), want, atol=1e-5)

    def test_required_markers_and_near_geometry(self):
        for wid, (e, mat, _, markers) in self.built.items():
            self.assertTrue(REQUIRED_MARKERS[e["kind"]] <= set(markers), (wid, set(markers)))
            pts = voxel_centers(mat)
            for name, p in markers.items():
                d = np.min(np.linalg.norm(pts - np.asarray(p), axis=1))
                self.assertLess(d, 3.0, f"{wid}.{name} is {d:.2f} vox from the weapon")

    def test_tip_is_frontmost(self):
        """長軸は glTF +Z。Tip は武器の一番前（+Z 端）にある。"""
        for wid, (e, mat, _, markers) in self.built.items():
            if "Tip" not in markers or e["kind"] == "shotel":  # ショーテルの切っ先は弧の先で手前へ戻る
                continue
            zmax = voxel_centers(mat)[:, 2].max() + 0.5
            self.assertAlmostEqual(markers["Tip"][2], zmax, delta=1.01, msg=wid)
            self.assertGreater(markers["Tip"][2], 10.0, wid)

    def test_grip_fits_hand_hole(self):
        """手の箱の中（ソケットから glTF z -5..3、xy ±4）には 2x2 の柄しか入らない（指・手のひらと重ならない）。"""
        z0, z1 = wb.HAND_Z_RANGE
        for wid, (e, mat, _, _) in self.built.items():
            if e["kind"] == "arrow":  # 矢は筈をつまむだけ
                continue
            p = voxel_centers(mat)
            inside = (p[:, 2] > z0) & (p[:, 2] < z1) & (np.abs(p[:, 0]) < 4) & (np.abs(p[:, 1]) < 4)
            self.assertTrue(inside.any(), f"{wid}: nothing in the hand")
            q = p[inside]
            self.assertTrue((np.abs(q[:, 0]) < 1).all() and (np.abs(q[:, 1]) < 1).all(),
                            f"{wid}: grip thicker than 2x2 inside the hand")

    def test_rest_pose_clears_body(self):
        """レスト（A ポーズ）で手に載せたとき、胴・頭・脚のボクセルに刺さらない。"""
        body_parts, _ = base.build_body_voxels()
        body = np.zeros(base.SHAPE, dtype=bool)
        for g in body_parts.values():
            body |= g > 0
        socks = {s["name"]: np.array(s["pivot"]) for s in base.OPTIONAL_SOCKETS}
        for wid, (e, mat, _, _) in self.built.items():
            p = voxel_centers(mat)
            w = socks[e["socket"]] + np.stack([p[:, 0], -p[:, 2], p[:, 1]], axis=1)  # glTF → ボクセル空間
            ii = np.floor(w).astype(int)
            ok = np.all((ii >= 0) & (ii < np.array(base.SHAPE)), axis=1)
            ii = ii[ok]
            hit = body[ii[:, 0], ii[:, 1], ii[:, 2]]
            self.assertEqual(int(hit.sum()), 0, f"{wid} intersects the body at rest")
            self.assertGreater(w[:, 2].min(), -0.01, f"{wid} goes below the floor at rest")

    def test_symmetric_blades(self):
        for wid in ("weapon_sword", "weapon_dagger", "weapon_staff"):
            e, mat, _, _ = self.built[wid]
            occ = mat > 0
            ox, oy, _ = wb.GRID_OFFSET
            sub = occ[ox - 12:ox + 12, oy - 24:oy + 24]
            np.testing.assert_array_equal(sub, sub[::-1, :, :], err_msg=f"{wid} not symmetric in X")
            np.testing.assert_array_equal(sub, sub[:, ::-1, :], err_msg=f"{wid} not symmetric in Y")

    def test_bow_string_on_wielder_side(self):
        e, mat, _, mk = self.built["weapon_bow"]
        self.assertGreater(mk["String_Nock"][1], 4.0)        # 弦は +Y（腕を上げると自分側）
        self.assertGreater(mk["Limb_Top"][2], 25.0)
        self.assertLess(mk["Limb_Bottom"][2], -25.0)

    def test_bow_left_arrow_right(self):
        """弓矢は弓を左手（Offhand_L / Hand_L）、矢を右手（Weapon_R / Hand_R）に持つ。"""
        cfg = {e["id"]: e for e in self.cfg["weapons"]}
        exs = {}
        for wid in ("weapon_bow", "weapon_arrow"):
            gltf, _ = read_glb(self.out / "glb" / f"{wid}.glb")
            exs[wid] = gltf["nodes"][0]["extras"]
        self.assertEqual((exs["weapon_bow"]["attach_socket"], exs["weapon_bow"]["attach_bone"]), ("Offhand_L", "Hand_L"))
        self.assertEqual((exs["weapon_arrow"]["attach_socket"], exs["weapon_arrow"]["attach_bone"]), ("Weapon_R", "Hand_R"))
        self.assertEqual(cfg["weapon_bow"].get("companion"), "weapon_arrow")
        self.assertEqual(cfg["weapon_arrow"].get("companion_of"), "weapon_bow")
        # 矢の原点は矢筈（右手で持つ位置）
        np.testing.assert_allclose(exs["weapon_arrow"]["markers"]["Nock"][2], 0.0, atol=1e-6)

    def test_curved_blades(self):
        """反った刃は刃先の目印を持つ。日本刀は刃が -Y（峰が +Y）、ショーテルは -Y へ弧を描き切っ先が手前へ戻る。"""
        _, mat, _, mk = self.built["weapon_katana"]
        self.assertLess(mk["Edge"][1], mk["Tip"][1])               # 刃は峰より -Y 側
        self.assertLess(mk["Grip_Sub"][2], wb.HAND_Z_RANGE[0])     # 左手は右手より柄尻側
        _, mat, _, mk = self.built["weapon_shotel"]
        zmax = voxel_centers(mat)[:, 2].max() + 0.5
        self.assertLess(mk["Tip"][1], -15.0)
        self.assertLess(mk["Tip"][2], mk["Edge"][2] - 8.0)
        self.assertAlmostEqual(mk["Edge"][2], zmax, delta=1.5)     # 弧の頂が一番前
        self.assertLess(mk["Hook"][2], mk["Edge"][2])

    def test_blades_are_two_voxels_thick(self):
        """追加の剣の刀身は厚み 2 vox（X）。鍔・柄頭より前で X の外へはみ出さない。"""
        for wid in ("weapon_katana", "weapon_shotel", "weapon_rapier", "weapon_shichishito"):
            _, mat, _, _ = self.built[wid]
            p = voxel_centers(mat)
            ahead = p[:, 2] > 8.0
            self.assertTrue((np.abs(p[ahead, 0]) < 1).all(), wid)

    def test_palette_indices_defined(self):
        for wid, (e, mat, colors, _) in self.built.items():
            used = set(np.unique(colors[colors > 0]).tolist())
            self.assertTrue(used <= set(range(1, len(wb.PALETTE) + 1)), (wid, used))
            self.assertTrue(((mat > 0) == (colors > 0)).all(), wid)


if __name__ == "__main__":
    unittest.main()
