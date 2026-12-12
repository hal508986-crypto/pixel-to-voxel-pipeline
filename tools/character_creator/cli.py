"""安全な量産素材パック受入CLI。納品コードは自動実行しない。"""
from __future__ import annotations

import argparse
import hashlib
import io
import json
import shutil
import sys
import zipfile
from pathlib import Path
from typing import Any

import jsonschema
import numpy as np

from tools.character_creator.catalog import CatalogConflictError, build_staged_catalog, promote_staged_assets
from tools.character_creator.intake import PackValidationError, inspect_zip, safe_extract, validate_pack
from tools.character_creator.lifecycle import LifecycleError, _read as read_registry, register_pack, rollback_catalog, transition_pack
from tools.character_creator.lifecycle import _atomic_json
from tools.character_creator.rebuild import audit_generator_source, rebuild_specs

REPO_ROOT = Path(__file__).resolve().parents[2]
DATA_ROOT = REPO_ROOT / "outputs" / "character_creator"
PACKS_ROOT = DATA_ROOT / "packs"
REGISTRY_PATH = DATA_ROOT / "packs.json"
CATALOG_ROOT = REPO_ROOT / "assets" / "character_creator" / "catalog"
CURRENT_P2_MANIFEST = REPO_ROOT / "research" / "p3_crowd" / "fixtures" / "bin" / "runtime_manifest.json"
M1_TRUSTED_GENERATORS = REPO_ROOT / "research" / "masspack_m1" / "generators"
ASSET_SCHEMA_PATH = REPO_ROOT / "research" / "masspack_m1" / "schemas" / "asset_spec.schema.json"


def _print(value: Any) -> None:
    print(json.dumps(value, ensure_ascii=False, indent=2, default=str))


def _extract_manifest_member(zip_path: Path, relative: str) -> bytes:
    with zipfile.ZipFile(zip_path) as archive:
        normalized = relative.replace("\\", "/")
        names = [name for name in archive.namelist() if name.replace("\\", "/").endswith("/" + normalized) or name.replace("\\", "/") == normalized]
        if len(names) != 1:
            raise PackValidationError(f"expected one {relative} in ZIP")
        return archive.read(names[0])


def _npz_arrays_equal(left: bytes, right: bytes) -> bool:
    """NPZのZIP圧縮差ではなく、格納された配列の内容を比較する。"""
    try:
        with np.load(io.BytesIO(left), allow_pickle=False) as left_arrays:
            with np.load(io.BytesIO(right), allow_pickle=False) as right_arrays:
                if set(left_arrays.files) != set(right_arrays.files):
                    return False
                return all(
                    left_arrays[name].dtype == right_arrays[name].dtype
                    and left_arrays[name].shape == right_arrays[name].shape
                    and np.array_equal(left_arrays[name], right_arrays[name])
                    for name in left_arrays.files
                )
    except (OSError, ValueError, KeyError, zipfile.BadZipFile):
        return False


