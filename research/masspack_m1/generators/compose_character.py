#!/usr/bin/env python3
"""P1 データ駆動型モジュラーボクセルキャラクター合成エンジン。

共通素体 (`voxel_base3h_ref`) の不変データに対して、メタデータ (.meta.json) と
疎形状データ (.npz) のみに基づき Paint / Overlay / Replace / Attachment の 4 方式を
読み込み順序非依存かつ決定的に合成する。パーツIDによる条件分岐は一切持たない。
"""
from __future__ import annotations

import argparse
import json
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Mapping, Sequence, Tuple

import numpy as np

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from core.asset_io import PARTS_DIR, PartVoxelData, discover_parts, load_part_asset
from core.base_ref import (
    SPACE_ARM_LOCAL_L,
    SPACE_ARM_LOCAL_R,
    SPACE_BODY_WORLD,
    get_bone_id_map,
    get_bone_names,
    load_base_ref,
)
from core.palette import (
    MAT_SKIN,
    PAL_SEAM_DARK,
    compute_modular_palette_grid,
    load_palette_spec,
)


class EquipmentConflictError(ValueError):
    """装備スロット重複またはアセット間の競合違反。"""


@dataclass
class ComposedCharacter:
    """合成済みキャラクターのボーン別パレットグリッドと監査情報。"""

    body_bone_grids: Dict[str, np.ndarray]
    arm_l_bone_grids: Dict[str, np.ndarray]
    arm_r_bone_grids: Dict[str, np.ndarray]
    arm_l_origin: np.ndarray
    arm_r_origin: np.ndarray
    applied_parts: List[dict]
    overlap_stats: dict
    color_overrides: Dict[str, str] = field(default_factory=dict)
    base_mode: str = "skin"
    space_arrays: Dict[int, dict] = field(default_factory=dict)


def _validate_conflicts(loaded_parts: List[Tuple[dict, PartVoxelData]]) -> None:
    seen_slots: Dict[str, str] = {}
    selected_ids = {m["asset_id"] for m, _ in loaded_parts}
    selected_slots = {m["slot"] for m, _ in loaded_parts}

    for meta, _ in loaded_parts:
        aid = meta["asset_id"]
        slot = meta["slot"]
        if slot in seen_slots:
            raise EquipmentConflictError(
                f"同一スロット '{slot}' に複数アセットが指定されました: {seen_slots[slot]}, {aid}"
            )
        seen_slots[slot] = aid

        conflicts = meta.get("conflicts", {})
        for bad_slot in conflicts.get("incompatible_slots", []):
            if bad_slot in selected_slots:
                raise EquipmentConflictError(f"アセット '{aid}' はスロット '{bad_slot}' と競合します。")
        for bad_asset in conflicts.get("incompatible_assets", []):
            if bad_asset in selected_ids:
                raise EquipmentConflictError(f"アセット '{aid}' はアセット '{bad_asset}' と競合します。")


def _build_base_state(
    ref,
    bone_id_map: Dict[str, int],
    base_mode: str = "skin",
) -> Tuple[dict, np.ndarray, np.ndarray]:
    """正式素体から各空間の (owner, mat, bias, fixed_pal) 初期状態を生成する（元データは不変）。"""
    body_parts, _ = ref.build_body_voxels()
    arm_l_parts, arm_l_origin = ref.build_arm_local_voxels("L")
    arm_r_parts, arm_r_origin = ref.build_arm_local_voxels("R")

    def init_space(parts_dict: Dict[str, np.ndarray], shape: Tuple[int, int, int]) -> dict:
        owner = np.zeros(shape, dtype=np.uint8)
        mat = np.zeros(shape, dtype=np.uint8)
        bias = np.zeros(shape, dtype=np.float32)
        fixed_pal = np.zeros(shape, dtype=np.uint8)
        for bname, pgrid in parts_dict.items():
            occ = pgrid > 0
            bid = bone_id_map[bname]
            owner[occ] = bid
            if base_mode == "clay":
                # クレイ互換モード: 既存素体のパレット番号 (1..8) をそのまま固定保持
                fixed_pal[occ] = pgrid[occ]
            else:
                mat[occ] = MAT_SKIN
                # 既存の肘・手首シーム (palette index 8 = seam_d) は固定シーム色へマップ
                seam_mask = pgrid == 8
                if np.any(seam_mask):
                    fixed_pal[seam_mask] = PAL_SEAM_DARK
        return {"owner": owner, "mat": mat, "bias": bias, "fixed_pal": fixed_pal}

    arm_shape = next(iter(arm_l_parts.values())).shape
    spaces = {
        SPACE_BODY_WORLD: init_space(body_parts, ref.SHAPE),
        SPACE_ARM_LOCAL_L: init_space(arm_l_parts, arm_shape),
        SPACE_ARM_LOCAL_R: init_space(arm_r_parts, arm_shape),
    }
    return spaces, arm_l_origin, arm_r_origin


