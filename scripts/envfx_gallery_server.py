"""環境FXギャラリー専用の読み取り専用HTTP配信。"""

from __future__ import annotations

import argparse
import json
import mimetypes
import os
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote, urlsplit


REPOSITORY_ROOT = Path(__file__).resolve().parents[1]
GALLERY_ROOT = REPOSITORY_ROOT / "viewer" / "envfx-gallery"
OUTPUTS_ROOT = (REPOSITORY_ROOT / "outputs" / "envfx").resolve()
ASSET_ROOTS = tuple(
    (OUTPUTS_ROOT / rel).resolve()
    for rel in (
        "e1_visuals",
        "e2_visuals",
        "e3_visuals",
        "e4_visuals",
        "e5a_fix/close_low_frames",
        "e5b2/grass/off",
        "e5b2/grass/calm",
        "e5b2/grass/wind",
        "e5b2/wheat/visual/off",
        "e5b2/wheat/visual/static",
        "e5b2/wheat/visual/wind",
        "e5b2/wheat/visual_close_v2/off",
        "e5b2/wheat/visual_close_v2/static",
        "e5b2/wheat/visual_close_v2/wind",
        "e5b2/banner/visual_final/off",
        "e5b2/banner/visual_final/static",
        "e5b2/banner/visual_final/wind",
        "e6/e6-1/final/transition",
        "e6/e6-2/review-v2/transition",
        "e6/e6-3/transition",
        "e6/e6-4/review-final7/composite_transition_pan_zoom",
        "e7/e7-ground-ice-close",
    )
)
ASSET_FILES = frozenset(
    (OUTPUTS_ROOT / rel).resolve()
    for rel in (
        "e5a_fix/close_calm.png",
        "e6/e6-4/review-final7/near_rain_fog_roof_river.png",
        "e6/e6-4/review-final7/ref_rain_fog.png",
        "e6/e6-4/review-final7/ref_blizzard_fog.png",
        "e6/e6-4/review-final7/field30_off.png",
        "e6/e6-4/review-final7/field30_on.png",
        "e6/e6-4/review-final7/cave60_off.png",
        "e6/e6-4/review-final7/cave60_on.png",
    )
)
ASSET_EXTENSIONS = {".png"}
MAX_RANGE_BYTES = 24 * 1024 * 1024


def resolve_public_path(request_target: str) -> Path:
    """UIと明示許可した出力ディレクトリ内のPNGだけを返す。"""
    raw_path = urlsplit(request_target).path
    path = unquote(raw_path)
    if "\x00" in path or "\\" in path:
        raise FileNotFoundError(path)

    if path == "/envfx-gallery":
        path = "/"
    elif path.startswith("/envfx-gallery/"):
        path = path[len("/envfx-gallery"):]

    if path in ("/", "/index.html"):
        target = (GALLERY_ROOT / "index.html").resolve()
        if target.is_file():
            return target
        raise FileNotFoundError(path)

    prefix = "/assets/outputs/envfx/"
    if not path.startswith(prefix):
        raise FileNotFoundError(path)
    relative = Path(path[len(prefix) :])
    if relative.is_absolute() or not relative.parts or any(part in ("", ".", "..") for part in relative.parts):
        raise FileNotFoundError(path)

    try:
        target = (OUTPUTS_ROOT / relative).resolve(strict=True)
    except OSError:
        raise FileNotFoundError(path) from None
    if target.is_file() and target.suffix.lower() in ASSET_EXTENSIONS:
        if target in ASSET_FILES:
            return target
        for root in ASSET_ROOTS:
            try:
                target.relative_to(root)
                return target
            except ValueError:
                continue
    raise FileNotFoundError(path)


def parse_byte_range(header: str, size: int) -> tuple[int, int] | None:
    """HTTP byte rangeを1つだけ受け付け、悪い値は例外にする。"""
    if not header.startswith("bytes=") or "," in header:
        raise ValueError("unsupported range")
    start_text, separator, end_text = header[6:].partition("-")
    if not separator:
        raise ValueError("invalid range")
    if not start_text:
        suffix = int(end_text)
        if suffix <= 0:
            raise ValueError("invalid suffix range")
        start = max(0, size - suffix)
        end = size - 1
    else:
        start = int(start_text)
        end = int(end_text) if end_text else size - 1
    if start < 0 or start >= size or end < start:
        raise ValueError("unsatisfiable range")
    return start, min(end, size - 1)


class GalleryHandler(BaseHTTPRequestHandler):
    server_version = "EnvFxGallery/1.0"

    def send_error(self, code: int, message: str | None = None, explain: str | None = None) -> None:
        body = (message or self.responses.get(code, ("Error",))[0]).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "text/plain; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def do_HEAD(self) -> None:
        self._serve(head_only=True)

    def do_GET(self) -> None:
        self._serve(head_only=False)

    def _serve(self, head_only: bool) -> None:
        try:
            target = resolve_public_path(self.path)
        except FileNotFoundError:
            self.send_error(404, "許可されたギャラリー素材がありません")
            return

        try:
            size = target.stat().st_size
            start, end = 0, size - 1
            status = 200
            if range_header := self.headers.get("Range"):
                try:
                    start, end = parse_byte_range(range_header, size)
                except (ValueError, OverflowError):
                    self.send_response(416)
                    self.send_header("Content-Range", f"bytes */{size}")
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return
                if end - start + 1 > MAX_RANGE_BYTES:
                    end = start + MAX_RANGE_BYTES - 1
                status = 206

            length = end - start + 1
            self.send_response(status)
            self.send_header("Content-Type", mimetypes.guess_type(target.name)[0] or "application/octet-stream")
            self.send_header("Content-Length", str(length))
            self.send_header("Accept-Ranges", "bytes")
            self.send_header("Cache-Control", "no-cache")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Content-Security-Policy", "default-src 'self'; img-src 'self'; style-src 'self' 'unsafe-inline'; script-src 'self' 'unsafe-inline'; connect-src 'self'; base-uri 'none'; frame-ancestors 'none'")
            if status == 206:
                self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
            self.end_headers()
            if head_only:
                return
            with target.open("rb") as stream:
                stream.seek(start)
                remaining = length
                while remaining:
                    chunk = stream.read(min(64 * 1024, remaining))
                    if not chunk:
                        break
                    self.wfile.write(chunk)
                    remaining -= len(chunk)
        except (BrokenPipeError, ConnectionResetError):
            return

    def log_message(self, format: str, *args: object) -> None:
        # 起動手順で指定した一時ログだけに記録する。
        super().log_message(format, *args)


class LoopbackServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=0, help="0ならOSが空きポートを割り当てる")
    parser.add_argument("--port-file", type=Path, required=True, help="実ポートとPIDを記録する一時ファイル")
    args = parser.parse_args()

    server = LoopbackServer(("127.0.0.1", args.port), GalleryHandler)
    args.port_file.parent.mkdir(parents=True, exist_ok=True)
    args.port_file.write_text(
        json.dumps({"pid": os.getpid(), "port": server.server_address[1]}),
        encoding="utf-8",
    )
    try:
        server.serve_forever(poll_interval=0.25)
    finally:
        server.server_close()
        args.port_file.unlink(missing_ok=True)


if __name__ == "__main__":
    main()
