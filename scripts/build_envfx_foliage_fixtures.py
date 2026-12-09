"""既存の樹木 GLB から E5a 用の樹冠メッシュと検証シーンを生成する。"""

from collections import Counter
import json

import numpy as np
from pygltflib import Accessor, BufferView, GLTF2

from envfx_schema import ROOT, validate_envfx_sidecar
from run_phase6_mesh_opt import _read_accessor_np, inspect_glb_deep


OUT = ROOT / "outputs/envfx"
TREES = ("sakura", "autumn", "pine", "oak")
DENSITY = 24


def variant_path(tree):
    return OUT / "foliage_glb" / f"envfx_tree_{tree}.glb"


def legacy_path(tree):
    pack = "srpg_field_30x30" if tree == "sakura" else "srpg_terrain"
    return ROOT / "outputs" / pack / "glb" / f"prop_tree_{tree}.glb"


def tree_parameters(tree):
    if tree == "pine":
        # 段の縁を水平な一体の面として保つため、松は全品質で樹冠を一体で揺らす。
        root, release = 0.29, 0.22
        pivots = [[0, root + release / 2, 0]]
    else:
        # 既存の中央樹冠と周囲4つの葉塊に対応する。
        root = 0.83 if tree == "sakura" else 0.75
        release = 0.38
        pivots = [[0, 1.26, 0], [-0.15, 1.04, 0.11], [0.16, 1.07, 0.10],
                  [-0.11, 1.10, -0.14], [0.13, 1.05, -0.13]]
        crown = np.array([0, root + release / 2, 0])
        pivots = (crown + 0.18 * (np.asarray(pivots) - crown)).tolist()
    return dict(fixed_edge="ground", fixed_y=root, release_m=release, max_angle_deg=6,
                stiffness=0.24 if tree == "pine" else 0.13, max_sway_m=0.15,
                seed=(71, 97, 113, 151)[TREES.index(tree)],
                crown_pivot=[0, root + release / 2, 0], clusters=pivots)


def encode_leaf_fields(tree, vertices):
    if tree == "pine":
        return np.zeros((len(vertices), 2), dtype="<f4")
    centers = np.array([[0, 1.65, 0], [-0.39, 1.20, 0.28], [0.4, 1.23, 0.26],
                        [-0.36, 1.27, -0.31], [0.40, 1.22, -0.30]])
    distances = np.linalg.norm(vertices[:, None, :] - centers, axis=2)
    nearest = distances.argsort(axis=1, kind="stable")[:, :2]
    sorted_distances = np.take_along_axis(distances, nearest, axis=1)
    blend = np.clip((sorted_distances[:, 1] - sorted_distances[:, 0]) / 0.09, 0, 1)
    return np.column_stack((nearest[:, 0], blend * blend * (3 - 2 * blend))).astype("<f4")


def check_closed_mesh(vertices, triangles):
    """UV 境界を溶接したとき、すべての辺が対になることを確認する。"""
    welded = np.unique(vertices, axis=0, return_inverse=True)[1]
    edges = Counter(tuple(sorted((a, b))) for tri in welded[triangles]
                    for a, b in zip(tri, np.roll(tri, -1)))
    if any(count % 2 for count in edges.values()):
        raise ValueError("foliage source has open edges or T-junctions")


def append_leaf_accessor(glb, blob, array):
    blob.extend(b"\0" * (-len(blob) % 4))
    payload = array.tobytes()
    view = len(glb.bufferViews)
    glb.bufferViews.append(BufferView(buffer=0, byteOffset=len(blob), byteLength=len(payload), target=34962))
    blob.extend(payload)
    glb.accessors.append(Accessor(bufferView=view, componentType=5126, count=len(array), type="VEC2"))
    return len(glb.accessors) - 1


