"""24 vox の鉱石・水晶・マグマを二つのプリミティブを持つ GLB に焼き込む。"""

import argparse
from io import BytesIO
import json
import struct

import numpy as np
import pygltflib
from PIL import Image

from envfx_schema import CONFIG_DIR, ROOT, validate_envfx_sidecar
from run_phase6_mesh_opt import _read_accessor_np, inspect_glb_deep


FIXTURE_DIR = ROOT / "outputs/envfx/fixtures"
SIZE = 24
ASSET_IDS = {"cobalt": "envfx_ore_cobalt", "amber": "envfx_ore_amber", "cyan": "envfx_crystal_cyan",
             "magma": "envfx_magma_tile"}
ROCK = ((40, 43, 57), (52, 57, 73), (65, 70, 87), (82, 88, 102), (103, 108, 120))
MAGMA_ROCK = ((31, 22, 27), (42, 26, 32), (51, 31, 37), (62, 35, 38), (78, 43, 39))
MAGMA_TOP = ((77, 37, 34), (106, 44, 32), (136, 54, 29), (156, 67, 30), (171, 82, 34))
# cave_lava_chasm.glb のシーン変換適用後の実測値。
MAGMA_BOTTOM_Y = -0.5
MAGMA_HEIGHT = 9
ORE = {
    "cobalt": ((23, 48, 99), (26, 76, 139), (24, 114, 169), (32, 150, 190), (92, 204, 217)),
    "amber": ((109, 44, 25), (145, 62, 27), (181, 90, 30), (209, 122, 37), (222, 162, 66)),
    "cyan": ((24, 79, 105), (28, 110, 134), (35, 142, 162), (51, 172, 192), (85, 194, 213)),
}
# 各岩盤の XZ 中心、半径、地層の底と天端、斜面で削る幅。
SLABS = (
    (11.5, 11.5, 9.5, 9.5, 0, 5, 4),
    (10.0, 12.0, 8.0, 9.0, 2, 9, 5),
    (9.0, 13.0, 7.0, 8.0, 6, 13, 5),
    (16.0, 8.0, 5.0, 6.0, 3, 10, 4),
    (16.0, 7.0, 5.0, 4.0, 8, 13, 3),
    (6.0, 5.0, 4.0, 3.0, 1, 7, 3),
)
# 結晶の根元、先端、柱の太さ。頂部の主晶と四方の短い晶を組み合わせる。
CRYSTALS = {
    "cobalt": (
        ((10, 8, 12), (13, 23, 10), 3.7), ((8, 8, 13), (5, 18, 15), 2.8),
        ((14, 6, 9), (19, 17, 6), 2.5), ((12, 5, 16), (15, 12, 20), 2.3),
        ((6, 3, 7), (3, 10, 4), 1.8),
    ),
    "amber": (
        ((12, 8, 13), (7, 23, 9), 2.4), ((13, 8, 11), (16, 22, 7), 2.3),
        ((15, 7, 14), (20, 19, 17), 2.1), ((10, 6, 16), (8, 14, 20), 1.7),
        ((17, 5, 9), (21, 12, 6), 1.5),
    ),
    "cyan": (
        ((10, 7, 12), (11, 23, 11), 3.0), ((13, 7, 12), (17, 20, 14), 2.5),
        ((8, 8, 11), (5, 17, 8), 2.1), ((9, 5, 16), (8, 14, 19), 2.0),
        ((15, 5, 9), (18, 13, 6), 1.6),
    ),
}


def shape_ore(variant):
    x, y, z = np.indices((SIZE,) * 3)
    grid = np.zeros(x.shape, dtype=np.uint8)
    for cx, cz, rx, rz, bottom, top, slope in SLABS:
        dx, dz = abs(x - cx), abs(z - cz)
        bevel = np.maximum(y - top + 3, 0) * (slope / 4)
        inside = ((dx <= rx - bevel) & (dz <= rz - bevel)
                  & (dx + dz <= rx + rz - slope - bevel) & (bottom <= y) & (y < top))
        # 水平の地層で色を揃え、同一平面を大きな矩形にまとめる。
        color = np.where(y < 5, 2, 3)
        grid[inside] = color[inside]

    # 交差する岩盤を残して表層の割れ目と埋没鉱脈を配置する。
    if variant != "cyan":
        seam = (y == 5) & (x >= 8) & (z >= 14) & (grid > 0)
        grid[seam] = 6

    for (bx, by, bz), (tx, ty, tz), width in CRYSTALS[variant]:
        progress = (y - by) / (ty - by)
        dx = x - (bx + (tx - bx) * progress)
        dz = z - (bz + (tz - bz) * progress)
        radius = width * np.clip((ty - y) / 3, 0.0, 1.0)
        facet = np.maximum.reduce((abs(dx), abs(dz), 0.72 * (abs(dx) + abs(dz))))
        inside = (progress >= 0) & (progress <= 1) & (facet <= radius)
        band = np.select([progress < 0.27, y < ty - 3], [0, 1], default=3)
        grid[inside] = (6 + band)[inside]
    if variant == "cyan":
        grid = _prune_crystal_spurs(grid)
    return _keep_main_body(grid)


