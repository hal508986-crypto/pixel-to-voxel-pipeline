"""環境アダプタ: 広葉樹（procedural_tree）・樽・井戸（procedural_props）。

生成器本体の既定出力は不変（任意引数のみ追加、SHA固定テストあり）。パレットは港町の固定パレットで、
色は探索軸に含めない（形状だけが変わる）。いずれも 24 vox/tile・足元 z=0 接地。
"""
from __future__ import annotations

from typing import Dict, List, Sequence, Tuple

import numpy as np

from ..interfaces import GenerationError, GeneratorAdapter, ParamSpace, ParamSpec, VoxelAsset
from ..quality import QualityProfile

TILE = 24


def _palette():
    from scripts.srpg_harbor_town_art import INDEX, PALETTE
    return INDEX, [tuple(c) for c in PALETTE]


class BroadleafTreeGenerator(GeneratorAdapter):
    generator_id = "procedural_tree_broadleaf"
    generator_version = "1.0.0"
    category = "env_tree"

    def param_space(self) -> ParamSpace:
        return ParamSpace((
            ParamSpec("crown_rx", "continuous", 0.75, 1.30),     # 樹冠の横方向スケール
            ParamSpec("crown_rz", "continuous", 0.70, 1.25),     # 樹冠の縦方向スケール
            ParamSpec("lump_spread", "continuous", 0.4, 1.7),    # 葉塊の中心の散らばり
            ParamSpec("lump_jitter", "continuous", 0.0, 0.25),   # 葉塊ごとの位置ゆらぎ（個体seedで決定）
            ParamSpec("crown_lift", "continuous", -0.15, 0.12),  # 樹冠全体の上下
            ParamSpec("trunk_height", "continuous", 0.75, 1.20),
            ParamSpec("trunk_radius", "continuous", 0.08, 0.16),
            ParamSpec("bump_amp", "continuous", 0.15, 0.55),     # 葉の凹凸
        ))

    def generate(self, vector: Sequence[float], seed: int, asset_id: str = "") -> VoxelAsset:
        from scripts import procedural_tree as pt
        space = self.param_space()
        q = space.quantize(vector)
        p = space.decode(q)
        INDEX, PALETTE = _palette()
        colors = pt.TreeColors(*(INDEX[n] for n in ("leaf_d", "leaf", "leaf_lt", "leaf_h", "trunk_d", "trunk", "trunk_lt")))
        rng = np.random.default_rng(int(seed) & 0xFFFFFFFF)
        jit = rng.uniform(-1.0, 1.0, (len(pt.LUMPS), 3)) * p["lump_jitter"]
        lumps = []
        for (ox, oy, oz, rx, ry, rz), j in zip(pt.LUMPS, jit):
            lumps.append((ox * p["lump_spread"] + j[0], oy * p["lump_spread"] + j[1],
                          oz * p["crown_rz"] + p["crown_lift"] + j[2],
                          rx * p["crown_rx"], ry * p["crown_rx"], rz * p["crown_rz"]))
        try:
            grid = pt.build_broadleaf_tree(TILE, colors, int(seed) & 0x7FFFFFFF, lumps=lumps,
                                           trunk_height=p["trunk_height"], trunk_radius=p["trunk_radius"],
                                           bump_amp=p["bump_amp"])
        except Exception as exc:
            raise GenerationError(str(exc)) from exc
        return VoxelAsset(asset_id, self.category, grid, PALETTE, float(TILE), int(seed), q.tolist(), p,
                          self.generator_id, self.generator_version,
                          metadata={"export": {"kind": "static_tile", "tile_vox": TILE, "restore_pivot": True}})


class _PropBase(GeneratorAdapter):
    func_name = ""
    kw_specs: Tuple[ParamSpec, ...] = ()
    tile_vox = TILE

    def param_space(self) -> ParamSpace:
        return ParamSpace(self.kw_specs)

    def _kwargs(self, p: Dict) -> Dict:
        return p

    def generate(self, vector: Sequence[float], seed: int, asset_id: str = "") -> VoxelAsset:
        from scripts import procedural_props as pp
        space = self.param_space()
        q = space.quantize(vector)
        p = space.decode(q)
        INDEX, PALETTE = _palette()
        try:
            grid = getattr(pp, self.func_name)(INDEX, **self._kwargs(p))
        except Exception as exc:
            raise GenerationError(str(exc)) from exc
        return VoxelAsset(asset_id, self.category, grid, PALETTE, float(TILE), int(seed), q.tolist(), p,
                          self.generator_id, self.generator_version,
                          metadata={"export": {"kind": "static_tile", "tile_vox": TILE, "restore_pivot": False}})


