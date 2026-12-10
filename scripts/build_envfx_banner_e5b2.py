"""城の旗を保護したまま風用素材と専用シーンを生成する。"""
import json
from pathlib import Path

import numpy as np
from pygltflib import GLTF2

from build_envfx_foliage_fixtures import append_leaf_accessor
from envfx_schema import ROOT, validate_envfx_sidecar
from run_phase6_mesh_opt import _read_accessor_np, inspect_glb_deep

SOURCE = ROOT / 'outputs/srpg_demon_castle_v2/glb/banner.glb'
OUT = ROOT / 'outputs/envfx/e5b2/banner'
PARAMS = dict(fixed_edge='top', fixed_y=32 / 24, release_m=0.8, max_angle_deg=3,
              stiffness=0.13, max_sway_m=0.08, seed=173,
              crown_pivot=[0, 32 / 24, 0], clusters=[[0, 32 / 24, 0]])


def build_banner(out=OUT):
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    dst = out / 'envfx_banner.glb'
    glb = GLTF2().load(str(SOURCE))
    primitive, = glb.meshes[0].primitives
    blob = bytearray(glb.binary_blob())
    positions = _read_accessor_np(glb, bytes(blob), primitive.attributes.POSITION)
    primitive.attributes.TEXCOORD_1 = append_leaf_accessor(glb, blob, np.zeros((len(positions), 2), dtype='<f4'))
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
    out = Path(out)
    ground = 'outputs/srpg_demon_castle_v2/glb/demon_floor.glb'
    floor = [f'{ground} {x} 0 {z} 0 1 0 0 0' for x in range(-3, 4) for z in range(-3, 4)]
    for name, path, suffix in (('static', SOURCE, ''), ('wind', dst, f' envfx={dst.stem}')):
        banner = f'{path.relative_to(ROOT).as_posix()} 0 0 0 0 1 1 0 0{suffix}'
        (out / f'close_{name}.scene').write_text('\n'.join([banner, *floor]) + '\n', encoding='utf-8')


if __name__ == '__main__':
    build_scenes(build_banner())
