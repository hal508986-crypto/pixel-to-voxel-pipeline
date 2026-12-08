"""敵と専用 VFX の GLB から HD-2D カタログと再照明用アトラスを生成する。"""

import argparse
from functools import lru_cache
from io import BytesIO
import json
import math
from pathlib import Path
import struct
import subprocess
import tempfile

import numpy as np
from PIL import Image, ImageDraw

from export_animated_sprites import PROFILE, read_rgba, require, sample_times, write_json
from export_sprites import BAKER, ROOT, SHADERS, command, digest, exterior_outline, json_file, save_png
from run_phase6_mesh_opt import run_khronos_validator


ROSTER = ROOT / "configs/enemy_hd2d_roster.json"
OUT = ROOT / "outputs/enemies_hd2d"
PAD = 2
CONVENTION = "camera_azimuth_not_screen_facing"
MAPS = {"color": "albedo", "normal": "normal", "depth": "depth"}
SHADER_FILES = ("sprite_bake.vs", "sprite_albedo.fs", "sprite_normal.fs", "sprite_depth.fs")
MOTION_FIELDS = ("root_xz_displacement_max_m", "root_y_min_m", "root_y_max_m")
REVIEW_BACKGROUND = (51, 60, 76)
PREVIEWS = {
    "blackflame_dragon": "boss_blackflame_dragon_8dir_attack.gif",
    "magma_tiger": "boss_magma_tiger_8dir_attack.gif",
    "wyvern": "enemy_wyvern_8dir_fireball.gif",
}


def run_baker(*args):
    with tempfile.TemporaryFile() as log:
        result = subprocess.run([str(BAKER), *map(str, args)], cwd=ROOT,
                                stdout=log, stderr=subprocess.STDOUT, timeout=900)
        if result.returncode:
            log.seek(0, 2)
            log.seek(max(0, log.tell() - 8192))
            raise RuntimeError(log.read().decode("utf-8", errors="replace"))


