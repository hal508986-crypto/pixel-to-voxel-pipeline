"""マグマ sidecar、ワールド模様、GLB と実機描画の回帰を検証する。"""

import json
from pathlib import Path
import shutil
import sys

import numpy as np
from PIL import Image
import pytest
import trimesh

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from envfx_schema import MAGMA_DEFAULTS, load_envfx_sidecar, validate_envfx_sidecar, world_position
from run_envfx_e0_e1_bench import VIEWERS, build_scenes, run_viewer

CONFIG = ROOT / "configs/envfx/envfx_magma_tile.envfx.json"
CAVE_LAVA = ROOT / "outputs/drpg_cave_60x60/glb/cave_lava_chasm.glb"


def sidecar():
    return {
        "schema_version": 1, "asset_id": "envfx_magma_tile", "material_class": "magma",
        "voxel_density": 24, "parameters": {}, "anchors": [], "events": [],
        "surface_bindings": [
            {"mesh": 0, "primitive": 0, "semantic": "solid_rock"},
            {"mesh": 0, "primitive": 1, "semantic": "magma_surface"},
        ],
    }


def test_magma_schema_defaults():
    validate_envfx_sidecar(sidecar())
    config = json.loads(CONFIG.read_text(encoding="utf-8"))
    assert set(config) == set(sidecar())
    assert config["parameters"]["voronoi_scale"] == MAGMA_DEFAULTS["voronoi_scale"] == 1.37
    assert config["parameters"]["crust_ratio"] == MAGMA_DEFAULTS["crust_ratio"] == 0.60


@pytest.mark.parametrize("key,value", [
    ("flow_speed", -0.01), ("flow_speed", 2.01), ("crust_ratio", 1.01),
    ("voronoi_scale", 0.49), ("edge_width", 0.41), ("time_quantize_hz", 31),
    ("flow_dir", [0, -0.0]), ("flow_dir", [1]), ("flow_dir", [1, 0, 0]),
    ("flow_dir", [1.1, 0]), ("flow_dir", [False, 1]),
    ("flow_dir", [0, float("inf")]), ("flow_speed", float("nan")),
])
def test_magma_parameter_constraints(key, value):
    with pytest.raises(ValueError, match=key):
        validate_envfx_sidecar(sidecar() | {"parameters": {key: value}})


@pytest.mark.parametrize("semantic", ["solid_rock", "emissive_ore", "emissive_crystal"])
def test_magma_rejects_missing_surface_or_mixed_semantics(semantic):
    data = sidecar()
    data["surface_bindings"][1]["semantic"] = semantic
    with pytest.raises(ValueError):
        validate_envfx_sidecar(data)


@pytest.mark.parametrize("quality", [0, 1, 2])
def test_magma_world_seams_and_extremes(quality):
    from envfx_schema import magma_sample

    for t in (0, 0.125, 100_000_000.125):
        # X/Z が負の四枚のタイルで同じ角を別々のローカル頂点から評価する。
        corners = [(0.5, 0, 0.5), (-0.5, 0, -0.5), (0.5, 0, 0.5), (-0.5, 0, -0.5)]
        centers = [(-1, 0, -1), (0, 0, -1), (0, 0, 0), (-1, 0, 0)]
        points = [world_position(local, center, yaw)
                  for local, center, yaw in zip(corners, centers, (0, 90, 180, 270))]
        assert np.allclose(points, (-0.5, 0, -0.5))
        assert len({magma_sample(p, t, quality=quality) for p in points}) == 1
        # 共有辺の中点も隣接タイルの任意の回転で一致する。
        edge = world_position((0.5, 0, -0.25), (-1, 0, 0), 0)
        for yaw, local in [(90, (0.25, 0, -0.5)), (180, (0.5, 0, 0.25)), (270, (-0.25, 0, 0.5))]:
            assert magma_sample(edge, t, quality=quality) == magma_sample(
                world_position(local, (0, 0, 0), yaw), t, quality=quality)

    points = [(x / 24, 0, z / 24) for x in range(-12, 12) for z in range(-12, 12)]
    assert all(magma_sample(p, 1, {"crust_ratio": 0}, quality) > 0 for p in points)
    assert all(magma_sample(p, 1, {"crust_ratio": 1}, quality) == 0 for p in points)
    assert any(magma_sample(p, 0, quality=quality) != magma_sample(p, 1, quality=quality) for p in points)
    assert any(magma_sample(p, 0, {"flow_speed": 0}, quality) !=
               magma_sample(p, 0.5, {"flow_speed": 0}, quality) for p in points)
    assert all(magma_sample(p, 1, quality=quality) ==
               magma_sample(p, 1.12, quality=quality) for p in points)
    assert any(magma_sample(p, 1e9, quality=quality) !=
               magma_sample(p, 1e9 + 0.125, quality=quality) for p in points)


