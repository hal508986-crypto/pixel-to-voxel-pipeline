"""宣言的specファイルを正本として扱う再生成ヘルパー。"""
from __future__ import annotations

import ast
import hashlib
import importlib
import json
import struct
import sys
import zlib
from pathlib import Path
from typing import Any

from tools.character_creator.revision import compute_asset_revision


def discover_specs(specs_root: Path, *, category: str | None = None, asset_id: str | None = None) -> list[dict[str, Any]]:
    """categories/<category>/specs または specs/<category> を読み取る。"""
    root = Path(specs_root)
    if (root / "categories").is_dir():
        root = root / "categories"
    folders = [root / category] if category else sorted(path for path in root.iterdir() if path.is_dir())
    found: list[dict[str, Any]] = []
    seen: set[str] = set()
    for folder in folders:
        spec_dir = folder / "specs" if (folder / "specs").is_dir() else folder
        for path in sorted(spec_dir.glob("*.spec.json")):
            spec = json.loads(path.read_text(encoding="utf-8"))
            aid = spec.get("asset_id")
            if not isinstance(aid, str) or not aid or path.name != f"{aid}.spec.json":
                raise ValueError(f"spec filename/asset_id mismatch: {path}")
            if spec.get("category") != folder.name:
                raise ValueError(f"spec category/path mismatch: {path}")
            if aid in seen:
                raise ValueError(f"duplicate asset_id: {aid}")
            seen.add(aid)
            if asset_id is None or aid == asset_id:
                found.append(spec)
    if asset_id and not found:
        raise KeyError(f"asset spec not found: {asset_id}")
    return found


def _export_vxpart(meta: dict, geometry: Any, output_path: Path) -> None:
    slot_map = {"face": 0, "hair": 1, "upper": 2, "lower": 3, "feet": 4, "headwear": 5, "back": 6}
    mode_map = {"paint": 0, "overlay": 1, "replace": 2, "attachment": 3}

    def padded(data: bytes) -> bytes:
        return data + b"\0" * ((-len(data)) % 4)

    payload = struct.pack(
        "<64sBBHII", meta["asset_id"].encode("utf-8")[:64].ljust(64, b"\0"),
        slot_map[meta["slot"]], mode_map[meta["compose_mode"]], int(meta["priority"]),
        len(geometry.coords), len(geometry.hide_coords),
    )
    payload += b"".join(padded(arr) for arr in (
        geometry.coords.astype("<i2").tobytes(), geometry.mat_id.astype("u1").tobytes(),
        geometry.bias.astype("<f4").tobytes(), geometry.fixed_pal.astype("u1").tobytes(),
        geometry.bone_id.astype("u1").tobytes(), geometry.space_id.astype("u1").tobytes(),
        geometry.hide_coords.astype("<i2").tobytes(), geometry.hide_bone_id.astype("u1").tobytes(),
        geometry.hide_space_id.astype("u1").tobytes(),
    ))
    crc = zlib.crc32(payload) & 0xFFFFFFFF
    revision = meta["revision"].encode("ascii")[:16].ljust(16, b"\0")
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_bytes(struct.pack("<4sHHII16s", b"VXPT", 1, 0, len(payload), crc, revision) + payload)


