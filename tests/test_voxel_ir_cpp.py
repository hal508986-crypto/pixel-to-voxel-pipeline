"""オプション C++17/OpenMP バックエンド: NumPy 参照との占有・色・ボーン完全一致、フォールバック、安全性。"""
from __future__ import annotations

import copy
import sys
from pathlib import Path

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from voxel_ir.api import compile_ir  # noqa: E402
from voxel_ir.backend_numpy import compile_ir_numpy, occupancy_sha256, register_custom_op  # noqa: E402
from voxel_ir import backend_cpp  # noqa: E402

AVAILABLE, WHY = backend_cpp.cpp_available()
pytestmark = pytest.mark.skipif(not AVAILABLE, reason=f"C++ ツールチェーン未整備: {WHY}")


def _base(nodes, rig=None, palette=None, grid=(40, 48, 40), **extra):
    doc = {
        "ir_version": "1.1", "asset_id": "parity", "seed": 3,
        "space": {"density_tier": 24, "grid_shape": list(grid), "grounding": "y0"},
        "rig": rig or {"default_bone": "Root", "bones": ["Root"]},
        "palette": palette or {"a": {"hex": "#C8B4A0"}, "b": {"hex": "#5078C8"}, "c": {"hex": "#40A060"}},
        "nodes": nodes,
    }
    doc.update(extra)
    return doc


def prim(i, shape, mat="a", **kw):
    return {"id": i, "kind": "primitive", "shape": shape, "material": mat, **kw}


CORPUS = {
    "box_round_rot_scale": _base([prim("x", "box", size=[10, 6, 8], round=1.5,
        transform={"translate": [2, 14, 1], "rotate_deg": [12, 33, -20], "scale": [1.2, 0.8, 1.1]})]),
    "ellipsoid_capsule_smooth": _base([{"id": "g", "kind": "csg", "op": "smooth_union", "smooth_k": 2.0,
        "children": [prim("e", "ellipsoid", "b", radii=[7, 5, 6], transform={"translate": [0, 12, 0]}),
                     prim("cap", "capsule", "c", a=[-6, 4, 0], b=[6, 20, 3], radius=2.5)]}]),
    "cyl_cone_torus_axes": _base([
        prim("cy", "cylinder", height=12, radius_bottom=5, radius_top=3, axis="y", transform={"translate": [-8, 8, 0]}),
        prim("cx", "cylinder", "b", height=10, radius=2.5, axis="x", transform={"translate": [0, 20, 0]}),
        prim("co", "cone", "c", height=14, radius=5, axis="z", transform={"translate": [8, 22, 0]}),
        prim("to", "torus", "b", major_radius=7, minor_radius=2, axis="y", transform={"translate": [0, 30, 0]}),
    ]),
    "difference_intersection": _base([{"id": "g", "kind": "csg", "op": "difference", "children": [
        prim("b1", "box", size=[16, 16, 16], transform={"translate": [0, 10, 0]}),
        prim("hole", "ellipsoid", "b", radii=[5, 5, 20], transform={"translate": [0, 10, 0]})]},
        {"id": "i", "kind": "csg", "op": "intersection", "order": 1, "children": [
        prim("s1", "ellipsoid", "c", radii=[8, 8, 8], transform={"translate": [0, 30, 0]}),
        prim("s2", "box", "b", size=[10, 30, 10], transform={"translate": [3, 30, 0]})]}]),
    "smooth_subtract_shell_bevel": _base([{"id": "g", "kind": "csg", "op": "smooth_subtract", "smooth_k": 3.0,
        "modifiers": [{"type": "bevel", "radius": 0.5}], "children": [
        prim("b1", "box", size=[18, 14, 14], transform={"translate": [0, 10, 0]}),
        prim("s", "ellipsoid", "b", radii=[6, 6, 6], transform={"translate": [4, 12, 0]})]},
        prim("sh", "ellipsoid", "c", radii=[8, 8, 8], transform={"translate": [0, 30, 0]},
             modifiers=[{"type": "shell", "thickness": 2}], order=1)]),
    "mirror_bone_remap": _base([
        prim("arm", "capsule", a=[6, 20, 0], b=[12, 10, 2], radius=2.0, bone="Arm_L",
             modifiers=[{"type": "mirror", "axes": ["x"]}]),
        {"id": "grp", "kind": "group", "modifiers": [{"type": "mirror", "axes": ["x"]}], "children": [
            prim("leg", "box", "b", size=[4, 12, 4], transform={"translate": [5, 6, 0]}, bone="Leg_L")]},
        prim("torso", "box", "c", size=[8, 12, 6], transform={"translate": [0, 18, 0]}, order=2),
    ], rig={"default_bone": "Root", "bones": ["Root", "Arm_L", "Arm_R", "Leg_L", "Leg_R"],
            "bone_mirror_map": {"Arm_L": "Arm_R", "Leg_L": "Leg_R"}}),
    "paint_only_layer": _base([
        prim("body", "ellipsoid", radii=[9, 9, 9], transform={"translate": [0, 12, 0]}),
        prim("stripe", "box", "b", size=[30, 3, 30], transform={"translate": [0, 12, 0]}, paint_only=True, order=1),
    ]),
    "morphology_with_detail_tag": _base([
        prim("body", "box", size=[12, 10, 12], transform={"translate": [0, 6, 0]}),
        prim("eye", "box", "b", size=[1, 1, 1], transform={"translate": [3, 8, 6]}),
    ], palette={"a": {"hex": "#C8B4A0"}, "b": {"hex": "#5078C8", "tags": ["detail_1vox"]}},
        morphology=[{"op": "chamfer_2vox"}]),
    "params_anchors": _base([prim("t", "box", size=["params.w", 8, "params.w"],
        transform={"translate": ["anchors.c.x", "anchors.c.y", 0]})],
        params={"w": {"type": "number", "default": 9.0, "min": 2, "max": 30}},
        anchors={"c": [3, "params.w", 0]}),
}


