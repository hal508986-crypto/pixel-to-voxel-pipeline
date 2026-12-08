"""独立パスの画素対応と測定精度を実機で検証する。"""

import json
import struct
import sys

import numpy as np
import pytest
from PIL import Image

from test_sprite_baker_p1 import BAKER, ROOT, load_json, pixels, run, sha, validate
from make_relight_test_fixtures import AXES, SPHERE_CENTER, SPHERE_RADIUS


FIXTURE_DIR = ROOT / "outputs/sprites/_fixtures"


def test_rg8_preserves_every_code(tmp_path):
    q = np.arange(65536, dtype=np.uint16).reshape(256, 256)
    rgba = np.zeros((256, 256, 4), dtype=np.uint8)
    rgba[..., 0] = q >> 8
    rgba[..., 1] = q & 255
    rgba[..., 3] = 255
    path = tmp_path / "all_depth_codes.png"
    Image.fromarray(rgba).save(path)
    result = run(BAKER, "--verify-depth-roundtrip", path).stdout
    assert "65536" in result and sha(rgba.tobytes()) in result


@pytest.fixture(scope="module")
def fixtures():
    run(sys.executable, ROOT / "scripts/make_relight_test_fixtures.py")
    return FIXTURE_DIR


@pytest.mark.parametrize("shape", ["box", "ramp", "sphere", "skinned_stretch"])
def test_fixture_is_valid(fixtures, shape):
    validate(fixtures / f"relight_{shape}.glb")


def png_chunks(path):
    data = path.read_bytes()
    offset = 8
    while offset < len(data):
        length, kind = struct.unpack_from(">I4s", data, offset)
        yield kind
        offset += 12 + length


def check_maps(paths):
    images = {name: pixels(path) for name, path in paths.items()}
    mask = images["albedo"][..., 3]
    assert set(np.unique(mask)) == {0, 255}
    for name, image in images.items():
        np.testing.assert_array_equal(image[..., 3], mask)
        assert not image[mask == 0].any()
        assert np.isfinite(image).all()
        assert (b"sRGB" in png_chunks(paths[name])) == (name in {"albedo", "cel"})
    return images, mask != 0


def test_single_map_contract(tmp_path):
    model = ROOT / "outputs/slime/glb/slime.glb"
    run(BAKER, "--model", model, "--out", tmp_path, "--yaws", "45",
        "--maps", "cel,color,normal,depth", "--depth-near", "3", "--depth-far", "13")
    manifest = load_json(tmp_path / "bake.json")
    assert manifest["source_glb_sha256"] == sha(model.read_bytes())
    assert manifest["depth"]["near"] == 3
    assert manifest["depth"]["far"] == 13
    assert manifest["ao_baked"] == "none" and manifest["ao_map"] == "unused"
    paths = {name: tmp_path / info["path"]
             for name, info in manifest["directions"][0]["renders"].items()}
    assert paths.keys() == {"cel", "albedo", "normal", "depth"}
    check_maps(paths)


def interior(mask):
    core = np.zeros_like(mask)
    core[1:-1, 1:-1] = np.logical_and.reduce([
        mask[y:y + mask.shape[0] - 2, x:x + mask.shape[1] - 2]
        for y in range(3) for x in range(3)
    ])
    return core


def basis(yaw, elevation):
    azimuth, angle = np.radians([yaw, elevation])
    right = np.array([np.cos(azimuth), 0, -np.sin(azimuth)])
    back = np.array([np.sin(azimuth) * np.cos(angle), np.sin(angle),
                     np.cos(azimuth) * np.cos(angle)])
    return np.array([right, np.cross(back, right), back])


def orthographic_rays(manifest, direction, mask):
    camera_basis = basis(direction["yaw"], manifest["elevation"])
    right, up, back = camera_basis
    np.testing.assert_allclose([direction["right"], direction["up"], direction["forward"]],
                               [right, up, -back], atol=1e-6)
    np.testing.assert_allclose(direction["origin_xy"], manifest["pivot_xy"], atol=1e-5)
    y, x = np.indices(mask.shape)
    px, py = manifest["pivot_xy"]
    ppm = manifest["ppm"]
    # 正投影では注視点のオフセットが相殺され、ワールド原点の投影中心がピボットになる。
    origins = (8 * back + (x[..., None] - px) * right / ppm
               - (y[..., None] - py) * up / ppm)
    return origins, -back, camera_basis


