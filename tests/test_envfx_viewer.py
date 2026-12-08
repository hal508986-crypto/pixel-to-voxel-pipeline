"""quarter_viewer の共有バッチと静的フォールバックの実機回帰テスト。"""

import csv
import json
from pathlib import Path
import shutil
import struct
import subprocess

import pytest


ROOT = Path(__file__).resolve().parents[1]
VIEWER = ROOT / "viewer/build/quarter_viewer.exe"
CRYSTAL = ROOT / "outputs/envfx/fixtures/envfx_crystal_cyan.glb"
LEGACY_CRYSTAL = ROOT / "outputs/drpg_cave_60x60/glb/cave_crystal_small.glb"


@pytest.fixture(scope="module")
def crystal_asset():
    if not CRYSTAL.is_file():
        import sys

        sys.path.insert(0, str(ROOT / "scripts"))
        from build_envfx_fixtures import build_fixtures

        build_fixtures()
    return CRYSTAL


@pytest.fixture
def run_viewer(tmp_path, crystal_asset):
    if not VIEWER.is_file():
        pytest.skip("quarter_viewer が必要")
    asset = tmp_path / "crystal.glb"
    shutil.copyfile(crystal_asset, asset)
    scene = tmp_path / "test.scene"

    def run(*args, count=1):
        scene.write_text(
            "".join(f"{asset.as_posix()} {i % 60 - 30} 0 {i // 60 - 30}\n" for i in range(count)),
            encoding="utf-8",
        )
        return subprocess.run(
            [str(VIEWER), "--scene", str(scene), "--mood", "cave",
             "--no-hud", "--envfx-time", "0.75", *map(str, args)],
            cwd=ROOT, capture_output=True, check=True, timeout=45,
        )

    return run, asset.with_suffix(".envfx.json")


def test_envfx_material_and_invalid_sidecar(run_viewer, tmp_path):
    run, sidecar = run_viewer
    off, on, invalid = (tmp_path / f"{name}.png" for name in ("off", "on", "invalid"))
    run("--out", off, "--envfx", 0)
    missing = run("--out", invalid, "--envfx", 1)
    assert b"[ENVFX WARNING]" not in missing.stderr
    assert invalid.read_bytes() == off.read_bytes()
    valid = {
        "schema_version": 1, "asset_id": "crystal", "material_class": "emissive_crystal",
        "voxel_density": 24, "parameters": {"emissive_intensity": 0.8, "max_luminance": 1.0},
        "surface_bindings": [{"semantic": "emissive_crystal", "mesh": 0, "primitive": 1}],
        "anchors": [], "events": [],
    }
    sidecar.write_text(json.dumps(valid), encoding="utf-8")
    run("--out", on, "--envfx", 1)
    assert on.read_bytes() != off.read_bytes()
    for malformed in (
        json.dumps(valid) + " null",
        json.dumps(valid | {"schema_version": 2}),
        json.dumps(valid | {"material_class": "unknown"}),
        json.dumps(valid | {"parameters": {"emissive_intensity": float("inf")}}),
        json.dumps(valid | {"parameters": {"emissive_intensity": float("nan")}}),
        json.dumps(valid).replace("0.8", "1e999"),
        json.dumps(valid | {"parameters": {"pulse_speed_hz": 4.01}}),
        json.dumps(valid | {"parameters": {"max_luminance": 1.01}}),
        json.dumps(valid | {"surface_bindings": [{"semantic": "emissive_crystal", "mesh": 9, "primitive": 0}]}),
        json.dumps(valid | {"surface_bindings": [{"semantic": "emissive_crystal", "mesh": 0, "primitive": 9}]}),
    ):
        sidecar.write_text(malformed, encoding="utf-8")
        result = run("--out", invalid, "--envfx", 1)
        assert b"[ENVFX WARNING]" in result.stderr
        assert invalid.read_bytes() == off.read_bytes()


def test_benchmark_shared_draw_calls(run_viewer, tmp_path):
    run, sidecar = run_viewer
    shutil.copyfile(ROOT / "configs/envfx/envfx_crystal_cyan.envfx.json", sidecar)
    report = tmp_path / "bench.json"
    table = tmp_path / "bench.csv"
    for count in (1, 100, 900, 3600):
        run("--envfx", 1, "--envfx-bench", "--bench-warmup", 2, "--bench-frames", 10,
            "--bench-json", report, "--bench-csv", table, count=count)
        data = json.loads(report.read_text(encoding="utf-8"))
        assert data["instances"] == count
        assert data["unique_assets"] == 1
        assert data["draw_calls"]["envfx_static"] == 1
        assert data["cpu_submit_ms"]["samples"] == 10
        assert data["gpu_renderer"]
        with table.open(encoding="utf-8", newline="") as stream:
            row, = csv.DictReader(stream)
        assert int(row["draw_calls.envfx_static"]) == data["draw_calls"]["envfx_static"]
        assert row["gpu_renderer"] == data["gpu_renderer"]


def test_original_crystal_stays_static(run_viewer, tmp_path):
    run, _ = run_viewer
    shutil.copyfile(LEGACY_CRYSTAL, tmp_path / "crystal.glb")
    # 既定の sidecar 探索でも、旧名に発光バインディングがないことを検証する。
    assert not (ROOT / "configs/envfx/cave_crystal_small.envfx.json").exists()
    off, on = tmp_path / "off.png", tmp_path / "on.png"
    run("--envfx", 0, "--out", off)
    run("--envfx", 1, "--out", on)
    assert off.read_bytes() == on.read_bytes()


def test_primitive_mapping_follows_node_order_and_skips_non_triangles(run_viewer, tmp_path):
    run, sidecar = run_viewer
    asset = tmp_path / "crystal.glb"
    original = asset.read_bytes()
    json_size, json_type = struct.unpack_from("<II", original, 12)
    gltf = json.loads(original[20:20 + json_size])
    primitive = gltf["meshes"][0]["primitives"][0]
    gltf["meshes"] = [
        {"primitives": [primitive | {"mode": 1}, primitive, primitive]},
        {"primitives": [primitive]},
    ]
    gltf["nodes"] = [{"mesh": 1}, {"mesh": 0}, {"mesh": 0}]
    gltf["scenes"] = [{"nodes": [0, 1, 2]}]
    gltf["scene"] = 0
    raw_json = json.dumps(gltf).encode("utf-8")
    raw_json += b" " * (-len(raw_json) % 4)
    body = struct.pack("<II", len(raw_json), json_type) + raw_json + original[20 + json_size:]
    asset.write_bytes(struct.pack("<4sII", b"glTF", 2, 12 + len(body)) + body)
    config = json.loads((ROOT / "configs/envfx/envfx_ore_cobalt.envfx.json").read_text(encoding="utf-8"))
    config["surface_bindings"][0]["primitive"] = 1
    config["surface_bindings"][1]["primitive"] = 2
    sidecar.write_text(json.dumps(config), encoding="utf-8")
    report = tmp_path / "mapping.json"
    run("--envfx", 1, "--envfx-bench", "--bench-warmup", 0, "--bench-frames", 1, "--bench-json", report)
    counts = json.loads(report.read_text(encoding="utf-8"))["draw_calls"]
    assert counts["envfx_static"] == 2
    assert counts["opaque_static"] == 3