@pytest.mark.parametrize("name", sorted(CORPUS))
def test_cpp_matches_numpy_exactly(name):
    doc = CORPUS[name]
    ref = compile_ir_numpy(copy.deepcopy(doc))
    out, info = compile_ir(copy.deepcopy(doc), backend="cpp")
    assert info["backend"] == "cpp"
    assert ref.occ.any(), "テスト入力が空では意味がない"
    assert np.array_equal(ref.occ, out.occ)
    assert np.array_equal(ref.pal_id, out.pal_id)
    assert np.array_equal(ref.bone_id, out.bone_id)
    assert occupancy_sha256(ref) == occupancy_sha256(out)
    assert ref.bone_names == out.bone_names and ref.sockets == out.sockets


def test_custom_op_segments_interleave_in_order():
    @register_custom_op("test.stamp@1.0")
    def _stamp(ctx, occ, pal, bone, args):
        occ[5:8, 3:6, 5:8] = True
        pal[5:8, 3:6, 5:8] = ctx.palette_to_idx["c"]
        bone[5:8, 3:6, 5:8] = 1
    doc = _base([prim("a", "box", size=[10, 10, 10], transform={"translate": [0, 5, 0]}),
                 {"id": "st", "kind": "custom_op", "op_id": "test.stamp@1.0", "args": {}, "order": 1},
                 prim("b", "ellipsoid", "b", radii=[4, 4, 4], transform={"translate": [-5, 5, -5]}, order=2)])
    ref = compile_ir_numpy(copy.deepcopy(doc))
    out, info = compile_ir(copy.deepcopy(doc), backend="cpp")
    assert info["backend"] == "cpp"
    assert occupancy_sha256(ref) == occupancy_sha256(out)


@pytest.mark.parametrize("snippet", [
    {"modifiers": [{"type": "taper", "strength": 0.1}]},
    {"modifiers": [{"type": "bend", "strength": 0.05}]},
    {"modifiers": [{"type": "array", "mode": "linear", "count": 3, "step": [5, 0, 0]}]},
    {"modifiers": [{"type": "noise", "amplitude": 1.0}]},
])
def test_unsupported_ops_raise_and_auto_falls_back(snippet):
    doc = _base([prim("x", "box", size=[6, 6, 6], transform={"translate": [0, 6, 0]}, **snippet)])
    with pytest.raises(backend_cpp.CppUnsupported):
        compile_ir(copy.deepcopy(doc), backend="cpp")
    out, info = compile_ir(copy.deepcopy(doc), backend="auto")
    assert info["backend"] == "numpy" and "unsupported" in info["fallback_reason"].lower()
    assert occupancy_sha256(out) == occupancy_sha256(compile_ir_numpy(copy.deepcopy(doc)))


@pytest.mark.parametrize("shape,extra", [
    ("wedge", {"size": [6, 6, 6]}),
    ("extrude", {"polygon_2d": [[0, 0], [4, 0], [2, 4]], "depth": 3}),
    ("sweep", {"path_3d": [{"pos": [0, 0, 0], "radius": 2}, {"pos": [0, 8, 0], "radius": 1}]}),
])
def test_unsupported_shapes_fall_back(shape, extra):
    doc = _base([prim("x", shape, transform={"translate": [0, 6, 0]}, **extra)])
    out, info = compile_ir(doc, backend="auto")
    assert info["backend"] == "numpy"


