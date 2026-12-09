"""宝箱 sidecar の契約と既存 GLB への参照を確認する。"""

from copy import deepcopy
import json
from pathlib import Path
import subprocess
import sys

import pytest
from PIL import Image, ImageChops

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from envfx_schema import validate_envfx_sidecar

RANKS = ("wood_iron", "royal_gold", "obsidian_arcane")
VIEWER = ROOT / "viewer/build/quarter_viewer.exe"
CHESTS = ROOT / "outputs/srpg_chests/glb"


def sample():
    return {
        "schema_version": 1, "asset_id": "chest_wood_iron",
        "material_class": "static", "voxel_density": 25,
        "parameters": {}, "surface_bindings": [],
        "anchors": [{"name": "mouth", "position": [0, 0.4, 0.16], "bone": "Base"}],
        "events": [{"id": "spark", "state": "Opening", "anchor": "mouth",
                    "time": 0.38, "kind": "burst", "count": 16}],
    }


@pytest.mark.parametrize("field,value", [
    ("state", "Open"), ("kind", "sparks"), ("count", 1.5), ("time", -0.01),
    ("time", 0.81), ("duration", 0), ("color", [1, 0]), ("loop", 1),
    ("gravity", float("inf")), ("anchor", "absent"), ("seed_salt", 1.5),
])
def test_event_constraints(field, value):
    data = sample()
    data["events"][0][field] = value
    with pytest.raises(ValueError):
        validate_envfx_sidecar(data)


def test_duplicate_event_id_and_incomplete_event():
    data = sample()
    data["events"].append(deepcopy(data["events"][0]))
    with pytest.raises(ValueError):
        validate_envfx_sidecar(data)
    del data["events"][1:]
    del data["events"][0]["state"]
    with pytest.raises(ValueError):
        validate_envfx_sidecar(data)


@pytest.mark.parametrize("rank", RANKS)
def test_chest_sidecar_resolves_real_glb(rank):
    name = f"chest_{rank}"
    glb = CHESTS / f"{name}.glb"
    path = ROOT / "configs/envfx" / f"{name}.envfx.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    if not glb.exists():
        pytest.skip("既存宝箱 GLB が未生成")
    validate_envfx_sidecar(data, glb)
    data["anchors"][0]["bone"] = "MissingJoint"
    with pytest.raises(ValueError, match="bone"):
        validate_envfx_sidecar(data, glb)


@pytest.fixture
def chest_scene(tmp_path):
    if not VIEWER.exists() or not all((CHESTS / f"chest_{rank}.glb").exists() for rank in RANKS):
        pytest.skip("ビューアーと既存宝箱 GLB が必要")
    scene = tmp_path / "scene.txt"
    scene.write_text("\n".join(
        f"outputs/srpg_chests/glb/chest_{rank}.glb {i - 1} 0 0 0 1 1"
        for i, rank in enumerate(RANKS)
    ), encoding="utf-8")
    return scene


def run_viewer(scene, *flags, enabled=True):
    result = subprocess.run([
        str(VIEWER), "--scene", str(scene), "--envfx", str(int(enabled)), "--no-hud", *map(str, flags),
    ], cwd=ROOT, capture_output=True, timeout=45)
    assert result.returncode == 0, result.stderr.decode(errors="replace")


@pytest.mark.parametrize("path,rigs", [("static_cache", 0), ("legacy", 3)])
def test_chest_render_paths_and_particles(tmp_path, chest_scene, path, rigs):
    commands = tmp_path / "script.json"
    commands.write_text('[{"t":0.2,"chest":"all","cmd":"open"}]', encoding="utf-8")
    report = tmp_path / "bench.json"
    run_viewer(chest_scene, "--chest-path", path, "--chest-script", commands, "--envfx-time", "1.1",
               "--envfx-bench", "--bench-warmup", 0, "--bench-frames", 1, "--bench-json", report)
    metrics = json.loads(report.read_text(encoding="utf-8"))
    assert metrics["active_rigs"] == rigs
    assert metrics["active_particles"] == 96
    assert metrics["chest_static"] == 3 - rigs
    assert metrics["chest_dynamic"] == rigs
    assert metrics["duplicate_draws"] == 0
    assert metrics["draw_calls"]["envfx_particles"] in (1, 2)


def test_capture_seek_and_rapid_interrupts_are_frame_rate_independent(tmp_path, chest_scene):
    sequence = [{"t": i / 1000, "chest": "all", "cmd": "toggle"} for i in range(100)]
    sequence.extend([
        {"t": 0.2, "chest": "all", "cmd": "open"},
        {"t": 0.24, "chest": "all", "cmd": "open"},
        {"t": 0.6, "chest": "all", "cmd": "seek", "seek_t": 0.39},
    ])
    commands = tmp_path / "script.json"
    commands.write_text(json.dumps(sequence), encoding="utf-8")
    common = ["--chest-script", commands, "--scene-outline", "--outline-mode", "legacy", "--ortho", 4]
    images = []
    for fps in (30, 60, 144):
        directory = tmp_path / str(fps)
        run_viewer(chest_scene, *common, "--capture-seq", 2, "--capture-fps", fps,
                   "--capture-start", repr(0.625 - 1 / fps), "--out-dir", directory)
        assert len(list(directory.glob("*.png"))) == 2
        images.append((directory / "frame_000001.png").read_bytes())
    assert images[0] == images[1] == images[2]
    direct = tmp_path / "direct.png"
    run_viewer(chest_scene, *common, "--envfx-time", 0.625, "--out", direct)
    assert direct.read_bytes() == images[0]


