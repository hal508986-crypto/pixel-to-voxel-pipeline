"""Python/C++メッシュ比較の表裏・頂点属性回帰テスト。"""
from __future__ import annotations

import importlib.util
from pathlib import Path

import numpy as np


SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "compare_python_cpp_meshes.py"
SPEC = importlib.util.spec_from_file_location("compare_python_cpp_meshes", SCRIPT)
assert SPEC is not None and SPEC.loader is not None
comparison = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(comparison)


def _mesh(order=(0, 1, 2), *, duplicate_corner=0):
    positions = [(0, 0, 0), (1, 0, 0), (0, 1, 0), (0, 0, 0)]
    normals = [(0, 0, 1)] * 4
    vertices = [
        (positions[0], normals[0], 2, 4),
        (positions[1], normals[1], 2, 5),
        (positions[2], normals[2], 2, 6),
        (positions[3], normals[3], 3, 7),
    ]
    used = [duplicate_corner, 1, 2]
    ordered_positions = [positions[used[j]] for j in order]
    ordered_vertices = [vertices[used[j]] for j in order]
    triangle = comparison._oriented_key(ordered_vertices)
    position_triangle = comparison._oriented_key(ordered_positions)
    unoriented = tuple(sorted(ordered_positions))
    return {
        "vertex_keys": [*vertices],
        "position_keys": [*positions],
        "triangle_keys": [triangle],
        "position_triangles": [position_triangle],
        "position_triangles_unoriented": [unoriented],
        "bbox": np.array([0, 0, 0, 1, 1, 0], dtype=np.float64),
    }


def test_cyclic_triangle_order_preserves_winding_and_passes():
    result = comparison.evaluate_mesh_match(_mesh((0, 1, 2)), _mesh((1, 2, 0)))

    assert result["triangle_geometry_equal_as_unoriented_multiset"]
    assert result["triangle_winding_equal"]
    assert result["triangle_attributes_equal_as_multiset"]
    assert result["pass"]


def test_reversed_triangle_fails_winding_independently():
    result = comparison.evaluate_mesh_match(_mesh((0, 1, 2)), _mesh((0, 2, 1)))

    assert result["triangle_geometry_equal_as_unoriented_multiset"]
    assert not result["triangle_winding_equal"]
    assert result["reversed_triangle_count"] == 1
    assert not result["pass"]


def test_bone_and_palette_assignment_is_checked_on_triangle_attributes():
    result = comparison.evaluate_mesh_match(
        _mesh((0, 1, 2)),
        _mesh((0, 1, 2), duplicate_corner=3),
    )

    assert result["vertex_attributes_equal_as_multiset"]
    assert result["triangle_geometry_equal_as_unoriented_multiset"]
    assert result["triangle_winding_equal"]
    assert not result["triangle_attributes_equal_as_multiset"]
    assert not result["pass"]
