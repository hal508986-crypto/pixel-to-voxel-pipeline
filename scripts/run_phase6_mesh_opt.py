"""Phase 6: Game Mesh Optimization Benchmark & Official Khronos glTF 2.0 Validation.

Compares mesh conversion strategies on:
  A. Rigged & Animated Character (phase5_female_swordsman_rigged.vox — 19 bones, 18 objects, 3 clips):
     1. naive_cube          : Every voxel emitted as a 6-face, 12-triangle cube (NO internal face culling)
     2. culling_single      : Internal Face Culling only (merge=false, splitObjects=false, rigged)
     3. culling_split       : Internal Face Culling only (merge=false, splitObjects=true, rigged)
     4. greedy_single       : Greedy Meshing + Palette Texture (merge=true, splitObjects=false, rigged — 1 draw call!)
     5. greedy_split        : Greedy Meshing + Palette Texture (merge=true, splitObjects=true, rigged — 18 draw calls)
     6. greedy_vcolor       : Greedy Meshing + Vertex Colors COLOR_0 (merge=true, vertexColors=true, rigged — 0 texture bytes!)
     7. greedy_ao           : Greedy Meshing + Baked Vertex AO (merge=true, aoStrength=0.55, aoRadius=3, rigged)
     8. color_atlas_static  : Cross-Palette Greedy Meshing + Color Atlas (merge=true, colorAtlas=true on unrigged copy)
     9. lod_32px_static     : 32px Half-Resolution LOD simplification (1/2 grid resolution for 100-1000 instance crowds!)

  B. Static Game Prop (chest_64px_G_hull.vox — 59,928 voxels):
     1. naive_cube          : 59,928 x 12 = 719,136 triangles!
     2. culling_only        : Exposed faces only (merge=false)
     3. greedy_palette      : Greedy Meshing + Palette Texture (merge=true)
     4. greedy_vcolor       : Greedy Meshing + Vertex Colors (merge=true, vertexColors=true)
     5. greedy_color_atlas  : Cross-Palette Greedy Meshing + Color Atlas (merge=true, colorAtlas=true)
     6. greedy_atlas_baked  : Cross-Palette Greedy + Ray-traced Unlit Bake (merge=true, colorAtlas=true, bake=true)

Verifies for EVERY GLB:
  - Triangles, vertices, draw calls (primitives), materials, texture bytes, GLB file size
  - Normals validity (unit length, no NaN, finite bounds)
  - Color preservation (visual MAE vs culling baseline rendered via froxel preview --glb)
  - Bone-boundary integrity (checks EVERY triangle in rigged GLBs: all 3 vertices of every triangle MUST belong to the EXACT SAME bone with weight=1.0 -> proves Greedy Meshing NEVER merges faces across different bones!)
  - Official Khronos glTF 2.0 Validator (`gltf-validator` npm WASM): errors & warnings count!
"""

from __future__ import annotations

import json
import shutil
import struct
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
import pygltflib
import trimesh
from PIL import Image, ImageDraw

sys.path.insert(0, str(Path(__file__).resolve().parent))
from phase4_optimizer import load_vox_objects_via_mcp
from run_phase3_parts_layers import FroxelMcpClient
from vox_io import read_vox

PROJECT_ROOT = Path(__file__).resolve().parent.parent
FROXEL_EXE = PROJECT_ROOT / "external" / "froxel-bin" / "v0.4.0" / "froxel-0.4.0-windows-x64" / "froxel.exe"
VALIDATOR_DIR = PROJECT_ROOT / "external" / "gltf-validator"


def run_froxel(cmd: List[str]) -> Tuple[int, str, str, float]:
    t0 = time.perf_counter()
    with tempfile.TemporaryFile(mode="w+t", encoding="utf-8") as fout, tempfile.TemporaryFile(mode="w+t", encoding="utf-8") as ferr:
        proc = subprocess.Popen(cmd, stdout=fout, stderr=ferr, text=True)
        proc.wait()
        ms = round((time.perf_counter() - t0) * 1000.0, 2)
        fout.seek(0)
        ferr.seek(0)
        return proc.returncode, fout.read(), ferr.read(), ms


