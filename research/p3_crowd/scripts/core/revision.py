"""P2.1 / P3 コンテンツベース・リビジョン管理モジュール。

ZIPコンテナのタイムスタンプやJSONキー順・改行差に依存せず、展開済み配列の
型・形状・正規化内容と正規化メタデータから8種の独立識別子を算出する。
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Dict

import numpy as np

from core.asset_io import PartVoxelData, discover_parts, load_part_asset
from core.base_ref import BASE_REVISION, BASELINE_DIR, PROJECT_ROOT
from core.deterministic_rng import GENERATOR_VERSION

BINARY_FORMAT_VERSION = "vxbin_v1.0"


def canonical_json_bytes(obj: object) -> bytes:
    """キー昇順・最小区切り・UTF-8正規化JSONバイト列。"""
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


def _hash_array_le(h: "hashlib._Hash", name: str, arr: np.ndarray) -> None:
    arr_le = np.ascontiguousarray(arr)
    if arr_le.dtype.byteorder == ">":
        arr_le = arr_le.byteswap().newbyteorder("<")
    h.update(f"{name}|{arr_le.dtype.str}|{arr_le.shape}|".encode("utf-8"))
    h.update(arr_le.tobytes())


def compute_part_content_hash(meta: dict, geom: PartVoxelData) -> str:
    """単一アセットの形状配列（全9フィールド）＋意味的メタデータのコンテンツハッシュ。"""
    h = hashlib.sha256()
    # 1. 意味的メタデータ（生成日時など非本質フィールドを除外しキー昇順化）
    semantic_meta = {
        "asset_id": meta.get("asset_id"),
        "slot": meta.get("slot"),
        "compose_mode": meta.get("compose_mode"),
        "priority": meta.get("priority"),
        "bones": sorted(meta.get("bones", [])),
        "coordinate_spaces": sorted(meta.get("coordinate_spaces", [])),
        "palette_categories": sorted(meta.get("palette_categories", [])),
        "conflicts": {
            "incompatible_assets": sorted(meta.get("conflicts", {}).get("incompatible_assets", [])),
            "incompatible_slots": sorted(meta.get("conflicts", {}).get("incompatible_slots", [])),
        },
        "target_base_id": meta.get("target_base_id"),
        "target_base_revision": meta.get("target_base_revision"),
    }
    h.update(b"META:")
    h.update(canonical_json_bytes(semantic_meta))

    # 2. ボクセル配列を (space_id, bone_id, x, y, z) で正規化ソートしてハッシュ化
    n = len(geom.coords)
    if n > 0:
        order = np.lexsort((
            geom.coords[:, 2],
            geom.coords[:, 1],
            geom.coords[:, 0],
            geom.bone_id,
            geom.space_id,
        ))
        _hash_array_le(h, "coords", geom.coords[order].astype(np.int16))
        _hash_array_le(h, "mat_id", geom.mat_id[order].astype(np.uint8))
        # -0.0 を +0.0 に正規化
        bias_norm = geom.bias[order].astype(np.float32)
        bias_norm = np.where(bias_norm == 0.0, np.float32(0.0), bias_norm)
        _hash_array_le(h, "bias", bias_norm)
        _hash_array_le(h, "fixed_pal", geom.fixed_pal[order].astype(np.uint8))
        _hash_array_le(h, "bone_id", geom.bone_id[order].astype(np.uint8))
        _hash_array_le(h, "space_id", geom.space_id[order].astype(np.uint8))
    else:
        h.update(b"VOXELS:EMPTY")

    # 3. 非表示マスク配列を (hide_space_id, hide_bone_id, x, y, z) で正規化ソートしてハッシュ化
    m = len(geom.hide_coords)
    if m > 0:
        horder = np.lexsort((
            geom.hide_coords[:, 2],
            geom.hide_coords[:, 1],
            geom.hide_coords[:, 0],
            geom.hide_bone_id,
            geom.hide_space_id,
        ))
        _hash_array_le(h, "hide_coords", geom.hide_coords[horder].astype(np.int16))
        _hash_array_le(h, "hide_bone_id", geom.hide_bone_id[horder].astype(np.uint8))
        _hash_array_le(h, "hide_space_id", geom.hide_space_id[horder].astype(np.uint8))
    else:
        h.update(b"HIDE:EMPTY")

    return h.hexdigest()[:16]


def compute_catalog_revision_content_based(parts_dir: Path) -> tuple[str, Dict[str, str]]:
    """全アセットのコンテンツハッシュを集約し、カタログrevisionとパーツ別ハッシュ辞書を返す。"""
    registry = discover_parts(parts_dir)
    per_part: Dict[str, str] = {}
    h = hashlib.sha256()
    for aid in sorted(registry.keys()):
        meta, geom = load_part_asset(registry[aid])
        ph = compute_part_content_hash(meta, geom)
        per_part[aid] = ph
        h.update(f"{aid}:{ph}\n".encode("utf-8"))
    return h.hexdigest()[:16], per_part


def compute_file_json_revision(path: Path) -> str:
    data = json.loads(path.read_text(encoding="utf-8"))
    return hashlib.sha256(canonical_json_bytes(data)).hexdigest()[:16]


def compute_all_revisions(project_root: Path = PROJECT_ROOT, parts_dir: Path | None = None) -> dict:
    """8種の独立リビジョン識別子を一括算出する。"""
    pdir = parts_dir or (project_root / "parts")
    cat_rev, per_part = compute_catalog_revision_content_based(pdir)
    skel_path = project_root / "baseline" / "voxel_base3h_ref_skeleton.json"
    if not skel_path.exists():
        skel_path = project_root / "configs" / "voxel_base3h_ref_skeleton.json"
    anim_path = project_root / "baseline" / "voxel_base3h_ref_animations.json"
    pal_path = project_root / "configs" / "palette.json"
    prof_path = project_root / "configs" / "npc_profiles.json"
    harm_path = project_root / "configs" / "color_harmonies.json"

    rules_hash = hashlib.sha256(
        canonical_json_bytes(json.loads(prof_path.read_text(encoding="utf-8")))
        + b"\n"
        + canonical_json_bytes(json.loads(harm_path.read_text(encoding="utf-8")))
    ).hexdigest()[:16]

    return {
        "base_revision": BASE_REVISION,
        "skeleton_revision": compute_file_json_revision(skel_path),
        "animation_revision": compute_file_json_revision(anim_path) if anim_path.exists() else "missing",
        "catalog_revision": cat_rev,
        "palette_revision": compute_file_json_revision(pal_path),
        "npc_rules_revision": rules_hash,
        "generator_version": GENERATOR_VERSION,
        "binary_format_version": BINARY_FORMAT_VERSION,
        "per_part_revisions": per_part,
    }
