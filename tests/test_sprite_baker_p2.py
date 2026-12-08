"""連続時刻と全方向の共通キャンバスを実機で検証する。"""

import json
import struct
import sys

import numpy as np
import pytest

from test_sprite_baker_p1 import BAKER, ROOT, load_json, pixels, run, sha, validate


ANIM_EXPORTER = ROOT / "scripts/export_animated_sprites.py"
ASSET_HASHES = {
    "swordswoman": "b023409361990563ad6443c4a71ad796e58528245a67f9ad889865a41f7c0559",
    "spearman": "c143935742d249ab0acfda34675c48d09c4170379d920aca3119c1d458b2f390",
    "slime": "71646baa4121f416c30eff79939e3fa2e76bcd3668af9dcdaabc03f16fde4867",
}


@pytest.fixture(scope="module")
def animated_exports(tmp_path_factory):
    directory = tmp_path_factory.mktemp("animated")
    run(sys.executable, ANIM_EXPORTER, "--out-root", directory,
        "--skip-review", "--skip-fps-compare")
    return directory


@pytest.mark.parametrize("asset", ASSET_HASHES)
def test_animated_atlas_and_clips(animated_exports, asset):
    from export_animated_sprites import validate_animated_export

    directory = animated_exports / asset
    manifest = validate_animated_export(directory)
    assert manifest["direction_convention"]["semantics"] == "camera_azimuth_not_screen_facing"
    source = ROOT / f"outputs/{asset}/glb/{asset}.glb"
    assert sha(source.read_bytes()) == manifest["source_glb_sha256"] == ASSET_HASHES[asset]
    validate(source)
    assert manifest["static_pose_consecutive_diff_pixels"] == 0
    config = load_json(ROOT / f"configs/{asset}_animations.json")
    clips = {clip["name"]: clip for clip in manifest["clips"]}
    assert clips.keys() == config["clips"].keys()
    if "Walk" in clips:
        assert clips["Walk"]["frame_count"] == 12
    pages = [pixels(directory / page["path"]) for page in manifest["atlas"]["pages"]]
    covered = [np.zeros(page.shape[:2], dtype=bool) for page in pages]
    count = grounded_count = 0
    for name, clip in clips.items():
        duration = clip["duration_sec"]
        assert clip["loop"] is config["clips"][name]["loop"]
        steps = max(1, round(duration * manifest["fps"]))
        assert clip["frame_count"] == steps + int(not clip["loop"])
        assert [d["yaw"] for d in clip["directions"]] == list(range(0, 360, 45))
        for event in clip["events"]:
            assert 0 <= event["time_sec"] <= duration
            assert abs(event["frame_time_sec"] - event["time_sec"]) == pytest.approx(event["timing_error_sec"])
            assert event["timing_error_sec"] <= 1 / manifest["fps"] + 1e-6
            if event["name"] in {"impact", "jump_apex"}:
                assert event["time_sec"] == config["clips"][name]["peak"] / config["fps"]
        for direction in clip["directions"]:
            rows = []
            frames = direction["frames"]
            assert len(frames) == clip["frame_count"]
            if clip["loop"]:
                assert frames[-1]["timestamp_sec"] < duration
            else:
                assert frames[-1]["timestamp_sec"] == duration
            for index, frame in enumerate(frames):
                count += 1
                assert frame["frame_index"] == index
                assert frame["timestamp_sec"] == pytest.approx(index * duration / steps)
                page_index = frame["page"]
                x, y, w, h = frame["rect"]
                page = pages[page_index]
                assert 2 <= x <= page.shape[1] - w - 2
                assert 2 <= y <= page.shape[0] - h - 2
                cell = covered[page_index][y-2:y+h+2, x-2:x+w+2]
                assert not cell.any()
                cell[:] = True
                rgba = page[y:y+h, x:x+w]
                assert sha(rgba.tobytes()) == frame["decoded_rgba_sha256"]
                alpha = rgba[..., 3]
                assert set(np.unique(alpha)) == {0, 255}
                assert not rgba[alpha == 0].any()
                assert not alpha[[0, -1], :].any() and not alpha[:, [0, -1]].any()
                for gutter in (page[y-2:y, x-2:x+w+2], page[y+h:y+h+2, x-2:x+w+2],
                               page[y:y+h, x-2:x], page[y:y+h, x+w:x+w+2]):
                    assert not gutter.any()
                if abs(frame["world_min_y_m"]) * manifest["ppm"] <= 1:
                    grounded_count += 1
                    assert frame["additional_ground_error_px"] == abs(
                        frame["silhouette_bottom_row"] - int(np.floor(frame["projected_rows"][1])))
                    assert frame["additional_ground_error_px"] <= 1
                rows.append(frame["silhouette_bottom_row"])
            if name == "Hop":
                apex = next(event["frame_index"] for event in clip["events"] if event["name"] == "jump_apex")
                assert rows[0] - rows[apex] >= 10
                assert abs(rows[-1] - rows[0]) <= 1
    assert grounded_count > 0
    assert count == manifest["atlas"]["total_frames"]


