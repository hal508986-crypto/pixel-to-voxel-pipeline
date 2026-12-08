"""GPU で 3D とスプライトを並列描画し、Phase 3 の検証画像を生成する。"""

import argparse
from dataclasses import dataclass
import math
from pathlib import Path
import tempfile
from time import perf_counter

import numpy as np
from PIL import Image, ImageDraw

from export_animated_sprites import PROFILE, read_rgba, write_json
from export_relight_maps import BAKE_MAPS, OUT, validate_manifest
from export_sprites import BAKER, ROOT, SHADERS, command, json_file, save_png
from run_phase6_mesh_opt import run_khronos_validator

RELIGHT = ROOT / "viewer/build/sprite_relight.exe"
REVIEW = ROOT / "outputs/sprites/p3_review"
ASSETS = ("swordswoman", "spearman", "slime")
MODELS = ("lambert", "hemi", "cel3")
LIGHTS = {"Front-right": (.65, .5, 1), "Back-left": (-.65, -.5, -1),
          "Left": (-1, .12, 0), "Right": (1, .12, 0)}
TORCH = (1, .48, .18)
FIRE = (1, .22, .065)
ARCANE = (.18, .68, 1)
SMOOTH_LIGHT = (0, math.sin(math.radians(15)), math.cos(math.radians(15)))


def point(position, color=TORCH, intensity=1.8, radius=1.75):
    return dict(pos_world=list(position), color=color, intensity=intensity, radius=radius)


@dataclass
class Frame:
    asset: str
    directory: Path
    manifest: dict
    clip: str
    dir_index: int
    cell: dict

    @property
    def camera(self):
        return self.manifest["camera"]["directions"][self.dir_index]

    def inputs(self):
        m = self.manifest
        depth = m["maps"]["depth"]
        paths = {name: str(self.directory / m["maps"][name]["pages"][self.cell["page"]]["path"])
                 for name in BAKE_MAPS}
        return dict(**paths, rect=self.cell["rect"], yaw=self.camera["yaw"], pivot_xy=m["pivot_xy"],
                    ppm=m["ppm"], elevation=m["camera"]["elevation"],
                    depth_near=depth["depth_near"], depth_far=depth["depth_far"],
                    model=str(ROOT / m["source_glb_path"]), clip=self.clip,
                    time_sec=self.cell["timestamp_sec"], direction_overrides=m["direction_overrides"])

    def maps(self):
        x, y, w, h = self.cell["rect"]
        for name in BAKE_MAPS:
            path = self.directory / self.manifest["maps"][name]["pages"][self.cell["page"]]["path"]
            with Image.open(path) as image:
                yield image.crop((x, y, x + w, y + h))


class Atlas:
    def __init__(self, directory, validate=True):
        self.directory = directory
        self.manifest = validate_manifest(directory) if validate else json_file(directory / "manifest.json")
        self.clips = {clip["name"]: clip for clip in self.manifest["clips"]}

    def frame(self, clip="Idle", yaw=0, index=0, event=None):
        data = self.clips[clip]
        if event:
            index = next(marker["frame_index"] for marker in data["events"] if marker["name"] == event)
        direction = yaw // 45
        return Frame(self.directory.name, self.directory, self.manifest, clip, direction,
                     data["directions"][direction]["frames"][index])

    def frames(self, clip, yaw):
        for index in range(self.clips[clip]["frame_count"]):
            yield self.frame(clip, yaw, index)


class Batch:
    def __init__(self, work):
        self.work = work
        self.jobs = []
        self.results = []

    def add(self, frame, shading="cel3", **lighting):
        return self.add_inputs(frame.inputs(), shading, **lighting)

    def add_inputs(self, inputs, shading="cel3", **lighting):
        index = len(self.jobs)
        overrides = dict(out=f"sprite_{index}.png", reference_out=f"direct_{index}.png", shading=shading)
        self.jobs.append(dict(inputs, **overrides) | lighting)
        return index

    def run(self):
        spec = self.work / "batch.json"
        write_json(spec, dict(shader_dir=str(SHADERS), jobs=self.jobs, result_out="result.json"))
        start = perf_counter()
        command(RELIGHT, "--relight-spec", spec)
        self.elapsed = perf_counter() - start
        self.results = json_file(self.work / "result.json")

    def read(self, index):
        job = self.jobs[index]
        return tuple(read_rgba(self.work / job[key]) for key in ("reference_out", "out"))


