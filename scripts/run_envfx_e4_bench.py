"""環境 FX の水系シーン生成、実機撮影、ベンチマーク。"""

import argparse
import json
from collections import defaultdict
from itertools import pairwise
from pathlib import Path

from PIL import Image

from build_envfx_water_fixtures import (
    FIXTURE_DIR, RIVER_EDGES, REVERSIBLE, SHAPES, asset_path, build_water_fixtures, legacy_water_path,
)
from build_srpg_field_30x30 import MAIN_RIVER_WEST, MAIN_RIVER_EAST, SPRING_CELL, WATERFALL_CELL, WATERFALL_TRIBUTARY
from envfx_schema import ROOT
import run_envfx_e0_e1_bench as e1

OUTPUT = ROOT / "outputs/envfx"
ORTHO = {1: 3, 100: 13, 900: 36, 3600: 72}
EDGE_VECTORS = {"N": (0, -1), "E": (1, 0), "S": (0, 1), "W": (-1, 0)}
INFLOWS = {
    "river_straight": "N", "river_corner": "N", "river_t_junction": "N",
    "river_cross": "NW", "river_end": "", "river_waterfall": "N",
}


def rotate(vector, quarter_turns):
    x, z = vector
    return ((x, z), (z, -x), (-x, -z), (-z, x))[quarter_turns % 4]


def _placement(shape, x, z, y=0, turns=0, reverse=False):
    path = asset_path(FIXTURE_DIR, shape)
    variant = f" envfx={path.stem}_reverse" if reverse else ""
    return f"{path.relative_to(ROOT).as_posix()} {x} {y} {z} {90 * turns} 1 0 0 0{variant}\n"


def _river_group(shape, x, z, turns=0, reverse=False):
    yield _placement(shape, x, z, turns=turns, reverse=reverse)
    for edge in RIVER_EDGES[shape]:
        dx, dz = rotate(EDGE_VECTORS[edge], turns)
        upstream = (edge in INFLOWS[shape]) != reverse
        heading = (-dx, -dz) if upstream else (dx, dz)
        # 東西・南北の軸を yaw、同じ軸上の方向を sidecar の符号で表す。
        straight_turns = int(dx != 0)
        straight_reverse = heading != rotate((0, 1), straight_turns)
        height = 0.5 if shape == "river_waterfall" and edge == "N" else 0
        yield _placement("river_straight", x + dx, z + dz, height, straight_turns, straight_reverse)


def _connections():
    # 各形状の開口に、向きと符号が一致する短い直線を接続する。
    for group, shape in enumerate(RIVER_EDGES):
        for turns in range(4 if shape in REVERSIBLE else 1):
            x, z = 4 * turns - 6, 4 * group - 8
            reverse = shape in REVERSIBLE and turns % 2 == 1
            yield from _river_group(shape, x, z, turns, reverse)
    for shape, x, z, turns in (
        ("lake_water_shore_straight", 0, 12, 0), ("lake_water_shore_inner", 1, 12, 3),
        ("lake_water_deep", 0, 13, 0), ("lake_water_shore_straight", 1, 13, 3),
        ("lake_water_deep", 0, 14, 0),
    ):
        yield _placement(shape, x, z, turns=turns)


