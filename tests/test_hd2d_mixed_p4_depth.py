"""実機の色・深度を読み戻し、独立描画した各レイヤーと比較する。"""

import hashlib
import json
from collections import deque
from functools import lru_cache
import math
from pathlib import Path
import subprocess
import sys

import numpy as np
from PIL import Image
import pytest


ROOT = Path(__file__).resolve().parents[1]
EXE = ROOT / "viewer/build/hd2d_scene_viewer.exe"
CASES = ("front", "behind", "partial", "elevation", "airborne", "overlap", "vfx")
NEIGHBORS = ((-1, 0), (1, 0), (0, -1), (0, 1))


@pytest.fixture(scope="module")
def diorama(tmp_path_factory):
    folder = tmp_path_factory.mktemp("p4_depth")
    subprocess.run([
        sys.executable, "scripts/build_p4_depth_diorama.py",
        "--out", str(folder), "--specs-only",
    ], cwd=ROOT, check=True)
    return folder


def capture(folder, scene, name, *flags):
    assert EXE.is_file(), "viewer/build_hd2d_scene.ps1 で P4 ビューワーをビルドしてください"
    png = folder / f"{name}.png"
    telemetry = png.with_suffix(".json")
    depth = png.with_suffix(".f32")
    subprocess.run([
        str(EXE), "--scene-spec", str(folder / f"{scene}.json"), "--out", str(png),
        "--telemetry", str(telemetry), "--depth-out", str(depth), *flags,
    ], cwd=ROOT, check=True, capture_output=True, text=True)
    rgba = np.asarray(Image.open(png).convert("RGBA"))
    return rgba, np.fromfile(depth, dtype="<f4").reshape(rgba.shape[:2]), json.loads(telemetry.read_text())


def test_fixed_camera_redraw_and_probe(diorama):
    first, depth, telemetry = capture(diorama, "overlap", "first", "--probe", "128,128")
    second, _, _ = capture(diorama, "overlap", "second")
    assert hashlib.sha256(first.tobytes()).digest() == hashlib.sha256(second.tobytes()).digest()
    assert telemetry["gpu_info"]["renderer"]
    assert telemetry["draw_calls"]["sprites"] == 3
    assert telemetry["probes"][0]["rgba"] == first[128, 128].tolist()
    assert telemetry["probes"][0]["depth"] == pytest.approx(float(depth[128, 128]), abs=1e-8)
    assert np.isfinite(depth).all() and np.any(depth < 1)


def ids(rgba):
    channels = rgba.astype(np.int32)
    return channels[..., 0] + (channels[..., 1] << 8) + (channels[..., 2] << 16)


def without(folder, original, name, field):
    scene = json.loads((folder / f"{original}.json").read_text())
    scene[field] = []
    (folder / f"{name}.json").write_text(json.dumps(scene), encoding="utf-8")
    return scene


@lru_cache(maxsize=20)
def read_atlas(path):
    return np.asarray(Image.open(path).convert("RGBA"))


def outside_pixels(opaque):
    height, width = opaque.shape
    exterior = np.zeros_like(opaque)
    pending = deque()

    def enqueue(x, y):
        if 0 <= x < width and 0 <= y < height and not opaque[y, x] and not exterior[y, x]:
            exterior[y, x] = True
            pending.append((x, y))

    for y in range(height):
        enqueue(0, y)
        enqueue(width - 1, y)
    for x in range(width):
        enqueue(x, 0)
        enqueue(x, height - 1)
    while pending:
        x, y = pending.popleft()
        for dx, dy in NEIGHBORS:
            enqueue(x + dx, y + dy)
    return exterior


