"""ライブシーン配信サーバーの許可範囲を検証する。"""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path
import threading
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import pytest


SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "live_scene_server.py"
SPEC = importlib.util.spec_from_file_location("live_scene_server", SCRIPT)
assert SPEC and SPEC.loader
server = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(server)


def test_manifest_lists_only_assets_referenced_by_curated_scene(tmp_path: Path) -> None:
    (tmp_path / "scene.scene").write_text(
        "assets/rock.glb 0 0 0 0 1 0 0 0\nassets/rock.glb 1 0 0 0 1 0 0 0\n",
        encoding="utf-8",
    )
    (tmp_path / "scene.scene.weather.json").write_text(
        '{"initial":{"rain":0.5},"transitions":[]}', encoding="utf-8"
    )
    (tmp_path / "assets").mkdir()
    (tmp_path / "assets/rock.glb").write_bytes(b"glb")
    (tmp_path / "private.txt").write_text("secret", encoding="utf-8")

    manifest = server.build_manifest(
        tmp_path,
        [{
            "id": "test", "title": "Test", "scene": "scene.scene", "environment": "outdoor",
            "fx": {}, "weather_file": "scene.scene.weather.json", "camera": {},
        }],
    )

    assert manifest["scenes"][0]["id"] == "test"
    assert len(manifest["scenes"][0]["instances"]) == 2
    assert manifest["scenes"][0]["weather"]["initial"]["rain"] == 0.5
    assert manifest["scenes"][0]["assets"] == ["assets/assets/rock.glb"]
    public = server.public_manifest(manifest)
    assert public["files"] == ["assets/assets/rock.glb", "assets/scene.scene.weather.json"]
    assert str(tmp_path) not in str(public)


def test_manifest_includes_separate_vegetation_controls_and_e7_footprints() -> None:
    manifest = server.build_manifest()
    scenes = {scene["id"]: scene for scene in manifest["scenes"]}

    vegetation = scenes["foliage-controls"]
    assert set(vegetation["effects"]) == {"grass_wind", "wheat_wind", "flag_wind"}
    assert {"grass_wind", "wheat_wind", "flag_wind"}.issubset(vegetation["effectAssets"])
    assert scenes["ice-footprints"]["weather"]["ground_footprints"] is True
    assert len(scenes["ice-footprints"]["weather"]["footsteps"]) > 0
    assert "ground_footprints" not in scenes["ice-harbor"]["effects"]
    assert any("envfx_banner.glb" in path for path in manifest["files"])
    assert any("envfx_tile_wheat_field.glb" in path for path in manifest["files"])


def test_manifest_includes_real_e6_water_ripples_and_e7_snow_timeline() -> None:
    manifest = server.build_manifest()
    scenes = {scene["id"]: scene for scene in manifest["scenes"]}

    ripples = scenes["rain-ripples"]
    assert set(ripples["effects"]) == {"rain", "water_ripples"}
    assert ripples["weather"]["waters"] == [{
        "min_x": -2.5, "max_x": 2.5, "min_z": -2.5, "max_z": 2.5,
        "y": -0.16666666666666666,
    }]
    assert ripples["weather"]["initial"]["rain"] == 0.72
    assert "assets/outputs/envfx/e6/e6-1/ripple-water-reviewed/with_waters.scene.weather.json" in manifest["files"]

    sheltered = scenes["rain-ripples-sheltered"]
    assert sheltered["weather"]["shelters"] == [{"min": [-4, 0, -4], "max": [4, 3, 4]}]
    assert sheltered["effects"]["water_ripples"] == ripples["effects"]["water_ripples"]

    snow = scenes["ground-snow-timeline"]
    assert set(snow["effects"]) == {"rain", "snow", "fog", "ground_wetness", "ground_snow"}
    assert snow["weather"]["grounds"] == [{
        "min_x": 0.0, "max_x": 22.5, "min_z": 0.0, "max_z": 13.5, "y": 0.0,
    }]
    assert [transition["time"] for transition in snow["weather"]["transitions"]] == [2.0, 3.0, 26.0]
    assert "assets/outputs/envfx/e7/e7-snow-final/scenes/harbor_town_v3_ground_snow.scene.weather.json" in manifest["files"]


@pytest.mark.parametrize(
    "path",
    [
        "/../.env",
        "/assets/outputs/../../.env",
        "/assets/outputs/private.txt",
        "/assets/outputs/scene.scene",
        "/scripts/live_scene_server.py",
        "/assets/outputs/%2e%2e/.env",
        "/assets/outputs/%5c..%5c.env",
    ],
)
def test_resolver_rejects_unlisted_or_traversal_paths(tmp_path: Path, path: str) -> None:
    ui = tmp_path / "ui"
    ui.mkdir()
    (ui / "index.html").write_text("ok", encoding="utf-8")
    allowed = tmp_path / "outputs/ok.glb"
    allowed.parent.mkdir()
    allowed.write_bytes(b"glb")
    manifest = {"scenes": [], "files": {"assets/outputs/ok.glb": str(allowed)}}

    with pytest.raises(FileNotFoundError):
        server.resolve_public_path(path, manifest, tmp_path, ui)


def test_resolver_serves_only_ui_and_manifest_entries(tmp_path: Path) -> None:
    ui = tmp_path / "ui"
    ui.mkdir()
    (ui / "index.html").write_text("ok", encoding="utf-8")
    allowed = tmp_path / "outputs/ok.glb"
    allowed.parent.mkdir()
    allowed.write_bytes(b"glb")
    manifest = {"scenes": [], "files": {"assets/outputs/ok.glb": str(allowed)}}

    assert server.resolve_public_path("/", manifest, tmp_path, ui) == ui / "index.html"
    assert server.resolve_public_path("/manifest.json", manifest, tmp_path, ui) is None
    assert server.resolve_public_path("/assets/outputs/ok.glb", manifest, tmp_path, ui) == allowed
    assert server.resolve_public_path("/live-scene/assets/outputs/ok.glb", manifest, tmp_path, ui) == allowed


def test_http_handler_supports_get_head_and_rejects_write_or_unknown_paths(tmp_path: Path) -> None:
    ui = tmp_path / "ui"
    ui.mkdir()
    (ui / "index.html").write_text("live", encoding="utf-8")
    allowed = tmp_path / "outputs/ok.glb"
    allowed.parent.mkdir()
    allowed.write_bytes(b"glb-bytes")
    app = server.LiveServer(("127.0.0.1", 0), server.LiveHandler)
    app.root = tmp_path
    app.ui_root = ui
    app.file_map = {"assets/outputs/ok.glb": str(allowed)}
    app.manifest = {"scenes": [], "files": list(app.file_map)}
    app.manifest_bytes = json.dumps(app.manifest).encode("utf-8")
    thread = threading.Thread(target=app.serve_forever, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{app.server_address[1]}"
    try:
        assert urlopen(base + "/").read() == b"live"
        asset = urlopen(base + "/assets/outputs/ok.glb")
        assert asset.read() == b"glb-bytes"
        assert urlopen(Request(base + "/manifest.json", method="HEAD")).status == 200
        for path, method in (("/private.txt", "GET"), ("/assets/outputs/../../private.txt", "GET"), ("/", "POST")):
            with pytest.raises(HTTPError):
                urlopen(Request(base + path, method=method, data=b"x" if method == "POST" else None))
    finally:
        app.shutdown()
        thread.join(timeout=2)
        app.server_close()