def build_tree(tree):
    src, dst = legacy_path(tree), variant_path(tree)
    glb = GLTF2().load(str(src))
    primitive, = glb.meshes[0].primitives
    blob = bytearray(glb.binary_blob())
    attrs = primitive.attributes
    original = bytes(blob)
    position = _read_accessor_np(glb, original, attrs.POSITION)
    triangles = _read_accessor_np(glb, original, primitive.indices).reshape(-1, 3)
    check_closed_mesh(position, triangles)
    # 形状・インデックス・アトラスはそのまま再利用し、葉塊の情報だけを追加する。
    attrs.TEXCOORD_1 = append_leaf_accessor(glb, blob, encode_leaf_fields(tree, position))
    glb.buffers[0].byteLength = len(blob)
    glb.set_binary_blob(bytes(blob))
    dst.parent.mkdir(parents=True, exist_ok=True)
    glb.save_binary(str(dst))
    data = dict(schema_version=1, asset_id=dst.stem, material_class="foliage", voxel_density=DENSITY,
                parameters=dict(foliage=tree_parameters(tree)),
                surface_bindings=[dict(mesh=0, primitive=0, semantic="foliage")], anchors=[], events=[])
    validate_envfx_sidecar(data, dst)
    dst.with_suffix(".envfx.json").write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    result = inspect_glb_deep(dst)
    if result["khronos_errors"] or result["khronos_warnings"] or not result["normals_valid"]:
        raise ValueError(f"{dst}: {result}")
    return dict(old_triangles=len(triangles), new_triangles=len(triangles), primitives=1, **result)


def build_scenes():
    scenes = OUT / "scenes"
    rel = lambda path: path.relative_to(ROOT).as_posix()
    def row(tree, x, z, outline=0, yaw=0, legacy=False):
        path = legacy_path(tree) if legacy else variant_path(tree)
        return f"{rel(path)} {x} 0 {z} {yaw} 1 {outline} 0 0" + ("" if legacy else f" envfx={path.stem}")

    for legacy in (True, False):
        name = "legacy" if legacy else "e5a"
        lines = [row(tree, (i % 2) * 1.6, (i // 2) * 1.9, 1, i * 90, legacy) for i, tree in enumerate(TREES)]
        ground = "outputs/srpg_terrain/glb/tile_grass_plain.glb"
        lines += [f"{ground} {x} 0 {z} 0 1 0 0 0" for x in range(-2, 5) for z in range(-2, 5)]
        (scenes / f"foliage_close_{name}.scene").write_text("\n".join(lines) + "\n", encoding="utf-8")
    for count in (1, 100, 900):
        width = int(count**0.5)
        lines = [row("sakura", (i % width) * 1.1, (i // width) * 1.1) for i in range(count)]
        (scenes / f"foliage_{count}.scene").write_text("\n".join(lines) + "\n", encoding="utf-8")
    field = (scenes / "field_30x30_envfx.scene").read_text(encoding="utf-8")
    for tree in TREES:
        old, new = rel(legacy_path(tree)), rel(variant_path(tree))
        field = "\n".join(line.replace(old, new, 1) + f" envfx={variant_path(tree).stem}"
                          if line.startswith(old + " ") else line for line in field.splitlines()) + "\n"
    (scenes / "field_30x30_envfx_e5a.scene").write_text(field, encoding="utf-8")
    lines = []
    for line in field.splitlines():
        if line.startswith("outputs/envfx/foliage_glb/"):
            parts = line.split()
            parts[6] = "1"
            line = " ".join(parts)
        lines.append(line)
    (scenes / "field_30x30_envfx_e5a_outline.scene").write_text("\n".join(lines) + "\n", encoding="utf-8")


def build_foliage_fixtures():
    stats = {tree: build_tree(tree) for tree in TREES}
    build_scenes()
    (OUT / "foliage_glb/stats.json").write_text(json.dumps(stats, indent=2) + "\n", encoding="utf-8")
    return stats


if __name__ == "__main__":
    build_foliage_fixtures()
