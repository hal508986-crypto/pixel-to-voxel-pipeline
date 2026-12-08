"""P1 の投影、画素契約、既存アセットの回帰を実機で検証する。"""

import hashlib
import json
import math
from pathlib import Path
import subprocess
import sys

import numpy as np
from PIL import Image
import pytest


ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"
sys.path.insert(0, str(SCRIPTS))
BAKER = ROOT / "viewer/build/sprite_baker.exe"
BASELINE = ROOT / "outputs/sprites/_p1_s01_baseline"
ASSETS = {
    name: ROOT / f"outputs/{name}/glb/{name}.glb"
    for name in ("swordswoman", "slime")
}
PROFILES = ("quarter32", "quarter48", "quarter64", "quarter96")
YAW_ZERO_LIGHT = np.array([.428, .759, .491])
YAW_ZERO_LIGHT /= np.linalg.norm(YAW_ZERO_LIGHT)


def run(*args, check=True, cwd=ROOT):
    result = subprocess.run(
        [str(arg) for arg in args], cwd=cwd, capture_output=True,
        encoding="utf-8", errors="replace", timeout=120,
    )
    if check:
        assert result.returncode == 0, result.stdout + result.stderr
    return result


def load_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def sha(data):
    return hashlib.sha256(data).hexdigest()


def validate(path):
    from run_phase6_mesh_opt import run_khronos_validator

    result = run_khronos_validator(path)
    assert (result["numErrors"], result["numWarnings"]) == (0, 0), result


def pixels(path):
    with Image.open(path) as image:
        return np.array(image.convert("RGBA"))


def cel_comparison(profile_dir):
    manifest = load_json(profile_dir / "manifest.json")
    unlit = manifest["styles"]["A_unlit_palette"]["directions"]
    cel = manifest["styles"]["B_cel"]["directions"]
    for a, b in zip(unlit, cel, strict=True):
        assert a["yaw"] == b["yaw"]
        yield a["yaw"], pixels(profile_dir / a["path"]), pixels(profile_dir / b["path"])


def luminance(rgba):
    # Rec.709 の sRGB コード値上の輝度。整数で比較して同輝度の丸め誤差を避ける。
    return rgba[..., :3] @ np.array([2126, 7152, 722])


def vertical_striping_rate(rgba):
    opaque = rgba[..., 3] == 255
    interior = opaque[:-2] & opaque[1:-1] & opaque[2:]
    luma = luminance(rgba)
    up, center, down = luma[:-2], luma[1:-1], luma[2:]
    extrema = ((center > up) & (center > down)) | ((center < up) & (center < down))
    assert interior.any()
    return extrema[interior].mean()


def test_axis_marker(tmp_path):
    from make_axis_fixture_glb import MARKERS, PEDESTAL, make_axis_fixture

    fixture = tmp_path / "axis_marker.glb"
    make_axis_fixture(fixture)
    make_axis_fixture(fixture)
    validate(fixture)
    out = tmp_path / "raw"
    pivot = (27, 49)
    ppm = 32
    run(BAKER, "--model", fixture, "--out", out, "--width", 65, "--height", 65,
        "--pivot", "27,49", "--ppm", ppm, "--yaws", "0,90,180,270",
        "--mode", "all", "--supersample", 4, cwd=tmp_path)
    raw = load_json(out / "bake.json")
    assert raw["light_space"] == "camera_relative"
    np.testing.assert_allclose(raw["base_light_dir"], YAW_ZERO_LIGHT, atol=1e-6, rtol=0)
    for direction in raw["directions"]:
        yaw = math.radians(direction["yaw"])
        right = np.array([math.cos(yaw), 0, -math.sin(yaw)])
        up = np.array([-.5 * math.sin(yaw), math.sqrt(3)/2, -.5 * math.cos(yaw)])
        assert np.allclose(direction["right"], right, atol=1e-6)
        assert np.allclose(direction["up"], up, atol=1e-6)
        image = pixels(out / direction["renders"]["unlit"]["path"])
        high = pixels(out / direction["renders"]["cel_ssaa"]["path"])
        assert high.shape == (260, 260, 4)
        assert direction["renders"]["cel_ssaa"]["ppm"] == 4 * ppm
        assert direction["fovy"] == pytest.approx(65 / ppm)
        for scale, rgba in [(1, image), (4, high)]:
            full_mask = np.zeros(rgba.shape[:2], dtype=bool)
            ys, xs = np.indices(full_mask.shape)
            for center, half_size, color in [PEDESTAL, *MARKERS.values()]:
                center = np.array(center)
                extent = np.array(half_size)
                x = scale * (pivot[0] + .5 + ppm * (center @ right)) - .5
                y = scale * (pivot[1] + .5 - ppm * (center @ up)) - .5
                # 各箱の正投影は、正面4方向では軸に平行な矩形になる。
                expected_mask = ((abs(xs - x) < scale * ppm * (extent @ abs(right)))
                                 & (abs(ys - y) < scale * ppm * (extent @ abs(up))))
                full_mask |= expected_mask
                if scale == 1:
                    actual_mask = np.all(rgba == (*color, 255), axis=2)
                    assert expected_mask.any()
                    if color == PEDESTAL[2]:
                        assert actual_mask.any()
                        assert not (actual_mask & ~expected_mask).any()
                    else:
                        assert np.array_equal(actual_mask, expected_mask), (direction["yaw"], color)
            assert np.array_equal(rgba[..., 3] == 255, full_mask), (direction["yaw"], scale)
        assert raw["min_world_y"] == 0
        assert abs(direction["origin_xy"][0] - pivot[0]) < 1e-4
        assert abs(direction["origin_xy"][1] - pivot[1]) < 1e-4


