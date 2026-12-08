"""Phase 1 の GLB ベイク、ルック比較、manifest 出力。"""

import argparse
from collections import deque
import hashlib
import json
import math
import os
from pathlib import Path
import subprocess
import tempfile
import time

import numpy as np
from PIL import Image, ImageDraw, ImageFont, PngImagePlugin
from pygltflib import GLTF2


ROOT = Path(__file__).resolve().parents[1]
CONFIG = ROOT / "configs/sprite_render_profiles.json"
BAKER = ROOT / "viewer/build/sprite_baker.exe"
SHADERS = ROOT / "viewer/shaders"
OUTPUT_ROOT = ROOT / "outputs/sprites"
STYLE_NAMES = ("A_unlit_palette", "B_cel", "C_ssaa_quant", "D_cel_outline", "E_ssaa_outline")
REVIEW_LABELS = ("A  Unlit", "B  Cel", "C  SSAA", "D  Cel + ink", "E  SSAA + ink")
REVIEW_SCALE = 4
LIGHT_SPACES = {"camera_relative": "camera", "world": "world"}
PALETTE_METHOD = {
    "source": "all directions from palette_reference_profile",
    "selection": "weighted median cut; medoid nearest weighted RGB mean",
    "distance": "squared Euclidean distance in sRGB8",
    "tie": "lexicographically first RGB",
    "dither": False,
}
SRGB_CODES = np.arange(256, dtype=np.float64) / 255
LINEAR_CODES = np.where(SRGB_CODES <= 0.04045, SRGB_CODES / 12.92,
                        ((SRGB_CODES + 0.055) / 1.055) ** 2.4)


def json_file(path):
    return json.loads(path.read_text(encoding="utf-8"))


def digest(data):
    return hashlib.sha256(data).hexdigest()


def command(*args):
    return subprocess.run(
        [str(arg) for arg in args], cwd=ROOT, capture_output=True, check=True,
        encoding="utf-8", errors="replace", timeout=120,
    ).stdout.strip()


