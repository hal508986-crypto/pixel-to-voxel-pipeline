#!/usr/bin/env python3
"""36件のPython合成結果を空間配列単位の正規化ハッシュへ出力する。"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np

from compose_character import compose_character
from core.asset_io import PARTS_DIR

ROOT = Path(__file__).resolve().parents[1]
GOLDEN_PATH = ROOT / "tests" / "golden_vectors" / "composition_golden.json"
SPACE_NAMES = {0: "body_world", 1: "arm_local_L", 2: "arm_local_R"}
BYTE_FIELDS = ("owner", "mat", "fixed_pal", "pal_out")


def fnv1a64(data: bytes) -> str:
    value = 0xCBF29CE484222325
    for byte in data:
        value ^= byte
        value = (value * 0x100000001B3) & 0xFFFFFFFFFFFFFFFF
    return f"{value:016x}"


def field_hash(name: str, array: np.ndarray, shape: tuple[int, ...]) -> str:
    header = name.encode("ascii") + b"\0" + np.asarray(shape, dtype="<i4").tobytes()
    if name == "bias_q1e6":
        values = np.rint(array.astype(np.float64) * 1_000_000.0).astype("<i4")
        payload = values.tobytes(order="C")
    else:
        payload = np.asarray(array, dtype=np.uint8).tobytes(order="C")
    return fnv1a64(header + payload)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--golden", type=Path, default=GOLDEN_PATH)
    parser.add_argument("--out", type=Path, default=ROOT / "tests" / "golden_vectors" / "composition_spatial_hashes.json")
    parser.add_argument("--parts", type=Path, default=PARTS_DIR)
    args = parser.parse_args()

    golden = json.loads(args.golden.read_text(encoding="utf-8"))
    cases = []
    for test_case in golden["cases"]:
        composed = compose_character(test_case["part_ids"], parts_dir=args.parts)
        spaces = {}
        for sp_id, name in SPACE_NAMES.items():
            arrays = composed.space_arrays[sp_id]
            shape = tuple(int(v) for v in arrays["owner"].shape)
            fields = {
                field: field_hash(field, arrays[field], shape)
                for field in BYTE_FIELDS
            }
            fields["bias_q1e6"] = field_hash("bias_q1e6", arrays["bias"], shape)
            spaces[name] = {
                "shape_xyz": list(shape),
                "occupied_voxels": int(np.count_nonzero(arrays["owner"])),
                "field_hashes_fnv1a64": fields,
            }
        cases.append({"label": test_case["label"], "spaces": spaces})

    output = {
        "schema_version": "1.0.0",
        "algorithm": "FNV-1a-64 over field name, little-endian x/y/z dimensions, and C-order field bytes",
        "bias_normalization": "round(float64(bias) * 1e6) to signed int32; equal bins imply pairwise absolute difference < 1e-6",
        "coordinate_order": "x,y,z; flattened as (x * size_y + y) * size_z + z",
        "cases": cases,
    }
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(output, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"cases": len(cases), "output": str(args.out), "parts": len(list(args.parts.rglob("*.meta.json")))}, ensure_ascii=False))


if __name__ == "__main__":
    main()