def validate_submission(zip_path: Path) -> dict[str, Any]:
    info = validate_pack(zip_path)
    manifest = info["manifest"]
    p2_runtime = json.loads(CURRENT_P2_MANIFEST.read_text(encoding="utf-8"))
    base_expected = p2_runtime["revisions"]["base_revision"]
    value = manifest.get("revisions", {}).get("base_revision", "")
    if not value or not base_expected.startswith(value):
        raise PackValidationError("formal reference revision mismatch: base_revision")
    for name, key in (("baseline/voxel_base3h_ref.vxskel", "voxel_base3h_ref.vxskel"),
                      ("baseline/voxel_base3h_ref.vxanim", "voxel_base3h_ref.vxanim"),
                      ("baseline/voxel_base3h_ref.vxbase", "voxel_base3h_ref.vxbase")):
        donor_bytes = _extract_manifest_member(zip_path, name)
        current_bytes = (REPO_ROOT / "research" / "p3_crowd" / "fixtures" / "bin" / key).read_bytes()
        if hashlib.sha256(donor_bytes).digest() != hashlib.sha256(current_bytes).digest():
            raise PackValidationError(f"formal base/skeleton/animation binary differs: {name}")
    palette_bytes = _extract_manifest_member(zip_path, "configs/palette.json")
    local_palette = (REPO_ROOT / "research" / "p3_crowd" / "configs" / "palette.json").read_bytes()
    if hashlib.sha256(palette_bytes).digest() != hashlib.sha256(local_palette).digest():
        raise PackValidationError("palette definition differs from the formal 256x1 palette")

    schema_bytes = _extract_manifest_member(zip_path, "schemas/asset_spec.schema.json")
    schema = json.loads(schema_bytes.decode("utf-8"))
    jsonschema.Draft202012Validator.check_schema(schema)
    spec_paths = [item["path"] for item in info["entries"] if item["path"].replace("\\", "/").endswith(".spec.json")]
    ids: list[str] = []
    with zipfile.ZipFile(zip_path) as archive:
        for relative in spec_paths:
            payload = _extract_manifest_member(zip_path, relative)
            instance = json.loads(payload.decode("utf-8"))
            jsonschema.validate(instance, schema)
            ids.append(instance["asset_id"])
    if len(ids) != len(set(ids)):
        raise PackValidationError("duplicate asset IDs in package specs")

    catalog_pointer = CATALOG_ROOT / "current.json"
    catalog_entries: dict[str, dict] = {}
    catalog_dir = None
    if catalog_pointer.is_file():
        pointer = json.loads(catalog_pointer.read_text(encoding="utf-8"))
        catalog_dir = CATALOG_ROOT / pointer["catalog_dir"]
        catalog_path = catalog_dir / "catalog.json"
        catalog = json.loads(catalog_path.read_text(encoding="utf-8"))
        catalog_entries = {entry["asset_id"]: entry for entry in catalog["assets"]}
    conflicts = sorted(set(catalog_entries) & set(ids))
    identical_ids: list[str] = []
    if conflicts and catalog_dir is not None:
        with zipfile.ZipFile(zip_path) as archive:
            archive_names = {name.replace("\\", "/"): name for name in archive.namelist()}
            spec_by_id = {}
            for relative in spec_paths:
                candidates = [name for name in archive_names if name.endswith("/" + relative) or name == relative]
                if len(candidates) == 1:
                    spec_by_id[json.loads(archive.read(archive_names[candidates[0]]).decode("utf-8"))["asset_id"]] = json.loads(archive.read(archive_names[candidates[0]]).decode("utf-8"))
            for aid in list(conflicts):
                entry = catalog_entries[aid]
                canonical_source = entry.get("spec_path")
                current_spec_path = (REPO_ROOT / canonical_source).resolve() if canonical_source else None
                spec_matches = False
                if current_spec_path and current_spec_path.is_relative_to(REPO_ROOT) and current_spec_path.is_file() and aid in spec_by_id:
                    spec_matches = json.dumps(json.loads(current_spec_path.read_text(encoding="utf-8")), sort_keys=True, ensure_ascii=False, separators=(",", ":")) == json.dumps(spec_by_id[aid], sort_keys=True, ensure_ascii=False, separators=(",", ":"))
                incoming_npz = []
                for path_name, archive_name in archive_names.items():
                    if path_name.endswith(f"/{aid}.npz"):
                        incoming_npz.append(archive.read(archive_name))
                current_npz_path = (catalog_dir / entry.get("geometry_path", "")).resolve()
                geometry_matches = (
                    current_npz_path.is_relative_to(catalog_dir.resolve())
                    and current_npz_path.is_file()
                    and any(_npz_arrays_equal(data, current_npz_path.read_bytes()) for data in incoming_npz)
                )
                if spec_matches and geometry_matches:
                    identical_ids.append(aid)
                    conflicts.remove(aid)
    report = {
        **{key: info[key] for key in ("archive_sha256", "file_count", "uncompressed_bytes", "manifest_path", "verified_manifest_files")},
        "pack_id": manifest["package_name"], "asset_spec_count": len(ids), "asset_ids": sorted(ids),
        "reference_revisions_match": True, "palette_bytes_match": True,
        "existing_asset_id_conflicts": conflicts,
        "idempotent_asset_ids": sorted(identical_ids),
        "exact_archive_already_registered": info["archive_sha256"] in read_registry(REGISTRY_PATH).get("packs", {}),
        "generator_execution": "not executed; static review required before any new code is run",
    }
    if conflicts and not report["exact_archive_already_registered"]:
        raise PackValidationError(f"asset ID conflict with approved catalog: {', '.join(conflicts[:20])}")
    return report


