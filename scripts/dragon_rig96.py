"""静止版の192×192格子を保ったまま、竜リグのプリミティブを分割する。"""

from dataclasses import replace

import numpy as np
from pygltflib import Accessor, Attributes, BufferView, GLTF2, Primitive

if __package__:
    from .dragon_rig import INDEX, _connect_labels, _partition, _source_layers
    from .procedural_dragon import _Sculpture
    from .run_phase6_mesh_opt import _read_accessor_np
else:
    from dragon_rig import INDEX, _connect_labels, _partition, _source_layers
    from procedural_dragon import _Sculpture
    from run_phase6_mesh_opt import _read_accessor_np


TILE_VOX = 96
MAX_VERTICES = 65535
RIGID_WEIGHT = np.array([1, 0, 0, 0], dtype=np.float32)
GEOMETRY = ("POSITION", "NORMAL", "TEXCOORD_0", "JOINTS_0", "WEIGHTS_0")


def build_parts96(bones):
    """静止版と同じ色配列と、各ボクセルの所有ボーン番号を返す。"""
    colors, stages = _source_layers()
    filled = colors != 0
    coords = np.nonzero(filled)
    labels = np.zeros_like(colors)
    centers = np.column_stack(coords) + 0.5
    # 原型座標で3ボクセルの差し込みを残す。造形自体は間引かない。
    cells = colors[coords]
    labels[coords] = _partition(centers, stages[coords], bones, cells, step=3)
    names = {bone["name"]: i for i, bone in enumerate(bones)}
    # 低解像度で隠れていた唇の端を、下顎本体の輪郭に沿って拾い直す。
    front = (labels[coords] == names["Head"]) & (centers[:, 1] < 30)
    front &= ~np.isin(cells, [INDEX[name] for name in ("bone_d", "bone", "bone_l")])
    points = centers[front]
    shell = _Sculpture()
    # procedural_dragon._head と同じ下顎の外殻と内側。
    shell.capsule((88, 48, 96), (87, 19, 73), 13, 10.5, 1, (1.05, 1, 0.56))
    shell.capsule((88, 44, 91), (87, 19, 76), 10, 8.9, 1, (1.08, 0.94, 0.43))
    sampled = tuple(np.searchsorted(edges, xyz) - 1 for edges, xyz in zip(shell.edges, points.T))
    at_lip = tuple(axis[front][shell.material[sampled] != 0] for axis in coords)
    labels[at_lip] = names["Jaw"]
    return colors, _connect_labels(labels, filled, len(bones))


def _index_batches(triangles):
    vertices, inverse = np.unique(triangles, return_inverse=True)
    if len(vertices) <= MAX_VERTICES:
        yield vertices, inverse.reshape(triangles.shape).astype("<u2")
    else:
        mid = len(triangles) // 2
        yield from _index_batches(triangles[:mid])
        yield from _index_batches(triangles[mid:])


def rigid_batches(triangles, joint):
    """三角形をボーン別に分け、各バッチで局所の16ビットインデックスを振る。"""
    joints = joint[triangles]
    owner = joints[:, 0]
    if np.any(joints != owner[:, None]):
        raise ValueError("異なるボーンをまたぐ三角形があります")
    for bone in np.unique(owner):
        yield from _index_batches(triangles[owner == bone])


def _pack_view(gltf, blob, data, target=None, stride=None):
    blob.extend(bytes(-len(blob) % 4))
    view = BufferView(buffer=0, byteOffset=len(blob), byteLength=len(data), target=target, byteStride=stride)
    blob.extend(data)
    gltf.bufferViews.append(view)
    return len(gltf.bufferViews) - 1


def _accessor(gltf, view, data, dtype, layout, bounds=False):
    kwargs = {}
    if bounds:
        kwargs = {"min": data.min(axis=0).tolist(), "max": data.max(axis=0).tolist()}
    gltf.accessors.append(Accessor(bufferView=view, componentType=dtype, count=len(data), type=layout, **kwargs))
    return len(gltf.accessors) - 1


