r"""スケルトン・ナイト（48 vox/tile）を GLB に書き出し、Khronos 検証・実機撮影・VFX 付きビューワーを生成する。

使い方:
  .\.venv\Scripts\python.exe scripts\build_skeleton.py
出力:
  outputs/skeleton/glb/skeleton.glb
  outputs/skeleton/renders/*.png
  outputs/skeleton/scene/viewer.html
"""

import argparse
import json
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np
from pygltflib import GLTF2

if __package__:
    from .dragon_rig96 import check_primitives, split_rigid_glb
    from .export_scene_viewer import build_viewer_html
    from .procedural_skeleton import TILE_VOX
    from .rig_builder import FROXEL_EXE, normalize_rigged_glb
    from .run_phase6_mesh_opt import inspect_glb_deep, run_froxel, run_khronos_validator
    from .skeleton_rig import build_clips, build_parts, curse_vfx, load_skeleton, write_froxel_rig
else:
    from dragon_rig96 import check_primitives, split_rigid_glb
    from export_scene_viewer import build_viewer_html
    from procedural_skeleton import TILE_VOX
    from rig_builder import FROXEL_EXE, normalize_rigged_glb
    from run_phase6_mesh_opt import inspect_glb_deep, run_froxel, run_khronos_validator
    from skeleton_rig import build_clips, build_parts, curse_vfx, load_skeleton, write_froxel_rig


ROOT = Path(__file__).resolve().parents[1]
OUTPUTS = ROOT / "outputs"
OUTPUT = OUTPUTS / "skeleton"
VIEWER = ROOT / "viewer" / "build" / "quarter_viewer.exe"
TITLE = "スケルトン・ナイト (48vox)"


def _validate_glb(path: Path, clips: dict) -> dict:
    gltf = GLTF2().load(str(path))
    largest_primitive = check_primitives(gltf)
    for anim in gltf.animations:
        anim.extras = {"loop": clips[anim.name]["loop"]}
    gltf.save(str(path))
    metrics = inspect_glb_deep(path.resolve())
    if metrics["khronos_errors"]:
        metrics["khronos_sample_errors"] = run_khronos_validator(path.resolve())["sampleErrors"]
    if (metrics["khronos_errors"] or metrics["khronos_warnings"] or not metrics["normals_valid"]
            or not metrics["rig_compatible"] or metrics["cross_bone_merged_triangles"]
            or metrics["non_rigid_vertices"] or metrics["animations"] != list(clips)):
        raise RuntimeError(f"スケルトン GLB が品質基準を満たしていません: {metrics}")
    return {"max_primitive_vertices": largest_primitive, **metrics}


def export_skeleton(path: Path, clips: dict) -> dict:
    bones = load_skeleton()
    parts = build_parts(bones)
    occupied_z = max(int(np.flatnonzero(g.any(axis=(0, 1)))[-1]) + 1 for g in parts.values())
    target_height = occupied_z / TILE_VOX
    path.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix="froxel_", dir=path.parent.parent) as work:
        source = Path(work) / "skeleton.vox"
        raw = Path(work) / "raw.glb"
        candidate = Path(work) / "skeleton.glb"
        write_froxel_rig(source, parts, bones, clips)
        rc, out, err, _ = run_froxel([
            str(FROXEL_EXE), "run", "export_mesh", "--input", str(source), "--path", str(raw),
            "--merge", "true", "--split-objects", "false",
        ])
        if rc:
            raise RuntimeError(f"Froxel 出力に失敗しました: {err or out}")
        bounds = normalize_rigged_glb(raw, target_height=target_height)
        split_rigid_glb(raw, candidate)
        metrics = _validate_glb(candidate, clips)
        candidate.replace(path)
    return {"tile_vox": TILE_VOX, **bounds, **metrics}


def _capture(renders: Path, name: str, lineup, clip: int, frac: float, yaw: float, pitch: float, target: str, ortho: float, extra=()):
    out = renders / f"{name}.png"
    subprocess.run([
        str(VIEWER), "--root", str(ROOT), "--lineup", ",".join(map(str, lineup)), "--preserve-scale",
        "--clip", str(clip), "--anim-frac", str(frac), "--cam-yaw", str(yaw),
        "--cam-pitch", str(pitch), "--cam-target", target, "--ortho", str(ortho),
        "--title", "Skeleton Knight | " + name.replace("_", " "),
        "--subtitle", f"48 vox/tile | 1 tile = 1.0 m | pose {frac:.0%}",
        *extra, "--out", str(out),
    ], cwd=ROOT, check=True)
    if not out.is_file() or not out.stat().st_size:
        raise RuntimeError(f"実機キャプチャに失敗しました: {out}")


