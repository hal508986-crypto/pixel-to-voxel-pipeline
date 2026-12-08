"""水面 sidecar、描画互換性、タイル接続の回帰テスト。"""

import json
from pathlib import Path
import shutil
import sys

import numpy as np
from PIL import Image
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from envfx_schema import validate_envfx_sidecar
from run_envfx_e0_e1_bench import VIEWERS, run_viewer
from run_envfx_e4_bench import EDGE_VECTORS, INFLOWS, ORTHO, rotate


RIVER_SHAPES = tuple(INFLOWS)


def sidecar(parameters=None):
    return {
        "schema_version": 1, "asset_id": "river", "material_class": "water",
        "voxel_density": 24,
        "parameters": {"water_shape": "river_straight", **(parameters or {})},
        "surface_bindings": [
            {"mesh": 0, "primitive": 0, "semantic": "solid_bank"},
            {"mesh": 0, "primitive": 1, "semantic": "water_surface"},
        ],
        "anchors": [], "events": [],
    }


def test_water_schema_accepts_signed_flow():
    validate_envfx_sidecar(sidecar({"flow_sign": -1, "flow_speed_mps": 0.15,
                                  "wave_amp_m": 0, "shore_foam_width_m": 0.08}))


@pytest.mark.parametrize("key,value", [
    ("flow_sign", 0), ("flow_sign", 0.5), ("flow_speed_mps", -0.01),
    ("flow_speed_mps", 2.01), ("flow_speed_mps", float("inf")),
    ("shore_foam_width_m", float("nan")), ("shore_foam_width_m", 0.26),
    ("wave_amp_m", 0.01), ("water_shape", "ocean"), ("unknown", 0),
])
def test_water_schema_rejects_invalid_parameters(key, value):
    with pytest.raises(ValueError):
        validate_envfx_sidecar(sidecar({key: value}))


@pytest.mark.parametrize("semantic", ["unknown", "solid_rock", "magma_surface", "waterfall_surface"])
def test_water_rejects_foreign_semantics(semantic):
    data = sidecar()
    data["surface_bindings"].append({"mesh": 0, "primitive": 2, "semantic": semantic})
    with pytest.raises(ValueError):
        validate_envfx_sidecar(data)


def test_river_fixture_uses_canonical_unrotated_edge_masks():
    from build_envfx_water_fixtures import RIVER_EDGES
    from envfx_schema import ROOT

    canonical = json.loads((ROOT / "configs/srpg_tile_schema.json").read_text(encoding="utf-8"))
    for shape in RIVER_SHAPES[:-1]:
        assert tuple(canonical["river_edge_contract"]["canonical_shapes"][shape]["open_edges"]) == RIVER_EDGES[shape]


@pytest.mark.parametrize("shape", [
    "river_straight", "river_corner", "river_t_junction", "river_cross", "river_end",
    "river_waterfall", "lake_water_deep", "lake_water_shore_straight", "lake_water_shore_inner",
])
def test_water_fixture_contract(shape, water_assets):
    from envfx_schema import read_glb_json
    from build_envfx_water_fixtures import asset_path

    path = asset_path(water_assets[0], shape)
    report = water_assets[1][shape]
    assert (report["khronos_errors"], report["khronos_warnings"], report["normals_valid"]) == (0, 0, True)
    assert report["bbox"][0] == [-0.5, -0.5, -0.5]
    top = 0.5 if shape == "river_waterfall" else -1/6 if shape == "lake_water_deep" else 0
    assert report["bbox"][1] == pytest.approx([0.5, top, 0.5])
    glb = read_glb_json(path)
    for primitive in glb["meshes"][0]["primitives"]:
        assert "COLOR_0" not in primitive["attributes"]
        assert glb["accessors"][primitive["indices"]]["componentType"] == 5123
    if shape == "river_waterfall":
        curtain = glb["meshes"][0]["primitives"][2]
        bounds = glb["accessors"][curtain["attributes"]["POSITION"]]
        assert bounds["max"][1] - bounds["min"][1] == 0.5
        assert bounds["min"] == pytest.approx([-0.25, -0.125, -1/24])
        # 旧滝の泡の凹凸は 2 ボクセル分。幅と落差は従来の接続仕様を維持する。
        assert bounds["max"] == pytest.approx([0.25, 0.375, 1/24])
    data = json.loads(path.with_suffix(".envfx.json").read_text(encoding="utf-8"))
    validate_envfx_sidecar(data, path)
    data["surface_bindings"][0]["primitive"] = 99
    with pytest.raises(ValueError, match="primitive"):
        validate_envfx_sidecar(data, path)


