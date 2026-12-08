"""Phase 2 と同じ投影で、再照明用の同期アトラスを作る。"""

import argparse
import math
import os
from pathlib import Path
import tempfile

import numpy as np
from PIL import Image

from export_animated_sprites import PROFILE, make_clips, read_rgba, require, sample_times, validate_events, write_json
from export_sprites import BAKER, ROOT, SHADERS, command, digest, json_file, save_png

OUT = ROOT / "outputs/sprites_relight"
REFERENCE = ROOT / "outputs/sprites_anim"
BAKE_MAPS = {"color": "albedo", "normal": "normal", "depth": "depth"}
PAD = 2


def iter_frames(manifest):
    for clip in manifest["clips"]:
        for direction in clip["directions"]:
            yield from direction["frames"]


def pack_maps(work, rows, manifest):
    width, height = manifest["canvas_width"], manifest["canvas_height"]
    cw, ch = width + 2 * PAD, height + 2 * PAD
    limit = manifest["atlas"]["max_page_size"]
    columns, lines = limit // cw, limit // ch
    require(columns and lines, "Canvas exceeds page limit")
    capacity = columns * lines
    frames = list(iter_frames(manifest))
    require(len(rows) == len(frames), "Baked frame count mismatch")
    for start in range(0, len(frames), capacity):
        page = start // capacity
        batch = frames[start:start + capacity]
        cols = min(columns, max(math.ceil(len(batch) / lines), math.ceil(math.sqrt(len(batch) * ch / cw))))
        shape = (math.ceil(len(batch) / cols) * ch, cols * cw, 4)
        for name, bake_map in BAKE_MAPS.items():
            sheet = np.zeros(shape, dtype=np.uint8)
            for slot, frame in enumerate(batch):
                x, y = slot % cols * cw + PAD, slot // cols * ch + PAD
                sprite = read_rgba(work / rows[start + slot]["renders"][bake_map])
                require(sprite.shape == (height, width, 4), "Frame dimensions differ from canvas")
                frame.update(page=page, rect=[x, y, width, height])
                frame.setdefault("sha256_rgba", {})[name] = digest(sprite.tobytes())
                sheet[y:y + height, x:x + width] = sprite
            path = work / f"atlas_{name}_page_{page}.png"
            image = Image.fromarray(sheet)
            if name == "color":
                save_png(image, path)
            else:
                image.save(path)
            manifest["maps"][name]["pages"].append(dict(
                index=page, path=path.name, width=shape[1], height=shape[0],
                sha256_rgba=digest(sheet.tobytes()), raw_rgba_bytes=sheet.nbytes,
                disk_png_bytes=path.stat().st_size))