def build_field_scene(directory):
    # 西から東の本流と、源泉から南下する支流。マップ外と睡蓮池にも接続方向を与える。
    paths = (
        ((-1, 17), *MAIN_RIVER_WEST, (20, 17)),
        ((22, 17), *MAIN_RIVER_EAST, (30, 18)),
        (SPRING_CELL, WATERFALL_CELL, *WATERFALL_TRIBUTARY, (24, 17)),
    )
    incoming = defaultdict(set)
    for path in paths:
        for (x, z), downstream in pairwise(path):
            incoming[downstream].add((x - downstream[0], z - downstream[1]))
    rows = e1.FIELD.read_text(encoding="utf-8").splitlines()
    for i, line in enumerate(rows):
        fields = line.split()
        if not fields or fields[0].startswith("#"):
            continue
        shape = Path(fields[0]).stem
        if shape not in RIVER_EDGES:
            continue
        x, z = (int(float(fields[j])) for j in (1, 3))
        turns = round(float(fields[4]) / 90)
        edges = {rotate(EDGE_VECTORS[edge], turns): edge for edge in RIVER_EDGES[shape]}
        inflows = {edges[direction] for direction in incoming[x, z]}
        fields[0] = asset_path(FIXTURE_DIR, shape).relative_to(ROOT).as_posix()
        if inflows != set(INFLOWS[shape]):
            if shape == "river_t_junction" and inflows == {"N", "W"}:
                fields.append(f"envfx=envfx_{shape}_merge_east")
            elif shape in REVERSIBLE and inflows == set(RIVER_EDGES[shape]) - set(INFLOWS[shape]):
                fields.append(f"envfx=envfx_{shape}_reverse")
            else:
                raise ValueError(f"{shape} at {(x, z)} has unsupported inflows: {inflows}")
        rows[i] = " ".join(fields)
    directory.mkdir(parents=True, exist_ok=True)
    scene = directory / "field_30x30_envfx.scene"
    scene.write_text("\n".join(rows) + "\n", encoding="utf-8")
    return scene


