"""環境 FX sidecar の検証と GLSL の数値参照。"""

from dataclasses import dataclass
from bisect import bisect_left
from functools import lru_cache
from itertools import accumulate
import json
import math
from pathlib import Path
import struct
import sys


ROOT = Path(__file__).resolve().parents[1]
CONFIG_DIR = ROOT / "configs/envfx"
SCHEMA = json.loads((ROOT / "configs/envfx_schema_v1.json").read_text(encoding="utf-8"))
WATER_PARAMETERS = frozenset(("water_shape", "flow_speed_mps", "wave_amp_m", "shore_foam_width_m", "flow_sign"))
SIDECAR_LIMIT = 256 * 1024
GLB_JSON_LIMIT = 16 * 1024 * 1024


def _unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"duplicate JSON field: {key}")
        result[key] = value
    return result


def _number(value):
    return type(value) in (int, float) and abs(value) <= sys.float_info.max


def _check_finite(value, field):
    if type(value) in (int, float) and not _number(value):
        raise ValueError(f"{field}: number must be finite")
    if isinstance(value, dict):
        for key, entry in value.items():
            _check_finite(entry, f"{field}.{key}")
    if isinstance(value, list):
        for i, entry in enumerate(value):
            _check_finite(entry, f"{field}[{i}]")


def read_glb_json(path):
    with Path(path).open("rb") as stream:
        header = stream.read(20)
        if len(header) != 20:
            raise ValueError("invalid GLB header")
        magic, version, length, size, chunk = struct.unpack("<4sIII4s", header)
        if (magic != b"glTF" or version != 2 or chunk != b"JSON"
                or size % 4 or size > min(length - 20, GLB_JSON_LIMIT)):
            raise ValueError("invalid GLB JSON chunk")
        layout = json.loads(stream.read(size).decode("utf-8"))
        if stream.seek(0, 2) != length or not isinstance(layout, dict):
            raise ValueError("invalid GLB length or layout")
        return layout


def _integer(value):
    return _number(value) and int(value) == value


TYPE_CHECKS = {
    "object": lambda value: isinstance(value, dict),
    "array": lambda value: isinstance(value, list),
    "string": lambda value: isinstance(value, str),
    "number": _number,
    "integer": _integer,
    "boolean": lambda value: type(value) is bool,
}


def _validate_fields(value, rules, field):
    """v1 が使うフィールド制約を正本から適用する。"""
    if "anyOf" in rules:
        for alternative in rules["anyOf"]:
            try:
                _validate_fields(value, alternative, field)
                return
            except ValueError:
                continue
        raise ValueError(f"{field}: does not match any allowed form")
    if "type" in rules and not TYPE_CHECKS[rules["type"]](value):
        raise ValueError(f"{field}: expected {rules['type']}")
    if "enum" in rules and value not in rules["enum"]:
        raise ValueError(f"{field}: unknown value")
    if "minLength" in rules and len(value) < rules["minLength"]:
        raise ValueError(f"{field}: string is empty")
    for name, out_of_range in (
        ("minimum", lambda limit: value < limit),
        ("maximum", lambda limit: value > limit),
        ("exclusiveMinimum", lambda limit: value <= limit),
        ("minItems", lambda limit: len(value) < limit),
        ("maxItems", lambda limit: len(value) > limit),
    ):
        if name in rules and out_of_range(rules[name]):
            raise ValueError(f"{field}: violates {name} {rules[name]}")
    if isinstance(value, dict):
        properties = rules.get("properties", {})
        if set(rules.get("required", ())) - value.keys():
            raise ValueError(f"{field}: missing required fields")
        if rules.get("additionalProperties") is False and value.keys() - properties.keys():
            raise ValueError(f"{field}: unexpected fields")
        for key in properties.keys() & value.keys():
            _validate_fields(value[key], properties[key], f"{field}.{key}")
    if "items" in rules:
        for i, entry in enumerate(value):
            _validate_fields(entry, rules["items"], f"{field}[{i}]")
    if "not" in rules and value == rules["not"]["const"]:
        raise ValueError(f"{field}: forbidden value")