def actor_depth(scene, actor):
    """カメラから表面までの距離を入力アトラスから独立に計算する。"""
    manifest_path = ROOT / actor["manifest"]
    atlas = json.loads(manifest_path.read_text())
    yaw = scene["camera_yaw"]
    direction = math.floor((yaw - actor["yaw"]) % 360 / 45 + 0.5) % 8
    clip = next(clip for clip in atlas["clips"] if clip["name"] == actor["clip"])
    frame = min(clip["directions"][direction]["frames"], key=lambda f: abs(f["timestamp_sec"] - actor["time_sec"]))
    rx, ry, width, height = frame["rect"]
    page = frame["page"]

    def crop(channel):
        filename = next(p["path"] for p in atlas["maps"][channel]["pages"] if p["index"] == page)
        return read_atlas(manifest_path.parent / filename)[ry:ry + height, rx:rx + width]

    color, depth = crop("color"), crop("depth").astype(np.float64)
    encoding = atlas["maps"]["depth"]
    near, far = encoding["depth_near"], encoding["depth_far"]
    distance = near + (256 * depth[..., 0] + depth[..., 1]) * (far - near) / 65535
    opaque = color[..., 3] == 255
    distance[~opaque] = np.inf
    candidates = np.pad(distance, 1, constant_values=np.inf)
    neighbors = np.minimum.reduce([candidates[1 + dy:1 + dy + height, 1 + dx:1 + dx + width]
                                   for dx, dy in NEIGHBORS])
    ink = outside_pixels(opaque) & np.isfinite(neighbors)
    distance[ink] = neighbors[ink]

    basis = atlas["camera"]["directions"][direction]
    origin = -np.dot(basis["position"], basis["forward"])
    angle, elevation = map(math.radians, (yaw, scene["camera_elevation"]))
    right = np.array([math.cos(angle), 0, -math.sin(angle)])
    forward = -np.array([math.sin(angle) * math.cos(elevation), math.sin(elevation),
                         math.cos(angle) * math.cos(elevation)])
    up = np.cross(right, forward)
    position = np.subtract(actor["pos"], scene["target"])
    ppm = scene["pixels_per_meter"]
    w, h = scene["width"], scene["height"]
    x, y = (w - 1) / 2 + np.dot(position, right) * ppm, (h - 1) / 2 - np.dot(position, up) * ppm
    assert abs(x - round(x)) < 1e-6 and abs(y - round(y)) < 1e-6
    left, top = round(x) - atlas["pivot_xy"][0], round(y) - atlas["pivot_xy"][1]
    assert scene["pixels_per_meter"] == atlas["ppm"]
    rows, cols = np.indices((h, w))
    indices = (rows - top).clip(0, height - 1), (cols - left).clip(0, width - 1)
    in_cell = (rows >= top) & (rows < top + height) & (cols >= left) & (cols < left + width)
    solid = in_cell & opaque[indices]
    contour = in_cell & ink[indices]
    anchor_distance = 20 + np.dot(position, forward)
    window_depth = (anchor_distance + distance[indices] - origin - 0.1) / 59.9
    return (np.where(solid | contour, window_depth, np.inf), solid, contour,
            in_cell, (x, y), direction, origin)


@pytest.fixture(scope="module", params=CASES)
def layers(request, diorama):
    name = request.param
    scene = json.loads((diorama / f"{name}.json").read_text())
    without(diorama, name, f"{name}_terrain", "actors")
    flags = ("--diagnostic", "--shadow-mode", "none", "--no-vfx")
    terrain, terrain_depth, _ = capture(diorama, f"{name}_terrain", f"{name}_terrain_id", *flags)
    true, true_depth, telemetry = capture(diorama, name, f"{name}_mixed_id", *flags)
    reference, reference_depth, reference_log = capture(diorama, name, f"{name}_direct_id", "--render-mode", "3d", *flags)
    calculated = [actor_depth(scene, actor) for actor in scene["actors"]]
    return name, scene, terrain, terrain_depth, true, true_depth, reference, reference_depth, telemetry, reference_log, calculated