def build_scenes(directory=OUTPUT / "scenes"):
    directory.mkdir(parents=True, exist_ok=True)
    placements = {"water_connections": _connections(), "waterfall_close": _river_group("river_waterfall", -6, 12)}
    for count in ORTHO:
        width = round(count**0.5)
        placements[f"water_{count}"] = [
            _placement("lake_water_deep", x - width//2, z - width//2, turns=(x + 2*z) % 4)
            for z in range(width) for x in range(width)
        ]
    scenes = {}
    for name, rows in placements.items():
        path = directory / f"{name}.scene"
        path.write_text("".join(rows), encoding="utf-8")
        scenes[name] = path
    return scenes


def measure(viewer, scene, ortho, quality, warmup, frames, stem, timeout=1200):
    options = ["--ortho", ortho, "--envfx-bench", "--bench-mode", "persistent",
               "--bench-warmup", warmup, "--bench-frames", frames, "--bench-vsync", 0,
               "--bench-json", stem.with_suffix(".json"), "--bench-csv", stem.with_suffix(".csv")]
    if quality:
        options += ["--envfx-quality", quality]
    e1.run_viewer(viewer, scene, quality is not None, *options, timeout=timeout)
    report = json.loads(stem.with_suffix(".json").read_text(encoding="utf-8"))
    if report["frame_ms"]["samples"] != frames:
        raise RuntimeError(f"incomplete benchmark: {stem}")
    return report


def benchmark(viewer_keys, scenes, args):
    directory = OUTPUT / "e4_bench"
    directory.mkdir(parents=True, exist_ok=True)
    results = []
    for key in viewer_keys:
        cases = [(f"water_{count}", ORTHO[count], count) for count in args.counts] if not args.field_only else []
        if args.field or args.field_only:
            cases.append(("field_30x30_envfx", 25, None))
        for name, ortho, count in cases:
            for mode in args.modes:
                scene = scenes[name]
                quality = None if mode == "off" else mode
                runs = [measure(e1.VIEWERS[key], scene, ortho, quality, args.warmup, args.frames,
                                directory / f"{key}_{name}_{mode}_{i+1}", args.timeout)
                        for i in range(args.runs)]
                if count is not None and any(report["visible_instances"] != count for report in runs):
                    raise RuntimeError(f"benchmark did not draw all {count} tiles: {scene}")
                result = e1._aggregate(runs)
                for metric in ("active_particles", "active_spray_particles", "active_lights"):
                    result[metric] = max(report[metric] for report in runs)
                results.append(dict(viewer=key, scene=name, gpu_renderer=runs[0]["gpu_renderer"],
                                    count=count, mode=mode, result=result))
                (directory / "summary.json").write_text(json.dumps(results, indent=2) + "\n", encoding="utf-8")
                print(f"{key} {name} {mode}: done", flush=True)


def capture_e4b(viewer, scenes, directory):
    compare_scenes = OUTPUT / "scenes" / "water_comparisons"
    compare_scenes.mkdir(parents=True, exist_ok=True)
    for shape in SHAPES:
        shots = []
        for label, path, enabled in (("legacy", legacy_water_path(shape), False),
                                     ("off", asset_path(FIXTURE_DIR, shape), False),
                                     ("on", asset_path(FIXTURE_DIR, shape), True)):
            scene = compare_scenes / f"{shape}_{label}.scene"
            scene.write_text(f"{path.as_posix()} 0 0 0 0 1 0 0 0\n", encoding="utf-8")
            shot = directory / f"{shape}_{label}.png"
            e1.run_viewer(viewer, scene, enabled, "--ortho", 1.9, "--cam-target", "0,0,0",
                          "--cam-yaw", 35, "--out", shot)
            shots.append(shot)
        with Image.open(shots[0]) as original:
            sheet = Image.new("RGB", (3 * original.width, original.height))
            for i, shot in enumerate(shots):
                with Image.open(shot) as image:
                    sheet.paste(image, (i * original.width, 0))
            sheet.save(directory / f"{shape}_legacy_off_on.png")
    locations = {"overview": ("14.5,0,14.5", 25), "waterfall": ("24,0.15,11", 2.7)}
    for name, x, z in (("west", 6, 17), ("center", 14, 18), ("east", 26, 18), ("falls", 24, 13)):
        locations[f"bridge_{name}"] = (f"{x},0,{z}", 2.65)
    for name, (target, ortho) in locations.items():
        for enabled in (False, True):
            mode = "on" if enabled else "off"
            e1.run_viewer(viewer, scenes["field_30x30_envfx"], enabled, "--ortho", ortho,
                          "--cam-target", target, "--cam-yaw", 35,
                          "--out", directory / f"field_{name}_{mode}.png")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--visuals", action="store_true")
    parser.add_argument("--bench", action="store_true")
    parser.add_argument("--field", action="store_true", help="30×30 実マップも計測する")
    parser.add_argument("--field-only", action="store_true", help="30×30 実マップのみ計測する")
    parser.add_argument("--viewer", choices=("igpu", "dgpu", "both"), default="igpu")
    parser.add_argument("--warmup", type=int, default=120)
    parser.add_argument("--frames", type=int, default=600)
    parser.add_argument("--runs", type=int, default=3)
    parser.add_argument("--timeout", type=int, default=1200)
    parser.add_argument("--counts", type=int, nargs="+", choices=tuple(ORTHO), default=list(ORTHO))
    parser.add_argument("--modes", nargs="+", choices=("off", "low", "medium", "high"),
                        default=["off", "low", "medium", "high"])
    args = parser.parse_args()
    if args.warmup < 0 or min(args.frames, args.runs, args.timeout) <= 0:
        parser.error("frames, runs and timeout must be positive; warmup must be nonnegative")
    keys = tuple(e1.VIEWERS) if args.viewer == "both" else (args.viewer,)
    build_water_fixtures()
    scenes = build_scenes()
    if args.visuals or args.field or args.field_only:
        scenes["field_30x30_envfx"] = build_field_scene(OUTPUT / "scenes")
    if args.visuals:
        directory = OUTPUT / "e4_visuals"
        directory.mkdir(parents=True, exist_ok=True)
        for enabled in (False, True):
            name = "connections_on" if enabled else "connections_off"
            e1.run_viewer(e1.VIEWERS[keys[0]], scenes["water_connections"], enabled,
                          "--ortho", 24, "--out", directory / f"{name}.png")
        e1.run_viewer(e1.VIEWERS[keys[0]], scenes["waterfall_close"], True, "--ortho", 3,
                      "--cam-target", "-6,0,12", "--out", directory / "waterfall.png")
        capture_e4b(e1.VIEWERS[keys[0]], scenes, directory)
    if args.bench:
        benchmark(keys, scenes, args)


if __name__ == "__main__":
    main()
