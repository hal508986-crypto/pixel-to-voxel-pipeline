"""素材パックのライフサイクルとカタログrevision切替。"""
from __future__ import annotations

import json
import os
import secrets
import time
from pathlib import Path
from typing import Any


class LifecycleError(ValueError):
    """不正な状態遷移、または不明なパック/revision。"""


STATES = {"imported", "staged", "approved", "rejected", "deprecated", "archived"}
TRANSITIONS = {
    "imported": {"staged", "rejected", "archived"},
    "staged": {"approved", "rejected", "archived"},
    "approved": {"deprecated", "archived"},
    "rejected": {"staged", "archived"},
    "deprecated": {"approved", "archived"},
    "archived": set(),
}


def _read(path: Path) -> dict[str, Any]:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {"schema_version": "1.0.0", "packs": {}}


def _atomic_json(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(f".{path.name}.{secrets.token_hex(6)}.tmp")
    temp.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.replace(temp, path)


def register_pack(registry_path: Path, record: dict[str, Any]) -> dict[str, Any]:
    digest = str(record.get("archive_sha256", "")).lower()
    pack_id = record.get("pack_id")
    if len(digest) != 64 or any(c not in "0123456789abcdef" for c in digest):
        raise LifecycleError("archive_sha256 must be a 64-character hexadecimal digest")
    if not isinstance(pack_id, str) or not pack_id:
        raise LifecycleError("pack_id is required")
    registry_path.parent.mkdir(parents=True, exist_ok=True)
    registry = _read(registry_path)
    previous = registry["packs"].get(digest)
    if previous:
        if previous.get("pack_id") != pack_id:
            raise LifecycleError("same archive hash was registered under another pack ID")
        return {"added": False, "record": previous}
    entry = dict(record)
    entry.update({"archive_sha256": digest, "state": "imported", "history": [{"state": "imported", "at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}]})
    registry["packs"][digest] = entry
    _atomic_json(registry_path, registry)
    return {"added": True, "record": entry}


def transition_pack(registry_path: Path, archive_sha256: str, state: str, *, reason: str = "") -> dict[str, Any]:
    if state not in STATES:
        raise LifecycleError(f"unknown lifecycle state: {state}")
    registry = _read(registry_path)
    record = registry["packs"].get(archive_sha256.lower())
    if not record:
        raise LifecycleError("unknown archive hash")
    current = record["state"]
    if state != current and state not in TRANSITIONS[current]:
        raise LifecycleError(f"invalid lifecycle transition: {current} -> {state}")
    if state != current:
        record["state"] = state
        record.setdefault("history", []).append({"state": state, "reason": reason, "at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())})
    elif reason and record.get("history"):
        record["history"][-1]["reason"] = reason
    _atomic_json(registry_path, registry)
    return record


def rollback_catalog(catalog_root: Path, revision: str) -> dict[str, Any]:
    """保持全revisionを残したまま、current.jsonを既存カタログへ原子的に戻す。"""
    catalog_root = Path(catalog_root).resolve()
    revision_dir = (catalog_root / "revisions" / revision).resolve()
    if not revision_dir.is_relative_to((catalog_root / "revisions").resolve()):
        raise LifecycleError("catalog revision path escapes the revisions directory")
    manifest_path = revision_dir / "catalog.json"
    if not manifest_path.is_file():
        raise LifecycleError(f"catalog revision does not exist: {revision}")
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    if manifest.get("catalog_revision") != revision:
        raise LifecycleError("catalog revision manifest does not match its directory")
    pointer_path = catalog_root / "current.json"
    old = _read(pointer_path) if pointer_path.exists() else {}
    current_revision = old.get("catalog_revision")
    if current_revision == revision:
        return {"catalog_revision": revision, "catalog_dir": f"revisions/{revision}", "changed": False}
    pointer = {"catalog_revision": revision, "catalog_dir": f"revisions/{revision}"}
    _atomic_json(pointer_path, pointer)
    history_path = catalog_root / "history.json"
    history = _read(history_path).get("revisions", [])
    for item in (current_revision, revision):
        if item and item not in history:
            history.append(item)
    _atomic_json(history_path, {"schema_version": "1.0.0", "revisions": history})
    return {**pointer, "changed": True, "previous_revision": current_revision}