STATE_CLIPS = {"Closed": ("Closed", 0.8), "Opening": ("Open", 0.8),
               "Opened": ("Opened", 1.6), "Closing": ("Close", 0.56)}


def _animation_durations(layout):
    accessors = layout.get("accessors", [])
    return {
        animation.get("name"): max(
            (accessors[sampler["input"]]["max"][0] for sampler in animation.get("samplers", [])),
            default=0,
        )
        for animation in layout.get("animations", [])
    }


def _validate_anchors(anchors, events, layout, waterfall):
    names = set()
    bones = set()
    durations = {}
    if layout is not None:
        try:
            bones = {layout["nodes"][joint].get("name") for skin in layout.get("skins", [])
                     for joint in skin["joints"]}
            durations = _animation_durations(layout)
        except (KeyError, IndexError, AttributeError, TypeError) as error:
            raise ValueError("invalid GLB skin or animation layout") from error
    for anchor in anchors:
        name = anchor["name"]
        if name in names:
            raise ValueError("anchors: expected a unique name")
        names.add(name)
        if (anchor.get("space") == "bone_local" and "bone" not in anchor
                or layout is not None and "bone" in anchor and anchor["bone"] not in bones):
            raise ValueError("anchors.bone: missing or unknown bone")
    ids = set()
    for event in events:
        if event["anchor"] not in names:
            raise ValueError("events.anchor: unknown anchor")
        if "id" not in event:
            continue
        if event["id"] in ids:
            raise ValueError("events.id: expected a unique id")
        ids.add(event["id"])
        if event["kind"] == "spray":
            anchor = next(anchor for anchor in anchors if anchor["name"] == event["anchor"])
            if (not waterfall or "bone" in anchor or not event.get("loop")
                    or not _number(event.get("period")) or event["period"] <= 0
                    or event.get("life", 0.8) > event["period"]
                    or "state" in event or "clip" in event):
                raise ValueError("events.spray: expected a looping waterfall event with a model-space anchor")
            continue
        if "state" not in event or "period" in event:
            raise ValueError("events.state: expected an animation state")
        default_clip, default_duration = STATE_CLIPS[event["state"]]
        clip = event.get("clip", default_clip)
        duration = durations.get(clip) if layout is not None else (
            dict(STATE_CLIPS.values()).get(clip, default_duration)
        )
        if not _number(duration) or duration <= 0:
            raise ValueError("events.clip: missing or invalid animation")
        if event["time"] > duration:
            raise ValueError("events.time: exceeds clip duration")


def _validate_layout(bindings, layout):
    meshes = layout.get("meshes")
    nodes = layout.get("nodes")
    if not isinstance(meshes, list) or not isinstance(nodes, list) or any(
        not isinstance(node, dict) for node in nodes
    ):
        raise ValueError("invalid GLB mesh/node layout")
    used_meshes = {int(node["mesh"]) for node in nodes if _integer(node.get("mesh"))}
    for mesh, primitive in bindings:
        if mesh >= len(meshes) or mesh not in used_meshes or not isinstance(meshes[mesh], dict):
            raise ValueError(f"mesh {mesh} is missing or unreferenced")
        primitives = meshes[mesh].get("primitives")
        if not isinstance(primitives, list) or primitive >= len(primitives):
            raise ValueError(f"primitive {primitive} does not exist on mesh {mesh}")
        entry = primitives[primitive]
        if not isinstance(entry, dict) or entry.get("mode", 4) != 4:
            raise ValueError(f"primitive {primitive} on mesh {mesh} must use TRIANGLES")


