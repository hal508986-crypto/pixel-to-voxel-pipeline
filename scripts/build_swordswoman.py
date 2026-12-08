r"""参考画像準拠・3頭身東洋女剣士を GLB 出力し、4面図シート＆抜刀アクション実機撮影＋ビューワーを生成する。

使い方:
  .\.venv\Scripts\python.exe scripts\build_swordswoman.py
出力:
  outputs/swordswoman/glb/swordswoman.glb
  outputs/swordswoman/renders/four_view_sheet.png (Front/Left/Back/Right 比較用)
  outputs/swordswoman/renders/*.png
  outputs/swordswoman/scene/viewer.html
"""

import argparse
import json
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np
from PIL import Image, ImageDraw
from pygltflib import GLTF2

if __package__:
    from .dragon_rig96 import check_primitives, split_rigid_glb
    from .export_scene_viewer import build_viewer_html
    from .procedural_swordswoman import TILE_VOX
    from .rig_builder import FROXEL_EXE, normalize_rigged_glb
    from .run_phase6_mesh_opt import inspect_glb_deep, run_froxel, run_khronos_validator
    from .swordswoman_rig import build_clips, build_parts, iai_vfx, load_skeleton, write_froxel_rig
else:
    from dragon_rig96 import check_primitives, split_rigid_glb
    from export_scene_viewer import build_viewer_html
    from procedural_swordswoman import TILE_VOX
    from rig_builder import FROXEL_EXE, normalize_rigged_glb
    from run_phase6_mesh_opt import inspect_glb_deep, run_froxel, run_khronos_validator
    from swordswoman_rig import build_clips, build_parts, iai_vfx, load_skeleton, write_froxel_rig


ROOT = Path(__file__).resolve().parents[1]
OUTPUTS = ROOT / "outputs"
OUTPUT = OUTPUTS / "swordswoman"
VIEWER = ROOT / "viewer" / "build" / "quarter_viewer.exe"
TITLE = "東洋女剣士 (3頭身 / 参考画像再現)"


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
        raise RuntimeError(f"東洋女剣士 GLB が品質基準を満たしていません: {metrics}")
    return {"max_primitive_vertices": largest_primitive, **metrics}


def export_swordswoman(path: Path, clips: dict) -> dict:
    bones = load_skeleton()
    parts = build_parts(bones)
    occupied_z = max(int(np.flatnonzero(g.any(axis=(0, 1)))[-1]) + 1 for g in parts.values())
    # 全高（ポニテ頂部込み）を 1.54 m 相当へ揃えて他 3 頭身キャラ・スケルトンと完璧に実寸調和させる
    target_height = occupied_z / 70.0
    path.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix="froxel_", dir=path.parent.parent) as work:
        source = Path(work) / "swordswoman.vox"
        raw = Path(work) / "raw.glb"
        candidate = Path(work) / "swordswoman.glb"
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
        "--title", "East Asian Swordswoman | " + name.replace("_", " "),
        "--subtitle", f"3-Head Chamfered Block Voxel | 1 tile = 1.0 m | pose {frac:.0%}",
        *extra, "--out", str(out),
    ], cwd=ROOT, check=True)
    if not out.is_file() or not out.stat().st_size:
        raise RuntimeError(f"実機キャプチャに失敗しました: {out}")