class BakeGlb:
    """正本と別に、エフェクトの入力用 GLB を一時ディレクトリで組み立てる。"""

    def __init__(self, data):
        json_size, kind = struct.unpack_from("<I4s", data, 12)
        require(kind == b"JSON", "GLB の JSON チャンクが見つかりません")
        self.doc = json.loads(data[20:20 + json_size])
        self.binary = bytearray(data[28 + json_size:])

    def append_view(self, data):
        self.binary.extend(b"\0" * (-len(self.binary) % 4))
        views = self.doc["bufferViews"]
        views.append(dict(buffer=0, byteOffset=len(self.binary), byteLength=len(data)))
        self.binary.extend(data)
        return len(views) - 1

    def append_accessor(self, data, component, kind, count):
        accessors = self.doc["accessors"]
        accessors.append(dict(bufferView=self.append_view(data), componentType=component,
                              type=kind, count=count))
        return len(accessors) - 1

    def write(self, path):
        self.doc["buffers"][0]["byteLength"] = len(self.binary)
        chunk = json.dumps(self.doc, separators=(",", ":")).encode("utf-8")
        chunk += b" " * (-len(chunk) % 4)
        binary = self.binary + b"\0" * (-len(self.binary) % 4)
        path.write_bytes(struct.pack("<4sII", b"glTF", 2, 28 + len(chunk) + len(binary))
                         + struct.pack("<I4s", len(chunk), b"JSON") + chunk
                         + struct.pack("<I4s", len(binary), b"BIN\0") + binary)

    @property
    def animation_type(self):
        if not self.doc.get("animations"):
            return "static"
        return "skinned" if self.doc.get("skins") else "node_animated"

    def rigid_skin(self):
        # 専用 VFX の独立メッシュを 1 ノード＝1 ボーンに写し、部位ごとの TRS を保つ。
        # 逆バインドを単位行列にし、元メッシュのローカル頂点をそのまま使用する。
        doc = self.doc
        scene = doc["scenes"][doc.get("scene", 0)]
        joints = scene["nodes"]
        nodes = doc["nodes"]
        paths = {"translation": [0, 0, 0], "rotation": [0, 0, 0, 1], "scale": [1, 1, 1]}
        require(len(joints) == len(nodes) <= 64 and sorted(joints) == list(range(len(nodes))),
                "ノードアニメーションには独立したメッシュノードが必要です")
        primitives = []
        for index, node_index in enumerate(joints):
            node = nodes[node_index]
            require(not ({"children", "matrix", "weights"} & node.keys()),
                    "VFX のノードに未対応の変換があります")
            for original in doc["meshes"][node.pop("mesh")]["primitives"]:
                primitive = dict(original, attributes=dict(original["attributes"]))
                require("targets" not in primitive, "VFX のモーフターゲットは未対応です")
                attributes = primitive["attributes"]
                count = doc["accessors"][attributes["POSITION"]]["count"]
                attributes["JOINTS_0"] = self.append_accessor(bytes([index, 0, 0, 0]) * count, 5121, "VEC4", count)
                attributes["WEIGHTS_0"] = self.append_accessor(struct.pack("<4f", 1, 0, 0, 0) * count,
                                                                5126, "VEC4", count)
                primitives.append(primitive)
            for animation in doc["animations"]:
                channels, samplers = animation["channels"], animation["samplers"]
                animated = {c["target"]["path"] for c in channels if c["target"]["node"] == node_index}
                require(animated <= paths.keys(), "VFX のアニメーションに未対応のチャンネルがあります")
                time_accessor = samplers[0]["input"]
                count = doc["accessors"][time_accessor]["count"]
                for path in sorted(paths.keys() - animated):
                    value = node.get(path, paths[path])
                    output = self.append_accessor(struct.pack(f"<{len(value)}f", *value) * count,
                                                  5126, f"VEC{len(value)}", count)
                    channels.append(dict(sampler=len(samplers), target=dict(node=node_index, path=path)))
                    samplers.append(dict(input=time_accessor, output=output))
            for path in paths:
                node.pop(path, None)
        doc["meshes"] = [dict(primitives=primitives)]
        doc["skins"] = [dict(joints=joints)]
        scene["nodes"] = [*joints, len(nodes)]
        nodes.append(dict(mesh=0, skin=0, name="VfxMesh"))

    def emissive_palette(self):
        # ベース色と同じ UV を使う発光パレットを先に合成する。
        doc = self.doc

        def image(texture):
            require(texture.get("texCoord", 0) == 0, "VFX のパレットは TEXCOORD_0 が必要です")
            source = doc["images"][doc["textures"][texture["index"]]["source"]]
            view = doc["bufferViews"][source["bufferView"]]
            start = view.get("byteOffset", 0)
            with Image.open(BytesIO(self.binary[start:start + view["byteLength"]])) as decoded:
                return np.asarray(decoded.convert("RGBA"))

        def linear(values):
            x = values / 255
            return np.where(x <= 0.04045, x / 12.92, ((x + 0.055) / 1.055) ** 2.4)

        for material in doc.get("materials", []):
            if "emissiveTexture" not in material:
                continue
            pbr = material["pbrMetallicRoughness"]
            base_texture = pbr["baseColorTexture"]
            base, emissive = image(base_texture), image(material["emissiveTexture"])
            require(base.shape == emissive.shape, "ベース色と発光パレットの寸法が異なります")
            rgb = (linear(base[..., :3]) * pbr.get("baseColorFactor", [1, 1, 1, 1])[:3]
                   + linear(emissive[..., :3]) * material["emissiveFactor"])
            rgb = np.minimum(rgb, 1)
            rgb = np.where(rgb <= 0.0031308, rgb * 12.92, 1.055 * rgb ** (1 / 2.4) - 0.055)
            rgba = base.copy()
            rgba[..., :3] = np.rint(rgb * 255).astype(np.uint8)
            stream = BytesIO()
            Image.fromarray(rgba).save(stream, format="PNG")
            texture = doc["textures"][base_texture["index"]]
            doc["textures"].append(dict(texture, source=len(doc["images"])))
            doc["images"].append(dict(bufferView=self.append_view(stream.getvalue()), mimeType="image/png"))
            base_texture["index"] = len(doc["textures"]) - 1
            pbr["baseColorFactor"] = [1, 1, 1, pbr.get("baseColorFactor", [1, 1, 1, 1])[3]]