def primitive_inputs(work, name):
    model = ROOT / f"outputs/sprites/_fixtures/relight_{name}.glb"
    directory = work / name
    command(BAKER, "--model", model, "--out", directory, "--maps", "albedo,normal,depth",
            "--width", 112, "--height", 114, "--pivot", "55.5,92.5", "--ppm", 75, "--yaws", "0")
    metadata = json_file(directory / "bake.json")
    maps = {key: str(directory / metadata["directions"][0]["renders"][bake_map]["path"])
            for key, bake_map in BAKE_MAPS.items()}
    return dict(**maps, model=str(model), clip="bind", yaw=0, ppm=75, pivot_xy=metadata["pivot_xy"],
                depth_near=metadata["depth"]["near"], depth_far=metadata["depth"]["far"])


def interior(mask):
    padded = np.pad(mask, 1)
    h, w = mask.shape
    return np.logical_and.reduce([padded[y:y+h, x:x+w] for y in range(3) for x in range(3)])


def luma(rgb):
    return rgb @ np.array([.2126, .7152, .0722])


def compare(direct, sprite, mask=None):
    a, b = direct[..., 3] == 255, sprite[..., 3] == 255
    if mask is None:
        mask = interior(a & b)
    rgb = direct[..., :3].astype(np.float64) - sprite[..., :3]
    delta = rgb[mask]
    mse = float(np.mean(delta ** 2))
    return dict(interior_pixels=int(mask.sum()), mask_diff_pixels=int((a ^ b).sum()),
                silhouette_iou=float((a & b).sum() / (a | b).sum()),
                mae=float(np.abs(delta).mean()), max_diff=int(np.abs(delta).max()),
                psnr_db=10 * math.log10(255 ** 2 / mse) if mse else None)


def isolated_rate(pixels, opaque):
    h, w = opaque.shape
    padded = np.pad(pixels[..., :3].astype(np.int16), ((1, 1), (1, 1), (0, 0)))
    mask = interior(opaque)
    # 2 LSB 以内を同色と数え、半球アンビエントの微差を除く。
    same = [np.max(np.abs(padded[y:y+h, x:x+w] - pixels[..., :3]), axis=2) <= 2
            for y in range(3) for x in range(3) if (x, y) != (1, 1)]
    return float((mask & ~np.logical_or.reduce(same)).sum() / mask.sum())


def diff_preview(a, b):
    result = np.empty_like(a)
    delta = np.abs(a.astype(np.int16) - b)
    result[..., :3] = np.minimum(255, 5 * np.maximum(delta[..., :3], delta[..., 3:]))
    result[..., 3] = np.maximum(a[..., 3], b[..., 3])
    return Image.fromarray(result)


def depth_preview(image):
    raw = np.array(image)
    packed = raw[..., 0].astype(np.uint16) * 256 + raw[..., 1]
    mask = raw[..., 3] > 0
    near, far = float(packed[mask].min()), float(packed[mask].max())
    raw[..., :3] = np.clip((far - packed.astype(float)) * 255 / max(1, far - near), 0, 255)[..., None]
    raw[~mask] = 0
    return Image.fromarray(raw)