def export_asset(name, out, reference, config):
    asset = config["assets"][name]
    model = ROOT / asset["glb"]
    source_hash = digest(model.read_bytes())
    phase2 = json_file(reference / name / "manifest.json")
    require(phase2["source_glb_sha256"] == source_hash, "Phase 2 canvas belongs to a different GLB")
    require(phase2["ppm"] == config["ppm"] and phase2["camera"]["elevation"] == config["elevation"],
            "Phase 2 canvas uses a different projection")
    width, height, pivot = (phase2[key] for key in ("canvas_width", "canvas_height", "pivot_xy"))
    fps = config["default_fps"]
    out.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".relight-bake-", dir=out.parent) as temporary:
        work = Path(temporary)
        command(BAKER, "--inspect-clips", "--model", model, "--out", work / "inspection.json")
        inspection = json_file(work / "inspection.json")
        clips, schedules = make_clips(asset["clips"], asset, inspection, json_file(ROOT / asset["anim_config"]),
                                      fps, config)
        overrides = asset.get("direction_overrides", [])
        spec = dict(model=str(model), shader_dir=str(SHADERS), maps=list(BAKE_MAPS.values()),
                    ao_baked=asset["ao_baked"], width=width, height=height, pivot_xy=pivot,
                    ppm=config["ppm"], elevation=config["elevation"], yaws=config["directions"],
                    direction_overrides=overrides,
                    clips=[dict(name=clip, times=times, out_dir=f"raw/{index}")
                           for index, (clip, (times, _)) in enumerate(schedules.items())])
        write_json(work / "batch.json", spec)
        command(BAKER, "--batch-spec", work / "batch.json")
        result = json_file(work / "batch_result.json")
        require(result["source_glb_sha256"] == source_hash, "Source GLB changed during bake")
        require(result["directions"] == phase2["camera"]["directions"], "Phase 2 camera basis mismatch")
        rows = {(row["clip"], row["dir_index"], row["frame_index"]): row for row in result["frames"]}
        ordered = []
        for clip in clips:
            times, step = schedules[clip["name"]]
            for direction in clip["directions"]:
                for index, time in enumerate(times):
                    row = rows.pop((clip["name"], direction["dir_index"], index))
                    require(row["time_sec"] == time and row["yaw"] == direction["yaw"], "Baked pose mismatch")
                    direction["frames"].append(dict(frame_index=index, timestamp_sec=time, duration_sec=step))
                    ordered.append(row)
        require(not rows and len(ordered) == len(result["frames"]), "Unexpected baked frames")
        # 深度チャンネルとパディング用に全マップで同じ RGBA8 コンテナを使う。
        depths = result["depth"]
        maps = dict(color=dict(pages=[], color_space="sRGB", alpha_mode="binary_0_255", ao_baked=asset["ao_baked"]),
                    normal=dict(pages=[], color_space="linear", encoding="camera_basis_01"),
                    depth=dict(pages=[], color_space="linear", encoding="rg8_u16_be",
                               depth_near=depths["near"], depth_far=depths["far"]))
        manifest = dict(schema_version=1, source_glb_path=asset["glb"], source_glb_sha256=source_hash,
                        baker_version=result["baker_version"], baker_sha256=digest(BAKER.read_bytes()),
                        git_commit=command("git", "rev-parse", "HEAD"), profile_hash=digest(PROFILE.read_bytes()),
                        shader_hashes={filename: digest((SHADERS / filename).read_bytes())
                                       for filename in ("sprite_bake.vs", "sprite_albedo.fs",
                                                        "sprite_normal.fs", "sprite_depth.fs")},
                        coordinate_system=phase2["coordinate_system"], profile=config["profile"],
                        ppm=result["ppm"], canvas_width=width, canvas_height=height, pivot_xy=pivot,
                        camera=dict(projection="orthographic", elevation=result["elevation"],
                                    directions=result["directions"]),
                        direction_convention=phase2["direction_convention"], direction_overrides=overrides,
                        ao_baked=asset["ao_baked"], fps=fps, maps=maps, clips=clips,
                        atlas=dict(config["atlas"], total_frames=len(ordered)),
                        gpu_info=result["gpu_info"], bake_seconds=result["bake_seconds"])
        pack_maps(work, ordered, manifest)
        write_json(work / "manifest.json", manifest)
        validate_manifest(work)
        out.mkdir(exist_ok=True)
        for path in [page["path"] for info in maps.values() for page in info["pages"]] + ["manifest.json"]:
            os.replace(work / path, out / path)
    return manifest


def read_pages(directory, manifest, name):
    info = manifest["maps"][name]
    for index, page in enumerate(info["pages"]):
        filename = f"atlas_{name}_page_{index}.png"
        require(page["index"] == index and page["path"] == filename, "Unexpected page path or index")
        with Image.open(directory / filename) as image:
            require(image.format == "PNG" and image.mode == "RGBA" and ("srgb" in image.info) == (name == "color"),
                    "Invalid PNG pixel format or color space")
            require(image.size == (page["width"], page["height"]), "Invalid page dimensions")
            pixels = np.array(image)
        require(pixels.nbytes == page["raw_rgba_bytes"] and
                (directory / filename).stat().st_size == page["disk_png_bytes"] and
                digest(pixels.tobytes()) == page["sha256_rgba"], "Page byte count or hash mismatch")
        yield pixels


