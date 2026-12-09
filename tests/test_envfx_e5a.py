"""樹木の風、静止互換性、バッチ数の回帰テスト。"""

import json
from pathlib import Path
import os
import re
import subprocess
import sys

import numpy as np
from PIL import Image
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from envfx_schema import ROOT, validate_envfx_sidecar
from run_envfx_e0_e1_bench import VIEWERS, run_viewer


def sidecar():
    return dict(schema_version=1, asset_id="tree", material_class="foliage", voxel_density=24,
                parameters=dict(foliage=dict(
                    fixed_edge="ground", fixed_y=0, release_m=0.25, max_angle_deg=5,
                    stiffness=0.25, max_sway_m=0.14, seed=19,
                    crown_pivot=[0, 1, 0], clusters=[[0, 1, 0], [0.4, 1.2, 0]])),
                surface_bindings=[dict(mesh=0, primitive=0, semantic="foliage")],
                anchors=[], events=[])


def test_foliage_schema():
    validate_envfx_sidecar(sidecar())


@pytest.mark.parametrize(("key", "value"), [
    ("fixed_edge", "left"), ("release_m", 0), ("stiffness", 1.1),
    ("max_angle_deg", 25), ("max_sway_m", float("nan")),
    ("clusters", [[0, 1, float("nan")]]), ("unknown", False),
])
def test_foliage_schema_rejects_invalid_parameters(key, value):
    data = sidecar()
    data["parameters"]["foliage"][key] = value
    with pytest.raises(ValueError):
        validate_envfx_sidecar(data)


@pytest.fixture(scope="module")
def assets():
    from build_envfx_foliage_fixtures import build_foliage_fixtures

    return build_foliage_fixtures()


def test_foliage_layout_and_leaf_ids(assets):
    from build_envfx_foliage_fixtures import TREES, variant_path

    path = variant_path(TREES[0])
    data = json.loads(path.with_suffix(".envfx.json").read_text(encoding="utf-8"))
    validate_envfx_sidecar(data, path)
    data["surface_bindings"][0]["primitive"] = 1
    with pytest.raises(ValueError):
        validate_envfx_sidecar(data, path)
    data["surface_bindings"][0]["primitive"] = 0
    data["parameters"]["foliage"]["clusters"] = [[0, 1, 0]]
    with pytest.raises(ValueError):
        validate_envfx_sidecar(data, path)


def test_wind_reference():
    from envfx_foliage import foliage_offset

    params = sidecar()["parameters"]["foliage"]
    for time in np.linspace(0, 9, 19):
        at = lambda point, **kwargs: foliage_offset(point, 0, 1, params, time=time, **kwargs)
        assert np.array_equal(at([0.2, 0, 0], strength=1), [0, 0, 0])
        point = np.array([0.24, 1.8, -0.31])
        offset = at(point, strength=1)
        assert np.linalg.norm(offset) <= params["max_sway_m"]
        assert np.array_equal(offset, at(point, strength=1))
        for yaw in (0, 90, 180, 270):
            angle = np.deg2rad(yaw)
            x, y, z = point
            local = [x * np.cos(angle) - z * np.sin(angle), y,
                     x * np.sin(angle) + z * np.cos(angle)]
            assert np.allclose(offset, at(local, strength=1, yaw=yaw), atol=1e-12)
        assert np.array_equal(at(point, strength=0), [0, 0, 0])
        vertical = at(point, strength=1, direction=(0, 1))
        assert offset[2] == 0 and vertical[0] == 0
        assert np.array_equal(at(point, strength=1, footprint=1.25), [0, 0, 0])
    point = [0, 1.8, 0]
    top_fixed = dict(params, fixed_edge="top", fixed_y=point[1])
    assert np.array_equal(foliage_offset(point, 0, 1, top_fixed, time=1, strength=1), [0, 0, 0])


def tree_mesh(tree):
    from build_envfx_foliage_fixtures import variant_path
    from pygltflib import GLTF2
    from run_phase6_mesh_opt import _read_accessor_np

    path = variant_path(tree)
    glb = GLTF2().load(str(path))
    primitive = glb.meshes[0].primitives[0]
    attrs = primitive.attributes
    position, field, indices = [_read_accessor_np(glb, glb.binary_blob(), index)
                                for index in (attrs.POSITION, attrs.TEXCOORD_1, primitive.indices)]
    params = json.loads(path.with_suffix(".envfx.json").read_text(encoding="utf-8"))["parameters"]["foliage"]
    leaf = field[:, 0].astype(int)
    pivots = np.asarray(params["clusters"])[leaf]
    radius = max(np.linalg.norm(position - pivot, axis=1).max()
                 for pivot in (params["crown_pivot"], pivots))
    return position, leaf, field[:, 1], indices.reshape(-1, 3), params, radius