class BarrelGenerator(_PropBase):
    generator_id, generator_version, category = "procedural_props_barrel", "1.0.0", "env_barrel"
    func_name = "barrel"
    kw_specs = (
        ParamSpec("height", "discrete", 12, 24),
        ParamSpec("base_radius", "continuous", 4.5, 7.5),
        ParamSpec("bulge", "continuous", 0.0, 3.2),
        ParamSpec("staves", "discrete", 6, 16),
        ParamSpec("band_low", "discrete", 2, 5),
        ParamSpec("band_high_from_top", "discrete", 2, 5),
    )

    def _kwargs(self, p):
        h = p["height"]
        bands = sorted({p["band_low"], max(p["band_low"] + 3, h - 1 - p["band_high_from_top"])})
        return dict(height=h, base_radius=p["base_radius"], bulge=p["bulge"], staves=2 * (p["staves"] // 2),
                    bands=tuple(bands))


class WellGenerator(_PropBase):
    generator_id, generator_version, category = "procedural_props_well", "1.0.0", "env_well"
    func_name = "well"
    kw_specs = (
        ParamSpec("ring_outer", "continuous", 12.5, 18.0),
        ParamSpec("ring_thickness", "continuous", 3.0, 6.0),
        ParamSpec("wall_h", "discrete", 8, 18),
        ParamSpec("post_top", "discrete", 34, 40),
        ParamSpec("roof_half", "continuous", 10.0, 16.0),
        ParamSpec("roof_taper", "continuous", 0.5, 1.0),   # 屋根の絞り（1.0=最上段で幅0）
    )

    def _kwargs(self, p):
        outer = p["ring_outer"]
        return dict(ring_outer=outer, ring_inner=max(5.0, outer - p["ring_thickness"]), wall_h=p["wall_h"],
                    post_x=max(8.0, outer - 2.0), post_top=p["post_top"], roof_half=p["roof_half"],
                    roof_step=p["roof_half"] * p["roof_taper"] / 9.0)


def tree_profile() -> QualityProfile:
    return QualityProfile(name="env_tree", ground_mode="z0", min_voxels=1500, max_voxels=40000,
                          min_largest_cc6_ratio=0.995, max_spike_noise_ratio=0.18, min_unique_colors=4,
                          target_occupancy=0.30, occupancy_sigma=0.12, target_compactness=0.30,
                          target_front_sil=0.55, target_com_z=0.62, target_color_entropy=2.3,
                          max_color_edge_ratio=0.75)


def barrel_profile() -> QualityProfile:
    return QualityProfile(name="env_barrel", ground_mode="z0", min_voxels=300, max_voxels=20000,
                          min_largest_cc6_ratio=0.995, max_spike_noise_ratio=0.15, min_unique_colors=2,
                          target_occupancy=0.55, occupancy_sigma=0.20, target_compactness=0.55,
                          target_front_sil=0.9, target_com_z=0.5, target_color_entropy=1.6,
                          max_color_edge_ratio=0.8)


def well_profile() -> QualityProfile:
    return QualityProfile(name="env_well", ground_mode="z0", min_voxels=1500, max_voxels=60000,
                          min_largest_cc6_ratio=0.99, max_spike_noise_ratio=0.2, min_unique_colors=4,
                          target_occupancy=0.18, occupancy_sigma=0.10, target_compactness=0.35,
                          target_front_sil=0.5, target_com_z=0.35, target_color_entropy=2.6,
                          max_color_edge_ratio=0.8)


# BD は生成器ごとにランダム150本の実測（p2–p98・BD間相関）で選び、範囲を固定する。
def tree_bd() -> Tuple[Tuple[str, ...], List[Tuple[float, float]]]:
    """樹高/幅 × 上面充填率（相関 -0.06）。"""
    return ("aspect_hw", "top_sil_ratio"), [(0.8, 2.4), (0.5, 0.9)]


def barrel_bd():
    """高さ/幅 × 正面充填率（相関 0.32）。top_sil は円の量子化でほぼ一定のため不採用。"""
    return ("aspect_hw", "front_sil_ratio"), [(0.7, 2.0), (0.8, 1.0)]


def well_bd():
    """幅 × 正面充填率。aspect_hw は bbox_w と相関 -0.89 のため不採用。"""
    return ("bbox_w", "front_sil_ratio"), [(28.0, 42.0), (0.5, 0.75)]