def test_analytical_depth_order_and_3d_alignment(layers, diorama):
    name, scene, terrain, terrain_depth, true, actual_depth, reference, direct_depth, telemetry, reference_log, calculated = layers
    # 16-bit 深度の半量子と深度バッファの丸め以外は、全ピクセルで手前の面が一致する。
    candidates = np.stack([terrain_depth, *(item[0] for item in calculated)])
    labels = np.stack([ids(terrain), *(np.full(terrain_depth.shape, actor["id"]) for actor in scene["actors"])])
    winning_layer = candidates.argmin(axis=0)[None, ...]
    expected = np.take_along_axis(labels, winning_layer, axis=0)[0]
    best, second = np.sort(candidates, axis=0)[:2]
    stable = second - best > 1.6e-6
    errors = np.count_nonzero((ids(true) != expected) & stable)
    print(f"{name}: {stable.sum()} analytical probes, {errors} depth-order errors")
    assert errors == 0
    assert np.max(abs(actual_depth[stable] - best[stable])) < 1.6e-6
    assert np.count_nonzero((winning_layer[0] > 0) & stable) > 90

    # 輪郭は 3D 生描画に含まれない。アトラスのピクセル中心で不透明面だけ比較する。
    common = (true[..., 3] == 255) & (ids(true) < 10) & (ids(true) > 0) & (ids(reference) == ids(true))
    assert common.sum() > 60
    assert np.quantile(abs(actual_depth[common] - direct_depth[common]), 0.98) < 2e-6
    for actor, direct, data in zip(telemetry["actors"], reference_log["actors"], calculated, strict=True):
        assert actor["anchor_screen"] == direct["anchor_screen"] == pytest.approx(data[4], abs=2e-5)
        assert actor["direction"] == direct["direction"] == data[5]
        assert actor["bake_origin_depth"] == pytest.approx(data[6], abs=1e-6)

    if name in ("front", "behind", "partial", "elevation"):
        occluder = (ids(terrain) >= 20) & (ids(terrain) <= 25)
        would_cover = occluder & np.any([item[1] for item in calculated], axis=0)
        if name == "front":
            for prop, actor in ((20, 1), (21, 2)):
                assert np.count_nonzero((ids(terrain) == prop) & (ids(true) == actor)) > 30
        elif name == "behind":
            for prop, item in zip((20, 21), calculated, strict=True):
                assert np.count_nonzero((ids(terrain) == prop) & (ids(true) == prop) & item[1]) > 30
        elif name == "partial":
            assert np.count_nonzero(would_cover & (ids(true) == 22)) > 30
            assert np.count_nonzero((ids(true) == 2) & (np.indices(true.shape[:2])[1] > 176)) > 10
        else:
            assert scene["actors"][0]["pos"][1] == 0.5 and scene["actors"][1]["pos"][1] == 0
            assert np.count_nonzero((ids(terrain) == 25) & (ids(true) == 2)) > 10

    if name == "airborne":
        assert telemetry["actors"][0]["foot_y"] > 0.2
    if name == "overlap":
        flat, _, _ = capture(diorama, name, "overlap_flat_id", "--diagnostic", "--depth-mode", "flat", "--no-vfx")
        intersection = (np.sum([item[1] for item in calculated], axis=0) >= 2) & stable
        assert intersection.sum() > 100
        # 直接 3D 描画には輪郭処理がないため、両方式に存在する不透明面を比較する。
        # 輪郭の前後関係は上のアトラス解析による全ピクセル比較で検証済み。
        ink = intersection & (true[..., 3] == 128)
        comparable = intersection & ~ink
        true_error = np.count_nonzero(comparable & (ids(true) != ids(reference)))
        flat_error = np.count_nonzero(comparable & (ids(flat) != ids(reference)))
        print(f"Overlap: {comparable.sum()} opaque probes, {ink.sum()} ink probes; "
              f"true/3D mismatches: {true_error}, flat/3D mismatches: {flat_error}")
        assert comparable.sum() > 100 and ink.sum() > 0
        assert true_error == 0
        assert flat_error > true_error + 40
    if name == "vfx":
        _, opaque, contour, inside, *_ = calculated[0]
        transparent_margin = inside & ~(opaque | contour) & (ids(terrain) >= 20)
        assert transparent_margin.sum() > 50
        np.testing.assert_array_equal(true[transparent_margin], terrain[transparent_margin])
        np.testing.assert_array_equal(actual_depth[transparent_margin], terrain_depth[transparent_margin])
        assert np.count_nonzero((true[..., 3] == 128) & (ids(true) == 1)) > 50


