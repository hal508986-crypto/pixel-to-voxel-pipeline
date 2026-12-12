#!/usr/bin/env python3
"""6プリセットのPython GLBとC++メッシュを順序非依存の三角形集合で比較する。"""
from __future__ import annotations

import argparse
import collections
import json
import struct
from pathlib import Path

import numpy as np

COMPONENT_TYPES = {5120: ("b", 1), 5121: ("B", 1), 5122: ("h", 2), 5123: ("H", 2), 5125: ("I", 4), 5126: ("f", 4)}
TYPE_WIDTH = {"SCALAR": 1, "VEC2": 2, "VEC3": 3, "VEC4": 4, "MAT4": 16}
PRESETS = ("preset_adventurer", "preset_artisan", "preset_knight", "preset_merchant", "preset_scout", "preset_villager")


def read_accessor(gltf: GLTF2, accessor_index: int) -> np.ndarray:
    accessor = gltf.accessors[accessor_index]
    view = gltf.bufferViews[accessor.bufferView]
    fmt, component_size = COMPONENT_TYPES[accessor.componentType]
    width = TYPE_WIDTH[accessor.type]
    stride = view.byteStride or component_size * width
    start = (view.byteOffset or 0) + (accessor.byteOffset or 0)
    blob = gltf.binary_blob()
    values = np.empty((accessor.count, width), dtype=np.float64)
    for row in range(accessor.count):
        values[row, :] = struct.unpack_from("<" + fmt * width, blob, start + row * stride)
    return values[:, 0] if width == 1 else values


def quantized_tuple(values: np.ndarray, scale: float = 10_000.0) -> tuple[int, ...]:
    return tuple(int(v) for v in np.rint(np.asarray(values, dtype=np.float64) * scale))


def gltf_mesh_keys(path: Path):
    from pygltflib import GLTF2

    gltf = GLTF2().load(str(path))
    model = gltf.meshes[0]
    vertex_keys = []
    position_keys = []
    triangle_keys = []
    position_triangles = []
    position_triangles_unoriented = []
    all_positions = []
    for primitive in model.primitives:
        positions = read_accessor(gltf, primitive.attributes.POSITION)[:, :3]
        normals = read_accessor(gltf, primitive.attributes.NORMAL)[:, :3]
        joints = read_accessor(gltf, primitive.attributes.JOINTS_0)[:, :4].astype(np.int64)
        texcoords = read_accessor(gltf, primitive.attributes.TEXCOORD_0)[:, :2]
        palette = np.rint(texcoords[:, 0] * 256.0 - 0.5).astype(np.int64)
        indices = read_accessor(gltf, primitive.indices).astype(np.int64)
        keys = []
        pos_keys = []
        for i in range(len(positions)):
            pos_key = quantized_tuple(positions[i])
            key = (pos_key, quantized_tuple(normals[i]), int(joints[i, 0]), int(palette[i]))
            keys.append(key)
            pos_keys.append(pos_key)
        vertex_keys.extend(keys)
        position_keys.extend(pos_keys)
        all_positions.extend(positions)
        for i in range(0, len(indices), 3):
            triangle_keys.append(_oriented_key([keys[int(indices[i + j])] for j in range(3)]))
            oriented_positions = [pos_keys[int(indices[i + j])] for j in range(3)]
            position_triangles.append(_oriented_key(oriented_positions))
            position_triangles_unoriented.append(tuple(sorted(oriented_positions)))
    return (collections.Counter(vertex_keys), collections.Counter(position_keys),
            collections.Counter(triangle_keys), collections.Counter(position_triangles),
            collections.Counter(position_triangles_unoriented),
            np.asarray(all_positions, dtype=np.float64))


def _oriented_key(vertices):
    """頂点列の循環開始位置は無視し、表裏は保持する。"""
    if len(vertices) != 3:
        return tuple(vertices)
    a, b, c = vertices
    return min((a, b, c), (b, c, a), (c, a, b))


def _counter(value):
    return value if isinstance(value, collections.Counter) else collections.Counter(value)


