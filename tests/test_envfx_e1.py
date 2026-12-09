"""E1 のスキーマ、ボクセル資産、描画経路を検証する。"""

import json
from pathlib import Path
import shutil
import sys
from tempfile import TemporaryDirectory

import numpy as np
from PIL import Image
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))


def sidecar():
    return json.loads((ROOT / "configs/envfx/envfx_ore_cobalt.envfx.json").read_text(encoding="utf-8"))


@pytest.mark.parametrize("field,value", [
    ("schema_version", 2), ("schema_version", True), ("material_class", "unknown"),
    ("voxel_density", 0), ("voxel_density", float("inf")), ("extra", None),
    ("parameters", {"pulse_amp": 0.51}), ("parameters", {"unknown": 1}),
    ("parameters", {"specular_steps": float("nan")}), ("parameters", {"tint": [1, 1, -1]}),
    ("anchors", [1]), ("anchors", [{"position": [0, float("inf"), 0]}]),
    ("events", [{"anchor": "missing"}]),
    ("surface_bindings", [{"mesh": 0, "primitive": 0, "semantic": "solid_rock"},
                          {"mesh": 0, "primitive": 0, "semantic": "emissive_ore"}]),
])
def test_invalid_sidecar(field, value):
    from envfx_schema import validate_envfx_sidecar

    with pytest.raises(ValueError):
        validate_envfx_sidecar(sidecar() | {field: value})


def test_valid_sidecar_and_anchors():
    from envfx_schema import validate_envfx_sidecar

    data = sidecar() | {"anchors": [{"name": "tip", "position": [1, 2, 3]}],
                       "events": [{"anchor": "tip", "time": 0.5}]}
    validate_envfx_sidecar(data)
    validate_envfx_sidecar(data | {"parameters": {"max_luminance": 1.0}})


def test_world_quantization_and_period_boundaries():
    from envfx_schema import pulse_multiplier, quantize_world, soft_knee, tile_phase, world_position

    pos = world_position((0.13, 0.08, 0.26), (-1, 0, -2), 90)
    assert pos == pytest.approx((-0.74, 0.08, -2.13))
    assert quantize_world(pos, 24) == pytest.approx((-18 / 24, 1 / 24, -52 / 24))
    assert tile_phase(pos) == pytest.approx(tile_phase((-1.45, 0.91, -1.55)))
    assert tile_phase(pos) == pytest.approx(tile_phase((pos[0] + 251, *pos[1:])))
    assert tile_phase(pos) != pytest.approx(tile_phase((pos[0] + 1, *pos[1:])))
    phase = tile_phase(pos)
    end = (1 - phase) / 0.65
    assert pulse_multiplier(end - 1e-7, 0.65, 0.22, phase) == pytest.approx(
        pulse_multiplier(end + 1e-7, 0.65, 0.22, phase), abs=1e-6
    )
    assert pulse_multiplier(end + 0.25 / 0.65, 0.65, 0.40, phase, detail=0) == pytest.approx(1.22)
    assert soft_knee((0.3, 0.6, 1.2), 0.9) == pytest.approx((0.21700658, 0.43401316, 0.86802632))
    assert quantize_world((-1e-4, 0, 1e-4), 24) == pytest.approx((-1 / 24, 0, 0))


@pytest.fixture(scope="module")
def generated_assets():
    from build_envfx_fixtures import build_fixtures

    return build_fixtures()


@pytest.fixture
def output_dir():
    root = ROOT / "outputs/envfx"
    root.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix="e1_test_", dir=root) as directory:
        yield Path(directory)


@pytest.mark.parametrize("name", ["envfx_ore_cobalt", "envfx_ore_amber", "envfx_crystal_cyan"])
def test_fixture_glb_and_binding_limits(name, generated_assets):
    from build_envfx_fixtures import CONFIG_DIR, FIXTURE_DIR
    from envfx_schema import load_envfx_sidecar, validate_envfx_sidecar

    asset = FIXTURE_DIR / f"{name}.glb"
    report = generated_assets[asset.stem]
    assert report["khronos_errors"] == report["khronos_warnings"] == 0
    assert report["normals_valid"] and report["draw_calls"] == 2
    low, high = np.asarray(report["bbox"])
    assert low[1] == 0.0
    assert low[[0, 2]] == pytest.approx(-high[[0, 2]])
    assert high[[0, 2]] - low[[0, 2]] == pytest.approx([20 / 24, 20 / 24])
    assert 0 < report["triangles"] <= 1500
    assert report["max_index"] < 65535
    assert not load_envfx_sidecar(asset, CONFIG_DIR).fallback_static
    for index in ("mesh", "primitive"):
        data = sidecar()
        data["surface_bindings"][1][index] = 99
        with pytest.raises(ValueError, match=index):
            validate_envfx_sidecar(data, asset)