def validate_envfx_sidecar(data, glb_path=None):
    """不正な sidecar は ValueError を送出する。GLB 指定時は参照も検証する。"""
    version = data.get("schema_version") if isinstance(data, dict) else None
    if not _number(version) or version != SCHEMA["properties"]["schema_version"]["const"]:
        raise ValueError("unsupported schema_version")
    events = data.get("events")
    if isinstance(events, list):
        for event in events:
            if isinstance(event, dict) and "time" in event and not _number(event["time"]):
                raise ValueError("events.time: expected a finite number")
    _validate_fields(data, SCHEMA, "sidecar")
    _check_finite(data, "sidecar")

    material = data["material_class"]
    effect = {"magma": "magma_surface", "water": "water_surface"}.get(material, material)
    parameters = data["parameters"]
    if material == "water":
        if (data["voxel_density"] != 24 or "water_shape" not in parameters
                or parameters.keys() - WATER_PARAMETERS):
            raise ValueError("invalid water parameters or voxel density")
    elif parameters.keys() & WATER_PARAMETERS:
        raise ValueError("water parameters require the water material")
    if material == "foliage" and (parameters.keys() != {"foliage"} or data["voxel_density"] > 64):
        raise ValueError("invalid foliage parameters")
    if material != "foliage" and "foliage" in parameters:
        raise ValueError("foliage parameters require the foliage material")
    if material == "grass":
        if parameters.keys() != {"grass"}:
            raise ValueError("invalid grass parameters")
        palette = parameters["grass"]["palette"]
        if len({tuple(color) for color in palette}) != len(palette):
            raise ValueError("grass palette colors must be unique")
    elif "grass" in parameters:
        raise ValueError("grass parameters require the grass material")
    waterfall = parameters.get("water_shape") == "river_waterfall"
    allowed = {effect, "solid_bank" if material == "water" else "solid_rock"}
    if waterfall:
        allowed.add("waterfall_surface")
        if parameters.get("flow_sign", 1) != 1:
            raise ValueError("waterfall flow must be downstream")
    bindings = {}
    for binding in data["surface_bindings"]:
        key = (int(binding["mesh"]), int(binding["primitive"]))
        semantic = binding["semantic"]
        if key in bindings:
            raise ValueError(f"duplicate mesh/primitive binding: {key}")
        if semantic not in allowed:
            raise ValueError(f"invalid binding semantic {semantic} for {material}")
        bindings[key] = semantic
    if material != "static" and effect not in bindings.values():
        raise ValueError(f"missing {effect} binding")
    if waterfall and "waterfall_surface" not in bindings.values():
        raise ValueError("missing waterfall_surface binding")
    layout = read_glb_json(glb_path) if glb_path is not None else None
    if layout is not None:
        _validate_layout(bindings, layout)
        if material == "foliage":
            _validate_foliage_uv(glb_path, layout, bindings, len(parameters["foliage"]["clusters"]))
    _validate_anchors(data["anchors"], data["events"], layout, waterfall)


def _validate_foliage_uv(path, layout, bindings, count):
    from pygltflib import GLTF2
    from run_phase6_mesh_opt import _read_accessor_np

    glb = GLTF2().load(str(path))
    try:
        for (mesh, primitive), semantic in bindings.items():
            if semantic != "foliage":
                continue
            attrs = layout["meshes"][mesh]["primitives"][primitive]["attributes"]
            index = attrs["TEXCOORD_1"]
            if not _integer(index) or not 0 <= index < len(glb.accessors):
                raise ValueError("invalid foliage TEXCOORD_1 index")
            acc = glb.accessors[index]
            if (acc.type != "VEC2" or acc.componentType != 5126
                    or acc.count != glb.accessors[attrs["POSITION"]].count
                    or glb.bufferViews[acc.bufferView].byteStride not in (None, 8)):
                raise ValueError("invalid foliage TEXCOORD_1 layout")
            for leaf_id, rigidity in _read_accessor_np(glb, glb.binary_blob(), index):
                if not _integer(float(leaf_id)) or not 0 <= leaf_id < count or not 0 <= rigidity <= 1:
                    raise ValueError("invalid foliage leaf id or rigidity")
    except (KeyError, IndexError, AttributeError, TypeError) as error:
        raise ValueError("missing foliage TEXCOORD_1") from error


@dataclass(frozen=True)
class SidecarResult:
    data: dict | None
    path: Path | None
    reason: str | None = None

    @property
    def fallback_static(self):
        return self.data is None