def _package_root_for(source_dir: Path, manifest_path: str) -> Path:
    prefix = manifest_path.rpartition("/")[0]
    root = source_dir / Path(*prefix.split("/")) if prefix else source_dir
    if not (root / "manifest.json").is_file():
        raise PackValidationError("staged package root is incomplete")
    return root


def _stage(args) -> None:
    info = inspect_zip(args.zip)
    registry = read_registry(REGISTRY_PATH)
    existing = registry.get("packs", {}).get(info["archive_sha256"])
    if existing:
        _print({"status": "duplicate_ignored", "state": existing["state"], "pack_id": existing["pack_id"],
                "archive_sha256": info["archive_sha256"]})
        return
    report = validate_submission(args.zip)
    pack_id = report["pack_id"]
    pack_dir = PACKS_ROOT / report["archive_sha256"]
    source = pack_dir / "source"
    source.mkdir(parents=True, exist_ok=False)
    info = inspect_zip(args.zip)
    safe_extract(args.zip, source, info=info)
    package_root = _package_root_for(source, report["manifest_path"])
    audit_results = [audit_generator_source(path) for path in sorted((package_root / "generators").glob("*.py"))]
    report["generator_static_audit"] = audit_results
    report["safe_generator_files"] = sum(item["safe_to_execute"] for item in audit_results)
    report["source_directory"] = str(package_root.relative_to(DATA_ROOT))
    report["created_at"] = __import__("time").strftime("%Y-%m-%dT%H:%M:%SZ", __import__("time").gmtime())
    registration = register_pack(REGISTRY_PATH, {
        "pack_id": pack_id, "archive_sha256": report["archive_sha256"], "asset_ids": report["asset_ids"],
        "source_directory": report["source_directory"], "verified_manifest_files": report["verified_manifest_files"],
        "created_at": report["created_at"],
    })
    record = registration["record"]
    transition_pack(REGISTRY_PATH, report["archive_sha256"], "staged", reason="ZIP safety, manifest hashes, schemas and reference revisions passed; code remains unexecuted")
    _print({"status": "staged", "pack_id": pack_id, "archive_sha256": report["archive_sha256"],
            "asset_count": len(report["asset_ids"]), "source_directory": record["source_directory"],
            "generator_code_executed": False})


def _find_pack(archive_sha256: str | None, pack_id: str | None) -> tuple[str, dict]:
    registry = read_registry(REGISTRY_PATH).get("packs", {})
    rows = [(digest, item) for digest, item in registry.items()
            if (archive_sha256 is None or digest == archive_sha256) and (pack_id is None or item.get("pack_id") == pack_id)]
    if not rows:
        raise LifecycleError("pack is not registered")
    return rows[-1]


def require_candidate_reviews(reviews_path: Path, asset_ids: list[str]) -> None:
    """視覚確認済みの採用候補だけを正式カタログへ進める。"""
    reviews = json.loads(reviews_path.read_text(encoding="utf-8")) if Path(reviews_path).is_file() else {}
    states = reviews.get("assets", {})
    missing = [aid for aid in asset_ids if states.get(aid, {}).get("state") != "candidate"
               or states.get(aid, {}).get("checked") is not True]
    if missing:
        raise LifecycleError(f"visual review must be checked as candidate before approval: {', '.join(sorted(missing))}")


def _trusted_m1_code(source_root: Path) -> dict[str, Any]:
    source_generators = source_root / "generators"
    checks = []
    for trusted in sorted(M1_TRUSTED_GENERATORS.glob("*.py")):
        donor = source_generators / trusted.name
        if not donor.is_file() or donor.read_bytes() != trusted.read_bytes():
            raise PackValidationError(f"unreviewed or changed generator source: {trusted.name}")
        checks.append(audit_generator_source(trusted))
    failures = [item for item in checks if not item["safe_to_execute"]]
    if failures:
        raise PackValidationError(f"trusted generator static audit failed: {failures}")
    for path in ("asset_io.py", "base_ref.py", "palette.py", "sculpt_lib.py"):
        donor = source_generators / "core" / path
        trusted = REPO_ROOT / "research" / "p3_crowd" / "scripts" / "core" / path
        if not donor.is_file() or donor.read_bytes() != trusted.read_bytes():
            raise PackValidationError(f"the package contains a modified shared generator core: {path}")
    return {"source_modules_match_trusted_copy": True, "files_static_audited": len(checks)}


