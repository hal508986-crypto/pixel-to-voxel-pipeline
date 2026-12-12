"""ZIP素材パックの非実行・安全検査と検証用展開。"""
from __future__ import annotations

import hashlib
import json
import os
import stat
import zipfile
from pathlib import Path, PurePosixPath
from typing import Any


class PackValidationError(ValueError):
    """納品ZIPを安全に受け入れられない場合のエラー。"""


MAX_FILES = 10_000
MAX_TOTAL_UNCOMPRESSED = 512 * 1024 * 1024
MAX_SINGLE_FILE = 128 * 1024 * 1024
MAX_COMPRESSION_RATIO = 500


def _normalize_member_name(name: str) -> str:
    if "\x00" in name:
        raise PackValidationError("path contains NUL")
    normalized = name.replace("\\", "/")
    path = PurePosixPath(normalized)
    if not normalized or path.is_absolute() or any(part in ("", ".", "..") for part in path.parts):
        raise PackValidationError(f"unsafe path: {name!r}")
    if path.parts and (":" in path.parts[0] or path.parts[0].startswith("~")):
        raise PackValidationError(f"unsafe path: {name!r}")
    return path.as_posix()


def inspect_zip(
    zip_path: Path,
    *,
    max_files: int = MAX_FILES,
    max_uncompressed_bytes: int = MAX_TOTAL_UNCOMPRESSED,
    max_single_file_bytes: int = MAX_SINGLE_FILE,
    max_compression_ratio: int = MAX_COMPRESSION_RATIO,
) -> dict[str, Any]:
    """ZIP中央ディレクトリを検査する。ファイル内容は実行せず、パスと容量だけを調べる。"""
    zip_path = Path(zip_path)
    if not zip_path.is_file():
        raise PackValidationError("ZIP file does not exist")
    digest = hashlib.sha256()
    with zip_path.open("rb") as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(chunk)

    entries: list[dict[str, Any]] = []
    names: set[str] = set()
    total = 0
    try:
        with zipfile.ZipFile(zip_path) as archive:
            files = [entry for entry in archive.infolist() if not entry.is_dir()]
            if len(files) > max_files:
                raise PackValidationError(f"too many files: {len(files)}")
            for entry in archive.infolist():
                normalized = _normalize_member_name(entry.filename.rstrip("/"))
                mode = (entry.external_attr >> 16) & 0o170000
                if mode == stat.S_IFLNK:
                    raise PackValidationError(f"symbolic links are not allowed: {entry.filename}")
                if entry.flag_bits & 0x1:
                    raise PackValidationError(f"encrypted entries are not supported: {entry.filename}")
                key = normalized.casefold()
                if key in names:
                    raise PackValidationError(f"duplicate normalized path: {normalized}")
                names.add(key)
                if entry.is_dir():
                    continue
                if entry.file_size > max_single_file_bytes:
                    raise PackValidationError(f"file exceeds size limit: {normalized}")
                total += entry.file_size
                if total > max_uncompressed_bytes:
                    raise PackValidationError("archive exceeds uncompressed size limit")
                ratio = entry.file_size / max(entry.compress_size, 1)
                if entry.file_size > 1024 * 1024 and ratio > max_compression_ratio:
                    raise PackValidationError(f"suspicious compression ratio: {normalized}")
                entries.append({"path": normalized, "size_bytes": entry.file_size, "compressed_bytes": entry.compress_size})
    except (zipfile.BadZipFile, OSError) as exc:
        raise PackValidationError(f"invalid ZIP: {exc}") from exc
    return {
        "archive_sha256": digest.hexdigest(),
        "file_count": len(entries),
        "uncompressed_bytes": total,
        "entries": entries,
    }