def test_magma_reference_crust_ratio_calibration():
    from envfx_schema import magma_sample

    points = [(x / 24, 0, z / 24) for x in range(-180, 181, 5) for z in range(-180, 181, 5)]
    for ratio in (0.2, 0.4, 0.6, 0.8):
        crust = sum(magma_sample(p, 0.5, {"crust_ratio": ratio}) == 0 for p in points)
        assert crust / len(points) == pytest.approx(ratio, abs=0.025)


def test_magma_noise_bake_period_and_cell_phase():
    from envfx_schema import MAGMA_PERIOD, _magma_texel, _magma_texture

    pixels, _ = _magma_texture()
    assert len(set(pixels[1::4])) == MAGMA_PERIOD**2
    for x, z in ((-0.3, 3.6), (-5.25, -8.5), (0, 0)):
        assert _magma_texel(x, z) == _magma_texel(x + MAGMA_PERIOD, z - MAGMA_PERIOD)


@pytest.fixture(scope="module")
def magma_fixture():
    from build_envfx_fixtures import FIXTURE_DIR, build_fixtures

    return FIXTURE_DIR / "envfx_magma_tile.glb", build_fixtures()["envfx_magma_tile"]


def test_magma_glb_contract(magma_fixture):
    from pygltflib import GLTF2
    from run_phase6_mesh_opt import _read_accessor_np

    path, report = magma_fixture
    assert report["khronos_errors"] == report["khronos_warnings"] == 0
    assert report["normals_valid"] and report["max_index"] < 65535
    assert report["draw_calls"] == 2
    assert 50 <= report["triangles"] <= 300
    original = trimesh.load_scene(CAVE_LAVA).bounds
    assert np.array_equal(trimesh.load_scene(path).bounds, original)
    assert np.array_equal(original, [[-0.5, -0.5, -0.5], [0.5, -0.125, 0.5]])
    assert load_envfx_sidecar(path).data["surface_bindings"] == sidecar()["surface_bindings"]
    model = GLTF2().load(str(path))
    (sampler,) = model.samplers
    assert (sampler.minFilter, sampler.magFilter, sampler.wrapS, sampler.wrapT) == (9728, 9728, 33071, 33071)
    for primitive in model.meshes[0].primitives:
        assert model.accessors[primitive.indices].componentType == 5123
    rock, magma = model.meshes[0].primitives
    blob = model.binary_blob()
    assert not np.any(_read_accessor_np(model, blob, rock.attributes.NORMAL)[:, 1] == 1)
    assert np.all(_read_accessor_np(model, blob, magma.attributes.NORMAL) == (0, 1, 0))


def write_scene(path, asset, width, varying_rotation=False):
    rows = []
    for z in range(width):
        for x in range(width):
            yaw = 90 * ((x % 2) + 2 * (z % 2)) if varying_rotation else 0
            rows.append(f"{asset.as_posix()} {x-width//2} 0 {z-width//2} {yaw} 1 0")
    path.write_text("\n".join(rows) + "\n", encoding="utf-8")
    return path


def capture(scene, path, *flags, enabled=True, time=0):
    run_viewer(VIEWERS["igpu"], scene, enabled, "--ortho", 2.5, "--cam-yaw", 0,
               "--cam-target", "-0.5,-0.125,-0.5", *flags, "--out", path,
               time=time, cave=True)
    with Image.open(path) as image:
        return np.asarray(image.convert("RGB"))


