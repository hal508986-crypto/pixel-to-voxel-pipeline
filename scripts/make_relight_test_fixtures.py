"""法線・線形深度を解析解で測定するための GLB を生成する。"""

import argparse
import json
from pathlib import Path
import struct

import numpy as np


BOX_COLORS = ((242, 68, 52), (85, 202, 98), (250, 195, 69),
              (125, 62, 164), (61, 129, 241), (54, 194, 192))
AXES = np.array([(1, 0, 0), (-1, 0, 0), (0, 1, 0), (0, -1, 0),
                 (0, 0, 1), (0, 0, -1)])
SPHERE_CENTER = np.array([0, .45, 0])
SPHERE_RADIUS = .45
RAMP_COLOR = (245, 116, 61)
STRETCH = (1, 2, .5)


class Fixture:
    def __init__(self):
        self.binary = bytearray()
        self.document = {
            "asset": {"version": "2.0"}, "scene": 0, "scenes": [{"nodes": [0]}],
            "nodes": [{"mesh": 0}], "meshes": [{"primitives": []}],
            "materials": [], "bufferViews": [], "accessors": [],
        }

    def accessor(self, rows, kind, component=5126, target=None, bounds=False):
        dtype = {5126: "<f4", 5123: "<u2", 5121: "u1"}[component]
        values = np.asarray(rows, dtype=dtype)
        self.binary.extend(b"\0" * (-len(self.binary) % 4))
        offset = len(self.binary)
        self.binary.extend(values.tobytes())
        view = {"buffer": 0, "byteOffset": offset, "byteLength": values.nbytes}
        if target:
            view["target"] = target
        views = self.document["bufferViews"]
        entry = {"bufferView": len(views), "componentType": component,
                 "count": len(values), "type": kind}
        if bounds:
            matrix = values.reshape(len(values), -1)
            entry.update(min=matrix.min(axis=0).tolist(), max=matrix.max(axis=0).tolist())
        views.append(view)
        accessors = self.document["accessors"]
        accessors.append(entry)
        return len(accessors) - 1

    def material(self, color):
        materials = self.document["materials"]
        materials.append({"pbrMetallicRoughness": {
            "baseColorFactor": [*(channel / 255 for channel in color), 1],
            "metallicFactor": 0,
        }})
        return len(materials) - 1

    def primitive(self, positions, normals, indices, material, skinned=False):
        attributes = {"POSITION": self.accessor(positions, "VEC3", target=34962, bounds=True),
                      "NORMAL": self.accessor(normals, "VEC3", target=34962)}
        if skinned:
            count = len(positions)
            attributes["JOINTS_0"] = self.accessor([(0, 0, 0, 0)] * count, "VEC4", 5121, 34962)
            attributes["WEIGHTS_0"] = self.accessor([(1, 0, 0, 0)] * count, "VEC4", target=34962)
        self.document["meshes"][0]["primitives"].append({
            "attributes": attributes, "material": material,
            "indices": self.accessor(indices, "SCALAR", 5123, 34963),
        })

    def face(self, positions, normal, color, skinned=False):
        normal = np.asarray(normal) / np.linalg.norm(normal)
        vertices = np.asarray(positions)
        if np.cross(vertices[1] - vertices[0], vertices[2] - vertices[0]) @ normal < 0:
            vertices = vertices[::-1]
        indices = [index for k in range(1, len(vertices) - 1) for index in (0, k, k + 1)]
        self.primitive(vertices, np.tile(normal, (len(vertices), 1)), indices, self.material(color), skinned)

    def write(self, path):
        self.binary.extend(b"\0" * (-len(self.binary) % 4))
        self.document["buffers"] = [{"byteLength": len(self.binary)}]
        data = json.dumps(self.document, separators=(",", ":")).encode("utf-8")
        data += b" " * (-len(data) % 4)
        glb = (struct.pack("<4sII", b"glTF", 2, 28 + len(data) + len(self.binary))
               + struct.pack("<I4s", len(data), b"JSON") + data
               + struct.pack("<I4s", len(self.binary), b"BIN\0") + self.binary)
        try:
            with path.open("xb") as output:
                output.write(glb)
        except FileExistsError:
            if path.read_bytes() != glb:
                raise