@pytest.mark.parametrize("asset,name", [
    ("swordswoman", "IaiSlash"), ("swordswoman", "FlameSlash"), ("spearman", "SpearThrust"),
])
def test_weapon_blade_visibility(animated_exports, asset, name):
    manifest = load_json(animated_exports / asset / "manifest.json")
    weapon = manifest["weapon_visibility"]
    exemptions = weapon["exempt_directions"]
    assert exemptions == ({"SpearThrust": [180]} if asset == "spearman" else {})
    clip = next(clip for clip in manifest["clips"] if clip["name"] == name)
    impact = next(event["frame_index"] for event in clip["events"] if event["name"] == "impact")
    for direction in clip["directions"]:
        frames = direction["frames"]
        assert all(type(frame["blade_visible_px"]) is int and
                   0 <= frame["blade_visible_px"] <= frame["opaque_pixels"] for frame in frames)
        if direction["yaw"] in exemptions.get(name, []):
            continue
        window = [frames[impact + offset]["blade_visible_px"] for offset in range(-1, 4)]
        assert min(window) >= 8 and min(window[:3]) >= 12, (name, direction["dir_name"], window)


def test_padded_atlas_spills_to_multiple_pages(tmp_path):
    from export_animated_sprites import pack_atlas

    frame = np.full((3, 4, 4), 255, dtype=np.uint8)
    entries = [({}, frame) for _ in range(5)]
    atlas = pack_atlas(tmp_path, entries, {"padding_px": 2, "layout": "fixed_grid"}, 16)
    assert atlas["page_count"] == 2
    assert [metadata["page"] for metadata, _ in entries] == [0, 0, 0, 0, 1]
    for page in atlas["pages"]:
        image = pixels(tmp_path / page["path"])
        for metadata, rgba in entries:
            if metadata["page"] == page["index"]:
                x, y, w, h = metadata["rect"]
                np.testing.assert_array_equal(image[y:y+h, x:x+w], rgba)
                image[y:y+h, x:x+w] = 0
        assert not image.any()


@pytest.mark.parametrize("asset", ["slime", "swordswoman"])
def test_animated_determinism(animated_exports, tmp_path, asset):
    run(sys.executable, ANIM_EXPORTER, "--assets", asset, "--out-root", tmp_path,
        "--skip-review", "--skip-fps-compare")
    original, repeated = (load_json(root / asset / "manifest.json") for root in (animated_exports, tmp_path))
    assert original["atlas"] == repeated["atlas"]
    assert original["clips"] == repeated["clips"]