def make_binding(definition, duration, effects):
    effect = effects[definition["asset"]] if "asset" in definition else None
    start = definition.get("trigger_sec", definition.get("trigger_frac", 0) * duration)
    end = start + definition["duration_sec"] if "duration_sec" in definition else definition.get("end_frac", 1) * duration
    color, intensity, radius = definition["light"]
    require(0 <= start < end <= duration, "VFX の再生範囲がクリップ外です")
    binding = dict(
        kind="baked_glb_vfx" if effect else "procedural_pixel_vfx",
        vfx_id=effect["id"] if effect else definition["preset_type"],
        vfx_manifest_path=f"vfx/{effect['id']}/manifest.json" if effect else None,
        vfx_glb_path=effect["source_glb"] if effect else None,
        preset_type=definition["preset_type"], trigger_time_sec=start, duration_sec=end - start,
        offset_local_xyz=definition["offset"], scale=definition.get("scale", 1.0),
        blend_mode=definition.get("blend_mode", effect["blend_mode"] if effect else "alpha"),
        light_color_rgb=color, light_intensity=intensity, light_radius=radius)
    optional = ("attach_bone", "aim_local_xyz", "flicker_hz", "light_attach_bone", "light_offset_local_xyz",
                "additional_lights", "charge_end_frac", "spray_end_frac", "leap_start_frac", "ring_radius_m", "count")
    binding.update({key: definition[key] for key in optional if key in definition})
    return binding


def schedule_clips(asset, inspection, profile, fps, effects):
    audits = inspection["clips"]
    static = not audits
    if static:
        audits = [dict(name="bind", glb_duration_sec=1 / fps, loop=True,
                       **dict.fromkeys(MOTION_FIELDS, 0))]
    require(asset.get("vfx", {}).keys() <= {a["name"] for a in audits}, "VFX に未定義のクリップがあります")
    clips, specs = [], []
    for index, audit in enumerate(audits):
        name, duration, loop = audit["name"], audit["glb_duration_sec"], audit["loop"]
        require(duration > 0 and name and type(loop) is bool, f"クリップ定義が無効です: {name!r}")
        times, step = sample_times(duration, fps, loop)
        motion = {key: audit[key] for key in MOTION_FIELDS}
        moves = motion[MOTION_FIELDS[0]] > 1e-6 or motion[MOTION_FIELDS[2]] - motion[MOTION_FIELDS[1]] > 1e-6
        definition = asset.get("vfx", {}).get(name)
        bindings = [make_binding(definition, duration, effects)] if definition else []
        peak_fraction = asset.get("peak_fractions", {}).get(name, asset.get("peak_fraction"))
        peak = duration * (peak_fraction if peak_fraction is not None else (0 if loop else 0.5))
        if bindings and peak_fraction is None and not loop:
            peak = bindings[0]["trigger_time_sec"]
        events = []
        for binding in bindings:
            trigger = binding["trigger_time_sec"]
            nearest = min(range(len(times)), key=lambda i: abs(times[i] - trigger))
            events.append(dict(name="vfx_trigger", source=f"roster:{asset['id']}/{name}", time_sec=trigger,
                               frame_index=nearest, frame_time_sec=times[nearest],
                               timing_error_sec=abs(times[nearest] - trigger)))
        directions = [dict(dir_index=i, dir_name=label, yaw=yaw,
                           frames=[dict(frame_index=j, timestamp_sec=time, duration_sec=step)
                                   for j, time in enumerate(times)])
                      for i, (yaw, label) in enumerate(zip(profile["directions"], profile["direction_names"], strict=True))]
        clips.append(dict(name=name, duration_sec=duration, loop=loop, frame_count=len(times),
                          peak_time_sec=peak, vfx=bindings, events=events, directions=directions,
                          end_frame_policy=profile["loop_policy"]["loop" if loop else "non_loop"],
                          root_motion_policy="baked_in_pose" if moves else "in_place", **motion))
        specs.append(dict(name=name, times=times, out_dir=f"raw/{index}"))
    return clips, specs


