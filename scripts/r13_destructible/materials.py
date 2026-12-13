"""物理材質表と、資産ごとの視覚ID→物理材質ID・アンカー割当（色からの自動推定はしない）。"""
from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path
from typing import List, Sequence, Tuple

import numpy as np

from .vgrid import FLAG_ANCHOR

CONFIGS = Path(__file__).resolve().parents[2] / "configs"
MATERIALS_PATH = CONFIGS / "destructible_materials_v1.json"
PROFILES_PATH = CONFIGS / "destructible_asset_profiles_v1.json"


@lru_cache(maxsize=None)
def _read(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def load_materials() -> List[dict]:
    return _read(MATERIALS_PATH)["materials"]


def material_ids_by_name() -> dict:
    return {m["name"]: m["id"] for m in load_materials()}


def resolve_asset_materials(asset_id: str, grid: np.ndarray, palette_names: Sequence[str]
                            ) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
    """(visual, material, flags) を返す。visual=生成時のパレット番号そのまま。"""
    prof = _read(PROFILES_PATH)
    ids = material_ids_by_name()
    asset = prof["assets"].get(asset_id, {})
    override = asset.get("material_override", {})
    by_name = prof["palette_material_by_name"]
    default = ids[prof["default_material"]]
    lut = np.zeros(256, dtype=np.uint8)
    for idx in range(1, 256):
        name = palette_names[idx - 1] if idx <= len(palette_names) else None
        mat = override.get(name) or override.get("all") or by_name.get(name)
        lut[idx] = ids[mat] if mat else default
    solid = grid > 0
    material = np.where(solid, lut[grid], 0).astype(np.uint8)
    flags = np.zeros(grid.shape, dtype=np.uint8)
    for a in asset.get("anchors", []):
        if a["kind"] != "z_plane":
            raise ValueError(f"未対応のアンカー種別 {a['kind']}")
        flags[:, :, a["z"]][solid[:, :, a["z"]]] |= FLAG_ANCHOR
    return grid.astype(np.uint8), material, flags