@pytest.mark.parametrize("tree", ["sakura", "autumn", "pine", "oak"])
def test_rigid_crown_and_leaf_edges(assets, tree):
    from envfx_foliage import foliage_offset

    position, leaf, weight, triangles, params, radius = tree_mesh(tree)
    rng = np.random.default_rng(71)
    crown = position[:, 1] >= params["fixed_y"] + params["release_m"]
    assert crown.sum() > 100
    a, b = triangles[:, [0, 1, 2]].ravel(), triangles[:, [1, 2, 0]].ravel()
    edges = np.unique(np.sort(np.column_stack((a, b)), axis=1), axis=0)
    for quality in (0, 1):
        groups = [np.flatnonzero(crown)] if quality == 0 else [
            np.flatnonzero(crown & (leaf == i) & (weight >= 0.99))
            for i in range(len(params["clusters"]))
        ]
        if quality == 1 and len(params["clusters"]) == 1:
            groups = [np.flatnonzero(crown)]
        groups = [group for group in groups if len(group) >= 20]
        assert groups
        pairs = np.concatenate([rng.choice(group, size=(1024, 2)) for group in groups])
        left, right = pairs.T
        pair_length = np.linalg.norm(position[left] - position[right], axis=1)
        a, b = edges.T
        edge_length = np.linalg.norm(position[a] - position[b], axis=1)
        nonzero = edge_length > 1e-8
        for time in np.linspace(0, 4.5, 19):
            for direction in ((1, 0), (1, 1), (0, 1), (-1, 1)):
                moved = position + foliage_offset(position, leaf, weight, params, strength=1,
                                                   time=time, direction=direction, radius=radius, quality=quality)
                pair_delta = np.linalg.norm(moved[left] - moved[right], axis=1) - pair_length
                assert np.max(np.abs(pair_delta)) < (1e-6 if quality == 0 else 0.003)
                strain = np.linalg.norm(moved[a] - moved[b], axis=1)[nonzero] / edge_length[nonzero] - 1
                assert np.percentile(strain, 95) <= 0.06


def test_actual_mesh_preserves_root_and_culling_radius(assets):
    from build_envfx_foliage_fixtures import TREES
    from envfx_foliage import foliage_offset

    for tree in TREES:
        position, leaf, weight, _, params, radius = tree_mesh(tree)
        height = position[:, 1] - params["fixed_y"]
        near = position[height <= 0][np.argmax(height[height <= 0])].astype(float)
        probes = np.tile(near, (3, 1))
        probes[:, 1] = params["fixed_y"] + np.array([-0.01, 0, 0.035])
        assert np.any(height > 0)
        for quality in (0, 1):
            for yaw in (0, 90):
                for time in np.linspace(0, 4, 9):
                    shift = foliage_offset(position, leaf, weight, params, strength=1,
                                           time=time, yaw=yaw, scale=1.5, radius=radius, quality=quality)
                    displacement = np.linalg.norm(shift, axis=1)
                    assert np.all(displacement[height <= 0] == 0)
                    probe_shift = foliage_offset(probes, np.zeros(3, dtype=int), np.ones(3), params,
                                                 strength=1, time=time, yaw=yaw, scale=1.5,
                                                 radius=radius, quality=quality)
                    assert np.all(probe_shift[:2] == 0)
                    assert 0 < np.linalg.norm(probe_shift[2]) <= 0.005
                    assert 0 < displacement.max() <= 1.5 * params["max_sway_m"]


@pytest.mark.parametrize("strength,enabled", [(1, 0), (0, 1)])
def test_foliage_static_rgb(assets, tmp_path, strength, enabled):
    old, new = [ROOT / "outputs/envfx/scenes" / f"foliage_close_{kind}.scene" for kind in ("legacy", "e5a")]
    images = []
    for idx, scene in enumerate((old, new)):
        output = tmp_path / f"{idx}.png"
        run_viewer(VIEWERS["dgpu"], scene, enabled, "--shadow", "--scene-outline", "--outline-mode", "legacy",
                   "--ortho", "5", "--wind-speed", strength, "--out", output, time=0.75)
        images.append(np.array(Image.open(output).convert("RGB")))
    assert np.array_equal(*images)


@pytest.mark.parametrize("quality", ["low", "medium"])
def test_foliage_batch_counts(assets, tmp_path, quality):
    totals = []
    for count in (1, 100, 900):
        scene = ROOT / "outputs/envfx/scenes" / f"foliage_{count}.scene"
        output = tmp_path / f"{count}.json"
        run_viewer(VIEWERS["dgpu"], scene, True, "--wind-speed", "4",
                   "--envfx-quality", quality,
                   "--ortho", "16", "--envfx-bench", "--bench-mode", "face_cull", "--shadow", "--bench-wind-ab",
                   "--bench-warmup", "2", "--bench-frames", "4", "--bench-json", output)
        report = json.loads(output.read_text(encoding="utf-8"))
        off, on = report["wind_off"], report["wind_on"]
        assert on["envfx_calls"] > 0 and on["shadow_calls"] > 0 and off["envfx_calls"] == 0
        assert on["total_calls"] - off["total_calls"] <= 2
        if count == 900:
            for key in ("main_triangles", "shadow_triangles"):
                assert on[key] <= 1.10 * off[key]
        assert report["wind_off_gpu_ms"]["samples"] == report["wind_on_gpu_ms"]["samples"] == 2
        totals.append((on["envfx_calls"], on["shadow_calls"]))
    assert totals[0] == totals[1] == totals[2]


