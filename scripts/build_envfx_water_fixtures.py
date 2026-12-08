"""24 vox/m の河川・湖を水面プリミティブ分離付きで生成する。"""

import argparse
import json
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np
from pygltflib import GLTF2

from build_envfx_fixtures import FIXTURE_DIR, SIZE, write_palette_glb
from envfx_schema import ROOT, validate_envfx_sidecar
from procedural_lakeside_tiles import C as LAKE_COLORS
from procedural_lakeside_tiles import (
    build_lake_water_deep, build_lake_water_shore_inner, build_lake_water_shore_straight,
    make_lakeside_palette,
)
from run_phase6_mesh_opt import _read_accessor_np, inspect_glb_deep
from srpg_terrain_builder import (
    C as RIVER_COLORS, _river_sdf_channel, build_river_tile, build_river_waterfall,
    export_static_voxel_glb, make_srpg_palette,
)

RIVER_EDGES = {
    "river_straight": ("N", "S"),
    "river_corner": ("N", "E"),
    "river_t_junction": ("N", "E", "W"),
    "river_cross": ("N", "E", "S", "W"),
    "river_end": ("S",),
    "river_waterfall": ("N", "S"),
}
LAKE_SHORES = {
    "lake_water_shore_straight": build_lake_water_shore_straight,
    "lake_water_shore_inner": build_lake_water_shore_inner,
}
SHAPES = (*RIVER_EDGES, "lake_water_deep", *LAKE_SHORES)
REVERSIBLE = tuple(shape for shape in RIVER_EDGES if shape != "river_waterfall")
RIVER_SEEDS = dict(zip(REVERSIBLE, range(801, 806)))


def asset_path(root, shape):
    return root / f"envfx_{shape}.glb"


def water_columns(shape):
    """既存の水面断面を XZ（北は -Z）で取得する。"""
    if shape == "lake_water_deep":
        return np.ones((SIZE, SIZE), dtype=bool)
    if shape in LAKE_SHORES:
        surface = LAKE_SHORES[shape]()[:, ::-1, 7]
        return (surface >= LAKE_COLORS["water_deep"]) & (surface <= LAKE_COLORS["water_foam"])
    return np.array([
        [_river_sdf_channel((x + 0.5) / 12 - 1, 1 - (z + 0.5) / 12,
                            RIVER_EDGES[shape], 0.5) < 0 for z in range(SIZE)]
        for x in range(SIZE)
    ])


def legacy_water_path(shape):
    pack = "srpg_lakeside_20x20" if shape.startswith("lake_") else "srpg_terrain"
    return ROOT / "outputs" / pack / "glb" / f"{shape}.glb"


