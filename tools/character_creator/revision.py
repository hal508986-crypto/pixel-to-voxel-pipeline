"""M1仕様・形状・非表示マスク・生成コードを含む決定的asset revision。"""
from __future__ import annotations

import hashlib
import json
from typing import Any


def _canonical(value: Any) -> bytes:
    return json.dumps(_jsonable(value), sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False).encode("utf-8")


def _jsonable(value: Any) -> Any:
    if hasattr(value, "tolist"):
        return _jsonable(value.tolist())
    if isinstance(value, dict):
        return {str(key): _jsonable(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_jsonable(item) for item in value]
    if hasattr(value, "item"):
        return _jsonable(value.item())
    return value


def _normalized_geometry(geometry: dict[str, Any]) -> dict[str, list[Any]]:
    names = ("coords", "mat_id", "bias", "fixed_pal", "bone_id", "space_id")
    arrays = {name: list(geometry.get(name, [])) for name in names}
    lengths = {len(items) for items in arrays.values()}
    if len(lengths) > 1:
        raise ValueError("geometry arrays have different lengths")
    rows = list(zip(*(arrays[name] for name in names))) if lengths and next(iter(lengths)) else []
    rows.sort(key=lambda row: (int(row[5]), int(row[4]), *map(int, row[0]), int(row[1]), float(row[2]), int(row[3])))
    hidden_names = ("hide_coords", "hide_bone_id", "hide_space_id")
    hidden = {name: list(geometry.get(name, [])) for name in hidden_names}
    hidden_lengths = {len(items) for items in hidden.values()}
    if len(hidden_lengths) > 1:
        raise ValueError("hidden geometry arrays have different lengths")
    hidden_rows = list(zip(*(hidden[name] for name in hidden_names))) if hidden_lengths and next(iter(hidden_lengths)) else []
    hidden_rows.sort(key=lambda row: (int(row[2]), int(row[1]), *map(int, row[0])))
    return {
        "voxels": [list(row) for row in rows],
        "hidden_voxels": [list(row) for row in hidden_rows],
    }


def compute_asset_revision(
    spec: dict[str, Any],
    metadata: dict[str, Any],
    geometry: dict[str, Any],
    generator_code: bytes,
    common_generator_version: str,
) -> str:
    """表示名や整形差に依存せず、保存定義に影響する入力の変更を検出する。"""
    semantic_metadata = {
        key: metadata.get(key)
        for key in (
            "asset_id", "category", "slot", "compose_mode", "priority", "bones", "coordinate_spaces",
            "palette_categories", "palette_behavior", "space_mode", "attachment_socket", "conflicts",
            "compatible_with", "incompatible_with", "target_base_id", "target_base_revision",
        )
    }
    digest = hashlib.sha256()
    digest.update(b"M1-ASSET-REVISION-V2\0")
    for item in (_canonical(spec), _canonical(semantic_metadata), _canonical(_normalized_geometry(geometry))):
        digest.update(len(item).to_bytes(8, "little"))
        digest.update(item)
    digest.update(len(generator_code).to_bytes(8, "little"))
    digest.update(generator_code)
    digest.update(common_generator_version.encode("utf-8"))
    return "m1_" + digest.hexdigest()[:16]