def build_naive_cube_glb(vox_path: Path, out_glb: Path, is_multi_object: bool = True) -> Dict[str, Any]:
    """Emit Naive Cube Mesh GLB: every single solid voxel becomes 6 faces (24 verts, 12 tris) with NO culling."""
    t0 = time.perf_counter()
    if is_multi_object:
        part_grids, palette = load_vox_objects_via_mcp(vox_path)
        coords_list = []
        slots_list = []
        for g in part_grids.values():
            xs, ys, zs = np.nonzero(g)
            if len(xs) > 0:
                coords_list.append(np.stack([xs, ys, zs], axis=1))
                slots_list.append(g[xs, ys, zs])
        coords = np.concatenate(coords_list, axis=0).astype(np.float32)
        slots = np.concatenate(slots_list, axis=0)
    else:
        g, palette, origin = read_vox(vox_path)
        xs, ys, zs = np.nonzero(g)
        coords = np.stack([xs + origin[0], ys + origin[1], zs + origin[2]], axis=1).astype(np.float32)
        slots = g[xs, ys, zs]

    n_vox = len(slots)
    # Unit cube template (24 verts, 12 tris) in glTF Y-up (x, z, -y) where voxel (vx, vy, vz) -> x in [vx,vx+1], y in [vz,vz+1], z in [-vy-1,-vy]
    cube_pos = np.array([
        # +X
        [1,0,0],[1,1,0],[1,1,-1],[1,0,-1],
        # -X
        [0,0,-1],[0,1,-1],[0,1,0],[0,0,0],
        # +Y (up = +Z vox)
        [0,1,0],[0,1,-1],[1,1,-1],[1,1,0],
        # -Y (down)
        [0,0,-1],[0,0,0],[1,0,0],[1,0,-1],
        # +Z (front = -Y vox)
        [0,0,0],[1,0,0],[1,1,0],[0,1,0],
        # -Z (back = +Y vox)
        [1,0,-1],[0,0,-1],[0,1,-1],[1,1,-1],
    ], dtype=np.float32)
    cube_nrm = np.repeat(
        np.array([[1,0,0],[-1,0,0],[0,1,0],[0,-1,0],[0,0,1],[0,0,-1]], dtype=np.float32),
        4, axis=0,
    )
    cube_idx = np.array([
        0,1,2, 0,2,3,  4,5,6, 4,6,7,  8,9,10, 8,10,11,
        12,13,14, 12,14,15,  16,17,18, 16,18,19,  20,21,22, 20,22,23,
    ], dtype=np.uint32)

    # glTF origins of each voxel: (vx, vz, -vy)
    origins = np.stack([coords[:, 0], coords[:, 2], -coords[:, 1]], axis=1)  # (N, 3)
    positions = (origins[:, None, :] + cube_pos[None, :, :]).reshape(-1, 3).astype(np.float32)
    normals = np.broadcast_to(cube_nrm[None, :, :], (n_vox, 24, 3)).reshape(-1, 3).astype(np.float32)

    pal_lut = np.zeros((256, 4), dtype=np.float32)
    for idx, (r, g_c, b) in enumerate(palette[:255]):
        # Convert sRGB -> linear for glTF COLOR_0
        lin = [((c / 255.0) ** 2.2) for c in (r, g_c, b)]
        pal_lut[idx + 1] = [lin[0], lin[1], lin[2], 1.0]
    vcolors = np.repeat(pal_lut[slots], 24, axis=0).astype(np.float32)

    base_offsets = (np.arange(n_vox, dtype=np.uint32) * 24)[:, None]
    indices = (base_offsets + cube_idx[None, :]).reshape(-1).astype(np.uint32)

    # Pack valid glTF 2.0 binary GLB
    pos_b = positions.tobytes()
    nrm_b = normals.tobytes()
    col_b = vcolors.tobytes()
    idx_b = indices.tobytes()
    bin_blob = pos_b + nrm_b + col_b + idx_b

    pos_min = positions.min(axis=0).tolist()
    pos_max = positions.max(axis=0).tolist()
    n_verts = int(len(positions))
    n_inds = int(len(indices))

    o_pos = 0
    o_nrm = o_pos + len(pos_b)
    o_col = o_nrm + len(nrm_b)
    o_idx = o_col + len(col_b)

    gltf = pygltflib.GLTF2(
        asset=pygltflib.Asset(version="2.0", generator="pixel-to-voxel-naive-cube"),
        scene=0,
        scenes=[pygltflib.Scene(nodes=[0])],
        nodes=[pygltflib.Node(name="naive_cube_mesh", mesh=0)],
        materials=[pygltflib.Material(pbrMetallicRoughness=pygltflib.PbrMetallicRoughness(metallicFactor=0.0, roughnessFactor=0.9))],
        meshes=[pygltflib.Mesh(primitives=[pygltflib.Primitive(
            attributes=pygltflib.Attributes(POSITION=0, NORMAL=1, COLOR_0=2),
            indices=3,
            material=0,
        )])],
        accessors=[
            pygltflib.Accessor(bufferView=0, componentType=pygltflib.FLOAT, count=n_verts, type=pygltflib.VEC3, min=pos_min, max=pos_max),
            pygltflib.Accessor(bufferView=1, componentType=pygltflib.FLOAT, count=n_verts, type=pygltflib.VEC3),
            pygltflib.Accessor(bufferView=2, componentType=pygltflib.FLOAT, count=n_verts, type=pygltflib.VEC4),
            pygltflib.Accessor(bufferView=3, componentType=pygltflib.UNSIGNED_INT, count=n_inds, type=pygltflib.SCALAR),
        ],
        bufferViews=[
            pygltflib.BufferView(buffer=0, byteOffset=o_pos, byteLength=len(pos_b), target=pygltflib.ARRAY_BUFFER),
            pygltflib.BufferView(buffer=0, byteOffset=o_nrm, byteLength=len(nrm_b), target=pygltflib.ARRAY_BUFFER),
            pygltflib.BufferView(buffer=0, byteOffset=o_col, byteLength=len(col_b), target=pygltflib.ARRAY_BUFFER),
            pygltflib.BufferView(buffer=0, byteOffset=o_idx, byteLength=len(idx_b), target=pygltflib.ELEMENT_ARRAY_BUFFER),
        ],
        buffers=[pygltflib.Buffer(byteLength=len(bin_blob))],
    )
    gltf.set_binary_blob(bin_blob)
    out_glb.parent.mkdir(parents=True, exist_ok=True)
    gltf.save_binary(str(out_glb))
    return {"voxels": n_vox, "export_ms": round((time.perf_counter() - t0) * 1000.0, 2)}