def _rebuild(args) -> None:
    digest, record = _find_pack(args.archive_sha256, args.pack_id)
    if args.asset_id and args.category:
        raise PackValidationError("select either --asset-id or --category, not both")
    if args.asset_id and args.asset_id not in record.get("asset_ids", []):
        raise PackValidationError(f"asset ID is not part of this pack: {args.asset_id}")
    pack_root = DATA_ROOT / record["source_directory"]
    source_root = pack_root
    if not (source_root / "categories").is_dir():
        raise PackValidationError("this CLI rebuild adapter currently accepts the M1 declarative category layout")
    code_audit = _trusted_m1_code(source_root)
    spec_paths = sorted((source_root / "categories").glob("*/specs/*.spec.json"))
    if args.asset_id:
        spec_paths = [path for path in spec_paths if path.name == f"{args.asset_id}.spec.json"]
    elif args.category:
        spec_paths = [path for path in spec_paths if path.parent.parent.name == args.category]
    if not spec_paths:
        raise PackValidationError("no matching asset specs were found")
    spec_hash = hashlib.sha256()
    for path in spec_paths:
        spec_hash.update(path.name.encode("utf-8")); spec_hash.update(path.read_bytes())
    output_root = PACKS_ROOT / digest / "built" / spec_hash.hexdigest()[:20]
    if output_root.exists() and list((output_root / "parts").glob("*.meta.json")):
        result = list((output_root / "parts").glob("*.meta.json"))
        rebuilt = {"asset_count": len(result), "output_directory": str(output_root.relative_to(DATA_ROOT)), "reused": True}
    else:
        items = rebuild_specs(
            source_root, output_root, repo_root=REPO_ROOT,
            generator_root=M1_TRUSTED_GENERATORS,
            category=args.category, asset_id=args.asset_id,
        )
        rebuilt = {"asset_count": len(items), "output_directory": str(output_root.relative_to(DATA_ROOT)), "reused": False}
    staged = build_staged_catalog(
        staged_parts_dir=output_root / "parts", output_root=DATA_ROOT / "staged",
        pack_id=record["pack_id"], archive_sha256=digest,
    )
    registry = read_registry(REGISTRY_PATH)
    registry["packs"][digest]["build_directory"] = rebuilt["output_directory"]
    registry["packs"][digest]["build_result"] = rebuilt
    registry["packs"][digest]["staging_directory"] = str(Path(staged["catalog_dir"]).relative_to(DATA_ROOT))
    registry["packs"][digest]["staging_catalog_revision"] = staged["catalog_revision"]
    registry_path = REGISTRY_PATH
    registry_path.parent.mkdir(parents=True, exist_ok=True)
    _atomic_json(registry_path, registry)
    _print({"status": "rebuilt", "pack_id": record["pack_id"], **rebuilt, "staged_catalog": staged,
            "code_audit": code_audit,
            "donor_code_executed": False, "regeneration_source": ".spec.json files"})