def safe_extract(zip_path: Path, destination: Path, *, info: dict[str, Any] | None = None) -> Path:
    """ZIPを検査後に展開する。各出力ファイルを新規作成し、既存ファイルを上書きしない。"""
    inspected = info or inspect_zip(zip_path)
    if inspected["archive_sha256"] != inspect_zip(zip_path)["archive_sha256"]:
        raise PackValidationError("archive changed after inspection")
    root = Path(destination).resolve()
    root.mkdir(parents=True, exist_ok=True)
    expected = {item["path"] for item in inspected["entries"]}
    try:
        with zipfile.ZipFile(zip_path) as archive:
            for entry in archive.infolist():
                normalized = _normalize_member_name(entry.filename.rstrip("/"))
                target = (root / Path(*PurePosixPath(normalized).parts)).resolve()
                if os.path.commonpath((str(root), str(target))) != str(root):
                    raise PackValidationError(f"path escapes destination: {normalized}")
                if entry.is_dir():
                    target.mkdir(parents=True, exist_ok=True)
                    continue
                if normalized not in expected:
                    raise PackValidationError(f"archive changed after inspection: {normalized}")
                target.parent.mkdir(parents=True, exist_ok=True)
                with archive.open(entry, "r") as source, target.open("xb") as output:
                    copied = 0
                    for chunk in iter(lambda: source.read(1024 * 1024), b""):
                        copied += len(chunk)
                        if copied > entry.file_size or copied > MAX_SINGLE_FILE:
                            raise PackValidationError(f"entry size changed during extraction: {normalized}")
                        output.write(chunk)
                    if copied != entry.file_size:
                        raise PackValidationError(f"entry size mismatch: {normalized}")
    except (zipfile.BadZipFile, OSError) as exc:
        raise PackValidationError(f"ZIP extraction failed: {exc}") from exc
    return root


def validate_pack(zip_path: Path, *, expected_revisions: dict[str, str] | None = None) -> dict[str, Any]:
    """マニフェストのSHA-256、サイズ、基準revisionを照合する。納品コードは実行しない。"""
    summary = inspect_zip(zip_path)
    with zipfile.ZipFile(zip_path) as archive:
        manifest_paths = [item["path"] for item in summary["entries"] if item["path"].endswith("/manifest.json") or item["path"] == "manifest.json"]
        if len(manifest_paths) != 1:
            raise PackValidationError("exactly one package manifest.json is required")
        manifest_path = manifest_paths[0]
        manifest = json.loads(archive.read(manifest_path).decode("utf-8"))
        root_prefix = manifest_path.rpartition("/")[0]
        listed = manifest.get("files")
        if not isinstance(listed, list) or not listed:
            raise PackValidationError("manifest.files must be a non-empty array")
        expected_files = {item["path"]: item for item in listed if isinstance(item, dict) and isinstance(item.get("path"), str)}
        if len(expected_files) != len(listed):
            raise PackValidationError("manifest contains duplicate or invalid file entries")
        for relative_path, item in expected_files.items():
            normalized = _normalize_member_name(relative_path)
            archive_path = f"{root_prefix}/{normalized}" if root_prefix else normalized
            try:
                payload = archive.read(archive_path)
            except KeyError as exc:
                raise PackValidationError(f"manifest file missing from ZIP: {relative_path}") from exc
            if len(payload) != item.get("size_bytes") or hashlib.sha256(payload).hexdigest() != item.get("sha256"):
                raise PackValidationError(f"manifest hash or size mismatch: {relative_path}")
        expected_revisions = expected_revisions or {}
        actual_revisions = manifest.get("revisions", {})
        for name, expected in expected_revisions.items():
            if actual_revisions.get(name) != expected:
                raise PackValidationError(f"revision mismatch: {name}")
        total = sum(int(item["size_bytes"]) for item in expected_files.values())
        if manifest.get("total_bytes") not in (None, total):
            raise PackValidationError("manifest total_bytes mismatch")
        # The manifest cannot safely hash itself; support total_files with and without that entry.
        if manifest.get("total_files") not in (None, len(expected_files), len(expected_files) + 1):
            raise PackValidationError("manifest total_files mismatch")
    return {**summary, "manifest_path": manifest_path, "manifest": manifest, "verified_manifest_files": len(expected_files)}
