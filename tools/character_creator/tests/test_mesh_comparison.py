import numpy as np

from research.p3_crowd.scripts.compare_python_cpp_meshes import evaluate_mesh_match


def record(winding=(0, 1, 2), *, palette=4, bone=2, normal=(0.0, 1.0, 0.0)):
    vertices = [
        ((0, 0, 0), normal, palette, bone),
        ((10000, 0, 0), normal, palette, bone),
        ((0, 10000, 0), normal, palette, bone),
    ]
    return {
        "vertex_keys": vertices,
        "position_keys": [v[0] for v in vertices],
        "triangle_keys": [tuple(vertices[i] for i in winding)],
        "position_triangles": [tuple(vertices[i][0] for i in winding)],
        "bbox": np.array([0, 0, 0, 1, 1, 0], dtype=np.float64),
        "vertex_count": 3,
        "triangle_count": 1,
    }


def test_mesh_match_requires_all_attributes():
    reference = record()
    assert evaluate_mesh_match(reference, reference)["pass"]
    assert not evaluate_mesh_match(record(palette=5), reference)["pass"]
    assert not evaluate_mesh_match(record(bone=1), reference)["pass"]
    assert not evaluate_mesh_match(record(normal=(0.0, 0.0, 1.0)), reference)["pass"]


def test_winding_is_checked_independently_of_triangle_geometry():
    reference = record()
    flipped = record(winding=(0, 2, 1))
    result = evaluate_mesh_match(flipped, reference)
    assert result["triangle_geometry_equal_as_unoriented_multiset"]
    assert not result["triangle_winding_equal"]
    assert result["reversed_triangle_count"] == 1
    assert not result["pass"]