def convex_intersection(origins, forward, normals, offsets):
    # n・P <= offset の全半空間に入る最初の時刻が可視面の深度。
    denominator = normals @ forward
    entering = denominator < -1e-12
    distances = np.full((*origins.shape[:-1], len(normals)), -np.inf)
    distances[..., entering] = ((offsets[entering] - origins @ normals[entering].T)
                                 / denominator[entering])
    faces = distances.argmax(axis=-1)
    return distances.max(axis=-1), normals[faces], faces


def unpack_depth(image, depth):
    q = (image[..., 0].astype(np.uint16) << 8) | image[..., 1]
    step = (depth["far"] - depth["near"]) / 65535
    return q, depth["near"] + q * step, step


def normalized(values):
    return values / np.linalg.norm(values, axis=-1, keepdims=True)


@pytest.mark.parametrize("shape,yaws", [
    ("box", list(range(0, 360, 45))),
    ("ramp", [0, 45, 90, 270]),
    ("sphere", [0, 45, 90, 270]),
    ("skinned_stretch", [0, 45, 90, 270]),
])
def test_analytic_depth_and_normal(fixtures, tmp_path, shape, yaws, record_property):
    skinned = shape == "skinned_stretch"
    pose = ("--clip", "Stretch", "--time", "1", "--elevation", "50") if skinned else ()
    run(BAKER, "--model", fixtures / f"relight_{shape}.glb", "--out", tmp_path,
        "--maps", "color,normal,depth", "--width", 256, "--height", 352 if skinned else 320,
        "--ppm", 160 if skinned else 112, "--yaws", ",".join(map(str, yaws)),
        "--pivot", "127.5,271.5", *pose)
    manifest = load_json(tmp_path / "bake.json")
    assert manifest["depth"] == {"near": 4, "far": 12, "encoding": "rg8_uint16_be",
                                 "units": "meters", "projection": "orthographic"}
    angles, depth_errors, sphere_errors = [], [], []
    seen = set()
    for direction in manifest["directions"]:
        paths = {name: tmp_path / info["path"] for name, info in direction["renders"].items()}
        images, mask = check_maps(paths)
        assert not mask[[0, -1]].any() and not mask[:, [0, -1]].any()
        origins, forward, camera_basis = orthographic_rays(manifest, direction, mask)
        core = interior(mask)
        assert core.sum() > 800
        q, decoded, step = unpack_depth(images["depth"], manifest["depth"])
        assert np.all((q[mask] > 0) & (q[mask] < 65535))
        if shape == "sphere":
            offset = origins - SPHERE_CENTER
            axial = offset @ forward
            discriminant = axial**2 - (offset**2).sum(axis=-1) + SPHERE_RADIUS**2
            assert np.all(discriminant[core] > 0)
            exact = -axial - np.sqrt(np.maximum(discriminant, 0))
            hits = origins[core] + decoded[core, None] * forward
            sphere_errors.extend(abs(np.linalg.norm(hits - SPHERE_CENTER, axis=-1) - SPHERE_RADIUS))
            expected = normalized(hits - SPHERE_CENTER)
        else:
            if shape == "box":
                normals, offsets = AXES, np.array([.4, .4, .8, 0, .4, .4])
            else:
                normals = np.array([(0, 1, 1), (-1, 0, 0), (1, 0, 0), (0, 0, -1), (0, -1, 0)])
                offsets = np.array([.4, .4, .4, .4, 0])
                if skinned:
                    # n' = S^-T n の解析値。斜面は (0, 0.5, 2)、背面は z = -0.2。
                    normals = normals / [1, 2, .5]
            exact, face_normals, faces = convex_intersection(origins, forward, normals, offsets)
            covered_faces = {face for face in np.unique(faces[core])
                             if interior(mask & (faces == face)).any()}
            if shape != "box":
                assert 0 in covered_faces
            seen.update(covered_faces)
            expected = normalized(face_normals[core])
        vec = images["normal"][core, :3].astype(float) * (2 / 255) - 1
        lengths = np.linalg.norm(vec, axis=-1)
        assert np.all((.95 <= lengths) & (lengths <= 1.05))
        expected = expected @ camera_basis.T
        # ごく稀な面境界の丸め差は法線集計から外し、深度は全内側画素を測る。
        angle = np.degrees(np.arccos(np.clip(np.sum(normalized(vec) * expected, axis=-1), -1, 1)))
        if shape != "sphere":
            same_face = np.logical_or.reduce([interior(mask & (faces == face)) for face in covered_faces])
            angle = angle[same_face[core]]
        assert angle.size
        angles.extend(angle)
        depth_errors.extend(abs(decoded[core] - exact[core]))
    if shape == "box":
        assert seen == {0, 1, 2, 4, 5}
    assert max(angles) <= 2
    assert max(depth_errors) <= step
    if sphere_errors:
        assert max(sphere_errors) <= step
        record_property("max_radial_error_mm", max(sphere_errors) * 1000)
        print(f"sphere radial error: {max(sphere_errors) * 1000:.6f} mm")
    metrics = {"max_normal_deg": float(max(angles)), "mean_normal_deg": float(np.mean(angles)),
               "max_depth_steps": max(depth_errors) / step, "max_depth_mm": max(depth_errors) * 1000}
    for key, value in metrics.items():
        record_property(key, value)
    print(f"{shape} ({len(angles)} normal samples): {metrics}")


