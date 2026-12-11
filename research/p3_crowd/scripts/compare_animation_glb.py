#!/usr/bin/env python3
"""C++ FKスキン行列を正式GLBのチャンネルから独立再評価して比較する。"""
from __future__ import annotations

import argparse
import csv
import json
import math
import struct
from pathlib import Path

import numpy as np
from pygltflib import GLTF2

LOOP_CLIPS = {"Idle", "Walk", "Dash"}
COMPONENT_TYPES = {5120: ("b", 1), 5121: ("B", 1), 5122: ("h", 2), 5123: ("H", 2), 5125: ("I", 4), 5126: ("f", 4)}
TYPE_WIDTH = {"SCALAR": 1, "VEC2": 2, "VEC3": 3, "VEC4": 4, "MAT2": 4, "MAT3": 9, "MAT4": 16}


def read_accessor(gltf: GLTF2, accessor_index: int) -> np.ndarray:
    accessor = gltf.accessors[accessor_index]
    view = gltf.bufferViews[accessor.bufferView]
    fmt, component_size = COMPONENT_TYPES[accessor.componentType]
    width = TYPE_WIDTH[accessor.type]
    stride = view.byteStride or component_size * width
    start = (view.byteOffset or 0) + (accessor.byteOffset or 0)
    blob = gltf.binary_blob()
    result = np.empty((accessor.count, width), dtype=np.float64)
    for row in range(accessor.count):
        offset = start + row * stride
        values = struct.unpack_from("<" + fmt * width, blob, offset)
        result[row, :] = values
    return result[:, 0] if width == 1 else result


def quat_slerp(a: np.ndarray, b: np.ndarray, t: float) -> np.ndarray:
    dot = float(np.dot(a, b))
    if dot < 0.0:
        b = -b
        dot = -dot
    dot = min(1.0, max(0.0, dot))
    if dot > 0.9995:
        value = a + (b - a) * t
        return value / np.linalg.norm(value)
    theta = math.acos(dot)
    sin_theta = math.sin(theta)
    return math.sin((1.0 - t) * theta) / sin_theta * a + math.sin(t * theta) / sin_theta * b


def quat_matrix(q: np.ndarray) -> np.ndarray:
    x, y, z, w = q / np.linalg.norm(q)
    return np.array([
        [1 - 2 * (y*y + z*z), 2 * (x*y - z*w), 2 * (x*z + y*w), 0],
        [2 * (x*y + z*w), 1 - 2 * (x*x + z*z), 2 * (y*z - x*w), 0],
        [2 * (x*z - y*w), 2 * (y*z + x*w), 1 - 2 * (x*x + y*y), 0],
        [0, 0, 0, 1],
    ], dtype=np.float64)


def local_matrix(node, values: dict[tuple[int, str], np.ndarray], node_index: int) -> np.ndarray:
    if node.matrix:
        return np.asarray(node.matrix, dtype=np.float64).reshape((4, 4), order="F")
    translation = values.get((node_index, "translation"), np.asarray(node.translation or [0, 0, 0], dtype=np.float64))
    rotation = values.get((node_index, "rotation"), np.asarray(node.rotation or [0, 0, 0, 1], dtype=np.float64))
    scale = values.get((node_index, "scale"), np.asarray(node.scale or [1, 1, 1], dtype=np.float64))
    matrix = quat_matrix(rotation)
    matrix[:3, :3] = matrix[:3, :3] @ np.diag(scale)
    matrix[:3, 3] = translation
    return matrix


def sample_channel(times: np.ndarray, values: np.ndarray, path: str, time_sec: float) -> np.ndarray:
    if time_sec <= times[0]:
        return values[0].copy()
    if time_sec >= times[-1]:
        return values[-1].copy()
    hi = int(np.searchsorted(times, time_sec, side="right"))
    lo = hi - 1
    alpha = (time_sec - times[lo]) / (times[hi] - times[lo])
    if path == "rotation":
        return quat_slerp(values[lo], values[hi], alpha)
    return values[lo] + (values[hi] - values[lo]) * alpha


