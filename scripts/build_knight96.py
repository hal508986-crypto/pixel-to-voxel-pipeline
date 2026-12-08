r"""96 vox/tile 3.0頭身ヒロイン聖騎士を GLB に書き出し、Khronos 検証・旧3.0頭身との比較＆モンスター並び撮影・ビューワー生成を行う。

使い方:
  .\.venv\Scripts\python.exe scripts\build_knight96.py
出力:
  outputs/knight96/glb/knight96.glb
  outputs/knight96/renders/*.png
  outputs/knight96/scene/viewer.html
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
    from .knight96_rig import build_clips, build_parts, holy_vfx, load_skeleton, write_froxel_rig
    from .procedural_knight96 import TILE_VOX
    from .rig_builder import FROXEL_EXE, normalize_rigged_glb
    from .run_phase6_mesh_opt import inspect_glb_deep, run_froxel, run_khronos_validator
else:
    from dragon_rig96 import check_primitives, split_rigid_glb
    from export_scene_viewer import build_viewer_html
    from knight96_rig import build_clips, build_parts, holy_vfx, load_skeleton, write_froxel_rig
    from procedural_knight96 import TILE_VOX
    from rig_builder import FROXEL_EXE, normalize_rigged_glb
    from run_phase6_mesh_opt import inspect_glb_deep, run_froxel, run_khronos_validator


ROOT = Path(__file__).resolve().parents[1]
OUTPUTS = ROOT / "outputs"
OUTPUT = OUTPUTS / "knight96"
VIEWER = ROOT / "viewer" / "build" / "quarter_viewer.exe"
TITLE = "聖騎士ヒロイン (96vox / 3.0頭身)"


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
        raise RuntimeError(f"96vox 人物 GLB が品質基準を満たしていません: {metrics}")
    return {"max_primitive_vertices": largest_primitive, **metrics}


def export_knight96(path: Path, clips: dict) -> dict:
    bones = load_skeleton()
    parts = build_parts(bones)
    occupied_z = max(int(np.flatnonzero(g.any(axis=(0, 1)))[-1]) + 1 for g in parts.values())
    target_height = occupied_z / TILE_VOX
    path.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix="froxel_", dir=path.parent.parent) as work:
        source = Path(work) / "knight96.vox"
        raw = Path(work) / "raw.glb"
        candidate = Path(work) / "knight96.glb"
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
        "--title", "Heroine Knight 96vox | " + name.replace("_", " "),
        "--subtitle", f"96 vox/tile | 3.0-head | 1 tile = 1.0 m | pose {frac:.0%}",
        *extra, "--out", str(out),
    ], cwd=ROOT, check=True)
    if not out.is_file() or not out.stat().st_size:
        raise RuntimeError(f"実機キャプチャに失敗しました: {out}")


def capture_knight96(path: Path, renders: Path, clips: dict):
    renders.mkdir(parents=True, exist_ok=True)
    idx = {name: i for i, name in enumerate(clips)}
    shots = (
        ("front", "Idle", 0.0, 0, 8, "0,0.80,0", 2.00),
        ("face_closeup", "Idle", 0.0, 18, 12, "0,1.18,0", 0.85),
        ("side", "Idle", 0.0, 90, 12, "0,0.80,0", 2.05),
        ("quarter", "Idle", 0.0, 28, 22, "0,0.80,0", 2.10),
        ("back", "Idle", 0.0, 152, 22, "0,0.80,0", 2.10),
        ("walk_peak", "Walk", clips["Walk"]["peak"], 40, 20, "0,0.80,0", 2.25),
        ("slash_windup", "Slash", 0.30, 32, 22, "0,0.84,0", 2.40),
        ("slash_peak", "Slash", clips["Slash"]["peak"], 32, 22, "0,0.78,0.12", 2.40),
        ("guard_peak", "Guard", clips["Guard"]["peak"], 26, 22, "0,0.74,0", 2.15),
    )
    for name, clip, frac, yaw, pitch, target, ortho in shots:
        _capture(renders, name, [path], idx[clip], frac, yaw, pitch, target, ortho)

    # 旧 3.0頭身 (26vox/m) vs 新 96vox 3.0頭身 の直接比較！
    old_3h = OUTPUTS / "showcase_v2" / "glb" / "knight_3_0h.glb"
    if old_3h.exists():
        _capture(
            renders, "compare_old26_vs_new96", [old_3h, path], idx["Idle"], 0.0, 26, 20, "0,0.86,0", 2.45,
            ("--spacing", "1.35", "--title", "Character Quality Upgrade: Old 26vox/m vs New 96vox/m (3.0-Head)"),
        )

    # 主人公 vs モンスター軍団（ドラゴン96・スケルトン48・スライム48）実寸並び
    party_lineup = [
        path,
        OUTPUTS / "skeleton" / "glb" / "skeleton.glb",
        OUTPUTS / "slime" / "glb" / "slime.glb",
        OUTPUTS / "dragon_rigged96" / "glb" / "dragon_rigged96.glb",
    ]
    _capture(
        renders, "lineup_hero_vs_monsters", party_lineup, idx["Idle"], 0.0, 28, 22, "0,0.86,0", 4.15,
        ("--spacing", "1.72", "--title", "SRPG Cast Lineup: Heroine 96vox | Skeleton 48vox | Slime 48vox | Boss Dragon 96vox"),
    )


def build_scene(scene_dir: Path, clips: dict):
    scene_dir.mkdir(parents=True, exist_ok=True)
    floor_a = OUTPUTS / "srpg_demon_castle_v2" / "glb" / "demon_floor.glb"
    floor_b = OUTPUTS / "srpg_demon_castle_v2" / "glb" / "demon_floor_alt.glb"
    assets, placements = [], []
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
            "id": "knight96",
            "glb": "../glb/knight96.glb",
            "x": 0.0, "y": 0.0, "z": 0.0, "yaw": 0.0, "scale": 1.0,
            "clips": ["Idle", "Walk", "Slash", "Guard", "HolySlash"],
            "vfx": holy_vfx(),
        }],
        "viewer": {
            "bg": 0x161a2a,
            "hemi_sky": 0xe8eeff,
            "hemi_ground": 0x4b4260,
            "hemi_intensity": 1.05,
            "sun_intensity": 1.32,
            "rim_intensity": 0.42,
            "tx": 0.0, "ty": 0.80, "tz": 0.25,
            "yaw": 26, "pitch": 24,
            "frustum": 1.75, "zoom": 1.0, "warmup": 0.0,
        },
    }
    (scene_dir / "layout.json").write_text(json.dumps(layout, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    html = build_viewer_html(scene_dir, TITLE, stage_height=520)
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
    glb = OUTPUT / "glb" / "knight96.glb"
    metrics = export_knight96(glb, clips)
    print(json.dumps(metrics, indent=2), flush=True)
    build_scene(OUTPUT / "scene", clips)
    if not args.no_renders:
        capture_knight96(glb, OUTPUT / "renders", clips)


if __name__ == "__main__":
    main()
