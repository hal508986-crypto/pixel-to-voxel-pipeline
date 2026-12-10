"""麦 GLB と検証用シーンを既存素材から生成する。"""
import json
from pathlib import Path

import numpy as np
from pygltflib import GLTF2

from build_envfx_foliage_fixtures import append_leaf_accessor
from envfx_schema import ROOT, validate_envfx_sidecar
from run_phase6_mesh_opt import _read_accessor_np, inspect_glb_deep

SOURCE = ROOT / 'outputs/srpg_field_30x30/glb/tile_wheat_field.glb'
OUT = ROOT / 'outputs/envfx/e5b2/wheat'
PARAMS = dict(fixed_edge='ground', fixed_y=0, release_m=0.29, max_angle_deg=1.0,
              stiffness=0.13, max_sway_m=0.20, seed=173,
              crown_pivot=[0, 0, 0], clusters=[[0, 0, 0]])


def build_wheat(out=OUT):
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    dst = out / 'envfx_tile_wheat_field.glb'
    glb = GLTF2().load(str(SOURCE))
    primitive, = glb.meshes[0].primitives
    blob = bytearray(glb.binary_blob())
    position = _read_accessor_np(glb, bytes(blob), primitive.attributes.POSITION)
    primitive.attributes.TEXCOORD_1 = append_leaf_accessor(glb, blob, np.zeros((len(position), 2), dtype='<f4'))
    glb.buffers[0].byteLength = len(blob)
    glb.set_binary_blob(bytes(blob))
    glb.save_binary(str(dst))
    data = dict(schema_version=1, asset_id=dst.stem, material_class='foliage', voxel_density=24,
                parameters=dict(foliage=PARAMS), surface_bindings=[dict(mesh=0, primitive=0, semantic='foliage')],
                anchors=[], events=[])
    validate_envfx_sidecar(data, dst)
    dst.with_suffix('.envfx.json').write_text(json.dumps(data, indent=2) + '\n', encoding='utf-8')
    result = inspect_glb_deep(dst)
    if result['khronos_errors'] or result['khronos_warnings'] or not result['normals_valid']:
        raise ValueError(result)
    return dst


def build_scenes(dst, out=OUT):
    old = SOURCE.relative_to(ROOT).as_posix()
    new = dst.relative_to(ROOT).as_posix()
    for size, name in ((30, 'field_30x30_envfx_e5a.scene'), (60, 'field_60x60_envfx_e5b0.scene')):
        text = (ROOT / 'outputs/envfx/scenes' / name).read_text(encoding='utf-8')
        lines = [line.replace(old, new, 1) + f' envfx={dst.stem}' if line.startswith(old + ' ') else line
                 for line in text.splitlines()]
        (out / f'field_{size}.scene').write_text('\n'.join(lines) + '\n', encoding='utf-8')
    for name, path, suffix in (('static', old, ''), ('wind', new, f' envfx={dst.stem}')):
        lines = [f'{path} {x} 0 {z} 0 1 1 0 0{suffix}' for z in range(4) for x in range(4)]
        (out / f'close_{name}.scene').write_text('\n'.join(lines) + '\n', encoding='utf-8')


if __name__ == '__main__':
    build_scenes(build_wheat())