def downsample(rgba, factor, threshold):
    height, width = rgba.shape[:2]
    blocks = rgba.reshape(height // factor, factor, width // factor, factor, 4)
    covered = blocks[..., 3] == 255
    counts = covered.sum(axis=(1, 3))
    # 閾値ちょうどを採用し、RGB は被覆サンプルだけを線形空間で平均する。
    mask = counts >= math.ceil(threshold * factor * factor)
    linear_sum = (LINEAR_CODES[blocks[..., :3]] * covered[..., None]).sum(axis=(1, 3))
    linear = linear_sum[mask] / counts[mask, None]
    srgb = np.where(linear <= 0.0031308, linear * 12.92,
                    1.055 * linear ** (1 / 2.4) - 0.055)
    result = np.zeros((height // factor, width // factor, 4), dtype=np.uint8)
    result[mask, :3] = np.clip(np.floor(srgb * 255 + .5), 0, 255).astype(np.uint8)
    result[mask, 3] = 255
    return result


def exterior_outline(rgba, color):
    # 透明なパディングから4近傍で flood fill し、閉じた穴を保護する。
    opaque = np.pad(rgba[:, :, 3] == 255, 1)
    exterior = np.zeros_like(opaque)
    exterior[0, 0] = True
    pending = deque([(0, 0)])
    height, width = opaque.shape
    while pending:
        y, x = pending.popleft()
        for ny, nx in ((y - 1, x), (y + 1, x), (y, x - 1), (y, x + 1)):
            if 0 <= nx < width and 0 <= ny < height and not (opaque[ny, nx] or exterior[ny, nx]):
                exterior[ny, nx] = True
                pending.append((ny, nx))
    adjacent = (opaque[:-2, 1:-1] | opaque[2:, 1:-1]
                | opaque[1:-1, :-2] | opaque[1:-1, 2:])
    result = rgba.copy()
    result[exterior[1:-1, 1:-1] & adjacent] = (*color, 255)
    return result


def palette_for(images, cap):
    opaque = [image[image[:, :, 3] == 255, :3] for image in images]
    colors, counts = np.unique(np.concatenate(opaque), axis=0, return_counts=True)
    if len(colors) <= cap:
        return colors
    colors_int = colors.astype(np.int64)
    buckets = [np.arange(len(colors))]
    while len(buckets) < cap:
        # 同点では既存の箱の順番、次いで R/G/B の順番を優先する。
        choices = [(np.ptp(colors_int[box], axis=0).max(), counts[box].sum(), -i)
                   for i, box in enumerate(buckets) if len(box) > 1]
        _, _, negative_index = max(choices)
        index = -negative_index
        box = buckets[index]
        axis = np.ptp(colors_int[box], axis=0).argmax()
        ordered = box[np.lexsort((box, colors_int[box, axis]))]
        cumulative = counts[ordered].cumsum()
        split = min(len(ordered) - 1, np.searchsorted(2 * cumulative, cumulative[-1]) + 1)
        buckets[index:index + 1] = [ordered[:split], ordered[split:]]

    representatives = []
    for box in buckets:
        box = np.sort(box)
        mean = np.average(colors_int[box], weights=counts[box], axis=0)
        nearest = np.square(colors_int[box] - mean).sum(axis=1).argmin()
        representatives.append(box[nearest])
    return colors[sorted(representatives)]


def quantize(image, palette):
    result = image.copy()
    mask = image[:, :, 3] == 255
    colors, inverse = np.unique(image[mask, :3], axis=0, return_inverse=True)
    distances = np.square(colors.astype(np.int32)[:, None] - palette).sum(axis=2)
    result[mask, :3] = palette[distances.argmin(axis=1)[inverse]]
    return result


def save_png(image, path):
    path.parent.mkdir(parents=True, exist_ok=True)
    metadata = PngImagePlugin.PngInfo()
    metadata.add(b"sRGB", b"\x00")
    image.save(path, pnginfo=metadata)


def configuration(path):
    config = json_file(path)
    if config["schema_version"] != 1 or set(config["styles"]) != set(STYLE_NAMES):
        raise ValueError("Unsupported sprite profile schema")
    light_space = config.setdefault("light_space", "camera_relative")
    if light_space not in LIGHT_SPACES:
        raise ValueError(f"Invalid light space: {light_space}")
    camera = config["camera"]
    if (not -90 < camera["elevation"] < 90 or not camera["yaws"]
            or not all(math.isfinite(yaw) for yaw in camera["yaws"])
            or len({yaw % 360 for yaw in camera["yaws"]}) != len(camera["yaws"])):
        raise ValueError("Invalid elevation or yaw list")
    for name, profile in config["profiles"].items():
        w, h = profile["width"], profile["height"]
        x, y = profile["pivot_xy"]
        if (not name.isidentifier() or type(w) is not int or type(h) is not int
                or min(w, h) < 3 or not (0 <= x < w and 0 <= y < h)
                or not (math.isfinite(profile["ppm"]) and profile["ppm"] > 0)):
            raise ValueError(f"Invalid canvas, ppm or pivot: {name}")
    styles = config["styles"]
    if styles["A_unlit_palette"]["dither"] or styles["C_ssaa_quant"]["dither"]:
        raise ValueError("Phase 1 palettes require dither=false")
    paired = styles["C_ssaa_quant"], styles["E_ssaa_outline"]
    for name, style in styles.items():
        if "max_colors" in style and (type(style["max_colors"]) is not int or style["max_colors"] < 1):
            raise ValueError(f"Invalid color cap: {name}")
        if "outline_rgb" in style and (len(style["outline_rgb"]) != 3
                or not all(type(c) is int and 0 <= c <= 255 for c in style["outline_rgb"])
                or style["outline_px"] != 1 or style["connectivity"] != 4):
            raise ValueError(f"Invalid outline: {name}")
    if (type(paired[0]["supersample"]) is not int or paired[0]["supersample"] < 2
            or not 0 < paired[0]["coverage_threshold"] <= 1
            or paired[1]["max_colors"] <= paired[0]["max_colors"]
            or config["calibration"]["palette_reference_profile"] not in config["profiles"]):
        raise ValueError("Invalid supersample, coverage or palette settings")
    return config


def bake_raw(path, raw_dir, profile, config, pose, baker):
    camera = config["camera"]
    factor = config["styles"]["C_ssaa_quant"]["supersample"]
    clip = pose["clip"]
    args = [baker, "--model", path, "--out", raw_dir, "--shader-dir", SHADERS,
            "--width", profile["width"], "--height", profile["height"], "--ppm", profile["ppm"],
            "--pivot", ",".join(map(str, profile["pivot_xy"])), "--elevation", camera["elevation"],
            "--yaws", ",".join(map(str, camera["yaws"])), "--mode", "all", "--supersample", factor,
            "--light-space", LIGHT_SPACES[config["light_space"]],
            "--clip", clip]
    if clip != "bind":
        args += pose["sample"]
    start = time.perf_counter()
    command(*args)
    elapsed_ms = (time.perf_counter() - start) * 1000
    metadata = json_file(raw_dir / "bake.json")
    if metadata["light_space"] != config["light_space"]:
        raise ValueError("Baker returned unexpected light space")
    metadata["baker_process_ms"] = elapsed_ms
    returned_yaws = [view["yaw"] for view in metadata["directions"]]
    if (len(returned_yaws) != len(camera["yaws"])
            or not np.allclose(returned_yaws, camera["yaws"], atol=1e-5, rtol=0)):
        raise ValueError("Baker returned unexpected directions")
    images = {key: [] for key in ("unlit", "cel", "cel_ssaa")}
    for view in metadata["directions"]:
        if set(view["renders"]) != set(images):
            raise ValueError("Baker returned unexpected passes")
        if any(abs(actual - expected) > 1e-3
               for actual, expected in zip(view["origin_xy"], profile["pivot_xy"])):
            raise ValueError(f"World origin misses pivot at yaw {view['yaw']}")
        for key, render in view["renders"].items():
            with Image.open(raw_dir / render["path"]) as image:
                rgba = np.array(image.convert("RGBA"))
            scale = factor if key == "cel_ssaa" else 1
            if (rgba.shape != (profile["height"] * scale, profile["width"] * scale, 4)
                    or not np.isin(rgba[..., 3], [0, 255]).all()
                    or rgba[rgba[..., 3] == 0].any()):
                raise ValueError(f"Invalid raw pass: {render['path']}")
            if key == "cel_ssaa":
                rgba = downsample(rgba, factor, config["styles"]["C_ssaa_quant"]["coverage_threshold"])
            images[key].append(rgba)
    return metadata, images


def sprite_stats(rgba, base, view, pivot, grounded, min_y, ppm):
    mask = rgba[:, :, 3] == 255
    ys, xs = np.nonzero(mask)
    if not len(xs):
        raise ValueError("Empty sprite; check canvas and pose")
    box = [int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1]
    border = int(mask[0, :].sum() + mask[-1, :].sum() + mask[1:-1, [0, -1]].sum())
    if border:
        raise ValueError(f"Sprite clips canvas at yaw {view['yaw']}: {border} border pixels")
    stats = {
        "decoded_rgba_sha256": digest(rgba.tobytes()),
        "unique_color_count": len(np.unique(rgba[mask, :3], axis=0)),
        "bounding_box": box,
        "border_clipping": border,
        "foot_contact_row_error": None,
    }
    if grounded:
        # 俯瞰では足裏の手前端と床原点の行が異なる。輪郭前の実測行から
        # 3D のシルエット下端と原点の投影差を引いて、原点基準の行を比較する。
        source_bottom = view["projected_rows"][1]
        expected_row = math.floor(pivot[1] + source_bottom - view["origin_xy"][1])
        observed_row = int(np.nonzero(base[:, :, 3] == 255)[0].max())
        error = abs(observed_row - expected_row)
        ground_plane_error = abs(min_y) * ppm * view["up"][1]
        if error > 1 or ground_plane_error > 1:
            raise ValueError(f"Ground contact error at yaw {view['yaw']}: {error} px / {ground_plane_error:.3f} px")
        stats.update(foot_contact_row_error=error, ground_plane_error_px=ground_plane_error,
                     silhouette_bottom_row=observed_row, expected_silhouette_bottom_row=expected_row)
    return stats


def original_clip_metadata(source, clip):
    if clip["index"] == -1:
        return {"clip_duration": 0, "clip_source_name": None}
    original = source.animations[clip["index"]]
    duration = max(source.accessors[sampler.input].max[0] for sampler in original.samplers)
    return {"clip_duration": duration, "clip_source_name": original.name}


def build_profile(staged, model_path, profile_name, config, pose, raw, palettes, provenance,
                  clip_metadata, source_hash):
    metadata, images = raw
    spec = config["profiles"][profile_name]
    camera = config["camera"]
    views = metadata["directions"]
    view_basis = [
        {key: value for key, value in view.items() if key != "renders"}
        for view in views
    ]
    styles = config["styles"]
    start = time.perf_counter()
    manifest = {
        "schema_version": 1,
        "source_glb_path": model_path.relative_to(ROOT).as_posix() if model_path.is_relative_to(ROOT)
        else model_path.as_posix(),
        "source_glb_sha256": source_hash,
        "baker_version": metadata["baker_version"],
        **provenance,
        "profile_name": profile_name,
        "profile_hash": digest(json.dumps(
            {"schema_version": config["schema_version"], "profile": spec, "camera": camera,
             "light_space": metadata["light_space"],
             "styles": styles, "palette_reference_profile": config["calibration"]["palette_reference_profile"]},
            sort_keys=True, separators=(",", ":")).encode("utf-8")),
        "gpu_info": metadata["gpu_info"],
        "coordinate_system": {"handedness": "right", "up": "+Y", "front": "+Z",
                              "units": "meters", "ground_y": 0, "png_origin": "top_left_pixel_center",
                              "positive_yaw": "+Z_toward_+X"},
        "ppm": spec["ppm"], "canvas_width": spec["width"], "canvas_height": spec["height"],
        "pivot_xy": spec["pivot_xy"],
        "camera": {**camera, "projection": "orthographic", "fovy": views[0]["fovy"], "basis": view_basis},
        "color_space": "sRGB", "alpha_mode": "binary_0_255", "ao_baked": pose["ao_baked"],
        "light_space": metadata["light_space"], "base_light_dir": metadata["base_light_dir"],
        "bone_count": metadata["bone_count"],
        "clip_name": metadata["clip"]["name"], **clip_metadata,
        "clip_loop": "unspecified_by_gltf",
        "sample_time": metadata["clip"]["sample_time"], "frame": metadata["clip"]["frame"],
        "clip_frame_count": metadata["clip"]["frame_count"],
        "clip_sampled_duration": metadata["clip"]["sampled_duration"],
        "sample_step_seconds": metadata["clip"]["sample_step_seconds"],
        "root_motion_policy": "source_pose_preserved",
        "depth_map": "unused_in_p1", "atlas": "unused_in_p1", "events": "unused_in_p1",
        "foot_contact_metric": "unoutlined_silhouette_bottom_minus_projected_offset_from_origin",
        "min_world_y": metadata["min_world_y"], "styles": {},
    }
    for name in STYLE_NAMES:
        params = styles[name].copy()
        outline_color = params.get("outline_rgb")
        palette = palettes.get(name)
        if name == "E_ssaa_outline":
            palette = np.unique(np.vstack((palettes["C_ssaa_quant"], outline_color)), axis=0)
        if name in palettes:
            params["palette_algorithm"] = PALETTE_METHOD
        if name == "C_ssaa_quant":
            params.update(coverage_tie="inclusive", average="covered_samples_linear_sRGB",
                          rounding="nearest_half_up")
        outputs = []
        for i, view in enumerate(views):
            if "base" in params:
                source_render = styles[params["base"]]["render"]
                rgba = images[source_render][i]
                if params["base"] in palettes:
                    rgba = quantize(rgba, palettes[params["base"]])
                base, rgba = rgba, exterior_outline(rgba, outline_color)
            else:
                base = images[params["render"]][i]
                rgba = base if palette is None else quantize(base, palette)
            stats = sprite_stats(rgba, base, view, spec["pivot_xy"], pose["grounded"],
                                 metadata["min_world_y"], spec["ppm"])
            if "max_colors" in params and stats["unique_color_count"] > params["max_colors"]:
                raise ValueError(f"{name} exceeds max_colors at yaw {view['yaw']}")
            rel = Path(name) / f"direction_{i:02d}.png"
            save_png(Image.fromarray(rgba), staged / rel)
            outputs.append({"direction_index": i, "yaw": view["yaw"], "path": rel.as_posix(),
                            "bytes": (staged / rel).stat().st_size, **stats})
        manifest["styles"][name] = {"parameters": params,
                                    "palette": None if palette is None else palette.tolist(),
                                    "directions": outputs}
    manifest["metrics"] = {
        "baker_process_ms": metadata["baker_process_ms"],
        "render_ms": sum(r["render_ms"] for view in views for r in view["renders"].values()),
        "passes_by_direction": [
            {"yaw": view["yaw"], "passes": {
                name: {key: value for key, value in render.items() if key != "path"}
                for name, render in view["renders"].items()}}
            for view in views
        ],
        "postprocess_ms": (time.perf_counter() - start) * 1000,
        "png_bytes": sum(d["bytes"] for s in manifest["styles"].values() for d in s["directions"]),
    }
    (staged / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, allow_nan=False, indent=2) + "\n", encoding="utf-8")
    return manifest


def publish(staged, destination):
    # 画像群の検証とエンコードが完了してから、manifest を最後に公開する。
    paths = sorted(staged.glob("*/*.png")) + [staged / "manifest.json"]
    for path in paths:
        target = destination / path.relative_to(staged)
        target.parent.mkdir(parents=True, exist_ok=True)
        os.replace(path, target)


def export_asset(model_path, output, names, config, baker, provenance, clip, frame, fraction):
    source_hash = digest(model_path.read_bytes())
    source = GLTF2().load_binary(model_path)
    defaults = config.get("assets", {}).get(model_path.stem, {})
    chosen_clip = clip if clip is not None else defaults.get("clip", "bind")
    if chosen_clip == "bind" and (frame is not None or fraction is not None):
        raise ValueError("Frame selection requires an animation clip")
    if fraction is not None:
        sample = ["--anim-frac", fraction]
    else:
        sample = ["--frame", frame if frame is not None else defaults.get("frame", 0)]
    pose = {"clip": chosen_clip, "sample": sample, "ao_baked": defaults.get("ao_baked", "none"),
            "grounded": defaults.get("grounded", False) and clip is None and frame is None and fraction is None}
    reference = config["calibration"]["palette_reference_profile"]
    with tempfile.TemporaryDirectory(prefix=".sprite-", dir=output) as directory:
        temporary = Path(directory)
        reference_raw = bake_raw(model_path, temporary / "ref", config["profiles"][reference],
                                 config, pose, baker)
        palettes = {name: palette_for(reference_raw[1][key], config["styles"][name]["max_colors"])
                    for name, key in (("A_unlit_palette", "unlit"), ("C_ssaa_quant", "cel_ssaa"))}
        clip_metadata = original_clip_metadata(source, reference_raw[0]["clip"])
        manifests = {}
        for name in names:
            raw = reference_raw if name == reference else bake_raw(
                model_path, temporary / f"raw_{name}", config["profiles"][name], config, pose, baker)
            manifests[name] = build_profile(temporary / name, model_path, name, config, pose,
                                            raw, palettes, provenance, clip_metadata, source_hash)
        if digest(model_path.read_bytes()) != source_hash:
            raise ValueError(f"GLB changed during export: {model_path}")
        for name in names:
            publish(temporary / name, output / model_path.stem / name)
        return manifests


def review_tile(root, profile, style, direction, scale):
    data = profile["styles"][style]["directions"][direction]
    with Image.open(root / profile["profile_name"] / data["path"]) as image:
        sprite = image.convert("RGBA")
    w, h = sprite.size
    tile = Image.new("RGBA", (w * scale, h * scale), "#858589")
    draw = ImageDraw.Draw(tile)
    checker = 4 * scale
    for y in range(0, tile.height, checker):
        for x in range(0, tile.width, checker):
            if (x // checker + y // checker) % 2 == 0:
                draw.rectangle((x, y, x + checker - 1, y + checker - 1), fill="#929298")
    px, py = (round((value + .5) * scale - .5) for value in profile["pivot_xy"])
    for x in range(0, tile.width, 6 * scale):
        draw.line((x, py, min(x + 2 * scale, tile.width - 1), py), fill="#557886")
    draw.line((px, py - 2 * scale, px, py + 2 * scale), fill="#557886")
    tile.alpha_composite(sprite.resize(tile.size, Image.Resampling.NEAREST))
    return tile.convert("RGB")


def draw_review(path, title, subtitle, panels):
    font = ImageFont.load_default(size=13)
    title_font = ImageFont.load_default(size=21)
    pad, gap, label, header = 18, 12, 24, 78
    row_count = len(panels[0][2])
    column_widths = [
        max(max(tile.width for tile in column), 86, math.ceil(font.getlength(caption)) + 8)
        for caption, _, column in panels
    ]
    row_heights = [max(column[row].height for _, _, column in panels) for row in range(row_count)]
    width = 2 * pad + 50 + sum(column_widths) + gap * (len(panels) - 1)
    height = 2 * pad + header + sum(row_heights) + gap * (row_count - 1)
    sheet = Image.new("RGB", (width, height), "#26272b")
    draw = ImageDraw.Draw(sheet)
    draw.text((pad, pad - 5), title, fill="#f0f0f3", font=title_font)
    draw.text((pad, pad + 23), subtitle, fill="#bfc1c9", font=font)

    row_y = []
    y = pad + header
    for row_height, yaw in zip(row_heights, panels[0][1]):
        row_y.append(y)
        draw.text((pad, y + row_height / 2), f"{yaw:g} deg", fill="#e5e5ea", font=font, anchor="lm")
        y += row_height + gap

    x = pad + 50
    for col_width, (caption, _, column) in zip(column_widths, panels):
        draw.text((x + col_width / 2, pad + header - label / 2), caption,
                  fill="#e5e5ea", font=font, anchor="mm")
        for y, row_height, tile in zip(row_y, row_heights, column):
            sheet.paste(tile, (x + (col_width - tile.width) // 2,
                               y + (row_height - tile.height) // 2))
        x += col_width + gap
    save_png(sheet, path)


def review_column(root, profile, style, scale, caption):
    yaws = profile["camera"]["yaws"]
    return (caption, yaws,
            [review_tile(root, profile, style, i, scale) for i in range(len(yaws))])


def make_review(output, assets, config):
    directory = output / "p1_review"
    subtitle = "Nearest neighbor   /   Dashed line: fixed ground pivot"
    primary = config.get("recommended_defaults", {}).get("primary", {})
    overview_style = primary.get("style", "D_cel_outline")
    overview_label = REVIEW_LABELS[STYLE_NAMES.index(overview_style)]
    for asset, profiles in assets.items():
        root = output / asset
        for name, profile in profiles.items():
            for scale in (1, REVIEW_SCALE):
                panels = [
                    review_column(root, profile, style, scale, label)
                    for style, label in zip(STYLE_NAMES, REVIEW_LABELS)
                ]
                draw_review(directory / f"{asset}_{name}_{scale}x.png",
                            f"{asset}   /   {name}   /   {scale}x",
                            f"{profile['ppm']:g} px/m   /   {subtitle}", panels)
        for scale in (1, REVIEW_SCALE):
            panels = [
                review_column(root, profile, overview_style, scale, f"{name}  {profile['ppm']:g} px/m")
                for name, profile in profiles.items()
            ]
            draw_review(directory / f"{asset}_resolutions_{scale}x.png",
                        f"{asset}   /   Resolution overview   /   {scale}x",
                        f"{overview_label}   /   {subtitle}", panels)

    if len(assets) > 1:
        profile_name = primary.get("profile", "quarter64")
        if not all(profile_name in profiles for profiles in assets.values()):
            profile_name = next(iter(next(iter(assets.values()))))
        for scale in (1, REVIEW_SCALE):
            panels = [
                review_column(output / asset, profiles[profile_name], overview_style, scale, asset)
                for asset, profiles in assets.items()
            ]
            ppm = next(iter(assets.values()))[profile_name]["ppm"]
            draw_review(directory / f"shared_scale_{profile_name}_{scale}x.png",
                        f"Shared scale   /   {profile_name}   /   {scale}x",
                        f"{ppm:g} px/m   /   {overview_label}   /   {subtitle}", panels)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", required=True, nargs="+", type=Path)
    parser.add_argument("--profile", nargs="+", help="既定値は設定ファイル内の全プロファイル")
    parser.add_argument("--config", default=CONFIG, type=Path)
    parser.add_argument("--output-root", default=OUTPUT_ROOT, type=Path)
    parser.add_argument("--baker", default=BAKER, type=Path)
    parser.add_argument("--clip")
    sample = parser.add_mutually_exclusive_group()
    sample.add_argument("--frame", type=int)
    sample.add_argument("--anim-frac", type=float)
    parser.add_argument("--no-review", action="store_true")
    args = parser.parse_args()
    try:
        config = configuration(args.config)
        names = args.profile or list(config["profiles"])
        if not set(names) <= set(config["profiles"]) or len(set(names)) != len(names):
            raise ValueError("Unknown or duplicate profile names")
        models = [path.resolve(strict=True) for path in args.model]
        if len({path.stem.casefold() for path in models}) != len(models):
            raise ValueError("Model output names must be distinct")
        if any(path.stem.casefold() == "p1_review" for path in models):
            raise ValueError("The model output name conflicts with p1_review")
        baker = args.baker.resolve(strict=True)
        output = args.output_root.resolve()
        output.mkdir(parents=True, exist_ok=True)
        provenance = {
            "git_commit": command("git", "rev-parse", "HEAD"),
            "git_dirty": bool(command("git", "status", "--porcelain")),
            "baker_sha256": digest(baker.read_bytes()),
            "shader_hashes": {name: digest((SHADERS / name).read_bytes())
                              for name in ("sprite_bake.vs", "sprite_bake.fs")},
        }
        results = {}
        for model in models:
            manifests = export_asset(model, output, names, config, baker, provenance,
                                     args.clip, args.frame, args.anim_frac)
            results[model.stem] = manifests
            for name, manifest in manifests.items():
                metrics = manifest["metrics"]
                print(f"{model.stem}/{name}: {metrics['render_ms']:.1f} ms render, "
                      f"{metrics['postprocess_ms']:.1f} ms post, {metrics['png_bytes']} PNG bytes")
        if not args.no_review:
            make_review(output, results, config)
    except subprocess.CalledProcessError as error:
        parser.exit(1, f"{error.stderr or error.stdout or error}\n")
    except (OSError, ValueError, KeyError, subprocess.TimeoutExpired) as error:
        parser.exit(1, f"{error}\n")


if __name__ == "__main__":
    main()
