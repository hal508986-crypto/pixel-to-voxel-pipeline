"""片手剣アダプタ: 凍結済み v1 基準の `WeaponSpec` / `build_sword_voxels` を読み取り専用で利用する。

Grip 原点・Blade_Axis・Edge_Direction の接続契約は生成器側が保証する。パレットは固定
（色は多様性の軸にしない）。標準・短剣・長剣のプリセットを内包する連続空間を探索する。
"""
from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from typing import Sequence

import numpy as np

from ..interfaces import GeneratorAdapter, GenerationError, ParamSpace, ParamSpec, VoxelAsset

_SRC = (Path(__file__).resolve().parents[4] / "docs" / "research" / "base3h-swordsman-1h" / "sources"
        / "generators" / "weapon_sword_1h.py")
_MOD = None


def _load():
    global _MOD
    if _MOD is None:
        spec = importlib.util.spec_from_file_location("r11_weapon_sword_1h", _SRC)
        mod = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = mod
        spec.loader.exec_module(mod)  # type: ignore[union-attr]
        _MOD = mod
    return _MOD


class Sword1HGenerator(GeneratorAdapter):
    generator_id = "sword1h_weaponspec"
    generator_version = "1.0.0"
    category = "weapon_sword_1h"

    def param_space(self) -> ParamSpace:
        return ParamSpace((
            ParamSpec("pommel_len", "discrete", 2, 5),
            ParamSpec("grip_back", "discrete", 5, 9),
            ParamSpec("grip_front", "discrete", 3, 5),
            ParamSpec("guard_len", "discrete", 2, 4),
            ParamSpec("guard_half_z", "discrete", 4, 11),
            ParamSpec("guard_half_x", "discrete", 1, 3),
            ParamSpec("blade_len", "continuous", 24.0, 72.0),
            ParamSpec("blade_half_x", "discrete", 1, 2),
            ParamSpec("blade_z_up", "discrete", 1, 4),
            ParamSpec("blade_z_down", "discrete", 2, 6),
            ParamSpec("tip_taper_len", "continuous", 6.0, 14.0),
        ))

    def generate(self, vector: Sequence[float], seed: int, asset_id: str = "") -> VoxelAsset:
        mod = _load()
        space = self.param_space()
        q = space.quantize(vector)
        p = space.decode(q)
        gx = max(p["guard_half_x"], p["blade_half_x"])          # 鍔は刀身より薄くしない
        gz = max(p["guard_half_z"], p["blade_z_up"], p["blade_z_down"])
        spec = mod.WeaponSpec(
            weapon_id=asset_id or "sword_qd", display_name="QD variant",
            pommel_len=p["pommel_len"], grip_back=p["grip_back"], grip_front=p["grip_front"],
            guard_len=p["guard_len"], guard_half_z=gz, guard_half_x=gx,
            blade_len=int(round(p["blade_len"])), blade_half_x=p["blade_half_x"],
            blade_z_up=p["blade_z_up"], blade_z_down=p["blade_z_down"],
            tip_taper_len=min(int(round(p["tip_taper_len"])), int(round(p["blade_len"])) - 4),
        )
        try:
            grid, origin, contract = mod.build_sword_voxels(spec)
        except Exception as exc:  # 生成器側の例外は失敗として記録される
            raise GenerationError(str(exc)) from exc
        top = max(mod.WEAPON_PALETTE_INDEX.values())
        palette = [(0, 0, 0)] * top
        for name, idx in mod.WEAPON_PALETTE_INDEX.items():
            palette[idx - 1] = tuple(mod.WEAPON_PALETTE[name])
        return VoxelAsset(
            asset_id=asset_id, category=self.category, grid=grid, palette=palette, vox_per_meter=70.0,
            seed=int(seed), genotype=q.tolist(), decoded_params=p, generator_id=self.generator_id,
            generator_version=self.generator_version,
            sockets={"Grip": (float(origin[0]), float(origin[1]), float(origin[2]))},
            metadata={"spec": spec.__dict__ if hasattr(spec, "__dict__") else {}, "contract": contract,
                      "export": {"kind": "sword_1h_standalone", "weapon_spec": _spec_dict(spec)}},
        )


def _spec_dict(spec) -> dict:
    return {k: getattr(spec, k) for k in (
        "weapon_id", "display_name", "pommel_len", "grip_back", "grip_front", "guard_len", "guard_half_z",
        "guard_half_x", "blade_len", "blade_half_x", "blade_z_up", "blade_z_down", "tip_taper_len")}


def default_profile():
    """片手剣: Grip ソケット近傍が実体であること（接地ではない）。既定プリセット3種で較正済み（tests 参照）。"""
    from ..quality import QualityProfile
    return QualityProfile(name="sword1h", ground_mode="socket", min_voxels=300, max_voxels=3000,
                          target_occupancy=0.20, occupancy_sigma=0.10, target_compactness=0.47,
                          target_front_sil=0.95, target_com_z=0.48, target_color_entropy=3.0)


def default_bd():
    """BD = 全長 × 最大幅（鍔幅）。ランダム500本の実測（r=0.04, 範囲 40–92 × 8–22）に基づき範囲を固定。

    symmetry_x は全個体で 1.0（左右対称）、protrusion_ratio は刀身厚2voxで二峰化するため BD に使わない。
    """
    return ("bbox_long", "bbox_h"), [(36.0, 96.0), (8.0, 24.0)]
