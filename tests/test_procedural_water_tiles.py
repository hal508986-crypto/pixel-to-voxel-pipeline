"""水辺タイル v2（scripts/procedural_water_tiles.py）の契約。評価基準は docs/research/water-tiles-v2/README.md。

- 水域の形と高さが初期版・EnvFX シェーダーの距離場と同じ（ON で岸と泡がずれない）
- 回転違いを yaw どおりに置くと、陸は草原 v2 と同じ（草原タイルと 1 vox 単位でつながる）
- マス境界で岸の高さ・水域・川の焼き込み色がそろう
- 焼き込みの水面の平均色がシェーダーの遠景平均に近い、深水タイルを並べても継ぎ目が出ない
- 飾りは外周 2 vox に置かない、浮いたボクセルがない、決定的、三角形の目安
"""
import unittest

import numpy as np

from scripts import procedural_water_tiles as W
from scripts import water_motion_preview as M
from scripts import build_srpg_water_v2 as B
from scripts.procedural_grass_tiles import DECOR_MAX, TILE_BUILDERS as GRASS_BUILDERS

T, S = W.T, W.S
NAME = {v: k for k, v in W.C.items()}
PAL = {i + 1: c for i, c in enumerate(W.PALETTE)}
DECOR = {"reed_dk", "reed_mid", "reed_tip", "cattail", "lily_dk", "lily_mid", "lily_hi", "moss"}


def connected_to_ground(g):
    """6 近傍で z=0 から辿れる占有ボクセル（タイルの外へは回り込まない）。"""
    occ = g > 0
    seen = np.zeros_like(occ)
    seen[:, :, 0] = occ[:, :, 0]
    while True:
        grow = seen.copy()
        for ax in range(3):
            pad = [(0, 0)] * 3
            pad[ax] = (1, 1)
            p = np.pad(seen, pad)
            sl_lo = [slice(None)] * 3
            sl_hi = [slice(None)] * 3
            sl_lo[ax] = slice(0, -2)
            sl_hi[ax] = slice(2, None)
            grow |= (p[tuple(sl_lo)] | p[tuple(sl_hi)]) & occ
        if (grow == seen).all():
            return seen
        seen = grow


def local_p():
    X, Y = W._xy()
    return np.stack([(X + 0.5) / T - 0.5, 0.5 - (Y + 0.5) / T], axis=-1)


HIGHLAND = ("tile_plateau_", "cliff_", "river_h1_", "river_waterfall_", "river_mouth_")
CROSS = tuple(f"river_{c}_" for c in W.CROSSINGS)     # 橋・浅瀬は tests/test_cover_props.py