def layout(title, headers, rows, marker=None):
    width = max(pic.width for _, pictures in rows for pic in pictures) * 4 + 24
    height = max(pic.height for _, pictures in rows for pic in pictures) * 4 + 36
    label_width = 235
    sheet = Image.new("RGBA", (label_width + width * len(headers) + 12, 56 + height * len(rows)), "#161923")
    draw = ImageDraw.Draw(sheet)
    draw.text((12, 10), title, fill="#f0f2f7", font_size=19)
    for col, name in enumerate(headers):
        draw.text((label_width + col * width + 12, 36), name, fill="#aebcd6", font_size=14)
    for row, (label, pictures) in enumerate(rows):
        y = 56 + row * height
        draw.multiline_text((12, y + 22), label, fill="#f0f2f7", font_size=14, spacing=5)
        for col, image in enumerate(pictures):
            x = label_width + col * width
            draw.rectangle((x + 3, y + 3, x + width - 3, y + height - 4), fill="#272c3a")
            scaled = image.resize((image.width * 4, image.height * 4), Image.Resampling.NEAREST)
            px, py = x + (width - scaled.width) // 2, y + height - scaled.height - 14
            sheet.alpha_composite(scaled, (px, py))
            if marker:
                marker(draw, row, col, px, py)
    return sheet.convert("RGB")


def marker_for(batch, frames, indices):
    def mark(draw, row, column, px, py):
        if column >= 2:
            return
        frame = frames[row]
        camera = frame.camera
        index = indices[row]
        lights = batch.jobs[index]["point_lights"]
        for light, position in zip(lights, batch.results["point_positions"][index], strict=True):
            x = camera["origin_xy"][0] + frame.manifest["ppm"] * np.dot(position, camera["right"])
            y = camera["origin_xy"][1] - frame.manifest["ppm"] * np.dot(position, camera["up"])
            _, _, w, h = frame.cell["rect"]
            if 1 <= x < w - 1 and 1 <= y < h - 1:
                x, y = px + (x + .5) * 4, py + (y + .5) * 4
                color = tuple(round(255 * min(1, .48 + x * .52)) for x in light["color"])
                draw.ellipse((x - 5, y - 5, x + 5, y + 5), outline="#161923", width=3)
                draw.ellipse((x - 4, y - 4, x + 4, y + 4), outline=color, width=2)
    return mark


def ab_images(batch, index):
    a, b = batch.read(index)
    return [Image.fromarray(a), Image.fromarray(b), diff_preview(a, b)]


def add_asset_audits(batch, atlases):
    swords, spear, slime = (atlases[name] for name in ASSETS)
    frames = [swords.frame(), swords.frame(yaw=45), swords.frame("IaiSlash", event="impact"),
              spear.frame("SpearThrust", 270, event="impact"), slime.frame("Hop", event="jump_apex")]
    lighting = [
        ("Directional", frames[0], dict(dir_light=LIGHTS["Front-right"])),
        ("Opposite", frames[0], dict(dir_light=LIGHTS["Back-left"])),
        ("Torch", frames[1], dict(dir_color=(.24,) * 3, point_lights=[point((.35, 1.15, .7))])),
        ("Flame VFX", swords.frame("FlameSlash", event="impact"), weapon(swords, FIRE)),
        ("Spear VFX", frames[3], weapon(spear, ARCANE)),
        ("Slime dual light", frames[4], dict(dir_color=(.2,) * 3, point_lights=[
            point((-.4, .55, .55)), point((.5, .55, .15), ARCANE)])),
    ]
    return [(label, batch.add(frame, mode, **settings)) for label, frame, settings in lighting for mode in MODELS]


def add_gate_audits(batch, atlases, primitives):
    frames = {
        "sphere": primitives["sphere"],
        "swordswoman": atlases["swordswoman"].frame("IaiSlash", 90, event="impact").inputs(),
        "spearman": atlases["spearman"].frame("SpearThrust", 270, event="impact").inputs(),
        "slime": atlases["slime"].frame("Hop", 45, event="jump_apex").inputs(),
    }
    lights = {"directional": dict(dir_light=LIGHTS["Front-right"]),
              "opposite": dict(dir_light=LIGHTS["Back-left"]),
              "torch": dict(dir_color=(.15,) * 3, point_lights=[point((.3, .8, .75))]),
              "magic": dict(dir_color=(.22,) * 3, point_lights=[point((-.55, .65, .25), (.2, .7, 1), 3)])}
    return {(name, mode, light): batch.add_inputs(inputs, mode, **settings)
            for name, inputs in frames.items() for mode in MODELS for light, settings in lights.items()}