def run_khronos_validator(glb_path: Path) -> Dict[str, Any]:
    """Run official Khronos Group gltf-validator on a GLB file."""
    script = (
        "const fs=require('fs'), v=require('gltf-validator');"
        "const buf=fs.readFileSync(process.argv[1]);"
        "v.validateBytes(new Uint8Array(buf)).then(r=>console.log(JSON.stringify({"
        "numErrors:r.issues.numErrors, numWarnings:r.issues.numWarnings, numInfos:r.issues.numInfos,"
        "sampleErrors:r.issues.messages.filter(m=>m.severity===0).slice(0,5),"
        "sampleWarnings:r.issues.messages.filter(m=>m.severity===1).slice(0,5)"
        "}))).catch(e=>{console.error(e);process.exit(1);});"
    )
    res = subprocess.run(
        ["node", "-e", script, str(glb_path)],
        cwd=str(VALIDATOR_DIR),
        capture_output=True, text=True, check=True,
    )
    return json.loads(res.stdout)


def _read_accessor_np(gltf: pygltflib.GLTF2, bin_data: bytes, acc_idx: int) -> np.ndarray:
    acc = gltf.accessors[acc_idx]
    bv = gltf.bufferViews[acc.bufferView]
    comp_map = {5120: np.int8, 5121: np.uint8, 5122: np.int16, 5123: np.uint16, 5125: np.uint32, 5126: np.float32}
    type_cnt = {"SCALAR": 1, "VEC2": 2, "VEC3": 3, "VEC4": 4, "MAT4": 16}
    dtype = comp_map[acc.componentType]
    comps = type_cnt[acc.type]
    offset = (bv.byteOffset or 0) + (acc.byteOffset or 0)
    arr = np.frombuffer(bin_data, dtype=dtype, count=acc.count * comps, offset=offset)
    return arr.reshape(acc.count, comps) if comps > 1 else arr


