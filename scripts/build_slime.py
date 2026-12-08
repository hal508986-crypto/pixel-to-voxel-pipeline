"""スライムを GLB に書き出し、実機キャプチャと VFX 付きシーンを生成する。"""

import argparse
import json
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

from pygltflib import GLTF2

if __package__:
    from .dragon_rig96 import check_primitives, split_rigid_glb
    from .export_scene_viewer import build_viewer_html
    from .procedural_slime import TILE_VOX
    from .rig_builder import FROXEL_EXE, normalize_rigged_glb
    from .run_phase6_mesh_opt import inspect_glb_deep, run_froxel, run_khronos_validator
    from .slime_rig import build_clips, build_parts, load_skeleton, spit_vfx, write_froxel_rig
else:
    from dragon_rig96 import check_primitives, split_rigid_glb
    from export_scene_viewer import build_viewer_html
    from procedural_slime import TILE_VOX
    from rig_builder import FROXEL_EXE, normalize_rigged_glb
    from run_phase6_mesh_opt import inspect_glb_deep, run_froxel, run_khronos_validator
    from slime_rig import build_clips, build_parts, load_skeleton, spit_vfx, write_froxel_rig


ROOT = Path(__file__).resolve().parents[1]
OUTPUTS = ROOT / "outputs"
OUTPUT = OUTPUTS / "slime"
VIEWER = ROOT / "viewer" / "build" / "quarter_viewer.exe"
TITLE = "ブルースライム"


def _validate_glb(path, clips):
    gltf = GLTF2().load(str(path))
    largest_primitive = check_primitives(gltf)
    for animation in gltf.animations:
        animation.extras = {"loop": clips[animation.name]["loop"]}
    gltf.save(str(path))
    metrics = inspect_glb_deep(path)
    if metrics["khronos_errors"]:
        metrics["khronos_sample_errors"] = run_khronos_validator(path)["sampleErrors"]
    if (metrics["khronos_errors"] or metrics["khronos_warnings"] or not metrics["normals_valid"]
            or not metrics["rig_compatible"] or metrics["cross_bone_merged_triangles"]
            or metrics["non_rigid_vertices"] or metrics["animations"] != list(clips)):
        raise RuntimeError(f"スライムの GLB が品質基準を満たしていません。{metrics}")
    return {"max_primitive_vertices": largest_primitive, **metrics}


def export_slime(path, clips):
    bones = load_skeleton()
    parts = build_parts(bones)
    height = next(iter(parts.values())).shape[2] / TILE_VOX
    path.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix="froxel_", dir=path.parent.parent) as work:
        source, raw, candidate = (Path(work) / name for name in ("slime.vox", "raw.glb", "slime.glb"))
        write_froxel_rig(source, parts, bones, clips)
        rc, out, err, _ = run_froxel([
            str(FROXEL_EXE), "run", "export_mesh", "--input", str(source), "--path", str(raw),
            "--merge", "true", "--split-objects", "false",
        ])
        if rc:
            raise RuntimeError(f"Froxel のスライム出力に失敗しました。{err or out}")
        bounds = normalize_rigged_glb(raw, target_height=height)
        split_rigid_glb(raw, candidate)
        metrics = _validate_glb(candidate, clips)
        candidate.replace(path)
    return {"tile_vox": TILE_VOX, **bounds, **metrics}


def build_scene(scene_dir, clips):
    scene_dir.mkdir(parents=True, exist_ok=True)
    layout = {
        "title": TITLE,
        "width": 1,
        "depth": 1,
        "assets": [],
        "placements": [],
        "units": [{
            "id": "slime", "glb": "../glb/slime.glb", "x": 0, "y": 0, "z": 0,
            "clips": list(clips), "vfx": spit_vfx(),
            "play_once": [name for name, clip in clips.items() if not clip["loop"]],
        }],
        "viewer": {"ty": 0.45, "yaw": 19, "pitch": 25, "frustum": 0.84, "warmup": 0},
    }
    (scene_dir / "layout.json").write_text(json.dumps(layout, ensure_ascii=False, indent=2) + "\n",
                                           encoding="utf-8")
    html = _configure_viewer(build_viewer_html(scene_dir, TITLE))
    (scene_dir / "viewer.html").write_text(html, encoding="utf-8")


