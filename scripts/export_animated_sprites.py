"""8 方向のアニメーションを固定キャンバスのスプライトアトラスに書き出す。"""

import argparse
import json
import math
import os
from pathlib import Path
import platform
import subprocess
import tempfile

import numpy as np
from PIL import Image

from export_sprites import BAKER, ROOT, SHADERS, command, digest, exterior_outline, json_file, save_png


PROFILE = ROOT / "configs/sprite_anim_profiles.json"
COMPARE_CLIPS = {"swordswoman": ("Walk", "IaiSlash"), "spearman": ("SpearThrust",)}
SCHEMA_VERSION = 1


def require(condition, message):
    if not condition:
        raise ValueError(message)


def write_json(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8")


def read_rgba(path):
    with Image.open(path) as image:
        return np.array(image.convert("RGBA"))


def sample_times(duration, fps, loop):
    steps = max(1, round(duration * fps))
    step = duration / steps
    times = [index * step for index in range(steps)]
    if not loop:
        times.append(duration)
    return times, step


def clip_events(spec, name, source_path, animation, source_fps, times):
    events = []
    for event, marker in spec["events"].get(name, {}).items():
        if isinstance(marker, str):
            time_sec = animation[marker] / source_fps
            source = f"{source_path}#clips.{name}.{marker}"
        else:
            time_sec = marker / source_fps
            source = f"configs/sprite_anim_profiles.json#events.{name}.{event}"
        index = min(range(len(times)), key=lambda i: abs(times[i] - time_sec))
        events.append(dict(name=event, source=source, time_sec=time_sec, frame_index=index,
                           frame_time_sec=times[index], timing_error_sec=abs(times[index] - time_sec)))
    return sorted(events, key=lambda event: event["time_sec"])


def make_clips(names, asset, inspection, source, fps, config):
    inspected = {clip["name"]: clip for clip in inspection["clips"]}
    require(set(asset["clips"]) == inspected.keys() == source["clips"].keys(),
            "Clip names differ between the profile, animation config and GLB")
    clips, schedules = [], {}
    for name in names:
        audit = inspected[name]
        definition = source["clips"][name]
        duration, loop = audit["glb_duration_sec"], audit["loop"]
        require(type(loop) is bool and loop == definition["loop"], f"{name}: GLB loop mismatch")
        require(duration > 0 and math.isclose(duration, definition["frames"] / source["fps"], abs_tol=1e-6),
                f"{name}: GLB duration mismatch")
        require(audit["root_motion_application"] == "baked_into_pose", f"{name}: unknown root motion treatment")
        motion = {field: audit[field] for field in ("root_xz_displacement_max_m", "root_y_min_m", "root_y_max_m")}
        moves = motion["root_xz_displacement_max_m"] > 1e-6 or motion["root_y_max_m"] - motion["root_y_min_m"] > 1e-6
        times, step = sample_times(duration, fps, loop)
        schedules[name] = (times, step)
        clips.append(dict(name=name, duration_sec=duration, loop=loop,
                          end_frame_policy=config["loop_policy"]["loop" if loop else "non_loop"],
                          root_motion_policy="baked_in_pose" if moves else "in_place", **motion,
                          frame_count=len(times),
                          events=clip_events(asset, name, asset["anim_config"], definition, source["fps"], times),
                          directions=[dict(dir_index=i, dir_name=label, yaw=yaw, frames=[])
                                      for i, (yaw, label) in enumerate(zip(config["directions"],
                                                                          config["direction_names"], strict=True))]))
    return clips, schedules


def bake_frames(work, model, schedules, config, reference, bake_options):
    jobs = [dict(name=name, times=times, out_dir=f"raw/{index}")
            for index, (name, (times, _)) in enumerate(schedules.items())]
    if reference is None:
        # 同じバッチ内で Idle の同時刻を4回連続で描画する。
        jobs[0]["times"] = jobs[0]["times"] + [0.0] * 4
        canvas = dict(auto_canvas=True)
    else:
        canvas = dict(auto_canvas=False, width=reference["canvas_width"],
                      height=reference["canvas_height"], pivot_xy=reference["pivot_xy"])
    spec = work / "batch.json"
    write_json(spec, dict(model=str(model), shader_dir=str(SHADERS), mode="cel", light_space="camera",
                          margin_px=config["margin_px"], ppm=config["ppm"], elevation=config["elevation"],
                          yaws=config["directions"], clips=jobs, **canvas, **bake_options))
    command(BAKER, "--batch-spec", spec)
    return json_file(work / "batch_result.json")


def prepare_frame(rgba, row, step, config):
    base = rgba[..., 3] == 255
    require(base.any() and not np.any((rgba[..., 3] != 0) & ~base), "Empty sprite or non-binary alpha")
    rgba[~base] = 0
    image = exterior_outline(rgba, config["outline_rgb"])
    opaque = image[..., 3] == 255
    outline = opaque & ~base
    location = f"{row['clip']} frame {row['frame_index']} yaw {row['yaw']}"
    require(not (opaque[[0, -1], :].any() or opaque[:, [0, -1]].any()), f"Canvas clipped: {location}")
    bottom = int(np.nonzero(base)[0].max())
    error = abs(bottom - math.floor(row["projected_rows"][1]))
    frame = {key: row[key] for key in ("frame_index", "projected_rows", "world_min_y_m", "world_max_y_m")}
    if "blade_visible_px" in row:
        frame["blade_visible_px"] = row["blade_visible_px"]
    frame.update(timestamp_sec=row["time_sec"], duration_sec=step, decoded_rgba_sha256=digest(image.tobytes()),
                 unique_colors=len(np.unique(image[opaque, :3], axis=0)), opaque_pixels=int(opaque.sum()),
                 outline_pixels=int(outline.sum()), silhouette_bottom_row=bottom, additional_ground_error_px=error)
    return frame, image, outline


def build_frames(work, result, clips, schedules, config, check_static):
    rows = {(row["clip"], row["dir_index"], row["frame_index"]): row for row in result["frames"]}
    require(len(rows) == len(result["frames"]), "Duplicate baked frame")
    first_name = clips[0]["name"]
    packed, temporal, static_diff = [], {}, 0
    size = (result["logical_height"], result["logical_width"], 4)
    for clip in clips:
        name = clip["name"]
        times, step = schedules[name]
        colors, opaque_counts, ious, churns = [], [], [], []
        for direction in clip["directions"]:
            dir_index = direction["dir_index"]
            first_masks = previous_masks = None
            for index, timestamp in enumerate(times):
                row = rows.pop((name, dir_index, index))
                require(row["time_sec"] == timestamp and row["yaw"] == direction["yaw"], "Baked frame pose mismatch")
                rgba = read_rgba(work / row["path"])
                require(rgba.shape == size, "Baked frame canvas mismatch")
                frame, image, outline = prepare_frame(rgba, row, step, config)
                direction["frames"].append(frame)
                packed.append((frame, image))
                colors.append(frame["unique_colors"])
                opaque_counts.append(frame["opaque_pixels"])
                masks = (image[..., 3] == 255, outline)
                if first_masks is None:
                    first_masks = masks
                if previous_masks is not None:
                    measure_transition(previous_masks, masks, ious, churns)
                previous_masks = masks
            if clip["loop"]:
                measure_transition(previous_masks, first_masks, ious, churns)
            if check_static and name == first_name:
                static = [read_rgba(work / rows.pop((name, dir_index, index))["path"])
                          for index in range(len(times), len(times) + 4)]
                static_diff += sum(int(np.any(a != b, axis=2).sum()) for a, b in zip(static, static[1:]))
        temporal[name] = dict(mean_alpha_iou=float(np.mean(ious)), mean_outline_churn_rate=float(np.mean(churns)),
                              unique_colors_min=min(colors), unique_colors_max=max(colors),
                              unique_colors_std=float(np.std(colors)), min_opaque_pixels=min(opaque_counts))
    require(not rows, "Unexpected baked frames")
    require(static_diff == 0, f"Static pose differs: {static_diff} pixels")
    return packed, temporal, static_diff if check_static else None


def measure_transition(previous, current, ious, churns):
    a, edge_a = previous
    b, edge_b = current
    ious.append(np.count_nonzero(a & b) / np.count_nonzero(a | b))
    union = np.count_nonzero(edge_a | edge_b)
    churns.append(np.count_nonzero(edge_a ^ edge_b) / union if union else 0)


def pack_atlas(directory, frames, settings, max_size):
    height, width = frames[0][1].shape[:2]
    pad = settings["padding_px"]
    cell_w, cell_h = width + 2 * pad, height + 2 * pad
    columns, rows = max_size // cell_w, max_size // cell_h
    require(columns and rows, f"Atlas cell {cell_w}x{cell_h} exceeds max page size {max_size}")
    capacity = columns * rows
    pages = []
    for start in range(0, len(frames), capacity):
        page_index = len(pages)
        batch = frames[start:start + capacity]
        cols = min(columns, max(math.ceil(len(batch) / rows), math.ceil(math.sqrt(len(batch) * cell_h / cell_w))))
        sheet = np.zeros((math.ceil(len(batch) / cols) * cell_h, cols * cell_w, 4), dtype=np.uint8)
        for slot, (frame, sprite) in enumerate(batch):
            x, y = (slot % cols) * cell_w + pad, (slot // cols) * cell_h + pad
            frame.update(page=page_index, rect=[x, y, width, height])
            sheet[y:y + height, x:x + width] = sprite
        path = directory / f"atlas_page_{page_index}.png"
        save_png(Image.fromarray(sheet), path)
        pages.append(dict(index=page_index, path=path.name, width=sheet.shape[1], height=sheet.shape[0],
                          sha256_rgba=digest(sheet.tobytes()), disk_png_bytes=path.stat().st_size,
                          raw_rgba_bytes=sheet.nbytes))
    return dict(settings, max_page_size=max_size, pages=pages, page_count=len(pages), total_frames=len(frames),
                total_raw_rgba_bytes=sum(p["raw_rgba_bytes"] for p in pages),
                total_disk_png_bytes=sum(p["disk_png_bytes"] for p in pages))


def export_asset(destination, asset, config, provenance, fps, max_size, names=None, reference=None):
    model = ROOT / asset["glb"]
    source_hash = digest(model.read_bytes())
    source = json_file(ROOT / asset["anim_config"])
    destination.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".sprite-bake-", dir=destination.parent) as temporary:
        work = Path(temporary)
        command(BAKER, "--inspect-clips", "--model", model, "--out", work / "inspect.json")
        inspection = json_file(work / "inspect.json")
        gpu = inspection["gpu_info"]
        require(max_size <= gpu["max_texture_size"], f"Max page size exceeds GPU limit {gpu['max_texture_size']}")
        clips, schedules = make_clips(names or asset["clips"], asset, inspection, source, fps, config)
        bake_options = {}
        if "weapon_visibility" in asset:
            bake_options["weapon_visibility"] = asset["weapon_visibility"]
        if "direction_overrides" in asset:
            bake_options["direction_overrides"] = [
                override for override in asset["direction_overrides"] if override["clip"] in schedules]
        result = bake_frames(work, model, schedules, config, reference, bake_options)
        audits = {clip["name"]: clip for clip in inspection["clips"]}
        require(result["gpu_info"] == gpu and result["root_motion"] == [audits[c["name"]] for c in clips],
                "Baker inspection and render metadata differ")
        width, height = result["logical_width"], result["logical_height"]
        pad = config["atlas"]["padding_px"]
        require(max(width, height) + 2 * pad <= max_size, f"Atlas cell exceeds max page size {max_size}")
        frames, temporal, static_diff = build_frames(work, result, clips, schedules, config, reference is None)
        atlas = pack_atlas(work, frames, config["atlas"], max_size)
        manifest = dict(schema_version=SCHEMA_VERSION, source_glb_path=asset["glb"], source_glb_sha256=source_hash,
                        baker_version=result["baker_version"], **provenance, gpu_info=gpu,
                        coordinate_system=dict(handedness="right", up="+Y", front="+Z", units="meters",
                                               ground_y=0, png_origin="top_left_pixel_center"),
                        ppm=result["ppm"], canvas_width=width, canvas_height=height, pivot_xy=result["pivot_xy"],
                        camera=dict(projection="orthographic", elevation=result["elevation"],
                                    light_space=config["light_space"], base_light_dir=result["base_light_dir"],
                                    directions=result["directions"]),
                        direction_convention=dict(positive_yaw=config["positive_yaw"], yaw_formula="dir_index * 45",
                                                  direction_names=config["direction_names"], directions=config["directions"],
                                                  **config["direction_convention"]),
                        fps_policy=config["fps_policy"], **bake_options,
                        profile=config["profile"], style=config["style"], ao_baked=asset["ao_baked"], fps=fps,
                        outline_rgb=config["outline_rgb"], outline_px=config["outline_px"],
                        color_space="sRGB", alpha_mode="binary_0_255", atlas=atlas, clips=clips,
                        temporal_metrics=temporal, bake_seconds=result["bake_seconds"],
                        static_pose_consecutive_diff_pixels=static_diff)
        write_json(work / "manifest.json", manifest)
        validate_animated_export(work)
        destination.mkdir(exist_ok=True)
        for path in [work / p["path"] for p in atlas["pages"]] + [work / "manifest.json"]:
            os.replace(path, destination / path.name)
    return manifest


def read_page(directory, page, index, max_size):
    name = f"atlas_page_{index}.png"
    require(page["path"] == name and page["index"] == index, f"Invalid page entry: {name}")
    path = directory / name
    try:
        with Image.open(path) as image:
            require(image.format == "PNG" and image.mode == "RGBA" and "srgb" in image.info, "Expected sRGB RGBA PNG")
            require(image.size == (page["width"], page["height"]) and max(image.size) <= max_size,
                    "Invalid atlas page dimensions")
            rgba = np.array(image)
        require(digest(rgba.tobytes()) == page["sha256_rgba"], "Decoded atlas hash mismatch")
        require(path.stat().st_size == page["disk_png_bytes"] and rgba.nbytes == page["raw_rgba_bytes"],
                "Atlas byte count mismatch")
        return rgba
    except (OSError, ValueError) as error:
        raise ValueError(f"{path}: {error}") from error


def validate_animated_export(export_dir):
    """マニフェスト、元 GLB、全ページと全フレームの整合性を確認する。"""
    directory = Path(export_dir)
    manifest = json_file(directory / "manifest.json")
    require(manifest["schema_version"] == SCHEMA_VERSION, "Unsupported manifest schema")
    model = ROOT / manifest["source_glb_path"]
    require(digest(model.read_bytes()) == manifest["source_glb_sha256"], f"Source GLB hash mismatch: {model}")
    atlas = manifest["atlas"]
    limit = atlas["max_page_size"]
    require(atlas["layout"] == "fixed_grid" and 0 < limit <= manifest["gpu_info"]["max_texture_size"],
            "Invalid atlas layout or GPU page limit")
    pad = atlas["padding_px"]
    width, height = manifest["canvas_width"], manifest["canvas_height"]
    require(width > 0 and height > 0 and pad == 2, "Invalid atlas cell")
    require(0 < atlas["page_count"] == len(atlas["pages"]), "Atlas page count mismatch")
    for field in ("raw_rgba_bytes", "disk_png_bytes"):
        require(sum(page[field] for page in atlas["pages"]) == atlas["total_" + field], "Atlas totals mismatch")
    pages = [read_page(directory, page, index, limit) for index, page in enumerate(atlas["pages"])]
    used = [np.zeros(page.shape[:2], dtype=bool) for page in pages]
    count, seen = 0, set()
    fps = manifest["fps"]
    require(type(fps) is int and fps > 0, "Invalid FPS")
    require(len(manifest["pivot_xy"]) == 2 and all(0 <= p < d for p, d in zip(manifest["pivot_xy"], (width, height))),
            "Invalid canvas pivot")
    convention = manifest["direction_convention"]
    yaws, labels = convention["directions"], convention["direction_names"]
    require(yaws == list(range(0, 360, 45)) and len(labels) == 8, "Invalid direction convention")
    require([view["yaw"] for view in manifest["camera"]["directions"]] == yaws, "Camera direction mismatch")
    for clip in manifest["clips"]:
        require(clip["name"] not in seen and type(clip["loop"]) is bool and 0 < clip["duration_sec"] < math.inf,
                "Invalid or duplicate clip")
        seen.add(clip["name"])
        times, step = sample_times(clip["duration_sec"], fps, clip["loop"])
        require(clip["frame_count"] == len(times), "Clip frame count mismatch")
        require(clip["end_frame_policy"] == ("exclude_end" if clip["loop"] else "include_end"), "End policy mismatch")
        require(len(clip["directions"]) == len(yaws), "Direction count mismatch")
        validate_events(clip, times, fps)
        for index, direction in enumerate(clip["directions"]):
            require((direction["dir_index"], direction["dir_name"], direction["yaw"]) == (index, labels[index], yaws[index]),
                    "Invalid clip direction")
            require(len(direction["frames"]) == len(times), "Direction frame count mismatch")
            for i, frame in enumerate(direction["frames"]):
                require((frame["frame_index"], frame["timestamp_sec"], frame["duration_sec"]) == (i, times[i], step),
                        "Frame schedule mismatch")
                validate_rect(frame, pages, used, width, height, pad)
                count += 1
    require(0 < count == atlas["total_frames"], "Atlas frame count mismatch")
    for page, occupancy in zip(pages, used, strict=True):
        require(occupancy.any() and not page[~occupancy].any(), "Empty page or non-transparent atlas gutter/unused cell")
    return manifest


def validate_events(clip, times, fps):
    for event in clip["events"]:
        index, time = event["frame_index"], event["time_sec"]
        require(0 <= index < len(times) and 0 <= time <= clip["duration_sec"], "Invalid event time or frame")
        require(event["frame_time_sec"] == times[index] and event["timing_error_sec"] == abs(times[index] - time)
                and event["timing_error_sec"] <= 1 / fps + 1e-6, "Event timing mismatch")


def validate_rect(frame, pages, used, width, height, pad):
    index = frame["page"]
    require(type(index) is int and 0 <= index < len(pages), "Invalid frame page index")
    page, occupancy = pages[index], used[index]
    x, y, w, h = frame["rect"]
    require(all(type(value) is int for value in (x, y, w, h)) and (w, h) == (width, height)
            and pad <= x <= page.shape[1] - w - pad and pad <= y <= page.shape[0] - h - pad
            and (x - pad) % (w + 2 * pad) == 0 and (y - pad) % (h + 2 * pad) == 0,
            "Frame rect is out of bounds or off-grid")
    occupied = occupancy[y:y + h, x:x + w]
    require(not occupied.any(), "Atlas frame rect overlap")
    occupied[:] = True
    rgba = page[y:y + h, x:x + w]
    alpha = rgba[..., 3]
    require((alpha == 255).any() and not np.any((alpha != 0) & (alpha != 255)) and not rgba[alpha == 0].any(),
            "Frame has invalid alpha, transparent RGB or no opaque pixels")
    require(not alpha[[0, -1], :].any() and not alpha[:, [0, -1]].any(), "Frame clips the canvas")
    require(digest(rgba.tobytes()) == frame["decoded_rgba_sha256"], "Decoded frame hash mismatch")


def export_comparisons(output, assets, config, provenance, fps, max_size, primary):
    comparisons = {}
    for name, clips in COMPARE_CLIPS.items():
        if name not in assets:
            continue
        asset = config["assets"][name]
        reference = primary[name]
        # 比較の基準は常に 12 fps の全クリップ共通キャンバス。
        if fps != config["default_fps"]:
            reference = export_asset(output / "_fps_compare" / name / "reference_12fps", asset, config,
                                     provenance, config["default_fps"], max_size)
        comparisons[name] = {}
        for rate in config["comparison_fps"]:
            directory = output / "_fps_compare" / name / f"{rate}fps"
            comparisons[name][rate] = export_asset(directory, asset, config, provenance, rate, max_size,
                                                   names=clips, reference=reference)
    return comparisons


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--assets", nargs="+", help="アセット名を空白またはカンマで区切る")
    parser.add_argument("--fps", type=int)
    parser.add_argument("--out-root", type=Path, default=ROOT / "outputs/sprites_anim")
    parser.add_argument("--review-dir", type=Path, default=ROOT / "outputs/sprites/p2_review")
    parser.add_argument("--max-page-size", type=int)
    parser.add_argument("--skip-fps-compare", action="store_true")
    parser.add_argument("--skip-review", action="store_true")
    parser.add_argument("--validate", type=Path, metavar="DIR")
    args = parser.parse_args()
    try:
        if args.validate:
            validate_animated_export(args.validate)
            print(f"Validated {args.validate}")
            return 0
        config = json_file(PROFILE)
        fps = config["default_fps"] if args.fps is None else args.fps
        max_size = config["atlas"]["max_page_size"] if args.max_page_size is None else args.max_page_size
        assets = list(dict.fromkeys(name for group in args.assets for name in group.split(","))) if args.assets else list(config["assets"])
        require(fps > 0 and max_size > 0, "FPS and max page size must be positive")
        require(set(assets) <= config["assets"].keys(), f"Unknown asset: {sorted(set(assets) - config['assets'].keys())}")
        provenance = dict(git_commit=command("git", "rev-parse", "HEAD"),
                          git_dirty=bool(command("git", "status", "--porcelain")),
                          baker_sha256=digest(BAKER.read_bytes()), profile_hash=digest(PROFILE.read_bytes()),
                          shader_hashes={name: digest((SHADERS / name).read_bytes())
                                         for name in ("sprite_bake.vs", "sprite_bake.fs")},
                          os=platform.platform())
        output = args.out_root.resolve()
        primary = {}
        for asset in assets:
            print(f"Baking {asset} at {fps} fps", flush=True)
            primary[asset] = export_asset(output / asset, config["assets"][asset], config, provenance, fps, max_size)
        comparisons = {} if args.skip_fps_compare else export_comparisons(output, assets, config, provenance, fps, max_size, primary)
        if not args.skip_review:
            from review_animated_sprites import generate_review

            generate_review(output, args.review_dir.resolve(), primary, comparisons)
    except subprocess.CalledProcessError as error:
        parser.exit(1, f"{error.stderr or error.stdout or error}\n")
    except (OSError, ValueError, KeyError, TypeError, IndexError, OverflowError, subprocess.TimeoutExpired) as error:
        parser.exit(1, f"{error}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