def inspect_glb_deep(glb_path: Path) -> Dict[str, Any]:
    """Deep glTF 2.0 inspection: geometry, textures, normals, bone-boundary integrity, and Khronos validation."""
    gltf = pygltflib.GLTF2().load(str(glb_path))
    bin_data = gltf.binary_blob()

    total_tris = 0
    total_verts = 0
    draw_calls = 0
    normal_max_err = 0.0
    normals_finite = True
    cross_bone_tris = 0
    non_rigid_verts = 0
    has_skin_attrs = False

    for mesh in gltf.meshes:
        for prim in mesh.primitives:
            draw_calls += 1
            pos = _read_accessor_np(gltf, bin_data, prim.attributes.POSITION)
            total_verts += len(pos)
            inds = _read_accessor_np(gltf, bin_data, prim.indices) if prim.indices is not None else np.arange(len(pos))
            tris = inds.reshape(-1, 3)
            total_tris += len(tris)

            if prim.attributes.NORMAL is not None:
                nrm = _read_accessor_np(gltf, bin_data, prim.attributes.NORMAL)
                if not np.isfinite(nrm).all():
                    normals_finite = False
                else:
                    lens = np.linalg.norm(nrm, axis=1)
                    normal_max_err = max(normal_max_err, float(np.abs(lens - 1.0).max()))

            if getattr(prim.attributes, "JOINTS_0", None) is not None and getattr(prim.attributes, "WEIGHTS_0", None) is not None:
                has_skin_attrs = True
                j0 = _read_accessor_np(gltf, bin_data, prim.attributes.JOINTS_0)
                w0 = _read_accessor_np(gltf, bin_data, prim.attributes.WEIGHTS_0)
                # Rigid binding check: dominant weight == 1.0 and others == 0.0
                max_w = w0.max(axis=1)
                non_rigid_verts += int((np.abs(max_w - 1.0) > 1e-4).sum())
                dom_joint = j0[np.arange(len(j0)), np.argmax(w0, axis=1)]
                # Check EVERY triangle: all 3 vertices must belong to the EXACT SAME bone!
                tj = dom_joint[tris]
                cross = ~((tj[:, 0] == tj[:, 1]) & (tj[:, 1] == tj[:, 2]))
                cross_bone_tris += int(cross.sum())

    # Measure embedded texture payload bytes
    texture_bytes = 0
    texture_dims = []
    for img in (gltf.images or []):
        if img.bufferView is not None:
            bv = gltf.bufferViews[img.bufferView]
            texture_bytes += int(bv.byteLength)
            raw = bin_data[bv.byteOffset : bv.byteOffset + bv.byteLength]
            try:
                from io import BytesIO
                im = Image.open(BytesIO(raw))
                texture_dims.append([im.width, im.height])
            except Exception:
                pass

    khronos = run_khronos_validator(glb_path)

    return {
        "glb_bytes": glb_path.stat().st_size,
        "triangles": total_tris,
        "vertices": total_verts,
        "draw_calls": draw_calls,
        "materials": len(gltf.materials or []),
        "textures": len(gltf.textures or []),
        "texture_bytes": texture_bytes,
        "texture_dims": texture_dims,
        "normals_valid": normals_finite and (normal_max_err < 1e-3),
        "normal_max_len_err": round(normal_max_err, 6),
        "rig_compatible": (len(gltf.skins or []) > 0) and has_skin_attrs and (len(gltf.animations or []) > 0),
        "skins": len(gltf.skins or []),
        "animations": [a.name for a in (gltf.animations or [])],
        "cross_bone_merged_triangles": cross_bone_tris,
        "non_rigid_vertices": non_rigid_verts,
        "khronos_errors": khronos["numErrors"],
        "khronos_warnings": khronos["numWarnings"],
        "khronos_sample_warnings": khronos["sampleWarnings"],
    }