@pytest.fixture(scope="module")
def water_assets(tmp_path_factory):
    from build_envfx_water_fixtures import build_water_fixtures

    root = tmp_path_factory.mktemp("water")
    return root, build_water_fixtures(root)


def capture_water(tmp_path, rows, name, time=1.25, quality="medium", enabled=True, target="0,-0.125,-0.5"):
    scene = tmp_path / f"{name}.scene"
    scene.write_text("".join(f"{row}\n" for row in rows), encoding="utf-8")
    shot = tmp_path / f"{name}.png"
    run_viewer(VIEWERS["igpu"], scene, enabled, "--ortho", 2.5, "--cam-pitch", 90,
               "--cam-yaw", 0, "--cam-target", target, "--envfx-quality", quality,
               "--out", shot, time=time)
    with Image.open(shot) as image:
        return np.asarray(image.convert("RGB"))


def test_water_viewer_uses_flow_sign_with_shared_glb(tmp_path, water_assets):
    from build_envfx_water_fixtures import asset_path

    asset = asset_path(water_assets[0], "river_corner")
    row = f"{asset.as_posix()} 0 0 0 0 1 0 0 0"
    reverse = f"{row} envfx={asset.stem}_reverse"
    forward = capture_water(tmp_path, [row], "forward")
    back = capture_water(tmp_path, [reverse], "reverse")
    later = capture_water(tmp_path, [row], "later", time=2)
    assert np.count_nonzero(np.any(forward != back, axis=2)) > 1000
    assert np.count_nonzero(np.any(forward != later, axis=2)) > 1000
    assert np.array_equal(capture_water(tmp_path, [row], "off", enabled=False),
                          capture_water(tmp_path, [reverse], "reverse_off", enabled=False))


@pytest.mark.parametrize("shape", RIVER_SHAPES)
@pytest.mark.parametrize("turns", range(4))
def test_river_cross_section_at_every_rotated_edge(shape, turns, water_assets):
    from build_envfx_water_fixtures import RIVER_EDGES, asset_path
    from run_phase6_mesh_opt import _read_accessor_np
    import pygltflib

    path = asset_path(water_assets[0], shape)
    glb = pygltflib.GLTF2().load(str(path))
    primitive = glb.meshes[0].primitives[1]
    points = _read_accessor_np(glb, glb.binary_blob(), primitive.attributes.POSITION)
    indices = _read_accessor_np(glb, glb.binary_blob(), primitive.indices).reshape(-1, 3)
    rotated = np.array([[*rotate((x, z), turns), y] for x, y, z in points])
    original_edges = {rotate(EDGE_VECTORS[edge], turns): edge for edge in RIVER_EDGES[shape]}
    for edge in EDGE_VECTORS.values():
        tangent = rotate(edge, 1)
        along = rotated[:, :2] @ edge
        across = rotated[:, :2] @ tangent
        spans = []
        for tri in indices:
            at_edge = tri[along[tri] == 0.5]
            if len(at_edge) == 2:
                spans.append(sorted(across[at_edge]))
                height = 0.375 if shape == "river_waterfall" and original_edges[edge] == "N" else -0.125
                assert rotated[at_edge, 2].tolist() == [height, height]
        if edge not in original_edges:
            assert not spans
        else:
            covered = [any(lo < (i+0.5)/24 < hi for lo, hi in spans) for i in range(-12, 12)]
            assert covered == [False]*6 + [True]*12 + [False]*6


