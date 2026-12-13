from __future__ import annotations

import json
from pathlib import Path

DEFAULT_PATH = Path(__file__).resolve().parent / "configs" / "r06_qa_profiles.json"


def load_profiles_doc(path: Path | None = None) -> dict:
    return json.loads(Path(path or DEFAULT_PATH).read_text(encoding="utf-8"))


def load_profile(name: str, path: Path | None = None) -> dict:
    doc = load_profiles_doc(path)
    if name not in doc["profiles"]:
        raise KeyError(f"unknown profile: {name}（候補: {sorted(doc['profiles'])}）")
    prof = dict(doc["profiles"][name])
    prof["name"] = name
    band_name = prof.get("motion_bands")
    prof["motion_band_table"] = doc.get("motion_bands", {}).get(band_name) if band_name else None
    combat_name = prof.get("combat_thresholds")
    prof["combat_threshold_table"] = doc.get("combat_thresholds", {}).get(combat_name) if combat_name else None
    return prof