def test_strong_wind_moves_crown_outline_and_shadow(assets, tmp_path):
    scene = ROOT / "outputs/envfx/scenes/foliage_close_e5a.scene"
    frames = {}
    for shadow in (False, True):
        for time in (0.0, 1.0):
            output = tmp_path / f"{shadow}_{time}.png"
            flags = ("--shadow",) if shadow else ()
            result = run_viewer(VIEWERS["dgpu"], scene, True, "--scene-outline", "--outline-mode", "legacy", *flags,
                                "--ortho", "4.4", "--cam-target", "0.8,0.85,0.95",
                                "--wind-speed", "8", "--out", output, time=time)
            assert b"invalid foliage TEXCOORD_1" not in result.stderr
            frames[shadow, time] = np.array(Image.open(output).convert("RGB"))
    a, b = frames[False, 0.0], frames[False, 1.0]
    outline = lambda frame: np.all(frame == [18, 10, 22], axis=-1)
    assert np.count_nonzero(outline(a) ^ outline(b)) > 100
    shade_a = np.any(a != frames[True, 0.0], axis=-1)
    shade_b = np.any(b != frames[True, 1.0], axis=-1)
    # 木が動いても元の色が変わらない画素から、地面に落ちた影の動きを取り出す。
    stationary = np.all(a == b, axis=-1)
    assert np.count_nonzero(stationary & (shade_a ^ shade_b)) > 100


@pytest.mark.parametrize("quality", ["low", "medium"])
def test_field_has_visible_wind(assets, tmp_path, quality):
    scene = ROOT / "outputs/envfx/scenes/field_30x30_envfx_e5a_outline.scene"
    images = []
    for speed in (0, 4):
        output = tmp_path / f"{speed}.png"
        run_viewer(VIEWERS["dgpu"], scene, True, "--wind-speed", speed, "--ortho", 23,
                   "--envfx-quality", quality, "--shadow", "--scene-outline", "--outline-mode", "legacy", "--out", output, time=0.91)
        with Image.open(output) as image:
            images.append(np.array(image.convert("RGB")))
    assert np.any(images[0] != images[1])


@pytest.mark.parametrize("yaw,pitch", [(35, 30), (20, 20), (50, 45), (90, 12)])
def test_wind_face_cull_matches_full_mesh(assets, tmp_path, yaw, pitch):
    scene = ROOT / "outputs/envfx/scenes/foliage_close_e5a.scene"
    for quality in ("low", "medium"):
        counts = []
        for mode in ("face_cull", "persistent"):
            folder = tmp_path / f"{quality}_{mode}"
            result = run_viewer(VIEWERS["dgpu"], scene, True, "--wind-speed", 8, "--ortho", 4.4,
                                "--cam-target", "0.8,0.85,0.95", "--cam-yaw", yaw, "--cam-pitch", pitch,
                                "--shadow", "--scene-outline", "--outline-mode", "legacy", "--envfx-quality", quality, "--bench-mode", mode,
                                "--capture-seq", 24, "--capture-fps", 6, "--out-dir", folder, time=-1)
            counts.append(int(re.search(rb"submitted_tris=(\d+)/", result.stdout)[1]))
        assert counts[0] < counts[1]
        culled, full = [sorted((tmp_path / f"{quality}_{mode}").glob("frame_*.png"))
                        for mode in ("face_cull", "persistent")]
        assert len(culled) == len(full) == 24
        for a, b in zip(culled, full):
            with Image.open(a) as left, Image.open(b) as right:
                assert np.array_equal(np.asarray(left.convert("RGB")), np.asarray(right.convert("RGB"))), a.name


def test_normal_angle_upper_bound_covers_sampled_wind(tmp_path):
    vswhere = Path(os.environ["ProgramFiles(x86)"]) / "Microsoft Visual Studio/Installer/vswhere.exe"
    install = subprocess.check_output([vswhere, "-latest", "-products", "*", "-requires",
                                       "Microsoft.VisualStudio.Component.VC.Tools.x86.x64",
                                       "-property", "installationPath"], text=True).strip()
    vcvars = Path(install) / "VC/Auxiliary/Build/vcvars64.bat"
    assert vcvars.is_file()
    raylib = ROOT / "external/raylib/raylib-5.5_win64_msvc16/include"
    source = ROOT / "tests/envfx_foliage_bounds.cpp"
    output = tmp_path / "envfx_foliage_bounds.exe"
    build = f'call "{vcvars}" && cl /nologo /utf-8 /std:c++17 /O2 /EHsc /I"{raylib}" '
    build += f'/I"{ROOT / "viewer/src"}" "{source}" /Fe:"{output}"'
    env = dict(os.environ, PATH=f"{vswhere.parent}{os.pathsep}{os.environ['PATH']}")
    result = subprocess.run(f"cmd.exe /d /c {build}", cwd=tmp_path, env=env, capture_output=True)
    assert result.returncode == 0, (result.stdout, result.stderr)
    retained, rejected = map(int, subprocess.check_output([output], text=True).split())
    assert retained >= 240 and rejected > 0