@pytest.mark.parametrize("variant", ["cobalt", "amber", "cyan"])
def test_surface_area_matches_exposed_voxel_faces(variant):
    from build_envfx_fixtures import SIZE, mesh_surfaces, shape_ore

    grid = shape_ore(variant)
    solid = np.pad(grid != 0, 1)
    exposed = np.zeros_like(grid)
    for axis in range(3):
        for sign in (-1, 1):
            slices = [slice(1, -1)] * 3
            start = 1 + sign
            slices[axis] = slice(start, start + SIZE)
            exposed += ~solid[tuple(slices)]
    for material, (points, normals, _, indices) in enumerate(mesh_surfaces(grid)):
        triangles = np.asarray(points)[np.asarray(indices).reshape(-1, 3)]
        a, b, c = triangles.transpose(1, 0, 2)
        cross = np.cross(b - a, c - a)
        area = np.linalg.norm(cross, axis=1).sum() / 2
        cells = (grid > 0) & ((grid > 5) == material)
        exposed_count = exposed[cells].sum()
        assert area * SIZE**2 == pytest.approx(exposed_count)
        assert len(triangles) < 2 * exposed_count
        face_normals = np.asarray(normals)[indices[::3]]
        assert np.all(np.einsum("ij,ij->i", cross, face_normals) > 0)


def test_fixed_scenes(generated_assets):
    from run_envfx_e0_e1_bench import build_scenes

    scenes = build_scenes()
    for count in (1, 100, 900, 3600):
        rows = [line.split() for line in scenes[f"ore_cobalt_{count}"].read_text(encoding="utf-8").splitlines()]
        assert len(rows) == count
        assert len({row[0] for row in rows}) == 1
        if count > 1:
            assert any(float(row[1]) < 0 for row in rows)
            assert {float(row[4]) for row in rows} == {0, 90, 180, 270}
        if count in (100, 900):
            assert any(float(row[1]) % 1 for row in rows)
    rows = [line.split() for line in scenes["showcase_close"].read_text(encoding="utf-8").splitlines()]
    assert {Path(row[0]).stem for row in rows} == {
        "envfx_ore_cobalt", "envfx_ore_amber", "envfx_crystal_cyan",
    }
    assert all(row[6] == "1" for row in rows)


@pytest.fixture
def local_asset(generated_assets, output_dir):
    from build_envfx_fixtures import FIXTURE_DIR

    asset = output_dir / "test_ore.glb"
    shutil.copyfile(FIXTURE_DIR / "envfx_ore_cobalt.glb", asset)
    scene = output_dir / "test.scene"
    scene.write_text(f"{asset.relative_to(ROOT).as_posix()} 0 0 0\n", encoding="utf-8")
    return asset, scene


def test_loader_fallback_and_precedence(local_asset, output_dir):
    from envfx_schema import load_envfx_sidecar

    asset, _ = local_asset
    configs = output_dir / "configs"
    configs.mkdir()
    adjacent = asset.with_suffix(".envfx.json")
    missing = load_envfx_sidecar(asset, configs)
    assert missing.fallback_static and missing.reason == "sidecar missing"
    default = configs / adjacent.name
    default.write_text(json.dumps(sidecar()), encoding="utf-8")
    valid = load_envfx_sidecar(asset, configs)
    assert not valid.fallback_static and valid.path == default
    for payload, reason in (
        ("{", "Expecting"),
        (json.dumps(sidecar() | {"schema_version": 99}), "schema_version"),
        (json.dumps(sidecar() | {"parameters": {"pulse_amp": float("nan")}}), "pulse_amp"),
        (json.dumps(sidecar() | {"events": [{"time": "now"}]}), "events.time"),
    ):
        adjacent.write_text(payload, encoding="utf-8")
        invalid = load_envfx_sidecar(asset, configs)
        assert invalid.fallback_static and invalid.path == adjacent and reason in invalid.reason


@pytest.fixture
def viewer():
    from run_envfx_e0_e1_bench import VIEWERS

    exe = VIEWERS["igpu"]
    if not exe.is_file():
        pytest.skip("quarter_viewer.exe が必要")
    return exe


def test_viewer_ore_fallback(viewer, local_asset, output_dir):
    from run_envfx_e0_e1_bench import run_viewer

    asset, scene = local_asset
    adjacent = asset.with_suffix(".envfx.json")
    off = output_dir / "off.png"
    on = output_dir / "fallback.png"
    run_viewer(viewer, scene, False, "--out", off)
    out_of_range = sidecar()
    out_of_range["surface_bindings"][1]["primitive"] = 2
    for payload in (None, "{", json.dumps(sidecar() | {"schema_version": 23}), json.dumps(out_of_range)):
        if payload is not None:
            adjacent.write_text(payload, encoding="utf-8")
        result = run_viewer(viewer, scene, True, "--out", on)
        assert (b"[ENVFX WARNING]" in result.stderr) is (payload is not None)
        assert on.read_bytes() == off.read_bytes()