def load_envfx_sidecar(glb_path, config_dir=CONFIG_DIR):
    """GLB 隣接を優先し、欠落や破損時は理由付きで静的表示に戻す。"""
    glb_path = Path(glb_path)
    adjacent = glb_path.with_suffix(".envfx.json")
    for path in (adjacent, Path(config_dir) / adjacent.name):
        try:
            with path.open("rb") as stream:
                raw = stream.read(SIDECAR_LIMIT + 1)
        except FileNotFoundError:
            continue
        except OSError as error:
            return SidecarResult(None, path, str(error))
        try:
            if len(raw) > SIDECAR_LIMIT:
                raise ValueError("sidecar exceeds size limit")
            data = json.loads(raw.decode("utf-8"), object_pairs_hook=_unique_object)
            validate_envfx_sidecar(data, glb_path)
            return SidecarResult(data, path)
        except (ValueError, OSError, RecursionError) as error:
            return SidecarResult(None, path, str(error))
    return SidecarResult(None, None, "sidecar missing")


def world_position(local, translation, yaw_deg):
    x, y, z = local
    angle = math.radians(yaw_deg)
    sine, cosine = math.sin(angle), math.cos(angle)
    return (translation[0] + x * cosine + z * sine, translation[1] + y,
            translation[2] - x * sine + z * cosine)


def quantize_world(position, voxels_per_metre):
    return tuple(math.floor(value * voxels_per_metre + 0.0001) / voxels_per_metre for value in position)


def tile_phase(position):
    x, _, z = position
    tile_x, tile_z = (math.floor(axis + 0.5) % 251 for axis in (x, z))
    return (tile_x * 0.3183099 + tile_z * 0.1414214) % 1.0


def pulse_multiplier(time, speed_hz, amplitude, phase, detail=1.0):
    wave = math.sin(6.2831853 * ((time * speed_hz + phase) % 1))
    return 1 + amplitude * wave * (0.55 + 0.45 * detail)


def soft_knee(rgb, cap):
    peak = max(rgb)
    knee = cap * 0.85
    if peak <= knee:
        return tuple(rgb)
    excess = peak - knee
    compressed = knee + (cap - knee) * (excess / (cap - knee + excess))
    return tuple(value * compressed / peak for value in rgb)


MAGMA_DEFAULTS = {
    name: rule["default"]
    for name, rule in SCHEMA["properties"]["parameters"]["properties"].items()
    if name in {"flow_speed", "flow_dir", "crust_ratio", "voronoi_scale", "edge_width",
                "time_quantize_hz", "world_quantize_vox"}
}


MAGMA_TEXTURE_SIZE = 256
MAGMA_PERIOD = 16


def _magma_random(x, z, salt, period):
    mask = period - 1
    key = (x & mask) + (z & mask) * 4096 + salt * 16777216
    state = (key * 747796405 + 2891336453) & 0xffffffff
    word = (((state >> ((state >> 28) + 4)) ^ state) * 277803737) & 0xffffffff
    return (((word >> 22) ^ word) >> 8) / 16777216


def _magma_voronoi(x, z):
    ix, iz = math.floor(x), math.floor(z)
    nearest, second, phase = 16, 16, 0
    for j in range(iz - 1, iz + 2):
        for i in range(ix - 1, ix + 2):
            dx = i + 0.5 + 0.85 * (_magma_random(i, j, 0, MAGMA_PERIOD) - 0.5) - x
            dz = j + 0.5 + 0.85 * (_magma_random(i, j, 1, MAGMA_PERIOD) - 0.5) - z
            d = dx * dx + dz * dz
            second = min(second, max(d, nearest))
            if d < nearest:
                nearest = d
                cell = (i & (MAGMA_PERIOD - 1)) + (j & (MAGMA_PERIOD - 1)) * MAGMA_PERIOD
                cell = (cell * 157 + 53) & 255
                cell ^= cell >> 4
                phase = (cell * 197 + 123) & 255
    return math.sqrt(second) - math.sqrt(nearest), phase


def _magma_noise(x, z, salt):
    ix, iz = math.floor(x), math.floor(z)
    fx, fz = x - ix, z - iz
    wx, wz = (f * f * (3 - 2 * f) for f in (fx, fz))
    a, b, c, d = (_magma_random(ix + dx, iz + dz, salt, 4)
                  for dx, dz in ((0, 0), (1, 0), (0, 1), (1, 1)))
    return (1 - wz) * (a + (b - a) * wx) + wz * (c + (d - c) * wx)


