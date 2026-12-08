r"""3頭身汎用素体から横展開した3ジョブ（エルフ弓兵・ファンタジー魔導士・重騎士）を一括 GLB 出力・Khronos 検証し、
各ジョブ4面図＆アクション撮影＋4人パーティーラインナップ＆ビューワーを生成する。

使い方:
  .\.venv\Scripts\python.exe scripts\build_party_jobs.py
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
    from .procedural_archer import INDEX as ARCHER_INDEX, PALETTE as ARCHER_PALETTE, build_archer_parts
    from .procedural_heavy_knight import INDEX as KNIGHT_INDEX, PALETTE as KNIGHT_PALETTE, build_heavy_knight_parts
    from .procedural_mage import INDEX as MAGE_INDEX, PALETTE as MAGE_PALETTE, build_mage_parts
    from .swordswoman_rig import iai_vfx
else:
    from export_scene_viewer import build_viewer_html
    from humanoid_base3h import TILE_VOX
    from humanoid_rig3h import build_clips_from_config, export_rigged_humanoid_glb
    from procedural_archer import INDEX as ARCHER_INDEX, PALETTE as ARCHER_PALETTE, build_archer_parts
    from procedural_heavy_knight import INDEX as KNIGHT_INDEX, PALETTE as KNIGHT_PALETTE, build_heavy_knight_parts
    from procedural_mage import INDEX as MAGE_INDEX, PALETTE as MAGE_PALETTE, build_mage_parts
    from swordswoman_rig import iai_vfx


ROOT = Path(__file__).resolve().parents[1]
CONFIG = ROOT / "configs"
OUTPUTS = ROOT / "outputs"
VIEWER = ROOT / "viewer" / "build" / "quarter_viewer.exe"

JOB_SPECS = (
    {
        "id": "archer",
        "title": "エルフ弓兵 (3頭身)",
        "en": "Elf Archer",
        "builder": build_archer_parts,
        "palette": ARCHER_PALETTE,
        "index": ARCHER_INDEX,
        "action_clip": "BowShoot",
        "vfx_clip": "WindShot",
        "ortho": 2.15,
        "target_y": 0.84,
    },
    {
        "id": "mage",
        "title": "ファンタジー魔導士 (3頭身)",
        "en": "Fantasy Mage",
        "builder": build_mage_parts,
        "palette": MAGE_PALETTE,
        "index": MAGE_INDEX,
        "action_clip": "StaffCast",
        "vfx_clip": "MagicBlast",
        "ortho": 2.38,
        "target_y": 0.94,
    },
    {
        "id": "heavy_knight",
        "title": "重騎士 (3頭身)",
        "en": "Heavy Knight",
        "builder": build_heavy_knight_parts,
        "palette": KNIGHT_PALETTE,
        "index": KNIGHT_INDEX,
        "action_clip": "HeavySlash",
        "vfx_clip": None,
        "ortho": 2.28,
        "target_y": 0.88,
    },
)


def _capture(renders: Path, name: str, lineup, clip: int, frac: float, yaw: float, pitch: float, target: str, ortho: float, title: str, extra=()):
    out = renders / f"{name}.png"
    subprocess.run([
        str(VIEWER), "--root", str(ROOT), "--lineup", ",".join(map(str, lineup)), "--preserve-scale",
        "--clip", str(clip), "--anim-frac", str(frac), "--cam-yaw", str(yaw),
        "--cam-pitch", str(pitch), "--cam-target", target, "--ortho", str(ortho),
        "--title", title,
        "--subtitle", f"3-Head Universal Base Job | 1 tile = 1.0 m | pose {frac:.0%}",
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


def build_party_scene(scene_dir: Path, job_vfx: dict):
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
            for gz in range(-1, 6):
                placements.append({
                    "asset": "floor_a" if (gx + gz) % 2 == 0 else "floor_b",
                    "x": gx, "y": 0.0, "z": gz, "yaw": ((gx * 3 + gz) % 4) * 90,
                })
    units = [
        {
            "id": "swordswoman",
            "glb": "../../swordswoman/glb/swordswoman.glb",
            "x": -1.95, "y": 0.0, "z": 0.0, "yaw": 0.0, "scale": 1.0,
            "clips": ["Idle", "Walk", "Ready", "IaiSlash", "FlameSlash"],
            "vfx": iai_vfx(),
        },
        {
            "id": "archer",
            "glb": "../../archer/glb/archer.glb",
            "x": -0.65, "y": 0.0, "z": 0.0, "yaw": 0.0, "scale": 1.0,
            "clips": ["Idle", "Walk", "BowShoot", "WindShot"],
            **({"vfx": job_vfx["archer"]} if "archer" in job_vfx else {}),
        },
        {
            "id": "mage",
            "glb": "../../mage/glb/mage.glb",
            "x": 0.65, "y": 0.0, "z": 0.0, "yaw": 0.0, "scale": 1.0,
            "clips": ["Idle", "Walk", "StaffCast", "MagicBlast"],
            **({"vfx": job_vfx["mage"]} if "mage" in job_vfx else {}),
        },
        {
            "id": "heavy_knight",
            "glb": "../../heavy_knight/glb/heavy_knight.glb",
            "x": 1.95, "y": 0.0, "z": 0.0, "yaw": 0.0, "scale": 1.0,
            "clips": ["Idle", "Walk", "Guard", "HeavySlash"],
        },
    ]
    title = "3頭身パーティー 4ジョブ勢揃い (剣士・弓兵・魔導士・重騎士)"
    layout = {
        "title": title,
        "width": 7,
        "depth": 7,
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
            "tx": 0.0, "ty": 0.90, "tz": 0.85,
            "yaw": 24, "pitch": 20,
            "frustum": 3.45, "zoom": 1.0, "warmup": 0.0,
        },
    }
    (scene_dir / "layout.json").write_text(json.dumps(layout, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    html = build_viewer_html(scene_dir, title, stage_height=520)
    (scene_dir / "viewer.html").write_text(html, encoding="utf-8")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--no-renders", action="store_true")
    parser.add_argument("--only", nargs="*", default=None)
    args = parser.parse_args()

    all_metrics = {}
    job_vfx = {}
    for spec in JOB_SPECS:
        jid = spec["id"]
        if args.only and jid not in args.only:
            continue
        skel_cfg = json.loads((CONFIG / f"{jid}_skeleton.json").read_text(encoding="utf-8"))
        anim_cfg = json.loads((CONFIG / f"{jid}_animations.json").read_text(encoding="utf-8"))
        bones = skel_cfg["bones"]
        clips = build_clips_from_config(anim_cfg)
        vpm = float(skel_cfg.get("vox_per_meter", 70.0))

        if spec["vfx_clip"] and "vfx_origin" in skel_cfg:
            job_vfx[jid] = {
                "clip": spec["vfx_clip"],
                "floor_y": 0.0,
                **skel_cfg["vfx_origin"],
                **anim_cfg["clips"][spec["vfx_clip"]]["vfx"],
            }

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
            ty = spec["target_y"]
            o = spec["ortho"]
            for name, clip, frac, yaw, pitch, ortho in (
                ("front", "Idle", 0.0, 0, 5, o),
                ("left", "Idle", 0.0, 90, 5, o),
                ("back", "Idle", 0.0, 180, 5, o),
                ("right", "Idle", 0.0, -90, 5, o),
                ("quarter", "Idle", 0.0, 28, 20, o + 0.12),
                ("action", spec["action_clip"], clips[spec["action_clip"]]["peak"], 30, 20, o + 0.35),
            ):
                _capture(renders, name, [glb], idx[clip], frac, yaw, pitch, f"0,{ty},0", ortho, f"{spec['en']} | {name}")
            _compose_strip(renders, [("front", "Front"), ("left", "Left"), ("back", "Back"), ("right", "Right")], "four_view_sheet.png")
            if jid == "heavy_knight":
                _capture(renders, "guard_front", [glb], idx["Guard"], 16 / 44.0, 6, 12, f"0,{ty},0", o + 0.25, "Heavy Knight | Guard Front")
                _capture(renders, "guard_3q", [glb], idx["Guard"], 16 / 44.0, 32, 18, f"0,{ty},0", o + 0.30, "Heavy Knight | Guard 3/4")
                _capture(renders, "slash_windup", [glb], idx["HeavySlash"], 16 / 48.0, 32, 18, f"0,{ty + 0.08},0", o + 0.48, "Heavy Knight | Slash Windup")
                _compose_strip(
                    renders,
                    [("guard_front", "1. Guard Front"), ("guard_3q", "2. Guard 3/4"), ("slash_windup", "3. Slash Windup"), ("action", "4. Heavy Cleave")],
                    "combat_strip.png",
                    crop=(310, 65, 970, 690),
                )
            elif jid == "mage":
                _capture(renders, "cast_invoke", [glb], idx["StaffCast"], 16 / 48.0, 28, 18, f"0,{ty + 0.06},0", o + 0.40, "Fantasy Mage | Skyward Invoke")
                _capture(renders, "cast_release", [glb], idx["StaffCast"], 22 / 48.0, 32, 18, f"0,{ty},0.10", o + 0.42, "Fantasy Mage | Arcane Release")
                _capture(renders, "cast_sustain", [glb], idx["StaffCast"], 36 / 48.0, 32, 18, f"0,{ty},0.10", o + 0.42, "Fantasy Mage | Sustain")
                _compose_strip(
                    renders,
                    [("cast_invoke", "1. Skyward Invoke"), ("cast_release", "2. Arcane Release"), ("cast_sustain", "3. Spell Sustain")],
                    "combat_strip.png",
                    crop=(310, 65, 970, 690),
                )

    print(json.dumps(all_metrics, indent=2), flush=True)

    # 4人パーティー統合シーン＆ラインナップ
    party_dir = OUTPUTS / "party3h"
    build_party_scene(party_dir / "scene", job_vfx)
    if not args.no_renders:
        party_renders = party_dir / "renders"
        party_renders.mkdir(parents=True, exist_ok=True)
        lineup = [
            OUTPUTS / "swordswoman" / "glb" / "swordswoman.glb",
            OUTPUTS / "archer" / "glb" / "archer.glb",
            OUTPUTS / "mage" / "glb" / "mage.glb",
            OUTPUTS / "heavy_knight" / "glb" / "heavy_knight.glb",
        ]
        _capture(
            party_renders, "party_lineup", lineup, 0, 0.0, 18, 16, "0,0.88,0", 4.15,
            "3-Head Universal Base Party: Swordswoman | Elf Archer | Fantasy Mage | Heavy Knight",
            ("--spacing", "1.30"),
        )
        _capture(
            party_renders, "party_front", lineup, 0, 0.0, 0, 5, "0,0.88,0", 4.05,
            "3-Head Universal Base Party (Front Lineup)",
            ("--spacing", "1.30"),
        )


if __name__ == "__main__":
    main()
