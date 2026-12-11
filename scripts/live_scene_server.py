"""厳選した実シーンとGLBだけを配信する読み取り専用ビューアーサーバー。"""

from __future__ import annotations

import argparse
import json
import mimetypes
import os
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote, urlsplit


ROOT = Path(__file__).resolve().parents[1]
UI_ROOT = ROOT / "viewer" / "live-scene"
UI_FILES = ("app.js", "weather-effects.mjs", "styles.css", "vendor/build/three.module.js", "vendor/examples/jsm/controls/OrbitControls.js", "vendor/examples/jsm/loaders/GLTFLoader.js", "vendor/examples/jsm/utils/BufferGeometryUtils.js")
SCENES = [
    {
        "id": "foliage-close", "title": "木立と草地（E5）", "scene": "outputs/envfx/scenes/foliage_close_e5a.scene",
        "environment": "outdoor", "fx": {"foliage": "風揺れ（近似）"}, "weather": None,
        "camera": {"x": 1.1, "y": 0.5, "z": 0.7, "frustum": 2.25, "background": "#24303a"},
        "envfx": {
            "outputs/envfx/foliage_glb/envfx_tree_sakura.glb": "outputs/envfx/foliage_glb/envfx_tree_sakura.envfx.json",
            "outputs/envfx/foliage_glb/envfx_tree_autumn.glb": "outputs/envfx/foliage_glb/envfx_tree_autumn.envfx.json",
            "outputs/envfx/foliage_glb/envfx_tree_pine.glb": "outputs/envfx/foliage_glb/envfx_tree_pine.envfx.json",
            "outputs/envfx/foliage_glb/envfx_tree_oak.glb": "outputs/envfx/foliage_glb/envfx_tree_oak.envfx.json",
        },
    },
    {
        "id": "foliage-controls", "title": "草・麦・旗の風（E5）", "scene": "outputs/envfx/e5b2/grass/grass.scene",
        "environment": "outdoor",
        "fx": {"grass_wind": "草地の風揺れ（近似）", "wheat_wind": "麦の風揺れ（近似）", "flag_wind": "旗の風揺れ（近似）"},
        "camera": {"x": 2.1, "y": 0.25, "z": 2.2, "frustum": 5.5, "background": "#536575"},
        "instance_limit": 9,
        "extra_sources": [
            {"scene": "outputs/envfx/e5b2/wheat/close_wind.scene", "dx": 0.5, "dz": 3.0},
            {"scene": "outputs/envfx/e5b2/banner/close_wind.scene", "dx": 4.5, "dz": 2.5},
        ],
        "effect_assets": {
            "grass_wind": ["outputs/srpg_terrain/glb/tile_grass_flowers.glb", "outputs/srpg_terrain/glb/tile_meadow_h1.glb"],
            "wheat_wind": ["outputs/envfx/e5b2/wheat/envfx_tile_wheat_field.glb"],
            "flag_wind": ["outputs/envfx/e5b2/banner/envfx_banner.glb"],
        },
        "envfx": {
            "outputs/envfx/e5b2/wheat/envfx_tile_wheat_field.glb": "outputs/envfx/e5b2/wheat/envfx_tile_wheat_field.envfx.json",
            "outputs/envfx/e5b2/banner/envfx_banner.glb": "outputs/envfx/e5b2/banner/envfx_banner.envfx.json",
        },
    },
    {
        "id": "ore-close", "title": "鉱石と水晶（E1）", "scene": "outputs/envfx/scenes/ore_showcase_close.scene",
        "environment": "cave", "fx": {"emissive_crystal": "鉱石の脈動"}, "weather": None,
        "camera": {"x": 0, "y": 0.5, "z": 0, "frustum": 1.3, "background": "#20252f"},
        "envfx": {
            "outputs/envfx/fixtures/envfx_ore_cobalt.glb": "configs/envfx/envfx_ore_cobalt.envfx.json",
            "outputs/envfx/fixtures/envfx_ore_amber.glb": "configs/envfx/envfx_ore_amber.envfx.json",
        },
    },
    {
        "id": "chests-close", "title": "宝箱3種（E2）", "scene": "outputs/envfx/scenes/chest_3ranks_close.scene",
        "environment": "cave", "fx": {"chest": "宝箱イベント"}, "weather": None,
        "camera": {"x": 0, "y": 0.4, "z": 0, "frustum": 1.55, "background": "#25232b"},
        "envfx": {
            "outputs/srpg_chests/glb/chest_wood_iron.glb": "configs/envfx/chest_wood_iron.envfx.json",
            "outputs/srpg_chests/glb/chest_royal_gold.glb": "configs/envfx/chest_royal_gold.envfx.json",
            "outputs/srpg_chests/glb/chest_obsidian_arcane.glb": "configs/envfx/chest_obsidian_arcane.envfx.json",
        },
    },
    {
        "id": "magma-close", "title": "溶岩タイル（E3）", "scene": "outputs/envfx/scenes/magma_1.scene",
        "environment": "cave", "fx": {"magma": "溶岩の明滅"}, "weather": None,
        "camera": {"x": 0, "y": 0.4, "z": 0, "frustum": 1.55, "background": "#221d24"},
        "envfx": {"outputs/envfx/fixtures/envfx_magma_tile.glb": "configs/envfx/envfx_magma_tile.envfx.json"},
    },
    {
        "id": "waterfall-close", "title": "川と滝（E4）", "scene": "outputs/envfx/scenes/waterfall_close.scene",
        "environment": "outdoor", "fx": {"water": "水面の発光変化（近似）", "spray": "滝しぶき（近似）"}, "weather": None,
        "camera": {"x": -6, "y": 0.35, "z": 12, "frustum": 1.9, "background": "#26333d"},
        "envfx": {
            "outputs/envfx/fixtures/envfx_river_straight.glb": "outputs/envfx/fixtures/envfx_river_straight.envfx.json",
            "outputs/envfx/fixtures/envfx_river_waterfall.glb": "outputs/envfx/fixtures/envfx_river_waterfall.envfx.json",
        },
    },
    {
        "id": "rain-fog-field", "title": "野原の雨と霧（E6）", "scene": "outputs/envfx/e6/e6-4/review-final7/scenes/field30_ref_rain_fog.scene",
        "environment": "outdoor", "fx": {"rain": "雨", "snow": "雪", "fog": "霧"},
        "weather_file": "outputs/envfx/e6/e6-4/review-final7/scenes/field30_ref_rain_fog.scene.weather.json",
        "camera": {"x": 15, "y": 0, "z": 15, "frustum": 20, "background": "#536575"},
    },
    {
        "id": "rain-ripples", "title": "雨の湖面波紋（E6-1）",
        "scene": "outputs/envfx/e6/e6-1/ripple-water-reviewed/with_waters.scene",
        "environment": "outdoor", "fx": {"rain": "雨粒（Three.js近似）", "water_ripples": "湖面の雨波紋（Three.js近似）"},
        "weather_file": "outputs/envfx/e6/e6-1/ripple-water-reviewed/with_waters.scene.weather.json",
        "camera": {"x": 0, "y": -0.1, "z": 0, "frustum": 4.0, "background": "#536575"},
    },
    {
        "id": "rain-ripples-sheltered", "title": "屋根下の湖面（E6-1 遮蔽確認）",
        "scene": "outputs/envfx/e6/e6-1/ripple-water-reviewed/roof_blocked.scene",
        "environment": "outdoor", "fx": {"rain": "雨粒（Three.js近似）", "water_ripples": "湖面の雨波紋（Three.js近似）"},
        "weather_file": "outputs/envfx/e6/e6-1/ripple-water-reviewed/roof_blocked.scene.weather.json",
        "camera": {"x": 0, "y": -0.1, "z": 0, "frustum": 4.0, "background": "#536575"},
    },
    {
        "id": "ground-snow-timeline", "title": "港町の積雪・残留・融解（E7）",
        "scene": "outputs/envfx/e7/e7-snow-final/scenes/harbor_town_v3_ground_snow.scene",
        "environment": "outdoor",
        "fx": {"rain": "雨（Three.js近似）", "snow": "降雪（Three.js近似）", "fog": "霧（Three.js近似）",
               "ground_wetness": "地面の濡れ（材質近似）", "ground_snow": "地表積雪・残留・融解（Three.js近似）"},
        "weather_file": "outputs/envfx/e7/e7-snow-final/scenes/harbor_town_v3_ground_snow.scene.weather.json",
        "camera": {"x": 11.5, "y": 0, "z": 9, "frustum": 11.5, "background": "#536575"},
    },
    {
        "id": "ice-harbor", "title": "港町の濡れ・積雪・薄氷（E7）", "scene": "outputs/envfx/e7/e7-ground-ice-close/scenes/harbor_town_v3_ground_ice.scene",
        "environment": "outdoor", "fx": {"rain": "雨", "snow": "雪", "fog": "霧", "ground_wetness": "地面の濡れ", "ground_snow": "積雪範囲（近似）", "ground_ice": "薄氷"},
        "weather_file": "outputs/envfx/e7/e7-ground-ice-close/scenes/harbor_town_v3_ground_ice.scene.weather.json",
        "camera": {"x": 11.5, "y": 0, "z": 9, "frustum": 11.5, "background": "#536575"},
    },
    {
        "id": "ice-footprints", "title": "港町の雪と足跡（E7）",
        "scene": "outputs/envfx/e7/e7-footprints-final/scenes/harbor_town_v3_ground_footprints.scene",
        "environment": "outdoor",
        "fx": {"rain": "雨", "snow": "雪", "fog": "霧", "ground_wetness": "地面の濡れ", "ground_snow": "積雪範囲（近似）", "ground_footprints": "雪上の足跡（近似）"},
        "weather_file": "outputs/envfx/e7/e7-footprints-final/scenes/harbor_town_v3_ground_footprints.scene.weather.json",
        "camera": {"x": 11.5, "y": 0, "z": 9, "frustum": 11.5, "background": "#536575"},
    },
]