@pytest.mark.parametrize("shape,edge", [
    ("river_straight", "N"), ("river_straight", "S"),
    ("river_corner", "N"), ("river_corner", "E"),
    ("river_t_junction", "N"), ("river_t_junction", "E"), ("river_t_junction", "W"),
    ("river_cross", "N"), ("river_cross", "E"), ("river_cross", "S"), ("river_cross", "W"),
    ("river_end", "S"), ("river_waterfall", "N"), ("river_waterfall", "S"),
])
@pytest.mark.parametrize("turns", range(4))
def test_river_flow_and_foam_match_neighbor_pixels(tmp_path, water_assets, shape, edge, turns):
    from build_envfx_water_fixtures import REVERSIBLE, asset_path

    x, z = -3, -3
    reverse = shape in REVERSIBLE and turns % 2 == 1
    dx, dz = rotate(EDGE_VECTORS[edge], turns)
    height = 0.5 if shape == "river_waterfall" and edge == "N" else 0
    asset = asset_path(water_assets[0], shape)
    straight = asset_path(water_assets[0], "river_straight")
    upstream = (edge in INFLOWS[shape]) != reverse
    heading = (-dx, -dz) if upstream else (dx, dz)
    ref_turn = int(dx != 0)
    ref_reverse = heading != rotate((0, 1), ref_turn)

    def row(path, px, pz, y, turn, rev):
        alias = f" envfx={path.stem}_reverse" if rev else ""
        return f"{path.as_posix()} {px} {y} {pz} {turn*90} 1 0 0 0{alias}"

    downstream = row(straight, x+dx, z+dz, height, ref_turn, ref_reverse)
    target = f"{x+dx/2},{height-0.125},{z+dz/2}"
    actual = capture_water(tmp_path, [row(asset, x, z, 0, turns, reverse), downstream],
                           "connected", target=target)
    ref = capture_water(tmp_path, [row(straight, x, z, height, ref_turn, ref_reverse), downstream],
                        "reference", target=target)
    cy, cx = np.array(ref.shape[:2]) // 2
    # 共有辺を中心に 6×142 px。岸に隣接する水のボクセルまで比較する。
    area = np.s_[cy-3:cy+3, cx-71:cx+71] if dz else np.s_[cy-71:cy+71, cx-3:cx+3]
    assert np.array_equal(actual[area], ref[area])


def test_water_time_period_and_low_quality(tmp_path, water_assets):
    from build_envfx_water_fixtures import asset_path

    asset = asset_path(water_assets[0], "lake_water_deep")
    rows = [f"{asset.as_posix()} 0 0 0 0 1 0"]
    options = {"target": "0,-0.1666667,0"}
    period = 0.5 / float(np.float32(0.04))
    a = capture_water(tmp_path, rows, "before", time=0.75, **options)
    b = capture_water(tmp_path, rows, "after_period", time=0.75 + 80_000_000 * period, **options)
    assert np.array_equal(a, b)
    before = capture_water(tmp_path, rows, "before_loop", time=period-0.00001, **options)
    after = capture_water(tmp_path, rows, "after_loop", time=period+0.00001, **options)
    assert np.count_nonzero(np.any(before != after, axis=2)) < 10
    low = capture_water(tmp_path, rows, "low", time=1, quality="low", **options)
    low_later = capture_water(tmp_path, rows, "low_later", time=4, quality="low", **options)
    assert np.array_equal(low, low_later)


def test_lake_negative_coordinates_and_rotated_tile_seams(tmp_path, water_assets):
    from build_envfx_water_fixtures import asset_path

    asset = asset_path(water_assets[0], "lake_water_deep").as_posix()
    rows = [f"{asset} {x} 0 {z} {90*(2*(x+1)+z+1)} 1 0" for x in (-1, 0) for z in (-1, 0)]
    ref = [f"{asset} -0.5 0.16666667 -0.5 0 2 0"]
    options = {"target": "-0.5,-0.1666667,-0.5"}
    assert np.array_equal(capture_water(tmp_path, rows, "tiles", **options),
                          capture_water(tmp_path, ref, "single", **options))