def luma(rgba):
    return rgba[..., :3] @ np.array([0.2126, 0.7152, 0.0722])


def test_contact_proxy_and_terrain_shadow_receiving(diorama):
    # 木・壁の影を残したままキャラクターの影だけを切り替える。
    modes = {mode: capture(diorama, "airborne", f"hop_{mode}", "--shadow-mode", mode)
             for mode in ("none", "contact", "proxy", "both")}
    no_shadow, no_depth, no_log = modes["none"]
    base = luma(no_shadow)
    _, _, label_log = capture(diorama, "airborne", "hop_id", "--diagnostic", "--shadow-mode", "none")
    anchor = label_log["actors"][0]["anchor_screen"]
    row, col = np.indices(base.shape)
    beneath = (abs(row - anchor[1]) < 12) & (abs(col - anchor[0]) < 12)
    for mode, pass_name in (("contact", "contact"), ("proxy", "shadow"), ("both", "contact")):
        color, depth, log = modes[mode]
        np.testing.assert_array_equal(depth, no_depth)
        assert log["draw_calls"][pass_name] > (no_log["draw_calls"][pass_name])
        assert np.count_nonzero(beneath & (base - luma(color) > 5)) > 10
    contact = luma(modes["contact"][0])
    proxy = luma(modes["proxy"][0])
    both = luma(modes["both"][0])
    assert np.count_nonzero(beneath & (contact > both + 2)) > 5
    assert np.count_nonzero(beneath & (proxy > both + 2)) > 5

    grounded = json.loads((diorama / "airborne.json").read_text())
    grounded["actors"][0].update(clip="Idle", time_sec=0)
    (diorama / "grounded.json").write_text(json.dumps(grounded), encoding="utf-8")
    idle, _, _ = capture(diorama, "grounded", "idle_without_contact", "--shadow-mode", "none")
    idle_contact, _, _ = capture(diorama, "grounded", "idle_with_contact", "--shadow-mode", "contact")
    idle_id, _, _ = capture(diorama, "grounded", "idle_contact_id", "--diagnostic", "--shadow-mode", "none")
    hop_id, _, _ = capture(diorama, "airborne", "hop_contact_id", "--diagnostic", "--shadow-mode", "none")
    ground_pixels = (ids(idle_id) >= 100) & (ids(hop_id) >= 100)
    grounded_shadow = (luma(idle) - luma(idle_contact))[ground_pixels]
    airborne_shadow = (base - contact)[ground_pixels]
    assert np.count_nonzero(grounded_shadow > 3) > np.count_nonzero(airborne_shadow > 3)
    assert grounded_shadow.max() > airborne_shadow.max()

    with_receiving, shadow_depth, _ = capture(diorama, "behind", "receives", "--shadow-mode", "none")
    no_receiving, unshadowed_depth, _ = capture(diorama, "behind", "unshadowed", "--shadow-mode", "none", "--no-receive-shadow")
    labels, _, _ = capture(diorama, "behind", "receives_id", "--diagnostic", "--shadow-mode", "none")
    np.testing.assert_array_equal(shadow_depth, unshadowed_depth)
    clean_opaque = ((ids(labels) == 1) | (ids(labels) == 2)) & (labels[..., 3] == 255)
    assert np.count_nonzero(clean_opaque & (luma(no_receiving) - luma(with_receiving) > 6)) > 20