def pack_maps(work, manifest, baked_frames, allow_empty):
    width, height = manifest["canvas_width"], manifest["canvas_height"]
    cell_width, cell_height = width + 2 * PAD, height + 2 * PAD
    limit = manifest["atlas"]["max_page_size"]
    max_cols, max_rows = limit // cell_width, limit // cell_height
    require(max_cols and max_rows, f"{width}x{height} のキャンバスがページに収まりません")
    capacity = max_cols * max_rows
    baked = {(r["clip"], r["dir_index"], r["frame_index"]): r for r in baked_frames}
    ordered = []
    for clip in manifest["clips"]:
        for direction in clip["directions"]:
            for frame in direction["frames"]:
                row = baked.pop((clip["name"], direction["dir_index"], frame["frame_index"]))
                require(row["yaw"] == direction["yaw"] and row["time_sec"] == frame["timestamp_sec"],
                        "ベイク済みフレームの方向または時刻が一致しません")
                ordered.append((frame, row))
    require(not baked and len(ordered) == len(baked_frames), "ベイク済みフレーム数が一致しません")
    maps = manifest["maps"]
    visible = False
    for page, start in enumerate(range(0, len(ordered), capacity)):
        batch = ordered[start:start + capacity]
        cols = min(max_cols, max(math.ceil(len(batch) / max_rows),
                                 math.ceil(math.sqrt(len(batch) * cell_height / cell_width))))
        shape = (math.ceil(len(batch) / cols) * cell_height, cols * cell_width, 4)
        sheets = {name: np.zeros(shape, dtype=np.uint8) for name in maps}
        for slot, (frame, row) in enumerate(batch):
            x, y = slot % cols * cell_width + PAD, slot // cols * cell_height + PAD
            frame.update(page=page, rect=[x, y, width, height], sha256_rgba={})
            color_alpha = None
            for name, sheet in sheets.items():
                cell = read_rgba(work / row["renders"][MAPS[name]])
                require(cell.shape == (height, width, 4), "フレーム寸法が一致しません")
                alpha = cell[..., 3]
                if name == "color":
                    color_alpha = alpha
                    opaque = bool(alpha.any())
                    visible |= opaque
                    require(opaque or allow_empty, f"敵のフレームが空です: {row['clip']} {row['time_sec']}")
                    require(np.all((alpha == 0) | (alpha == 255)), "アルファが二値ではありません")
                    require(not alpha[[0, -1]].any() and not alpha[:, [0, -1]].any(), "フレームが外周で切れています")
                else:
                    require(np.array_equal(alpha, color_alpha), "マップのアルファが同期していません")
                if name == "depth":
                    values = cell[alpha != 0]
                    encoded = values[:, 0].astype(np.uint16) * 256 + values[:, 1]
                    require(np.all((encoded > 0) & (encoded < 65535)) and not cell[..., 2].any(),
                            "深度量子化が有効範囲を超えました")
                frame["sha256_rgba"][name] = digest(cell.tobytes())
                sheet[y:y + height, x:x + width] = cell
        for name, sheet in sheets.items():
            path = work / f"atlas_{name}_page_{page}.png"
            image = Image.fromarray(sheet)
            if name == "color":
                save_png(image, path)
            else:
                image.save(path)
            maps[name]["pages"].append(dict(index=page, path=path.name, width=shape[1], height=shape[0],
                                           sha256_rgba=digest(sheet.tobytes()), raw_rgba_bytes=sheet.nbytes,
                                           disk_png_bytes=path.stat().st_size))
    require(visible, "すべてのフレームが空です")
    manifest["atlas"]["total_frames"] = len(ordered)