def face_axes(normal):
    axis = np.flatnonzero(normal)[0]
    u, v = np.eye(3)[[(axis + 1) % 3, (axis + 2) % 3]]
    return u * normal[axis], v


def box():
    fixture = Fixture()
    for normal, color in zip(AXES, BOX_COLORS, strict=True):
        u, v = face_axes(normal)
        vertices = [[0, .4, 0] + .4 * (normal + a * u + b * v)
                    for a, b in [(-1, -1), (1, -1), (1, 1), (-1, 1)]]
        fixture.face(vertices, normal, color)
    return fixture


def ramp(skinned=False):
    fixture = Fixture()
    left_back, right_back = (-.4, 0, -.4), (.4, 0, -.4)
    left_front, right_front = (-.4, 0, .4), (.4, 0, .4)
    left_top, right_top = (-.4, .8, -.4), (.4, .8, -.4)
    fixture.face([left_top, right_top, right_front, left_front], (0, 1, 1), RAMP_COLOR, skinned)
    fixture.face([left_back, left_front, left_top], (-1, 0, 0), BOX_COLORS[1], skinned)
    fixture.face([right_back, right_front, right_top], (1, 0, 0), BOX_COLORS[0], skinned)
    fixture.face([left_back, right_back, right_top, left_top], (0, 0, -1), BOX_COLORS[5], skinned)
    fixture.face([left_back, right_back, right_front, left_front], (0, -1, 0), BOX_COLORS[3], skinned)
    if skinned:
        doc = fixture.document
        doc["nodes"][0]["skin"] = 0
        doc["nodes"].append({"name": "StretchJoint"})
        doc["scenes"][0]["nodes"].append(1)
        doc["skins"] = [{"joints": [1], "inverseBindMatrices": fixture.accessor([np.eye(4)], "MAT4")}]
        doc["animations"] = [{
            "name": "Stretch",
            # raylib の 17 ms サンプリングでも終端の測定値が厳密に一致するよう保持する。
            "samplers": [{"input": fixture.accessor([0, .8, 1], "SCALAR", bounds=True),
                          "output": fixture.accessor([(1, 1, 1), STRETCH, STRETCH], "VEC3")}],
            "channels": [{"sampler": 0, "target": {"node": 1, "path": "scale"}}],
        }]
    return fixture


def sphere():
    fixture = Fixture()
    material = fixture.material((78, 176, 231))
    # 細分割した立方体を球へ投影し、穴や極の縮退を避ける。
    # raylib の 16 bit インデックスで扱えるよう各面を帯に分ける。
    divisions, strip = 320, 40
    coord = np.linspace(-1, 1, divisions + 1)
    stride = divisions + 1
    cells = np.arange(strip)[:, None] * stride + np.arange(divisions)
    indices = (cells[..., None] + [0, 1, stride + 1, 0, stride + 1, stride]).ravel()
    for normal in AXES:
        u, v = face_axes(normal)
        for start in range(0, divisions, strip):
            normals = (normal + coord[None, :, None] * u
                       + coord[start:start + strip + 1, None, None] * v).reshape(-1, 3)
            normals /= np.linalg.norm(normals, axis=1, keepdims=True)
            fixture.primitive(SPHERE_CENTER + SPHERE_RADIUS * normals, normals, indices, material)
    return fixture


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=Path(__file__).resolve().parents[1]
                        / "outputs/sprites/_fixtures")
    out = parser.parse_args().out
    out.mkdir(parents=True, exist_ok=True)
    for name, build in (("box", box), ("ramp", ramp), ("sphere", sphere),
                        ("skinned_stretch", lambda: ramp(skinned=True))):
        build().write(out / f"relight_{name}.glb")


if __name__ == "__main__":
    main()