def _preview(args) -> None:
    digest, record = _find_pack(args.archive_sha256, args.pack_id)
    if not record.get("build_directory"):
        raise LifecycleError("run rebuild before preview")
    built_dir = DATA_ROOT / record["build_directory"]
    if args.asset_id not in record.get("asset_ids", []):
        raise PackValidationError(f"asset ID is not part of this pack: {args.asset_id}")
    pointer = json.loads((CATALOG_ROOT / "current.json").read_text(encoding="utf-8"))
    catalog_dir = CATALOG_ROOT / pointer["catalog_dir"]
    merged_parts = PACKS_ROOT / digest / "preview_parts" / Path(record["build_directory"]).name
    if not merged_parts.exists():
        shutil.copytree(catalog_dir / "parts", merged_parts)
        for staged_meta in (built_dir / "parts").glob("*.meta.json"):
            meta = json.loads(staged_meta.read_text(encoding="utf-8"))
            aid = meta["asset_id"]
            destination = merged_parts / staged_meta.name
            if destination.exists():
                destination.unlink()
            shutil.copy2(staged_meta, destination)
            npz = staged_meta.parent / meta["geometry_ref"]
            old_npz = merged_parts / f"{aid}.npz"
            if old_npz.exists():
                old_npz.unlink()
            shutil.copy2(npz, old_npz)
    sys.path.insert(0, str(REPO_ROOT / "research" / "p3_crowd" / "scripts"))
    from compose_character import compose_character
    from export_glb import export_composed_character_glb

    meta = json.loads((built_dir / "parts" / f"{args.asset_id}.meta.json").read_text(encoding="utf-8"))
    defaults = {"face": "face_standard", "hair": "hair_short", "upper": "upper_villager_shirt",
                "lower": "lower_trousers", "feet": "feet_shoes", "headwear": "headwear_cloth_cap", "back": None}
    defaults[meta["slot"]] = args.asset_id
    parts = [value for value in defaults.values() if value]
    composed = compose_character(parts, parts_dir=merged_parts, repo_root=REPO_ROOT)
    preview_dir = PACKS_ROOT / digest / "previews"
    preview_path = preview_dir / f"{args.asset_id}.glb"
    export_composed_character_glb(composed, preview_path, repo_root=REPO_ROOT)
    registry = read_registry(REGISTRY_PATH)
    saved = registry["packs"][digest]
    saved["previewed_asset_ids"] = sorted(set(saved.get("previewed_asset_ids", [])) | {args.asset_id})
    saved.setdefault("preview_glbs", {})[args.asset_id] = str(preview_path.relative_to(DATA_ROOT))
    _atomic_json(REGISTRY_PATH, registry)
    _print({"status": "previewed", "asset_id": args.asset_id,
            "glb": str(preview_path.relative_to(DATA_ROOT)), "bytes": preview_path.stat().st_size,
            "parts": parts, "official_composer": True})


def _approve(args) -> None:
    digest, record = _find_pack(args.archive_sha256, args.pack_id)
    if record["state"] not in ("staged", "approved"):
        raise LifecycleError(f"only staged packs can be approved (current: {record['state']})")
    if record.get("state") != "approved" and not record.get("build_directory"):
        raise LifecycleError("rebuild and preview the staged pack before approval")
    if record.get("build_directory"):
        rejected = set(record.get("rejected_asset_ids", []))
        to_approve = [args.asset_id] if args.asset_id else sorted(set(record.get("asset_ids", [])) - rejected)
        missing_previews = set(to_approve) - set(record.get("previewed_asset_ids", []))
        if missing_previews:
            raise LifecycleError(f"generate Web previews before approval: {', '.join(sorted(missing_previews))}")
        require_candidate_reviews(DATA_ROOT / "reviews.json", to_approve)
        built = DATA_ROOT / record["build_directory"]
        result = promote_staged_assets(
            catalog_root=CATALOG_ROOT,
            staged_parts_dir=built / "parts",
            staged_vxparts_dir=built / "vxparts",
            pack_id=record["pack_id"],
            asset_ids=[args.asset_id] if args.asset_id else None,
        )
        registry = read_registry(REGISTRY_PATH)
        saved = registry["packs"][digest]
        approved = set(saved.get("approved_asset_ids", [])) | set(result["added"])
        saved["approved_asset_ids"] = sorted(approved)
        if args.asset_id:
            saved["approved_asset_ids"] = sorted(approved | {args.asset_id})
        if not args.asset_id or set(saved.get("asset_ids", [])) <= set(saved.get("approved_asset_ids", [])):
            transition_pack(REGISTRY_PATH, digest, "approved", reason="assets added to formal catalog")
        else:
            _atomic_json(REGISTRY_PATH, registry)
        _print({"status": "approved", "pack_id": record["pack_id"], **result,
                "approved_asset_ids": saved.get("approved_asset_ids", [])})
        return
    transition_pack(REGISTRY_PATH, digest, "approved", reason="already present in the formal catalog")
    _print({"status": "already_approved", "pack_id": record["pack_id"], "archive_sha256": digest})