@pytest.mark.parametrize("asset,clips,ao", [
    ("swordswoman", ("Idle", "IaiSlash"), "bakedColor"),
    ("spearman", ("SpearThrust",), "bakedColor"),
    ("slime", ("Hop",), "none"),
])
def test_animated_maps_repeat_across_processes(tmp_path, asset, clips, ao):
    model = ROOT / f"outputs/{asset}/glb/{asset}.glb"
    config = load_json(ROOT / f"configs/{asset}_animations.json")
    hashes = []
    for root in (tmp_path / "first", tmp_path / "repeat"):
        root.mkdir()
        spec = root / "batch.json"
        spec.write_text(json.dumps({
            "model": str(model), "maps": ["albedo", "normal", "depth"],
            "depthNear": 3.5, "depthFar": 12.5, "auto_canvas": True,
            "yaws": list(range(0, 360, 45)),
            "clips": [{"name": name, "times": [config["clips"][name].get("peak", 0) / config["fps"]],
                       "out_dir": name} for name in clips],
        }), encoding="utf-8")
        run(BAKER, "--batch-spec", spec)
        manifest = load_json(root / "batch_result.json")
        assert manifest["source_glb_sha256"] == sha(model.read_bytes())
        assert manifest["ao_baked"] == ao and manifest["ao_map"] == "unused"
        depth = manifest["depth"]
        assert (depth["near"], depth["far"]) == (3.5, 12.5)
        assert len(manifest["frames"]) == 8 * len(clips)
        assert {(frame["clip"], frame["yaw"]) for frame in manifest["frames"]} == {
            (clip, yaw) for clip in clips for yaw in range(0, 360, 45)}
        files = {}
        for frame in manifest["frames"]:
            low, high = frame["vertex_depth_range"]
            assert depth["near"] < low <= high < depth["far"]
            paths = {name: root / path for name, path in frame["renders"].items()}
            assert paths.keys() == {"albedo", "normal", "depth"}
            images, mask = check_maps(paths)
            assert mask.shape == (manifest["logical_height"], manifest["logical_width"])
            lengths = np.linalg.norm(images["normal"][mask, :3] * (2 / 255) - 1, axis=-1)
            assert np.all((.95 <= lengths) & (lengths <= 1.05))
            q, _, _ = unpack_depth(images["depth"], depth)
            assert np.all((q[mask] > 0) & (q[mask] < 65535))
            for name, path in paths.items():
                files[(frame["clip"], frame["yaw"], name)] = sha(path.read_bytes())
        hashes.append(files)
    assert hashes[0] == hashes[1]


@pytest.mark.parametrize("args,diagnostic", [
    (("--depth-near", "10", "--depth-far", "8"), "depthNear"),
    (("--depth-near", "7.99", "--depth-far", "8.01"), "Vertex depth"),
    (("--maps", "color,albedo"), "Duplicate sprite map"),
])
def test_invalid_map_options(fixtures, tmp_path, args, diagnostic):
    maps = () if "--maps" in args else ("--maps", "depth")
    result = run(BAKER, "--model", fixtures / "relight_box.glb", "--out", tmp_path,
                 *maps, *args, check=False)
    assert result.returncode != 0 and diagnostic in result.stderr
