"""OpenGL の投影・向き・接地を検証する手続き生成の GLB を作る。"""

import argparse
import json
from pathlib import Path
import struct


PEDESTAL = ((0, .05, 0), (.13, .05, .13), (128, 128, 128))
MARKERS = {
    "+X": ((.64, .36, 0), (.16, .055, .045), (255, 0, 0)),
    "+Y": ((0, 1.25, 0), (.055, .23, .055), (0, 255, 0)),
    "+Z": ((0, .68, .34), (.045, .045, .115), (0, 0, 255)),
    "tab": ((.32, .07, .46), (.065, .04, .08), (255, 255, 0)),
}


def make_axis_fixture(path):
    binary = bytearray()
    document = {
        "asset": {"version": "2.0"}, "scene": 0, "scenes": [{"nodes": [0]}],
        "nodes": [{"mesh": 0}], "meshes": [{"primitives": []}],
        "materials": [], "bufferViews": [], "accessors": [],
    }

    def accessor(rows, kind, bounds=False):
        offset = len(binary)
        for row in rows:
            binary.extend(struct.pack(f"<{len(row)}f", *row))
        views = document["bufferViews"]
        views.append({"buffer": 0, "byteOffset": offset, "byteLength": len(binary) - offset,
                      "target": 34962})
        accessors = document["accessors"]
        entry = {"bufferView": len(views) - 1, "componentType": 5126,
                 "count": len(rows), "type": kind}
        if bounds:
            # アクセサー境界は格納した float32 の実値を使う。
            values = list(struct.iter_unpack("<3f", binary[offset:]))
            entry["min"] = list(map(min, zip(*values)))
            entry["max"] = list(map(max, zip(*values)))
        accessors.append(entry)
        return len(accessors) - 1

    for name, (center, sizes, color) in {"pedestal": PEDESTAL, **MARKERS}.items():
        positions, normals = [], []
        for axis in range(3):
            u, v = (axis + 1) % 3, (axis + 2) % 3
            for sign in (-1, 1):
                for du, dv in [(-1, -1), (1, -1), (1, 1), (-1, -1), (1, 1), (-1, 1)]:
                    point, normal = list(center), [0, 0, 0]
                    point[axis] += sign * sizes[axis]
                    point[u] += sign * du * sizes[u]
                    point[v] += dv * sizes[v]
                    normal[axis] = sign
                    positions.append(point)
                    normals.append(normal)
        materials = document["materials"]
        document["meshes"][0]["primitives"].append({
            "attributes": {"POSITION": accessor(positions, "VEC3", bounds=True),
                           "NORMAL": accessor(normals, "VEC3")},
            "material": len(materials),
        })
        materials.append({"name": name, "pbrMetallicRoughness": {
            "baseColorFactor": [*(channel / 255 for channel in color), 1],
            "metallicFactor": 0,
        }})
    document["buffers"] = [{"byteLength": len(binary)}]
    metadata = json.dumps(document, separators=(",", ":")).encode("utf-8")
    metadata += b" " * (-len(metadata) % 4)
    path.parent.mkdir(parents=True, exist_ok=True)
    content = (struct.pack("<4sII", b"glTF", 2, 28 + len(metadata) + len(binary))
               + struct.pack("<I4s", len(metadata), b"JSON") + metadata
               + struct.pack("<I4s", len(binary), b"BIN\0") + binary)
    try:
        with path.open("xb") as output:
            output.write(content)
    except FileExistsError:
        if path.read_bytes() != content:
            raise


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=Path(__file__).resolve().parents[1]
                        / "outputs/sprites/_fixtures/axis_marker.glb")
    make_axis_fixture(parser.parse_args().out)
