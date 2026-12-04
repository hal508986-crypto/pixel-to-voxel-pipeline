"""Shared path & optional .env loader for pixel-to-voxel-pipeline scripts."""
from __future__ import annotations

import os
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent


def _load_dotenv() -> None:
    env_file = PROJECT_ROOT / ".env"
    if not env_file.exists():
        return
    for raw in env_file.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        k, v = k.strip(), v.strip().strip('"').strip("'")
        if k and v and k not in os.environ:
            os.environ[k] = v


_load_dotenv()


def get_froxel_exe() -> Path:
    override = os.environ.get("FROXEL_EXE", "").strip()
    if override:
        return Path(override)
    return PROJECT_ROOT / "external" / "froxel-bin" / "v0.4.0" / "froxel-0.4.0-windows-x64" / "froxel.exe"


def get_comfyui_root() -> Path:
    val = os.environ.get("COMFYUI_ROOT", "").strip()
    if val:
        return Path(val)
    return PROJECT_ROOT.parent / "ComfyUI_windows_portable"


def get_pac_root() -> Path:
    val = os.environ.get("PAC_ROOT", "").strip()
    if val:
        return Path(val)
    return PROJECT_ROOT.parent / "pixel-Asset-converter"