def test_post_processing_preserves_holes_and_coverage_ties():
    from export_sprites import downsample, exterior_outline

    sprite = np.zeros((7, 7, 4), np.uint8)
    sprite[2:5, 2:5] = (255, 255, 255, 255)
    sprite[3, 3] = 0
    outlined = exterior_outline(sprite, (18, 10, 22))
    assert tuple(outlined[1, 3]) == (18, 10, 22, 255)
    assert np.array_equal(outlined[2:5, 2:5], sprite[2:5, 2:5])
    assert not outlined[1, 1].any()

    samples = np.array([[[0, 0, 0, 255], [255, 255, 255, 255]],
                        [[0, 0, 0, 0], [0, 0, 0, 0]]], np.uint8)
    assert tuple(downsample(samples, 2, .5)[0, 0]) == (188, 188, 188, 255)
    assert not downsample(samples, 2, .51).any()


@pytest.fixture(scope="module")
def exports(tmp_path_factory):
    root = tmp_path_factory.mktemp("p1")
    for destination in ("first", "second"):
        run(sys.executable, SCRIPTS / "export_sprites.py",
            "--model", *ASSETS.values(), "--output-root", root / destination,
            "--no-review")
    return root


@pytest.mark.parametrize("asset", ASSETS)
@pytest.mark.parametrize("profile", PROFILES)
def test_render_matrix_and_determinism(exports, asset, profile):
    first = exports / "first" / asset / profile
    second = exports / "second" / asset / profile
    manifest = load_json(first / "manifest.json")
    repeat = load_json(second / "manifest.json")
    assert manifest["source_glb_sha256"] == sha(ASSETS[asset].read_bytes())
    assert manifest["camera"]["yaws"] == [0, 90, 180, 270]
    assert set(manifest["styles"]) == {
        "A_unlit_palette", "B_cel", "C_ssaa_quant", "D_cel_outline", "E_ssaa_outline"
    }
    assert manifest["bone_count"] > 0
    assert manifest["clip_name"] == "Idle"
    assert manifest["clip_duration"] == pytest.approx(2)
    assert manifest["sample_time"] == 0
    if asset == "swordswoman":
        front = manifest["styles"]["B_cel"]["directions"][0]["bounding_box"]
        assert abs(front[3] - front[1] - int(profile.removeprefix("quarter"))) <= 1
    for style, details in manifest["styles"].items():
        assert len(details["directions"]) == 4
        if details["palette"] is not None:
            palette = {tuple(color) for color in details["palette"]}
        for entry, other in zip(details["directions"], repeat["styles"][style]["directions"]):
            path = first / entry["path"]
            with Image.open(path) as image:
                assert image.mode == "RGBA" and image.info["srgb"] == 0
                rgba = np.array(image)
            assert rgba.shape == (manifest["canvas_height"], manifest["canvas_width"], 4)
            alpha = rgba[:, :, 3]
            assert set(np.unique(alpha)) == {0, 255}
            assert not rgba[alpha == 0].any()
            assert not alpha[[0, -1], :].any() and not alpha[:, [0, -1]].any()
            assert entry["border_clipping"] == 0
            assert entry["foot_contact_row_error"] <= 1
            colors = np.unique(rgba[alpha == 255, :3], axis=0)
            assert len(colors) == entry["unique_color_count"]
            cap = details["parameters"].get("max_colors")
            if cap is not None:
                assert len(colors) <= cap
            if details["palette"] is not None:
                assert {tuple(color) for color in colors} <= palette
            assert sha(rgba.tobytes()) == entry["decoded_rgba_sha256"] == other["decoded_rgba_sha256"]
            assert np.array_equal(rgba, pixels(second / other["path"]))


def test_invalid_inputs(tmp_path):
    for model, clip, message in [
        (tmp_path / "missing.glb", "bind", "GLB"),
        (ASSETS["slime"], "NotAClip", "clip"),
    ]:
        result = run(BAKER, "--model", model, "--clip", clip,
                     "--out", tmp_path / "raw", check=False)
        assert result.returncode != 0
        assert message in result.stderr

    result = run(BAKER, "--model", ASSETS["slime"], "--out", tmp_path / "raw",
                 "--width", "40000", "--supersample", "4", check=False)
    assert result.returncode != 0
    assert "GPU size limit" in result.stderr

    result = run(BAKER, "--model", ASSETS["slime"], "--out", tmp_path / "raw",
                 "--light-space", "invalid", check=False)
    assert result.returncode != 0
    assert "--light-space" in result.stderr