def validate_manifest(directory):
    """必須3マップの契約を検証する。任意マップの有無は問わない。"""
    manifest = json_file(directory / "manifest.json")
    require(manifest["schema_version"] == 1 and manifest["fps"] == 12 and manifest["ppm"] == 41.625,
            "Invalid manifest schema or profile")
    require(digest((ROOT / manifest["source_glb_path"]).read_bytes()) == manifest["source_glb_sha256"],
            "Source GLB hash mismatch")
    maps = manifest["maps"]
    require(maps["color"]["color_space"] == "sRGB" and maps["color"]["alpha_mode"] == "binary_0_255" and
            maps["color"]["ao_baked"] == manifest["ao_baked"] in {"bakedColor", "none"} and
            maps["normal"]["color_space"] == maps["depth"]["color_space"] == "linear" and
            maps["normal"]["encoding"] == "camera_basis_01" and maps["depth"]["encoding"] == "rg8_u16_be" and
            0 < maps["depth"]["depth_near"] < maps["depth"]["depth_far"] < math.inf, "Invalid map encoding")
    pages = [list(read_pages(directory, manifest, name)) for name in BAKE_MAPS]
    width, height = manifest["canvas_width"], manifest["canvas_height"]
    require(manifest["atlas"]["padding_px"] == PAD and width > 0 and height > 0, "Invalid cell configuration")
    require(len(manifest["pivot_xy"]) == 2 and np.isfinite(manifest["pivot_xy"]).all(), "Invalid pivot")
    yaws = list(range(0, 360, 45))
    require(manifest["direction_convention"]["semantics"] == "camera_azimuth_not_screen_facing" and
            manifest["direction_convention"]["directions"] == yaws and
            [view["yaw"] for view in manifest["camera"]["directions"]] == yaws, "Invalid camera azimuths")
    for view in manifest["camera"]["directions"]:
        basis = np.array([view[key] for key in ("right", "up", "forward")])
        require(basis.shape == (3, 3) and np.allclose(basis @ basis.T, np.eye(3), atol=1e-5) and
                np.isfinite([*view["position"], *view["target"], view["fovy"]]).all() and
                math.isclose(view["fovy"], height / manifest["ppm"], rel_tol=1e-6), "Invalid camera basis")
    used = []
    for color, normal, depth in zip(*pages, strict=True):
        require(color.shape == normal.shape == depth.shape and
                max(color.shape[:2]) <= manifest["atlas"]["max_page_size"], "Mismatched page dimensions")
        alpha = color[..., 3]
        require(np.all((alpha == 0) | (alpha == 255)) and np.array_equal(alpha, normal[..., 3]) and
                np.array_equal(alpha, depth[..., 3]) and not depth[..., 2].any(), "Invalid map masks or depth padding")
        used.append(np.zeros(alpha.shape, dtype=bool))
    seen_clips = set()
    for clip in manifest["clips"]:
        require(clip["name"] not in seen_clips and type(clip["loop"]) is bool and
                0 < clip["duration_sec"] < math.inf and clip["root_motion_policy"] in {"in_place", "baked_in_pose"},
                "Invalid clip metadata")
        seen_clips.add(clip["name"])
        times, step = sample_times(clip["duration_sec"], manifest["fps"], clip["loop"])
        validate_events(clip, times, manifest["fps"])
        require(clip["frame_count"] == len(times) and [d["yaw"] for d in clip["directions"]] == yaws,
                "Invalid clip schedule")
        for direction_index, direction in enumerate(clip["directions"]):
            require(direction["dir_index"] == direction_index and len(direction["frames"]) == len(times),
                    "Invalid direction schedule")
            for index, (frame, timestamp) in enumerate(zip(direction["frames"], times, strict=True)):
                require((frame["frame_index"], frame["timestamp_sec"], frame["duration_sec"]) ==
                        (index, timestamp, step), "Invalid frame timestamp")
    count = 0
    for frame in iter_frames(manifest):
        index, (x, y, w, h) = frame["page"], frame["rect"]
        require(type(index) is int and 0 <= index < len(used), "Invalid page index")
        occupancy = used[index]
        require((w, h) == (width, height) and all(type(v) is int for v in frame["rect"]) and
                PAD <= x <= occupancy.shape[1] - w - PAD and PAD <= y <= occupancy.shape[0] - h - PAD and
                (x - PAD) % (w + 2 * PAD) == (y - PAD) % (h + 2 * PAD) == 0 and
                not occupancy[y:y+h, x:x+w].any(), "Invalid or overlapping frame cell")
        occupancy[y:y+h, x:x+w] = True
        for name, group in zip(BAKE_MAPS, pages, strict=True):
            cell = group[index][y:y+h, x:x+w]
            require(cell[..., 3].any() and digest(cell.tobytes()) == frame["sha256_rgba"][name], "Frame hash or alpha mismatch")
        count += 1
    require(0 < count == manifest["atlas"]["total_frames"] and all(mask.any() for mask in used), "Invalid frame count")
    for group in pages:
        for pixels, occupancy in zip(group, used, strict=True):
            require(not pixels[~occupancy].any(), "Atlas gutter must be transparent black")
    return manifest


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out-root", type=Path, default=OUT)
    parser.add_argument("--phase2-root", type=Path, default=REFERENCE)
    parser.add_argument("--assets", nargs="+")
    parser.add_argument("--validate", type=Path)
    args = parser.parse_args()
    if args.validate:
        validate_manifest(args.validate)
        return
    config = json_file(PROFILE)
    for name in args.assets or config["assets"]:
        print(f"Baking maps: {name}", flush=True)
        export_asset(name, args.out_root.resolve() / name, args.phase2_root.resolve(), config)


if __name__ == "__main__":
    main()
