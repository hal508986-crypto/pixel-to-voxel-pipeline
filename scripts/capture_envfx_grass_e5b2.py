"""草と花の固定カメラ比較を新規ディレクトリに作る。"""
import json
import subprocess
from pathlib import Path

import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "outputs/envfx/e5b2/grass"


def main():
    OUT.mkdir(parents=True, exist_ok=False)
    scene = OUT / "grass.scene"
    lines = []
    for z in range(24):
        for x in range(24):
            name = ("tile_grass_flowers", "tile_grass_plain", "tile_meadow_h1")[(x + z) % 3]
            lines.append(f"outputs/srpg_terrain/glb/{name}.glb {x} 0 {z} 0 1 0 0 0")
    scene.write_text("\n".join(lines) + "\n", encoding="utf-8")
    exe = ROOT / "viewer/build/quarter_viewer.exe"
    common = [str(exe), "--scene", str(scene), "--ortho", "23", "--cam-target", "11.5,0,11.5",
              "--cam-yaw", "45", "--cam-pitch", "35", "--no-hud", "--capture-fps", "6"]
    for name, fx, speed, frames in [("off", "0", "8", 1), ("calm", "1", "0", 1), ("wind", "1", "8", 36)]:
        dest = OUT / name
        dest.mkdir()
        cmd = common + ["--envfx", fx, "--wind-speed", speed, "--capture-seq", str(frames), "--out-dir", str(dest)]
        run = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True, errors="replace")
        (dest / "viewer.log").write_text(run.stdout + run.stderr, encoding="utf-8")
        if run.returncode:
            raise RuntimeError(f"{name}: {run.returncode}")
    files = {name: sorted((OUT / name).glob("frame_*.png")) for name in ("off", "calm", "wind")}
    assert [len(files[n]) for n in ("off", "calm", "wind")] == [1, 1, 36]
    read = lambda p: np.asarray(Image.open(p).convert("RGB"))
    off, calm = read(files["off"][0]), read(files["calm"][0])
    frames = [read(p) for p in files["wind"]]
    report = {"off_calm_changed_pixels": int(np.any(off != calm, axis=2).sum()),
              "wind_first_last_changed_pixels": int(np.any(frames[0] != frames[-1], axis=2).sum()),
              "off_wind_first_changed_pixels": int(np.any(off != frames[0], axis=2).sum())}
    (OUT / "comparison.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    images = [Image.fromarray(np.concatenate((off, frame), axis=1)) for frame in frames]
    images[0].save(OUT / "grass_off_left_wind_right.gif", save_all=True, append_images=images[1:], duration=167, loop=0)
    print(report)
    assert report["off_calm_changed_pixels"] == 0 and report["wind_first_last_changed_pixels"] > 0


if __name__ == "__main__":
    main()
