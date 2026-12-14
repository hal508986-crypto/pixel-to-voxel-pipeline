"""Isolated starter set of faceless 3-head-tall mob soldiers (70.0 vox/m, static GLB)."""
from __future__ import annotations

from typing import Any

from .palettes import FACTION_PRESETS, ROLE_SLOTS, build_palette_png, swap_glb_faction
from .parts import ALL_CLASSES, CAVALRY_CLASSES, INFANTRY_CLASSES, TIERS

__all__ = [
    "ALL_CLASSES",
    "INFANTRY_CLASSES",
    "CAVALRY_CLASSES",
    "TIERS",
    "FACTION_PRESETS",
    "ROLE_SLOTS",
    "build_palette_png",
    "swap_glb_faction",
    "build_mob_glb",
    "build_starter_set",
]


def __getattr__(name: str) -> Any:
    if name in ("build_mob_glb", "build_starter_set"):
        from . import build_mobs
        return getattr(build_mobs, name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