def _inside(root: Path, relative: str) -> Path:
    candidate = (root / relative).resolve(strict=True)
    candidate.relative_to(root.resolve())
    if not candidate.is_file():
        raise FileNotFoundError(relative)
    return candidate


def _json_file(root: Path, relative: str) -> dict | None:
    try:
        return json.loads(_inside(root, relative).read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None


def build_manifest(root: Path = ROOT, scene_specs: list[dict] = SCENES) -> dict:
    """場面定義から実シーンと参照GLBの閉じた許可マップを構築する。"""
    root = Path(root).resolve()
    files: dict[str, str] = {}
    scenes = []
    for spec in scene_specs:
        scene_path = _inside(root, spec["scene"])
        instances = []
        asset_urls: set[str] = set()
        source_scenes = [(scene_path, 0.0, 0.0, spec.get("instance_limit"))]
        source_scenes.extend(
            (_inside(root, source["scene"]), float(source.get("dx", 0)), float(source.get("dz", 0)), source.get("limit"))
            for source in spec.get("extra_sources", [])
        )
        for source_path, dx, dz, limit in source_scenes:
            source_count = 0
            for line_no, line in enumerate(source_path.read_text(encoding="utf-8").splitlines(), 1):
                if limit is not None and source_count >= limit:
                    break
                line = line.strip()
                if not line or line.startswith("#"):
                    continue
                columns = line.split()
                if len(columns) < 6:
                    raise ValueError(f"{source_path}:{line_no}: 配置データの列数が不足しています")
                rel = columns[0]
                asset_path = _inside(root, rel)
                if asset_path.suffix.lower() != ".glb":
                    raise ValueError(f"許可されていないアセット形式です: {rel}")
                asset_url = "assets/" + rel.replace("\\", "/")
                files[asset_url] = str(asset_path)
                asset_urls.add(asset_url)
                values = [float(v) for v in columns[1:6]]
                instances.append({"asset": asset_url, "x": values[0] + dx, "y": values[1], "z": values[2] + dz, "yaw": values[3], "scale": values[4]})
                source_count += 1
        weather = _json_file(root, spec["weather_file"]) if spec.get("weather_file") else None
        weather_url = None
        if weather is not None:
            weather_path = _inside(root, spec["weather_file"])
            weather_url = "assets/" + spec["weather_file"].replace("\\", "/")
            files[weather_url] = str(weather_path)
        envfx = {}
        for asset_rel, sidecar_rel in spec.get("envfx", {}).items():
            data = _json_file(root, sidecar_rel)
            if data is None:
                continue
            sidecar_path = _inside(root, sidecar_rel)
            url = "assets/" + sidecar_rel.replace("\\", "/")
            files[url] = str(sidecar_path)
            asset_url = "assets/" + asset_rel.replace("\\", "/")
            if asset_url in asset_urls:
                envfx[asset_url] = {"url": url, "data": data}
        scenes.append({
            "id": spec["id"], "title": spec["title"], "environment": spec["environment"],
            "effects": spec["fx"], "instances": instances, "assets": sorted(asset_urls),
            "effectAssets": {role: ["assets/" + rel.replace("\\", "/") for rel in paths] for role, paths in spec.get("effect_assets", {}).items()},
            "weather": weather, "weatherUrl": weather_url,
            "envfx": envfx, "camera": spec["camera"],
        })
    return {"version": 1, "scenes": scenes, "files": files}


def public_manifest(manifest: dict) -> dict:
    """内部の絶対パスを除き、URLの許可リストだけを公開する。"""
    return {**manifest, "files": sorted(manifest["files"])}


def resolve_public_path(request_target: str, manifest: dict, root: Path = ROOT, ui_root: Path = UI_ROOT, file_map: dict | None = None) -> Path | None:
    """ルートUIとmanifest内の完全一致ファイルのみを返す。"""
    path = unquote(urlsplit(request_target).path)
    if "\x00" in path or "\\" in path:
        raise FileNotFoundError(path)
    if path == "/live-scene":
        path = "/"
    elif path.startswith("/live-scene/"):
        path = path[len("/live-scene"):]
    if path in ("/", "/index.html"):
        return _inside(Path(ui_root), "index.html")
    if path == "/manifest.json":
        return None
    if path in {"/" + rel for rel in UI_FILES}:
        rel = path.lstrip("/")
        return _inside(Path(ui_root), rel)
    try:
        allowed = file_map if file_map is not None else manifest["files"]
        target_text = allowed[path.lstrip("/")]
    except KeyError:
        raise FileNotFoundError(path) from None
    target = Path(target_text).resolve(strict=True)
    target.relative_to(Path(root).resolve())
    return target


class LiveHandler(BaseHTTPRequestHandler):
    server_version = "PixelVoxelLive/1.0"

    def send_error(self, code: int, message: str | None = None, explain: str | None = None) -> None:
        payload = (message or self.responses.get(code, ("Error",))[0]).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "text/plain; charset=utf-8")
        self.send_header("Content-Length", str(len(payload)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(payload)

    def do_GET(self) -> None:
        self._serve(False)

    def do_HEAD(self) -> None:
        self._serve(True)

    def do_POST(self) -> None:
        self.send_error(405, "GET/HEAD のみ許可されています")

    def _serve(self, head_only: bool) -> None:
        path = urlsplit(self.path).path
        try:
            normalized_path = unquote(path)
            if normalized_path == "/live-scene":
                normalized_path = "/"
            elif normalized_path.startswith("/live-scene/"):
                normalized_path = normalized_path[len("/live-scene"):]
            if normalized_path == "/manifest.json":
                payload = self.server.manifest_bytes
                content_type = "application/json; charset=utf-8"
            else:
                target = resolve_public_path(self.path, self.server.manifest, self.server.root, self.server.ui_root, self.server.file_map)
                if target is None:
                    raise FileNotFoundError(path)
                payload = target.read_bytes()
                content_type = mimetypes.guess_type(target.name)[0] or "application/octet-stream"
        except (FileNotFoundError, ValueError, OSError):
            self.send_error(404, "許可されたビューアー素材がありません")
            return
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(payload)))
        if normalized_path.startswith("/assets/"):
            self.send_header("Cache-Control", "private, max-age=900")
        elif normalized_path.startswith("/vendor/"):
            self.send_header("Cache-Control", "public, max-age=31536000, immutable")
        else:
            self.send_header("Cache-Control", "no-cache")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Security-Policy", "default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; connect-src 'self' blob:; img-src 'self' data: blob:; base-uri 'none'; frame-ancestors 'none'")
        self.end_headers()
        if not head_only:
            try:
                self.wfile.write(payload)
            except (BrokenPipeError, ConnectionResetError):
                pass

    def log_message(self, fmt: str, *args: object) -> None:
        return


class LiveServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=0)
    parser.add_argument("--port-file", type=Path, required=True)
    args = parser.parse_args()
    server = LiveServer(("127.0.0.1", args.port), LiveHandler)
    server.root = ROOT
    server.ui_root = UI_ROOT
    built_manifest = build_manifest()
    server.file_map = built_manifest["files"]
    server.manifest = public_manifest(built_manifest)
    server.manifest_bytes = json.dumps(server.manifest, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    args.port_file.parent.mkdir(parents=True, exist_ok=True)
    args.port_file.write_text(json.dumps({"pid": os.getpid(), "port": server.server_address[1]}), encoding="utf-8")
    try:
        server.serve_forever(poll_interval=0.25)
    finally:
        server.server_close()
        args.port_file.unlink(missing_ok=True)


if __name__ == "__main__":
    main()
