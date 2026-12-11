"""新 3 頭身リファレンス素体 `voxel_base3h_ref` の構造・configs 整合・正本一致テスト。

旧素体 `humanoid_base3h`（tests/test_humanoid_base3h.py）とは独立した単体ビルダーを検証する。
ビルドは必ず一時ディレクトリへ出力する（既定出力先 outputs/voxel_base3h_ref の正本を上書きしない）。
"""
import io
import json
import tempfile
import unittest
from pathlib import Path

import numpy as np
from PIL import Image
from pygltflib import GLTF2

from scripts import build_voxel_base3h_ref as ref

ROOT = Path(__file__).resolve().parents[1]
CONFIG = ROOT / "configs"
FINAL_ANIM = ROOT / "docs" / "research" / "base3h-animation-refinement" / "exp_v2" / "final_best" / "anim_final_best.json"
CANONICAL_GLB = ROOT / "outputs" / "voxel_base3h_ref" / "voxel_base3h_ref.glb"

EXPECTED_BONES = [
    "Root", "Pelvis", "Spine", "Head",
    "UpperArm_L", "Forearm_L", "Hand_L", "UpperArm_R", "Forearm_R", "Hand_R",
    "Thigh_L", "Shin_L", "Foot_L", "Thigh_R", "Shin_R", "Foot_R",
]
EXPECTED_CLIPS = {"Idle": (48, True), "Walk": (24, True), "Dash": (16, True), "Jump": (28, False)}


