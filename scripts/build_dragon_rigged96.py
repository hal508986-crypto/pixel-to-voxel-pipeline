"""静止版の解像度でドラゴンをリグ化し、32 vox/tile 版と実機で比較する。"""

import argparse
import json
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np
from PIL import Image, ImageDraw
from pygltflib import GLTF2

if __package__:
    from .build_dragon_rigged import _write_froxel_rig, capture_dragon_rigged
    from .dragon_rig import build_clips, load_skeleton
    from .dragon_rig96 import TILE_VOX, build_parts96, check_primitives, split_rigid_glb
    from .rig_builder import FROXEL_EXE, normalize_rigged_glb
    from .run_phase6_mesh_opt import inspect_glb_deep, run_froxel, run_khronos_validator
else:
    from build_dragon_rigged import _write_froxel_rig, capture_dragon_rigged
    from dragon_rig import build_clips, load_skeleton
    from dragon_rig96 import TILE_VOX, build_parts96, check_primitives, split_rigid_glb
    from rig_builder import FROXEL_EXE, normalize_rigged_glb
    from run_phase6_mesh_opt import inspect_glb_deep, run_froxel, run_khronos_validator


OUTPUTS = Path(__file__).resolve().parents[1] / "outputs"
OUTPUT = OUTPUTS / "dragon_rigged96"


def export_dragon_rigged96(path):
    bones = load_skeleton()
    clips = build_clips(bones)
    colors, labels = build_parts96(bones)
    parts = {bone["name"]: np.where(labels == i, colors, 0) for i, bone in enumerate(bones) if i}
    path.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix="froxel_", dir=path.parent.parent) as directory:
        source, raw, candidate = (Path(directory) / f for f in ("dragon.vox", "raw.glb", "split.glb"))
        _write_froxel_rig(source, parts, bones, clips, step=1)
        rc, out, err, _ = run_froxel([
            str(FROXEL_EXE), "run", "export_mesh", "--input", str(source), "--path", str(raw),
            "--merge", "true", "--split-objects", "false",
        ])
        if rc:
            raise RuntimeError(f"Froxel の竜リグ出力に失敗しました。{err or out}")
        bounds = normalize_rigged_glb(raw, target_height=colors.shape[2] / TILE_VOX)
        split_rigid_glb(raw, candidate)
        gltf = GLTF2().load(str(candidate))
        max_vertices = check_primitives(gltf)
        for animation in gltf.animations:
            animation.extras = {"loop": clips[animation.name]["loop"]}
        gltf.save(str(candidate))
        metrics = inspect_glb_deep(candidate)
        if metrics["khronos_errors"]:
            metrics["khronos_sample_errors"] = run_khronos_validator(candidate)["sampleErrors"]
        if (metrics["khronos_errors"] or metrics["khronos_warnings"] or not metrics["normals_valid"]
                or not metrics["rig_compatible"] or metrics["cross_bone_merged_triangles"]
                or metrics["non_rigid_vertices"] or metrics["animations"] != list(clips)):
            raise RuntimeError(f"竜リグのGLBが品質基準を満たしていません。{metrics}")
        candidate.replace(path)
    print(json.dumps({"tile_vox": TILE_VOX, "max_primitive_vertices": max_vertices,
                      **bounds, **metrics}, indent=2), flush=True)
    return clips


def compare_renders(previous, current):
    shots = (
        ("idle_rest", "Idle"),
        ("bite_040", "Bite 40%"),
        ("wingflap_075", "WingFlap 75%"),
    )
    left, top, right, bottom = 245, 80, 1035, 680
    width, height = right - left, bottom - top
    sheet = Image.new("RGB", (width * 2, (height + 28) * len(shots)), (19, 23, 32))
    draw = ImageDraw.Draw(sheet)
    for row, (file, pose) in enumerate(shots):
        y = row * (height + 28)
        for col, (directory, scale) in enumerate(((previous, 32), (current, 96))):
            x = col * width
            with Image.open(directory / f"{file}.png") as frame:
                sheet.paste(frame.crop((left, top, right, bottom)), (x, y + 28))
            draw.text((x + 13, y + 7), f"{pose}  |  {scale} vox/tile", fill="white")
    sheet.save(current / "compare_32_vs_96.png")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--no-renders", action="store_true")
    args = parser.parse_args()
    path = OUTPUT / "glb" / "dragon_rigged96.glb"
    clips = export_dragon_rigged96(path)
    if not args.no_renders:
        renders = OUTPUT / "renders"
        capture_dragon_rigged(path, renders, clips)
        compare_renders(OUTPUTS / "dragon_rigged" / "renders", renders)


if __name__ == "__main__":
    main()