def test_scripted_off_samples_lid_without_effects(tmp_path, chest_scene):
    commands = tmp_path / "script.json"
    commands.write_text('[{"t":0.2,"chest":"all","cmd":"open"}]', encoding="utf-8")

    def shot(name, t, enabled, scripted=True):
        png = tmp_path / f"{name}.png"
        flags = ["--chest-script", commands] if scripted else []
        run_viewer(chest_scene, *flags, "--ortho", 4, "--envfx-time", t, "--out", png,
                   enabled=enabled)
        return Image.open(png).convert("RGB")

    off = shot("before_off", 0.38, False)
    on = shot("before_on", 0.38, True)
    assert ImageChops.difference(off, on).getbbox() is None
    peak_off = shot("peak_off", 0.78, False)
    peak_on = shot("peak_on", 0.78, True)
    closed = shot("closed", 0.78, False, scripted=False)
    assert ImageChops.difference(peak_off, closed).getbbox() is not None
    diff = ImageChops.difference(peak_off, peak_on)
    assert diff.crop((0, 0, diff.width, diff.height // 5)).getbbox() is None
    red, green, blue = diff.split()
    changed = ImageChops.lighter(red, ImageChops.lighter(green, blue))
    background = Image.new("RGB", peak_off.size, peak_off.getpixel((0, 0)))
    occupied = ImageChops.difference(peak_off, background)
    red, green, blue = occupied.split()
    clear = ImageChops.lighter(red, ImageChops.lighter(green, blue)).point(lambda value: 0 if value else 255)
    # OFF で箱の外にあった画素にも、ON の粒子が見える。
    assert sum(changed.histogram(mask=clear)[1:]) > 100


@pytest.mark.parametrize("mood", ["day", "cave"])
def test_chest_light_does_not_reach_far_closed_chest(tmp_path, chest_scene, mood):
    chest_scene.write_text(
        "outputs/srpg_chests/glb/chest_royal_gold.glb 0 0 0 0 1 0\n"
        "outputs/srpg_chests/glb/chest_wood_iron.glb 2.6 0 0 0 1 0\n", encoding="utf-8")
    commands = tmp_path / "script.json"
    commands.write_text('[{"t":0,"chest":0,"cmd":"open"}]', encoding="utf-8")

    def shot(name, enabled, quality="medium"):
        png = tmp_path / f"{name}.png"
        run_viewer(chest_scene, "--chest-script", commands, "--envfx-quality", quality,
                   "--ortho", 3.2, "--cam-yaw", 0, "--cam-target", "1.3,0.45,0",
                   "--envfx-time", 0.4, "--mood", mood, "--out", png, enabled=enabled)
        return Image.open(png).convert("RGB")

    on, no_light = shot("light", True), shot("no_light", True, "low")
    off = shot("off", False)
    diff = ImageChops.difference(on, no_light)
    left = (0, 0, diff.width // 2, diff.height)
    right = (diff.width // 2, 0, diff.width, diff.height)
    assert any(lo != hi for lo, hi in off.crop(right).getextrema())
    assert diff.crop(left).getbbox() is not None
    assert diff.crop(right).getbbox() is None
    assert ImageChops.difference(on, off).crop(right).getbbox() is None


@pytest.mark.parametrize("time,particles", [(0.44, 40), (0.56, 0), (0.65, 0), (0.72, 0), (0.79, 40)])
def test_interrupt_and_seek_particle_counts(tmp_path, chest_scene, time, particles):
    commands = tmp_path / "script.json"
    commands.write_text(json.dumps([
        {"t": 0, "chest": 2, "cmd": "open"},
        {"t": 0.50, "chest": 2, "cmd": "close"},
        {"t": 0.61, "chest": 2, "cmd": "open"},
        {"t": 0.70, "chest": 2, "cmd": "seek", "seek_t": 0.2},
        {"t": 0.77, "chest": 2, "cmd": "seek", "seek_t": 0.39},
    ]), encoding="utf-8")
    report = tmp_path / "bench.json"
    run_viewer(chest_scene, "--chest-script", commands, "--envfx-time", time, "--envfx-bench",
               "--bench-warmup", 0, "--bench-frames", 1, "--bench-json", report)
    assert json.loads(report.read_text(encoding="utf-8"))["active_particles"] == particles
