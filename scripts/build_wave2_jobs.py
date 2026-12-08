r"""第2弾3ジョブ（軽装槍兵・斧戦士・盗賊）を一括 GLB 出力・Khronos 検証し、
各ジョブ4面図＆戦闘ストリップ＋第2弾トリオビューワー＋全7ジョブ勢揃いラインナップを生成する。

使い方:
  .\.venv\Scripts\python.exe scripts\build_wave2_jobs.py
"""

import argparse
import json
import subprocess
from pathlib import Path

from PIL import Image, ImageDraw

if __package__:
    from .export_scene_viewer import build_viewer_html
    from .humanoid_base3h import TILE_VOX
    from .humanoid_rig3h import build_clips_from_config, export_rigged_humanoid_glb
    from .procedural_axe_warrior import INDEX as AXE_INDEX, PALETTE as AXE_PALETTE, build_axe_warrior_parts
    from .procedural_spearman import INDEX as SPEAR_INDEX, PALETTE as SPEAR_PALETTE, build_spearman_parts
    from .procedural_thief import INDEX as THIEF_INDEX, PALETTE as THIEF_PALETTE, build_thief_parts
else:
    from export_scene_viewer import build_viewer_html
    from humanoid_base3h import TILE_VOX
    from humanoid_rig3h import build_clips_from_config, export_rigged_humanoid_glb
    from procedural_axe_warrior import INDEX as AXE_INDEX, PALETTE as AXE_PALETTE, build_axe_warrior_parts
    from procedural_spearman import INDEX as SPEAR_INDEX, PALETTE as SPEAR_PALETTE, build_spearman_parts
    from procedural_thief import INDEX as THIEF_INDEX, PALETTE as THIEF_PALETTE, build_thief_parts


ROOT = Path(__file__).resolve().parents[1]
CONFIG = ROOT / "configs"
OUTPUTS = ROOT / "outputs"
VIEWER = ROOT / "viewer" / "build" / "quarter_viewer.exe"

JOB_SPECS = (
    {
        "id": "spearman",
        "title": "軽装槍兵 (3頭身)",
        "en": "Light Spearman",
        "builder": build_spearman_parts,
        "palette": SPEAR_PALETTE,
        "index": SPEAR_INDEX,
        "ortho": 2.35,
        "target_y": 0.90,
        "combat_shots": (
            ("guard", "SpearGuard", 18 / 36.0, "1. Spear Guard"),
            ("windup", "SpearThrust", 12 / 40.0, "2. Thrust Coil"),
            ("action", "SpearThrust", 17 / 40.0, "3. Spear Thrust"),
        ),
    },
    {
        "id": "axe_warrior",
        "title": "斧戦士 (3頭身)",
        "en": "Axe Warrior",
        "builder": build_axe_warrior_parts,
        "palette": AXE_PALETTE,
        "index": AXE_INDEX,
        "ortho": 2.15,
        "target_y": 0.84,
        "combat_shots": (
            ("windup", "AxeCleave", 17 / 48.0, "1. Overhead Windup"),
            ("action", "AxeCleave", 22 / 48.0, "2. Axe Cleave"),
            ("whirl", "Whirlwind", 18 / 44.0, "3. Whirlwind"),
        ),
    },
    {
        "id": "thief",
        "title": "盗賊 (3頭身)",
        "en": "Thief",
        "builder": build_thief_parts,
        "palette": THIEF_PALETTE,
        "index": THIEF_INDEX,
        "ortho": 2.12,
        "target_y": 0.84,
        "combat_shots": (
            ("crouch", "Backstab", 10 / 36.0, "1. Stealth Coil"),
            ("action", "Backstab", 16 / 36.0, "2. Backstab"),
            ("twin", "TwinSlash", 18 / 40.0, "3. Twin Slash"),
        ),
    },
)


