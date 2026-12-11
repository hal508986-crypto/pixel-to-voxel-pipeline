"""モジュラーアセット (.meta.json + .npz) の読み書き・スキーマ検証・カタログスキャン。"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List

import jsonschema
import numpy as np

PROJECT_ROOT = Path(__file__).resolve().parents[2]
SCHEMAS_DIR = PROJECT_ROOT / "schemas"
PARTS_DIR = PROJECT_ROOT / "parts"
if not PARTS_DIR.exists() and (PROJECT_ROOT / "fixtures" / "parts").exists():
    PARTS_DIR = PROJECT_ROOT / "fixtures" / "parts"


@dataclass
class PartVoxelData:
    """疎形式のモジュラーアセット形状データ（NPZ と 1:1 対応）。

    coords: (N, 3) int16  — 空間内ボクセル座標 (x, y, z)
    mat_id: (N,) uint8    — パレットカテゴリID (1..10)
    bias: (N,) float32    — 3D局所AOシェーディングバイアス
    fixed_pal: (N,) uint8 — 0 なら mat_id のAOランプ量子化、>0 なら直接パレット番号
    bone_id: (N,) uint8   — 所属ボーンID (0..15)
    space_id: (N,) uint8  — 0=body_world, 1=arm_local_L, 2=arm_local_R
    hide_coords: (M, 3) int16 — 非表示マスク座標
    hide_bone_id: (M,) uint8  — 非表示マスク対象ボーンID (255=任意ボーン)
    hide_space_id: (M,) uint8 — 非表示マスク空間ID
    """

    coords: np.ndarray
    mat_id: np.ndarray
    bias: np.ndarray
    fixed_pal: np.ndarray
    bone_id: np.ndarray
    space_id: np.ndarray
    hide_coords: np.ndarray = field(default_factory=lambda: np.zeros((0, 3), dtype=np.int16))
    hide_bone_id: np.ndarray = field(default_factory=lambda: np.zeros((0,), dtype=np.uint8))
    hide_space_id: np.ndarray = field(default_factory=lambda: np.zeros((0,), dtype=np.uint8))

    def voxel_count(self) -> int:
        return int(len(self.coords))

    def hide_count(self) -> int:
        return int(len(self.hide_coords))


def save_part_asset(part_dir: Path, meta: dict, vdata: PartVoxelData) -> tuple[Path, Path]:
    part_dir.mkdir(parents=True, exist_ok=True)
    asset_id = meta["asset_id"]
    npz_path = part_dir / meta["geometry_ref"]
    meta_path = part_dir / f"{asset_id}.meta.json"

    np.savez_compressed(
        npz_path,
        coords=np.asarray(vdata.coords, dtype=np.int16),
        mat_id=np.asarray(vdata.mat_id, dtype=np.uint8),
        bias=np.asarray(vdata.bias, dtype=np.float32),
        fixed_pal=np.asarray(vdata.fixed_pal, dtype=np.uint8),
        bone_id=np.asarray(vdata.bone_id, dtype=np.uint8),
        space_id=np.asarray(vdata.space_id, dtype=np.uint8),
        hide_coords=np.asarray(vdata.hide_coords, dtype=np.int16),
        hide_bone_id=np.asarray(vdata.hide_bone_id, dtype=np.uint8),
        hide_space_id=np.asarray(vdata.hide_space_id, dtype=np.uint8),
    )

    validate_json_schema(meta, "part_metadata.schema.json")
    meta_path.write_text(json.dumps(meta, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return meta_path, npz_path


def load_part_asset(meta_path: Path) -> tuple[dict, PartVoxelData]:
    meta = json.loads(meta_path.read_text(encoding="utf-8"))
    npz_path = meta_path.parent / meta["geometry_ref"]
    with np.load(npz_path) as d:
        vdata = PartVoxelData(
            coords=d["coords"].astype(np.int16),
            mat_id=d["mat_id"].astype(np.uint8),
            bias=d["bias"].astype(np.float32),
            fixed_pal=d["fixed_pal"].astype(np.uint8),
            bone_id=d["bone_id"].astype(np.uint8),
            space_id=d["space_id"].astype(np.uint8),
            hide_coords=d["hide_coords"].astype(np.int16),
            hide_bone_id=d["hide_bone_id"].astype(np.uint8),
            hide_space_id=d["hide_space_id"].astype(np.uint8),
        )
    return meta, vdata


def discover_parts(parts_dir: Path = PARTS_DIR) -> Dict[str, Path]:
    """parts/ 配下の全 *.meta.json をデータ駆動で自動検出する（コード分岐不要）。"""
    registry: Dict[str, Path] = {}
    for meta_path in sorted(parts_dir.rglob("*.meta.json")):
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
        aid = meta["asset_id"]
        if aid in registry:
            raise ValueError(f"重複した asset_id が検出されました: {aid} ({meta_path})")
        registry[aid] = meta_path
    return registry


def validate_json_schema(instance: dict, schema_filename: str) -> None:
    schema_path = SCHEMAS_DIR / schema_filename
    schema = json.loads(schema_path.read_text(encoding="utf-8"))
    jsonschema.validate(instance=instance, schema=schema)


def load_all_part_metadata(parts_dir: Path = PARTS_DIR) -> Dict[str, dict]:
    """ディレクトリ内の全パーツメタデータを asset_id -> dict で返す。"""
    reg = discover_parts(parts_dir)
    out: Dict[str, dict] = {}
    for aid, mpath in reg.items():
        out[aid] = json.loads(mpath.read_text(encoding="utf-8"))
    return out


def validate_part_selection(part_metas: list[dict]) -> list[str]:
    """パーツメタデータ群のスロット重複・非互換スロット・非互換アセットを検査し、エラー文リストを返す。"""
    errors: list[str] = []
    seen_slots: Dict[str, str] = {}
    asset_ids = {m["asset_id"] for m in part_metas}
    slots = {m["slot"] for m in part_metas}
    for m in part_metas:
        aid = m["asset_id"]
        slot = m["slot"]
        if slot in seen_slots:
            errors.append(f"スロット重複 ({slot}): {seen_slots[slot]} vs {aid}")
        seen_slots[slot] = aid
        c = m.get("conflicts", {})
        for bad_slot in c.get("incompatible_slots", []):
            if bad_slot in slots:
                errors.append(f"非互換スロット: {aid} は {bad_slot} と同時装着不可")
        for bad_aid in c.get("incompatible_assets", []):
            if bad_aid in asset_ids:
                errors.append(f"非互換アセット: {aid} は {bad_aid} と同時装着不可")
    return errors
