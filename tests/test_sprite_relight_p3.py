"""Phase 3 のマップ契約と GPU 再照明の受け入れテスト。"""

import json

import numpy as np
from PIL import Image
import pytest

from test_sprite_baker_p1 import ROOT, load_json, pixels, run, sha, validate
from build_p3_showcases import (
    ASSETS, LIGHTS, MODELS, RELIGHT, REVIEW, SMOOTH_LIGHT, Atlas, Batch, add_depth_distance_audits,
    add_gate_audits, compare, depth_distance_response, interior, isolated_rate, luma, point, primitive_inputs,
)
from export_relight_maps import BAKE_MAPS, OUT, validate_manifest
from export_sprites import exterior_outline


@pytest.fixture(scope="module")
def atlases():
    return {name: Atlas(OUT / name) for name in ASSETS}


@pytest.mark.parametrize("asset", ASSETS)
def test_atlas_contract_and_source(atlases, asset):
    manifest = atlases[asset].manifest
    source = ROOT / manifest["source_glb_path"]
    phase2 = load_json(ROOT / "outputs/sprites_anim" / asset / "manifest.json")
    assert set(manifest["maps"]) == set(BAKE_MAPS)
    for field in ("canvas_width", "canvas_height", "pivot_xy", "ppm", "source_glb_sha256"):
        assert manifest[field] == phase2[field]
    assert manifest["camera"]["directions"] == phase2["camera"]["directions"]
    assert manifest["source_glb_sha256"] == sha(source.read_bytes())
    assert manifest["ao_baked"] == ("none" if asset == "slime" else "bakedColor")
    validate(source)


def test_validator_rejects_page_hash_tampering(tmp_path, atlases):
    import copy
    from export_animated_sprites import write_json

    atlas = atlases["slime"]
    manifest = copy.deepcopy(atlas.manifest)
    for info in manifest["maps"].values():
        for page in info["pages"]:
            (tmp_path / page["path"]).write_bytes((atlas.directory / page["path"]).read_bytes())
    manifest["maps"]["normal"]["pages"][0]["sha256_rgba"] = "0" * 64
    write_json(tmp_path / "manifest.json", manifest)
    with pytest.raises(ValueError, match="hash mismatch"):
        validate_manifest(tmp_path)


@pytest.fixture(scope="module")
def primitives(tmp_path_factory):
    work = tmp_path_factory.mktemp("primitive_bakes")
    return {name: primitive_inputs(work, name) for name in ("box", "sphere")}


@pytest.fixture(scope="module")
def measurements(tmp_path_factory, atlases, primitives):
    batch = Batch(tmp_path_factory.mktemp("p3_ab"))
    indices = add_gate_audits(batch, atlases, primitives)
    batch.run()
    return batch, indices


@pytest.mark.parametrize("asset", ["sphere", *ASSETS])
@pytest.mark.parametrize("mode", MODELS)
@pytest.mark.parametrize("light", ["directional", "opposite", "torch", "magic"])
def test_direct_agreement(measurements, asset, mode, light):
    batch, indices = measurements
    metrics = compare(*batch.read(indices[asset, mode, light]))
    assert metrics["interior_pixels"] > 100
    assert metrics["mask_diff_pixels"] == 0
    assert metrics["mae"] <= (1 if mode == "cel3" else 3), metrics
    if mode != "cel3":
        assert metrics["max_diff"] <= 4, metrics


@pytest.mark.parametrize("asset", ["box", "swordswoman"])
def test_same_face_opposite_light(tmp_path, atlases, primitives, asset):
    batch = Batch(tmp_path)
    inputs = primitives["box"] if asset == "box" else atlases[asset].frame().inputs()
    front = batch.add_inputs(inputs, "lambert", dir_light=(0, 0, 1), dir_color=(.7,) * 3)
    back = batch.add_inputs(inputs, "lambert", dir_light=(0, 0, -1), dir_color=(.7,) * 3)
    batch.run()
    albedo = (np.asarray(next(atlases[asset].frame().maps())) if asset in atlases else
              pixels(inputs["color"]))
    assert compare(*batch.read(front))["mae"] < 1
    lit, shaded = batch.read(front)[1], batch.read(back)[1]
    base = luma(albedo[..., :3])
    same_face = interior(albedo[..., 3] == 255) & (base > 30) & (luma(lit[..., :3]) > base * .8)
    assert same_face.sum() > 100
    assert float((luma(lit[..., :3]) - luma(shaded[..., :3]))[same_face].mean()) > 25