def add_depth_distance_audits(batch, atlases, primitives):
    camera_back = np.array([0, .5, np.sqrt(3) / 2])
    frames = {"sphere": (primitives["sphere"], .4),
              "swordswoman": (atlases["swordswoman"].frame().inputs(), 1.0)}
    distances = (.72, 1.4)
    return {asset: [batch.add_inputs(inputs, "lambert", dir_color=(0,) * 3,
                                     point_lights=[point((0, height, 0) + camera_back * distance, (1, 1, 1), 1.8, 2.2)])
                    for distance in distances]
            for asset, (inputs, height) in frames.items()}


def depth_distance_response(batch, indices):
    near, far = (batch.read(i) for i in indices)
    mask = interior(near[0][..., 3] == 255)
    response = [
        float((luma(a[..., :3]) - luma(b[..., :3]))[mask].mean()) for a, b in zip(near, far, strict=True)
    ]
    return dict(direct_luma_drop=response[0], sprite_luma_drop=response[1])


def weapon(atlas, color):
    region = json_file(PROFILE)["assets"][atlas.directory.name]["weapon_visibility"]
    return dict(dir_color=(.20,) * 3, point_lights=[point((.03, .12, .19), color, 3.2, 1.95)],
                weapon_light_anchor=dict(region["bind_space_regions"][0], bone=region["bone"]))


def still_plans(batch, atlases):
    swords, spear, slime = (atlases[name] for name in ASSETS)
    inspect = [("Swordswoman / Idle / 0", swords.frame()),
               ("Swordswoman / Idle / 45", swords.frame(yaw=45)),
               ("Swordswoman / IaiSlash / 0", swords.frame("IaiSlash", event="impact")),
               ("Spearman / SpearThrust / 270", spear.frame("SpearThrust", 270, event="impact")),
               ("Slime / Hop apex / 0", slime.frame("Hop", event="jump_apex"))]
    maps = [(label, frame, batch.add(frame, outline=True)) for label, frame in inspect]
    models = [(f"{atlas.directory.name} / Idle / {yaw}", atlas.frame(yaw=yaw))
              for atlas in (swords, slime) for yaw in (0, 45)]
    shading = [(label, frame, [batch.add(frame, mode, outline=True, dir_light=SMOOTH_LIGHT, cel_smooth=smooth)
                               for mode, smooth in [("unlit", False), *[(m, False) for m in MODELS], ("cel3", True)]])
               for label, frame in models]
    opposite = [(f"{atlas.directory.name} / {yaw}\n{light}", atlas.frame(yaw=yaw),
                 batch.add(atlas.frame(yaw=yaw), dir_light=direction, outline=True))
                for atlas, yaw in ((swords, 0), (swords, 45), (slime, 0)) for light, direction in LIGHTS.items()]
    torches = [(f"Swordswoman / {yaw}\nTorch {side}", swords.frame(yaw=yaw),
                dict(dir_color=(.22,) * 3, point_lights=[point(position)]))
               for yaw in (0, 45)
               for side, position in (("left", (-.6, 1, .15)), ("front", (0, 1, .75)), ("right", (.6, 1, .15)))]
    torches += [("FlameSlash impact / 0\nCrimson VFX", swords.frame("FlameSlash", event="impact"), weapon(swords, FIRE)),
                ("SpearThrust impact / 270\nArcane VFX", spear.frame("SpearThrust", 270, event="impact"), weapon(spear, ARCANE)),
                ("Slime Hop apex / 0\nTorch + arcane", slime.frame("Hop", event="jump_apex"),
                 dict(dir_color=(.22,) * 3, point_lights=[point((-.45, .65, .4)), point((.45, .6, .1), ARCANE)]))]
    vfx = [(label, frame, batch.add(frame, outline=True, **settings)) for label, frame, settings in torches]
    rear = dict(outline=True, dir_color=(.08,) * 3, point_lights=[point((.23, .95, -.65), intensity=3)])
    limits = [("A / Torch behind torso\nSame view, local lighting", swords.frame(),
               batch.add(swords.frame(), "hemi", **rear)),
              ("A / Torch behind torso\n3D includes self-shadow", swords.frame(),
               batch.add(swords.frame(), "hemi", reference_point_shadow=True, **rear))]
    limits += [(f"B / Direct camera +{yaw} deg\nSprite baked at 0 deg", swords.frame(),
                batch.add(swords.frame(), outline=True, reference_yaw=yaw)) for yaw in (15, 30)]
    return maps, shading, opposite, vfx, limits


