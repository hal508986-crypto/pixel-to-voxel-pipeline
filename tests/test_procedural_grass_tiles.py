"""草原タイル v2（scripts/procedural_grass_tiles.py）の形・色・接続の契約。評価基準は docs/research/grass-tiles-v2/README.md。"""
import unittest

import numpy as np

from scripts.procedural_grass_tiles import (
    DECOR_MAX, ENVFX_GRASS_SHADES, GRASS_V2_COLORS, S, T, TILE_BUILDERS, WALK_RADIUS,
    build_grass_flowers_v2, build_grass_plain_v2, build_meadow_h1_v2, envfx_grass_palette,
    estimate_greedy_triangles, luminance, make_palette, periodic_noise,
)

PAL_INDEX, PAL_RGB = make_palette()
C = PAL_INDEX
NAME = {v: k for k, v in C.items()}


def names(values):
    return {NAME[int(v)] for v in np.unique(values) if v}


def connected_to_ground(g):
    """6近傍で z=0 から辿れる占有ボクセル。"""
    occ = g > 0
    seen = np.zeros_like(occ)
    seen[:, :, 0] = occ[:, :, 0]
    while True:
        grow = seen.copy()
        for ax in range(3):
            for d in (1, -1):
                grow |= np.roll(seen, d, axis=ax) & occ
        # roll は端で回り込むが、回り込み先も占有なら隣タイルでも繋がる（周期タイル）ので許容
        if (grow == seen).all():
            return seen
        seen = grow


def mean_run_length(top):
    runs, n = [], 1
    for row in top:
        n = 1
        for a, b in zip(row[:-1], row[1:]):
            if a == b:
                n += 1
            else:
                runs.append(n)
                n = 1
        runs.append(n)
    return float(np.mean(runs))


class GrassTilesTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tiles = {k: fn(C) for k, fn in TILE_BUILDERS.items()}

    def test_shape_ground_and_height(self):
        for k, g in self.tiles.items():
            self.assertEqual(g.shape[:2], (T, T), k)
            self.assertEqual(g.dtype, np.uint8)
            self.assertTrue((g[:, :, :S] > 0).all(), k)        # 歩行面まで空洞なし（天面 z=S = Y 0.0）
            self.assertLessEqual(g.shape[2], S + DECOR_MAX, k)  # 飾りは 2 vox（8 cm）まで

    def test_everything_is_grounded_and_connected(self):
        for k, g in self.tiles.items():
            self.assertTrue((connected_to_ground(g) == (g > 0)).all(), k)

    def test_walk_zone_stays_low(self):
        x, y = np.meshgrid(np.arange(T), np.arange(T), indexing="ij")
        zone = np.hypot(x + 0.5 - T / 2, y + 0.5 - T / 2) < WALK_RADIUS
        for k, g in self.tiles.items():
            above = g[:, :, S:] > 0
            self.assertEqual(int(above[zone][:, 1:].sum()), 0, k)    # 中央は 1 vox を超えない
            self.assertLessEqual(int(above[zone].sum()), 6, k)

    def test_has_relief_outside_walk_zone(self):
        for k, g in self.tiles.items():
            deco = (g[:, :, S:] > 0).sum()
            self.assertGreaterEqual(int(deco), 25, k)
            self.assertGreater(int((g[:, :, S + 1:] > 0).sum()), 3, k)   # 2 段の房がある

    def test_periodic_noise_wraps_every_tile(self):
        x, y = np.meshgrid(np.arange(48), np.arange(48), indexing="ij")
        for cell in (3, 6, 12):
            n = periodic_noise(x, y, cell, seed=5)
            self.assertTrue(np.allclose(n[:24, :24], n[24:, 24:]))
            self.assertTrue(np.allclose(n[:24], n[24:]))

    def test_no_dark_ring_on_tile_edges(self):
        ring = np.zeros((T, T), bool)
        ring[[0, -1], :] = ring[:, [0, -1]] = True
        for k, g in self.tiles.items():
            top = g[:, :, S - 1]
            lum = np.array([[luminance(PAL_RGB[v - 1]) for v in row] for row in top])
            self.assertLess(abs(lum[ring].mean() - lum[~ring].mean()) / lum[~ring].mean(), 0.08, k)

    def test_tones_are_clustered_not_salt_and_pepper(self):
        for k, g in self.tiles.items():
            top = g[:, :, S - 1]
            self.assertGreaterEqual(mean_run_length(top), 2.0, k)
            self.assertGreaterEqual(len(names(top) & set(ENVFX_GRASS_SHADES[k])), 4, k)

    def test_side_has_drip_strata_and_pebbles(self):
        for k, g in self.tiles.items():
            side = g[:, 0, :S]
            grass = np.isin(side, [C[n] for n in ENVFX_GRASS_SHADES[k]])
            depth = grass.sum(axis=1)
            self.assertGreaterEqual(len(set(depth.tolist())), 3, k)      # 垂れの長さが不揃い
            self.assertLessEqual(int(depth.max()), 5, k)                 # 天面 1 + 垂れ最大 4
            self.assertGreaterEqual(len(names(side) & {"dirt_deep", "dirt_dk", "dirt_mid", "dirt_hi"}), 3, k)
        stones = sum(int(np.isin(g[:, :, :S - 4], [C["stone_mid"], C["stone_hi"], C["stone_dk"]]).sum())
                     for g in self.tiles.values())
        self.assertGreater(stones, 0)

    def test_plain_variants_and_flowers_share_the_edge_band(self):
        p = self.tiles["tile_grass_plain_v2"]
        band = np.zeros((T, T), bool)
        band[:2, :] = band[-2:, :] = band[:, :2] = band[:, -2:] = True
        for k in (n for n in TILE_BUILDERS if n.startswith("tile_grass_") and n != "tile_grass_plain_v2"):
            f = self.tiles[k]
            self.assertTrue((p[band] == f[band]).all(), k)
            self.assertTrue((p[:, :, :S - 1] == f[:, :, :S - 1]).all(), k)   # 側面も同一
            self.assertGreater(int((p != f).sum()), 20, k)                    # 内側は別の模様

    def test_decorated_variants_keep_the_walk_zone_and_differ(self):
        """飾りのある変種: 飾りは外周 3 vox の内側だけ、草の上面は 9 割以上（風が流れる）、変種どうし内側が違う。"""
        base_of = {"tile_grass_clover_v2": "e", "tile_grass_pebbles_v2": "f", "tile_grass_bare_v2": "b",
                   "tile_grass_dry_v2": "c", "tile_grass_flowers_v2b": "d"}       # どの平地の上に飾りを足したか
        ids = list(base_of)
        self.assertTrue(set(ids) <= set(TILE_BUILDERS))
        rim = np.ones((T, T), bool)
        rim[3:-3, 3:-3] = False
        for k in ids:
            g, base = self.tiles[k], self.tiles[f"tile_grass_plain_v2{base_of[k]}"]
            self.assertFalse((g[rim] != base[rim]).any(), k)
            top = g[:, :, S - 1]
            self.assertGreater(np.isin(top, [C[n] for n in ENVFX_GRASS_SHADES[k]]).mean(), 0.9, k)
        inner = ~rim
        for i, a in enumerate(ids):
            for b in ids[i + 1:]:
                self.assertGreater(int((self.tiles[a][inner] != self.tiles[b][inner]).any(axis=-1).sum()), 60, (a, b))

    def test_flowers_tile(self):
        g = self.tiles["tile_grass_flowers_v2"]
        fl = names(g[:, :, S:]) & {"flower_yel", "flower_wht", "flower_pnk", "flower_blu"}
        self.assertGreaterEqual(len(fl), 3)
        petals = np.isin(g[:, :, S:], [C[n] for n in fl]).sum()
        self.assertGreaterEqual(int(petals), 14)

    def test_meadow_tile_is_its_own_biome(self):
        g = self.tiles["tile_meadow_h1_v2"]
        self.assertTrue({"straw_dk", "straw_hi"} & names(g[:, :, S:]))
        self.assertTrue({"stone_mid", "stone_hi"} & names(g[:, :, S - 1:]))
        self.assertFalse({"grass_mid", "grass_hi"} & names(g[:, :, S - 1]))

    def test_envfx_palette_ordered_present_and_grass_only(self):
        for k, g in self.tiles.items():
            pal = envfx_grass_palette(k)
            self.assertTrue(2 <= len(pal) <= 6)
            lum = [luminance(rgb) for rgb in pal]
            self.assertEqual(lum, sorted(lum), k)
            present = {tuple(PAL_RGB[v - 1]) for v in np.unique(g) if v}
            self.assertTrue({tuple(p) for p in pal} <= present, k)
            for n in ("flower_yel", "flower_wht", "dirt_mid", "straw_hi", "stone_mid"):
                self.assertNotIn(list(GRASS_V2_COLORS[n]), pal)

    def test_committed_sidecars_match_the_palette(self):
        import json
        from pathlib import Path
        from scripts.envfx_schema import validate_envfx_sidecar
        root = Path(__file__).resolve().parents[1]
        for k in TILE_BUILDERS:
            data = json.loads((root / "configs" / "envfx" / f"{k}.envfx.json").read_text(encoding="utf-8"))
            validate_envfx_sidecar(data)
            self.assertEqual(data["asset_id"], k)
            self.assertEqual(data["parameters"]["grass"]["palette"], envfx_grass_palette(k))

    def test_deterministic(self):
        for k, fn in TILE_BUILDERS.items():
            self.assertTrue((fn(C) == self.tiles[k]).all(), k)

    def test_triangle_budget(self):
        for k, g in self.tiles.items():
            self.assertLessEqual(estimate_greedy_triangles(g, by_color=False), 900, k)

    def test_shared_colors_match_the_original_terrain_palette(self):
        try:
            from scripts.srpg_terrain_builder import SRPG_PALETTE
        except Exception:  # pygltflib / Froxel が無い環境
            self.skipTest("srpg_terrain_builder is not importable here")
        for name, (_, rgb) in SRPG_PALETTE.items():
            if name in GRASS_V2_COLORS:
                self.assertEqual(tuple(GRASS_V2_COLORS[name]), rgb, name)


if __name__ == "__main__":
    unittest.main()