def bake_asset(asset, out, profile, fps, page_size, effects):
    is_vfx = "blend_mode" in asset
    source = ROOT / asset["source_glb"]
    data = source.read_bytes()
    source_hash = digest(data)
    glb = BakeGlb(data)
    animation_type = glb.animation_type
    require(is_vfx or animation_type == "skinned", "敵の GLB にはスキンが必要です")
    khronos = run_khronos_validator(source)
    print(f"{asset['id']}: {animation_type}, Khronos {khronos['numErrors']} errors / "
          f"{khronos['numWarnings']} warnings", flush=True)
    subdir = Path("vfx" if is_vfx else "") / asset["id"]
    destination = out / subdir
    destination.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".hd2d-", dir=destination.parent) as temporary:
        work = Path(temporary)
        model = source
        if is_vfx:
            if animation_type == "node_animated":
                glb.rigid_skin()
            glb.emissive_palette()
            model = work / "vfx_bake_input.glb"
            glb.write(model)
        run_baker("--inspect-clips", "--model", model, "--out", work / "inspection.json")
        inspection = json_file(work / "inspection.json")
        clips, specs = schedule_clips(asset, inspection, profile, fps, effects)
        maps = dict(color=dict(pages=[], color_space="sRGB", alpha_mode="binary_0_255", ao_baked=asset["ao_baked"]))
        if not is_vfx:
            maps["normal"] = dict(pages=[], color_space="linear", encoding="camera_basis_01")
        maps["depth"] = dict(pages=[], color_space="linear", encoding="rg8_u16_be")
        write_json(work / "batch.json", dict(
            model=str(model), shader_dir=str(SHADERS), maps=[MAPS[k] for k in maps],
            ao_baked=asset["ao_baked"], ppm=profile["ppm"], elevation=profile["elevation"],
            light_space="camera", yaws=profile["directions"], auto_canvas=True, auto_depth=True,
            margin_px=profile["margin_px"], clips=specs))
        run_baker("--batch-spec", work / "batch.json")
        result = json_file(work / "batch_result.json")
        require(result["source_glb_sha256"] == digest(model.read_bytes()) and source_hash == digest(source.read_bytes()),
                "ベイク中に GLB が変わりました")
        maps["depth"].update(depth_near=result["depth"]["near"], depth_far=result["depth"]["far"])
        manifest = dict(
            schema_version=1, source_glb_path=asset["source_glb"], source_glb_sha256=source_hash,
            bake_input_sha256=result["source_glb_sha256"], animation_type=animation_type,
            baker_version=result["baker_version"], baker_sha256=digest(BAKER.read_bytes()),
            git_commit=command("git", "rev-parse", "HEAD"), profile_hash=digest(PROFILE.read_bytes()),
            shader_hashes={name: digest((SHADERS / name).read_bytes()) for name in SHADER_FILES},
            coordinate_system=dict(handedness="right", up="+Y", front="+Z", units="meters",
                                   ground_y=0, png_origin="top_left_pixel_center", positive_yaw=profile["positive_yaw"]),
            profile=profile["profile"], ppm=result["ppm"], canvas_width=result["logical_width"],
            canvas_height=result["logical_height"], pivot_xy=result["pivot_xy"], light_space=result["light_space"],
            camera=dict(projection="orthographic", elevation=result["elevation"], directions=result["directions"]),
            direction_convention=dict(semantics=CONVENTION, directions=profile["directions"]),
            direction_overrides=[], ao_baked=asset["ao_baked"], fps=fps, maps=maps, clips=clips,
            atlas=dict(profile["atlas"], max_page_size=page_size, margin_px=profile["margin_px"]),
            gpu_info=result["gpu_info"], bake_seconds=result["bake_seconds"], khronos=khronos)
        if is_vfx:
            manifest.update(blend_mode=asset["blend_mode"], color_bake="unlit_base_plus_emissive", outline_px=0)
        pack_maps(work, manifest, result["frames"], allow_empty=is_vfx)
        write_json(work / "manifest.json", manifest)
        destination.mkdir(exist_ok=True)
        pages = {page["path"] for info in maps.values() for page in info["pages"]}
        for name in [*sorted(pages), "manifest.json"]:
            (work / name).replace(destination / name)
        for path in destination.glob("atlas_*_page_*.png"):
            if path.name not in pages:
                path.unlink()
    report = dict(id=asset["id"], source_glb=asset["source_glb"], source_glb_sha256=source_hash,
                  manifest_path=(subdir / "manifest.json").as_posix(), ao_baked=asset["ao_baked"],
                  atlas_pages=len(maps["color"]["pages"]),
                  atlas_vram_mib=round(sum(p["raw_rgba_bytes"] for m in maps.values() for p in m["pages"]) / 2**20, 3),
                  atlas_total_frames=manifest["atlas"]["total_frames"],
                  **{key: manifest[key] for key in ("ppm", "canvas_width", "canvas_height", "pivot_xy",
                                                    "bake_seconds", "khronos")})
    clip_fields = ("name", "duration_sec", "loop", "frame_count", "peak_time_sec", "vfx")
    report["clips"] = [{key: clip[key] for key in clip_fields} for clip in clips]
    if is_vfx:
        report.update(animation_type=animation_type, blend_mode=asset["blend_mode"],
                      frame_count=sum(c["frame_count"] for c in clips),
                      duration_sec=sum(c["duration_sec"] for c in clips))
    else:
        report.update(display_name=asset["display_name"], category=asset["category"])
    return report