def test_world_light_is_fixed(tmp_path):
    run(BAKER, "--model", ASSETS["slime"], "--out", tmp_path,
        "--yaws", "0,90,180,270", "--light-space", "world")
    raw = load_json(tmp_path / "bake.json")
    assert raw["light_space"] == "world"
    np.testing.assert_allclose(raw["base_light_dir"], YAW_ZERO_LIGHT, atol=1e-6, rtol=0)
    for view in raw["directions"]:
        np.testing.assert_allclose(view["effective_light_dir"], YAW_ZERO_LIGHT, atol=1e-6, rtol=0)


def test_camera_light_is_invariant_in_camera_basis(exports):
    for asset in ASSETS:
        for profile in PROFILES:
            manifest = load_json(exports / "first" / asset / profile / "manifest.json")
            assert manifest["light_space"] == "camera_relative"
            np.testing.assert_allclose(manifest["base_light_dir"], YAW_ZERO_LIGHT, atol=1e-6, rtol=0)
            views = manifest["camera"]["basis"]
            assert [view["yaw"] for view in views] == [0, 90, 180, 270]
            np.testing.assert_allclose(views[0]["effective_light_dir"], YAW_ZERO_LIGHT, atol=1e-6, rtol=0)
            axes = ("right", "up", "forward")
            expected = [np.dot(YAW_ZERO_LIGHT, views[0][axis]) for axis in axes]
            for view in views:
                actual = [np.dot(view["effective_light_dir"], view[axis]) for axis in axes]
                np.testing.assert_allclose(actual, expected, atol=1e-5, rtol=0, err_msg=str(view["yaw"]))


@pytest.mark.parametrize("asset", ASSETS)
@pytest.mark.parametrize("profile", ("quarter64", "quarter96"))
def test_cel_pixel_difference_spread(exports, asset, profile):
    rates = {}
    for yaw, unlit, cel in cel_comparison(exports / "first" / asset / profile):
        opaque = unlit[..., 3] == 255
        assert np.array_equal(opaque, cel[..., 3] == 255)
        rates[yaw] = np.any(unlit[opaque, :3] != cel[opaque, :3], axis=1).mean()
    assert max(rates.values()) - min(rates.values()) <= .10, rates


def test_slime_cel_vertical_striping(exports):
    for yaw, _, cel in cel_comparison(exports / "first/slime/quarter96"):
        if yaw == 270:
            rate = vertical_striping_rate(cel)
            assert rate <= .05, f"{rate:.2%}"
            break
    else:
        pytest.fail("270 度のスプライトがありません")


def test_clip_frame_and_fraction_select_same_gpu_pose(tmp_path):
    raw = {}
    for name, args in {"first": ["--clip", "1", "--frame", "0"],
                       "last": ["--clip", "Hop", "--anim-frac", "1"]}.items():
        directory = tmp_path / name
        run(BAKER, "--model", ASSETS["slime"], "--out", directory,
            "--width", 80, "--height", 100, "--pivot", "39,78", "--yaws", "0", *args)
        raw[name] = load_json(directory / "bake.json")
    clip = raw["last"]["clip"]
    assert clip["name"] == "Hop"
    assert clip["frame"] == clip["frame_count"] - 1
    assert clip["sample_time"] == pytest.approx(clip["frame"] * .017)
    for name, frame in (("middle", clip["frame_count"] // 2), ("same", clip["frame"])):
        run(BAKER, "--model", ASSETS["slime"], "--out", tmp_path / name,
            "--width", 80, "--height", 100, "--pivot", "39,78", "--yaws", "0",
            "--clip", "Hop", "--frame", frame)
    assert np.array_equal(pixels(tmp_path / "same/0_cel.png"), pixels(tmp_path / "last/0_cel.png"))
    assert not np.array_equal(pixels(tmp_path / "first/0_cel.png"), pixels(tmp_path / "middle/0_cel.png"))


def test_existing_glbs_and_viewer_regression(tmp_path, exports):
    fixtures = load_json(BASELINE / "fixtures.json")["candidates"]
    for relative, data in fixtures.items():
        assert sha((ROOT / relative).read_bytes()) == data["sha256"], relative
    for path in ASSETS.values():
        validate(path)
    for path, expected in load_json(BASELINE / "viewer_inputs.json")["sha256"].items():
        assert sha((ROOT / path).read_bytes()) == expected, path
    for capture in load_json(BASELINE / "captures.json"):
        destination = tmp_path / f'{capture["name"]}.png'
        run(ROOT / "viewer/build/quarter_viewer.exe", *capture["args"][:-1], destination)
        assert sha(pixels(destination).tobytes()) == capture["decoded_rgba_sha256"], capture["name"]
