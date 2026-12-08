"""敵ビューワー(hd2d_enemy_viewer)で 8 体のピーク VFX ショットと回転ストリップを撮影・合成する。

実機ビューワーを --out 付きで起動（ウィンドウなしの 1 フレーム撮影）し、結果を Pillow で
4x2 コンタクトシートと、黒炎竜・ゴーレムの 0/45/90/135/180/270° ターンテーブル帯にまとめる。
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[1]
REVIEW = ROOT / "outputs" / "enemies_hd2d" / "_review"
CATALOG = ROOT / "outputs" / "enemies_hd2d" / "enemy_catalog.json"

# 各敵の「ピーク VFX」を見せるクリップ（カタログに存在することを実行時に検証する）。
PEAK_CLIPS = {
    "golem": "DoubleSlam", "skeleton_spear": "SpearSweep", "slime_v2": "SlimeSpit", "wyvern": "FireballSpit",
    "zombie": "FrenzyClaw", "blackflame_dragon": "Breath", "magma_tiger": "RoarBreath", "ice_wolf_guardian": "IceBreath",
}
STRIP_YAWS = (0, 45, 90, 135, 180, 270)
STRIP_ENEMIES = ("blackflame_dragon", "golem")


def font(size: int) -> ImageFont.FreeTypeFont:
    for name in ("NotoSansJP-VF.ttf", "meiryo.ttc", "arial.ttf"):
        try:
            return ImageFont.truetype(f"C:/Windows/Fonts/{name}", size)
        except OSError:
            continue
    return ImageFont.load_default()


def peak_time(catalog: dict, enemy_id: str) -> tuple[str, float]:
    enemy = next(e for e in catalog["enemies"] if e["id"] == enemy_id)
    clip = next(c for c in enemy["clips"] if c["name"] == PEAK_CLIPS[enemy_id])
    effect = clip["vfx"][0]
    return clip["name"], effect["trigger_time_sec"] + 0.45 * effect["duration_sec"]


def capture(exe: Path, enemy: str, clip: str, time: float, out: Path, yaw: float = 0, hud: bool = True) -> None:
    out.parent.mkdir(parents=True, exist_ok=True)
    command = [str(exe), "--enemy", enemy, "--clip", clip, "--time", f"{time:.4f}", "--yaw", str(yaw),
               "--hud", "1" if hud else "0", "--out", str(out)]
    result = subprocess.run(command, cwd=ROOT, capture_output=True, text=True, timeout=300)
    if result.returncode != 0 or not out.is_file():
        raise RuntimeError(f"capture failed for {enemy}: {result.stdout}{result.stderr}")
    print(result.stdout.strip())


def label(image: Image.Image, text: str, size: int = 20) -> Image.Image:
    draw = ImageDraw.Draw(image)
    f = font(size)
    box = draw.textbbox((8, 6), text, font=f)
    draw.rectangle((box[0] - 6, box[1] - 4, box[2] + 6, box[3] + 4), fill=(8, 6, 16))
    draw.text((8, 6), text, font=f, fill=(244, 214, 120))
    return image


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--exe", type=Path, default=ROOT / "viewer" / "build" / "hd2d_enemy_viewer_dgpu.exe")
    args = parser.parse_args()
    catalog = json.loads(CATALOG.read_text(encoding="utf-8"))
    captures = REVIEW / "viewer_captures"
    shots = []
    for enemy in catalog["enemies"]:
        clip, time = peak_time(catalog, enemy["id"])
        out = captures / f"{enemy['id']}_{clip}_vfx_peak.png"
        capture(args.exe, enemy["id"], clip, time, out)
        shots.append((enemy["id"], out))
    cell_w, cell_h = 640, 360
    sheet = Image.new("RGB", (cell_w * 4, cell_h * 2), (8, 6, 16))
    for index, (enemy_id, path) in enumerate(shots):
        image = Image.open(path).convert("RGB").resize((cell_w, cell_h), Image.LANCZOS)
        sheet.paste(image, ((index % 4) * cell_w, (index // 4) * cell_h))
    sheet.save(REVIEW / "viewer_all8_vfx_sheet.png")

    crop = (190, 70, 1090, 650)
    scale = 0.5
    tile_w, tile_h = int((crop[2] - crop[0]) * scale), int((crop[3] - crop[1]) * scale)
    strip = Image.new("RGB", (tile_w * len(STRIP_YAWS), tile_h * len(STRIP_ENEMIES)), (8, 6, 16))
    for row, enemy_id in enumerate(STRIP_ENEMIES):
        clip, time = peak_time(catalog, enemy_id)
        for column, yaw in enumerate(STRIP_YAWS):
            out = captures / f"rotation_{enemy_id}_{yaw:03d}.png"
            capture(args.exe, enemy_id, clip, time, out, yaw=yaw, hud=False)
            tile = Image.open(out).convert("RGB").crop(crop).resize((tile_w, tile_h), Image.LANCZOS)
            label(tile, f"{enemy_id}  yaw {yaw}")
            strip.paste(tile, (column * tile_w, row * tile_h))
    strip.save(REVIEW / "viewer_rotation_strip.png")
    print("wrote", REVIEW / "viewer_all8_vfx_sheet.png", REVIEW / "viewer_rotation_strip.png")
    return 0


if __name__ == "__main__":
    sys.exit(main())