def render_glb_preview(glb_path: Path, out_png: Path, yaw: float = -45.0, pitch: float = 28.0, size: int = 384) -> np.ndarray:
    """Render an exported GLB directly via Froxel preview --glb and return RGBA numpy array."""
    out_png.parent.mkdir(parents=True, exist_ok=True)
    rc, _, err, _ = run_froxel([
        str(FROXEL_EXE), "run", "preview",
        "--glb", str(glb_path),
        "--path", str(out_png),
        "--yaw", str(yaw), "--pitch", str(pitch),
        "--orthographic", "true",
        "--width", str(size), "--height", str(size),
        "--background", "#ff00ff", "--antialias", "false",
    ])
    if rc != 0:
        raise RuntimeError(f"preview --glb failed on {glb_path}: {err}")
    return np.asarray(Image.open(out_png).convert("RGBA"))


def color_mae_vs_ref(img_a: np.ndarray, ref_a: np.ndarray) -> float:
    """Mean RGB absolute error across foreground pixels (non-magenta)."""
    def fg(arr: np.ndarray) -> np.ndarray:
        return ~((arr[:, :, 0] > 245) & (arr[:, :, 1] < 10) & (arr[:, :, 2] > 245))
    ov = fg(img_a) & fg(ref_a)
    if not ov.any():
        return float("nan")
    return round(float(np.abs(img_a[ov, :3].astype(np.float32) - ref_a[ov, :3].astype(np.float32)).mean()), 3)


def make_unrigged_copy(src_vox: Path, dst_vox: Path) -> Path:
    """Create a static unrigged copy (removing bones/clips) so Froxel colorAtlas can be benchmarked cleanly."""
    client = FroxelMcpClient()
    try:
        client.call("open_file", {"path": str(src_vox)})
        clips = client.call("list_clips", {}).get("clips", [])
        for c in clips:
            client.call("remove_clip", {"name": c["name"]})
        bones = client.call("list_bones", {}).get("bones", [])
        for b in reversed(bones):
            client.call("remove_bone", {"name": b["name"]})
        client.call("save_file", {"path": str(dst_vox)})
    finally:
        client.close()
    return dst_vox


def make_32px_lod_copy(src_vox: Path, dst_vox: Path) -> Path:
    """Downsample a 64px voxel model by 2x into a 32px LOD static .vox for crowd/distance LOD comparison."""
    part_grids, palette = load_vox_objects_via_mcp(src_vox)
    full = np.zeros((64, 64, 64), dtype=np.uint8)
    for g in part_grids.values():
        m = g > 0
        full[m] = g[m]
    # 2x2x2 majority block downsample
    lod = np.zeros((32, 32, 32), dtype=np.uint8)
    for x in range(32):
        for y in range(32):
            for z in range(32):
                blk = full[x*2:x*2+2, y*2:y*2+2, z*2:z*2+2]
                nz = blk[blk > 0]
                if len(nz) >= 3:
                    u, c = np.unique(nz, return_counts=True)
                    lod[x, y, z] = int(u[int(np.argmax(c))])
    from vox_io import write_vox
    write_vox(dst_vox, lod, palette)
    return dst_vox