def animated_plans(batch, atlases):
    swords, spear, slime = (atlases[name] for name in ASSETS)
    animations = {}
    for atlas, height, radius in [(swords, 1.05, .8), (slime, .45, .65)]:
        frame = atlas.frame()
        sequence = []
        for i in range(48):
            angle = i * math.tau / 48
            lights = [point((math.cos(angle) * radius, height, math.sin(angle) * radius))]
            if atlas is slime:
                lights.append(point((-.5, .55, -.35), ARCANE, 1.5))
            sequence.append((frame, batch.add(frame, outline=True, dir_color=(.18,) * 3, point_lights=lights)))
        animations[f"p3_orbit_torch_{atlas.directory.name}_4x.gif"] = ("Orbiting torch", sequence)
    for atlas, clip, yaw, color in [(swords, "FlameSlash", 0, FIRE), (spear, "SpearThrust", 270, ARCANE)]:
        sequence = []
        event = next(event for event in atlas.clips[clip]["events"] if event["name"] == "impact")
        for frame in atlas.frames(clip, yaw):
            settings = weapon(atlas, color)
            elapsed = frame.cell["timestamp_sec"] - event["time_sec"]
            settings["point_lights"][0]["intensity"] *= .15 + .85 * math.exp(-(elapsed / .24) ** 2)
            sequence.append((frame, batch.add(frame, outline=True, **settings)))
        animations[f"p3_vfx_{clip.lower()}_relight_4x.gif"] = (f"{clip} / weapon-tip point light", sequence)
    return animations


def render_reviews(out, batch, plans, animations):
    maps, shading, opposite, vfx, limits = plans
    rows = []
    for label, frame, index in maps:
        color, normal, depth = frame.maps()
        rows.append((label, [color, normal, depth_preview(depth), Image.fromarray(batch.read(index)[1])]))
    save_png(layout("Synchronized maps / 4x nearest", ["Albedo", "Camera normal", "Relative depth", "Cel3 + ink"], rows),
             out / "p3_maps_inspect_4x.png")
    rows, isolated = [], {}
    for label, frame, indices in shading:
        images = [batch.read(index)[1] for index in indices]
        opaque = np.asarray(next(frame.maps()))[..., 3] == 255
        baseline, smoothed = [isolated_rate(pixels, opaque) for pixels in images[-2:]]
        isolated[label] = dict(cel3=baseline, cel3_smooth=smoothed)
        rows.append((f"{label}\nIsolated: {baseline:.2%} to {smoothed:.2%}", list(map(Image.fromarray, images))))
    save_png(layout("Shading models / world light +Z, elevation 15 deg", ["Unlit", "Lambert", "Hemi ambient", "Cel3", "Cel3 + smooth"], rows),
             out / "p3_shading_models_4x.png")
    for filename, title, plan, mark in [
        ("p3_opposite_light_ab_4x.png", "Directional light / same pose and camera", opposite, False),
        ("p3_torch_and_vfx_ab_4x.png", "Torch and VFX / circles are light-position overlays", vfx, True),
        ("p3_single_layer_limits_4x.png", "Single layer / self-shadow and camera yaw", limits, False),
    ]:
        marker = marker_for(batch, [frame for _, frame, _ in plan], [i for _, _, i in plan]) if mark else None
        rows = [(label, ab_images(batch, index)) for label, _, index in plan]
        save_png(layout(title, ["Direct 3D", "Relit 2D", "5x absolute diff"], rows, marker), out / filename)
    for filename, (title, sequence) in animations.items():
        images = []
        for i, (frame, index) in enumerate(sequence):
            marker = marker_for(batch, [frame], [index])
            row = [(f"{frame.asset}\n{frame.clip}\nFrame {i + 1} / {len(sequence)}",
                    ab_images(batch, index)[:2])]
            images.append(layout(title, ["Direct 3D", "Relit 2D"], row, marker))
        duration = [round((i + 1) * 100 / 12) * 10 - round(i * 100 / 12) * 10 for i in range(len(images))]
        images[0].save(out / filename, save_all=True, append_images=images[1:], duration=duration, loop=0, disposal=2)
    return isolated