@pytest.fixture(scope="module")
def depth_audit(tmp_path_factory, atlases, primitives):
    batch = Batch(tmp_path_factory.mktemp("p3_depth_audit"))
    indices = add_depth_distance_audits(batch, atlases, primitives)
    batch.run()
    return batch, indices


@pytest.mark.parametrize("asset", ["sphere", "swordswoman"])
def test_point_light_camera_axis_distance(depth_audit, asset):
    batch, indices = depth_audit
    response = depth_distance_response(batch, indices[asset])
    assert response["direct_luma_drop"] > 10
    assert abs(response["direct_luma_drop"] - response["sprite_luma_drop"]) < .5
    assert all(compare(*batch.read(index))["mae"] < 1 for index in indices[asset])


def test_baked_ao_shadow_floor(tmp_path, atlases):
    batch = Batch(tmp_path)
    frame = atlases["swordswoman"].frame()
    index = batch.add(frame, "lambert", dir_light=LIGHTS["Back-left"], dir_color=(0,) * 3,
                      ambient=(.28,) * 3)
    batch.run()
    albedo = np.asarray(next(frame.maps()))
    mask = interior(albedo[..., 3] == 255)
    expected = albedo[..., :3][mask] * .28
    for image in batch.read(index):
        assert np.max(np.abs(image[..., :3][mask] - expected)) <= .51


def test_rear_point_shadow_requires_hidden_geometry(tmp_path, atlases):
    batch = Batch(tmp_path)
    frame = atlases["swordswoman"].frame()
    settings = dict(dir_color=(.08,) * 3, point_lights=[point((.23, .95, -.65), intensity=3)])
    baseline = batch.add(frame, "hemi", **settings)
    shadowed = batch.add(frame, "hemi", **settings, reference_point_shadow=True)
    batch.run()
    unshadowed, same_sprite = batch.read(baseline)
    occluded, sprite = batch.read(shadowed)
    np.testing.assert_array_equal(same_sprite, sprite)
    np.testing.assert_array_equal(unshadowed[..., 3], occluded[..., 3])
    delta = luma(unshadowed[..., :3]) - luma(occluded[..., :3])
    assert (delta > 3).sum() >= 5
    assert delta.min() >= 0


def test_smoothing_reduces_diagonal_isolated_colors(tmp_path, atlases):
    batch = Batch(tmp_path)
    frame = atlases["swordswoman"].frame(yaw=45)
    indices = [batch.add(frame, dir_light=SMOOTH_LIGHT, cel_smooth=smooth) for smooth in (False, True)]
    batch.run()
    a, b = (batch.read(index)[1] for index in indices)
    mask = a[..., 3] == 255
    assert isolated_rate(b, mask) < isolated_rate(a, mask)
    np.testing.assert_array_equal(a[..., 3], b[..., 3])


def test_atlas_and_single_maps_same_output_with_exact_ink(tmp_path, atlases):
    frame = atlases["swordswoman"].frame(yaw=45)
    maps = list(frame.maps())
    inputs = frame.inputs()
    args = ["--shading", "unlit", "--outline"]
    for name, image in zip(BAKE_MAPS, maps, strict=True):
        image.save(tmp_path / f"{name}.png")
    rect = ",".join(map(str, inputs["rect"]))
    paths = [tmp_path / "atlas.png", tmp_path / "single.png", tmp_path / "repeat.png"]
    for i, dest in enumerate(paths):
        files = [arg for name in BAKE_MAPS for arg in
                 (f"--{name}", tmp_path / f"{name}.png" if i == 1 else inputs[name])]
        run(RELIGHT, *files, "--out", dest, *args, *([] if i == 1 else ["--rect", rect]))
    output = [pixels(path) for path in paths]
    assert len({sha(image.tobytes()) for image in output}) == 1
    np.testing.assert_array_equal(output[0], exterior_outline(np.asarray(maps[0]), (18, 10, 22)))