@pytest.mark.parametrize("failure, diagnostic", [
    ("json", "Expecting"), ("missing", "atlas_page_0.png"), ("truncated", "atlas_page_0.png"),
    ("source", "GLB"), ("cell", "cell"),
])
def test_invalid_animated_export(animated_exports, tmp_path, failure, diagnostic):
    import shutil

    directory = tmp_path / "slime"
    if failure == "cell":
        args = ("--assets", "slime", "--out-root", tmp_path, "--max-page-size", "8",
                "--skip-review", "--skip-fps-compare")
    else:
        shutil.copytree(animated_exports / "slime", directory)
        manifest_path = directory / "manifest.json"
        if failure == "json":
            manifest_path.write_text("{", encoding="utf-8")
        elif failure == "missing":
            (directory / "atlas_page_0.png").unlink()
        elif failure == "truncated":
            (directory / "atlas_page_0.png").write_bytes(b"\x89PNG\r\n")
        else:
            manifest = load_json(manifest_path)
            manifest["source_glb_sha256"] = "0" * 64
            manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
        args = ("--validate", directory)
    result = run(sys.executable, ANIM_EXPORTER, *args, check=False)
    assert result.returncode != 0 and diagnostic in result.stderr
    assert "Traceback" not in result.stderr


def inspect_clips(model, directory):
    inspect = directory / "clips.json"
    run(BAKER, "--inspect-clips", "--model", model, "--out", inspect)
    return {entry["name"]: entry for entry in load_json(inspect)["clips"]}


@pytest.mark.parametrize("asset,clip", [("swordswoman", "IaiSlash"),
                                        ("spearman", "SpearThrust"), ("slime", "Hop")])
def test_inspect_and_bake_trajectory(tmp_path, asset, clip):
    model = ROOT / f"outputs/{asset}/glb/{asset}.glb"
    clips = inspect_clips(model, tmp_path)
    raw = model.read_bytes()
    gltf = json.loads(raw[20:20 + struct.unpack_from("<I", raw, 12)[0]])
    assert list(clips) == [animation["name"] for animation in gltf["animations"]]
    for animation in gltf["animations"]:
        metadata = clips[animation["name"]]
        inputs = [gltf["accessors"][sampler["input"]] for sampler in animation["samplers"]]
        assert metadata["glb_duration_sec"] == max(a["max"][0] for a in inputs) - min(a["min"][0] for a in inputs)
        assert metadata["loop"] == animation["extras"]["loop"]
    info = clips[clip]
    if clip == "IaiSlash":
        weapon = info["varying_bone_scale"]["Weapon_R"]
        assert weapon["min"] == pytest.approx([.001] * 3)
        assert weapon["max"] == pytest.approx([1] * 3)
    duration = info["glb_duration_sec"]
    times = [duration * i / 12 for i in range(12)] + [duration]
    out = tmp_path / "frames"
    spec = tmp_path / "spec.json"
    spec.write_text(json.dumps({"model": str(model), "yaws": list(range(0, 360, 45)),
                                "auto_canvas": True, "margin_px": 4,
                                "clips": [{"name": clip, "times": times, "out_dir": str(out)}]}),
                    encoding="utf-8")
    run(BAKER, "--batch-spec", spec)
    result = load_json(tmp_path / "batch_result.json")
    assert len(result["frames"]) == len(times) * 8
    assert result["root_motion"] == [info]
    for direction in result["directions"]:
        np.testing.assert_allclose(direction["origin_xy"], result["pivot_xy"], atol=1e-5)
        light_in_camera = np.array([direction[axis] for axis in ("right", "up", "forward")])
        initial = result["directions"][0]
        initial_basis = np.array([initial[axis] for axis in ("right", "up", "forward")])
        np.testing.assert_allclose(light_in_camera @ direction["effective_light_dir"],
                                   initial_basis @ result["base_light_dir"], atol=1e-6)
    silhouettes = set()
    extended_spear = False
    for frame in result["frames"]:
        assert frame["time_sec"] == times[frame["frame_index"]]
        rgba = pixels(tmp_path / frame["path"])
        assert rgba.shape[:2] == (result["logical_height"], result["logical_width"])
        alpha = rgba[..., 3]
        assert alpha.any() and set(alpha.flat) == {0, 255}
        assert not rgba[alpha == 0].any()
        assert not alpha[:4].any() and not alpha[-4:].any()
        assert not alpha[:, :4].any() and not alpha[:, -4:].any()
        if frame["yaw"] == 90:
            silhouettes.add(alpha.tobytes())
            if clip == "SpearThrust":
                # 長い槍の先端で GPU 描画と CPU の投影範囲が一致する。
                occupied_cols = np.nonzero(alpha)[1]
                if frame["projected_cols"][1] - frame["projected_cols"][0] > 60:
                    extended_spear = True
                    assert abs(occupied_cols.min() - frame["projected_cols"][0]) <= 2
    assert len(silhouettes) > 2
    if clip == "SpearThrust":
        assert extended_spear
    if clip == "Hop":
        assert max(frame["world_min_y_m"] for frame in result["frames"]) > 0