@pytest.mark.parametrize("quality", ["low", "medium", "high"])
def test_magma_viewer_seams_animation_and_cap(tmp_path, magma_fixture, quality):
    asset, _ = magma_fixture
    plain = tmp_path / "plain.scene"
    # 同じ上面を一枚の 2 m 四方で作り、タイル境界のない参照にする。
    plain.write_text(f"{asset.as_posix()} -0.5 0.125 -0.5 0 2 0\n", encoding="utf-8")
    rotated = write_scene(tmp_path / "rotated.scene", asset, 2, varying_rotation=True)
    flags = ("--envfx-quality", quality)
    ref = capture(plain, tmp_path / "plain.png", *flags)
    actual = capture(rotated, tmp_path / "t0.png", *flags)
    later = capture(rotated, tmp_path / "t1.png", *flags, time=1)
    # 画面中心は溶岩四枚の共有角。側面の静的パレットは面積評価から外す。
    y, x = np.array(actual.shape[:2]) // 2
    area = np.s_[y-100:y+100, x-100:x+100]
    assert np.array_equal(ref[area], actual[area])
    top = (*flags, "--cam-pitch", 90)
    assert np.array_equal(capture(plain, tmp_path / "plain_top.png", *top),
                          capture(rotated, tmp_path / "rotated_top.png", *top))
    assert np.unique(actual[area].reshape(-1, 3), axis=0).shape[0] >= 4
    assert np.count_nonzero(np.any(actual[area] != later[area], axis=2)) > 1000
    assert actual[area].max() <= 230 and later[area].max() <= 230


def test_magma_viewer_quantized_time_stays_precise(tmp_path, magma_fixture):
    scene = write_scene(tmp_path / "rotated.scene", magma_fixture[0], 2, varying_rotation=True)
    start = 1_000_000_000
    a = capture(scene, tmp_path / "a.png", time=start)
    same_tick = capture(scene, tmp_path / "same.png", time=start + 0.12)
    next_tick = capture(scene, tmp_path / "next.png", time=start + 0.125)
    assert np.array_equal(a, same_tick)
    assert not np.array_equal(a, next_tick)


def test_magma_viewer_near_palette_and_area(tmp_path, magma_fixture):
    # 複数のセルを含む近景の上面だけで、RGB 比と面積を測る。
    scene = write_scene(tmp_path / "field.scene", magma_fixture[0], 8, varying_rotation=True)
    dst = tmp_path / "near.png"
    run_viewer(VIEWERS["igpu"], scene, True, "--ortho", 8.5, "--cam-pitch", 90,
               "--cam-yaw", 0, "--cam-target", "-0.5,-0.125,-0.5", "--out", dst, cave=True)
    with Image.open(dst) as image:
        rgb = np.asarray(image.convert("RGB"))[100:620, 380:900].reshape(-1, 3).astype(float)
    palette = np.array([[42, 26, 32], [184, 38, 20], [244, 112, 28], [255, 214, 88]])
    directions = palette / palette[:, :1]
    error = np.max(np.abs(rgb[:, None] - rgb[:, :1, None] * directions), axis=2)
    nearest = np.argmin(error, axis=1)
    assert np.max(np.min(error, axis=1)) < 1.1
    assert not np.any(np.all(rgb == 255, axis=1))
    fractions = np.bincount(nearest, minlength=4) / len(rgb)
    assert (np.array([0.55, 0.08, 0.12, 0.05]) <= fractions).all(), fractions
    assert (fractions <= np.array([0.65, 0.14, 0.18, 0.10])).all(), fractions


def test_magma_viewer_far_keeps_low_frequency_variation(tmp_path, magma_fixture):
    from run_envfx_e3_bench import ORTHO

    scene = write_scene(tmp_path / "field.scene", magma_fixture[0], 30, varying_rotation=True)
    dst = tmp_path / "far.png"
    run_viewer(VIEWERS["igpu"], scene, True, "--ortho", ORTHO[900], "--out", dst)
    with Image.open(dst) as image:
        rgb = np.asarray(image.convert("RGB"))[240:480, 400:880].reshape(-1, 3)
    colors, counts = np.unique(rgb, axis=0, return_counts=True)
    assert np.count_nonzero(counts >= len(rgb) * 0.05) >= 3
    assert np.ptp(colors[counts >= len(rgb) * 0.05, 0]) >= 20
    assert rgb[:, 0].mean() < 120

    # 旧い遠景では Voronoi と同周期の模様が原寸約 11.7m ごとに繰り返された。
    from envfx_schema import MAGMA_PERIOD
    top = tmp_path / "far_top.png"
    ortho = 54
    run_viewer(VIEWERS["igpu"], scene, True, "--ortho", ortho, "--cam-pitch", 90,
               "--cam-yaw", 0, "--out", top)
    with Image.open(top) as image:
        rgb = np.asarray(image.convert("RGB"))
    shift = round(MAGMA_PERIOD / MAGMA_DEFAULTS["voronoi_scale"] * rgb.shape[0] / ortho)
    assert np.mean(np.any(rgb[220:500, 480:650] != rgb[220:500, 480+shift:650+shift], axis=2)) > 0.2