@pytest.mark.parametrize("render_mode", ("sprite", "3d"))
def test_vfx_ring_depth_test_without_depth_write(diorama, render_mode):
    spec = json.loads((diorama / "vfx.json").read_text())
    ring = spec["rings"][0]
    flags = ("--render-mode", render_mode, "--shadow-mode", "none")
    with_vfx, vfx_depth, log = capture(diorama, "vfx", f"ring_{render_mode}", *flags)
    without_vfx, opaque_depth, _ = capture(diorama, "vfx", f"no_ring_{render_mode}", *flags, "--no-vfx")
    labeled, _, _ = capture(diorama, "vfx", f"ring_id_{render_mode}", *flags, "--no-vfx", "--diagnostic")
    np.testing.assert_array_equal(vfx_depth, opaque_depth)
    assert log["draw_calls"]["vfx"] == 1

    row, col = np.indices(vfx_depth.shape)
    focus = spec["target"]
    ppm = spec["pixels_per_meter"]
    sin_e, cos_e = 0.5, math.sqrt(3) / 2
    x = (col - (spec["width"] - 1) / 2) / ppm + focus[0]
    up = ((spec["height"] - 1) / 2 - row) / ppm
    z = (cos_e * (ring["pos"][1] - focus[1]) - up) / sin_e + focus[2]
    radius = np.hypot(x - ring["pos"][0], z - ring["pos"][2]) / ring["radius"]
    evaluated = abs(radius - 0.84) < 0.038
    ring_depth = (20 - sin_e * (ring["pos"][1] - focus[1]) - cos_e * (z - focus[2]) - 0.1) / 59.9
    changed = np.any(with_vfx != without_vfx, axis=-1)
    for identifier in (1, 20):
        covered = evaluated & (ids(labeled) == identifier) & (labeled[..., 3] == 255)
        front = covered & (ring_depth < opaque_depth - 2e-6)
        back = covered & (ring_depth > opaque_depth + 2e-6)
        print(f"{render_mode}, ring versus {identifier}: {front.sum()} front, {back.sum()} behind")
        assert front.sum() >= 3 and back.sum() >= 3
        assert changed[front].all() and not changed[back].any()


def test_rotated_camera_uses_relative_yaw(diorama):
    spec = json.loads((diorama / "overlap.json").read_text())
    cosine = math.sqrt(0.5)

    def rotate(pos):
        x, y, z = pos
        return [(x + z) * cosine, y, (z - x) * cosine]

    spec["camera_yaw"] = 45
    spec["target"] = rotate(spec["target"])
    spec["instances"] = []
    for actor in spec["actors"]:
        actor["pos"] = rotate(actor["pos"])
        actor["yaw"] += 45
    (diorama / "rotated.json").write_text(json.dumps(spec), encoding="utf-8")
    flags = ("--diagnostic", "--shadow-mode", "none")
    sprite, _, metadata = capture(diorama, "rotated", "rotated_sprite", *flags)
    direct, _, _ = capture(diorama, "rotated", "rotated_3d", *flags, "--render-mode", "3d")
    compare = sprite[..., 3] == 255
    assert compare.sum() > 1000
    assert np.count_nonzero(compare & (ids(sprite) != ids(direct))) < 6
    assert [entry["direction"] for entry in metadata["actors"]] == [0, 6, 0]
    for log, actor in zip(metadata["actors"], spec["actors"], strict=True):
        # 45° の基底は float32 の行列積でも 1 万分の 1 ピクセル以内に収まる。
        assert log["anchor_screen"] == pytest.approx(actor_depth(spec, actor)[4], abs=1e-4)


def test_missing_atlas_channel_is_an_input_error(diorama):
    scene = json.loads((diorama / "overlap.json").read_text())
    scene["actors"] = scene["actors"][:1]
    manifest = json.loads((ROOT / scene["actors"][0]["manifest"]).read_text())
    del manifest["maps"]["normal"]
    path = diorama / "missing_normal_manifest.json"
    path.write_text(json.dumps(manifest), encoding="utf-8")
    scene["actors"][0]["manifest"] = path.as_posix()
    broken = diorama / "missing_normal_scene.json"
    broken.write_text(json.dumps(scene), encoding="utf-8")
    result = subprocess.run([str(EXE), "--scene-spec", str(broken), "--out", str(broken.with_suffix(".png"))],
                            cwd=ROOT, capture_output=True, text=True)
    assert result.returncode != 0
    assert "Missing or invalid JSON field: normal" in result.stderr
