"""既存3D/HD-2DビューアーによるE8.3設定検証。"""

from __future__ import annotations

import os
import subprocess
import tempfile
from pathlib import Path


def _png_size(path: Path) -> tuple[int, int]:
    data = path.read_bytes()
    if len(data) < 24 or data[:8] != b"\x89PNG\r\n\x1a\n":
        raise RuntimeError(f"ビューアー出力がPNGではありません: {path}")
    return int.from_bytes(data[16:20], "big"), int.from_bytes(data[20:24], "big")


class ValidationPreviewSession:
    """検証PNGをエディタ起動中だけ保持し、既定画像アプリで開く。"""

    def __init__(self):
        self._temporary: tempfile.TemporaryDirectory | None = None
        self._paths: dict[str, Path] = {}

    def begin(self) -> Path:
        self.close()
        self._temporary = tempfile.TemporaryDirectory(prefix="envfx-e8_3-")
        return Path(self._temporary.name)

    def retain(self, paths: dict[str, Path]) -> None:
        retained = {name: Path(paths[name]) for name in ("3d", "hybrid")}
        if any(not path.is_file() for path in retained.values()):
            raise FileNotFoundError("検証プレビュー画像がありません。")
        self._paths = retained

    def path(self, name: str) -> Path:
        if name not in self._paths:
            raise ValueError("先に3D / HD-2D検証を成功させてください。")
        path = self._paths[name]
        if not path.is_file():
            raise FileNotFoundError(f"検証プレビュー画像がありません: {path}")
        return path

    def open(self, name: str) -> Path:
        path = self.path(name)
        os.startfile(str(path))
        return path

    def close(self) -> None:
        self._paths.clear()
        if self._temporary is not None:
            self._temporary.cleanup()
            self._temporary = None


def validate_with_viewers(
    preset_path: str | Path,
    *,
    output_dir: str | Path,
    root: str | Path | None = None,
    time_sec: float = 2.0,
    timeout_sec: int = 180,
) -> dict[str, object]:
    """quarter_viewer と P5 Hybrid の実ローダーで読込とPNG生成を行う。"""
    project = Path(root).resolve() if root else Path(__file__).resolve().parents[1]
    preset = Path(preset_path).resolve()
    scene = project / "outputs/envfx/scenes/field_30x30_envfx.scene"
    quarter = project / "viewer/build/quarter_viewer.exe"
    hybrid = project / "viewer/build/hd2d_hybrid_viewer.exe"
    for required in (scene, quarter, hybrid):
        if not required.is_file():
            raise FileNotFoundError(f"検証に必要なファイルがありません: {required}")
    output = Path(output_dir).resolve()
    output.mkdir(parents=True, exist_ok=True)
    paths = {
        "3d": output / "field30_3d_envfx_editor.png",
        "hybrid": output / "field30_hybrid_envfx_editor.png",
        "benchmark": output / "field30_hybrid_envfx_editor_benchmark.json",
    }
    for path in paths.values():
        if path.exists():
            raise FileExistsError(f"検証出力を上書きしません: {path}")
    commands = {
        "3d": [
            str(quarter), "--scene", str(scene), "--env-preset", str(preset), "--envfx", "1",
            "--haze", "--dof", "0", "--envfx-time", str(time_sec), "--ortho", "25",
            "--cam-target", "15,0.8,15", "--no-hud", "--out", str(paths["3d"]),
        ],
        "hybrid": [
            str(hybrid), "--hybrid-mode", "hybrid", "--units", "10", "--warmup", "120",
            "--frames", "20", "--benchmark", str(paths["benchmark"]), "--out", str(paths["hybrid"]),
            "--env-preset", str(preset), "--envfx", "1", "--envfx-time", str(time_sec),
        ],
    }
    logs = {}
    for name, command in commands.items():
        result = subprocess.run(
            command, cwd=project, capture_output=True, text=True, encoding="utf-8", errors="replace",
            timeout=timeout_sec, check=False,
        )
        log = result.stdout + "\n" + result.stderr
        logs[name] = log
        if result.returncode != 0:
            raise RuntimeError(f"{name}ビューアーの検証に失敗しました ({result.returncode})\n{log[-5000:]}")
        if "[ENVFX WARNING]" in log:
            raise RuntimeError(f"{name}ビューアーが環境設定を拒否しました\n{log[-5000:]}")
        if not paths[name].is_file():
            raise RuntimeError(f"{name}ビューアーがキャプチャを作りませんでした\n{log[-5000:]}")
    for name in ("3d", "hybrid"):
        size = _png_size(paths[name])
        if size != (1280, 720):
            raise RuntimeError(f"{name}ビューアーの解像度が1280x720ではありません: {size}")
    if not paths["benchmark"].is_file():
        raise RuntimeError("HD-2D ビューアーがベンチマーク記録を作りませんでした。")
    return {"paths": paths, "logs": logs, "size": (1280, 720), "commands": commands}