def test_numpy_backend_always_available():
    out, info = compile_ir(CORPUS["box_round_rot_scale"], backend="numpy")
    assert info["backend"] == "numpy" and out.occ.any()


def test_mirror_corpus_is_not_vacuous():
    out, _ = compile_ir(copy.deepcopy(CORPUS["mirror_bone_remap"]), backend="cpp")
    names = {n: i + 1 for i, n in enumerate(out.bone_names)}
    used = set(np.unique(out.bone_id[out.occ]).tolist())
    assert {names["Arm_L"], names["Arm_R"], names["Leg_L"], names["Leg_R"]} <= used


def _random_doc(rng: np.random.Generator, case: int) -> dict:
    shapes = ["box", "ellipsoid", "capsule", "cylinder", "cone", "torus"]

    def vec(lo, hi):
        return [round(float(v), 3) for v in rng.uniform(lo, hi, 3)]

    def rprim(i):
        shape = shapes[int(rng.integers(len(shapes)))]
        kw = {"box": lambda: {"size": vec(2, 14), "round": round(float(rng.uniform(0, 1.5)), 2)},
              "ellipsoid": lambda: {"radii": vec(2, 9)},
              "capsule": lambda: {"a": vec(-8, 8), "b": vec(-8, 8), "radius": round(float(rng.uniform(1, 4)), 2)},
              "cylinder": lambda: {"height": round(float(rng.uniform(3, 14)), 2),
                                   "radius_bottom": round(float(rng.uniform(1, 6)), 2),
                                   "radius_top": round(float(rng.uniform(1, 6)), 2),
                                   "axis": "xyz"[int(rng.integers(3))]},
              "cone": lambda: {"height": round(float(rng.uniform(4, 16)), 2),
                               "radius": round(float(rng.uniform(1, 6)), 2), "axis": "xyz"[int(rng.integers(3))]},
              "torus": lambda: {"major_radius": round(float(rng.uniform(3, 8)), 2),
                                "minor_radius": round(float(rng.uniform(0.8, 2.5)), 2),
                                "axis": "xyz"[int(rng.integers(3))]}}[shape]()
        tf = {"translate": [round(float(rng.uniform(-6, 6)), 3), round(float(rng.uniform(8, 30)), 3),
                            round(float(rng.uniform(-6, 6)), 3)]}
        if rng.random() < 0.5:
            tf["rotate_deg"] = vec(-60, 60)
        if rng.random() < 0.3:
            tf["scale"] = vec(0.6, 1.5)
        mods = []
        if rng.random() < 0.4:
            mods.append({"type": "mirror", "axes": ["x"]})
        if rng.random() < 0.15:
            mods.append({"type": "bevel", "radius": 0.4})
        node = {"id": f"p{i}", "kind": "primitive", "shape": shape, "material": "abc"[int(rng.integers(3))],
                "transform": tf, **kw}
        if mods:
            node["modifiers"] = mods
        if rng.random() < 0.4:
            node["bone"] = ["Root", "Arm_L", "Leg_L"][int(rng.integers(3))]
        return node

    nodes = []
    for t in range(int(rng.integers(2, 5))):
        if rng.random() < 0.6:
            n = {"id": f"g{t}", "kind": "csg", "op": list(["union", "smooth_union", "difference",
                 "smooth_subtract", "intersection"])[int(rng.integers(5))],
                 "smooth_k": round(float(rng.uniform(0.5, 4)), 2), "order": t,
                 "children": [rprim(f"{t}_{j}") for j in range(int(rng.integers(2, 4)))]}
        else:
            n = rprim(f"t{t}")
            n["order"] = t
            if rng.random() < 0.2:
                n["paint_only"] = True
        nodes.append(n)
    return _base(nodes, rig={"default_bone": "Root", "bones": ["Root", "Arm_L", "Arm_R", "Leg_L", "Leg_R"],
                             "bone_mirror_map": {"Arm_L": "Arm_R", "Leg_L": "Leg_R"}}, grid=(48, 56, 48))


def test_fuzz_parity_random_documents():
    rng = np.random.default_rng(20261213)
    mismatches = []
    for case in range(60):
        doc = _random_doc(rng, case)
        ref = compile_ir_numpy(copy.deepcopy(doc))
        out, info = compile_ir(copy.deepcopy(doc), backend="cpp")
        if occupancy_sha256(ref) != occupancy_sha256(out):
            diff = int((ref.occ != out.occ).sum() + (ref.pal_id != out.pal_id).sum() + (ref.bone_id != out.bone_id).sum())
            mismatches.append((case, diff))
    assert not mismatches, f"NumPy と不一致: {mismatches}"
