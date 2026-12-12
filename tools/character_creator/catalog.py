"""統合済み素材カタログの生成と不変revision保存。"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import uuid
from pathlib import Path
from typing import Any, Iterable

import numpy as np
from PIL import Image, ImageDraw

from tools.character_creator.rebuild import _export_vxpart


class CatalogConflictError(ValueError):
    """異なるrevisionの同一asset IDが検出された。"""


def merge_catalog_entries(existing: Iterable[dict], incoming: Iterable[dict]) -> list[dict]:
    """asset IDで統合し、異なるrevisionの衝突を拒否する。"""
    merged: dict[str, dict] = {}
    for entry in list(existing) + list(incoming):
        aid = entry.get("asset_id")
        if not isinstance(aid, str) or not aid:
            raise CatalogConflictError("catalog entry has no asset_id")
        previous = merged.get(aid)
        if previous is None:
            merged[aid] = dict(entry)
        elif previous.get("revision") != entry.get("revision"):
            raise CatalogConflictError(f"asset ID revision conflict: {aid}")
        # Same ID + same revision is an idempotent re-import.
    return [merged[aid] for aid in sorted(merged)]


def catalog_revision(entries: Iterable[dict]) -> str:
    rows = [
        {key: entry.get(key) for key in ("asset_id", "revision", "category", "slot", "pack_id", "compose_mode", "priority")}
        for entry in sorted(entries, key=lambda item: item["asset_id"])
    ]
    payload = json.dumps(rows, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return "catalog_" + hashlib.sha256(payload).hexdigest()[:16]


def _category(meta: dict) -> str:
    if meta.get("category"):
        return meta["category"]
    return {"headwear": "accessory", "back": "accessory"}.get(meta.get("slot"), meta.get("slot", "unknown"))


def _thumbnail(npz_path: Path, output_path: Path) -> None:
    """NPZの疎ボクセルから正面シルエットの局所プレビューを作る。"""
    with np.load(npz_path) as source:
        coords = source["coords"].astype(np.int32)
        mats = source["mat_id"].astype(np.uint8)
        spaces = source["space_id"].astype(np.uint8)
    image = Image.new("RGBA", (112, 112), (16, 20, 25, 255))
    draw = ImageDraw.Draw(image)
    if len(coords):
        body = coords[spaces == 0] if np.any(spaces == 0) else coords
        body_mats = mats[spaces == 0] if np.any(spaces == 0) else mats
        x_min, z_min = body[:, 0].min(), body[:, 2].min()
        x_max, z_max = body[:, 0].max(), body[:, 2].max()
        scale = min(90 / max(1, x_max - x_min + 1), 90 / max(1, z_max - z_min + 1))
        width = max(1, int(round((x_max - x_min + 1) * scale)))
        height = max(1, int(round((z_max - z_min + 1) * scale)))
        left, top = (112 - width) // 2, (112 - height) // 2
        colors = {
            1: (239, 193, 158, 255), 2: (77, 49, 45, 255), 3: (88, 82, 191, 255),
            4: (242, 232, 223, 255), 5: (171, 79, 87, 255), 6: (67, 116, 146, 255),
            7: (219, 174, 73, 255), 8: (115, 76, 49, 255), 9: (158, 170, 183, 255),
            10: (169, 119, 208, 255),
        }
        # 投影面での前面点を選び、パーツボクセルをNearest-neighborで描く。
        visible: dict[tuple[int, int], tuple[int, int]] = {}
        for coord, mat in zip(body, body_mats):
            key = (int(coord[0]), int(coord[2]))
            y = int(coord[1])
            if key not in visible or y < visible[key][0]:
                visible[key] = (y, int(mat))
        for (x, z), (_, mat) in visible.items():
            px = left + int(round((x - x_min) * scale))
            py = top + height - 1 - int(round((z - z_min) * scale))
            size = max(1, int(np.ceil(scale)))
            draw.rectangle((px, py, px + size - 1, py + size - 1), fill=colors.get(mat, colors[7]))
    output_path.parent.mkdir(parents=True, exist_ok=True)
    image.save(output_path, format="PNG", optimize=True)


def _write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def build_integrated_catalog(
    *,
    p2_parts_dir: Path,
    p2_runtime_manifest: Path,
    p2_bin_dir: Path,
    m1_parts_dir: Path,
    m1_vxparts_dir: Path,
    m1_original_parts_dir: Path,
    p3_bin_dir: Path,
    palette_path: Path,
    revisions_root: Path,
) -> dict[str, Any]:
    """P2の24素材を保持し、再生成したM1の76素材を新しいカタログrevisionへ追加する。"""
    p2_runtime = json.loads(Path(p2_runtime_manifest).read_text(encoding="utf-8"))
    p2_revisions = {item["asset_id"]: item["revision"] for item in p2_runtime.get("parts", [])}
    sources: list[tuple[Path, str, str, str | None]] = []
    for meta_path in sorted(Path(p2_parts_dir).rglob("*.meta.json")):
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
        aid = meta["asset_id"]
        if aid not in p2_revisions:
            raise CatalogConflictError(f"P2 asset is missing from preserved runtime manifest: {aid}")
        sources.append((meta_path, "p2_baseline", p2_revisions[aid], None))
    for meta_path in sorted(Path(m1_parts_dir).glob("*.meta.json")):
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
        aid = meta["asset_id"]
        category_dir = {"acc": "accessory", "face": "face", "hair": "hair", "outfit": "outfit"}.get(aid.split("_", 1)[0])
        if category_dir is None:
            raise CatalogConflictError(f"unsupported M1 asset namespace: {aid}")
        original_meta = Path(m1_original_parts_dir) / category_dir / "assets" / f"{aid}.meta.json"
        source_revision = json.loads(original_meta.read_text(encoding="utf-8")).get("revision") if original_meta.is_file() else None
        sources.append((meta_path, "masspack_m1", meta["revision"], source_revision))

    entries: list[dict] = []
    for meta_path, pack_id, revision, source_revision in sources:
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
        aid = meta["asset_id"]
        entry = {
            "asset_id": aid, "category": _category(meta), "slot": meta["slot"],
            "display_name": meta["display_name"], "pack_id": pack_id, "revision": revision,
            "source_revision": source_revision, "compose_mode": meta["compose_mode"],
            "priority": meta["priority"], "target_base_id": meta.get("target_base_id", "voxel_base3h_ref"),
            "target_base_revision": meta.get("target_base_revision", "73bfb56c720c"),
            "compatible_with": meta.get("compatible_with", []),
            "incompatible_with": meta.get("incompatible_with", meta.get("conflicts", {}).get("incompatible_assets", [])),
            "recommended_jobs": meta.get("recommended_jobs", []), "style_tags": meta.get("style_tags", meta.get("tags", [])),
            "silhouette_tags": meta.get("silhouette_tags", []), "interference_tags": meta.get("interference_tags", []),
            "stats": meta.get("stats", {}), "lifecycle_state": "approved", "review_state": "unreviewed",
            "spec_path": meta.get("spec_path"),
        }
        entries.append(entry)
    entries = merge_catalog_entries([], entries)
    if len(entries) != 100:
        raise CatalogConflictError(f"expected 100 unique assets, received {len(entries)}")

    catalog_rev = catalog_revision(entries)
    parent = Path(revisions_root).resolve()
    parent.mkdir(parents=True, exist_ok=True)
    final_dir = parent / catalog_rev
    if final_dir.exists():
        existing = json.loads((final_dir / "catalog.json").read_text(encoding="utf-8"))
        if existing.get("catalog_revision") != catalog_rev:
            raise CatalogConflictError("catalog revision directory exists with different content")
        return {"catalog_revision": catalog_rev, "catalog_dir": str(final_dir), "asset_count": len(entries), "reused": True}
    temp_dir = parent / f".{catalog_rev}.{uuid.uuid4().hex}.tmp"
    try:
        parts_out = temp_dir / "parts"
        thumbs_out = temp_dir / "thumbnails"
        runtime_parts_out = temp_dir / "runtime" / "parts"
        parts_out.mkdir(parents=True)
        runtime_parts_out.mkdir(parents=True)
        for entry, (meta_path, pack_id, revision, source_revision) in zip(entries, sorted(sources, key=lambda row: json.loads(row[0].read_text(encoding="utf-8"))["asset_id"])):
            aid = entry["asset_id"]
            meta = json.loads(meta_path.read_text(encoding="utf-8"))
            if source_revision:
                meta["source_revision"] = source_revision
                meta["legacy_revisions"] = sorted(set(meta.get("legacy_revisions", [])) | {source_revision})
            target_meta = parts_out / f"{aid}.meta.json"
            target_npz = parts_out / f"{aid}.npz"
            source_npz = meta_path.parent / meta["geometry_ref"]
            shutil.copy2(source_npz, target_npz)
            meta["geometry_ref"] = target_npz.name
            meta["revision"] = revision
            _write_json(target_meta, meta)
            thumb_path = thumbs_out / f"{aid}.png"
            _thumbnail(target_npz, thumb_path)
            entry["meta_path"] = f"parts/{target_meta.name}"
            entry["geometry_path"] = f"parts/{target_npz.name}"
            entry["thumbnail_path"] = f"thumbnails/{thumb_path.name}"

            source_bin = Path(p2_bin_dir) / f"{aid}.vxpart" if pack_id == "p2_baseline" else Path(m1_vxparts_dir) / f"{aid}.vxpart"
            if not source_bin.is_file():
                raise FileNotFoundError(f"runtime binary missing for {aid}: {source_bin}")
            shutil.copy2(source_bin, runtime_parts_out / source_bin.name)

        runtime_dir = temp_dir / "runtime"
        for filename in ("voxel_base3h_ref.vxbase", "voxel_base3h_ref.vxskel", "voxel_base3h_ref.vxanim"):
            shutil.copy2(Path(p3_bin_dir) / filename, runtime_dir / filename)
        shutil.copy2(palette_path, temp_dir / "palette.json")
        revisions = {
            "base_revision": p2_runtime["revisions"]["base_revision"],
            "skeleton_revision": p2_runtime["revisions"]["skeleton_revision"],
            "animation_revision": p2_runtime["revisions"]["animation_revision"],
            "palette_revision": p2_runtime["revisions"]["palette_revision"],
            "catalog_revision": catalog_rev,
            "binary_format_version": "vxbin_v1.0",
            "generator_version": p2_runtime["revisions"].get("generator_version", "npc_gen_p2.1.0_pcg32"),
        }
        runtime_manifest = {
            "binary_format_version": "vxbin_v1.0", "revisions": revisions,
            "base_bin": "voxel_base3h_ref.vxbase", "skeleton_bin": "voxel_base3h_ref.vxskel",
            "animation_bin": "voxel_base3h_ref.vxanim",
            "parts": [
                {"asset_id": item["asset_id"], "bin": f"parts/{item['asset_id']}.vxpart", "revision": item["revision"],
                 "incompatible_assets": item["incompatible_with"]}
                for item in entries
            ],
        }
        _write_json(runtime_dir / "runtime_manifest.json", runtime_manifest)
        _write_json(temp_dir / "catalog.json", {"schema_version": "1.1.0", "catalog_revision": catalog_rev,
                                                    "asset_count": len(entries), "assets": entries})
        _write_json(temp_dir / "lifecycle.json", {"schema_version": "1.0.0", "assets": {
            item["asset_id"]: {"state": "approved", "pack_id": item["pack_id"], "revision": item["revision"],
                               "review_state": "unreviewed", "decision_reason": "M1.1 integration; machine validation pending" if item["pack_id"] == "masspack_m1" else "P2 baseline retained"}
            for item in entries
        }})
        os.replace(temp_dir, final_dir)
        pointer = parent.parent / "current.json"
        pointer_tmp = pointer.with_suffix(".tmp")
        _write_json(pointer_tmp, {"catalog_revision": catalog_rev, "catalog_dir": f"revisions/{catalog_rev}"})
        os.replace(pointer_tmp, pointer)
    except Exception:
        shutil.rmtree(temp_dir, ignore_errors=True)
        raise
    return {"catalog_revision": catalog_rev, "catalog_dir": str(final_dir), "asset_count": len(entries), "reused": False}


def build_staged_catalog(
    *,
    staged_parts_dir: Path,
    output_root: Path,
    pack_id: str,
    archive_sha256: str,
) -> dict[str, Any]:
    """検証済み生成物から、正式カタログを変更せずWeb確認用カタログを作る。"""
    if len(archive_sha256) != 64 or any(char not in "0123456789abcdef" for char in archive_sha256.lower()):
        raise ValueError("archive_sha256 must be a 64-character hexadecimal digest")
    sources = sorted(Path(staged_parts_dir).glob("*.meta.json"))
    if not sources:
        raise ValueError("staged build contains no part metadata")
    entries: list[dict[str, Any]] = []
    for meta_path in sources:
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
        aid = meta.get("asset_id")
        if not isinstance(aid, str) or not aid or meta_path.name != f"{aid}.meta.json":
            raise CatalogConflictError(f"staged metadata filename/asset_id mismatch: {meta_path.name}")
        geometry_source = (meta_path.parent / meta.get("geometry_ref", "")).resolve()
        if not geometry_source.is_relative_to(Path(staged_parts_dir).resolve()) or not geometry_source.is_file():
            raise CatalogConflictError(f"staged geometry is missing or escapes the parts directory: {aid}")
        entries.append({
            "asset_id": aid, "category": _category(meta), "slot": meta["slot"],
            "display_name": meta.get("display_name", aid), "pack_id": pack_id,
            "revision": meta.get("revision"), "source_revision": meta.get("source_revision"),
            "compose_mode": meta["compose_mode"], "priority": meta["priority"],
            "target_base_id": meta.get("target_base_id", "voxel_base3h_ref"),
            "target_base_revision": meta.get("target_base_revision"),
            "compatible_with": meta.get("compatible_with", []),
            "incompatible_with": meta.get("incompatible_with", meta.get("conflicts", {}).get("incompatible_assets", [])),
            "recommended_jobs": meta.get("recommended_jobs", []),
            "style_tags": meta.get("style_tags", meta.get("tags", [])),
            "silhouette_tags": meta.get("silhouette_tags", []),
            "interference_tags": meta.get("interference_tags", []), "stats": meta.get("stats", {}),
            "lifecycle_state": "staged", "review_state": "unreviewed",
            "meta_path": f"parts/{aid}.meta.json", "geometry_path": f"parts/{aid}.npz",
            "thumbnail_path": f"thumbnails/{aid}.png", "spec_path": meta.get("spec_path"),
        })
    entries = merge_catalog_entries([], entries)
    stage_revision = catalog_revision(entries)
    staged_id = f"{archive_sha256[:16]}_{stage_revision.removeprefix('catalog_')}"
    root = Path(output_root).resolve()
    root.mkdir(parents=True, exist_ok=True)
    final_dir = root / staged_id
    if final_dir.exists():
        existing = json.loads((final_dir / "catalog.json").read_text(encoding="utf-8"))
        if existing.get("catalog_revision") != stage_revision:
            raise CatalogConflictError("staged catalog directory exists with different content")
        return {"catalog_revision": stage_revision, "catalog_dir": str(final_dir),
                "asset_count": len(entries), "reused": True}
    temp_dir = root / f".{staged_id}.{uuid.uuid4().hex}.tmp"
    try:
        parts_out = temp_dir / "parts"
        thumbs_out = temp_dir / "thumbnails"
        parts_out.mkdir(parents=True)
        for entry, meta_path in zip(entries, sorted(sources, key=lambda path: json.loads(path.read_text(encoding="utf-8"))["asset_id"])):
            aid = entry["asset_id"]
            meta = json.loads(meta_path.read_text(encoding="utf-8"))
            geometry_source = meta_path.parent / meta["geometry_ref"]
            geometry_target = parts_out / f"{aid}.npz"
            meta_target = parts_out / f"{aid}.meta.json"
            shutil.copy2(geometry_source, geometry_target)
            meta["geometry_ref"] = geometry_target.name
            _write_json(meta_target, meta)
            _thumbnail(geometry_target, thumbs_out / f"{aid}.png")
        _write_json(temp_dir / "catalog.json", {
            "schema_version": "1.1.0", "catalog_revision": stage_revision,
            "archive_sha256": archive_sha256.lower(), "pack_id": pack_id,
            "asset_count": len(entries), "assets": entries,
        })
        os.replace(temp_dir, final_dir)
    except Exception:
        shutil.rmtree(temp_dir, ignore_errors=True)
        raise
    return {"catalog_revision": stage_revision, "catalog_dir": str(final_dir),
            "asset_count": len(entries), "reused": False}


def promote_staged_assets(
    *,
    catalog_root: Path,
    staged_parts_dir: Path,
    staged_vxparts_dir: Path,
    pack_id: str,
    asset_ids: list[str] | None = None,
) -> dict[str, Any]:
    """承認済みローカル生成結果を新しい不変catalog revisionへ追加する。"""
    catalog_root = Path(catalog_root).resolve()
    pointer_path = catalog_root / "current.json"
    pointer = json.loads(pointer_path.read_text(encoding="utf-8"))
    current_dir = (catalog_root / pointer["catalog_dir"]).resolve()
    current = json.loads((current_dir / "catalog.json").read_text(encoding="utf-8"))
    current_by_id = {entry["asset_id"]: dict(entry) for entry in current["assets"]}
    staged = sorted(Path(staged_parts_dir).glob("*.meta.json"))
    selected_ids = set(asset_ids) if asset_ids else None
    additions: list[dict] = []
    for meta_path in staged:
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
        aid = meta["asset_id"]
        if selected_ids is not None and aid not in selected_ids:
            continue
        revision = meta.get("revision")
        existing = current_by_id.get(aid)
        if existing:
            if existing.get("revision") == revision:
                continue
            raise CatalogConflictError(f"asset ID revision conflict during approval: {aid}")
        additions.append({
            "asset_id": aid, "category": _category(meta), "slot": meta["slot"],
            "display_name": meta["display_name"], "pack_id": pack_id, "revision": revision,
            "source_revision": meta.get("source_revision"), "compose_mode": meta["compose_mode"],
            "priority": meta["priority"], "target_base_id": meta.get("target_base_id", "voxel_base3h_ref"),
            "target_base_revision": meta.get("target_base_revision"),
            "compatible_with": meta.get("compatible_with", []),
            "incompatible_with": meta.get("incompatible_with", meta.get("conflicts", {}).get("incompatible_assets", [])),
            "recommended_jobs": meta.get("recommended_jobs", []), "style_tags": meta.get("style_tags", meta.get("tags", [])),
            "silhouette_tags": meta.get("silhouette_tags", []), "interference_tags": meta.get("interference_tags", []),
            "stats": meta.get("stats", {}), "lifecycle_state": "approved", "review_state": "unreviewed",
            "spec_path": meta.get("spec_path"), "meta_path": f"parts/{aid}.meta.json",
            "geometry_path": f"parts/{aid}.npz", "thumbnail_path": f"thumbnails/{aid}.png",
        })
    if selected_ids is not None:
        found_ids = {json.loads(path.read_text(encoding="utf-8"))["asset_id"] for path in staged}
        missing = selected_ids - found_ids
        if missing:
            raise CatalogConflictError(f"staged asset IDs were not built: {', '.join(sorted(missing))}")
    if not additions:
        return {"catalog_revision": current["catalog_revision"], "asset_count": len(current_by_id), "added": [], "changed": False}

    entries = merge_catalog_entries(current_by_id.values(), additions)
    new_revision = catalog_revision(entries)
    revisions_dir = catalog_root / "revisions"
    final_dir = revisions_dir / new_revision
    if final_dir.exists():
        raise CatalogConflictError(f"catalog revision already exists: {new_revision}")
    temp_dir = revisions_dir / f".{new_revision}.{uuid.uuid4().hex}.tmp"
    try:
        shutil.copytree(current_dir, temp_dir)
        parts_out = temp_dir / "parts"
        thumbs_out = temp_dir / "thumbnails"
        bins_out = temp_dir / "runtime" / "parts"
        thumbs_out.mkdir(parents=True, exist_ok=True)
        for meta_path in staged:
            meta = json.loads(meta_path.read_text(encoding="utf-8"))
            aid = meta["asset_id"]
            if aid not in {entry["asset_id"] for entry in additions}:
                continue
            geometry_source = meta_path.parent / meta["geometry_ref"]
            meta_target = parts_out / f"{aid}.meta.json"
            geometry_target = parts_out / f"{aid}.npz"
            shutil.copy2(geometry_source, geometry_target)
            meta["geometry_ref"] = geometry_target.name
            _write_json(meta_target, meta)
            _thumbnail(geometry_target, thumbs_out / f"{aid}.png")
            binary_source = Path(staged_vxparts_dir) / f"{aid}.vxpart"
            if not binary_source.is_file():
                raise FileNotFoundError(f"runtime binary missing for staged asset {aid}")
            shutil.copy2(binary_source, bins_out / binary_source.name)
        for entry in additions:
            current_by_id[entry["asset_id"]] = entry
        runtime_path = temp_dir / "runtime" / "runtime_manifest.json"
        runtime = json.loads(runtime_path.read_text(encoding="utf-8"))
        runtime["revisions"]["catalog_revision"] = new_revision
        runtime["parts"] = [
            {"asset_id": entry["asset_id"], "bin": f"parts/{entry['asset_id']}.vxpart", "revision": entry["revision"],
             "incompatible_assets": entry["incompatible_with"]}
            for entry in entries
        ]
        _write_json(runtime_path, runtime)
        _write_json(temp_dir / "catalog.json", {"schema_version": "1.1.0", "catalog_revision": new_revision,
                                                  "asset_count": len(entries), "assets": entries})
        lifecycle_path = temp_dir / "lifecycle.json"
        lifecycle = json.loads(lifecycle_path.read_text(encoding="utf-8"))
        for entry in additions:
            lifecycle["assets"][entry["asset_id"]] = {
                "state": "approved", "pack_id": pack_id, "revision": entry["revision"],
                "review_state": "unreviewed", "decision_reason": "approved by asset intake CLI",
            }
        _write_json(lifecycle_path, lifecycle)
        os.replace(temp_dir, final_dir)
        history_path = catalog_root / "history.json"
        history = json.loads(history_path.read_text(encoding="utf-8")) if history_path.exists() else {"schema_version": "1.0.0", "revisions": []}
        for revision in (current["catalog_revision"], new_revision):
            if revision not in history["revisions"]:
                history["revisions"].append(revision)
        _write_json(history_path, history)
        pointer_tmp = pointer_path.with_suffix(".tmp")
        _write_json(pointer_tmp, {"catalog_revision": new_revision, "catalog_dir": f"revisions/{new_revision}"})
        os.replace(pointer_tmp, pointer_path)
    except Exception:
        shutil.rmtree(temp_dir, ignore_errors=True)
        raise
    return {"catalog_revision": new_revision, "asset_count": len(entries),
            "added": [entry["asset_id"] for entry in additions], "changed": True}
