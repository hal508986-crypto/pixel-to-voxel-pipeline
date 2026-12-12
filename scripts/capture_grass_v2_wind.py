"""草原タイル v2 の風を quarter_viewer.exe で撮る（E5b-2 の草の撮影と同じ条件）。Windows 専用。

    .\\.venv\\Scripts\\python.exe scripts\\build_srpg_grass_v2.py          # 先に GLB を作る
    .\\.venv\\Scripts\\python.exe scripts\\capture_grass_v2_wind.py
    .\\.venv\\Scripts\\python.exe scripts\\capture_grass_v2_wind.py --wind-dir 90      # 風向き（度）を指定
    .\\.venv\\Scripts\\python.exe scripts\\capture_grass_v2_wind.py --eight            # v2 を 8 方向それぞれ撮る

- 初期版（outputs/srpg_terrain/glb）と v2（outputs/srpg_grass_v2/glb）を同じ 24×24 配置で撮る。
- sidecar は configs/envfx/<GLB の stem>.envfx.json を viewer が自動で読む（grass、明暗帯の風）。
- 風向きは viewer の `--wind-dir`（yaw 度。0 = 東へ、90 = 南へ、180 = 西へ、270 = 北へ。既定 25）。
  明暗帯の向きは uniform 1 つなので、方向を変えても負荷は変わらない。
- 出力: outputs/srpg_grass_v2/wind_capture/<initial|v2>/{off,calm,wind}/ と左右比較 GIF、comparison.json。
  `--eight` は outputs/srpg_grass_v2/wind_capture_8dir/<方向>/ と 8 方向の一覧 GIF。
"""
import argparse
import json
import subprocess
from pathlib import Path

import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "outputs/srpg_grass_v2/wind_capture"
OUT_8DIR = ROOT / "outputs/srpg_grass_v2/wind_capture_8dir"
# scripts/grass_wind_preview.py の WIND_DIRECTIONS_8 と同じ（吹いていく向き → yaw 度）
WIND_DIRECTIONS_8 = {"E": 0.0, "SE": 45.0, "S": 90.0, "SW": 135.0, "W": 180.0, "NW": 225.0, "N": 270.0, "NE": 315.0}
SETS = {
    "initial": ("outputs/srpg_terrain/glb", ("tile_grass_flowers", "tile_grass_plain", "tile_meadow_h1")),
    "v2": ("outputs/srpg_grass_v2/glb", ("tile_grass_flowers_v2", "tile_grass_plain_v2", "tile_grass_plain_v2b",
                                         "tile_grass_plain_v2c", "tile_meadow_h1_v2",
                                         "tile_grass_plain_v2d", "tile_grass_plain_v2e", "tile_grass_plain_v2f",
                                         "tile_grass_clover_v2", "tile_grass_pebbles_v2", "tile_grass_bare_v2",
                                         "tile_grass_dry_v2", "tile_grass_flowers_v2b")),
}