class VoxelBase3hRefTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._tmp = tempfile.TemporaryDirectory()
        cls.out = Path(cls._tmp.name)
        cls.metrics = ref.build_all(cls.out)
        cls.glb_path = cls.out / "voxel_base3h_ref.glb"
        cls.gltf = GLTF2().load(str(cls.glb_path))
        cls.skel_cfg = json.loads((CONFIG / "voxel_base3h_ref_skeleton.json").read_text(encoding="utf-8"))
        cls.anim_cfg = json.loads((CONFIG / "voxel_base3h_ref_animations.json").read_text(encoding="utf-8"))

    @classmethod
    def tearDownClass(cls):
        cls._tmp.cleanup()

    # --- 既定値 ---------------------------------------------------------
    def test_formal_animation_config_matches_research_candidate(self):
        formal = json.loads((CONFIG / "voxel_base3h_ref_animations.json").read_text(encoding="utf-8"))
        candidate = json.loads(FINAL_ANIM.read_text(encoding="utf-8"))
        self.assertEqual(formal, candidate)
        self.assertEqual(ref.build_animation_config(), formal)

    def test_dense_track_sampling_preserves_baked_values(self):
        config = ref.build_animation_config()
        track = config["clips"]["Dash"]["bones"]["Pelvis"]
        sampled = ref.sample_track(track, 16, 24)
        for i, key in enumerate(track):
            self.assertEqual(sampled[i]["euler"], key["euler"])
            self.assertEqual(sampled[i]["offset"], key.get("offset", [0.0, 0.0, 0.0]))

    def test_default_out_dir_matches_repo_convention(self):
        self.assertEqual(ref.DEFAULT_OUT_DIR, ROOT / "outputs" / "voxel_base3h_ref")

    # --- 骨格 -----------------------------------------------------------
    def test_skeleton_16_bones_and_sockets(self):
        bones = self.skel_cfg["bones"]
        self.assertEqual([b["name"] for b in bones], EXPECTED_BONES)
        names = {b["name"] for b in bones}
        for b in bones[1:]:
            self.assertIn(b["parent"], names)
        sockets = {s["name"]: s["parent"] for s in self.skel_cfg["optional_sockets"]}
        self.assertEqual(sockets, {"Ponytail": "Head", "Cape": "Spine", "Weapon_R": "Hand_R", "Offhand_L": "Hand_L"})
        self.assertEqual(self.skel_cfg["grid_shape"], [96, 96, 114])
        self.assertEqual(self.skel_cfg["vox_per_meter"], 70.0)

    def test_configs_match_builder_output(self):
        """リポジトリの configs が、ビルダーが書き出す内容と（改行差を除き）一致する。"""
        for name in ("voxel_base3h_ref_skeleton.json", "voxel_base3h_ref_animations.json"):
            built = json.loads((self.out / "configs" / name).read_text(encoding="utf-8"))
            repo = json.loads((CONFIG / name).read_text(encoding="utf-8"))
            self.assertEqual(built, repo, name)

    # --- ボクセル（グリッド）-------------------------------------------
    def test_body_grid_height_grounding_and_symmetry(self):
        parts, _ = ref.build_body_voxels()
        self.assertEqual(set(parts), set(ref.BODY_PART_NAMES))
        total = np.zeros(ref.SHAPE, dtype=bool)
        for g in parts.values():
            self.assertEqual(g.shape, ref.SHAPE)
            total |= g > 0
        zs = np.flatnonzero(total.any(axis=(0, 1)))
        self.assertEqual(int(zs[0]), 0)            # 接地
        self.assertEqual(int(zs[-1]) + 1, 112)     # 全高 112 vox = 1.600 m
        # 左右対称（X 反転）
        self.assertTrue(np.array_equal(total, total[::-1, :, :]))
        # 両足が接地
        z0 = total[:, :, 0]
        self.assertGreater(np.count_nonzero(z0[:48, :]), 20)
        self.assertGreater(np.count_nonzero(z0[48:, :]), 20)

    # --- GLB 構造 ------------------------------------------------------
    def test_glb_bounds_grounding_and_symmetry(self):
        b = self.metrics["bounds_m"]
        self.assertAlmostEqual(b["size"][1], 1.600, places=3)
        self.assertEqual(b["min"][1], 0.0)
        self.assertAlmostEqual(b["min"][0], -b["max"][0], places=4)
        self.assertAlmostEqual(b["min"][2], -b["max"][2], places=4)
        self.assertEqual(self.metrics["vox_per_meter"], 70.0)

    def test_glb_skin_primitives_uint16_and_rigid_weights(self):
        g = self.gltf
        self.assertEqual(len(g.skins), 1)
        self.assertEqual(len(g.skins[0].joints), 16)
        prims = g.meshes[0].primitives
        self.assertEqual(len(prims), 15)
        for p in prims:
            self.assertEqual(g.accessors[p.indices].componentType, 5123)  # UNSIGNED_SHORT
            self.assertLessEqual(g.accessors[p.attributes.POSITION].count, 65535)
        blob = g.binary_blob()
        acc = g.accessors[prims[0].attributes.WEIGHTS_0]
        bv = g.bufferViews[acc.bufferView]
        w = np.frombuffer(blob, np.float32, count=acc.count * 4, offset=bv.byteOffset + (acc.byteOffset or 0))
        self.assertTrue(np.allclose(w.reshape(-1, 4), [1, 0, 0, 0]))
        self.assertEqual(bv.byteStride, 16)
        # スキンメッシュは scenes[0].nodes 直下
        self.assertEqual(len(g.scenes[0].nodes), 2)

    def test_glb_material_sampler_nearest_clamp(self):
        g = self.gltf
        self.assertEqual(g.materials[0].name, "NeutralClayPalette")
        s = g.samplers[0]
        self.assertEqual((s.magFilter, s.minFilter, s.wrapS, s.wrapT), (9728, 9728, 33071, 33071))

    def test_glb_clips_24fps_loop_flags(self):
        g = self.gltf
        self.assertEqual([a.name for a in g.animations], list(EXPECTED_CLIPS))
        for a in g.animations:
            frames, loop = EXPECTED_CLIPS[a.name]
            self.assertEqual(a.extras.get("loop"), loop, a.name)
            self.assertEqual(self.anim_cfg["clips"][a.name]["frames"], frames)
            self.assertEqual(self.anim_cfg["clips"][a.name]["loop"], loop)
        self.assertEqual(self.anim_cfg["fps"], 24)
        # 全チャンネルの最終時刻 = frames/24 未満（ループ素材は終端=始端の 1 フレーム手前まで）か同値
        blob = g.binary_blob()
        for a in g.animations:
            frames, _ = EXPECTED_CLIPS[a.name]
            tmax = 0.0
            for smp in a.samplers:
                acc = g.accessors[smp.input]
                tmax = max(tmax, float(acc.max[0]))
            self.assertLessEqual(tmax, frames / 24.0 + 1e-6, a.name)
            self.assertGreater(tmax, (frames - 2) / 24.0, a.name)

    def test_idle_walk_feet_stay_grounded_in_configs(self):
        """全クリップはベイク済み接地を保持し、ビルダーの二重接地補正をスキップする。"""
        clips = self.anim_cfg["clips"]
        self.assertTrue(all(clips[name]["skip_ground_compensate"] for name in EXPECTED_CLIPS))
        self.assertFalse(any(clips[name]["ground_clamp"] for name in EXPECTED_CLIPS))

    # --- 正本（同梱 GLB）との一致 -------------------------------------
    def test_regenerated_glb_matches_canonical(self):
        """正本 GLB（outputs/ は gitignore）が在れば、PNG 以外の全バイトと PNG デコード結果が一致する。

        PNG 圧縮バイトは Pillow/zlib のバージョンで変わり得るため sha256 一致は要求しない。
        """
        if not CANONICAL_GLB.exists():
            self.skipTest("正本 GLB が outputs/voxel_base3h_ref/ に無い（gitignore 対象）")
        a = GLTF2().load(str(CANONICAL_GLB))
        b = self.gltf
        self.assertEqual(len(a.bufferViews), len(b.bufferViews))
        png_bv = a.images[0].bufferView
        self.assertEqual(png_bv, b.images[0].bufferView)
        ba, bb = a.binary_blob(), b.binary_blob()
        for i, (va, vb) in enumerate(zip(a.bufferViews, b.bufferViews)):
            if i == png_bv:
                continue
            self.assertEqual((va.byteOffset, va.byteLength), (vb.byteOffset, vb.byteLength), f"bufferView {i}")
            self.assertEqual(ba[va.byteOffset:va.byteOffset + va.byteLength],
                             bb[vb.byteOffset:vb.byteOffset + vb.byteLength], f"bufferView {i}")

        def decode(g, blob):
            v = g.bufferViews[png_bv]
            return np.array(Image.open(io.BytesIO(blob[v.byteOffset:v.byteOffset + v.byteLength])).convert("RGBA"))

        self.assertTrue(np.array_equal(decode(a, ba), decode(b, bb)))


if __name__ == "__main__":
    unittest.main()
