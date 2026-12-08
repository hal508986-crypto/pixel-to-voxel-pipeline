"""アニメーションアトラスから GIF、コマ一覧、検証指標を生成する。"""

from bisect import bisect_right
from fractions import Fraction
import math

import numpy as np
from PIL import Image, ImageDraw

from export_animated_sprites import write_json
from export_sprites import ROOT, json_file, save_png


REVIEW_CLIPS = {
    "swordswoman": ("Idle", "Walk", "IaiSlash", "FlameSlash"),
    "spearman": ("Idle", "Walk", "SpearThrust"),
    "slime": ("Idle", "Hop", "Tackle"),
}
FILMSTRIPS = {
    "swordswoman": ("Walk", "IaiSlash"),
    "spearman": ("Walk", "SpearThrust"),
    "slime": ("Hop", "Tackle"),
}
FILMSTRIP_DIRECTIONS = (0, 1, 2, 4, 6)


class ReviewAtlas:
    def __init__(self, directory, manifest):
        self.manifest = manifest
        self.clips = {clip["name"]: clip for clip in manifest["clips"]}
        self.pages = []
        for page in manifest["atlas"]["pages"]:
            with Image.open(directory / page["path"]) as image:
                self.pages.append(image.copy())
        self.backgrounds = {}

    def tile(self, frame, scale, guide=False):
        x, y, w, h = frame["rect"]
        key = (scale, guide)
        if key not in self.backgrounds:
            self.backgrounds[key] = self.background(w, h, scale, guide)
        tile = self.backgrounds[key].copy()
        sprite = self.pages[frame["page"]].crop((x, y, x + w, y + h))
        tile.alpha_composite(sprite.resize(tile.size, Image.Resampling.NEAREST))
        return tile.convert("RGB")

    def background(self, width, height, scale, guide):
        tile = Image.new("RGBA", (width * scale, height * scale), "#858589")
        draw = ImageDraw.Draw(tile)
        checker = 4 * scale
        for y in range(0, tile.height, checker):
            for x in range(0, tile.width, checker):
                if (x // checker + y // checker) % 2 == 0:
                    draw.rectangle((x, y, x + checker - 1, y + checker - 1), fill="#929298")
        x, y = (round((value + .5) * scale - .5) for value in self.manifest["pivot_xy"])
        length = 2 * scale
        if guide:
            for left in range(0, tile.width, 8 * scale):
                draw.line((left, y, left + 2 * scale, y), fill="#657b83")
        draw.line((x - length, y, x + length, y), fill="#5f737b")
        draw.line((x, y - length, x, y + length), fill="#5f737b")
        return tile


def sheet(title, columns, rows):
    """各行はラベルと (画像, セルラベル) の列を持つ。"""
    gap, top, label_height = 6, 31, 17
    gutter = max(42, max(len(label) for label, _ in rows) * 7 + 8)
    width = max(max(tile.width for _, cells in rows for tile, _ in cells), 58)
    row_heights = [max(tile.height for tile, _ in cells) + label_height for _, cells in rows]
    canvas = Image.new("RGB", (gutter + columns * (width + gap) + gap, top + sum(row_heights) + (len(rows) + 1) * gap),
                       "#26282c")
    draw = ImageDraw.Draw(canvas)
    draw.text((8, 8), title, fill="#f2f2f4")
    y = top
    for (label, cells), row_height in zip(rows, row_heights, strict=True):
        draw.text((8, y + 2), label, fill="#d7d7dc")
        for col, (tile, caption) in enumerate(cells):
            x = gutter + col * (width + gap)
            draw.text((x, y + 1), caption, fill="#d7d7dc")
            canvas.paste(tile, (x, y + label_height))
        y += row_height + gap
    return canvas


def gif_ticks(seconds):
    # GIF の時刻単位は 10 ms。各フレームを個別に丸めず累積境界を量子化する。
    return math.floor(seconds * 100 + Fraction(1, 2))


def timeline(frames):
    step = Fraction(str(frames[0]["duration_sec"]))
    return [gif_ticks(index * step) for index in range(len(frames) + 1)]


def save_gif(path, images, ticks):
    # 全コマで GIF パレットを共有し、アトラスの色を固定して表示する。
    colors = set()
    for image in images:
        histogram = image.getcolors(4096)
        if histogram is None:
            colors.update(map(tuple, np.unique(np.asarray(image).reshape(-1, 3), axis=0)))
        else:
            colors.update(color for _, color in histogram)
    if len(colors) <= 256:
        palette = Image.new("P", (1, 1))
        rgb = [component for color in sorted(colors) for component in color]
        palette.putpalette(rgb + [0] * (768 - len(rgb)))
    else:
        sample = Image.new("RGB", (len(colors), 1))
        sample.putdata(sorted(colors))
        palette = sample.quantize(colors=256, dither=Image.Dither.NONE)
    indexed = [image.quantize(palette=palette, dither=Image.Dither.NONE) for image in images]
    durations = [(b - a) * 10 for a, b in zip(ticks, ticks[1:])]
    indexed[0].save(path, save_all=True, append_images=indexed[1:], duration=durations, loop=0, optimize=False)


def direction_gif(path, asset, atlas, name):
    clip = atlas.clips[name]
    directions = clip["directions"]
    frames = directions[0]["frames"]
    schedule = timeline(frames)
    ticks = sorted(set(schedule))
    fps = atlas.manifest["fps"]
    images = []
    for start in ticks[:-1]:
        index = bisect_right(schedule, start) - 1
        cells = [(atlas.tile(d["frames"][index], 4), f"{d['dir_name']}  {d['yaw']} deg") for d in directions]
        images.append(sheet(f"{asset} / {name} / {fps} fps / frame {index:02d}", 4,
                            [("", cells[:4]), ("", cells[4:])]))
    save_gif(path, images, ticks)


def labeled_frames(atlas, name, direction):
    return atlas.clips[name]["directions"][direction]["frames"]


def filmstrip(atlas, asset, name, directory):
    clip = atlas.clips[name]
    rows = []
    for index in FILMSTRIP_DIRECTIONS:
        direction = clip["directions"][index]
        rows.append((f"{direction['yaw']} deg",
                     [(atlas.tile(frame, 4, guide=True), f"{frame['frame_index']:02d}")
                      for frame in direction["frames"]]))
    image = sheet(f"{asset} / {name} / {atlas.manifest['fps']} fps / 4x", clip["frame_count"], rows)
    save_png(image, directory / f"{asset}_{name.lower()}_filmstrip_4x.png")


def peak_sheets(atlas, asset, directory):
    for scale in (1, 4):
        rows = []
        for name, clip in atlas.clips.items():
            event = next((event for event in clip["events"] if event["name"] in {"impact", "jump_apex"}), None)
            source = atlas.source["clips"][name]
            peak = source["peak"] / atlas.source["fps"]
            index = event["frame_index"] if event else min(range(clip["frame_count"]),
                        key=lambda i: abs(clip["directions"][0]["frames"][i]["timestamp_sec"] - peak))
            rows.append((f"{name} / {index:02d}",
                         [(atlas.tile(d["frames"][index], scale), f"{d['dir_name']} {d['yaw']} deg")
                          for d in clip["directions"]]))
        save_png(sheet(f"{asset} / peak poses / {scale}x", 8, rows), directory / f"{asset}_8dir_peak_{scale}x.png")


def fps_gif(path, asset, name, atlases, direction):
    tracks = [(rate, atlas, labeled_frames(atlas, name, direction)) for rate, atlas in atlases.items()]
    schedules = [timeline(frames) for _, _, frames in tracks]
    ticks = sorted(set().union(*schedules))
    images = []
    for tick in ticks[:-1]:
        cells = []
        for (rate, atlas, frames), schedule in zip(tracks, schedules, strict=True):
            index = min(len(frames) - 1, bisect_right(schedule, tick) - 1)
            cells.append((atlas.tile(frames[index], 4), f"{rate} fps / frame {index:02d}"))
        images.append(sheet(f"{asset} / {name} / {direction * 45} deg / {tick / 100:.2f} s", 4, [("", cells)]))
    save_gif(path, images, ticks)


def fps_filmstrip(atlases, directory):
    rows = []
    for asset, name, direction in (("swordswoman", "IaiSlash", 0), ("spearman", "SpearThrust", 6)):
        for rate, atlas in atlases.get(asset, {}).items():
            clip = atlas.clips[name]
            peak = next(event for event in clip["events"] if event["name"] == "impact")["frame_index"]
            frames = labeled_frames(atlas, name, direction)
            rows.append((f"{name} {direction * 45} deg {rate} fps",
                         [(atlas.tile(frame, 4, guide=True),
                           f"{'*' if frame['frame_index'] == peak else ''}{frame['frame_index']:02d} / {frame['timestamp_sec']:.3f}s")
                          for frame in frames[max(0, peak - 2):peak + 3]]))
    if rows:
        save_png(sheet("Impact windows / * nearest sampled impact / 4x", 5, rows), directory / "fps_compare_filmstrip_4x.png")


def summarize(manifest):
    atlas = manifest["atlas"]
    clips = manifest["clips"]
    frames = [f for clip in clips for direction in clip["directions"] for f in direction["frames"]]
    grounded = [f for f in frames if abs(f["world_min_y_m"]) * manifest["ppm"] <= 1]
    errors = {clip["name"]: {event["name"]: event["timing_error_sec"] for event in clip["events"]} for clip in clips}
    hop = next((clip for clip in clips if clip["name"] == "Hop"), None)
    result = dict(dimensions=[[page["width"], page["height"]] for page in atlas["pages"]],
                  page_count=atlas["page_count"], frames=atlas["total_frames"],
                  raw_rgba_mib=atlas["total_raw_rgba_bytes"] / 2**20, disk_png_bytes=atlas["total_disk_png_bytes"],
                  bake_seconds=manifest["bake_seconds"], gpu_max_texture_size=manifest["gpu_info"]["max_texture_size"],
                  static_pose_consecutive_diff_pixels=manifest["static_pose_consecutive_diff_pixels"],
                  grounded_frame_count=len(grounded),
                  grounded_error_max_px=max((f["additional_ground_error_px"] for f in grounded), default=None),
                  event_timing_errors_sec=errors, temporal_metrics=manifest["temporal_metrics"])
    if hop:
        lift, landing = [], []
        for direction in hop["directions"]:
            bottoms = [frame["silhouette_bottom_row"] for frame in direction["frames"]]
            lift.append(bottoms[0] - min(bottoms))
            landing.append(abs(bottoms[0] - bottoms[-1]))
        result.update(hop_lift_px_by_direction=lift, hop_landing_error_px_by_direction=landing)
    return result


def weapon_visibility_audit(manifest):
    exemptions = manifest["weapon_visibility"]["exempt_directions"]
    windows = []
    for clip in manifest["clips"]:
        impact = next((event["frame_index"] for event in clip["events"] if event["name"] == "impact"), None)
        if impact is None:
            continue
        for direction in clip["directions"]:
            frames = direction["frames"]
            if impact < 1 or impact + 3 >= len(frames):
                continue
            pixels = [frames[index]["blade_visible_px"] for index in range(impact - 1, impact + 4)]
            exempt = direction["yaw"] in exemptions.get(clip["name"], [])
            windows.append(dict(clip=clip["name"], yaw=direction["yaw"], direction=direction["dir_name"],
                                impact_frame=impact, blade_visible_px=pixels, exempt=exempt,
                                passes=min(pixels) >= 8 and min(pixels[:3]) >= 12))
    return dict(fps=manifest["fps"], window_offsets=[-1, 3], core_offsets=[-1, 1],
                window_min_px=8, core_min_px=12, windows=windows)


def blade_fix_sheet(atlas, directory):
    rows = []
    for edit in atlas.manifest.get("direction_overrides", []):
        clip = atlas.clips[edit["clip"]]
        direction = next(item for item in clip["directions"] if item["yaw"] == edit["yaw"])
        impact = next(event["frame_index"] for event in clip["events"] if event["name"] == "impact")
        cells = [
            (atlas.tile(frame, 4), f"f{frame['frame_index']:02d} / blade_visible_px={frame['blade_visible_px']}")
            for frame in direction["frames"][max(0, impact - 2):impact + 5]
        ]
        rows.append((f"{clip['name']} / {direction['dir_name']} {direction['yaw']} deg", cells))
    if rows:
        save_png(sheet(f"swordswoman / blade visibility / {atlas.manifest['fps']} fps / 4x", 7, rows),
                 directory / "swordswoman_blade_fix_check_4x.png")


def generate_review(output, directory, primary, comparisons):
    directory.mkdir(parents=True, exist_ok=True)
    comparison_atlases = {}
    for asset, manifest in primary.items():
        print(f"Rendering review for {asset}", flush=True)
        atlas = ReviewAtlas(output / asset, manifest)
        atlas.source = json_file(ROOT / f"configs/{asset}_animations.json")
        for name in REVIEW_CLIPS[asset]:
            direction_gif(directory / f"{asset}_8dir_{name.lower()}.gif", asset, atlas, name)
        for name in FILMSTRIPS[asset]:
            filmstrip(atlas, asset, name, directory)
        peak_sheets(atlas, asset, directory)
        if asset == "swordswoman":
            blade_fix_sheet(atlas, directory)
        if asset in comparisons:
            comparison_atlases[asset] = {
                rate: ReviewAtlas(output / "_fps_compare" / asset / f"{rate}fps", data)
                for rate, data in comparisons[asset].items()
            }
            for name in next(iter(comparison_atlases[asset].values())).clips:
                fps_gif(directory / f"fps_compare_{asset}_{name.lower()}.gif", asset, name,
                        comparison_atlases[asset], 6 if name == "SpearThrust" else 0)
    fps_filmstrip(comparison_atlases, directory)
    write_json(directory / "p2_metrics.json",
               dict(schema_version=1, assets={name: summarize(data) for name, data in primary.items()},
                    weapon_visibility={name: weapon_visibility_audit(data) for name, data in primary.items()
                                       if "weapon_visibility" in data},
                    fps_comparison={name: {rate: summarize(data) for rate, data in rates.items()}
                                    for name, rates in comparisons.items()}))