class WaterTilesTest(unittest.TestCase):
    """湖・湖岸・川（低い土地）の 48 枚。高台・崖・滝・河口は tests/test_highland_water_tiles.py、
    坂・高い崖・段違いの崖・下埋めは tests/test_levels_ramps.py、橋・浅瀬は tests/test_cover_props.py。"""

    @classmethod
    def setUpClass(cls):
        cls.builders = {k: f for k, f in W.tile_builders().items()
                        if not k.startswith(HIGHLAND + ("ramp_", W.FILL_ASSET) + CROSS)}
        cls.tiles = {k: fn() for k, fn in cls.builders.items()}
        cls.grass = GRASS_BUILDERS["tile_grass_plain_v2"]({n: W.C[n] for n in W.GRASS_V2_COLORS})

    # --- 水域・高さ -------------------------------------------------------
    def test_masks_match_the_original_builders(self):
        try:
            old, _ = B.old_tiles()
        except Exception as e:  # numpy 以外の依存が無い環境
            self.skipTest(f"initial builders are not importable here: {e}")
        lake_water = {W.C[n] for n in W.LAKE_WATER}
        for kind in W.SHORE_SDF:
            o = old[f"lake_water_shore_{kind}"][:, :, W.LAKE_Z].astype(int) - B.LAKE_OFFSET
            orig = (o >= 15) & (o <= 20)          # LAKE_PALETTE の water_deep..water_foam
            self.assertTrue((orig == W.shore_mask(kind)).all(), kind)
            for r in W.ROTATIONS:
                g = self.tiles[f"lake_water_shore_{kind}_v2_r{r}"]
                self.assertTrue((np.isin(g[:, :, W.LAKE_Z], list(lake_water)) == orig).all(), (kind, r))
        river_water = set(W.water_slots("wat_"))
        old_river = {41, 42, 43, 44, 45}
        for kind in W.RIVER_EDGES:
            o = old[f"river_{kind}"]
            orig = np.isin(o[:, :, W.RIVER_Z], list(old_river)) & (o[:, :, W.RIVER_Z + 1] == 0)
            self.assertTrue((orig == W.river_mask(kind)).all(), kind)
            for r in W.ROTATIONS:
                g = self.tiles[f"river_{kind}_v2_r{r}"]
                self.assertTrue((np.isin(g[:, :, W.RIVER_Z], list(river_water)) == orig).all(), (kind, r))

    def test_shore_distance_is_the_shader_lake_bank(self):
        p = local_p()
        for kind, sid in (("straight", 7), ("inner", 8)):
            d = W.shore_distance(kind)
            bank = M.lake_bank(sid, p)
            inner = (p[..., 0] < 0.375) & (p[..., 1] < 0.375)   # 内角の開口ブレンド域の外
            np.testing.assert_allclose(bank[inner] * T, -d[inner], atol=1e-9)
            self.assertTrue(((bank > 0) == W.shore_mask(kind)).all(), kind)

    def test_river_channel_and_foam_line_match_the_shader_field(self):
        p = local_p()
        for kind in W.RIVER_EDGES:
            sid = M.SHAPE_INDEX[f"river_{kind}"]
            bank = np.array([[M.river_field(sid, tuple(p[x, y]))[1] for y in range(T)] for x in range(T)])
            mask = W.river_mask(kind)
            self.assertLessEqual(int(((bank > 0) != mask).sum()), 2, kind)
            shader_line = (bank < 1 / 24) & mask
            baked_line = (-W.river_sd(W.RIVER_EDGES[kind]) * 12 < 1) & mask
            self.assertLessEqual(int((shader_line != baked_line).sum()), 2, kind)
            surf = W.river_surface(kind)
            self.assertTrue(np.isin(surf[baked_line], [W.C["wat_foam"], W.C["wat_light"]]).all(), kind)

    def test_water_heights_and_nothing_floats(self):
        for k, g in self.tiles.items():
            self.assertEqual(g.shape[:2], (T, T), k)
            self.assertLessEqual(g.shape[2], W.HEIGHT, k)
            self.assertTrue((connected_to_ground(g) == (g > 0)).all(), k)
            lake = k.startswith("lake_")
            z = W.LAKE_Z if lake else W.RIVER_Z
            slots = W.water_slots("water_" if lake else "wat_")
            water = np.isin(g[:, :, z], slots)
            self.assertTrue(water.any(), k)
            # 水面より上の水色はない（水面は 1 枚）
            self.assertFalse(np.isin(g[:, :, z + 1:], slots).any(), k)
            # 水面の上に乗るのは飾り・岩だけ
            above = {NAME[int(v)] for v in np.unique(g[:, :, z + 1:][water]) if v}
            self.assertTrue(above <= DECOR | {"stone_dk", "stone_mid", "stone_hi", "flower_pnk", "flower_wht",
                                              "flower_yel", "flower_pnk_dk", "flower_wht_sh"}, (k, above))

    # --- 草原 v2 とのつながり --------------------------------------------
    def test_land_is_grass_v2_when_placed_with_its_yaw(self):
        far_from_water = {}
        for kind in W.SHORE_SDF:
            far_from_water[f"lake_water_shore_{kind}"] = W.shore_distance(kind) > 6.5   # 浜の最大幅
        for kind in W.RIVER_EDGES:
            far_from_water[f"river_{kind}"] = W.river_sd(W.RIVER_EDGES[kind]) * 12 > 4.5   # 土手の最大幅
        h = self.grass.shape[2]
        for stem, far in far_from_water.items():
            for r in W.ROTATIONS:
                world = np.rot90(self.tiles[f"{stem}_v2_r{r}"], r // 90, axes=(0, 1))
                far_w = np.rot90(far, r // 90, axes=(0, 1))
                self.assertTrue(far_w.any(), stem)
                self.assertTrue((world[far_w][:, :h] == self.grass[far_w]).all(), (stem, r))
                self.assertFalse(world[far_w][:, h:].any(), (stem, r))

    def test_rotation_variants_share_the_water_and_bank(self):
        for stem in [f"lake_water_shore_{k}" for k in W.SHORE_SDF] + [f"river_{k}" for k in W.RIVER_EDGES]:
            base = self.tiles[f"{stem}_v2_r0"]
            lake = stem.startswith("lake_")
            z = W.LAKE_Z if lake else W.RIVER_Z
            for r in W.ROTATIONS[1:]:
                g = self.tiles[f"{stem}_v2_r{r}"]
                self.assertTrue((B.top_surface(g[:, :, :S])[1] == B.top_surface(base[:, :, :S])[1]).all(), (stem, r))
                if not lake:   # 川面の焼き込みは回転に依らない（ローカルの流れ）
                    self.assertTrue((g[:, :, z] == base[:, :, z])[W.river_mask(stem[6:])].all(), (stem, r))

    def test_map_seams_line_up(self):
        layout = B.map_layout()
        field = B.assemble(layout, B._new_tile)
        _, top = B.top_surface(field[:, :, :S])
        col, _ = B.top_surface(field[:, :, :S])
        lake_water = np.isin(field[:, :, W.LAKE_Z], W.water_slots("water_")) & (top == W.LAKE_Z)
        river_water = np.isin(field[:, :, W.RIVER_Z], W.water_slots("wat_")) & (top == W.RIVER_Z)
        for axis in (0, 1):
            for b in range(T, field.shape[axis], T):
                a_sl = [slice(None)] * 2
                b_sl = [slice(None)] * 2
                a_sl[axis], b_sl[axis] = b - 1, b
                da = top[tuple(a_sl)] - top[tuple(b_sl)]
                self.assertLessEqual(int(np.abs(da).max()), 1, (axis, b))
                for water in (lake_water, river_water):
                    self.assertTrue((water[tuple(a_sl)] == water[tuple(b_sl)]).all(), (axis, b))
                rw = river_water[tuple(a_sl)] & river_water[tuple(b_sl)]
                self.assertTrue((col[tuple(a_sl)][rw] == col[tuple(b_sl)][rw]).all(), (axis, b))

    def test_map_seams_are_softer_than_the_initial_tiles(self):
        try:
            old, old_pal = B.old_tiles()
        except Exception as e:
            self.skipTest(f"initial builders are not importable here: {e}")
        layout = B.map_layout()
        new = B.seam_ratio(B.assemble(layout, B._new_tile), PAL)
        initial = B.seam_ratio(B.assemble(layout, lambda key, k: B._old_tile(key, old)), old_pal)
        self.assertLess(new, 1.0)
        self.assertLess(new, initial)

    # --- 焼き込みの水面 ---------------------------------------------------
    def test_baked_water_means_follow_the_shader_means(self):
        for k in ("lake_water_deep_v2_r0", "lake_water_lily_v2_r0", "lake_water_reeds_v2_r0"):
            m = B.tile_metrics(self.tiles[k], PAL, True)
            self.assertLessEqual(m["water_mean_dE_to_shader_mean"], 4.0, (k, m))
        for kind in ("straight", "corner", "t_junction", "cross"):
            m = B.tile_metrics(self.tiles[f"river_{kind}_v2_r0"], PAL, False)
            self.assertLessEqual(m["water_mean_dE_to_shader_mean"], 6.0, (kind, m))
        surf = W.lake_surface_world()
        shares = [np.mean(surf == W.C[n]) for n in W.LAKE_WATER[:5]]
        np.testing.assert_allclose(shares, W.LAKE_SHARES, atol=0.005)

    def test_deep_lake_tiles_without_seams(self):
        self.assertLessEqual(B._self_seam(self.tiles["lake_water_deep_v2_r0"], PAL, W.LAKE_Z), 1.0)
        # 24 周期: 右端の次は左端
        self.assertTrue((W.pnoise(np.arange(48), 0, 8, 3, 1)[:24] == W.pnoise(np.arange(48), 0, 8, 3, 1)[24:]).all())

    # --- 飾り・その他 -----------------------------------------------------
    def test_decor_stays_off_the_tile_ring(self):
        e = W.edge_distance()
        ring = e < W.EDGE_KEEP
        decor = [W.C[n] for n in DECOR]
        for k, g in self.tiles.items():
            self.assertFalse(np.isin(g[ring], decor).any(), k)

    def test_lily_and_reed_tiles_are_rich(self):
        lily = self.tiles["lake_water_lily_v2_r0"]
        reeds = self.tiles["lake_water_reeds_v2_r0"]
        self.assertGreaterEqual(int(np.isin(lily, [W.C[n] for n in ("lily_dk", "lily_mid", "lily_hi")]).sum()), 60)
        self.assertTrue(np.isin(lily, [W.C["flower_pnk"], W.C["flower_wht"]]).any())
        self.assertGreaterEqual(int((reeds[:, :, W.LAKE_Z + 1:] == W.C["cattail"]).sum()), 3)
        self.assertGreaterEqual(int(reeds.shape[2] - 1 - np.argmax((reeds > 0)[:, :, ::-1].any(axis=(0, 1)))), 15)

    def test_deterministic(self):
        for k, fn in self.builders.items():
            self.assertTrue((fn() == self.tiles[k]).all(), k)

    def test_triangle_budget(self):
        for k, g in self.tiles.items():
            self.assertLessEqual(W.estimate_greedy_triangles(g, by_color=True), 2600, k)

    def test_water_colors_are_the_shader_ramps(self):
        lake = [W.WATER_V2_COLORS[n] for n in M.LAKE_RAMP]
        river = [W.WATER_V2_COLORS[n] for n in M.RIVER_RAMP]
        self.assertEqual(lake, [(32, 106, 146), (44, 134, 168), (58, 158, 178), (156, 222, 232)])
        self.assertEqual(river, [(24, 72, 122), (38, 114, 168), (74, 164, 212), (194, 236, 248)])
        self.assertEqual(W.WATER_V2_COLORS["water_foam"], (206, 240, 246))
        non_water = [n for n in W.WATER_V2_COLORS if not n.startswith(("water_", "wat_"))]
        self.assertFalse(any("water" in n for n in non_water))

    def test_envfx_shapes(self):
        self.assertEqual(W.water_shape_of("lake_water_lily_v2_r90"), "lake_water_deep")
        self.assertEqual(W.water_shape_of("lake_water_shore_inner_v2_r90"), "lake_water_shore_inner")
        self.assertIsNone(W.water_shape_of("lake_water_shore_outer_v2_r0"))
        self.assertIsNone(W.water_shape_of("lake_water_shore_saddle_v2_r270"))
        self.assertEqual(W.water_shape_of("river_t_junction_v2_r180"), "river_t_junction")
        self.assertEqual(len(self.builders), 3 * 4 + 4 * 4 + 5 * 4)

    def test_classify_water_faces(self):
        g = self.tiles["river_straight_v2_r0"]
        # 上向きの面: 川面 (12, 5, 8) と岸の草 (1, 5, 11)、横向きの面: 川面のボクセルの側面
        centers = np.array([[12.5, 5.5, 9.0], [1.5, 5.5, 12.0], [12.0, 5.5, 8.5]])
        normals = np.array([[0, 0, 1], [0, 0, 1], [-1, 0, 0]], float)
        self.assertEqual(W.classify_water_faces(g, centers, normals, lake=False).tolist(), [1, 0, 0])


class WaterMotionReferenceTest(unittest.TestCase):
    def test_phase_snaps_like_set_water_surface(self):
        self.assertEqual(M.phase(0.0, True), 0.0)
        self.assertAlmostEqual(M.phase(6.25, True), 0.5)           # 湖: 0.5/0.04 = 12.5 秒周期
        self.assertAlmostEqual(M.phase(1.0, False), round(0.3 * 8192) / 8192)  # 川: 3.33 秒周期
        self.assertEqual(M.phase(1.234567, False) * 8192 % 1, 0.0)

    def test_blend_keeps_the_endpoints(self):
        a, b = np.array([[0.2, 0.9]]), np.array([[0.7, 0.1]])
        np.testing.assert_allclose(M.water_blend(a, b, 0.0), a)
        np.testing.assert_allclose(M.water_blend(a, b, 1.0), b)

    def test_river_field_flows(self):
        flow, bank = M.river_field(0, (0.0, 0.0))
        self.assertEqual(flow, (0.0, 1.0))                  # 直線は N → S（p.y は南が正）
        self.assertAlmostEqual(bank, 0.25)
        flow, _ = M.river_field(1, (0.4999, -0.0))          # 曲がりの東の開口は東へ
        self.assertGreater(flow[0], 0.99)

    def test_water_moves_in_the_reference(self):
        rows = [[("river:straight", 0), ("deep", 0)]]
        g = B.assemble_rows(rows)
        stats = M.motion_stats(g, rows, n=6, fps=8.0)
        self.assertGreater(stats["changed_per_frame_pct"], 1.0)


if __name__ == "__main__":
    unittest.main()
