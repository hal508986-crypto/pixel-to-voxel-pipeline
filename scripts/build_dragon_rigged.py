"""Froxel で竜の剛体リグを出力し、クォータービュー実機で撮影する。"""

import argparse
import json
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

import numpy as np
from pygltflib import GLTF2

if __package__:
    from .dragon_rig import INDEX, PALETTE, build_clips, build_parts, load_skeleton
    from .rig_builder import FROXEL_EXE, FroxelMcpClient, normalize_rigged_glb
    from .run_phase5_rig_anim import euler_xyz_to_quat
    from .run_phase6_mesh_opt import inspect_glb_deep, run_froxel
else:
    from dragon_rig import INDEX, PALETTE, build_clips, build_parts, load_skeleton
    from rig_builder import FROXEL_EXE, FroxelMcpClient, normalize_rigged_glb
    from run_phase5_rig_anim import euler_xyz_to_quat
    from run_phase6_mesh_opt import inspect_glb_deep, run_froxel


ROOT = Path(__file__).resolve().parents[1]
OUTPUT = ROOT / "outputs" / "dragon_rigged"
VIEWER = ROOT / "viewer" / "build" / "quarter_viewer.exe"


def _write_froxel_rig(path, parts, bones, clips, step):
    poses = {b["name"]: np.array(b["pivot"], dtype=float) / step for b in bones}
    parents = {b["name"]: b["parent"] for b in bones}
    client = FroxelMcpClient()
    try:
        entries = [{"index": INDEX[name], "color": "#{:02x}{:02x}{:02x}".format(*rgb)}
                   for name, rgb in PALETTE.items()]
        client.call("set_palette", {"entries": entries})
        for i, (name, grid) in enumerate(parts.items()):
            if i == 0:
                client.call("set_object", {"index": 0, "name": name})
            else:
                client.call("add_object", {"name": name, "position": [0, 0, 0], "makeActive": True})
            voxels = np.column_stack((*np.nonzero(grid), grid[grid != 0])).tolist()
            for start in range(0, len(voxels), 5000):
                client.call("set_voxels", {"cells": voxels[start:start + 5000], "space": "world"})

        for name, pose in poses.items():
            parent = parents[name]
            data = {"name": name, "pivot": pose.tolist()}
            if parent is not None:
                data["parent"] = parent
            client.call("add_bone", data)
        for i, name in enumerate(parts):
            client.call("bind_object", {"index": i, "bone": name})

        for clip_name, clip in clips.items():
            client.call("add_clip", {"name": clip_name})
            for name, keys in clip["bones"].items():
                parent = parents[name]
                base = poses[name] - poses[parent] if parent else poses[name]
                payload = []
                for key in keys:
                    frame = {"time": key["time"], "rotation": euler_xyz_to_quat(*key["euler"])}
                    if "offset" in key:
                        frame["translation"] = (base + np.array(key["offset"]) / step).tolist()
                    payload.append(frame)
                client.call("set_clip_keys", {"name": clip_name, "bone": name, "keys": payload})
        client.call("save_file", {"path": str(path)})
    finally:
        client.close()


def export_dragon_rigged(glb):
    bones = load_skeleton()
    clips = build_clips(bones)
    glb.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix="froxel_", dir=glb.parent.parent) as directory:
        source = Path(directory) / "dragon.vox"
        candidate = Path(directory) / "dragon.glb"
        for step in (3, 4):
            parts, tile_vox = build_parts(bones, step=step)
            _write_froxel_rig(source, parts, bones, clips, step)
            rc, out, err, _ = run_froxel([
                str(FROXEL_EXE), "run", "export_mesh", "--input", str(source),
                "--path", str(candidate), "--merge", "true", "--split-objects", "false",
            ])
            if rc != 0:
                raise RuntimeError(f"Froxel の竜リグ出力に失敗しました。{err or out}")
            height = max(np.flatnonzero(part.any(axis=(0, 1)))[-1] + 1 for part in parts.values())
            bounds = normalize_rigged_glb(candidate, target_height=height / tile_vox)
            gltf = GLTF2().load(str(candidate))
            for animation in gltf.animations:
                animation.extras = {"loop": clips[animation.name]["loop"]}
            gltf.save(str(candidate))
            result = inspect_glb_deep(candidate)
            if result["vertices"] <= 65535:
                break
        if (result["khronos_errors"] or result["khronos_warnings"] or not result["normals_valid"]
                or not result["rig_compatible"] or result["cross_bone_merged_triangles"]
                or result["non_rigid_vertices"] or result["draw_calls"] != 1
                or result["vertices"] > 65535 or result["animations"] != list(clips)):
            raise RuntimeError(f"竜リグのGLBが品質基準を満たしていません。{result}")
        candidate.replace(glb)
    print(json.dumps({"bones": len(bones), "tile_vox": tile_vox, **bounds, **result}, indent=2), flush=True)
    return clips


def capture_dragon_rigged(glb, renders, clips):
    renders.mkdir(exist_ok=True)
    indices = {name: i for i, name in enumerate(clips)}
    shots = (
        ("idle_rest", "Idle", 0, 31, 27, 2.72),
        ("idle_breath", "Idle", 0.25, 31, 27, 2.72),
        ("walk_025", "Walk", 0.25, 48, 23, 2.75),
        ("walk_075", "Walk", 0.75, 48, 23, 2.75),
        ("bite_020", "Bite", 0.20, 58, 17, 2.78),
        ("bite_040", "Bite", 0.40, 58, 17, 2.78),
        ("bite_053", "Bite", 16 / 30, 58, 17, 2.78),
        ("wingflap_010", "WingFlap", 0.10, -10, 14, 3.22),
        ("wingflap_025", "WingFlap", 0.25, -10, 14, 3.22),
        ("wingflap_075", "WingFlap", 0.75, -10, 14, 3.22),
        ("tailswing_025", "TailSwing", 0.25, 14, 24, 2.75),
        ("tailswing_050", "TailSwing", 0.50, 14, 24, 2.75),
        ("roar_peak", "Roar", 19 / 42, 42, 18, 3.00),
    )
    for filename, clip, fraction, yaw, pitch, ortho in shots:
        path = renders / f"{filename}.png"
        subprocess.run([
            str(VIEWER), "--lineup", str(glb), "--preserve-scale", "--clip", str(indices[clip]),
            "--anim-frac", str(fraction), "--cam-yaw", str(yaw), "--cam-pitch", str(pitch),
            "--ortho", str(ortho), "--title", f"Dragon | {clip}",
            "--subtitle", f"Pose {fraction:.0%} | 1 tile = 1.0 m", "--out", str(path),
        ], cwd=ROOT, check=True)
        if not path.is_file() or not path.stat().st_size:
            raise RuntimeError(f"実機画像を保存できませんでした。{path}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--no-renders", action="store_true")
    args = parser.parse_args()
    glb = OUTPUT / "glb" / "dragon_rigged.glb"
    clips = export_dragon_rigged(glb)
    if not args.no_renders:
        capture_dragon_rigged(glb, OUTPUT / "renders", clips)


if __name__ == "__main__":
    main()