def _six_neighbours(occupied):
    padded = np.pad(occupied, 1)
    return sum(np.roll(padded, shift, axis)
               for axis in range(3) for shift in (-1, 1))[1:-1, 1:-1, 1:-1]


def _prune_crystal_spurs(grid, peak_y=22):
    # 先端が 1 vox で細く垂れる結晶片を除く。主晶の頂部（peak_y 以上）は bbox 維持のため残す。
    below = np.indices(grid.shape)[1] < peak_y
    for _ in range(2):
        grid = np.where((grid >= 6) & (_six_neighbours(grid > 0) <= 2) & below, 0, grid)
    # 下が空いて 3 面以下でしか繋がらない薄い垂れ下がり片を、収束するまで（最大 3 回）落とす。
    for _ in range(3):
        empty_below = np.concatenate([np.ones_like(grid[:, :1]) == 1, grid[:, :-1] == 0], axis=1)
        fin = (grid >= 6) & empty_below & (_six_neighbours(grid > 0) <= 3) & below
        grid = np.where(fin, 0, grid)
    return grid


def _keep_main_body(grid):
    # 面で連結した最大の塊だけを残し、浮遊する 1 vox 級の粒を除く。
    occupied = grid > 0
    seen = np.zeros_like(occupied)
    best = []
    for start in map(tuple, np.argwhere(occupied)):
        if seen[start]:
            continue
        seen[start] = True
        stack, cells = [start], [start]
        while stack:
            cell = stack.pop()
            for axis in range(3):
                for step in (-1, 1):
                    other = list(cell)
                    other[axis] += step
                    other = tuple(other)
                    if 0 <= other[axis] < SIZE and occupied[other] and not seen[other]:
                        seen[other] = True
                        stack.append(other)
                        cells.append(other)
        if len(cells) > len(best):
            best = cells
    keep = np.zeros_like(occupied)
    keep[tuple(np.array(best).T)] = True
    return np.where(keep, grid, 0)


def greedy_rectangles(mask):
    for u, v in np.argwhere(mask):
        value = int(mask[u, v])
        if not value:
            continue
        end_v = v + 1
        while end_v < SIZE and mask[u, end_v] == value:
            end_v += 1
        end_u = u + 1
        while end_u < SIZE and np.all(mask[end_u, v:end_v] == value):
            end_u += 1
        mask[u:end_u, v:end_v] = 0
        yield u, v, end_u, end_v, value


def _exposed_colors(grid, axis, sign):
    # 空間を一層広げて隣接を取る。岩と鉱石を同じ占有グリッドで判定する。
    oriented = np.moveaxis(grid, (axis, (axis + 1) % 3, (axis + 2) % 3), (0, 1, 2))
    solid = np.pad(oriented != 0, 1)
    front = solid[1 + sign:1 + sign + SIZE]
    exposed = (oriented > 0) & ~front[:, 1:-1, 1:-1]
    # 露出面の外側リングで遮蔽を数え、同じ色と AO 段階の面をマージする。
    neighbours = np.zeros_like(oriented)
    for du, dv in ((-1, 0), (1, 0), (0, -1), (0, 1), (-1, -1), (-1, 1), (1, -1), (1, 1)):
        neighbours += front[:, 1 + du:1 + du + SIZE, 1 + dv:1 + dv + SIZE]
    # 一つの凹部と、明瞭に遮蔽される凹部の二段階だけを使う。
    ao = ((neighbours >= 6) & (oriented <= 5)).astype(int)
    return np.where(exposed, 4 * (oriented.astype(int) - 1) + ao + 1, 0)


