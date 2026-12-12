#!/usr/bin/env python3
"""36件の既存合成ケースを現行のパレット規則で再計算して保存する。"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np

from compose_character import compose_character
from core.asset_io import PARTS_DIR

ROOT = Path(__file__).resolve().parents[1]
SOURCE_GOLDEN = ROOT / "tests" / "golden_vectors" / "composition_golden.json"


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--source", type=Path, default=SOURCE_GOLDEN)
    parser.add_argument("--out", type=Path, default=ROOT / "tests" / "golden_vectors" / "composition_golden_skin_flat.json")
    parser.add_argument("--parts", type=Path, default=PARTS_DIR)
    args = parser.parse_args()

    source = json.loads(args.source.read_text(encoding="utf-8"))
    cases = []
    for test_case in source["cases"]:
        composed = compose_character(test_case["part_ids"], parts_dir=args.parts)
        bone_grids = {
            **composed.body_bone_grids,
            **composed.arm_l_bone_grids,
            **composed.arm_r_bone_grids,
        }
        cases.append({
            "label": test_case["label"],
            "part_ids": test_case["part_ids"],
            "total_voxels": composed.overlap_stats["total_voxels"],
            "per_bone_voxels": {name: int(np.count_nonzero(grid)) for name, grid in bone_grids.items()},
            "per_bone_pal_sum": {name: int(np.sum(grid, dtype=np.int64)) for name, grid in bone_grids.items()},
        })

    output = {
        "schema_version": "1.1.0",
        "palette_policy": "Skin uses flat_palette_index from palette.json; fixed facial palette IDs and non-skin AO ramps are preserved.",
        "total_cases": len(cases),
        "cases": cases,
    }
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(output, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"cases": len(cases), "output": str(args.out), "parts": len(list(args.parts.rglob("*.meta.json")))}, ensure_ascii=False))


if __name__ == "__main__":
    main()