def _capture(renders: Path, name: str, lineup, clip: int, frac: float, yaw: float, pitch: float, target: str, ortho: float, title: str, extra=()):
    out = renders / f"{name}.png"
    subprocess.run([
        str(VIEWER), "--root", str(ROOT), "--lineup", ",".join(map(str, lineup)), "--preserve-scale",
        "--clip", str(clip), "--anim-frac", str(frac), "--cam-yaw", str(yaw),
        "--cam-pitch", str(pitch), "--cam-target", target, "--ortho", str(ortho),
        "--title", title,
        "--subtitle", f"3-Head Universal Base Wave 2 | 1 tile = 1.0 m | pose {frac:.0%}",
        *extra, "--out", str(out),
    ], cwd=ROOT, check=True)


def _compose_strip(renders: Path, panels, out_name: str, crop=(350, 75, 930, 685)):
    pw, ph = crop[2] - crop[0], crop[3] - crop[1]
    sheet = Image.new("RGB", (pw * len(panels), ph + 34), (28, 32, 44))
    draw = ImageDraw.Draw(sheet)
    for i, (key, label) in enumerate(panels):
        with Image.open(renders / f"{key}.png") as im:
            sheet.paste(im.crop(crop), (i * pw, 0))
        draw.rectangle([i * pw, ph, (i + 1) * pw, ph + 34], fill=(22, 26, 36))
        draw.text((i * pw + pw // 2 - len(label) * 3, ph + 9), label, fill=(242, 240, 232))
    sheet.save(renders / out_name)


def build_wave2_scene(scene_dir: Path):
    scene_dir.mkdir(parents=True, exist_ok=True)
    floor_a = OUTPUTS / "srpg_demon_castle_v2" / "glb" / "demon_floor.glb"
    floor_b = OUTPUTS / "srpg_demon_castle_v2" / "glb" / "demon_floor_alt.glb"
    assets, placements = [], []
    if floor_a.exists() and floor_b.exists():
        assets = [
            {"id": "floor_a", "glb": "../../srpg_demon_castle_v2/glb/demon_floor.glb"},
            {"id": "floor_b", "glb": "../../srpg_demon_castle_v2/glb/demon_floor_alt.glb"},
        ]
        for gx in range(-3, 4):
            for gz in range(-1, 5):
                placements.append({
                    "asset": "floor_a" if (gx + gz) % 2 == 0 else "floor_b",
                    "x": gx, "y": 0.0, "z": gz, "yaw": ((gx * 3 + gz) % 4) * 90,
                })
    units = [
        {
            "id": "spearman",
            "glb": "../../spearman/glb/spearman.glb",
            "x": -1.35, "y": 0.0, "z": 0.0, "yaw": 0.0, "scale": 1.0,
            "clips": ["Idle", "Walk", "SpearGuard", "SpearThrust"],
        },
        {
            "id": "axe_warrior",
            "glb": "../../axe_warrior/glb/axe_warrior.glb",
            "x": 0.0, "y": 0.0, "z": 0.0, "yaw": 0.0, "scale": 1.0,
            "clips": ["Idle", "Walk", "AxeCleave", "Whirlwind"],
        },
        {
            "id": "thief",
            "glb": "../../thief/glb/thief.glb",
            "x": 1.35, "y": 0.0, "z": 0.0, "yaw": 0.0, "scale": 1.0,
            "clips": ["Idle", "Walk", "Backstab", "TwinSlash"],
        },
    ]
    title = "3頭身ジョブ第2弾 (軽装槍兵・斧戦士・盗賊)"
    layout = {
        "title": title,
        "width": 7,
        "depth": 6,
        "assets": assets,
        "placements": placements,
        "units": units,
        "viewer": {
            "bg": 0x1b1e2c,
            "hemi_sky": 0xfff8f0,
            "hemi_ground": 0x5c5268,
            "hemi_intensity": 1.14,
            "sun_intensity": 1.40,
            "rim_intensity": 0.36,
            "tx": 0.0, "ty": 0.86, "tz": 0.15,
            "yaw": 20, "pitch": 18,
            "frustum": 2.75, "zoom": 1.0, "warmup": 0.0,
        },
    }
    (scene_dir / "layout.json").write_text(json.dumps(layout, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    html = build_viewer_html(scene_dir, title, stage_height=520)
    (scene_dir / "viewer.html").write_text(html, encoding="utf-8")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--no-renders", action="store_true")
    args = parser.parse_args()

    all_metrics = {}
    for spec in JOB_SPECS:
        jid = spec["id"]
        skel_cfg = json.loads((CONFIG / f"{jid}_skeleton.json").read_text(encoding="utf-8"))
        anim_cfg = json.loads((CONFIG / f"{jid}_animations.json").read_text(encoding="utf-8"))
        bones = skel_cfg["bones"]
        clips = build_clips_from_config(anim_cfg)
        vpm = float(skel_cfg.get("vox_per_meter", 70.0))

        parts = spec["builder"](spec["index"])
        out_dir = OUTPUTS / jid
        glb = out_dir / "glb" / f"{jid}.glb"
        all_metrics[jid] = export_rigged_humanoid_glb(
            glb, parts, spec["palette"], spec["index"], bones, clips,
            vox_per_meter=vpm, tile_vox=TILE_VOX,
        )

        if not args.no_renders:
            renders = out_dir / "renders"
            renders.mkdir(parents=True, exist_ok=True)
            idx = {name: i for i, name in enumerate(clips)}
            ty, o = spec["target_y"], spec["ortho"]
            for name, clip, frac, yaw, pitch, ortho in (
                ("front", "Idle", 0.0, 0, 5, o),
                ("left", "Idle", 0.0, 90, 5, o),
                ("back", "Idle", 0.0, 180, 5, o),
                ("right", "Idle", 0.0, -90, 5, o),
                ("quarter", "Idle", 0.0, 28, 20, o + 0.12),
            ):
                _capture(renders, name, [glb], idx[clip], frac, yaw, pitch, f"0,{ty},0", ortho, f"{spec['en']} | {name}")
            _compose_strip(renders, [("front", "Front"), ("left", "Left"), ("back", "Back"), ("right", "Right")], "four_view_sheet.png")

            panels = []
            for key, clip_name, frac, label in spec["combat_shots"]:
                _capture(renders, key, [glb], idx[clip_name], frac, 32, 18, f"0,{ty},0.08", o + 0.45, f"{spec['en']} | {label}")
                panels.append((key, label))
            _compose_strip(renders, panels, "combat_strip.png", crop=(300, 65, 980, 690))

    print(json.dumps(all_metrics, indent=2), flush=True)

    # 第2弾トリオビューワー＋ラインナップ＆全7ジョブ勢揃いラインナップ！
    wave2_dir = OUTPUTS / "wave2_jobs"
    build_wave2_scene(wave2_dir / "scene")
    if not args.no_renders:
        w2_renders = wave2_dir / "renders"
        w2_renders.mkdir(parents=True, exist_ok=True)
        trio = [
            OUTPUTS / "spearman" / "glb" / "spearman.glb",
            OUTPUTS / "axe_warrior" / "glb" / "axe_warrior.glb",
            OUTPUTS / "thief" / "glb" / "thief.glb",
        ]
        _capture(
            w2_renders, "wave2_lineup", trio, 0, 0.0, 20, 16, "0,0.88,0", 3.45,
            "3-Head Universal Base Wave 2: Light Spearman | Axe Warrior | Thief",
            ("--spacing", "1.30"),
        )
        all7 = [
            OUTPUTS / "swordswoman" / "glb" / "swordswoman.glb",
            OUTPUTS / "archer" / "glb" / "archer.glb",
            OUTPUTS / "mage" / "glb" / "mage.glb",
            OUTPUTS / "heavy_knight" / "glb" / "heavy_knight.glb",
            *trio,
        ]
        if all(p.exists() for p in all7):
            _capture(
                w2_renders, "all7_roster_lineup", all7, 0, 0.0, 16, 15, "0,0.88,0", 5.85,
                "3-Head Universal Base All-Stars (7 Jobs): Sword | Archer | Mage | Knight | Spear | Axe | Thief",
                ("--spacing", "1.18"),
            )


if __name__ == "__main__":
    main()