def evaluate_gltf_skin(gltf: GLTF2, animation, time_sec: float) -> list[np.ndarray]:
    max_time = max(
        float(np.max(read_accessor(gltf, animation.samplers[channel.sampler].input)))
        for channel in animation.channels
    )
    if animation.name in LOOP_CLIPS and max_time > 0:
        time_sec = time_sec % max_time
    channel_values: dict[tuple[int, str], np.ndarray] = {}
    for channel in animation.channels:
        sampler = animation.samplers[channel.sampler]
        if sampler.interpolation not in (None, "LINEAR", "STEP"):
            raise ValueError(f"unsupported GLB interpolation {sampler.interpolation}")
        times = read_accessor(gltf, sampler.input)
        output = read_accessor(gltf, sampler.output)
        value = sample_channel(times, output, channel.target.path, time_sec)
        if sampler.interpolation == "STEP" and time_sec < times[-1]:
            value = output[max(0, int(np.searchsorted(times, time_sec, side="right")) - 1)].copy()
        channel_values[(channel.target.node, channel.target.path)] = value

    parent: dict[int, int] = {}
    for parent_index, node in enumerate(gltf.nodes):
        for child in node.children or []:
            parent[child] = parent_index
    world_cache: dict[int, np.ndarray] = {}

    def world(node_index: int) -> np.ndarray:
        if node_index not in world_cache:
            local = local_matrix(gltf.nodes[node_index], channel_values, node_index)
            world_cache[node_index] = world(parent[node_index]) @ local if node_index in parent else local
        return world_cache[node_index]

    skin = gltf.skins[0]
    inverse_bind = read_accessor(gltf, skin.inverseBindMatrices).reshape((-1, 4, 4), order="F")
    mesh_nodes = [i for i, node in enumerate(gltf.nodes) if node.mesh is not None and node.skin == 0]
    if len(mesh_nodes) != 1:
        raise ValueError(f"expected one skinned mesh node, got {mesh_nodes}")
    inverse_mesh_world = np.linalg.inv(world(mesh_nodes[0]))
    return [inverse_mesh_world @ world(node_index) @ inverse_bind[i] for i, node_index in enumerate(skin.joints)]


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--glb", type=Path, required=True)
    parser.add_argument("--samples", type=Path, required=True, help="dump_animation_fk_samples output CSV")
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--tolerance", type=float, default=2e-5)
    args = parser.parse_args()

    gltf = GLTF2().load(str(args.glb))
    animations = {animation.name: animation for animation in gltf.animations}
    sample_rows: dict[tuple[str, float], dict[int, np.ndarray]] = {}
    with args.samples.open("r", encoding="utf-8", newline="") as source:
        for row in csv.DictReader(source):
            key = (row["clip"], float(row["time_sec"]))
            sample_rows.setdefault(key, {})[int(row["bone_id"])] = np.asarray(
                [float(row[f"m{i}"]) for i in range(16)], dtype=np.float64
            ).reshape((4, 4), order="F")

    per_clip = []
    overall_max = 0.0
    comparison_count = 0
    for clip_name in ("Idle", "Walk", "Dash", "Jump"):
        animation = animations[clip_name]
        clip_max = 0.0
        clip_comparisons = 0
        worst = None
        for (sample_clip, time_sec), matrices in sample_rows.items():
            if sample_clip != clip_name:
                continue
            gltf_matrices = evaluate_gltf_skin(gltf, animation, time_sec)
            if len(gltf_matrices) != len(matrices):
                raise ValueError(f"bone count mismatch for {clip_name} at {time_sec}")
            for bone_index, expected in matrices.items():
                error = float(np.max(np.abs(gltf_matrices[bone_index] - expected)))
                clip_comparisons += 1
                if error > clip_max:
                    clip_max = error
                    worst = {"time_sec": time_sec, "bone_id": bone_index}
        overall_max = max(overall_max, clip_max)
        comparison_count += clip_comparisons
        per_clip.append({"clip": clip_name, "sample_times": clip_comparisons // len(gltf.skins[0].joints),
                         "bone_matrix_comparisons": clip_comparisons, "max_abs_matrix_error": clip_max, "worst_sample": worst})

    report = {
        "formal_glb": args.glb.name,
        "comparison": "C++ runtime FK skin matrices versus independently sampled glTF animation channels and inverse bind matrices",
        "sample_policy": "all unioned key times, all adjacent subframe midpoints, 0 and duration; Idle/Walk/Dash modulo loop and Jump clamped one-shot",
        "max_abs_matrix_error": overall_max,
        "tolerance": args.tolerance,
        "tolerance_reason": "single-precision C++ matrix accumulation compared with float64 reference evaluation; 2e-5 remains below visible voxel-space transform error at 70 vox/m",
        "bone_matrix_comparisons": comparison_count,
        "pass": overall_max <= args.tolerance,
        "clips": per_clip,
    }
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2))
    if not report["pass"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