@lru_cache(maxsize=1)
def _magma_texture():
    pixels = bytearray()
    histogram = [0] * 256
    for z in range(MAGMA_TEXTURE_SIZE):
        for x in range(MAGMA_TEXTURE_SIZE):
            px, pz = ((v + 0.5) * MAGMA_PERIOD / MAGMA_TEXTURE_SIZE for v in (x, z))
            edge, phase = _magma_voronoi(px, pz)
            channels = [edge, _magma_noise(px / 4, pz / 4, 3), _magma_noise(px / 4, pz / 4, 4)]
            packed = [math.floor(min(1, max(0, v)) * 255 + 0.5) for v in channels]
            packed.insert(1, phase)
            pixels.extend(packed)
            histogram[packed[0]] += 1
    return pixels, tuple(accumulate(histogram))


def _magma_texel(x, z):
    pixels, _ = _magma_texture()
    u, v = (math.floor(axis * MAGMA_TEXTURE_SIZE / MAGMA_PERIOD) % MAGMA_TEXTURE_SIZE for axis in (x, z))
    offset = (v * MAGMA_TEXTURE_SIZE + u) * 4
    return tuple(channel / 255 for channel in pixels[offset:offset + 4])


@lru_cache(maxsize=128)
def _magma_cutoffs(ratio, edge_width):
    _, cdf = _magma_texture()
    hot, width = 1 - ratio, edge_width / 0.14
    fractions = (hot, hot * min(0.94, 0.66 * width), hot * min(0.88, 0.25 * width))
    return tuple((bisect_left(cdf, int(fraction * MAGMA_TEXTURE_SIZE**2)) + 0.5) / 255
                 for fraction in fractions)


def magma_sample(position, time, parameters=None, quality=1):
    """近景の温度段を返す。0 は地殻、1 は深紅、2 は鮮橙、3 は黄。"""
    params = MAGMA_DEFAULTS | (parameters or {})
    ratio = params["crust_ratio"]
    if ratio >= 1:
        return 0
    if ratio <= 0:
        return 3

    def f32(value):
        return struct.unpack("<f", struct.pack("<f", value))[0]

    speed, scale, hz = (f32(params[key]) for key in ("flow_speed", "voronoi_scale", "time_quantize_hz"))
    tq = math.floor(time * hz) / hz if time <= sys.float_info.max / hz else time
    dx, dz = params["flow_dir"]
    largest = max(abs(dx), abs(dz))
    if largest < 1.1754943508222875e-38:
        dx, dz = dx / largest, dz / largest
    dx, dz = f32(dx), f32(dz)
    rate = speed * scale / math.hypot(dx, dz)
    q_vox = params["world_quantize_vox"]

    def advect(world, direction):
        q = (math.floor(world * q_vox + 1e-4) + 0.5) / q_vox
        velocity = rate * direction
        travel = f32(math.fmod(tq, MAGMA_PERIOD / abs(velocity)) * velocity) if velocity else 0
        return q * scale - travel, travel

    (x, tx), (z, tz) = advect(position[0], dx), advect(position[2], dz)
    edge, phase, b, a = _magma_texel(x, z)
    if quality >= 1:
        wx, wz = 0.30 * (b - 0.5), 0.30 * (a - 0.5)
        cx, cz = 0.035 * (a - 0.5), 0.035 * (b - 0.5)
        warped, phase, _, _ = _magma_texel(x + wx + cx, z + wz + cz)
        edge = 0.88 * warped + 0.12 * edge
        if quality >= 2:
            second, _, _, _ = _magma_texel(x + 2 * (tx + wx), z + 2 * (tz + wz))
            fissure, _, _, _ = _magma_texel(x * 2 + 7.1 - 2 * wx, z * 2 + 5.3 - 2 * wz)
            f = min(1, fissure / 0.10)
            edge = 0.76 * edge + 0.24 * second - 0.055 * (1 - f * f * (3 - 2 * f))
    pulse = math.sin(math.tau * (math.fmod(tq, 1.75) / 1.75 + phase * (255 / 256)))
    edge += 0.025 * pulse * (1 - abs(2 * ratio - 1))
    return sum(edge <= cutoff for cutoff in _magma_cutoffs(ratio, params["edge_width"]))