def test_four_point_lights_are_deterministic(tmp_path, atlases):
    frame = atlases["swordswoman"].frame(yaw=45)
    inputs = frame.inputs()
    args = [arg for name in BAKE_MAPS for arg in (f"--{name}", inputs[name])]
    args += ["--rect", ",".join(map(str, inputs["rect"])), "--yaw", "45",
             "--pivot-xy", ",".join(map(str, inputs["pivot_xy"])), "--shading", "hemi"]
    lights = [point((x, 1.05, .58), (.5, .8, 1), .6) for x in (-.5, -.18, .18, .5)]
    hashes, values = [], []
    for i, settings in enumerate((lights, lights, lights[:3])):
        path = tmp_path / f"lit_{i}.png"
        run(RELIGHT, *args, "--point-lights", json.dumps(settings), "--out", path)
        image = pixels(path)
        hashes.append(sha(image.tobytes()))
        values.append(luma(image[..., :3]).sum())
    assert hashes[0] == hashes[1] and values[0] > values[2]


@pytest.mark.parametrize("bad", ["normal", "depth", "missing_file", "dimensions", "rect", "shading", "point_count"])
def test_rejects_invalid_inputs(tmp_path, bad):
    for name in BAKE_MAPS:
        size = (6, 8) if name == "normal" and bad == "dimensions" else (8, 8)
        if not (name == "depth" and bad == "missing_file"):
            Image.new("RGBA", size, (127, 127, 255, 255)).save(tmp_path / f"{name}.png")
    args = [arg for name in BAKE_MAPS if name != bad for arg in (f"--{name}", tmp_path / f"{name}.png")]
    extras = {"rect": ["--rect", "7,7,8,8"], "shading": ["--shading", "phong"],
              "point_count": ["--point-lights", json.dumps([point((0, 0, 0))] * 5)]}.get(bad, [])
    path = tmp_path / "out.png"
    result = run(RELIGHT, *args, *extras, "--out", path, check=False)
    assert result.returncode != 0 and "sprite_relight:" in result.stderr
    assert not path.exists()


def test_rejects_empty_batch(tmp_path):
    spec = tmp_path / "empty.json"
    spec.write_text('{"jobs":[]}', encoding="utf-8")
    result = run(RELIGHT, "--relight-spec", spec, check=False)
    assert result.returncode != 0 and "must not be empty" in result.stderr


def test_review_artifacts_match_metrics():
    metrics = load_json(REVIEW / "p3_metrics.json")
    assert len(metrics["regression_matrix"]) == 48
    assert len(metrics["animations"]) == 4
    assert all(data["numErrors"] == data["numWarnings"] == 0 for data in metrics["khronos"].values())
    rear = metrics["single_layer"]
    assert rear["rear_pixels_dimmed_over_3_luma"] >= 5 and rear["sprite_changed_pixels"] == 0
    assert rear["cases"][3]["silhouette_iou"] < rear["cases"][2]["silhouette_iou"] < .95
    for sheet in ("maps_inspect", "shading_models", "opposite_light_ab", "torch_and_vfx_ab", "single_layer_limits"):
        with Image.open(REVIEW / f"p3_{sheet}_4x.png") as image:
            assert image.format == "PNG" and image.info.get("srgb") == 0
            image.verify()
    for filename, jobs in metrics["animations"].items():
        with Image.open(REVIEW / filename) as image:
            assert image.n_frames == len(jobs) and image.info["loop"] == 0
            frame_times = []
            for i in range(image.n_frames):
                image.seek(i)
                frame_times.append(image.info["duration"])
            assert set(frame_times) == {80, 90}
            assert abs(sum(frame_times) - 1000 * len(jobs) / 12) < 10
