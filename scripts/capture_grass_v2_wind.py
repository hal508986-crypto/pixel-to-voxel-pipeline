"""草原タイル v2 の風を quarter_viewer.exe で撮る（E5b-2 の草の撮影と同じ条件）。Windows 専用。

    .\\.venv\\Scripts\\python.exe scripts\\build_srpg_grass_v2.py          # 先に GLB を作る
    .\\.venv\\Scripts\\python.exe scripts\\capture_grass_v2_wind.py

- 初期版（outputs/srpg_terrain/glb）と v2（outputs/srpg_grass_v2/glb）を同じ 24×24 配置で撮る。
- sidecar は configs/envfx/<GLB の stem>.envfx.json を viewer が自動で読む（grass、明暗帯の風）。
- 出力: outputs/srpg_grass_v2/wind_capture/<initial|v2>/{off,calm,wind}/ と左右比較 GIF、comparison.json。
"""
import json
import subprocess
from pathlib import Path

import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "outputs/srpg_grass_v2/wind_capture"
SETS = {
    "initial": ("outputs/srpg_terrain/glb", ("tile_grass_flowers", "tile_grass_plain", "tile_meadow_h1")),
    "v2": ("outputs/srpg_grass_v2/glb", ("tile_grass_flowers_v2", "tile_grass_plain_v2", "tile_grass_plain_v2b",
                                         "tile_grass_plain_v2c", "tile_meadow_h1_v2")),
}


def write_scene(path: Path, folder: str, names) -> None:
    lines = []
    for z in range(24):
        for x in range(24):
            name = names[(x * 7 + z * 3 + (x * z) % 5) % len(names)]
            lines.append(f"{folder}/{name}.glb {x} 0 {z} 0 1 0 0 0")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def capture(out: Path, scene: Path) -> dict:
    exe = ROOT / "viewer/build/quarter_viewer.exe"
    common = [str(exe), "--scene", str(scene), "--ortho", "23", "--cam-target", "11.5,0,11.5",
              "--cam-yaw", "45", "--cam-pitch", "35", "--no-hud", "--capture-fps", "6"]
    for name, fx, speed, frames in [("off", "0", "8", 1), ("calm", "1", "0", 1), ("wind", "1", "8", 36)]:
        dest = out / name
        dest.mkdir()
        cmd = common + ["--envfx", fx, "--wind-speed", speed, "--capture-seq", str(frames), "--out-dir", str(dest)]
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


def main():
    OUT.mkdir(parents=True, exist_ok=False)
    results = {}
    for key, (folder, names) in SETS.items():
        missing = [n for n in names if not (ROOT / folder / f"{n}.glb").exists()]
        if missing:
            raise FileNotFoundError(f"{key}: missing GLB {missing}")
        (OUT / key).mkdir()
        scene = OUT / key / "grass.scene"
        write_scene(scene, folder, names)
        results[key] = capture(OUT / key, scene)
    images = [Image.fromarray(np.concatenate((a, b), axis=1))
              for a, b in zip(results["initial"]["frames"], results["v2"]["frames"])]
    images[0].save(OUT / "wind_initial_left_v2_right.gif", save_all=True, append_images=images[1:], duration=167, loop=0)
    report = {k: {m: v for m, v in r.items() if m not in ("frames", "off")} for k, r in results.items()}
    (OUT / "comparison.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(report)
    for key, r in report.items():
        assert r["off_calm_changed_pixels"] == 0 and r["wind_first_last_changed_pixels"] > 0, key


if __name__ == "__main__":
    main()
