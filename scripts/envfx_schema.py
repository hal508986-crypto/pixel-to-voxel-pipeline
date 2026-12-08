"""環境 FX sidecar の検証と GLSL の数値参照。"""

from dataclasses import dataclass
import json
import math
from pathlib import Path
import struct
import sys


ROOT = Path(__file__).resolve().parents[1]
CONFIG_DIR = ROOT / "configs/envfx"
SCHEMA = json.loads((ROOT / "configs/envfx_schema_v1.json").read_text(encoding="utf-8"))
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


def _validate_anchors(anchors, events, layout):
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
    bindings = {}
    for binding in data["surface_bindings"]:
        key = (int(binding["mesh"]), int(binding["primitive"]))
        semantic = binding["semantic"]
        if key in bindings:
            raise ValueError(f"duplicate mesh/primitive binding: {key}")
        if semantic != "solid_rock" and semantic != material:
            raise ValueError(f"invalid binding semantic {semantic} for {material}")
        bindings[key] = semantic
    if material != "static" and material not in bindings.values():
        raise ValueError(f"missing {material} binding")
    layout = read_glb_json(glb_path) if glb_path is not None else None
    if layout is not None:
        _validate_layout(bindings, layout)
    _validate_anchors(data["anchors"], data["events"], layout)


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