@pytest.mark.parametrize("clip", ["Idle", "IaiSlash"])
def test_integer_pose_matches_phase_one(tmp_path, clip):
    model = ROOT / "outputs/swordswoman/glb/swordswoman.glb"
    info = inspect_clips(model, tmp_path)[clip]
    config = load_json(ROOT / "configs/swordswoman_animations.json")
    last = info["raylib_frame_count"] - 1
    duration = info["glb_duration_sec"]
    frame = 0 if clip == "Idle" else round(config["clips"][clip]["peak"] / config["fps"] / duration * last)
    options = ("--model", model, "--clip", clip, "--yaws", "0,45,90,135,180,225,270,315",
               "--width", "160", "--height", "150", "--pivot", "80,115")
    run(BAKER, *options, "--exact-skinning", "--frame", frame, "--out", tmp_path / "integer")
    run(BAKER, *options, "--time", duration * frame / last, "--out", tmp_path / "continuous")
    references = list((tmp_path / "integer").glob("*.png"))
    assert len(references) == 8
    for expected in references:
        assert np.array_equal(pixels(expected), pixels(tmp_path / "continuous" / expected.name))


def test_explicit_canvas_renders_both_passes_at_fractional_time(tmp_path):
    model = ROOT / "outputs/slime/glb/slime.glb"
    hop = inspect_clips(model, tmp_path)["Hop"]
    step = hop["glb_duration_sec"] / (hop["raylib_frame_count"] - 1)
    path = tmp_path / "spec.json"
    times = [step * frame for frame in (29, 29.5, 30)]
    path.write_text(json.dumps({"model": str(model), "mode": "all", "light_space": "world",
                                "width": 90, "height": 100, "pivot_xy": [45, 80], "supersample": 4,
                                "yaws": [90], "clips": [{"name": "Hop", "times": times,
                                                       "out_dir": "日本語"}]}), encoding="utf-8")
    run(BAKER, "--batch-spec", path)
    result = load_json(tmp_path / "batch_result.json")
    assert result["pivot_xy"] == [45, 80]
    assert result["directions"][0]["effective_light_dir"] == result["base_light_dir"]
    images = []
    for frame in result["frames"]:
        cel, unlit = (pixels(tmp_path / frame["renders"][style]) for style in ("cel", "unlit"))
        assert frame["path"] == frame["renders"]["cel"]
        assert cel.shape == unlit.shape == (400, 360, 4)
        assert np.array_equal(cel[..., 3], unlit[..., 3])
        assert not np.array_equal(cel[..., :3], unlit[..., :3])
        images.append(cel)
    assert len({image.tobytes() for image in images}) == len(times)


@pytest.mark.parametrize("failure,diagnostic", [
    ("model", "GLB"), ("name", "Invalid clip"), ("times", "Time outside"), ("json", "Invalid JSON")
])
def test_invalid_batch_fails_before_writing(tmp_path, failure, diagnostic):
    clip = {"name": "Hop", "times": [0.0], "out_dir": "frames"}
    spec = {"model": str(ROOT / "outputs/slime/glb/slime.glb"),
            "yaws": [0], "auto_canvas": True, "clips": [clip]}
    if failure == "model":
        spec["model"] = "missing.glb"
    elif failure == "name":
        clip["name"] = "MissingClip"
    elif failure == "times":
        clip["times"].append(1000)
    path = tmp_path / "spec.json"
    path.write_text("[" if failure == "json" else json.dumps(spec), encoding="utf-8")
    result = run(BAKER, "--batch-spec", path, check=False)
    assert result.returncode != 0 and diagnostic in result.stderr
    assert not (tmp_path / "frames").exists() and not (tmp_path / "batch_result.json").exists()