def _source_grid(shape):
    if shape == "lake_water_deep":
        return build_lake_water_deep()
    if shape in LAKE_SHORES:
        return LAKE_SHORES[shape]()
    if shape == "river_waterfall":
        return build_river_waterfall(SIZE, SIZE // 2)
    return build_river_tile(SIZE, SIZE // 2, RIVER_EDGES[shape], RIVER_SEEDS[shape])


def _load_source(shape, grid):
    path = legacy_water_path(shape)
    if path.is_file():
        return GLTF2().load(str(path))
    lake = shape.startswith("lake_")
    palette = make_lakeside_palette() if lake else make_srpg_palette()
    with TemporaryDirectory() as directory:
        path = Path(directory) / f"{shape}.glb"
        export_static_voxel_glb(grid, palette, path.with_suffix(".vox"), path, SIZE, SIZE // 2,
                                ao_strength=0.24 if lake else 0)
        return GLTF2().load(str(path))


def _water_parts(shape, grid, triangles, normals):
    # 面の内側のボクセルを参照し、アトラスの色や AO と独立に分類する。
    centers = (triangles.mean(axis=1) - normals * (0.5 / SIZE)) * SIZE
    x, y, z = np.floor(centers + SIZE / 2).astype(int).T
    source_y = SIZE - 1 - z
    slots = grid[x, source_y, y]
    palette = LAKE_COLORS if shape.startswith("lake_") else RIVER_COLORS
    prefix = "water_" if shape.startswith("lake_") else "wat_"
    water = np.isin(slots, [slot for name, slot in palette.items() if name.startswith(prefix)])
    surface = water & (normals[:, 1] > 0)
    curtain = np.zeros(len(triangles), dtype=bool)
    if shape == "river_waterfall":
        # 二層カーテンの前面・小さな段・穴の側面を動かす。水平な上下流水面は別扱い。
        surface &= (y == 8) | (y == 20)
        curtain = water & ~surface & (y >= 9) & (z >= SIZE - round(SIZE * 0.56) - 1) & (z <= 12)
    return np.select((surface, curtain), (1, 2), default=0)


def mesh_water(shape):
    grid = _source_grid(shape)
    glb = _load_source(shape, grid)
    primitive, = glb.meshes[0].primitives
    blob = glb.binary_blob()
    position, normal, uv = [_read_accessor_np(glb, blob, accessor) for accessor in
                            (primitive.attributes.POSITION, primitive.attributes.NORMAL, primitive.attributes.TEXCOORD_0)]
    triangles = _read_accessor_np(glb, blob, primitive.indices).reshape(-1, 3)
    parts = _water_parts(shape, grid, position[triangles], normal[triangles[:, 0]])
    buffers = []
    for part in range(3 if shape == "river_waterfall" else 2):
        vertices, indices = np.unique(triangles[parts == part], return_inverse=True)
        buffers.append((position[vertices], normal[vertices], uv[vertices], indices.ravel().tolist()))
    image = glb.images[glb.textures[glb.materials[primitive.material].pbrMetallicRoughness.baseColorTexture.index].source]
    view = glb.bufferViews[image.bufferView]
    return buffers, blob[view.byteOffset:view.byteOffset + view.byteLength]


def _write_sidecar(path, shape, semantics, reverse=False, merge_east=False):
    asset_id = path.stem + ("_merge_east" if merge_east else "_reverse" if reverse else "")
    data = {
        "schema_version": 1, "asset_id": asset_id, "material_class": "water", "voxel_density": SIZE,
        "parameters": {
            "water_shape": "river_t_merge_east" if merge_east else shape,
            "flow_speed_mps": 0.04 if shape.startswith("lake_") else 0.15,
            "flow_sign": -1 if reverse else 1, "wave_amp_m": 0, "shore_foam_width_m": 0.08,
        },
        "surface_bindings": [dict(semantic=name, mesh=0, primitive=i) for i, name in enumerate(semantics)],
        "anchors": [], "events": [],
    }
    if shape == "river_waterfall":
        for anchor, position, event in (
            ("waterfall_base", [0, -0.105, 0.10],
             dict(count=36, period=0.68, life=0.52, speed=0.83, gravity=-3.25, spread=0.36, seed_salt=7)),
            ("waterfall_lip", [0, 0.38, 0],
             dict(count=22, period=0.59, life=0.38, speed=0.42, gravity=-2.6, spread=0.27, seed_salt=19)),
        ):
            data["anchors"].append(dict(name=anchor, position=position))
            data["events"].append(dict(id=anchor, anchor=anchor, time=0, kind="spray", loop=True,
                                       radius=0.042, intensity=0.85, color=[0.72, 0.88, 0.96], **event))
    validate_envfx_sidecar(data, path)
    path.with_name(f"{asset_id}.envfx.json").write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")


def build_water_fixtures(root=FIXTURE_DIR):
    root.mkdir(parents=True, exist_ok=True)
    stats = {}
    for shape in SHAPES:
        path = asset_path(root, shape)
        semantics = ("solid_bank", "water_surface")
        if shape == "river_waterfall":
            semantics += ("waterfall_surface",)
        buffers, atlas = mesh_water(shape)
        write_palette_glb(path, buffers, semantics, atlas)
        _write_sidecar(path, shape, semantics)
        if shape in REVERSIBLE:
            _write_sidecar(path, shape, semantics, reverse=True)
        if shape == "river_t_junction":
            _write_sidecar(path, shape, semantics, merge_east=True)
        report = inspect_glb_deep(path)
        points = np.asarray([point for buffer in buffers for point in buffer[0]], dtype=np.float32)
        report.update(primitives=len(buffers), bbox=[points.min(axis=0).tolist(), points.max(axis=0).tolist()])
        bounds = ((-0.5, -0.5, -0.5),
                  (0.5, 0.5 if shape == "river_waterfall" else -4/24 if shape == "lake_water_deep" else 0, 0.5))
        if (report["khronos_errors"] or report["khronos_warnings"] or not report["normals_valid"]
                or not np.allclose(report["bbox"], bounds)):
            raise ValueError(f"{shape}: invalid fixture geometry: {report}")
        stats[shape] = report
    (root / "water_stats.json").write_text(json.dumps(stats, indent=2) + "\n", encoding="utf-8")
    return stats


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=FIXTURE_DIR)
    args = parser.parse_args()
    build_water_fixtures(args.out)