def _configure_viewer(html):
    # 共通ビューアーのクリップ切替は使い、スライムの攻撃だけ終端で時刻を止める。
    original_tick = """    r.clipTime = (r.clipTime + dt) % dur;
    r.mixer.setTime(r.clipTime);
    if (r.vfx) r.vfx.step(dt, r.activeName, r.clipTime, dur);"""
    tick = """    const once = r.playOnce.has(r.activeName);
    r.clipTime = once ? Math.min(dur, r.clipTime + dt) : (r.clipTime + dt) % dur;
    r.mixer.setTime(r.clipTime);
    const emittingClip = once && r.clipTime >= dur ? "" : r.activeName;
    if (r.vfx) r.vfx.step(dt, emittingClip, r.clipTime, dur);"""
    hooks = (
        ("  runners.push(runner);", "  runner.playOnce = new Set(u.play_once);\n  runners.push(runner);"),
        (original_tick, tick),
        ("  for (const [id, key] of presetBtns) {",
         """  for (const [id, key] of presetBtns) {
    document.getElementById(id).classList.toggle("active", key === vfxList[0].presetName);"""),
    )
    for old, new in hooks:
        if html.count(old) != 1:
            raise RuntimeError("共通ビューワーのクリップ再生箇所が変わっています")
        html = html.replace(old, new, 1)
    return html


def _capture(renders, name, lineup, clip, fraction, yaw, pitch, target, ortho, options=()):
    path = renders / f"{name}.png"
    subprocess.run([
        str(VIEWER), "--root", str(ROOT), "--lineup", ",".join(map(str, lineup)), "--preserve-scale",
        "--clip", str(clip), "--anim-frac", str(fraction), "--cam-yaw", str(yaw),
        "--cam-pitch", str(pitch), "--cam-target", target, "--ortho", str(ortho),
        "--title", "Blue Slime | " + name.replace("_", " "),
        "--subtitle", f"48 vox/tile | 1 tile = 1.0 m | pose {fraction:.0%}",
        *options, "--out", str(path),
    ], cwd=ROOT, check=True)
    if not path.is_file() or not path.stat().st_size:
        raise RuntimeError(f"実機画像を保存できませんでした。{path}")


def capture_slime(path, renders, clips):
    renders.mkdir(parents=True, exist_ok=True)
    index = {name: i for i, name in enumerate(clips)}
    shots = (
        ("front", "Idle", 0, 0, 10, "0,0.43,0", 1.18),
        ("side", "Idle", 0, 90, 12, "0,0.43,0", 1.18),
        ("quarter", "Idle", 0, 31, 25, "0,0.43,0", 1.20),
        ("idle_peak", "Idle", clips["Idle"]["peak"], 24, 18, "0,0.45,0", 1.22),
        ("hop_peak", "Hop", clips["Hop"]["peak"], 26, 18, "0,0.66,0", 1.58),
        ("hop_landing", "Hop", clips["Hop"]["landing"], 26, 18, "0,0.43,0", 1.58),
        ("tackle_peak", "Tackle", clips["Tackle"]["peak"], 51, 17, "0,0.45,0.20", 1.48),
        ("spit_peak", "Spit", clips["Spit"]["peak"], 32, 20, "0,0.45,0", 1.35),
    )
    for name, clip, fraction, yaw, pitch, target, ortho in shots:
        _capture(renders, name, [path], index[clip], fraction, yaw, pitch, target, ortho)
    lineup = [
        OUTPUTS / "dragon_rigged96" / "glb" / "dragon_rigged96.glb",
        path,
        OUTPUTS / "srpg_demon_castle_v2" / "glb" / "gargoyle.glb",
    ]
    _capture(renders, "lineup", lineup, index["Idle"], 0, 31, 21, "0,0.85,0", 3.25,
             ("--spacing", "1.83"))
    _capture(renders, "spit_ice", [path], index["Spit"], clips["Spit"]["peak"], 56, 19,
             "0,0.42,0.91", 2.16, ("--vfx", "ice_breath"))
    charge = spit_vfx()["charge_end"] * 0.82 / clips["Spit"]["duration"]
    _capture(renders, "spit_charge", [path], index["Spit"], charge, 40, 19,
             "0,0.40,0.14", 1.35, ("--vfx", "ice_breath"))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--no-renders", action="store_true", help="C++ 実機キャプチャを省略する")
    args = parser.parse_args()
    path = OUTPUT / "glb" / "slime.glb"
    clips = build_clips()
    print(json.dumps(export_slime(path, clips), indent=2), flush=True)
    build_scene(OUTPUT / "scene", clips)
    if not args.no_renders:
        capture_slime(path, OUTPUT / "renders", clips)


if __name__ == "__main__":
    main()