def test_magma_viewer_fallback(tmp_path, magma_fixture):
    asset = tmp_path / "fallback_magma.glb"
    shutil.copyfile(magma_fixture[0], asset)
    scene = write_scene(tmp_path / "fallback.scene", asset, 1)
    off = tmp_path / "off.png"
    capture(scene, off, enabled=False)
    adjacent = asset.with_suffix(".envfx.json")
    for payload in (None, sidecar() | {"schema_version": 99},
                    sidecar() | {"parameters": {"flow_dir": [0, 0]}},
                    sidecar() | {"parameters": {"flow_speed": float("nan")}}):
        if payload is not None:
            adjacent.write_text(json.dumps(payload), encoding="utf-8")
        assert load_envfx_sidecar(asset).fallback_static
        fallback = tmp_path / "fallback.png"
        capture(scene, fallback)
        assert fallback.read_bytes() == off.read_bytes()


def test_magma_viewer_draw_calls_are_bounded(tmp_path, magma_fixture):
    calls = []
    for width in (1, 10, 30):
        scene = write_scene(tmp_path / "field.scene", magma_fixture[0], width)
        report = tmp_path / f"{width}.json"
        ortho = {1: 4, 10: 13, 30: 36}[width]
        run_viewer(VIEWERS["igpu"], scene, True, "--ortho", ortho,
                   "--envfx-bench", "--bench-warmup", 0, "--bench-frames", 1,
                   "--bench-json", report, "--envfx-quality", "low")
        metrics = json.loads(report.read_text(encoding="utf-8"))
        assert metrics["visible_instances"] == width**2
        assert metrics["draw_calls"]["magma_far_static"] == int(width == 30)
        off = report.with_name("off.json")
        run_viewer(VIEWERS["igpu"], scene, False, "--ortho", ortho,
                   "--envfx-bench", "--bench-warmup", 0, "--bench-frames", 1,
                   "--bench-json", off)
        assert (metrics["estimated_memory"]["gpu_texture_bytes"] -
                json.loads(off.read_text(encoding="utf-8"))["estimated_memory"]["gpu_texture_bytes"]) == 256 * 256 * 4
        calls.append(metrics["draw_calls"]["envfx_static"])
    assert calls == [1, 1, 1]


@pytest.mark.parametrize("enabled", [False, True])
def test_magma_bridge_outline_capture(tmp_path, magma_fixture, monkeypatch, enabled):
    import run_envfx_e3_bench as e3

    monkeypatch.setattr(e3, "VISUAL_DIR", tmp_path)
    scene = e3.build_scenes()["cave_60x60_magma"]
    for name, outline in (("close", False), ("outline", True)):
        e3._shot(VIEWERS["igpu"], scene, name, enabled=enabled, outline=outline,
                 ortho=6, target=e3.BRIDGE_TARGET, cave=True)
    with Image.open(tmp_path / "outline.png") as image, Image.open(tmp_path / "close.png") as close:
        actual, reference = (np.asarray(img.convert("RGB")) for img in (image, close))
    ink = (18, 10, 22)
    assert np.count_nonzero(np.all(actual == ink, axis=2) & np.any(actual != reference, axis=2)) > 100


@pytest.mark.parametrize("name,ortho", [("field_30x30", 36), ("cave_60x60", 72), ("showcase_close", 3)])
def test_envfx_off_ignores_elapsed_time_and_quality(tmp_path, magma_fixture, name, ortho):
    scene = build_scenes()[name]
    first, second = tmp_path / "first.png", tmp_path / "second.png"
    cave = name.startswith("cave")
    run_viewer(VIEWERS["igpu"], scene, False, "--ortho", ortho, "--envfx-quality", "low",
               "--out", first, time=0, cave=cave)
    run_viewer(VIEWERS["igpu"], scene, False, "--ortho", ortho, "--envfx-quality", "high",
               "--out", second, time=1, cave=cave)
    assert first.read_bytes() == second.read_bytes()
