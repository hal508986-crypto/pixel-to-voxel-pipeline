"""E5a の静止画・GIFと、同一プロセス交互 A/B の計測結果を出力する。"""

import argparse
import json

import numpy as np
from PIL import Image, ImageDraw

from build_envfx_foliage_fixtures import OUT, build_foliage_fixtures, variant_path
from envfx_schema import ROOT
from run_envfx_e0_e1_bench import VIEWERS, run_viewer


REVIEW = OUT / "e5a_fix"
SCENES = OUT / "scenes"
VIEWS = {
    "field": ("field_30x30_envfx_e5a_outline", 23, "14.5,0.7,14.5"),
    "close": ("foliage_close_e5a", 4.4, "0.8,0.85,0.95"),
    "pine": ("e5a_fix/pine", 2.7, "0,0.85,0"),
    "lod": ("field_30x30_envfx_e5a_outline", 27, "14.5,0.7,14.5"),
}
FPS = 12
FRAMES = 72
BENCH_TIME = 0.91


def capture_review():
    path = variant_path("pine")
    (REVIEW / "pine.scene").write_text(
        f"{path.relative_to(ROOT).as_posix()} 0 0 0 0 1 1 0 0 envfx={path.stem}\n", encoding="utf-8")
    differences = {}
    for name, (scene_id, ortho, target) in VIEWS.items():
        scene = (OUT if name == "pine" else SCENES) / f"{scene_id}.scene"
        opts = ("--ortho", ortho, "--cam-target", target, "--shadow", "--scene-outline", "--outline-mode", "legacy")
        if name == "pine":
            opts += ("--cam-pitch", 21)
        if name == "close":
            opts += ("--cam-pitch", 21)
        size = (640, 460) if name == "pine" else (640, 360)
        panel = Image.new("RGB", (size[0] * 3, size[1] + 24))
        draw = ImageDraw.Draw(panel)
        images = {}
        wind_speed = 4 if name == "field" else 8
        for i, (label, quality, speed) in enumerate((("Calm", "medium", 0), ("Low", "low", wind_speed),
                                                     ("Medium", "medium", wind_speed))):
            output = REVIEW / f"{name}_{label.lower()}.png"
            run_viewer(VIEWERS["dgpu"], scene, True, *opts, "--wind-speed", speed,
                       "--envfx-quality", quality, "--out", output, time=BENCH_TIME)
            with Image.open(output) as frame:
                images[label] = np.array(frame.convert("RGB"))
                if name == "pine":
                    frame = frame.crop((430, 190, 850, 492))
                panel.paste(frame.resize(size, Image.Resampling.NEAREST if name == "pine" else Image.Resampling.LANCZOS),
                            (i * size[0], 24))
            draw.text((i * size[0] + 10, 6), label, fill="white")
        panel.save(REVIEW / f"{name}_comparison.png")
        differences[name] = {label: int(np.count_nonzero(np.any(images["Calm"] != image, axis=-1)))
                             for label, image in images.items() if label != "Calm"}
        if name == "pine":
            continue
        for quality in ("low", "medium"):
            capture_gif(scene, opts, name, quality, wind_speed)
    (REVIEW / "rgb_difference.json").write_text(json.dumps(differences, indent=2) + "\n", encoding="utf-8")


def capture_gif(scene, opts, name, quality, wind_speed):
    folder = REVIEW / f"{name}_{quality}_frames"
    sequence = ("--capture-ortho-end", 34) if name == "lod" else ()
    run_viewer(VIEWERS["dgpu"], scene, True, *opts, *sequence,
               "--wind-speed", wind_speed, "--envfx-quality", quality,
               "--capture-seq", FRAMES, "--capture-fps", FPS,
               "--out-dir", folder, time=-1)
    frames = []
    for index in range(FRAMES):
        with Image.open(folder / f"frame_{index:06d}.png") as image:
            frames.append(image.convert("RGB").resize((800, 450), Image.Resampling.LANCZOS))
    # 全フレームでパレットを共有する。
    swatches = Image.new("RGB", (800, 450 * 8))
    for i, image in enumerate(frames[::9]):
        swatches.paste(image, (0, i * 450))
    palette = swatches.quantize(colors=256)
    indexed = [frame.quantize(palette=palette, dither=Image.Dither.NONE) for frame in frames]
    indexed[0].save(REVIEW / f"{name}_{quality}.gif", save_all=True, append_images=indexed[1:],
                    duration=round(1000 / FPS), loop=0)


def benchmark(frames, warmup, quality, adapters, repetitions):
    directory = REVIEW / "bench"
    directory.mkdir(parents=True, exist_ok=True)
    cases = {
        "900_near": ("foliage_900", 16),
        "field": ("field_30x30_envfx_e5a", 23),
        "900_far": ("foliage_900", 40),
    }
    rows = []
    for gpu in adapters:
        for name, (scene, ortho) in cases.items():
            for repeat in range(1, repetitions + 1):
                output = directory / f"{gpu}_{quality}_{name}_{repeat}.json"
                run_viewer(VIEWERS[gpu], SCENES / f"{scene}.scene", True, "--ortho", ortho,
                           "--envfx-bench", "--bench-wind-ab", "--bench-mode", "face_cull", "--shadow",
                           "--wind-speed", 8, "--envfx-quality", quality,
                           "--bench-frames", frames, "--bench-warmup", warmup, "--bench-json", output, time=BENCH_TIME)
                row = json.loads(output.read_text(encoding="utf-8"))
                if not row["render_settings"]["shadow"] or row["wind_on"]["shadow_calls"] == 0:
                    raise ValueError(f"{output}: shadow pass did not run")
                if (row["wind_off_gpu_ms"]["samples"] + row["wind_on_gpu_ms"]["samples"] != frames
                        or row["gpu_ms"]["pending_samples"] != 0):
                    raise ValueError(f"{output}: incomplete GPU measurements")
                # 人工シーンは樹木のみ。実マップでは他の環境効果の draw call が両群に入る。
                wind_active = row["wind_on"]["envfx_calls"] > row["wind_off"]["envfx_calls"]
                rows.append(dict(gpu=gpu, name=name, ortho=ortho, wind_active=wind_active,
                                 repeat=repeat, file=output.name, **row))
                print(gpu, quality, name, repeat, wind_active, row["gpu_renderer"],
                      row["wind_off_gpu_ms"]["p95"], row["wind_on_gpu_ms"]["p95"], flush=True)
    (directory / f"summary_{quality}.json").write_text(json.dumps(rows, indent=2) + "\n", encoding="utf-8")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("capture", "bench"))
    parser.add_argument("--frames", type=int, default=240)
    parser.add_argument("--warmup", type=int, default=100)
    parser.add_argument("--repetitions", type=int, default=3)
    parser.add_argument("--quality", choices=("low", "medium", "high"), default="medium")
    parser.add_argument("--gpu", nargs="+", choices=tuple(VIEWERS), default=tuple(VIEWERS))
    parser.add_argument("--reuse-assets", action="store_true")
    args = parser.parse_args()
    if not args.reuse_assets:
        build_foliage_fixtures()
    REVIEW.mkdir(parents=True, exist_ok=True)
    if args.mode == "capture":
        capture_review()
    else:
        benchmark(args.frames, args.warmup, args.quality, args.gpu, args.repetitions)


if __name__ == "__main__":
    main()