def main() -> None:
    out_dir = PROJECT_ROOT / "outputs" / "glb" / "phase6"
    exp_dir = PROJECT_ROOT / "experiments" / "phase6_mesh"
    rend_dir = PROJECT_ROOT / "outputs" / "renders" / "phase6"
    out_dir.mkdir(parents=True, exist_ok=True)
    exp_dir.mkdir(parents=True, exist_ok=True)
    rend_dir.mkdir(parents=True, exist_ok=True)

    char_rig_vox = PROJECT_ROOT / "outputs" / "vox" / "phase5_female_swordsman_rigged.vox"
    char_static_vox = make_unrigged_copy(char_rig_vox, exp_dir / "char_unrigged.vox")
    char_lod32_vox = make_32px_lod_copy(char_rig_vox, exp_dir / "char_lod32.vox")
    chest_vox = PROJECT_ROOT / "outputs" / "vox" / "chest_64px_G_hull.vox"

    # Also verify Froxel explicitly rejects colorAtlas on a rigged model (document constraint!)
    rc_ca_rig, out_ca_rig, err_ca_rig, _ = run_froxel([
        str(FROXEL_EXE), "run", "export_mesh",
        "--input", str(char_rig_vox),
        "--path", str(exp_dir / "_should_fail.glb"),
        "--merge", "true", "--color-atlas", "true",
    ])
    color_atlas_rig_probe = {
        "supported_with_skeleton": rc_ca_rig == 0,
        "message": (err_ca_rig or out_ca_rig).strip(),
    }
    print(f"[Probe] colorAtlas on rigged model: {color_atlas_rig_probe}")

    results: Dict[str, Any] = {
        "color_atlas_rig_probe": color_atlas_rig_probe,
        "character": [],
        "chest_prop": [],
    }

    # --- A. Rigged Character Optimization Matrix ---
    print("\n=== A. Female Swordsman (Rigged 19-bone Character) Mesh Optimization Matrix ===")
    char_variants = [
        ("naive_cube",         "Naive Cube (No Culling)",     "naive",  char_rig_vox,    []),
        ("culling_single",     "Culling Only (1 Mesh, Rig)",  "froxel", char_rig_vox,    ["--merge", "false", "--split-objects", "false"]),
        ("culling_split",      "Culling Only (18 Mesh, Rig)", "froxel", char_rig_vox,    ["--merge", "false", "--split-objects", "true"]),
        ("greedy_single",      "Greedy + Palette (1 Mesh, Rig)", "froxel", char_rig_vox, ["--merge", "true",  "--split-objects", "false"]),
        ("greedy_split",       "Greedy + Palette (18 Mesh, Rig)","froxel", char_rig_vox, ["--merge", "true",  "--split-objects", "true"]),
        ("greedy_vcolor",      "Greedy + VertexColor (Rig)",  "froxel", char_rig_vox,    ["--merge", "true",  "--vertex-colors", "true", "--split-objects", "false"]),
        ("greedy_ao",          "Greedy + Baked AO (Rig)",     "froxel", char_rig_vox,    ["--merge", "true",  "--ao-strength", "0.55", "--ao-radius", "3", "--split-objects", "false"]),
        ("color_atlas_static", "Greedy + ColorAtlas (Static)","froxel", char_static_vox, ["--merge", "true",  "--color-atlas", "true"]),
        ("lod_32px_static",    "LOD 32px Greedy (Static)",    "froxel", char_lod32_vox,  ["--merge", "true"]),
    ]

    ref_img_char: Optional[np.ndarray] = None
    naive_tris_char = 1
    cull_tris_char = 1
    char_vis_panels = []

    for vid, label, engine, src_v, flags in char_variants:
        glb_p = out_dir / f"char_{vid}.glb"
        if engine == "naive":
            meta_ex = build_naive_cube_glb(src_v, glb_p, is_multi_object=True)
            exp_ms = meta_ex["export_ms"]
        else:
            rc, out, err, exp_ms = run_froxel([
                str(FROXEL_EXE), "run", "export_mesh",
                "--input", str(src_v),
                "--path", str(glb_p),
                *flags,
            ])
            if rc != 0:
                raise RuntimeError(f"Export failed for char/{vid}: {err or out}")

        deep = inspect_glb_deep(glb_p)
        prev_png = rend_dir / f"char_{vid}.png"
        # Render GLB directly via Froxel preview --glb (for visual color preservation check!)
        # Note: Naive cube uses vertex colors, Froxel preview --glb supports both texture & vertex colors
        try:
            img_arr = render_glb_preview(glb_p, prev_png)
            if vid == "culling_single":
                ref_img_char = img_arr
            col_mae = color_mae_vs_ref(img_arr, ref_img_char) if ref_img_char is not None else 0.0
            char_vis_panels.append((label, prev_png, deep["triangles"]))
        except Exception:
            col_mae = None

        if vid == "naive_cube":
            naive_tris_char = deep["triangles"]
        if vid == "culling_single":
            cull_tris_char = deep["triangles"]

        vs_naive = round((1.0 - deep["triangles"] / naive_tris_char) * 100.0, 2)
        vs_cull = round((1.0 - deep["triangles"] / cull_tris_char) * 100.0, 2) if cull_tris_char > 1 else 0.0

        row = {
            "id": vid, "label": label, "export_ms": exp_ms,
            **deep,
            "vs_naive_tri_reduction_pct": vs_naive,
            "vs_culling_tri_reduction_pct": vs_cull,
            "color_mae_vs_culling_glb": col_mae,
            "glb_path": str(glb_p),
        }
        results["character"].append(row)
        print(
            f"[CHAR {vid:18s}] tris={deep['triangles']:6d} (vsNaive -{vs_naive:5.1f}%, vsCull -{vs_cull:5.1f}%) "
            f"verts={deep['vertices']:6d} draws={deep['draw_calls']:2d} tex={deep['texture_bytes']:5d}B "
            f"GLB={deep['glb_bytes']//1024:4d}KB rig={str(deep['rig_compatible']):5s} "
            f"xBone={deep['cross_bone_merged_triangles']} khErr={deep['khronos_errors']} khWarn={deep['khronos_warnings']} colMAE={col_mae}"
        )

    # Recompute color_mae for naive_cube now that ref_img_char exists
    if ref_img_char is not None and (rend_dir / "char_naive_cube.png").exists():
        ni = np.asarray(Image.open(rend_dir / "char_naive_cube.png").convert("RGBA"))
        results["character"][0]["color_mae_vs_culling_glb"] = color_mae_vs_ref(ni, ref_img_char)

    # --- B. Static Prop (Chest 64px) Optimization Matrix ---
    print("\n=== B. Chest 64px (Static Game Prop) Mesh Optimization Matrix ===")
    chest_variants = [
        ("naive_cube",         "Naive Cube (No Culling)",     "naive",  chest_vox, []),
        ("culling_only",       "Internal Face Culling Only",  "froxel", chest_vox, ["--merge", "false"]),
        ("greedy_palette",     "Greedy + Palette Texture",    "froxel", chest_vox, ["--merge", "true"]),
        ("greedy_vcolor",      "Greedy + Vertex Colors",      "froxel", chest_vox, ["--merge", "true", "--vertex-colors", "true"]),
        ("greedy_color_atlas", "Greedy + Color Atlas",        "froxel", chest_vox, ["--merge", "true", "--color-atlas", "true"]),
        ("greedy_atlas_baked", "Greedy + ColorAtlas + Bake",  "froxel", chest_vox, ["--merge", "true", "--color-atlas", "true", "--bake", "true"]),
    ]

    naive_tris_chest = 1
    cull_tris_chest = 1
    ref_img_chest: Optional[np.ndarray] = None

    for vid, label, engine, src_v, flags in chest_variants:
        glb_p = out_dir / f"chest_{vid}.glb"
        if engine == "naive":
            meta_ex = build_naive_cube_glb(src_v, glb_p, is_multi_object=False)
            exp_ms = meta_ex["export_ms"]
        else:
            rc, out, err, exp_ms = run_froxel([
                str(FROXEL_EXE), "run", "export_mesh",
                "--input", str(src_v),
                "--path", str(glb_p),
                *flags,
            ])
            if rc != 0:
                raise RuntimeError(f"Export failed for chest/{vid}: {err or out}")

        deep = inspect_glb_deep(glb_p)
        prev_png = rend_dir / f"chest_{vid}.png"
        try:
            img_arr = render_glb_preview(glb_p, prev_png)
            if vid == "culling_only":
                ref_img_chest = img_arr
            col_mae = color_mae_vs_ref(img_arr, ref_img_chest) if ref_img_chest is not None else 0.0
        except Exception:
            col_mae = None

        if vid == "naive_cube":
            naive_tris_chest = deep["triangles"]
        if vid == "culling_only":
            cull_tris_chest = deep["triangles"]

        vs_naive = round((1.0 - deep["triangles"] / naive_tris_chest) * 100.0, 2)
        vs_cull = round((1.0 - deep["triangles"] / cull_tris_chest) * 100.0, 2) if cull_tris_chest > 1 else 0.0

        row = {
            "id": vid, "label": label, "export_ms": exp_ms,
            **deep,
            "vs_naive_tri_reduction_pct": vs_naive,
            "vs_culling_tri_reduction_pct": vs_cull,
            "color_mae_vs_culling_glb": col_mae,
            "glb_path": str(glb_p),
        }
        results["chest_prop"].append(row)
        print(
            f"[PROP {vid:18s}] tris={deep['triangles']:6d} (vsNaive -{vs_naive:5.1f}%, vsCull -{vs_cull:5.1f}%) "
            f"verts={deep['vertices']:6d} draws={deep['draw_calls']:2d} tex={deep['texture_bytes']:5d}B "
            f"GLB={deep['glb_bytes']//1024:4d}KB khErr={deep['khronos_errors']} khWarn={deep['khronos_warnings']} colMAE={col_mae}"
        )

    # Render Phase 6 Visual Comparison Sheet (6 key GLB modes rendered directly from .glb with dark backdrop)
    show_ids = [
        ("culling_single",     "Culling Only (Rig)"),
        ("greedy_single",      "Greedy Palette 1-Mesh (Rig)"),
        ("greedy_vcolor",      "Greedy VertexColor (Rig)"),
        ("greedy_ao",          "Greedy + Baked AO (Rig)"),
        ("color_atlas_static", "ColorAtlas (Static)"),
        ("lod_32px_static",    "LOD 32px (Static)"),
    ]
    cw = 320
    sheet = Image.new("RGBA", (cw * 3, (cw + 32) * 2), (24, 26, 32, 255))
    draw = ImageDraw.Draw(sheet)
    by_cid = {r["id"]: r for r in results["character"]}
    for i, (sid, slbl) in enumerate(show_ids):
        glb_p = Path(by_cid[sid]["glb_path"])
        tmp_p = exp_dir / f"sheet_{sid}.png"
        run_froxel([
            str(FROXEL_EXE), "run", "preview",
            "--glb", str(glb_p),
            "--path", str(tmp_p),
            "--yaw", "-45", "--pitch", "28",
            "--orthographic", "true",
            "--width", str(cw), "--height", str(cw),
        ])
        x = (i % 3) * cw
        y = (i // 3) * (cw + 32)
        sheet.paste(Image.open(tmp_p).convert("RGBA"), (x, y))
        rinfo = by_cid[sid]
        draw.text(
            (x + 8, y + cw + 6),
            f"{slbl} | {rinfo['triangles']:,} tris ({rinfo['glb_bytes']//1024}KB)",
            fill=(235, 238, 245, 255),
        )
    sheet_path = PROJECT_ROOT / "outputs" / "renders" / "phase6_mesh_optimization_sheet.png"
    sheet.save(sheet_path)
    results["comparison_sheet"] = str(sheet_path)

    rep_path = PROJECT_ROOT / "reports" / "phase6_mesh_opt_results.json"
    rep_path.write_text(json.dumps(results, indent=2), encoding="utf-8")
    print(f"\n=== Phase 6 Mesh Optimization & Khronos Validation Complete -> {rep_path} ===")


if __name__ == "__main__":
    main()