def compose_character(
    part_ids: Sequence[str],
    color_overrides: Mapping[str, str] | None = None,
    parts_dir: Path = PARTS_DIR,
    base_mode: str = "skin",
    repo_root: Path | None = None,
) -> ComposedCharacter:
    """指定されたパーツID群を正式素体へ決定的に合成する。"""
    registry = discover_parts(parts_dir)
    loaded: List[Tuple[dict, PartVoxelData]] = []
    for pid in part_ids:
        if not pid or pid == "none":
            continue
        if pid not in registry:
            raise KeyError(f"未登録のパーツIDです: {pid}")
        loaded.append(load_part_asset(registry[pid]))
    return compose_loaded_parts(loaded, color_overrides=color_overrides, base_mode=base_mode, repo_root=repo_root)


def compose_loaded_parts(
    loaded_parts: List[Tuple[dict, PartVoxelData]],
    color_overrides: Mapping[str, str] | None = None,
    base_mode: str = "skin",
    repo_root: Path | None = None,
) -> ComposedCharacter:
    """読み込み済み (meta, PartVoxelData) リストを正式素体へ決定的に合成する。"""
    ref = load_base_ref(repo_root)
    bone_names = get_bone_names(repo_root)
    bone_id_map = get_bone_id_map(repo_root)
    loaded = list(loaded_parts)

    _validate_conflicts(loaded)

    # 読み込み順序に依存しない決定的な合成順: (priority, slot, asset_id)
    loaded.sort(key=lambda item: (int(item[0]["priority"]), str(item[0]["slot"]), str(item[0]["asset_id"])))

    spaces, arm_l_origin, arm_r_origin = _build_base_state(ref, bone_id_map, base_mode=base_mode)

    overwritten_voxels = 0
    hidden_voxels = 0
    painted_voxels = 0
    paint_skipped_empty = 0

    for meta, vdata in loaded:
        mode = meta["compose_mode"]

        # 1) hide_mask の適用（覆われる素体内部面・下位レイヤーを非表示化）
        if vdata.hide_count() > 0:
            for i in range(vdata.hide_count()):
                sp = int(vdata.hide_space_id[i])
                x, y, z = int(vdata.hide_coords[i, 0]), int(vdata.hide_coords[i, 1]), int(vdata.hide_coords[i, 2])
                target_bid = int(vdata.hide_bone_id[i])
                st = spaces[sp]
                cur = int(st["owner"][x, y, z])
                if cur != 0 and (target_bid == 255 or cur == target_bid):
                    st["owner"][x, y, z] = 0
                    st["mat"][x, y, z] = 0
                    st["bias"][x, y, z] = 0.0
                    st["fixed_pal"][x, y, z] = 0
                    hidden_voxels += 1

        # 2) ボクセルの合成（Paint / Overlay / Replace / Attachment）
        if vdata.voxel_count() > 0:
            for sp_id in (SPACE_BODY_WORLD, SPACE_ARM_LOCAL_L, SPACE_ARM_LOCAL_R):
                idx_mask = vdata.space_id == sp_id
                if not np.any(idx_mask):
                    continue
                st = spaces[sp_id]
                coords = vdata.coords[idx_mask]
                xs, ys, zs = coords[:, 0], coords[:, 1], coords[:, 2]
                mats = vdata.mat_id[idx_mask]
                biases = vdata.bias[idx_mask]
                fpals = vdata.fixed_pal[idx_mask]
                bids = vdata.bone_id[idx_mask]

                if mode == "paint":
                    # Paint: 既存ボクセルが存在する位置のみ色/素材を変更（形状・ボーン不変）
                    exists = st["owner"][xs, ys, zs] > 0
                    painted_voxels += int(np.count_nonzero(exists))
                    paint_skipped_empty += int(np.count_nonzero(~exists))
                    ex_x, ex_y, ex_z = xs[exists], ys[exists], zs[exists]
                    st["mat"][ex_x, ex_y, ex_z] = mats[exists]
                    st["bias"][ex_x, ex_y, ex_z] = biases[exists]
                    st["fixed_pal"][ex_x, ex_y, ex_z] = fpals[exists]
                else:
                    # Overlay / Replace / Attachment: 優先順位に従い上書き配置（重複=0保証）
                    overwritten_voxels += int(np.count_nonzero(st["owner"][xs, ys, zs] > 0))
                    st["owner"][xs, ys, zs] = bids
                    st["mat"][xs, ys, zs] = mats
                    st["bias"][xs, ys, zs] = biases
                    st["fixed_pal"][xs, ys, zs] = fpals

    # 3) 3D局所AO + パレット番号量子化（各空間ごと）
    pal_spec = load_palette_spec()
    pal_grids: Dict[int, np.ndarray] = {}
    for sp_id, st in spaces.items():
        if base_mode == "clay" and len(loaded) == 0:
            # 素体のみ・クレイモード時は元素体のパレット番号を完全そのまま保持
            pal_grids[sp_id] = st["fixed_pal"].copy()
        else:
            pal_grids[sp_id] = compute_modular_palette_grid(
                st["mat"], st["bias"], st["fixed_pal"], spec=pal_spec
            )

    # 4) ボーン別グリッドへ厳密分離（ボーン跨ぎ三角形 = 0 を構造的に保証）
    def split_by_bone(sp_id: int, names: Sequence[str]) -> Dict[str, np.ndarray]:
        owner = spaces[sp_id]["owner"]
        pgrid = pal_grids[sp_id]
        out: Dict[str, np.ndarray] = {}
        for bname in names:
            bid = bone_id_map[bname]
            out[bname] = np.where(owner == bid, pgrid, 0).astype(np.uint8)
        return out

    body_bone_grids = split_by_bone(SPACE_BODY_WORLD, ref.BODY_PART_NAMES)
    arm_l_bone_grids = split_by_bone(SPACE_ARM_LOCAL_L, ("UpperArm_L", "Forearm_L", "Hand_L"))
    arm_r_bone_grids = split_by_bone(SPACE_ARM_LOCAL_R, ("UpperArm_R", "Forearm_R", "Hand_R"))

    return ComposedCharacter(
        body_bone_grids=body_bone_grids,
        arm_l_bone_grids=arm_l_bone_grids,
        arm_r_bone_grids=arm_r_bone_grids,
        arm_l_origin=arm_l_origin,
        arm_r_origin=arm_r_origin,
        applied_parts=[m for m, _ in loaded],
        overlap_stats={
            "hidden_voxels": hidden_voxels,
            "overwritten_voxels": overwritten_voxels,
            "painted_voxels": painted_voxels,
            "paint_skipped_empty": paint_skipped_empty,
            "total_voxels": int(
                sum(np.count_nonzero(g) for g in body_bone_grids.values())
                + sum(np.count_nonzero(g) for g in arm_l_bone_grids.values())
                + sum(np.count_nonzero(g) for g in arm_r_bone_grids.values())
            ),
        },
        color_overrides=dict(color_overrides or {}),
        base_mode=base_mode,
        space_arrays={
            sp_id: {**space, "pal_out": pal_grids[sp_id]}
            for sp_id, space in spaces.items()
        },
    )


def main() -> None:
    parser = argparse.ArgumentParser(description="プリセットまたはパーツリストからキャラクターを合成して統計を表示する。")
    parser.add_argument("--preset", type=Path, default=None, help="プリセットJSONパス")
    parser.add_argument("--parts", nargs="*", default=[], help="パーツIDリスト")
    parser.add_argument("--base-mode", choices=["skin", "clay"], default="skin")
    args = parser.parse_args()

    part_ids: List[str] = list(args.parts)
    colors: Dict[str, str] = {}
    if args.preset is not None:
        preset = json.loads(args.preset.read_text(encoding="utf-8"))
        part_ids = [v for v in preset.get("parts", {}).values() if v]
        colors = preset.get("colors", {})

    comp = compose_character(part_ids, color_overrides=colors, base_mode=args.base_mode)
    print(json.dumps({
        "applied_parts": [m["asset_id"] for m in comp.applied_parts],
        "overlap_stats": comp.overlap_stats,
    }, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