def _reversed_triangle_count(cpp_oriented, py_oriented, cpp_unoriented, py_unoriented):
    if cpp_unoriented != py_unoriented:
        return None
    reversed_count = 0
    by_geometry_cpp = collections.defaultdict(collections.Counter)
    by_geometry_py = collections.defaultdict(collections.Counter)
    for oriented, count in cpp_oriented.items():
        by_geometry_cpp[tuple(sorted(v[0] if isinstance(v, tuple) and v and isinstance(v[0], tuple) else v for v in oriented))][oriented] += count
    for oriented, count in py_oriented.items():
        by_geometry_py[tuple(sorted(v[0] if isinstance(v, tuple) and v and isinstance(v[0], tuple) else v for v in oriented))][oriented] += count
    for geometry in by_geometry_cpp.keys() | by_geometry_py.keys():
        lhs = by_geometry_cpp[geometry]
        rhs = by_geometry_py[geometry]
        matched = sum(min(count, rhs.get(key, 0)) for key, count in lhs.items())
        reversed_count += sum(lhs.values()) - matched
    return reversed_count


def evaluate_mesh_match(cpp_mesh: dict, python_mesh: dict, *, bbox_tolerance: float = 1e-6) -> dict:
    """全頂点属性・三角形属性・表裏・BBoxを合否に含めて比較する。"""
    cpp_vertices = _counter(cpp_mesh["vertex_keys"])
    py_vertices = _counter(python_mesh["vertex_keys"])
    cpp_positions = _counter(cpp_mesh["position_keys"])
    py_positions = _counter(python_mesh["position_keys"])
    cpp_triangles = _counter(cpp_mesh["triangle_keys"])
    py_triangles = _counter(python_mesh["triangle_keys"])
    cpp_position_triangles = _counter(cpp_mesh["position_triangles"])
    py_position_triangles = _counter(python_mesh["position_triangles"])
    cpp_unoriented = _counter(cpp_mesh.get("position_triangles_unoriented", [tuple(sorted(t)) for t in cpp_mesh["position_triangles"]]))
    py_unoriented = _counter(python_mesh.get("position_triangles_unoriented", [tuple(sorted(t)) for t in python_mesh["position_triangles"]]))
    bbox_error = float(np.max(np.abs(np.asarray(cpp_mesh["bbox"]) - np.asarray(python_mesh["bbox"]))))
    winding_equal = cpp_position_triangles == py_position_triangles
    reversed_count = _reversed_triangle_count(cpp_position_triangles, py_position_triangles, cpp_unoriented, py_unoriented)
    checks = {
        "vertex_attributes_equal_as_multiset": cpp_vertices == py_vertices,
        "vertex_positions_equal_as_multiset": cpp_positions == py_positions,
        "triangle_attributes_equal_as_multiset": cpp_triangles == py_triangles,
        "triangle_geometry_equal_as_unoriented_multiset": cpp_unoriented == py_unoriented,
        "triangle_winding_equal": winding_equal,
        "bbox_within_tolerance": bbox_error <= bbox_tolerance,
    }
    return {
        **checks,
        "bbox_max_abs_error_m": bbox_error,
        "reversed_triangle_count": reversed_count,
        "cpp_vertices": int(sum(cpp_vertices.values())),
        "python_vertices": int(sum(py_vertices.values())),
        "cpp_triangles": int(sum(cpp_triangles.values())),
        "python_triangles": int(sum(py_triangles.values())),
        "pass": all(checks.values()),
    }