def test_scene_outline_capture(viewer, generated_assets, output_dir):
    from run_envfx_e0_e1_bench import build_scenes, run_viewer

    scene = build_scenes()["showcase_close"]
    plain, outlined = output_dir / "plain.png", output_dir / "outlined.png"
    run_viewer(viewer, scene, False, "--out", plain)
    run_viewer(viewer, scene, False, "--scene-outline", "--outline-mode", "legacy", "--out", outlined)
    with Image.open(plain) as before, Image.open(outlined) as after:
        rgb = np.asarray(after.convert("RGB"))
        changed = np.any(rgb != np.asarray(before.convert("RGB")), axis=2)
        assert changed.sum() > 100
        assert np.all(rgb[changed] == (18, 10, 22))


@pytest.mark.parametrize("scene,amber", [("ore_cobalt_1", False), ("ore_amber_1", True), ("crystal_1", False)])
@pytest.mark.parametrize("cave", [False, True])
def test_viewer_ore_pixel_regions(scene, amber, cave, viewer, generated_assets, output_dir):
    from run_envfx_e0_e1_bench import build_scenes, run_viewer

    scenes = build_scenes()
    pixels = []
    for enabled in (False, True):
        png = output_dir / f"{enabled}.png"
        run_viewer(viewer, scenes[scene], enabled, "--ortho", 1.65,
                   "--cam-target", "0,0.5,0", "--out", png, cave=cave)
        with Image.open(png) as image:
            pixels.append(np.asarray(image.convert("RGB"), dtype=np.int16))
    off, on = pixels
    red, _, blue = off.transpose(2, 0, 1)
    background = (off == off[0, 0]).all(2)
    # シェーディング済みの岩盤と両鉱石は色の比で分離できる。
    ore = (~background) & ((red > blue) if amber else (blue > 1.85 * red))
    rock = ~(background | ore)
    assert min(mask.sum() for mask in (background, rock, ore)) > 1000
    assert np.array_equal(off[background], on[background])
    assert np.array_equal(off[rock], on[rock])
    weights = [0.2126, 0.7152, 0.0722]
    before, after = off[ore] @ weights, on[ore] @ weights
    delta = after - before
    assert np.all(on[ore] >= off[ore])
    assert delta.mean() > 5 and (delta > 0).mean() > 0.5
    assert after.std() >= 0.8 * before.std()
    assert not (on[ore] == 255).all(1).any()

    if not cave:
        means = []
        for time in np.linspace(0, 5, 11):
            png = output_dir / "pulse.png"
            run_viewer(viewer, scenes[scene], True, "--ortho", 1.65,
                       "--cam-target", "0,0.5,0", "--out", png, time=time)
            with Image.open(png) as image:
                rgb = np.asarray(image.convert("RGB"))
            assert np.array_equal(rgb[rock], off[rock])
            assert not (rgb[ore] == 255).all(1).any()
            means.append((rgb[ore] @ weights).mean())
        assert np.ptp(means) / 2 >= 5


def test_viewer_ore_batching_and_gpu_query_recovery(viewer, generated_assets, output_dir):
    from run_envfx_e0_e1_bench import build_scenes, run_viewer

    scenes = build_scenes()
    for count, frames in ((1, 30), (100, 30), (900, 90)):
        report = output_dir / f"{count}.json"
        run_viewer(viewer, scenes[f"ore_cobalt_{count}"], True, "--envfx-bench",
                   "--bench-warmup", 8, "--bench-frames", frames, "--bench-json", report)
        data = json.loads(report.read_text(encoding="utf-8"))
        assert data["instances"] == data["visible_instances"] == count
        assert data["unique_assets"] == 1
        expected_batches = 1 if count == 1 else 4
        assert data["draw_calls"]["envfx_static"] == expected_batches
        assert data["draw_calls"]["opaque_static"] == expected_batches
        timer = data["gpu_ms"]
        if timer["available"]:
            assert timer["delay_frames"] >= 12
            assert timer["samples"] > 0
            assert timer["pending_samples"] <= timer["delay_frames"]
            assert timer["samples"] + timer["pending_samples"] + timer["skipped_frames"] == frames
            if count == 900 and "Intel(R) UHD Graphics 630" in data["gpu_renderer"]:
                # 12 スロットを使い切った後も回収・再利用が続くことを確認する。
                assert timer["samples"] > timer["delay_frames"]
        else:
            assert "Intel(R) UHD Graphics 630" not in data["gpu_renderer"]
