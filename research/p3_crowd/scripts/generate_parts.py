#!/usr/bin/env python3
"""P2 モジュラーアセット24種（既存12種改善＋新規12種）のコード駆動ジェネレーター。"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import List

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from core.asset_io import PARTS_DIR, save_part_asset
from core.base_ref import get_bone_id_map, get_socket_map, load_base_ref
from core.sculpt_lib import (
    build_back_part,
    build_face_part,
    build_feet_part,
    build_hair_part,
    build_headwear_part,
    build_lower_part,
    build_upper_part,
)


def generate_all_parts(out_parts_dir: Path = PARTS_DIR, repo_root: Path | None = None) -> List[dict]:
    ref = load_base_ref(repo_root)
    bone_id_map = get_bone_id_map(repo_root)
    socket_map = get_socket_map(repo_root)

    body_parts, _ = ref.build_body_voxels()
    arm_parts_l, _ = ref.build_arm_local_voxels("L")
    arm_parts_r, _ = ref.build_arm_local_voxels("R")
    body_shape = ref.SHAPE
    arm_shape = next(iter(arm_parts_l.values())).shape

    builders = [
        # Face (4): 既存2改善 + 新規2
        ("face", build_face_part("face_standard", body_parts, bone_id_map, body_shape, arm_shape)),
        ("face", build_face_part("face_sharp", body_parts, bone_id_map, body_shape, arm_shape)),
        ("face", build_face_part("face_gentle", body_parts, bone_id_map, body_shape, arm_shape)),
        ("face", build_face_part("face_calm", body_parts, bone_id_map, body_shape, arm_shape)),
        # Hair (6): 既存2改善 + 新規4
        ("hair", build_hair_part("hair_short", body_parts, bone_id_map, body_shape, arm_shape)),
        ("hair", build_hair_part("hair_medium", body_parts, bone_id_map, body_shape, arm_shape)),
        ("hair", build_hair_part("hair_bob", body_parts, bone_id_map, body_shape, arm_shape)),
        ("hair", build_hair_part("hair_center_part", body_parts, bone_id_map, body_shape, arm_shape)),
        ("hair", build_hair_part("hair_wavy_short", body_parts, bone_id_map, body_shape, arm_shape)),
        ("hair", build_hair_part("hair_low_tie", body_parts, bone_id_map, body_shape, arm_shape)),
        # Upper (5): 既存2改善 + 新規3
        ("upper", build_upper_part("upper_tunic", body_parts, arm_parts_l, arm_parts_r, bone_id_map, body_shape, arm_shape)),
        ("upper", build_upper_part("upper_cuirass", body_parts, arm_parts_l, arm_parts_r, bone_id_map, body_shape, arm_shape)),
        ("upper", build_upper_part("upper_villager_shirt", body_parts, arm_parts_l, arm_parts_r, bone_id_map, body_shape, arm_shape)),
        ("upper", build_upper_part("upper_merchant_vest", body_parts, arm_parts_l, arm_parts_r, bone_id_map, body_shape, arm_shape)),
        ("upper", build_upper_part("upper_artisan_apron", body_parts, arm_parts_l, arm_parts_r, bone_id_map, body_shape, arm_shape)),
        # Lower (3): 既存2改善 + 新規1
        ("lower", build_lower_part("lower_trousers", body_parts, bone_id_map, body_shape, arm_shape)),
        ("lower", build_lower_part("lower_shorts", body_parts, bone_id_map, body_shape, arm_shape)),
        ("lower", build_lower_part("lower_work_pants", body_parts, bone_id_map, body_shape, arm_shape)),
        # Feet (3): 既存2改善 + 新規1
        ("feet", build_feet_part("feet_shoes", body_parts, bone_id_map, body_shape, arm_shape)),
        ("feet", build_feet_part("feet_boots", body_parts, bone_id_map, body_shape, arm_shape)),
        ("feet", build_feet_part("feet_villager_shoes", body_parts, bone_id_map, body_shape, arm_shape)),
        # Headwear (2): 既存1改善 + 新規1
        ("headwear", build_headwear_part("headwear_circlet", body_parts, bone_id_map, body_shape, arm_shape)),
        ("headwear", build_headwear_part("headwear_cloth_cap", body_parts, bone_id_map, body_shape, arm_shape)),
        # Back (1): 既存1改善
        ("back", build_back_part("back_pack", body_parts, bone_id_map, socket_map, body_shape, arm_shape)),
    ]

    summary = []
    for slot_dir_name, (meta, vdata) in builders:
        meta_path, npz_path = save_part_asset(out_parts_dir / slot_dir_name, meta, vdata)
        summary.append({
            "asset_id": meta["asset_id"],
            "slot": meta["slot"],
            "compose_mode": meta["compose_mode"],
            "priority": meta["priority"],
            "voxels": vdata.voxel_count(),
            "hide_mask_voxels": vdata.hide_count(),
            "meta": str(meta_path),
            "npz_bytes": npz_path.stat().st_size,
        })
    return summary


def main() -> None:
    parser = argparse.ArgumentParser(description="P2 モジュラーアセット24種を生成する。")
    parser.add_argument("--out-dir", type=Path, default=PARTS_DIR, help="パーツ出力ルートディレクトリ")
    parser.add_argument("--repo-root", type=Path, default=None, help="元リポジトリのルート（任意）")
    args = parser.parse_args()
    summary = generate_all_parts(args.out_dir, args.repo_root)
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
