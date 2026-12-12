"""任意サイドカー `<stem>.destruct.json` + `<stem>.vgrid`。既存GLBは一切書き換えない。

生成時占有(.vox由来のグリッド)が正本。GLBとの外観一致(単位面集合)を作成時に検証し、
一致しなければ SidecarRejected。読込時はGLB/vgridのハッシュ・寸法・形式を検証し、
不一致なら呼び出し側は静的描画へフォールバックする。
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Optional, Sequence, Tuple

import numpy as np

from .faces import GridMapping, compare_face_sets, glb_face_set, occupancy_face_set
from .materials import MATERIALS_PATH, PROFILES_PATH, resolve_asset_materials
from .vgrid import VgridError, pack_vgrid, unpack_vgrid

SCHEMA_VERSION = "r13.destruct_sidecar.v1"
CHUNK_SIZE = 16


class SidecarRejected(RuntimeError):
    """サイドカーが契約不適合。呼び出し側は静的GLB経路へフォールバックする。"""


def _sha(path: Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def sidecar_paths(glb_path: Path) -> Tuple[Path, Path]:
    stem = Path(glb_path).with_suffix("")
    return stem.with_name(stem.name + ".destruct.json"), stem.with_suffix(".vgrid")


def find_sidecar(glb_path: Path) -> Optional[Path]:
    js, _ = sidecar_paths(glb_path)
    return js if js.exists() else None


def build_sidecar(asset_id: str, grid: np.ndarray, palette: Sequence[Tuple[int, int, int]],
                  palette_names: Sequence[str], glb_path: Path, vox_path: Path, tile_vox: int,
                  top_z_vox: float, out_dir: Optional[Path] = None) -> Path:
    glb_path = Path(glb_path)
    mapping = GridMapping.for_grid(grid, tile_vox, top_z_vox)
    diff = compare_face_sets(occupancy_face_set(grid, palette), glb_face_set(glb_path, mapping))
    if diff["missing"] or diff["extra"] or diff["color_mismatch"]:
        raise SidecarRejected(f"占有とGLBの外観が一致しない: {diff}")
    visual, material, flags = resolve_asset_materials(asset_id, grid, palette_names)
    js_path, vg_path = sidecar_paths(glb_path)
    if out_dir is not None:
        js_path, vg_path = Path(out_dir) / js_path.name, Path(out_dir) / vg_path.name
    vg_path.write_bytes(pack_vgrid(visual, material, flags))
    meta = {
        "schema_version": SCHEMA_VERSION,
        "asset_id": asset_id,
        "source": {
            "occupancy": "generator_vox_exact",
            "glb_file": glb_path.name, "glb_sha256": _sha(glb_path),
            "vox_file": Path(vox_path).name, "vox_sha256": _sha(vox_path),
        },
        "grid": {
            "dims": list(grid.shape), "tile_vox": tile_vox, "voxel_size_m": 1.0 / tile_vox,
            "top_z_vox": float(top_z_vox), "z_origin": mapping.z_origin,
            "axis_mapping": {"world_x": "(bx - Sx/2)/T", "world_z": "-(by - Sy/2)/T", "world_y": "(bz - z_origin)/T"},
        },
        "destruction_tier": "chunked_dense", "chunk_size": CHUNK_SIZE,
        "vgrid": {"file": vg_path.name, "sha256": _sha(vg_path), "order": "x_fastest", "encoding": "rle_u16_u8"},
        "palette": [list(map(int, c)) for c in palette],
        "materials_ref": {"file": MATERIALS_PATH.name, "sha256": _sha(MATERIALS_PATH)},
        "profiles_ref": {"file": PROFILES_PATH.name, "sha256": _sha(PROFILES_PATH)},
        "verification": {"status": "exact", **diff},
        "fallback": "static",
    }
    js_path.write_text(json.dumps(meta, indent=2, ensure_ascii=False), encoding="utf-8")
    return js_path


@dataclass
class Sidecar:
    meta: dict
    visual: np.ndarray
    material: np.ndarray
    flags: np.ndarray


def load_sidecar(json_path: Path, glb_path: Optional[Path] = None) -> Sidecar:
    json_path = Path(json_path)
    try:
        meta = json.loads(json_path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        raise SidecarRejected(f"サイドカーJSONを読めない: {e}")
    if meta.get("schema_version") != SCHEMA_VERSION:
        raise SidecarRejected(f"未対応schema_version {meta.get('schema_version')}")
    glb = Path(glb_path) if glb_path else json_path.with_name(meta["source"]["glb_file"])
    if not glb.exists() or _sha(glb) != meta["source"]["glb_sha256"]:
        raise SidecarRejected("GLBのSHA-256がサイドカーと不一致")
    vg = json_path.with_name(meta["vgrid"]["file"])
    if not vg.exists() or _sha(vg) != meta["vgrid"]["sha256"]:
        raise SidecarRejected("vgridのSHA-256が不一致または欠落")
    try:
        visual, material, flags = unpack_vgrid(vg.read_bytes())
    except VgridError as e:
        raise SidecarRejected(f"vgrid不正: {e}")
    if list(visual.shape) != meta["grid"]["dims"]:
        raise SidecarRejected("vgrid寸法とサイドカー寸法が不一致")
    return Sidecar(meta, visual, material, flags)