def _keep_rig_buffers(gltf, blob, removed):
    """共有スキン・アニメーション・パレットを新しいバイナリに移す。"""
    source_accessors, source_views = gltf.accessors, gltf.bufferViews
    keep = {i for i in range(len(source_accessors)) if i not in removed}
    image_views = {image.bufferView for image in gltf.images}
    used_views = image_views | {source_accessors[i].bufferView for i in keep}
    mapping, accessors = {}, {}
    data = bytearray()
    gltf.accessors, gltf.bufferViews = [], []
    for i in sorted(used_views):
        view = source_views[i]
        offset = view.byteOffset or 0
        mapping[i] = _pack_view(gltf, data, blob[offset:offset + view.byteLength], view.target, view.byteStride)
    for i in sorted(keep):
        accessors[i] = len(gltf.accessors)
        gltf.accessors.append(replace(source_accessors[i], bufferView=mapping[source_accessors[i].bufferView]))
    for image in gltf.images:
        image.bufferView = mapping[image.bufferView]
    for skin in gltf.skins:
        skin.inverseBindMatrices = accessors[skin.inverseBindMatrices]
    for animation in gltf.animations:
        for sampler in animation.samplers:
            sampler.input, sampler.output = accessors[sampler.input], accessors[sampler.output]
    return data


def split_rigid_glb(source, destination):
    """Froxelの単一スキン付き出力を、同じノード上の複数プリミティブに束ね直す。"""
    gltf = GLTF2().load(str(source))
    mesh, = gltf.meshes
    original, = mesh.primitives
    blob = gltf.binary_blob()
    attr_ids = {name: getattr(original.attributes, name) for name in GEOMETRY}
    attributes = {name: _read_accessor_np(gltf, blob, index) for name, index in attr_ids.items()}
    if not np.all(attributes["WEIGHTS_0"] == RIGID_WEIGHT):
        raise ValueError("第1スロット以外にウェイトのある頂点が含まれています")
    indices = _read_accessor_np(gltf, blob, original.indices).reshape(-1, 3)
    joint = attributes["JOINTS_0"][:, 0]
    batches = list(rigid_batches(indices, joint))
    data = _keep_rig_buffers(gltf, blob, {*attr_ids.values(), original.indices})

    # 全頂点のウェイトは同じなので、同じ配列の先頭をプリミティブ間で共有できる。
    weights = np.tile(RIGID_WEIGHT, (max(len(vertices) for vertices, _ in batches), 1))
    weight_view = _pack_view(gltf, data, weights.tobytes(), 34962, stride=weights.strides[0])
    weight_accessors = {}
    mesh.primitives = []
    for vertices, indices in batches:
        primary = {}
        for name, dtype, code, layout in (
            ("POSITION", "<f4", 5126, "VEC3"),
            ("NORMAL", "<f4", 5126, "VEC3"),
            ("TEXCOORD_0", "<f4", 5126, "VEC2"),
            ("JOINTS_0", "u1", 5121, "VEC4"),
        ):
            values = attributes[name][vertices].astype(dtype, copy=False)
            view = _pack_view(gltf, data, values.tobytes(), 34962)
            primary[name] = _accessor(gltf, view, values, code, layout, bounds=name == "POSITION")
        count = len(vertices)
        if count not in weight_accessors:
            weight_accessors[count] = _accessor(gltf, weight_view, weights[:count], 5126, "VEC4")
        primary["WEIGHTS_0"] = weight_accessors[count]
        view = _pack_view(gltf, data, indices.tobytes(), 34963)
        index = _accessor(gltf, view, indices.ravel(), 5123, "SCALAR")
        mesh.primitives.append(Primitive(attributes=Attributes(**primary), indices=index,
                                         material=original.material, mode=original.mode))
    gltf.buffers[0].byteLength = len(data)
    gltf.set_binary_blob(bytes(data))
    gltf.save(str(destination))


def check_primitives(gltf):
    """最終バイナリのウェイトと局所インデックスを調べ、描画契約を保証する。"""
    largest = 0
    seen = set()
    data = gltf.binary_blob()
    for mesh in gltf.meshes:
        for primitive in mesh.primitives:
            a = primitive.attributes
            count = gltf.accessors[a.POSITION].count
            indices = _read_accessor_np(gltf, data, primitive.indices)
            joints = _read_accessor_np(gltf, data, a.JOINTS_0)[:, 0]
            weights = _read_accessor_np(gltf, data, a.WEIGHTS_0)
            if count > MAX_VERTICES or indices.dtype != np.uint16 or indices.max() >= count:
                raise ValueError("プリミティブの16ビットインデックス範囲を超えています")
            if not np.all(joints == joints[0]) or not np.all(weights == RIGID_WEIGHT):
                raise ValueError("プリミティブ内で剛体バインドが一致していません")
            seen.add(int(joints[0]))
            largest = max(largest, count)
    if seen != set(range(1, len(gltf.skins[0].joints))):
        raise ValueError("ジオメトリを持つボーンが不足しています")
    return largest