def same_face(front, back, albedo):
    mask = interior(albedo[..., 3] == 255)
    # 逆光画像を参照せず、順光で明るくなった不透明画素だけを選ぶ。
    mask &= luma(front[..., :3]) > luma(albedo[..., :3]) * .98
    lit, shadow = (float(luma(image[..., :3])[mask].mean()) for image in (front, back))
    return dict(pixels=int(mask.sum()), lit_luma=lit, opposite_luma=shadow, luma_drop=lit - shadow)


def atlas_summary(manifest):
    return dict(canvas=[manifest["canvas_width"], manifest["canvas_height"]], ppm=manifest["ppm"],
                frames=manifest["atlas"]["total_frames"], bake_seconds=manifest["bake_seconds"],
                vram_rgba8_bytes=sum(p["raw_rgba_bytes"] for m in manifest["maps"].values() for p in m["pages"]),
                png_bytes=sum(p["disk_png_bytes"] for m in manifest["maps"].values() for p in m["pages"]),
                maps={name: info["pages"] for name, info in manifest["maps"].items()})


def write_metrics(out, batch, atlases, audits, gate_audits, depth_audits, plans, animations, isolated):
    _, _, opposite, vfx, limits = plans
    # 全バッチを計測する。輪郭の比較はマスク差、照明差は内側の画素で測る。
    comparisons = [dict(job=i, shading=job["shading"], yaw=job["yaw"], clip=job["clip"],
                        asset=Path(job["model"]).stem, time_sec=job.get("time_sec", 0),
                        dir_light=job.get("dir_light", [.428, .759, .491]),
                        dir_color=job.get("dir_color", [1, 1, 1]), reference_yaw=job.get("reference_yaw", job["yaw"]),
                        reference_point_shadow=job.get("reference_point_shadow", False),
                        point_positions=batch.results["point_positions"][i],
                        cel_smooth=job.get("cel_smooth", False), **compare(*batch.read(i)))
                   for i, job in enumerate(batch.jobs)]
    directional = []
    for start in range(0, len(opposite), len(LIGHTS)):
        _, frame, first = opposite[start]
        _, _, second = opposite[start + 1]
        rgb = np.asarray(next(frame.maps()))
        directional.append(dict(asset=frame.asset, yaw=frame.camera["yaw"],
                                **same_face(batch.read(first)[1], batch.read(second)[1], rgb)))
    shadow_case = next(index for label, index in audits if label == "Opposite" and batch.jobs[index]["shading"] == "lambert")
    direct, sprite = batch.read(shadow_case)
    mask = interior(direct[..., 3] == 255)
    direct_luminance = luma(direct[..., :3])
    albedo = np.asarray(next(atlases["swordswoman"].frame().maps()))
    mask &= direct_luminance < .31 * luma(albedo[..., :3])
    ao = dict(ao_baked="bakedColor", separate_ao_pass=False, pixels=int(mask.sum()),
              direct_shadow_luma=float(direct_luminance[mask].mean()),
              sprite_shadow_luma=float(luma(sprite[..., :3])[mask].mean()))
    rear_unshadowed, sprite_unshadowed = batch.read(limits[0][2])
    rear_shadowed, sprite_shadowed = batch.read(limits[1][2])
    rear_delta = luma(rear_unshadowed[..., :3]) - luma(rear_shadowed[..., :3])
    validations = {name: run_khronos_validator(ROOT / atlas.manifest["source_glb_path"])
                   for name, atlas in atlases.items()}
    write_json(out / "p3_metrics.json", dict(
        units=dict(mae="8-bit RGB code values", max_diff="8-bit RGB code values",
                   psnr_db="null for exact agreement"),
        gpu_info=batch.results["gpu_info"], batch_seconds=batch.elapsed, comparisons=comparisons,
        audit_matrix=[dict(label=label, **comparisons[index]) for label, index in audits],
        regression_matrix=[dict(label=light, **comparisons[index]) for (_, _, light), index in gate_audits.items()],
        depth_distance={asset: depth_distance_response(batch, indices) for asset, indices in depth_audits.items()},
        khronos=validations,
        directional_showcase=[dict(label=label, **comparisons[i]) for label, _, i in opposite],
        torch_vfx_showcase=[dict(label=label, **comparisons[i]) for label, _, i in vfx],
        opposite_luminance=directional, ao_double_darkening=ao, isolated_color_rates=isolated,
        isolated_color_light_direction=SMOOTH_LIGHT,
        single_layer=dict(cases=[dict(label=label, **comparisons[i]) for label, _, i in limits],
                          rear_occlusion="The first pair uses local illumination. In the second, 3D samples a 512px light-view depth map with a 110-degree field of view and an 8mm depth bias. The sprite inputs are identical; they do not contain the hidden blockers.",
                          rear_changed_pixels=int((rear_delta > 0).sum()),
                          rear_pixels_dimmed_over_3_luma=int((rear_delta > 3).sum()),
                          rear_max_luma_drop=float(rear_delta.max()),
                          sprite_changed_pixels=int(np.any(sprite_unshadowed != sprite_shadowed, axis=2).sum()),
                          yaw="Baked view remains at 0 degrees. Newly visible geometry is available only from another view or 3D."),
        animations={name: [index for _, index in sequence] for name, (_, sequence) in animations.items()},
        atlases={name: atlas_summary(atlas.manifest) for name, atlas in atlases.items()},
        phase4_input=dict(schema_version=1, fps=12, ppm=41.625, elevation_deg=30,
                          camera_azimuths=list(range(0, 360, 45)), padding_px=2,
                          required_maps=list(BAKE_MAPS), optional_maps=["ao", "emissive", "material_id", "bone_id"],
                          depth="Orthographic distance in meters, RG8 u16 big-endian; see manifest near/far.",
                          origin="Top-left pixel centers, fixed union canvas and pivot.")))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--atlas-root", type=Path, default=OUT)
    parser.add_argument("--out", type=Path, default=REVIEW)
    args = parser.parse_args()
    output = args.out.resolve()
    output.mkdir(parents=True, exist_ok=True)
    atlases = {name: Atlas(args.atlas_root.resolve() / name) for name in ASSETS}
    with tempfile.TemporaryDirectory(prefix=".p3-render-", dir=output) as temporary:
        batch = Batch(Path(temporary))
        audits = add_asset_audits(batch, atlases)
        primitives = {"sphere": primitive_inputs(batch.work, "sphere")}
        gates = add_gate_audits(batch, atlases, primitives)
        depths = add_depth_distance_audits(batch, atlases, primitives)
        plans = still_plans(batch, atlases)
        animations = animated_plans(batch, atlases)
        batch.run()
        isolated = render_reviews(output, batch, plans, animations)
        write_metrics(output, batch, atlases, audits, gates, depths, plans, animations, isolated)
        print(f"Rendered {len(batch.jobs)} A/B pairs in {batch.elapsed:.2f}s: {output}")


if __name__ == "__main__":
    main()