def write_scene(path: Path, folder: str, names) -> None:
    lines = []
    for z in range(24):
        for x in range(24):
            name = names[(x * 7 + z * 3 + (x * z) % 5) % len(names)]
            lines.append(f"{folder}/{name}.glb {x} 0 {z} 0 1 0 0 0")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def capture(out: Path, scene: Path, wind_dir: float = 25.0) -> dict:
    exe = ROOT / "viewer/build/quarter_viewer.exe"
    common = [str(exe), "--scene", str(scene), "--ortho", "23", "--cam-target", "11.5,0,11.5",
              "--cam-yaw", "45", "--cam-pitch", "35", "--no-hud", "--capture-fps", "6"]
    for name, fx, speed, frames in [("off", "0", "8", 1), ("calm", "1", "0", 1), ("wind", "1", "8", 36)]:
        dest = out / name
        dest.mkdir()
        cmd = common + ["--envfx", fx, "--wind-speed", speed, "--wind-dir", f"{wind_dir:g}",
                        "--capture-seq", str(frames), "--out-dir", str(dest)]
        run = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True, errors="replace")
        (dest / "viewer.log").write_text(run.stdout + run.stderr, encoding="utf-8")
        if run.returncode:
            raise RuntimeError(f"{out.name}/{name}: {run.returncode}")
        if "[ENVFX WARNING]" in run.stdout + run.stderr:
            raise RuntimeError(f"{out.name}/{name}: sidecar warning, see {dest / 'viewer.log'}")
    read = lambda p: np.asarray(Image.open(p).convert("RGB"))
    files = {n: sorted((out / n).glob("frame_*.png")) for n in ("off", "calm", "wind")}
    off, calm = read(files["off"][0]), read(files["calm"][0])
    frames = [read(p) for p in files["wind"]]
    return {"off_calm_changed_pixels": int(np.any(off != calm, axis=2).sum()),
            "wind_first_last_changed_pixels": int(np.any(frames[0] != frames[-1], axis=2).sum()),
            "frames": frames, "off": off}


def check_glbs(key: str) -> None:
    folder, names = SETS[key]
    missing = [n for n in names if not (ROOT / folder / f"{n}.glb").exists()]
    if missing:
        raise FileNotFoundError(f"{key}: missing GLB {missing}")


def eight_directions():
    check_glbs("v2")
    OUT_8DIR.mkdir(parents=True, exist_ok=False)
    scene = OUT_8DIR / "grass.scene"
    write_scene(scene, *SETS["v2"])
    results = {}
    for name, yaw in WIND_DIRECTIONS_8.items():
        (OUT_8DIR / name).mkdir()
        results[name] = capture(OUT_8DIR / name, scene, yaw)
    order = [["N", "NE", "E", "SE"], ["S", "SW", "W", "NW"]]
    frames = len(results["N"]["frames"])
    sheet = [Image.fromarray(np.concatenate([np.concatenate([results[n]["frames"][f] for n in row], axis=1)
                                             for row in order], axis=0)) for f in range(frames)]
    sheet = [im.resize((im.width // 2, im.height // 2)) for im in sheet]
    sheet[0].save(OUT_8DIR / "wind_v2_8_directions.gif", save_all=True, append_images=sheet[1:], duration=167, loop=0)
    report = {n: {"yaw_deg": WIND_DIRECTIONS_8[n], **{m: v for m, v in r.items() if m not in ("frames", "off")}}
              for n, r in results.items()}
    (OUT_8DIR / "comparison.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(report)
    for name, r in report.items():
        assert r["off_calm_changed_pixels"] == 0 and r["wind_first_last_changed_pixels"] > 0, name


def main(wind_dir: float = 25.0):
    for key in SETS:
        check_glbs(key)
    OUT.mkdir(parents=True, exist_ok=False)
    results = {}
    for key, (folder, names) in SETS.items():
        (OUT / key).mkdir()
        scene = OUT / key / "grass.scene"
        write_scene(scene, folder, names)
        results[key] = capture(OUT / key, scene, wind_dir)
    images = [Image.fromarray(np.concatenate((a, b), axis=1))
              for a, b in zip(results["initial"]["frames"], results["v2"]["frames"])]
    images[0].save(OUT / "wind_initial_left_v2_right.gif", save_all=True, append_images=images[1:], duration=167, loop=0)
    report = {k: {m: v for m, v in r.items() if m not in ("frames", "off")} for k, r in results.items()}
    (OUT / "comparison.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(report)
    for key, r in report.items():
        assert r["off_calm_changed_pixels"] == 0 and r["wind_first_last_changed_pixels"] > 0, key


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--wind-dir", type=float, default=25.0, help="風向き yaw 度（-360..360）")
    ap.add_argument("--eight", action="store_true", help="v2 を 8 方向それぞれで撮る")
    args = ap.parse_args()
    eight_directions() if args.eight else main(args.wind_dir)