def rebuild_specs(
    specs_root: Path,
    output_root: Path,
    *,
    repo_root: Path,
    generator_root: Path,
    category: str | None = None,
    asset_id: str | None = None,
) -> list[dict[str, Any]]:
    """監査済みM1生成器を宣言的specから起動し、specを変更せずパーツを生成する。"""
    generator_root = Path(generator_root).resolve()
    repo_root = Path(repo_root).resolve()
    project_root = generator_root.parent.resolve()
    p3_scripts = repo_root / "research" / "p3_crowd" / "scripts"
    for path in (str(p3_scripts), str(project_root), str(generator_root)):
        if path not in sys.path:
            sys.path.insert(0, path)

    specs = discover_specs(specs_root)
    common_module = generator_root / "common.py"
    if not common_module.is_file() or not audit_generator_source(common_module)["safe_to_execute"]:
        raise ValueError("common generator source failed its static audit")
    all_specs = [dict(item) for item in specs]
    common = importlib.import_module("generators.common")
    common.build_symmetric_incompat(all_specs)
    by_id = {item["asset_id"]: item for item in all_specs}
    selected = [by_id[asset_id]] if asset_id else [item for item in all_specs if category is None or item["category"] == category]
    if asset_id and asset_id not in by_id:
        raise KeyError(f"asset spec not found: {asset_id}")
    if category and not any(item["category"] == category for item in all_specs):
        raise KeyError(f"category has no specs: {category}")

    from core.asset_io import save_part_asset
    from core.base_ref import get_bone_id_map, get_socket_map, load_base_ref

    ref = load_base_ref(repo_root)
    bone_ids = get_bone_id_map(repo_root)
    sockets = get_socket_map(repo_root)
    body_parts, _ = ref.build_body_voxels()
    arm_l, _ = ref.build_arm_local_voxels("L")
    arm_r, _ = ref.build_arm_local_voxels("R")
    body_shape = ref.SHAPE
    arm_shape = next(iter(arm_l.values())).shape

    modules = {
        "hair": "generators.gen_hair",
        "face": "generators.gen_face",
        "outfit": "generators.gen_outfit",
        "accessory": "generators.gen_accessory",
    }
    output_root = Path(output_root).resolve()
    results = []
    for spec in selected:
        module_path = generator_root / f"gen_{spec['category']}.py"
        if not module_path.is_file():
            module_path = generator_root / "gen_accessory.py" if spec["category"] == "accessory" else module_path
        audit = audit_generator_source(module_path)
        if not audit["safe_to_execute"]:
            raise ValueError(f"generator source failed static audit: {spec['asset_id']}: {audit['findings']}")
        module = importlib.import_module(modules[spec["category"]])
        fn = getattr(module, spec["generator_fn"], None)
        if not callable(fn):
            raise ValueError(f"generator function is unavailable: {spec['generator_fn']}")
        if spec["category"] == "hair":
            meta, geometry = fn(spec, body_parts, bone_ids, body_shape, arm_shape)
        elif spec["category"] == "face":
            meta, geometry = fn(spec, body_parts, bone_ids, body_shape, arm_shape)
        elif spec["category"] == "outfit":
            meta, geometry = fn(spec, body_parts, arm_l, arm_r, bone_ids, body_shape, arm_shape)
        else:
            meta, geometry = fn(spec, body_parts, bone_ids, sockets, body_shape, arm_shape)
        generator_code = module_path.read_bytes() + b"\0" + common_module.read_bytes()
        meta["spec_path"] = f"research/masspack_m1/specs/{spec['category']}/{spec['asset_id']}.spec.json"
        meta["generator_ref"] = f"research/masspack_m1/generators/{module_path.name}"
        meta["generator_common_version"] = "masspack-generator-v1"
        meta["revision"] = compute_asset_revision(
            spec,
            meta,
            {name: getattr(geometry, name) for name in (
                "coords", "mat_id", "bias", "fixed_pal", "bone_id", "space_id",
                "hide_coords", "hide_bone_id", "hide_space_id",
            )},
            generator_code,
            "masspack-generator-v1",
        )
        asset_dir = output_root / "parts"
        meta_path, npz_path = save_part_asset(asset_dir, meta, geometry)
        bin_path = output_root / "vxparts" / f"{meta['asset_id']}.vxpart"
        _export_vxpart(meta, geometry, bin_path)
        results.append({
            "asset_id": meta["asset_id"], "category": meta["category"], "slot": meta["slot"],
            "revision": meta["revision"], "voxel_count": len(geometry.coords),
            "hidden_voxel_count": len(geometry.hide_coords), "meta": str(meta_path),
            "geometry": str(npz_path), "vxpart": str(bin_path),
        })
    return results


def audit_generator_source(path: Path) -> dict[str, Any]:
    """素材納品コードを実行せずASTで危険なプロセス・通信・動的実行を検出する。"""
    source = Path(path).read_text(encoding="utf-8")
    tree = ast.parse(source, filename=str(path))
    forbidden_imports = {"subprocess", "socket", "requests", "urllib", "httpx", "ftplib", "telnetlib"}
    findings: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name.split(".", 1)[0] in forbidden_imports:
                    findings.append(f"forbidden import: {alias.name}")
        elif isinstance(node, ast.ImportFrom) and node.module and node.module.split(".", 1)[0] in forbidden_imports:
            findings.append(f"forbidden import: {node.module}")
        elif isinstance(node, ast.Call):
            name = node.func.id if isinstance(node.func, ast.Name) else node.func.attr if isinstance(node.func, ast.Attribute) else ""
            if name in {"exec", "eval", "compile", "__import__", "system", "popen"}:
                findings.append(f"dynamic or process execution call: {name}")
    return {"path": str(path), "audited": True, "safe_to_execute": not findings, "findings": findings}