def capture_skeleton(path: Path, renders: Path, clips: dict):
    renders.mkdir(parents=True, exist_ok=True)
    idx = {name: i for i, name in enumerate(clips)}
    shots = (
        ("front", "Idle", 0.0, 0, 10, "0,0.78,0", 2.05),
        ("side", "Idle", 0.0, 90, 12, "0,0.78,0", 2.05),
        ("quarter", "Idle", 0.0, 32, 24, "0,0.78,0", 2.15),
        ("back", "Idle", 0.0, 152, 24, "0,0.78,0", 2.15),
        ("walk_peak", "Walk", clips["Walk"]["peak"], 42, 22, "0,0.78,0", 2.25),
        ("slash_windup", "Slash", 0.30, 35, 22, "0,0.82,0", 2.45),
        ("slash_peak", "Slash", clips["Slash"]["peak"], 35, 22, "0,0.78,0.12", 2.45),
        ("guard_peak", "Guard", clips["Guard"]["peak"], 28, 22, "0,0.72,0", 2.20),
        ("curse_peak", "Curse", clips["Curse"]["peak"], 34, 24, "0,0.80,0.55", 2.95),
    )
    for name, clip, frac, yaw, pitch, target, ortho in shots:
        extra = ("--vfx", "dark_breath") if name == "curse_peak" else ()
        _capture(renders, name, [path], idx[clip], frac, yaw, pitch, target, ortho, extra)

    lineup = [
        OUTPUTS / "dragon_rigged96" / "glb" / "dragon_rigged96.glb",
        path,
        OUTPUTS / "slime" / "glb" / "slime.glb",
        OUTPUTS / "srpg_demon_castle_v2" / "glb" / "gargoyle.glb",
    ]
    _capture(renders, "lineup_monsters", lineup, idx["Idle"], 0.0, 30, 22, "0,0.85,0", 4.10, ("--spacing", "1.75"))


def build_scene(scene_dir: Path, clips: dict):
    scene_dir.mkdir(parents=True, exist_ok=True)
    floor_a = OUTPUTS / "srpg_demon_castle_v2" / "glb" / "demon_floor.glb"
    floor_b = OUTPUTS / "srpg_demon_castle_v2" / "glb" / "demon_floor_alt.glb"
    placements = []
    assets = []
    if floor_a.exists() and floor_b.exists():
        assets = [
            {"id": "floor_a", "glb": "../../srpg_demon_castle_v2/glb/demon_floor.glb"},
            {"id": "floor_b", "glb": "../../srpg_demon_castle_v2/glb/demon_floor_alt.glb"},
        ]
        for gx in range(-2, 3):
            for gz in range(-1, 5):
                placements.append({
                    "asset": "floor_a" if (gx + gz) % 2 == 0 else "floor_b",
                    "x": gx, "y": 0.0, "z": gz, "yaw": ((gx * 3 + gz) % 4) * 90,
                })
    layout = {
        "title": TITLE,
        "width": 5,
        "depth": 6,
        "assets": assets,
        "placements": placements,
        "units": [{
            "id": "skeleton",
            "glb": "../glb/skeleton.glb",
            "x": 0.0, "y": 0.0, "z": 0.0, "yaw": 0.0, "scale": 1.0,
            "clips": ["Idle", "Walk", "Slash", "Guard", "Curse"],
            "vfx": curse_vfx(),
        }],
        "viewer": {
            "bg": 0x131622,
            "hemi_sky": 0xd8e0ff,
            "hemi_ground": 0x352c48,
            "hemi_intensity": 0.92,
            "sun_intensity": 1.18,
            "rim_intensity": 0.40,
            "tx": 0.0, "ty": 0.78, "tz": 0.40,
            "yaw": 30, "pitch": 26,
            "frustum": 1.85, "zoom": 1.0, "warmup": 0.0,
        },
    }
    (scene_dir / "layout.json").write_text(json.dumps(layout, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    html = build_viewer_html(scene_dir, TITLE, stage_height=520)
    # 初期プリセットの active ボタンを dark に揃える
    html = html.replace(
        'for (const [id, key] of presetBtns) {',
        'for (const [id, key] of presetBtns) {\n    document.getElementById(id).classList.toggle("active", key === vfxList[0].presetName);',
        1,
    )
    (scene_dir / "viewer.html").write_text(html, encoding="utf-8")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--no-renders", action="store_true")
    args = parser.parse_args()
    clips = build_clips()
    glb = OUTPUT / "glb" / "skeleton.glb"
    metrics = export_skeleton(glb, clips)
    print(json.dumps(metrics, indent=2), flush=True)
    build_scene(OUTPUT / "scene", clips)
    if not args.no_renders:
        capture_skeleton(glb, OUTPUT / "renders", clips)


if __name__ == "__main__":
    main()