@lru_cache(maxsize=8)
def open_page(path):
    with Image.open(path) as image:
        return image.copy()


def frame_image(directory, manifest, direction, frame):
    x, y, width, height = frame["rect"]
    rect = (x, y, x + width, y + height)

    def region(name):
        page = manifest["maps"][name]["pages"][frame["page"]]
        return open_page(directory / page["path"]).crop(rect)

    base = region("color")
    if "normal" not in manifest["maps"]:
        return base
    # relight_lighting.glsl の Cel3、白色キーライト、点光源なし、平滑化なし。
    rgba = np.array(base)
    normal = np.asarray(region("normal"))[..., :3] / 127.5 - 1.0
    normal /= np.maximum(np.linalg.norm(normal, axis=2, keepdims=True), 1e-6)
    camera = manifest["camera"]["directions"][direction]
    world = normal @ np.array([camera["right"], camera["up"], -np.array(camera["forward"])])
    facing = world @ camera["effective_light_dir"]
    tone = np.array([[0.74, 0.72, 0.80], [0.91, 0.90, 0.94], [1.03, 1.02, 1.00]])
    band = np.where((facing > 0.38) | (world[..., 1] > 0.7), 2, (facing > -0.05).astype(int))
    hemi_delta = world[..., 1:2] * np.array([0.10, 0.10, 0.08])
    rgba[..., :3] = np.clip(np.rint(rgba[..., :3] * (tone[band] + 0.15 * hemi_delta)), 0, 255)
    return Image.fromarray(exterior_outline(rgba, (18, 10, 22)))


def clip_by_name(manifest, name):
    return next(clip for clip in manifest["clips"] if clip["name"] == name)