def test_connection_scene_lake_shore_edges_match(tmp_path):
    from build_envfx_water_fixtures import water_columns
    from run_envfx_e4_bench import build_scenes

    scene = build_scenes(tmp_path)["water_connections"]
    tiles = {}
    for line in scene.read_text(encoding="utf-8").splitlines():
        path, x, _, z, yaw, *_ = line.split()
        shape = Path(path).stem.removeprefix("envfx_")
        if shape.startswith("lake_"):
            tiles[int(x), int(z)] = np.rot90(water_columns(shape), -int(yaw)//90)
    assert len(tiles) >= 4
    for (x, z), tile in tiles.items():
        if (x+1, z) in tiles:
            assert np.array_equal(tile[-1, :], tiles[x+1, z][0, :])
        if (x, z+1) in tiles:
            assert np.array_equal(tile[:, -1], tiles[x, z+1][:, 0])


def test_water_bench_scene_counts(tmp_path):
    from run_envfx_e4_bench import build_scenes

    scenes = build_scenes(tmp_path)
    for count in ORTHO:
        rows = scenes[f"water_{count}"].read_text(encoding="utf-8").splitlines()
        assert len(rows) == count
        assert len({tuple(row.split()[1:4]) for row in rows}) == count


def test_lake_inner_and_straight_shore_match_neighbor_pixels(tmp_path, water_assets):
    from build_envfx_water_fixtures import asset_path

    shore = asset_path(water_assets[0], "lake_water_shore_straight").as_posix()
    inner = asset_path(water_assets[0], "lake_water_shore_inner").as_posix()
    common = f"{shore} -3 0 -3 0 1 0"
    options = {"target": "-2.5,-0.1666667,-3"}
    straight = [common, f"{shore} -2 0 -3 0 1 0"]
    corner = [common, f"{inner} -2 0 -3 270 1 0"]
    ref = capture_water(tmp_path, straight, "shore", **options)
    actual = capture_water(tmp_path, corner, "inner", **options)
    cy, cx = np.array(ref.shape[:2]) // 2
    area = np.s_[cy-135:cy+135, cx-3:cx+3]
    ref_off = capture_water(tmp_path, straight, "shore_off", enabled=False, **options)[area]
    actual_off = capture_water(tmp_path, corner, "inner_off", enabled=False, **options)[area]
    # 静的パレットでは水だけが B > G。旧湖岸の草の張り出しと陰影は個別に保持する。
    ref_water = ref_off[:, :, 2] > ref_off[:, :, 1]
    actual_water = actual_off[:, :, 2] > actual_off[:, :, 1]
    shared_water = ref_water & actual_water
    assert np.count_nonzero(shared_water) >= 750
    assert np.array_equal(ref[area][shared_water], actual[area][shared_water])
    assert np.array_equal(ref[area][~ref_water], ref_off[~ref_water])
    assert np.array_equal(actual[area][~actual_water], actual_off[~actual_water])


@pytest.mark.parametrize("shape", ["river_t_junction", "river_cross"])
def test_junction_slows_at_center_while_open_edges_move(tmp_path, water_assets, shape):
    from build_envfx_water_fixtures import asset_path

    asset = asset_path(water_assets[0], shape).as_posix()
    rows = [f"{asset} 0 0 0 0 1 0"]
    a = capture_water(tmp_path, rows, "a", time=0.4, target="0,-0.125,0")
    b = capture_water(tmp_path, rows, "b", time=1.7, target="0,-0.125,0")
    cy, cx = np.array(a.shape[:2]) // 2
    assert np.array_equal(a[cy-8:cy+8, cx-8:cx+8], b[cy-8:cy+8, cx-8:cx+8])
    # この俯瞰カメラでは北の開口が画面下側に投影される。
    assert np.count_nonzero(np.any(a[cy+118:cy+140, cx-56:cx+56] !=
                                   b[cy+118:cy+140, cx-56:cx+56], axis=2)) > 100


def test_water_absolute_clock_and_seed(tmp_path, water_assets):
    from build_envfx_water_fixtures import asset_path

    asset = asset_path(water_assets[0], "river_straight")
    scene = tmp_path / "clock.scene"
    scene.write_text(f"{asset.as_posix()} -2 0 -2 0 1 0\n", encoding="utf-8")
    frames = []
    for fps, seed, start, frame in ((4, 123, 0.75, 3), (10, 987, 0.95, 4)):
        dst = tmp_path / str(seed)
        run_viewer(VIEWERS["igpu"], scene, True, "--ortho", 2, "--envfx-seed", seed,
                   "--capture-seq", frame, "--capture-fps", fps, "--capture-start", start, "--out-dir", dst)
        frames.append((dst / f"frame_{frame-1:06d}.png").read_bytes())
    # 両シーケンスは別の刻みで 1.25 秒に到達する。水面は粒子の seed に依存しない。
    assert frames[0] == frames[1]
    direct = tmp_path / "one.png"
    run_viewer(VIEWERS["igpu"], scene, True, "--ortho", 2, "--out", direct, time=1.25)
    assert frames[0] == direct.read_bytes()


def test_water_native_loader_static_fallback(tmp_path, water_assets):
    from build_envfx_water_fixtures import asset_path

    asset = tmp_path / "fallback.glb"
    shutil.copyfile(asset_path(water_assets[0], "river_straight"), asset)
    rows = [f"{asset.as_posix()} 0 0 0 0 1 0"]
    off = capture_water(tmp_path, rows, "off", enabled=False)
    assert np.array_equal(capture_water(tmp_path, rows, "absent"), off)
    adjacent = asset.with_suffix(".envfx.json")
    for name, data in (
        ("nan", sidecar({"flow_speed_mps": float("nan")})),
        ("overflow", sidecar({"flow_speed_mps": float("inf")})),
        ("sign", sidecar({"flow_sign": 0})),
        ("unknown", sidecar({"water_shape": "unknown"})),
        ("semantic", sidecar() | {"surface_bindings": [{"semantic": "unknown", "mesh": 0, "primitive": 0}]}),
        ("primitive", sidecar() | {"surface_bindings": [{"semantic": "water_surface", "mesh": 0, "primitive": 99}]}),
    ):
        adjacent.write_text(json.dumps(data), encoding="utf-8")
        assert np.array_equal(capture_water(tmp_path, rows, name), off)


def test_water_draw_calls_and_shared_texture(tmp_path, water_assets):
    from build_envfx_water_fixtures import asset_path
    from run_envfx_e4_bench import measure

    asset = asset_path(water_assets[0], "river_straight")
    alias = f" envfx={asset.stem}_reverse"
    for width in (1, 10, 30, 60):
        scene = tmp_path / f"water_{width}.scene"
        scene.write_text("".join(f"{asset.as_posix()} {x} 0 {z} 0 1 0 0 0{alias if x%2 else ''}\n"
                                 for x in range(width) for z in range(width)), encoding="utf-8")
        ortho = ORTHO[width**2]
        on = measure(VIEWERS["igpu"], scene, ortho, "medium", 0, 1, tmp_path / f"on_{width}")
        off = measure(VIEWERS["igpu"], scene, ortho, None, 0, 1, tmp_path / f"off_{width}")
        assert on["visible_instances"] == width**2
        assert on["draw_calls"]["envfx_static"] == (1 if width == 1 else 2)
        assert on["draw_calls"]["water_far_static"] == (2 if width >= 30 else 0)
        assert (on["estimated_memory"]["gpu_mesh_bytes"] == off["estimated_memory"]["gpu_mesh_bytes"])
        assert (on["estimated_memory"]["gpu_texture_bytes"] -
                off["estimated_memory"]["gpu_texture_bytes"]) == 256 * 256 * 4


@pytest.mark.parametrize("name,ortho", [("field_30x30", 36), ("cave_60x60", 72), ("showcase_close", 3)])
def test_envfx_off_matches_pre_e4_png(tmp_path, name, ortho):
    from run_envfx_e0_e1_bench import ROOT, build_scenes

    reference = ROOT / "outputs/envfx/e3_off_baseline" / f"{name}.png"
    if not reference.is_file():
        pytest.skip("E3 の同一環境 PNG ベースラインが必要")
    result = tmp_path / reference.name
    scene = build_scenes()[name]
    run_viewer(VIEWERS["igpu"], scene, False, "--ortho", ortho, "--envfx-quality", "high",
               "--out", result, time=1, cave=name.startswith("cave"))
    assert result.read_bytes() == reference.read_bytes()


def test_color0_modulates_palette_in_static_batch(tmp_path):
    """案 A を棄却した実機条件。静的描画でも COLOR_0 が乗算される。"""
    import pygltflib as gltf
    from build_envfx_fixtures import write_fixture

    reference, colored = (tmp_path / f"{name}.glb" for name in ("plain", "color0"))
    write_fixture(reference, "magma")
    model = gltf.GLTF2().load(str(reference))
    model.save_binary(str(reference))
    blob = bytearray(model.binary_blob())
    for primitive in model.meshes[0].primitives:
        count = model.accessors[primitive.attributes.POSITION].count
        model.bufferViews.append(gltf.BufferView(buffer=0, byteOffset=len(blob),
                                                 byteLength=count * 4, target=34962))
        blob.extend(bytes((128, 32, 96, 255)) * count)
        model.accessors.append(gltf.Accessor(bufferView=len(model.bufferViews)-1,
                                            componentType=5121, count=count,
                                            type="VEC4", normalized=True))
        primitive.attributes.COLOR_0 = len(model.accessors)-1
    model.buffers[0].byteLength = len(blob)
    model.set_binary_blob(bytes(blob))
    model.save_binary(str(colored))
    outputs = []
    for asset in (reference, colored):
        scene = asset.with_suffix(".scene")
        scene.write_text(f"{asset.as_posix()} 0 0 0 0 1 0\n", encoding="utf-8")
        shot = asset.with_suffix(".png")
        run_viewer(VIEWERS["igpu"], scene, False, "--ortho", 2, "--out", shot)
        outputs.append(shot.read_bytes())
    assert outputs[0] != outputs[1]