def _reject(args) -> None:
    digest, record = _find_pack(args.archive_sha256, args.pack_id)
    if args.asset_id:
        if args.asset_id not in record.get("asset_ids", []):
            raise PackValidationError(f"asset ID is not part of this pack: {args.asset_id}")
        registry = read_registry(REGISTRY_PATH)
        saved = registry["packs"][digest]
        rejected = set(saved.get("rejected_asset_ids", [])); rejected.add(args.asset_id)
        saved["rejected_asset_ids"] = sorted(rejected)
        saved.setdefault("asset_decisions", {})[args.asset_id] = {"state": "rejected", "reason": args.reason}
        REGISTRY_PATH.write_text(json.dumps(registry, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        _print({"status": "asset_rejected", "asset_id": args.asset_id, "reason": args.reason})
        return
    transition_pack(REGISTRY_PATH, digest, "rejected", reason=args.reason)
    _print({"status": "pack_rejected", "pack_id": record["pack_id"], "reason": args.reason})


def _rollback(args) -> None:
    if args.revision:
        target = args.revision
    else:
        history_path = CATALOG_ROOT / "history.json"
        if not history_path.is_file():
            raise LifecycleError("catalog history is not available")
        history = json.loads(history_path.read_text(encoding="utf-8"))["revisions"]
        current = json.loads((CATALOG_ROOT / "current.json").read_text(encoding="utf-8"))["catalog_revision"]
        prior = [revision for revision in history if revision != current]
        if not prior:
            raise LifecycleError("there is no earlier catalog revision to roll back to")
        target = prior[-1]
    _print(rollback_catalog(CATALOG_ROOT, target))


def _list(_args) -> None:
    registry = read_registry(REGISTRY_PATH)
    packs = []
    for digest, record in sorted(registry.get("packs", {}).items(), key=lambda pair: pair[1].get("created_at", "")):
        packs.append({"pack_id": record.get("pack_id"), "archive_sha256": digest,
                      "state": record.get("state"), "asset_count": len(record.get("asset_ids", [])),
                      "build_directory": record.get("build_directory"),
                      "approved_asset_ids": record.get("approved_asset_ids", []),
                      "rejected_asset_ids": record.get("rejected_asset_ids", [])})
    pointer_path = CATALOG_ROOT / "current.json"
    current = json.loads(pointer_path.read_text(encoding="utf-8")) if pointer_path.exists() else None
    _print({"packs": packs, "catalog": current})


def main() -> None:
    parser = argparse.ArgumentParser(description="安全なボクセル素材パック受入CLI")
    sub = parser.add_subparsers(dest="command", required=True)
    for command in ("inspect", "validate"):
        p = sub.add_parser(command)
        p.add_argument("zip", type=Path)
    p = sub.add_parser("stage"); p.add_argument("zip", type=Path)
    p = sub.add_parser("rebuild"); p.add_argument("--pack-id"); p.add_argument("--archive-sha256"); p.add_argument("--asset-id"); p.add_argument("--category")
    p = sub.add_parser("preview"); p.add_argument("--pack-id"); p.add_argument("--archive-sha256"); p.add_argument("--asset-id", required=True)
    p = sub.add_parser("approve"); p.add_argument("--pack-id"); p.add_argument("--archive-sha256"); p.add_argument("--asset-id")
    p = sub.add_parser("reject"); p.add_argument("--pack-id"); p.add_argument("--archive-sha256"); p.add_argument("--asset-id"); p.add_argument("--reason", required=True)
    p = sub.add_parser("rollback"); p.add_argument("--revision")
    sub.add_parser("list")
    args = parser.parse_args()
    try:
        if args.command == "inspect":
            _print(inspect_zip(args.zip))
        elif args.command == "validate":
            _print(validate_submission(args.zip))
        elif args.command == "stage":
            _stage(args)
        elif args.command == "rebuild":
            _rebuild(args)
        elif args.command == "preview":
            _preview(args)
        elif args.command == "approve":
            _approve(args)
        elif args.command == "reject":
            _reject(args)
        elif args.command == "rollback":
            _rollback(args)
        elif args.command == "list":
            _list(args)
    except (PackValidationError, LifecycleError, CatalogConflictError, OSError, ValueError, KeyError) as exc:
        _print({"status": "error", "message": str(exc)})
        raise SystemExit(2) from exc


if __name__ == "__main__":
    main()