def cpp_meshes(path: Path):
    data = path.read_bytes()
    if data[:8] != b"P3MESH1\0":
        raise ValueError("invalid C++ mesh dump magic")
    count = struct.unpack_from("<I", data, 8)[0]
    offset = 12
    result = {}
    for _ in range(count):
        name = data[offset:offset + 32].split(b"\0", 1)[0].decode("ascii")
        offset += 32
        vertex_count, index_count = struct.unpack_from("<II", data, offset)
        offset += 8
        bbox = np.asarray(struct.unpack_from("<6f", data, offset), dtype=np.float64)
        offset += 24
        vertices = np.empty((vertex_count, 10), dtype=np.float64)
        raw_vertex_keys = []
        raw_pos_keys = []
        for i in range(vertex_count):
            row = struct.unpack_from("<8f4B", data, offset + i * 36)
            vertices[i, :] = row[:8] + row[8:10]
            raw_pos_keys.append(quantized_tuple(row[:3]))
            raw_vertex_keys.append((quantized_tuple(row[:3]), quantized_tuple(row[3:6]), int(row[8]), int(row[9])))
        offset += vertex_count * 36
        indices = struct.unpack_from("<" + "I" * index_count, data, offset) if index_count else ()
        offset += index_count * 4
        tri_keys = []
        pos_triangles = []
        for i in range(0, index_count, 3):
            tri_keys.append(_oriented_key([raw_vertex_keys[indices[i + j]] for j in range(3)]))
            pos_triangles.append(_oriented_key([raw_pos_keys[indices[i + j]] for j in range(3)]))
        result[name] = {
            "vertex_keys": collections.Counter(raw_vertex_keys),
            "position_keys": collections.Counter(raw_pos_keys),
            "triangle_keys": collections.Counter(tri_keys),
            "position_triangles": collections.Counter(pos_triangles),
            "position_triangles_unoriented": collections.Counter(
                tuple(sorted([raw_pos_keys[indices[i + j]] for j in range(3)]))
                for i in range(0, index_count, 3)
            ),
            "bbox": bbox,
            "vertex_count": vertex_count,
            "triangle_count": index_count // 3,
        }
    if offset != len(data):
        raise ValueError(f"unexpected trailing bytes in C++ mesh dump: {len(data) - offset}")
    return result


def main() -> None:
    from compose_character import compose_character
    from export_glb import export_composed_character_glb

    parser = argparse.ArgumentParser()
    parser.add_argument("--project-root", type=Path, required=True)
    parser.add_argument("--repo-root", type=Path, required=True)
    parser.add_argument("--cpp-dump", type=Path, required=True)
    parser.add_argument("--out-dir", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    cpp = cpp_meshes(args.cpp_dump)
    results = []
    for name in PRESETS:
        preset = json.loads((args.project_root / "presets" / f"{name}.json").read_text(encoding="utf-8"))
        part_ids = [value for value in preset["parts"].values() if value]
        composed = compose_character(part_ids, color_overrides=preset.get("colors", {}))
        glb_path = args.out_dir / f"{name}.glb"
        export_composed_character_glb(composed, glb_path, repo_root=args.repo_root)
        py_vertex, py_position, py_tri, py_pos_tri, py_pos_tri_unoriented, py_positions = gltf_mesh_keys(glb_path)
        native = cpp[name]
        py_bbox = np.concatenate((np.min(py_positions, axis=0), np.max(py_positions, axis=0)))
        python_mesh = {
            "vertex_keys": py_vertex,
            "position_keys": py_position,
            "triangle_keys": py_tri,
            "position_triangles": py_pos_tri,
            "position_triangles_unoriented": py_pos_tri_unoriented,
            "bbox": py_bbox,
        }
        result = {"preset": name, **evaluate_mesh_match(native, python_mesh)}
        result.update({
            "coordinate_quantization_m": 1e-4,
            "coordinate_tolerance_reason": "1e-4 m is 0.007 voxel at 70 vox/m (<1% of a voxel); it absorbs float32/trigonometric round-off while remaining far below a geometric cell shift.",
        })
        results.append(result)

    report = {
        "comparison": "Python-exported glTF meshes vs C++ CharacterComposer meshes; vertex/index order normalized as multisets",
        "normalization": "position/normal values rounded to 1e-4 m; palette index decoded from TEXCOORD_0; triangle start index and enumeration order ignored while orientation is checked",
        "triangle geometry equality": "unordered position triangles and oriented triangles are checked independently, preserving multiplicity",
        "presets": results,
        "all_pass": all(result["pass"] for result in results),
    }
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2))
    if not report["all_pass"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