def contact_sheet(entries, out, filename, trim=False):
    if not entries:
        return
    rows = []
    draw = ImageDraw.Draw(Image.new("RGB", (1, 1)))
    width = 0
    for entry, directory, manifest, poses in entries:
        row = []
        for clip, index in poses:
            direction = clip["directions"][index]
            frame = min(direction["frames"], key=lambda f: abs(f["timestamp_sec"] - clip["peak_time_sec"]))
            sprite = frame_image(directory, manifest, index, frame)
            if trim and (bbox := sprite.getbbox()):
                sprite = sprite.crop(bbox)
            label = f"{entry['id']}  {clip['name']}  {direction['yaw']}°"
            width = max(width, sprite.width + 12, math.ceil(draw.textlength(label)) + 12)
            row.append((sprite, label))
        rows.append(row)
    heights = [max(sprite.height for sprite, _ in row) + 28 for row in rows]
    sheet = Image.new("RGB", (width * max(map(len, rows)), sum(heights)), REVIEW_BACKGROUND)
    draw = ImageDraw.Draw(sheet)
    y = 0
    for row, height in zip(rows, heights, strict=True):
        for column, (sprite, label) in enumerate(row):
            x = column * width
            sheet.paste(sprite, (x + (width - sprite.width) // 2, y + height - sprite.height - 3), sprite)
            draw.text((x + 4, y + 3), label, fill=(223, 231, 243))
        y += height
    save_png(sheet.resize((sheet.width * 2, sheet.height * 2), Image.Resampling.NEAREST), out / filename)


def animation_preview(directory, manifest, clip, path):
    width, height = manifest["canvas_width"] + 8, manifest["canvas_height"] + 20
    frames = []
    for index in range(clip["frame_count"]):
        panel = Image.new("RGB", (width * 4, height * 2), REVIEW_BACKGROUND)
        draw = ImageDraw.Draw(panel)
        for i, direction in enumerate(clip["directions"]):
            x, y = (i % 4) * width, (i // 4) * height
            sprite = frame_image(directory, manifest, i, direction["frames"][index])
            panel.paste(sprite, (x + 4, y + 16), sprite)
            draw.text((x + 4, y + 2), f"{direction['yaw']}°  {clip['name']}", fill=(223, 231, 243))
        frames.append(panel)
    duration = clip["directions"][0]["frames"][0]["duration_sec"]
    delays = [10 * max(1, round((i + 1) * duration * 100) - round(i * duration * 100))
              for i in range(len(frames))]
    frames[0].save(path, save_all=True, append_images=frames[1:], duration=delays, loop=0)


def make_reviews(out, catalog, review_clips, generated):
    review = out / "_review"
    review.mkdir(exist_ok=True)
    enemies, effects = [], []
    for entry in catalog["enemies"]:
        path = out / entry["manifest_path"]
        manifest = json_file(path)
        idle = clip_by_name(manifest, "Idle")
        attack = clip_by_name(manifest, review_clips[entry["id"]])
        enemies.append((entry, path.parent, manifest, [(clip, index) for clip in (idle, attack) for index in (0, 1, 6)]))
        if entry["id"] in PREVIEWS and entry["id"] in generated:
            animation_preview(path.parent, manifest, attack, review / PREVIEWS[entry["id"]])
            open_page.cache_clear()
    for entry in catalog["vfx_assets"].values():
        path = out / entry["manifest_path"]
        manifest = json_file(path)
        effects.append((entry, path.parent, manifest, [(manifest["clips"][0], i) for i in range(8)]))
    contact_sheet(enemies, review, "enemies_8_overview_2x.png")
    contact_sheet(effects, review, "enemies_vfx_5_sheet_2x.png", trim=True)
    open_page.cache_clear()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--roster", type=Path, default=ROSTER)
    parser.add_argument("--out", type=Path, default=OUT)
    parser.add_argument("--only", help="カンマ区切りの敵・VFX ID")
    parser.add_argument("--fps", type=int, default=12)
    parser.add_argument("--max-page-size", type=int, default=4096)
    args = parser.parse_args()
    if not (1 <= args.fps <= 100 and 1 <= args.max_page_size <= 4096):
        parser.error("fps は 1〜100、ページ寸法は 1〜4096 が有効です")
    roster = json_file(args.roster)
    require(roster["schema_version"] == 1, "未対応のロスタースキーマです")
    enemies = {entry["id"]: entry for entry in roster["enemies"]}
    effects = {entry["id"]: entry for entry in roster["vfx_assets"]}
    known = enemies.keys() | effects.keys()
    require(len(known) == len(roster["enemies"]) + len(roster["vfx_assets"]), "ロスター ID が重複しています")
    require(all(name and name == Path(name).name and name not in {".", ".."} for name in known),
            "ロスター ID がディレクトリ名として無効です")
    selected = set(map(str.strip, args.only.split(","))) if args.only else known
    if unknown := selected - known:
        parser.error(f"不明な ID: {', '.join(sorted(unknown))}")
    selected.update(binding["asset"] for name in selected & enemies.keys()
                    for binding in enemies[name]["vfx"].values() if "asset" in binding)
    profile = json_file(PROFILE)
    catalog = dict(schema_version=1, ppm=profile["ppm"], elevation=profile["elevation"], fps=args.fps,
                   direction_convention=CONVENTION)
    out = args.out.resolve()
    catalog_path = out / "enemy_catalog.json"
    prior = json_file(catalog_path) if args.only and catalog_path.exists() else {}
    if prior and any(prior.get(key) != value for key, value in catalog.items()):
        parser.error("出力先の既存カタログと設定が異なります。別の --out を指定してください")
    enemy_rows = {entry["id"]: entry for entry in prior.get("enemies", [])}
    effect_rows = prior.get("vfx_assets", {})
    for group, reports in ((effects, effect_rows), (enemies, enemy_rows)):
        for name, asset in group.items():
            if name in selected:
                report = bake_asset(asset, out, profile, args.fps, args.max_page_size, effects)
                reports[name] = report
                print(f"  {report['atlas_total_frames']} frames, {report['atlas_pages']} pages, "
                      f"{report['bake_seconds']:.2f}s", flush=True)
    catalog["enemies"] = [enemy_rows[name] for name in enemies if name in enemy_rows]
    catalog["vfx_assets"] = {name: effect_rows[name] for name in effects if name in effect_rows}
    make_reviews(out, catalog, {name: entry["review_clip"] for name, entry in enemies.items()}, selected)
    staged = catalog_path.with_suffix(".json.tmp")
    write_json(staged, catalog)
    staged.replace(catalog_path)
    print(catalog_path, flush=True)


if __name__ == "__main__":
    main()