def _compose_strip(renders: Path, panels, out_name: str, crop=(320, 75, 960, 685)):
    pw, ph = crop[2] - crop[0], crop[3] - crop[1]
    sheet = Image.new("RGB", (pw * len(panels), ph + 34), (28, 32, 44))
    draw = ImageDraw.Draw(sheet)
    for i, (key, label) in enumerate(panels):
        with Image.open(renders / f"{key}.png") as im:
            sheet.paste(im.crop(crop), (i * pw, 0))
        draw.rectangle([i * pw, ph, (i + 1) * pw, ph + 34], fill=(22, 26, 36))
        draw.text((i * pw + pw // 2 - len(label) * 3, ph + 9), label, fill=(242, 240, 232))
    sheet.save(renders / out_name)


def _compose_four_view_sheet(renders: Path):
    """参考画像と同じ Front / Left / Back / Right の4面図比較シートを自動合成する。"""
    panels = [("front", "Front"), ("left", "Left"), ("back", "Back"), ("right", "Right")]
    _compose_strip(renders, panels, "four_view_sheet.png", crop=(360, 75, 920, 685))


def capture_swordswoman(path: Path, renders: Path, clips: dict):
    renders.mkdir(parents=True, exist_ok=True)
    idx = {name: i for i, name in enumerate(clips)}
    shots = (
        ("front", "Idle", 0.0, 0, 5, "0,0.85,0", 2.05, ()),
        ("left", "Idle", 0.0, 90, 5, "0,0.85,0", 2.05, ()),
        ("back", "Idle", 0.0, 180, 5, "0,0.85,0", 2.05, ()),
        ("right", "Idle", 0.0, -90, 5, "0,0.85,0", 2.05, ()),
        ("quarter", "Idle", 0.0, 28, 20, "0,0.86,0", 2.15, ()),
        ("head_3q", "Idle", 0.0, 24, 14, "0,1.28,0", 0.96, ()),
        ("walk_stride", "Walk", 0.0, 34, 18, "0,0.84,0", 2.25, ()),
        ("ready_drawn", "Ready", clips["Ready"]["peak"], 28, 20, "0,0.84,0", 2.35, ()),
        ("iai_coil", "IaiSlash", 11 / 40.0, 28, 20, "0,0.82,0", 2.45, ()),
        ("iai_mid", "IaiSlash", 14 / 40.0, 32, 20, "0,0.82,0.08", 2.55, ()),
        ("iai_slash", "IaiSlash", clips["IaiSlash"]["peak"], 34, 22, "0,0.82,0.12", 2.55, ()),
        ("flame_charge", "FlameSlash", 18 / 72.0, 32, 20, "0,0.92,0.05", 2.70, ()),
        ("flame_sweep", "FlameSlash", 32 / 72.0, 36, 22, "0,0.86,0.22", 2.85, ()),
    )
    for name, clip, frac, yaw, pitch, target, ortho, extra in shots:
        _capture(renders, name, [path], idx[clip], frac, yaw, pitch, target, ortho, extra)
    _compose_four_view_sheet(renders)
    _compose_strip(
        renders,
        [("walk_stride", "Walk Stride"), ("ready_drawn", "Ready (Chudan)"), ("iai_coil", "Iai Coil"), ("iai_slash", "Iai Flash Cut")],
        "action_strip.png",
    )
    _compose_strip(
        renders,
        [("iai_coil", "1. Coil & Grip"), ("iai_mid", "2. Flash Cut"), ("iai_slash", "3. Zanshin"), ("flame_charge", "4. Flame Jodan")],
        "combat_strip.png",
    )

    # knight96 との2世代比較＋モンスター並び
    compare = [
        OUTPUTS / "knight96" / "glb" / "knight96.glb",
        path,
        OUTPUTS / "skeleton" / "glb" / "skeleton.glb",
        OUTPUTS / "slime" / "glb" / "slime.glb",
    ]
    _capture(
        renders, "lineup_cast", compare, idx["Idle"], 0.0, 26, 20, "0,0.85,0", 3.65,
        ("--spacing", "1.45", "--title", "3-Head Style Comparison: Smooth96 | Chamfered Block Swordswoman | Skeleton | Slime"),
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
            "id": "swordswoman",
            "glb": "../glb/swordswoman.glb",
            "x": 0.0, "y": 0.0, "z": 0.0, "yaw": 0.0, "scale": 1.0,
            "clips": ["Idle", "Walk", "Ready", "IaiSlash", "FlameSlash"],
            "vfx": iai_vfx(),
        }],
        "viewer": {
            "bg": 0x1b1e2c,
            "hemi_sky": 0xfff8f0,
            "hemi_ground": 0x5c5268,
            "hemi_intensity": 1.12,
            "sun_intensity": 1.38,
            "rim_intensity": 0.35,
            "tx": 0.0, "ty": 0.84, "tz": 0.15,
            "yaw": 26, "pitch": 20,
            "frustum": 1.72, "zoom": 1.0, "warmup": 0.0,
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
    glb = OUTPUT / "glb" / "swordswoman.glb"
    metrics = export_swordswoman(glb, clips)
    print(json.dumps(metrics, indent=2), flush=True)
    build_scene(OUTPUT / "scene", clips)
    if not args.no_renders:
        capture_swordswoman(glb, OUTPUT / "renders", clips)


if __name__ == "__main__":
    main()