def shape_magma():
    grid = np.zeros((SIZE,) * 3, dtype=np.uint8)
    grid[:, :MAGMA_HEIGHT, :] = np.repeat((1, 2, 3, 2, 4), (2, 2, 2, 2, 1))[None, :, None]
    x, z = np.indices((SIZE, SIZE))
    # OFF 用に太い温度帯を焼く。上面の形状は全セルで同じ高さ。
    bands = ((x // 6 + z // 4 + (z // 8) * (x // 8)) % 5).astype(np.uint8)
    return grid, 6 + bands


def mesh_surfaces(grid, magma_top=None, bottom_y=0):
    surfaces = [([], [], [], []), ([], [], [], [])]
    for axis in range(3):
        u_axis, v_axis = (axis + 1) % 3, (axis + 2) % 3
        for sign in (-1, 1):
            normal = [int(i == axis) * sign for i in range(3)]
            masks = _exposed_colors(grid, axis, sign)
            if magma_top is not None and axis == 1 and sign == 1:
                # Y 面のマスク軸順序は Z, X。
                masks[MAGMA_HEIGHT - 1] = 4 * (magma_top.T - 1) + 1
            for plane, mask in enumerate(masks):
                for u, v, end_u, end_v, value in greedy_rectangles(mask):
                    vertices, normals, uv, indices = surfaces[(value - 1) // 20]
                    corners = [(u, v), (end_u, v), (end_u, end_v), (u, end_v)]
                    if sign < 0:
                        corners.reverse()
                    start = len(vertices)
                    for corner_u, corner_v in corners:
                        point = [0, 0, 0]
                        point[axis] = plane + (sign > 0)
                        point[u_axis], point[v_axis] = corner_u, corner_v
                        px, py, pz = point
                        vertices.append(((px - SIZE / 2) / SIZE, py / SIZE + bottom_y, (pz - SIZE / 2) / SIZE))
                        normals.append(normal)
                        uv.append(((value - 0.5) / 40, 0.5))
                    indices.extend(start + i for i in (0, 1, 2, 0, 2, 3))
    return surfaces


def _palette_png(variant):
    colors = MAGMA_ROCK + MAGMA_TOP if variant == "magma" else ROCK + ORE[variant]
    palette = [tuple(round(channel * scale) for channel in color)
               for color in colors for scale in (1, 0.91, 0.81, 0.70)]
    image = Image.new("RGB", (len(palette), 1))
    image.putdata(palette)
    stream = BytesIO()
    image.save(stream, format="PNG")
    return stream.getvalue()


def _chunk(payload, kind, padding):
    payload += padding * (-len(payload) % 4)
    return struct.pack("<I4s", len(payload), kind) + payload


def write_fixture(path, variant):
    if variant == "magma":
        grid, top = shape_magma()
        surfaces = mesh_surfaces(grid, top, MAGMA_BOTTOM_Y)
    else:
        surfaces = mesh_surfaces(shape_ore(variant))
    write_palette_glb(path, surfaces, fixture_semantics(variant), _palette_png(variant))


def write_palette_glb(path, surfaces, semantics, palette_png):
    payload = bytearray()
    views, accessors = [], []

    def view(data, **fields):
        payload.extend(b"\0" * (-len(payload) % 4))
        views.append(dict(buffer=0, byteOffset=len(payload), byteLength=len(data), **fields))
        payload.extend(data)
        return len(views) - 1

    def accessor(values, kind, index=False, bounds=False):
        array = np.asarray(values, dtype="<u2" if index else "<f4")
        field = dict(bufferView=view(array.tobytes(), target=34963 if index else 34962),
                     componentType=5123 if index else 5126, count=len(array), type=kind)
        if bounds:
            field.update(min=array.min(axis=0).tolist(), max=array.max(axis=0).tolist())
        accessors.append(field)
        return len(accessors) - 1

    primitives = []
    for material, (vertices, normals, uv, indices) in enumerate(surfaces):
        if not indices or max(indices) >= 65535:
            raise ValueError("fixture indices exceed the usable u16 range or are empty")
        attributes = dict(POSITION=accessor(vertices, "VEC3", bounds=True),
                          NORMAL=accessor(normals, "VEC3"), TEXCOORD_0=accessor(uv, "VEC2"))
        primitives.append(dict(attributes=attributes, indices=accessor(indices, "SCALAR", index=True),
                               material=material, mode=4))

    image = view(palette_png)
    doc = {
        "asset": {"version": "2.0", "generator": "pixel-to-voxel-pipeline"},
        "scene": 0, "scenes": [{"nodes": [0]}], "nodes": [{"mesh": 0}],
        "meshes": [{"name": path.stem, "primitives": primitives}],
        "materials": [{"name": name, "pbrMetallicRoughness": {
            "baseColorTexture": {"index": 0}, "metallicFactor": 0, "roughnessFactor": 1,
        }} for name in semantics],
        "samplers": [{"magFilter": 9728, "minFilter": 9728, "wrapS": 33071, "wrapT": 33071}],
        "textures": [{"sampler": 0, "source": 0}],
        "images": [{"bufferView": image, "mimeType": "image/png"}],
        "accessors": accessors, "bufferViews": views, "buffers": [{"byteLength": len(payload)}],
    }
    body = _chunk(json.dumps(doc, separators=(",", ":")).encode("utf-8"), b"JSON", b" ")
    body += _chunk(bytes(payload), b"BIN\0", b"\0")
    path.write_bytes(struct.pack("<4sII", b"glTF", 2, len(body) + 12) + body)


def fixture_semantics(variant):
    if variant == "magma":
        return ("solid_rock", "magma_surface")
    return ("solid_rock", "emissive_crystal" if variant == "cyan" else "emissive_ore")


def verify_fixture(path, variant):
    report = inspect_glb_deep(path)
    gltf = pygltflib.GLTF2().load(str(path))
    blob = gltf.binary_blob()
    primitives = gltf.meshes[0].primitives
    positions = []
    max_index = 0
    semantics = fixture_semantics(variant)
    if len(gltf.meshes) != 1 or len(primitives) != len(semantics):
        raise ValueError(f"{path.name}: expected one mesh and two primitives")
    if len(gltf.textures) != 1:
        raise ValueError(f"{path.name}: expected one shared palette texture")
    sampler = gltf.samplers[gltf.textures[0].sampler]
    if (sampler.minFilter, sampler.magFilter, sampler.wrapS, sampler.wrapT) != (9728, 9728, 33071, 33071):
        raise ValueError(f"{path.name}: palette must use NEAREST and CLAMP_TO_EDGE")
    for primitive, semantic in zip(primitives, semantics):
        if (gltf.materials[primitive.material].name != semantic or primitive.attributes.NORMAL is None
                or gltf.accessors[primitive.indices].componentType != 5123):
            raise ValueError(f"{path.name}: invalid {semantic} primitive")
        points = _read_accessor_np(gltf, blob, primitive.attributes.POSITION)
        indices = _read_accessor_np(gltf, blob, primitive.indices)
        highest = int(indices.max())
        if highest >= min(len(points), 65535):
            raise ValueError(f"{path.name}: u16 index out of bounds")
        max_index = max(max_index, highest)
        positions.append(points)
    points = np.concatenate(positions)
    bbox = np.stack((points.min(0), points.max(0)))
    if variant == "magma":
        bounds = ((-0.5, MAGMA_BOTTOM_Y, -0.5), (0.5, MAGMA_BOTTOM_Y + MAGMA_HEIGHT / SIZE, 0.5))
        min_tris, max_tris = 50, 300
    else:
        bounds = ((-10 / SIZE, 0, -10 / SIZE), (10 / SIZE, 1, 10 / SIZE))
        min_tris, max_tris = 1, 1500
    if (report["khronos_errors"] or report["khronos_warnings"] or not report["normals_valid"]
            or not np.allclose(bbox, bounds, atol=1e-6)
            or not min_tris <= report["triangles"] <= max_tris or not report["glb_bytes"]):
        raise ValueError(f"{path.name}: invalid geometry: {report}, bbox={bbox.tolist()}")
    config = CONFIG_DIR / path.with_suffix(".envfx.json").name
    sidecar = json.loads(config.read_text(encoding="utf-8"))
    validate_envfx_sidecar(sidecar, path)
    bindings = [{"mesh": 0, "primitive": i, "semantic": name} for i, name in enumerate(semantics)]
    if (sidecar["surface_bindings"] != bindings or sidecar["asset_id"] != path.stem
            or sidecar["voxel_density"] != SIZE):
        raise ValueError(f"{path.name}: invalid sidecar metadata or binding order")
    return report | {"bbox": bbox.tolist(), "max_index": max_index}


def build_fixtures():
    FIXTURE_DIR.mkdir(parents=True, exist_ok=True)
    report = {}
    for variant, asset_id in ASSET_IDS.items():
        path = FIXTURE_DIR / f"{asset_id}.glb"
        write_fixture(path, variant)
        report[path.stem] = verify_fixture(path, variant)
    (FIXTURE_DIR / "stats.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.parse_args()
    print(json.dumps(build_fixtures(), indent=2))


if __name__ == "__main__":
    main()
